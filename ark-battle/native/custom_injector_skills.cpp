#include "custom_injector.h"
#include "custom_injector_internal.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <string>
#include <utility>
#include <vector>

namespace ark::engine {
namespace {

using il2cpp::Object;
using il2cpp::Runtime;
using namespace injector_detail;

bool HasAnyChannelingAnim(const std::optional<ChannelingAnimDef>& c) noexcept {
    return c.has_value() && (!c->begin_anim.empty() || !c->loop_anim.empty() || !c->end_anim.empty());
}

void PopulateSpData(Runtime& rt, Object* sp, const CustomSkillDef& skill) {
    SetEnumField(rt, sp, "spType", skill.sp_type);
    SetObscuredInt(rt, sp, "spCost", skill.sp_cost);
    SetObscuredInt(rt, sp, "initSp", skill.init_sp);
    SetObscuredInt(rt, sp, "maxChargeTime", std::max<std::int32_t>(1, skill.max_charge));
    SetObscuredFloat(rt, sp, "increment", skill.sp_increment);
    if (const auto* init_m = rt.TryFindMethod(sp, "Init", 0)) {
        rt.Call(sp, init_m);
    }
}

Object* BuildSkillBlackboard(Runtime& rt, const CustomSkillDef& skill,
                             bool is_ammo, float eff_duration) {
    Object* fresh_bb = rt.New(rt.FindClass("Torappu", "Blackboard"), true);
    std::vector<BbPairDef> merged_bb;
    merged_bb.reserve(skill.blackboard.size() + 3);
    if (eff_duration > 0.0f) {
        merged_bb.push_back(BbPairDef{"duration", eff_duration, std::nullopt});
    }
    if (is_ammo) {
        const bool has_explicit = std::any_of(
            skill.blackboard.begin(), skill.blackboard.end(),
            [](const BbPairDef& bp) { return AsciiCaseInsensitiveEqual(bp.key, "attack@trigger_time"); });
        if (!has_explicit) {
            merged_bb.push_back(BbPairDef{
                "attack@trigger_time",
                static_cast<float>(ResolveSkillAmmoCount(skill)),
                std::nullopt,
            });
        }
    }
    if (skill.replacement_attack.has_value()) {
        merged_bb.push_back(BbPairDef{"atk_scale", skill.replacement_attack->atk_scale, std::nullopt});
    }
    merged_bb.insert(merged_bb.end(), skill.blackboard.begin(), skill.blackboard.end());
    UpsertBlackboardPairs(rt, fresh_bb, merged_bb);
    return fresh_bb;
}

}  // namespace

// ============================================================================
// Pure Native SkillDB Registration & BattleCharacterData.mainSkill Patching
// ============================================================================

void CustomInjector::RegisterSkillInDb(Runtime& rt, std::string_view unit_id,
                                       const CustomSkillDef& skill_in,
                                       const std::vector<CustomAuraDef>& unit_auras,
                                       bool merge_skill_auras, bool is_token,
                                       std::string_view fallback_icon_id, bool needs_mode1,
                                       std::string& out_eff_skill_id) {
    CustomSkillDef skill = skill_in;
    if (merge_skill_auras) {
        for (const auto& a : unit_auras) {
            if (a.active_when != "skill_active") continue;
            bool dup = false;
            if (!a.id.empty()) {
                for (const auto& existing : skill.auras) {
                    if (existing.id == a.id) {
                        dup = true;
                        break;
                    }
                }
            }
            if (!dup) skill.auras.push_back(a);
        }
    }

    const std::string eff_skill_id =
        !skill.id.empty() ? skill.id
                          : (std::string(unit_id) + "_s" + std::to_string(std::max<std::int32_t>(1, skill.slot)));
    const std::string eff_skill_name = !skill.name.empty() ? skill.name : eff_skill_id;
    const std::string eff_icon_id = !skill.icon_id.empty() ? skill.icon_id : std::string(fallback_icon_id);
    const bool is_ammo = IsAmmoSkill(skill);
    const std::int32_t eff_duration_type = is_ammo ? 1 : skill.duration_type;
    const float eff_duration = (is_ammo && skill.duration == 0.0f) ? -1.0f : skill.duration;
    const std::string& eff_sc = skill.skill_class;
    const std::int32_t eff_skill_lvl = (skill.skill_level > 0) ? skill.skill_level : (is_token ? 7 : 10);

    if (needs_mode1) {
        skill_mode_switch_[eff_skill_id] =
            SkillModeSwitchConfig{true, skill.attack_override.reset_attack_cd};
        if (eff_sc != "ToggleSkill") {
            const std::string mode_buff_key = "__ark_mode1_" + eff_skill_id;
            if (!buff_datas_.contains(mode_buff_key)) {
                CustomBuffDef mode_buff{};
                mode_buff.buff_key = mode_buff_key;
                mode_buff.is_durable_buff = true;
                mode_buff.status_resistable = 0;  // StatusResistable.NO
                mode_buff.override_type = 2;      // OverrideType.UNIQUE
                mode_buff.life_time_type = 2;     // LifeType.INFINITY

                const auto make_switch_node = [](std::int64_t mode_idx, bool restore_default,
                                                 bool restart_fsm) -> ActionNodeDef {
                    ActionNodeDef nd{};
                    nd.node_type = "SwitchMode";
                    ActionNodeFieldDef f_mode{};
                    f_mode.name = "_modeIndex";
                    f_mode.kind = ActionNodeFieldDef::Kind::Int;
                    f_mode.i = mode_idx;
                    ActionNodeFieldDef f_load{};
                    f_load.name = "_loadModeFromBlackboard";
                    f_load.kind = ActionNodeFieldDef::Kind::Bool;
                    f_load.b = false;
                    ActionNodeFieldDef f_restore{};
                    f_restore.name = "_restoreDefault";
                    f_restore.kind = ActionNodeFieldDef::Kind::Bool;
                    f_restore.b = restore_default;
                    ActionNodeFieldDef f_restart{};
                    f_restart.name = "_restartFSM";
                    f_restart.kind = ActionNodeFieldDef::Kind::Bool;
                    f_restart.b = restart_fsm;
                    ActionNodeFieldDef f_target{};
                    f_target.name = "_targetType";
                    f_target.kind = ActionNodeFieldDef::Kind::Int;
                    f_target.i = 3;  // Nodes.ActionTargetType.BUFF_OWNER
                    nd.fields = {
                        std::move(f_mode),
                        std::move(f_load),
                        std::move(f_restore),
                        std::move(f_restart),
                        std::move(f_target),
                    };
                    return nd;
                };

                // Buff.Event.ON_BUFF_START = 0 -> switch owner to Mode[1]
                mode_buff.events[0] = {
                    make_switch_node(1, false, skill.attack_override.reset_attack_cd),
                };
                // Buff.Event.ON_BUFF_FINISH = 1 -> restore owner to default Mode[0]
                mode_buff.events[1] = {
                    make_switch_node(0, true, skill.restart_fsm_on_end),
                };

                Object* bd = BuildBuffData(rt, mode_buff);
                if (Object* bdb = TrySingletonInstance(rt, "Torappu.Battle", "BuffDB")) {
                    if (Object* bmap = rt.GetField<Object*>(bdb, "m_dataMap")) {
                        TrackedDictPut(rt, SingletonDbSlot::BuffDbDataMap, bmap, mode_buff_key, bd);
                    }
                }
                buff_datas_[mode_buff_key].Reset(rt, bd);
                RegisterCustomBuffTemplate(rt, mode_buff);
            }
            if (std::find(skill.during_buff_keys.begin(), skill.during_buff_keys.end(), mode_buff_key) ==
                skill.during_buff_keys.end()) {
                skill.during_buff_keys.push_back(mode_buff_key);
            }
        }
    }

    Object* sp = rt.New(rt.FindClass("Torappu", "SpData"), true);
    PopulateSpData(rt, sp, skill);
    Object* fresh_bb = BuildSkillBlackboard(rt, skill, is_ammo, eff_duration);

    skill.id = eff_skill_id;
    skill.name = eff_skill_name;
    skill.icon_id = eff_icon_id;
    custom_skills_[eff_skill_id] = skill;
    out_eff_skill_id = eff_skill_id;

    try {
        if (Object* sdb = TrySingletonInstance(rt, "Torappu", "SkillDB")) {
            if (Object* smap = rt.GetField<Object*>(sdb, "m_dataMap")) {
                auto* sdb_cls = rt.FindClass("Torappu", "SkillDataBundle");
                auto* lvl_cls = rt.FindClass("Torappu", "SkillDataBundle+LevelData");
                auto* lvls_cls = rt.FieldClass(sdb_cls, "levels");
                Object* bundle = rt.New(sdb_cls, true);
                SetStr(rt, bundle, "skillId", eff_skill_id);
                if (!eff_icon_id.empty()) SetStr(rt, bundle, "iconId", eff_icon_id);
                rt.SetField<bool>(bundle, "hidden", false);
                Object* lvls = rt.New(lvls_cls, true);
                const std::int32_t max_lv = std::max<std::int32_t>(10, eff_skill_lvl);
                for (std::int32_t lv = 0; lv < max_lv; ++lv) {
                    Object* ld = rt.New(lvl_cls, true);
                    SetStr(rt, ld, "name", eff_skill_name);
                    if (!skill.range_id.empty()) {
                        SetStr(rt, ld, "rangeId", skill.range_id);
                    } else {
                        SetRef(rt, ld, "rangeId", nullptr);
                    }
                    SetStr(rt, ld, "description", skill.description);
                    SetEnumField(rt, ld, "skillType", skill.skill_type);
                    SetEnumField(rt, ld, "durationType", eff_duration_type);
                    SetRef(rt, ld, "spData", sp);
                    SetStr(rt, ld, "prefabId", "sktok_empty");
                    SetObscuredFloat(rt, ld, "duration", eff_duration);
                    SetRef(rt, ld, "blackboard", fresh_bb);
                    std::array<void*, 1> a{ld};
                    rt.Call(lvls, "Add", a);
                }
                SetRef(rt, bundle, "levels", lvls);
                owned_roots_.emplace_back(rt, bundle);
                TrackedDictPut(rt, SingletonDbSlot::SkillDbDataMap, smap, eff_skill_id, bundle);
            }
        }
    } catch (const std::exception& e) {
        report_.errors.push_back("RegisterSkillDB(" + eff_skill_id + "): " + e.what());
    }
}

void CustomInjector::PatchMainSkillAndDb(Runtime& rt, Object* target_cd,
                                         std::string_view unit_id,
                                         const CustomSkillDef& skill_in,
                                         const std::vector<CustomAuraDef>& unit_auras,
                                         bool needs_mode1,
                                         bool is_token) {
    Object* main_sk = rt.GetField<Object*>(target_cd, "mainSkill");
    std::string orig_icon_id;
    if (main_sk) {
        orig_icon_id = ReadStrOr(
            rt, rt.Call(main_sk, rt.FindBoundMethod(native::MethodId::SkillDataGetIconId)));
        if (orig_icon_id.empty()) {
            orig_icon_id = ReadStrOr(rt, rt.GetField<Object*>(main_sk, "iconId"));
        }
        if (orig_icon_id.empty()) {
            orig_icon_id = ReadStrOr(rt, rt.GetField<Object*>(main_sk, "skillId"));
        }
    } else {
        main_sk = rt.New(rt.FindClass("Torappu", "SkillData"), true);
        SetRef(rt, target_cd, "mainSkill", main_sk);
    }

    std::string eff_skill_id;
    RegisterSkillInDb(rt, unit_id, skill_in, unit_auras, true, is_token, orig_icon_id, needs_mode1, eff_skill_id);
    const auto& skill = custom_skills_[eff_skill_id];
    const bool is_ammo = IsAmmoSkill(skill);
    const std::int32_t eff_duration_type = is_ammo ? 1 : skill.duration_type;
    const float eff_duration = (is_ammo && skill.duration == 0.0f) ? -1.0f : skill.duration;
    const std::int32_t eff_skill_lvl = (skill.skill_level > 0) ? skill.skill_level : (is_token ? 7 : 10);

    SetStr(rt, main_sk, "skillId", skill.id);
    SetStr(rt, main_sk, "name", skill.name);
    SetStr(rt, main_sk, "description", skill.description);
    if (!skill.icon_id.empty()) {
        SetStr(rt, main_sk, "iconId", skill.icon_id);
    } else if (orig_icon_id.empty()) {
        SetRef(rt, main_sk, "iconId", nullptr);
    }
    SetStr(rt, main_sk, "prefabKey", "sktok_empty");
    rt.SetField<bool>(main_sk, "isPrefabKeyOverridden", true);
    if (!skill.range_id.empty()) {
        SetStr(rt, main_sk, "rangeId", skill.range_id);
    } else {
        SetRef(rt, main_sk, "rangeId", nullptr);
    }
    rt.SetField<std::int32_t>(main_sk, "level", eff_skill_lvl);
    SetEnumField(rt, main_sk, "skillType", skill.skill_type);
    SetEnumField(rt, main_sk, "durationType", eff_duration_type);
    rt.SetField<float>(main_sk, "duration", eff_duration);

    Object* sp = rt.GetField<Object*>(main_sk, "spData");
    if (!sp) {
        sp = rt.New(rt.FindClass("Torappu", "SpData"), true);
        SetRef(rt, main_sk, "spData", sp);
    }
    PopulateSpData(rt, sp, skill);

    Object* fresh_bb = BuildSkillBlackboard(rt, skill, is_ammo, eff_duration);
    SetRef(rt, main_sk, "blackboard", fresh_bb);
    if (const auto* init_m = rt.TryFindMethod(main_sk, "InitIfNot", 0)) {
        rt.Call(main_sk, init_m);
    }
}

// ============================================================================
// Pure Native Runtime Skill & Aura Assembler
// ============================================================================

Object* CustomInjector::BuildTargetValidator(Runtime& rt, Object* go, const CustomAuraDef& aura,
                                             bool use_in_attack_range) {
    Object* tv = AddComponentByName(
        rt, go,
        use_in_attack_range ? "Torappu.Battle.InAttackRangeTargetValidator, Assembly-CSharp"
                            : "Torappu.Battle.TargetValidator, Assembly-CSharp");
    TargetOptionsDef to{};
    if (aura.target_options.has_value()) {
        to = *aura.target_options;
    } else {
        to.target_side = aura.target_side;
        to.target_motion = aura.target_motion;
        to.target_category = aura.target_category;
        to.enable_advanced_options = false;
        to.ignore_target_free = false;
        to.only_ignore_some_of_target_free_case = false;
        to.abnormal_flag = 0;
    }
    Object* to_box = BuildTargetOptionsBox(rt, to);
    auto* to_cls = rt.FindClass("Torappu.Battle", "TargetOptions");
    rt.SetField(tv, "_targetOptions", rt.Unbox(to_box), rt.ValueSize(to_cls));
    return tv;
}

Object* CustomInjector::BuildAuraAbilityOnGo(Runtime& rt, Object* aura_go,
                                             const CustomAuraDef& aura,
                                             const std::vector<std::string>& extra_passive_buff_keys) {
    EnsureBuffDbSynced(rt);
    const std::int32_t eff_side =
        aura.target_options.has_value() ? aura.target_options->target_side : aura.target_side;
    const std::int32_t eff_motion =
        aura.target_options.has_value() ? aura.target_options->target_motion : aura.target_motion;
    const std::int32_t eff_cat =
        aura.target_options.has_value() ? aura.target_options->target_category : aura.target_category;

    const bool explicit_global = (aura.ability_class == "GlobalAuraAbility");
    const bool explicit_char_non_phys = (aura.ability_class == "CharacterNonPhysicsAuraAbility");
    const bool explicit_physics_aura =
        (aura.ability_class == "AuraAbilityRealCheck" || aura.ability_class == "AuraAbility");

    const bool is_global = explicit_global || (aura.ability_class.empty() && aura.range_mode == "global");
    const bool use_physics_range_aura =
        explicit_physics_aura || (aura.ability_class.empty() && !is_global && !aura.range_id.empty());
    const bool use_char_non_physics =
        explicit_char_non_phys ||
        (aura.ability_class.empty() && !is_global && !use_physics_range_aura && eff_side == 1);
    const bool use_in_attack_range_tv = (!is_global && !use_physics_range_aura && !use_char_non_physics);

    Object* range_comp = nullptr;
    if (use_physics_range_aura) {
        SetGameObjectLayer(rt, aura_go, ResolveAuraColliderLayer(rt));
        AddRigidbody2D(rt, aura_go, /*body_type=Kinematic*/ 1);

        if (!aura.range_id.empty()) {
            range_comp = AddComponentByName(rt, aura_go, "Torappu.Battle.ConstBoxRange, Assembly-CSharp");
            SafeSetStr(rt, range_comp, "_rangeId", aura.range_id);
        } else {
            range_comp = AddComponentByName(rt, aura_go, "Torappu.Battle.AutoLoadBoxRange, Assembly-CSharp");
        }
    }

    Object* tv = BuildTargetValidator(rt, aura_go, aura, use_in_attack_range_tv);

    const char* ab_qname = nullptr;
    if (use_physics_range_aura) {
        ab_qname = (aura.ability_class == "AuraAbility")
                       ? "Torappu.Battle.Abilities.AuraAbility, Assembly-CSharp"
                       : "Torappu.Battle.Abilities.AuraAbilityRealCheck, Assembly-CSharp";
    } else if (use_char_non_physics) {
        ab_qname = "Torappu.Battle.Abilities.CharacterNonPhysicsAuraAbility, Assembly-CSharp";
    } else {
        ab_qname = "Torappu.Battle.Abilities.GlobalAuraAbility, Assembly-CSharp";
    }
    Object* ab = AddComponentByName(rt, aura_go, ab_qname);

    if (range_comp) {
        SafeSetRef(rt, ab, "_range", range_comp);
    }
    if (use_char_non_physics) {
        SafeSetField(rt, ab, "_useOwnerAttackRange",
                     aura.use_owner_attack_range.value_or(aura.range_id.empty()));
    }

    std::vector<std::string> merged_passive = aura.passive_buff_keys;
    merged_passive.insert(merged_passive.end(), extra_passive_buff_keys.begin(),
                          extra_passive_buff_keys.end());

    SafeSetRef(rt, ab, "_targetValidator", tv);
    SafeSetEnum(rt, ab, "_targetSide", eff_side);
    SafeSetEnum(rt, ab, "_targetMotion", eff_motion);
    SafeSetEnum(rt, ab, "_targetCategory", eff_cat);
    SafeSetRef(rt, ab, "_buffs", BuildBuffDataArray(rt, aura.buff_keys));
    SafeSetRef(rt, ab, "_passiveBuffs", BuildBuffDataArray(rt, merged_passive));
    SafeSetEnum(rt, ab, "_selfOption", aura.self_option);
    SafeSetField(rt, ab, "_removeBuffWhenTargetLeave", aura.remove_when_target_leave);
    SafeSetField(rt, ab, "_removeBuffWhenAbilityDetached", aura.remove_when_detached);
    SafeSetField(rt, ab, "_listenUnitRebornEvent", aura.listen_unit_reborn_event);
    SafeSetField(rt, ab, "_tryRemoveBuffFirstWhenReborn", true);
    SafeSetField(rt, ab, "_useDurableRallyPointLikeSwitch", true);
    SafeSetRef(rt, ab, "_effects", BuildStringArray(rt, aura.effects));

    const bool default_force_tick =
        (aura.interval > 0.0f) || use_in_attack_range_tv || use_char_non_physics || is_global;
    const bool force_tick = aura.force_tick.value_or(default_force_tick);
    const float interval = (aura.interval > 0.0f) ? aura.interval : (force_tick ? 0.033f : 0.0f);
    SafeSetField(rt, ab, "_forceTick", force_tick);
    SafeSetField(rt, ab, "_interval", interval);
    return ab;
}

Object* CustomInjector::CreateChildAuraAbility(Runtime& rt, Object* parent_tf,
                                               const CustomAuraDef& aura, std::size_t idx,
                                               std::vector<Object*>& child_gos) {
    const std::string cname = "Aura_" + (aura.id.empty() ? std::to_string(idx) : aura.id);
    Object* child_go = NewGameObjectInactive(rt, cname);
    SetTransformParent(rt, child_go, parent_tf, false);
    Object* ab = BuildAuraAbilityOnGo(rt, child_go, aura, {});
    child_gos.push_back(child_go);
    return ab;
}

Object* CustomInjector::BuildProjectileAuraAbilityOnGo(Runtime& rt, Object* aura_go,
                                                       const CustomProjectileAuraDef& def) {
    SetGameObjectLayer(rt, aura_go, ResolveAuraColliderLayer(rt));
    if (std::abs(def.offset[0]) > 1e-5f || std::abs(def.offset[1]) > 1e-5f || std::abs(def.offset[2]) > 1e-5f) {
        SetTransformVec3(rt, GetTransform(rt, aura_go), "set_localPosition",
                         def.offset[0], def.offset[1], def.offset[2]);
    }
    AddRigidbody2D(rt, aura_go, /*body_type=Kinematic*/ 1);

    // 1. Official Range (CircleRange + CircleCollider2D, ConstBoxRange, or AutoLoadBoxRange)
    if (def.radius > 0.0f) {
        AddCircleCollider2D(rt, aura_go, /*is_trigger=*/true, def.radius);
        AddComponentByName(rt, aura_go, "Torappu.Battle.CircleRange, Assembly-CSharp");
    } else if (!def.range_id.empty()) {
        Object* crng = AddComponentByName(rt, aura_go, "Torappu.Battle.ConstBoxRange, Assembly-CSharp");
        SafeSetStr(rt, crng, "_rangeId", def.range_id);
    } else {
        AddComponentByName(rt, aura_go, "Torappu.Battle.AutoLoadBoxRange, Assembly-CSharp");
    }

    // 2. Official ProjectileValidator
    Object* pv = AddComponentByName(rt, aura_go, "Torappu.Battle.ProjectileValidator, Assembly-CSharp");
    SafeSetEnum(rt, pv, "_targetSide", def.target_side);
    SafeSetField(rt, pv, "_verifyProjectileType", def.verify_projectile_type);
    SafeSetEnum(rt, pv, "_projectileType", def.projectile_type);
    SafeSetField(rt, pv, "_graphicExclude", def.graphic_exclude);
    SafeSetField(rt, pv, "_onlySourceIsMe", def.only_source_is_me);
    if (!def.projectile_keys.empty()) {
        auto* pv_cls = rt.GetObjectClass(pv);
        if (rt.HasField(pv_cls, "_projectileKeys")) {
            auto* pk_cls = rt.FieldClass(pv_cls, "_projectileKeys");
            Object* pk_list = rt.New(pk_cls, true);
            for (const auto& k : def.projectile_keys) {
                std::array<void*, 1> ka{rt.NewString(k)};
                rt.Call(pk_list, "Add", ka);
            }
            SetRef(rt, pv, "_projectileKeys", pk_list);
        }
    }

    // 3. Official ProjectileAuraAbility
    Object* ab = AddComponentByName(rt, aura_go, "Torappu.Battle.Abilities.ProjectileAuraAbility, Assembly-CSharp");
    SafeSetRef(rt, ab, "_projectileValidator", pv);
    SafeSetRef(rt, ab, "_effects", BuildStringArray(rt, def.effects));
    if (!def.id.empty()) {
        auto* ab_cls = rt.GetObjectClass(ab);
        if (rt.HasField(ab_cls, "_metadata")) {
            auto* mcls = rt.FieldClass(ab_cls, "_metadata");
            Object* mbox = rt.GetFieldValue(ab, "_metadata");
            if (!mbox) mbox = rt.New(mcls, false);
            SafeSetStr(rt, mbox, "namedAsAlias", def.id);
            rt.SetField(ab, "_metadata", rt.Unbox(mbox), rt.ValueSize(mcls));
        }
    }

    // 4. Optional vanilla ProjectileAuraBehaviour attachments (0 QuickJS)
    if (def.move_scale.has_value()) {
        Object* bh = AddComponentByName(rt, aura_go, "Torappu.Battle.ProjectileMoveScaleBehaviour, Assembly-CSharp");
        SafeSetField(rt, bh, "_moveScale", *def.move_scale);
    }
    if (def.attract_to_owner) {
        AddComponentByName(rt, aura_go, "Torappu.Battle.AttractProjectileTraceTargetToOwner, Assembly-CSharp");
    }
    if (def.eliminate_on_exit) {
        Object* bh = AddComponentByName(rt, aura_go, "Torappu.Battle.ElimateProjectileByExitRangeTime, Assembly-CSharp");
        SafeSetField(rt, bh, "_keepAliveIfContainsTraceTarget", def.keep_alive_if_trace_target);
    }
    if (def.prob_eliminate) {
        Object* bh = AddComponentByName(rt, aura_go, "Torappu.Battle.ProjectileProbElimateBehaviour, Assembly-CSharp");
        SafeSetField(rt, bh, "_eliminateOnEnter", def.eliminate_on_enter);
        if (!def.effect_on_eliminate_pos.empty()) {
            SafeSetStr(rt, bh, "_effectOnEliminatePos", def.effect_on_eliminate_pos);
        }
        if (!def.audio_signal_when_eliminate.empty()) {
            SafeSetStr(rt, bh, "_audioSignalWhenEliminate", def.audio_signal_when_eliminate);
        }
    }
    return ab;
}

Object* CustomInjector::OnCreateSkill(Object* skill_data) {
    if (!bound_runtime_ || !skill_data || custom_skills_.empty()) return nullptr;
    auto& rt = *bound_runtime_;
    const std::string skill_id = ReadStrOr(rt, rt.GetField<Object*>(skill_data, "skillId"));
    if (skill_id.empty()) return nullptr;
    const auto it = custom_skills_.find(skill_id);
    if (it == custom_skills_.end()) return nullptr;

    const auto& skill = it->second;
    EnsureBuffDbSynced(rt);

    Object* go = NewGameObjectInactive(rt, skill_id);
    Object* root_tf = GetTransform(rt, go);
    std::vector<Object*> child_gos;
    std::vector<Object*> extra_abilities;
    std::vector<std::string> during_buffs = skill.during_buff_keys;

    const bool is_ammo = IsAmmoSkill(skill);
    const float eff_dur = (is_ammo && skill.duration == 0.0f) ? -1.0f : skill.duration;
    const std::string& eff_sc = skill.skill_class;
    auto* ability_cls = rt.FindClass("Torappu.Battle", "Ability");

    // 1. Attach primary Ability FIRST (satisfies [RequireComponent(typeof(Ability))] on BasicSkill)
    if (eff_sc == "CastSkill" || eff_sc == "CastSkillWithLimitTimes" || eff_sc == "CastSkillWithSuspendable") {
        if (skill.check_buff_early_finish && !skill.buff_keys.empty() && !skill.auras.empty()) {
            Object* ab = AddComponentByName(
                rt, go, "Torappu.Battle.Abilities.ActiveBuffAbility, Assembly-CSharp");
            SetRef(rt, ab, "_buffs", BuildBuffDataArray(rt, skill.buff_keys));
            SetRef(rt, ab, "_passiveBuffs", BuildBuffDataArray(rt, skill.passive_buff_keys));
            rt.SetField<bool>(ab, "_checkBuffEarlyFinish", true);
            rt.SetField<bool>(ab, "_updateLifetimeWhenSpellStart", true);
            rt.SetField<bool>(ab, "_waitForAttackEvent", false);
            for (std::size_t i = 0; i < skill.auras.size(); ++i) {
                extra_abilities.push_back(CreateChildAuraAbility(rt, root_tf, skill.auras[i], i, child_gos));
            }
        } else if (!skill.auras.empty() || (skill.buff_keys.empty() && eff_dur != 0.0f)) {
            Object* wrap = AddComponentByName(
                rt, go, "Torappu.Battle.Abilities.ActiveAbilityWrapper, Assembly-CSharp");
            rt.SetField<bool>(wrap, "_isInfinity", eff_dur < 0.0f);
            SetStr(rt, wrap, "_durationKey", "duration");
            rt.SetField<bool>(wrap, "_waitForAttackEvent", false);

            Object* wrap_arr = rt.NewArray(ability_cls, skill.auras.size());
            for (std::size_t i = 0; i < skill.auras.size(); ++i) {
                Object* aura_ab = CreateChildAuraAbility(rt, root_tf, skill.auras[i], i, child_gos);
                rt.ArraySetValue(wrap_arr, i, aura_ab);
            }
            SetRef(rt, wrap, "_wrappedAbilities", wrap_arr);
            for (const auto& bk : skill.buff_keys) during_buffs.push_back(bk);
            if (!skill.passive_buff_keys.empty()) {
                Object* passive_go = NewGameObjectInactive(rt, "PassiveBuffs");
                SetTransformParent(rt, passive_go, root_tf, false);
                Object* pab = AddComponentByName(
                    rt, passive_go, "Torappu.Battle.Abilities.PassiveBuffAbility, Assembly-CSharp");
                SetRef(rt, pab, "_buffs", BuildBuffDataArray(rt, skill.passive_buff_keys));
                child_gos.push_back(passive_go);
                extra_abilities.push_back(pab);
            }
        } else if (!skill.buff_keys.empty() || !skill.passive_buff_keys.empty()) {
            Object* ab = AddComponentByName(
                rt, go, "Torappu.Battle.Abilities.ActiveBuffAbility, Assembly-CSharp");
            SetRef(rt, ab, "_buffs", BuildBuffDataArray(rt, skill.buff_keys));
            SetRef(rt, ab, "_passiveBuffs", BuildBuffDataArray(rt, skill.passive_buff_keys));
            rt.SetField<bool>(ab, "_checkBuffEarlyFinish", skill.check_buff_early_finish);
            rt.SetField<bool>(ab, "_updateLifetimeWhenSpellStart", true);
            rt.SetField<bool>(ab, "_waitForAttackEvent", false);
        } else {
            AddComponentByName(rt, go, "Torappu.Battle.EmptyAbility, Assembly-CSharp");
        }
    } else if (eff_sc == "ToggleSkill") {
        std::vector<std::string> self_buffs = skill.buff_keys;
        self_buffs.insert(self_buffs.end(), skill.passive_buff_keys.begin(), skill.passive_buff_keys.end());
        if (!skill.auras.empty()) {
            BuildAuraAbilityOnGo(rt, go, skill.auras[0], self_buffs);
            for (std::size_t i = 1; i < skill.auras.size(); ++i) {
                extra_abilities.push_back(CreateChildAuraAbility(rt, root_tf, skill.auras[i], i, child_gos));
            }
        } else {
            Object* ab = AddComponentByName(
                rt, go, "Torappu.Battle.Abilities.PassiveBuffAbility, Assembly-CSharp");
            SetRef(rt, ab, "_buffs", BuildBuffDataArray(rt, self_buffs));
        }
    } else if (eff_sc == "ReplacementSkill") {
        const ReplacementAttackDef ra = skill.replacement_attack.value_or(ReplacementAttackDef{});
        const bool is_multi_melee = (ra.ability_class == "MultiMeleeAttack");
        const bool is_ranged = (ra.ability_class == "RangedAttack");
        const bool is_multi_ranged = (ra.ability_class == "MultiRangedAttack");
        const char* ab_qname = is_multi_melee
                                   ? "Torappu.Battle.Abilities.MultiMeleeAttack, Assembly-CSharp"
                               : is_ranged
                                   ? "Torappu.Battle.Abilities.RangedAttack, Assembly-CSharp"
                               : is_multi_ranged
                                   ? "Torappu.Battle.Abilities.MultiRangedAttack, Assembly-CSharp"
                                   : "Torappu.Battle.Abilities.MeleeAttack, Assembly-CSharp";
        Object* ab = AddComponentByName(rt, go, ab_qname);
        SetEnumField(rt, ab, "_damageType", ra.damage_type);
        rt.SetField<float>(ab, "_atkScale", 1.0f);
        SetStr(rt, ab, "_atkScaleKey", "atk_scale");
        SetEnumField(rt, ab, "_attackType", 1);  // Modifier.SourceAttackType.NORMAL = 1
        SetEnumField(rt, ab, "_elementDamageType", ra.element_damage_type);
        rt.SetField<float>(ab, "_epDamageRatio", ra.ep_damage_ratio);
        SetStr(rt, ab, "_animKey", ra.anim_key.empty() ? "Attack" : ra.anim_key);
        rt.SetField<bool>(ab, "_waitForAttackEvent", true);
        SetEnumField(rt, ab, "_selectTargetSource", 1);  // AbilityStandard.SelectTargetSource.FROM_OWNER = 1
        SetRef(rt, ab, "_activeBuffs", BuildBuffDataArray(rt, ra.active_buff_keys));
        if (is_multi_melee || is_multi_ranged) {
            rt.SetField<std::int32_t>(ab, "_additionalTimes", ra.additional_times);
            rt.SetField<float>(ab, "_triggerDelta", ra.trigger_delta);
            rt.SetField<bool>(ab, "_splitDamage", ra.split_damage);
        }
        if (is_ranged || is_multi_ranged) {
            SetStr(rt, ab, "_projectileKey", ra.projectile_key);
            SetRef(rt, ab, "_extraProjectileKeys", BuildStringArray(rt, {}));
        }
        if (is_multi_ranged) {
            SetRef(rt, ab, "_additionalProjectiles", BuildStringArray(rt, {}));
        }
    } else if (eff_sc == "PassiveSkill") {
        std::vector<std::string> self_buffs = skill.buff_keys;
        self_buffs.insert(self_buffs.end(), skill.passive_buff_keys.begin(), skill.passive_buff_keys.end());
        if (!skill.auras.empty()) {
            BuildAuraAbilityOnGo(rt, go, skill.auras[0], self_buffs);
            for (std::size_t i = 1; i < skill.auras.size(); ++i) {
                extra_abilities.push_back(CreateChildAuraAbility(rt, root_tf, skill.auras[i], i, child_gos));
            }
        } else {
            Object* ab = AddComponentByName(
                rt, go, "Torappu.Battle.Abilities.PassiveBuffAbility, Assembly-CSharp");
            SetRef(rt, ab, "_buffs", BuildBuffDataArray(rt, self_buffs));
        }
    } else {
        if (!skill.buff_keys.empty() || !skill.passive_buff_keys.empty()) {
            Object* ab = AddComponentByName(
                rt, go, "Torappu.Battle.Abilities.ActiveBuffAbility, Assembly-CSharp");
            SetRef(rt, ab, "_buffs", BuildBuffDataArray(rt, skill.buff_keys));
            SetRef(rt, ab, "_passiveBuffs", BuildBuffDataArray(rt, skill.passive_buff_keys));
            rt.SetField<bool>(ab, "_checkBuffEarlyFinish", skill.check_buff_early_finish);
            rt.SetField<bool>(ab, "_updateLifetimeWhenSpellStart", true);
            rt.SetField<bool>(ab, "_waitForAttackEvent", false);
        } else {
            AddComponentByName(rt, go, "Torappu.Battle.EmptyAbility, Assembly-CSharp");
        }
    }

    // 2. Attach BasicSkill subclass
    auto* int32_cls = rt.FindClass("System", "Int32", "mscorlib");
    Object* sk = nullptr;
    if (eff_sc == "CastSkillWithLimitTimes") {
        sk = AddComponentByName(rt, go, "Torappu.Battle.CastSkillWithLimitTimes, Assembly-CSharp");
        rt.SetField<bool>(sk, "_switchToState", skill.switch_to_state);
        rt.SetField<bool>(sk, "_allowNoTarget", skill.allow_no_target);
        rt.SetField<bool>(sk, "_showSpAsBulletMode", true);
        rt.SetField<bool>(sk, "_fetchFromMainAttack", true);
        rt.SetField<bool>(sk, "_fromMainRawAttack", true);
        rt.SetField<std::int32_t>(sk, "_modeIndex", 1);
        SetRef(rt, sk, "_extraModeIndex", rt.NewArray(int32_cls, 0));
        rt.SetField<bool>(sk, "_finishSkillWithProgress", true);
        rt.SetField<bool>(sk, "_canDiscardRemainingCount", skill.can_discard_remaining);
        rt.SetField<bool>(sk, "_isOverloadSkill", skill.is_overload_skill);
        rt.SetField<std::int32_t>(sk, "_attackBlackboardModeIndex", 1);
        rt.SetField<std::int32_t>(sk, "_rangeIdModeIndex", !skill.range_id.empty() ? 1 : -1);
        SetRef(rt, sk, "_beginEffect", BuildStringArray(rt, skill.begin_effects));
        rt.SetField<bool>(sk, "_playSkillBeginAnim", skill.play_skill_begin_anim);
    } else if (eff_sc == "CastSkillWithSuspendable") {
        sk = AddComponentByName(rt, go, "Torappu.Battle.CastSkillWithSuspendable, Assembly-CSharp");
        const auto ms_it = skill_mode_switch_.find(skill_id);
        const bool sw = (ms_it != skill_mode_switch_.end() && ms_it->second.switch_to_mode1);
        rt.SetField<bool>(sk, "_switchToState", skill.switch_to_state);
        rt.SetField<bool>(sk, "_allowNoTarget", skill.allow_no_target);
        rt.SetField<bool>(sk, "_isOverloadSkill", skill.is_overload_skill);
        rt.SetField<bool>(sk, "_checkFinishedBuffWhenStopAffect", skill.check_finished_buff_when_stop_affect);
        rt.SetField<std::int32_t>(sk, "_attackBlackboardModeIndex", -1);
        rt.SetField<std::int32_t>(sk, "_rangeIdModeIndex", (sw && !skill.range_id.empty()) ? 1 : -1);
        SetRef(rt, sk, "_buffsWhenDiscard", BuildBuffDataArray(rt, skill.discard_buff_keys));
        SetRef(rt, sk, "_beginEffect", BuildStringArray(rt, skill.begin_effects));
        rt.SetField<bool>(sk, "_playSkillBeginAnim", skill.play_skill_begin_anim);
    } else if (eff_sc == "ToggleSkill") {
        sk = AddComponentByName(rt, go, "Torappu.Battle.ToggleSkill, Assembly-CSharp");
        const auto ms_it = skill_mode_switch_.find(skill_id);
        const bool switch_mode1 = (ms_it != skill_mode_switch_.end() && ms_it->second.switch_to_mode1);
        rt.SetField<std::int32_t>(sk, "_switchToMode", switch_mode1 ? 1 : 0);
        rt.SetField<bool>(sk, "_switchToModeDown", false);
        rt.SetField<bool>(sk, "_switchToState", skill.switch_to_state);
        rt.SetField<bool>(sk, "_restartFSM",
                          switch_mode1 ? (ms_it->second.restart_fsm || skill.restart_fsm_on_end)
                                       : skill.restart_fsm_on_end);
        rt.SetField<bool>(sk, "_useAbilityHandleToggle", !switch_mode1);
        rt.SetField<std::int32_t>(sk, "_attackBlackboardModeIndex", -1);
        rt.SetField<std::int32_t>(sk, "_rangeIdModeIndex", -1);
        SetRef(rt, sk, "_beginEffect", BuildStringArray(rt, skill.begin_effects));
        rt.SetField<bool>(sk, "_playSkillBeginAnim", skill.play_skill_begin_anim);
    } else if (eff_sc == "ReplacementSkill") {
        sk = AddComponentByName(rt, go, "Torappu.Battle.ReplacementSkillFixed, Assembly-CSharp");
        rt.SetField<bool>(sk, "_recoverSpIfTargetDead", skill.recover_sp_if_target_dead);
        rt.SetField<bool>(sk, "_cancelIfSearchTargetFailed", skill.cancel_if_search_target_failed);
        rt.SetField<bool>(sk, "_allowReplacementOnTick", true);
        rt.SetField<std::int32_t>(sk, "_attackBlackboardModeIndex", -1);
        rt.SetField<std::int32_t>(sk, "_rangeIdModeIndex", -1);
        SetRef(rt, sk, "_beginEffect", BuildStringArray(rt, skill.begin_effects));
        rt.SetField<bool>(sk, "_playSkillBeginAnim", skill.play_skill_begin_anim);
    } else if (eff_sc == "PassiveSkill") {
        sk = AddComponentByName(rt, go, "Torappu.Battle.PassiveSkill, Assembly-CSharp");
        rt.SetField<bool>(sk, "_attachInDummy", false);
        rt.SetField<std::int32_t>(sk, "_attackBlackboardModeIndex", -1);
        rt.SetField<std::int32_t>(sk, "_rangeIdModeIndex", -1);
        SetRef(rt, sk, "_beginEffect", BuildStringArray(rt, skill.begin_effects));
        rt.SetField<bool>(sk, "_playSkillBeginAnim", skill.play_skill_begin_anim);
    } else {
        sk = AddComponentByName(rt, go, "Torappu.Battle.CastSkill, Assembly-CSharp");
        const auto ms_it = skill_mode_switch_.find(skill_id);
        const bool sw = (ms_it != skill_mode_switch_.end() && ms_it->second.switch_to_mode1);
        rt.SetField<bool>(sk, "_switchToState", skill.switch_to_state);
        rt.SetField<bool>(sk, "_allowNoTarget", skill.allow_no_target);
        rt.SetField<std::int32_t>(sk, "_attackBlackboardModeIndex", -1);
        rt.SetField<std::int32_t>(sk, "_rangeIdModeIndex", (sw && !skill.range_id.empty()) ? 1 : -1);
        SetRef(rt, sk, "_beginEffect", BuildStringArray(rt, skill.begin_effects));
        rt.SetField<bool>(sk, "_playSkillBeginAnim", skill.play_skill_begin_anim);
    }

    SetRef(rt, sk, "_extraAttackBlackboardModeIndices", rt.NewArray(int32_cls, 0));
    SetRef(rt, sk, "_extraRangeIdModeIndices", rt.NewArray(int32_cls, 0));

    if (!extra_abilities.empty()) {
        Object* ex_arr = rt.NewArray(ability_cls, extra_abilities.size());
        for (std::size_t i = 0; i < extra_abilities.size(); ++i) {
            rt.ArraySetValue(ex_arr, i, extra_abilities[i]);
        }
        SetRef(rt, sk, "_extraAbilities", ex_arr);
    } else {
        SetRef(rt, sk, "_extraAbilities", rt.NewArray(ability_cls, 0));
    }

    // 3. Attach optional official BasicSkill.Behaviour / AbilityStandard.Behaviour components
    if (HasAnyChannelingAnim(skill.channeling_anim)) {
        Object* tp = AddComponentByName(
            rt, go, "Torappu.Battle.Abilities.ThreePartChannelingAnimation, Assembly-CSharp");
        if (Object* def_box = rt.GetFieldValue(tp, "_default")) {
            auto* b_cls = rt.GetObjectClass(def_box);
            SetStr(rt, def_box, "beginAnim", skill.channeling_anim->begin_anim);
            SetStr(rt, def_box, "loopAnim", skill.channeling_anim->loop_anim);
            SetStr(rt, def_box, "endAnim", skill.channeling_anim->end_anim);
            rt.SetField(tp, "_default", rt.Unbox(def_box), rt.ValueSize(b_cls));
        }
        SafeSetField(rt, tp, "_playIdleAnimInTheEnd", skill.channeling_anim->play_idle_anim_in_the_end);
    }
    if (!during_buffs.empty()) {
        Object* bds = AddComponentByName(rt, go, "Torappu.Battle.Skills.BuffDuringSkill, Assembly-CSharp");
        SetRef(rt, bds, "_buffs", BuildBuffDataArray(rt, during_buffs));
    }
    if (!skill.after_buff_keys.empty()) {
        Object* bas = AddComponentByName(rt, go, "Torappu.Battle.Skills.BuffAfterSkill, Assembly-CSharp");
        SetRef(rt, bas, "_buffs", BuildBuffDataArray(rt, skill.after_buff_keys));
    }

    // 4. Activate child GOs, then activate root GO so BasicSkill.Awake() runs natively
    for (Object* child_go : child_gos) {
        SetGameObjectActive(rt, child_go, true);
    }
    SetGameObjectActive(rt, go, true);
    return sk;
}

}  // namespace ark::engine
