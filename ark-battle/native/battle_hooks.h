#pragma once

#include "battle_types.h"
#include "il2cpp.h"
#include "native_bindings.h"

#include <cstdint>
#include <functional>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace ark::engine {

// Listener priority bands (lower executes first).
inline constexpr int kPriorityInjector = 50;
inline constexpr int kPriorityEpSystem = 75;
inline constexpr int kPriorityMap = 90;
inline constexpr int kPriorityRuntime = 100;
inline constexpr int kPriorityStage = 120;
inline constexpr int kPriorityScript = 150;
inline constexpr int kPriorityGodMode = 200;
inline constexpr int kPriorityTracer = 300;

struct ApplyModifierContext {
    il2cpp::Object* target = nullptr;
    Modifier* modifier = nullptr;
    bool force = false;
    bool applied = false;
    std::uint32_t depth = 0;
    std::int32_t pre_delta_type = 0;
    double target_hp_before = 0.0;
    double target_es_before = 0.0;
};

struct AbilitySpellStartContext {
    il2cpp::Object* ability = nullptr;
    bool cancelled = false;
    std::int32_t finish_reason = 4;  // Torappu.Battle.Ability.FinishReason.PALSY
    bool reset_cd = false;           // Matches vanilla AbilityStandard.OnSpellStart & Enemy.OnTriggerPalsy
    std::uint32_t depth = 0;
};

// Pure-C++ multi-listener interface for all MinHook battle interception points.
// All callbacks execute on the Unity main thread inside a C++ exception guard.
class IBattleHookListener {
public:
    virtual ~IBattleHookListener() = default;

    // Lifecycle hooks invoked by BattleHookBus in reverse priority order.
    virtual void OnBattleReset(il2cpp::Runtime* /*rt*/) noexcept {}
    virtual void OnEngineShutdown(il2cpp::Runtime* /*rt*/) noexcept {}

    virtual void OnBeforeApplyModifier(ApplyModifierContext& /*ctx*/) {}
    virtual void OnAfterApplyModifier(const ApplyModifierContext& /*ctx*/) {}
    virtual void OnAfterCalculateDamage(il2cpp::Object* /*source*/, il2cpp::Object* /*target*/,
                                        AttackInfo* /*info*/) {}
    virtual void OnBeforeSetHp(il2cpp::Object* /*entity*/, FP& /*value*/, bool /*force*/,
                               bool /*no_source*/, bool /*skip_reborn*/, std::uint32_t /*depth*/) {}
    virtual void OnQueryMaxEs(il2cpp::Object* /*entity*/, std::optional<FP>& /*override_value*/) {}
    virtual void OnHpRecovery(il2cpp::Object* /*entity*/, double /*hp_before*/, double /*hp_after*/) {}
    virtual void OnElementBreak(il2cpp::Object* /*ep_controller*/, std::int32_t /*element_type*/,
                                bool /*was_in_break_recovery*/) {}
    virtual void OnElementBreakEnd(il2cpp::Object* /*ep_controller*/, std::int32_t /*element_type*/) {}
    virtual void OnCharacterBorn(il2cpp::Object* /*character*/) {}
    virtual void OnEnemyBorn(il2cpp::Object* /*enemy*/) {}
    virtual void OnSkillStart(il2cpp::Object* /*skill*/) {}
    virtual void OnSkillEnd(il2cpp::Object* /*skill*/) {}
    virtual void OnBuffStart(il2cpp::Object* /*buff*/) {}
    virtual void OnBuffFinish(il2cpp::Object* /*buff*/, bool /*immediately*/) {}
    virtual void OnBattleTick(il2cpp::Object* /*controller*/) {}

    // Key/asset/DB routing hooks (return non-null / true to override).
    virtual std::optional<std::string> OnResolveEnemyPrefabKey(std::string_view /*enemy_key*/) {
        return std::nullopt;
    }
    virtual std::optional<std::string> OnResolveSkinKey(std::string_view /*key*/) {
        return std::nullopt;
    }
    virtual void OnPostCreateSkin(std::string_view /*unit_id*/, il2cpp::Object* /*animator*/) {}
    virtual bool OnTryGetBuffTemplate(std::string_view /*template_key*/, il2cpp::Object** /*out_template*/) {
        return false;
    }
    virtual bool OnTryGetEnemyData(std::string_view /*enemy_id*/, std::int32_t /*level*/,
                                   il2cpp::Object** /*out_enemy_data*/) {
        return false;
    }
    virtual bool OnLuaNodeExecute(std::string_view /*action_name*/, il2cpp::Object* /*blackboard*/,
                                  std::int32_t /*source_type*/, ContextSnapshot* /*snapshot*/,
                                  bool& /*handled*/) {
        return true;
    }

    // Zero-[Hotfix] native C++ engine overrides (impossible via XLua hotfix_ex!).
    virtual void OnOverrideAttributeValue(il2cpp::Object* /*attributes*/, std::int32_t /*attr_type*/,
                                          FP /*base_value*/, std::optional<FP>& /*out_value*/) {}
    virtual void OnOverrideBlockRadius(il2cpp::Object* /*block_mgr*/, il2cpp::Object* /*blocker*/,
                                       float /*base_radius*/, std::optional<float>& /*out_radius*/) {}
    virtual void OnOverrideMotionModeBlockable(il2cpp::Object* /*enemy*/, il2cpp::Object* /*blocker*/,
                                               std::optional<bool>& /*out_blockable*/) {}

    // Entity death/withdraw + Projectile / Alchemical Unit lifecycle hooks.
    virtual void OnEntityFinish(il2cpp::Object* /*entity*/, std::int32_t /*reason*/) {}
    virtual void OnProjectileBorn(il2cpp::Object* /*projectile*/) {}
    virtual bool OnBeforeProjectileDealHitTarget(il2cpp::Object* /*projectile*/, il2cpp::Object* /*target*/) {
        return false;
    }
    virtual void OnProjectileHitTarget(il2cpp::Object* /*projectile*/, il2cpp::Object* /*target*/) {}
    virtual void OnProjectileStop(il2cpp::Object* /*projectile*/) {}
    virtual void OnProjectileAuraEnter(il2cpp::Object* /*ability*/, il2cpp::Object* /*projectile*/) {}
    virtual void OnProjectileAuraExit(il2cpp::Object* /*ability*/, il2cpp::Object* /*projectile*/) {}

    // Tile overlay deployment hooks (enables PvZ-style Pumpkin armor stacking on occupied ally tiles!).
    virtual void OnOverrideTileBuildable(il2cpp::Object* /*tile*/, il2cpp::Object* /*char_data*/,
                                         bool /*spawn_manually*/, std::optional<bool>& /*out_buildable*/) {}
    virtual void OnOverrideBuildConditionCanBuildOrOverlap(il2cpp::Object* /*tile*/, il2cpp::Object* /*source_data*/,
                                                           bool /*spawn_manually*/,
                                                           std::optional<bool>& /*out_buildable*/) {}
    virtual void OnOverrideCardBuildable(il2cpp::Object* /*card*/, il2cpp::Object* /*tile*/,
                                         bool /*strict*/, bool /*ignore_adv*/, bool /*ignore_cost*/,
                                         std::optional<bool>& /*out_buildable*/) {}
    virtual void OnOverrideTileVerifyOverlap(il2cpp::Object* /*tile*/, bool /*spawn_manually*/,
                                             std::optional<bool>& /*out_overlap*/) {}
    virtual void OnBeforeTileLocateCharacter(il2cpp::Object* /*tile*/, il2cpp::Object* /*character*/,
                                             bool& /*force_enable_overlap*/) {}
    // TokenCard / TrapCard prefab initialization hook (overrides BuildCondition, deploy slot occupancy, stack limits).
    virtual void OnTokenCardFetchDataFromPrefab(il2cpp::Object* /*token_card*/, il2cpp::Object* /*character*/) {}

