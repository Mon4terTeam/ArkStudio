#pragma once

#include <nlohmann/json.hpp>

#include <array>
#include <cstdint>
#include <filesystem>
#include <map>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <unordered_map>
#include <utility>
#include <vector>

namespace ark::engine {

// ============================================================================
// Unified Declarative Manifest AST (`ark-custom-manifest-v2`)
// Pure data — zero Lua code, zero hardcoded operator/boss primitives,
// 100% aligned with Arknights 2.8.01 native IL2CPP types & enums.
// ============================================================================

struct CustomRangeDef {
    std::string id;
    std::vector<std::pair<std::int32_t, std::int32_t>> grids;  // (row, col)
};

// Mirrors all 5 fields of Torappu.AttributeModifierData+AttributeModifier
struct AttrModDef {
    std::int32_t attribute_type = 0;             // Torappu.AttributeType
    std::int32_t formula_item = 0;               // AttributeModifier.FormulaItemType
    float value = 0.0f;
    bool load_from_blackboard = false;
    bool fetch_base_value_from_source_entity = false;
};

struct BbPairDef {
    std::string key;
    float value = 0.0f;
    std::optional<std::string> value_str;
};

// Mirrors Torappu.Battle.TargetOptions value struct
struct TargetOptionsDef {
    std::int32_t target_side = 2;                     // Torappu.Battle.SideType
    std::int32_t target_motion = 3;                   // Torappu.MotionMask
    std::int32_t target_category = 1;                 // Torappu.Battle.EntityCategory
    bool enable_advanced_options = false;
    bool ignore_target_free = false;
    bool ignore_ally_target_free = false;
    bool ignore_heal_free = false;
    bool ignore_motion_mode = false;
    bool ignore_target_side = false;
    bool exclude_some_abnormal_flags = false;
    bool contain_some_abnormal_flags = false;
    std::int32_t exclude_abnormal_flag = 0;           // Torappu.AbnormalFlag
    std::int32_t contain_abnormal_flag = 0;           // Torappu.AbnormalFlag
    std::vector<std::string> excluded_buff_keys;
    std::int32_t purpose_mask = 0;                    // Torappu.Battle.ActionPurposeMask
    std::int32_t profession_mask = 0;                 // Torappu.ProfessionCategory
    bool check_unit_type = false;
    std::int32_t unit_type_mask = 0;                  // Torappu.Battle.UnitTypeMask
    bool only_ignore_some_of_target_free_case = false;
    std::int32_t abnormal_flag = 0;                   // Torappu.AbnormalFlag
    std::int32_t abnormal_combo = 0;                  // Torappu.AbnormalCombo
};

struct ActionNodeDef;

struct ActionNodeFieldDef {
    enum class Kind {
        Bool,
        Int,
        Float,
        String,
        Fp,
        StringArray,
        IntArray,
        BuffData,
        BuffDataArray,
        TargetOptions,
        ActionNode,
        ActionNodeArray,
    };
    std::string name;
    Kind kind = Kind::Int;
    bool b = false;
    std::int64_t i = 0;
    double d = 0.0;
    std::string s;
    std::vector<std::string> sa;
    std::vector<std::int64_t> ia;
    std::string buff_key;
    std::vector<std::string> buff_keys;
    TargetOptionsDef target_options{};
    std::shared_ptr<ActionNodeDef> child_node;
    std::vector<ActionNodeDef> child_nodes;
};

struct ActionNodeDef {
    std::string node_type;  // Subclass under Torappu.Battle.Action.Nodes+<node_type>
    std::vector<ActionNodeFieldDef> fields;
};

struct CustomElementManifestDef {
    std::string key;
    float char_break_duration = 10.0f;
    float enemy_break_duration = 10.0f;
    std::vector<std::string> char_break_buffs;
    std::vector<std::string> enemy_break_buffs;
    double max_ep_override = 0.0;       // <= 0 follows entity.get_maxEp() (1000 normal/elite, 2000 boss)
    double char_break_damage = 0.0;     // Instant burst on ally char break
    double enemy_break_damage = 0.0;    // Instant burst on enemy break
    std::int32_t break_damage_type = 5; // Torappu.Battle.DamageType (default 5 = ELEMENT)
    bool healable = true;               // Vanilla Wandering Medic TargetType.EP + ADD healing
    bool natural_recovery = true;       // EP_RECOVERY_PER_SEC natural recovery
    bool respect_ep_resistance = true;  // BattleFormula.CalculateElementDamage (EP_RESISTANCE + 5% floor)
    bool has_ui_color = false;
    std::array<float, 4> ui_color{1.0f, 0.88f, 0.20f, 1.0f};
    bool has_ui_break_color = false;
    std::array<float, 4> ui_break_color{1.0f, 0.94f, 0.35f, 1.0f};
    std::string ui_icon_path;
};

// Complete 39-field Torappu.BuffData + 6-field AttributeModifierData + BuffTemplate fields
struct CustomBuffDef {
    std::string buff_key;
    bool load_from_db = false;
    bool is_durable_buff = false;
    bool is_damage_missable = false;
    bool is_silenceable = false;
    bool is_stunnable = false;
    bool is_freezable = false;
    bool is_levitatable = false;
    bool is_ground_boundable = false;
    std::int32_t status_resistable = 2;  // BuffData.StatusResistable: NO=0, YES=1, AUTOMATIC=2
    std::string template_key;            // Empty = auto (buff_key if events/effect_key non-empty, else "empty")
    std::string effect_key;              // BuffTemplate.effectKey / BuffTemplateDBData.effectKey
    bool disable_override = false;
    std::string override_key;            // Empty = buff_key
    std::int32_t override_type = 2;      // BuffData.OverrideType: DEFAULT=0, STACK=1, UNIQUE=2, EXTEND=3, EXTEND_TIME=4
    std::int32_t max_stack_cnt = 1;
    bool refresh_remaining_time_when_stack_max = false;
    bool clear_all_stack_cnt_when_time_up = false;
    std::int32_t max_valid_stack_cnt = -1;
    bool independent_character_source = false;
    std::string override_effect_key;
    bool override_on_event_priority = false;
    std::int32_t on_event_priority = 0;  // BuffData.OnEventPriority
    std::string audio_signal;
    std::int32_t life_time_type = 2;     // Torappu.LifeType: IMMEDIATELY=0, LIMITED=1, INFINITY=2, CUSTOM=3
    bool take_snapshot_when_extend = false;
    std::string duration_key;
    std::string remaining_time_key;
    float life_time = 0.0f;              // BuffData.lifeTime
    std::int32_t trigger_life_type = -1; // -1 = auto (0 if trigger_interval <= 0; else 1 if trigger_cnt > 0 else 2)
    std::int32_t trigger_cnt = 0;
    float trigger_interval = -1.0f;
    bool wait_first_trigger_interval = false;  // BuffData.waitFirstTriggerInterval
    float first_trigger_interval = -1.0f;
    std::int32_t priority = -1;
    std::vector<std::string> priority_bb_keys;
    bool strip_blackboard_params_with_buff_key = false;
    bool enable_init_direction_from_source = false;

