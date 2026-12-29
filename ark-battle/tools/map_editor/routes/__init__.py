"""Shared query parsing utilities for Map Editor HTTP route modules."""
from __future__ import annotations

from collections.abc import Mapping, Sequence


def query_str(qs: Mapping[str, Sequence[str]], key: str, default: str = "") -> str:
    vals = qs.get(key)
    if not vals:
        return default
    raw = vals if isinstance(vals, str) else vals[0]
    return str(raw or default).strip()


def query_int(qs: Mapping[str, Sequence[str]], key: str, default: int | None = None) -> int | None:
    raw = query_str(qs, key)
    if not raw:
        return default
    return int(raw) if raw.isdigit() else default
