#include "custom_injector.h"
#include "custom_injector_internal.h"

#include <algorithm>
#include <array>
#include <set>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace ark::engine {

using il2cpp::Class;
using il2cpp::Object;
using il2cpp::Runtime;
using namespace injector_detail;

namespace {

Object* NewInstanceAuto(Runtime& rt, Class* cls) {
    return rt.New(cls, !rt.IsValueType(cls));
}

void SetFieldAuto(Runtime& rt, Object* obj, std::string_view field, Object* val_obj) {
    if (!obj) return;
    auto* cls = rt.GetObjectClass(obj);
    if (!rt.HasField(cls, field)) return;
    auto* fcls = rt.FieldClass(cls, field);
    if (rt.IsValueType(fcls)) {
        if (val_obj) {
            rt.SetField(obj, field, rt.Unbox(val_obj), rt.ValueSize(fcls));
        }
    } else {
        SetRef(rt, obj, field, val_obj);
    }
}

Class* CollectionElementClass(Runtime& rt, Class* coll_cls) {
    if (!coll_cls) return nullptr;
    if (Class* elem = rt.ArrayElementClass(coll_cls)) return elem;
    if (const auto* add_m = rt.TryFindMethod(coll_cls, "Add", 1, false)) {
        return rt.ParameterClass(add_m, 0);
    }
    return nullptr;
}

void SetCollectionField(Runtime& rt, Object* owner, std::string_view field,
                        const std::vector<Object*>& items) {
    if (!owner) return;
    auto* ocls = rt.GetObjectClass(owner);
    if (!rt.HasField(ocls, field)) return;
    auto* fcls = rt.FieldClass(ocls, field);
    if (Class* elem = rt.ArrayElementClass(fcls)) {
        Object* arr = rt.NewArray(elem, items.size());
        for (std::size_t i = 0; i < items.size(); ++i) {
            rt.ArraySetValue(arr, i, items[i]);
        }
        SetRef(rt, owner, field, arr);
        return;
    }
    Object* list = rt.New(fcls, true);
    const auto* add_m = rt.FindMethod(fcls, "Add", 1, false);
    Class* elem = rt.ParameterClass(add_m, 0);
    const bool is_val = rt.IsValueType(elem);
    for (Object* item : items) {
        if (!item) continue;
        void* arg = is_val ? rt.Unbox(item) : static_cast<void*>(item);
        std::array<void*, 1> a{arg};
        rt.Call(list, add_m, a);
    }
    SetRef(rt, owner, field, list);
}

void PopulateUnlockConditionZero(Runtime& rt, Object* owner_obj,
                                 std::string_view field = "unlockCondition") {
    if (!owner_obj) return;
    auto* owner_cls = rt.GetObjectClass(owner_obj);
    if (!rt.HasField(owner_cls, field)) return;
    auto* uc_cls = rt.FieldClass(owner_cls, field);
    Object* uc_box = NewInstanceAuto(rt, uc_cls);
    SafeSetEnum(rt, uc_box, "phase", 0);
    SafeSetField(rt, uc_box, "level", std::int32_t{1});
    SetFieldAuto(rt, owner_obj, field, uc_box);
}

Object* BuildManagedTalentData(Runtime& rt, const CustomTalentDef& td, std::size_t idx) {
    auto* t_cls = rt.FindClass("Torappu", "TalentData");
    auto* bb_cls = rt.FindClass("Torappu", "Blackboard");
    Object* obj = rt.New(t_cls, true);
    PopulateUnlockConditionZero(rt, obj, "unlockCondition");
    rt.SetField<std::int32_t>(obj, "requiredPotentialRank", 0);
    const std::string pkey = "custom_talent_" + (td.id.empty() ? std::to_string(idx) : td.id);
    SetStr(rt, obj, "prefabKey", pkey);
    SetStr(rt, obj, "name", td.name);
    SetStr(rt, obj, "description", td.description);
    if (!td.range_id.empty()) {
        SetStr(rt, obj, "rangeId", td.range_id);
    } else {
        SetRef(rt, obj, "rangeId", nullptr);
    }
    if (!td.token_key.empty()) {
        SafeSetStr(rt, obj, "tokenKey", td.token_key);
    } else {
        SafeSetRef(rt, obj, "tokenKey", nullptr);
    }
    SetRef(rt, obj, "blackboard", rt.New(bb_cls, true));
    rt.SetField<bool>(obj, "isHideTalent", false);
    return obj;
}

Object* BuildManagedTraitData(Runtime& rt, std::string_view trait_desc) {
    auto* tr_cls = rt.FindClass("Torappu", "CharacterData+TraitData");
    auto* bb_cls = rt.FindClass("Torappu", "Blackboard");
    Object* obj = rt.New(tr_cls, true);
    PopulateUnlockConditionZero(rt, obj, "unlockCondition");
    rt.SetField<std::int32_t>(obj, "requiredPotentialRank", 0);
    SetRef(rt, obj, "blackboard", rt.New(bb_cls, true));
    // Exact official HG field name (typo without 'i') verified in 2.8.01 dump.cs
    SetStr(rt, obj, "overrideDescripton", trait_desc);
    SetStr(rt, obj, "prefabKey", "");
    return obj;
}

AttackProfileDef OverlayAttackProfile(const AttackProfileDef& base,
                                      const AttackProfileDef& over) {
    AttackProfileDef eff = base;
    if (!over.enabled) return eff;
    eff.enabled = true;
    if (!over.ability_class.empty()) eff.ability_class = over.ability_class;
    if (!over.range_id.empty()) eff.range_id = over.range_id;
    if (over.limit_target_num.has_value()) {
        eff.limit_target_num = over.limit_target_num;
        if (!*over.limit_target_num) {
            eff.max_targets = 0;
            eff.max_targets_by_block = false;
        }
    }
    if (over.max_targets_by_block) {
        eff.max_targets_by_block = true;
        eff.max_targets = 0;
        if (!over.limit_target_num.has_value()) eff.limit_target_num = std::nullopt;
    } else if (over.max_targets > 0) {
        eff.max_targets = over.max_targets;
        eff.max_targets_by_block = false;
        if (!over.limit_target_num.has_value()) eff.limit_target_num = std::nullopt;
    }
    if (over.use_blocked_selector.has_value()) eff.use_blocked_selector = over.use_blocked_selector;
    if (over.keep_target.has_value()) eff.keep_target = over.keep_target;
    if (over.target_motion != 0) eff.target_motion = over.target_motion;
    if (over.target_side != 0) eff.target_side = over.target_side;
    if (over.target_priority >= 0) eff.target_priority = over.target_priority;
    if (over.ignore_camouflage.has_value()) eff.ignore_camouflage = over.ignore_camouflage;
    if (over.target_options.has_value()) eff.target_options = over.target_options;
    if (over.damage_type != 0) eff.damage_type = over.damage_type;
    if (over.atk_scale > 0.0f) eff.atk_scale = over.atk_scale;
    if (!over.atk_scale_key.empty()) eff.atk_scale_key = over.atk_scale_key;
    if (!over.projectile_key.empty()) eff.projectile_key = over.projectile_key;
    if (over.anim_key.has_value()) eff.anim_key = over.anim_key;
    if (over.wait_for_attack_event.has_value()) {
        eff.wait_for_attack_event = over.wait_for_attack_event;
    }
    if (over.has_no_action_node.has_value()) eff.has_no_action_node = over.has_no_action_node;
    if (over.reset_attack_cd) eff.reset_attack_cd = true;
    if (over.disable_combat_attack) {
        eff.disable_combat_attack = true;
        eff.combat_attack.reset();
    } else if (over.combat_attack) {
        eff.disable_combat_attack = false;
        eff.combat_attack = over.combat_attack;
    }
    return eff;
}

}  // namespace

// ============================================================================
// Pure Zero-Chassis Character / Token / Trap Prototype Synthesizer
// ============================================================================

