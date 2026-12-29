"""Official Arknights 2.8.01 enum lookup, TargetOptions normalization, and type helpers."""

from __future__ import annotations

from typing import Any

# Official 2.8.01 enums not present in enums_schema.json (verified against IL2CPP dump.cs)
EXTRA_OFFICIAL_ENUMS: dict[str, dict[str, int]] = {
    "AuraAbility.SelfOption": {"DEFAULT": 0, "INCLUDE": 1, "EXCLUDE": 2},
    "UnitTypeMask": {"NONE": 0, "CHARACTER": 1, "ENEMY": 2, "TOKEN": 4, "ALL": 7},
    "Deck.Card.Policy": {"DEFAULT": 0, "UNIQUE": 1, "QUEUED": 2},
    "SpType": {
        "NONE": 0,
        "INCREASE_WITH_TIME": 1,
        "INCREASE_WHEN_ATTACK": 2,
        "INCREASE_WHEN_TAKEN_DAMAGE": 4,
        "ATTACK_OR_DAMAGE": 6,
        "ALL": 7,
        "PASSIVE": 8,
    },
}

DAMAGE_MASK_MAP: dict[str, str] = {
    "PHYSICAL": "PHYSICAL",
    "MAGICAL": "MAGICAL",
    "PURE": "PURE",
    "HEAL": "HEAL",
    "ELEMENT": "ELEMENT",
    "ALL": "ANY_ATTACK",
    "ANY_ATTACK": "ANY_ATTACK",
    "PHYSICAL_AND_MAGICAL": "PHYSICAL_AND_MAGICAL",
}

# TargetOptions key normalization (camelCase / snake_case -> (canonical_snake, kind, enum_name_or_None))
TARGET_OPTIONS_FIELDS: dict[str, tuple[str, str, str | None]] = {
    "target_side": ("target_side", "enum", "SideType"),
    "targetSide": ("target_side", "enum", "SideType"),
    "target_motion": ("target_motion", "enum", "MotionMask"),
    "targetMotion": ("target_motion", "enum", "MotionMask"),
    "target_category": ("target_category", "enum", "EntityCategory"),
    "targetCategory": ("target_category", "enum", "EntityCategory"),
    "enable_advanced_options": ("enable_advanced_options", "bool", None),
    "enableAdvancedOptions": ("enable_advanced_options", "bool", None),
    "ignore_target_free": ("ignore_target_free", "bool", None),
    "ignoreTargetFree": ("ignore_target_free", "bool", None),
    "ignore_ally_target_free": ("ignore_ally_target_free", "bool", None),
    "ignoreAllyTargetFree": ("ignore_ally_target_free", "bool", None),
    "ignore_heal_free": ("ignore_heal_free", "bool", None),
    "ignoreHealFree": ("ignore_heal_free", "bool", None),
    "ignore_motion_mode": ("ignore_motion_mode", "bool", None),
    "ignoreMotionMode": ("ignore_motion_mode", "bool", None),
    "ignore_target_side": ("ignore_target_side", "bool", None),
    "ignoreTargetSide": ("ignore_target_side", "bool", None),
    "exclude_some_abnormal_flags": ("exclude_some_abnormal_flags", "bool", None),
    "excludeSomeAbnormalFlags": ("exclude_some_abnormal_flags", "bool", None),
    "contain_some_abnormal_flags": ("contain_some_abnormal_flags", "bool", None),
    "containSomeAbnormalFlags": ("contain_some_abnormal_flags", "bool", None),
    "exclude_abnormal_flag": ("exclude_abnormal_flag", "enum", "AbnormalFlag"),
    "excludeAbnormalFlag": ("exclude_abnormal_flag", "enum", "AbnormalFlag"),
    "contain_abnormal_flag": ("contain_abnormal_flag", "enum", "AbnormalFlag"),
    "containAbnormalFlag": ("contain_abnormal_flag", "enum", "AbnormalFlag"),
    "excluded_buff_keys": ("excluded_buff_keys", "string_array", None),
    "excludedBuffKeys": ("excluded_buff_keys", "string_array", None),
    "purpose_mask": ("purpose_mask", "enum", "ActionPurposeMask"),
    "purposeMask": ("purpose_mask", "enum", "ActionPurposeMask"),
    "profession_mask": ("profession_mask", "enum", "ProfessionCategory"),
    "professionMask": ("profession_mask", "enum", "ProfessionCategory"),
    "check_unit_type": ("check_unit_type", "bool", None),
    "checkUnitType": ("check_unit_type", "bool", None),
    "unit_type_mask": ("unit_type_mask", "enum", "UnitTypeMask"),
    "unitTypeMask": ("unit_type_mask", "enum", "UnitTypeMask"),
    "only_ignore_some_of_target_free_case": ("only_ignore_some_of_target_free_case", "bool", None),
    "onlyIgnoreSomeOfTargetFreeCase": ("only_ignore_some_of_target_free_case", "bool", None),
    "abnormal_flag": ("abnormal_flag", "enum", "AbnormalFlag"),
    "abnormalFlag": ("abnormal_flag", "enum", "AbnormalFlag"),
    "abnormal_combo": ("abnormal_combo", "enum", "AbnormalCombo"),
    "abnormalCombo": ("abnormal_combo", "enum", "AbnormalCombo"),
}


