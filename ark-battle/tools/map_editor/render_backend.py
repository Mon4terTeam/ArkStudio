"""Thin compatibility facade re-exporting ``map_editor.render``."""
from __future__ import annotations

from map_editor.render import (
    MAX_CAMERA_VIEWS,
    CameraViewpointSpec,
    PreviewRenderQueue,
    RenderCancelledError,
    RenderEngine,
    RenderFrame,
    RenderViewFrame,
    extract_camera_viewpoints,
)

__all__ = [
    "CameraViewpointSpec",
    "MAX_CAMERA_VIEWS",
    "PreviewRenderQueue",
    "RenderCancelledError",
    "RenderEngine",
    "RenderFrame",
    "RenderViewFrame",
    "extract_camera_viewpoints",
]
