#!/usr/bin/env python3
"""Explicit, declarative Mood Presets & Modular Per-Theme Lighting Adapters for Arknights Custom Maps.

Architectural contract (4-layer Custom Map architecture):
  - Custom Map Engine FIRST: `MOOD_PRESETS` and modular `presets/*.py` Theme Packs are
    declarative, zero-heuristic presets that custom map creators can reuse directly via
    `CustomMapBuilder.apply_mood_preset(...)` or `CustomMapBuilder.from_theme_pack(...)`.
  - Pure raw scene lights come from `light_extractor.extract_raw_scene_lights(...)`.
  - All per-theme lighting adapters are auto-discovered from
    `ark-battle/tools/theme_adapters/presets/*.py` (each exporting `ADAPTERS: dict`) so
    disjoint shards (`seed_core.py`, `shard_1.py`, `shard_2.py`, `shard_3.py`, ...) or
    user Theme Packs can be added with zero merge conflicts.
  - Outputs strictly conform to the canonical C++ v2 `lighting` JSON schema consumed by
    `ark-battle/native/custom_map/map_config.cpp` and `map_lighting.cpp`.
"""
from __future__ import annotations

import copy
import math
from typing import Any

try:
    from .official_theme_registry import (
        CANONICAL_TO_LEGACY_TAG,
        LEGACY_TAG_TO_CANONICAL,
        OFFICIAL_THEMES,
        SHADOW_PROFILES,
        get_official_theme,
        get_shadow_profile,
        has_official_theme,
        list_official_themes,
        list_shadow_profiles,
        resolve_canonical_id,
    )
    from .presets import (
        DEFAULT_REALTIME_SHADOWS,
        MAX_REALTIME_LOCAL_LIGHTS,
        ZERO_FILL_LIGHT,
        default_shadows,
        discover_preset_adapters,
        zero_fill_light,
    )
except ImportError:
    from theme_adapters.official_theme_registry import (  # type: ignore[no-redef]
        CANONICAL_TO_LEGACY_TAG,
        LEGACY_TAG_TO_CANONICAL,
        OFFICIAL_THEMES,
        SHADOW_PROFILES,
        get_official_theme,
        get_shadow_profile,
        has_official_theme,
        list_official_themes,
        list_shadow_profiles,
        resolve_canonical_id,
    )
    from theme_adapters.presets import (  # type: ignore[no-redef]
        DEFAULT_REALTIME_SHADOWS,
        MAX_REALTIME_LOCAL_LIGHTS,
        ZERO_FILL_LIGHT,
        default_shadows,
        discover_preset_adapters,
        zero_fill_light,
    )

# Backward-compatible private aliases
_ZERO_FILL_LIGHT = ZERO_FILL_LIGHT
_DEFAULT_REALTIME_SHADOWS = DEFAULT_REALTIME_SHADOWS

# ---------------------------------------------------------------------------
# 1. Eight Reusable Declarative Mood Presets (Canonical v2 `lighting` dicts)
#    All Euler angles are authored for Arknights battle space (XY ground, -Z UP,
#    directional forward.z > 0 shining downward onto the playfield).
# ---------------------------------------------------------------------------