    // Pure-C++ Parametric Projectile Trajectory hook (returns true if listener handled the tick,
    // skipping vanilla Projectile.OnTick so vanilla BasicMovement never fights custom trajectories).
    virtual bool OnProjectileTick(il2cpp::Object* /*projectile*/, FP /*delta_time*/) { return false; }

    // Pure-C++ Autonomous Pursuit / Steering hook on Enemy._MoveByRoute (returns true + sets
    // out_hanging/out_delta when listener steers directly in C++; unwatched enemies call original directly!).
    virtual bool OnEnemyMoveByRoute(il2cpp::Object* /*enemy*/, float /*delta_time*/,
                                    bool& /*out_hanging*/, native::Vector2& /*out_delta*/) {
        return false;
    }

    // Independent Custom Element & Non-Competing Multi-Element EP System hooks.
    virtual bool OnOverrideDoApplyModifier(il2cpp::Object* /*entity*/, Modifier* /*mod*/, bool /*force*/,
                                           bool& /*out_applied*/) {
        return false;
    }
    virtual void OnAfterDoApplyModifier(il2cpp::Object* /*entity*/, Modifier* /*mod*/, bool /*force*/,
                                        bool& /*in_out_applied*/) {}
    virtual bool OnOverrideSetEpInternal(il2cpp::Object* /*entity*/, FP /*value*/, bool /*force*/,
                                         std::int32_t /*cur_type*/, bool& /*out_result*/) {
        return false;
    }
    virtual bool OnOverrideElementBreak(il2cpp::Object* /*ep_controller*/, std::int32_t /*element_type*/,
                                        bool& /*out_was_in_break*/) {
        return false;
    }
    virtual bool OnOverrideEpControllerTick(il2cpp::Object* /*ep_controller*/, FP /*delta_time*/) {
        return false;
    }
    virtual void OnAfterEpControllerTick(il2cpp::Object* /*ep_controller*/, FP /*delta_time*/) {}
    virtual bool OnOverrideEpReduceCooldown(il2cpp::Object* /*ep_controller*/, FP /*delta_seconds*/) {
        return false;
    }
    virtual void OnAfterSetAllEpInternal(il2cpp::Object* /*entity*/, FP /*value*/, bool /*force*/,
                                         bool /*applied*/) {}
    virtual void OnOverrideEntityEpRecoveryType(il2cpp::Object* /*entity*/, std::int32_t /*base_type*/,
                                                std::optional<std::int32_t>& /*out_type*/) {}
    virtual void OnAfterEpControllerReset(il2cpp::Object* /*ep_controller*/, il2cpp::Object* /*owner*/) {}
    virtual void OnBeforeEpControllerFinish(il2cpp::Object* /*ep_controller*/) {}
    virtual bool OnOverrideBuffBeforeEpBreakFinish(il2cpp::Object* /*buff*/) { return false; }
    virtual bool OnOverrideBuffEpBreakFinish(il2cpp::Object* /*buff*/) { return false; }
    virtual bool OnOverrideAssignEpBreakRecoveryToBbNode(il2cpp::Object* /*node*/, il2cpp::Object* /*bb*/,
                                                         std::int32_t /*source_type*/,
                                                         ContextSnapshot* /*snapshot*/,
                                                         bool& /*out_result*/) {
        return false;
    }
    virtual void OnAfterEpReduceCooldown(il2cpp::Object* /*ep_controller*/, FP /*delta_seconds*/) {}
    virtual void OnOverrideEpAbnormalFlagMask(il2cpp::Object* /*ep_controller*/,
                                              std::optional<std::int64_t>& /*out_mask*/) {}
    virtual void OnAfterUpdateEpRecovery(il2cpp::Object* /*entity*/, FP /*delta_time*/) {}
    virtual void OnAfterAttributeDirty(il2cpp::Object* /*entity*/, std::int32_t /*attr_type*/,
                                       FP /*old_value*/) {}
    virtual bool OnOverrideIsTargetInEpBreakNode(il2cpp::Object* /*node*/, il2cpp::Object* /*bb*/,
                                                 std::int32_t /*source_type*/, ContextSnapshot* /*snapshot*/,
                                                 bool& /*out_result*/) {
        return false;
    }
    virtual bool OnOverrideFilterEpBreakTypeNode(il2cpp::Object* /*node*/, il2cpp::Object* /*bb*/,
                                                 std::int32_t /*source_type*/, ContextSnapshot* /*snapshot*/,
                                                 bool& /*out_result*/) {
        return false;
    }
    virtual void OnOverrideEntityMinEpRatio(il2cpp::Object* /*entity*/, FP /*base_ratio*/,
                                            std::optional<FP>& /*out_ratio*/) {}
    virtual void OnOverrideEntityEpIsFull(il2cpp::Object* /*entity*/, bool /*base_value*/,
                                          std::optional<bool>& /*out_value*/) {}
    virtual void OnOverrideEntityIsEpFreeAll(il2cpp::Object* /*entity*/, bool /*base_value*/,
                                             std::optional<bool>& /*out_value*/) {}
    virtual void OnOverrideEntityIsInEpBreak(il2cpp::Object* /*entity*/, bool /*base_value*/,
                                             std::optional<bool>& /*out_value*/) {}
    virtual bool OnOverrideCheckTargetEpIsFullNode(il2cpp::Object* /*node*/, il2cpp::Object* /*bb*/,
                                                   std::int32_t /*source_type*/, ContextSnapshot* /*snapshot*/,
                                                   bool& /*out_result*/) {
        return false;
    }
    virtual bool OnOverrideFilterByTargetEpRatioNode(il2cpp::Object* /*node*/, il2cpp::Object* /*bb*/,
                                                     std::int32_t /*source_type*/, ContextSnapshot* /*snapshot*/,
                                                     bool& /*out_result*/) {
        return false;
    }
    virtual void OnAfterFilterEpMinAscHpRatioAsc(il2cpp::Object* /*candidate*/, il2cpp::Object* /*source*/,
                                                 FP* /*out_weight*/, FP* /*out_prior_weight*/,
                                                 bool& /*in_out_result*/) {}
    virtual void OnAfterFilterHpRatioAscEpMinAsc(il2cpp::Object* /*candidate*/, il2cpp::Object* /*source*/,
                                                 FP* /*out_weight*/, FP* /*out_prior_weight*/,
                                                 bool& /*in_out_result*/) {}
    virtual void OnAfterFilterPreferNotInEpBreak(il2cpp::Object* /*candidate*/, il2cpp::Object* /*source*/,
                                                 FP* /*out_weight*/, FP* /*out_prior_weight*/,
                                                 bool& /*in_out_result*/) {}
    virtual void OnAfterFilterPreferInEpBreakAndMinEp(il2cpp::Object* /*candidate*/, il2cpp::Object* /*source*/,
                                                      FP* /*out_weight*/, FP* /*out_prior_weight*/,
                                                      bool& /*in_out_result*/) {}
    virtual bool OnOverrideFilterIsInEpBreakValidator(il2cpp::Object* /*validator*/, il2cpp::Object* /*target*/,
                                                      bool& /*out_result*/) {
        return false;
    }
    virtual bool OnOverrideHudEpSliderUpdatePlugin(il2cpp::Object* /*slider*/) {
        return false;
    }
    virtual bool OnOverrideHudEpSliderAppliedModifier(il2cpp::Object* /*slider*/,
                                                      il2cpp::Object* /*arg*/) {
        return false;
    }
    virtual bool OnOverrideHudEpSliderElementBreak(il2cpp::Object* /*slider*/,
                                                   il2cpp::Object* /*arg*/) {
        return false;
    }
    virtual bool OnOverrideGiantBossUpdateEp(il2cpp::Object* /*panel*/, il2cpp::Object* /*owner_iface*/) {
        return false;
    }
    virtual bool OnOverrideGiantBossElementBreak(il2cpp::Object* /*panel*/, il2cpp::Object* /*arg*/) {
        return false;
    }

