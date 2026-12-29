#pragma once

#include "battle_hooks.h"
#include "custom_manifest.h"
#include "il2cpp.h"

#include <nlohmann/json.hpp>

#include <cstdint>
#include <functional>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace ark::engine {

// Generic Pure-C++20 Custom Stage Mechanics & Environment Controller (`CustomStageSystem`).
//
// Strictly framework-only (zero example-specific logic):
//   1. `StageZone`: fixed-tile or unit-bound spatial regions with O(1) tile->zones lookup,
//      discrete enter/exit tracking, optional native `zone_buffs` attach/detach, and optional
//      native `tile_rewrite` / automatic `Tile.RestoreOptions` lifecycle.
//   2. `StageLink`: directed (`A -> B`) or bidirectional (`A <-> B`) spatial topology graph
//      between zones (supports multiple concurrent pairs, fan-out, fan-in, metadata params,
//      and automatic link cleanup when an endpoint zone is removed).
//   3. `StageTimerQueue`: 30Hz deterministic delayed event scheduler keyed by `(due_frame, seq)`,
//      supporting group-based cancellation (`CancelScheduledByGroup`) and automatic visual
//      `inFlight[]` projection for Windows Unity rendering.
//   4. `StageMeter`: reusable global numeric stage gauges with discrete threshold/overflow/end
//      transitions.
//   5. `SerializeSnapshotJson()`: pure-data `custom_snapshot.stage` contract (`schema_version: 1`)
//      consumed directly by Windows rendering/HUD/map-editor layers with zero logic coupling.
struct StageScheduledVisualHint {
    std::string from_zone;
    std::string to_zone;
    std::string kind;
    std::string side;
    nlohmann::json meta = nlohmann::json::object();
};

class CustomStageSystem final : public IBattleHookListener {
public:
    using ScheduledVisualHint = StageScheduledVisualHint;

    struct ScheduledEvent {
        std::uint64_t seq = 0;
        std::int32_t created_frame = 0;
        std::int32_t due_frame = 0;
        std::string tag;
        std::string group_key;
        nlohmann::json payload = nlohmann::json::object();
        ScheduledVisualHint visual{};
    };

    struct MeterChangeInfo {
        std::string meter_id;
        std::string reason;     // "threshold" | "max_reached" | "active_end" | "changed"
        std::string direction;  // "up" | "down" | ""
        double old_value = 0.0;
        double new_value = 0.0;
        double threshold = 0.0;
        bool active = false;
        std::int32_t remaining_frames = 0;
    };

    struct EventCallbacks {
        std::function<void(const ScheduledEvent&)> on_timer;
        std::function<void(std::string_view zone_id, std::uint32_t unit_uid)> on_zone_enter;
        std::function<void(std::string_view zone_id, std::uint32_t unit_uid)> on_zone_exit;
        std::function<void(std::string_view link_id, std::string_view from_zone,
                           std::string_view to_zone, std::string_view reason)> on_link_broken;
        std::function<void(const MeterChangeInfo&)> on_meter_change;
    };

    static CustomStageSystem& Instance() noexcept;

    CustomStageSystem(const CustomStageSystem&) = delete;
    CustomStageSystem& operator=(const CustomStageSystem&) = delete;

    void Attach(BattleHookBus& bus);
    void SetCallbacks(EventCallbacks callbacks);
    void PrepareForBattle(il2cpp::Runtime& runtime, const StageMechanicsDef& def);
    void Reset() noexcept;

    bool Active() const noexcept { return active_; }
    std::int32_t CurrentFrame() const noexcept { return cur_frame_; }

    // --- Zones ---
    bool CreateOrUpdateZone(StageZoneDef def);
    bool RemoveZone(std::string_view zone_id, std::string_view reason = "removed");
    bool SetZoneActive(std::string_view zone_id, bool active);
    std::vector<std::string> GetZonesAt(std::int32_t row, std::int32_t col,
                                        bool active_only = true) const;
    std::vector<il2cpp::Object*> CollectUnitsInZone(std::string_view zone_id,
                                                    std::int32_t side_mask = 7,
                                                    std::int32_t motion_mask = 3) const;
    nlohmann::json BuildZoneJson(std::string_view zone_id) const;

    // --- Links ---
    bool CreateOrUpdateLink(StageLinkDef def);
    bool RemoveLink(std::string_view link_id, std::string_view reason = "removed");
    nlohmann::json BuildLinksJson(std::string_view from_zone_filter = {},
                                  bool active_only = true) const;

    // --- 30Hz Deterministic Timer Queue ---
    std::uint64_t Schedule(std::int32_t delay_frames, std::string tag, nlohmann::json payload,
                           std::string group_key = {}, ScheduledVisualHint visual = {});
    std::int32_t CancelScheduledBySeq(std::uint64_t seq);
    std::int32_t CancelScheduledByGroup(std::string_view group_key);
    std::size_t PendingScheduledCount() const noexcept { return schedule_queue_.size(); }

