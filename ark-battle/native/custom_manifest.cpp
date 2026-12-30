#include "custom_manifest.h"

#include "json_helpers.h"
#include "native_util.h"

#include <nlohmann/json.hpp>

#include <charconv>
#include <stdexcept>

namespace ark::engine {
namespace {

using Json = nlohmann::json;
using namespace ark::json;

std::vector<BbPairDef> ParseBlackboardArray(const Json& obj, const char* key) {
    std::vector<BbPairDef> out;
    if (const auto it = obj.find(key); it != obj.end() && it->is_array()) {
        for (const auto& p : *it) {
            if (!p.is_object()) continue;
            BbPairDef bp{};
            bp.key = StrField(p, "key");
            bp.value = FloatField(p, "value", 0.0f);
            if (const auto sv = p.find("value_str"); sv != p.end() && sv->is_string()) {
                bp.value_str = sv->get<std::string>();
            }
            if (!bp.key.empty()) out.push_back(std::move(bp));
        }
    }
    return out;
}

TargetOptionsDef ParseTargetOptions(const Json& obj) {
    TargetOptionsDef to{};
    to.target_side = IntField(obj, "target_side", 2);
    to.target_motion = IntField(obj, "target_motion", 3);
    to.target_category = IntField(obj, "target_category", 1);
    to.enable_advanced_options = BoolField(obj, "enable_advanced_options", false);
    to.ignore_target_free = BoolField(obj, "ignore_target_free", false);
    to.ignore_ally_target_free = BoolField(obj, "ignore_ally_target_free", false);
    to.ignore_heal_free = BoolField(obj, "ignore_heal_free", false);
    to.ignore_motion_mode = BoolField(obj, "ignore_motion_mode", false);
    to.ignore_target_side = BoolField(obj, "ignore_target_side", false);
    to.exclude_some_abnormal_flags = BoolField(obj, "exclude_some_abnormal_flags", false);
    to.contain_some_abnormal_flags = BoolField(obj, "contain_some_abnormal_flags", false);
    to.exclude_abnormal_flag = IntField(obj, "exclude_abnormal_flag", 0);
    to.contain_abnormal_flag = IntField(obj, "contain_abnormal_flag", 0);
    to.excluded_buff_keys = StrArrayField(obj, "excluded_buff_keys");
    to.purpose_mask = IntField(obj, "purpose_mask", 0);
    to.profession_mask = IntField(obj, "profession_mask", 0);
    to.check_unit_type = BoolField(obj, "check_unit_type", false);
    to.unit_type_mask = IntField(obj, "unit_type_mask", 0);
    to.only_ignore_some_of_target_free_case = BoolField(obj, "only_ignore_some_of_target_free_case", false);
    to.abnormal_flag = IntField(obj, "abnormal_flag", 0);
    to.abnormal_combo = IntField(obj, "abnormal_combo", 0);
    return to;
}

ActionNodeDef ParseActionNode(const Json& obj) {
    ActionNodeDef nd{};
    nd.node_type = StrField(obj, "node_type");
    if (nd.node_type.empty()) {
        throw std::runtime_error("ActionNode missing node_type");
    }
    if (const auto it = obj.find("fields"); it != obj.end() && it->is_array()) {
        for (const auto& f : *it) {
            if (!f.is_object()) continue;
            ActionNodeFieldDef fd{};
            fd.name = StrField(f, "name");
            const std::string kind = StrField(f, "kind", "int");
            if (kind == "bool") {
                fd.kind = ActionNodeFieldDef::Kind::Bool;
                fd.b = BoolField(f, "b", false);
            } else if (kind == "int") {
                fd.kind = ActionNodeFieldDef::Kind::Int;
                fd.i = Int64Field(f, "i", 0);
            } else if (kind == "float") {
                fd.kind = ActionNodeFieldDef::Kind::Float;
                fd.d = DoubleField(f, "d", 0.0);
            } else if (kind == "fp") {
                fd.kind = ActionNodeFieldDef::Kind::Fp;
                fd.d = DoubleField(f, "d", 0.0);
            } else if (kind == "string") {
                fd.kind = ActionNodeFieldDef::Kind::String;
                fd.s = StrField(f, "s");
            } else if (kind == "string_array") {
                fd.kind = ActionNodeFieldDef::Kind::StringArray;
                if (const auto sa = f.find("sa"); sa != f.end() && sa->is_array()) {
                    for (const auto& v : *sa) {
                        if (v.is_string()) fd.sa.push_back(v.get<std::string>());
                    }
                }
            } else if (kind == "int_array") {
                fd.kind = ActionNodeFieldDef::Kind::IntArray;
                if (const auto ia = f.find("ia"); ia != f.end() && ia->is_array()) {
                    for (const auto& v : *ia) {
                        if (v.is_number()) fd.ia.push_back(v.get<std::int64_t>());
                    }
                }
            } else if (kind == "buff_data") {
                fd.kind = ActionNodeFieldDef::Kind::BuffData;
                fd.buff_key = StrField(f, "buff_key");
            } else if (kind == "buff_data_array") {
                fd.kind = ActionNodeFieldDef::Kind::BuffDataArray;
                fd.buff_keys = StrArrayField(f, "buff_keys");
            } else if (kind == "target_options") {
                fd.kind = ActionNodeFieldDef::Kind::TargetOptions;
                if (const auto to = f.find("target_options"); to != f.end() && to->is_object()) {
                    fd.target_options = ParseTargetOptions(*to);
                }
            } else if (kind == "action_node") {
                fd.kind = ActionNodeFieldDef::Kind::ActionNode;
                if (const auto no = f.find("node"); no != f.end() && no->is_object()) {
                    fd.child_node = std::make_shared<ActionNodeDef>(ParseActionNode(*no));
                }
            } else if (kind == "action_node_array") {
                fd.kind = ActionNodeFieldDef::Kind::ActionNodeArray;
                if (const auto ns = f.find("nodes"); ns != f.end() && ns->is_array()) {
                    for (const auto& item : *ns) {
                        if (item.is_object()) {
                            fd.child_nodes.push_back(ParseActionNode(item));
                        }
                    }
                }
            } else {
                throw std::runtime_error("Unsupported ActionNode field kind: " + kind);
            }
            nd.fields.push_back(std::move(fd));
        }
    }
    return nd;
}

CustomBuffDef ParseBuff(const Json& obj) {
    CustomBuffDef b{};
    b.buff_key = StrField(obj, "buff_key");
    if (b.buff_key.empty()) throw std::runtime_error("CustomBuff missing buff_key");

    b.load_from_db = BoolField(obj, "load_from_db", false);
    b.is_durable_buff = BoolField(obj, "is_durable_buff", false);
    b.is_damage_missable = BoolField(obj, "is_damage_missable", false);
    b.is_silenceable = BoolField(obj, "is_silenceable", false);
    b.is_stunnable = BoolField(obj, "is_stunnable", false);
    b.is_freezable = BoolField(obj, "is_freezable", false);
    b.is_levitatable = BoolField(obj, "is_levitatable", false);
    b.is_ground_boundable = BoolField(obj, "is_ground_boundable", false);
    b.status_resistable = IntField(obj, "status_resistable", 2);
    b.template_key = StrField(obj, "template_key");
    b.effect_key = StrField(obj, "effect_key");
    b.disable_override = BoolField(obj, "disable_override", false);
    b.override_key = StrField(obj, "override_key");
    b.override_type = IntField(obj, "override_type", 2);
    b.max_stack_cnt = IntField(obj, "max_stack_cnt", 1);
    b.refresh_remaining_time_when_stack_max = BoolField(obj, "refresh_remaining_time_when_stack_max", false);
    b.clear_all_stack_cnt_when_time_up = BoolField(obj, "clear_all_stack_cnt_when_time_up", false);
    b.max_valid_stack_cnt = IntField(obj, "max_valid_stack_cnt", -1);
    b.independent_character_source = BoolField(obj, "independent_character_source", false);
    b.override_effect_key = StrField(obj, "override_effect_key");
    b.override_on_event_priority = BoolField(obj, "override_on_event_priority", false);
    b.on_event_priority = IntField(obj, "on_event_priority", 0);
    b.audio_signal = StrField(obj, "audio_signal");
    b.life_time_type = IntField(obj, "life_time_type", 2);
    b.take_snapshot_when_extend = BoolField(obj, "take_snapshot_when_extend", false);
    b.duration_key = StrField(obj, "duration_key");
    b.remaining_time_key = StrField(obj, "remaining_time_key");
    b.life_time = FloatField(obj, "life_time", 0.0f);
    b.trigger_life_type = IntField(obj, "trigger_life_type", -1);
    b.trigger_cnt = IntField(obj, "trigger_cnt", 0);
    b.trigger_interval = FloatField(obj, "trigger_interval", -1.0f);
    b.wait_first_trigger_interval = BoolField(obj, "wait_first_trigger_interval", false);
    b.first_trigger_interval = FloatField(obj, "first_trigger_interval", -1.0f);
    b.priority = IntField(obj, "priority", -1);
    b.priority_bb_keys = StrArrayField(obj, "priority_bb_keys");
    b.strip_blackboard_params_with_buff_key = BoolField(obj, "strip_blackboard_params_with_buff_key", false);
    b.enable_init_direction_from_source = BoolField(obj, "enable_init_direction_from_source", false);

    if (const auto it = obj.find("attr_modifiers"); it != obj.end() && it->is_array()) {
        for (const auto& m : *it) {
            if (!m.is_object()) continue;
            AttrModDef am{};
            am.attribute_type = IntField(m, "attribute_type", 0);
            am.formula_item = IntField(m, "formula_item", 0);
            am.value = FloatField(m, "value", 0.0f);
            am.load_from_blackboard = BoolField(m, "load_from_blackboard", false);
            am.fetch_base_value_from_source_entity = BoolField(m, "fetch_base_value_from_source_entity", false);
            b.attr_modifiers.push_back(am);
        }
    }
    b.abnormal_flags = Int32ArrayField(obj, "abnormal_flags");
    b.abnormal_immunes = Int32ArrayField(obj, "abnormal_immunes");
    b.abnormal_antis = Int32ArrayField(obj, "abnormal_antis");
    b.abnormal_combos = Int32ArrayField(obj, "abnormal_combos");
    b.abnormal_combo_immunes = Int32ArrayField(obj, "abnormal_combo_immunes");
    b.blackboard = ParseBlackboardArray(obj, "blackboard");

    if (const auto it = obj.find("events"); it != obj.end() && it->is_object()) {
        for (const auto& [k, list_val] : it->items()) {
            std::int32_t ev_int = 0;
            const auto res = std::from_chars(k.data(), k.data() + k.size(), ev_int);
            if (res.ec != std::errc{}) {
                throw std::runtime_error("Buff event key must be integer enum: " + k);
            }
            std::vector<ActionNodeDef> nodes;
            if (list_val.is_array()) {
                for (const auto& nd : list_val) {
                    if (nd.is_object()) nodes.push_back(ParseActionNode(nd));
                }
            }
            if (!nodes.empty()) b.events.emplace(ev_int, std::move(nodes));
        }
    }
    return b;
}

CustomTalentDef ParseTalent(const Json& obj) {
    CustomTalentDef t{};
    t.id = StrField(obj, "id");
    t.name = StrField(obj, "name");
    t.description = StrField(obj, "description");
    t.range_id = StrField(obj, "range_id");
    t.token_key = StrField(obj, "token_key");
    t.buff_keys = StrArrayField(obj, "buff_keys");
    return t;
}

CustomAuraDef ParseAura(const Json& obj) {
    CustomAuraDef a{};
    a.id = StrField(obj, "id");
    a.active_when = StrField(obj, "active_when", "always");
    a.range_mode = StrField(obj, "range_mode", "attack_range");
    a.range_id = StrField(obj, "range_id");
    a.ability_class = StrField(obj, "ability_class");
    if (const auto it = obj.find("use_owner_attack_range"); it != obj.end() && it->is_boolean()) {
        a.use_owner_attack_range = it->get<bool>();
    }
    a.target_side = IntField(obj, "target_side", 1);
    a.target_motion = IntField(obj, "target_motion", 3);
    a.target_category = IntField(obj, "target_category", 1);
    a.self_option = IntField(obj, "self_option", 1);
    a.remove_when_target_leave = BoolField(obj, "remove_when_target_leave", true);
    a.remove_when_detached = BoolField(obj, "remove_when_detached", true);
    a.listen_unit_reborn_event = BoolField(obj, "listen_unit_reborn_event", true);
    if (const auto it = obj.find("force_tick"); it != obj.end() && it->is_boolean()) {
        a.force_tick = it->get<bool>();
    }
    a.interval = FloatField(obj, "interval", 0.0f);
    if (const auto it = obj.find("target_options"); it != obj.end() && it->is_object()) {
        a.target_options = ParseTargetOptions(*it);
    }
    a.buff_keys = StrArrayField(obj, "buff_keys");
    a.passive_buff_keys = StrArrayField(obj, "passive_buff_keys");
    a.effects = StrArrayField(obj, "effects");
    return a;
}

CustomProjectileAuraDef ParseProjectileAura(const Json& obj) {
    CustomProjectileAuraDef pa{};
    pa.id = StrField(obj, "id");
    pa.active_when = StrField(obj, "active_when", "always");
    pa.radius = FloatField(obj, "radius", 0.0f);
    if (const auto it = obj.find("offset"); it != obj.end() && it->is_array() && it->size() >= 3) {
        for (std::size_t i = 0; i < 3; ++i) {
            if ((*it)[i].is_number()) pa.offset[i] = static_cast<float>((*it)[i].get<double>());
        }
    }
    pa.range_id = StrField(obj, "range_id");
    pa.target_side = IntField(obj, "target_side", 2);
    pa.verify_projectile_type = BoolField(obj, "verify_projectile_type", false);
    pa.projectile_type = IntField(obj, "projectile_type", 0);
    pa.graphic_exclude = BoolField(obj, "graphic_exclude", false);
    pa.projectile_keys = StrArrayField(obj, "projectile_keys");
    pa.only_source_is_me = BoolField(obj, "only_source_is_me", false);
    pa.effects = StrArrayField(obj, "effects");
    if (const auto it = obj.find("move_scale"); it != obj.end() && it->is_number()) {
        pa.move_scale = static_cast<float>(it->get<double>());
    }
    pa.attract_to_owner = BoolField(obj, "attract_to_owner", false);
    pa.eliminate_on_exit = BoolField(obj, "eliminate_on_exit", false);
    pa.keep_alive_if_trace_target = BoolField(obj, "keep_alive_if_trace_target", false);
    pa.prob_eliminate = BoolField(obj, "prob_eliminate", false);
    pa.eliminate_on_enter = BoolField(obj, "eliminate_on_enter", true);
    pa.effect_on_eliminate_pos = StrField(obj, "effect_on_eliminate_pos");
    pa.audio_signal_when_eliminate = StrField(obj, "audio_signal_when_eliminate");
    return pa;
}

ReplacementAttackDef ParseReplacementAttack(const Json& obj) {
    ReplacementAttackDef ra{};
    ra.ability_class = StrField(obj, "ability_class", "MeleeAttack");
    ra.damage_type = IntField(obj, "damage_type", 1);
    ra.atk_scale = FloatField(obj, "atk_scale", 1.0f);
    ra.element_damage_type = IntField(obj, "element_damage_type", 0);
    ra.ep_damage_ratio = FloatField(obj, "ep_damage_ratio", 0.0f);
    ra.additional_times = IntField(obj, "additional_times", 0);
    ra.trigger_delta = FloatField(obj, "trigger_delta", 0.1f);
    ra.split_damage = BoolField(obj, "split_damage", false);
    ra.projectile_key = StrField(obj, "projectile_key");
    ra.anim_key = StrField(obj, "anim_key", "Attack");
    ra.active_buff_keys = StrArrayField(obj, "active_buff_keys");
    return ra;
}

AttackProfileDef ParseAttackProfile(const Json& obj) {
    AttackProfileDef p{};
    p.enabled = BoolField(obj, "enabled", true);
    p.ability_class = StrField(obj, "ability_class");
    p.range_id = StrField(obj, "range_id");
    p.range_radius = FloatField(obj, "range_radius", -1.0f);
    p.max_targets = IntField(obj, "max_targets", 0);
    p.max_targets_by_block = BoolField(obj, "max_targets_by_block", false);
    if (const auto ltn = obj.find("limit_target_num"); ltn != obj.end() && ltn->is_boolean()) {
        p.limit_target_num = ltn->get<bool>();
    }
    if (const auto ubs = obj.find("use_blocked_selector"); ubs != obj.end() && ubs->is_boolean()) {
        p.use_blocked_selector = ubs->get<bool>();
    }
    if (const auto kt = obj.find("keep_target"); kt != obj.end() && kt->is_boolean()) {
        p.keep_target = kt->get<bool>();
    }
    p.target_motion = IntField(obj, "target_motion", 0);
    p.target_side = IntField(obj, "target_side", 0);
    p.target_priority = IntField(obj, "target_priority", -1);
    if (const auto ic = obj.find("ignore_camouflage"); ic != obj.end() && ic->is_boolean()) {
        p.ignore_camouflage = ic->get<bool>();
    }
    if (const auto to = obj.find("target_options"); to != obj.end() && to->is_object()) {
        p.target_options = ParseTargetOptions(*to);
    }
    p.damage_type = IntField(obj, "damage_type", 0);
    p.atk_scale = FloatField(obj, "atk_scale", 0.0f);
    p.atk_scale_key = StrField(obj, "atk_scale_key");
    p.projectile_key = StrField(obj, "projectile_key");
    if (const auto ak = obj.find("anim_key"); ak != obj.end() && ak->is_string()) {
        p.anim_key = ak->get<std::string>();
    }
    if (const auto wf = obj.find("wait_for_attack_event"); wf != obj.end() && wf->is_boolean()) {
        p.wait_for_attack_event = wf->get<bool>();
    }
    if (const auto hn = obj.find("has_no_action_node"); hn != obj.end() && hn->is_boolean()) {
        p.has_no_action_node = hn->get<bool>();
    }
    p.reset_attack_cd = BoolField(obj, "reset_attack_cd", false);
    p.disable_combat_attack = BoolField(obj, "disable_combat_attack", false);
    if (const auto ca = obj.find("combat_attack"); ca != obj.end() && ca->is_object()) {
        p.combat_attack = std::make_shared<AttackProfileDef>(ParseAttackProfile(*ca));
    }
    return p;
}

std::vector<SkinAnimationDef> ParseSkinAnimations(const Json& obj) {
    std::vector<SkinAnimationDef> out;
    const auto it = obj.find("skin_animations");
    if (it == obj.end() || !it->is_array()) return out;
    for (const auto& item : *it) {
        if (!item.is_object()) continue;
        SkinAnimationDef d{};
        d.anim_key = StrField(item, "anim_key");
        d.anim_name = StrField(item, "anim_name");
        d.loop = BoolField(item, "loop", false);
        d.speed = FloatField(item, "speed", 1.0f);
        d.ignore_missing = BoolField(item, "ignore_missing", false);
        if (!d.anim_key.empty() && !d.anim_name.empty()) {
            out.push_back(std::move(d));
        }
    }
    return out;
}

std::vector<SkinMixSettingDef> ParseSkinMixSettings(const Json& obj) {
    std::vector<SkinMixSettingDef> out;
    const auto it = obj.find("skin_mix_settings");
    if (it == obj.end() || !it->is_array()) return out;
    for (const auto& item : *it) {
        if (!item.is_object()) continue;
        SkinMixSettingDef d{};
        d.source_anim_name = StrField(item, "source_anim_name");
        d.target_anim_name = StrField(item, "target_anim_name");
        d.mix_anim_name = StrField(item, "mix_anim_name");
        d.illegal_source_anim_name = StrField(item, "illegal_source_anim_name");
        d.illegal_target_anim_name = StrField(item, "illegal_target_anim_name");
        d.accept_all_source = BoolField(item, "accept_all_source", false);
        if (!d.target_anim_name.empty() && !d.mix_anim_name.empty() &&
            (!d.source_anim_name.empty() || d.accept_all_source)) {
            out.push_back(std::move(d));
        }
    }
    return out;
}

ChannelingAnimDef ParseChannelingAnim(const Json& obj) {
    ChannelingAnimDef d{};
    d.begin_anim = StrField(obj, "begin_anim");
    d.loop_anim = StrField(obj, "loop_anim");
    d.end_anim = StrField(obj, "end_anim");
    d.play_idle_anim_in_the_end = BoolField(obj, "play_idle_anim_in_the_end", false);
    return d;
}

AnimatorHookerDef ParseAnimatorHooker(const Json& obj) {
    AnimatorHookerDef d{};
    d.exclude_anim_keys = StrArrayField(obj, "exclude_anim_keys");
    if (const auto it = obj.find("replace_anim_pairs"); it != obj.end() && it->is_array()) {
        for (const auto& rp : *it) {
            if (!rp.is_object()) continue;
            ReplaceAnimPairDef p{};
            p.from_anim_key = StrField(rp, "from_anim_key");
            p.to_anim_key = StrField(rp, "to_anim_key");
            if (!p.from_anim_key.empty() && !p.to_anim_key.empty()) {
                d.replace_anim_pairs.push_back(std::move(p));
            }
        }
    }
    return d;
}

std::string ResolveRelativeFilePath(const std::filesystem::path& base_dir,
                                    const std::string& raw_path) {
    if (raw_path.empty() || base_dir.empty()) return raw_path;
    std::filesystem::path p = util::PathFromUtf8(raw_path);
    if (p.is_relative()) {
        p = (base_dir / p).lexically_normal();
    }
    return util::PathToUtf8(p);
}

CustomSkillDef ParseSkill(const Json& sk, const std::filesystem::path& base_dir,
                          std::int32_t default_slot = 1) {
    CustomSkillDef s{};
    s.slot = IntField(sk, "slot", default_slot);
    s.id = StrField(sk, "id");
    s.name = StrField(sk, "name");
    s.description = StrField(sk, "description");
    s.icon_id = StrField(sk, "icon_id");
    s.icon_file = ResolveRelativeFilePath(base_dir, StrField(sk, "icon_file"));
    s.override_token_key = StrField(sk, "override_token_key");
    s.skill_class = StrField(sk, "skill_class", "CastSkill");
    s.sp_type = IntField(sk, "sp_type", 1);
    s.sp_cost = IntField(sk, "sp_cost", 30);
    s.init_sp = IntField(sk, "init_sp", 0);
    s.max_charge = IntField(sk, "max_charge", 1);
    s.sp_increment = FloatField(sk, "sp_increment", 1.0f);
    const std::int32_t default_skill_type = (s.skill_class == "PassiveSkill") ? 0 : 1;
    s.skill_type = IntField(sk, "skill_type", default_skill_type);  // PASSIVE = 0, MANUAL = 1
    s.duration_type = IntField(sk, "duration_type", 0);
    s.ammo_count = IntField(sk, "ammo_count", 0);
    const bool is_ammo =
        (s.ammo_count > 0 || s.duration_type == 1 || s.skill_class == "CastSkillWithLimitTimes");
    s.duration = FloatField(sk, "duration", is_ammo ? -1.0f : 20.0f);
    s.can_discard_remaining = BoolField(sk, "can_discard_remaining", true);
    s.check_buff_early_finish = BoolField(sk, "check_buff_early_finish", false);
    s.allow_no_target = BoolField(sk, "allow_no_target", true);
    s.is_overload_skill = BoolField(sk, "is_overload_skill", false);
    s.play_skill_begin_anim = BoolField(sk, "play_skill_begin_anim", false);
    s.switch_to_state = BoolField(sk, "switch_to_state", false);
    s.check_finished_buff_when_stop_affect = BoolField(sk, "check_finished_buff_when_stop_affect", false);
    s.recover_sp_if_target_dead = BoolField(sk, "recover_sp_if_target_dead", true);
    s.cancel_if_search_target_failed = BoolField(sk, "cancel_if_search_target_failed", false);
    s.restart_fsm_on_end = BoolField(sk, "restart_fsm_on_end", false);
    s.skill_level = IntField(sk, "skill_level", 0);
    s.range_id = StrField(sk, "range_id");
    s.buff_keys = StrArrayField(sk, "buff_keys");
    s.passive_buff_keys = StrArrayField(sk, "passive_buff_keys");
    s.during_buff_keys = StrArrayField(sk, "during_buff_keys");
    s.after_buff_keys = StrArrayField(sk, "after_buff_keys");
    s.discard_buff_keys = StrArrayField(sk, "discard_buff_keys");
    s.begin_effects = StrArrayField(sk, "begin_effects");
    s.blackboard = ParseBlackboardArray(sk, "blackboard");
    if (const auto it = sk.find("auras"); it != sk.end() && it->is_array()) {
        for (const auto& a : *it) {
            if (a.is_object()) {
                auto aura = ParseAura(a);
                if (!aura.buff_keys.empty() || !aura.passive_buff_keys.empty() || !aura.effects.empty()) {
                    s.auras.push_back(std::move(aura));
                }
            }
        }
    }
    if (const auto it = sk.find("projectile_auras"); it != sk.end() && it->is_array()) {
        for (const auto& pa : *it) {
            if (pa.is_object()) {
                s.projectile_auras.push_back(ParseProjectileAura(pa));
            }
        }
    }
    if (const auto it = sk.find("replacement_attack"); it != sk.end() && it->is_object()) {
        s.replacement_attack = ParseReplacementAttack(*it);
    }
    if (const auto it = sk.find("attack_override"); it != sk.end() && it->is_object()) {
        s.attack_override = ParseAttackProfile(*it);
    }
    if (const auto it = sk.find("channeling_anim"); it != sk.end() && it->is_object()) {
        auto ca = ParseChannelingAnim(*it);
        if (!ca.begin_anim.empty() || !ca.loop_anim.empty() || !ca.end_anim.empty()) {
            s.channeling_anim = std::move(ca);
        }
    }
    if (const auto it = sk.find("animator_hooker"); it != sk.end() && it->is_object()) {
        auto ah = ParseAnimatorHooker(*it);
        if (!ah.exclude_anim_keys.empty() || !ah.replace_anim_pairs.empty()) {
            s.animator_hooker = std::move(ah);
        }
    }
    return s;
}

std::optional<ExternalSpineDef> ParseExternalSpine(const Json& parent,
                                                   const std::filesystem::path& base_dir) {
    const auto it = parent.find("external_spine");
    if (it == parent.end() || !it->is_object()) return std::nullopt;
    const auto& es = *it;
    ExternalSpineDef def{};
    def.skeleton_file = ResolveRelativeFilePath(base_dir, StrField(es, "skeleton_file"));
    def.atlas_file = ResolveRelativeFilePath(base_dir, StrField(es, "atlas_file"));
    for (const auto& tex : StrArrayField(es, "textures")) {
        if (!tex.empty()) def.textures.push_back(ResolveRelativeFilePath(base_dir, tex));
    }
    def.scale = FloatField(es, "scale", 0.01f);
    def.graphic_scale = FloatField(es, "graphic_scale", 0.27f);
    def.graphic_offset = Vec3Field(es, "graphic_offset", {0.0f, -0.20f, -0.06f});
    def.default_face = IntField(es, "default_face", 1);
    def.muzzle_pos = Vec3Field(es, "muzzle_pos", {0.0f, 1.5f, 0.0f});
    def.hit_pos = Vec3Field(es, "hit_pos", {0.0f, 1.3f, 0.0f});
    def.head_pos = Vec3Field(es, "head_pos", {0.0f, 3.0f, -0.2f});
    def.straight_alpha = BoolField(es, "straight_alpha", false);
    def.initial_skin = StrField(es, "initial_skin");
    if (const auto ait = es.find("animations"); ait != es.end() && ait->is_array()) {
        for (const auto& a : *ait) {
            if (!a.is_object()) continue;
            SkinAnimationDef sad{};
            sad.anim_key = StrField(a, "anim_key");
            sad.anim_name = StrField(a, "anim_name");
            sad.loop = BoolField(a, "loop", false);
            sad.speed = FloatField(a, "speed", 1.0f);
            sad.ignore_missing = BoolField(a, "ignore_missing", false);
            if (!sad.anim_key.empty() && !sad.anim_name.empty()) {
                def.animations.push_back(std::move(sad));
            }
        }
    }
    if (const auto mit = es.find("mix_settings"); mit != es.end() && mit->is_array()) {
        for (const auto& m : *mit) {
            if (!m.is_object()) continue;
            SkinMixSettingDef smd{};
            smd.source_anim_name = StrField(m, "source_anim_name");
            smd.target_anim_name = StrField(m, "target_anim_name");
            smd.mix_anim_name = StrField(m, "mix_anim_name");
            smd.illegal_source_anim_name = StrField(m, "illegal_source_anim_name");
            smd.illegal_target_anim_name = StrField(m, "illegal_target_anim_name");
            smd.accept_all_source = BoolField(m, "accept_all_source", false);
            if (!smd.target_anim_name.empty() && !smd.mix_anim_name.empty()) {
                def.mix_settings.push_back(std::move(smd));
            }
        }
    }
    if (def.Empty()) return std::nullopt;
    return def;
}

CustomOperatorDef ParseOperator(const Json& obj, const std::filesystem::path& base_dir) {
    CustomOperatorDef op{};
    op.id = StrField(obj, "id");
    if (op.id.empty()) throw std::runtime_error("CustomOperator missing id");
    op.name = StrField(obj, "name", op.id);
    op.description = StrField(obj, "description");
    op.trait_description = StrField(obj, "trait_description");
    op.base_operator = StrField(obj, "base_operator");
    op.skin_id = StrField(obj, "skin_id");
    op.avatar_file = ResolveRelativeFilePath(base_dir, StrField(obj, "avatar_file"));
    op.portrait_file = ResolveRelativeFilePath(base_dir, StrField(obj, "portrait_file"));
    op.external_spine = ParseExternalSpine(obj, base_dir);
    op.skin_animations = ParseSkinAnimations(obj);
    op.skin_mix_settings = ParseSkinMixSettings(obj);
    op.sub_profession_id = StrField(obj, "sub_profession_id");
    op.rarity = IntField(obj, "rarity", 6);
    op.profession = IntField(obj, "profession", 0);
    op.position = IntField(obj, "position", 1);
    op.base_range_id = StrField(obj, "base_range_id");
    op.token_key = StrField(obj, "token_key");
    op.occupy_deploy_cnt = BoolField(obj, "occupy_deploy_cnt", true);
    op.need_specify_direction = BoolField(obj, "need_specify_direction", true);
    op.exclude_occupied_by_walk_enemy = BoolField(obj, "exclude_occupied_by_walk_enemy", false);
    op.withdraw_cost_recover_ratio = FloatField(obj, "withdraw_cost_recover_ratio", 0.5f);
    op.max_withdraw_cost_ratio_of_raw_cost = FloatField(obj, "max_withdraw_cost_ratio_of_raw_cost", 1.0f);
    op.motion_mode = IntField(obj, "motion_mode", 0);
    op.block_mode = IntField(obj, "block_mode", 0);

    if (const auto it = obj.find("stats"); it != obj.end() && it->is_object()) {
        const auto& st = *it;
        op.max_hp = IntField(st, "max_hp", 2000);
        op.atk = IntField(st, "atk", 500);
        op.def = IntField(st, "def", 500);
        op.magic_resistance = FloatField(st, "magic_resistance", 0.0f);
        op.cost = IntField(st, "cost", 18);
        op.block_cnt = IntField(st, "block_cnt", 2);
        op.base_attack_time = FloatField(st, "base_attack_time", 1.2f);
        op.attack_speed = FloatField(st, "attack_speed", 100.0f);
        op.respawn_time = IntField(st, "respawn_time", 70);
        op.hp_recovery_per_sec = FloatField(st, "hp_recovery_per_sec", 0.0f);
        op.sp_recovery_per_sec = FloatField(st, "sp_recovery_per_sec", 1.0f);
        op.taunt_level = IntField(st, "taunt_level", 0);
        op.max_deploy_count = IntField(st, "max_deploy_count", 1);
        op.stun_immune = BoolField(st, "stun_immune", false);
        op.silence_immune = BoolField(st, "silence_immune", false);
        op.sleep_immune = BoolField(st, "sleep_immune", false);
        op.frozen_immune = BoolField(st, "frozen_immune", false);
        op.levitate_immune = BoolField(st, "levitate_immune", false);
    }
    if (const auto it = obj.find("talents"); it != obj.end() && it->is_array()) {
        for (const auto& t : *it) {
            if (t.is_object()) op.talents.push_back(ParseTalent(t));
        }
    }
    op.selected_skill_slot = IntField(obj, "selected_skill_slot", 1);
    if (const auto it = obj.find("skills"); it != obj.end() && it->is_array()) {
        std::int32_t next_slot = 1;
        for (const auto& sk_item : *it) {
            if (sk_item.is_object()) {
                op.skills.push_back(ParseSkill(sk_item, base_dir, next_slot));
            }
            ++next_slot;
        }
    }
    op.on_born_buff_keys = StrArrayField(obj, "on_born_buff_keys");
    if (const auto it = obj.find("base_attack"); it != obj.end() && it->is_object()) {
        op.base_attack = ParseAttackProfile(*it);
    }
    if (const auto it = obj.find("auras"); it != obj.end() && it->is_array()) {
        for (const auto& a : *it) {
            if (a.is_object()) {
                auto aura = ParseAura(a);
                if (!aura.buff_keys.empty() || !aura.passive_buff_keys.empty() || !aura.effects.empty()) {
                    op.auras.push_back(std::move(aura));
                }
            }
        }
    }
    if (const auto it = obj.find("projectile_auras"); it != obj.end() && it->is_array()) {
        for (const auto& pa : *it) {
            if (pa.is_object()) {
                op.projectile_auras.push_back(ParseProjectileAura(pa));
            }
        }
    }
    return op;
}

CustomTokenDef ParseToken(const Json& obj, const std::filesystem::path& base_dir,
                          bool default_is_trap = false) {
    CustomTokenDef t{};
    t.id = StrField(obj, "id");
    if (t.id.empty()) throw std::runtime_error("CustomToken/Trap missing id");
    t.name = StrField(obj, "name", t.id);
    t.description = StrField(obj, "description");
    t.trait_description = StrField(obj, "trait_description");
    t.base_token = StrField(obj, "base_token");
    t.skin_id = StrField(obj, "skin_id");
    t.avatar_file = ResolveRelativeFilePath(base_dir, StrField(obj, "avatar_file"));
    t.portrait_file = ResolveRelativeFilePath(base_dir, StrField(obj, "portrait_file"));
    t.external_spine = ParseExternalSpine(obj, base_dir);
    t.skin_animations = ParseSkinAnimations(obj);
    t.skin_mix_settings = ParseSkinMixSettings(obj);
    t.is_trap = BoolField(obj, "is_trap", default_is_trap);
    t.hidden = BoolField(obj, "hidden", false);
    t.token_or_host_key = StrField(obj, "token_or_host_key");
    t.initial_cnt = IntField(obj, "initial_cnt", 1);
    t.profession = IntField(obj, "profession", 128);
    t.root_class = StrField(obj, "root_class", "Token");
    if (t.root_class.empty()) t.root_class = "Token";
    t.position = IntField(obj, "position", 3);
    t.base_range_id = StrField(obj, "base_range_id");

    t.recharge_only_once = BoolField(obj, "recharge_only_once", true);
    t.is_infinity = BoolField(obj, "is_infinity", false);
    t.withdrawable = BoolField(obj, "withdrawable", true);
    t.side_type = IntField(obj, "side_type", 1);
    t.hit_range_id = StrField(obj, "hit_range_id");
    t.entity_category = IntField(obj, "entity_category", 1);
    if (const auto it = obj.find("occupy_deploy_cnt"); it != obj.end() && it->is_boolean()) {
        t.occupy_deploy_cnt = it->get<bool>();
    }
    if (const auto it = obj.find("exclude_occupied_by_walk_enemy"); it != obj.end() && it->is_boolean()) {
        t.exclude_occupied_by_walk_enemy = it->get<bool>();
    }
    if (const auto it = obj.find("need_specify_direction"); it != obj.end() && it->is_boolean()) {
        t.need_specify_direction = it->get<bool>();
    }
    if (const auto it = obj.find("limit_by_host_attack_range"); it != obj.end() && it->is_boolean()) {
        t.limit_by_host_attack_range = it->get<bool>();
    }
    t.card_policy = IntField(obj, "card_policy", -1);
    const bool has_top_max_deploy = obj.contains("max_deploy_cnt") && obj["max_deploy_cnt"].is_number();
    const bool has_top_max_stack = obj.contains("max_deck_stack_cnt") && obj["max_deck_stack_cnt"].is_number();
    t.max_deploy_cnt = IntField(obj, "max_deploy_cnt", 1);
    t.max_deck_stack_cnt = IntField(obj, "max_deck_stack_cnt", 1);

    if (const auto it = obj.find("stats"); it != obj.end() && it->is_object()) {
        const auto& st = *it;
        t.max_hp = IntField(st, "max_hp", 2000);
        t.atk = IntField(st, "atk", 0);
        t.def = IntField(st, "def", 200);
        t.magic_resistance = FloatField(st, "magic_resistance", 10.0f);
        t.cost = IntField(st, "cost", 6);
        t.block_cnt = IntField(st, "block_cnt", 0);
        t.base_attack_time = FloatField(st, "base_attack_time", 1.5f);
        t.attack_speed = FloatField(st, "attack_speed", 100.0f);
        t.respawn_time = IntField(st, "respawn_time", 15);
        t.hp_recovery_per_sec = FloatField(st, "hp_recovery_per_sec", 0.0f);
        t.sp_recovery_per_sec = FloatField(st, "sp_recovery_per_sec", 1.0f);
        if (!has_top_max_deploy && st.contains("max_deploy_cnt") && st["max_deploy_cnt"].is_number()) {
            t.max_deploy_cnt = IntField(st, "max_deploy_cnt", 1);
        }
        if (!has_top_max_stack && st.contains("max_deck_stack_cnt") && st["max_deck_stack_cnt"].is_number()) {
            t.max_deck_stack_cnt = IntField(st, "max_deck_stack_cnt", 1);
        }
    }
    if (const auto it = obj.find("talents"); it != obj.end() && it->is_array()) {
        for (const auto& td : *it) {
            if (td.is_object()) t.talents.push_back(ParseTalent(td));
        }
    }
    if (const auto it = obj.find("skill"); it != obj.end() && it->is_object()) {
        t.skill = ParseSkill(*it, base_dir);
    }
    t.on_born_buff_keys = StrArrayField(obj, "on_born_buff_keys");
    if (const auto it = obj.find("base_attack"); it != obj.end() && it->is_object()) {
        t.base_attack = ParseAttackProfile(*it);
    }
    if (const auto it = obj.find("auras"); it != obj.end() && it->is_array()) {
        for (const auto& a : *it) {
            if (a.is_object()) {
                auto aura = ParseAura(a);
                if (!aura.buff_keys.empty() || !aura.passive_buff_keys.empty() || !aura.effects.empty()) {
                    t.auras.push_back(std::move(aura));
                }
            }
        }
    }
    if (const auto it = obj.find("projectile_auras"); it != obj.end() && it->is_array()) {
        for (const auto& pa : *it) {
            if (pa.is_object()) {
                t.projectile_auras.push_back(ParseProjectileAura(pa));
            }
        }
    }
    return t;
}

CustomEnemySkillDef ParseEnemySkill(const Json& obj) {
    CustomEnemySkillDef s{};
    s.key = StrField(obj, "key");
    if (s.key.empty()) s.key = StrField(obj, "prefab_key");
    s.priority = IntField(obj, "priority", 0);
    s.cooldown = FloatField(obj, "cooldown", 0.0f);
    s.init_cooldown = FloatField(obj, "init_cooldown", 0.0f);
    s.sp_cost = IntField(obj, "sp_cost", 0);
    s.family_mask = IntField(obj, "family_mask", 3);
    s.trigger_mode = StrField(obj, "trigger_mode", "never");
    s.max_trigger_time = IntField(obj, "max_trigger_time", -1);
    s.check_parent_active = BoolField(obj, "check_parent_active", false);
    s.reset_main_ability_cd_when_cast_end = BoolField(obj, "reset_main_ability_cd_when_cast_end", true);
    s.reset_cd_wait_first_period = BoolField(obj, "reset_cd_wait_first_period", true);
    s.ignore_silence = BoolField(obj, "ignore_silence", true);
    s.immune_stun_when_affecting = BoolField(obj, "immune_stun_when_affecting", true);
    s.add_enemy_id_to_signal_id = BoolField(obj, "add_enemy_id_to_signal_id", true);
    s.ability_class = StrField(obj, "ability_class", "EmptyAnimatedAbility");
    s.time_mode = IntField(obj, "time_mode", 1);
    s.anim_key = StrField(obj, "anim_key");
    s.end_anim_key = StrField(obj, "end_anim_key", "Idle");
    s.wait_for_attack_event = BoolField(obj, "wait_for_attack_event", true);
    s.allow_no_target = BoolField(obj, "allow_no_target", true);
    s.always_include_target = BoolField(obj, "always_include_target", true);
    s.select_target_source = IntField(obj, "select_target_source", 1);
    s.select_target_timing = IntField(obj, "select_target_timing", 0);
    s.face_to_target = BoolField(obj, "face_to_target", true);
    s.ignore_palsy_interrupt = BoolField(obj, "ignore_palsy_interrupt", true);
    s.affected_by_slow_down = BoolField(obj, "affected_by_slow_down", true);
    s.pre_delay = FloatField(obj, "pre_delay", 0.0f);
    s.escape_time = FloatField(obj, "escape_time", 0.0f);
    s.max_anim_scale = FloatField(obj, "max_anim_scale", -1.0f);
    s.active_buff_keys = StrArrayField(obj, "active_buff_keys");
    s.blackboard = ParseBlackboardArray(obj, "blackboard");
    if (const auto it = obj.find("event_actions"); it != obj.end() && it->is_array()) {
        for (const auto& ea : *it) {
            if (!ea.is_object()) continue;
            EnemySkillEventActionDef def{};
            def.event = IntField(ea, "event", 4);
            def.only_run_once = BoolField(ea, "only_run_once", false);
            if (const auto na = ea.find("actions"); na != ea.end() && na->is_array()) {
                for (const auto& nd : *na) {
                    if (nd.is_object()) def.actions.push_back(ParseActionNode(nd));
                }
            }
            if (!def.actions.empty()) {
                s.event_actions.push_back(std::move(def));
            }
        }
    }
    return s;
}

CustomEnemyDef ParseEnemy(const Json& obj, const std::filesystem::path& base_dir) {
    CustomEnemyDef e{};
    e.id = StrField(obj, "id");
    if (e.id.empty()) throw std::runtime_error("CustomEnemy missing id");
    e.name = StrField(obj, "name", e.id);
    e.description = StrField(obj, "description");
    e.appellation = StrField(obj, "appellation");
    e.base_enemy = StrField(obj, "base_enemy");
    e.icon_file = ResolveRelativeFilePath(base_dir, StrField(obj, "icon_file"));
    e.external_spine = ParseExternalSpine(obj, base_dir);
    if (const auto it = obj.find("base_attack"); it != obj.end() && it->is_object()) {
        e.base_attack = ParseAttackProfile(*it);
    }
    e.apply_way = IntField(obj, "apply_way", 1);
    e.motion = IntField(obj, "motion", 0);
    e.level_type = IntField(obj, "level_type", 2);
    e.range_radius = FloatField(obj, "range_radius", -1.0f);
    e.view_radius = FloatField(obj, "view_radius", -1.0f);

    e.side_type_index = IntField(obj, "side_type_index", 1);
    e.specific_block_mask = IntField(obj, "specific_block_mask", 0);
    e.can_not_exit = BoolField(obj, "can_not_exit", false);
    e.not_count_in_total = BoolField(obj, "not_count_in_total", false);
    e.mark_unharmful = BoolField(obj, "mark_unharmful", false);
    e.dont_log_in_stats = BoolField(obj, "dont_log_in_stats", false);
    e.life_point_reduce = IntField(obj, "life_point_reduce", 1);
    e.enemy_tags = StrArrayField(obj, "enemy_tags");

    if (const auto it = obj.find("stats"); it != obj.end() && it->is_object()) {
        const auto& st = *it;
        e.max_hp = IntField(st, "max_hp", 60000);
        e.atk = IntField(st, "atk", 900);
        e.def = IntField(st, "def", 650);
        e.magic_resistance = FloatField(st, "magic_resistance", 35.0f);
        e.move_speed = FloatField(st, "move_speed", 0.55f);
        e.attack_speed = FloatField(st, "attack_speed", 100.0f);
        e.base_attack_time = FloatField(st, "base_attack_time", 2.4f);
        e.block_cnt = IntField(st, "block_cnt", 0);
        e.mass_level = IntField(st, "mass_level", 6);
        e.hp_recovery_per_sec = FloatField(st, "hp_recovery_per_sec", 0.0f);
        e.ep_damage_resistance = FloatField(st, "ep_damage_resistance", 0.0f);
        e.ep_resistance = FloatField(st, "ep_resistance", 0.0f);
        e.stun_immune = BoolField(st, "stun_immune", false);
        e.silence_immune = BoolField(st, "silence_immune", false);
        e.sleep_immune = BoolField(st, "sleep_immune", false);
        e.frozen_immune = BoolField(st, "frozen_immune", false);
        e.levitate_immune = BoolField(st, "levitate_immune", false);
    }
    e.on_born_buff_keys = StrArrayField(obj, "on_born_buff_keys");
    e.talent_blackboard = ParseBlackboardArray(obj, "talent_blackboard");
    if (e.talent_blackboard.empty()) {
        e.talent_blackboard = ParseBlackboardArray(obj, "blackboard");
    }
    if (const auto it = obj.find("projectile_auras"); it != obj.end() && it->is_array()) {
        for (const auto& pa : *it) {
            if (pa.is_object()) {
                e.projectile_auras.push_back(ParseProjectileAura(pa));
            }
        }
    }
    if (const auto it = obj.find("skills"); it != obj.end() && it->is_array()) {
        for (const auto& sk : *it) {
            if (sk.is_object()) {
                auto parsed = ParseEnemySkill(sk);
                if (!parsed.key.empty()) {
                    e.skills.push_back(std::move(parsed));
                }
            }
        }
    }
    return e;
}

}  // namespace

CustomManifest ParseCustomManifest(std::string_view json_text,
                                   const std::filesystem::path& base_dir) {
    const Json root = Json::parse(json_text.begin(), json_text.end());
    if (!root.is_object()) {
        throw std::runtime_error("CustomManifest root must be a JSON object");
    }
    const std::string schema = StrField(root, "schema");
    if (schema != "ark-custom-manifest-v2") {
        throw std::runtime_error("Unsupported custom manifest schema: '" + schema +
                                 "' (expected 'ark-custom-manifest-v2')");
    }

    CustomManifest m{};
    m.base_dir = base_dir;
    if (const auto it = root.find("ranges"); it != root.end() && it->is_array()) {
        for (const auto& r : *it) {
            if (!r.is_object()) continue;
            CustomRangeDef rd{};
            rd.id = StrField(r, "id");
            if (const auto gs = r.find("grids"); gs != r.end() && gs->is_array()) {
                for (const auto& g : *gs) {
                    if (g.is_array() && g.size() >= 2 && g[0].is_number() && g[1].is_number()) {
                        rd.grids.emplace_back(static_cast<std::int32_t>(g[0].get<std::int64_t>()),
                                              static_cast<std::int32_t>(g[1].get<std::int64_t>()));
                    }
                }
            }
            if (!rd.id.empty()) m.ranges.push_back(std::move(rd));
        }
    }
    if (const auto it = root.find("custom_elements"); it != root.end() && it->is_array()) {
        for (const auto& ce : *it) {
            if (!ce.is_object()) continue;
            CustomElementManifestDef def{};
            def.key = StrField(ce, "key");
            if (def.key.empty()) continue;
            def.char_break_duration = FloatField(ce, "char_break_duration", 10.0f);
            def.enemy_break_duration = FloatField(ce, "enemy_break_duration", 10.0f);
            def.char_break_buffs = StrArrayField(ce, "char_break_buffs");
            def.enemy_break_buffs = StrArrayField(ce, "enemy_break_buffs");
            def.max_ep_override = DoubleField(ce, "max_ep_override", 0.0);
            const double fallback_dmg = DoubleField(ce, "break_damage", 0.0);
            def.char_break_damage = ce.contains("char_break_damage")
                                        ? DoubleField(ce, "char_break_damage", fallback_dmg)
                                        : fallback_dmg;
            def.enemy_break_damage = ce.contains("enemy_break_damage")
                                         ? DoubleField(ce, "enemy_break_damage", fallback_dmg)
                                         : fallback_dmg;
            def.break_damage_type = IntField(ce, "break_damage_type", 5);
            def.healable = BoolField(ce, "healable", true);
            def.natural_recovery = BoolField(ce, "natural_recovery", true);
            def.respect_ep_resistance = BoolField(ce, "respect_ep_resistance", true);
            def.has_ui_color = TryColorField(ce, "ui_color", def.ui_color);
            def.has_ui_break_color = TryColorField(ce, "ui_break_color", def.ui_break_color);
            if (!def.has_ui_break_color && def.has_ui_color) {
                def.ui_break_color = def.ui_color;
                def.has_ui_break_color = true;
            }
            def.ui_icon_path = ResolveRelativeFilePath(base_dir, StrField(ce, "ui_icon_path"));
            m.custom_elements.push_back(std::move(def));
        }
    }
    if (const auto it = root.find("buffs"); it != root.end() && it->is_array()) {
        for (const auto& b : *it) {
            if (b.is_object()) m.buffs.push_back(ParseBuff(b));
        }
    }
    if (const auto it = root.find("operators"); it != root.end() && it->is_array()) {
        for (const auto& o : *it) {
            if (o.is_object()) m.operators.push_back(ParseOperator(o, base_dir));
        }
    }
    if (const auto it = root.find("tokens"); it != root.end() && it->is_array()) {
        for (const auto& t : *it) {
            if (t.is_object()) m.tokens.push_back(ParseToken(t, base_dir, false));
        }
    }
    if (const auto it = root.find("traps"); it != root.end() && it->is_array()) {
        for (const auto& t : *it) {
            if (t.is_object()) m.tokens.push_back(ParseToken(t, base_dir, true));
        }
    }
    if (const auto it = root.find("enemies"); it != root.end() && it->is_array()) {
        for (const auto& e : *it) {
            if (e.is_object()) m.enemies.push_back(ParseEnemy(e, base_dir));
        }
    }
    if (const auto it = root.find("scripts"); it != root.end() && it->is_array()) {
        for (const auto& s : *it) {
            if (!s.is_object()) continue;
            CustomScriptDef sd{};
            sd.id = StrField(s, "id", "script");
            sd.source = StrField(s, "source");
            if (!sd.source.empty()) m.scripts.push_back(std::move(sd));
        }
    }
    if (const auto it = root.find("external_assets"); it != root.end()) {
        if (it->is_object()) {
            for (const auto& [logical_path, val] : it->items()) {
                if (logical_path.empty()) continue;
                ExternalAssetDef def{};
                if (val.is_object()) {
                    def.bundle_path = ResolveRelativeFilePath(base_dir, StrField(val, "bundle_path"));
                    def.asset_name = StrField(val, "asset_name");
                } else if (val.is_string()) {
                    def.bundle_path = ResolveRelativeFilePath(base_dir, val.get<std::string>());
                }
                if (!def.bundle_path.empty()) {
                    m.external_assets.emplace(logical_path, std::move(def));
                }
            }
        } else if (it->is_array()) {
            for (const auto& item : *it) {
                if (!item.is_object()) continue;
                const std::string logical_path = StrField(item, "logical_path");
                ExternalAssetDef def{};
                def.bundle_path = ResolveRelativeFilePath(base_dir, StrField(item, "bundle_path"));
                def.asset_name = StrField(item, "asset_name");
                if (!logical_path.empty() && !def.bundle_path.empty()) {
                    m.external_assets.emplace(logical_path, std::move(def));
                }
            }
        }
    }
    if (const auto it = root.find("preload"); it != root.end() && it->is_object()) {
        m.preload.effects = StrArrayField(*it, "effects");
        m.preload.projectiles = StrArrayField(*it, "projectiles");
        m.preload.enemies = StrArrayField(*it, "enemies");
        m.preload.skins = StrArrayField(*it, "skins");
    }
    if (const auto it = root.find("stage_mechanics"); it != root.end() && it->is_object()) {
        const auto& sm = *it;
        if (const auto zs = sm.find("zones"); zs != sm.end() && zs->is_array()) {
            for (const auto& z : *zs) {
                if (!z.is_object()) continue;
                StageZoneDef zd{};
                zd.id = StrField(z, "id");
                if (zd.id.empty()) continue;
                zd.kind = StrField(z, "kind", "generic");
                zd.style = StrField(z, "style");
                zd.active = BoolField(z, "active", true);
                zd.radius = IntField(z, "radius", -1);
                zd.range_id = StrField(z, "range_id");
                if (const auto ct = z.find("center"); ct != z.end()) {
                    if (ct->is_array() && ct->size() >= 2 && (*ct)[0].is_number() && (*ct)[1].is_number()) {
                        zd.center = std::make_pair(static_cast<std::int32_t>((*ct)[0].get<std::int64_t>()),
                                                   static_cast<std::int32_t>((*ct)[1].get<std::int64_t>()));
                    } else if (ct->is_object()) {
                        zd.center = std::make_pair(IntField(*ct, "row", 0), IntField(*ct, "col", 0));
                    }
                }
                if (const auto ts = z.find("tiles"); ts != z.end() && ts->is_array()) {
                    for (const auto& g : *ts) {
                        if (g.is_array() && g.size() >= 2 && g[0].is_number() && g[1].is_number()) {
                            zd.tiles.emplace_back(static_cast<std::int32_t>(g[0].get<std::int64_t>()),
                                                  static_cast<std::int32_t>(g[1].get<std::int64_t>()));
                        } else if (g.is_object()) {
                            zd.tiles.emplace_back(IntField(g, "row", 0), IntField(g, "col", 0));
                        }
                    }
                }
                if (const auto os = z.find("offsets"); os != z.end() && os->is_array()) {
                    for (const auto& g : *os) {
                        if (g.is_array() && g.size() >= 2 && g[0].is_number() && g[1].is_number()) {
                            zd.offsets.emplace_back(static_cast<std::int32_t>(g[0].get<std::int64_t>()),
                                                    static_cast<std::int32_t>(g[1].get<std::int64_t>()));
                        }
                    }
                }
                zd.tags = StrArrayField(z, "tags");
                if (const auto pm = z.find("params"); pm != z.end() && pm->is_object()) {
                    zd.params = *pm;
                }
                if (const auto zbs = z.find("zone_buffs"); zbs != z.end() && zbs->is_array()) {
                    for (const auto& zb : *zbs) {
                        if (!zb.is_object()) continue;
                        StageZoneBuffDef bdef{};
                        bdef.buff_keys = StrArrayField(zb, "buff_keys");
                        bdef.target_side = IntField(zb, "target_side", 3);
                        bdef.target_motion = IntField(zb, "target_motion", 3);
                        bdef.include_tokens = BoolField(zb, "include_tokens", false);
                        bdef.include_traps = BoolField(zb, "include_traps", false);
                        bdef.source_uid = static_cast<std::uint32_t>(std::max<std::int64_t>(0, Int64Field(zb, "source_uid", 0)));
                        if (!bdef.buff_keys.empty()) zd.zone_buffs.push_back(std::move(bdef));
                    }
                }
                if (const auto tr = z.find("tile_rewrite"); tr != z.end() && tr->is_object()) {
                    StageTileRewriteDef trd{};
                    trd.enabled = BoolField(*tr, "enabled", true);
                    if (tr->contains("passable_mask") && (*tr)["passable_mask"].is_number()) {
                        trd.passable_mask = IntField(*tr, "passable_mask", 0);
                    }
                    if (tr->contains("buildable_type") && (*tr)["buildable_type"].is_number()) {
                        trd.buildable_type = IntField(*tr, "buildable_type", 0);
                    }
                    if (tr->contains("height_type") && (*tr)["height_type"].is_number()) {
                        trd.height_type = IntField(*tr, "height_type", 0);
                    }
                    if (tr->contains("advanced_build_mask") && (*tr)["advanced_build_mask"].is_number()) {
                        trd.advanced_build_mask = IntField(*tr, "advanced_build_mask", 0);
                    }
                    trd.update_routes = BoolField(*tr, "update_routes", true);
                    zd.tile_rewrite = trd;
                }
                m.stage_mechanics.zones.push_back(std::move(zd));
            }
        }
        if (const auto ls = sm.find("links"); ls != sm.end() && ls->is_array()) {
            for (const auto& l : *ls) {
                if (!l.is_object()) continue;
                StageLinkDef ld{};
                ld.id = StrField(l, "id");
                ld.from_zone = StrField(l, "from_zone");
                ld.to_zone = StrField(l, "to_zone");
                if (ld.from_zone.empty() || ld.to_zone.empty()) continue;
                if (ld.id.empty()) ld.id = ld.from_zone + "->" + ld.to_zone;
                ld.bidirectional = BoolField(l, "bidirectional", false);
                ld.kind = StrField(l, "kind", "generic");
                ld.style = StrField(l, "style");
                ld.delay_frames = IntField(l, "delay_frames", 0);
                ld.active = BoolField(l, "active", true);
                ld.tags = StrArrayField(l, "tags");
                if (const auto pm = l.find("params"); pm != l.end() && pm->is_object()) {
                    ld.params = *pm;
                }
                m.stage_mechanics.links.push_back(std::move(ld));
            }
        }
        if (const auto ms = sm.find("meters"); ms != sm.end() && ms->is_array()) {
            for (const auto& mt : *ms) {
                if (!mt.is_object()) continue;
                StageMeterDef md{};
                md.id = StrField(mt, "id");
                if (md.id.empty()) continue;
                md.value = DoubleField(mt, "value", 0.0);
                md.min_value = DoubleField(mt, "min_value", 0.0);
                md.max_value = DoubleField(mt, "max_value", 100.0);
                md.active_duration_sec = DoubleField(mt, "active_duration_sec", 0.0);
                md.auto_reset_on_max = BoolField(mt, "auto_reset_on_max", false);
                md.reset_on_active_end = BoolField(mt, "reset_on_active_end", false);
                md.style = StrField(mt, "style");
                if (const auto th = mt.find("thresholds"); th != mt.end() && th->is_array()) {
                    for (const auto& v : *th) {
                        if (v.is_number()) md.thresholds.push_back(v.get<double>());
                    }
                }
                m.stage_mechanics.meters.push_back(std::move(md));
            }
        }
    }
    if (const auto cefs = root.find("custom_effects"); cefs != root.end() && cefs->is_array()) {
        for (const auto& ce : *cefs) {
            if (!ce.is_object()) continue;
            CustomEffectDef def{};
            def.effect_key = StrField(ce, "effect_key");
            def.source_effect_key = StrField(ce, "source_effect_key");
            if (def.effect_key.empty() || def.source_effect_key.empty()) continue;
            def.desaturate = FloatField(ce, "desaturate", 0.0f);
            def.brightness = FloatField(ce, "brightness", 1.0f);
            def.grade_textures = BoolField(ce, "grade_textures", true);
            if (const auto t = ce.find("tint"); t != ce.end() && t->is_array() && t->size() >= 3) {
                def.tint[0] = static_cast<float>((*t)[0].get<double>());
                def.tint[1] = static_cast<float>((*t)[1].get<double>());
                def.tint[2] = static_cast<float>((*t)[2].get<double>());
                def.tint[3] = (t->size() >= 4) ? static_cast<float>((*t)[3].get<double>()) : 1.0f;
            }
            if (const auto ov = ce.find("sub_effect_overrides"); ov != ce.end() && ov->is_object()) {
                for (auto it = ov->begin(); it != ov->end(); ++it) {
                    if (it.value().is_string()) {
                        def.sub_effect_overrides[it.key()] = it.value().get<std::string>();
                    }
                }
            }
            m.custom_effects.push_back(std::move(def));
        }
    }
    if (const auto er = root.find("ep_rules"); er != root.end() && er->is_object()) {
        EpRulesManifestDef rules{};
        rules.independent_bars = BoolField(*er, "independent_bars", false);
        rules.concurrent_breaks = BoolField(*er, "concurrent_breaks", true);
        rules.scope = util::ToLowerAscii(StrField(*er, "scope", "enemies"));
        rules.retrigger_active_break_listeners =
            BoolField(*er, "retrigger_active_break_listeners", true);
        rules.ui_mode = util::ToLowerAscii(StrField(*er, "ui_mode", "carousel"));
        const std::int32_t interval = IntField(*er, "carousel_interval_frames", 45);
        rules.carousel_interval_frames = static_cast<std::uint32_t>(std::max(1, interval));
        m.ep_rules = std::move(rules);
    }
    return m;
}

}  // namespace ark::engine
