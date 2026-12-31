#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif

#include "configuration.h"

#include "bootstrap.h"
#include "native_bindings.h"
#include "native_util.h"
#include "protocol.h"

#include <nlohmann/json.hpp>

#include <shellapi.h>
#include <bcrypt.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <cmath>
#include <cstring>
#include <exception>
#include <fstream>
#include <limits>
#include <mutex>
#include <span>
#include <sstream>
#include <stdexcept>
#include <thread>
#include <tuple>

namespace ark {
namespace {

using Json = nlohmann::json;
using ByteRange = std::pair<std::uint64_t, std::uint64_t>;

struct ScopedArgv final {
    LPWSTR* argv = nullptr;
    int count = 0;

    explicit ScopedArgv(const char* error_msg) {
        argv = CommandLineToArgvW(GetCommandLineW(), &count);
        if (argv == nullptr) throw std::runtime_error(error_msg);
    }
    ~ScopedArgv() noexcept {
        if (argv != nullptr) LocalFree(argv);
    }
    ScopedArgv(const ScopedArgv&) = delete;
    ScopedArgv& operator=(const ScopedArgv&) = delete;
};

void CheckHash(NTSTATUS status) {
    if (status < 0) throw std::runtime_error("SHA-256 operation failed: " + std::to_string(status));
}

class Sha256Hash {
    struct Algorithm {
        BCRYPT_ALG_HANDLE handle = nullptr;
        Algorithm() {
            CheckHash(BCryptOpenAlgorithmProvider(&handle, BCRYPT_SHA256_ALGORITHM, nullptr, 0));
        }
        ~Algorithm() { BCryptCloseAlgorithmProvider(handle, 0); }
    };
    BCRYPT_HASH_HANDLE hash_ = nullptr;

public:
    Sha256Hash() {
        static const Algorithm provider;
        CheckHash(BCryptCreateHash(provider.handle, &hash_, nullptr, 0, nullptr, 0, 0));
    }
    ~Sha256Hash() { BCryptDestroyHash(hash_); }
    Sha256Hash(const Sha256Hash&) = delete;
    Sha256Hash& operator=(const Sha256Hash&) = delete;

    void Add(UCHAR* bytes, ULONG count) {
        CheckHash(BCryptHashData(hash_, bytes, count, 0));
    }

    std::string Finish() {
        std::array<UCHAR, 32> digest{};
        CheckHash(BCryptFinishHash(hash_, digest.data(), static_cast<ULONG>(digest.size()), 0));
        constexpr char digits[] = "0123456789abcdef";
        std::string result;
        result.reserve(64);
        for (const UCHAR value : digest) {
            result += digits[value >> 4];
            result += digits[value & 15];
        }
        return result;
    }
};

std::string HashStream(std::istream& input) {
    Sha256Hash hash;
    std::array<UCHAR, 65536> buffer{};
    while (input) {
        input.read(reinterpret_cast<char*>(buffer.data()), buffer.size());
        hash.Add(buffer.data(), static_cast<ULONG>(input.gcount()));
    }
    if (!input.eof()) throw std::runtime_error("File identity read failed");
    return hash.Finish();
}

void SeekPe(HANDLE file, std::uint64_t offset) {
    LARGE_INTEGER position{};
    position.QuadPart = static_cast<LONGLONG>(offset);
    if (!SetFilePointerEx(file, position, nullptr, FILE_BEGIN)) {
        throw std::runtime_error("Cannot seek to PE image data");
    }
}

void ReadPeBytes(HANDLE file, void* buffer, DWORD count) {
    DWORD read = 0;
    if (!ReadFile(file, buffer, count, &read, nullptr) || read != count) {
        throw std::runtime_error("PE image data is truncated");
    }
}

template <typename T>
T ReadPe(HANDLE input, std::uint64_t offset) {
    SeekPe(input, offset);
    T value{};
    ReadPeBytes(input, &value, sizeof(value));
    return value;
}

std::vector<ByteRange> PeImageRanges(HANDLE input, std::uint64_t size) {
    const auto dos = ReadPe<IMAGE_DOS_HEADER>(input, 0);
    if (dos.e_magic != IMAGE_DOS_SIGNATURE || dos.e_lfanew < static_cast<LONG>(sizeof(dos)) ||
        static_cast<std::uint64_t>(dos.e_lfanew) + 24 > size) {
        throw std::runtime_error("Invalid PE DOS header");
    }
    const auto pe = static_cast<std::uint64_t>(dos.e_lfanew);
    if (ReadPe<DWORD>(input, pe) != IMAGE_NT_SIGNATURE) {
        throw std::runtime_error("Invalid PE signature");
    }
    const auto header = ReadPe<IMAGE_FILE_HEADER>(input, pe + 4);
    const auto optional = pe + 24;
    const auto sections = optional + header.SizeOfOptionalHeader;
    if (header.SizeOfOptionalHeader < 2 || sections > size) {
        throw std::runtime_error("Invalid PE optional header");
    }
    const auto magic = ReadPe<WORD>(input, optional);
    const auto directoryOffset = magic == IMAGE_NT_OPTIONAL_HDR32_MAGIC ? 96u : 112u;
    if ((magic != IMAGE_NT_OPTIONAL_HDR32_MAGIC && magic != IMAGE_NT_OPTIONAL_HDR64_MAGIC) ||
        header.SizeOfOptionalHeader < directoryOffset) {
        throw std::runtime_error("Invalid PE optional header");
    }
    const auto directoryCount = ReadPe<DWORD>(input, optional + directoryOffset - 4);
    if (directoryCount > (header.SizeOfOptionalHeader - directoryOffset) / sizeof(IMAGE_DATA_DIRECTORY)) {
        throw std::runtime_error("PE data directories are out of bounds");
    }
    const auto headerSize = ReadPe<DWORD>(input, optional + 60);
    if (sections + header.NumberOfSections * sizeof(IMAGE_SECTION_HEADER) > headerSize ||
        headerSize > size) {
        throw std::runtime_error("PE section table is out of bounds");
    }
    std::uint64_t imageEnd = headerSize;
    for (unsigned index = 0; index < header.NumberOfSections; ++index) {
        const auto section = ReadPe<IMAGE_SECTION_HEADER>(input, sections + index * sizeof(IMAGE_SECTION_HEADER));
        if (section.SizeOfRawData != 0) {
            const auto end = static_cast<std::uint64_t>(section.PointerToRawData) + section.SizeOfRawData;
            if (section.PointerToRawData < headerSize || end > size) {
                throw std::runtime_error("PE section data is out of bounds");
            }
            imageEnd = std::max(imageEnd, end);
        }
    }

    const auto checksum = optional + 64;
    std::vector<ByteRange> ranges{{0, checksum}};
    auto cursor = checksum + 4;
    if (directoryCount > IMAGE_DIRECTORY_ENTRY_SECURITY) {
        const auto security = optional + directoryOffset +
            IMAGE_DIRECTORY_ENTRY_SECURITY * sizeof(IMAGE_DATA_DIRECTORY);
        const auto certificate = ReadPe<IMAGE_DATA_DIRECTORY>(input, security);
        ranges.emplace_back(cursor, security);
        cursor = security + sizeof(IMAGE_DATA_DIRECTORY);
        if (certificate.VirtualAddress != 0 || certificate.Size != 0) {
            const auto end = static_cast<std::uint64_t>(certificate.VirtualAddress) + certificate.Size;
            if (certificate.VirtualAddress < imageEnd || certificate.VirtualAddress % 8 != 0 ||
                certificate.Size < 8 || end > size) {
                throw std::runtime_error("PE certificate table is out of bounds");
            }
            ranges.emplace_back(cursor, certificate.VirtualAddress);
            cursor = end;
        }
    }
    ranges.emplace_back(cursor, size);
    return ranges;
}

// Strict validated JSON reader backed by vendored nlohmann::json (zero IL2CPP calls).
class StrictJson final {
public:
    static Json ParseRootObject(std::string_view text) {
        Json parsed = Json::parse(text);
        if (!parsed.is_object()) {
            throw std::runtime_error("Battle input JSON type mismatch: root");
        }
        return parsed;
    }

    static const Json& Get(const Json& obj, std::string_view name) {
        RequireObject(obj, name);
        const auto it = obj.find(name);
        if (it == obj.end()) {
            throw std::runtime_error("Battle input field missing: " + std::string(name));
        }
        return *it;
    }

    static bool Has(const Json& obj, std::string_view name) {
        RequireObject(obj, name);
        return obj.find(name) != obj.end();
    }

    static bool HasNonNull(const Json& obj, std::string_view name) {
        RequireObject(obj, name);
        const auto it = obj.find(name);
        return it != obj.end() && !it->is_null();
    }

    static std::string TextValue(const Json& token, std::string_view name, bool allow_empty = false) {
        if (!token.is_string()) {
            throw std::runtime_error("Battle input JSON type mismatch: " + std::string(name));
        }
        auto text = token.get<std::string>();
        if ((!allow_empty && text.empty()) || text.size() > 4096 || text.find('\0') != std::string::npos) {
            throw std::runtime_error("Battle input string invalid: " + std::string(name));
        }
        return text;
    }

    static std::string Text(const Json& obj, std::string_view name) {
        return TextValue(Get(obj, name), name);
    }

    static bool Boolean(const Json& obj, std::string_view name) {
        const auto& token = Get(obj, name);
        if (!token.is_boolean()) {
            throw std::runtime_error("Battle input JSON type mismatch: " + std::string(name));
        }
        return token.get<bool>();
    }

