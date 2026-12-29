"""Canonical schema constants, normalizers, and validators for CustomMapManifest v2.

Implements the explicit-mounting contract (zero implicit ``"auto"`` camera or vision
mounting):
  - ``components.camera`` (``none | draggable | scripted_move``)
  - ``components.vision`` (``none | night | pollute | fog | night+pollute``)
  - ``regions`` (named tile sets built from rects, tiles, tags, and exclusions)
  - ``visual_layers`` (named toggleable prop/tile-override layers)
  - ``vars`` (initial integer/float/bool/string director variables)
  - ``director`` (deterministic 30Hz rule list: ``id``, ``once``, ``on``, ``if``, ``do``)
"""
from __future__ import annotations

import copy
import math
from pathlib import Path
import sys
from collections.abc import Mapping, Sequence
from typing import Any

_SRC_DIR = Path(__file__).resolve().parents[2] / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from arkbattle.sandbox import extract_custom_map_deps as extract_custom_map_planner_deps  # noqa: E402

# Canonical Unity LightType values consumed by ArkCustom/SceneRealtimeLights
LIGHT_TYPE_SPOT = 0
LIGHT_TYPE_POINT = 2
LIGHT_TYPE_AREA = 3
VALID_LIGHT_TYPES = frozenset((LIGHT_TYPE_SPOT, LIGHT_TYPE_POINT, LIGHT_TYPE_AREA))

MAX_LOCAL_LIGHTS = 128

VALID_RENDERERS = ("realtime_pbr",)
VALID_VOID_POLICIES = ("explicit", "auto_outer_forbidden", "all_forbidden")
VALID_PROP_ALIGNS = ("base_on_surface", "top_below_surface", "raw_origin")

# Explicit component enums (ZERO implicit "auto"!)
VALID_CAMERA_COMPONENT_TYPES = ("none", "draggable", "scripted_move")
VALID_CAMERA_VIEW_MODES = ("auto", "default", "max", "medium", "ultimate", "up", "custom")
CAMERA_VIEW_FOV_MIN = 20.0
CAMERA_VIEW_FOV_MAX = 65.0
DEFAULT_CAMERA_VIEW_FOV = 40.0
DEFAULT_CAMERA_VIEW_POS: tuple[float, float, float] = (0.0, -5.6, -8.92)
HIGHLAND_HEIGHT_MIN = 0.05
HIGHLAND_HEIGHT_MAX = 1.50
DEFAULT_HIGHLAND_HEIGHT = 0.40
DEFAULT_EMISSION_COLOR_HEX = "#0A5000"
VALID_VISION_MODES = ("none", "night", "pollute", "fog", "sight", "night+pollute")
VALID_HIGHLIGHT_CAMERA_MODES = VALID_VISION_MODES

VALID_FUNCTIONAL_STYLE_MODES = ("auto", "decal", "mesh3d")
VALID_SPINE_INTERSECT_MODES = ("water", "clip")
VALID_SPINE_INTERSECT_SCOPES = ("global", "tiles")
VALID_SURFACE_SLOTS = (
    "highland_top",
    "highland_forbidden",
    "highland_cliff",
    "lowland_road",
    "lowland_floor",
    "outer_skirt",
    "pit",
)

# LevelDirector locked schema enums
VALID_DIRECTOR_EVENTS = (
    "battle_start",
    "time",
    "periodic",
    "wave_start",
    "wave_clear",
    "unit_hp_below",
    "unit_phase_change",
    "unit_dead",
    "var_changed",
    "custom_event",
)
VALID_DIRECTOR_OPS = ("eq", "ne", "gt", "gte", "lt", "lte")
VALID_DIRECTOR_ACTIONS = (
    "tile.set_state",
    "tile.set_tile_type",
    "visual_layer.set_active",
    "camera.move",
    "camera.shake",
    "units.clear",
    "waves.trigger_branch",
    "waves.skip_wave",
    "routes.redirect",
    "predefined.activate",
    "predefined.withdraw",
    "audio.play_bgm",
    "audio.play_se",
    "lighting.set",
    "var.set",
    "event.emit",
)
VALID_TRANSITION_TYPES = ("instant", "dissolve")
VALID_OCCUPANT_MODES = ("keep", "force_withdraw", "kill")
VALID_UNIT_CLEAR_CHAR_MODES = ("none", "force_withdraw", "kill")
VALID_UNIT_CLEAR_ENEMY_MODES = ("none", "kill")
VALID_ENEMY_LEVEL_TYPES = ("NORMAL", "ELITE", "BOSS")
VALID_BUILDABLE_STRS = ("NONE", "MELEE", "RANGED", "ALL")
VALID_HEIGHT_STRS = ("LOWLAND", "HIGHLAND")

# Legacy top-level lighting fields replaced by the canonical v2 `"lighting"` block.
LEGACY_LIGHTING_KEYS = (
    "realtime_lights_shader_bundle",
    "realtime_area_scale",
    "realtime_point_scale",
    "realtime_dir_scale",
    "realtime_spec_scale",
    "realtime_tonemap_knee",
    "local_lights",
    "lighting_mode",
    "key_light",
    "fill_light",
    "rim_light",
)