    // Ability spell-on interception (Torappu.Battle.AbilityStandard.OnSpellStart).
    // Set ctx.cancelled = true to finish via Ability.DoFinish(ctx.finish_reason, ctx.reset_cd)
    // before ExecuteSpell runs (zero projectiles, zero ammo spent, zero on-attack SP).
    virtual void OnBeforeAbilitySpellStart(AbilitySpellStartContext& /*ctx*/) {}

    // Skill instantiation interception (Torappu.Battle.BattleController.CreateSkill).
    // Return a non-null BasicSkill* to supply a purely native runtime-assembled skill.
    virtual il2cpp::Object* OnCreateSkill(il2cpp::Object* /*skill_data*/) { return nullptr; }

    // Custom virtual prototype & external AssetBundle resolution hooks (ABResourceManager).
    virtual il2cpp::Object* OnResolveCustomAsset(std::string_view /*logical_path*/) { return nullptr; }
    virtual bool OnCheckCustomAssetExists(std::string_view /*logical_path*/) { return false; }

    // External battle UI art resolution hooks (Torappu.Battle.ArtCollection).
    virtual il2cpp::Object* OnOverrideArtCollectionAvatar(il2cpp::Object* /*art*/,
                                                          il2cpp::Object* /*char_data*/,
                                                          std::string_view /*avatar_id*/) {
        return nullptr;
    }
    virtual il2cpp::Object* OnOverrideArtCollectionSkillIcon(il2cpp::Object* /*art*/,
                                                             il2cpp::Object* /*skill_data*/) {
        return nullptr;
    }
    virtual il2cpp::Object* OnOverrideArtCollectionIllust(il2cpp::Object* /*art*/,
                                                          il2cpp::Object* /*char_data*/) {
        return nullptr;
    }
    virtual il2cpp::Object* OnOverrideArtCollectionEnemyIcon(il2cpp::Object* /*art*/,
                                                             std::string_view /*enemy_id*/,
                                                             bool /*is_boss_hp*/) {
        return nullptr;
    }

    // Native Map.Init lifecycle hooks (runs once per battle, independent of custom operator manifest).
    virtual void OnBeforeMapInit(il2cpp::Object* /*map*/, il2cpp::Object* /*map_data*/,
                                 il2cpp::Object* /*level_data*/, il2cpp::Object* /*disallow_list*/,
                                 il2cpp::Object* /*theme_id*/) {}
    virtual void OnAfterMapInit(il2cpp::Object* /*map*/, il2cpp::Object* /*map_data*/,
                                il2cpp::Object* /*level_data*/, il2cpp::Object* /*disallow_list*/,
                                il2cpp::Object* /*theme_id*/) {}
};

// Single authoritative MinHook trampoline registry & reentrancy-safe event bus.
class BattleHookBus final {
public:
    static BattleHookBus& Instance() noexcept;

    BattleHookBus(const BattleHookBus&) = delete;
    BattleHookBus& operator=(const BattleHookBus&) = delete;

    // Called once during OnIl2CppInit after runtime.ResolveNativeBindings().
    void QueueHooks(il2cpp::Runtime& runtime);
    bool HooksInstalled() const noexcept { return installed_; }
    il2cpp::Runtime* Runtime() const noexcept { return runtime_; }

    void AddListener(IBattleHookListener* listener, int priority);
    void RemoveListener(IBattleHookListener* listener);
    void ResetAllListeners(il2cpp::Runtime* rt) noexcept;
    void ShutdownAllListeners(il2cpp::Runtime* rt) noexcept;

    // Direct native invocation helpers (bypass XLua completely, never corrupt ref structs).
    bool InvokeApplyModifier(il2cpp::Object* target, Modifier& mod, bool force) const;
    bool InvokeOriginalEnemyDbTryGetById(il2cpp::Object* enemy_db, il2cpp::Object* id_str,
                                         std::int32_t level, il2cpp::Object** out_data) const;
    bool InvokeSetHpInternal(il2cpp::Object* entity, FP value, bool force, bool no_source,
                             bool skip_reborn) const;
    bool InvokeOriginalSetEpInternal(il2cpp::Object* entity, FP value, bool force,
                                     std::int32_t cur_type) const;
    bool InvokeOriginalIsEpFreeAll(il2cpp::Object* entity) const;
    bool InvokeOriginalIsInEpBreakRecovery(il2cpp::Object* entity) const;
    std::int32_t InvokeOriginalGetEpRecoveryType(il2cpp::Object* entity) const;
    void NotifyElementBreak(il2cpp::Object* ep_controller, std::int32_t element_type,
                            bool was_in_break_recovery) const;
    void NotifyElementBreakEnd(il2cpp::Object* ep_controller, std::int32_t element_type) const;
    // Custom virtual prototype & external AssetBundle resolution hooks (ABResourceManager).
    using AbResourceLoadFn = il2cpp::Object* (*)(il2cpp::Object*, il2cpp::Object*,
                                                 const il2cpp::Method*);
    using AbLoadObserverFn = il2cpp::Object* (*)(il2cpp::Object*, il2cpp::Object*,
                                                 const il2cpp::Method*, AbResourceLoadFn);
    void SetAbLoadObserver(AbLoadObserverFn observer) noexcept { ab_load_observer_ = observer; }
    il2cpp::Object* TryResolveCustomAsset(il2cpp::Object* managed_path) const;

    // Fast-path enable flags so hot hooks skip extra IL2CPP reads when unused.
    void SetTraceActive(bool active) noexcept { trace_active_ = active; }
    bool TraceActive() const noexcept { return trace_active_; }
    void SetCustomActive(bool active) noexcept { custom_active_ = active; }
    bool CustomActive() const noexcept { return custom_active_; }
    void SetEpSystemActive(bool active) noexcept { ep_system_active_ = active; }
    bool EpSystemActive() const noexcept { return ep_system_active_; }
    void SetMapDirectorActive(bool active) noexcept { map_director_active_ = active; }
    bool MapDirectorActive() const noexcept { return map_director_active_; }
    void SetAttrOverrideActive(bool active) noexcept { attr_override_active_ = active; }
    void SetBlockOverrideActive(bool active) noexcept { block_override_active_ = active; }
    void SetProjTickOverrideActive(bool active) noexcept { proj_tick_override_active_ = active; }
    void SetEnemyMoveOverrideActive(bool active) noexcept { enemy_move_override_active_ = active; }
    void SetAutoChessOverride(bool active, std::string version_id = "V3_1") {
        autochess_override_active_ = active;
        autochess_version_id_ = std::move(version_id);
    }
    bool AutoChessOverrideActive() const noexcept { return autochess_override_active_; }
    void SetCooperateOverride(bool active, bool shared_cost = false, bool shared_deploy = false) noexcept {
        cooperate_override_active_ = active;
        cooperate_shared_cost_ = active && shared_cost;
        cooperate_shared_deploy_ = active && shared_deploy;
        if (!active) {
            ResetCooperateState();
        }
    }
    void SetCooperateLogCallback(std::function<void(std::string_view)> callback) {
        cooperate_log_fn_ = std::move(callback);
    }
    bool CooperateOverrideActive() const noexcept { return cooperate_override_active_; }
    bool HasCapturedCooperateBattlePhase() const noexcept { return cooperate_handshake_done_; }
    bool CooperateFinishBypassed() const noexcept { return cooperate_finish_bypassed_; }
    void ResetCooperateState() noexcept {
        cooperate_handshake_done_ = false;
        cooperate_finish_bypassed_ = false;
    }
    std::uint32_t ApplyModifierDepth() const noexcept { return apply_modifier_depth_; }

