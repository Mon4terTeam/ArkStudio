"""Custom operator & custom enemy manifest discovery and secure asset resolution."""
from __future__ import annotations

from collections.abc import Mapping
import json
from pathlib import Path
import threading
from typing import Any
from urllib.parse import quote

from map_editor._paths import (
    ARK_BATTLE_ROOT,
    CUSTOM_EXPORTS_ROOT,
    CUSTOM_UNITS_ROOT,
    REPO_ROOT,
    ensure_sys_paths,
    rel_to_repo,
    safe_segment,
)

ensure_sys_paths()

from arkbattle.catalog import clean_desc  # noqa: E402
from arkbattle.custom_ops.manifest_io import is_windows_drive_path  # noqa: E402

ALLOWED_CUSTOM_ASSET_EXTS: frozenset[str] = frozenset({".png", ".jpg", ".jpeg", ".webp"})

PROFESSIONS: list[dict[str, Any]] = [
    {"id": "PIONEER", "code": 512, "cn": "先锋"},
    {"id": "WARRIOR", "code": 1, "cn": "近卫"},
    {"id": "TANK", "code": 4, "cn": "重装"},
    {"id": "SNIPER", "code": 2, "cn": "狙击"},
    {"id": "CASTER", "code": 32, "cn": "术师"},
    {"id": "MEDIC", "code": 8, "cn": "医疗"},
    {"id": "SUPPORT", "code": 16, "cn": "辅助"},
    {"id": "SPECIAL", "code": 64, "cn": "特种"},
]

PROF_ORDER: dict[str, int] = {p["id"]: i for i, p in enumerate(PROFESSIONS)}
_PROF_CODE_TO_INFO: dict[int, tuple[str, str]] = {
    int(p["code"]): (str(p["id"]), str(p["cn"])) for p in PROFESSIONS
}
_PROF_ALIAS_TO_INFO: dict[str, tuple[str, str]] = {
    "PIONEER": ("PIONEER", "先锋"),
    "VANGUARD": ("PIONEER", "先锋"),
    "先锋": ("PIONEER", "先锋"),
    "WARRIOR": ("WARRIOR", "近卫"),
    "GUARD": ("WARRIOR", "近卫"),
    "近卫": ("WARRIOR", "近卫"),
    "TANK": ("TANK", "重装"),
    "DEFENDER": ("TANK", "重装"),
    "重装": ("TANK", "重装"),
    "SNIPER": ("SNIPER", "狙击"),
    "狙击": ("SNIPER", "狙击"),
    "CASTER": ("CASTER", "术师"),
    "术师": ("CASTER", "术师"),
    "MEDIC": ("MEDIC", "医疗"),
    "医疗": ("MEDIC", "医疗"),
    "SUPPORT": ("SUPPORT", "辅助"),
    "SUPPORTER": ("SUPPORT", "辅助"),
    "辅助": ("SUPPORT", "辅助"),
    "SPECIAL": ("SPECIAL", "特种"),
    "SPECIALIST": ("SPECIAL", "特种"),
    "特种": ("SPECIAL", "特种"),
}

RARITY_DEFAULT_MAX_EVOLVE: dict[int, int] = {1: 0, 2: 0, 3: 1, 4: 2, 5: 2, 6: 2}
RARITY_DEFAULT_MAX_LEVEL: dict[int, int] = {1: 30, 2: 30, 3: 55, 4: 70, 5: 80, 6: 90}

ENEMY_LEVEL_ENUM: dict[str, str] = {
    "普通": "NORMAL",
    "精英": "ELITE",
    "领袖": "BOSS",
    "NORMAL": "NORMAL",
    "ELITE": "ELITE",
    "BOSS": "BOSS",
    "0": "NORMAL",
    "1": "ELITE",
    "2": "BOSS",
}
ENEMY_LEVEL_LABEL: dict[str, str] = {"NORMAL": "普通", "ELITE": "精英", "BOSS": "领袖"}
ENEMY_MOTION_ENUM: dict[str, str] = {
    "地面": "WALK",
    "飞行": "FLY",
    "WALK": "WALK",
    "FLY": "FLY",
    "0": "WALK",
    "1": "FLY",
}
ENEMY_MOTION_LABEL: dict[str, str] = {"WALK": "地面", "FLY": "飞行"}

