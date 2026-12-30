"""Permissive, future-proof data models for ArkStudio Packs (`ark-pack-v1`) and MountPlans.

Design principles:
- **Open namespaces**: ``kind``, ``modes``, ``contributions``, and ``extensions`` are open
  strings / mappings rather than closed enums, so new game modes (roguelike, co-op, custom
  audio/UI packs, etc.) plug in without schema rewrites.
- **Backward compatible**: existing ``ark-custom-manifest-v2`` files are first-class packs
  with or without an explicit ``"pack"`` header.
- **Deterministic & auditable**: every resolved launch produces an immutable ``MountPlan``
  recording the exact ordered packs, dependency edges, capabilities, diagnostics, and hash.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PACK_SCHEMA_VERSION = "ark-pack-v1"
MANIFEST_SCHEMA_VERSION = "ark-custom-manifest-v2"

_MODE_ALIASES: dict[str, str] = {
    "default": "standard",
    "project": "standard",
    "official": "standard",
    "custom": "standard",
    "cc": "crisis",
    "crisis_contract": "crisis",
    "ac": "autochess",
    "auto_chess": "autochess",
    "rogue": "roguelike",
    "is": "roguelike",
}


def normalize_mode_name(mode: str | None) -> str:
    """Normalize common mode aliases while preserving unknown custom mode names verbatim."""
    raw = str(mode or "standard").strip().lower()
    if not raw:
        return "standard"
    return _MODE_ALIASES.get(raw, raw)


@dataclass(frozen=True)
class DependencyRef:
    """A dependency declared by a pack — either a pack ID or a ``provide:<cap>`` capability."""

    target: str
    optional: bool = False
    reason: str = ""
    extra: Mapping[str, Any] = field(default_factory=dict)

    @property
    def is_capability(self) -> bool:
        return self.target.startswith("provide:")

    @property
    def capability_name(self) -> str:
        return self.target[len("provide:") :] if self.is_capability else ""

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"target": self.target}
        if self.optional:
            out["optional"] = True
        if self.reason:
            out["reason"] = self.reason
        if self.extra:
            out["extra"] = dict(self.extra)
        return out


def parse_dependency_ref(raw: Any, *, default_optional: bool = False) -> DependencyRef | None:
    """Parse a permissive dependency entry (string or dict) into a ``DependencyRef``."""
    if isinstance(raw, DependencyRef):
        return raw
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return None
        optional = default_optional
        if s.startswith("?"):
            optional = True
            s = s[1:].strip()
        if not s:
            return None
        return DependencyRef(target=s, optional=optional)
    if isinstance(raw, Mapping):
        raw_id = str(raw.get("id") or raw.get("target") or raw.get("pack") or "").strip()
        raw_cap = str(raw.get("provide") or raw.get("capability") or "").strip()
        target = raw_id or (f"provide:{raw_cap}" if raw_cap and not raw_cap.startswith("provide:") else raw_cap)
        if not target:
            return None
        optional = bool(raw.get("optional", default_optional))
        reason = str(raw.get("reason") or "").strip()
        known = {"id", "target", "pack", "provide", "capability", "optional", "reason"}
        extra = {str(k): v for k, v in raw.items() if str(k) not in known}
        return DependencyRef(target=target, optional=optional, reason=reason, extra=extra)
    return None


@dataclass(frozen=True)
class ResolutionDiagnostic:
    """Structured warning or error produced during pack resolution or conflict detection."""

    severity: str  # "error" | "warning"
    code: str
    message: str
    pack_ids: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
            "pack_ids": list(self.pack_ids),
        }


class PackError(Exception):
    """Base error for pack loading, registration, or resolution failures."""


class PackResolutionError(PackError):
    """Raised when a mount plan cannot be resolved cleanly (missing dep, cycle, conflict)."""

    def __init__(self, message: str, diagnostics: Sequence[ResolutionDiagnostic] = ()) -> None:
        super().__init__(message)
        self.diagnostics: tuple[ResolutionDiagnostic, ...] = tuple(diagnostics)


@dataclass
class PackRecord:
    """Canonical in-memory representation of any ArkStudio Pack or legacy custom manifest."""

    id: str
    schema: str = PACK_SCHEMA_VERSION
    version: str = "1.0.0"
    name: str = ""
    description: str = ""
    kind: str = "generic"
    tags: tuple[str, ...] = ()
    modes: tuple[str, ...] = ("*",)
    requires: tuple[DependencyRef, ...] = ()
    conflicts: tuple[str, ...] = ()
    overrides: tuple[str, ...] = ()
    provides: tuple[str, ...] = ()
    priority: int = 0
    source_path: Path | None = None
    base_dir: Path | None = None
    source_format: str = "pack"  # "pack" | "manifest" | "inline"
    content_digest: str = ""
    contributions: dict[str, Any] = field(default_factory=dict)
    extensions: dict[str, Any] = field(default_factory=dict)

    def supports_mode(self, mode: str) -> bool:
        norm = normalize_mode_name(mode)
        for m in self.modes:
            ml = str(m or "").strip().lower()
            if ml in ("*", "all", ""):
                return True
            if normalize_mode_name(ml) == norm:
                return True
        return False

    def allows_override_of(self, other_pack_id: str) -> bool:
        return "*" in self.overrides or other_pack_id in self.overrides

    def to_summary_dict(self, *, repo_root: Path | None = None) -> dict[str, Any]:
        rel_src: str | None = None
        if self.source_path is not None:
            if repo_root is not None:
                try:
                    rel_src = self.source_path.resolve().relative_to(repo_root.resolve()).as_posix()
                except ValueError:
                    rel_src = self.source_path.as_posix()
            else:
                rel_src = self.source_path.as_posix()
        return {
            "id": self.id,
            "schema": self.schema,
            "version": self.version,
            "name": self.name or self.id,
            "description": self.description,
            "kind": self.kind,
            "tags": list(self.tags),
            "modes": list(self.modes),
            "requires": [r.to_dict() for r in self.requires],
            "conflicts": list(self.conflicts),
            "overrides": list(self.overrides),
            "provides": list(self.provides),
            "priority": self.priority,
            "source_format": self.source_format,
            "source_path": rel_src,
            "contribution_keys": sorted(self.contributions.keys()),
            "extensions": dict(self.extensions),
        }


@dataclass(frozen=True)
class MountPlan:
    """Immutable, topologically-ordered launch mount plan produced by ``resolve_mount_plan``."""

    mode: str
    root_pack_ids: tuple[str, ...]
    packs: tuple[PackRecord, ...]
    dependency_edges: Mapping[str, tuple[str, ...]]
    provided_capabilities: Mapping[str, tuple[str, ...]]
    warnings: tuple[ResolutionDiagnostic, ...]
    errors: tuple[ResolutionDiagnostic, ...]
    plan_hash: str

    @property
    def ok(self) -> bool:
        return len(self.errors) == 0

    @property
    def pack_ids(self) -> tuple[str, ...]:
        return tuple(p.id for p in self.packs)

    @property
    def auto_dependency_ids(self) -> tuple[str, ...]:
        roots = set(self.root_pack_ids)
        return tuple(p.id for p in self.packs if p.id not in roots)

    def has_pack(self, pack_id: str) -> bool:
        return any(p.id == pack_id for p in self.packs)

    def has_capability(self, capability: str) -> bool:
        return capability in self.provided_capabilities

    def to_dict(self, *, repo_root: Path | None = None) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "mode": self.mode,
            "plan_hash": self.plan_hash,
            "root_pack_ids": list(self.root_pack_ids),
            "pack_ids": list(self.pack_ids),
            "auto_dependency_ids": list(self.auto_dependency_ids),
            "packs": [p.to_summary_dict(repo_root=repo_root) for p in self.packs],
            "dependency_edges": {k: list(v) for k, v in self.dependency_edges.items()},
            "provided_capabilities": {k: list(v) for k, v in self.provided_capabilities.items()},
            "warnings": [w.to_dict() for w in self.warnings],
            "errors": [e.to_dict() for e in self.errors],
        }
