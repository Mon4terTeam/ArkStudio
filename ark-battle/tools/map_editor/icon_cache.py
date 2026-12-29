#!/usr/bin/env python3
"""Thread-safe Lazy & Batch Official Icon Extractor for Arknights PC 2.8.01 Bundles.

Extracts verbatim official square icons directly from local PC 2.8.01 client
``StreamingAssets/AB/Windows`` bundles using ``arkstudio``'s native LZ4AK codec:
  - ``enemies``   : ``spritepack/icon_enemies_*.ab``  (1,874 official enemy portraits)
  - ``traps``     : ``spritepack/ui_char_avatar_*.ab`` (``trap_*`` sprites, 597 official trap icons)
  - ``operators`` : ``spritepack/ui_char_avatar_*.ab`` (``char_*`` & ``token_*`` avatars)

Disk cache layout (never writes to ``/tmp``):
  ``ark-battle/state/editor-cache/icons/{enemies,traps,operators}/{id}.png``
  ``ark-battle/state/editor-cache/icons/sprite_index.json``

CLI usage (batch pre-warm):
  ``ark-battle/.venv/bin/python ark-battle/tools/map_editor/icon_cache.py --kinds enemies traps operators --workers 4``
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
from typing import Any, Literal, Sequence

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[3]
ARK_BATTLE_ROOT = REPO_ROOT / "ark-battle"
SRC_DIR = ARK_BATTLE_ROOT / "src"
TOOLS_DIR = ARK_BATTLE_ROOT / "tools"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from map_editor._paths import (
    ARK_BATTLE_ROOT,
    DEFAULT_ICONS_CACHE_ROOT,
    REPO_ROOT,
    SRC_DIR,
    TOOLS_DIR,
)
from map_editor.io_utils import save_png_atomic, write_json_atomic

IconKind = Literal["enemies", "traps", "operators"]
VALID_ICON_KINDS: tuple[IconKind, ...] = ("enemies", "traps", "operators")

INDEX_FILENAME = "sprite_index.json"
INDEX_SCHEMA_VERSION = 2

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_\-\.#@]+$")
_UNITYPY_LOCK = threading.Lock()
_UNITYPY_MOD: Any = None


def resolve_client_ab_root(explicit: Path | str | None = None) -> Path:
    """Locate the local PC 2.8.01 ``StreamingAssets/AB/Windows`` root directory."""
    from arkstudio.core.runtime_paths import resolve_client_ab_root as _resolve_ab

    resolved = _resolve_ab(explicit, platform="Windows")
    if resolved is not None and (resolved / "spritepack").is_dir():
        return resolved
    raise FileNotFoundError(
        "Unable to locate Arknights PC 2.8.01 AB/Windows spritepack directory. "
        "Configure your client with `ark-battle setup --client <path>`, or set "
        "`ARKSTUDIO_CLIENT_DIR` / `ARKSTUDIO_AB_ROOT`."
    )


def _get_unitypy() -> Any:
    """Load UnityPy configured with Hypergryph's native ``liblz4ak_native.so`` codec."""
    global _UNITYPY_MOD
    if _UNITYPY_MOD is not None:
        return _UNITYPY_MOD
    with _UNITYPY_LOCK:
        if _UNITYPY_MOD is not None:
            return _UNITYPY_MOD
        from arkbattle._runtime_bridge import configure_reader

        _UNITYPY_MOD = configure_reader(ARK_BATTLE_ROOT / "dependencies")
        return _UNITYPY_MOD


def _classify_avatar_sprite(name_lower: str) -> IconKind | None:
    if name_lower.startswith("trap_"):
        return "traps"
    if name_lower.startswith(("char_", "token_")):
        return "operators"
    return None


def _sanitize_entity_id(entity_id: str) -> str | None:
    s = str(entity_id or "").strip()
    if s.lower().endswith(".png"):
        s = s[:-4]
    if not s or "/" in s or "\\" in s or ".." in s:
        return None
    if not _SAFE_ID_RE.match(s):
        return None
    return s


def _save_png_atomic(img: Image.Image, dest: Path, *, max_dim: int = 128) -> Path:
    return save_png_atomic(img, dest, max_dim=max_dim, rgba=True, optimize=False)