_CUSTOM_IMMUNITY_MAP: tuple[tuple[str, str], ...] = (
    ("stun_immune", "眩晕"),
    ("silence_immune", "沉默"),
    ("sleep_immune", "沉睡"),
    ("frozen_immune", "冻结"),
    ("levitate_immune", "浮空"),
)


def normalize_profession(raw: Any) -> tuple[str, str] | None:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return _PROF_CODE_TO_INFO.get(raw)
    if isinstance(raw, float) and raw.is_integer():
        return _PROF_CODE_TO_INFO.get(int(raw))
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return None
        if s.isdigit():
            return _PROF_CODE_TO_INFO.get(int(s))
        return _PROF_ALIAS_TO_INFO.get(s.upper()) or _PROF_ALIAS_TO_INFO.get(s)
    return None


def iter_custom_manifest_paths(custom_units_root: Path = CUSTOM_UNITS_ROOT) -> list[Path]:
    """List deterministic ``*.manifest.json`` paths under ``custom_units/exports`` and ``custom_units``."""
    root = Path(custom_units_root).resolve()
    if not root.is_dir():
        return []
    found: list[Path] = []
    seen: set[Path] = set()
    exports_dir = root / "exports"
    if exports_dir.is_dir():
        for p in sorted(exports_dir.glob("**/*.manifest.json")):
            rp = p.resolve()
            if rp.is_file() and rp not in seen:
                seen.add(rp)
                found.append(rp)
    for p in sorted(root.glob("*.manifest.json")):
        rp = p.resolve()
        if rp.is_file() and rp not in seen:
            seen.add(rp)
            found.append(rp)
    return found


def resolve_custom_asset_file(
    manifest_path: str,
    rel_path: str,
    *,
    custom_units_root: Path = CUSTOM_UNITS_ROOT,
) -> Path:
    """Resolve an icon/avatar file strictly inside ``ark-battle/custom_units``."""
    root = custom_units_root.resolve()
    m_raw = str(manifest_path or "").strip()
    r_raw = str(rel_path or "").strip()
    if not m_raw or not r_raw or "\x00" in m_raw or "\x00" in r_raw:
        raise ValueError("Invalid custom asset path")
    if is_windows_drive_path(r_raw) or Path(r_raw).is_absolute():
        raise PermissionError("Absolute custom asset path is forbidden")

    m_cand = Path(m_raw)
    if m_cand.is_absolute():
        m_abs = m_cand.resolve()
    else:
        cand_repo = (REPO_ROOT / m_cand).resolve()
        cand_ab = (ARK_BATTLE_ROOT / m_cand).resolve()
        cand_cu = (root / m_cand).resolve()
        m_abs = cand_repo if cand_repo.is_file() else (cand_ab if cand_ab.is_file() else cand_cu)

    if not m_abs.is_relative_to(root):
        raise PermissionError(f"Manifest path escapes custom_units root: {manifest_path!r}")
    if not m_abs.is_file() or not m_abs.name.endswith(".manifest.json"):
        raise FileNotFoundError(f"Custom manifest not found: {manifest_path!r}")

    target = (m_abs.parent / r_raw).resolve()
    if not target.is_relative_to(root):
        raise PermissionError(f"Asset path escapes custom_units root: {rel_path!r}")
    if target.suffix.lower() not in ALLOWED_CUSTOM_ASSET_EXTS:
        raise PermissionError(f"Unsupported custom asset extension: {target.suffix!r}")
    if not target.is_file():
        raise FileNotFoundError(f"Custom asset not found: {rel_path!r}")
    return target


def _custom_asset_url(manifest_rel: str, rel_file: str) -> str:
    return f"/api/operators/custom-asset?manifest={quote(manifest_rel, safe='')}&file={quote(rel_file, safe='')}"