_LEGACY_ATMOSPHERE_LIGHTING_KEYS = (
    "ambient_sky",
    "ambient_equator",
    "ambient_ground",
    "fog_enabled",
    "fog_color",
    "fog_density",
)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _clean_float(value: float, digits: int = 6) -> float:
    f = float(value)
    if not math.isfinite(f):
        return f
    r = round(f, digits)
    return 0.0 if r == 0.0 else r


def default_components() -> dict[str, Any]:
    """Return a fresh explicit-opt-in ``components`` block (nothing mounted by default)."""
    return {
        "camera": {"type": "none"},
        "vision": {"mode": "none"},
    }


def normalize_camera_component(
    cam_type: str = "none",
    *,
    view_level: int = 2,
    start_grid: Sequence[int | float] | Mapping[str, int | float] | None = None,
    origin_offset: Sequence[float] = (0.0, 0.0, 0.0),
    move_time: float = 2.5,
    view_mode: str | None = None,
    view_pos: Sequence[float] | None = None,
    fov: float | None = None,
) -> dict[str, Any]:
    """Build and validate a canonical ``components.camera`` entry."""
    norm = str(cam_type or "none").strip().lower()
    if norm not in VALID_CAMERA_COMPONENT_TYPES:
        raise ValueError(
            f"Invalid camera component type {cam_type!r}; expected one of {VALID_CAMERA_COMPONENT_TYPES}"
        )

    vm = str(view_mode or "auto").strip().lower()
    if vm not in VALID_CAMERA_VIEW_MODES:
        raise ValueError(
            f"Invalid camera view_mode {view_mode!r}; expected one of {VALID_CAMERA_VIEW_MODES}"
        )

    def _attach_framing(out_obj: dict[str, Any]) -> dict[str, Any]:
        if vm != "auto":
            out_obj["view_mode"] = vm
        if vm == "custom":
            raw_vp = DEFAULT_CAMERA_VIEW_POS if view_pos is None else view_pos
            vp_list = list(raw_vp)
            if len(vp_list) != 3 or not all(_is_num(x) and math.isfinite(float(x)) for x in vp_list):
                raise ValueError(f"view_pos must have 3 finite numbers [x, y, z], got {view_pos!r}")
            out_obj["view_pos"] = [
                _clean_float(float(vp_list[0]), 4),
                _clean_float(float(vp_list[1]), 4),
                _clean_float(float(vp_list[2]), 4),
            ]
        if fov is not None:
            if not _is_num(fov) or not math.isfinite(float(fov)):
                raise ValueError(f"fov must be a finite number in [{CAMERA_VIEW_FOV_MIN}, {CAMERA_VIEW_FOV_MAX}], got {fov!r}")
            clamped_fov = max(CAMERA_VIEW_FOV_MIN, min(CAMERA_VIEW_FOV_MAX, float(fov)))
            if vm == "custom" or abs(clamped_fov - DEFAULT_CAMERA_VIEW_FOV) > 1e-4:
                out_obj["fov"] = _clean_float(clamped_fov, 4)
        return out_obj

    if norm == "none":
        return _attach_framing({"type": "none"})

    if norm == "draggable":
        vl = int(view_level)
        if not (0 <= vl <= 4):
            raise ValueError(f"draggable camera view_level must be in 0..4, got {view_level!r}")
        out: dict[str, Any] = {
            "type": "draggable",
            "view_level": vl,
        }
        if start_grid is not None:
            if isinstance(start_grid, Mapping):
                if "row" not in start_grid or "col" not in start_grid:
                    raise ValueError(f"start_grid mapping must contain 'row' and 'col': {start_grid!r}")
                sr, sc = start_grid["row"], start_grid["col"]
            else:
                seq = list(start_grid)
                if len(seq) != 2:
                    raise ValueError(f"start_grid must be a 2-element [row, col] pair, got {start_grid!r}")
                sr, sc = seq[0], seq[1]
            r_val = int(round(float(sr))) if abs(float(sr) - round(float(sr))) < 1e-6 else _clean_float(float(sr), 4)
            c_val = int(round(float(sc))) if abs(float(sc) - round(float(sc))) < 1e-6 else _clean_float(float(sc), 4)
            out["start_grid"] = [r_val, c_val]
        return _attach_framing(out)

    # scripted_move
    off = list(origin_offset)
    if len(off) != 3:
        raise ValueError(f"origin_offset must have 3 elements [x, y, z], got {origin_offset!r}")
    mt = float(move_time)
    if not math.isfinite(mt) or mt < 0.0:
        raise ValueError(f"move_time must be finite and >= 0, got {move_time!r}")
    return _attach_framing(
        {
            "type": "scripted_move",
            "origin_offset": [_clean_float(off[0], 4), _clean_float(off[1], 4), _clean_float(off[2], 4)],
            "move_time": _clean_float(mt, 4),
        }
    )


def normalize_vision_component(mode: str = "none") -> dict[str, str]:
    """Build and validate an explicit ``components.vision`` entry (rejects ``"auto"``)."""
    norm = str(mode or "none").strip().lower()
    if norm == "auto":
        raise ValueError(
            "Implicit vision mode 'auto' is not allowed; mount an explicit mode: "
            f"{VALID_VISION_MODES}"
        )
    if norm not in VALID_VISION_MODES:
        raise ValueError(
            f"Invalid vision mode {mode!r}; expected one of {VALID_VISION_MODES}"
        )
    return {"mode": norm}