def _extract_bundle_worker(
    args: tuple[str, str, list[str], str, int, bool],
) -> dict[str, Any]:
    """Process-pool worker: open a single spritepack ``.ab`` ONCE and extract all matching icons."""
    ab_path_str, rel_path, wanted_kinds, cache_root_str, max_dim, force = args
    ab_path = Path(ab_path_str)
    cache_root = Path(cache_root_str)
    wanted_set = set(wanted_kinds)
    is_enemy_pack = ab_path.name.startswith("icon_enemies_")

    UnityPy = _get_unitypy()
    env = UnityPy.load(str(ab_path))

    counts: dict[str, int] = {k: 0 for k in wanted_kinds}
    skipped: dict[str, int] = {k: 0 for k in wanted_kinds}
    index_entries: dict[str, dict[str, dict[str, str]]] = {k: {} for k in VALID_ICON_KINDS}
    errors: list[str] = []

    for obj in env.objects:
        if obj.type.name != "Sprite":
            continue
        try:
            data = obj.read()
            name = str(getattr(data, "m_Name", "") or "").strip()
            if not name:
                continue
            low = name.lower()
            kind: IconKind | None = "enemies" if is_enemy_pack else _classify_avatar_sprite(low)
            if kind is None:
                continue
            index_entries[kind][low] = {"sprite": name, "ab": rel_path}
            if kind not in wanted_set:
                continue

            out_path = cache_root / kind / f"{name}.png"
            if not force and out_path.is_file() and out_path.stat().st_size > 0:
                skipped[kind] += 1
                continue

            img = data.image
            if img is None or img.width <= 0 or img.height <= 0:
                errors.append(f"{rel_path}:{name}: empty sprite image")
                continue
            _save_png_atomic(img, out_path, max_dim=max_dim)
            counts[kind] += 1
        except Exception as exc:
            errors.append(f"{rel_path}: {exc}")

    return {
        "rel_path": rel_path,
        "written": counts,
        "skipped": skipped,
        "index_entries": index_entries,
        "errors": errors,
    }