Object* CustomInjector::BuildUnitMode(Runtime& rt, std::string_view mode_name,
                                      Object* modes_tf, Object* /*root_tf*/,
                                      const ProtoBuildParams& p, const AttackProfileDef& profile,
                                      std::string_view explicit_range_id,
                                      bool force_blocked_selector,
                                      std::int32_t ammo_count,
                                      const AnimatorHookerDef* hooker_def) {
    const std::int32_t unit_layer = ResolveUnitLayer(rt, p.side_type);
    Object* mode_go = NewGameObjectInactive(rt, mode_name);
    SetGameObjectLayer(rt, mode_go, unit_layer);
    SetTransformParent(rt, mode_go, modes_tf, false);
    Object* mode_tf = GetTransform(rt, mode_go);

    // Match official Arknights prefab hierarchy: Modes/<Mode>/Body is _bodyTransform (rotated by UnitMode),
    // while root stays at 0° so Character._directionTransform rotates independently without double-rotation!
    Object* body_tf = CreateActiveChildTransformUnderInactiveRoot(rt, "Body", mode_tf, unit_layer);

    // 1. Resolve attack ability class & damage type cleanly (zero silent downgrades)
    std::string ab_class = profile.ability_class;
    if (ab_class.empty()) {
        if (p.is_token && p.atk == 0) {
            ab_class = "EmptyAbility";
        } else if (p.profession == 8) {  // MEDIC
            ab_class = !profile.projectile_key.empty() ? "RangedHeal" : "Heal";
        } else if (p.position == 2) {    // RANGED
            ab_class = !profile.projectile_key.empty() ? "RangedAttack" : "MeleeAttack";
        } else {
            ab_class = "MeleeAttack";
        }
    }
    if ((ab_class == "RangedAttack" || ab_class == "RangedHeal") && profile.projectile_key.empty()) {
        report_.errors.push_back(
            "BuildUnitMode(" + p.unit_id + "/" + std::string(mode_name) + "): " + ab_class +
            " requires non-empty projectile_key");
    }
    const bool is_empty = (ab_class == "EmptyAbility");
    const bool is_heal = (ab_class == "Heal" || ab_class == "RangedHeal");
    const bool is_ranged = (ab_class == "RangedAttack" || ab_class == "RangedHeal");
    const std::int32_t eff_damage_type =
        (profile.damage_type != 0)
            ? profile.damage_type
            : (is_heal ? 4 : ((p.profession == 32 || p.profession == 16) ? 2 : 1));
    const auto resolve_atk_scale_key = [](const AttackProfileDef& prof) -> std::string {
        if (!prof.atk_scale_key.empty()) return prof.atk_scale_key;
        return (prof.atk_scale > 0.0f) ? std::string{} : std::string("atk_scale");
    };

    // 2. Build native Selector + Range + SelectorTrigger GO under Body
    Object* sel_go = NewGameObjectInactive(rt, "Selector");
    SetGameObjectLayer(rt, sel_go, unit_layer);
    SetTransformParent(rt, sel_go, body_tf, false);
    if (!explicit_range_id.empty()) {
        Object* rng = AddComponentByName(rt, sel_go, "Torappu.Battle.ConstBoxRange, Assembly-CSharp");
        SafeSetStr(rt, rng, "_rangeId", explicit_range_id);
    } else {
        AddComponentByName(rt, sel_go, "Torappu.Battle.AutoLoadBoxRange, Assembly-CSharp");
    }
    const bool default_use_blocked = profile.max_targets_by_block || force_blocked_selector ||
                                     (p.position != 2 && !is_empty && !is_heal && !is_ranged);
    const bool use_blocked_sel = profile.use_blocked_selector.value_or(default_use_blocked);
    Object* sel = AddComponentByName(
        rt, sel_go,
        use_blocked_sel ? "Torappu.Battle.BlockedOrAdvancedSelector, Assembly-CSharp"
                        : "Torappu.Battle.AdvancedSelector, Assembly-CSharp");
    ConfigureAdvancedSelector(rt, sel, profile, is_heal, p.position, p.block_cnt, use_blocked_sel);

    Object* trig = AddComponentByName(rt, sel_go, "Torappu.Battle.SelectorTrigger, Assembly-CSharp");
    SafeSetRef(rt, trig, "_selector", sel);
    SafeSetField(rt, trig, "_keepTarget", profile.keep_target.value_or(false));
    SafeSetField(rt, trig, "_minTargetNum", std::int32_t{1});
    SafeSetField(rt, trig, "_overrideSearchTargetTick", std::int32_t{-1});
    SetGameObjectActive(rt, sel_go, true);

    // 3. Build native Attack Ability GO under Body
    Object* attack_go = NewGameObjectInactive(rt, "Attack");
    SetGameObjectLayer(rt, attack_go, unit_layer);
    SetTransformParent(rt, attack_go, body_tf, false);
    Object* attack_ab = nullptr;
    if (is_empty) {
        attack_ab = AddComponentByName(rt, attack_go, "Torappu.Battle.EmptyAbility, Assembly-CSharp");
    } else {
        const std::string qname = "Torappu.Battle.Abilities." + ab_class + ", Assembly-CSharp";
        attack_ab = AddComponentByName(rt, attack_go, qname);
        SafeSetEnum(rt, attack_ab, "_damageType", eff_damage_type);
        const float eff_scale = (profile.atk_scale > 0.0f) ? profile.atk_scale : 1.0f;
        SafeSetField(rt, attack_ab, "_atkScale", eff_scale);
        SafeSetStr(rt, attack_ab, "_atkScaleKey", resolve_atk_scale_key(profile));
        SafeSetEnum(rt, attack_ab, "_attackType", 1);          // SourceAttackType.NORMAL
        SafeSetStr(rt, attack_ab, "_animKey",
                   profile.anim_key.has_value() ? *profile.anim_key : std::string("Attack"));
        SafeSetField(rt, attack_ab, "_waitForAttackEvent",
                     profile.wait_for_attack_event.value_or(true));
        if (is_heal && profile.has_no_action_node.has_value()) {
            SafeSetField(rt, attack_ab, "_hasNoActionNode", *profile.has_no_action_node);
        }
        SafeSetEnum(rt, attack_ab, "_selectTargetSource", 1);  // FROM_OWNER
        SafeSetEnum(rt, attack_ab, "_selectTargetTiming", 1);  // BEFORE_SPELL_START
        SafeSetRef(rt, attack_ab, "_selector", sel);
        if (is_ranged) {
            SafeSetStr(rt, attack_ab, "_projectileKey", profile.projectile_key);
            SafeSetRef(rt, attack_ab, "_extraProjectileKeys", BuildStringArray(rt, {}));
        }
        if (ammo_count > 0 && attack_ab) {
            // Attach AbilityEventCounter statically BEFORE activating attack_go so AbilityStandard.Awake()
            // discovers it directly into m_behaviours (matching official skchr_wisdel_3).
            Object* counter = AddComponentByName(
                rt, attack_go, "Torappu.Battle.Abilities.AbilityEventCounter, Assembly-CSharp");
            SetEnumField(rt, counter, "_countEvent", 4);  // AbilityStandard.Event.ON_SPELL_ON
            rt.SetField<std::int32_t>(counter, "_triggerTimeCount", ammo_count);
            rt.SetField<std::int32_t>(counter, "_expendPerTrigger", 1);
            rt.SetField<bool>(counter, "_resetAfterEnd", true);
            rt.SetField<bool>(counter, "_resetImmediatelyWhenProgressEnd", false);
            rt.SetField<bool>(counter, "_useAnotherBBKey", false);
        }
    }
    SetGameObjectActive(rt, attack_go, true);

    // 4. Build dedicated Combat GO:
    //    - If disable_combat_attack is true: leave _combat = nullptr.
    //    - Else if explicit combat_attack is provided & enabled: build _combat from *combat_attack.
    //    - Else for melee-tile units with a ranged _attack (e.g. Lords): build melee _combat fallback.
    Object* combat_ab = nullptr;
    if (!profile.disable_combat_attack && profile.combat_attack && profile.combat_attack->enabled) {
        const AttackProfileDef& cprof = *profile.combat_attack;
        std::string c_ab_class = !cprof.ability_class.empty() ? cprof.ability_class : std::string("MeleeAttack");
        if ((c_ab_class == "RangedAttack" || c_ab_class == "RangedHeal") && cprof.projectile_key.empty()) {
            report_.errors.push_back(
                "BuildUnitMode(" + p.unit_id + "/" + std::string(mode_name) + "/Combat): " + c_ab_class +
                " requires non-empty projectile_key");
        }
        const bool c_is_empty = (c_ab_class == "EmptyAbility");
        const bool c_is_heal = (c_ab_class == "Heal" || c_ab_class == "RangedHeal");
        const bool c_is_ranged = (c_ab_class == "RangedAttack" || c_ab_class == "RangedHeal");
        const std::int32_t c_dmg_type =
            (cprof.damage_type != 0) ? cprof.damage_type : (c_is_heal ? 4 : eff_damage_type);

        Object* combat_go = NewGameObjectInactive(rt, "Combat");
        SetGameObjectLayer(rt, combat_go, unit_layer);
        SetTransformParent(rt, combat_go, body_tf, false);
        const std::string c_range_id = !cprof.range_id.empty() ? cprof.range_id : std::string(explicit_range_id);
        if (!c_range_id.empty()) {
            Object* crng = AddComponentByName(rt, combat_go, "Torappu.Battle.ConstBoxRange, Assembly-CSharp");
            SafeSetStr(rt, crng, "_rangeId", c_range_id);
        } else {
            AddComponentByName(rt, combat_go, "Torappu.Battle.AutoLoadBoxRange, Assembly-CSharp");
        }
        const bool c_use_blocked = cprof.use_blocked_selector.value_or(true);
        Object* csel = AddComponentByName(
            rt, combat_go,
            c_use_blocked ? "Torappu.Battle.BlockedOrAdvancedSelector, Assembly-CSharp"
                          : "Torappu.Battle.AdvancedSelector, Assembly-CSharp");
        ConfigureAdvancedSelector(rt, csel, cprof, c_is_heal, p.position, p.block_cnt, c_use_blocked);

        if (c_is_empty) {
            combat_ab = AddComponentByName(rt, combat_go, "Torappu.Battle.EmptyAbility, Assembly-CSharp");
        } else {
            const std::string c_qname = "Torappu.Battle.Abilities." + c_ab_class + ", Assembly-CSharp";
            combat_ab = AddComponentByName(rt, combat_go, c_qname);
            SafeSetEnum(rt, combat_ab, "_damageType", c_dmg_type);
            const float c_scale = (cprof.atk_scale > 0.0f) ? cprof.atk_scale : 1.0f;
            SafeSetField(rt, combat_ab, "_atkScale", c_scale);
            SafeSetStr(rt, combat_ab, "_atkScaleKey", resolve_atk_scale_key(cprof));
            SafeSetEnum(rt, combat_ab, "_attackType", 1);
            SafeSetStr(rt, combat_ab, "_animKey",
                       cprof.anim_key.has_value() ? *cprof.anim_key : std::string("Attack"));
            SafeSetField(rt, combat_ab, "_waitForAttackEvent",
                         cprof.wait_for_attack_event.value_or(true));
            if (c_is_heal && cprof.has_no_action_node.has_value()) {
                SafeSetField(rt, combat_ab, "_hasNoActionNode", *cprof.has_no_action_node);
            }
            SafeSetEnum(rt, combat_ab, "_selectTargetSource", 1);
            SafeSetEnum(rt, combat_ab, "_selectTargetTiming", 1);
            SafeSetRef(rt, combat_ab, "_selector", csel);
            if (c_is_ranged) {
                SafeSetStr(rt, combat_ab, "_projectileKey", cprof.projectile_key);
                SafeSetRef(rt, combat_ab, "_extraProjectileKeys", BuildStringArray(rt, {}));
            }
        }
        SetGameObjectActive(rt, combat_go, true);
    } else if (!profile.disable_combat_attack && p.position != 2 && !is_empty && !is_heal && is_ranged) {
        Object* combat_go = NewGameObjectInactive(rt, "Combat");
        SetGameObjectLayer(rt, combat_go, unit_layer);
        SetTransformParent(rt, combat_go, body_tf, false);
        if (!explicit_range_id.empty()) {
            Object* crng = AddComponentByName(rt, combat_go, "Torappu.Battle.ConstBoxRange, Assembly-CSharp");
            SafeSetStr(rt, crng, "_rangeId", explicit_range_id);
        } else {
            AddComponentByName(rt, combat_go, "Torappu.Battle.AutoLoadBoxRange, Assembly-CSharp");
        }
        Object* csel = AddComponentByName(
            rt, combat_go, "Torappu.Battle.BlockedOrAdvancedSelector, Assembly-CSharp");
        ConfigureAdvancedSelector(rt, csel, profile, false, p.position, p.block_cnt, true);

        combat_ab = AddComponentByName(rt, combat_go, "Torappu.Battle.Abilities.MeleeAttack, Assembly-CSharp");
        SafeSetEnum(rt, combat_ab, "_damageType", eff_damage_type);
        const float eff_scale = (profile.atk_scale > 0.0f) ? profile.atk_scale : 1.0f;
        SafeSetField(rt, combat_ab, "_atkScale", eff_scale);
        SafeSetStr(rt, combat_ab, "_atkScaleKey", resolve_atk_scale_key(profile));
        SafeSetEnum(rt, combat_ab, "_attackType", 1);
        SafeSetStr(rt, combat_ab, "_animKey", "Attack");
        SafeSetField(rt, combat_ab, "_waitForAttackEvent", true);
        SafeSetEnum(rt, combat_ab, "_selectTargetSource", 1);
        SafeSetEnum(rt, combat_ab, "_selectTargetTiming", 1);
        SafeSetRef(rt, combat_ab, "_selector", csel);
        SetGameObjectActive(rt, combat_go, true);
    }

    // 5. Optional vanilla SimpleUnitAnimatorHooker + UnitMode component
    Object* hooker_comp = nullptr;
    if (hooker_def && (!hooker_def->exclude_anim_keys.empty() || !hooker_def->replace_anim_pairs.empty())) {
        hooker_comp = AddComponentByName(rt, mode_go, "Torappu.Battle.SimpleUnitAnimatorHooker, Assembly-CSharp");
        SafeSetRef(rt, hooker_comp, "_excludeAnimKeys", BuildStringArray(rt, hooker_def->exclude_anim_keys));
        auto* pair_cls = rt.FindClass("Torappu.Battle", "SimpleUnitAnimatorHooker+ReplacePair");
        Object* pairs_arr = rt.NewArray(pair_cls, hooker_def->replace_anim_pairs.size());
        for (std::size_t i = 0; i < hooker_def->replace_anim_pairs.size(); ++i) {
            Object* pbox = rt.New(pair_cls, false);
            SetStr(rt, pbox, "fromAnimKey", hooker_def->replace_anim_pairs[i].from_anim_key);
            SetStr(rt, pbox, "toAnimKey", hooker_def->replace_anim_pairs[i].to_anim_key);
            rt.ArraySetValue(pairs_arr, i, pbox);
        }
        SafeSetRef(rt, hooker_comp, "_replaceAnimPairs", pairs_arr);
    }

    Object* mode_comp = AddComponentByName(rt, mode_go, "Torappu.Battle.UnitMode, Assembly-CSharp");
    auto* ts_cls = rt.FindClass("Torappu.Battle", "TargetSelector");
    auto* ab_cls = rt.FindClass("Torappu.Battle", "Ability");
    SafeSetRef(rt, mode_comp, "_bodyTransform", body_tf);
    if (hooker_comp) {
        SafeSetRef(rt, mode_comp, "_animatorHooker", hooker_comp);
    }
    SafeSetRef(rt, mode_comp, "_attack", attack_ab);
    SafeSetRef(rt, mode_comp, "_combat", combat_ab);
    SafeSetRef(rt, mode_comp, "_attackTrigger", trig);
    SafeSetRef(rt, mode_comp, "_rangeToShow", sel);
    SafeSetRef(rt, mode_comp, "_extraRangesToShow", rt.NewArray(ts_cls, 0));
    SafeSetRef(rt, mode_comp, "_generalAbilities", rt.NewArray(ab_cls, 0));
    // All UnitMode GameObjects start active under the inactive prototype root so Unity runs Awake()
    // on every mode and its abilities upon Instantiate before Unit.OnInit() calls UnitMode.OnInit().
    SetGameObjectActive(rt, mode_go, true);
    return mode_comp;
}