MOOD_PRESETS: dict[str, dict[str, Any]] = {
    "daylight_crisp": {
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.00,
        "ambient": {
            "sky": [0.70, 0.77, 0.89],
            "equator": [0.56, 0.62, 0.72],
            "ground": [0.38, 0.42, 0.50],
        },
        "sun": {
            "euler_deg": [22.0, -34.0, 0.0],
            "color": [1.00, 0.97, 0.93],
            "intensity": 1.05,
            "cast_shadows": True,
            "shadow_strength": 0.42,
        },
        "fill_light": zero_fill_light(),
        "shadows": default_shadows(),
        "area_scale": 0.60,
        "point_scale": 0.90,
        "dir_scale": 0.80,
        "spec_scale": 0.28,
        "tonemap_knee": 1.20,
        "local_lights": [],
    },
    "golden_sunset": {
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.95,
        "ambient": {
            "sky": [0.56, 0.44, 0.40],
            "equator": [0.48, 0.37, 0.33],
            "ground": [0.34, 0.26, 0.23],
        },
        "sun": {
            "euler_deg": [14.0, -64.0, 0.0],
            "color": [1.00, 0.68, 0.38],
            "intensity": 1.15,
            "cast_shadows": True,
            "shadow_strength": 0.38,
        },
        "fill_light": zero_fill_light(),
        "shadows": default_shadows(),
        "area_scale": 0.55,
        "point_scale": 0.65,
        "dir_scale": 0.95,
        "spec_scale": 0.26,
        "tonemap_knee": 1.12,
        "local_lights": [],
    },
    "twilight_blue": {
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.95,
        "ambient": {
            "sky": [0.48, 0.54, 0.68],
            "equator": [0.40, 0.44, 0.56],
            "ground": [0.28, 0.31, 0.40],
        },
        "sun": {
            "euler_deg": [18.0, 22.0, 0.0],
            "color": [0.58, 0.68, 0.88],
            "intensity": 0.55,
            "cast_shadows": True,
            "shadow_strength": 0.34,
        },
        "fill_light": zero_fill_light(),
        "shadows": default_shadows(),
        "area_scale": 1.00,
        "point_scale": 0.90,
        "dir_scale": 0.95,
        "spec_scale": 0.28,
        "tonemap_knee": 1.10,
        "local_lights": [],
    },
    "lantern_courtyard": {
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.00,
        "ambient": {
            "sky": [0.58, 0.54, 0.54],
            "equator": [0.49, 0.45, 0.44],
            "ground": [0.36, 0.33, 0.32],
        },
        "sun": {
            "euler_deg": [-20.0, 32.0, 0.0],
            "color": [0.55, 0.60, 0.72],
            "intensity": 0.30,
            "cast_shadows": True,
            "shadow_strength": 0.35,
        },
        "fill_light": zero_fill_light(),
        "shadows": default_shadows(),
        "area_scale": 0.45,
        "point_scale": 1.05,
        "dir_scale": 1.00,
        "spec_scale": 0.28,
        "tonemap_knee": 1.10,
        "local_lights": [],
    },
    "neon_night": {
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.04,
        "ambient": {
            "sky": [0.56, 0.62, 0.80],
            "equator": [0.46, 0.51, 0.66],
            "ground": [0.33, 0.37, 0.48],
        },
        "sun": {
            "euler_deg": [-8.0, 12.0, 0.0],
            "color": [0.22, 0.32, 0.52],
            "intensity": 0.45,
            "cast_shadows": True,
            "shadow_strength": 0.32,
        },
        "fill_light": zero_fill_light(),
        "shadows": default_shadows(),
        "area_scale": 1.45,
        "point_scale": 1.65,
        "dir_scale": 1.00,
        "spec_scale": 0.38,
        "tonemap_knee": 1.15,
        "local_lights": [],
    },
    "arctic_snow": {
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.15,
        "ambient": {
            "sky": [0.84, 0.88, 0.98],
            "equator": [0.70, 0.74, 0.84],
            "ground": [0.52, 0.56, 0.66],
        },
        "sun": {
            "euler_deg": [28.0, -45.0, 0.0],
            "color": [0.96, 0.98, 1.00],
            "intensity": 1.25,
            "cast_shadows": True,
            "shadow_strength": 0.36,
        },
        "fill_light": zero_fill_light(),
        "shadows": default_shadows(shadow_ambient=0.36),
        "area_scale": 0.75,
        "point_scale": 1.10,
        "dir_scale": 1.05,
        "spec_scale": 0.26,
        "tonemap_knee": 1.30,
        "local_lights": [],
    },
    "sci_fi_lab": {
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.12,
        "ambient": {
            "sky": [0.90, 0.93, 0.95],
            "equator": [0.76, 0.79, 0.81],
            "ground": [0.56, 0.58, 0.60],
        },
        "sun": {
            "euler_deg": [16.0, 30.0, 0.0],
            "color": [0.98, 0.95, 0.90],
            "intensity": 1.00,
            "cast_shadows": True,
            "shadow_strength": 0.36,
        },
        "fill_light": zero_fill_light(),
        "shadows": default_shadows(),
        "area_scale": 1.15,
        "point_scale": 1.00,
        "dir_scale": 1.00,
        "spec_scale": 0.34,
        "tonemap_knee": 1.28,
        "local_lights": [],
    },
    "crimson_ruin": {
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.96,
        "ambient": {
            "sky": [0.52, 0.45, 0.44],
            "equator": [0.43, 0.37, 0.36],
            "ground": [0.30, 0.26, 0.25],
        },
        "sun": {
            "euler_deg": [48.0, -46.0, 0.0],
            "color": [0.96, 0.84, 0.74],
            "intensity": 1.35,
            "cast_shadows": True,
            "shadow_strength": 0.44,
        },
        "fill_light": zero_fill_light(),
        "shadows": default_shadows(),
        "area_scale": 0.58,
        "point_scale": 0.90,
        "dir_scale": 0.88,
        "spec_scale": 0.26,
        "tonemap_knee": 1.15,
        "local_lights": [],
    },
}