    static std::string OptionalText(const Json& obj, std::string_view name) {
        const auto& token = Get(obj, name);
        return token.is_null() ? std::string{} : TextValue(token, name);
    }

    static std::optional<std::string> NullableText(const Json& obj, std::string_view name) {
        const auto& token = Get(obj, name);
        if (token.is_null()) return std::nullopt;
        return TextValue(token, name, true);
    }

    static void CheckObjectSize(const Json& obj, std::size_t expected, std::string_view name) {
        RequireObject(obj, name);
        if (obj.size() != expected) {
            throw std::runtime_error("Battle input contains unexpected fields: " + std::string(name));
        }
    }

    static std::int32_t IntegerValue(const Json& token, std::string_view name, std::int32_t minimum = 0) {
        if (token.is_boolean() || !token.is_number()) {
            throw std::runtime_error("Battle input JSON type mismatch: " + std::string(name));
        }
        if (token.is_number_float()) {
            const double number = token.get<double>();
            if (std::isfinite(number) && std::trunc(number) == number && number >= minimum &&
                number <= std::numeric_limits<std::int32_t>::max()) {
                return static_cast<std::int32_t>(number);
            }
            throw std::runtime_error("Battle input integer invalid: " + std::string(name));
        }
        if (token.is_number_unsigned()) {
            const auto u = token.get<std::uint64_t>();
            if (u > static_cast<std::uint64_t>(std::numeric_limits<std::int32_t>::max()) ||
                static_cast<std::int32_t>(u) < minimum) {
                throw std::runtime_error("Battle input integer invalid: " + std::string(name));
            }
            return static_cast<std::int32_t>(u);
        }
        const auto v = token.get<std::int64_t>();
        if (v < minimum || v > std::numeric_limits<std::int32_t>::max()) {
            throw std::runtime_error("Battle input integer invalid: " + std::string(name));
        }
        return static_cast<std::int32_t>(v);
    }

    static std::int32_t Integer(const Json& obj, std::string_view name, std::int32_t minimum = 0) {
        return IntegerValue(Get(obj, name), name, minimum);
    }

    static float Number(const Json& obj, std::string_view name) {
        const auto& token = Get(obj, name);
        if (token.is_boolean() || !token.is_number()) {
            throw std::runtime_error("Battle input number type invalid: " + std::string(name));
        }
        const double value = token.get<double>();
        if (!std::isfinite(value) || value < -std::numeric_limits<float>::max() ||
            value > std::numeric_limits<float>::max()) {
            throw std::runtime_error("Battle input number is not finite float32: " + std::string(name));
        }
        return static_cast<float>(value);
    }