void CustomInjector::SynthesizeAndRegisterPrototype(Runtime& rt, const ProtoBuildParams& p) {
    const std::int32_t unit_layer = ResolveUnitLayer(rt, p.side_type);
    const std::int32_t aura_layer = ResolveAuraColliderLayer(rt);

    Object* root_go = NewGameObjectInactive(rt, p.unit_id);
    SetGameObjectLayer(rt, root_go, unit_layer);
    Object* root_tf = GetTransform(rt, root_go);

    // 1. Official child transform hierarchy (root=0°, Others/Direction=rotates with facing, Modes/<Mode>/Body=rotates with facing)
    Object* graphic_tf = CreateActiveChildTransformUnderInactiveRoot(rt, "Graphic", root_tf, unit_layer);
    Object* others_tf = CreateActiveChildTransformUnderInactiveRoot(rt, "Others", root_tf, unit_layer);
    Object* dir_tf = CreateActiveChildTransformUnderInactiveRoot(rt, "Direction", others_tf, unit_layer);
    Object* dir_ind_tf = CreateActiveChildTransformUnderInactiveRoot(rt, "DirIndicator", dir_tf, unit_layer);
    Object* modes_tf = CreateActiveChildTransformUnderInactiveRoot(rt, "Modes", root_tf, unit_layer);
    Object* effect_tf = CreateActiveChildTransformUnderInactiveRoot(rt, "Effect", root_tf, unit_layer);
    Object* ui_mount_tf = CreateActiveChildTransformUnderInactiveRoot(rt, "UIMount", root_tf, unit_layer);

    // 2. CircleCollider2D (radius=0.25, isTrigger=true) on root GO at Layers.ALLY_INDEX (matching official prefabs)
    AddCircleCollider2D(rt, root_go, /*is_trigger=*/true, 0.25f);

    // 3. Build UnitMode[] _modes under Modes/ (Mode 0 = Default, optional Mode 1 = SkillMode)
    auto* mode_cls = rt.FindClass("Torappu.Battle", "UnitMode");
    const std::size_t mode_cnt = p.has_skill_mode ? 2u : 1u;
    Object* modes_arr = rt.NewArray(mode_cls, mode_cnt);
    Object* mode0 = BuildUnitMode(rt, "Default", modes_tf, root_tf, p, p.base_attack, "",
                                  p.need_blocked_selector_mode0, 0);
    rt.ArraySetValue(modes_arr, 0, mode0);
    if (p.has_skill_mode) {
        const AttackProfileDef mode1_prof = OverlayAttackProfile(p.base_attack, p.skill_attack);
        const std::string mode1_rid = !mode1_prof.range_id.empty()
                                          ? mode1_prof.range_id
                                          : (!p.skill_mode_range_id.empty() ? p.skill_mode_range_id : p.base_range_id);
        const AnimatorHookerDef* mode1_hooker =
            p.skill_animator_hooker.has_value() ? &*p.skill_animator_hooker : nullptr;
        Object* mode1 = BuildUnitMode(rt, "SkillMode", modes_tf, root_tf, p, mode1_prof, mode1_rid,
                                      mode1_prof.max_targets_by_block, p.skill_mode_ammo_count, mode1_hooker);
        rt.ArraySetValue(modes_arr, 1, mode1);
    }

    // 4. Build native Ability[] _commonAbilities (InnatePassiveBuffs + AlwaysAuras under Others/Direction)
    std::vector<Object*> common_abs;
    if (!p.innate_buff_keys.empty()) {
        Object* pass_go = NewGameObjectInactive(rt, "InnatePassiveBuffs");
        SetGameObjectLayer(rt, pass_go, unit_layer);
        SetTransformParent(rt, pass_go, root_tf, false);
        Object* pab = AddComponentByName(
            rt, pass_go, "Torappu.Battle.Abilities.PassiveBuffAbility, Assembly-CSharp");
        SetRef(rt, pab, "_buffs", BuildBuffDataArray(rt, p.innate_buff_keys));
        SetGameObjectActive(rt, pass_go, true);
        common_abs.push_back(pab);
    }
    for (std::size_t i = 0; i < p.always_auras.size(); ++i) {
        const auto& aura = p.always_auras[i];
        const std::string cname = "AlwaysAura_" + (aura.id.empty() ? std::to_string(i) : aura.id);
        Object* aura_go = NewGameObjectInactive(rt, cname);
        SetGameObjectLayer(rt, aura_go, aura_layer);
        // Parent under Others/Direction (_directionTransform) so ConstBoxRange / AuraAbility rotates 1x with facing!
        SetTransformParent(rt, aura_go, dir_tf, false);
        Object* aab = BuildAuraAbilityOnGo(rt, aura_go, aura, {});
        SetGameObjectActive(rt, aura_go, true);
        common_abs.push_back(aab);
    }
    for (std::size_t i = 0; i < p.always_projectile_auras.size(); ++i) {
        const auto& pa = p.always_projectile_auras[i];
        const std::string cname = !pa.id.empty() ? pa.id : ("ProjectileAura_" + std::to_string(i));
        Object* pa_go = NewGameObjectInactive(rt, cname);
        SetTransformParent(rt, pa_go, dir_tf, false);
        Object* pab = BuildProjectileAuraAbilityOnGo(rt, pa_go, pa);
        SetGameObjectActive(rt, pa_go, true);
        common_abs.push_back(pab);
    }
    auto* ab_cls = rt.FindClass("Torappu.Battle", "Ability");
    Object* common_arr = rt.NewArray(ab_cls, common_abs.size());
    for (std::size_t i = 0; i < common_abs.size(); ++i) {
        rt.ArraySetValue(common_arr, i, common_abs[i]);
    }

    // 5. Attach root Character / Token / Trap component & wire all verified fields
    Object* root_comp = AddComponentByName(rt, root_go, p.root_component_qname);
    auto* root_cls = rt.GetObjectClass(root_comp);
    SafeSetRef(rt, root_comp, "_skinHolder", graphic_tf);
    SafeSetRef(rt, root_comp, "_directionTransform", dir_tf);
    SafeSetRef(rt, root_comp, "_directionIndicator", dir_ind_tf);
    SafeSetRef(rt, root_comp, "_effectTransform", effect_tf);
    SafeSetRef(rt, root_comp, "_uiMountPoint", ui_mount_tf);
    SafeSetRef(rt, root_comp, "_shadow", nullptr);
    if (rt.HasField(root_cls, "_defaultBodyColor")) {
        auto* color_cls = rt.FieldClass(root_cls, "_defaultBodyColor");
        Object* col_box = rt.New(color_cls, false);
        rt.SetField<float>(col_box, "r", 1.0f);
        rt.SetField<float>(col_box, "g", 1.0f);
        rt.SetField<float>(col_box, "b", 1.0f);
        rt.SetField<float>(col_box, "a", 1.0f);
        rt.SetField(root_comp, "_defaultBodyColor", rt.Unbox(col_box), rt.ValueSize(color_cls));
    }
    SafeSetRef(rt, root_comp, "_modes", modes_arr);
    SafeSetRef(rt, root_comp, "_commonAbilities", common_arr);
    SafeSetRef(rt, root_comp, "_traitAbility", nullptr);
    SafeSetEnum(rt, root_comp, "_motionMode", p.motion_mode);
    SafeSetEnum(rt, root_comp, "_blockMode", p.block_mode);
    SafeSetField(rt, root_comp, "_occupiedRemainingCharacterCnt", p.occupy_deploy_cnt);
    SafeSetField(rt, root_comp, "_withdrawCostRecoverRatio", p.withdraw_cost_recover_ratio);
    SafeSetField(rt, root_comp, "_maxWithdrawCostRatioOfRawCost", p.max_withdraw_cost_ratio_of_raw_cost);

    if (rt.HasField(root_cls, "_buildCondition")) {
        auto* bc_cls = rt.FieldClass(root_cls, "_buildCondition");
        Object* bc_box = rt.GetFieldValue(root_comp, "_buildCondition");
        if (!bc_box) bc_box = rt.New(bc_cls, false);
        SafeSetEnum(rt, bc_box, "buildableType", p.position);
        SafeSetField(rt, bc_box, "needSpecifyDirection", p.need_specify_direction);
        SafeSetField(rt, bc_box, "_excludeOccupiedByWalkEnemy", p.exclude_occupied_by_walk_enemy);
        SafeSetField(rt, bc_box, "limitByHostAttackRange", p.limit_by_host_attack_range);
        rt.SetField(root_comp, "_buildCondition", rt.Unbox(bc_box), rt.ValueSize(bc_cls));
    }

    if (p.is_token) {
        SafeSetEnum(rt, root_comp, "_sideType", p.side_type);
        SafeSetEnum(rt, root_comp, "_category", p.entity_category);
        SafeSetEnum(rt, root_comp, "_cardPolicy", p.card_policy);
        SafeSetField(rt, root_comp, "_isInfinity", p.is_infinity);
        SafeSetField(rt, root_comp, "_rechargeOnlyOnce", p.recharge_only_once);
    }
    if (p.is_trap_root) {
        SafeSetField(rt, root_comp, "_withdrawable", p.withdrawable);
        if (!p.hit_range_id.empty()) {
            SafeSetStr(rt, root_comp, "_hitRangeId", p.hit_range_id);
        }
    }

    // 6. Keep prototype inactive, mark DontDestroyOnLoad, GC-root & register under ResourceRouter path
    SetGameObjectActive(rt, root_go, false);
    DontDestroyOnLoad(rt, root_go);
    Object* id_str = rt.NewString(p.unit_id);
    std::array<void*, 1> rargs{id_str};
    Object* path_obj = rt.Call(
        nullptr,
        rt.FindBoundMethod(p.is_token ? native::MethodId::ResourceRouterGetTokenPath
                                      : native::MethodId::ResourceRouterGetCharacterPath),
        rargs);
    const std::string logical_path = util::NormalizeAssetPath(ReadStrOr(rt, path_obj));
    if (logical_path.empty()) {
        throw std::runtime_error("ResourceRouter returned empty path for " + p.unit_id);
    }
    virtual_assets_[logical_path].Reset(rt, root_go);
    report_.synthesized_prototypes.push_back(p.unit_id);
}