    // AttributeModifierData (all 6 fields)
    std::vector<AttrModDef> attr_modifiers;
    std::vector<std::int32_t> abnormal_flags;
    std::vector<std::int32_t> abnormal_immunes;
    std::vector<std::int32_t> abnormal_antis;
    std::vector<std::int32_t> abnormal_combos;
    std::vector<std::int32_t> abnormal_combo_immunes;

    std::vector<BbPairDef> blackboard;
    // Key = Torappu.Battle.Buff+Event enum int
    std::map<std::int32_t, std::vector<ActionNodeDef>> events;
};

// Native Talent metadata + initial buff keys (1:1 with Torappu.TalentData)
struct CustomTalentDef {
    std::string id;
    std::string name;
    std::string description;
    std::string range_id;
    std::string token_key;  // TalentData.tokenKey (read natively by BattleDataConverter)
    std::vector<std::string> buff_keys;
};

// Native CharacterNonPhysicsAuraAbility / GlobalAuraAbility / AuraAbilityRealCheck declaration
struct CustomAuraDef {
    std::string id;
    std::string active_when = "always";       // "always" | "skill_active"
    std::string range_mode = "attack_range";  // "attack_range" | "global"
    std::string range_id;
    std::string ability_class;                // Optional explicit 2.8.01 AuraAbility subclass
    std::optional<bool> use_owner_attack_range;
    std::int32_t target_side = 1;             // SideType (1=ALLY, 2=ENEMY, 3=BOTH)
    std::int32_t target_motion = 3;           // MotionMask (1=WALK, 2=FLY, 3=ALL)
    std::int32_t target_category = 1;         // EntityCategory (1=DEFAULT, 2=TRAP_OR_ITEM, 4=OBSTACLE)
    std::int32_t self_option = 1;             // AuraAbility.SelfOption (0=DEFAULT, 1=INCLUDE, 2=EXCLUDE)
    bool remove_when_target_leave = true;
    bool remove_when_detached = true;
    bool listen_unit_reborn_event = true;
    std::optional<bool> force_tick;
    float interval = 0.0f;
    std::optional<TargetOptionsDef> target_options;
    std::vector<std::string> buff_keys;
    std::vector<std::string> passive_buff_keys;
    std::vector<std::string> effects;
};

// Native Torappu.Battle.Abilities.ProjectileAuraAbility declaration
struct CustomProjectileAuraDef {
    std::string id;
    std::string active_when = "always";          // "always" | "skill_active"
    float radius = 0.0f;                         // >0 -> CircleRange + CircleCollider2D(radius)
    std::array<float, 3> offset{0.0f, 0.0f, 0.0f}; // Unity Transform.localPosition of aura GO
    std::string range_id;                        // non-empty -> ConstBoxRange(_rangeId)
    std::int32_t target_side = 2;                // Relative SideType (2=ENEMY i.e. hostile to owner)
    bool verify_projectile_type = false;         // ProjectileValidator._verifyProjectileType
    std::int32_t projectile_type = 0;            // ProjectileValidator._projectileType
    bool graphic_exclude = false;                // ProjectileValidator._graphicExclude
    std::vector<std::string> projectile_keys;    // ProjectileValidator._projectileKeys
    bool only_source_is_me = false;              // ProjectileValidator._onlySourceIsMe
    std::vector<std::string> effects;            // ProjectileAuraAbility._effects
    // Optional vanilla ProjectileAuraBehaviour attachments (0 QuickJS)
    std::optional<float> move_scale;             // ProjectileMoveScaleBehaviour._moveScale
    bool attract_to_owner = false;               // AttractProjectileTraceTargetToOwner
    bool eliminate_on_exit = false;              // ElimateProjectileByExitRangeTime
    bool keep_alive_if_trace_target = false;     // ElimateProjectileByExitRangeTime._keepAliveIfContainsTraceTarget
    bool prob_eliminate = false;                 // ProjectileProbElimateBehaviour
    bool eliminate_on_enter = true;              // ProjectileProbElimateBehaviour._eliminateOnEnter
    std::string effect_on_eliminate_pos;         // ProjectileProbElimateBehaviour._effectOnEliminatePos
    std::string audio_signal_when_eliminate;     // ProjectileProbElimateBehaviour._audioSignalWhenEliminate
};

// Native ReplacementSkillFixed primary attack ability definition
struct ReplacementAttackDef {
    std::string ability_class = "MeleeAttack";  // "MeleeAttack" | "MultiMeleeAttack" | "RangedAttack" | "MultiRangedAttack"
    std::int32_t damage_type = 1;               // DamageType (1=PHYSICAL, 2=MAGICAL, 3=PURE, 4=HEAL, 5=ELEMENT)
    float atk_scale = 1.0f;
    std::int32_t element_damage_type = 0;       // ElementType
    float ep_damage_ratio = 0.0f;
    std::int32_t additional_times = 0;
    float trigger_delta = 0.1f;
    bool split_damage = false;
    std::string projectile_key;
    std::string anim_key = "Attack";
    std::vector<std::string> active_buff_keys;
};

// Clean native attack / selector / projectile configuration (base_attack & skills[].attack_override)
struct AttackProfileDef {
    bool enabled = false;
    std::string ability_class;            // "MeleeAttack" | "RangedAttack" | "Heal" | "RangedHeal" | "EmptyAbility"
    std::string range_id;                 // Empty = inherit
    float range_radius = -1.0f;           // >0 explicit CircleRange collider radius (decoupled from EnemyData.rangeRadius)
    std::int32_t max_targets = 0;         // >0 explicit target count cap
    bool max_targets_by_block = false;    // Native BlockedOrAdvancedSelector._limitedMaxTargetNumToBlockedCnt
    std::optional<bool> limit_target_num; // false -> _limitTargetNum = false (unlimited-target AoE)
    std::optional<bool> use_blocked_selector;  // Explicit override over position heuristic
    std::optional<bool> keep_target;      // Wired to SelectorTrigger._keepTarget
    std::int32_t target_motion = 0;       // 0=inherit, 1=WALK, 2=FLY, 3=ALL
    std::int32_t target_side = 0;         // 0=inherit, 1=ALLY, 2=ENEMY, 3=BOTH
    std::int32_t target_priority = -1;    // -1=inherit, 0..82 = FilterUtil.FilterType
    std::optional<bool> ignore_camouflage;
    std::optional<TargetOptionsDef> target_options;
    std::int32_t damage_type = 0;         // 0=inherit, 1=PHYSICAL, 2=MAGICAL, 3=PURE, 4=HEAL, 5=ELEMENT
    float atk_scale = 0.0f;               // >0 multiplies attack scale
    std::string atk_scale_key;            // Non-empty -> _atkScaleKey; empty & atk_scale<=0 -> "atk_scale"; else ""
    std::string projectile_key;           // RangedAttack / RangedHeal _projectileKey
    std::optional<std::string> anim_key;  // Optional override for _animKey (unset -> "Attack")
    std::optional<bool> wait_for_attack_event;  // Optional override for EasyToStartAbility._waitForAttackEvent (unset -> true)
    std::optional<bool> has_no_action_node;     // Optional override for Heal._hasNoActionNode
    bool reset_attack_cd = false;         // Reset attack cooldown / restartFSM on activation
    bool disable_combat_attack = false;   // true -> _combat = nullptr
    std::shared_ptr<AttackProfileDef> combat_attack;  // Optional explicit melee _combat profile
};

// 1:1 with vanilla Torappu.Battle.SpineAnimator+AnimationData
struct SkinAnimationDef {
    std::string anim_key;
    std::string anim_name;
    bool loop = false;
    float speed = 1.0f;
    bool ignore_missing = false;
};

// 1:1 with vanilla Torappu.Battle.SpineAnimator+CustomMixAnimSetting
struct SkinMixSettingDef {
    std::string source_anim_name;
    std::string target_anim_name;
    std::string mix_anim_name;
    std::string illegal_source_anim_name;
    std::string illegal_target_anim_name;
    bool accept_all_source = false;
};

// Pure external raw Spine 3.8 asset descriptor (loaded directly from disk relative to manifest_dir).
struct ExternalSpineDef {
    std::string skeleton_file;          // .skel (binary) or .json (text)
    std::string atlas_file;             // .atlas or .atlas.txt
    std::vector<std::string> textures;  // 1+ RGBA PNG page files
    float scale = 0.01f;                // Spine SkeletonDataAsset.scale
    float graphic_scale = 0.27f;        // Graphic root localScale
    std::array<float, 3> graphic_offset{0.0f, -0.20f, -0.06f};
    std::int32_t default_face = 1;      // SharedConsts.Direction: 1=RIGHT, 3=LEFT
    std::array<float, 3> muzzle_pos{0.0f, 1.5f, 0.0f};
    std::array<float, 3> hit_pos{0.0f, 1.3f, 0.0f};
    std::array<float, 3> head_pos{0.0f, 3.0f, -0.2f};
    bool straight_alpha = false;        // true = CPU premultiply RGB*=A for PMA shaders
    std::string initial_skin;           // optional Spine skin name (default "default")
    std::vector<SkinAnimationDef> animations;
    std::vector<SkinMixSettingDef> mix_settings;