    static const Json& Array(const Json& obj, std::string_view name, std::size_t maximum = 2048) {
        const auto& arr = Get(obj, name);
        if (!arr.is_array()) {
            throw std::runtime_error("Battle input JSON type mismatch: " + std::string(name));
        }
        if (arr.size() > maximum) {
            throw std::runtime_error("Battle input array too large: " + std::string(name));
        }
        return arr;
    }

private:
    static void RequireObject(const Json& obj, std::string_view name) {
        if (!obj.is_object()) {
            throw std::runtime_error("Battle input JSON type mismatch: " + std::string(name));
        }
    }
};

RelicInput ReadRelic(const Json& row, std::int32_t minimum_layer = 0) {
    return {StrictJson::Text(row, "id"), StrictJson::Integer(row, "layer", minimum_layer)};
}

OperatorInput ReadOperator(const Json& row) {
    OperatorInput op;
    op.id = StrictJson::Text(row, "id");
    op.base_id = StrictJson::Text(row, "base_id");
    op.template_id = StrictJson::OptionalText(row, "template_id");
    op.skin_id = StrictJson::Text(row, "skin_id");
    op.skill_id = StrictJson::OptionalText(row, "skill_id");
    op.phase = StrictJson::Integer(row, "phase");
    op.level = StrictJson::Integer(row, "level", 1);
    op.potential_rank = StrictJson::Integer(row, "potential_rank");
    op.favor_battle_phase = StrictJson::Integer(row, "favor_battle_phase");
    op.skill_index = StrictJson::Integer(row, "skill_index", -1);
    op.skill_level = StrictJson::Integer(row, "skill_level", 1);
    const auto& module = StrictJson::Get(row, "module");
    if (!module.is_null()) {
        op.module = ModuleInput{StrictJson::Text(module, "id"), StrictJson::Integer(module, "level", 1)};
    }
    if (StrictJson::Has(row, "battle_masters")) {
        std::set<std::string> seen;
        for (const auto& master : StrictJson::Array(row, "battle_masters")) {
            BattleMasterInput value{StrictJson::Text(master, "id"), StrictJson::Integer(master, "level", 1)};
            if (op.id != "char_4230_mcnist" || value.level > 3 ||
                (value.id != "master_mcnist_2" && value.id != "master_mcnist_3") ||
                !seen.insert(value.id).second) {
                throw std::runtime_error("Unsupported or repeated battle mastery");
            }
            op.battle_masters.push_back(std::move(value));
        }
    }
    if (op.phase > 2 || op.potential_rank > 5 || op.skill_level > 10 || op.level > 90) {
        throw std::runtime_error("Battle input operator exceeds the supported original bounds");
    }
    return op;
}

BlackboardValueInput ReadBlackboardPair(const Json& pair) {
    return {StrictJson::Text(pair, "key"), StrictJson::Number(pair, "value"),
            StrictJson::Has(pair, "valueStr") ? StrictJson::NullableText(pair, "valueStr") : std::nullopt};
}

std::vector<GeneratedEffectInput> ReadGeneratedEffects(const Json& obj, std::string_view field,
                                                       bool original_entry = false) {
    std::vector<GeneratedEffectInput> result;
    for (const auto& row : StrictJson::Array(obj, field)) {
        GeneratedEffectInput effect{StrictJson::Text(row, "key"), {}, std::nullopt};
        if (StrictJson::Has(row, "enemy_db_id")) {
            if (field != "runes") throw std::runtime_error("Enemy DB target is only valid for generated runes");
            effect.enemy_db_id = StrictJson::Text(row, "enemy_db_id");
        }
        std::set<std::string> keys;
        for (const auto& pair : StrictJson::Array(row, "blackboard")) {
            auto value = ReadBlackboardPair(pair);
            if (!keys.insert(value.key).second && !original_entry) {
                throw std::runtime_error("Generated effect repeats a blackboard key: " + value.key);
            }
            effect.blackboard.push_back(std::move(value));
        }
        result.push_back(std::move(effect));
    }
    return result;
}

RuneSelectorInput ReadRuneSelector(const Json& selector) {
    RuneSelectorInput input;
    for (const auto* name : {"professionMask", "buildableMask", "sideType", "heightTypeMask"}) {
        if (!StrictJson::Has(selector, name)) continue;
        input.integer_fields.emplace_back(
            name, StrictJson::Integer(selector, name, std::numeric_limits<std::int32_t>::min()));
    }
    for (const auto* name : {"playerSideMask", "mapLayerMask"}) {
        if (!StrictJson::Has(selector, name)) continue;
        const auto value = StrictJson::Integer(selector, name);
        if (value > std::numeric_limits<std::uint8_t>::max()) {
            throw std::runtime_error("Rune selector exceeds original byte field: " + std::string(name));
        }
        input.byte_fields.emplace_back(name, static_cast<std::uint8_t>(value));
    }
    for (const auto* name : {"charIdFilter", "charIdExcludeFilter", "enemyIdFilter", "enemyIdExcludeFilter",
                             "enemyLevelTypeFilter", "enemyActionHiddenGroupFilter", "skillIdFilter",
                             "tileKeyFilter", "groupTagFilter", "filterTagFilter", "filterTagExcludeFilter",
                             "subProfessionExcludeFilter", "mapTagFilter"}) {
        if (!StrictJson::Has(selector, name)) continue;
        std::optional<std::vector<std::string>> filter;
        if (!StrictJson::Get(selector, name).is_null()) {
            filter.emplace();
            for (const auto& token : StrictJson::Array(selector, name)) {
                filter->push_back(StrictJson::TextValue(token, name, true));
            }
        }
        input.filters.emplace_back(name, std::move(filter));
    }
    StrictJson::CheckObjectSize(
        selector, input.integer_fields.size() + input.byte_fields.size() + input.filters.size(),
        "rune_packages[].runes[].selector");
    return input;
}

std::vector<PackedRuneInput> ReadRunePackages(const Json& root) {
    std::vector<PackedRuneInput> result;
    for (const auto& package : StrictJson::Array(root, "rune_packages")) {
        StrictJson::CheckObjectSize(package, 5, "rune_packages[]");
        PackedRuneInput input{StrictJson::NullableText(package, "id"),
                              StrictJson::Number(package, "points"),
                              StrictJson::NullableText(package, "mutexGroupKey"),
                              StrictJson::NullableText(package, "description"),
                              {}};
        for (const auto& row : StrictJson::Array(package, "runes")) {
            RuneInput rune{StrictJson::Text(row, "key"), {}, std::nullopt};
            if (StrictJson::Has(row, "selector")) {
                rune.selector = ReadRuneSelector(StrictJson::Get(row, "selector"));
            }
            StrictJson::CheckObjectSize(row, rune.selector ? 3 : 2, "rune_packages[].runes[]");
            for (const auto& pair : StrictJson::Array(row, "blackboard")) {
                StrictJson::CheckObjectSize(pair, 3, "rune_packages[].runes[].blackboard[]");
                rune.blackboard.push_back(ReadBlackboardPair(pair));
            }
            input.runes.push_back(std::move(rune));
        }
        result.push_back(std::move(input));
    }
    return result;
}

bool ValidSha256(std::string_view hash) {
    return hash.size() == 64 && std::all_of(hash.begin(), hash.end(), [](char c) {
        return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
    });
}

std::string ReadJsonFile(const std::filesystem::path& path, std::uintmax_t limit = PlayerInputFileLimit) {
    std::ifstream stream(path, std::ios::binary | std::ios::ate);
    if (!stream) throw std::runtime_error("Cannot read Player JSON input");
    const auto size = stream.tellg();
    if (size < 0) throw std::runtime_error("Cannot determine Player JSON input size");
    if (static_cast<std::uintmax_t>(size) > limit) {
        throw std::runtime_error("Player JSON input exceeds its size limit");
    }
    std::string content(static_cast<std::size_t>(size), '\0');
    stream.seekg(0);
    if (!stream.read(content.data(), static_cast<std::streamsize>(size)) ||
        stream.peek() != std::char_traits<char>::eof() || stream.bad()) {
        throw std::runtime_error("Player JSON input changed while reading");
    }
    return content;
}

void CheckVersion(const Json& root, std::string_view expected) {
    if (StrictJson::Text(root, "material_version") != expected) {
        throw std::runtime_error("Prepared material version differs from the running Player");
    }
}

std::string ResourcePath(const Json& token) {
    auto path = StrictJson::TextValue(token, "selected_paths");
    if (path.starts_with('/') || path.find('\\') != path.npos || path.find(':') != path.npos ||
        path.find("..") != path.npos) {
        throw std::runtime_error("Invalid prepared resource relative path");
    }
    return path;
}

std::int32_t ParseDifficultyToken(const Json& token) {
    if (token.is_string()) {
        const auto s = StrictJson::TextValue(token, "difficulty");
        if (s == "NORMAL") return 1;
        if (s == "FOUR_STAR" || s == "CHALLENGE" || s == "HARD") return 2;
        if (s == "EASY") return 4;
        if (s == "SIX_STAR") return 8;
        throw std::runtime_error("Unsupported sandbox difficulty: " + s);
    }
    return StrictJson::IntegerValue(token, "difficulty", 0);
}

std::int32_t ParseStageTypeToken(const Json& token) {
    if (token.is_string()) {
        const auto s = StrictJson::TextValue(token, "stage_type");
        if (s == "MAIN") return 0;
        if (s == "DAILY") return 1;
        if (s == "TRAINING") return 2;
        if (s == "ACTIVITY") return 3;
        if (s == "GUIDE") return 4;
        if (s == "SUB") return 5;
        if (s == "CAMPAIGN") return 6;
        if (s == "SPECIAL_STORY") return 7;
        if (s == "HANDBOOK_BATTLE") return 8;
        if (s == "CLIMB_TOWER") return 9;
        throw std::runtime_error("Unsupported sandbox stage_type: " + s);
    }
    return StrictJson::IntegerValue(token, "stage_type", 0);
}

OperatorInput ReadSandboxOperator(const Json& row) {
    OperatorInput op{};
    op.id = StrictJson::Text(row, "id");
    op.base_id = StrictJson::HasNonNull(row, "base_id") ? StrictJson::Text(row, "base_id") : op.id;
    op.template_id = StrictJson::Has(row, "template_id") ? StrictJson::OptionalText(row, "template_id") : "";
    op.skin_id = StrictJson::HasNonNull(row, "skin_id")
        ? StrictJson::TextValue(StrictJson::Get(row, "skin_id"), "skin_id", true) : "";
    op.skill_id = StrictJson::Has(row, "skill_id") ? StrictJson::OptionalText(row, "skill_id") : "";
    op.phase = StrictJson::Has(row, "phase") ? StrictJson::Integer(row, "phase") : 2;
    op.level = StrictJson::Has(row, "level") ? StrictJson::Integer(row, "level", 1) : 90;
    op.potential_rank = StrictJson::Has(row, "potential_rank") ? StrictJson::Integer(row, "potential_rank") : 0;
    op.favor_battle_phase = StrictJson::Has(row, "favor_battle_phase")
        ? StrictJson::Integer(row, "favor_battle_phase") : 0;
    op.skill_index = StrictJson::Has(row, "skill_index") ? StrictJson::Integer(row, "skill_index", -1) : 0;
    op.skill_level = StrictJson::Has(row, "skill_level") ? StrictJson::Integer(row, "skill_level", 1) : 7;
    if (StrictJson::HasNonNull(row, "module")) {
        const auto& module = StrictJson::Get(row, "module");
        op.module = ModuleInput{StrictJson::Text(module, "id"), StrictJson::Integer(module, "level", 1)};
    }
    if (StrictJson::HasNonNull(row, "battle_masters")) {
        for (const auto& master : StrictJson::Array(row, "battle_masters")) {
            op.battle_masters.push_back({StrictJson::Text(master, "id"), StrictJson::Integer(master, "level", 1)});
        }
    }
    return op;
}

BattleConfiguration ReadSandboxBattleConfiguration(const Json& root, const std::string& raw,
                                                   const std::filesystem::path& config_path) {
    BattleConfiguration result;
    result.sandbox.enabled = true;
    result.source_json = raw;
    std::istringstream source(raw);
    result.snapshot_sha256 = HashStream(source);
    if (StrictJson::HasNonNull(root, "material_version")) {
        result.material_version = StrictJson::Text(root, "material_version");
    }
    if (StrictJson::HasNonNull(root, "mode")) {
        result.sandbox.game_mode = StrictJson::Text(root, "mode");
    }
    if (StrictJson::HasNonNull(root, "game_tag")) {
        result.sandbox.game_tag = StrictJson::TextValue(StrictJson::Get(root, "game_tag"), "game_tag", true);
    }
    if (StrictJson::Has(root, "seed")) result.seed = StrictJson::Integer(root, "seed");
    if (StrictJson::Has(root, "is_practise")) result.sandbox.is_practise = StrictJson::Boolean(root, "is_practise");
    if (StrictJson::Has(root, "submit_predefined_slots")) {
        result.sandbox.submit_predefined_slots = StrictJson::Boolean(root, "submit_predefined_slots");
    }
    if (StrictJson::HasNonNull(root, "fast_opening")) {
        result.sandbox.fast_opening = StrictJson::Boolean(root, "fast_opening");
    }

    const auto& stage = StrictJson::Get(root, "stage");
    result.stage_id = StrictJson::HasNonNull(stage, "id")
        ? StrictJson::TextValue(StrictJson::Get(stage, "id"), "stage.id", true) : "sandbox_custom";
    result.stage_name = StrictJson::HasNonNull(stage, "name")
        ? StrictJson::TextValue(StrictJson::Get(stage, "name"), "stage.name", true) : result.stage_id;
    result.stage_code = StrictJson::HasNonNull(stage, "code")
        ? StrictJson::TextValue(StrictJson::Get(stage, "code"), "stage.code", true) : "SANDBOX";
    result.level_id = StrictJson::HasNonNull(stage, "level_id")
        ? StrictJson::TextValue(StrictJson::Get(stage, "level_id"), "stage.level_id", true) : "";
    result.difficulty = StrictJson::Has(stage, "difficulty")
        ? ParseDifficultyToken(StrictJson::Get(stage, "difficulty")) : 1;
    if (StrictJson::Has(stage, "node_type")) result.node_type = StrictJson::Integer(stage, "node_type");
    if (StrictJson::HasNonNull(stage, "stage_type")) {
        result.sandbox.stage_type = ParseStageTypeToken(StrictJson::Get(stage, "stage_type"));
    }
    if (StrictJson::HasNonNull(stage, "scene_name")) {
        result.sandbox.scene_name = StrictJson::Text(stage, "scene_name");
    }
    if (StrictJson::HasNonNull(root, "external_scene_bundle")) {
        auto p = PathFromUtf8(StrictJson::Text(root, "external_scene_bundle"));
        if (p.is_relative()) p = config_path.parent_path() / p;
        result.sandbox.external_scene_bundle = PathToUtf8(p);
    }
    if (StrictJson::HasNonNull(root, "external_dep_bundles")) {
        for (const auto& item : StrictJson::Array(root, "external_dep_bundles")) {
            auto p = PathFromUtf8(StrictJson::TextValue(item, "external_dep_bundles[]"));
            if (p.is_relative()) p = config_path.parent_path() / p;
            result.sandbox.external_dep_bundles.push_back(PathToUtf8(p));
        }
    }

    if (StrictJson::HasNonNull(root, "custom_level_json_path")) {
        auto p = PathFromUtf8(StrictJson::Text(root, "custom_level_json_path"));
        if (p.is_relative()) p = config_path.parent_path() / p;
        result.sandbox.custom_level_json_path = PathToUtf8(p);
    }
    if (result.level_id.empty() && !result.sandbox.custom_level_json_path) {
        throw std::runtime_error("Sandbox battle requires stage.level_id or custom_level_json_path");
    }

    if (StrictJson::HasNonNull(root, "operators")) {
        for (const auto& row : StrictJson::Array(root, "operators")) {
            result.operators.push_back(ReadSandboxOperator(row));
        }
    }
    if (StrictJson::HasNonNull(root, "rune_packages")) {
        result.rune_packages = ReadRunePackages(root);
    }

    if (StrictJson::HasNonNull(root, "level_overrides")) {
        const auto& ov = StrictJson::Get(root, "level_overrides");
        if (StrictJson::HasNonNull(ov, "options")) {
            const auto& opts = StrictJson::Get(ov, "options");
            auto& dst = result.sandbox.level_options;
            if (StrictJson::Has(opts, "character_limit")) dst.character_limit = StrictJson::Integer(opts, "character_limit");
            if (StrictJson::Has(opts, "max_life_point")) dst.max_life_point = StrictJson::Integer(opts, "max_life_point", 1);
            if (StrictJson::Has(opts, "initial_cost")) dst.initial_cost = StrictJson::Integer(opts, "initial_cost");
            if (StrictJson::Has(opts, "max_cost")) dst.max_cost = StrictJson::Integer(opts, "max_cost", 1);
            if (StrictJson::Has(opts, "cost_increase_time")) dst.cost_increase_time = StrictJson::Number(opts, "cost_increase_time");
            if (StrictJson::Has(opts, "move_multiplier")) dst.move_multiplier = StrictJson::Number(opts, "move_multiplier");
            if (StrictJson::Has(opts, "max_play_time")) dst.max_play_time = StrictJson::Number(opts, "max_play_time");
            if (StrictJson::Has(opts, "is_training_level")) dst.is_training_level = StrictJson::Boolean(opts, "is_training_level");
        }
        if (StrictJson::HasNonNull(ov, "tiles")) {
            for (const auto& tile : StrictJson::Array(ov, "tiles")) {
                SandboxTileOverride t;
                t.row = StrictJson::Integer(tile, "row");
                t.col = StrictJson::Integer(tile, "col");
                if (StrictJson::HasNonNull(tile, "tile_key")) t.tile_key = StrictJson::Text(tile, "tile_key");
                if (StrictJson::Has(tile, "height_type")) t.height_type = StrictJson::Integer(tile, "height_type");
                if (StrictJson::Has(tile, "buildable_type")) t.buildable_type = StrictJson::Integer(tile, "buildable_type");
                if (StrictJson::Has(tile, "passable_mask")) t.passable_mask = StrictJson::Integer(tile, "passable_mask");
                result.sandbox.tile_overrides.push_back(std::move(t));
            }
        }
        if (StrictJson::Has(ov, "replace_global_buffs")) {
            result.sandbox.replace_global_buffs = StrictJson::Boolean(ov, "replace_global_buffs");
        }
        if (StrictJson::HasNonNull(ov, "global_buffs")) {
            for (const auto& gb : StrictJson::Array(ov, "global_buffs")) {
                SandboxGlobalBuffInput item;
                item.prefab_key = StrictJson::Text(gb, "prefab_key");
                if (StrictJson::HasNonNull(gb, "blackboard")) {
                    for (const auto& pair : StrictJson::Array(gb, "blackboard")) {
                        item.blackboard.push_back(ReadBlackboardPair(pair));
                    }
                }
                if (StrictJson::HasNonNull(gb, "override_camera_effect")) {
                    item.override_camera_effect = StrictJson::Text(gb, "override_camera_effect");
                }
                if (StrictJson::Has(gb, "pass_profession_mask_flag")) {
                    item.pass_profession_mask_flag = StrictJson::Boolean(gb, "pass_profession_mask_flag");
                }
                result.sandbox.global_buffs.push_back(std::move(item));
            }
        }
    }

    auto read_lua_field = [&](std::string_view inline_key, std::string_view path_key) -> std::string {
        if (StrictJson::HasNonNull(root, inline_key)) {
            return StrictJson::TextValue(StrictJson::Get(root, inline_key), inline_key, true);
        }
        if (StrictJson::HasNonNull(root, path_key)) {
            auto p = PathFromUtf8(StrictJson::Text(root, path_key));
            if (p.is_relative()) p = config_path.parent_path() / p;
            return ReadJsonFile(p, 4 * 1024 * 1024);
        }
        return {};
    };
    result.sandbox.post_level_lua = read_lua_field("post_level_lua", "post_level_lua_path");
    result.sandbox.pre_battle_lua = read_lua_field("pre_battle_lua", "pre_battle_lua_path");

    if (StrictJson::HasNonNull(root, "custom_manifest_path")) {
        auto p = PathFromUtf8(StrictJson::Text(root, "custom_manifest_path"));
        if (p.is_relative()) p = config_path.parent_path() / p;
        result.sandbox.custom_manifest_dir = p.parent_path();
        result.sandbox.custom_manifest_json = ReadJsonFile(p, 8 * 1024 * 1024);
    } else if (StrictJson::HasNonNull(root, "custom_manifest")) {
        result.sandbox.custom_manifest_dir = config_path.parent_path();
        result.sandbox.custom_manifest_json = StrictJson::Get(root, "custom_manifest").dump();
    }

    if (StrictJson::HasNonNull(root, "custom_map_path")) {
        auto p = PathFromUtf8(StrictJson::Text(root, "custom_map_path"));
        if (p.is_relative()) p = config_path.parent_path() / p;
        result.sandbox.custom_map_json = ReadJsonFile(p, 4 * 1024 * 1024);
    } else if (StrictJson::HasNonNull(root, "custom_map")) {
        result.sandbox.custom_map_json = StrictJson::Get(root, "custom_map").dump();
    }

    if (StrictJson::HasNonNull(root, "roguelike")) {
        const auto& rogue = StrictJson::Get(root, "roguelike");
        result.topic_id = StrictJson::Text(rogue, "topic_id");
        if (StrictJson::Has(rogue, "seed")) result.seed = StrictJson::Integer(rogue, "seed");
        result.hp = StrictJson::Has(rogue, "hp") ? StrictJson::Integer(rogue, "hp", 1) : 10;
        result.max_hp = StrictJson::Has(rogue, "max_hp") ? StrictJson::Integer(rogue, "max_hp", 1) : result.hp;
        result.shield = StrictJson::Has(rogue, "shield") ? StrictJson::Integer(rogue, "shield") : 0;
        result.gold = StrictJson::Has(rogue, "gold") ? StrictJson::Integer(rogue, "gold") : 0;
        result.remain_population = StrictJson::Has(rogue, "remain_population")
            ? StrictJson::Integer(rogue, "remain_population") : 0;
        if (StrictJson::HasNonNull(rogue, "relics")) {
            for (const auto& row : StrictJson::Array(rogue, "relics")) result.relics.push_back(ReadRelic(row));
        }
        if (StrictJson::HasNonNull(rogue, "squad")) {
            result.squad = ReadRelic(StrictJson::Get(rogue, "squad"));
        }
        if (result.sandbox.game_mode == "DEFAULT") result.sandbox.game_mode = "ROGUELIKE";
        if (result.sandbox.game_tag.empty()) result.sandbox.game_tag = "roguelike";
    }
    if (StrictJson::HasNonNull(root, "autochess")) {
        const auto& ac = StrictJson::Get(root, "autochess");
        auto& dst = result.sandbox.autochess;
        dst.enabled = true;
        if (StrictJson::HasNonNull(ac, "activity_id")) dst.activity_id = StrictJson::Text(ac, "activity_id");
        if (StrictJson::HasNonNull(ac, "version_id")) dst.version_id = StrictJson::Text(ac, "version_id");
        if (StrictJson::HasNonNull(ac, "mode_id")) dst.mode_id = StrictJson::Text(ac, "mode_id");
        if (StrictJson::HasNonNull(ac, "scene_id")) dst.scene_id = StrictJson::Text(ac, "scene_id");
        if (StrictJson::HasNonNull(ac, "server_address")) dst.server_address = StrictJson::Text(ac, "server_address");
        if (StrictJson::HasNonNull(ac, "server_token")) dst.server_token = StrictJson::Text(ac, "server_token");
        if (StrictJson::HasNonNull(ac, "player_uid")) dst.player_uid = StrictJson::Text(ac, "player_uid");
        if (StrictJson::HasNonNull(ac, "skin_id")) dst.skin_id = StrictJson::Text(ac, "skin_id");
        if (StrictJson::Has(ac, "enable_multi_player")) {
            dst.enable_multi_player = StrictJson::Boolean(ac, "enable_multi_player");
        }
        if (StrictJson::Has(ac, "sync_timestamp")) {
            const auto& ts_tok = StrictJson::Get(ac, "sync_timestamp");
            if (!ts_tok.is_number_integer()) {
                throw std::runtime_error("Battle input JSON type mismatch: autochess.sync_timestamp");
            }
            dst.sync_timestamp = ts_tok.get<std::int64_t>();
        }
        if (result.sandbox.game_mode == "DEFAULT") result.sandbox.game_mode = "AUTOCHESS";
        if (result.sandbox.game_tag.empty()) result.sandbox.game_tag = "autochess";
    }
    if (StrictJson::HasNonNull(root, "cooperate")) {
        const auto& coop = StrictJson::Get(root, "cooperate");
        auto& dst = result.sandbox.cooperate;
        dst.enabled = StrictJson::Has(coop, "enabled") ? StrictJson::Boolean(coop, "enabled") : true;
        if (StrictJson::HasNonNull(coop, "activity_id")) dst.activity_id = StrictJson::Text(coop, "activity_id");
        if (StrictJson::HasNonNull(coop, "scene_id")) dst.scene_id = StrictJson::Text(coop, "scene_id");
        if (StrictJson::HasNonNull(coop, "server_address")) dst.server_address = StrictJson::Text(coop, "server_address");
        if (StrictJson::HasNonNull(coop, "server_token")) dst.server_token = StrictJson::Text(coop, "server_token");
        if (StrictJson::HasNonNull(coop, "player_uid")) dst.player_uid = StrictJson::Text(coop, "player_uid");
        if (StrictJson::HasNonNull(coop, "partner_uid")) dst.partner_uid = StrictJson::Text(coop, "partner_uid");
        if (StrictJson::HasNonNull(coop, "player_nick")) {
            dst.player_nick = StrictJson::TextValue(StrictJson::Get(coop, "player_nick"), "cooperate.player_nick", true);
        }
        if (StrictJson::HasNonNull(coop, "partner_nick")) {
            dst.partner_nick = StrictJson::TextValue(StrictJson::Get(coop, "partner_nick"), "cooperate.partner_nick", true);
        }
        if (StrictJson::Has(coop, "player_side")) {
            const auto side = StrictJson::Integer(coop, "player_side", 1);
            if (side != 1 && side != 2) {
                throw std::runtime_error("Unsupported cooperate.player_side (expected 1 or 2)");
            }
            dst.player_side = side;
        }
        dst.player_avatar_id = (dst.player_side == 2) ? "avatar_def_02" : "avatar_def_01";
        dst.partner_avatar_id = (dst.player_side == 2) ? "avatar_def_01" : "avatar_def_02";
        if (StrictJson::HasNonNull(coop, "player_avatar_type")) {
            auto v = StrictJson::TextValue(StrictJson::Get(coop, "player_avatar_type"), "cooperate.player_avatar_type", true);
            if (!v.empty()) dst.player_avatar_type = std::move(v);
        }
        if (StrictJson::HasNonNull(coop, "player_avatar_id")) {
            auto v = StrictJson::TextValue(StrictJson::Get(coop, "player_avatar_id"), "cooperate.player_avatar_id", true);
            if (!v.empty()) dst.player_avatar_id = std::move(v);
        }
        if (StrictJson::HasNonNull(coop, "partner_avatar_type")) {
            auto v = StrictJson::TextValue(StrictJson::Get(coop, "partner_avatar_type"), "cooperate.partner_avatar_type", true);
            if (!v.empty()) dst.partner_avatar_type = std::move(v);
        }
        if (StrictJson::HasNonNull(coop, "partner_avatar_id")) {
            auto v = StrictJson::TextValue(StrictJson::Get(coop, "partner_avatar_id"), "cooperate.partner_avatar_id", true);
            if (!v.empty()) dst.partner_avatar_id = std::move(v);
        }
        if (StrictJson::HasNonNull(coop, "partner_operators")) {
            for (const auto& row : StrictJson::Array(coop, "partner_operators")) {
                dst.partner_operators.push_back(ReadSandboxOperator(row));
            }
        }
        if (StrictJson::Has(coop, "sync_timestamp")) {
            const auto& ts_tok = StrictJson::Get(coop, "sync_timestamp");
            if (!ts_tok.is_number_integer()) {
                throw std::runtime_error("Battle input JSON type mismatch: cooperate.sync_timestamp");
            }
            dst.sync_timestamp = ts_tok.get<std::int64_t>();
        }
        if (StrictJson::Has(coop, "shared_cost")) {
            dst.shared_cost = StrictJson::Boolean(coop, "shared_cost");
        }
        if (StrictJson::Has(coop, "shared_deploy_limit")) {
            dst.shared_deploy_limit = StrictJson::Boolean(coop, "shared_deploy_limit");
        }
        if (dst.enabled) {
            if (result.sandbox.game_mode == "DEFAULT") result.sandbox.game_mode = "COOPERATE";
            if (result.sandbox.game_tag.empty()) result.sandbox.game_tag = "multiplay";
        }
    }
    return result;
}

struct PeFile {
    HANDLE handle;
    ~PeFile() { if (handle != INVALID_HANDLE_VALUE) CloseHandle(handle); }
};

std::string HashPeImage(HANDLE file) {
    LARGE_INTEGER size{};
    if (!GetFileSizeEx(file, &size) || size.QuadPart < 0) {
        throw std::runtime_error("Cannot determine PE file size");
    }
    const auto ranges = PeImageRanges(file, static_cast<std::uint64_t>(size.QuadPart));
    Sha256Hash hash;
    std::array<UCHAR, 65536> buffer{};
    for (const auto& [start, end] : ranges) {
        SeekPe(file, start);
        for (auto remaining = end - start; remaining != 0;) {
            const auto count = static_cast<DWORD>(std::min<std::uint64_t>(remaining, buffer.size()));
            ReadPeBytes(file, buffer.data(), count);
            hash.Add(buffer.data(), count);
            remaining -= count;
        }
    }
    return hash.Finish();
}

std::filesystem::path InventoryFile(const PreparedResources& resources,
                                    const std::filesystem::path& runtime_root,
                                    std::string_view relative,
                                    std::string_view storage) {
    constexpr std::string_view prefix = "Arknights_Data/";
    if (!relative.starts_with(prefix) || relative.find("..") != relative.npos ||
        relative.find_first_of("\\:") != relative.npos) {
        throw std::runtime_error("Invalid inventory resource path");
    }
    const bool shared = relative.starts_with("Arknights_Data/StreamingAssets/") ||
                        relative.starts_with("Arknights_Data/PersistentData/");
    if (storage != (shared ? "resource" : "runtime")) {
        throw std::runtime_error("Inventory resource storage differs from its path");
    }
    const auto root = std::filesystem::canonical(shared ? resources.resource_root : runtime_root);
    const auto file = std::filesystem::weakly_canonical(root / PathFromUtf8(relative.substr(prefix.size())));
    const auto child = file.lexically_relative(root);
    if (child.empty() || child.is_absolute() || *child.begin() == L"..") {
        throw std::runtime_error("Inventory file escapes its storage root");
    }
    return file;
}

void BindResourceManifest(PreparedResources& resources, const PreparedResources* current = nullptr) {
    const auto directory = resources.resource_root / L"PersistentData/Bundles";
    const auto root = StrictJson::ParseRootObject(
        ReadJsonFile(directory / L"hot_update_list.json", 16 * 1024 * 1024));
    if (StrictJson::Text(root, "versionId") != resources.material_version) {
        throw std::runtime_error("Offline hot-update manifest belongs to another material version");
    }
    const auto name = StrictJson::Text(root, "manifestName");
    const auto format = StrictJson::Text(root, "manifestVersion");
    const auto path = PathFromUtf8(name);
    if (path.is_absolute() || path.filename() != path || path.extension() != L".idx" ||
        name.find_first_of("\\/:") != name.npos || name.find("..") != name.npos) {
        throw std::runtime_error("Offline resource manifest index name is invalid");
    }
    const std::string relative = "Arknights_Data/PersistentData/Bundles/" + name;
    if (!resources.paths.contains(relative) || !resources.file_hashes.contains(relative)) {
        throw std::runtime_error("Offline resource manifest index is outside the verified startup inventory");
    }
    if (current != nullptr && (name != current->manifest_name || format != current->manifest_format)) {
        throw std::runtime_error("Resource addition attempts to replace the running Player manifest identity");
    }
    std::size_t matches = 0;
    for (const auto& entry : StrictJson::Array(root, "abInfos", 65536)) {
        if (StrictJson::Text(entry, "name") != name) continue;
        ++matches;
        if (StrictJson::Integer(entry, "cat") != 1 ||
            StrictJson::Integer(entry, "abSize") !=
                static_cast<std::int64_t>(std::filesystem::file_size(directory / path))) {
            throw std::runtime_error("Offline manifest index record differs from the verified complete index");
        }
    }
    if (matches != 1) throw std::runtime_error("Offline manifest does not identify one complete resource index");
    resources.manifest_name = name;
    resources.manifest_format = format;
}

struct FileVerification {
    std::filesystem::path file;
    std::uintmax_t bytes;
    std::string sha256;
    std::string relative_path;
};

void VerifyInventory(std::span<const FileVerification> files, std::string_view message) {
    if (files.empty()) return;
    const auto workers = std::min({files.size(), std::size_t{8},
        static_cast<std::size_t>(std::max(1u, std::thread::hardware_concurrency()))});
    std::atomic_size_t next{0};
    std::atomic_bool failed{false};
    std::mutex failure_lock;
    std::exception_ptr failure;
    const auto verify = [&] {
        try {
            while (!failed.load()) {
                const auto index = next.fetch_add(1);
                if (index >= files.size()) return;
                const auto& row = files[index];
                if (std::filesystem::file_size(row.file) != row.bytes ||
                    FileSha256(row.file) != row.sha256) {
                    throw std::runtime_error(std::string(message) + row.relative_path);
                }
            }
        } catch (...) {
            failed.store(true);
            std::lock_guard lock(failure_lock);
            if (!failure) failure = std::current_exception();
        }
    };
    {
        std::vector<std::jthread> threads;
        threads.reserve(workers - 1);
        for (std::size_t worker = 1; worker < workers; ++worker) {
            threads.emplace_back(verify);
        }
        verify();
    }
    if (failure) std::rethrow_exception(failure);
}

BattleConfiguration ReadPreparedBattleData(const std::filesystem::path& record,
                                           const PreparedResources& resources,
                                           const Json& root) {
    if (StrictJson::Text(root, "store_id") != resources.store_id) {
        throw std::runtime_error("Prepared battle belongs to another shared store");
    }
    if (StrictJson::Text(root, "schema") != "arkstudio-prepared-battle-v1" ||
        StrictJson::Text(root, "status") != "ready" || !StrictJson::Boolean(root, "ready")) {
        throw std::runtime_error("Next battle has no completed preparation record");
    }
    CheckVersion(root, resources.material_version);
    if (StrictJson::Text(root, "source_manifest_sha256") != resources.source_manifest_sha256 ||
        StrictJson::Text(root, "catalog_sha256") != resources.catalog_sha256) {
        throw std::runtime_error("Next battle differs from the Player's fixed material or catalog identity");
    }
    const auto& paths = StrictJson::Array(root, "selected_paths");
    if (paths.empty()) throw std::runtime_error("Next battle has no prepared resource selection");
    for (const auto& token : paths) {
        auto path = ResourcePath(token);
        if (!resources.paths.contains(path)) {
            throw std::runtime_error("Next battle requires a resource outside the running Player inventory: " + path);
        }
    }
    auto snapshot = PathFromUtf8(StrictJson::Text(root, "snapshot"));
    if (snapshot.is_relative()) snapshot = record.parent_path() / snapshot;
    auto result = ReadBattleConfiguration(snapshot);
    if (result.material_version != resources.material_version ||
        result.snapshot_sha256 != StrictJson::Text(root, "snapshot_sha256") ||
        result.config_sha256 != StrictJson::Text(root, "config_sha256") ||
        result.catalog_sha256 != resources.catalog_sha256 ||
        result.source_manifest_sha256 != resources.source_manifest_sha256) {
        throw std::runtime_error("Next battle snapshot does not match its preparation record");
    }
    return result;
}

}  // namespace

std::string FileSha256(const std::filesystem::path& path) {
    struct File {
        HANDLE handle;
        ~File() { if (handle != INVALID_HANDLE_VALUE) CloseHandle(handle); }
    } input{CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE,
                        nullptr, OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, nullptr)};
    if (input.handle == INVALID_HANDLE_VALUE) {
        throw std::runtime_error("Cannot read file identity: " + path.string());
    }
    Sha256Hash hash;
    std::array<UCHAR, 256 * 1024> buffer;
    while (true) {
        DWORD read = 0;
        if (!ReadFile(input.handle, buffer.data(), static_cast<DWORD>(buffer.size()), &read, nullptr)) {
            throw std::runtime_error("File identity read failed: " + path.string());
        }
        if (read == 0) return hash.Finish();
        hash.Add(buffer.data(), read);
    }
}

