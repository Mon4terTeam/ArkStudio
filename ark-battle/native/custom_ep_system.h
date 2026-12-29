#pragma once

#include "battle_hooks.h"
#include "battle_types.h"
#include "il2cpp.h"

#include <nlohmann/json.hpp>

#include <array>
#include <cstdint>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <string_view>
#include <vector>

namespace ark::engine {

// Custom element registration specification (6th+ element types with element_id >= 100).
struct CustomElementDef {
    std::string key;
    std::int32_t element_id = 0;  // Assigned deterministically: 100, 101, ...
    float char_break_duration = 10.0f;
    float enemy_break_duration = 10.0f;
    std::vector<std::string> char_break_buffs;
    std::vector<std::string> enemy_break_buffs;
    double max_ep_override = 0.0;       // <= 0 follows entity.get_maxEp() (1000 normal/elite, 2000 boss)
    double char_break_damage = 0.0;     // Instant burst on ally char break
    double enemy_break_damage = 0.0;    // Instant burst on enemy break
    std::int32_t break_damage_type = 5; // Torappu.Battle.DamageType (default 5 = Element)
    bool healable = true;               // Whether vanilla TargetType.EP + ADD Element Healers heal this bar
    bool natural_recovery = true;  // Whether EP_RECOVERY_PER_SEC naturally recovers this bar
    bool respect_ep_resistance = true;
    bool has_ui_color = false;
    std::array<float, 4> ui_color{1.0f, 0.88f, 0.20f, 1.0f};
    bool has_ui_break_color = false;
    std::array<float, 4> ui_break_color{1.0f, 0.94f, 0.35f, 1.0f};
    std::string ui_icon_path;
};

// Pure-C++20 Independent Custom Element (100+) & Non-Competing Multi-Element EP System.
//
// Features:
//  1. 6th+ brand-new element types (`element_id >= 100`) routed through the real vanilla
//     `Modifier (TargetType.EP)` -> `Entity.ApplyModifier` -> `Entity.OnTakeEPDamage` pipeline
//     so `BattleUtil.CheckElementModifierValid`, `BattleFormula.CalculateElementDamage`
//     (EP_RESISTANCE + 5% floor), `isEPFreeAll`, `IsUnhurtableWithModifier`, vanilla
//     `Nodes.BlockElementDamage` shields, generic `Nodes.EpDamageScale`, vanilla Element Heals,
//     dynamic `MAX_EP` scaling, and `EP_RECOVERY_PER_SEC` all work natively without touching
//     `Entity.m_epArray[6]` or crashing `UIFollowEpSlider._elementDatas[5]`.
//  2. Opt-in non-competing multi-element EP bars (`setIndependentEpBars(true[, uid])`):
//     breaking one element zeros/locks ONLY that element's bar, allows concurrent multi-element
//     breaks (`FIRE` + `DARK` + custom `100+` simultaneously on the same target), ticks each
//     element's recovery timer independently, and patches official `Nodes.IsTargetInEPBreakRecovery`
//     & `Nodes.FilterEPBreakRecoveryType` to return true for every concurrently breaking element.
class CustomEpSystem final : public IBattleHookListener {
public:
    static constexpr std::int32_t kCustomElementIdBase = 100;

    static CustomEpSystem& Instance() noexcept;

    CustomEpSystem(const CustomEpSystem&) = delete;
    CustomEpSystem& operator=(const CustomEpSystem&) = delete;

    void Attach(BattleHookBus& bus);
    void Reset() noexcept;

    // Element registration & lookup (returns assigned element_id >= 100, or 0 on invalid key).
    std::int32_t RegisterElement(CustomElementDef def);
    std::int32_t ResolveElementId(std::string_view key_or_name) const noexcept;
    std::string ElementName(std::int32_t element_id) const;
    const CustomElementDef* FindElementDef(std::int32_t element_id) const noexcept;

