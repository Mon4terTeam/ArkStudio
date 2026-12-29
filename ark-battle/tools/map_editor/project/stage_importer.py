"""Official Arknights stage importer with disk-cached Unity scene unpacking."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import copy
import json
from pathlib import Path
import re
import shutil
import threading
import time
from typing import Any

from map_editor._paths import (
    CLIENT_AB_ROOT,
    HISTORICAL_AB_ROOT,
    STAGE_SCENE_CACHE_ROOT,
    client_data_file,
    ensure_sys_paths,
)
from map_editor.catalogs.affixes import (
    RUNE_KEY_BY_NAME,
    blackboard_list_to_dict,
    compact_selector,
    find_crisis_stage,
    infer_affix_category,
    infer_rune_category,
    lookup_stage_challenge_description,
)
from map_editor.io_utils import absolutize_material_paths
from map_editor.project.factory import (
    extract_editor_lighting_from_theme,
    tiles_from_level_builder,
)
from map_editor.project.models import normalize_scene_name
from map_editor.project.normalizer import (
    DEFAULT_LIGHTING_STATE,
    extract_enemy_overrides,
    normalize_project,
)

ensure_sys_paths()

from arkbattle._runtime_bridge import scene_for_level  # noqa: E402
from arkbattle.client_tables import STATE, load_stage_index  # noqa: E402
from arkbattle.rune_packages import (  # noqa: E402
    OFFICIAL_RUNE_KEYS,
    canonicalize_rune_key,
    parse_difficulty_mask,
)
from arkbattle.sandbox import resolve_stage_spec  # noqa: E402
from custom_map_kit.builder import (  # noqa: E402
    DEFAULT_THEME_PACKS_ROOT,
    _resolve_canonical_theme_id,
    default_components,
    list_waters,
    normalize_camera_component,
    normalize_vision_component,
)
from custom_map_kit.level_builder import CustomLevelBuilder  # noqa: E402
from theme_adapters.official_theme_registry import OFFICIAL_THEMES  # noqa: E402

_STAGE_UNPACK_LOCK = threading.Lock()
_SCENE_PAIRS_LOCK = threading.Lock()
_SCENE_PAIRS_CACHE: dict[str, Any] | None = None
_STAGE_OUTER_LAYER_NAME = "原关外围景物"

_ROGUELIKE_THEME_SERIES: dict[str, str] = {
    "ro1": "rogue1",
    "ro2": "ro2",
    "ro3": "rogue3",
    "ro4": "rogue4",
    "ro5": "rogue5",
    "ro6": "rogue6",
}

_ENV_SYSTEM_VISION_PATTERNS: tuple[tuple[str, str], ...] = (
    ("pollut", "pollute"),
    ("act45side_light", "night"),
    ("night", "night"),
    ("fog", "fog"),
    ("sight", "sight"),
)

_COMMON_SCRIPTED_CAMERA_PLUGINS: tuple[str, ...] = (
    "common_camera_move",
    "act55side_camera_move",
    "act49side_camera_move",
    "mainline_17_camera_move",
)

_RECT_PAIR_RE = re.compile(
    r"\(\s*(-?\d+)\s*,\s*(-?\d+)\s*\)\s*,\s*\(\s*(-?\d+)\s*,\s*(-?\d+)\s*\)"
)


def _extract_official_stage_regions(
    lvl_doc: Mapping[str, Any],
    width: int,
    height: int,
) -> dict[str, dict[str, Any]]:
    regions: dict[str, dict[str, Any]] = {}

    def _clamp_rect(r0: int, c0: int, r1: int, c1: int) -> list[int]:
        return [
            max(0, min(height - 1, min(r0, r1))),
            max(0, min(width - 1, min(c0, c1))),
            max(0, min(height - 1, max(r0, r1))),
            max(0, min(width - 1, max(c0, c1))),
        ]

    for rune in lvl_doc.get("runes") or []:
        if not isinstance(rune, Mapping):
            continue
        bb_list = rune.get("blackboard") or []
        if not isinstance(bb_list, list):
            continue
        cfg_val = ""
        for pair in bb_list:
            if isinstance(pair, Mapping) and str(pair.get("key") or "").strip().lower() == "config":
                cfg_val = str(pair.get("valueStr") or "").lower()
        prefix = "原关隐藏区域" if "hide" in cfg_val else "原关控制区域"

        for pair in bb_list:
            if not isinstance(pair, Mapping):
                continue
            pkey = str(pair.get("key") or "").strip()
            pval = str(pair.get("valueStr") or "").strip()
            if not pkey or not pval or "rect" not in pkey.lower():
                continue
            rects = [
                _clamp_rect(int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)))
                for m in _RECT_PAIR_RE.finditer(pval)
            ]
            if rects:
                rname = f"{prefix}_{pkey}"
                if rname in regions:
                    rname = f"{rname}_{len(regions) + 1}"
                regions[rname] = {"rects": rects, "tiles": []}

    map_data = lvl_doc.get("mapData") if isinstance(lvl_doc.get("mapData"), Mapping) else {}
    layer_rects = map_data.get("layerRects")
    if isinstance(layer_rects, list):
        for idx, lr in enumerate(layer_rects):
            if not isinstance(lr, Mapping):
                continue
            r0 = lr.get("startRow", lr.get("row0", lr.get("y")))
            c0 = lr.get("startCol", lr.get("col0", lr.get("x")))
            r1 = lr.get("endRow", lr.get("row1"))
            c1 = lr.get("endCol", lr.get("col1"))
            if None in (r0, c0, r1, c1):
                continue
            rname = str(lr.get("key") or lr.get("name") or f"原关分层区域_{idx + 1}")
            regions[rname] = {"rects": [_clamp_rect(int(r0), int(c0), int(r1), int(c1))], "tiles": []}
    return regions


def _extract_official_stage_components(lvl_doc: Mapping[str, Any]) -> dict[str, Any]:
    comps = default_components()
    vision_flags: set[str] = set()
    for rune in lvl_doc.get("runes") or []:
        if not isinstance(rune, Mapping):
            continue
        if str(rune.get("key") or "").strip().lower() == "env_system_new":
            for bb in rune.get("blackboard") or []:
                if isinstance(bb, Mapping) and str(bb.get("key") or "").strip().lower() == "key":
                    env_id = str(bb.get("valueStr") or "").strip().lower()
                    for needle, vmode in _ENV_SYSTEM_VISION_PATTERNS:
                        if needle in env_id:
                            vision_flags.add(vmode)

    map_data = lvl_doc.get("mapData") if isinstance(lvl_doc.get("mapData"), Mapping) else {}
    for tg in map_data.get("tags") or []:
        tl = str(tg or "").strip().lower()
        if tl == "night":
            vision_flags.add("night")
        elif tl == "sandbox_1":
            vision_flags.add("fog")

    for gb in lvl_doc.get("globalBuffs") or []:
        if not isinstance(gb, Mapping):
            continue
        pk = str(gb.get("prefabKey") or "").strip().lower()
        if "night_map" in pk or pk == "night":
            vision_flags.add("night")
        elif "pollut" in pk:
            vision_flags.add("pollute")
        elif "fog" in pk:
            vision_flags.add("fog")

    for t in map_data.get("tiles") or []:
        if isinstance(t, Mapping) and str(t.get("tileKey") or "").strip().lower().startswith("tile_pollution_"):
            vision_flags.add("pollute")

    if "night" in vision_flags and "pollute" in vision_flags:
        vis_mode = "night+pollute"
    elif "fog" in vision_flags:
        vis_mode = "fog"
    elif "night" in vision_flags:
        vis_mode = "night"
    elif "pollute" in vision_flags:
        vis_mode = "pollute"
    elif "sight" in vision_flags:
        vis_mode = "sight"
    else:
        vis_mode = "none"
    comps["vision"] = normalize_vision_component(vis_mode)

    opts = lvl_doc.get("options") if isinstance(lvl_doc.get("options"), Mapping) else {}
    cbb = opts.get("configBlackBoard") or []
    bb_num: dict[str, float] = {}
    bb_str: dict[str, str] = {}
    if isinstance(cbb, list):
        for pair in cbb:
            if not isinstance(pair, Mapping) or not pair.get("key"):
                continue
            k = str(pair["key"]).strip().lower()
            if pair.get("valueStr") not in (None, ""):
                bb_str[k] = str(pair["valueStr"]).strip()
            if pair.get("value") is not None:
                try:
                    bb_num[k] = float(pair["value"])
                except (TypeError, ValueError):
                    pass

    if bb_num.get("enable_camera", 0.0) > 0.0:
        vl = int(round(bb_num.get("init_camera_view_level", 2.0)))
        sg: list[int] | None = None
        if "init_camera_row" in bb_num and "init_camera_col" in bb_num:
            sg = [int(round(bb_num["init_camera_row"])), int(round(bb_num["init_camera_col"]))]
        comps["camera"] = normalize_camera_component("draggable", view_level=vl, start_grid=sg)
    else:
        plug_name = str(lvl_doc.get("cameraPlugin") or bb_str.get("camera_plugin_name") or "").strip().lower()
        if plug_name and any(k in plug_name for k in _COMMON_SCRIPTED_CAMERA_PLUGINS):
            comps["camera"] = normalize_camera_component("scripted_move", move_time=2.5)
    return comps


def _load_level_scene_pairs() -> dict[str, Any]:
    """Load the official BattleMiscDB ``levelScenePairs`` mapping (618 shared-scene stages)."""
    global _SCENE_PAIRS_CACHE
    with _SCENE_PAIRS_LOCK:
        if _SCENE_PAIRS_CACHE is not None:
            return _SCENE_PAIRS_CACHE
        pairs: dict[str, Any] = {}
        bm_path = client_data_file("battle_misc_table.json")
        if bm_path is not None and bm_path.is_file():
            raw = json.loads(bm_path.read_text(encoding="utf-8"))
            lsp = raw.get("levelScenePairs") if isinstance(raw, Mapping) else None
            if isinstance(lsp, Mapping):
                for k, v in lsp.items():
                    pairs[str(k)] = v
        if not pairs:
            sp_dir = STATE / "cache" / "scene-pairs"
            if sp_dir.is_dir():
                cands = sorted(sp_dir.glob("*.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True)
                for cand in cands:
                    raw = json.loads(cand.read_text(encoding="utf-8"))
                    p_map = raw.get("pairs") if isinstance(raw, Mapping) else None
                    if isinstance(p_map, Mapping) and p_map:
                        pairs = dict(p_map)
                        break
        _SCENE_PAIRS_CACHE = pairs
        return pairs


def _has_official_scene_ab(scene_id: str) -> bool:
    """Return True iff ``scene_id`` maps to an actual Unity scene AB in local/historical client assets."""
    norm = normalize_scene_name(scene_id)
    if not norm:
        return False
    leaf = norm.rsplit("/", 1)[-1]
    for root in (CLIENT_AB_ROOT, HISTORICAL_AB_ROOT):
        sc_dir = root / "scenes" / norm
        if (sc_dir / f"{leaf}.ab").is_file() or (sc_dir / leaf).is_file():
            return True
    return False


def _resolve_official_scene_id(level_id: str) -> str:
    """Resolve ``levelId`` to its real Unity ``sceneId`` via official ``BattleMiscDB.levelScenePairs``."""
    raw = str(level_id or "").strip().replace("\\", "/").lstrip("/")
    if not raw or raw.lower().startswith("custom/"):
        return ""
    pairs = _load_level_scene_pairs()
    resolved = normalize_scene_name(scene_for_level(pairs, raw.lower()) or raw)
    if not resolved:
        return ""
    # Guard against unbacked/synthetic level IDs echoing back as nonexistent Unity scenes
    if (CLIENT_AB_ROOT / "scenes").is_dir() and not _has_official_scene_ab(resolved):
        return ""
    return resolved


def _list_installed_theme_packs(theme_packs_root: Path) -> list[str]:
    if not theme_packs_root.is_dir():
        return []
    return sorted(
        p.name for p in theme_packs_root.iterdir() if p.is_dir() and not p.name.startswith("_")
    )


def _resolve_theme_from_scene_dirs(
    theme_dirs: Sequence[str] | None,
    *,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> str | None:
    """Match an unpacked scene's ``arts/maps/<theme_label>`` directly to a Theme Pack."""
    if not theme_dirs:
        return None
    pack_set = set(_list_installed_theme_packs(theme_packs_root))
    if not pack_set:
        return None
    label_to_cid: dict[str, str] = {}
    for cid, meta in sorted(OFFICIAL_THEMES.items()):
        if cid not in pack_set:
            continue
        lbl = str(meta.get("theme_label") or "").strip().lower()
        if lbl and lbl not in label_to_cid:
            label_to_cid[lbl] = cid
    for raw_dir in theme_dirs:
        dname = Path(str(raw_dir or "")).name.strip().lower()
        if not dname or dname == "common":
            continue
        hit = label_to_cid.get(dname)
        if hit:
            return hit
    return None