std::string PeImageSha256(const std::filesystem::path& path) {
    PeFile file{CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ,
                            nullptr, OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, nullptr)};
    if (file.handle == INVALID_HANDLE_VALUE) {
        throw std::runtime_error("Cannot read PE image identity: " + path.string());
    }
    return HashPeImage(file.handle);
}

std::string CachedPeImageSha256(const std::filesystem::path& path) {
    const auto canonical = std::filesystem::canonical(path);
    PeFile input{CreateFileW(canonical.c_str(), GENERIC_READ, FILE_SHARE_READ,
                             nullptr, OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, nullptr)};
    if (input.handle == INVALID_HANDLE_VALUE) {
        throw std::runtime_error("Cannot read PE file identity: " + path.string());
    }
    const auto identity = [&] {
        BY_HANDLE_FILE_INFORMATION info{};
        if (!GetFileInformationByHandle(input.handle, &info)) {
            throw std::runtime_error("Cannot inspect PE file identity: " + path.string());
        }
        return std::tuple{info.dwVolumeSerialNumber, info.nFileIndexHigh,
                          info.nFileIndexLow, info.nFileSizeHigh, info.nFileSizeLow,
                          info.ftLastWriteTime.dwHighDateTime, info.ftLastWriteTime.dwLowDateTime,
                          info.ftCreationTime.dwHighDateTime, info.ftCreationTime.dwLowDateTime};
    };
    using Identity = decltype(identity());
    static std::mutex mutex;
    static std::map<std::filesystem::path, std::pair<Identity, std::string>> verified;
    const std::lock_guard guard(mutex);
    const auto before = identity();
    const auto found = verified.find(canonical);
    if (found != verified.end() && found->second.first == before) {
        return found->second.second;
    }
    auto digest = HashPeImage(input.handle);
    if (identity() != before) {
        throw std::runtime_error("PE file changed while hashing: " + path.string());
    }
    verified.insert_or_assign(canonical, std::pair{before, digest});
    return digest;
}

