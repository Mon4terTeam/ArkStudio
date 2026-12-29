"""Camera viewpoint extraction, frame dataclasses, and image encoding helpers."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import io
import math
import threading
from typing import Any

import numpy as np
from PIL import Image

MAX_CAMERA_VIEWS = 8


@dataclass(frozen=True)
class CameraViewpointSpec:
    """One deduplicated camera viewpoint captured during a single warm render pass."""

    id: str
    label: str
    offset: tuple[float, float, float]
    target_grid: tuple[int, int] | None = None
    rule_id: str | None = None


def _lazy_encode_png(
    *,
    raw_bgr0: bytes,
    jpg_bytes: bytes,
    size: tuple[int, int],
) -> bytes:
    """Encode PNG lazily on demand from lossless raw BGR0 (if available) or cached JPEG."""
    if raw_bgr0 and size[0] > 0 and size[1] > 0:
        im = Image.frombuffer("RGB", size, raw_bgr0, "raw", "BGRX", 0, 1)
        png_buf = io.BytesIO()
        im.save(png_buf, format="PNG", compress_level=1)
        return png_buf.getvalue()
    if jpg_bytes:
        with Image.open(io.BytesIO(jpg_bytes)) as im_raw:
            im = im_raw.convert("RGB")
            png_buf = io.BytesIO()
            im.save(png_buf, format="PNG", compress_level=1)
            return png_buf.getvalue()
    return b""


@dataclass
class RenderViewFrame:
    """Rendered image for a single camera viewpoint with lazy on-demand PNG encoding."""

    id: str
    label: str
    offset: tuple[float, float, float]
    jpg_bytes: bytes
    sha256: str
    width: int
    height: int
    rule_id: str | None = None
    _png_bytes: bytes | None = field(default=None, repr=False, compare=False)
    _raw_bgr0: bytes = field(default=b"", repr=False, compare=False)
    _png_lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def get_png_bytes(self) -> bytes:
        cached = self._png_bytes
        if cached is not None:
            return cached
        with self._png_lock:
            if self._png_bytes is None:
                self._png_bytes = _lazy_encode_png(
                    raw_bgr0=self._raw_bgr0,
                    jpg_bytes=self.jpg_bytes,
                    size=(self.width, self.height),
                )
                self._raw_bgr0 = b""
            return self._png_bytes

    @property
    def png_bytes(self) -> bytes:
        return self.get_png_bytes()


@dataclass
class RenderFrame:
    """Rendered image & telemetry bundle for a single preview job (lazy on-demand PNG)."""

    jpg_bytes: bytes
    sha256: str
    width: int
    height: int
    mode: str
    rendered_frame: int
    build_ms: float
    total_ms: float
    timings_ms: dict[str, Any]
    telemetry: dict[str, Any]
    errors: list[str]
    warnings: list[str]
    extra: dict[str, Any]
    views: tuple[RenderViewFrame, ...] = field(default_factory=tuple)
    topology_hash: str = ""
    visual_hash: str = ""
    _png_bytes: bytes | None = field(default=None, repr=False, compare=False)
    _raw_bgr0: bytes = field(default=b"", repr=False, compare=False)
    _png_lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def get_png_bytes(self) -> bytes:
        cached = self._png_bytes
        if cached is not None:
            return cached
        if self.views and self.views[0].id == "view_0" and self.views[0].jpg_bytes == self.jpg_bytes:
            png = self.views[0].get_png_bytes()
            self._png_bytes = png
            self._raw_bgr0 = b""
            return png
        with self._png_lock:
            if self._png_bytes is None:
                self._png_bytes = _lazy_encode_png(
                    raw_bgr0=self._raw_bgr0,
                    jpg_bytes=self.jpg_bytes,
                    size=(self.width, self.height),
                )
                self._raw_bgr0 = b""
            return self._png_bytes

    @property
    def png_bytes(self) -> bytes:
        return self.get_png_bytes()


def _parse_vec3(raw: Any) -> tuple[float, float, float] | None:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)) or len(raw) != 3:
        return None
    try:
        vals = (float(raw[0]), float(raw[1]), float(raw[2]))
    except (TypeError, ValueError):
        return None
    return vals if all(math.isfinite(v) for v in vals) else None


def _parse_grid_rc(raw: Any) -> tuple[int, int] | None:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)) or len(raw) != 2:
        return None
    try:
        return (int(round(float(raw[0]))), int(round(float(raw[1]))))
    except (TypeError, ValueError):
        return None


def extract_camera_viewpoints(
    project_or_cfg: Mapping[str, Any],
    *,
    grid_w: int = 0,
    grid_h: int = 0,
) -> list[CameraViewpointSpec]:
    """Build an ordered, deduplicated list of camera viewpoints for a project/map_config."""
    comps = project_or_cfg.get("components")
    cam = comps.get("camera") if isinstance(comps, Mapping) else None
    cam = cam if isinstance(cam, Mapping) else {}
    origin = _parse_vec3(cam.get("origin_offset")) or (0.0, 0.0, 0.0)

    eff_w = int(grid_w or project_or_cfg.get("width") or 0)
    eff_h = int(grid_h or project_or_cfg.get("height") or 0)

    views: list[CameraViewpointSpec] = [
        CameraViewpointSpec(
            id="view_0",
            label="初始视角",
            offset=origin,
            target_grid=None,
            rule_id=None,
        )
    ]

    director = project_or_cfg.get("director")
    if not isinstance(director, Sequence) or isinstance(director, (str, bytes)):
        return views

    move_seq = 0
    for rule in director:
        if len(views) >= MAX_CAMERA_VIEWS:
            break
        if not isinstance(rule, Mapping):
            continue
        rule_id = str(rule.get("id") or "").strip() or None
        actions = rule.get("do")
        if not isinstance(actions, Sequence) or isinstance(actions, (str, bytes)):
            actions = rule.get("actions")
        if not isinstance(actions, Sequence) or isinstance(actions, (str, bytes)):
            continue

        for act in actions:
            if len(views) >= MAX_CAMERA_VIEWS:
                break
            if not isinstance(act, Mapping):
                continue
            if str(act.get("action") or "").strip().lower() != "camera.move":
                continue

            off = _parse_vec3(act.get("offset"))
            tg = _parse_grid_rc(act.get("target_grid")) if off is None else None
            if off is None and tg is None:
                continue
            if off is None and tg is not None:
                if eff_w > 0 and eff_h > 0:
                    off = (
                        round(float(tg[1]) - float(eff_w - 1) * 0.5, 3),
                        round(float(tg[0]) - float(eff_h - 1) * 0.5, 3),
                        0.0,
                    )
                else:
                    off = (float(tg[1]), float(tg[0]), 0.0)

            assert off is not None
            if any(
                (tg is not None and prev.target_grid == tg) or math.dist(off, prev.offset) <= 0.05
                for prev in views
            ):
                continue

            move_seq += 1
            views.append(
                CameraViewpointSpec(
                    id=f"view_{move_seq}",
                    label=f"推镜 {move_seq} · {rule_id}" if rule_id else f"推镜 {move_seq}",
                    offset=off,
                    target_grid=tg,
                    rule_id=rule_id,
                )
            )
    return views


def encode_bgr0_jpeg_only(
    raw_bgr0: bytes,
    size: tuple[int, int],
    *,
    fallback_png: bytes = b"",
) -> tuple[bytes, bytes | None, bytes, tuple[int, int]]:
    """Encode raw X11 BGR0 pixels into JPEG immediately while deferring PNG to lazy demand."""
    if raw_bgr0 and size[0] > 0 and size[1] > 0:
        im = Image.frombuffer("RGB", size, raw_bgr0, "raw", "BGRX", 0, 1)
        jpg_buf = io.BytesIO()
        im.save(jpg_buf, format="JPEG", quality=85)
        return jpg_buf.getvalue(), None, raw_bgr0, size

    if fallback_png:
        with Image.open(io.BytesIO(fallback_png)) as im_raw:
            im = im_raw.convert("RGB")
            jpg_buf = io.BytesIO()
            im.save(jpg_buf, format="JPEG", quality=85)
            return jpg_buf.getvalue(), fallback_png, b"", im.size

    return b"", b"", b"", (0, 0)


def jpg_mean_luma(jpg_bytes: bytes) -> float:
    """Compute average luminance of a rendered JPEG frame (corrupt JPEGs raise loudly)."""
    if not jpg_bytes:
        return 0.0
    with Image.open(io.BytesIO(jpg_bytes)) as im:
        im.draft("L", (64, 36))
        thumb = im.convert("L").resize((16, 9))
        return float(np.asarray(thumb, dtype=np.float32).mean())


def bgr0_mean_luma(raw_bgr0: bytes) -> float:
    if not raw_bgr0 or (len(raw_bgr0) & 3) != 0:
        return 128.0
    pixels = np.frombuffer(raw_bgr0, dtype=np.uint8).reshape(-1, 4)
    stride = max(1, len(pixels) // 512)
    return float(pixels[::stride, :3].mean())
