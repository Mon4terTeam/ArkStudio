#!/usr/bin/env python3
"""Multi-Skin Functional Tile Scanner — Part 2 (37 Runes, Buffs, Foliage, Fences & Thematic Tiles).

Coordinate-grounded forensic scanner discovering authentic multi-activity visual skins
for 37 functional `tile_key`s across all official PC 2.8.01 Arknights client bundles:
  - Scans ALL live FlatBuffer LevelData assets in `resources.sqlite` (+ historical `act52side_08`
    for `tile_alchemy_road`/`tile_alchemy_wall`), grouping by `(tile_key, series/activity)` and
    inspecting representative official `.unity` scene `.ab` bundles.
  - Compares meshes on `tileKey == tk` cells directly against plain `tile_road`/`tile_wall`/
    `tile_floor`/`tile_forbidden` cells of the SAME stage so plain base floors are NEVER
    emitted as fake functional skins (recording purely runtime-VFX keys in
    `stats.runtime_vfx_only_keys`).
  - Strictly isolates uncertain/oversized/low-coverage/multi-overlap candidates into
    `ambiguous` with clear Chinese `reason` + 128x128 top-down thumbnails (ZERO forced guessing!).
  - Computes exact `SpawnTilePad` (`map_assets.cpp:1739-1752`) Z-offsets from actual measured
    cell surface elevation and mesh world bounds (`-Z` is UP).
  - Writes atomic content-hashed assets into `skin_variants/assets/`, 128x128 RGBA thumbs into
    `skin_variants/thumbs/`, and canonical results into `skin_variants/shard2_results.json`.

Usage:
  ark-battle/.venv/bin/python ark-battle/tools/custom_map_kit/scripts/scan_functional_skins_p2.py
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
import gc
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from typing import Any

import UnityPy
from UnityPy.export.MeshExporter import MeshHandler

TOOLS_DIR = Path(__file__).resolve().parents[2]
ARK_BATTLE_ROOT = TOOLS_DIR.parent
REPO_ROOT = ARK_BATTLE_ROOT.parent
for p in (str(TOOLS_DIR), str(ARK_BATTLE_ROOT / "src")):
    if p not in sys.path:
        sys.path.insert(0, p)

import export_map_assets as ema  # noqa: E402
from arkstudio.core.layout import ResourceLayout  # noqa: E402
from arkstudio.core.runtime_paths import (  # noqa: E402
    CODEC_SOURCE,
    PYTHON_TOOLS,
    default_client_ab_root,
    resolve_client_data_file,
    state_root,
)
from arkstudio.materials.catalog.store import CatalogReader, TableReader  # noqa: E402
from arkstudio.materials.context import client_source, material_directory  # noqa: E402
from arkstudio.materials.formats.index_reader import Materials, ObjectReader, ResourceIndex  # noqa: E402
from map_editor import arkm_thumb_renderer as atr  # noqa: E402
from map_editor.catalogs.tile_skins import merge_skin_shards  # noqa: E402,F401
from theme_adapters.light_extractor import _ensure_lz4ak_decoder, find_stage_scene_ab  # noqa: E402
from theme_adapters.official_theme_registry import OFFICIAL_THEMES  # noqa: E402
from theme_adapters import scene_importer as _si_mod  # noqa: E402
from theme_adapters.scene_importer import (  # noqa: E402
    _SceneMaterialLibrary,
    _mat3_inv_transpose,
    _mat3_vec_norm,
    _mat4_det3,
    _mat4_mul,
    _mat4_point,
    _mesh_content_hash,
    _sanitize_stem,
    _trs_mat4,
    force_opaque_rgba,
)

_SKIP_DEP_SUBSTRS: tuple[str, ...] = (
    "audio/",
    "uishader",
    "lipsync",
    "spine",
    "chararts",
    "anon/",
    "arts/ui/",
    "lightingdata.ab",
)

TARGET_TILE_KEYS: list[str] = [
    "tile_healing",
    "tile_defup",
    "tile_defbreak",
    "tile_bigforce",
    "tile_gazebo",
    "tile_speedup",
    "tile_infection",
    "tile_volcano",
    "tile_volspread",
    "tile_corrosion",
    "tile_corrosion_2",
    "tile_smog",
    "tile_grass",
    "tile_reed",
    "tile_reedf",
    "tile_reedw",
    "tile_fence",
    "tile_fence_bound",
    "tile_magic_circle",
    "tile_magic_circle_h",
    "tile_sleep_road",
    "tile_sleep_wall",
    "tile_yinyang_road",
    "tile_yinyang_wall",
    "tile_yinyang_switch",
    "tile_alchemy_road",
    "tile_alchemy_wall",
    "tile_cnvfuse",
    "tile_cnvfuse_fbd",
    "tile_steam",
    "tile_trench",
    "tile_creep",
    "tile_creepf",
    "tile_flower",
    "tile_flowerf",
    "tile_rcm_crate",
    "tile_rcm_operator",
]
TARGET_SET = set(TARGET_TILE_KEYS)
PLAIN_BASE_KEYS = frozenset({"tile_road", "tile_floor", "tile_wall", "tile_forbidden"})
DEFAULT_WORKERS = min(8, max(2, os.cpu_count() or 4))

# Process-local worker state (initialized once per ProcessPoolExecutor worker for Windows `spawn` safety)
_P2_WORKER_STATE: dict[str, Any] = {}
_P2_WORKER_STAGE_COUNT: int = 0

# Keys whose official visuals are square icon/rune/hazard decals (`overlay_mesh`, cutout/transparent)
DECAL_ICON_KEYS = frozenset({
    "tile_healing",
    "tile_defup",
    "tile_defbreak",
    "tile_bigforce",
    "tile_gazebo",
    "tile_infection",
    "tile_corrosion",
    "tile_corrosion_2",
    "tile_yinyang_road",
    "tile_yinyang_wall",
})

FENCE_TILE_KEYS = frozenset({"tile_fence", "tile_fence_bound"})

# Keys whose official in-game visuals are primarily Unity runtime Tile._effect particles/materials;
# any non-plain mesh without an explicit mechanic-specific GO name is isolated into `ambiguous`!
RUNTIME_VFX_BIASED_KEYS = frozenset({
    "tile_smog",
    "tile_steam",
    "tile_creep",
    "tile_creepf",
    "tile_flower",
    "tile_flowerf",
    "tile_magic_circle",
    "tile_magic_circle_h",
    "tile_sleep_road",
    "tile_sleep_wall",
    "tile_yinyang_switch",
    "tile_cnvfuse",
    "tile_cnvfuse_fbd",
    "tile_rcm_crate",
    "tile_rcm_operator",
})

# Clean Chinese fallback names for series not directly keyed in activity_table.BasicInfo
SERIES_CN_FALLBACK: dict[str, str] = {
    "a001": "骑兵与猎人",
    "act3d0": "火蓝之心",
    "act5d0": "喧闹法则",
    "act9d0": "生于黑夜",
    "act11d0": "沃伦姆德的薄暮",
    "act12d0": "密林悍将归来",
    "act13d5": "玛莉娅·临光",
    "act15d0": "孤岛风云",
    "act16d5": "画中人",
    "act18d0": "遗尘漫步",
    "act18d3": "覆潮之下",
    "act1museum": "罗德岛陈列馆",
    "act3autochess": "卫戍协议：盟约",
    "act52side": "昨日海",
    "ro1": "傀影与猩红孤钻",
    "ro2": "水月与深蓝之树",
    "ro3": "探索者的银凇止境",
    "ro4": "萨卡兹的无终奇语",
    "ro5": "岁的界园志异",
    "ro6": "境中人",
    "sandbox_1": "生息演算·沙洲遗闻",
    "legion": "保全派驻",
    "campaign": "剿灭作战",
    "crisis_v2": "危机合约",
    "memory": "悖论模拟",
    "rune": "危机合约旧约",
    "promote": "资源保障",
    "weekly": "物资筹备",
    "training": "战术演习",
    "main_00": "序章 黑暗时代·上",
    "main_01": "第一章 黑暗时代·下",
    "main_02": "第二章 异卵同生",
    "main_03": "第三章 二次呼吸",
    "main_04": "第四章 急性衰竭",
    "main_05": "第五章 靶向药物",
    "main_06": "第六章 局部坏死",
    "main_07": "第七章 苦难摇篮",
    "main_08": "第八章 怒号光明",
    "main_09": "第九章 风暴瞭望",
    "main_10": "第十章 破碎日冕",
    "main_11": "第十一章 淬火尘霾",
    "main_12": "第十二章 惊霆无声",
    "main_13": "第十三章 恶兆湍流",
    "main_14": "第十四章 慈悲灯塔",
    "main_15": "第十五章 离解复合",
    "main_16": "第十六章 拆解",
    "main_17": "第十七章 终曲",
}

# Known canonical baseline stages from `_common_functional` to guarantee inclusion
CANONICAL_SEED_STAGES: dict[str, list[str]] = {
    "tile_healing": ["main_02-10"],
    "tile_defup": ["main_03-08"],
    "tile_defbreak": ["act13side_09"],
    "tile_bigforce": ["act13d5_ex04"],
    "tile_gazebo": ["main_02-08"],
    "tile_speedup": ["act3autochess_m12_sub_01"],
    "tile_volcano": ["main_04-06"],
    "tile_volspread": ["a003_08"],
    "tile_grass": ["act12d0_ex04"],
    "tile_reed": ["act22side_01"],
    "tile_reedf": ["act22side_01"],
    "tile_reedw": ["act22side_01"],
    "tile_fence": ["act16side_02"],
    "tile_fence_bound": ["act40side_09"],
    "tile_magic_circle": ["act18side_ex07"],
    "tile_magic_circle_h": ["act18side_05"],
    "tile_trench": ["act55side_04"],
    "tile_sleep_road": ["act42side_09"],
    "tile_sleep_wall": ["act42side_09"],
    "tile_yinyang_road": ["act16d5_05"],
    "tile_yinyang_wall": ["act16d5_05"],
    "tile_yinyang_switch": ["act16d5_05"],
    "tile_cnvfuse": ["act38side_06"],
    "tile_cnvfuse_fbd": ["act38side_06"],
}


def _replace_atomic(tmp: Path, dest: Path, *, content_hashed: bool = False) -> None:
    """Cross-platform atomic replace with brief retry for transient Windows file locks."""
    last_err: OSError | None = None
    for attempt in range(4):
        try:
            os.replace(tmp, dest)
            return
        except PermissionError as exc:
            last_err = exc
            if content_hashed and dest.is_file():
                try:
                    if dest.stat().st_size == tmp.stat().st_size:
                        tmp.unlink(missing_ok=True)
                        return
                except OSError:
                    pass
            time.sleep(0.05 * (attempt + 1))
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
    tmp.unlink(missing_ok=True)
    if last_err is not None:
        raise last_err


def _atomic_write_bytes(path: Path, data: bytes, *, content_hashed: bool = True) -> None:
    if content_hashed:
        try:
            if path.is_file() and path.stat().st_size == len(data):
                return
        except OSError:
            pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.p2.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    _replace_atomic(tmp, path, content_hashed=content_hashed)


def _atomic_save_png(im: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.p2.{os.getpid()}.tmp")
    im.save(tmp, format="PNG", compress_level=1)
    _replace_atomic(tmp, path, content_hashed=False)


def _load_client_json(name: str) -> dict[str, Any]:
    p = resolve_client_data_file(name)
    if p is not None and p.is_file():
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(doc, dict):
                return doc
        except Exception:
            pass
    return {}


def _get_field(mapping: Mapping[str, Any], *keys: str) -> Any:
    for k in keys:
        val = mapping.get(k)
        if val is not None:
            return val
    return None


def _clean_activity_title(name: str) -> str:
    s = str(name or "").strip()
    s = re.sub(r"[·•・]\s*复刻$", "", s).strip()
    s = re.sub(r"\s*复刻$", "", s).strip()
    return s


def _find_excel_asset_name(db_path: Path, prefix: str) -> str | None:
    pat = re.compile(rf"^gamedata/excel/{re.escape(prefix)}[0-9a-f]{{6}}$")
    con = sqlite3.connect(str(db_path))
    try:
        rows = con.execute(
            "SELECT logical_name FROM assets WHERE logical_name LIKE ?",
            (f"gamedata/excel/{prefix}%",),
        ).fetchall()
    finally:
        con.close()
    for (lname,) in rows:
        if pat.match(str(lname)):
            return str(lname)
    return str(rows[0][0]) if rows else None


def _base_go_stem(name: str) -> str:
    """Strip Unity clone suffixes like ` (12)` for plain-tile stem comparison."""
    s = re.sub(r"\s*\(\d+\)\s*$", "", str(name or "").strip())
    return _sanitize_stem(s, max_len=48).lower()


def _go_family(name: str) -> str:
    """Collapse numbered scene siblings (`S_playground_trench_45` / `S_Outworld_reeds173`) to their family."""
    s = re.sub(r"\s*\(\d+\)\s*$", "", str(name or "").strip())
    s = re.sub(r"[_-]?\d+$", "", s)
    s = re.sub(r"[_-]?\d+$", "", s)
    return _sanitize_stem(s, max_len=40).lower()


FOLIAGE_TILE_KEYS = frozenset({"tile_grass", "tile_reed", "tile_reedf", "tile_reedw"})


def _is_foliage_go_name(go_name: str) -> bool:
    low = go_name.lower()
    return any(
        w in low
        for w in ("grass", "reed", "bush", "plant", "shrub", "leaf", "weed", "fern", "moss", "bamboo", "flower", "vine", "herb")
    )


class _AtomicSceneMaterialLibrary(_SceneMaterialLibrary):
    """Subclass of `_SceneMaterialLibrary` writing content-hashed PNGs atomically into
    shared `skin_variants/assets/<stem>_<sha10>.png` (exact same naming as Part 1 so zero
    textures are duplicated across shards and parallel shard runs stay race-free!)."""

    def _export_texture(self, pid: int, mode: str) -> str | None:
        if pid == 0 or pid not in self.tex_obj_by_pid:
            return None
        cache_key = f"{pid}:{mode}"
        if cache_key in self.exported_tex_cache:
            return self.exported_tex_cache[cache_key]

        _, obj = self.tex_obj_by_pid[pid]
        try:
            tex = obj.read()
            tname = getattr(tex, "m_Name", "") or f"tex_{abs(pid)}"
            img = tex.image
            if img is None:
                self.exported_tex_cache[cache_key] = None
                return None
        except Exception:
            self.exported_tex_cache[cache_key] = None
            return None

        safe_name = re.sub(r"[^a-zA-Z0-9_]+", "_", tname).strip("_") or f"tex_{abs(pid)}"
        if mode == "normal":
            out_img = ema._decode_normal_map_to_canonical_rgb(img)
            raw_stem = f"{safe_name}_N"
        elif mode == "opaque":
            out_img = force_opaque_rgba(img)
            raw_stem = f"{safe_name}_opaque"
        elif mode == "alpha":
            out_img = img.convert("RGBA")
            raw_stem = f"{safe_name}_alpha"
        elif mode == "metallic":
            out_img = img.convert("RGBA")
            raw_stem = f"{safe_name}_M"
        elif mode == "emission":
            rgb = img.convert("RGB")
            extrema = rgb.getextrema()
            if max(hi for (_, hi) in extrema) <= 4:
                self.exported_tex_cache[cache_key] = None
                return None
            out_img = rgb
            raw_stem = f"{safe_name}_E"
        else:
            out_img = img.convert("RGBA")
            raw_stem = safe_name

        buf = io.BytesIO()
        out_img.save(buf, format="PNG", compress_level=1)
        raw_bytes = buf.getvalue()
        sha = hashlib.sha1(raw_bytes).hexdigest()[:10]
        stem = _sanitize_stem(raw_stem, max_len=36)
        fname = f"{stem}_{sha}.png"
        dst = self.out_tex_dir / fname
        _atomic_write_bytes(dst, raw_bytes, content_hashed=True)
        rel = f"assets/{fname}"
        self.exported_tex_cache[cache_key] = rel
        return rel


def _series_from_level_path(lp: str) -> str:
    parts = lp.replace("\\", "/").lower().split("/")
    if len(parts) < 4:
        return "other"
    if parts[2] == "activities":
        return parts[3]
    if parts[2] == "obt":
        sub = parts[3]
        if sub in ("main", "hard"):
            m = re.search(r"(?:main|hard)_(\d+)", parts[-1])
            return f"main_{m.group(1)}" if m else "main"
        if sub in ("roguelike", "sandbox") and len(parts) >= 5:
            return parts[4]
        if sub == "crisis":
            return "crisis_v2" if (len(parts) >= 5 and parts[4] == "v2") else "rune"
        return sub
    return parts[2]


class ChineseNameResolver:
    """Resolve official Chinese activity/stage labels with ZERO bare `actXXside` IDs.

    Works cleanly even when optional client_data JSON tables (`activity_table.json`,
    `zone_table.json`, `handbook_info_table.json`, `stage_table.json`) are not extracted locally.
    """

    def __init__(self) -> None:
        self.act_names: dict[str, str] = dict(SERIES_CN_FALLBACK)
        self.level_to_stage: dict[str, tuple[str, str, str, str]] = {}
        self.stage_to_meta: dict[str, tuple[str, str, str]] = {}
        self.stage_id_to_level_path: dict[str, str] = {}
        self._zone_names: dict[str, str] = {}

        # Load OFFICIAL_THEMES Chinese activity names (always available offline!)
        for _, info in OFFICIAL_THEMES.items():
            sid = str(info.get("series_id") or "").lower()
            aname = _clean_activity_title(str(info.get("activity_name") or ""))
            if sid and aname and not re.match(r"^[a-z0-9_]+$", aname):
                self.act_names[sid] = aname

        # Optional activity_table.json BasicInfo
        at = _load_client_json("activity_table.json")
        act_basic = _get_field(at, "BasicInfo", "basicInfo") or {}
        if isinstance(act_basic, Mapping):
            for aid, info in act_basic.items():
                if not isinstance(info, Mapping):
                    continue
                nm = _clean_activity_title(str(_get_field(info, "Name", "name") or ""))
                if aid and nm:
                    aid_l = str(aid).lower()
                    self.act_names[aid_l] = nm
                    if aid_l.endswith("sre"):
                        self.act_names.setdefault(aid_l[:-3] + "side", nm)
                    if aid_l.endswith("re"):
                        self.act_names.setdefault(aid_l[:-2], nm)

        # Optional zone_table.json for main/activity zone names
        zt = _load_client_json("zone_table.json")
        zones = _get_field(zt, "Zones", "zones") or {}
        if isinstance(zones, Mapping):
            for zid, info in zones.items():
                if not isinstance(info, Mapping):
                    continue
                nm = str(
                    _get_field(info, "ZoneNameSecond", "zoneNameSecond")
                    or _get_field(info, "ZoneNameFirst", "zoneNameFirst")
                    or ""
                ).strip()
                if zid and nm:
                    self._zone_names[str(zid)] = nm

        # Optional stage_table.json Stages (supports both PascalCase & camelCase)
        st = _load_client_json("stage_table.json")
        stages = _get_field(st, "Stages", "stages") or {}
        if isinstance(stages, Mapping):
            self._ingest_stage_table(stages)

        # Optional handbook_info_table.json HandbookStageData (Paradox Simulation names)
        hb = _load_client_json("handbook_info_table.json")
        hb_stages = _get_field(hb, "HandbookStageData", "handbookStageData") or {}
        if isinstance(hb_stages, Mapping):
            for _, info in hb_stages.items():
                if not isinstance(info, Mapping):
                    continue
                sid = str(_get_field(info, "StageId", "stageId") or "").strip()
                lid = str(_get_field(info, "LevelId", "levelId") or "").replace("\\", "/").lower().strip()
                code = str(_get_field(info, "Code", "code") or "").strip()
                name = str(_get_field(info, "Name", "name") or "").strip()
                if sid and name:
                    self.stage_to_meta.setdefault(sid, (code, name, "悖论模拟"))
                if lid and name:
                    norm_lid = lid if lid.startswith("gamedata/levels/") else f"gamedata/levels/{lid}"
                    stem = norm_lid.split("/")[-1]
                    self.level_to_stage.setdefault(norm_lid, (sid or stem, code, name, "悖论模拟"))
                    if sid:
                        self.stage_id_to_level_path.setdefault(sid.lower(), norm_lid)

    def _ingest_stage_table(self, stages: Mapping[str, Any]) -> None:
        for sid, info in stages.items():
            if not isinstance(info, Mapping):
                continue
            lid = str(_get_field(info, "LevelId", "levelId") or "").replace("\\", "/").lower().strip()
            code = str(_get_field(info, "Code", "code") or "").strip()
            name = str(_get_field(info, "Name", "name") or "").strip()
            zid = str(_get_field(info, "ZoneId", "zoneId") or "").strip()
            zname = self._zone_names.get(zid, "")
            sid_s = str(sid)
            self.stage_to_meta[sid_s] = (code, name, zname)
            if lid:
                norm_lid = lid if lid.startswith("gamedata/levels/") else f"gamedata/levels/{lid}"
                self.stage_id_to_level_path.setdefault(sid_s.lower(), norm_lid)
                # Prefer normal stages over hard/six_star duplicates
                if norm_lid not in self.level_to_stage or not sid_s.endswith("#f#"):
                    self.level_to_stage[norm_lid] = (sid_s, code, name, zname)

    def load_sqlite_tables(
        self,
        reader: CatalogReader,
        index: ResourceIndex,
        objects: ObjectReader,
        db_path: Path,
    ) -> None:
        """Load Roguelike stage names (ro1..ro6) + fallback stage_table directly from resources.sqlite."""
        if not self.level_to_stage:
            try:
                st_name = _find_excel_asset_name(db_path, "stage_table")
                if st_name:
                    raw_st = objects.text(index.asset(st_name))
                    parser = TableReader(memoryview(raw_st)[128:], reader.schema)
                    try:
                        doc = parser.object(parser.indirect(0), "Torappu.StageTable", "stage_table", {"stages"})
                    finally:
                        parser.close()
                    stages = doc.get("stages") or {}
                    if isinstance(stages, Mapping):
                        self._ingest_stage_table(stages)
            except Exception as e:
                print(f"[p2] warn: stage_table decode from resources.sqlite skipped: {e}", flush=True)

        try:
            rl_name = _find_excel_asset_name(db_path, "roguelike_topic_table")
            if rl_name:
                raw = objects.text(index.asset(rl_name))
                parser = TableReader(memoryview(raw)[128:], reader.schema)
                try:
                    doc = parser.object(
                        parser.indirect(0),
                        "Torappu.RoguelikeTopicTable",
                        "roguelike_topic",
                        {"topics", "details"},
                    )
                finally:
                    parser.close()
                for tkey, tv in (doc.get("topics") or {}).items():
                    m = re.match(r"rogue_(\d+)", str(tkey))
                    if m and isinstance(tv, Mapping) and tv.get("name"):
                        self.act_names[f"ro{m.group(1)}"] = str(tv["name"]).strip()
                for tkey, tv in (doc.get("details") or {}).items():
                    m = re.match(r"rogue_(\d+)", str(tkey))
                    ser = f"ro{m.group(1)}" if m else str(tkey)
                    t_cn = self.act_names.get(ser, "集成战略")
                    if not isinstance(tv, Mapping):
                        continue
                    for sid, sv in (tv.get("stages") or {}).items():
                        if not isinstance(sv, Mapping):
                            continue
                        lid = str(sv.get("levelId") or "").replace("\\", "/").lower().strip()
                        name = str(sv.get("name") or "").strip()
                        code = str(sv.get("code") or "").strip()
                        if sid and name:
                            self.stage_to_meta.setdefault(str(sid), (code, name, t_cn))
                        if lid and name:
                            norm_lid = lid if lid.startswith("gamedata/levels/") else f"gamedata/levels/{lid}"
                            self.level_to_stage.setdefault(norm_lid, (str(sid), code, name, t_cn))
                            if sid:
                                self.stage_id_to_level_path.setdefault(str(sid).lower(), norm_lid)
        except Exception as e:
            print(f"[p2] warn: roguelike stage names load skipped: {e}", flush=True)

    def resolve(self, series: str, level_path: str, stage_id_hint: str = "") -> tuple[str, str, str, str]:
        """Returns (source_activity_cn, source_stage_id, source_stage_code, source_stage_name)."""
        lp = level_path.replace("\\", "/").lower().strip()
        sid, code, sname, zname = "", "", "", ""
        if lp in self.level_to_stage:
            sid, code, sname, zname = self.level_to_stage[lp]
        elif stage_id_hint and stage_id_hint in self.stage_to_meta:
            sid = stage_id_hint
            code, sname, zname = self.stage_to_meta[stage_id_hint]
        else:
            stem = lp.split("/")[-1].removeprefix("level_")
            sid = stage_id_hint or stem
            code = stem.upper()

        ser_l = series.lower()
        act = self.act_names.get(ser_l) or zname or ""
        if not act:
            # Strip _ex / _s suffixes if any
            base_ser = re.sub(r"(_ex|_s|_hard)$", "", ser_l)
            act = self.act_names.get(base_ser, "")
        if not act:
            if ser_l.startswith(("main_", "hard_")):
                act = f"主线第{ser_l.split('_')[1]}章"
            elif ser_l.startswith("ro"):
                act = f"集成战略·{ser_l.upper()}"
            else:
                act = "主题活动"
        # Ensure source_stage_name NEVER contains raw ASCII internal IDs like ROGUE6_5-8 / MEMORY_PHATOM_1 / RUNE_01-03
        if not sname or re.match(r"^[A-Za-z0-9_# -]+$", sname):
            sname = f"{act}关卡"
        return act, sid, code, sname


def _decode_level_grid_from_doc(doc: dict[str, Any]) -> tuple[int, int, dict[tuple[int, int], tuple[str, int, int]]]:
    md = doc.get("mapData") or {}
    grid = md.get("map") or []
    tiles = md.get("tiles") or []
    if not grid or not grid[0]:
        return 0, 0, {}
    h, w = len(grid), len(grid[0])
    cells: dict[tuple[int, int], tuple[str, int, int]] = {}
    for vis_r, row_vals in enumerate(grid):
        r = h - 1 - vis_r
        for c, tidx in enumerate(row_vals):
            ti = int(tidx)
            if 0 <= ti < len(tiles):
                t = tiles[ti]
                tk = str(t.get("tileKey") or "")
                ht_raw = t.get("heightType", 0)
                ht = (1 if str(ht_raw).upper() == "HIGHLAND" else 0) if isinstance(ht_raw, str) else int(ht_raw)
                bt_raw = t.get("buildableType", 0)
                bt = int(bt_raw) if isinstance(bt_raw, int) else 0
                cells[(r, c)] = (tk, ht, bt)
    return w, h, cells


def _load_sql_bundle_graph(db_path: Path) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Load full bundle dependency adjacency list & scene filename -> bundle name map from resources.sqlite."""
    con = sqlite3.connect(str(db_path))
    try:
        dep_rows = con.execute(
            """
            SELECT b1.name, b2.name
            FROM bundles b1
            JOIN dependencies d ON d.bundle_id = b1.id
            JOIN bundles b2 ON b2.id = d.dependency_id
            """
        ).fetchall()
        scene_rows = con.execute(
            "SELECT name FROM bundles WHERE name LIKE 'scenes/%.ab'"
        ).fetchall()
    finally:
        con.close()

    adj: dict[str, list[str]] = defaultdict(list)
    for src, dst in dep_rows:
        adj[str(src).replace("\\", "/").lower()].append(str(dst).replace("\\", "/").lower())

    scene_by_fname: dict[str, str] = {}
    for (sname,) in scene_rows:
        sn = str(sname).replace("\\", "/").lower()
        if sn.endswith("/lightingdata.ab"):
            continue
        fname = sn.split("/")[-1]
        scene_by_fname.setdefault(fname, sn)
    return adj, scene_by_fname


