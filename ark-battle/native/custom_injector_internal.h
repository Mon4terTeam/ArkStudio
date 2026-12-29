#pragma once

#include "battle_types.h"
#include "custom_manifest.h"
#include "il2cpp.h"
#include "il2cpp_helpers.h"
#include "native_bindings.h"
#include "native_util.h"
#include "unity_helpers.h"

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <optional>
#include <stdexcept>
#include <string>
#include <string_view>
#include <unordered_set>
#include <vector>

namespace ark::engine::injector_detail {

using il2cpp::Class;
using il2cpp::Object;
using il2cpp::Runtime;

template <typename T>
inline void SafeSetField(Runtime& rt, Object* obj, std::string_view field, const T& value) {
    if (!obj) return;
    auto* cls = rt.GetObjectClass(obj);
    if (rt.HasField(cls, field)) {
        rt.SetField<T>(obj, field, value);
    }
}

inline void SafeSetRef(Runtime& rt, Object* obj, std::string_view field, Object* value) {
    if (!obj) return;
    auto* cls = rt.GetObjectClass(obj);
    if (rt.HasField(cls, field)) {
        SetRef(rt, obj, field, value);
    }
}

inline void SafeSetStr(Runtime& rt, Object* obj, std::string_view field, std::string_view text) {
    if (!obj) return;
    auto* cls = rt.GetObjectClass(obj);
    if (rt.HasField(cls, field)) {
        SetStr(rt, obj, field, text);
    }
}

inline void SafeSetEnum(Runtime& rt, Object* obj, std::string_view field, std::int64_t value) {
    if (!obj) return;
    auto* cls = rt.GetObjectClass(obj);
    if (rt.HasField(cls, field)) {
        SetEnumField(rt, obj, field, value);
    }
}

inline void DictPut(Runtime& rt, Object* dict, Object* key_obj, Object* val_obj) {
    std::array<void*, 1> kargs{key_obj};
    if (Unbox<bool>(rt, rt.Call(dict, "ContainsKey", kargs))) {
        rt.Call(dict, "Remove", kargs);
    }
    std::array<void*, 2> add_args{key_obj, val_obj};
    rt.Call(dict, "Add", add_args);
}

inline Object* SingletonInstance(Runtime& rt, std::string_view ns, std::string_view name) {
    auto* cls = rt.FindClass(ns, name);
    return rt.CallStatic(cls, "get_instance");
}

inline Object* TrySingletonInstance(Runtime& rt, std::string_view ns, std::string_view name) {
    auto* cls = rt.TryFindClass(ns, name);
    if (!cls) return nullptr;
    const auto* getter = rt.TryFindMethod(cls, "get_instance", 0, true);
    return getter ? rt.Call(nullptr, getter) : nullptr;
}

inline void SetObscuredInt(Runtime& rt, Object* obj, std::string_view field, std::int32_t value) {
    if (!obj || !rt.HasField(rt.GetObjectClass(obj), field)) return;
    std::array<void*, 1> args{&value};
    auto* boxed = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::ObscuredFromInt32), args);
    auto* field_cls = rt.FieldClass(rt.GetObjectClass(obj), field);
    rt.SetField(obj, field, rt.Unbox(boxed), rt.ValueSize(field_cls));
}

inline void SetObscuredFloat(Runtime& rt, Object* obj, std::string_view field, float value) {
    if (!obj || !rt.HasField(rt.GetObjectClass(obj), field)) return;
    std::array<void*, 1> args{&value};
    auto* boxed = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::ObscuredFromSingle), args);
    auto* field_cls = rt.FieldClass(rt.GetObjectClass(obj), field);
    rt.SetField(obj, field, rt.Unbox(boxed), rt.ValueSize(field_cls));
}

inline Object* BuildStringArray(Runtime& rt, const std::vector<std::string>& vals) {
    auto* str_cls = rt.FindClass("System", "String", "mscorlib");
    Object* arr = rt.NewArray(str_cls, vals.size());
    for (std::size_t i = 0; i < vals.size(); ++i) {
        rt.ArraySetValue(arr, i, rt.NewString(vals[i]));
    }
    return arr;
}

