"""Official Arknights PC 2.8.01 catalogs: operators, enemies, traps, tiles, and playable stages."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import copy
import json
from pathlib import Path
import re
import threading
from typing import Any
from urllib.parse import quote

from map_editor._paths import (
    DATA_DIR,
    FALLBACK_CLIENT_DATA_DIR,
    client_data_file,
    ensure_sys_paths,
)
from map_editor.catalogs.affixes import get_crisis_stages
from map_editor.catalogs.custom_units import (
    ENEMY_LEVEL_ENUM,
    ENEMY_LEVEL_LABEL,
    ENEMY_MOTION_ENUM,
    ENEMY_MOTION_LABEL,
    PROF_ORDER,
    PROFESSIONS,
    RARITY_DEFAULT_MAX_LEVEL,
    list_custom_operators,
    normalize_profession,
)
from map_editor.icon_cache import IconCache

ensure_sys_paths()

from arkbattle._runtime_bridge import TableReader  # noqa: E402
from arkbattle.catalog import clean_desc  # noqa: E402
from arkbattle.client_tables import (  # noqa: E402
    STATE,
    list_available_level_ids,
    load_roguelike_stages,
    load_stage_index,
    open_client_objects,
)
from custom_map_kit.functional_catalog import COMMON_FUNCTIONAL_PACK_NAME  # noqa: E402
from custom_map_kit.level_builder import TILE_BLACKBOARD_DEFAULTS, TILE_DEFAULTS  # noqa: E402
from theme_adapters.official_theme_registry import OFFICIAL_THEMES  # noqa: E402

CHARACTER_TABLE_PATH = client_data_file("character_table.json") or (FALLBACK_CLIENT_DATA_DIR / "character_table.json")
SKILL_TABLE_PATH = client_data_file("skill_table.json") or (FALLBACK_CLIENT_DATA_DIR / "skill_table.json")

_TRAP_CATEGORY_CN: dict[str, str] = {
    "roadblock": "路障阻挡",
    "active_device": "主动装置",
    "gate": "闸门开关",
    "detector": "反隐侦测",
    "anti_air": "防空设施",
    "objective": "战场目标",
    "aura_prop": "范围增益",
    "hazard": "危险机关",
    "mine": "地雷陷阱",
    "ally_npc": "友方单位",
    "cover": "掩体防护",
    "deploy_platform": "部署平台",
    "env_controller": "场景控制器",
    "destructible": "可破坏物",
    "light_source": "照明光源",
    "gravity_controller": "重力控制器",
}

_TRUE_HIDDEN_CONTROLLER_IDS: frozenset[str] = frozenset(
    {
        "trap_042_tidectrl",
        "trap_050_blizzard",
        "trap_058_gunctrl",
        "trap_092_vgctrl",
        "trap_121_gractrl",
        "trap_162_lrctrl",
    }
)

_BASE_TILE_CN: dict[str, tuple[str, str]] = {
    "tile_road": ("地面", "可供近战干员部署、敌方地面单位通行的常规地块。"),
    "tile_wall": ("高台", "可供远程干员部署的高台地块，阻挡敌方地面单位通行。"),
    "tile_forbidden": ("禁区", "不可部署且敌方地面单位不可通行的边界地块。"),
    "tile_floor": ("不可部署地面", "可供敌方地面单位通行，但不可部署干员的地面。"),
    "tile_start": ("侵入点", "敌方地面单位进入战场的起始位置。"),
    "tile_end": ("保护目标", "我方需要守护的蓝色目标点，敌方进入会扣除目标生命。"),
    "tile_flystart": ("空中侵入点", "敌方飞行单位进入战场的起始位置。"),
    "tile_empty": ("空地", "无地形填充的悬空区域，仅飞行单位可经过。"),
    "tile_hole": ("特种地穴", "将敌方推入其中可直接消灭，不可部署且不可常规通行。"),
    "tile_deepwater": ("深水区", "深水地形区域，不可常规部署或地面通行。"),
    "tile_ice": ("冰面", "光滑冰面地块，影响单位移动或触发活动冰面效果。"),
    "tile_wooden_wall": ("木质高台", "活动木质结构高台地块。"),
    "tile_act48side": ("活动特殊地块", "对应主题活动专属的特殊地块。"),
}

_OP_CACHE_LOCK = threading.RLock()
_OFFICIAL_OP_CACHE_KEY: tuple[int, int, int] | None = None
_OFFICIAL_OP_CACHE_DATA: list[dict[str, Any]] | None = None
_DEFAULT_ICON_CACHE: IconCache | None = None

_MODULE_ATTR_LABELS: dict[str, tuple[str, bool]] = {
    "max_hp": ("生命", False),
    "atk": ("攻击", False),
    "def": ("防御", False),
    "magic_resistance": ("法抗", False),
    "attack_speed": ("攻速", False),
    "cost": ("费用", False),
    "respawn_time": ("再部署", False),
    "block_cnt": ("阻挡", False),
    "hp_recovery_per_sec": ("每秒回血", False),
    "sp_recovery_per_sec": ("技力回复", False),
}


def invalidate_official_operator_cache() -> None:
    """Drop cached official operator catalog (e.g. after Setup initializes common-catalog.json)."""
    global _OFFICIAL_OP_CACHE_KEY, _OFFICIAL_OP_CACHE_DATA
    with _OP_CACHE_LOCK:
        _OFFICIAL_OP_CACHE_KEY = None
        _OFFICIAL_OP_CACHE_DATA = None


def _resolve_common_catalog_path() -> Path | None:
    """Locate the active extracted ``common-catalog.json`` under ``STATE/catalog``."""
    catalog_root = STATE / "catalog"
    if not catalog_root.is_dir():
        return None
    try:
        from arkbattle._runtime_bridge import load_context, material_directory

        ver = load_context(STATE, material_directory(state=STATE))
        cand = catalog_root / ver.material_version / "common-catalog.json"
        if cand.is_file():
            return cand
    except Exception:
        pass
    cands = sorted(
        (p for p in catalog_root.glob("*/common-catalog.json") if p.is_file()),
        key=lambda p: p.stat().st_mtime_ns,
        reverse=True,
    )
    return cands[0] if cands else None


def _format_module_type(raw: Mapping[str, Any], game_tags: Sequence[str]) -> tuple[str, str, str | None]:
    t1 = str(raw.get("typeName1") or "").strip().upper()
    t2 = str(raw.get("typeName2") or "").strip().upper()
    is_special = bool(raw.get("isSpecialEquip"))
    if t1 == "ISW":
        suffix = "α" if t2 == "A" else ("β" if t2 == "B" else (t2 or "α"))
        return (f"ISW-{suffix}", f"肉鸽{suffix}", "roguelike")
    if t1 == "RA":
        suffix = "α" if t2 == "A" else (t2 or "α")
        return (f"RA-{suffix}", f"生息{suffix}", "sandbox")
    if t1 == "SO":
        suffix = t2 or "A"
        kind = "roguelike" if "roguelike" in game_tags else "special"
        return (f"SO-{suffix}", f"特勤{suffix}", kind)
    suffix = "Δ" if t2 == "D" else (t2 or "X")
    full_type = f"{t1}-{suffix}" if t1 else suffix
    special_kind = ("roguelike" if "roguelike" in game_tags else "special") if is_special else None
    return (full_type, suffix, special_kind)


def _summarize_module_levels(battle_data: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    phases = (battle_data or {}).get("phases") if isinstance(battle_data, Mapping) else None
    if not isinstance(phases, list):
        return []
    out: list[dict[str, Any]] = []
    for ph in phases:
        if not isinstance(ph, Mapping):
            continue
        lv = int(ph.get("equipLevel") or (len(out) + 1))
        attr_parts: list[str] = []
        for row in ph.get("attributeBlackboard") or ():
            if not isinstance(row, Mapping):
                continue
            k = str(row.get("key") or "").strip().lower()
            v = row.get("value")
            if v is None:
                continue
            fv = float(v)
            if abs(fv) < 1e-6:
                continue
            label = _MODULE_ATTR_LABELS.get(k, (k, False))[0]
            sign = "+" if fv > 0 else ""
            num_str = str(int(round(fv))) if abs(fv - round(fv)) < 1e-4 else f"{fv:.2f}".rstrip("0").rstrip(".")
            attr_parts.append(f"{label}{sign}{num_str}")

        desc_parts: list[str] = []
        seen_desc: set[str] = set()
        for part in ph.get("parts") or ():
            if not isinstance(part, Mapping) or bool(part.get("isToken")):
                continue
            for bundle_key in ("overrideTraitDataBundle", "addOrOverrideTalentDataBundle"):
                bundle = part.get(bundle_key)
                if not isinstance(bundle, Mapping):
                    continue
                cands = bundle.get("candidates")
                if not isinstance(cands, list) or not cands:
                    continue
                c0 = next(
                    (c for c in cands if isinstance(c, Mapping) and int(c.get("requiredPotentialRank") or 0) == 0),
                    cands[0],
                )
                if not isinstance(c0, Mapping):
                    continue
                raw_text = (
                    c0.get("additionalDescription")
                    or c0.get("overrideDescripton")
                    or c0.get("overrideDescription")
                    or c0.get("upgradeDescription")
                    or c0.get("description")
                    or ""
                )
                text = clean_desc(str(raw_text)).strip()
                if text and text not in seen_desc:
                    seen_desc.add(text)
                    desc_parts.append(text)
        out.append(
            {
                "level": lv,
                "attrs": " / ".join(attr_parts),
                "desc": "；".join(desc_parts),
            }
        )
    return out


def _load_common_catalog_extras(
    common_path: Path | None,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]]]:
    """Extract selectable modules, IS battle masteries, and operator extras from ``common-catalog.json``."""
    if common_path is None or not common_path.is_file():
        return ({}, {}, {})
    try:
        cc = json.loads(common_path.read_text(encoding="utf-8"))
    except Exception:
        return ({}, {}, {})
    if not isinstance(cc, Mapping):
        return ({}, {}, {})

    modules_by_char: dict[str, list[dict[str, Any]]] = {}
    raw_modules = cc.get("modules")
    if isinstance(raw_modules, Mapping):
        for mid, mdoc in raw_modules.items():
            if not isinstance(mdoc, Mapping) or not bool(mdoc.get("selectable")):
                continue
            owner_id = str(mdoc.get("template_id") or mdoc.get("char_id") or "").strip()
            if not owner_id:
                continue
            raw = mdoc.get("raw") if isinstance(mdoc.get("raw"), Mapping) else {}
            bd = mdoc.get("battle_data") if isinstance(mdoc.get("battle_data"), Mapping) else {}
            game_tags: list[str] = []
            for ph in (bd.get("phases") or ()):
                if not isinstance(ph, Mapping):
                    continue
                for part in (ph.get("parts") or ()):
                    if not isinstance(part, Mapping):
                        continue
                    gt = str(part.get("validInGameTag") or "").strip()
                    if gt and gt not in game_tags:
                        game_tags.append(gt)
            mod_type, type_label, special_kind = _format_module_type(raw, game_tags)
            modules_by_char.setdefault(owner_id, []).append(
                {
                    "id": str(mdoc.get("id") or mid),
                    "name": str(mdoc.get("name") or raw.get("uniEquipName") or mid).strip(),
                    "type": mod_type,
                    "type_label": type_label,
                    "is_special": bool(raw.get("isSpecialEquip")),
                    "special_kind": special_kind,
                    "game_tags": game_tags,
                    "unlock_phase": int(mdoc.get("unlock_phase") or 2),
                    "unlock_level": int(mdoc.get("unlock_level") or 0),
                    "max_level": max(1, int(mdoc.get("max_level") or 3)),
                    "order": int(raw.get("charEquipOrder") or 0),
                    "levels": _summarize_module_levels(bd),
                }
            )
    for rows in modules_by_char.values():
        rows.sort(key=lambda r: (int(r.get("order") or 0), str(r.get("id") or "")))
        for r in rows:
            r.pop("order", None)

    masters_by_char: dict[str, list[dict[str, Any]]] = {}
    char_meta = cc.get("character_meta")
    if isinstance(char_meta, Mapping):
        master_map = char_meta.get("charMasterDataMap")
        if isinstance(master_map, Mapping):
            for mid, mrow in master_map.items():
                if not isinstance(mrow, Mapping):
                    continue
                mt = mrow.get("masterType")
                if mt not in (2, "BATTLE"):
                    continue
                cid = str(mrow.get("charId") or "").strip()
                if not cid:
                    continue
                lv_list = mrow.get("levelList") if isinstance(mrow.get("levelList"), list) else []
                levels = [
                    {
                        "level": int(lv.get("level") or idx),
                        "name": str(lv.get("name") or mid).strip(),
                        "description": clean_desc(str(lv.get("description") or "")).strip(),
                        "condition": str(lv.get("conditionDesc") or "").strip(),
                    }
                    for idx, lv in enumerate(lv_list, start=1)
                    if isinstance(lv, Mapping)
                ]
                if not levels:
                    continue
                masters_by_char.setdefault(cid, []).append(
                    {
                        "id": str(mrow.get("masterId") or mid),
                        "name": levels[0]["name"],
                        "max_level": max(lv["level"] for lv in levels),
                        "sort_id": int(mrow.get("sortId") or 0),
                        "levels": levels,
                    }
                )
    for rows in masters_by_char.values():
        rows.sort(key=lambda r: (int(r.get("sort_id") or 0), str(r.get("id") or "")))
        for r in rows:
            r.pop("sort_id", None)

    op_extras: dict[str, dict[str, Any]] = {}
    raw_ops = cc.get("operators")
    if isinstance(raw_ops, Mapping):
        for cid, odoc in raw_ops.items():
            if not isinstance(odoc, Mapping):
                continue
            op_extras[str(cid)] = {
                "max_potential": int(odoc.get("max_potential") or 6),
                "sp_target_id": odoc.get("spTargetId") or None,
            }

    return (modules_by_char, masters_by_char, op_extras)

_ENEMY_DB_LOCK = threading.RLock()
_ENEMY_DB_FB_STATE: tuple[bytes, Any, dict[str, int], dict[str, Any]] | None = None
_ENEMY_DB_FB_UNAVAILABLE: bool = False
_ENEMY_DB_JSON_CACHE: dict[str, Any] | None = None
_ENEMY_DB_RAW_CACHE: dict[str, list[dict[str, Any]] | None] = {}

ENEMY_DETAIL_ATTR_DEFAULTS: dict[str, int | float] = {
    "maxHp": 0,
    "atk": 0,
    "def": 0,
    "magicResistance": 0.0,
    "moveSpeed": 1.0,
    "baseAttackTime": 1.0,
    "attackSpeed": 100.0,
    "massLevel": 0,
    "hpRecoveryPerSec": 0.0,
    "epDamageResistance": 0.0,
    "epResistance": 0.0,
    "blockVolume": -1,
    "tauntLevel": 0,
}

ENEMY_DETAIL_ATTR_INT_KEYS: frozenset[str] = frozenset(
    {"maxHp", "atk", "def", "massLevel", "blockVolume", "tauntLevel"}
)

ENEMY_DETAIL_IMMUNITY_KEYS: tuple[str, ...] = (
    "stunImmune",
    "silenceImmune",
    "sleepImmune",
    "frozenImmune",
    "levitateImmune",
    "disarmedCombatImmune",
    "fearedImmune",
    "palsyImmune",
    "attractImmune",
    "teleportImmune",
    "groundBoundImmune",
    "isolateImmune",
)

_ENEMY_LEVEL_TYPE_NAMES: dict[int, str] = {0: "NORMAL", 1: "ELITE", 2: "BOSS"}
_ENEMY_MOTION_NAMES: dict[int, str] = {0: "WALK", 1: "FLY"}
_ENEMY_APPLY_WAY_NAMES: dict[int, str] = {0: "NONE", 1: "MELEE", 2: "RANGED", 3: "ALL"}

_CUSTOM_CN_TO_IMMUNITY_KEY: dict[str, str] = {
    "眩晕": "stunImmune",
    "沉默": "silenceImmune",
    "沉睡": "sleepImmune",
    "冻结": "frozenImmune",
    "浮空": "levitateImmune",
}


def get_default_icon_cache() -> IconCache:
    global _DEFAULT_ICON_CACHE
    with _OP_CACHE_LOCK:
        if _DEFAULT_ICON_CACHE is None:
            _DEFAULT_ICON_CACHE = IconCache()
        return _DEFAULT_ICON_CACHE


def _read_table_dict(path: Path, wrapper_keys: Sequence[str]) -> dict[str, Any]:
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return {}
    for wk in wrapper_keys:
        if wk in raw and isinstance(raw[wk], dict):
            return raw[wk]
    if len(raw) == 1:
        only_val = next(iter(raw.values()))
        if isinstance(only_val, dict):
            return only_val
    return raw


def _field(obj: Mapping[str, Any], *names: str, default: Any = None) -> Any:
    for n in names:
        if n in obj and obj[n] is not None:
            return obj[n]
    return default


def _parse_official_rarity(raw: Any) -> int:
    if isinstance(raw, int):
        return raw + 1 if 0 <= raw <= 5 else max(1, min(6, raw))
    if isinstance(raw, str):
        s = raw.strip().upper().removeprefix("TIER_")
        if s.isdigit():
            val = int(s)
            return val + 1 if 0 <= val <= 5 else max(1, min(6, val))
    return 1


def _build_skill_lookup(skill_table_path: Path = SKILL_TABLE_PATH) -> dict[str, dict[str, str]]:
    raw_skills = _read_table_dict(skill_table_path, ("Skills", "skills"))
    out: dict[str, dict[str, str]] = {}
    for sid, sdoc in raw_skills.items():
        if not isinstance(sdoc, Mapping):
            continue
        levels = _field(sdoc, "Levels", "levels", default=[])
        first_lv = levels[0] if isinstance(levels, list) and levels and isinstance(levels[0], Mapping) else {}
        name = str(_field(first_lv, "Name", "name", default="") or sid).strip() or sid
        icon_id = str(_field(sdoc, "IconId", "iconId", default="") or sid).strip() or sid
        out[str(sid)] = {"name": name, "icon_id": icon_id}
    return out


def list_official_operators(
    limit: int | None = None,
    *,
    character_table_path: Path | None = None,
    skill_table_path: Path | None = None,
    icon_cache: IconCache | None = None,
) -> list[dict[str, Any]]:
    """Load playable official operators strictly from ``character_table.json`` + ``skill_table.json``."""
    global _OFFICIAL_OP_CACHE_KEY, _OFFICIAL_OP_CACHE_DATA

    use_default_paths = character_table_path is None and skill_table_path is None
    eff_char_path = (
        (client_data_file("character_table.json") or CHARACTER_TABLE_PATH)
        if character_table_path is None
        else Path(character_table_path)
    )
    eff_skill_path = (
        (client_data_file("skill_table.json") or SKILL_TABLE_PATH)
        if skill_table_path is None
        else Path(skill_table_path)
    )

    common_path = _resolve_common_catalog_path() if use_default_paths else None
    cache_key: tuple[int, int, int] | None = None
    if use_default_paths and eff_char_path.is_file():
        ct_mtime = eff_char_path.stat().st_mtime_ns
        st_mtime = eff_skill_path.stat().st_mtime_ns if eff_skill_path.is_file() else 0
        cc_mtime = common_path.stat().st_mtime_ns if (common_path is not None and common_path.is_file()) else 0
        cache_key = (ct_mtime, st_mtime, cc_mtime)
        with _OP_CACHE_LOCK:
            if _OFFICIAL_OP_CACHE_KEY == cache_key and _OFFICIAL_OP_CACHE_DATA is not None:
                data = _OFFICIAL_OP_CACHE_DATA
                return copy.deepcopy(data[:limit] if (limit is not None and limit > 0) else data)

    chars = _read_table_dict(eff_char_path, ("Characters", "characters"))
    skill_lookup = _build_skill_lookup(eff_skill_path)
    modules_by_char, masters_by_char, op_extras = _load_common_catalog_extras(common_path)

    ic = icon_cache or get_default_icon_cache()
    try:
        sprite_idx: dict[str, dict[str, dict[str, str]]] | None = ic.load_or_build_index()
    except FileNotFoundError:
        sprite_idx = None

    records: list[dict[str, Any]] = []
    for cid, cdoc in chars.items():
        if not isinstance(cid, str) or not cid.startswith("char_") or not isinstance(cdoc, Mapping):
            continue
        if bool(_field(cdoc, "IsNotObtainable", "isNotObtainable", default=False)):
            continue
        prof_pair = normalize_profession(_field(cdoc, "Profession", "profession"))
        if prof_pair is None:
            continue
        phases = _field(cdoc, "Phases", "phases", default=[])
        if not isinstance(phases, list) or not phases:
            continue

        prof_id, prof_cn = prof_pair
        rarity = _parse_official_rarity(_field(cdoc, "Rarity", "rarity", default=0))
        max_evolve = max(0, len(phases) - 1)
        last_phase = phases[-1] if isinstance(phases[-1], Mapping) else {}
        max_level = int(
            _field(last_phase, "MaxLevel", "maxLevel", default=RARITY_DEFAULT_MAX_LEVEL.get(rarity, 30))
        )

        raw_skills = _field(cdoc, "Skills", "skills", default=[])
        skills: list[dict[str, Any]] = []
        if isinstance(raw_skills, list):
            for idx, sk in enumerate(raw_skills, start=1):
                if not isinstance(sk, Mapping):
                    continue
                sid = str(_field(sk, "SkillId", "skillId", default="") or "").strip()
                if not sid:
                    continue
                smeta = skill_lookup.get(sid) or {}
                skills.append(
                    {
                        "slot": idx,
                        "id": sid,
                        "name": smeta.get("name") or sid,
                        "icon_id": smeta.get("icon_id") or sid,
                    }
                )

        has_icon = (
            ic._resolve_sprite_entry("operators", cid, sprite_idx) is not None
            if sprite_idx is not None
            else (ic.cache_root / "operators" / f"{cid}.png").is_file()
        )

        extra = op_extras.get(cid) or {}
        op_modules = modules_by_char.get(cid) or []
        op_masters = masters_by_char.get(cid) or []
        records.append(
            {
                "id": cid,
                "name": str(_field(cdoc, "Name", "name", default=cid)).strip() or cid,
                "appellation": str(_field(cdoc, "Appellation", "appellation", default="") or "").strip(),
                "profession": prof_id,
                "profession_cn": prof_cn,
                "sub_profession": str(_field(cdoc, "SubProfessionId", "subProfessionId", default="") or "").strip(),
                "rarity": rarity,
                "max_evolve": max_evolve,
                "max_level": max_level,
                "max_potential": int(extra.get("max_potential") or 6),
                "skills": skills,
                "modules": op_modules,
                "battle_masters": op_masters,
                "sp_target_id": extra.get("sp_target_id"),
                "icon_url": f"/api/icons/operators/{quote(cid)}.png" if has_icon else None,
                "is_custom": False,
            }
        )

    records.sort(key=lambda r: (-int(r["rarity"]), PROF_ORDER.get(str(r["profession"]), 99), str(r["id"])))

    if use_default_paths and cache_key is not None:
        with _OP_CACHE_LOCK:
            _OFFICIAL_OP_CACHE_KEY = cache_key
            _OFFICIAL_OP_CACHE_DATA = records

    return copy.deepcopy(records[:limit] if (limit is not None and limit > 0) else records)


def get_operator_catalog(
    *,
    q: str = "",
    profession: str = "",
    source: str = "all",
    rarity: int | None = None,
    limit: int | None = None,
    icon_cache: IconCache | None = None,
) -> dict[str, Any]:
    """Return the unified official + custom operator catalog with optional filtering."""
    src = str(source or "all").strip().lower()
    if src not in ("all", "official", "custom"):
        src = "all"

    official = list_official_operators(icon_cache=icon_cache) if src in ("all", "official") else []
    custom = list_custom_operators() if src in ("all", "custom") else []

    q_low = str(q or "").strip().lower()
    prof_norm = normalize_profession(profession) if str(profession or "").strip() else None
    prof_target = prof_norm[0] if prof_norm else None

    def _matches(op: Mapping[str, Any]) -> bool:
        if prof_target is not None and op.get("profession") != prof_target:
            return False
        if rarity is not None and int(op.get("rarity") or 0) != int(rarity):
            return False
        if q_low:
            hay = " ".join(
                str(op.get(k) or "")
                for k in ("name", "id", "appellation", "profession_cn", "sub_profession", "source_manifest_name")
            ).lower()
            if q_low not in hay:
                return False
        return True

    off_f = [o for o in official if _matches(o)]
    cus_f = [c for c in custom if _matches(c)]
    if limit is not None and limit > 0:
        off_f = off_f[:limit]
        cus_f = cus_f[:limit]

    combined = cus_f + off_f
    return {
        "official": off_f,
        "custom": cus_f,
        "operators": combined,
        "professions": copy.deepcopy(PROFESSIONS),
        "total": len(combined),
    }


def load_official_enemies(icon_cache: IconCache) -> list[dict[str, Any]]:
    """Load all official Arknights enemies from ``enemies_catalog.jsonl`` or client tables."""
    idx = icon_cache.load_or_build_index()
    records: list[dict[str, Any]] = []
    jsonl_path = DATA_DIR / "enemies_catalog.jsonl"
    if jsonl_path.is_file():
        for line in jsonl_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            raw = json.loads(line)
            eid = str(raw.get("id") or "").strip()
            if not eid:
                continue
            st0 = raw.get("stats_lvl0") if isinstance(raw.get("stats_lvl0"), Mapping) else {}
            lvl_enum = ENEMY_LEVEL_ENUM.get(str(raw.get("level_type") or "NORMAL"), "NORMAL")
            mot_enum = ENEMY_MOTION_ENUM.get(str(raw.get("motion") or "WALK"), "WALK")
            has_icon = icon_cache._resolve_sprite_entry("enemies", eid, idx) is not None
            records.append(
                {
                    "id": eid,
                    "index": str(raw.get("index") or ""),
                    "name": str(raw.get("name") or eid),
                    "levelType": lvl_enum,
                    "level_type_label": ENEMY_LEVEL_LABEL.get(lvl_enum, "普通"),
                    "motion": mot_enum,
                    "motion_label": ENEMY_MOTION_LABEL.get(mot_enum, "地面"),
                    "levels_count": int(raw.get("levels_count") or 1),
                    "maxHp": int(round(float(st0.get("max_hp") or 0))),
                    "atk": int(round(float(st0.get("atk") or 0))),
                    "def": int(round(float(st0.get("def") or 0))),
                    "magicResistance": round(float(st0.get("magic_resistance") or 0.0), 1),
                    "moveSpeed": round(float(st0.get("move_speed") or 1.0), 3),
                    "baseAttackTime": round(float(st0.get("base_attack_time") or 1.0), 3),
                    "massLevel": int(st0.get("mass_level") or 0),
                    "rangeRadius": round(float(st0.get("range_radius") or -1.0), 2),
                    "lifePointReduce": int(st0.get("life_point_reduce") or 1),
                    "immunities": list(raw.get("immunities") or []),
                    "abilities": list(raw.get("abilities") or []),
                    "description": str(raw.get("description") or ""),
                    "icon_url": f"/api/icons/enemies/{eid}.png" if has_icon else None,
                    "is_custom": False,
                }
            )
        return records

    eh_p = client_data_file("enemy_handbook_table.json")
    ed_p = client_data_file("enemy_database.json")
    eh_d = (json.loads(eh_p.read_text(encoding="utf-8")).get("EnemyData") or {}) if eh_p else {}
    ed_d = (json.loads(ed_p.read_text(encoding="utf-8")).get("Enemies") or {}) if ed_p else {}

    def _val(d: Mapping[str, Any], key: str, default: Any = 0) -> Any:
        v = d.get(key)
        if isinstance(v, Mapping) and "MValue" in v:
            return v["MValue"] if v.get("MDefined", True) else default
        return v if v is not None else default

    for eid in sorted(set(eh_d.keys()) | set(ed_d.keys())):
        h = eh_d.get(eid) or {}
        lvls = ed_d.get(eid) or []
        lvl0 = (lvls[0].get("EnemyData") or {}) if (lvls and isinstance(lvls[0], Mapping)) else {}
        attrs = lvl0.get("Attributes") or {}
        lvl_enum = ENEMY_LEVEL_ENUM.get(str(h.get("EnemyLevel", _val(lvl0, "LevelType", 0))), "NORMAL")
        mot_enum = ENEMY_MOTION_ENUM.get(str(_val(lvl0, "Motion", 0)), "WALK")
        has_icon = icon_cache._resolve_sprite_entry("enemies", eid, idx) is not None
        records.append(
            {
                "id": eid,
                "index": str(h.get("EnemyIndex") or ""),
                "name": str(h.get("Name") or _val(lvl0, "Name", eid) or eid),
                "levelType": lvl_enum,
                "level_type_label": ENEMY_LEVEL_LABEL.get(lvl_enum, "普通"),
                "motion": mot_enum,
                "motion_label": ENEMY_MOTION_LABEL.get(mot_enum, "地面"),
                "levels_count": len(lvls) or 1,
                "maxHp": int(round(float(_val(attrs, "MaxHp", 0) or 0))),
                "atk": int(round(float(_val(attrs, "Atk", 0) or 0))),
                "def": int(round(float(_val(attrs, "Def", 0) or 0))),
                "magicResistance": round(float(_val(attrs, "MagicResistance", 0.0) or 0.0), 1),
                "moveSpeed": round(float(_val(attrs, "MoveSpeed", 1.0) or 1.0), 3),
                "baseAttackTime": round(float(_val(attrs, "BaseAttackTime", 1.0) or 1.0), 3),
                "massLevel": int(_val(attrs, "MassLevel", 0) or 0),
                "rangeRadius": round(float(_val(lvl0, "RangeRadius", -1.0) or -1.0), 2),
                "lifePointReduce": int(_val(lvl0, "LifePointReduce", 1) or 1),
                "immunities": [],
                "abilities": [],
                "description": clean_desc(h.get("Description") or _val(lvl0, "Description", "")),
                "icon_url": f"/api/icons/enemies/{eid}.png" if has_icon else None,
                "is_custom": False,
            }
        )
    return records


def _clean_f32(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    f = float(val)
    r = round(f, 6)
    return 0.0 if r == 0.0 else r


def _pascal_key(camel: str) -> str:
    return camel[0].upper() + camel[1:] if camel else camel


def _read_undefinable(container: Mapping[str, Any] | None, camel_key: str) -> tuple[bool, Any]:
    if not isinstance(container, Mapping):
        return (False, None)
    raw = container.get(camel_key)
    if raw is None:
        raw = container.get(_pascal_key(camel_key))
    if isinstance(raw, Mapping):
        if "m_defined" in raw:
            return (bool(raw.get("m_defined")), raw.get("m_value"))
        if "MDefined" in raw:
            return (bool(raw.get("MDefined")), raw.get("MValue"))
    return (False, None)


def _normalize_db_blackboard(raw: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if isinstance(raw, Mapping):
        for k, v in raw.items():
            ks = str(k or "").strip()
            if not ks:
                continue
            if isinstance(v, str):
                out.append({"key": ks, "value": 0.0, "valueStr": v})
            elif isinstance(v, bool):
                out.append({"key": ks, "value": 1.0 if v else 0.0, "valueStr": None})
            elif v is None:
                out.append({"key": ks, "value": 0.0, "valueStr": None})
            else:
                out.append({"key": ks, "value": _clean_f32(v), "valueStr": None})
        return out
    if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        for row in raw:
            if not isinstance(row, Mapping):
                continue
            ks = str(row.get("key") or row.get("Key") or "").strip()
            if not ks:
                continue
            vstr = row.get("valueStr") if "valueStr" in row else row.get("ValueStr")
            vnum = row.get("value") if "value" in row else row.get("Value", 0.0)
            out.append(
                {
                    "key": ks,
                    "value": _clean_f32(vnum, 0.0),
                    "valueStr": None if vstr is None else str(vstr),
                }
            )
    return out


def _apply_blackboard_delta(
    base_bb: list[dict[str, Any]],
    delta_bb: Sequence[Mapping[str, Any]] | None,
) -> list[dict[str, Any]]:
    merged = [dict(p) for p in base_bb]
    idx_by_key = {p["key"]: i for i, p in enumerate(merged)}
    for pair in _normalize_db_blackboard(delta_bb):
        k = pair["key"]
        if k in idx_by_key:
            merged[idx_by_key[k]] = pair
        else:
            idx_by_key[k] = len(merged)
            merged.append(pair)
    return merged


def _normalize_db_skill(raw: Mapping[str, Any]) -> dict[str, Any] | None:
    pkey = str(_field(raw, "prefabKey", "PrefabKey", default="") or "").strip()
    if not pkey:
        return None
    return {
        "prefabKey": pkey,
        "priority": int(_field(raw, "priority", "Priority", default=0) or 0),
        "cooldown": _clean_f32(_field(raw, "cooldown", "Cooldown", default=0.0), 0.0),
        "initCooldown": _clean_f32(_field(raw, "initCooldown", "InitCooldown", default=0.0), 0.0),
        "spCost": int(_field(raw, "spCost", "SpCost", default=0) or 0),
        "blackboard": _normalize_db_blackboard(_field(raw, "blackboard", "Blackboard")),
    }


def _apply_skills_delta(
    base_skills: list[dict[str, Any]],
    delta_skills: Sequence[Mapping[str, Any]] | None,
) -> list[dict[str, Any]]:
    merged = [
        {**sk, "blackboard": [dict(p) for p in sk.get("blackboard") or ()]}
        for sk in base_skills
    ]
    if not delta_skills:
        return merged
    idx_by_key = {sk["prefabKey"]: i for i, sk in enumerate(merged)}
    for raw_sk in delta_skills:
        if not isinstance(raw_sk, Mapping):
            continue
        norm = _normalize_db_skill(raw_sk)
        if norm is None:
            continue
        pk = norm["prefabKey"]
        if pk in idx_by_key:
            prev = merged[idx_by_key[pk]]
            merged[idx_by_key[pk]] = {
                "prefabKey": pk,
                "priority": norm["priority"],
                "cooldown": norm["cooldown"],
                "initCooldown": norm["initCooldown"],
                "spCost": norm["spCost"],
                "blackboard": _apply_blackboard_delta(prev.get("blackboard") or [], norm["blackboard"]),
            }
        else:
            idx_by_key[pk] = len(merged)
            merged.append(norm)
    return merged


def _normalize_db_sp_data(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, Mapping):
        return None
    return {
        "spType": int(_field(raw, "spType", "SpType", default=0) or 0),
        "maxSp": int(_field(raw, "maxSp", "MaxSp", default=0) or 0),
        "initSp": int(_field(raw, "initSp", "InitSp", default=0) or 0),
        "increment": _clean_f32(_field(raw, "increment", "Increment", default=0.0), 0.0),
    }


def _load_raw_enemy_levels(enemy_id: str) -> list[dict[str, Any]] | None:
    """Read raw per-level ``EnemyData`` list for ``enemy_id`` from local 2.8.01 ``enemy_database``."""
    global _ENEMY_DB_FB_STATE, _ENEMY_DB_FB_UNAVAILABLE, _ENEMY_DB_JSON_CACHE

    eid = str(enemy_id or "").strip()
    if not eid:
        return None

    with _ENEMY_DB_LOCK:
        if eid in _ENEMY_DB_RAW_CACHE:
            cached = _ENEMY_DB_RAW_CACHE[eid]
            return copy.deepcopy(cached) if cached is not None else None

        if _ENEMY_DB_FB_STATE is None and not _ENEMY_DB_FB_UNAVAILABLE:
            try:
                with open_client_objects(STATE) as (reader, index, objects):
                    cur = index.connection.cursor()
                    row = cur.execute(
                        "SELECT logical_name FROM assets "
                        "WHERE logical_name LIKE 'gamedata/levels/enemydata/enemy_database%' LIMIT 1"
                    ).fetchone()
                    if row is None:
                        _ENEMY_DB_FB_UNAVAILABLE = True
                    else:
                        raw_bytes = objects.text(index.asset(row[0]))
                        tr = TableReader(memoryview(raw_bytes)[128:], reader.schema)
                        try:
                            offsets, elem = tr.key_offsets("Torappu.EnemyDatabase", "enemies", "key")
                        finally:
                            tr.close()
                        _ENEMY_DB_FB_STATE = (raw_bytes, reader.schema, offsets, elem)
            except FileNotFoundError:
                _ENEMY_DB_FB_UNAVAILABLE = True

        if _ENEMY_DB_FB_STATE is not None:
            raw_bytes, schema, offsets, elem = _ENEMY_DB_FB_STATE
            off = offsets.get(eid)
            if off is None:
                _ENEMY_DB_RAW_CACHE[eid] = None
                return None
            tr = TableReader(memoryview(raw_bytes)[128:], schema)
            try:
                entry = tr.value(off, elem, eid)
            finally:
                tr.close()
            levels = entry.get("value") if isinstance(entry, Mapping) else None
            if not isinstance(levels, list) or not levels:
                _ENEMY_DB_RAW_CACHE[eid] = None
                return None
            _ENEMY_DB_RAW_CACHE[eid] = levels
            return copy.deepcopy(levels)

        # Fallback to extracted enemy_database.json only when FlatBuffers client objects are absent
        if _ENEMY_DB_JSON_CACHE is None:
            ed_p = client_data_file("enemy_database.json")
            if ed_p is not None:
                raw_doc = json.loads(ed_p.read_text(encoding="utf-8"))
                _ENEMY_DB_JSON_CACHE = raw_doc.get("Enemies") or raw_doc.get("enemies") or {}
            else:
                _ENEMY_DB_JSON_CACHE = {}

        levels_j = _ENEMY_DB_JSON_CACHE.get(eid)
        if not isinstance(levels_j, list) or not levels_j:
            _ENEMY_DB_RAW_CACHE[eid] = None
            return None
        _ENEMY_DB_RAW_CACHE[eid] = levels_j
        return copy.deepcopy(levels_j)


def _resolve_enum_name(val: Any, int_map: Mapping[int, str], default: str) -> str:
    if isinstance(val, int) and not isinstance(val, bool):
        return int_map.get(val, default)
    if isinstance(val, str):
        s = val.strip().upper()
        if s in int_map.values():
            return s
        if s.isdigit():
            return int_map.get(int(s), default)
    return default


def get_official_enemy_detail(enemy_id: str, level: int = 0) -> dict[str, Any] | None:
    """Resolve effective 2.8.01 ``enemy_database`` data for ``enemy_id`` at ``level`` (falling back to level 0)."""
    eid = str(enemy_id or "").strip()
    if not eid:
        return None
    raw_levels = _load_raw_enemy_levels(eid)
    if not raw_levels:
        return None

    sorted_levels: list[tuple[int, Mapping[str, Any]]] = []
    for item in raw_levels:
        if not isinstance(item, Mapping):
            continue
        lv_num = int(_field(item, "level", "Level", default=0) or 0)
        ed = _field(item, "enemyData", "EnemyData", default=None)
        if isinstance(ed, Mapping):
            sorted_levels.append((lv_num, ed))
    if not sorted_levels:
        return None
    sorted_levels.sort(key=lambda pair: pair[0])

    level_nums = [lv for lv, _ in sorted_levels]
    by_level = {lv: ed for lv, ed in sorted_levels}

    req_lv = int(level)
    if req_lv in by_level:
        resolved_lv = req_lv
    elif req_lv <= level_nums[0]:
        resolved_lv = level_nums[0]
    elif req_lv >= level_nums[-1]:
        resolved_lv = level_nums[-1]
    else:
        resolved_lv = max(lv for lv in level_nums if lv <= req_lv)

    base_ed = by_level.get(0, sorted_levels[0][1])
    target_ed = by_level[resolved_lv]
    layers = [base_ed] if target_ed is base_ed else [base_ed, target_ed]

    name = eid
    attributes: dict[str, int | float] = dict(ENEMY_DETAIL_ATTR_DEFAULTS)
    immunities: dict[str, bool] = {k: False for k in ENEMY_DETAIL_IMMUNITY_KEYS}
    life_point_reduce = 1
    range_radius = -1.0
    not_count_in_total = False
    level_type = "NORMAL"
    motion = "WALK"
    apply_way = "NONE"
    enemy_tags: list[str] = []
    skills: list[dict[str, Any]] = []
    sp_data: dict[str, Any] | None = None
    talent_bb: list[dict[str, Any]] = []

    for ed in layers:
        ok, v = _read_undefinable(ed, "name")
        if ok and v not in (None, ""):
            name = str(v)

        attrs_raw = _field(ed, "attributes", "Attributes", default=None)
        if isinstance(attrs_raw, Mapping):
            for ak in ENEMY_DETAIL_ATTR_DEFAULTS:
                ok_a, av = _read_undefinable(attrs_raw, ak)
                if ok_a and av is not None:
                    if ak in ENEMY_DETAIL_ATTR_INT_KEYS:
                        attributes[ak] = int(round(float(av)))
                    else:
                        attributes[ak] = _clean_f32(av)
            for ik in ENEMY_DETAIL_IMMUNITY_KEYS:
                ok_i, iv = _read_undefinable(attrs_raw, ik)
                if ok_i and iv is not None:
                    immunities[ik] = bool(iv)

        ok, v = _read_undefinable(ed, "lifePointReduce")
        if ok and v is not None:
            life_point_reduce = int(round(float(v)))

        ok, v = _read_undefinable(ed, "rangeRadius")
        if ok and v is not None:
            range_radius = _clean_f32(v, -1.0)

        ok, v = _read_undefinable(ed, "notCountInTotal")
        if ok and v is not None:
            not_count_in_total = bool(v)

        ok, v = _read_undefinable(ed, "levelType")
        if ok and v is not None:
            level_type = _resolve_enum_name(v, _ENEMY_LEVEL_TYPE_NAMES, level_type)

        ok, v = _read_undefinable(ed, "motion")
        if ok and v is not None:
            motion = _resolve_enum_name(v, _ENEMY_MOTION_NAMES, motion)

        ok, v = _read_undefinable(ed, "applyWay")
        if ok and v is not None:
            apply_way = _resolve_enum_name(v, _ENEMY_APPLY_WAY_NAMES, apply_way)

        ok, v = _read_undefinable(ed, "enemyTags")
        if ok:
            enemy_tags = [str(t) for t in (v or ()) if str(t or "").strip()]

        raw_skills = _field(ed, "skills", "Skills", default=None)
        if isinstance(raw_skills, Sequence) and not isinstance(raw_skills, (str, bytes)):
            skills = _apply_skills_delta(skills, raw_skills)

        raw_sp = _field(ed, "spData", "SpData", default=None)
        if isinstance(raw_sp, Mapping):
            sp_data = _normalize_db_sp_data(raw_sp)

        raw_tb = _field(ed, "talentBlackboard", "TalentBlackboard", default=None)
        if raw_tb is not None:
            talent_bb = _apply_blackboard_delta(talent_bb, raw_tb)

    return {
        "id": eid,
        "name": name,
        "is_custom": False,
        "level": resolved_lv,
        "level_count": len(level_nums),
        "levels": level_nums,
        "attributes": attributes,
        "immunities": immunities,
        "lifePointReduce": life_point_reduce,
        "rangeRadius": range_radius,
        "notCountInTotal": not_count_in_total,
        "levelType": level_type,
        "motion": motion,
        "applyWay": apply_way,
        "enemyTags": enemy_tags,
        "skills": skills,
        "spData": sp_data,
        "talentBlackboard": talent_bb,
    }


def get_enemy_detail(
    enemy_id: str,
    *,
    level: int = 0,
    custom_enemies: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Resolve full enemy detail for custom or official 2.8.01 enemies (``None`` if unknown)."""
    eid = str(enemy_id or "").strip()
    if not eid:
        return None

    for rec in custom_enemies or ():
        if isinstance(rec, Mapping) and str(rec.get("id") or "").strip() == eid:
            immunities = {k: False for k in ENEMY_DETAIL_IMMUNITY_KEYS}
            for cn_label in rec.get("immunities") or ():
                ikey = _CUSTOM_CN_TO_IMMUNITY_KEY.get(str(cn_label))
                if ikey:
                    immunities[ikey] = True
            return {
                "id": eid,
                "name": str(rec.get("name") or eid),
                "is_custom": True,
                "level": 0,
                "level_count": 1,
                "levels": [0],
                "attributes": {
                    "maxHp": int(rec.get("maxHp", 0) or 0),
                    "atk": int(rec.get("atk", 0) or 0),
                    "def": int(rec.get("def", 0) or 0),
                    "magicResistance": _clean_f32(rec.get("magicResistance", 0.0), 0.0),
                    "moveSpeed": _clean_f32(rec.get("moveSpeed", 1.0), 1.0),
                    "baseAttackTime": _clean_f32(rec.get("baseAttackTime", 1.0), 1.0),
                    "attackSpeed": 100.0,
                    "massLevel": int(rec.get("massLevel", 0) or 0),
                    "hpRecoveryPerSec": 0.0,
                    "epDamageResistance": 0.0,
                    "epResistance": 0.0,
                    "blockVolume": -1,
                    "tauntLevel": 0,
                },
                "immunities": immunities,
                "lifePointReduce": int(rec.get("lifePointReduce", 1) if rec.get("lifePointReduce") is not None else 1),
                "rangeRadius": _clean_f32(rec.get("rangeRadius", -1.0), -1.0),
                "notCountInTotal": False,
                "levelType": ENEMY_LEVEL_ENUM.get(str(rec.get("levelType") or "NORMAL"), "NORMAL"),
                "motion": ENEMY_MOTION_ENUM.get(str(rec.get("motion") or "WALK"), "WALK"),
                "applyWay": _resolve_enum_name(rec.get("apply_way", 1), _ENEMY_APPLY_WAY_NAMES, "MELEE"),
                "enemyTags": [str(t) for t in (rec.get("enemy_tags") or ()) if str(t or "").strip()],
                "skills": [],
                "spData": None,
                "talentBlackboard": [],
            }

    return get_official_enemy_detail(eid, level=level)


