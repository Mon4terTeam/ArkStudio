#!/usr/bin/env python3
"""Pure UnityPy Zero-Shell scene metadata extractor, edge-trim classifier, and tile Z calibrator.

Reads authentic per-scene parameters directly from official Arknights `.ab` scene bundles
and `stage_table.json` `MapThemes` — with ZERO fabricated guesses and ZERO dependency on
legacy host donor scenes (`main_01-07`).

Canonical Zero-Shell fields extracted for `theme_packs/<theme>/defaults.json`:
  1. `highland_height` (`float`, from `MapGraphic._mapSettings.highlandHeight`)
  2. `emission_color` (`str` `#RRGGBB`, from `stage_table.MapThemes[theme].EmissionColor`,
     defaulting to `"#0A5000"` when official theme omits it)
  3. `highland_emission_color` (optional `str` `#RRGGBB`, emitted ONLY when distinct from
     `emission_color` in `MapThemes`)
  4. `camera_effect` (`str`, from `MapGraphic._effectSettings.cameraEffect`)
  5. `map_effects` (`list[str]`, non-empty keys from `MapGraphic._effectSettings.mapEffects`)
  6. `camera_background_color` (`[r, g, b]` 0..1, from non-auxiliary active main
     `Camera.m_BackGroundColor` rejecting Unity default cornflower blue `#314D79`, else
     non-default `RenderSettings` fog/ambient ground, else theme backdrop / raw scene ambient)
"""
from __future__ import annotations

import json
import math
import statistics
import struct
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

import UnityPy

TOOLS_DIR = Path(__file__).resolve().parents[1]
ARK_BATTLE_ROOT = TOOLS_DIR.parent
REPO_ROOT = ARK_BATTLE_ROOT.parent

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from theme_adapters.base import DEFAULT_STAGE_TABLE, sanitize_hex_color  # noqa: E402
from theme_adapters.light_extractor import (  # noqa: E402
    _ensure_lz4ak_decoder,
    extract_raw_scene_lights,
    find_stage_scene_ab,
)

DEFAULT_HIGHLAND_HEIGHT = 0.40
DEFAULT_EMISSION_COLOR_HEX = "#0A5000"
DEFAULT_GRAPHIC_HOLDER_Z = 0.02

# Unity Editor default camera cornflower blue (#314D79 = 49/255, 77/255, 121/255)
UNITY_DEFAULT_BLUE_RGB: tuple[float, float, float] = (0.1922, 0.3020, 0.4745)
# Unity default RenderSettings.m_AmbientGroundColor
UNITY_DEFAULT_AMBIENT_GROUND_RGB: tuple[float, float, float] = (0.047, 0.043, 0.035)
# Unity default RenderSettings.m_FogColor
UNITY_DEFAULT_FOG_RGB: tuple[float, float, float] = (0.5, 0.5, 0.5)

_AUXILIARY_CAMERA_TOKENS = (
    "shadow",
    "highlight",
    "fog",
    "reflect",
    "fake",
    "perspectiveui",
    "ui",
    "minimap",
    "depth",
    "pollut",
)

_HIGHLAND_TILE_KEYS = frozenset(("tile_wall", "tile_forbidden"))
_LOWLAND_TILE_KEYS = frozenset((
    "tile_road",
    "tile_floor",
    "tile_start",
    "tile_end",
    "tile_hole",
    "tile_ice",
    "tile_icestr",
    "tile_icetur_lb",
    "tile_icetur_lt",
    "tile_icetur_rb",
    "tile_icetur_rt",
    "tile_deepwater",
    "tile_shallowwater",
    "tile_water",
    "tile_grass",
    "tile_healing",
    "tile_infection",
    "tile_corrosion",
    "tile_corrosion_2",
    "tile_telin",
    "tile_telout",
    "tile_fence",
    "tile_fence_bound",
    "tile_volcano",
    "tile_volspread",
    "tile_quicksand",
    "tile_reed",
    "tile_reedf",
    "tile_reedw",
    "tile_mire",
    "tile_puddle",
    "tile_steam",
    "tile_defup",
    "tile_bigforce",
))

