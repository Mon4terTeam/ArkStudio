#pragma once

#include "battle_hooks.h"
#include "custom_manifest.h"
#include "il2cpp.h"

#include <array>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace ark::engine {

struct InjectionReport {
    std::vector<std::string> injected_ranges;
    std::vector<std::string> injected_buffs;
    std::vector<std::string> patched_operators;
    std::vector<std::string> patched_tokens;
    std::vector<std::string> patched_traps;
    std::vector<std::string> injected_enemies;
    std::vector<std::string> synthesized_prototypes;
    std::vector<std::string> preloaded_assets;
    std::vector<std::string> errors;
};

// Pure IL2CPP-reflection injector for RangeDB, BuffDB/BuffTemplate, CharacterDB/TokenDB/SkillDB,
// pure zero-chassis Character/Token/Trap GameObject prototypes, external AssetBundle resolution,
// BattleCharacterData, LevelData.PredefinedData.tokenCards, LevelData.EnemyData, and pure-native
// runtime BasicSkill / AuraAbility GameObject assembly (zero dirty carrier hijacking).
class CustomInjector final : public IBattleHookListener {
public:
    CustomInjector() = default;
    ~CustomInjector();

    CustomInjector(const CustomInjector&) = delete;
    CustomInjector& operator=(const CustomInjector&) = delete;

    void Attach(BattleHookBus& bus);
    void Clear(il2cpp::Runtime* runtime) noexcept;

    // Phase 1 (BEFORE BattleDataConverter.ConvertToBattlePlayerData):
    // Injects ranges, buffs, skills, CharacterDB/TokenDB entries, synthesizes zero-chassis prototypes,
    // registers external_assets, and appends manifest tokens/traps to level.predefines.tokenCards.
    void PreparePreConvert(il2cpp::Runtime& runtime, const CustomManifest& manifest,
                           il2cpp::Object* level_data);

    // Phase 2 (AFTER BattleDataConverter.ConvertToBattlePlayerData):
    // Patches BattleCharacterData for operators & tokens/traps, and registers custom enemies.
    void InjectPostConvert(il2cpp::Runtime& runtime, const CustomManifest& manifest,
                           il2cpp::Object* prepared_input);

    // Phase 3 (AFTER ResourceCollector.Gather and BEFORE PoolManager.LoadPools):
    // Pre-synthesize external Spine skins & external enemy prototypes BEFORE PoolManager.LoadPools(preloads).
    void PreSynthesizeExternalAssets(il2cpp::Runtime& runtime);

    // Preloads manifest effects, projectiles, enemies, skins, and external AssetBundle assets AFTER LoadPools.
    void PreloadManifestAssets(il2cpp::Runtime& runtime, il2cpp::Object* collector,
                               il2cpp::Object* preload_configs, const CustomManifest& manifest);

    // Resolve a visual skin ID and underlying visual char ID via SkinDB (safe for operators & tokens).
    // When `skin_id` is an enemy key (`enemy_*`), prefers the synthetic `SkinDB` entry `<unit_id>@<skin_id>`.
    static void ResolveVisualSkin(il2cpp::Runtime& runtime, std::string_view skin_id,
                                  std::string_view fallback_id, std::int32_t phase,
                                  std::string& out_skin_id, std::string& out_char_id,
                                  std::string_view unit_id = {});

    // Ensure custom BuffData / BuffTemplate remain registered in BuffDB even after LoadBuffTemplatesIfNot().
    void EnsureBuffDbSynced(il2cpp::Runtime& runtime);

    // Retrieve rooted BuffData* by key (nullptr if official/unregistered).
    il2cpp::Object* FindCustomBuffData(il2cpp::Runtime& runtime, std::string_view key) const noexcept;
    // Retrieve rooted LevelData.EnemyData* by custom enemy id.
    il2cpp::Object* FindCustomEnemyData(il2cpp::Runtime& runtime, std::string_view id) const noexcept;

    // Shared pure-native AuraAbility builder (used by both OnCreateSkill and synthesized _commonAbilities).
    il2cpp::Object* BuildAuraAbilityOnGo(il2cpp::Runtime& rt, il2cpp::Object* aura_go,
                                         const CustomAuraDef& aura,
                                         const std::vector<std::string>& extra_passive_buff_keys);

    const InjectionReport& Report() const noexcept { return report_; }

