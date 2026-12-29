"""CustomBuffSpec compiler (39-field Torappu.BuffData) and official BuffDB dependency detector."""

from __future__ import annotations

import re
from typing import Any

from arkbattle.custom_ops.action_expander import expand_action_block
from arkbattle.custom_ops.chassis_catalog import load_official_buff_keys
from arkbattle.custom_ops.enums import get_enum_table, resolve_enum_value
from arkbattle.custom_ops.spec import CustomBuffSpec

_SCRIPT_STRING_LITERAL_RE = re.compile(r"""(?:'([^'\\\n]{1,128})'|"([^"\\\n]{1,128})"|`([^`\\\n$]{1,128})`)""")


def compile_custom_buffs(
    buff_specs: list[CustomBuffSpec],
    action_schemas: dict[str, Any],
    enum_schemas: dict[str, Any],
    errors: list[str],
    warnings: list[str],
    *,
    seen_buff_keys: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Validate and compile full 39-field ``Torappu.BuffData`` + 6-field ``AttributeModifierData`` + 5-field ``AttributeModifier``."""
    ev_vals = get_enum_table(enum_schemas, "Buff.Event")
    compiled_buffs: list[dict[str, Any]] = []
    seen = seen_buff_keys if seen_buff_keys is not None else set()

    for cb in buff_specs:
        if cb.buff_key in seen:
            errors.append(f"duplicate custom buff key '{cb.buff_key}'")
            continue
        seen.add(cb.buff_key)

        try:
            sr_name, _ = resolve_enum_value(enum_schemas, "BuffData.StatusResistable", cb.status_resistable)
        except ValueError as exc:
            errors.append(f"buff {cb.buff_key}.status_resistable: {exc}")
            sr_name = "AUTOMATIC"

        try:
            ov_name, _ = resolve_enum_value(enum_schemas, "BuffData.OverrideType", cb.override_type)
        except ValueError as exc:
            errors.append(f"buff {cb.buff_key}.override_type: {exc}")
            ov_name = "UNIQUE"

        try:
            prio_name, _ = resolve_enum_value(enum_schemas, "BuffData.OnEventPriority", cb.on_event_priority)
        except ValueError as exc:
            errors.append(f"buff {cb.buff_key}.on_event_priority: {exc}")
            prio_name = "DEFAULT"

        try:
            life_name, _ = resolve_enum_value(enum_schemas, "LifeType", cb.life_time_type)
        except ValueError as exc:
            errors.append(f"buff {cb.buff_key}.life_time_type: {exc}")
            life_name = "INFINITY"

        if life_name == "LIMITED" and cb.life_time <= 0 and not cb.duration_key:
            warnings.append(f"buff {cb.buff_key}: LIMITED life_time_type with life_time={cb.life_time} and no duration_key")

        tpl_k = (cb.template_key or "").strip()
        if tpl_k and tpl_k != cb.buff_key and tpl_k != "empty" and (cb.events or (cb.effect_key or "").strip()):
            errors.append(
                f"buff {cb.buff_key}: cannot set external template_key='{tpl_k}' together with custom "
                "events or effect_key (no silent template overwrite); leave template_key empty to synthesize a dedicated template"
            )

        trig_life_name: str | None = None
        if cb.trigger_life_type is not None:
            try:
                trig_life_name, _ = resolve_enum_value(enum_schemas, "LifeType", cb.trigger_life_type)
            except ValueError as exc:
                errors.append(f"buff {cb.buff_key}.trigger_life_type: {exc}")

        c_attrs = []
        for am in cb.attr_modifiers:
            try:
                attr_name, _ = resolve_enum_value(enum_schemas, "AttributeType", am.attribute_type)
            except ValueError as exc:
                errors.append(f"buff {cb.buff_key}.attr_modifiers: {exc}")
                continue
            try:
                fi_name, _ = resolve_enum_value(
                    enum_schemas, "AttributeModifierData.AttributeModifier.FormulaItemType", am.formula_item
                )
            except ValueError as exc:
                errors.append(f"buff {cb.buff_key}.attr_modifiers ({attr_name}): {exc}")
                continue

            if not am.load_from_blackboard:
                if attr_name in ("ATK", "DEF", "MAX_HP") and fi_name == "MULTIPLIER" and abs(am.value) > 10.0:
                    warnings.append(
                        f"buff {cb.buff_key}: {attr_name} MULTIPLIER={am.value} looks like percent instead of ratio (e.g. 1.2 for +120%)"
                    )
                if attr_name in ("ATK", "DEF", "MAX_HP") and fi_name == "ADDITION" and 0 < abs(am.value) < 3.0:
                    warnings.append(
                        f"buff {cb.buff_key}: {attr_name} ADDITION={am.value} is tiny; did you mean formula_item='MULTIPLIER'?"
                    )
                if attr_name == "ATTACK_SPEED" and fi_name == "MULTIPLIER":
                    warnings.append(
                        f"buff {cb.buff_key}: ATTACK_SPEED usually uses formula_item='ADDITION' (e.g. +60 ASPD), not MULTIPLIER"
                    )

            c_attrs.append({
                "attribute_type": attr_name,
                "formula_item": fi_name,
                "value": float(am.value),
                "load_from_blackboard": bool(am.load_from_blackboard),
                "fetch_base_value_from_source_entity": bool(am.fetch_base_value_from_source_entity),
            })

        def _compile_enum_list(items: list[str | int], ename: str, field_label: str) -> list[dict[str, Any]]:
            res_list: list[dict[str, Any]] = []
            for item in items:
                try:
                    nm, iv = resolve_enum_value(enum_schemas, ename, item)
                    res_list.append({"name": nm, "int": iv})
                except ValueError as exc:
                    errors.append(f"buff {cb.buff_key}.{field_label}: {exc}")
            return res_list

        c_abns = _compile_enum_list(cb.abnormal_flags, "AbnormalFlag", "abnormal_flags")
        c_imms = _compile_enum_list(cb.abnormal_immunes, "AbnormalFlag", "abnormal_immunes")
        c_antis = _compile_enum_list(cb.abnormal_antis, "AbnormalFlag", "abnormal_antis")
        c_combos = _compile_enum_list(cb.abnormal_combos, "AbnormalCombo", "abnormal_combos")
        c_combo_imms = _compile_enum_list(cb.abnormal_combo_immunes, "AbnormalCombo", "abnormal_combo_immunes")

        bb = dict(cb.blackboard)
        c_events: dict[str, list[dict[str, Any]]] = {}
        for ev_name, blocks in cb.events.items():
            if ev_name not in ev_vals:
                errors.append(f"buff {cb.buff_key}: invalid Buff.Event '{ev_name}'")
                continue
            expanded: list[dict[str, Any]] = []
            has_filter = any(
                b.get("kind") == "filter_damage_type"
                or (b.get("kind") == "raw_node" and b.get("node_type") == "FilterDamageModifer")
                for b in blocks
            )
            for bidx, blk in enumerate(blocks):
                nodes = expand_action_block(
                    blk, bb, action_schemas, enum_schemas, errors, warnings, f"buff {cb.buff_key}.{ev_name}[{bidx}]", ev_name=ev_name
                )
                if ev_name in ("ON_TAKE_DAMAGE", "ON_OUTPUT_DAMAGE"):
                    for nd in nodes:
                        if nd["node_type"] in ("FixedValueDamage", "AdvancedApplyDamage"):
                            tgt_v = (nd["fields"].get("_targetType") or {}).get("value")
                            if tgt_v == "BUFF_OWNER" and not nd["fields"].get("_skipModifierEvent"):
                                warnings.append(f"buff {cb.buff_key}.{ev_name}: self-damage without skip_modifier_event may recurse")
                if ev_name == "ON_AFTER_OUTPUT_DAMAGE":
                    for nd in nodes:
                        if nd["node_type"] in ("FixedValueDamage", "AdvancedApplyDamage"):
                            if not nd["fields"].get("_skipModifierEvent") and not has_filter:
                                warnings.append(
                                    f"buff {cb.buff_key}.{ev_name}: {nd['node_type']} without skip_modifier_event=True or "
                                    "filter_damage_type will double-proc on its own damage"
                                )
                expanded.extend(nodes)
            if expanded:
                c_events[ev_name] = expanded

        compiled_buffs.append({
            "buff_key": cb.buff_key,
            "load_from_db": bool(cb.load_from_db),
            "is_durable_buff": bool(cb.is_durable_buff),
            "is_damage_missable": bool(cb.is_damage_missable),
            "is_silenceable": bool(cb.is_silenceable),
            "is_stunnable": bool(cb.is_stunnable),
            "is_freezable": bool(cb.is_freezable),
            "is_levitatable": bool(cb.is_levitatable),
            "is_ground_boundable": bool(cb.is_ground_boundable),
            "status_resistable": sr_name,
            "template_key": cb.template_key,
            "effect_key": cb.effect_key,
            "disable_override": bool(cb.disable_override),
            "override_key": cb.override_key,
            "override_type": ov_name,
            "max_stack_cnt": int(cb.max_stack_cnt),
            "refresh_remaining_time_when_stack_max": bool(cb.refresh_remaining_time_when_stack_max),
            "clear_all_stack_cnt_when_time_up": bool(cb.clear_all_stack_cnt_when_time_up),
            "max_valid_stack_cnt": int(cb.max_valid_stack_cnt),
            "independent_character_source": bool(cb.independent_character_source),
            "override_effect_key": cb.override_effect_key,
            "override_on_event_priority": bool(cb.override_on_event_priority),
            "on_event_priority": prio_name,
            "audio_signal": cb.audio_signal,
            "life_time_type": life_name,
            "take_snapshot_when_extend": bool(cb.take_snapshot_when_extend),
            "duration_key": cb.duration_key,
            "remaining_time_key": cb.remaining_time_key,
            "life_time": float(cb.life_time),
            "trigger_life_type": trig_life_name,
            "trigger_cnt": int(cb.trigger_cnt),
            "trigger_interval": float(cb.trigger_interval) if cb.trigger_interval is not None else None,
            "wait_first_trigger_interval": bool(cb.wait_first_trigger_interval),
            "first_trigger_interval": float(cb.first_trigger_interval) if cb.first_trigger_interval is not None else None,
            "priority": int(cb.priority),
            "priority_bb_keys": list(cb.priority_bb_keys),
            "strip_blackboard_params_with_buff_key": bool(cb.strip_blackboard_params_with_buff_key),
            "enable_init_direction_from_source": bool(cb.enable_init_direction_from_source),
            "attr_modifiers": c_attrs,
            "abnormal_flags": c_abns,
            "abnormal_immunes": c_imms,
            "abnormal_antis": c_antis,
            "abnormal_combos": c_combos,
            "abnormal_combo_immunes": c_combo_imms,
            "blackboard": bb,
            "events": c_events,
        })

    return compiled_buffs


def detect_official_buff_dependencies(
    *,
    compiled_buffs: list[dict[str, Any]],
    referenced_buff_keys: list[str],
    script_source: str = "",
    script_ast: dict[str, Any] | None = None,
    declared_custom_buff_keys: set[str] | None = None,
) -> list[str]:
    """Generically scan all buff keys, ActionNodes, blackboards, and script string literals against official ``buff_table.json``."""
    official = load_official_buff_keys()
    if not official:
        return []

    custom_keys = declared_custom_buff_keys or set()
    candidates: set[str] = set()

    def _scan_value(val: Any) -> None:
        if isinstance(val, str):
            if val in official:
                candidates.add(val)
        elif isinstance(val, list):
            for item in val:
                _scan_value(item)
        elif isinstance(val, dict):
            for k, v in val.items():
                if k in ("__enum__", "node_type"):
                    continue
                _scan_value(v)

    for bk in referenced_buff_keys:
        if bk in official:
            candidates.add(bk)

    for cb in compiled_buffs:
        if cb.get("load_from_db") and cb.get("buff_key") in official:
            candidates.add(str(cb["buff_key"]))
        if cb.get("template_key") in official:
            candidates.add(str(cb["template_key"]))
        _scan_value(cb.get("blackboard") or {})
        for nodes in (cb.get("events") or {}).values():
            for nd in nodes or []:
                _scan_value(nd.get("fields") or {})

    if script_ast and script_ast.get("ok"):
        for bk in (script_ast.get("xrefs") or {}).get("buffKeys") or []:
            if bk in official:
                candidates.add(str(bk))

    if script_source:
        for m in _SCRIPT_STRING_LITERAL_RE.finditer(script_source):
            lit = m.group(1) or m.group(2) or m.group(3)
            if lit and lit in official:
                candidates.add(lit)

    load_from_db_keys = {str(b["buff_key"]) for b in compiled_buffs if b.get("load_from_db")}
    result = [
        k for k in candidates
        if (k not in custom_keys) or (k in load_from_db_keys)
    ]
    return sorted(result)


__all__ = [
    "compile_custom_buffs",
    "detect_official_buff_dependencies",
]