_MAP_THEMES_CACHE: dict[tuple[str, int], dict[str, dict[str, str]]] = {}


def _clamp(v: float, lo: float, hi: float) -> float:
    if not math.isfinite(v):
        return lo
    return max(lo, min(hi, v))


def _rgb_dist_sq(a: Sequence[float], b: Sequence[float]) -> float:
    return sum((float(a[i]) - float(b[i])) ** 2 for i in range(3))


def is_unity_default_blue(rgb: Sequence[float]) -> bool:
    """Return True if `rgb` matches Unity's unconfigured default camera blue (#314D79)."""
    if len(rgb) != 3:
        return False
    return _rgb_dist_sq(rgb, UNITY_DEFAULT_BLUE_RGB) < 0.002


def _normalize_hex_upper(val: Any) -> str:
    s = sanitize_hex_color(val)
    if not s or not s.startswith("#") or len(s) not in (7, 9):
        return ""
    return s[:7].upper()


def _valid_rgb01(val: Any) -> list[float] | None:
    if not isinstance(val, Sequence) or isinstance(val, (str, bytes)) or len(val) != 3:
        return None
    out: list[float] = []
    for x in val:
        try:
            f = float(x)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(f):
            return None
        out.append(round(_clamp(f, 0.0, 1.0), 4))
    return out


def load_map_themes_lookup(stage_table: Path = DEFAULT_STAGE_TABLE) -> dict[str, dict[str, str]]:
    """Load sanitized `stage_table.json` `MapThemes` including `highlandEmissionColor`."""
    p = Path(stage_table).resolve()
    if not p.is_file():
        return {}
    key = (str(p), p.stat().st_mtime_ns)
    cached = _MAP_THEMES_CACHE.get(key)
    if cached is not None:
        return cached

    raw = json.loads(p.read_text(encoding="utf-8"))
    mt = raw.get("MapThemes") or raw.get("mapThemes") or {}
    out: dict[str, dict[str, str]] = {}
    for tid, e in mt.items():
        if not isinstance(e, dict):
            continue

        def _g(pascal: str, camel: str) -> Any:
            return e.get(pascal) if e.get(pascal) is not None else e.get(camel)

        out[str(tid)] = {
            "themeId": str(_g("ThemeId", "themeId") or tid).strip(),
            "unitColor": sanitize_hex_color(_g("UnitColor", "unitColor")),
            "buildableColor": sanitize_hex_color(_g("BuildableColor", "buildableColor")),
            "emissionColor": _normalize_hex_upper(_g("EmissionColor", "emissionColor")),
            "highlandBuildableColor": sanitize_hex_color(
                _g("HighlandBuildableColor", "highlandBuildableColor")
            ),
            "highlandEmissionColor": _normalize_hex_upper(
                _g("HighlandEmissionColor", "highlandEmissionColor")
            ),
            "trapTintColor": sanitize_hex_color(_g("TrapTintColor", "trapTintColor")),
            "themeType": str(_g("ThemeType", "themeType") or "").strip(),
        }
    _MAP_THEMES_CACHE[key] = out
    return out


def resolve_map_theme_entry(
    theme_key: str,
    stage_table: Path = DEFAULT_STAGE_TABLE,
) -> dict[str, str] | None:
    """Resolve `MapGraphic._mapSettings.theme` against `stage_table.json` `MapThemes`."""
    tk = str(theme_key or "").strip()
    if not tk:
        return None
    mt = load_map_themes_lookup(stage_table)
    if tk in mt:
        return mt[tk]
    tk_low = tk.lower()
    for k, v in mt.items():
        if k.lower() == tk_low:
            return v
    return None


def _derive_backdrop_from_ambient(ambient: Mapping[str, Any] | None) -> list[float] | None:
    if not isinstance(ambient, Mapping):
        return None
    grd = _valid_rgb01(ambient.get("ground"))
    sky = _valid_rgb01(ambient.get("sky"))
    if grd is None and sky is None:
        return None
    g = grd if grd is not None else [0.24, 0.26, 0.30]
    s = sky if sky is not None else [0.45, 0.50, 0.58]
    return [round(_clamp(0.45 * g[i] + 0.15 * s[i], 0.03, 0.48), 4) for i in range(3)]