    bool Empty() const noexcept {
        return skeleton_file.empty() || atlas_file.empty() || textures.empty();
    }
};

// 1:1 with vanilla Torappu.Battle.Abilities.ThreePartChannelingAnimation
struct ChannelingAnimDef {
    std::string begin_anim;
    std::string loop_anim;
    std::string end_anim;
    bool play_idle_anim_in_the_end = false;
};

// 1:1 with vanilla Torappu.Battle.SimpleUnitAnimatorHooker
struct ReplaceAnimPairDef {
    std::string from_anim_key;
    std::string to_anim_key;
};

struct AnimatorHookerDef {
    std::vector<std::string> exclude_anim_keys;
    std::vector<ReplaceAnimPairDef> replace_anim_pairs;
};

// Pure Native BasicSkill assembly definition (zero carrier hijacking!)
struct CustomSkillDef {
    std::int32_t slot = 1;
    std::string id;
    std::string name;
    std::string description;
    std::string icon_id;
    std::string icon_file;                  // Optional external PNG skill icon path relative to manifest dir
    std::string override_token_key;         // CharacterData.MainSkill.overrideTokenKey (native skill-bound token)
    std::string skill_class = "CastSkill";  // "CastSkill" | "CastSkillWithLimitTimes" | "CastSkillWithSuspendable" | "ToggleSkill" | "ReplacementSkill" | "PassiveSkill"
    std::int32_t sp_type = 1;               // SpType (1=INCREASE_WITH_TIME)
    std::int32_t sp_cost = 30;
    std::int32_t init_sp = 0;
    std::int32_t max_charge = 1;
    float sp_increment = 1.0f;
    std::int32_t skill_type = 1;            // Torappu.SkillType: 0=PASSIVE, 1=MANUAL, 2=AUTO
    std::int32_t duration_type = 0;         // Torappu.SkillDurationType: 0=NONE, 1=AMMO
    float duration = 20.0f;
    std::int32_t ammo_count = 0;
    bool can_discard_remaining = true;
    bool check_buff_early_finish = false;
    bool allow_no_target = true;
    bool is_overload_skill = false;
    bool play_skill_begin_anim = false;
    bool switch_to_state = false;
    bool check_finished_buff_when_stop_affect = false;
    bool recover_sp_if_target_dead = true;
    bool cancel_if_search_target_failed = false;
    bool restart_fsm_on_end = false;
    std::int32_t skill_level = 0;           // <= 0 -> 10 for op, 7 for token
    std::string range_id;
    std::vector<std::string> buff_keys;
    std::vector<std::string> passive_buff_keys;
    std::vector<std::string> during_buff_keys;
    std::vector<std::string> after_buff_keys;
    std::vector<std::string> discard_buff_keys;
    std::vector<std::string> begin_effects;
    std::vector<BbPairDef> blackboard;
    std::vector<CustomAuraDef> auras;
    std::vector<CustomProjectileAuraDef> projectile_auras;
    std::optional<ReplacementAttackDef> replacement_attack;
    AttackProfileDef attack_override{};
    std::optional<ChannelingAnimDef> channeling_anim;
    std::optional<AnimatorHookerDef> animator_hooker;
};

struct CustomOperatorDef {
    std::string id;
    std::string name;
    std::string description;
    std::string trait_description;
    std::string base_operator;            // Visual skin fallback when skin_id is empty
    std::string skin_id;                  // Optional visual skin ID or char ID
    std::string avatar_file;              // Optional external PNG avatar path relative to manifest dir
    std::string portrait_file;            // Optional external PNG full-body portrait path relative to manifest dir
    std::optional<ExternalSpineDef> external_spine;  // Optional raw Spine 3.8 files from package
    std::vector<SkinAnimationDef> skin_animations;  // Optional SpineAnimator._animations upserts
    std::vector<SkinMixSettingDef> skin_mix_settings;  // Optional SpineAnimator._mixSettings appends
    std::string sub_profession_id;
    std::int32_t rarity = 6;
    std::int32_t profession = 0;          // ProfessionCategory
    std::int32_t position = 1;            // BuildableType (1=MELEE, 2=RANGED, 3=ALL)
    std::string base_range_id;
    std::string token_key;                // CharacterData.tokenKey (native operator token binding)

