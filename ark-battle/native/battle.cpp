#include "battle.h"

#include "battle_hooks.h"
#include "bootstrap.h"
#include "configuration.h"
#include "custom_manifest.h"
#include "custom_map/custom_map_system.h"
#include "custom_map/empty_battle_scene.h"
#include "custom_runtime.h"
#include "custom_stage_system.h"
#include "frame_capture.h"
#include "il2cpp.h"
#include "il2cpp_helpers.h"
#include "native_bindings.h"
#include "native_util.h"
#include "script_engine.h"
#include "unity_helpers.h"

#include <nlohmann/json.hpp>

#include <algorithm>
#include <array>
#include <charconv>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <cwchar>
#include <filesystem>
#include <fstream>
#include <functional>
#include <initializer_list>
#include <limits>
#include <optional>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

namespace ark {
namespace {

const char* FailurePluginTypeName(std::string_view topic_id) noexcept {
    if (topic_id == "rogue_6") return "UIRoguelikePluginRL06";
    return nullptr;
}

using il2cpp::Class;
using il2cpp::Object;

constexpr ULONGLONG kResourceGatherTimeoutMs = 120000;

std::string Utf8(const std::filesystem::path& path) {
    return util::PathToGenericUtf8(path);
}

std::filesystem::path UnityResourceRoot(const std::filesystem::path& root) {
    // Unity's asset-bundle loader can fail on long paths even when the host can read them.
    // Only substitute 8.3 short paths when they keep the longest nested AutoChess sub-scene
    // path (~180 chars) under MAX_PATH (260); otherwise keep the canonical path so \\?\ works.
    auto value = root.native();
    if (value.size() >= 75) {
        const auto size = GetShortPathNameW(root.c_str(), nullptr, 0);
        if (size != 0) {
            std::wstring alias(size, L'\0');
            const auto written = GetShortPathNameW(root.c_str(), alias.data(), size);
            if (written != 0 && written < size && written < value.size() && written < 75) {
                alias.resize(written);
                value = std::move(alias);
            }
        }
    }
    if (value.starts_with(L"\\\\?\\UNC\\")) {
        value.replace(0, 8, L"\\\\");
    } else if (value.starts_with(L"\\\\?\\")) {
        value.erase(0, 4);
    }
    return value;
}

template <typename T>
T ReadBox(il2cpp::Runtime& runtime, Object* value) {
    return engine::Unbox<T>(runtime, value);
}

bool IsInteractivePlayWindow() noexcept {
    static const bool cached = []() {
        const wchar_t* cmd = GetCommandLineW();
        if (cmd == nullptr) return true;
        return std::wcsstr(cmd, L"-batchmode") == nullptr &&
               std::wcsstr(cmd, L"-nographics") == nullptr &&
               std::wcsstr(cmd, L"--dev-port") == nullptr;
    }();
    return cached;
}

}  // namespace

struct BattleStartup::Impl {
    HANDLE log = nullptr;
    il2cpp::Runtime* runtime = nullptr;
    BattleStartupState state = BattleStartupState::Idle;
    BattleConfiguration configuration;
    PreparedResources prepared_resources;
    std::filesystem::path records_directory;
    std::string record_identity;
    std::string session_started_utc;
    ULONGLONG session_started_ms = 0;
    std::uint64_t last_recorded_session = 0;
    std::string last_record_path;
    std::string_view last_recorded_outcome;
    std::string request_error;
    std::string step = "idle";
    std::string error;
    std::filesystem::path data_directory;
    enum class RootLifetime { Environment, Session, Cleanup };
    RootLifetime root_lifetime = RootLifetime::Environment;
    std::vector<il2cpp::RootHandle> environment_roots;
    std::vector<Object*> environment_objects;
    std::vector<il2cpp::RootHandle> session_roots;
    std::vector<il2cpp::RootHandle> cleanup_roots;
    std::vector<il2cpp::ScopedRoot> external_bundle_roots;
    Object* game_flow = nullptr;
    Object* pool_template = nullptr;
    Object* pool_root = nullptr;
    Object* presentation_query = nullptr;
    Object* lua_chunk_name = nullptr;
    Object* cleanup_wait = nullptr;
    Object* cleanup_wrapped_routine = nullptr;
    Object* cleanup_operation = nullptr;
    bool cleanup_running = false;
    bool environment_ready = false;
    bool presentation_services_ready = false;
    bool presentation_complete = false;
    bool failure_confirmation_ready = false;
    bool restart_after_cleanup = false;
    static constexpr std::uint32_t kFastCleanupFullGcInterval = 8;
    bool fast_opening_requested = false;
    bool fast_opening_triggered = false;
    bool fast_opening_fx_pending = false;
    bool fast_cleanup_requested = false;
    bool active_cleanup_is_fast = false;
    std::uint32_t fast_cleanup_streak = 0;
    std::string gc_baseline_scene_key;
    std::uint64_t session_number = 0;
    std::uint64_t update_number = 0;
    std::uint64_t cleanup_requested_at = 0;
    ULONGLONG cleanup_started_ms = 0;
    std::size_t cleanup_step = 0;
    Object* global_initializer = nullptr;
    Object* lua_environment = nullptr;
    Object* controller = nullptr;
    Object* prepared_input = nullptr;
    Object* collector = nullptr;
    Object* pool_asset_loader = nullptr;
    Object* gather_wait = nullptr;
    Object* gather_wrapped_routine = nullptr;
    Object* sub_scene_wait = nullptr;
    Object* sub_scene_wrapped_routine = nullptr;
    Object* multi_scene_holder = nullptr;
    Object* additive_ui_operation = nullptr;
    Object* scene_operation = nullptr;
    bool bootstrap_empty_scene_pending = false;
    bool custom_map_use_native_scene = false;
    ULONGLONG gather_started_ms = 0;
    ULONGLONG autochess_connect_started_ms = 0;
    ULONGLONG cooperate_connect_started_ms = 0;
    bool gather_running = false;
    bool sub_scene_running = false;
    bool autochess_service_started = false;
    bool cooperate_service_started = false;
    bool finish_hook_installed = false;
    bool seed_hook_installed = false;
    bool random_target_hook_installed = false;
    bool random_targets_confirmed = false;
    bool battle_input_ready = false;
    bool opening_confirmed = false;
    std::size_t service_step = 0;
    std::size_t table_index = 0;
    std::size_t input_step = 0;

    ~Impl() {
        for (auto& root : external_bundle_roots) {
            root.Detach();
        }
    }

    Object* KeepEnvironment(Object* object) {
        if (object != nullptr && std::find(environment_objects.begin(),
                environment_objects.end(), object) == environment_objects.end()) {
            environment_roots.push_back(runtime->Root(object));
            environment_objects.push_back(object);
        }
        return object;
    }

    Object* Keep(Object* object) {
        if (root_lifetime == RootLifetime::Environment) {
            return KeepEnvironment(object);
        }
        if (object != nullptr) {
            auto& handles = root_lifetime == RootLifetime::Session ? session_roots : cleanup_roots;
            handles.push_back(runtime->Root(object));
        }
        return object;
    }

    void ReleaseRoots(std::vector<il2cpp::RootHandle>& handles) {
        for (auto iterator = handles.rbegin(); iterator != handles.rend(); ++iterator) {
            runtime->Unroot(*iterator);
        }
        handles.clear();
    }

    void UnloadExternalBundles() noexcept {
        if (!runtime) {
            for (auto& root : external_bundle_roots) root.Detach();
            external_bundle_roots.clear();
            return;
        }
        for (auto it = external_bundle_roots.rbegin(); it != external_bundle_roots.rend(); ++it) {
            try {
                if (Object* ab = it->Get()) {
                    bool unload_all = true;
                    Token(ab, native::MethodId::AssetBundleUnload, {&unload_all});
                }
            } catch (const std::exception& err) {
                PlayerLog(log, "external_bundle_unload_error=" + std::string(err.what()));
            }
            it->Reset();
        }
        external_bundle_roots.clear();
    }

    bool IsAlive(Object* object) const {
        return unity::IsAlive(*runtime, object);
    }

    Class* Type(std::string_view namesp, std::string_view name,
                std::string_view image = "Assembly-CSharp") const {
        return runtime->FindClass(namesp, name, image);
    }

    Object* Call(Object* object, std::string_view name,
                 std::initializer_list<void*> arguments = {}) const {
        std::vector<void*> values(arguments);
        return runtime->Call(object, name, values);
    }

    Object* Static(Class* type, std::string_view name,
                   std::initializer_list<void*> arguments = {}) const {
        std::vector<void*> values(arguments);
        return runtime->CallStatic(type, name, values);
    }

    Object* Token(Object* object, native::MethodId binding,
                  std::initializer_list<void*> arguments = {}) const {
        std::vector<void*> values(arguments);
        return runtime->Call(object, runtime->FindBoundMethod(binding), values);
    }

    Object* Instance(std::string_view namesp, std::string_view name,
                     std::string_view image = "Assembly-CSharp") {
        auto* result = Static(Type(namesp, name, image), "get_instance");
        if (result == nullptr) {
            throw std::runtime_error("Original singleton is unavailable: " +
                                     std::string(namesp) + "." + std::string(name));
        }
        return Keep(result);
    }

    Object* String(std::string_view value) {
        return Keep(runtime->NewString(value));
    }

    std::string OptionalString(Object* value) {
        return value == nullptr ? std::string{} : runtime->ReadString(value);
    }

    Object* New(Class* type, bool construct = true) {
        return Keep(runtime->New(type, construct));
    }

    Object* NewField(Object* owner, std::string_view field, bool construct = true) {
        return New(runtime->FieldClass(runtime->GetObjectClass(owner), field), construct);
    }

    void SetReference(Object* owner, std::string_view field, Object* value) const {
        runtime->SetField(owner, field, value);
    }

    void SetText(Object* owner, std::string_view field, std::string_view value) {
        SetReference(owner, field, String(value));
    }

    void SetValue(Object* owner, std::string_view field, Object* boxed) const {
        const auto size = runtime->ValueSize(runtime->GetObjectClass(boxed));
        runtime->SetField(owner, field, runtime->Unbox(boxed), size);
    }

    void EmptyCollection(Object* owner, std::string_view field) {
        SetReference(owner, field, NewField(owner, field));
    }

    std::int32_t Enum(std::string_view namesp, std::string_view name,
                      std::string_view member,
                      std::string_view image = "Assembly-CSharp") const {
        return runtime->GetStaticField<std::int32_t>(Type(namesp, name, image), member);
    }

    Object* PersistentBundleKey(Object* name) {
        return Token(nullptr, native::MethodId::ResolveBundleOriginName, {Call(name, "ToLower")});
    }

    // Only the file inventory changes here; the original name/dependency index
    // and loaded bundle records retain their process lifetime.
    Object* BuildPersistentInventory(const PreparedResources& resources, Object* lookup = nullptr) {
        auto* persistent_info = New(Type("Torappu.Resource", "PersistentResInfo"));
        SetText(persistent_info, "manifestName", resources.manifest_name);
        SetText(persistent_info, "manifestVersion", resources.manifest_format);
        auto* packages = NewField(persistent_info, "abInfos");
        SetReference(persistent_info, "abInfos", packages);
        EmptyCollection(persistent_info, "delete");

        const auto bundle_directory = resources.resource_root / "PersistentData" / "Bundles";
        if (!std::filesystem::is_regular_file(bundle_directory / PathFromUtf8(resources.manifest_name))) {
            throw std::runtime_error("Prepared current resource manifest is missing");
        }
        constexpr std::string_view prefix = "Arknights_Data/PersistentData/Bundles/";
        for (const auto& [relative, hash] : resources.file_hashes) {
            (void)hash;
            if (!relative.starts_with(prefix)) continue;
            const auto name = relative.substr(prefix.size());
            const auto extension = PathFromUtf8(name).extension();
            if (extension != L".ab" && extension != L".bin") continue;
            const auto bytes = std::filesystem::file_size(bundle_directory / PathFromUtf8(name));
            if (bytes > static_cast<std::uintmax_t>(std::numeric_limits<std::int64_t>::max())) {
                throw std::runtime_error("Prepared bundle size exceeds Int64");
            }
            auto* info = New(Type("Torappu.Resource", "HotUpdateInfo+ABInfo"), false);
            SetText(info, "name", name);
            const auto size = static_cast<std::int64_t>(bytes);
            runtime->SetField(info, "abSize", size);
            runtime->SetField(info, "totalSize", size);
            Call(packages, "Add", {runtime->Unbox(info)});
            if (lookup != nullptr) {
                auto* key = PersistentBundleKey(String(name));
                Call(lookup, "set_Item", {key, runtime->Unbox(info)});
            }
        }
        return persistent_info;
    }

    void InitializeResourcePaths() {
        // Only Unity sees the link. Verification and resource deltas keep the canonical store.
        const auto& verified_root = prepared_resources.resource_root;
        const auto link = data_directory.parent_path() / L"resources";
        std::error_code link_error;
        std::filesystem::path access_root = link.native().size() < verified_root.native().size() &&
            std::filesystem::equivalent(link, verified_root, link_error) ? link : verified_root;
        wchar_t env_alias[MAX_PATH]{};
        const DWORD alias_len = GetEnvironmentVariableW(L"ARK_UNITY_RESOURCE_ALIAS", env_alias, MAX_PATH);
        if (alias_len > 0 && alias_len < MAX_PATH) {
            std::filesystem::path alias_path(env_alias);
            std::error_code alias_err;
            if (alias_path.native().size() < access_root.native().size() &&
                std::filesystem::equivalent(alias_path, verified_root, alias_err)) {
                access_root = std::move(alias_path);
            }
        }
        const auto unity_root = UnityResourceRoot(access_root);
        auto* paths = Type("Torappu", "RuntimePaths", "Torappu.Common");
        auto* streaming = String(Utf8(unity_root / "StreamingAssets"));
        auto* persistent = String(Utf8(unity_root / "PersistentData"));
        runtime->SetStaticField(paths, "s_streamingAssetsPath", streaming);
        runtime->SetStaticField(paths, "s_persistentDataPath", persistent);
        runtime->SetStaticField(paths, "s_persistentRootPath", persistent);

        auto* persistent_info = BuildPersistentInventory(prepared_resources);
        runtime->SetStaticField(Type("Torappu.Resource", "PersistentResInfoEntry"),
                                "s_info", persistent_info);

        // 读取真实底包清单；原版用它与离线转换清单比较启动必备包。
        auto* streaming_entry = Instance("Torappu.Resource", "StreamingHotUpdateInfo");
        // 原版 _Path 的缓存独立于 RuntimePaths，在首次读取前绑定共享清单。
        SetText(streaming_entry, "m_path", Utf8(unity_root /
            "StreamingAssets" / "AB" / "Windows" / "hot_update_list.json"));
        Object* streaming_info = nullptr;
        Object* streaming_error = nullptr;
        if (!ReadBox<bool>(*runtime, Call(streaming_entry, "GetOrLoadImmediately",
                                          {&streaming_info, &streaming_error})) ||
            streaming_info == nullptr) {
            throw std::runtime_error("Original streaming hot-update manifest could not be read");
        }
        Keep(streaming_info);

        auto* options = Instance("Torappu.Resource", "ResourceOptions", "Torappu.Common");
        const auto mode = Enum("Torappu.Resource", "ResourceOptions+Mode", "PRODUCTION",
                               "Torappu.Common");
        runtime->SetField(options, "_mode", mode);
        Static(Type("Torappu.Resource", "ResourceManagerEntry"), "SetImplementation");
        Static(Type("Torappu.Resource", "ResourceManager", "Torappu.Common"), "InitIfNot");
        auto* manager = Instance("Torappu.Resource.AB", "ABResourceManager");
        auto* router = Call(manager, "get_router");
        // Fixed-version GenerateStreamingResPath reads Application directly (45171).
        // Bind the original router's actual roots before any ordinary asset request.
        Call(router, "set_streamingResPath", {String(Utf8(
            unity_root / "StreamingAssets" / "AB" / "Windows"))});
        Call(router, "set_persistentResPath", {String(Utf8(
            unity_root / "PersistentData" / "Bundles"))});
        if (!ReadBox<bool>(*runtime, Call(manager, "get_inited"))) {
            throw std::runtime_error("Original ABResourceManager did not initialize");
        }
        if (Call(manager, "get_resManifest") == nullptr) {
            throw std::runtime_error("Original ABResourceManager did not load a resource manifest");
        }
        if (runtime->GetField<bool>(manager, "isStreamingManifest")) {
            throw std::runtime_error(
                "Original resource validation rejected the prepared current manifest and selected the base manifest");
        }
    }

    Object* EnsurePersistentService(Class* type, std::string_view qualified_name,
                                    std::string_view object_name) {
        auto* existing = runtime->GetStaticField<Object*>(type, "s_instance");
        if (existing != nullptr) {
            return Keep(existing);
        }
        auto* game_object_type = Type("UnityEngine", "GameObject", "UnityEngine.CoreModule");
        auto* services = New(game_object_type);
        Call(services, "set_name", {String(object_name)});
        auto* reflection_type = Static(Type("System", "Type", "mscorlib"),
                                       "GetType", {String(qualified_name)});
        if (reflection_type == nullptr) {
            throw std::runtime_error("Unity service reflection type is unavailable: " +
                                     std::string(qualified_name));
        }
        // 固定原版 GameObject.Internal_AddComponentWithType(System.Type)。
        auto* component = Keep(Token(services, native::MethodId::AddComponent,
                                      {reflection_type}));
        if (component == nullptr) {
            throw std::runtime_error("Unity did not create the service: " +
                                     std::string(qualified_name));
        }
        Static(Type("UnityEngine", "Object", "UnityEngine.CoreModule"),
               "DontDestroyOnLoad", {services});
        if (runtime->GetStaticField<Object*>(type, "s_instance") != component) {
            throw std::runtime_error("Unity service Awake did not register the singleton: " +
                                     std::string(qualified_name));
        }
        return component;
    }

    void InitializeGlobalInterfaces() {
        // 宿主已替换原版 Awake，阻断其 SDK、崩溃上报和热更新初始化。
        global_initializer = EnsurePersistentService(Type("Torappu", "GlobalInitializerAndUpdater"),
            "Torappu.GlobalInitializerAndUpdater, Assembly-CSharp", "ArkStudioPlayer.PublicServices");
        Call(global_initializer, "_InitAPPDefaultCulture");
        Static(Type("Torappu", "GlobalInitializerAndUpdater"), "_SetInstanceToBaseAssemblies",
               {global_initializer});

        game_flow = EnsurePersistentService(Type("Torappu", "GameFlowController"),
            "Torappu.GameFlowController, Assembly-CSharp", "ArkStudioPlayer.SceneFlow");

        auto* time = Instance("Torappu", "TimeManager", "Torappu.Common");
        auto* time_options = New(Type("Torappu", "TimeManager+Options", "Torappu.Common"), false);
        // 同 SHA 原版 _DoInitInAwake 在 0x181ba5b25/2d 传入这两个值。
        runtime->SetField(time_options, "maxDeltaTimeRate", std::int32_t{15});
        runtime->SetField(time_options, "roughLogicRate", std::int32_t{30});
        Call(time, "Init", {runtime->Unbox(time_options)});

        auto* dynamic = Instance("Torappu.Config", "DynamicConfig");
        if (!ReadBox<bool>(*runtime, Call(dynamic, "Load"))) {
            throw std::runtime_error("Original DynamicConfig.Load failed");
        }
    }

    bool LoadNextTable() {
        struct Table {
            std::string_view namesp;
            std::string_view name;
        };
        static constexpr std::array tables{
            Table{"Torappu", "CharacterDB"}, Table{"Torappu", "CharMetaDB"},
            Table{"Torappu", "CharMasterDB"},
            Table{"Torappu", "CharPatchDB"}, Table{"Torappu", "FavorDB"},
            Table{"Torappu", "BattleUniEquipDB"},
            Table{"Torappu", "SkillDB"}, Table{"Torappu", "RangeDB"},
            Table{"Torappu", "SkinDB"}, Table{"Torappu", "EnemyDB"},
            Table{"Torappu", "EnemyHandBookDB"},
            Table{"Torappu", "TokenDB"},
            Table{"Torappu", "UniEquipDB"}, Table{"Torappu.Battle", "BattleMiscDB"},
            Table{"Torappu.Battle", "LevelScriptDB"}, Table{"Torappu", "StageDB"},
            Table{"Torappu", "CharWordDB"}, Table{"Torappu", "HandbookInfoDB"},
            Table{"Torappu.Audio.Middleware.Data", "TorappuAudioDB"},
            Table{"Torappu.Battle", "BuffDB"}, Table{"Torappu.Battle", "BuffTemplateDB"},
            Table{"Torappu.Battle", "EPBreakBuffDB"}, Table{"Torappu", "GameDataConstsDB"},
            Table{"Torappu", "InitTextDB"}, Table{"Torappu", "MainTextDB"},
            Table{"Torappu", "DisplayMetaDB"},
        };
        if (table_index == tables.size()) {
            return true;
        }
        const auto& entry = tables[table_index];
        step = "load_table:" + std::string(entry.name);
        const bool measure_gc = entry.name == "BuffTemplateDB";
        auto* gc = measure_gc ? Type("System", "GC", "mscorlib") : nullptr;
        bool force_collection = false;
        std::int32_t generation = 0;
        const auto heap_bytes = [&] {
            return ReadBox<std::int64_t>(*runtime, Static(gc, "GetTotalMemory", {&force_collection}));
        };
        const auto collections = [&] {
            return ReadBox<std::int32_t>(*runtime, Static(gc, "CollectionCount", {&generation}));
        };
        const auto heap_before = measure_gc ? heap_bytes() : 0;
        const auto collections_before = measure_gc ? collections() : 0;
        const auto started = GetTickCount64();
        auto* table = Instance(entry.namesp, entry.name);
        if (!ReadBox<bool>(*runtime, Static(Type("Torappu.DB", "DBLoader"), "LoadTable", {table}))) {
            throw std::runtime_error("Original DBLoader.LoadTable failed: " + std::string(entry.name));
        }
        if (measure_gc) {
            StartupTiming(log, step, started, " heap_before_bytes=" + std::to_string(heap_before) +
                " heap_after_bytes=" + std::to_string(heap_bytes()) +
                " gen0_collections=" + std::to_string(collections() - collections_before));
        } else {
            StartupTiming(log, step, started);
        }
        ++table_index;
        return table_index == tables.size();
    }

    void LoadServiceTables() {
        const auto started = GetTickCount64();
        while (!LoadNextTable()) {}
        StartupTiming(log, "load_service_tables_done", started);
    }

