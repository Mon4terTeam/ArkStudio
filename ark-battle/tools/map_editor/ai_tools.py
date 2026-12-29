"""SSOT AI / MCP / CLI toolchain for reading, editing, validating, rendering, and exporting custom maps.

Operates directly on ``EditorProject`` JSON files under ``ark-battle/state/editor_projects/``
so edits made by AI and edits made in the Web Map Editor share a single source of truth.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence
import copy
import json
import math
import os
from pathlib import Path
import shutil
import threading
from typing import Any
import urllib.error
import urllib.request

from map_editor._paths import (
    DATA_DIR,
    DEFAULT_THUMBS_ROOT,
    EDITOR_PROJECTS_DIR,
    EXPORT_BUNDLES_DIR,
    TMP_QA_ROOT,
    ensure_sys_paths,
    sanitize_name,
)
from map_editor.catalogs import PreviewAssetService
from map_editor.io_utils import read_json_if_exists, write_json_atomic
from map_editor.play_launcher import PlaySessionLauncher
from map_editor.project import (
    compile_project,
    compute_component_hints,
    extract_editor_lighting_from_theme,
    get_starter_templates,
    import_stage_project,
    new_project,
    normalize_project,
    validate_project,
)

ensure_sys_paths()

from custom_map_kit.functional_catalog import DEFAULT_THEME_PACKS_ROOT  # noqa: E402
from custom_map_kit.level_builder import TILE_BLACKBOARD_DEFAULTS, TILE_DEFAULTS  # noqa: E402

_ASSETS_LOCK = threading.RLock()
_ASSETS_SINGLETON: PreviewAssetService | None = None
_DEMO_SEED_LOCK = threading.Lock()


def _seed_demo_projects(projects_dir: Path) -> None:
    """Copy bundled demo projects from ``ark-battle/data/demo_projects/`` if not yet present."""
    demo_dir = DATA_DIR / "demo_projects"
    if not demo_dir.is_dir():
        return
    target_dir = Path(projects_dir)
    with _DEMO_SEED_LOCK:
        for src in sorted(demo_dir.glob("*.json")):
            if not src.is_file():
                continue
            dst = target_dir / src.name
            if dst.exists():
                continue
            target_dir.mkdir(parents=True, exist_ok=True)
            tmp = target_dir / f".{src.name}.seed.{os.getpid()}.{threading.get_ident()}.tmp"
            try:
                shutil.copy2(src, tmp)
                if not dst.exists():
                    os.replace(tmp, dst)
                else:
                    tmp.unlink(missing_ok=True)
            except OSError:
                tmp.unlink(missing_ok=True)

_CHECKPOINT_TYPE_ALIASES: dict[str, int] = {
    "MOVE": 0,
    "WAIT_FOR_SECONDS": 1,
    "WAIT": 1,
    "WAIT_FOR_PLAY_TIME": 2,
    "PLAY_TIME": 2,
    "WAIT_CURRENT_FRAGMENT_TIME": 3,
    "FRAGMENT_TIME": 3,
    "WAIT_CURRENT_WAVE_TIME": 4,
    "WAVE_TIME": 4,
    "DISAPPEAR": 5,
    "APPEAR_AT_POS": 6,
    "APPEAR": 6,
    "ALERT": 7,
    "PATROL_MOVE": 8,
    "PATROL": 8,
    "WAIT_BOSSRUSH_WAVE": 9,
    "MAP_OFFSET_MOVE": 10,
}

_ACTION_TYPE_ALIASES: dict[str, int] = {
    "SPAWN": 0,
    "PREVIEW_CURSOR": 1,
    "STORY": 2,
    "TUTORIAL": 3,
    "PLAY_BGM": 4,
    "DISPLAY_ENEMY_INFO": 5,
    "ACTIVATE_PREDEFINED": 6,
    "PLAY_OPERA": 7,
    "TRIGGER_PREDEFINED": 8,
    "BATTLE_EVENTS": 9,
    "WITHDRAW_PREDEFINED": 10,
    "DIALOG": 11,
    "SHOW_ALL_HIDDEN_CARDS": 12,
    "EMPTY": 13,
}

_ASCII_SYMBOLS: dict[str, str] = {
    "tile_forbidden": " ",
    "tile_empty": ":",
    "tile_deepwater": "~",
    "tile_deepsea": "~",
    "tile_hole": "O",
    "tile_wall": "#",
    "tile_road": ".",
    "tile_floor": ",",
    "tile_start": "R",
    "tile_flystart": "F",
    "tile_end": "B",
    "tile_telin": "I",
    "tile_telout": "U",
}


def _get_assets(theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT) -> PreviewAssetService:
    global _ASSETS_SINGLETON
    with _ASSETS_LOCK:
        if _ASSETS_SINGLETON is None or _ASSETS_SINGLETON.theme_packs_root != Path(theme_packs_root).resolve():
            _ASSETS_SINGLETON = PreviewAssetService(
                theme_packs_root=theme_packs_root,
                thumbs_root=DEFAULT_THUMBS_ROOT,
            )
        return _ASSETS_SINGLETON


def _load_project(
    name_raw: str,
    *,
    projects_dir: Path = EDITOR_PROJECTS_DIR,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> tuple[str, dict[str, Any]]:
    name = str(name_raw or "").strip()
    if not name:
        raise ValueError("project name is required")
    if name.startswith("template:"):
        for t in get_starter_templates(theme_packs_root=theme_packs_root):
            if name == t["id"]:
                return name, normalize_project(t["project"])
        raise FileNotFoundError(f"Starter template not found: {name!r}")
    safe = sanitize_name(name)
    p = Path(projects_dir) / f"{safe}.json"
    if not p.is_file():
        _seed_demo_projects(Path(projects_dir))
    if not p.is_file():
        raise FileNotFoundError(f"Saved project not found: {safe!r} ({p})")
    doc = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise ValueError(f"Project file must be a JSON object: {p}")
    return safe, normalize_project(doc)


def _save_project(
    name_raw: str,
    project: dict[str, Any],
    *,
    projects_dir: Path = EDITOR_PROJECTS_DIR,
) -> tuple[str, Path, dict[str, Any]]:
    safe = sanitize_name(name_raw or str(project.get("name") or "untitled"))
    norm = normalize_project(project)
    norm["name"] = safe
    out = Path(projects_dir) / f"{safe}.json"
    write_json_atomic(out, norm, indent=2)
    return safe, out, norm


def _make_tile(
    row: int,
    col: int,
    tile_key: str,
    overrides: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    defs = TILE_DEFAULTS.get(tile_key, {"heightType": 0, "buildableType": 0, "passableMask": 3})
    rec: dict[str, Any] = {
        "row": int(row),
        "col": int(col),
        "tile_key": str(tile_key),
        "height_type": int(defs["heightType"]),
        "buildable_type": int(defs["buildableType"]),
        "passable_mask": int(defs["passableMask"]),
    }
    if tile_key in TILE_BLACKBOARD_DEFAULTS:
        rec["blackboard"] = copy.deepcopy(TILE_BLACKBOARD_DEFAULTS[tile_key])
    if overrides:
        for k in (
            "height_type",
            "buildable_type",
            "passable_mask",
            "blackboard",
            "effects",
            "hide_default_overlay",
            "custom_skin",
        ):
            if k in overrides and overrides[k] is not None:
                rec[k] = copy.deepcopy(overrides[k])
    return rec


def _tiles_index(project: Mapping[str, Any]) -> dict[tuple[int, int], dict[str, Any]]:
    out: dict[tuple[int, int], dict[str, Any]] = {}
    for t in project.get("tiles") or []:
        if isinstance(t, Mapping):
            out[(int(t["row"]), int(t["col"]))] = dict(t)
    return out


def _write_tiles_grid(project: dict[str, Any], tile_map: Mapping[tuple[int, int], dict[str, Any]]) -> None:
    w = int(project["width"])
    h = int(project["height"])
    tiles: list[dict[str, Any]] = []
    for r in range(h):
        for c in range(w):
            rec = tile_map.get((r, c))
            tiles.append(dict(rec) if rec is not None else _make_tile(r, c, "tile_forbidden"))
    project["tiles"] = tiles


def _bfs_distance(
    tile_map: Mapping[tuple[int, int], Mapping[str, Any]],
    width: int,
    height: int,
    src: tuple[int, int],
    dst: tuple[int, int],
    *,
    flying: bool,
    allow_diagonal: bool,
) -> float | None:
    if src == dst:
        return 0.0
    if flying:
        return round(math.hypot(dst[0] - src[0], dst[1] - src[1]), 2)

    def _walkable(r: int, c: int) -> bool:
        t = tile_map.get((r, c))
        if not t:
            return False
        return (int(t.get("passable_mask", 0)) & 1) != 0

    dirs_4 = ((1, 0), (-1, 0), (0, 1), (0, -1))
    dirs_8 = dirs_4 + ((1, 1), (1, -1), (-1, 1), (-1, -1))
    dirs = dirs_8 if allow_diagonal else dirs_4
    q: deque[tuple[int, int, float]] = deque([(src[0], src[1], 0.0)])
    best: dict[tuple[int, int], float] = {src: 0.0}

    while q:
        r, c, dist = q.popleft()
        if dist > best.get((r, c), 1e9) + 1e-6:
            continue
        for dr, dc in dirs:
            nr, nc = r + dr, c + dc
            if not (0 <= nr < height and 0 <= nc < width):
                continue
            if (nr, nc) != dst and not _walkable(nr, nc):
                continue
            if dr != 0 and dc != 0:
                if not (_walkable(r + dr, c) and _walkable(r, c + dc)):
                    continue
            step = 1.4142 if (dr != 0 and dc != 0) else 1.0
            nd = dist + step
            if nd + 1e-6 < best.get((nr, nc), 1e9):
                best[(nr, nc)] = nd
                if (nr, nc) != dst:
                    q.append((nr, nc, nd))
    val = best.get(dst)
    return round(val, 2) if val is not None else None


def _summarize_route(
    project: Mapping[str, Any],
    tile_map: Mapping[tuple[int, int], Mapping[str, Any]],
    rt: Mapping[str, Any] | None,
    idx: int,
    is_extra: bool,
) -> dict[str, Any]:
    if not rt:
        return {"index": idx, "is_extra": is_extra, "empty": True}
    w = int(project["width"])
    h = int(project["height"])
    flying = int(rt.get("motionMode", 0)) == 1
    allow_diag = bool(rt.get("allowDiagonalMove", True))
    sp = rt.get("startPosition") or {"row": 0, "col": 0}
    ep = rt.get("endPosition") or {"row": 0, "col": 0}
    cur = (int(sp["row"]), int(sp["col"]))
    end = (int(ep["row"]), int(ep["col"]))
    cps = rt.get("checkpoints") or []

    total_dist = 0.0
    total_wait = 0.0
    reachable = True
    stops_desc: list[str] = []
    first_cp_bad = bool(cps and int(cps[0].get("type", 0)) not in (0, 8, 10))

    for cp in cps:
        ct = int(cp.get("type", 0))
        pos = cp.get("position") or {"row": cur[0], "col": cur[1]}
        p = (int(pos["row"]), int(pos["col"]))
        if ct in (0, 8, 10):
            seg = _bfs_distance(tile_map, w, h, cur, p, flying=flying, allow_diagonal=allow_diag)
            if seg is None:
                reachable = False
            else:
                total_dist += seg
            cur = p
            tag = "PATROL" if ct == 8 else "MOVE"
            stops_desc.append(f"{tag}({p[0]},{p[1]})")
        elif ct == 6:
            cur = p
            stops_desc.append(f"APPEAR({p[0]},{p[1]})")
        elif ct in (1, 2, 3, 4):
            wt = float(cp.get("time", 0.0))
            if ct == 1:
                total_wait += wt
            stops_desc.append(f"WAIT[{ct}]({wt:g}s)")
        elif ct == 7:
            stops_desc.append("ALERT")
        elif ct == 5:
            stops_desc.append("DISAPPEAR")

    final_seg = _bfs_distance(tile_map, w, h, cur, end, flying=flying, allow_diagonal=allow_diag)
    if final_seg is None:
        reachable = False
    else:
        total_dist += final_seg

    return {
        "index": idx,
        "label": f"{'支' if is_extra else '主'}#{idx + 1}",
        "is_extra": is_extra,
        "motion": "FLY" if flying else "WALK",
        "start": [int(sp["row"]), int(sp["col"])],
        "end": [int(ep["row"]), int(ep["col"])],
        "checkpoint_count": len(cps),
        "stops": stops_desc,
        "reachable": reachable,
        "first_checkpoint_nre_risk": first_cp_bad,
        "distance_tiles": round(total_dist, 2),
        "wait_seconds": round(total_wait, 2),
    }


def _summarize_timeline(project: Mapping[str, Any]) -> dict[str, Any]:
    waves_out: list[dict[str, Any]] = []
    t_wave = 0.0
    for wi, w in enumerate(project.get("waves") or []):
        t_wave += max(0.0, float(w.get("preDelay", 0.0)))
        frags_out: list[dict[str, Any]] = []
        t_frag = t_wave
        for fi, f in enumerate(w.get("fragments") or []):
            t_frag += max(0.0, float(f.get("preDelay", 0.0)))
            f_end = t_frag
            acts_out: list[dict[str, Any]] = []
            for ai, a in enumerate(f.get("actions") or []):
                at = int(a.get("actionType", 0))
                t0 = round(t_frag + max(0.0, float(a.get("preDelay", 0.0))), 2)
                cnt = int(a.get("count", 1))
                itv = float(a.get("interval", 0.0))
                t1 = round(t0 + (max(0, cnt - 1) * max(0.0, itv) if at == 0 else 0.0), 2)
                if not a.get("hiddenGroup"):
                    f_end = max(f_end, t1)
                acts_out.append(
                    {
                        "act_idx": ai,
                        "type": at,
                        "key": a.get("key", ""),
                        "count": cnt,
                        "start_sec": t0,
                        "end_sec": t1,
                        "interval": itv,
                        "route": f"{'支' if a.get('useExtraRoute') else '主'}#{int(a.get('routeIndex', 0)) + 1}"
                        if at in (0, 1)
                        else None,
                        "hidden_group": a.get("hiddenGroup"),
                    }
                )
            frags_out.append(
                {
                    "frag_idx": fi,
                    "pre_delay": float(f.get("preDelay", 0.0)),
                    "start_sec": round(t_frag, 2),
                    "end_sec": round(f_end, 2),
                    "actions": acts_out,
                }
            )
            t_frag = f_end
        waves_out.append(
            {
                "wave_idx": wi,
                "pre_delay": float(w.get("preDelay", 0.0)),
                "post_delay": float(w.get("postDelay", 0.0)),
                "max_wait_next": float(w.get("maxTimeWaitingForNextWave", -1.0)),
                "fragments": frags_out,
            }
        )
        t_wave = t_frag + max(0.0, float(w.get("postDelay", 0.0)))

    branches_out: dict[str, Any] = {}
    for bn, br in (project.get("branches") or {}).items():
        phases_out: list[dict[str, Any]] = []
        for pi, ph in enumerate(br.get("phases") or []):
            acts_out = []
            for ai, a in enumerate(ph.get("actions") or []):
                at = int(a.get("actionType", 0))
                acts_out.append(
                    {
                        "act_idx": ai,
                        "type": at,
                        "key": a.get("key", ""),
                        "count": int(a.get("count", 1)),
                        "pre_delay": float(a.get("preDelay", 0.0)),
                        "interval": float(a.get("interval", 0.0)),
                        "route": f"支#{int(a.get('routeIndex', 0)) + 1}" if at in (0, 1) else None,
                        "hidden_group": a.get("hiddenGroup"),
                    }
                )
            phases_out.append(
                {
                    "phase_idx": pi,
                    "pre_delay": float(ph.get("preDelay", 0.0)),
                    "actions": acts_out,
                }
            )
        branches_out[bn] = phases_out
    return {"waves": waves_out, "branches": branches_out}


def _render_ascii_map(project: Mapping[str, Any], tile_map: Mapping[tuple[int, int], Mapping[str, Any]]) -> str:
    w = int(project["width"])
    h = int(project["height"])
    trap_pos = {(int(tr["row"]), int(tr["col"])) for tr in (project.get("traps") or [])}
    header = "    " + "".join(f"{c % 10} " for c in range(w))
    tens = "    " + "".join(f"{c // 10 if c >= 10 else ' '} " for c in range(w))
    lines = [tens, header] if w >= 10 else [header]
    for r in range(h - 1, -1, -1):
        row_chars: list[str] = []
        for c in range(w):
            t = tile_map.get((r, c))
            tk = str(t.get("tile_key") or "tile_forbidden") if t else "tile_forbidden"
            if (r, c) in trap_pos:
                ch = "T"
            else:
                ch = _ASCII_SYMBOLS.get(tk, "*")
            row_chars.append(f"{ch} ")
        lines.append(f"r{r:2d}: " + "".join(row_chars))
    return "\n".join(lines)


def _parse_cp_type(raw: Any, default: int = 0) -> int:
    if raw is None:
        return default
    if isinstance(raw, int):
        return raw
    s = str(raw).strip().upper()
    if s.isdigit():
        return int(s)
    if s in _CHECKPOINT_TYPE_ALIASES:
        return _CHECKPOINT_TYPE_ALIASES[s]
    raise ValueError(f"Unknown checkpoint type: {raw!r}")


def _parse_action_type(raw: Any, default: int = 0) -> int:
    if raw is None:
        return default
    if isinstance(raw, int):
        return raw
    s = str(raw).strip().upper()
    if s.isdigit():
        return int(s)
    if s in _ACTION_TYPE_ALIASES:
        return _ACTION_TYPE_ALIASES[s]
    raise ValueError(f"Unknown actionType: {raw!r}")


def _compile_stops_to_checkpoints(stops: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Compile concise visual stops [{row, col, type?, wait?, wait_type?, alert?, disappear?}] into 2.8.01 checkpoints."""
    cps: list[dict[str, Any]] = []
    for st in stops:
        row = int(st["row"])
        col = int(st["col"])
        pos_type = _parse_cp_type(st.get("type"), default=0)
        if pos_type not in (0, 6, 8, 10):
            raise ValueError(
                f"Each visual stop must start with a positional type (MOVE/PATROL_MOVE/APPEAR_AT_POS/MAP_OFFSET_MOVE), got {pos_type}"
            )
        ro = st.get("reach_offset") or [0.0, 0.0]
        cps.append(
            {
                "type": pos_type,
                "time": 0.0,
                "position": {"row": row, "col": col},
                "reachOffset": {"x": float(ro[0]), "y": float(ro[1])},
                "randomizeReachOffset": bool(st.get("randomize_reach_offset", False)),
                "reachDistance": float(st.get("reach_distance", 0.0)),
            }
        )
        if st.get("alert"):
            cps.append({"type": 7, "time": 0.0, "position": {"row": row, "col": col}})
        wait_val = st.get("wait")
        if wait_val is not None and float(wait_val) > 0:
            wt = _parse_cp_type(st.get("wait_type"), default=1)
            if wt not in (1, 2, 3, 4):
                raise ValueError(f"wait_type must be 1..4 (WAIT_*), got {wt}")
            cps.append({"type": wt, "time": float(wait_val), "position": {"row": row, "col": col}})
        if st.get("disappear"):
            cps.append({"type": 5, "time": 0.0, "position": {"row": row, "col": col}})
    return cps