    // Synchronous dispatch context tag stack (e.g. "causal_echo", "stage_effect").
    // Allows listeners on ApplyModifier/etc. to detect synthetic derivative actions cleanly
    // without touching Modifier.shared_flag_mask or suppressing vanilla target reactions.
    void PushContextTag(std::string tag) { context_tags_.push_back(std::move(tag)); }
    void PopContextTag() noexcept {
        if (!context_tags_.empty()) context_tags_.pop_back();
    }
    const std::vector<std::string>& ActiveContextTags() const noexcept { return context_tags_; }
    bool HasContextTag(std::string_view tag) const noexcept {
        for (const auto& t : context_tags_) {
            if (t == tag) return true;
        }
        return false;
    }

    struct ScopedContextTag final {
        BattleHookBus& bus;
        explicit ScopedContextTag(BattleHookBus& b, std::string tag) : bus(b) {
            bus.PushContextTag(std::move(tag));
        }
        ~ScopedContextTag() noexcept { bus.PopContextTag(); }
        ScopedContextTag(const ScopedContextTag&) = delete;
        ScopedContextTag& operator=(const ScopedContextTag&) = delete;
    };

    const std::vector<std::string>& Errors() const noexcept { return errors_; }
    void ClearErrors() noexcept { errors_.clear(); }
    void RecordError(std::string_view tag, std::string_view message);

private:
    BattleHookBus() = default;

    struct Entry {
        int priority = 0;
        IBattleHookListener* listener = nullptr;
    };

    template <typename Fn>
    void DispatchListeners(std::string_view tag, Fn&& fn, bool snapshot = false) noexcept {
        if (listeners_.empty()) return;
        const auto run_one = [&](IBattleHookListener* listener) noexcept {
            try {
                fn(listener);
            } catch (const std::exception& e) {
                RecordError(tag, e.what());
            } catch (...) {
                RecordError(tag, "unknown exception");
            }
        };
        if (snapshot) {
            const auto copy = listeners_;
            for (const auto& entry : copy) run_one(entry.listener);
        } else {
            for (const auto& entry : listeners_) run_one(entry.listener);
        }
    }

    template <typename R, typename Fn>
    R DispatchFirstNonNull(std::string_view tag, Fn&& fn, bool snapshot = false) noexcept {
        if (listeners_.empty()) return R{};
        const auto try_one = [&](IBattleHookListener* listener) noexcept -> R {
            try {
                return fn(listener);
            } catch (const std::exception& e) {
                RecordError(tag, e.what());
            } catch (...) {
                RecordError(tag, "unknown exception");
            }
            return R{};
        };
        if (snapshot) {
            const auto copy = listeners_;
            for (const auto& entry : copy) {
                if (auto res = try_one(entry.listener)) return res;
            }
        } else {
            for (const auto& entry : listeners_) {
                if (auto res = try_one(entry.listener)) return res;
            }
        }
        return R{};
    }

    template <typename Fn>
    bool DispatchUntilHandled(std::string_view tag, Fn&& fn, bool snapshot = false) noexcept {
        if (listeners_.empty()) return false;
        const auto try_one = [&](IBattleHookListener* listener) noexcept -> bool {
            try {
                return fn(listener);
            } catch (const std::exception& e) {
                RecordError(tag, e.what());
            } catch (...) {
                RecordError(tag, "unknown exception");
            }
            return false;
        };
        if (snapshot) {
            const auto copy = listeners_;
            for (const auto& entry : copy) {
                if (try_one(entry.listener)) return true;
            }
        } else {
            for (const auto& entry : listeners_) {
                if (try_one(entry.listener)) return true;
            }
        }
        return false;
    }

    // Original IL2CPP trampoline signatures (Win64 __fastcall / MSVC ABI).
    using ApplyModifierFn = bool (*)(il2cpp::Object*, Modifier*, bool, const il2cpp::Method*);
    using OnCalculateDamageFn = void (*)(il2cpp::Object*, il2cpp::Object*, AttackInfo*, const il2cpp::Method*);
    using SetHpInternalFn = bool (*)(il2cpp::Object*, FP, bool, bool, bool, const il2cpp::Method*);
    using GetMaxEsFn = FP (*)(il2cpp::Object*, const il2cpp::Method*);
    using UpdateHpRecoveryFn = void (*)(il2cpp::Object*, FP, const il2cpp::Method*);
    using OnElementBreakFn = void (*)(il2cpp::Object*, std::int32_t, const il2cpp::Method*);
    using VoidThisFn = void (*)(il2cpp::Object*, const il2cpp::Method*);
    using BuffFinishFn = bool (*)(il2cpp::Object*, bool, const il2cpp::Method*);
    using CreateEnemyKeyFn = il2cpp::Object* (*)(il2cpp::Object*, il2cpp::Object*, const il2cpp::Method*);
    using CreateSkinFn = il2cpp::Object* (*)(il2cpp::Object*, std::int32_t, il2cpp::Object*,
                                             il2cpp::Object*, il2cpp::Object*, const il2cpp::Method*);
    using TryGetTemplateFn = bool (*)(il2cpp::Object*, il2cpp::Object*, il2cpp::Object**, const il2cpp::Method*);
    using TryGetEnemyByIdFn = bool (*)(il2cpp::Object*, il2cpp::Object*, std::int32_t,
                                       il2cpp::Object**, const il2cpp::Method*);
    using TryGetEnemyByRefFn = bool (*)(il2cpp::Object*, il2cpp::Object*,
                                        il2cpp::Object**, const il2cpp::Method*);
    using LuaNodeExecFn = bool (*)(il2cpp::Object*, il2cpp::Object*, std::int32_t,
                                   ContextSnapshot*, const il2cpp::Method*);
    using AttributesGetValueFn = FP (*)(il2cpp::Object*, std::int32_t, const il2cpp::Method*);
    using AttributesGetValueIntFn = std::int32_t (*)(il2cpp::Object*, std::int32_t, const il2cpp::Method*);
    using BlockManagerGetRadiusFn = float (*)(il2cpp::Object*, il2cpp::Object*, const il2cpp::Method*);
    using EnemyCheckMotionBlockFn = bool (*)(il2cpp::Object*, il2cpp::Object*, const il2cpp::Method*);
    using EntityFinishMeFn = void (*)(il2cpp::Object*, std::int32_t, const il2cpp::Method*);
    using ProjectileHitFn = void (*)(il2cpp::Object*, il2cpp::Object*, const il2cpp::Method*);
    using ProjectileDealHitFn = bool (*)(il2cpp::Object*, il2cpp::Object*, bool, const il2cpp::Method*);
    using TileCheckBuildableFn = bool (*)(il2cpp::Object*, il2cpp::Object*, bool, const il2cpp::Method*);
    using TileVerifyOverlapFn = bool (*)(il2cpp::Object*, bool, const il2cpp::Method*);
    using TileLocateCharacterFn = bool (*)(il2cpp::Object*, il2cpp::Object*, bool, bool, const il2cpp::Method*);
    using BuildConditionCanBuildOrOverlapFn =
        bool (*)(void*, il2cpp::Object*, il2cpp::Object*, bool, const il2cpp::Method*);
    using DeckCardCheckBuildableFn = bool (*)(il2cpp::Object*, il2cpp::Object*, bool, bool, bool, const il2cpp::Method*);
    using TokenCardFetchPrefabFn = void (*)(il2cpp::Object*, il2cpp::Object*, const il2cpp::Method*);
    using ProjectileOnTickFn = void (*)(il2cpp::Object*, FP, const il2cpp::Method*);
    using EnemyMoveByRouteFn = native::Vector2 (*)(il2cpp::Object*, float, bool*, const il2cpp::Method*);
    using ToggleSkillSetToggledFn = void (*)(il2cpp::Object*, bool, bool, const il2cpp::Method*);
    using DoApplyModifierFn = bool (*)(il2cpp::Object*, Modifier*, bool, const il2cpp::Method*);
    using SetEpInternalFn = bool (*)(il2cpp::Object*, FP, bool, std::int32_t, const il2cpp::Method*);
    using EpControllerTickFn = void (*)(il2cpp::Object*, FP, const il2cpp::Method*);
    using EpReduceCooldownFn = void (*)(il2cpp::Object*, FP, const il2cpp::Method*);
    using EpAbnormalFlagMaskFn = std::int64_t (*)(il2cpp::Object*, const il2cpp::Method*);
    using UpdateEpRecoveryFn = void (*)(il2cpp::Object*, FP, const il2cpp::Method*);
    using OnAttributeDirtyFn = void (*)(il2cpp::Object*, std::int32_t, FP, const il2cpp::Method*);
    using ActionNodeExecFn = bool (*)(il2cpp::Object*, il2cpp::Object*, std::int32_t,
                                      ContextSnapshot*, const il2cpp::Method*);
    using GetEntityFpFn = FP (*)(il2cpp::Object*, const il2cpp::Method*);
    using GetEntityBoolFn = bool (*)(il2cpp::Object*, const il2cpp::Method*);
    using FilterWithPriorWeightFn = bool (*)(il2cpp::Object*, il2cpp::Object*, FP*, FP*,
                                             const il2cpp::Method*);
    using TargetValidatorValidateFn = bool (*)(il2cpp::Object*, il2cpp::Object*, const il2cpp::Method*);
    using AbilityOnSpellStartFn = bool (*)(il2cpp::Object*, const il2cpp::Method*);
    using CreateSkillFn = il2cpp::Object* (*)(il2cpp::Object*, il2cpp::Object*, const il2cpp::Method*);
    using AbResourceCheckExistsFn = bool (*)(il2cpp::Object*, il2cpp::Object*, const il2cpp::Method*);
    using AbResourceTryLoadFn = bool (*)(il2cpp::Object*, il2cpp::Object*, il2cpp::Object**,
                                         const il2cpp::Method*);
    using AbResourceLoadAsyncFn = il2cpp::Object* (*)(il2cpp::Object*, il2cpp::Object*,
                                                      const il2cpp::Method*);
    using ResourceRouterGetEnemyPathFn = il2cpp::Object* (*)(il2cpp::Object*, const il2cpp::Method*);
    using ArtCollectionObjArgFn = il2cpp::Object* (*)(il2cpp::Object*, il2cpp::Object*, const il2cpp::Method*);
    using MapInitFn = void (*)(il2cpp::Object*, il2cpp::Object*, il2cpp::Object*, il2cpp::Object*,
                               il2cpp::Object*, const il2cpp::Method*);
    using BattleLoggerLogEpModFn = void (*)(il2cpp::Object*, Modifier*, const il2cpp::Method*);
    using BattleLoggerLogEpBreakFn = void (*)(il2cpp::Object*, il2cpp::Object*, std::int32_t,
                                              const il2cpp::Method*);