    // Base stats
    std::int32_t max_hp = 2000;
    std::int32_t atk = 500;
    std::int32_t def = 500;
    float magic_resistance = 0.0f;
    std::int32_t cost = 18;
    std::int32_t block_cnt = 2;
    float base_attack_time = 1.2f;
    float attack_speed = 100.0f;
    std::int32_t respawn_time = 70;
    float hp_recovery_per_sec = 0.0f;
    float sp_recovery_per_sec = 1.0f;
    std::int32_t taunt_level = 0;
    std::int32_t max_deploy_count = 1;
    bool stun_immune = false;
    bool silence_immune = false;
    bool sleep_immune = false;
    bool frozen_immune = false;
    bool levitate_immune = false;

    // Vanilla Character fields
    bool occupy_deploy_cnt = true;
    bool need_specify_direction = true;
    bool exclude_occupied_by_walk_enemy = false;
    float withdraw_cost_recover_ratio = 0.5f;
    float max_withdraw_cost_ratio_of_raw_cost = 1.0f;
    std::int32_t motion_mode = 0;         // Torappu.MotionMode: 0=WALK, 1=FLY
    std::int32_t block_mode = 0;          // Torappu.MotionMode: 0=WALK, 1=FLY

    std::vector<CustomTalentDef> talents;
    std::vector<CustomSkillDef> skills;
    std::int32_t selected_skill_slot = 1;
    std::vector<std::string> on_born_buff_keys;
    AttackProfileDef base_attack{};
    std::vector<CustomAuraDef> auras;
    std::vector<CustomProjectileAuraDef> projectile_auras;