def list_custom_operators(
    *,
    exports_root: Path = CUSTOM_EXPORTS_ROOT,
    custom_units_root: Path = CUSTOM_UNITS_ROOT,
) -> list[dict[str, Any]]:
    """Scan ``ark-battle/custom_units/exports/**/*.manifest.json`` for custom operators."""
    exp_root = exports_root.resolve()
    cu_root = custom_units_root.resolve()
    if not exp_root.is_dir():
        return []

    seen: set[tuple[str, str]] = set()
    records: list[dict[str, Any]] = []

    for mf_path in sorted(exp_root.rglob("*.manifest.json")):
        if not mf_path.is_file():
            continue
        doc = json.loads(mf_path.read_text(encoding="utf-8"))
        if not isinstance(doc, Mapping):
            continue

        raw_ops: list[Any] = []
        if isinstance(doc.get("operators"), list):
            raw_ops.extend(doc["operators"])
        if isinstance(doc.get("characters"), list):
            raw_ops.extend(doc["characters"])

        manifest_rel = rel_to_repo(mf_path)
        source_manifest_name = mf_path.name

        for op in raw_ops:
            if not isinstance(op, Mapping):
                continue
            op_id = str(op.get("id") or "").strip()
            if not op_id:
                continue
            dedupe_key = (op_id, manifest_rel)
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)

            prof_id, prof_cn = normalize_profession(op.get("profession")) or ("SPECIAL", "特种")
            try:
                rarity = max(1, min(6, int(op.get("rarity", 6))))
            except (TypeError, ValueError):
                rarity = 6

            max_evolve = RARITY_DEFAULT_MAX_EVOLVE.get(rarity, 2)
            max_level = RARITY_DEFAULT_MAX_LEVEL.get(rarity, 90)
            default_skill_slot = int(op.get("selected_skill_slot") or 1)

            skills_out: list[dict[str, Any]] = []
            raw_skills = op.get("skills")
            if isinstance(raw_skills, list):
                for idx, sk in enumerate(raw_skills, start=1):
                    if not isinstance(sk, Mapping):
                        continue
                    slot_num = int(sk.get("slot") or idx)
                    sk_id = str(sk.get("id") or f"skill_{slot_num}").strip()
                    sk_name = str(sk.get("name") or sk_id).strip()
                    icon_file = str(sk.get("icon_file") or "").strip()
                    sk_icon_url: str | None = None
                    if icon_file:
                        try:
                            resolve_custom_asset_file(manifest_rel, icon_file, custom_units_root=cu_root)
                            sk_icon_url = _custom_asset_url(manifest_rel, icon_file)
                        except (FileNotFoundError, PermissionError, ValueError):
                            sk_icon_url = None
                    skills_out.append(
                        {
                            "slot": slot_num,
                            "id": sk_id,
                            "name": sk_name,
                            "icon_id": str(sk.get("icon_id") or "").strip(),
                            "icon_file": icon_file,
                            "icon_url": sk_icon_url,
                        }
                    )

            avatar_file = str(op.get("avatar_file") or "").strip()
            icon_url: str | None = None
            if avatar_file:
                try:
                    resolve_custom_asset_file(manifest_rel, avatar_file, custom_units_root=cu_root)
                    icon_url = _custom_asset_url(manifest_rel, avatar_file)
                except (FileNotFoundError, PermissionError, ValueError):
                    icon_url = None

            is_standalone = (
                mf_path.parent.name == op_id or mf_path.name == f"{op_id}.manifest.json"
            )
            records.append(
                {
                    "id": op_id,
                    "name": str(op.get("name") or op_id).strip() or op_id,
                    "appellation": str(op.get("appellation") or op.get("name_en") or "").strip(),
                    "profession": prof_id,
                    "profession_cn": prof_cn,
                    "sub_profession": str(
                        op.get("sub_profession_id") or op.get("sub_profession") or ""
                    ).strip(),
                    "rarity": rarity,
                    "max_evolve": max_evolve,
                    "max_level": max_level,
                    "default_skill_slot": default_skill_slot,
                    "skills": skills_out,
                    "avatar_file": avatar_file,
                    "icon_url": icon_url,
                    "manifest_path": manifest_rel,
                    "source_manifest_name": source_manifest_name,
                    "is_standalone_manifest": is_standalone,
                    "is_custom": True,
                }
            )

    records.sort(
        key=lambda r: (
            not bool(r["is_standalone_manifest"]),
            -int(r["rarity"]),
            str(r["id"]),
            str(r["manifest_path"]),
        )
    )
    return records


