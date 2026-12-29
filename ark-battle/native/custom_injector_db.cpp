#include "custom_injector.h"
#include "custom_injector_internal.h"

#include <algorithm>
#include <array>
#include <stdexcept>
#include <string>
#include <vector>

namespace ark::engine {

using il2cpp::Class;
using il2cpp::Object;
using il2cpp::Runtime;
using namespace injector_detail;

namespace {

void AddEnumToList(Runtime& rt, Object* list, std::int64_t value) {
    const auto* add_m = rt.FindMethod(rt.GetObjectClass(list), "Add", 1, false);
    const std::size_t sz = rt.ValueSize(rt.ParameterClass(add_m, 0));
    if (sz == 1) {
        auto v = static_cast<std::uint8_t>(value);
        std::array<void*, 1> a{&v};
        rt.Call(list, add_m, a);
    } else if (sz == 2) {
        auto v = static_cast<std::int16_t>(value);
        std::array<void*, 1> a{&v};
        rt.Call(list, add_m, a);
    } else if (sz == 4) {
        auto v = static_cast<std::int32_t>(value);
        std::array<void*, 1> a{&v};
        rt.Call(list, add_m, a);
    } else {
        std::array<void*, 1> a{&value};
        rt.Call(list, add_m, a);
    }
}

void DictPutEnumKey(Runtime& rt, Object* dict, std::int64_t key_val, Object* val_obj) {
    const auto* ck_m = rt.FindMethod(rt.GetObjectClass(dict), "ContainsKey", 1, false);
    const std::size_t sz = rt.ValueSize(rt.ParameterClass(ck_m, 0));
    std::uint8_t b1 = static_cast<std::uint8_t>(key_val);
    std::int16_t b2 = static_cast<std::int16_t>(key_val);
    std::int32_t b4 = static_cast<std::int32_t>(key_val);
    void* kptr = (sz == 1) ? static_cast<void*>(&b1)
               : (sz == 2) ? static_cast<void*>(&b2)
               : (sz == 4) ? static_cast<void*>(&b4)
                           : static_cast<void*>(&key_val);
    std::array<void*, 1> kargs{kptr};
    if (Unbox<bool>(rt, rt.Call(dict, ck_m, kargs))) {
        rt.Call(dict, "Remove", kargs);
    }
    std::array<void*, 2> add_args{kptr, val_obj};
    rt.Call(dict, "Add", add_args);
}

Object* BuildIntOrEnumArray(Runtime& rt, Class* elem_cls,
                            const std::vector<std::int64_t>& vals) {
    Object* arr = rt.NewArray(elem_cls, vals.size());
    const std::size_t sz = rt.ValueSize(elem_cls);
    for (std::size_t i = 0; i < vals.size(); ++i) {
        Object* boxed = rt.New(elem_cls, false);
        void* payload = rt.Unbox(boxed);
        const std::int64_t val = vals[i];
        if (sz == 1) {
            auto v = static_cast<std::uint8_t>(val);
            std::memcpy(payload, &v, sizeof(v));
        } else if (sz == 2) {
            auto v = static_cast<std::int16_t>(val);
            std::memcpy(payload, &v, sizeof(v));
        } else if (sz == 4) {
            auto v = static_cast<std::int32_t>(val);
            std::memcpy(payload, &v, sizeof(v));
        } else if (sz == 8) {
            std::memcpy(payload, &val, sizeof(val));
        } else {
            throw std::runtime_error("Unsupported integer/enum array element size");
        }
        rt.ArraySetValue(arr, i, boxed);
    }
    return arr;
}

}  // namespace

bool CustomInjector::IsOfficialBuffTemplateKey(Runtime& rt, std::string_view key) const {
    if (key.empty()) return false;
    const std::string owned(key);
    if (buff_templates_.contains(owned) || buff_template_db_datas_.contains(owned)) {
        return false;
    }
    if (key == "empty") return true;

    if (Object* bdb = TrySingletonInstance(rt, "Torappu.Battle", "BuffDB")) {
        if (rt.HasField(rt.GetObjectClass(bdb), "m_buffTemplates")) {
            if (Object* btmap = rt.GetField<Object*>(bdb, "m_buffTemplates")) {
                Object* ks = rt.NewString(key);
                std::array<void*, 1> ka{ks};
                if (Unbox<bool>(rt, rt.Call(btmap, "ContainsKey", ka))) {
                    return true;
                }
            }
        }
    }
    if (Object* btdb = TrySingletonInstance(rt, "Torappu.Battle", "BuffTemplateDB")) {
        if (rt.HasField(rt.GetObjectClass(btdb), "m_dataMap")) {
            if (Object* btdb_map = rt.GetField<Object*>(btdb, "m_dataMap")) {
                Object* ks = rt.NewString(key);
                std::array<void*, 1> ka{ks};
                if (Unbox<bool>(rt, rt.Call(btdb_map, "ContainsKey", ka))) {
                    return true;
                }
            }
        }
    }
    return false;
}

std::string CustomInjector::ResolveEffectiveTemplateKey(Runtime& rt, const CustomBuffDef& def) {
    const bool has_custom_template = !def.events.empty() || !def.effect_key.empty();
    if (!has_custom_template) {
        return !def.template_key.empty() ? def.template_key : std::string("empty");
    }
    if (!def.template_key.empty()) {
        if (!IsOfficialBuffTemplateKey(rt, def.template_key)) {
            return def.template_key;
        }
        if (def.template_key != def.buff_key) {
            const std::string err = "Buff '" + def.buff_key +
                                    "' specifies official template_key '" + def.template_key +
                                    "' alongside custom events/effect_key";
            if (std::find(report_.errors.begin(), report_.errors.end(), err) == report_.errors.end()) {
                report_.errors.push_back(err);
            }
        }
    }
    return def.buff_key;
}

// ============================================================================
// Complete 39-Field BuffData + 6-Field AttributeModifierData + Recursive ActionNodes
// ============================================================================

Object* CustomInjector::BuildBuffData(Runtime& rt, const CustomBuffDef& def) {
    auto* bd_cls = rt.FindClass("Torappu", "BuffData");
    auto* amd_cls = rt.FindClass("Torappu", "AttributeModifierData");
    auto* am_cls = rt.FindClass("Torappu", "AttributeModifierData+AttributeModifier");
    auto* flag_list_cls = rt.FieldClass(amd_cls, "abnormalFlags");
    auto* combo_list_cls = rt.FieldClass(amd_cls, "abnormalCombos");
    auto* bb_list_cls = rt.FieldClass(bd_cls, "blackboard");

    const std::string eff_tmpl_key = ResolveEffectiveTemplateKey(rt, def);
    const std::string eff_override_key = def.override_key.empty() ? def.buff_key : def.override_key;
    const std::int32_t eff_max_stack =
        (def.max_stack_cnt < 0) ? -1 : std::max<std::int32_t>(1, def.max_stack_cnt);
    const std::int32_t eff_trig_life = (def.trigger_life_type >= 0)
                                           ? def.trigger_life_type
                                           : (def.trigger_interval > 0.0f
                                                  ? (def.trigger_cnt > 0 ? 1 : 2)
                                                  : 0);
    const auto set_opt_str = [&](Object* obj, std::string_view field, const std::string& val) {
        if (!val.empty()) {
            SetStr(rt, obj, field, val);
        } else {
            SetRef(rt, obj, field, nullptr);
        }
    };

    Object* bd = rt.New(bd_cls, true);
    SetStr(rt, bd, "buffKey", def.buff_key);
    rt.SetField<bool>(bd, "loadFromDB", def.load_from_db);
    rt.SetField<bool>(bd, "isDurableBuff", def.is_durable_buff);
    rt.SetField<bool>(bd, "isDamageMissable", def.is_damage_missable);
    rt.SetField<bool>(bd, "isSilenceable", def.is_silenceable);
    rt.SetField<bool>(bd, "isStunnable", def.is_stunnable);
    rt.SetField<bool>(bd, "isFreezable", def.is_freezable);
    rt.SetField<bool>(bd, "isLevitatable", def.is_levitatable);
    rt.SetField<bool>(bd, "isGroundBoundable", def.is_ground_boundable);
    SetEnumField(rt, bd, "statusResistable", def.status_resistable);
    SetStr(rt, bd, "templateKey", eff_tmpl_key);
    rt.SetField<bool>(bd, "disableOverride", def.disable_override);
    SetStr(rt, bd, "overrideKey", eff_override_key);
    SetEnumField(rt, bd, "overrideType", def.override_type);
    rt.SetField<std::int32_t>(bd, "maxStackCnt", eff_max_stack);
    rt.SetField<bool>(bd, "refreshRemainingTimeWhenStackMax", def.refresh_remaining_time_when_stack_max);
    rt.SetField<bool>(bd, "clearAllStackCntWhenTimeUp", def.clear_all_stack_cnt_when_time_up);
    rt.SetField<std::int32_t>(bd, "maxValidStackCnt", def.max_valid_stack_cnt);
    rt.SetField<bool>(bd, "independentCharacterSource", def.independent_character_source);
    set_opt_str(bd, "overrideEffectKey", def.override_effect_key);
    rt.SetField<bool>(bd, "overrideOnEventPriority", def.override_on_event_priority);
    SetEnumField(rt, bd, "onEventPriority", def.on_event_priority);
    set_opt_str(bd, "audioSignal", def.audio_signal);
    SetEnumField(rt, bd, "lifeTimeType", def.life_time_type);
    rt.SetField<bool>(bd, "takeSnapshotWhenExtend", def.take_snapshot_when_extend);
    set_opt_str(bd, "durationKey", def.duration_key);
    set_opt_str(bd, "remainingTimeKey", def.remaining_time_key);
    rt.SetField<float>(bd, "lifeTime", def.life_time);
    SetEnumField(rt, bd, "triggerLifeType", eff_trig_life);
    rt.SetField<std::int32_t>(bd, "triggerCnt", def.trigger_cnt);
    rt.SetField<float>(bd, "triggerInterval", def.trigger_interval);
    rt.SetField<bool>(bd, "waitFirstTriggerInterval", def.wait_first_trigger_interval);
    rt.SetField<float>(bd, "firstTriggerInterval", def.first_trigger_interval);
    rt.SetField<std::int32_t>(bd, "priority", def.priority);
    if (!def.priority_bb_keys.empty()) {
        SetRef(rt, bd, "priorityBBKeys", BuildStringArray(rt, def.priority_bb_keys));
    } else {
        SetRef(rt, bd, "priorityBBKeys", nullptr);
    }
    rt.SetField<bool>(bd, "stripBlackboardParamsWithBuffKey", def.strip_blackboard_params_with_buff_key);
    rt.SetField<bool>(bd, "enableInitDirectionFromSource", def.enable_init_direction_from_source);

    // Populate ALL 6 AttributeModifierData fields + ALL 5 AttributeModifier fields
    Object* amd = rt.New(amd_cls, true);
    {
        Object* arr = rt.NewArray(am_cls, def.attr_modifiers.size());
        for (std::size_t i = 0; i < def.attr_modifiers.size(); ++i) {
            const auto& am = def.attr_modifiers[i];
            Object* m = rt.New(am_cls, true);
            SetEnumField(rt, m, "attributeType", am.attribute_type);
            SetEnumField(rt, m, "formulaItem", am.formula_item);
            rt.SetField<float>(m, "value", am.value);
            rt.SetField<bool>(m, "loadFromBlackboard", am.load_from_blackboard);
            rt.SetField<bool>(m, "fetchBaseValueFromSourceEntity", am.fetch_base_value_from_source_entity);
            rt.ArraySetValue(arr, i, m);
        }
        SetRef(rt, amd, "attributeModifiers", arr);
    }
    auto populate_enum_list = [&](Class* list_cls, std::string_view field,
                                  const std::vector<std::int32_t>& vals) {
        if (vals.empty()) return;
        Object* list = rt.New(list_cls, true);
        for (std::int32_t v : vals) AddEnumToList(rt, list, v);
        SetRef(rt, amd, field, list);
    };
    populate_enum_list(flag_list_cls, "abnormalFlags", def.abnormal_flags);
    populate_enum_list(flag_list_cls, "abnormalImmunes", def.abnormal_immunes);
    populate_enum_list(flag_list_cls, "abnormalAntis", def.abnormal_antis);
    populate_enum_list(combo_list_cls, "abnormalCombos", def.abnormal_combos);
    populate_enum_list(combo_list_cls, "abnormalComboImmunes", def.abnormal_combo_immunes);
    SetRef(rt, bd, "attributes", amd);

    if (!def.blackboard.empty()) {
        Object* bbl = rt.New(bb_list_cls, true);
        UpsertBlackboardPairs(rt, bbl, def.blackboard);
        SetRef(rt, bd, "blackboard", bbl);
    }
    return bd;
}

void CustomInjector::RegisterCustomBuffTemplate(Runtime& rt, const CustomBuffDef& def) {
    if (def.events.empty() && def.effect_key.empty()) return;

    const std::string eff_tmpl_key = ResolveEffectiveTemplateKey(rt, def);

    auto* tmpl_cls = rt.FindClass("Torappu.Battle", "BuffTemplate");
    auto* emap_cls = rt.FindClass("Torappu.Battle", "BuffTemplate+EventToActionMap");
    auto* ekv_cls = rt.FindClass("Torappu.Battle", "BuffTemplate+EventToAction");
    auto* emap_items_cls = rt.FieldClass(emap_cls, "_items");
    auto* action_arr_cls = rt.FindClass("", "ActionArray");
    auto* action_node_cls = rt.FindClass("Torappu.Battle.Action", "ActionNode");
    auto* bt_db_data_cls = rt.FindClass("Torappu", "BuffTemplateDBData");
    auto* bt_db_dict_cls = rt.FieldClass(bt_db_data_cls, "eventToActions");
    auto* action_node_arr_cls = rt.FindClass("Torappu", "ActionNodeArray");

    Object* tmpl = rt.New(tmpl_cls, true);
    SetStr(rt, tmpl, "templateKey", eff_tmpl_key);
    if (!def.effect_key.empty()) {
        SetStr(rt, tmpl, "effectKey", def.effect_key);
    } else {
        SetRef(rt, tmpl, "effectKey", nullptr);
    }
    SetEnumField(rt, tmpl, "onEventPriority", def.on_event_priority);

    Object* emap = rt.New(emap_cls, true);
    Object* emap_items = rt.GetField<Object*>(emap, "_items");
    if (!emap_items) {
        emap_items = rt.New(emap_items_cls, true);
        SetRef(rt, emap, "_items", emap_items);
    }

    Object* tdata = rt.New(bt_db_data_cls, true);
    SetStr(rt, tdata, "templateKey", eff_tmpl_key);
    if (!def.effect_key.empty()) {
        SetStr(rt, tdata, "effectKey", def.effect_key);
    } else {
        SetRef(rt, tdata, "effectKey", nullptr);
    }
    SetEnumField(rt, tdata, "onEventPriority", def.on_event_priority);
    Object* tdict = rt.New(bt_db_dict_cls, true);

    for (const auto& [ev_int, nlist] : def.events) {
        std::vector<Object*> built;
        built.reserve(nlist.size());
        for (const auto& nd : nlist) {
            if (Object* inst = BuildActionNode(rt, nd)) built.push_back(inst);
        }
        if (!built.empty()) {
            Object* arr = rt.NewArray(action_node_cls, built.size());
            Object* ana = rt.New(action_node_arr_cls, true);
            for (std::size_t i = 0; i < built.size(); ++i) {
                rt.ArraySetValue(arr, i, built[i]);
                std::array<void*, 1> ana_args{built[i]};
                rt.Call(ana, "Add", ana_args);
            }
            Object* aa = rt.New(action_arr_cls, true);
            SetRef(rt, aa, "Value", arr);

            Object* kv = rt.New(ekv_cls, true);
            SetEnumField(rt, kv, "key", ev_int);
            SetRef(rt, kv, "value", aa);
            std::array<void*, 1> kv_args{kv};
            rt.Call(emap_items, "Add", kv_args);

            DictPutEnumKey(rt, tdict, ev_int, ana);
        }
    }
    SetRef(rt, tmpl, "eventToActions", emap);
    SetRef(rt, tdata, "eventToActions", tdict);

    buff_templates_[eff_tmpl_key].Reset(rt, tmpl);
    buff_template_db_datas_[eff_tmpl_key].Reset(rt, tdata);

    if (Object* bdb = TrySingletonInstance(rt, "Torappu.Battle", "BuffDB")) {
        if (Object* btmap = rt.GetField<Object*>(bdb, "m_buffTemplates")) {
            TrackedDictPut(rt, SingletonDbSlot::BuffDbTemplates, btmap, eff_tmpl_key, tmpl);
        }
    }
    if (Object* btdb = TrySingletonInstance(rt, "Torappu.Battle", "BuffTemplateDB")) {
        if (Object* btdb_map = rt.GetField<Object*>(btdb, "m_dataMap")) {
            TrackedDictPut(rt, SingletonDbSlot::BuffTemplateDbDataMap, btdb_map, eff_tmpl_key, tdata);
        }
    }
}

Object* CustomInjector::ResolveBuffData(Runtime& rt, std::string_view key) {
    const auto clone_if_possible = [&rt](Object* bd) -> Object* {
        if (const auto* deep_clone = rt.TryFindMethod(bd, "DeepClone", 0)) {
            if (Object* cloned = rt.Call(bd, deep_clone)) return cloned;
        }
        return bd;
    };

    if (Object* custom_bd = FindCustomBuffData(rt, key)) {
        return clone_if_possible(custom_bd);
    }
    if (Object* bdb = TrySingletonInstance(rt, "Torappu.Battle", "BuffDB")) {
        if (rt.HasField(rt.GetObjectClass(bdb), "m_dataMap")) {
            if (Object* bmap = rt.GetField<Object*>(bdb, "m_dataMap")) {
                Object* ks = rt.NewString(key);
                std::array<void*, 1> ka{ks};
                if (Unbox<bool>(rt, rt.Call(bmap, "ContainsKey", ka))) {
                    if (Object* official_bd = rt.Call(bmap, "get_Item", ka)) {
                        return clone_if_possible(official_bd);
                    }
                }
            }
        }
    }

    auto* bd_cls = rt.FindClass("Torappu", "BuffData");
    Object* bd = rt.New(bd_cls, true);
    rt.SetField<bool>(bd, "loadFromDB", true);
    SetStr(rt, bd, "buffKey", key);
    SetStr(rt, bd, "overrideKey", key);
    return bd;
}

Object* CustomInjector::BuildBuffDataArray(Runtime& rt, const std::vector<std::string>& keys) {
    auto* bd_cls = rt.FindClass("Torappu", "BuffData");
    Object* arr = rt.NewArray(bd_cls, keys.size());
    for (std::size_t i = 0; i < keys.size(); ++i) {
        rt.ArraySetValue(arr, i, ResolveBuffData(rt, keys[i]));
    }
    return arr;
}

Object* CustomInjector::BuildActionNode(Runtime& rt, const ActionNodeDef& def) {
    auto* cls = rt.FindClass("Torappu.Battle.Action", "Nodes+" + def.node_type);
    Object* inst = rt.New(cls, true);
    for (const auto& f : def.fields) {
        if (!rt.HasField(cls, f.name)) {
            report_.errors.push_back("ActionNode " + def.node_type + " missing field " + f.name);
            continue;
        }
        auto* fcls = rt.FieldClass(cls, f.name);
        switch (f.kind) {
        case ActionNodeFieldDef::Kind::Bool: {
            bool bv = f.b;
            rt.SetField(inst, f.name, &bv, sizeof(bv));
            break;
        }
        case ActionNodeFieldDef::Kind::Int: {
            const std::size_t sz = rt.ValueSize(fcls);
            if (sz == 1) {
                auto v = static_cast<std::uint8_t>(f.i);
                rt.SetField(inst, f.name, &v, sizeof(v));
            } else if (sz == 2) {
                auto v = static_cast<std::int16_t>(f.i);
                rt.SetField(inst, f.name, &v, sizeof(v));
            } else if (sz == 4) {
                auto v = static_cast<std::int32_t>(f.i);
                rt.SetField(inst, f.name, &v, sizeof(v));
            } else if (sz == 8) {
                auto v = static_cast<std::int64_t>(f.i);
                rt.SetField(inst, f.name, &v, sizeof(v));
            } else {
                throw std::runtime_error("Unsupported integer field size for " + def.node_type + "." + f.name);
            }
            break;
        }
        case ActionNodeFieldDef::Kind::Float: {
            const std::size_t sz = rt.ValueSize(fcls);
            if (sz == 4) {
                auto v = static_cast<float>(f.d);
                rt.SetField(inst, f.name, &v, sizeof(v));
            } else if (sz == 8) {
                if (rt.ClassName(fcls) == "Torappu.FP") {
                    FP fpv = FP::FromDouble(f.d);
                    rt.SetField(inst, f.name, &fpv, sizeof(fpv));
                } else {
                    double v = f.d;
                    rt.SetField(inst, f.name, &v, sizeof(v));
                }
            }
            break;
        }
        case ActionNodeFieldDef::Kind::Fp: {
            FP fpv = FP::FromDouble(f.d);
            rt.SetField(inst, f.name, &fpv, sizeof(fpv));
            break;
        }
        case ActionNodeFieldDef::Kind::String: {
            SetStr(rt, inst, f.name, f.s);
            break;
        }
        case ActionNodeFieldDef::Kind::StringArray: {
            SetRef(rt, inst, f.name, BuildStringArray(rt, f.sa));
            break;
        }
        case ActionNodeFieldDef::Kind::IntArray: {
            auto* elem_cls = rt.ArrayElementClass(fcls);
            if (!elem_cls) {
                throw std::runtime_error("ActionNode field is not an array: " + def.node_type + "." + f.name);
            }
            SetRef(rt, inst, f.name, BuildIntOrEnumArray(rt, elem_cls, f.ia));
            break;
        }
        case ActionNodeFieldDef::Kind::BuffData: {
            SetRef(rt, inst, f.name, ResolveBuffData(rt, f.buff_key));
            break;
        }
        case ActionNodeFieldDef::Kind::BuffDataArray: {
            SetRef(rt, inst, f.name, BuildBuffDataArray(rt, f.buff_keys));
            break;
        }
        case ActionNodeFieldDef::Kind::TargetOptions: {
            Object* to_box = BuildTargetOptionsBox(rt, f.target_options);
            rt.SetField(inst, f.name, rt.Unbox(to_box), rt.ValueSize(fcls));
            break;
        }
        case ActionNodeFieldDef::Kind::ActionNode: {
            Object* child = f.child_node ? BuildActionNode(rt, *f.child_node) : nullptr;
            SetRef(rt, inst, f.name, child);
            break;
        }
        case ActionNodeFieldDef::Kind::ActionNodeArray: {
            auto* action_node_cls = rt.FindClass("Torappu.Battle.Action", "ActionNode");
            auto* action_arr_cls = rt.TryFindClass("", "ActionArray");
            auto* action_node_arr_cls = rt.TryFindClass("Torappu", "ActionNodeArray");
            if (action_arr_cls && fcls == action_arr_cls) {
                Object* arr = rt.NewArray(action_node_cls, f.child_nodes.size());
                for (std::size_t i = 0; i < f.child_nodes.size(); ++i) {
                    rt.ArraySetValue(arr, i, BuildActionNode(rt, f.child_nodes[i]));
                }
                Object* aa = rt.New(action_arr_cls, true);
                SetRef(rt, aa, "Value", arr);
                SetRef(rt, inst, f.name, aa);
            } else if (action_node_arr_cls && fcls == action_node_arr_cls) {
                Object* ana = rt.New(action_node_arr_cls, true);
                for (const auto& cnd : f.child_nodes) {
                    Object* child = BuildActionNode(rt, cnd);
                    std::array<void*, 1> a{child};
                    rt.Call(ana, "Add", a);
                }
                SetRef(rt, inst, f.name, ana);
            } else {
                auto* elem_cls = rt.ArrayElementClass(fcls);
                Object* arr = rt.NewArray(elem_cls ? elem_cls : action_node_cls, f.child_nodes.size());
                for (std::size_t i = 0; i < f.child_nodes.size(); ++i) {
                    rt.ArraySetValue(arr, i, BuildActionNode(rt, f.child_nodes[i]));
                }
                SetRef(rt, inst, f.name, arr);
            }
            break;
        }
        }
    }
    return inst;
}

void CustomInjector::InjectRanges(Runtime& rt, const std::vector<CustomRangeDef>& ranges) {
    if (ranges.empty()) return;
    Object* rdb = SingletonInstance(rt, "Torappu", "RangeDB");
    if (!rdb) {
        report_.errors.push_back("RangeDB.instance is null");
        return;
    }
    Object* rmap = rt.GetField<Object*>(rdb, "m_dataMap");
    auto* range_cls = rt.FindClass("Torappu", "RangeData");
    auto* grids_cls = rt.FieldClass(range_cls, "grids");

    for (const auto& def : ranges) {
        try {
            Object* rd = rt.New(range_cls, true);
            SetStr(rt, rd, "id", def.id);
            SetEnumField(rt, rd, "direction", 1);  // SharedConsts.Direction.RIGHT = 1
            Object* gl = rt.New(grids_cls, true);
            for (const auto& [r, c] : def.grids) {
                native::GridPosition gp{r, c};
                std::array<void*, 1> args{&gp};
                rt.Call(gl, "Add", args);
            }
            SetRef(rt, rd, "grids", gl);
            rt.Call(rd, "OnInit");
            TrackedDictPut(rt, SingletonDbSlot::RangeDbDataMap, rmap, def.id, rd);
            report_.injected_ranges.push_back(def.id);
        } catch (const std::exception& e) {
            report_.errors.push_back("InjectRange(" + def.id + "): " + e.what());
        }
    }
}

void CustomInjector::InjectBuffs(Runtime& rt, const std::vector<CustomBuffDef>& buffs) {
    if (buffs.empty()) return;
    Object* bdb = SingletonInstance(rt, "Torappu.Battle", "BuffDB");
    if (!bdb) {
        report_.errors.push_back("BuffDB.instance is null");
        return;
    }
    Object* bmap = rt.GetField<Object*>(bdb, "m_dataMap");

    std::vector<const CustomBuffDef*> built_defs;
    built_defs.reserve(buffs.size());
    for (const auto& def : buffs) {
        try {
            Object* bd = BuildBuffData(rt, def);
            TrackedDictPut(rt, SingletonDbSlot::BuffDbDataMap, bmap, def.buff_key, bd);
            buff_datas_[def.buff_key].Reset(rt, bd);
            built_defs.push_back(&def);
            report_.injected_buffs.push_back(def.buff_key);
        } catch (const std::exception& e) {
            report_.errors.push_back("InjectBuff(" + def.buff_key + "): " + e.what());
        }
    }

    for (const CustomBuffDef* def : built_defs) {
        if (def->events.empty() && def->effect_key.empty()) continue;
        try {
            RegisterCustomBuffTemplate(rt, *def);
        } catch (const std::exception& e) {
            report_.errors.push_back("InjectBuffTemplate(" + def->buff_key + "): " + e.what());
        }
    }
}

void CustomInjector::EnsureBuffDbSynced(Runtime& rt) {
    if (buff_datas_.empty() && buff_templates_.empty() && buff_template_db_datas_.empty()) return;

    Object* bdb = TrySingletonInstance(rt, "Torappu.Battle", "BuffDB");
    if (!bdb) return;
    Object* bmap = rt.GetField<Object*>(bdb, "m_dataMap");
    Object* btmap = rt.GetField<Object*>(bdb, "m_buffTemplates");
    if (bmap) {
        for (const auto& [k, root] : buff_datas_) {
            if (!root) continue;
            Object* ks = rt.NewString(k);
            std::array<void*, 1> ka{ks};
            if (!Unbox<bool>(rt, rt.Call(bmap, "ContainsKey", ka))) {
                TrackedDictPut(rt, SingletonDbSlot::BuffDbDataMap, bmap, k, root.Get());
            }
        }
    }
    if (btmap) {
        for (const auto& [k, root] : buff_templates_) {
            if (!root) continue;
            Object* ks = rt.NewString(k);
            std::array<void*, 1> ka{ks};
            if (!Unbox<bool>(rt, rt.Call(btmap, "ContainsKey", ka))) {
                TrackedDictPut(rt, SingletonDbSlot::BuffDbTemplates, btmap, k, root.Get());
            }
        }
    }
    if (Object* btdb = TrySingletonInstance(rt, "Torappu.Battle", "BuffTemplateDB")) {
        if (Object* btdb_map = rt.GetField<Object*>(btdb, "m_dataMap")) {
            for (const auto& [k, root] : buff_template_db_datas_) {
                if (!root) continue;
                Object* ks = rt.NewString(k);
                std::array<void*, 1> ka{ks};
                if (!Unbox<bool>(rt, rt.Call(btdb_map, "ContainsKey", ka))) {
                    TrackedDictPut(rt, SingletonDbSlot::BuffTemplateDbDataMap, btdb_map, k, root.Get());
                }
            }
        }
    }
}

void CustomInjector::BuildCustomEnemies(Runtime& rt, const std::vector<CustomEnemyDef>& enemies) {
    if (enemies.empty()) return;
    Object* edb = SingletonInstance(rt, "Torappu", "EnemyDB");
    if (!edb || !bus_) {
        report_.errors.push_back("EnemyDB.instance or BattleHookBus is null");
        return;
    }

    auto* ed_cls = rt.FindClass("Torappu", "LevelData+EnemyData");
    auto* attr_cls = rt.FindClass("Torappu", "AttributesData");
    auto* bb_cls = rt.FindClass("Torappu", "Blackboard");
    auto* eskill_cls = rt.FindClass("Torappu", "LevelData+EnemyData+ESkillData");

    for (const auto& def : enemies) {
        try {
            const bool has_ext_spine = def.external_spine.has_value() && !def.external_spine->Empty();
            if (!has_ext_spine) {
                Object* base_check = nullptr;
                if (!bus_->InvokeOriginalEnemyDbTryGetById(edb, rt.NewString(def.base_enemy), 0, &base_check) ||
                    !base_check) {
                    report_.errors.push_back("BuildCustomEnemy(" + def.id + "): base_enemy '" +
                                             def.base_enemy + "' not found in EnemyDB");
                    continue;
                }
                enemy_chassis_routes_[def.id] = def.base_enemy;
            }

            Object* ed = rt.New(ed_cls, true);
            SetStr(rt, ed, "name", def.name);
            SetStr(rt, ed, "description", def.description);
            if (!def.appellation.empty()) {
                SafeSetStr(rt, ed, "appellation", def.appellation);
            }
            SetStr(rt, ed, "key", def.id);
            SetEnumField(rt, ed, "applyWay", def.apply_way);
            SetEnumField(rt, ed, "motion", def.motion);
            rt.SetField(ed, "notCountInTotal", def.not_count_in_total);
            rt.SetField(ed, "lifePointReduce", def.life_point_reduce);
            rt.SetField(ed, "rangeRadius", def.range_radius);
            rt.SetField(ed, "viewRadius", def.view_radius);
            SetEnumField(rt, ed, "levelType", def.level_type);
            Object* tbb = rt.New(bb_cls, true);
            if (!def.talent_blackboard.empty()) {
                UpsertBlackboardPairs(rt, tbb, def.talent_blackboard);
            }
            SetRef(rt, ed, "talentBlackboard", tbb);
            if (!def.skills.empty()) {
                Object* skills_arr = rt.NewArray(eskill_cls, def.skills.size());
                for (std::size_t si = 0; si < def.skills.size(); ++si) {
                    const auto& sk_def = def.skills[si];
                    Object* esd = rt.New(eskill_cls, true);
                    SetStr(rt, esd, "prefabKey", sk_def.key);
                    rt.SetField(esd, "priority", sk_def.priority);
                    rt.SetField(esd, "cooldown", sk_def.cooldown);
                    rt.SetField(esd, "initCooldown", sk_def.init_cooldown);
                    rt.SetField(esd, "spCost", sk_def.sp_cost);
                    Object* sbb = rt.New(bb_cls, true);
                    if (!sk_def.blackboard.empty()) {
                        UpsertBlackboardPairs(rt, sbb, sk_def.blackboard);
                    }
                    SetRef(rt, esd, "blackboard", sbb);
                    rt.ArraySetValue(skills_arr, si, esd);
                }
                SetRef(rt, ed, "skills", skills_arr);
            } else {
                SetRef(rt, ed, "skills", rt.NewArray(eskill_cls, 0));
            }

            if (!def.enemy_tags.empty() && rt.HasField(ed_cls, "enemyTags")) {
                auto* tcls = rt.FieldClass(ed_cls, "enemyTags");
                if (rt.ArrayElementClass(tcls)) {
                    SetRef(rt, ed, "enemyTags", BuildStringArray(rt, def.enemy_tags));
                } else {
                    Object* tlist = rt.New(tcls, true);
                    for (const auto& tag : def.enemy_tags) {
                        std::array<void*, 1> ta{rt.NewString(tag)};
                        rt.Call(tlist, "Add", ta);
                    }
                    SetRef(rt, ed, "enemyTags", tlist);
                }
            }

            Object* attrs = rt.New(attr_cls, true);
            PopulateAttributesData(rt, attrs,
                def.max_hp, def.atk, def.def, def.magic_resistance,
                def.move_speed, def.attack_speed, def.base_attack_time,
                def.hp_recovery_per_sec, 0.0f,
                std::nullopt,
                def.block_cnt > 0 ? std::optional<std::int32_t>(def.block_cnt) : std::nullopt,
                std::nullopt, def.mass_level,
                def.ep_damage_resistance, def.ep_resistance,
                true, def.stun_immune, def.silence_immune, def.sleep_immune,
                def.frozen_immune, def.levitate_immune);
            SetRef(rt, ed, "attributes", attrs);

            enemy_configs_[def.id] = EnemyConfig{
                def.side_type_index,
                def.specific_block_mask,
                def.can_not_exit,
                def.not_count_in_total,
                def.mark_unharmful,
                def.dont_log_in_stats,
            };

            enemy_datas_[def.id].Reset(rt, ed);
            report_.injected_enemies.push_back(def.id);
        } catch (const std::exception& e) {
            report_.errors.push_back("BuildCustomEnemy(" + def.id + "): " + e.what());
        }
    }
}

Object* CustomInjector::FindCustomBuffData(Runtime& rt, std::string_view key) const noexcept {
    const auto it = buff_datas_.find(std::string(key));
    if (it == buff_datas_.end() || !it->second) return nullptr;
    try {
        return rt.GetRoot(it->second.Handle());
    } catch (...) {
        return nullptr;
    }
}

Object* CustomInjector::FindCustomEnemyData(Runtime& rt, std::string_view id) const noexcept {
    const auto it = enemy_datas_.find(std::string(id));
    if (it == enemy_datas_.end() || !it->second) return nullptr;
    try {
        return rt.GetRoot(it->second.Handle());
    } catch (...) {
        return nullptr;
    }
}

}  // namespace ark::engine