def extract_scene_metadata(
    scene_ab_path: str | Path,
    *,
    fallback_bg_color: Sequence[float] | None = None,
    lighting_preset: Mapping[str, Any] | None = None,
    stage_table: Path = DEFAULT_STAGE_TABLE,
    senv: Any | None = None,
) -> dict[str, Any]:
    """Extract all 6 Zero-Shell scene parameters directly from a Unity scene `.ab`.

    Returns:
      {
        "highland_height": float,
        "emission_color": str,               # "#RRGGBB" (defaults to "#0A5000")
        "highland_emission_color": str|None, # only non-None when distinct from emission_color
        "camera_effect": str,                # "" when none
        "map_effects": list[str],            # [] when none
        "camera_background_color": [r,g,b],  # guaranteed finite 0..1 and never Unity default blue
        "map_theme_key": str,
        "camera_view": int | None,
        "graphic_holder_z": float,
        "camera_background_source": str,
        "has_map_graphic": bool,
      }
    """
    _ensure_lz4ak_decoder()
    scene_path = Path(scene_ab_path).resolve()
    if senv is None:
        if not scene_path.is_file():
            raise FileNotFoundError(f"Scene AssetBundle not found: {scene_path}")
        senv = UnityPy.load(str(scene_path))

    assets = list(senv.assets)
    if not assets:
        raise RuntimeError(f"Scene AssetBundle contains no Unity assets: {scene_path}")
    scene_asset = max(
        assets,
        key=lambda a: sum(1 for o in a.objects.values() if o.type.name == "GameObject"),
    )

    go_names: dict[int, str] = {}
    tf_by_pid: dict[int, dict[str, Any]] = {}
    go_to_tf: dict[int, int] = {}
    by_pid = {o.path_id: o for o in scene_asset.objects.values()}

    for o in scene_asset.objects.values():
        if o.type.name == "GameObject":
            gd = o.read_typetree()
            go_names[o.path_id] = str(gd.get("m_Name") or "")
            for c in gd.get("m_Component") or []:
                cp = int((c.get("component") or {}).get("m_PathID", 0))
                co = by_pid.get(cp)
                if co and co.type.name == "Transform":
                    go_to_tf[o.path_id] = cp
        elif o.type.name == "Transform":
            tf_by_pid[o.path_id] = o.read_typetree()

    # GraphicHolder.localPosition.z (typically +0.02 in official Arknights scenes)
    graphic_holder_z = DEFAULT_GRAPHIC_HOLDER_Z
    for gpid, gname in go_names.items():
        if gname == "GraphicHolder":
            tpid = go_to_tf.get(gpid, 0)
            tf = tf_by_pid.get(tpid)
            if tf:
                lp = tf.get("m_LocalPosition") or {}
                z_val = float(lp.get("z", DEFAULT_GRAPHIC_HOLDER_Z))
                if math.isfinite(z_val) and -0.25 <= z_val <= 0.25:
                    graphic_holder_z = round(z_val, 4)
            break

    # 1. MapGraphic (_mapSettings & _effectSettings)
    has_map_graphic = False
    highland_height = DEFAULT_HIGHLAND_HEIGHT
    map_theme_key = ""
    camera_view: int | None = None
    camera_effect = ""
    map_effects: list[str] = []

    for o in scene_asset.objects.values():
        if o.type.name != "MonoBehaviour":
            continue
        try:
            mb = o.read_typetree()
        except Exception:
            continue
        if "_mapSettings" not in mb and "_effectSettings" not in mb:
            continue
        has_map_graphic = True
        ms = mb.get("_mapSettings") or {}
        if isinstance(ms, dict):
            raw_hh = ms.get("highlandHeight")
            if raw_hh is not None:
                try:
                    hh_f = float(raw_hh)
                    if math.isfinite(hh_f) and hh_f > 0.0:
                        highland_height = round(_clamp(hh_f, 0.05, 1.50), 4)
                except (TypeError, ValueError):
                    pass
            map_theme_key = str(ms.get("theme") or "").strip()
            if ms.get("cameraView") is not None:
                try:
                    camera_view = int(ms["cameraView"])
                except (TypeError, ValueError):
                    pass

        es = mb.get("_effectSettings") or {}
        if isinstance(es, dict):
            camera_effect = str(es.get("cameraEffect") or "").strip()
            seen_eff: set[str] = set()
            for item in es.get("mapEffects") or []:
                if isinstance(item, dict):
                    ek = str(item.get("key") or "").strip()
                elif isinstance(item, str):
                    ek = item.strip()
                else:
                    ek = ""
                if ek and ek not in seen_eff:
                    seen_eff.add(ek)
                    map_effects.append(ek)
        break

    # 2. Emission colors from official stage_table MapThemes
    mt_entry = resolve_map_theme_entry(map_theme_key, stage_table=stage_table)
    raw_em = (mt_entry or {}).get("emissionColor", "")
    raw_hi_em = (mt_entry or {}).get("highlandEmissionColor", "")
    emission_color = raw_em if raw_em else DEFAULT_EMISSION_COLOR_HEX
    highland_emission_color: str | None = None
    if raw_hi_em and raw_hi_em.upper() != emission_color.upper():
        highland_emission_color = raw_hi_em

    # 3. Camera & RenderSettings -> camera_background_color (NEVER Unity default cornflower blue!)
    scene_cam_bg: list[float] | None = None
    for o in scene_asset.objects.values():
        if o.type.name != "Camera":
            continue
        cd = o.read_typetree()
        if not cd.get("m_Enabled", 0):
            continue
        clear_flags = int(cd.get("m_ClearFlags", 0))
        if clear_flags not in (1, 2):  # 1=Skybox, 2=SolidColor; skip 3=DepthOnly, 4=Nothing
            continue
        # Skip render-to-texture auxiliary cameras (ShadowCamera, HighlightCamera, fog_cam, etc.)
        tt = cd.get("m_TargetTexture") or {}
        if isinstance(tt, dict) and int(tt.get("m_PathID", 0)) != 0:
            continue
        gpid = int((cd.get("m_GameObject") or {}).get("m_PathID", 0))
        gname_low = go_names.get(gpid, "").lower()
        if any(tok in gname_low for tok in _AUXILIARY_CAMERA_TOKENS):
            continue
        bg = cd.get("m_BackGroundColor") or {}
        rgb = _valid_rgb01([bg.get("r", 0.0), bg.get("g", 0.0), bg.get("b", 0.0)])
        if rgb is not None and not is_unity_default_blue(rgb):
            scene_cam_bg = rgb
            break

    rs_fog_bg: list[float] | None = None
    rs_ground_bg: list[float] | None = None
    for o in scene_asset.objects.values():
        if o.type.name != "RenderSettings":
            continue
        rs = o.read_typetree()
        if rs.get("m_Fog", False):
            fc = rs.get("m_FogColor") or {}
            rgb = _valid_rgb01([fc.get("r", 0.5), fc.get("g", 0.5), fc.get("b", 0.5)])
            if rgb is not None and _rgb_dist_sq(rgb, UNITY_DEFAULT_FOG_RGB) >= 0.001 and not is_unity_default_blue(rgb):
                rs_fog_bg = rgb
        ag = rs.get("m_AmbientGroundColor") or {}
        ag_rgb = _valid_rgb01([ag.get("r", 0.047), ag.get("g", 0.043), ag.get("b", 0.035)])
        if (
            ag_rgb is not None
            and _rgb_dist_sq(ag_rgb, UNITY_DEFAULT_AMBIENT_GROUND_RGB) >= 0.001
            and not is_unity_default_blue(ag_rgb)
        ):
            rs_ground_bg = ag_rgb
        break

    cam_bg: list[float] | None = None
    cam_bg_src = ""
    if scene_cam_bg is not None:
        cam_bg = scene_cam_bg
        cam_bg_src = "scene_camera"
    elif rs_fog_bg is not None:
        cam_bg = rs_fog_bg
        cam_bg_src = "render_settings_fog"
    elif rs_ground_bg is not None:
        cam_bg = rs_ground_bg
        cam_bg_src = "render_settings_ambient_ground"
    else:
        fb = _valid_rgb01(fallback_bg_color)
        if fb is not None and not is_unity_default_blue(fb):
            cam_bg = fb
            cam_bg_src = "fallback_bg_color"
        else:
            lp_amb = (lighting_preset or {}).get("ambient") if isinstance(lighting_preset, Mapping) else None
            lp_bg = _derive_backdrop_from_ambient(lp_amb)
            if lp_bg is not None and not is_unity_default_blue(lp_bg):
                cam_bg = lp_bg
                cam_bg_src = "lighting_preset_ambient"
            else:
                try:
                    raw_l = extract_raw_scene_lights(scene_path)
                    raw_bg = _derive_backdrop_from_ambient(raw_l.get("ambient"))
                except Exception:
                    raw_bg = None
                if raw_bg is not None and not is_unity_default_blue(raw_bg):
                    cam_bg = raw_bg
                    cam_bg_src = "raw_scene_ambient"
                else:
                    cam_bg = [0.09, 0.105, 0.135]
                    cam_bg_src = "neutral_slate_fallback"

    return {
        "highland_height": highland_height,
        "emission_color": emission_color,
        "highland_emission_color": highland_emission_color,
        "camera_effect": camera_effect,
        "map_effects": map_effects,
        "camera_background_color": cam_bg,
        "map_theme_key": map_theme_key,
        "camera_view": camera_view,
        "graphic_holder_z": graphic_holder_z,
        "camera_background_source": cam_bg_src,
        "has_map_graphic": has_map_graphic,
    }