def _resolve_custom_enemy_icon(
    raw_icon: Any,
    manifest_dir: Path,
    custom_units_root: Path,
) -> Path | None:
    s = str(raw_icon or "").strip()
    if not s:
        return None
    p = Path(s)
    cand = p.resolve() if p.is_absolute() else (manifest_dir / p).resolve()
    if not cand.is_relative_to(custom_units_root.resolve()):
        return None
    if cand.is_file() and cand.suffix.lower() in ALLOWED_CUSTOM_ASSET_EXTS:
        return cand
    return None


def discover_custom_enemies(
    custom_units_root: Path = CUSTOM_UNITS_ROOT,
    repo_root: Path = REPO_ROOT,
) -> tuple[list[dict[str, Any]], dict[str, Path]]:
    """Scan custom unit manifests for custom enemies (read-only, deterministic)."""
    root_resolved = Path(custom_units_root).resolve()
    repo_resolved = Path(repo_root).resolve()
    by_id: dict[str, tuple[bool, dict[str, Any], Path | None]] = {}

    for mpath in iter_custom_manifest_paths(root_resolved):
        doc = json.loads(mpath.read_text(encoding="utf-8"))
        if not isinstance(doc, Mapping):
            continue
        enemies = doc.get("enemies")
        if not isinstance(enemies, list):
            continue

        rel_manifest = rel_to_repo(mpath, repo_resolved)
        source_manifest_name = mpath.name

        for en in enemies:
            if not isinstance(en, Mapping):
                continue
            eid = str(en.get("id") or "").strip()
            if not eid:
                continue

            es = en.get("external_spine") if isinstance(en.get("external_spine"), Mapping) else {}
            skel_raw = str(es.get("skeleton_file") or "").strip()
            raw_icon = en.get("icon_file") or en.get("avatar_file") or ""
            icon_raw_str = str(raw_icon or "").strip()
            is_local_owner = (not skel_raw.startswith("..")) and (not icon_raw_str.startswith(".."))

            prev = by_id.get(eid)
            if prev is not None and (prev[0] or not is_local_owner):
                continue

            st = en.get("stats") if isinstance(en.get("stats"), Mapping) else {}
            raw_level_type = en.get("level_type", 0)
            lvl_enum = ENEMY_LEVEL_ENUM.get(str(raw_level_type), "NORMAL")
            raw_motion = en.get("motion", 0)
            mot_enum = ENEMY_MOTION_ENUM.get(str(raw_motion), "WALK")
            apply_way = int(en.get("apply_way", 1) if en.get("apply_way") is not None else 1)

            max_hp = int(round(float(st.get("max_hp") or 0)))
            atk = int(round(float(st.get("atk") or 0)))
            defense = int(round(float(st.get("def") or 0)))
            magic_res = round(float(st.get("magic_resistance") or 0.0), 1)
            move_speed = round(float(st.get("move_speed") or 1.0), 3)
            base_atk_time = round(float(st.get("base_attack_time") or 1.0), 3)
            mass_level = int(st.get("mass_level") or 0)
            range_radius = round(
                float(en.get("range_radius", -1.0) if en.get("range_radius") is not None else -1.0), 2
            )
            lpr = int(en.get("life_point_reduce", 1) if en.get("life_point_reduce") is not None else 1)

            immunities = [cn for key, cn in _CUSTOM_IMMUNITY_MAP if bool(st.get(key))]
            enemy_tags = [str(t) for t in (en.get("enemy_tags") or []) if str(t or "").strip()]

            icon_abs = _resolve_custom_enemy_icon(raw_icon, mpath.parent, root_resolved)
            icon_file_rel = rel_to_repo(icon_abs, repo_resolved) if icon_abs is not None else None
            icon_url = (
                f"/api/icons/custom_enemies/{eid}{icon_abs.suffix.lower()}"
                if icon_abs is not None
                else None
            )

            record: dict[str, Any] = {
                "id": eid,
                "index": "",
                "name": str(en.get("name") or eid),
                "appellation": str(en.get("appellation") or ""),
                "description": clean_desc(en.get("description") or ""),
                "level_type": raw_level_type,
                "levelType": lvl_enum,
                "level_type_label": ENEMY_LEVEL_LABEL.get(lvl_enum, "普通"),
                "apply_way": apply_way,
                "motion": mot_enum,
                "motion_label": ENEMY_MOTION_LABEL.get(mot_enum, "地面"),
                "levels_count": 1,
                "maxHp": max_hp,
                "atk": atk,
                "def": defense,
                "magicResistance": magic_res,
                "moveSpeed": move_speed,
                "baseAttackTime": base_atk_time,
                "massLevel": mass_level,
                "rangeRadius": range_radius,
                "lifePointReduce": lpr,
                "immunities": immunities,
                "abilities": [],
                "enemy_tags": enemy_tags,
                "stats": {
                    "max_hp": max_hp,
                    "atk": atk,
                    "def": defense,
                    "magic_resistance": magic_res,
                    "move_speed": move_speed,
                    "base_attack_time": base_atk_time,
                    "mass_level": mass_level,
                },
                "icon_file": icon_file_rel,
                "icon_url": icon_url,
                "is_custom": True,
                "manifest_path": rel_manifest,
                "source_manifest_name": source_manifest_name,
            }
            by_id[eid] = (is_local_owner, record, icon_abs)

    records = [entry[1] for entry in by_id.values()]
    records.sort(key=lambda r: (str(r.get("manifest_path") or ""), str(r.get("id") or "")))
    icons = {eid: entry[2] for eid, entry in by_id.items() if entry[2] is not None}
    return records, icons


