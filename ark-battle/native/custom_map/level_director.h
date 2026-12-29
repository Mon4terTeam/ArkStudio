#pragma once

#include "camera_component.h"
#include "map_config.h"
#include "map_lighting.h"
#include "tile_mutator.h"
#include "../il2cpp.h"

#include <array>
#include <cstdint>
#include <map>
#include <string>
#include <unordered_map>
#include <vector>

#include <nlohmann/json.hpp>

namespace ark::engine::custom_map {

struct DirectorTelemetry {
    std::int32_t rules_total = 0;
    std::int32_t rules_fired = 0;
    std::int32_t actions_executed = 0;
    std::int32_t camera_moves = 0;
    std::int32_t camera_shakes = 0;
    std::int32_t units_cleared = 0;
    std::int32_t branch_triggers = 0;
    std::int32_t waves_skipped = 0;
    std::int32_t route_redirects = 0;
    std::int32_t predefined_actions = 0;
    std::int32_t audio_switches = 0;
    std::int32_t lighting_updates = 0;
    std::int32_t events_emitted = 0;
    std::vector<std::string> fired_rule_ids;
};

// Pure-C++20 deterministic 30Hz declarative LevelDirector (zero JSON parsing or stringly-typed
// dispatch in OnBattleTick; runs strictly off BattleController.get_fixedFrameCnt() / 30Hz).
class LevelDirector final {
public:
    LevelDirector() = default;
    ~LevelDirector() = default;

    void Reset(il2cpp::Runtime* rt = nullptr) noexcept;

    void Initialize(const CustomMapConfig& cfg,
                    TileMutator* mutator,
                    il2cpp::ScopedUnityObject* root_go,
                    il2cpp::ScopedUnityObject* heightmap,
                    LightingApplyResult* lighting_res,
                    CameraComponentStats* camera_stats);

    bool Active() const noexcept { return active_; }

    // Deterministic 30Hz lifecycle hooks (forwarded from CustomMapSystem).
    void OnBattleTick(il2cpp::Runtime& rt, il2cpp::Object* bc);
    void OnEntityFinish(il2cpp::Runtime& rt, il2cpp::Object* entity, std::int32_t finish_reason);
    void OnEnemyBorn(il2cpp::Runtime& rt, il2cpp::Object* enemy);
    void OnCharacterBorn(il2cpp::Runtime& rt, il2cpp::Object* character);

    nlohmann::json SerializeTelemetryJson() const;

private:
    struct RuleState {
        bool fired = false;
        std::int32_t fire_count = 0;
        double next_periodic_time = 0.0;
        bool hp_below_triggered = false;
        std::int32_t observed_deaths = 0;
    };

    struct PendingAction {
        std::uint64_t due_frame = 0;
        std::uint64_t seq = 0;
        std::size_t rule_index = 0;
        std::size_t action_index = 0;
    };

    struct LightingLerp {
        bool active = false;
        float elapsed = 0.0f;
        float duration = 0.0f;
        bool has_exposure = false;
        float start_exposure = 1.0f;
        float target_exposure = 1.0f;
        bool has_dir_color = false;
        std::array<float, 3> start_dir_color{1.0f, 1.0f, 1.0f};
        std::array<float, 3> target_dir_color{1.0f, 1.0f, 1.0f};
        bool has_dir_intensity = false;
        float start_dir_intensity = 1.2f;
        float target_dir_intensity = 1.2f;
        bool has_ambient_scale = false;
        float start_ambient_scale = 1.0f;
        float target_ambient_scale = 1.0f;
    };

    bool EvaluateConditions(const DirectorRuleSpec& rule) const noexcept;
    void TriggerRule(il2cpp::Runtime& rt,
                     il2cpp::Object* bc,
                     std::size_t rule_idx,
                     int recursion_depth);
    void ExecuteAction(il2cpp::Runtime& rt,
                       il2cpp::Object* bc,
                       const DirectorActionSpec& act,
                       int recursion_depth);
    void EmitCustomEvent(il2cpp::Runtime& rt,
                         il2cpp::Object* bc,
                         const std::string& event_name,
                         int recursion_depth);
    void OnVarChanged(il2cpp::Runtime& rt,
                      il2cpp::Object* bc,
                      const std::string& key,
                      double new_val,
                      int recursion_depth);
    void TickLightingLerp(il2cpp::Runtime& rt, float dt);

    struct WatchedUnit {
        il2cpp::ScopedRoot root;
        std::string id;
        std::int32_t last_mode = 0;
    };
    bool MatchesAnyUnitWatchRule(std::string_view unit_id) const noexcept;
    void TrackUnitIfWatched(il2cpp::Runtime& rt, il2cpp::Object* unit);

    static constexpr double kFixedDt = 1.0 / 30.0;

    bool active_ = false;
    bool battle_started_ = false;
    bool watched_units_seeded_ = false;
    std::uint64_t tick_frame_ = 0;
    std::uint64_t next_seq_ = 1;
    std::int32_t last_spawned_waves_ = 0;
    std::int32_t last_wave_enemy_count_ = 0;
    bool wave_had_enemies_ = false;

    const CustomMapConfig* cfg_ = nullptr;
    TileMutator* mutator_ = nullptr;
    il2cpp::ScopedUnityObject* root_go_ = nullptr;
    il2cpp::ScopedUnityObject* heightmap_ = nullptr;
    LightingApplyResult* lighting_res_ = nullptr;
    CameraComponentStats* camera_stats_ = nullptr;

    std::map<std::string, double> vars_;
    std::vector<RuleState> rule_states_;
    std::vector<PendingAction> pending_actions_;
    std::unordered_map<std::uint32_t, WatchedUnit> watched_units_;

    float cur_exposure_ = 1.0f;
    std::array<float, 3> cur_dir_color_{1.0f, 1.0f, 1.0f};
    float cur_dir_intensity_ = 1.2f;
    float cur_ambient_scale_ = 1.0f;
    LightingLerp lighting_lerp_;

    DirectorTelemetry telemetry_;
};

}  // namespace ark::engine::custom_map
