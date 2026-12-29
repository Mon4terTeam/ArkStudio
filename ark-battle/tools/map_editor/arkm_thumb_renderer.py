#!/usr/bin/env python3
"""Fast pure-Python + NumPy + Pillow orthographic top-down 3D `.arkm` thumbnail renderer.

Produces crisp 96x96 transparent RGBA PNG thumbnails for all custom-map tile brushes
(2,471) and 3D props (11,212) across all 121 official Arknights theme packs without
requiring Unity, OpenGL, or Xvfb.

Coordinate convention (Arknights battle space):
  - X: East (+right)
  - Y: North (+up on screen)
  - -Z: Skyward (+up toward camera); +Z: Downward into ground
  - Unity UVs: u=0 left, v=0 bottom (PIL row 0 is top -> y = (1 - v) * H)

Output cache layout under `--out` (default `ark-battle/state/editor-cache/thumbs`):
  - Brushes: `{out}/brushes/{theme_id}/{brush_id}.png`
  - Props:   `{out}/props/{theme_id}/{prop_id}.png`

Supports:
  1. Single-item API `render_arkm_item(...)` & `render_arkm_to_image(...)` for lazy
     HTTP server fallback and functional tile thumbnail generation.
  2. Sharded multiprocessing CLI:
       python arkm_thumb_renderer.py --shard 0/2 --workers 6 --out .../thumbs
       python arkm_thumb_renderer.py --theme-range 0:61 --workers 6 --out .../thumbs
"""
from __future__ import annotations

import argparse
from collections import OrderedDict
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import struct
import sys
import time
from typing import Any, Mapping, Sequence

import numpy as np
from PIL import Image

_TOOLS_DIR = Path(__file__).resolve().parent.parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from map_editor._paths import ARK_BATTLE_ROOT, DEFAULT_THUMBS_ROOT  # noqa: E402
from map_editor.io_utils import save_png_atomic  # noqa: E402

REPO_ROOT = ARK_BATTLE_ROOT
DEFAULT_THEME_PACKS_ROOT = ARK_BATTLE_ROOT / "state" / "theme_packs"
DEFAULT_THUMBS_OUT_ROOT = DEFAULT_THUMBS_ROOT

ARKM_MAGIC = b"ARKM"
ARKM_VERSION = 1
ARKM_FLAG_NORMALS = 1
ARKM_FLAG_UVS = 2
ARKM_FLAG_COLORS32 = 4

# Bounded per-process decoded texture LRU cache (each theme reuses ~2-6 textures across 100+ meshes).
_TEX_CACHE_MAX = 24
_TEX_CACHE: OrderedDict[str, np.ndarray] = OrderedDict()

# Per-process catalog index cache for lazy single-item lookup.
_CATALOG_CACHE: dict[tuple[str, str, str], dict[str, dict[str, Any]]] = {}


@dataclass(slots=True)
class ArkmMesh:
    positions: np.ndarray  # (V, 3) float32
    normals: np.ndarray | None  # (V, 3) float32 or None
    uvs: np.ndarray | None  # (V, 2) float32 or None
    colors: np.ndarray | None  # (V, 4) float32 [0..1] or None
    triangles: np.ndarray  # (T, 3) int32
    bounds_min: np.ndarray  # (3,) float32
    bounds_max: np.ndarray  # (3,) float32


def list_catalog_themes(theme_packs_root: Path | str = DEFAULT_THEME_PACKS_ROOT) -> list[str]:
    """Return deterministically sorted theme IDs that contain `catalogs/`."""
    root = Path(theme_packs_root)
    if not root.is_dir():
        return []
    return sorted(
        d.name
        for d in root.iterdir()
        if d.is_dir() and (d / "catalogs").is_dir()
    )


def brush_thumb_path(
    out_root: Path | str,
    theme_id: str,
    brush_id: str,
) -> Path:
    return Path(out_root) / "brushes" / theme_id / f"{brush_id}.png"


def prop_thumb_path(
    out_root: Path | str,
    theme_id: str,
    prop_id: str,
) -> Path:
    return Path(out_root) / "props" / theme_id / f"{prop_id}.png"


def read_arkm(path: Path | str) -> ArkmMesh:
    """Parse a compact little-endian `.arkm` v1 binary mesh into NumPy arrays."""
    raw = Path(path).read_bytes()
    if len(raw) < 44:
        raise ValueError(f"Truncated .arkm header: {path}")
    magic, version, flags, vcount, icount, bx0, by0, bz0, bx1, by1, bz1 = struct.unpack_from(
        "<4sIIII6f", raw, 0
    )
    if magic != ARKM_MAGIC or version != ARKM_VERSION:
        raise ValueError(f"Invalid .arkm magic/version ({magic!r}, v{version}): {path}")
    if vcount == 0 or icount == 0 or (icount % 3) != 0:
        raise ValueError(f"Invalid .arkm counts (v={vcount}, i={icount}): {path}")

    off = 44
    pos = np.frombuffer(raw, dtype="<f4", count=vcount * 3, offset=off).reshape(vcount, 3).copy()
    off += vcount * 12

    nrm: np.ndarray | None = None
    if flags & ARKM_FLAG_NORMALS:
        nrm = np.frombuffer(raw, dtype="<f4", count=vcount * 3, offset=off).reshape(vcount, 3).copy()
        off += vcount * 12

    uvs: np.ndarray | None = None
    if flags & ARKM_FLAG_UVS:
        uvs = np.frombuffer(raw, dtype="<f4", count=vcount * 2, offset=off).reshape(vcount, 2).copy()
        off += vcount * 8

    cols: np.ndarray | None = None
    if flags & ARKM_FLAG_COLORS32:
        c8 = np.frombuffer(raw, dtype=np.uint8, count=vcount * 4, offset=off).reshape(vcount, 4)
        cols = c8.astype(np.float32) * (1.0 / 255.0)
        off += vcount * 4

    tris = np.frombuffer(raw, dtype="<i4", count=icount, offset=off).reshape(-1, 3).copy()
    bmin = np.array([bx0, by0, bz0], dtype=np.float32)
    bmax = np.array([bx1, by1, bz1], dtype=np.float32)
    if not (np.all(np.isfinite(bmin)) and np.all(np.isfinite(bmax))):
        bmin = pos.min(axis=0)
        bmax = pos.max(axis=0)
    return ArkmMesh(
        positions=pos,
        normals=nrm,
        uvs=uvs,
        colors=cols,
        triangles=tris,
        bounds_min=bmin,
        bounds_max=bmax,
    )