def _guess_theme_for_stage(
    stage_id: str,
    *,
    level_id: str | None = None,
    scene_id: str | None = None,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> str | None:
    raw = str(stage_id).strip()
    all_packs = _list_installed_theme_packs(theme_packs_root)
    if not all_packs:
        return None
    pack_set = set(all_packs)

    def _try_exact(cand: str) -> str | None:
        c = str(cand or "").strip().lower()
        if not c:
            return None
        if c in pack_set:
            return c
        rc = _resolve_canonical_theme_id(c)
        return rc if rc in pack_set else None

    lid = str(level_id or "").strip().lower()
    if not lid:
        try:
            stages = load_stage_index(STATE)
            spec = resolve_stage_spec(stages, raw)
            lid = str(spec.get("levelId") or "").strip().lower()
        except (FileNotFoundError, LookupError, KeyError, ValueError):
            lid = ""

    sid = str(scene_id or "").strip().lower()
    if not sid and lid:
        sid = _resolve_official_scene_id(lid).lower()

    # Check resolved scene_id first, then raw level_id
    candidate_ids: list[str] = []
    for cid_cand in (sid, lid):
        if cid_cand and cid_cand not in candidate_ids:
            candidate_ids.append(cid_cand)

    for cand_lid in candidate_ids:
        stem = Path(cand_lid).name
        stem_clean = stem.removeprefix("level_")
        hit = _try_exact(stem_clean) or _try_exact(stem_clean.replace("_", "-"))
        if hit:
            return hit

    hit = _try_exact(raw)
    if hit:
        return hit

    low = raw.lower()
    m_ro = re.match(r"^(ro[1-6])(?:_(.+))?$", low)
    if m_ro:
        ro_key = m_ro.group(1)
        ro_rest = m_ro.group(2) or ""
        series = _ROGUELIKE_THEME_SERIES.get(ro_key, ro_key)
        if ro_rest:
            for sep_rest in (ro_rest.replace("_", "-"), ro_rest):
                hit = _try_exact(f"{series}_{sep_rest}")
                if hit:
                    return hit
        if series in pack_set:
            return series
        for pname in all_packs:
            if pname.startswith((f"{series}_", series)):
                return pname

    for cand_lid in candidate_ids:
        parts = [p for p in cand_lid.split("/") if p]
        if len(parts) >= 2 and parts[0] == "activities":
            act = parts[1]
            hit = _try_exact(act)
            if hit:
                return hit
            for pname in all_packs:
                if pname.startswith(act):
                    return pname
        stem_clean = Path(cand_lid).name.removeprefix("level_")
        if "_" in stem_clean:
            pref = stem_clean.split("_", 1)[0]
            if pref in ("main", "hard", "camp", "memory", "sandbox") or pref.startswith("rogue"):
                toks = re.split(r"[_-]", stem_clean)
                if len(toks) >= 2:
                    two = f"{toks[0]}_{toks[1]}"
                    for pname in all_packs:
                        if pname == two or pname.startswith(two):
                            return pname
                    if pref == "hard":
                        main_two = f"main_{toks[1]}"
                        for pname in all_packs:
                            if pname == main_two or pname.startswith(main_two):
                                return pname
                for pname in all_packs:
                    if pname == pref or pname.startswith((f"{pref}_", pref)):
                        return pname

    if "_" in low:
        prefix = low.split("_", 1)[0]
        if prefix in pack_set:
            return prefix
        for pname in all_packs:
            if pname.startswith(prefix):
                return pname
    return None


def _sanitize_cache_key(scene_id: str) -> str:
    raw = str(scene_id or "").strip().lower().replace("\\", "/")
    cleaned = "".join(ch if (ch.isalnum() or ch in ("_", "-")) else "_" for ch in raw)
    return cleaned.strip("_")[:96] or "stage"


def _find_official_scene_ab(scene_id: str) -> tuple[Path, Path] | None:
    """Locate ``(scene_ab, ab_root)`` across client StreamingAssets and historical AB stores."""
    sid = str(scene_id or "").strip().lower().lstrip("/")
    if not sid:
        return None
    stem = Path(sid).name.lower()
    for ab_root in (CLIENT_AB_ROOT, HISTORICAL_AB_ROOT):
        if not ab_root.is_dir():
            continue
        scene_dir = (ab_root / "scenes" / sid).resolve()
        if not scene_dir.is_dir():
            continue
        exact = scene_dir / f"{stem}.ab"
        if exact.is_file():
            return exact, ab_root
        hashed = [
            p
            for p in sorted(scene_dir.glob(f"{stem}.*.ab"))
            if not p.name.lower().startswith("lightingdata")
        ]
        if hashed:
            return hashed[0], ab_root
        for cand in sorted(scene_dir.glob("*.ab")):
            if not cand.name.lower().startswith("lightingdata"):
                return cand, ab_root
    return None


def _ensure_stage_scene_unpacked(level_id: str) -> tuple[str, str, Path] | None:
    """Resolve ``level_id`` -> ``scene_id`` and unpack its Unity scene AB into disk cache."""
    scene_id = _resolve_official_scene_id(level_id)
    found = _find_official_scene_ab(scene_id)
    if found is None:
        return None
    scene_ab, ab_root = found
    cache_key = _sanitize_cache_key(scene_id)
    cache_dir = (STAGE_SCENE_CACHE_ROOT / cache_key).resolve()
    pal_file = cache_dir / "palette_index.json"
    mc_file = cache_dir / "map_config.json"

    def _is_cache_ready() -> bool:
        if not (pal_file.is_file() and mc_file.is_file()):
            return False
        pal = json.loads(pal_file.read_text(encoding="utf-8"))
        return isinstance(pal, Mapping) and "water_meshes" in pal

    if _is_cache_ready():
        return cache_key, scene_id, cache_dir

    with _STAGE_UNPACK_LOCK:
        if _is_cache_ready():
            return cache_key, scene_id, cache_dir
        from theme_adapters.scene_importer import import_vanilla_scene

        STAGE_SCENE_CACHE_ROOT.mkdir(parents=True, exist_ok=True)
        tmp_dir = STAGE_SCENE_CACHE_ROOT / f".{cache_key}.{int(time.time() * 1000)}.tmp"
        eff_ab_root = ab_root if (ab_root / "arts" / "maps").is_dir() else CLIENT_AB_ROOT
        try:
            import_vanilla_scene(scene_ab, tmp_dir, ab_root=eff_ab_root, standalone=True)
            if cache_dir.exists():
                shutil.rmtree(cache_dir, ignore_errors=True)
            tmp_dir.replace(cache_dir)
            return cache_key, scene_id, cache_dir
        except Exception:
            if tmp_dir.exists():
                shutil.rmtree(tmp_dir, ignore_errors=True)
            raise


def _extract_editor_lighting_from_scene_mc(mc: Mapping[str, Any]) -> dict[str, Any]:
    """Convert standalone unpacked scene lighting (`key_light`, `atmosphere`, `albedo_gain`,
    `fallback_bg_color`) directly into normalized editor lighting state."""
    out = copy.deepcopy(DEFAULT_LIGHTING_STATE)
    kl = mc.get("key_light") if isinstance(mc.get("key_light"), Mapping) else {}
    atmo = mc.get("atmosphere") if isinstance(mc.get("atmosphere"), Mapping) else {}

    if isinstance(kl.get("euler_deg"), Sequence) and len(kl["euler_deg"]) == 3:
        out["sun_euler"] = [round(float(x), 2) for x in kl["euler_deg"]]
    if isinstance(kl.get("color"), Sequence) and len(kl["color"]) == 3:
        out["sun_color"] = [round(float(x), 3) for x in kl["color"]]
    if kl.get("intensity") is not None:
        out["sun_intensity"] = round(float(kl["intensity"]), 3)
    if kl.get("shadow_strength") is not None:
        out["shadow_strength"] = round(float(kl["shadow_strength"]), 3)
    elif mc.get("shadow_strength") is not None:
        out["shadow_strength"] = round(float(mc["shadow_strength"]), 3)
    if isinstance(atmo.get("ambient_sky"), Sequence) and len(atmo["ambient_sky"]) == 3:
        out["ambient_sky"] = [round(float(x), 3) for x in atmo["ambient_sky"]]
    if isinstance(atmo.get("ambient_equator"), Sequence) and len(atmo["ambient_equator"]) == 3:
        out["ambient_equator"] = [round(float(x), 3) for x in atmo["ambient_equator"]]
    if isinstance(atmo.get("ambient_ground"), Sequence) and len(atmo["ambient_ground"]) == 3:
        out["ambient_ground"] = [round(float(x), 3) for x in atmo["ambient_ground"]]
    if mc.get("albedo_gain") is not None:
        out["exposure"] = round(max(0.5, min(2.0, float(mc["albedo_gain"]))), 3)
    bg = mc.get("fallback_bg_color")
    if isinstance(bg, Sequence) and len(bg) == 3:
        out["backdrop_color"] = [round(float(x), 3) for x in bg]
    return out


def _resolve_official_water_key(
    mat_name: str,
    preferred_theme: str,
    theme_packs_root: Path,
) -> str | None:
    mn = str(mat_name or "").strip().lower()
    all_waters = list_waters(theme_packs_root=theme_packs_root)
    if not all_waters:
        return None
    for w in all_waters:
        wid = str(w.get("water_id") or "").strip()
        cid = str(w.get("canonical_theme_id") or "").strip()
        if cid == preferred_theme and wid.lower() == mn:
            return f"{cid}:{wid}"
    for w in all_waters:
        wid = str(w.get("water_id") or "").strip()
        cid = str(w.get("canonical_theme_id") or "").strip()
        if wid.lower() == mn:
            return f"{cid}:{wid}"
    if mn:
        for w in all_waters:
            wid = str(w.get("water_id") or "").strip()
            cid = str(w.get("canonical_theme_id") or "").strip()
            if cid == preferred_theme and (mn in wid.lower() or wid.lower() in mn):
                return f"{cid}:{wid}"
    for w in all_waters:
        wid = str(w.get("water_id") or "").strip()
        cid = str(w.get("canonical_theme_id") or "").strip()
        if cid == preferred_theme and wid:
            return f"{cid}:{wid}"
    return None


def _import_stage_scene_assets(
    cache_key: str,
    cache_dir: Path,
    width: int,
    height: int,
    resolved_theme: str,
    *,
    include_geometry: bool = True,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> dict[str, Any]:
    mc = json.loads((cache_dir / "map_config.json").read_text(encoding="utf-8"))
    pal = json.loads((cache_dir / "palette_index.json").read_text(encoding="utf-8"))

    cell_z = pal.get("cell_z") or []
    low_zs = sorted(float(z) for z in cell_z if abs(float(z)) < 0.25)
    base_low_z = low_zs[len(low_zs) // 2] if low_zs else 0.0

    waters: list[dict[str, Any]] = []
    replaced_water_prop_names: set[str] = set()
    for wm in pal.get("water_meshes") or []:
        if not isinstance(wm, Mapping):
            continue
        bxy = wm.get("bounds_xy")
        if not (isinstance(bxy, Sequence) and len(bxy) == 4):
            continue
        x0, y0, x1, y1 = (float(bxy[0]), float(bxy[1]), float(bxy[2]), float(bxy[3]))
        c0, r0 = x0 + width * 0.5, y0 + height * 0.5
        c1, r1 = x1 + width * 0.5 - 1.0, y1 + height * 0.5 - 1.0
        wz = float(wm.get("surface_z", 0.0)) - base_low_z
        if not (c1 >= -1.5 and c0 <= width + 0.5 and r1 >= -1.5 and r0 <= height + 0.5 and abs(wz) <= 2.5):
            continue
        wkey = _resolve_official_water_key(str(wm.get("material_name") or ""), resolved_theme, theme_packs_root)
        wname = str(wm.get("name") or f"原关水面_{len(waters) + 1}")
        if wkey is not None:
            replaced_water_prop_names.add(wname)
        waters.append(
            {
                "name": wname,
                "r0": round(max(-1.0, min(float(height), r0)), 2),
                "c0": round(max(-1.0, min(float(width), c0)), 2),
                "r1": round(max(-1.0, min(float(height), r1)), 2),
                "c1": round(max(-1.0, min(float(width), c1)), 2),
                "water": wkey,
                "preset": None if wkey else "clear_turquoise",
                "surface_z": round(wz, 4),
                "basin_depth": 0.0,
            }
        )

    brushes: list[dict[str, Any]] = []
    hidden_cells: list[list[int]] = []
    props: list[dict[str, Any]] = []
    visual_layers: list[dict[str, Any]] = []
    void_tiles: list[list[int]] = []

    if include_geometry:
        for ov in mc.get("cell_overrides") or []:
            if not isinstance(ov, Mapping):
                continue
            r, c = int(ov.get("row", -1)), int(ov.get("col", -1))
            if not (0 <= r < height and 0 <= c < width):
                continue
            m = ov.get("mesh")
            if isinstance(m, Mapping) and m.get("mesh_path"):
                mrel = str(m["mesh_path"]).strip()
                stem = Path(mrel).stem
                stage_mesh = copy.deepcopy(dict(m))
                stage_mesh["mesh_path"] = str((cache_dir / mrel).resolve())
                if isinstance(stage_mesh.get("material"), Mapping):
                    stage_mesh["material"] = absolutize_material_paths(stage_mesh["material"], cache_dir)
                brushes.append(
                    {
                        "row": r,
                        "col": c,
                        "brush_id": stem,
                        "name": stem,
                        "theme": resolved_theme,
                        "rotation_deg": float(ov.get("rotation_deg", 0.0) or 0.0),
                        "z_offset": float(m["z_offset"]) if m.get("z_offset") is not None else None,
                        "hide_base_cell": bool(ov.get("hide_base_cell", True)),
                        "skip_outer_skirt": bool(ov.get("skip_outer_skirt", True)),
                        "source_cache": cache_key,
                        "stage_mesh": stage_mesh,
                        "thumb_url": f"/api/thumbs/stage_asset/{cache_key}/tiles/{stem}.png",
                    }
                )
            elif ov.get("hide_base_cell"):
                hidden_cells.append([r, c])

        has_outer_props = False
        for pr in mc.get("props") or []:
            if not isinstance(pr, Mapping) or not pr.get("mesh_path"):
                continue
            pname = str(pr.get("name") or "").strip()
            if pname in replaced_water_prop_names:
                continue
            mrel = str(pr["mesh_path"]).strip()
            stem = Path(mrel).stem
            off = pr.get("offset") or [0.0, 0.0, 0.0]
            wx = float(off[0]) if len(off) >= 1 else 0.0
            wy = float(off[1]) if len(off) >= 2 else 0.0
            wz = float(off[2]) if len(off) >= 3 else 0.0
            col_f = wx + (width - 1) * 0.5
            row_f = wy + (height - 1) * 0.5
            is_outer = (
                col_f < -0.6
                or col_f > (width - 0.4)
                or row_f < -0.6
                or row_f > (height - 0.4)
                or pname.lower().startswith("bg_")
            )
            layer_name = _STAGE_OUTER_LAYER_NAME if is_outer else None
            if is_outer:
                has_outer_props = True
            props.append(
                {
                    "name": pname or stem,
                    "prop_id": stem,
                    "theme": resolved_theme,
                    "row": max(0, min(height - 1, int(round(row_f)))),
                    "col": max(0, min(width - 1, int(round(col_f)))),
                    "layer": layer_name,
                    "use_world_pos": bool(pr.get("use_world_pos", True)),
                    "align": str(pr.get("align") or "raw_origin"),
                    "offset": [round(wx, 4), round(wy, 4), round(wz, 4)],
                    "rotation_deg": [round(float(x), 3) for x in (pr.get("rotation_deg") or [0.0, 0.0, 0.0])[:3]],
                    "scale": [round(float(x), 4) for x in (pr.get("scale") or [1.0, 1.0, 1.0])[:3]],
                    "cast_shadows": bool(pr.get("cast_shadows", True)),
                    "receive_shadows": bool(pr.get("receive_shadows", True)),
                    "source_cache": cache_key,
                    "stage_mesh_path": str((cache_dir / mrel).resolve()),
                    "stage_material": absolutize_material_paths(pr.get("material"), cache_dir),
                    "thumb_url": f"/api/thumbs/stage_asset/{cache_key}/{Path(mrel).parent.name or 'props'}/{stem}.png",
                }
            )
        if has_outer_props:
            visual_layers.append({"name": _STAGE_OUTER_LAYER_NAME, "initial_visible": True})

        for vt in mc.get("void_tiles") or []:
            if isinstance(vt, Sequence) and len(vt) == 2:
                void_tiles.append([int(vt[0]), int(vt[1])])

    return {
        "waters": waters,
        "brushes": brushes,
        "props": props,
        "visual_layers": visual_layers,
        "hidden_cells": hidden_cells,
        "void_tiles": void_tiles,
        "void_policy": str(mc.get("void_policy") or "all_forbidden"),
        "theme_dirs": list(pal.get("theme_dirs") or []),
        "scene_lighting": _extract_editor_lighting_from_scene_mc(mc),
        "albedo_gain": mc.get("albedo_gain"),
        "fallback_bg_color": mc.get("fallback_bg_color"),
    }


def _convert_imported_level_runes(
    stage_id: str,
    raw_runes: Sequence[Mapping[str, Any]] | None,
    *,
    level_id: str | None = None,
) -> list[dict[str, Any]]:
    """Convert valid built-in ``LevelData.runes`` into editable ``project.affixes`` entries.

    - ``difficultyMask == 2`` (or non-normal challenge/six-star runes) are grouped into a
      ``scope="challenge"`` affix carrying the authentic official ``#f#`` challenge description
      from ``stage_table`` when available.
    - ``always`` runes (matching Normal difficulty) become individually toggleable ``scope="always"``
      affixes.
    - Dev typos (unknown keys) and ``difficultyMask == 0`` runes are skipped cleanly.
    - Selectable ``optionalRunes`` / RecalRune contracts are intentionally NOT auto-dumped here;
      they live in ``GET /api/affixes/catalog`` for the user to add selectively.
    """
    always_affixes: list[dict[str, Any]] = []
    challenge_runes: list[dict[str, Any]] = []
    challenge_summaries: list[str] = []

    for idx, raw_r in enumerate(raw_runes or ()):
        if not isinstance(raw_r, Mapping):
            continue
        try:
            diff_mask = parse_difficulty_mask(raw_r.get("difficultyMask", 0))
        except ValueError:
            continue
        if diff_mask == 0:
            continue
        canon_key = canonicalize_rune_key(str(raw_r.get("key") or ""))
        if canon_key not in OFFICIAL_RUNE_KEYS:
            continue

        bb_dict = blackboard_list_to_dict(raw_r.get("blackboard"))
        sel_in: dict[str, Any] = {}
        pm = raw_r.get("professionMask")
        bm = raw_r.get("buildableMask")
        if isinstance(pm, int) and pm != 0:
            sel_in["professionMask"] = pm
        if isinstance(bm, int) and bm != 0:
            sel_in["buildableMask"] = bm
        sel = compact_selector(sel_in)

        rune_entry: dict[str, Any] = {"key": canon_key, "blackboard": bb_dict}
        if sel:
            rune_entry["selector"] = sel

        meta = RUNE_KEY_BY_NAME.get(canon_key) or {}
        label = str(meta.get("label") or canon_key)
        bb_preview = ", ".join(f"{k}={v}" for k, v in list(bb_dict.items())[:4])
        summary = f"{label}（{bb_preview}）" if bb_preview else label

        is_challenge_only = diff_mask == 2 or ((diff_mask & 1) == 0 and (diff_mask & (2 | 8)) != 0)
        if is_challenge_only:
            challenge_runes.append(rune_entry)
            challenge_summaries.append(summary)
        else:
            always_affixes.append(
                {
                    "id": f"imported_{idx + 1}_{canon_key}",
                    "name": f"原关机制 · {label}",
                    "description": summary,
                    "enabled": True,
                    "category": infer_rune_category(canon_key),
                    "scope": "always",
                    "score": 0.0,
                    "mutex_group": None,
                    "essential": False,
                    "source": "imported",
                    "source_ref": f"{stage_id}:runes[{idx}]",
                    "runes": [rune_entry],
                }
            )

    if challenge_runes:
        official_desc = lookup_stage_challenge_description(stage_id, level_id=level_id)
        desc = official_desc or "；".join(challenge_summaries)
        always_affixes.append(
            {
                "id": "imported_challenge",
                "name": "突袭附加条件",
                "description": desc,
                "enabled": True,
                "category": infer_affix_category(challenge_runes),
                "scope": "challenge",
                "score": 0.0,
                "mutex_group": None,
                "essential": False,
                "source": "imported",
                "source_ref": f"{stage_id}#f#",
                "runes": challenge_runes,
            }
        )
    return always_affixes


def _rune_dedup_sig(raw_key: Any, raw_bb: Any) -> tuple[str, tuple[tuple[str, str], ...]]:
    canon_key = canonicalize_rune_key(str(raw_key or ""))
    bb = blackboard_list_to_dict(raw_bb)
    return (canon_key, tuple(sorted((str(k), str(v)) for k, v in bb.items())))


def _convert_crisis_stage_contracts(crisis_stage: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Promote all stage-bound RecalRune Crisis contracts cleanly into editable ``project.affixes``."""
    stage_ref = str(crisis_stage.get("stage_id") or "").strip()
    out: list[dict[str, Any]] = []
    for ct in crisis_stage.get("contracts") or ():
        if not isinstance(ct, Mapping):
            continue
        cid = str(ct.get("id") or "").strip()
        if not cid:
            continue
        raw_mg = ct.get("mutex_group")
        mutex_group = str(raw_mg).strip() if isinstance(raw_mg, str) and raw_mg.strip() else None
        is_essential = bool(ct.get("essential", False))
        is_fixed_base = is_essential and mutex_group is None
        runes = copy.deepcopy(list(ct.get("runes") or ()))
        out.append(
            {
                "id": cid,
                "name": str(ct.get("name") or cid).strip() or cid,
                "description": str(ct.get("description") or "").strip(),
                "enabled": True if is_fixed_base else False,
                "category": str(ct.get("category") or infer_affix_category(runes)),
                "scope": "always" if is_fixed_base else "optional",
                "score": float(ct.get("score") or 0.0),
                "mutex_group": mutex_group,
                "essential": is_essential,
                "source": "official_crisis",
                "source_ref": stage_ref,
                "runes": runes,
            }
        )
    return out


def import_stage_project(
    stage_id: str,
    *,
    theme_id: str | None = None,
    name: str | None = None,
    unpack_scene: bool = True,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> dict[str, Any]:
    """Import any official Arknights stage (including RecalRune Crisis stages) into normalized project JSON."""
    crisis_stage = find_crisis_stage(stage_id)
    target_stage_ref = (
        str(crisis_stage["level_id"])
        if (crisis_stage is not None and crisis_stage.get("level_id"))
        else stage_id
    )
    lvl = CustomLevelBuilder.from_stage(target_stage_ref, allow_standalone_fallback=False)
    lvl_doc = lvl.to_level_dict(ensure_playable=False)
    raw_level_id = str(lvl_doc.get("levelId") or "").strip()
    resolved_scene_id = normalize_scene_name(_resolve_official_scene_id(raw_level_id)) if raw_level_id else ""
    explicit_theme_override = bool(theme_id and str(theme_id).strip())
    resolved_theme: str | None = None
    if explicit_theme_override:
        cand_theme = _resolve_canonical_theme_id(str(theme_id))
        if not (theme_packs_root / cand_theme).is_dir():
            raise FileNotFoundError(f"指定的替换场景主题不存在: {theme_id!r}")
        resolved_theme = cand_theme
    else:
        resolved_theme = _guess_theme_for_stage(
            stage_id,
            level_id=raw_level_id,
            scene_id=resolved_scene_id,
            theme_packs_root=theme_packs_root,
        )

    dir_inv = {0: "UP", 1: "RIGHT", 2: "DOWN", 3: "LEFT"}
    traps: list[dict[str, Any]] = []
    for ti in (lvl_doc.get("predefines") or {}).get("tokenInsts") or []:
        if not isinstance(ti, Mapping):
            continue
        inst = ti.get("inst") or {}
        pos = ti.get("position") or {}
        ck = str(inst.get("characterKey") or "").strip()
        if not ck:
            continue
        tr_rec: dict[str, Any] = {
            "trap_id": ck,
            "row": int(pos.get("row", 0)),
            "col": int(pos.get("col", 0)),
            "direction": dir_inv.get(int(ti.get("direction", 1)), "RIGHT"),
            "hidden": bool(ti.get("hidden", False)),
            "alias": ti.get("alias"),
            "level": int(inst.get("level", 1) or 1),
            "phase": int(inst.get("phase", 0) or 0),
            "skill_index": int(ti.get("skillIndex", 0) or 0),
            "main_skill_lvl": int(ti.get("mainSkillLvl", 1) or 1),
            "extra_bb": copy.deepcopy(ti.get("overrideSkillBlackboard")),
        }
        if int(inst.get("favorPoint", 0) or 0) != 0:
            tr_rec["favor_point"] = int(inst["favorPoint"])
        if "favorBattlePhase" in inst and inst.get("favorBattlePhase") is not None:
            tr_rec["favor_battle_phase"] = int(inst["favorBattlePhase"])
        if int(inst.get("potentialRank", 0) or 0) != 0:
            tr_rec["potential_rank"] = int(inst["potentialRank"])
        if ti.get("skinId") is not None:
            tr_rec["skin_id"] = ti["skinId"]
        if ti.get("tmplId") is not None:
            tr_rec["tmpl_id"] = ti["tmplId"]
        if ti.get("uniEquipIds") is not None:
            tr_rec["uni_equip_ids"] = copy.deepcopy(ti["uniEquipIds"])
        if ti.get("showSpIllust"):
            tr_rec["show_sp_illust"] = True
        if ti.get("masterInfos") is not None:
            tr_rec["master_infos"] = copy.deepcopy(ti["masterInfos"])
        if ti.get("overrideTalents") is not None:
            tr_rec["override_talents"] = copy.deepcopy(ti["overrideTalents"])
        traps.append(tr_rec)

    predefines_raw = lvl_doc.get("predefines") or {}
    map_data_raw = lvl_doc.get("mapData") or {}
    imported_extras: dict[str, Any] = {
        "level_id": lvl_doc.get("levelId"),
        "map_id": lvl_doc.get("mapId"),
        "bgm_event": lvl_doc.get("bgmEvent"),
        "environment_se": lvl_doc.get("environmentSe"),
        "random_seed": lvl_doc.get("randomSeed"),
        "options": copy.deepcopy(lvl_doc.get("options") or {}),
        "tiles_disallow_to_locate": copy.deepcopy(lvl_doc.get("tilesDisallowToLocate")),
        "exclude_char_id_list": copy.deepcopy(lvl_doc.get("excludeCharIdList")),
        "runes": copy.deepcopy(lvl_doc.get("runes") or []),
        "optional_runes": copy.deepcopy(lvl_doc.get("optionalRunes") or {}),
        "global_buffs": copy.deepcopy(lvl_doc.get("globalBuffs") or []),
        "map_tags": list(map_data_raw.get("tags") or []),
        "block_edges": copy.deepcopy(map_data_raw.get("blockEdges") or []),
        "map_effects": copy.deepcopy(map_data_raw.get("effects")),
        "layer_rects": copy.deepcopy(map_data_raw.get("layerRects")),
        "routes": copy.deepcopy(lvl_doc.get("routes") or []),
        "extra_routes": copy.deepcopy(lvl_doc.get("extraRoutes") or []),
        "waves": copy.deepcopy(lvl_doc.get("waves") or []),
        "branches": copy.deepcopy(lvl_doc.get("branches") or {}),
        "enemies_local": copy.deepcopy(lvl_doc.get("enemies") or []),
        "enemy_db_refs": copy.deepcopy(lvl_doc.get("enemyDbRefs") or []),
        "token_cards": copy.deepcopy(predefines_raw.get("tokenCards") or []),
        "character_insts": copy.deepcopy(predefines_raw.get("characterInsts") or []),
        "character_cards": copy.deepcopy(predefines_raw.get("characterCards") or []),
        "hard_predefines": copy.deepcopy(lvl_doc.get("hardPredefines")),
        "opera_config": lvl_doc.get("operaConfig"),
        "camera_plugin": lvl_doc.get("cameraPlugin"),
    }

    scene_brushes: list[dict[str, Any]] = []
    scene_props: list[dict[str, Any]] = []
    scene_waters: list[dict[str, Any]] = []
    scene_layers: list[dict[str, Any]] = []
    scene_hidden_cells: list[list[int]] = []
    scene_void_tiles: list[list[int]] = []
    scene_cache_key: str | None = None
    scene_lighting: dict[str, Any] | None = None
    scene_void_policy: str | None = None
    use_theme_backdrop_ring = True

    if unpack_scene and raw_level_id:
        unpacked = _ensure_stage_scene_unpacked(raw_level_id)
        if unpacked is None:
            if not explicit_theme_override:
                raise FileNotFoundError(
                    f"无法找到官方关卡 {stage_id} 的原版场景资源"
                    f"（levelId={raw_level_id}, sceneId={resolved_scene_id}）。"
                    f"拒绝静默回退到错误主题；请确认本地客户端包含该场景 AB，或在导入时显式选择「替换场景视觉主题」。"
                )
        else:
            scene_cache_key, raw_unpacked_scene_id, cache_dir = unpacked
            resolved_scene_id = normalize_scene_name(raw_unpacked_scene_id or resolved_scene_id)
            pal_preview = json.loads((cache_dir / "palette_index.json").read_text(encoding="utf-8"))
            if not explicit_theme_override:
                scene_dir_theme = _resolve_theme_from_scene_dirs(
                    pal_preview.get("theme_dirs"),
                    theme_packs_root=theme_packs_root,
                )
                if scene_dir_theme:
                    resolved_theme = scene_dir_theme
            eff_theme_for_scene = resolved_theme or "main_01"
            if not (theme_packs_root / eff_theme_for_scene).is_dir():
                installed = _list_installed_theme_packs(theme_packs_root)
                eff_theme_for_scene = installed[0] if installed else "act16side"
            imported_scene = _import_stage_scene_assets(
                scene_cache_key,
                cache_dir,
                lvl.width,
                lvl.height,
                eff_theme_for_scene,
                include_geometry=not explicit_theme_override,
                theme_packs_root=theme_packs_root,
            )
            scene_waters = imported_scene["waters"]
            if not explicit_theme_override:
                scene_brushes = imported_scene["brushes"]
                scene_props = imported_scene["props"]
                scene_layers = imported_scene["visual_layers"]
                scene_hidden_cells = imported_scene["hidden_cells"]
                scene_void_tiles = imported_scene["void_tiles"]
                scene_lighting = imported_scene.get("scene_lighting")
                scene_void_policy = imported_scene.get("void_policy") or "all_forbidden"
                if not (scene_brushes or scene_props):
                    raise RuntimeError(
                        f"官方关卡 {stage_id} 原版场景解包结果为空（sceneId={resolved_scene_id}），请检查场景 AB 资源"
                    )
                use_theme_backdrop_ring = False

    if resolved_theme is None or not (theme_packs_root / resolved_theme).is_dir():
        installed = (
            sorted(p.name for p in theme_packs_root.iterdir() if p.is_dir() and not p.name.startswith("_"))
            if theme_packs_root.is_dir()
            else []
        )
        if installed:
            resolved_theme = "main_01" if "main_01" in installed else installed[0]
        elif not explicit_theme_override and resolved_scene_id:
            # Native official stage renders directly from its official scene bundle without requiring theme packs.
            resolved_theme = resolved_theme or "main_01"
        else:
            raise FileNotFoundError(f"主题包目录为空: {theme_packs_root}")

    imported_enemies: list[dict[str, Any]] = []
    for ref in lvl_doc.get("enemyDbRefs") or []:
        if not isinstance(ref, Mapping) or not ref.get("id"):
            continue
        od_raw = ref.get("overwrittenData")
        use_db = bool(ref.get("useDb", True))
        item: dict[str, Any] = {
            "id": str(ref["id"]),
            "level": int(ref.get("level", 0) or 0),
            "use_db": use_db,
        }
        if ref.get("overwrittenKey"):
            item["overwritten_key"] = str(ref["overwrittenKey"])
        if isinstance(od_raw, Mapping):
            od_name = od_raw.get("name")
            if isinstance(od_name, Mapping) and od_name.get("m_defined") and od_name.get("m_value"):
                item["name"] = str(od_name["m_value"])
            od_pk = od_raw.get("prefabKey")
            if isinstance(od_pk, Mapping) and od_pk.get("m_defined") and od_pk.get("m_value"):
                item["prefab_key"] = str(od_pk["m_value"])
        ov = extract_enemy_overrides(od_raw)
        if ov:
            item["overrides"] = ov
        if od_raw:
            item["raw_overwritten_data"] = copy.deepcopy(od_raw)
        imported_enemies.append(item)

    raw_opts = lvl_doc.get("options") if isinstance(lvl_doc.get("options"), Mapping) else {}
    imported_level_options: dict[str, Any] = {
        "initialCost": int(raw_opts.get("initialCost", 10) or 10),
        "maxCost": int(raw_opts.get("maxCost", 99) or 99),
        "maxLifePoint": int(raw_opts.get("maxLifePoint", 3) or 3),
        "characterLimit": int(raw_opts.get("characterLimit", 8) or 8),
        "moveMultiplier": float(raw_opts.get("moveMultiplier", 0.5) or 0.5),
    }
    if lvl_doc.get("bgmEvent"):
        imported_level_options["bgmEvent"] = str(lvl_doc["bgmEvent"])

    if crisis_stage is not None:
        source_stage_id = str(crisis_stage["stage_id"])
        default_label = str(crisis_stage.get("name") or source_stage_id).strip() or source_stage_id
    else:
        source_stage_id = str(stage_id)
        default_label = f"remix_{stage_id}"
    safe_label = str(name or default_label).replace("/", "_").replace(" ", "_")
    extracted_components = _extract_official_stage_components(lvl_doc)
    extracted_regions = _extract_official_stage_regions(lvl_doc, lvl.width, lvl.height)
    tiles_out = tiles_from_level_builder(lvl)

    if not explicit_theme_override and (scene_hidden_cells or scene_brushes):
        hidden_rc = {(int(pt[0]), int(pt[1])) for pt in scene_hidden_cells}
        in_grid_prop_rc = {
            (int(pr.get("row", -1)), int(pr.get("col", -1)))
            for pr in scene_props
            if pr.get("layer") != _STAGE_OUTER_LAYER_NAME
        }
        for t in tiles_out:
            rc = (int(t["row"]), int(t["col"]))
            tk = str(t.get("tile_key") or "")
            if rc in hidden_rc and (rc in in_grid_prop_rc or tk in ("tile_telin", "tile_telout", "tile_stairs")):
                t["hide_default_overlay"] = True

    if crisis_stage is not None:
        imported_affixes = _convert_crisis_stage_contracts(crisis_stage)
        # Only deduplicate built-in LevelData.runes against always-active fixed base affixes;
        # never strip built-in host runes (e.g. env_rune / default hiddenGroups) because an
        # optional (disabled-by-default) contract happens to share a signature.
        promoted_sigs = {
            _rune_dedup_sig(r.get("key"), r.get("blackboard"))
            for af in imported_affixes
            if af.get("enabled")
            for r in (af.get("runes") or ())
            if isinstance(r, Mapping)
        }
        imported_extras["runes"] = [
            raw_r
            for raw_r in (imported_extras.get("runes") or [])
            if isinstance(raw_r, Mapping)
            and _rune_dedup_sig(raw_r.get("key"), raw_r.get("blackboard")) not in promoted_sigs
        ]
        disable_imported_runes = False
    else:
        imported_affixes = _convert_imported_level_runes(
            str(stage_id),
            lvl_doc.get("runes"),
            level_id=str(lvl_doc.get("levelId") or "") or None,
        )
        disable_imported_runes = True

    proj_opts: dict[str, Any] = {
        "per_cell_ground_graphics": False,
        "void_policy": scene_void_policy if scene_void_policy else "auto_outer_forbidden",
        "enable_functional_fallbacks": True,
        "use_theme_backdrop_ring": use_theme_backdrop_ring,
        "disable_imported_runes": disable_imported_runes,
    }
    if scene_cache_key:
        proj_opts["stage_scene_cache_key"] = scene_cache_key
    if resolved_scene_id:
        proj_opts["stage_scene_id"] = resolved_scene_id
        if not explicit_theme_override:
            proj_opts["native_scene_name"] = resolved_scene_id
    if explicit_theme_override:
        proj_opts["explicit_theme_override"] = True
    if scene_hidden_cells:
        proj_opts["stage_hidden_cells"] = scene_hidden_cells
    if scene_void_tiles:
        proj_opts["stage_void_tiles"] = scene_void_tiles

    resolved_lighting = (
        scene_lighting
        if (scene_lighting is not None and not explicit_theme_override)
        else extract_editor_lighting_from_theme(resolved_theme, theme_packs_root=theme_packs_root)
    )

    return normalize_project(
        {
            "name": safe_label,
            "source_stage_id": source_stage_id,
            "scene_name": "" if explicit_theme_override else resolved_scene_id,
            "scene_mode": "custom" if (explicit_theme_override or not resolved_scene_id) else "native",
            "theme_id": resolved_theme,
            "width": lvl.width,
            "height": lvl.height,
            "components": extracted_components,
            "regions": extracted_regions,
            "visual_layers": scene_layers,
            "tiles": tiles_out,
            "brushes": scene_brushes,
            "props": scene_props,
            "traps": traps,
            "waters": scene_waters,
            "lighting": resolved_lighting,
            "enemies": imported_enemies,
            "routes": copy.deepcopy(lvl_doc.get("routes") or []),
            "extra_routes": copy.deepcopy(lvl_doc.get("extraRoutes") or []),
            "branches": copy.deepcopy(lvl_doc.get("branches") or {}),
            "waves": copy.deepcopy(lvl_doc.get("waves") or []),
            "level_options": imported_level_options,
            "affixes": imported_affixes,
            "options": proj_opts,
            "imported_level_extras": imported_extras,
        }
    )
