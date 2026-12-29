#!/usr/bin/env python3
"""Pure, zero-heuristic Unity scene light & RenderSettings extractor for Arknights custom maps.

Extracts raw lighting geometry and parameters directly from a Unity `.ab` battle scene bundle
via UnityPy — with ZERO hidden auto-calibration multipliers, ZERO lightmap guessing, and ZERO
per-theme conditionals:
  - Directional lights (`Light.m_Type == 1`): world orientation (`euler_deg`, `forward`),
    raw color, intensity, and shadow settings.
  - Local lights: Area (`type=3`), Point (`type=2`), Spot (`type=0`), transformed through
    the full Unity `Transform` parent hierarchy into Arknights battle world space
    (XY horizontal, -Z UP), sorted by raw luminous power.
  - `RenderSettings`: raw `m_AmbientMode`, `m_AmbientIntensity`, `m_AmbientSkyColor` /
    `m_AmbientEquatorColor` / `m_AmbientGroundColor`, and `m_AmbientProbe` L0 SH DC
    (strictly guarded against NaN / Inf / corrupted huge values such as IW-4's 4.48e+19).

Explicit per-theme exposure/ambient/sun scaling lives separately in
`theme_lighting_presets.py`.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any, Sequence

import UnityPy

TOOLS_DIR = Path(__file__).resolve().parents[1]
ARK_BATTLE_ROOT = TOOLS_DIR.parent
REPO_ROOT = ARK_BATTLE_ROOT.parent

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
if str(ARK_BATTLE_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))

from arkstudio.core.runtime_paths import (  # noqa: E402
    default_client_ab_root,
    default_client_data_dir,
    resolve_client_data_file,
    state_root,
)

_STATE_ROOT = state_root()
DEFAULT_AB_ROOTS: tuple[Path, ...] = tuple(
    dict.fromkeys(
        (
            default_client_ab_root("Windows"),
            default_client_ab_root("Android"),
            _STATE_ROOT / "historical_ab/Windows",
            _STATE_ROOT / "historical_ab/Android",
            _STATE_ROOT / "historical_ab",
            _STATE_ROOT / "historical_ab/_win64_cache",
        )
    )
)

GALLERY_MANIFEST_PATH = (
    ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview/gallery_manifest.json"
)
STAGE_TABLE_PATH = (
    resolve_client_data_file("stage_table.json") or (default_client_data_dir() / "stage_table.json")
)

_LZ4AK_INSTALLED = False
_STAGE_LEVEL_CACHE: dict[str, str] | None = None
_GALLERY_STAGE_CACHE: dict[str, str] | None = None
_SCENES_INDEX_CACHE: dict[Path, dict[str, Path]] = {}


def _get_scenes_filename_index(root: Path) -> dict[str, Path]:
    """Build and cache an O(1) filename/stem -> Path index for `<root>/scenes` (avoids repeated rglob)."""
    key = root.resolve()
    cached = _SCENES_INDEX_CACHE.get(key)
    if cached is not None:
        return cached
    idx: dict[str, Path] = {}
    scenes_dir = key / "scenes"
    if scenes_dir.is_dir():
        import os as _os

        for dirpath, _, filenames in _os.walk(scenes_dir):
            for fname in sorted(filenames):
                fl = fname.lower()
                if not fl.endswith(".ab") or "lightingdata" in fl:
                    continue
                full = Path(dirpath) / fname
                idx.setdefault(fl, full)
                # Also index hashless stem: e.g. `level_foo.abcdef.ab` -> `level_foo.ab`
                base_stem = fl.split(".", 1)[0]
                if base_stem:
                    idx.setdefault(f"{base_stem}.ab", full)
    _SCENES_INDEX_CACHE[key] = idx
    return idx


def _ensure_lz4ak_decoder() -> None:
    """Install native LZ4AK UnityFS block decoder once (cross-platform SSOT)."""
    global _LZ4AK_INSTALLED
    if _LZ4AK_INSTALLED:
        return
    import export_map_assets as ema

    ema._install_lz4ak_decoder()
    _LZ4AK_INSTALLED = True


# ---------------------------------------------------------------------------
# Pure Math & Quaternion / Transform Helpers
# ---------------------------------------------------------------------------

def _is_finite_in(val: Any, lo: float, hi: float) -> bool:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return False
    return math.isfinite(f) and lo <= f <= hi


def _safe_float(val: Any, default: float, lo: float = -1e6, hi: float = 1e6) -> float:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(f):
        return default
    return max(lo, min(hi, f))


def _qmul(
    q1: tuple[float, float, float, float],
    q2: tuple[float, float, float, float],
) -> tuple[float, float, float, float]:
    x1, y1, z1, w1 = q1
    x2, y2, z2, w2 = q2
    return (
        w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
        w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
        w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
        w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
    )


def _qrot(
    q: tuple[float, float, float, float],
    v: tuple[float, float, float],
) -> tuple[float, float, float]:
    x, y, z, w = q
    vx, vy, vz = v
    tx = 2.0 * (y * vz - z * vy)
    ty = 2.0 * (z * vx - x * vz)
    tz = 2.0 * (x * vy - y * vx)
    return (
        vx + w * tx + y * tz - z * ty,
        vy + w * ty + z * tx - x * tz,
        vz + w * tz + x * ty - y * tx,
    )


def _norm3(v: tuple[float, float, float]) -> tuple[float, float, float]:
    length = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if not math.isfinite(length) or length <= 1e-6:
        return (0.0, 0.0, 1.0)
    return (v[0] / length, v[1] / length, v[2] / length)


def _quat_to_unity_euler_deg(q: tuple[float, float, float, float]) -> list[float]:
    """Convert unit quaternion to Unity ZXY Euler angles (exact match for Transform.eulerAngles)."""
    x, y, z, w = q
    norm = math.sqrt(x * x + y * y + z * z + w * w)
    if norm > 1e-6:
        x, y, z, w = x / norm, y / norm, z / norm, w / norm
    else:
        return [0.0, 0.0, 0.0]

    m00 = 1.0 - 2.0 * (y * y + z * z)
    m02 = 2.0 * (x * z + w * y)
    m10 = 2.0 * (x * y + w * z)
    m11 = 1.0 - 2.0 * (x * x + z * z)
    m12 = 2.0 * (y * z - w * x)
    m20 = 2.0 * (x * z - w * y)
    m22 = 1.0 - 2.0 * (x * x + y * y)

    # Unity applies R = Ry * Rx * Rz => m12 = -sin(rx)
    sx = max(-1.0, min(1.0, -m12))
    rx = math.asin(sx)
    if abs(sx) < 0.9999:
        ry = math.atan2(m02, m22)
        rz = math.atan2(m10, m11)
    else:
        ry = math.atan2(-m20, m00)
        rz = 0.0
    return [
        round(math.degrees(rx), 2),
        round(math.degrees(ry), 2),
        round(math.degrees(rz), 2),
    ]


def _read_rgb(color_dict: Any, default: tuple[float, float, float]) -> list[float]:
    if not isinstance(color_dict, dict):
        return [round(c, 4) for c in default]
    out: list[float] = []
    for key, fallback in zip(("r", "g", "b"), default):
        v = color_dict.get(key, fallback)
        if _is_finite_in(v, 0.0, 8.0):
            out.append(round(float(v), 4))
        else:
            out.append(round(fallback, 4))
    return out


def _linear_to_srgb_rgb(lin: Sequence[float]) -> list[float]:
    return [round(max(0.0, float(c)) ** (1.0 / 2.2), 4) for c in lin]


# ---------------------------------------------------------------------------
# Stage ID -> Unity Scene AssetBundle Locator
# ---------------------------------------------------------------------------

def _load_gallery_index() -> dict[str, str]:
    global _GALLERY_STAGE_CACHE
    if _GALLERY_STAGE_CACHE is not None:
        return _GALLERY_STAGE_CACHE
    mapping: dict[str, str] = {}
    if GALLERY_MANIFEST_PATH.is_file():
        try:
            doc = json.loads(GALLERY_MANIFEST_PATH.read_text(encoding="utf-8"))
            for st in doc.get("stages") or []:
                rel = st.get("scene_rel") or st.get("hist_rel")
                if not rel:
                    continue
                for k in (st.get("stage_id"), st.get("tag"), st.get("code")):
                    if isinstance(k, str) and k.strip():
                        nk = k.strip().lower()
                        mapping[nk] = rel
                        mapping[nk.replace("-", "")] = rel
        except Exception:
            pass
    _GALLERY_STAGE_CACHE = mapping
    return mapping


def _load_stage_table_index() -> dict[str, str]:
    global _STAGE_LEVEL_CACHE
    if _STAGE_LEVEL_CACHE is not None:
        return _STAGE_LEVEL_CACHE
    mapping: dict[str, str] = {}
    if STAGE_TABLE_PATH.is_file():
        try:
            doc = json.loads(STAGE_TABLE_PATH.read_text(encoding="utf-8"))
            stages = doc.get("Stages") or doc.get("stages") or {}
            for sid, info in stages.items():
                if not isinstance(info, dict):
                    continue
                lvl = info.get("LevelId") or info.get("levelId")
                if not isinstance(lvl, str) or not lvl.strip():
                    continue
                lvl_rel = lvl.strip().replace("\\", "/").lower()
                stem = Path(lvl_rel).name
                scene_rel = f"scenes/{lvl_rel}/{stem}.ab"
                mapping[sid.lower()] = scene_rel
                mapping[stem.lower()] = scene_rel
                code = info.get("Code") or info.get("code")
                if isinstance(code, str) and code.strip():
                    c_low = code.strip().lower()
                    mapping.setdefault(c_low, scene_rel)
                    mapping.setdefault(c_low.replace("-", ""), scene_rel)
        except Exception:
            pass
    _STAGE_LEVEL_CACHE = mapping
    return mapping


def _find_in_roots(rel_path: str, roots: Sequence[Path]) -> Path | None:
    rel_clean = rel_path.lstrip("/")
    for root in roots:
        cand = root / rel_clean
        if cand.is_file():
            return cand.resolve()
    return None


def find_stage_scene_ab(
    stage_id: str,
    *,
    ab_roots: Sequence[Path] | None = None,
) -> Path | None:
    """Locate the Unity scene `.ab` bundle for a given Arknights stage ID, tag, code, or path.

    Searches live game `StreamingAssets/AB/{Windows,Android}/scenes/...`, sandbox client-view,
    and cached/historical scene bundles (`state/historical_ab/{Windows,Android,_win64_cache}`).
    """
    if not stage_id or not str(stage_id).strip():
        return None
    raw = str(stage_id).strip()

    # 1. Direct file path
    direct = Path(raw)
    if direct.is_file():
        return direct.resolve()

    roots = tuple(ab_roots) if ab_roots is not None else DEFAULT_AB_ROOTS
    norm = raw.lower()
    norm_compact = norm.replace("-", "")

    # 2. Gallery manifest lookup (covers tags like "ga2", codes like "GA-2", stage_ids like "act16side_02")
    gallery_idx = _load_gallery_index()
    for key in (norm, norm_compact):
        rel = gallery_idx.get(key)
        if rel:
            hit = _find_in_roots(rel, roots)
            if hit is not None:
                return hit

    # 3. Official client stage_table.json lookup (`LevelId` -> `scenes/<level>/<stem>.ab`)
    stage_idx = _load_stage_table_index()
    for key in (norm, norm_compact, f"level_{norm}"):
        rel = stage_idx.get(key)
        if rel:
            hit = _find_in_roots(rel, roots)
            if hit is not None:
                return hit

    # 4. Relative scene path under AB roots (e.g. "scenes/activities/act16side/..."
    #    or level path like "obt/roguelike/ro5/level_rogue5_4-3")
    if "/" in raw or raw.endswith(".ab"):
        hit = _find_in_roots(raw, roots)
        if hit is not None:
            return hit
        rel_norm = raw.strip().replace("\\", "/").strip("/").lower()
        if not rel_norm.endswith(".ab"):
            stem = Path(rel_norm).name
            prefixed = rel_norm if rel_norm.startswith("scenes/") else f"scenes/{rel_norm}"
            hit = _find_in_roots(f"{prefixed}/{stem}.ab", roots)
            if hit is not None:
                return hit

    # 5. Cached O(1) filename index fallback across AB roots (`level_<stage_id>.ab` or `<stem>.<hash>.ab`)
    target_stem = norm if norm.startswith("level_") else f"level_{norm}"
    cand_names = (f"{target_stem}.ab", f"{norm}.ab")
    for root in roots:
        sidx = _get_scenes_filename_index(root)
        for cname in cand_names:
            hit = sidx.get(cname)
            if hit is not None and hit.is_file():
                return hit.resolve()

    return None


# ---------------------------------------------------------------------------
# Pure Zero-Heuristic Scene Light Extractor
# ---------------------------------------------------------------------------

def extract_raw_scene_lights(scene_ab_path: str | Path) -> dict[str, Any]:
    """Extract raw Unity `Light` and `RenderSettings` data from a scene `.ab` with ZERO heuristics.

    Returns:
      {
        "scene_ab": str,
        "sun": {euler_deg, color, intensity, cast_shadows, shadow_strength} | None,
        "directional_lights": [...],
        "ambient": {"sky": [r,g,b], "equator": [r,g,b], "ground": [r,g,b]},
        "ambient_intensity": float,
        "ambient_mode": int,
        "ambient_probe_dc": [r,g,b] | None,
        "local_lights": [...],
        "counts": {"directional": int, "area": int, "point": int, "spot": int},
      }
    """
    _ensure_lz4ak_decoder()
    scene_path = Path(scene_ab_path).resolve()
    if not scene_path.is_file():
        raise FileNotFoundError(f"Scene AssetBundle not found: {scene_path}")

    env = UnityPy.load(str(scene_path))

    tfs: dict[int, dict[str, Any]] = {}
    gos: dict[int, dict[str, Any]] = {}
    go_to_tf: dict[int, int] = {}
    tf_to_go: dict[int, int] = {}

    for obj in env.objects:
        tname = obj.type.name
        if tname == "GameObject":
            gos[obj.path_id] = obj.read_typetree()
        elif tname == "Transform":
            td = obj.read_typetree()
            tfs[obj.path_id] = td
            gpid = (td.get("m_GameObject") or {}).get("m_PathID", 0)
            go_to_tf[gpid] = obj.path_id
            tf_to_go[obj.path_id] = gpid

    def _is_active(tpid: int) -> bool:
        cur = tpid
        visited: set[int] = set()
        for _ in range(64):
            if not cur or cur not in tfs or cur in visited:
                break
            visited.add(cur)
            go = gos.get(tf_to_go.get(cur, 0))
            if go is not None and not go.get("m_IsActive", 1):
                return False
            cur = (tfs[cur].get("m_Father") or {}).get("m_PathID", 0)
        return True

    def _world_xform(
        tpid: int,
    ) -> tuple[
        tuple[float, float, float],
        tuple[float, float, float, float],
        tuple[float, float, float],
    ]:
        chain: list[dict[str, Any]] = []
        cur = tpid
        visited: set[int] = set()
        while cur and cur in tfs and cur not in visited:
            visited.add(cur)
            chain.append(tfs[cur])
            cur = (tfs[cur].get("m_Father") or {}).get("m_PathID", 0)
        chain.reverse()

        pos = (0.0, 0.0, 0.0)
        rot = (0.0, 0.0, 0.0, 1.0)
        scl = (1.0, 1.0, 1.0)
        for td in chain:
            lp = td.get("m_LocalPosition") or {}
            lr = td.get("m_LocalRotation") or {}
            ls = td.get("m_LocalScale") or {}
            lpx = _safe_float(lp.get("x", 0.0), 0.0)
            lpy = _safe_float(lp.get("y", 0.0), 0.0)
            lpz = _safe_float(lp.get("z", 0.0), 0.0)
            lrx = _safe_float(lr.get("x", 0.0), 0.0)
            lry = _safe_float(lr.get("y", 0.0), 0.0)
            lrz = _safe_float(lr.get("z", 0.0), 0.0)
            lrw = _safe_float(lr.get("w", 1.0), 1.0)
            lsx = _safe_float(ls.get("x", 1.0), 1.0)
            lsy = _safe_float(ls.get("y", 1.0), 1.0)
            lsz = _safe_float(ls.get("z", 1.0), 1.0)

            v = _qrot(rot, (lpx * scl[0], lpy * scl[1], lpz * scl[2]))
            pos = (pos[0] + v[0], pos[1] + v[1], pos[2] + v[2])
            rot = _qmul(rot, (lrx, lry, lrz, lrw))
            scl = (scl[0] * lsx, scl[1] * lsy, scl[2] * lsz)
        return pos, rot, scl

    # ------------------------------------------------------------------
    # 1. RenderSettings (raw ambient mode, intensity, colors, SH probe DC)
    # ------------------------------------------------------------------
    ambient_mode = 0
    ambient_intensity = 1.0
    ambient_probe_dc: list[float] | None = None
    rs_sky = [0.212, 0.227, 0.259]
    rs_equator = [0.114, 0.125, 0.133]
    rs_ground = [0.047, 0.043, 0.035]

    for obj in env.objects:
        if obj.type.name != "RenderSettings":
            continue
        rs = obj.read_typetree()
        ambient_mode = int(rs.get("m_AmbientMode", 0))
        ambient_intensity = round(_safe_float(rs.get("m_AmbientIntensity", 1.0), 1.0, 0.0, 8.0), 4)
        rs_sky = _read_rgb(rs.get("m_AmbientSkyColor"), (0.212, 0.227, 0.259))
        rs_equator = _read_rgb(rs.get("m_AmbientEquatorColor"), (0.114, 0.125, 0.133))
        rs_ground = _read_rgb(rs.get("m_AmbientGroundColor"), (0.047, 0.043, 0.035))

        ap = rs.get("m_AmbientProbe") or {}
        if isinstance(ap, dict):
            raw_dc = (
                ap.get("sh[ 0]", ap.get("sh[0]", None)),
                ap.get("sh[ 9]", ap.get("sh[9]", None)),
                ap.get("sh[18]", None),
            )
            if all(_is_finite_in(v, 0.0, 8.0) for v in raw_dc):
                dc_vals = [float(v) for v in raw_dc]
                if max(dc_vals) > 1e-4:
                    ambient_probe_dc = [round(v, 4) for v in dc_vals]
        break

    # Populate raw ambient strictly according to RenderSettings.m_AmbientMode (zero heuristics!)
    if ambient_mode == 1:  # Unity AmbientMode.Trilight
        ambient = {
            "sky": list(rs_sky),
            "equator": list(rs_equator),
            "ground": list(rs_ground),
        }
    elif ambient_mode == 3:  # Unity AmbientMode.Flat
        ambient = {
            "sky": list(rs_sky),
            "equator": list(rs_sky),
            "ground": list(rs_sky),
        }
    else:  # Unity AmbientMode.Skybox (0) -> raw SH L0 DC in sRGB, or RenderSettings colors if probe corrupt
        if ambient_probe_dc is not None:
            dc_srgb = _linear_to_srgb_rgb(ambient_probe_dc)
            ambient = {
                "sky": list(dc_srgb),
                "equator": list(dc_srgb),
                "ground": list(dc_srgb),
            }
        else:
            ambient = {
                "sky": list(rs_sky),
                "equator": list(rs_equator),
                "ground": list(rs_ground),
            }

    # ------------------------------------------------------------------
    # 2. Active Unity Light Components (Directional, Area, Point, Spot)
    # ------------------------------------------------------------------
    directional_lights: list[dict[str, Any]] = []
    local_lights: list[dict[str, Any]] = []

    for obj in env.objects:
        if obj.type.name != "Light":
            continue
        d = obj.read_typetree()
        if not d.get("m_Enabled", 1):
            continue
        ltype = int(d.get("m_Type", -1))
        if ltype not in (0, 1, 2, 3):
            continue

        gpid = (d.get("m_GameObject") or {}).get("m_PathID", 0)
        tpid = go_to_tf.get(gpid, 0)
        if not tpid or not _is_active(tpid):
            continue

        raw_intensity = d.get("m_Intensity", 0.0)
        if not _is_finite_in(raw_intensity, 0.0, 500.0):
            continue
        intensity = float(raw_intensity)
        rgb = _read_rgb(d.get("m_Color"), (1.0, 1.0, 1.0))
        if intensity <= 0.01 or max(rgb) <= 0.01:
            continue

        pos, rot, scl = _world_xform(tpid)
        if not all(math.isfinite(v) for v in pos):
            continue

        fwd = _norm3(_qrot(rot, (0.0, 0.0, 1.0)))
        name = str((gos.get(gpid) or {}).get("m_Name", ""))

        if ltype == 1:  # Directional
            sh = d.get("m_Shadows") or {}
            cast_shadows = int(sh.get("m_Type", 0)) != 0
            sh_strength = (
                round(_safe_float(sh.get("m_Strength", 0.5), 0.5, 0.0, 1.0), 4)
                if cast_shadows
                else 0.0
            )
            directional_lights.append(
                {
                    "name": name,
                    "euler_deg": _quat_to_unity_euler_deg(rot),
                    "forward": [round(v, 4) for v in fwd],
                    "color": rgb,
                    "intensity": round(intensity, 4),
                    "cast_shadows": cast_shadows,
                    "shadow_strength": sh_strength,
                }
            )
            continue

        # Local light: Area (3), Point (2), Spot (0)
        rgt = _norm3(_qrot(rot, (1.0, 0.0, 0.0)))
        up = _norm3(_qrot(rot, (0.0, 1.0, 0.0)))
        asz = d.get("m_AreaSize") or {"x": 1.0, "y": 1.0}
        aw = max(0.05, _safe_float(asz.get("x", 1.0), 1.0, 0.0, 1000.0) * abs(scl[0]))
        ah = max(0.05, _safe_float(asz.get("y", 1.0), 1.0, 0.0, 1000.0) * abs(scl[1]))
        rng = _safe_float(d.get("m_Range", 10.0), 10.0, 0.1, 1000.0)
        spot_ang = _safe_float(d.get("m_SpotAngle", 45.0), 45.0, 1.0, 179.0)

        local_lights.append(
            {
                "name": name,
                "type": ltype,
                "pos": [round(v, 4) for v in pos],
                "color": rgb,
                "intensity": round(intensity, 4),
                "range": round(rng, 3),
                "right": [round(v, 4) for v in rgt],
                "up": [round(v, 4) for v in up],
                "forward": [round(v, 4) for v in fwd],
                "area_size": [round(aw, 4), round(ah, 4)],
                "spot_angle": round(spot_ang, 2),
            }
        )

    # Sort directional lights by raw luminous power (highest first)
    directional_lights.sort(
        key=lambda l: l["intensity"] * max(l["color"]),
        reverse=True,
    )

    # Sort local lights by raw effective power (intensity * max(color) * area_factor)
    local_lights.sort(
        key=lambda l: (
            l["intensity"]
            * max(l["color"])
            * (l["area_size"][0] * l["area_size"][1] if l["type"] == 3 else 1.0)
        ),
        reverse=True,
    )

    # Primary active directional sun in canonical v2 `sun` dict shape
    sun: dict[str, Any] | None = None
    if directional_lights:
        top = directional_lights[0]
        sun = {
            "euler_deg": list(top["euler_deg"]),
            "color": list(top["color"]),
            "intensity": top["intensity"],
            "cast_shadows": top["cast_shadows"],
            "shadow_strength": top["shadow_strength"],
        }

    counts = {
        "directional": len(directional_lights),
        "area": sum(1 for l in local_lights if l["type"] == 3),
        "point": sum(1 for l in local_lights if l["type"] == 2),
        "spot": sum(1 for l in local_lights if l["type"] == 0),
    }

    return {
        "scene_ab": str(scene_path),
        "sun": sun,
        "directional_lights": directional_lights,
        "ambient": ambient,
        "ambient_intensity": ambient_intensity,
        "ambient_mode": ambient_mode,
        "ambient_probe_dc": ambient_probe_dc,
        "local_lights": local_lights,
        "counts": counts,
    }


def _main(argv: Sequence[str]) -> int:
    if len(argv) < 2 or argv[1] in ("-h", "--help"):
        print("Usage: python light_extractor.py <scene_ab_or_stage_id> [--json]")
        return 0

    target = argv[1]
    as_json = "--json" in argv[2:]
    scene_ab = find_stage_scene_ab(target)
    if scene_ab is None:
        print(f"ERROR: Could not locate scene AssetBundle for '{target}'", file=sys.stderr)
        return 1

    data = extract_raw_scene_lights(scene_ab)
    if as_json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0

    c = data["counts"]
    print(f"Scene AB         : {data['scene_ab']}")
    print(
        f"Light Counts     : dir={c['directional']} area={c['area']} "
        f"point={c['point']} spot={c['spot']} (local_total={len(data['local_lights'])})"
    )
    print(
        f"RenderSettings   : mode={data['ambient_mode']} intensity={data['ambient_intensity']} "
        f"probe_dc={data['ambient_probe_dc']}"
    )
    print(
        f"Ambient (raw)    : sky={data['ambient']['sky']} "
        f"eq={data['ambient']['equator']} grd={data['ambient']['ground']}"
    )
    if data["sun"] is not None:
        s = data["sun"]
        print(
            f"Primary Sun      : euler={s['euler_deg']} color={s['color']} "
            f"int={s['intensity']} shadows={s['cast_shadows']}({s['shadow_strength']})"
        )
    else:
        print("Primary Sun      : None")

    if data["local_lights"]:
        print("Top 5 Local Lights:")
        for i, l in enumerate(data["local_lights"][:5], 1):
            tstr = {0: "Spot", 2: "Point", 3: "Area"}.get(l["type"], str(l["type"]))
            print(
                f"  {i}. [{tstr:5s}] {l['name']!r:22s} int={l['intensity']:<5} "
                f"rgb={l['color']} rng={l['range']} pos={l['pos']} area={l['area_size']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv))
