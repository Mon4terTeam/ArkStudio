#!/usr/bin/env python3
"""Fast, deterministic Recipe-Based Hydrator for `_common_functional/skin_variants/`.

Instead of re-discovering skins from scratch across 3,126 FlatBuffer levels and 678 scenes,
this tool reads the curated pure-JSON recipe (`ark-battle/data/theme_build_meta/skins_catalog.json`)
and extracts ONLY the exact known target GameObjects (`.arkm` meshes, PBR `.png` textures, and
128x128 thumbnails) directly from the user's local Arknights PC client + cached historical `.ab`
bundles using Windows `spawn`-safe multiprocessing.

Key guarantees:
  - 100.000% exact `skins_catalog.json` (all 573 confirmed + 256 ambiguous skins) &
    `user_decisions.json` (66 human QA decisions seeded when absent).
  - ZERO 3,126-level FlatBuffers decoding, ZERO heuristic clustering/IoU drift.
  - Shared theme textures already written on disk are skipped across stages (decoded ONCE).
  - 100% cross-platform Windows/macOS/Linux; zero `/tmp`; zero PII.

Usage:
    python ark-battle/tools/custom_map_kit/scripts/hydrate_skins_from_catalog.py --workers 8 --verify
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
import gc
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import struct
import sys
import time
from typing import Any

from PIL import Image
import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler

TOOLS_DIR = Path(__file__).resolve().parents[2]
ARK_BATTLE_ROOT = TOOLS_DIR.parent
SRC_DIR = ARK_BATTLE_ROOT / "src"

for _p in (str(SRC_DIR), str(TOOLS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import export_map_assets as ema  # noqa: E402
from arkstudio.core.layout import ResourceLayout  # noqa: E402
from arkstudio.core.runtime_paths import (  # noqa: E402
    default_client_ab_root,
    resolve_client_data_file,
    state_root,
)
from arkstudio.materials.context import material_directory  # noqa: E402
from map_editor.arkm_thumb_renderer import render_arkm_to_image  # noqa: E402
from theme_adapters import scene_importer as _si_mod  # noqa: E402
from theme_adapters.light_extractor import (  # noqa: E402
    _ensure_lz4ak_decoder,
    _get_scenes_filename_index,
    find_stage_scene_ab,
)
from theme_adapters.scene_importer import (  # noqa: E402
    _SceneMaterialLibrary,
    _auto_detect_theme_dirs,
    _mat3_inv_transpose,
    _mat3_vec_norm,
    _mat4_det3,
    _mat4_mul,
    _mat4_point,
    _trs_mat4,
    force_opaque_rgba,
)

DEFAULT_CATALOG_RECIPE = ARK_BATTLE_ROOT / "data" / "theme_build_meta" / "skins_catalog.json"
DEFAULT_MESH_HINTS = ARK_BATTLE_ROOT / "data" / "theme_build_meta" / "skin_mesh_hints.json"
DEFAULT_SEED_DECISIONS = ARK_BATTLE_ROOT / "data" / "skin_user_decisions.json"
DEFAULT_WORKERS = min(8, max(2, os.cpu_count() or 4))

_TEX_KEYS: tuple[str, ...] = (
    "texture_path",
    "normal_path",
    "metallic_path",
    "emission_path",
    "dissolve_path",
)
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_ARKM_MAGIC = b"ARKM"


def _atomic_write_bytes(dst: Path, data: bytes, *, skip_if_exists: bool = True) -> None:
    if skip_if_exists and dst.is_file() and dst.stat().st_size > 0:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.parent / f".{dst.name}.tmp.{os.getpid()}"
    try:
        tmp.write_bytes(data)
        for attempt in range(6):
            try:
                os.replace(tmp, dst)
                return
            except PermissionError:
                if dst.is_file() and dst.stat().st_size > 0 and skip_if_exists:
                    tmp.unlink(missing_ok=True)
                    return
                if attempt == 5:
                    raise
                time.sleep(0.02 * (attempt + 1))
    finally:
        tmp.unlink(missing_ok=True)


def _load_sql_scene_maps(cur_state: Path) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Read `scenes/... -> [arts/maps/<theme>]` and `stem -> scenes/...ab` once from resources.sqlite."""
    scene_themes: dict[str, set[str]] = defaultdict(set)
    scene_by_stem: dict[str, str] = {}
    try:
        key = material_directory(state=cur_state)
        db_path = ResourceLayout(cur_state).catalog(key) / "resources.sqlite"
        if not db_path.is_file():
            return {}, {}
        con = sqlite3.connect(str(db_path))
        try:
            for sname, dep in con.execute(
                """
                SELECT b1.name, b2.name
                FROM bundles b1
                JOIN dependencies d ON d.bundle_id = b1.id
                JOIN bundles b2 ON b2.id = d.dependency_id
                WHERE b1.name LIKE 'scenes/%' AND b2.name LIKE 'arts/maps/%'
                """
            ).fetchall():
                sn = str(sname).replace("\\", "/").lower()
                m = re.match(r"arts/maps/([^/]+)/", str(dep).replace("\\", "/").lower())
                if m and m.group(1) != "common":
                    scene_themes[sn].add(m.group(1))
            for (sname,) in con.execute(
                "SELECT name FROM bundles WHERE name LIKE 'scenes/%' AND name NOT LIKE '%lightingdata%'"
            ).fetchall():
                sn = str(sname).replace("\\", "/").lower()
                fname = sn.rsplit("/", 1)[-1]
                stem = fname.removesuffix(".ab").removeprefix("level_")
                scene_by_stem.setdefault(stem, sn)
        finally:
            con.close()
    except Exception:
        return {}, {}
    return {k: sorted(v) for k, v in scene_themes.items()}, scene_by_stem