def _load_texture_rgba(tex_path: Path, *, max_dim: int = 1024) -> np.ndarray | None:
    """Load an image as float32 RGBA in [0..1], cached per worker process."""
    key = str(tex_path)
    cached = _TEX_CACHE.get(key)
    if cached is not None:
        _TEX_CACHE.move_to_end(key)
        return cached
    if not tex_path.is_file():
        return None
    try:
        with Image.open(tex_path) as im:
            im = im.convert("RGBA")
            if max(im.size) > max_dim:
                im = im.resize(
                    (
                        max(1, int(round(im.size[0] * max_dim / max(im.size)))),
                        max(1, int(round(im.size[1] * max_dim / max(im.size)))),
                    ),
                    Image.Resampling.BILINEAR,
                )
            arr = np.asarray(im, dtype=np.float32) * (1.0 / 255.0)
    except Exception:
        return None
    _TEX_CACHE[key] = arr
    while len(_TEX_CACHE) > _TEX_CACHE_MAX:
        _TEX_CACHE.popitem(last=False)
    return arr


def _resolve_asset_path(rel_or_abs: str | None, asset_root: Path | None) -> Path | None:
    if not rel_or_abs:
        return None
    p = Path(rel_or_abs)
    if p.is_absolute():
        return p if p.is_file() else None
    if asset_root is not None:
        cand = asset_root / p
        if cand.is_file():
            return cand
    return p if p.is_file() else None