    std::int32_t ActiveSkillIndex() const noexcept {
        if (skills.empty() || selected_skill_slot == 0) return -1;
        if (selected_skill_slot > 0) {
            for (std::size_t i = 0; i < skills.size(); ++i) {
                if (skills[i].slot == selected_skill_slot) {
                    return static_cast<std::int32_t>(i);
                }
            }
            const auto idx = static_cast<std::size_t>(selected_skill_slot - 1);
            if (idx < skills.size()) return static_cast<std::int32_t>(idx);
        }
        return 0;
    }

    const CustomSkillDef* ActiveSkill() const noexcept {
        const auto idx = ActiveSkillIndex();
        if (idx < 0 || static_cast<std::size_t>(idx) >= skills.size()) return nullptr;
        return &skills[static_cast<std::size_t>(idx)];
    }

    const AttackProfileDef& EffectiveSkillAttack() const noexcept {
        if (const CustomSkillDef* sk = ActiveSkill()) {
            if (sk->attack_override.enabled) return sk->attack_override;
        }
        static const AttackProfileDef kDefault{};
        return kDefault;
    }
};

struct CustomTokenDef {
    std::string id;
    std::string name;
    std::string description;
    std::string trait_description;
    std::string base_token;        // Visual skin fallback when skin_id is empty
    std::string skin_id;           // Optional visual skin ID or token ID
    std::string avatar_file;       // Optional external PNG avatar path relative to manifest dir
    std::string portrait_file;     // Optional external PNG portrait path relative to manifest dir
    std::optional<ExternalSpineDef> external_spine;  // Optional raw Spine 3.8 files from package
    std::vector<SkinAnimationDef> skin_animations;  // Optional SpineAnimator._animations upserts
    std::vector<SkinMixSettingDef> skin_mix_settings;  // Optional SpineAnimator._mixSettings appends
    std::string root_class = "Token"; // "Token" | "Trap"
    bool is_trap = false;             // true for manifest.traps[] or explicit trap
    bool hidden = false;              // false = visible deployable card in Deck
    std::int32_t initial_cnt = 1;
    std::int32_t profession = 128;    // 128=TOKEN, 256=TRAP
    std::int32_t position = 3;        // 0=NONE, 1=MELEE, 2=RANGED, 3=ALL
    std::string base_range_id;