    // Opt-in non-competing multi-element mode (default false = 100% vanilla behavior).
    void SetIndependentBarsGlobal(bool enabled) noexcept;
    void SetIndependentBarsForEntity(std::uint32_t entity_uid, bool enabled);
    bool IsIndependentBars(std::uint32_t entity_uid) const noexcept;

    // Native combat invocations routed through real Modifier + BattleHookBus.
    double DealElementDamage(il2cpp::Runtime& rt, il2cpp::Object* source, il2cpp::Object* target,
                             std::int32_t element_id, double raw_value,
                             std::optional<bool> apply_resistance_override = std::nullopt);
    double DealElementHeal(il2cpp::Runtime& rt, il2cpp::Object* source, il2cpp::Object* target,
                           double value, bool is_cont = false);
    bool ReduceBreakCooldown(il2cpp::Runtime& rt, il2cpp::Object* target, double delta_seconds);

    // State queries (read live vanilla m_epArray[1..5] + custom 100+ slots).
    bool IsElementBreaking(std::uint32_t entity_uid, std::int32_t element_id) const noexcept;
    bool IsAnyElementBreaking(std::uint32_t entity_uid) const noexcept;
    nlohmann::json BuildEntityEpStateJson(il2cpp::Runtime& rt, il2cpp::Object* entity) const;
    nlohmann::json SerializeTelemetryJson() const;

    // IBattleHookListener lifecycle & hook overrides
    void OnBattleReset(il2cpp::Runtime* /*rt*/) noexcept override { Reset(); }
    void OnEngineShutdown(il2cpp::Runtime* /*rt*/) noexcept override { Reset(); }
    void OnBeforeApplyModifier(ApplyModifierContext& ctx) override;
    void OnElementBreak(il2cpp::Object* ep_controller, std::int32_t element_type,
                        bool was_in_break_recovery) override;
    void OnEntityFinish(il2cpp::Object* entity, std::int32_t reason) override;
    bool OnOverrideDoApplyModifier(il2cpp::Object* entity, Modifier* mod, bool force,
                                   bool& out_applied) override;
    void OnAfterDoApplyModifier(il2cpp::Object* entity, Modifier* mod, bool force,
                                bool& in_out_applied) override;
    bool OnOverrideSetEpInternal(il2cpp::Object* entity, FP value, bool force,
                                 std::int32_t cur_type, bool& out_result) override;
    bool OnOverrideElementBreak(il2cpp::Object* ep_controller, std::int32_t element_type,
                                bool& out_was_in_break) override;
    bool OnOverrideEpControllerTick(il2cpp::Object* ep_controller, FP delta_time) override;
    void OnAfterEpControllerTick(il2cpp::Object* ep_controller, FP delta_time) override;
    bool OnOverrideEpReduceCooldown(il2cpp::Object* ep_controller, FP delta_seconds) override;
    void OnAfterEpReduceCooldown(il2cpp::Object* ep_controller, FP delta_seconds) override;
    void OnOverrideEpAbnormalFlagMask(il2cpp::Object* ep_controller,
                                      std::optional<std::int64_t>& out_mask) override;
    void OnAfterUpdateEpRecovery(il2cpp::Object* entity, FP delta_time) override;
    void OnAfterAttributeDirty(il2cpp::Object* entity, std::int32_t attr_type, FP old_value) override;
    bool OnOverrideIsTargetInEpBreakNode(il2cpp::Object* node, il2cpp::Object* bb,
                                         std::int32_t source_type, ContextSnapshot* snapshot,
                                         bool& out_result) override;
    bool OnOverrideFilterEpBreakTypeNode(il2cpp::Object* node, il2cpp::Object* bb,
                                         std::int32_t source_type, ContextSnapshot* snapshot,
                                         bool& out_result) override;
    void OnOverrideEntityMinEpRatio(il2cpp::Object* entity, FP base_ratio,
                                    std::optional<FP>& out_ratio) override;
    void OnOverrideEntityEpIsFull(il2cpp::Object* entity, bool base_value,
                                  std::optional<bool>& out_value) override;
    void OnOverrideEntityIsEpFreeAll(il2cpp::Object* entity, bool base_value,
                                     std::optional<bool>& out_value) override;
    void OnOverrideEntityIsInEpBreak(il2cpp::Object* entity, bool base_value,
                                     std::optional<bool>& out_value) override;
    bool OnOverrideCheckTargetEpIsFullNode(il2cpp::Object* node, il2cpp::Object* bb,
                                           std::int32_t source_type, ContextSnapshot* snapshot,
                                           bool& out_result) override;
    bool OnOverrideFilterByTargetEpRatioNode(il2cpp::Object* node, il2cpp::Object* bb,
                                             std::int32_t source_type, ContextSnapshot* snapshot,
                                             bool& out_result) override;
    void OnAfterFilterEpMinAscHpRatioAsc(il2cpp::Object* candidate, il2cpp::Object* source,
                                         FP* out_weight, FP* out_prior_weight,
                                         bool& in_out_result) override;
    void OnAfterFilterHpRatioAscEpMinAsc(il2cpp::Object* candidate, il2cpp::Object* source,
                                         FP* out_weight, FP* out_prior_weight,
                                         bool& in_out_result) override;
    void OnAfterFilterPreferNotInEpBreak(il2cpp::Object* candidate, il2cpp::Object* source,
                                         FP* out_weight, FP* out_prior_weight,
                                         bool& in_out_result) override;
    void OnAfterFilterPreferInEpBreakAndMinEp(il2cpp::Object* candidate, il2cpp::Object* source,
                                              FP* out_weight, FP* out_prior_weight,
                                              bool& in_out_result) override;
    bool OnOverrideFilterIsInEpBreakValidator(il2cpp::Object* validator, il2cpp::Object* target,
                                              bool& out_result) override;
    void OnOverrideHudEpSliderNeedToShow(il2cpp::Object* slider, bool base_value,
                                         std::optional<bool>& out_value) override;
    bool OnOverrideHudEpSliderUpdatePlugin(il2cpp::Object* slider) override;

private:
    CustomEpSystem() = default;