# ---------------------------------------------------------------------------
# 2. Modular Auto-Discovered Per-Theme Declarative Lighting Adapters
#
#    Loaded dynamically from `ark-battle/tools/theme_adapters/presets/*.py`
#    (each exporting `ADAPTERS: dict[str, dict[str, Any]]`).
#
#    `sun_policy` controls how raw extracted directional light combines with the adapter:
#      - "override_keep_angle": preserves the exact raw scene `sun.euler_deg` (real shadow
#        direction) while using the adapter's explicit color/intensity/shadow_strength.
#      - "use_raw": uses the raw scene `sun` color/intensity/euler_deg verbatim, with the
#        adapter's explicit `shadow_strength` (falls back to adapter `sun` if scene has none).
#      - "override": uses the adapter's `sun` verbatim.
# ---------------------------------------------------------------------------

THEME_LIGHTING_ADAPTERS: dict[str, dict[str, Any]] = {}
THEME_ADAPTER_SOURCES: dict[str, str] = {}
_THEME_KEY_ALIASES: dict[str, str] = {}


def _rebuild_aliases() -> None:
    """Rebuild canonical lookup aliases (primary adapter keys & official canonical IDs)."""
    _THEME_KEY_ALIASES.clear()
    for key in THEME_LIGHTING_ADAPTERS:
        _THEME_KEY_ALIASES[key.lower()] = key
    for cid, meta in OFFICIAL_THEMES.items():
        legacy = meta["legacy_tag"]
        if legacy in THEME_LIGHTING_ADAPTERS:
            _THEME_KEY_ALIASES.setdefault(cid.lower(), legacy)
            lid = str(meta.get("level_id", "")).strip().lower()
            if lid:
                _THEME_KEY_ALIASES.setdefault(lid, legacy)
                _THEME_KEY_ALIASES.setdefault(f"level_{lid}", legacy)
            sid = str(meta.get("stage_id", "")).strip().lower()
            if sid:
                _THEME_KEY_ALIASES.setdefault(sid, legacy)
    for key, cfg in THEME_LIGHTING_ADAPTERS.items():
        sid = str(cfg.get("stage_id", "")).strip().lower()
        if sid:
            _THEME_KEY_ALIASES.setdefault(sid, key)
        code = str(cfg.get("stage_code", "")).strip().lower()
        if code:
            _THEME_KEY_ALIASES.setdefault(code, key)
            _THEME_KEY_ALIASES.setdefault(code.replace("-", ""), key)