inline Object* BuildTargetOptionsBox(Runtime& rt, const TargetOptionsDef& def) {
    auto* to_cls = rt.FindClass("Torappu.Battle", "TargetOptions");
    Object* box = rt.New(to_cls, false);
    SetEnumField(rt, box, "targetSide", def.target_side);
    SetEnumField(rt, box, "targetMotion", def.target_motion);
    SetEnumField(rt, box, "targetCategory", def.target_category);
    rt.SetField<bool>(box, "enableAdvancedOptions", def.enable_advanced_options);
    rt.SetField<bool>(box, "ignoreTargetFree", def.ignore_target_free);
    rt.SetField<bool>(box, "ignoreAllyTargetFree", def.ignore_ally_target_free);
    rt.SetField<bool>(box, "ignoreHealFree", def.ignore_heal_free);
    rt.SetField<bool>(box, "ignoreMotionMode", def.ignore_motion_mode);
    rt.SetField<bool>(box, "ignoreTargetSide", def.ignore_target_side);
    rt.SetField<bool>(box, "excludeSomeAbnormalFlags", def.exclude_some_abnormal_flags);
    rt.SetField<bool>(box, "containSomeAbnormalFlags", def.contain_some_abnormal_flags);
    SetEnumField(rt, box, "excludeAbnormalFlag", def.exclude_abnormal_flag);
    SetEnumField(rt, box, "containAbnormalFlag", def.contain_abnormal_flag);
    SetRef(rt, box, "excludedBuffKeys", BuildStringArray(rt, def.excluded_buff_keys));
    SetEnumField(rt, box, "purposeMask", def.purpose_mask);
    SetEnumField(rt, box, "professionMask", def.profession_mask);
    rt.SetField<bool>(box, "checkUnitType", def.check_unit_type);
    SetEnumField(rt, box, "unitTypeMask", def.unit_type_mask);
    rt.SetField<bool>(box, "onlyIgnoreSomeOfTargetFreeCase", def.only_ignore_some_of_target_free_case);
    SetEnumField(rt, box, "abnormalFlag", def.abnormal_flag);
    SetEnumField(rt, box, "abnormalCombo", def.abnormal_combo);
    return box;
}

inline Object* ResolveSystemType(Runtime& rt, std::string_view qualified_name) {
    auto* type_cls = rt.FindClass("System", "Type", "mscorlib");
    Object* qstr = rt.NewString(qualified_name);
    std::array<void*, 1> args{qstr};
    Object* stype = rt.CallStatic(type_cls, "GetType", args);
    if (!stype) {
        throw std::runtime_error("System.Type.GetType returned null: " +
                                 std::string(qualified_name));
    }
    return stype;
}

inline Object* AddComponentByName(Runtime& rt, Object* go, std::string_view qualified_name) {
    Object* stype = ResolveSystemType(rt, qualified_name);
    std::array<void*, 1> args{stype};
    Object* comp = rt.Call(go, rt.FindBoundMethod(native::MethodId::AddComponent), args);
    if (!comp) {
        throw std::runtime_error("GameObject.AddComponent returned null: " +
                                 std::string(qualified_name));
    }
    return comp;
}

inline Object* NewGameObjectInactive(Runtime& rt, std::string_view name) {
    auto* go_cls = rt.FindClass("UnityEngine", "GameObject", "UnityEngine.CoreModule");
    Object* go = rt.New(go_cls, false);
    Object* name_str = rt.NewString(name);
    std::array<void*, 1> cargs{name_str};
    rt.Call(go, rt.FindBoundMethod(native::MethodId::GameObjectCtorName), cargs);
    bool active = false;
    std::array<void*, 1> aargs{&active};
    rt.Call(go, rt.FindBoundMethod(native::MethodId::GameObjectSetActive), aargs);
    return go;
}

