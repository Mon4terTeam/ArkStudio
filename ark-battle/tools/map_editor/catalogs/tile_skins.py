"""Functional tile multi-skin variants, user review queue, and scanned decor props library."""
from __future__ import annotations

from collections.abc import Mapping
import copy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import threading
import time
from typing import Any

from map_editor._paths import DATA_DIR, ensure_sys_paths, safe_segment
from map_editor.io_utils import write_json_atomic

ensure_sys_paths()

from custom_map_kit.functional_catalog import (  # noqa: E402
    COMMON_FUNCTIONAL_PACK_NAME,
    DEFAULT_THEME_PACKS_ROOT,
    rewrite_tile_rule_paths,
)

SCANNED_DECOR_THEME_ID = "_scanned_decor"
SCANNED_DECOR_LABEL = "全关扫描装饰库"
DEFAULT_SEED_USER_DECISIONS_PATH = (DATA_DIR / "skin_user_decisions.json").resolve()

_ASSET_ROLE_CN: dict[str, str] = {
    "road": "地面",
    "floor": "地板",
    "highland": "高台",
    "wall": "墙体",
    "glass": "玻璃地砖",
    "bridge": "桥梁",
    "stair": "阶梯",
    "stairs": "阶梯",
    "door": "门廊",
    "gate": "闸门",
    "pillar": "立柱",
    "light_fixture": "灯具",
    "foliage": "植被",
    "tree": "树木",
    "rock": "岩石",
    "water": "水景",
    "prop": "摆件",
    "building": "建筑",
    "fence": "栏杆",
    "crate": "箱体",
    "statue": "雕像",
}


def clean_asset_display_name(asset_id: str, role: str = "", raw_name: str = "") -> str:
    if raw_name and str(raw_name).strip():
        return str(raw_name).strip()
    role_cn = _ASSET_ROLE_CN.get(str(role or "").strip().lower(), "")
    core = re.sub(r"_[0-9a-f]{8,12}$", "", str(asset_id or "").strip(), flags=re.I)
    core = re.sub(r"^(?:s_)?(?:outworld|playground|common|scene|tile)_+", "", core, flags=re.I)
    core = core.replace("_", " ").strip() or str(asset_id)
    return f"{role_cn} · {core}" if role_cn else core


def _extract_rule_default_z_offset(rule: Any) -> float | None:
    if not isinstance(rule, Mapping):
        return None
    for k in ("mesh", "overlay_mesh"):
        m = rule.get(k)
        if isinstance(m, Mapping) and m.get("z_offset") is not None:
            return float(m["z_offset"])
    for k in ("mesh_variants", "overlay_mesh_variants"):
        arr = rule.get(k)
        if isinstance(arr, list) and arr and isinstance(arr[0], Mapping) and arr[0].get("z_offset") is not None:
            return float(arr[0]["z_offset"])
    return None