def _compute_camera_basis(
    size_xyz: np.ndarray,
    kind: str,
    tilt_deg: float | None,
    yaw_deg: float | None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute orthonormal (right, up, view_dir) in Arknights space (XY horizontal, -Z UP).

    `view_dir` points FROM scene TOWARD the camera (so larger `dot(p, view_dir)` is closer).
    `up` projects upward on screen (smaller PIL row index).
    """
    sx, sy, sz = float(size_xyz[0]), float(size_xyz[1]), float(size_xyz[2])
    xy_max = max(sx, sy, 1e-4)
    xy_min = max(min(sx, sy), 1e-4)

    if tilt_deg is not None and yaw_deg is not None:
        pitch = math.radians(float(tilt_deg))
        yaw = math.radians(float(yaw_deg))
    elif kind == "brush":
        # Flat tile brushes: pure crisp top-down (0 deg); sculpted raised blocks: subtle 10 deg tactical tilt.
        if tilt_deg is not None:
            pitch = math.radians(float(tilt_deg))
        else:
            pitch = math.radians(10.0 if sz > 0.18 * xy_max else 0.0)
        yaw = math.radians(float(yaw_deg) if yaw_deg is not None else 0.0)
    else:
        # 3D props: 12 deg tactical tilt for broad/flat props, adaptive 22-28 deg + yaw for tall/thin props
        # (fences, railings, pillars, banners, trees) so vertical geometry never collapses to a thin sliver.
        if tilt_deg is not None:
            pitch = math.radians(float(tilt_deg))
        else:
            verticality = sz / max(xy_min, 1e-4)
            is_yz_plane = sx < 0.08 * max(sy, sz, 1e-4) and sz > 1e-3
            is_xz_plane = sy < 0.08 * max(sx, sz, 1e-4) and sz > 1e-3
            if is_yz_plane or is_xz_plane or sz > 0.35 * xy_max or verticality > 1.2:
                pitch = math.radians(28.0 if (is_yz_plane or is_xz_plane) else 26.0)
            elif sz > 0.15 * xy_max:
                pitch = math.radians(16.0)
            else:
                pitch = math.radians(12.0)

        if yaw_deg is not None:
            yaw = math.radians(float(yaw_deg))
        else:
            # If a thin vertical wall/fence/hedge is aligned along Y (thin/zero in X), yaw so its broad face shows!
            if sx < 0.08 * max(sy, sz, 1e-4) and sz > 1e-3:
                yaw = math.radians(-35.0)
            elif sx < 0.35 * sy and sz > 0.20 * sy:
                yaw = math.radians(-30.0)
            elif sy < 0.35 * sx and sz > 0.20 * sx:
                yaw = math.radians(12.0)
            elif sz > 0.45 * xy_max:
                yaw = math.radians(14.0)
            else:
                yaw = math.radians(0.0)

    cp, sp = math.cos(pitch), math.sin(pitch)
    cy, sy_ = math.cos(yaw), math.sin(yaw)

    # Start from pure top-down: right=(1,0,0), up=(0,1,0), view_dir=(0,0,-1).
    # Pitch toward South (-Y): camera moves to (0, -sin p, -cos p), up tilts to (0, cos p, -sin p).
    # Then rotate horizontal XY by yaw around Z so angled props reveal side depth cleanly.
    right = np.array([cy, sy_, 0.0], dtype=np.float32)
    up = np.array([-sy_ * cp, cy * cp, -sp], dtype=np.float32)
    view_dir = np.array([sy_ * sp, -cy * sp, -cp], dtype=np.float32)

    right /= max(float(np.linalg.norm(right)), 1e-8)
    up /= max(float(np.linalg.norm(up)), 1e-8)
    view_dir /= max(float(np.linalg.norm(view_dir)), 1e-8)
    return right, up, view_dir


def _rasterize_mesh_rgba(
    mesh: ArkmMesh,
    tex_rgba: np.ndarray | None,
    em_rgba: np.ndarray | None,
    *,
    right: np.ndarray,
    up: np.ndarray,
    view_dir: np.ndarray,
    buf_size: int,
    margin_frac: float,
    blend_mode: str,
    alpha_cutoff: float,
    mat_alpha: float,
    tint_rgb: np.ndarray,
    em_color: np.ndarray,
    uv_scale: tuple[float, float],
    uv_offset: tuple[float, float],
) -> np.ndarray:
    """Vectorized NumPy orthographic Z-buffer rasterizer returning (buf_size, buf_size, 4) float32."""
    pos = mesh.positions
    tris = mesh.triangles
    n_verts = pos.shape[0]
    n_tris = tris.shape[0]

    # Guard against out-of-range indices.
    valid_t = (
        (tris[:, 0] >= 0) & (tris[:, 0] < n_verts) &
        (tris[:, 1] >= 0) & (tris[:, 1] < n_verts) &
        (tris[:, 2] >= 0) & (tris[:, 2] < n_verts)
    )
    if not np.all(valid_t):
        tris = tris[valid_t]
        n_tris = tris.shape[0]
    if n_tris == 0:
        return np.zeros((buf_size, buf_size, 4), dtype=np.float32)

    # Project all vertices into orthographic camera frame (u_cam right, v_cam up, d_cam closer-is-larger).
    center = 0.5 * (mesh.bounds_min + mesh.bounds_max)
    rel = pos - center[None, :]
    u_cam = rel @ right
    v_cam = rel @ up
    d_cam = rel @ view_dir

    u_min, u_max = float(u_cam.min()), float(u_cam.max())
    v_min, v_max = float(v_cam.min()), float(v_cam.max())
    span = max(u_max - u_min, v_max - v_min, 1e-5)
    u_mid = 0.5 * (u_min + u_max)
    v_mid = 0.5 * (v_min + v_max)

    usable = float(buf_size) * (1.0 - 2.0 * margin_frac)
    scale = usable / span
    half_buf = 0.5 * float(buf_size)

    # PIL pixel coords: x=0 left -> +u_cam, y=0 top -> -v_cam.
    sx = (u_cam - u_mid) * scale + half_buf
    sy = -(v_cam - v_mid) * scale + half_buf

    # Soft directional + hemisphere Arknights tactical lighting (key sun from upper-left-south, -Z UP).
    sun_dir = np.array([-0.36, -0.44, -0.82], dtype=np.float32)
    sun_dir /= float(np.linalg.norm(sun_dir))
    fill_dir = np.array([0.45, 0.35, -0.82], dtype=np.float32)
    fill_dir /= float(np.linalg.norm(fill_dir))

    if mesh.normals is not None and mesh.normals.shape == pos.shape:
        nrms = mesh.normals.astype(np.float32, copy=False)
        n_len = np.linalg.norm(nrms, axis=1, keepdims=True)
        # Flip normals facing away from camera so two-sided foliage/banners/decals are brightly lit.
        n_unit = np.where(n_len > 1e-5, nrms / np.maximum(n_len, 1e-5), view_dir[None, :])
        facing = (n_unit @ view_dir) < 0.0
        n_unit = np.where(facing[:, None], -n_unit, n_unit)
        ndotl = np.clip(n_unit @ sun_dir, 0.0, 1.0)
        nfill = np.clip(n_unit @ fill_dir, 0.0, 1.0)
        hemi = 0.5 + 0.5 * np.clip(-n_unit[:, 2], -1.0, 1.0)
        v_shade = np.clip(0.48 + 0.24 * hemi + 0.34 * ndotl + 0.10 * nfill, 0.45, 1.12).astype(np.float32)
    else:
        v_shade = np.ones(n_verts, dtype=np.float32)

    if mesh.uvs is not None and mesh.uvs.shape[0] == n_verts:
        uvs = mesh.uvs.astype(np.float32, copy=False)
    else:
        uvs = np.zeros((n_verts, 2), dtype=np.float32)

    v_col = mesh.colors  # (V, 4) float32 or None

    i0, i1, i2 = tris[:, 0], tris[:, 1], tris[:, 2]
    x0, y0, z0 = sx[i0], sy[i0], d_cam[i0]
    x1, y1, z1 = sx[i1], sy[i1], d_cam[i1]
    x2, y2, z2 = sx[i2], sy[i2], d_cam[i2]

    # Signed 2D triangle area (x2); keep both CW & CCW triangles, drop degenerate zero-area slivers.
    area = (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0)
    non_deg = np.abs(area) > 1e-5
    if not np.any(non_deg):
        return np.zeros((buf_size, buf_size, 4), dtype=np.float32)

    if not np.all(non_deg):
        i0, i1, i2 = i0[non_deg], i1[non_deg], i2[non_deg]
        x0, y0, z0 = x0[non_deg], y0[non_deg], z0[non_deg]
        x1, y1, z1 = x1[non_deg], y1[non_deg], z1[non_deg]
        x2, y2, z2 = x2[non_deg], y2[non_deg], z2[non_deg]
        area = area[non_deg]

    # Clamped integer bounding boxes per triangle.
    bx0 = np.clip(np.floor(np.minimum(np.minimum(x0, x1), x2)).astype(np.int32), 0, buf_size - 1)
    bx1 = np.clip(np.ceil(np.maximum(np.maximum(x0, x1), x2)).astype(np.int32), 0, buf_size - 1)
    by0 = np.clip(np.floor(np.minimum(np.minimum(y0, y1), y2)).astype(np.int32), 0, buf_size - 1)
    by1 = np.clip(np.ceil(np.maximum(np.maximum(y0, y1), y2)).astype(np.int32), 0, buf_size - 1)

    bw = np.maximum(0, bx1 - bx0 + 1)
    bh = np.maximum(0, by1 - by0 + 1)
    barea = bw * bh
    has_px = barea > 0
    if not np.any(has_px):
        return np.zeros((buf_size, buf_size, 4), dtype=np.float32)

    if not np.all(has_px):
        i0, i1, i2 = i0[has_px], i1[has_px], i2[has_px]
        x0, y0, z0 = x0[has_px], y0[has_px], z0[has_px]
        x1, y1, z1 = x1[has_px], y1[has_px], z1[has_px]
        x2, y2, z2 = x2[has_px], y2[has_px], z2[has_px]
        area = area[has_px]
        bx0, by0, bw, bh, barea = bx0[has_px], by0[has_px], bw[has_px], bh[has_px], barea[has_px]

    inv_area = (1.0 / area).astype(np.float32)
    u0, v0_ = uvs[i0, 0], uvs[i0, 1]
    u1, v1_ = uvs[i1, 0], uvs[i1, 1]
    u2, v2_ = uvs[i2, 0], uvs[i2, 1]
    s0, s1, s2 = v_shade[i0], v_shade[i1], v_shade[i2]

    out_rgba = np.zeros((buf_size * buf_size, 4), dtype=np.float32)
    zbuf = np.full(buf_size * buf_size, -1e30, dtype=np.float32)

    is_transparent = blend_mode == "transparent"
    is_cutout = blend_mode == "cutout"
    tex_h, tex_w = (tex_rgba.shape[0], tex_rgba.shape[1]) if tex_rgba is not None else (0, 0)
    em_h, em_w = (em_rgba.shape[0], em_rgba.shape[1]) if em_rgba is not None else (0, 0)
    us, vs = float(uv_scale[0]), float(uv_scale[1])
    uo, vo = float(uv_offset[0]), float(uv_offset[1])

    # Collect transparent fragments across chunks so back-to-front blending is globally exact.
    trans_flat: list[np.ndarray] = []
    trans_z: list[np.ndarray] = []
    trans_rgba_chunks: list[np.ndarray] = []

    # Process triangles in vectorized fragment batches (~160k candidate pixels per batch) to keep peak RAM tiny.
    cum = np.cumsum(barea, dtype=np.int64)
    chunk_limit = 160_000
    t_start = 0
    n_active = len(barea)

    while t_start < n_active:
        base_cum = int(cum[t_start - 1]) if t_start > 0 else 0
        t_end = int(np.searchsorted(cum, base_cum + chunk_limit, side="right"))
        if t_end <= t_start:
            t_end = t_start + 1

        c_barea = barea[t_start:t_end]
        c_bw = bw[t_start:t_end]
        c_bx0 = bx0[t_start:t_end]
        c_by0 = by0[t_start:t_end]

        n_cand = int(c_barea.sum())
        local_tri = np.repeat(np.arange(t_start, t_end, dtype=np.int32), c_barea)
        c_starts = np.empty(len(c_barea), dtype=np.int64)
        c_starts[0] = 0
        if len(c_barea) > 1:
            c_starts[1:] = np.cumsum(c_barea[:-1], dtype=np.int64)
        offsets = np.arange(n_cand, dtype=np.int64) - np.repeat(c_starts, c_barea)

        bw_rep = np.repeat(c_bw, c_barea)
        px_i = np.repeat(c_bx0, c_barea) + (offsets % bw_rep).astype(np.int32)
        py_i = np.repeat(c_by0, c_barea) + (offsets // bw_rep).astype(np.int32)
        px = px_i.astype(np.float32) + 0.5
        py = py_i.astype(np.float32) + 0.5

        tx0, ty0 = x0[local_tri], y0[local_tri]
        tx1, ty1 = x1[local_tri], y1[local_tri]
        tx2, ty2 = x2[local_tri], y2[local_tri]
        t_inv = inv_area[local_tri]

        # Normalized barycentric weights (invariant to CW/CCW because we divide by signed area!).
        w0 = ((tx1 - px) * (ty2 - py) - (ty1 - py) * (tx2 - px)) * t_inv
        w1 = ((tx2 - px) * (ty0 - py) - (ty2 - py) * (tx0 - px)) * t_inv
        w2 = 1.0 - w0 - w1

        inside = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
        if np.any(inside):
            lt = local_tri[inside]
            w0 = np.clip(w0[inside], 0.0, 1.0)
            w1 = np.clip(w1[inside], 0.0, 1.0)
            w2 = np.clip(w2[inside], 0.0, 1.0)
            flat = py_i[inside] * buf_size + px_i[inside]
            fz = w0 * z0[lt] + w1 * z1[lt] + w2 * z2[lt]

            # Early Z reject against already-committed opaque depth buffer.
            if not is_transparent:
                z_pass = fz > zbuf[flat]
                if not np.any(z_pass):
                    t_start = t_end
                    continue
                lt = lt[z_pass]
                w0, w1, w2 = w0[z_pass], w1[z_pass], w2[z_pass]
                flat = flat[z_pass]
                fz = fz[z_pass]

            fu = w0 * u0[lt] + w1 * u1[lt] + w2 * u2[lt]
            fv = w0 * v0_[lt] + w1 * v1_[lt] + w2 * v2_[lt]
            fshade = w0 * s0[lt] + w1 * s1[lt] + w2 * s2[lt]

            if tex_rgba is not None:
                # Unity Repeat wrap + V-flip (v=0 bottom -> row tex_h-1; v=1 top -> row 0).
                u_wrap = np.mod(fu * us + uo, 1.0)
                v_wrap = np.mod(fv * vs + vo, 1.0)
                tx = np.clip((u_wrap * tex_w).astype(np.int32), 0, tex_w - 1)
                ty = np.clip(((1.0 - v_wrap) * tex_h).astype(np.int32), 0, tex_h - 1)
                samp = tex_rgba[ty, tx]
                frgb = samp[:, :3] * tint_rgb[None, :]
                fa = samp[:, 3] * mat_alpha
            else:
                frgb = np.broadcast_to(tint_rgb[None, :], (len(lt), 3)).copy()
                fa = np.full(len(lt), mat_alpha, dtype=np.float32)

            if v_col is not None:
                fc = w0[:, None] * v_col[i0[lt]] + w1[:, None] * v_col[i1[lt]] + w2[:, None] * v_col[i2[lt]]
                frgb = frgb * fc[:, :3]
                fa = fa * fc[:, 3]

            if is_cutout:
                keep = fa >= alpha_cutoff
                if not np.any(keep):
                    t_start = t_end
                    continue
                lt = lt[keep]
                flat = flat[keep]
                fz = fz[keep]
                frgb = frgb[keep]
                fshade = fshade[keep]
                fu = fu[keep]
                fv = fv[keep]
                fa = np.ones(len(lt), dtype=np.float32)
            elif not is_transparent:
                fa = np.ones(len(lt), dtype=np.float32)
            else:
                keep = fa > 0.015
                if not np.any(keep):
                    t_start = t_end
                    continue
                lt = lt[keep]
                flat = flat[keep]
                fz = fz[keep]
                frgb = frgb[keep]
                fshade = fshade[keep]
                fu = fu[keep]
                fv = fv[keep]
                fa = np.clip(fa[keep], 0.0, 1.0)

            frgb = frgb * fshade[:, None]

            if em_rgba is not None:
                eu = np.mod(fu * us + uo, 1.0)
                ev = np.mod(fv * vs + vo, 1.0)
                etx = np.clip((eu * em_w).astype(np.int32), 0, em_w - 1)
                ety = np.clip(((1.0 - ev) * em_h).astype(np.int32), 0, em_h - 1)
                esamp = em_rgba[ety, etx, :3] * em_color[None, :]
                frgb = frgb + esamp * 0.85

            frgb = np.clip(frgb, 0.0, 1.0)

            if is_transparent:
                fpack = np.empty((len(lt), 4), dtype=np.float32)
                fpack[:, :3] = frgb
                fpack[:, 3] = fa
                trans_flat.append(flat)
                trans_z.append(fz)
                trans_rgba_chunks.append(fpack)
            else:
                # Sort ascending by depth so closer fragments (larger fz) overwrite farther ones in C order!
                order = np.argsort(fz, kind="mergesort")
                flat_s = flat[order]
                fz_s = fz[order]
                frgb_s = frgb[order]
                zbuf[flat_s] = fz_s
                out_rgba[flat_s, :3] = frgb_s
                out_rgba[flat_s, 3] = 1.0

        t_start = t_end

    if is_transparent and trans_flat:
        all_flat = np.concatenate(trans_flat)
        all_z = np.concatenate(trans_z)
        all_rgba = np.concatenate(trans_rgba_chunks, axis=0)
        # Sort by (pixel_index, depth ascending) so we can peel layers cleanly back-to-front!
        order = np.lexsort((all_z, all_flat))
        all_flat = all_flat[order]
        all_rgba = all_rgba[order]

        # Assign per-pixel layer index (0 = farthest, 1 = next closer, ...) in vectorized NumPy!
        n_f = len(all_flat)
        is_new = np.empty(n_f, dtype=bool)
        is_new[0] = True
        if n_f > 1:
            is_new[1:] = all_flat[1:] != all_flat[:-1]
        group_starts = np.nonzero(is_new)[0]
        group_ids = np.cumsum(is_new) - 1
        layer_idx = np.arange(n_f, dtype=np.int32) - group_starts[group_ids]
        max_layers = min(int(layer_idx.max()) + 1, 12)

        # Premultiplied-alpha Porter-Duff "over" compositing layer-by-layer (back to front).
        dst_rgb_pm = np.zeros((buf_size * buf_size, 3), dtype=np.float32)
        dst_a = np.zeros(buf_size * buf_size, dtype=np.float32)
        for lyr in range(max_layers):
            m = layer_idx == lyr
            if not np.any(m):
                continue
            fl = all_flat[m]
            src_rgb = all_rgba[m, :3]
            src_a = all_rgba[m, 3]
            inv_sa = 1.0 - src_a
            dst_rgb_pm[fl] = src_rgb * src_a[:, None] + dst_rgb_pm[fl] * inv_sa[:, None]
            dst_a[fl] = src_a + dst_a[fl] * inv_sa

        vis = dst_a > 1e-4
        out_rgba[vis, :3] = np.clip(dst_rgb_pm[vis] / dst_a[vis, None], 0.0, 1.0)
        out_rgba[vis, 3] = np.clip(dst_a[vis], 0.0, 1.0)

    return out_rgba.reshape(buf_size, buf_size, 4)


def _downsample_premultiplied(rgba_hi: np.ndarray, factor: int) -> Image.Image:
    """Box-downsample supersampled RGBA using premultiplied alpha to avoid dark halos."""
    if factor <= 1:
        u8 = np.clip(np.round(rgba_hi * 255.0), 0, 255).astype(np.uint8)
        return Image.fromarray(u8, mode="RGBA")
    h, w, _ = rgba_hi.shape
    oh, ow = h // factor, w // factor
    a = rgba_hi[: oh * factor, : ow * factor, 3:4]
    rgb_pm = rgba_hi[: oh * factor, : ow * factor, :3] * a
    rgb_pm_avg = rgb_pm.reshape(oh, factor, ow, factor, 3).mean(axis=(1, 3))
    a_avg = a.reshape(oh, factor, ow, factor, 1).mean(axis=(1, 3))
    rgb_out = np.where(a_avg > 1e-4, rgb_pm_avg / np.maximum(a_avg, 1e-4), 0.0)
    out = np.concatenate([np.clip(rgb_out, 0.0, 1.0), np.clip(a_avg, 0.0, 1.0)], axis=-1)
    u8 = np.clip(np.round(out * 255.0), 0, 255).astype(np.uint8)
    return Image.fromarray(u8, mode="RGBA")


def render_arkm_to_image(
    arkm_path: Path | str,
    material: Mapping[str, Any] | None = None,
    *,
    asset_root: Path | str | None = None,
    kind: str = "prop",
    size: int = 96,
    supersample: int = 2,
    tilt_deg: float | None = None,
    yaw_deg: float | None = None,
) -> Image.Image:
    """Render a single `.arkm` mesh + material dict to a transparent RGBA PIL Image."""
    mesh_path = Path(arkm_path)
    root = Path(asset_root) if asset_root is not None else mesh_path.parent.parent
    mat = dict(material or {})

    mesh = read_arkm(mesh_path)
    tex_path = _resolve_asset_path(mat.get("texture_path"), root)
    tex_rgba = _load_texture_rgba(tex_path) if tex_path is not None else None

    em_path = _resolve_asset_path(mat.get("emission_path"), root)
    em_rgba = _load_texture_rgba(em_path) if em_path is not None else None

    blend_mode = str(mat.get("blend_mode") or "opaque").strip().lower()
    if blend_mode not in ("opaque", "cutout", "transparent"):
        blend_mode = "opaque"
    alpha_cutoff = float(mat.get("alpha_cutoff", 0.5))
    mat_alpha = float(mat.get("alpha", 1.0))

    raw_tint = mat.get("tint")
    if isinstance(raw_tint, Sequence) and len(raw_tint) >= 3:
        tint_rgb = np.array([float(raw_tint[0]), float(raw_tint[1]), float(raw_tint[2])], dtype=np.float32)
    else:
        tint_rgb = np.ones(3, dtype=np.float32)

    raw_em = mat.get("emission_color")
    if isinstance(raw_em, Sequence) and len(raw_em) >= 3:
        em_color = np.array([float(raw_em[0]), float(raw_em[1]), float(raw_em[2])], dtype=np.float32)
    else:
        em_color = np.ones(3, dtype=np.float32)

    raw_uvs = mat.get("uv_scale")
    uv_scale = (float(raw_uvs[0]), float(raw_uvs[1])) if isinstance(raw_uvs, Sequence) and len(raw_uvs) >= 2 else (1.0, 1.0)
    raw_uvo = mat.get("uv_offset")
    uv_offset = (float(raw_uvo[0]), float(raw_uvo[1])) if isinstance(raw_uvo, Sequence) and len(raw_uvo) >= 2 else (0.0, 0.0)

    size_xyz = np.maximum(mesh.bounds_max - mesh.bounds_min, 0.0)
    right, up, view_dir = _compute_camera_basis(size_xyz, kind, tilt_deg, yaw_deg)

    ss = max(1, int(supersample))
    buf_size = int(size) * ss
    margin = 0.04 if kind == "brush" else 0.08

    rgba_hi = _rasterize_mesh_rgba(
        mesh,
        tex_rgba,
        em_rgba,
        right=right,
        up=up,
        view_dir=view_dir,
        buf_size=buf_size,
        margin_frac=margin,
        blend_mode=blend_mode,
        alpha_cutoff=alpha_cutoff,
        mat_alpha=mat_alpha,
        tint_rgb=tint_rgb,
        em_color=em_color,
        uv_scale=uv_scale,
        uv_offset=uv_offset,
    )

    # Safety fallback 1: if edge-on planar geometry collapsed to zero screen area, retry with 35 deg iso view.
    if float(rgba_hi[:, :, 3].max()) < 0.05 and tilt_deg is None and yaw_deg is None:
        r_iso, u_iso, v_iso = _compute_camera_basis(size_xyz, "prop", 35.0, -32.0)
        rgba_hi = _rasterize_mesh_rgba(
            mesh,
            tex_rgba,
            em_rgba,
            right=r_iso,
            up=u_iso,
            view_dir=v_iso,
            buf_size=buf_size,
            margin_frac=margin,
            blend_mode=blend_mode,
            alpha_cutoff=alpha_cutoff,
            mat_alpha=mat_alpha,
            tint_rgb=tint_rgb,
            em_color=em_color,
            uv_scale=uv_scale,
            uv_offset=uv_offset,
        )
        right, up, view_dir = r_iso, u_iso, v_iso

    # Safety fallback 2: if a strict cutout/transparent alpha discarded nearly every pixel
    # (e.g. an atlas channel encoding smoothness instead of opacity), retry with opaque!
    if float(rgba_hi[:, :, 3].max()) < 0.05 and blend_mode != "opaque":
        rgba_hi = _rasterize_mesh_rgba(
            mesh,
            tex_rgba,
            em_rgba,
            right=right,
            up=up,
            view_dir=view_dir,
            buf_size=buf_size,
            margin_frac=margin,
            blend_mode="opaque",
            alpha_cutoff=0.0,
            mat_alpha=1.0,
            tint_rgb=tint_rgb,
            em_color=em_color,
            uv_scale=uv_scale,
            uv_offset=uv_offset,
        )

    return _downsample_premultiplied(rgba_hi, ss)


def _save_png_atomic(img: Image.Image, dest: Path) -> None:
    save_png_atomic(img, dest, compress_level=6)


def _lookup_catalog_item(
    theme_packs_root: Path,
    theme_id: str,
    kind: str,
    item_id: str,
) -> dict[str, Any] | None:
    norm_kind = "brushes" if kind in ("brush", "brushes") else "props"
    id_key = "brush_id" if norm_kind == "brushes" else "prop_id"
    ckey = (str(theme_packs_root), theme_id, norm_kind)
    idx = _CATALOG_CACHE.get(ckey)
    if idx is None:
        cat_path = theme_packs_root / theme_id / "catalogs" / f"{norm_kind}.json"
        if not cat_path.is_file():
            return None
        items = json.loads(cat_path.read_text("utf-8"))
        idx = {str(it.get(id_key)): it for it in items if it.get(id_key)}
        _CATALOG_CACHE[ckey] = idx
    return idx.get(item_id)


def render_arkm_item(
    theme_id: str,
    item_id: str,
    *,
    kind: str = "prop",
    item_meta: Mapping[str, Any] | None = None,
    theme_packs_root: Path | str = DEFAULT_THEME_PACKS_ROOT,
    out_root: Path | str = DEFAULT_THUMBS_OUT_ROOT,
    out_path: Path | str | None = None,
    size: int = 96,
    supersample: int = 2,
    force: bool = False,
) -> Path:
    """Render (or return cached) 96x96 PNG thumbnail for a single theme brush or prop.

    Designed for lazy server-side fallback in `server.py` / `preview_assets.py`.
    """
    norm_kind = "brush" if kind in ("brush", "brushes") else "prop"
    packs_root = Path(theme_packs_root)
    dest = (
        Path(out_path)
        if out_path is not None
        else (
            brush_thumb_path(out_root, theme_id, item_id)
            if norm_kind == "brush"
            else prop_thumb_path(out_root, theme_id, item_id)
        )
    )
    if not force and dest.is_file() and dest.stat().st_size > 0:
        return dest

    meta = dict(item_meta) if item_meta is not None else _lookup_catalog_item(packs_root, theme_id, norm_kind, item_id)
    if not meta:
        raise FileNotFoundError(f"Catalog item not found: {theme_id}/{norm_kind}/{item_id}")

    theme_dir = packs_root / theme_id
    mesh_rel = meta.get("mesh_path")
    if not mesh_rel:
        raise ValueError(f"Catalog item missing mesh_path: {theme_id}/{norm_kind}/{item_id}")

    img = render_arkm_to_image(
        theme_dir / mesh_rel,
        meta.get("material") or meta.get("surface") or {},
        asset_root=theme_dir,
        kind=norm_kind,
        size=size,
        supersample=supersample,
    )
    _save_png_atomic(img, dest)
    return dest


def _render_theme_worker(
    args: tuple[str, str, str, str, int, int, bool]
) -> dict[str, Any]:
    theme_id, packs_root_s, out_root_s, kinds_s, size, supersample, skip_existing = args
    packs_root = Path(packs_root_s)
    out_root = Path(out_root_s)
    theme_dir = packs_root / theme_id

    t0 = time.monotonic()
    rendered = 0
    skipped = 0
    errors: list[str] = []

    kinds = ("brushes", "props") if kinds_s == "all" else (kinds_s,)
    for cat_kind in kinds:
        cat_path = theme_dir / "catalogs" / f"{cat_kind}.json"
        if not cat_path.is_file():
            continue
        items = json.loads(cat_path.read_text("utf-8"))
        norm_kind = "brush" if cat_kind == "brushes" else "prop"
        id_key = "brush_id" if cat_kind == "brushes" else "prop_id"

        for it in items:
            item_id = str(it.get(id_key) or "").strip()
            mesh_rel = it.get("mesh_path")
            if not item_id or not mesh_rel:
                continue
            dest = (
                brush_thumb_path(out_root, theme_id, item_id)
                if norm_kind == "brush"
                else prop_thumb_path(out_root, theme_id, item_id)
            )
            if skip_existing and dest.is_file() and dest.stat().st_size > 0:
                skipped += 1
                continue
            try:
                img = render_arkm_to_image(
                    theme_dir / mesh_rel,
                    it.get("material") or it.get("surface") or {},
                    asset_root=theme_dir,
                    kind=norm_kind,
                    size=size,
                    supersample=supersample,
                )
                _save_png_atomic(img, dest)
                rendered += 1
            except Exception as exc:
                errors.append(f"{theme_id}/{cat_kind}/{item_id}: {exc}")

    return {
        "theme_id": theme_id,
        "rendered": rendered,
        "skipped": skipped,
        "errors": errors,
        "elapsed_s": round(time.monotonic() - t0, 3),
    }


def _select_themes(
    all_themes: list[str],
    *,
    themes_csv: str | None,
    theme_range: str | None,
    shard: str | None,
) -> list[str]:
    if themes_csv:
        wanted = [x.strip() for x in themes_csv.split(",") if x.strip()]
        valid = set(all_themes)
        missing = [x for x in wanted if x not in valid]
        if missing:
            raise ValueError(f"Unknown theme(s): {missing}")
        return wanted
    if theme_range:
        parts = theme_range.split(":")
        if len(parts) != 2:
            raise ValueError(f"Invalid --theme-range {theme_range!r}; expected START:END")
        s = int(parts[0]) if parts[0] else 0
        e = int(parts[1]) if parts[1] else len(all_themes)
        return all_themes[s:e]
    if shard:
        parts = shard.split("/")
        if len(parts) != 2:
            raise ValueError(f"Invalid --shard {shard!r}; expected k/N (0-indexed, e.g. 0/2, 1/2)")
        k, n = int(parts[0]), int(parts[1])
        if n <= 0 or not (0 <= k < n):
            raise ValueError(f"Invalid --shard {shard!r}: require 0 <= k < N")
        # Contiguous balanced slice partition so shard 0/2 = 0..60 (61 themes) and 1/2 = 61..120 (60 themes).
        base, rem = divmod(len(all_themes), n)
        start = k * base + min(k, rem)
        end = start + base + (1 if k < rem else 0)
        return all_themes[start:end]
    return all_themes


def build_contact_sheet(
    items: Sequence[tuple[str, Image.Image]],
    *,
    cols: int = 10,
    cell_size: int = 96,
    pad: int = 6,
    label_h: int = 14,
) -> Image.Image:
    """Compose a dark-checkerboard contact sheet PNG for visual QA inspection."""
    from PIL import ImageDraw

    if not items:
        return Image.new("RGBA", (cell_size, cell_size), (24, 28, 36, 255))
    rows = (len(items) + cols - 1) // cols
    cw = cell_size + pad
    ch = cell_size + label_h + pad
    w = cols * cw + pad
    h = rows * ch + pad
    canvas = Image.new("RGBA", (w, h), (22, 26, 34, 255))
    draw = ImageDraw.Draw(canvas)

    # Subtle 8px checkerboard tile so transparent alpha edges are clearly visible!
    checker = Image.new("RGBA", (cell_size, cell_size), (38, 43, 54, 255))
    cd = ImageDraw.Draw(checker)
    for y in range(0, cell_size, 8):
        for x in range(0, cell_size, 8):
            if ((x // 8) + (y // 8)) % 2 == 1:
                cd.rectangle([x, y, x + 7, y + 7], fill=(48, 54, 66, 255))

    for idx, (label, img) in enumerate(items):
        r, c = divmod(idx, cols)
        ox = pad + c * cw
        oy = pad + r * ch
        canvas.paste(checker, (ox, oy))
        if img.size != (cell_size, cell_size):
            img = img.resize((cell_size, cell_size), Image.Resampling.LANCZOS)
        canvas.alpha_composite(img, (ox, oy))
        draw.rectangle([ox, oy, ox + cell_size - 1, oy + cell_size - 1], outline=(72, 82, 98, 255))
        draw.text((ox + 2, oy + cell_size + 1), label[:15], fill=(220, 226, 238, 255))

    return canvas


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Orthographic top-down 3D .arkm thumbnail generator")
    parser.add_argument("--theme-packs", type=Path, default=DEFAULT_THEME_PACKS_ROOT)
    parser.add_argument("--out", type=Path, default=DEFAULT_THUMBS_OUT_ROOT)
    parser.add_argument("--kind", choices=("all", "brushes", "props"), default="all")
    parser.add_argument("--shard", type=str, default=None, help="0-indexed shard k/N (e.g. 0/2, 1/2)")
    parser.add_argument("--theme-range", type=str, default=None, help="Half-open theme slice START:END (e.g. 0:61)")
    parser.add_argument("--themes", type=str, default=None, help="Comma-separated theme IDs")
    parser.add_argument("--workers", type=int, default=4, help="Multiprocessing worker count")
    parser.add_argument("--size", type=int, default=96, help="Output square thumbnail size in px")
    parser.add_argument("--supersample", type=int, default=2, help="SSAA factor (1 or 2)")
    parser.add_argument("--force", action="store_true", help="Overwrite existing thumbnails")
    args = parser.parse_args(argv)

    all_themes = list_catalog_themes(args.theme_packs)
    selected = _select_themes(
        all_themes,
        themes_csv=args.themes,
        theme_range=args.theme_range,
        shard=args.shard,
    )
    if not selected:
        print("[arkm_thumb] No themes selected.", flush=True)
        return 0

    t0 = time.monotonic()
    jobs = [
        (tid, str(args.theme_packs), str(args.out), args.kind, args.size, args.supersample, not args.force)
        for tid in selected
    ]
    total_rendered = 0
    total_skipped = 0
    all_errors: list[str] = []

    workers = max(1, min(int(args.workers), len(jobs)))
    if workers == 1:
        for j in jobs:
            res = _render_theme_worker(j)
            total_rendered += res["rendered"]
            total_skipped += res["skipped"]
            all_errors.extend(res["errors"])
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_render_theme_worker, j) for j in jobs]
            done_cnt = 0
            for fut in as_completed(futs):
                res = fut.result()
                done_cnt += 1
                total_rendered += res["rendered"]
                total_skipped += res["skipped"]
                all_errors.extend(res["errors"])
                if done_cnt % 10 == 0 or done_cnt == len(jobs):
                    print(
                        f"[arkm_thumb] {done_cnt}/{len(jobs)} themes done "
                        f"(rendered={total_rendered}, skipped={total_skipped}, errors={len(all_errors)}, "
                        f"elapsed={time.monotonic() - t0:.1f}s)",
                        flush=True,
                    )

    elapsed = time.monotonic() - t0
    summary = {
        "themes": len(selected),
        "first_theme": selected[0],
        "last_theme": selected[-1],
        "rendered": total_rendered,
        "skipped": total_skipped,
        "errors": len(all_errors),
        "elapsed_s": round(elapsed, 2),
        "out": str(args.out),
    }
    print(f"[arkm_thumb] DONE {json.dumps(summary, ensure_ascii=False)}", flush=True)
    if all_errors:
        for e in all_errors[:20]:
            print(f"  ERROR: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