void CustomInjector::SynthesizeCharacterPrototype(Runtime& rt, const CustomOperatorDef& op) {
    ProtoBuildParams p{};
    p.unit_id = op.id;
    p.root_component_qname = "Torappu.Battle.Character, Assembly-CSharp";
    p.is_token = false;
    p.is_trap_root = false;
    p.profession = op.profession;
    p.position = op.position;
    p.atk = op.atk;
    p.block_cnt = op.block_cnt;
    p.base_range_id = op.base_range_id;
    p.base_attack = op.base_attack;

    const CustomSkillDef* mode1_sk = op.ActiveSkill();
    if (!SkillNeedsMode1(mode1_sk, op.base_range_id)) {
        mode1_sk = nullptr;
        for (const auto& sk : op.skills) {
            if (SkillNeedsMode1(&sk, op.base_range_id)) {
                mode1_sk = &sk;
                break;
            }
        }
    }
    if (mode1_sk) {
        p.has_skill_mode = true;
        p.skill_mode_range_id = mode1_sk->range_id;
        p.skill_attack = mode1_sk->attack_override;
        p.skill_animator_hooker = mode1_sk->animator_hooker;
        p.skill_mode_ammo_count = IsAmmoSkill(*mode1_sk) ? ResolveSkillAmmoCount(*mode1_sk) : 0;
    }
    p.need_blocked_selector_mode0 = op.base_attack.max_targets_by_block;

    {
        std::unordered_set<std::string> seen;
        const auto add_innate = [&](const std::string& bk) {
            if (!bk.empty() && seen.insert(bk).second) p.innate_buff_keys.push_back(bk);
        };
        for (const auto& bk : op.on_born_buff_keys) add_innate(bk);
        for (const auto& td : op.talents) {
            for (const auto& bk : td.buff_keys) add_innate(bk);
        }
    }
    for (const auto& a : op.auras) {
        if (a.active_when == "always") p.always_auras.push_back(a);
    }
    for (const auto& pa : op.projectile_auras) {
        if (pa.active_when == "always") p.always_projectile_auras.push_back(pa);
    }
    p.occupy_deploy_cnt = op.occupy_deploy_cnt;
    p.need_specify_direction = op.need_specify_direction;
    p.exclude_occupied_by_walk_enemy = op.exclude_occupied_by_walk_enemy;
    p.limit_by_host_attack_range = false;
    p.motion_mode = op.motion_mode;
    p.block_mode = op.block_mode;
    p.withdraw_cost_recover_ratio = op.withdraw_cost_recover_ratio;
    p.max_withdraw_cost_ratio_of_raw_cost = op.max_withdraw_cost_ratio_of_raw_cost;
    SynthesizeAndRegisterPrototype(rt, p);
}