def _build_route_dict(spec: Mapping[str, Any]) -> dict[str, Any]:
    start = spec["start"] if "start" in spec else spec.get("startPosition")
    end = spec["end"] if "end" in spec else spec.get("endPosition")
    if start is None or end is None:
        raise ValueError("Route requires 'start' and 'end' ([row, col] or {row, col})")
    sp = {"row": int(start[0]), "col": int(start[1])} if isinstance(start, Sequence) else {
        "row": int(start["row"]), "col": int(start["col"])
    }
    ep = {"row": int(end[0]), "col": int(end[1])} if isinstance(end, Sequence) else {
        "row": int(end["row"]), "col": int(end["col"])
    }
    if "stops" in spec and spec["stops"] is not None:
        cps = _compile_stops_to_checkpoints(spec["stops"])
    else:
        cps = copy.deepcopy(list(spec.get("checkpoints") or []))
    if cps and int(cps[0].get("type", 0)) not in (0, 8, 10):
        raise ValueError(
            "Invalid route: checkpoints[0] must be a movement checkpoint (0=MOVE, 8=PATROL_MOVE, 10=MAP_OFFSET_MOVE) "
            "to prevent 2.8.01 Route.GetDistToFinal() NullReferenceException"
        )
    raw_motion = spec.get("motion", spec.get("motionMode", 0))
    motion = 1 if str(raw_motion).upper() in ("1", "FLY") else 0
    out: dict[str, Any] = {
        "motionMode": motion,
        "startPosition": sp,
        "endPosition": ep,
        "checkpoints": cps,
        "allowDiagonalMove": bool(spec.get("allow_diagonal", spec.get("allowDiagonalMove", True))),
    }
    for k_in, k_out in (
        ("visit_every_tile_center", "visitEveryTileCenter"),
        ("visit_every_node_center", "visitEveryNodeCenter"),
        ("visit_every_checkpoint", "visitEveryCheckPoint"),
    ):
        if k_in in spec or k_out in spec:
            out[k_out] = bool(spec.get(k_in, spec.get(k_out)))
    if "spawn_random_range" in spec or "spawnRandomRange" in spec:
        v = spec.get("spawn_random_range", spec.get("spawnRandomRange"))
        out["spawnRandomRange"] = (
            {"x": float(v[0]), "y": float(v[1])} if isinstance(v, Sequence) else dict(v)
        )
    if "spawn_offset" in spec or "spawnOffset" in spec:
        v = spec.get("spawn_offset", spec.get("spawnOffset"))
        out["spawnOffset"] = {"x": float(v[0]), "y": float(v[1])} if isinstance(v, Sequence) else dict(v)
    return out