# ---------------------------------------------------------------------------
# Authoritative Scene Tile Grid Reader (Map._tiles._tiles)
# ---------------------------------------------------------------------------

def read_scene_tile_grid(
    scene_ab_path: str | Path,
    *,
    senv: Any | None = None,
) -> tuple[int, int, dict[tuple[int, int], dict[str, Any]]]:
    """Read `(map_w, map_h, cells)` directly from `Map._tiles._tiles` inside a scene AB."""
    _ensure_lz4ak_decoder()
    if senv is None:
        senv = UnityPy.load(str(Path(scene_ab_path).resolve()))
    assets = list(senv.assets)
    if not assets:
        return 0, 0, {}
    scene_asset = max(
        assets,
        key=lambda a: sum(1 for o in a.objects.values() if o.type.name == "GameObject"),
    )
    by_pid = {o.path_id: o for o in scene_asset.objects.values()}
    go_by_pid: dict[int, dict[str, Any]] = {}
    tf_by_pid: dict[int, dict[str, Any]] = {}
    go_to_tf: dict[int, int] = {}

    for o in scene_asset.objects.values():
        if o.type.name == "GameObject":
            gd = o.read_typetree()
            go_by_pid[o.path_id] = gd
            for c in gd.get("m_Component") or []:
                cp = int((c.get("component") or {}).get("m_PathID", 0))
                co = by_pid.get(cp)
                if co and co.type.name == "Transform":
                    go_to_tf[o.path_id] = cp
        elif o.type.name == "Transform":
            tf_by_pid[o.path_id] = o.read_typetree()

    map_w = map_h = 0
    cells: dict[tuple[int, int], dict[str, Any]] = {}
    for go in go_by_pid.values():
        if go.get("m_Name") != "Map":
            continue
        for c in go.get("m_Component") or []:
            co = by_pid.get(int((c.get("component") or {}).get("m_PathID", 0)))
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
                    tdata = tmb.get("_data") or {}
                    ht = int(tdata.get("heightType", tmb.get("_heightType", 0)))
                    bt = int(tdata.get("buildableType", tmb.get("_buildableType", 0)))
                    cells[(r, col)] = {
                        "row": r,
                        "col": col,
                        "tile_key": tk,
                        "height_type": ht,
                        "buildable_type": bt,
                        "world_x": col - (map_w - 1) * 0.5,
                        "world_y": r - (map_h - 1) * 0.5,
                        "world_z": float(lp.get("z", 0.0)),
                    }
                return map_w, map_h, cells
    return map_w, map_h, cells


