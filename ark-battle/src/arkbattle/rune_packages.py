"""SSOT validator and normalizer for official Arknights ``RuneManager`` ``PackedRuneData`` payloads."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import math
from typing import Any

_FLOAT32_MAX = 3.4028234663852886e38
_INT32_MIN = -(1 << 31)
_INT32_MAX = (1 << 31) - 1
_MAX_TEXT_LEN = 4096
_MAX_ITEMS = 2048

# Exact 83 canonical RuneManager keys (1-to-1 with Torappu.Battle.Runes.Internal classes
# in Arknights 2.8.01 dump.cs and arkstudio/assets/planning/effects.py).
OFFICIAL_RUNE_KEYS: frozenset[str] = frozenset(
    {
        # Enemy runes (20)
        "enemy_attribute_mul",
        "enemy_attribute_additive_mul",
        "enemy_attribute_add",
        "enemy_abnormal_immune",
        "enemy_attackradius_mul",
        "enemy_weight_add",
        "enemy_talent_blackb_mul",
        "enemy_talent_blackb_add",
        "enemy_talent_blackb_max",
        "enemy_life_reduce_add",
        "enemy_dynamic_ability_new",
        "enemy_skin_add",
        "enemy_skill_radius_mul",
        "enemy_skill_cd_mul",
        "enemy_skill_sp_cost_add",
        "enemy_skill_sp_max_init_add",
        "enemy_skill_init_cd_mul",
        "enemy_skill_init_cd_add",
        "enemy_skill_blackb_mul",
        "enemy_skill_blackb_add",
        # Ally / Character / Card / Deck runes (26)
        "char_attribute_mul",
        "char_attribute_additive_mul",
        "char_attribute_add",
        "char_cost_mul",
        "char_cost_add",
        "char_respawntime_mul",
        "char_respawntime_add",
        "char_exclude",
        "global_squad_num_limit",
        "global_squad_num_modify",
        "global_token_cnt_add",
        "char_skill_cd_mul",
        "char_skill_cd_add",
        "char_skill_blackb_add",
        "char_skill_blackb_mul",
        "char_blockcnt_add",
        "char_blockcnt_max",
        "char_talent_blackb_assign",
        "char_group_tag_add",
        "char_shared_blackboard_assign",
        "char_attack_range_assign",
        "char_skill_range_assign",
        "char_dynamic_ability_new",
        "card_buff_by_profession",
        "card_buff_with_verify",
        "global_deck_placeable_char_num_add",
        # Global / Level / Env / Map / Preprocess runes (37)
        "global_initial_cost_add",
        "global_deploy_cost_post_delta",
        "global_cost_recovery_mul",
        "cbuff_max_cost",
        "global_lifepoint",
        "global_lifepoint_add",
        "global_placable_char_num_add",
        "global_enemy_taunt_level_pow",
        "global_forbid_location",
        "global_log_info",
        "env_system_new",
        "env_level_script_new",
        "env_gbuff_new",
        "env_gbuff_new_with_verify",
        "env_gbuff_mul",
        "env_gbuff_add",
        "env_gbuff_add_with_higher_priority",
        "level_hidden_group_enable",
        "level_hidden_group_disable",
        "level_predefines_enable",
        "level_global_blackboard_assign",
        "level_config_balckboard_add",
        "level_input_card_delete",
        "level_predefine_tokens_random_spawn_on_tile",
        "level_predefines_cards_enable",
        "level_shuffle_deck_cost",
        "level_deck_cards_enable",
        "level_enemy_replace",
        "level_predefines_skill_replace",
        "insert_token_card",
        "assign_global_blackboard",
        "map_tile_blackb_mul",
        "map_tile_blackb_add",
        "map_tile_blackb_assign",
        "assign_other_rune_blackb",
        "add_other_rune_blackb",
        "exclude_other_rune",
    }
)

# 19 registered legacy RuneManager aliases mapped 1-to-1 to their canonical OFFICIAL_RUNE_KEYS.
LEGACY_RUNE_KEY_ALIASES: dict[str, str] = {
    "cbuff_initial_cost": "global_initial_cost_add",
    "cbuff_cost_recovery": "global_cost_recovery_mul",
    "gbuff_lifepoint": "global_lifepoint",
    "gbuff_placable_char_num": "global_placable_char_num_add",
    "cbuff_attribute": "char_attribute_mul",
    "cbuff_char_cost": "char_cost_add",
    "cbuff_respawn_time": "char_respawntime_mul",
    "cbuff_excluded": "char_exclude",
    "cbuff_token_initial_cnt": "global_token_cnt_add",
    "cbuff_skill_cd": "char_skill_cd_mul",
    "ebuff_attribute": "enemy_attribute_mul",
    "ebuff_attack_radius": "enemy_attackradius_mul",
    "ebuff_weight": "enemy_weight_add",
    "ebuff_talent_blackb_mul": "enemy_talent_blackb_mul",
    "ebuff_talent_blackb_add": "enemy_talent_blackb_add",
    "ebuff_skill_radius": "enemy_skill_radius_mul",
    "ebuff_skill_cd": "enemy_skill_cd_mul",
    "ebuff_skill_blackb_mul": "enemy_skill_blackb_mul",
    "ebuff_skill_blackb_add": "enemy_skill_blackb_add",
}

MAP_AFFECTING_RUNE_KEYS: frozenset[str] = frozenset(
    {
        "global_forbid_location",
        "env_system_new",
        "map_tile_blackb_mul",
        "map_tile_blackb_add",
        "map_tile_blackb_assign",
        "level_predefines_enable",
        "level_predefines_cards_enable",
        "level_predefines_skill_replace",
        "level_hidden_group_enable",
        "level_hidden_group_disable",
        "level_predefine_tokens_random_spawn_on_tile",
    }
)

DIFFICULTY_MASK_MAP: dict[str, int] = {
    "NONE": 0,
    "NORMAL": 1,
    "FOUR_STAR": 2,
    "EASY": 4,
    "SIX_STAR": 8,
    "ALL": 15,
}
_DIFFICULTY_ALIASES: dict[str, int] = {
    **DIFFICULTY_MASK_MAP,
    "CHALLENGE": 2,
    "HARD": 2,
}

RUNE_SELECTOR_INT_FIELDS: tuple[str, ...] = (
    "professionMask",
    "buildableMask",
    "sideType",
    "heightTypeMask",
)
RUNE_SELECTOR_BYTE_FIELDS: tuple[str, ...] = (
    "playerSideMask",
    "mapLayerMask",
)
RUNE_SELECTOR_FILTER_FIELDS: tuple[str, ...] = (
    "charIdFilter",
    "charIdExcludeFilter",
    "enemyIdFilter",
    "enemyIdExcludeFilter",
    "enemyLevelTypeFilter",
    "enemyActionHiddenGroupFilter",
    "skillIdFilter",
    "tileKeyFilter",
    "groupTagFilter",
    "filterTagFilter",
    "filterTagExcludeFilter",
    "subProfessionExcludeFilter",
    "mapTagFilter",
)
_ALL_SELECTOR_FIELDS: frozenset[str] = frozenset(
    (*RUNE_SELECTOR_INT_FIELDS, *RUNE_SELECTOR_BYTE_FIELDS, *RUNE_SELECTOR_FILTER_FIELDS)
)


def canonicalize_rune_key(key: str) -> str:
    """Normalize a rune key to lowercase and resolve legacy ``cbuff_/ebuff_/gbuff_`` aliases."""
    low = str(key or "").strip().lower()
    return LEGACY_RUNE_KEY_ALIASES.get(low, low)


def parse_difficulty_mask(val: Any) -> int:
    """Parse an integer or string ``LevelData.Difficulty`` mask (e.g. ``'ALL'``, ``'FOUR_STAR'``, ``15``)."""
    if val is None:
        return 0
    if isinstance(val, bool):
        raise ValueError(f"difficultyMask cannot be bool: {val!r}")
    if isinstance(val, int):
        if val < 0:
            raise ValueError(f"difficultyMask must be non-negative: {val!r}")
        return val
    if isinstance(val, str):
        raw = val.strip().upper()
        if not raw:
            return 0
        if raw.isdigit():
            return int(raw)
        mask = 0
        for part in raw.replace(",", "|").split("|"):
            tok = part.strip()
            if not tok:
                continue
            if tok not in _DIFFICULTY_ALIASES:
                raise ValueError(f"Unsupported difficultyMask token: {tok!r} (from {val!r})")
            mask |= _DIFFICULTY_ALIASES[tok]
        return mask
    raise ValueError(f"Invalid difficultyMask type {type(val).__name__}: {val!r}")


def _check_text(val: Any, field: str, *, allow_empty: bool) -> str:
    if not isinstance(val, str):
        raise ValueError(f"{field} must be a string, got {type(val).__name__}")
    if (not allow_empty and not val) or len(val) > _MAX_TEXT_LEN or "\x00" in val:
        raise ValueError(f"{field} is invalid: {val!r}")
    return val


def _check_nullable_text(val: Any, field: str) -> str | None:
    if val is None:
        return None
    return _check_text(val, field, allow_empty=True)


def _check_float32(val: Any, field: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{field} must be a finite number, got {type(val).__name__}: {val!r}")
    f = float(val)
    if not math.isfinite(f) or f < -_FLOAT32_MAX or f > _FLOAT32_MAX:
        raise ValueError(f"{field} is out of float32 range: {val!r}")
    return f


def _check_int(val: Any, field: str, lo: int, hi: int) -> int:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{field} must be an integer, got {type(val).__name__}: {val!r}")
    if isinstance(val, float):
        if not math.isfinite(val) or math.trunc(val) != val:
            raise ValueError(f"{field} must be an integer, got {val!r}")
        iv = int(val)
    else:
        iv = val
    if iv < lo or iv > hi:
        raise ValueError(f"{field} out of range [{lo}, {hi}]: {iv}")
    return iv


def normalize_blackboard_list(bb: Any) -> list[dict[str, Any]]:
    """Normalize dict or list blackboard input into strict C++-compatible 3-key entries."""
    if bb is None:
        return []
    out: list[dict[str, Any]] = []
    if isinstance(bb, Mapping):
        for raw_k, raw_v in bb.items():
            if raw_v is None:
                continue
            k = _check_text(str(raw_k), "blackboard.key", allow_empty=False)
            if isinstance(raw_v, str):
                out.append(
                    {
                        "key": k,
                        "value": 0.0,
                        "valueStr": _check_text(raw_v, f"blackboard[{k}].valueStr", allow_empty=True),
                    }
                )
            elif isinstance(raw_v, bool):
                out.append({"key": k, "value": 1.0 if raw_v else 0.0, "valueStr": None})
            elif isinstance(raw_v, (int, float)):
                out.append({"key": k, "value": _check_float32(raw_v, f"blackboard[{k}].value"), "valueStr": None})
            elif isinstance(raw_v, Mapping):
                vstr = _check_nullable_text(raw_v.get("valueStr"), f"blackboard[{k}].valueStr")
                raw_num = raw_v.get("value", 0.0)
                num = 0.0 if raw_num is None else _check_float32(raw_num, f"blackboard[{k}].value")
                out.append({"key": k, "value": num, "valueStr": vstr})
            else:
                raise ValueError(f"Unsupported blackboard value for {k!r}: {type(raw_v).__name__}")
    elif isinstance(bb, Sequence) and not isinstance(bb, (str, bytes)):
        for idx, row in enumerate(bb):
            if not isinstance(row, Mapping):
                raise ValueError(f"blackboard[{idx}] must be an object, got {type(row).__name__}")
            k = _check_text(row.get("key"), f"blackboard[{idx}].key", allow_empty=False)
            vstr = _check_nullable_text(row.get("valueStr"), f"blackboard[{idx}].valueStr")
            raw_num = row.get("value", 0.0)
            num = 0.0 if raw_num is None else _check_float32(raw_num, f"blackboard[{idx}].value")
            out.append({"key": k, "value": num, "valueStr": vstr})
    else:
        raise ValueError(f"blackboard must be a dict or list, got {type(bb).__name__}")

    if len(out) > _MAX_ITEMS:
        raise ValueError(f"blackboard exceeds max length {_MAX_ITEMS}: {len(out)}")
    return out


def normalize_rune_selector(sel: Any) -> dict[str, Any]:
    """Validate and compact a ``RuneData.Selector`` dict (19 official fields; omits empty/unset fields)."""
    if sel is None:
        return {}
    if not isinstance(sel, Mapping):
        raise ValueError(f"selector must be an object, got {type(sel).__name__}")

    unknown = [str(k) for k in sel if str(k) not in _ALL_SELECTOR_FIELDS]
    if unknown:
        raise ValueError(f"Unknown RuneData.Selector field(s): {', '.join(sorted(unknown))}")

    out: dict[str, Any] = {}
    for name in RUNE_SELECTOR_INT_FIELDS:
        if name in sel and sel[name] is not None:
            out[name] = _check_int(sel[name], f"selector.{name}", _INT32_MIN, _INT32_MAX)
    for name in RUNE_SELECTOR_BYTE_FIELDS:
        if name in sel and sel[name] is not None:
            out[name] = _check_int(sel[name], f"selector.{name}", 0, 255)
    for name in RUNE_SELECTOR_FILTER_FIELDS:
        if name not in sel or sel[name] is None:
            continue
        raw_list = sel[name]
        if not isinstance(raw_list, Sequence) or isinstance(raw_list, (str, bytes)):
            raise ValueError(f"selector.{name} must be a list of strings, got {type(raw_list).__name__}")
        if len(raw_list) > _MAX_ITEMS:
            raise ValueError(f"selector.{name} exceeds max length {_MAX_ITEMS}")
        cleaned = [
            _check_text(item, f"selector.{name}[{i}]", allow_empty=True)
            for i, item in enumerate(raw_list)
        ]
        if cleaned:
            out[name] = cleaned
    return out


def normalize_rune_packages(packages: Any, *, validate_keys: bool = False) -> list[dict[str, Any]]:
    """Normalize ``rune_packages`` into strict 5-key ``PackedRuneData`` matching C++ ``ReadRunePackages``."""
    if packages is None:
        return []
    if not isinstance(packages, Sequence) or isinstance(packages, (str, bytes)):
        raise ValueError(f"rune_packages must be a list, got {type(packages).__name__}")
    if len(packages) > _MAX_ITEMS:
        raise ValueError(f"rune_packages exceeds max length {_MAX_ITEMS}: {len(packages)}")

    out: list[dict[str, Any]] = []
    for p_idx, pkg in enumerate(packages):
        if not isinstance(pkg, Mapping):
            raise ValueError(f"rune_packages[{p_idx}] must be an object, got {type(pkg).__name__}")
        pkg_id = _check_nullable_text(pkg.get("id"), f"rune_packages[{p_idx}].id")
        raw_pts = pkg.get("points", 0.0)
        points = 0.0 if raw_pts is None else _check_float32(raw_pts, f"rune_packages[{p_idx}].points")
        raw_mutex = pkg["mutexGroupKey"] if "mutexGroupKey" in pkg else pkg.get("mutex_group")
        mutex_key = _check_nullable_text(raw_mutex, f"rune_packages[{p_idx}].mutexGroupKey")
        desc = _check_nullable_text(pkg.get("description"), f"rune_packages[{p_idx}].description")

        raw_runes = pkg.get("runes")
        if not isinstance(raw_runes, Sequence) or isinstance(raw_runes, (str, bytes)):
            raise ValueError(f"rune_packages[{p_idx}].runes must be a list")
        if len(raw_runes) > _MAX_ITEMS:
            raise ValueError(f"rune_packages[{p_idx}].runes exceeds max length {_MAX_ITEMS}")

        norm_runes: list[dict[str, Any]] = []
        for r_idx, rune in enumerate(raw_runes):
            if not isinstance(rune, Mapping):
                raise ValueError(f"rune_packages[{p_idx}].runes[{r_idx}] must be an object")
            rkey = _check_text(rune.get("key"), f"rune_packages[{p_idx}].runes[{r_idx}].key", allow_empty=False)
            if validate_keys and rkey.lower() not in OFFICIAL_RUNE_KEYS:
                raise ValueError(f"rune_packages[{p_idx}].runes[{r_idx}].key is not an official RuneManager key: {rkey!r}")
            bb = normalize_blackboard_list(rune.get("blackboard"))
            norm_rune: dict[str, Any] = {"key": rkey, "blackboard": bb}
            if rune.get("selector") is not None:
                sel = normalize_rune_selector(rune.get("selector"))
                if sel:
                    norm_rune["selector"] = sel
            norm_runes.append(norm_rune)

        out.append(
            {
                "id": pkg_id,
                "points": points,
                "mutexGroupKey": mutex_key,
                "description": desc,
                "runes": norm_runes,
            }
        )
    return out


__all__ = [
    "DIFFICULTY_MASK_MAP",
    "LEGACY_RUNE_KEY_ALIASES",
    "MAP_AFFECTING_RUNE_KEYS",
    "OFFICIAL_RUNE_KEYS",
    "RUNE_SELECTOR_BYTE_FIELDS",
    "RUNE_SELECTOR_FILTER_FIELDS",
    "RUNE_SELECTOR_INT_FIELDS",
    "canonicalize_rune_key",
    "normalize_blackboard_list",
    "normalize_rune_packages",
    "normalize_rune_selector",
    "parse_difficulty_mask",
]