    // IBattleHookListener overrides
    void OnBattleReset(il2cpp::Runtime* rt) noexcept override { Clear(rt); }
    void OnEngineShutdown(il2cpp::Runtime* rt) noexcept override { Clear(rt); }
    il2cpp::Object* OnCreateSkill(il2cpp::Object* skill_data) override;
    il2cpp::Object* OnResolveCustomAsset(std::string_view logical_path) override;
    bool OnCheckCustomAssetExists(std::string_view logical_path) override;
    std::optional<std::string> OnResolveEnemyPrefabKey(std::string_view enemy_key) override;
    std::optional<std::string> OnResolveSkinKey(std::string_view key) override;
    void OnPostCreateSkin(std::string_view unit_id, il2cpp::Object* animator) override;
    bool OnTryGetBuffTemplate(std::string_view template_key, il2cpp::Object** out_template) override;
    bool OnTryGetEnemyData(std::string_view enemy_id, std::int32_t level,
                           il2cpp::Object** out_enemy_data) override;
    void OnTokenCardFetchDataFromPrefab(il2cpp::Object* token_card, il2cpp::Object* character) override;
    void OnCharacterBorn(il2cpp::Object* character) override;
    void OnEntityFinish(il2cpp::Object* entity, std::int32_t reason) override;
    void OnEnemyBorn(il2cpp::Object* enemy) override;
    il2cpp::Object* OnOverrideArtCollectionAvatar(il2cpp::Object* art, il2cpp::Object* char_data,
                                                  std::string_view avatar_id) override;
    il2cpp::Object* OnOverrideArtCollectionSkillIcon(il2cpp::Object* art, il2cpp::Object* skill_data) override;
    il2cpp::Object* OnOverrideArtCollectionIllust(il2cpp::Object* art, il2cpp::Object* char_data) override;
    il2cpp::Object* OnOverrideArtCollectionEnemyIcon(il2cpp::Object* art, std::string_view enemy_id,
                                                     bool is_boss_hp) override;

    // Reusable runtime PNG -> UnityEngine.Sprite loader (cached & GC-rooted until Clear()).
    il2cpp::Object* LoadExternalUiSprite(il2cpp::Runtime& rt, const std::string& png_path);

private:
    enum class SingletonDbSlot : std::uint8_t {
        RangeDbDataMap = 0,
        BuffDbDataMap = 1,
        BuffDbTemplates = 2,
        BuffTemplateDbDataMap = 3,
        SkillDbDataMap = 4,
        CharacterDbDataMap = 5,
        TokenDbDataMap = 6,
        SkinDbCharSkins = 7,
    };
    static constexpr std::size_t kSingletonDbSlotCount = 8;

    struct DbEntryBackup {
        bool had_original = false;
        il2cpp::ScopedRoot original_root;
    };

    struct SkillModeSwitchConfig {
        bool switch_to_mode1 = false;
        bool restart_fsm = false;
    };

    struct EnemyConfig {
        std::int32_t side_type_index = 1;      // 0=ALLY, 1=ENEMY, 2=NEUTRAL
        std::int32_t specific_block_mask = 0;  // SideType bitmask
        bool can_not_exit = false;
        bool not_count_in_total = false;
        bool mark_unharmful = false;
        bool dont_log_in_stats = false;
    };

    struct ProtoBuildParams {
        std::string unit_id;
        std::string root_component_qname;
        bool is_token = false;
        bool is_trap_root = false;
        std::int32_t profession = 0;
        std::int32_t position = 1;
        std::int32_t atk = 0;
        std::int32_t block_cnt = 0;
        std::string base_range_id;
        AttackProfileDef base_attack{};
        bool has_skill_mode = false;
        std::string skill_mode_range_id;
        AttackProfileDef skill_attack{};
        std::optional<AnimatorHookerDef> skill_animator_hooker;
        std::int32_t skill_mode_ammo_count = 0;
        bool need_blocked_selector_mode0 = false;
        std::vector<std::string> innate_buff_keys;
        std::vector<CustomAuraDef> always_auras;
        std::vector<CustomProjectileAuraDef> always_projectile_auras;
        bool occupy_deploy_cnt = true;
        bool need_specify_direction = true;
        bool exclude_occupied_by_walk_enemy = false;
        bool limit_by_host_attack_range = false;
        std::int32_t motion_mode = 0;
        std::int32_t block_mode = 0;
        float withdraw_cost_recover_ratio = 0.5f;
        float max_withdraw_cost_ratio_of_raw_cost = 1.0f;
        std::int32_t side_type = 1;
        std::int32_t entity_category = 1;
        std::int32_t card_policy = 0;
        bool is_infinity = false;
        bool recharge_only_once = true;
        bool withdrawable = true;
        std::string hit_range_id;
    };