def _ensure_enemy_and_manifest(project: dict[str, Any], enemy_id: str, assets: PreviewAssetService) -> None:
    eid = str(enemy_id or "").strip()
    if not eid:
        return
    enemies = project.setdefault("enemies", [])
    if not any(str(e.get("id")) == eid for e in enemies if isinstance(e, Mapping)):
        enemies.append({"id": eid, "level": 0})
    for ce in assets.get_custom_enemies_catalog():
        if ce.get("id") == eid and ce.get("manifest_path"):
            mfs = project.setdefault("custom_manifests", [])
            if ce["manifest_path"] not in mfs:
                mfs.append(ce["manifest_path"])
            break


def _build_action_dict(raw: Mapping[str, Any], *, is_branch: bool) -> dict[str, Any]:
    at = _parse_action_type(raw.get("actionType", raw.get("type")), default=0)
    act: dict[str, Any] = {
        "actionType": at,
        "key": str(raw.get("key") or ""),
        "count": max(1, int(raw.get("count", 1))),
        "preDelay": max(0.0, float(raw.get("preDelay", raw.get("pre_delay", 0.0)))),
        "interval": max(0.0, float(raw.get("interval", 1.0 if at == 0 else 0.0))),
        "routeIndex": max(0, int(raw.get("routeIndex", raw.get("route_index", 0)))),
        "autoPreviewRoute": bool(raw.get("autoPreviewRoute", raw.get("auto_preview_route", at == 0))),
        "hiddenGroup": (str(raw["hiddenGroup"]).strip() or None)
        if raw.get("hiddenGroup") is not None
        else ((str(raw["hidden_group"]).strip() or None) if raw.get("hidden_group") is not None else None),
    }
    if is_branch or raw.get("useExtraRoute") or raw.get("use_extra_route"):
        if at in (0, 1):
            act["useExtraRoute"] = True
    for k_camel, k_snake in (
        ("blockFragment", "block_fragment"),
        ("autoDisplayEnemyInfo", "auto_display_enemy_info"),
        ("isUnharmfulAndAlwaysCountAsKilled", "is_unharmful"),
        ("dontBlockWave", "dont_block_wave"),
        ("forceBlockWaveInBranch", "force_block_wave_in_branch"),
        ("notCountInTotal", "not_count_in_total"),
    ):
        if raw.get(k_camel) or raw.get(k_snake):
            act[k_camel] = True
    return act


# ---------------------------------------------------------------------------
# Tool Implementations
# ---------------------------------------------------------------------------