void VerifyRuntimeFiles(const std::filesystem::path& runtime_directory) {
    static std::filesystem::path verified;
    const auto canonical = std::filesystem::canonical(runtime_directory);
    if (canonical == verified) return;
    const auto verify = [&](const char* relative_path, const std::string& actual, std::string_view expected) {
        if (actual != expected) {
            throw std::runtime_error(std::string("Unsupported deployed runtime file ") +
                relative_path + " for " + std::string(RuntimeProfileId) +
                ": SHA-256 " + actual + " differs from " + std::string(expected));
        }
    };
    constexpr auto binary = "GameAssembly.dll";
    constexpr auto metadata = "ArkStudioPlayer_Data/il2cpp_data/Metadata/global-metadata.dat";
    verify(binary, CachedPeImageSha256(runtime_directory / binary), RuntimeBinaryPeSha256);
    verify(metadata, FileSha256(runtime_directory / metadata), RuntimeMetadataSha256);
    verified = canonical;
}

std::string TextSha256(std::string_view text) {
    std::istringstream input{std::string(text)};
    return HashStream(input);
}

std::filesystem::path ConfigurationPathFromCommandLine(const std::filesystem::path& launch_directory) {
    ScopedArgv args("Cannot parse Player command line");
    std::filesystem::path result;
    bool environment_only = false;
    for (int i = 1; i < args.count; ++i) {
        if (std::wstring_view(args.argv[i]) == L"--environment-only") {
            environment_only = true;
            continue;
        }
        if (std::wstring_view(args.argv[i]) != L"--battle-config") continue;
        if (!result.empty() || i + 1 == args.count) {
            throw std::runtime_error("Expected one --battle-config <snapshot.json>");
        }
        result = args.argv[++i];
        if (result.is_relative()) result = launch_directory / result;
    }
    if (environment_only && !result.empty()) {
        throw std::runtime_error("Environment-only launch cannot include a battle config");
    }
    if (!environment_only && (result.empty() || !std::filesystem::is_regular_file(result))) {
        throw std::runtime_error("A validated --battle-config <snapshot.json> is required");
    }
    return result;
}