def merge_explicit_vision_modes(current_mode: str, added_mode: str) -> str:
    """Explicitly compose two non-auto vision modes (e.g. ``night`` + ``pollute`` -> ``night+pollute``)."""
    cur = str(current_mode or "none").strip().lower()
    add = str(added_mode or "none").strip().lower()
    if cur == "auto" or add == "auto":
        raise ValueError("Implicit vision mode 'auto' cannot be composed; use explicit modes")
    if cur not in VALID_VISION_MODES:
        raise ValueError(f"Invalid vision mode {current_mode!r}")
    if add not in VALID_VISION_MODES:
        raise ValueError(f"Invalid vision mode {added_mode!r}")
    if cur == "none":
        return add
    if add == "none" or cur == add:
        return cur
    pair = {cur, add}
    if pair <= {"night", "pollute", "night+pollute"}:
        return "night+pollute"
    return add


def _norm_rect(rect: Sequence[int], label: str) -> list[int]:
    seq = list(rect)
    if len(seq) != 4:
        raise ValueError(f"{label} rect must have 4 ints [r0, c0, r1, c1], got {rect!r}")
    r0, c0, r1, c1 = int(seq[0]), int(seq[1]), int(seq[2]), int(seq[3])
    return [min(r0, r1), min(c0, c1), max(r0, r1), max(c0, c1)]


def _norm_tile_rc(coord: Sequence[int] | Mapping[str, int], label: str) -> list[int]:
    if isinstance(coord, Mapping):
        if "row" not in coord or "col" not in coord:
            raise ValueError(f"{label} tile mapping must have 'row' and 'col': {coord!r}")
        return [int(coord["row"]), int(coord["col"])]
    seq = list(coord)
    if len(seq) != 2:
        raise ValueError(f"{label} tile must be a 2-element [row, col] pair, got {coord!r}")
    return [int(seq[0]), int(seq[1])]


def normalize_region_spec(
    *,
    rects: Sequence[Sequence[int]] | None = None,
    tiles: Sequence[Sequence[int] | Mapping[str, int]] | None = None,
    tags: Sequence[str] | None = None,
    exclude_rects: Sequence[Sequence[int]] | None = None,
    exclude_tiles: Sequence[Sequence[int] | Mapping[str, int]] | None = None,
) -> dict[str, Any]:
    """Normalize a ``RegionSpec`` dictionary matching the locked JSON contract."""
    return {
        "rects": [_norm_rect(r, "rects") for r in (rects or [])],
        "tiles": [_norm_tile_rc(t, "tiles") for t in (tiles or [])],
        "tags": [str(t).strip() for t in (tags or []) if str(t or "").strip()],
        "exclude_rects": [_norm_rect(r, "exclude_rects") for r in (exclude_rects or [])],
        "exclude_tiles": [_norm_tile_rc(t, "exclude_tiles") for t in (exclude_tiles or [])],
    }