def _extract_submesh_world(
    mh: MeshHandler,
    sub_tris: list[tuple[int, int, int]],
    wm: list[list[float]] | None,
) -> tuple[
    list[tuple[float, float, float]],
    list[tuple[float, float, float]],
    list[tuple[float, float]],
    list[tuple[int, int, int]],
    tuple[float, float, float, float, float, float],
] | None:
    if not sub_tris:
        return None
    has_norms = bool(getattr(mh, "m_Normals", None)) and len(mh.m_Normals) >= len(mh.m_Vertices)
    has_uvs = bool(getattr(mh, "m_UV0", None)) and len(mh.m_UV0) >= len(mh.m_Vertices)
    inv_t = _mat3_inv_transpose(wm) if wm is not None else None
    flip_winding = (wm is not None) and (_mat4_det3(wm) < 0.0)

    remap: dict[int, int] = {}
    pos: list[tuple[float, float, float]] = []
    norms: list[tuple[float, float, float]] = []
    uvs: list[tuple[float, float]] = []
    tris: list[tuple[int, int, int]] = []
    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []

    for i0, i1, i2 in sub_tris:
        tri_out: list[int] = []
        for vi in (i0, i1, i2):
            ni = remap.get(vi)
            if ni is None:
                v = mh.m_Vertices[vi]
                p = (float(v[0]), float(v[1]), float(v[2]))
                if wm is not None:
                    p = _mat4_point(wm, p)
                if has_norms:
                    nv = mh.m_Normals[vi]
                    n = (float(nv[0]), float(nv[1]), float(nv[2]))
                    if inv_t is not None:
                        n = _mat3_vec_norm(inv_t, n)
                else:
                    n = (0.0, 0.0, -1.0)
                if has_uvs:
                    uv = mh.m_UV0[vi]
                    u = (float(uv[0]), float(uv[1]))
                else:
                    u = (0.0, 0.0)
                ni = len(pos)
                remap[vi] = ni
                pos.append(p)
                norms.append(n)
                uvs.append(u)
                xs.append(p[0])
                ys.append(p[1])
                zs.append(p[2])
            tri_out.append(ni)
        if flip_winding:
            tris.append((tri_out[0], tri_out[2], tri_out[1]))
        else:
            tris.append((tri_out[0], tri_out[1], tri_out[2]))

    if not xs or not tris:
        return None
    return pos, norms, uvs, tris, (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))


# ---------------------------------------------------------------------------
# Windows spawn-safe multiprocessing worker state & function
# ---------------------------------------------------------------------------

_W_AB_WIN_ROOT: Path | None = None
_W_HIST_AB_ROOT: Path | None = None
_W_SKIN_ROOT: Path | None = None
_W_SQL_THEMES: dict[str, list[str]] = {}
_W_FORCE: bool = False
_W_STAGE_COUNTER: int = 0


def _init_hydrate_worker(
    client_dir_str: str,
    ab_win_root_str: str,
    hist_ab_root_str: str,
    skin_root_str: str,
    sql_themes: dict[str, list[str]],
    force: bool,
) -> None:
    global _W_AB_WIN_ROOT, _W_HIST_AB_ROOT, _W_SKIN_ROOT, _W_SQL_THEMES, _W_FORCE, _W_STAGE_COUNTER
    if client_dir_str:
        os.environ["ARKSTUDIO_CLIENT_DIR"] = client_dir_str
    _ensure_lz4ak_decoder()
    _W_AB_WIN_ROOT = Path(ab_win_root_str)
    _W_HIST_AB_ROOT = Path(hist_ab_root_str)
    _W_SKIN_ROOT = Path(skin_root_str)
    _W_SQL_THEMES = sql_themes
    _W_FORCE = bool(force)
    _W_STAGE_COUNTER = 0


def _resolve_theme_dirs_for_scene(scene_ab: Path, scene_rel_sql: str) -> list[Path]:
    assert _W_AB_WIN_ROOT is not None and _W_HIST_AB_ROOT is not None
    dirs: list[Path] = []
    seen: set[Path] = set()

    def _add(p: Path) -> None:
        if p.is_dir():
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                dirs.append(rp)

    # 1. Fast path: SQL scene -> arts/maps/<theme> mapping
    if scene_rel_sql and scene_rel_sql in _W_SQL_THEMES:
        for tname in _W_SQL_THEMES[scene_rel_sql]:
            _add(_W_AB_WIN_ROOT / "arts" / "maps" / tname)
        _add(_W_AB_WIN_ROOT / "arts" / "maps" / "common")
        return dirs

    # 2. Historical / standalone fallback: auto-detect via CAB/PathID (includes historical_ab/Android/arts/maps)
    for d in _auto_detect_theme_dirs(scene_ab, _W_AB_WIN_ROOT):
        _add(d)
    _add(_W_AB_WIN_ROOT / "arts" / "maps" / "common")
    return dirs


_TILE_GO_RE = re.compile(r"^\((\d+),(\d+)\)#")


def _extract_map_grid_from_gos(
    go_name_by_pid: dict[int, str],
) -> tuple[int, int] | None:
    """Derive exact `(width, height)` directly from Unity scene tile GOs `(<row>,<col>)#<tile_key>`."""
    max_r = -1
    max_c = -1
    for gname in go_name_by_pid.values():
        m = _TILE_GO_RE.match(gname)
        if m:
            r = int(m.group(1))
            c = int(m.group(2))
            if r > max_r:
                max_r = r
            if c > max_c:
                max_c = c
    if max_r >= 0 and max_c >= 0:
        return (max_c + 1, max_r + 1)
    return None