std::filesystem::path RecordsPathFromCommandLine(const std::filesystem::path& launch_directory) {
    ScopedArgv args("Cannot parse records directory");
    auto result = std::filesystem::current_path().parent_path().parent_path() / L"records";
    bool found = false;
    for (int index = 1; index < args.count; ++index) {
        if (std::wstring_view(args.argv[index]) != L"--records") continue;
        if (found || index + 1 == args.count) {
            throw std::runtime_error("Expected one --records <directory>");
        }
        result = args.argv[++index];
        if (result.empty()) throw std::runtime_error("Records directory is empty");
        if (result.is_relative()) result = launch_directory / result;
        found = true;
    }
    return result;
}

DevChannelOptions DevChannelOptionsFromCommandLine() {
    ScopedArgv args("Cannot parse Player command line");
    DevChannelOptions options;
    for (int index = 1; index < args.count; ++index) {
        const std::wstring_view arg(args.argv[index]);
        if (arg == L"--enable-battle-commands") {
            if (options.enable_commands) {
                throw std::runtime_error("Expected at most one --enable-battle-commands");
            }
            options.enable_commands = true;
        } else if (arg == L"--enable-diagnostics") {
            if (options.enable_diagnostics) {
                throw std::runtime_error("Expected at most one --enable-diagnostics");
            }
            options.enable_diagnostics = true;
        } else if (arg == L"--dev-port") {
            if (options.tcp_port != 0 || index + 1 == args.count) {
                throw std::runtime_error("Expected one --dev-port <1..65535>");
            }
            const wchar_t* port_wstr = args.argv[++index];
            wchar_t* end = nullptr;
            const unsigned long port_val = std::wcstoul(port_wstr, &end, 10);
            if (end == port_wstr || *end != L'\0' || port_val == 0 || port_val > 65535) {
                throw std::runtime_error("Invalid --dev-port value");
            }
            options.tcp_port = static_cast<std::uint16_t>(port_val);
            options.enable_commands = true;
            options.enable_diagnostics = true;
        } else if (arg == L"--pause-on-start") {
            options.pause_on_start = true;
        }
    }
    return options;
}