inline void SetTransformVec3(Runtime& rt, Object* tf, std::string_view setter,
                             float x, float y, float z) {
    auto* v3_cls = rt.FindClass("UnityEngine", "Vector3", "UnityEngine.CoreModule");
    Object* vec = rt.New(v3_cls, false);
    rt.SetField<float>(vec, "x", x);
    rt.SetField<float>(vec, "y", y);
    rt.SetField<float>(vec, "z", z);
    std::array<void*, 1> args{rt.Unbox(vec)};
    rt.Call(tf, setter, args);
}

inline void SetGameObjectActive(Runtime& rt, Object* go, bool active) {
    std::array<void*, 1> args{&active};
    rt.Call(go, rt.FindBoundMethod(native::MethodId::GameObjectSetActive), args);
}

inline void SetGameObjectLayer(Runtime& rt, Object* go, std::int32_t layer) {
    if (!go || layer < 0) return;
    std::array<void*, 1> args{&layer};
    rt.Call(go, rt.FindBoundMethod(native::MethodId::GameObjectSetLayer), args);
}

inline void SetUnityObjectName(Runtime& rt, Object* obj, std::string_view name) {
    if (!obj) return;
    if (const auto* set_name = rt.TryFindMethod(obj, "set_name", 1)) {
        Object* nstr = rt.NewString(name);
        std::array<void*, 1> nargs{nstr};
        rt.Call(obj, set_name, nargs);
    }
}

inline void DontDestroyOnLoad(Runtime& rt, Object* obj) {
    if (!obj) return;
    std::array<void*, 1> dargs{obj};
    rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::UnityObjectDontDestroyOnLoad), dargs);
}

inline Object* GetTransform(Runtime& rt, Object* go) {
    return rt.Call(go, rt.FindBoundMethod(native::MethodId::GameObjectGetTransform));
}

inline void SetTransformParent(Runtime& rt, Object* child_go, Object* parent_tf,
                               bool world_stays = false) {
    Object* child_tf = GetTransform(rt, child_go);
    std::array<void*, 2> args{parent_tf, &world_stays};
    rt.Call(child_tf, rt.FindBoundMethod(native::MethodId::TransformSetParent), args);
}

inline Object* NewChildGameObjectActive(Runtime& rt, std::string_view name, Object* parent_tf,
                                        std::int32_t layer) {
    Object* go = NewGameObjectInactive(rt, name);
    SetGameObjectLayer(rt, go, layer);
    SetTransformParent(rt, go, parent_tf, false);
    SetGameObjectActive(rt, go, true);
    return go;
}

inline Object* CreateActiveChildTransformUnderInactiveRoot(Runtime& rt, std::string_view name,
                                                           Object* parent_tf,
                                                           std::int32_t layer = -1) {
    Object* go = NewGameObjectInactive(rt, name);
    if (layer >= 0) SetGameObjectLayer(rt, go, layer);
    SetTransformParent(rt, go, parent_tf, false);
    SetGameObjectActive(rt, go, true);
    return GetTransform(rt, go);
}

inline std::int32_t ResolveUnitLayer(Runtime& rt, std::int32_t side_type) {
    if (auto* layers_cls = rt.TryFindClass("Torappu.Battle", "Layers")) {
        const std::string_view field = (side_type == 2) ? "ENEMY_INDEX"
                                     : (side_type == 4) ? "NEUTRAL_INDEX"
                                                        : "ALLY_INDEX";
        if (rt.HasField(layers_cls, field)) {
            return rt.GetStaticField<std::int32_t>(layers_cls, field);
        }
    }
    return (side_type == 2) ? 9 : 10;
}

inline std::int32_t ResolveAuraColliderLayer(Runtime& rt) {
    // Official AuraAbility / Detector GOs (SilverAsh T2, Nightingale T1/S3) live on Layer 12 (TILE/AURA).
    if (auto* layers_cls = rt.TryFindClass("Torappu.Battle", "Layers")) {
        if (rt.HasField(layers_cls, "TILE_INDEX")) {
            const auto tile_idx = rt.GetStaticField<std::int32_t>(layers_cls, "TILE_INDEX");
            if (tile_idx == 12) return tile_idx;
        }
    }
    return 12;
}