def _resolve_live_scene_ab(
    level_path: str,
    stem: str,
    *,
    ab_win_root: Path,
    ab_roots: Sequence[Path],
) -> tuple[Path | None, str | None]:
    """Locate the scene `.ab` bundle and its SQL relative key cleanly without requiring stage_table.json."""
    lp_norm = level_path.replace("\\", "/").lower()
    if lp_norm.startswith("gamedata/levels/"):
        lvl_rel = lp_norm.removeprefix("gamedata/levels/")
        lvl_stem = lvl_rel.split("/")[-1]
        sb_rel = f"scenes/{lvl_rel}/{lvl_stem}.ab"
        cand = ab_win_root / sb_rel
        if cand.is_file():
            return cand.resolve(), sb_rel
    ab = find_stage_scene_ab(stem, ab_roots=ab_roots)
    if ab is not None and ab.is_file():
        ab_res = ab.resolve()
        sb_rel_found: str | None = None
        try:
            if ab_res.is_relative_to(ab_win_root.resolve()):
                sb_rel_found = ab_res.relative_to(ab_win_root.resolve()).as_posix().lower()
        except OSError:
            pass
        return ab_res, sb_rel_found
    return None, None


def _discover_levels(
    db_path: Path,
    resolver: ChineseNameResolver,
    *,
    cur_state: Path,
    ab_win_root: Path,
    ab_roots: Sequence[Path],
    active_tks: set[str],
) -> tuple[dict[str, dict[str, Any]], dict[str, set[str]]]:
    """Fast discovery over ALL live FlatBuffer levels using the local resources.sqlite decoder."""
    con = sqlite3.connect(str(db_path))
    try:
        rows = con.execute(
            "SELECT logical_name FROM assets WHERE logical_name LIKE 'gamedata/levels/%' ORDER BY logical_name"
        ).fetchall()
    finally:
        con.close()

    live_paths = [
        r[0] for r in rows
        if len(r[0].split("/")) > 3 and r[0].split("/")[2] != "enemydata" and r[0].split("/")[-1].startswith("level_")
    ]
    live_by_stem = {lp.split("/")[-1].lower(): lp for lp in live_paths}

    key = material_directory(state=cur_state)
    reader = CatalogReader(
        ResourceLayout(cur_state).materials(key),
        db_path,
        PYTHON_TOOLS,
        CODEC_SOURCE,
        state=cur_state,
    )
    index = ResourceIndex(db_path)
    tk_series_candidates: dict[tuple[str, str], list[tuple[int, str, str]]] = defaultdict(list)
    doc_cache: dict[str, dict[str, Any]] = {}
    all_seen_series_by_tk: dict[str, set[str]] = defaultdict(set)

    try:
        source = client_source(key, state=cur_state)
        materials = Materials(reader.materials, source)
        objects = ObjectReader(reader.unity, index, materials)
        resolver.load_sqlite_tables(reader, index, objects, db_path)

        t0 = time.monotonic()
        decoded_n = 0
        for lp in live_paths:
            if "/hard/" in lp:
                continue
            stem = lp.split("/")[-1].removeprefix("level_")
            ser = _series_from_level_path(lp)
            try:
                raw = objects.text(index.asset(lp))
                parser = TableReader(memoryview(raw)[128:], reader.schema)
                try:
                    root = parser.indirect(0)
                    doc = parser.object(root, "Torappu.LevelData", "level", {"mapData"})
                finally:
                    parser.close()
            except Exception:
                continue
            if not isinstance(doc, dict):
                continue
            decoded_n += 1
            md = doc.get("mapData") or {}
            tiles = md.get("tiles") or []
            counts: dict[str, int] = defaultdict(int)
            for t in tiles:
                tk = str(t.get("tileKey") or "")
                if tk in active_tks:
                    counts[tk] += 1
            if not counts:
                continue
            for tk, cnt in counts.items():
                all_seen_series_by_tk[tk].add(ser)
                tk_series_candidates[(tk, ser)].append((cnt, lp, stem))
                doc_cache[lp] = doc

        def _load_doc_for_seed(st_id: str) -> tuple[str | None, dict[str, Any] | None]:
            lp = (
                live_by_stem.get(f"level_{st_id}".lower())
                or resolver.stage_id_to_level_path.get(st_id.lower())
            )
            if lp is None and st_id.lower() == "a003_08":
                lp = live_by_stem.get("level_act3d0_08")
            if lp is None:
                return None, None
            if lp in doc_cache:
                return lp, doc_cache[lp]
            try:
                raw = objects.text(index.asset(lp))
                parser = TableReader(memoryview(raw)[128:], reader.schema)
                try:
                    doc = parser.object(parser.indirect(0), "Torappu.LevelData", "level", {"mapData"})
                finally:
                    parser.close()
                if isinstance(doc, dict):
                    doc_cache[lp] = doc
                    return lp, doc
            except Exception:
                pass
            return lp, None

        print(
            f"[p2] Decoded {decoded_n}/{len(live_paths)} live levels in {time.monotonic() - t0:.1f}s; "
            f"found {len(tk_series_candidates)} (tile_key, series) pairs",
            flush=True,
        )

        selected_stages: dict[str, dict[str, Any]] = {}

        # 1) Always include canonical seed stages first
        for tk, stems in CANONICAL_SEED_STAGES.items():
            if tk not in active_tks:
                continue
            for st_id in stems:
                seed_lp, doc = _load_doc_for_seed(st_id)
                if not isinstance(doc, dict):
                    continue
                ab, sb_rel = _resolve_live_scene_ab(
                    seed_lp or st_id,
                    st_id,
                    ab_win_root=ab_win_root,
                    ab_roots=ab_roots,
                )
                if ab is None or not ab.is_file():
                    continue
                lp_key = seed_lp or f"seed/{st_id}"
                ser = _series_from_level_path(seed_lp) if seed_lp else (
                    "act3d0"
                    if st_id.startswith("a003")
                    else (
                        f"main_{st_id.split('_')[1].split('-')[0]}"
                        if st_id.startswith("main_")
                        else (st_id.split("_")[0] if "_" in st_id else st_id.split("-")[0])
                    )
                )
                entry = selected_stages.setdefault(
                    lp_key,
                    {
                        "level_path": lp_key,
                        "stem": st_id,
                        "series": ser,
                        "scene_ab": ab,
                        "scene_rel_sql": sb_rel,
                        "doc": doc,
                        "target_tks": set(),
                    },
                )
                entry["target_tks"].add(tk)
    finally:
        for res in (index, reader):
            close_fn = getattr(res, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass

    # 2) Pick representative stages per (tile_key, series), deduplicating by (tk, scene_ab)
    #    so we cover every distinct visual theme efficiently!
    MULTI_THEME_SERIES = {"ro1", "ro2", "ro3", "ro4", "ro5", "ro6", "campaign", "legion", "memory", "crisis_v2", "rune"}
    seen_tk_ab: set[tuple[str, str]] = set()
    for (tk, ser), cands in sorted(tk_series_candidates.items()):
        cands.sort(key=lambda x: (-x[0], "_ex" in x[2], "_s-" in x[2], x[2]))
        max_picks = 3 if ser.startswith("ro") else (2 if ser in MULTI_THEME_SERIES else 1)
        picked = 0
        for _, lp, stem in cands:
            ab, sb_rel = _resolve_live_scene_ab(
                lp,
                stem,
                ab_win_root=ab_win_root,
                ab_roots=ab_roots,
            )
            if ab is None or not ab.is_file():
                continue
            ab_key = str(ab.resolve())
            if (tk, ab_key) in seen_tk_ab:
                continue
            seen_tk_ab.add((tk, ab_key))
            entry = selected_stages.setdefault(
                lp,
                {
                    "level_path": lp,
                    "stem": stem,
                    "series": ser,
                    "scene_ab": ab,
                    "scene_rel_sql": sb_rel,
                    "doc": doc_cache.get(lp),
                    "target_tks": set(),
                },
            )
            entry["target_tks"].add(tk)
            picked += 1
            if picked >= max_picks:
                break

    return selected_stages, all_seen_series_by_tk


def _extract_submesh_world(
    mh: MeshHandler,
    sub_tris: list[tuple[int, int, int]],
    wm: list[list[float]] | None,
) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]], list[tuple[float, float]], list[tuple[int, int, int]], tuple[float, float, float, float, float, float]] | None:
    """Extract submesh vertices/normals/UVs/triangles in world space."""
    if not sub_tris:
        return None
    has_norms = bool(getattr(mh, "m_Normals", None)) and len(mh.m_Normals) >= len(mh.m_Vertices)
    has_uvs = bool(getattr(mh, "m_UV0", None)) and len(mh.m_UV0) >= len(mh.m_Vertices)
    inv_t = _mat3_inv_transpose(wm) if wm is not None else None
    flip_winding = (wm is not None) and (_mat4_det3(wm) < 0.0)

    remap: dict[int, int] = {}
    pos: list[tuple[float, float, float]] = []
    norms: list[tuple[float, float, float]] = []
    uvs: list[tuple[float, float]] = []
    tris: list[tuple[int, int, int]] = []

    xs, ys, zs = [], [], []
    for i0, i1, i2 in sub_tris:
        tri_out = []
        for vi in (i0, i1, i2):
            ni = remap.get(vi)
            if ni is None:
                v = mh.m_Vertices[vi]
                p = (float(v[0]), float(v[1]), float(v[2]))
                if wm is not None:
                    p = _mat4_point(wm, p)
                if has_norms:
                    nv = mh.m_Normals[vi]
                    n = (float(nv[0]), float(nv[1]), float(nv[2]))
                    if inv_t is not None:
                        n = _mat3_vec_norm(inv_t, n)
                else:
                    n = (0.0, 0.0, -1.0)
                if has_uvs:
                    uv = mh.m_UV0[vi]
                    u = (float(uv[0]), float(uv[1]))
                else:
                    u = (0.0, 0.0)
                ni = len(pos)
                remap[vi] = ni
                pos.append(p)
                norms.append(n)
                uvs.append(u)
                xs.append(p[0])
                ys.append(p[1])
                zs.append(p[2])
            tri_out.append(ni)
        if flip_winding:
            tris.append((tri_out[0], tri_out[2], tri_out[1]))
        else:
            tris.append((tri_out[0], tri_out[1], tri_out[2]))

    if not xs or not tris:
        return None
    box = (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))
    return pos, norms, uvs, tris, box


