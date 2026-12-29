"""Public facade for the pure-native custom operator compiler.

The implementation is modularized across:
  - ``arkbattle.custom_ops.enums`` (official 2.8.01 enum tables & TargetOptions)
  - ``arkbattle.custom_ops.action_expander`` (L1 shorthand & L2a raw ActionNode expansion)
  - ``arkbattle.custom_ops.buff_compiler`` (39-field BuffData & BuffDB dependency detection)
  - ``arkbattle.custom_ops.unit_compiler`` (attack profiles, auras, skills, tokens/traps, units)
"""

from __future__ import annotations

from arkbattle.custom_ops.action_expander import _expand_action_block, expand_action_block
from arkbattle.custom_ops.buff_compiler import (
    compile_custom_buffs,
    detect_official_buff_dependencies,
)
from arkbattle.custom_ops.enums import (
    DAMAGE_MASK_MAP,
    EXTRA_OFFICIAL_ENUMS,
    TARGET_OPTIONS_FIELDS,
    _extract_array_elem_type,
    _normalize_target_options,
    extract_array_elem_type,
    get_enum_table,
    normalize_target_options,
    resolve_enum_value,
)
from arkbattle.custom_ops.unit_compiler import (
    _compile_attack_profile,
    _compile_aura,
    _serialize_external_spine,
    compile_attack_profile,
    compile_aura,
    compile_skill,
    compile_token_or_trap,
    serialize_external_spine,
    validate_and_compile_unit,
)

__all__ = [
    "DAMAGE_MASK_MAP",
    "EXTRA_OFFICIAL_ENUMS",
    "TARGET_OPTIONS_FIELDS",
    "_compile_attack_profile",
    "_compile_aura",
    "_expand_action_block",
    "_extract_array_elem_type",
    "_normalize_target_options",
    "_serialize_external_spine",
    "compile_attack_profile",
    "compile_aura",
    "compile_custom_buffs",
    "compile_skill",
    "compile_token_or_trap",
    "detect_official_buff_dependencies",
    "expand_action_block",
    "extract_array_elem_type",
    "get_enum_table",
    "normalize_target_options",
    "resolve_enum_value",
    "serialize_external_spine",
    "validate_and_compile_unit",
]