def _hydrate_one_stage_worker(
    task: tuple[str, str, str, list[dict[str, Any]]],
) -> tuple[str, int, int, int, list[str]]:
    """Extract ONLY the exact target GameObjects & referenced textures/thumbs for one stage."""
    global _W_STAGE_COUNTER
    assert _W_SKIN_ROOT is not None and _W_AB_WIN_ROOT is not None

    stage_id, scene_ab_str, scene_rel_sql, items = task
    scene_ab = Path(scene_ab_str)
    skin_root = _W_SKIN_ROOT
    force = _W_FORCE

    # Fast skip: if every single mesh, texture, and thumb for all items in this stage already exist on disk!
    if not force:
        all_present = True
        for it in items:
            mspec = it["mesh_spec"]
            if not (skin_root / mspec["mesh_path"]).is_file():
                all_present = False
                break
            mat = mspec.get("material") or {}
            for tk in _TEX_KEYS:
                tv = mat.get(tk)
                if tv and not (skin_root / tv).is_file():
                    all_present = False
                    break
            if not all_present:
                break
            tf = it.get("thumb_file")
            if tf and not (skin_root / tf).is_file():
                all_present = False
                break
        if all_present:
            return stage_id, 0, 0, 0, []

    errors: list[str] = []
    meshes_written = 0
    texs_written = 0
    thumbs_written = 0

    try:
        senv = UnityPy.load(str(scene_ab))
    except Exception as exc:
        return stage_id, 0, 0, 0, [f"{stage_id}: UnityPy.load failed: {exc}"]

    # Index GameObjects, Transforms, MeshFilters, MeshRenderers, Meshes in ONE fast pass
    go_name_by_pid: dict[int, str] = {}
    tf_raw_by_pid: dict[int, dict[str, Any]] = {}
    tf_by_go_pid: dict[int, int] = {}
    mf_by_go_pid: dict[int, int] = {}
    mesh_obj_by_pid: dict[int, Any] = {}
    mrs_by_go_name: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)

    needed_go_names: set[str] = set()
    for it in items:
        needed_go_names.add(it["target_go"])
        needed_go_names.add(it["target_go"].lower())

    mr_list: list[tuple[int, dict[str, Any]]] = []
    go_active_by_pid: dict[int, bool] = {}
    for obj in senv.objects:
        tname = obj.type.name
        if tname == "GameObject":
            try:
                tt = obj.read_typetree()
                go_name_by_pid[obj.path_id] = str(tt.get("m_Name") or "")
                go_active_by_pid[obj.path_id] = bool(tt.get("m_IsActive", True))
            except Exception:
                pass
        elif tname == "Transform":
            try:
                tt = obj.read_typetree()
                tf_raw_by_pid[obj.path_id] = tt
                gpid = int((tt.get("m_GameObject") or {}).get("m_PathID", 0))
                if gpid:
                    tf_by_go_pid[gpid] = obj.path_id
            except Exception:
                pass
        elif tname == "MeshFilter":
            try:
                tt = obj.read_typetree()
                gpid = int((tt.get("m_GameObject") or {}).get("m_PathID", 0))
                mpid = int((tt.get("m_Mesh") or {}).get("m_PathID", 0))
                if gpid and mpid:
                    mf_by_go_pid[gpid] = mpid
            except Exception:
                pass
        elif tname == "MeshRenderer":
            try:
                tt = obj.read_typetree()
                if tt.get("m_Enabled", True):
                    mr_list.append((obj.path_id, tt))
            except Exception:
                pass
        elif tname == "Mesh":
            mesh_obj_by_pid[obj.path_id] = obj

    for mr_pid, mr_tt in mr_list:
        gpid = int((mr_tt.get("m_GameObject") or {}).get("m_PathID", 0))
        if not go_active_by_pid.get(gpid, True):
            continue
        gname = go_name_by_pid.get(gpid, "")
        if not gname:
            continue
        if gname in needed_go_names or gname.lower() in needed_go_names:
            mrs_by_go_name[gname].append((gpid, mr_tt))
            mrs_by_go_name[gname.lower()].append((gpid, mr_tt))

    # Lazy world-matrix & mesh-handler caches (ONLY computed for matched target GOs!)
    wm_cache: dict[int, list[list[float]]] = {}

    def _get_world_mat(tf_pid: int) -> list[list[float]]:
        if tf_pid in wm_cache:
            return wm_cache[tf_pid]
        tt = tf_raw_by_pid.get(tf_pid)
        if not tt:
            ident = [
                [1.0, 0.0, 0.0, 0.0],
                [0.0, 1.0, 0.0, 0.0],
                [0.0, 0.0, 1.0, 0.0],
                [0.0, 0.0, 0.0, 1.0],
            ]
            wm_cache[tf_pid] = ident
            return ident
        local_m = _trs_mat4(tt)
        father = int((tt.get("m_Father") or {}).get("m_PathID", 0))
        res = _mat4_mul(_get_world_mat(father), local_m) if father and father in tf_raw_by_pid else local_m
        wm_cache[tf_pid] = res
        return res

    mh_cache: dict[int, tuple[MeshHandler, list[list[tuple[int, int, int]]]]] = {}

    def _get_mesh_handler(mesh_pid: int) -> tuple[MeshHandler, list[list[tuple[int, int, int]]]] | None:
        if mesh_pid in mh_cache:
            return mh_cache[mesh_pid]
        mobj = mesh_obj_by_pid.get(mesh_pid)
        if mobj is None:
            return None
        try:
            mesh_read = mobj.read()
            mh = MeshHandler(mesh_read)
            mh.process()
            raw_subs = mh.get_triangles()
            sub_tris: list[list[tuple[int, int, int]]] = []
            for st in raw_subs:
                sub_tris.append([(int(t[0]), int(t[1]), int(t[2])) for t in st])
            mh_cache[mesh_pid] = (mh, sub_tris)
            return mh_cache[mesh_pid]
        except Exception:
            return None

    # Lazy Material Library: ONLY initialized if at least one texture PNG in this stage is missing!
    mat_lib: _SceneMaterialLibrary | None = None
    tmp_tex_dir = skin_root / ".tmp_hydrate_tex" / f"w_{os.getpid()}"
    map_dims: tuple[int, int] | None = _extract_map_grid_from_gos(go_name_by_pid)

    def _ensure_mat_lib(force_autodetect: bool = False) -> _SceneMaterialLibrary:
        nonlocal mat_lib
        if mat_lib is None or force_autodetect:
            (tmp_tex_dir / "textures").mkdir(parents=True, exist_ok=True)
            tdirs = _resolve_theme_dirs_for_scene(scene_ab, "" if force_autodetect else scene_rel_sql)
            mat_lib = _SceneMaterialLibrary(senv, tdirs, tmp_tex_dir / "textures")
        return mat_lib

    try:
        for it in items:
            iid = it["id"]
            tgo = it["target_go"]
            mspec = it["mesh_spec"]
            mat_spec = mspec.get("material") or {}
            mesh_rel = str(mspec["mesh_path"])
            mesh_abs = skin_root / mesh_rel
            is_p2_style = mesh_rel.startswith("assets/meshes/")

            need_mesh = force or (not mesh_abs.is_file())
            missing_tex_keys = [
                tk
                for tk in _TEX_KEYS
                if mat_spec.get(tk) and (force or not (skin_root / str(mat_spec[tk])).is_file())
            ]
            tf_rel = str(it.get("thumb_file") or "")
            thumb_abs = (skin_root / tf_rel) if tf_rel else None
            need_thumb = bool(thumb_abs is not None and (force or not thumb_abs.is_file()))

            if not (need_mesh or missing_tex_keys or need_thumb):
                continue

            cands = mrs_by_go_name.get(tgo) or mrs_by_go_name.get(tgo.lower()) or []
            if not cands:
                errors.append(f"{stage_id}/{iid}: target GameObject {tgo!r} not found in {scene_ab.name}")
                continue

            # Deduplicate candidates by gpid
            uniq_cands: list[tuple[int, dict[str, Any]]] = []
            seen_g = set()
            for gp, mtt in cands:
                if gp not in seen_g:
                    seen_g.add(gp)
                    uniq_cands.append((gp, mtt))

            # Enumerate individual submesh candidates `(gpid, mr_tt, mat_pid, ext)` — NEVER merge multi-material submeshes!
            def _extract_submesh_cands(gpid: int, mr_tt: dict[str, Any]) -> list[tuple[int, dict[str, Any], int, tuple[Any, ...]]]:
                mpid = mf_by_go_pid.get(gpid, 0)
                if not mpid:
                    return []
                mh_res = _get_mesh_handler(mpid)
                if mh_res is None:
                    return []
                mh, sub_tris = mh_res
                sb = mr_tt.get("m_StaticBatchInfo") or {}
                first_sub = int(sb.get("firstSubMesh", 0))
                sub_cnt = int(sb.get("subMeshCount", 0))
                is_static_batch = sub_cnt > 0
                actual_cnt = sub_cnt if is_static_batch else len(sub_tris)
                wm = None if is_static_batch else _get_world_mat(tf_by_go_pid.get(gpid, 0))
                mrefs = mr_tt.get("m_Materials") or []
                out_cands: list[tuple[int, dict[str, Any], int, tuple[Any, ...]]] = []
                for k in range(actual_cnt):
                    si = first_sub + k
                    if si >= len(sub_tris) or not sub_tris[si]:
                        continue
                    mref_k = mrefs[min(k, len(mrefs) - 1)] if mrefs else {}
                    mat_pid_k = int(mref_k.get("m_PathID", 0)) if isinstance(mref_k, dict) else 0
                    ext = _extract_submesh_world(mh, sub_tris[si], wm)
                    if ext is None:
                        continue
                    out_cands.append((gpid, mr_tt, mat_pid_k, ext))
                return out_cands

            sub_cands: list[tuple[int, dict[str, Any], int, tuple[Any, ...]]] = []
            for gp, mtt in uniq_cands:
                sub_cands.extend(_extract_submesh_cands(gp, mtt))

            if not sub_cands:
                errors.append(f"{stage_id}/{iid}: failed to extract mesh for {tgo!r}")
                continue

            vcells = it.get("verified_cells") or []
            if len(sub_cands) == 1:
                chosen_gpid, chosen_mr, chosen_mat_pid, chosen_ext = sub_cands[0]
            else:
                # Filter out giant unrelated submeshes when selecting among multi-submesh / duplicate GOs
                compact = [
                    sc
                    for sc in sub_cands
                    if (sc[3][4][1] - sc[3][4][0]) <= 3.0
                    and (sc[3][4][3] - sc[3][4][2]) <= 3.0
                    and (sc[3][4][5] - sc[3][4][4]) <= 3.0
                ]
                pool_cands = compact or sub_cands

                # Match target texture stem from mat_spec["texture_path"] if multiple materials exist
                want_tex_stem = ""
                raw_tp = str(mat_spec.get("texture_path") or "")
                if raw_tp:
                    stem_raw = Path(raw_tp).stem.lower()
                    # Strip trailing content hash `_xxxxxxxxxx` and `_opaque`/`_alpha`
                    stem_raw = re.sub(r"_[0-9a-f]{8,12}$", "", stem_raw)
                    stem_raw = re.sub(r"_(opaque|alpha)$", "", stem_raw)
                    want_tex_stem = stem_raw

                distinct_mats = {sc[2] for sc in pool_cands if sc[2]}
                if len(distinct_mats) > 1 and want_tex_stem:
                    ml = _ensure_mat_lib()
                    mat_matched: list[tuple[int, dict[str, Any], int, tuple[Any, ...]]] = []
                    for sc in pool_cands:
                        mpid_k = sc[2]
                        if not mpid_k:
                            continue
                        if mpid_k not in ml.mat_by_pid:
                            ml = _ensure_mat_lib(force_autodetect=True)
                        entry_m = ml.mat_by_pid.get(mpid_k)
                        if not entry_m:
                            continue
                        _, md = entry_m
                        sp = md.get("m_SavedProperties") or {}
                        tex_hit = False
                        for tk_env, tv_env in sp.get("m_TexEnvs") or []:
                            if tk_env != "_MainTex":
                                continue
                            tpid = int((tv_env.get("m_Texture") or {}).get("m_PathID", 0))
                            tobj_ent = ml.tex_obj_by_pid.get(tpid)
                            if tobj_ent:
                                try:
                                    tname_s = str(getattr(tobj_ent[1].read(), "m_Name", "") or "").lower()
                                    tname_norm = re.sub(r"[^a-z0-9_]+", "_", tname_s).strip("_")
                                    if tname_norm == want_tex_stem or want_tex_stem in tname_norm or tname_norm in want_tex_stem:
                                        tex_hit = True
                                except Exception:
                                    pass
                        if tex_hit:
                            mat_matched.append(sc)
                    if mat_matched:
                        pool_cands = mat_matched

                # Disambiguate multi-submesh / duplicate-GO candidates using exact (nv, nt, sx, sy, sz) hint when present
                mhint = it.get("mesh_hint")
                if mhint and len(pool_cands) > 1:
                    h_nv, h_nt, h_sx, h_sy, h_sz = int(mhint[0]), int(mhint[1]), float(mhint[2]), float(mhint[3]), float(mhint[4])
                    exact_nt = [sc for sc in pool_cands if len(sc[3][0]) == h_nv and len(sc[3][3]) == h_nt]
                    if exact_nt:
                        pool_cands = exact_nt
                    else:
                        pool_cands = sorted(
                            pool_cands,
                            key=lambda sc: (
                                abs(len(sc[3][0]) - h_nv)
                                + abs(len(sc[3][3]) - h_nt)
                                + 50.0
                                * (
                                    abs((sc[3][4][1] - sc[3][4][0]) - h_sx)
                                    + abs((sc[3][4][3] - sc[3][4][2]) - h_sy)
                                    + abs((sc[3][4][5] - sc[3][4][4]) - h_sz)
                                )
                            ),
                        )[:1]

                # Among remaining candidates, prefer closest to verified_cells (if any)
                best_sc = pool_cands[0]
                best_dist = 1e9
                for sc in pool_cands:
                    x0, x1, y0, y1, _z0, _z1 = sc[3][4]
                    mx, my = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
                    if map_dims and vcells:
                        mw, mh_i = map_dims
                        d = min(
                            math.hypot(mx - (c - (mw - 1) * 0.5), my - (r - (mh_i - 1) * 0.5))
                            for r, c in vcells
                        )
                    else:
                        d = 0.0
                    if d < best_dist:
                        best_dist = d
                        best_sc = sc
                chosen_gpid, chosen_mr, chosen_mat_pid, chosen_ext = best_sc

            # 1. Write target .arkm mesh
            if need_mesh:
                pos, norms, uvs, tris, (x0, x1, y0, y1, z0, z1) = chosen_ext
                cx = 0.5 * (x0 + x1)
                cy = 0.5 * (y0 + y1)
                cz = 0.5 * (z0 + z1)
                # Compute exact cell center (wx, wy) from map_dims grid parity (matches p1 & p2!)
                if map_dims:
                    mw, mh_i = map_dims
                    ox = (mw - 1) * 0.5
                    oy = (mh_i - 1) * 0.5
                    wx = round(cx + ox) - ox
                    wy = round(cy + oy) - oy
                else:
                    wx = round(cx * 2.0) * 0.5
                    wy = round(cy * 2.0) * 0.5
                clean_center = abs(cx - wx) <= 0.16 and abs(cy - wy) <= 0.16
                if is_p2_style:
                    local_pos = [(px - wx, py - wy, pz) for (px, py, pz) in pos]
                else:
                    ref_x = wx if clean_center else cx
                    ref_y = wy if clean_center else cy
                    local_pos = [(px - ref_x, py - ref_y, pz - cz) for (px, py, pz) in pos]

                tmp_arkm = skin_root / ".tmp_hydrate_tex" / f"mesh_{os.getpid()}.arkm"
                tmp_arkm.parent.mkdir(parents=True, exist_ok=True)
                try:
                    ema._write_arkm(tmp_arkm, local_pos, norms, uvs, tris)
                    _atomic_write_bytes(mesh_abs, tmp_arkm.read_bytes(), skip_if_exists=not force)
                    meshes_written += 1
                finally:
                    tmp_arkm.unlink(missing_ok=True)

            # 2. Extract ONLY missing target texture PNGs
            if missing_tex_keys:
                mats_arr = chosen_mr.get("m_Materials") or []
                mat_pid = chosen_mat_pid or (int((mats_arr[0] or {}).get("m_PathID", 0)) if mats_arr else 0)
                if not mat_pid:
                    errors.append(f"{stage_id}/{iid}: no Material PathID on {tgo!r}")
                else:
                    ml = _ensure_mat_lib()
                    if mat_pid not in ml.mat_by_pid:
                        ml = _ensure_mat_lib(force_autodetect=True)
                    blend_l = str(mat_spec.get("blend_mode") or "opaque").lower()
                    prefer_cutout = blend_l == "cutout"
                    info = ml.get_material_info(
                        mat_pid,
                        prefer_leaf_cutout=prefer_cutout,
                        standalone=True,
                        is_backdrop=False,
                    )
                    res_mat = info[1] if info else {}
                    alt_mat: dict[str, Any] | None = None
                    for tk in missing_tex_keys:
                        dst_rel = str(mat_spec[tk])
                        dst_abs = skin_root / dst_rel
                        if not force and dst_abs.is_file() and dst_abs.stat().st_size > 0:
                            continue
                        src_rel = res_mat.get(tk)
                        if not src_rel:
                            if alt_mat is None:
                                alt_info = ml.get_material_info(
                                    mat_pid,
                                    prefer_leaf_cutout=not prefer_cutout,
                                    standalone=True,
                                    is_backdrop=False,
                                )
                                alt_mat = alt_info[1] if alt_info else {}
                            src_rel = alt_mat.get(tk)
                        if not src_rel:
                            # If multi-material GO had a sibling material carrying this PBR slot, check it too
                            for sib_m in mats_arr:
                                sib_pid = int((sib_m or {}).get("m_PathID", 0))
                                if not sib_pid or sib_pid == mat_pid:
                                    continue
                                if sib_pid not in ml.mat_by_pid:
                                    ml = _ensure_mat_lib(force_autodetect=True)
                                sib_info = ml.get_material_info(
                                    sib_pid,
                                    prefer_leaf_cutout=prefer_cutout,
                                    standalone=True,
                                    is_backdrop=False,
                                )
                                if sib_info and sib_info[1].get(tk):
                                    src_rel = sib_info[1].get(tk)
                                    break
                        if not src_rel:
                            errors.append(f"{stage_id}/{iid}: material missing slot {tk} for {tgo!r} -> {dst_rel}")
                            continue
                        src_file = tmp_tex_dir / str(src_rel)
                        if not src_file.is_file():
                            src_file = tmp_tex_dir / "textures" / Path(str(src_rel)).name
                        if not src_file.is_file():
                            errors.append(f"{stage_id}/{iid}: resolved texture not found on disk: {src_rel}")
                            continue
                        if tk == "texture_path" and blend_l == "opaque" and "_alpha" in str(src_rel).lower():
                            with Image.open(src_file) as im:
                                op_im = force_opaque_rgba(im)
                                buf_p = tmp_tex_dir / f"op_{os.getpid()}.png"
                                op_im.save(buf_p, format="PNG", compress_level=1)
                                _atomic_write_bytes(dst_abs, buf_p.read_bytes(), skip_if_exists=not force)
                                buf_p.unlink(missing_ok=True)
                        else:
                            _atomic_write_bytes(dst_abs, src_file.read_bytes(), skip_if_exists=not force)
                        texs_written += 1

            # 3. Render 128x128 thumbnail
            if need_thumb and thumb_abs is not None and mesh_abs.is_file():
                mat_abs = dict(mat_spec)
                for tk in _TEX_KEYS:
                    tv = mat_abs.get(tk)
                    if tv and not Path(str(tv)).is_absolute():
                        mat_abs[tk] = str((skin_root / str(tv)).resolve())
                try:
                    thumb_img = render_arkm_to_image(mesh_abs, mat_abs, size=128, supersample=2)
                    if thumb_img is not None:
                        tmp_tb = skin_root / ".tmp_hydrate_tex" / f"tb_{os.getpid()}.png"
                        tmp_tb.parent.mkdir(parents=True, exist_ok=True)
                        thumb_img.save(tmp_tb, format="PNG", compress_level=1)
                        _atomic_write_bytes(thumb_abs, tmp_tb.read_bytes(), skip_if_exists=not force)
                        tmp_tb.unlink(missing_ok=True)
                        thumbs_written += 1
                except Exception as exc:
                    errors.append(f"{stage_id}/{iid}: thumb render failed: {exc}")
    finally:
        if tmp_tex_dir.exists():
            shutil.rmtree(tmp_tex_dir, ignore_errors=True)
        _W_STAGE_COUNTER += 1
        if _W_STAGE_COUNTER % 30 == 0:
            _si_mod._AB_ASSET_CACHE.clear()
            gc.collect()

    return stage_id, meshes_written, texs_written, thumbs_written, errors