    // --- Global Stage Meters ---
    bool CreateOrUpdateMeter(StageMeterDef def);
    std::optional<double> SetMeterValue(std::string_view meter_id, double value);
    std::optional<double> AddMeterValue(std::string_view meter_id, double delta);
    nlohmann::json BuildMeterJson(std::string_view meter_id) const;

    // --- Visual / Telemetry Events for Windows Rendering Contract ---
    void EmitEvent(nlohmann::json ev);

    // Pure-data Windows rendering & HUD snapshot contract (`custom_snapshot.stage`).
    nlohmann::json SerializeSnapshotJson() const;

    // IBattleHookListener lifecycle & hook overrides
    void OnBattleReset(il2cpp::Runtime* /*rt*/) noexcept override { Reset(); }
    void OnEngineShutdown(il2cpp::Runtime* /*rt*/) noexcept override { Reset(); }
    void OnBattleTick(il2cpp::Object* controller) override;
    void OnCharacterBorn(il2cpp::Object* character) override;
    void OnEnemyBorn(il2cpp::Object* enemy) override;
    void OnEntityFinish(il2cpp::Object* entity, std::int32_t reason) override;

private:
    CustomStageSystem() = default;

    struct ZoneRuntime {
        StageZoneDef def;
        std::pair<std::int32_t, std::int32_t> resolved_center{0, 0};
        bool has_center = false;
        std::set<std::pair<std::int32_t, std::int32_t>> resolved_tiles;
        std::set<std::uint32_t> members;  // All live unit UIDs currently inside this zone
        // Buffs currently attached by each `zone_buffs[i]` entry: buff_rule_idx -> set<uid>
        std::map<std::size_t, std::set<std::uint32_t>> buff_members;
        bool tile_rewrite_applied = false;
        std::set<std::pair<std::int32_t, std::int32_t>> rewritten_tiles;
    };

    struct LinkRuntime {
        StageLinkDef def;
    };

    struct MeterRuntime {
        StageMeterDef def;
        double value = 0.0;
        bool active = false;
        std::int32_t active_remaining_frames = 0;
        std::vector<double> sorted_thresholds;
    };

    void RecordError(std::string_view tag, std::string_view msg);
    void RecomputeZoneTiles(ZoneRuntime& z, il2cpp::Object* controller);
    void RebuildTileIndex();
    void ApplyZoneTileRewrite(ZoneRuntime& z, il2cpp::Object* controller);
    void RestoreZoneTileRewrite(ZoneRuntime& z, il2cpp::Object* controller);
    void DetachZoneBuffs(ZoneRuntime& z, il2cpp::Object* controller);
    void SyncZoneMembers(ZoneRuntime& z, il2cpp::Object* controller, bool emit_events);
    void SyncZoneMembersFromUnits(ZoneRuntime& z, il2cpp::Object* controller,
                                  const std::map<std::uint32_t, il2cpp::Object*>& current_map,
                                  bool emit_events);
    void TickZones(il2cpp::Object* controller);
    void TickMeters();
    void TickSchedule();
    void BreakLinksForZone(std::string_view zone_id, std::string_view reason);

    il2cpp::Object* GetBattleController() const;
    il2cpp::Object* FindAliveEntityByUid(il2cpp::Object* controller, std::uint32_t uid) const;
    bool IsStackingBuff(std::string_view buff_key) const;
    void ApplyTileRewriteToTile(il2cpp::Object* tile, const StageTileRewriteDef& rw);
    bool AddBuffDirect(il2cpp::Object* target, std::string_view buff_key, il2cpp::Object* source);
    void RemoveBuffDirect(il2cpp::Object* target, std::string_view buff_key, bool dec_stack);
    void AcquireZoneBuff(il2cpp::Object* controller, il2cpp::Object* target, std::uint32_t uid,
                         const StageZoneBuffDef& rule);
    void ReleaseZoneBuff(il2cpp::Object* controller, std::uint32_t uid,
                         const StageZoneBuffDef& rule);
    bool UnitMatchesZoneBuffFilter(il2cpp::Object* unit, const StageZoneBuffDef& rule) const;

    BattleHookBus* bus_ = nullptr;
    il2cpp::Runtime* runtime_ = nullptr;
    EventCallbacks callbacks_{};

    bool active_ = false;
    bool initial_applied_ = false;
    bool unit_topology_dirty_ = false;
    std::int32_t cur_frame_ = 0;
    std::uint64_t next_seq_ = 0;

    std::map<std::string, ZoneRuntime, std::less<>> zones_;
    std::map<std::pair<std::int32_t, std::int32_t>, std::vector<std::string>> tile_to_zones_;
    std::map<std::pair<std::uint32_t, std::string>, std::int32_t> zone_buff_refcounts_;
    std::map<std::string, LinkRuntime, std::less<>> links_;
    std::map<std::pair<std::int32_t, std::uint64_t>, ScheduledEvent> schedule_queue_;
    std::map<std::string, MeterRuntime, std::less<>> meters_;

    std::vector<nlohmann::json> events_;
    std::vector<std::string> errors_;
};

}  // namespace ark::engine
