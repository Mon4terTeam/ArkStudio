#!/usr/bin/env python3
"""Universal Functional Tile Multi-Skin Scanner — Part 1 (Portals, Stairs, Movement & Hazards).

Scans all distinct official Arknights series/activities and map themes across live PC 2.8.01
levels (`resources.sqlite`) and archived historical scene bundles (`state/historical_ab/`) for
the 20 target movement/portal/stair/hazard functional `tile_key`s:

    tile_telin, tile_telout, tile_stairs, tile_woodrd, tile_hole,
    tile_icestr, tile_icetur_lb, tile_icetur_lt, tile_icetur_rb, tile_icetur_rt,
    tile_balloon, tile_balloon_fbd,
    tile_rabbithole_in_1, tile_rabbithole_out_1, tile_rabbithole_out_2,
    tile_sandrope, tile_sandrope_2, tile_passable_wall, tile_quicksand, tile_grvtybtn

Outputs:
    ark-battle/state/theme_packs/_common_functional/skin_variants/
        assets/<stem>_<sha1>.arkm          # Content-hashed verbatim 3D meshes
        assets/<stem>_<sha1>.png           # Content-hashed verbatim PBR textures
        thumbs/<variant_id|cand_id>.png    # 128x128 top-down RGBA PNG thumbnails
        shard1_results.json                # Confirmed + ambiguous candidates + stats

Strict anti-guessing contract:
  - Never emit generic base floor/wall slabs (`tile_road`/`tile_floor`/`tile_wall`) as fake skins.
  - Never force-categorize uncertain/oversized/off-center/multi-mesh candidates into `confirmed`;
    isolate them in `ambiguous` with crisp 128x128 top-down thumbnails and clear Chinese reasons.
  - Never write to `/tmp`; atomic temp-file + `os.replace` writes safe for parallel shard runs.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import copy
import gc
import hashlib
import json
import multiprocessing
import os
import re
import shutil
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
from PIL import Image
import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler

TOOLS_DIR = Path(__file__).resolve().parents[2]
ARK_BATTLE_ROOT = TOOLS_DIR.parent
REPO_ROOT = ARK_BATTLE_ROOT.parent
SRC_DIR = ARK_BATTLE_ROOT / "src"

for _p in (str(SRC_DIR), str(TOOLS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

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
from arkstudio.materials.formats.index_reader import (  # noqa: E402
    Materials,
    ObjectReader,
    ResourceIndex,
)
from map_editor.arkm_thumb_renderer import render_arkm_to_image  # noqa: E402
from theme_adapters.light_extractor import (  # noqa: E402
    _ensure_lz4ak_decoder,
    find_stage_scene_ab,
)
from theme_adapters.official_theme_registry import OFFICIAL_THEMES  # noqa: E402
from theme_adapters.scene_importer import (  # noqa: E402
    _AB_ASSET_CACHE,
    _SceneMaterialLibrary,
    _is_backdrop_object,
    _mat3_inv_transpose,
    _mat3_vec_norm,
    _mat4_det3,
    _mat4_mul,
    _mat4_point,
    _sanitize_stem,
    _should_skip_object,
    _trs_mat4,
)

# ---------------------------------------------------------------------------
# Canonical Paths & Target Keys
# ---------------------------------------------------------------------------

TARGET_TILE_KEYS: tuple[str, ...] = (
    "tile_telin",
    "tile_telout",
    "tile_stairs",
    "tile_woodrd",
    "tile_hole",
    "tile_icestr",
    "tile_icetur_lb",
    "tile_icetur_lt",
    "tile_icetur_rb",
    "tile_icetur_rt",
    "tile_balloon",
    "tile_balloon_fbd",
    "tile_rabbithole_in_1",
    "tile_rabbithole_out_1",
    "tile_rabbithole_out_2",
    "tile_sandrope",
    "tile_sandrope_2",
    "tile_passable_wall",
    "tile_quicksand",
    "tile_grvtybtn",
)
TARGET_TILE_SET: frozenset[str] = frozenset(TARGET_TILE_KEYS)

DIRECTIONAL_TILE_KEYS: frozenset[str] = frozenset(
    {
        "tile_icetur_lb",
        "tile_icetur_lt",
        "tile_icetur_rb",
        "tile_icetur_rt",
    }
)

_TEX_PATH_KEYS: tuple[str, ...] = (
    "texture_path",
    "normal_path",
    "metallic_path",
    "emission_path",
    "dissolve_path",
)

# Clean Chinese fallback names for series/chapters when optional client_data JSON tables
# (e.g., activity_table.json / chapter_table.json / zone_table.json) are not extracted locally.
SERIES_CN_FALLBACK: dict[str, str] = {
    "a001": "骑兵与猎人",
    "a003": "火蓝之心",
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
    "sandbox_2": "生息演算·沙中之火",
    "hard": "主线绝境作战",
    "campaign": "剿灭作战",
    "crisis": "危机合约",
    "crisis_v2": "危机合约",
    "rune": "危机合约",
    "recalrune": "危机合约",
    "legion": "保全派驻",
    "memory": "悖论模拟",
    "training": "战术演习",
    "weekly": "物资筹备",
    "promote": "芯片搜索",
    "guide": "教学关卡",
    "main_other": "主线章节",
    "main_00": "主线第0章 · 黑暗时代·上",
    "main_01": "主线第1章 · 黑暗时代·下",
    "main_02": "主线第2章 · 异卵同生",
    "main_03": "主线第3章 · 二次呼吸",
    "main_04": "主线第4章 · 急性衰竭",
    "main_05": "主线第5章 · 靶向药物",
    "main_06": "主线第6章 · 局部坏死",
    "main_07": "主线第7章 · 苦难摇篮",
    "main_08": "主线第8章 · 怒号光明",
    "main_09": "主线第9章 · 风暴瞭望",
    "main_10": "主线第10章 · 破碎日冕",
    "main_11": "主线第11章 · 淬火尘霾",
    "main_12": "主线第12章 · 惊霆无声",
    "main_13": "主线第13章 · 恶兆湍流",
    "main_14": "主线第14章 · 慈悲灯塔",
    "main_15": "主线第15章 · 离解复合",
    "main_16": "主线第16章 · 拆解",
    "main_17": "主线第17章 · 终曲",
}

# Iconic stages always pinned into the scan list so key official variants are guaranteed included
PINNED_LIVE_STAGES: tuple[str, ...] = (
    "gamedata/levels/obt/roguelike/ro4/level_rogue4_b-7",
    "gamedata/levels/obt/roguelike/ro4/level_rogue4_b-8",
    "gamedata/levels/activities/act12d0/level_act12d0_ex04",
    "gamedata/levels/activities/act23side/level_act23side_08",
    "gamedata/levels/activities/act31side/level_act31side_08",
    "gamedata/levels/activities/act14side/level_act14side_01",
    "gamedata/levels/activities/act14side/level_act14side_06",
    "gamedata/levels/activities/act25side/level_act25side_08",
    "gamedata/levels/activities/act26side/level_act26side_02",
    "gamedata/levels/activities/act39side/level_act39side_02",
    "gamedata/levels/activities/act39side/level_act39side_05",
    "gamedata/levels/activities/act39side/level_act39side_08",
    "gamedata/levels/activities/act46side/level_act46side_05",
    "gamedata/levels/activities/act46side/level_act46side_07",
    "gamedata/levels/activities/act16side/level_act16side_02",
    "gamedata/levels/activities/act42side/level_act42side_10",
)

# Explicit non-skin edge/scenery/decor keywords to filter out immediately
_NOISE_GO_KEYWORDS: tuple[str, ...] = (
    "treetop",
    "tree_top",
    "foliage",
    "leaf",
    "leaves",
    "bush",
    "shrub",
    "branch",
    "botany",
    "lamp",
    "lantern",
    "streetlight",
    "caiqi",
    "banner",
    "flag",
    "pillar",
    "column",
    "fence",
    "weilan",
    "weiqiang",
    "langan",
    "outqi",
    "fushou",
    "bianyuan",
    "railing",
    "rail",
    "curb",
    "snow_decal",
    "shadow",
    "lightfog",
    "fog",
    "cloud",
    "wire",
    "plant",
    "flower",
    "grass",
    "reed",
    "signboard",
    "billboard",
    "cable",
    "pipe_top",
)

# Generic plain base tile stem patterns (never confirmed as portal/hole/stair skins unless strongly proven)
_GENERIC_FLOOR_STEMS: tuple[str, ...] = (
    "s_playground_low",
    "s_playground_road",
    "s_playground_floor",
    "s_playground_gird",
    "s_playground_grid",
    "s_playground_type",
    "s_playground_ground",
    "s_playground_high",
    "s_outworld_floor",
    "s_outworld_ground",
    "s_outworld_low",
    "s_outworld_high",
    "s_ground_tile",
    "ground_tiles",
    "ground_type",
)

# Functional keyword signals per tile_key (GO name or material name)
_FUNC_KEYWORDS_BY_TK: dict[str, tuple[str, ...]] = {
    "tile_telin": (
        "tel", "portal", "stair", "louti", "jiti", "jieti", "step", "ladder",
        "didong", "updown", "door", "gate", "tunnel",
        "entrance", "exit", "nopass", "patch", "hole", "groundhole", "hatch", "manhole",
        "well", "escal", "elev", "lift", "chuan", "arrow", "jiantou",
        "passage", "vent", "metro", "subway", "drain", "sewer", "arch",
        "cave", "rift", "warp", "mirror", "rukou", "chukou", "keng", "dianti",
        "futi", "tongdao", "suidao", "chuansong", "jinjing", "jinggai",
    ),
    "tile_telout": (
        "tel", "portal", "stair", "louti", "jiti", "jieti", "step", "ladder",
        "didong", "updown", "door", "gate", "tunnel",
        "entrance", "exit", "nopass", "patch", "hole", "groundhole", "hatch", "manhole",
        "well", "escal", "elev", "lift", "chuan", "arrow", "jiantou",
        "passage", "vent", "metro", "subway", "drain", "sewer", "arch",
        "cave", "rift", "warp", "mirror", "rukou", "chukou", "keng", "dianti",
        "futi", "tongdao", "suidao", "chuansong", "jinjing", "jinggai",
    ),
    "tile_stairs": (
        "stair", "louti", "jiti", "jieti", "step", "ramp", "slope", "tizi", "bridge", "ladder",
    ),
    "tile_hole": (
        "hole", "groundhole", "traphole", "keng", "pit", "trap", "xianjing", "shaft", "well",
        "abyss", "chasm", "drain", "crack", "void", "dong", "xuanwo", "skylight",
        "hatch", "drop", "cliff", "trench", "sink", "updown",
    ),
    "tile_woodrd": (
        "wood", "trap", "xianjing", "bridge", "plank", "board", "qiao", "mu", "hole", "keng",
    ),
    "tile_icestr": (
        "ice", "bing", "snow", "frost", "glacier", "slide", "icegird", "icegrid",
    ),
    "tile_icetur_lb": ("ice", "bing", "snow", "frost", "turn", "corner", "icegird", "icegrid"),
    "tile_icetur_lt": ("ice", "bing", "snow", "frost", "turn", "corner", "icegird", "icegrid"),
    "tile_icetur_rb": ("ice", "bing", "snow", "frost", "turn", "corner", "icegird", "icegrid"),
    "tile_icetur_rt": ("ice", "bing", "snow", "frost", "turn", "corner", "icegird", "icegrid"),
    "tile_balloon": ("balloon", "high", "deck", "float", "platform", "air"),
    "tile_balloon_fbd": ("balloon", "cube", "spin", "blackspin", "high", "deck", "float"),
    "tile_rabbithole_in_1": ("entrance", "hole", "rabbit", "burrow", "tunnel", "dong"),
    "tile_rabbithole_out_1": ("hole", "exit", "rabbit", "burrow", "tunnel", "dong"),
    "tile_rabbithole_out_2": ("hole", "exit", "rabbit", "burrow", "tunnel", "dong"),
    "tile_sandrope": ("sand", "rope", "bridge", "cable", "suodao", "qiao", "tunnel"),
    "tile_sandrope_2": ("sand", "rope", "bridge", "cable", "suodao", "qiao", "tunnel"),
    "tile_passable_wall": ("high", "wall", "bridge", "walk", "pass", "chengqiang", "tai"),
    "tile_quicksand": ("sand", "quicksand", "liusha", "dune", "pit", "flowsand"),
    "tile_grvtybtn": ("anniu", "button", "btn", "switch", "grvty", "gravity", "patch", "up", "down"),
}

_RAW_ID_BAD_RE = re.compile(
    r"\b(?:act\d+[a-z0-9_]*|rogue\d+[a-z0-9_\-]*|level_[a-z0-9_\-]+|main_\d+)\b",
    re.IGNORECASE,
)

# Priority order when choosing canonical primary source across duplicate activities
_SECONDARY_SERIES_PREFIXES: tuple[str, ...] = (
    "hard",
    "crisis_v2",
    "rune",
    "recalrune",
    "memory",
    "legion",
    "campaign",
    "training",
    "weekly",
    "promote",
)


# ---------------------------------------------------------------------------
# Atomic File & Content-Hash Helpers (Race-Free With Parallel Shards)
# ---------------------------------------------------------------------------

def _replace_atomic(tmp: Path, dest: Path, *, content_hashed: bool = False) -> None:
    """Cross-platform atomic replace with brief retry for transient Windows file locks."""
    last_err: OSError | None = None
    for attempt in range(8):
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


def _atomic_write_bytes(dest: Path, data: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size == len(data):
        return
    tmp = dest.parent / f".tmp_s1_{os.getpid()}_{dest.name}"
    tmp.write_bytes(data)
    _replace_atomic(tmp, dest, content_hashed=True)


def _atomic_write_json(dest: Path, payload: Any) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    tmp = dest.parent / f".tmp_s1_{os.getpid()}_{dest.name}"
    tmp.write_bytes(raw)
    _replace_atomic(tmp, dest, content_hashed=False)


def _atomic_save_png(img: Image.Image, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.parent / f".tmp_s1_{os.getpid()}_{dest.name}"
    img.save(tmp, format="PNG")
    _replace_atomic(tmp, dest, content_hashed=False)


def _safe_id(raw: str, max_len: int = 96) -> str:
    s = re.sub(r"[^A-Za-z0-9_\-]+", "_", str(raw or "")).strip("_")
    s = re.sub(r"_{3,}", "__", s)
    return (s or "item")[:max_len]


# ---------------------------------------------------------------------------
# Official Chinese Stage & Activity Metadata Resolver
# ---------------------------------------------------------------------------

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


def _clean_activity_title(name: str) -> str:
    s = str(name or "").strip()
    s = re.sub(r"[·•・]\s*复刻$", "", s).strip()
    s = re.sub(r"\s*复刻$", "", s).strip()
    return s


def classify_series(logical_name: str) -> str:
    parts = logical_name.replace("\\", "/").lower().split("/")
    # Handle both gamedata/levels/... and scenes/...
    if "levels" in parts:
        i = parts.index("levels")
        parts = parts[i + 1 :]
    elif "scenes" in parts:
        i = parts.index("scenes")
        parts = parts[i + 1 :]
    if len(parts) < 2:
        return "misc"
    top, sub = parts[0], parts[1]
    fname = parts[-1]
    if top == "activities":
        return sub
    if top == "obt":
        if sub == "main":
            m = re.search(r"_(?:main|sub|tough)_(\d+)-", fname)
            if m:
                return f"main_{int(m.group(1)):02d}"
            return "main_other"
        if sub == "roguelike":
            return parts[2] if len(parts) > 3 else "ro_other"
        if sub == "sandbox":
            return parts[2] if len(parts) > 3 else "sandbox_other"
        return sub
    return top


class ChineseStageResolver:
    """Resolves ANY live or historical level path to official Chinese activity & stage labels.

    Guarantees zero raw `actXXside` / `rogueX` / `main_XX` / `level_*` leakage in UI strings,
    and works cleanly even on fresh installs where optional client_data JSON tables are absent.
    """

    def __init__(
        self,
        reader: CatalogReader,
        index: ResourceIndex,
        objects: ObjectReader,
        db_path: Path,
    ) -> None:
        self.series_cn: dict[str, str] = dict(SERIES_CN_FALLBACK)

        # Mainline chapters 0..17 (optional table)
        ch_doc = _load_client_json("chapter_table.json")
        ch_table = _get_field(ch_doc, "Chapters", "chapters") or {}
        if isinstance(ch_table, Mapping):
            for cid, ch in ch_table.items():
                if not isinstance(ch, Mapping):
                    continue
                idx_str = str(_get_field(ch, "ChapterIndex", "chapterIndex") or "")
                cname = str(_get_field(ch, "ChapterName", "chapterName") or "").strip()
                m = re.search(r"(\d+)", idx_str or str(cid))
                if m and cname:
                    self.series_cn[f"main_{int(m.group(1)):02d}"] = f"主线 · {cname}"

        # Zones (optional table)
        z_doc = _load_client_json("zone_table.json")
        zones = _get_field(z_doc, "Zones", "zones") or {}
        self.zone_cn: dict[str, str] = {}
        if isinstance(zones, Mapping):
            for zid, z in zones.items():
                if not isinstance(z, Mapping):
                    continue
                z1 = str(_get_field(z, "ZoneNameFirst", "zoneNameFirst") or "").strip()
                z2 = str(_get_field(z, "ZoneNameSecond", "zoneNameSecond") or "").strip()
                ztitle = str(_get_field(z, "ZoneNameTitleCurrent", "zoneNameTitleCurrent") or "").strip()
                if z2:
                    self.zone_cn[str(zid)] = z2
                elif z1:
                    self.zone_cn[str(zid)] = z1
                elif ztitle:
                    self.zone_cn[str(zid)] = ztitle
                m_main = re.match(r"^main_(\d+)$", str(zid).lower())
                if m_main and (z2 or z1):
                    num = int(m_main.group(1))
                    self.series_cn[f"main_{num:02d}"] = f"主线第{num}章 · {z2 or z1}"

        # Activity BasicInfo (optional table; SERIES_CN_FALLBACK + OFFICIAL_THEMES cover fresh installs)
        act_doc = _load_client_json("activity_table.json")
        act_basic = _get_field(act_doc, "BasicInfo", "basicInfo") or {}
        if isinstance(act_basic, Mapping):
            for aid, info in act_basic.items():
                if not isinstance(info, Mapping):
                    continue
                nm = _clean_activity_title(str(_get_field(info, "Name", "name") or ""))
                if not nm:
                    continue
                aid_l = str(aid).lower()
                self.series_cn[aid_l] = nm
                if aid_l.endswith("sre"):
                    base_side = aid_l[:-3] + "side"
                    self.series_cn.setdefault(base_side, nm)
                if aid_l.endswith("re"):
                    base_act = aid_l[:-2]
                    self.series_cn.setdefault(base_act, nm)

        # OFFICIAL_THEMES canonical series Chinese names (always available offline!)
        for _cid, meta in OFFICIAL_THEMES.items():
            ser = str(meta.get("series_id") or "").lower()
            aname = _clean_activity_title(str(meta.get("activity_name") or ""))
            if ser and aname and not _RAW_ID_BAD_RE.search(aname):
                self.series_cn.setdefault(ser, aname)

        # Stage metadata indexed by normalized level_rel (`activities/act23side/level_act23side_08`)
        # and by stem (`level_act23side_08`)
        self.stage_by_rel: dict[str, dict[str, str]] = {}
        self.stage_by_stem: dict[str, dict[str, str]] = {}

        st_doc = _load_client_json("stage_table.json")
        stages = _get_field(st_doc, "Stages", "stages") or {}
        if not stages:
            # Fallback: decode Torappu.StageTable directly from resources.sqlite via TableReader!
            try:
                st_asset_name = _find_excel_asset_name(db_path, "stage_table")
                if st_asset_name:
                    raw_st = objects.text(index.asset(st_asset_name))
                    st_parser = TableReader(memoryview(raw_st)[128:], reader.schema)
                    try:
                        st_decoded = st_parser.object(
                            st_parser.indirect(0),
                            "Torappu.StageTable",
                            "stage_table",
                            {"stages"},
                        )
                        stages = st_decoded.get("stages") or {}
                    finally:
                        st_parser.close()
            except Exception as exc:
                print(f"[warn] stage_table decode from resources.sqlite failed: {exc}", file=sys.stderr)

        if isinstance(stages, Mapping):
            for sid, st in stages.items():
                if not isinstance(st, Mapping):
                    continue
                lid = str(_get_field(st, "LevelId", "levelId") or "").strip().replace("\\", "/").lower()
                if not lid:
                    continue
                code = str(_get_field(st, "Code", "code") or "").strip()
                name = str(_get_field(st, "Name", "name") or "").strip()
                zid = str(_get_field(st, "ZoneId", "zoneId") or "").strip()
                act_cn = self.zone_cn.get(zid, "")
                rec = {
                    "stage_id": str(sid),
                    "stage_code": code,
                    "stage_name": name,
                    "activity_cn": _clean_activity_title(act_cn),
                }
                # Prefer normal (non-hard/#f#) stage records over challenge duplicates
                if lid not in self.stage_by_rel or "#f#" not in str(sid):
                    self.stage_by_rel[lid] = rec
                stem = lid.split("/")[-1]
                if stem not in self.stage_by_stem or "#f#" not in str(sid):
                    self.stage_by_stem[stem] = rec

        # Roguelike topic table (ro1..ro6 + every roguelike stage code & Chinese name, e.g. 授法!)
        try:
            rl_name = _find_excel_asset_name(db_path, "roguelike_topic_table")
            if rl_name:
                rl_asset = index.asset(rl_name)
                raw_rl = objects.text(rl_asset)
                rl_parser = TableReader(memoryview(raw_rl)[128:], reader.schema)
                try:
                    rl_doc = rl_parser.object(
                        rl_parser.indirect(0),
                        "Torappu.RoguelikeTopicTable",
                        "roguelike_topic",
                        {"topics", "details"},
                    )
                finally:
                    rl_parser.close()
                for tk, tv in (rl_doc.get("topics") or {}).items():
                    m = re.match(r"rogue_(\d+)", str(tk))
                    if m and isinstance(tv, Mapping) and tv.get("name"):
                        self.series_cn[f"ro{m.group(1)}"] = str(tv["name"]).strip()
                for rk, rv in (rl_doc.get("details") or {}).items():
                    m = re.match(r"rogue_(\d+)", str(rk))
                    topic_cn = self.series_cn.get(f"ro{m.group(1)}" if m else "", "集成战略")
                    if not isinstance(rv, Mapping):
                        continue
                    for sid, st in (rv.get("stages") or {}).items():
                        if not isinstance(st, Mapping):
                            continue
                        lid = str(st.get("levelId") or "").strip().replace("\\", "/").lower()
                        if not lid:
                            continue
                        rec = {
                            "stage_id": str(sid),
                            "stage_code": str(st.get("code") or "").strip(),
                            "stage_name": str(st.get("name") or "").strip(),
                            "activity_cn": topic_cn,
                        }
                        self.stage_by_rel[lid] = rec
                        self.stage_by_stem[lid.split("/")[-1]] = rec
        except Exception as exc:
            print(f"[warn] roguelike_topic_table decode failed: {exc}", file=sys.stderr)

        # Climb tower / legion stages (optional table)
        ct_doc = _load_client_json("climb_tower_table.json")
        ct_levels = _get_field(ct_doc, "Levels", "levels") or {}
        if isinstance(ct_levels, Mapping):
            for sid, lv in ct_levels.items():
                if not isinstance(lv, Mapping):
                    continue
                lid = str(_get_field(lv, "LevelId", "levelId") or "").strip().replace("\\", "/").lower()
                if not lid:
                    continue
                rec = {
                    "stage_id": str(sid),
                    "stage_code": str(_get_field(lv, "Code", "code") or "").strip(),
                    "stage_name": str(_get_field(lv, "Name", "name") or "").strip(),
                    "activity_cn": "保全派驻",
                }
                self.stage_by_rel.setdefault(lid, rec)
                self.stage_by_stem.setdefault(lid.split("/")[-1], rec)

        # OFFICIAL_THEMES stage code/name fallback for historical stages
        for _cid, meta in OFFICIAL_THEMES.items():
            lid = str(meta.get("level_id") or "").lower()
            stem = lid if lid.startswith("level_") else f"level_{lid}"
            aname = _clean_activity_title(str(meta.get("activity_name") or ""))
            oc = str(meta.get("official_code") or "").strip()
            on = str(meta.get("official_name") or "").strip()
            if stem and aname:
                self.stage_by_stem.setdefault(
                    stem,
                    {
                        "stage_id": str(meta.get("stage_id") or lid),
                        "stage_code": oc,
                        "stage_name": on,
                        "activity_cn": aname,
                    },
                )

    def resolve(self, level_rel: str, series_id: str) -> dict[str, str]:
        """Return `{source_activity, source_stage_id, source_stage_code, source_stage_name, label}`."""
        rel_norm = level_rel.replace("\\", "/").lower()
        rel_norm = re.sub(r"^gamedata/levels/", "", rel_norm)
        rel_norm = re.sub(r"^scenes/", "", rel_norm)
        rel_norm = re.sub(r"/[^/]+\.ab$", "", rel_norm)
        stem = rel_norm.split("/")[-1]
        ser = series_id.lower()

        info = self.stage_by_rel.get(rel_norm) or self.stage_by_stem.get(stem) or {}
        stage_id = str(info.get("stage_id") or stem.removeprefix("level_")).strip()
        stage_code = str(info.get("stage_code") or "").strip()
        stage_name = str(info.get("stage_name") or "").strip()
        act_cn = str(info.get("activity_cn") or "").strip()

        # Prefer canonical series Chinese title when activity_cn is blank or raw
        ser_cn = self.series_cn.get(ser, "")
        if not act_cn or _RAW_ID_BAD_RE.search(act_cn):
            act_cn = ser_cn
        elif ser.startswith("act") and ser_cn and ser_cn != act_cn:
            # For sidestories, prefer official event title over sub-zone subtitle
            act_cn = ser_cn
        elif ser.startswith("ro") and ser_cn:
            act_cn = ser_cn

        if not act_cn or _RAW_ID_BAD_RE.search(act_cn):
            m_main = re.match(r"main_(\d+)", ser)
            if m_main:
                act_cn = f"主线第{int(m_main.group(1))}章"
            elif ser.startswith("ro"):
                act_cn = "集成战略"
            elif ser.startswith("sandbox"):
                act_cn = "生息演算"
            else:
                act_cn = "特别行动"

        if _RAW_ID_BAD_RE.search(stage_name):
            stage_name = ""

        # Compose clean Chinese display label
        if stage_name and stage_name != act_cn:
            label = f"{act_cn} · {stage_name}"
        elif stage_code and not _RAW_ID_BAD_RE.search(stage_code):
            label = f"{act_cn} · {stage_code}"
        else:
            label = act_cn

        return {
            "source_activity": act_cn,
            "source_stage_id": stage_id,
            "source_stage_code": stage_code,
            "source_stage_name": stage_name,
            "label": label,
            "series_id": ser,
            "stage_stem": stem.removeprefix("level_"),
        }


# ---------------------------------------------------------------------------
# Fast CAB + SQL Theme Directory Resolver & Bounded AB Cache Manager
# ---------------------------------------------------------------------------

class ThemeDirResolver:
    def __init__(
        self,
        sql_scene_themes: Mapping[str, set[str]],
        *,
        ab_win_root: Path,
        hist_ab_root: Path,
        cab_index_path: Path | None = None,
    ) -> None:
        self.sql_scene_themes = sql_scene_themes
        self.ab_win_root = ab_win_root.resolve()
        self.hist_ab_root = hist_ab_root.resolve()
        self.cab_to_dir: dict[str, Path] = {}
        if cab_index_path is not None and cab_index_path.is_file():
            try:
                doc = json.loads(cab_index_path.read_text(encoding="utf-8"))
                for cab, info in (doc.get("cabs") or {}).items():
                    rel = str(info.get("rel") or "").replace("\\", "/")
                    m = re.match(r"arts/maps/([^/]+)/", rel)
                    if m:
                        tdir = self.ab_win_root / "arts" / "maps" / m.group(1)
                        if tdir.is_dir():
                            self.cab_to_dir[cab.lower()] = tdir
            except Exception:
                pass

        # Historical Android arts/maps directories (map_gobi, map_mazerelic, map_rpgmode, etc.)
        self.hist_map_dirs: list[Path] = []
        hist_maps = self.hist_ab_root / "Android" / "arts" / "maps"
        if hist_maps.is_dir():
            for d in sorted(hist_maps.iterdir()):
                if d.is_dir():
                    self.hist_map_dirs.append(d)
                    for abp in d.rglob("*.ab"):
                        try:
                            head = abp.read_bytes()[:4096].lower()
                            for m in re.finditer(rb"cab-[0-9a-f]{32}", head):
                                self.cab_to_dir[m.group(0).decode("ascii")] = d
                        except Exception:
                            pass

        self.common_dir = self.ab_win_root / "arts" / "maps" / "common"

    def resolve_dirs(self, scene_ab: Path, scene_env: Any, scene_rel_sql: str | None = None) -> list[Path]:
        dirs: list[Path] = []
        seen: set[Path] = set()

        def _add(p: Path) -> None:
            rp = p.resolve()
            if rp.is_dir() and rp not in seen and rp.name != "common":
                seen.add(rp)
                dirs.append(rp)

        # 1. Exact SQL dependencies (instant for live stages!)
        if scene_rel_sql and scene_rel_sql in self.sql_scene_themes:
            for tname in sorted(self.sql_scene_themes[scene_rel_sql]):
                _add(self.ab_win_root / "arts" / "maps" / tname)

        # 2. Exact Unity external CAB refs (instant for historical & live stages!)
        for asset in scene_env.assets:
            for ext in getattr(asset, "externals", []):
                bn = Path(getattr(ext, "path", "") or "").name.lower()
                if bn in self.cab_to_dir:
                    _add(self.cab_to_dir[bn])

        # 3. For historical scenes with unresolved materials, include historical arts/maps dirs
        if not dirs and self.hist_ab_root.is_dir() and scene_ab.resolve().is_relative_to(self.hist_ab_root):
            for hd in self.hist_map_dirs:
                _add(hd)

        # 4. Always place arts/maps/common LAST so theme-specific bundles take priority
        if self.common_dir.is_dir():
            dirs.append(self.common_dir.resolve())
        return dirs


def _trim_ab_cache(max_entries: int = 80) -> None:
    """Keep process-global UnityPy AB cache bounded so RAM stays well under budget."""
    if len(_AB_ASSET_CACHE) <= max_entries:
        return
    # Keep common bundles (always needed), evict oldest theme bundles
    to_drop: list[Path] = []
    for k in list(_AB_ASSET_CACHE.keys()):
        if "arts/maps/common" not in str(k).replace("\\", "/"):
            to_drop.append(k)
            if len(_AB_ASSET_CACHE) - len(to_drop) <= max_entries // 2:
                break
    for k in to_drop:
        _AB_ASSET_CACHE.pop(k, None)


# ---------------------------------------------------------------------------
# Rotation-Invariant Geometry + Material Content Hashing & Asset Publishing
# ---------------------------------------------------------------------------

def _canonical_geom_hash(
    local_pos: Sequence[tuple[float, float, float]],
    uvs: Sequence[tuple[float, float]],
    tris: Sequence[tuple[int, int, int]],
    *,
    rotation_invariant: bool,
) -> str:
    """Compute stable geometry hash (optionally invariant under 90/180/270 deg XY rotations)."""
    rots = (0, 1, 2, 3) if rotation_invariant else (0,)
    best_digest: str | None = None
    n_v = len(local_pos)
    n_t = len(tris)
    for rot in rots:
        pts: list[tuple[int, int, int, int, int]] = []
        for idx, (x, y, z) in enumerate(local_pos):
            if rot == 0:
                rx, ry = x, y
            elif rot == 1:
                rx, ry = -y, x
            elif rot == 2:
                rx, ry = -x, -y
            else:
                rx, ry = y, -x
            u, v = uvs[idx] if idx < len(uvs) else (0.0, 0.0)
            pts.append((
                int(round(rx * 50.0)),
                int(round(ry * 50.0)),
                int(round(z * 50.0)),
                int(round((u % 1.0) * 50.0)),
                int(round((v % 1.0) * 50.0)),
            ))
        pts.sort()
        h = hashlib.sha1()
        h.update(f"v={n_v}|t={n_t}|".encode("ascii"))
        for p in pts:
            h.update(f"{p[0]},{p[1]},{p[2]},{p[3]},{p[4]};".encode("ascii"))
        dig = h.hexdigest()[:12]
        if best_digest is None or dig < best_digest:
            best_digest = dig
    return best_digest or "000000000000"


def _publish_material_assets(
    mat_spec: Mapping[str, Any],
    scratch_stage_dir: Path,
    assets_out_dir: Path,
    published_tex_cache: dict[str, str],
) -> tuple[dict[str, Any], str]:
    """Copy all referenced material textures into content-hashed `skin_variants/assets/`.

    Returns `(rewritten_material_spec, mat_content_hash)` with all paths relative to `skin_variants/`.
    """
    out_mat = copy.deepcopy(dict(mat_spec))
    for k in _TEX_PATH_KEYS:
        rel = out_mat.get(k)
        if not rel or not isinstance(rel, str):
            continue
        src = (scratch_stage_dir / rel).resolve()
        if not src.is_file():
            out_mat.pop(k, None)
            continue
        src_key = str(src)
        rel_pub = published_tex_cache.get(src_key)
        if rel_pub is None:
            raw = src.read_bytes()
            sha = hashlib.sha1(raw).hexdigest()[:10]
            stem = _sanitize_stem(src.stem, max_len=36)
            fname = f"{stem}_{sha}.png"
            dst = assets_out_dir / fname
            _atomic_write_bytes(dst, raw)
            rel_pub = f"assets/{fname}"
            published_tex_cache[src_key] = rel_pub
        out_mat[k] = rel_pub
    mat_hash = hashlib.sha1(
        json.dumps(out_mat, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:10]
    return out_mat, mat_hash


def _publish_arkm_asset(
    go_name: str,
    local_pos: Sequence[tuple[float, float, float]],
    nrm: Sequence[tuple[float, float, float]],
    uvs: Sequence[tuple[float, float]],
    tris: Sequence[tuple[int, int, int]],
    scratch_dir: Path,
    assets_out_dir: Path,
) -> tuple[str, str]:
    """Write `.arkm` into content-hashed `skin_variants/assets/` atomically; return `(rel_path, sha10)`."""
    scratch_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = scratch_dir / f"mesh_{os.getpid()}.arkm"
    ema._write_arkm(tmp_path, list(local_pos), list(nrm), list(uvs), list(tris))
    raw = tmp_path.read_bytes()
    sha = hashlib.sha1(raw).hexdigest()[:10]
    stem = _sanitize_stem(go_name, max_len=32)
    fname = f"{stem}_{sha}.arkm"
    dst = assets_out_dir / fname
    _atomic_write_bytes(dst, raw)
    return f"assets/{fname}", sha


def _mesh_uv_has_emission(
    em_path: Path,
    uvs: Sequence[tuple[float, float]],
    em_cache: dict[str, Any],
) -> bool:
    if not uvs or not em_path.is_file():
        return False

    key = str(em_path)
    cached = em_cache.get(key)
    if cached is None:
        with Image.open(em_path) as im:
            arr = np.asarray(im.convert("RGB"), dtype=np.uint8)
            cached = (arr.shape[1], arr.shape[0], arr.max(axis=2))
            em_cache[key] = cached
    w, h, max_ch = cached
    uv_arr = np.asarray(uvs, dtype=np.float32)
    us = uv_arr[:, 0] % 1.0
    vs = uv_arr[:, 1] % 1.0
    xs = np.clip((us * (w - 1)).astype(np.int32), 0, w - 1)
    ys = np.clip(((1.0 - vs) * (h - 1)).astype(np.int32), 0, h - 1)
    vals = max_ch[ys, xs]
    return bool(vals.size > 0 and int(vals.max()) >= 24)


# ---------------------------------------------------------------------------
# Stage Scene Targeted Cell-Mesh Inspector
# ---------------------------------------------------------------------------

def _is_generic_floor_name(go_low: str) -> bool:
    if _has_any_strong_functional_keyword(go_low):
        return False
    for pref in _GENERIC_FLOOR_STEMS:
        if go_low.startswith(pref) or pref in go_low:
            return True
    return False


def _has_tk_functional_keyword(tk: str, go_low: str, mat_low: str) -> bool:
    kws = _FUNC_KEYWORDS_BY_TK.get(tk) or ()
    for kw in kws:
        if kw in go_low or kw in mat_low:
            return True
    return False


def _has_any_strong_functional_keyword(go_low: str) -> bool:
    strong = (
        "stair", "louti", "jiti", "jieti", "step", "ladder", "didong", "updown",
        "hole", "groundhole", "traphole", "keng", "pit", "trap", "xianjing",
        "tel", "portal", "door", "gate", "tunnel", "entrance", "exit", "ice",
        "balloon", "rabbit", "wood", "rope", "bridge", "button", "anniu",
        "switch", "patch", "nopass", "arrow", "manhole", "well", "drain",
        "grate", "lift", "elev", "escal", "hatch", "vent", "chuan", "skylight",
        "trench", "blackspin",
    )
    return any(k in go_low for k in strong)


def _is_noise_scenery_name(tk: str, go_low: str) -> bool:
    if tk in ("tile_sandrope", "tile_sandrope_2") and ("cable" in go_low or "rope" in go_low):
        return False
    if _has_any_strong_functional_keyword(go_low):
        return False
    if re.search(r"(?:^|_)zhu\d", go_low):
        return True
    return any(nk in go_low for nk in _NOISE_GO_KEYWORDS)


def inspect_stage_for_skins(
    *,
    scene_ab: Path,
    level_rel: str,
    series_id: str,
    target_tks_hint: set[str],
    leveldata_grid: list[list[str]] | None,
    stage_meta: dict[str, str],
    theme_resolver: ThemeDirResolver,
    scene_rel_sql: str | None,
    scratch_root: Path,
    assets_out_dir: Path,
    published_tex_cache: dict[str, str],
    em_cache: dict[str, Any],
) -> list[dict[str, Any]]:
    """Inspect ONLY meshes touching target functional cells in one Unity scene `.ab`.

    Returns a list of raw candidate records (each tagged `status="confirmed"|"ambiguous"`).
    """
    senv = UnityPy.load(str(scene_ab))
    scene_asset = max(
        senv.assets,
        key=lambda a: sum(1 for o in a.objects.values() if o.type.name == "GameObject"),
    )
    by_pid: dict[int, Any] = {o.path_id: o for o in scene_asset.objects.values()}
    scene_local_meshes: dict[int, Any] = {
        o.path_id: o for o in scene_asset.objects.values() if o.type.name == "Mesh"
    }
    shared_bundle_meshes: dict[int, Any] = {}
    for asset in senv.assets:
        if asset is scene_asset:
            continue
        for o in asset.objects.values():
            if o.type.name == "Mesh":
                shared_bundle_meshes[o.path_id] = o

    # Step 1: Build GameObject & Transform hierarchy
    go_by_pid: dict[int, dict[str, Any]] = {}
    tf_by_pid: dict[int, dict[str, Any]] = {}
    go_to_tf: dict[int, int] = {}
    tf_to_go: dict[int, int] = {}

    for o in senv.objects:
        if o.type.name == "GameObject":
            d = o.read_typetree()
            go_by_pid[o.path_id] = d
            for c in d.get("m_Component") or []:
                cp = int(c["component"]["m_PathID"])
                co = by_pid.get(cp)
                if co and co.type.name == "Transform":
                    go_to_tf[o.path_id] = cp
                    tf_to_go[cp] = o.path_id
        elif o.type.name == "Transform":
            tf_by_pid[o.path_id] = o.read_typetree()

    world_mat_cache: dict[int, list[list[float]]] = {}
    active_cache: dict[int, bool] = {}
    force_active_go_pids: set[int] = set()

    def is_go_active(go_pid: int) -> bool:
        if go_pid in active_cache:
            return active_cache[go_pid]
        go = go_by_pid.get(go_pid)
        if not go or (not go.get("m_IsActive", 1) and go_pid not in force_active_go_pids):
            active_cache[go_pid] = False
            return False
        tf = tf_by_pid.get(go_to_tf.get(go_pid, 0))
        fp = int((tf.get("m_Father") or {}).get("m_PathID", 0)) if tf else 0
        res = is_go_active(tf_to_go[fp]) if (fp and fp in tf_to_go) else True
        active_cache[go_pid] = res
        return res

    def get_world_matrix(tf_pid: int) -> list[list[float]]:
        if tf_pid in world_mat_cache:
            return world_mat_cache[tf_pid]
        tf = tf_by_pid.get(tf_pid)
        if not tf:
            return [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
        lm = _trs_mat4(tf)
        fp = int((tf.get("m_Father") or {}).get("m_PathID", 0))
        wm = _mat4_mul(get_world_matrix(fp), lm) if (fp and fp in tf_by_pid) else lm
        world_mat_cache[tf_pid] = wm
        return wm

    # Step 2: Read authoritative Map grid (`Map._tiles._tiles`) + cross-overlay LevelData
    map_w = map_h = 0
    cells: dict[tuple[int, int], dict[str, Any]] = {}
    for go_pid, go in go_by_pid.items():
        if go.get("m_Name") != "Map":
            continue
        for c in go.get("m_Component") or []:
            co = by_pid.get(int(c["component"]["m_PathID"]))
            if not co or co.type.name != "MonoBehaviour":
                continue
            try:
                mb = co.read_typetree()
            except Exception:
                continue
            ts = mb.get("_tiles")
            if isinstance(ts, dict) and "_tiles" in ts:
                map_w = int(ts.get("_width", 0))
                map_h = int(ts.get("_height", 0))
                for idx, ref in enumerate(ts.get("_tiles") or []):
                    r, col = divmod(idx, map_w)
                    tpid = int(ref.get("m_PathID", 0)) if isinstance(ref, dict) else 0
                    if tpid not in by_pid:
                        continue
                    tmb = by_pid[tpid].read_typetree()
                    tgo_pid = int((tmb.get("m_GameObject") or {}).get("m_PathID", 0))
                    ttf = tf_by_pid.get(go_to_tf.get(tgo_pid, 0)) or {}
                    lp = ttf.get("m_LocalPosition") or {}
                    tk = str(tmb.get("_tileKey") or "tile_empty")
                    cells[(r, col)] = {
                        "row": r,
                        "col": col,
                        "tile_key": tk,
                        "world_x": col - (map_w - 1) * 0.5,
                        "world_y": r - (map_h - 1) * 0.5,
                        "world_z": float(lp.get("z", 0.0)),
                    }
                break

    if not cells or map_w <= 0 or map_h <= 0:
        return []

    # Overlay authoritative LevelData tileKey when dimensions match (LevelData row 0 = North = unity map_h - 1)
    if leveldata_grid and len(leveldata_grid) == map_h and len(leveldata_grid[0]) == map_w:
        for ld_r in range(map_h):
            ur = map_h - 1 - ld_r
            row_tks = leveldata_grid[ld_r]
            for c in range(map_w):
                ld_tk = row_tks[c]
                if ld_tk in TARGET_TILE_SET and (ur, c) in cells:
                    cells[(ur, c)]["tile_key"] = ld_tk

    target_cells: dict[tuple[int, int], dict[str, Any]] = {
        rc: info
        for rc, info in cells.items()
        if info["tile_key"] in TARGET_TILE_SET
        and (not target_tks_hint or info["tile_key"] in target_tks_hint)
    }
    if not target_cells:
        return []

    # Handle MapSubGraphicHolder (inactive sub-graphic layers covering playable cells)
    mtg_coord_by_go: dict[int, tuple[int, int]] = {}
    active_mtg_coords: set[tuple[int, int]] = set()
    for gpid, gd in go_by_pid.items():
        for c in gd.get("m_Component") or []:
            co = by_pid.get(int(c["component"]["m_PathID"]))
            if not co or co.type.name != "MonoBehaviour":
                continue
            try:
                mb = co.read_typetree()
            except Exception:
                continue
            gp = mb.get("_gridPos")
            if isinstance(gp, dict) and "row" in gp and "col" in gp:
                coord = (int(gp["row"]), int(gp["col"]))
                mtg_coord_by_go[gpid] = coord
                if is_go_active(gpid):
                    active_mtg_coords.add(coord)
                break
    for o in scene_asset.objects.values():
        if o.type.name != "MonoBehaviour":
            continue
        try:
            mb = o.read_typetree()
        except Exception:
            continue
        if "_hideBakeOffset" not in mb or not isinstance(mb.get("_settings"), list):
            continue
        for st in mb.get("_settings") or []:
            if not isinstance(st, dict):
                continue
            pg_pids = [
                int(x.get("m_PathID", 0))
                for x in (st.get("playgroundItems") or [])
                if isinstance(x, dict) and int(x.get("m_PathID", 0)) in go_by_pid
            ]
            if not pg_pids:
                continue
            uncovered = sum(
                1
                for pid in pg_pids
                if (coord := mtg_coord_by_go.get(pid)) is not None
                and coord in cells
                and coord not in active_mtg_coords
            )
            if uncovered >= max(1, int(len(pg_pids) * 0.40)):
                for pid in pg_pids:
                    force_active_go_pids.add(pid)
                for x in st.get("items") or []:
                    if isinstance(x, dict):
                        ipid = int(x.get("m_PathID", 0))
                        if ipid in go_by_pid:
                            force_active_go_pids.add(ipid)
    if force_active_go_pids:
        active_cache.clear()

    # Step 3: Lazy mesh decoder & pass 1 structural scan across all active MeshRenderers
    # We track BOTH generic base-tile usage across ordinary cells AND submeshes near target cells!
    mesh_cache: dict[tuple[int, int], tuple[str, MeshHandler, list[list[tuple[int, int, int]]]]] = {}
    mat_lib: _SceneMaterialLibrary | None = None
    scratch_stage_dir = scratch_root / _safe_id(stage_meta["stage_stem"], 40)

    def ensure_mat_lib() -> _SceneMaterialLibrary:
        nonlocal mat_lib
        if mat_lib is None:
            tdirs = theme_resolver.resolve_dirs(scene_ab, senv, scene_rel_sql)
            mat_lib = _SceneMaterialLibrary(senv, tdirs, scratch_stage_dir / "textures")
        return mat_lib

    def decode_mesh(mfile_id: int, mpid: int):
        ck = (0 if mfile_id == 0 else 1, mpid)
        if ck in mesh_cache:
            return mesh_cache[ck]
        if mfile_id == 0:
            mo = scene_local_meshes.get(mpid)
        else:
            mo = shared_bundle_meshes.get(mpid)
            if mo is None:
                mo = ensure_mat_lib().mesh_obj_by_pid.get(mpid)
        if not mo or mo.type.name != "Mesh":
            return None
        mobj = mo.read()
        mname = str(getattr(mobj, "m_Name", "") or "")
        mh = MeshHandler(mobj)
        mh.process()
        sub_tris = mh.get_triangles()
        mesh_cache[ck] = (mname, mh, sub_tris)
        return mesh_cache[ck]

    # Structural usage counters across the whole map for generic-floor rejection
    sig_ordinary_uses: Counter[tuple[Any, ...]] = Counter()   # tile_road / tile_floor / tile_wall
    sig_lowland_uses: Counter[tuple[Any, ...]] = Counter()    # tile_road / tile_floor only
    sig_forbidden_uses: Counter[tuple[Any, ...]] = Counter()  # tile_forbidden
    sig_target_uses: dict[str, Counter[tuple[Any, ...]]] = defaultdict(Counter)

    # Raw hits near target cells (extracted only for cells in target_cells)
    raw_hits_by_cell: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)

    target_coords_list = [
        (rc, info["tile_key"], info["world_x"], info["world_y"], info["world_z"])
        for rc, info in target_cells.items()
    ]

    for o in scene_asset.objects.values():
        if o.type.name != "MeshRenderer":
            continue
        mr = o.read_typetree()
        if not mr.get("m_Enabled", 1):
            continue
        if int(mr.get("m_CastShadows", 1)) == 3:  # ShadowsOnly
            continue
        go_pid = int((mr.get("m_GameObject") or {}).get("m_PathID", 0))
        if not is_go_active(go_pid):
            continue
        go = go_by_pid.get(go_pid) or {}
        go_name = str(go.get("m_Name") or "")
        gn_low = go_name.lower()
        mat_refs = mr.get("m_Materials") or []
        if not mat_refs:
            continue

        # Quick skip on obvious shadow/ui/lightfog/backdrop names before decoding mesh
        if _should_skip_object(go_name, "", False, False, standalone=True):
            continue

        mf_raw = None
        for c in go.get("m_Component") or []:
            co = by_pid.get(int(c["component"]["m_PathID"]))
            if co and co.type.name == "MeshFilter":
                mf_raw = co.read_typetree()
                break
        if not mf_raw:
            continue
        mref_mesh = mf_raw.get("m_Mesh") or {}
        mfile_id = int(mref_mesh.get("m_FileID", 0))
        mpid = int(mref_mesh.get("m_PathID", 0))
        if mpid == 0:
            continue

        sbi = mr.get("m_StaticBatchInfo") or {}
        first_sub = int(sbi.get("firstSubMesh", 0))
        sub_cnt = int(sbi.get("subMeshCount", 0))
        is_batched = sub_cnt > 0

        tf_pid = go_to_tf.get(go_pid, 0)
        world_m = None if is_batched else get_world_matrix(tf_pid)
        dec = decode_mesh(mfile_id, mpid)
        if not dec:
            continue
        mesh_name, mh, sub_tris = dec
        if (not is_batched) and mesh_name.startswith("Combined Mesh"):
            continue
        actual_sub_cnt = sub_cnt if is_batched else len(sub_tris)
        if actual_sub_cnt <= 0:
            continue

        norm_m = None if is_batched else _mat3_inv_transpose(world_m)
        flip_winding = (not is_batched) and (_mat4_det3(world_m) < 0.0)
        go_stem = _sanitize_stem(go_name, max_len=24)

        for k in range(actual_sub_cnt):
            s_idx = first_sub + k
            if s_idx >= len(sub_tris):
                break
            raw_tris = sub_tris[s_idx]
            if not raw_tris:
                continue

            # Fast vertex AABB in world space
            vids_set: set[int] = set()
            for i0, i1, i2 in raw_tris:
                vids_set.add(i0)
                vids_set.add(i1)
                vids_set.add(i2)
            xs: list[float] = []
            ys: list[float] = []
            zs: list[float] = []
            for vi in vids_set:
                v = mh.m_Vertices[vi]
                p = (float(v[0]), float(v[1]), float(v[2]))
                if world_m is not None:
                    p = _mat4_point(world_m, p)
                xs.append(p[0])
                ys.append(p[1])
                zs.append(p[2])
            if not xs:
                continue
            min_x, max_x = min(xs), max(xs)
            min_y, max_y = min(ys), max(ys)
            min_z, max_z = min(zs), max(zs)
            sx, sy, sz = max_x - min_x, max_y - min_y, max_z - min_z
            if sx > 3.2 or sy > 3.2:
                continue
            cx, cy, cz = 0.5 * (min_x + max_x), 0.5 * (min_y + max_y), 0.5 * (min_z + max_z)

            mat_pid = int(mat_refs[min(k, len(mat_refs) - 1)].get("m_PathID", 0))
            struct_sig = (
                go_stem,
                mat_pid,
                round(sx, 2),
                round(sy, 2),
                round(sz, 2),
                len(vids_set),
                len(raw_tris),
            )

            # Record usage on nearest cell for generic base-tile fingerprinting
            ci = int(round(cx + (map_w - 1) * 0.5))
            ri = int(round(cy + (map_h - 1) * 0.5))
            owner_cell = cells.get((ri, ci))
            if owner_cell is not None:
                odx = abs(cx - owner_cell["world_x"])
                ody = abs(cy - owner_cell["world_y"])
                if odx <= 0.28 and ody <= 0.28 and min(sx, sy) >= 0.45:
                    otk = owner_cell["tile_key"]
                    if otk in ("tile_road", "tile_floor", "tile_wall"):
                        sig_ordinary_uses[struct_sig] += 1
                        if otk in ("tile_road", "tile_floor"):
                            sig_lowland_uses[struct_sig] += 1
                    elif otk == "tile_forbidden":
                        sig_forbidden_uses[struct_sig] += 1
                    elif otk in TARGET_TILE_SET:
                        sig_target_uses[otk][struct_sig] += 1

            # Check proximity to any target cell
            matched_targets: list[tuple[tuple[int, int], str, float, float, float, float, float]] = []
            for rc, tk, wx, wy, wz in target_coords_list:
                dx = cx - wx
                dy = cy - wy
                if abs(dx) <= 0.48 and abs(dy) <= 0.48:
                    # Elevation sanity check (drop floating canopies & deep foundation walls)
                    if max_z < wz - 0.65:
                        continue
                    if min_z > wz + 0.35:
                        continue
                    matched_targets.append((rc, tk, wx, wy, wz, dx, dy))

            if not matched_targets:
                continue

            # Extract full compact geometry ONLY for submeshes touching target cells!
            remap: dict[int, int] = {}
            pos: list[tuple[float, float, float]] = []
            nrm: list[tuple[float, float, float]] = []
            uvs: list[tuple[float, float]] = []
            tris: list[tuple[int, int, int]] = []
            has_n = bool(mh.m_Normals)
            has_u = bool(mh.m_UV0)
            for i0, i1, i2 in raw_tris:
                tri_idx: list[int] = []
                for vi in (i0, i1, i2):
                    ni = remap.get(vi)
                    if ni is None:
                        ni = len(pos)
                        remap[vi] = ni
                        v = mh.m_Vertices[vi]
                        vp = (float(v[0]), float(v[1]), float(v[2]))
                        if world_m is not None:
                            vp = _mat4_point(world_m, vp)
                        pos.append(vp)
                        if has_n:
                            nv = mh.m_Normals[vi]
                            np_v = (float(nv[0]), float(nv[1]), float(nv[2]))
                            if norm_m is not None:
                                np_v = _mat3_vec_norm(norm_m, np_v)
                            nrm.append(np_v)
                        else:
                            nrm.append((0.0, 0.0, -1.0))
                        if has_u:
                            uv = mh.m_UV0[vi]
                            uvs.append((float(uv[0]), float(uv[1])))
                        else:
                            uvs.append((0.0, 0.0))
                    tri_idx.append(ni)
                if flip_winding:
                    tris.append((tri_idx[0], tri_idx[2], tri_idx[1]))
                else:
                    tris.append((tri_idx[0], tri_idx[1], tri_idx[2]))

            if not pos or not tris:
                continue

            for rc, tk, wx, wy, wz, dx, dy in matched_targets:
                raw_hits_by_cell[rc].append(
                    {
                        "rc": rc,
                        "tk": tk,
                        "wx": wx,
                        "wy": wy,
                        "wz": wz,
                        "go_name": go_name,
                        "gn_low": gn_low,
                        "go_stem": go_stem,
                        "mat_pid": mat_pid,
                        "cast_shadows_raw": int(mr.get("m_CastShadows", 1)),
                        "struct_sig": struct_sig,
                        "pos": pos,
                        "nrm": nrm,
                        "uvs": uvs,
                        "tris": tris,
                        "sx": sx,
                        "sy": sy,
                        "sz": sz,
                        "cx": cx,
                        "cy": cy,
                        "cz": cz,
                        "min_z": min_z,
                        "max_z": max_z,
                        "dx": dx,
                        "dy": dy,
                    }
                )

    if not raw_hits_by_cell:
        return []

    # Step 4: Filter, resolve materials, classify `confirmed` vs `ambiguous`, and build rules
    mlib = ensure_mat_lib()
    stage_candidates: list[dict[str, Any]] = []
    # Deduplicate within the same stage before publishing assets
    stage_seen_sigs: set[tuple[str, tuple[Any, ...]]] = set()

    for rc, cell_hits in sorted(raw_hits_by_cell.items()):
        tk = target_cells[rc]["tile_key"]

        # Filter each hit on this cell for noise, generic floor slabs, water/additive shaders
        surviving: list[dict[str, Any]] = []
        for h in cell_hits:
            sx, sy, sz = h["sx"], h["sy"], h["sz"]
            dx, dy = h["dx"], h["dy"]
            dxy = max(abs(dx), abs(dy))
            gn_low = h["gn_low"]
            go_name = h["go_name"]
            mat_pid = h["mat_pid"]
            sig = h["struct_sig"]

            # 1. Edge railing / corner marker / non-skin scenery filter
            if min(sx, sy) < 0.28 and dxy >= 0.30:
                continue
            if max(sx, sy) < 0.38 and dxy >= 0.30:
                continue
            if max(sx, sy) > 2.60:
                continue
            if _is_noise_scenery_name(tk, gn_low):
                continue

            # 2. Generic base floor/wall rejection (NEVER emit plain floor slabs as skins!)
            ord_uses = sig_ordinary_uses.get(sig, 0)
            low_uses = sig_lowland_uses.get(sig, 0)
            fbd_uses = sig_forbidden_uses.get(sig, 0)
            tgt_uses = sig_target_uses[tk].get(sig, 0)

            if tk == "tile_passable_wall":
                # Passable wall IS a highland walkway; only reject lowland roads/floors & buried slabs
                if low_uses >= 2:
                    continue
                if h["min_z"] - h["wz"] >= 0.25:
                    continue
            else:
                if ord_uses >= 2:
                    continue
                if ord_uses == 1 and tgt_uses <= 1 and _is_generic_floor_name(gn_low):
                    if not _has_any_strong_functional_keyword(gn_low):
                        continue
                if fbd_uses >= 5 and not _has_any_strong_functional_keyword(gn_low):
                    continue

            # 3. Material resolution + water/additive/backdrop checks
            mat_name_raw = ""
            mat_is_trans = False
            if mat_pid in mlib.mat_by_pid:
                md_raw = mlib.mat_by_pid[mat_pid][1]
                mat_name_raw = str(md_raw.get("m_Name") or "")
                flts_raw = dict((md_raw.get("m_SavedProperties") or {}).get("m_Floats") or [])
                rq_raw = int(md_raw.get("m_CustomRenderQueue", -1))
                mat_is_trans = (float(flts_raw.get("_Mode", 0.0)) >= 1.5 or rq_raw >= 2900)
            is_water_sub = mlib.is_water_shader_mat(mat_pid)
            if _should_skip_object(go_name, mat_name_raw, mat_is_trans, is_water_sub, standalone=True):
                continue
            if mlib.is_additive_particle_mat(mat_pid):
                continue
            if _is_backdrop_object(go_name, mat_name_raw) and not _has_any_strong_functional_keyword(gn_low):
                continue

            mat_info = mlib.get_material_info(
                mat_pid,
                prefer_leaf_cutout=False,
                standalone=True,
                is_backdrop=False,
            )
            if not mat_info:
                continue
            mat_name, mat_spec = mat_info

            # Drop unused black emission maps so skins stay on clean dynamic lighting shader
            eff_mat = dict(mat_spec)
            if eff_mat.get("emission_path"):
                em_file = scratch_stage_dir / eff_mat["emission_path"]
                if not _mesh_uv_has_emission(em_file, h["uvs"], em_cache):
                    eff_mat.pop("emission_path", None)
                    eff_mat.pop("emission_color", None)

            h["mat_name"] = mat_name
            h["mat_spec"] = eff_mat
            h["ord_uses"] = ord_uses
            h["fbd_uses"] = fbd_uses
            h["tgt_uses"] = tgt_uses
            surviving.append(h)

        if not surviving:
            continue

        # Classify kind (mesh vs overlay_mesh) for each surviving hit on this cell
        for h in surviving:
            sx, sy, sz = h["sx"], h["sy"], h["sz"]
            gn_low = h["gn_low"]
            blend = str(h["mat_spec"].get("blend_mode") or "opaque").lower()
            is_decal = (
                (sz < 0.045 and (
                    blend in ("cutout", "transparent")
                    or any(k in gn_low for k in ("patch", "nopass", "decal", "arrow", "sign", "mark"))
                    or max(sx, sy) < 0.92
                ))
                or ("patch" in gn_low and sz < 0.08)
                or ("nopass" in gn_low and sz < 0.08)
                or ("decal" in gn_low and sz < 0.08)
                or (blend in ("cutout", "transparent") and sz < 0.06 and sx <= 1.15 and sy <= 1.15)
            )
            h["kind"] = "overlay_mesh" if is_decal else "mesh"

        # Count distinct centered mesh vs overlay_mesh on this cell for overlap detection
        centered_meshes = [
            h for h in surviving
            if h["kind"] == "mesh" and max(abs(h["dx"]), abs(h["dy"])) <= 0.24
        ]
        centered_overlays = [
            h for h in surviving
            if h["kind"] == "overlay_mesh" and max(abs(h["dx"]), abs(h["dy"])) <= 0.24
        ]

        for h in surviving:
            sig_key = (tk, h["struct_sig"])
            if sig_key in stage_seen_sigs:
                continue
            stage_seen_sigs.add(sig_key)

            sx, sy, sz = h["sx"], h["sy"], h["sz"]
            dx, dy = h["dx"], h["dy"]
            dxy = max(abs(dx), abs(dy))
            gn_low = h["gn_low"]
            mat_low = h["mat_name"].lower()
            kind = h["kind"]

            has_tk_kw = _has_tk_functional_keyword(tk, gn_low, mat_low)
            is_gen_name = _is_generic_floor_name(gn_low) and tk not in (
                "tile_passable_wall", "tile_balloon", "tile_balloon_fbd"
            )
            raw_z_off = round(h["min_z"] - h["wz"], 4)
            # Skip towering vertical pillars/arches (>2.0m above ground) without strong functional names
            if kind == "mesh" and raw_z_off < -2.0 and not has_tk_kw:
                continue

            is_stair_like = any(k in gn_low for k in ("stair", "louti", "jiti", "jieti", "didong"))
            if tk == "tile_stairs":
                max_clean_xy = 1.38
            elif tk in ("tile_telin", "tile_telout") and is_stair_like and abs(dx) <= 0.18 and abs(dy) <= 0.18:
                max_clean_xy = 1.42
            else:
                max_clean_xy = 1.32
            clean_center = (abs(dx) <= 0.22 and abs(dy) <= 0.22)

            # Determine status (`confirmed` vs `ambiguous`) with STRICT anti-guessing!
            reasons: list[str] = []
            if kind == "mesh" and raw_z_off < -1.10 and tk in (
                "tile_hole", "tile_telin", "tile_telout", "tile_stairs", "tile_woodrd"
            ):
                reasons.append(f"模型顶端显著高于地面 (z={raw_z_off:+.2f})，可能为立柱/拱门或周边结构")
            if max(sx, sy) > max_clean_xy:
                reasons.append(f"模型尺寸偏大 ({sx:.2f}×{sy:.2f})，可能跨越多格或包含周边结构")
            elif min(sx, sy) < 0.45:
                reasons.append(f"模型占地较小 ({sx:.2f}×{sy:.2f})，可能仅为局部装饰构件")
            if not clean_center:
                reasons.append(f"模型相对格心偏移 ({dx:+.2f}, {dy:+.2f})，可能属于邻格或边缘装饰")

            # Overlap check: multiple distinct 3D meshes on the exact same cell
            if kind == "mesh" and len(centered_meshes) >= 2:
                # Allow if THIS mesh has a strong tk keyword while others don't (e.g. anniu + button on grvtybtn -> keep clearest, mark extra ambiguous unless both have strong tk keywords)
                other_strong = [
                    oh for oh in centered_meshes
                    if oh is not h and _has_tk_functional_keyword(tk, oh["gn_low"], oh["mat_name"].lower())
                ]
                if not has_tk_kw:
                    reasons.append("该格存在多个重叠模型，且当前模型缺少明确功能命名")
                elif other_strong and tk != "tile_grvtybtn":
                    reasons.append("该格存在多个重叠 3D 模型，需核对缩略图确定主外观")

            if kind == "overlay_mesh" and len(centered_overlays) >= 2 and not has_tk_kw:
                reasons.append("该格存在多个重叠贴花层，需人工确认")

            # Specificity / anti-generic-floor proof check
            if not reasons:
                proof_kw = has_tk_kw and (not is_gen_name)
                proof_multi_exclusive = (
                    h["tgt_uses"] >= 2
                    and h["ord_uses"] == 0
                    and h["fbd_uses"] <= 1
                    and not is_gen_name
                )
                proof_deep_3d = (
                    tk in ("tile_hole", "tile_telin", "tile_telout", "tile_stairs", "tile_woodrd")
                    and sz >= 0.30
                    and h["ord_uses"] == 0
                    and h["fbd_uses"] <= 3
                    and not is_gen_name
                    and not any(g in gn_low for g in ("cube", "box", "block", "wall", "obj", "obejct"))
                )
                # Extra guard: generic name on single cell or shared with forbidden border
                if h["fbd_uses"] >= 2 and not has_tk_kw:
                    reasons.append("该模型同时出现在多处禁区边缘，可能为通用场景构件而非专属地块外观")
                elif is_gen_name:
                    reasons.append("模型名称为常规地形块命名，需核对缩略图确认是否含专属功能图案")
                elif not (proof_kw or proof_multi_exclusive or proof_deep_3d):
                    reasons.append("仅单格出现且名称/几何特征不够明确，需人工确认是否为该功能地块专属外观")

            status = "confirmed" if not reasons else "ambiguous"
            reason_str = "；".join(reasons)

            # Build local vertices centered at cell (wx, wy) when centered, or mesh center (cx, cy) when off-center
            ref_x = h["wx"] if clean_center else h["cx"]
            ref_y = h["wy"] if clean_center else h["cy"]
            ref_z = h["cz"]
            local_pos = [(x - ref_x, y - ref_y, z - ref_z) for (x, y, z) in h["pos"]]

            # Compute exact SpawnTilePad z_offset (map_assets.cpp:1739-1752)
            # -Z is UP, +Z is DOWN!
            if kind == "mesh":
                z_offset = round(h["min_z"] - h["wz"], 4)
                hide_base_cell = True
                cast_sh = (
                    str(h["mat_spec"].get("blend_mode") or "opaque") != "transparent"
                    and h["cast_shadows_raw"] != 0
                )
                mesh_rel, _ = _publish_arkm_asset(
                    h["go_name"],
                    local_pos,
                    h["nrm"],
                    h["uvs"],
                    h["tris"],
                    scratch_stage_dir,
                    assets_out_dir,
                )
                pub_mat, mat_hash = _publish_material_assets(
                    h["mat_spec"],
                    scratch_stage_dir,
                    assets_out_dir,
                    published_tex_cache,
                )
                rule: dict[str, Any] = {
                    "mesh": {
                        "mesh_path": mesh_rel,
                        "material": pub_mat,
                        "xy_fit": 0.0,
                        "z_scale": 1.0,
                        "z_offset": z_offset,
                        "fit_to_tile_height": False,
                        "cast_shadows": cast_sh,
                        "keep_base_plateau": False,
                    },
                    "hide_base_cell": True,
                    "skip_outer_skirt": True,
                }
            else:
                if sz < 0.05:
                    z_offset = -0.012
                else:
                    raw_bot = round(h["max_z"] - h["wz"], 4)
                    z_offset = max(-0.08, min(-0.005, raw_bot)) if h["max_z"] <= h["wz"] + 0.05 else raw_bot
                hide_base_cell = False
                mesh_rel, _ = _publish_arkm_asset(
                    h["go_name"],
                    local_pos,
                    h["nrm"],
                    h["uvs"],
                    h["tris"],
                    scratch_stage_dir,
                    assets_out_dir,
                )
                pub_mat, mat_hash = _publish_material_assets(
                    h["mat_spec"],
                    scratch_stage_dir,
                    assets_out_dir,
                    published_tex_cache,
                )
                rule = {
                    "overlay_mesh": {
                        "mesh_path": mesh_rel,
                        "material": pub_mat,
                        "xy_fit": 0.0,
                        "z_scale": 1.0,
                        "z_offset": z_offset,
                        "fit_to_tile_height": False,
                        "cast_shadows": False,
                    },
                    "hide_base_cell": False,
                    "skip_outer_skirt": False,
                }

            geom_hash = _canonical_geom_hash(
                local_pos,
                h["uvs"],
                h["tris"],
                rotation_invariant=(tk not in DIRECTIONAL_TILE_KEYS),
            )
            dedup_key = f"{tk}|{kind}|{geom_hash}|{mat_hash}"
            short_hash = hashlib.sha1(dedup_key.encode("utf-8")).hexdigest()[:8]

            # Collect all verified cells in this stage matching this exact structural signature & tile_key
            vcells = sorted(
                [
                    list(crc)
                    for crc, chs in raw_hits_by_cell.items()
                    if target_cells[crc]["tile_key"] == tk
                    and any(ch["struct_sig"] == h["struct_sig"] for ch in chs)
                ]
            )[:8]

            stage_candidates.append(
                {
                    "status": status,
                    "reason": reason_str,
                    "dedup_key": dedup_key,
                    "short_hash": short_hash,
                    "tile_key": tk,
                    "label": stage_meta["label"],
                    "source_activity": stage_meta["source_activity"],
                    "source_stage_id": stage_meta["source_stage_id"],
                    "source_stage_code": stage_meta["source_stage_code"],
                    "source_stage_name": stage_meta["source_stage_name"],
                    "stage_stem": stage_meta["stage_stem"],
                    "series_id": stage_meta["series_id"],
                    "source_go": h["go_name"],
                    "kind": kind,
                    "hide_base_cell": hide_base_cell,
                    "size_xyz": [round(sx, 3), round(sy, 3), round(sz, 3)],
                    "rule": rule,
                    "verified_cells": vcells or [[rc[0], rc[1]]],
                    "has_tk_kw": has_tk_kw,
                    "tgt_uses": h["tgt_uses"],
                }
            )

    # Clean per-stage scratch dir immediately to keep disk footprint tiny
    if scratch_stage_dir.exists():
        shutil.rmtree(scratch_stage_dir, ignore_errors=True)
    return stage_candidates


# ---------------------------------------------------------------------------
# Windows `spawn`-Safe Multiprocessing Worker (Module Top-Level)
# ---------------------------------------------------------------------------

_P1_WORKER_STATE: dict[str, Any] = {}


def _init_p1_worker(
    sql_scene_themes_lists: dict[str, list[str]],
    ab_win_root_str: str,
    hist_ab_root_str: str,
    cab_index_path_str: str,
    scratch_root_str: str,
    assets_out_dir_str: str,
    client_dir_str: str,
) -> None:
    """Initialize per-process state for Windows `spawn`-safe stage scanning."""
    if client_dir_str:
        os.environ["ARKSTUDIO_CLIENT_DIR"] = client_dir_str
    _ensure_lz4ak_decoder()
    sql_scene_themes = {str(k): set(v) for k, v in sql_scene_themes_lists.items()}
    cab_path = Path(cab_index_path_str) if cab_index_path_str else None
    theme_resolver = ThemeDirResolver(
        sql_scene_themes,
        ab_win_root=Path(ab_win_root_str),
        hist_ab_root=Path(hist_ab_root_str),
        cab_index_path=cab_path,
    )
    worker_scratch_root = Path(scratch_root_str) / f"w_{os.getpid()}"
    worker_scratch_root.mkdir(parents=True, exist_ok=True)
    _P1_WORKER_STATE.clear()
    _P1_WORKER_STATE.update(
        {
            "theme_resolver": theme_resolver,
            "worker_scratch_root": worker_scratch_root,
            "assets_out_dir": Path(assets_out_dir_str),
            "stages_done": 0,
        }
    )


def _inspect_p1_stage_worker(
    task: dict[str, Any],
) -> tuple[int, str, list[dict[str, Any]], str | None]:
    """Inspect a single stage inside a worker process using ONLY plain picklable args/returns."""
    plan_idx = int(task["plan_idx"])
    stage_key = str(task["key"])
    state = _P1_WORKER_STATE
    stage_scratch_root = state["worker_scratch_root"] / f"s{plan_idx:04d}"
    try:
        cands = inspect_stage_for_skins(
            scene_ab=Path(task["scene_ab"]),
            level_rel=str(task["level_rel"]),
            series_id=str(task["series_id"]),
            target_tks_hint=set(task["tks"]),
            leveldata_grid=task["leveldata_grid"],
            stage_meta=dict(task["stage_meta"]),
            theme_resolver=state["theme_resolver"],
            scene_rel_sql=task["scene_rel_sql"],
            scratch_root=stage_scratch_root,
            assets_out_dir=state["assets_out_dir"],
            published_tex_cache={},
            em_cache={},
        )
        return (plan_idx, stage_key, cands, None)
    except Exception as exc:
        return (plan_idx, stage_key, [], str(exc))
    finally:
        if stage_scratch_root.exists():
            shutil.rmtree(stage_scratch_root, ignore_errors=True)
        state["stages_done"] = int(state.get("stages_done", 0)) + 1
        if state["stages_done"] % 20 == 0:
            _AB_ASSET_CACHE.clear()
            gc.collect()


# ---------------------------------------------------------------------------
# Priority Ranking & Cross-Stage Deduplication
# ---------------------------------------------------------------------------

def _source_rank(cand: Mapping[str, Any]) -> tuple[int, int, int, int, str]:
    """Higher tuple = preferred canonical primary source when merging duplicate skins."""
    ser = str(cand.get("series_id") or "")
    is_primary_series = 0 if any(ser.startswith(p) for p in _SECONDARY_SERIES_PREFIXES) else 1
    is_pinned = 1 if str(cand.get("stage_stem") or "") in (
        "rogue4_b-7", "act12d0_ex04", "act23side_08", "act31side_08",
        "act14side_01", "act14side_06", "act25side_08", "act26side_02",
        "act47side_08", "act53side_08",
    ) else 0
    has_cn_name = 1 if bool(cand.get("source_stage_name")) else 0
    has_kw = 1 if cand.get("has_tk_kw") else 0
    return (is_pinned, is_primary_series, has_cn_name, has_kw, -len(str(cand.get("stage_stem") or "")))


def _render_skin_image(
    rule: Mapping[str, Any],
    kind: str,
    skin_variants_root: Path,
) -> Image.Image:
    """Render crisp 128x128 top-down RGBA PIL Image for a skin rule."""
    spec = rule.get("mesh") if kind == "mesh" else rule.get("overlay_mesh")
    if not isinstance(spec, Mapping):
        spec = rule.get("mesh") or rule.get("overlay_mesh") or {}
    mesh_rel = str(spec.get("mesh_path") or "")
    mesh_abs = skin_variants_root / mesh_rel
    mat = spec.get("material") if isinstance(spec.get("material"), Mapping) else {}
    render_kind = "brush" if kind == "overlay_mesh" else "prop"
    return render_arkm_to_image(
        mesh_abs,
        mat,
        asset_root=skin_variants_root,
        kind=render_kind,
        size=128,
        supersample=2,
    )


def _rule_z_offset(rule: Mapping[str, Any], kind: str) -> float:
    spec = rule.get("mesh") if kind == "mesh" else rule.get("overlay_mesh")
    if not isinstance(spec, Mapping):
        spec = rule.get("mesh") or rule.get("overlay_mesh") or {}
    return float(spec.get("z_offset") or 0.0)


def _visual_dedup_groups(
    groups: list[tuple[dict[str, Any], list[dict[str, Any]], Image.Image]],
) -> list[tuple[dict[str, Any], list[dict[str, Any]], Image.Image]]:
    """Collapse visually indistinguishable skins of the SAME `(tile_key, kind)` across theme atlases.

    Uses strict 32x32 RGBA pixel comparison across 90-degree rotations (0-deg only for directional
    `tile_icetur_*`) + alpha IoU >= 0.93 + matching z_offset within 4cm so identical hazard-stripe
    frames or rotated slabs from multiple theme atlases merge cleanly while preserving EVERY
    visually distinct color, material, or shape.
    """
    # Sort best-ranked canonical sources first so primary source always survives
    ordered = sorted(groups, key=lambda g: _source_rank(g[0]), reverse=True)
    kept: list[tuple[dict[str, Any], list[dict[str, Any]], Image.Image, np.ndarray, float]] = []

    for best, members, img in ordered:
        tk = best["tile_key"]
        kind = best["kind"]
        z_off = _rule_z_offset(best["rule"], kind)
        small = np.asarray(
            img.resize((32, 32), Image.Resampling.BILINEAR).convert("RGBA"),
            dtype=np.float32,
        ) * (1.0 / 255.0)
        rots = (0,) if tk in DIRECTIONAL_TILE_KEYS else (0, 1, 2, 3)

        merged = False
        for k_best, k_members, _k_img, k_small, k_z in kept:
            if k_best["tile_key"] != tk or k_best["kind"] != kind:
                continue
            if abs(z_off - k_z) > 0.045:
                continue
            for r in rots:
                cand_rot = np.rot90(small, k=r) if r else small
                a1 = k_small[:, :, 3] > 0.15
                a2 = cand_rot[:, :, 3] > 0.15
                union_cnt = int((a1 | a2).sum())
                if union_cnt == 0:
                    continue
                inter_cnt = int((a1 & a2).sum())
                iou = inter_cnt / union_cnt
                if iou < 0.93:
                    continue
                rgba_diff = float(np.abs(k_small - cand_rot).mean())
                if rgba_diff > (5.5 / 255.0):
                    continue
                rgb_union_diff = float(
                    np.abs(k_small[:, :, :3] - cand_rot[:, :, :3])[a1 | a2].mean()
                )
                if rgb_union_diff <= (8.5 / 255.0):
                    k_members.extend(members)
                    merged = True
                    break
            if merged:
                break
        if not merged:
            kept.append((best, list(members), img, small, z_off))

    return [(b, m, im) for (b, m, im, _, _) in kept]


# ---------------------------------------------------------------------------
# Main Orchestration
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    default_workers = min(8, max(2, os.cpu_count() or 4))
    ap = argparse.ArgumentParser(description="Functional Tile Multi-Skin Scanner Part 1")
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
        default=default_workers,
        help=f"Worker processes for stage scene inspection (1 = in-process, default: {default_workers})",
    )
    args = ap.parse_args(argv)
    workers = max(1, int(args.workers))

    if args.client:
        client_path = Path(args.client).expanduser().resolve()
        if not client_path.is_dir():
            print(f"[ERROR] Client directory does not exist: {client_path}", file=sys.stderr)
            return 1
        os.environ["ARKSTUDIO_CLIENT_DIR"] = str(client_path)

    t0 = time.time()
    _ensure_lz4ak_decoder()

    active_tks = (
        {s.strip() for s in args.only_tk.split(",") if s.strip()} & TARGET_TILE_SET
        if args.only_tk.strip()
        else set(TARGET_TILE_SET)
    )
    if not active_tks:
        print("No valid target tile_keys selected.", file=sys.stderr)
        return 1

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
    skin_variants_root = (theme_packs_root / "_common_functional" / "skin_variants").resolve()
    assets_out_dir = skin_variants_root / "assets"
    thumbs_out_dir = skin_variants_root / "thumbs"
    results_out_path = skin_variants_root / "shard1_results.json"
    scratch_root = (cur_state / "tmp_qa" / f"sw_s1_skins_{os.getpid()}").resolve()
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

    assets_out_dir.mkdir(parents=True, exist_ok=True)
    thumbs_out_dir.mkdir(parents=True, exist_ok=True)
    if scratch_root.exists():
        shutil.rmtree(scratch_root, ignore_errors=True)
    scratch_root.mkdir(parents=True, exist_ok=True)

    # 1. Open live PC 2.8.01 resources.sqlite & build scene -> arts/maps/<theme> map via SQL
    key = material_directory(state=cur_state)
    db_path = ResourceLayout(cur_state).catalog(key) / "resources.sqlite"
    con = sqlite3.connect(str(db_path))
    try:
        dep_rows = con.execute(
            """
            SELECT b1.name, b2.name
            FROM bundles b1
            JOIN dependencies d ON d.bundle_id = b1.id
            JOIN bundles b2 ON b2.id = d.dependency_id
            WHERE b1.name LIKE 'scenes/%' AND b2.name LIKE 'arts/maps/%'
            """
        ).fetchall()
        all_live_levels = [
            r[0]
            for r in con.execute(
                "SELECT logical_name FROM assets WHERE logical_name LIKE 'gamedata/levels/%' ORDER BY logical_name"
            ).fetchall()
        ]
    finally:
        con.close()

    sql_scene_themes: dict[str, set[str]] = defaultdict(set)
    for sname, dep in dep_rows:
        m = re.match(r"arts/maps/([^/]+)/", str(dep).replace("\\", "/"))
        if m and m.group(1) != "common":
            sql_scene_themes[str(sname).replace("\\", "/").lower()].add(m.group(1))

    reader = CatalogReader(
        ResourceLayout(cur_state).materials(key),
        db_path,
        PYTHON_TOOLS,
        CODEC_SOURCE,
        state=cur_state,
    )
    index = ResourceIndex(db_path)
    try:
        source = client_source(key, state=cur_state)
        materials = Materials(reader.materials, source)
        objects = ObjectReader(reader.unity, index, materials)

        cn_resolver = ChineseStageResolver(reader, index, objects, db_path)

        # 2. Discover ALL live (tile_key, series, map_theme_signature) buckets
        #    Keep decoded mapData tileKey grid only for chosen representative stages!
        buckets: dict[tuple[str, str, str], list[tuple[str, int, str]]] = defaultdict(list)
        pinned_info: dict[str, tuple[str, set[str]]] = {}
        live_level_tks: dict[str, set[str]] = {}

        for lname in all_live_levels:
            parts = lname.split("/")
            if len(parts) <= 3 or parts[2] == "enemydata" or not parts[-1].startswith("level_"):
                continue
            try:
                asset = index.asset(lname)
                raw = objects.text(asset)
                parser = TableReader(memoryview(raw)[128:], reader.schema)
                try:
                    doc = parser.object(parser.indirect(0), "Torappu.LevelData", "level", {"mapData"})
                finally:
                    parser.close()
                md = doc.get("mapData") or {}
                tiles = md.get("tiles") or []
                tks = Counter(t.get("tileKey") for t in tiles if t.get("tileKey") in active_tks)
                if not tks:
                    continue
                lvl_rel = lname.removeprefix("gamedata/levels/").lower()
                stem = lvl_rel.split("/")[-1]
                sb_rel = f"scenes/{lvl_rel}/{stem}.ab"
                tsig = "+".join(sorted(sql_scene_themes.get(sb_rel, set()))) or "inline"
                ser = classify_series(lname)
                live_level_tks[lname] = set(tks.keys())
                if lname in PINNED_LIVE_STAGES:
                    pinned_info[lname] = (sb_rel, set(tks.keys()))
                for tk, cnt in tks.items():
                    buckets[(tk, ser, tsig)].append((lname, cnt, sb_rel))
            except Exception:
                continue

        # Select best representative live stage per (tk, series, theme_sig) bucket + all pinned stages
        # stage_plan[lname] = {scene_ab, scene_rel_sql, level_rel, series_id, tks, theme_sig, is_live}
        stage_plan: dict[str, dict[str, Any]] = {}

        def _add_live_stage(lname: str, sb_rel: str, tks_set: set[str]) -> None:
            ab = ab_win_root / sb_rel
            if not ab.is_file():
                ab = find_stage_scene_ab(
                    lname.split("/")[-1].removeprefix("level_"),
                    ab_roots=ab_roots,
                )
                if ab is None or not ab.is_file():
                    return
            tsig = "+".join(sorted(sql_scene_themes.get(sb_rel, set()))) or "inline"
            ent = stage_plan.get(lname)
            if ent is None:
                stage_plan[lname] = {
                    "key": lname,
                    "scene_ab": ab,
                    "scene_rel_sql": sb_rel,
                    "level_rel": lname.removeprefix("gamedata/levels/").lower(),
                    "series_id": classify_series(lname),
                    "tks": set(tks_set),
                    "theme_sig": tsig,
                    "is_live": True,
                }
            else:
                ent["tks"].update(tks_set)

        for lname, (sb_rel, tks_set) in pinned_info.items():
            _add_live_stage(lname, sb_rel, tks_set)

        for (tk, ser, tsig), cand_list in buckets.items():
            best = max(
                cand_list,
                key=lambda x: (
                    1 if x[0] in PINNED_LIVE_STAGES else 0,
                    1 if x[0] in stage_plan else 0,
                    x[1],
                    1 if ("_08" in x[0] or "b-7" in x[0] or "ex04" in x[0]) else 0,
                ),
            )
            _add_live_stage(best[0], best[2], live_level_tks.get(best[0], {tk}))

        # 3. Discover ALL unique historical scene ABs under <state>/historical_ab/{Windows,Android}/scenes/
        seen_hist_stems: set[str] = {
            Path(e["scene_ab"]).stem.lower() for e in stage_plan.values()
        }
        hist_candidates: list[Path] = []
        for sub_dir in (hist_ab_root / "Windows" / "scenes", hist_ab_root / "Android" / "scenes"):
            if sub_dir.is_dir():
                hist_candidates.extend(sorted(sub_dir.rglob("level_*.ab")))

        for abp in hist_candidates:
            stem = abp.stem.lower()
            if stem in seen_hist_stems:
                continue
            seen_hist_stems.add(stem)
            rel_str = str(abp).replace("\\", "/")
            m = re.search(r"scenes/(.+)/[^/]+\.ab$", rel_str)
            lvl_rel = m.group(1).lower() if m else stem
            ser = classify_series(rel_str)
            stage_plan[f"hist:{stem}"] = {
                "key": f"hist:{stem}",
                "scene_ab": abp,
                "scene_rel_sql": None,
                "level_rel": lvl_rel,
                "series_id": ser,
                "tks": set(active_tks),
                "theme_sig": f"hist_{ser}",
                "is_live": False,
            }

        # Sort plan by (is_live desc, theme_sig) so live stages with confirmed tiles run first
        # while maximizing _AB_ASSET_CACHE locality
        ordered_plan = sorted(
            stage_plan.values(),
            key=lambda x: (0 if x["is_live"] else 1, x["theme_sig"], x["key"]),
        )
        if args.max_stages > 0:
            ordered_plan = ordered_plan[: args.max_stages]

        effective_workers = min(workers, len(ordered_plan)) if ordered_plan else 1
        print(
            f"[scan_p1] Planned {len(ordered_plan)} stages "
            f"(live_buckets={len(buckets)}, hist_added={sum(1 for e in ordered_plan if not e['is_live'])}, "
            f"workers={effective_workers}) "
            f"in {time.time() - t0:.2f}s",
            flush=True,
        )

        # Prepare plain picklable per-stage tasks while SQLite/ObjectReader/ChineseStageResolver are open
        tks_with_any_stage: set[str] = set()
        stage_tasks: list[dict[str, Any]] = []
        for plan_idx, entry in enumerate(ordered_plan):
            # Load LevelData 2D tileKey grid for live stages so LevelData is always authoritative
            ld_grid: list[list[str]] | None = None
            if entry["is_live"]:
                try:
                    asset = index.asset(entry["key"])
                    raw = objects.text(asset)
                    parser = TableReader(memoryview(raw)[128:], reader.schema)
                    try:
                        doc = parser.object(parser.indirect(0), "Torappu.LevelData", "level", {"mapData"})
                    finally:
                        parser.close()
                    md = doc.get("mapData") or {}
                    mgrid = md.get("map") or []
                    tiles = md.get("tiles") or []
                    if mgrid and tiles:
                        ld_grid = [
                            [str(tiles[ti].get("tileKey") or "tile_empty") for ti in row]
                            for row in mgrid
                        ]
                        tks_with_any_stage.update(entry["tks"])
                except Exception:
                    ld_grid = None

            stage_meta = cn_resolver.resolve(entry["level_rel"], entry["series_id"])
            stage_tasks.append(
                {
                    "plan_idx": plan_idx,
                    "key": str(entry["key"]),
                    "scene_ab": str(entry["scene_ab"]),
                    "scene_rel_sql": (
                        str(entry["scene_rel_sql"]) if entry["scene_rel_sql"] is not None else None
                    ),
                    "level_rel": str(entry["level_rel"]),
                    "series_id": str(entry["series_id"]),
                    "tks": sorted(str(tk) for tk in entry["tks"]),
                    "leveldata_grid": ld_grid,
                    "stage_meta": dict(stage_meta),
                }
            )
    finally:
        for res in (index, reader):
            close_fn = getattr(res, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass

    # 4. Inspect every planned stage (in-process for --workers 1, spawn-safe ProcessPoolExecutor otherwise)
    all_raw_cands: list[dict[str, Any]] = []
    stages_inspected = 0
    completed_results: list[tuple[int, str, list[dict[str, Any]]]] = []

    if effective_workers <= 1 or len(stage_tasks) <= 1:
        theme_resolver = ThemeDirResolver(
            sql_scene_themes,
            ab_win_root=ab_win_root,
            hist_ab_root=hist_ab_root,
            cab_index_path=cab_index_path,
        )
        raw_hit_count = 0
        for idx_s, task in enumerate(stage_tasks, 1):
            plan_idx = int(task["plan_idx"])
            stage_key = str(task["key"])
            stage_scratch_root = scratch_root / f"s{plan_idx:04d}"
            try:
                cands = inspect_stage_for_skins(
                    scene_ab=Path(task["scene_ab"]),
                    level_rel=str(task["level_rel"]),
                    series_id=str(task["series_id"]),
                    target_tks_hint=set(task["tks"]),
                    leveldata_grid=task["leveldata_grid"],
                    stage_meta=dict(task["stage_meta"]),
                    theme_resolver=theme_resolver,
                    scene_rel_sql=task["scene_rel_sql"],
                    scratch_root=stage_scratch_root,
                    assets_out_dir=assets_out_dir,
                    published_tex_cache={},
                    em_cache={},
                )
                stages_inspected += 1
                completed_results.append((plan_idx, stage_key, cands))
                raw_hit_count += len(cands)
            except Exception as exc:
                print(f"[warn] stage {stage_key} failed: {exc}", file=sys.stderr, flush=True)
            finally:
                if stage_scratch_root.exists():
                    shutil.rmtree(stage_scratch_root, ignore_errors=True)

            if idx_s % 20 == 0:
                _AB_ASSET_CACHE.clear()
                gc.collect()
            if idx_s % 25 == 0:
                print(
                    f"  ... {idx_s}/{len(stage_tasks)} stages inspected "
                    f"({raw_hit_count} raw hits, {time.time() - t0:.1f}s)",
                    flush=True,
                )
    else:
        sql_scene_themes_lists = {k: sorted(v) for k, v in sql_scene_themes.items()}
        mp_ctx = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(
            max_workers=effective_workers,
            mp_context=mp_ctx,
            initializer=_init_p1_worker,
            initargs=(
                sql_scene_themes_lists,
                str(ab_win_root),
                str(hist_ab_root),
                str(cab_index_path) if cab_index_path.is_file() else "",
                str(scratch_root),
                str(assets_out_dir),
                os.environ.get("ARKSTUDIO_CLIENT_DIR", ""),
            ),
        ) as pool:
            futs = [pool.submit(_inspect_p1_stage_worker, task) for task in stage_tasks]
            completed_count = 0
            raw_hit_count = 0
            for fut in as_completed(futs):
                plan_idx, stage_key, cands, err = fut.result()
                completed_count += 1
                if err is not None:
                    print(f"[warn] stage {stage_key} failed: {err}", file=sys.stderr, flush=True)
                else:
                    stages_inspected += 1
                    completed_results.append((plan_idx, stage_key, cands))
                    raw_hit_count += len(cands)
                if completed_count % 25 == 0:
                    print(
                        f"  ... {completed_count}/{len(stage_tasks)} stages inspected "
                        f"({raw_hit_count} raw hits, {time.time() - t0:.1f}s)",
                        flush=True,
                    )

    # Deterministically sort completed per-stage hits by (plan_idx, stage_key) before dedup/rendering
    completed_results.sort(key=lambda item: (item[0], item[1]))
    for _plan_idx, _stage_key, cands in completed_results:
        for c in cands:
            tks_with_any_stage.add(c["tile_key"])
        all_raw_cands.extend(cands)

    # 5. Deduplicate & merge `also_seen_in` across stages
    # If the same (tk, kind, geom_hash, mat_hash) was confirmed anywhere, keep it in `confirmed`
    # and never duplicate it in `ambiguous`.
    grouped_confirmed: dict[str, list[dict[str, Any]]] = defaultdict(list)
    grouped_ambiguous: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for c in all_raw_cands:
        if c["status"] == "confirmed":
            grouped_confirmed[c["dedup_key"]].append(c)
        else:
            grouped_ambiguous[c["dedup_key"]].append(c)

    # Merge any ambiguous duplicate whose dedup_key is already confirmed into confirmed's also_seen_in
    for dk in list(grouped_ambiguous.keys()):
        if dk in grouped_confirmed:
            grouped_confirmed[dk].extend(grouped_ambiguous.pop(dk))

    confirmed_out: list[dict[str, Any]] = []
    ambiguous_out: list[dict[str, Any]] = []
    used_ids: set[str] = set()

    def _unique_id(base: str) -> str:
        uid = _safe_id(base, 96)
        if uid not in used_ids:
            used_ids.add(uid)
            return uid
        n = 2
        while f"{uid}_{n}" in used_ids:
            n += 1
        final = f"{uid}_{n}"
        used_ids.add(final)
        return final

    # Snapshot previously owned shard1 thumbs so stale ones from prior runs can be pruned safely
    # (NEVER touches any file owned by shard2!).
    prev_shard1_thumbs: set[str] = set()
    if results_out_path.is_file():
        try:
            prev_doc = json.loads(results_out_path.read_text(encoding="utf-8"))
            for prev_it in (prev_doc.get("confirmed") or []) + (prev_doc.get("ambiguous") or []):
                tf = str(prev_it.get("thumb_file") or "")
                if tf:
                    prev_shard1_thumbs.add(tf)
        except Exception:
            pass

    # Build confirmed entries + render & visually deduplicate 128x128 thumbnails
    conf_rendered: list[tuple[dict[str, Any], list[dict[str, Any]], Image.Image]] = []
    for dk, items in sorted(grouped_confirmed.items(), key=lambda kv: (kv[1][0]["tile_key"], kv[0])):
        conf_items = [x for x in items if x["status"] == "confirmed"] or items
        best = max(conf_items, key=_source_rank)
        img = _render_skin_image(best["rule"], best["kind"], skin_variants_root)
        conf_rendered.append((best, items, img))
    conf_deduped = _visual_dedup_groups(conf_rendered)

    for best, items, img in conf_deduped:
        also_seen = sorted(
            {
                str(x["source_activity"])
                for x in items
                if x.get("source_activity") and x["source_activity"] != best["source_activity"]
            }
        )
        vid = _unique_id(f"{best['tile_key']}__{best['stage_stem']}__{best['short_hash']}")
        thumb_rel = f"thumbs/{vid}.png"
        _atomic_save_png(img, skin_variants_root / thumb_rel)
        confirmed_out.append(
            {
                "variant_id": vid,
                "tile_key": best["tile_key"],
                "label": best["label"],
                "source_activity": best["source_activity"],
                "source_stage_id": best["source_stage_id"],
                "source_stage_code": best["source_stage_code"],
                "source_stage_name": best["source_stage_name"],
                "source_go": best["source_go"],
                "kind": best["kind"],
                "hide_base_cell": best["hide_base_cell"],
                "rule": best["rule"],
                "thumb_file": thumb_rel,
                "also_seen_in": also_seen,
                "verified_cells": best["verified_cells"],
            }
        )

    # Build ambiguous entries + render & visually deduplicate 128x128 thumbnails
    amb_rendered: list[tuple[dict[str, Any], list[dict[str, Any]], Image.Image]] = []
    for dk, items in sorted(grouped_ambiguous.items(), key=lambda kv: (kv[1][0]["tile_key"], kv[0])):
        best = max(items, key=_source_rank)
        img = _render_skin_image(best["rule"], best["kind"], skin_variants_root)
        amb_rendered.append((best, items, img))
    amb_deduped = _visual_dedup_groups(amb_rendered)

    for best, items, img in amb_deduped:
        also_seen = sorted(
            {
                str(x["source_activity"])
                for x in items
                if x.get("source_activity") and x["source_activity"] != best["source_activity"]
            }
        )
        cid = _unique_id(f"amb__{best['tile_key']}__{best['stage_stem']}__{best['short_hash']}")
        thumb_rel = f"thumbs/{cid}.png"
        _atomic_save_png(img, skin_variants_root / thumb_rel)
        ambiguous_out.append(
            {
                "candidate_id": cid,
                "tile_key": best["tile_key"],
                "label": best["label"],
                "reason": best["reason"],
                "source_activity": best["source_activity"],
                "source_stage_id": best["source_stage_id"],
                "source_stage_code": best["source_stage_code"],
                "source_stage_name": best["source_stage_name"],
                "source_go": best["source_go"],
                "size_xyz": best["size_xyz"],
                "kind": best["kind"],
                "hide_base_cell": best["hide_base_cell"],
                "rule": best["rule"],
                "thumb_file": thumb_rel,
                "also_seen_in": also_seen,
                "verified_cells": best["verified_cells"],
            }
        )

    # Prune ONLY stale thumbs from our own previous shard1_results.json (never touches shard2)
    active_shard1_thumbs = {x["thumb_file"] for x in confirmed_out + ambiguous_out}
    for stale_rel in prev_shard1_thumbs - active_shard1_thumbs:
        stale_p = skin_variants_root / stale_rel
        if stale_p.is_file():
            try:
                stale_p.unlink()
            except OSError:
                pass

    # Sort nicely by (tile_key, label, id)
    confirmed_out.sort(key=lambda x: (x["tile_key"], x["label"], x["variant_id"]))
    ambiguous_out.sort(key=lambda x: (x["tile_key"], x["label"], x["candidate_id"]))

    # Identify runtime-VFX / shader-only keys (zero confirmed & zero ambiguous discrete skins)
    found_tks = {x["tile_key"] for x in confirmed_out} | {x["tile_key"] for x in ambiguous_out}
    runtime_vfx_only = sorted(tk for tk in active_tks if tk not in found_tks)

    # Strict zero-raw-ID audit on all user-facing Chinese labels
    bad_labels: list[str] = []
    for item in confirmed_out + ambiguous_out:
        for fld in ("label", "source_activity"):
            val = str(item.get(fld) or "")
            if _RAW_ID_BAD_RE.search(val):
                bad_labels.append(f"{item.get('variant_id') or item.get('candidate_id')}.{fld}={val!r}")
        for a in item.get("also_seen_in") or []:
            if _RAW_ID_BAD_RE.search(str(a)):
                bad_labels.append(f"also_seen_in={a!r}")
    if bad_labels:
        print(f"[warn] Found raw IDs in labels ({len(bad_labels)}): {bad_labels[:8]}", file=sys.stderr)

    payload = {
        "confirmed": confirmed_out,
        "ambiguous": ambiguous_out,
        "stats": {
            "tile_keys_scanned": len(active_tks),
            "stages_inspected": stages_inspected,
            "confirmed_count": len(confirmed_out),
            "ambiguous_count": len(ambiguous_out),
            "runtime_vfx_only_keys": runtime_vfx_only,
        },
    }
    _atomic_write_json(results_out_path, payload)

    # Clean up scratch root
    if scratch_root.exists():
        shutil.rmtree(scratch_root, ignore_errors=True)

    # Print compact per-tile_key report
    conf_cnt = Counter(x["tile_key"] for x in confirmed_out)
    amb_cnt = Counter(x["tile_key"] for x in ambiguous_out)
    print(f"\n[scan_p1] DONE in {time.time() - t0:.2f}s -> {results_out_path}")
    print(
        f"  stages_inspected={stages_inspected}, confirmed={len(confirmed_out)}, "
        f"ambiguous={len(ambiguous_out)}, runtime_vfx_only={runtime_vfx_only}"
    )
    for tk in TARGET_TILE_KEYS:
        if tk not in active_tks:
            continue
        tag = " [runtime_vfx_only]" if tk in runtime_vfx_only else ""
        print(f"  {tk:24s} confirmed={conf_cnt[tk]:3d}  ambiguous={amb_cnt[tk]:3d}{tag}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