inline std::int32_t ResolveEnemyColliderLayer(Runtime& rt) {
    if (auto* layers_cls = rt.TryFindClass("Torappu.Battle", "Layers")) {
        if (rt.HasField(layers_cls, "ENEMY_COLLIDER_INDEX")) {
            return rt.GetStaticField<std::int32_t>(layers_cls, "ENEMY_COLLIDER_INDEX");
        }
    }
    return 19;
}

inline Object* AddRigidbody2D(Runtime& rt, Object* go, std::int32_t body_type,
                              std::optional<std::int32_t> sleep_mode = std::nullopt) {
    Object* rb =
        AddComponentByName(rt, go, "UnityEngine.Rigidbody2D, UnityEngine.Physics2DModule");
    if (const auto* bt_m = rt.TryFindMethod(rb, "set_bodyType", 1)) {
        std::array<void*, 1> a{&body_type};
        rt.Call(rb, bt_m, a);
    } else if (body_type == 1) {
        if (const auto* kin_m = rt.TryFindMethod(rb, "set_isKinematic", 1)) {
            bool kin = true;
            std::array<void*, 1> a{&kin};
            rt.Call(rb, kin_m, a);
        }
    }
    if (const auto* g_m = rt.TryFindMethod(rb, "set_gravityScale", 1)) {
        float g = 0.0f;
        std::array<void*, 1> a{&g};
        rt.Call(rb, g_m, a);
    }
    if (sleep_mode.has_value()) {
        if (const auto* sm_m = rt.TryFindMethod(rb, "set_sleepMode", 1)) {
            std::int32_t mode = *sleep_mode;
            std::array<void*, 1> a{&mode};
            rt.Call(rb, sm_m, a);
        }
    }
    return rb;
}

inline Object* AddCircleCollider2D(Runtime& rt, Object* go, bool is_trigger, float radius) {
    Object* col =
        AddComponentByName(rt, go, "UnityEngine.CircleCollider2D, UnityEngine.Physics2DModule");
    if (const auto* tm = rt.TryFindMethod(col, "set_isTrigger", 1)) {
        std::array<void*, 1> a{&is_trigger};
        rt.Call(col, tm, a);
    }
    if (const auto* rm = rt.TryFindMethod(col, "set_radius", 1)) {
        std::array<void*, 1> a{&radius};
        rt.Call(col, rm, a);
    }
    return col;
}

inline bool AsciiCaseInsensitiveEqual(std::string_view a, std::string_view b) noexcept {
    if (a.size() != b.size()) return false;
    for (std::size_t i = 0; i < a.size(); ++i) {
        const auto ca = static_cast<unsigned char>(a[i]);
        const auto cb = static_cast<unsigned char>(b[i]);
        const auto la = (ca >= 'A' && ca <= 'Z') ? static_cast<unsigned char>(ca + ('a' - 'A')) : ca;
        const auto lb = (cb >= 'A' && cb <= 'Z') ? static_cast<unsigned char>(cb + ('a' - 'A')) : cb;
        if (la != lb) return false;
    }
    return true;
}

