"""Sequential, direct compiler transforming Editor Project JSON into ``CompiledProject``."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import copy
import json
from pathlib import Path
import re
import threading
from typing import Any

from map_editor._paths import (
    REPO_ROOT,
    ensure_sys_paths,
    resolve_repo_manifest_path,
)
from map_editor.catalogs import PreviewAssetService
from map_editor.io_utils import absolutize_material_paths
from map_editor.project.factory import compute_component_hints
from map_editor.project.models import (
    CompiledProject,
    compute_topology_hash,
    compute_visual_hash,
    normalize_scene_mode,
    normalize_scene_name,
)
from map_editor.project.normalizer import (
    build_enemy_overwritten_data,
    normalize_affixes,
    normalize_branches,
    normalize_custom_manifests,
    normalize_layer3_route,
    normalize_waves,
    parse_action_type_int,
    parse_checkpoint_type_int,
)
from map_editor.project.stage_importer import _resolve_official_scene_id

ensure_sys_paths()

from arkbattle.rune_packages import (  # noqa: E402
    OFFICIAL_RUNE_KEYS,
    canonicalize_rune_key,
    normalize_blackboard_list,
    normalize_rune_packages,
)
from custom_map_kit.builder import (  # noqa: E402
    DEFAULT_THEME_PACKS_ROOT,
    CustomMapBuilder,
    _resolve_canonical_theme_id,
    extract_custom_map_planner_deps,
)
from custom_map_kit.level_builder import (  # noqa: E402
    TILE_BLACKBOARD_DEFAULTS,
    CustomLevelBuilder,
)

_SURFACE_SVC_LOCK = threading.Lock()
_SURFACE_SVC_BY_ROOT: dict[Path, PreviewAssetService] = {}

_SURFACE_SLOT_SHADOWED_TILE_KEYS: dict[str, tuple[str, ...]] = {
    "lowland_road": ("tile_road",),
    "lowland_floor": ("tile_floor",),
    "highland_top": ("tile_wall",),
    "highland_forbidden": ("tile_forbidden",),
    "pit": ("tile_hole",),
}


def _get_asset_resolver(theme_packs_root: Path) -> PreviewAssetService:
    key = Path(theme_packs_root).resolve()
    with _SURFACE_SVC_LOCK:
        svc = _SURFACE_SVC_BY_ROOT.get(key)
        if svc is None:
            svc = PreviewAssetService(theme_packs_root=key)
            _SURFACE_SVC_BY_ROOT[key] = svc
        return svc


def _tile_has_custom_override(tile_rec: Mapping[str, Any]) -> bool:
    cs = tile_rec.get("custom_skin")
    if isinstance(cs, Mapping):
        if str(cs.get("kind") or "default").strip().lower() in ("hidden", "variant", "brush", "prop"):
            return True
    return bool(tile_rec.get("hide_default_overlay", False))


def compile_tiles(
    project: Mapping[str, Any],
    lvl: CustomLevelBuilder,
    *,
    width: int,
    height: int,
) -> None:
    """Populate grid tiles, effects, portal auto-linking, and imported level extras."""
    for t in project.get("tiles") or []:
        if not isinstance(t, Mapping):
            continue
        r, c = int(t.get("row", -1)), int(t.get("col", -1))
        if not (0 <= r < height and 0 <= c < width):
            continue
        tk = str(t.get("tile_key") or t.get("tileKey") or "tile_road").strip()
        ht = t.get("height_type", t.get("heightType"))
        bt = t.get("buildable_type", t.get("buildableType"))
        pm = t.get("passable_mask", t.get("passableMask"))
        psm = int(t.get("player_side_mask", t.get("playerSideMask", 0)) or 0)
        abm = int(t.get("advanced_buildable_mask", t.get("advancedBuildableMask", 0)) or 0)
        bb = t.get("blackboard")
        is_imported_stage = bool(project.get("source_stage_id"))
        if bb is None and not is_imported_stage and "blackboard" not in t and tk in TILE_BLACKBOARD_DEFAULTS:
            lvl.set_functional_tile(
                r,
                c,
                tk,
                height_type=int(ht) if ht is not None else None,
                buildable_type=int(bt) if bt is not None else None,
                passable_mask=int(pm) if pm is not None else None,
                player_side_mask=psm,
                advanced_buildable_mask=abm,
            )
        else:
            lvl.set_tile(
                r,
                c,
                tk,
                height_type=int(ht) if ht is not None else None,
                buildable_type=int(bt) if bt is not None else None,
                passable_mask=int(pm) if pm is not None else None,
                player_side_mask=psm,
                advanced_buildable_mask=abm,
                blackboard=bb,
            )
        if t.get("effects"):
            lvl.set_tile_effects(r, c, t["effects"])

    if not project.get("source_stage_id"):
        telins = lvl.find_tiles("tile_telin")
        telouts = lvl.find_tiles("tile_telout")
        if len(telins) == 1 and len(telouts) == 1:
            lvl.link_portal_pair(telins[0], telouts[0], wait_time=0.5)

    opts_pre = project.get("options") if isinstance(project.get("options"), Mapping) else {}
    extras = project.get("imported_level_extras")
    if isinstance(extras, Mapping):
        lvl.apply_imported_extras(
            extras,
            disable_runes=bool(opts_pre.get("disable_imported_runes", False)),
            disable_camera_plugin=bool(opts_pre.get("disable_imported_camera_plugin", False)),
        )


def compile_waves(
    project: Mapping[str, Any],
    lvl: CustomLevelBuilder,
    *,
    width: int,
    height: int,
    warnings: list[str],
) -> None:
    """Compile Layer 3 gameplay options, enemy overrides, routes, branches, and waves."""
    lopts = project.get("level_options")
    if isinstance(lopts, Mapping):
        try:
            lvl.set_options(
                initial_cost=int(lopts["initialCost"]) if lopts.get("initialCost") is not None else None,
                max_cost=int(lopts["maxCost"]) if lopts.get("maxCost") is not None else None,
                life_points=int(lopts["maxLifePoint"]) if lopts.get("maxLifePoint") is not None else None,
                character_limit=int(lopts["characterLimit"]) if lopts.get("characterLimit") is not None else None,
                move_multiplier=float(lopts["moveMultiplier"]) if lopts.get("moveMultiplier") is not None else None,
            )
            bgm_ev = lopts.get("bgmEvent", lopts.get("bgm_event"))
            if bgm_ev is not None and str(bgm_ev).strip():
                lvl.set_bgm_event(str(bgm_ev).strip())
        except (ValueError, KeyError) as exc:
            warnings.append(f"level_options: {exc}")

    raw_enemies = project.get("enemies")
    if isinstance(raw_enemies, list) and len(raw_enemies) > 0:
        lvl.clear_enemy_refs()
        for idx, en in enumerate(raw_enemies):
            if not isinstance(en, Mapping):
                continue
            eid = str(en.get("id") or "").strip()
            if not eid:
                continue
            try:
                od = build_enemy_overwritten_data(en)
                use_db = bool(en.get("use_db", en.get("useDb", True)))
                ov_key = en.get("overwritten_key", en.get("overwrittenKey"))
                lvl.add_enemy_ref(
                    eid,
                    level=int(en.get("level", 0) or 0),
                    overwritten_data=od,
                    use_db=use_db,
                    overwritten_key=str(ov_key) if ov_key else None,
                )
            except (ValueError, KeyError) as exc:
                warnings.append(f"enemies[{idx}][{eid}]: {exc}")

    raw_routes = project.get("routes")
    if isinstance(raw_routes, list) and len(raw_routes) > 0:
        lvl.set_routes(
            [
                normalize_layer3_route(rt, width, height) if isinstance(rt, Mapping) else None
                for rt in raw_routes
            ]
        )

    raw_extra_routes = project.get("extra_routes")
    if "extra_routes" in project and isinstance(raw_extra_routes, list):
        lvl.set_extra_routes(
            [
                normalize_layer3_route(rt, width, height) if isinstance(rt, Mapping) else None
                for rt in raw_extra_routes
            ]
        )

    raw_branches = project.get("branches")
    if "branches" in project and isinstance(raw_branches, Mapping):
        lvl.set_branches(normalize_branches(raw_branches))

    cur_routes = lvl.routes
    cur_extra_routes = lvl.extra_routes

    # Validate route & extra_route checkpoints against real 2.8.01 structural invariants.
    # Note: checkpoints[0] being WAIT_FOR_SECONDS(1) is standard across official Arknights stages
    # (Route.GetDistToFinal is only called by Co-op/Fear/RA2/ForceTrace subsystems, never normal pathing).
    for pool_name, pool in (("routes", cur_routes), ("extra_routes", cur_extra_routes)):
        for ridx, rt in enumerate(pool):
            if not isinstance(rt, Mapping):
                continue
            cps = [cp for cp in (rt.get("checkpoints") or []) if isinstance(cp, Mapping)]
            if not cps:
                continue
            cp_types = [parse_checkpoint_type_int(cp.get("type", 0)) for cp in cps]
            for ci, cpt in enumerate(cp_types):
                if cpt == 5 and 6 not in cp_types[ci + 1 :]:
                    warnings.append(
                        f"{pool_name}[{ridx}].checkpoints[{ci}]: "
                        "DISAPPEAR(5) has no later APPEAR_AT_POS(6) checkpoint on the same route"
                    )
                    break
            for ci, cpt in enumerate(cp_types):
                if cpt == 8:
                    prev_breaks = ci == 0 or cp_types[ci - 1] in (0, 11)
                    next_breaks = (ci + 1 >= len(cp_types)) or cp_types[ci + 1] in (0, 11)
                    if prev_breaks and next_breaks:
                        warnings.append(
                            f"{pool_name}[{ridx}].checkpoints[{ci}]: "
                            "single-node non-looping PATROL_MOVE(8) will exit without looping"
                        )

    # Branch SPAWN(0) / PREVIEW_CURSOR(1) actions always index extra_routes in 2.8.01 Scheduler._DealAction
    for bname, bspec in lvl.branches.items():
        for pi, ph in enumerate(bspec.get("phases") or []):
            for ai, act in enumerate(ph.get("actions") or []):
                atype = parse_action_type_int(act.get("actionType", 0))
                if atype not in (0, 1):
                    continue
                ridx = int(act.get("routeIndex", -1))
                if not (0 <= ridx < len(cur_extra_routes)) or cur_extra_routes[ridx] is None:
                    warnings.append(
                        f"branches[{bname}].phases[{pi}].actions[{ai}]: "
                        f"invalid routeIndex {ridx} (extra_routes={len(cur_extra_routes)})"
                    )

    raw_waves = project.get("waves")
    if isinstance(raw_waves, list) and len(raw_waves) > 0:
        lvl.set_waves(normalize_waves(raw_waves))


def compile_mechanics(
    project: Mapping[str, Any],
    lvl: CustomLevelBuilder,
    builder: CustomMapBuilder,
    *,
    width: int,
    height: int,
    theme_packs_root: Path,
    warnings: list[str],
) -> None:
    """Compile traps, token cards, stacked mechanics, explicit components, regions, visual layers, vars, and director."""
    for tr in project.get("traps") or []:
        if not isinstance(tr, Mapping):
            continue
        tid = str(tr.get("trap_id") or "").strip()
        if not tid:
            continue
        r, c = int(tr.get("row", 0)), int(tr.get("col", 0))
        if 0 <= r < height and 0 <= c < width:
            lvl.add_trap(
                tid,
                r,
                c,
                direction=tr.get("direction", "RIGHT"),
                hidden=bool(tr.get("hidden", False)),
                level=int(tr.get("level", 1) or 1),
                phase=int(tr.get("phase", 0) or 0),
                favor_point=int(tr.get("favor_point", 0) or 0),
                favor_battle_phase=(
                    int(tr["favor_battle_phase"])
                    if tr.get("favor_battle_phase") is not None
                    else None
                ),
                potential_rank=int(tr.get("potential_rank", 0) or 0),
                skill_index=int(tr.get("skill_index", 0) or 0),
                main_skill_lvl=int(tr.get("main_skill_lvl", 1) or 1),
                alias=tr.get("alias"),
                skin_id=tr.get("skin_id"),
                tmpl_id=tr.get("tmpl_id"),
                uni_equip_ids=tr.get("uni_equip_ids"),
                show_sp_illust=bool(tr.get("show_sp_illust", False)),
                master_infos=tr.get("master_infos"),
                extra_bb=tr.get("extra_bb"),
                override_talents=tr.get("override_talents"),
            )

    for tc in project.get("token_cards") or []:
        if isinstance(tc, str) and tc.strip():
            lvl.add_token_card(tc.strip(), initial_cnt=2)
        elif isinstance(tc, Mapping) and tc.get("trap_id"):
            lvl.add_token_card(
                str(tc["trap_id"]),
                initial_cnt=int(tc.get("initial_cnt", 2)),
                extra_bb=tc.get("extra_bb"),
            )

    for mech_id in project.get("stacked_mechanics") or []:
        mstr = str(mech_id or "").strip()
        if not mstr:
            continue
        try:
            builder.apply_theme_mechanics(mstr, lvl, mount_vision=False, theme_packs_root=theme_packs_root)
        except FileNotFoundError as exc:
            warnings.append(f"stacked_mechanics[{mstr}]: {exc}")

    if any(_resolve_canonical_theme_id(str(m)) == "act31side" for m in (project.get("stacked_mechanics") or [])):
        lvl.add_env_system(
            "env_010_act31side_pollute",
            blackboard={"init_pollut_value": f"{min(height - 2, 2)},{min(width - 2, 2)}:100"},
        )

    opts = project.get("options") if isinstance(project.get("options"), Mapping) else {}
    comps = project.get("components") if isinstance(project.get("components"), Mapping) else {}

    cam_in = comps.get("camera") if isinstance(comps.get("camera"), Mapping) else {}
    cam_type = str(cam_in.get("type") or "").strip().lower()
    if not cam_type:
        cam_type = "draggable" if opts.get("enable_large_map_camera") else "none"
    raw_sg = cam_in.get("start_grid", opts.get("camera_start_grid"))
    sg_tuple = None
    if (
        isinstance(raw_sg, Sequence)
        and not isinstance(raw_sg, (str, bytes))
        and len(raw_sg) == 2
        and raw_sg[0] not in (None, "")
        and raw_sg[1] not in (None, "")
    ):
        sg_tuple = (float(raw_sg[0]), float(raw_sg[1]))
    cam_vl = max(0, min(4, int(cam_in.get("view_level", opts.get("camera_view_level", 2)))))
    cam_off = cam_in.get("origin_offset", (0.0, 0.0, 0.0))
    cam_mt = float(cam_in.get("move_time", 2.5))
    cam_vm = str(cam_in.get("view_mode") or "auto").strip().lower()
    raw_cam_vp = cam_in.get("view_pos")
    cam_vp = (
        tuple(float(x) for x in raw_cam_vp)
        if (
            isinstance(raw_cam_vp, Sequence)
            and not isinstance(raw_cam_vp, (str, bytes))
            and len(raw_cam_vp) == 3
        )
        else None
    )
    raw_cam_fov = cam_in.get("fov")
    cam_fov = None if raw_cam_fov in (None, "") else float(raw_cam_fov)
    try:
        builder.mount_camera(
            cam_type,
            view_level=cam_vl,
            start_grid=sg_tuple,
            origin_offset=cam_off if isinstance(cam_off, Sequence) and len(cam_off) == 3 else (0.0, 0.0, 0.0),
            move_time=cam_mt,
            view_mode=cam_vm,
            view_pos=cam_vp,
            fov=cam_fov,
        )
        if cam_type == "draggable":
            lvl.mount_camera("draggable", view_level=cam_vl, start_grid=sg_tuple)
    except (ValueError, KeyError) as exc:
        warnings.append(f"components.camera: {exc}")

    vis_in = comps.get("vision") if isinstance(comps.get("vision"), Mapping) else {}
    raw_vis = vis_in.get("mode")
    if raw_vis is None and opts.get("dynamic_highlight_camera_mode") is not None:
        raw_vis = opts.get("dynamic_highlight_camera_mode")
    vis_mode = str(raw_vis or "none").strip().lower()
    try:
        builder.mount_vision(vis_mode)
    except (ValueError, KeyError) as exc:
        warnings.append(f"components.vision: {exc}")

    if isinstance(project.get("regions"), Mapping):
        for rname, rspec in project["regions"].items():
            if isinstance(rspec, Mapping):
                try:
                    builder.define_region(
                        str(rname),
                        rects=rspec.get("rects"),
                        tiles=rspec.get("tiles"),
                        tags=rspec.get("tags"),
                        exclude_rects=rspec.get("exclude_rects"),
                        exclude_tiles=rspec.get("exclude_tiles"),
                    )
                except (ValueError, KeyError) as exc:
                    warnings.append(f"regions[{rname}]: {exc}")

    if isinstance(project.get("visual_layers"), list):
        for idx, ly in enumerate(project["visual_layers"]):
            if isinstance(ly, Mapping) and ly.get("name"):
                try:
                    builder.add_visual_layer(
                        str(ly["name"]),
                        initial_visible=bool(ly.get("initial_visible", True)),
                        props=ly.get("props"),
                        tile_overrides=ly.get("tile_overrides"),
                    )
                except (ValueError, KeyError) as exc:
                    warnings.append(f"visual_layers[{idx}]: {exc}")

    if isinstance(project.get("vars"), Mapping):
        for vk, vv in project["vars"].items():
            try:
                builder.set_var(str(vk), vv)
            except (ValueError, KeyError) as exc:
                warnings.append(f"vars[{vk}]: {exc}")

    if isinstance(project.get("director"), list):
        for idx, rule in enumerate(project["director"]):
            if isinstance(rule, Mapping):
                try:
                    builder.add_director_rule(
                        str(rule.get("id") or f"rule_{idx}"),
                        on=rule.get("on") or {},
                        do=rule.get("do") or [],
                        conditions=rule.get("if"),
                        once=bool(rule.get("once", True)),
                    )
                except (ValueError, KeyError) as exc:
                    warnings.append(f"director[{idx}]: {exc}")

    if opts.get("void_policy"):
        builder.set_void_policy(str(opts["void_policy"]))
    if opts.get("use_theme_backdrop_ring") is False:
        builder.clear_backdrop_ring()
    if isinstance(opts.get("stage_void_tiles"), list) and opts["stage_void_tiles"]:
        vts = [
            (int(pt[0]), int(pt[1]))
            for pt in opts["stage_void_tiles"]
            if isinstance(pt, Sequence) and len(pt) == 2 and 0 <= int(pt[0]) < height and 0 <= int(pt[1]) < width
        ]
        if vts:
            builder.set_void_tiles(vts)
    if isinstance(opts.get("stage_hidden_cells"), list):
        for pt in opts["stage_hidden_cells"]:
            if isinstance(pt, Sequence) and len(pt) == 2:
                hr, hc = int(pt[0]), int(pt[1])
                if 0 <= hr < height and 0 <= hc < width:
                    builder.brush_cell(hr, hc, hide_base_cell=True, skip_outer_skirt=True)
    if opts.get("per_cell_ground_graphics") is True:
        builder.set_per_cell_ground_graphics(True)
    elif opts.get("per_cell_ground_graphics") is False and not builder.to_config().get("per_cell_ground_graphics"):
        builder.set_per_cell_ground_graphics(False)


def compile_terrain(
    project: Mapping[str, Any],
    lvl: CustomLevelBuilder,
    builder: CustomMapBuilder,
    *,
    width: int,
    height: int,
    theme_id: str,
    theme_packs_root: Path,
    mounted_set: set[str],
    warnings: list[str],
) -> None:
    """Compile functional fallbacks, per-cell tile skins, surfaces, brushes, props, waters, and lighting."""
    opts = project.get("options") if isinstance(project.get("options"), Mapping) else {}
    if bool(opts.get("enable_functional_fallbacks", True)):
        try:
            builder.enable_functional_tile_fallbacks(lvl, style_mode="auto")
        except (ValueError, KeyError, FileNotFoundError) as exc:
            warnings.append(f"enable_functional_tile_fallbacks: {exc}")

    preview_svc = _get_asset_resolver(theme_packs_root)

    # Per-cell universal functional tile skin overrides (`tile["custom_skin"]` & `hide_default_overlay`)
    cells_by_tk: dict[str, list[Mapping[str, Any]]] = {}
    tks_needing_split: set[str] = set()
    custom_skin_cells: list[tuple[int, int, str, dict[str, Any]]] = []
    for t in project.get("tiles") or []:
        if not isinstance(t, Mapping):
            continue
        r, c = int(t.get("row", -1)), int(t.get("col", -1))
        if not (0 <= r < height and 0 <= c < width):
            continue
        tk = str(t.get("tile_key") or t.get("tileKey") or "").strip()
        if not tk:
            continue
        cells_by_tk.setdefault(tk, []).append(t)

        cs = t.get("custom_skin")
        if isinstance(cs, Mapping) and str(cs.get("kind") or "default").strip().lower() in (
            "hidden",
            "variant",
            "brush",
            "prop",
        ):
            tks_needing_split.add(tk)
            custom_skin_cells.append((r, c, tk, dict(cs)))
        elif bool(t.get("hide_default_overlay", False)):
            tks_needing_split.add(tk)

    if tks_needing_split:
        stage_hidden_rc = {
            (int(pt[0]), int(pt[1]))
            for pt in (opts.get("stage_hidden_cells") or [])
            if isinstance(pt, Sequence) and len(pt) == 2
        }
        for tk in tks_needing_split:
            if not builder.has_tile_key_style(tk):
                continue
            tk_cells = cells_by_tk.get(tk, [])
            coords = [(int(ct["row"]), int(ct["col"])) for ct in tk_cells]
            has_stage_hidden = any(rc in stage_hidden_rc for rc in coords)
            skip_coords = [
                (int(ct["row"]), int(ct["col"]))
                for ct in tk_cells
                if _tile_has_custom_override(ct) or (int(ct["row"]), int(ct["col"])) in stage_hidden_rc
            ]
            builder.split_tile_key_style_to_cells(
                tk,
                coords,
                skip_cells=skip_coords,
                pop_entire_rule=has_stage_hidden,
            )

    prop_catalog_cache: dict[str, dict[str, dict[str, Any]]] = {}

    def _lookup_theme_prop(p_cid: str, p_asset_id: str) -> dict[str, Any] | None:
        idx = prop_catalog_cache.get(p_cid)
        if idx is None:
            idx = {}
            pp = theme_packs_root / p_cid / "catalogs" / "props.json"
            if pp.is_file():
                raw = json.loads(pp.read_text(encoding="utf-8"))
                arr = raw if isinstance(raw, list) else raw.get("props", [])
                for item in arr:
                    if isinstance(item, Mapping) and item.get("prop_id"):
                        idx[str(item["prop_id"])] = dict(item)
            prop_catalog_cache[p_cid] = idx
        return idx.get(p_asset_id)

    for sr, sc, stk, cs in custom_skin_cells:
        ckind = str(cs.get("kind") or "default").strip().lower()
        try:
            if ckind == "hidden":
                continue
            rot_deg = float(cs["rotation_deg"]) if cs.get("rotation_deg") is not None else 0.0
            user_z = float(cs["z_offset"]) if cs.get("z_offset") is not None else None
            user_hide_cell = bool(cs["hide_base_cell"]) if cs.get("hide_base_cell") is not None else None

            if ckind == "variant":
                vid = str(cs.get("variant_id") or "").strip()
                if not vid:
                    warnings.append(f"tile.custom_skin({sr},{sc})[{stk}]: missing variant_id")
                    continue
                vmeta = preview_svc.resolve_tile_skin_rule(vid)
                vrule = copy.deepcopy(vmeta["rule"])
                eff_rot = (
                    rot_deg
                    if cs.get("rotation_deg") is not None
                    else float(vrule.get("rotation_deg", 0.0) or 0.0)
                )
                if vrule.get("mesh") or vrule.get("mesh_variants"):
                    mspec = copy.deepcopy(vrule["mesh"] if vrule.get("mesh") else vrule["mesh_variants"][0])
                    if user_z is not None:
                        mspec["z_offset"] = user_z
                    eff_hide_cell = (
                        user_hide_cell
                        if user_hide_cell is not None
                        else bool(vrule.get("hide_base_cell", vmeta.get("hide_base_cell", False)))
                    )
                    builder.brush_cell(
                        sr,
                        sc,
                        mesh=mspec,
                        hide_base_surface=bool(vrule.get("hide_base_surface", False)) or eff_hide_cell,
                        hide_base_cell=eff_hide_cell,
                        skip_outer_skirt=bool(vrule.get("skip_outer_skirt", eff_hide_cell)),
                        rotation_deg=eff_rot,
                    )
                elif vrule.get("overlay_mesh") or vrule.get("overlay_mesh_variants"):
                    ospec = copy.deepcopy(
                        vrule["overlay_mesh"] if vrule.get("overlay_mesh") else vrule["overlay_mesh_variants"][0]
                    )
                    if user_z is not None:
                        ospec["z_offset"] = user_z
                    eff_hide_cell = (
                        user_hide_cell
                        if user_hide_cell is not None
                        else bool(vrule.get("hide_base_cell", vmeta.get("hide_base_cell", False)))
                    )
                    builder.brush_cell(
                        sr,
                        sc,
                        overlay_mesh=ospec,
                        hide_base_surface=eff_hide_cell,
                        hide_base_cell=eff_hide_cell,
                        skip_outer_skirt=True if eff_hide_cell else vrule.get("skip_outer_skirt"),
                        rotation_deg=eff_rot,
                    )
                elif vrule.get("surface") or vrule.get("decal"):
                    builder.brush_cell(
                        sr, sc, surface=vrule.get("surface"), decal=vrule.get("decal"), rotation_deg=eff_rot
                    )
                else:
                    warnings.append(
                        f"tile.custom_skin({sr},{sc})[{vid}]: skin rule has no mesh/overlay_mesh/surface/decal"
                    )

            elif ckind == "brush":
                b_cid = _resolve_canonical_theme_id(str(cs.get("theme_id") or cs.get("theme") or theme_id).strip())
                b_asset = str(cs.get("asset_id") or cs.get("brush_id") or "").strip()
                if not b_asset:
                    warnings.append(f"tile.custom_skin({sr},{sc})[{stk}]: missing brush asset_id")
                    continue
                if b_cid not in mounted_set and (theme_packs_root / b_cid).is_dir():
                    builder.mount_theme_pack(b_cid, theme_packs_root=theme_packs_root)
                    mounted_set.add(b_cid)
                eff_hide_cell = True if user_hide_cell is None else user_hide_cell
                builder.brush_cell(
                    sr,
                    sc,
                    brush_id=b_asset,
                    theme=b_cid,
                    rotation_deg=rot_deg,
                    z_offset=user_z,
                    hide_base_cell=eff_hide_cell,
                    skip_outer_skirt=(True if eff_hide_cell else None),
                )

            elif ckind == "prop":
                p_raw_theme = str(cs.get("theme_id") or cs.get("theme") or theme_id).strip()
                p_asset = str(cs.get("asset_id") or cs.get("prop_id") or "").strip()
                if not p_asset:
                    warnings.append(f"tile.custom_skin({sr},{sc})[{stk}]: missing prop asset_id")
                    continue
                if p_raw_theme == "_scanned_decor":
                    dmeta = preview_svc.resolve_scanned_decor_prop(p_asset)
                    eff_hide_cell = False if user_hide_cell is None else user_hide_cell
                    mspec = {
                        "mesh_path": dmeta["mesh_path"],
                        "material": dmeta["material"],
                        "xy_fit": 0.0,
                        "z_scale": 1.0,
                        "z_offset": user_z if user_z is not None else dmeta.get("default_z_offset", 0.0),
                        "fit_to_tile_height": False,
                        "cast_shadows": bool(dmeta.get("cast_shadows", True)),
                        "keep_base_plateau": False,
                    }
                else:
                    p_cid = _resolve_canonical_theme_id(p_raw_theme)
                    hit = _lookup_theme_prop(p_cid, p_asset)
                    if not hit or not hit.get("mesh_path"):
                        warnings.append(f"tile.custom_skin({sr},{sc})[{stk}]: prop {p_cid}/{p_asset} not found")
                        continue
                    p_pack_dir = (theme_packs_root / p_cid).resolve()
                    eff_hide_cell = False if user_hide_cell is None else user_hide_cell
                    mat_spec = absolutize_material_paths(hit.get("material"), p_pack_dir)
                    is_transparent = str(
                        (mat_spec.get("blend_mode") if isinstance(mat_spec, Mapping) else None)
                        or hit.get("blend_mode")
                        or ""
                    ).strip().lower() in ("transparent", "fade")
                    mspec = {
                        "mesh_path": str((p_pack_dir / str(hit["mesh_path"])).resolve()),
                        "material": mat_spec,
                        "xy_fit": 0.0,
                        "z_scale": 1.0,
                        "z_offset": user_z if user_z is not None else (0.0 if eff_hide_cell else -0.01),
                        "fit_to_tile_height": False,
                        "cast_shadows": not is_transparent,
                        "keep_base_plateau": False,
                    }
                if eff_hide_cell:
                    builder.brush_cell(
                        sr,
                        sc,
                        mesh=mspec,
                        hide_base_surface=True,
                        hide_base_cell=True,
                        skip_outer_skirt=True,
                        rotation_deg=rot_deg,
                    )
                else:
                    builder.brush_cell(
                        sr,
                        sc,
                        overlay_mesh=mspec,
                        hide_base_surface=False,
                        hide_base_cell=False,
                        rotation_deg=rot_deg,
                    )
        except (ValueError, KeyError, FileNotFoundError) as exc:
            warnings.append(f"tile.custom_skin({sr},{sc})[{ckind}]: {exc}")

    # Global surface overrides & per-cell tile surface overrides
    def _resolve_surface_ref(ref: Mapping[str, Any]) -> dict[str, Any]:
        if ref.get("texture_path") and not ref.get("theme_id"):
            return copy.deepcopy(dict(ref))
        return preview_svc.resolve_surface_spec(str(ref.get("theme_id") or theme_id), str(ref.get("slot") or ""))

    raw_surf_ov = project.get("surface_overrides")
    if isinstance(raw_surf_ov, Mapping):
        for slot_key, ref in raw_surf_ov.items():
            if not isinstance(ref, Mapping):
                continue
            try:
                spec = _resolve_surface_ref(ref)
                slot_s = str(slot_key)
                builder.set_surface(slot_s, spec)
                for shadowed_tk in _SURFACE_SLOT_SHADOWED_TILE_KEYS.get(slot_s, ()):
                    builder.clear_tile_key_base_geometry(shadowed_tk)
            except (ValueError, KeyError, FileNotFoundError) as exc:
                warnings.append(f"surface_overrides[{slot_key}]: {exc}")

    raw_tile_surf = project.get("tile_surface_overrides")
    tile_surf_entries: list[tuple[int, int, Mapping[str, Any]]] = []
    if isinstance(raw_tile_surf, Mapping):
        for rc_key, ref in raw_tile_surf.items():
            if not isinstance(ref, Mapping):
                continue
            parts = str(rc_key).replace(",", "_").split("_")
            if len(parts) == 2 and parts[0].lstrip("-").isdigit() and parts[1].lstrip("-").isdigit():
                tile_surf_entries.append((int(parts[0]), int(parts[1]), ref))
    elif isinstance(raw_tile_surf, list):
        for item in raw_tile_surf:
            if isinstance(item, Mapping) and item.get("row") is not None and item.get("col") is not None:
                tile_surf_entries.append((int(item["row"]), int(item["col"]), item))

    for r, c, ref in tile_surf_entries:
        if not (0 <= r < height and 0 <= c < width):
            continue
        try:
            spec = _resolve_surface_ref(ref)
            builder.merge_cell_override(r, c, {"surface": spec}, overwrite=True)
        except (ValueError, KeyError, FileNotFoundError) as exc:
            warnings.append(f"tile_surface_overrides({r},{c}): {exc}")

    # Per-cell 3D brushes
    for br in project.get("brushes") or []:
        if not isinstance(br, Mapping):
            continue
        r, c = int(br.get("row", -1)), int(br.get("col", -1))
        if not (0 <= r < height and 0 <= c < width):
            continue
        stage_mesh = br.get("stage_mesh")
        if isinstance(stage_mesh, Mapping) and stage_mesh.get("mesh_path"):
            try:
                mesh_copy = copy.deepcopy(dict(stage_mesh))
                if br.get("z_offset") is not None:
                    mesh_copy["z_offset"] = float(br["z_offset"])
                builder.brush_cell(
                    r,
                    c,
                    mesh=mesh_copy,
                    hide_base_cell=bool(br.get("hide_base_cell", True)),
                    skip_outer_skirt=bool(br.get("skip_outer_skirt", True)),
                    rotation_deg=float(br.get("rotation_deg", 0.0) or 0.0),
                )
            except (ValueError, KeyError, FileNotFoundError) as exc:
                warnings.append(f"brushes({r},{c})[stage_mesh]: {exc}")
            continue

        bid = str(br.get("brush_id") or "").strip()
        if not bid:
            continue
        b_theme = str(br.get("theme") or "").strip() or None
        if b_theme:
            bt_cid = _resolve_canonical_theme_id(b_theme)
            if bt_cid not in mounted_set and (theme_packs_root / bt_cid).is_dir():
                builder.mount_theme_pack(bt_cid, theme_packs_root=theme_packs_root)
                mounted_set.add(bt_cid)
            b_theme = bt_cid
        try:
            builder.brush_cell(
                r,
                c,
                brush_id=bid,
                theme=b_theme,
                rotation_deg=float(br.get("rotation_deg", 0.0)),
                z_offset=float(br["z_offset"]) if br.get("z_offset") is not None else None,
            )
        except (ValueError, KeyError, FileNotFoundError) as exc:
            warnings.append(f"brushes({r},{c})[{bid}]: {exc}")

    # 3D props (Theme Pack props, unpacked stage scene props, & scanned decor props)
    for idx, pr in enumerate(project.get("props") or []):
        if not isinstance(pr, Mapping):
            continue
        r, c = int(pr.get("row", 0)), int(pr.get("col", 0))
        layer_name = str(pr.get("layer") or "").strip() or None
        stage_mpath = str(pr.get("stage_mesh_path") or "").strip()
        if stage_mpath:
            try:
                use_wp = bool(pr.get("use_world_pos", True))
                raw_entry: dict[str, Any] = {
                    "name": str(pr.get("name") or pr.get("prop_id") or f"stage_prop_{idx}"),
                    "mesh_path": stage_mpath,
                    "align": str(pr.get("align") or "raw_origin"),
                    "use_world_pos": use_wp,
                    "offset": [float(x) for x in (pr.get("offset") or [0.0, 0.0, 0.0])[:3]],
                    "rotation_deg": [float(x) for x in (pr.get("rotation_deg") or [0.0, 0.0, 0.0])[:3]],
                    "scale": [float(x) for x in (pr.get("scale") or [1.0, 1.0, 1.0])[:3]],
                    "cast_shadows": bool(pr.get("cast_shadows", True)),
                    "receive_shadows": bool(pr.get("receive_shadows", True)),
                }
                if not use_wp:
                    raw_entry["row"] = r
                    raw_entry["col"] = c
                if isinstance(pr.get("stage_material"), Mapping):
                    raw_entry["material"] = copy.deepcopy(dict(pr["stage_material"]))
                builder.add_raw_prop(raw_entry, layer_name=layer_name)
            except (ValueError, KeyError, FileNotFoundError) as exc:
                warnings.append(f"props[{idx}][stage_prop]: {exc}")
            continue

        pid = str(pr.get("prop_id") or "").strip()
        if not pid:
            continue
        p_theme = str(pr.get("theme") or "").strip() or None
        if p_theme == "_scanned_decor":
            try:
                dmeta = preview_svc.resolve_scanned_decor_prop(pid)
                raw_entry = {
                    "name": str(pr.get("name") or f"{pid}_{idx}"),
                    "mesh_path": dmeta["mesh_path"],
                    "material": dmeta["material"],
                    "row": r,
                    "col": c,
                    "use_world_pos": False,
                    "align": str(pr.get("align") or "base_on_surface"),
                    "offset": [float(x) for x in (pr.get("offset") or [0.0, 0.0, 0.0])[:3]],
                    "rotation_deg": [float(x) for x in (pr.get("rotation_deg") or [0.0, 0.0, 0.0])[:3]],
                    "scale": [float(x) for x in (pr.get("scale") or [1.0, 1.0, 1.0])[:3]],
                    "fit_xy": float(pr.get("fit_xy", 0.0) or 0.0),
                    "cast_shadows": bool(pr.get("cast_shadows", dmeta.get("cast_shadows", True))),
                    "receive_shadows": bool(pr.get("receive_shadows", True)),
                }
                builder.add_raw_prop(raw_entry, layer_name=layer_name)
            except (ValueError, KeyError, FileNotFoundError) as exc:
                warnings.append(f"props[{idx}][_scanned_decor/{pid}]: {exc}")
            continue

        if p_theme:
            pt_cid = _resolve_canonical_theme_id(p_theme)
            if pt_cid not in mounted_set and (theme_packs_root / pt_cid).is_dir():
                builder.mount_theme_pack(pt_cid, theme_packs_root=theme_packs_root)
                mounted_set.add(pt_cid)
            p_theme = pt_cid
        try:
            if layer_name:
                builder.add_prop_to_layer(
                    layer_name,
                    pid,
                    r,
                    c,
                    theme=p_theme,
                    align=pr.get("align"),
                    offset=pr.get("offset", (0.0, 0.0, 0.0)),
                    rotation_deg=pr.get("rotation_deg", (0.0, 0.0, 0.0)),
                    scale=pr.get("scale", (1.0, 1.0, 1.0)),
                    fit_xy=float(pr.get("fit_xy", 0.0)),
                    name=pr.get("name") or f"{pid}_{idx}",
                )
            else:
                builder.place_prop(
                    pid,
                    r,
                    c,
                    theme=p_theme,
                    align=pr.get("align"),
                    offset=pr.get("offset", (0.0, 0.0, 0.0)),
                    rotation_deg=pr.get("rotation_deg", (0.0, 0.0, 0.0)),
                    scale=pr.get("scale", (1.0, 1.0, 1.0)),
                    fit_xy=float(pr.get("fit_xy", 0.0)),
                    name=pr.get("name") or f"{pid}_{idx}",
                )
        except (ValueError, KeyError, FileNotFoundError) as exc:
            warnings.append(f"props[{idx}][{pid}]: {exc}")

    # Waters
    for idx, wt in enumerate(project.get("waters") or []):
        if not isinstance(wt, Mapping):
            continue
        try:
            builder.add_water_region(
                float(wt.get("r0", 0)),
                float(wt.get("c0", 0)),
                float(wt.get("r1", 0)),
                float(wt.get("c1", 0)),
                water=wt.get("water") or None,
                preset=wt.get("preset") or None,
                theme=wt.get("theme") or None,
                shallow_color=wt.get("shallow_color"),
                deep_color=wt.get("deep_color"),
                foam_color=wt.get("foam_color"),
                bump_scale=float(wt["bump_scale"]) if wt.get("bump_scale") is not None else None,
                flow_strength=float(wt["flow_strength"]) if wt.get("flow_strength") is not None else None,
                caustics=float(wt["caustics"]) if wt.get("caustics") is not None else None,
                surface_z=float(wt.get("surface_z", 0.14)),
                basin_depth=float(wt.get("basin_depth", 0.55)),
                name=wt.get("name") or f"editor_water_{idx}",
            )
        except (ValueError, KeyError, FileNotFoundError) as exc:
            warnings.append(f"waters[{idx}]: {exc}")

    # Lighting
    l_in = project.get("lighting") if isinstance(project.get("lighting"), Mapping) else {}
    if l_in.get("mood"):
        try:
            builder.apply_mood_preset(str(l_in["mood"]), keep_local_lights=False)
        except (ValueError, KeyError) as exc:
            warnings.append(f"lighting.mood[{l_in['mood']}]: {exc}")

    if l_in.get("shadow_profile"):
        try:
            builder.apply_shadow_profile(str(l_in["shadow_profile"]))
        except (ValueError, KeyError) as exc:
            warnings.append(f"lighting.shadow_profile[{l_in['shadow_profile']}]: {exc}")

    cur_lg = builder.to_config().get("lighting") or {}
    cur_sun = cur_lg.get("sun") or {
        "euler_deg": [24.0, -28.0, 0.0],
        "color": [1.0, 0.97, 0.93],
        "intensity": 1.05,
        "cast_shadows": True,
        "shadow_strength": 0.45,
    }
    cur_amb = cur_lg.get("ambient") or {
        "sky": [0.7, 0.77, 0.89],
        "equator": [0.56, 0.62, 0.72],
        "ground": [0.38, 0.42, 0.50],
    }

    if l_in.get("exposure") is not None:
        builder.set_exposure(float(l_in["exposure"]))
    if any(l_in.get(k) is not None for k in ("sun_euler", "sun_color", "sun_intensity", "shadow_strength")):
        builder.set_sun(
            l_in.get("sun_euler") if l_in.get("sun_euler") is not None else cur_sun.get("euler_deg", [24.0, -28.0, 0.0]),
            l_in.get("sun_color") if l_in.get("sun_color") is not None else cur_sun.get("color", [1.0, 0.97, 0.93]),
            intensity=float(l_in["sun_intensity"]) if l_in.get("sun_intensity") is not None else float(cur_sun.get("intensity", 1.05)),
            cast_shadows=bool(l_in.get("cast_shadows", cur_sun.get("cast_shadows", True))),
            shadow_strength=float(l_in["shadow_strength"]) if l_in.get("shadow_strength") is not None else float(cur_sun.get("shadow_strength", 0.45)),
        )
    if l_in.get("cast_from_backdrop") is not None:
        builder.set_shadows(cast_from_backdrop=bool(l_in["cast_from_backdrop"]))
    if any(l_in.get(k) is not None for k in ("ambient_sky", "ambient_equator", "ambient_ground")):
        builder.set_ambient(
            l_in.get("ambient_sky") if l_in.get("ambient_sky") is not None else cur_amb.get("sky", [0.7, 0.77, 0.89]),
            equator=l_in.get("ambient_equator") if l_in.get("ambient_equator") is not None else cur_amb.get("equator"),
            ground=l_in.get("ambient_ground") if l_in.get("ambient_ground") is not None else cur_amb.get("ground"),
        )
    if any(l_in.get(k) is not None for k in ("area_scale", "point_scale", "dir_scale", "spec_scale", "tonemap_knee")):
        builder.set_lighting_scales(
            area_scale=float(l_in["area_scale"]) if l_in.get("area_scale") is not None else None,
            point_scale=float(l_in["point_scale"]) if l_in.get("point_scale") is not None else None,
            dir_scale=float(l_in["dir_scale"]) if l_in.get("dir_scale") is not None else None,
            spec_scale=float(l_in["spec_scale"]) if l_in.get("spec_scale") is not None else None,
            tonemap_knee=float(l_in["tonemap_knee"]) if l_in.get("tonemap_knee") is not None else None,
        )
    if l_in.get("backdrop_color") is not None:
        builder.set_backdrop_color(l_in["backdrop_color"])

    # Local lights
    builder.clear_lights()
    for idx, lt in enumerate(project.get("lights") or []):
        if not isinstance(lt, Mapping):
            continue
        kind = str(lt.get("kind") or "point").strip().lower()
        color = lt.get("color") or [1.0, 0.85, 0.6]
        intensity = float(lt.get("intensity", 1.8))
        rng = float(lt.get("range", 6.5))
        lh = float(lt.get("height", 2.2))
        row, col = float(lt.get("row", 0)), float(lt.get("col", 0))
        lname = str(lt.get("name") or f"editor_light_{idx}")
        try:
            if kind in ("area_panel", "area"):
                builder.add_overhead_panel(
                    row,
                    col,
                    float(lt.get("r1", row)),
                    float(lt.get("c1", col)),
                    color=color,
                    intensity=intensity,
                    range_=rng,
                    height=lh,
                    pad=float(lt.get("pad", 0.0)),
                    name=lname,
                )
            elif kind == "spot":
                target = lt.get("target_tile")
                builder.add_lamp_at_tile(
                    row,
                    col,
                    color=color,
                    intensity=intensity,
                    range_=rng,
                    height=lh,
                    kind="spot",
                    target_tile=target if (isinstance(target, Sequence) and len(target) == 2) else None,
                    spot_angle=float(lt.get("spot_angle", 55.0)),
                    name=lname,
                )
            else:
                builder.add_lamp_at_tile(
                    row,
                    col,
                    color=color,
                    intensity=intensity,
                    range_=rng,
                    height=lh,
                    kind="point",
                    name=lname,
                )
        except (ValueError, KeyError) as exc:
            warnings.append(f"lights[{idx}]: {exc}")


_FORBID_COORD_RE = re.compile(r"\(\s*(-?\d+)\s*,\s*(-?\d+)\s*\)")


def _normalize_compile_difficulty(difficulty: str) -> str:
    d = str(difficulty or "NORMAL").strip().upper()
    if d in ("CHALLENGE", "HARD"):
        return "FOUR_STAR"
    return d or "NORMAL"


def compile_runes(
    project: Mapping[str, Any],
    *,
    width: int = 12,
    height: int = 8,
    difficulty: str = "NORMAL",
    selected_affix_ids: Sequence[str] | None = None,
    warnings: list[str],
    errors: list[str] | None = None,
    check_files: bool = True,
) -> tuple[list[str], list[dict[str, Any]], int, float]:
    """Validate explicit ``custom_manifests``, compile ``project.affixes`` + legacy ``rune_packages``."""
    errs = errors if errors is not None else []
    manifest_paths = normalize_custom_manifests(project.get("custom_manifests"))
    if check_files:
        for mi, raw_mp in enumerate(manifest_paths):
            try:
                resolved_mp = resolve_repo_manifest_path(raw_mp, repo_root=REPO_ROOT)
                parsed_mp = json.loads(resolved_mp.read_text(encoding="utf-8"))
                if not isinstance(parsed_mp, Mapping):
                    warnings.append(f"custom_manifests[{mi}]: manifest root must be JSON object ({raw_mp})")
            except (FileNotFoundError, PermissionError, ValueError) as exc:
                warnings.append(f"custom_manifests[{mi}]: {exc}")

    diff_norm = _normalize_compile_difficulty(difficulty)
    selected_set: set[str] | None = (
        {str(x) for x in selected_affix_ids} if selected_affix_ids is not None else None
    )

    project_enemy_ids: set[str] = {
        str(e.get("id") or "").strip()
        for e in (project.get("enemies") or ())
        if isinstance(e, Mapping) and str(e.get("id") or "").strip()
    }

    affixes = normalize_affixes(project.get("affixes"))
    active_affixes: list[dict[str, Any]] = []
    active_optional_by_mutex: dict[str, list[str]] = {}
    essential_groups: set[str] = set()
    essential_ungrouped: list[dict[str, Any]] = []

    for affix in affixes:
        aid = affix["id"]
        scope = affix["scope"]
        enabled = bool(affix["enabled"])
        mg = affix.get("mutex_group")
        is_essential = bool(affix.get("essential", False))

        # Validate rune keys & parameter constraints on every affix loudly
        for ri, rune in enumerate(affix.get("runes") or ()):
            rkey = str(rune.get("key") or "").strip().lower()
            if rkey not in OFFICIAL_RUNE_KEYS:
                errs.append(f"affixes[{aid}].runes[{ri}]: 未知的官方词条键 {rune.get('key')!r}")
                continue

            bb_raw = rune.get("blackboard") or {}
            try:
                bb_rows = normalize_blackboard_list(bb_raw)
            except ValueError as exc:
                errs.append(f"affixes[{aid}].runes[{ri}]: 黑板参数无效: {exc}")
                continue
            bb_str = {
                row["key"].casefold(): row["valueStr"]
                for row in bb_rows
                if isinstance(row.get("valueStr"), str)
            }

            if rkey == "global_forbid_location":
                loc_str = bb_str.get("location") or ""
                pairs = [(int(m.group(1)), int(m.group(2))) for m in _FORBID_COORD_RE.finditer(loc_str)]
                if not pairs:
                    warnings.append(f"affixes[{aid}].runes[{ri}]: global_forbid_location 缺少有效的 (row,col) 坐标")
                for rr, cc in pairs:
                    if not (0 <= rr < height and 0 <= cc < width):
                        warnings.append(
                            f"affixes[{aid}].runes[{ri}]: global_forbid_location 坐标 ({rr},{cc}) "
                            f"超出地图范围 (0..{height - 1}, 0..{width - 1})"
                        )
            elif rkey == "level_enemy_replace" and project_enemy_ids:
                src_enemy = (bb_str.get("key") or "").strip()
                if src_enemy and src_enemy not in project_enemy_ids:
                    warnings.append(
                        f"affixes[{aid}].runes[{ri}]: level_enemy_replace 来源敌人 {src_enemy!r} "
                        f"不在当前关卡 enemies 列表中"
                    )

        if scope == "optional" and is_essential:
            if mg:
                essential_groups.add(mg)
            else:
                essential_ungrouped.append(affix)

        is_active = False
        if scope == "always":
            is_active = enabled
        elif scope == "challenge":
            is_active = enabled and diff_norm == "FOUR_STAR"
        elif scope == "optional":
            if selected_set is not None:
                is_active = aid in selected_set
            else:
                is_active = enabled

        if is_active:
            active_affixes.append(affix)
            if scope == "optional" and mg:
                active_optional_by_mutex.setdefault(mg, []).append(aid)

    for mg, ids in active_optional_by_mutex.items():
        if len(ids) > 1:
            errs.append(f"互斥词条组 {mg!r} 不能同时启用多个可选词条: {', '.join(ids)}")

    if selected_set is not None:
        for mg in sorted(essential_groups):
            if not active_optional_by_mutex.get(mg):
                errs.append(f"必选互斥词条组 {mg!r} 尚未选择任何词条")
        for ess_aff in essential_ungrouped:
            if ess_aff["id"] not in selected_set:
                errs.append(f"必选词条 {ess_aff['id']!r} 尚未选择")

    raw_compiled_packages: list[dict[str, Any]] = []
    for affix in active_affixes:
        runes_payload = []
        for rune in affix.get("runes") or ():
            rkey = str(rune.get("key") or "").strip().lower()
            if rkey not in OFFICIAL_RUNE_KEYS:
                continue
            r_obj: dict[str, Any] = {
                "key": rkey,
                "blackboard": rune.get("blackboard") or {},
            }
            if rune.get("selector"):
                r_obj["selector"] = rune["selector"]
            runes_payload.append(r_obj)
        raw_compiled_packages.append(
            {
                "id": affix["id"],
                "points": float(affix.get("score") or 0.0),
                "mutexGroupKey": affix.get("mutex_group"),
                "description": affix.get("description") or affix.get("name") or None,
                "runes": runes_payload,
            }
        )

    raw_legacy_pkgs = project.get("rune_packages")
    if isinstance(raw_legacy_pkgs, list):
        for p_idx, rp in enumerate(raw_legacy_pkgs):
            if not isinstance(rp, Mapping):
                errs.append(f"rune_packages[{p_idx}]: 必须为 JSON 对象")
                continue
            for r_idx, r in enumerate(rp.get("runes") or ()):
                if isinstance(r, Mapping):
                    rk = str(r.get("key") or "").strip().lower()
                    if rk not in OFFICIAL_RUNE_KEYS:
                        errs.append(f"rune_packages[{p_idx}].runes[{r_idx}]: 未知的官方词条键 {r.get('key')!r}")
            raw_compiled_packages.append(copy.deepcopy(dict(rp)))

    try:
        rune_packages = normalize_rune_packages(raw_compiled_packages)
    except ValueError as exc:
        errs.append(f"rune_packages 规范化失败: {exc}")
        rune_packages = []

    active_affix_count = len(active_affixes)
    total_score = round(sum(float(a.get("score") or 0.0) for a in active_affixes), 4)
    return manifest_paths, rune_packages, active_affix_count, total_score


def _extract_hidden_group_rune_keys(runes: Sequence[Mapping[str, Any]] | None) -> set[str]:
    out: set[str] = set()
    for rune in runes or ():
        if not isinstance(rune, Mapping):
            continue
        rkey = canonicalize_rune_key(str(rune.get("key") or ""))
        if rkey not in ("level_hidden_group_enable", "level_hidden_group_disable"):
            continue
        bb_raw = rune.get("blackboard")
        try:
            bb_rows = normalize_blackboard_list(bb_raw) if bb_raw is not None else []
        except ValueError:
            bb_rows = []
        for row in bb_rows:
            if row["key"].casefold() == "key" and isinstance(row.get("valueStr"), str):
                hg = row["valueStr"].strip()
                if hg:
                    out.add(hg)
    return out


def _validate_hidden_group_references(
    project: Mapping[str, Any],
    lvl_doc: Mapping[str, Any],
    warnings: list[str],
) -> None:
    """Emit gentle non-blocking warnings when wave/branch hiddenGroups and affix runes are mismatched."""
    action_groups: set[str] = set()
    imported_action_groups: set[str] = set()

    def _scan_actions(actions: Sequence[Any] | None, target: set[str]) -> None:
        for act in actions or ():
            if not isinstance(act, Mapping):
                continue
            hg = act.get("hiddenGroup")
            if isinstance(hg, str) and hg.strip():
                target.add(hg.strip())

    def _scan_waves_and_branches(src: Mapping[str, Any], target: set[str]) -> None:
        for wave in src.get("waves") or ():
            if isinstance(wave, Mapping):
                for frag in wave.get("fragments") or ():
                    if isinstance(frag, Mapping):
                        _scan_actions(frag.get("actions"), target)
        branches = src.get("branches")
        if isinstance(branches, Mapping):
            for bspec in branches.values():
                if isinstance(bspec, Mapping):
                    for ph in bspec.get("phases") or ():
                        if isinstance(ph, Mapping):
                            _scan_actions(ph.get("actions"), target)

    _scan_waves_and_branches(lvl_doc, action_groups)
    extras = project.get("imported_level_extras")
    if isinstance(extras, Mapping):
        _scan_waves_and_branches(extras, imported_action_groups)

    affix_groups: set[str] = set()
    for affix in normalize_affixes(project.get("affixes")):
        affix_groups |= _extract_hidden_group_rune_keys(affix.get("runes"))

    other_rune_groups: set[str] = _extract_hidden_group_rune_keys(lvl_doc.get("runes"))
    for rp in project.get("rune_packages") or ():
        if isinstance(rp, Mapping):
            other_rune_groups |= _extract_hidden_group_rune_keys(rp.get("runes"))

    all_rune_groups = affix_groups | other_rune_groups
    # Official stages intentionally archive/disable legacy waves via unreferenced hiddenGroups
    # (e.g. 'before' in level_recalrune_01-01); only warn on user-authored missing hiddenGroups.
    for hg in sorted(action_groups - all_rune_groups - imported_action_groups):
        warnings.append(
            f"hiddenGroup {hg!r}: 波次或分支动作引用了该隐藏组，但未在词条(affixes)中找到对应的 "
            "level_hidden_group_enable / level_hidden_group_disable 符文"
        )
    for hg in sorted(affix_groups - action_groups):
        warnings.append(
            f"hiddenGroup {hg!r}: 词条(affixes)中配置了该隐藏组的启用/禁用符文，但未被任何波次或分支动作引用"
        )


def compile_project(
    project: Mapping[str, Any],
    *,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
    check_files: bool = True,
    difficulty: str = "NORMAL",
    selected_affix_ids: Sequence[str] | None = None,
) -> CompiledProject:
    """Compile a structured Web Map Editor Project JSON into a single ``CompiledProject`` SSOT."""
    width = max(1, int(project.get("width", 12)))
    height = max(1, int(project.get("height", 8)))
    raw_theme = str(project.get("theme_id") or "act16side").strip()
    theme_id = _resolve_canonical_theme_id(raw_theme)

    proj_name = str(project.get("name") or "untitled").strip() or "untitled"
    lvl = CustomLevelBuilder(
        width,
        height,
        default_tile="tile_forbidden",
        level_id=f"Custom/{proj_name}",
    )

    opts = project.get("options") if isinstance(project.get("options"), Mapping) else {}
    extras = (
        project.get("imported_level_extras")
        if isinstance(project.get("imported_level_extras"), Mapping)
        else {}
    )
    explicit_theme_override = bool(opts.get("explicit_theme_override", False))
    raw_scene = project.get("scene_name")
    if not raw_scene and not explicit_theme_override:
        raw_scene = opts.get("native_scene_name") or opts.get("stage_scene_id")
        if not raw_scene and project.get("source_stage_id") and extras.get("level_id"):
            raw_scene = _resolve_official_scene_id(str(extras["level_id"]))
    scene_name = normalize_scene_name(raw_scene)

    scene_mode = normalize_scene_mode(
        project.get("scene_mode"),
        scene_name=scene_name,
        explicit_theme_override=explicit_theme_override,
        force_custom_map=bool(opts.get("force_custom_map", False)),
    )
    use_native_scene = bool(scene_mode == "native" and scene_name)

    has_theme_pack = (theme_packs_root / theme_id).is_dir()
    if not has_theme_pack and not use_native_scene:
        raise FileNotFoundError(f"Unknown theme_id={raw_theme!r} (resolved={theme_id!r})")
    if has_theme_pack:
        builder = CustomMapBuilder.from_theme_pack(
            theme_id,
            mode="standalone",
            theme_packs_root=theme_packs_root,
            map_size=(width, height),
        )
    else:
        builder = CustomMapBuilder()
        builder._map_size = (width, height)

    mounted_set: set[str] = {theme_id}
    for mt in project.get("mounted_themes") or []:
        mstr = str(mt or "").strip()
        if mstr:
            try:
                mcid = _resolve_canonical_theme_id(mstr)
                if mcid not in mounted_set:
                    builder.mount_theme_pack(mcid, theme_packs_root=theme_packs_root)
                    mounted_set.add(mcid)
            except FileNotFoundError:
                pass

    warnings: list[str] = []
    errors: list[str] = []
    compile_tiles(project, lvl, width=width, height=height)
    compile_mechanics(
        project,
        lvl,
        builder,
        width=width,
        height=height,
        theme_packs_root=theme_packs_root,
        warnings=warnings,
    )
    compile_waves(project, lvl, width=width, height=height, warnings=warnings)
    if has_theme_pack or not use_native_scene:
        compile_terrain(
            project,
            lvl,
            builder,
            width=width,
            height=height,
            theme_id=theme_id,
            theme_packs_root=theme_packs_root,
            mounted_set=mounted_set,
            warnings=warnings,
        )
    manifest_paths, rune_packages, active_affix_count, total_score = compile_runes(
        project,
        width=width,
        height=height,
        difficulty=difficulty,
        selected_affix_ids=selected_affix_ids,
        warnings=warnings,
        errors=errors,
        check_files=check_files,
    )

    try:
        lvl_doc = lvl.to_level_dict(ensure_playable=True)
    except ValueError as exc:
        warnings.append(f"level_routes: {exc}")
        lvl_doc = lvl.to_level_dict(ensure_playable=False)

    _validate_hidden_group_references(project, lvl_doc, warnings)

    # Forward explicit project/options Zero-Shell theme overrides onto builder (allowing explicit
    # "" on camera_effect to suppress a theme pack's default camera VFX).
    for fk in (
        "highland_height",
        "emission_color",
        "highland_emission_color",
        "camera_effect",
        "map_effects",
        "camera_background_color",
    ):
        if fk in project and project[fk] is not None:
            builder._cfg[fk] = copy.deepcopy(project[fk])
        elif fk in opts and opts[fk] is not None:
            builder._cfg[fk] = copy.deepcopy(opts[fk])

    cfg = builder.to_config()
    if scene_name:
        cfg["scene_name"] = scene_name
    if use_native_scene:
        cfg["enabled"] = False

    map_warnings = [] if use_native_scene else builder.validate(check_files=check_files)
    lvl_warnings = lvl.validate()
    all_warnings = warnings + map_warnings + lvl_warnings
    extra_deps = {} if use_native_scene else extract_custom_map_planner_deps(cfg)

    return CompiledProject(
        builder=builder,
        level_builder=lvl,
        level_doc=lvl_doc,
        map_config=cfg,
        manifest_paths=manifest_paths,
        rune_packages=rune_packages,
        extra_deps=extra_deps,
        topology_hash=compute_topology_hash(
            lvl_doc,
            extra_deps,
            manifest_paths,
            rune_packages,
            scene_name=scene_name,
            use_native_scene=use_native_scene,
        ),
        visual_hash=compute_visual_hash(cfg),
        warnings=all_warnings,
        errors=errors,
        active_affix_count=active_affix_count,
        total_score=total_score,
        scene_name=scene_name,
        use_native_scene=use_native_scene,
    )


def validate_project(
    project: Mapping[str, Any],
    *,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
    difficulty: str = "NORMAL",
    selected_affix_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Fast (<5 ms) in-memory project validation returning hashes, warnings, errors, affix stats, and hints."""
    try:
        compiled = compile_project(
            project,
            theme_packs_root=theme_packs_root,
            check_files=False,
            difficulty=difficulty,
            selected_affix_ids=selected_affix_ids,
        )
    except (FileNotFoundError, ValueError, KeyError) as exc:
        return {
            "ok": False,
            "warnings": [],
            "errors": [str(exc)],
            "topology_hash": "",
            "visual_hash": "",
            "active_affix_count": 0,
            "total_score": 0.0,
            "scene_name": "",
            "use_native_scene": False,
            "hints": compute_component_hints(project),
        }
    return {
        "ok": len(compiled.errors) == 0,
        "warnings": compiled.warnings,
        "errors": compiled.errors,
        "topology_hash": compiled.topology_hash,
        "visual_hash": compiled.visual_hash,
        "active_affix_count": compiled.active_affix_count,
        "total_score": compiled.total_score,
        "scene_name": compiled.scene_name,
        "use_native_scene": compiled.use_native_scene,
        "hints": compute_component_hints(project),
    }
