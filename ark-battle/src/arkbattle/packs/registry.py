"""Thread-safe multi-root PackRegistry with ID, path, and capability (`provides`) indexing."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path
import threading

from arkbattle.packs.loader import load_pack_file
from arkbattle.packs.schema import PackError, PackRecord

_ARK_BATTLE_ROOT = Path(__file__).resolve().parents[3]
_REPO_ROOT = _ARK_BATTLE_ROOT.parent

_SKIP_DIR_NAMES: frozenset[str] = frozenset(
    {
        "__pycache__",
        ".git",
        "node_modules",
        "state",
        "dist",
        "build",
    }
)


def default_pack_roots(ark_battle_root: Path = _ARK_BATTLE_ROOT) -> list[Path]:
    """Canonical pack discovery directories in deterministic priority order."""
    root = Path(ark_battle_root).resolve()
    return [
        root / "packs",
        root / "custom_units" / "exports",
        root / "custom_units",
    ]


class PackRegistry:
    """Discovers and indexes Packs (`ark-pack-v1`) and custom manifests (`ark-custom-manifest-v2`)."""

    def __init__(
        self,
        *,
        roots: Sequence[Path] | None = None,
        repo_root: Path = _REPO_ROOT,
        auto_discover: bool = True,
    ) -> None:
        self._lock = threading.RLock()
        self.repo_root = Path(repo_root).resolve()
        self.roots: list[Path] = [Path(r).resolve() for r in (roots if roots is not None else default_pack_roots())]
        self._by_id: dict[str, PackRecord] = {}
        self._by_path: dict[Path, PackRecord] = {}
        self._by_capability: dict[str, list[PackRecord]] = {}
        self._load_errors: list[tuple[str, str]] = []
        if auto_discover:
            self.reload()

    @classmethod
    def default(cls, *, extra_roots: Sequence[Path] = ()) -> PackRegistry:
        roots = [*default_pack_roots(), *(Path(r).resolve() for r in extra_roots)]
        return cls(roots=roots, repo_root=_REPO_ROOT, auto_discover=True)

    @property
    def load_errors(self) -> list[tuple[str, str]]:
        with self._lock:
            return list(self._load_errors)

    def _iter_root_pack_files(self, root: Path) -> Iterable[Path]:
        if not root.is_dir():
            return []
        explicit_packs: list[Path] = []
        manifests: list[Path] = []
        for p in sorted(root.rglob("*.json")):
            if not p.is_file():
                continue
            rel_parts = p.relative_to(root).parts
            if any(part.startswith(".") or part in _SKIP_DIR_NAMES for part in rel_parts[:-1]):
                continue
            name = p.name
            if name.startswith("."):
                continue
            if name == "pack.json" or name.endswith(".pack.json"):
                explicit_packs.append(p.resolve())
            elif name.endswith(".manifest.json"):
                manifests.append(p.resolve())
        return [*explicit_packs, *manifests]

    def reload(self) -> None:
        with self._lock:
            self._by_id.clear()
            self._by_path.clear()
            self._by_capability.clear()
            self._load_errors.clear()

            seen_files: set[Path] = set()
            for root in self.roots:
                for fp in self._iter_root_pack_files(root):
                    if fp in seen_files:
                        continue
                    seen_files.add(fp)
                    try:
                        rec = load_pack_file(fp, repo_root=self.repo_root)
                    except PackError as exc:
                        self._load_errors.append((str(fp), str(exc)))
                        continue
                    self._register_locked(rec, allow_replace_manifest=True)

    def _register_locked(self, pack: PackRecord, *, allow_replace_manifest: bool = False) -> None:
        existing = self._by_id.get(pack.id)
        if existing is not None:
            # Explicit `.pack.json` takes precedence over an implicit `.manifest.json` sharing the same ID
            if allow_replace_manifest and existing.source_format == "manifest" and pack.source_format == "pack":
                self._remove_capability_entries_locked(existing.id)
            elif existing.source_path == pack.source_path:
                self._remove_capability_entries_locked(existing.id)
            else:
                # Keep first registered (deterministic priority) and record diagnostic
                if pack.source_path is not None:
                    self._by_path[pack.source_path.resolve()] = pack
                return

        self._by_id[pack.id] = pack
        if pack.source_path is not None:
            self._by_path[pack.source_path.resolve()] = pack
        for cap in pack.provides:
            lst = self._by_capability.setdefault(cap, [])
            if not any(x.id == pack.id for x in lst):
                lst.append(pack)

    def _remove_capability_entries_locked(self, pack_id: str) -> None:
        for cap in list(self._by_capability.keys()):
            kept = [p for p in self._by_capability[cap] if p.id != pack_id]
            if kept:
                self._by_capability[cap] = kept
            else:
                del self._by_capability[cap]

    def register(self, pack: PackRecord, *, replace: bool = True) -> PackRecord:
        with self._lock:
            if replace and pack.id in self._by_id:
                self._remove_capability_entries_locked(pack.id)
                del self._by_id[pack.id]
            self._register_locked(pack, allow_replace_manifest=True)
            return pack

    def register_file(self, path: str | Path) -> PackRecord:
        rec = load_pack_file(path, repo_root=self.repo_root)
        return self.register(rec, replace=True)

    def _try_resolve_path(self, raw: str | Path) -> Path | None:
        p = Path(raw)
        candidates = [p] if p.is_absolute() else [self.repo_root / p, _ARK_BATTLE_ROOT / p, p]
        for cand in candidates:
            try:
                resolved = cand.resolve()
            except OSError:
                continue
            if resolved.is_file():
                return resolved
        return None

    def get(self, ref: str | Path, *, load_unregistered_path: bool = True) -> PackRecord | None:
        """Resolve a pack by exact ID, registered file path, or (optionally) an ad-hoc file path."""
        with self._lock:
            if isinstance(ref, str):
                s = ref.strip()
                if not s:
                    return None
                if s in self._by_id:
                    return self._by_id[s]

            resolved_path = self._try_resolve_path(ref)
            if resolved_path is not None:
                if resolved_path in self._by_path:
                    return self._by_path[resolved_path]
                if load_unregistered_path:
                    rec = load_pack_file(resolved_path, repo_root=self.repo_root)
                    # Cache by path only (do not silently clobber registered IDs)
                    self._by_path[resolved_path] = rec
                    if rec.id not in self._by_id:
                        self._register_locked(rec)
                    return rec
            return None

    def find_by_capability(self, capability: str) -> list[PackRecord]:
        with self._lock:
            matches = list(self._by_capability.get(capability, ()))
        matches.sort(key=lambda p: (0 if p.kind == "mechanic" else 1, -p.priority, p.id))
        return matches

    def list_packs(
        self,
        *,
        kind: str | None = None,
        mode: str | None = None,
        tag: str | None = None,
    ) -> list[PackRecord]:
        with self._lock:
            items = list(self._by_id.values())
        out: list[PackRecord] = []
        for p in items:
            if kind and p.kind != kind:
                continue
            if mode and not p.supports_mode(mode):
                continue
            if tag and tag not in p.tags:
                continue
            out.append(p)
        out.sort(key=lambda p: (-p.priority, p.kind, p.id))
        return out