inline void UpsertBlackboardPairs(Runtime& rt, Object* bb_list,
                                  const std::vector<BbPairDef>& pairs) {
    if (!bb_list || pairs.empty()) return;
    std::vector<BbPairDef> dedup;
    dedup.reserve(pairs.size());
    for (const auto& bp : pairs) {
        if (bp.key.empty()) continue;
        bool replaced = false;
        for (auto& existing : dedup) {
            if (AsciiCaseInsensitiveEqual(existing.key, bp.key)) {
                existing = bp;
                replaced = true;
                break;
            }
        }
        if (!replaced) dedup.push_back(bp);
    }
    auto* bb_cls = rt.FindClass("Torappu", "Blackboard");
    const bool is_bb = (bb_cls && rt.IsInstance(bb_list, bb_cls));
    auto* dp_cls = rt.FindClass("Torappu", "Blackboard+DataPair");
    const auto* dp_ctor = rt.FindBoundMethod(native::MethodId::ConstructBlackboardFloat);
    const auto* assign_float = rt.FindBoundMethod(native::MethodId::AssignBlackboardFloat);
    for (const auto& bp : dedup) {
        if (is_bb && !bp.value_str.has_value()) {
            float fv = bp.value;
            std::array<void*, 2> a{rt.NewString(bp.key), &fv};
            rt.Call(bb_list, assign_float, a);
            continue;
        }
        Object* pair = rt.New(dp_cls, false);
        float fv = bp.value;
        std::array<void*, 2> cargs{rt.NewString(bp.key), &fv};
        rt.Call(pair, dp_ctor, cargs);
        if (bp.value_str.has_value()) {
            SetStr(rt, pair, "valueStr", *bp.value_str);
        }
        std::array<void*, 1> add_args{rt.Unbox(pair)};
        rt.Call(bb_list, "Add", add_args);
    }
}

inline void PopulateAttributesData(Runtime& rt, Object* attrs,
                                   std::int32_t max_hp, std::int32_t atk, std::int32_t def,
                                   float magic_res, float move_speed, float attack_speed,
                                   float base_attack_time, float hp_rec, float sp_rec,
                                   std::optional<std::int32_t> cost,
                                   std::optional<std::int32_t> block_cnt,
                                   std::optional<std::int32_t> respawn_time,
                                   std::optional<std::int32_t> mass_level,
                                   float ep_dmg_res, float ep_res,
                                   bool set_immunes, bool stun_imm, bool sil_imm, bool slp_imm,
                                   bool frz_imm, bool lev_imm) {
    SetObscuredInt(rt, attrs, "maxHp", max_hp);
    SetObscuredInt(rt, attrs, "atk", atk);
    SetObscuredInt(rt, attrs, "def", def);
    SetObscuredFloat(rt, attrs, "magicResistance", magic_res);
    if (move_speed >= 0.0f) SetObscuredFloat(rt, attrs, "moveSpeed", move_speed);
    SetObscuredFloat(rt, attrs, "attackSpeed", attack_speed);
    SetObscuredFloat(rt, attrs, "baseAttackTime", base_attack_time);
    SetObscuredFloat(rt, attrs, "hpRecoveryPerSec", hp_rec);
    SetObscuredFloat(rt, attrs, "spRecoveryPerSec", sp_rec);
    if (cost) SetObscuredInt(rt, attrs, "cost", *cost);
    if (block_cnt) SetObscuredInt(rt, attrs, "blockCnt", *block_cnt);
    if (respawn_time) SetObscuredInt(rt, attrs, "respawnTime", *respawn_time);
    if (mass_level) SetObscuredInt(rt, attrs, "massLevel", *mass_level);
    SetObscuredFloat(rt, attrs, "epDamageResistance", ep_dmg_res);
    SetObscuredFloat(rt, attrs, "epResistance", ep_res);
    if (set_immunes) {
        SafeSetField(rt, attrs, "stunImmune", stun_imm);
        SafeSetField(rt, attrs, "silenceImmune", sil_imm);
        SafeSetField(rt, attrs, "sleepImmune", slp_imm);
        SafeSetField(rt, attrs, "frozenImmune", frz_imm);
        SafeSetField(rt, attrs, "levitateImmune", lev_imm);
    }
}