    // Vanilla Token / Trap / TokenCard fields
    bool recharge_only_once = true;              // Token._rechargeOnlyOnce & TokenCard.m_rechargeOnlyOnce
    bool is_infinity = false;                    // Token._isInfinity & TokenCard.m_isInfinity
    bool withdrawable = true;                    // Trap._withdrawable
    std::int32_t side_type = 1;                  // Token._sideType (SideType.ALLY = 1)
    std::string hit_range_id;                    // Trap._hitRangeId
    std::int32_t entity_category = 1;            // 1=DEFAULT, 2=TRAP_OR_ITEM, 4=OBSTACLE
    std::optional<bool> occupy_deploy_cnt;
    std::optional<bool> exclude_occupied_by_walk_enemy;
    std::optional<bool> need_specify_direction;
    std::optional<bool> limit_by_host_attack_range;
    std::int32_t card_policy = -1;               // -1=default(0), 0=DEFAULT, 1=UNIQUE, 2=QUEUED
    std::int32_t max_deploy_cnt = 1;
    std::int32_t max_deck_stack_cnt = 1;
    std::string token_or_host_key;               // BattleCharacterData.tokenOrHostKey

    // Stats
    std::int32_t max_hp = 2000;
    std::int32_t atk = 0;
    std::int32_t def = 200;
    float magic_resistance = 10.0f;
    std::int32_t cost = 6;
    std::int32_t block_cnt = 0;
    float base_attack_time = 1.5f;
    float attack_speed = 100.0f;
    std::int32_t respawn_time = 15;
    float hp_recovery_per_sec = 0.0f;
    float sp_recovery_per_sec = 1.0f;