    struct SkinAnimOverrides {
        std::vector<SkinAnimationDef> animations;
        std::vector<SkinMixSettingDef> mix_settings;
        bool Empty() const noexcept { return animations.empty() && mix_settings.empty(); }
    };

    struct ExternalSpineRoute {
        std::string unit_id;
        ExternalSpineDef def;
        SkinAnimOverrides extra_overrides;
        std::int32_t layer = 10;  // Unity Layer 10 = ALLY
    };

    void TrackedDictPut(il2cpp::Runtime& rt, SingletonDbSlot slot, il2cpp::Object* dict,
                        std::string_view key, il2cpp::Object* val_obj);
    bool IsOfficialBuffTemplateKey(il2cpp::Runtime& rt, std::string_view key) const;
    std::string ResolveEffectiveTemplateKey(il2cpp::Runtime& rt, const CustomBuffDef& def);
    il2cpp::Object* BuildBuffData(il2cpp::Runtime& rt, const CustomBuffDef& def);
    void RegisterCustomBuffTemplate(il2cpp::Runtime& rt, const CustomBuffDef& def);
    il2cpp::Object* ResolveBuffData(il2cpp::Runtime& rt, std::string_view key);
    il2cpp::Object* BuildBuffDataArray(il2cpp::Runtime& rt, const std::vector<std::string>& keys);
    il2cpp::Object* BuildActionNode(il2cpp::Runtime& rt, const ActionNodeDef& def);
    il2cpp::Object* BuildTargetValidator(il2cpp::Runtime& rt, il2cpp::Object* go,
                                         const CustomAuraDef& aura, bool use_in_attack_range);
    il2cpp::Object* CreateChildAuraAbility(il2cpp::Runtime& rt, il2cpp::Object* parent_tf,
                                           const CustomAuraDef& aura, std::size_t idx,
                                           std::vector<il2cpp::Object*>& child_gos);
    il2cpp::Object* BuildProjectileAuraAbilityOnGo(il2cpp::Runtime& rt, il2cpp::Object* aura_go,
                                                   const CustomProjectileAuraDef& def);

    il2cpp::Object* BuildUnitMode(il2cpp::Runtime& rt, std::string_view mode_name,
                                  il2cpp::Object* dir_tf, il2cpp::Object* root_tf,
                                  const ProtoBuildParams& p, const AttackProfileDef& profile,
                                  std::string_view explicit_range_id, bool force_blocked_selector,
                                  std::int32_t ammo_count = 0,
                                  const AnimatorHookerDef* hooker_def = nullptr);
    void SynthesizeAndRegisterPrototype(il2cpp::Runtime& rt, const ProtoBuildParams& p);
    void SynthesizeCharacterPrototype(il2cpp::Runtime& rt, const CustomOperatorDef& op);
    void SynthesizeTokenPrototype(il2cpp::Runtime& rt, const CustomTokenDef& tok);
    void RegisterExternalSpineSkin(il2cpp::Runtime& rt, std::string_view unit_id,
                                   const ExternalSpineDef& spine_def,
                                   std::string_view fallback_char_id,
                                   std::int32_t skin_type, std::int32_t phase,
                                   std::int32_t layer,
                                   const SkinAnimOverrides& extra_overrides,
                                   std::string& out_skin_id, std::string& out_char_id);
    il2cpp::Object* BuildExternalSpineGraphic(il2cpp::Runtime& rt, std::string_view unit_id,
                                              std::string_view go_name, const ExternalSpineDef& def,
                                              const SkinAnimOverrides& extra_overrides,
                                              std::int32_t layer, bool apply_offset_on_root,
                                              il2cpp::Object** out_spine_animator);
    il2cpp::Object* SynthesizeExternalSpineSkin(il2cpp::Runtime& rt, std::string_view logical_path,
                                                const ExternalSpineRoute& route);
    il2cpp::Object* SynthesizeExternalEnemyPrototype(il2cpp::Runtime& rt, std::string_view logical_path,
                                                     const CustomEnemyDef& def);
    il2cpp::Object* SynthesizeCustomEffectPrototype(il2cpp::Runtime& rt, const CustomEffectDef& def);
    il2cpp::Object* LoadExternalUiIllust(il2cpp::Runtime& rt, il2cpp::Object* art_collection,
                                         const std::string& unit_id, const std::string& png_path);

