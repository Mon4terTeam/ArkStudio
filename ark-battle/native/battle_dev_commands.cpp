#include "battle_dev_channel_internal.h"

#include "battle_tracer.h"
#include "configuration.h"
#include "custom_map/custom_map_system.h"
#include "custom_runtime.h"
#include "frame_capture.h"
#include "il2cpp_helpers.h"
#include "native_bindings.h"
#include "native_util.h"
#include "protocol.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <limits>
#include <optional>
#include <stdexcept>
#include <string>
#include <string_view>

namespace ark {
namespace {

using Json = nlohmann::json;
using namespace dev_detail;

float FixedAsFloat(il2cpp::Runtime& runtime, il2cpp::Object* boxed_fp) {
    if (boxed_fp == nullptr) return 0.0f;
    return engine::Unbox<float>(runtime, runtime.Call(boxed_fp, "AsFloat"));
}

std::string_view DirectionName(std::int32_t value) noexcept {
    switch (value) {
    case 0: return "up";
    case 1: return "right";
    case 2: return "down";
    case 3: return "left";
    default: return "invalid";
    }
}

std::optional<std::int32_t> ParseDirection(il2cpp::Runtime& runtime, std::string_view text) {
    const char* field = nullptr;
    if (text == "up" || text == "UP") field = "UP";
    else if (text == "right" || text == "RIGHT") field = "RIGHT";
    else if (text == "down" || text == "DOWN") field = "DOWN";
    else if (text == "left" || text == "LEFT") field = "LEFT";
    else return std::nullopt;
    auto* dir_type = runtime.FindClass("Torappu", "SharedConsts+Direction", "Torappu.Common");
    return runtime.GetStaticField<std::int32_t>(dir_type, field);
}

std::string_view SpeedLevelName(std::int32_t value) noexcept {
    switch (value) {
    case 0: return "slow_motion";
    case 1: return "standard";
    case 2: return "fast";
    case 3: return "super_fast";
    default: return "unknown";
    }
}

std::string_view CardStateName(std::int32_t value) noexcept {
    switch (value) {
    case 0: return "NONE";
    case 1: return "READY";
    case 2: return "USING";
    case 3: return "RESPAWNING";
    case 4: return "QUEUING";
    default: return "UNKNOWN";
    }
}

std::string_view BuildableTypeName(std::int32_t value) noexcept {
    switch (value) {
    case 0: return "NONE";
    case 1: return "MELEE";
    case 2: return "RANGED";
    case 3: return "ALL";
    default: return "UNKNOWN";
    }
}

std::string_view PassableMaskName(std::int32_t value) noexcept {
    switch (value) {
    case 0: return "NONE";
    case 1: return "WALK_ONLY";
    case 2: return "FLY_ONLY";
    case 3: return "ALL";
    default: return "UNKNOWN";
    }
}

class RequestJson final {
public:
    explicit RequestJson(std::string_view text) {
        try {
            root_ = Json::parse(text);
        } catch (const std::exception& err) {
            throw std::runtime_error(std::string("Invalid JSON request: ") + err.what());
        }
        if (!root_.is_object()) {
            throw std::runtime_error("Request must be a JSON object");
        }
    }

    const Json& Root() const noexcept { return root_; }

    std::optional<std::string> OptionalString(std::string_view name) const {
        const auto* token = FindField(name);
        if (token == nullptr || token->is_null()) return std::nullopt;
        if (!token->is_string()) {
            throw std::runtime_error("Expected string for field: " + std::string(name));
        }
        return token->get<std::string>();
    }

    std::string RequiredString(std::string_view name) const {
        auto value = OptionalString(name);
        if (!value || value->empty()) {
            throw std::runtime_error("Missing required string field: " + std::string(name));
        }
        return *value;
    }

    std::optional<std::int64_t> OptionalInt64(std::string_view name) const {
        const auto* token = FindField(name);
        if (token == nullptr || token->is_null()) return std::nullopt;
        if (token->is_boolean() || !token->is_number_integer()) {
            throw std::runtime_error("Expected integer for field: " + std::string(name));
        }
        if (token->is_number_unsigned()) {
            const auto u = token->get<std::uint64_t>();
            if (u > static_cast<std::uint64_t>((std::numeric_limits<std::int64_t>::max)())) {
                throw std::runtime_error("Invalid integer for field: " + std::string(name));
            }
            return static_cast<std::int64_t>(u);
        }
        return token->get<std::int64_t>();
    }

    std::optional<std::uint64_t> OptionalUInt64(std::string_view name) const {
        const auto* token = FindField(name);
        if (token == nullptr || token->is_null()) return std::nullopt;
        if (token->is_boolean() || !token->is_number_integer()) {
            throw std::runtime_error("Expected unsigned integer for field: " + std::string(name));
        }
        if (token->is_number_unsigned()) {
            return token->get<std::uint64_t>();
        }
        const auto s = token->get<std::int64_t>();
        if (s < 0) {
            throw std::runtime_error("Invalid unsigned integer for field: " + std::string(name));
        }
        return static_cast<std::uint64_t>(s);
    }

    std::optional<double> OptionalDouble(std::string_view name) const {
        const auto* token = FindField(name);
        if (token == nullptr || token->is_null()) return std::nullopt;
        if (token->is_boolean() || !token->is_number()) {
            throw std::runtime_error("Expected number for field: " + std::string(name));
        }
        const double value = token->get<double>();
        if (!std::isfinite(value)) {
            throw std::runtime_error("Non-finite number for field: " + std::string(name));
        }
        return value;
    }

    std::optional<bool> OptionalBool(std::string_view name) const {
        const auto* token = FindField(name);
        if (token == nullptr || token->is_null()) return std::nullopt;
        if (!token->is_boolean()) {
            throw std::runtime_error("Expected boolean for field: " + std::string(name));
        }
        return token->get<bool>();
    }

private:
    const Json* FindField(std::string_view name) const {
        const auto it = root_.find(name);
        return it == root_.end() ? nullptr : &(*it);
    }