    std::vector<CustomTalentDef> talents;
    std::optional<CustomSkillDef> skill;
    std::vector<std::string> on_born_buff_keys;
    AttackProfileDef base_attack{};
    std::vector<CustomAuraDef> auras;
    std::vector<CustomProjectileAuraDef> projectile_auras;
};

struct EnemySkillEventActionDef {
    std::int32_t event = 4;  // AbilityStandard.Event (2=ON_CAST_START, 3=ON_CAST_END, 4=ON_SPELL_ON)
    bool only_run_once = false;
    std::vector<ActionNodeDef> actions;
};

// 1:1 with vanilla Torappu.Battle.EnemySkill + AbstractAnimatedAbility / ActiveBuffAbility
struct CustomEnemySkillDef {
    std::string key;                       // ESkillData.prefabKey & GameObject name
    std::int32_t priority = 0;
    float cooldown = 0.0f;
    float init_cooldown = 0.0f;
    std::int32_t sp_cost = 0;
    std::int32_t family_mask = 3;          // Ability.FamilyGroupMask (1=ATTACK, 2=COMBAT, 3=BOTH)
    std::string trigger_mode = "never";    // "never" (NeverTrigger) | "always" (AlwaysTrigger)
    std::int32_t max_trigger_time = -1;    // -1 = unlimited
    bool check_parent_active = false;
    bool reset_main_ability_cd_when_cast_end = true;
    bool reset_cd_wait_first_period = true;
    bool ignore_silence = true;
    bool immune_stun_when_affecting = true;
    bool add_enemy_id_to_signal_id = true;
    std::string ability_class = "EmptyAnimatedAbility";  // "EmptyAnimatedAbility" | "ActiveBuffAbility"
    std::int32_t time_mode = 1;            // AbstractAnimatedAbility.TimeMode (0=BY_TIME, 1=BY_ANIMATION, 2=BY_ANIMATION_LOOP)
    std::string anim_key;
    std::string end_anim_key = "Idle";
    bool wait_for_attack_event = true;
    bool allow_no_target = true;
    bool always_include_target = true;
    std::int32_t select_target_source = 1; // AbilityStandard.SelectTargetSource (1=FROM_OWNER, 2=FROM_INPUT)
    std::int32_t select_target_timing = 0; // AbilityStandard.SelectTargetTiming (0=AT_BEGINING)
    bool face_to_target = true;
    bool ignore_palsy_interrupt = true;
    bool affected_by_slow_down = true;
    float pre_delay = 0.0f;
    float escape_time = 0.0f;
    float max_anim_scale = -1.0f;
    std::vector<std::string> active_buff_keys;
    std::vector<BbPairDef> blackboard;
    std::vector<EnemySkillEventActionDef> event_actions;
};

struct CustomEnemyDef {
    std::string id;
    std::string name;
    std::string description;
    std::string appellation;
    std::string base_enemy;
    std::string icon_file;         // Optional external PNG enemy/boss icon path relative to manifest dir
    std::optional<ExternalSpineDef> external_spine;  // Optional raw Spine 3.8 files (zero-chassis Enemy prototype!)
    AttackProfileDef base_attack{};                  // Optional native attack profile for zero-chassis Enemy
    std::int32_t apply_way = 1;            // SourceApplyWay (1=MELEE, 2=RANGED)
    std::int32_t motion = 0;               // MotionMode (0=WALK, 1=FLY)
    std::int32_t level_type = 2;           // EnemyLevelType (0=NORMAL, 1=ELITE, 2=BOSS)
    float range_radius = -1.0f;
    float view_radius = -1.0f;
    std::int32_t life_point_reduce = 1;
    std::int32_t side_type_index = 1;      // SideTypeIndex: 0=ALLY, 1=ENEMY, 2=NEUTRAL
    std::int32_t specific_block_mask = 0;  // SideType bitmask for Enemy._specificBlockMask
    bool can_not_exit = false;             // Enemy._canNotExit / m_canNotExit
    bool not_count_in_total = false;       // LevelData.EnemyData.notCountInTotal
    bool mark_unharmful = false;           // Enemy.MarkUnharmful
    bool dont_log_in_stats = false;        // Enemy.DontLogInEnemyStatsWhenFinished
    std::vector<std::string> enemy_tags;

    std::int32_t max_hp = 60000;
    std::int32_t atk = 900;
    std::int32_t def = 650;
    float magic_resistance = 35.0f;
    float move_speed = 0.55f;
    float attack_speed = 100.0f;
    float base_attack_time = 2.4f;
    std::int32_t block_cnt = 0;
    std::int32_t mass_level = 6;
    float hp_recovery_per_sec = 0.0f;
    float ep_damage_resistance = 0.0f;
    float ep_resistance = 0.0f;
    bool stun_immune = false;
    bool silence_immune = false;
    bool sleep_immune = false;
    bool frozen_immune = false;
    bool levitate_immune = false;

    std::vector<std::string> on_born_buff_keys;
    std::vector<BbPairDef> talent_blackboard;  // 1:1 with Torappu.LevelData+EnemyData.talentBlackboard
    std::vector<CustomProjectileAuraDef> projectile_auras;
    std::vector<CustomEnemySkillDef> skills;   // Native Torappu.Battle.EnemySkill[]
};

struct ExternalAssetDef {
    std::string bundle_path;
    std::string asset_name;
};

struct PreloadManifestDef {
    std::vector<std::string> effects;
    std::vector<std::string> projectiles;
    std::vector<std::string> enemies;
    std::vector<std::string> skins;