def verify_hydrated_skins(skin_root: Path) -> list[str]:
    """Verify every single .arkm, PBR .png, and thumbnail referenced in skins_catalog.json."""
    errs: list[str] = []
    cat_path = skin_root / "skins_catalog.json"
    if not cat_path.is_file():
        return [f"Missing {cat_path}"]
    cat = json.loads(cat_path.read_text(encoding="utf-8"))
    items = list(cat.get("confirmed") or []) + list(cat.get("ambiguous") or [])
    checked: set[str] = set()

    def _chk_file(rel: str, magic: bytes, ctx: str) -> None:
        if rel in checked:
            return
        checked.add(rel)
        p = skin_root / rel
        if not p.is_file():
            errs.append(f"{ctx}: missing {rel}")
            return
        hdr = p.read_bytes()[: len(magic)]
        if hdr != magic:
            errs.append(f"{ctx}: bad header in {rel}")

    for it in items:
        iid = str(it.get("variant_id") or it.get("candidate_id") or "?")
        rule = it.get("rule") or {}
        mspec = rule.get("mesh") or rule.get("overlay_mesh") or {}
        mp = str(mspec.get("mesh_path") or "")
        if not mp:
            errs.append(f"{iid}: missing mesh_path")
        else:
            _chk_file(mp, _ARKM_MAGIC, iid)
        mat = mspec.get("material") or {}
        for tk in _TEX_KEYS:
            tv = mat.get(tk)
            if tv:
                _chk_file(str(tv), _PNG_MAGIC, f"{iid}.{tk}")
        tf = it.get("thumb_file")
        if tf:
            _chk_file(str(tf), _PNG_MAGIC, f"{iid}.thumb")
    return errs