def _is_overlay_mesh_name(go_name: str) -> bool:
    low = go_name.lower()
    return any(
        w in low
        for w in (
            "patch", "nopass", "grass", "reed", "flower", "decal", "sign", "circle",
            "rune", "magic", "fence", "rail", "loww", "barricade", "vine", "plant", "bush", "leaf", "weed",
        )
    )


def _is_clear_functional_name(go_name: str, tk: str) -> bool:
    low = go_name.lower()
    if tk in RUNTIME_VFX_BIASED_KEYS:
        # Strict mechanic-specific naming ONLY for runtime-VFX-biased keys (never auto-confirm generic S_patch/lowwall!)
        if tk.startswith("tile_creep"):
            return "creep" in low
        if tk.startswith("tile_flower"):
            return "flower" in low
        if tk == "tile_smog":
            return "smog" in low or "smoke" in low
        if tk.startswith("tile_magic_circle"):
            return "magic" in low or "circle" in low or "rune" in low
        if tk.startswith("tile_sleep"):
            return "sleep" in low or "pillow" in low
        if tk == "tile_yinyang_switch":
            return "yinyang" in low or "switch" in low
        if tk.startswith("tile_cnvfuse"):
            return "fuse" in low or "cnv" in low
        return False
    if any(w in low for w in ("patch", "nopass", "grass", "reed", "fence", "loww", "weilan", "xianjing", "kuang", "fire", "volcano", "trench", "magic", "alchemy", "circle", "rune", "sign")):
        return True
    if tk in FENCE_TILE_KEYS and any(w in low for w in ("trap", "woodblock", "block", "dikuai", "rail", "bar")):
        return True
    if tk in ("tile_volcano", "tile_volspread") and any(w in low for w in ("crack", "lava", "magma", "hole", "fire", "volcano")):
        return True
    return False