    bool Empty() const noexcept {
        return effects.empty() && projectiles.empty() && enemies.empty() && skins.empty();
    }
};

struct CustomScriptDef {
    std::string id;
    std::string source;
};

// Generic runtime-cloned & color-graded Effect prototype synthesized from an existing Effect prefab.
// Isolated in CustomInjector's virtual_assets_ under ResourceRouter.GetEffectPath(effect_key) so the
// source Effect prefab & PoolManager entries are never mutated.
struct CustomEffectDef {
    std::string effect_key;
    std::string source_effect_key;
    float desaturate = 0.0f;  // 0.0 = unchanged, 1.0 = full Rec.709 grayscale
    std::array<float, 4> tint{1.0f, 1.0f, 1.0f, 1.0f};
    float brightness = 1.0f;
    bool grade_textures = true;  // Desaturate/tint material _RamTex color ramps on GPU when available
    std::unordered_map<std::string, std::string> sub_effect_overrides;
};

// --- Generic Declarative Stage Mechanics (`stage_mechanics`) ---

struct StageTileRewriteDef {
    bool enabled = false;
    std::optional<std::int32_t> passable_mask;
    std::optional<std::int32_t> buildable_type;
    std::optional<std::int32_t> height_type;
    std::optional<std::int32_t> advanced_build_mask;
    bool update_routes = true;
};

struct StageZoneBuffDef {
    std::vector<std::string> buff_keys;
    std::int32_t target_side = 3;    // SideType bitmask: 1=ALLY, 2=ENEMY, 3=BOTH, 4=NEUTRAL, 7=ALL
    std::int32_t target_motion = 3;  // MotionMask: 1=WALK, 2=FLY, 3=ALL
    bool include_tokens = false;
    bool include_traps = false;
    std::uint32_t source_uid = 0;    // 0 = self (target as buff source), >0 = explicit live source entity UID
};

struct StageZoneDef {
    std::string id;
    std::string kind = "generic";
    std::string style;
    bool active = true;
    std::vector<std::pair<std::int32_t, std::int32_t>> tiles;    // Fixed (row, col) tiles
    std::uint32_t host_uid = 0;                                  // Dynamic unit-bound zone host UID
    std::int32_t radius = -1;                                    // Chebyshev radius >= 0 around center/host
    std::string range_id;                                        // Optional RangeDB id (rotated by host dir)
    std::vector<std::pair<std::int32_t, std::int32_t>> offsets;  // Relative (dr, dc) offsets
    std::optional<std::pair<std::int32_t, std::int32_t>> center; // Explicit center (row, col)
    std::vector<std::string> tags;
    nlohmann::json params = nlohmann::json::object();
    std::vector<StageZoneBuffDef> zone_buffs;
    StageTileRewriteDef tile_rewrite{};
};

struct StageLinkDef {
    std::string id;
    std::string from_zone;
    std::string to_zone;
    bool bidirectional = false;
    std::string kind = "generic";
    std::string style;
    std::int32_t delay_frames = 0;
    bool active = true;
    std::vector<std::string> tags;
    nlohmann::json params = nlohmann::json::object();
};

struct StageMeterDef {
    std::string id;
    double value = 0.0;
    double min_value = 0.0;
    double max_value = 100.0;
    double active_duration_sec = 0.0;
    bool auto_reset_on_max = false;
    bool reset_on_active_end = false;
    std::vector<double> thresholds;
    std::string style;
};

struct StageMechanicsDef {
    std::vector<StageZoneDef> zones;
    std::vector<StageLinkDef> links;
    std::vector<StageMeterDef> meters;

    bool Empty() const noexcept {
        return zones.empty() && links.empty() && meters.empty();
    }
};

struct EpRulesManifestDef {
    bool independent_bars = false;
    bool concurrent_breaks = true;
    std::string scope = "enemies";  // "enemies" (default) | "all" | "allies" | "none"
    bool retrigger_active_break_listeners = true;
    std::string ui_mode = "carousel";  // "carousel" | "priority"
    std::uint32_t carousel_interval_frames = 45;
};

struct CustomManifest {
    std::vector<CustomRangeDef> ranges;
    std::vector<CustomElementManifestDef> custom_elements;
    std::optional<EpRulesManifestDef> ep_rules;
    std::vector<CustomEffectDef> custom_effects;
    std::vector<CustomBuffDef> buffs;
    std::vector<CustomOperatorDef> operators;
    std::vector<CustomTokenDef> tokens;
    std::vector<CustomEnemyDef> enemies;
    std::vector<CustomScriptDef> scripts;
    StageMechanicsDef stage_mechanics;
    std::unordered_map<std::string, ExternalAssetDef> external_assets;
    PreloadManifestDef preload;
    std::filesystem::path base_dir;

    bool Empty() const noexcept {
        return ranges.empty() && custom_elements.empty() && !ep_rules.has_value() &&
               custom_effects.empty() && buffs.empty() && operators.empty() && tokens.empty() &&
               enemies.empty() && scripts.empty() && stage_mechanics.Empty() &&
               external_assets.empty() && preload.Empty();
    }
};

CustomManifest ParseCustomManifest(std::string_view json_text,
                                   const std::filesystem::path& base_dir = {});

}  // namespace ark::engine