def reload_theme_adapters(*, reload_modules: bool = True) -> dict[str, dict[str, Any]]:
    """Re-scan `presets/*.py` and refresh `THEME_LIGHTING_ADAPTERS` in-place."""
    loaded, sources = discover_preset_adapters(reload_modules=reload_modules)
    THEME_LIGHTING_ADAPTERS.clear()
    THEME_LIGHTING_ADAPTERS.update(loaded)
    THEME_ADAPTER_SOURCES.clear()
    THEME_ADAPTER_SOURCES.update(sources)
    _rebuild_aliases()
    return THEME_LIGHTING_ADAPTERS


# Initial discovery at import time
reload_theme_adapters(reload_modules=False)


# ---------------------------------------------------------------------------
# 3. Public Helper API
# ---------------------------------------------------------------------------

def list_mood_presets() -> list[str]:
    """Return all available reusable mood preset names."""
    return list(MOOD_PRESETS.keys())


def list_theme_adapters(*, canonical: bool = False) -> list[str]:
    """Return all available declarative theme adapter keys.

    Set ``canonical=True`` to return official Canonical Theme IDs (``act16side``,
    ``act44side_07``, etc.); defaults to internal adapter keys for backward compatibility.
    """
    if canonical:
        return [LEGACY_TAG_TO_CANONICAL.get(k, k) for k in THEME_LIGHTING_ADAPTERS.keys()]
    return list(THEME_LIGHTING_ADAPTERS.keys())


def has_theme_adapter(theme_key: str) -> bool:
    """Return True if `theme_key` (canonical ID, legacy tag, stage code, or stage_id) resolves to a loaded adapter."""
    norm = str(theme_key).strip().lower()
    if norm in _THEME_KEY_ALIASES or norm.replace("-", "") in _THEME_KEY_ALIASES:
        return True
    if has_official_theme(theme_key):
        cid = resolve_canonical_id(theme_key)
        return CANONICAL_TO_LEGACY_TAG.get(cid, "") in THEME_LIGHTING_ADAPTERS
    return False


def resolve_theme_key(theme_key: str) -> str:
    """Resolve an official canonical ID (e.g. 'act16side', 'act44side_07'), legacy tag ('ga2'),
    stage code ('GA-2'), or stage_id ('act16side_02') to its loaded adapter key.
    """
    norm = str(theme_key).strip().lower()
    if norm in _THEME_KEY_ALIASES:
        return _THEME_KEY_ALIASES[norm]
    norm_compact = norm.replace("-", "")
    if norm_compact in _THEME_KEY_ALIASES:
        return _THEME_KEY_ALIASES[norm_compact]
    if has_official_theme(theme_key):
        cid = resolve_canonical_id(theme_key)
        legacy = CANONICAL_TO_LEGACY_TAG.get(cid, "")
        if legacy in THEME_LIGHTING_ADAPTERS:
            return legacy
    raise KeyError(
        f"Unknown theme adapter '{theme_key}'. Available ({len(THEME_LIGHTING_ADAPTERS)}): "
        f"{', '.join(list_theme_adapters())}"
    )


def get_theme_adapter(theme_key: str) -> dict[str, Any]:
    """Return a fresh deep copy of the full declarative adapter dict for `theme_key`."""
    canonical = resolve_theme_key(theme_key)
    return copy.deepcopy(THEME_LIGHTING_ADAPTERS[canonical])


def get_theme_adapter_meta(theme_key: str) -> dict[str, Any]:
    """Return clean metadata for a theme adapter (safe for galleries, CLIs, and inspectors)."""
    adapter_key = resolve_theme_key(theme_key)
    adapter = THEME_LIGHTING_ADAPTERS[adapter_key]
    canonical_id = LEGACY_TAG_TO_CANONICAL.get(adapter_key, adapter_key)
    official = OFFICIAL_THEMES.get(canonical_id, {})
    return {
        "theme_key": adapter_key,
        "canonical_id": canonical_id,
        "series_id": str(official.get("series_id", "")),
        "stage_id": str(adapter.get("stage_id", official.get("stage_id", ""))),
        "stage_code": str(adapter.get("stage_code", official.get("manifest_code", ""))),
        "official_code": str(official.get("official_code", adapter.get("stage_code", ""))),
        "official_name": str(official.get("official_name", "")),
        "activity_name": str(official.get("activity_name", "")),
        "title": str(adapter.get("title", adapter_key)),
        "mood": str(adapter.get("mood", "")),
        "rationale": str(adapter.get("rationale", "")),
        "sun_policy": str(adapter.get("sun_policy", "override")),
        "renderer": str(adapter.get("renderer", "realtime_pbr")),
        "exposure": round(float(adapter.get("exposure", 1.0)), 4),
        "has_custom_shadows": isinstance(adapter.get("shadows"), dict),
        "source_module": THEME_ADAPTER_SOURCES.get(adapter_key, ""),
    }