def _rewrite_mat_paths_to_assets(mat: dict[str, Any]) -> dict[str, Any]:
    out = dict(mat)
    for k in ("texture_path", "normal_path", "metallic_path", "emission_path", "dissolve_path"):
        v = out.get(k)
        if isinstance(v, str) and v and not v.startswith("assets/") and not Path(v).is_absolute():
            out[k] = f"assets/{v}"
    return out


def _visual_sig(
    uvs: list[tuple[float, float]],
    sx: float,
    sy: float,
    sz: float,
    tri_count: int,
) -> tuple[float, float, float, float, float, float, float, int]:
    """Rotation-, mirror-, and float-jitter-invariant visual fingerprint of a tile submesh:
    (uv_u0, uv_u1, uv_v0, uv_v1, min_xy, max_xy, sz, tri_count)."""
    if uvs:
        us = [u for u, _ in uvs]
        vs = [v for _, v in uvs]
        u0, u1 = round(min(us), 2), round(max(us), 2)
        v0, v1 = round(min(vs), 2), round(max(vs), 2)
    else:
        u0 = u1 = v0 = v1 = 0.0
    d_lo = round(min(sx, sy), 1)
    d_hi = round(max(sx, sy), 1)
    dz = round(sz, 1)
    return (u0, u1, v0, v1, d_lo, d_hi, dz, int(tri_count))


def _render_skin_thumb(
    mesh_rel: str,
    mat: dict[str, Any],
    kind: str,
    size_xyz: list[float],
    thumb_path: Path,
    skin_root: Path,
) -> bool:
    """Render a crisp 128x128 top-down RGBA PNG thumbnail using arkm_thumb_renderer."""
    try:
        _, _, sz = size_xyz
        if kind == "overlay_mesh" and sz <= 0.08:
            tilt = 0.0
            rk = "brush"
        elif sz > 0.35 or kind == "overlay_mesh":
            tilt = 14.0
            rk = "prop" if sz > 0.45 else "brush"
        else:
            tilt = 6.0
            rk = "brush"
        im = atr.render_arkm_to_image(
            skin_root / mesh_rel,
            mat,
            asset_root=skin_root,
            kind=rk,
            size=128,
            supersample=2,
            tilt_deg=tilt,
        )
        # Guard against edge-on razor-thin meshes rendering blank alpha
        if im.getchannel("A").getextrema()[1] == 0:
            im = atr.render_arkm_to_image(
                skin_root / mesh_rel,
                mat,
                asset_root=skin_root,
                kind="prop",
                size=128,
                supersample=2,
                tilt_deg=35.0,
            )
        if im.getchannel("A").getextrema()[1] == 0:
            return False
        _atomic_save_png(im, thumb_path)
        return True
    except Exception as e:
        print(f"  [thumb err] {mesh_rel}: {e}", flush=True)
        return False