inline bool HasAnyAttackProfileSetting(const AttackProfileDef& p) noexcept {
    if (!p.enabled) return false;
    return !p.ability_class.empty() || !p.range_id.empty() || p.max_targets > 0 ||
           p.max_targets_by_block || p.limit_target_num.has_value() ||
           p.use_blocked_selector.has_value() || p.keep_target.has_value() ||
           p.target_motion != 0 || p.target_side != 0 ||
           p.target_priority >= 0 || p.ignore_camouflage.has_value() ||
           p.target_options.has_value() || p.damage_type != 0 || p.atk_scale > 0.0f ||
           !p.atk_scale_key.empty() || !p.projectile_key.empty() || p.anim_key.has_value() ||
           p.wait_for_attack_event.has_value() || p.has_no_action_node.has_value() ||
           p.reset_attack_cd || p.disable_combat_attack ||
           (p.combat_attack != nullptr && p.combat_attack->enabled);
}

inline bool HasAnyAnimatorHooker(const std::optional<AnimatorHookerDef>& h) noexcept {
    return h.has_value() && (!h->exclude_anim_keys.empty() || !h->replace_anim_pairs.empty());
}

inline bool IsAmmoSkill(const CustomSkillDef& sk) noexcept {
    return sk.ammo_count > 0 || sk.duration_type == 1 || sk.skill_class == "CastSkillWithLimitTimes";
}

inline std::int32_t ResolveSkillAmmoCount(const CustomSkillDef& sk) noexcept {
    if (sk.ammo_count > 0) return sk.ammo_count;
    for (const auto& bp : sk.blackboard) {
        if ((bp.key == "attack@trigger_time" || bp.key == "trigger_time") && bp.value >= 1.0f) {
            return static_cast<std::int32_t>(bp.value);
        }
    }
    return 1;
}

// Collect token keys bound natively via CharacterData.tokenKey, TalentData.tokenKey, or
// CharacterData.MainSkill.overrideTokenKey so BattleDataConverter itself owns their instantiation.
inline std::unordered_set<std::string> CollectConverterManagedTokenKeys(
    const std::vector<CustomOperatorDef>& operators) {
    std::unordered_set<std::string> out;
    for (const auto& op : operators) {
        if (!op.token_key.empty()) out.insert(op.token_key);
        for (const auto& t : op.talents) {
            if (!t.token_key.empty()) out.insert(t.token_key);
        }
        for (const auto& sk : op.skills) {
            if (!sk.override_token_key.empty()) out.insert(sk.override_token_key);
        }
    }
    return out;
}

inline bool SkillNeedsMode1(const CustomSkillDef* sk, std::string_view base_range_id) noexcept {
    if (!sk) return false;
    if (IsAmmoSkill(*sk)) return true;
    if (sk->skill_class == "ToggleSkill" || sk->skill_class == "CastSkill" ||
        sk->skill_class == "CastSkillWithSuspendable") {
        return HasAnyAttackProfileSetting(sk->attack_override) ||
               HasAnyAnimatorHooker(sk->animator_hooker) ||
               (!sk->range_id.empty() && sk->range_id != base_range_id);
    }
    return false;
}