# ---------------------------------------------------------------------------
# Edge Trim `only_tile_keys` Auto-Classification
# ---------------------------------------------------------------------------

def classify_edge_trim_only_tile_keys(
    trim_spec: Mapping[str, Any],
    placed_props: Sequence[Mapping[str, Any]],
    map_w: int,
    map_h: int,
    cells: Mapping[tuple[int, int], Mapping[str, Any]],
    *,
    prop_size: Sequence[float] | None = None,
) -> tuple[list[str] | None, dict[str, Any]]:
    """Inspect placed trim instances in the official source scene against the tile grid
    to determine whether `only_tile_keys: ["tile_forbidden"]` must be set.

    Prevents the `kweilan` 35cm prison-box bug across ALL themes:
      - In `map_decor.cpp`, `match="highland_outer"` emits a trim along every edge where a
        Highland cell (`tile_wall` OR `tile_forbidden`) borders Lowland / Void / Pit.
      - We inspect every instance of this trim mesh in the source scene across its thin axis.
      - If ZERO instances sit on the `tile_wall` side (`dist <= 0.505` from the `tile_wall`
        center) of a `tile_wall <-> drop` (Lowland / Void / Pit / OOB) edge, then the trim
        in the official scene NEVER wraps deployable `tile_wall` highland pads, so we return
        `["tile_forbidden"]`.
      - If at least one instance genuinely sits on a deployable `tile_wall <-> drop` edge,
        we return `None` (allowing it on both `tile_forbidden` and `tile_wall`).
    """
    match_rule = str(trim_spec.get("match") or "highland_outer").strip().lower()
    if match_rule not in ("highland_outer", "highland_drop", "highland_void"):
        return None, {"skipped": True, "reason": f"match={match_rule}"}

    tmesh = str(trim_spec.get("mesh_path") or "")
    if not tmesh or map_w <= 0 or map_h <= 0 or not cells:
        return None, {"skipped": True, "reason": "missing_grid_or_mesh"}

    exact_hits = [pr for pr in placed_props if str(pr.get("mesh_path") or "") == tmesh]
    if exact_hits:
        hits = exact_hits
    else:
        tstem = Path(tmesh).stem
        tbase = "_".join(tstem.split("_")[:-1]) if "_" in tstem else tstem
        hits = [
            pr for pr in placed_props
            if Path(str(pr.get("mesh_path") or "")).stem.startswith(tbase + "_")
        ]

    if not hits:
        return None, {"instances": 0, "skipped": True, "reason": "no_instances_in_scene"}

    sx = float(prop_size[0]) if prop_size and len(prop_size) >= 2 else 1.0
    sy = float(prop_size[1]) if prop_size and len(prop_size) >= 2 else 0.12
    horiz = sx >= sy
    span = max(1, int(round(max(sx, sy))))
    seg_offsets = [-(span - 1) * 0.5 + i for i in range(span)]

    wall_drop_edges = 0
    wall_forb_edges = 0
    forb_drop_edges = 0
    forb_interior_edges = 0
    low_only_edges = 0
    oob_edges = 0

    def _is_hi_wall(c: Mapping[str, Any] | None) -> bool:
        return c is not None and str(c.get("tile_key")) == "tile_wall"

    def _is_hi_forb(c: Mapping[str, Any] | None) -> bool:
        return c is not None and int(c.get("height_type", 0)) == 1 and str(c.get("tile_key")) != "tile_wall"

    def _is_drop(c: Mapping[str, Any] | None) -> bool:
        if c is None:
            return True
        tk = str(c.get("tile_key") or "")
        return int(c.get("height_type", 0)) == 0 or tk in ("tile_hole", "tile_empty", "tile_woodrd")

    for pr in hits:
        off3 = pr.get("offset") or [0.0, 0.0, 0.0]
        ox, oy = float(off3[0]), float(off3[1])
        fc = ox + (map_w - 1) * 0.5
        fr = oy + (map_h - 1) * 0.5

        for seg_off in seg_offsets:
            sc = fc + (seg_off if horiz else 0.0)
            sr = fr + (0.0 if horiz else seg_off)
            if horiz:
                k1 = (round(sr - 0.35), round(sc))
                k2 = (round(sr + 0.35), round(sc))
            else:
                k1 = (round(sr), round(sc - 0.35))
                k2 = (round(sr), round(sc + 0.35))

            c1 = cells.get(k1)
            c2 = cells.get(k2)
            if c1 is None and c2 is None:
                oob_edges += 1
                continue

            # Check if trim genuinely belongs to a deployable tile_wall drop edge
            # (strictly within 0.505 tiles of the tile_wall cell center along the thin axis,
            # so a railing inside an adjacent lowland/special tile at +0.53 does not misclassify!).
            def _on_wall_side(wall_key: tuple[int, int]) -> bool:
                wr, wc = wall_key
                return (abs(sr - wr) <= 0.505) if horiz else (abs(sc - wc) <= 0.505)

            if (_is_hi_wall(c1) and _is_drop(c2) and _on_wall_side(k1)) or (
                _is_hi_wall(c2) and _is_drop(c1) and _on_wall_side(k2)
            ):
                wall_drop_edges += 1
            elif (_is_hi_wall(c1) and _is_hi_forb(c2)) or (_is_hi_wall(c2) and _is_hi_forb(c1)):
                wall_forb_edges += 1
            elif (_is_hi_forb(c1) and _is_drop(c2)) or (_is_hi_forb(c2) and _is_drop(c1)):
                forb_drop_edges += 1
            elif _is_hi_forb(c1) or _is_hi_forb(c2):
                forb_interior_edges += 1
            else:
                low_only_edges += 1

    audit = {
        "instances": len(hits),
        "wall_drop_edges": wall_drop_edges,
        "wall_forb_edges": wall_forb_edges,
        "forb_drop_edges": forb_drop_edges,
        "forb_interior_edges": forb_interior_edges,
        "low_only_edges": low_only_edges,
        "oob_edges": oob_edges,
    }
    if wall_drop_edges == 0:
        return ["tile_forbidden"], audit
    return None, audit


