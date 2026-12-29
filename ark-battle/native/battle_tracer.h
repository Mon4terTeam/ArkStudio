#pragma once

#include "battle_hooks.h"
#include "il2cpp.h"

#include <nlohmann/json.hpp>

#include <cstddef>
#include <cstdint>
#include <deque>
#include <string>
#include <string_view>
#include <unordered_set>
#include <vector>

namespace ark::engine {

struct TraceKinds {
    bool damage = true;
    bool heal = true;
    bool ep_damage = true;
    bool ep_heal = true;
    bool sp = false;
    bool cancelled = true;
    bool skipped = true;
    bool hp_recovery = true;
    bool ep_break = true;
    bool buff = true;
    bool skill = true;
};

struct EntityRef {
    bool valid = false;
    std::uint32_t uid = 0;
    std::string id;
};

struct TraceEvent {
    std::uint64_t seq = 0;
    std::int32_t frame = 0;
    double elapsed = 0.0;
    std::uint32_t depth = 0;  // Reentrancy depth (0=outer, >=1=synchronous nested re-entrant call!)
    std::string kind;

    // ApplyModifier fields
    bool has_modifier = false;
    bool applied = false;
    std::string target_type;
    std::string pre_delta_type;
    bool is_skipped_event = false;
    EntityRef source;
    EntityRef source_owner;
    EntityRef target;
    std::string damage_type;
    std::string element_type;
    std::string apply_way;
    std::string attack_type;
    double origin_atk = 0.0;
    double origin_value = 0.0;
    double value = 0.0;
    double final_delta = 0.0;
    double real_delta = 0.0;
    double extra_data = 0.0;
    std::int32_t shared_flag_mask = 0;
    bool ignore_for_sp = false;
    bool is_cancelled = false;
    std::string cancel_reason;
    double target_hp_before = 0.0;
    double target_hp_after = 0.0;
    double target_es_before = 0.0;
    double target_es_after = 0.0;

    // hp_recovery
    double delta = 0.0;

    // ep_break
    bool is_in_break_recovery = false;
    double recover_total = 0.0;

    // buff_start / buff_end
    std::uint32_t buff_uid = 0;
    std::string buff_key;
    std::string buff_template_key;
    EntityRef owner;
    double life_time = -1.0;
    std::int32_t stack_cnt = 0;

    // skill_start / skill_end
    std::string skill_id;
    double sp = 0.0;
};

struct FrameCharRow {
    std::uint32_t uid = 0;
    double hp = 0.0;
    double es = 0.0;
    double sp = 0.0;
    double x = 0.0;
    double y = 0.0;
    std::int32_t state_id = 0;
    std::int32_t in_skill = 0;
    std::int32_t ammo = -1;
    std::int32_t buff_cnt = 0;
    double buff_rem_sum = 0.0;
};

struct FrameEnemyRow {
    std::uint32_t uid = 0;
    double hp = 0.0;
    double es = 0.0;
    double x = 0.0;
    double y = 0.0;
    double vx = 0.0;
    double vy = 0.0;
    std::int32_t state_id = 0;
    std::int32_t alive = 0;
    std::string finish_reason;
    std::int32_t buff_cnt = 0;
    double buff_rem_sum = 0.0;
};

struct FrameSnapshotRow {
    std::int32_t frame = 0;
    double elapsed = 0.0;
    std::int32_t dp = 0;
    std::int32_t lp = 0;
    std::vector<FrameCharRow> chars;
    std::vector<FrameEnemyRow> enemies;
};

// Pure-C++ battle event tracer (captures nested re-entrant ApplyModifier calls!),
// deterministic per-frame state recorder, and native god-mode guard.
class BattleTracer final : public IBattleHookListener {
public:
    static BattleTracer& Instance() noexcept;

    void Attach(BattleHookBus& bus);
    void ResetForNewBattle() noexcept;

    // Event tracing API
    void SetTrace(bool enabled, const TraceKinds* kinds = nullptr);
    bool TraceEnabled() const noexcept { return trace_enabled_; }
    const TraceKinds& Kinds() const noexcept { return kinds_; }
    void ClearTrace() noexcept { events_.clear(); }
    std::uint64_t LatestSeq() const noexcept { return seq_; }
    std::size_t BufferedEventCount() const noexcept { return events_.size(); }
    nlohmann::json SerializeTraceJson(std::uint64_t after_seq, std::string_view kind_filter,
                                      std::size_t limit) const;

    // Frame recorder API
    void SetFrameRecorder(bool enabled, bool clear);
    bool FrameRecorderEnabled() const noexcept { return frame_rec_enabled_; }
    std::size_t BufferedFrameCount() const noexcept { return frames_.size(); }
    nlohmann::json SerializeFrameLogJson(std::int64_t after_frame, std::size_t limit) const;

    // Native God Mode API (clamps SetHpInternal >= 1 & tops up HP after ApplyModifier)
    void SetGodMode(std::uint32_t uid, bool enabled);
    bool IsGodMode(std::uint32_t uid) const noexcept;
    void ClearGodMode() noexcept;

    // IBattleHookListener lifecycle & hook overrides
    void OnBattleReset(il2cpp::Runtime* /*rt*/) noexcept override { ResetForNewBattle(); }
    void OnEngineShutdown(il2cpp::Runtime* /*rt*/) noexcept override { ResetForNewBattle(); }
    void OnBeforeSetHp(il2cpp::Object* entity, FP& value, bool force, bool no_source,
                       bool skip_reborn, std::uint32_t depth) override;
    void OnAfterApplyModifier(const ApplyModifierContext& ctx) override;
    void OnHpRecovery(il2cpp::Object* entity, double hp_before, double hp_after) override;
    void OnElementBreak(il2cpp::Object* ep_controller, std::int32_t element_type,
                        bool was_in_break_recovery) override;
    void OnBuffStart(il2cpp::Object* buff) override;
    void OnBuffFinish(il2cpp::Object* buff, bool immediately) override;
    void OnSkillStart(il2cpp::Object* skill) override;
    void OnSkillEnd(il2cpp::Object* skill) override;
    void OnBattleTick(il2cpp::Object* controller) override;

private:
    BattleTracer() = default;

    void RefreshBusTraceFlag() noexcept;
    void PushEvent(TraceEvent ev);
    std::int32_t CurrentFrame() const;
    double CurrentElapsed() const;
    EntityRef SummarizeEntity(il2cpp::Object* ent) const;
    EntityRef SummarizeHost(il2cpp::Object* ent) const;
    void RecordFrameSnapshot(il2cpp::Object* controller);

    static constexpr std::size_t kMaxEvents = 16384;
    static constexpr std::size_t kMaxFrames = 8192;

    BattleHookBus* bus_ = nullptr;
    bool trace_enabled_ = false;
    TraceKinds kinds_{};
    std::uint64_t seq_ = 0;
    std::deque<TraceEvent> events_;

    bool frame_rec_enabled_ = false;
    std::deque<FrameSnapshotRow> frames_;

    std::unordered_set<std::uint32_t> god_uids_;
};

}  // namespace ark::engine