def normalize_visual_layer_spec(
    name: str,
    *,
    initial_visible: bool = True,
    props: Sequence[Mapping[str, Any]] | None = None,
    tile_overrides: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Normalize a ``VisualLayerSpec`` dictionary."""
    lname = str(name or "").strip()
    if not lname:
        raise ValueError("visual layer name cannot be empty")
    return {
        "name": lname,
        "initial_visible": bool(initial_visible),
        "props": [copy.deepcopy(dict(p)) for p in (props or [])],
        "tile_overrides": [copy.deepcopy(dict(o)) for o in (tile_overrides or [])],
    }


def normalize_enemy_level_mask(raw: Any, label: str = "enemy_level_mask") -> list[str]:
    """Normalize optional ``enemy_level_mask`` (str or sequence of NORMAL/ELITE/BOSS) into canonical list[str]."""
    tokens: list[str] = []
    if isinstance(raw, str):
        for part in raw.replace(",", "|").split("|"):
            tok = part.strip().upper()
            if tok:
                tokens.append(tok)
    elif isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        for item in raw:
            if isinstance(item, int) and not isinstance(item, bool):
                if item == 0:
                    tokens.append("NORMAL")
                elif item == 1:
                    tokens.append("ELITE")
                elif item == 2:
                    tokens.append("BOSS")
                else:
                    raise ValueError(
                        f"{label}: invalid enemy level int {item!r}; expected 0..2 or {VALID_ENEMY_LEVEL_TYPES}"
                    )
            else:
                tok = str(item or "").strip().upper()
                if tok:
                    tokens.append(tok)
    else:
        raise ValueError(
            f"{label}: expected string or list of {VALID_ENEMY_LEVEL_TYPES}, got {type(raw).__name__}"
        )

    out: list[str] = []
    for tok in tokens:
        if tok == "ALL":
            for lv in VALID_ENEMY_LEVEL_TYPES:
                if lv not in out:
                    out.append(lv)
        elif tok in VALID_ENEMY_LEVEL_TYPES:
            if tok not in out:
                out.append(tok)
        else:
            raise ValueError(
                f"{label}: invalid enemy level {tok!r}; expected one of {VALID_ENEMY_LEVEL_TYPES}"
            )
    return out


def normalize_director_rule(
    rule_id: str,
    *,
    on: Mapping[str, Any],
    do: Sequence[Mapping[str, Any]],
    conditions: Sequence[Mapping[str, Any]] | None = None,
    once: bool = True,
) -> dict[str, Any]:
    """Build and validate a single ``director`` rule entry."""
    rid = str(rule_id or "").strip()
    if not rid:
        raise ValueError("director rule id cannot be empty")
    if not isinstance(on, Mapping):
        raise TypeError(f"director rule {rid!r}: 'on' must be a mapping")
    ev = str(on.get("event") or "").strip()
    if ev not in VALID_DIRECTOR_EVENTS:
        raise ValueError(
            f"director rule {rid!r}: invalid on.event {ev!r}; expected one of {VALID_DIRECTOR_EVENTS}"
        )
    if not isinstance(do, Sequence) or isinstance(do, (str, bytes)) or len(do) == 0:
        raise ValueError(f"director rule {rid!r}: 'do' must be a non-empty list of actions")
    norm_do: list[dict[str, Any]] = []
    for idx, act in enumerate(do):
        if not isinstance(act, Mapping):
            raise TypeError(f"director rule {rid!r}: do[{idx}] must be a mapping")
        aname = str(act.get("action") or "").strip()
        if aname not in VALID_DIRECTOR_ACTIONS:
            raise ValueError(
                f"director rule {rid!r}: do[{idx}].action invalid ({aname!r}); "
                f"expected one of {VALID_DIRECTOR_ACTIONS}"
            )
        ad = copy.deepcopy(dict(act))
        ad["action"] = aname
        if "delay" in ad and ad["delay"] is not None:
            ad["delay"] = _clean_float(float(ad["delay"]), 4)
        if aname == "units.clear":
            if ad.get("enemy_level_mask") is not None:
                ad["enemy_level_mask"] = normalize_enemy_level_mask(
                    ad["enemy_level_mask"],
                    label=f"director rule {rid!r}: do[{idx}].enemy_level_mask",
                )
            en_cfg = ad.get("enemies")
            if isinstance(en_cfg, Mapping) and en_cfg.get("enemy_level_mask") is not None:
                en_copy = dict(en_cfg)
                en_copy["enemy_level_mask"] = normalize_enemy_level_mask(
                    en_cfg["enemy_level_mask"],
                    label=f"director rule {rid!r}: do[{idx}].enemies.enemy_level_mask",
                )
                ad["enemies"] = en_copy
        norm_do.append(ad)

    norm_if: list[dict[str, Any]] = []
    for idx, cond in enumerate(conditions or []):
        if not isinstance(cond, Mapping):
            raise TypeError(f"director rule {rid!r}: conditions[{idx}] must be a mapping")
        vkey = str(cond.get("var") or "").strip()
        op = str(cond.get("op") or "eq").strip().lower()
        if not vkey:
            raise ValueError(f"director rule {rid!r}: conditions[{idx}].var cannot be empty")
        if op not in VALID_DIRECTOR_OPS:
            raise ValueError(
                f"director rule {rid!r}: conditions[{idx}].op invalid ({op!r}); "
                f"expected one of {VALID_DIRECTOR_OPS}"
            )
        norm_if.append({"var": vkey, "op": op, "value": copy.deepcopy(cond.get("value"))})

    entry: dict[str, Any] = {
        "id": rid,
        "once": bool(once),
        "on": copy.deepcopy(dict(on)),
        "do": norm_do,
    }
    entry["on"]["event"] = ev
    if norm_if:
        entry["if"] = norm_if
    return entry


# ---------------------------------------------------------------------------
# Schema Validators (invoked by CustomMapBuilder.validate)
# ---------------------------------------------------------------------------
def _validate_region_obj(obj: Any, pfx: str, warnings: list[str]) -> None:
    if not isinstance(obj, Mapping):
        warnings.append(f"{pfx}: expected region object")
        return
    for rk in ("rects", "exclude_rects"):
        val = obj.get(rk)
        if val is None:
            continue
        if not isinstance(val, list):
            warnings.append(f"{pfx}.{rk}: expected list of [r0, c0, r1, c1]")
            continue
        for i, rect in enumerate(val):
            if (
                not isinstance(rect, list)
                or len(rect) != 4
                or not all(isinstance(x, int) and not isinstance(x, bool) for x in rect)
            ):
                warnings.append(f"{pfx}.{rk}[{i}]: expected 4-int [r0, c0, r1, c1]")
    for tk in ("tiles", "exclude_tiles"):
        val = obj.get(tk)
        if val is None:
            continue
        if not isinstance(val, list):
            warnings.append(f"{pfx}.{tk}: expected list of [row, col]")
            continue
        for i, pt in enumerate(val):
            if (
                not isinstance(pt, list)
                or len(pt) != 2
                or not all(isinstance(x, int) and not isinstance(x, bool) for x in pt)
            ):
                warnings.append(f"{pfx}.{tk}[{i}]: expected 2-int [row, col]")
    tags = obj.get("tags")
    if tags is not None:
        if not isinstance(tags, list) or not all(isinstance(x, str) and x.strip() for x in tags):
            warnings.append(f"{pfx}.tags: expected list of non-empty strings")


def validate_components(cfg: Mapping[str, Any], warnings: list[str]) -> None:
    comps = cfg.get("components")
    if comps is None:
        return
    if not isinstance(comps, Mapping):
        warnings.append("components: expected object")
        return

    cam = comps.get("camera")
    if cam is not None:
        if not isinstance(cam, Mapping):
            warnings.append("components.camera: expected object")
        else:
            ctype = str(cam.get("type", "none")).strip().lower()
            if ctype not in VALID_CAMERA_COMPONENT_TYPES:
                warnings.append(
                    f"components.camera.type: invalid value {cam.get('type')!r} "
                    f"(expected one of {VALID_CAMERA_COMPONENT_TYPES})"
                )
            if "view_level" in cam and cam["view_level"] is not None:
                vl = cam["view_level"]
                if not isinstance(vl, int) or isinstance(vl, bool) or not (0 <= vl <= 4):
                    warnings.append(f"components.camera.view_level: expected int in 0..4, got {vl!r}")
            if "start_grid" in cam and cam["start_grid"] is not None:
                sg = cam["start_grid"]
                if not isinstance(sg, list) or len(sg) != 2 or not all(_is_num(x) for x in sg):
                    warnings.append("components.camera.start_grid: expected 2-element [row, col] array")
            if "origin_offset" in cam and cam["origin_offset"] is not None:
                oo = cam["origin_offset"]
                if not isinstance(oo, list) or len(oo) != 3 or not all(_is_num(x) for x in oo):
                    warnings.append("components.camera.origin_offset: expected 3-element [x, y, z] array")
            if "move_time" in cam and cam["move_time"] is not None:
                mt = cam["move_time"]
                if not _is_num(mt) or float(mt) < 0.0:
                    warnings.append(f"components.camera.move_time: expected non-negative number, got {mt!r}")
            if "view_mode" in cam and cam["view_mode"] is not None:
                vm = str(cam["view_mode"]).strip().lower()
                if vm not in VALID_CAMERA_VIEW_MODES:
                    warnings.append(
                        f"components.camera.view_mode: invalid value {cam.get('view_mode')!r} "
                        f"(expected one of {VALID_CAMERA_VIEW_MODES})"
                    )
            if "view_pos" in cam and cam["view_pos"] is not None:
                vp = cam["view_pos"]
                if not isinstance(vp, list) or len(vp) != 3 or not all(_is_num(x) and math.isfinite(float(x)) for x in vp):
                    warnings.append("components.camera.view_pos: expected 3-element finite [x, y, z] array")
            if "fov" in cam and cam["fov"] is not None:
                fv = cam["fov"]
                if not _is_num(fv) or not math.isfinite(float(fv)) or not (CAMERA_VIEW_FOV_MIN <= float(fv) <= CAMERA_VIEW_FOV_MAX):
                    warnings.append(
                        f"components.camera.fov: expected finite number in [{CAMERA_VIEW_FOV_MIN}, {CAMERA_VIEW_FOV_MAX}], got {fv!r}"
                    )

    vis = comps.get("vision")
    if vis is not None:
        if not isinstance(vis, Mapping):
            warnings.append("components.vision: expected object")
        else:
            vmode = str(vis.get("mode", "none")).strip().lower()
            if vmode == "auto":
                warnings.append(
                    "components.vision.mode: implicit 'auto' is disallowed; "
                    f"specify an explicit mode from {VALID_VISION_MODES}"
                )
            elif vmode not in VALID_VISION_MODES:
                warnings.append(
                    f"components.vision.mode: invalid value {vis.get('mode')!r} "
                    f"(expected one of {VALID_VISION_MODES})"
                )


def validate_regions(cfg: Mapping[str, Any], warnings: list[str]) -> set[str]:
    known: set[str] = set()
    regions = cfg.get("regions")
    if regions is None:
        return known
    if not isinstance(regions, Mapping):
        warnings.append("regions: expected object mapping region_name -> RegionSpec")
        return known
    for rname, rspec in regions.items():
        if not str(rname).strip():
            warnings.append("regions: region name cannot be empty")
            continue
        known.add(str(rname))
        _validate_region_obj(rspec, f"regions.{rname}", warnings)
    return known


def validate_visual_layers(cfg: Mapping[str, Any], warnings: list[str]) -> set[str]:
    known: set[str] = set()
    layers = cfg.get("visual_layers")
    if layers is None:
        return known
    if not isinstance(layers, list):
        warnings.append("visual_layers: expected list")
        return known
    for idx, layer in enumerate(layers):
        pfx = f"visual_layers[{idx}]"
        if not isinstance(layer, Mapping):
            warnings.append(f"{pfx}: expected object")
            continue
        lname = str(layer.get("name") or "").strip()
        if not lname:
            warnings.append(f"{pfx}.name: cannot be empty")
        elif lname in known:
            warnings.append(f"{pfx}.name: duplicate visual layer {lname!r}")
        else:
            known.add(lname)
        if "initial_visible" in layer and not isinstance(layer["initial_visible"], bool):
            warnings.append(f"{pfx}.initial_visible: expected bool")
        props = layer.get("props")
        if props is not None:
            if not isinstance(props, list):
                warnings.append(f"{pfx}.props: expected list")
            else:
                for pi, prop in enumerate(props):
                    ppfx = f"{pfx}.props[{pi}]"
                    if not isinstance(prop, Mapping):
                        warnings.append(f"{ppfx}: expected object")
                        continue
                    if not prop.get("mesh_path") and not prop.get("bundle_path"):
                        warnings.append(f"{ppfx}: missing both mesh_path and bundle_path")
                    align = prop.get("align")
                    if align is not None and align not in VALID_PROP_ALIGNS:
                        warnings.append(
                            f"{ppfx}.align: invalid value {align!r} (expected one of {VALID_PROP_ALIGNS})"
                        )
        tovs = layer.get("tile_overrides")
        if tovs is not None and not isinstance(tovs, list):
            warnings.append(f"{pfx}.tile_overrides: expected list")
    return known


def validate_vars(cfg: Mapping[str, Any], warnings: list[str]) -> None:
    v = cfg.get("vars")
    if v is None:
        return
    if not isinstance(v, Mapping):
        warnings.append("vars: expected object")
        return
    for k, val in v.items():
        if not str(k).strip():
            warnings.append("vars: variable name cannot be empty")
        if val is not None and not isinstance(val, (bool, int, float, str)):
            warnings.append(f"vars.{k}: expected primitive (int/float/bool/str), got {type(val).__name__}")


def validate_director(
    cfg: Mapping[str, Any],
    warnings: list[str],
    known_regions: set[str],
    known_layers: set[str],
) -> None:
    rules = cfg.get("director")
    if rules is None:
        return
    if not isinstance(rules, list):
        warnings.append("director: expected list of rules")
        return

    seen_ids: set[str] = set()
    for ri, rule in enumerate(rules):
        pfx = f"director[{ri}]"
        if not isinstance(rule, Mapping):
            warnings.append(f"{pfx}: expected object")
            continue
        rid = str(rule.get("id") or "").strip()
        if not rid:
            warnings.append(f"{pfx}.id: cannot be empty")
        elif rid in seen_ids:
            warnings.append(f"{pfx}.id: duplicate rule id {rid!r}")
        else:
            seen_ids.add(rid)

        if "once" in rule and not isinstance(rule["once"], bool):
            warnings.append(f"{pfx}.once: expected bool")

        on = rule.get("on")
        if not isinstance(on, Mapping):
            warnings.append(f"{pfx}.on: expected trigger object")
        else:
            ev = str(on.get("event") or "").strip()
            if ev not in VALID_DIRECTOR_EVENTS:
                warnings.append(
                    f"{pfx}.on.event: invalid event {ev!r} (expected one of {VALID_DIRECTOR_EVENTS})"
                )

        conds = rule.get("if")
        if conds is not None:
            if not isinstance(conds, list):
                warnings.append(f"{pfx}.if: expected list")
            else:
                for ci, cond in enumerate(conds):
                    cpfx = f"{pfx}.if[{ci}]"
                    if not isinstance(cond, Mapping):
                        warnings.append(f"{cpfx}: expected object")
                        continue
                    if not str(cond.get("var") or "").strip():
                        warnings.append(f"{cpfx}.var: cannot be empty")
                    op = str(cond.get("op") or "").strip().lower()
                    if op not in VALID_DIRECTOR_OPS:
                        warnings.append(
                            f"{cpfx}.op: invalid operator {op!r} (expected one of {VALID_DIRECTOR_OPS})"
                        )

        actions = rule.get("do")
        if not isinstance(actions, list) or len(actions) == 0:
            warnings.append(f"{pfx}.do: expected non-empty list of actions")
            continue

        for ai, act in enumerate(actions):
            apfx = f"{pfx}.do[{ai}]"
            if not isinstance(act, Mapping):
                warnings.append(f"{apfx}: expected object")
                continue
            aname = str(act.get("action") or "").strip()
            if aname not in VALID_DIRECTOR_ACTIONS:
                warnings.append(
                    f"{apfx}.action: invalid action {aname!r} (expected one of {VALID_DIRECTOR_ACTIONS})"
                )
                continue
            if "delay" in act and act["delay"] is not None:
                if not _is_num(act["delay"]) or float(act["delay"]) < 0.0:
                    warnings.append(f"{apfx}.delay: expected non-negative number")

            def _check_region_ref(reg_val: Any, *, required: bool) -> None:
                if reg_val is None:
                    if required:
                        warnings.append(f"{apfx}.region: required")
                    return
                if isinstance(reg_val, str):
                    if not reg_val.strip():
                        warnings.append(f"{apfx}.region: cannot be empty string")
                    elif reg_val not in known_regions:
                        warnings.append(f"{apfx}.region: unknown region {reg_val!r} (not declared in regions)")
                elif isinstance(reg_val, Mapping):
                    _validate_region_obj(reg_val, f"{apfx}.region", warnings)
                else:
                    warnings.append(f"{apfx}.region: expected region name string or inline region object")

            def _check_transition(tr_val: Any) -> None:
                if tr_val is None:
                    return
                if not isinstance(tr_val, Mapping):
                    warnings.append(f"{apfx}.transition: expected object")
                    return
                tt = str(tr_val.get("type", "instant")).strip().lower()
                if tt not in VALID_TRANSITION_TYPES:
                    warnings.append(
                        f"{apfx}.transition.type: invalid value {tt!r} (expected one of {VALID_TRANSITION_TYPES})"
                    )
                if "duration" in tr_val and tr_val["duration"] is not None:
                    if not _is_num(tr_val["duration"]) or float(tr_val["duration"]) < 0.0:
                        warnings.append(f"{apfx}.transition.duration: expected non-negative number")

            def _check_occupants(occ_val: Any) -> None:
                if occ_val is None:
                    return
                if not isinstance(occ_val, Mapping):
                    warnings.append(f"{apfx}.occupants: expected object")
                    return
                om = str(occ_val.get("mode", "keep")).strip().lower()
                if om not in VALID_OCCUPANT_MODES:
                    warnings.append(
                        f"{apfx}.occupants.mode: invalid value {om!r} (expected one of {VALID_OCCUPANT_MODES})"
                    )

            if aname == "tile.set_state":
                _check_region_ref(act.get("region"), required=True)
                _check_transition(act.get("transition"))
                _check_occupants(act.get("occupants"))
                if act.get("buildable") is not None and str(act["buildable"]).upper() not in VALID_BUILDABLE_STRS:
                    warnings.append(f"{apfx}.buildable: invalid value {act['buildable']!r}")
            elif aname == "tile.set_tile_type":
                _check_region_ref(act.get("region"), required=True)
                _check_transition(act.get("transition"))
                _check_occupants(act.get("occupants"))
                if not str(act.get("tile_key") or "").strip():
                    warnings.append(f"{apfx}.tile_key: required non-empty tile key")
                if act.get("height_type") is not None and str(act["height_type"]).upper() not in VALID_HEIGHT_STRS:
                    warnings.append(f"{apfx}.height_type: invalid value {act['height_type']!r}")
                if act.get("buildable") is not None and str(act["buildable"]).upper() not in VALID_BUILDABLE_STRS:
                    warnings.append(f"{apfx}.buildable: invalid value {act['buildable']!r}")
            elif aname == "visual_layer.set_active":
                lname = str(act.get("layer") or "").strip()
                if not lname:
                    warnings.append(f"{apfx}.layer: required")
                elif lname not in known_layers:
                    warnings.append(f"{apfx}.layer: unknown visual layer {lname!r} (not declared in visual_layers)")
                _check_transition(act.get("transition"))
            elif aname == "camera.move":
                off = act.get("offset")
                tg = act.get("target_grid")
                if off is None and tg is None:
                    warnings.append(f"{apfx}: camera.move requires 'offset' or 'target_grid'")
                if off is not None and (not isinstance(off, list) or len(off) != 3 or not all(_is_num(x) for x in off)):
                    warnings.append(f"{apfx}.offset: expected 3-element numeric array")
                if tg is not None and (not isinstance(tg, list) or len(tg) != 2 or not all(_is_num(x) for x in tg)):
                    warnings.append(f"{apfx}.target_grid: expected 2-element [row, col] array")
            elif aname == "units.clear":
                _check_region_ref(act.get("region"), required=False)
                ch = act.get("characters")
                if isinstance(ch, Mapping) and ch.get("mode") is not None:
                    if str(ch["mode"]).lower() not in VALID_UNIT_CLEAR_CHAR_MODES:
                        warnings.append(f"{apfx}.characters.mode: invalid value {ch['mode']!r}")
                en = act.get("enemies")
                if isinstance(en, Mapping):
                    if en.get("mode") is not None:
                        if str(en["mode"]).lower() not in VALID_UNIT_CLEAR_ENEMY_MODES:
                            warnings.append(f"{apfx}.enemies.mode: invalid value {en['mode']!r}")
                    if en.get("enemy_level_mask") is not None:
                        try:
                            normalize_enemy_level_mask(en["enemy_level_mask"], label=f"{apfx}.enemies.enemy_level_mask")
                        except ValueError as exc:
                            warnings.append(str(exc))
                if act.get("enemy_level_mask") is not None:
                    try:
                        normalize_enemy_level_mask(act["enemy_level_mask"], label=f"{apfx}.enemy_level_mask")
                    except ValueError as exc:
                        warnings.append(str(exc))
            elif aname == "waves.trigger_branch":
                if not str(act.get("branch") or "").strip():
                    warnings.append(f"{apfx}.branch: required")
            elif aname in ("predefined.activate", "predefined.withdraw"):
                if not str(act.get("alias") or "").strip():
                    warnings.append(f"{apfx}.alias: required")
            elif aname == "audio.play_bgm":
                if not str(act.get("bgm") or "").strip():
                    warnings.append(f"{apfx}.bgm: required")
            elif aname == "audio.play_se":
                if not str(act.get("signal") or "").strip():
                    warnings.append(f"{apfx}.signal: required")
            elif aname == "var.set":
                if not str(act.get("key") or "").strip():
                    warnings.append(f"{apfx}.key: required")
            elif aname == "event.emit":
                if not str(act.get("name") or "").strip():
                    warnings.append(f"{apfx}.name: required")


def _is_valid_hex_color(s: str) -> bool:
    raw = s.strip()
    if raw.startswith("#"):
        raw = raw[1:]
    if len(raw) not in (6, 8):
        return False
    return all(ch in "0123456789abcdefABCDEF" for ch in raw)


def normalize_hex_or_rgb_color(raw: Any, label: str = "color") -> str | list[float]:
    """Validate and normalize a ``#RRGGBB`` hex color string or 3-float ``[r, g, b]`` in ``[0, 1]``."""
    if isinstance(raw, str):
        s = raw.strip()
        if not _is_valid_hex_color(s):
            raise ValueError(f"{label}: invalid hex color {raw!r} (expected '#RRGGBB' or '#RRGGBBAA')")
        body = s[1:] if s.startswith("#") else s
        return "#" + body[:6].upper()
    if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)) and len(raw) in (3, 4):
        if not all(_is_num(x) for x in raw[:3]):
            raise ValueError(f"{label}: expected numeric [r, g, b] array")
        return [_clean_float(max(0.0, min(1.0, float(x))), 4) for x in raw[:3]]
    raise ValueError(f"{label}: expected '#RRGGBB' string or [r, g, b] float list, got {type(raw).__name__}")


