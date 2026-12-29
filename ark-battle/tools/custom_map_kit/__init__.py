"""Arknights Custom Map Authoring SDK (4-Layer Custom Map Architecture).

Provides ``CustomMapBuilder`` and pure-Python 3D lighting basis helpers for:
  - Rebuilding vanilla Arknights stages cleanly through Theme Asset Packs +
    Theme Lighting Adapters with the canonical v2 ``"lighting"`` schema.
  - Authoring and remixing custom arenas with real-time Area/Point/Spot lights,
    mood presets, 3D tile brushing, void carving, props, decals, and edge trims.
"""
from __future__ import annotations

from .builder import (
    DEFAULT_REALTIME_SHADER_BUNDLE,
    LEGACY_LIGHTING_KEYS,
    LIGHT_TYPE_AREA,
    LIGHT_TYPE_POINT,
    LIGHT_TYPE_SPOT,
    MAX_LOCAL_LIGHTS,
    VALID_CAMERA_COMPONENT_TYPES,
    VALID_DIRECTOR_ACTIONS,
    VALID_DIRECTOR_EVENTS,
    VALID_HIGHLIGHT_CAMERA_MODES,
    VALID_LIGHT_TYPES,
    VALID_PROP_ALIGNS,
    VALID_RENDERERS,
    VALID_SURFACE_SLOTS,
    VALID_VISION_MODES,
    VALID_VOID_POLICIES,
    CustomMapBuilder,
    build_light_basis,
    default_components,
    default_lighting,
    euler_deg_to_basis,
    extract_custom_map_planner_deps,
    tile_to_world,
)

__all__ = [
    "CustomMapBuilder",
    "DEFAULT_REALTIME_SHADER_BUNDLE",
    "LEGACY_LIGHTING_KEYS",
    "LIGHT_TYPE_AREA",
    "LIGHT_TYPE_POINT",
    "LIGHT_TYPE_SPOT",
    "MAX_LOCAL_LIGHTS",
    "VALID_CAMERA_COMPONENT_TYPES",
    "VALID_DIRECTOR_ACTIONS",
    "VALID_DIRECTOR_EVENTS",
    "VALID_HIGHLIGHT_CAMERA_MODES",
    "VALID_LIGHT_TYPES",
    "VALID_PROP_ALIGNS",
    "VALID_RENDERERS",
    "VALID_SURFACE_SLOTS",
    "VALID_VISION_MODES",
    "VALID_VOID_POLICIES",
    "build_light_basis",
    "default_components",
    "default_lighting",
    "euler_deg_to_basis",
    "extract_custom_map_planner_deps",
    "tile_to_world",
]