def get_mood_preset(name: str) -> dict[str, Any]:
    """Return a fresh deep copy of a canonical v2 `lighting` dict for the named mood preset."""
    key = str(name).strip().lower()
    if key not in MOOD_PRESETS:
        raise KeyError(
            f"Unknown mood preset '{name}'. Available: {', '.join(list_mood_presets())}"
        )
    return copy.deepcopy(MOOD_PRESETS[key])


def _sanitize_vec(vals: Any, length: int, default: list[float]) -> list[float]:
    if not isinstance(vals, (list, tuple)) or len(vals) != length:
        return list(default)
    out: list[float] = []
    for i, v in enumerate(vals):
        try:
            f = float(v)
        except (TypeError, ValueError):
            f = default[i]
        out.append(round(f, 4) if math.isfinite(f) else default[i])
    return out


def _sanitize_local_light(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Project a raw local light dict onto the exact canonical v2 C++ `LocalLightSpec` schema."""
    if not isinstance(raw, dict):
        return None
    ltype = int(raw.get("type", 3))
    if ltype not in (0, 2, 3):
        return None
    try:
        intensity = float(raw.get("intensity", 1.0))
        rng = float(raw.get("range", 10.0))
        spot_angle = float(raw.get("spot_angle", 45.0))
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(intensity) and math.isfinite(rng) and math.isfinite(spot_angle)):
        return None
    return {
        "type": ltype,
        "pos": _sanitize_vec(raw.get("pos"), 3, [0.0, 0.0, -2.0]),
        "color": _sanitize_vec(raw.get("color"), 3, [1.0, 1.0, 1.0]),
        "intensity": round(max(0.0, min(50.0, intensity)), 4),
        "range": round(max(0.1, min(500.0, rng)), 3),
        "right": _sanitize_vec(raw.get("right"), 3, [1.0, 0.0, 0.0]),
        "up": _sanitize_vec(raw.get("up"), 3, [0.0, 1.0, 0.0]),
        "forward": _sanitize_vec(raw.get("forward"), 3, [0.0, 0.0, 1.0]),
        "area_size": _sanitize_vec(raw.get("area_size"), 2, [1.0, 1.0]),
        "spot_angle": round(max(1.0, min(179.0, spot_angle)), 2),
    }


def build_theme_lighting(
    theme_key: str,
    raw_lights: dict[str, Any] | None = None,
    *,
    base_map_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble a pure canonical v2 `lighting` JSON object from a declarative Theme Adapter or Mood Preset.

    Parameters
    ----------
    theme_key:
        Theme adapter key (`ga2`, `wd8`, ...), stage code (`GA-2`), stage_id (`act16side_02`),
        or reusable mood preset name (`daylight_crisp`, `arctic_snow`, ...).
    raw_lights:
        Optional output of `light_extractor.extract_raw_scene_lights(scene_ab)`. Supplies exact
        scene-space `local_lights` and raw `sun` orientation/parameters according to the adapter's
        explicit `sun_policy`.
    base_map_config:
        Optional legacy or v2 `map_config.json` dict. If `raw_lights` is None, any existing
        `local_lights` in `base_map_config` (either top-level or under `lighting`) are preserved.
    """
    norm = str(theme_key).strip().lower()
    if has_theme_adapter(theme_key):
        adapter_key = resolve_theme_key(theme_key)
        adapter = THEME_LIGHTING_ADAPTERS[adapter_key]
    elif norm in MOOD_PRESETS:
        adapter = MOOD_PRESETS[norm]
    else:
        raise KeyError(
            f"Unknown theme_key '{theme_key}'. "
            f"Theme adapters ({len(THEME_LIGHTING_ADAPTERS)}): {', '.join(list_theme_adapters())}; "
            f"Mood presets: {', '.join(list_mood_presets())}"
        )

    # 1. Resolve directional sun strictly via declarative `sun_policy` (zero heuristics!)
    sun_policy = str(adapter.get("sun_policy", "override"))
    default_sun = {
        "euler_deg": [24.0, -28.0, 0.0],
        "color": [1.0, 0.96, 0.90],
        "intensity": 1.0,
        "cast_shadows": True,
        "shadow_strength": 0.45,
    }
    sun_out = copy.deepcopy(adapter.get("sun") or default_sun)
    raw_sun = (raw_lights or {}).get("sun") if isinstance(raw_lights, dict) else None

    if isinstance(raw_sun, dict):
        if sun_policy == "override_keep_angle":
            if isinstance(raw_sun.get("euler_deg"), (list, tuple)) and len(raw_sun["euler_deg"]) == 3:
                sun_out["euler_deg"] = _sanitize_vec(raw_sun["euler_deg"], 3, sun_out["euler_deg"])
        elif sun_policy == "use_raw":
            sun_out = {
                "euler_deg": _sanitize_vec(raw_sun.get("euler_deg"), 3, sun_out["euler_deg"]),
                "color": _sanitize_vec(raw_sun.get("color"), 3, sun_out["color"]),
                "intensity": round(
                    max(0.0, float(raw_sun.get("intensity", sun_out["intensity"]))), 4
                ),
                "cast_shadows": bool(raw_sun.get("cast_shadows", sun_out["cast_shadows"])),
                # Preserve explicit adapter shadow_strength to avoid harsh 1.0 black baked shadows
                "shadow_strength": round(float(sun_out["shadow_strength"]), 4),
            }

    # 2. Resolve local lights from raw_lights (or fallback to base_map_config if provided)
    raw_local_list: list[Any] = []
    if isinstance(raw_lights, dict) and isinstance(raw_lights.get("local_lights"), list):
        raw_local_list = raw_lights["local_lights"]
    elif isinstance(base_map_config, dict):
        if isinstance((base_map_config.get("lighting") or {}).get("local_lights"), list):
            raw_local_list = base_map_config["lighting"]["local_lights"]
        elif isinstance(base_map_config.get("local_lights"), list):
            raw_local_list = base_map_config["local_lights"]

    max_lights = min(
        MAX_REALTIME_LOCAL_LIGHTS,
        max(0, int(adapter.get("max_local_lights", MAX_REALTIME_LOCAL_LIGHTS))),
    )
    sanitized_locals: list[dict[str, Any]] = []
    for item in raw_local_list:
        if len(sanitized_locals) >= max_lights:
            break
        cleaned = _sanitize_local_light(item)
        if cleaned is not None:
            sanitized_locals.append(cleaned)

    # 3. Emit exact canonical v2 `lighting` JSON object (matches C++ map_config.cpp 100%)
    amb = adapter.get("ambient") or {}
    amb_sky = _sanitize_vec(amb.get("sky"), 3, [0.45, 0.50, 0.58])
    amb_eq = _sanitize_vec(
        amb.get("equator"), 3, [round(c * 0.83, 4) for c in amb_sky]
    )
    amb_grd = _sanitize_vec(
        amb.get("ground"), 3, [round(c * 0.58, 4) for c in amb_sky]
    )

    fill = copy.deepcopy(adapter.get("fill_light", ZERO_FILL_LIGHT))
    shadows_src = adapter.get("shadows")
    shadows_out = copy.deepcopy(DEFAULT_REALTIME_SHADOWS)
    if isinstance(shadows_src, dict):
        shadows_out.update(copy.deepcopy(shadows_src))

    return {
        "renderer": str(adapter.get("renderer", "realtime_pbr")),
        "shader_bundle": str(adapter.get("shader_bundle", "")),
        "exposure": round(float(adapter.get("exposure", 1.0)), 4),
        "ambient": {
            "sky": amb_sky,
            "equator": amb_eq,
            "ground": amb_grd,
        },
        "sun": {
            "euler_deg": _sanitize_vec(sun_out.get("euler_deg"), 3, [24.0, -28.0, 0.0]),
            "color": _sanitize_vec(sun_out.get("color"), 3, [1.0, 0.96, 0.90]),
            "intensity": round(max(0.0, min(10.0, float(sun_out.get("intensity", 1.0)))), 4),
            "cast_shadows": bool(sun_out.get("cast_shadows", True)),
            "shadow_strength": round(max(0.0, min(1.0, float(sun_out.get("shadow_strength", 0.45)))), 4),
        },
        "fill_light": {
            "euler_deg": _sanitize_vec(fill.get("euler_deg"), 3, [-32.0, 28.0, 0.0]),
            "color": _sanitize_vec(fill.get("color"), 3, [0.70, 0.85, 1.00]),
            "intensity": round(float(fill.get("intensity", 0.0)), 4),
            "cast_shadows": bool(fill.get("cast_shadows", False)),
            "shadow_strength": round(float(fill.get("shadow_strength", 0.0)), 4),
        },
        "shadows": {
            "high_quality": bool(shadows_out.get("high_quality", True)),
            "shadow_distance": round(float(shadows_out.get("shadow_distance", 65.0)), 2),
            "cast_from_backdrop": bool(shadows_out.get("cast_from_backdrop", True)),
            "pcf_radius": round(float(shadows_out.get("pcf_radius", 1.45)), 3),
            "shadow_ambient": round(float(shadows_out.get("shadow_ambient", 0.46)), 3),
            "shadow_tint": _sanitize_vec(shadows_out.get("shadow_tint"), 3, [0.74, 0.81, 0.96]),
            "contact_ao": round(float(shadows_out.get("contact_ao", 0.40)), 3),
            "macro_ao": round(float(shadows_out.get("macro_ao", 0.26)), 3),
            "local_occlusion": round(float(shadows_out.get("local_occlusion", 0.55)), 3),
            "heightfield_enabled": bool(shadows_out.get("heightfield_enabled", True)),
        },
        "area_scale": round(float(adapter.get("area_scale", 1.0)), 4),
        "point_scale": round(float(adapter.get("point_scale", 1.0)), 4),
        "dir_scale": round(float(adapter.get("dir_scale", 1.0)), 4),
        "spec_scale": round(float(adapter.get("spec_scale", 0.30)), 4),
        "tonemap_knee": round(float(adapter.get("tonemap_knee", 1.15)), 4),
        "local_lights": sanitized_locals,
    }


__all__ = [
    "CANONICAL_TO_LEGACY_TAG",
    "DEFAULT_REALTIME_SHADOWS",
    "LEGACY_TAG_TO_CANONICAL",
    "MAX_REALTIME_LOCAL_LIGHTS",
    "MOOD_PRESETS",
    "OFFICIAL_THEMES",
    "SHADOW_PROFILES",
    "THEME_ADAPTER_SOURCES",
    "THEME_LIGHTING_ADAPTERS",
    "ZERO_FILL_LIGHT",
    "build_theme_lighting",
    "default_shadows",
    "get_mood_preset",
    "get_official_theme",
    "get_shadow_profile",
    "get_theme_adapter",
    "get_theme_adapter_meta",
    "has_official_theme",
    "has_theme_adapter",
    "list_mood_presets",
    "list_official_themes",
    "list_shadow_profiles",
    "list_theme_adapters",
    "reload_theme_adapters",
    "resolve_canonical_id",
    "resolve_theme_key",
]