def validate_theme_scene_fields(cfg: Mapping[str, Any], warnings: list[str]) -> None:
    """Validate Zero-Shell theme-driven scene fields on a custom map config."""
    if "highland_height" in cfg and cfg["highland_height"] is not None:
        hh = cfg["highland_height"]
        if not _is_num(hh):
            warnings.append(f"highland_height: expected number, got {type(hh).__name__}")
        elif math.isfinite(float(hh)) and not (HIGHLAND_HEIGHT_MIN <= float(hh) <= HIGHLAND_HEIGHT_MAX):
            warnings.append(
                f"highland_height: value {hh} outside clamp range [{HIGHLAND_HEIGHT_MIN}, {HIGHLAND_HEIGHT_MAX}]"
            )

    for ck in ("emission_color", "highland_emission_color", "camera_background_color"):
        val = cfg.get(ck)
        if val is None:
            continue
        try:
            normalize_hex_or_rgb_color(val, label=ck)
        except ValueError as exc:
            warnings.append(str(exc))

    if "camera_effect" in cfg and cfg["camera_effect"] is not None:
        if not isinstance(cfg["camera_effect"], str):
            warnings.append(f"camera_effect: expected string, got {type(cfg['camera_effect']).__name__}")

    if "map_effects" in cfg and cfg["map_effects"] is not None:
        me = cfg["map_effects"]
        if not isinstance(me, list) or not all(isinstance(x, str) for x in me):
            warnings.append("map_effects: expected list of strings")