def _load_extra_stage_level_map() -> dict[str, str]:
    """Read `stage_id -> level_stem` from extracted client_data tables when available."""
    mapping: dict[str, str] = {}
    for fname in (
        "stage_table.json",
        "roguelike_topic_table.json",
        "sandbox_perm_table.json",
        "activity_table.json",
        "climb_tower_table.json",
    ):
        p = resolve_client_data_file(fname)
        if not p or not p.is_file():
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue

        def _walk(obj: Any) -> None:
            if isinstance(obj, dict):
                sid = obj.get("stageId") or obj.get("StageId") or obj.get("id")
                lid = obj.get("levelId") or obj.get("LevelId")
                if isinstance(sid, str) and isinstance(lid, str) and "/" in lid:
                    stem = lid.strip().replace("\\", "/").rsplit("/", 1)[-1].lower()
                    mapping.setdefault(sid.strip().lower(), stem)
                for v in obj.values():
                    _walk(v)
            elif isinstance(obj, list):
                for v in obj:
                    _walk(v)

        _walk(doc)
    return mapping


def _resolve_stage_scene_ab(
    stage_id: str,
    *,
    ab_roots: tuple[Path, ...],
    ab_win_root: Path,
    sql_by_stem: dict[str, str],
    extra_level_map: dict[str, str],
    item_ids: list[str],
) -> Path | None:
    ab = find_stage_scene_ab(stage_id, ab_roots=ab_roots)
    if ab is not None and ab.is_file():
        return ab.resolve()

    sl = stage_id.lower()
    cand_stems: list[str] = []
    if sl in extra_level_map:
        cand_stems.append(extra_level_map[sl])

    # Extract embedded level token from variant/candidate id when present (e.g. `tile_hole__rogue5_sv-3-b_dlc1__hash`)
    for iid in item_ids:
        parts = iid.split("__")
        if len(parts) >= 3:
            tok = parts[-2].lower()
            if tok and tok != sl:
                cand_stems.append(tok if tok.startswith("level_") else f"level_{tok}")

    if sl.startswith("mem_"):
        cand_stems.append("level_memory_" + sl[4:])
    if sl.startswith("ro") and len(sl) > 3 and sl[2].isdigit() and sl[3] == "_":
        n = sl[2]
        rest = sl[4:]
        dash = rest.replace("_", "-")
        cand_stems.append(f"level_rogue{n}_{rest}")
        cand_stems.append(f"level_rogue{n}_{dash}")
        if rest.startswith("duel_"):
            cand_stems.append(f"level_rogue{n}_d-{rest[5:].replace('_', '-')}")
        if "_dlc" in rest:
            base, dlc = rest.rsplit("_dlc", 1)
            cand_stems.append(f"level_rogue{n}_{base.replace('_', '-')}_dlc{dlc}")
        parts = rest.split("_")
        if len(parts) >= 2:
            cand_stems.append(f"level_rogue{n}_{parts[0]}-" + "-".join(parts[1:]))
            if parts[0] in ("n", "e", "d", "t", "f") and len(parts) >= 3:
                cand_stems.append(f"level_rogue{n}_{parts[1]}-" + "-".join(parts[2:]))
                cand_stems.append(f"level_rogue{n}_{parts[0]}_{parts[1]}-" + "-".join(parts[2:]))

    seen: set[str] = set()
    uniq_stems: list[str] = []
    for st in cand_stems:
        st_l = st.lower().removesuffix(".ab")
        if st_l and st_l not in seen:
            seen.add(st_l)
            uniq_stems.append(st_l)

    for st in uniq_stems:
        sn = sql_by_stem.get(st.removeprefix("level_"))
        if sn and (ab_win_root / sn).is_file():
            return (ab_win_root / sn).resolve()
        for root in ab_roots:
            sidx = _get_scenes_filename_index(root)
            hit = sidx.get(f"{st}.ab")
            if hit is not None and hit.is_file():
                return hit.resolve()

    sn = sql_by_stem.get(sl)
    if sn and (ab_win_root / sn).is_file():
        return (ab_win_root / sn).resolve()
    return None