def _inspect_stage_for_skins(
    stage_info: dict[str, Any],
    cab_idx: Mapping[str, Any],
    sql_dep_adj: Mapping[str, list[str]],
    sql_scene_by_fname: Mapping[str, str],
    ab_win_root: Path,
    skin_root: Path,
    assets_dir: Path,
    thumbs_dir: Path,
    resolver: ChineseNameResolver | None,
    confirmed_dedup: dict[tuple[str, str, str, str], dict[str, Any]],
    ambiguous_dedup: dict[tuple[str, str, str, str], dict[str, Any]],
    tk_saw_any_distinct: set[str],
    tk_scanned: set[str],
    *,
    stage_label_info: tuple[str, str, str, str] | None = None,
) -> int:
    """Inspect one stage `.ab` strictly on cells of `stage_info['target_tks']`."""
    scene_ab = Path(stage_info["scene_ab"])
    doc: dict[str, Any] | None = stage_info.get("doc")
    target_tks = set(stage_info["target_tks"])
    if not doc:
        return 0
    w, h, cells = _decode_level_grid_from_doc(doc)
    if w <= 0 or h <= 0:
        return 0

    # Group cells by tileKey
    plain_cells: list[tuple[int, int, str, int]] = []
    tk_cells: dict[str, list[tuple[int, int, int, int]]] = defaultdict(list)
    for (r, c), (tk, ht, bt) in cells.items():
        if tk in PLAIN_BASE_KEYS:
            plain_cells.append((r, c, tk, ht))
        if tk in target_tks:
            tk_cells[tk].append((r, c, ht, bt))
            tk_scanned.add(tk)

    if not tk_cells:
        return 0

    env = UnityPy.load(str(scene_ab))
    by_pid = {o.path_id: o for o in env.objects}

    # Resolve ALL transitive external .ab dependencies cleanly WITHOUT requiring cab_index_v1.json:
    # 1) Primary: exact transitive SQL bundle dependency BFS from resources.sqlite (100% fresh-install ready!)
    # 2) Optional supplement: CAB index BFS when cab_index_v1.json is present (covers historical bundles too)
    dep_ab_paths: list[Path] = []
    seen_ab_rels: set[str] = set()

    def _add_dep_rel(rel_raw: str) -> None:
        rel = str(rel_raw or "").replace("\\", "/").strip()
        if not rel:
            return
        low_rel = rel.lower()
        if low_rel in seen_ab_rels:
            return
        seen_ab_rels.add(low_rel)
        if not low_rel.endswith(".ab"):
            return
        if any(sk in low_rel for sk in _SKIP_DEP_SUBSTRS):
            return
        ep = ab_win_root / rel
        if ep.is_file():
            dep_ab_paths.append(ep)

    scene_rel_sql = stage_info.get("scene_rel_sql")
    if not scene_rel_sql:
        try:
            sab_res = scene_ab.resolve()
            if sab_res.is_relative_to(ab_win_root.resolve()):
                scene_rel_sql = sab_res.relative_to(ab_win_root.resolve()).as_posix().lower()
        except OSError:
            pass
    if not scene_rel_sql:
        scene_rel_sql = sql_scene_by_fname.get(scene_ab.name.lower())

    if scene_rel_sql and scene_rel_sql in sql_dep_adj:
        sql_vis: set[str] = {scene_rel_sql}
        sql_q: list[str] = [scene_rel_sql]
        while sql_q:
            cur = sql_q.pop(0)
            for nxt in sql_dep_adj.get(cur, ()):
                if nxt not in sql_vis:
                    sql_vis.add(nxt)
                    _add_dep_rel(nxt)
                    sql_q.append(nxt)

    if cab_idx:
        seen_cabs: set[str] = set()
        queue: list[str] = []
        for asset in env.assets:
            for ext in getattr(asset, "externals", []):
                bn = Path(getattr(ext, "path", "") or "").name.lower()
                if bn.startswith("cab-") and "." not in bn and bn not in seen_cabs:
                    seen_cabs.add(bn)
                    queue.append(bn)
        while queue:
            cab = queue.pop(0)
            info = cab_idx.get(cab)
            if not isinstance(info, dict):
                continue
            rel = str(info.get("rel") or "")
            if rel:
                _add_dep_rel(rel)
            for sub_cab in info.get("exts") or []:
                sc = str(sub_cab).lower()
                if sc and sc not in seen_cabs:
                    seen_cabs.add(sc)
                    queue.append(sc)

    # Build _AtomicSceneMaterialLibrary writing deduplicated content-hashed PNGs into skin_variants/assets/
    mat_lib = _AtomicSceneMaterialLibrary(env, dep_ab_paths, out_tex_dir=assets_dir)
    common_loaded = False

    def ensure_common_loaded() -> None:
        nonlocal common_loaded
        if common_loaded:
            return
        common_loaded = True
        common_dir = ab_win_root / "arts" / "maps" / "common"
        if common_dir.is_dir():
            for abp in sorted(common_dir.rglob("*.ab")):
                mats, texs, meshes, shaders = _si_mod._load_ab_assets_cached(abp.resolve())
                for k, v in mats.items():
                    mat_lib.mat_by_pid.setdefault(k, v)
                for k, v in texs.items():
                    mat_lib.tex_obj_by_pid.setdefault(k, v)
                for k, v in meshes.items():
                    mat_lib.mesh_obj_by_pid.setdefault(k, v)
                for k, v in shaders.items():
                    mat_lib.shader_name_by_pid.setdefault(k, v)

    def resolve_mesh_obj(ref: Any) -> Any:
        if not isinstance(ref, dict):
            return None
        pid = int(ref.get("m_PathID", 0))
        if pid == 0:
            return None
        obj = by_pid.get(pid)
        if obj is not None:
            return obj
        obj = mat_lib.mesh_obj_by_pid.get(pid)
        if obj is not None:
            return obj
        ensure_common_loaded()
        return mat_lib.mesh_obj_by_pid.get(pid)

    tfs: dict[int, dict[str, Any]] = {}
    for o in env.objects:
        if o.type.name == "Transform":
            tfs[o.path_id] = o.read_typetree()

    world_m: dict[int, list[list[float]]] = {}

    def get_world(tpid: int) -> list[list[float]]:
        if tpid in world_m:
            return world_m[tpid]
        tt = tfs.get(tpid)
        if not tt:
            m = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]]
            world_m[tpid] = m
            return m
        loc = _trs_mat4(tt)
        ppid = int((tt.get("m_Father") or {}).get("m_PathID", 0))
        m = _mat4_mul(get_world(ppid), loc) if ppid and ppid in tfs else loc
        world_m[tpid] = m
        return m

    mesh_cache: dict[tuple[int, int], tuple[str, MeshHandler, list[Any]] | None] = {}

    def decode_mesh(mref: Any) -> tuple[str, MeshHandler, list[Any]] | None:
        if not isinstance(mref, dict):
            return None
        k = (int(mref.get("m_FileID", 0)), int(mref.get("m_PathID", 0)))
        if k in mesh_cache:
            return mesh_cache[k]
        mo = resolve_mesh_obj(mref)
        if not mo:
            mesh_cache[k] = None
            return None
        try:
            m = mo.read()
            mh = MeshHandler(m)
            mh.process()
            sub_tris = mh.get_triangles()
            mesh_cache[k] = (str(m.m_Name), mh, sub_tris)
        except Exception:
            mesh_cache[k] = None
        return mesh_cache[k]

    # Collect all active submesh records with world bounding boxes & material PIDs
    # Index into coarse grid cells for O(1) cell lookup!
    ox = (w - 1) * 0.5
    oy = (h - 1) * 0.5
    cell_submeshes: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)

    for o in env.objects:
        if o.type.name != "MeshRenderer":
            continue
        mr = o.read_typetree()
        if not mr.get("m_Enabled", True):
            continue
        gpid = int((mr.get("m_GameObject") or {}).get("m_PathID", 0))
        if gpid not in by_pid:
            continue
        go = by_pid[gpid].read_typetree()
        if not go.get("m_IsActive", True):
            continue
        gnm = str(go.get("m_Name") or "")
        # Skip obvious skyboxes / fog / water / shadow / collision helpers
        gnm_low = gnm.lower()
        if any(skip in gnm_low for skip in ("skybox", "shadow", "collider", "water", "lightfog", "_fog", "cloud")):
            continue
        tpid, mref = 0, None
        for comp in go.get("m_Component") or []:
            co = by_pid.get(int(comp["component"]["m_PathID"]))
            if not co:
                continue
            if co.type.name == "Transform":
                tpid = co.path_id
            elif co.type.name == "MeshFilter":
                mref = co.read_typetree().get("m_Mesh")
        if not tpid or not mref:
            continue
        dm = decode_mesh(mref)
        if not dm:
            continue
        mname, mh, sub_tris = dm
        sbi = mr.get("m_StaticBatchInfo") or {}
        first_sub = int(sbi.get("firstSubMesh", 0))
        sub_cnt = int(sbi.get("subMeshCount", 0))
        is_batched = sub_cnt > 0
        actual_sub_cnt = sub_cnt if is_batched else len(sub_tris)
        wm = None if is_batched else get_world(tpid)
        mrefs = mr.get("m_Materials") or []

        for k in range(actual_sub_cnt):
            si = first_sub + k
            if si >= len(sub_tris) or not sub_tris[si]:
                continue
            mref_k = mrefs[min(k, len(mrefs) - 1)] if mrefs else {}
            mat_pid = int(mref_k.get("m_PathID", 0)) if isinstance(mref_k, dict) else 0
            if mat_pid == 0:
                continue
            if mat_lib.is_additive_particle_mat(mat_pid) or mat_lib.is_water_shader_mat(mat_pid):
                continue

            ext = _extract_submesh_world(mh, sub_tris[si], wm)
            if not ext:
                continue
            pos, norms, uvs, tris, box = ext
            x0, x1, y0, y1, z0, z1 = box
            sx, sy, sz = x1 - x0, y1 - y0, z1 - z0
            # Filter out giant whole-map ground / backdrop planes / tall multi-story buildings / tiny seam slivers
            if sx > 2.6 or sy > 2.6 or sz > 2.6 or max(sx, sy) < 0.24:
                continue
            # Filter out thin road curb / border trim / wire slivers (e.g. ro6 S_patch_15 twigs, ro4 S_patch67 strips)
            if min(sx, sy) < 0.22 and sz < 0.14:
                continue
            # Filter out underground foundations/cliffs (z0 > 0.22 means topmost vertex is below road) or high ceilings
            if z0 > 0.22 or z1 < -2.4:
                continue

            # Assign to overlapping grid cells whose center is within 0.50 of submesh center
            mcx = (x0 + x1) * 0.5
            mcy = (y0 + y1) * 0.5
            c_min = max(0, int(math.floor(x0 + ox - 0.1)))
            c_max = min(w - 1, int(math.ceil(x1 + ox + 0.1)))
            r_min = max(0, int(math.floor(y0 + oy - 0.1)))
            r_max = min(h - 1, int(math.ceil(y1 + oy + 0.1)))
            if c_min > c_max or r_min > r_max:
                continue

            # Rotation-, mirror-, and float-jitter-invariant visual signature!
            vsig = _visual_sig(uvs, sx, sy, sz, len(tris))
            rel_pos_for_hash = [(px - mcx, py - mcy, pz) for px, py, pz in pos]
            geom_hash = _mesh_content_hash(rel_pos_for_hash, uvs, tris, str(mat_pid))

            rec = {
                "go": gnm,
                "go_family": _go_family(gnm),
                "mesh_name": mname,
                "mat_pid": mat_pid,
                "geom_hash": geom_hash,
                "vsig": vsig,
                "pos": pos,
                "norms": norms,
                "uvs": uvs,
                "tris": tris,
                "box": box,
                "sz": [round(sx, 3), round(sy, 3), round(sz, 3)],
                "mcx": mcx,
                "mcy": mcy,
            }
            for rr in range(r_min, r_max + 1):
                cy = rr - oy
                for cc in range(c_min, c_max + 1):
                    cx = cc - ox
                    if math.hypot(mcx - cx, mcy - cy) <= 0.50:
                        cell_submeshes[(rr, cc)].append(rec)

    # 1. Measure baseline plain cell visual signatures (`plain_vsigs`) and true road/wall surface elevations
    plain_vsigs: set[tuple[Any, int]] = set()
    plain_go_stems: set[tuple[str, int]] = set()
    road_zs: list[float] = []
    wall_zs: list[float] = []
    for r, c, ptk, pht in plain_cells:
        cx, cy = c - ox, r - oy
        for rec in cell_submeshes.get((r, c), ()):
            sx, sy, sz = rec["sz"]
            if math.hypot(rec["mcx"] - cx, rec["mcy"] - cy) <= 0.25 and 0.72 <= sx <= 1.25 and 0.72 <= sy <= 1.25:
                plain_vsigs.add((rec["vsig"], rec["mat_pid"]))
                plain_go_stems.add((_base_go_stem(rec["go"]), rec["mat_pid"]))
                z0 = rec["box"][4]
                if ptk in ("tile_road", "tile_floor") and pht == 0 and -0.15 <= z0 <= 0.15:
                    road_zs.append(z0)
                elif ptk in ("tile_wall", "tile_forbidden") and pht == 1 and -0.65 <= z0 <= -0.18:
                    wall_zs.append(z0)

    road_z_top = sorted(road_zs)[len(road_zs) // 2] if road_zs else 0.0
    wall_z_top = sorted(wall_zs)[len(wall_zs) // 2] if wall_zs else -0.40

    if stage_label_info is not None:
        act_cn, stage_id, stage_code, stage_name = stage_label_info
    elif resolver is not None:
        act_cn, stage_id, stage_code, stage_name = resolver.resolve(
            stage_info["series"], stage_info["level_path"], stage_info["stem"]
        )
    else:
        raise ValueError("Either stage_label_info or resolver must be provided")
    if stage_name and stage_name != act_cn and stage_name != f"{act_cn}关卡":
        label_base = f"{act_cn} · {stage_name}"
    else:
        label_base = act_cn

    # 2. Inspect each target tile_key present in this stage
    found_here = 0
    for tk, clist in tk_cells.items():
        # Group non-plain distinct submeshes on tk cells by rotation/mirror-invariant (vsig, mat_pid)
        groups: dict[tuple[Any, int], dict[str, Any]] = {}
        family_cells: dict[tuple[str, int], set[tuple[int, int]]] = defaultdict(set)
        cell_distinct_counts: dict[tuple[int, int], int] = defaultdict(int)
        cell_has_plain_base: dict[tuple[int, int], bool] = {}

        for r, c, ht, bt in clist:
            cx, cy = c - ox, r - oy
            has_plain = False
            distinct_here: list[dict[str, Any]] = []
            for rec in cell_submeshes.get((r, c), ()):
                vk = (rec["vsig"], rec["mat_pid"])
                if vk in plain_vsigs:
                    has_plain = True
                    continue
                # Skip plain floor tiles sharing exact base GO stem & material as plain road/wall
                # (unless its GO name explicitly signals a functional patch/decal/fence/grass/etc.!)
                if (_base_go_stem(rec["go"]), rec["mat_pid"]) in plain_go_stems and not _is_overlay_mesh_name(rec["go"]):
                    has_plain = True
                    continue
                distinct_here.append(rec)

            cell_has_plain_base[(r, c)] = has_plain
            cell_distinct_counts[(r, c)] = len(distinct_here)

            for rec in distinct_here:
                vk = (rec["vsig"], rec["mat_pid"])
                family_cells[(rec["go_family"], rec["mat_pid"])].add((r, c))
                dist = math.hypot(rec["mcx"] - cx, rec["mcy"] - cy)
                g = groups.get(vk)
                if g is None:
                    groups[vk] = {
                        "rec": rec,
                        "best_cell": (r, c, ht, cx, cy, dist),
                        "cells": [(r, c)],
                        "has_plain_under": has_plain,
                    }
                else:
                    if (r, c) not in g["cells"]:
                        g["cells"].append((r, c))
                    if dist < g["best_cell"][5]:
                        g["rec"] = rec
                        g["best_cell"] = (r, c, ht, cx, cy, dist)
                    g["has_plain_under"] = g["has_plain_under"] or has_plain

        if not groups:
            continue

        tk_saw_any_distinct.add(tk)
        total_tk_cells = len(clist)

        for (vsig, mat_pid), g in groups.items():
            rec = g["rec"]
            r, c, ht, cx, cy, dist = g["best_cell"]
            sx, sy, sz = rec["sz"]
            z0, z1 = rec["box"][4], rec["box"][5]
            hit_cells = g["cells"]
            fam_cov_n = len(family_cells[(rec["go_family"], mat_pid)])
            coverage = len(hit_cells) / float(max(total_tk_cells, 1))
            fam_coverage = fam_cov_n / float(max(total_tk_cells, 1))
            max_xy = max(sx, sy)

            # Resolve PBR material via _AtomicSceneMaterialLibrary (lazy-loads common if needed)
            if mat_pid not in mat_lib.mat_by_pid:
                ensure_common_loaded()
            prefer_cutout = _is_overlay_mesh_name(rec["go"]) or _is_foliage_go_name(rec["go"])
            mat_info = mat_lib.get_material_info(mat_pid, prefer_leaf_cutout=prefer_cutout, standalone=True)
            if not mat_info:
                continue
            _, raw_mat = mat_info
            if not raw_mat.get("texture_path"):
                continue
            mat_spec = _rewrite_mat_paths_to_assets(raw_mat)
            blend = str(mat_spec.get("blend_mode") or "opaque").lower()

            # Determine overlay_mesh vs full mesh replacement & exact SpawnTilePad Z-offset
            cell_base_z = wall_z_top if ht == 1 else road_z_top
            is_overlay = (
                g["has_plain_under"]
                or blend in ("cutout", "transparent")
                or sz <= 0.08
                or _is_overlay_mesh_name(rec["go"])
                or (tk in FOLIAGE_TILE_KEYS and _is_foliage_go_name(rec["go"]))
            )
            # Full replacement solid blocks for volcano/volspread/trench/etc. when no base sits underneath
            if (not g["has_plain_under"]) and blend == "opaque" and 0.78 <= sx <= 1.28 and 0.78 <= sy <= 1.28 and sz > 0.08 and not _is_foliage_go_name(rec["go"]):
                is_overlay = False

            if is_overlay:
                kind = "overlay_mesh"
                hide_base = False
                if sz <= 0.06:
                    # Flat decal / floor rune resting cleanly on surface (negative Z is up!)
                    z_off = round(max(-0.025, min(-0.006, z1 - cell_base_z)), 4)
                else:
                    # Upright 3D foliage / fence / medallion resting bottom on top_z
                    z_off = round(max(-0.06, min(0.06, z1 - cell_base_z)), 4)
            else:
                kind = "mesh"
                hide_base = True
                # SpawnTilePad: pos_z = (top_z + z_offset) - bounds_min[2] * z_scale
                z_off = round(max(-0.50, min(0.45, z0 - cell_base_z)), 4)

            # Strict anti-guessing classification: confirmed vs ambiguous!
            amb_reasons: list[str] = []
            go_low = rec["go"].lower()
            min_xy = min(sx, sy)
            aspect = max_xy / max(min_xy, 1e-4)

            # Foliage (grass/reed) fronds naturally overhang the 1x1 cell up to ~1.95m when centered
            max_xy_limit = 1.95 if (tk in FOLIAGE_TILE_KEYS and _is_foliage_go_name(rec["go"])) else 1.38
            if max_xy > max_xy_limit or max_xy < 0.24:
                amb_reasons.append(f"网格尺寸超出单格标准范围（{sx:.2f}×{sy:.2f}）")
            if dist > 0.35:
                amb_reasons.append(f"网格中心相对格心偏移 {dist:.2f} 格，疑似邻格摆件")
            if total_tk_cells >= 3 and coverage < 0.45 and len(hit_cells) < 2:
                # Allow multi-piece families (e.g. straight/corner trenches or reed clump variants) ONLY when the
                # family as a whole covers >= 45% of tk cells AND this piece is tightly cell-centered
                if not (fam_coverage >= 0.45 and dist <= 0.25 and max_xy <= max_xy_limit):
                    amb_reasons.append(f"仅覆盖该关卡 {len(hit_cells)}/{total_tk_cells} 格同类功能地块，疑似局部场景装饰")
            if cell_distinct_counts[(r, c)] > 2 and not (_is_clear_functional_name(rec["go"], tk) or _is_foliage_go_name(rec["go"])):
                amb_reasons.append(f"同格存在 {cell_distinct_counts[(r, c)]} 个非底砖网格叠加，难以自动区分皮肤与装饰")

            # Category-specific visual integrity guards (prevent plain floors / slivers from leaking into confirmed!)
            if tk in DECAL_ICON_KEYS:
                if kind != "overlay_mesh" or blend == "opaque" or sz > 0.14:
                    amb_reasons.append("该类功能地块原版标准外观为贴地纹章贴片，此网格为实心体块，需人工确认")
                elif min_xy < 0.50 or aspect > 1.65:
                    amb_reasons.append(f"网格呈狭长条带（{sx:.2f}×{sy:.2f}），疑似路缘边条而非整格功能纹章")
            elif tk in FENCE_TILE_KEYS:
                if any(bad in go_low for bad in ("ground_tiles", "playground_gird", "playground_type", "playground_high")):
                    amb_reasons.append("网格命名与形态偏向实心地砖底块而非围栏边框，需人工确认")
                elif min_xy < 0.55 or aspect > 1.65:
                    amb_reasons.append(f"围栏网格长宽比偏狭长（{sx:.2f}×{sy:.2f}），疑似局部栏杆件")
            elif tk in FOLIAGE_TILE_KEYS:
                if (not _is_foliage_go_name(rec["go"])) or sz < 0.08:
                    amb_reasons.append("该网格缺乏立体植被轮廓或命名非草丛/芦苇模型，疑似地砖底面")
            elif tk in ("tile_volcano", "tile_volspread"):
                if any(bad in go_low for bad in ("ground_tiles", "playground_import")):
                    amb_reasons.append("该网格命名偏向普通主题地砖而非火山裂隙，需人工确认")
            elif tk in RUNTIME_VFX_BIASED_KEYS and not _is_clear_functional_name(rec["go"], tk):
                amb_reasons.append("该地块在原版主要依赖运行时粒子/材质特效，此网格可能为特化底砖而非功能皮肤")

            is_confirmed = len(amb_reasons) == 0

            # Center mesh vertices around cell (cx, cy, 0) preserving authentic world Z!
            local_pos = [(px - cx, py - cy, pz) for px, py, pz in rec["pos"]]
            albedo_key = str(mat_spec.get("texture_path") or "")
            # Exact content hash for .arkm filename; visual signature for rotation/mirror-invariant dedup!
            mesh_hash = _mesh_content_hash(local_pos, rec["uvs"], rec["tris"], f"{albedo_key}|{blend}")
            vsig_key = hashlib.sha1(f"{vsig}|{albedo_key}|{blend}".encode("utf-8")).hexdigest()[:12]
            dedup_key = (tk, vsig_key, albedo_key, kind)

            # Check deduplication before writing files!
            target_bucket = confirmed_dedup if is_confirmed else ambiguous_dedup
            if dedup_key in target_bucket:
                existing = target_bucket[dedup_key]
                if is_confirmed:
                    seen = existing.setdefault("also_seen_in", [])
                    if act_cn != existing["source_activity"] and act_cn not in seen:
                        seen.append(act_cn)
                continue
            # Also don't emit an ambiguous duplicate of an already-confirmed skin
            if (not is_confirmed) and dedup_key in confirmed_dedup:
                continue

            # Write content-hashed .arkm atomically into shared skin_variants/assets/
            assets_dir.mkdir(parents=True, exist_ok=True)
            tmp_arkm = assets_dir / f".tmp_p2_{os.getpid()}.arkm"
            try:
                ema._write_arkm(tmp_arkm, local_pos, rec["norms"], rec["uvs"], rec["tris"])
                arkm_bytes = tmp_arkm.read_bytes()
            finally:
                tmp_arkm.unlink(missing_ok=True)
            arkm_sha = hashlib.sha1(arkm_bytes).hexdigest()[:10]
            stem = _sanitize_stem(rec["go"], max_len=32)
            mesh_fname = f"{stem}_{arkm_sha}.arkm"
            mesh_abs = assets_dir / mesh_fname
            mesh_rel = f"assets/{mesh_fname}"
            _atomic_write_bytes(mesh_abs, arkm_bytes, content_hashed=True)

            mesh_spec: dict[str, Any] = {
                "mesh_path": mesh_rel,
                "material": mat_spec,
                "xy_fit": 0.0,
                "z_scale": 1.0,
                "z_offset": z_off,
                "fit_to_tile_height": False,
                "cast_shadows": (kind == "mesh") or (sz > 0.10 and blend != "transparent"),
                "keep_base_plateau": False,
            }
            if kind == "overlay_mesh":
                rule_obj: dict[str, Any] = {
                    "overlay_mesh": mesh_spec,
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                }
            else:
                rule_obj = {
                    "mesh": mesh_spec,
                    "hide_base_cell": True,
                    "skip_outer_skirt": True,
                }

            safe_sid = re.sub(r"[^a-zA-Z0-9_-]+", "_", stage_id or stage_info["stem"]).strip("_")[:24]
            short_h = vsig_key[:8]
            if is_confirmed:
                vid = f"{tk}__{safe_sid}__{short_h}"
                thumb_rel = f"thumbs/{vid}.png"
                if not _render_skin_thumb(mesh_rel, mat_spec, kind, rec["sz"], thumbs_dir / f"{vid}.png", skin_root):
                    continue
                confirmed_dedup[dedup_key] = {
                    "variant_id": vid,
                    "tile_key": tk,
                    "label": label_base,
                    "source_activity": act_cn,
                    "source_stage_id": stage_id,
                    "source_stage_code": stage_code,
                    "source_stage_name": stage_name,
                    "source_go": rec["go"],
                    "kind": kind,
                    "hide_base_cell": hide_base,
                    "rule": rule_obj,
                    "thumb_file": thumb_rel,
                    "also_seen_in": [],
                    "verified_cells": [[int(rr), int(cc)] for rr, cc in hit_cells[:6]],
                }
            else:
                cid = f"amb__{tk}__{safe_sid}__{short_h}"
                thumb_rel = f"thumbs/{cid}.png"
                if not _render_skin_thumb(mesh_rel, mat_spec, kind, rec["sz"], thumbs_dir / f"{cid}.png", skin_root):
                    continue
                ambiguous_dedup[dedup_key] = {
                    "candidate_id": cid,
                    "tile_key": tk,
                    "reason": "；".join(amb_reasons),
                    "source_activity": act_cn,
                    "source_stage_id": stage_id,
                    "source_stage_code": stage_code,
                    "source_stage_name": stage_name,
                    "source_go": rec["go"],
                    "size_xyz": rec["sz"],
                    "kind": kind,
                    "hide_base_cell": hide_base,
                    "rule": rule_obj,
                    "thumb_file": thumb_rel,
                    "verified_cells": [[int(rr), int(cc)] for rr, cc in hit_cells[:6]],
                }
            found_here += 1

    # Free per-stage UnityPy env explicitly to keep RAM low
    del env, mat_lib, cell_submeshes
    return found_here


def _init_p2_worker(
    cab_idx: dict[str, Any],
    sql_dep_adj: dict[str, list[str]],
    sql_scene_by_fname: dict[str, str],
    ab_win_root_str: str,
    skin_root_str: str,
    assets_dir_str: str,
    thumbs_dir_str: str,
    client_dir_str: str = "",
) -> None:
    """Initializer executed once per spawned worker process (Windows/macOS/Linux safe)."""
    global _P2_WORKER_STATE, _P2_WORKER_STAGE_COUNT
    if client_dir_str:
        os.environ["ARKSTUDIO_CLIENT_DIR"] = client_dir_str
    for _p in (str(TOOLS_DIR), str(ARK_BATTLE_ROOT / "src")):
        if _p not in sys.path:
            sys.path.insert(0, _p)
    _ensure_lz4ak_decoder()
    _P2_WORKER_STATE = {
        "cab_idx": cab_idx,
        "sql_dep_adj": sql_dep_adj,
        "sql_scene_by_fname": sql_scene_by_fname,
        "ab_win_root": Path(ab_win_root_str),
        "skin_root": Path(skin_root_str),
        "assets_dir": Path(assets_dir_str),
        "thumbs_dir": Path(thumbs_dir_str),
    }
    _P2_WORKER_STAGE_COUNT = 0


def _inspect_p2_stage_worker(
    stage_task: tuple[str, dict[str, Any], tuple[str, str, str, str]],
) -> tuple[
    str,
    dict[tuple[str, str, str, str], dict[str, Any]],
    dict[tuple[str, str, str, str], dict[str, Any]],
    list[str],
    list[str],
    str | None,
]:
    """Top-level picklable worker inspecting one official stage scene into fresh local dicts."""
    global _P2_WORKER_STAGE_COUNT
    stage_key, stage_payload, stage_label_info = stage_task
    st = _P2_WORKER_STATE
    local_conf: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    local_amb: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    local_saw: set[str] = set()
    local_scanned: set[str] = set()
    error_str: str | None = None

    stage_info = {
        "level_path": stage_payload["level_path"],
        "stem": stage_payload["stem"],
        "series": stage_payload["series"],
        "scene_ab": Path(stage_payload["scene_ab"]),
        "scene_rel_sql": stage_payload["scene_rel_sql"],
        "doc": stage_payload["doc"],
        "target_tks": set(stage_payload["target_tks"]),
    }
    try:
        _inspect_stage_for_skins(
            stage_info,
            st["cab_idx"],
            st["sql_dep_adj"],
            st["sql_scene_by_fname"],
            st["ab_win_root"],
            st["skin_root"],
            st["assets_dir"],
            st["thumbs_dir"],
            None,
            local_conf,
            local_amb,
            local_saw,
            local_scanned,
            stage_label_info=stage_label_info,
        )
    except Exception as exc:
        error_str = str(exc)

    _P2_WORKER_STAGE_COUNT += 1
    if _P2_WORKER_STAGE_COUNT % 25 == 0:
        _si_mod._AB_ASSET_CACHE.clear()
        gc.collect()

    return (
        stage_key,
        local_conf,
        local_amb,
        sorted(local_saw),
        sorted(local_scanned),
        error_str,
    )


def _import_historical_alchemy_skins(
    func_dir: Path,
    skin_root: Path,
    assets_dir: Path,
    thumbs_dir: Path,
    active_tks: set[str],
    confirmed_dedup: dict[tuple[str, str, str, str], dict[str, Any]],
    tk_saw_any_distinct: set[str],
    tk_scanned: set[str],
) -> None:
    """Include verbatim coordinate-grounded `tile_alchemy_road` & `tile_alchemy_wall` skins from
    `_common_functional` (`act52side_08` 昨日海, whose `.ab` is a historical scene pack)."""
    fc_path = func_dir / "functional_catalog.json"
    if not fc_path.exists():
        return
    fc = json.loads(fc_path.read_text(encoding="utf-8"))
    b3d = fc.get("b_class_3d_fallbacks") or {}

    for tk in ("tile_alchemy_road", "tile_alchemy_wall"):
        if tk not in active_tks:
            continue
        entry = b3d.get(tk)
        if not isinstance(entry, dict):
            continue
        tk_scanned.add(tk)
        rule = entry.get("rule") or {}
        ov = rule.get("overlay_mesh")
        if not isinstance(ov, dict) or not ov.get("mesh_path"):
            continue
        src_mesh = func_dir / ov["mesh_path"]
        if not src_mesh.exists():
            continue
        mesh_bytes = src_mesh.read_bytes()
        mh = hashlib.sha1(mesh_bytes).hexdigest()[:10]
        dst_mesh_name = f"{_sanitize_stem(src_mesh.stem, 32)}_{mh}.arkm"
        _atomic_write_bytes(assets_dir / dst_mesh_name, mesh_bytes, content_hashed=True)
        mesh_rel = f"assets/{dst_mesh_name}"

        mat_copy = dict(ov.get("material") or {})
        for mk in ("texture_path", "normal_path", "metallic_path", "emission_path"):
            mv = mat_copy.get(mk)
            if isinstance(mv, str) and mv:
                src_t = func_dir / mv
                if src_t.exists():
                    t_bytes = src_t.read_bytes()
                    t_sha = hashlib.sha1(t_bytes).hexdigest()[:10]
                    t_stem = _sanitize_stem(src_t.stem, max_len=36)
                    t_name = f"{t_stem}_{t_sha}.png"
                    _atomic_write_bytes(assets_dir / t_name, t_bytes, content_hashed=True)
                    mat_copy[mk] = f"assets/{t_name}"

        vid = f"{tk}__act52side_08__{mh[:8]}"
        thumb_rel = f"thumbs/{vid}.png"
        if not _render_skin_thumb(mesh_rel, mat_copy, "overlay_mesh", [0.95, 0.95, 0.02], thumbs_dir / f"{vid}.png", skin_root):
            continue

        tk_saw_any_distinct.add(tk)
        albedo_key = str(mat_copy.get("texture_path") or "")
        confirmed_dedup[(tk, mh, albedo_key, "overlay_mesh")] = {
            "variant_id": vid,
            "tile_key": tk,
            "label": "昨日海 · 塑能炼金纹章",
            "source_activity": "昨日海",
            "source_stage_id": str(entry.get("source_stage") or "act52side_08"),
            "source_stage_code": "AT-8",
            "source_stage_name": "昨日海",
            "source_go": str(entry.get("source_go") or "S_patch_high_12"),
            "kind": "overlay_mesh",
            "hide_base_cell": False,
            "rule": {
                "overlay_mesh": {
                    "mesh_path": mesh_rel,
                    "material": mat_copy,
                    "xy_fit": float(ov.get("xy_fit", 0.0)),
                    "z_scale": float(ov.get("z_scale", 1.0)),
                    "z_offset": float(ov.get("z_offset", -0.01)),
                    "fit_to_tile_height": False,
                    "cast_shadows": False,
                    "keep_base_plateau": False,
                },
                "hide_base_cell": False,
                "skip_outer_skirt": False,
            },
            "thumb_file": thumb_rel,
            "also_seen_in": [],
            "verified_cells": list(entry.get("verified_tile_cells") or []),
        }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Functional Tile Multi-Skin Scanner Part 2")
    ap.add_argument(
        "--theme-packs-root",
        type=Path,
        default=None,
        help="Theme packs root directory (default: <state_root>/theme_packs)",
    )
    ap.add_argument(
        "--client",
        default="",
        help="Optional Arknights PC client root directory (sets ARKSTUDIO_CLIENT_DIR)",
    )
    ap.add_argument("--max-stages", type=int, default=0, help="Optional cap on inspected stages (0 = all)")
    ap.add_argument("--only-tk", type=str, default="", help="Comma-separated subset of tile_keys to scan")
    ap.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        help=f"Parallel worker processes for stage scanning (default: {DEFAULT_WORKERS}; use 1 for sequential)",
    )
    args = ap.parse_args(argv)

    client_dir_str = ""
    if args.client:
        client_path = Path(args.client).expanduser().resolve()
        if not client_path.is_dir():
            print(f"[ERROR] Client directory does not exist: {client_path}", file=sys.stderr)
            return 1
        client_dir_str = str(client_path)
        os.environ["ARKSTUDIO_CLIENT_DIR"] = client_dir_str
    elif os.environ.get("ARKSTUDIO_CLIENT_DIR"):
        client_dir_str = os.environ["ARKSTUDIO_CLIENT_DIR"]

    workers = max(1, int(args.workers or 1))

    active_tks = (
        {s.strip() for s in args.only_tk.split(",") if s.strip()} & TARGET_SET
        if args.only_tk.strip()
        else set(TARGET_SET)
    )
    if not active_tks:
        print("No valid target tile_keys selected.", file=sys.stderr)
        return 1

    t0 = time.monotonic()
    _ensure_lz4ak_decoder()

    cur_state = state_root()
    ab_win_root = default_client_ab_root("Windows")
    if not ab_win_root.is_dir():
        print(
            f"[ERROR] Cannot locate Arknights StreamingAssets/AB/Windows at: {ab_win_root}\n"
            "Please pass --client <ArknightsDir> or configure ARKSTUDIO_CLIENT_DIR first.",
            file=sys.stderr,
        )
        return 1

    theme_packs_root = (
        args.theme_packs_root.expanduser().resolve()
        if args.theme_packs_root is not None
        else (cur_state / "theme_packs").resolve()
    )
    func_dir = (theme_packs_root / "_common_functional").resolve()
    skin_root = (func_dir / "skin_variants").resolve()
    assets_dir = skin_root / "assets"
    thumbs_dir = skin_root / "thumbs"
    out_json = skin_root / "shard2_results.json"
    hist_ab_root = (cur_state / "historical_ab").resolve()
    cab_index_path = hist_ab_root / "_win64_cache" / "cab_index_v1.json"
    ab_roots = tuple(
        dict.fromkeys(
            (
                ab_win_root,
                default_client_ab_root("Android"),
                hist_ab_root / "Windows",
                hist_ab_root / "Android",
                hist_ab_root,
                hist_ab_root / "_win64_cache",
            )
        )
    )

    skin_root.mkdir(parents=True, exist_ok=True)
    assets_dir.mkdir(parents=True, exist_ok=True)
    thumbs_dir.mkdir(parents=True, exist_ok=True)

    raw_cab_doc = json.loads(cab_index_path.read_text(encoding="utf-8")) if cab_index_path.is_file() else {}
    cab_idx = raw_cab_doc.get("cabs", raw_cab_doc) if isinstance(raw_cab_doc, dict) else {}
    resolver = ChineseNameResolver()

    key = material_directory(state=cur_state)
    db_path = ResourceLayout(cur_state).catalog(key) / "resources.sqlite"
    sql_dep_adj, sql_scene_by_fname = _load_sql_bundle_graph(db_path)
    selected_stages, _ = _discover_levels(
        db_path,
        resolver,
        cur_state=cur_state,
        ab_win_root=ab_win_root,
        ab_roots=ab_roots,
        active_tks=active_tks,
    )

    ordered_stages = sorted(selected_stages.items())
    if args.max_stages > 0:
        ordered_stages = ordered_stages[: args.max_stages]

    eff_workers = min(workers, max(1, len(ordered_stages)))
    print(
        f"[p2] Inspecting {len(ordered_stages)} unique official stage scenes across "
        f"{len(active_tks)} target tile_keys (workers={eff_workers})...",
        flush=True,
    )

    confirmed_dedup: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    ambiguous_dedup: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    tk_saw_any_distinct: set[str] = set()
    tk_scanned: set[str] = set()

    # 1. Include historical act52side_08 alchemy medallions (when present in _common_functional)
    _import_historical_alchemy_skins(
        func_dir,
        skin_root,
        assets_dir,
        thumbs_dir,
        active_tks,
        confirmed_dedup,
        tk_saw_any_distinct,
        tk_scanned,
    )

    # Pre-resolve stage labels in main process so worker processes need zero SQLite/resolver access
    stage_tasks: list[tuple[str, dict[str, Any], tuple[str, str, str, str]]] = []
    for stage_key, sinfo in ordered_stages:
        label_info = resolver.resolve(
            sinfo["series"], sinfo["level_path"], sinfo["stem"]
        )
        stage_payload = {
            "level_path": str(sinfo["level_path"]),
            "stem": str(sinfo["stem"]),
            "series": str(sinfo["series"]),
            "scene_ab": str(sinfo["scene_ab"]),
            "scene_rel_sql": sinfo.get("scene_rel_sql"),
            "doc": sinfo.get("doc"),
            "target_tks": sorted(sinfo["target_tks"]),
        }
        stage_tasks.append((str(stage_key), stage_payload, label_info))

    # 2. Scan all selected representative stages (sequential for --workers 1, multiprocess otherwise)
    stages_inspected = 0
    total_stages = len(stage_tasks)
    if eff_workers <= 1:
        for idx, (_, sinfo) in enumerate(ordered_stages, start=1):
            label_info = stage_tasks[idx - 1][2]
            try:
                _inspect_stage_for_skins(
                    sinfo,
                    cab_idx,
                    sql_dep_adj,
                    sql_scene_by_fname,
                    ab_win_root,
                    skin_root,
                    assets_dir,
                    thumbs_dir,
                    resolver,
                    confirmed_dedup,
                    ambiguous_dedup,
                    tk_saw_any_distinct,
                    tk_scanned,
                    stage_label_info=label_info,
                )
                stages_inspected += 1
            except Exception as e:
                print(f"  [warn] stage {sinfo.get('stem')}: {e}", flush=True)
            if idx % 20 == 0:
                if idx % 40 == 0:
                    _si_mod._AB_ASSET_CACHE.clear()
                gc.collect()
                print(
                    f"[p2] {idx}/{total_stages} stages done "
                    f"(confirmed={len(confirmed_dedup)}, ambiguous={len(ambiguous_dedup)}, elapsed={time.monotonic() - t0:.1f}s)",
                    flush=True,
                )
    else:
        all_worker_thumbs: set[str] = set()

        def _merge_stage_result(
            stage_stem: str,
            local_conf: dict[tuple[str, str, str, str], dict[str, Any]],
            local_amb: dict[tuple[str, str, str, str], dict[str, Any]],
            local_saw: Sequence[str],
            local_scanned: Sequence[str],
            error_str: str | None,
        ) -> None:
            nonlocal stages_inspected
            for it in local_conf.values():
                tf = it.get("thumb_file")
                if tf:
                    all_worker_thumbs.add(str(tf))
            for it in local_amb.values():
                tf = it.get("thumb_file")
                if tf:
                    all_worker_thumbs.add(str(tf))
            if error_str is not None:
                print(f"  [warn] stage {stage_stem}: {error_str}", flush=True)
            else:
                stages_inspected += 1

            tk_saw_any_distinct.update(local_saw)
            tk_scanned.update(local_scanned)

            # Merge ambiguous before confirmed for the same stage to match exact single-threaded semantics:
            # within a stage, a dedup_key appears in both local_amb and local_conf only when ambiguous ran first.
            for dedup_key, item in local_amb.items():
                if dedup_key in confirmed_dedup or dedup_key in ambiguous_dedup:
                    continue
                ambiguous_dedup[dedup_key] = item

            for dedup_key, item in local_conf.items():
                if dedup_key in confirmed_dedup:
                    existing = confirmed_dedup[dedup_key]
                    act_cn = item["source_activity"]
                    seen = existing.setdefault("also_seen_in", [])
                    if act_cn != existing["source_activity"] and act_cn not in seen:
                        seen.append(act_cn)
                    continue
                confirmed_dedup[dedup_key] = item

        results_by_idx: dict[
            int,
            tuple[
                str,
                dict[tuple[str, str, str, str], dict[str, Any]],
                dict[tuple[str, str, str, str], dict[str, Any]],
                list[str],
                list[str],
                str | None,
            ],
        ] = {}
        next_merge_idx = 0

        with ProcessPoolExecutor(
            max_workers=eff_workers,
            initializer=_init_p2_worker,
            initargs=(
                dict(cab_idx) if isinstance(cab_idx, Mapping) else {},
                dict(sql_dep_adj),
                dict(sql_scene_by_fname),
                str(ab_win_root),
                str(skin_root),
                str(assets_dir),
                str(thumbs_dir),
                client_dir_str,
            ),
        ) as pool:
            fut_to_idx = {
                pool.submit(_inspect_p2_stage_worker, task): idx
                for idx, task in enumerate(stage_tasks)
            }
            for done_n, fut in enumerate(as_completed(fut_to_idx), start=1):
                idx = fut_to_idx[fut]
                stage_key = stage_tasks[idx][0]
                try:
                    res = fut.result()
                except Exception as exc:
                    res = (stage_key, {}, {}, [], [], str(exc))
                results_by_idx[idx] = res

                while next_merge_idx in results_by_idx:
                    _, l_conf, l_amb, l_saw, l_scanned, err_s = results_by_idx.pop(next_merge_idx)
                    _merge_stage_result(
                        stage_tasks[next_merge_idx][1]["stem"],
                        l_conf,
                        l_amb,
                        l_saw,
                        l_scanned,
                        err_s,
                    )
                    next_merge_idx += 1

                if done_n % 20 == 0 or done_n == total_stages:
                    print(
                        f"[p2] {done_n}/{total_stages} stages done "
                        f"(merged={next_merge_idx}/{total_stages}, confirmed={len(confirmed_dedup)}, "
                        f"ambiguous={len(ambiguous_dedup)}, elapsed={time.monotonic() - t0:.1f}s)",
                        flush=True,
                    )

        while next_merge_idx < total_stages:
            _, l_conf, l_amb, l_saw, l_scanned, err_s = results_by_idx.pop(next_merge_idx)
            _merge_stage_result(
                stage_tasks[next_merge_idx][1]["stem"],
                l_conf,
                l_amb,
                l_saw,
                l_scanned,
                err_s,
            )
            next_merge_idx += 1

        # Prune orphan thumbnails written by workers for cross-stage duplicates dropped during merge
        kept_thumbs = {
            str(it.get("thumb_file") or "")
            for it in confirmed_dedup.values()
        } | {
            str(it.get("thumb_file") or "")
            for it in ambiguous_dedup.values()
        }
        for stale_rel in all_worker_thumbs - kept_thumbs:
            stale_p = skin_root / stale_rel
            if stale_p.is_file():
                try:
                    stale_p.unlink()
                except OSError:
                    pass

    confirmed_list = sorted(confirmed_dedup.values(), key=lambda x: (x["tile_key"], x["source_activity"], x["variant_id"]))
    ambiguous_list = sorted(ambiguous_dedup.values(), key=lambda x: (x["tile_key"], x["source_activity"], x["candidate_id"]))

    # Disambiguate duplicate labels within the same tile_key (e.g. straight/corner trench variants)
    lbl_groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for item in confirmed_list:
        lbl_groups[(item["tile_key"], item["label"])].append(item)
    for (_, _), grp in lbl_groups.items():
        if len(grp) > 1:
            for idx_g, it in enumerate(grp, start=1):
                it["label"] = f"{it['label']}（款式 {idx_g}）"

    runtime_vfx_only = sorted(tk for tk in active_tks if tk not in tk_saw_any_distinct)

    payload = {
        "confirmed": confirmed_list,
        "ambiguous": ambiguous_list,
        "stats": {
            "tile_keys_scanned": len(active_tks),
            "stages_inspected": stages_inspected,
            "confirmed_count": len(confirmed_list),
            "ambiguous_count": len(ambiguous_list),
            "runtime_vfx_only_keys": runtime_vfx_only,
            "elapsed_s": round(time.monotonic() - t0, 2),
        },
    }
    _atomic_write_bytes(
        out_json,
        (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
        content_hashed=False,
    )

    # Per-tile_key compact summary
    by_tk_c: dict[str, int] = defaultdict(int)
    by_tk_a: dict[str, int] = defaultdict(int)
    for item in confirmed_list:
        by_tk_c[item["tile_key"]] += 1
    for item in ambiguous_list:
        by_tk_a[item["tile_key"]] += 1

    print(
        f"\n[p2] DONE in {payload['stats']['elapsed_s']}s -> {out_json}\n"
        f"     stages={stages_inspected}, confirmed={len(confirmed_list)}, "
        f"ambiguous={len(ambiguous_list)}, runtime_vfx_only={len(runtime_vfx_only)}",
        flush=True,
    )
    for tk in TARGET_TILE_KEYS:
        if tk not in active_tks:
            continue
        c_n, a_n = by_tk_c[tk], by_tk_a[tk]
        tag = " [runtime_vfx_only]" if tk in runtime_vfx_only else ""
        print(f"  {tk:24s}: confirmed={c_n:2d} ambiguous={a_n:2d}{tag}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
