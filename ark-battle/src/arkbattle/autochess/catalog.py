"""Authoritative AutoChess (act3autochess V3_1 / V3_1_1) static data catalog.

Loads Arknights 2.8.01 ``activity_table.json`` (supporting both PascalCase
``Activity.Autochess.act3autochess[0].V3_1`` + ``AutoChessData`` and camelCase
``activity.AUTOCHESS[_SEASON].act3autochess.V3_1[_1]`` + ``autoChessData``)
alongside the editable ``server_balance.json`` configuration.

Zero hardcoded user paths: discovers ``activity_table.json`` relative to the
workspace / current directory or via ``ARKBATTLE_ACTIVITY_TABLE``, raising a
loud, actionable error if missing.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace
import json
import math
import os
from pathlib import Path
import random
import re
from typing import Any, Collection, Mapping, Sequence


class AutoChessCatalogError(FileNotFoundError):
    """Raised when required AutoChess static data cannot be located or parsed."""


# ---------------------------------------------------------------------------
# Case-insensitive & blackboard normalization helpers
# ---------------------------------------------------------------------------


def _pascal_to_camel(key: str) -> str:
    if not key:
        return key
    return key[0].lower() + key[1:]


def _camel_to_pascal(key: str) -> str:
    if not key:
        return key
    return key[0].upper() + key[1:]


def get_ci(mapping: Mapping[str, Any] | None, *keys: str, default: Any = None) -> Any:
    """Case-tolerant lookup accepting PascalCase, camelCase, or snake_case aliases."""
    if not mapping:
        return default
    for k in keys:
        if k in mapping:
            return mapping[k]
        p = _camel_to_pascal(k)
        if p in mapping:
            return mapping[p]
        c = _pascal_to_camel(k)
        if c in mapping:
            return mapping[c]
    return default


def _normalize_blackboard(raw_bb: Any) -> tuple[dict[str, float], dict[str, str]]:
    """Parse either FlatBuffers-dumped ``{key: float}`` or Excel ``[{key, value, valueStr}]``."""
    num_map: dict[str, float] = {}
    str_map: dict[str, str] = {}
    if isinstance(raw_bb, Mapping):
        for k, v in raw_bb.items():
            key = str(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                num_map[key] = float(v)
            elif isinstance(v, str):
                str_map[key] = v
                try:
                    num_map[key] = float(v)
                except ValueError:
                    pass
    elif isinstance(raw_bb, list):
        for item in raw_bb:
            if not isinstance(item, Mapping):
                continue
            key = str(get_ci(item, "key", default=""))
            if not key:
                continue
            val = get_ci(item, "value", default=None)
            val_str = get_ci(item, "valueStr", "value_str", default=None)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                num_map[key] = float(val)
            if isinstance(val_str, str) and val_str != "":
                str_map[key] = val_str
    return num_map, str_map


def _to_int(val: Any, default: int = 0) -> int:
    if val is None or isinstance(val, bool):
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _to_float(val: Any, default: float = 0.0) -> float:
    if val is None or isinstance(val, bool):
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _safe_int(val: Any, default: int, lo: int, hi: int, field_name: str) -> int:
    if val is None:
        return default
    if isinstance(val, bool):
        raise ValueError(f"规则参数「{field_name}」必须是整数，不能为布尔值")
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return default
        try:
            num = int(s)
        except ValueError:
            try:
                f = float(s)
            except ValueError as exc:
                raise ValueError(f"规则参数「{field_name}」格式无效，请输入有效整数") from exc
            if not math.isfinite(f):
                raise ValueError(f"规则参数「{field_name}」不能为 NaN 或无穷大")
            if not f.is_integer():
                raise ValueError(f"规则参数「{field_name}」必须是整数")
            num = int(f)
    elif isinstance(val, int):
        num = val
    elif isinstance(val, float):
        if not math.isfinite(val):
            raise ValueError(f"规则参数「{field_name}」不能为 NaN 或无穷大")
        if not val.is_integer():
            raise ValueError(f"规则参数「{field_name}」必须是整数")
        num = int(val)
    else:
        raise ValueError(f"规则参数「{field_name}」格式无效，请输入有效整数")
    return max(lo, min(hi, num))


def _safe_int_opt(val: Any, lo: int, hi: int, field_name: str) -> int | None:
    if val is None:
        return None
    if isinstance(val, str) and not val.strip():
        return None
    return _safe_int(val, lo, lo, hi, field_name)


def _safe_float(val: Any, default: float, lo: float, hi: float, field_name: str) -> float:
    if val is None:
        return default
    if isinstance(val, bool):
        raise ValueError(f"规则参数「{field_name}」必须是数值，不能为布尔值")
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return default
        try:
            f = float(s)
        except ValueError as exc:
            raise ValueError(f"规则参数「{field_name}」格式无效，请输入有效数值") from exc
    elif isinstance(val, (int, float)):
        f = float(val)
    else:
        raise ValueError(f"规则参数「{field_name}」格式无效，请输入有效数值")
    if not math.isfinite(f):
        raise ValueError(f"规则参数「{field_name}」不能为 NaN 或无穷大")
    return max(lo, min(hi, f))


def _safe_float_opt(val: Any, lo: float, hi: float, field_name: str) -> float | None:
    if val is None:
        return None
    if isinstance(val, str) and not val.strip():
        return None
    return _safe_float(val, lo, lo, hi, field_name)


def _to_str_tuple(val: Any) -> tuple[str, ...]:
    if not val:
        return ()
    return tuple(str(x) for x in val if x is not None)


def _strip_rich_tags(text: str) -> str:
    """Strip Arknights rich-text tags (``<@...>``, ``<$...>``, ``</>``) without eating literal ``<...>`` text."""
    return re.sub(r"</?>|<[@$][^>]*>", "", text)


# ---------------------------------------------------------------------------
# Typed catalog specs
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class VersionInfoSpec:
    version_id: str
    client_version_id: str
    activity_id: str
    season_name: str
    season_year: str
    sort_id: int
    start_time: int
    end_time: int
    enroll_id: str | None
    label: str
    is_latest: bool = False


@dataclass(frozen=True)
class ModeSpec:
    mode_id: str
    mode_type: int  # 0=LOCAL, 1=SINGLE, 2=MULTI
    code: str
    name: str
    difficulty: int
    factor: float
    active_bond_ids: tuple[str, ...]
    inactive_bond_ids: tuple[str, ...]
    inactive_enemy_keys: tuple[str, ...]
    event_ids: tuple[str, ...]
    special_phase_time: int
    raw: Mapping[str, Any] = field(repr=False)


@dataclass(frozen=True)
class StageSpec:
    stage_id: str
    modes: tuple[str, ...]
    weight: int
    level_id: str


@dataclass(frozen=True)
class BossSpec:
    boss_id: str
    blood_by_mode: dict[str, int]
    raw: Mapping[str, Any] = field(repr=False)
    enemy_id: str = ""
    handbook_enemy_id: str = ""


@dataclass(frozen=True)
class BondSpec:
    bond_id: str
    identifier: int
    name: str
    desc: str
    active_type: int  # 0=BATTLE, 1=ALL, 2=MANI
    active_condition: int  # 0=BOARD, 1=BOARD_AND_DECK, 2=DECK, 3=BOARD_ALL_CHESS
    active_condition_template: str
    active_count: int
    active_param_list: tuple[str, ...]
    max_layer: int  # 0 = uncapped
    no_stack: bool
    effect_id: str
    chess_id_list: tuple[str, ...]
    weight: int
    is_power: bool  # True for core faction bonds (AutoChessData.BondInfoDict.IsPower)
    bond_type: int  # 1=REGULAR, 2=SEASON/CORE
    no_select: bool = False
    power_id_list: tuple[str, ...] = ()


@dataclass(frozen=True)
class CharChessSpec:
    chess_id: str
    identifier: int
    is_golden: bool
    upgrade_num: int
    upgrade_chess_id: str | None
    equip_slot_num: int
    bond_ids: tuple[str, ...]
    garrison_ids: tuple[str, ...]
    desc: str
    status: dict[str, Any]


@dataclass(frozen=True)
class CharShopChessSpec:
    chess_id: str
    char_id: str
    backup_char_id: str | None
    chess_level: int  # Tier 1..6
    golden_chess_id: str | None
    is_hidden: bool
    shop_level_sort_id: int
    default_skill_index: int
    default_uni_equip_id: str | None
    tmpl_id: str | None = None


@dataclass(frozen=True)
class TrapChessSpec:
    chess_id: str
    identifier: int
    char_id: str | None
    item_type: int
    is_golden: bool
    purchase_price: int
    upgrade_num: int
    upgrade_chess_id: str | None
    can_fuse: bool
    fuse_with: str | None
    fuse_result: str | None
    give_bond_id: str | None
    can_give_bond: bool = False
    effect_id: str | None = None
    effect_name: str = ""
    trap_duration: int = -1


@dataclass(frozen=True)
class TrapShopChessSpec:
    item_id: str
    trap_id: str | None
    item_level: int  # Tier 1..6
    item_type: int
    golden_item_id: str | None
    hide_in_shop: bool
    shop_level_sort_id: int


@dataclass(frozen=True)
class ShopLevelSpec:
    shop_level: int
    char_chess_count: int
    item_count: int
    initial_upgrade_price: int


@dataclass(frozen=True)
class ShopCharPriceSpec:
    tier: int
    is_golden: bool
    purchase_price: int
    sell_price: int
    evolve_phase: int
    char_level: int
    skill_level: int
    equip_level: int


@dataclass(frozen=True)
class GarrisonSpec:
    garrison_id: str
    event_type: str  # "IN_BATTLE" or "SERVER_*"
    effect_type: str | None
    battle_rune_key: str | None
    description: str
    blackboard: dict[str, float]
    blackboard_str: dict[str, str]
    # Pre-parsed helpers so both FlatBuffers dumps (where ValueStr -> 0.0) and Excel JSON work
    inferred_bonds: tuple[str, ...] = ()
    inferred_core_bonds_only: bool = False
    inferred_sub_bonds_only: bool = False
    inferred_equip_id: str | None = None
    inferred_dir: str | None = None
    inferred_add_method: str | None = None
    inferred_pool: str | None = None
    works_in_deck: bool = False

    @property
    def is_server_side(self) -> bool:
        return self.event_type.startswith("SERVER_")

    def bb_float(self, key: str, default: float = 0.0) -> float:
        return self.blackboard.get(key, default)

    def bb_int(self, key: str, default: int = 0) -> int:
        return int(round(self.blackboard.get(key, float(default))))

    def bb_str(self, key: str, default: str = "") -> str:
        return self.blackboard_str.get(key, default)


@dataclass(frozen=True)
class BandSpec:
    band_id: str
    band_type: int
    effect_id: str
    total_hp: int
    desc: str
    sort_id: int
    inactive_mode_ids: tuple[str, ...]


@dataclass(frozen=True)
class SkillSpec:
    effect_id: str
    band_id: str
    skill_type: int  # 0=NONE, 1=PASSIVE, 2=ACTIVE
    skill_cost: int
    skill_avail_type: int
    skill_avail_count: int
    unlock_type: str | None
    unlock_param: str | None
    unlock_effect_id: str | None
    target_type: str | None
    target_filter_type: str | None
    desc: str
    is_unusable_at_special_recruit: bool = False


@dataclass(frozen=True)
class EffectBuffEntry:
    key: str
    blackboard: dict[str, float]
    blackboard_str: dict[str, str]

    def bb_float(self, key: str, default: float = 0.0) -> float:
        return self.blackboard.get(key, default)

    def bb_int(self, key: str, default: int = 0) -> int:
        return int(round(self.blackboard.get(key, float(default))))

    def bb_str(self, key: str, default: str = "") -> str:
        return self.blackboard_str.get(key, default)


@dataclass(frozen=True)
class EffectSpec:
    effect_id: str
    effect_name: str
    effect_desc: str
    effect_type: int
    continued_round: int
    enemy_price: int
    buffs: tuple[EffectBuffEntry, ...]
    inferred_enemy_key: str | None = None


@dataclass(frozen=True)
class ChoiceSpec:
    choice_event_id: str
    choice_type: int
    selection_type: int
    effect_type: int
    name: str
    desc: str


@dataclass(frozen=True)
class RoundBattleEntry:
    round_num: int
    level_id: str
    boss_id: str | None
    is_sp_prepare: bool


@dataclass(frozen=True)
class TurnInfoSpec:
    round_num: int
    is_boss_turn: bool
    normal_phase_time: int
    boss_turn_hp_reduce_time: int


@dataclass(frozen=True)
class ConstDataSpec:
    shop_refresh_price: int
    max_deck_chess_cnt: int
    max_deck_equipment_chess_cnt: int
    max_battle_chess_cnt: int
    store_cnt_max: int
    cost_player_hp_limit: int
    fallback_bond_id: str
    escaped_single_level_id: str
    escaped_multi_level_id: str
    enemy_data_level_id: str
    template_enemy_normal: str
    template_enemy_elite: str
    template_enemy_special: str
    template_enemy_normal_fly: str
    template_enemy_elite_fly: str
    template_enemy_special_fly: str
    template_enemy_token: str
    template_enemy_token_fly: str
    diy_char_limit_for_levels: dict[int, int]
    raw_v31: Mapping[str, Any] = field(repr=False)
    raw_acd: Mapping[str, Any] = field(repr=False)


@dataclass
class SandboxOverrides:
    enabled: bool = False
    # 经济与商店
    bonus_gold: int = 0
    round_gold_override: int | None = None
    round_gold_curve: tuple[int, ...] = ()
    coin_carry_over: bool = False
    infinite_refresh: bool = False
    refresh_price_override: int | None = None
    free_upgrade: bool = False
    start_shop_level: int = 1
    # 盟约与阵容
    remove_bond_layer_cap: bool = False
    bond_layer_multiplier: float = 1.0
    bond_threshold_delta: int = 0
    char_merge_count: int | None = None
    extra_deploy_limit: int = 0
    # 耐久与 Boss
    bonus_hp: int = 0
    god_mode_no_hp_loss: bool = False
    boss_hp_scale: float = 1.0
    hidden_boss_hp_scale: float | None = None
    boss_hp_override: int | None = None
    hidden_boss_hp_override: int | None = None
    boss_hp_overrides: dict[str, int] = field(default_factory=dict)
    # 敌方波次难度与规模
    round_difficulty_curve: dict[int, dict[str, float]] = field(default_factory=dict)
    round_wave_scores: dict[int, float] = field(default_factory=dict)
    wave_score_scale: float = 1.0
    round_wave_score_scales: dict[int, float] = field(default_factory=dict)
    min_replaced_enemy_count: int | None = None
    max_replaced_enemy_count: int | None = None


DEFAULT_CHAR_ROLL_MODE = "flat_pool"

DEFAULT_SHOP_EQUIP_ODDS: dict[int, dict[int, float]] = {
    1: {1: 1.0, 2: 0.0, 3: 0.0, 4: 0.0, 5: 0.0, 6: 0.0},
    2: {1: 0.35, 2: 0.65, 3: 0.0, 4: 0.0, 5: 0.0, 6: 0.0},
    3: {1: 0.1365, 2: 0.3005, 3: 0.5630, 4: 0.0, 5: 0.0, 6: 0.0},
    4: {1: 0.1040, 2: 0.1880, 3: 0.3530, 4: 0.3550, 5: 0.0, 6: 0.0},
    5: {1: 0.0690, 2: 0.1565, 3: 0.2725, 4: 0.3015, 5: 0.2005, 6: 0.0},
    6: {1: 0.0735, 2: 0.1650, 3: 0.2525, 4: 0.2560, 5: 0.1945, 6: 0.0585},
}

DEFAULT_CHAR_POOL_COPIES: dict[int, int] = {
    1: 24,
    2: 28,
    3: 36,
    4: 32,
    5: 16,
    6: 10,
}

DEFAULT_CHAR_POOL_COPIES_SINGLE: dict[int, int] = {
    1: 12,
    2: 14,
    3: 18,
    4: 16,
    5: 8,
    6: 5,
}

DEFAULT_CHAR_POOL_COPY_OVERRIDES: dict[str, dict[str, int]] = {
    "chess_char_6_19_a": {"single": 4, "multi": 8},  # 缪尔塞思 (char_249_mlyss)
}

NO_BAN_BOND_IDS: frozenset[str] = frozenset(
    {
        "emptyShip",   # 协防干员
        "investShip",  # 投资人
        "maniShip",    # 调和
        "soloShip",    # 独行
        "suntShip",    # 绝技 (weight=0, noSelect=True)
    }
)

_CLIENT_META_CACHE: dict[Path, dict[str, Any]] = {}
_ENEMY_HANDBOOK_NAMES_CACHE: dict[tuple[str, int, int], dict[str, str]] = {}
_ACTIVITY_AUTOCHESS_SLICE_CACHE: dict[tuple[str, int, int], dict[str, Any]] = {}


def _load_enemy_handbook_names(hb_path: Path | None) -> dict[str, str]:
    if hb_path is None or not hb_path.is_file():
        return {}
    try:
        st = hb_path.stat()
        key = (str(hb_path.resolve()), st.st_mtime_ns, st.st_size)
    except OSError:
        return {}
    cached = _ENEMY_HANDBOOK_NAMES_CACHE.get(key)
    if cached is not None:
        return cached
    enemy_names: dict[str, str] = {}
    try:
        eh_raw = json.loads(hb_path.read_text(encoding="utf-8"))
        eh_map = get_ci(eh_raw, "EnemyData", "enemyData") or eh_raw
        if isinstance(eh_map, Mapping):
            for eid, ed in eh_map.items():
                if isinstance(ed, Mapping):
                    nm = str(get_ci(ed, "Name", "name") or "").strip()
                    if nm:
                        enemy_names[str(eid)] = nm
    except Exception:
        pass
    _ENEMY_HANDBOOK_NAMES_CACHE[key] = enemy_names
    return enemy_names


def _load_autochess_activity_slice(table_path: Path) -> Mapping[str, Any]:
    """Load and cache only the AutoChess subtrees of ``activity_table.json`` keyed by (path, mtime_ns, size)."""
    resolved = table_path.resolve()
    try:
        st = resolved.stat()
        cache_key = (str(resolved), st.st_mtime_ns, st.st_size)
    except OSError:
        return json.loads(resolved.read_text(encoding="utf-8"))
    cached = _ACTIVITY_AUTOCHESS_SLICE_CACHE.get(cache_key)
    if cached is not None:
        return cached
    raw_table = json.loads(resolved.read_text(encoding="utf-8"))
    if isinstance(raw_table, Mapping):
        acd = get_ci(raw_table, "AutoChessData", "autoChessData")
        activity = get_ci(raw_table, "Activity", "activity")
        ac_group = (
            get_ci(
                activity,
                "Autochess",
                "AUTOCHESS",
                "AUTOCHESS_SEASON",
                "autochess",
                "defaultAutoChessData",
            )
            if isinstance(activity, Mapping)
            else None
        )
        act3 = ac_group.get("act3autochess") if isinstance(ac_group, Mapping) else None
        if isinstance(acd, Mapping) and act3 is not None:
            sliced = {
                "AutoChessData": acd,
                "Activity": {"Autochess": {"act3autochess": act3}},
            }
            _ACTIVITY_AUTOCHESS_SLICE_CACHE[cache_key] = sliced
            return sliced
    return raw_table


def _load_client_char_meta(table_dir: Path) -> dict[str, Any]:
    """Lazily load and cache compact operator/skill/module/boss metadata from client tables."""
    resolved = table_dir.resolve()
    cached = _CLIENT_META_CACHE.get(resolved)
    if cached is not None:
        return cached

    skill_names: dict[str, str] = {}
    sk_path = resolved / "skill_table.json"
    if sk_path.is_file():
        try:
            sk_raw = json.loads(sk_path.read_text(encoding="utf-8"))
            sk_map = get_ci(sk_raw, "Skills", "skills") or sk_raw
            if isinstance(sk_map, Mapping):
                for sid, sdata in sk_map.items():
                    if not isinstance(sdata, Mapping):
                        continue
                    levels = get_ci(sdata, "Levels", "levels") or []
                    if isinstance(levels, list) and levels and isinstance(levels[0], Mapping):
                        nm = str(get_ci(levels[0], "Name", "name") or "").strip()
                        if nm:
                            skill_names[str(sid)] = nm
        except Exception:
            pass

    modules_by_char: dict[str, list[dict[str, str]]] = {}
    uq_path = resolved / "uniequip_table.json"
    if uq_path.is_file():
        try:
            uq_raw = json.loads(uq_path.read_text(encoding="utf-8"))
            eq_dict = get_ci(uq_raw, "EquipDict", "equipDict") or {}
            char_eq = get_ci(uq_raw, "CharEquip", "charEquip") or {}
            if isinstance(char_eq, Mapping) and isinstance(eq_dict, Mapping):
                for cid, eq_ids in char_eq.items():
                    if not isinstance(eq_ids, list):
                        continue
                    mods: list[dict[str, str]] = []
                    for eq_id in eq_ids:
                        ed = eq_dict.get(str(eq_id))
                        if not isinstance(ed, Mapping):
                            continue
                        type_icon = str(get_ci(ed, "TypeIcon", "typeIcon") or "").strip()
                        type_n1 = str(get_ci(ed, "TypeName1", "typeName1") or "").strip()
                        type_n2 = str(get_ci(ed, "TypeName2", "typeName2") or "").strip()
                        if type_icon.lower() == "original" or type_n1.upper() == "ORIGINAL":
                            continue
                        type_label = f"{type_n1}-{type_n2}" if (type_n1 and type_n2) else (type_icon or type_n1)
                        mods.append(
                            {
                                "equip_id": str(eq_id),
                                "name": str(get_ci(ed, "UniEquipName", "uniEquipName") or eq_id),
                                "type_icon": type_icon,
                                "type_label": type_label,
                            }
                        )
                    if mods:
                        modules_by_char[str(cid)] = mods
        except Exception:
            pass

    chars: dict[str, dict[str, Any]] = {}
    ch_path = resolved / "character_table.json"
    if ch_path.is_file():
        try:
            ch_raw = json.loads(ch_path.read_text(encoding="utf-8"))
            ch_map = get_ci(ch_raw, "Characters", "characters") or ch_raw
            if isinstance(ch_map, Mapping):
                for cid, cdata in ch_map.items():
                    cid_s = str(cid)
                    if not cid_s.startswith("char_") or not isinstance(cdata, Mapping):
                        continue
                    rarity_raw = get_ci(cdata, "Rarity", "rarity")
                    if isinstance(rarity_raw, str) and rarity_raw.startswith("TIER_"):
                        rarity_int = _to_int(rarity_raw.removeprefix("TIER_"), 1) - 1
                    else:
                        rarity_int = _to_int(rarity_raw, 0)
                    pids: list[str] = []
                    seen_p: set[str] = set()
                    mp = get_ci(cdata, "MainPower", "mainPower") or {}
                    sources = [cdata]
                    if isinstance(mp, Mapping):
                        sources.append(mp)
                    sub_p = get_ci(cdata, "SubPower", "subPower") or []
                    if isinstance(sub_p, list):
                        for sp in sub_p:
                            if isinstance(sp, Mapping):
                                sources.append(sp)
                    for src in sources:
                        for pk in ("NationId", "GroupId", "TeamId"):
                            pv = get_ci(src, pk)
                            if pv:
                                pvs = str(pv).strip()
                                if pvs and pvs not in seen_p:
                                    seen_p.add(pvs)
                                    pids.append(pvs)

                    sk_list: list[dict[str, Any]] = []
                    raw_skills = get_ci(cdata, "Skills", "skills") or []
                    if isinstance(raw_skills, list):
                        for idx, rs in enumerate(raw_skills):
                            if not isinstance(rs, Mapping):
                                continue
                            sid = str(get_ci(rs, "SkillId", "skillId") or "").strip()
                            if not sid:
                                continue
                            sk_list.append(
                                {
                                    "skill_index": idx,
                                    "skill_id": sid,
                                    "name": skill_names.get(sid, f"技能{idx + 1}"),
                                }
                            )

                    chars[cid_s] = {
                        "char_id": cid_s,
                        "name": str(get_ci(cdata, "Name", "name") or cid_s),
                        "rarity": rarity_int,  # 5 == 6-star
                        "profession": str(get_ci(cdata, "Profession", "profession") or ""),
                        "is_not_obtainable": bool(get_ci(cdata, "IsNotObtainable", "isNotObtainable", default=False)),
                        "power_ids": tuple(pids),
                        "skills": sk_list,
                        "modules": modules_by_char.get(cid_s, []),
                    }
        except Exception:
            pass

    eh_path = resolved / "enemy_handbook_table.json"
    enemy_names = _load_enemy_handbook_names(eh_path)

    result = {"chars": chars, "enemy_names": enemy_names}
    _CLIENT_META_CACHE[resolved] = result
    return result

DEFAULT_R11_TYPE_SAMPLE_WEIGHTS: dict[str, float] = {
    "equip_supply": 67.0,
    "bounty_elite": 40.0,
    "buff_select": 15.0,
}

# Special Victoria hammers never appear in the regular shop (only from Catherine / Victoria rewards).
DEFAULT_SHOP_EXCLUDED_EQUIPS: frozenset[str] = frozenset(
    {
        "chess_item_2_03_e_a",  # 战栗维式重锤
        "chess_item_3_08_e_a",  # 坚固维式重锤
        "chess_item_3_09_e_a",  # 加速维式重锤
        "chess_item_4_05_e_a",  # 灼燃维式重锤
        "chess_item_5_07_e_a",  # 电流维式重锤
        "chess_item_6_11_e_a",  # 终极维式重锤
    }
)


def is_single_player_mode(mode_id: str | None) -> bool:
    """Return True for single-player / training modes; multi-player & None fall back to multi."""
    if not mode_id:
        return False
    return mode_id.startswith("mode_single_") or mode_id.startswith("mode_training_")


@dataclass(frozen=True)
class SpPrepareGroupSpec:
    ids: tuple[str, ...]
    weight: float = 1.0


@dataclass(frozen=True)
class SpPreparePoolsConfig:
    r3_bounty_normal: tuple[str, ...] = ()
    r9_bounty_boss: tuple[str, ...] = ()
    r11_bounty_elite: tuple[str, ...] = ()
    r11_buff_select: tuple[str, ...] = ()
    r11_equip_supply: tuple[str, ...] = ()
    r3_bounty_normal_groups: tuple[SpPrepareGroupSpec, ...] = ()
    r9_bounty_boss_groups: tuple[SpPrepareGroupSpec, ...] = ()
    r11_bounty_elite_groups: tuple[SpPrepareGroupSpec, ...] = ()
    r11_buff_select_groups: tuple[SpPrepareGroupSpec, ...] = ()
    r11_equip_supply_groups: tuple[SpPrepareGroupSpec, ...] = ()
    r11_type_sample_weights: dict[str, float] = field(
        default_factory=lambda: dict(DEFAULT_R11_TYPE_SAMPLE_WEIGHTS)
    )

DEFAULT_EQUIP_POOL_COPIES: dict[int, int] = {
    1: 4,
    2: 6,
    3: 7,
    4: 8,
    5: 7,
    6: 3,
}

DEFAULT_EQUIP_POOL_COPY_OVERRIDES: dict[str, int] = {
    "chess_item_2_06_e_a": 5,  # 简易通讯机
    "chess_item_5_05_e_a": 6,  # 天马之盔
    "chess_item_5_06_e_a": 5,  # 投机骰子
    "chess_item_5_12_e_a": 5,  # 驱逐者瓦斯
}

DEFAULT_EQUIP_SELL_PRICE_BY_TIER: dict[int, int] = {
    1: 0,
    2: 0,
    3: 0,
    4: 0,
    5: 0,
    6: 0,
}

DEFAULT_LEAK_HP_WEIGHTS: dict[str, int] = {
    "normal": 1,
    "elite": 1,
    "special": 1,
    "token": 0,
    "boss": 1,
}

DEFAULT_NAMED_REWARD_POOLS: dict[str, list[tuple[str, float]]] = {
    "pool_equip_vict": [
        ("chess_item_2_03_e_a", 19.5),
        ("chess_item_3_08_e_a", 19.5),
        ("chess_item_3_09_e_a", 19.5),
        ("chess_item_4_05_e_a", 19.5),
        ("chess_item_5_07_e_a", 19.5),
        ("chess_item_6_11_e_a", 2.5),
    ],
    "pool_equip_vict_base": [
        ("chess_item_1_01_e_a", 50.0),
        ("chess_item_2_03_e_a", 10.0),
        ("chess_item_3_08_e_a", 10.0),
        ("chess_item_3_09_e_a", 10.0),
        ("chess_item_4_05_e_a", 10.0),
        ("chess_item_5_07_e_a", 10.0),
    ],
    "pool_equip_vict_golden": [
        ("chess_item_2_03_e_a", 19.5),
        ("chess_item_3_08_e_a", 19.5),
        ("chess_item_3_09_e_a", 19.5),
        ("chess_item_4_05_e_a", 19.5),
        ("chess_item_5_07_e_a", 19.5),
        ("chess_item_6_11_e_a", 2.5),
    ],
    "pool_equip_kjeragbond2": [
        ("chess_item_4_10_e_a", 100.0),
    ],
    "pool_equip_sargon_coin": [
        ("chess_item_1_03_e_a", 30.0),
        ("chess_item_2_04_e_a", 60.0),
        ("chess_item_5_03_e_a", 10.0),
    ],
    "pool_equip_garrison_119": [
        ("chess_item_2_10_e_a", 1.0),
        ("chess_item_3_02_e_a", 1.0),
        ("chess_item_1_04_e_a", 1.0),
    ],
    "pool_chess_glady": [
        ("chess_char_1_03_a", 25.0),
        ("chess_char_2_24_a", 25.0),
        ("chess_char_3_10_a", 25.0),
        ("chess_char_3_11_a", 25.0),
    ],
}


@dataclass
class ServerBalanceConfig:
    shop_char_odds: dict[int, dict[int, float]]
    shop_equip_odds: dict[int, dict[int, float]]
    char_pool_copies: dict[int, int]
    equip_pool_copies: dict[int, int]
    equip_sell_base: dict[int, int]
    equip_sell_golden: dict[int, int]
    round_base_gold_default: dict[int, int]
    round_base_gold_by_mode: dict[str, dict[int, int]]
    coin_carry_over: bool
    win_streak_bonus: dict[int, int]
    leak_hp_weights: dict[str, int]
    leak_hp_cap: int
    difficulty_schedule: dict[str, dict[str, Any]]
    difficulty_schedule_by_version: dict[str, dict[str, dict[str, Any]]]
    named_reward_pools: dict[str, list[tuple[str, float]]]
    sandbox: SandboxOverrides
    char_roll_mode: str = DEFAULT_CHAR_ROLL_MODE
    char_pool_copies_single: dict[int, int] = field(
        default_factory=lambda: dict(DEFAULT_CHAR_POOL_COPIES_SINGLE)
    )
    char_pool_copy_overrides: dict[str, dict[str, int]] = field(
        default_factory=lambda: {k: dict(v) for k, v in DEFAULT_CHAR_POOL_COPY_OVERRIDES.items()}
    )
    equip_pool_copy_overrides: dict[str, int] = field(
        default_factory=lambda: dict(DEFAULT_EQUIP_POOL_COPY_OVERRIDES)
    )
    shop_excluded_equips: frozenset[str] = field(
        default_factory=lambda: DEFAULT_SHOP_EXCLUDED_EQUIPS
    )
    sp_prepare_pools: SpPreparePoolsConfig = field(default_factory=SpPreparePoolsConfig)
    band_random_exclude_effect_ids: frozenset[str] = field(default_factory=frozenset)

    def get_char_pool_copies(
        self,
        tier: int,
        mode_id: str | None = None,
        *,
        chess_id: str | None = None,
    ) -> int:
        is_single = is_single_player_mode(mode_id)
        bucket = "single" if is_single else "multi"
        if chess_id and chess_id in self.char_pool_copy_overrides:
            ov = self.char_pool_copy_overrides[chess_id]
            if isinstance(ov, Mapping):
                if bucket in ov:
                    return max(0, int(ov[bucket]))
            else:
                return max(0, int(ov))
        table = self.char_pool_copies_single if is_single else self.char_pool_copies
        fallback = DEFAULT_CHAR_POOL_COPIES_SINGLE if is_single else DEFAULT_CHAR_POOL_COPIES
        return max(0, int(table.get(tier, fallback.get(tier, 8 if is_single else 16))))

    def get_difficulty_schedule(self, mode_id: str, version_id: str | None = None) -> dict[str, Any] | None:
        if version_id:
            ver_map = self.difficulty_schedule_by_version.get(version_id)
            if ver_map and mode_id in ver_map:
                return ver_map[mode_id]
        return self.difficulty_schedule.get(mode_id)

    def get_round_gold(self, mode_id: str, round_num: int) -> int:
        sb = self.sandbox
        if sb.enabled:
            if sb.round_gold_curve:
                idx = max(0, min(len(sb.round_gold_curve) - 1, int(round_num) - 1))
                return max(0, int(sb.round_gold_curve[idx]))
            if sb.round_gold_override is not None:
                return max(0, int(sb.round_gold_override))
        mode_curve = self.round_base_gold_by_mode.get(mode_id)
        if mode_curve:
            if round_num in mode_curve:
                return mode_curve[round_num]
            max_r = max(mode_curve)
            return mode_curve[max_r]
        if round_num in self.round_base_gold_default:
            return self.round_base_gold_default[round_num]
        if self.round_base_gold_default:
            return self.round_base_gold_default[max(self.round_base_gold_default)]
        return 10

    def effective_coin_carry_over(self) -> bool:
        return self.coin_carry_over or (self.sandbox.enabled and self.sandbox.coin_carry_over)


# ---------------------------------------------------------------------------
# Discovery & loading
# ---------------------------------------------------------------------------


def discover_activity_table_path(explicit_path: str | Path | None = None) -> Path:
    """Locate ``activity_table.json`` via explicit path, env var, runtime_paths, or workspace walk."""
    searched: list[Path] = []
    if explicit_path is not None:
        p = Path(explicit_path).expanduser().resolve()
        if p.is_file():
            return p
        raise AutoChessCatalogError(
            f"未找到指定的活动数据表（activity_table.json）：{p}"
        )

    env_path = os.environ.get("ARKBATTLE_ACTIVITY_TABLE")
    if env_path:
        p = Path(env_path).expanduser().resolve()
        searched.append(p)
        if p.is_file():
            return p

    try:
        from arkstudio.core.runtime_paths import resolve_client_data_file

        rt_cand = resolve_client_data_file("activity_table.json")
        if rt_cand is not None and rt_cand.is_file():
            return rt_cand
    except Exception:
        pass

    env_cd_dir = os.environ.get("ARKSTUDIO_CLIENT_DATA_DIR", "").strip()
    if env_cd_dir:
        cand = Path(env_cd_dir).expanduser().resolve() / "activity_table.json"
        searched.append(cand)
        if cand.is_file():
            return cand

    env_state_root = os.environ.get("ARKSTUDIO_STATE_ROOT", "").strip()
    if env_state_root:
        cand = Path(env_state_root).expanduser().resolve() / "client_data" / "activity_table.json"
        searched.append(cand)
        if cand.is_file():
            return cand

    rel_candidates = (
        Path("state/client_data/activity_table.json"),
        Path("ark-battle/state/client_data/activity_table.json"),
        Path("analysis/hotupdate/current/client_data/activity_table.json"),
        Path("analysis/client_data/activity_table.json"),
    )

    roots: list[Path] = []
    for anchor in (Path(__file__).resolve().parent, Path.cwd().resolve()):
        cur = anchor
        for _ in range(7):
            if cur not in roots:
                roots.append(cur)
            if cur.parent == cur:
                break
            cur = cur.parent

    for root in roots:
        for rel in rel_candidates:
            cand = root / rel
            if cand not in searched:
                searched.append(cand)
            if cand.is_file():
                return cand

    raise AutoChessCatalogError(
        "未找到游戏活动数据表（activity_table.json），请先前往「环境配置」提取客户端数据。"
    )


def default_balance_path() -> Path:
    return Path(__file__).resolve().parent / "server_balance.json"


def _load_server_balance(
    balance_path: str | Path | None = None,
    overrides: Mapping[str, Any] | None = None,
) -> ServerBalanceConfig:
    path = Path(balance_path).resolve() if balance_path is not None else default_balance_path()
    if not path.is_file():
        raise AutoChessCatalogError(f"AutoChess server_balance.json not found: {path}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if overrides:
        raw = _deep_merge(raw, overrides)

    odds_root = raw.get("shop_tier_odds", {})
    char_roll_mode = str(odds_root.get("char_roll_mode") or DEFAULT_CHAR_ROLL_MODE).strip().lower()
    if char_roll_mode not in ("flat_pool", "tier_first"):
        char_roll_mode = DEFAULT_CHAR_ROLL_MODE
    char_odds = {
        int(lv): {int(t): float(p) for t, p in dist.items()}
        for lv, dist in odds_root.get("char", {}).items()
    }
    raw_equip_odds = odds_root.get("equip")
    if isinstance(raw_equip_odds, Mapping) and raw_equip_odds:
        equip_odds = {
            int(lv): {int(t): float(p) for t, p in dist.items()}
            for lv, dist in raw_equip_odds.items()
        }
    else:
        equip_odds = {lv: dict(dist) for lv, dist in DEFAULT_SHOP_EQUIP_ODDS.items()}

    raw_char_copies = raw.get("char_pool_copies")
    char_copies = (
        {int(k): int(v) for k, v in raw_char_copies.items() if not str(k).startswith("_")}
        if isinstance(raw_char_copies, Mapping)
        else dict(DEFAULT_CHAR_POOL_COPIES)
    )
    raw_char_copies_single = raw.get("char_pool_copies_single")
    char_copies_single = (
        {int(k): int(v) for k, v in raw_char_copies_single.items() if not str(k).startswith("_")}
        if isinstance(raw_char_copies_single, Mapping)
        else dict(DEFAULT_CHAR_POOL_COPIES_SINGLE)
    )
    raw_char_copy_overrides = raw.get("char_pool_copy_overrides")
    char_copy_overrides: dict[str, dict[str, int]] = {}
    if isinstance(raw_char_copy_overrides, Mapping):
        for k, v in raw_char_copy_overrides.items():
            if str(k).startswith("_"):
                continue
            if isinstance(v, Mapping):
                char_copy_overrides[str(k)] = {
                    str(bk): int(bv)
                    for bk, bv in v.items()
                    if not str(bk).startswith("_")
                }
            else:
                char_copy_overrides[str(k)] = {"single": int(v), "multi": int(v)}
    else:
        char_copy_overrides = {k: dict(v) for k, v in DEFAULT_CHAR_POOL_COPY_OVERRIDES.items()}
    raw_equip_copies = raw.get("equip_pool_copies")
    equip_copies = (
        {int(k): int(v) for k, v in raw_equip_copies.items() if not str(k).startswith("_")}
        if isinstance(raw_equip_copies, Mapping)
        else dict(DEFAULT_EQUIP_POOL_COPIES)
    )
    raw_equip_overrides = raw.get("equip_pool_copy_overrides")
    equip_copy_overrides = (
        {str(k): int(v) for k, v in raw_equip_overrides.items() if not str(k).startswith("_")}
        if isinstance(raw_equip_overrides, Mapping)
        else dict(DEFAULT_EQUIP_POOL_COPY_OVERRIDES)
    )
    raw_shop_excluded = raw.get("shop_excluded_equips")
    shop_excluded_equips = (
        frozenset(str(x).strip() for x in raw_shop_excluded if str(x).strip())
        if isinstance(raw_shop_excluded, (list, tuple, set, frozenset))
        else DEFAULT_SHOP_EXCLUDED_EQUIPS
    )

    sell_raw = raw.get("equip_sell_price", {})
    sell_base = dict(DEFAULT_EQUIP_SELL_PRICE_BY_TIER)
    sell_base.update({int(k): int(v) for k, v in sell_raw.get("base_by_tier", {}).items()})
    sell_golden = dict(DEFAULT_EQUIP_SELL_PRICE_BY_TIER)
    sell_golden.update({int(k): int(v) for k, v in sell_raw.get("golden_by_tier", {}).items()})

    gold_raw = raw["round_base_gold"]
    gold_default = {int(k): int(v) for k, v in gold_raw["default"].items()}
    gold_by_mode: dict[str, dict[int, int]] = {}
    for mk, mv in gold_raw.items():
        if mk.startswith("_") or mk in ("default", "coin_carry_over", "win_streak_bonus"):
            continue
        if isinstance(mv, Mapping):
            gold_by_mode[mk] = {int(rk): int(rv) for rk, rv in mv.items()}
    win_streak_bonus = {int(k): int(v) for k, v in gold_raw.get("win_streak_bonus", {}).items()}

    leak_raw = raw.get("leak_hp_weights", {})
    leak_weights = dict(DEFAULT_LEAK_HP_WEIGHTS)
    leak_weights.update(
        {
            str(k): int(v)
            for k, v in leak_raw.items()
            if not str(k).startswith("_") and k != "round_cap"
        }
    )
    leak_cap = int(leak_raw.get("round_cap", 10))

    diff_sched = {
        str(k): dict(v)
        for k, v in raw.get("single_difficulty_schedule", {}).items()
        if not str(k).startswith("_") and isinstance(v, Mapping)
    }

    diff_sched_by_ver: dict[str, dict[str, dict[str, Any]]] = {}
    for vk, vmap in raw.get("single_difficulty_schedule_by_version", {}).items():
        if str(vk).startswith("_") or not isinstance(vmap, Mapping):
            continue
        diff_sched_by_ver[str(vk)] = {
            str(mk): dict(mv)
            for mk, mv in vmap.items()
            if not str(mk).startswith("_") and isinstance(mv, Mapping)
        }

    named_pools: dict[str, list[tuple[str, float]]] = {
        pk: list(entries) for pk, entries in DEFAULT_NAMED_REWARD_POOLS.items()
    }
    for pk, entries in raw.get("named_reward_pools", {}).items():
        if str(pk).startswith("_") or not isinstance(entries, list):
            continue
        named_pools[str(pk)] = [(str(e["id"]), float(e.get("weight", 1.0))) for e in entries]

    sp_raw = raw.get("sp_prepare_pools") or {}
    r11_weights_raw = sp_raw.get("r11_type_sample_weights")
    r11_weights = (
        {
            str(k): float(v)
            for k, v in r11_weights_raw.items()
            if not str(k).startswith("_")
        }
        if isinstance(r11_weights_raw, Mapping) and r11_weights_raw
        else dict(DEFAULT_R11_TYPE_SAMPLE_WEIGHTS)
    )
    def _parse_sp_groups(raw_groups: Any) -> tuple[SpPrepareGroupSpec, ...]:
        if not isinstance(raw_groups, list):
            return ()
        out: list[SpPrepareGroupSpec] = []
        for entry in raw_groups:
            if not isinstance(entry, Mapping):
                continue
            ids = _to_str_tuple(entry.get("ids"))
            if not ids:
                continue
            out.append(SpPrepareGroupSpec(ids=ids, weight=max(0.0, _to_float(entry.get("weight"), 1.0))))
        return tuple(out)

    sp_prepare_pools = SpPreparePoolsConfig(
        r3_bounty_normal=_to_str_tuple(sp_raw.get("r3_bounty_normal")),
        r9_bounty_boss=_to_str_tuple(sp_raw.get("r9_bounty_boss")),
        r11_bounty_elite=_to_str_tuple(sp_raw.get("r11_bounty_elite")),
        r11_buff_select=_to_str_tuple(sp_raw.get("r11_buff_select")),
        r11_equip_supply=_to_str_tuple(sp_raw.get("r11_equip_supply")),
        r3_bounty_normal_groups=_parse_sp_groups(sp_raw.get("r3_bounty_normal_groups")),
        r9_bounty_boss_groups=_parse_sp_groups(sp_raw.get("r9_bounty_boss_groups")),
        r11_bounty_elite_groups=_parse_sp_groups(sp_raw.get("r11_bounty_elite_groups")),
        r11_buff_select_groups=_parse_sp_groups(sp_raw.get("r11_buff_select_groups")),
        r11_equip_supply_groups=_parse_sp_groups(sp_raw.get("r11_equip_supply_groups")),
        r11_type_sample_weights=r11_weights,
    )
    band_random_exclude = frozenset(_to_str_tuple(raw.get("band_random_exclude_effect_ids")))

    sb_raw = raw.get("sandbox_overrides", {})
    if sb_raw is None:
        sb_raw = {}
    elif not isinstance(sb_raw, Mapping):
        raise ValueError("规则参数「sandbox_overrides」必须是 JSON 对象")

    raw_curve = sb_raw.get("round_gold_curve")
    parsed_curve: tuple[int, ...] = ()
    if raw_curve is not None:
        if not isinstance(raw_curve, (list, tuple)):
            raise ValueError("规则参数「round_gold_curve」必须是整数数组")
        vals = [
            _safe_int(x, 0, 0, 255, "round_gold_curve")
            for x in list(raw_curve)[:30]
        ]
        parsed_curve = tuple(vals)

    gold_ov = _safe_int_opt(sb_raw.get("round_gold_override"), 0, 255, "round_gold_override")
    ref_ov = _safe_int_opt(sb_raw.get("refresh_price_override"), 0, 20, "refresh_price_override")
    merge_cnt = _safe_int_opt(sb_raw.get("char_merge_count"), 2, 6, "char_merge_count")

    hidden_boss_hp_scale = _safe_float_opt(
        sb_raw.get("hidden_boss_hp_scale"), 0.05, 20.0, "hidden_boss_hp_scale"
    )
    boss_hp_ov = _safe_int_opt(sb_raw.get("boss_hp_override"), 1, 2_000_000_000, "boss_hp_override")
    hidden_boss_hp_ov = _safe_int_opt(
        sb_raw.get("hidden_boss_hp_override"), 1, 2_000_000_000, "hidden_boss_hp_override"
    )

    raw_boss_hp_overrides = sb_raw.get("boss_hp_overrides")
    parsed_boss_hp_overrides: dict[str, int] = {}
    if raw_boss_hp_overrides is not None:
        if not isinstance(raw_boss_hp_overrides, Mapping):
            raise ValueError("规则参数「boss_hp_overrides」必须是 JSON 对象")
        for bk, bv in raw_boss_hp_overrides.items():
            bk_s = str(bk).strip()
            if not bk_s:
                continue
            val_i = _safe_int_opt(bv, 1, 2_000_000_000, f"boss_hp_overrides.{bk_s}")
            if val_i is not None:
                parsed_boss_hp_overrides[bk_s] = val_i

    raw_diff_curve = sb_raw.get("round_difficulty_curve")
    parsed_diff_curve: dict[int, dict[str, float]] = {}
    if raw_diff_curve is not None:
        if not isinstance(raw_diff_curve, Mapping):
            raise ValueError("规则参数「round_difficulty_curve」必须是 JSON 对象")
        for rk, rv in raw_diff_curve.items():
            r_num = _safe_int(rk, 0, -1_000_000, 1_000_000, "round_difficulty_curve")
            if r_num < 1 or r_num > 15:
                raise ValueError(f"规则参数「round_difficulty_curve」回合编号必须在 1~15 之间，收到：{rk}")
            if rv is None:
                continue
            if not isinstance(rv, Mapping):
                raise ValueError(f"规则参数「round_difficulty_curve.{r_num}」必须是 JSON 对象")
            parsed_diff_curve[r_num] = {
                "hp": _safe_float(rv.get("hp"), 1.0, 0.05, 100.0, f"round_difficulty_curve.{r_num}.hp"),
                "atk": _safe_float(rv.get("atk"), 1.0, 0.05, 50.0, f"round_difficulty_curve.{r_num}.atk"),
                "aspd": _safe_float(rv.get("aspd"), 0.0, -100.0, 300.0, f"round_difficulty_curve.{r_num}.aspd"),
                "mspd": _safe_float(rv.get("mspd"), 0.0, -0.8, 3.0, f"round_difficulty_curve.{r_num}.mspd"),
            }

    raw_round_scores = sb_raw.get("round_wave_scores")
    parsed_round_scores: dict[int, float] = {}
    if raw_round_scores is not None:
        if not isinstance(raw_round_scores, Mapping):
            raise ValueError("规则参数「round_wave_scores」必须是 JSON 对象")
        for rk, rv in raw_round_scores.items():
            r_num = _safe_int(rk, 0, -1_000_000, 1_000_000, "round_wave_scores")
            if r_num < 1 or r_num > 15:
                raise ValueError(f"规则参数「round_wave_scores」回合编号必须在 1~15 之间，收到：{rk}")
            val_f = _safe_float_opt(rv, 0.0, 50_000_000.0, f"round_wave_scores.{r_num}")
            if val_f is not None:
                parsed_round_scores[r_num] = val_f

    wave_score_scale = _safe_float(sb_raw.get("wave_score_scale"), 1.0, 0.1, 20.0, "wave_score_scale")

    raw_round_ws = sb_raw.get("round_wave_score_scales")
    parsed_round_ws: dict[int, float] = {}
    if raw_round_ws is not None:
        if not isinstance(raw_round_ws, Mapping):
            raise ValueError("规则参数「round_wave_score_scales」必须是 JSON 对象")
        for rk, rv in raw_round_ws.items():
            r_num = _safe_int(rk, 0, -1_000_000, 1_000_000, "round_wave_score_scales")
            if r_num < 1 or r_num > 15:
                raise ValueError(f"规则参数「round_wave_score_scales」回合编号必须在 1~15 之间，收到：{rk}")
            val_f = _safe_float_opt(rv, 0.1, 20.0, f"round_wave_score_scales.{r_num}")
            if val_f is not None:
                parsed_round_ws[r_num] = val_f

    min_rep_cnt = _safe_int_opt(sb_raw.get("min_replaced_enemy_count"), 1, 20, "min_replaced_enemy_count")
    max_rep_cnt = _safe_int_opt(sb_raw.get("max_replaced_enemy_count"), 1, 30, "max_replaced_enemy_count")
    if min_rep_cnt is not None and max_rep_cnt is not None and max_rep_cnt < min_rep_cnt:
        max_rep_cnt = min_rep_cnt

    sandbox = SandboxOverrides(
        enabled=bool(sb_raw.get("enabled", False)),
        bonus_gold=_safe_int(sb_raw.get("bonus_gold"), 0, -50, 255, "bonus_gold"),
        round_gold_override=gold_ov,
        round_gold_curve=parsed_curve,
        coin_carry_over=bool(sb_raw.get("coin_carry_over", False)),
        infinite_refresh=bool(sb_raw.get("infinite_refresh", False)),
        refresh_price_override=ref_ov,
        free_upgrade=bool(sb_raw.get("free_upgrade", False)),
        start_shop_level=_safe_int(sb_raw.get("start_shop_level"), 1, 1, 6, "start_shop_level"),
        remove_bond_layer_cap=bool(sb_raw.get("remove_bond_layer_cap", False)),
        bond_layer_multiplier=_safe_float(sb_raw.get("bond_layer_multiplier"), 1.0, 0.1, 20.0, "bond_layer_multiplier"),
        bond_threshold_delta=_safe_int(sb_raw.get("bond_threshold_delta"), 0, -3, 3, "bond_threshold_delta"),
        char_merge_count=merge_cnt,
        extra_deploy_limit=_safe_int(sb_raw.get("extra_deploy_limit"), 0, -5, 24, "extra_deploy_limit"),
        bonus_hp=_safe_int(sb_raw.get("bonus_hp"), 0, -24, 500, "bonus_hp"),
        god_mode_no_hp_loss=bool(sb_raw.get("god_mode_no_hp_loss", False)),
        boss_hp_scale=_safe_float(sb_raw.get("boss_hp_scale"), 1.0, 0.05, 20.0, "boss_hp_scale"),
        hidden_boss_hp_scale=hidden_boss_hp_scale,
        boss_hp_override=boss_hp_ov,
        hidden_boss_hp_override=hidden_boss_hp_ov,
        boss_hp_overrides=parsed_boss_hp_overrides,
        round_difficulty_curve=parsed_diff_curve,
        round_wave_scores=parsed_round_scores,
        wave_score_scale=wave_score_scale,
        round_wave_score_scales=parsed_round_ws,
        min_replaced_enemy_count=min_rep_cnt,
        max_replaced_enemy_count=max_rep_cnt,
    )

    return ServerBalanceConfig(
        shop_char_odds=char_odds,
        shop_equip_odds=equip_odds,
        char_pool_copies=char_copies,
        equip_pool_copies=equip_copies,
        equip_sell_base=sell_base,
        equip_sell_golden=sell_golden,
        round_base_gold_default=gold_default,
        round_base_gold_by_mode=gold_by_mode,
        coin_carry_over=bool(gold_raw.get("coin_carry_over", False)),
        win_streak_bonus=win_streak_bonus,
        leak_hp_weights=leak_weights,
        leak_hp_cap=leak_cap,
        difficulty_schedule=diff_sched,
        difficulty_schedule_by_version=diff_sched_by_ver,
        named_reward_pools=named_pools,
        sandbox=sandbox,
        char_roll_mode=char_roll_mode,
        char_pool_copies_single=char_copies_single,
        char_pool_copy_overrides=char_copy_overrides,
        equip_pool_copy_overrides=equip_copy_overrides,
        shop_excluded_equips=shop_excluded_equips,
        sp_prepare_pools=sp_prepare_pools,
        band_random_exclude_effect_ids=band_random_exclude,
    )


def _deep_merge(base: dict[str, Any], patch: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in patch.items():
        if isinstance(v, Mapping) and isinstance(out.get(k), Mapping):
            out[k] = _deep_merge(dict(out[k]), v)
        else:
            out[k] = v
    return out


# Virtual balance revisions that reuse an existing 2.8.01 client FlatBuffers snapshot
# while applying a distinct server difficulty curve and optional in-memory client overrides.
_VIRTUAL_BALANCE_REVISIONS: dict[str, dict[str, Any]] = {
    "V3_1_1_102": {
        "client_version_id": "V3_1_1",
        "sort_id": 3,
        "enroll_id": "act3autochess_hotfix2",
        "start_time": 1797984000,  # 2026-12-23
        "end_time": 4092580799,
        "default_client_overrides": {
            "effect_buffs": {
                # 1.0.2 (12/23 平衡性2) R3 adds +5% HP, +5 ASPD, +15% MSPD via [aceffect_enemy_15, aceffect_enemy_1]
                "aceffect_enemy_1": {"0:move_speed": 0.15},
                "aceffect_enemy_15": {"0:max_hp": 1.05, "1:attack_speed": 5.0},
            }
        },
    },
}


def _format_version_label(
    version_id: str,
    season_name: str,
    enroll_id: str | None,
    *,
    is_latest: bool,
) -> str:
    season = season_name or "规程"
    if version_id == "V3_1_1_102":
        base = f"{season} 序列I 1.0.2（12/23 平衡性2）"
    elif version_id == "V3_1_1":
        base = f"{season} 序列I 1.0.1（12/02 平衡性1）"
    elif version_id == "V3_1":
        base = f"{season} 序列I（11/08 初版）"
    elif enroll_id:
        base = f"{season} {version_id} ({enroll_id})"
    else:
        base = f"{season} {version_id}"
    return f"{base} [最新]" if is_latest else base


def _collect_version_specs(
    available_ids: Sequence[str],
    acd: Mapping[str, Any],
) -> tuple[VersionInfoSpec, ...]:
    raw_vinfo = get_ci(acd, "VersionInfoDict", "versionInfoDict", default={}) or {}
    parsed: list[tuple[int, str, str, dict[str, Any]]] = []
    for vid in available_ids:
        vmeta = _VIRTUAL_BALANCE_REVISIONS.get(vid)
        client_vid = str(vmeta["client_version_id"]) if vmeta else vid
        meta = raw_vinfo.get(client_vid) if isinstance(raw_vinfo, Mapping) else None
        meta_d = dict(meta) if isinstance(meta, Mapping) else {}
        if vmeta:
            meta_d.update(
                {
                    "SortId": vmeta["sort_id"],
                    "EnrollId": vmeta["enroll_id"],
                    "StartTime": vmeta["start_time"],
                    "EndTime": vmeta["end_time"],
                }
            )
        sort_id = _to_int(get_ci(meta_d, "SortId"), 0)
        parsed.append((sort_id, vid, client_vid, meta_d))

    # Order newest first: highest SortId first, then known version preference
    pref_rank = {"V3_1_1_102": 400, "V3_1_1": 300, "V3_1": 200, "V3_0": 100}
    parsed.sort(key=lambda item: (item[0], pref_rank.get(item[1], 0), item[1]), reverse=True)

    specs: list[VersionInfoSpec] = []
    for idx, (sort_id, vid, client_vid, meta_d) in enumerate(parsed):
        is_latest = idx == 0
        season_name = str(get_ci(meta_d, "SeasonName") or "规程")
        enroll_id = get_ci(meta_d, "EnrollId") or None
        specs.append(
            VersionInfoSpec(
                version_id=vid,
                client_version_id=client_vid,
                activity_id=str(get_ci(meta_d, "ActivityId") or "act3autochess"),
                season_name=season_name,
                season_year=str(get_ci(meta_d, "SeasonYear") or ""),
                sort_id=sort_id,
                start_time=_to_int(get_ci(meta_d, "StartTime"), 0),
                end_time=_to_int(get_ci(meta_d, "EndTime"), 0),
                enroll_id=str(enroll_id) if enroll_id else None,
                label=_format_version_label(vid, season_name, str(enroll_id) if enroll_id else None, is_latest=is_latest),
                is_latest=is_latest,
            )
        )
    return tuple(specs)


def _extract_autochess_roots(
    raw_table: Mapping[str, Any],
    version_id: str | None = None,
) -> tuple[str, str, Mapping[str, Any], Mapping[str, Any], tuple[VersionInfoSpec, ...], dict[str, Any]]:
    """Extract ``(version_id, client_version_id, act3_version_dict, auto_chess_data_dict, available_versions, default_client_overrides)``."""
    # Top-level AutoChessData / autoChessData
    acd = get_ci(raw_table, "AutoChessData", "autoChessData")
    if not isinstance(acd, Mapping):
        raise AutoChessCatalogError("activity_table.json is missing AutoChessData / autoChessData")

    activity = get_ci(raw_table, "Activity", "activity")
    if not isinstance(activity, Mapping):
        raise AutoChessCatalogError("activity_table.json is missing Activity / activity")

    ac_group = get_ci(
        activity,
        "Autochess",
        "AUTOCHESS",
        "AUTOCHESS_SEASON",
        "autochess",
        "defaultAutoChessData",
    )
    if not isinstance(ac_group, Mapping):
        raise AutoChessCatalogError(
            "activity_table.json is missing Activity.Autochess / activity.AUTOCHESS[_SEASON]"
        )

    act3 = ac_group.get("act3autochess")
    if act3 is None:
        raise AutoChessCatalogError("activity_table.json is missing act3autochess entry")

    # Collect ALL version entries across list [{"V3_1": {...}}, {"V3_1_1": {...}}] or mapping {"V3_1": {...}, ...}
    versions_map: dict[str, Mapping[str, Any]] = {}
    if isinstance(act3, list):
        for entry in act3:
            if not isinstance(entry, Mapping):
                continue
            for k, v in entry.items():
                if isinstance(v, Mapping):
                    versions_map[str(k)] = v
    elif isinstance(act3, Mapping):
        for k, v in act3.items():
            if isinstance(v, Mapping):
                versions_map[str(k)] = v
    else:
        raise AutoChessCatalogError(f"Unsupported act3autochess container type: {type(act3)}")

    if not versions_map:
        raise AutoChessCatalogError("No valid version mapping found under act3autochess")

    all_ids: list[str] = list(versions_map.keys())
    # Expose virtual 1.0.2 balance revision when full 2.8.01 act3autochess tables (V3_1 + V3_1_1) are present
    for v_id, v_cfg in _VIRTUAL_BALANCE_REVISIONS.items():
        base_cid = str(v_cfg["client_version_id"])
        if base_cid in versions_map and ("V3_1" in versions_map or version_id == v_id):
            if v_id not in all_ids:
                all_ids.append(v_id)

    available_versions = _collect_version_specs(all_ids, acd)
    if version_id is not None:
        req = str(version_id).strip()
        if req in versions_map:
            return req, req, versions_map[req], acd, available_versions, {}
        vmeta = _VIRTUAL_BALANCE_REVISIONS.get(req)
        if vmeta and str(vmeta["client_version_id"]) in versions_map:
            cid = str(vmeta["client_version_id"])
            return req, cid, versions_map[cid], acd, available_versions, dict(vmeta.get("default_client_overrides") or {})
        avail_str = ", ".join(v.version_id for v in available_versions)
        raise AutoChessCatalogError(
            f"Unknown AutoChess version_id={req!r}. Available versions: {avail_str}"
        )

    top_spec = available_versions[0]
    vmeta = _VIRTUAL_BALANCE_REVISIONS.get(top_spec.version_id)
    def_ov = dict(vmeta.get("default_client_overrides") or {}) if vmeta else {}
    return top_spec.version_id, top_spec.client_version_id, versions_map[top_spec.client_version_id], acd, available_versions, def_ov


# ---------------------------------------------------------------------------
# Garrison description inference (for FlatBuffers dumps lacking ValueStr)
# ---------------------------------------------------------------------------


def _infer_garrison_metadata(
    effect_type: str | None,
    desc: str,
    bb_num: Mapping[str, float],
    bb_str: Mapping[str, str],
    bond_by_name: Mapping[str, str],
    trap_by_name: Mapping[str, str],
) -> tuple[tuple[str, ...], bool, bool, str | None, str | None, str | None, str | None, bool]:
    plain = _strip_rich_tags(desc or "")
    works_in_deck = ("整备区也生效" in plain) or (bb_str.get("conditionkey") == "in_deck_or_board")

    # 1. Target bonds
    bonds: list[str] = []
    bb_bond = bb_str.get("bond") or bb_str.get("bond_id") or ""
    if bb_bond:
        for part in re.split(r"[,;|/]", bb_bond):
            part = part.strip()
            if part:
                bonds.append(part)
    if not bonds:
        # Handle split multi-garrison cards where Garrison #1 carries combined UI text
        # with distinct +N amounts per bond (e.g. "【卡西米尔】层数+2，【迅捷】层数+1"
        # while Garrison #2 separately handles "【迅捷】层数+1").
        per_bond_nums: list[tuple[str, int]] = []
        for m in re.finditer(r"【([^】]+)】(?:[^【，。\n]*?)\+(\d+)", plain):
            bname = m.group(1)
            if bname in bond_by_name:
                per_bond_nums.append((bond_by_name[bname], int(m.group(2))))
        distinct_vals = {val for _, val in per_bond_nums}
        if len(per_bond_nums) >= 2 and len(distinct_vals) >= 2:
            bb_val_f = None
            for k in ("multi", "multiplier", "count", "layer"):
                if k in bb_num:
                    bb_val_f = bb_num[k]
                    break
            if bb_val_f is not None:
                bb_val_i = int(round(bb_val_f))
                matched = [bid for bid, val in per_bond_nums if val == bb_val_i]
                if matched:
                    bonds.extend(matched)
    if not bonds:
        for name, bid in bond_by_name.items():
            if f"【{name}】" in plain:
                bonds.append(bid)
    if not bonds and effect_type == "SERVER_GAIN_SPECIAL_REFRESH_BOND_CHAR":
        for name, bid in bond_by_name.items():
            if name in plain:
                bonds.append(bid)

    core_only = ("核心盟约" in plain) and not bonds
    sub_only = ("附加盟约" in plain) and not bonds

    # 2. Target equip id (for SERVER_GAIN_EQUIP)
    equip_id: str | None = bb_str.get("chess") or None
    if not equip_id and effect_type == "SERVER_GAIN_EQUIP":
        # Match longest trap name contained in plain description
        best_len = 0
        for tname, tid in trap_by_name.items():
            if tname and tname in plain and len(tname) > best_len:
                equip_id = tid
                best_len = len(tname)

    # 3. Position direction (front / back)
    direction: str | None = bb_str.get("dir") or None
    if not direction:
        if "身后" in plain:
            direction = "back"
        elif "身前" in plain:
            direction = "front"

    # 4. SERVER_ADD_BOND_METHOD method inference
    add_method: str | None = bb_str.get("add_method") or None
    if not add_method and effect_type == "SERVER_ADD_BOND_METHOD":
        if "整备区" in plain:
            add_method = "deck_count"
        elif "同一行" in plain:
            add_method = "same_row_count"
        elif "本回合每获得过" in plain:
            add_method = "round_chars_gained"
        elif "调度中心等级" in plain:
            add_method = "shop_level"
        elif "不同阶" in plain:
            add_method = "distinct_bond_tiers"

    # 5. Pool inference (SERVER_POOL_EQUIP / SERVER_POOL_CHAR)
    pool: str | None = bb_str.get("pool") or None
    if not pool:
        if effect_type == "SERVER_POOL_EQUIP":
            if "灵巧涡轮手套" in plain or "精准狙击镜" in plain or "随身身份牌" in plain:
                pool = "pool_equip_garrison_119"
            elif "终极维式重锤" in plain:
                pool = "pool_equip_vict_golden"
            elif "维式重锤" in plain:
                pool = "pool_equip_vict_base"
            elif "盟约之币" in plain or "萨尔贡浓茶" in plain:
                pool = "pool_equip_sargon_coin"
            else:
                pool = "pool_equip_vict"
        elif effect_type == "SERVER_POOL_CHAR":
            if "幽灵鲨" in plain or "安哲拉" in plain or "斯卡蒂" in plain:
                pool = "pool_chess_glady"

    return (tuple(bonds), core_only, sub_only, equip_id, direction, add_method, pool, works_in_deck)


_ENEMY_NAME_INDEX_CACHE: dict[tuple[str, float, str, float], dict[str, tuple[str, ...]]] = {}

_ENEMY_GAIN_BUFF_KEYS: frozenset[str] = frozenset(
    {
        "add_enemy_kill_gain_coin",
        "add_enemy_selfbattle_win_gain_coin",
        "next_battle_add_enemy_win_gain_coin",
    }
)


def _discover_sibling_client_data_file(table_path: Path, filename: str) -> Path | None:
    """Locate ``enemy_database.json`` / ``enemy_handbook_table.json`` near ``table_path`` or workspace roots."""
    direct = table_path.parent / filename
    if direct.is_file():
        return direct

    rel_dirs = (
        Path("state/client_data"),
        Path("ark-battle/state/client_data"),
        Path("analysis/hotupdate/current/client_data"),
        Path("analysis/client_data"),
    )
    roots: list[Path] = []
    for anchor in (table_path.parent, Path(__file__).resolve().parent, Path.cwd().resolve()):
        cur = anchor
        for _ in range(7):
            if cur not in roots:
                roots.append(cur)
            if cur.parent == cur:
                break
            cur = cur.parent

    for root in roots:
        for rel in rel_dirs:
            cand = root / rel / filename
            if cand.is_file():
                return cand
    return None


def _load_enemy_name_index(table_path: Path) -> dict[str, tuple[str, ...]]:
    """Build cached ``{chinese_name: (enemy_key, ...)}`` index from enemy_database + enemy_handbook_table."""
    db_path = _discover_sibling_client_data_file(table_path, "enemy_database.json")
    hb_path = _discover_sibling_client_data_file(table_path, "enemy_handbook_table.json")
    cache_key = (
        str(db_path) if db_path else "",
        db_path.stat().st_mtime if db_path else 0.0,
        str(hb_path) if hb_path else "",
        hb_path.stat().st_mtime if hb_path else 0.0,
    )
    cached = _ENEMY_NAME_INDEX_CACHE.get(cache_key)
    if cached is not None:
        return cached

    name_to_keys: dict[str, list[str]] = {}

    if db_path is not None:
        try:
            raw_db = json.loads(db_path.read_text(encoding="utf-8"))
            enemies = get_ci(raw_db, "Enemies", "enemies", default={})
            if isinstance(enemies, Mapping):
                items_iter = enemies.items()
            elif isinstance(enemies, list):
                items_iter = [
                    (str(get_ci(item, "Key", "key", default="")), get_ci(item, "Value", "value", default=[]))
                    for item in enemies
                    if isinstance(item, Mapping)
                ]
            else:
                items_iter = ()
            for key, levels in items_iter:
                ek = str(key or "").strip()
                if not ek or not isinstance(levels, list):
                    continue
                for lv in levels:
                    if not isinstance(lv, Mapping):
                        continue
                    ed = get_ci(lv, "EnemyData", "enemyData", default={})
                    if not isinstance(ed, Mapping):
                        continue
                    nm_raw = get_ci(ed, "Name", "name", default=None)
                    nm = get_ci(nm_raw, "MValue", "m_value", default=None) if isinstance(nm_raw, Mapping) else nm_raw
                    if nm:
                        s = str(nm).strip()
                        if s:
                            bucket = name_to_keys.setdefault(s, [])
                            if ek not in bucket:
                                bucket.append(ek)
                        break
        except Exception:
            pass

    if hb_path is not None:
        for ek, nm in _load_enemy_handbook_names(hb_path).items():
            bucket = name_to_keys.setdefault(nm, [])
            if ek not in bucket:
                bucket.append(ek)

    frozen = {nm: tuple(ks) for nm, ks in name_to_keys.items()}
    _ENEMY_NAME_INDEX_CACHE[cache_key] = frozen
    return frozen


def _infer_bounty_enemy_key(
    eff: EffectSpec,
    name_to_keys: Mapping[str, tuple[str, ...]],
    sorted_names: Sequence[str],
    enemy_reward_keys: set[str],
    autochess_enemy_keys: set[str],
) -> str | None:
    """Resolve an ``ENEMY_GAIN`` bounty effect to its exact ``enemy_key``."""
    # 1. Explicit blackboard string enemy_id (Excel JSON format)
    for b in eff.buffs:
        bb_ek = b.bb_str("enemy_id").strip()
        if bb_ek:
            return bb_ek

    if not name_to_keys:
        return None

    plain_desc = _strip_rich_tags(eff.effect_desc or "")
    plain_name = _strip_rich_tags(eff.effect_name or "")

    candidates_text: list[str] = []
    m = re.search(r"添加\d+[只个名位](.+?)(?:，(?:若|将|击倒|但)|（|\(|。|\n|$)", plain_desc)
    if m:
        candidates_text.append(m.group(1).strip())
    # Fallback: prefix of EffectName before "·悬赏" / "·战术特训" or after "· "
    if "·悬赏" in plain_name:
        candidates_text.append(plain_name.split("·悬赏", 1)[0].strip())
    elif "·战术特训" in plain_name:
        candidates_text.append(plain_name.split("·战术特训", 1)[0].strip())
    elif "·" in plain_name:
        candidates_text.append(plain_name.rsplit("·", 1)[-1].strip())

    matched_keys: list[str] = []
    for cand in candidates_text:
        if not cand:
            continue
        exact = name_to_keys.get(cand)
        if exact:
            matched_keys = list(exact)
            break
    if not matched_keys:
        # Longest known enemy name contained inside candidate text (e.g. "无人机护障·P" -> "护障·P")
        for cand in candidates_text:
            if not cand:
                continue
            for nm in sorted_names:
                if len(nm) >= 2 and nm in cand:
                    matched_keys = list(name_to_keys[nm])
                    break
            if matched_keys:
                break
    if not matched_keys:
        # Last-resort scan across full desc / name
        for nm in sorted_names:
            if len(nm) >= 2 and (nm in plain_desc or nm in plain_name):
                matched_keys = list(name_to_keys[nm])
                break

    if not matched_keys:
        return None

    er_hits = [k for k in matched_keys if k in enemy_reward_keys]
    ac_hits = [k for k in matched_keys if k in autochess_enemy_keys]
    pool = er_hits or ac_hits or matched_keys
    pool.sort(key=lambda k: (k.endswith("_2"), k.endswith("_3"), len(k), k))
    return pool[0]


# ---------------------------------------------------------------------------
# Main Catalog
# ---------------------------------------------------------------------------


class AutoChessCatalog:
    """Immutable, indexed view of all Arknights AutoChess static & balance tables."""

    def __init__(
        self,
        *,
        version_id: str,
        client_version_id: str | None = None,
        available_versions: tuple[VersionInfoSpec, ...] = (),
        default_client_overrides: Mapping[str, Any] | None = None,
        source_path: Path,
        balance: ServerBalanceConfig,
        modes: dict[str, ModeSpec],
        stages: dict[str, StageSpec],
        bosses: dict[str, BossSpec],
        bonds: dict[str, BondSpec],
        char_chesses: dict[str, CharChessSpec],
        char_shop_chesses: dict[str, CharShopChessSpec],
        chess_normal_id_lookup: dict[str, str],
        trap_chesses: dict[str, TrapChessSpec],
        trap_shop_chesses: dict[str, TrapShopChessSpec],
        shop_levels: dict[str, dict[int, ShopLevelSpec]],
        shop_char_prices: dict[int, dict[bool, ShopCharPriceSpec]],
        garrisons: dict[str, GarrisonSpec],
        bands: dict[str, BandSpec],
        skills: dict[str, SkillSpec],
        effects: dict[str, EffectSpec],
        choices: dict[str, ChoiceSpec],
        enemy_rewards: dict[str, str],
        battle_data: dict[str, dict[int, list[RoundBattleEntry]]],
        turn_info: dict[str, dict[int, TurnInfoSpec]],
        const_data: ConstDataSpec,
        diy_chess: dict[str, int],
        cultivate_effects: list[dict[str, Any]],
        random_enemy_attrs: dict[str, dict[str, Any]],
        dynamic_enemy_keys: tuple[str, ...] = (),
        bounty_enemy_keys: dict[str, str] | None = None,
        special_enemy_random_types: dict[str, dict[str, Any]] | None = None,
        special_enemy_num: int = 3,
        special_enemy_num_single: int = 2,
        broadcast_id_codes: dict[str, int] | None = None,
        system_custom_chars: tuple[str, ...] = (),
        enemy_type_meta: dict[str, dict[str, Any]] | None = None,
        diy_char_overrides: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> None:
        self.version_id = version_id
        self.client_version_id = client_version_id or version_id
        self.available_versions = available_versions
        self.default_client_overrides: dict[str, Any] = dict(default_client_overrides or {})
        self.source_path = source_path
        self.balance = balance
        self.modes = modes
        self.stages = stages
        self.bosses = bosses
        self.bonds = bonds
        self.char_chesses = char_chesses
        self.char_shop_chesses = char_shop_chesses
        self.chess_normal_id_lookup = chess_normal_id_lookup
        self.trap_chesses = trap_chesses
        self.trap_shop_chesses = trap_shop_chesses
        self.shop_levels = shop_levels
        self.shop_char_prices = shop_char_prices
        self.garrisons = garrisons
        self.bands = bands
        self.skills = skills
        self.effects = effects
        self.choices = choices
        self.enemy_rewards = enemy_rewards
        self.battle_data = battle_data
        self.turn_info = turn_info
        self.const_data = const_data
        self.diy_chess = diy_chess
        self.cultivate_effects = cultivate_effects
        self.random_enemy_attrs = random_enemy_attrs
        self.dynamic_enemy_keys = dynamic_enemy_keys
        self.bounty_enemy_keys: dict[str, str] = dict(bounty_enemy_keys or {})
        self.special_enemy_random_types: dict[str, dict[str, Any]] = dict(special_enemy_random_types or {})
        self.special_enemy_num: int = int(special_enemy_num)
        self.special_enemy_num_single: int = int(special_enemy_num_single)
        self.broadcast_id_codes: dict[str, int] = dict(broadcast_id_codes or {})
        self.system_custom_chars: tuple[str, ...] = tuple(system_custom_chars)
        self.enemy_type_meta: dict[str, dict[str, Any]] = dict(enemy_type_meta or {})
        self.diy_char_overrides: dict[str, dict[str, Any]] = {
            str(k): dict(v) for k, v in (diy_char_overrides or {}).items() if isinstance(v, Mapping)
        }

        # Derived indices
        self.bond_by_identifier: dict[int, BondSpec] = {
            b.identifier: b for b in bonds.values()
        }
        self.bond_by_name: dict[str, BondSpec] = {
            b.name: b for b in bonds.values() if b.name
        }
        self.power_bond_ids: frozenset[str] = frozenset(
            b.bond_id for b in bonds.values() if b.is_power
        )
        p2b: dict[str, list[str]] = defaultdict(list)
        for b in bonds.values():
            if b.is_power:
                for pid in b.power_id_list:
                    if b.bond_id not in p2b[pid]:
                        p2b[pid].append(b.bond_id)
        self.power_id_to_bond_ids: dict[str, tuple[str, ...]] = {
            k: tuple(v) for k, v in p2b.items()
        }

        self.char_chess_by_identifier: dict[int, CharChessSpec] = {
            c.identifier: c for c in char_chesses.values()
        }
        self.char_shop_by_tier: dict[int, list[CharShopChessSpec]] = defaultdict(list)
        for cs in char_shop_chesses.values():
            self.char_shop_by_tier[cs.chess_level].append(cs)
        for tier_list in self.char_shop_by_tier.values():
            tier_list.sort(key=lambda x: (x.shop_level_sort_id, x.chess_id))

        self.trap_shop_by_tier: dict[int, list[TrapShopChessSpec]] = defaultdict(list)
        for ts in trap_shop_chesses.values():
            self.trap_shop_by_tier[ts.item_level].append(ts)
        for tier_list in self.trap_shop_by_tier.values():
            tier_list.sort(key=lambda x: (x.shop_level_sort_id, x.item_id))

        self.trap_by_name: dict[str, TrapChessSpec] = {
            t.effect_name: t for t in trap_chesses.values() if not t.is_golden and t.effect_name
        }

        self._fuse_ingredients: dict[str, tuple[str, str]] = {}
        for tid in sorted(trap_chesses.keys()):
            tspec = trap_chesses[tid]
            if tspec.can_fuse and tspec.fuse_with and tspec.fuse_result:
                if tspec.fuse_result not in self._fuse_ingredients:
                    ing_a, ing_b = sorted((tid, tspec.fuse_with))
                    self._fuse_ingredients[tspec.fuse_result] = (ing_a, ing_b)

        self.in_battle_garrisons: dict[str, GarrisonSpec] = {
            gid: g for gid, g in garrisons.items() if not g.is_server_side
        }
        self.server_garrisons: dict[str, GarrisonSpec] = {
            gid: g for gid, g in garrisons.items() if g.is_server_side
        }
        self.server_garrisons_by_event: dict[str, dict[str, GarrisonSpec]] = defaultdict(dict)
        for gid, g in self.server_garrisons.items():
            self.server_garrisons_by_event[g.event_type][gid] = g

        self.enemy_gain_effects: dict[str, EffectSpec] = {
            eid: eff
            for eid, eff in effects.items()
            if any(
                b.key in ("add_enemy_kill_gain_coin", "add_enemy_selfbattle_win_gain_coin", "next_battle_add_enemy_win_gain_coin")
                for b in eff.buffs
            )
        }
        self._diy_candidates_cache: list[dict[str, Any]] | None = None
        self._preset_operators_cache: list[dict[str, Any]] | None = None

    # ------------------------------------------------------------------
    # Loader
    # ------------------------------------------------------------------

    @classmethod
    def load(
        cls,
        activity_table_path: str | Path | None = None,
        balance_path: str | Path | None = None,
        balance_overrides: Mapping[str, Any] | None = None,
        version_id: str | None = None,
    ) -> AutoChessCatalog:
        table_path = discover_activity_table_path(activity_table_path)
        raw_table = _load_autochess_activity_slice(table_path)
        resolved_version_id, resolved_client_vid, v31, acd, available_versions, default_client_overrides = _extract_autochess_roots(
            raw_table,
            version_id=version_id,
        )
        balance = _load_server_balance(balance_path=balance_path, overrides=balance_overrides)

        # 1. ConstData
        v_const = get_ci(v31, "ConstData", "constData", default={}) or {}
        a_const = get_ci(acd, "ConstData", "constData", default={}) or {}
        diy_limits_raw = get_ci(v_const, "DiyCharLimitForLevels", default={}) or {}
        const_data = ConstDataSpec(
            shop_refresh_price=_to_int(get_ci(v_const, "ShopRefreshPrice"), 1),
            max_deck_chess_cnt=_to_int(get_ci(v_const, "MaxDeckChessCnt"), 10),
            max_deck_equipment_chess_cnt=_to_int(get_ci(v_const, "MaxDeckEquipmentChessCnt"), 5),
            max_battle_chess_cnt=_to_int(get_ci(v_const, "MaxBattleChessCnt"), 8),
            store_cnt_max=_to_int(get_ci(v_const, "StoreCntMax"), 6),
            cost_player_hp_limit=_to_int(get_ci(v_const, "CostPlayerHpLimit"), 10),
            fallback_bond_id=str(get_ci(v_const, "FallbackBondId") or "emptyShip"),
            escaped_single_level_id=str(
                get_ci(v_const, "EscapedBattleTemplateMapSinglePlayer")
                or "Activities/ACT3AUTOCHESS/level_act3autochess_escaped_single"
            ),
            escaped_multi_level_id=str(
                get_ci(v_const, "EscapedBattleTemplateMapMultiPlayer")
                or "Activities/ACT3AUTOCHESS/level_act3autochess_escaped_multi"
            ),
            enemy_data_level_id=str(
                get_ci(a_const, "EnemyDataLevelId")
                or "Activities/ACT3AUTOCHESS/level_autochess_enemy_data"
            ),
            template_enemy_normal=str(get_ci(a_const, "TemplateEnemyNormal") or "enemy_1422_lrsldr"),
            template_enemy_elite=str(get_ci(a_const, "TemplateEnemyElite") or "enemy_1427_lrnazg"),
            template_enemy_special=str(get_ci(a_const, "TemplateEnemySpecial") or "enemy_1425_lrcmra"),
            template_enemy_normal_fly=str(get_ci(a_const, "TemplateEnemyNormalFly") or "enemy_1005_yokai"),
            template_enemy_elite_fly=str(get_ci(a_const, "TemplateEnemyEliteFly") or "enemy_1042_frostd"),
            template_enemy_special_fly=str(get_ci(a_const, "TemplateEnemySpecialFly") or "enemy_1040_bombd"),
            template_enemy_token=str(get_ci(a_const, "TemplateEnemyToken") or "enemy_1000_gopro_2"),
            template_enemy_token_fly=str(get_ci(a_const, "TemplateEnemyTokenFly") or "enemy_1041_lazerd"),
            diy_char_limit_for_levels={int(k): int(v) for k, v in diy_limits_raw.items()},
            raw_v31=v_const,
            raw_acd=a_const,
        )

        # 2. Modes
        modes: dict[str, ModeSpec] = {}
        for mid, m in (get_ci(v31, "ModeDataDict", default={}) or {}).items():
            modes[str(mid)] = ModeSpec(
                mode_id=str(mid),
                mode_type=_to_int(get_ci(m, "ModeType"), 1),
                code=str(get_ci(m, "Code") or ""),
                name=str(get_ci(m, "Name") or mid),
                difficulty=_to_int(get_ci(m, "Difficulty"), 1),
                factor=_to_float(get_ci(m, "Factor"), 1.0),
                active_bond_ids=_to_str_tuple(get_ci(m, "ActiveBondIdList")),
                inactive_bond_ids=_to_str_tuple(get_ci(m, "InactiveBondIdList")),
                inactive_enemy_keys=_to_str_tuple(get_ci(m, "InactiveEnemyKey")),
                event_ids=_to_str_tuple(get_ci(m, "EventIds")),
                special_phase_time=_to_int(get_ci(m, "SpecialPhaseTime"), 30),
                raw=m,
            )

        # 3. Stages
        stages: dict[str, StageSpec] = {}
        for sid, s in (get_ci(v31, "StageDatasDict", default={}) or {}).items():
            sid_str = str(sid)
            stages[sid_str] = StageSpec(
                stage_id=sid_str,
                modes=_to_str_tuple(get_ci(s, "Mode")),
                weight=_to_int(get_ci(s, "Weight"), 50),
                level_id=f"Activities/ACT3AUTOCHESS/level_{sid_str}",
            )

        # 4. Bosses (merged with AutoChessData.BossInfoDict for EnemyId / HandbookEnemyId)
        acd_bosses = get_ci(acd, "BossInfoDict", default={}) or {}
        bosses: dict[str, BossSpec] = {}
        for bid, b in (get_ci(v31, "BossInfoDict", default={}) or {}).items():
            bid_str = str(bid)
            blood_raw = get_ci(b, "BloodDataDict", default={}) or {}
            bmeta = acd_bosses.get(bid_str, {}) if isinstance(acd_bosses, Mapping) else {}
            bosses[bid_str] = BossSpec(
                boss_id=bid_str,
                blood_by_mode={str(mk): _to_int(hp) for mk, hp in blood_raw.items()},
                raw=b,
                enemy_id=str(get_ci(bmeta, "EnemyId") or ""),
                handbook_enemy_id=str(get_ci(bmeta, "HandbookEnemyId") or get_ci(bmeta, "EnemyId") or ""),
            )

        # 5. Bonds (merged with AutoChessData.BondInfoDict for IsPower/Name/BondType/PowerIdList)
        acd_bonds = get_ci(acd, "BondInfoDict", default={}) or {}
        bonds: dict[str, BondSpec] = {}
        for bid, b in (get_ci(v31, "BondInfoDict", default={}) or {}).items():
            bid_str = str(bid)
            meta = acd_bonds.get(bid_str, {}) if isinstance(acd_bonds, Mapping) else {}
            bonds[bid_str] = BondSpec(
                bond_id=bid_str,
                identifier=_to_int(get_ci(b, "Identifier"), 0),
                name=str(get_ci(b, "Name") or get_ci(meta, "Name") or bid_str),
                desc=str(get_ci(b, "Desc") or ""),
                active_type=_to_int(get_ci(b, "ActiveType"), 0),
                active_condition=_to_int(get_ci(b, "ActiveCondition"), 0),
                active_condition_template=str(
                    get_ci(b, "ActiveConditionTemplate") or "count_threshold_upward"
                ),
                active_count=_to_int(get_ci(b, "ActiveCount"), 2),
                active_param_list=_to_str_tuple(get_ci(b, "ActiveParamList")),
                max_layer=_to_int(get_ci(b, "MaxLayer"), 0),
                no_stack=bool(get_ci(b, "NoStack", default=False)),
                effect_id=str(get_ci(b, "EffectId") or ""),
                chess_id_list=_to_str_tuple(get_ci(b, "ChessIdList")),
                weight=_to_int(get_ci(b, "Weight"), 1),
                is_power=bool(get_ci(meta, "IsPower", default=False)),
                bond_type=_to_int(get_ci(meta, "BondType"), 1),
                no_select=bool(get_ci(b, "NoSelect", default=False)),
                power_id_list=_to_str_tuple(get_ci(meta, "PowerIdList")),
            )

        # 6. Effects (EffectInfoDataDict + EffectBuffInfoDataDict)
        eff_info_raw = get_ci(v31, "EffectInfoDataDict", default={}) or {}
        eff_buff_raw = get_ci(v31, "EffectBuffInfoDataDict", default={}) or {}
        all_eff_ids = set(eff_info_raw.keys()) | set(eff_buff_raw.keys())
        effects: dict[str, EffectSpec] = {}
        for eid in all_eff_ids:
            eid_str = str(eid)
            info = eff_info_raw.get(eid_str) or {}
            raw_buffs = eff_buff_raw.get(eid_str) or []
            buff_entries: list[EffectBuffEntry] = []
            for rb in raw_buffs:
                if not isinstance(rb, Mapping):
                    continue
                bnum, bstr = _normalize_blackboard(get_ci(rb, "Blackboard", "blackboard"))
                buff_entries.append(
                    EffectBuffEntry(
                        key=str(get_ci(rb, "Key", "key") or ""),
                        blackboard=bnum,
                        blackboard_str=bstr,
                    )
                )
            effects[eid_str] = EffectSpec(
                effect_id=eid_str,
                effect_name=str(get_ci(info, "EffectName") or ""),
                effect_desc=str(get_ci(info, "EffectDesc") or ""),
                effect_type=_to_int(get_ci(info, "EffectType"), 0),
                continued_round=_to_int(get_ci(info, "ContinuedRound"), -1),
                enemy_price=_to_int(get_ci(info, "EnemyPrice"), 0),
                buffs=tuple(buff_entries),
            )

        # 7. Char chesses & Char shop chesses
        char_chesses: dict[str, CharChessSpec] = {}
        for cid, c in (get_ci(v31, "CharChessDataDict", default={}) or {}).items():
            cid_str = str(cid)
            char_chesses[cid_str] = CharChessSpec(
                chess_id=cid_str,
                identifier=_to_int(get_ci(c, "Identifier"), 0),
                is_golden=bool(get_ci(c, "IsGolden", default=False)),
                upgrade_num=_to_int(get_ci(c, "UpgradeNum"), 0),
                upgrade_chess_id=get_ci(c, "UpgradeChessId") or None,
                equip_slot_num=_to_int(get_ci(c, "EquipSlotNum"), 2),
                bond_ids=_to_str_tuple(get_ci(c, "BondIds")),
                garrison_ids=_to_str_tuple(get_ci(c, "GarrisonIds")),
                desc=str(get_ci(c, "Desc") or ""),
                status=dict(get_ci(c, "Status") or {}),
            )

        char_shop_chesses: dict[str, CharShopChessSpec] = {}
        for cid, cs in (get_ci(v31, "CharShopChessDatas", default={}) or {}).items():
            cid_str = str(cid)
            char_shop_chesses[cid_str] = CharShopChessSpec(
                chess_id=cid_str,
                char_id=str(get_ci(cs, "CharId") or ""),
                backup_char_id=get_ci(cs, "BackupCharId") or None,
                chess_level=_to_int(get_ci(cs, "ChessLevel"), 1),
                golden_chess_id=get_ci(cs, "GoldenChessId") or None,
                is_hidden=bool(get_ci(cs, "IsHidden", default=False)),
                shop_level_sort_id=_to_int(get_ci(cs, "ShopLevelSortId"), 0),
                default_skill_index=_to_int(get_ci(cs, "DefaultSkillIndex"), 0),
                default_uni_equip_id=get_ci(cs, "DefaultUniEquipId") or None,
                tmpl_id=str(get_ci(cs, "TmplId") or "").strip() or None,
            )

        normal_lookup_raw = get_ci(v31, "ChessNormalIdLookupDict", default={}) or {}
        chess_normal_id_lookup = {str(k): str(v) for k, v in normal_lookup_raw.items()}

        # 8. Trap / Equip chesses & Trap shop chesses
        trap_chesses: dict[str, TrapChessSpec] = {}
        trap_name_to_base_id: dict[str, str] = {}
        for tid, t in (get_ci(v31, "TrapChessDataDict", default={}) or {}).items():
            tid_str = str(tid)
            eff_id = get_ci(t, "EffectId") or None
            eff_name = effects[eff_id].effect_name if eff_id and eff_id in effects else ""
            is_gold = bool(get_ci(t, "IsGolden", default=False))
            spec = TrapChessSpec(
                chess_id=tid_str,
                identifier=_to_int(get_ci(t, "Identifier"), 0),
                char_id=get_ci(t, "CharId") or None,
                item_type=_to_int(get_ci(t, "ItemType"), 1),
                is_golden=is_gold,
                purchase_price=_to_int(get_ci(t, "PurchasePrice"), 2),
                upgrade_num=_to_int(get_ci(t, "UpgradeNum"), 0),
                upgrade_chess_id=get_ci(t, "UpgradeChessId") or None,
                can_fuse=bool(get_ci(t, "CanFuse", default=False)),
                fuse_with=get_ci(t, "FuseWith") or None,
                fuse_result=get_ci(t, "FuseResult") or None,
                give_bond_id=get_ci(t, "GiveBondId") or None,
                can_give_bond=bool(get_ci(t, "CanGiveBond", default=False)),
                effect_id=eff_id,
                effect_name=eff_name,
                trap_duration=_to_int(get_ci(t, "TrapDuration"), -1),
            )
            trap_chesses[tid_str] = spec
            if not is_gold and eff_name:
                trap_name_to_base_id[eff_name] = tid_str

        trap_shop_chesses: dict[str, TrapShopChessSpec] = {}
        for tid, ts in (get_ci(v31, "TrapShopChessDatas", default={}) or {}).items():
            tid_str = str(tid)
            trap_shop_chesses[tid_str] = TrapShopChessSpec(
                item_id=str(get_ci(ts, "ItemId") or tid_str),
                trap_id=get_ci(ts, "TrapId") or None,
                item_level=_to_int(get_ci(ts, "ItemLevel"), 1),
                item_type=_to_int(get_ci(ts, "ItemType"), 1),
                golden_item_id=get_ci(ts, "GoldenItemId") or None,
                hide_in_shop=(
                    bool(get_ci(ts, "HideInShop", default=False))
                    or tid_str in balance.shop_excluded_equips
                ),
                shop_level_sort_id=_to_int(get_ci(ts, "ShopLevelSortId"), 0),
            )

        # 9. Shop levels (25 modes)
        shop_levels: dict[str, dict[int, ShopLevelSpec]] = {}
        for mid, lvl_entries in (get_ci(v31, "ShopLevelDataDict", default={}) or {}).items():
            per_mode: dict[int, ShopLevelSpec] = {}
            if isinstance(lvl_entries, list):
                for wrapper in lvl_entries:
                    if not isinstance(wrapper, Mapping):
                        continue
                    for lv_key, lv_val in wrapper.items():
                        lv_int = _to_int(lv_key, 1)
                        per_mode[lv_int] = ShopLevelSpec(
                            shop_level=_to_int(get_ci(lv_val, "ShopLevel"), lv_int),
                            char_chess_count=_to_int(get_ci(lv_val, "CharChessCount"), 3),
                            item_count=_to_int(get_ci(lv_val, "ItemCount"), 1),
                            initial_upgrade_price=_to_int(get_ci(lv_val, "InitialUpgradePrice"), 5),
                        )
            elif isinstance(lvl_entries, Mapping):
                for lv_key, lv_val in lvl_entries.items():
                    lv_int = _to_int(lv_key, 1)
                    per_mode[lv_int] = ShopLevelSpec(
                        shop_level=_to_int(get_ci(lv_val, "ShopLevel"), lv_int),
                        char_chess_count=_to_int(get_ci(lv_val, "CharChessCount"), 3),
                        item_count=_to_int(get_ci(lv_val, "ItemCount"), 1),
                        initial_upgrade_price=_to_int(get_ci(lv_val, "InitialUpgradePrice"), 5),
                    )
            shop_levels[str(mid)] = per_mode

        # 10. Shop char prices (tier 1..6 -> {False: base, True: golden})
        shop_char_prices: dict[int, dict[bool, ShopCharPriceSpec]] = {}
        for tier_key, entries in (get_ci(v31, "ShopCharChessInfoData", default={}) or {}).items():
            tier_int = _to_int(tier_key, 1)
            by_gold: dict[bool, ShopCharPriceSpec] = {}
            for item in entries or []:
                is_g = bool(get_ci(item, "IsGolden", default=False))
                by_gold[is_g] = ShopCharPriceSpec(
                    tier=tier_int,
                    is_golden=is_g,
                    purchase_price=_to_int(get_ci(item, "PurchasePrice"), 3),
                    sell_price=_to_int(get_ci(item, "ChessSoldPrice"), 1),
                    evolve_phase=_to_int(get_ci(item, "EvolvePhase"), 1),
                    char_level=_to_int(get_ci(item, "CharLevel"), 50),
                    skill_level=_to_int(get_ci(item, "SkillLevel"), 4),
                    equip_level=_to_int(get_ci(item, "EquipLevel"), 0),
                )
            shop_char_prices[tier_int] = by_gold

        # 11. Garrisons (with metadata inference)
        bond_name_to_id = {b.name: b.bond_id for b in bonds.values() if b.name}
        garrisons: dict[str, GarrisonSpec] = {}
        for gid, g in (get_ci(v31, "GarrisonDataDict", default={}) or {}).items():
            gid_str = str(gid)
            ev_type = str(get_ci(g, "EventType") or "IN_BATTLE")
            eff_type = get_ci(g, "EffectType") or None
            desc = str(get_ci(g, "Description") or "")
            bb_num, bb_str = _normalize_blackboard(get_ci(g, "Blackboard", "blackboard"))
            (
                inf_bonds,
                inf_core,
                inf_sub,
                inf_equip,
                inf_dir,
                inf_method,
                inf_pool,
                works_in_deck,
            ) = _infer_garrison_metadata(eff_type, desc, bb_num, bb_str, bond_name_to_id, trap_name_to_base_id)
            garrisons[gid_str] = GarrisonSpec(
                garrison_id=gid_str,
                event_type=ev_type,
                effect_type=eff_type,
                battle_rune_key=get_ci(g, "BattleRuneKey") or None,
                description=desc,
                blackboard=bb_num,
                blackboard_str=bb_str,
                inferred_bonds=inf_bonds,
                inferred_core_bonds_only=inf_core,
                inferred_sub_bonds_only=inf_sub,
                inferred_equip_id=inf_equip,
                inferred_dir=inf_dir,
                inferred_add_method=inf_method,
                inferred_pool=inf_pool,
                works_in_deck=works_in_deck,
            )

        # 12. Bands & Skills
        bands: dict[str, BandSpec] = {}
        for bid, b in (get_ci(v31, "BandDataListDict", default={}) or {}).items():
            bid_str = str(bid)
            bands[bid_str] = BandSpec(
                band_id=bid_str,
                band_type=_to_int(get_ci(b, "BandType"), 1),
                effect_id=str(get_ci(b, "EffectId") or ""),
                total_hp=_to_int(get_ci(b, "TotalHp"), 25),
                desc=str(get_ci(b, "BandDesc") or ""),
                sort_id=_to_int(get_ci(b, "SortId"), 0),
                inactive_mode_ids=_to_str_tuple(get_ci(b, "InactiveModeIdList")),
            )

        skills: dict[str, SkillSpec] = {}
        for sid, s in (get_ci(v31, "SkillInfoDataDict", default={}) or {}).items():
            sid_str = str(sid)
            skills[sid_str] = SkillSpec(
                effect_id=str(get_ci(s, "EffectId") or sid_str),
                band_id=str(get_ci(s, "BandId") or ""),
                skill_type=_to_int(get_ci(s, "SkillType"), 1),
                skill_cost=_to_int(get_ci(s, "SkillCost"), 0),
                skill_avail_type=_to_int(get_ci(s, "SkillAvailType"), 0),
                skill_avail_count=_to_int(get_ci(s, "SkillAvailCount"), 0),
                unlock_type=get_ci(s, "UnlockType") or None,
                unlock_param=get_ci(s, "UnlockParam") or None,
                unlock_effect_id=get_ci(s, "UnlockEffectId") or None,
                target_type=get_ci(s, "TargetType") or None,
                target_filter_type=get_ci(s, "TargetFilterType") or None,
                desc=str(get_ci(s, "SkillDesc") or ""),
                is_unusable_at_special_recruit=bool(
                    get_ci(s, "IsUnusableAtSpecialRecruit", default=False)
                ),
            )

        # 13. Choices & Enemy rewards
        choices: dict[str, ChoiceSpec] = {}
        for cid, c in (get_ci(v31, "EffectChoiceInfoDict", default={}) or {}).items():
            cid_str = str(cid)
            choices[cid_str] = ChoiceSpec(
                choice_event_id=str(get_ci(c, "ChoiceEventId") or cid_str),
                choice_type=_to_int(get_ci(c, "ChoiceType"), 0),
                selection_type=_to_int(get_ci(c, "SelectionType"), 0),
                effect_type=_to_int(get_ci(c, "EffectType"), 0),
                name=str(get_ci(c, "Name") or ""),
                desc=str(get_ci(c, "Desc") or ""),
            )

        enemy_rewards = {
            str(k): str(v)
            for k, v in (get_ci(v31, "EnemyRewardTypeDict", default={}) or {}).items()
        }

        # 14. BattleDataDict (per mode -> per round -> list[RoundBattleEntry])
        battle_data: dict[str, dict[int, list[RoundBattleEntry]]] = {}
        for mid, rounds_raw in (get_ci(v31, "BattleDataDict", default={}) or {}).items():
            per_round: dict[int, list[RoundBattleEntry]] = {}
            if isinstance(rounds_raw, list):
                for wrapper in rounds_raw:
                    if not isinstance(wrapper, Mapping):
                        continue
                    for r_key, entries in wrapper.items():
                        r_int = _to_int(r_key, 1)
                        per_round[r_int] = [
                            RoundBattleEntry(
                                round_num=r_int,
                                level_id=str(get_ci(e, "LevelId") or ""),
                                boss_id=get_ci(e, "BossId") or None,
                                is_sp_prepare=bool(get_ci(e, "IsSpPrepare", default=False)),
                            )
                            for e in (entries or [])
                        ]
            elif isinstance(rounds_raw, Mapping):
                for r_key, entries in rounds_raw.items():
                    r_int = _to_int(r_key, 1)
                    per_round[r_int] = [
                        RoundBattleEntry(
                            round_num=r_int,
                            level_id=str(get_ci(e, "LevelId") or ""),
                            boss_id=get_ci(e, "BossId") or None,
                            is_sp_prepare=bool(get_ci(e, "IsSpPrepare", default=False)),
                        )
                        for e in (entries or [])
                    ]
            battle_data[str(mid)] = per_round

        # 15. TurnInfoDataDict (from AutoChessData)
        turn_info: dict[str, dict[int, TurnInfoSpec]] = {}
        for mid, turns_raw in (get_ci(acd, "TurnInfoDataDict", default={}) or {}).items():
            per_turn: dict[int, TurnInfoSpec] = {}
            if isinstance(turns_raw, list):
                for wrapper in turns_raw:
                    if not isinstance(wrapper, Mapping):
                        continue
                    for r_key, t_val in wrapper.items():
                        r_int = _to_int(r_key, 1)
                        per_turn[r_int] = TurnInfoSpec(
                            round_num=_to_int(get_ci(t_val, "Round"), r_int),
                            is_boss_turn=bool(get_ci(t_val, "IsBossTurn", default=False)),
                            normal_phase_time=_to_int(get_ci(t_val, "NormalPhaseTime"), 60),
                            boss_turn_hp_reduce_time=_to_int(get_ci(t_val, "BossTurnHpReduceTime"), 0),
                        )
            elif isinstance(turns_raw, Mapping):
                for r_key, t_val in turns_raw.items():
                    r_int = _to_int(r_key, 1)
                    per_turn[r_int] = TurnInfoSpec(
                        round_num=_to_int(get_ci(t_val, "Round"), r_int),
                        is_boss_turn=bool(get_ci(t_val, "IsBossTurn", default=False)),
                        normal_phase_time=_to_int(get_ci(t_val, "NormalPhaseTime"), 60),
                        boss_turn_hp_reduce_time=_to_int(get_ci(t_val, "BossTurnHpReduceTime"), 0),
                    )
            turn_info[str(mid)] = per_turn

        # 16. DIY chess, cultivate effects, random enemy attrs
        diy_chess = {
            str(k): _to_int(v, 5)
            for k, v in (get_ci(v31, "DiyChessDict", default={}) or {}).items()
        }
        cultivate_effects = list(get_ci(acd, "CultivateEffectList", default=[]) or [])
        random_enemy_attrs = dict(get_ci(acd, "RandomEnemyAttributeDict", default={}) or {})

        # Dynamic random enemy pool (enemyInfoDict + specialEnemyInfoDict + treasure box)
        dyn_enemies: set[str] = {"enemy_9038_achest"}
        for raw_list in (get_ci(v31, "EnemyInfoDict", default={}) or {}).values():
            if isinstance(raw_list, list):
                for ek in raw_list:
                    ek_s = str(ek or "").strip()
                    if ek_s.startswith("enemy_"):
                        dyn_enemies.add(ek_s)
        for sp_k, sp_v in (get_ci(v31, "SpecialEnemyInfoDict", default={}) or {}).items():
            ek = get_ci(sp_v, "EnemyKey") if isinstance(sp_v, Mapping) else sp_k
            ek_s = str(ek or sp_k or "").strip()
            if ek_s.startswith("enemy_"):
                dyn_enemies.add(ek_s)
        dynamic_enemy_keys = tuple(sorted(dyn_enemies))

        # 17. SpecialEnemyRandomTypeDict (on act3autochess version root) & SpecialEnemyNum* (on AutoChessData.ConstData)
        raw_sp_rand = get_ci(v31, "SpecialEnemyRandomTypeDict", default={}) or {}
        special_enemy_random_types: dict[str, dict[str, Any]] = {
            str(k): dict(v)
            for k, v in raw_sp_rand.items()
            if isinstance(v, Mapping)
        }
        special_enemy_num = _to_int(
            get_ci(a_const, "SpecialEnemyNum", default=None)
            if get_ci(a_const, "SpecialEnemyNum", default=None) is not None
            else get_ci(v_const, "SpecialEnemyNum", default=3),
            3,
        )
        special_enemy_num_single = _to_int(
            get_ci(a_const, "SpecialEnemyNumSingle", default=None)
            if get_ci(a_const, "SpecialEnemyNumSingle", default=None) is not None
            else get_ci(v_const, "SpecialEnemyNumSingle", default=2),
            2,
        )

        # 18. Reconstruct exact ENEMY_GAIN (EffectType == 9 / bounty buffs) effect_id -> enemy_key mapping
        enemy_reward_keys = set(enemy_rewards.keys())
        autochess_enemy_keys = set(enemy_reward_keys) | set(dynamic_enemy_keys) | set(random_enemy_attrs.keys())
        for sp_cfg in special_enemy_random_types.values():
            show_id = get_ci(sp_cfg, "ShowEnemyId", default=None)
            if show_id:
                autochess_enemy_keys.add(str(show_id))

        bounty_effect_ids = [
            eid
            for eid, eff in effects.items()
            if eff.effect_type == 9 or any(b.key in _ENEMY_GAIN_BUFF_KEYS for b in eff.buffs)
        ]
        bounty_enemy_keys: dict[str, str] = {}
        if bounty_effect_ids:
            name_to_keys = _load_enemy_name_index(table_path)
            sorted_names = sorted(name_to_keys.keys(), key=len, reverse=True)
            for eid in sorted(bounty_effect_ids):
                eff = effects[eid]
                inferred = _infer_bounty_enemy_key(
                    eff,
                    name_to_keys,
                    sorted_names,
                    enemy_reward_keys,
                    autochess_enemy_keys,
                )
                if inferred:
                    bounty_enemy_keys[eid] = inferred
                    effects[eid] = replace(eff, inferred_enemy_key=inferred)

        # 19. BroadcastList (Id -> IdCode) & EnemyTypeDatas & SystemCustomChar
        broadcast_id_codes: dict[str, int] = {}
        for b_entry in (get_ci(acd, "BroadcastList", default=[]) or []):
            if not isinstance(b_entry, Mapping):
                continue
            bid_s = str(get_ci(b_entry, "Id") or "").strip()
            code_i = _to_int(get_ci(b_entry, "IdCode"), 0)
            if bid_s and code_i > 0:
                broadcast_id_codes[bid_s] = code_i

        system_custom_chars = _to_str_tuple(get_ci(v_const, "SystemCustomChar"))
        enemy_type_meta: dict[str, dict[str, Any]] = {}
        for etk, etv in (get_ci(acd, "EnemyTypeDatas", default={}) or {}).items():
            if not isinstance(etv, Mapping):
                continue
            enemy_type_meta[str(etk)] = {
                "type": str(get_ci(etv, "Type") or etk),
                "name": str(get_ci(etv, "Name") or etk),
                "description": str(get_ci(etv, "Description") or ""),
                "involve_random": bool(get_ci(etv, "InvolveRandom", default=True)),
                "sort_id": _to_int(get_ci(etv, "SortId"), 99),
            }

        return cls(
            version_id=resolved_version_id,
            client_version_id=resolved_client_vid,
            available_versions=available_versions,
            default_client_overrides=default_client_overrides,
            source_path=table_path,
            balance=balance,
            modes=modes,
            stages=stages,
            bosses=bosses,
            bonds=bonds,
            char_chesses=char_chesses,
            char_shop_chesses=char_shop_chesses,
            chess_normal_id_lookup=chess_normal_id_lookup,
            trap_chesses=trap_chesses,
            trap_shop_chesses=trap_shop_chesses,
            shop_levels=shop_levels,
            shop_char_prices=shop_char_prices,
            garrisons=garrisons,
            bands=bands,
            skills=skills,
            effects=effects,
            choices=choices,
            enemy_rewards=enemy_rewards,
            battle_data=battle_data,
            turn_info=turn_info,
            const_data=const_data,
            diy_chess=diy_chess,
            cultivate_effects=cultivate_effects,
            random_enemy_attrs=random_enemy_attrs,
            dynamic_enemy_keys=dynamic_enemy_keys,
            bounty_enemy_keys=bounty_enemy_keys,
            special_enemy_random_types=special_enemy_random_types,
            special_enemy_num=special_enemy_num,
            special_enemy_num_single=special_enemy_num_single,
            broadcast_id_codes=broadcast_id_codes,
            system_custom_chars=system_custom_chars,
            enemy_type_meta=enemy_type_meta,
        )

    # ------------------------------------------------------------------
    # Query helpers
    # ------------------------------------------------------------------

    def resolve_normal_chess_id(self, chess_id: str) -> str:
        return self.chess_normal_id_lookup.get(chess_id, chess_id)

    def resolve_golden_chess_id(self, chess_id: str) -> str | None:
        c = self.char_chesses.get(chess_id)
        if c is not None:
            return c.upgrade_chess_id
        t = self.trap_chesses.get(chess_id)
        if t is not None:
            return t.upgrade_chess_id
        return None

    def get_char_tier(self, chess_id: str) -> int:
        base_id = self.resolve_normal_chess_id(chess_id)
        shop = self.char_shop_chesses.get(base_id)
        if shop is not None:
            return shop.chess_level
        if base_id in self.diy_chess:
            return self.diy_chess[base_id]
        # Fallback parse from id pattern chess_char_<tier>_*
        m = re.match(r"chess_char_(\d+)_", base_id)
        return int(m.group(1)) if m else 1

    def get_char_id(self, chess_id: str) -> str:
        base_id = self.resolve_normal_chess_id(chess_id)
        shop = self.char_shop_chesses.get(base_id)
        if shop is not None and shop.char_id:
            return shop.char_id
        return base_id

    def get_trap_tier(self, chess_id: str) -> int:
        base_id = self.resolve_normal_chess_id(chess_id)
        shop = self.trap_shop_chesses.get(base_id)
        if shop is not None:
            return shop.item_level
        m = re.match(r"chess_item_(\d+)_", base_id)
        return int(m.group(1)) if m else 1

    def get_char_buy_price(self, chess_id: str, is_golden: bool = False) -> int:
        tier = self.get_char_tier(chess_id)
        spec = self.shop_char_prices.get(tier, {}).get(is_golden)
        if spec is not None:
            return spec.purchase_price
        return 2 if tier == 1 else (3 if tier <= 4 else 4)

    def get_char_sell_price(self, chess_id: str, is_golden: bool = False) -> int:
        tier = self.get_char_tier(chess_id)
        spec = self.shop_char_prices.get(tier, {}).get(is_golden)
        if spec is not None:
            return spec.sell_price
        return 1

    def get_trap_buy_price(self, chess_id: str) -> int:
        t = self.trap_chesses.get(chess_id)
        if t is not None:
            return t.purchase_price
        return 2

    def get_trap_sell_price(self, chess_id: str) -> int:
        t = self.trap_chesses.get(chess_id)
        tier = self.get_trap_tier(chess_id)
        is_golden = t.is_golden if t is not None else False
        table = self.balance.equip_sell_golden if is_golden else self.balance.equip_sell_base
        return max(0, int(table.get(tier, 0)))

    def get_char_pool_initial_count(self, chess_id: str, mode_id: str | None = None) -> int:
        base_id = self.resolve_normal_chess_id(chess_id)
        tier = self.get_char_tier(base_id)
        return self.balance.get_char_pool_copies(tier, mode_id, chess_id=base_id)

    def is_bond_bannable(self, bond_id: str) -> bool:
        """True if ``bond_id`` can participate in pre-match banning (weight > 0 and selectable)."""
        b = self.bonds.get(bond_id)
        if b is None:
            return False
        return b.weight > 0 and not b.no_select and bond_id not in NO_BAN_BOND_IDS

    def is_bonds_banned(self, bond_ids: Collection[str], active_bonds: Collection[str]) -> bool:
        """Exact AutoChess operator ban rule applied to any operator's bond list (preset or DIY)."""
        if not bond_ids:
            return False
        core_bonds = [b for b in bond_ids if b in self.power_bond_ids]
        if core_bonds:
            return not any(b in active_bonds for b in core_bonds)
        bannable_sub = [b for b in bond_ids if self.is_bond_bannable(b)]
        if bannable_sub:
            return not any(b in active_bonds for b in bannable_sub)
        return False

    def is_char_banned_by_bonds(self, chess_id: str, active_bonds: Collection[str]) -> bool:
        return is_char_banned_by_bonds(self, chess_id, active_bonds)

    def generate_ban_plan(
        self,
        mode_id: str,
        seed: int,
        *,
        group_choice: int = 0,
    ) -> dict[str, Any]:
        """Generate the standard pre-match BAN plan for ``mode_id`` deterministically from ``seed``.

        - Splits bannable core bonds evenly into Group A & Group B (5 vs 5 in high diff, 4 vs 4 in low diff).
          Choosing group 0 keeps Group A & bans Group B; choosing group 1 keeps Group B & bans Group A.
        - Randomly bans 5 bannable sub-bonds in high diff (out of 11 with weight > 0), or ``len // 2`` in low diff.
        - Permanent sub-bonds (weight == 0: 投资人/调和/协防干员/独行/绝技) are never randomly banned.
        """
        mode_active = self.get_mode_active_bonds(mode_id)
        mode_spec = self.modes.get(mode_id)
        mode_inactive = (
            [b for b in mode_spec.inactive_bond_ids if b in self.bonds]
            if mode_spec is not None
            else []
        )
        core_pool = [b for b in mode_active if self.bonds[b].is_power and self.is_bond_bannable(b)]
        sub_pool = [b for b in mode_active if not self.bonds[b].is_power and self.is_bond_bannable(b)]

        # Simplified-pool modes (e.g. 标准模拟 / 极速模拟 / 规程1~4) already restrict the bond pool via
        # `mode_inactive` (2 core + 6 sub) and do NOT stack an extra random half-ban on top.
        if mode_inactive:
            active_bonds = [b for b in mode_active if b not in set(mode_inactive)]
            return {
                "has_random_ban": False,
                "group_a": list(core_pool),
                "group_b": [],
                "chosen_group": 0,
                "banned_core": [],
                "banned_sub": [],
                "mode_inactive": mode_inactive,
                "banned_bonds": list(mode_inactive),
                "active_bonds": active_bonds,
            }

        rng = random.Random(((int(seed) & 0xFFFFFFFF) ^ 0x5B4A10F3))
        shuffled_core = list(core_pool)
        rng.shuffle(shuffled_core)
        half = len(shuffled_core) // 2
        order_idx = {b: i for i, b in enumerate(mode_active)}
        group_a = sorted(shuffled_core[:half], key=lambda b: order_idx.get(b, 999))
        group_b = sorted(shuffled_core[half:], key=lambda b: order_idx.get(b, 999))

        chosen = 1 if int(group_choice) == 1 else 0
        banned_core = list(group_b if chosen == 0 else group_a)

        sub_ban_cnt = min(5, len(sub_pool) // 2)
        banned_sub = sorted(rng.sample(sub_pool, sub_ban_cnt), key=lambda b: order_idx.get(b, 999))

        banned_bonds: list[str] = list(mode_inactive)
        for b in (*banned_core, *banned_sub):
            if b not in banned_bonds:
                banned_bonds.append(b)
        banned_set = set(banned_bonds)
        active_bonds = [b for b in mode_active if b not in banned_set]
        return {
            "has_random_ban": True,
            "group_a": group_a,
            "group_b": group_b,
            "chosen_group": chosen,
            "banned_core": banned_core,
            "banned_sub": banned_sub,
            "mode_inactive": mode_inactive,
            "banned_bonds": banned_bonds,
            "active_bonds": active_bonds,
        }

    def get_diy_slot_ids_for_tier(self, tier: int) -> list[str]:
        """Return ordered DIY normal slot chess IDs for ``tier`` (5 or 6)."""
        prefix = f"chess_char_{int(tier)}_diy"
        slots = [
            cid
            for cid in self.diy_chess
            if cid.startswith(prefix) and cid in self.char_shop_chesses
        ]
        slots.sort(key=lambda cid: (self.char_shop_chesses[cid].shop_level_sort_id, cid))
        return slots

    def _client_meta(self) -> dict[str, Any]:
        return _load_client_char_meta(self.source_path.parent)

    def with_overrides(self, catalog_overrides: Mapping[str, Any] | None) -> AutoChessCatalog:
        """Return a shallow overlay catalog with custom ``garrison_defs`` / ``diy_char_overrides`` / ``char_chess_overrides``."""
        if not catalog_overrides:
            return self
        new_garrisons = dict(self.garrisons)
        new_char_chesses = dict(self.char_chesses)
        new_bonds = dict(self.bonds)
        new_diy_overrides: dict[str, dict[str, Any]] = {k: dict(v) for k, v in self.diy_char_overrides.items()}

        raw_gdefs = catalog_overrides.get("garrison_defs")
        if isinstance(raw_gdefs, Mapping):
            bond_name_map = {b.name: b.bond_id for b in self.bonds.values() if b.name}
            for gid, raw in raw_gdefs.items():
                if not isinstance(raw, Mapping):
                    continue
                gid_s = str(gid).strip()
                if not gid_s:
                    continue
                existing = new_garrisons.get(gid_s)
                ev_type = str(
                    raw.get("event_type") or raw.get("eventType")
                    or (existing.event_type if existing is not None else "SERVER_PREP_FIN")
                ).strip()
                eff_type = str(
                    raw.get("effect_type") or raw.get("effectType")
                    or (existing.effect_type or "" if existing is not None else "")
                ).strip() or None
                rune_key = str(
                    raw.get("battle_rune_key") or raw.get("battleRuneKey")
                    or (existing.battle_rune_key or "" if existing is not None else "")
                ).strip() or None
                if "description" in raw or "garrisonDesc" in raw or "garrison_desc" in raw:
                    desc = str(raw.get("description") or raw.get("garrisonDesc") or raw.get("garrison_desc") or "")
                elif existing is not None:
                    desc = existing.description
                else:
                    desc = ""
                bb_num = dict(existing.blackboard) if existing is not None else {}
                bb_str = dict(existing.blackboard_str) if existing is not None else {}
                add_num, add_str = _normalize_blackboard(raw.get("blackboard"))
                bb_num.update(add_num)
                bb_str.update(add_str)
                if isinstance(raw.get("blackboard_str"), Mapping):
                    for k, v in raw["blackboard_str"].items():
                        bb_str[str(k)] = str(v)
                raw_tb = raw.get("target_bonds") or raw.get("inferred_bonds")
                if isinstance(raw_tb, (list, tuple)):
                    inf_bonds = tuple(str(b).strip() for b in raw_tb if str(b).strip())
                else:
                    inf_bonds = tuple(
                        bond_name_map[m]
                        for m in re.findall(r"【([^】]+)】", desc)
                        if m in bond_name_map
                    )
                    if not inf_bonds and existing is not None:
                        inf_bonds = existing.inferred_bonds
                new_garrisons[gid_s] = GarrisonSpec(
                    garrison_id=gid_s,
                    event_type=ev_type,
                    effect_type=eff_type,
                    battle_rune_key=rune_key,
                    description=desc,
                    blackboard=bb_num,
                    blackboard_str=bb_str,
                    inferred_bonds=inf_bonds,
                    works_in_deck=bool(raw.get("works_in_deck", existing.works_in_deck if existing is not None else False)),
                )

        raw_diy_ov = catalog_overrides.get("diy_char_overrides")
        if isinstance(raw_diy_ov, Mapping):
            for cid, raw in raw_diy_ov.items():
                if isinstance(raw, Mapping):
                    cur = new_diy_overrides.get(str(cid), {})
                    cur.update(dict(raw))
                    new_diy_overrides[str(cid)] = cur

        raw_ch_ov = catalog_overrides.get("char_chess_overrides")
        if isinstance(raw_ch_ov, Mapping):
            for ch_id, raw in raw_ch_ov.items():
                if not isinstance(raw, Mapping):
                    continue
                ch_id_s = str(ch_id)
                base_cc = new_char_chesses.get(ch_id_s)
                if base_cc is None:
                    continue
                patch: dict[str, Any] = {}
                if "bond_ids" in raw and isinstance(raw["bond_ids"], (list, tuple)):
                    new_bids = tuple(str(x) for x in raw["bond_ids"] if str(x).strip())
                    old_bids = set(base_cc.bond_ids)
                    new_bids_set = set(new_bids)
                    for added_bid in new_bids_set - old_bids:
                        bspec = new_bonds.get(added_bid)
                        if bspec is not None and ch_id_s not in bspec.chess_id_list:
                            new_bonds[added_bid] = replace(
                                bspec, chess_id_list=bspec.chess_id_list + (ch_id_s,)
                            )
                    for removed_bid in old_bids - new_bids_set:
                        bspec = new_bonds.get(removed_bid)
                        if bspec is not None and ch_id_s in bspec.chess_id_list:
                            new_bonds[removed_bid] = replace(
                                bspec,
                                chess_id_list=tuple(c for c in bspec.chess_id_list if c != ch_id_s),
                            )
                    patch["bond_ids"] = new_bids
                if "garrison_ids" in raw and isinstance(raw["garrison_ids"], (list, tuple)):
                    patch["garrison_ids"] = tuple(str(x) for x in raw["garrison_ids"] if str(x).strip())
                if "desc" in raw and isinstance(raw["desc"], str):
                    patch["desc"] = raw["desc"]
                if patch:
                    new_char_chesses[ch_id_s] = replace(base_cc, **patch)

        return AutoChessCatalog(
            version_id=self.version_id,
            client_version_id=self.client_version_id,
            available_versions=self.available_versions,
            default_client_overrides=self.default_client_overrides,
            source_path=self.source_path,
            balance=self.balance,
            modes=self.modes,
            stages=self.stages,
            bosses=self.bosses,
            bonds=new_bonds,
            char_chesses=new_char_chesses,
            char_shop_chesses=self.char_shop_chesses,
            chess_normal_id_lookup=self.chess_normal_id_lookup,
            trap_chesses=self.trap_chesses,
            trap_shop_chesses=self.trap_shop_chesses,
            shop_levels=self.shop_levels,
            shop_char_prices=self.shop_char_prices,
            garrisons=new_garrisons,
            bands=self.bands,
            skills=self.skills,
            effects=self.effects,
            choices=self.choices,
            enemy_rewards=self.enemy_rewards,
            battle_data=self.battle_data,
            turn_info=self.turn_info,
            const_data=self.const_data,
            diy_chess=self.diy_chess,
            cultivate_effects=self.cultivate_effects,
            random_enemy_attrs=self.random_enemy_attrs,
            dynamic_enemy_keys=self.dynamic_enemy_keys,
            bounty_enemy_keys=self.bounty_enemy_keys,
            special_enemy_random_types=self.special_enemy_random_types,
            special_enemy_num=self.special_enemy_num,
            special_enemy_num_single=self.special_enemy_num_single,
            broadcast_id_codes=self.broadcast_id_codes,
            system_custom_chars=self.system_custom_chars,
            enemy_type_meta=self.enemy_type_meta,
            diy_char_overrides=new_diy_overrides,
        )

    def resolve_diy_char_bonds(self, char_id: str) -> tuple[str, ...]:
        """Resolve a DIY operator's core bonds from overrides or ``mainPower`` + ``subPower`` -> ``PowerIdList``.

        Matches client ``AutoChessUtil.TraverseCharBasicBond``: if no current-season core bond
        matches, falls back to ``const_data.fallback_bond_id`` (``emptyShip`` / 协防干员).
        """
        ov = self.diy_char_overrides.get(char_id)
        if ov is not None and isinstance(ov.get("bond_ids"), (list, tuple)) and ov["bond_ids"]:
            return tuple(str(b).strip() for b in ov["bond_ids"] if str(b).strip())
        meta = self._client_meta()["chars"].get(char_id)
        matched: list[str] = []
        if meta is not None:
            for pid in meta.get("power_ids") or ():
                for bid in self.power_id_to_bond_ids.get(pid, ()):
                    if bid not in matched:
                        matched.append(bid)
        if matched:
            matched.sort(key=lambda bid: self.bonds[bid].identifier if bid in self.bonds else 999)
            return tuple(matched)
        return (self.const_data.fallback_bond_id or "emptyShip",)

    def resolve_diy_char_garrisons(self, char_id: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Return ``(normal_garrison_ids, golden_garrison_ids)`` for a DIY operator if customized."""
        ov = self.diy_char_overrides.get(char_id)
        if not ov:
            return (), ()
        norm = tuple(str(x).strip() for x in (ov.get("garrison_ids") or ()) if str(x).strip())
        gold = tuple(str(x).strip() for x in (ov.get("golden_garrison_ids") or ()) if str(x).strip())
        return norm, (gold or norm)

    def get_boss_display_name(self, boss_id: str) -> str:
        spec = self.bosses.get(boss_id)
        if spec is None:
            return boss_id
        en_names = self._client_meta()["enemy_names"]
        for key in (spec.handbook_enemy_id, spec.enemy_id):
            if key and key in en_names:
                return en_names[key]
        return boss_id

    def get_stage_display_name(self, stage_id: str) -> str:
        m = re.search(r"_m(\d+)$", stage_id)
        if m:
            return f"战场 #{m.group(1)}"
        return stage_id

    def get_diy_candidates(self) -> list[dict[str, Any]]:
        """Return all valid DIY operators: custom unit packs + non-preset obtainable 6-star + SystemCustomChar."""
        if self._diy_candidates_cache is not None:
            return self._diy_candidates_cache
        meta_chars = self._client_meta()["chars"]
        preset_char_ids = {
            cs.char_id
            for cs in self.char_shop_chesses.values()
            if cs.char_id and not cs.is_hidden
        }
        sys_set = set(self.system_custom_chars)
        out: list[dict[str, Any]] = []
        seen_cids: set[str] = set()
        for cid, info in meta_chars.items():
            is_sys = cid in sys_set
            if not is_sys:
                if info["is_not_obtainable"] or info["rarity"] != 5 or cid in preset_char_ids:
                    continue
            bonds = self.resolve_diy_char_bonds(cid)
            g_norm, g_gold = self.resolve_diy_char_garrisons(cid)
            skills = info["skills"]
            modules = info["modules"]
            default_sk = max(0, len(skills) - 1) if skills else 0
            default_mod = modules[0]["equip_id"] if modules else ""
            item: dict[str, Any] = {
                "char_id": cid,
                "name": info["name"],
                "profession": info["profession"],
                "is_system_custom": is_sys,
                "bond_ids": list(bonds),
                "skills": skills,
                "modules": modules,
                "default_skill_index": default_sk,
                "default_uni_equip_id": default_mod,
            }
            if g_norm:
                norm_descs = [self.garrisons[g].description for g in g_norm if g in self.garrisons]
                gold_descs = [self.garrisons[g].description for g in g_gold if g in self.garrisons]
                if norm_descs:
                    item["custom_garrison_desc"] = "；".join(norm_descs)
                if gold_descs and gold_descs != norm_descs:
                    item["custom_golden_garrison_desc"] = "；".join(gold_descs)
            seen_cids.add(cid)
            out.append(item)

        try:
            from arkbattle.remote_packs import discover_custom_operator_units

            custom_units = discover_custom_operator_units()
        except Exception:
            custom_units = []

        for cu in custom_units:
            cid = str(cu.get("char_id") or "").strip()
            if not cid or cid in seen_cids:
                continue
            seen_cids.add(cid)
            bonds = self.resolve_diy_char_bonds(cid)
            g_norm, g_gold = self.resolve_diy_char_garrisons(cid)
            skills = list(cu.get("skills") or ())
            modules = list(cu.get("modules") or ())
            default_sk = int(cu.get("default_skill_index", max(0, len(skills) - 1) if skills else 0) or 0)
            default_mod = str(cu.get("default_uni_equip_id") or "")
            item = {
                "char_id": cid,
                "name": str(cu.get("name") or cid),
                "profession": str(cu.get("profession") or ""),
                "profession_cn": str(cu.get("profession_cn") or ""),
                "is_system_custom": False,
                "is_custom_unit": True,
                "pack_id": str(cu.get("pack_id") or ""),
                "requires": [str(r) for r in (cu.get("requires") or ()) if str(r).strip()],
                "bond_ids": list(bonds),
                "skills": skills,
                "modules": modules,
                "default_skill_index": default_sk,
                "default_uni_equip_id": default_mod,
            }
            if g_norm:
                norm_descs = [self.garrisons[g].description for g in g_norm if g in self.garrisons]
                gold_descs = [self.garrisons[g].description for g in g_gold if g in self.garrisons]
                if norm_descs:
                    item["custom_garrison_desc"] = "；".join(norm_descs)
                if gold_descs and gold_descs != norm_descs:
                    item["custom_golden_garrison_desc"] = "；".join(gold_descs)
            out.append(item)

        out.sort(
            key=lambda x: (
                not bool(x.get("is_custom_unit")),
                x["is_system_custom"],
                x["bond_ids"][0] if x["bond_ids"] else "zzz",
                x["name"],
            )
        )
        self._diy_candidates_cache = out
        return out

    def get_preset_operators(self) -> list[dict[str, Any]]:
        """Return all preset shop operators with Chinese names, bonds, skills, and modules."""
        if self._preset_operators_cache is not None:
            return self._preset_operators_cache
        meta_chars = self._client_meta()["chars"]
        out: list[dict[str, Any]] = []
        for cid, cs in sorted(
            self.char_shop_chesses.items(),
            key=lambda kv: (kv[1].chess_level, kv[1].shop_level_sort_id, kv[0]),
        ):
            if cs.is_hidden or not cs.char_id:
                continue
            cc = self.char_chesses.get(cid)
            info = meta_chars.get(cs.char_id) or {}
            out.append(
                {
                    "chess_id": cid,
                    "identifier": cc.identifier if cc else 0,
                    "char_id": cs.char_id,
                    "name": info.get("name") or cs.char_id,
                    "chess_level": cs.chess_level,
                    "bond_ids": list(cc.bond_ids) if cc else [],
                    "default_skill_index": cs.default_skill_index,
                    "default_uni_equip_id": cs.default_uni_equip_id or "",
                    "skills": info.get("skills") or [],
                    "modules": info.get("modules") or [],
                }
            )
        self._preset_operators_cache = out
        return out

    def compute_default_difficulty_curve(self, mode_id: str = "mode_single_20") -> dict[str, dict[str, float]]:
        """Compute cumulative R1..R15 enemy difficulty stats ``{hp, atk, aspd, mspd}`` for this catalog version."""
        sched = self.balance.get_difficulty_schedule(mode_id, version_id=self.version_id)
        raw_eff_map = (sched or {}).get("enemy_effects") or {}
        by_round: dict[int, list[str]] = defaultdict(list)
        for r_key, eff_ids in raw_eff_map.items():
            try:
                r_int = int(r_key)
            except (TypeError, ValueError):
                continue
            if isinstance(eff_ids, (list, tuple)):
                by_round[r_int].extend(str(e) for e in eff_ids if e)

        ov_eb = (self.default_client_overrides or {}).get("effect_buffs")
        ov_eb_map = ov_eb if isinstance(ov_eb, Mapping) else {}

        hp = 1.0
        atk = 1.0
        aspd = 0.0
        mspd = 0.0

        def _apply_round_effects(r_idx: int) -> None:
            nonlocal hp, atk, aspd, mspd
            for eid in by_round.get(r_idx, ()):
                eff = self.effects.get(eid)
                if eff is None:
                    continue
                eb_ov = ov_eb_map.get(eid)
                eb_ov_map = eb_ov if isinstance(eb_ov, Mapping) else None
                for idx, buff in enumerate(eff.buffs):
                    bb = dict(buff.blackboard)
                    if eb_ov_map:
                        for k, v in eb_ov_map.items():
                            k_str = str(k)
                            if ":" in k_str:
                                pfx, real_k = k_str.split(":", 1)
                                if pfx.isdigit() and int(pfx) == idx:
                                    bb[real_k] = float(v)
                            else:
                                bb[k_str] = float(v)
                    if buff.key == "enemy_attribute_mul":
                        if "max_hp" in bb:
                            hp *= float(bb["max_hp"])
                        if "atk" in bb:
                            atk *= float(bb["atk"])
                    elif buff.key == "enemy_attribute_add":
                        if "attack_speed" in bb:
                            aspd += float(bb["attack_speed"])
                    elif buff.key == "env_gbuff_new":
                        if "move_speed" in bb:
                            mspd += float(bb["move_speed"])

        for r_pre in sorted(r_k for r_k in by_round if r_k < 1):
            _apply_round_effects(r_pre)

        max_rounds = max(15, self.get_max_rounds(mode_id)) if mode_id in self.battle_data else 15
        curve: dict[str, dict[str, float]] = {}
        for r in range(1, max_rounds + 1):
            _apply_round_effects(r)
            curve[str(r)] = {
                "hp": round(hp, 4),
                "atk": round(atk, 4),
                "aspd": round(aspd, 2),
                "mspd": round(mspd, 4),
            }
        return curve

    def get_equip_pool_initial_count(self, chess_id: str) -> int:
        base_id = self.resolve_normal_chess_id(chess_id)
        if base_id in self.balance.equip_pool_copy_overrides:
            return max(0, int(self.balance.equip_pool_copy_overrides[base_id]))
        tier = self.get_trap_tier(base_id)
        return max(0, int(self.balance.equip_pool_copies.get(tier, DEFAULT_EQUIP_POOL_COPIES.get(tier, 6))))

    def get_fuse_ingredients(self, fused_chess_id: str) -> tuple[str, str] | None:
        """Return the ``(ingredient_a, ingredient_b)`` pair for a fused equip, or ``None``."""
        return self._fuse_ingredients.get(fused_chess_id)

    def is_normal_shop_equip(self, chess_id: str) -> bool:
        """True if ``chess_id`` belongs in the normal shop equip pool (non-hidden and non-golden)."""
        tshop = self.trap_shop_chesses.get(chess_id)
        if tshop is None or tshop.hide_in_shop:
            return False
        tspec = self.trap_chesses.get(chess_id)
        if tspec is not None and tspec.is_golden:
            return False
        return True

    def get_shop_level_spec(self, mode_id: str, shop_level: int) -> ShopLevelSpec:
        mode_map = self.shop_levels.get(mode_id) or self.shop_levels.get("mode_single_1") or next(iter(self.shop_levels.values()))
        clamped = max(1, min(shop_level, max(mode_map.keys())))
        return mode_map[clamped]

    def get_boss_hp(self, boss_id: str, mode_id: str) -> int:
        spec = self.bosses.get(boss_id)
        if spec is None:
            raise KeyError(f"Unknown AutoChess boss_id: {boss_id}")
        if mode_id in spec.blood_by_mode:
            return spec.blood_by_mode[mode_id]
        if "mode_single_1" in spec.blood_by_mode:
            return spec.blood_by_mode["mode_single_1"]
        return next(iter(spec.blood_by_mode.values()), 250000)

    def get_round_entries(self, mode_id: str, round_num: int) -> list[RoundBattleEntry]:
        mode_rounds = self.battle_data.get(mode_id)
        if not mode_rounds:
            raise KeyError(f"No BattleDataDict entries for mode_id={mode_id}")
        if round_num not in mode_rounds:
            raise KeyError(f"No round {round_num} in BattleDataDict for mode_id={mode_id}")
        return list(mode_rounds[round_num])

    def get_max_rounds(self, mode_id: str) -> int:
        mode_rounds = self.battle_data.get(mode_id)
        if not mode_rounds:
            return 14
        return max(mode_rounds.keys())

    def get_mode_active_bonds(self, mode_id: str) -> list[str]:
        mode = self.modes.get(mode_id)
        if mode is not None and mode.active_bond_ids:
            return [b for b in mode.active_bond_ids if b in self.bonds]
        return list(self.bonds.keys())

    def get_turn_info(self, mode_id: str, round_num: int) -> TurnInfoSpec:
        mode_turns = self.turn_info.get(mode_id, {})
        if round_num in mode_turns:
            return mode_turns[round_num]
        return TurnInfoSpec(round_num=round_num, is_boss_turn=False, normal_phase_time=60, boss_turn_hp_reduce_time=0)


def is_char_banned_by_bonds(
    catalog: AutoChessCatalog,
    chess_id: str,
    active_bonds: Collection[str],
) -> bool:
    """Return True if ``chess_id`` is banned given ``active_bonds``.

    Exact ban rule:
      - Core-bond operators (``core_bonds`` non-empty): banned iff NONE of their
        core bonds is in ``active_bonds`` (sub-bonds are ignored).
      - Non-core operators: ``bannable_sub = [b for b in bond_ids if catalog.is_bond_bannable(b)]``.
        Banned iff ``bannable_sub`` is non-empty and NONE is in ``active_bonds``.
        Operators with only non-bannable sub-bonds (weight == 0 / ``NO_BAN_BOND_IDS``)
        or no bonds are NEVER banned.
    """
    base_id = catalog.resolve_normal_chess_id(chess_id)
    cchess = catalog.char_chesses.get(chess_id) or catalog.char_chesses.get(base_id)
    if cchess is None or not cchess.bond_ids:
        return False
    return catalog.is_bonds_banned(cchess.bond_ids, active_bonds)