inline void ConfigureAdvancedSelector(Runtime& rt, Object* sel, const AttackProfileDef& profile,
                                      bool is_heal, std::int32_t position, std::int32_t block_cnt,
                                      bool is_blocked_selector) {
    const bool has_to = profile.target_options.has_value();
    const std::int32_t eff_side =
        has_to ? profile.target_options->target_side
               : (profile.target_side != 0 ? profile.target_side : (is_heal ? 1 : 2));
    const std::int32_t eff_motion =
        has_to ? profile.target_options->target_motion
               : (profile.target_motion != 0
                      ? profile.target_motion
                      : ((is_heal || position == 2 || position == 3) ? 3 : 1));
    const std::int32_t eff_category = has_to ? profile.target_options->target_category : 1;
    const std::int32_t eff_filter =
        (profile.target_priority >= 0) ? profile.target_priority : (is_heal ? 3 : 4);

    SafeSetEnum(rt, sel, "_targetSide", eff_side);
    SafeSetEnum(rt, sel, "_targetMotion", eff_motion);
    SafeSetEnum(rt, sel, "_targetCategory", eff_category);
    SafeSetEnum(rt, sel, "_postFilter", eff_filter);

    if (has_to) {
        const auto& to = *profile.target_options;
        SafeSetField(rt, sel, "_ignoreTargetFree", to.ignore_target_free);
        SafeSetField(rt, sel, "_ignoreAllyTargetFree", to.ignore_ally_target_free);
        SafeSetField(rt, sel, "_ignoreHealFree", to.ignore_heal_free);
        SafeSetField(rt, sel, "_ignoreMotionMode", to.ignore_motion_mode);
        SafeSetField(rt, sel, "_ignoreTargetSide", to.ignore_target_side);
        SafeSetField(rt, sel, "_excludeSomeAbnormalFlags", to.exclude_some_abnormal_flags);
        SafeSetField(rt, sel, "_containSomeAbnormalFlags", to.contain_some_abnormal_flags);
        SafeSetEnum(rt, sel, "_excludeAbnormalFlag", to.exclude_abnormal_flag);
        SafeSetEnum(rt, sel, "_containAbnormalFlag", to.contain_abnormal_flag);
        if (!to.excluded_buff_keys.empty()) {
            SafeSetRef(rt, sel, "_excludedBuffKeys", BuildStringArray(rt, to.excluded_buff_keys));
        }
        SafeSetEnum(rt, sel, "_purposeMask", to.purpose_mask);
        SafeSetEnum(rt, sel, "_professionMask", to.profession_mask);
        SafeSetField(rt, sel, "_checkUnitType", to.check_unit_type);
        SafeSetEnum(rt, sel, "_unitTypeMask", to.unit_type_mask);
        SafeSetField(rt, sel, "_onlyIgnoreSomeOfTargetFreeCase",
                     to.only_ignore_some_of_target_free_case);
        SafeSetEnum(rt, sel, "_abnormalFlag", to.abnormal_flag);
        SafeSetEnum(rt, sel, "_abnormalCombo", to.abnormal_combo);
    } else {
        SafeSetEnum(rt, sel, "_purposeMask", is_heal ? 2 : 1);
        SafeSetField(rt, sel, "_ignoreTargetFree", false);
        SafeSetField(rt, sel, "_onlyIgnoreSomeOfTargetFreeCase", false);
        SafeSetEnum(rt, sel, "_abnormalFlag", 0);
    }
    SafeSetField(rt, sel, "_forceIgnoreCamouflage", profile.ignore_camouflage.value_or(false));

    const bool unlimited = profile.limit_target_num.has_value() && !*profile.limit_target_num;
    if (is_blocked_selector) {
        SafeSetField(rt, sel, "_limitedMaxTargetNumToBlockedCnt",
                     !unlimited && profile.max_targets_by_block);
        SafeSetField(rt, sel, "_allowZeroBlockCntLimit", false);
    }
    if (unlimited) {
        SafeSetField(rt, sel, "_limitTargetNum", false);
    } else if (profile.max_targets_by_block) {
        SafeSetField(rt, sel, "_limitTargetNum", true);
        SafeSetField(rt, sel, "_maxNum", std::max<std::int32_t>(1, block_cnt));
        SafeSetStr(rt, sel, "_maxTargetKey", "");
    } else if (profile.max_targets > 0) {
        SafeSetField(rt, sel, "_limitTargetNum", true);
        SafeSetField(rt, sel, "_maxNum", profile.max_targets);
        SafeSetStr(rt, sel, "_maxTargetKey", "");
    } else {
        SafeSetField(rt, sel, "_limitTargetNum", true);
        SafeSetField(rt, sel, "_maxNum", std::int32_t{1});
    }
}

// Defined in custom_injector_visuals.cpp
void ApplySkinAnimationsToSpineAnimator(Runtime& rt, Object* spine_anim,
                                        const std::vector<SkinAnimationDef>& anims,
                                        const std::vector<SkinMixSettingDef>& mixes);

}  // namespace ark::engine::injector_detail