    static bool HookApplyModifier(il2cpp::Object* self, Modifier* mod, bool force, const il2cpp::Method* m);
    static void HookOnCalculateDamage(il2cpp::Object* self, il2cpp::Object* target, AttackInfo* info,
                                      const il2cpp::Method* m);
    static bool HookSetHpInternal(il2cpp::Object* self, FP value, bool force, bool no_source,
                                  bool skip_reborn, const il2cpp::Method* m);
    static FP HookGetMaxEs(il2cpp::Object* self, const il2cpp::Method* m);
    static void HookUpdateHpRecovery(il2cpp::Object* self, FP delta_time, const il2cpp::Method* m);
    static void HookOnElementBreak(il2cpp::Object* self, std::int32_t cur_ep_type, const il2cpp::Method* m);
    static void HookCharacterOnBorn(il2cpp::Object* self, const il2cpp::Method* m);
    static void HookEnemyOnBorn(il2cpp::Object* self, const il2cpp::Method* m);
    static void HookSkillStart(il2cpp::Object* self, const il2cpp::Method* m);
    static void HookSkillEnd(il2cpp::Object* self, const il2cpp::Method* m);
    static void HookBuffOnStart(il2cpp::Object* self, const il2cpp::Method* m);
    static bool HookBuffOnFinish(il2cpp::Object* self, bool immediately, const il2cpp::Method* m);
    static void HookBattleOnTick(il2cpp::Object* self, const il2cpp::Method* m);
    static il2cpp::Object* HookCreateEnemyKey(il2cpp::Object* self, il2cpp::Object* key, const il2cpp::Method* m);
    static il2cpp::Object* HookCreateSkin(il2cpp::Object* self, std::int32_t skin_type, il2cpp::Object* skin_id,
                                          il2cpp::Object* char_id, il2cpp::Object* tmp_id, const il2cpp::Method* m);
    static bool HookTryGetTemplate(il2cpp::Object* self, il2cpp::Object* key, il2cpp::Object** out_t,
                                   const il2cpp::Method* m);
    static bool HookTryGetEnemyById(il2cpp::Object* self, il2cpp::Object* id, std::int32_t level,
                                    il2cpp::Object** out_data, const il2cpp::Method* m);
    static bool HookTryGetEnemyByRef(il2cpp::Object* self, il2cpp::Object* db_ref,
                                     il2cpp::Object** out_data, const il2cpp::Method* m);
    static bool HookLuaNodeExecute(il2cpp::Object* self, il2cpp::Object* bb, std::int32_t source_type,
                                   ContextSnapshot* snapshot, const il2cpp::Method* m);
    static FP HookAttributesGetValue(il2cpp::Object* self, std::int32_t attr_type, const il2cpp::Method* m);
    static std::int32_t HookAttributesGetValueRoundToInt(il2cpp::Object* self, std::int32_t attr_type,
                                                         const il2cpp::Method* m);
    static float HookBlockManagerGetBlockRadius(il2cpp::Object* self, il2cpp::Object* blocker,
                                                const il2cpp::Method* m);
    static bool HookEnemyCheckMotionModeBlockable(il2cpp::Object* self, il2cpp::Object* blocker,
                                                  const il2cpp::Method* m);
    static void HookEntityFinishMe(il2cpp::Object* self, std::int32_t reason, const il2cpp::Method* m);
    static void HookProjectileOnBorn(il2cpp::Object* self, const il2cpp::Method* m);
    static bool HookProjectileDealHitTarget(il2cpp::Object* self, il2cpp::Object* target, bool force,
                                            const il2cpp::Method* m);
    static void HookProjectileOnHitTarget(il2cpp::Object* self, il2cpp::Object* target,
                                          const il2cpp::Method* m);
    static void HookProjectileOnStop(il2cpp::Object* self, const il2cpp::Method* m);
    static void HookProjectileAuraEnter(il2cpp::Object* self, il2cpp::Object* projectile,
                                        const il2cpp::Method* m);
    static void HookProjectileAuraExit(il2cpp::Object* self, il2cpp::Object* projectile,
                                       const il2cpp::Method* m);
    static bool HookTileCheckBuildable(il2cpp::Object* self, il2cpp::Object* char_data,
                                       bool spawn_manually, const il2cpp::Method* m);
    static bool HookTileVerifyOverlap(il2cpp::Object* self, bool spawn_manually, const il2cpp::Method* m);
    static bool HookTileLocateCharacter(il2cpp::Object* self, il2cpp::Object* character,
                                        bool spawn_manually, bool freely_from_deck, const il2cpp::Method* m);
    static bool HookBuildConditionCanBuildOrOverlap(void* self, il2cpp::Object* tile,
                                                    il2cpp::Object* source_data, bool spawn_manually,
                                                    const il2cpp::Method* m);
    static bool HookDeckCardCheckBuildable(il2cpp::Object* self, il2cpp::Object* tile, bool strict,
                                           bool ignore_adv, bool ignore_cost, const il2cpp::Method* m);
    static void HookTokenCardFetchDataFromPrefab(il2cpp::Object* self, il2cpp::Object* character,
                                                 const il2cpp::Method* m);
    static void HookProjectileOnTick(il2cpp::Object* self, FP delta_time, const il2cpp::Method* m);
    static native::Vector2 HookEnemyMoveByRoute(il2cpp::Object* self, float delta_time,
                                                bool* is_hanging, const il2cpp::Method* m);
    static void HookToggleSkillSetToggled(il2cpp::Object* self, bool value, bool force,
                                          const il2cpp::Method* m);
    static bool HookDoApplyModifier(il2cpp::Object* self, Modifier* mod, bool force, const il2cpp::Method* m);
    static bool HookSetEpInternal(il2cpp::Object* self, FP value, bool force, std::int32_t cur_type,
                                  const il2cpp::Method* m);
    static bool HookSetAllEpInternal(il2cpp::Object* self, FP value, bool force, const il2cpp::Method* m);
    static std::int32_t HookEntityGetEpRecoveryType(il2cpp::Object* self, const il2cpp::Method* m);
    static void HookEpControllerOnTick(il2cpp::Object* self, FP delta_time, const il2cpp::Method* m);
    static void HookEpControllerReset(il2cpp::Object* self, il2cpp::Object* owner, const il2cpp::Method* m);
    static void HookEpControllerOnFinish(il2cpp::Object* self, const il2cpp::Method* m);
    static void HookBuffOnBeforeEpBreakFinish(il2cpp::Object* self, const il2cpp::Method* m);
    static void HookBuffOnEpBreakFinish(il2cpp::Object* self, const il2cpp::Method* m);
    static bool HookNodeAssignEpBreakRecoveryToBbExecute(il2cpp::Object* self, il2cpp::Object* bb,
                                                         std::int32_t source_type, ContextSnapshot* snapshot,
                                                         const il2cpp::Method* m);
    static void HookEpControllerReduceCooldown(il2cpp::Object* self, FP delta_seconds,
                                               const il2cpp::Method* m);
    static std::int64_t HookEpControllerGetAbnormalFlagMask(il2cpp::Object* self, const il2cpp::Method* m);
    static void HookEntityUpdateEpRecovery(il2cpp::Object* self, FP delta_time, const il2cpp::Method* m);
    static void HookEntityOnAttributeDirty(il2cpp::Object* self, std::int32_t attr_type, FP old_value,
                                           const il2cpp::Method* m);
    static bool HookNodeIsTargetInEpBreakExecute(il2cpp::Object* self, il2cpp::Object* bb,
                                                 std::int32_t source_type, ContextSnapshot* snapshot,
                                                 const il2cpp::Method* m);
    static bool HookNodeFilterEpBreakTypeExecute(il2cpp::Object* self, il2cpp::Object* bb,
                                                 std::int32_t source_type, ContextSnapshot* snapshot,
                                                 const il2cpp::Method* m);
    static FP HookEntityGetMinEpRatio(il2cpp::Object* self, const il2cpp::Method* m);
    static bool HookEntityGetEpIsFull(il2cpp::Object* self, const il2cpp::Method* m);
    static bool HookEntityGetIsEpFreeAll(il2cpp::Object* self, const il2cpp::Method* m);
    static bool HookEntityGetIsInEpBreakRecovery(il2cpp::Object* self, const il2cpp::Method* m);
    static bool HookNodeCheckTargetEpIsFullExecute(il2cpp::Object* self, il2cpp::Object* bb,
                                                   std::int32_t source_type, ContextSnapshot* snapshot,
                                                   const il2cpp::Method* m);
    static bool HookNodeFilterByTargetEpRatioExecute(il2cpp::Object* self, il2cpp::Object* bb,
                                                     std::int32_t source_type, ContextSnapshot* snapshot,
                                                     const il2cpp::Method* m);
    static bool HookFilterUtilEpMinAscHpRatioAsc(il2cpp::Object* candidate, il2cpp::Object* source,
                                                 FP* out_weight, FP* out_prior_weight,
                                                 const il2cpp::Method* m);
    static bool HookFilterUtilHpRatioAscEpMinAsc(il2cpp::Object* candidate, il2cpp::Object* source,
                                                 FP* out_weight, FP* out_prior_weight,
                                                 const il2cpp::Method* m);
    static bool HookFilterUtilPreferNotInEpBreak(il2cpp::Object* candidate, il2cpp::Object* source,
                                                 FP* out_weight, FP* out_prior_weight,
                                                 const il2cpp::Method* m);
    static bool HookFilterUtilPreferInEpBreakAndMinEp(il2cpp::Object* candidate, il2cpp::Object* source,
                                                      FP* out_weight, FP* out_prior_weight,
                                                      const il2cpp::Method* m);
    static bool HookFilterIsInEpBreakRecoveryValidate(il2cpp::Object* self, il2cpp::Object* target,
                                                      const il2cpp::Method* m);
    static void HookHudUnitEpSliderUpdatePlugin(il2cpp::Object* self, const il2cpp::Method* m);
    static void HookHudUnitEpSliderOnAppliedModifier(il2cpp::Object* self, il2cpp::Object* arg,
                                                     const il2cpp::Method* m);
    static void HookHudUnitEpSliderOnElementBreak(il2cpp::Object* self, il2cpp::Object* arg,
                                                  const il2cpp::Method* m);
    static void HookGiantBossUpdateEp(il2cpp::Object* self, il2cpp::Object* owner_iface,
                                      const il2cpp::Method* m);
    static void HookGiantBossOnElementBreak(il2cpp::Object* self, il2cpp::Object* arg,
                                            const il2cpp::Method* m);
    static bool HookAbilityStandardOnSpellStart(il2cpp::Object* self, const il2cpp::Method* m);
    static il2cpp::Object* HookCreateSkill(il2cpp::Object* self, il2cpp::Object* skill_data,
                                           const il2cpp::Method* m);
    static il2cpp::Object* HookAbResourceLoad(il2cpp::Object* self, il2cpp::Object* path,
                                              const il2cpp::Method* m);
    static il2cpp::Object* HookAbResourceLoadGeneric(il2cpp::Object* self, il2cpp::Object* path,
                                                     const il2cpp::Method* m);
    static bool HookAbResourceCheckExists(il2cpp::Object* self, il2cpp::Object* path,
                                          const il2cpp::Method* m);
    static bool HookAbResourceTryLoad(il2cpp::Object* self, il2cpp::Object* path,
                                      il2cpp::Object** out_obj, const il2cpp::Method* m);
    static bool HookAbResourceTryLoadGeneric(il2cpp::Object* self, il2cpp::Object* path,
                                             il2cpp::Object** out_obj, const il2cpp::Method* m);
    static il2cpp::Object* HookAbResourceLoadAsync(il2cpp::Object* self, il2cpp::Object* path,
                                                   const il2cpp::Method* m);
    static il2cpp::Object* HookAbResourceLoadAsyncGeneric(il2cpp::Object* self, il2cpp::Object* path,
                                                          const il2cpp::Method* m);
    static il2cpp::Object* HookResourceRouterGetEnemyPath(il2cpp::Object* enemy_key,
                                                          const il2cpp::Method* m);
    static il2cpp::Object* HookArtCollectionGetAvatarByData(il2cpp::Object* self, il2cpp::Object* data,
                                                            const il2cpp::Method* m);
    static il2cpp::Object* HookArtCollectionGetAvatarById(il2cpp::Object* self, il2cpp::Object* avatar_id,
                                                          const il2cpp::Method* m);
    static il2cpp::Object* HookArtCollectionGetSkillIcon(il2cpp::Object* self, il2cpp::Object* skill_data,
                                                         const il2cpp::Method* m);
    static il2cpp::Object* HookArtCollectionGetIllust(il2cpp::Object* self, il2cpp::Object* data,
                                                      const il2cpp::Method* m);
    static il2cpp::Object* HookArtCollectionGetEnemyIcon(il2cpp::Object* self, il2cpp::Object* enemy_id,
                                                         const il2cpp::Method* m);
    static il2cpp::Object* HookArtCollectionGetEnemyBossHpIcon(il2cpp::Object* self, il2cpp::Object* enemy_id,
                                                               const il2cpp::Method* m);
    static void HookMapInit(il2cpp::Object* self, il2cpp::Object* map_data, il2cpp::Object* level_data,
                            il2cpp::Object* disallow_list, il2cpp::Object* theme_id,
                            const il2cpp::Method* m);
    static void HookBattleLoggerLogEpModifier(il2cpp::Object* self, Modifier* mod,
                                              const il2cpp::Method* m);
    static void HookBattleLoggerLogEpBreakModifier(il2cpp::Object* self, il2cpp::Object* character,
                                                   std::int32_t element_type,
                                                   const il2cpp::Method* m);
    using AutoChessTryGetVersionIdFn = bool (*)(il2cpp::Object*, il2cpp::Object*, il2cpp::Object**,
                                                const il2cpp::Method*);
    static bool HookAutoChessTryGetCurrentVersionId(il2cpp::Object* self, il2cpp::Object* act_id,
                                                    il2cpp::Object** out_version_id,
                                                    const il2cpp::Method* m);
    static void HookAutoChessRequestFriendSimpleDatas(il2cpp::Object* self, const il2cpp::Method* m);
    static bool HookUiButtonLinkCheckClickFunc(il2cpp::Object* self, il2cpp::Object* ui_button,
                                               const il2cpp::Method* m);
    using CooperateCheckEnemyCanExitFn = bool (*)(il2cpp::Object*, il2cpp::Object*, const il2cpp::Method*);
    using UiSyncCrossDaysFn = bool (*)(il2cpp::Object*, const il2cpp::Method*);
    using ActMultiV3EmoticonFn = bool (*)(il2cpp::Object*, const il2cpp::Method*);
    using CooperateBattleFinishSendFn = void (*)(il2cpp::Object*, const void*, const il2cpp::Method*);
    using CostBySideObjFn = il2cpp::Object* (*)(il2cpp::Object*, std::int32_t, const il2cpp::Method*);
    using CostUpdateFn = void (*)(il2cpp::Object*, FP, std::int32_t, const il2cpp::Method*);
    using CostInitForSideFn = void (*)(il2cpp::Object*, std::int32_t, std::int32_t, std::int32_t,
                                       std::int32_t, std::int32_t, std::int32_t, float,
                                       const il2cpp::Method*);
    using IntBySideFn = std::int32_t (*)(il2cpp::Object*, std::int32_t, const il2cpp::Method*);
    using SetIntBySideFn = std::int32_t (*)(il2cpp::Object*, std::int32_t, std::int32_t,
                                            const il2cpp::Method*);
    using CooperateStateOnInitFn = void (*)(il2cpp::Object*, std::int32_t, il2cpp::Object*,
                                            const il2cpp::Method*);
    using VoidThisIntFn = void (*)(il2cpp::Object*, std::int32_t, const il2cpp::Method*);
    static bool HookCooperateCheckEnemyCanExit(il2cpp::Object* self, il2cpp::Object* enemy,
                                               const il2cpp::Method* m);
    static void HookMultiplayerBattlePhaseEnter(il2cpp::Object* self, const il2cpp::Method* m);
    static bool HookUiSyncDataCheckCrossDays(il2cpp::Object* self, const il2cpp::Method* m);
    static bool HookActMultiV3CheckEmoticonTheme(il2cpp::Object* act_id, const il2cpp::Method* m);
    static void HookCooperateOnBattleFinishSend(il2cpp::Object* self, const void* settle_info,
                                                const il2cpp::Method* m);
    static il2cpp::Object* HookBattleCostGetCostStatus(il2cpp::Object* self, std::int32_t side,
                                                       const il2cpp::Method* m);
    static il2cpp::Object* HookBattleCostGetCostTimer(il2cpp::Object* self, std::int32_t side,
                                                      const il2cpp::Method* m);
    static void HookBattleCostUpdateCost(il2cpp::Object* self, FP fixed_delta_time, std::int32_t side,
                                         const il2cpp::Method* m);
    static void HookBattleCostInitForSide(il2cpp::Object* self, std::int32_t side, std::int32_t max_cost,
                                          std::int32_t min_cost, std::int32_t initial_cost,
                                          std::int32_t init_min_cost_up, std::int32_t init_cost_up,
                                          float cost_increase_time, const il2cpp::Method* m);
    static std::int32_t HookBattleControllerGetNumCharacterLimit(il2cpp::Object* self, std::int32_t side,
                                                                 const il2cpp::Method* m);
    static std::int32_t HookBattleControllerSetNumCharacterLimit(il2cpp::Object* self, std::int32_t value,
                                                                 std::int32_t side,
                                                                 const il2cpp::Method* m);
    static std::int32_t HookBattleControllerGetRemainingCharacterCnt(il2cpp::Object* self, std::int32_t side,
                                                                     const il2cpp::Method* m);
    static void HookCooperateSwitchOutBattleStart(il2cpp::Object* self, const il2cpp::Method* m);
    static void HookCooperateOnBeforeFirstWave(il2cpp::Object* self, il2cpp::Object* arg,
                                               const il2cpp::Method* m);
    static void HookCooperateShowIdentityOnInit(il2cpp::Object* self, std::int32_t state,
                                                il2cpp::Object* state_machine, const il2cpp::Method* m);
    static void HookCooperateShowIdentityOnEnter(il2cpp::Object* self, std::int32_t last_state,
                                                 const il2cpp::Method* m);
    static void HookCooperateTopBarOnGameReady(il2cpp::Object* self, const il2cpp::Method* m);