void CustomInjector::SynthesizeTokenPrototype(Runtime& rt, const CustomTokenDef& tok) {
    ProtoBuildParams p{};
    p.unit_id = tok.id;
    p.is_trap_root = (tok.root_class == "Trap");
    p.root_component_qname = p.is_trap_root ? "Torappu.Battle.Trap, Assembly-CSharp"
                                            : "Torappu.Battle.Token, Assembly-CSharp";
    p.is_token = true;
    p.profession = tok.profession;
    p.position = tok.position;
    p.atk = tok.atk;
    p.block_cnt = tok.block_cnt;
    p.base_range_id = tok.base_range_id;
    p.base_attack = tok.base_attack;

    const CustomSkillDef* active_sk = tok.skill ? &*tok.skill : nullptr;
    if (SkillNeedsMode1(active_sk, tok.base_range_id)) {
        p.has_skill_mode = true;
        p.skill_mode_range_id = active_sk->range_id;
        p.skill_attack = active_sk->attack_override;
        p.skill_animator_hooker = active_sk->animator_hooker;
        p.skill_mode_ammo_count = IsAmmoSkill(*active_sk) ? ResolveSkillAmmoCount(*active_sk) : 0;
    }
    p.need_blocked_selector_mode0 = tok.base_attack.max_targets_by_block;

    {
        std::unordered_set<std::string> seen;
        const auto add_innate = [&](const std::string& bk) {
            if (!bk.empty() && seen.insert(bk).second) p.innate_buff_keys.push_back(bk);
        };
        for (const auto& bk : tok.on_born_buff_keys) add_innate(bk);
        for (const auto& td : tok.talents) {
            for (const auto& bk : td.buff_keys) add_innate(bk);
        }
    }
    for (const auto& a : tok.auras) {
        if (a.active_when == "always") p.always_auras.push_back(a);
    }
    for (const auto& pa : tok.projectile_auras) {
        if (pa.active_when == "always") p.always_projectile_auras.push_back(pa);
    }
    p.occupy_deploy_cnt = tok.occupy_deploy_cnt.value_or(true);
    p.need_specify_direction = tok.need_specify_direction.value_or(true);
    p.exclude_occupied_by_walk_enemy = tok.exclude_occupied_by_walk_enemy.value_or(false);
    p.limit_by_host_attack_range = tok.limit_by_host_attack_range.value_or(false);
    p.side_type = tok.side_type;
    p.entity_category = tok.entity_category > 0 ? tok.entity_category : 1;
    p.card_policy = tok.card_policy >= 0 ? tok.card_policy : 0;
    p.is_infinity = tok.is_infinity;
    p.recharge_only_once = tok.recharge_only_once;
    p.withdrawable = tok.withdrawable;
    p.hit_range_id = tok.hit_range_id;
    SynthesizeAndRegisterPrototype(rt, p);
}

// ============================================================================
// CharacterDB / TokenDB Registration & BattleCharacterData Patchers
// ============================================================================

void CustomInjector::PopulateTalentsAndTrait(Runtime& rt, Object* target_cd,
                                             const std::vector<CustomTalentDef>& talents,
                                             const std::string& trait_desc,
                                             const std::string& fallback_desc) {
    Object* tlist = rt.GetField<Object*>(target_cd, "talents");
    if (!tlist) {
        auto* list_cls = rt.FieldClass(rt.GetObjectClass(target_cd), "talents");
        tlist = rt.New(list_cls, true);
        SetRef(rt, target_cd, "talents", tlist);
    } else {
        rt.Call(tlist, "Clear");
    }
    for (std::size_t i = 0; i < talents.size(); ++i) {
        Object* td_obj = BuildManagedTalentData(rt, talents[i], i);
        std::array<void*, 1> args{td_obj};
        rt.Call(tlist, "Add", args);
    }

    const std::string& eff_trait = !trait_desc.empty() ? trait_desc : fallback_desc;
    if (!eff_trait.empty()) {
        SetRef(rt, target_cd, "trait", BuildManagedTraitData(rt, eff_trait));
    } else {
        SetRef(rt, target_cd, "trait", nullptr);
    }
}

