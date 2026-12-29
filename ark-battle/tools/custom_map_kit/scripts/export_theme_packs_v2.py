#!/usr/bin/env python3
"""Offline Exporter: 121 Official Standalone Coordinate-Free Theme Packs v2.

Converts all 121 `ark-battle/state/scene_packs/<legacy_tag>/` donor exports into
121 independent, coordinate-free, zero-donor `ark-battle/state/theme_packs/<canonical_id>/`
Theme Packs matching Section 2 & Section 4.1 of
`ark-battle/docs/custom_map_theme_adapter_design.md`.

Key invariants:
  - Strictly 121 standalone Theme Packs (54 1:1 official series + 67 1:N official
    representative stage IDs = 121 unique canonical IDs; ZERO merges, ZERO invented names).
  - Hardlinks (`os.link` with `shutil.copy2` fallback) `tiles/*.arkm`, `props/*.arkm`,
    and `textures/*.png` so each pack is 100% self-contained with ~0 extra disk bloat.
  - Uses ground-truth `(row, col) -> (tileKey, heightType)` grids from scene `.ab`
    bundles / `custom_level.json` to classify 3D tile brushes into authentic
    coordinate-free `tile_key_styles` and 7-slot procedural `surfaces`.
  - All transparent tile styles enforce `skip_outer_skirt=True` and `cast_shadows=False`.
  - All lighting presets come strictly from `theme_lighting_presets.py` (canonical v2,
    `local_lights: []` in standalone base + `donor_local_lights_sample` metadata).
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import re
import shutil
import struct
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parents[2]
ARK_BATTLE_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from theme_adapters.light_extractor import (  # noqa: E402
    _ensure_lz4ak_decoder,
    extract_raw_scene_lights,
    find_stage_scene_ab,
)
from theme_adapters.official_theme_registry import (  # noqa: E402
    OFFICIAL_THEMES,
    list_official_themes,
    resolve_canonical_id,
)
from theme_adapters.theme_lighting_presets import (  # noqa: E402
    build_theme_lighting,
)

DEFAULT_SCENE_PACKS_ROOT = ARK_BATTLE_ROOT / "state" / "scene_packs"
DEFAULT_THEME_PACKS_ROOT = ARK_BATTLE_ROOT / "state" / "theme_packs"
_BUNDLED_THEME_META_DIR = ARK_BATTLE_ROOT / "data" / "theme_build_meta"


def _resolve_theme_meta_path(state_cand: Path, bundled_name: str) -> Path:
    if state_cand.is_file():
        return state_cand
    bundled = _BUNDLED_THEME_META_DIR / bundled_name
    return bundled if bundled.is_file() else state_cand


DEFAULT_DOSSIER_PATH = _resolve_theme_meta_path(
    ARK_BATTLE_ROOT / "state" / "v2_theme_dossier.json", "v2_theme_dossier.json"
)
DEFAULT_LEVELS_SCAN_PATH = _resolve_theme_meta_path(
    ARK_BATTLE_ROOT / "state" / "mechanics_audit" / "levels_scan.json", "levels_scan.json"
)
DEFAULT_ENV_SCAN_PATH = _resolve_theme_meta_path(
    ARK_BATTLE_ROOT / "state" / "mechanics_audit" / "il2cpp_env_globalbuffs.json", "il2cpp_env_globalbuffs.json"
)
DEFAULT_MANIFEST_PATH = (
    ARK_BATTLE_ROOT / "exports" / "video_preview" / "custom_map_preview" / "gallery_manifest.json"
)
REPO_ROOT = ARK_BATTLE_ROOT.parent
if str(ARK_BATTLE_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))
from arkstudio.core.runtime_paths import (  # noqa: E402
    default_client_ab_root,
    default_client_data_dir,
    resolve_client_data_file,
)

DEFAULT_LIVE_CHAR_TABLE_PATH = (
    resolve_client_data_file("character_table.json") or (default_client_data_dir() / "character_table.json")
)
DEFAULT_LIVE_ENEMY_TABLE_PATH = (
    resolve_client_data_file("enemy_handbook_table.json")
    or (default_client_data_dir() / "enemy_handbook_table.json")
)
DEFAULT_LIVE_ENEMY_DB_PATH = (
    resolve_client_data_file("enemy_database.json") or (default_client_data_dir() / "enemy_database.json")
)
DEFAULT_AB_WIN_ROOT = default_client_ab_root("Windows")
DEFAULT_CAB_INDEX_PATH = (
    ARK_BATTLE_ROOT / "state" / "historical_ab" / "_win64_cache" / "cab_index_v1.json"
)

# Verified official Arknights Unity water shaders -> (default water_family, default attach_water_effect)
OFFICIAL_WATER_SHADERS: dict[str, tuple[str, bool]] = {
    "Torappu/Scene/StylizedWater": ("caustics_skybox", False),
    "Torappu/Scene/StandardWater": ("flowmap_dualnormal", False),
    "Torappu/Scene/Special/ReflectHighlightWater": ("planar_mirror", True),
    "Torappu/Scene/MirrorWater": ("planar_mirror", True),
    "Torappu/Scene/StylizedWaterDepth": ("effect_water", False),
    "Torappu/Scene/TropicalWater": ("effect_water", False),
    "Torappu/Scene/RealisticWater": ("shore_mask", False),
    "Torappu/Unlit/Water": ("shore_mask", False),
}

_WATER_COLOR_PROP_KEYS = frozenset((
    "_ShallowWaterColor",
    "_DeepWaterColor",
    "_FoamColor",
    "_WaterColor",
    "_Color",
    "_SkyColor",
    "_ReflectColor",
    "_ShallowColor",
    "_DeepColor",
    "_CausticsColor",
    "_SpecColor",
    "_RimColor",
))
_WATER_FLOAT_PROP_SUBSTRS = (
    "bump",
    "flow",
    "foam",
    "caustic",
    "distort",
    "wave",
    "depth",
    "reflect",
    "refract",
    "gloss",
    "smooth",
    "speed",
    "scale",
    "tiling",
    "fresnel",
    "alpha",
    "sky",
    "normal",
)

VALID_BRUSH_ROLES = (
    "road",
    "floor",
    "highland",
    "forbidden",
    "wall",
    "glass",
    "ice",
    "water",
    "foliage",
    "pit",
)
VALID_PROP_ROLES = (
    "landmark",
    "building",
    "light_fixture",
    "foliage",
    "structure",
    "clutter",
)

# Ground-truth Arknights tileKey -> brush role mapping
_TILEKEY_TO_ROLE: dict[str, str] = {
    "tile_road": "road",
    "tile_start": "road",
    "tile_end": "road",
    "tile_fence": "road",
    "tile_fence_bound": "road",
    "tile_healing": "road",
    "tile_telin": "road",
    "tile_telout": "road",
    "tile_floor": "floor",
    "tile_corrosion": "floor",
    "tile_bigforce": "floor",
    "tile_infection": "floor",
    "tile_grass": "foliage",
    "tile_wall": "highland",
    "tile_flystart": "highland",
    "tile_rcm_crate": "highland",
    "tile_forbidden": "forbidden",
    "tile_empty": "forbidden",
    "tile_hole": "pit",
    "tile_ice": "ice",
    "tile_icestr": "ice",
    "tile_icetur_lb": "ice",
    "tile_icetur_lt": "ice",
    "tile_icetur_rb": "ice",
    "tile_icetur_rt": "ice",
    "tile_deepwater": "water",
    "tile_shallowwater": "water",
    "tile_water": "water",
    "tile_deepsea": "water",
}

_SPECIAL_TILE_KEYS_ALLOWLIST = frozenset((
    "tile_start",
    "tile_end",
    "tile_fence",
    "tile_fence_bound",
    "tile_healing",
    "tile_grass",
    "tile_ice",
    "tile_icestr",
    "tile_icetur_lb",
    "tile_icetur_lt",
    "tile_icetur_rb",
    "tile_icetur_rt",
    "tile_deepwater",
    "tile_shallowwater",
    "tile_water",
    "tile_deepsea",
    "tile_flystart",
))

_ICE_KEYWORDS = ("ice", "snow", "frost", "glacier", "kjerag", "tundra", "bing", "xue")
_GLASS_KEYWORDS = ("glass", "fade", "window", "mirror", "crystal", "boli", "transparent")
_FOLIAGE_KEYWORDS = (
    "tree", "shu", "grass", "cao", "bush", "flower", "hua", "leaf", "plant",
    "palm", "pine", "bamboo", "reed", "moss", "vine", "ivy", "hedge", "forest", "wood_tree",
)
_LIGHT_KEYWORDS = (
    "lamp", "light", "lantern", "deng", "candle", "torch", "brazier", "neon",
    "beacon", "slight", "glight", "streetlamp", "chandelier",
)
_BUILDING_KEYWORDS = (
    "build", "house", "roof", "tower", "castle", "palace", "church", "gate",
    "bridge", "city", "factory", "shop", "hall", "pavilion", "temple", "arch",
    "cathedral", "wall_out", "fort", "ruin", "cabin", "shed", "tent", "silo",
)
_LANDMARK_KEYWORDS = (
    "statue", "monument", "fountain", "altar", "throne", "crystal", "ship",
    "boat", "train", "car", "truck", "crane", "mech", "plane", "core", "bell",
    "clock", "shrine", "organ", "stage", "gantry", "radar", "dish",
)
_STRUCTURE_KEYWORDS = (
    "rail", "fence", "langang", "weilan", "pillar", "column", "zhu", "stair",
    "step", "pipe", "beam", "frame", "barricade", "barrier", "post", "pole",
    "curb", "pier", "dock", "trim", "balustrade", "scaffold", "ladder",
)
_RAILING_KEYWORDS = ("langang", "weilan", "rail", "fence", "balustrade")
_EXCLUDE_BACKDROP_KEYWORDS = (
    "ground", "floor", "road", "water", "playground", "sky", "cloud",
    "lightedge", "decal", "shadow", "fx", "vfx", "plane", "carpet", "rug",
)


def _round_list(vals: list[float], digits: int = 4) -> list[float]:
    return [round(float(v), digits) for v in vals]


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def _hardlink_or_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        try:
            if src.stat().st_ino == dst.stat().st_ino and src.stat().st_dev == dst.stat().st_dev:
                return
        except OSError:
            pass
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _sync_asset_dir(src_dir: Path, dst_dir: Path, suffix: str) -> int:
    dst_dir.mkdir(parents=True, exist_ok=True)
    wanted: set[str] = set()
    count = 0
    if src_dir.exists():
        for src in sorted(src_dir.iterdir()):
            if src.is_file() and src.suffix.lower() == suffix:
                wanted.add(src.name)
                _hardlink_or_copy(src, dst_dir / src.name)
                count += 1
    # Remove any stale files from previous runs
    for existing in list(dst_dir.iterdir()):
        if existing.is_file() and existing.name not in wanted:
            existing.unlink()
    return count


def _read_grid_tiles_from_custom_level(cl_path: Path) -> dict[tuple[int, int], tuple[str, int, int]]:
    data = json.loads(cl_path.read_text(encoding="utf-8"))
    md = data.get("mapData") or {}
    tiles_arr = md.get("tiles") or []
    grid = md.get("map") or []
    cells: dict[tuple[int, int], tuple[str, int, int]] = {}
    height = len(grid)
    for row_idx, row_vals in enumerate(grid):
        # Arknights mapData.map[0] is top row (height - 1) in battle row coords!
        r = height - 1 - row_idx
        for c, tile_idx in enumerate(row_vals):
            if 0 <= int(tile_idx) < len(tiles_arr):
                t = tiles_arr[int(tile_idx)]
                tk = str(t.get("tileKey") or "tile_empty")
                ht_raw = t.get("heightType", 0)
                if isinstance(ht_raw, str):
                    ht = 1 if ht_raw.upper() == "HIGHLAND" else 0
                else:
                    ht = int(ht_raw)
                bt_raw = t.get("buildableType", 0)
                bt = int(bt_raw) if isinstance(bt_raw, int) else 0
                cells[(r, c)] = (tk, ht, bt)
    return cells


def _read_grid_tiles_from_ab(ab_path: Path) -> dict[tuple[int, int], tuple[str, int, int]]:
    import UnityPy  # local import so module import remains lightweight

    _ensure_lz4ak_decoder()
    env = UnityPy.load(str(ab_path))
    by_pid = {o.path_id: o for o in env.objects}
    cells: dict[tuple[int, int], tuple[str, int, int]] = {}
    for o in env.objects:
        if o.type.name != "GameObject":
            continue
        try:
            go = o.read_typetree()
        except Exception:
            continue
        if go.get("m_Name") != "Map":
            continue
        for comp in go.get("m_Component") or []:
            co = by_pid.get(int(comp["component"]["m_PathID"]))
            if not co or co.type.name != "MonoBehaviour":
                continue
            try:
                mb = co.read_typetree()
            except Exception:
                continue
            ts = mb.get("_tiles")
            if isinstance(ts, dict) and "_tiles" in ts:
                w = int(ts.get("_width", 0))
                if w <= 0:
                    continue
                for idx, ref in enumerate(ts.get("_tiles") or []):
                    r, c = divmod(idx, w)
                    tpid = int(ref.get("m_PathID", 0)) if isinstance(ref, dict) else 0
                    if tpid not in by_pid:
                        continue
                    tmb = by_pid[tpid].read_typetree()
                    tk = str(tmb.get("_tileKey") or "tile_empty")
                    tdata = tmb.get("_data") or {}
                    ht = int(tdata.get("heightType", tmb.get("_heightType", 0)))
                    bt = int(tdata.get("buildableType", tmb.get("_buildableType", 0)))
                    cells[(r, c)] = (tk, ht, bt)
                return cells
    return cells


def _clean_material(mat: dict[str, Any], pack_dir: Path) -> dict[str, Any]:
    """Return a clean copy of a SurfaceSpec dict, dropping empty/missing path fields."""
    out = copy.deepcopy(mat) if isinstance(mat, dict) else {}
    for path_key in ("texture_path", "normal_path", "metallic_path", "emission_path", "dissolve_path"):
        val = out.get(path_key)
        if not val or not isinstance(val, str) or not (pack_dir / val).exists():
            out.pop(path_key, None)
    if "emission_path" not in out and "emission_color" in out:
        # Keep emission_color only if emission_path exists or shader uses it intentionally
        pass
    return out


def _parse_arkm_mesh(
    arkm_path: Path,
) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]], list[tuple[float, float]], tuple[int, ...]]:
    """Parse an `.arkm` binary mesh into `(positions, normals, uvs, triangle_indices)`."""
    data = arkm_path.read_bytes()
    if len(data) < 44 or data[:4] != b"ARKM":
        return [], [], [], ()
    _magic, _ver, flags, vcount, icount = struct.unpack_from("<4sIIII", data, 0)
    off = 44  # 20-byte header + 24-byte bounds_min/bounds_max
    if vcount <= 0 or icount < 3:
        return [], [], [], ()
    pos_raw = struct.unpack_from(f"<{vcount * 3}f", data, off)
    off += vcount * 12
    positions = [(pos_raw[i], pos_raw[i + 1], pos_raw[i + 2]) for i in range(0, vcount * 3, 3)]
    normals: list[tuple[float, float, float]] = []
    if flags & 1:
        nrm_raw = struct.unpack_from(f"<{vcount * 3}f", data, off)
        off += vcount * 12
        normals = [(nrm_raw[i], nrm_raw[i + 1], nrm_raw[i + 2]) for i in range(0, vcount * 3, 3)]
    uvs: list[tuple[float, float]] = []
    if flags & 2:
        uv_raw = struct.unpack_from(f"<{vcount * 2}f", data, off)
        off += vcount * 8
        uvs = [(uv_raw[i], uv_raw[i + 1]) for i in range(0, vcount * 2, 2)]
    if flags & 4:
        off += vcount * 4
    tris = struct.unpack_from(f"<{icount}i", data, off)
    return positions, normals, uvs, tris


def _find_best_uv_connected_quad(
    tri_list: list[tuple[float, list[tuple[float, float]]]],
    *,
    min_aspect: float = 0.55,
    max_aspect: float = 1.85,
    min_fill: float = 0.72,
) -> tuple[float, float, float, float] | None:
    """Find the single cleanest UV-connected rectangular patch (union-find on shared UV vertices).

    Rejects L-shapes, multi-island collages, and razor-thin trim strips by requiring high UV
    fill ratio (`uv_tri_area / uv_bbox_area >= min_fill`) and balanced aspect ratio.
    """
    if not tri_list:
        return None
    parent = list(range(len(tri_list)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    v_owner: dict[tuple[int, int], int] = {}
    for ti, (_area, tuvs) in enumerate(tri_list):
        for u, v in tuvs:
            key = (round(u * 500), round(v * 500))
            if key in v_owner:
                ra, rb = find(ti), find(v_owner[key])
                if ra != rb:
                    parent[ra] = rb
            else:
                v_owner[key] = ti

    comps: dict[int, list[tuple[float, list[tuple[float, float]]]]] = defaultdict(list)
    for ti, item in enumerate(tri_list):
        comps[find(ti)].append(item)

    best: tuple[float, tuple[float, float, float, float]] | None = None
    for items in comps.values():
        tot_3d = sum(a for a, _ in items)
        all_u = [u for _, tuvs in items for u, _ in tuvs]
        all_v = [v for _, tuvs in items for _, v in tuvs]
        u0, u1 = min(all_u), max(all_u)
        v0, v1 = min(all_v), max(all_v)
        du, dv = u1 - u0, v1 - v0
        if du < 0.03 or dv < 0.03:
            continue
        aspect = du / dv
        if not (min_aspect <= aspect <= max_aspect):
            continue
        uv_area = 0.0
        for _, tuvs in items:
            (ua, va), (ub, vb), (uc, vc) = tuvs[0], tuvs[1], tuvs[2]
            uv_area += 0.5 * abs((ub - ua) * (vc - va) - (uc - ua) * (vb - va))
        fill = min(1.0, uv_area / max(du * dv, 1e-8))
        if fill < min_fill:
            continue
        if du >= 0.98 or dv >= 0.98:
            rect = (0.0, 0.0, 1.0, 1.0)
        else:
            su = math.floor(0.5 * (u0 + u1))
            sv = math.floor(0.5 * (v0 + v1))
            rect = (
                max(0.0, min(1.0, u0 - su)),
                max(0.0, min(1.0, v0 - sv)),
                max(0.0, min(1.0, u1 - su)),
                max(0.0, min(1.0, v1 - sv)),
            )
            if (rect[2] - rect[0]) < 0.03 or (rect[3] - rect[1]) < 0.03:
                continue
        score = tot_3d * fill * min(aspect, 1.0 / aspect)
        if best is None or score > best[0]:
            best = (score, rect)
    return best[1] if best is not None else None


def _extract_mesh_uv_islands(
    arkm_path: Path,
) -> tuple[tuple[float, float, float, float] | None, tuple[float, float, float, float] | None]:
    """Return `(top_uv_rect, side_uv_rect)` from a real `.arkm` tile mesh."""
    positions, normals, uvs, tris = _parse_arkm_mesh(arkm_path)
    if not uvs or not tris:
        return None, None
    top_tris: list[tuple[float, list[tuple[float, float]]]] = []
    side_tris: list[tuple[float, list[tuple[float, float]]]] = []
    n_verts = len(positions)
    for i in range(0, len(tris) - 2, 3):
        i0, i1, i2 = tris[i], tris[i + 1], tris[i + 2]
        if i0 < 0 or i1 < 0 or i2 < 0 or i0 >= n_verts or i1 >= n_verts or i2 >= n_verts:
            continue
        p0, p1, p2 = positions[i0], positions[i1], positions[i2]
        ax, ay, az = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        bx, by, bz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
        nx, ny, nz = ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx
        area2 = math.sqrt(nx * nx + ny * ny + nz * nz)
        if area2 < 1e-6:
            continue
        vnz = (
            (normals[i0][2] + normals[i1][2] + normals[i2][2]) / 3.0
            if normals
            else (nz / area2)
        )
        tuvs = [uvs[i0], uvs[i1], uvs[i2]]
        if vnz < -0.75:
            top_tris.append((area2, tuvs))
        elif abs(vnz) < 0.35:
            side_tris.append((area2, tuvs))
    top_rect = _find_best_uv_connected_quad(top_tris, min_aspect=0.55, max_aspect=1.85, min_fill=0.72)
    side_rect = _find_best_uv_connected_quad(side_tris, min_aspect=0.45, max_aspect=2.2, min_fill=0.80)
    return top_rect, side_rect


def _crop_pbr_patch(
    pack_dir: Path,
    src_tex_rel: str,
    uv_rect: tuple[float, float, float, float],
    dst_rel: str,
    *,
    is_normal: bool = False,
    target_size: int = 256,
    reject_black_void: bool = False,
) -> tuple[str | None, list[float] | None]:
    """Crop a single-tile PBR sub-rectangle (with inner margin to prevent atlas bleed)."""
    src_path = pack_dir / src_tex_rel
    if not src_path.is_file():
        return None, None
    try:
        with Image.open(src_path) as im:
            im_rgb = im.convert("RGB")
            w, h = im_rgb.size
            u0, v0, u1, v1 = uv_rect
            # Inset 4% on each side (at least 2px) to guarantee zero neighbor UV seam bleed
            du = u1 - u0
            dv = v1 - v0
            if du < 0.95:
                pad_u = max(2.0 / max(w, 1), du * 0.04)
                if du > 2.5 * pad_u:
                    u0 += pad_u
                    u1 -= pad_u
            if dv < 0.95:
                pad_v = max(2.0 / max(h, 1), dv * 0.04)
                if dv > 2.5 * pad_v:
                    v0 += pad_v
                    v1 -= pad_v
            # Unity UV v=0 is bottom; PIL y=0 is top
            x0 = max(0, min(w - 1, int(round(u0 * w))))
            x1 = max(x0 + 1, min(w, int(round(u1 * w))))
            y0 = max(0, min(h - 1, int(round((1.0 - v1) * h))))
            y1 = max(y0 + 1, min(h, int(round((1.0 - v0) * h))))
            cw, ch = x1 - x0, y1 - y0
            if cw < 20 or ch < 20:
                return None, None
            cropped = im_rgb.crop((x0, y0, x1, y1))
            if reject_black_void and not is_normal:
                # Reject patches containing empty black atlas padding (>= 8% pitch-black pixels)
                thumb = cropped.resize((32, 32), Image.Resampling.BILINEAR)
                raw = thumb.tobytes()
                n_px = max(len(raw) // 3, 1)
                dark_frac = sum(
                    1 for idx in range(0, len(raw), 3) if (raw[idx] + raw[idx + 1] + raw[idx + 2]) < 24
                ) / n_px
                if dark_frac >= 0.08:
                    return None, None
            avg_px = cropped.resize((1, 1), Image.Resampling.BILINEAR).getpixel((0, 0))
            avg_rgb = [round(c / 255.0, 4) for c in avg_px]
            out_img = cropped.resize((target_size, target_size), Image.Resampling.LANCZOS)
            dst_path = pack_dir / dst_rel
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            out_img.save(dst_path, format="PNG", compress_level=1)
            return dst_rel, avg_rgb
    except Exception:
        return None, None


def _build_clean_cropped_surface(
    pack_dir: Path,
    slot_stem: str,
    mesh_candidates: list[dict[str, Any]],
    *,
    prefer_side: bool = False,
    tint_mult: tuple[float, float, float] = (1.0, 1.0, 1.0),
    fallback_rgb: tuple[float, float, float] = (0.45, 0.45, 0.48),
) -> tuple[dict[str, Any], list[float]]:
    """Synthesize a clean single-tile procedural `SurfaceSpec` (NEVER a raw packed atlas).

    Crops a verified UV-connected full-fill (`>= 72%`) rectangular tile face into
    `textures/_surf_<slot_stem>.png` (plus matching cropped normal & metallic maps).
    Rejects crops with empty black atlas padding; falls back cleanly to untextured
    `allow_null_main_tex: True` with harmonized theme tint if no clean crop exists.
    """
    best_crop: tuple[dict[str, Any], list[float]] | None = None
    for strict_void in (True, False):
        if best_crop is not None:
            break
        for cand in mesh_candidates:
            mp = cand.get("mesh_path")
            mat = _clean_material(cand.get("material") or {}, pack_dir)
            tex_rel = mat.get("texture_path")
            if not mp or not tex_rel or not (pack_dir / mp).is_file():
                continue
            top_uv, side_uv = _extract_mesh_uv_islands(pack_dir / mp)
            chosen_uv = (side_uv or top_uv) if prefer_side else (top_uv or side_uv)
            if chosen_uv is None:
                continue

            alb_dst = f"textures/_surf_{slot_stem}.png"
            alb_rel, avg_rgb = _crop_pbr_patch(
                pack_dir, tex_rel, chosen_uv, alb_dst, reject_black_void=strict_void
            )
            if alb_rel is None or avg_rgb is None:
                continue

            out: dict[str, Any] = {
                "texture_path": alb_rel,
                "blend_mode": "opaque",
            }
            if mat.get("normal_path"):
                nrm_rel, _ = _crop_pbr_patch(
                    pack_dir, mat["normal_path"], chosen_uv, f"textures/_surf_{slot_stem}_n.png", is_normal=True
                )
                if nrm_rel:
                    out["normal_path"] = nrm_rel
                    if "bump_scale" in mat:
                        out["bump_scale"] = round(_clamp(float(mat["bump_scale"]), 0.0, 2.0), 3)
            if mat.get("metallic_path"):
                met_rel, _ = _crop_pbr_patch(
                    pack_dir, mat["metallic_path"], chosen_uv, f"textures/_surf_{slot_stem}_m.png"
                )
                if met_rel:
                    out["metallic_path"] = met_rel
            out["glossiness"] = round(_clamp(float(mat.get("glossiness", 0.22)), 0.0, 0.75), 3)
            out["metallic"] = round(_clamp(float(mat.get("metallic", 0.0)), 0.0, 0.85), 3)
            base_tint = (
                mat.get("tint")
                if isinstance(mat.get("tint"), list) and len(mat["tint"]) == 3
                else [1.0, 1.0, 1.0]
            )
            tinted = [
                round(_clamp(float(base_tint[i]) * tint_mult[i], 0.08, 1.4), 4)
                for i in range(3)
            ]
            if tinted != [1.0, 1.0, 1.0]:
                out["tint"] = tinted
            best_crop = (out, avg_rgb)
            break

    if best_crop is not None:
        return best_crop

    # Safe untextured fallback (NEVER bind a raw multi-piece packed atlas!)
    solid_tint = [round(_clamp(fallback_rgb[i] * tint_mult[i], 0.08, 0.92), 4) for i in range(3)]
    return (
        {
            "allow_null_main_tex": True,
            "blend_mode": "opaque",
            "tint": solid_tint,
            "glossiness": 0.22,
            "metallic": 0.0,
        },
        list(fallback_rgb),
    )


def _surface_texture_stddev(pack_dir: Path, surf: dict[str, Any]) -> float:
    """Measure RGB spatial variance of a cropped surface PNG (lower = cleaner architectural stone for cliffs)."""
    rel = surf.get("texture_path") or ""
    if not rel or not (pack_dir / rel).is_file():
        return 999.0
    try:
        with Image.open(pack_dir / rel) as im:
            raw = im.convert("RGB").resize((32, 32), Image.Resampling.BILINEAR).tobytes()
        n = max(len(raw) // 3, 1)
        rs = [raw[i] for i in range(0, len(raw), 3)]
        gs = [raw[i + 1] for i in range(0, len(raw), 3)]
        bs = [raw[i + 2] for i in range(0, len(raw), 3)]
        mr, mg, mb = sum(rs) / n, sum(gs) / n, sum(bs) / n
        var = (
            sum((x - mr) ** 2 for x in rs)
            + sum((x - mg) ** 2 for x in gs)
            + sum((x - mb) ** 2 for x in bs)
        ) / (3.0 * n)
        return math.sqrt(var)
    except Exception:
        return 999.0


def _tint_surface_copy(
    base_surf: dict[str, Any],
    tint_mult: tuple[float, float, float],
) -> dict[str, Any]:
    """Return a deep copy of a clean surface spec with an additional RGB tint multiplier."""
    out = copy.deepcopy(base_surf)
    cur = out.get("tint") if isinstance(out.get("tint"), list) and len(out["tint"]) == 3 else [1.0, 1.0, 1.0]
    tinted = [round(_clamp(float(cur[i]) * tint_mult[i], 0.06, 1.4), 4) for i in range(3)]
    if tinted != [1.0, 1.0, 1.0]:
        out["tint"] = tinted
    else:
        out.pop("tint", None)
    return out


def _make_opaque_procedural_surface(
    mat: dict[str, Any],
    pack_dir: Path,
    *,
    tint_mult: tuple[float, float, float] = (1.0, 1.0, 1.0),
    uv_scale: tuple[float, float] = (1.0, 1.0),
) -> dict[str, Any]:
    """Convert a material into a clean untextured opaque SurfaceSpec (legacy helper)."""
    src = _clean_material(mat, pack_dir)
    base_tint = src.get("tint") if isinstance(src.get("tint"), list) and len(src["tint"]) == 3 else [0.45, 0.45, 0.48]
    tinted = [round(_clamp(float(base_tint[i]) * tint_mult[i], 0.08, 1.2), 4) for i in range(3)]
    return {
        "allow_null_main_tex": True,
        "blend_mode": "opaque",
        "tint": tinted,
        "glossiness": round(_clamp(float(src.get("glossiness", 0.22)), 0.0, 0.75), 3),
        "metallic": round(_clamp(float(src.get("metallic", 0.0)), 0.0, 0.85), 3),
    }


def _classify_brush(
    brush: dict[str, Any],
    gt_tilekeys: Counter[str],
    gt_heights: Counter[int],
    theme_has_ice: bool,
) -> tuple[str, list[str]]:
    """Determine primary `role` and ordered `roles` for a tile brush."""
    bid = str(brush.get("brush_id", "")).lower()
    sgo = str(brush.get("sample_go", "")).lower()
    mname = str(brush.get("material_name", "")).lower()
    mat = brush.get("material") or {}
    bm = str(mat.get("blend_mode", "opaque")).lower()
    tex = str(mat.get("texture_path", "")).lower()
    text = f"{bid} {sgo} {mname} {tex}"
    sz = brush.get("size") or [1.0, 1.0, 0.1]
    sz_z = float(sz[2]) if len(sz) >= 3 else 0.1

    roles: list[str] = []

    def add_role(r: str) -> None:
        if r in VALID_BRUSH_ROLES and r not in roles:
            roles.append(r)

    # 1. Special transparent material traits first (ice vs glass)
    if bm == "transparent":
        if any(k in text for k in _ICE_KEYWORDS) or any(tk.startswith("tile_ice") for tk in gt_tilekeys):
            add_role("ice")
            if any(k in text for k in _GLASS_KEYWORDS):
                add_role("glass")
        else:
            add_role("glass")
            if theme_has_ice and any(k in text for k in ("reflection", "frost")):
                add_role("ice")

    # 2. Ground-truth Arknights tileKey counts (strongest signal for non-transparent tiles)
    for tk, _cnt in gt_tilekeys.most_common():
        mapped = _TILEKEY_TO_ROLE.get(tk)
        if mapped:
            add_role(mapped)
            if mapped == "highland":
                add_role("wall")

    # 3. Ground-truth height fallback if tileKey was exotic
    if not roles and gt_heights:
        dom_h = gt_heights.most_common(1)[0][0]
        if dom_h == 1:
            add_role("highland")
            add_role("wall")
        else:
            add_role("road")

    # 4. Name/material/geometry cues (enriches roles or handles unused brushes)
    if float(mat.get("wave_scale", 0.0) or 0.0) > 0.0 or any(k in text for k in _FOLIAGE_KEYWORDS):
        add_role("foliage")
    if any(k in bid or k in sgo for k in ("water", "river", "pool", "lake", "sea")):
        add_role("water")
    if any(k in bid or k in sgo for k in ("pit", "hole")):
        add_role("pit")
    if any(k in bid or k in sgo for k in ("forbid",)):
        add_role("forbidden")
    if any(k in bid or k in sgo for k in ("high", "wall", "cliff", "up")) and "road" not in roles:
        add_role("highland")
        add_role("wall")
    if any(k in bid or k in sgo for k in ("low", "road", "path", "ground", "gird", "grid", "floor")):
        if not roles:
            add_role("road")
        if "floor" not in roles and "highland" not in roles:
            add_role("floor")

    if not roles:
        if sz_z >= 0.45:
            add_role("highland")
            add_role("wall")
        else:
            add_role("road")
            add_role("floor")

    return roles[0], roles


def _classify_prop(prop: dict[str, Any]) -> tuple[str, str]:
    """Return `(role, default_align)` for a prop asset."""
    pid = str(prop.get("prop_id", "")).lower()
    sgo = str(prop.get("sample_go", "")).lower()
    mname = str(prop.get("material_name", "")).lower()
    text = f"{pid} {sgo} {mname}"
    mat = prop.get("material") or {}
    sz = prop.get("size") or [1.0, 1.0, 1.0]
    sx = float(sz[0]) if len(sz) >= 1 else 1.0
    sy = float(sz[1]) if len(sz) >= 2 else 1.0
    sz_z = float(sz[2]) if len(sz) >= 3 else 1.0
    max_xy = max(sx, sy)
    min_xy = min(sx, sy)
    max_dim = max(sx, sy, sz_z)
    uses = int(prop.get("uses", 1))

    # Determine role
    if any(k in text for k in _LIGHT_KEYWORDS) or (bool(mat.get("emission_path")) and max_xy <= 2.2 and max_dim <= 3.0):
        role = "light_fixture"
    elif float(mat.get("wave_scale", 0.0) or 0.0) > 0.0 or any(k in text for k in _FOLIAGE_KEYWORDS):
        role = "foliage"
    elif any(k in text for k in _LANDMARK_KEYWORDS):
        role = "landmark"
    elif any(k in text for k in _RAILING_KEYWORDS) or any(k in text for k in _STRUCTURE_KEYWORDS):
        role = "structure"
    elif any(k in text for k in _BUILDING_KEYWORDS) or max_dim >= 3.5:
        role = "building"
    elif max_xy / max(min_xy, 0.02) >= 2.8 and max_dim >= 0.8:
        role = "structure"
    elif 2.0 <= max_dim < 3.5 and uses <= 3:
        role = "landmark"
    else:
        role = "clutter"

    # Determine default_align (strictly in VALID_PROP_ALIGNS)
    if any(k in text for k in ("under", "support", "bridge_pier", "pillar_under")):
        default_align = "top_below_surface"
    elif max_dim >= 8.0:
        default_align = "raw_origin"
    else:
        default_align = "base_on_surface"

    return role, default_align


def _build_tile_mesh_spec(brush_entry: dict[str, Any]) -> dict[str, Any]:
    """Build a valid C++ `TileMeshSpec` from a catalog brush entry."""
    sz = brush_entry.get("size") or [1.0, 1.0, 0.1]
    sx = float(sz[0]) if len(sz) >= 1 else 1.0
    sy = float(sz[1]) if len(sz) >= 2 else 1.0
    is_transparent = brush_entry.get("blend_mode") == "transparent"
    # Keep exact 1:1 proportions if mesh is already ~1x1; otherwise fit cleanly to 1.0 tile span
    xy_fit = 0.0 if (0.92 <= sx <= 1.08 and 0.92 <= sy <= 1.08) else 1.0
    return {
        "mesh_path": brush_entry["mesh_path"],
        "material": copy.deepcopy(brush_entry["material"]),
        "xy_fit": xy_fit,
        "z_scale": 1.0,
        "z_offset": 0.0,
        "fit_to_tile_height": False,
        "cast_shadows": not is_transparent,
        "keep_base_plateau": not is_transparent,
    }


def _build_tile_style_rule(brushes: list[dict[str, Any]], *, max_variants: int = 4) -> dict[str, Any]:
    """Build a coordinate-free `TileStyleRule` from 1..max_variants catalog brush entries."""
    picked = brushes[:max_variants]
    any_transparent = any(b.get("blend_mode") == "transparent" for b in picked)
    variants = [_build_tile_mesh_spec(b) for b in picked]
    rule: dict[str, Any] = {
        "mesh_variants": variants,
        "hide_base_surface": True,
        "hide_base_cell": any_transparent,
        "skip_outer_skirt": any_transparent,
    }
    return rule


def _select_edge_trims(props_catalog: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Conservatively pick at most 1 clean balustrade/railing prop for `edge_trims`."""
    candidates: list[tuple[int, float, dict[str, Any]]] = []
    for pr in props_catalog:
        if pr.get("blend_mode") == "transparent":
            continue
        pid = pr["prop_id"].lower()
        if not any(k in pid for k in _RAILING_KEYWORDS):
            continue
        sz = pr.get("size") or [0.0, 0.0, 0.0]
        if len(sz) != 3:
            continue
        sx, sy, sz_z = float(sz[0]), float(sz[1]), float(sz[2])
        long_xy = max(sx, sy)
        short_xy = min(sx, sy)
        if not (0.65 <= long_xy <= 2.4 and 0.02 <= short_xy <= 0.35 and 0.15 <= sz_z <= 0.75):
            continue
        # Prefer pieces closest to 1.0 tile length with higher reuse
        score_len = abs(long_xy - 1.0)
        candidates.append((int(pr.get("uses", 1)), -score_len, pr))
    if not candidates:
        return []
    candidates.sort(key=lambda t: (t[0], t[1]), reverse=True)
    best = candidates[0][2]
    return [
        {
            "name": f"trim_{best['prop_id']}",
            "match": "highland_outer",
            "align": "base_on_surface",
            "mesh_path": best["mesh_path"],
            "material": copy.deepcopy(best["material"]),
            "length_axis": "auto",
            "length_fit": 1.0,
            "thickness_scale": 1.0,
            "z_scale": 1.0,
            "outward_offset": 0.48,
            "z_offset": 0.0,
            "yaw_offset_deg": 0.0,
            "cast_shadows": False,
            "receive_shadows": True,
        }
    ]