def load_traps_catalog(theme_packs_root: Path, icon_cache: IconCache) -> list[dict[str, Any]]:
    """Load the official 173 traps/devices catalog with Chinese descriptions and icons."""
    idx = icon_cache.load_or_build_index()
    cat_path = theme_packs_root / COMMON_FUNCTIONAL_PACK_NAME / "functional_catalog.json"
    cat = json.loads(cat_path.read_text(encoding="utf-8")) if cat_path.is_file() else {}
    d_traps = cat.get("d_class_traps") if isinstance(cat.get("d_class_traps"), Mapping) else {}

    ct_p = client_data_file("character_table.json")
    ct_chars: Mapping[str, Any] = {}
    if ct_p is not None:
        ct_raw = json.loads(ct_p.read_text(encoding="utf-8"))
        ct_chars = ct_raw.get("Characters") or ct_raw

    st_p = client_data_file("skill_table.json")
    skills_raw: Mapping[str, Any] = {}
    if st_p is not None:
        st_raw = json.loads(st_p.read_text(encoding="utf-8"))
        skills_raw = st_raw.get("Skills") or st_raw

    items: list[dict[str, Any]] = []
    for tid in sorted(d_traps.keys()):
        info = d_traps[tid]
        if not isinstance(info, Mapping):
            continue
        c_row = ct_chars.get(tid) if isinstance(ct_chars.get(tid), Mapping) else {}
        raw_cat = str(info.get("category") or "active_device").strip().lower()
        cat_cn = _TRAP_CATEGORY_CN.get(raw_cat, "战场装置")
        name = str(c_row.get("Name") or info.get("official_name") or tid).strip()

        desc = clean_desc(c_row.get("Description") or info.get("official_description") or "")
        if not desc:
            for sk_ref in c_row.get("Skills") or []:
                sid = (sk_ref or {}).get("SkillId") if isinstance(sk_ref, Mapping) else None
                if sid and sid in skills_raw:
                    lvls = (skills_raw[sid] or {}).get("Levels") or []
                    if lvls:
                        cand = clean_desc(lvls[0].get("Description"), lvls[0].get("Blackboard"))
                        if cand:
                            desc = cand
                            break
        if not desc:
            desc = f"{cat_cn}：{name}"

        tpl = info.get("token_inst_template") if isinstance(info.get("token_inst_template"), Mapping) else {}
        hidden_ctrl = (
            tid in _TRUE_HIDDEN_CONTROLLER_IDS
            or bool(tpl.get("hidden", False))
            or ("控制" in name and "器" in name)
        )
        has_icon = icon_cache._resolve_sprite_entry("traps", tid, idx) is not None
        items.append(
            {
                "trap_id": tid,
                "name": name,
                "description": desc,
                "category": cat_cn,
                "summary": desc,
                "icon_url": f"/api/icons/traps/{tid}.png" if has_icon else None,
                "hidden_controller": hidden_ctrl,
            }
        )
    return items