void CustomInjector::RegisterOperatorInCharDb(Runtime& rt, const CustomOperatorDef& op,
                                              const std::vector<std::string>& skill_ids) {
    Object* cdb = SingletonInstance(rt, "Torappu", "CharacterDB");
    Object* cmap = cdb ? rt.GetField<Object*>(cdb, "m_dataMap") : nullptr;
    if (!cmap) return;

    auto* cd_cls = rt.FindClass("Torappu", "CharacterData");
    Object* cd = rt.New(cd_cls, true);

    SafeSetStr(rt, cd, "name", op.name);
    SafeSetStr(rt, cd, "description", op.description);
    SafeSetStr(rt, cd, "appellation", op.id);
    SafeSetField(rt, cd, "canUseGeneralPotentialItem", false);
    SafeSetStr(rt, cd, "potentialItemId", "");
    SafeSetEnum(rt, cd, "position", op.position);
    SafeSetEnum(rt, cd, "profession", op.profession);
    SafeSetStr(rt, cd, "subProfessionId", op.sub_profession_id);
    SafeSetEnum(rt, cd, "rarity", std::clamp<std::int32_t>(op.rarity - 1, 0, 5));
    SafeSetField(rt, cd, "isNotObtainable", false);
    SetCollectionField(rt, cd, "tagList", {});
    if (!op.token_key.empty()) {
        SafeSetStr(rt, cd, "tokenKey", op.token_key);
    } else {
        SafeSetRef(rt, cd, "tokenKey", nullptr);
    }

    // Derive nested/value element types directly from CharacterData fields (immune to struct vs class & T[] vs List<T>)
    auto* phase_cls = CollectionElementClass(rt, rt.FieldClass(cd_cls, "phases"));
    auto* kf_cls = CollectionElementClass(rt, rt.FieldClass(phase_cls, "attributesKeyFrames"));
    auto* attr_cls = rt.FieldClass(kf_cls, "data");
    Object* attrs = NewInstanceAuto(rt, attr_cls);
    PopulateAttributesData(rt, attrs,
        op.max_hp, op.atk, op.def, op.magic_resistance,
        1.0f, op.attack_speed, op.base_attack_time,
        op.hp_recovery_per_sec, op.sp_recovery_per_sec,
        op.cost, op.block_cnt, op.respawn_time, std::nullopt,
        0.0f, 0.0f,
        true, op.stun_immune, op.silence_immune, op.sleep_immune,
        op.frozen_immune, op.levitate_immune);
    if (op.taunt_level != 0) SetObscuredInt(rt, attrs, "tauntLevel", op.taunt_level);
    SetObscuredInt(rt, attrs, "maxDeployCount", std::max<std::int32_t>(1, op.max_deploy_count));

    const std::string eff_range = !op.base_range_id.empty() ? op.base_range_id : "0-1";
    std::vector<Object*> phases_items;
    phases_items.reserve(3);
    for (std::size_t pi = 0; pi < 3; ++pi) {
        Object* ph = NewInstanceAuto(rt, phase_cls);
        SafeSetStr(rt, ph, "characterPrefabKey", op.id);
        SafeSetStr(rt, ph, "rangeId", eff_range);
        SafeSetField(rt, ph, "maxLevel", std::int32_t{90});
        std::vector<Object*> kf_items;
        const std::array<std::int32_t, 2> lvls{1, 90};
        for (const std::int32_t lv : lvls) {
            Object* kf = NewInstanceAuto(rt, kf_cls);
            SafeSetField(rt, kf, "level", lv);
            SetFieldAuto(rt, kf, "data", attrs);
            kf_items.push_back(kf);
        }
        SetCollectionField(rt, ph, "attributesKeyFrames", kf_items);
        if (rt.HasField(phase_cls, "evolveCost")) {
            SetCollectionField(rt, ph, "evolveCost", {});
        }
        phases_items.push_back(ph);
    }
    SetCollectionField(rt, cd, "phases", phases_items);

    // Populate skills[] array (empty for zero-skill operators!)
    auto* ms_cls = CollectionElementClass(rt, rt.FieldClass(cd_cls, "skills"));
    std::vector<Object*> skill_items;
    skill_items.reserve(skill_ids.size());
    for (std::size_t si = 0; si < skill_ids.size(); ++si) {
        Object* ms = NewInstanceAuto(rt, ms_cls);
        SafeSetStr(rt, ms, "skillId", skill_ids[si]);
        SafeSetRef(rt, ms, "overridePrefabKey", nullptr);
        if (si < op.skills.size() && !op.skills[si].override_token_key.empty()) {
            SafeSetStr(rt, ms, "overrideTokenKey", op.skills[si].override_token_key);
        } else {
            SafeSetRef(rt, ms, "overrideTokenKey", nullptr);
        }
        PopulateUnlockConditionZero(rt, ms, "unlockCond");
        PopulateUnlockConditionZero(rt, ms, "unlockCondition");
        if (rt.HasField(ms_cls, "levelUpCostCond")) {
            SetCollectionField(rt, ms, "levelUpCostCond", {});
        }
        skill_items.push_back(ms);
    }
    SetCollectionField(rt, cd, "skills", skill_items);

    // Talents
    if (rt.HasField(cd_cls, "talents")) {
        auto* tbundle_cls = CollectionElementClass(rt, rt.FieldClass(cd_cls, "talents"));
        std::vector<Object*> tb_items;
        tb_items.reserve(op.talents.size());
        for (std::size_t i = 0; i < op.talents.size(); ++i) {
            Object* tb = NewInstanceAuto(rt, tbundle_cls);
            SetCollectionField(rt, tb, "candidates", {BuildManagedTalentData(rt, op.talents[i], i)});
            tb_items.push_back(tb);
        }
        SetCollectionField(rt, cd, "talents", tb_items);
    }

    // Trait
    const std::string& eff_trait = !op.trait_description.empty() ? op.trait_description : op.description;
    if (!eff_trait.empty() && rt.HasField(cd_cls, "trait")) {
        auto* trbundle_cls = rt.FieldClass(cd_cls, "trait");
        Object* trb = NewInstanceAuto(rt, trbundle_cls);
        SetCollectionField(rt, trb, "candidates", {BuildManagedTraitData(rt, eff_trait)});
        SetFieldAuto(rt, cd, "trait", trb);
    } else {
        SafeSetRef(rt, cd, "trait", nullptr);
    }

    // Empty arrays/lists for optional collections so BattleDataConverter never hits null
    SetCollectionField(rt, cd, "potentialRanks", {});
    SetCollectionField(rt, cd, "favorKeyFrames", {});
    SetCollectionField(rt, cd, "allSkillLvlup", {});

    owned_roots_.emplace_back(rt, cd);
    TrackedDictPut(rt, SingletonDbSlot::CharacterDbDataMap, cmap, op.id, cd);
}

void CustomInjector::RegisterTokenInCharDb(Runtime& rt, const CustomTokenDef& tok,
                                           const std::string& skill_id) {
    Object* cdb = SingletonInstance(rt, "Torappu", "CharacterDB");
    Object* cmap = cdb ? rt.GetField<Object*>(cdb, "m_dataMap") : nullptr;
    Object* tdb = SingletonInstance(rt, "Torappu", "TokenDB");
    Object* tmap = tdb ? rt.GetField<Object*>(tdb, "m_dataMap") : nullptr;

    auto* cd_cls = rt.FindClass("Torappu", "CharacterData");
    Object* cd = rt.New(cd_cls, true);

    SafeSetStr(rt, cd, "name", tok.name);
    SafeSetStr(rt, cd, "description", tok.description);
    SafeSetStr(rt, cd, "appellation", tok.id);
    SafeSetEnum(rt, cd, "position", tok.position);
    SafeSetEnum(rt, cd, "profession", tok.profession);
    SetCollectionField(rt, cd, "tagList", {});
    SafeSetRef(rt, cd, "tokenKey", nullptr);

    auto* phase_cls = CollectionElementClass(rt, rt.FieldClass(cd_cls, "phases"));
    auto* kf_cls = CollectionElementClass(rt, rt.FieldClass(phase_cls, "attributesKeyFrames"));
    auto* attr_cls = rt.FieldClass(kf_cls, "data");
    Object* attrs = NewInstanceAuto(rt, attr_cls);
    PopulateAttributesData(rt, attrs,
        tok.max_hp, tok.atk, tok.def, tok.magic_resistance,
        1.0f, tok.attack_speed, tok.base_attack_time,
        tok.hp_recovery_per_sec, tok.sp_recovery_per_sec,
        tok.cost, tok.block_cnt, tok.respawn_time, std::nullopt,
        0.0f, 0.0f,
        false, false, false, false, false, false);
    const std::int32_t eff_max_deploy = tok.max_deploy_cnt > 0 ? tok.max_deploy_cnt : 1;
    const std::int32_t eff_max_stack =
        tok.max_deck_stack_cnt > 0 ? tok.max_deck_stack_cnt : std::max<std::int32_t>(1, tok.initial_cnt);
    SetObscuredInt(rt, attrs, "maxDeployCount", eff_max_deploy);
    SetObscuredInt(rt, attrs, "maxDeckStackCnt", eff_max_stack);

    const std::string eff_range = !tok.base_range_id.empty() ? tok.base_range_id : "0-1";
    // Populate phases 0..2 (levels 1..90) so BattleDataConverter._ConvertToTokenData works natively
    // for host operators at any evolvePhase / level (TalentData.tokenKey & MainSkill.overrideTokenKey).
    std::vector<Object*> tok_phases;
    tok_phases.reserve(3);
    for (std::size_t pi = 0; pi < 3; ++pi) {
        Object* ph = NewInstanceAuto(rt, phase_cls);
        SafeSetStr(rt, ph, "characterPrefabKey", tok.id);
        SafeSetStr(rt, ph, "rangeId", eff_range);
        SafeSetField(rt, ph, "maxLevel", std::int32_t{90});
        std::vector<Object*> kf_items;
        const std::array<std::int32_t, 2> lvls{1, 90};
        for (const std::int32_t lv : lvls) {
            Object* kf = NewInstanceAuto(rt, kf_cls);
            SafeSetField(rt, kf, "level", lv);
            SetFieldAuto(rt, kf, "data", attrs);
            kf_items.push_back(kf);
        }
        SetCollectionField(rt, ph, "attributesKeyFrames", kf_items);
        if (rt.HasField(phase_cls, "evolveCost")) {
            SetCollectionField(rt, ph, "evolveCost", {});
        }
        tok_phases.push_back(ph);
    }
    SetCollectionField(rt, cd, "phases", tok_phases);

    // Match official Arknights token CharacterData (e.g. token_10003_cgbird_bird / token_10002_kalts_mon3tr):
    // always populate 3 skill slots aligned with host skillIndex (0..2), using nullptr when the token has no skill.
    auto* ms_cls = CollectionElementClass(rt, rt.FieldClass(cd_cls, "skills"));
    std::vector<Object*> tok_skills;
    tok_skills.reserve(3);
    for (std::size_t si = 0; si < 3; ++si) {
        Object* ms = NewInstanceAuto(rt, ms_cls);
        if (!skill_id.empty()) {
            SafeSetStr(rt, ms, "skillId", skill_id);
        } else {
            SafeSetRef(rt, ms, "skillId", nullptr);
        }
        SafeSetRef(rt, ms, "overridePrefabKey", nullptr);
        SafeSetRef(rt, ms, "overrideTokenKey", nullptr);
        PopulateUnlockConditionZero(rt, ms, "unlockCond");
        PopulateUnlockConditionZero(rt, ms, "unlockCondition");
        if (rt.HasField(ms_cls, "levelUpCostCond")) {
            SetCollectionField(rt, ms, "levelUpCostCond", {});
        }
        tok_skills.push_back(ms);
    }
    SetCollectionField(rt, cd, "skills", tok_skills);

    if (rt.HasField(cd_cls, "talents")) {
        auto* tbundle_cls = CollectionElementClass(rt, rt.FieldClass(cd_cls, "talents"));
        std::vector<Object*> tb_items;
        tb_items.reserve(tok.talents.size());
        for (std::size_t i = 0; i < tok.talents.size(); ++i) {
            Object* tb = NewInstanceAuto(rt, tbundle_cls);
            SetCollectionField(rt, tb, "candidates", {BuildManagedTalentData(rt, tok.talents[i], i)});
            tb_items.push_back(tb);
        }
        SetCollectionField(rt, cd, "talents", tb_items);
    }

    const std::string& eff_trait = !tok.trait_description.empty() ? tok.trait_description : tok.description;
    if (!eff_trait.empty() && rt.HasField(cd_cls, "trait")) {
        auto* trbundle_cls = rt.FieldClass(cd_cls, "trait");
        Object* trb = NewInstanceAuto(rt, trbundle_cls);
        SetCollectionField(rt, trb, "candidates", {BuildManagedTraitData(rt, eff_trait)});
        SetFieldAuto(rt, cd, "trait", trb);
    } else {
        SafeSetRef(rt, cd, "trait", nullptr);
    }

    SetCollectionField(rt, cd, "potentialRanks", {});
    SetCollectionField(rt, cd, "favorKeyFrames", {});
    SetCollectionField(rt, cd, "allSkillLvlup", {});

    owned_roots_.emplace_back(rt, cd);
    if (cmap) TrackedDictPut(rt, SingletonDbSlot::CharacterDbDataMap, cmap, tok.id, cd);
    if (tmap) TrackedDictPut(rt, SingletonDbSlot::TokenDbDataMap, tmap, tok.id, cd);
}