    void ExportScenePairs(const std::filesystem::path& path) {
        step = "export_scene_pairs";
        auto* data = Keep(Static(Type("Torappu.Battle", "BattleMiscDB"), "get_data"));
        auto* pairs = data == nullptr ? nullptr : Keep(runtime->GetField<Object*>(data, "levelScenePairs"));
        if (pairs == nullptr) {
            throw std::runtime_error("Original BattleMiscDB.levelScenePairs is unavailable");
        }
        auto* serialized = Keep(Token(nullptr, native::MethodId::SerializeJson, {pairs}));
        const auto pairs_json = runtime->ReadString(serialized);
        if (pairs_json.empty() || pairs_json.front() != '{' || pairs_json.back() != '}') {
            throw std::runtime_error("Original BattleMiscDB.levelScenePairs serialization failed");
        }
        const auto document = nlohmann::json{
            {"schema", "arkstudio-runtime-scene-pairs-v1"},
            {"material_version", prepared_resources.material_version},
            {"pairs", nlohmann::json::parse(pairs_json)},
        }.dump() + "\n";
        std::filesystem::create_directories(path.parent_path());
        auto temporary = path;
        temporary += L".tmp";
        try {
            std::ofstream output(temporary, std::ios::binary | std::ios::trunc);
            output.write(document.data(), static_cast<std::streamsize>(document.size()));
            output.close();
            if (!output) throw std::runtime_error("Writing scene_pairs_output failed");
            if (!MoveFileExW(temporary.c_str(), path.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
                throw std::runtime_error("Publishing scene_pairs_output failed, Windows error " + std::to_string(GetLastError()));
            }
        } catch (...) {
            std::error_code ignored;
            std::filesystem::remove(temporary, ignored);
            throw;
        }
    }

    void InitializeFonts(Object* holder) {
        if (runtime->GetField<Object*>(holder, "_fontSel") == nullptr) {
            throw std::runtime_error("Original SceneFontHolder has no prepared FontSelect");
        }
        auto* game_object = Keep(Call(holder, "get_gameObject"));
        if (game_object == nullptr) {
            throw std::runtime_error("Original SceneFontHolder has no GameObject");
        }
        Static(Type("UnityEngine", "Object", "UnityEngine.CoreModule"),
               "DontDestroyOnLoad", {game_object});
        for (const auto name : {"NotoSansHans-Medium", "Novecentowide-Normal", "AEwide"}) {
            Object* font = nullptr;
            if (!ReadBox<bool>(*runtime, Call(holder, "TryGetFont", {String(name), &font})) ||
                font == nullptr) {
                throw std::runtime_error("Original SceneFontHolder could not resolve font: " +
                                         std::string(name));
            }
            Keep(font);
        }
    }

    Object* ReflectionType(std::string_view qualified_name) {
        auto* result = Keep(Static(Type("System", "Type", "mscorlib"),
                                  "GetType", {String(qualified_name)}));
        if (result == nullptr) {
            throw std::runtime_error("Original service type is unavailable: " +
                                     std::string(qualified_name));
        }
        return result;
    }

    Object* Component(Object* game_object, std::string_view qualified_name) {
        auto* component = Keep(Token(game_object, native::MethodId::GetComponent,
            {ReflectionType(qualified_name)}));
        if (component == nullptr) {
            throw std::runtime_error("Original service root has no component: " +
                                     std::string(qualified_name));
        }
        return component;
    }

    void PreparePoolRoot() {
        auto* objects = Type("UnityEngine", "Object", "UnityEngine.CoreModule");
        if (pool_template == nullptr) {
            bool include_inactive = true;
            auto* original_pool = Keep(Static(objects, "FindObjectOfType",
                {ReflectionType("Torappu.ObjectPool.PoolManager, Assembly-CSharp"),
                 &include_inactive}));
            if (original_pool == nullptr) {
                throw std::runtime_error("Prepared original pool service root is missing");
            }
            pool_root = Keep(Call(original_pool, "get_gameObject"));
            if (ReadBox<bool>(*runtime, Call(pool_root, "get_activeSelf"))) {
                throw std::runtime_error("Original pool template must be captured before activation");
            }
            // 克隆未激活原配置，避免模板触发 Awake 或参加单例查找。
            pool_template = KeepEnvironment(Token(nullptr, native::MethodId::Instantiate, {pool_root}));
            if (pool_template == nullptr) {
                throw std::runtime_error("Original pool service template could not be cloned");
            }
            Call(pool_template, "set_name", {String("ArkStudioPlayer.BattleServices.Template")});
            Static(objects, "DontDestroyOnLoad", {pool_template});
        } else {
            pool_root = Keep(Token(nullptr, native::MethodId::Instantiate, {pool_template}));
            if (pool_root == nullptr) {
                throw std::runtime_error("Original pool service root could not be recreated");
            }
        }
        Static(objects, "DontDestroyOnLoad", {pool_root});
        bool active = true;
        Call(pool_root, "SetActive", {&active});
    }

    Object* ActivatePreparedRoot(std::string_view qualified_name) {
        auto* reflection_type = Static(Type("System", "Type", "mscorlib"),
                                       "GetType", {String(qualified_name)});
        if (reflection_type == nullptr) {
            throw std::runtime_error("Prepared battle service reflection type is unavailable: " +
                                     std::string(qualified_name));
        }
        bool include_inactive = true;
        auto* component = Keep(Static(Type("UnityEngine", "Object", "UnityEngine.CoreModule"),
            "FindObjectOfType", {reflection_type, &include_inactive}));
        if (component == nullptr) {
            throw std::runtime_error("Prepared original battle service is missing: " +
                                     std::string(qualified_name));
        }
        auto* transform = Call(component, "get_transform");
        auto* root = Call(transform, "get_root");
        auto* game_object = Keep(Call(root, "get_gameObject"));
        if (game_object == nullptr) {
            throw std::runtime_error("Prepared original battle service has no root GameObject: " +
                                     std::string(qualified_name));
        }
        Static(Type("UnityEngine", "Object", "UnityEngine.CoreModule"),
               "DontDestroyOnLoad", {game_object});
        bool active = true;
        Call(game_object, "SetActive", {&active});
        return component;
    }

    void EnsurePersistentPresentationServices() {
        if (presentation_services_ready) return;
        step = "initialize_persistent_presentation_services";
        ActivatePreparedRoot("Torappu.UI.RuntimeAtlasManager, Torappu.Common");
        auto* atlas = KeepEnvironment(Instance("Torappu.UI", "RuntimeAtlasManager", "Torappu.Common"));
        if (runtime->GetField<Object*>(atlas, "m_imageDict") == nullptr ||
            runtime->GetField<Object*>(atlas, "m_commandBuffer") == nullptr) {
            throw std::runtime_error("Original RuntimeAtlasManager did not initialize after activation");
        }
        // 原版退出代理经 UIPopupWindow 显示确认框，保留完整配置和相机。
        auto* popup = KeepEnvironment(ActivatePreparedRoot("Torappu.UI.UIPopupWindow, Assembly-CSharp"));
        auto* dialogs = runtime->GetField<Object*>(popup, "_dialogPrefabs");
        auto* camera = runtime->GetField<Object*>(popup, "_uiCamera");
        if (!dialogs || runtime->ArrayLength(dialogs) != 2 || !camera ||
                !runtime->IsInstance(runtime->ArrayGetValue(dialogs, 0), Type("Torappu.UI", "UIJudgeDialog")) ||
                runtime->GetField<Object*>(popup, "_dialogContainer") == nullptr) {
            throw std::runtime_error("Original common confirmation dialog configuration is unavailable");
        }
        auto* camera_object = KeepEnvironment(Call(camera, "get_gameObject"));
        Static(Type("UnityEngine", "Object", "UnityEngine.CoreModule"),
               "DontDestroyOnLoad", {camera_object});
        step = "initialize_original_battle_command_service";
        auto* avg = ActivatePreparedRoot("Torappu.AVG.AVG, Assembly-CSharp");
        auto* avg_controller = runtime->GetStaticField<Object*>(
            Type("Torappu.AVG", "AVGController"), "s_instance");
        if (runtime->GetStaticField<Object*>(Type("Torappu.AVG", "AVG"), "s_instance") != avg ||
            avg_controller == nullptr) {
            throw std::runtime_error("Original AVG service did not create its configured command controller");
        }
        KeepEnvironment(avg_controller);
        KeepEnvironment(avg);
        if (runtime->GetField<Object*>(avg, "_variableConfig") == nullptr ||
            runtime->GetField<Object*>(avg_controller, "m_contextStateService") == nullptr ||
            runtime->GetField<Object*>(avg_controller, "m_components") == nullptr ||
            runtime->GetField<Object*>(avg_controller, "m_eventPool") == nullptr) {
            throw std::runtime_error("Original AVG service did not finish variable and command initialization");
        }
        auto* avg_transform = Call(avg_controller, "get_transform");
        auto* avg_root = Call(avg_transform, "get_root");
        auto* avg_root_object = Keep(Call(avg_root, "get_gameObject"));
        // 保留原版控制器的空闲禁用状态，只持久化，不主动显示剧情界面。
        Static(Type("UnityEngine", "Object", "UnityEngine.CoreModule"),
               "DontDestroyOnLoad", {avg_root_object});
        collector = KeepEnvironment(ActivatePreparedRoot("Torappu.Battle.ResourceCollector, Assembly-CSharp"));
        presentation_services_ready = true;
    }

    void PrepareBattleServices() {
        step = "activate_original_battle_services";
        // 新根正常 Awake/OnInit 会读取已绑定的新输入，并执行 BattleInitializer 预处理。
        PreparePoolRoot();
        auto* font = Component(pool_root, "Torappu.SceneFontHolder, Assembly-CSharp");
        InitializeFonts(font);
        auto* pool = Component(pool_root, "Torappu.ObjectPool.PoolManager, Assembly-CSharp");
        if (runtime->GetStaticField<Object*>(runtime->GetObjectClass(pool), "s_instance") != pool) {
            throw std::runtime_error("Original PoolManager Awake did not register the live component");
        }
        pool_asset_loader = Keep(Call(pool, "get_assetLoader"));
        if (pool_asset_loader == nullptr) {
            throw std::runtime_error("Original PoolManager did not create its asset loader");
        }
        EnsurePersistentPresentationServices();
        // Gather 每次从此字段读取音频组件，再覆盖 handler 的本场音频引用。
        SetReference(collector, "_audioLoader",
            Component(pool_root, "Torappu.Battle.BattleAudioLoader, Assembly-CSharp"));
    }

    void PreloadRoguelikeTopicTableIfAvailable(Object* lookup) {
        if (mode_table_loaded || lookup == nullptr) return;
        auto* table = Instance("Torappu", "RoguelikeTopicDB");
        auto* config = Call(table, "GetConfig");
        if (config == nullptr) return;
        auto* asset_path = runtime->GetField<Object*>(config, "assetPath");
        if (asset_path == nullptr) return;
        auto* manager = Instance("Torappu.Resource.AB", "ABResourceManager");
        auto* bundle_map = runtime->GetField<Object*>(manager, "m_assetNameToBundleInfoMap");
        if (bundle_map == nullptr) return;
        Object* bundle_info = nullptr;
        if (!ReadBox<bool>(*runtime, Call(bundle_map, "TryGetValue", {asset_path, &bundle_info})) ||
            bundle_info == nullptr) {
            return;
        }
        auto* bundle_name = runtime->GetField<Object*>(bundle_info, "name");
        if (bundle_name == nullptr) return;
        if (!ReadBox<bool>(*runtime, Call(lookup, "ContainsKey", {PersistentBundleKey(bundle_name)}))) {
            return;
        }
        const auto previous_step = step;
        step = "preload_roguelike_topic_table";
        if (!ReadBox<bool>(*runtime, Static(Type("Torappu.DB", "DBLoader"), "LoadTable", {table}))) {
            throw std::runtime_error("Original RoguelikeTopicDB load failed");
        }
        mode_table_loaded = true;
        step = previous_step;
    }

    void InitializeVideo() {
        step = "initialize_original_video_service";
        auto* video = EnsurePersistentService(Type("Torappu.Video", "VideoManager"),
            "Torappu.Video.VideoManager, Assembly-CSharp", "ArkStudioPlayer.Video");
        // _LoadInitialAssetsImpl calls OnInitSDK after the tables, with false outside hot_update.
        bool init_scene = false;
        Call(video, "OnInitSDK", {&init_scene});
        if (!runtime->GetField<Object*>(video, "m_criWareInitializer") ||
                !runtime->GetField<Object*>(video, "m_errorHandler")) {
            throw std::runtime_error("Original VideoManager did not initialize its CriWare components");
        }
    }

    void InitializePresentationAndLua() {
        Static(Type("Torappu.I18N", "LocalizationPreference"), "ReloadConfig");
        auto* i18n = Instance("Torappu.I18N", "I18nUtils", "Torappu.Common");
        Call(i18n, "RegisterTextProvider", {Instance("Torappu", "InitTextDB")});
        Call(i18n, "RegisterTextProvider", {Instance("Torappu", "MainTextDB")});
        auto* string_map = Type("Torappu.I18N", "StringMap");
        Static(string_map, "LoadStringMap");
        auto* strings = runtime->GetStaticField<Object*>(string_map, "s_stringResDict");
        if (strings == nullptr ||
            ReadBox<std::int32_t>(*runtime, Call(strings, "get_Count")) <= 0) {
            throw std::runtime_error("Original StringMap did not load a nonempty string dictionary");
        }
        Static(Type("Torappu.UI", "UITextAspects", "Torappu.Common"), "BindToUGUI");
        Static(Type("Torappu.UI", "RuntimeAtlasManager", "Torappu.Common"), "NotifyConfigReady");
        Static(Type("Torappu.UI", "PunctuationRuleProvider", "Torappu.Common"), "EnsureInitialized");
        bool first_init = true;
        Static(Type("Torappu.Common", "TorappuPCInputHelper"), "Init", {&first_init});
        // 独立启动直接加载完整键位分组。原版首次启动路径只加载基础分组。
        auto* input_helper = Instance("Torappu.Common", "TorappuPCInputHelper");
        auto* keyboard = runtime->GetField<Object*>(input_helper, "keyLogic");
        bool initial_groups_only = false;
        Call(keyboard, "LoadData", {&initial_groups_only});

        // Lua 加载器查询此本地包类型与下载状态；不启动原版下载或版本更新流程。
        bool force_update_status_init = false;
        Static(Type("Torappu.Resource", "HotUpdateMgr"), "Init", {&force_update_status_init});
        Static(Type("Torappu.Lua", "LuaManager"), "InitIfNot");
        auto* lua_manager = Instance("Torappu.Lua", "LuaManager");
        lua_environment = Keep(Call(lua_manager, "get_luaEnv"));
        if (lua_environment == nullptr) {
            throw std::runtime_error("Original LuaManager did not create a Lua environment");
        }
        InstallLocalFinishHook();
        // 正常原版 Update 继续负责 TimeManager、Lua 和全局协程的逐帧更新。
        runtime->SetField(global_initializer, "m_isInited", true);
    }

    void InitializeAudio() {
        step = "initialize_original_audio_service";
        auto* data = Keep(Static(Type("Torappu.Audio.Middleware.Data", "TorappuAudioDB"),
                                 "get_data"));
        if (data == nullptr || runtime->GetField<Object*>(data, "battleVoice") == nullptr) {
            throw std::runtime_error("Original audio configuration has no battle voice settings");
        }
        auto* settings = Instance("Torappu.Setting", "SettingManager");
        auto hidden_bgm_setting = Enum("Torappu.Setting", "SettingConstVars+SettingType",
                                       "NO_BGM_WHEN_HIDE");
        if (Call(settings, "GetData", {&hidden_bgm_setting}) == nullptr) {
            throw std::runtime_error("Original audio setting defaults are unavailable");
        }
        auto* audio = EnsurePersistentService(Type("Torappu", "TorappuAudio"),
            "Torappu.TorappuAudio, Assembly-CSharp", "ArkStudioPlayer.Audio");
        if (runtime->GetField<Object*>(audio, "m_middleware") == nullptr) {
            throw std::runtime_error("Original audio service did not initialize its middleware");
        }
        MuteNonInteractiveAudio();
    }

    void MuteNonInteractiveAudio() {
        if (IsInteractivePlayWindow()) return;
        try {
            if (auto* am_cls = runtime->TryFindClass("Torappu", "AudioManager", "Assembly-CSharp")) {
                float zero = 0.0f;
                for (const char* setter : {"set_musicVolume", "set_fxVolume", "set_voiceVolume"}) {
                    if (const auto* m = runtime->TryFindMethod(am_cls, setter, 1, true)) {
                        std::array<void*, 1> args{&zero};
                        runtime->Call(nullptr, m, args);
                    }
                }
                Object* am_inst = nullptr;
                if (const auto* get_inst = runtime->TryFindMethod(am_cls, "get_instance", 0, true)) {
                    am_inst = runtime->Call(nullptr, get_inst, {});
                }
                if (am_inst != nullptr) {
                    if (const auto* set_mute = runtime->TryFindMethod(am_cls, "set_IsMuteAudio", 1, false)) {
                        bool mute = true;
                        std::array<void*, 1> args{&mute};
                        runtime->Call(am_inst, set_mute, args);
                    }
                }
            }
            PlayerLog(log, "non_interactive_audio_muted=true");
        } catch (const std::exception& err) {
            PlayerLog(log, "non_interactive_audio_mute_error=" + std::string(err.what()));
        }
    }

    Object* ExecuteLua(std::string_view source, std::string_view chunk_name = "ArkStudioPlayer.LocalBattle") {
        auto* chunk = String(source);
        auto* name = String(chunk_name);
        // XLua.LuaEnv.DoString(string,string,LuaTable)，排除同参数数目的 byte[] 重载。
        return Token(lua_environment, native::MethodId::ExecuteLuaString,
                     {chunk, name, nullptr});
    }

    void InstallLocalFinishHook() {
        auto* plugin = Type("Torappu.Battle.UI", "UIController+Plugin");
        auto* finish_state = Type("Torappu.Battle.UI", "UIBattleFinishServiceState");
        auto* battle_util = Type("Torappu.Battle", "BattleUtil");
        if (runtime->GetStaticField<Object*>(plugin,
                "__Hotfix0_HookOnBattleFinishServiceStateEnter") != nullptr ||
                runtime->GetStaticField<Object*>(finish_state, "__Hotfix0_OnEnter") != nullptr) {
            throw std::runtime_error("Battle finish hook already has an owner");
        }
        if (runtime->GetStaticField<Object*>(battle_util,
                "__Hotfix0_GenRandomSeed") != nullptr) {
            throw std::runtime_error("Battle random seed hook already has an owner");
        }
        ExecuteLua("__ark_player_battle_lifecycle = { session = 0, complete = -1 }");
        presentation_query = String("return __ark_player_battle_lifecycle.complete == "
                                    "__ark_player_battle_lifecycle.session");
        lua_chunk_name = String("ArkStudioPlayer.PresentationComplete");
        // 终局状态先调用原版玩法插件，通用插件在结算服务前完成本地会话。
        finish_hook_installed = true;
        ExecuteLua(R"lua(
local ui = CS.Torappu.Battle.UI
local function complete_local()
  __ark_player_battle_lifecycle.complete = __ark_player_battle_lifecycle.session
end
local function finish_locally()
  complete_local()
  return true
end
xlua.hotfix(ui.UIController.Plugin, 'HookOnBattleFinishServiceStateEnter', finish_locally)
require('xlua.util').hotfix_ex(ui.UIBattleFinishServiceState,
  'OnEnter', function(self, lastState)
    local plugin = ui.UIController.instance.plugin
    if plugin ~= nil and not plugin:Equals(nil) then
      self:OnEnter(lastState)
      return
    end
    base(self):OnEnter(lastState)
    complete_local()
  end)
)lua");
        if (runtime->GetStaticField<Object*>(plugin,
                "__Hotfix0_HookOnBattleFinishServiceStateEnter") == nullptr ||
                runtime->GetStaticField<Object*>(finish_state, "__Hotfix0_OnEnter") == nullptr) {
            throw std::runtime_error("Local battle finish hook was not installed");
        }

        // 原版默认取系统 TickCount。仅固定这个入口，保留 ResetAll/ResetSeed 顺序。
        seed_hook_installed = true;
        ExecuteLua(R"lua(
xlua.hotfix(CS.Torappu.Battle.BattleUtil, 'GenRandomSeed', function()
    local battle = __ark_player_battle_lifecycle
    battle.observed_seed_session = battle.session
    battle.observed_seed = battle.seed
    return battle.observed_seed
end)
)lua");
        if (runtime->GetStaticField<Object*>(battle_util,
                "__Hotfix0_GenRandomSeed") == nullptr) {
            throw std::runtime_error("Fixed battle random seed hook was not installed");
        }
    }

    bool IsRoguelikeMode() const {
        if (!configuration.sandbox.enabled) return true;
        return configuration.sandbox.game_mode == "ROGUELIKE" ||
               configuration.sandbox.game_mode == "ROGUELIKE_DUEL";
    }

    bool IsAutoChessMode() const noexcept {
        return configuration.sandbox.enabled && configuration.sandbox.autochess.enabled;
    }

    void EnsureAutoChessEnvironment() {
        const auto& ac = configuration.sandbox.autochess;
        if (!activity_table_loaded) {
            step = "load_activity_db";
            auto* table = Instance("Torappu", "ActivityDB");
            if (!ReadBox<bool>(*runtime, Static(Type("Torappu.DB", "DBLoader"), "LoadTable", {table}))) {
                throw std::runtime_error("Original ActivityDB load failed");
            }
            step = "load_cooperate_battle_db";
            auto* coop_table = Instance("Torappu.Battle", "CooperateBattleDB");
            if (!ReadBox<bool>(*runtime, Static(Type("Torappu.DB", "DBLoader"), "LoadTable", {coop_table}))) {
                throw std::runtime_error("Original CooperateBattleDB load failed");
            }
            activity_table_loaded = true;
        }
        step = "configure_autochess_clock_and_identity";
        std::int64_t sync_ts = ac.sync_timestamp;
        Token(nullptr, native::MethodId::DateTimeUtilSyncTime, {&sync_ts});
        engine::BattleHookBus::Instance().SetAutoChessOverride(true, ac.version_id);

        // Populate U8SDKInterface.m_instance via pure-managed SDKInterfaceDefault (avoids U8SDK.dll P/Invoke)
        // and set m_authStatus.uid directly without hooking COMDAT-folded get_uid().
        if (auto* u8_cls = runtime->TryFindClass("U8.SDK", "U8SDKInterface", "Hypergryph.OneChannel")) {
            Object* u8 = runtime->GetStaticField<Object*>(u8_cls, "m_instance");
            if (u8 == nullptr) {
                if (auto* def_cls = runtime->TryFindClass("U8.SDK", "SDKInterfaceDefault", "Hypergryph.OneChannel")) {
                    u8 = KeepEnvironment(New(def_cls, false));
                    runtime->SetStaticField(u8_cls, "m_instance", u8);
                }
            }
            if (u8 != nullptr) {
                if (auto* auth_box = runtime->GetFieldValue(u8, "m_authStatus")) {
                    auto* auth_cls = runtime->GetObjectClass(auth_box);
                    SetText(auth_box, "uid", ac.player_uid);
                    runtime->SetField(u8, "m_authStatus", runtime->Unbox(auth_box), runtime->ValueSize(auth_cls));
                }
            }
        }

        // Defensively ensure PlayerData.instance.data.autochessPerm is populated so UI skin/version queries never NRE.
        try {
            if (auto* pd_cls = runtime->TryFindClass("Torappu", "PlayerData")) {
                if (auto* pd = Static(pd_cls, "get_instance")) {
                    auto* data = Call(pd, "get_data");
                    if (data == nullptr) {
                        data = New(Type("Torappu", "PlayerDataModel"));
                        SetReference(pd, "m_data", data);
                    }
                    if (data != nullptr) {
                        auto* perm = runtime->GetField<Object*>(data, "autochessPerm");
                        if (perm == nullptr) {
                            perm = New(Type("Torappu", "PlayerAutoChessPerm"));
                            SetReference(data, "autochessPerm", perm);
                        }
                        SetText(perm, "latestVersion", ac.version_id);
                        SetText(perm, "skinSelect", ac.skin_id);
                        auto* seasons = runtime->GetField<Object*>(perm, "seasons");
                        if (seasons == nullptr) {
                            seasons = NewField(perm, "seasons");
                            SetReference(perm, "seasons", seasons);
                        }
                        auto* season_info = New(Type("Torappu", "PlayerAutoChessPerm+SeasonInfo"));
                        SetText(season_info, "versionId", ac.version_id);
                        Call(seasons, "set_Item", {String(ac.activity_id), season_info});
                    }
                }
            }
        } catch (const std::exception& err) {
            PlayerLog(log, "autochess_player_data_init_warn=" + std::string(err.what()));
        }
    }

    void StartAutoChessServiceAndUi() {
        const auto& ac = configuration.sandbox.autochess;
        step = "start_autochess_reconnect_service";
        auto* entry_cls = Type("Torappu.SocketNetwork.SvrCom", "CommonJoinEntry");
        auto* entry_box = New(entry_cls, false);
        SetText(entry_box, "id", ac.scene_id);
        SetText(entry_box, "svrAddress", ac.server_address);
        SetText(entry_box, "svrToken", ac.server_token);
        SetReference(entry_box, "onJoinDone", nullptr);

        auto* param = New(Type("Torappu.UI.AutoChess.Server", "AutoChessServiceParam"));
        auto* setting_cls = Type("Torappu.UI.AutoChess.Server", "AutoChessService+Setting");
        const auto setting_size = runtime->ValueSize(setting_cls);
        std::vector<std::byte> default_setting(setting_size);
        runtime->GetStaticField(setting_cls, "Default", default_setting.data(), default_setting.size());
        runtime->SetField(param, "setting", default_setting.data(), default_setting.size());
        SetText(param, "activityId", ac.activity_id);

        Token(nullptr, native::MethodId::AutoChessServiceStartReconnectBattle,
              {runtime->Unbox(entry_box), param});
        autochess_service_started = true;
        autochess_connect_started_ms = GetTickCount64();

        auto* ui_page_ctrl = runtime->GetStaticField<Object*>(
            Type("Torappu.UI", "UIPageController"), "s_instance");
        if (!IsAlive(ui_page_ctrl)) {
            step = "load_battle_additive_modules";
            auto additive_mode = Enum("UnityEngine.SceneManagement", "LoadSceneMode", "Additive",
                                      "UnityEngine.CoreModule");
            additive_ui_operation = Keep(Token(nullptr, native::MethodId::LoadSceneAsync,
                                               {String("battle_additive_modules"), &additive_mode}));
            if (additive_ui_operation == nullptr) {
                throw std::runtime_error("SceneManager.LoadSceneAsync(battle_additive_modules, Additive) returned null");
            }
        }
    }

    bool AutoChessServiceAndUiReady() {
        const auto elapsed = GetTickCount64() - autochess_connect_started_ms;
        if (additive_ui_operation != nullptr) {
            if (!ReadBox<bool>(*runtime, Call(additive_ui_operation, "get_isDone"))) {
                if (elapsed >= 12000) {
                    throw std::runtime_error("AutoChess timeout: battle_additive_modules LoadSceneAsync not done");
                }
                return false;
            }
            additive_ui_operation = nullptr;
        }
        auto* ui_page_ctrl = runtime->GetStaticField<Object*>(
            Type("Torappu.UI", "UIPageController"), "s_instance");
        const bool ui_alive = IsAlive(ui_page_ctrl);
        const bool ui_inited = ui_alive && runtime->GetField<bool>(ui_page_ctrl, "m_isInited");
        auto* svc_cls = Type("Torappu.UI.AutoChess.Server", "AutoChessService");
        Object* svc = nullptr;
        if (const auto* get_status = runtime->TryFindMethod(svc_cls, "get_status", 0, true)) {
            svc = runtime->Call(nullptr, get_status);
        }
        Object* battle_info = svc != nullptr ? Token(svc, native::MethodId::AutoChessServiceGetBattleInfo, {}) : nullptr;
        const bool bi_started = battle_info != nullptr && runtime->GetField<bool>(battle_info, "started");
        auto* mode_obj = battle_info != nullptr ? runtime->GetField<Object*>(battle_info, "modeId") : nullptr;
        auto* stage_obj = battle_info != nullptr ? runtime->GetField<Object*>(battle_info, "stageId") : nullptr;
        const std::string synced_mode = mode_obj != nullptr ? runtime->ReadString(mode_obj) : "";
        const std::string synced_stage = stage_obj != nullptr ? runtime->ReadString(stage_obj) : "";
        if (ui_inited && bi_started && !synced_mode.empty() && !synced_stage.empty()) {
            PlayerLog(log, "autochess_all_state_sync_ready mode=" + synced_mode + " stage=" + synced_stage);
            // IL2CPP inlines _RequestFriendSimpleDatas into _InitData(), but the inlined body checks
            // __Hotfix0__RequestFriendSimpleDatas before calling UISender.SendRequest (no HTTP in offline mode).
            ExecuteLua(
                "xlua.hotfix(CS.Torappu.Battle.AutoChess.AutoChessDataBridgeMultiPlayer, "
                "'_RequestFriendSimpleDatas', function(self) end)"
            );
            return true;
        }
        if (elapsed >= 12000) {
            std::string extra;
            try {
                if (svc != nullptr) {
                    if (auto* mode_obj2 = runtime->GetField<Object*>(svc, "m_mode")) {
                        if (auto* bsvr = runtime->GetField<Object*>(mode_obj2, "m_battleSvr")) {
                            const auto bias = runtime->GetField<std::int64_t>(bsvr, "m_svrTimeBias");
                            const bool conn = ReadBox<bool>(*runtime, Call(bsvr, "get_connected"));
                            const bool alive = ReadBox<bool>(*runtime, Call(bsvr, "get_alive"));
                            std::int32_t end_exc = -1, end_param = -1;
                            if (auto* end_box = runtime->GetFieldValue(bsvr, "m_endInfo")) {
                                end_exc = runtime->GetField<std::int32_t>(end_box, "exception");
                                end_param = runtime->GetField<std::int32_t>(end_box, "param");
                            }
                            extra = " conn=" + std::to_string(conn) + " alive=" + std::to_string(alive) +
                                    " bias=" + std::to_string(bias) + " end_exc=" + std::to_string(end_exc) +
                                    " end_param=" + std::to_string(end_param);
                        }
                    }
                }
            } catch (const std::exception& e) {
                extra = std::string(" diag_err=") + e.what();
            }
            throw std::runtime_error(
                "Timed out waiting for AutoChess handshake: ui_alive=" + std::to_string(ui_alive) +
                " ui_inited=" + std::to_string(ui_inited) +
                " svc=" + std::to_string(svc != nullptr) +
                " bi=" + std::to_string(battle_info != nullptr) +
                " started=" + std::to_string(bi_started) +
                " mode='" + synced_mode + "' stage='" + synced_stage + "'" + extra);
        }
        return false;
    }

    void StopAutoChessServiceIfActive() noexcept {
        engine::BattleHookBus::Instance().SetAutoChessOverride(false, "");
        if (!autochess_service_started || !runtime) return;
        autochess_service_started = false;
        try {
            if (auto* svc_cls = runtime->TryFindClass("Torappu.UI.AutoChess.Server", "AutoChessService")) {
                if (const auto* stop_m = runtime->TryFindMethod(svc_cls, "Stop", 0, true)) {
                    runtime->Call(nullptr, stop_m);
                }
            }
        } catch (const std::exception& err) {
            PlayerLog(log, "autochess_service_stop_warn=" + std::string(err.what()));
        }
    }

    // ========================================================================
    // Cooperate NORMAL (2P+ arbitrary-map co-op) direct-boot isolation block
    // ========================================================================
    struct CooperateSideSpec {
        std::int32_t side = 1;
        std::string_view uid;
        const std::vector<OperatorInput>* operators = nullptr;
        bool append_manifest_ops = false;
    };

    struct CooperateSideBuild {
        std::int32_t side = 1;
        std::string uid;
        Object* player_data = nullptr;
        Object* squad_list = nullptr;  // List<AdvancedCharacterInst>
    };

    bool IsCooperateMode() const noexcept {
        return configuration.sandbox.enabled && configuration.sandbox.cooperate.enabled;
    }

    void EnsureCooperateEnvironment() {
        const auto& coop = configuration.sandbox.cooperate;
        if (!activity_table_loaded) {
            step = "load_activity_db";
            auto* table = Instance("Torappu", "ActivityDB");
            if (!ReadBox<bool>(*runtime, Static(Type("Torappu.DB", "DBLoader"), "LoadTable", {table}))) {
                throw std::runtime_error("Original ActivityDB load failed");
            }
            step = "load_cooperate_battle_db";
            auto* coop_table = Instance("Torappu.Battle", "CooperateBattleDB");
            if (!ReadBox<bool>(*runtime, Static(Type("Torappu.DB", "DBLoader"), "LoadTable", {coop_table}))) {
                throw std::runtime_error("Original CooperateBattleDB load failed");
            }
            activity_table_loaded = true;
        }
        step = "configure_cooperate_clock_and_identity";
        std::int64_t sync_ts = coop.sync_timestamp;
        Token(nullptr, native::MethodId::DateTimeUtilSyncTime, {&sync_ts});

        auto& hook_bus = engine::BattleHookBus::Instance();
        hook_bus.ResetCooperateState();
        hook_bus.SetCooperateLogCallback([log_handle = this->log](std::string_view msg) {
            PlayerLog(log_handle, msg);
        });
        hook_bus.SetCooperateOverride(true, coop.shared_cost, coop.shared_deploy_limit);

        // Populate pure-managed SDKInterfaceDefault so U8SDKInterface.Instance.uid returns coop.player_uid
        // without P/Invoking U8SDK.dll or hooking COMDAT-folded get_uid().
        if (auto* u8_cls = runtime->TryFindClass("U8.SDK", "U8SDKInterface", "Hypergryph.OneChannel")) {
            Object* u8 = runtime->GetStaticField<Object*>(u8_cls, "m_instance");
            if (u8 == nullptr) {
                if (auto* def_cls = runtime->TryFindClass("U8.SDK", "SDKInterfaceDefault", "Hypergryph.OneChannel")) {
                    u8 = KeepEnvironment(New(def_cls, false));
                    runtime->SetStaticField(u8_cls, "m_instance", u8);
                }
            }
            if (u8 != nullptr) {
                if (auto* auth_box = runtime->GetFieldValue(u8, "m_authStatus")) {
                    auto* auth_cls = runtime->GetObjectClass(auth_box);
                    SetText(auth_box, "uid", coop.player_uid);
                    runtime->SetField(u8, "m_authStatus", runtime->Unbox(auth_box), runtime->ValueSize(auth_cls));
                }
            }
        }

        // Ensure PlayerData.instance.data exists so Cooperate UI/util reads never NRE.
        try {
            if (auto* pd_cls = runtime->TryFindClass("Torappu", "PlayerData")) {
                if (auto* pd = Static(pd_cls, "get_instance")) {
                    if (Call(pd, "get_data") == nullptr) {
                        auto* data = New(Type("Torappu", "PlayerDataModel"));
                        SetReference(pd, "m_data", data);
                    }
                }
            }
        } catch (const std::exception& err) {
            PlayerLog(log, "cooperate_player_data_init_warn=" + std::string(err.what()));
        }
    }

    void StartCooperateServiceAndUi() {
        const auto& coop = configuration.sandbox.cooperate;
        step = "start_cooperate_multiplayer_service";
        auto* mgr = Keep(Token(nullptr, native::MethodId::MultiplayerMgrSetup, {}));
        if (mgr == nullptr) {
            throw std::runtime_error("MultiplayerMgr._Setup returned null");
        }

        auto* act_param = New(Type("Torappu.Multiplayer", "MultiplayerActParam"), false);
        auto* act_meta = NewField(act_param, "actMeta", false);
        SetText(act_meta, "activityId", coop.activity_id);
        runtime->SetField(act_meta, "overrideBattleFinish", false);
        runtime->SetField(act_meta, "backAsHomeAct", false);
        SetValue(act_param, "actMeta", act_meta);

        auto* setting_cls = Type("Torappu.Multiplayer", "MultiplayerActParam+MultiplayerSetting");
        const auto setting_size = runtime->ValueSize(setting_cls);
        std::vector<std::byte> default_setting(setting_size);
        runtime->GetStaticField(setting_cls, "Default", default_setting.data(), default_setting.size());
        runtime->SetField(act_param, "setting", default_setting.data(), default_setting.size());
        runtime->SetField(act_param, "multiplayerUploadLogClose", true);
        Token(mgr, native::MethodId::MultiplayerMgrSetActParam, {runtime->Unbox(act_param)});
        Token(mgr, native::MethodId::MultiplayerMgrSetPartnerId, {String(coop.partner_uid)});

        auto* mode = New(Type("Torappu.Multiplayer.Mode", "MultiplayerRealMode"));
        SetReference(mgr, "m_mode", mode);
        Token(mode, native::MethodId::MultiplayerRealModeInit, {mgr});

        // Populate synthetic 2-player TeamInfo before StartBattle so CachedUserInfoForBattle and
        // MultiplayerMgr.UpdateStatus() see valid IN_BATTLE team state.
        if (auto* team_info = Keep(Token(mode, native::MethodId::MultiplayerRealModeGetTeamInfo, {}))) {
            SetText(team_info, "teamID", coop.scene_id);
            runtime->SetField(team_info, "start", true);
            auto* status_box = Keep(runtime->GetFieldValue(team_info, "teamStatus"));
            auto* status_cls = runtime->GetObjectClass(status_box);
            const auto in_battle = Enum("Torappu.Multiplayer.Servers", "TeamProtocol+TeamState", "IN_BATTLE");
            runtime->SetField(status_box, "state", in_battle);
            SetText(status_box, "stageID", configuration.stage_id);
            auto* players_list = runtime->GetField<Object*>(status_box, "players");
            if (players_list == nullptr) {
                players_list = NewField(status_box, "players");
                SetReference(status_box, "players", players_list);
            } else {
                Call(players_list, "Clear");
            }
            const auto make_team_player = [&](std::string_view uid, std::string_view nick,
                                              std::string_view avatar_type, std::string_view avatar_id,
                                              std::int8_t pos) {
                auto* p = New(Type("Torappu.Multiplayer.Servers", "TeamProtocol+STPlayerStatus"));
                SetText(p, "uid", uid);
                runtime->SetField(p, "pos", pos);
                SetText(p, "nickName", nick);
                SetText(p, "avatarType", avatar_type.empty() ? "ICON" : avatar_type);
                SetText(p, "avatarId", avatar_id.empty() ? "avatar_def_01" : avatar_id);
                SetText(p, "secretary", "char_002_amiya");
                SetText(p, "secretarySkinId", "char_002_amiya#1");
                runtime->SetField(p, "secretarySkinSp", false);
                SetText(p, "nameCardSkinId", "nc_rhodes_default");
                runtime->SetField(p, "nameCardSkinTmpl", std::int32_t{0});
                EmptyCollection(p, "title");
                runtime->SetField(p, "level", std::int32_t{120});
                runtime->SetField(p, "offline", false);
                return p;
            };
            const std::int8_t my_pos = (coop.player_side == 2) ? std::int8_t{1} : std::int8_t{0};
            const std::int8_t partner_pos = (coop.player_side == 2) ? std::int8_t{0} : std::int8_t{1};
            Call(players_list, "Add",
                 {make_team_player(coop.player_uid, coop.player_nick,
                                   coop.player_avatar_type, coop.player_avatar_id, my_pos)});
            Call(players_list, "Add",
                 {make_team_player(coop.partner_uid, coop.partner_nick,
                                   coop.partner_avatar_type, coop.partner_avatar_id, partner_pos)});
            runtime->SetField(team_info, "teamStatus", runtime->Unbox(status_box), runtime->ValueSize(status_cls));
        }

        auto* entry_box = New(Type("Torappu.Multiplayer.Servers", "BattleEntry"), false);
        SetText(entry_box, "sceneID", coop.scene_id);
        SetText(entry_box, "svrAddress", coop.server_address);
        SetText(entry_box, "token", coop.server_token);
        Token(mode, native::MethodId::MultiplayerRealModeStartBattle, {runtime->Unbox(entry_box)});
        cooperate_service_started = true;
        cooperate_connect_started_ms = GetTickCount64();

        auto* ui_page_ctrl = runtime->GetStaticField<Object*>(
            Type("Torappu.UI", "UIPageController"), "s_instance");
        if (!IsAlive(ui_page_ctrl)) {
            step = "load_battle_additive_modules";
            auto additive_mode = Enum("UnityEngine.SceneManagement", "LoadSceneMode", "Additive",
                                      "UnityEngine.CoreModule");
            additive_ui_operation = Keep(Token(nullptr, native::MethodId::LoadSceneAsync,
                                               {String("battle_additive_modules"), &additive_mode}));
            if (additive_ui_operation == nullptr) {
                throw std::runtime_error("SceneManager.LoadSceneAsync(battle_additive_modules, Additive) returned null");
            }
        }
        PlayerLog(log, "cooperate_service_started uid=" + coop.player_uid +
                  " side=" + std::to_string(coop.player_side) +
                  " server=" + coop.server_address);
    }

    bool CooperateServiceAndUiReady() {
        constexpr ULONGLONG kCooperateHandshakeTimeoutMs = 20000;
        const auto elapsed = GetTickCount64() - cooperate_connect_started_ms;
        if (additive_ui_operation != nullptr) {
            if (!ReadBox<bool>(*runtime, Call(additive_ui_operation, "get_isDone"))) {
                if (elapsed >= kCooperateHandshakeTimeoutMs) {
                    throw std::runtime_error("Cooperate timeout: battle_additive_modules LoadSceneAsync not done");
                }
                return false;
            }
            additive_ui_operation = nullptr;
        }
        auto* ui_page_ctrl = runtime->GetStaticField<Object*>(
            Type("Torappu.UI", "UIPageController"), "s_instance");
        const bool ui_alive = IsAlive(ui_page_ctrl);
        const bool ui_inited = ui_alive && runtime->GetField<bool>(ui_page_ctrl, "m_isInited");

        Object* mgr = Token(nullptr, native::MethodId::MultiplayerMgrGetInstance, {});
        Object* battle_info = mgr != nullptr
            ? Token(mgr, native::MethodId::MultiplayerMgrGetBattleInfo, {})
            : nullptr;
        const bool bi_started = battle_info != nullptr && runtime->GetField<bool>(battle_info, "started");
        const bool phase_ready = engine::BattleHookBus::Instance().HasCapturedCooperateBattlePhase();
        if (ui_inited && bi_started && phase_ready) {
            PlayerLog(log, "cooperate_handshake_ready scene=" + configuration.sandbox.cooperate.scene_id +
                      " side=" + std::to_string(configuration.sandbox.cooperate.player_side));
            return true;
        }
        if (elapsed >= kCooperateHandshakeTimeoutMs) {
            std::string extra;
            try {
                if (mgr != nullptr) {
                    if (auto* cur_phase = runtime->GetField<Object*>(mgr, "m_curPhase")) {
                        extra += " phase=" + std::string(runtime->ClassName(runtime->GetObjectClass(cur_phase)));
                    } else {
                        extra += " phase=null";
                    }
                    if (auto* mode_obj = runtime->GetField<Object*>(mgr, "m_mode")) {
                        if (auto* bsvr = runtime->GetField<Object*>(mode_obj, "m_battleSvr")) {
                            const bool conn = ReadBox<bool>(*runtime, Call(bsvr, "get_connected"));
                            const bool alive = ReadBox<bool>(*runtime, Call(bsvr, "get_alive"));
                            extra += " conn=" + std::to_string(conn) + " alive=" + std::to_string(alive);
                        }
                    }
                }
                if (battle_info != nullptr) {
                    const auto act_stage = OptionalString(runtime->GetField<Object*>(battle_info, "actStageID"));
                    const auto scene_id = OptionalString(runtime->GetField<Object*>(battle_info, "sceneID"));
                    extra += " actStageID='" + act_stage + "' sceneID='" + scene_id + "'";
                }
            } catch (const std::exception& e) {
                extra += std::string(" diag_err=") + e.what();
            }
            throw std::runtime_error(
                "Timed out waiting for Cooperate handshake: ui_alive=" + std::to_string(ui_alive) +
                " ui_inited=" + std::to_string(ui_inited) +
                " mgr=" + std::to_string(mgr != nullptr) +
                " bi=" + std::to_string(battle_info != nullptr) +
                " started=" + std::to_string(bi_started) +
                " phase_ready=" + std::to_string(phase_ready) + extra);
        }
        return false;
    }

    void StopCooperateServiceIfActive() noexcept {
        auto& hook_bus = engine::BattleHookBus::Instance();
        hook_bus.SetCooperateOverride(false);
        hook_bus.SetCooperateLogCallback({});
        if (!cooperate_service_started || !runtime) return;
        cooperate_service_started = false;
        try {
            Token(nullptr, native::MethodId::MultiplayerMgrStop, {});
        } catch (const std::exception& err) {
            PlayerLog(log, "cooperate_service_stop_warn=" + std::string(err.what()));
        }
    }

    void InjectCooperateSharedEndTiles(Object* level) {
        if (level == nullptr) return;
        auto* orig_map = runtime->GetField<Object*>(level, "mapData");
        if (orig_map == nullptr) return;
        auto* orig_tiles = runtime->GetField<Object*>(orig_map, "tiles");
        if (orig_tiles == nullptr) return;
        const auto count = ReadBox<std::int32_t>(*runtime, Call(orig_tiles, "get_Length"));
        if (count <= 0) return;

        bool has_end_tile = false;
        for (std::int32_t i = 0; i < count; ++i) {
            auto* tile = runtime->ArrayGetValue(orig_tiles, i);
            if (tile != nullptr && OptionalString(runtime->GetField<Object*>(tile, "tileKey")) == "tile_end") {
                has_end_tile = true;
                break;
            }
        }
        if (!has_end_tile) return;

        step = "inject_cooperate_shared_end_tiles";
        auto* map_data = CloneLevelPart(orig_map);
        auto* tiles = CloneLevelArray(map_data, "tiles");
        auto* pair_type = Type("Torappu", "Blackboard+DataPair");
        for (std::int32_t i = 0; i < count; ++i) {
            auto* tile = Keep(runtime->ArrayGetValue(tiles, i));
            if (tile == nullptr) continue;
            if (OptionalString(runtime->GetField<Object*>(tile, "tileKey")) != "tile_end") continue;

            auto* cloned = Keep(Call(tile, "DeepClone"));
            auto* bb = runtime->GetField<Object*>(cloned, "blackboard");
            if (bb == nullptr) {
                bb = NewField(cloned, "blackboard");
                SetReference(cloned, "blackboard", bb);
            }
            const auto bb_count = ReadBox<std::int32_t>(*runtime, Call(bb, "get_Count"));
            bool has_side = false;
            for (std::int32_t j = 0; j < bb_count; ++j) {
                auto* pair_box = Keep(Call(bb, "get_Item", {&j}));
                if (pair_box != nullptr && OptionalString(runtime->GetField<Object*>(pair_box, "key")) == "side") {
                    if (OptionalString(runtime->GetField<Object*>(pair_box, "valueStr")).empty()) {
                        SetText(pair_box, "valueStr", "Shared");
                        Call(bb, "set_Item", {&j, runtime->Unbox(pair_box)});
                    }
                    has_side = true;
                    break;
                }
            }
            if (!has_side) {
                auto* pair = New(pair_type, false);
                Token(pair, native::MethodId::ConstructBlackboardString, {String("side"), String("Shared")});
                Call(bb, "Add", {runtime->Unbox(pair)});
            }
            runtime->ArraySetValue(tiles, i, cloned);
        }
        SetReference(level, "mapData", map_data);
    }

    std::vector<CooperateSideBuild> BuildCooperatePlayerDataList(
        const std::vector<CooperateSideSpec>& specs,
        const std::optional<engine::CustomManifest>& parsed_manifest,
        Object* level,
        std::int32_t difficulty,
        bool submit_predefined_slots) {
        std::vector<CooperateSideBuild> results;
        results.reserve(specs.size());
        auto* adv_char_type = Type("Torappu", "AdvancedCharacterInst");
        auto* squad_data_type = Type("Torappu.Multiplayer", "MultiplayerSquadData");
        auto* squad_list_type = runtime->FieldClass(squad_data_type, "squad");
        auto* converter_type = Type("Torappu.Battle", "BattleDataConverter");

        for (const auto& spec : specs) {
            const auto& ops = *spec.operators;
            std::vector<Object*> inst_objs;
            inst_objs.reserve(ops.size() + (spec.append_manifest_ops && parsed_manifest ? parsed_manifest->operators.size() : 0));
            std::set<std::string> added_custom_ids;

            const auto find_custom_op = [&](const OperatorInput& op) -> const engine::CustomOperatorDef* {
                if (!parsed_manifest) return nullptr;
                for (const auto& def : parsed_manifest->operators) {
                    if (def.id == op.id || def.id == op.base_id) return &def;
                }
                return nullptr;
            };

            for (std::size_t idx = 0; idx < ops.size(); ++idx) {
                const auto slot_id = static_cast<std::int32_t>(inst_objs.size() + 1);
                if (const auto* custom_def = find_custom_op(ops[idx])) {
                    std::optional<std::int32_t> skill_override;
                    if (ops[idx].skill_index >= 0) {
                        skill_override = ops[idx].skill_index;
                    }
                    inst_objs.push_back(CreateCustomOperator(*custom_def, slot_id, skill_override));
                    added_custom_ids.insert(custom_def->id);
                } else {
                    inst_objs.push_back(CreateOperator(ops[idx], slot_id));
                }
            }
            if (spec.append_manifest_ops && parsed_manifest) {
                for (const auto& def : parsed_manifest->operators) {
                    if (added_custom_ids.contains(def.id)) continue;
                    const auto slot_id = static_cast<std::int32_t>(inst_objs.size() + 1);
                    inst_objs.push_back(CreateCustomOperator(def, slot_id));
                }
            }

            auto* characters = Keep(runtime->NewArray(adv_char_type, inst_objs.size()));
            auto* squad_list = New(squad_list_type);
            for (std::size_t i = 0; i < inst_objs.size(); ++i) {
                runtime->ArraySetValue(characters, static_cast<std::int32_t>(i), inst_objs[i]);
                Call(squad_list, "Add", {inst_objs[i]});
            }

            bool is_memory = false;
            bool reset_ids = true;
            auto side_val = spec.side;
            auto* player = Keep(Static(converter_type, "ConvertToBattlePlayerData",
                {characters, level, &difficulty, nullptr, &is_memory, &side_val, &reset_ids,
                 &submit_predefined_slots}));
            if (player == nullptr) {
                throw std::runtime_error("BattleDataConverter returned null for Cooperate side " +
                                         std::to_string(spec.side));
            }
            results.push_back(CooperateSideBuild{spec.side, std::string(spec.uid), player, squad_list});
        }
        return results;
    }

    Object* CreateCooperateInput(const CooperateSideBuild& my_build,
                                 const CooperateSideBuild& partner_build) {
        const auto& coop = configuration.sandbox.cooperate;
        auto* mp = New(Type("Torappu.Multiplayer", "MultiplayerInput"));
        runtime->SetField(mp, "randomSeed", configuration.seed);
        SetText(mp, "levelId", configuration.level_id);

        const auto make_squad_data = [&](const CooperateSideBuild& build) {
            auto* sd = New(Type("Torappu.Multiplayer", "MultiplayerSquadData"));
            runtime->SetField(sd, "playerSide", build.side);
            SetReference(sd, "squad", build.squad_list);
            SetText(sd, "buffId", "");
            SetText(sd, "uid", build.uid);
            auto* raw = New(Type("Torappu.Multiplayer.Servers", "TeamProtocol+Squad"));
            SetText(raw, "name", "");
            SetReference(raw, "squad", Keep(runtime->NewArray(
                Type("Torappu.Multiplayer.Servers", "TeamProtocol+SquadItem"), 0)));
            SetReference(sd, "squadRawData", raw);
            return sd;
        };

        const auto parse_avatar_type = [&](std::string_view name) -> std::int32_t {
            if (name == "ASSISTANT") return Enum("Torappu", "PlayerAvatarType", "ASSISTANT");
            if (name == "DEFAULT") return Enum("Torappu", "PlayerAvatarType", "DEFAULT");
            if (name == "NONE") return Enum("Torappu", "PlayerAvatarType", "NONE");
            return Enum("Torappu", "PlayerAvatarType", "ICON");
        };

        const auto make_player_info = [&](std::string_view uid, std::string_view nick,
                                          std::string_view avatar_type, std::string_view avatar_id) {
            auto* info = New(Type("Torappu.Multiplayer", "MultiplayerInputPlayerInfo"));
            runtime->SetField(info, "isMentor", false);
            EmptyCollection(info, "titleList");
            SetText(info, "nickName", nick);
            SetText(info, "uid", uid);
            runtime->SetField(info, "level", std::int32_t{120});
            auto* avatar = New(Type("Torappu", "AvatarInfo"));
            runtime->SetField(avatar, "type", parse_avatar_type(avatar_type));
            SetText(avatar, "id", avatar_id.empty() ? "avatar_def_01" : avatar_id);
            SetReference(info, "avatarInfo", avatar);
            SetText(info, "secretary", "char_002_amiya");
            SetText(info, "secretarySkinId", "char_002_amiya#1");
            runtime->SetField(info, "secretarySkinSp", false);
            SetText(info, "nameCardSkinId", "nc_rhodes_default");
            runtime->SetField(info, "nameCardSkinTmpl", std::int32_t{0});
            return info;
        };

        SetReference(mp, "myPlayerSquadData", make_squad_data(my_build));
        SetReference(mp, "anotherPlayerSquadData", make_squad_data(partner_build));
        SetReference(mp, "anotherPlayerData", partner_build.player_data);
        runtime->SetField(mp, "gameModeType",
                          Enum("Torappu.Battle.GameMode",
                               "GameModeFactory+CooperateGameMode+SubGameModeType", "NORMAL"));
        auto* infos = NewField(mp, "playerInfos");
        Call(infos, "Add",
             {make_player_info(coop.player_uid, coop.player_nick,
                               coop.player_avatar_type, coop.player_avatar_id)});
        Call(infos, "Add",
             {make_player_info(coop.partner_uid, coop.partner_nick,
                               coop.partner_avatar_type, coop.partner_avatar_id)});
        SetReference(mp, "playerInfos", infos);
        runtime->SetField(mp, "isMatch", false);
        runtime->SetField(mp, "isInversed", false);
        runtime->SetField(mp, "myBuff", std::int32_t{0});
        runtime->SetField(mp, "mateBuff", std::int32_t{0});
        return mp;
    }

    Object* ValidateCharacter(const OperatorInput& input, bool allow_selected_skin) {
        auto* base_id = String(input.base_id);
        auto* query = Keep(input.template_id.empty()
            ? Token(nullptr, native::MethodId::QueryCharacter, {base_id})
            : Token(nullptr, native::MethodId::QueryTemplateCharacter, {base_id, String(input.template_id)}));
        Object* character = nullptr;
        if (!ReadBox<bool>(*runtime, Token(nullptr, native::MethodId::GetCharacterData, {runtime->Unbox(query), &character})) || character == nullptr) {
            throw std::runtime_error("Original character query failed: " + input.id);
        }
        Keep(character);
        const bool pick_custom_skin = allow_selected_skin || (configuration.sandbox.enabled && !input.skin_id.empty());
        if (pick_custom_skin) {
            auto* chosen = String(input.skin_id);
            Object* data = nullptr;
            if (!ReadBox<bool>(*runtime, Call(Instance("Torappu", "SkinDB"), "TryGetCharSkin", {chosen, &data})) ||
                !data || runtime->ReadString(runtime->GetField<Object*>(Keep(data), "charId")) != input.base_id) {
                throw std::runtime_error("Selected skin does not belong to the original character: " + input.skin_id);
            }
            auto* template_id = runtime->GetField<Object*>(data, "tmplId");
            const auto skin_template = template_id ? runtime->ReadString(template_id) : std::string{};
            if (!skin_template.empty() && skin_template != input.template_id) {
                throw std::runtime_error("Selected skin does not belong to the original character template: " + input.skin_id);
            }
            return chosen;
        }
        auto phase = input.phase;
        Object* skin = nullptr;
        if (!ReadBox<bool>(*runtime, Token(nullptr, native::MethodId::PickBuiltinSkin, {runtime->Unbox(query), &phase, &skin})) || skin == nullptr) {
            throw std::runtime_error("PickBuiltinSkin failed for operator: " + input.id);
        }
        if (!configuration.sandbox.enabled && runtime->ReadString(skin) != input.skin_id) {
            throw std::runtime_error("Frozen default skin differs from original selection: " + input.id);
        }
        return Keep(skin);
    }

    Object* CreateOperator(const OperatorInput& input,
                           std::int32_t player_instance, bool temporary = false) {
        auto* skin = ValidateCharacter(input, temporary);
        auto* result = New(Type("Torappu", "AdvancedCharacterInst"));
        auto* metadata = NewField(result, "inst", false);
        SetText(metadata, "characterKey", input.base_id);
        runtime->SetField(metadata, "level", input.level);
        runtime->SetField(metadata, "phase", input.phase);
        runtime->SetField(metadata, "potentialRank", input.potential_rank);
        runtime->SetField(metadata, "favorBattlePhase", input.favor_battle_phase);
        runtime->SetField(metadata, "playerInstId", player_instance);
        SetValue(result, "inst", metadata);
        runtime->SetField(result, "skillIndex", input.skill_index);
        runtime->SetField(result, "mainSkillLvl", input.skill_level);
        if (!input.template_id.empty()) SetText(result, "tmplId", input.template_id);
        SetReference(result, "skinId", skin);
        auto* equipment = Keep(runtime->NewArray(
            Type("Torappu", "CharacterData+UniqueEquipPair"), input.module ? 1 : 0));
        if (input.module) {
            auto* pair = New(Type("Torappu", "CharacterData+UniqueEquipPair"), false);
            SetText(pair, "key", input.module->id);
            runtime->SetField(pair, "level", input.module->level);
            Object* pack = nullptr;
            if (!ReadBox<bool>(*runtime, Token(nullptr, native::MethodId::GetEquipmentData,
                    {runtime->Unbox(pair), &pack})) || pack == nullptr) {
                throw std::runtime_error("Original module resource missing: " + input.module->id);
            }
            // 原版转换器按部件条件处理模组；CheckEquipValid=false 不拒绝装备对。
            Keep(pack);
            runtime->ArraySetValue(equipment, 0, pair);
        }
        SetReference(result, "uniEquipIds", equipment);
        auto* master_type = Type("Torappu", "CharacterData+MasterInfo");
        auto* masters = Keep(runtime->NewArray(master_type, input.battle_masters.size()));
        for (std::size_t index = 0; index < input.battle_masters.size(); ++index) {
            auto* master = New(master_type, false);
            SetText(master, "masterId", input.battle_masters[index].id);
            runtime->SetField(master, "level", input.battle_masters[index].level);
            runtime->ArraySetValue(masters, static_cast<std::int32_t>(index), master);
        }
        SetReference(result, "masterInfos", masters);
        return result;
    }

    Object* CreateCustomOperator(const engine::CustomOperatorDef& op, std::int32_t player_instance,
                                 std::optional<std::int32_t> skill_index_override = std::nullopt) {
        std::string vis_skin;
        std::string vis_char;
        engine::CustomInjector::ResolveVisualSkin(*runtime, op.skin_id, op.base_operator, 2, vis_skin, vis_char, op.id);
        if (vis_skin.empty()) {
            engine::CustomInjector::ResolveVisualSkin(*runtime, "char_002_amiya", "", 0, vis_skin, vis_char);
        }

        auto* result = New(Type("Torappu", "AdvancedCharacterInst"));
        auto* metadata = NewField(result, "inst", false);
        SetText(metadata, "characterKey", op.id);
        runtime->SetField(metadata, "level", std::int32_t{90});
        runtime->SetField(metadata, "phase", std::int32_t{2});
        runtime->SetField(metadata, "potentialRank", std::int32_t{0});
        runtime->SetField(metadata, "favorBattlePhase", std::int32_t{0});
        runtime->SetField(metadata, "playerInstId", player_instance);
        SetValue(result, "inst", metadata);
        std::int32_t skill_idx = op.ActiveSkillIndex();
        if (skill_index_override.has_value() && !op.skills.empty()) {
            const auto ov = *skill_index_override;
            if (ov >= 0 && static_cast<std::size_t>(ov) < op.skills.size()) {
                skill_idx = ov;
            }
        }
        runtime->SetField(result, "skillIndex", skill_idx);
        runtime->SetField(result, "mainSkillLvl", std::int32_t{10});
        SetReference(result, "skinId", !vis_skin.empty() ? String(vis_skin) : nullptr);
        auto* equipment = Keep(runtime->NewArray(Type("Torappu", "CharacterData+UniqueEquipPair"), 0));
        SetReference(result, "uniEquipIds", equipment);
        auto* masters = Keep(runtime->NewArray(Type("Torappu", "CharacterData+MasterInfo"), 0));
        SetReference(result, "masterInfos", masters);
        return result;
    }

    void AddRelic(Object* list, Object* detail, const RelicInput& input, bool squad) {
        auto* item = New(Type("Torappu.UI.RoguelikeTopic", "RoguelikeTopicItemModel"), false);
        if (!ReadBox<bool>(*runtime, Token(nullptr, native::MethodId::GetRoguelikeItem, {String(configuration.topic_id), String(input.id), runtime->Unbox(item)})) ||
            runtime->GetField<std::int32_t>(item, "type") != (squad ? 12 : 9)) {
            throw std::runtime_error("Original roguelike item type mismatch: " + input.id);
        }
        auto* definitions = runtime->GetField<Object*>(detail, "relics");
        auto* definition = Keep(Call(definitions, "get_Item", {String(input.id)}));
        if (definition == nullptr) {
            throw std::runtime_error("Original relic definition is unavailable: " + input.id);
        }
        auto* buff = New(Type("Torappu.Battle", "BattleRoguelikeRelicBuff"), false);
        SetReference(buff, "relicData", definition);
        runtime->SetField(buff, "layer", input.layer);
        Call(list, "Add", {runtime->Unbox(buff)});
    }

    Object* RoguelikeTopicDetail() {
        auto* table = Keep(Static(Type("Torappu", "RoguelikeTopicDB"), "get_data"));
        auto* details = runtime->GetField<Object*>(table, "details");
        return Keep(Call(details, "get_Item", {String(configuration.topic_id)}));
    }

    void PopulateRelics(Object* input) {
        if (configuration.relics.empty() && !configuration.squad) return;
        auto* detail = RoguelikeTopicDetail();
        auto* list = runtime->GetField<Object*>(input, "relicBuffs");
        for (const auto& relic : configuration.relics) AddRelic(list, detail, relic, false);
        if (configuration.squad) AddRelic(list, detail, *configuration.squad, true);
    }

    Object* CreateBlackboard(const std::vector<BlackboardValueInput>& values, bool resolve_named_direction = true) {
        auto* result = New(Type("Torappu", "Blackboard"));
        auto* pair_type = Type("Torappu", "Blackboard+DataPair");
        for (const auto& value : values) {
            auto* pair = New(pair_type, false);
            auto number = value.value;
            const bool named_direction = resolve_named_direction && value.key == "direction" && value.value_string &&
                (*value.value_string == "UP" || *value.value_string == "RIGHT" ||
                 *value.value_string == "DOWN" || *value.value_string == "LEFT");
            if (named_direction) {
                number = static_cast<float>(Enum("Torappu", "SharedConsts+Direction", *value.value_string, "Torappu.Common"));
            }
            Token(pair, native::MethodId::ConstructBlackboardFloat, {String(value.key), &number});
            if (value.value_string && !named_direction) SetText(pair, "valueStr", *value.value_string);
            // DataPair 是值类型；原版集合接收未装箱的数据并处理引用写入。
            Call(result, "Add", {runtime->Unbox(pair)});
        }
        return result;
    }

    void PopulateOuterBuffs(Object* input, const std::vector<GeneratedEffectInput>& effects,
                            bool resolve_named_direction) {
        auto* list = runtime->GetField<Object*>(input, "outerBuffs");
        for (const auto& effect : effects) {
            auto* buff = New(Type("Torappu", "RoguelikeBuff"));
            SetText(buff, "key", effect.key);
            SetReference(buff, "blackboard", CreateBlackboard(effect.blackboard, resolve_named_direction));
            Call(list, "Add", {buff});
        }
    }

    std::vector<std::vector<BlackboardValueInput>> ResolveRuneTargets(
            const GeneratedEffectInput& effect, Object* level) {
        if (!effect.enemy_db_id) return {effect.blackboard};
        if (std::any_of(effect.blackboard.begin(), effect.blackboard.end(),
                [](const auto& value) { return value.key == "enemy"; })) {
            throw std::runtime_error("Generated rune mixes enemy DB identity and level alias");
        }
        std::vector<std::vector<BlackboardValueInput>> result;
        auto* enemies = runtime->GetField<Object*>(level, "enemies");
        if (enemies == nullptr) throw std::runtime_error("Original LevelData has no enemy array");
        std::set<std::string> seen;
        const auto count = ReadBox<std::int32_t>(*runtime, Call(enemies, "get_Length"));
        for (std::int32_t index = 0; index < count; ++index) {
            auto* enemy = Keep(runtime->ArrayGetValue(enemies, index));
            if (enemy == nullptr || OptionalString(runtime->GetField<Object*>(enemy, "key")) != *effect.enemy_db_id) continue;
            auto alias = OptionalString(Keep(Call(enemy, "get_keyInLevel")));
            if (alias.empty()) throw std::runtime_error("Original enemy has an empty level alias");
            if (!seen.insert(alias).second) continue;
            auto values = effect.blackboard;
            values.push_back({"enemy", 0, alias});
            result.push_back(std::move(values));
        }
        // 本关没有指定敌人时不生成该 Rune，避免空筛选作用于全部敌人。
        return result;
    }

    void PopulateRuneSelector(Object* rune, const RuneSelectorInput& input) {
        auto* selector = runtime->GetField<Object*>(rune, "selector");
        if (selector == nullptr) {
            selector = NewField(rune, "selector");
            SetReference(rune, "selector", selector);
        }
        for (const auto& [name, value] : input.integer_fields) runtime->SetField(selector, name, value);
        for (const auto& [name, value] : input.byte_fields) runtime->SetField(selector, name, value);
        for (const auto& [name, values] : input.filters) {
            auto* filter = values ? NewField(selector, name) : nullptr;
            if (values) {
                for (const auto& value : *values) Call(filter, "Add", {String(value)});
            }
            SetReference(selector, name, filter);
        }
    }

    Object* AddRune(Object* runes, std::string_view key, const std::vector<BlackboardValueInput>& blackboard,
                    bool resolve_named_direction) {
        auto* rune = New(Type("Torappu", "RuneData"));
        SetText(rune, "key", key);
        SetReference(rune, "blackboard", CreateBlackboard(blackboard, resolve_named_direction));
        Call(runes, "Add", {rune});
        return rune;
    }

    void PopulateRunes(Object* input, Object* level) {
        const bool generated = configuration.generated_effects && !configuration.generated_effects->runes.empty();
        if (!generated && !configuration.rune_packages) return;
        auto* holder = New(Type("Torappu", "RuneTable+PackedRuneInput"));
        auto* packages = NewField(holder, "runes");
        const auto new_package = [&]() {
            auto* package = New(Type("Torappu", "RuneTable+PackedRuneData"));
            auto* runes = NewField(package, "runes");
            SetReference(package, "runes", runes);
            Call(packages, "Add", {package});
            return std::pair{package, runes};
        };
        if (generated) {
            auto [package, runes] = new_package();
            SetText(package, "id", "arkstudio-background-effects");
            for (const auto& effect : configuration.generated_effects->runes) {
                for (const auto& values : ResolveRuneTargets(effect, level)) {
                    AddRune(runes, effect.key, values, true);
                }
            }
        }
        if (configuration.rune_packages) {
            for (const auto& selected : *configuration.rune_packages) {
                auto [package, runes] = new_package();
                SetReference(package, "id", selected.id ? String(*selected.id) : nullptr);
                SetReference(package, "mutexGroupKey", selected.mutex_group_key ? String(*selected.mutex_group_key) : nullptr);
                SetReference(package, "description", selected.description ? String(*selected.description) : nullptr);
                runtime->SetField(package, "points", selected.points);
                for (const auto& entry : selected.runes) {
                    auto* rune = AddRune(runes, entry.key, entry.blackboard, false);
                    if (entry.selector) PopulateRuneSelector(rune, *entry.selector);
                }
            }
        }
        if (IsCooperateMode()) {
            const auto pkg_count = ReadBox<std::int32_t>(*runtime, Call(packages, "get_Count"));
            if (pkg_count >= 2) {
                float all_side_val = 1.0f;
                for (std::int32_t i = 0; i < pkg_count; ++i) {
                    auto* pkg = Keep(Call(packages, "get_Item", {&i}));
                    if (pkg == nullptr) continue;
                    auto* runes = runtime->GetField<Object*>(pkg, "runes");
                    if (runes == nullptr) continue;
                    const auto rune_count = ReadBox<std::int32_t>(*runtime, Call(runes, "get_Count"));
                    for (std::int32_t j = 0; j < rune_count; ++j) {
                        auto* rune = Keep(Call(runes, "get_Item", {&j}));
                        if (rune == nullptr) continue;
                        auto* bb = runtime->GetField<Object*>(rune, "blackboard");
                        if (bb == nullptr) {
                            bb = New(Type("Torappu", "Blackboard"));
                            SetReference(rune, "blackboard", bb);
                        }
                        Token(bb, native::MethodId::AssignBlackboardFloat, {String("all_side"), &all_side_val});
                    }
                }
            }
        }
        SetReference(holder, "runes", packages);
        SetReference(input, "runeInput", holder);
    }

    std::uint32_t OperatorUniqueId(std::size_t operator_index, Object* player) {
        if (operator_index >= configuration.operators.size()) {
            throw std::runtime_error("Entry target slot is out of range of the configured roster");
        }
        auto instance = static_cast<std::int32_t>(operator_index + 1);
        bool character = true;
        bool assist = false;
        auto side = Enum("Torappu", "PlayerSide", "DEFAULT", "Torappu.Common");
        const auto uid = ReadBox<std::uint32_t>(*runtime, Token(nullptr, native::MethodId::GetPlayerCardId, {&instance, &character, &assist, &side}));
        auto* characters = runtime->GetField<Object*>(player, "characters");
        auto* selected = Keep(runtime->ArrayGetValue(characters, operator_index));
        if (runtime->GetField<std::uint32_t>(selected, "uniqueId") == uid) return uid;
        for (std::size_t index = 0; index < configuration.operators.size(); ++index) {
            auto* data = Keep(runtime->ArrayGetValue(characters, index));
            if (runtime->GetField<std::uint32_t>(data, "uniqueId") == uid) return uid;
        }
        throw std::runtime_error("Original entry target identity was not found in converted battle data: " +
            configuration.operators[operator_index].base_id);
    }

    void PopulateEntryState(Object* meta, Object* player) {
        if (const auto& inventory = configuration.topic_entry.scrap_inventory) {
            runtime->SetField(meta, "scrapInventoryCount", inventory->count);
            runtime->SetField(meta, "scrapInventoryLimit", inventory->limit);
            if (inventory->value) {
                runtime->SetField(meta, "scrapInventoryValue", *inventory->value);
            }
        }
        auto* emergency = runtime->GetField<Object*>(meta, "employCharDict");
        std::map<std::string, std::int32_t> emergency_counts;
        for (const auto& id : configuration.entry.emergency_operators) {
            ++emergency_counts[id];
        }
        for (const auto& [id, count] : emergency_counts) {
            std::int32_t value = count;
            Call(emergency, "Add", {String(id), &value});
        }
        if (configuration.entry.char_buffs.empty()) return;
        auto* detail = RoguelikeTopicDetail();
        auto* definitions = runtime->GetField<Object*>(detail, "charBuffData");
        auto* buffs = runtime->GetField<Object*>(meta, "charBuffs");
        for (const auto& input : configuration.entry.char_buffs) {
            auto* definition = Keep(Call(definitions, "get_Item", {String(input.id)}));
            if (definition == nullptr) throw std::runtime_error("Original character buff definition is unavailable: " + input.id);
            auto* buff = New(Type("Torappu", "RoguelikeGameCharBuffBattleData"), false);
            SetText(buff, "charBuffId", input.id);
            SetReference(buff, "buffs", runtime->GetField<Object*>(definition, "buffs"));
            auto* targets = NewField(buff, "charUniqueIds");
            SetReference(buff, "charUniqueIds", targets);
            for (const auto operator_index : input.operator_indices) {
                auto uid = OperatorUniqueId(operator_index, player);
                Call(targets, "Add", {&uid});
            }
            Call(buffs, "Add", {buff});
        }
    }

    void ConfigureRandomTargets(Object* player) {
        if (!configuration.entry.random_targets.empty() && !random_target_hook_installed) {
            auto* manager = Type("Torappu.Battle.Roguelike", "RoguelikeBattleManager");
            if (runtime->GetStaticField<Object*>(manager, "__Hotfix0_Init") != nullptr) {
                throw std::runtime_error("Original roguelike manager Init hook already has an owner");
            }
            random_target_hook_installed = true;
            // 原版 Init 完整执行后才替换缓存，保留随机流推进与其他初始化行为。
            ExecuteLua(R"lua(
local manager = CS.Torappu.Battle.Roguelike.RoguelikeBattleManager
xlua.private_accessible(manager)
xlua.private_accessible(CS.Torappu.Battle.Roguelike.Internal.CRandomTargetAttribute)
xlua.private_accessible(CS.Torappu.Battle.Roguelike.Internal.CRandomTargetAttributeRandomMulti)
require('xlua.util').hotfix_ex(manager, 'Init', function(self, ...)
  self:Init(...)
  local state = __ark_player_battle_lifecycle
  for _, choice in ipairs(state.randomTargets) do
    local input = self.m_input.relicBuffs[choice.relicIndex]
    local data = input.relicData.buffs[choice.featureIndex]
    assert(data.key == choice.key, 'Random target effect identity differs')
    local ordinal, expected = 0, 0
    for i = 0, self.m_input.relicBuffs.Count - 1 do
      local entry = self.m_input.relicBuffs[i]
      if entry.relicData == input.relicData and entry.layer == input.layer then
        expected = expected + 1
        if i <= choice.relicIndex then ordinal = ordinal + 1 end
      end
    end
    local matches = {}
    for i = 0, self.relics.Count - 1 do
      local relic = self.relics[i]
      if relic.data == data and relic.stackLayer == input.layer then
        matches[#matches + 1] = relic
      end
    end
    assert(#matches == expected and ordinal > 0, 'Random target relic instances differ')
    local cache = matches[ordinal].m_cachedCharacters
    local ids = choice.ids
    assert(cache ~= nil and cache.Count == #ids, 'Original random target count differs')
    local selected = {}
    for _, uid in ipairs(ids) do
      for j = 0, self.m_playerData.characters.Length - 1 do
        local character = self.m_playerData.characters[j]
        if character.uniqueId == uid then selected[#selected + 1] = character end
      end
    end
    assert(#selected == #ids, 'Configured target is not an original battle character')
    cache:Clear()
    for _, character in ipairs(selected) do cache:Add(character) end
    state.randomApplied = state.randomApplied + 1
  end
end)
)lua");
            if (runtime->GetStaticField<Object*>(manager, "__Hotfix0_Init") == nullptr) {
                throw std::runtime_error("Original random target initialization adapter was not installed");
            }
        }
        if (!random_target_hook_installed) return;
        std::string targets = "__ark_player_battle_lifecycle.randomTargets = {";
        for (const auto& choice : configuration.entry.random_targets) {
            targets += "{relicIndex=" + std::to_string(choice.relic_index) + ",featureIndex=" +
                std::to_string(choice.feature_index) + ",key=" + nlohmann::json(choice.feature_key).dump() + ",ids={";
            for (const auto operator_index : choice.operator_indices) {
                targets += std::to_string(OperatorUniqueId(operator_index, player)) + ",";
            }
            targets += "}},";
        }
        ExecuteLua(targets + "}; __ark_player_battle_lifecycle.randomApplied = 0");
    }

    void ConfirmRandomTargets() {
        if (random_targets_confirmed || configuration.entry.random_targets.empty()) return;
        auto* values = Keep(ExecuteLua("return __ark_player_battle_lifecycle.randomApplied == " +
            std::to_string(configuration.entry.random_targets.size())));
        if (values == nullptr || !ReadBox<bool>(*runtime, Keep(runtime->ArrayGetValue(values, 0)))) {
            throw std::runtime_error("Original random target cache adapter did not complete before battle readiness");
        }
        random_targets_confirmed = true;
    }

    Object* CreateRoguelikeInput(Object* in_params, Object* player) {
        auto* result = New(Type("Torappu.Battle.Roguelike", "RoguelikeInput"));
        EmptyCollection(result, "outerBuffs");
        EmptyCollection(result, "relicBuffs");
        EmptyCollection(result, "extraBuffs");
        PopulateRelics(result);
        if (configuration.generated_effects) {
            PopulateOuterBuffs(result, configuration.generated_effects->outer_buffs,
                               !configuration.generated_effects->original_entry);
        }
        PopulateOuterBuffs(result, configuration.topic_outer_buffs, false);
        runtime->SetField(result, "hp", configuration.hp);
        runtime->SetField(result, "maxHp", configuration.max_hp);
        runtime->SetField(result, "shield", configuration.shield);
        auto* meta = NewField(in_params, "roguelikeMeta", false);
        SetText(meta, "topicId", configuration.topic_id);
        runtime->SetField(meta, "mode", Enum("Torappu", "RoguelikeTopicMode", "NORMAL"));
        auto node_type = configuration.node_type;
        runtime->SetField(meta, "nodeType", node_type);
        auto* node = New(Type("Torappu", "RoguelikeDungeonNode"));
        Call(node, "set_originNodeType", {&node_type});
        auto* node_type_string = Keep(Call(node, "GetNodeTypeString"));
        if (node_type_string == nullptr) {
            throw std::runtime_error("Original roguelike node type string is unavailable");
        }
        SetReference(meta, "nodeTypeString", node_type_string);
        runtime->SetField(meta, "gold", configuration.gold);
        runtime->SetField(meta, "remainPopulation", configuration.remain_population);
        runtime->SetField(meta, "seed", configuration.seed);
        // 未配置的其他主题模块保留空集合；不从当前持有物品重建历史状态。
        for (const auto* field : {"tmpCharList", "charBuffs", "diceRoll", "boxInfo",
                                  "fragmentCarryCharUniqueList", "enemyHpInfo",
                                  "hasCandleHolderBuffCharDict", "employCharDict"}) {
            EmptyCollection(meta, field);
        }
        auto* enemy_hp = runtime->GetField<Object*>(meta, "enemyHpInfo");
        for (const auto& [id, ratio] : configuration.enemy_hp_ratios) {
            auto value = ratio;
            Call(enemy_hp, "Add", {String(id), &value});
        }
        auto* temporary_operators = runtime->GetField<Object*>(meta, "tmpCharList");
        for (const auto& op : configuration.temporary_operators) {
            Call(temporary_operators, "Add", {CreateOperator(op.character, op.player_instance_id, true)});
        }
        PopulateEntryState(meta, player);
        SetValue(result, "meta", meta);
        SetValue(in_params, "roguelikeMeta", meta);
        return result;
    }

    Object* CloneLevelPart(Object* source) {
        if (source == nullptr) throw std::runtime_error("Cannot clone missing original level data");
        return Keep(Call(source, "MemberwiseClone"));
    }

    Object* CloneLevelArray(Object* owner, std::string_view field) {
        auto* source = runtime->GetField<Object*>(owner, field);
        if (source == nullptr) return nullptr;
        auto* copy = Keep(Call(source, "Clone"));
        SetReference(owner, field, copy);
        return copy;
    }

    Object* PrepareScheduledLevel(Object* source) {
        // 只复制待改写的对象与数组；同进程重开不修改缓存中的原始关卡。
        auto* level = CloneLevelPart(source);
        auto* waves = CloneLevelArray(level, "waves");
        if (waves == nullptr) return level;
        std::set<std::string> applied;
        const auto length = [&](Object* array) {
            return array == nullptr ? 0 : ReadBox<std::int32_t>(*runtime, Call(array, "get_Length"));
        };
        for (std::int32_t w = 0; w < length(waves); ++w) {
            auto* wave = Keep(runtime->ArrayGetValue(waves, w));
            if (wave == nullptr) continue;
            wave = CloneLevelPart(wave);
            runtime->ArraySetValue(waves, w, wave);
            auto* fragments = CloneLevelArray(wave, "fragments");
            for (std::int32_t f = 0; f < length(fragments); ++f) {
                auto* fragment = Keep(runtime->ArrayGetValue(fragments, f));
                if (fragment == nullptr) continue;
                fragment = CloneLevelPart(fragment);
                runtime->ArraySetValue(fragments, f, fragment);
                auto* actions = CloneLevelArray(fragment, "actions");
                for (std::int32_t a = 0; a < length(actions); ++a) {
                    auto* original = Keep(runtime->ArrayGetValue(actions, a));
                    if (original == nullptr) continue;
                    const auto key = OptionalString(runtime->GetField<Object*>(original, "key"));
                    if (!IsSpecialEnemy(key)) continue;
                    const auto id = std::to_string(w) + ":" + std::to_string(f) + ":" + std::to_string(a);
                    const bool selected = configuration.entry.special_enemy_events.contains(id);
                    if (selected) applied.insert(id);
                    auto* random_group = runtime->GetField<Object*>(original, "randomSpawnGroupKey");
                    if (OptionalString(random_group).empty()) continue;
                    auto* action = CloneLevelPart(original);
                    runtime->ArraySetValue(actions, a, action);
                    if (!selected) runtime->SetField(action, "count", std::int32_t{0});
                    // 原版预处理器仅将非空 randomSpawnGroupKey 的动作纳入随机选择。
                    SetText(action, "randomSpawnGroupKey", "");
                    SetText(action, "randomSpawnGroupPackKey", "");
                }
            }
        }
        if (applied != configuration.entry.special_enemy_events) {
            throw std::runtime_error("Configured special enemy event is absent from original level");
        }
        return level;
    }

    #include "battle_boxes.inl"
    #include "battle_opening.inl"

    void PopulateBattleStage(Object* input) {
        Object* stage = nullptr;
        if (configuration.sandbox.enabled && !configuration.stage_id.empty()) {
            auto* stage_table = Keep(Static(Type("Torappu", "StageDB"), "get_data"));
            auto* stages = stage_table ? runtime->GetField<Object*>(stage_table, "stages") : nullptr;
            Object* stage_data = nullptr;
            if (stages != nullptr &&
                ReadBox<bool>(*runtime, Call(stages, "TryGetValue", {String(configuration.stage_id), &stage_data})) &&
                stage_data != nullptr) {
                stage = Keep(Token(nullptr, native::MethodId::CreateStageInfo, {Keep(stage_data)}));
            }
        }
        if (stage == nullptr) {
            stage = NewField(input, "stageInfo", false);
            SetText(stage, "stageId", configuration.stage_id);
            SetText(stage, "levelId", configuration.level_id);
            SetText(stage, "code", configuration.stage_code);
            SetText(stage, "name", configuration.stage_name);
        } else {
            if (!configuration.level_id.empty()) SetText(stage, "levelId", configuration.level_id);
            if (!configuration.stage_code.empty()) SetText(stage, "code", configuration.stage_code);
            if (!configuration.stage_name.empty()) SetText(stage, "name", configuration.stage_name);
        }
        runtime->SetField(stage, "difficulty", configuration.difficulty);
        if (configuration.sandbox.stage_type) {
            runtime->SetField(stage, "stageType", *configuration.sandbox.stage_type);
        }
        SetValue(input, "stageInfo", stage);
    }

    void PopulateGameMode(Object* input, Object* player, std::int32_t side,
                          const CooperateSideBuild* coop_my_build = nullptr,
                          const CooperateSideBuild* coop_partner_build = nullptr) {
        auto* type = Type("Torappu.Battle", "GameModeMeta");
        auto* mode = New(type, false);
        bool allow_manual_tick = false;
        if (IsCooperateMode() && coop_my_build != nullptr && coop_partner_build != nullptr) {
            runtime->SetField(mode, "modeType",
                runtime->GetStaticField<std::uint8_t>(
                    Type("Torappu.Battle", "GameModeMeta+GameModeType"), "COOPERATE"));
            SetReference(mode, "extraData", CreateCooperateInput(*coop_my_build, *coop_partner_build));
            allow_manual_tick = true;
        } else if (IsRoguelikeMode()) {
            auto* roguelike = CreateRoguelikeInput(input, player);
            const char* mode_name = configuration.sandbox.enabled
                ? configuration.sandbox.game_mode.c_str()
                : (configuration.node_type == 262144 ? "ROGUELIKE_DUEL" : "ROGUELIKE");
            runtime->SetField(mode, "modeType",
                runtime->GetStaticField<std::uint8_t>(
                    Type("Torappu.Battle", "GameModeMeta+GameModeType"), mode_name));
            SetReference(mode, "extraData", roguelike);
        } else {
            runtime->SetField(mode, "modeType",
                runtime->GetStaticField<std::uint8_t>(
                    Type("Torappu.Battle", "GameModeMeta+GameModeType"),
                    configuration.sandbox.game_mode));
            SetReference(mode, "extraData", nullptr);
        }
        runtime->SetField(mode, "isDeterministic", true);
        runtime->SetField(mode, "allowManualTick", allow_manual_tick);
        runtime->SetField(mode, "playerSide", side);
        const auto optional_mode = runtime->ConstructNullableValue(
            runtime->FieldClass(runtime->GetObjectClass(input), "gameModeMeta"), mode);
        runtime->SetField(input, "gameModeMeta", optional_mode.data(), optional_mode.size());
    }

    Object* LoadSandboxLevel() {
        if (configuration.sandbox.custom_level_json_path) {
            step = "load_custom_level_json";
            const auto path = PathFromUtf8(*configuration.sandbox.custom_level_json_path);
            std::ifstream stream(path, std::ios::binary | std::ios::ate);
            if (!stream) {
                throw std::runtime_error("Cannot open custom LevelData JSON: " + *configuration.sandbox.custom_level_json_path);
            }
            const auto size = stream.tellg();
            std::string json_text(static_cast<std::size_t>(size), '\0');
            stream.seekg(0);
            if (!stream.read(json_text.data(), static_cast<std::streamsize>(size))) {
                throw std::runtime_error("Cannot read custom LevelData JSON");
            }
            auto* level_type = ReflectionType("Torappu.LevelData, Assembly-CSharp");
            auto* level = Keep(Token(nullptr, native::MethodId::DeserializeJson, {String(json_text), level_type}));
            if (level == nullptr) {
                throw std::runtime_error("JsonConvert.DeserializeObject returned null for custom LevelData");
            }
            return level;
        }
        auto* level = Keep(Static(Type("Torappu.Battle", "LevelUtils"), "LoadLevel", {String(configuration.level_id)}));
        if (level == nullptr) {
            throw std::runtime_error("Original LevelUtils.LoadLevel returned null: " + configuration.level_id);
        }
        return level;
    }

    void ApplySandboxLevelOverrides(Object* level) {
        const auto& sb = configuration.sandbox;
        const auto& opts = sb.level_options;
        if (opts.character_limit || opts.max_life_point || opts.initial_cost || opts.max_cost ||
            opts.cost_increase_time || opts.move_multiplier || opts.max_play_time || opts.is_training_level) {
            step = "apply_sandbox_level_options";
            auto* options = CloneLevelPart(runtime->GetField<Object*>(level, "options"));
            if (opts.character_limit) runtime->SetField(options, "characterLimit", *opts.character_limit);
            if (opts.max_life_point) runtime->SetField(options, "maxLifePoint", *opts.max_life_point);
            if (opts.max_cost) runtime->SetField(options, "maxCost", *opts.max_cost);
            if (opts.initial_cost) runtime->SetField(options, "initialCost", *opts.initial_cost);
            if (opts.cost_increase_time) runtime->SetField(options, "costIncreaseTime", *opts.cost_increase_time);
            if (opts.move_multiplier) runtime->SetField(options, "moveMultiplier", *opts.move_multiplier);
            if (opts.max_play_time) runtime->SetField(options, "maxPlayTime", *opts.max_play_time);
            if (opts.is_training_level) runtime->SetField(options, "isTrainingLevel", *opts.is_training_level);
            SetReference(level, "options", options);
        }
        if (!sb.tile_overrides.empty()) {
            step = "apply_sandbox_tile_overrides";
            auto* map_data = CloneLevelPart(runtime->GetField<Object*>(level, "mapData"));
            auto* tiles = CloneLevelArray(map_data, "tiles");
            if (tiles == nullptr) throw std::runtime_error("LevelData.mapData.tiles is null");
            const auto count = ReadBox<std::int32_t>(*runtime, Call(tiles, "get_Length"));
            for (const auto& ov : sb.tile_overrides) {
                auto r = ov.row;
                auto c = ov.col;
                auto* existing = Keep(Call(map_data, "get_Item", {&r, &c}));
                if (existing == nullptr) {
                    throw std::runtime_error("Tile override out of bounds: (" + std::to_string(r) + "," + std::to_string(c) + ")");
                }
                std::int32_t slot = -1;
                for (std::int32_t i = 0; i < count; ++i) {
                    if (runtime->ArrayGetValue(tiles, i) == existing) {
                        slot = i;
                        break;
                    }
                }
                if (slot < 0) {
                    throw std::runtime_error("Tile override slot not found in mapData.tiles");
                }
                auto* cloned = Keep(Call(existing, "DeepClone"));
                if (ov.tile_key) SetText(cloned, "tileKey", *ov.tile_key);
                if (ov.height_type) runtime->SetField(cloned, "heightType", *ov.height_type);
                if (ov.buildable_type) runtime->SetField(cloned, "buildableType", *ov.buildable_type);
                if (ov.passable_mask) runtime->SetField(cloned, "passableMask", *ov.passable_mask);
                runtime->ArraySetValue(tiles, slot, cloned);
            }
            SetReference(level, "mapData", map_data);
        }
        if (!sb.global_buffs.empty() || sb.replace_global_buffs) {
            step = "apply_sandbox_global_buffs";
            auto* gb_type = Type("Torappu", "LevelData+GlobalBuffData");
            auto* existing = sb.replace_global_buffs ? nullptr : runtime->GetField<Object*>(level, "globalBuffs");
            const auto existing_count = existing ? ReadBox<std::int32_t>(*runtime, Call(existing, "get_Length")) : 0;
            const auto total = static_cast<std::size_t>(existing_count) + sb.global_buffs.size();
            auto* merged = Keep(runtime->NewArray(gb_type, total));
            for (std::int32_t i = 0; i < existing_count; ++i) {
                runtime->ArraySetValue(merged, i, runtime->ArrayGetValue(existing, i));
            }
            for (std::size_t idx = 0; idx < sb.global_buffs.size(); ++idx) {
                const auto& src = sb.global_buffs[idx];
                auto* item = New(gb_type);
                SetText(item, "prefabKey", src.prefab_key);
                SetReference(item, "blackboard", CreateBlackboard(src.blackboard, false));
                if (src.override_camera_effect) SetText(item, "overrideCameraEffect", *src.override_camera_effect);
                runtime->SetField(item, "passProfessionMaskFlag", src.pass_profession_mask_flag);
                runtime->ArraySetValue(merged, static_cast<std::int32_t>(existing_count + idx), item);
            }
            SetReference(level, "globalBuffs", merged);
        }
    }

    void BuildInput() {
        auto* level = configuration.sandbox.enabled
            ? LoadSandboxLevel()
            : Keep(Static(Type("Torappu.Battle", "LevelUtils"), "LoadLevel", {String(configuration.level_id)}));
        if (level == nullptr) {
            throw std::runtime_error("Original LevelUtils.LoadLevel returned null: " + configuration.level_id);
        }
        step = "prepare_scheduled_level";
        level = PrepareScheduledLevel(level);
        if (configuration.entry.initial_cost) {
            step = "configure_initial_cost";
            auto* options = CloneLevelPart(runtime->GetField<Object*>(level, "options"));
            const auto cost = *configuration.entry.initial_cost;
            if (cost > runtime->GetField<std::int32_t>(options, "maxCost")) {
                throw std::runtime_error("Initial deployment cost exceeds the original level maximum");
            }
            runtime->SetField(options, "initialCost", cost);
            SetReference(level, "options", options);
        }
        if (configuration.sandbox.enabled) {
            ApplySandboxLevelOverrides(level);
        }
        step = "configure_boxes";
        ConfigureBoxes(level);
        if (IsCooperateMode()) {
            InjectCooperateSharedEndTiles(level);
        }

        engine::BattleHookBus::Instance().ResetAllListeners(runtime);

        std::optional<engine::CustomManifest> parsed_manifest;
        if (configuration.sandbox.enabled && !configuration.sandbox.custom_manifest_json.empty()) {
            step = "parse_custom_manifest";
            parsed_manifest = engine::ParseCustomManifest(configuration.sandbox.custom_manifest_json,
                                                          configuration.sandbox.custom_manifest_dir);
            step = "prepare_custom_manifest_pre_convert";
            engine::CustomRuntime::Instance().PreparePreConvert(*runtime, *parsed_manifest, level);
        }

        auto difficulty = configuration.difficulty;
        auto side = Enum("Torappu", "PlayerSide", "DEFAULT", "Torappu.Common");
        bool is_memory = false;
        bool reset_ids = true;
        bool submit_predefined_slots = configuration.sandbox.enabled
            ? configuration.sandbox.submit_predefined_slots : false;
        auto* in_out = Instance("Torappu.Battle", "BattleInOut");
        Object* game_tag = nullptr;
        const std::string tag_name = IsRoguelikeMode()
            ? std::string("roguelike")
            : configuration.sandbox.game_tag;
        if (!tag_name.empty()) {
            game_tag = Keep(Token(in_out, native::MethodId::PrepareGameTag, {String(tag_name)}));
            if (!game_tag || runtime->ReadString(runtime->GetField<Object*>(game_tag, "gameTag")) != tag_name) {
                throw std::runtime_error("Original game tag was not prepared: " + tag_name);
            }
        }

        Object* player = nullptr;
        std::vector<CooperateSideBuild> coop_builds;
        const CooperateSideBuild* coop_my_build = nullptr;
        const CooperateSideBuild* coop_partner_build = nullptr;

        if (IsCooperateMode()) {
            step = "convert_cooperate_player_data_list";
            const auto& coop = configuration.sandbox.cooperate;
            const auto side_a = Enum("Torappu", "PlayerSide", "SIDE_A", "Torappu.Common");
            const auto side_b = Enum("Torappu", "PlayerSide", "SIDE_B", "Torappu.Common");
            const bool is_side_b = (coop.player_side == 2);
            const std::vector<CooperateSideSpec> specs = {
                CooperateSideSpec{
                    side_a,
                    is_side_b ? std::string_view(coop.partner_uid) : std::string_view(coop.player_uid),
                    is_side_b ? &coop.partner_operators : &configuration.operators,
                    /*append_manifest_ops=*/false,
                },
                CooperateSideSpec{
                    side_b,
                    is_side_b ? std::string_view(coop.player_uid) : std::string_view(coop.partner_uid),
                    is_side_b ? &configuration.operators : &coop.partner_operators,
                    /*append_manifest_ops=*/false,
                },
            };
            coop_builds = BuildCooperatePlayerDataList(specs, parsed_manifest, level, difficulty,
                                                       submit_predefined_slots);
            side = is_side_b ? side_b : side_a;
            coop_my_build = is_side_b ? &coop_builds[1] : &coop_builds[0];
            coop_partner_build = is_side_b ? &coop_builds[0] : &coop_builds[1];
            player = coop_my_build->player_data;
        } else if (IsAutoChessMode()) {
            step = "create_autochess_empty_player_data";
            player = New(Type("Torappu.Battle", "BattlePlayerData"));
            runtime->SetField(player, "playerSide", side);
            SetReference(player, "characters",
                         Keep(runtime->NewArray(Type("Torappu.Battle", "BattleCharacterData"), 0)));
            SetReference(player, "tokens",
                         Keep(runtime->NewArray(Type("Torappu.Battle", "BattleCharacterData"), 0)));
        } else {
            step = "create_operators";
            const std::size_t custom_op_count = parsed_manifest ? parsed_manifest->operators.size() : 0;
            auto* characters = Keep(runtime->NewArray(Type("Torappu", "AdvancedCharacterInst"),
                configuration.operators.size() + custom_op_count));
            for (std::size_t index = 0; index < configuration.operators.size(); ++index) {
                runtime->ArraySetValue(characters, index, CreateOperator(configuration.operators[index],
                    static_cast<std::int32_t>(index + 1)));
            }
            if (parsed_manifest) {
                for (std::size_t cidx = 0; cidx < custom_op_count; ++cidx) {
                    const std::size_t slot = configuration.operators.size() + cidx;
                    runtime->ArraySetValue(characters, slot,
                        CreateCustomOperator(parsed_manifest->operators[cidx],
                            static_cast<std::int32_t>(slot + 1)));
                }
            }
            step = "convert_battle_player_data";
            player = Keep(Static(Type("Torappu.Battle", "BattleDataConverter"),
                "ConvertToBattlePlayerData", {characters, level, &difficulty, nullptr,
                    &is_memory, &side, &reset_ids, &submit_predefined_slots}));
            if (player == nullptr) {
                throw std::runtime_error("Original BattleDataConverter returned null player data");
            }
            ConfigureRandomTargets(player);
        }

        auto* input = New(Type("Torappu.Battle", "BattleInOut+InParams"), false);
        if (game_tag != nullptr) {
            SetValue(input, "gameTagMeta", game_tag);
        }
        SetText(input, "battleId", "arkstudio-local-" + record_identity + "-" + std::to_string(session_number));
        SetReference(input, "levelData", level);
        auto* players = NewField(input, "playerDataList");
        if (IsCooperateMode()) {
            for (const auto& build : coop_builds) {
                Call(players, "Add", {build.player_data});
            }
        } else {
            Call(players, "Add", {player});
        }
        SetReference(input, "playerDataList", players);
        runtime->SetField(input, "difficulty", difficulty);
        runtime->SetField(input, "isPractise", configuration.sandbox.enabled ? configuration.sandbox.is_practise : true);
        runtime->SetField(input, "sysMenuStyle",
            Enum("Torappu.Battle.UI", "BattleSysMenuStyle", "NO_REWARD"));
        runtime->SetField(input, "uploadBattleLog", false);

        if (IsCooperateMode()) {
            const auto& coop = configuration.sandbox.cooperate;
            step = "populate_cooperate_act_meta";
            auto* act_meta = NewField(input, "actMeta", false);
            SetText(act_meta, "activityId", coop.activity_id);
            runtime->SetField(act_meta, "overrideBattleFinish", false);
            runtime->SetField(act_meta, "backAsHomeAct", false);
            auto* bundle = New(Type("Torappu", "DataBundle"));
            Token(bundle, native::MethodId::DataBundleSetString, {String("actId"), String(coop.activity_id)});
            bool is_match = false;
            Token(bundle, native::MethodId::DataBundleSetBool, {String("is_match"), &is_match});
            SetReference(act_meta, "meta", bundle);
            SetValue(input, "actMeta", act_meta);
        } else if (IsAutoChessMode()) {
            const auto& ac = configuration.sandbox.autochess;
            step = "populate_autochess_meta_and_multiscene";
            auto* act_meta = NewField(input, "actMeta", false);
            SetText(act_meta, "activityId", ac.activity_id);
            runtime->SetField(act_meta, "overrideBattleFinish", false);
            runtime->SetField(act_meta, "backAsHomeAct", false);
            auto* bundle = New(Type("Torappu", "DataBundle"));
            Token(bundle, native::MethodId::DataBundleSetString, {String("mode_id"), String(ac.mode_id)});
            bool is_training = false;
            Token(bundle, native::MethodId::DataBundleSetBool, {String("is_training"), &is_training});
            SetReference(act_meta, "meta", bundle);
            SetValue(input, "actMeta", act_meta);

            auto* holder_cls = Type("Torappu.Battle", "AutoChessMultiSceneHolder");
            auto* holder = New(holder_cls, false);
            bool enable_multi = ac.enable_multi_player;
            Token(holder, native::MethodId::AutoChessMultiSceneHolderCtor,
                  {String(configuration.level_id), &enable_multi});
            multi_scene_holder = holder;
            SetReference(input, "multiSceneHolder", holder);
        }

        step = "populate_game_mode";
        PopulateBattleStage(input);
        PopulateGameMode(input, player, side, coop_my_build, coop_partner_build);
        step = "populate_runes";
        PopulateRunes(input, level);
        step = "bind_battle_input";

        Call(in_out, "SetInParams", {runtime->Unbox(input)});
        if (!ReadBox<bool>(*runtime, Call(in_out, "get_hasInput"))) {
            throw std::runtime_error("Original BattleInOut did not retain the input");
        }
        if (configuration.sandbox.enabled) {
            const bool need_reimport = !configuration.sandbox.tile_overrides.empty() ||
                                       configuration.sandbox.custom_level_json_path.has_value();
            engine::custom_map::CustomMapConfig map_cfg;
            if (!configuration.sandbox.custom_map_json.empty()) {
                step = "parse_custom_map_config";
                map_cfg = engine::custom_map::ParseCustomMapConfig(
                    nlohmann::json::parse(configuration.sandbox.custom_map_json));
            }
            custom_map_use_native_scene = !map_cfg.enabled;
            engine::custom_map::CustomMapSystem::Instance().ConfigureForBattle(map_cfg, need_reimport);
        }
        if (parsed_manifest.has_value()) {
            step = "prepare_native_custom_manifest";
            engine::CustomRuntime::Instance().PrepareForBattle(*runtime, *parsed_manifest, input);
            engine::CustomStageSystem::Instance().PrepareForBattle(*runtime, parsed_manifest->stage_mechanics);
            engine::ScriptEngine::Instance().PrepareForBattle(*runtime, parsed_manifest->scripts);
        }
        if (configuration.sandbox.enabled && !configuration.sandbox.post_level_lua.empty()) {
            step = "execute_sandbox_post_level_lua";
            ExecuteLua(configuration.sandbox.post_level_lua);
        }
        if (configuration.sandbox.enabled && !configuration.sandbox.pre_battle_lua.empty()) {
            step = "execute_sandbox_pre_battle_lua";
            ExecuteLua(configuration.sandbox.pre_battle_lua);
        }
        prepared_input = input;
    }

    void BeginCoroutineWait(Object* routine, Object*& wait, Object*& wrapped) {
        auto* wait_type = Type("Torappu", "WaitForStartCoroutine", "Torappu.Common");
        const auto* constructor = runtime->FindMethod(wait_type, ".ctor", 2);
        auto* delegate_type = Keep(runtime->ParameterType(constructor, 1));
        // 精确选择 Delegate.CreateDelegate(Type,Object,string)，由原版委托绑定器
        // 按 Func<IEnumerator,Coroutine> 签名匹配 MonoBehaviour.StartCoroutine。
        auto* starter = Keep(Token(nullptr, native::MethodId::CreateDelegate,
            {delegate_type, global_initializer, String("StartCoroutine")}));
        if (starter == nullptr) {
            throw std::runtime_error("Unity coroutine starter delegate could not be bound");
        }
        wait = New(wait_type, false);
        std::array<void*, 2> arguments{routine, starter};
        runtime->Call(wait, constructor, arguments);
        wrapped = Keep(Call(wait, "get_wrappedRoutine"));
        if (wrapped == nullptr) {
            throw std::runtime_error("Original coroutine completion wrapper has no routine");
        }
    }

    void BeginResourceGather() {
        step = "initialize_original_buff_templates";
        // 原版禁用模板数据库时，改从 holder 建立运行字典。
        auto* remote = Instance("Torappu.Config", "RemoteConfig", "Torappu.Common");
        if (ReadBox<bool>(*runtime, Call(remote, "get_disableBuffTemplateDB"))) {
            Token(Instance("Torappu.Battle", "BuffDB"), native::MethodId::LoadBuffTemplates);
        }
        step = "gather_original_battle_resources";
        auto* level = runtime->GetField<Object*>(prepared_input, "levelData");
        auto* players = runtime->GetField<Object*>(prepared_input, "playerDataList");
        auto difficulty = runtime->GetField<std::int32_t>(prepared_input, "difficulty");
        Object* routine = nullptr;
        if (IsAutoChessMode() && multi_scene_holder != nullptr) {
            auto* preload_levels = Keep(Token(multi_scene_holder,
                native::MethodId::AutoChessMultiSceneHolderGetPreloadLevelData, {}));
            if (preload_levels == nullptr) {
                throw std::runtime_error("AutoChessMultiSceneHolder.GetPreloadLevelData returned null");
            }
            routine = Keep(Token(collector, native::MethodId::ResourceCollectorGatherMultiLevelData,
                {preload_levels, players, pool_asset_loader, &difficulty}));
        } else {
            routine = Keep(Call(collector, "Gather", {level, players, pool_asset_loader, &difficulty}));
        }
        if (routine == nullptr) {
            throw std::runtime_error("Original ResourceCollector.Gather returned no coroutine");
        }
        BeginCoroutineWait(routine, gather_wait, gather_wrapped_routine);
        gather_started_ms = GetTickCount64();
        gather_running = true;
    }

    void BeginAutoChessSubSceneLoad() {
        step = "process_autochess_main_level_and_load_subscenes";
        auto* level = runtime->GetField<Object*>(prepared_input, "levelData");
        Token(multi_scene_holder, native::MethodId::AutoChessMultiSceneHolderProcessMainLevelData, {&level});
        SetReference(prepared_input, "levelData", Keep(level));
        auto* in_out = Instance("Torappu.Battle", "BattleInOut");
        Call(in_out, "SetInParams", {runtime->Unbox(prepared_input)});
        auto* routine = Keep(Token(multi_scene_holder,
            native::MethodId::AutoChessMultiSceneHolderDoSubSceneLoad, {}));
        if (routine == nullptr) {
            throw std::runtime_error("AutoChessMultiSceneHolder.DoSubSceneLoad returned no coroutine");
        }
        BeginCoroutineWait(routine, sub_scene_wait, sub_scene_wrapped_routine);
        gather_started_ms = GetTickCount64();
        sub_scene_running = true;
    }

    bool SubSceneLoadFinished() {
        if (!ReadBox<bool>(*runtime, Call(sub_scene_wait, "get_keepWaiting"))) {
            sub_scene_running = false;
            sub_scene_wait = nullptr;
            sub_scene_wrapped_routine = nullptr;
            return true;
        }
        if (GetTickCount64() - gather_started_ms >= kResourceGatherTimeoutMs) {
            throw std::runtime_error(
                "AutoChessMultiSceneHolder.DoSubSceneLoad did not complete within 120 seconds");
        }
        return false;
    }

    bool ResourceGatherFinished() {
        if (!ReadBox<bool>(*runtime, Call(gather_wait, "get_keepWaiting"))) {
            gather_running = false;
            return true;
        }
        if (GetTickCount64() - gather_started_ms >= kResourceGatherTimeoutMs) {
            throw std::runtime_error(
                "Original ResourceCollector.Gather did not complete within 120 seconds; inspect the Unity error log");
        }
        return false;
    }

    void PreloadResourcesAndLoadMap() {
        step = "preload_original_battle_pools";
        auto* runtime_configs = Keep(Call(collector, "GetRuntimeLoadConfigs"));
        if (runtime_configs == nullptr) {
            throw std::runtime_error("Original ResourceCollector returned no runtime load configuration");
        }
        SetReference(prepared_input, "runtimeLoadConfig", runtime_configs);
        auto* in_out = Instance("Torappu.Battle", "BattleInOut");
        Call(in_out, "SetInParams", {runtime->Unbox(prepared_input)});
        auto* preloads = Keep(Call(collector, "GetPreloadConfigs"));
        if (preloads == nullptr) {
            throw std::runtime_error("Original ResourceCollector returned no preload configuration");
        }
        engine::CustomRuntime::Instance().PreSynthesizeExternalAssets(*runtime);
        // 精确选择 IList<ObjectConfig>，避免同参数数量的 PreloadConfigAsset 重载。
        Token(nullptr, native::MethodId::LoadPools, {preloads});
        engine::CustomRuntime::Instance().PreloadManifestAssets(*runtime, collector, preloads);

        step = "load_original_map_scene_async";
        scene_operation = LoadOriginalMapScene(in_out);
        if (scene_operation == nullptr) throw std::runtime_error("Unity did not start the map scene load");
        // 场景内原版 BattleLauncher 读取已绑定输入并建场。
        state = BattleStartupState::LoadingBattleScene;
    }

    bool ShouldUseEmptyBattleScene() const noexcept {
        if (!configuration.sandbox.enabled) return false;
        if (configuration.sandbox.external_scene_bundle &&
            !configuration.sandbox.external_scene_bundle->empty()) {
            return false;
        }
        if (configuration.sandbox.scene_name && !configuration.sandbox.scene_name->empty()) {
            return *configuration.sandbox.scene_name == "empty_scene";
        }
        return !configuration.sandbox.custom_map_json.empty() && !custom_map_use_native_scene;
    }

    Object* LoadOriginalMapScene(Object* in_out) {
        auto mode = Enum("UnityEngine.SceneManagement", "LoadSceneMode", "Single", "UnityEngine.CoreModule");
        bootstrap_empty_scene_pending = false;
        if (ShouldUseEmptyBattleScene()) {
            UnloadExternalBundles();
            Call(in_out, "set_sceneAssetPath", {String("empty_scene")});
            bootstrap_empty_scene_pending = true;
            return Keep(Token(nullptr, native::MethodId::LoadSceneAsync, {String("empty_scene"), &mode}));
        }
        if (configuration.sandbox.enabled && configuration.sandbox.external_scene_bundle &&
            !configuration.sandbox.external_scene_bundle->empty()) {
            UnloadExternalBundles();
            for (const auto& dep_path : configuration.sandbox.external_dep_bundles) {
                if (dep_path.empty()) continue;
                try {
                    if (Object* dep_ab = Token(nullptr, native::MethodId::AssetBundleLoadFromFile, {String(dep_path)})) {
                        external_bundle_roots.emplace_back(*runtime, dep_ab);
                    }
                } catch (const std::exception& err) {
                    PlayerLog(log, "external_dep_bundle_skip path=" + dep_path + " reason=" + err.what());
                }
            }
            const auto& scene_bundle_path = *configuration.sandbox.external_scene_bundle;
            Object* scene_ab = Token(nullptr, native::MethodId::AssetBundleLoadFromFile, {String(scene_bundle_path)});
            if (scene_ab == nullptr) {
                throw std::runtime_error("Failed to load external scene AssetBundle: " + scene_bundle_path);
            }
            external_bundle_roots.emplace_back(*runtime, scene_ab);
            Object* paths_arr = Token(scene_ab, native::MethodId::AssetBundleGetAllScenePaths, {});
            if (paths_arr == nullptr || runtime->ArrayLength(paths_arr) == 0) {
                throw std::runtime_error("External scene AssetBundle contains no Unity scenes: " + scene_bundle_path);
            }
            Object* raw_path_obj = runtime->ArrayGetValue(paths_arr, 0);
            const std::string raw_path = runtime->ReadString(raw_path_obj);
            std::string short_name = raw_path;
            if (const auto slash = short_name.find_last_of("/\\"); slash != std::string::npos) {
                short_name = short_name.substr(slash + 1);
            }
            if (short_name.size() > 6 && short_name.ends_with(".unity")) {
                short_name.resize(short_name.size() - 6);
            }
            Call(in_out, "set_sceneAssetPath", {String(raw_path)});
            return Keep(Token(nullptr, native::MethodId::LoadSceneAsync, {String(short_name), &mode}));
        }

        auto* level = runtime->GetField<Object*>(prepared_input, "levelData");
        Object* scene_name = nullptr;
        if (configuration.sandbox.enabled && configuration.sandbox.scene_name && !configuration.sandbox.scene_name->empty()) {
            scene_name = String(*configuration.sandbox.scene_name);
        } else {
            scene_name = Keep(Static(Type("Torappu.Battle", "LevelUtils"), "GetSceneName", {level}));
        }
        if (scene_name == nullptr) {
            throw std::runtime_error("Original LevelUtils.GetSceneName returned null");
        }
        auto* path = Keep(Static(Type("Torappu.Battle", "ResourceRouter"), "GetMapScenePath", {scene_name}));
        if (path == nullptr) {
            throw std::runtime_error("Original ResourceRouter.GetMapScenePath returned null");
        }
        Call(in_out, "set_sceneAssetPath", {path});
        return Keep(Static(Type("Torappu.Resource", "ResourceManager", "Torappu.Common"),
                           "LoadSceneAsync", {path, &mode}));
    }

    bool mode_table_loaded = false;
    bool campaign_table_loaded = false;
    bool activity_table_loaded = false;

    void SetIdleFrameRate(bool idle) {
        const bool interactive = IsInteractivePlayWindow();
        if (idle || interactive) {
            if (auto* qs = runtime->TryFindClass("UnityEngine", "QualitySettings", "UnityEngine.CoreModule")) {
                if (const auto* set_vsync = runtime->TryFindMethod(qs, "set_vSyncCount", 1, true)) {
                    // Keep vSyncCount=0 so Application.targetFrameRate (60) is honored instead of
                    // forcing 120 FPS (2x CPU) on 120Hz ProMotion displays (macOS Metal is always tear-free).
                    std::int32_t vsync = 0;
                    std::array<void*, 1> args{&vsync};
                    runtime->Call(nullptr, set_vsync, args);
                }
            }
        }
        if (auto* app = runtime->TryFindClass("UnityEngine", "Application", "UnityEngine.CoreModule")) {
            if (const auto* set_tfr = runtime->TryFindMethod(app, "set_targetFrameRate", 1, true)) {
                std::int32_t rate = idle ? 2 : (interactive ? 60 : -1);
                std::array<void*, 1> args{&rate};
                runtime->Call(nullptr, set_tfr, args);
            }
        }
    }

    std::string CurrentSceneKey() const {
        if (configuration.sandbox.enabled) {
            if (configuration.sandbox.external_scene_bundle &&
                !configuration.sandbox.external_scene_bundle->empty()) {
                return "ext:" + *configuration.sandbox.external_scene_bundle;
            }
            if (ShouldUseEmptyBattleScene()) {
                return "scene:empty_scene";
            }
            if (configuration.sandbox.scene_name && !configuration.sandbox.scene_name->empty()) {
                return "scene:" + *configuration.sandbox.scene_name;
            }
        }
        return "level:" + configuration.level_id;
    }

    bool ShouldSkipOpening() const noexcept {
        return fast_opening_requested ||
               (configuration.sandbox.enabled && configuration.sandbox.fast_opening);
    }

    bool FastForwardOpeningTileEffects() {
        if (!IsAlive(controller)) return false;
        try {
            auto* map = Call(controller, "get_map");
            if (!IsAlive(map)) return false;
            const auto h = ReadBox<std::int32_t>(*runtime, Call(map, "get_height"));
            const auto w = ReadBox<std::int32_t>(*runtime, Call(map, "get_width"));
            if (h <= 0 || w <= 0) return false;

            const auto* get_tile = runtime->FindBoundMethod(native::MethodId::MapGetTile);
            const auto* get_comps_in_children =
                runtime->FindBoundMethod(native::MethodId::GameObjectGetComponentsInChildren);
            if (!get_tile || !get_comps_in_children) return false;

            auto* fx_delay_cls = runtime->TryFindClass("Torappu.Fx", "FxDelay");
            auto* fx_type = fx_delay_cls ? runtime->ClassTypeObject(fx_delay_cls) : nullptr;
            auto* pe_cls = runtime->TryFindClass("Torappu.Battle.Effects", "ParticleEffect");
            auto* pe_type = pe_cls ? runtime->ClassTypeObject(pe_cls) : nullptr;

            bool include_inactive = true;
            float dt = 2.35f;
            bool with_children = true;
            bool restart = false;
            bool play_children = false;
            std::size_t fx_forced = 0;
            std::size_t pe_advanced = 0;

            for (std::int32_t r = 0; r < h; ++r) {
                for (std::int32_t c = 0; c < w; ++c) {
                    std::int32_t rr = r, cc = c;
                    std::array<void*, 2> targs{&rr, &cc};
                    auto* tile = runtime->Call(map, get_tile, targs);
                    if (!IsAlive(tile)) continue;
                    auto* tile_go = Call(tile, "get_gameObject");
                    if (!IsAlive(tile_go)) continue;

                    if (fx_type) {
                        std::array<void*, 2> args{fx_type, &include_inactive};
                        if (auto* arr = runtime->Call(tile_go, get_comps_in_children, args)) {
                            const std::size_t n = runtime->ArrayLength(arr);
                            for (std::size_t i = 0; i < n; ++i) {
                                auto* fx = runtime->ArrayGetValue(arr, i);
                                if (!IsAlive(fx)) continue;
                                const auto* get_delay = runtime->TryFindMethod(fx, "get_delayTime", 0);
                                const auto* force_end = runtime->TryFindMethod(fx, "ForceToEnd", 0);
                                if (get_delay && force_end) {
                                    const float delay = ReadBox<float>(*runtime, runtime->Call(fx, get_delay));
                                    if (delay <= 2.5f) {
                                        runtime->Call(fx, force_end);
                                        ++fx_forced;
                                    }
                                }
                            }
                        }
                    }

                    if (pe_type) {
                        std::array<void*, 2> args{pe_type, &include_inactive};
                        if (auto* arr = runtime->Call(tile_go, get_comps_in_children, args)) {
                            const std::size_t n = runtime->ArrayLength(arr);
                            for (std::size_t i = 0; i < n; ++i) {
                                auto* pe = runtime->ArrayGetValue(arr, i);
                                if (!IsAlive(pe)) continue;
                                ++pe_advanced;
                                auto* pe_obj_cls = runtime->GetObjectClass(pe);
                                if (runtime->HasField(pe_obj_cls, "m_animator")) {
                                    if (auto* anim = runtime->GetField<Object*>(pe, "m_animator"); IsAlive(anim)) {
                                        if (const auto* upd = runtime->TryFindMethod(anim, "Update", 1)) {
                                            std::array<void*, 1> uargs{&dt};
                                            runtime->Call(anim, upd, uargs);
                                        }
                                    }
                                }
                                if (runtime->HasField(pe_obj_cls, "m_particleSystem")) {
                                    if (auto* ps = runtime->GetField<Object*>(pe, "m_particleSystem"); IsAlive(ps)) {
                                        auto* ps_cls = runtime->GetObjectClass(ps);
                                        if (const auto* sim = runtime->TryFindMethod(ps_cls, "Simulate", 3)) {
                                            std::array<void*, 3> sargs{&dt, &with_children, &restart};
                                            runtime->Call(ps, sim, sargs);
                                        }
                                        if (runtime->HasField(pe_obj_cls, "_isLoop") &&
                                            runtime->GetField<bool>(pe, "_isLoop")) {
                                            if (const auto* play = runtime->TryFindMethod(ps_cls, "Play", 1)) {
                                                std::array<void*, 1> pargs{&play_children};
                                                runtime->Call(ps, play, pargs);
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
            PlayerLog(log, "fast_opening_fx_forwarded fx=" + std::to_string(fx_forced) +
                " pe=" + std::to_string(pe_advanced));
            return (fx_forced > 0 || pe_advanced > 0);
        } catch (const std::exception& err) {
            PlayerLog(log, "fast_opening_fx_error=" + std::string(err.what()));
            return false;
        }
    }

    void TrySkipOpeningPanel(Object* ui) {
        if (fast_opening_triggered || !ShouldSkipOpening() || !IsAlive(ui)) return;
        try {
            constexpr auto ui_namespace = "Torappu.Battle.UI";
            auto* machine = Call(ui, "get_stateMachine");
            auto* node = machine ? Call(machine, "get_currentState") : nullptr;
            if (!node || !runtime->IsInstance(node, Type(ui_namespace, "UIBattleStartState"))) {
                return;
            }
            auto* panel = runtime->GetField<Object*>(node, "_startPanel");
            if (!IsAlive(panel)) return;
            auto* finish_cb = runtime->GetField<Object*>(panel, "m_finishCb");
            if (finish_cb == nullptr) return;

            auto* perform = runtime->GetField<Object*>(panel, "_perform");
            if (IsAlive(perform)) {
                if (const auto* complete_m = runtime->TryFindMethod(perform, "CompleteMe", 0)) {
                    runtime->Call(perform, complete_m);
                }
            }
            if (runtime->GetField<Object*>(panel, "m_finishCb") != nullptr) {
                if (IsAlive(perform)) {
                    if (const auto* kill_m = runtime->TryFindMethod(perform, "Kill", 0)) {
                        runtime->Call(perform, kill_m);
                    }
                }
                if (runtime->GetField<Object*>(panel, "m_finishCb") != nullptr) {
                    bool completed = true;
                    Call(panel, "_OnComplete", {&completed});
                }
            }
            fast_opening_fx_pending = !FastForwardOpeningTileEffects();
            fast_opening_triggered = true;
            PlayerLog(log, "fast_opening_completed session=" + std::to_string(session_number));
        } catch (const std::exception& err) {
            fast_opening_triggered = true;
            PlayerLog(log, "fast_opening_fallback=" + std::string(err.what()));
        }
    }

    void StartSession() {
        fast_opening_triggered = false;
        fast_opening_fx_pending = false;
        bootstrap_empty_scene_pending = false;
        custom_map_use_native_scene = false;
        SetIdleFrameRate(false);
        MuteNonInteractiveAudio();
        if (IsRoguelikeMode() && !mode_table_loaded) {
            auto* table = Instance("Torappu", "RoguelikeTopicDB");
            if (!ReadBox<bool>(*runtime, Static(Type("Torappu.DB", "DBLoader"), "LoadTable", {table}))) {
                throw std::runtime_error("Original RoguelikeTopicDB load failed");
            }
            mode_table_loaded = true;
        }
        if (configuration.sandbox.enabled && configuration.sandbox.stage_type &&
            *configuration.sandbox.stage_type == 6 && !campaign_table_loaded) {
            auto* table = Instance("Torappu", "CampaignDB");
            if (!ReadBox<bool>(*runtime, Static(Type("Torappu.DB", "DBLoader"), "LoadTable", {table}))) {
                throw std::runtime_error("Original CampaignDB load failed");
            }
            campaign_table_loaded = true;
        }
        multi_scene_holder = nullptr;
        sub_scene_wait = nullptr;
        sub_scene_wrapped_routine = nullptr;
        sub_scene_running = false;
        additive_ui_operation = nullptr;
        if (IsAutoChessMode()) {
            EnsureAutoChessEnvironment();
        } else {
            engine::BattleHookBus::Instance().SetAutoChessOverride(false, "");
        }
        if (IsCooperateMode()) {
            EnsureCooperateEnvironment();
        } else {
            engine::BattleHookBus::Instance().SetCooperateOverride(false);
        }
        presentation_complete = false;
        failure_confirmation_ready = false;
        random_targets_confirmed = false;
        battle_input_ready = false;
        opening_confirmed = false;
        input_step = 0;
        session_started_ms = GetTickCount64();
        session_started_utc = UtcNow();
        ExecuteLua("__ark_player_battle_lifecycle.session = " + std::to_string(session_number) +
                   "; __ark_player_battle_lifecycle.complete = -1; __ark_player_battle_lifecycle.seed = " +
                   std::to_string(configuration.seed));
        state = BattleStartupState::PreparingInput;
        step = "prepare_new_battle_session";
    }

    void StartNextSession() {
        ++session_number;
        StartSession();
    }

    static std::string UtcNow() {
        SYSTEMTIME time{};
        GetSystemTime(&time);
        char text[32]{};
        const auto count = sprintf_s(text, "%04u-%02u-%02uT%02u:%02u:%02u.%03uZ",
            static_cast<unsigned>(time.wYear), static_cast<unsigned>(time.wMonth), static_cast<unsigned>(time.wDay),
            static_cast<unsigned>(time.wHour), static_cast<unsigned>(time.wMinute), static_cast<unsigned>(time.wSecond),
            static_cast<unsigned>(time.wMilliseconds));
        if (count <= 0) throw std::runtime_error("Cannot format session UTC time");
        return text;
    }

    void ArchiveSession(bool natural) {
        if (last_recorded_session == session_number) return;
        std::string_view outcome = "user_ended";
        if (natural) {
            const auto result = ReadBox<std::int32_t>(*runtime, Token(controller, native::MethodId::GetBattleResult));
            if (result == Enum("Torappu.Battle", "BattleController+GameResult", "WIN")) outcome = "win";
            else if (result == Enum("Torappu.Battle", "BattleController+GameResult", "LOSE")) outcome = "lose";
            else throw std::runtime_error("Finished battle has no original win/loss result to archive");
        }
        nlohmann::json rec_json{
            {"schema", "arkstudio-session-result-v1"},
            {"session", session_number},
            {"pid", GetCurrentProcessId()},
            {"started_utc", session_started_utc},
            {"ended_utc", UtcNow()},
            {"session_elapsed_ms", GetTickCount64() - session_started_ms},
            {"outcome", outcome},
            {"presentation_complete", presentation_complete},
            {"snapshot_sha256", configuration.snapshot_sha256},
            {"input", nlohmann::json::parse(configuration.source_json)},
        };
        const std::string record = rec_json.dump(1) + "\n";
        std::filesystem::create_directories(records_directory);
        const auto path = records_directory / ("player-" + record_identity + "-" + std::to_string(session_number) + ".json");
        auto recorded_path = Utf8(path);
        auto temporary = path;
        temporary += L".tmp";
        try {
            std::ofstream output(temporary, std::ios::binary | std::ios::trunc);
            if (!output || !output.write(record.data(), static_cast<std::streamsize>(record.size()))) {
                throw std::runtime_error("Cannot write battle session result");
            }
            output.close();
            if (!output) throw std::runtime_error("Cannot finish writing battle session result");
            if (std::filesystem::exists(path)) throw std::runtime_error("Battle session result already exists");
            std::filesystem::rename(temporary, path);
        } catch (...) {
            std::error_code ignored;
            std::filesystem::remove(temporary, ignored);
            throw;
        }
        last_record_path = std::move(recorded_path);
        last_recorded_outcome = outcome;
        last_recorded_session = session_number;
    }

    void PollPresentationComplete() {
        if (presentation_complete) return;
        if (IsCooperateMode() && engine::BattleHookBus::Instance().CooperateFinishBypassed()) {
            presentation_complete = true;
            step = "original_battle_presentation_complete";
            return;
        }
        il2cpp::RootScope scope(*runtime);
        auto* values = scope.Hold(Token(lua_environment, native::MethodId::ExecuteLuaString,
                                        {presentation_query, lua_chunk_name, nullptr}));
        if (values == nullptr) {
            throw std::runtime_error("Original Lua presentation query returned no result array");
        }
        auto* value = runtime->ArrayGetValue(values, 0);
        presentation_complete = ReadBox<bool>(*runtime, value);
        if (presentation_complete) step = "original_battle_presentation_complete";
    }

    struct FailurePanel {
        Object* panel = nullptr;
        native::MethodId click = native::MethodId::ConfirmBattleFailure;
    };

    FailurePanel ConfirmableFailurePanel() const {
        if (state != BattleStartupState::Finished || presentation_complete) return {};
        constexpr auto ui_namespace = "Torappu.Battle.UI";
        auto* ui = runtime->GetStaticField<Object*>(Type(ui_namespace, "UIController"), "s_instance");
        if (!IsAlive(ui)) return {};
        const auto failed = Enum(ui_namespace, "UIStateEnum", "BATTLE_FAILED");
        if (ReadBox<std::int32_t>(*runtime, Call(ui, "get_currentState")) != failed) return {};
        auto* machine = Call(ui, "get_stateMachine");
        auto* node = machine ? Call(machine, "get_currentState") : nullptr;
        if (!runtime->IsInstance(node, Type(ui_namespace, "UIBattleFailedState"))) return {};
        const auto active = [&](Object* panel) {
            return IsAlive(panel) && ReadBox<bool>(*runtime, Call(panel, "get_isActiveAndEnabled"));
        };
        const auto* plugin_type = FailurePluginTypeName(configuration.topic_id);
        auto* plugin = plugin_type ? Call(ui, "get_plugin") : nullptr;
        if (IsAlive(plugin) && runtime->IsInstance(plugin, Type(ui_namespace, plugin_type))) {
            auto* mask = runtime->GetField<Object*>(plugin, "m_failedPanel");
            if (active(mask)) {
                auto* canvas = runtime->GetField<Object*>(mask, "m_canvasGroup");
                if (IsAlive(canvas) && ReadBox<bool>(*runtime, Call(canvas, "get_blocksRaycasts")) &&
                        ReadBox<bool>(*runtime, Call(canvas, "get_interactable"))) {
                    return {mask, native::MethodId::ConfirmRoguelikeFailure};  // UIRoguelikeBattleFailedMask.OnPanelClick
                }
                return {};
            }
        }
        auto* panel = runtime->GetField<Object*>(node, "_failedPanel");
        if (!active(panel) || !IsAlive(runtime->GetField<Object*>(panel, "_raycastBtn"))) return {};
        // 原版使用同一个按钮可交互状态决定是否接收点击，包括多页切换期间。
        if (ReadBox<bool>(*runtime, Call(panel, "get_isRaycastBlock"))) return {};
        return {panel, native::MethodId::ConfirmBattleFailure};  // UIBattleFailedPanel.OnPanelClicked
    }

    bool RequestCleanup(bool restart, bool fast_cleanup = false) {
        if (!environment_ready || controller == nullptr) return false;
        if (state == BattleStartupState::Finished) {
            if (!presentation_complete) return false;
        } else if (restart || (state != BattleStartupState::Ready &&
                               state != BattleStartupState::Running)) {
            return false;
        }
        ArchiveSession(state == BattleStartupState::Finished);
        restart_after_cleanup = restart;
        fast_cleanup_requested = !restart && fast_cleanup;
        const std::string cur_scene_key = CurrentSceneKey();
        const bool scene_unchanged =
            gc_baseline_scene_key.empty() || gc_baseline_scene_key == cur_scene_key;
        active_cleanup_is_fast =
            fast_cleanup_requested &&
            scene_unchanged &&
            (fast_cleanup_streak + 1u < kFastCleanupFullGcInterval);
        cleanup_requested_at = update_number;
        cleanup_started_ms = GetTickCount64();
        cleanup_step = 0;
        state = BattleStartupState::Cleaning;
        step = "battle_cleanup_requested";
        return true;
    }

    bool CleanupCoroutineFinished() {
        if (ReadBox<bool>(*runtime, Call(cleanup_wait, "get_keepWaiting"))) return false;
        cleanup_running = false;
        cleanup_wait = nullptr;
        cleanup_wrapped_routine = nullptr;
        return true;
    }

    void BeginEmptySceneCleanup() {
        step = "detach_original_battle_pool_preload";
        if (IsAlive(pool_root)) {
            auto* pool = Component(pool_root, "Torappu.ObjectPool.PoolManager, Assembly-CSharp");
            auto* flow_type = Type("Torappu", "GameFlowController");
            const auto* remove = runtime->FindMethod(flow_type, "remove_onSceneLoaded", 1, true);
            auto* delegate_type = Keep(runtime->ParameterType(remove, 0));
            auto* callback = Keep(Token(nullptr, native::MethodId::CreateDelegate, {delegate_type, pool, String("_OnSceneLoaded")}));
            if (callback == nullptr) {
                throw std::runtime_error("Original battle pool preload callback could not be bound");
            }
            // 空场景没有 BattleController。保留原版卸载回调，只移除本场对象池的预建回调。
            std::array<void*, 1> arguments{callback};
            runtime->Call(nullptr, remove, arguments);
        }
        step = "unload_original_battle_scene";
        if (active_cleanup_is_fast) {
            // Official GameFlowController._LoadEmptySceneToClear State 0 is SceneManager.LoadSceneAsync("empty_scene"),
            // followed in State 1 by _DoCommonClearLogic (UnloadUnusedAssets + FullGC + GC.Collect).
            // During opt-in fast_cleanup streaks (<8 same-scene switches), load empty_scene directly
            // to tear down the battle scene without paying 2x GC/UnloadUnusedAssets sweeps.
            auto mode = Enum("UnityEngine.SceneManagement", "LoadSceneMode", "Single", "UnityEngine.CoreModule");
            cleanup_operation = Keep(Token(nullptr, native::MethodId::LoadSceneAsync,
                                           {String("empty_scene"), &mode}));
            if (cleanup_operation == nullptr) {
                throw std::runtime_error("Direct empty_scene LoadSceneAsync returned null");
            }
            cleanup_running = false;
            cleanup_step = 2;
            return;
        }
        auto* options_type = Type("Torappu", "GameFlowController+Options");
        const auto size = runtime->ValueSize(options_type);
        std::vector<std::byte> options(size);
        runtime->GetStaticField(options_type, "DEFAULT", options.data(), options.size());
        auto* routine = Keep(Token(game_flow, native::MethodId::LoadEmptyScene, {options.data()}));
        if (routine == nullptr) {
            throw std::runtime_error("Original empty-scene cleanup returned no coroutine");
        }
        BeginCoroutineWait(routine, cleanup_wait, cleanup_wrapped_routine);
        cleanup_running = true;
        cleanup_step = 2;
    }

    void TickCleaning() {
        if (update_number <= cleanup_requested_at) return;
        if (GetTickCount64() - cleanup_started_ms >= kResourceGatherTimeoutMs) {
            throw std::runtime_error("Original battle cleanup did not complete within 120 seconds");
        }
        switch (cleanup_step) {
        case 0: {
            step = "reset_original_battle_runtime";
            // 原转场外层先恢复 Unity 时钟；此处直接调用其空场景清理内层。
            float scale = 1.0f;
            Static(Type("UnityEngine", "Time", "UnityEngine.CoreModule"), "set_timeScale", {&scale});
            bool paused = true;
            auto pause_key = Enum("Torappu.Battle", "Consts+BattlePauseKey", "UI_CONTROLLER");
            Call(controller, "SetPaused", {&paused, &pause_key});
            Call(controller, "ClearRunTimeData");
            // 保留模式到原场景 OnDestroy；仍存活的决斗卡牌会读取它。
            if (ReadBox<bool>(*runtime, Static(Type("Torappu", "GameFlowController"),
                                              "get_hasAdditiveScene"))) {
                bool by_scene_transition = true;
                auto* routine = Keep(Token(game_flow, native::MethodId::RemoveAdditiveScene, {&by_scene_transition}));
                if (routine == nullptr) {
                    throw std::runtime_error("Original additive cleanup returned no coroutine");
                }
                BeginCoroutineWait(routine, cleanup_wait, cleanup_wrapped_routine);
                cleanup_running = true;
                cleanup_step = 1;
            } else {
                BeginEmptySceneCleanup();
            }
            break;
        }
        case 1:
            if (CleanupCoroutineFinished()) BeginEmptySceneCleanup();
            break;
        case 2: {
            if (active_cleanup_is_fast) {
                if (!ReadBox<bool>(*runtime, Call(cleanup_operation, "get_isDone"))) break;
                cleanup_operation = nullptr;
            } else {
                if (!CleanupCoroutineFinished()) break;
            }
            auto* scene = Keep(Static(Type("UnityEngine.SceneManagement", "SceneManager",
                                          "UnityEngine.CoreModule"), "GetActiveScene"));
            auto* scene_name = Keep(Call(scene, "get_name"));
            if (scene_name == nullptr || runtime->ReadString(scene_name) != "empty_scene") {
                throw std::runtime_error("Original scene cleanup did not enter empty_scene");
            }
            if (IsAlive(controller) || IsAlive(runtime->GetStaticField<Object*>(
                    Type("Torappu.Battle.UI", "UIController"), "s_instance"))) {
                throw std::runtime_error("Original battle objects survived empty-scene cleanup");
            }
            Token(collector, native::MethodId::ResetResourceCollector);
            // 原 Pool 可能只保留了这一次；结束该活根，下一场从原配置模板重建。
            if (IsAlive(pool_root)) {
                Static(Type("UnityEngine", "Object", "UnityEngine.CoreModule"),
                       "Destroy", {pool_root});
            }
            step = "wait_original_battle_services_destroyed";
            cleanup_step = 3;
            break;
        }
        case 3: {
            if (IsAlive(pool_root)) break;
            StopAutoChessServiceIfActive();
            StopCooperateServiceIfActive();
            engine::BattleHookBus::Instance().ResetAllListeners(runtime);
            auto* in_out = Instance("Torappu.Battle", "BattleInOut");
            Token(in_out, native::MethodId::ClearBattleInOut);
            SetReference(collector, "_audioLoader", nullptr);
            controller = nullptr;
            prepared_input = nullptr;
            pool_root = nullptr;
            pool_asset_loader = nullptr;
            gather_wait = nullptr;
            gather_wrapped_routine = nullptr;
            sub_scene_wait = nullptr;
            sub_scene_wrapped_routine = nullptr;
            multi_scene_holder = nullptr;
            additive_ui_operation = nullptr;
            scene_operation = nullptr;
            sub_scene_running = false;
            bootstrap_empty_scene_pending = false;
            ReleaseRoots(session_roots);
            ReleaseRoots(cleanup_roots);
            UnloadExternalBundles();

            const std::string cur_scene_key = CurrentSceneKey();
            custom_map_use_native_scene = false;
            const bool skip_heavy_gc = active_cleanup_is_fast;
            fast_cleanup_requested = false;
            active_cleanup_is_fast = false;
            if (skip_heavy_gc) {
                if (gc_baseline_scene_key.empty()) {
                    gc_baseline_scene_key = cur_scene_key;
                }
                ++fast_cleanup_streak;
                cleanup_operation = nullptr;
                root_lifetime = RootLifetime::Session;
                state = BattleStartupState::EnvironmentReady;
                step = "environment_ready_without_battle";
                PlayerLog(log, "fast_cleanup_completed streak=" + std::to_string(fast_cleanup_streak) +
                    " elapsed_ms=" + std::to_string(GetTickCount64() - cleanup_started_ms));
                break;
            }
            fast_cleanup_streak = 0;
            gc_baseline_scene_key = cur_scene_key;
            // 活根的 OnDestroy 及宿主根释放后，再等待实际未使用资源回收。
            cleanup_operation = Keep(Static(Type("Torappu.Resource", "ResourceManager",
                "Torappu.Common"), "UnloadUnusedAssets"));
            if (cleanup_operation == nullptr) {
                throw std::runtime_error("Original resource cleanup returned no async operation");
            }
            step = "wait_unused_battle_resources";
            cleanup_step = 4;
            break;
        }
        case 4:
            if (!ReadBox<bool>(*runtime, Call(cleanup_operation, "get_isDone"))) break;
            Static(Type("Torappu.Lua", "LuaManager"), "FullGC");
            Static(Type("System", "GC", "mscorlib"), "Collect");
            cleanup_operation = nullptr;
            ReleaseRoots(cleanup_roots);
            root_lifetime = RootLifetime::Session;
            if (restart_after_cleanup) {
                StartNextSession();
            } else {
                SetIdleFrameRate(true);
                state = BattleStartupState::EnvironmentReady;
                step = "environment_ready_without_battle";
            }
            break;
        default:
            throw std::runtime_error("Invalid battle cleanup phase");
        }
    }

    void TickInput() {
        if (IsCooperateMode()) {
            switch (input_step) {
            case 0:
                StartCooperateServiceAndUi();
                ++input_step;
                break;
            case 1:
                step = "wait_cooperate_service_and_ui";
                if (CooperateServiceAndUiReady()) {
                    ++input_step;
                }
                break;
            case 2:
                step = "construct_configured_original_battle_input";
                BuildInput();
                ++input_step;
                break;
            case 3:
                PrepareBattleServices();
                ++input_step;
                break;
            case 4:
                BeginResourceGather();
                ++input_step;
                break;
            case 5:
                if (!gather_running || ResourceGatherFinished()) {
                    PreloadResourcesAndLoadMap();
                    ++input_step;
                }
                break;
            default:
                throw std::runtime_error("Invalid Cooperate battle input preparation phase");
            }
            return;
        }
        if (IsAutoChessMode()) {
            switch (input_step) {
            case 0:
                StartAutoChessServiceAndUi();
                ++input_step;
                break;
            case 1:
                step = "wait_autochess_service_and_ui";
                if (AutoChessServiceAndUiReady()) {
                    ++input_step;
                }
                break;
            case 2:
                step = "construct_configured_original_battle_input";
                BuildInput();
                ++input_step;
                break;
            case 3:
                PrepareBattleServices();
                ++input_step;
                break;
            case 4:
                BeginResourceGather();
                ++input_step;
                break;
            case 5:
                if (!gather_running || ResourceGatherFinished()) {
                    BeginAutoChessSubSceneLoad();
                    ++input_step;
                }
                break;
            case 6:
                if (!sub_scene_running || SubSceneLoadFinished()) {
                    PreloadResourcesAndLoadMap();
                    ++input_step;
                }
                break;
            default:
                throw std::runtime_error("Invalid AutoChess battle input preparation phase");
            }
            return;
        }
        switch (input_step) {
        case 0:
            step = "construct_configured_original_battle_input";
            BuildInput();
            ++input_step;
            break;
        case 1:
            PrepareBattleServices();
            ++input_step;
            break;
        case 2:
            BeginResourceGather();
            ++input_step;
            break;
        case 3:
            if (!gather_running || ResourceGatherFinished()) {
                PreloadResourcesAndLoadMap();
                ++input_step;
            }
            break;
        default:
            throw std::runtime_error("Invalid battle input preparation phase");
        }
    }

    void TickServices() {
        switch (service_step) {
        case 0:
            step = "initialize_resource_paths_and_original_index";
            InitializeResourcePaths();
            ++service_step;
            break;
        case 1:
            step = "initialize_global_interfaces";
            InitializeGlobalInterfaces();
            ++service_step;
            break;
        case 2:
            LoadServiceTables();
            ++service_step;
            break;
        case 3:
            InitializeVideo();
            step = "initialize_text_input_and_lua";
            InitializePresentationAndLua();
            InitializeAudio();
            EnsurePersistentPresentationServices();
            if (prepared_resources.scene_pairs_output) {
                ExportScenePairs(*prepared_resources.scene_pairs_output);
            }
            environment_ready = true;
            root_lifetime = RootLifetime::Session;
            if (session_number != 0) {
                StartSession();
            } else {
                SetIdleFrameRate(true);
                state = BattleStartupState::EnvironmentReady;
                step = "public_environment_ready";
            }
            break;
        default:
            throw std::runtime_error("Invalid battle preparation phase");
        }
    }

    void PollBattle() {
        if (scene_operation) {
            if (!ReadBox<bool>(*runtime, Call(scene_operation, "get_isDone"))) return;
            auto* completed_op = scene_operation;
            scene_operation = nullptr;
            if (multi_scene_holder != nullptr) {
                step = "autochess_on_main_scene_loaded";
                Token(multi_scene_holder, native::MethodId::AutoChessMultiSceneHolderOnMainSceneLoaded,
                      {completed_op});
            }
            if (bootstrap_empty_scene_pending) {
                bootstrap_empty_scene_pending = false;
                step = "bootstrap_empty_battle_scene";
                engine::custom_map::BootstrapEmptyBattleScene(*runtime);
            }
        }
        auto* type = Type("Torappu.Battle", "BattleController");
        auto* current = runtime->GetStaticField<Object*>(type, "s_instance");
        if (current == nullptr) {
            return;
        }
        if (current != controller) {
            controller = Keep(current);
            state = BattleStartupState::CreatingBattle;
            step = "original_battle_initializing";
        }
        const auto battle_state = runtime->GetField<std::int32_t>(controller, "m_state");
        if (!battle_input_ready && (battle_state == 1 || battle_state == 2)) {
            auto* ui = runtime->GetStaticField<Object*>(Type("Torappu.Battle.UI", "UIController"), "s_instance");
            if (ui != nullptr) {
                auto* topbar = Call(ui, "get_topbar");
                auto* pause_mask = IsAlive(topbar) ? Call(topbar, "get_pauseMask") : nullptr;
                if (IsAlive(pause_mask)) {
                    // 保留遮罩显示，让原版卡片拖动状态处理暂停中的部署。
                    bool receives_pointer = false;
                    Call(pause_mask, "set_raycastTarget", {&receives_pointer});
                }
                battle_input_ready = true;
            }
        }
        if (battle_state == 1) {
            auto* ui = runtime->GetStaticField<Object*>(
                Type("Torappu.Battle.UI", "UIController"), "s_instance");
            if (ui != nullptr) {
                ConfirmRandomTargets();
                ConfirmOpening();
                // Opt-in fast_opening: complete official UIBattleStartPanel._OnComplete -> StartGame().
                // Default false preserves full 2.34s opening curtain animation unchanged.
                TrySkipOpeningPanel(ui);
                const auto updated_state = runtime->GetField<std::int32_t>(controller, "m_state");
                if (updated_state == 2) {
                    state = BattleStartupState::Running;
                    step = "original_battle_playing";
                } else {
                    state = BattleStartupState::Ready;
                    step = "original_battle_ready";
                }
            }
        } else if (battle_state == 2) {  // 本版本 State.PLAYING。
            ConfirmRandomTargets();
            ConfirmOpening();
            if (fast_opening_fx_pending) {
                FastForwardOpeningTileEffects();
                fast_opening_fx_pending = false;
            }
            state = BattleStartupState::Running;
            step = "original_battle_playing";
        } else if (battle_state == 3) {  // 本版本 State.FINISHED。
            state = BattleStartupState::Finished;
            step = presentation_complete ? "original_battle_presentation_complete"
                                         : "original_battle_finished_local";
            PollPresentationComplete();
            failure_confirmation_ready = ConfirmableFailurePanel().panel != nullptr;
            if (failure_confirmation_ready) step = "await_failure_confirmation";
        }
    }
};

BattleStartup::BattleStartup(void* log) : impl_(std::make_unique<Impl>()) { impl_->log = log; }

// Shutdown 在 domain 关闭前配对释放根；析构不触碰可能已经关闭的 IL2CPP。
BattleStartup::~BattleStartup() = default;

void BattleStartup::Begin(il2cpp::Runtime& runtime, std::string_view data_directory,
                          const std::filesystem::path& configuration_path,
                          const std::filesystem::path& records_directory) {
    if (impl_->state != BattleStartupState::Idle) {
        throw std::runtime_error("BattleStartup.Begin is only valid in Idle state");
    }
    impl_->runtime = &runtime;
    impl_->session_number = configuration_path.empty() ? 0 : 1;
    impl_->step = "begin_on_unity_thread";
    try {
        runtime.AttachCurrentUnityThread();
        if (!configuration_path.empty()) impl_->configuration = ReadBattleConfiguration(configuration_path);
        impl_->data_directory = std::filesystem::absolute(PathFromUtf8(data_directory));
        impl_->records_directory = std::filesystem::absolute(records_directory);
        impl_->record_identity = std::to_string(GetCurrentProcessId()) + "-" + std::to_string(GetTickCount64());
        if (!std::filesystem::is_directory(impl_->data_directory)) {
            throw std::runtime_error("Prepared ArkStudioPlayer_Data directory does not exist");
        }
        impl_->prepared_resources = ReadPreparedResources(
            impl_->data_directory.parent_path() / L"prepared-resources.json", impl_->data_directory, impl_->log);
        if (!configuration_path.empty() && !impl_->configuration.sandbox.enabled &&
            (impl_->configuration.material_version != impl_->prepared_resources.material_version ||
            impl_->configuration.source_manifest_sha256 != impl_->prepared_resources.source_manifest_sha256 ||
            impl_->configuration.catalog_sha256 != impl_->prepared_resources.catalog_sha256 ||
            !impl_->prepared_resources.initial_snapshots.contains(impl_->configuration.snapshot_sha256))) {
            throw std::runtime_error("Initial snapshot does not match the prepared Player resource inventory");
        }
        if (!configuration_path.empty() && impl_->configuration.sandbox.enabled &&
            !impl_->configuration.material_version.empty() &&
            impl_->configuration.material_version != impl_->prepared_resources.material_version) {
            throw std::runtime_error("Sandbox battle material_version differs from prepared Player inventory");
        }
        impl_->state = BattleStartupState::PreparingServices;
    } catch (const std::exception& exception) {
        impl_->error = exception.what();
        impl_->state = BattleStartupState::Failed;
    }
}

bool BattleStartup::PopulateOpeningWind(il2cpp::Object* system) {
    try {
        if (!impl_->runtime || !impl_->environment_ready || impl_->session_number == 0) return false;
        return impl_->PopulateOpeningWind(system);
    } catch (const std::exception& exception) {
        impl_->error = "prepare_original_storm: " + std::string(exception.what());
        impl_->state = BattleStartupState::Failed;
        return false;
    }
}

Object* BattleStartup::ObservedController() const noexcept {
    if (impl_->state == BattleStartupState::Ready || impl_->state == BattleStartupState::Running ||
            impl_->state == BattleStartupState::Finished) return impl_->controller;
    return nullptr;
}

void BattleStartup::Tick() {
    ++impl_->update_number;
    try {
        switch (impl_->state) {
        case BattleStartupState::PreparingServices:
            impl_->TickServices();
            break;
        case BattleStartupState::PreparingInput:
            impl_->TickInput();
            break;
        case BattleStartupState::LoadingBattleScene:
        case BattleStartupState::CreatingBattle:
        case BattleStartupState::Ready:
        case BattleStartupState::Running:
        case BattleStartupState::Finished:
            impl_->PollBattle();
            break;
        case BattleStartupState::Cleaning:
            impl_->root_lifetime = Impl::RootLifetime::Cleanup;
            impl_->TickCleaning();
            impl_->root_lifetime = Impl::RootLifetime::Session;
            break;
        default:
            break;
        }
    } catch (const std::exception& exception) {
        impl_->error = exception.what();
        impl_->state = BattleStartupState::Failed;
    }
}

bool BattleStartup::Restart() {
    return impl_->RequestCleanup(true);
}

bool BattleStartup::Start(const std::filesystem::path& prepared_battle, bool fast_opening) {
    if (impl_->state != BattleStartupState::EnvironmentReady) return false;
    impl_->request_error.clear();
    if (prepared_battle.empty() && impl_->session_number == 0) {
        impl_->request_error = "First battle requires a prepared configuration";
        return false;
    }
    auto previous_configuration = impl_->configuration;
    const auto previous_fast_opening = impl_->fast_opening_requested;
    try {
        if (!prepared_battle.empty()) {
            auto next = ReadPreparedBattle(prepared_battle, impl_->prepared_resources);
            impl_->configuration = std::move(next);
        }
    } catch (const std::exception& exception) {
        impl_->configuration = std::move(previous_configuration);
        impl_->fast_opening_requested = previous_fast_opening;
        impl_->ReleaseRoots(impl_->session_roots);
        impl_->request_error = exception.what();
        return false;
    }
    try {
        impl_->fast_opening_requested = fast_opening;
        impl_->root_lifetime = Impl::RootLifetime::Session;
        impl_->StartNextSession();
        return true;
    } catch (const std::exception& exception) {
        impl_->error = exception.what();
        impl_->state = BattleStartupState::Failed;
        return false;
    }
}

bool BattleStartup::End(bool fast_cleanup) {
    return impl_->RequestCleanup(false, fast_cleanup);
}

bool BattleStartup::ConfirmFailure() {
    const auto [panel, click] = impl_->ConfirmableFailurePanel();
    impl_->failure_confirmation_ready = false;
    if (!panel) return false;
    impl_->step = "original_battle_finished_local";
    impl_->Token(panel, click);
    return true;
}

bool BattleStartup::ExtendResources(const std::filesystem::path& record) {
    if (impl_->state != BattleStartupState::EnvironmentReady) return false;
    impl_->request_error.clear();
    try {
        const auto resources_started = GetTickCount64();
        auto next = ExtendPreparedResources(record, impl_->data_directory, impl_->prepared_resources);
        const auto inventory_started = GetTickCount64();
        impl_->root_lifetime = Impl::RootLifetime::Cleanup;
        auto* manager = impl_->Instance("Torappu.Resource.AB", "ABResourceManager");
        auto* router = impl_->Call(manager, "get_router");
        auto* lookup = impl_->NewField(router, "m_persistRefInfo");
        auto* info = impl_->BuildPersistentInventory(next, lookup);
        impl_->runtime->SetStaticField(impl_->Type("Torappu.Resource", "PersistentResInfoEntry"),
                                      "s_info", info);
        impl_->SetReference(router, "m_persistRefInfo", lookup);
        impl_->prepared_resources = std::move(next);
        const auto topic_started = GetTickCount64();
        impl_->PreloadRoguelikeTopicTableIfAvailable(lookup);
        StartupTiming(impl_->log, "extend_resources_done", resources_started,
            " verification_ms=" + std::to_string(inventory_started - resources_started) +
            " inventory_ms=" + std::to_string(topic_started - inventory_started) +
            " topic_ms=" + std::to_string(GetTickCount64() - topic_started));
        impl_->ReleaseRoots(impl_->cleanup_roots);
        impl_->root_lifetime = Impl::RootLifetime::Session;
        return true;
    } catch (const std::exception& exception) {
        impl_->ReleaseRoots(impl_->cleanup_roots);
        impl_->root_lifetime = Impl::RootLifetime::Session;
        impl_->request_error = exception.what();
        return false;
    }
}

std::uint64_t BattleStartup::SessionNumber() const noexcept {
    return impl_->session_number;
}

il2cpp::Object* BattleStartup::LuaEnvironment() const noexcept {
    return impl_->lua_environment;
}

il2cpp::Object* BattleStartup::ExecuteLua(std::string_view source, std::string_view chunk_name) {
    if (impl_->runtime == nullptr || impl_->lua_environment == nullptr) {
        throw std::runtime_error("Lua environment is not initialized");
    }
    return impl_->ExecuteLua(source, chunk_name);
}

bool BattleStartup::PresentationComplete() const noexcept {
    return impl_->presentation_complete;
}

bool BattleStartup::FailureConfirmationReady() const noexcept {
    return impl_->failure_confirmation_ready;
}

bool BattleStartup::EnvironmentReady() const noexcept {
    return impl_->environment_ready;
}

const BattleConfiguration& BattleStartup::Configuration() const noexcept { return impl_->configuration; }
std::string_view BattleStartup::LastRequestError() const noexcept { return impl_->request_error; }
std::string_view BattleStartup::LastRecordPath() const noexcept { return impl_->last_record_path; }
std::uint64_t BattleStartup::LastRecordedSession() const noexcept { return impl_->last_recorded_session; }
std::string_view BattleStartup::LastRecordedOutcome() const noexcept { return impl_->last_recorded_outcome; }

void BattleStartup::Shutdown() {
    if (impl_->runtime == nullptr) {
        return;
    }
    impl_->StopCooperateServiceIfActive();
    engine::BattleHookBus::Instance().ShutdownAllListeners(impl_->runtime);
    ShutdownFrameCapture(impl_->runtime);
    impl_->UnloadExternalBundles();
    if (impl_->gather_running && impl_->gather_wrapped_routine != nullptr) {
        impl_->Token(impl_->global_initializer, native::MethodId::StopCoroutine, {impl_->gather_wrapped_routine});
        impl_->gather_running = false;
    }
    if (impl_->cleanup_running && impl_->cleanup_wrapped_routine != nullptr) {
        impl_->Token(impl_->global_initializer, native::MethodId::StopCoroutine, {impl_->cleanup_wrapped_routine});
        impl_->cleanup_running = false;
    }
    if (impl_->random_target_hook_installed) {
        impl_->ExecuteLua("xlua.hotfix(CS.Torappu.Battle.Roguelike.RoguelikeBattleManager, 'Init', nil)");
        impl_->random_target_hook_installed = false;
    }
    if (impl_->seed_hook_installed) {
        impl_->ExecuteLua(R"lua(
xlua.hotfix(CS.Torappu.Battle.BattleUtil, 'GenRandomSeed', nil)
)lua");
        impl_->seed_hook_installed = false;
    }
    if (impl_->finish_hook_installed) {
        impl_->ExecuteLua(R"lua(
xlua.hotfix(CS.Torappu.Battle.UI.UIController.Plugin,
  'HookOnBattleFinishServiceStateEnter', nil)
xlua.hotfix(CS.Torappu.Battle.UI.UIBattleFinishServiceState, 'OnEnter', nil)
)lua");
        impl_->finish_hook_installed = false;
    }
    if (impl_->lua_environment != nullptr) {
        impl_->ExecuteLua("__ark_player_battle_lifecycle = nil");
    }
    impl_->ReleaseRoots(impl_->session_roots);
    impl_->ReleaseRoots(impl_->cleanup_roots);
    impl_->ReleaseRoots(impl_->environment_roots);
    impl_ = std::make_unique<Impl>();
}

BattleStartupState BattleStartup::State() const noexcept {
    return impl_->state;
}

std::string_view BattleStartup::LastStep() const noexcept {
    return impl_->step;
}

std::string_view BattleStartup::LastError() const noexcept {
    return impl_->error;
}

}  // namespace ark