# ---------------------------------------------------------------------------
# Tile Pad `z_offset` Calibration (ARKM flat standing surface + Source Scene)
# ---------------------------------------------------------------------------

def measure_arkm_flat_standing_z(arkm_path: Path) -> float | None:
    """Measure the dominant upward-facing (`normal.z < -0.75`) flat standing surface Z
    in a tile `.arkm` mesh (where `bounds_min.z == 0.0` at the topmost rim/lip)."""
    if not arkm_path.is_file():
        return None
    data = arkm_path.read_bytes()
    if len(data) < 44 or data[:4] != b"ARKM":
        return None
    _ver, flags, vcnt, icnt, _bx0, _by0, bz0, _bx1, _by1, _bz1 = struct.unpack_from("<IIII6f", data, 4)
    if vcnt <= 0 or icnt <= 0:
        return None
    off = 44
    pos = struct.unpack_from(f"<{vcnt * 3}f", data, off)
    off += vcnt * 12
    if flags & 1:
        off += vcnt * 12
    if flags & 2:
        off += vcnt * 8
    idxs = struct.unpack_from(f"<{icnt}i", data, off)

    bins: dict[float, float] = {}
    for t in range(0, icnt, 3):
        i0, i1, i2 = idxs[t], idxs[t + 1], idxs[t + 2]
        x0, y0, z0 = pos[i0 * 3], pos[i0 * 3 + 1], pos[i0 * 3 + 2]
        x1, y1, z1 = pos[i1 * 3], pos[i1 * 3 + 1], pos[i1 * 3 + 2]
        x2, y2, z2 = pos[i2 * 3], pos[i2 * 3 + 1], pos[i2 * 3 + 2]
        cx = (x0 + x1 + x2) / 3.0
        cy = (y0 + y1 + y2) / 3.0
        cz = (z0 + z1 + z2) / 3.0
        e1x, e1y, e1z = x1 - x0, y1 - y0, z1 - z0
        e2x, e2y, e2z = x2 - x0, y2 - y0, z2 - z0
        nx = e1y * e2z - e1z * e2y
        ny = e1z * e2x - e1x * e2z
        nz = e1x * e2y - e1y * e2x
        area2 = math.sqrt(nx * nx + ny * ny + nz * nz)
        if area2 <= 1e-8 or (nz / area2) >= -0.75:
            continue
        weight = area2 * (2.0 if abs(cx) <= 0.35 and abs(cy) <= 0.35 else 1.0)
        bucket = round(cz / 0.002) * 0.002
        bins[bucket] = bins.get(bucket, 0.0) + weight

    if not bins:
        return round(float(bz0), 4)
    mode_z = max(bins.items(), key=lambda kv: kv[1])[0]
    return round(float(mode_z), 4)