void CustomInjector::PatchOperators(Runtime& rt, const std::vector<CustomOperatorDef>& ops,
                                    Object* prepared_input) {
    if (ops.empty() || !prepared_input) return;
    Object* players = rt.GetField<Object*>(prepared_input, "playerDataList");
    if (!players) {
        report_.errors.push_back("prepared_input.playerDataList is null");
        return;
    }
    const auto pcount = Unbox<std::int32_t>(rt, rt.Call(players, "get_Count"));
    if (pcount <= 0) return;

    std::unordered_map<std::string, const CustomOperatorDef*> ops_by_id;
    ops_by_id.reserve(ops.size());
    for (const auto& op : ops) {
        ops_by_id[op.id] = &op;
    }
    std::unordered_set<std::string> patched_ids;

    for (std::int32_t pi = 0; pi < pcount; ++pi) {
        std::int32_t idx_arg = pi;
        std::array<void*, 1> pargs{&idx_arg};
        Object* player = rt.Call(players, "get_Item", pargs);
        if (!player) continue;
        Object* chars = rt.GetField<Object*>(player, "characters");
        if (!chars) {
            if (pi == 0) report_.errors.push_back("BattlePlayerData.characters is null");
            continue;
        }
        const std::size_t char_len = rt.ArrayLength(chars);
        for (std::size_t i = 0; i < char_len; ++i) {
            Object* target_cd = rt.ArrayGetValue(chars, i);
            if (!target_cd) continue;
            Object* cid_obj = rt.GetField<Object*>(target_cd, "id");
            if (!cid_obj) continue;
            const std::string cid = rt.ReadString(cid_obj);
            const auto op_it = ops_by_id.find(cid);
            if (op_it == ops_by_id.end() || !op_it->second) continue;
            const CustomOperatorDef& op = *op_it->second;

            try {
                SetStr(rt, target_cd, "id", op.id);
                SetStr(rt, target_cd, "nameCn", op.name);
                SetStr(rt, target_cd, "nameEn", op.id);
                SetStr(rt, target_cd, "prefabKey", op.id);
                SetEnumField(rt, target_cd, "profession", op.profession);
                SetEnumField(rt, target_cd, "deployPositionFromData", op.position);
                if (!op.base_range_id.empty()) {
                    SetStr(rt, target_cd, "rangeId", op.base_range_id);
                }

                if (Object* attrs = rt.GetField<Object*>(target_cd, "attributes")) {
                    PopulateAttributesData(rt, attrs,
                        op.max_hp, op.atk, op.def, op.magic_resistance,
                        -1.0f, op.attack_speed, op.base_attack_time,
                        op.hp_recovery_per_sec, op.sp_recovery_per_sec,
                        op.cost, op.block_cnt, op.respawn_time, std::nullopt,
                        0.0f, 0.0f,
                        true, op.stun_immune, op.silence_immune, op.sleep_immune,
                        op.frozen_immune, op.levitate_immune);
                    if (op.taunt_level != 0) {
                        SetObscuredInt(rt, attrs, "tauntLevel", op.taunt_level);
                    }
                    if (op.max_deploy_count != 1) {
                        SetObscuredInt(rt, attrs, "maxDeployCount", op.max_deploy_count);
                    }
                }

                PopulateTalentsAndTrait(rt, target_cd, op.talents, op.trait_description, op.description);
                if (Object* equips = rt.GetField<Object*>(target_cd, "uniEquips")) {
                    rt.Call(equips, "Clear");
                }
                if (Object* eq_q = rt.GetField<Object*>(target_cd, "uniEquipQueries")) {
                    rt.Call(eq_q, "Clear");
                }
                if (Object* eq_s = rt.GetField<Object*>(target_cd, "uniEquipSettings")) {
                    rt.Call(eq_s, "Clear");
                }

                // Clear any inherited chassis token binding
                const auto old_op_uid = rt.GetField<std::uint32_t>(target_cd, "uniqueId");
                SetStr(rt, target_cd, "tokenOrHostKey", "");
                rt.SetField<std::uint32_t>(target_cd, "tokenOrHostUniqueId", 0u);
                if (Object* tok_arr_op = rt.GetField<Object*>(player, "tokens")) {
                    const std::size_t tl = rt.ArrayLength(tok_arr_op);
                    for (std::size_t ti = 0; ti < tl; ++ti) {
                        Object* tcd = rt.ArrayGetValue(tok_arr_op, ti);
                        if (!tcd) continue;
                        Object* al = rt.GetField<Object*>(tcd, "alias");
                        const bool has_alias = al && !rt.ReadString(al).empty();
                        if (!has_alias && rt.GetField<std::uint32_t>(tcd, "tokenOrHostUniqueId") == old_op_uid) {
                            rt.SetField(tcd, "isHidden", true);
                            rt.SetField<std::uint32_t>(tcd, "tokenOrHostUniqueId", 0u);
                        }
                    }
                }

                // Preserve per-player skillIndex selected via BattleDataConverter (e.g. Co-op P1 S2 vs P2 S1)
                std::int32_t eff_skill_idx = op.ActiveSkillIndex();
                if (!op.skills.empty() && rt.HasField(rt.GetObjectClass(target_cd), "mainSkillIndex")) {
                    const std::int32_t card_idx = rt.GetField<std::int32_t>(target_cd, "mainSkillIndex");
                    if (card_idx >= 0 && static_cast<std::size_t>(card_idx) < op.skills.size()) {
                        eff_skill_idx = card_idx;
                    }
                }
                const CustomSkillDef* active_sk =
                    (eff_skill_idx >= 0 && static_cast<std::size_t>(eff_skill_idx) < op.skills.size())
                        ? &op.skills[static_cast<std::size_t>(eff_skill_idx)]
                        : nullptr;
                if (!active_sk) {
                    // Empty skill — explicitly detach mainSkill & mainSkillIndex = -1
                    SetRef(rt, target_cd, "mainSkill", nullptr);
                    SafeSetField(rt, target_cd, "mainSkillIndex", std::int32_t{-1});
                } else {
                    SafeSetField(rt, target_cd, "mainSkillIndex", eff_skill_idx);
                    PatchMainSkillAndDb(rt, target_cd, op.id, *active_sk, op.auras,
                                        SkillNeedsMode1(active_sk, op.base_range_id), false);
                }

                if (patched_ids.insert(op.id).second) {
                    report_.patched_operators.push_back(op.id);
                }
            } catch (const std::exception& e) {
                report_.errors.push_back("PatchOperator(" + op.id + "): " + e.what());
            }
        }
    }

    if (pcount == 1) {
        for (const auto& op : ops) {
            if (!patched_ids.contains(op.id)) {
                report_.errors.push_back("PatchOperator(" + op.id + "): BattleCharacterData not found");
            }
        }
    }
}