BattleConfiguration ReadBattleConfiguration(const std::filesystem::path& path) {
    auto raw = ReadJsonFile(path);
    const auto root = StrictJson::ParseRootObject(raw);
    const auto schema = StrictJson::Text(root, "schema");
    if (schema == "ark-sandbox-battle-v1") {
        return ReadSandboxBattleConfiguration(root, raw, path);
    }
    if (schema != BattleInputSchema) {
        throw std::runtime_error("Unsupported battle input schema: " + schema);
    }
    BattleConfiguration result;
    result.material_version = StrictJson::Text(root, "material_version");
    result.source_json = raw;
    std::istringstream source(raw);
    result.snapshot_sha256 = HashStream(source);
    result.source_manifest_sha256 = StrictJson::Text(root, "source_manifest_sha256");
    result.config_sha256 = StrictJson::Text(root, "config_sha256");
    result.catalog_sha256 = StrictJson::Text(root, "catalog_sha256");
    for (const auto* hash : {&result.config_sha256, &result.catalog_sha256, &result.source_manifest_sha256}) {
        if (!ValidSha256(*hash)) {
            throw std::runtime_error("Battle input identity is not SHA-256");
        }
    }
    const auto& stage = StrictJson::Get(root, "stage");
    result.stage_id = StrictJson::Text(stage, "id");
    result.stage_name = StrictJson::Text(stage, "name");
    result.stage_code = StrictJson::Text(stage, "code");
    result.level_id = StrictJson::Text(stage, "level_id");
    result.difficulty = StrictJson::Integer(stage, "difficulty");
    for (const auto& row : StrictJson::Array(root, "operators")) {
        result.operators.push_back(ReadOperator(row));
    }
    if (result.operators.empty()) {
        throw std::runtime_error("Battle input has no operators");
    }
    if (StrictJson::Has(root, "rune_packages")) {
        result.rune_packages = ReadRunePackages(root);
    }
    result.node_type = StrictJson::Integer(stage, "node_type");
    const auto& rogue = StrictJson::Get(root, "roguelike");
    result.topic_id = StrictJson::Text(rogue, "topic_id");
    result.seed = StrictJson::Integer(rogue, "seed");
    if (result.seed == std::numeric_limits<std::int32_t>::max()) {
        throw std::runtime_error("Roguelike seed cannot overflow its original secondary stream");
    }
    result.hp = StrictJson::Integer(rogue, "hp", 1);
    result.max_hp = StrictJson::Integer(rogue, "max_hp", 1);
    result.shield = StrictJson::Integer(rogue, "shield");
    result.gold = StrictJson::Integer(rogue, "gold");
    result.remain_population = StrictJson::Integer(rogue, "remain_population");
    if (result.hp > result.max_hp) throw std::runtime_error("Battle input HP exceeds max HP");
    for (const auto& row : StrictJson::Array(rogue, "relics")) result.relics.push_back(ReadRelic(row));
    const auto& squad = StrictJson::Get(rogue, "squad");
    if (!squad.is_null()) {
        result.squad = ReadRelic(squad);
        if (StrictJson::Has(squad, "relic_id") && StrictJson::Text(squad, "relic_id") != result.squad->id) {
            throw std::runtime_error("roguelike.squad.relic_id does not match the original squad id");
        }
    }

    const auto indexed_targets = [&](const Json& obj, std::string_view field,
                                     std::string_view indices_field) {
        std::vector<std::string> values;
        std::vector<std::size_t> indices;
        for (const auto& token : StrictJson::Array(obj, field)) {
            values.push_back(StrictJson::TextValue(token, field));
        }
        if (StrictJson::Has(obj, indices_field)) {
            const auto& raw_indices = StrictJson::Array(obj, indices_field);
            if (raw_indices.size() != values.size()) {
                throw std::runtime_error("Entry state operator_indices count does not match operators");
            }
            std::set<std::size_t> seen;
            for (std::size_t i = 0; i < values.size(); ++i) {
                const auto index = static_cast<std::size_t>(
                    StrictJson::IntegerValue(raw_indices[i], indices_field, 0));
                if (index >= result.operators.size() ||
                    result.operators[index].base_id != values[i] ||
                    !seen.insert(index).second) {
                    throw std::runtime_error(
                        "Entry state target slot index is invalid or repeated: " + values[i]);
                }
                indices.push_back(index);
            }
            return std::pair{std::move(values), std::move(indices)};
        }
        std::set<std::string> seen;
        for (const auto& id : values) {
            std::optional<std::size_t> matched;
            for (std::size_t i = 0; i < result.operators.size(); ++i) {
                if (result.operators[i].base_id == id) {
                    if (matched.has_value()) {
                        throw std::runtime_error(
                            "Ambiguous entry state target matches multiple configured operators: " + id);
                    }
                    matched = i;
                }
            }
            if (!matched.has_value() || !seen.insert(id).second) {
                throw std::runtime_error("Entry state target is not a distinct configured operator: " + id);
            }
            indices.push_back(*matched);
        }
        return std::pair{std::move(values), std::move(indices)};
    };

    const auto emergency_targets = [&](const Json& obj, std::string_view field) {
        std::map<std::string, std::size_t> configured_counts;
        for (const auto& op : result.operators) ++configured_counts[op.base_id];
        std::vector<std::string> values;
        std::map<std::string, std::size_t> seen_counts;
        for (const auto& token : StrictJson::Array(obj, field)) {
            auto id = StrictJson::TextValue(token, field);
            const auto found = configured_counts.find(id);
            if (found == configured_counts.end() || ++seen_counts[id] > found->second) {
                throw std::runtime_error("Entry state target is not a distinct configured operator: " + id);
            }
            values.push_back(std::move(id));
        }
        return values;
    };

    if (StrictJson::Has(rogue, "topic_entry")) {
        const auto& entry = StrictJson::Get(rogue, "topic_entry");
        if (StrictJson::Has(entry, "scrap_inventory")) {
            const auto& inventory = StrictJson::Get(entry, "scrap_inventory");
            const auto& value = StrictJson::Get(inventory, "value");
            result.topic_entry.scrap_inventory = ScrapInventoryInput{
                StrictJson::Integer(inventory, "count"),
                StrictJson::Integer(inventory, "limit"),
                value.is_null() ? std::nullopt : std::optional{StrictJson::Integer(inventory, "value")}
            };
        }
        if (StrictJson::Has(entry, "wind_direction")) {
            auto wind = StrictJson::Text(entry, "wind_direction");
            if (wind != "UP" && wind != "RIGHT" && wind != "DOWN" && wind != "LEFT") {
                throw std::runtime_error("Invalid storm direction");
            }
            result.topic_entry.wind_direction = std::move(wind);
        }
        if (StrictJson::Has(entry, "outer_buffs")) {
            result.topic_outer_buffs = ReadGeneratedEffects(entry, "outer_buffs", true);
        }
        if (StrictJson::Has(entry, "enemy_hp_ratios")) {
            std::set<std::string> enemies;
            for (const auto& row : StrictJson::Array(entry, "enemy_hp_ratios")) {
                auto id = StrictJson::Text(row, "id");
                const auto ratio = StrictJson::Number(row, "ratio");
                if (ratio < 0.0f || ratio > 1.0f || !enemies.insert(id).second) {
                    throw std::runtime_error("Invalid or repeated enemy HP ratio: " + id);
                }
                result.enemy_hp_ratios.emplace_back(std::move(id), ratio);
            }
        }
        if (StrictJson::Has(entry, "temporary_operators")) {
            std::set<std::int32_t> instance_ids;
            for (const auto& row : StrictJson::Array(entry, "temporary_operators")) {
                const auto instance_id = StrictJson::Integer(row, "player_instance_id", 1);
                if (static_cast<std::size_t>(instance_id) <= result.operators.size() ||
                    !instance_ids.insert(instance_id).second) {
                    throw std::runtime_error("Temporary operator instance ID conflicts with the battle roster");
                }
                result.temporary_operators.push_back({ReadOperator(row), instance_id});
            }
        }
    }

    if (StrictJson::Has(rogue, "generated_effects")) {
        const auto& effects = StrictJson::Get(rogue, "generated_effects");
        const auto mode = StrictJson::Has(effects, "source_mode")
            ? StrictJson::Text(effects, "source_mode") : "reconstructed";
        if (StrictJson::Text(effects, "schema") != "arkstudio-background-effects-v1" ||
            StrictJson::Text(effects, "rule_set").empty() ||
            (mode != "reconstructed" && mode != "original_entry")) {
            throw std::runtime_error("Unsupported generated background effect schema or source mode");
        }
        const bool original_entry = (mode == "original_entry");
        result.generated_effects = GeneratedEffectsInput{
            ReadGeneratedEffects(effects, "outer_buffs", original_entry),
            ReadGeneratedEffects(effects, "runes"),
            original_entry};
        if (original_entry && !result.generated_effects->runes.empty()) {
            throw std::runtime_error("Original roguelike entry effects cannot include reconstructed runes");
        }
    }

    if (StrictJson::Has(rogue, "entry")) {
        const auto& entry = StrictJson::Get(rogue, "entry");
        if (StrictJson::Has(entry, "initial_cost")) {
            result.entry.initial_cost = StrictJson::Integer(entry, "initial_cost", 0);
        }
        result.entry.emergency_operators = emergency_targets(entry, "emergency_operators");
        if (StrictJson::Has(entry, "box_layout")) {
            const auto& layout = StrictJson::Get(entry, "box_layout");
            if (StrictJson::Text(layout, "stage_id") != result.stage_id) {
                throw std::runtime_error("Box layout belongs to another stage");
            }
            result.entry.boxes.emplace();
            if (StrictJson::Has(layout, "replace_types")) {
                for (const auto& token : StrictJson::Array(layout, "replace_types")) {
                    if (!result.entry.replaced_box_types.insert(
                            StrictJson::TextValue(token, "replace_types")).second) {
                        throw std::runtime_error("Repeated original box replacement type");
                    }
                }
            }
            for (const auto& row : StrictJson::Array(layout, "boxes")) {
                EntryStateInput::Box box{
                    StrictJson::Text(row, "type"),
                    StrictJson::Text(row, "source_level_id"),
                    StrictJson::Text(row, "source_field"),
                    StrictJson::Text(row, "source_alias"),
                    StrictJson::TextValue(StrictJson::Get(row, "branch_id"), "branch_id", true),
                    StrictJson::Integer(row, "row"),
                    StrictJson::Integer(row, "col")};
                if (box.source_field != "predefines" && box.source_field != "hardPredefines") {
                    throw std::runtime_error("Unknown original box source field");
                }
                result.entry.replaced_box_types.insert(box.type);
                result.entry.boxes->push_back(std::move(box));
            }
        }
        if (StrictJson::Has(entry, "special_enemies")) {
            const auto& selection = StrictJson::Get(entry, "special_enemies");
            for (const auto& event : StrictJson::Array(selection, "events")) {
                if (StrictJson::Text(selection, "stage_id") != result.stage_id) {
                    throw std::runtime_error("Special enemy selection belongs to another stage");
                }
                const auto id = StrictJson::TextValue(event, "events");
                if (!result.entry.special_enemy_events.insert(id).second) {
                    throw std::runtime_error("Repeated special enemy event");
                }
            }
        }
        std::set<std::string> seen;
        for (const auto& row : StrictJson::Array(entry, "char_buffs")) {
            auto [ops, op_indices] = indexed_targets(row, "operators", "operator_indices");
            CharacterBuffInput buff{StrictJson::Text(row, "id"), std::move(ops), std::move(op_indices)};
            if (buff.operators.empty() || !seen.insert(buff.id).second) {
                throw std::runtime_error("Entry state character buff has no targets or repeats an ID");
            }
            result.entry.char_buffs.push_back(std::move(buff));
        }
        if (StrictJson::Has(entry, "random_targets")) {
            std::set<std::pair<std::int32_t, std::int32_t>> keys;
            for (const auto& row : StrictJson::Array(entry, "random_targets")) {
                auto [ops, op_indices] = indexed_targets(row, "operators", "operator_indices");
                RandomTargetInput selection{
                    StrictJson::Text(row, "feature_key"), std::move(ops), std::move(op_indices),
                    StrictJson::Integer(row, "relic_index"), StrictJson::Integer(row, "feature_index")};
                if ((selection.feature_key != "char_random_target_attribute" &&
                     selection.feature_key != "layer_char_random_target_attribute") ||
                    selection.operators.size() != 1 || selection.relic_index < 0 ||
                    static_cast<std::size_t>(selection.relic_index) >= result.relics.size() ||
                    selection.feature_index < 0 ||
                    !keys.insert({selection.relic_index, selection.feature_index}).second) {
                    throw std::runtime_error("Unsupported or repeated original random target selection");
                }
                result.entry.random_targets.push_back(std::move(selection));
            }
        }
    }
    return result;
}