    Json root_;
};

struct CommandFailure : std::runtime_error {
    std::string code;
    CommandFailure(std::string code_value, std::string message)
        : std::runtime_error(std::move(message)), code(std::move(code_value)) {}
};

Json BuildDiagnosticsSummaryJson(const BattleDiagnostics::SummaryData& summary) {
    return Json{
        {"current_bgm", summary.current_bgm},
        {"bgm_switch_count", summary.bgm_switch_count},
        {"log_error_count", summary.log_error_count},
        {"log_exception_count", summary.log_exception_count},
        {"resource_failure_count", summary.resource_failure_count},
        {"dropped_count", summary.dropped_count},
        {"latest_sequence", summary.latest_sequence},
    };
}

}  // namespace

il2cpp::Object* BattleDevChannel::Impl::RequirePlayingController(BattleStartup& battle,
                                                                 il2cpp::Runtime& runtime) const {
    auto* controller = battle.ObservedController();
    if (battle.State() != BattleStartupState::Running || !ControllerPlaying(runtime, controller)) {
        throw CommandFailure("battle_not_playing", "Battle is not in Running/PLAYING state");
    }
    return controller;
}

il2cpp::Object* BattleDevChannel::Impl::FindDeckCard(il2cpp::Runtime& runtime,
                                                     il2cpp::Object* controller,
                                                     std::optional<std::uint32_t> card_uid,
                                                     const std::optional<std::string>& char_id) const {
    auto side = PlayerSideForController(runtime, controller);
    std::array<void*, 1> side_args{&side};
    auto* deck = runtime.Call(controller, runtime.FindBoundMethod(native::MethodId::GetSideDeck),
                              side_args);
    if (deck == nullptr) throw CommandFailure("deck_unavailable", "Battle deck is unavailable");

    if (card_uid) {
        std::uint32_t uid = *card_uid;
        std::array<void*, 1> args{&uid};
        auto* card = runtime.Call(deck, "FindCard", args);
        if (card == nullptr) {
            throw CommandFailure("card_not_found",
                                 "No card with unique_id=" + std::to_string(uid));
        }
        return card;
    }
    if (!char_id || char_id->empty()) {
        throw CommandFailure("invalid_request", "deploy requires card_uid or char_id");
    }
    auto* cards = runtime.Call(deck, "get_cards");
    const auto len = runtime.ArrayLength(cards);
    il2cpp::Object* matched = nullptr;
    std::size_t match_count = 0;
    for (std::size_t i = 0; i < len; ++i) {
        auto* card = runtime.ArrayGetValue(cards, i);
        if (card == nullptr) continue;
        if (engine::ReadStrOr(runtime, runtime.Call(card, "get_key")) == *char_id) {
            matched = card;
            ++match_count;
        }
    }
    if (match_count == 0) {
        throw CommandFailure("card_not_found", "No card with char_id=" + *char_id);
    }
    if (match_count > 1) {
        throw CommandFailure("ambiguous_card",
                             "Multiple cards share char_id=" + *char_id + "; specify card_uid");
    }
    return matched;
}

il2cpp::Object* BattleDevChannel::Impl::FindAliveCharacter(il2cpp::Runtime& runtime,
                                                           il2cpp::Object* controller,
                                                           std::optional<std::uint32_t> unit_uid,
                                                           const std::optional<std::string>& char_id) const {
    auto* manager = runtime.Call(controller, "get_unitManager");
    auto* collection = manager ? runtime.Call(manager, "get_characters") : nullptr;
    if (collection == nullptr) {
        throw CommandFailure("unit_not_found", "Character collection is unavailable");
    }
    auto* char_class = runtime.FindClass("Torappu.Battle", "Character");
    const auto count = engine::Unbox<std::int32_t>(runtime, runtime.Call(collection, "get_count"));

    if (unit_uid) {
        for (std::int32_t i = 0; i < count; ++i) {
            std::array<void*, 1> index{&i};
            auto* unit = runtime.Call(collection, "get_Item", index);
            if (!runtime.IsInstance(unit, char_class) ||
                !engine::Unbox<bool>(runtime, runtime.Call(unit, "get_alive"))) {
                continue;
            }
            const auto uid = engine::Unbox<std::uint32_t>(
                runtime, runtime.Call(unit, "get_instanceUid"));
            if (uid == *unit_uid) return unit;
        }
        throw CommandFailure("unit_not_found",
                             "No alive character with instance_uid=" + std::to_string(*unit_uid));
    }

    if (!char_id || char_id->empty()) {
        throw CommandFailure("invalid_request", "Command requires unit_uid or char_id");
    }

    il2cpp::Object* matched = nullptr;
    std::size_t match_count = 0;
    for (std::int32_t i = 0; i < count; ++i) {
        std::array<void*, 1> index{&i};
        auto* unit = runtime.Call(collection, "get_Item", index);
        if (!runtime.IsInstance(unit, char_class) ||
            !engine::Unbox<bool>(runtime, runtime.Call(unit, "get_alive"))) {
            continue;
        }
        if (engine::ReadStrOr(runtime, runtime.Call(unit, "get_id")) == *char_id) {
            matched = unit;
            ++match_count;
        }
    }
    if (match_count == 0) {
        throw CommandFailure("unit_not_found", "No alive character with id=" + *char_id);
    }
    if (match_count > 1) {
        throw CommandFailure("ambiguous_unit",
                             "Multiple alive units share id=" + *char_id + "; specify unit_uid");
    }
    return matched;
}

Json BattleDevChannel::Impl::BuildStateJson(BattleStartup& battle, il2cpp::Runtime& runtime,
                                            const BattleDiagnostics& diagnostics) const {
    auto* controller = battle.ObservedController();
    const bool is_playing = ControllerPlaying(runtime, controller);
    const auto state = battle.State();

    Json reply = MakeBaseReply(true, "state");
    reply["session"] = battle.SessionNumber();
    reply["state"] = PlayerStateName(state);
    reply["stage_id"] = battle.Configuration().stage_id;
    reply["is_playing"] = is_playing;
    reply["stepping"] = step_active;
    reply["commands_enabled"] = commands_enabled;
    reply["diagnostics_enabled"] = diagnostics_enabled;

    if (controller != nullptr) {
        const auto frame = engine::GetBattleCurFrame(runtime);
        const float elapsed = FixedAsFloat(
            runtime, runtime.CallStatic("Torappu.Battle", "BattleController", "get_userFixedPlayTime"));
        const bool paused = engine::Unbox<bool>(runtime, runtime.Call(controller, "get_isPaused"));
        const auto speed_val = engine::Unbox<std::int32_t>(
            runtime, runtime.Call(controller, runtime.FindBoundMethod(native::MethodId::GetSpeedLevel)));
        const auto pending = PendingOpsCount(runtime, controller);

        auto side = PlayerSideForController(runtime, controller);
        std::array<void*, 1> side_args{&side};
        const auto cost = engine::Unbox<std::int32_t>(
            runtime, runtime.Call(controller, runtime.FindBoundMethod(native::MethodId::GetCost), side_args));
        const auto max_cost = engine::Unbox<std::int32_t>(
            runtime, runtime.Call(controller, runtime.FindBoundMethod(native::MethodId::GetMaxCost), side_args));
        const float cost_progress = FixedAsFloat(
            runtime, runtime.Call(controller, runtime.FindBoundMethod(native::MethodId::GetCostTimerProgress), side_args));
        const auto life_point = engine::Unbox<std::int32_t>(
            runtime, runtime.Call(controller, runtime.FindBoundMethod(native::MethodId::GetLifePoint), side_args));
        const auto temp_life_point = engine::Unbox<std::int32_t>(
            runtime, runtime.Call(controller, runtime.FindBoundMethod(native::MethodId::GetTempLifePoint), side_args));
        const auto char_limit = engine::Unbox<std::int32_t>(
            runtime, runtime.Call(controller, runtime.FindBoundMethod(native::MethodId::GetNumCharacterLimit), side_args));
        const auto rem_char_cnt = engine::Unbox<std::int32_t>(
            runtime, runtime.Call(controller, runtime.FindBoundMethod(native::MethodId::GetRemainingCharacterCnt), side_args));
        const auto rem_enemies = engine::Unbox<std::int32_t>(
            runtime, runtime.Call(controller, "get_remainingEnemiesCnt"));

        reply["frame"] = frame;
        reply["elapsed_seconds"] = JsonFloat(elapsed);
        reply["paused"] = paused;
        reply["time_scale"] = JsonFloat(GetUnityTimeScale(runtime));
        reply["speed_level"] = SpeedLevelName(speed_val);
        reply["pending_ops"] = pending;
        reply["player_side"] = side;
        reply["cost"] = cost;
        reply["max_cost"] = max_cost;
        reply["cost_timer_progress"] = JsonFloat(cost_progress);
        reply["life_point"] = life_point;
        reply["temp_life_point"] = temp_life_point;
        reply["character_limit"] = char_limit;
        reply["remaining_character_cnt"] = rem_char_cnt;
        reply["remaining_enemies"] = rem_enemies;

        Json hand = Json::array();
        auto* deck = runtime.Call(
            controller, runtime.FindBoundMethod(native::MethodId::GetSideDeck), side_args);
        if (deck != nullptr) {
            auto* cards = runtime.Call(deck, "get_cards");
            const auto card_len = runtime.ArrayLength(cards);
            for (std::size_t i = 0; i < card_len; ++i) {
                auto* card = runtime.ArrayGetValue(cards, i);
                if (card == nullptr) continue;
                hand.push_back(Json{
                    {"unique_id", engine::Unbox<std::uint32_t>(runtime, runtime.Call(card, "get_uniqueId"))},
                    {"char_id", engine::ReadStrOr(runtime, runtime.Call(card, "get_key"))},
                    {"cost", engine::Unbox<std::int32_t>(runtime, runtime.Call(card, "get_cost"))},
                    {"state", CardStateName(engine::Unbox<std::int32_t>(runtime, runtime.Call(card, "get_state")))},
                    {"remaining_cnt", engine::Unbox<std::int32_t>(runtime, runtime.Call(card, "get_remainingCnt"))},
                    {"respawn_remaining", JsonFloat(FixedAsFloat(runtime, runtime.Call(card, "get_respawnRemainingTime")))},
                    {"ready_to_spawn", engine::Unbox<bool>(runtime, runtime.Call(card, "get_readyToSpawn"))},
                    {"ready_without_cost", engine::Unbox<bool>(runtime, runtime.Call(card, "get_readyToSpawnWithoutCheckCost"))},
                    {"hidden", engine::Unbox<bool>(runtime, runtime.Call(card, "get_isHidden"))},
                });
            }
        }
        reply["hand"] = std::move(hand);

        auto* manager = runtime.Call(controller, "get_unitManager");

        Json characters = Json::array();
        if (manager != nullptr) {
            auto* chars = runtime.Call(manager, "get_characters");
            auto* char_class = runtime.FindClass("Torappu.Battle", "Character");
            auto* enemy_class = runtime.FindClass("Torappu.Battle", "Enemy");
            const auto count = chars ? engine::Unbox<std::int32_t>(
                runtime, runtime.Call(chars, "get_count")) : 0;
            for (std::int32_t i = 0; i < count; ++i) {
                std::array<void*, 1> idx{&i};
                auto* unit = runtime.Call(chars, "get_Item", idx);
                const bool is_char = unit && runtime.IsInstance(unit, char_class);
                const bool is_ally_enemy = !is_char && unit && runtime.IsInstance(unit, enemy_class);
                if (!is_char && !is_ally_enemy) continue;
                const bool alive = is_char
                    ? engine::Unbox<bool>(runtime, runtime.Call(unit, "get_alive"))
                    : engine::Unbox<bool>(runtime, runtime.Call(unit, "get_isAlive"));
                if (!alive) continue;

                const auto grid = engine::Unbox<native::GridPosition>(
                    runtime, runtime.Call(unit, "get_gridPosition"));
                const auto map_pos = engine::Unbox<native::Vector2>(
                    runtime, runtime.Call(unit, "get_mapPosition"));
                const auto dir = engine::Unbox<std::int32_t>(
                    runtime, runtime.Call(unit, "get_direction"));

                std::uint32_t card_uid = 0;
                bool is_token = false;
                bool is_player_char = false;
                bool withdrawable = false;
                Json skill_id_val = nullptr;
                Json sp_val = nullptr;
                Json max_sp_val = nullptr;
                bool skill_ready = false;
                bool in_skill = false;

                if (is_char) {
                    card_uid = engine::Unbox<std::uint32_t>(runtime, runtime.Call(unit, "get_cardUid"));
                    is_token = engine::Unbox<bool>(runtime, runtime.Call(unit, "get_isToken"));
                    is_player_char = engine::Unbox<bool>(runtime, runtime.Call(unit, "get_isPlayerCharacter"));
                    withdrawable = engine::Unbox<bool>(runtime, runtime.Call(unit, "get_manuallyWithdrawable"));

                    if (auto* skill = runtime.Call(unit, "get_skill")) {
                        if (auto* skill_data = runtime.Call(unit, "get_skillData")) {
                            const auto sid = engine::ReadStrOr(
                                runtime, runtime.GetField<il2cpp::Object*>(skill_data, "skillId"));
                            if (!sid.empty()) skill_id_val = sid;
                        }
                        sp_val = JsonFloat(FixedAsFloat(runtime, runtime.Call(unit, "get_sp")));
                        max_sp_val = engine::Unbox<std::int32_t>(runtime, runtime.Call(unit, "get_maxSp"));
                        skill_ready = engine::Unbox<bool>(
                            runtime, runtime.Call(skill,
                                runtime.FindBoundMethod(native::MethodId::SkillIsOpTriggerable),
                                side_args));
                        in_skill = engine::Unbox<bool>(runtime, runtime.Call(unit, "get_isInSkillState"));
                    }
                }

                std::int32_t unit_side = 0;
                if (const auto* side_getter = runtime.TryFindMethod(unit, "get_playerSide", 0)) {
                    if (auto* boxed_side = runtime.Call(unit, side_getter)) {
                        unit_side = engine::Unbox<std::int32_t>(runtime, boxed_side);
                    }
                }

                characters.push_back(Json{
                    {"instance_uid", engine::Unbox<std::uint32_t>(runtime, runtime.Call(unit, "get_instanceUid"))},
                    {"card_uid", card_uid},
                    {"id", engine::ReadStrOr(runtime, runtime.Call(unit, "get_id"))},
                    {"player_side", unit_side},
                    {"is_token", is_token},
                    {"is_player_character", is_player_char},
                    {"is_ally_mover", is_ally_enemy},
                    {"hp", JsonFloat(FixedAsFloat(runtime, runtime.Call(unit, "get_hp")))},
                    {"max_hp", JsonFloat(FixedAsFloat(runtime, runtime.Call(unit, "get_maxHp")))},
                    {"grid_pos", Json{{"row", grid.row}, {"col", grid.col}}},
                    {"map_pos", Json{{"x", JsonFloat(map_pos.x)}, {"y", JsonFloat(map_pos.y)}}},
                    {"direction", DirectionName(dir)},
                    {"withdrawable", withdrawable},
                    {"skill_id", std::move(skill_id_val)},
                    {"sp", std::move(sp_val)},
                    {"max_sp", std::move(max_sp_val)},
                    {"skill_ready", skill_ready},
                    {"in_skill", in_skill},
                });
            }
        }
        reply["characters"] = std::move(characters);

        Json enemies = Json::array();
        if (manager != nullptr) {
            auto* enemy_list = runtime.Call(manager, "get_enemies");
            auto* enemy_class = runtime.FindClass("Torappu.Battle", "Enemy");
            const auto count = enemy_list ? engine::Unbox<std::int32_t>(
                runtime, runtime.Call(enemy_list, "get_count")) : 0;
            for (std::int32_t i = 0; i < count; ++i) {
                std::array<void*, 1> idx{&i};
                auto* unit = runtime.Call(enemy_list, "get_Item", idx);
                if (!runtime.IsInstance(unit, enemy_class) ||
                    !engine::Unbox<bool>(runtime, runtime.Call(unit, "get_isAlive"))) {
                    continue;
                }
                const auto grid = engine::Unbox<native::GridPosition>(
                    runtime, runtime.Call(unit, "get_gridPosition"));
                const auto map_pos = engine::Unbox<native::Vector2>(
                    runtime, runtime.Call(unit, "get_mapPosition"));
                enemies.push_back(Json{
                    {"instance_uid", engine::Unbox<std::uint32_t>(runtime, runtime.Call(unit, "get_instanceUid"))},
                    {"id", engine::ReadStrOr(runtime, runtime.Call(unit, "get_id"))},
                    {"hp", JsonFloat(FixedAsFloat(runtime, runtime.Call(unit, "get_hp")))},
                    {"max_hp", JsonFloat(FixedAsFloat(runtime, runtime.Call(unit, "get_maxHp")))},
                    {"grid_pos", Json{{"row", grid.row}, {"col", grid.col}}},
                    {"map_pos", Json{{"x", JsonFloat(map_pos.x)}, {"y", JsonFloat(map_pos.y)}}},
                    {"mode_index", engine::Unbox<std::int32_t>(runtime, runtime.Call(unit, "get_currentModeIndex"))},
                    {"is_hidden", engine::Unbox<bool>(runtime, runtime.Call(unit, "get_isHidden"))},
                    {"is_disappeared", engine::Unbox<bool>(runtime, runtime.Call(unit, "get_isDisappeared"))},
                });
            }
        }
        reply["enemies"] = std::move(enemies);
    } else {
        reply["frame"] = nullptr;
        reply["elapsed_seconds"] = nullptr;
        reply["paused"] = nullptr;
        reply["speed_level"] = nullptr;
        reply["pending_ops"] = 0;
        reply["cost"] = nullptr;
        reply["max_cost"] = nullptr;
        reply["cost_timer_progress"] = nullptr;
        reply["life_point"] = nullptr;
        reply["temp_life_point"] = nullptr;
        reply["character_limit"] = nullptr;
        reply["remaining_character_cnt"] = nullptr;
        reply["remaining_enemies"] = nullptr;
        reply["hand"] = Json::array();
        reply["characters"] = Json::array();
        reply["enemies"] = Json::array();
    }

    if (diagnostics_enabled) {
        reply["diagnostics_summary"] = BuildDiagnosticsSummaryJson(diagnostics.Summary());
    } else {
        reply["diagnostics_summary"] = nullptr;
    }
    return reply;
}

std::string BattleDevChannel::Impl::HandleState(BattleStartup& battle, il2cpp::Runtime& runtime,
                                                const BattleDiagnostics& diagnostics) const {
    return BuildStateJson(battle, runtime, diagnostics).dump() + "\n";
}

std::string BattleDevChannel::Impl::HandleMap(BattleStartup& battle, il2cpp::Runtime& runtime) const {
    auto* controller = battle.ObservedController();
    if (controller == nullptr) {
        throw CommandFailure("battle_unavailable", "No active BattleController");
    }
    auto* map = runtime.Call(controller, "get_map");
    if (map == nullptr) {
        throw CommandFailure("battle_unavailable", "Battle map is unavailable");
    }
    const auto width = engine::Unbox<std::int32_t>(runtime, runtime.Call(map, "get_width"));
    const auto height = engine::Unbox<std::int32_t>(runtime, runtime.Call(map, "get_height"));
    const auto* get_tile = runtime.FindBoundMethod(native::MethodId::GetMapTile);

    Json tiles = Json::array();
    for (std::int32_t row = 0; row < height; ++row) {
        for (std::int32_t col = 0; col < width; ++col) {
            std::array<void*, 2> args{&row, &col};
            auto* tile = runtime.Call(map, get_tile, args);
            if (tile == nullptr) continue;
            Json occupied = nullptr;
            if (auto* occupant = runtime.Call(tile, "GetCharacter")) {
                occupied = engine::Unbox<std::uint32_t>(
                    runtime, runtime.Call(occupant, "get_instanceUid"));
            }
            tiles.push_back(Json{
                {"row", row},
                {"col", col},
                {"tile_key", engine::ReadStrOr(runtime, runtime.Call(tile, "get_tileKey"))},
                {"buildable_type", BuildableTypeName(engine::Unbox<std::int32_t>(runtime, runtime.Call(tile, "get_buildableType")))},
                {"passable_mask", PassableMaskName(engine::Unbox<std::int32_t>(runtime, runtime.Call(tile, "get_passableMask")))},
                {"is_hidden", engine::Unbox<bool>(runtime, runtime.Call(tile, "get_isHidden"))},
                {"is_start", engine::Unbox<bool>(runtime, runtime.Call(tile, "get_isStartPosTile"))},
                {"is_end", engine::Unbox<bool>(runtime, runtime.Call(tile, "get_isEndPosTile"))},
                {"occupied_uid", std::move(occupied)},
            });
        }
    }

    return OkReply("map", Json{
        {"session", battle.SessionNumber()},
        {"width", width},
        {"height", height},
        {"tiles", std::move(tiles)},
    });
}

std::string BattleDevChannel::Impl::HandleDiagnostics(const BattleDiagnostics& diagnostics,
                                                      std::uint64_t after) const {
    if (!diagnostics_enabled) {
        throw CommandFailure("diagnostics_disabled",
                             "Diagnostics channel requires --enable-diagnostics");
    }
    const auto current_summary = diagnostics.Summary();
    if (after > current_summary.latest_sequence) {
        throw CommandFailure("invalid_cursor", "Requested cursor exceeds latest sequence");
    }
    const auto page = diagnostics.ReadPage(after, 32);

    Json reply = MakeBaseReply(true, "diagnostics");
    reply["summary"] = BuildDiagnosticsSummaryJson(page.summary);
    reply["oldest_sequence"] = page.oldest_sequence;
    reply["latest_sequence"] = page.latest_sequence;
    reply["gap"] = page.gap;

    std::size_t approx_bytes = reply.dump().size() + 256;

    Json bgm_arr = Json::array();
    for (const auto& entry : page.bgm_history) {
        Json item{
            {"session", entry.session},
            {"frame", entry.frame ? Json(*entry.frame) : Json(nullptr)},
            {"bank_name", entry.bank_name},
            {"use_max_time", entry.use_max_time},
            {"max_time", JsonFloat(entry.max_time)},
        };
        const std::size_t item_sz = item.dump().size() + 1;
        if (approx_bytes + item_sz > kMaxDiagnosticsPageBytes - 512) break;
        approx_bytes += item_sz;
        bgm_arr.push_back(std::move(item));
    }

    Json logs_arr = Json::array();
    Json res_arr = Json::array();
    std::size_t li = 0;
    std::size_t ri = 0;
    std::uint64_t effective_cursor = after;
    bool buffer_stopped = false;

    while (li < page.logs.size() || ri < page.resource_failures.size()) {
        const bool take_log = ri >= page.resource_failures.size() ||
            (li < page.logs.size() && page.logs[li].sequence < page.resource_failures[ri].sequence);
        if (take_log) {
            const auto& entry = page.logs[li];
            Json row{
                {"sequence", entry.sequence},
                {"session", entry.session},
                {"frame", entry.frame ? Json(*entry.frame) : Json(nullptr)},
                {"type", entry.type},
                {"level", entry.level},
                {"message", entry.message},
                {"stack", entry.stack},
            };
            const std::size_t row_sz = row.dump().size() + 1;
            if (approx_bytes + row_sz + 192 > kMaxDiagnosticsPageBytes) {
                buffer_stopped = true;
                break;
            }
            approx_bytes += row_sz;
            logs_arr.push_back(std::move(row));
            effective_cursor = entry.sequence;
            ++li;
        } else {
            const auto& entry = page.resource_failures[ri];
            Json row{
                {"sequence", entry.sequence},
                {"session", entry.session},
                {"frame", entry.frame ? Json(*entry.frame) : Json(nullptr)},
                {"path", entry.path},
                {"source", entry.source},
            };
            const std::size_t row_sz = row.dump().size() + 1;
            if (approx_bytes + row_sz + 192 > kMaxDiagnosticsPageBytes) {
                buffer_stopped = true;
                break;
            }
            approx_bytes += row_sz;
            res_arr.push_back(std::move(row));
            effective_cursor = entry.sequence;
            ++ri;
        }
    }

    reply["bgm_history"] = std::move(bgm_arr);
    reply["logs"] = std::move(logs_arr);
    reply["resource_failures"] = std::move(res_arr);
    reply["next_cursor"] = effective_cursor;
    reply["has_more"] = page.has_more || buffer_stopped;
    return reply.dump() + "\n";
}

std::string BattleDevChannel::Impl::HandlePause(BattleStartup& battle, il2cpp::Runtime& runtime,
                                                bool paused) {
    auto* controller = RequirePlayingController(battle, runtime);
    ClearStep();
    SetControllerPaused(runtime, controller, paused);
    return OkReply(paused ? "pause" : "resume", Json{{"paused", paused}});
}

std::string BattleDevChannel::Impl::HandleSpeed(BattleStartup& battle, il2cpp::Runtime& runtime,
                                                std::string_view level) {
    auto* controller = RequirePlayingController(battle, runtime);
    auto* speed_type = runtime.FindClass("Torappu.Battle", "SpeedLevel");
    std::int32_t speed_val = 0;
    if (level == "standard") {
        speed_val = runtime.GetStaticField<std::int32_t>(speed_type, "STANDARD");
    } else if (level == "fast") {
        speed_val = runtime.GetStaticField<std::int32_t>(speed_type, "FAST");
    } else {
        throw CommandFailure("invalid_request", "speed level must be 'standard' or 'fast'");
    }
    std::array<void*, 1> args{&speed_val};
    runtime.Call(controller, runtime.FindBoundMethod(native::MethodId::SetSpeedLevel), args);
    return OkReply("speed", Json{{"speed_level", level}});
}

std::string BattleDevChannel::Impl::HandleStep(BattleStartup& battle, il2cpp::Runtime& runtime,
                                               const BattleDiagnostics& diagnostics,
                                               std::optional<std::int64_t> frames,
                                               std::optional<std::int64_t> to_frame,
                                               const std::optional<std::string>& mode_opt,
                                               bool sync_step) {
    if (frames.has_value() == to_frame.has_value()) {
        throw CommandFailure("invalid_request",
                             "step requires exactly one of 'frames' or 'to_frame' (integer frame unit)");
    }
    auto* controller = RequirePlayingController(battle, runtime);
    const auto current_frame = engine::GetBattleCurFrame(runtime);

    std::uint32_t target = current_frame;
    if (frames) {
        if (*frames < 1 || *frames > 180000) {
            throw CommandFailure("invalid_request", "step frames must be within 1..180000");
        }
        target = current_frame + static_cast<std::uint32_t>(*frames);
    } else {
        if (*to_frame < static_cast<std::int64_t>(current_frame) ||
            *to_frame > static_cast<std::int64_t>(current_frame) + 180000) {
            throw CommandFailure(
                "invalid_request",
                "to_frame must be within current_frame (" + std::to_string(current_frame) + ") .. +180000");
        }
        target = static_cast<std::uint32_t>(*to_frame);
        if (target == current_frame) {
            ClearStep();
            SetControllerPaused(runtime, controller, true);
            return OkReply("step", Json{
                {"stepping", false},
                {"mode", "noop"},
                {"start_frame", current_frame},
                {"target_frame", target},
            });
        }
    }

    const std::string mode = mode_opt.value_or("fast");
    if (mode != "fast" && mode != "realtime") {
        throw CommandFailure("invalid_request", "step mode must be 'fast' (best-effort) or 'realtime'");
    }

    ClearStep();
    step_target_frame = target;
    step_active = true;
    step_fast_mode = (mode == "fast");
    step_suppress_burst = false;
    step_session = battle.SessionNumber();

    SetControllerPaused(runtime, controller, step_fast_mode);

    if (step_fast_mode && sync_step && IsHeadlessBatchMode() &&
        active_fixed_update != nullptr && *active_fixed_update) {
        PumpFastStepBudget(battle, runtime, *active_fixed_update,
                           kHeadlessSyncStepBudgetMs, kHeadlessSyncStepMaxBatch);
        if (!step_active) {
            const bool still_playing = ControllerPlaying(runtime, controller);
            const ULONGLONG now_ms = GetTickCount64();
            yield_frame_after_execute =
                !still_playing ||
                (headless_burst_start_ms != 0 && now_ms - headless_burst_start_ms >= kHeadlessBurstMaxMs) ||
                (headless_frames_since_yield >= kHeadlessFramesPerYield);
            Json body{
                {"stepping", false},
                {"mode", mode},
                {"start_frame", current_frame},
                {"target_frame", target},
                {"state", BuildStateJson(battle, runtime, diagnostics)},
            };
            std::string serialized = OkReply("step", body);
            if (serialized.size() >= kMaxTcpResponseBytes) {
                body.erase("state");
                serialized = OkReply("step", std::move(body));
            }
            return serialized;
        }
        yield_frame_after_execute = true;
        return OkReply("step", Json{
            {"stepping", true},
            {"mode", mode},
            {"start_frame", current_frame},
            {"target_frame", target},
        });
    }

    yield_frame_after_execute = true;
    return OkReply("step", Json{
        {"stepping", true},
        {"mode", mode},
        {"start_frame", current_frame},
        {"target_frame", target},
    });
}

std::string BattleDevChannel::Impl::HandleTimeScale(BattleStartup& battle, il2cpp::Runtime& runtime,
                                                    double scale) {
    RequirePlayingController(battle, runtime);
    if (scale < 0.0 || scale > 50.0) {
        throw CommandFailure("invalid_request", "scale must be within 0.0..50.0");
    }
    const float fscale = static_cast<float>(scale);
    SetUnityMaxDeltaTime(runtime, fscale > 2.0f ? 2.0f : kDefaultUnityMaxDeltaTime);
    SetUnityTimeScale(runtime, fscale);
    return OkReply("time_scale", Json{{"time_scale", JsonFloat(fscale)}});
}

std::string BattleDevChannel::Impl::HandleLuaEval(BattleStartup& battle, il2cpp::Runtime& runtime,
                                                  const std::string& code, bool raw_json) {
    il2cpp::RootScope scope(runtime);
    il2cpp::Object* result_array = nullptr;
    try {
        result_array = scope.Hold(battle.ExecuteLua(code, "ArkSandbox.DevEval"));
    } catch (const std::exception& err) {
        throw CommandFailure("lua_error", err.what());
    }
    if (result_array == nullptr || runtime.ArrayLength(result_array) == 0) {
        return OkReply("lua_eval", Json{{"result", nullptr}});
    }
    auto* first = scope.Hold(runtime.ArrayGetValue(result_array, 0));
    if (first == nullptr) {
        return OkReply("lua_eval", Json{{"result", nullptr}});
    }
    auto* str_class = runtime.FindClass("System", "String", "mscorlib");
    std::string text;
    if (runtime.IsInstance(first, str_class)) {
        text = runtime.ReadString(first);
    } else {
        auto* as_str = scope.Hold(runtime.Call(first, "ToString"));
        text = engine::ReadStrOr(runtime, as_str);
    }
    if (raw_json) {
        Json data = text.empty() ? Json(nullptr) : Json::parse(text);
        return OkReply("lua_eval", Json{{"data", std::move(data)}});
    }
    return OkReply("lua_eval", Json{{"result", std::move(text)}});
}

std::string BattleDevChannel::Impl::HandleDeploy(BattleStartup& battle, il2cpp::Runtime& runtime,
                                                 std::optional<std::uint32_t> card_uid,
                                                 const std::optional<std::string>& char_id,
                                                 std::int32_t row, std::int32_t col,
                                                 std::string_view direction_str) {
    auto* controller = RequirePlayingController(battle, runtime);
    if (PendingOpsCount(runtime, controller) != 0) {
        throw CommandFailure("pending_operation_exists",
                             "An un-drained player operation is already queued");
    }
    if (engine::Unbox<bool>(runtime, runtime.Call(controller, "get_isAutoReplayOn"))) {
        throw CommandFailure("auto_replay_active",
                             "Cannot deploy while auto replay is active");
    }
    const auto dir = ParseDirection(runtime, direction_str);
    if (!dir) {
        throw CommandFailure("invalid_request", "direction must be one of up, right, down, left");
    }
    auto* card = FindDeckCard(runtime, controller, card_uid, char_id);
    const auto actual_uid = engine::Unbox<std::uint32_t>(runtime, runtime.Call(card, "get_uniqueId"));
    const auto actual_char = engine::ReadStrOr(runtime, runtime.Call(card, "get_key"));

    if (!engine::Unbox<bool>(runtime, runtime.Call(card, "get_readyToSpawn"))) {
        if (engine::Unbox<bool>(runtime, runtime.Call(card, "get_readyToSpawnWithoutCheckCost"))) {
            throw CommandFailure("insufficient_cost",
                                 "Not enough deployment cost for " + actual_char);
        }
        throw CommandFailure("card_not_ready", "Card is not ready to spawn: " + actual_char);
    }

    auto* map = runtime.Call(controller, "get_map");
    if (map == nullptr) throw CommandFailure("battle_unavailable", "Battle map is unavailable");
    const auto width = engine::Unbox<std::int32_t>(runtime, runtime.Call(map, "get_width"));
    const auto height = engine::Unbox<std::int32_t>(runtime, runtime.Call(map, "get_height"));
    if (row < 0 || row >= height || col < 0 || col >= width) {
        throw CommandFailure("invalid_tile",
                             "Tile (" + std::to_string(row) + ", " + std::to_string(col) + ") is out of bounds");
    }
    std::array<void*, 2> tile_args{&row, &col};
    auto* tile = runtime.Call(map, runtime.FindBoundMethod(native::MethodId::GetMapTile), tile_args);
    if (tile == nullptr) {
        throw CommandFailure("invalid_tile",
                             "Tile (" + std::to_string(row) + ", " + std::to_string(col) + ") does not exist");
    }
    bool check_host = true;
    bool manual = true;
    bool ignore_advanced = false;
    std::array<void*, 4> check_args{tile, &check_host, &manual, &ignore_advanced};
    if (!engine::Unbox<bool>(runtime,
            runtime.Call(card, runtime.FindBoundMethod(native::MethodId::CardCheckBuildable), check_args))) {
        throw CommandFailure("tile_not_buildable",
                             "Tile (" + std::to_string(row) + ", " + std::to_string(col) +
                                 ") is not buildable for " + actual_char);
    }

    auto uid_arg = actual_uid;
    auto dir_arg = *dir;
    std::array<void*, 3> spawn_args{&uid_arg, &dir_arg, tile};
    const bool queued = engine::Unbox<bool>(
        runtime, runtime.Call(controller, runtime.FindBoundMethod(native::MethodId::PlayerOpSpawn), spawn_args));
    if (!queued) {
        throw CommandFailure("operation_rejected",
                             "PlayerOp_Spawn rejected deployment of " + actual_char);
    }
    return OkReply("deploy", Json{
        {"queued", true},
        {"paused", ControllerPaused(runtime, controller)},
        {"pending_ops", PendingOpsCount(runtime, controller)},
        {"card_uid", actual_uid},
        {"char_id", actual_char},
        {"row", row},
        {"col", col},
        {"direction", DirectionName(*dir)},
    });
}

std::string BattleDevChannel::Impl::HandleSkill(BattleStartup& battle, il2cpp::Runtime& runtime,
                                                std::optional<std::uint32_t> unit_uid,
                                                const std::optional<std::string>& char_id,
                                                const std::string& extra) {
    auto* controller = RequirePlayingController(battle, runtime);
    if (engine::Unbox<bool>(runtime, runtime.Call(controller, "get_isAutoReplayOn"))) {
        throw CommandFailure("auto_replay_active",
                             "Cannot trigger skill while auto replay is active");
    }
    auto* unit = FindAliveCharacter(runtime, controller, unit_uid, char_id);
    const auto actual_uid = engine::Unbox<std::uint32_t>(runtime, runtime.Call(unit, "get_instanceUid"));
    const auto actual_id = engine::ReadStrOr(runtime, runtime.Call(unit, "get_id"));

    auto* skill = runtime.Call(unit, "get_skill");
    if (skill == nullptr) {
        throw CommandFailure("skill_unavailable", "Unit " + actual_id + " has no active skill");
    }
    auto side = PlayerSideForController(runtime, controller);
    std::array<void*, 1> side_args{&side};
    if (!engine::Unbox<bool>(runtime,
            runtime.Call(skill, runtime.FindBoundMethod(native::MethodId::SkillIsOpTriggerable), side_args))) {
        throw CommandFailure("skill_not_ready", "Skill is not triggerable for " + actual_id);
    }

    il2cpp::RootScope scope(runtime);
    auto* extra_obj = scope.Hold(runtime.NewString(extra));
    std::array<void*, 2> trig_args{unit, extra_obj};
    const bool queued = engine::Unbox<bool>(
        runtime, runtime.Call(controller, runtime.FindBoundMethod(native::MethodId::PlayerOpTrigSkill), trig_args));
    if (!queued) {
        throw CommandFailure("operation_rejected",
                             "PlayerOp_TrigSkill rejected for " + actual_id);
    }
    return OkReply("skill", Json{
        {"queued", true},
        {"paused", ControllerPaused(runtime, controller)},
        {"pending_ops", PendingOpsCount(runtime, controller)},
        {"instance_uid", actual_uid},
        {"char_id", actual_id},
    });
}

std::string BattleDevChannel::Impl::HandleWithdraw(BattleStartup& battle, il2cpp::Runtime& runtime,
                                                   std::optional<std::uint32_t> unit_uid,
                                                   const std::optional<std::string>& char_id) {
    auto* controller = RequirePlayingController(battle, runtime);
    if (engine::Unbox<bool>(runtime, runtime.Call(controller, "get_isAutoReplayOn"))) {
        throw CommandFailure("auto_replay_active",
                             "Cannot withdraw while auto replay is active");
    }
    auto* unit = FindAliveCharacter(runtime, controller, unit_uid, char_id);
    const auto actual_uid = engine::Unbox<std::uint32_t>(runtime, runtime.Call(unit, "get_instanceUid"));
    const auto actual_id = engine::ReadStrOr(runtime, runtime.Call(unit, "get_id"));

    if (!engine::Unbox<bool>(runtime, runtime.Call(unit, "get_manuallyWithdrawable"))) {
        throw CommandFailure("not_withdrawable",
                             "Unit " + actual_id + " is not manually withdrawable");
    }
    std::array<void*, 1> args{unit};
    const bool queued = engine::Unbox<bool>(
        runtime, runtime.Call(controller, runtime.FindBoundMethod(native::MethodId::PlayerOpWithdraw), args));
    if (!queued) {
        throw CommandFailure("operation_rejected",
                             "PlayerOp_Withdraw rejected for " + actual_id);
    }
    return OkReply("withdraw", Json{
        {"queued", true},
        {"paused", ControllerPaused(runtime, controller)},
        {"pending_ops", PendingOpsCount(runtime, controller)},
        {"instance_uid", actual_uid},
        {"char_id", actual_id},
    });
}

std::string BattleDevChannel::Impl::Execute(std::string_view raw, BattleStartup& battle,
                                            il2cpp::Runtime& runtime,
                                            const BattleDiagnostics& diagnostics) {
    NoteActivity(runtime);
    yield_frame_after_execute = false;
    std::string cmd_name;
    try {
        if (!raw.empty() && raw.back() == '\n') raw.remove_suffix(1);
        if (!raw.empty() && raw.back() == '\r') raw.remove_suffix(1);
        if (raw.empty()) {
            return ErrReply("", "invalid_request", "Empty request");
        }
        RequestJson req(raw);
        cmd_name = req.RequiredString("cmd");

        if (cmd_name == "state") {
            return HandleState(battle, runtime, diagnostics);
        }
        if (cmd_name == "session_status") {
            return OkReply("session_status", Json{
                {"state", static_cast<int>(battle.State())},
                {"state_name", PlayerStateName(battle.State())},
                {"session", battle.SessionNumber()},
                {"phase", battle.LastStep()},
                {"stage_id", battle.Configuration().stage_id},
                {"environment_ready", battle.EnvironmentReady()},
                {"presentation_complete", battle.PresentationComplete()},
                {"rendered_frame", GetUnityRenderedFrameCount(runtime)},
                {"render_flushing", render_flush_active},
                {"request_error", battle.LastRequestError()},
                {"error", battle.LastError()},
            });
        }
        if (cmd_name == "flush_render") {
            const auto req_frames = req.OptionalInt64("frames").value_or(3);
            const auto clamped = static_cast<std::int32_t>(std::clamp<std::int64_t>(req_frames, 1, 16));
            const auto cur_rf = GetUnityRenderedFrameCount(runtime);
            render_flush_active = true;
            render_flush_target = cur_rf + clamped;
            SetIdleThrottled(runtime, false);
            yield_frame_after_execute = true;
            return OkReply("flush_render", Json{
                {"start_rendered_frame", cur_rf},
                {"target_rendered_frame", render_flush_target},
                {"frames", clamped},
            });
        }
        if (cmd_name == "map") {
            return HandleMap(battle, runtime);
        }
        if (cmd_name == "custom_map_status") {
            return OkReply("custom_map_status", Json{
                {"custom_map", engine::custom_map::CustomMapSystem::Instance().SerializeStatusJson()},
            });
        }
        if (cmd_name == "custom_map_rebuild") {
            yield_frame_after_execute = true;
            const auto& parsed = req.Root();
            const Json* cfg_ptr = nullptr;
            if (parsed.contains("config") && parsed["config"].is_object()) {
                cfg_ptr = &parsed["config"];
            }
            auto st = engine::custom_map::CustomMapSystem::Instance().RebuildLive(runtime, cfg_ptr);
            return OkReply("custom_map_rebuild", Json{
                {"rendered_frame", GetUnityRenderedFrameCount(runtime)},
                {"custom_map", std::move(st)},
            });
        }
        if (cmd_name == "custom_map_camera_move") {
            yield_frame_after_execute = true;
            const auto& parsed = req.Root();
            bool has_offset = false;
            std::array<float, 3> offset{0.0f, 0.0f, 0.0f};
            if (parsed.contains("offset") && parsed["offset"].is_array() && parsed["offset"].size() == 3) {
                has_offset = true;
                offset = {
                    parsed["offset"][0].get<float>(),
                    parsed["offset"][1].get<float>(),
                    parsed["offset"][2].get<float>(),
                };
            }
            bool has_target_grid = false;
            std::array<std::int32_t, 2> target_grid{0, 0};
            if (parsed.contains("target_grid") && parsed["target_grid"].is_array() &&
                parsed["target_grid"].size() == 2) {
                has_target_grid = true;
                target_grid = {
                    parsed["target_grid"][0].get<std::int32_t>(),
                    parsed["target_grid"][1].get<std::int32_t>(),
                };
            }
            const float duration = parsed.value("duration", 0.0f);
            const bool tween = parsed.value("tween", false);
            auto cam_res = engine::custom_map::CustomMapSystem::Instance().MoveCameraLive(
                runtime, has_offset, offset, has_target_grid, target_grid, duration, tween);
            return OkReply("custom_map_camera_move", Json{
                {"rendered_frame", GetUnityRenderedFrameCount(runtime)},
                {"camera", std::move(cam_res)},
            });
        }
        if (cmd_name == "capture_frame") {
            const auto out_str = req.RequiredString("path");
            const auto out_path = PathFromUtf8(out_str);
            const int width = static_cast<int>(req.OptionalInt64("width").value_or(0));
            const int height = static_cast<int>(req.OptionalInt64("height").value_or(0));
            const auto format = req.OptionalString("format").value_or(std::string("jpg"));
            const int quality = static_cast<int>(req.OptionalInt64("quality").value_or(85));
            const bool include_ui = req.OptionalBool("include_ui").value_or(true);
            const auto method = req.OptionalString("method").value_or(std::string("auto"));
            const auto cap = CaptureLiveFrameToFile(
                runtime, out_path, width, height, format, quality, include_ui, method);
            if (!cap.ok) {
                throw CommandFailure("capture_failed", cap.error);
            }
            return OkReply("capture_frame", Json{
                {"width", cap.width},
                {"height", cap.height},
                {"bytes_written", cap.bytes_written},
                {"format", cap.format},
                {"method", cap.method},
                {"rendered_frame", GetUnityRenderedFrameCount(runtime)},
            });
        }
        if (cmd_name == "diagnostics") {
            const auto after = req.OptionalUInt64("after").value_or(0);
            return HandleDiagnostics(diagnostics, after);
        }
        if (cmd_name == "custom_snapshot") {
            return OkReply("custom_snapshot", Json{
                {"data", engine::CustomRuntime::Instance().SerializeSnapshotJson()},
            });
        }
        if (cmd_name == "trace_read") {
            const auto after_seq = req.OptionalUInt64("after_seq").value_or(0);
            const auto kind = req.OptionalString("kind").value_or(std::string{});
            const auto limit = static_cast<std::size_t>(req.OptionalUInt64("limit").value_or(200));
            return OkReply("trace_read", Json{
                {"data", engine::BattleTracer::Instance().SerializeTraceJson(after_seq, kind, limit)},
            });
        }
        if (cmd_name == "frame_log_read") {
            const auto after_frame = req.OptionalInt64("after_frame").value_or(-1);
            const auto limit = static_cast<std::size_t>(req.OptionalUInt64("limit").value_or(150));
            return OkReply("frame_log_read", Json{
                {"data", engine::BattleTracer::Instance().SerializeFrameLogJson(after_frame, limit)},
            });
        }

        if (!commands_enabled) {
            throw CommandFailure("commands_disabled",
                                 "Write commands require --enable-battle-commands");
        }

        if (cmd_name == "pause") {
            return HandlePause(battle, runtime, true);
        }
        if (cmd_name == "resume") {
            return HandlePause(battle, runtime, false);
        }
        if (cmd_name == "speed") {
            return HandleSpeed(battle, runtime, req.RequiredString("level"));
        }
        if (cmd_name == "time_scale") {
            const auto scale = req.OptionalDouble("scale");
            if (!scale) throw CommandFailure("invalid_request", "time_scale requires numeric 'scale'");
            return HandleTimeScale(battle, runtime, *scale);
        }
        if (cmd_name == "capture_delta_time") {
            const bool use_fixed = req.OptionalBool("use_fixed_dt").value_or(false);
            float dt = 0.0f;
            if (use_fixed) {
                dt = GetUnityFixedDeltaTime(runtime);
            } else {
                const auto v = req.OptionalDouble("delta_time");
                if (!v) {
                    throw CommandFailure("invalid_request",
                                         "capture_delta_time requires numeric 'delta_time' or 'use_fixed_dt':true");
                }
                if (*v < 0.0 || *v > 1.0) {
                    throw CommandFailure("invalid_request", "delta_time must be within 0.0..1.0");
                }
                dt = static_cast<float>(*v);
            }
            SetUnityCaptureDeltaTime(runtime, dt);
            return OkReply("capture_delta_time", Json{{"capture_delta_time", JsonFloat(dt)}});
        }
        if (cmd_name == "step") {
            return HandleStep(battle, runtime, diagnostics, req.OptionalInt64("frames"),
                              req.OptionalInt64("to_frame"), req.OptionalString("mode"),
                              req.OptionalBool("sync").value_or(false));
        }
        if (cmd_name == "lua_eval") {
            return HandleLuaEval(battle, runtime, req.RequiredString("code"),
                                 req.OptionalBool("raw_json").value_or(false));
        }
        if (cmd_name == "trace_set") {
            const bool enabled = req.OptionalBool("enabled").value_or(true);
            auto& tracer = engine::BattleTracer::Instance();
            auto kinds = tracer.Kinds();
            if (auto v = req.OptionalBool("damage")) kinds.damage = *v;
            if (auto v = req.OptionalBool("heal")) kinds.heal = *v;
            if (auto v = req.OptionalBool("ep_damage")) kinds.ep_damage = *v;
            if (auto v = req.OptionalBool("ep_heal")) kinds.ep_heal = *v;
            if (auto v = req.OptionalBool("sp")) kinds.sp = *v;
            if (auto v = req.OptionalBool("cancelled")) kinds.cancelled = *v;
            if (auto v = req.OptionalBool("skipped")) kinds.skipped = *v;
            if (auto v = req.OptionalBool("hp_recovery")) kinds.hp_recovery = *v;
            if (auto v = req.OptionalBool("ep_break")) kinds.ep_break = *v;
            if (auto v = req.OptionalBool("buff")) kinds.buff = *v;
            if (auto v = req.OptionalBool("skill")) kinds.skill = *v;
            tracer.SetTrace(enabled, &kinds);
            return OkReply("trace_set", Json{
                {"enabled", tracer.TraceEnabled()},
                {"latest_seq", tracer.LatestSeq()},
                {"buffered", tracer.BufferedEventCount()},
            });
        }
        if (cmd_name == "trace_clear") {
            auto& tracer = engine::BattleTracer::Instance();
            tracer.ClearTrace();
            return OkReply("trace_clear", Json{
                {"cleared", true},
                {"latest_seq", tracer.LatestSeq()},
            });
        }
        if (cmd_name == "frame_log_set") {
            const bool enabled = req.OptionalBool("enabled").value_or(true);
            const bool clear = req.OptionalBool("clear").value_or(false);
            auto& tracer = engine::BattleTracer::Instance();
            tracer.SetFrameRecorder(enabled, clear);
            return OkReply("frame_log_set", Json{
                {"enabled", tracer.FrameRecorderEnabled()},
                {"buffered", tracer.BufferedFrameCount()},
            });
        }
        if (cmd_name == "god_mode") {
            const bool enabled = req.OptionalBool("enabled").value_or(true);
            std::uint32_t target_uid = 0;
            if (auto u = req.OptionalUInt64("unit_uid")) {
                target_uid = static_cast<std::uint32_t>(*u);
            } else if (auto cid = req.OptionalString("char_id")) {
                auto* ctrl = RequirePlayingController(battle, runtime);
                auto* um = runtime.Call(ctrl, "get_unitManager");
                auto* chars = um ? runtime.Call(um, "get_characters") : nullptr;
                if (chars) {
                    const auto n = engine::Unbox<std::int32_t>(runtime, runtime.Call(chars, "get_count"));
                    for (std::int32_t i = 0; i < n; ++i) {
                        std::int32_t idx = i;
                        std::array<void*, 1> ia{&idx};
                        auto* c = runtime.Call(chars, "get_Item", ia);
                        if (!c) continue;
                        if (engine::ReadStrOr(runtime, runtime.Call(c, "get_id")) == *cid) {
                            target_uid = engine::ReadUid(runtime, c);
                            break;
                        }
                    }
                }
                if (target_uid == 0) {
                    throw CommandFailure("unit_not_found", "Operator not found for god_mode: " + *cid);
                }
            } else {
                throw CommandFailure("invalid_request", "god_mode requires unit_uid or char_id");
            }
            engine::BattleTracer::Instance().SetGodMode(target_uid, enabled);
            return OkReply("god_mode", Json{
                {"uid", target_uid},
                {"god_mode", enabled},
            });
        }
        if (cmd_name == "quit") {
            quit_requested = true;
            return OkReply("quit", Json{{"quitting", true}});
        }
        if (cmd_name == "end_battle") {
            ClearStep();
            SetUnityCaptureDeltaTime(runtime, 0.0f);
            const bool fast_cleanup = req.OptionalBool("fast_cleanup").value_or(false);
            if (battle.State() == BattleStartupState::EnvironmentReady) {
                return OkReply("end_battle", Json{
                    {"accepted", true},
                    {"already_ready", true},
                    {"fast_cleanup", fast_cleanup},
                    {"state_name", PlayerStateName(battle.State())},
                });
            }
            if (battle.State() == BattleStartupState::Cleaning) {
                return OkReply("end_battle", Json{
                    {"accepted", true},
                    {"cleaning", true},
                    {"fast_cleanup", fast_cleanup},
                    {"state_name", PlayerStateName(battle.State())},
                });
            }
            const bool accepted = battle.End(fast_cleanup);
            if (!accepted) {
                throw CommandFailure("invalid_state",
                    std::string("Cannot end battle in state: ") +
                        std::string(PlayerStateName(battle.State())));
            }
            return OkReply("end_battle", Json{
                {"accepted", true},
                {"fast_cleanup", fast_cleanup},
                {"state_name", PlayerStateName(battle.State())},
            });
        }
        if (cmd_name == "extend_resources") {
            const auto rec_path = PathFromUtf8(req.RequiredString("record"));
            if (!rec_path.is_absolute()) {
                throw CommandFailure("invalid_request",
                                     "extend_resources requires an absolute record path");
            }
            if (!battle.ExtendResources(rec_path)) {
                const auto err = battle.LastRequestError();
                throw CommandFailure("extend_resources_failed",
                    err.empty()
                        ? "ExtendResources rejected (player must be in environment_ready state)"
                        : std::string(err));
            }
            return OkReply("extend_resources", Json{
                {"accepted", true},
                {"state_name", PlayerStateName(battle.State())},
            });
        }
        if (cmd_name == "start_battle") {
            ClearStep();
            if (auto pos = req.OptionalBool("pause_on_start")) {
                pause_on_start = *pos;
            }
            const bool fast_opening = req.OptionalBool("fast_opening").value_or(false);
            const auto cfg_str = req.OptionalString("config").value_or(std::string{});
            std::filesystem::path cfg_path;
            if (!cfg_str.empty()) {
                cfg_path = PathFromUtf8(cfg_str);
                if (!cfg_path.is_absolute()) {
                    throw CommandFailure("invalid_request",
                                         "start_battle requires an absolute config path");
                }
            }
            if (!battle.Start(cfg_path, fast_opening)) {
                const auto err = battle.LastRequestError();
                throw CommandFailure("start_battle_failed",
                    err.empty()
                        ? "BattleStartup::Start rejected (player must be in environment_ready state)"
                        : std::string(err));
            }
            return OkReply("start_battle", Json{
                {"accepted", true},
                {"fast_opening", fast_opening},
                {"session", battle.SessionNumber()},
                {"state_name", PlayerStateName(battle.State())},
            });
        }
        if (cmd_name == "deploy") {
            std::optional<std::uint32_t> card_uid;
            if (auto val = req.OptionalUInt64("card_uid")) {
                if (*val > (std::numeric_limits<std::uint32_t>::max)()) {
                    throw CommandFailure("invalid_request", "card_uid out of uint32 range");
                }
                card_uid = static_cast<std::uint32_t>(*val);
            }
            auto char_id = req.OptionalString("char_id");
            const auto row = req.OptionalInt64("row");
            const auto col = req.OptionalInt64("col");
            const auto dir = req.RequiredString("direction");
            if (!row || !col ||
                *row < (std::numeric_limits<std::int32_t>::min)() ||
                *row > (std::numeric_limits<std::int32_t>::max)() ||
                *col < (std::numeric_limits<std::int32_t>::min)() ||
                *col > (std::numeric_limits<std::int32_t>::max)()) {
                throw CommandFailure("invalid_request", "deploy requires integer row and col");
            }
            return HandleDeploy(battle, runtime, card_uid, char_id,
                                static_cast<std::int32_t>(*row),
                                static_cast<std::int32_t>(*col), dir);
        }
        if (cmd_name == "skill") {
            std::optional<std::uint32_t> unit_uid;
            if (auto val = req.OptionalUInt64("unit_uid")) {
                if (*val > (std::numeric_limits<std::uint32_t>::max)()) {
                    throw CommandFailure("invalid_request", "unit_uid out of uint32 range");
                }
                unit_uid = static_cast<std::uint32_t>(*val);
            }
            return HandleSkill(battle, runtime, unit_uid, req.OptionalString("char_id"),
                               req.OptionalString("extra").value_or(std::string{}));
        }
        if (cmd_name == "withdraw") {
            std::optional<std::uint32_t> unit_uid;
            if (auto val = req.OptionalUInt64("unit_uid")) {
                if (*val > (std::numeric_limits<std::uint32_t>::max)()) {
                    throw CommandFailure("invalid_request", "unit_uid out of uint32 range");
                }
                unit_uid = static_cast<std::uint32_t>(*val);
            }
            return HandleWithdraw(battle, runtime, unit_uid, req.OptionalString("char_id"));
        }
        return ErrReply(cmd_name, "invalid_command", "Unknown command: " + cmd_name);
    } catch (const CommandFailure& err) {
        return ErrReply(cmd_name, err.code, err.what());
    } catch (const std::exception& err) {
        return ErrReply(cmd_name, "invalid_request", err.what());
    }
}

}  // namespace ark