class IconCache:
    """Thread-safe lazy + batch official Arknights icon extractor and disk cache."""

    def __init__(
        self,
        *,
        cache_root: Path | str = DEFAULT_ICONS_CACHE_ROOT,
        ab_root: Path | str | None = None,
        max_dim: int = 128,
    ) -> None:
        self.cache_root = Path(cache_root).resolve()
        self._explicit_ab_root = Path(ab_root).resolve() if ab_root is not None else None
        self._ab_root: Path | None = None
        self.max_dim = int(max_dim)
        self._lock = threading.RLock()
        self._index: dict[str, dict[str, dict[str, str]]] | None = None

        for kind in VALID_ICON_KINDS:
            (self.cache_root / kind).mkdir(parents=True, exist_ok=True)

    @property
    def ab_root(self) -> Path:
        if self._ab_root is None:
            self._ab_root = resolve_client_ab_root(self._explicit_ab_root)
        return self._ab_root

    @property
    def index_path(self) -> Path:
        return self.cache_root / INDEX_FILENAME

    def _scan_sprite_index(self) -> dict[str, dict[str, dict[str, str]]]:
        UnityPy = _get_unitypy()
        sp_dir = self.ab_root / "spritepack"
        idx: dict[str, dict[str, dict[str, str]]] = {k: {} for k in VALID_ICON_KINDS}

        for ab_path in sorted(sp_dir.glob("icon_enemies_*.ab")):
            rel = ab_path.relative_to(self.ab_root).as_posix()
            env = UnityPy.load(str(ab_path))
            for obj in env.objects:
                if obj.type.name != "Sprite":
                    continue
                d = obj.read()
                nm = str(getattr(d, "m_Name", "") or "").strip()
                if nm:
                    idx["enemies"][nm.lower()] = {"sprite": nm, "ab": rel}

        for ab_path in sorted(sp_dir.glob("ui_char_avatar_*.ab")):
            rel = ab_path.relative_to(self.ab_root).as_posix()
            env = UnityPy.load(str(ab_path))
            for obj in env.objects:
                if obj.type.name != "Sprite":
                    continue
                d = obj.read()
                nm = str(getattr(d, "m_Name", "") or "").strip()
                if not nm:
                    continue
                low = nm.lower()
                kind = _classify_avatar_sprite(low)
                if kind is not None:
                    idx[kind][low] = {"sprite": nm, "ab": rel}

        return idx

    def _write_index_locked(self, idx: dict[str, dict[str, dict[str, str]]]) -> None:
        payload = {
            "schema_version": INDEX_SCHEMA_VERSION,
            "counts": {k: len(idx.get(k) or {}) for k in VALID_ICON_KINDS},
            "entries": idx,
        }
        write_json_atomic(self.index_path, payload, indent=None)

    def load_or_build_index(self, *, force_rebuild: bool = False) -> dict[str, dict[str, dict[str, str]]]:
        with self._lock:
            if self._index is not None and not force_rebuild:
                return self._index
            if not force_rebuild and self.index_path.is_file():
                try:
                    raw = json.loads(self.index_path.read_text(encoding="utf-8"))
                    if (
                        isinstance(raw, dict)
                        and raw.get("schema_version") == INDEX_SCHEMA_VERSION
                        and isinstance(raw.get("entries"), dict)
                        and all(k in raw["entries"] for k in VALID_ICON_KINDS)
                    ):
                        self._index = raw["entries"]
                        return self._index
                except Exception:
                    pass
            idx = self._scan_sprite_index()
            self._write_index_locked(idx)
            self._index = idx
            return idx

    def _resolve_sprite_entry(
        self,
        kind: IconKind,
        safe_id: str,
        idx: dict[str, dict[str, dict[str, str]]],
    ) -> dict[str, str] | None:
        table = idx.get(kind) or {}
        low = safe_id.lower()
        if low in table:
            return table[low]

        # Strip optional `#...` skin tag
        if "#" in low:
            base = low.split("#", 1)[0]
            if base in table:
                return table[base]

        # Strip numeric variant suffix (e.g. enemy_1007_slime_2 -> enemy_1007_slime)
        if "_" in low:
            head, tail = low.rsplit("_", 1)
            if tail.isdigit() and head in table:
                return table[head]

        # Operator avatars sometimes only exist with `_1` / `_2` skin suffix
        if kind == "operators":
            for suffix in ("_1", "_2", "_b"):
                cand = f"{low}{suffix}"
                if cand in table:
                    return table[cand]
        return None

    def has_icon(self, kind: IconKind, entity_id: str) -> bool:
        if kind not in VALID_ICON_KINDS:
            return False
        safe_id = _sanitize_entity_id(entity_id)
        if not safe_id:
            return False
        if (self.cache_root / kind / f"{safe_id}.png").is_file():
            return True
        idx = self.load_or_build_index()
        return self._resolve_sprite_entry(kind, safe_id, idx) is not None

    def list_available_ids(self, kind: IconKind) -> list[str]:
        if kind not in VALID_ICON_KINDS:
            raise ValueError(f"Invalid icon kind: {kind!r}")
        idx = self.load_or_build_index()
        return sorted(entry["sprite"] for entry in (idx.get(kind) or {}).values())

    def get_icon_path(self, kind: IconKind, entity_id: str) -> Path | None:
        """Return cached PNG path for an enemy, trap, or operator, extracting lazily on miss."""
        if kind not in VALID_ICON_KINDS:
            return None
        safe_id = _sanitize_entity_id(entity_id)
        if not safe_id:
            return None

        direct = self.cache_root / kind / f"{safe_id}.png"
        if direct.is_file() and direct.stat().st_size > 0:
            return direct

        with self._lock:
            if direct.is_file() and direct.stat().st_size > 0:
                return direct
            idx = self.load_or_build_index()
            entry = self._resolve_sprite_entry(kind, safe_id, idx)
            if entry is None:
                return None

            target_sprite = entry["sprite"]
            canonical_path = self.cache_root / kind / f"{target_sprite}.png"
            if canonical_path.is_file() and canonical_path.stat().st_size > 0:
                return canonical_path

            ab_path = self.ab_root / entry["ab"]
            if not ab_path.is_file():
                return None

            UnityPy = _get_unitypy()
            env = UnityPy.load(str(ab_path))
            target_low = target_sprite.lower()
            for obj in env.objects:
                if obj.type.name != "Sprite":
                    continue
                d = obj.read()
                nm = str(getattr(d, "m_Name", "") or "").strip()
                if nm.lower() == target_low:
                    img = d.image
                    if img is None or img.width <= 0 or img.height <= 0:
                        return None
                    return _save_png_atomic(img, canonical_path, max_dim=self.max_dim)
        return None

    def prewarm(
        self,
        *,
        kinds: Sequence[IconKind] = VALID_ICON_KINDS,
        workers: int = 4,
        force: bool = False,
    ) -> dict[str, Any]:
        """Batch-extract all official icons for the requested kinds in parallel."""
        t0 = time.monotonic()
        norm_kinds: list[IconKind] = []
        for k in kinds:
            ks = str(k).strip().lower()
            if ks not in VALID_ICON_KINDS:
                raise ValueError(f"Unsupported icon kind: {k!r}")
            if ks not in norm_kinds:
                norm_kinds.append(ks)  # type: ignore[arg-type]

        sp_dir = self.ab_root / "spritepack"
        jobs: list[tuple[str, str, list[str], str, int, bool]] = []
        if "enemies" in norm_kinds:
            for ab_path in sorted(sp_dir.glob("icon_enemies_*.ab")):
                rel = ab_path.relative_to(self.ab_root).as_posix()
                jobs.append((str(ab_path), rel, ["enemies"], str(self.cache_root), self.max_dim, bool(force)))

        avatar_kinds = [k for k in ("traps", "operators") if k in norm_kinds]
        if avatar_kinds:
            for ab_path in sorted(sp_dir.glob("ui_char_avatar_*.ab")):
                rel = ab_path.relative_to(self.ab_root).as_posix()
                jobs.append((str(ab_path), rel, avatar_kinds, str(self.cache_root), self.max_dim, bool(force)))

        written: dict[str, int] = {k: 0 for k in norm_kinds}
        skipped: dict[str, int] = {k: 0 for k in norm_kinds}
        errors: list[str] = []

        # Merge freshly scanned entries into existing index (or build full index if all kinds included)
        merged_idx: dict[str, dict[str, dict[str, str]]] = {k: {} for k in VALID_ICON_KINDS}
        if self.index_path.is_file():
            try:
                old = json.loads(self.index_path.read_text(encoding="utf-8"))
                if isinstance(old, dict) and isinstance(old.get("entries"), dict):
                    for k in VALID_ICON_KINDS:
                        if isinstance(old["entries"].get(k), dict):
                            merged_idx[k].update(old["entries"][k])
            except Exception:
                pass

        eff_workers = max(1, min(int(workers), len(jobs) or 1))
        if eff_workers == 1:
            results = [_extract_bundle_worker(j) for j in jobs]
        else:
            results = []
            with ProcessPoolExecutor(max_workers=eff_workers) as pool:
                futs = [pool.submit(_extract_bundle_worker, j) for j in jobs]
                for fut in as_completed(futs):
                    results.append(fut.result())

        for res in results:
            for k in norm_kinds:
                written[k] += int(res["written"].get(k, 0))
                skipped[k] += int(res["skipped"].get(k, 0))
            for k in VALID_ICON_KINDS:
                merged_idx[k].update(res["index_entries"].get(k) or {})
            errors.extend(res["errors"])

        with self._lock:
            # Ensure all 3 kinds are indexed even if caller prewarmed only a subset
            if any(not merged_idx[k] for k in VALID_ICON_KINDS):
                full_idx = self._scan_sprite_index()
                for k in VALID_ICON_KINDS:
                    if not merged_idx[k]:
                        merged_idx[k] = full_idx[k]
            self._write_index_locked(merged_idx)
            self._index = merged_idx

        total_on_disk = {
            k: len(list((self.cache_root / k).glob("*.png")))
            for k in VALID_ICON_KINDS
        }
        return {
            "ok": len(errors) == 0,
            "elapsed_sec": round(time.monotonic() - t0, 2),
            "bundles_scanned": len(jobs),
            "written": written,
            "skipped": skipped,
            "on_disk": total_on_disk,
            "indexed": {k: len(merged_idx[k]) for k in VALID_ICON_KINDS},
            "errors": errors,
        }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pre-warm Arknights PC 2.8.01 official icon cache")
    parser.add_argument(
        "--kinds",
        nargs="+",
        choices=list(VALID_ICON_KINDS),
        default=list(VALID_ICON_KINDS),
        help="Icon categories to extract (default: enemies traps operators)",
    )
    parser.add_argument("--workers", type=int, default=4, help="Parallel worker count (default: 4)")
    parser.add_argument("--out", default=str(DEFAULT_ICONS_CACHE_ROOT), help="Output icons cache directory")
    parser.add_argument("--max-dim", type=int, default=128, help="Max icon edge pixels (default: 128)")
    parser.add_argument("--force", action="store_true", help="Overwrite already cached PNGs")
    args = parser.parse_args(argv)

    cache = IconCache(cache_root=args.out, max_dim=args.max_dim)
    summary = cache.prewarm(kinds=args.kinds, workers=args.workers, force=args.force)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
