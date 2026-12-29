"""Shared atomic file I/O and material path helpers for the Map Editor backend."""
from __future__ import annotations

from collections.abc import Mapping
import copy
import json
import os
from pathlib import Path
import threading
from typing import Any

from PIL import Image

from map_editor._paths import ensure_sys_paths

ensure_sys_paths()

from custom_map_kit.functional_catalog import rewrite_surface_paths  # noqa: E402


def save_png_atomic(
    img: Image.Image,
    dest: Path,
    *,
    max_dim: int = 0,
    rgba: bool = False,
    compress_level: int | None = None,
    optimize: bool | None = None,
) -> Path:
    """Atomically write ``img`` as PNG via a same-directory temp file + ``os.replace``."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    work = img.convert("RGBA") if (rgba and img.mode != "RGBA") else img
    if max_dim > 0 and (work.width > max_dim or work.height > max_dim):
        work = work.copy()
        work.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

    save_kwargs: dict[str, Any] = {"format": "PNG"}
    if compress_level is not None:
        save_kwargs["compress_level"] = int(compress_level)
    if optimize is not None:
        save_kwargs["optimize"] = bool(optimize)

    tmp = dest.parent / f".{dest.name}.{os.getpid()}.{threading.get_ident()}.tmp.png"
    try:
        work.save(tmp, **save_kwargs)
        os.replace(tmp, dest)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return dest


def write_json_atomic(path: Path, payload: Any, *, indent: int | None = 2) -> Path:
    """Atomically serialize ``payload`` as UTF-8 JSON (disallowing NaN/Infinity)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=indent, allow_nan=False) + "\n"
    tmp = path.parent / f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return path


def read_json_if_exists(path: Path, default: Any) -> Any:
    """Parse JSON file if present, else return a deep copy of ``default`` (corrupt JSON raises)."""
    if not path.is_file():
        return copy.deepcopy(default)
    return json.loads(path.read_text(encoding="utf-8"))


def absolutize_material_paths(mat: Mapping[str, Any] | None, base_dir: Path) -> dict[str, Any]:
    """Resolve all relative texture/bundle paths inside a surface material dict against ``base_dir``."""
    out = rewrite_surface_paths(mat, base_dir, keep_relative=False)
    raw_rough = out.get("roughness_path")
    if isinstance(raw_rough, str) and raw_rough.strip():
        p = Path(raw_rough.strip())
        if not p.is_absolute():
            out["roughness_path"] = str((base_dir / p).resolve())
    return out