    struct VanillaBreakSlot {
        bool in_recovery = false;
        double total = 0.0;
        double elapsed = 0.0;
        std::uint64_t break_seq = 0;
        std::int32_t break_count = 0;
        std::vector<std::uint32_t> buff_uids;
    };

    struct CustomEpSlot {
        bool initialized = false;
        double remaining = 0.0;
        double max_ep = 1000.0;
        bool in_recovery = false;
        double total = 0.0;
        double elapsed = 0.0;
        double recover_accum = 0.0;
        std::uint64_t break_seq = 0;
        std::int32_t break_count = 0;
        double total_damage_taken = 0.0;
        double total_healed = 0.0;
        bool pending_hit_anim = false;
        bool pending_break_anim = false;
        std::vector<std::uint32_t> buff_uids;
    };

    struct EntityEpState {
        std::string entity_id;
        bool vanilla_synced_custom_bars = false;
        std::array<VanillaBreakSlot, 6> vanilla_breaks{};  // 1..5
        std::map<std::int32_t, CustomEpSlot> custom_bars;  // >= 100
    };

    void UpdateBusActiveFlag() noexcept;
    void RecordError(std::string_view tag, std::string_view msg);

    bool IsAnyCustomElementBreaking(std::uint32_t entity_uid) const noexcept;
    bool IsVanillaBreakingRaw(il2cpp::Runtime& rt, il2cpp::Object* entity) const;
    std::optional<double> ComputeMinCustomEpRatio(il2cpp::Runtime& rt, il2cpp::Object* entity,
                                                  std::uint32_t uid, bool healable_only,
                                                  bool skip_in_recovery) const;
    bool AreCustomBarsFull(il2cpp::Runtime& rt, il2cpp::Object* entity,
                           std::uint32_t uid) const;
    void WriteAllVanillaEpSlotsDirectly(il2cpp::Runtime& rt, il2cpp::Object* entity,
                                        double value);
    void SyncOtherBarsDuringCustomBreak(il2cpp::Runtime& rt, il2cpp::Object* entity,
                                        std::uint32_t uid, std::int32_t breaking_elem_id,
                                        double progress_0_to_1);
    void SyncCustomBarsWithVanillaRecovery(il2cpp::Runtime& rt, il2cpp::Object* ep_controller,
                                           il2cpp::Object* owner, std::uint32_t uid);
    void PatchEpHealFilter(il2cpp::Object* candidate, FP* ep_weight_ptr, FP hp_ratio,
                           bool& in_out_result);