def hydrate_skins_from_catalog(
    *,
    theme_packs_root: Path | None = None,
    catalog_path: Path = DEFAULT_CATALOG_RECIPE,
    seed_decisions_path: Path = DEFAULT_SEED_DECISIONS,
    workers: int = DEFAULT_WORKERS,
    force: bool = False,
    verify: bool = False,
) -> dict[str, Any]:
    t0 = time.time()
    _ensure_lz4ak_decoder()

    cur_state = state_root()
    ab_win_root = default_client_ab_root("Windows")
    if not ab_win_root.is_dir():
        raise FileNotFoundError(
            f"Cannot locate Arknights StreamingAssets/AB/Windows at: {ab_win_root}. "
            "Pass --client <ArknightsDir> or configure ARKSTUDIO_CLIENT_DIR first."
        )
    if not catalog_path.is_file():
        raise FileNotFoundError(f"Missing skins catalog recipe: {catalog_path}")

    tp_root = (
        theme_packs_root.expanduser().resolve()
        if theme_packs_root is not None
        else (cur_state / "theme_packs").resolve()
    )
    func_dir = tp_root / "_common_functional"
    skin_root = func_dir / "skin_variants"
    skin_root.mkdir(parents=True, exist_ok=True)
    (skin_root / "assets").mkdir(parents=True, exist_ok=True)
    (skin_root / "thumbs").mkdir(parents=True, exist_ok=True)

    # 1. Load canonical skins_catalog.json recipe in memory — DO NOT write skins_catalog.json
    #    to skin_root until ALL 428 stages succeed with 0 errors and pass verification!
    raw_catalog_bytes = catalog_path.read_bytes()
    cat_dst = skin_root / "skins_catalog.json"
    if force and cat_dst.is_file():
        cat_dst.unlink(missing_ok=True)
    ud_dst = skin_root / "user_decisions.json"
    if seed_decisions_path.is_file() and not ud_dst.is_file():
        _atomic_write_bytes(ud_dst, seed_decisions_path.read_bytes(), skip_if_exists=True)

    cat = json.loads(raw_catalog_bytes.decode("utf-8"))
    all_items = list(cat.get("confirmed") or []) + list(cat.get("ambiguous") or [])

    # 2. Load SQL scene->theme map & build O(1) stage -> scene_ab map
    hist_ab_root = (cur_state / "historical_ab").resolve()
    ab_roots = tuple(
        dict.fromkeys(
            (
                ab_win_root,
                default_client_ab_root("Android"),
                hist_ab_root / "Windows",
                hist_ab_root / "Android",
                hist_ab_root,
                hist_ab_root / "_win64_cache",
            )
        )
    )
    sql_themes, sql_by_stem = _load_sql_scene_maps(cur_state)

    mesh_hints: dict[str, list[Any]] = {}
    if DEFAULT_MESH_HINTS.is_file():
        try:
            mesh_hints = json.loads(DEFAULT_MESH_HINTS.read_text(encoding="utf-8"))
        except Exception:
            mesh_hints = {}

    # Group items by source_stage_id
    by_stage: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in all_items:
        iid = str(it.get("variant_id") or it.get("candidate_id") or "")
        st = str(it.get("source_stage_id") or "").strip()
        go = str(it.get("source_go") or "").strip()
        if "+" in go:
            # Composite alchemy entries ("S_playground_ground03_86 + S_patch_high_12") -> overlay is last part
            go = go.split("+")[-1].strip()
        rule = it.get("rule") or {}
        mspec = rule.get("mesh") or rule.get("overlay_mesh") or {}
        mp_key = str(mspec.get("mesh_path") or "")
        by_stage[st].append(
            {
                "id": iid,
                "target_go": go,
                "mesh_spec": mspec,
                "mesh_hint": mesh_hints.get(mp_key),
                "thumb_file": str(it.get("thumb_file") or ""),
                "verified_cells": list(it.get("verified_cells") or []),
            }
        )

    # Resolve all 428 stage AB paths in the main process (O(1), <0.5s!)
    extra_level_map = _load_extra_stage_level_map()
    stage_tasks: list[tuple[str, str, str, list[dict[str, Any]]]] = []
    missing_stages: list[str] = []
    ab_win_resolved = ab_win_root.resolve()
    for st, items in sorted(by_stage.items()):
        ab = _resolve_stage_scene_ab(
            st,
            ab_roots=ab_roots,
            ab_win_root=ab_win_root,
            sql_by_stem=sql_by_stem,
            extra_level_map=extra_level_map,
            item_ids=[str(x["id"]) for x in items],
        )
        if ab is None or not ab.is_file():
            missing_stages.append(st)
            continue
        ab_res = ab.resolve()
        srel = ""
        try:
            if ab_res.is_relative_to(ab_win_resolved):
                srel = ab_res.relative_to(ab_win_resolved).as_posix().lower()
        except OSError:
            srel = ""
        if not srel:
            srel = sql_by_stem.get(st.lower(), "")
        stage_tasks.append((st, str(ab_res), srel, items))

    if missing_stages:
        raise FileNotFoundError(
            f"Missing {len(missing_stages)} stage scene .ab bundle(s) required by skins_catalog.json: "
            f"{', '.join(missing_stages[:10])} (run fetch_historical_ab.py first!)"
        )

    eff_workers = max(1, min(int(workers), len(stage_tasks)))
    print(
        f"[skins-hydrate] Hydrating {len(all_items)} skins across {len(stage_tasks)} stages "
        f"with {eff_workers} worker(s)...",
        flush=True,
    )

    client_dir_str = os.environ.get("ARKSTUDIO_CLIENT_DIR", "")
    tot_m = tot_t = tot_tb = 0
    all_errors: list[str] = []

    if eff_workers == 1:
        _init_hydrate_worker(
            client_dir_str,
            str(ab_win_root),
            str(hist_ab_root),
            str(skin_root),
            sql_themes,
            force,
        )
        for idx, task in enumerate(stage_tasks, 1):
            _st, mw, tw, tbw, errs = _hydrate_one_stage_worker(task)
            tot_m += mw
            tot_t += tw
            tot_tb += tbw
            all_errors.extend(errs)
            if idx % 60 == 0 or idx == len(stage_tasks):
                print(
                    f"  [skins-hydrate] {idx:3d}/{len(stage_tasks)} stages "
                    f"(meshes={tot_m}, textures={tot_t}, thumbs={tot_tb}, elapsed={time.time() - t0:.1f}s)",
                    flush=True,
                )
    else:
        with ProcessPoolExecutor(
            max_workers=eff_workers,
            initializer=_init_hydrate_worker,
            initargs=(
                client_dir_str,
                str(ab_win_root),
                str(hist_ab_root),
                str(skin_root),
                sql_themes,
                force,
            ),
        ) as pool:
            futs = [pool.submit(_hydrate_one_stage_worker, task) for task in stage_tasks]
            done_n = 0
            for fut in as_completed(futs):
                _st, mw, tw, tbw, errs = fut.result()
                done_n += 1
                tot_m += mw
                tot_t += tw
                tot_tb += tbw
                all_errors.extend(errs)
                if done_n % 60 == 0 or done_n == len(stage_tasks):
                    print(
                        f"  [skins-hydrate] {done_n:3d}/{len(stage_tasks)} stages "
                        f"(meshes={tot_m}, textures={tot_t}, thumbs={tot_tb}, elapsed={time.time() - t0:.1f}s)",
                        flush=True,
                    )

    # Clean up scratch dir
    shutil.rmtree(skin_root / ".tmp_hydrate_tex", ignore_errors=True)

    if all_errors:
        cat_dst.unlink(missing_ok=True)
        print(f"[ERROR] skins-hydrate encountered {len(all_errors)} error(s):", file=sys.stderr)
        for e in all_errors[:25]:
            print("  -", e, file=sys.stderr)
        raise RuntimeError(f"skins-hydrate failed with {len(all_errors)} error(s)")

    # Commit canonical skins_catalog.json atomically ONLY AFTER all stages succeeded with 0 errors
    _atomic_write_bytes(cat_dst, raw_catalog_bytes, skip_if_exists=False)

    if verify:
        verrs = verify_hydrated_skins(skin_root)
        if verrs:
            cat_dst.unlink(missing_ok=True)
            print(f"[ERROR] skins-hydrate verification failed ({len(verrs)} error(s)):", file=sys.stderr)
            for e in verrs[:25]:
                print("  -", e, file=sys.stderr)
            raise RuntimeError(f"skins-hydrate verification failed ({len(verrs)} error(s))")

    elapsed = time.time() - t0
    size_mb = sum(f.stat().st_size for f in skin_root.rglob("*") if f.is_file()) / (1024 * 1024)
    print(
        f"[skins-hydrate] DONE in {elapsed:.1f}s | confirmed={len(cat.get('confirmed') or [])}, "
        f"ambiguous={len(cat.get('ambiguous') or [])}, written(meshes={tot_m}, textures={tot_t}, thumbs={tot_tb}), "
        f"size={size_mb:.1f} MB",
        flush=True,
    )
    return {
        "elapsed_s": round(elapsed, 2),
        "confirmed": len(cat.get("confirmed") or []),
        "ambiguous": len(cat.get("ambiguous") or []),
        "meshes_written": tot_m,
        "textures_written": tot_t,
        "thumbs_written": tot_tb,
        "size_mb": round(size_mb, 1),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Fast recipe-based hydrator for _common_functional/skin_variants/.")
    ap.add_argument("--theme-packs-root", type=Path, default=None)
    ap.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG_RECIPE)
    ap.add_argument("--seed-decisions", type=Path, default=DEFAULT_SEED_DECISIONS)
    ap.add_argument("--client", default="")
    ap.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--verify", action="store_true")
    args = ap.parse_args(argv)

    if args.client:
        cp = Path(args.client).expanduser().resolve()
        if not cp.is_dir():
            print(f"[ERROR] Client directory does not exist: {cp}", file=sys.stderr)
            return 1
        os.environ["ARKSTUDIO_CLIENT_DIR"] = str(cp)

    try:
        hydrate_skins_from_catalog(
            theme_packs_root=args.theme_packs_root,
            catalog_path=args.catalog,
            seed_decisions_path=args.seed_decisions,
            workers=max(1, int(args.workers)),
            force=bool(args.force),
            verify=bool(args.verify),
        )
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