class CustomEnemyIndex:
    """mtime/size-cached index of custom enemies and their icon paths."""

    def __init__(self, custom_units_root: Path = CUSTOM_UNITS_ROOT) -> None:
        self.custom_units_root = Path(custom_units_root).resolve()
        self._lock = threading.RLock()
        self._sig: tuple[tuple[str, int, int], ...] | None = None
        self._records: list[dict[str, Any]] = []
        self._icons: dict[str, Path] = {}

    def _refresh_locked(self) -> list[dict[str, Any]]:
        sig_items: list[tuple[str, int, int]] = []
        for mp in iter_custom_manifest_paths(self.custom_units_root):
            try:
                st = mp.stat()
            except FileNotFoundError:
                continue
            sig_items.append((str(mp), int(st.st_mtime_ns), int(st.st_size)))
        sig = tuple(sig_items)
        if self._sig != sig:
            recs, icons = discover_custom_enemies(self.custom_units_root, repo_root=REPO_ROOT)
            self._records = recs
            self._icons = icons
            self._sig = sig
        return self._records

    def list_enemies(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._refresh_locked())

    def get_icon_path(self, enemy_id_raw: str) -> Path | None:
        raw = str(enemy_id_raw or "").strip()
        for ext in ALLOWED_CUSTOM_ASSET_EXTS:
            if raw.lower().endswith(ext):
                raw = raw[: -len(ext)]
                break
        eid = safe_segment(raw)
        if not eid:
            return None
        with self._lock:
            self._refresh_locked()
            p = self._icons.get(eid)
            if p is not None and p.is_file() and p.resolve().is_relative_to(self.custom_units_root):
                return p
            return None
