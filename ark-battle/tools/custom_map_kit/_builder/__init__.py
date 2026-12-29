"""Internal modular decomposition of `CustomMapBuilder`."""

from __future__ import annotations

from custom_map_kit._builder.lighting import (
    LightingMixin,
    _extract_lighting_payload,
    _normalize_dir_light,
    _normalize_local_light,
    _normalize_v2_lighting,
    _parse_light_type,
    default_lighting,
)
from custom_map_kit._builder.math3d import (
    CoordLike,
    Vec2Like,
    Vec3Like,
    _normalize_coord,
    _rgba4,
    _vec2,
    _vec3,
    build_light_basis,
    cross3,
    dot3,
    euler_deg_to_basis,
    normalize3,
    tile_to_world,
)
from custom_map_kit._builder.terrain import TerrainMixin
from custom_map_kit._builder.validation import export_bundle_files, validate_config
from custom_map_kit._builder.water import WaterMixin

__all__ = [
    "CoordLike",
    "LightingMixin",
    "TerrainMixin",
    "Vec2Like",
    "Vec3Like",
    "WaterMixin",
    "_extract_lighting_payload",
    "_normalize_coord",
    "_normalize_dir_light",
    "_normalize_local_light",
    "_normalize_v2_lighting",
    "_parse_light_type",
    "_rgba4",
    "_vec2",
    "_vec3",
    "build_light_basis",
    "cross3",
    "default_lighting",
    "dot3",
    "euler_deg_to_basis",
    "export_bundle_files",
    "normalize3",
    "tile_to_world",
    "validate_config",
]