def _classify_tile_cn(tile_key: str) -> str:
    k = tile_key.lower()
    if k in (
        "tile_road",
        "tile_wall",
        "tile_floor",
        "tile_forbidden",
        "tile_start",
        "tile_end",
        "tile_flystart",
        "tile_empty",
    ):
        return "基础地形"
    if any(t in k for t in ("water", "sea", "puddle", "pollution", "mire", "quicksand", "beach", "shallow")):
        return "水体与流沙"
    if any(t in k for t in ("ice", "tel", "hole", "woodrd", "stairs", "grvty", "balloon", "ristar", "passable", "sandrope")):
        return "位移与机关"
    if any(t in k for t in ("volcano", "volspread", "infection", "healing", "defup", "defbreak", "corrosion", "bigforce", "speedup", "toxic", "steam", "smog", "gazebo", "fire", "furnace", "sp")):
        return "增益与环境"
    if any(t in k for t in ("reed", "grass", "yinyang", "sleep", "dream", "flower", "creep", "magic_circle", "fence", "richfd", "crop", "leaf", "bamboo")):
        return "生态与特殊"
    return "活动机制"


def load_tiles_catalog(theme_packs_root: Path) -> list[dict[str, Any]]:
    """Load the official base + functional tiles catalog with Chinese labels and defaults."""
    cat_path = theme_packs_root / COMMON_FUNCTIONAL_PACK_NAME / "functional_catalog.json"
    cat = json.loads(cat_path.read_text(encoding="utf-8")) if cat_path.is_file() else {}
    vki = cat.get("visual_kind_index") if isinstance(cat.get("visual_kind_index"), Mapping) else {}
    a_nat = cat.get("a_class_native_effects") if isinstance(cat.get("a_class_native_effects"), Mapping) else {}
    b_3d = cat.get("b_class_3d_fallbacks") if isinstance(cat.get("b_class_3d_fallbacks"), Mapping) else {}
    flat_d = cat.get("flat_decal_fallbacks") if isinstance(cat.get("flat_decal_fallbacks"), Mapping) else {}

    st_p = client_data_file("stage_table.json")
    tile_info: Mapping[str, Any] = {}
    if st_p is not None:
        st_raw = json.loads(st_p.read_text(encoding="utf-8"))
        tile_info = st_raw.get("TileInfo") or st_raw.get("tileInfo") or {}

    all_keys = sorted(set(vki.keys()) | set(TILE_DEFAULTS.keys()) | set(tile_info.keys()))
    items: list[dict[str, Any]] = []
    for tk in all_keys:
        defs = TILE_DEFAULTS.get(tk)
        if defs is None:
            low_k = tk.lower()
            if any(w in low_k for w in ("end", "start", "green")):
                defs = {"heightType": 0, "buildableType": 0, "passableMask": 3}
            elif "water" in low_k:
                defs = {"heightType": 0, "buildableType": 1, "passableMask": 3}
            elif any(w in low_k for w in ("achand", "acshop")):
                defs = {"heightType": 1, "buildableType": 0, "passableMask": 2}
            else:
                defs = {"heightType": 0, "buildableType": 1, "passableMask": 3}
        ti = tile_info.get(tk) if isinstance(tile_info.get(tk), Mapping) else {}
        nat = a_nat.get(tk) if isinstance(a_nat.get(tk), Mapping) else {}
        b3 = b_3d.get(tk) if isinstance(b_3d.get(tk), Mapping) else {}
        fd = flat_d.get(tk) if isinstance(flat_d.get(tk), Mapping) else {}
        base_cn = _BASE_TILE_CN.get(tk)

        name = str(
            ti.get("Name") or (base_cn[0] if base_cn else "") or nat.get("name") or fd.get("name") or tk
        ).strip()
        desc = clean_desc(ti.get("Description") or (base_cn[1] if base_cn else ""))
        if not desc:
            desc = f"{_classify_tile_cn(tk)}：{name}"

        vkind = str(vki.get(tk) or "").strip().lower()
        if not vkind:
            if tk in flat_d:
                vkind = "flat_decal"
            elif tk in b_3d:
                vkind = "mesh_3d"
            elif tk in a_nat:
                vkind = "native_effect"
            else:
                vkind = "base"

        b3_rule = b3.get("rule") if isinstance(b3.get("rule"), Mapping) else {}
        if vkind == "flat_decal":
            vsummary = "地表符文贴花"
        elif vkind == "mesh_3d":
            if tk in ("tile_telin", "tile_telout", "tile_stairs"):
                vsummary = "通道/阶梯模型"
            elif b3_rule.get("overlay_mesh") or b3_rule.get("overlay_mesh_variants"):
                vsummary = "立体叠加模型"
            else:
                vsummary = "立体功能模型"
        elif vkind == "native_effect":
            vsummary = "动态特效地块"
        else:
            vsummary = "常规地形地块"

        items.append(
            {
                "tile_key": tk,
                "name": name,
                "description": desc,
                "category": _classify_tile_cn(tk),
                "visual_kind": vkind,
                "visual_summary": vsummary,
                "height_type": int(defs.get("heightType", 0)),
                "buildable_type": int(defs.get("buildableType", 1)),
                "passable_mask": int(defs.get("passableMask", 3)),
                "is_functional": tk in vki
                or tk in ("tile_water", "tile_poison", "tile_volcano_strife", "tile_green"),
                "default_blackboard": copy.deepcopy(TILE_BLACKBOARD_DEFAULTS.get(tk))
                if tk in TILE_BLACKBOARD_DEFAULTS
                else None,
                "thumb_url": f"/api/thumbs/tile/{tk}.png",
            }
        )
    return items


