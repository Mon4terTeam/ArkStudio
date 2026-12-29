#pragma once

#include "battle_hooks.h"
#include "custom_injector.h"
#include "custom_manifest.h"
#include "il2cpp.h"

#include <nlohmann/json.hpp>

#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace ark::engine {

// Generic pure-C++20 battle lifecycle coordinator for custom operators, tokens,
// traps, enemies, and custom elements. Innate passive buffs and "always" auras
// live natively on synthesized zero-chassis Unit._commonAbilities; skill mode
// switches and AMMO AbilityEventCounters live natively on UnitMode[1].
// Zero operator/boss-specific state machines.
class CustomRuntime final : public IBattleHookListener {
public:
    static CustomRuntime& Instance() noexcept;

    CustomRuntime(const CustomRuntime&) = delete;
    CustomRuntime& operator=(const CustomRuntime&) = delete;

    void Attach(BattleHookBus& bus);

    // Phase 1 (BEFORE BattleDataConverter.ConvertToBattlePlayerData):
    // Registers custom elements, ranges, buffs, skills, CharacterDB/TokenDB,
    // synthesizes zero-chassis prototypes, external assets, and predefined token cards.
    void PreparePreConvert(il2cpp::Runtime& runtime, const CustomManifest& manifest,
                           il2cpp::Object* level_data);

    // Phase 2 (AFTER BattleDataConverter.ConvertToBattlePlayerData, BEFORE ResourceCollector.Gather):
    // Patches BattleCharacterData for operators/tokens and registers custom enemies.
    void PrepareForBattle(il2cpp::Runtime& runtime, const CustomManifest& manifest,
                          il2cpp::Object* prepared_input);

    // Phase 3 (AFTER ResourceCollector.Gather, BEFORE PoolManager.LoadPools):
    // Preloads manifest effects, projectiles, enemies, skins, and external AssetBundles.
    void PreSynthesizeExternalAssets(il2cpp::Runtime& runtime);
    void PreloadManifestAssets(il2cpp::Runtime& runtime, il2cpp::Object* collector,
                               il2cpp::Object* preload_configs);

    // Clean up GC roots and per-battle instance state when a battle ends or resets.
    void Reset(il2cpp::Runtime* runtime) noexcept;

    bool Active() const noexcept { return active_; }
    CustomInjector& Injector() noexcept { return injector_; }
    const CustomInjector& Injector() const noexcept { return injector_; }

    // Serialize generic structured JSON telemetry for DevChannel `custom_snapshot`.
    nlohmann::json SerializeSnapshotJson() const;

    // IBattleHookListener lifecycle & hook overrides
    void OnBattleReset(il2cpp::Runtime* rt) noexcept override { Reset(rt); }
    void OnEngineShutdown(il2cpp::Runtime* rt) noexcept override { Reset(rt); }
    void OnCharacterBorn(il2cpp::Object* character) override;
    void OnEntityFinish(il2cpp::Object* entity, std::int32_t reason) override;
    void OnEnemyBorn(il2cpp::Object* enemy) override;
    void OnSkillStart(il2cpp::Object* skill) override;
    void OnSkillEnd(il2cpp::Object* skill) override;
    void OnBattleTick(il2cpp::Object* controller) override;

private:
    CustomRuntime() = default;

    struct TrackedUnit {
        std::uint32_t uid = 0;
        std::string id;
        il2cpp::Object* entity = nullptr;
        std::int32_t born_frame = 0;
        bool skill_active = false;
        bool alive = true;
    };

    il2cpp::Object* AddBuffSafe(il2cpp::Object* entity, std::string_view buff_key,
                                il2cpp::Object* source, il2cpp::Object* extra_bb);

    void SyncInjectorErrors();
    void RecordError(std::string_view tag, std::string_view msg);

    BattleHookBus* bus_ = nullptr;
    il2cpp::Runtime* runtime_ = nullptr;
    CustomInjector injector_{};
    CustomManifest manifest_{};
    bool active_ = false;
    bool pre_converted_ = false;
    std::int32_t cur_frame_ = 0;
    std::size_t synced_injector_errors_ = 0;

    std::unordered_map<std::string, const CustomOperatorDef*> ops_by_id_;
    std::unordered_map<std::string, const CustomEnemyDef*> enemies_by_id_;

    std::unordered_map<std::uint32_t, TrackedUnit> op_instances_;
    std::vector<std::uint32_t> op_uids_;
    std::unordered_map<std::uint32_t, TrackedUnit> enemy_instances_;
    std::vector<std::uint32_t> enemy_uids_;

    std::vector<std::string> errors_;
};

}  // namespace ark::engine
