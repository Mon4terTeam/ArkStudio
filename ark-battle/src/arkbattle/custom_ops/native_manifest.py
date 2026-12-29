"""Canonical `ark-custom-manifest-v2` Pure-Data Compiler for the C++ Native Engine.

Converts compiled custom operator bundles, custom token/trap bundles, and/or
custom enemy bundles into ONE unified, zero-Lua declarative JSON manifest
consumed directly by `ArkStudioPlayer.exe` (`ark::engine::ParseCustomManifest` +
`CustomInjector` + `CustomRuntime`).

All 2.8.01 enum names are resolved to exact integer values here so the C++
runtime has zero string-enum tables and 100% reflection coverage of all
39 `Torappu.BuffData` fields, all 6 `AttributeModifierData` fields, all 5
`AttributeModifier` fields, all 6 pure native `BasicSkill` subclasses,
native `AuraAbility`, and all 1,691 official ActionNode subclasses.
"""
from __future__ import annotations

from typing import Any

from arkbattle.custom_ops.chassis_catalog import load_action_schemas, load_enum_schemas
from arkbattle.custom_ops.compiler import (
    EXTRA_OFFICIAL_ENUMS,
    TARGET_OPTIONS_FIELDS,
    _extract_array_elem_type,
    get_enum_table,
)


def _enum_int(enums: dict[str, Any], enum_name: str, value: Any, default: int = 0) -> int:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise ValueError(f"Boolean is not valid for enum {enum_name}")
    if isinstance(value, int):
        return value
    table = get_enum_table(enums, enum_name)
    s = str(value).strip()
    if s in table:
        return int(table[s])
    up = s.upper()
    if up in table:
        return int(table[up])
    if enum_name in EXTRA_OFFICIAL_ENUMS and up in EXTRA_OFFICIAL_ENUMS[enum_name]:
        return int(EXTRA_OFFICIAL_ENUMS[enum_name][up])
    raise ValueError(f"Unknown enum value {enum_name}.{value}")


def _compile_blackboard_pairs(bb_raw: Any) -> list[dict[str, Any]]:
    pairs: list[dict[str, Any]] = []
    if isinstance(bb_raw, dict):
        for k, v in bb_raw.items():
            if isinstance(v, str):
                pairs.append({"key": str(k), "value": 0.0, "value_str": v})
            else:
                pairs.append({"key": str(k), "value": float(v), "value_str": None})
    elif isinstance(bb_raw, list):
        for p in bb_raw:
            if not isinstance(p, dict) or not p.get("key"):
                continue
            vs = p.get("value_str")
            pairs.append({
                "key": str(p["key"]),
                "value": float(p.get("value") or 0.0),
                "value_str": str(vs) if isinstance(vs, str) else None,
            })
    return pairs


