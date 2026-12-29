"""Modular Theme Lighting Preset Discovery Package (`theme_adapters.presets`).

Any ``*.py`` module dropped into this directory (excluding ``_*.py``) that defines
an ``ADAPTERS: dict[str, dict[str, Any]]`` dictionary is automatically discovered
and merged into ``theme_lighting_presets.THEME_LIGHTING_ADAPTERS``.

This allows custom map creators and parallel theme-adapter shards
(e.g. ``seed_core.py``, ``shard_1.py``, ``shard_2.py``, ``shard_3.py``)
to author declarative Theme Packs with zero merge conflicts.
"""
from __future__ import annotations

import copy
import importlib
import sys
from pathlib import Path
from typing import Any

MAX_REALTIME_LOCAL_LIGHTS = 127

ZERO_FILL_LIGHT: dict[str, Any] = {
    "euler_deg": [-32.0, 28.0, 0.0],
    "color": [0.70, 0.85, 1.00],
    "intensity": 0.0,
    "cast_shadows": False,
    "shadow_strength": 0.0,
}

DEFAULT_REALTIME_SHADOWS: dict[str, Any] = {
    "high_quality": True,
    "shadow_distance": 65.0,
    "cast_from_backdrop": True,
    "pcf_radius": 1.45,
    "shadow_ambient": 0.46,
    "shadow_tint": [0.74, 0.81, 0.96],
    "contact_ao": 0.40,
    "macro_ao": 0.26,
    "local_occlusion": 0.55,
    "heightfield_enabled": True,
}


def zero_fill_light() -> dict[str, Any]:
    """Return a fresh deep copy of the zero-intensity fill-light block."""
    return copy.deepcopy(ZERO_FILL_LIGHT)


def default_shadows(**overrides: Any) -> dict[str, Any]:
    """Return a fresh deep copy of Tier 1+2 realtime shadow settings with optional overrides."""
    out = copy.deepcopy(DEFAULT_REALTIME_SHADOWS)
    out.update(copy.deepcopy(overrides))
    return out


def discover_preset_adapters(
    *,
    reload_modules: bool = False,
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """Auto-load ``ADAPTERS`` dicts from all non-private ``*.py`` modules in ``presets/``.

    Load order is deterministic: ``seed_*.py`` modules load first (sorted), followed by
    all remaining shard / custom pack modules (sorted). Raises ``ValueError`` if two
    modules declare the same adapter key so shard collisions are caught immediately.
    """
    presets_dir = Path(__file__).resolve().parent
    pkg_name = __package__ or "theme_adapters.presets"

    stems = [
        p.stem
        for p in presets_dir.glob("*.py")
        if p.is_file() and not p.stem.startswith("_")
    ]
    seed_stems = sorted(s for s in stems if s.startswith("seed_"))
    other_stems = sorted(s for s in stems if not s.startswith("seed_"))

    merged: dict[str, dict[str, Any]] = {}
    sources: dict[str, str] = {}

    for stem in (*seed_stems, *other_stems):
        full_mod_name = f"{pkg_name}.{stem}"
        if reload_modules and full_mod_name in sys.modules:
            mod = importlib.reload(sys.modules[full_mod_name])
        else:
            mod = importlib.import_module(full_mod_name)

        raw_adapters = getattr(mod, "ADAPTERS", None)
        if raw_adapters is None:
            continue
        if not isinstance(raw_adapters, dict):
            raise TypeError(
                f"{full_mod_name}.ADAPTERS must be a dict, got {type(raw_adapters).__name__}"
            )

        for key, cfg in raw_adapters.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError(f"{full_mod_name}.ADAPTERS contains invalid key {key!r}")
            if not isinstance(cfg, dict):
                raise TypeError(
                    f"{full_mod_name}.ADAPTERS[{key!r}] must be a dict, got {type(cfg).__name__}"
                )
            if key in merged:
                raise ValueError(
                    f"Duplicate theme adapter key {key!r} in {full_mod_name} "
                    f"(already defined in {pkg_name}.{sources[key]})"
                )
            entry = copy.deepcopy(cfg)
            entry.setdefault("theme_key", key)
            merged[key] = entry
            sources[key] = stem

    return merged, sources


__all__ = [
    "DEFAULT_REALTIME_SHADOWS",
    "MAX_REALTIME_LOCAL_LIGHTS",
    "ZERO_FILL_LIGHT",
    "default_shadows",
    "discover_preset_adapters",
    "zero_fill_light",
]