def get_enum_table(enum_schemas: dict[str, Any], enum_name: str) -> dict[str, int]:
    """Return mapping name->int for an official enum, combining enums_schema.json and EXTRA_OFFICIAL_ENUMS."""
    merged: dict[str, int] = {}
    entry = enum_schemas.get(enum_name)
    if entry and isinstance(entry.get("values"), dict):
        merged.update({str(k): int(v) for k, v in entry["values"].items()})
    else:
        for k, e in enum_schemas.items():
            if k == enum_name or k.endswith("." + enum_name):
                vals = e.get("values")
                if isinstance(vals, dict):
                    merged.update({str(ek): int(ev) for ek, ev in vals.items()})
                    break
    extra = EXTRA_OFFICIAL_ENUMS.get(enum_name)
    if extra:
        for k, v in extra.items():
            merged.setdefault(k, int(v))
    return merged


def resolve_enum_value(
    enum_schemas: dict[str, Any],
    enum_name: str,
    val: str | int,
) -> tuple[str, int]:
    """Resolve an enum string or int to ``(canonical_name, int_value)`` or raise ValueError."""
    table = get_enum_table(enum_schemas, enum_name)
    if isinstance(val, bool):
        raise ValueError(f"Boolean is not valid for enum {enum_name}")
    if isinstance(val, int):
        for k, iv in table.items():
            if iv == val:
                return k, val
        return str(val), val
    s = str(val).strip()
    if s in table:
        return s, table[s]
    up = s.upper()
    if up in table:
        return up, table[up]
    raise ValueError(f"Invalid enum '{val}' for {enum_name}; allowed: {list(table.keys())[:15]}")


def normalize_target_options(
    raw_opts: dict[str, Any],
    enum_schemas: dict[str, Any],
    errors: list[str],
    ctx: str,
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in raw_opts.items():
        meta = TARGET_OPTIONS_FIELDS.get(k)
        if meta is None:
            errors.append(f"{ctx}: unknown TargetOptions field '{k}'")
            continue
        canon, fkind, ename = meta
        if fkind == "enum" and ename:
            try:
                _, iv = resolve_enum_value(enum_schemas, ename, v)
                out[canon] = iv
            except ValueError as exc:
                errors.append(f"{ctx}.{k}: {exc}")
        elif fkind == "bool":
            out[canon] = bool(v)
        elif fkind == "string_array":
            if not isinstance(v, list):
                errors.append(f"{ctx}.{k}: expected list[str], got {type(v).__name__}")
            else:
                out[canon] = [str(x) for x in v]
    return out


def extract_array_elem_type(ftype: str) -> str | None:
    if ftype.endswith("[]"):
        return ftype[:-2]
    if ftype.startswith("List<") and ftype.endswith(">"):
        return ftype[5:-1]
    return None


_extract_array_elem_type = extract_array_elem_type
_normalize_target_options = normalize_target_options

__all__ = [
    "DAMAGE_MASK_MAP",
    "EXTRA_OFFICIAL_ENUMS",
    "TARGET_OPTIONS_FIELDS",
    "_extract_array_elem_type",
    "_normalize_target_options",
    "extract_array_elem_type",
    "get_enum_table",
    "normalize_target_options",
    "resolve_enum_value",
]