def _select_under_supports(props_catalog: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Conservatively pick at most 1 clean sturdy square/round pillar/pier for `under_supports`."""
    candidates: list[tuple[int, dict[str, Any]]] = []
    for pr in props_catalog:
        if pr.get("blend_mode") == "transparent":
            continue
        pid = pr["prop_id"].lower()
        if not any(k in pid for k in ("pillar", "pier", "column", "zhu")):
            continue
        if any(k in pid for k in _EXCLUDE_BACKDROP_KEYWORDS) or "diban" in pid:
            continue
        sz = pr.get("size") or [0.0, 0.0, 0.0]
        if len(sz) != 3:
            continue
        sx, sy, sz_z = float(sz[0]), float(sz[1]), float(sz[2])
        max_xy = max(sx, sy)
        min_xy = min(sx, sy)
        if not (
            0.35 <= min_xy
            and max_xy <= 1.35
            and (max_xy / max(min_xy, 0.01)) <= 2.2
            and 1.2 <= sz_z <= 6.0
            and sz_z >= 1.5 * max_xy
        ):
            continue
        candidates.append((int(pr.get("uses", 1)), pr))
    if not candidates:
        return []
    candidates.sort(key=lambda t: t[0], reverse=True)
    best = candidates[0][1]
    return [
        {
            "name": f"support_{best['prop_id']}",
            "mesh_path": best["mesh_path"],
            "material": copy.deepcopy(best["material"]),
            "stride_x": 3,
            "stride_y": 3,
            "z_offset": 0.06,
            "scale": [1.0, 1.0, 1.0],
            "only_highland": False,
            "random_yaw": True,
            "cast_shadows": False,
            "receive_shadows": True,
        }
    ]


def _select_backdrop_ring(props_catalog: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Conservatively pick 1 clean 3D peripheral building/tree skyline ring on N/E/W sides."""
    candidates: list[tuple[int, float, dict[str, Any]]] = []
    for pr in props_catalog:
        if pr.get("blend_mode") == "transparent":
            continue
        role = pr.get("role")
        if role not in ("building", "foliage", "landmark"):
            continue
        pid = pr["prop_id"].lower()
        if any(k in pid for k in _EXCLUDE_BACKDROP_KEYWORDS) or any(k in pid for k in ("door", "jiazi", "diban")):
            continue
        sz = pr.get("size") or [0.0, 0.0, 0.0]
        if len(sz) != 3:
            continue
        sx, sy, sz_z = float(sz[0]), float(sz[1]), float(sz[2])
        max_xy = max(sx, sy)
        min_xy = min(sx, sy)
        # Solid 3D upright silhouette (reject paper-thin walls/racks/cards with min_xy < 0.45)
        if not (0.45 <= min_xy and 1.0 <= max_xy <= 4.5 and 1.2 <= sz_z <= 6.0 and sz_z >= 0.45 * max_xy):
            continue
        role_prio = 2 if role == "building" else (1 if role == "foliage" else 0)
        candidates.append((role_prio, sz_z, pr))
    if not candidates:
        return []
    candidates.sort(key=lambda t: (t[0], t[1]), reverse=True)
    best = candidates[0][2]
    best_sz = best.get("size") or [2.0, 2.0, 2.5]
    best_max_xy = max(float(best_sz[0]), float(best_sz[1]))
    # Group up to 3 variants sharing the EXACT same material texture_path so single BackdropRingSpec material matches all!
    best_tex = (best.get("material") or {}).get("texture_path")
    variants = [best["mesh_path"]]
    for _, _, pr in candidates[1:]:
        if len(variants) >= 3:
            break
        if (pr.get("material") or {}).get("texture_path") == best_tex and pr["mesh_path"] not in variants:
            variants.append(pr["mesh_path"])
    # Auto-scale perimeter distance & spacing by building footprint so tall buildings never clip the arena!
    distance = round(max(3.6, min(5.5, 2.2 + 0.65 * best_max_xy)), 2)
    spacing = round(max(4.0, min(6.5, 1.2 * best_max_xy + 0.8)), 2)
    return [
        {
            "name": f"backdrop_{best['prop_id']}",
            "mesh_path": best["mesh_path"],
            "mesh_variants": variants,
            "material": copy.deepcopy(best["material"]),
            "align": "base_on_surface",
            "sides": ["N", "E", "W"],
            "distance": distance,
            "spacing": spacing,
            "z_level": 1.3,
            "z_jitter": 0.35,
            "yaw_offset_deg": 0.0,
            "face_inward": True,
            "scale": [1.0, 1.0, 1.0],
            "cast_shadows": False,
            "receive_shadows": True,
        }
    ]


def _official_water_interaction_defaults(
    canonical_id: str,
    water_id: str,
    shader_name: str,
) -> dict[str, Any]:
    """Return verified Option B Terrain x Unit water interaction defaults for official water materials.

    Values are sourced verbatim from Track A1/A2/A3 vanilla probes (WE_Static_WEProfiles,
    WE_Dynamic_WEProfiles, WE_cropland_WEProfiles, WE_pool_sunset_WEProfiles).
    """
    wid_l = water_id.lower()
    if canonical_id in ("act12side", "rogue6_b-6") and (
        wid_l.startswith("mt_dosshore_water") or wid_l == "effect_watematerial_01"
    ):
        return {
            "spine_intersect": True,
            "spine_intersect_mode": "water",
            "spine_intersect_scope": "global",
            "spine_tint_color": [0.0, 0.5431, 0.7721, 0.547],
            "spine_height_tweak": 0.8,
            "spine_height_offset": 0.0,
            "distort_enable": True,
            "dynamic_tide": False,
        }
    if canonical_id == "act31side" and wid_l.startswith("mt_cropland_water"):
        return {
            "spine_intersect": True,
            "spine_intersect_mode": "water",
            "spine_intersect_scope": "global",
            "spine_tint_color": [0.7426, 0.7426, 0.7426, 0.502],
            "spine_height_tweak": 1.0,
            "spine_height_offset": 0.04,
            "distort_enable": False,
            "dynamic_tide": False,
        }
    if canonical_id == "act27side" and wid_l.startswith("mt_pool_water"):
        return {
            "spine_intersect": True,
            "spine_intersect_mode": "water",
            "spine_intersect_scope": "tiles",
            "spine_tint_color": [0.0, 0.5431, 0.7721, 0.547],
            "spine_height_tweak": 0.8,
            "spine_height_offset": 0.03,
            "distort_enable": True,
            "dynamic_tide": False,
        }
    return {}


def _water_primary_sort_key(item: dict[str, Any]) -> tuple[Any, ...]:
    """Deterministic ordering placing each theme's canonical primary daytime water first."""
    wid = item["water_id"].lower()
    is_night = 1 if ("night" in wid or "dark" in wid) else 0
    is_aux = 1 if any(k in wid for k in ("bg_modify", "effect_watematerial", "boating", "poolwater", "fogwater", "cave_sandbox")) else 0
    is_high = 1 if "_high" in wid else 0
    # Prefer exact *_water or *_water_01 / *_water01 / *_water1 over numbered variants 2/3/4
    m = re.search(r"(\d+)$", wid)
    num_rank = int(m.group(1)) if m else 0
    if num_rank == 1:
        num_rank = 0
    # Prefer red mirror lake water01 on rogue5_4-3 (matching IS6-4-3 crimson mirror lake theme)
    is_non_red_mirror = 1 if (item["canonical_theme_id"] == "rogue5_4-3" and "red" not in wid) else 0
    # Prefer non-sunset default on act27side only after water_sunset? Keep MT_pool_water first, sunset second!
    is_sunset = 1 if "sunset" in wid else 0
    return (is_night, is_aux, is_non_red_mirror, is_high, is_sunset, num_rank, len(wid), wid)


def scan_official_water_materials(
    ab_win_root: Path | None = None,
    cab_index_path: Path = DEFAULT_CAB_INDEX_PATH,
    target_theme_labels: set[str] | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Scan official Arknights ``arts/maps/<theme>/*.ab`` bundles for authentic water Materials.

    Returns ``(waters_by_canonical_id, all_water_entries)``.
    Uses exact Unity shader identification + per-material minimal ``dep_bundles`` resolution
    from ``m_Shader`` and non-NULL ``m_TexEnvs`` so zero non-water materials sneak in and
    zero external CAB dependencies are missed.
    """
    import UnityPy

    _ensure_lz4ak_decoder()
    if ab_win_root is None:
        ab_win_root = default_client_ab_root("Windows")
    if not ab_win_root.exists():
        return {}, []

    cab_idx: dict[str, dict[str, Any]] = {}
    if cab_index_path.is_file():
        try:
            cab_idx = dict(json.loads(cab_index_path.read_text(encoding="utf-8")).get("cabs") or {})
        except Exception:
            cab_idx = {}

    # Always index all shader bundles so exact shader names & CAB paths are 100% up-to-date
    shader_by_cab_pid: dict[tuple[str, int], tuple[str, str]] = {}
    shader_bundles = list(ab_win_root.glob("*shader*.ab"))
    if (ab_win_root / "shaders").exists():
        shader_bundles.extend(sorted((ab_win_root / "shaders").rglob("*.ab")))
    for sb in shader_bundles:
        rel = sb.relative_to(ab_win_root).as_posix()
        try:
            env = UnityPy.load(str(sb))
        except Exception:
            continue
        for a in env.assets:
            cab_idx.setdefault(a.name.lower(), {"rel": rel, "exts": []})
        for o in env.objects:
            if o.type.name == "Shader":
                try:
                    stt = o.read_typetree()
                    sname = (stt.get("m_ParsedForm") or {}).get("m_Name") or stt.get("m_Name") or ""
                    if sname:
                        shader_by_cab_pid[(o.assets_file.name.lower(), o.path_id)] = (sname, rel)
                except Exception:
                    pass

    # Index arts/maps CABs too if not already in cab_idx
    arts_maps = ab_win_root / "arts" / "maps"
    label_to_cids: dict[str, list[str]] = defaultdict(list)
    for cid, meta in OFFICIAL_THEMES.items():
        label_to_cids[meta["theme_label"].lower()].append(cid)

    effective_labels: set[str] | None = None
    if target_theme_labels is not None:
        effective_labels = {str(x).lower() for x in target_theme_labels}
        effective_labels.add("common")

    # Scan arts/maps/<theme_dir>/**/*.ab (always index common/ CABs for shared textures!)
    raw_by_tdir: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if arts_maps.exists():
        for ab_path in sorted(arts_maps.rglob("*.ab")):
            rel = ab_path.relative_to(ab_win_root).as_posix()
            parts = rel.split("/")
            tdir = parts[2].lower() if len(parts) >= 3 else ""
            if not tdir:
                continue
            if effective_labels is not None and tdir not in effective_labels:
                continue
            try:
                env = UnityPy.load(str(ab_path))
            except Exception:
                continue
            for a in env.assets:
                cab_idx.setdefault(a.name.lower(), {"rel": rel, "exts": []})
            if tdir == "common":
                continue

            container_by_pid: dict[int, str] = {}
            local_shaders: dict[int, str] = {}
            for o in env.objects:
                if o.type.name == "AssetBundle":
                    try:
                        for cp, info in (o.read_typetree().get("m_Container") or []):
                            pid = int((info.get("asset") or {}).get("m_PathID", 0))
                            if pid:
                                container_by_pid[pid] = str(cp)
                    except Exception:
                        pass
                elif o.type.name == "Shader":
                    try:
                        stt = o.read_typetree()
                        local_shaders[o.path_id] = (
                            (stt.get("m_ParsedForm") or {}).get("m_Name")
                            or stt.get("m_Name")
                            or ""
                        )
                    except Exception:
                        pass

            for o in env.objects:
                if o.type.name != "Material":
                    continue
                try:
                    tt = o.read_typetree()
                except Exception:
                    continue
                mname = str(tt.get("m_Name") or "").strip()
                if not mname:
                    continue
                exts = [Path(e.path).name.lower() for e in o.assets_file.externals]
                sh_ref = tt.get("m_Shader") or {}
                sh_fid = int(sh_ref.get("m_FileID", 0))
                sh_pid = int(sh_ref.get("m_PathID", 0))
                used_cabs: list[str] = []
                if sh_fid == 0:
                    sh_name = local_shaders.get(sh_pid, "")
                elif 0 < sh_fid <= len(exts):
                    scab = exts[sh_fid - 1]
                    used_cabs.append(scab)
                    sh_name = shader_by_cab_pid.get((scab, sh_pid), ("", ""))[0]
                else:
                    sh_name = ""

                is_local_flow_water = (
                    sh_fid == 0
                    and "water" in mname.lower()
                    and bool(sh_name)
                    and "waterwheel" not in mname.lower()
                )
                if sh_name not in OFFICIAL_WATER_SHADERS and not is_local_flow_water:
                    continue

                sp = tt.get("m_SavedProperties") or {}
                bound_tex: set[str] = set()
                for tk, tv in (sp.get("m_TexEnvs") or []):
                    tr = (tv or {}).get("m_Texture") or {}
                    tfid = int(tr.get("m_FileID", 0))
                    tpid = int(tr.get("m_PathID", 0))
                    if tpid != 0:
                        bound_tex.add(str(tk))
                        if 0 < tfid <= len(exts):
                            used_cabs.append(exts[tfid - 1])

                dep_rels: list[str] = []
                dep_abs: list[str] = []
                for cab in used_cabs:
                    info = cab_idx.get(cab)
                    if not info:
                        continue
                    drel = str(info["rel"])
                    if drel != rel and drel not in dep_rels:
                        dabs = ab_win_root / drel
                        if dabs.is_file():
                            dep_rels.append(drel)
                            dep_abs.append(str(dabs.resolve()))

                if sh_name in OFFICIAL_WATER_SHADERS:
                    family, attach_we = OFFICIAL_WATER_SHADERS[sh_name]
                    if sh_name == "Torappu/Scene/Special/ReflectHighlightWater":
                        if (
                            "_SkyStrengthMap" in bound_tex
                            or any(k in mname.lower() for k in ("mirror", "cropland", "bamboo"))
                        ):
                            family = "planar_mirror"
                        else:
                            family = "flowmap_dualnormal"
                        attach_we = True
                else:
                    family, attach_we = "shore_mask", False

                default_colors: dict[str, list[float]] = {}
                for ck, cv in (sp.get("m_Colors") or []):
                    if not isinstance(cv, dict):
                        continue
                    ck_s = str(ck)
                    if ck_s in _WATER_COLOR_PROP_KEYS or "color" in ck_s.lower():
                        vals = [float(cv.get(ch, 0.0)) for ch in ("r", "g", "b", "a")]
                        if all(math.isfinite(x) for x in vals):
                            default_colors[ck_s] = [round(x, 4) for x in vals]

                default_floats: dict[str, float] = {}
                for fk, fv in (sp.get("m_Floats") or []):
                    fk_s = str(fk)
                    if any(sub in fk_s.lower() for sub in _WATER_FLOAT_PROP_SUBSTRS):
                        try:
                            ff = float(fv)
                        except (TypeError, ValueError):
                            continue
                        if math.isfinite(ff):
                            default_floats[fk_s] = round(ff, 4)

                cpath = container_by_pid.get(o.path_id, "")
                raw_by_tdir[tdir].append({
                    "water_id": mname,
                    "theme_dir": tdir,
                    "shader_name": sh_name,
                    "bundle_rel": rel,
                    "bundle_path": str(ab_path.resolve()),
                    "_used_cabs": list(used_cabs),
                    "dep_bundle_rels": [],
                    "dep_bundles": [],
                    "asset_name": cpath or mname,
                    "material_name": mname,
                    "water_family": family,
                    "attach_water_effect": bool(attach_we),
                    "default_colors": default_colors,
                    "default_floats": default_floats,
                })

    # Pass 2: Resolve dep_bundles AFTER all arts/maps & common/ CABs are indexed (works with 0 cab_index_v1.json)
    for wlist in raw_by_tdir.values():
        for raw_w in wlist:
            rel = raw_w["bundle_rel"]
            dep_rels: list[str] = []
            dep_abs: list[str] = []
            for cab in raw_w.pop("_used_cabs", []):
                info = cab_idx.get(cab)
                if not info:
                    continue
                drel = str(info["rel"]).replace("\\", "/")
                if drel != rel and drel not in dep_rels:
                    dabs = ab_win_root / drel
                    if dabs.is_file():
                        dep_rels.append(drel)
                        dep_abs.append(str(dabs.resolve()))
            raw_w["dep_bundle_rels"] = dep_rels
            raw_w["dep_bundles"] = dep_abs

    # Map discovered materials to official canonical theme IDs
    # (Also wire verified cross-theme donor water bundles used by act34side_06 & rogue6_b-6!)
    cross_theme_water_dirs = {
        "act34side_06": "map_deepsea",
        "rogue6_b-6": "map_doss_shore",
    }

    waters_by_cid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    all_entries: list[dict[str, Any]] = []
    seen_global: set[tuple[str, str]] = set()

    for cid in list_official_themes():
        tdir = OFFICIAL_THEMES[cid]["theme_label"].lower()
        source_tdir = tdir if raw_by_tdir.get(tdir) else cross_theme_water_dirs.get(cid, "")
        if not source_tdir or not raw_by_tdir.get(source_tdir):
            continue
        dedup_local: set[str] = set()
        items: list[dict[str, Any]] = []
        for raw_w in raw_by_tdir[source_tdir]:
            wid = raw_w["water_id"]
            if wid in dedup_local:
                continue
            dedup_local.add(wid)
            opt_b = _official_water_interaction_defaults(cid, wid, raw_w["shader_name"])
            entry = {
                "water_id": wid,
                "canonical_theme_id": cid,
                "shader_name": raw_w["shader_name"],
                "bundle_rel": raw_w["bundle_rel"],
                "bundle_path": raw_w["bundle_path"],
                "dep_bundle_rels": list(raw_w["dep_bundle_rels"]),
                "dep_bundles": list(raw_w["dep_bundles"]),
                "asset_name": raw_w["asset_name"],
                "material_name": raw_w["material_name"],
                "water_family": raw_w["water_family"],
                "attach_water_effect": bool(raw_w["attach_water_effect"] or opt_b.get("spine_intersect") or opt_b.get("distort_enable")),
                "default_colors": copy.deepcopy(raw_w["default_colors"]),
                "default_floats": copy.deepcopy(raw_w["default_floats"]),
            }
            if opt_b:
                entry.update(copy.deepcopy(opt_b))
            items.append(entry)
        items.sort(key=_water_primary_sort_key)
        waters_by_cid[cid] = items
        for entry in items:
            gkey = (cid, entry["water_id"])
            if gkey not in seen_global:
                seen_global.add(gkey)
                all_entries.append(entry)

    return dict(waters_by_cid), all_entries


def _build_water_preset(
    canonical_id: str,
    dossier_entry: dict[str, Any],
    surfaces: dict[str, dict[str, Any]],
    theme_waters: list[dict[str, Any]] | None = None,
    pack_dir: Path | None = None,
) -> dict[str, Any] | None:
    """Build ``defaults.json['water_preset']`` pointing to the theme's authentic official water Material.

    Falls back to a clean standalone preset only if a water-flagged theme has no native
    water-shader Material in ``arts/maps/``.
    """
    basin = copy.deepcopy(surfaces["pit"])
    # Use authentic verbatim official sunlit sand seabed on act12side when present in pack textures!
    if canonical_id == "act12side" and pack_dir is not None:
        sand_alb = "textures/TX_Doss_shore_sandground_A_opaque.png"
        if (pack_dir / sand_alb).is_file():
            sand_basin: dict[str, Any] = {
                "texture_path": sand_alb,
                "blend_mode": "opaque",
                "glossiness": 0.22,
                "metallic": 0.0,
            }
            sand_nrm = "textures/TX_Doss_shore_sandground_N_N.png"
            if (pack_dir / sand_nrm).is_file():
                sand_basin["normal_path"] = sand_nrm
                sand_basin["bump_scale"] = 1.0
            sand_met = "textures/TX_Doss_shore_sandground_M_M.png"
            if (pack_dir / sand_met).is_file():
                sand_basin["metallic_path"] = sand_met
            basin = sand_basin

    if theme_waters:
        primary = theme_waters[0]
        is_mirror = primary["water_family"] == "planar_mirror"
        out_wp: dict[str, Any] = {
            "water_id": primary["water_id"],
            "preset_name": f"{canonical_id}:{primary['water_id']}",
            "shader_name": primary["shader_name"],
            "bundle_rel": primary["bundle_rel"],
            "bundle_path": primary["bundle_path"],
            "dep_bundles": list(primary["dep_bundles"]),
            "asset_name": primary["asset_name"],
            "material_name": primary["material_name"],
            "water_family": primary["water_family"],
            "attach_water_effect": bool(primary["attach_water_effect"]),
            "color_overrides": {},
            "float_overrides": {},
            "surface": {
                "bundle_path": primary["bundle_path"],
                "dep_bundles": list(primary["dep_bundles"]),
                "asset_name": primary["asset_name"],
                "color_overrides": {},
                "float_overrides": {},
                "render_queue": 2960,
            },
            "basin": basin,
            "surface_z": 0.14,
            "basin_depth": 0.55,
            "rebind_host_water_effect": False,
            "is_planar_mirror": is_mirror,
        }
        for opt_k in (
            "spine_intersect",
            "spine_intersect_mode",
            "spine_intersect_scope",
            "spine_tint_color",
            "spine_height_tweak",
            "spine_height_offset",
            "distort_enable",
            "dynamic_tide",
            "invisible_surface",
        ):
            if opt_k in primary and primary[opt_k] is not None:
                out_wp[opt_k] = copy.deepcopy(primary[opt_k])
        return out_wp

    if not dossier_entry.get("has_water"):
        return None
    tlabel = str(dossier_entry.get("theme_label", "")).lower()
    tags_str = " ".join(dossier_entry.get("tags") or []).lower()
    if any(k in tlabel or k in tags_str for k in ("ice", "snow", "kjerag", "tundra", "冰雪")):
        preset_name, tint, alpha, gloss = "icy_glacial", [0.52, 0.78, 0.92], 0.68, 0.88
    elif any(k in tlabel for k in ("jungle", "cropland", "reed", "courtyard", "shangshu", "bamboo")):
        preset_name, tint, alpha, gloss = "paddy_canal", [0.34, 0.56, 0.48], 0.66, 0.80
    elif any(k in tlabel for k in ("deepsea", "seanest", "aegir", "boat", "lhouse", "klms", "salviento")):
        preset_name, tint, alpha, gloss = "deep_ocean", [0.18, 0.38, 0.54], 0.78, 0.86
    else:
        preset_name, tint, alpha, gloss = "clear_turquoise", [0.28, 0.68, 0.76], 0.68, 0.85

    return {
        "preset_name": preset_name,
        "surface": {
            "blend_mode": "transparent",
            "render_queue": 2960,
            "tint": tint,
            "alpha": alpha,
            "glossiness": gloss,
            "metallic": 0.08,
        },
        "basin": basin,
        "surface_z": 0.14,
        "basin_depth": 0.55,
        "rebind_host_water_effect": False,
        "is_planar_mirror": False,
    }


def _compute_fallback_bg_color(lighting: dict[str, Any], mc: dict[str, Any]) -> list[float]:
    fb = mc.get("fallback_bg_color")
    if isinstance(fb, list) and len(fb) == 3:
        return [round(_clamp(float(c), 0.02, 0.75), 4) for c in fb]
    amb = lighting.get("ambient") or {}
    grd = amb.get("ground") or [0.24, 0.26, 0.30]
    sky = amb.get("sky") or [0.45, 0.50, 0.58]
    return [
        round(_clamp(0.45 * float(grd[i]) + 0.15 * float(sky[i]), 0.03, 0.48), 4)
        for i in range(3)
    ]


# ---------------------------------------------------------------------------
# Unified 3-Module Theme Adapter: Mechanics Preset Synthesis (121 Themes)
# ---------------------------------------------------------------------------
VALID_HIGHLIGHT_CAMERA_MODES = ("none", "auto", "night", "pollute", "fog")

# Multi-mechanic anthology series where we inspect the representative stage's OWN
# level doc rather than merging all unrelated stages across the entire series.
_ANTHOLOGY_SERIES = frozenset((
    "ro1", "ro2", "ro3", "ro4", "ro5", "ro6",
    "memory", "campaign", "crisis_v2", "act1museum",
))

# Stage-specific coordinate / UI / audio / camera-plugin keys stripped from generic reusable presets
_COORD_BOUND_BB_PREFIXES = (
    "rect_", "boundary_", "pos_", "tile_pos", "init_pollut_value",
    "camera_plugin_name", "extra_load_bgm", "ui_plugin_name", "ui_plugin_path",
    "ban_", "forbid_", "spawn_", "route_",
    "enable_war_fog", "enable_camera", "camera_", "construct_",
    "disable_character_gbuff", "disable_enemy_gbuff",
)

_NON_FUNCTIONAL_TILE_KEYS = frozenset((
    "tile_road", "tile_floor", "tile_wall", "tile_forbidden",
    "tile_start", "tile_end", "tile_flystart", "tile_empty",
))


class _MechanicsAuditContext:
    """Loads ground-truth PC 2.8.01 audit tables & shared FlatBuffers reader once per export run."""

    def __init__(self) -> None:
        self.levels_scan: dict[str, Any] = (
            json.loads(DEFAULT_LEVELS_SCAN_PATH.read_text(encoding="utf-8"))
            if DEFAULT_LEVELS_SCAN_PATH.is_file()
            else {}
        )
        self.per_series: dict[str, dict[str, Any]] = self.levels_scan.get("per_series_index") or {}

        env_scan = (
            json.loads(DEFAULT_ENV_SCAN_PATH.read_text(encoding="utf-8"))
            if DEFAULT_ENV_SCAN_PATH.is_file()
            else {}
        )
        env_prefabs = (env_scan.get("env_systems") or {}).get("prefabs") or []
        self.valid_env_prefabs: dict[str, dict[str, Any]] = {
            str(p["prefab_key"]): p for p in env_prefabs if isinstance(p, dict) and p.get("prefab_key")
        }

        self.valid_traps: set[str] = set()
        char_table_path = resolve_client_data_file("character_table.json") or DEFAULT_LIVE_CHAR_TABLE_PATH
        if char_table_path.is_file():
            raw_ct = json.loads(char_table_path.read_text(encoding="utf-8"))
            chars = raw_ct.get("Characters") if isinstance(raw_ct.get("Characters"), dict) else raw_ct
            if isinstance(chars, dict):
                self.valid_traps = {k for k in chars if str(k).startswith(("trap_", "token_"))}

        self.valid_enemies: set[str] = set()
        enemy_hb_path = resolve_client_data_file("enemy_handbook_table.json") or DEFAULT_LIVE_ENEMY_TABLE_PATH
        if enemy_hb_path.is_file():
            raw_eh = json.loads(enemy_hb_path.read_text(encoding="utf-8"))
            edata = raw_eh.get("EnemyData") or raw_eh.get("enemyData") or {}
            if isinstance(edata, dict):
                self.valid_enemies.update(edata.keys())
        enemy_db_path = resolve_client_data_file("enemy_database.json") or DEFAULT_LIVE_ENEMY_DB_PATH
        if enemy_db_path.is_file():
            raw_edb = json.loads(enemy_db_path.read_text(encoding="utf-8"))
            elist = raw_edb.get("Enemies") or raw_edb.get("enemies") or []
            if isinstance(elist, list):
                for eobj in elist:
                    if isinstance(eobj, dict):
                        ek = str(eobj.get("Key") or eobj.get("key") or "").strip()
                        if ek:
                            self.valid_enemies.add(ek)
            elif isinstance(elist, dict):
                self.valid_enemies.update(elist.keys())

        # Shared FlatBuffers reader (opened once -> <2s for all 105 live representative stages)
        self._stage_cache: dict[str, dict[str, Any] | None] = {}
        self._fb_ready = False
        self._stages_idx: Any = None
        self._resolve_stage_spec: Any = None
        self._reader: Any = None
        self._index: Any = None
        self._objects: Any = None
        self._TableReader: Any = None
        self._init_fb_reader()

    def _init_fb_reader(self) -> None:
        src_dir = ARK_BATTLE_ROOT / "src"
        if str(src_dir) not in sys.path:
            sys.path.insert(0, str(src_dir))
        try:
            from arkbattle.sandbox import load_stage_index, resolve_stage_spec
            from arkstudio.core.layout import ResourceLayout
            from arkstudio.core.runtime_paths import CODEC_SOURCE, PYTHON_TOOLS, STATE
            from arkstudio.materials.catalog.store import CatalogReader, TableReader
            from arkstudio.materials.context import client_source, material_directory
            from arkstudio.materials.formats.index_reader import Materials, ObjectReader, ResourceIndex

            self._stages_idx = load_stage_index(STATE)
            self._resolve_stage_spec = resolve_stage_spec
            key = material_directory(state=STATE)
            directory = ResourceLayout(STATE).catalog(key)
            self._reader = CatalogReader(
                ResourceLayout(STATE).materials(key),
                directory / "resources.sqlite",
                PYTHON_TOOLS,
                CODEC_SOURCE,
                state=STATE,
            )
            self._index = ResourceIndex(directory / "resources.sqlite")
            source = client_source(key, state=STATE)
            materials = Materials(self._reader.materials, source)
            self._objects = ObjectReader(self._reader.unity, self._index, materials)
            self._TableReader = TableReader
            self._fb_ready = True
        except Exception:
            self._fb_ready = False

    def close(self) -> None:
        if self._index is not None:
            try:
                self._index.close()
            except Exception:
                pass
            self._index = None

    def load_live_stage_doc(self, stage_id: str) -> dict[str, Any] | None:
        if stage_id in self._stage_cache:
            return self._stage_cache[stage_id]
        if not self._fb_ready:
            self._stage_cache[stage_id] = None
            return None
        doc: dict[str, Any] | None = None
        try:
            st = self._resolve_stage_spec(self._stages_idx, stage_id)
            if st is not None and st.get("levelId"):
                logical = "gamedata/levels/" + str(st["levelId"]).lower()
                raw_bytes = self._objects.text(self._index.asset(logical))
                parser = self._TableReader(memoryview(raw_bytes)[128:], self._reader.schema)
                root = parser.indirect(0)
                doc = parser.object(
                    root,
                    "Torappu.LevelData",
                    "level",
                    {
                        "options",
                        "mapData",
                        "runes",
                        "globalBuffs",
                        "predefines",
                        "enemyDbRefs",
                    },
                )
        except Exception:
            doc = None
        self._stage_cache[stage_id] = doc
        return doc


def _sanitize_blackboard_entries(raw_bb: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Strip the 'key' routing entry and stage-specific coordinate strings from an env blackboard."""
    out: list[dict[str, Any]] = []
    for item in raw_bb or []:
        if not isinstance(item, dict):
            continue
        k = str(item.get("key") or "").strip()
        if not k or k == "key":
            continue
        kl = k.lower()
        if any(kl.startswith(pfx) for pfx in _COORD_BOUND_BB_PREFIXES):
            continue
        vs = item.get("valueStr")
        if isinstance(vs, str) and (("(" in vs and ")" in vs) or ("," in vs and ":" in vs)):
            continue
        val = item.get("value", 0.0)
        try:
            fval = round(float(val), 4) if math.isfinite(float(val)) else 0.0
        except (TypeError, ValueError):
            fval = 0.0
        out.append({
            "key": k,
            "value": fval,
            "valueStr": str(vs) if vs is not None else None,
        })
    return out


def _mask_to_label(val: Any, kind: str) -> Any:
    if isinstance(val, str):
        return val
    try:
        iv = int(val)
    except (TypeError, ValueError):
        return "ALL"
    if kind == "profession" and iv in (0, 1023, -1):
        return "ALL"
    if kind == "buildable" and iv in (0, 3, -1):
        return "ALL"
    return iv


# Curated ground-truth overrides for Tier 1/2/3 benchmarks & historical non-live series.
# Every prefab_key, trap ID, and enemy ID is verified against PC 2.8.01 live client tables!
_CURATED_MECHANICS_OVERRIDES: dict[str, dict[str, Any]] = {
    "act47side": {
        "tier": 1,
        "summary": "600m Buoyancy floating airships (act47side): env_038_act47side + per-cell ground graphics (Tile.drop_out) + buoyant tile_balloon / tile_balloon_fbd decks.",
        "env_systems": [
            {"prefab_key": "env_038_act47side", "blackboard": [], "profession_mask": "ALL", "buildable_mask": "ALL"},
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": True,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_balloon", "tile_balloon_fbd", "tile_fence_bound", "tile_hole"],
        "recommended_traps": [],
        "recommended_enemies": ["enemy_10153_nsblon", "enemy_10150_nsheat", "enemy_10151_nspace", "enemy_1579_nstmom"],
    },
    "act25side": {
        "tier": 1,
        "summary": "Lone Trail gravity inversion (act25side): env_006_act25side_extra + map_tag 'act25side_extra' + tile_grvtybtn pressure plates, trap_121_gractrl terminals, and enemy_1334_ristar planetary boulders.",
        "env_systems": [
            {"prefab_key": "env_006_act25side_extra", "blackboard": [], "profession_mask": "ALL", "buildable_mask": "ALL"},
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": ["act25side_extra"],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_grvtybtn", "tile_ristar_road", "tile_ristar_road_forbidden", "tile_fence_bound", "tile_hole"],
        "recommended_traps": ["trap_121_gractrl"],
        "recommended_enemies": ["enemy_1334_ristar"],
    },
    "act13side": {
        "tier": 2,
        "summary": "Near Light darkness & directional vision (act13side): map_tag 'night' + night_map_default + zero-donor HighlightCamera (mode='night') + Kazimierz neon lamps & knight candles.",
        "env_systems": [],
        "global_buffs": [
            {"prefab_key": "night_map_default", "blackboard": []},
        ],
        "extra_runes": [],
        "map_tags": ["night"],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": True,
        "highlight_camera_mode": "night",
        "functional_tile_keys": ["tile_smog", "tile_healing", "tile_defbreak", "tile_bigforce", "tile_telin", "tile_telout", "tile_fence"],
        "recommended_traps": ["trap_048_neonlamp", "trap_049_candle", "trap_001_crate"],
    },
    "act31side": {
        "tier": 2,
        "summary": "Here A People Sows cropland blight & irrigation (act31side): env_010_act31side_pollute + HighlightCamera (mode='pollute'); custom maps can pass init_pollut_value='<row>,<col>:100' to seed blighted cells.",
        "env_systems": [
            {
                "prefab_key": "env_010_act31side_pollute",
                "blackboard": [
                    {"key": "hp_recovery_per_sec", "value": 50.0, "valueStr": None},
                    {"key": "damage_ratio", "value": 3.0, "valueStr": None},
                    {"key": "basic_damage", "value": 20.0, "valueStr": None},
                    {"key": "first_basic_damage", "value": 100.0, "valueStr": None},
                    {"key": "first_damage_ratio", "value": 9.0, "valueStr": None},
                ],
                "profession_mask": "ALL",
                "buildable_mask": "ALL",
            },
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": True,
        "highlight_camera_mode": "pollute",
        "functional_tile_keys": ["tile_pollution_road", "tile_pollution_roadf", "tile_pollution_wall", "tile_pollution_wallf", "tile_fence_bound", "tile_hole"],
        "recommended_traps": ["trap_139_dhtl", "trap_140_dhsb", "trap_146_dhdcr"],
    },
    "sandbox_1": {
        "tier": 2,
        "summary": "Reclamation Algorithm fog-of-war & expedition terrain (sandbox_1): env_004_fog + map_tag 'sandbox_1' + HighlightCamera (mode='fog') + beacon & destructible resource traps.",
        "env_systems": [
            {"prefab_key": "env_004_fog", "blackboard": [], "profession_mask": "ALL", "buildable_mask": "ALL"},
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": ["sandbox_1"],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": True,
        "highlight_camera_mode": "fog",
        "functional_tile_keys": ["tile_xbdpsea", "tile_richfd", "tile_puddle", "tile_steam", "tile_pollution_road", "tile_corrosion_2", "tile_grass", "tile_volcano", "tile_hole"],
        "recommended_traps": ["trap_459_xblight", "trap_413_hiddenstone", "trap_415_trademan", "trap_516_xb2wod", "trap_517_xb2stn", "trap_518_xb2irn", "trap_522_xb2dor"],
    },
    "act40side": {
        "tier": 0,
        "summary": "Such is the Joy of Our Reunion Yan hearths (act40side): warm hearth trap_211_cjgtow & abandoned hearth trap_212_cjbtow with summon branches (no night darkening).",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_fence_bound", "tile_hole", "tile_telin", "tile_telout", "tile_infection"],
        "recommended_traps": ["trap_211_cjgtow", "trap_212_cjbtow", "trap_001_crate"],
        "recommended_enemies": [
            "enemy_10050_cjmeat",
            "enemy_10053_cjman",
            "enemy_10054_cjhot",
            "enemy_10059_cjgfod",
            "enemy_10060_cjbfod",
            "enemy_10061_cjglon",
            "enemy_10062_cjblon",
        ],
    },
    "act45side": {
        "tier": 2,
        "summary": "Historical illumination & shadow-light mechanics (act45side): env_034_act45side_light + HighlightCamera (mode='night').",
        "env_systems": [
            {"prefab_key": "env_034_act45side_light", "blackboard": [], "profession_mask": "ALL", "buildable_mask": "ALL"},
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": True,
        "highlight_camera_mode": "night",
        "functional_tile_keys": ["tile_fence_bound", "tile_hole", "tile_telin", "tile_telout"],
        "recommended_traps": ["trap_257_muulct", "trap_001_crate"],
    },
    "ro2": {
        "tier": 1,
        "summary": "Mizuki & Caerula Arbor Seaborn Roguelike (ro2): map_tag 'rogue_mizuki' + env_027_rogue2enroll3 + trap_079_allydonq (Tide-Hunt Knight).",
        "env_systems": [
            {"prefab_key": "env_027_rogue2enroll3", "blackboard": [], "profession_mask": "ALL", "buildable_mask": "ALL"},
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": ["rogue_mizuki"],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_deepsea", "tile_hole", "tile_telin", "tile_telout", "tile_infection"],
        "recommended_traps": ["trap_079_allydonq", "trap_001_crate"],
    },
    "act36side": {
        "tier": 1,
        "summary": "Delicious on Terra collab battlefield (act36side): act36side_enemy_global_buff + standard functional terrain.",
        "env_systems": [],
        "global_buffs": [
            {"prefab_key": "act36side_enemy_global_buff", "blackboard": []},
        ],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_fence_bound", "tile_hole", "tile_telin", "tile_telout"],
        "recommended_traps": ["trap_001_crate"],
    },
    "act16d5": {
        "tier": 0,
        "summary": "Who Is Real Yin-Yang polarity (act16d5 '晦明之印'): tile_yinyang_road/wall (dynamic=0.0 Yin '晦' vs 1.0 Yang '明', buff_yinyang[same/diff].atk_scale=0.6/1.4) + tile_yinyang_switch + trap_026_inverter.",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": [
            "tile_yinyang_road",
            "tile_yinyang_wall",
            "tile_yinyang_switch",
            "tile_fence",
            "tile_telin",
            "tile_telout",
        ],
        "recommended_traps": ["trap_026_inverter", "trap_001_crate"],
        "recommended_enemies": [
            "enemy_1122_sphond",
            "enemy_1123_spsbr",
            "enemy_1124_spbow",
            "enemy_1125_spshld",
            "enemy_1126_spslme",
            "enemy_1127_sptrkg",
        ],
    },
    "act22side": {
        "tier": 0,
        "summary": "What the Firelight Casts 3D waving reedbeds & mire (act22side): tile_reed/reedf/reedw (RQ=2450 ZWrite=1 depth interleaving + map_tile_blackb_assign burn/extinguish rules) + tile_mire + trap_098_mire.",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [
            {
                "key": "map_tile_blackb_assign",
                "blackboard": [
                    {"key": "tile", "value": 0.0, "valueStr": "tile_reed|tile_reedf|tile_reedw"},
                    {"key": "ignite_duration", "value": 15.0, "valueStr": None},
                    {"key": "extinct_duration", "value": 20.0, "valueStr": None},
                    {"key": "cooldown_duration", "value": 5.0, "valueStr": None},
                    {"key": "damage", "value": 40.0, "valueStr": None},
                    {"key": "ep_damage", "value": 40.0, "valueStr": None},
                ],
                "profession_mask": "ALL",
                "buildable_mask": "ALL",
            },
        ],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": [
            "tile_reed",
            "tile_reedf",
            "tile_reedw",
            "tile_mire",
            "tile_fence_bound",
            "tile_telin",
            "tile_telout",
        ],
        "recommended_traps": ["trap_098_mire", "trap_001_crate"],
        "recommended_enemies": [
            "enemy_1167_dubow",
            "enemy_1166_dusbr",
            "enemy_1286_dumcy",
            "enemy_1288_duskls",
            "enemy_1289_dubmb",
            "enemy_1291_dusrch",
        ],
    },
    "act34side_07": {
        "tier": 0,
        "summary": "Path of Life Aegir seabed Netherbrand creep (act34side_07): tile_creep/tile_creepf (CreepTile mode=0 clean / mode=1 spreading Netherbrand) + trap_061_creep/trap_155_aegiret/trap_156_dsshell + Seaborn enemies.",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": [
            "tile_creep",
            "tile_creepf",
            "tile_fence_bound",
            "tile_hole",
            "tile_telin",
            "tile_telout",
        ],
        "recommended_traps": [
            "trap_061_creep",
            "trap_155_aegiret",
            "trap_156_dsshell",
            "trap_157_bounc2",
        ],
        "recommended_enemies": [
            "enemy_1433_dsbasi",
            "enemy_1434_dsshel",
            "enemy_1436_dsdivi",
            "enemy_1437_dsfull",
            "enemy_1439_dslntf",
            "enemy_1230_dsbudr",
        ],
    },
    "act39side": {
        "tier": 0,
        "summary": "Exodus from the Pale Sea quicksand sinking & hard leg-clipping (act39side): tile_quicksand (move_speed=0.7, interval=0.2, falldown_stack_count=75) + Option B add_quicksand_clip_region (Skeleton-AlphaSplit-WaterClip) + trap_196_cnnon.",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": [
            "tile_quicksand",
            "tile_sandrope",
            "tile_sandrope_2",
            "tile_fence_bound",
            "tile_hole",
        ],
        "recommended_traps": ["trap_196_cnnon", "trap_001_crate"],
        "recommended_enemies": [
            "enemy_10044_wintun",
            "enemy_10043_sailor",
            "enemy_10042_prtrop",
            "enemy_10046_pshark",
            "enemy_10047_shrknt",
            "enemy_10048_prtsld",
        ],
    },
    "act56side": {
        "tier": 1,
        "summary": "Morpheus Lucid Dream Chains (act56side): env_056_act56side_dreamkeeper_manager_iter2 (disable_sp_burst=1, sp_depletion_per_sec=-0.5) + tile_act56side_dream_road/wall (map_v080_trap_01) + trap_340_dctnode.",
        "env_systems": [
            {
                "prefab_key": "env_056_act56side_dreamkeeper_manager_iter2",
                "blackboard": [
                    {"key": "disable_sp_burst", "value": 1.0, "valueStr": None},
                    {"key": "sp_depletion_per_sec", "value": -0.5, "valueStr": None},
                ],
                "profession_mask": "ALL",
                "buildable_mask": "ALL",
            },
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": [
            "tile_act56side_dream_road",
            "tile_act56side_dream_wall",
            "tile_telin",
            "tile_telout",
            "tile_fence_bound",
            "tile_hole",
        ],
        "recommended_traps": ["trap_340_dctnode", "trap_001_crate"],
        "recommended_enemies": [
            "enemy_10243_dctppr",
            "enemy_10244_dctdog",
            "enemy_10245_dcttur",
            "enemy_10246_dcttus",
            "enemy_10249_dctthf",
            "enemy_10252_dctmcn",
        ],
    },
    "act12side": {
        "tier": 0,
        "summary": "Dossoles Holiday rising tide & water mechanics (act12side): map_tag 'water' + tile_deepsea + act12side:MT_Dosshore_water_01 + trap_042_tidectrl (sea_drown[enemy].damage=14000) & trap_040_canoe deployable boats.",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": ["water"],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": [
            "tile_deepsea",
            "tile_deepwater",
            "tile_telin",
            "tile_telout",
            "tile_fence",
            "tile_hole",
            "tile_healing",
        ],
        "recommended_traps": ["trap_042_tidectrl", "trap_040_canoe", "trap_041_fcanon", "trap_046_oxygen"],
        "recommended_enemies": [
            "enemy_1158_divman",
            "enemy_1161_tidmag",
            "enemy_1162_magmot",
            "enemy_1164_bmbmot",
            "enemy_1160_hvyslr",
            "enemy_1163_hvymot",
        ],
    },
    "act38side": {
        "tier": 1,
        "summary": "I Portatori dei Velluti Carnival Fuse & Fever (act38side): env_020_act38side (env_033_fever auto-loads via allow_auto_load=true) + tile_cnvfuse/tile_cnvfuse_fbd (tile blackboard key 'line_inedex') + trap_186_cnvfwks preload.",
        "env_systems": [
            {"prefab_key": "env_020_act38side", "blackboard": [], "profession_mask": "ALL", "buildable_mask": "ALL"},
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": [
            "tile_cnvfuse",
            "tile_cnvfuse_fbd",
            "tile_fence_bound",
            "tile_hole",
            "tile_telin",
            "tile_telout",
            "tile_infection",
        ],
        "recommended_traps": ["trap_186_cnvfwks", "trap_001_crate"],
        "recommended_enemies": [
            "enemy_10041_cnvfire",
            "enemy_10039_cnvber",
            "enemy_10038_cnvpiz",
            "enemy_10031_cnvsld",
            "enemy_10036_cnvpvd",
            "enemy_10037_cnvpcar",
        ],
    },
    "act46side": {
        "tier": 1,
        "summary": "Kjerag Avalanche zone mechanics (act46side): env_037_act46side (5 verified scalar params, clean config_blackboard) + tile blackboard avalanche_index/avalanche_state + trap_264..269 avalanche devices.",
        "env_systems": [
            {
                "prefab_key": "env_037_act46side",
                "blackboard": [
                    {"key": "enemy_avalanche_damage", "value": 5000.0, "valueStr": None},
                    {"key": "char_avalanche_damage_fail", "value": 5000.0, "valueStr": None},
                    {"key": "stun", "value": 10.0, "valueStr": None},
                    {"key": "char_avalanche_damage_success", "value": 750.0, "valueStr": None},
                    {"key": "char_sp", "value": 3.0, "valueStr": None},
                ],
                "profession_mask": "ALL",
                "buildable_mask": "ALL",
            },
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_fence_bound", "tile_hole", "tile_telin", "tile_telout"],
        "recommended_traps": [
            "trap_267_xdmac1",
            "trap_268_xdmac2",
            "trap_269_xdmac3",
            "trap_265_xdice1",
            "trap_264_xdplat",
        ],
        "recommended_enemies": [
            "enemy_10138_xdsnow",
            "enemy_10140_xdbird",
            "enemy_10142_xdturt",
            "enemy_10144_xdelk",
            "enemy_10139_xdseal",
        ],
    },
    "act49side": {
        "tier": 1,
        "summary": "Movable-type glyph printing mechanics (act49side, live in crisis_v2_05-01): env_037_act49side_print_manager (8 verified live scalar params) + tile_character (zi_tile_type=Fortune|Highland|Empty) + 9 verified printing traps.",
        "env_systems": [
            {
                "prefab_key": "env_037_act49side_print_manager",
                "blackboard": [
                    {"key": "print_initial_sp", "value": 18.0, "valueStr": None},
                    {"key": "print_sp", "value": 38.0, "valueStr": None},
                    {"key": "print_dmg_to_enemy", "value": 3000.0, "valueStr": None},
                    {"key": "print_dmg_to_ally", "value": 1000.0, "valueStr": None},
                    {"key": "camp_tile_summon_enemy_id", "value": 0.0, "valueStr": "enemy_10164_tjgxb"},
                    {"key": "camp_tile_summon_cnt", "value": 1.0, "valueStr": None},
                    {"key": "char_yin_initial_sp", "value": 5.0, "valueStr": None},
                    {"key": "char_yin_sp", "value": 10.0, "valueStr": None},
                ],
                "profession_mask": "ALL",
                "buildable_mask": "ALL",
            },
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_character", "tile_characterf", "tile_fence_bound", "tile_hole", "tile_telin", "tile_telout"],
        "recommended_traps": [
            "trap_292_zishan",
            "trap_289_zicai",
            "trap_286_tjgsd",
            "trap_285_tjggt",
            "trap_290_zishi",
            "trap_291_zibin",
            "trap_294_ziyou",
            "trap_295_ziyin",
            "trap_287_baizi",
        ],
        "recommended_enemies": [
            "enemy_10164_tjgxb",
            "enemy_10166_tjgdlb",
            "enemy_10167_tjgsfj_2",
            "enemy_10168_tjgly",
            "enemy_10169_tjgtsz_2",
        ],
    },
    "act50side_05": {
        "tier": 1,
        "summary": "Monster Hunter collab canyon/ruins Dragon-Riding mechanics (act50side): env_039_act50side + env_041_act50side_pycvol + trap_273~277_pyc* / trap_281~284_ctl*.",
        "env_systems": [
            {"prefab_key": "env_039_act50side", "blackboard": [], "profession_mask": "ALL", "buildable_mask": "ALL"},
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_fence_bound", "tile_hole", "tile_telin", "tile_telout"],
        "recommended_traps": [
            "trap_273_pycgp", "trap_274_pyctrn", "trap_275_pycfly", "trap_276_pycstp", "trap_277_pycblk",
            "trap_281_ctlrol", "trap_282_ctlspy", "trap_283_ctlblk", "trap_284_ctlzog",
        ],
        "recommended_enemies": [
            "enemy_10129_pycdog", "enemy_10130_pycpok", "enemy_10131_pycshd", "enemy_10132_pyceat",
            "enemy_10133_pycrol", "enemy_10134_pycspy", "enemy_10136_pycblk", "enemy_10137_pycvol",
        ],
    },
    "act50side_08": {
        "tier": 1,
        "summary": "Monster Hunter collab citadel Dragon-Riding mechanics (act50side): env_039_act50side + env_041_act50side_pycvol + trap_273~277_pyc* / trap_281~284_ctl*.",
        "env_systems": [
            {"prefab_key": "env_039_act50side", "blackboard": [], "profession_mask": "ALL", "buildable_mask": "ALL"},
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_fence_bound", "tile_hole", "tile_telin", "tile_telout"],
        "recommended_traps": [
            "trap_273_pycgp", "trap_274_pyctrn", "trap_275_pycfly", "trap_276_pycstp", "trap_277_pycblk",
            "trap_281_ctlrol", "trap_282_ctlspy", "trap_283_ctlblk", "trap_284_ctlzog",
        ],
        "recommended_enemies": [
            "enemy_10129_pycdog", "enemy_10130_pycpok", "enemy_10131_pycshd", "enemy_10132_pyceat",
            "enemy_10133_pycrol", "enemy_10134_pycspy", "enemy_10136_pycblk", "enemy_1573_pyczog",
        ],
    },
    "act51side": {
        "tier": 1,
        "summary": "Historical act51side watchtower sector mechanics: env_044_act51side + trap_316_ubtower / trap_317_ubprison / trap_318_ubodst.",
        "env_systems": [
            {"prefab_key": "env_044_act51side", "blackboard": [], "profession_mask": "ALL", "buildable_mask": "ALL"},
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_fence_bound", "tile_hole", "tile_telin", "tile_telout"],
        "recommended_traps": ["trap_316_ubtower", "trap_317_ubprison", "trap_318_ubodst"],
        "recommended_enemies": [
            "enemy_10193_ubhh",
            "enemy_10194_ubdg",
            "enemy_10195_ubsb",
            "enemy_10196_ubba",
        ],
    },
    "act52side": {
        "tier": 1,
        "summary": "Historical act52side alchemy mechanics: env_044_act52side + alchemy tiles & trap_338_almytw.",
        "env_systems": [
            {"prefab_key": "env_044_act52side", "blackboard": [], "profession_mask": "ALL", "buildable_mask": "ALL"},
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_alchemy_road", "tile_alchemy_wall", "tile_fence_bound", "tile_hole"],
        "recommended_traps": ["trap_338_almytw"],
    },
    "act53side_08": {
        "tier": 0,
        "summary": "Historical act53side rabbit-burrow portal battlefield: tile_rabbithole_in_1 / out_1 / out_2.",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_rabbithole_in_1", "tile_rabbithole_out_1", "tile_rabbithole_out_2", "tile_fence_bound"],
        "recommended_traps": ["trap_001_crate"],
    },
    "act53side_ex08": {
        "tier": 0,
        "summary": "Historical act53side mirror-sky portal battlefield: tile_rabbithole_in_1 / out_1 / out_2.",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_rabbithole_in_1", "tile_rabbithole_out_1", "tile_rabbithole_out_2", "tile_fence_bound"],
        "recommended_traps": ["trap_001_crate"],
    },
    "act54side_03": {
        "tier": 0,
        "summary": "Historical act54side Laterano street mechanics: replaceable tile_replace_road / tile_replace_wall.",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_replace_road", "tile_replace_wall", "tile_fence_bound", "tile_hole"],
        "recommended_traps": ["trap_001_crate"],
    },
    "act54side_08": {
        "tier": 0,
        "summary": "Historical act54side Laterano cathedral mechanics: replaceable tile_replace_road / tile_replace_wall.",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_replace_road", "tile_replace_wall", "tile_fence_bound", "tile_hole"],
        "recommended_traps": ["trap_001_crate"],
    },
    "act3break": {
        "tier": 1,
        "summary": "Historical Icebreaker / maze relic touch mechanics (act3break): env_049_act3break_etouch.",
        "env_systems": [
            {"prefab_key": "env_049_act3break_etouch", "blackboard": [], "profession_mask": "ALL", "buildable_mask": "ALL"},
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_fence_bound", "tile_hole", "tile_telin", "tile_telout"],
        "recommended_traps": ["trap_001_crate"],
    },
    "act1autochess": {
        "tier": 3,
        "summary": "Dedicated Autochess sub-mode battlefield (act1autochess): custom chess-mode game controller beyond standard BattleController.",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_fence_bound", "tile_hole"],
        "recommended_traps": [],
    },
    "hard_14": {
        "tier": 1,
        "summary": "Episode 14 Adversity / Originium Storm mechanics (hard_14): env_v050_mainline14_lrdeadP2Ctrl + mainline14_enemy_sign_effect + toxic tiles.",
        "env_systems": [
            {"prefab_key": "env_v050_mainline14_lrdeadP2Ctrl", "blackboard": [], "profession_mask": "ALL", "buildable_mask": "ALL"},
        ],
        "global_buffs": [
            {"prefab_key": "mainline14_enemy_sign_effect", "blackboard": []},
        ],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_toxicroad", "tile_toxic", "tile_toxicwall", "tile_toxichill", "tile_fence_bound"],
        "recommended_traps": ["trap_158_lrsteam", "trap_159_lrcore", "trap_162_lrctrl"],
    },
    "act18side": {
        "tier": 1,
        "summary": "Lingering Echoes Leithanien Magic Circuit (act18side): map_tag 'magiccircuit' + globalBuff character_in_magiccircuit_env (sp_recover_ratio=-0.5 / +0.5 in flux) + tile_magic_circle/h + trap_062_magicstart / trap_063_magicturn / trap_064_magiccircle.",
        "env_systems": [],
        "global_buffs": [
            {
                "prefab_key": "character_in_magiccircuit_env",
                "blackboard": [
                    {"key": "sp_recover_ratio", "value": -0.5, "valueStr": None},
                    {"key": "character_in_magiccircuit[normal].sp_recover_ratio", "value": 0.5, "valueStr": None},
                ],
            },
        ],
        "extra_runes": [],
        "map_tags": ["magiccircuit"],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": [
            "tile_magic_circle",
            "tile_magic_circle_h",
            "tile_fence",
            "tile_telin",
            "tile_telout",
            "tile_rcm_operator",
        ],
        "recommended_traps": ["trap_062_magicstart", "trap_063_magicturn", "trap_064_magiccircle"],
        "recommended_enemies": [
            "enemy_1238_ltmob",
            "enemy_1239_ltbow",
            "enemy_1240_ltgint",
            "enemy_1241_ltmage",
            "enemy_1242_ltsmag",
            "enemy_1247_ltgtld",
            "enemy_1248_ltholo",
        ],
    },
    "act26side": {
        "tier": 0,
        "summary": "Hortus de Escapismo Destructible Walkway & Civilian Escort (act26side): tile_woodrd (DynamicBuffWoodrdTile dynamic=8.0 intact / 4.0 cracked / 0.0 broken chasm over S_Outworld_trap_20) + blockEdges + trap_117..120.",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": [
            "tile_woodrd",
            "tile_fence_bound",
            "tile_telin",
            "tile_telout",
        ],
        "recommended_traps": ["trap_119_rdrepair", "trap_118_rockfl", "trap_117_ltstat", "trap_120_rdblock"],
        "recommended_enemies": [
            "enemy_3005_lpeopl",
            "enemy_1335_bldrat",
            "enemy_1336_bldbat",
            "enemy_1338_bhrjst",
            "enemy_1340_bthtbw",
            "enemy_1343_ltrock",
        ],
    },
    "act33side_08": {
        "tier": 1,
        "summary": "Babel Paired Chain Links (act33side_08): env_012_act33side (stun_duration=10.0) + tile_merope (melee anchor) & tile_rarope (ranged highland anchor) forming glowing Arts chains + trap_147_spblls / trap_148_amblls.",
        "env_systems": [
            {
                "prefab_key": "env_012_act33side",
                "blackboard": [
                    {"key": "stun_duration", "value": 10.0, "valueStr": None},
                ],
                "profession_mask": "ALL",
                "buildable_mask": "ALL",
            },
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": [
            "tile_merope",
            "tile_rarope",
            "tile_fence_bound",
            "tile_telin",
            "tile_telout",
            "tile_hole",
            "tile_rcm_crate",
        ],
        "recommended_traps": ["trap_147_spblls", "trap_148_amblls", "trap_001_crate"],
        "recommended_enemies": [
            "enemy_1410_mmelee",
            "enemy_1411_mmrnge",
            "enemy_1412_mmjump",
            "enemy_1413_mmstck",
            "enemy_1414_mmleak",
            "enemy_1415_mmkabi",
        ],
    },
    "act33side_10": {
        "tier": 1,
        "summary": "Babel Citadel Paired Chain Links (act33side_10): env_012_act33side (stun_duration=10.0) + tile_merope & tile_rarope chain anchors + trap_147_spblls / trap_148_amblls.",
        "env_systems": [
            {
                "prefab_key": "env_012_act33side",
                "blackboard": [
                    {"key": "stun_duration", "value": 10.0, "valueStr": None},
                ],
                "profession_mask": "ALL",
                "buildable_mask": "ALL",
            },
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": [
            "tile_merope",
            "tile_rarope",
            "tile_fence_bound",
            "tile_telin",
            "tile_telout",
            "tile_hole",
            "tile_rcm_crate",
        ],
        "recommended_traps": ["trap_147_spblls", "trap_148_amblls", "trap_001_crate"],
        "recommended_enemies": [
            "enemy_1410_mmelee",
            "enemy_1411_mmrnge",
            "enemy_1412_mmjump",
            "enemy_1413_mmstck",
            "enemy_1414_mmleak",
            "enemy_1415_mmkabi",
        ],
    },
    "act41side": {
        "tier": 1,
        "summary": "When Elegies Are Ashes Foliage Carpet (act41side): env_026_act41side (clean non-boss mode) + tile_ftplant_roadf / tile_ftplant_wall + trap_218_fttree / trap_219_fttreant / trap_221_ftshad.",
        "env_systems": [
            {"prefab_key": "env_026_act41side", "blackboard": [], "profession_mask": "ALL", "buildable_mask": "ALL"},
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": [
            "tile_ftplant_roadf",
            "tile_ftplant_wall",
            "tile_ftplant_road",
            "tile_fence_bound",
            "tile_telin",
            "tile_telout",
            "tile_hole",
        ],
        "recommended_traps": ["trap_218_fttree", "trap_219_fttreant", "trap_221_ftshad"],
        "recommended_enemies": [
            "enemy_1563_fthlgj",
            "enemy_10065_ftzlc",
            "enemy_10064_ftyzss",
            "enemy_10067_ftsjc",
            "enemy_10066_ftxjl",
            "enemy_10070_ftkbtt",
        ],
    },
    "act55side_08": {
        "tier": 1,
        "summary": "Trench Warfare Recessed Fortifications (act55side_08): env_048_act55side_trench (tile.stun=5.0, tile.taunt_level=-1.0, attack_speed=100.0) + recessed tile_trench (m_baseHeight=-0.40, S_playground_trench_43/79) + trap_341_dsjtzd / trap_342..355 flip shutters.",
        "env_systems": [
            {
                "prefab_key": "env_048_act55side_trench",
                "blackboard": [
                    {"key": "tile.stun", "value": 5.0, "valueStr": None},
                    {"key": "tile.taunt_level", "value": -1.0, "valueStr": None},
                    {"key": "attack_speed", "value": 100.0, "valueStr": None},
                ],
                "profession_mask": "ALL",
                "buildable_mask": "ALL",
            },
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": [
            "tile_trench",
            "tile_fence_bound",
            "tile_telin",
            "tile_telout",
            "tile_hole",
            "tile_infection",
            "tile_bigforce",
        ],
        "recommended_traps": ["trap_341_dsjtzd", "trap_342_dsjhye", "trap_347_dsjfye", "trap_355_dsjsye"],
        "recommended_enemies": [
            "enemy_10253_dsjxb",
            "enemy_10254_dsjarc",
            "enemy_10255_dsjmgc",
            "enemy_10257_dsjtsz",
            "enemy_10258_dsjccs",
            "enemy_10259_dsjpgg",
        ],
    },
    "act55side_09": {
        "tier": 1,
        "summary": "Trench Warfare Citadel Recessed Fortifications (act55side_09): env_048_act55side_trench (tile.stun=5.0, tile.taunt_level=-1.0, attack_speed=100.0) + recessed tile_trench + trap_341_dsjtzd / trap_342..355 flip shutters.",
        "env_systems": [
            {
                "prefab_key": "env_048_act55side_trench",
                "blackboard": [
                    {"key": "tile.stun", "value": 5.0, "valueStr": None},
                    {"key": "tile.taunt_level", "value": -1.0, "valueStr": None},
                    {"key": "attack_speed", "value": 100.0, "valueStr": None},
                ],
                "profession_mask": "ALL",
                "buildable_mask": "ALL",
            },
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": [
            "tile_trench",
            "tile_fence_bound",
            "tile_telin",
            "tile_telout",
            "tile_hole",
            "tile_infection",
            "tile_bigforce",
        ],
        "recommended_traps": ["trap_341_dsjtzd", "trap_342_dsjhye", "trap_347_dsjfye", "trap_355_dsjsye"],
        "recommended_enemies": [
            "enemy_10253_dsjxb",
            "enemy_10254_dsjarc",
            "enemy_10255_dsjmgc",
            "enemy_10257_dsjtsz",
            "enemy_10258_dsjccs",
            "enemy_10259_dsjpgg",
        ],
    },
    "act27side": {
        "tier": 1,
        "summary": "So Long, Adele Siesta Volcanic Vapor & Fountains (act27side): env_007_act27side (damage_scale=1.5, damage_resistance=0.75, ep_damage=350) + act27sisde_enemy_global_buff + map_tags=['water','27sideday'] + trap_122_stmpq / trap_123_stmbot / trap_124_eradio.",
        "env_systems": [
            {
                "prefab_key": "env_007_act27side",
                "blackboard": [
                    {"key": "remaining_respawn_time", "value": 1.0, "valueStr": None},
                    {"key": "damage_scale", "value": 1.5, "valueStr": None},
                    {"key": "damage_resistance", "value": 0.75, "valueStr": None},
                    {"key": "ep_damage", "value": 350.0, "valueStr": None},
                    {"key": "enemy_damage", "value": 0.0, "valueStr": None},
                    {"key": "ally_damage", "value": 250.0, "valueStr": None},
                    {"key": "duration", "value": 999.0, "valueStr": None},
                ],
                "profession_mask": "ALL",
                "buildable_mask": "ALL",
            },
        ],
        "global_buffs": [
            {"prefab_key": "act27sisde_enemy_global_buff", "blackboard": []},
        ],
        "extra_runes": [],
        "map_tags": ["water", "27sideday"],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": [
            "tile_act27side",
            "tile_telin",
            "tile_telout",
            "tile_fence_bound",
            "tile_hole",
        ],
        "recommended_traps": ["trap_122_stmpq", "trap_123_stmbot", "trap_124_eradio", "trap_001_crate"],
        "recommended_enemies": [
            "enemy_1344_ddlamb",
            "enemy_1345_tplamb",
            "enemy_1346_ynshp",
            "enemy_1349_rckshp",
            "enemy_1350_mgcshp",
            "enemy_1351_yhhshp",
        ],
    },
    "act29side": {
        "tier": 1,
        "summary": "Zwillingstürme im Herbst Resonance Tuning & Portals (act29side): env_008_act29side_audio_type_switcher (depressed=80, duration_audio_buff=70, duration_portal_active=20) + trap_134_condtr / trap_135_portlent / trap_136_portlexi + blockEdges.",
        "env_systems": [
            {
                "prefab_key": "env_008_act29side_audio_type_switcher",
                "blackboard": [
                    {"key": "none", "value": 0.0, "valueStr": None},
                    {"key": "depressed", "value": 80.0, "valueStr": None},
                    {"key": "duration_audio_buff", "value": 70.0, "valueStr": None},
                    {"key": "duration_portal_active", "value": 20.0, "valueStr": None},
                ],
                "profession_mask": "ALL",
                "buildable_mask": "ALL",
            },
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_fence_bound", "tile_telin", "tile_telout", "tile_hole"],
        "recommended_traps": ["trap_134_condtr", "trap_135_portlent", "trap_136_portlexi"],
        "recommended_enemies": [
            "enemy_1371_ltnflu",
            "enemy_1372_ltntpt",
            "enemy_1374_ltnhap",
            "enemy_1375_ltnclr",
            "enemy_1376_ltndru",
            "enemy_1377_ltnclo",
        ],
    },
    "act35side": {
        "tier": 1,
        "summary": "Adventure That Cannot Wait for the Sun Pure Crystal Links (act35side): env_017_act35side (attack_speed=-60, max_hp=0.1, atk=0.1) + trap_181_sgray crystal-clearing pylons & trap_182_sglink pure crystals.",
        "env_systems": [
            {
                "prefab_key": "env_017_act35side",
                "blackboard": [
                    {"key": "attack_speed", "value": -60.0, "valueStr": None},
                    {"key": "max_hp", "value": 0.1, "valueStr": None},
                    {"key": "atk", "value": 0.1, "valueStr": None},
                ],
                "profession_mask": "ALL",
                "buildable_mask": "ALL",
            },
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_fence_bound", "tile_hole", "tile_telin", "tile_telout"],
        "recommended_traps": ["trap_181_sgray", "trap_182_sglink", "trap_001_crate"],
        "recommended_enemies": [
            "enemy_10009_sggem",
            "enemy_10010_sgnja",
            "enemy_10011_sgshot",
            "enemy_10012_sgbtle",
            "enemy_10013_sgrob",
            "enemy_10016_sggint",
        ],
    },
    "act42side_09": {
        "tier": 1,
        "summary": "The Masses' Travels Slumber Bricks & Seeking Roots (act42side_09): env_act42side_level_ctrl (clean non-boss mode) + defense_buff_add_if_cancelable_buff[enemy] + tile_sleep_road/wall (map_061_range_01) + trap_235..237_hlnpc* & trap_250_hlctrl.",
        "env_systems": [
            {"prefab_key": "env_act42side_level_ctrl", "blackboard": [], "profession_mask": "ALL", "buildable_mask": "ALL"},
        ],
        "global_buffs": [
            {"prefab_key": "defense_buff_add_if_cancelable_buff[enemy]", "blackboard": [], "via_rune": True},
        ],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_sleep_road", "tile_sleep_wall", "tile_fence_bound", "tile_telin", "tile_telout"],
        "recommended_traps": ["trap_250_hlctrl", "trap_235_hlnpcm", "trap_236_hlnpcs", "trap_237_hlnpcb"],
        "recommended_enemies": [
            "enemy_10092_hlslp",
            "enemy_10089_hlsprt",
            "enemy_10087_hlchgr",
            "enemy_10090_hlgrd",
            "enemy_1212_mtrfol",
            "enemy_1214_mtrmgc",
        ],
    },
    "act42side_10": {
        "tier": 1,
        "summary": "The Masses' Travels Basilica Slumber Bricks & Seeking Roots (act42side_10): env_act42side_level_ctrl (clean non-hide mode) + defense_buff_add_if_cancelable_buff[enemy] + tile_sleep_road/wall + trap_250_hlctrl & trap_235..237_hlnpc*.",
        "env_systems": [
            {"prefab_key": "env_act42side_level_ctrl", "blackboard": [], "profession_mask": "ALL", "buildable_mask": "ALL"},
        ],
        "global_buffs": [
            {"prefab_key": "defense_buff_add_if_cancelable_buff[enemy]", "blackboard": [], "via_rune": True},
        ],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_sleep_road", "tile_sleep_wall", "tile_fence_bound", "tile_hole", "tile_telin"],
        "recommended_traps": ["trap_250_hlctrl", "trap_235_hlnpcm", "trap_236_hlnpcs", "trap_237_hlnpcb"],
        "recommended_enemies": [
            "enemy_10092_hlslp",
            "enemy_10089_hlsprt",
            "enemy_10086_hltigr",
            "enemy_10083_hlbird",
            "enemy_10087_hlchgr",
            "enemy_10090_hlgrd",
        ],
    },
    "act43side": {
        "tier": 1,
        "summary": "Act or Die Red Velvet Film Studio (act43side): env_031_act43side (speed_scale=0.1; supports configBlackBoard rect_1..4 filming zones) + trap_247_crfilm cameras & trap_248_crprop lighting props.",
        "env_systems": [
            {
                "prefab_key": "env_031_act43side",
                "blackboard": [
                    {"key": "speed_scale", "value": 0.1, "valueStr": None},
                ],
                "profession_mask": "ALL",
                "buildable_mask": "ALL",
            },
        ],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_fence_bound", "tile_telin", "tile_telout", "tile_bigforce", "tile_hole"],
        "recommended_traps": ["trap_247_crfilm", "trap_248_crprop", "trap_001_crate"],
        "recommended_enemies": [
            "enemy_10094_crstf",
            "enemy_10095_crgst",
            "enemy_10096_crprp",
            "enemy_10097_crshd",
            "enemy_10098_crhro",
            "enemy_10099_crvln",
        ],
    },
    "main_10": {
        "tier": 0,
        "summary": "Episode 10 Londinium Secondary Defense Cannon (main_10): map_tag 'main_10' + trap_058_gunctrl orbital artillery targeting highest-block operator + Sarkaz forces.",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": ["main_10"],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_fence", "tile_telin", "tile_telout", "tile_hole"],
        "recommended_traps": ["trap_058_gunctrl", "trap_001_crate"],
        "recommended_enemies": [
            "enemy_1220_dzoms",
            "enemy_1221_dzomg",
            "enemy_1222_dpvt",
            "enemy_1223_dmech",
            "enemy_1224_dsuply",
            "enemy_1225_dkmage",
        ],
    },
    "main_14-08": {
        "tier": 0,
        "summary": "Episode 14 Originium Contamination Zone (main_14-08): tile_toxic/toxicroad/toxicwall/toxichill (DynamicBuffTileFixed dynamic=1.0) + trap_162_lrctrl / trap_159_lrcore / trap_160_lrlgun / trap_161_lrcage / trap_158_lrsteam (excludes main_14-18 target-marker buff mainline14_enemy_sign_effect).",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_toxic", "tile_toxicroad", "tile_toxicwall", "tile_toxichill", "tile_hole", "tile_telin", "tile_telout"],
        "recommended_traps": ["trap_162_lrctrl", "trap_159_lrcore", "trap_160_lrlgun", "trap_161_lrcage", "trap_158_lrsteam"],
        "recommended_enemies": [
            "enemy_1420_lrmm",
            "enemy_1421_lrchld",
            "enemy_1422_lrsldr",
            "enemy_1424_lrboom",
            "enemy_1426_lrthef",
            "enemy_1427_lrnazg",
        ],
    },
    "main_14-12": {
        "tier": 0,
        "summary": "Episode 14 Originium Storm Corridor (main_14-12): tile_toxic/toxicroad/toxicwall/toxichill (DynamicBuffTileFixed dynamic=1.0) + trap_162_lrctrl / trap_159_lrcore / trap_160_lrlgun / trap_161_lrcage / trap_158_lrsteam (excludes main_14-18 target-marker buff mainline14_enemy_sign_effect).",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_toxic", "tile_toxicroad", "tile_toxicwall", "tile_toxichill", "tile_fence_bound"],
        "recommended_traps": ["trap_162_lrctrl", "trap_159_lrcore", "trap_160_lrlgun", "trap_161_lrcage", "trap_158_lrsteam"],
        "recommended_enemies": [
            "enemy_1420_lrmm",
            "enemy_1421_lrchld",
            "enemy_1422_lrsldr",
            "enemy_1424_lrboom",
            "enemy_1426_lrthef",
            "enemy_1427_lrnazg",
        ],
    },
    "act9d0": {
        "tier": 0,
        "summary": "Darknights Memoir Originium Airflow & EMP (act9d0): trap_013_blower + trap_002_emp + tile_fence.",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_fence", "tile_telin", "tile_telout"],
        "recommended_traps": ["trap_013_blower", "trap_002_emp"],
        "recommended_enemies": [
            "enemy_1071_dftman",
            "enemy_1073_dscout",
            "enemy_1074_dbskar",
            "enemy_1075_dmgswd",
            "enemy_1076_bsthmr",
        ],
    },
    "act11d0": {
        "tier": 0,
        "summary": "Twilight of Wolumonde L-44 Gramophone & Originium Altar (act11d0): trap_014_tower + trap_011_ore.",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_telin", "tile_telout"],
        "recommended_traps": ["trap_014_tower", "trap_011_ore"],
        "recommended_enemies": [
            "enemy_1086_ltsodr",
            "enemy_1088_ltsmer",
            "enemy_1090_mdsnpr",
            "enemy_1091_mdhmmr",
            "enemy_1092_mdgint",
        ],
    },
    "act15d0": {
        "tier": 0,
        "summary": "Mansfield Break Prison Suppression (act15d0): trap_025_prison + portal lanes.",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_telin", "tile_telout"],
        "recommended_traps": ["trap_025_prison"],
        "recommended_enemies": [
            "enemy_1116_liprr",
            "enemy_1117_liiprr",
            "enemy_1118_lidbox",
            "enemy_1119_vofsd",
            "enemy_1120_vofwiz",
        ],
    },
    "main_09": {
        "tier": 0,
        "summary": "Episode 09 Stormwatch Collapsible Pillars & Blasting (main_09): trap_043_dupilr -> trap_044_duruin + trap_045_dublst.",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_fence", "tile_telin", "tile_telout"],
        "recommended_traps": ["trap_043_dupilr", "trap_044_duruin", "trap_045_dublst"],
        "recommended_enemies": [
            "enemy_1166_dusbr",
            "enemy_1167_dubow",
            "enemy_1168_dumage",
            "enemy_1169_duphlx",
            "enemy_1170_dushld",
        ],
    },
    "main_13": {
        "tier": 0,
        "summary": "Episode 13 The Whirlpool That Is Passion Crimson Torrent (main_13): map_tags=['main_13'] + trap_125_bonore + trap_126_outset + trap_127_bldore.",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": ["main_13"],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_fence_bound", "tile_telin", "tile_telout"],
        "recommended_traps": ["trap_125_bonore", "trap_126_outset", "trap_127_bldore"],
        "recommended_enemies": [
            "enemy_1360_dfello",
            "enemy_1363_spnshd",
            "enemy_1365_spnwiz",
            "enemy_1367_dseed",
            "enemy_1368_spilot",
            "enemy_1369_bmbcar1",
        ],
    },
    "main_16": {
        "tier": 1,
        "summary": "Episode 16 Anomalous Spectrum Dynamic Pollution (main_16): env_v066_mainline16_ctrl + mainline16_enemy_target_free + tile_pollution_roadf + trap_270_spawnp / trap_271_fowstn / trap_272_nomstn.",
        "env_systems": [
            {"prefab_key": "env_v066_mainline16_ctrl", "blackboard": [], "profession_mask": "ALL", "buildable_mask": "ALL"},
        ],
        "global_buffs": [
            {"prefab_key": "mainline16_enemy_target_free", "blackboard": [], "via_rune": True},
        ],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_pollution_roadf", "tile_fence_bound", "tile_telin", "tile_telout"],
        "recommended_traps": ["trap_270_spawnp", "trap_271_fowstn", "trap_272_nomstn"],
        "recommended_enemies": [
            "enemy_3010_mcreep",
            "enemy_10128_fearpj",
            "enemy_10120_uaghst_2",
            "enemy_10124_uashld",
            "enemy_10125_uacomd_2",
            "enemy_10123_uareap_2",
        ],
    },
    "lt19": {
        "tier": 0,
        "summary": "Stationary Security Service / Legion battlefield (lt19): standard terrain & flower tactical tiles.",
        "env_systems": [],
        "global_buffs": [],
        "extra_runes": [],
        "map_tags": [],
        "config_blackboard": {},
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": False,
        "highlight_camera_mode": "none",
        "functional_tile_keys": ["tile_flower", "tile_flowerf", "tile_fence_bound", "tile_telin", "tile_telout"],
        "recommended_traps": ["trap_001_crate"],
    },
}


def _build_tile_visual_overrides_for_theme(
    canonical_id: str,
    brushes_catalog: list[dict[str, Any]],
    props_catalog: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Build authentic theme-owned `tile_visual_overrides` for signature mechanic tiles."""
    b_by_id = {b["brush_id"]: b for b in brushes_catalog}
    p_by_id = {p["prop_id"]: p for p in props_catalog}

    def _from_brushes(bids: list[str], tint: list[float] | None = None) -> dict[str, Any] | None:
        found = [copy.deepcopy(b_by_id[i]) for i in bids if i in b_by_id]
        if not found:
            return None
        rule = _build_tile_style_rule(found, max_variants=len(found))
        if tint is not None:
            for vm in rule.get("mesh_variants") or []:
                if isinstance(vm.get("material"), dict):
                    vm["material"]["tint"] = [round(float(c), 4) for c in tint]
        return rule

    def _from_props(pids: list[str], tint: list[float] | None = None) -> dict[str, Any] | None:
        vms: list[dict[str, Any]] = []
        for pid in pids:
            p = p_by_id.get(pid)
            if not p:
                continue
            mat = copy.deepcopy(p["material"])
            if tint is not None:
                mat["tint"] = [round(float(c), 4) for c in tint]
            is_tr = mat.get("blend_mode") == "transparent"
            vms.append({
                "mesh_path": p["mesh_path"],
                "material": mat,
                "xy_fit": 0.98,
                "z_scale": 1.0,
                "z_offset": 0.0,
                "fit_to_tile_height": False,
                "cast_shadows": not is_tr,
                "keep_base_plateau": not is_tr,
            })
        if not vms:
            return None
        has_tr = any(vm["material"].get("blend_mode") == "transparent" for vm in vms)
        return {
            "mesh_variants": vms,
            "hide_base_surface": True,
            "hide_base_cell": has_tr,
            "skip_outer_skirt": has_tr,
        }

    overrides: dict[str, dict[str, Any]] = {}
    if canonical_id == "act23side":
        r_st = _from_props([
            "s_outworld_louti_6976a1791c",
            "s_outworld_louti_314bc4b47d",
            "s_outworld_louti_95b4948018",
            "s_outworld_louti_e8cde10c80",
        ])
        if r_st:
            for vm in r_st.get("mesh_variants") or []:
                mp_s = str(vm.get("mesh_path"))
                vm["xy_fit"] = 0.0
                vm["z_offset"] = -0.256 if ("6976a1791c" in mp_s or "314bc4b47d" in mp_s) else -0.230
                vm["keep_base_plateau"] = False
            r_st["hide_base_cell"] = True
            overrides["tile_stairs"] = r_st
        r_pw = _from_brushes(
            ["s_playground_high_f4112bdff7", "s_playground_high_11d4565ec3", "s_playground_high_6d6590e7de"]
        )
        if r_pw:
            for vm in r_pw.get("mesh_variants") or []:
                vm["z_offset"] = -0.017
            overrides["tile_passable_wall"] = r_pw
    elif canonical_id == "act31side":
        r_pr = _from_brushes(["s_playground_patch_983ef813d3"], tint=[0.96, 1.04, 0.86])
        if r_pr:
            overrides["tile_pollution_road"] = r_pr
            overrides["tile_pollution_roadf"] = copy.deepcopy(r_pr)
    return overrides


def _build_mechanics_preset(
    canonical_id: str,
    meta: dict[str, Any],
    mech_ctx: _MechanicsAuditContext,
    brushes_catalog: list[dict[str, Any]],
    props_catalog: list[dict[str, Any]],
) -> dict[str, Any]:
    """Synthesize frozen v2 ``mechanics_preset.json`` for one of the 121 official Theme Packs."""
    tile_visual_overrides = _build_tile_visual_overrides_for_theme(
        canonical_id, brushes_catalog, props_catalog
    )

    if canonical_id in _CURATED_MECHANICS_OVERRIDES:
        cur = copy.deepcopy(_CURATED_MECHANICS_OVERRIDES[canonical_id])
        # Verify traps & enemies against live PC 2.8.01 tables
        rec_traps = [t for t in cur.get("recommended_traps") or [] if not mech_ctx.valid_traps or t in mech_ctx.valid_traps]
        rec_enemies = [e for e in cur.get("recommended_enemies") or [] if not mech_ctx.valid_enemies or e in mech_ctx.valid_enemies]
        # Fill recommended_enemies from representative live stage if not manually pinned
        if not rec_enemies:
            live_doc = mech_ctx.load_live_stage_doc(meta["stage_id"])
            if live_doc:
                seen_e: list[str] = []
                for ref in live_doc.get("enemyDbRefs") or []:
                    eid = str(ref.get("id") or "").strip()
                    if eid and eid not in seen_e and (not mech_ctx.valid_enemies or eid in mech_ctx.valid_enemies):
                        seen_e.append(eid)
                rec_enemies = seen_e[:6]
        return {
            "schema_version": 2,
            "canonical_id": canonical_id,
            "tier": int(cur["tier"]),
            "summary": str(cur["summary"]),
            "env_systems": cur.get("env_systems") or [],
            "global_buffs": cur.get("global_buffs") or [],
            "extra_runes": cur.get("extra_runes") or [],
            "map_tags": cur.get("map_tags") or [],
            "config_blackboard": cur.get("config_blackboard") or {},
            "requires_per_cell_ground_graphics": bool(cur.get("requires_per_cell_ground_graphics", False)),
            "requires_dynamic_highlight_camera": bool(cur.get("requires_dynamic_highlight_camera", False)),
            "highlight_camera_mode": str(cur.get("highlight_camera_mode") or "none"),
            "functional_tile_keys": cur.get("functional_tile_keys") or [],
            "recommended_traps": rec_traps,
            "recommended_enemies": rec_enemies,
            "tile_visual_overrides": tile_visual_overrides,
        }

    series_id = str(meta["series_id"])
    stage_id = str(meta["stage_id"])
    is_anthology = series_id in _ANTHOLOGY_SERIES
    series_info = mech_ctx.per_series.get(series_id) or {}
    live_doc = mech_ctx.load_live_stage_doc(stage_id)

    env_systems: list[dict[str, Any]] = []
    seen_env_keys: set[str] = set()
    global_buffs: list[dict[str, Any]] = []
    seen_gb_keys: set[str] = set()
    extra_runes: list[dict[str, Any]] = []
    map_tags: list[str] = []
    config_blackboard: dict[str, Any] = {}
    functional_tile_keys: list[str] = []
    recommended_traps: list[str] = []
    recommended_enemies: list[str] = []

    # 1. Extract from the representative live stage itself (exact ground truth!)
    if live_doc:
        for r in live_doc.get("runes") or []:
            if not isinstance(r, dict):
                continue
            rkey = str(r.get("key") or "").strip()
            rbb = r.get("blackboard") or []
            if rkey in ("env_system_new", "global_env_system"):
                pkey = ""
                for bi in rbb:
                    if isinstance(bi, dict) and bi.get("key") == "key" and bi.get("valueStr"):
                        pkey = str(bi["valueStr"]).strip()
                        break
                if pkey and pkey not in seen_env_keys and (not mech_ctx.valid_env_prefabs or pkey in mech_ctx.valid_env_prefabs):
                    seen_env_keys.add(pkey)
                    env_systems.append({
                        "prefab_key": pkey,
                        "blackboard": _sanitize_blackboard_entries(rbb),
                        "profession_mask": _mask_to_label(r.get("professionMask", 1023), "profession"),
                        "buildable_mask": _mask_to_label(r.get("buildableMask", 3), "buildable"),
                    })
            elif rkey == "env_gbuff_new":
                pkey = ""
                for bi in rbb:
                    if isinstance(bi, dict) and bi.get("key") == "key" and bi.get("valueStr"):
                        pkey = str(bi["valueStr"]).strip()
                        break
                if pkey and pkey not in seen_gb_keys:
                    seen_gb_keys.add(pkey)
                    global_buffs.append({
                        "prefab_key": pkey,
                        "blackboard": _sanitize_blackboard_entries(rbb),
                        "via_rune": True,
                    })

        for gb in live_doc.get("globalBuffs") or []:
            if not isinstance(gb, dict):
                continue
            pkey = str(gb.get("prefabKey") or "").strip()
            if pkey and pkey not in seen_gb_keys:
                seen_gb_keys.add(pkey)
                global_buffs.append({
                    "prefab_key": pkey,
                    "blackboard": _sanitize_blackboard_entries(gb.get("blackboard") or []),
                })

        md = live_doc.get("mapData") or {}
        for t in md.get("tags") or []:
            ts = str(t or "").strip()
            if ts and ts not in map_tags:
                map_tags.append(ts)

        for tile in md.get("tiles") or []:
            tk = str((tile or {}).get("tileKey") or "").strip()
            if tk and tk not in _NON_FUNCTIONAL_TILE_KEYS and tk not in functional_tile_keys:
                functional_tile_keys.append(tk)

        for bb_item in (live_doc.get("options") or {}).get("configBlackBoard") or []:
            if not isinstance(bb_item, dict):
                continue
            bk = str(bb_item.get("key") or "").strip()
            if not bk or any(bk.lower().startswith(pfx) for pfx in _COORD_BOUND_BB_PREFIXES):
                continue
            vs = bb_item.get("valueStr")
            if vs is not None and str(vs) != "":
                if "(" in str(vs) and ")" in str(vs):
                    continue
                config_blackboard[bk] = str(vs)
            else:
                try:
                    config_blackboard[bk] = round(float(bb_item.get("value", 0.0)), 4)
                except (TypeError, ValueError):
                    pass

        pred = live_doc.get("predefines") or {}
        for section in ("tokenInsts", "tokenCards"):
            for tok in pred.get(section) or []:
                ck = str(((tok or {}).get("inst") or {}).get("characterKey") or "").strip()
                if ck and ck not in recommended_traps and (not mech_ctx.valid_traps or ck in mech_ctx.valid_traps):
                    recommended_traps.append(ck)

        for ref in live_doc.get("enemyDbRefs") or []:
            eid = str((ref or {}).get("id") or "").strip()
            if eid and eid not in recommended_enemies and (not mech_ctx.valid_enemies or eid in mech_ctx.valid_enemies):
                recommended_enemies.append(eid)

    # 2. For dedicated (non-anthology) series, supplement with series-signature env_systems /
    #    global_buffs / map_tags / functional_tile_keys / traps when the rep stage omitted them.
    if not is_anthology and series_info:
        if not env_systems:
            for ekey in (series_info.get("env_systems") or {}).keys():
                if "boss" in ekey.lower():
                    continue
                if ekey not in seen_env_keys and (not mech_ctx.valid_env_prefabs or ekey in mech_ctx.valid_env_prefabs):
                    seen_env_keys.add(ekey)
                    env_systems.append({
                        "prefab_key": ekey,
                        "blackboard": [],
                        "profession_mask": "ALL",
                        "buildable_mask": "ALL",
                    })
        if not global_buffs:
            for gkey in (series_info.get("global_buffs") or {}).keys():
                if gkey not in seen_gb_keys:
                    seen_gb_keys.add(gkey)
                    global_buffs.append({"prefab_key": gkey, "blackboard": []})
        for tg in (series_info.get("map_tags") or {}).keys():
            if tg and tg not in map_tags:
                map_tags.append(str(tg))
        for ftk in (series_info.get("functional_tile_keys") or {}).keys():
            if ftk and ftk not in _NON_FUNCTIONAL_TILE_KEYS and ftk not in functional_tile_keys:
                functional_tile_keys.append(str(ftk))
        for tr_obj in series_info.get("traps_and_tokens") or []:
            tid = str((tr_obj or {}).get("id") or "").strip()
            if tid and tid not in recommended_traps and (not mech_ctx.valid_traps or tid in mech_ctx.valid_traps):
                recommended_traps.append(tid)

    # Trim lists cleanly so presets stay focused and readable
    functional_tile_keys = functional_tile_keys[:12]
    recommended_traps = recommended_traps[:8]
    recommended_enemies = recommended_enemies[:6]

    # 3. Determine Tier & HighlightCamera mode from actual extracted mechanics
    req_hl = False
    hl_mode = "none"
    env_keys_lower = {e["prefab_key"].lower() for e in env_systems}
    gb_keys_lower = {g["prefab_key"].lower() for g in global_buffs}
    tags_lower = {t.lower() for t in map_tags}

    if "night" in tags_lower or "night_map_default" in gb_keys_lower or any("light" in k and "lightning" not in k for k in env_keys_lower):
        req_hl = True
        hl_mode = "night"
    elif any("pollute" in k for k in env_keys_lower):
        req_hl = True
        hl_mode = "pollute"
    elif any("fog" in k for k in env_keys_lower):
        req_hl = True
        hl_mode = "fog"

    is_tier3 = "game_city_mode_feature" in gb_keys_lower
    if is_tier3:
        tier = 3
    elif req_hl:
        tier = 2
    elif env_systems or global_buffs:
        tier = 1
    else:
        tier = 0

    # Concise descriptive summary
    parts: list[str] = [f"{meta['activity_name']} ({canonical_id})"]
    if env_systems:
        parts.append("env=" + ",".join(e["prefab_key"] for e in env_systems))
    if global_buffs:
        parts.append("gbuff=" + ",".join(g["prefab_key"] for g in global_buffs))
    if map_tags:
        parts.append("tags=" + ",".join(map_tags))
    if req_hl:
        parts.append(f"HighlightCamera({hl_mode})")
    if tier == 0:
        parts.append("Tier 0 standard terrain & functional tile mechanics")

    return {
        "schema_version": 2,
        "canonical_id": canonical_id,
        "tier": tier,
        "summary": " | ".join(parts),
        "env_systems": env_systems,
        "global_buffs": global_buffs,
        "extra_runes": extra_runes,
        "map_tags": map_tags,
        "config_blackboard": config_blackboard,
        "requires_per_cell_ground_graphics": False,
        "requires_dynamic_highlight_camera": req_hl,
        "highlight_camera_mode": hl_mode,
        "functional_tile_keys": functional_tile_keys,
        "recommended_traps": recommended_traps,
        "recommended_enemies": recommended_enemies,
        "tile_visual_overrides": tile_visual_overrides,
    }


def export_single_theme_pack(
    canonical_id: str,
    *,
    scene_packs_root: Path,
    theme_packs_root: Path,
    dossier_by_tag: dict[str, dict[str, Any]],
    waters_by_cid: dict[str, list[dict[str, Any]]] | None = None,
    mech_ctx: _MechanicsAuditContext | None = None,
    use_ab_grid: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Export one standalone coordinate-free Theme Pack v2 and return (index_entry, mechanics_preset)."""
    meta = OFFICIAL_THEMES[canonical_id]
    legacy_tag = meta["legacy_tag"]
    src_dir = scene_packs_root / legacy_tag
    dst_dir = theme_packs_root / canonical_id
    if not src_dir.exists():
        raise FileNotFoundError(f"Source scene_pack missing for {canonical_id} ({legacy_tag}): {src_dir}")

    mc = json.loads((src_dir / "map_config.json").read_text(encoding="utf-8"))
    pi = json.loads((src_dir / "palette_index.json").read_text(encoding="utf-8"))
    dos = dossier_by_tag.get(legacy_tag) or {}

    # 1. Hardlink/copy all self-contained assets (tiles, props, textures)
    dst_dir.mkdir(parents=True, exist_ok=True)
    n_tiles = _sync_asset_dir(src_dir / "tiles", dst_dir / "tiles", ".arkm")
    n_props_files = _sync_asset_dir(src_dir / "props", dst_dir / "props", ".arkm")
    n_textures = _sync_asset_dir(src_dir / "textures", dst_dir / "textures", ".png")

    # 2. Extract ground-truth tileKey grid + raw scene lights
    grid_cells: dict[tuple[int, int], tuple[str, int, int]] = {}
    cl_path = src_dir / "custom_level.json"
    ab_path = find_stage_scene_ab(meta["stage_id"])
    if cl_path.exists():
        grid_cells = _read_grid_tiles_from_custom_level(cl_path)
    elif use_ab_grid and ab_path is not None and ab_path.exists():
        try:
            grid_cells = _read_grid_tiles_from_ab(ab_path)
        except Exception:
            grid_cells = {}

    raw_lights: dict[str, Any] | None = None
    if ab_path is not None and ab_path.exists():
        try:
            raw_lights = extract_raw_scene_lights(ab_path)
        except Exception:
            raw_lights = None
    if raw_lights is None:
        raw_lights = {"sun": dos.get("raw_sun"), "local_lights": []}

    # Map brush_id -> ground-truth (tileKey, heightType) histogram via cell_overrides
    brush_gt_tk: dict[str, Counter[str]] = defaultdict(Counter)
    brush_gt_ht: dict[str, Counter[int]] = defaultdict(Counter)
    tk_brush_counts: dict[str, Counter[str]] = defaultdict(Counter)
    for ov in mc.get("cell_overrides") or []:
        if not isinstance(ov, dict):
            continue
        mesh = ov.get("mesh")
        if not isinstance(mesh, dict) or not mesh.get("mesh_path"):
            continue
        bid = Path(str(mesh["mesh_path"])).stem
        rc = (int(ov.get("row", 0)), int(ov.get("col", 0)))
        if rc in grid_cells:
            tk, ht, _bt = grid_cells[rc]
            brush_gt_tk[bid][tk] += 1
            brush_gt_ht[bid][ht] += 1
            tk_brush_counts[tk][bid] += 1

    theme_has_ice = (
        any(k in meta["theme_label"].lower() for k in _ICE_KEYWORDS)
        or "冰雪" in (dos.get("tags") or [])
    )

    # 3. Build catalogs/brushes.json
    brushes_catalog: list[dict[str, Any]] = []
    brush_by_id: dict[str, dict[str, Any]] = {}
    for raw_b in pi.get("tile_brushes") or []:
        bid = str(raw_b["brush_id"])
        mp = str(raw_b["mesh_path"])
        if not (dst_dir / mp).exists():
            continue
        mat = _clean_material(raw_b.get("material") or {}, dst_dir)
        bm = str(mat.get("blend_mode", "opaque")).lower()
        if bm not in ("opaque", "cutout", "transparent"):
            bm = "opaque"
            mat["blend_mode"] = "opaque"
        role, roles = _classify_brush(raw_b, brush_gt_tk[bid], brush_gt_ht[bid], theme_has_ice)
        entry = {
            "brush_id": bid,
            "role": role,
            "roles": roles,
            "mesh_path": mp,
            "material": mat,
            "size": _round_list(raw_b.get("size") or [1.0, 1.0, 0.1], 4),
            "typical_z_offset": round(float(raw_b.get("typical_z_offset", 0.0)), 4),
            "blend_mode": bm,
            "uses": int(raw_b.get("uses", 1)),
            "sample_go": str(raw_b.get("sample_go", "")),
        }
        brushes_catalog.append(entry)
        brush_by_id[bid] = entry

    brushes_catalog.sort(key=lambda b: (-b["uses"], b["brush_id"]))

    # 4. Build catalogs/props.json
    props_catalog: list[dict[str, Any]] = []
    for raw_p in pi.get("prop_assets") or []:
        pid = str(raw_p["prop_id"])
        mp = str(raw_p["mesh_path"])
        if not (dst_dir / mp).exists():
            continue
        mat = _clean_material(raw_p.get("material") or {}, dst_dir)
        bm = str(mat.get("blend_mode", "opaque")).lower()
        if bm not in ("opaque", "cutout", "transparent"):
            bm = "opaque"
            mat["blend_mode"] = "opaque"
        role, default_align = _classify_prop(raw_p)
        props_catalog.append({
            "prop_id": pid,
            "role": role,
            "mesh_path": mp,
            "material": mat,
            "size": _round_list(raw_p.get("size") or [1.0, 1.0, 1.0], 4),
            "default_align": default_align,
            "blend_mode": bm,
            "uses": int(raw_p.get("uses", 1)),
        })

    props_catalog.sort(key=lambda p: (-p["uses"], p["prop_id"]))

    # 5. Build catalogs/decals.json
    decals_catalog: list[dict[str, Any]] = []
    for raw_d in mc.get("decals") or []:
        if isinstance(raw_d, dict) and isinstance(raw_d.get("material"), dict):
            dmat = _clean_material(raw_d["material"], dst_dir)
            if dmat.get("texture_path") or dmat.get("allow_null_main_tex"):
                decals_catalog.append({
                    "material": dmat,
                    "size": _round_list(raw_d.get("size") or [0.84, 0.84], 3),
                    "z_offset": round(float(raw_d.get("z_offset", -0.008)), 4),
                })

    # 6. Synthesize 7-slot procedural `surfaces` from CLEAN SINGLE-TILE CROPPED PBR patches
    #    (extracted from real `.arkm` mesh top/side UV islands — NEVER bind a raw packed atlas!)
    non_trans_brushes = [b for b in brushes_catalog if b["blend_mode"] != "transparent"]
    non_trans_props = [p for p in props_catalog if p["blend_mode"] != "transparent"]
    opaque_brushes = [b for b in brushes_catalog if b["blend_mode"] == "opaque"]

    def _pick_role_brushes(role_names: tuple[str, ...], *, allow_transparent: bool = False) -> list[dict[str, Any]]:
        pool = brushes_catalog if allow_transparent else non_trans_brushes
        primary = [b for b in pool if b["role"] in role_names]
        if primary:
            return primary
        secondary = [b for b in pool if any(r in role_names for r in b["roles"])]
        return secondary

    road_brushes = _pick_role_brushes(("road",)) or _pick_role_brushes(("floor",)) or non_trans_brushes or brushes_catalog
    floor_brushes = _pick_role_brushes(("floor",)) or road_brushes
    highland_brushes = _pick_role_brushes(("highland", "wall")) or non_trans_brushes or brushes_catalog
    forbidden_brushes = _pick_role_brushes(("forbidden",)) or highland_brushes
    pit_brushes = _pick_role_brushes(("pit",))

    # Build ordered candidate pools for single-tile UV patch cropping (prefer opaque non-transparent meshes)
    def _prefer_opaque(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        op = [x for x in items if x.get("blend_mode") == "opaque"]
        cu = [x for x in items if x.get("blend_mode") == "cutout"]
        return op + cu

    high_pool = _prefer_opaque(highland_brushes) + _prefer_opaque(non_trans_brushes) + _prefer_opaque(non_trans_props)
    road_pool = _prefer_opaque(road_brushes) + _prefer_opaque(non_trans_brushes) + _prefer_opaque(non_trans_props)
    floor_pool = _prefer_opaque(floor_brushes) + road_pool
    pit_pool = _prefer_opaque(pit_brushes) + high_pool + road_pool

    highland_surf, high_rgb = _build_clean_cropped_surface(
        dst_dir, "highland", high_pool, prefer_side=False, tint_mult=(1.0, 1.0, 1.0)
    )
    road_surf, road_rgb = _build_clean_cropped_surface(
        dst_dir, "road", road_pool, prefer_side=False, tint_mult=(1.0, 1.0, 1.0),
        fallback_rgb=tuple(high_rgb),
    )
    floor_surf, _floor_rgb = _build_clean_cropped_surface(
        dst_dir, "floor", floor_pool, prefer_side=False, tint_mult=(0.92, 0.92, 0.94),
        fallback_rgb=tuple(road_rgb),
    )
    # Pick the cleanest (most uniform masonry, avoiding painted crests/emblems) patch for cliffs & skirts!
    cliff_base_candidates = [
        (_surface_texture_stddev(dst_dir, s), s)
        for s in (road_surf, floor_surf, highland_surf)
    ]
    cliff_base_candidates.sort(key=lambda item: item[0])
    cliff_base = cliff_base_candidates[0][1]
    cliff_surf = _tint_surface_copy(cliff_base, (0.78, 0.78, 0.82))
    # Remove any old unused _surf_cliff*.png from earlier runs
    for stale_cliff in ("_surf_cliff.png", "_surf_cliff_n.png", "_surf_cliff_m.png"):
        sp_c = dst_dir / "textures" / stale_cliff
        if sp_c.is_file():
            sp_c.unlink()

    # Refresh n_textures count to include newly written cropped _surf_*.png textures
    n_textures = sum(1 for p in (dst_dir / "textures").iterdir() if p.is_file() and p.suffix.lower() == ".png")

    surfaces: dict[str, dict[str, Any]] = {
        "highland_top": highland_surf,
        "highland_forbidden": _tint_surface_copy(highland_surf, (0.82, 0.82, 0.85)),
        "highland_cliff": cliff_surf,
        "lowland_road": road_surf,
        "lowland_floor": floor_surf,
        "outer_skirt": _tint_surface_copy(cliff_surf, (0.76, 0.76, 0.80)),
        "pit": _tint_surface_copy(cliff_surf, (0.86, 0.86, 0.88)),
    }

    # 7. Synthesize coordinate-free `tile_key_styles`
    def _gt_brushes_for_key(tk: str, *, allow_transparent: bool = False) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for bid, _cnt in tk_brush_counts.get(tk, Counter()).most_common():
            b = brush_by_id.get(bid)
            if not b:
                continue
            if not allow_transparent and b["blend_mode"] == "transparent":
                continue
            out.append(b)
        return out

    tile_key_styles: dict[str, dict[str, Any]] = {}

    # Core 5 standard tileKeys: tile_road, tile_floor, tile_wall, tile_forbidden, tile_hole
    t_road = _gt_brushes_for_key("tile_road") or road_brushes
    if t_road:
        tile_key_styles["tile_road"] = _build_tile_style_rule(t_road, max_variants=4)

    t_floor = _gt_brushes_for_key("tile_floor") or floor_brushes
    if t_floor:
        tile_key_styles["tile_floor"] = _build_tile_style_rule(t_floor, max_variants=4)

    t_wall = _gt_brushes_for_key("tile_wall") or highland_brushes
    if t_wall:
        tile_key_styles["tile_wall"] = _build_tile_style_rule(t_wall, max_variants=4)

    # Always give `tile_forbidden` real 3D `.arkm` highland/border mesh_variants (preferring non-transparent)
    # so standalone zero-donor border blocks render as cohesive 3D architecture instead of bare procedural quads!
    t_forb = _gt_brushes_for_key("tile_forbidden")
    if t_forb:
        tile_key_styles["tile_forbidden"] = _build_tile_style_rule(t_forb, max_variants=3)
    else:
        non_trans_hi = [b for b in (t_wall or highland_brushes) if b["blend_mode"] != "transparent"]
        if non_trans_hi:
            forb_rule = _build_tile_style_rule(non_trans_hi, max_variants=3)
            # Subtle border darkening differentiates non-deployable border walls from deployable highland pads
            for vm in forb_rule.get("mesh_variants") or []:
                mat = vm.get("material")
                if isinstance(mat, dict):
                    cur_t = mat.get("tint") if isinstance(mat.get("tint"), list) and len(mat["tint"]) == 3 else [1.0, 1.0, 1.0]
                    mat["tint"] = [round(_clamp(float(cur_t[i]) * (0.84 if i < 2 else 0.86), 0.08, 1.4), 4) for i in range(3)]
            tile_key_styles["tile_forbidden"] = forb_rule
        else:
            tile_key_styles["tile_forbidden"] = {
                "surface": copy.deepcopy(surfaces["highland_forbidden"]),
                "hide_base_surface": False,
                "hide_base_cell": False,
                "skip_outer_skirt": False,
            }

    t_hole = _gt_brushes_for_key("tile_hole") or pit_brushes
    hole_shaft_props = [
        p
        for p in props_catalog
        if p["blend_mode"] in ("opaque", "cutout")
        and any(k in p["prop_id"].lower() for k in ("outworld_hole", "groundhole", "traphole", "xianjing"))
        and 0.88 <= float(p["size"][0]) <= 1.15
        and 0.88 <= float(p["size"][1]) <= 1.15
        and float(p["size"][2]) >= 0.85
    ]
    if t_hole:
        tile_key_styles["tile_hole"] = _build_tile_style_rule(t_hole, max_variants=2)
    elif hole_shaft_props:
        tile_key_styles["tile_hole"] = {
            "mesh_variants": [
                {
                    "mesh_path": hp["mesh_path"],
                    "material": copy.deepcopy(hp["material"]),
                    "xy_fit": 0.0,
                    "z_scale": 1.0,
                    "z_offset": 0.0,
                    "fit_to_tile_height": False,
                    "cast_shadows": False,
                    "keep_base_plateau": False,
                }
                for hp in hole_shaft_props[:2]
            ],
            "hide_base_surface": True,
            "hide_base_cell": True,
            "skip_outer_skirt": False,
        }
    else:
        tile_key_styles["tile_hole"] = {
            "surface": copy.deepcopy(surfaces["pit"]),
            "hide_base_surface": False,
            "hide_base_cell": False,
            "skip_outer_skirt": False,
        }

    # Special tileKeys genuinely present in the source pack (including transparent ice/water!)
    for sp_tk in sorted(_SPECIAL_TILE_KEYS_ALLOWLIST):
        if sp_tk in tile_key_styles:
            continue
        allow_tr = sp_tk.startswith(("tile_ice", "tile_deep", "tile_shallow", "tile_water"))
        sp_brushes = _gt_brushes_for_key(sp_tk, allow_transparent=allow_tr)
        if not sp_brushes and sp_tk in ("tile_start", "tile_end"):
            sp_brushes = _gt_brushes_for_key(sp_tk, allow_transparent=True)
        if sp_brushes:
            tile_key_styles[sp_tk] = _build_tile_style_rule(sp_brushes, max_variants=3)

    # If the theme has dedicated ice brushes but stage used tile_icestr (not tile_ice), alias tile_ice too
    ice_brushes = _pick_role_brushes(("ice",), allow_transparent=True)
    if ice_brushes and "tile_ice" not in tile_key_styles:
        tile_key_styles["tile_ice"] = _build_tile_style_rule(ice_brushes, max_variants=3)

    # 8. Build standalone lighting_preset.json (canonical v2 + local_lights=[] + donor sample)
    full_lighting = build_theme_lighting(canonical_id, raw_lights=raw_lights)
    donor_lights = list(full_lighting.get("local_lights") or [])
    standalone_lighting = copy.deepcopy(full_lighting)
    standalone_lighting["local_lights"] = []
    standalone_lighting["shader_bundle"] = ""
    if donor_lights:
        standalone_lighting["donor_local_lights_sample"] = donor_lights[:12]
    else:
        standalone_lighting["donor_local_lights_sample"] = []

    # 9. Build defaults.json & authentic per-theme waters.json
    theme_waters = list((waters_by_cid or {}).get(canonical_id) or [])
    edge_trims = _select_edge_trims(props_catalog)
    under_supports = _select_under_supports(props_catalog)
    backdrop_ring = _select_backdrop_ring(props_catalog)
    water_preset = _build_water_preset(canonical_id, dos, surfaces, theme_waters=theme_waters, pack_dir=dst_dir)
    fallback_bg_color = _compute_fallback_bg_color(standalone_lighting, mc)
    albedo_gain = round(_clamp(float(mc.get("albedo_gain", 1.0)), 0.5, 1.8), 4)

    defaults = {
        "schema_version": 2,
        "canonical_id": canonical_id,
        "surfaces": surfaces,
        "tile_key_styles": tile_key_styles,
        "edge_trims": edge_trims,
        "under_supports": under_supports,
        "backdrop_ring": backdrop_ring,
        "water_preset": water_preset,
        "fallback_bg_color": fallback_bg_color,
        "albedo_gain": albedo_gain,
        "void_policy": "auto_outer_forbidden",
        "preserve_backdrop": False,
        "preserve_animated_props": False,
    }

    # 9b. Build unified 3-module mechanics_preset.json
    eff_mech_ctx = mech_ctx if mech_ctx is not None else _MechanicsAuditContext()
    mechanics_preset = _build_mechanics_preset(
        canonical_id, meta, eff_mech_ctx, brushes_catalog, props_catalog
    )
    if mech_ctx is None:
        eff_mech_ctx.close()

    # 10. Compute capabilities & stats for pack_manifest.json
    all_mats = [b["material"] for b in brushes_catalog] + [p["material"] for p in props_catalog]
    capabilities = {
        "has_water": bool(dos.get("has_water", False) or len(theme_waters) > 0),
        "has_official_water_material": len(theme_waters) > 0,
        "has_transparent": any(m.get("blend_mode") == "transparent" for m in all_mats),
        "has_cutout": any(m.get("blend_mode") == "cutout" for m in all_mats),
        "has_pbr_normal": any(bool(m.get("normal_path")) for m in all_mats),
        "has_pbr_metallic": any(bool(m.get("metallic_path")) for m in all_mats),
        "has_pbr_emission": any(bool(m.get("emission_path")) for m in all_mats),
        "raw_local_light_count": int((dos.get("local_light_counts") or {}).get("total", len(donor_lights))),
        "mechanics_tier": int(mechanics_preset["tier"]),
        "has_env_system": len(mechanics_preset["env_systems"]) > 0,
        "has_global_buff": len(mechanics_preset["global_buffs"]) > 0,
        "requires_per_cell_ground_graphics": bool(mechanics_preset["requires_per_cell_ground_graphics"]),
        "requires_dynamic_highlight_camera": bool(mechanics_preset["requires_dynamic_highlight_camera"]),
        "highlight_camera_mode": str(mechanics_preset["highlight_camera_mode"]),
    }
    stats = {
        "brushes": len(brushes_catalog),
        "props": len(props_catalog),
        "textures": n_textures,
        "tile_key_styles": len(tile_key_styles),
        "waters": len(theme_waters),
        "tile_meshes": n_tiles,
        "prop_meshes": n_props_files,
        "edge_trims": len(edge_trims),
        "under_supports": len(under_supports),
        "backdrop_ring": len(backdrop_ring),
        "env_systems": len(mechanics_preset["env_systems"]),
        "global_buffs": len(mechanics_preset["global_buffs"]),
        "recommended_traps": len(mechanics_preset["recommended_traps"]),
    }

    manifest = {
        "schema_version": 2,
        "canonical_id": canonical_id,
        "series_id": meta["series_id"],
        "stage_id": meta["stage_id"],
        "official_code": meta["official_code"],
        "official_name": meta["official_name"],
        "activity_name": meta["activity_name"],
        "legacy_tag": legacy_tag,
        "theme_label": meta["theme_label"],
        "source_mode": meta["source_mode"],
        "capabilities": capabilities,
        "stats": stats,
    }

    # 11. Write JSON files cleanly
    catalogs_dir = dst_dir / "catalogs"
    catalogs_dir.mkdir(parents=True, exist_ok=True)

    def _write_json(path: Path, payload: Any) -> None:
        path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
        )

    _write_json(dst_dir / "pack_manifest.json", manifest)
    _write_json(dst_dir / "defaults.json", defaults)
    _write_json(dst_dir / "lighting_preset.json", standalone_lighting)
    _write_json(dst_dir / "mechanics_preset.json", mechanics_preset)
    _write_json(catalogs_dir / "brushes.json", brushes_catalog)
    _write_json(catalogs_dir / "props.json", props_catalog)
    _write_json(catalogs_dir / "decals.json", decals_catalog)
    _write_json(catalogs_dir / "waters.json", theme_waters)

    index_entry = {
        "canonical_id": canonical_id,
        "series_id": meta["series_id"],
        "stage_id": meta["stage_id"],
        "official_code": meta["official_code"],
        "official_name": meta["official_name"],
        "activity_name": meta["activity_name"],
        "legacy_tag": legacy_tag,
        "theme_label": meta["theme_label"],
        "source_mode": meta["source_mode"],
        "pack_dir": canonical_id,
        "capabilities": capabilities,
        "stats": stats,
    }
    return index_entry, mechanics_preset


def verify_exported_packs(
    theme_packs_root: Path,
    expected_ids: list[str],
    mech_ctx: _MechanicsAuditContext | None = None,
) -> list[str]:
    """Verify all exported Theme Packs v2 have valid schemas, 0 missing files, and 0 warnings."""
    from custom_map_kit.builder import CustomMapBuilder

    errors: list[str] = []
    index_path = theme_packs_root / "index.json"
    if not index_path.exists():
        errors.append(f"Missing index.json at {index_path}")
    else:
        idx = json.loads(index_path.read_text(encoding="utf-8"))
        if len(idx.get("themes") or []) != len(expected_ids):
            errors.append(
                f"index.json theme count mismatch: {len(idx.get('themes') or [])} != {len(expected_ids)}"
            )

    mech_cat_path = theme_packs_root / "_mechanics_catalog.json"
    if not mech_cat_path.is_file():
        errors.append(f"Missing master mechanics catalog {mech_cat_path}")
    else:
        mcat = json.loads(mech_cat_path.read_text(encoding="utf-8"))
        mpresets = mcat.get("presets") or []
        if len(mpresets) != len(expected_ids):
            errors.append(
                f"_mechanics_catalog.json preset count mismatch: {len(mpresets)} != {len(expected_ids)}"
            )

    valid_env_prefabs = mech_ctx.valid_env_prefabs if mech_ctx is not None else {}
    valid_traps = mech_ctx.valid_traps if mech_ctx is not None else set()
    valid_enemies = mech_ctx.valid_enemies if mech_ctx is not None else set()

    def _check_surface_files(pack_dir: Path, surf: dict[str, Any], ctx: str) -> None:
        for k in ("texture_path", "normal_path", "metallic_path", "emission_path", "dissolve_path"):
            v = surf.get(k)
            if v and not (pack_dir / v).exists():
                errors.append(f"{ctx}.{k}: missing file {v}")

    for cid in expected_ids:
        pack_dir = theme_packs_root / cid
        required = (
            "pack_manifest.json",
            "defaults.json",
            "lighting_preset.json",
            "mechanics_preset.json",
            "catalogs/brushes.json",
            "catalogs/props.json",
            "catalogs/decals.json",
            "catalogs/waters.json",
        )
        for rel in required:
            if not (pack_dir / rel).exists():
                errors.append(f"{cid}: missing {rel}")
        if any(e.startswith(f"{cid}: missing") for e in errors):
            continue

        manifest = json.loads((pack_dir / "pack_manifest.json").read_text(encoding="utf-8"))
        defaults = json.loads((pack_dir / "defaults.json").read_text(encoding="utf-8"))
        mp = json.loads((pack_dir / "mechanics_preset.json").read_text(encoding="utf-8"))

        # Verify mechanics_preset.json frozen schema & ground-truth IDs
        if mp.get("schema_version") != 2 or mp.get("canonical_id") != cid:
            errors.append(f"{cid}.mechanics_preset: invalid header")
        if mp.get("tier") not in (0, 1, 2, 3):
            errors.append(f"{cid}.mechanics_preset: invalid tier {mp.get('tier')!r}")
        if mp.get("highlight_camera_mode") not in VALID_HIGHLIGHT_CAMERA_MODES:
            errors.append(f"{cid}.mechanics_preset: invalid highlight_camera_mode {mp.get('highlight_camera_mode')!r}")
        for req_k in (
            "summary", "env_systems", "global_buffs", "extra_runes", "map_tags",
            "config_blackboard", "requires_per_cell_ground_graphics",
            "requires_dynamic_highlight_camera", "functional_tile_keys",
            "recommended_traps", "recommended_enemies", "tile_visual_overrides",
        ):
            if req_k not in mp:
                errors.append(f"{cid}.mechanics_preset: missing key {req_k}")
        for es in mp.get("env_systems") or []:
            pk = (es or {}).get("prefab_key")
            if not pk or (valid_env_prefabs and pk not in valid_env_prefabs):
                errors.append(f"{cid}.mechanics_preset: unknown env_system prefab_key {pk!r}")
        for tid in mp.get("recommended_traps") or []:
            if valid_traps and tid not in valid_traps:
                errors.append(f"{cid}.mechanics_preset: unknown recommended_trap {tid!r}")
        for eid in mp.get("recommended_enemies") or []:
            if valid_enemies and eid not in valid_enemies:
                errors.append(f"{cid}.mechanics_preset: unknown recommended_enemy {eid!r}")
        for tk, rule in (mp.get("tile_visual_overrides") or {}).items():
            for vi, vm in enumerate((rule or {}).get("mesh_variants") or []):
                mp_rel = vm.get("mesh_path")
                if not mp_rel or not (pack_dir / mp_rel).exists():
                    errors.append(f"{cid}.tile_visual_overrides.{tk}[{vi}]: missing mesh {mp_rel}")
                _check_surface_files(pack_dir, vm.get("material") or {}, f"{cid}.tile_visual_overrides.{tk}[{vi}]")
        lighting = json.loads((pack_dir / "lighting_preset.json").read_text(encoding="utf-8"))
        brushes = json.loads((pack_dir / "catalogs/brushes.json").read_text(encoding="utf-8"))
        props = json.loads((pack_dir / "catalogs/props.json").read_text(encoding="utf-8"))
        waters = json.loads((pack_dir / "catalogs/waters.json").read_text(encoding="utf-8"))

        for w in waters:
            bp = w.get("bundle_path")
            if not bp or not Path(bp).is_file():
                errors.append(f"{cid}.water.{w.get('water_id')}: missing bundle_path {bp}")
            for dp in w.get("dep_bundles") or []:
                if not Path(dp).is_file():
                    errors.append(f"{cid}.water.{w.get('water_id')}: missing dep_bundle {dp}")
            if w.get("water_family") not in ("caustics_skybox", "flowmap_dualnormal", "planar_mirror", "shore_mask", "effect_water"):
                errors.append(f"{cid}.water.{w.get('water_id')}: invalid water_family {w.get('water_family')!r}")
        wp = defaults.get("water_preset")
        if isinstance(wp, dict) and wp.get("bundle_path"):
            if not Path(wp["bundle_path"]).is_file():
                errors.append(f"{cid}.water_preset: missing bundle_path {wp['bundle_path']}")
            for dp in wp.get("dep_bundles") or []:
                if not Path(dp).is_file():
                    errors.append(f"{cid}.water_preset: missing dep_bundle {dp}")
        if isinstance(wp, dict) and isinstance(wp.get("basin"), dict):
            _check_surface_files(pack_dir, wp["basin"], f"{cid}.water_preset.basin")

        if manifest.get("canonical_id") != cid or manifest.get("schema_version") != 2:
            errors.append(f"{cid}: invalid pack_manifest header")

        # Verify 7 procedural surface slots and files (and enforce NO raw uncropped packed atlas!)
        surfs = defaults.get("surfaces") or {}
        for slot in (
            "highland_top",
            "highland_forbidden",
            "highland_cliff",
            "lowland_road",
            "lowland_floor",
            "outer_skirt",
            "pit",
        ):
            if slot not in surfs:
                errors.append(f"{cid}: defaults.surfaces missing slot {slot}")
            else:
                s_spec = surfs[slot]
                _check_surface_files(pack_dir, s_spec, f"{cid}.surfaces.{slot}")
                tp_rel = s_spec.get("texture_path") or ""
                if tp_rel:
                    if not Path(tp_rel).name.startswith("_surf_"):
                        errors.append(
                            f"{cid}.surfaces.{slot}: raw uncropped atlas texture_path {tp_rel!r} "
                            f"(expected single-tile cropped textures/_surf_*.png or allow_null_main_tex)"
                        )
                elif not s_spec.get("allow_null_main_tex"):
                    errors.append(f"{cid}.surfaces.{slot}: missing both texture_path and allow_null_main_tex")

        # Verify tile_key_styles files + transparent invariants
        tks = defaults.get("tile_key_styles") or {}
        for req_tk in ("tile_road", "tile_floor", "tile_wall", "tile_forbidden", "tile_hole"):
            if req_tk not in tks:
                errors.append(f"{cid}: defaults.tile_key_styles missing {req_tk}")
        for tk, rule in tks.items():
            has_trans = False
            for vi, vm in enumerate(rule.get("mesh_variants") or []):
                mp = vm.get("mesh_path")
                if not mp or not (pack_dir / mp).exists():
                    errors.append(f"{cid}.tile_key_styles.{tk}[{vi}]: missing mesh {mp}")
                mat = vm.get("material") or {}
                _check_surface_files(pack_dir, mat, f"{cid}.tile_key_styles.{tk}[{vi}].material")
                if mat.get("blend_mode") == "transparent":
                    has_trans = True
                    if vm.get("cast_shadows", True):
                        errors.append(f"{cid}.tile_key_styles.{tk}[{vi}]: transparent mesh has cast_shadows=True")
            if isinstance(rule.get("surface"), dict):
                _check_surface_files(pack_dir, rule["surface"], f"{cid}.tile_key_styles.{tk}.surface")
                if rule["surface"].get("blend_mode") == "transparent":
                    has_trans = True
            if has_trans and not rule.get("skip_outer_skirt"):
                errors.append(f"{cid}.tile_key_styles.{tk}: transparent rule missing skip_outer_skirt=True")

        # Verify edge_trims / under_supports / backdrop_ring files
        for i, et in enumerate(defaults.get("edge_trims") or []):
            if not (pack_dir / et["mesh_path"]).exists():
                errors.append(f"{cid}.edge_trims[{i}]: missing {et['mesh_path']}")
            _check_surface_files(pack_dir, et.get("material") or {}, f"{cid}.edge_trims[{i}]")
        for i, us in enumerate(defaults.get("under_supports") or []):
            if not (pack_dir / us["mesh_path"]).exists():
                errors.append(f"{cid}.under_supports[{i}]: missing {us['mesh_path']}")
            _check_surface_files(pack_dir, us.get("material") or {}, f"{cid}.under_supports[{i}]")
        for i, br in enumerate(defaults.get("backdrop_ring") or []):
            if not (pack_dir / br["mesh_path"]).exists():
                errors.append(f"{cid}.backdrop_ring[{i}]: missing {br['mesh_path']}")
            for mv in br.get("mesh_variants") or []:
                if not (pack_dir / mv).exists():
                    errors.append(f"{cid}.backdrop_ring[{i}]: missing variant {mv}")
            _check_surface_files(pack_dir, br.get("material") or {}, f"{cid}.backdrop_ring[{i}]")

        # Verify catalogs
        if not brushes:
            errors.append(f"{cid}: empty brushes catalog")
        for b in brushes:
            if b.get("role") not in VALID_BRUSH_ROLES:
                errors.append(f"{cid}: invalid brush role {b.get('role')!r}")
            if not (pack_dir / b["mesh_path"]).exists():
                errors.append(f"{cid}: missing brush mesh {b['mesh_path']}")
            _check_surface_files(pack_dir, b.get("material") or {}, f"{cid}.brush.{b['brush_id']}")
        for p in props:
            if p.get("role") not in VALID_PROP_ROLES:
                errors.append(f"{cid}: invalid prop role {p.get('role')!r}")
            if not (pack_dir / p["mesh_path"]).exists():
                errors.append(f"{cid}: missing prop mesh {p['mesh_path']}")
            _check_surface_files(pack_dir, p.get("material") or {}, f"{cid}.prop.{p['prop_id']}")

        # Verify assembled standalone CustomMapConfig passes CustomMapBuilder.validate() with 0 warnings!
        cfg_lighting = {k: v for k, v in lighting.items() if k != "donor_local_lights_sample"}
        assembled = {
            "enabled": True,
            "asset_root": str(pack_dir),
            "void_policy": defaults["void_policy"],
            "preserve_backdrop": defaults["preserve_backdrop"],
            "preserve_animated_props": defaults["preserve_animated_props"],
            "fallback_bg_color": defaults["fallback_bg_color"],
            "albedo_gain": defaults["albedo_gain"],
            "surfaces": defaults["surfaces"],
            "tile_key_styles": defaults["tile_key_styles"],
            "edge_trims": defaults["edge_trims"],
            "under_supports": defaults["under_supports"],
            "backdrop_ring": defaults["backdrop_ring"],
            "lighting": cfg_lighting,
        }
        warns = CustomMapBuilder(assembled).validate()
        for w in warns:
            errors.append(f"{cid}.validate(): {w}")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export 121 official standalone coordinate-free Theme Packs v2."
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true", help="Export all 121 official Theme Packs.")
    group.add_argument(
        "--themes",
        nargs="+",
        metavar="THEME",
        help="Export specific themes (official canonical IDs or legacy tags).",
    )
    parser.add_argument(
        "--scene-packs-root",
        type=Path,
        default=DEFAULT_SCENE_PACKS_ROOT,
        help="Input directory containing scene_packs/<legacy_tag>/.",
    )
    parser.add_argument(
        "--out-root",
        type=Path,
        default=DEFAULT_THEME_PACKS_ROOT,
        help="Output directory for theme_packs/<canonical_id>/.",
    )
    parser.add_argument(
        "--no-ab-grid",
        action="store_true",
        help="Skip reading ground-truth tileKey grids from scene .ab bundles.",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Run full schema, asset-path, and CustomMapBuilder.validate() audit after export.",
    )
    args = parser.parse_args(argv)

    t0 = time.time()
    dossier_by_tag: dict[str, dict[str, Any]] = {}
    if DEFAULT_DOSSIER_PATH.is_file():
        dossier_raw = json.loads(DEFAULT_DOSSIER_PATH.read_text(encoding="utf-8"))
        dossier_by_tag = {t["tag"]: t for t in dossier_raw.get("themes") or []}

    if args.all:
        target_ids = list_official_themes()
    else:
        seen: set[str] = set()
        target_ids = []
        for raw_key in args.themes:
            cid = resolve_canonical_id(raw_key)
            if cid not in seen:
                seen.add(cid)
                target_ids.append(cid)

    args.out_root.mkdir(parents=True, exist_ok=True)
    ab_win_root = default_client_ab_root("Windows")
    target_labels = (
        None
        if args.all
        else {OFFICIAL_THEMES[cid]["theme_label"].lower() for cid in target_ids}
        | ({"map_deepsea"} if "act34side_06" in target_ids else set())
        | ({"map_doss_shore"} if "rogue6_b-6" in target_ids else set())
    )
    waters_by_cid, all_water_entries = scan_official_water_materials(
        ab_win_root=ab_win_root,
        target_theme_labels=target_labels,
    )
    mech_ctx = _MechanicsAuditContext()
    index_entries: list[dict[str, Any]] = []
    mechanics_entries: list[dict[str, Any]] = []
    try:
        for i, cid in enumerate(target_ids, 1):
            entry, mech_preset = export_single_theme_pack(
                cid,
                scene_packs_root=args.scene_packs_root,
                theme_packs_root=args.out_root,
                dossier_by_tag=dossier_by_tag,
                waters_by_cid=waters_by_cid,
                mech_ctx=mech_ctx,
                use_ab_grid=not args.no_ab_grid,
            )
            index_entries.append(entry)
            mechanics_entries.append(mech_preset)
            if i % 25 == 0 or i == len(target_ids):
                print(
                    f"[{i:3d}/{len(target_ids)}] Exported {cid:18s} "
                    f"(tier={mech_preset['tier']}, brushes={entry['stats']['brushes']:2d}, "
                    f"props={entry['stats']['props']:3d}, waters={entry['stats']['waters']}, "
                    f"envs={entry['stats']['env_systems']}, gbs={entry['stats']['global_buffs']})"
                )

        # Write master mechanics catalog (_mechanics_catalog.json — ignored by official 121 index.json!)
        mech_catalog_path = args.out_root / "_mechanics_catalog.json"
        if args.all:
            final_mechs = mechanics_entries
        else:
            existing_mechs: dict[str, dict[str, Any]] = {}
            if mech_catalog_path.is_file():
                for item in json.loads(mech_catalog_path.read_text(encoding="utf-8")).get("presets") or []:
                    if isinstance(item, dict) and item.get("canonical_id"):
                        existing_mechs[str(item["canonical_id"])] = item
            for item in mechanics_entries:
                existing_mechs[str(item["canonical_id"])] = item
            order_m = {cid: i for i, cid in enumerate(list_official_themes())}
            final_mechs = sorted(existing_mechs.values(), key=lambda x: order_m.get(x["canonical_id"], 999))

        tier_counts = {str(t): sum(1 for m in final_mechs if int(m.get("tier", 0)) == t) for t in (0, 1, 2, 3)}
        mech_catalog_payload = {
            "schema_version": 2,
            "count": len(final_mechs),
            "tier_counts": tier_counts,
            "highlight_camera_themes": [
                m["canonical_id"] for m in final_mechs if m.get("requires_dynamic_highlight_camera")
            ],
            "per_cell_ground_themes": [
                m["canonical_id"] for m in final_mechs if m.get("requires_per_cell_ground_graphics")
            ],
            "presets": final_mechs,
        }
        mech_catalog_path.write_text(
            json.dumps(mech_catalog_payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
        )

        # Write or merge master authentic water catalog (_water_catalog.json — ignored by official 121 index.json!)
        water_catalog_path = args.out_root / "_water_catalog.json"
        if args.all:
            final_waters = all_water_entries
        else:
            existing_w: dict[tuple[str, str], dict[str, Any]] = {}
            if water_catalog_path.is_file():
                for w in json.loads(water_catalog_path.read_text(encoding="utf-8")).get("waters") or []:
                    if isinstance(w, dict) and w.get("canonical_theme_id") and w.get("water_id"):
                        existing_w[(str(w["canonical_theme_id"]), str(w["water_id"]))] = w
            for w in all_water_entries:
                existing_w[(str(w["canonical_theme_id"]), str(w["water_id"]))] = w
            order_w = {cid: i for i, cid in enumerate(list_official_themes())}
            final_waters = sorted(
                existing_w.values(),
                key=lambda x: (order_w.get(str(x["canonical_theme_id"]), 999), str(x["water_id"])),
            )
        merged_by_theme: dict[str, list[str]] = defaultdict(list)
        for w in final_waters:
            cid_w = str(w["canonical_theme_id"])
            wid_w = str(w["water_id"])
            if wid_w not in merged_by_theme[cid_w]:
                merged_by_theme[cid_w].append(wid_w)

        water_catalog_payload = {
            "schema_version": 2,
            "ab_win_root": str(ab_win_root.resolve()),
            "theme_count": len(merged_by_theme),
            "material_count": len(final_waters),
            "families": dict(Counter(w["water_family"] for w in final_waters)),
            "by_theme": dict(sorted(merged_by_theme.items())),
            "waters": final_waters,
        }
        water_catalog_path.write_text(
            json.dumps(water_catalog_payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
        )

        # Write or merge index.json (strictly the 121 official canonical theme packs; ignore _* helpers!)
        index_path = args.out_root / "index.json"
        if args.all:
            final_themes = [e for e in index_entries if not e["canonical_id"].startswith("_")]
        else:
            existing_map: dict[str, dict[str, Any]] = {}
            if index_path.exists():
                for item in json.loads(index_path.read_text(encoding="utf-8")).get("themes") or []:
                    if not str(item.get("canonical_id", "")).startswith("_"):
                        existing_map[item["canonical_id"]] = item
            for item in index_entries:
                if not item["canonical_id"].startswith("_"):
                    existing_map[item["canonical_id"]] = item
            order = {cid: i for i, cid in enumerate(list_official_themes())}
            final_themes = sorted(existing_map.values(), key=lambda x: order.get(x["canonical_id"], 999))

        index_payload = {
            "schema_version": 2,
            "count": len(final_themes),
            "one_to_one_count": sum(1 for t in final_themes if OFFICIAL_THEMES[t["canonical_id"]]["is_one_to_one"]),
            "one_to_many_count": sum(1 for t in final_themes if not OFFICIAL_THEMES[t["canonical_id"]]["is_one_to_one"]),
            "themes": final_themes,
        }
        index_path.write_text(
            json.dumps(index_payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
        )

        elapsed = time.time() - t0
        tot_brushes = sum(e["stats"]["brushes"] for e in index_entries)
        tot_props = sum(e["stats"]["props"] for e in index_entries)
        tot_water_themes = sum(1 for e in index_entries if e["stats"]["waters"] > 0)
        tot_water_mats = sum(e["stats"]["waters"] for e in index_entries)
        tot_trims = sum(e["stats"]["edge_trims"] > 0 for e in index_entries)
        tot_supports = sum(e["stats"]["under_supports"] > 0 for e in index_entries)
        tot_bg = sum(e["stats"]["backdrop_ring"] > 0 for e in index_entries)
        print(
            f"\nExported {len(index_entries)} standalone Theme Packs v2 to {args.out_root} in {elapsed:.2f}s | "
            f"tiers={tier_counts}, brushes={tot_brushes}, props={tot_props}, "
            f"official_water_themes={tot_water_themes} ({tot_water_mats} mats), "
            f"edge_trims={tot_trims}, under_supports={tot_supports}, backdrop_ring={tot_bg}"
        )

        if args.verify:
            errs = verify_exported_packs(args.out_root, target_ids, mech_ctx=mech_ctx)
            if not water_catalog_path.is_file():
                errs.append(f"Missing master water catalog {water_catalog_path}")
            if errs:
                print(f"VERIFICATION FAILED ({len(errs)} errors):", file=sys.stderr)
                for e in errs[:30]:
                    print("  -", e, file=sys.stderr)
                return 1
            print(
                f"VERIFICATION PASSED: {len(target_ids)}/{len(target_ids)} Theme Packs v2 valid + "
                f"121/121 mechanics_preset.json (tiers={tier_counts}) + "
                f"{tot_water_mats} official waters across {tot_water_themes} themes, 0 missing files, 0 warnings!"
            )
    finally:
        mech_ctx.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