    void RegisterSkillInDb(il2cpp::Runtime& rt, std::string_view unit_id,
                           const CustomSkillDef& skill_in,
                           const std::vector<CustomAuraDef>& unit_auras, bool merge_skill_auras,
                           bool is_token, std::string_view fallback_icon_id, bool needs_mode1,
                           std::string& out_eff_skill_id);
    void RegisterOperatorInCharDb(il2cpp::Runtime& rt, const CustomOperatorDef& op,
                                  const std::vector<std::string>& skill_ids);
    void RegisterTokenInCharDb(il2cpp::Runtime& rt, const CustomTokenDef& tok,
                               const std::string& skill_id);
    void InjectPredefinedTokenCards(il2cpp::Runtime& rt, const CustomManifest& manifest,
                                    il2cpp::Object* level_data);
    void InjectLevelEnemyDbRefs(il2cpp::Runtime& rt, const CustomManifest& manifest,
                                il2cpp::Object* level_data);

    void PopulateTalentsAndTrait(il2cpp::Runtime& rt, il2cpp::Object* target_cd,
                                 const std::vector<CustomTalentDef>& talents,
                                 const std::string& trait_desc,
                                 const std::string& fallback_desc);
    void PatchMainSkillAndDb(il2cpp::Runtime& rt, il2cpp::Object* target_cd,
                             std::string_view unit_id, const CustomSkillDef& skill_in,
                             const std::vector<CustomAuraDef>& unit_auras, bool needs_mode1,
                             bool is_token);

    void InjectRanges(il2cpp::Runtime& rt, const std::vector<CustomRangeDef>& ranges);
    void InjectBuffs(il2cpp::Runtime& rt, const std::vector<CustomBuffDef>& buffs);
    void PatchOperators(il2cpp::Runtime& rt, const std::vector<CustomOperatorDef>& ops,
                        il2cpp::Object* prepared_input);
    void PatchTokens(il2cpp::Runtime& rt, const std::vector<CustomTokenDef>& tokens,
                     const std::vector<CustomOperatorDef>& operators,
                     il2cpp::Object* prepared_input);
    void BuildCustomEnemies(il2cpp::Runtime& rt, const std::vector<CustomEnemyDef>& enemies);

    BattleHookBus* bus_ = nullptr;
    il2cpp::Runtime* bound_runtime_ = nullptr;
    InjectionReport report_{};

    std::unordered_map<std::string, il2cpp::ScopedRoot> buff_datas_;
    std::unordered_map<std::string, il2cpp::ScopedRoot> buff_templates_;
    std::unordered_map<std::string, il2cpp::ScopedRoot> buff_template_db_datas_;
    std::unordered_map<std::string, il2cpp::ScopedRoot> enemy_datas_;
    std::unordered_map<std::string, il2cpp::ScopedUnityObject> virtual_assets_;
    std::unordered_map<std::string, ExternalAssetDef> external_assets_;
    std::unordered_map<std::string, il2cpp::ScopedRoot> loaded_external_bundles_;
    std::unordered_map<std::string, il2cpp::ScopedRoot> loaded_external_objects_;
    std::vector<il2cpp::ScopedUnityObject> owned_unity_objects_;
    std::vector<il2cpp::ScopedRoot> owned_roots_;
    std::array<std::unordered_map<std::string, DbEntryBackup>, kSingletonDbSlotCount> db_backups_;

    std::unordered_map<std::string, CustomSkillDef> custom_skills_;
    std::unordered_map<std::string, SkillModeSwitchConfig> skill_mode_switch_;
    std::unordered_map<std::string, std::string> op_skin_routes_;
    std::unordered_map<std::string, ExternalSpineRoute> external_spine_routes_;
    std::unordered_map<std::string, CustomEnemyDef> external_enemy_routes_;
    std::unordered_map<std::string, SkinAnimOverrides> unit_skin_animations_;
    std::unordered_map<std::string, std::string> enemy_chassis_routes_;
    std::unordered_map<std::string, CustomTokenDef> token_configs_;
    std::unordered_map<std::string, EnemyConfig> enemy_configs_;
    std::unordered_map<std::string, std::string> ui_avatar_files_;
    std::unordered_map<std::string, std::string> ui_portrait_files_;
    std::unordered_map<std::string, std::string> ui_skill_icon_files_;
    std::unordered_map<std::string, std::string> ui_enemy_icon_files_;
    std::unordered_map<std::string, il2cpp::ScopedUnityObject> ui_sprite_cache_;
    std::unordered_map<std::string, il2cpp::ScopedRoot> ui_illust_cache_;
};

}  // namespace ark::engine
