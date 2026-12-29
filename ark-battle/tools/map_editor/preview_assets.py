"""Thin compatibility facade re-exporting ``map_editor.catalogs``."""
from __future__ import annotations

from map_editor.catalogs import (
    DEFAULT_THUMBS_ROOT,
    SCANNED_DECOR_LABEL,
    SCANNED_DECOR_THEME_ID,
    SURFACE_SLOT_LABELS,
    SURFACE_SLOT_ORDER,
    PreviewAssetService,
    discover_custom_enemies,
)

__all__ = [
    "DEFAULT_THUMBS_ROOT",
    "PreviewAssetService",
    "SCANNED_DECOR_LABEL",
    "SCANNED_DECOR_THEME_ID",
    "SURFACE_SLOT_LABELS",
    "SURFACE_SLOT_ORDER",
    "discover_custom_enemies",
]
