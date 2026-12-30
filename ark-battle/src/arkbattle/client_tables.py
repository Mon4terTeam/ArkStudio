"""Cached SSOT reader for local official Arknights client FlatBuffers & catalog tables.

Provides thread-safe, mtime/size-invalidated access to:
  - Full ``stage_table`` index (``load_stage_index``)
  - Material version context & common operator catalog (``load_material_catalog``)
  - Available ``gamedata/levels/*`` logical names (``list_available_level_ids``)
  - Integrated Strategies ``roguelike_topic_table`` stage index (``load_roguelike_stages``)
  - Official ``Torappu.LevelData`` decoding (``load_level_data``)
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
import json
from pathlib import Path
import threading
from typing import Any

from arkbattle._runtime_bridge import (
    CODEC_SOURCE,
    PYTHON_TOOLS,
    STATE,
    AssetManager,
    CatalogReader,
    FileVerifier,
    Materials,
    ObjectReader,
    ResourceIndex,
    ResourceLayout,
    TableReader,
    atomic_json,
    client_source,
    load_context,
    material_directory,
    planning_environment,
)

STAGE_TYPE_NAMES: dict[int, str] = {
    0: "MAIN",
    1: "DAILY",
    2: "TRAINING",
    3: "ACTIVITY",
    4: "GUIDE",
    5: "SUB",
    6: "CAMPAIGN",
    7: "SPECIAL_STORY",
    8: "HANDBOOK_BATTLE",
    9: "CLIMB_TOWER",
}
STAGE_TYPE_FROM_NAME: dict[str, int] = {v: k for k, v in STAGE_TYPE_NAMES.items()}

DIFFICULTY_NAMES: dict[int, str] = {
    0: "NONE",
    1: "NORMAL",
    2: "FOUR_STAR",
    4: "EASY",
    8: "SIX_STAR",
}
DIFFICULTY_FROM_NAME: dict[str, int] = {
    "NONE": 0,
    "NORMAL": 1,
    "FOUR_STAR": 2,
    "CHALLENGE": 2,
    "HARD": 2,
    "EASY": 4,
    "SIX_STAR": 8,
}

LEVEL_DATA_FIELDS: frozenset[str] = frozenset((
    "options",
    "levelId",
    "mapId",
    "bgmEvent",
    "environmentSe",
    "mapData",
    "tilesDisallowToLocate",
    "runes",
    "optionalRunes",
    "globalBuffs",
    "routes",
    "extraRoutes",
    "enemies",
    "enemyDbRefs",
    "waves",
    "branches",
    "predefines",
    "hardPredefines",
    "excludeCharIdList",
    "randomSeed",
    "operaConfig",
    "cameraPlugin",
))

_CACHE_LOCK = threading.Lock()
_STAGE_INDEX_CACHE: dict[tuple[str, str, int, int], dict[str, dict[str, Any]]] = {}
_MATERIAL_CATALOG_CACHE: dict[tuple[str, str, int, int], tuple[Any, dict[str, Any]]] = {}
_AVAILABLE_LEVEL_IDS_CACHE: dict[tuple[str, str, int, int], set[str]] = {}
_ROGUELIKE_STAGES_CACHE: dict[tuple[str, str, int, int], dict[str, dict[str, Any]]] = {}


def _file_stat_key(path: Path) -> tuple[int, int]:
    if not path.is_file():
        return (0, 0)
    st = path.stat()
    return (st.st_mtime_ns, st.st_size)


@contextmanager
def open_client_objects(
    state: Path = STATE,
) -> Iterator[tuple[CatalogReader, ResourceIndex, ObjectReader]]:
    """Open local client FlatBuffers ``(reader, index, objects)`` with guaranteed cleanup."""
    state_resolved = Path(state).resolve()
    key = material_directory(state=state_resolved)
    layout = ResourceLayout(state_resolved)
    catalog_dir = layout.catalog(key)
    db_path = catalog_dir / "resources.sqlite"
    if not db_path.is_file():
        raise FileNotFoundError(f"Client resource index not found: {db_path}")

    reader = CatalogReader(
        layout.materials(key),
        db_path,
        PYTHON_TOOLS,
        CODEC_SOURCE,
        state=state_resolved,
    )
    index = ResourceIndex(db_path)
    try:
        source = client_source(key, state=state_resolved)
        materials = Materials(reader.materials, source)
        objects = ObjectReader(reader.unity, index, materials)
        yield reader, index, objects
    finally:
        reader.close()
        index.connection.close()


def load_stage_index(
    state: Path = STATE,
    *,
    progress=lambda *a, **k: None,
) -> dict[str, dict[str, Any]]:
    """Decode and cache all stages from ``gamedata/excel/stage_table``."""
    state_resolved = Path(state).resolve()
    mat_dir = str(material_directory(state=state_resolved))
    cache_path = state_resolved / "cache" / f"sandbox-stages-{mat_dir}.json"
    key = (str(state_resolved), mat_dir, *_file_stat_key(cache_path))
    with _CACHE_LOCK:
        cached = _STAGE_INDEX_CACHE.get(key)
        if cached is not None:
            return cached

    version = load_context(state_resolved, mat_dir)
    if cache_path.is_file():
        disk = json.loads(cache_path.read_bytes())
        if disk.get("version") == version.directory and isinstance(disk.get("stages"), dict):
            stages = disk["stages"]
            with _CACHE_LOCK:
                _STAGE_INDEX_CACHE[key] = stages
            return stages

    progress("Decoding full StageTable from local official client...")
    mgr = AssetManager(state=state_resolved)
    try:
        common = mgr.catalog_common(version)
        args = mgr._request(None, version=version, topic_id="rogue_6")
        with FileVerifier(state_resolved) as verifier:
            with planning_environment(
                args.resources,
                args.materials,
                args.metadata,
                PYTHON_TOOLS,
                CODEC_SOURCE,
                args.client,
                {},
                None,
                verifier,
            ) as make_planner:
                planner = make_planner({}, common.data)
                table = planner.table(
                    "gamedata/excel/stage_table",
                    "Torappu.StageTable",
                    projection={
                        "Torappu.StageTable": {"stages"},
                        "Torappu.StageData": {
                            "stageId",
                            "levelId",
                            "code",
                            "name",
                            "zoneId",
                            "stageType",
                            "difficulty",
                            "hardStagedId",
                            "sixStarStageId",
                            "isPredefined",
                            "isHardPredefined",
                            "isStoryOnly",
                        },
                    },
                )
        stages: dict[str, dict[str, Any]] = {}
        for sid, row in table["stages"].items():
            if not row or not row.get("levelId"):
                continue
            st_type = row.get("stageType", 0)
            diff = row.get("difficulty", 1)
            stages[sid] = {
                "stageId": sid,
                "levelId": row["levelId"],
                "code": row.get("code") or "",
                "name": row.get("name") or "",
                "zoneId": row.get("zoneId") or "",
                "stageType": st_type,
                "stageTypeName": STAGE_TYPE_NAMES.get(st_type, str(st_type)),
                "difficulty": diff,
                "difficultyName": DIFFICULTY_NAMES.get(diff, str(diff)),
                "hardStagedId": row.get("hardStagedId") or "",
                "sixStarStageId": row.get("sixStarStageId") or "",
                "isPredefined": bool(row.get("isPredefined", False)),
                "isHardPredefined": bool(row.get("isHardPredefined", False)),
            }
        atomic_json(cache_path, {"version": version.directory, "stages": stages})
        progress(f"Cached {len(stages)} playable stages in {cache_path}")
        key_after = (str(state_resolved), mat_dir, *_file_stat_key(cache_path))
        with _CACHE_LOCK:
            _STAGE_INDEX_CACHE[key_after] = stages
        return stages
    finally:
        mgr.close()


def load_material_catalog(state: Path = STATE) -> tuple[Any, dict[str, Any]]:
    """Return cached ``(VersionContext, common_operators)`` keyed by material manifest stat."""
    state_resolved = Path(state).resolve()
    mat_dir = str(material_directory(state=state_resolved))
    manifest_path = ResourceLayout(state_resolved).materials(mat_dir) / "manifest.json"
    key = (str(state_resolved), mat_dir, *_file_stat_key(manifest_path))
    with _CACHE_LOCK:
        cached = _MATERIAL_CATALOG_CACHE.get(key)
        if cached is not None:
            return cached
    version = load_context(state_resolved, mat_dir)
    mgr = AssetManager(state=state_resolved)
    try:
        common = mgr.catalog_common(version)
        common_ops = {
            **common.data["operators"],
            **(common.data.get("templates") or {}),
        }
    finally:
        mgr.close()
    with _CACHE_LOCK:
        _MATERIAL_CATALOG_CACHE[key] = (version, common_ops)
    return version, common_ops


def list_available_level_ids(state: Path = STATE) -> set[str]:
    """Return all lowercase ``levelId`` paths present in local client ``gamedata/levels/``."""
    state_resolved = Path(state).resolve()
    mat_dir = str(material_directory(state=state_resolved))
    db_path = ResourceLayout(state_resolved).catalog(mat_dir) / "resources.sqlite"
    key = (str(state_resolved), mat_dir, *_file_stat_key(db_path))
    with _CACHE_LOCK:
        cached = _AVAILABLE_LEVEL_IDS_CACHE.get(key)
        if cached is not None:
            return set(cached)
    if not db_path.is_file():
        return set()

    index = ResourceIndex(db_path)
    try:
        cur = index.connection.cursor()
        prefix = "gamedata/levels/"
        rows = cur.execute(
            "SELECT logical_name FROM assets WHERE logical_name LIKE 'gamedata/levels/%'"
        ).fetchall()
        level_ids = {str(r[0])[len(prefix):] for r in rows if r and str(r[0]).startswith(prefix)}
    finally:
        index.connection.close()

    with _CACHE_LOCK:
        _AVAILABLE_LEVEL_IDS_CACHE[key] = level_ids
    return set(level_ids)


def load_roguelike_stages(state: Path = STATE) -> dict[str, dict[str, Any]]:
    """Decode and cache all Integrated Strategies (IS1-IS6) stages from ``roguelike_topic_table``."""
    state_resolved = Path(state).resolve()
    mat_dir = str(material_directory(state=state_resolved))
    db_path = ResourceLayout(state_resolved).catalog(mat_dir) / "resources.sqlite"
    key = (str(state_resolved), mat_dir, *_file_stat_key(db_path))
    with _CACHE_LOCK:
        cached = _ROGUELIKE_STAGES_CACHE.get(key)
        if cached is not None:
            return cached

    stages: dict[str, dict[str, Any]] = {}
    with open_client_objects(state_resolved) as (reader, index, objects):
        cur = index.connection.cursor()
        rt_row = cur.execute(
            "SELECT logical_name FROM assets WHERE logical_name LIKE 'gamedata/excel/roguelike_topic_table%' LIMIT 1"
        ).fetchone()
        if rt_row:
            rt_bytes = objects.text(index.asset(rt_row[0]))
            rt_parser = TableReader(memoryview(rt_bytes)[128:], reader.schema)
            rt_doc = rt_parser.object(
                rt_parser.indirect(0),
                "Torappu.RoguelikeTopicTable",
                "roguelike_topic_table",
                {"details"},
            )
            for topic_id, det in (rt_doc.get("details") or {}).items():
                stgs = (det or {}).get("stages") or {}
                for rsid, rinfo in stgs.items():
                    if not isinstance(rinfo, Mapping) or not rinfo.get("levelId"):
                        continue
                    stages[str(rsid)] = {
                        "stageId": str(rsid),
                        "topicId": str(topic_id),
                        "levelId": str(rinfo["levelId"]),
                        "code": str(rinfo.get("code") or ""),
                        "name": str(rinfo.get("name") or ""),
                    }
    with _CACHE_LOCK:
        _ROGUELIKE_STAGES_CACHE[key] = stages
    return stages


def _match_stage_id_in_table(stages: Mapping[str, Mapping[str, Any]], query: str) -> Mapping[str, Any] | None:
    q = query.strip()
    if not q:
        return None
    if q in stages:
        return stages[q]
    q_low = q.lower()
    for row in stages.values():
        if str(row.get("levelId") or "").lower() == q_low:
            return row
    code_matches = [r for r in stages.values() if str(r.get("code") or "").lower() == q_low]
    if code_matches:
        code_matches.sort(key=lambda r: (r.get("difficulty", 1) != 1, r.get("stageType", 0), str(r.get("stageId") or "")))
        return code_matches[0]
    name_matches = [r for r in stages.values() if str(r.get("name") or "") == q]
    if name_matches:
        name_matches.sort(key=lambda r: (r.get("difficulty", 1) != 1, r.get("stageType", 0), str(r.get("stageId") or "")))
        return name_matches[0]
    return None


def load_level_data(
    query: str,
    *,
    state: Path = STATE,
    fallback_query: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Resolve a stage ID, code, Chinese name, IS stage, or direct ``levelId`` and decode ``Torappu.LevelData``.

    Raises ``FileNotFoundError`` / ``LookupError`` if the local client does not contain the level.
    """
    raw_id = str(query).strip()
    if not raw_id:
        raise ValueError("stage/level query cannot be empty")
    state_resolved = Path(state).resolve()

    stages = load_stage_index(state_resolved)
    matched: Mapping[str, Any] | None = None
    candidates = [raw_id]
    if fallback_query and str(fallback_query).strip() and str(fallback_query).strip() != raw_id:
        candidates.append(str(fallback_query).strip())
    for cand in candidates:
        matched = _match_stage_id_in_table(stages, cand)
        if matched is not None:
            break

    resolved_stage_id = str(matched["stageId"]) if matched is not None else raw_id
    resolved_level_id: str | None = str(matched["levelId"]) if matched is not None else None

    if resolved_level_id is None and "/" in raw_id:
        resolved_level_id = raw_id.lstrip("/")

    if resolved_level_id is None:
        rl_stages = load_roguelike_stages(state_resolved)
        for cand in candidates:
            rl_hit = _match_stage_id_in_table(rl_stages, cand)
            if rl_hit is not None:
                resolved_stage_id = str(rl_hit["stageId"])
                resolved_level_id = str(rl_hit["levelId"])
                break

    if not resolved_level_id:
        raise LookupError(f"Stage or levelId not found in local client tables: {query!r}")

    logical = "gamedata/levels/" + resolved_level_id.lower()
    with open_client_objects(state_resolved) as (reader, index, objects):
        try:
            asset = index.asset(logical)
        except KeyError as exc:
            raise FileNotFoundError(
                f"Level asset {logical!r} (for {query!r}) not found in local client index"
            ) from exc
        raw_bytes = objects.text(asset)
        parser = TableReader(memoryview(raw_bytes)[128:], reader.schema)
        root = parser.indirect(0)
        doc = parser.object(root, "Torappu.LevelData", "level", set(LEVEL_DATA_FIELDS))
        doc["levelId"] = resolved_level_id
        return resolved_stage_id, doc


__all__ = [
    "DIFFICULTY_FROM_NAME",
    "DIFFICULTY_NAMES",
    "LEVEL_DATA_FIELDS",
    "STAGE_TYPE_FROM_NAME",
    "STAGE_TYPE_NAMES",
    "STATE",
    "list_available_level_ids",
    "load_level_data",
    "load_material_catalog",
    "load_roguelike_stages",
    "load_stage_index",
    "open_client_objects",
]
