#pragma once

#include "battle_hooks.h"
#include "custom_manifest.h"
#include "il2cpp.h"

#include <nlohmann/json.hpp>

#include <cstdint>
#include <memory>
#include <optional>
#include <string_view>
#include <vector>

namespace ark::engine {

// Embedded deterministic QuickJS-NG ES2023 runtime hosted directly by C++20
// on BattleHookBus (zero Unity XLua dependency, zero host recompile for new
// operator/token/trap/static-projectile mechanics & zero-[Hotfix] hooks).
class ScriptEngine final : public IBattleHookListener {
public:
    static ScriptEngine& Instance() noexcept;

    ScriptEngine(const ScriptEngine&) = delete;
    ScriptEngine& operator=(const ScriptEngine&) = delete;

    void Attach(BattleHookBus& bus);

    // Initialize a fresh deterministic QuickJS-NG VM for the battle and evaluate all scripts.
    void PrepareForBattle(il2cpp::Runtime& runtime, const std::vector<CustomScriptDef>& scripts);

    // Tear down VM and clear all per-battle script state cleanly.
    void Reset() noexcept;

    bool Active() const noexcept;

    // Structured JSON telemetry merged into DevChannel `custom_snapshot`.
    nlohmann::json SerializeTelemetryJson() const;

    // IBattleHookListener overrides
    void OnBattleReset(il2cpp::Runtime* /*rt*/) noexcept override { Reset(); }
    void OnEngineShutdown(il2cpp::Runtime* /*rt*/) noexcept override { Reset(); }
    void OnBeforeApplyModifier(ApplyModifierContext& ctx) override;
    void OnAfterApplyModifier(const ApplyModifierContext& ctx) override;
    void OnAfterCalculateDamage(il2cpp::Object* source, il2cpp::Object* target,
                                AttackInfo* info) override;
    void OnBeforeSetHp(il2cpp::Object* entity, FP& value, bool force, bool no_source,
                       bool skip_reborn, std::uint32_t depth) override;
    void OnBeforeAbilitySpellStart(AbilitySpellStartContext& ctx) override;
    void OnQueryMaxEs(il2cpp::Object* entity, std::optional<FP>& override_value) override;
    void OnElementBreak(il2cpp::Object* ep_controller, std::int32_t element_type,
                        bool was_in_break_recovery) override;
    void OnElementBreakEnd(il2cpp::Object* ep_controller, std::int32_t element_type) override;
    void OnCharacterBorn(il2cpp::Object* character) override;
    void OnEnemyBorn(il2cpp::Object* enemy) override;
    void OnEntityFinish(il2cpp::Object* entity, std::int32_t reason) override;
    void OnSkillStart(il2cpp::Object* skill) override;
    void OnSkillEnd(il2cpp::Object* skill) override;
    void OnBuffStart(il2cpp::Object* buff) override;
    void OnBuffFinish(il2cpp::Object* buff, bool immediately) override;
    void OnBattleTick(il2cpp::Object* controller) override;
    bool OnLuaNodeExecute(std::string_view action_name, il2cpp::Object* blackboard,
                          std::int32_t source_type, ContextSnapshot* snapshot,
                          bool& handled) override;
    void OnOverrideAttributeValue(il2cpp::Object* attributes, std::int32_t attr_type,
                                  FP base_value, std::optional<FP>& out_value) override;
    void OnOverrideBlockRadius(il2cpp::Object* block_mgr, il2cpp::Object* blocker,
                               float base_radius, std::optional<float>& out_radius) override;
    void OnOverrideMotionModeBlockable(il2cpp::Object* enemy, il2cpp::Object* blocker,
                                       std::optional<bool>& out_blockable) override;
    void OnProjectileBorn(il2cpp::Object* projectile) override;
    bool OnBeforeProjectileDealHitTarget(il2cpp::Object* projectile, il2cpp::Object* target) override;
    void OnProjectileHitTarget(il2cpp::Object* projectile, il2cpp::Object* target) override;
    void OnProjectileStop(il2cpp::Object* projectile) override;
    void OnProjectileAuraEnter(il2cpp::Object* ability, il2cpp::Object* projectile) override;
    void OnProjectileAuraExit(il2cpp::Object* ability, il2cpp::Object* projectile) override;
    bool OnProjectileTick(il2cpp::Object* projectile, FP delta_time) override;
    bool OnEnemyMoveByRoute(il2cpp::Object* enemy, float delta_time,
                            bool& out_hanging, native::Vector2& out_delta) override;
    void OnOverrideTileBuildable(il2cpp::Object* tile, il2cpp::Object* char_data,
                                 bool spawn_manually, std::optional<bool>& out_buildable) override;
    void OnOverrideBuildConditionCanBuildOrOverlap(il2cpp::Object* tile, il2cpp::Object* source_data,
                                                   bool spawn_manually,
                                                   std::optional<bool>& out_buildable) override;
    void OnOverrideCardBuildable(il2cpp::Object* card, il2cpp::Object* tile,
                                 bool strict, bool ignore_adv, bool ignore_cost,
                                 std::optional<bool>& out_buildable) override;
    void OnOverrideTileVerifyOverlap(il2cpp::Object* tile, bool spawn_manually,
                                     std::optional<bool>& out_overlap) override;
    void OnBeforeTileLocateCharacter(il2cpp::Object* tile, il2cpp::Object* character,
                                     bool& force_enable_overlap) override;

    struct Impl;  // Opaque PIMPL (defined in script_engine_internal.h)

private:
    friend struct ScriptApi;

    ScriptEngine();
    ~ScriptEngine();

    std::unique_ptr<Impl> impl_;
};

}  // namespace ark::engine
