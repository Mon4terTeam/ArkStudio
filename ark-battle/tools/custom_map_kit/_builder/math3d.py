"""Pure-Python 3D vector, orthonormal basis, and tile-coordinate math helpers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import math
from typing import Any

from custom_map_kit.schema import _clean_float

Vec2Like = Sequence[float]
Vec3Like = Sequence[float]
CoordLike = tuple[int, int] | Sequence[int] | Mapping[str, int]


def _vec2(values: Vec2Like, name: str = "vec2", digits: int = 6) -> list[float]:
    seq = list(values)
    if len(seq) != 2:
        raise ValueError(f"{name} must have 2 elements, got {len(seq)}")
    return [_clean_float(seq[0], digits), _clean_float(seq[1], digits)]


def _vec3(values: Vec3Like, name: str = "vec3", digits: int = 6) -> list[float]:
    seq = list(values)
    if len(seq) != 3:
        raise ValueError(f"{name} must have 3 elements, got {len(seq)}")
    return [
        _clean_float(seq[0], digits),
        _clean_float(seq[1], digits),
        _clean_float(seq[2], digits),
    ]


def _rgba4(values: Sequence[float], name: str = "rgba", digits: int = 4) -> list[float]:
    seq = list(values)
    if len(seq) == 3:
        seq.append(1.0)
    if len(seq) != 4:
        raise ValueError(f"{name} must have 3 (RGB) or 4 (RGBA) elements, got {len(seq)}")
    return [_clean_float(x, digits) for x in seq]


def _normalize_coord(coord: CoordLike) -> list[int]:
    if isinstance(coord, Mapping):
        if "row" not in coord or "col" not in coord:
            raise ValueError(f"Coordinate mapping must contain 'row' and 'col': {coord!r}")
        return [int(coord["row"]), int(coord["col"])]
    seq = list(coord)
    if len(seq) != 2:
        raise ValueError(f"Coordinate must be a 2-element (row, col) pair, got {coord!r}")
    return [int(seq[0]), int(seq[1])]


def dot3(a: Vec3Like, b: Vec3Like) -> float:
    return float(a[0]) * float(b[0]) + float(a[1]) * float(b[1]) + float(a[2]) * float(b[2])


def cross3(a: Vec3Like, b: Vec3Like) -> tuple[float, float, float]:
    ax, ay, az = float(a[0]), float(a[1]), float(a[2])
    bx, by, bz = float(b[0]), float(b[1]), float(b[2])
    return (
        ay * bz - az * by,
        az * bx - ax * bz,
        ax * by - ay * bx,
    )


def normalize3(
    v: Vec3Like,
    fallback: tuple[float, float, float] = (0.0, 0.0, 1.0),
) -> tuple[float, float, float]:
    x, y, z = float(v[0]), float(v[1]), float(v[2])
    length = math.sqrt(x * x + y * y + z * z)
    if not math.isfinite(length) or length <= 1e-8:
        return fallback
    return (x / length, y / length, z / length)


def euler_deg_to_basis(
    euler_deg: Vec3Like,
) -> tuple[list[float], list[float], list[float]]:
    """Compute orthonormal ``(right, up, forward)`` basis from Unity ZXY Euler angles (deg)."""
    ex, ey, ez = _vec3(euler_deg, "euler_deg")
    rx = math.radians(ex)
    ry = math.radians(ey)
    rz = math.radians(ez)
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)

    right = [
        _clean_float(cy * cz + sy * sx * sz),
        _clean_float(cx * sz),
        _clean_float(-sy * cz + cy * sx * sz),
    ]
    up = [
        _clean_float(-cy * sz + sy * sx * cz),
        _clean_float(cx * cz),
        _clean_float(sy * sz + cy * sx * cz),
    ]
    forward = [
        _clean_float(sy * cx),
        _clean_float(-sx),
        _clean_float(cy * cx),
    ]
    return right, up, forward


def build_light_basis(
    forward: Vec3Like | None = None,
    *,
    right: Vec3Like | None = None,
    up: Vec3Like | None = None,
    euler_deg: Vec3Like | None = None,
) -> tuple[list[float], list[float], list[float]]:
    """Compute an orthonormal ``(right, up, forward)`` basis matching ``ark_scene_realtime_lights.hlsl``."""
    if euler_deg is not None:
        return euler_deg_to_basis(euler_deg)

    if right is not None and up is not None:
        r = normalize3(_vec3(right, "right"), fallback=(1.0, 0.0, 0.0))
        u_in = _vec3(up, "up")
        proj = dot3(u_in, r)
        u_ortho = (u_in[0] - proj * r[0], u_in[1] - proj * r[1], u_in[2] - proj * r[2])
        u_len = math.sqrt(dot3(u_ortho, u_ortho))
        if not math.isfinite(u_len) or u_len <= 1e-6:
            ref = (0.0, 0.0, -1.0) if abs(r[2]) < 0.99 else (0.0, 1.0, 0.0)
            u = normalize3(cross3(ref, r), fallback=(0.0, 1.0, 0.0))
        else:
            u = (u_ortho[0] / u_len, u_ortho[1] / u_len, u_ortho[2] / u_len)
        f = normalize3(cross3(r, u), fallback=(0.0, 0.0, 1.0))
        return (
            [_clean_float(c) for c in r],
            [_clean_float(c) for c in u],
            [_clean_float(c) for c in f],
        )

    f = normalize3(
        _vec3(forward, "forward") if forward is not None else (0.0, 0.0, 1.0),
        fallback=(0.0, 0.0, 1.0),
    )

    if right is not None:
        r_in = _vec3(right, "right")
        proj = dot3(r_in, f)
        r_ortho = (r_in[0] - proj * f[0], r_in[1] - proj * f[1], r_in[2] - proj * f[2])
        r_len = math.sqrt(dot3(r_ortho, r_ortho))
        if math.isfinite(r_len) and r_len > 1e-6:
            r = (r_ortho[0] / r_len, r_ortho[1] / r_len, r_ortho[2] / r_len)
            u = normalize3(cross3(f, r), fallback=(0.0, 1.0, 0.0))
            return (
                [_clean_float(c) for c in r],
                [_clean_float(c) for c in u],
                [_clean_float(c) for c in f],
            )

    if up is not None:
        u_in = _vec3(up, "up")
        proj = dot3(u_in, f)
        u_ortho = (u_in[0] - proj * f[0], u_in[1] - proj * f[1], u_in[2] - proj * f[2])
        u_len = math.sqrt(dot3(u_ortho, u_ortho))
        if math.isfinite(u_len) and u_len > 1e-6:
            u = (u_ortho[0] / u_len, u_ortho[1] / u_len, u_ortho[2] / u_len)
            r = normalize3(cross3(u, f), fallback=(1.0, 0.0, 0.0))
            return (
                [_clean_float(c) for c in r],
                [_clean_float(c) for c in u],
                [_clean_float(c) for c in f],
            )

    up_ref = (0.0, 1.0, 0.0) if abs(f[2]) >= 0.99 else (0.0, 0.0, -1.0)
    r = normalize3(cross3(up_ref, f), fallback=(1.0, 0.0, 0.0))
    u = normalize3(cross3(f, r), fallback=(0.0, 1.0, 0.0))
    return (
        [_clean_float(c) for c in r],
        [_clean_float(c) for c in u],
        [_clean_float(c) for c in f],
    )


def tile_to_world(
    row: float,
    col: float,
    grid_height: int,
    grid_width: int,
    *,
    z: float = -2.0,
) -> list[float]:
    """Convert grid ``(row, col)`` to Arknights battle-space ``[x, y, z]`` (``-Z`` is UP)."""
    center_col = (float(grid_width) - 1.0) * 0.5
    center_row = (float(grid_height) - 1.0) * 0.5
    return [
        _clean_float(float(col) - center_col, 4),
        _clean_float(float(row) - center_row, 4),
        _clean_float(z, 4),
    ]


__all__ = [
    "CoordLike",
    "Vec2Like",
    "Vec3Like",
    "_normalize_coord",
    "_rgba4",
    "_vec2",
    "_vec3",
    "build_light_basis",
    "cross3",
    "dot3",
    "euler_deg_to_basis",
    "normalize3",
    "tile_to_world",
]