    il2cpp::Runtime* runtime_ = nullptr;
    bool installed_ = false;
    bool trace_active_ = false;
    bool custom_active_ = false;
    bool ep_system_active_ = false;
    bool map_director_active_ = false;
    bool attr_override_active_ = false;
    bool block_override_active_ = false;
    bool proj_tick_override_active_ = false;
    bool enemy_move_override_active_ = false;
    bool autochess_override_active_ = false;
    std::string autochess_version_id_ = "V3_1";
    bool cooperate_override_active_ = false;
    bool cooperate_shared_cost_ = false;
    bool cooperate_shared_deploy_ = false;
    bool cooperate_handshake_done_ = false;
    bool cooperate_finish_bypassed_ = false;
    std::function<void(std::string_view)> cooperate_log_fn_;
    std::uint32_t apply_modifier_depth_ = 0;
    std::uint32_t set_hp_depth_ = 0;
    std::uint32_t ability_spell_depth_ = 0;

    std::vector<Entry> listeners_;
    std::vector<std::string> errors_;
    std::vector<std::string> context_tags_;

    ApplyModifierFn orig_apply_modifier_ = nullptr;
    OnCalculateDamageFn orig_on_calc_damage_ = nullptr;
    SetHpInternalFn orig_set_hp_internal_ = nullptr;
    GetMaxEsFn orig_get_max_es_ = nullptr;
    UpdateHpRecoveryFn orig_update_hp_recovery_ = nullptr;
    OnElementBreakFn orig_on_element_break_ = nullptr;
    VoidThisFn orig_char_on_born_ = nullptr;
    VoidThisFn orig_enemy_on_born_ = nullptr;
    VoidThisFn orig_skill_start_ = nullptr;
    VoidThisFn orig_skill_end_ = nullptr;
    VoidThisFn orig_buff_on_start_ = nullptr;
    BuffFinishFn orig_buff_on_finish_ = nullptr;
    VoidThisFn orig_battle_on_tick_ = nullptr;
    CreateEnemyKeyFn orig_create_enemy_key_ = nullptr;
    CreateSkinFn orig_create_skin_ = nullptr;
    TryGetTemplateFn orig_try_get_template_ = nullptr;
    TryGetEnemyByIdFn orig_try_get_enemy_by_id_ = nullptr;
    TryGetEnemyByRefFn orig_try_get_enemy_by_ref_ = nullptr;
    LuaNodeExecFn orig_lua_node_execute_ = nullptr;
    AttributesGetValueFn orig_attr_get_value_ = nullptr;
    AttributesGetValueIntFn orig_attr_get_value_int_ = nullptr;
    BlockManagerGetRadiusFn orig_block_get_radius_ = nullptr;
    EnemyCheckMotionBlockFn orig_enemy_check_motion_block_ = nullptr;
    EntityFinishMeFn orig_entity_finish_me_ = nullptr;
    VoidThisFn orig_proj_on_born_ = nullptr;
    ProjectileDealHitFn orig_proj_deal_hit_ = nullptr;
    ProjectileHitFn orig_proj_on_hit_ = nullptr;
    VoidThisFn orig_proj_on_stop_ = nullptr;
    ProjectileHitFn orig_proj_aura_enter_ = nullptr;
    ProjectileHitFn orig_proj_aura_exit_ = nullptr;
    TileCheckBuildableFn orig_tile_check_buildable_ = nullptr;
    TileVerifyOverlapFn orig_tile_verify_overlap_ = nullptr;
    TileLocateCharacterFn orig_tile_locate_character_ = nullptr;
    BuildConditionCanBuildOrOverlapFn orig_bc_can_build_or_overlap_ = nullptr;
    DeckCardCheckBuildableFn orig_card_check_buildable_ = nullptr;
    TokenCardFetchPrefabFn orig_token_card_fetch_prefab_ = nullptr;
    ProjectileOnTickFn orig_proj_on_tick_ = nullptr;
    EnemyMoveByRouteFn orig_enemy_move_by_route_ = nullptr;
    ToggleSkillSetToggledFn orig_toggle_set_toggled_ = nullptr;
    DoApplyModifierFn orig_do_apply_modifier_ = nullptr;
    using SetAllEpInternalFn = bool (*)(il2cpp::Object*, FP, bool, const il2cpp::Method*);
    using GetEntityIntFn = std::int32_t (*)(il2cpp::Object*, const il2cpp::Method*);
    using VoidThisObjFn = void (*)(il2cpp::Object*, il2cpp::Object*, const il2cpp::Method*);
    SetEpInternalFn orig_set_ep_internal_ = nullptr;
    SetAllEpInternalFn orig_set_all_ep_internal_ = nullptr;
    GetEntityIntFn orig_get_ep_recovery_type_ = nullptr;
    EpControllerTickFn orig_ep_on_tick_ = nullptr;
    VoidThisObjFn orig_ep_reset_ = nullptr;
    VoidThisFn orig_ep_on_finish_ = nullptr;
    VoidThisFn orig_buff_on_before_ep_break_finish_ = nullptr;
    VoidThisFn orig_buff_on_ep_break_finish_ = nullptr;
    ActionNodeExecFn orig_node_assign_ep_break_to_bb_ = nullptr;
    EpReduceCooldownFn orig_ep_reduce_cooldown_ = nullptr;
    EpAbnormalFlagMaskFn orig_ep_abnormal_flag_mask_ = nullptr;
    UpdateEpRecoveryFn orig_update_ep_recovery_ = nullptr;
    OnAttributeDirtyFn orig_on_attr_dirty_ = nullptr;
    ActionNodeExecFn orig_node_is_in_ep_break_ = nullptr;
    ActionNodeExecFn orig_node_filter_ep_type_ = nullptr;
    GetEntityFpFn orig_get_min_ep_ratio_ = nullptr;
    GetEntityBoolFn orig_get_ep_is_full_ = nullptr;
    GetEntityBoolFn orig_get_is_ep_free_all_ = nullptr;
    GetEntityBoolFn orig_get_is_in_ep_break_ = nullptr;
    ActionNodeExecFn orig_node_check_ep_full_ = nullptr;
    ActionNodeExecFn orig_node_filter_ep_ratio_ = nullptr;
    FilterWithPriorWeightFn orig_filter_ep_min_hp_first_ = nullptr;
    FilterWithPriorWeightFn orig_filter_hp_first_ep_min_ = nullptr;
    FilterWithPriorWeightFn orig_filter_prefer_not_in_ep_break_ = nullptr;
    FilterWithPriorWeightFn orig_filter_prefer_in_ep_break_ = nullptr;
    TargetValidatorValidateFn orig_validator_ep_break_ = nullptr;
    VoidThisFn orig_hud_ep_update_plugin_ = nullptr;
    VoidThisObjFn orig_hud_ep_on_applied_modifier_ = nullptr;
    VoidThisObjFn orig_hud_ep_on_element_break_ = nullptr;
    VoidThisObjFn orig_giant_boss_update_ep_ = nullptr;
    VoidThisObjFn orig_giant_boss_on_element_break_ = nullptr;
    AbilityOnSpellStartFn orig_ability_on_spell_start_ = nullptr;
    CreateSkillFn orig_create_skill_ = nullptr;
    AbResourceLoadFn orig_ab_load_ = nullptr;
    AbResourceLoadFn orig_ab_load_generic_ = nullptr;
    AbLoadObserverFn ab_load_observer_ = nullptr;
    AbResourceCheckExistsFn orig_ab_check_exists_ = nullptr;
    AbResourceTryLoadFn orig_ab_try_load_ = nullptr;
    AbResourceTryLoadFn orig_ab_try_load_generic_ = nullptr;
    AbResourceLoadAsyncFn orig_ab_load_async_ = nullptr;
    AbResourceLoadAsyncFn orig_ab_load_async_generic_ = nullptr;
    ResourceRouterGetEnemyPathFn orig_router_get_enemy_path_ = nullptr;
    ArtCollectionObjArgFn orig_art_get_avatar_data_ = nullptr;
    ArtCollectionObjArgFn orig_art_get_avatar_id_ = nullptr;
    ArtCollectionObjArgFn orig_art_get_skill_icon_ = nullptr;
    ArtCollectionObjArgFn orig_art_get_illust_ = nullptr;
    ArtCollectionObjArgFn orig_art_get_enemy_icon_ = nullptr;
    ArtCollectionObjArgFn orig_art_get_enemy_boss_hp_icon_ = nullptr;
    MapInitFn orig_map_init_ = nullptr;
    BattleLoggerLogEpModFn orig_logger_log_ep_mod_ = nullptr;
    BattleLoggerLogEpBreakFn orig_logger_log_ep_break_ = nullptr;
    AutoChessTryGetVersionIdFn orig_autochess_try_get_version_id_ = nullptr;
    VoidThisFn orig_autochess_request_friends_ = nullptr;
    using UiButtonLinkCheckClickFn = bool (*)(il2cpp::Object*, il2cpp::Object*, const il2cpp::Method*);
    UiButtonLinkCheckClickFn orig_ui_button_link_check_click_ = nullptr;
    CooperateCheckEnemyCanExitFn orig_coop_check_enemy_can_exit_ = nullptr;
    VoidThisFn orig_coop_battle_phase_enter_ = nullptr;
    UiSyncCrossDaysFn orig_ui_sync_cross_days_ = nullptr;
    ActMultiV3EmoticonFn orig_act_multi_v3_emoticon_ = nullptr;
    CooperateBattleFinishSendFn orig_coop_on_battle_finish_send_ = nullptr;
    CostBySideObjFn orig_cost_get_status_ = nullptr;
    CostBySideObjFn orig_cost_get_timer_ = nullptr;
    CostUpdateFn orig_cost_update_ = nullptr;
    CostInitForSideFn orig_cost_init_for_side_ = nullptr;
    IntBySideFn orig_bc_get_num_char_limit_ = nullptr;
    SetIntBySideFn orig_bc_set_num_char_limit_ = nullptr;
    IntBySideFn orig_bc_get_remaining_char_cnt_ = nullptr;
    VoidThisFn orig_coop_switch_out_battle_start_ = nullptr;
    VoidThisObjFn orig_coop_on_before_first_wave_ = nullptr;
    CooperateStateOnInitFn orig_coop_show_identity_on_init_ = nullptr;
    VoidThisIntFn orig_coop_show_identity_on_enter_ = nullptr;
    VoidThisFn orig_coop_topbar_on_game_ready_ = nullptr;
};

}  // namespace ark::engine