def _load_roguelike_topic_names() -> dict[str, str]:
    """Decode Integrated Strategies topic display names via ``arkbattle.client_tables``."""
    names: dict[str, str] = {}
    with open_client_objects(STATE) as (reader, index, objects):
        cur = index.connection.cursor()
        rt_row = cur.execute(
            "SELECT logical_name FROM assets WHERE logical_name LIKE 'gamedata/excel/roguelike_topic_table%' LIMIT 1"
        ).fetchone()
        if not rt_row:
            return names
        rt_bytes = objects.text(index.asset(rt_row[0]))
        rt_parser = TableReader(memoryview(rt_bytes)[128:], reader.schema)
        rt_doc = rt_parser.object(
            rt_parser.indirect(0),
            "Torappu.RoguelikeTopicTable",
            "roguelike_topic_table",
            {"topics"},
        )
        for tid, info in (rt_doc.get("topics") or {}).items():
            if isinstance(info, Mapping):
                names[str(tid)] = str(info.get("name") or tid).replace("\xa0", " ").strip()
    return names


def load_stages_catalog() -> list[dict[str, Any]]:
    """Load importable official stages + Integrated Strategies (IS1-IS6) + RecalRune Crisis stages."""
    raw_stages = load_stage_index(STATE)

    available_levels: set[str] | None = None
    roguelike_entries: list[dict[str, Any]] = []
    try:
        avail_raw = list_available_level_ids(STATE)
        if avail_raw:
            available_levels = {s.lower() for s in avail_raw}
        topic_names = _load_roguelike_topic_names()
        rl_stages = load_roguelike_stages(STATE)
        for rsid, rinfo in rl_stages.items():
            rlid = str(rinfo.get("levelId") or "").strip()
            if not rlid:
                continue
            if available_levels is not None and rlid.lower() not in available_levels:
                continue
            rname = str(rinfo.get("name") or "").replace("\xa0", " ").strip()
            rcode = str(rinfo.get("code") or rsid).replace("\xa0", " ").strip()
            if not rname:
                continue
            tid = str(rinfo.get("topicId") or "")
            roguelike_entries.append(
                {
                    "stage_id": str(rsid),
                    "code": rcode,
                    "name": rname,
                    "activity_name": topic_names.get(tid, tid),
                    "category": "集成战略",
                    "_cat_rank": 3,
                }
            )
    except FileNotFoundError:
        available_levels = None

    zones: Mapping[str, Any] = {}
    zp = client_data_file("zone_table.json")
    if zp is not None:
        zd = json.loads(zp.read_text(encoding="utf-8"))
        zones = zd.get("Zones") or zd.get("zones") or {}

    activities: Mapping[str, Any] = {}
    ap = client_data_file("activity_table.json")
    if ap is not None:
        ad = json.loads(ap.read_text(encoding="utf-8"))
        activities = ad.get("BasicInfo") or ad.get("basicInfo") or {}

    def _clean_text(val: Any) -> str:
        return str(val or "").replace("\xa0", " ").strip()

    def _category_of(stage_type: Any, lid: str) -> tuple[str, int]:
        st_str = str(stage_type if stage_type is not None else "").strip()
        low_lid = lid.lower()
        if st_str in ("", "0", "MAIN") or low_lid.startswith(("obt/main/", "obt/training/")):
            return ("主线", 0)
        if st_str in ("5", "SUB"):
            return ("主线", 1)
        if st_str in ("3", "ACTIVITY") or low_lid.startswith("activities/"):
            return ("活动", 2)
        if st_str in ("6", "CAMPAIGN") or low_lid.startswith("obt/campaign/"):
            return ("剿灭", 3)
        if st_str in ("1", "DAILY") or low_lid.startswith("obt/weekly/"):
            return ("物资", 4)
        if st_str in ("9", "CLIMB_TOWER") or low_lid.startswith("obt/legion/"):
            return ("保全", 5)
        return ("其他", 6)

    def _activity_name_of(zone_id: str, lid: str, cat: str) -> str:
        parts = lid.split("/")
        if len(parts) >= 2 and parts[0].lower() == "activities":
            act_key = parts[1]
            a_info = activities.get(act_key)
            if isinstance(a_info, Mapping) and a_info.get("Name"):
                return _clean_text(a_info["Name"])
            th = OFFICIAL_THEMES.get(act_key)
            if isinstance(th, Mapping) and th.get("activity_name"):
                return _clean_text(th["activity_name"])
        z_info = zones.get(zone_id)
        if isinstance(z_info, Mapping):
            z1 = _clean_text(z_info.get("ZoneNameFirst"))
            z2 = _clean_text(z_info.get("ZoneNameSecond"))
            joined = " ".join(p for p in (z1, z2) if p)
            if joined:
                return joined
        return {"剿灭": "剿灭作战", "物资": "物资筹备", "保全": "保全派驻"}.get(cat, cat)

    dedup: dict[tuple[str, str], tuple[int, dict[str, Any]]] = {}
    for sid, st in raw_stages.items():
        if not isinstance(st, Mapping):
            continue
        lid = _clean_text(st.get("levelId"))
        code = _clean_text(st.get("code"))
        name = _clean_text(st.get("name"))
        if not lid or not code or code == "???":
            continue
        if available_levels is not None and lid.lower() not in available_levels:
            continue
        if "#f#" in sid or st.get("difficulty") == 2 or st.get("isStoryOnly"):
            continue
        low_sid = sid.lower()
        if low_sid.startswith(("guide_", "easy_", "tough_", "story_")):
            continue

        zone_id = _clean_text(st.get("zoneId"))
        cat, cat_rank = _category_of(st.get("stageType"), lid)
        act_name = _activity_name_of(zone_id, lid, cat)

        pref = 0
        if "permanent_" in low_sid or "_rep" in low_sid:
            pref += 10
        if low_sid.startswith("main_"):
            pref -= 5
        pref += len(sid) // 20

        rec = {
            "stage_id": sid,
            "code": code,
            "name": name or code,
            "activity_name": act_name,
            "category": cat,
            "_cat_rank": cat_rank,
        }
        dkey = (code, name or code)
        prev = dedup.get(dkey)
        if prev is None or pref < prev[0]:
            dedup[dkey] = (pref, rec)

    def _nat_key(rec: dict[str, Any]) -> tuple[Any, ...]:
        if "_crisis_order" in rec:
            return (rec["_cat_rank"], "", [int(rec["_crisis_order"])], rec["stage_id"])
        tokens = re.split(r"(\d+)", rec["code"])
        parsed = [int(t) if t.isdigit() else t.lower() for t in tokens]
        return (rec["_cat_rank"], rec["activity_name"], parsed, rec["stage_id"])

    rl_dedup: dict[tuple[str, str, str], dict[str, Any]] = {}
    for rrec in roguelike_entries:
        rkey = (rrec["activity_name"], rrec["name"], rrec["code"])
        if rkey not in rl_dedup or len(rrec["stage_id"]) < len(rl_dedup[rkey]["stage_id"]):
            rl_dedup[rkey] = rrec

    existing_sids = (
        {item[1]["stage_id"] for item in dedup.values()}
        | {rrec["stage_id"] for rrec in rl_dedup.values()}
        | set(raw_stages.keys())
    )
    crisis_entries: list[dict[str, Any]] = []
    try:
        for idx, cst in enumerate(get_crisis_stages(), start=1):
            csid = _clean_text(cst.get("stage_id"))
            if not csid or csid in existing_sids:
                continue
            clid = _clean_text(cst.get("level_id"))
            if available_levels is not None and clid and clid.lower() not in available_levels:
                continue
            ccode = _clean_text(cst.get("level_code"))
            if not ccode:
                m_rc = re.search(r"(\d+)-(\d+)$", csid)
                ccode = f"净罪{m_rc.group(1)}-{int(m_rc.group(2))}" if m_rc else f"净罪{idx}"
            cname = _clean_text(cst.get("name")) or csid
            cact = _clean_text(cst.get("source_name")) or "净罪作战"
            existing_sids.add(csid)
            crisis_entries.append(
                {
                    "stage_id": csid,
                    "code": ccode,
                    "name": cname,
                    "activity_name": cact,
                    "category": "危机合约",
                    "_cat_rank": 3,
                    "_crisis_order": idx,
                }
            )
    except FileNotFoundError:
        pass

    combined = [item[1] for item in dedup.values()] + list(rl_dedup.values()) + crisis_entries
    ordered = sorted(combined, key=_nat_key)
    for rec in ordered:
        rec.pop("_cat_rank", None)
        rec.pop("_crisis_order", None)
    return ordered