void CustomInjector::PatchTokens(Runtime& rt, const std::vector<CustomTokenDef>& tokens,
                                 const std::vector<CustomOperatorDef>& operators,
                                 Object* prepared_input) {
    if (tokens.empty() || !prepared_input) return;
    Object* players = rt.GetField<Object*>(prepared_input, "playerDataList");
    if (!players) return;
    const auto pcount = Unbox<std::int32_t>(rt, rt.Call(players, "get_Count"));
    if (pcount <= 0) return;

    const auto converter_tokens = CollectConverterManagedTokenKeys(operators);
    std::unordered_set<std::string> patched_token_ids;

    for (const auto& tok : tokens) {
        token_configs_[tok.id] = tok;
    }

    for (std::int32_t pi = 0; pi < pcount; ++pi) {
        std::int32_t idx_arg = pi;
        std::array<void*, 1> pargs{&idx_arg};
        Object* player = rt.Call(players, "get_Item", pargs);
        if (!player) continue;

        Object* char_arr = rt.GetField<Object*>(player, "characters");
        const std::size_t char_len = char_arr ? rt.ArrayLength(char_arr) : 0;
        std::unordered_map<std::string, Object*> op_cds;
        for (std::size_t i = 0; i < char_len; ++i) {
            Object* cd = rt.ArrayGetValue(char_arr, i);
            if (!cd) continue;
            if (Object* id_obj = rt.GetField<Object*>(cd, "id")) {
                op_cds[rt.ReadString(id_obj)] = cd;
            }
        }

        Object* tok_arr = rt.GetField<Object*>(player, "tokens");
        const std::size_t tok_len = tok_arr ? rt.ArrayLength(tok_arr) : 0;
        std::set<std::size_t> used_slots;

        for (const auto& tok : tokens) {
            try {
                Object* target_cd = nullptr;
                for (std::size_t i = 0; i < tok_len; ++i) {
                    if (used_slots.contains(i)) continue;
                    Object* cd = rt.ArrayGetValue(tok_arr, i);
                    if (!cd) continue;
                    Object* al_obj = rt.GetField<Object*>(cd, "alias");
                    Object* cid_obj = rt.GetField<Object*>(cd, "id");
                    const bool m_al = al_obj && rt.ReadString(al_obj) == tok.id;
                    const bool m_id = cid_obj && rt.ReadString(cid_obj) == tok.id;
                    if (m_al || m_id) {
                        target_cd = cd;
                        used_slots.insert(i);
                        break;
                    }
                }
                if (!target_cd) continue;

                SetStr(rt, target_cd, "id", tok.id);
                SetStr(rt, target_cd, "nameCn", tok.name);
                SetStr(rt, target_cd, "nameEn", tok.id);
                SetStr(rt, target_cd, "prefabKey", tok.id);
                SetEnumField(rt, target_cd, "profession", tok.profession);
                SetEnumField(rt, target_cd, "deployPositionFromData", tok.position);
                rt.SetField<bool>(target_cd, "isHidden", tok.hidden);
                if (!tok.base_range_id.empty()) {
                    SetStr(rt, target_cd, "rangeId", tok.base_range_id);
                }
                if (Object* attrs = rt.GetField<Object*>(target_cd, "attributes")) {
                    PopulateAttributesData(rt, attrs,
                        tok.max_hp, tok.atk, tok.def, tok.magic_resistance,
                        -1.0f, tok.attack_speed, tok.base_attack_time,
                        tok.hp_recovery_per_sec, tok.sp_recovery_per_sec,
                        tok.cost, tok.block_cnt, tok.respawn_time, std::nullopt,
                        0.0f, 0.0f,
                        false, false, false, false, false, false);
                    const std::int32_t eff_max_deploy = tok.max_deploy_cnt > 0 ? tok.max_deploy_cnt : 1;
                    const std::int32_t eff_max_stack =
                        tok.max_deck_stack_cnt > 0 ? tok.max_deck_stack_cnt : std::max<std::int32_t>(1, tok.initial_cnt);
                    SetObscuredInt(rt, attrs, "maxDeployCount", eff_max_deploy);
                    SetObscuredInt(rt, attrs, "maxDeckStackCnt", eff_max_stack);
                }
                rt.SetField(target_cd, "isToken", true);
                rt.SetField<std::int32_t>(target_cd, "tokenInitialCnt", tok.initial_cnt);

                if (!tok.token_or_host_key.empty()) {
                    const auto hit = op_cds.find(tok.token_or_host_key);
                    if (hit != op_cds.end() && hit->second) {
                        Object* host_cd = hit->second;
                        const auto host_uid = rt.GetField<std::uint32_t>(host_cd, "uniqueId");
                        const auto tok_uid = rt.GetField<std::uint32_t>(target_cd, "uniqueId");
                        rt.SetField(target_cd, "isPredefined", false);
                        SetStr(rt, target_cd, "tokenOrHostKey", tok.token_or_host_key);
                        rt.SetField(target_cd, "tokenOrHostUniqueId", host_uid);
                        if (rt.GetField<std::uint32_t>(host_cd, "tokenOrHostUniqueId") == 0) {
                            SetStr(rt, host_cd, "tokenOrHostKey", tok.id);
                            rt.SetField(host_cd, "tokenOrHostUniqueId", tok_uid);
                        }
                    } else if (pcount == 1) {
                        report_.errors.push_back("PatchToken(" + tok.id + "): token_or_host_key '" +
                                                 tok.token_or_host_key + "' not found in BattlePlayerData.characters");
                    }
                }

                PopulateTalentsAndTrait(rt, target_cd, tok.talents, tok.trait_description, tok.description);

                // Populate skinData on synthesized tokens (PredefinedTokenCard has no skinId field)
                if (rt.HasField(rt.GetObjectClass(target_cd), "skinData") &&
                    !rt.GetField<Object*>(target_cd, "skinData")) {
                    std::string vis_skin;
                    std::string vis_char;
                    ResolveVisualSkin(rt, tok.skin_id, tok.base_token, 0, vis_skin, vis_char, tok.id);
                    if (!vis_skin.empty()) {
                        if (Object* sdb = TrySingletonInstance(rt, "Torappu", "SkinDB")) {
                            if (const auto* try_get = rt.TryFindMethod(sdb, "TryGetCharSkin", 2)) {
                                Object* sdata = nullptr;
                                Object* ks = rt.NewString(vis_skin);
                                std::array<void*, 2> sargs{ks, &sdata};
                                if (UnboxOr<bool>(rt, rt.Call(sdb, try_get, sargs), false) && sdata) {
                                    SetRef(rt, target_cd, "skinData", sdata);
                                }
                            }
                        }
                    }
                }

                if (tok.skill.has_value()) {
                    PatchMainSkillAndDb(rt, target_cd, tok.id, *tok.skill, tok.auras,
                                        SkillNeedsMode1(&*tok.skill, tok.base_range_id), true);
                } else {
                    SetRef(rt, target_cd, "mainSkill", nullptr);
                    SafeSetField(rt, target_cd, "mainSkillIndex", std::int32_t{-1});
                }

                if (patched_token_ids.insert(tok.id).second) {
                    if (tok.is_trap) {
                        report_.patched_traps.push_back(tok.id);
                    } else {
                        report_.patched_tokens.push_back(tok.id);
                    }
                }
            } catch (const std::exception& e) {
                report_.errors.push_back("PatchToken(" + tok.id + "): " + e.what());
            }
        }
    }

    if (pcount == 1) {
        for (const auto& tok : tokens) {
            if (!patched_token_ids.contains(tok.id) && !converter_tokens.contains(tok.id)) {
                report_.errors.push_back("PatchToken(" + tok.id + "): BattleCharacterData not found in tokens");
            }
        }
    }
}

}  // namespace ark::engine