def merge_skin_shards(
    skin_variants_root: Path,
    *,
    seed_decisions_path: Path | None = None,
) -> dict[str, Any]:
    """Merge ``shard1_results.json`` + ``shard2_results.json`` into ``skins_catalog.json`` atomically.

    Also seeds ``<skin_variants_root>/user_decisions.json`` from the bundled
    ``ark-battle/data/skin_user_decisions.json`` (or explicit ``seed_decisions_path``)
    when ``user_decisions.json`` does not yet exist on disk.
    """
    root = Path(skin_variants_root).resolve()
    root.mkdir(parents=True, exist_ok=True)

    confirmed: list[dict[str, Any]] = []
    ambiguous: list[dict[str, Any]] = []
    seen_conf: set[str] = set()
    seen_amb: set[str] = set()
    seen_tile_keys: set[str] = set()
    runtime_vfx_keys: set[str] = set()
    tile_keys_scanned = 0
    stages_inspected = 0

    for shard_name in ("shard1_results.json", "shard2_results.json"):
        sp = root / shard_name
        if not sp.is_file():
            continue
        doc = json.loads(sp.read_text(encoding="utf-8"))
        if not isinstance(doc, Mapping):
            continue
        for item in doc.get("confirmed") or []:
            if not isinstance(item, Mapping):
                continue
            vid = str(item.get("variant_id") or "").strip()
            if not vid or vid in seen_conf:
                continue
            seen_conf.add(vid)
            tk = str(item.get("tile_key") or "").strip()
            if tk:
                seen_tile_keys.add(tk)
            confirmed.append(copy.deepcopy(dict(item)))
        for item in doc.get("ambiguous") or []:
            if not isinstance(item, Mapping):
                continue
            cid = str(item.get("candidate_id") or "").strip()
            if not cid or cid in seen_amb or cid in seen_conf:
                continue
            seen_amb.add(cid)
            tk = str(item.get("tile_key") or "").strip()
            if tk:
                seen_tile_keys.add(tk)
            ambiguous.append(copy.deepcopy(dict(item)))
        st = doc.get("stats") if isinstance(doc.get("stats"), Mapping) else {}
        tile_keys_scanned += int(st.get("tile_keys_scanned") or 0)
        stages_inspected += int(st.get("stages_inspected") or 0)
        for rk in st.get("runtime_vfx_only_keys") or []:
            rk_str = str(rk or "").strip()
            if rk_str:
                runtime_vfx_keys.add(rk_str)

    payload: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "confirmed": confirmed,
        "ambiguous": ambiguous,
        "stats": {
            "tile_keys_scanned": tile_keys_scanned,
            "stages_inspected": stages_inspected,
            "confirmed_count": len(confirmed),
            "ambiguous_count": len(ambiguous),
            "runtime_vfx_only_keys": sorted(runtime_vfx_keys - seen_tile_keys),
        },
    }
    write_json_atomic(root / "skins_catalog.json", payload, indent=2)

    seed_src = (
        Path(seed_decisions_path).resolve()
        if seed_decisions_path is not None
        else DEFAULT_SEED_USER_DECISIONS_PATH
    )
    decisions_dst = root / "user_decisions.json"
    if not decisions_dst.is_file() and seed_src.is_file():
        tmp = decisions_dst.with_name(f".{decisions_dst.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            shutil.copy2(seed_src, tmp)
            os.replace(tmp, decisions_dst)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise

    return payload


class TileSkinCatalog:
    """Manages confirmed/ambiguous functional tile multi-skin variants and scanned decor props."""

    def __init__(self, *, theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT) -> None:
        self.theme_packs_root = Path(theme_packs_root).resolve()
        self.skin_variants_root = (
            self.theme_packs_root / COMMON_FUNCTIONAL_PACK_NAME / "skin_variants"
        ).resolve()
        self._lock = threading.RLock()
        self._cache_sig: tuple[Any, ...] | None = None
        self._cache_data: dict[str, Any] | None = None

    def _skin_files_signature(self) -> tuple[Any, ...]:
        root = self.skin_variants_root
        files = (
            root / "skins_catalog.json",
            root / "shard1_results.json",
            root / "shard2_results.json",
            root / "user_decisions.json",
            DEFAULT_SEED_USER_DECISIONS_PATH,
        )
        sig: list[Any] = []
        for p in files:
            try:
                st = p.stat()
                sig.append((str(p), st.st_mtime_ns, st.st_size))
            except FileNotFoundError:
                sig.append((str(p), 0, 0))
        return tuple(sig)

    def _read_user_decisions_locked(self) -> dict[str, dict[str, Any]]:
        dp = self.skin_variants_root / "user_decisions.json"
        if not dp.is_file():
            dp = DEFAULT_SEED_USER_DECISIONS_PATH
            if not dp.is_file():
                return {}
        raw = json.loads(dp.read_text(encoding="utf-8"))
        if isinstance(raw, Mapping) and isinstance(raw.get("decisions"), Mapping):
            return {str(k): dict(v) for k, v in raw["decisions"].items() if isinstance(v, Mapping)}
        if isinstance(raw, Mapping):
            return {
                str(k): dict(v)
                for k, v in raw.items()
                if isinstance(v, Mapping) and v.get("action") in ("approve", "reject")
            }
        return {}

    def _write_user_decisions_locked(self, decisions: Mapping[str, Any]) -> None:
        dp = self.skin_variants_root / "user_decisions.json"
        payload = {
            "schema_version": 1,
            "updated_at": int(time.time()),
            "decisions": dict(decisions),
        }
        write_json_atomic(dp, payload, indent=2)

    @staticmethod
    def _skin_thumb_url(thumb_file: str | None, fallback_id: str) -> str:
        raw = str(thumb_file or "").strip()
        fname = Path(raw).name if raw else f"{fallback_id}.png"
        if not fname.lower().endswith(".png"):
            fname += ".png"
        return f"/api/thumbs/tile_skin/{fname}"

    def _load_state_locked(self) -> dict[str, Any]:
        sig = self._skin_files_signature()
        if self._cache_data is not None and self._cache_sig == sig:
            return self._cache_data

        root = self.skin_variants_root
        catalog_path = root / "skins_catalog.json"
        raw_confirmed: list[dict[str, Any]] = []
        raw_ambiguous: list[dict[str, Any]] = []
        runtime_vfx_keys: set[str] = set()
        merged_stats: dict[str, Any] = {
            "tile_keys_scanned": 0,
            "stages_inspected": 0,
            "confirmed_count": 0,
            "ambiguous_count": 0,
            "runtime_vfx_only_keys": [],
        }

        sources: list[Path] = []
        if catalog_path.is_file():
            sources.append(catalog_path)
        else:
            for shard_name in ("shard1_results.json", "shard2_results.json"):
                sp = root / shard_name
                if sp.is_file():
                    sources.append(sp)

        seen_conf: set[str] = set()
        seen_amb: set[str] = set()
        for src in sources:
            doc = json.loads(src.read_text(encoding="utf-8"))
            if not isinstance(doc, Mapping):
                continue
            for item in doc.get("confirmed") or []:
                if not isinstance(item, Mapping):
                    continue
                vid = str(item.get("variant_id") or "").strip()
                if not vid or vid in seen_conf:
                    continue
                seen_conf.add(vid)
                raw_confirmed.append(copy.deepcopy(dict(item)))
            for item in doc.get("ambiguous") or []:
                if not isinstance(item, Mapping):
                    continue
                cid = str(item.get("candidate_id") or "").strip()
                if not cid or cid in seen_amb:
                    continue
                seen_amb.add(cid)
                raw_ambiguous.append(copy.deepcopy(dict(item)))
            st = doc.get("stats") if isinstance(doc.get("stats"), Mapping) else {}
            merged_stats["tile_keys_scanned"] += int(st.get("tile_keys_scanned") or 0)
            merged_stats["stages_inspected"] += int(st.get("stages_inspected") or 0)
            for rk in st.get("runtime_vfx_only_keys") or []:
                if str(rk or "").strip():
                    runtime_vfx_keys.add(str(rk).strip())

        decisions = self._read_user_decisions_locked()
        raw_amb_by_id = {str(a["candidate_id"]): a for a in raw_ambiguous}

        active_confirmed: list[dict[str, Any]] = []
        active_ambiguous: list[dict[str, Any]] = []
        confirmed_by_id: dict[str, dict[str, Any]] = {}

        for c_item in raw_confirmed:
            vid = str(c_item["variant_id"])
            dec = decisions.get(vid)
            if dec and dec.get("action") == "reject":
                continue
            entry = copy.deepcopy(c_item)
            entry["thumb_url"] = self._skin_thumb_url(entry.get("thumb_file"), vid)
            entry["default_z_offset"] = _extract_rule_default_z_offset(entry.get("rule"))
            active_confirmed.append(entry)
            confirmed_by_id[vid] = entry

        for a_item in raw_ambiguous:
            cid = str(a_item["candidate_id"])
            dec = decisions.get(cid)
            action = str(dec.get("action") or "").strip().lower() if isinstance(dec, Mapping) else ""
            if action == "reject":
                continue
            if action == "approve":
                eff_tk = str(dec.get("tile_key") or a_item.get("tile_key") or "").strip()
                src_act = str(a_item.get("source_activity") or "").strip()
                src_name = str(a_item.get("source_stage_name") or "").strip()
                label = str(a_item.get("label") or "").strip() or (
                    " · ".join(p for p in (src_act, src_name) if p) or cid
                )
                vid = str(a_item.get("variant_id") or cid)
                promoted: dict[str, Any] = {
                    "variant_id": vid,
                    "candidate_id": cid,
                    "tile_key": eff_tk,
                    "label": label,
                    "source_activity": src_act,
                    "source_stage_id": str(a_item.get("source_stage_id") or ""),
                    "source_stage_code": str(a_item.get("source_stage_code") or ""),
                    "source_stage_name": src_name,
                    "source_go": str(a_item.get("source_go") or ""),
                    "kind": str(a_item.get("kind") or "mesh"),
                    "hide_base_cell": bool(a_item.get("hide_base_cell", False)),
                    "rule": copy.deepcopy(a_item.get("rule") or {}),
                    "thumb_file": a_item.get("thumb_file"),
                    "thumb_url": self._skin_thumb_url(a_item.get("thumb_file"), cid),
                    "default_z_offset": _extract_rule_default_z_offset(a_item.get("rule")),
                    "also_seen_in": list(a_item.get("also_seen_in") or []),
                    "verified_cells": copy.deepcopy(a_item.get("verified_cells") or []),
                    "user_approved": True,
                }
                if vid not in confirmed_by_id:
                    active_confirmed.append(promoted)
                    confirmed_by_id[vid] = promoted
                continue

            amb_entry = copy.deepcopy(a_item)
            amb_entry["thumb_url"] = self._skin_thumb_url(amb_entry.get("thumb_file"), cid)
            if not amb_entry.get("label"):
                src_act = str(amb_entry.get("source_activity") or "").strip()
                src_name = str(amb_entry.get("source_stage_name") or "").strip()
                amb_entry["label"] = " · ".join(p for p in (src_act, src_name) if p) or cid
            active_ambiguous.append(amb_entry)

        merged_stats["confirmed_count"] = len(active_confirmed)
        merged_stats["ambiguous_count"] = len(active_ambiguous)
        merged_stats["runtime_vfx_only_keys"] = sorted(runtime_vfx_keys)

        state = {
            "confirmed": active_confirmed,
            "confirmed_by_id": confirmed_by_id,
            "ambiguous": active_ambiguous,
            "raw_amb_by_id": raw_amb_by_id,
            "stats": merged_stats,
        }
        self._cache_sig = sig
        self._cache_data = state
        return state

    @staticmethod
    def _public_skin_variant(item: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "variant_id": str(item.get("variant_id") or ""),
            "tile_key": str(item.get("tile_key") or ""),
            "label": str(item.get("label") or ""),
            "source_activity": str(item.get("source_activity") or ""),
            "source_stage_id": str(item.get("source_stage_id") or ""),
            "source_stage_code": str(item.get("source_stage_code") or ""),
            "source_stage_name": str(item.get("source_stage_name") or ""),
            "source_go": str(item.get("source_go") or ""),
            "kind": str(item.get("kind") or "mesh"),
            "hide_base_cell": bool(item.get("hide_base_cell", False)),
            "default_z_offset": item.get("default_z_offset"),
            "thumb_file": item.get("thumb_file"),
            "thumb_url": item.get("thumb_url"),
            "also_seen_in": list(item.get("also_seen_in") or []),
            "verified_cells": copy.deepcopy(item.get("verified_cells") or []),
            "user_approved": bool(item.get("user_approved", False)),
        }

    @staticmethod
    def _public_ambiguous_skin(item: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "candidate_id": str(item.get("candidate_id") or ""),
            "tile_key": str(item.get("tile_key") or ""),
            "reason": str(item.get("reason") or ""),
            "label": str(item.get("label") or ""),
            "source_activity": str(item.get("source_activity") or ""),
            "source_stage_id": str(item.get("source_stage_id") or ""),
            "source_stage_code": str(item.get("source_stage_code") or ""),
            "source_stage_name": str(item.get("source_stage_name") or ""),
            "source_go": str(item.get("source_go") or ""),
            "size_xyz": copy.deepcopy(item.get("size_xyz")),
            "kind": str(item.get("kind") or "mesh"),
            "hide_base_cell": bool(item.get("hide_base_cell", False)),
            "thumb_file": item.get("thumb_file"),
            "thumb_url": item.get("thumb_url"),
            "verified_cells": copy.deepcopy(item.get("verified_cells") or []),
        }

    def invalidate(self) -> None:
        with self._lock:
            self._cache_sig = None
            self._cache_data = None

    def get_tile_skins(self, tile_key: str | None = None) -> dict[str, Any]:
        """Return confirmed multi-skin variants + pending ambiguous items."""
        with self._lock:
            st = self._load_state_locked()
            tk = str(tile_key or "").strip() or None
            all_conf = st["confirmed"]
            all_amb = st["ambiguous"]

            counts_by_tk: dict[str, int] = {}
            for v in all_conf:
                vtk = str(v.get("tile_key") or "")
                counts_by_tk[vtk] = counts_by_tk.get(vtk, 0) + 1

            amb_counts_by_tk: dict[str, int] = {}
            for a in all_amb:
                atk = str(a.get("tile_key") or "")
                amb_counts_by_tk[atk] = amb_counts_by_tk.get(atk, 0) + 1

            filtered_conf = [
                self._public_skin_variant(v)
                for v in all_conf
                if tk is None or str(v.get("tile_key") or "") == tk
            ]
            filtered_amb = [
                self._public_ambiguous_skin(a)
                for a in all_amb
                if tk is None or str(a.get("tile_key") or "") == tk
            ]
            return {
                "tile_key": tk,
                "confirmed": filtered_conf,
                "ambiguous": filtered_amb,
                "ambiguous_count": len(filtered_amb),
                "total_ambiguous": len(all_amb),
                "counts_by_tile_key": counts_by_tk,
                "ambiguous_counts_by_tile_key": amb_counts_by_tk,
                "runtime_vfx_only_keys": list(st["stats"].get("runtime_vfx_only_keys") or []),
                "stats": copy.deepcopy(st["stats"]),
            }

    def get_ambiguous_tile_skins(
        self,
        tile_key: str | None = None,
        *,
        include_decided: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            st = self._load_state_locked()
            tk = str(tile_key or "").strip() or None
            if not include_decided:
                all_amb = st["ambiguous"]
                amb_counts_by_tk: dict[str, int] = {}
                for a in all_amb:
                    atk = str(a.get("tile_key") or "")
                    amb_counts_by_tk[atk] = amb_counts_by_tk.get(atk, 0) + 1
                filtered_amb = [
                    self._public_ambiguous_skin(a)
                    for a in all_amb
                    if tk is None or str(a.get("tile_key") or "") == tk
                ]
                return {
                    "tile_key": tk,
                    "ambiguous": filtered_amb,
                    "total": len(filtered_amb),
                    "total_all": len(all_amb),
                    "counts_by_tile_key": amb_counts_by_tk,
                }

            decisions = self._read_user_decisions_locked()
            all_items: list[dict[str, Any]] = []
            counts_by_status = {"pending": 0, "approved": 0, "rejected": 0}
            counts_by_tk: dict[str, int] = {}
            for cid, raw in st["raw_amb_by_id"].items():
                dec = decisions.get(cid) if isinstance(decisions.get(cid), Mapping) else {}
                act = str(dec.get("action") or "").strip().lower()
                status = "approved" if act == "approve" else "rejected" if act == "reject" else "pending"
                counts_by_status[status] += 1
                eff_tk = str(dec.get("tile_key") or raw.get("tile_key") or "")
                counts_by_tk[eff_tk] = counts_by_tk.get(eff_tk, 0) + 1
                if tk is not None and eff_tk != tk:
                    continue
                pub = self._public_ambiguous_skin(raw)
                pub["thumb_url"] = self._skin_thumb_url(raw.get("thumb_file"), cid)
                pub["tile_key"] = eff_tk
                pub["original_tile_key"] = str(raw.get("tile_key") or "")
                pub["review_status"] = status
                if not pub.get("label"):
                    src_act = str(pub.get("source_activity") or "").strip()
                    src_name = str(pub.get("source_stage_name") or "").strip()
                    pub["label"] = " · ".join(p for p in (src_act, src_name) if p) or cid
                all_items.append(pub)
            return {
                "tile_key": tk,
                "ambiguous": all_items,
                "total": len(all_items),
                "total_all": len(st["raw_amb_by_id"]),
                "counts_by_tile_key": counts_by_tk,
                "counts_by_status": counts_by_status,
            }

    def review_ambiguous_skin(
        self,
        candidate_id: str,
        action: str,
        tile_key: str | None = None,
    ) -> dict[str, Any]:
        cid = str(candidate_id or "").strip()
        act = str(action or "").strip().lower()
        if not cid:
            raise ValueError("candidate_id is required")
        if act not in ("approve", "reject", "reset"):
            raise ValueError(f"Unsupported review action: {action!r} (expected 'approve', 'reject', or 'reset')")

        with self._lock:
            st = self._load_state_locked()
            decisions = self._read_user_decisions_locked()
            raw_cand = st["raw_amb_by_id"].get(cid)
            if act in ("approve", "reject") and raw_cand is None and cid not in st["confirmed_by_id"]:
                raise FileNotFoundError(f"Skin candidate not found: {cid!r}")

            eff_tk = str(tile_key or (raw_cand.get("tile_key") if raw_cand else "") or "").strip() or None
            if act == "reset":
                decisions.pop(cid, None)
            else:
                entry: dict[str, Any] = {"action": act, "updated_at": int(time.time())}
                if eff_tk:
                    entry["tile_key"] = eff_tk
                decisions[cid] = entry

            self._write_user_decisions_locked(decisions)
            self._cache_sig = None
            self._cache_data = None
            refreshed = self.get_tile_skins(tile_key=tile_key)
            promoted = next((v for v in refreshed["confirmed"] if v["variant_id"] == cid), None)
            return {
                "ok": True,
                "candidate_id": cid,
                "action": act,
                "tile_key": eff_tk,
                "variant": promoted,
                "confirmed": refreshed["confirmed"],
                "ambiguous": refreshed["ambiguous"],
                "total_ambiguous": refreshed["total_ambiguous"],
            }

    def get_tile_skin_thumb_path(self, filename: str) -> Path | None:
        clean_raw = str(filename or "").strip().removeprefix("thumbs/")
        seg = safe_segment(clean_raw)
        if not seg:
            return None
        thumbs_dir = (self.skin_variants_root / "thumbs").resolve()
        target = (thumbs_dir / f"{seg}.png").resolve()
        if not target.is_relative_to(thumbs_dir):
            return None
        return target if (target.is_file() and target.stat().st_size > 0) else None

    def get_scanned_decor_thumb_path(self, prop_id_raw: str) -> Path | None:
        pid = safe_segment(prop_id_raw)
        if not pid:
            return None
        with self._lock:
            st = self._load_state_locked()
            raw = st["raw_amb_by_id"].get(pid)
        tf = raw.get("thumb_file") if isinstance(raw, Mapping) else None
        return self.get_tile_skin_thumb_path(str(tf or pid))

    def resolve_tile_skin_rule(self, variant_id: str) -> dict[str, Any]:
        vid = str(variant_id or "").strip()
        if not vid:
            raise ValueError("variant_id is required")
        with self._lock:
            st = self._load_state_locked()
            item = st["confirmed_by_id"].get(vid) or st["raw_amb_by_id"].get(vid)
            if item is None:
                raise FileNotFoundError(f"Tile skin variant not found: {vid!r}")
            raw_rule = item.get("rule") if isinstance(item.get("rule"), Mapping) else {}
            abs_rule = rewrite_tile_rule_paths(raw_rule, self.skin_variants_root, keep_relative=False)
            return {
                "variant_id": vid,
                "tile_key": str(item.get("tile_key") or ""),
                "label": str(item.get("label") or vid),
                "kind": str(item.get("kind") or "mesh"),
                "hide_base_cell": bool(item.get("hide_base_cell", False)),
                "rule": abs_rule,
            }

    def get_scanned_decor_props(self) -> list[dict[str, Any]]:
        with self._lock:
            st = self._load_state_locked()
            decisions = self._read_user_decisions_locked()
            out: list[dict[str, Any]] = []
            for cid, raw in st["raw_amb_by_id"].items():
                dec = decisions.get(cid) if isinstance(decisions.get(cid), Mapping) else {}
                act = str(dec.get("action") or "").strip().lower()
                if act == "approve":
                    continue
                status = "rejected" if act == "reject" else "pending"
                src_act = str(raw.get("source_activity") or "").strip()
                src_code = str(raw.get("source_stage_code") or "").strip()
                src_name = str(raw.get("source_stage_name") or "").strip()
                src_go = str(raw.get("source_go") or "").strip()
                go_clean = clean_asset_display_name(src_go) if src_go else ""
                base_label = (
                    str(raw.get("label") or "").strip()
                    or " · ".join(p for p in (src_act, src_name) if p)
                    or src_code
                    or cid
                )
                display_name = f"{src_name or src_act or base_label}"
                if go_clean and go_clean.lower() not in display_name.lower():
                    display_name = f"{display_name} · {go_clean}"
                sz_raw = raw.get("size_xyz")
                size_val = (
                    [round(float(x), 3) for x in sz_raw[:3]]
                    if isinstance(sz_raw, (list, tuple)) and len(sz_raw) >= 3
                    else None
                )
                out.append(
                    {
                        "prop_id": cid,
                        "theme_id": SCANNED_DECOR_THEME_ID,
                        "name": display_name,
                        "role": "decor" if status == "rejected" else "uncertain",
                        "review_status": status,
                        "source_activity": src_act,
                        "source_stage_code": src_code,
                        "source_stage_name": src_name,
                        "source_go": src_go,
                        "size": size_val,
                        "thumb_url": f"/api/thumbs/prop/{SCANNED_DECOR_THEME_ID}/{cid}.png",
                    }
                )
            out.sort(
                key=lambda x: (
                    0 if x["review_status"] == "rejected" else 1,
                    x["source_activity"],
                    x["source_stage_code"],
                    x["source_stage_name"],
                    x["prop_id"],
                )
            )
            return out

    def resolve_scanned_decor_prop(self, prop_id: str) -> dict[str, Any]:
        pid = str(prop_id or "").strip()
        if not pid:
            raise ValueError("prop_id is required")
        with self._lock:
            st = self._load_state_locked()
            raw = st["raw_amb_by_id"].get(pid)
            if raw is None:
                raise FileNotFoundError(f"Scanned decor prop not found: {pid!r}")
            raw_rule = raw.get("rule") if isinstance(raw.get("rule"), Mapping) else {}
            abs_rule = rewrite_tile_rule_paths(raw_rule, self.skin_variants_root, keep_relative=False)

        mspec: Mapping[str, Any] | None = None
        for k in ("mesh", "overlay_mesh"):
            if isinstance(abs_rule.get(k), Mapping) and abs_rule[k].get("mesh_path"):
                mspec = abs_rule[k]
                break
        if mspec is None:
            for k in ("mesh_variants", "overlay_mesh_variants"):
                arr = abs_rule.get(k)
                if isinstance(arr, list) and arr and isinstance(arr[0], Mapping) and arr[0].get("mesh_path"):
                    mspec = arr[0]
                    break
        if mspec is None:
            raise FileNotFoundError(f"Scanned decor prop has no mesh_path: {pid!r}")

        mat = copy.deepcopy(dict(mspec.get("material") or {}))
        blend_mode = str(mat.get("blend_mode") or "").strip().lower()
        cast_shadows = bool(mspec.get("cast_shadows", blend_mode not in ("transparent", "fade")))
        return {
            "prop_id": pid,
            "name": str(raw.get("label") or raw.get("source_go") or pid),
            "mesh_path": str(mspec["mesh_path"]),
            "material": mat,
            "default_z_offset": float(mspec["z_offset"]) if mspec.get("z_offset") is not None else 0.0,
            "cast_shadows": cast_shadows,
            "hide_base_cell": bool(abs_rule.get("hide_base_cell", raw.get("hide_base_cell", False))),
            "size": copy.deepcopy(raw.get("size_xyz")),
        }