def _compile_target_options(raw_opts: dict[str, Any], enums: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in raw_opts.items():
        meta = TARGET_OPTIONS_FIELDS.get(k)
        if meta is None:
            continue
        canon, fkind, ename = meta
        if fkind == "enum" and ename:
            out[canon] = _enum_int(enums, ename, v)
        elif fkind == "bool":
            out[canon] = bool(v)
        elif fkind == "string_array":
            out[canon] = [str(x) for x in (v or [])]
    return out


def _compile_action_node(
    nd: dict[str, Any],
    action_schemas: dict[str, Any],
    enums: dict[str, Any],
) -> dict[str, Any]:
    node_type = str(nd["node_type"])
    schema_fields = {f["name"]: f for f in ((action_schemas.get(node_type) or {}).get("fields") or [])}
    out_fields: list[dict[str, Any]] = []

    for fname, fval in (nd.get("fields") or {}).items():
        fmeta = schema_fields.get(fname) or {}
        ftype = str(fmeta.get("type") or "")

        if isinstance(fval, dict) and "__enum__" in fval:
            iv = _enum_int(enums, str(fval["__enum__"]), fval["value"])
            out_fields.append({"name": fname, "kind": "int", "i": iv})
        elif isinstance(fval, dict) and "__buff_key__" in fval:
            out_fields.append({"name": fname, "kind": "buff_data", "buff_key": str(fval["__buff_key__"])})
        elif isinstance(fval, dict) and "__buff_keys__" in fval:
            out_fields.append({
                "name": fname,
                "kind": "buff_data_array",
                "buff_keys": [str(x) for x in (fval["__buff_keys__"] or [])],
            })
        elif isinstance(fval, dict) and "__target_options__" in fval:
            out_fields.append({
                "name": fname,
                "kind": "target_options",
                "target_options": _compile_target_options(dict(fval["__target_options__"] or {}), enums),
            })
        elif ftype == "ActionNode" and isinstance(fval, dict) and "node_type" in fval:
            out_fields.append({
                "name": fname,
                "kind": "action_node",
                "node": _compile_action_node(fval, action_schemas, enums),
            })
        elif ftype in ("ActionNode[]", "List<ActionNode>") and isinstance(fval, list):
            out_fields.append({
                "name": fname,
                "kind": "action_node_array",
                "nodes": [
                    _compile_action_node(child, action_schemas, enums)
                    for child in fval
                    if isinstance(child, dict) and "node_type" in child
                ],
            })
        elif ftype == "BuffData" and isinstance(fval, str):
            out_fields.append({"name": fname, "kind": "buff_data", "buff_key": fval})
        elif ftype in ("BuffData[]", "List<BuffData>") and isinstance(fval, list):
            out_fields.append({
                "name": fname,
                "kind": "buff_data_array",
                "buff_keys": [str(x) for x in fval],
            })
        elif ftype == "TargetOptions" and isinstance(fval, dict):
            out_fields.append({
                "name": fname,
                "kind": "target_options",
                "target_options": _compile_target_options(fval, enums),
            })
        elif isinstance(fval, list):
            elem_type = _extract_array_elem_type(ftype)
            enum_tbl = get_enum_table(enums, elem_type) if elem_type else {}
            if enum_tbl:
                ia = [
                    _enum_int(enums, elem_type or "", x["value"] if isinstance(x, dict) and "__enum__" in x else x)
                    for x in fval
                ]
                out_fields.append({"name": fname, "kind": "int_array", "ia": ia})
            elif elem_type == "int" or (fval and all(isinstance(x, int) and not isinstance(x, bool) for x in fval)):
                out_fields.append({"name": fname, "kind": "int_array", "ia": [int(x) for x in fval]})
            elif fval and all(isinstance(x, dict) and "__enum__" in x for x in fval):
                ia = [_enum_int(enums, str(x["__enum__"]), x["value"]) for x in fval]
                out_fields.append({"name": fname, "kind": "int_array", "ia": ia})
            else:
                out_fields.append({"name": fname, "kind": "string_array", "sa": [str(x) for x in fval]})
        elif isinstance(fval, bool):
            out_fields.append({"name": fname, "kind": "bool", "b": fval})
        elif isinstance(fval, str):
            if fmeta.get("enum"):
                iv = _enum_int(enums, str(fmeta["enum"]), fval)
                out_fields.append({"name": fname, "kind": "int", "i": iv})
            else:
                out_fields.append({"name": fname, "kind": "string", "s": fval})
        elif ftype == "FP":
            out_fields.append({"name": fname, "kind": "fp", "d": float(fval)})
        elif isinstance(fval, int) and ftype not in ("float", "double", "Single", "Double"):
            out_fields.append({"name": fname, "kind": "int", "i": int(fval)})
        elif isinstance(fval, (int, float)):
            out_fields.append({"name": fname, "kind": "float", "d": float(fval)})

    return {"node_type": node_type, "fields": out_fields}


def _compile_enum_int_list(items: list[Any], enums: dict[str, Any], enum_name: str) -> list[int]:
    out: list[int] = []
    for x in items or []:
        if isinstance(x, dict) and "int" in x:
            out.append(int(x["int"]))
        elif isinstance(x, dict) and "name" in x:
            out.append(_enum_int(enums, enum_name, x["name"]))
        else:
            out.append(_enum_int(enums, enum_name, x))
    return out


def _compile_buff_v2(
    b: dict[str, Any],
    action_schemas: dict[str, Any],
    enums: dict[str, Any],
) -> dict[str, Any]:
    """Emit all 39 Torappu.BuffData fields + 6 AttributeModifierData + 5 AttributeModifier + effect_key."""
    attr_mods = []
    for am in b.get("attr_modifiers") or []:
        attr_val = _enum_int(enums, "AttributeType", am["attribute_type"])
        fi_int = _enum_int(enums, "AttributeModifierData.AttributeModifier.FormulaItemType", am.get("formula_item", "MULTIPLIER"), default=1)
        attr_mods.append({
            "attribute_type": attr_val,
            "formula_item": fi_int,
            "value": float(am.get("value", 0.0)),
            "load_from_blackboard": bool(am.get("load_from_blackboard", False)),
            "fetch_base_value_from_source_entity": bool(am.get("fetch_base_value_from_source_entity", False)),
        })

    abn_flags = _compile_enum_int_list(b.get("abnormal_flags") or [], enums, "AbnormalFlag")
    abn_immunes = _compile_enum_int_list(b.get("abnormal_immunes") or [], enums, "AbnormalFlag")
    abn_antis = _compile_enum_int_list(b.get("abnormal_antis") or [], enums, "AbnormalFlag")
    abn_combos = _compile_enum_int_list(b.get("abnormal_combos") or [], enums, "AbnormalCombo")
    abn_combo_immunes = _compile_enum_int_list(b.get("abnormal_combo_immunes") or [], enums, "AbnormalCombo")

    bb_pairs = _compile_blackboard_pairs(b.get("blackboard") or {})

    events_out: dict[str, list[dict[str, Any]]] = {}
    for ev_name, nodes in (b.get("events") or {}).items():
        ev_int = _enum_int(enums, "Buff.Event", ev_name)
        compiled_nodes = [_compile_action_node(nd, action_schemas, enums) for nd in (nodes or [])]
        if compiled_nodes:
            events_out[str(ev_int)] = compiled_nodes

    tlt_raw = b.get("trigger_life_type")
    tlt_int = -1 if tlt_raw is None else _enum_int(enums, "LifeType", tlt_raw, default=-1)
    ti_raw = b.get("trigger_interval")
    ti_val = -1.0 if ti_raw is None else float(ti_raw)
    fti_raw = b.get("first_trigger_interval")
    fti_val = -1.0 if fti_raw is None else float(fti_raw)
    msc_raw = b.get("max_stack_cnt")
    if msc_raw is None:
        msc_val = 1
    else:
        msc_i = int(msc_raw)
        msc_val = -1 if msc_i < 0 else (1 if msc_i == 0 else msc_i)

    return {
        "buff_key": str(b["buff_key"]),
        "load_from_db": bool(b.get("load_from_db", False)),
        "is_durable_buff": bool(b.get("is_durable_buff", False)),
        "is_damage_missable": bool(b.get("is_damage_missable", False)),
        "is_silenceable": bool(b.get("is_silenceable", False)),
        "is_stunnable": bool(b.get("is_stunnable", False)),
        "is_freezable": bool(b.get("is_freezable", False)),
        "is_levitatable": bool(b.get("is_levitatable", False)),
        "is_ground_boundable": bool(b.get("is_ground_boundable", False)),
        "status_resistable": _enum_int(enums, "BuffData.StatusResistable", b.get("status_resistable", "AUTOMATIC"), default=2),
        "template_key": str(b.get("template_key") or ""),
        "effect_key": str(b.get("effect_key") or ""),
        "disable_override": bool(b.get("disable_override", False)),
        "override_key": str(b.get("override_key") or ""),
        "override_type": _enum_int(enums, "BuffData.OverrideType", b.get("override_type", "UNIQUE"), default=2),
        "max_stack_cnt": msc_val,
        "refresh_remaining_time_when_stack_max": bool(b.get("refresh_remaining_time_when_stack_max", False)),
        "clear_all_stack_cnt_when_time_up": bool(b.get("clear_all_stack_cnt_when_time_up", False)),
        "max_valid_stack_cnt": int(b["max_valid_stack_cnt"]) if b.get("max_valid_stack_cnt") is not None else -1,
        "independent_character_source": bool(b.get("independent_character_source", False)),
        "override_effect_key": str(b.get("override_effect_key") or ""),
        "override_on_event_priority": bool(b.get("override_on_event_priority", False)),
        "on_event_priority": _enum_int(enums, "BuffData.OnEventPriority", b.get("on_event_priority", "DEFAULT"), default=0),
        "audio_signal": str(b.get("audio_signal") or ""),
        "life_time_type": _enum_int(enums, "LifeType", b.get("life_time_type", "INFINITY"), default=2),
        "take_snapshot_when_extend": bool(b.get("take_snapshot_when_extend", False)),
        "duration_key": str(b.get("duration_key") or ""),
        "remaining_time_key": str(b.get("remaining_time_key") or ""),
        "life_time": float(b.get("life_time") or 0.0),
        "trigger_life_type": tlt_int,
        "trigger_cnt": int(b.get("trigger_cnt") or 0),
        "trigger_interval": ti_val,
        "wait_first_trigger_interval": bool(b.get("wait_first_trigger_interval", False)),
        "first_trigger_interval": fti_val,
        "priority": int(b["priority"]) if b.get("priority") is not None else -1,
        "priority_bb_keys": [str(x) for x in (b.get("priority_bb_keys") or [])],
        "strip_blackboard_params_with_buff_key": bool(b.get("strip_blackboard_params_with_buff_key", False)),
        "enable_init_direction_from_source": bool(b.get("enable_init_direction_from_source", False)),
        "attr_modifiers": attr_mods,
        "abnormal_flags": abn_flags,
        "abnormal_immunes": abn_immunes,
        "abnormal_antis": abn_antis,
        "abnormal_combos": abn_combos,
        "abnormal_combo_immunes": abn_combo_immunes,
        "blackboard": bb_pairs,
        "events": events_out,
    }


def _compile_attack_profile_v2(ap: dict[str, Any] | None, enums: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(ap, dict) or not ap.get("enabled", True):
        return None
    mt_raw = ap.get("max_targets")
    by_block = bool(ap.get("max_targets_by_block"))
    max_t = 0 if by_block else int(mt_raw or 0)
    tp_raw = ap.get("target_priority")
    tp_int = -1
    if isinstance(tp_raw, int):
        tp_int = tp_raw
    elif isinstance(tp_raw, str) and tp_raw:
        tp_int = _enum_int(enums, "FilterUtil.FilterType", tp_raw, default=4)
    out: dict[str, Any] = {
        "enabled": True,
        "ability_class": str(ap.get("ability_class") or ""),
        "range_id": str(ap.get("range_id") or ""),
        "max_targets": max_t,
        "max_targets_by_block": by_block,
        "target_motion": _enum_int(enums, "MotionMask", ap.get("target_motion"), default=0),
        "target_side": _enum_int(enums, "SideType", ap.get("target_side"), default=0),
        "target_priority": tp_int,
        "damage_type": _enum_int(enums, "DamageType", ap.get("damage_type"), default=0),
        "atk_scale": float(ap.get("atk_scale") or 0.0),
        "atk_scale_key": str(ap.get("atk_scale_key") or ""),
        "projectile_key": str(ap.get("projectile_key") or ""),
        "reset_attack_cd": bool(ap.get("reset_attack_cd", False)),
        "disable_combat_attack": bool(ap.get("disable_combat_attack", False)),
    }
    if ap.get("anim_key") is not None:
        out["anim_key"] = str(ap["anim_key"])
    if ap.get("wait_for_attack_event") is not None:
        out["wait_for_attack_event"] = bool(ap["wait_for_attack_event"])
    if ap.get("has_no_action_node") is not None:
        out["has_no_action_node"] = bool(ap["has_no_action_node"])
    if ap.get("limit_target_num") is not None:
        out["limit_target_num"] = bool(ap["limit_target_num"])
    if ap.get("use_blocked_selector") is not None:
        out["use_blocked_selector"] = bool(ap["use_blocked_selector"])
    if ap.get("keep_target") is not None:
        out["keep_target"] = bool(ap["keep_target"])
    if ap.get("ignore_camouflage") is not None:
        out["ignore_camouflage"] = bool(ap["ignore_camouflage"])
    if isinstance(ap.get("target_options"), dict) and ap["target_options"]:
        out["target_options"] = _compile_target_options(ap["target_options"], enums)
    ca = _compile_attack_profile_v2(ap.get("combat_attack"), enums)
    if ca:
        out["combat_attack"] = ca
    return out


def _compile_aura_v2(a: dict[str, Any], enums: dict[str, Any]) -> dict[str, Any]:
    self_opt_raw = a.get("self_option", "INCLUDE")
    range_mode = str(a.get("range_mode") or "attack_range")
    range_id = str(a.get("range_id") or "")
    if a.get("use_owner_attack_range") is not None:
        use_owner_attack_range = bool(a["use_owner_attack_range"])
    else:
        use_owner_attack_range = (range_mode == "attack_range" and not range_id)
    remove_when_leave = bool(a.get("remove_when_target_leave", True))
    remove_when_detached = bool(a.get("remove_when_detached", True))
    out: dict[str, Any] = {
        "id": str(a.get("id") or ""),
        "ability_class": str(a.get("ability_class") or ""),
        "active_when": str(a.get("active_when") or "always"),
        "range_mode": range_mode,
        "use_owner_attack_range": use_owner_attack_range,
        "range_id": range_id,
        "target_side": _enum_int(enums, "SideType", a.get("target_side", "ALLY"), default=1),
        "target_motion": _enum_int(enums, "MotionMask", a.get("target_motion", "ALL"), default=3),
        "target_category": _enum_int(enums, "EntityCategory", a.get("target_category", "DEFAULT"), default=1),
        "self_option": _enum_int(enums, "AuraAbility.SelfOption", self_opt_raw, default=1),
        "remove_when_target_leave": remove_when_leave,
        "remove_when_detached": remove_when_detached,
        "listen_unit_reborn_event": bool(a.get("listen_unit_reborn_event", True)),
        "interval": float(a.get("interval") or 0.0),
        "buff_keys": [str(bk) for bk in (a.get("buff_keys") or []) if bk],
        "passive_buff_keys": [str(bk) for bk in (a.get("passive_buff_keys") or []) if bk],
        "effects": [str(ef) for ef in (a.get("effects") or []) if ef],
    }
    if a.get("force_tick") is not None:
        out["force_tick"] = bool(a["force_tick"])
    if isinstance(a.get("target_options"), dict) and a["target_options"]:
        out["target_options"] = _compile_target_options(a["target_options"], enums)
    return out


def _compile_replacement_attack_v2(ra: dict[str, Any] | None, enums: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(ra, dict):
        return None
    return {
        "ability_class": str(ra.get("ability_class") or "MeleeAttack"),
        "damage_type": _enum_int(enums, "DamageType", ra.get("damage_type", "PHYSICAL"), default=1),
        "atk_scale": float(ra.get("atk_scale", 1.0)),
        "element_damage_type": _enum_int(enums, "ElementType", ra.get("element_damage_type", "NONE"), default=0),
        "ep_damage_ratio": float(ra.get("ep_damage_ratio", 0.0)),
        "additional_times": int(ra.get("additional_times", 0)),
        "trigger_delta": float(ra.get("trigger_delta", 0.1)),
        "split_damage": bool(ra.get("split_damage", False)),
        "projectile_key": str(ra.get("projectile_key") or ""),
        "anim_key": str(ra.get("anim_key") or "Attack"),
        "active_buff_keys": [str(bk) for bk in (ra.get("active_buff_keys") or []) if bk],
    }


def _compile_skill_v2(sk: dict[str, Any], enums: dict[str, Any]) -> dict[str, Any]:
    skill_class = str(sk.get("skill_class") or "CastSkill")
    ammo_count = int(sk.get("ammo_count") or 0)
    is_ammo = ammo_count > 0 or skill_class == "CastSkillWithLimitTimes" or sk.get("duration_type") in ("AMMO", 1)
    dur_type_raw = "AMMO" if is_ammo else sk.get("duration_type", "NONE")
    raw_dur = sk.get("duration")
    if raw_dur is None:
        duration = -1.0 if is_ammo else 20.0
    else:
        duration = float(raw_dur)

    sp = sk.get("sp") if isinstance(sk.get("sp"), dict) else {}
    sp_type_raw = sk["sp_type"] if "sp_type" in sk else sp.get("type", "INCREASE_WITH_TIME")
    sp_cost = int(sk["sp_cost"]) if "sp_cost" in sk else int(sp.get("cost", 35))
    init_sp = int(sk["init_sp"]) if "init_sp" in sk else int(sp.get("init", 0))
    max_charge = int(sk["max_charge"]) if "max_charge" in sk else int(sp.get("max_charge", 1))
    sp_increment = float(sk["sp_increment"]) if "sp_increment" in sk else float(sp.get("increment", 1.0))

    skill_type_int = _enum_int(enums, "SkillType", sk.get("skill_type", "MANUAL"), default=1)

    out: dict[str, Any] = {
        "slot": int(sk.get("slot") or 1),
        "id": str(sk.get("id") or ""),
        "name": str(sk.get("name") or ""),
        "description": str(sk.get("description") or ""),
        "icon_id": str(sk.get("icon_id") or ""),
        "icon_file": str(sk.get("icon_file") or ""),
        "override_token_key": str(sk.get("override_token_key") or ""),
        "skill_class": skill_class,
        "skill_type": skill_type_int,
        "sp_type": _enum_int(enums, "SpType", sp_type_raw, default=1),
        "sp_cost": sp_cost,
        "init_sp": init_sp,
        "max_charge": max_charge,
        "sp_increment": sp_increment,
        "duration_type": _enum_int(enums, "SkillDurationType", dur_type_raw, default=0),
        "duration": duration,
        "ammo_count": ammo_count,
        "can_discard_remaining": bool(sk.get("can_discard_remaining", True)),
        "check_buff_early_finish": bool(sk.get("check_buff_early_finish", False)),
        "allow_no_target": bool(sk.get("allow_no_target", True)),
        "is_overload_skill": bool(sk.get("is_overload_skill", False)),
        "play_skill_begin_anim": bool(sk.get("play_skill_begin_anim", False)),
        "switch_to_state": bool(sk.get("switch_to_state", False)),
        "check_finished_buff_when_stop_affect": bool(sk.get("check_finished_buff_when_stop_affect", False)),
        "recover_sp_if_target_dead": bool(sk.get("recover_sp_if_target_dead", True)),
        "cancel_if_search_target_failed": bool(sk.get("cancel_if_search_target_failed", False)),
        "restart_fsm_on_end": bool(sk.get("restart_fsm_on_end", False)),
        "range_id": str(sk.get("range_id") or ""),
        "buff_keys": [str(bk) for bk in (sk.get("buff_keys") or []) if bk],
        "passive_buff_keys": [str(bk) for bk in (sk.get("passive_buff_keys") or []) if bk],
        "during_buff_keys": [str(bk) for bk in (sk.get("during_buff_keys") or []) if bk],
        "after_buff_keys": [str(bk) for bk in (sk.get("after_buff_keys") or []) if bk],
        "discard_buff_keys": [str(bk) for bk in (sk.get("discard_buff_keys") or []) if bk],
        "begin_effects": [str(ef) for ef in (sk.get("begin_effects") or []) if ef],
        "blackboard": _compile_blackboard_pairs(sk.get("blackboard") or {}),
    }
    if sk.get("skill_level") is not None:
        out["skill_level"] = int(sk["skill_level"])
    sk_auras = [
        _compile_aura_v2({**a, "active_when": "skill_active"}, enums)
        for a in (sk.get("auras") or [])
        if (a.get("buff_keys") or a.get("passive_buff_keys") or a.get("effects"))
    ]
    if sk_auras:
        out["auras"] = sk_auras
    sk_pauras = [
        _compile_projectile_aura_v2({**pa, "active_when": "skill_active"}, enums)
        for pa in (sk.get("projectile_auras") or [])
    ]
    if sk_pauras:
        out["projectile_auras"] = sk_pauras
    ra = _compile_replacement_attack_v2(sk.get("replacement_attack"), enums)
    if ra:
        out["replacement_attack"] = ra
    sk_atk = _compile_attack_profile_v2(sk.get("attack_override"), enums)
    if sk_atk:
        out["attack_override"] = sk_atk
    ca = sk.get("channeling_anim")
    if isinstance(ca, dict) and (ca.get("begin_anim") or ca.get("loop_anim") or ca.get("end_anim")):
        out["channeling_anim"] = {
            "begin_anim": str(ca.get("begin_anim") or ""),
            "loop_anim": str(ca.get("loop_anim") or ""),
            "end_anim": str(ca.get("end_anim") or ""),
            "play_idle_anim_in_the_end": bool(ca.get("play_idle_anim_in_the_end", False)),
        }
    ah = sk.get("animator_hooker")
    if isinstance(ah, dict) and (ah.get("exclude_anim_keys") or ah.get("replace_anim_pairs")):
        out["animator_hooker"] = {
            "exclude_anim_keys": [str(k) for k in (ah.get("exclude_anim_keys") or []) if k],
            "replace_anim_pairs": [
                {
                    "from_anim_key": str(rp.get("from_anim_key") or ""),
                    "to_anim_key": str(rp.get("to_anim_key") or ""),
                }
                for rp in (ah.get("replace_anim_pairs") or [])
                if isinstance(rp, dict) and rp.get("from_anim_key") and rp.get("to_anim_key")
            ],
        }
    return out


def _compile_talents_v2(talents: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for t in talents or []:
        out.append({
            "id": str(t.get("id") or ""),
            "name": str(t.get("name") or ""),
            "description": str(t.get("description") or ""),
            "range_id": str(t.get("range_id") or ""),
            "token_key": str(t.get("token_key") or ""),
            "buff_keys": [str(bk) for bk in (t.get("buff_keys") or []) if bk],
        })
    return out


def _compile_external_spine_v2(es: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(es, dict):
        return None
    skel = str(es.get("skeleton_file") or "").strip()
    atlas = str(es.get("atlas_file") or "").strip()
    textures = [str(t).strip() for t in (es.get("textures") or []) if str(t).strip()]
    if not skel or not atlas or not textures:
        return None
    raw_face = es.get("default_face", "RIGHT")
    if isinstance(raw_face, int):
        default_face = raw_face
    else:
        default_face = 3 if str(raw_face).strip().upper() == "LEFT" else 1
    out: dict[str, Any] = {
        "skeleton_file": skel,
        "atlas_file": atlas,
        "textures": textures,
        "scale": float(es.get("scale", 0.01)),
        "graphic_scale": float(es.get("graphic_scale", 0.27)),
        "graphic_offset": [float(v) for v in (es.get("graphic_offset") or [0.0, -0.20, -0.06])[:3]],
        "default_face": int(default_face),
        "muzzle_pos": [float(v) for v in (es.get("muzzle_pos") or [0.0, 1.5, 0.0])[:3]],
        "hit_pos": [float(v) for v in (es.get("hit_pos") or [0.0, 1.3, 0.0])[:3]],
        "head_pos": [float(v) for v in (es.get("head_pos") or [0.0, 3.0, -0.2])[:3]],
        "straight_alpha": bool(es.get("straight_alpha", False)),
    }
    if es.get("initial_skin"):
        out["initial_skin"] = str(es["initial_skin"])
    anims = [
        {
            "anim_key": str(a.get("anim_key") or ""),
            "anim_name": str(a.get("anim_name") or ""),
            "loop": bool(a.get("loop", False)),
            "speed": float(a.get("speed", 1.0)),
            "ignore_missing": bool(a.get("ignore_missing", False)),
        }
        for a in (es.get("animations") or [])
        if isinstance(a, dict) and a.get("anim_key") and a.get("anim_name")
    ]
    if anims:
        out["animations"] = anims
    mixes = [
        {
            "source_anim_name": str(m.get("source_anim_name") or ""),
            "target_anim_name": str(m.get("target_anim_name") or ""),
            "mix_anim_name": str(m.get("mix_anim_name") or ""),
            "illegal_source_anim_name": str(m.get("illegal_source_anim_name") or ""),
            "illegal_target_anim_name": str(m.get("illegal_target_anim_name") or ""),
            "accept_all_source": bool(m.get("accept_all_source", False)),
        }
        for m in (es.get("mix_settings") or [])
        if isinstance(m, dict) and m.get("target_anim_name") and m.get("mix_anim_name")
    ]
    if mixes:
        out["mix_settings"] = mixes
    return out


def _compile_operator_v2(op: dict[str, Any], enums: dict[str, Any]) -> dict[str, Any]:
    ch = op["chassis"]
    st = op["stats"]
    all_skills = op.get("skills") or []
    compiled_skills = [_compile_skill_v2(cand, enums) for cand in all_skills]
    chosen_slot = op.get("_skill_slot")
    sk = all_skills[0] if all_skills else None
    if sk is not None and chosen_slot is not None:
        for cand in all_skills:
            if int(cand.get("slot") or 1) == int(chosen_slot):
                sk = cand
                break
    selected_slot = int(sk.get("slot") or 1) if sk is not None else 0

    talents_v2 = _compile_talents_v2(op.get("talents"))
    on_born_buffs: list[str] = []
    for bk in list(op.get("on_born_buff_keys") or []) + [bk for t in talents_v2 for bk in t["buff_keys"]]:
        if bk and bk not in on_born_buffs:
            on_born_buffs.append(str(bk))

    base_atk_v2 = _compile_attack_profile_v2(op.get("base_attack"), enums)

    auras_v2: list[dict[str, Any]] = [
        _compile_aura_v2(a, enums)
        for a in (op.get("auras") or [])
        if (a.get("buff_keys") or a.get("passive_buff_keys") or a.get("effects"))
    ]

    out: dict[str, Any] = {
        "id": str(op["id"]),
        "name": str(op.get("name") or op["id"]),
        "description": str(op.get("description") or ""),
        "trait_description": str(op.get("trait_description") or ""),
        "base_operator": str(ch.get("base_operator") or ""),
        "skin_id": str(ch.get("skin_id") or ""),
        "sub_profession_id": str(ch.get("sub_profession_id") or ""),
        "rarity": int(op.get("rarity") or 6),
        "profession": _enum_int(enums, "ProfessionCategory", ch.get("profession", "WARRIOR")),
        "position": _enum_int(enums, "BuildableType", ch.get("position", "MELEE")),
        "occupy_deploy_cnt": bool(ch.get("occupy_deploy_cnt", True)),
        "need_specify_direction": bool(ch.get("need_specify_direction", True)),
        "exclude_occupied_by_walk_enemy": bool(ch.get("exclude_occupied_by_walk_enemy", False)),
        "withdraw_cost_recover_ratio": float(ch.get("withdraw_cost_recover_ratio", 0.5)),
        "max_withdraw_cost_ratio_of_raw_cost": float(ch.get("max_withdraw_cost_ratio_of_raw_cost", 1.0)),
        "motion_mode": _enum_int(enums, "MotionMode", ch.get("motion_mode", "WALK"), default=0),
        "block_mode": _enum_int(enums, "MotionMode", ch.get("block_mode", "WALK"), default=0),
        "base_range_id": str(op.get("base_range_id") or ""),
        "selected_skill_slot": selected_slot,
        "skills": compiled_skills,
        "stats": {
            "max_hp": int(st.get("max_hp", 2000)),
            "atk": int(st.get("atk", 500)),
            "def": int(st.get("def", 500)),
            "magic_resistance": float(st.get("magic_resistance", 0.0)),
            "cost": int(st.get("cost", 18)),
            "block_cnt": int(st.get("block_cnt", 2)),
            "base_attack_time": float(st.get("base_attack_time", 1.2)),
            "attack_speed": float(st.get("attack_speed", 100.0)),
            "respawn_time": int(st.get("respawn_time", 70)),
            "taunt_level": int(st.get("taunt_level", 0)),
            "hp_recovery_per_sec": float(st.get("hp_recovery_per_sec", 0.0)),
            "sp_recovery_per_sec": float(st.get("sp_recovery_per_sec", 1.0)),
            "max_deploy_count": int(st.get("max_deploy_count", 1)),
            "stun_immune": bool(st.get("stun_immune", False)),
            "silence_immune": bool(st.get("silence_immune", False)),
            "sleep_immune": bool(st.get("sleep_immune", False)),
            "frozen_immune": bool(st.get("frozen_immune", False)),
            "levitate_immune": bool(st.get("levitate_immune", False)),
        },
        "talents": talents_v2,
        "on_born_buff_keys": on_born_buffs,
    }
    if op.get("token_key"):
        out["token_key"] = str(op["token_key"])
    if base_atk_v2:
        out["base_attack"] = base_atk_v2
    if auras_v2:
        out["auras"] = auras_v2
    op_pauras = [_compile_projectile_aura_v2(pa, enums) for pa in (op.get("projectile_auras") or [])]
    if op_pauras:
        out["projectile_auras"] = op_pauras
    ext_spine = _compile_external_spine_v2(ch.get("external_spine"))
    if ext_spine:
        out["external_spine"] = ext_spine
    if ch.get("avatar_file"):
        out["avatar_file"] = str(ch["avatar_file"])
    if ch.get("portrait_file"):
        out["portrait_file"] = str(ch["portrait_file"])
    skin_anims = [
        {
            "anim_key": str(a.get("anim_key") or ""),
            "anim_name": str(a.get("anim_name") or ""),
            "loop": bool(a.get("loop", False)),
            "speed": float(a.get("speed", 1.0)),
            "ignore_missing": bool(a.get("ignore_missing", False)),
        }
        for a in (ch.get("skin_animations") or [])
        if isinstance(a, dict) and a.get("anim_key") and a.get("anim_name")
    ]
    if skin_anims:
        out["skin_animations"] = skin_anims
    skin_mixes = [
        {
            "source_anim_name": str(m.get("source_anim_name") or ""),
            "target_anim_name": str(m.get("target_anim_name") or ""),
            "mix_anim_name": str(m.get("mix_anim_name") or ""),
            "illegal_source_anim_name": str(m.get("illegal_source_anim_name") or ""),
            "illegal_target_anim_name": str(m.get("illegal_target_anim_name") or ""),
            "accept_all_source": bool(m.get("accept_all_source", False)),
        }
        for m in (ch.get("skin_mix_settings") or [])
        if isinstance(m, dict) and m.get("target_anim_name") and m.get("mix_anim_name")
    ]
    if skin_mixes:
        out["skin_mix_settings"] = skin_mixes
    return out


def _compile_enemy_v2(en: dict[str, Any], enums: dict[str, Any]) -> dict[str, Any]:
    ch = en["chassis"]
    st = en["stats"]
    ext_spine = _compile_external_spine_v2(ch.get("external_spine"))
    side_type_index = _enum_int(enums, "SideTypeIndex", ch.get("side_type_index", "ENEMY"), default=1)
    specific_block_mask = _enum_int(enums, "SideType", ch.get("specific_block_mask", "NONE"), default=0)
    can_not_exit = bool(ch.get("can_not_exit", False))
    not_count_in_total = bool(ch.get("not_count_in_total", False))
    mark_unharmful = bool(ch.get("mark_unharmful", False))
    dont_log_in_stats = bool(ch.get("dont_log_in_stats", False))
    enemy_on_born: list[str] = []
    for bk in (en.get("on_born_buff_keys") or []):
        if bk and str(bk) not in enemy_on_born:
            enemy_on_born.append(str(bk))
    out: dict[str, Any] = {
        "id": str(en["id"]),
        "name": str(en.get("name") or en["id"]),
        "appellation": str(en.get("appellation") or "CUSTOM"),
        "description": str(en.get("description") or ""),
        "base_enemy": "" if ext_spine else str(ch.get("base_enemy") or ""),
        "enemy_tags": [str(t) for t in (ch.get("enemy_tags") or []) if t],
        "apply_way": _enum_int(enums, "SourceApplyWay", ch.get("apply_way", "MELEE")),
        "motion": _enum_int(enums, "MotionMode", ch.get("motion", "WALK")),
        "level_type": _enum_int(enums, "EnemyLevelType", ch.get("level_type", "BOSS")),
        "range_radius": float(ch.get("range_radius", -1.0)),
        "view_radius": float(ch.get("view_radius", -1.0)),
        "life_point_reduce": int(ch.get("life_point_reduce", 2)),
        "side_type_index": side_type_index,
        "specific_block_mask": specific_block_mask,
        "can_not_exit": can_not_exit,
        "not_count_in_total": not_count_in_total,
        "mark_unharmful": mark_unharmful,
        "dont_log_in_stats": dont_log_in_stats,
        "stats": {
            "max_hp": int(st.get("max_hp", 60000)),
            "atk": int(st.get("atk", 900)),
            "def": int(st.get("def", 650)),
            "magic_resistance": float(st.get("magic_resistance", 35.0)),
            "move_speed": float(st.get("move_speed", 0.55)),
            "attack_speed": float(st.get("attack_speed", 100.0)),
            "base_attack_time": float(st.get("base_attack_time", 2.4)),
            "block_cnt": int(st.get("block_cnt", 0)),
            "mass_level": int(st.get("mass_level", 6)),
            "hp_recovery_per_sec": float(st.get("hp_recovery_per_sec", 0.0)),
            "ep_damage_resistance": float(st.get("ep_damage_resistance", 0.0)),
            "ep_resistance": float(st.get("ep_resistance", 0.0)),
            "stun_immune": bool(st.get("stun_immune", False)),
            "silence_immune": bool(st.get("silence_immune", False)),
            "sleep_immune": bool(st.get("sleep_immune", False)),
            "frozen_immune": bool(st.get("frozen_immune", False)),
            "levitate_immune": bool(st.get("levitate_immune", False)),
        },
        "on_born_buff_keys": enemy_on_born,
    }
    if ext_spine:
        out["external_spine"] = ext_spine
    ba = _compile_attack_profile_v2(en.get("base_attack"), enums)
    if ba:
        out["base_attack"] = ba
    en_pauras = [_compile_projectile_aura_v2(pa, enums) for pa in (en.get("projectile_auras") or [])]
    if en_pauras:
        out["projectile_auras"] = en_pauras
    return out


def _compile_projectile_aura_v2(pa: dict[str, Any], enums: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(pa.get("id") or ""),
        "active_when": str(pa.get("active_when") or "always"),
        "radius": float(pa.get("radius") or 0.0),
        "offset": [float(x) for x in (pa.get("offset") or [0.0, 0.0, 0.0])[:3]],
        "range_id": str(pa.get("range_id") or ""),
        "target_side": _enum_int(enums, "SideType", pa.get("target_side", "ENEMY"), default=2),
        "verify_projectile_type": bool(pa.get("verify_projectile_type", False)),
        "projectile_type": int(pa.get("projectile_type") or 0),
        "graphic_exclude": bool(pa.get("graphic_exclude", False)),
        "projectile_keys": [str(k) for k in (pa.get("projectile_keys") or []) if k],
        "only_source_is_me": bool(pa.get("only_source_is_me", False)),
        "effects": [str(e) for e in (pa.get("effects") or []) if e],
        "attract_to_owner": bool(pa.get("attract_to_owner", False)),
        "eliminate_on_exit": bool(pa.get("eliminate_on_exit", False)),
        "keep_alive_if_trace_target": bool(pa.get("keep_alive_if_trace_target", False)),
        "prob_eliminate": bool(pa.get("prob_eliminate", False)),
        "eliminate_on_enter": bool(pa.get("eliminate_on_enter", True)),
        "effect_on_eliminate_pos": str(pa.get("effect_on_eliminate_pos") or ""),
        "audio_signal_when_eliminate": str(pa.get("audio_signal_when_eliminate") or ""),
    }
    if pa.get("move_scale") is not None:
        out["move_scale"] = float(pa["move_scale"])
    return out


def _compile_token_v2(tok: dict[str, Any], enums: dict[str, Any], *, default_is_trap: bool = False) -> dict[str, Any]:
    st = tok.get("stats") or {}
    is_trap = bool(tok.get("is_trap", default_is_trap))
    host_key = str(tok.get("token_or_host_key") or "")
    root_class = str(tok.get("root_class") or "Token")
    prof_int = _enum_int(enums, "ProfessionCategory", tok.get("profession", "TOKEN"), default=128)
    pos_int = _enum_int(enums, "BuildableType", tok.get("position", "ALL"), default=3)
    cat_int = _enum_int(enums, "EntityCategory", tok.get("entity_category", "DEFAULT"), default=1)
    occupy_deploy_cnt = bool(tok.get("occupy_deploy_cnt", True))
    exclude_walk_enemy = bool(tok.get("exclude_occupied_by_walk_enemy", False))
    need_specify_direction = bool(tok.get("need_specify_direction", True))
    initial_cnt = int(tok.get("initial_cnt", 1))
    max_deploy_cnt = int(tok.get("max_deploy_cnt", 1))
    raw_stack_cnt = int(tok.get("max_deck_stack_cnt", 0))
    max_deck_stack_cnt = raw_stack_cnt if raw_stack_cnt > 0 else max(1, initial_cnt)

    policy_raw = tok.get("card_policy", -1)
    if policy_raw is None:
        policy_int = -1
    elif isinstance(policy_raw, int):
        policy_int = policy_raw
    else:
        policy_int = _enum_int(enums, "Deck.Card.Policy", policy_raw, default=-1)
    side_type_int = _enum_int(enums, "SideType", tok.get("side_type", "ALLY"), default=1)

    talents_v2 = _compile_talents_v2(tok.get("talents"))
    on_born_buff_keys: list[str] = []
    for bk in list(tok.get("on_born_buff_keys") or []) + [bk for t in talents_v2 for bk in t["buff_keys"]]:
        if bk and str(bk) not in on_born_buff_keys:
            on_born_buff_keys.append(str(bk))

    auras_v2: list[dict[str, Any]] = [
        _compile_aura_v2(a, enums)
        for a in (tok.get("auras") or [])
        if (a.get("buff_keys") or a.get("passive_buff_keys") or a.get("effects"))
    ]

    out: dict[str, Any] = {
        "id": str(tok["id"]),
        "name": str(tok.get("name") or tok["id"]),
        "description": str(tok.get("description") or ""),
        "trait_description": str(tok.get("trait_description") or ""),
        "base_token": str(tok.get("base_token") or ""),
        "skin_id": str(tok.get("skin_id") or ""),
        "root_class": root_class,
        "is_trap": is_trap,
        "hidden": bool(tok.get("hidden", False)),
        "token_or_host_key": host_key,
        "recharge_only_once": bool(tok.get("recharge_only_once", True)),
        "is_infinity": bool(tok.get("is_infinity", False)),
        "withdrawable": bool(tok.get("withdrawable", True)),
        "side_type": side_type_int,
        "hit_range_id": str(tok.get("hit_range_id") or ""),
        "initial_cnt": initial_cnt,
        "profession": prof_int,
        "position": pos_int,
        "entity_category": cat_int,
        "occupy_deploy_cnt": occupy_deploy_cnt,
        "exclude_occupied_by_walk_enemy": exclude_walk_enemy,
        "need_specify_direction": need_specify_direction,
        "card_policy": policy_int,
        "max_deploy_cnt": max_deploy_cnt,
        "max_deck_stack_cnt": max_deck_stack_cnt,
        "base_range_id": str(tok.get("base_range_id") or ""),
        "stats": {
            "max_hp": int(st.get("max_hp", 2000)),
            "atk": int(st.get("atk", 0)),
            "def": int(st.get("def", 200)),
            "magic_resistance": float(st.get("magic_resistance", 10.0)),
            "cost": int(st.get("cost", 6)),
            "block_cnt": int(st.get("block_cnt", 0)),
            "base_attack_time": float(st.get("base_attack_time", 1.5)),
            "attack_speed": float(st.get("attack_speed", 100.0)),
            "respawn_time": int(st.get("respawn_time", 15)),
            "taunt_level": int(st.get("taunt_level", 0)),
            "hp_recovery_per_sec": float(st.get("hp_recovery_per_sec", 0.0)),
            "sp_recovery_per_sec": float(st.get("sp_recovery_per_sec", 1.0)),
            "max_deploy_count": int(st.get("max_deploy_count", 1)),
            "stun_immune": bool(st.get("stun_immune", False)),
            "silence_immune": bool(st.get("silence_immune", False)),
            "sleep_immune": bool(st.get("sleep_immune", False)),
            "frozen_immune": bool(st.get("frozen_immune", False)),
            "levitate_immune": bool(st.get("levitate_immune", False)),
        },
        "talents": talents_v2,
        "on_born_buff_keys": on_born_buff_keys,
    }
    if "limit_by_host_attack_range" in tok and tok["limit_by_host_attack_range"] is not None:
        out["limit_by_host_attack_range"] = bool(tok["limit_by_host_attack_range"])

    if tok.get("skill"):
        sk = tok["skill"]
        sk_compiled = _compile_skill_v2(sk, enums)
        if not sk_compiled["id"]:
            sk_compiled["id"] = f"sk_{tok['id']}"
        out["skill"] = sk_compiled
    if tok.get("base_attack"):
        ba = _compile_attack_profile_v2(tok.get("base_attack"), enums)
        if ba:
            out["base_attack"] = ba
    if auras_v2:
        out["auras"] = auras_v2
    tok_pauras = [_compile_projectile_aura_v2(pa, enums) for pa in (tok.get("projectile_auras") or [])]
    if tok_pauras:
        out["projectile_auras"] = tok_pauras
    ext_spine = _compile_external_spine_v2(tok.get("external_spine"))
    if ext_spine:
        out["external_spine"] = ext_spine
    if tok.get("avatar_file"):
        out["avatar_file"] = str(tok["avatar_file"])
    if tok.get("portrait_file"):
        out["portrait_file"] = str(tok["portrait_file"])
    skin_anims = [
        {
            "anim_key": str(a.get("anim_key") or ""),
            "anim_name": str(a.get("anim_name") or ""),
            "loop": bool(a.get("loop", False)),
            "speed": float(a.get("speed", 1.0)),
            "ignore_missing": bool(a.get("ignore_missing", False)),
        }
        for a in (tok.get("skin_animations") or [])
        if isinstance(a, dict) and a.get("anim_key") and a.get("anim_name")
    ]
    if skin_anims:
        out["skin_animations"] = skin_anims
    skin_mixes = [
        {
            "source_anim_name": str(m.get("source_anim_name") or ""),
            "target_anim_name": str(m.get("target_anim_name") or ""),
            "mix_anim_name": str(m.get("mix_anim_name") or ""),
            "illegal_source_anim_name": str(m.get("illegal_source_anim_name") or ""),
            "illegal_target_anim_name": str(m.get("illegal_target_anim_name") or ""),
            "accept_all_source": bool(m.get("accept_all_source", False)),
        }
        for m in (tok.get("skin_mix_settings") or [])
        if isinstance(m, dict) and m.get("target_anim_name") and m.get("mix_anim_name")
    ]
    if skin_mixes:
        out["skin_mix_settings"] = skin_mixes
    return out


def build_native_manifest_v2(
    *,
    operator_bundles: list[dict[str, Any]] | None = None,
    token_bundles: list[dict[str, Any]] | None = None,
    trap_bundles: list[dict[str, Any]] | None = None,
    enemy_bundles: list[dict[str, Any]] | None = None,
    scripts: list[dict[str, str]] | None = None,
    stage_mechanics: dict[str, Any] | None = None,
    external_assets: dict[str, str | dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Emit a single canonical `ark-custom-manifest-v2` JSON payload for pure-C++ + QuickJS-NG execution."""
    action_schemas = load_action_schemas()
    enums = load_enum_schemas()

    ranges: list[dict[str, Any]] = []
    seen_ranges: set[str] = set()
    custom_elements: list[dict[str, Any]] = []
    seen_elements: set[str] = set()
    custom_effects: list[dict[str, Any]] = []
    seen_custom_effects: set[str] = set()
    buffs: list[dict[str, Any]] = []
    seen_buffs: set[str] = set()
    operators: list[dict[str, Any]] = []
    tokens: list[dict[str, Any]] = []
    traps: list[dict[str, Any]] = []
    seen_token_ids: set[str] = set()
    enemies: list[dict[str, Any]] = []
    seen_enemy_ids: set[str] = set()
    compiled_scripts: list[dict[str, str]] = []

    preload_effects: set[str] = set()
    preload_projectiles: set[str] = set()
    preload_enemies: set[str] = set()
    preload_skins: set[str] = set()
    merged_external_assets: dict[str, dict[str, str]] = {}

    def _merge_external(raw_ext: Any) -> None:
        if not isinstance(raw_ext, dict):
            return
        for logical_path, entry in raw_ext.items():
            if not logical_path:
                continue
            if isinstance(entry, str) and entry:
                merged_external_assets[str(logical_path)] = {"bundle_path": entry, "asset_name": ""}
            elif isinstance(entry, dict) and entry.get("bundle_path"):
                merged_external_assets[str(logical_path)] = {
                    "bundle_path": str(entry["bundle_path"]),
                    "asset_name": str(entry.get("asset_name") or ""),
                }

    def _scan_node_preload(nd: dict[str, Any]) -> None:
        for f in nd.get("fields") or []:
            if not isinstance(f, dict):
                continue
            kind = f.get("kind")
            fname = str(f.get("name") or "")
            if kind == "string":
                sval = str(f.get("s") or "").strip()
                if sval:
                    low = fname.lower()
                    if "enemykey" in low:
                        preload_enemies.add(sval)
                    elif "effectkey" in low:
                        preload_effects.add(sval)
                    elif "projectilekey" in low:
                        preload_projectiles.add(sval)
            elif kind == "action_node" and isinstance(f.get("node"), dict):
                _scan_node_preload(f["node"])
            elif kind == "action_node_array" and isinstance(f.get("nodes"), list):
                for child in f["nodes"]:
                    if isinstance(child, dict):
                        _scan_node_preload(child)

    def _add_custom_element(ce: dict[str, Any]) -> None:
        ek = str(ce.get("key") or "").strip()
        if not ek or ek in seen_elements:
            return
        seen_elements.add(ek)
        fb = float(ce.get("break_damage") or 0.0)
        entry: dict[str, Any] = {
            "key": ek,
            "char_break_duration": float(ce.get("char_break_duration", 10.0)),
            "enemy_break_duration": float(ce.get("enemy_break_duration", 10.0)),
            "char_break_buffs": list(ce.get("char_break_buffs") or []),
            "enemy_break_buffs": list(ce.get("enemy_break_buffs") or []),
            "max_ep_override": float(ce.get("max_ep_override") or 0.0),
            "char_break_damage": float(ce["char_break_damage"]) if ce.get("char_break_damage") is not None else fb,
            "enemy_break_damage": float(ce["enemy_break_damage"]) if ce.get("enemy_break_damage") is not None else fb,
            "break_damage_type": _enum_int(enums, "DamageType", ce.get("break_damage_type", "ELEMENT"), default=5),
            "healable": bool(ce.get("healable", True)),
            "natural_recovery": bool(ce.get("natural_recovery", True)),
            "respect_ep_resistance": bool(ce.get("respect_ep_resistance", True)),
        }
        if ce.get("ui_color") is not None:
            entry["ui_color"] = ce["ui_color"]
        if ce.get("ui_break_color") is not None:
            entry["ui_break_color"] = ce["ui_break_color"]
        if str(ce.get("ui_icon_path") or "").strip():
            entry["ui_icon_path"] = str(ce["ui_icon_path"]).strip()
        custom_elements.append(entry)

    def _add_custom_effect(cef: dict[str, Any]) -> None:
        ek = str(cef.get("effect_key") or "").strip()
        sk = str(cef.get("source_effect_key") or "").strip()
        if not ek or not sk or ek in seen_custom_effects:
            return
        seen_custom_effects.add(ek)
        preload_effects.add(sk)
        tint_raw = cef.get("tint")
        tint = [float(x) for x in tint_raw[:4]] if isinstance(tint_raw, list) and len(tint_raw) >= 3 else [1.0, 1.0, 1.0, 1.0]
        if len(tint) == 3:
            tint.append(1.0)
        custom_effects.append({
            "effect_key": ek,
            "source_effect_key": sk,
            "desaturate": float(cef.get("desaturate", 0.0)),
            "tint": tint,
            "brightness": float(cef.get("brightness", 1.0)),
            "grade_textures": bool(cef.get("grade_textures", True)),
            "sub_effect_overrides": {
                str(k): str(v) for k, v in (cef.get("sub_effect_overrides") or {}).items() if str(k)
            },
        })

    def _add_tok_or_trap(item: dict[str, Any], *, default_is_trap: bool) -> None:
        tid = str(item["id"])
        if tid in seen_token_ids:
            return
        seen_token_ids.add(tid)
        item = dict(item)
        extra_ranges: list[dict[str, Any]] = list(item.get("custom_ranges") or [])
        br = item.get("base_range")
        if isinstance(br, dict):
            if br.get("mode") == "grid" and br.get("grids"):
                rid = f"range_{tid}_base"
                item["base_range_id"] = rid
                extra_ranges.append({"id": rid, "grids": br["grids"]})
            elif br.get("range_id"):
                item["base_range_id"] = str(br["range_id"])
        if isinstance(item.get("skill"), dict):
            sk_copy = dict(item["skill"])
            sr = sk_copy.get("range")
            if isinstance(sr, dict):
                if sr.get("mode") == "grid" and sr.get("grids"):
                    rid = f"range_{tid}_sk"
                    sk_copy["range_id"] = rid
                    extra_ranges.append({"id": rid, "grids": sr["grids"]})
                elif sr.get("range_id"):
                    sk_copy["range_id"] = str(sr["range_id"])
            item["skill"] = sk_copy
        for r in extra_ranges:
            rid = str(r["id"])
            if rid not in seen_ranges:
                seen_ranges.add(rid)
                grids = [
                    [int(g["row"]), int(g["col"])] if isinstance(g, dict) else [int(g[0]), int(g[1])]
                    for g in (r.get("grids") or [])
                ]
                ranges.append({"id": rid, "grids": grids})
        for b in item.get("custom_buffs") or []:
            bk = str(b["buff_key"])
            if bk not in seen_buffs:
                seen_buffs.add(bk)
                buffs.append(_compile_buff_v2(b, action_schemas, enums))
        compiled = _compile_token_v2(item, enums, default_is_trap=default_is_trap)
        if compiled["is_trap"]:
            traps.append(compiled)
        else:
            tokens.append(compiled)
        if item.get("script"):
            compiled_scripts.append({"id": tid, "source": str(item["script"])})

    def _add_enemy(en: dict[str, Any]) -> None:
        eid_key = str(en["id"])
        if eid_key in seen_enemy_ids:
            return
        seen_enemy_ids.add(eid_key)
        _merge_external(en.get("external_assets"))
        ab_deps = en.get("ab_dependencies") or {}
        for ef in list(en.get("extra_effects") or []) + list(ab_deps.get("extra_effects") or []):
            if str(ef).strip():
                preload_effects.add(str(ef).strip())
        for pk in list(en.get("extra_projectiles") or []) + list(ab_deps.get("extra_projectiles") or []):
            if str(pk).strip():
                preload_projectiles.add(str(pk).strip())
        for eid in list(en.get("extra_enemies") or []) + list(ab_deps.get("summon_enemies") or []) + list(ab_deps.get("extra_enemies") or []):
            if str(eid).strip():
                preload_enemies.add(str(eid).strip())
        for ce in en.get("custom_elements") or []:
            _add_custom_element(ce)
        for cef in en.get("custom_effects") or []:
            _add_custom_effect(cef)
        for r in en.get("custom_ranges") or []:
            rid = str(r["id"])
            if rid not in seen_ranges:
                seen_ranges.add(rid)
                grids = [
                    [int(g["row"]), int(g["col"])] if isinstance(g, dict) else [int(g[0]), int(g[1])]
                    for g in (r.get("grids") or [])
                ]
                ranges.append({"id": rid, "grids": grids})
        for b in en.get("custom_buffs") or []:
            bk = str(b["buff_key"])
            if bk not in seen_buffs:
                seen_buffs.add(bk)
                buffs.append(_compile_buff_v2(b, action_schemas, enums))
        enemies.append(_compile_enemy_v2(en, enums))
        for tk in en.get("tokens") or []:
            _add_tok_or_trap(dict(tk), default_is_trap=bool(tk.get("is_trap", False)))
        if en.get("script"):
            compiled_scripts.append({"id": str(en["id"]), "source": str(en["script"])})

    for op in operator_bundles or []:
        _merge_external(op.get("external_assets"))
        ab_deps = op.get("ab_dependencies") or {}
        for ef in list(op.get("extra_effects") or []) + list(ab_deps.get("extra_effects") or []):
            if str(ef).strip():
                preload_effects.add(str(ef).strip())
        for pk in list(op.get("extra_projectiles") or []) + list(ab_deps.get("extra_projectiles") or []):
            if str(pk).strip():
                preload_projectiles.add(str(pk).strip())
        for eid in list(op.get("extra_enemies") or []) + list(ab_deps.get("extra_enemies") or []):
            if str(eid).strip():
                preload_enemies.add(str(eid).strip())
        for sk_id in ab_deps.get("extra_skins") or []:
            sk_s = str(sk_id).strip()
            if sk_s:
                preload_skins.add(sk_s)
        for ce in op.get("custom_elements") or []:
            _add_custom_element(ce)
        for cef in op.get("custom_effects") or []:
            _add_custom_effect(cef)
        for r in op.get("custom_ranges") or []:
            rid = str(r["id"])
            if rid not in seen_ranges:
                seen_ranges.add(rid)
                grids = [
                    [int(g["row"]), int(g["col"])] if isinstance(g, dict) else [int(g[0]), int(g[1])]
                    for g in (r.get("grids") or [])
                ]
                ranges.append({"id": rid, "grids": grids})
        for b in op.get("custom_buffs") or []:
            bk = str(b["buff_key"])
            if bk not in seen_buffs:
                seen_buffs.add(bk)
                buffs.append(_compile_buff_v2(b, action_schemas, enums))
        operators.append(_compile_operator_v2(op, enums))
        for tr in op.get("traps") or []:
            host_k = tr.get("token_or_host_key") or op["id"]
            _add_tok_or_trap({**tr, "token_or_host_key": host_k}, default_is_trap=True)
        for tk in op.get("tokens") or []:
            host_k = tk.get("token_or_host_key") or op["id"]
            _add_tok_or_trap({**tk, "token_or_host_key": host_k}, default_is_trap=False)
        for en_owned in op.get("enemies") or []:
            _add_enemy(en_owned)
        if op.get("script"):
            compiled_scripts.append({"id": str(op["id"]), "source": str(op["script"])})

    for tok in token_bundles or []:
        _add_tok_or_trap(tok, default_is_trap=False)

    for tr in trap_bundles or []:
        _add_tok_or_trap(tr, default_is_trap=True)

    for en in enemy_bundles or []:
        _add_enemy(en)

    for sc in scripts or []:
        if sc and sc.get("source"):
            compiled_scripts.append({"id": str(sc.get("id") or "custom"), "source": str(sc["source"])})

    _merge_external(external_assets)

    # Auto-aggregate preload closure from all compiled buffs, operators, skills, auras, tokens, traps, enemies
    for b in buffs:
        if b.get("effect_key"):
            preload_effects.add(str(b["effect_key"]))
        if b.get("override_effect_key"):
            preload_effects.add(str(b["override_effect_key"]))
        for nodes in (b.get("events") or {}).values():
            for nd in nodes or []:
                _scan_node_preload(nd)

    def _collect_attack_proj(ap: dict[str, Any] | None) -> None:
        if not isinstance(ap, dict):
            return
        if ap.get("projectile_key"):
            preload_projectiles.add(str(ap["projectile_key"]))
        if isinstance(ap.get("combat_attack"), dict):
            _collect_attack_proj(ap["combat_attack"])

    def _collect_skill_preload(sk: dict[str, Any] | None) -> None:
        if not isinstance(sk, dict):
            return
        for ef in sk.get("begin_effects") or []:
            if ef:
                preload_effects.add(str(ef))
        for au in sk.get("auras") or []:
            for ef in au.get("effects") or []:
                if ef:
                    preload_effects.add(str(ef))
        for pa in sk.get("projectile_auras") or []:
            for ef in pa.get("effects") or []:
                if ef:
                    preload_effects.add(str(ef))
            if pa.get("effect_on_eliminate_pos"):
                preload_effects.add(str(pa["effect_on_eliminate_pos"]))
        _collect_attack_proj(sk.get("attack_override"))
        ra = sk.get("replacement_attack")
        if isinstance(ra, dict) and ra.get("projectile_key"):
            preload_projectiles.add(str(ra["projectile_key"]))

    for op_v2 in operators:
        if not op_v2.get("external_spine"):
            skin_or_base = str(op_v2.get("skin_id") or op_v2.get("base_operator") or "").strip()
            if skin_or_base:
                preload_skins.add(skin_or_base)
        _collect_attack_proj(op_v2.get("base_attack"))
        for au in op_v2.get("auras") or []:
            for ef in au.get("effects") or []:
                if ef:
                    preload_effects.add(str(ef))
        for sk in op_v2.get("skills") or []:
            _collect_skill_preload(sk)

    for t_v2 in tokens + traps:
        if not t_v2.get("external_spine"):
            skin_or_base = str(t_v2.get("skin_id") or t_v2.get("base_token") or "").strip()
            if skin_or_base:
                preload_skins.add(skin_or_base)
        _collect_attack_proj(t_v2.get("base_attack"))
        for au in t_v2.get("auras") or []:
            for ef in au.get("effects") or []:
                if ef:
                    preload_effects.add(str(ef))
        _collect_skill_preload(t_v2.get("skill"))

    for en_v2 in enemies:
        _collect_attack_proj(en_v2.get("base_attack"))
        for pa in en_v2.get("projectile_auras") or []:
            for ef in pa.get("effects") or []:
                if ef:
                    preload_effects.add(str(ef))
            if pa.get("effect_on_eliminate_pos"):
                preload_effects.add(str(pa["effect_on_eliminate_pos"]))
        if en_v2.get("base_enemy") and not en_v2.get("external_spine"):
            preload_enemies.add(str(en_v2["base_enemy"]))
    preload_enemies -= seen_enemy_ids
    preload_effects -= seen_custom_effects

    manifest: dict[str, Any] = {
        "schema": "ark-custom-manifest-v2",
        "preload": {
            "effects": sorted(preload_effects),
            "projectiles": sorted(preload_projectiles),
            "enemies": sorted(preload_enemies),
            "skins": sorted(preload_skins),
        },
        "external_assets": merged_external_assets,
        "ranges": ranges,
        "custom_elements": custom_elements,
        "custom_effects": custom_effects,
        "buffs": buffs,
        "operators": operators,
        "tokens": tokens,
        "traps": traps,
        "enemies": enemies,
        "scripts": compiled_scripts,
    }
    if stage_mechanics is not None:
        manifest["stage_mechanics"] = stage_mechanics
    return manifest