PreparedResources ReadPreparedResources(const std::filesystem::path& path,
                                        const std::filesystem::path& data_directory,
                                        void* log) {
    const auto started = GetTickCount64();
    const auto root = StrictJson::ParseRootObject(ReadJsonFile(path));
    if (StrictJson::Text(root, "schema") != PreparedResourcesSchema) {
        throw std::runtime_error("Prepared resource inventory schema is unsupported");
    }
    const auto& profile = StrictJson::Get(root, "runtime_profile");
    constexpr std::array fields{
        std::pair{"profile_id", RuntimeProfileId},
        std::pair{"binary_pe_sha256", RuntimeBinaryPeSha256},
        std::pair{"metadata_sha256", RuntimeMetadataSha256},
    };
    for (const auto& [field, expected] : fields) {
        if (StrictJson::Text(profile, field) != expected) {
            throw std::runtime_error(std::string("Unsupported prepared runtime_profile.") +
                field + " (expected " + std::string(expected) + ")");
        }
    }
    const auto runtime_started = GetTickCount64();
    VerifyRuntimeFiles(data_directory.parent_path());
    const auto runtime_ms = GetTickCount64() - runtime_started;

    PreparedResources result;
    result.material_version = StrictJson::Text(root, "material_version");
    if (StrictJson::Has(root, "scene_pairs_output")) {
        const auto text = StrictJson::Text(root, "scene_pairs_output");
        if (text.empty() || text.find('\0') != text.npos || text.find_first_of("\r\n") != text.npos) {
            throw std::runtime_error("scene_pairs_output must be an absolute path without control characters");
        }
        auto output = PathFromUtf8(text);
        if (!output.is_absolute()) {
            throw std::runtime_error("scene_pairs_output must be an absolute path without control characters");
        }
        result.scene_pairs_output = std::move(output);
    }
    result.state_root = std::filesystem::canonical(PathFromUtf8(StrictJson::Text(root, "state_root")));
    const auto expected_state = std::filesystem::canonical(data_directory.parent_path().parent_path().parent_path());
    if (result.state_root != expected_state) {
        throw std::runtime_error("Resource state root differs from runtime");
    }
    result.resource_root = std::filesystem::canonical(PathFromUtf8(StrictJson::Text(root, "resource_root")));
    const auto relative_root = result.resource_root.lexically_relative(result.state_root / "cache" / "player-resources");
    if (relative_root.empty() || relative_root.is_absolute() || *relative_root.begin() == L"..") {
        throw std::runtime_error("Shared resource root is outside the managed store");
    }
    result.store_id = StrictJson::Text(root, "store_id");
    if (result.store_id.size() != 64) throw std::runtime_error("Invalid shared store identity");
    result.source_manifest_sha256 = StrictJson::HasNonNull(root, "source_manifest_sha256")
        ? StrictJson::TextValue(StrictJson::Get(root, "source_manifest_sha256"), "source_manifest_sha256", true) : "";
    result.catalog_sha256 = StrictJson::HasNonNull(root, "catalog_sha256")
        ? StrictJson::TextValue(StrictJson::Get(root, "catalog_sha256"), "catalog_sha256", true) : "";
    for (const auto& token : StrictJson::Array(root, "selected_paths")) {
        result.paths.insert(ResourcePath(token));
    }
    for (const auto& token : StrictJson::Array(root, "initial_snapshots")) {
        result.initial_snapshots.insert(StrictJson::TextValue(token, "initial_snapshots"));
    }
    if (result.paths.empty()) {
        throw std::runtime_error("Prepared resource inventory is empty");
    }
    const auto& files = StrictJson::Array(root, "files");
    if (files.empty()) throw std::runtime_error("Prepared resources have no converted file identities");
    constexpr std::string_view prefix = "Arknights_Data/";
    std::vector<FileVerification> checks;
    checks.reserve(files.size());
    for (const auto& row : files) {
        const auto relative = StrictJson::Text(row, "path");
        if (!relative.starts_with(prefix) || !result.paths.contains(relative)) {
            throw std::runtime_error("Prepared file is outside the selected resource inventory: " + relative);
        }
        const auto file = InventoryFile(result, data_directory, relative, StrictJson::Text(row, "storage"));
        const auto hash = StrictJson::Text(row, "sha256");
        checks.push_back({file, static_cast<std::uintmax_t>(StrictJson::Integer(row, "bytes")), hash, relative});
        if (!result.file_hashes.emplace(relative, hash).second) {
            throw std::runtime_error("Duplicate prepared runtime file: " + relative);
        }
    }
    const auto files_started = GetTickCount64();
    VerifyInventory(checks, "Prepared runtime file identity mismatch: ");
    const auto files_ms = GetTickCount64() - files_started;
    BindResourceManifest(result);
    StartupTiming(log, "prepared_resources_verified", started,
        " runtime_ms=" + std::to_string(runtime_ms) + " files_ms=" + std::to_string(files_ms) +
        " files=" + std::to_string(checks.size()));
    return result;
}

PreparedResources ExtendPreparedResources(const std::filesystem::path& record,
                                          const std::filesystem::path& data_directory,
                                          const PreparedResources& current) {
    const auto root = StrictJson::ParseRootObject(ReadJsonFile(record));
    if (StrictJson::Text(root, "schema") != "arkstudio-resource-delta-v1") {
        throw std::runtime_error("Unsupported resource delta schema");
    }
    CheckVersion(root, current.material_version);
    if (StrictJson::Text(root, "store_id") != current.store_id) {
        throw std::runtime_error("Resource delta belongs to another shared store");
    }
    if (StrictJson::Text(root, "source_manifest_sha256") != current.source_manifest_sha256 ||
        StrictJson::Text(root, "catalog_sha256") != current.catalog_sha256) {
        throw std::runtime_error("Resource delta differs from the fixed version or catalog");
    }
    auto next = current;
    constexpr std::string_view prefix = "Arknights_Data/";
    std::vector<FileVerification> checks;
    for (const auto& row : StrictJson::Array(root, "files")) {
        auto relative = StrictJson::Text(row, "path");
        if (!relative.starts_with(prefix) || relative.find("..") != relative.npos ||
            relative.find_first_of("\\:") != relative.npos) {
            throw std::runtime_error("Invalid delta file path");
        }
        auto hash = StrictJson::Text(row, "sha256");
        const auto found = current.file_hashes.find(relative);
        if (found != current.file_hashes.end() && found->second != hash) {
            throw std::runtime_error("Resource delta attempts to replace an existing file: " + relative);
        }
        if (StrictJson::Text(row, "storage") != "resource") {
            throw std::runtime_error("Runtime files cannot be added to a running Player");
        }
        const auto file = InventoryFile(current, data_directory, relative, "resource");
        checks.push_back({file, static_cast<std::uintmax_t>(StrictJson::Integer(row, "bytes")), hash, relative});
        next.paths.insert(relative);
        next.file_hashes[relative] = std::move(hash);
    }
    VerifyInventory(checks, "Resource delta file identity mismatch: ");
    BindResourceManifest(next, &current);
    return next;
}

BattleConfiguration ReadPreparedBattle(const std::filesystem::path& record,
                                       const PreparedResources& resources) {
    const auto raw = ReadJsonFile(record);
    const auto root = StrictJson::ParseRootObject(raw);
    const auto schema = StrictJson::Text(root, "schema");
    if (schema == "ark-sandbox-battle-v1") {
        return ReadSandboxBattleConfiguration(root, raw, record);
    }
    if (schema == "arkstudio-prepared-battle-v1") {
        return ReadPreparedBattleData(record, resources, root);
    }
    throw std::runtime_error("Unsupported prepared battle schema: " + schema);
}

}  // namespace ark