def tool_map_list(
    *,
    projects_dir: Path = EDITOR_PROJECTS_DIR,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> dict[str, Any]:
    saved: list[dict[str, Any]] = []
    pdir = Path(projects_dir)
    _seed_demo_projects(pdir)
    if pdir.is_dir():
        for p in sorted(pdir.glob("*.json")):
            doc = json.loads(p.read_text(encoding="utf-8"))
            saved.append(
                {
                    "name": p.stem,
                    "theme_id": doc.get("theme_id", ""),
                    "width": doc.get("width", 0),
                    "height": doc.get("height", 0),
                    "scene_mode": doc.get("scene_mode", "custom"),
                    "mtime": int(p.stat().st_mtime),
                }
            )
    templates = [
        {"id": t["id"], "name": t["name"], "theme_id": t["theme_id"]}
        for t in get_starter_templates(theme_packs_root=theme_packs_root)
    ]
    return {"projects": saved, "templates": templates}


def tool_map_search_assets(
    kind: str,
    query: str = "",
    theme_id: str | None = None,
    limit: int = 20,
    enemy_id: str | None = None,
    *,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> dict[str, Any]:
    assets = _get_assets(theme_packs_root)
    k = str(kind or "").strip().lower()
    q = str(query or "").strip().lower()
    lim = max(1, min(100, int(limit or 20)))

    if k == "enemies" and enemy_id:
        detail = assets.get_enemy_detail(str(enemy_id).strip(), level=0)
        if detail is None:
            raise FileNotFoundError(f"Enemy not found: {enemy_id!r}")
        return {"kind": "enemy_detail", "enemy": detail}

    if k == "themes":
        rows = assets.get_themes_summary()
        if q:
            rows = [
                r for r in rows
                if q in str(r.get("canonical_id", "")).lower()
                or q in str(r.get("activity_name", "")).lower()
                or q in str(r.get("official_name", "")).lower()
                or q in str(r.get("official_code", "")).lower()
            ]
        return {
            "kind": k,
            "total": len(rows),
            "items": [
                {
                    "id": r.get("canonical_id"),
                    "activity_name": r.get("activity_name"),
                    "official_code": r.get("official_code"),
                    "brush_count": r.get("brush_count"),
                    "prop_count": r.get("prop_count"),
                    "water_count": r.get("water_count"),
                }
                for r in rows[:lim]
            ],
        }

    if k in ("brushes", "props"):
        if theme_id and not q:
            td = assets.get_theme_detail(theme_id)
            raw_list = td.get(k) or []
            return {
                "kind": k,
                "theme_id": theme_id,
                "total": len(raw_list),
                "items": [
                    {
                        "id": it.get("brush_id" if k == "brushes" else "prop_id"),
                        "theme_id": theme_id,
                        "name": it.get("name") or it.get("label") or "",
                        "slot": it.get("slot") or it.get("category") or "",
                    }
                    for it in raw_list[:lim]
                ],
            }
        rows = assets.search_cross_theme_assets(
            kind="brush" if k == "brushes" else "prop",
            q=q,
            theme=str(theme_id or ""),
            limit=lim,
        )
        return {"kind": k, "total": len(rows), "items": rows[:lim]}

    if k == "surfaces":
        rows = assets.list_surfaces()
        if theme_id:
            rows = [r for r in rows if r.get("theme_id") == theme_id]
        if q:
            rows = [r for r in rows if q in str(r.get("theme_id", "")).lower() or q in str(r.get("slot", "")).lower()]
        return {"kind": k, "total": len(rows), "items": rows[:lim]}

    if k == "waters":
        rows = assets.get_waters_catalog(theme=theme_id or None)
        if q:
            rows = [
                r for r in rows
                if q in str(r.get("water_key", "")).lower()
                or q in str(r.get("label", "")).lower()
                or q in str(r.get("theme_id", "")).lower()
            ]
        return {"kind": k, "total": len(rows), "items": rows[:lim]}

    if k == "tiles":
        rows = assets.get_tiles_catalog()
        if q:
            rows = [
                r for r in rows
                if q in str(r.get("tile_key", "")).lower()
                or q in str(r.get("name", "")).lower()
                or q in str(r.get("category", "")).lower()
            ]
        return {
            "kind": k,
            "total": len(rows),
            "items": [
                {
                    "tile_key": r.get("tile_key"),
                    "name": r.get("name"),
                    "category": r.get("category"),
                    "height_type": r.get("height_type"),
                    "buildable_type": r.get("buildable_type"),
                    "passable_mask": r.get("passable_mask"),
                }
                for r in rows[:lim]
            ],
        }

    if k == "traps":
        rows = assets.get_traps_catalog()
        if q:
            rows = [
                r for r in rows
                if q in str(r.get("trap_id", "")).lower()
                or q in str(r.get("name", "")).lower()
                or q in str(r.get("description", "")).lower()
            ]
        return {
            "kind": k,
            "total": len(rows),
            "items": [
                {
                    "trap_id": r.get("trap_id"),
                    "name": r.get("name"),
                    "category": r.get("category"),
                    "description": str(r.get("description") or "")[:120],
                }
                for r in rows[:lim]
            ],
        }

    if k == "enemies":
        rows = assets.get_enemies_catalog()
        if q:
            rows = [
                r for r in rows
                if q in str(r.get("id", "")).lower()
                or q in str(r.get("name", "")).lower()
                or q in str(r.get("appellation", "")).lower()
            ]
        return {
            "kind": k,
            "total": len(rows),
            "items": [
                {
                    "id": r.get("id"),
                    "name": r.get("name"),
                    "appellation": r.get("appellation"),
                    "levelType": r.get("levelType"),
                    "motion": r.get("motion"),
                    "maxHp": r.get("maxHp"),
                    "atk": r.get("atk"),
                    "def": r.get("def"),
                    "magicResistance": r.get("magicResistance"),
                    "moveSpeed": r.get("moveSpeed"),
                    "is_custom": bool(r.get("is_custom")),
                }
                for r in rows[:lim]
            ],
        }

    if k in ("affix_templates", "rune_keys"):
        cat = assets.get_affixes_catalog()
        rows = cat.get("templates" if k == "affix_templates" else "rune_keys") or []
        if q:
            rows = [r for r in rows if q in json.dumps(r, ensure_ascii=False).lower()]
        return {"kind": k, "total": len(rows), "items": rows[:lim]}

    if k == "stages":
        rows = assets.get_stages_catalog()
        if q:
            rows = [
                r for r in rows
                if q in str(r.get("stage_id", "")).lower()
                or q in str(r.get("code", "")).lower()
                or q in str(r.get("name", "")).lower()
            ]
        return {"kind": k, "total": len(rows), "items": rows[:lim]}

    if k == "crisis_stages":
        rows = assets.get_crisis_stages()
        if q:
            rows = [
                r for r in rows
                if q in str(r.get("stage_id", "")).lower()
                or q in str(r.get("name", "")).lower()
                or q in str(r.get("season_name", "")).lower()
            ]
        return {"kind": k, "total": len(rows), "items": rows[:lim]}

    raise ValueError(
        f"Unsupported asset kind: {kind!r}. Valid: themes, tiles, surfaces, brushes, props, waters, "
        "traps, enemies, affix_templates, rune_keys, stages, crisis_stages"
    )


def tool_map_inspect(
    name: str,
    sections: Sequence[str] | None = None,
    *,
    projects_dir: Path = EDITOR_PROJECTS_DIR,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> dict[str, Any]:
    safe, proj = _load_project(name, projects_dir=projects_dir, theme_packs_root=theme_packs_root)
    tile_map = _tiles_index(proj)
    val = validate_project(proj, theme_packs_root=theme_packs_root)

    main_routes = [
        _summarize_route(proj, tile_map, rt, idx, False)
        for idx, rt in enumerate(proj.get("routes") or [])
    ]
    extra_routes = [
        _summarize_route(proj, tile_map, rt, idx, True)
        for idx, rt in enumerate(proj.get("extra_routes") or [])
    ]

    summary: dict[str, Any] = {
        "name": safe,
        "width": proj["width"],
        "height": proj["height"],
        "theme_id": proj.get("theme_id"),
        "mounted_themes": proj.get("mounted_themes") or [],
        "scene_mode": proj.get("scene_mode"),
        "scene_name": proj.get("scene_name"),
        "components": proj.get("components"),
        "level_options": proj.get("level_options"),
        "counts": {
            "brushes": len(proj.get("brushes") or []),
            "props": len(proj.get("props") or []),
            "waters": len(proj.get("waters") or []),
            "traps": len(proj.get("traps") or []),
            "lights": len(proj.get("lights") or []),
            "regions": len(proj.get("regions") or {}),
            "director": len(proj.get("director") or []),
            "enemies": len(proj.get("enemies") or []),
            "routes": len(main_routes),
            "extra_routes": len(extra_routes),
            "waves": len(proj.get("waves") or []),
            "branches": len(proj.get("branches") or {}),
            "affixes": len(proj.get("affixes") or []),
        },
        "ascii_map": _render_ascii_map(proj, tile_map),
        "ascii_legend": "R=start F=flystart B=end #=wall .=road ,=floor ~=water O=hole :=empty T=trap *=other",
        "routes_summary": main_routes,
        "extra_routes_summary": extra_routes,
        "timeline": _summarize_timeline(proj),
        "director_rules": [
            {
                "id": r.get("id"),
                "on": r.get("on"),
                "if": r.get("if"),
                "actions": [a.get("action") for a in (r.get("do") or [])],
            }
            for r in (proj.get("director") or [])
        ],
        "affixes_summary": [
            {
                "id": a.get("id"),
                "name": a.get("name"),
                "scope": a.get("scope"),
                "enabled": a.get("enabled"),
                "score": a.get("score"),
            }
            for a in (proj.get("affixes") or [])
        ],
        "validation": {
            "ok": len(val.get("errors") or []) == 0,
            "errors": val.get("errors") or [],
            "warnings": val.get("warnings") or [],
            "topology_hash": val.get("topology_hash"),
            "visual_hash": val.get("visual_hash"),
        },
    }

    if sections:
        valid_secs = {
            "tiles",
            "brushes",
            "props",
            "waters",
            "traps",
            "lights",
            "lighting",
            "regions",
            "visual_layers",
            "director",
            "enemies",
            "routes",
            "extra_routes",
            "waves",
            "branches",
            "affixes",
            "level_options",
            "options",
            "custom_manifests",
            "surface_overrides",
            "tile_surface_overrides",
        }
        sec_data: dict[str, Any] = {}
        for s in sections:
            if s not in valid_secs:
                raise ValueError(f"Unknown section {s!r}; valid: {sorted(valid_secs)}")
            sec_data[s] = proj.get(s)
        summary["sections"] = sec_data

    return summary


def tool_map_create(
    name: str,
    width: int = 12,
    height: int = 8,
    theme_id: str = "act16side",
    camera_type: str = "none",
    vision_mode: str = "none",
    include_mechanics: bool = False,
    *,
    projects_dir: Path = EDITOR_PROJECTS_DIR,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> dict[str, Any]:
    proj = new_project(
        width=int(width),
        height=int(height),
        theme_id=str(theme_id),
        include_mechanics=bool(include_mechanics),
        name=str(name),
        camera_type=str(camera_type),
        vision_mode=str(vision_mode),
        theme_packs_root=theme_packs_root,
    )
    safe, path, norm = _save_project(name, proj, projects_dir=projects_dir)
    val = validate_project(norm, theme_packs_root=theme_packs_root)
    return {
        "ok": len(val.get("errors") or []) == 0,
        "name": safe,
        "path": str(path),
        "width": norm["width"],
        "height": norm["height"],
        "theme_id": norm["theme_id"],
        "errors": val.get("errors") or [],
        "warnings": val.get("warnings") or [],
    }


def tool_map_import_official(
    stage_id: str,
    name: str | None = None,
    theme_id: str | None = None,
    *,
    projects_dir: Path = EDITOR_PROJECTS_DIR,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> dict[str, Any]:
    proj = import_stage_project(
        str(stage_id).strip(),
        theme_id=theme_id or None,
        name=name or None,
        theme_packs_root=theme_packs_root,
    )
    safe, path, norm = _save_project(name or proj["name"], proj, projects_dir=projects_dir)
    val = validate_project(norm, theme_packs_root=theme_packs_root)
    return {
        "ok": len(val.get("errors") or []) == 0,
        "stage_id": stage_id,
        "name": safe,
        "path": str(path),
        "width": norm["width"],
        "height": norm["height"],
        "scene_mode": norm.get("scene_mode"),
        "scene_name": norm.get("scene_name"),
        "errors": val.get("errors") or [],
        "warnings": val.get("warnings") or [],
    }


def tool_map_edit_terrain(
    name: str,
    ops: Sequence[Mapping[str, Any]],
    *,
    projects_dir: Path = EDITOR_PROJECTS_DIR,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> dict[str, Any]:
    safe, proj = _load_project(name, projects_dir=projects_dir, theme_packs_root=theme_packs_root)
    tile_map = _tiles_index(proj)
    tiles_dirty = False

    for idx, op in enumerate(ops):
        kind = str(op.get("op") or "").strip().lower()
        if kind == "resize":
            nw = max(4, min(64, int(op["width"])))
            nh = max(4, min(48, int(op["height"])))
            proj["width"] = nw
            proj["height"] = nh
            tile_map = {k: v for k, v in tile_map.items() if 0 <= k[0] < nh and 0 <= k[1] < nw}
            tiles_dirty = True
        elif kind == "set_theme":
            tid = str(op["theme_id"]).strip()
            proj["theme_id"] = tid
            if "mounted_themes" in op:
                proj["mounted_themes"] = [str(x) for x in (op.get("mounted_themes") or [])]
            if op.get("reset_lighting"):
                proj["lighting"] = extract_editor_lighting_from_theme(tid, theme_packs_root=theme_packs_root)
            proj["scene_mode"] = "custom"
        elif kind == "set_scene_mode":
            proj["scene_mode"] = str(op["scene_mode"]).strip().lower()
        elif kind == "fill_rect":
            r0, r1 = int(op["r0"]), int(op["r1"])
            c0, c1 = int(op["c0"]), int(op["c1"])
            tk = str(op["tile_key"]).strip()
            for r in range(min(r0, r1), max(r0, r1) + 1):
                for c in range(min(c0, c1), max(c0, c1) + 1):
                    if 0 <= r < proj["height"] and 0 <= c < proj["width"]:
                        tile_map[(r, c)] = _make_tile(r, c, tk, op)
            tiles_dirty = True
        elif kind == "set_tiles":
            for item in op.get("tiles") or []:
                r, c = int(item["row"]), int(item["col"])
                if not (0 <= r < proj["height"] and 0 <= c < proj["width"]):
                    raise ValueError(f"op[{idx}] set_tiles out of bounds: ({r},{c})")
                tk = str(item.get("tile_key") or tile_map.get((r, c), {}).get("tile_key") or "tile_road")
                tile_map[(r, c)] = _make_tile(r, c, tk, item)
            tiles_dirty = True
        elif kind == "set_surface_override":
            slot = str(op["slot"]).strip()
            so = proj.setdefault("surface_overrides", {})
            if op.get("clear"):
                so.pop(slot, None)
            else:
                so[slot] = {
                    "theme_id": str(op["theme_id"]).strip(),
                    "slot": str(op.get("source_slot") or slot).strip(),
                }
        elif kind == "set_brushes":
            proj["brushes"] = copy.deepcopy(list(op.get("brushes") or []))
        elif kind == "add_brushes":
            proj.setdefault("brushes", []).extend(copy.deepcopy(list(op.get("brushes") or [])))
        elif kind == "clear_brushes":
            proj["brushes"] = []
        elif kind == "set_props":
            proj["props"] = copy.deepcopy(list(op.get("props") or []))
        elif kind == "add_props":
            proj.setdefault("props", []).extend(copy.deepcopy(list(op.get("props") or [])))
        elif kind == "remove_props":
            names_rm = set(str(x) for x in (op.get("names") or []))
            idxs_rm = set(int(x) for x in (op.get("indices") or []))
            proj["props"] = [
                p for i, p in enumerate(proj.get("props") or [])
                if i not in idxs_rm and str(p.get("name") or "") not in names_rm
            ]
        elif kind == "set_waters":
            proj["waters"] = copy.deepcopy(list(op.get("waters") or []))
        elif kind == "add_water":
            proj.setdefault("waters", []).append(copy.deepcopy(dict(op["water"])))
        elif kind == "remove_water":
            wname = op.get("name")
            widx = op.get("index")
            proj["waters"] = [
                w for i, w in enumerate(proj.get("waters") or [])
                if (widx is None or i != int(widx)) and (not wname or str(w.get("name") or "") != str(wname))
            ]
        elif kind == "set_lights":
            proj["lights"] = copy.deepcopy(list(op.get("lights") or []))
        elif kind == "set_lighting":
            lg = proj.setdefault("lighting", {})
            lg.update(copy.deepcopy(dict(op.get("patch") or {})))
        elif kind == "set_camera":
            cam = proj.setdefault("components", {}).setdefault("camera", {})
            cam.update(copy.deepcopy(dict(op.get("camera") or {})))
        elif kind == "set_vision":
            vis = proj.setdefault("components", {}).setdefault("vision", {})
            vis["mode"] = str(op.get("mode") or "none")
        else:
            raise ValueError(f"Unsupported terrain op[{idx}]: {kind!r}")

    if tiles_dirty:
        _write_tiles_grid(proj, tile_map)

    safe, path, norm = _save_project(safe, proj, projects_dir=projects_dir)
    val = validate_project(norm, theme_packs_root=theme_packs_root)
    return {
        "ok": len(val.get("errors") or []) == 0,
        "name": safe,
        "path": str(path),
        "applied_ops": len(ops),
        "ascii_map": _render_ascii_map(norm, _tiles_index(norm)),
        "errors": val.get("errors") or [],
        "warnings": val.get("warnings") or [],
        "topology_hash": val.get("topology_hash"),
        "visual_hash": val.get("visual_hash"),
    }


def tool_map_edit_mechanics(
    name: str,
    ops: Sequence[Mapping[str, Any]],
    *,
    projects_dir: Path = EDITOR_PROJECTS_DIR,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> dict[str, Any]:
    safe, proj = _load_project(name, projects_dir=projects_dir, theme_packs_root=theme_packs_root)

    for idx, op in enumerate(ops):
        kind = str(op.get("op") or "").strip().lower()
        if kind == "set_traps":
            proj["traps"] = copy.deepcopy(list(op.get("traps") or []))
        elif kind == "add_trap":
            proj.setdefault("traps", []).append(copy.deepcopy(dict(op["trap"])))
        elif kind == "remove_trap":
            alias = op.get("alias")
            tidx = op.get("index")
            proj["traps"] = [
                t for i, t in enumerate(proj.get("traps") or [])
                if (tidx is None or i != int(tidx)) and (not alias or str(t.get("alias") or "") != str(alias))
            ]
        elif kind == "set_region":
            rname = str(op["name"]).strip()
            proj.setdefault("regions", {})[rname] = copy.deepcopy(dict(op["region"]))
        elif kind == "remove_region":
            proj.setdefault("regions", {}).pop(str(op["name"]).strip(), None)
        elif kind == "set_visual_layers":
            proj["visual_layers"] = copy.deepcopy(list(op.get("visual_layers") or []))
        elif kind == "set_vars":
            proj["vars"] = copy.deepcopy(dict(op.get("vars") or {}))
        elif kind == "set_director":
            proj["director"] = copy.deepcopy(list(op.get("director") or []))
        elif kind == "upsert_director_rule":
            rule = copy.deepcopy(dict(op["rule"]))
            rid = str(rule.get("id") or "").strip()
            if not rid:
                raise ValueError(f"op[{idx}] upsert_director_rule requires rule.id")
            rules = proj.setdefault("director", [])
            replaced = False
            for i, cur in enumerate(rules):
                if str(cur.get("id") or "") == rid:
                    rules[i] = rule
                    replaced = True
                    break
            if not replaced:
                rules.append(rule)
        elif kind == "remove_director_rule":
            rid = str(op["id"]).strip()
            proj["director"] = [r for r in (proj.get("director") or []) if str(r.get("id") or "") != rid]
        elif kind == "set_level_options":
            lo = proj.setdefault("level_options", {})
            lo.update(copy.deepcopy(dict(op.get("level_options") or {})))
        elif kind == "set_affixes":
            proj["affixes"] = copy.deepcopy(list(op.get("affixes") or []))
        elif kind == "upsert_affix":
            af = copy.deepcopy(dict(op["affix"]))
            aid = str(af.get("id") or "").strip()
            if not aid:
                raise ValueError(f"op[{idx}] upsert_affix requires affix.id")
            arr = proj.setdefault("affixes", [])
            replaced = False
            for i, cur in enumerate(arr):
                if str(cur.get("id") or "") == aid:
                    arr[i] = af
                    replaced = True
                    break
            if not replaced:
                arr.append(af)
        elif kind == "remove_affix":
            aid = str(op["id"]).strip()
            proj["affixes"] = [a for a in (proj.get("affixes") or []) if str(a.get("id") or "") != aid]
        elif kind == "toggle_affix":
            aid = str(op["id"]).strip()
            for a in proj.get("affixes") or []:
                if str(a.get("id") or "") == aid:
                    a["enabled"] = bool(op["enabled"])
                    break
        else:
            raise ValueError(f"Unsupported mechanics op[{idx}]: {kind!r}")

    safe, path, norm = _save_project(safe, proj, projects_dir=projects_dir)
    val = validate_project(norm, theme_packs_root=theme_packs_root)
    return {
        "ok": len(val.get("errors") or []) == 0,
        "name": safe,
        "path": str(path),
        "applied_ops": len(ops),
        "errors": val.get("errors") or [],
        "warnings": val.get("warnings") or [],
        "hints": compute_component_hints(norm),
    }


def tool_map_edit_routes(
    name: str,
    ops: Sequence[Mapping[str, Any]],
    *,
    projects_dir: Path = EDITOR_PROJECTS_DIR,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> dict[str, Any]:
    safe, proj = _load_project(name, projects_dir=projects_dir, theme_packs_root=theme_packs_root)

    for idx, op in enumerate(ops):
        kind = str(op.get("op") or "").strip().lower()
        is_extra = bool(op.get("is_extra", False))
        pool_key = "extra_routes" if is_extra else "routes"
        pool = proj.setdefault(pool_key, [])

        if kind == "set_routes":
            proj[pool_key] = [_build_route_dict(r) for r in (op.get("routes") or [])]
        elif kind == "add_route":
            pool.append(_build_route_dict(op["route"]))
        elif kind == "update_route":
            ridx = int(op["index"])
            if not (0 <= ridx < len(pool)):
                raise IndexError(f"op[{idx}] route index out of range: {ridx}")
            pool[ridx] = _build_route_dict(op["route"])
        elif kind == "remove_route":
            ridx = int(op["index"])
            if not (0 <= ridx < len(pool)):
                raise IndexError(f"op[{idx}] route index out of range: {ridx}")
            pool.pop(ridx)
        else:
            raise ValueError(f"Unsupported route op[{idx}]: {kind!r}")

    safe, path, norm = _save_project(safe, proj, projects_dir=projects_dir)
    tile_map = _tiles_index(norm)
    val = validate_project(norm, theme_packs_root=theme_packs_root)
    return {
        "ok": len(val.get("errors") or []) == 0,
        "name": safe,
        "path": str(path),
        "routes_summary": [
            _summarize_route(norm, tile_map, rt, i, False) for i, rt in enumerate(norm.get("routes") or [])
        ],
        "extra_routes_summary": [
            _summarize_route(norm, tile_map, rt, i, True) for i, rt in enumerate(norm.get("extra_routes") or [])
        ],
        "errors": val.get("errors") or [],
        "warnings": val.get("warnings") or [],
    }


def tool_map_edit_waves(
    name: str,
    ops: Sequence[Mapping[str, Any]],
    *,
    projects_dir: Path = EDITOR_PROJECTS_DIR,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> dict[str, Any]:
    safe, proj = _load_project(name, projects_dir=projects_dir, theme_packs_root=theme_packs_root)
    assets = _get_assets(theme_packs_root)

    def _sync_action_refs(act: Mapping[str, Any]) -> None:
        if int(act.get("actionType", 0)) in (0, 5) and act.get("key"):
            _ensure_enemy_and_manifest(proj, str(act["key"]), assets)

    for idx, op in enumerate(ops):
        kind = str(op.get("op") or "").strip().lower()
        if kind == "set_enemies":
            proj["enemies"] = copy.deepcopy(list(op.get("enemies") or []))
            for e in proj["enemies"]:
                if isinstance(e, Mapping) and e.get("id"):
                    _ensure_enemy_and_manifest(proj, str(e["id"]), assets)
        elif kind == "upsert_enemy":
            en = copy.deepcopy(dict(op["enemy"]))
            eid = str(en["id"]).strip()
            enemies = proj.setdefault("enemies", [])
            replaced = False
            for i, cur in enumerate(enemies):
                if str(cur.get("id") or "") == eid:
                    enemies[i] = en
                    replaced = True
                    break
            if not replaced:
                enemies.append(en)
            _ensure_enemy_and_manifest(proj, eid, assets)
        elif kind == "remove_enemy":
            eid = str(op["id"]).strip()
            proj["enemies"] = [e for e in (proj.get("enemies") or []) if str(e.get("id") or "") != eid]
        elif kind == "add_custom_manifest":
            mp = str(op["manifest_path"]).strip()
            mfs = proj.setdefault("custom_manifests", [])
            if mp and mp not in mfs:
                mfs.append(mp)
        elif kind == "remove_custom_manifest":
            mp = str(op["manifest_path"]).strip()
            proj["custom_manifests"] = [m for m in (proj.get("custom_manifests") or []) if m != mp]
        elif kind == "set_waves":
            waves_new: list[dict[str, Any]] = []
            for w in op.get("waves") or []:
                frags_new = []
                for f in w.get("fragments") or []:
                    acts_new = [_build_action_dict(a, is_branch=False) for a in (f.get("actions") or [])]
                    for a in acts_new:
                        _sync_action_refs(a)
                    frags_new.append({"preDelay": float(f.get("preDelay", f.get("pre_delay", 0.0))), "actions": acts_new})
                waves_new.append(
                    {
                        "preDelay": float(w.get("preDelay", w.get("pre_delay", 0.0))),
                        "postDelay": float(w.get("postDelay", w.get("post_delay", 0.0))),
                        "maxTimeWaitingForNextWave": float(
                            w.get("maxTimeWaitingForNextWave", w.get("max_wait_next", -1.0))
                        ),
                        "fragments": frags_new,
                    }
                )
            proj["waves"] = waves_new
        elif kind == "add_action":
            scope = str(op.get("scope") or "main").strip().lower()
            is_branch = scope == "branch"
            act = _build_action_dict(op["action"], is_branch=is_branch)
            _sync_action_refs(act)
            if not is_branch:
                wi = int(op.get("wave_idx", 0))
                fi = int(op.get("frag_idx", 0))
                ws = proj.setdefault("waves", [])
                while len(ws) <= wi:
                    ws.append({"preDelay": 0.0, "postDelay": 0.0, "maxTimeWaitingForNextWave": -1.0, "fragments": []})
                frags = ws[wi].setdefault("fragments", [])
                while len(frags) <= fi:
                    frags.append({"preDelay": 0.0, "actions": []})
                arr = frags[fi].setdefault("actions", [])
            else:
                bn = str(op["branch"]).strip()
                pi = int(op.get("phase_idx", 0))
                br = proj.setdefault("branches", {}).setdefault(bn, {"phases": []})
                phs = br.setdefault("phases", [])
                while len(phs) <= pi:
                    phs.append({"preDelay": 0.0, "actions": []})
                arr = phs[pi].setdefault("actions", [])
            ins = op.get("insert_idx")
            if ins is None:
                arr.append(act)
            else:
                arr.insert(max(0, min(len(arr), int(ins))), act)
        elif kind == "remove_action":
            scope = str(op.get("scope") or "main").strip().lower()
            ai = int(op["act_idx"])
            if scope == "branch":
                arr = proj["branches"][str(op["branch"])]["phases"][int(op.get("phase_idx", 0))]["actions"]
            else:
                arr = proj["waves"][int(op.get("wave_idx", 0))]["fragments"][int(op.get("frag_idx", 0))]["actions"]
            arr.pop(ai)
        elif kind == "set_branch":
            bn = str(op["branch"]).strip()
            phases_in = op.get("phases") or []
            phases_new = []
            for ph in phases_in:
                acts_new = [_build_action_dict(a, is_branch=True) for a in (ph.get("actions") or [])]
                for a in acts_new:
                    _sync_action_refs(a)
                phases_new.append({"preDelay": float(ph.get("preDelay", ph.get("pre_delay", 0.0))), "actions": acts_new})
            proj.setdefault("branches", {})[bn] = {"phases": phases_new}
        elif kind == "remove_branch":
            proj.setdefault("branches", {}).pop(str(op["branch"]).strip(), None)
        elif kind == "set_branches":
            out_br: dict[str, Any] = {}
            for bn, br in (op.get("branches") or {}).items():
                phases_new = []
                for ph in br.get("phases") or []:
                    acts_new = [_build_action_dict(a, is_branch=True) for a in (ph.get("actions") or [])]
                    for a in acts_new:
                        _sync_action_refs(a)
                    phases_new.append(
                        {"preDelay": float(ph.get("preDelay", ph.get("pre_delay", 0.0))), "actions": acts_new}
                    )
                out_br[str(bn)] = {"phases": phases_new}
            proj["branches"] = out_br
        else:
            raise ValueError(f"Unsupported wave op[{idx}]: {kind!r}")

    safe, path, norm = _save_project(safe, proj, projects_dir=projects_dir)
    val = validate_project(norm, theme_packs_root=theme_packs_root)
    return {
        "ok": len(val.get("errors") or []) == 0,
        "name": safe,
        "path": str(path),
        "timeline": _summarize_timeline(norm),
        "errors": val.get("errors") or [],
        "warnings": val.get("warnings") or [],
    }


def tool_map_validate(
    name: str,
    difficulty: str = "NORMAL",
    selected_affix_ids: Sequence[str] | None = None,
    *,
    projects_dir: Path = EDITOR_PROJECTS_DIR,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> dict[str, Any]:
    safe, proj = _load_project(name, projects_dir=projects_dir, theme_packs_root=theme_packs_root)
    compiled = compile_project(
        proj,
        theme_packs_root=theme_packs_root,
        difficulty=str(difficulty or "NORMAL"),
        selected_affix_ids=list(selected_affix_ids) if selected_affix_ids is not None else None,
    )
    tile_map = _tiles_index(proj)
    unreachable_routes = [
        r["label"]
        for r in (
            [_summarize_route(proj, tile_map, rt, i, False) for i, rt in enumerate(proj.get("routes") or [])]
            + [_summarize_route(proj, tile_map, rt, i, True) for i, rt in enumerate(proj.get("extra_routes") or [])]
        )
        if not r.get("empty") and not r.get("reachable", True)
    ]
    return {
        "ok": len(compiled.errors) == 0,
        "name": safe,
        "difficulty": difficulty,
        "scene_name": compiled.scene_name,
        "use_native_scene": compiled.use_native_scene,
        "topology_hash": compiled.topology_hash,
        "visual_hash": compiled.visual_hash,
        "active_affix_count": compiled.active_affix_count,
        "total_score": compiled.total_score,
        "rune_package_count": len(compiled.rune_packages),
        "unreachable_routes": unreachable_routes,
        "errors": compiled.errors,
        "warnings": compiled.warnings,
        "hints": compute_component_hints(proj),
    }


def tool_map_render_preview(
    name: str,
    force_reload: bool = False,
    server_url: str = "http://127.0.0.1:8766",
    *,
    projects_dir: Path = EDITOR_PROJECTS_DIR,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> dict[str, Any]:
    safe, proj = _load_project(name, projects_dir=projects_dir, theme_packs_root=theme_packs_root)
    out_dir = (TMP_QA_ROOT / "ai_map_preview" / safe).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # Prefer reusing a running warm map_editor server when available (~1.2s vs cold Unity boot)
    if server_url:
        try:
            req_body = json.dumps(
                {"project": proj, "force_reload": bool(force_reload)},
                ensure_ascii=False,
            ).encode("utf-8")
            req = urllib.request.Request(
                f"{server_url.rstrip('/')}/api/preview/render",
                data=req_body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=180.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if data.get("ok"):
                saved_views: list[dict[str, Any]] = []
                views = data.get("views") or []
                for idx, v in enumerate(views):
                    png_url = v.get("png_url") or data.get("png_url")
                    if not png_url:
                        continue
                    full_url = f"{server_url.rstrip('/')}{png_url}" if str(png_url).startswith("/") else str(png_url)
                    png_bytes = urllib.request.urlopen(full_url, timeout=30.0).read()
                    vid = sanitize_name(str(v.get("id") or f"view_{idx}"))
                    fpath = out_dir / f"{vid}.png"
                    fpath.write_bytes(png_bytes)
                    saved_views.append(
                        {
                            "id": v.get("id"),
                            "label": v.get("label"),
                            "offset": v.get("offset"),
                            "path": str(fpath),
                        }
                    )
                if not saved_views and data.get("png_url"):
                    png_url = data["png_url"]
                    full_url = f"{server_url.rstrip('/')}{png_url}" if str(png_url).startswith("/") else str(png_url)
                    fpath = out_dir / "view_0.png"
                    fpath.write_bytes(urllib.request.urlopen(full_url, timeout=30.0).read())
                    saved_views.append({"id": "view_0", "label": "初始视角", "path": str(fpath)})
                return {
                    "ok": True,
                    "via": "warm_editor_server",
                    "name": safe,
                    "mode": data.get("mode"),
                    "total_ms": data.get("total_ms"),
                    "views": saved_views,
                    "warnings": data.get("warnings") or [],
                }
        except (urllib.error.URLError, TimeoutError, OSError):
            pass

    from map_editor.render import RenderEngine

    engine = RenderEngine(slot="ai_map_preview", theme_packs_root=theme_packs_root)
    try:
        frame = engine.render_project(proj, force_reload_level=bool(force_reload))
        saved_views = []
        for idx, vf in enumerate(frame.views or []):
            vid = sanitize_name(str(vf.id or f"view_{idx}"))
            fpath = out_dir / f"{vid}.png"
            fpath.write_bytes(vf.get_png_bytes())
            saved_views.append(
                {
                    "id": vf.id,
                    "label": vf.label,
                    "offset": list(vf.offset),
                    "path": str(fpath),
                }
            )
        if not saved_views:
            fpath = out_dir / "view_0.png"
            fpath.write_bytes(frame.get_png_bytes())
            saved_views.append({"id": "view_0", "label": "初始视角", "path": str(fpath)})
        return {
            "ok": len(frame.errors) == 0,
            "via": "standalone_render_engine",
            "name": safe,
            "mode": frame.mode,
            "timings_ms": frame.timings_ms,
            "views": saved_views,
            "errors": frame.errors,
            "warnings": frame.warnings,
        }
    finally:
        engine.stop()


def tool_map_playtest(
    name: str,
    squad: Sequence[Mapping[str, Any]] | None = None,
    mode: str = "dry_run",
    difficulty: str = "NORMAL",
    selected_affix_ids: Sequence[str] | None = None,
    frames: int = 300,
    *,
    projects_dir: Path = EDITOR_PROJECTS_DIR,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> dict[str, Any]:
    safe, proj = _load_project(name, projects_dir=projects_dir, theme_packs_root=theme_packs_root)
    eff_squad = (
        [dict(s) for s in squad]
        if squad
        else [{"id": "char_1035_wisdel", "skill_slot": 3, "evolve": 2, "level": 90, "is_custom": False}]
    )
    m = str(mode or "dry_run").strip().lower()
    if m in ("dry_run", "validate_dry_run"):
        res = PlaySessionLauncher().launch(
            mode="validate_dry_run",
            target="project",
            project=proj,
            squad=eff_squad,
            difficulty=str(difficulty or "NORMAL"),
            selected_affix_ids=list(selected_affix_ids) if selected_affix_ids is not None else None,
        )
        return {"name": safe, **res}

    if m == "smoke":
        from map_editor.render import RenderEngine

        engine = RenderEngine(slot="ai_map_playtest", theme_packs_root=theme_packs_root)
        try:
            first_op = str(eff_squad[0].get("id") or "char_180_amgoat")
            frame = engine.playtest_project(proj, deploy_op=first_op, frames=max(30, int(frames)))
            out_dir = (TMP_QA_ROOT / "ai_map_playtest" / safe).resolve()
            out_dir.mkdir(parents=True, exist_ok=True)
            fpath = out_dir / "playtest_final.png"
            fpath.write_bytes(frame.get_png_bytes())
            return {
                "ok": len(frame.errors) == 0,
                "name": safe,
                "mode": "smoke",
                "frames": int(frames),
                "screenshot_path": str(fpath),
                "timings_ms": frame.timings_ms,
                "errors": frame.errors,
                "warnings": frame.warnings,
            }
        finally:
            engine.stop()

    raise ValueError(f"Unsupported playtest mode: {mode!r} (valid: dry_run, smoke)")


def tool_map_export_bundle(
    name: str,
    out_name: str | None = None,
    *,
    projects_dir: Path = EDITOR_PROJECTS_DIR,
    bundles_dir: Path = EXPORT_BUNDLES_DIR,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> dict[str, Any]:
    safe, proj = _load_project(name, projects_dir=projects_dir, theme_packs_root=theme_packs_root)
    compiled = compile_project(proj, theme_packs_root=theme_packs_root)
    if compiled.errors:
        raise ValueError(f"Cannot export invalid project {safe!r}: {compiled.errors}")
    target = sanitize_name(out_name or safe)
    out_dir = (Path(bundles_dir) / target).resolve()
    compiled.builder.export_bundle(out_dir, custom_level=compiled.level_builder)
    files = sorted(str(p.relative_to(out_dir)) for p in out_dir.rglob("*") if p.is_file())
    mf = read_json_if_exists(out_dir / "bundle_manifest.json", {})
    return {
        "ok": True,
        "name": target,
        "bundle_dir": str(out_dir),
        "file_count": len(files),
        "files": files,
        "manifest": mf,
        "warnings": compiled.warnings,
    }


# ---------------------------------------------------------------------------
# Unified MCP / CLI Tool Registry
# ---------------------------------------------------------------------------

MAP_TOOLS_SPEC: list[dict[str, Any]] = [
    {
        "name": "map_list",
        "description": "List all saved EditorProject maps under ark-battle/state/editor_projects/ and starter templates.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "map_search_assets",
        "description": "Search official & custom map catalogs (themes, tiles, surfaces, brushes, props, waters, traps, enemies, affix_templates, rune_keys, stages, crisis_stages). Pass enemy_id with kind='enemies' for full enemy stats/skills/blackboard.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": [
                        "themes",
                        "tiles",
                        "surfaces",
                        "brushes",
                        "props",
                        "waters",
                        "traps",
                        "enemies",
                        "affix_templates",
                        "rune_keys",
                        "stages",
                        "crisis_stages",
                    ],
                },
                "query": {"type": "string", "default": ""},
                "theme_id": {"type": "string"},
                "enemy_id": {"type": "string"},
                "limit": {"type": "integer", "default": 20},
            },
            "required": ["kind"],
        },
    },
    {
        "name": "map_inspect",
        "description": "Inspect a saved map project (or template:<id>): returns ASCII map, route reachability & distances, wave/branch timelines, Director summary, affixes, validation status, and optional raw JSON sections.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "sections": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["name"],
        },
    },
    {
        "name": "map_create",
        "description": "Create and save a new EditorProject JSON map.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "width": {"type": "integer", "default": 12},
                "height": {"type": "integer", "default": 8},
                "theme_id": {"type": "string", "default": "act16side"},
                "camera_type": {"type": "string", "enum": ["none", "draggable", "scripted_move"], "default": "none"},
                "vision_mode": {
                    "type": "string",
                    "enum": ["none", "night", "pollute", "fog", "sight", "night+pollute"],
                    "default": "none",
                },
                "include_mechanics": {"type": "boolean", "default": False},
            },
            "required": ["name"],
        },
    },
    {
        "name": "map_import_official",
        "description": "Losslessly import an official Arknights stage or Crisis Contract stage as an editable EditorProject.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "stage_id": {"type": "string", "description": "Stage code (e.g. HS-8, 1-7) or stageId/levelId"},
                "name": {"type": "string"},
                "theme_id": {"type": "string"},
            },
            "required": ["stage_id"],
        },
    },
    {
        "name": "map_edit_terrain",
        "description": "Apply ordered Layer-1 terrain/visual/camera/vision patch ops (resize, set_theme, set_scene_mode, fill_rect, set_tiles, set_surface_override, set_brushes, add_brushes, clear_brushes, set_props, add_props, remove_props, set_waters, add_water, remove_water, set_lights, set_lighting, set_camera, set_vision).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "ops": {"type": "array", "items": {"type": "object"}},
            },
            "required": ["name", "ops"],
        },
    },
    {
        "name": "map_edit_mechanics",
        "description": "Apply ordered Layer-2 & Layer-4 mechanics patch ops (set_traps, add_trap, remove_trap, set_region, remove_region, set_visual_layers, set_vars, set_director, upsert_director_rule, remove_director_rule, set_level_options, set_affixes, upsert_affix, remove_affix, toggle_affix).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "ops": {"type": "array", "items": {"type": "object"}},
            },
            "required": ["name", "ops"],
        },
    },
    {
        "name": "map_edit_routes",
        "description": "Apply ordered route patch ops (set_routes, add_route, update_route, remove_route) on main routes (is_extra=false) or branch extra_routes (is_extra=true). Supports concise stops[] shorthand that compiles into NRE-safe 2.8.01 checkpoints[].",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "ops": {"type": "array", "items": {"type": "object"}},
            },
            "required": ["name", "ops"],
        },
    },
    {
        "name": "map_edit_waves",
        "description": "Apply ordered enemy/wave/branch patch ops (set_enemies, upsert_enemy, remove_enemy, add_custom_manifest, remove_custom_manifest, set_waves, add_action, remove_action, set_branch, remove_branch, set_branches). Auto-registers enemies & custom_manifests.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "ops": {"type": "array", "items": {"type": "object"}},
            },
            "required": ["name", "ops"],
        },
    },
    {
        "name": "map_validate",
        "description": "Compile and validate a saved map project against 2.8.01 LevelData, route reachability, affixes, and 3-tier hashes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "difficulty": {"type": "string", "enum": ["NORMAL", "FOUR_STAR"], "default": "NORMAL"},
                "selected_affix_ids": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["name"],
        },
    },
    {
        "name": "map_render_preview",
        "description": "Render real 3D multi-view PNG screenshots of a saved map project (reusing warm map_editor server if running) and return exact file paths.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "force_reload": {"type": "boolean", "default": False},
                "server_url": {"type": "string", "default": "http://127.0.0.1:8766"},
            },
            "required": ["name"],
        },
    },
    {
        "name": "map_playtest",
        "description": "Run preflight launch dry-run (mode='dry_run') or 30Hz headless smoke playtest (mode='smoke') on a saved map project.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "squad": {"type": "array", "items": {"type": "object"}},
                "mode": {"type": "string", "enum": ["dry_run", "smoke"], "default": "dry_run"},
                "difficulty": {"type": "string", "enum": ["NORMAL", "FOUR_STAR"], "default": "NORMAL"},
                "selected_affix_ids": {"type": "array", "items": {"type": "string"}},
                "frames": {"type": "integer", "default": 300},
            },
            "required": ["name"],
        },
    },
    {
        "name": "map_export_bundle",
        "description": "Export a Windows-portable standalone custom map bundle from a saved EditorProject.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "out_name": {"type": "string"},
            },
            "required": ["name"],
        },
    },
]

