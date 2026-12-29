"""Historical Arknights Crisis Contract catalog loader (CC v1 Beta~#12 & CC v2 #1~#5).

Loads verified 2.8.01 stage & contract records from ``ark-battle/data/crisis_contracts_catalog.json``
as a Single Source of Truth consumed by ``map_editor.catalogs.affixes`` (``get_crisis_stages``),
``map_editor.catalogs.official_game`` (``load_stages_catalog``), and
``map_editor.project.stage_importer`` (``import_stage_project``).
"""
from __future__ import annotations

from collections.abc import Mapping
import copy
import json
from pathlib import Path
import threading
from typing import Any

from map_editor._paths import DATA_DIR

CRISIS_CATALOG_PATH: Path = DATA_DIR / "crisis_contracts_catalog.json"

_LOCK = threading.RLock()
_CACHE_MTIME_NS: int | None = None
_CACHE_STAGES: list[dict[str, Any]] | None = None


def load_historical_crisis_stages(
    *,
    catalog_path: Path = CRISIS_CATALOG_PATH,
) -> list[dict[str, Any]]:
    """Return all verified historical CC v1 (30) + CC v2 (18) Crisis Contract stages."""
    global _CACHE_MTIME_NS, _CACHE_STAGES

    if not catalog_path.is_file():
        return []

    use_default = catalog_path.resolve() == CRISIS_CATALOG_PATH.resolve()
    mtime_ns = catalog_path.stat().st_mtime_ns
    if use_default:
        with _LOCK:
            if _CACHE_STAGES is not None and _CACHE_MTIME_NS == mtime_ns:
                return copy.deepcopy(_CACHE_STAGES)

    raw = json.loads(catalog_path.read_text(encoding="utf-8"))
    raw_stages = raw.get("stages") if isinstance(raw, Mapping) else None
    if not isinstance(raw_stages, list):
        return []

    stages: list[dict[str, Any]] = [
        copy.deepcopy(dict(st))
        for st in raw_stages
        if isinstance(st, Mapping) and str(st.get("stage_id") or "").strip()
    ]

    if use_default:
        with _LOCK:
            _CACHE_MTIME_NS = mtime_ns
            _CACHE_STAGES = stages

    return copy.deepcopy(stages)


__all__ = [
    "CRISIS_CATALOG_PATH",
    "load_historical_crisis_stages",
]
