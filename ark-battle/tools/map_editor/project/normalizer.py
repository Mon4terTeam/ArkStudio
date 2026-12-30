"""Backend SSOT project normalization, Layer 3 schema normalization, and manifest merging."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import copy
from pathlib import Path
from typing import Any

from map_editor._paths import (
    REPO_ROOT,
    TMP_QA_ROOT,
    ensure_sys_paths,
    resolve_repo_manifest_path,
)
from map_editor.catalogs.official_game import (
    ENEMY_DETAIL_ATTR_DEFAULTS,
    ENEMY_DETAIL_ATTR_INT_KEYS,
    ENEMY_DETAIL_IMMUNITY_KEYS,
    get_official_enemy_detail,
)
from map_editor.project.models import normalize_scene_mode, normalize_scene_name

ensure_sys_paths()

from arkbattle.packs import AssemblyRequest, LaunchAssembler, PackRegistry  # noqa: E402
from custom_map_kit.builder import (  # noqa: E402
    normalize_camera_component,
    normalize_vision_component,
)

DEFAULT_LIGHTING_STATE: dict[str, Any] = {
    "exposure": 1.0,
    "mood": None,
    "shadow_profile": None,
    "cast_from_backdrop": True,
    "sun_euler": [24.0, -28.0, 0.0],
    "sun_color": [1.0, 0.97, 0.93],
    "sun_intensity": 1.05,
    "shadow_strength": 0.45,
    "ambient_sky": [0.70, 0.77, 0.89],
    "ambient_equator": [0.56, 0.62, 0.72],
    "ambient_ground": [0.38, 0.42, 0.50],
    "area_scale": 0.45,
    "point_scale": 0.90,
    "backdrop_color": [0.12, 0.16, 0.22],
}

_CHECKPOINT_TYPE_ENUM: dict[str, int] = {
    "MOVE": 0,
    "WAIT_FOR_SECONDS": 1,
    "WAIT_FOR_PLAY_TIME": 2,
    "WAIT_CURRENT_FRAGMENT_TIME": 3,
    "WAIT_CURRENT_WAVE_TIME": 4,
    "DISAPPEAR": 5,
    "APPEAR_AT_POS": 6,
    "ALERT": 7,
    "PATROL_MOVE": 8,
    "WAIT_BOSSRUSH_WAVE": 9,
    "MAP_OFFSET_MOVE": 10,
}

_RANDOM_TYPE_ENUM: dict[str, int] = {
    "ALWAYS": 0,
    "PER_DAY": 1,
    "NEVER": 2,
    "PER_SETTLE_DAY": 3,
    "PER_SEASON": 4,
}

_REFRESH_TYPE_ENUM: dict[str, int] = {
    "ALWAYS": 0,
    "PER_DAY": 1,
    "NEVER": 2,
    "PER_SETTLE_DAY": 3,
    "PER_SEASON": 4,
}

_ACTION_TYPE_ENUM: dict[str, int] = {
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

_ENEMY_LEVEL_TYPE_TO_INT: dict[str, int] = {"NORMAL": 0, "ELITE": 1, "BOSS": 2}
_ENEMY_LEVEL_TYPE_FROM_INT: dict[int, str] = {v: k for k, v in _ENEMY_LEVEL_TYPE_TO_INT.items()}

_ENEMY_MOTION_TO_INT: dict[str, int] = {"WALK": 0, "FLY": 1}
_ENEMY_MOTION_FROM_INT: dict[int, str] = {v: k for k, v in _ENEMY_MOTION_TO_INT.items()}

_ENEMY_APPLY_WAY_TO_INT: dict[str, int] = {"NONE": 0, "MELEE": 1, "RANGED": 2, "ALL": 3}
_ENEMY_APPLY_WAY_FROM_INT: dict[int, str] = {v: k for k, v in _ENEMY_APPLY_WAY_TO_INT.items()}

_ENEMY_SP_TYPE_TO_INT: dict[str, int] = {
    "NONE": 0,
    "INCREASE_WITH_TIME": 1,
    "INCREASE_WHEN_ATTACK": 2,
    "INCREASE_WHEN_TAKEN_DAMAGE": 4,
    "ATTACK_OR_DAMAGE": 6,
    "ALL": 7,
}

_ENEMY_ATTR_INT_KEYS: tuple[str, ...] = tuple(
    k for k in ENEMY_DETAIL_ATTR_DEFAULTS if k in ENEMY_DETAIL_ATTR_INT_KEYS
)
_ENEMY_ATTR_FLOAT_KEYS: tuple[str, ...] = tuple(
    k for k in ENEMY_DETAIL_ATTR_DEFAULTS if k not in ENEMY_DETAIL_ATTR_INT_KEYS
)

_AFFIX_CATEGORIES: frozenset[str] = frozenset({"enemy", "ally", "global", "map", "mechanic", "custom"})
_AFFIX_SCOPES: frozenset[str] = frozenset({"always", "challenge", "optional"})
_AFFIX_SOURCES: frozenset[str] = frozenset(
    {"template", "official_crisis", "official_sixstar", "official_activity", "imported", "custom"}
)


def _normalize_affix_blackboard(raw_bb: Any) -> dict[str, float | str]:
    out: dict[str, float | str] = {}
    if isinstance(raw_bb, Mapping):
        for k, v in raw_bb.items():
            ks = str(k or "").strip()
            if not ks or v is None:
                continue
            if isinstance(v, str):
                out[ks] = v
            elif isinstance(v, bool):
                out[ks] = 1.0 if v else 0.0
            elif isinstance(v, (int, float)):
                out[ks] = float(v)
        return out
    if isinstance(raw_bb, Sequence) and not isinstance(raw_bb, (str, bytes)):
        for row in raw_bb:
            if not isinstance(row, Mapping):
                continue
            ks = str(row.get("key") or row.get("Key") or "").strip()
            if not ks or ks in out:
                continue
            vstr = row.get("valueStr") if "valueStr" in row else row.get("ValueStr")
            if isinstance(vstr, str) and vstr != "":
                out[ks] = vstr
            else:
                vnum = row.get("value") if "value" in row else row.get("Value", 0.0)
                out[ks] = float(vnum or 0.0)
    return out


def normalize_affix_entry(raw: Mapping[str, Any], index: int = 0) -> dict[str, Any]:
    """Normalize a single Layer 4 ``AffixEntry`` matching the shared backend/frontend JSON contract."""
    aid = str(raw.get("id") or f"affix_{index + 1}").strip() or f"affix_{index + 1}"
    name = str(raw.get("name") or aid).strip() or aid
    desc = str(raw.get("description") or "").strip()
    enabled = bool(raw.get("enabled", True))

    cat = str(raw.get("category") or "custom").strip().lower()
    if cat not in _AFFIX_CATEGORIES:
        cat = "custom"

    scope = str(raw.get("scope") or "always").strip().lower()
    if scope not in _AFFIX_SCOPES:
        scope = "always"

    try:
        score = float(raw.get("score", 0.0) if raw.get("score") is not None else 0.0)
    except (TypeError, ValueError):
        score = 0.0

    raw_mg = raw.get("mutex_group")
    mutex_group = str(raw_mg).strip() if isinstance(raw_mg, str) and raw_mg.strip() else None

    essential = bool(raw.get("essential", False))

    source = str(raw.get("source") or "custom").strip().lower()
    if source not in _AFFIX_SOURCES:
        source = "custom"

    raw_sref = raw.get("source_ref")
    source_ref = str(raw_sref).strip() if isinstance(raw_sref, str) and raw_sref.strip() else None

    runes_out: list[dict[str, Any]] = []
    for r in raw.get("runes") or ():
        if not isinstance(r, Mapping):
            continue
        rkey = str(r.get("key") or "").strip()
        if not rkey:
            continue
        rune_entry: dict[str, Any] = {
            "key": rkey,
            "blackboard": _normalize_affix_blackboard(r.get("blackboard")),
        }
        if isinstance(r.get("selector"), Mapping) and r["selector"]:
            rune_entry["selector"] = copy.deepcopy(dict(r["selector"]))
        runes_out.append(rune_entry)

    return {
        "id": aid,
        "name": name,
        "description": desc,
        "enabled": enabled,
        "category": cat,
        "scope": scope,
        "score": score,
        "mutex_group": mutex_group,
        "essential": essential,
        "source": source,
        "source_ref": source_ref,
        "runes": runes_out,
    }


def normalize_affixes(raw: Any) -> list[dict[str, Any]]:
    """Normalize the canonical ``project.affixes`` list."""
    if not isinstance(raw, list):
        return []
    return [
        normalize_affix_entry(item, idx)
        for idx, item in enumerate(raw)
        if isinstance(item, Mapping)
    ]


def normalize_custom_manifests(raw: Any) -> list[str]:
    """Normalize explicit ``custom_manifests`` string list (deduplicated, preserving order)."""
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        s = str(item or "").strip().replace("\\", "/")
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def prepare_custom_manifest_path(
    custom_manifests: Sequence[str] | None,
    *,
    repo_root: Path = REPO_ROOT,
    tmp_root: Path = TMP_QA_ROOT,
) -> Path | None:
    """Resolve explicit project ``custom_manifests`` and their pack dependencies via ``LaunchAssembler``."""
    paths_str = normalize_custom_manifests(custom_manifests)
    if not paths_str:
        return None
    resolved = [resolve_repo_manifest_path(raw, repo_root=repo_root) for raw in paths_str]
    merged_dir = (Path(tmp_root).resolve() / "merged_manifests").resolve()
    assembled = LaunchAssembler(PackRegistry.default()).assemble(
        AssemblyRequest(
            mode="standard",
            pack_refs=resolved,
            out_dir=merged_dir,
            validate_assets=False,
        )
    )
    if not assembled.ok:
        raise ValueError("; ".join(assembled.error_messages))
    return assembled.merged_manifest_path


def _parse_enum_int(val: Any, table: Mapping[str, int], default: int = 0) -> int:
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        s = val.strip().upper()
        if s in table:
            return table[s]
        try:
            return int(s)
        except ValueError:
            return default
    try:
        return int(val) if val is not None else default
    except (TypeError, ValueError):
        return default


def normalize_layer3_checkpoint(cp: Mapping[str, Any], width: int, height: int) -> dict[str, Any]:
    pos = cp.get("position") if isinstance(cp.get("position"), Mapping) else {}
    r = max(0, min(height - 1, int(pos.get("row", cp.get("row", 0)) or 0)))
    c = max(0, min(width - 1, int(pos.get("col", cp.get("col", 0)) or 0)))
    ro = cp.get("reachOffset") if isinstance(cp.get("reachOffset"), Mapping) else {}
    return {
        "type": _parse_enum_int(cp.get("type", 0), _CHECKPOINT_TYPE_ENUM, 0),
        "time": float(cp.get("time", 0.0) or 0.0),
        "position": {"row": r, "col": c},
        "reachOffset": {
            "x": float(ro.get("x", 0.0) or 0.0),
            "y": float(ro.get("y", 0.0) or 0.0),
        },
        "randomizeReachOffset": bool(cp.get("randomizeReachOffset", False)),
        "reachDistance": float(cp.get("reachDistance", 0.0) or 0.0),
    }


def normalize_layer3_route(rt: Mapping[str, Any] | None, width: int, height: int) -> dict[str, Any] | None:
    if rt is None or not isinstance(rt, Mapping) or rt.get("placeholder"):
        return None
    raw_mm = rt.get("motionMode", 0)
    if isinstance(raw_mm, str):
        up = raw_mm.strip().upper()
        if up in ("E_NUM", "NONE", "INVALID"):
            return None
        mm = 1 if up == "FLY" else 0
    else:
        mm = int(raw_mm or 0)
        if mm < 0 or mm >= 2:
            return None
    sp = rt.get("startPosition") if isinstance(rt.get("startPosition"), Mapping) else {}
    ep = rt.get("endPosition") if isinstance(rt.get("endPosition"), Mapping) else {}
    sr = max(0, min(height - 1, int(sp.get("row", 0) or 0)))
    sc = max(0, min(width - 1, int(sp.get("col", 0) or 0)))
    er = max(0, min(height - 1, int(ep.get("row", 0) or 0)))
    ec = max(0, min(width - 1, int(ep.get("col", 0) or 0)))
    srr = rt.get("spawnRandomRange") if isinstance(rt.get("spawnRandomRange"), Mapping) else {}
    soff = rt.get("spawnOffset") if isinstance(rt.get("spawnOffset"), Mapping) else {}
    cps = [
        normalize_layer3_checkpoint(cp, width, height)
        for cp in (rt.get("checkpoints") or [])
        if isinstance(cp, Mapping)
    ]
    return {
        "motionMode": mm,
        "startPosition": {"row": sr, "col": sc},
        "endPosition": {"row": er, "col": ec},
        "spawnRandomRange": {
            "x": float(srr.get("x", 0.0) or 0.0),
            "y": float(srr.get("y", 0.0) or 0.0),
        },
        "spawnOffset": {
            "x": float(soff.get("x", 0.0) or 0.0),
            "y": float(soff.get("y", 0.0) or 0.0),
        },
        "checkpoints": cps,
        "allowDiagonalMove": bool(rt.get("allowDiagonalMove", True)),
        "visitEveryTileCenter": bool(rt.get("visitEveryTileCenter", False)),
        "visitEveryNodeCenter": bool(rt.get("visitEveryNodeCenter", False)),
        "visitEveryCheckPoint": bool(rt.get("visitEveryCheckPoint", False)),
    }


def parse_action_type_int(val: Any) -> int:
    return _parse_enum_int(val, _ACTION_TYPE_ENUM, 0)


def parse_checkpoint_type_int(val: Any) -> int:
    return _parse_enum_int(val, _CHECKPOINT_TYPE_ENUM, 0)


def _normalize_hidden_group(raw: Any) -> str | None:
    """Normalize ``hiddenGroup``: strip whitespace and map ``""`` -> ``None``.

    2.8.01 ``Scheduler.CheckActionEnabled`` performs reference ``== null`` (not
    ``string.IsNullOrEmpty``), so an empty string ``""`` permanently disables the action.
    """
    if raw is None:
        return None
    s = str(raw).strip()
    return s if s else None


def normalize_layer3_action(act: Mapping[str, Any], *, from_branch: bool = False) -> dict[str, Any]:
    atype = _parse_enum_int(act.get("actionType", 0), _ACTION_TYPE_ENUM, 0)
    raw_count = act.get("count", 1)
    count_int = int(1 if raw_count is None else raw_count)
    count_val = max(1, count_int) if atype == 0 else max(0, count_int)

    out: dict[str, Any] = {
        "actionType": atype,
        "managedByScheduler": bool(act.get("managedByScheduler", True)),
        "key": str(act.get("key") or ""),
        "count": count_val,
        "preDelay": max(0.0, float(act.get("preDelay", 0.0) or 0.0)),
        "interval": max(0.0, float(act.get("interval", 1.0) if act.get("interval") is not None else 1.0)),
        "routeIndex": int(act.get("routeIndex", 0) or 0),
        "blockFragment": bool(act.get("blockFragment", False)),
        "autoPreviewRoute": bool(act.get("autoPreviewRoute", False)),
        "autoDisplayEnemyInfo": bool(act.get("autoDisplayEnemyInfo", False)),
        "isUnharmfulAndAlwaysCountAsKilled": bool(act.get("isUnharmfulAndAlwaysCountAsKilled", False)),
        "hiddenGroup": _normalize_hidden_group(act.get("hiddenGroup")),
        "randomSpawnGroupKey": act.get("randomSpawnGroupKey"),
        "randomSpawnGroupPackKey": act.get("randomSpawnGroupPackKey"),
        "randomType": _parse_enum_int(act.get("randomType", 0), _RANDOM_TYPE_ENUM, 0),
        "refreshType": _parse_enum_int(act.get("refreshType", 0), _REFRESH_TYPE_ENUM, 0),
        "weight": int(act.get("weight", 0) or 0),
        "dontBlockWave": bool(act.get("dontBlockWave", False)),
        "forceBlockWaveInBranch": bool(act.get("forceBlockWaveInBranch", False)),
        "notCountInTotal": bool(act.get("notCountInTotal", False)),
    }
    if (from_branch and atype in (0, 1)) or act.get("useExtraRoute"):
        out["useExtraRoute"] = True
    if act.get("extraMeta") is not None:
        out["extraMeta"] = copy.deepcopy(act["extraMeta"])
    if act.get("actionId") is not None:
        out["actionId"] = str(act["actionId"])
    return out


def normalize_branches(raw_branches: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(raw_branches, Mapping):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for bname, bspec in raw_branches.items():
        key = str(bname or "").strip()
        if not key or not isinstance(bspec, Mapping):
            continue
        phases_out: list[dict[str, Any]] = []
        for ph in bspec.get("phases") or []:
            if not isinstance(ph, Mapping):
                continue
            acts = [
                normalize_layer3_action(a, from_branch=True)
                for a in (ph.get("actions") or [])
                if isinstance(a, Mapping)
            ]
            phases_out.append(
                {
                    "preDelay": max(0.0, float(ph.get("preDelay", 0.0) or 0.0)),
                    "actions": acts,
                }
            )
        out[key] = {"phases": phases_out}
    return out


def normalize_waves(raw_waves: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_waves, list):
        return []
    out: list[dict[str, Any]] = []
    for wv in raw_waves:
        if not isinstance(wv, Mapping):
            continue
        frags_out: list[dict[str, Any]] = []
        for fr in wv.get("fragments") or []:
            if not isinstance(fr, Mapping):
                continue
            acts = [
                normalize_layer3_action(a)
                for a in (fr.get("actions") or [])
                if isinstance(a, Mapping)
            ]
            frags_out.append(
                {
                    "preDelay": max(0.0, float(fr.get("preDelay", 0.0) or 0.0)),
                    "actions": acts,
                }
            )
        out.append(
            {
                "preDelay": max(0.0, float(wv.get("preDelay", 0.0) or 0.0)),
                "postDelay": float(wv.get("postDelay", 0.0) if wv.get("postDelay") is not None else 0.0),
                "maxTimeWaitingForNextWave": float(
                    wv.get("maxTimeWaitingForNextWave", -1.0)
                    if wv.get("maxTimeWaitingForNextWave") is not None
                    else -1.0
                ),
                "fragments": frags_out,
                "advancedWaveTag": wv.get("advancedWaveTag"),
            }
        )
    return out


def _parse_enemy_enum_strict(val: Any, table: Mapping[str, int], label: str) -> int:
    if isinstance(val, int) and not isinstance(val, bool):
        if val in table.values():
            return val
        raise ValueError(f"{label}: invalid enum int {val!r}; expected one of {sorted(table.values())}")
    if isinstance(val, str):
        s = val.strip().upper()
        if s in table:
            return table[s]
        if s.isdigit():
            iv = int(s)
            if iv in table.values():
                return iv
    raise ValueError(f"{label}: invalid enum value {val!r}; expected one of {sorted(table.keys())}")


def _normalize_bb_pairs(raw: Any) -> list[dict[str, Any]]:
    """Normalize dict or list Blackboard inputs into strict 3-key ``{key, value, valueStr}`` pairs."""
    out: list[dict[str, Any]] = []
    if isinstance(raw, Mapping):
        for k, v in raw.items():
            ks = str(k or "").strip()
            if not ks or v is None:
                continue
            if isinstance(v, str):
                out.append({"key": ks, "value": 0.0, "valueStr": v})
            elif isinstance(v, bool):
                out.append({"key": ks, "value": 1.0 if v else 0.0, "valueStr": None})
            else:
                out.append({"key": ks, "value": float(v), "valueStr": None})
        return out
    if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        for row in raw:
            if not isinstance(row, Mapping):
                continue
            ks = str(row.get("key") or row.get("Key") or "").strip()
            if not ks:
                continue
            vstr = row.get("valueStr") if "valueStr" in row else row.get("ValueStr")
            vnum = row.get("value") if "value" in row else row.get("Value", 0.0)
            out.append(
                {
                    "key": ks,
                    "value": float(vnum or 0.0),
                    "valueStr": None if vstr is None else str(vstr),
                }
            )
    return out


def _merge_bb_pairs(base_pairs: Sequence[Mapping[str, Any]] | None, override_raw: Any) -> list[dict[str, Any]]:
    merged = _normalize_bb_pairs(base_pairs)
    idx_by_key = {p["key"]: i for i, p in enumerate(merged)}
    for pair in _normalize_bb_pairs(override_raw):
        k = pair["key"]
        if k in idx_by_key:
            merged[idx_by_key[k]] = pair
        else:
            idx_by_key[k] = len(merged)
            merged.append(pair)
    return merged


def _bb_pairs_to_dict(raw: Any) -> dict[str, float | str]:
    out: dict[str, float | str] = {}
    for pair in _normalize_bb_pairs(raw):
        k = pair["key"]
        if pair["valueStr"] is not None and (pair["valueStr"] != "" or pair["value"] == 0.0):
            out[k] = pair["valueStr"]
        else:
            fv = round(float(pair["value"]), 6)
            out[k] = 0.0 if fv == 0.0 else fv
    return out


def extract_enemy_overrides(od: Any) -> dict[str, Any] | None:
    """Extract all genuine 2.8.01 ``EnemyDatabase.EnemyData`` defined overrides into ``EnemyEntryModel.overrides``."""
    if not isinstance(od, Mapping):
        return None
    out_ov: dict[str, Any] = {}

    attrs = od.get("attributes") if isinstance(od.get("attributes"), Mapping) else {}
    for k in _ENEMY_ATTR_INT_KEYS:
        entry = attrs.get(k)
        if isinstance(entry, Mapping) and entry.get("m_defined") and entry.get("m_value") is not None:
            out_ov[k] = int(round(float(entry["m_value"])))
    for k in _ENEMY_ATTR_FLOAT_KEYS:
        entry = attrs.get(k)
        if isinstance(entry, Mapping) and entry.get("m_defined") and entry.get("m_value") is not None:
            fv = round(float(entry["m_value"]), 6)
            out_ov[k] = 0.0 if fv == 0.0 else fv

    imm_out: dict[str, bool] = {}
    for ik in ENEMY_DETAIL_IMMUNITY_KEYS:
        entry = attrs.get(ik)
        if isinstance(entry, Mapping) and entry.get("m_defined") and entry.get("m_value") is not None:
            imm_out[ik] = bool(entry["m_value"])
    if imm_out:
        out_ov["immunities"] = imm_out

    lpr = od.get("lifePointReduce")
    if isinstance(lpr, Mapping) and lpr.get("m_defined") and lpr.get("m_value") is not None:
        out_ov["lifePointReduce"] = int(round(float(lpr["m_value"])))

    rr = od.get("rangeRadius")
    if isinstance(rr, Mapping) and rr.get("m_defined") and rr.get("m_value") is not None:
        fv = round(float(rr["m_value"]), 6)
        out_ov["rangeRadius"] = 0.0 if fv == 0.0 else fv

    ncit = od.get("notCountInTotal")
    if isinstance(ncit, Mapping) and ncit.get("m_defined") and ncit.get("m_value") is not None:
        out_ov["notCountInTotal"] = bool(ncit["m_value"])

    lt = od.get("levelType")
    if isinstance(lt, Mapping) and lt.get("m_defined") and lt.get("m_value") is not None:
        lv = lt["m_value"]
        out_ov["levelType"] = (
            _ENEMY_LEVEL_TYPE_FROM_INT.get(int(lv), "NORMAL")
            if isinstance(lv, int) and not isinstance(lv, bool)
            else str(lv).strip().upper()
        )

    mot = od.get("motion")
    if isinstance(mot, Mapping) and mot.get("m_defined") and mot.get("m_value") is not None:
        mv = mot["m_value"]
        out_ov["motion"] = (
            _ENEMY_MOTION_FROM_INT.get(int(mv), "WALK")
            if isinstance(mv, int) and not isinstance(mv, bool)
            else str(mv).strip().upper()
        )

    aw = od.get("applyWay")
    if isinstance(aw, Mapping) and aw.get("m_defined") and aw.get("m_value") is not None:
        av = aw["m_value"]
        out_ov["applyWay"] = (
            _ENEMY_APPLY_WAY_FROM_INT.get(int(av), "NONE")
            if isinstance(av, int) and not isinstance(av, bool)
            else str(av).strip().upper()
        )

    etags = od.get("enemyTags")
    if isinstance(etags, Mapping) and etags.get("m_defined"):
        out_ov["enemyTags"] = [str(t) for t in (etags.get("m_value") or ()) if str(t or "").strip()]

    raw_skills = od.get("skills")
    if isinstance(raw_skills, list) and raw_skills:
        skills_out: list[dict[str, Any]] = []
        for sk in raw_skills:
            if not isinstance(sk, Mapping):
                continue
            pk = str(sk.get("prefabKey") or "").strip()
            if not pk:
                continue
            sk_item: dict[str, Any] = {
                "prefabKey": pk,
                "priority": int(sk.get("priority", 0) or 0),
                "cooldown": round(float(sk.get("cooldown", 0.0) or 0.0), 6),
                "initCooldown": round(float(sk.get("initCooldown", 0.0) or 0.0), 6),
                "spCost": int(sk.get("spCost", 0) or 0),
                "blackboard": _bb_pairs_to_dict(sk.get("blackboard")),
            }
            skills_out.append(sk_item)
        if skills_out:
            out_ov["skills"] = skills_out

    raw_sp = od.get("spData")
    if isinstance(raw_sp, Mapping) and raw_sp:
        out_ov["spData"] = {
            "spType": int(raw_sp.get("spType", 0) or 0),
            "maxSp": int(raw_sp.get("maxSp", 0) or 0),
            "initSp": int(raw_sp.get("initSp", 0) or 0),
            "increment": round(float(raw_sp.get("increment", 0.0) or 0.0), 6),
        }

    raw_tb = od.get("talentBlackboard")
    if isinstance(raw_tb, list) and raw_tb:
        tb_dict = _bb_pairs_to_dict(raw_tb)
        if tb_dict:
            out_ov["talentBlackboard"] = tb_dict

    return out_ov or None


def build_enemy_overwritten_data(entry: Mapping[str, Any]) -> dict[str, Any] | None:
    """Compile ``EnemyEntryModel.overrides`` + lossless ``raw_overwritten_data`` into 2.8.01 ``overwrittenData``."""
    base = (
        copy.deepcopy(dict(entry["raw_overwritten_data"]))
        if isinstance(entry.get("raw_overwritten_data"), Mapping)
        else {}
    )
    if isinstance(entry.get("overwrittenData"), Mapping):
        base = copy.deepcopy(dict(entry["overwrittenData"]))

    ovs = entry.get("overrides") if isinstance(entry.get("overrides"), Mapping) else None
    if not ovs:
        return base or None

    attrs = dict(base.get("attributes") or {}) if isinstance(base.get("attributes"), Mapping) else {}
    changed = False

    for k in _ENEMY_ATTR_INT_KEYS:
        v = ovs.get(k)
        if v is not None and v != "":
            attrs[k] = {"m_defined": True, "m_value": int(round(float(v)))}
            changed = True
    for k in _ENEMY_ATTR_FLOAT_KEYS:
        v = ovs.get(k)
        if v is not None and v != "":
            attrs[k] = {"m_defined": True, "m_value": float(v)}
            changed = True

    raw_imm = ovs.get("immunities")
    if isinstance(raw_imm, Mapping):
        for ik in ENEMY_DETAIL_IMMUNITY_KEYS:
            if ik in raw_imm and raw_imm[ik] is not None:
                attrs[ik] = {"m_defined": True, "m_value": bool(raw_imm[ik])}
                changed = True

    if attrs:
        base["attributes"] = attrs

    lpr = ovs.get("lifePointReduce")
    if lpr is not None and lpr != "":
        base["lifePointReduce"] = {"m_defined": True, "m_value": int(round(float(lpr)))}
        changed = True

    rr = ovs.get("rangeRadius")
    if rr is not None and rr != "":
        base["rangeRadius"] = {"m_defined": True, "m_value": float(rr)}
        changed = True

    if "notCountInTotal" in ovs and ovs["notCountInTotal"] is not None:
        base["notCountInTotal"] = {"m_defined": True, "m_value": bool(ovs["notCountInTotal"])}
        changed = True

    if ovs.get("levelType") is not None and ovs.get("levelType") != "":
        base["levelType"] = {
            "m_defined": True,
            "m_value": _parse_enemy_enum_strict(ovs["levelType"], _ENEMY_LEVEL_TYPE_TO_INT, "overrides.levelType"),
        }
        changed = True

    if ovs.get("motion") is not None and ovs.get("motion") != "":
        base["motion"] = {
            "m_defined": True,
            "m_value": _parse_enemy_enum_strict(ovs["motion"], _ENEMY_MOTION_TO_INT, "overrides.motion"),
        }
        changed = True

    if ovs.get("applyWay") is not None and ovs.get("applyWay") != "":
        base["applyWay"] = {
            "m_defined": True,
            "m_value": _parse_enemy_enum_strict(ovs["applyWay"], _ENEMY_APPLY_WAY_TO_INT, "overrides.applyWay"),
        }
        changed = True

    if "enemyTags" in ovs and ovs["enemyTags"] is not None:
        raw_tags = ovs["enemyTags"]
        if not isinstance(raw_tags, Sequence) or isinstance(raw_tags, (str, bytes)):
            raise ValueError("overrides.enemyTags must be a list of tag strings")
        base["enemyTags"] = {
            "m_defined": True,
            "m_value": [str(t).strip() for t in raw_tags if str(t or "").strip()],
        }
        changed = True

    db_detail_loaded = False
    db_detail: dict[str, Any] | None = None

    def _get_db_detail() -> dict[str, Any] | None:
        nonlocal db_detail_loaded, db_detail
        if not db_detail_loaded:
            db_detail_loaded = True
            use_db = bool(entry.get("use_db", entry.get("useDb", True)))
            eid = str(entry.get("id") or "").strip()
            if use_db and eid:
                db_detail = get_official_enemy_detail(eid, level=int(entry.get("level", 0) or 0))
        return db_detail

    raw_skills_ov = ovs.get("skills")
    if isinstance(raw_skills_ov, Sequence) and not isinstance(raw_skills_ov, (str, bytes)) and len(raw_skills_ov) > 0:
        detail = _get_db_detail()
        db_skills_by_key: dict[str, Mapping[str, Any]] = (
            {str(s["prefabKey"]): s for s in (detail.get("skills") or ()) if isinstance(s, Mapping) and s.get("prefabKey")}
            if detail
            else {}
        )
        merged_skills: list[dict[str, Any]] = []
        idx_by_key: dict[str, int] = {}
        for prev_sk in base.get("skills") or ():
            if not isinstance(prev_sk, Mapping):
                continue
            pk_prev = str(prev_sk.get("prefabKey") or "").strip()
            if not pk_prev:
                continue
            idx_by_key[pk_prev] = len(merged_skills)
            merged_skills.append(
                {
                    "prefabKey": pk_prev,
                    "priority": int(prev_sk.get("priority", 0) or 0),
                    "cooldown": float(prev_sk.get("cooldown", 0.0) or 0.0),
                    "initCooldown": float(prev_sk.get("initCooldown", 0.0) or 0.0),
                    "spCost": int(prev_sk.get("spCost", 0) or 0),
                    "blackboard": _normalize_bb_pairs(prev_sk.get("blackboard")),
                }
            )
        for sk_ov in raw_skills_ov:
            if not isinstance(sk_ov, Mapping):
                continue
            pk = str(sk_ov.get("prefabKey") or "").strip()
            if not pk:
                continue
            ref_sk: Mapping[str, Any] = (
                merged_skills[idx_by_key[pk]]
                if pk in idx_by_key
                else db_skills_by_key.get(pk) or {}
            )
            bb_base = ref_sk.get("blackboard")
            bb_out = (
                _merge_bb_pairs(bb_base, sk_ov["blackboard"])
                if sk_ov.get("blackboard") is not None
                else _normalize_bb_pairs(bb_base)
            )
            compiled_sk: dict[str, Any] = {
                "prefabKey": pk,
                "priority": int(sk_ov["priority"]) if sk_ov.get("priority") is not None else int(ref_sk.get("priority", 0) or 0),
                "cooldown": float(sk_ov["cooldown"]) if sk_ov.get("cooldown") is not None else float(ref_sk.get("cooldown", 0.0) or 0.0),
                "initCooldown": float(sk_ov["initCooldown"]) if sk_ov.get("initCooldown") is not None else float(ref_sk.get("initCooldown", 0.0) or 0.0),
                "spCost": int(sk_ov["spCost"]) if sk_ov.get("spCost") is not None else int(ref_sk.get("spCost", 0) or 0),
                "blackboard": bb_out,
            }
            if pk in idx_by_key:
                merged_skills[idx_by_key[pk]] = compiled_sk
            else:
                idx_by_key[pk] = len(merged_skills)
                merged_skills.append(compiled_sk)
        if merged_skills:
            base["skills"] = merged_skills
            changed = True

    raw_sp_ov = ovs.get("spData")
    if isinstance(raw_sp_ov, Mapping) and len(raw_sp_ov) > 0:
        detail = _get_db_detail()
        prev_sp: Mapping[str, Any] = (
            base["spData"]
            if isinstance(base.get("spData"), Mapping)
            else (detail["spData"] if (detail and isinstance(detail.get("spData"), Mapping)) else {})
        )
        base["spData"] = {
            "spType": (
                _parse_enemy_enum_strict(raw_sp_ov["spType"], _ENEMY_SP_TYPE_TO_INT, "overrides.spData.spType")
                if raw_sp_ov.get("spType") is not None
                else int(prev_sp.get("spType", 1) or 0)
            ),
            "maxSp": int(round(float(raw_sp_ov["maxSp"]))) if raw_sp_ov.get("maxSp") is not None else int(prev_sp.get("maxSp", 0) or 0),
            "initSp": int(round(float(raw_sp_ov["initSp"]))) if raw_sp_ov.get("initSp") is not None else int(prev_sp.get("initSp", 0) or 0),
            "increment": float(raw_sp_ov["increment"]) if raw_sp_ov.get("increment") is not None else float(prev_sp.get("increment", 1.0) or 0.0),
        }
        changed = True

    raw_tb_ov = ovs.get("talentBlackboard")
    has_tb_ov = (
        (isinstance(raw_tb_ov, Mapping) and len(raw_tb_ov) > 0)
        or (isinstance(raw_tb_ov, Sequence) and not isinstance(raw_tb_ov, (str, bytes)) and len(raw_tb_ov) > 0)
    )
    if has_tb_ov:
        base["talentBlackboard"] = _merge_bb_pairs(base.get("talentBlackboard"), raw_tb_ov)
        changed = True

    return base if (changed or base) else None


def normalize_project(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Canonical SSOT normalizer for Web Map Editor Project JSON.

    Guarantees every saved, loaded, newly created, imported, or incoming project
    payload exposes complete, cleanly typed fields so the frontend needs zero
    duplicate fallback ladders.
    """
    width = max(4, min(64, int(raw.get("width") or 12)))
    height = max(4, min(48, int(raw.get("height") or 8)))
    extras = raw.get("imported_level_extras") if isinstance(raw.get("imported_level_extras"), Mapping) else {}

    def _norm_routes(arr: Any) -> list[dict[str, Any] | None]:
        if not isinstance(arr, list):
            return []
        return [
            normalize_layer3_route(item, width, height) if isinstance(item, Mapping) else None
            for item in arr
        ]

    routes = _norm_routes(raw.get("routes"))
    if not routes and isinstance(extras.get("routes"), list) and extras["routes"]:
        routes = _norm_routes(extras["routes"])

    extra_routes = _norm_routes(raw.get("extra_routes"))
    if not extra_routes and isinstance(extras.get("extra_routes"), list) and extras["extra_routes"]:
        extra_routes = _norm_routes(extras["extra_routes"])

    enemies: list[dict[str, Any]] = (
        copy.deepcopy(raw["enemies"]) if isinstance(raw.get("enemies"), list) else []
    )
    if not enemies and isinstance(extras.get("enemy_db_refs"), list):
        enemies = [
            {"id": str(r["id"]), "level": int(r.get("level", 0) or 0)}
            for r in extras["enemy_db_refs"]
            if isinstance(r, Mapping) and r.get("id")
        ]

    waves = normalize_waves(raw.get("waves"))
    if not waves and isinstance(extras.get("waves"), list) and extras["waves"]:
        waves = normalize_waves(extras["waves"])

    if "branches" in raw and isinstance(raw.get("branches"), Mapping):
        branches = normalize_branches(raw.get("branches"))
    elif isinstance(extras.get("branches"), Mapping):
        branches = normalize_branches(extras.get("branches"))
    else:
        branches = {}

    raw_comps = raw.get("components") if isinstance(raw.get("components"), Mapping) else {}
    raw_cam = raw_comps.get("camera") if isinstance(raw_comps.get("camera"), Mapping) else {}
    raw_vis = raw_comps.get("vision") if isinstance(raw_comps.get("vision"), Mapping) else {}
    raw_cam_vp = raw_cam.get("view_pos")
    eff_cam_vp = (
        [float(x) for x in raw_cam_vp]
        if isinstance(raw_cam_vp, Sequence) and not isinstance(raw_cam_vp, (str, bytes)) and len(raw_cam_vp) == 3
        else None
    )
    raw_cam_fov = raw_cam.get("fov")
    eff_cam_fov = None if raw_cam_fov in (None, "") else float(raw_cam_fov)
    cam_spec = normalize_camera_component(
        str(raw_cam.get("type") or "none").strip().lower(),
        view_level=int(raw_cam.get("view_level", 2) if raw_cam.get("view_level") is not None else 2),
        start_grid=raw_cam.get("start_grid"),
        origin_offset=raw_cam.get("origin_offset") or (0.0, 0.0, 0.0),
        move_time=float(raw_cam.get("move_time", 2.5) if raw_cam.get("move_time") is not None else 2.5),
        view_mode=str(raw_cam.get("view_mode") or "auto").strip().lower(),
        view_pos=eff_cam_vp,
        fov=eff_cam_fov,
    )
    vis_spec = normalize_vision_component(str(raw_vis.get("mode") or "none").strip().lower())

    raw_lopts = raw.get("level_options") if isinstance(raw.get("level_options"), Mapping) else {}
    ext_opts = extras.get("options") if isinstance(extras.get("options"), Mapping) else {}
    level_options: dict[str, Any] = {
        "initialCost": int(raw_lopts.get("initialCost", ext_opts.get("initialCost", 10)) or 0),
        "maxCost": int(raw_lopts.get("maxCost", ext_opts.get("maxCost", 99)) or 99),
        "maxLifePoint": int(raw_lopts.get("maxLifePoint", ext_opts.get("maxLifePoint", 3)) or 1),
        "characterLimit": int(raw_lopts.get("characterLimit", ext_opts.get("characterLimit", 8)) or 1),
        "moveMultiplier": float(raw_lopts.get("moveMultiplier", ext_opts.get("moveMultiplier", 0.5)) or 0.5),
        "bgmEvent": str(raw_lopts.get("bgmEvent") or extras.get("bgm_event") or ""),
    }

    lighting = copy.deepcopy(DEFAULT_LIGHTING_STATE)
    if isinstance(raw.get("lighting"), Mapping):
        lighting.update(copy.deepcopy(dict(raw["lighting"])))

    options: dict[str, Any] = {
        "per_cell_ground_graphics": False,
        "void_policy": "auto_outer_forbidden",
        "enable_functional_fallbacks": True,
    }
    if isinstance(raw.get("options"), Mapping):
        options.update(copy.deepcopy(dict(raw["options"])))
    options.pop("native_visual_hash", None)

    raw_scene_name = raw.get("scene_name")
    if (
        not raw_scene_name
        and not bool(options.get("explicit_theme_override", False))
        and isinstance(options.get("stage_scene_id"), str)
    ):
        raw_scene_name = options.get("stage_scene_id")
    norm_scene_name = normalize_scene_name(raw_scene_name)
    norm_scene_mode = normalize_scene_mode(
        raw.get("scene_mode"),
        scene_name=norm_scene_name,
        explicit_theme_override=bool(options.get("explicit_theme_override", False)),
        force_custom_map=bool(options.get("force_custom_map", False)),
    )

    out: dict[str, Any] = {
        "name": str(raw.get("name") or "untitled"),
        "source_stage_id": raw.get("source_stage_id"),
        "scene_name": norm_scene_name,
        "scene_mode": norm_scene_mode,
        "theme_id": str(raw.get("theme_id") or "act16side"),
        "mounted_themes": list(raw.get("mounted_themes") or []),
        "stacked_mechanics": list(raw.get("stacked_mechanics") or []),
        "width": width,
        "height": height,
        "components": {"camera": cam_spec, "vision": vis_spec},
        "regions": copy.deepcopy(dict(raw["regions"])) if isinstance(raw.get("regions"), Mapping) else {},
        "visual_layers": copy.deepcopy(raw["visual_layers"]) if isinstance(raw.get("visual_layers"), list) else [],
        "vars": copy.deepcopy(dict(raw["vars"])) if isinstance(raw.get("vars"), Mapping) else {},
        "director": copy.deepcopy(raw["director"]) if isinstance(raw.get("director"), list) else [],
        "tiles": copy.deepcopy(raw["tiles"]) if isinstance(raw.get("tiles"), list) else [],
        "surface_overrides": (
            copy.deepcopy(dict(raw["surface_overrides"]))
            if isinstance(raw.get("surface_overrides"), Mapping)
            else {}
        ),
        "tile_surface_overrides": (
            copy.deepcopy(dict(raw["tile_surface_overrides"]))
            if isinstance(raw.get("tile_surface_overrides"), Mapping)
            else {}
        ),
        "brushes": copy.deepcopy(raw["brushes"]) if isinstance(raw.get("brushes"), list) else [],
        "props": copy.deepcopy(raw["props"]) if isinstance(raw.get("props"), list) else [],
        "traps": copy.deepcopy(raw["traps"]) if isinstance(raw.get("traps"), list) else [],
        "token_cards": copy.deepcopy(raw["token_cards"]) if isinstance(raw.get("token_cards"), list) else [],
        "waters": copy.deepcopy(raw["waters"]) if isinstance(raw.get("waters"), list) else [],
        "lights": copy.deepcopy(raw["lights"]) if isinstance(raw.get("lights"), list) else [],
        "lighting": lighting,
        "custom_manifests": normalize_custom_manifests(raw.get("custom_manifests")),
        "enemies": enemies,
        "routes": routes,
        "extra_routes": extra_routes,
        "branches": branches,
        "waves": waves,
        "level_options": level_options,
        "affixes": normalize_affixes(raw.get("affixes")),
        "options": options,
    }
    if isinstance(raw.get("rune_packages"), list):
        out["rune_packages"] = copy.deepcopy(raw["rune_packages"])
    if isinstance(raw.get("imported_level_extras"), Mapping):
        out["imported_level_extras"] = copy.deepcopy(dict(raw["imported_level_extras"]))
    return out