__all__ = [
    "DEFAULT_EMISSION_COLOR_HEX",
    "DEFAULT_HIGHLAND_HEIGHT",
    "HIGHLAND_HEIGHT_MAX",
    "HIGHLAND_HEIGHT_MIN",
    "LEGACY_LIGHTING_KEYS",
    "LIGHT_TYPE_AREA",
    "LIGHT_TYPE_POINT",
    "LIGHT_TYPE_SPOT",
    "MAX_LOCAL_LIGHTS",
    "VALID_BUILDABLE_STRS",
    "VALID_CAMERA_COMPONENT_TYPES",
    "VALID_CAMERA_VIEW_MODES",
    "VALID_DIRECTOR_ACTIONS",
    "VALID_DIRECTOR_EVENTS",
    "VALID_DIRECTOR_OPS",
    "VALID_ENEMY_LEVEL_TYPES",
    "VALID_FUNCTIONAL_STYLE_MODES",
    "VALID_HEIGHT_STRS",
    "VALID_HIGHLIGHT_CAMERA_MODES",
    "VALID_LIGHT_TYPES",
    "VALID_OCCUPANT_MODES",
    "VALID_PROP_ALIGNS",
    "VALID_RENDERERS",
    "VALID_SPINE_INTERSECT_MODES",
    "VALID_SPINE_INTERSECT_SCOPES",
    "VALID_SURFACE_SLOTS",
    "VALID_TRANSITION_TYPES",
    "VALID_UNIT_CLEAR_CHAR_MODES",
    "VALID_UNIT_CLEAR_ENEMY_MODES",
    "VALID_VISION_MODES",
    "VALID_VOID_POLICIES",
    "_LEGACY_ATMOSPHERE_LIGHTING_KEYS",
    "_clean_float",
    "_is_num",
    "default_components",
    "extract_custom_map_planner_deps",
    "merge_explicit_vision_modes",
    "normalize_camera_component",
    "normalize_director_rule",
    "normalize_enemy_level_mask",
    "normalize_hex_or_rgb_color",
    "normalize_region_spec",
    "normalize_vision_component",
    "normalize_visual_layer_spec",
    "validate_components",
    "validate_director",
    "validate_regions",
    "validate_theme_scene_fields",
    "validate_vars",
    "validate_visual_layers",
]