    CustomEpSlot& EnsureCustomSlot(il2cpp::Runtime& rt, il2cpp::Object* entity, std::uint32_t uid,
                                   const CustomElementDef& def);
    void TriggerCustomBreak(il2cpp::Runtime& rt, il2cpp::Object* entity, il2cpp::Object* source,
                            std::uint32_t uid, const CustomElementDef& def);
    void TickCustomBars(il2cpp::Runtime& rt, il2cpp::Object* entity, std::uint32_t uid,
                        double dt_scaled);
    void SyncPrimaryVanillaController(il2cpp::Runtime& rt, il2cpp::Object* ep_controller,
                                      const EntityEpState& state) const;
    void FinishVanillaBreakSlot(il2cpp::Runtime& rt, il2cpp::Object* ep_controller,
                                il2cpp::Object* owner, EntityEpState& state,
                                std::int32_t elem_id, double max_ep);
    void SubtractBuffRemainingTimes(il2cpp::Runtime& rt, il2cpp::Object* owner,
                                    std::vector<std::uint32_t>& buff_uids, FP delta_fp);
    bool IsEntityAllyChar(il2cpp::Runtime& rt, il2cpp::Object* entity) const;
    double ReadEntityMaxEp(il2cpp::Runtime& rt, il2cpp::Object* entity) const;
    double ReadEntityBreakRecoverSpeed(il2cpp::Runtime& rt, il2cpp::Object* entity) const;
    double ReadEntityEpRecoveryPerSec(il2cpp::Runtime& rt, il2cpp::Object* entity) const;
    bool IsEntityEpFreeAll(il2cpp::Runtime& rt, il2cpp::Object* entity) const;
    void SeedExistingVanillaBreakIfNeeded(il2cpp::Runtime& rt, il2cpp::Object* ep_controller,
                                          EntityEpState& state);
    std::int32_t PickDisplayCustomElement(il2cpp::Runtime& rt, il2cpp::Object* owner,
                                          std::uint32_t uid) const;
    bool EnsureSliderElementDatas(il2cpp::Runtime& rt, il2cpp::Object* slider,
                                  std::int32_t elem_id, const CustomElementDef& def);
    il2cpp::Object* LoadCustomElementSprite(il2cpp::Runtime& rt, const CustomElementDef& def);

    BattleHookBus* bus_ = nullptr;
    bool independent_bars_global_ = false;
    std::set<std::uint32_t> independent_entities_;
    std::set<std::uint32_t> non_independent_entities_;  // Explicit per-entity false override

    std::int32_t next_element_id_ = kCustomElementIdBase;
    std::map<std::int32_t, CustomElementDef> defs_by_id_;
    std::map<std::string, std::int32_t> key_to_id_;
    std::map<std::int32_t, std::set<std::int32_t>> slider_seeded_elems_;

    std::map<std::uint32_t, EntityEpState> entities_;
    std::uint64_t break_seq_counter_ = 0;
    std::uint64_t total_custom_breaks_ = 0;
    std::uint64_t total_concurrent_vanilla_breaks_ = 0;
    std::uint64_t action_node_queries_ = 0;
    std::uint64_t on_before_try_set_ep_zero_calls_ = 0;
    std::uint64_t filter_ep_heal_overrides_ = 0;
    std::uint64_t validator_queries_ = 0;
    std::vector<std::string> errors_;
};

}  // namespace ark::engine
