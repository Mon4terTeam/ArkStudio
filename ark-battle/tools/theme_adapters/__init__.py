"""Arknights 2.8.01 Offline Theme Adapter Framework & 128-Theme Coverage Catalog.

Separates theme-specific offline asset discovery, multi-mesh fusion, shader-archetype
mapping, and architecture grammar from the pure-C++20 `custom_map/` runtime engine.
"""
from __future__ import annotations

from .base import (
    ArchitectureGrammar,
    AssetDiscoverySpec,
    AtmosphereAndLightingSpec,
    BaseThemeAdapter,
    LiquidAndMirrorSpec,
    SurfaceCatalogSpec,
    ThemePackResult,
    VariantAndPaletteSpec,
    sanitize_hex_color,
)
from .scene_metadata import (
    calibrate_tile_z_offset,
    classify_edge_trim_only_tile_keys,
    extract_scene_metadata,
    measure_arkm_flat_standing_z,
    read_scene_tile_grid,
    resolve_theme_scene_ab,
)

__all__ = [
    "ArchitectureGrammar",
    "AssetDiscoverySpec",
    "AtmosphereAndLightingSpec",
    "BaseThemeAdapter",
    "LiquidAndMirrorSpec",
    "SurfaceCatalogSpec",
    "ThemePackResult",
    "VariantAndPaletteSpec",
    "calibrate_tile_z_offset",
    "classify_edge_trim_only_tile_keys",
    "extract_scene_metadata",
    "measure_arkm_flat_standing_z",
    "read_scene_tile_grid",
    "resolve_theme_scene_ab",
    "sanitize_hex_color",
]