MAP_TOOL_NAMES: frozenset[str] = frozenset(t["name"] for t in MAP_TOOLS_SPEC)


def call_map_tool(
    name: str,
    arguments: Mapping[str, Any] | None = None,
    *,
    projects_dir: Path = EDITOR_PROJECTS_DIR,
    bundles_dir: Path = EXPORT_BUNDLES_DIR,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> Any:
    args = dict(arguments or {})
    if name == "map_list":
        return tool_map_list(projects_dir=projects_dir, theme_packs_root=theme_packs_root)
    if name == "map_search_assets":
        return tool_map_search_assets(
            kind=str(args["kind"]),
            query=str(args.get("query") or ""),
            theme_id=args.get("theme_id"),
            limit=int(args.get("limit") or 20),
            enemy_id=args.get("enemy_id"),
            theme_packs_root=theme_packs_root,
        )
    if name == "map_inspect":
        return tool_map_inspect(
            name=str(args["name"]),
            sections=args.get("sections"),
            projects_dir=projects_dir,
            theme_packs_root=theme_packs_root,
        )
    if name == "map_create":
        return tool_map_create(
            name=str(args["name"]),
            width=int(args.get("width", 12)),
            height=int(args.get("height", 8)),
            theme_id=str(args.get("theme_id") or "act16side"),
            camera_type=str(args.get("camera_type") or "none"),
            vision_mode=str(args.get("vision_mode") or "none"),
            include_mechanics=bool(args.get("include_mechanics", False)),
            projects_dir=projects_dir,
            theme_packs_root=theme_packs_root,
        )
    if name == "map_import_official":
        return tool_map_import_official(
            stage_id=str(args["stage_id"]),
            name=args.get("name"),
            theme_id=args.get("theme_id"),
            projects_dir=projects_dir,
            theme_packs_root=theme_packs_root,
        )
    if name == "map_edit_terrain":
        return tool_map_edit_terrain(
            name=str(args["name"]),
            ops=args.get("ops") or [],
            projects_dir=projects_dir,
            theme_packs_root=theme_packs_root,
        )
    if name == "map_edit_mechanics":
        return tool_map_edit_mechanics(
            name=str(args["name"]),
            ops=args.get("ops") or [],
            projects_dir=projects_dir,
            theme_packs_root=theme_packs_root,
        )
    if name == "map_edit_routes":
        return tool_map_edit_routes(
            name=str(args["name"]),
            ops=args.get("ops") or [],
            projects_dir=projects_dir,
            theme_packs_root=theme_packs_root,
        )
    if name == "map_edit_waves":
        return tool_map_edit_waves(
            name=str(args["name"]),
            ops=args.get("ops") or [],
            projects_dir=projects_dir,
            theme_packs_root=theme_packs_root,
        )
    if name == "map_validate":
        return tool_map_validate(
            name=str(args["name"]),
            difficulty=str(args.get("difficulty") or "NORMAL"),
            selected_affix_ids=args.get("selected_affix_ids"),
            projects_dir=projects_dir,
            theme_packs_root=theme_packs_root,
        )
    if name == "map_render_preview":
        return tool_map_render_preview(
            name=str(args["name"]),
            force_reload=bool(args.get("force_reload", False)),
            server_url=str(args.get("server_url") or "http://127.0.0.1:8766"),
            projects_dir=projects_dir,
            theme_packs_root=theme_packs_root,
        )
    if name == "map_playtest":
        return tool_map_playtest(
            name=str(args["name"]),
            squad=args.get("squad"),
            mode=str(args.get("mode") or "dry_run"),
            difficulty=str(args.get("difficulty") or "NORMAL"),
            selected_affix_ids=args.get("selected_affix_ids"),
            frames=int(args.get("frames") or 300),
            projects_dir=projects_dir,
            theme_packs_root=theme_packs_root,
        )
    if name == "map_export_bundle":
        return tool_map_export_bundle(
            name=str(args["name"]),
            out_name=args.get("out_name"),
            projects_dir=projects_dir,
            bundles_dir=bundles_dir,
            theme_packs_root=theme_packs_root,
        )
    raise KeyError(f"Unknown map tool: {name}")