def target_height_type_for_tile_key(tile_key: str) -> int:
    """Return 1 for highland tile keys (`tile_wall`, `tile_forbidden`), else 0."""
    tk = str(tile_key or "").strip().lower()
    if tk in _HIGHLAND_TILE_KEYS or "high" in tk or tk.endswith("_wall"):
        return 1
    return 0


def calibrate_tile_z_offset(
    mesh_path: str,
    tile_key: str,
    *,
    pack_dir: Path | None = None,
    same_height_z_samples: Sequence[float] | None = None,
    any_height_z_samples: Sequence[float] | None = None,
    brush_typical_z: float | None = None,
    graphic_holder_z: float = DEFAULT_GRAPHIC_HOLDER_Z,
) -> tuple[float, str]:
    """Calibrate tile pad `z_offset` from source-scene placement Z and `.arkm` geometry.

    Because every exported `.arkm` tile brush has `bounds_min.z == 0.0`:
      - Flat lowland tiles sit at `GraphicHolder.localPosition.z = +0.02` (`z_offset = +0.02`),
        2cm below `GridRangeDrawer` (`0.0`).
      - Rimmed highland tiles (e.g. `rogue5_4-3` `s_playground_highground` with a 4.7cm lip)
        sit at `z_offset = -0.027` so the flat standing surface rests at `-highland_height + 0.02`.
      - Rejects cross-height contamination outliers (e.g. a lowland pad matched under a
        `tile_wall` giving `+0.42`) by requiring sane offset bounds `[-0.16, +0.05]`.
    """
    # 1. Authoritative same-height median from source scene cell_overrides
    if same_height_z_samples:
        valid = [float(z) for z in same_height_z_samples if math.isfinite(float(z)) and -0.16 <= float(z) <= 0.05]
        if valid:
            return round(statistics.median(valid), 4), "scene_same_height_median"

    # 2. Any-height median from source scene cell_overrides (still strictly within sane bounds)
    if any_height_z_samples:
        valid = [float(z) for z in any_height_z_samples if math.isfinite(float(z)) and -0.16 <= float(z) <= 0.05]
        if valid:
            return round(statistics.median(valid), 4), "scene_any_height_median"

    # 3. Brush typical_z_offset (strictly within sane bounds)
    if brush_typical_z is not None and math.isfinite(float(brush_typical_z)):
        tz = float(brush_typical_z)
        if -0.16 <= tz <= 0.05:
            return round(tz, 4), "brush_typical_z_offset"

    # 4. Pure geometry fallback from `.arkm` flat standing surface vs GraphicHolder.z (+0.02)
    if pack_dir is not None and mesh_path:
        flat_z = measure_arkm_flat_standing_z(pack_dir / mesh_path)
        if flat_z is not None:
            cal = round(_clamp(graphic_holder_z - flat_z, -0.16, 0.04), 4)
            return cal, "arkm_flat_surface"

    return round(graphic_holder_z, 4), "graphic_holder_default"


def resolve_theme_scene_ab(
    canonical_id: str,
    manifest: Mapping[str, Any] | None = None,
    registry_entry: Mapping[str, Any] | None = None,
) -> Path | None:
    """Resolve the authentic official `.ab` scene bundle for any Theme Pack canonical ID."""
    cands: list[str] = []
    for src in (manifest, registry_entry):
        if not isinstance(src, Mapping):
            continue
        for k in ("stage_id", "level_id", "legacy_tag", "official_code", "canonical_id"):
            val = src.get(k)
            if isinstance(val, str) and val.strip() and val.strip() not in cands:
                cands.append(val.strip())
    if canonical_id not in cands:
        cands.append(canonical_id)

    for key in cands:
        ab = find_stage_scene_ab(key)
        if ab is not None and ab.is_file():
            return ab
    return None
