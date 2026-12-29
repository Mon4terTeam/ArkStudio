"""L1 ActionNode shorthand & L2a raw ActionNode schema expander."""

from __future__ import annotations

import hashlib
from typing import Any

from arkbattle.custom_ops.enums import (
    DAMAGE_MASK_MAP,
    extract_array_elem_type,
    get_enum_table,
    normalize_target_options,
    resolve_enum_value,
)

_APPLY_BUFF_ALLOWED_KEYS = frozenset({
    "kind",
    "buff_key",
    "target",
    "is_derived",
    "load_from_blackboard",
    "finish_with_parent",
    "_buffKey",
    "_buffOwner",
    "_isDerivedBuff",
    "_loadFromBlackboard",
    "_finishDerivedBuffIfParentFinish",
})


def expand_action_block(
    blk: dict[str, Any],
    buff_bb: dict[str, Any],
    action_schemas: dict[str, Any],
    enum_schemas: dict[str, Any],
    errors: list[str],
    warnings: list[str],
    ctx: str,
    ev_name: str = "",
) -> list[dict[str, Any]]:
    """Expand one L1 direct ActionNode shorthand or L2a raw_node into native ActionNode descriptors."""
    kind = str(blk.get("kind") or "")
    out: list[dict[str, Any]] = []
    default_dmg_target = (
        "MODIFIER_TARGET"
        if ev_name in ("ON_AFTER_OUTPUT_DAMAGE", "ON_OUTPUT_DAMAGE", "ON_AFTER_OUTPUT_ELEMENT_DAMAGE")
        else "TARGET"
    )

    def _checked_enum(enum_name: str, raw_val: Any, field_label: str, fallback: str) -> dict[str, Any]:
        try:
            cname, iv = resolve_enum_value(enum_schemas, enum_name, raw_val)
            return {"__enum__": enum_name, "value": cname, "int": iv}
        except ValueError as exc:
            errors.append(f"{ctx}.{field_label}: {exc}")
            return {"__enum__": enum_name, "value": fallback}

    def _checked_damage_mask(raw_val: Any) -> tuple[str, dict[str, Any]]:
        dm_raw = str(raw_val or "ALL").upper()
        if dm_raw in DAMAGE_MASK_MAP:
            dm = DAMAGE_MASK_MAP[dm_raw]
            return dm_raw, _checked_enum("DamageTypeMask", dm, "damage_mask", "ANY_ATTACK")
        return dm_raw, _checked_enum("DamageTypeMask", dm_raw, "damage_mask", "ANY_ATTACK")

    if kind == "raw_node":
        nt = str(blk.get("node_type") or "")
        if nt not in action_schemas:
            errors.append(f"{ctx}: unknown raw ActionNode '{nt}'")
            return []
        nd = action_schemas[nt]
        valid_fields = {f["name"]: f for f in nd["fields"]}
        fields = dict(blk.get("fields") or {})
        compiled_fields: dict[str, Any] = {}
        for fn, fv in fields.items():
            if fn not in valid_fields:
                errors.append(f"{ctx} ({nt}): unknown field '{fn}'; valid fields: {sorted(valid_fields.keys())[:15]}")
                continue
            fmeta = valid_fields[fn]
            ftype = str(fmeta.get("type") or "")

            if isinstance(fv, dict) and "__enum__" in fv:
                try:
                    cname, iv = resolve_enum_value(enum_schemas, str(fv["__enum__"]), fv["value"])
                    compiled_fields[fn] = {"__enum__": str(fv["__enum__"]), "value": cname, "int": iv}
                except ValueError as exc:
                    errors.append(f"{ctx} ({nt}.{fn}): {exc}")
                continue
            if isinstance(fv, dict) and "__buff_key__" in fv:
                bk = str(fv["__buff_key__"] or "")
                if not bk:
                    errors.append(f"{ctx} ({nt}.{fn}): __buff_key__ cannot be empty")
                else:
                    compiled_fields[fn] = {"__buff_key__": bk}
                continue
            if isinstance(fv, dict) and "__buff_keys__" in fv:
                bks = fv["__buff_keys__"]
                if not isinstance(bks, list):
                    errors.append(f"{ctx} ({nt}.{fn}): __buff_keys__ must be list[str]")
                else:
                    compiled_fields[fn] = {"__buff_keys__": [str(x) for x in bks]}
                continue
            if isinstance(fv, dict) and "__target_options__" in fv:
                to_raw = fv["__target_options__"]
                if not isinstance(to_raw, dict):
                    errors.append(f"{ctx} ({nt}.{fn}): __target_options__ must be a dict")
                else:
                    compiled_fields[fn] = {
                        "__target_options__": normalize_target_options(to_raw, enum_schemas, errors, f"{ctx} ({nt}.{fn})")
                    }
                continue

            if ftype == "ActionNode":
                if fv is None:
                    continue
                if not isinstance(fv, dict):
                    errors.append(f"{ctx} ({nt}.{fn}): ActionNode field must be an action block dict")
                    continue
                child_blk = dict(fv)
                if "kind" not in child_blk and "node_type" in child_blk:
                    child_blk["kind"] = "raw_node"
                expanded_child = expand_action_block(
                    child_blk,
                    buff_bb,
                    action_schemas,
                    enum_schemas,
                    errors,
                    warnings,
                    f"{ctx} ({nt}.{fn})",
                    ev_name=ev_name,
                )
                if len(expanded_child) == 1:
                    compiled_fields[fn] = expanded_child[0]
                elif len(expanded_child) > 1:
                    errors.append(
                        f"{ctx} ({nt}.{fn}): ActionNode field expects 1 compiled node, got {len(expanded_child)}"
                    )
                continue
            if ftype in ("ActionNode[]", "List<ActionNode>"):
                if fv is None:
                    compiled_fields[fn] = []
                    continue
                if not isinstance(fv, list):
                    errors.append(f"{ctx} ({nt}.{fn}): {ftype} field must be a list of action block dicts")
                    continue
                compiled_children: list[dict[str, Any]] = []
                for cidx, child in enumerate(fv):
                    if not isinstance(child, dict):
                        errors.append(f"{ctx} ({nt}.{fn}[{cidx}]): child action must be a dict")
                        continue
                    child_blk = dict(child)
                    if "kind" not in child_blk and "node_type" in child_blk:
                        child_blk["kind"] = "raw_node"
                    compiled_children.extend(
                        expand_action_block(
                            child_blk,
                            buff_bb,
                            action_schemas,
                            enum_schemas,
                            errors,
                            warnings,
                            f"{ctx} ({nt}.{fn}[{cidx}])",
                            ev_name=ev_name,
                        )
                    )
                compiled_fields[fn] = compiled_children
                continue
            if ftype == "BuffData" and isinstance(fv, str):
                compiled_fields[fn] = {"__buff_key__": fv}
                continue
            if ftype in ("BuffData[]", "List<BuffData>") and isinstance(fv, list):
                compiled_fields[fn] = {"__buff_keys__": [str(x) for x in fv]}
                continue
            if ftype == "TargetOptions" and isinstance(fv, dict):
                compiled_fields[fn] = {
                    "__target_options__": normalize_target_options(fv, enum_schemas, errors, f"{ctx} ({nt}.{fn})")
                }
                continue

            if fmeta.get("enum") and isinstance(fv, str):
                try:
                    cname, iv = resolve_enum_value(enum_schemas, str(fmeta["enum"]), fv)
                    compiled_fields[fn] = {"__enum__": str(fmeta["enum"]), "value": cname, "int": iv}
                except ValueError as exc:
                    errors.append(f"{ctx} ({nt}.{fn}): {exc}")
                continue

            elem_type = extract_array_elem_type(ftype)
            if elem_type is not None and isinstance(fv, list):
                enum_tbl = get_enum_table(enum_schemas, elem_type)
                if enum_tbl:
                    resolved_ints: list[int] = []
                    for eidx, elem in enumerate(fv):
                        raw_e = elem["value"] if isinstance(elem, dict) and "__enum__" in elem else elem
                        try:
                            _, iv = resolve_enum_value(enum_schemas, elem_type, raw_e)
                            resolved_ints.append(iv)
                        except ValueError as exc:
                            errors.append(f"{ctx} ({nt}.{fn}[{eidx}]): {exc}")
                    compiled_fields[fn] = resolved_ints
                    continue
                if elem_type == "string":
                    compiled_fields[fn] = [str(x) for x in fv]
                    continue
                if elem_type == "int":
                    compiled_fields[fn] = [int(x) for x in fv]
                    continue

            compiled_fields[fn] = fv
        out.append({"node_type": nt, "fields": compiled_fields})
        return out

    if kind == "evade":
        _, dm_enum = _checked_damage_mask(blk.get("damage_mask"))
        prob_key = str(blk.get("prob_key") or "prob")
        if prob_key not in buff_bb:
            buff_bb[prob_key] = float(blk.get("prob", 0.2))
        out.append({
            "node_type": "Evade",
            "fields": {
                "_damageMask": dm_enum,
                "_applyWayFilter": _checked_enum("SourceApplyWay", blk.get("apply_way") or "ALL", "apply_way", "ALL"),
            },
        })
        return out

    if kind == "damage_scale":
        scale_key = str(blk.get("scale_key") or "damage_scale")
        if scale_key not in buff_bb and "scale" in blk:
            buff_bb[scale_key] = float(blk["scale"])
        dm_raw, dm_enum = _checked_damage_mask(blk.get("damage_mask"))
        fields = {
            "_filterDamageType": dm_raw not in ("ALL", "ANY_ATTACK"),
            "_damageMask": dm_enum,
            "_isOneMinus": bool(blk.get("is_one_minus", False)),
            "_isStackable": bool(blk.get("stackable", False)),
            "_customKey": scale_key,
        }
        if blk.get("attack_type_only"):
            out.append({
                "node_type": "FilterDamageModifer",
                "fields": {
                    "_filterAttackType": True,
                    "_attackTypeFilter": {"__enum__": "Modifier.SourceAttackType", "value": "NORMAL"},
                    "_filterDamageType": dm_raw not in ("ALL", "ANY_ATTACK"),
                    "_damageMask": dm_enum,
                },
            })
        out.append({"node_type": "DamageScale", "fields": fields})
        return out

    if kind == "fixed_damage":
        dt_enum = _checked_enum("DamageType", blk.get("damage_type") or "PURE", "damage_type", "PURE")
        dk = str(blk.get("damage_key") or "")
        ask = str(blk.get("atk_scale_key") or "")
        if not dk and not ask:
            dk = "damage"
            buff_bb.setdefault(dk, float(blk.get("damage", 100.0)))
        if dk and dk not in buff_bb:
            warnings.append(f"{ctx}: fixed_damage references damage_key '{dk}' not in buff blackboard")
        tgt = str(blk.get("target") or default_dmg_target).upper()
        if ev_name in ("ON_AFTER_OUTPUT_DAMAGE", "ON_OUTPUT_DAMAGE") and tgt == "TARGET":
            warnings.append(
                f"{ctx}: on {ev_name}, target='TARGET' is the buff owner (self-hit!); use target='MODIFIER_TARGET' to hit the attacked enemy"
            )
        tgt_enum = _checked_enum("Nodes.ActionTargetType", tgt, "target", default_dmg_target)
        src_enum = _checked_enum("Nodes.ActionTargetType", blk.get("source") or "BUFF_OWNER", "source", "BUFF_OWNER")
        out.append({
            "node_type": "FixedValueDamage",
            "fields": {
                "_damageType": dt_enum,
                "_damageKey": dk,
                "_atkScaleKey": ask,
                "_skipModifierEvent": bool(blk.get("skip_modifier_event", False)),
                "_targetType": tgt_enum,
                "_damageSourceType": src_enum,
                "_damageTargetType": tgt_enum,
            },
        })
        return out

    if kind == "atk_damage":
        dt_enum = _checked_enum("DamageType", blk.get("damage_type") or "PHYSICAL", "damage_type", "PHYSICAL")
        scale_val = float(blk.get("atk_scale", 1.0))
        scale_key = str(blk.get("atk_scale_key") or f"atk_scale_{hashlib.md5(ctx.encode('utf-8')).hexdigest()[:6]}")
        buff_bb.setdefault(scale_key, scale_val)
        tgt = str(blk.get("target") or default_dmg_target).upper()
        if ev_name in ("ON_AFTER_OUTPUT_DAMAGE", "ON_OUTPUT_DAMAGE") and tgt == "TARGET":
            warnings.append(
                f"{ctx}: on {ev_name}, target='TARGET' is the buff owner (self-hit!); use target='MODIFIER_TARGET' to hit the attacked enemy"
            )
        tgt_enum = _checked_enum("Nodes.ActionTargetType", tgt, "target", default_dmg_target)
        src_enum = _checked_enum("Nodes.ActionTargetType", blk.get("source") or "BUFF_OWNER", "source", "BUFF_OWNER")
        out.append({
            "node_type": "AdvancedApplyDamage",
            "fields": {
                "_sourceType": src_enum,
                "_targetType": tgt_enum,
                "_damageType": dt_enum,
                "_atkScaleVar": scale_key,
                "_defaultAtkScale": scale_val,
                "_applyWay": _checked_enum("SourceApplyWay", blk.get("apply_way") or "MELEE", "apply_way", "MELEE"),
                "_attackType": _checked_enum("Modifier.SourceAttackType", blk.get("attack_type") or "ADDITION", "attack_type", "ADDITION"),
                "_skipModifierEvent": bool(blk.get("skip_modifier_event", False)),
                "_ignoreForSp": bool(blk.get("ignore_for_sp", False)),
            },
        })
        return out

    if kind == "element_damage_by_atk":
        el_enum = _checked_enum("ElementType", blk.get("element") or "ANGER", "element", "ANGER")
        scale_key = str(blk.get("scale_key") or "ep_damage_scale")
        if "atk_scale" in blk:
            buff_bb.setdefault(scale_key, float(blk["atk_scale"]))
        tgt = str(blk.get("target") or default_dmg_target).upper()
        if ev_name in ("ON_AFTER_OUTPUT_DAMAGE", "ON_OUTPUT_DAMAGE") and tgt == "TARGET":
            warnings.append(
                f"{ctx}: on {ev_name}, target='TARGET' is the buff owner (self-EP!); use target='MODIFIER_TARGET' to inflict EP on the attacked enemy"
            )
        out.append({
            "node_type": "ApplyElementDamage",
            "fields": {
                "_elementDamageType": el_enum,
                "_sourceType": _checked_enum("Nodes.ActionTargetType", blk.get("source") or "BUFF_OWNER", "source", "BUFF_OWNER"),
                "_targetType": _checked_enum("Nodes.ActionTargetType", tgt, "target", default_dmg_target),
                "_isFixedEpDamage": False,
                "_epDamageScale": scale_key,
            },
        })
        return out

    if kind == "element_damage_by_dealt":
        el_enum = _checked_enum("ElementType", blk.get("element") or "ANGER", "element", "ANGER")
        if "ratio" in blk:
            buff_bb.setdefault("ep_damage_ratio", float(blk["ratio"]))
        dm_raw, dm_enum = _checked_damage_mask(blk.get("damage_mask"))
        tgt = str(blk.get("target") or default_dmg_target).upper()
        if ev_name in ("ON_AFTER_OUTPUT_DAMAGE", "ON_OUTPUT_DAMAGE") and tgt == "TARGET":
            warnings.append(f"{ctx}: on {ev_name}, target='TARGET' is the buff owner; use target='MODIFIER_TARGET'")
        out.append({
            "node_type": "ApplyElementDamageBasedOnDamageValue",
            "fields": {
                "_elementType": el_enum,
                "_sourceType": _checked_enum("Nodes.ActionTargetType", blk.get("source") or "BUFF_OWNER", "source", "BUFF_OWNER"),
                "_targetType": _checked_enum("Nodes.ActionTargetType", tgt, "target", default_dmg_target),
                "_filterDamageType": dm_raw not in ("ALL", "ANY_ATTACK"),
                "_damageMask": dm_enum,
            },
        })
        return out

    if kind == "convert_damage_if_ep_break":
        el_enum = _checked_enum("ElementType", blk.get("element") or "ANGER", "element", "ANGER")
        new_dt_enum = _checked_enum("DamageType", blk.get("new_damage_type") or "ELEMENT", "new_damage_type", "ELEMENT")
        out.append({
            "node_type": "IsTargetInEPBreakRecovery",
            "fields": {
                "_target": _checked_enum("Nodes.ActionTargetType", blk.get("target") or "TARGET", "target", "TARGET"),
                "_checkRecoveryType": True,
                "_elementType": el_enum,
            },
        })
        out.append({"node_type": "ModifyDamageType", "fields": {"_damageType": new_dt_enum}})
        return out

    if kind == "heal_by_dealt":
        if "ratio" in blk:
            buff_bb.setdefault("heal_scale", float(blk["ratio"]))
        out.append({
            "node_type": "HealViaDamage",
            "fields": {
                "_filterModifierCancelled": True,
                "_healType": {"__enum__": "Nodes.HealViaDamage.HealType", "value": "DAMAGE_SCALE"},
            },
        })
        return out

    if kind == "atk_scale_up":
        scale_key = str(blk.get("scale_key") or "atk_scale")
        scale_val = float(blk.get("scale", 1.0))
        if scale_key not in buff_bb:
            buff_bb[scale_key] = scale_val
        out.append({
            "node_type": "AtkScaleUp",
            "fields": {
                "_defaultValue": scale_val,
                "_atkScaleKey": scale_key,
                "_overwriteAtkScale": bool(blk.get("overwrite", False)),
            },
        })
        return out

    if kind == "apply_buff":
        unknown_keys = sorted(set(blk.keys()) - _APPLY_BUFF_ALLOWED_KEYS)
        if unknown_keys:
            errors.append(
                f"{ctx}: apply_buff does not accept unknown field(s) {unknown_keys}; "
                "Nodes.CreateBuffById only supports _buffKey, _buffOwner, _isDerivedBuff, "
                "_loadFromBlackboard, _finishDerivedBuffIfParentFinish"
            )
            return []
        bk = str(blk.get("buff_key") if "buff_key" in blk else blk.get("_buffKey") or "")
        if not bk:
            errors.append(f"{ctx}: apply_buff requires buff_key")
            return []
        owner_raw = blk.get("target") if "target" in blk else blk.get("_buffOwner", "BUFF_OWNER")
        try:
            owner_name, _ = resolve_enum_value(enum_schemas, "Nodes.ActionTargetType", owner_raw)
        except ValueError as exc:
            errors.append(f"{ctx}: {exc}")
            return []
        out.append({
            "node_type": "CreateBuffById",
            "fields": {
                "_buffKey": bk,
                "_buffOwner": {"__enum__": "Nodes.ActionTargetType", "value": owner_name},
                "_isDerivedBuff": bool(blk.get("is_derived", blk.get("_isDerivedBuff", False))),
                "_loadFromBlackboard": bool(blk.get("load_from_blackboard", blk.get("_loadFromBlackboard", False))),
                "_finishDerivedBuffIfParentFinish": bool(
                    blk.get("finish_with_parent", blk.get("_finishDerivedBuffIfParentFinish", False))
                ),
            },
        })
        return out

    if kind == "remove_buff":
        bk = str(blk.get("buff_key") or "")
        if not bk:
            errors.append(f"{ctx}: remove_buff requires buff_key")
            return []
        out.append({
            "node_type": "FinishBuffsById",
            "fields": {
                "_buffKey": bk,
                "_decCntIfStack": bool(blk.get("dec_stack", False)),
                "_updateOverrideMap": True,
                "_targetType": _checked_enum("Nodes.ActionTargetType", blk.get("target") or "BUFF_OWNER", "target", "BUFF_OWNER"),
            },
        })
        return out

    if kind == "modify_sp":
        out.append({
            "node_type": "ModifySp",
            "fields": {
                "_targetType": _checked_enum("Nodes.ActionTargetType", blk.get("target") or "BUFF_OWNER", "target", "BUFF_OWNER"),
                "_modifyValue": int(blk.get("value", 1)),
                "_dontCheckSpType": bool(blk.get("ignore_sp_type", True)),
            },
        })
        return out

    if kind == "filter_damage_type":
        dm_raw, dm_enum = _checked_damage_mask(blk.get("damage_mask"))
        at = blk.get("attack_type")
        fields = {
            "_filterDamageType": dm_raw not in ("ALL", "ANY_ATTACK"),
            "_damageMask": dm_enum,
            "_filterAttackType": bool(at),
            "_filterModifierCancelled": bool(blk.get("filter_cancelled", True)),
        }
        if at:
            fields["_attackTypeFilter"] = _checked_enum("Modifier.SourceAttackType", at, "attack_type", "NORMAL")
        out.append({"node_type": "FilterDamageModifer", "fields": fields})
        return out

    if kind == "always_next":
        out.append({"node_type": "AlwaysNext", "fields": {}})
        return out

    if kind == "if_not":
        out.append({"node_type": "IfNot", "fields": {}})
        return out

    errors.append(f"{ctx}: unknown L1 action macro kind '{kind}'")
    return []


_expand_action_block = expand_action_block

__all__ = [
    "_expand_action_block",
    "expand_action_block",
]
