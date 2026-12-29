"""Project factory, curated starter templates, theme lighting extraction, and component hints."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import copy
from pathlib import Path
from typing import Any

from map_editor._paths import ensure_sys_paths
from map_editor.project.normalizer import DEFAULT_LIGHTING_STATE, normalize_project

ensure_sys_paths()

from custom_map_kit.builder import (  # noqa: E402
    DEFAULT_THEME_PACKS_ROOT,
    CustomMapBuilder,
    _resolve_canonical_theme_id,
    get_theme_mechanics,
    normalize_camera_component,
    normalize_vision_component,
)
from custom_map_kit.level_builder import (  # noqa: E402
    TILE_BLACKBOARD_DEFAULTS,
    TILE_DEFAULTS,
    CustomLevelBuilder,
)

_VISION_HINT_THEME_MAP: dict[str, str] = {
    "act13side": "night",
    "act45side": "night",
    "act31side": "pollute",
    "sandbox_1": "fog",
}
_VISION_HINT_TILE_PREFIX_MAP: tuple[tuple[str, str], ...] = (("tile_pollution_", "pollute"),)
_VISION_MODE_CN: dict[str, str] = {
    "night": "夜战视野",
    "pollute": "污染遮罩",
    "fog": "战争迷雾",
    "sight": "视野监测",
    "night+pollute": "夜战与污染",
}


def extract_editor_lighting_from_theme(
    theme_id: str,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> dict[str, Any]:
    """Read initial editor lighting sliders cleanly from a Theme Pack's standalone config."""
    out = copy.deepcopy(DEFAULT_LIGHTING_STATE)
    try:
        b = CustomMapBuilder.from_theme_pack(theme_id, theme_packs_root=theme_packs_root)
        cfg = b.to_config()
    except FileNotFoundError:
        return out

    lg = cfg.get("lighting") or {}
    amb = lg.get("ambient") or {}
    sun = lg.get("sun") or {}
    sh = lg.get("shadows") or {}

    if lg.get("exposure") is not None:
        out["exposure"] = round(float(lg["exposure"]), 3)
    if isinstance(sun.get("euler_deg"), Sequence) and len(sun["euler_deg"]) == 3:
        out["sun_euler"] = [round(float(x), 2) for x in sun["euler_deg"]]
    if isinstance(sun.get("color"), Sequence) and len(sun["color"]) == 3:
        out["sun_color"] = [round(float(x), 3) for x in sun["color"]]
    if sun.get("intensity") is not None:
        out["sun_intensity"] = round(float(sun["intensity"]), 3)
    if sun.get("shadow_strength") is not None:
        out["shadow_strength"] = round(float(sun["shadow_strength"]), 3)
    if "cast_from_backdrop" in sh:
        out["cast_from_backdrop"] = bool(sh["cast_from_backdrop"])
    if isinstance(amb.get("sky"), Sequence) and len(amb["sky"]) == 3:
        out["ambient_sky"] = [round(float(x), 3) for x in amb["sky"]]
    if isinstance(amb.get("equator"), Sequence) and len(amb["equator"]) == 3:
        out["ambient_equator"] = [round(float(x), 3) for x in amb["equator"]]
    if isinstance(amb.get("ground"), Sequence) and len(amb["ground"]) == 3:
        out["ambient_ground"] = [round(float(x), 3) for x in amb["ground"]]
    if lg.get("area_scale") is not None:
        out["area_scale"] = round(float(lg["area_scale"]), 3)
    if lg.get("point_scale") is not None:
        out["point_scale"] = round(float(lg["point_scale"]), 3)
    bg = cfg.get("fallback_bg_color")
    if isinstance(bg, Sequence) and len(bg) == 3:
        out["backdrop_color"] = [round(float(x), 3) for x in bg]
    return out


def tiles_from_level_builder(lvl: CustomLevelBuilder) -> list[dict[str, Any]]:
    tiles: list[dict[str, Any]] = []
    for r in range(lvl.height):
        for c in range(lvl.width):
            t = lvl.get_tile(r, c)
            rec: dict[str, Any] = {
                "row": r,
                "col": c,
                "tile_key": str(t["tileKey"]),
                "height_type": int(t["heightType"]),
                "buildable_type": int(t["buildableType"]),
                "passable_mask": int(t["passableMask"]),
            }
            if int(t.get("playerSideMask") or 0) != 0:
                rec["player_side_mask"] = int(t["playerSideMask"])
            if int(t.get("advancedBuildableMask") or 0) != 0:
                rec["advanced_buildable_mask"] = int(t["advancedBuildableMask"])
            if t.get("blackboard"):
                rec["blackboard"] = copy.deepcopy(t["blackboard"])
            elif str(t["tileKey"]) in TILE_BLACKBOARD_DEFAULTS:
                # Preserve explicit empty blackboard on dormant official dynamic tiles
                # (e.g. clean tile_toxicroad on 浸血焦土) so compile_tiles never injects defaults.
                rec["blackboard"] = []
            if t.get("effects"):
                rec["effects"] = copy.deepcopy(t["effects"])
            tiles.append(rec)
    return tiles


def compute_component_hints(project: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Compute non-binding UI hints suggesting optional manual component mounts."""
    hints: list[dict[str, Any]] = []
    w = int(project.get("width", 12) or 12)
    h = int(project.get("height", 8) or 8)
    comps = project.get("components") if isinstance(project.get("components"), Mapping) else {}
    cam = comps.get("camera") if isinstance(comps.get("camera"), Mapping) else {}
    vis = comps.get("vision") if isinstance(comps.get("vision"), Mapping) else {}
    cam_type = str(cam.get("type") or "none").strip().lower()
    vis_mode = str(vis.get("mode") or "none").strip().lower()

    if (w > 16 or h > 12) and cam_type == "none":
        hints.append(
            {
                "id": "hint:large_map_camera",
                "kind": "camera",
                "message": f"提示：当前地图较大（{w}×{h}），如需自由拖动视角，可手动挂载「自由拖拽相机」",
                "action_label": "手动挂载",
                "patch": {"components": {"camera": {"type": "draggable", "view_level": 2}}},
            }
        )

    if vis_mode == "none":
        needed: set[str] = set()
        for mech in project.get("stacked_mechanics") or []:
            cid = _resolve_canonical_theme_id(str(mech or ""))
            if cid in _VISION_HINT_THEME_MAP:
                needed.add(_VISION_HINT_THEME_MAP[cid])
        extras = project.get("imported_level_extras")
        if isinstance(extras, Mapping):
            for tg in extras.get("map_tags") or []:
                if str(tg or "").strip().lower() == "night":
                    needed.add("night")
        for t in project.get("tiles") or []:
            if not isinstance(t, Mapping):
                continue
            tk = str(t.get("tile_key") or t.get("tileKey") or "").strip().lower()
            for pref, vmode in _VISION_HINT_TILE_PREFIX_MAP:
                if tk.startswith(pref):
                    needed.add(vmode)
        suggested: str | None = None
        if "night" in needed and "pollute" in needed:
            suggested = "night+pollute"
        elif "fog" in needed:
            suggested = "fog"
        elif "night" in needed:
            suggested = "night"
        elif "pollute" in needed:
            suggested = "pollute"
        if suggested is not None:
            label = _VISION_MODE_CN.get(suggested, suggested)
            hints.append(
                {
                    "id": f"hint:vision_{suggested}",
                    "kind": "vision",
                    "suggested_mode": suggested,
                    "message": f"提示：当前地图包含对应环境机制，如需开启视野/遮罩渲染，可手动挂载「{label}」",
                    "action_label": "手动挂载",
                    "patch": {"components": {"vision": {"mode": suggested}}},
                }
            )
    return hints


def new_project(
    *,
    width: int = 12,
    height: int = 8,
    theme_id: str = "act16side",
    include_mechanics: bool = False,
    name: str = "untitled",
    camera_type: str = "none",
    camera_view_level: int = 2,
    camera_start_grid: Sequence[int | float] | None = None,
    camera_origin_offset: Sequence[float] = (0.0, 0.0, 0.0),
    camera_move_time: float = 2.5,
    vision_mode: str = "none",
    components: Mapping[str, Any] | None = None,
    enable_large_map_camera: bool | None = None,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> dict[str, Any]:
    """Create a fresh normalized Web Map Editor project JSON (zero implicit component mounting)."""
    w = max(4, min(64, int(width)))
    h = max(4, min(48, int(height)))

    eff_cam_type = str(camera_type or "none").strip().lower()
    if eff_cam_type == "none" and enable_large_map_camera is True:
        eff_cam_type = "draggable"
    eff_vis_mode = str(vision_mode or "none").strip().lower()
    eff_vl = max(0, min(4, int(camera_view_level)))
    eff_sg: list[int] | None = None
    if (
        isinstance(camera_start_grid, Sequence)
        and not isinstance(camera_start_grid, (str, bytes))
        and len(camera_start_grid) == 2
        and camera_start_grid[0] not in (None, "")
        and camera_start_grid[1] not in (None, "")
    ):
        eff_sg = [
            max(0, min(h - 1, int(round(float(camera_start_grid[0]))))),
            max(0, min(w - 1, int(round(float(camera_start_grid[1]))))),
        ]
    eff_off = (
        list(camera_origin_offset)
        if isinstance(camera_origin_offset, Sequence) and len(camera_origin_offset) == 3
        else [0.0, 0.0, 0.0]
    )
    eff_mt = max(0.0, float(camera_move_time))
    eff_vm = "auto"
    eff_vp: list[float] | None = None
    eff_fov: float | None = None

    if isinstance(components, Mapping):
        raw_cam = components.get("camera")
        if isinstance(raw_cam, Mapping):
            eff_cam_type = str(raw_cam.get("type") or eff_cam_type).strip().lower()
            if raw_cam.get("view_level") is not None:
                eff_vl = max(0, min(4, int(raw_cam["view_level"])))
            if (
                isinstance(raw_cam.get("start_grid"), Sequence)
                and len(raw_cam["start_grid"]) == 2
                and raw_cam["start_grid"][0] not in (None, "")
                and raw_cam["start_grid"][1] not in (None, "")
            ):
                eff_sg = [
                    max(0, min(h - 1, int(round(float(raw_cam["start_grid"][0]))))),
                    max(0, min(w - 1, int(round(float(raw_cam["start_grid"][1]))))),
                ]
            if isinstance(raw_cam.get("origin_offset"), Sequence) and len(raw_cam["origin_offset"]) == 3:
                eff_off = [float(x) for x in raw_cam["origin_offset"]]
            if raw_cam.get("move_time") is not None:
                eff_mt = max(0.0, float(raw_cam["move_time"]))
            if raw_cam.get("view_mode") is not None:
                eff_vm = str(raw_cam["view_mode"]).strip().lower() or "auto"
            if (
                isinstance(raw_cam.get("view_pos"), Sequence)
                and not isinstance(raw_cam.get("view_pos"), (str, bytes))
                and len(raw_cam["view_pos"]) == 3
            ):
                eff_vp = [float(x) for x in raw_cam["view_pos"]]
            if raw_cam.get("fov") not in (None, ""):
                eff_fov = float(raw_cam["fov"])
        raw_vis = components.get("vision")
        if isinstance(raw_vis, Mapping) and raw_vis.get("mode") is not None:
            eff_vis_mode = str(raw_vis["mode"]).strip().lower()

    cam_spec = normalize_camera_component(
        eff_cam_type,
        view_level=eff_vl,
        start_grid=eff_sg,
        origin_offset=eff_off,
        move_time=eff_mt,
        view_mode=eff_vm,
        view_pos=eff_vp,
        fov=eff_fov,
    )
    vis_spec = normalize_vision_component(eff_vis_mode)

    cid = _resolve_canonical_theme_id(str(theme_id or "act16side"))
    if not (theme_packs_root / cid).is_dir():
        cid = "act16side"

    lvl = CustomLevelBuilder(w, h, default_tile="tile_forbidden")
    r_mid = h // 2
    r_lo = max(1, r_mid - 1)
    r_hi = min(h - 2, r_mid + 1)
    if h >= 6:
        lvl.fill_rect(1, 1, h - 2, w - 2, "tile_wall")
        lvl.fill_rect(r_lo, 1, r_hi, w - 2, "tile_road")
        if w >= 10 and (r_hi - r_lo) >= 2:
            lvl.fill_rect(r_mid, w // 2 - 1, r_mid, w // 2, "tile_wall")
    else:
        lvl.fill_rect(1, 1, h - 2, w - 2, "tile_road")

    lvl.set_tile(r_mid, 1, "tile_end")
    lvl.set_tile(r_mid, w - 2, "tile_start")

    stacked_mechanics: list[str] = []
    per_cell_ground = False
    if include_mechanics:
        try:
            mp = get_theme_mechanics(cid, theme_packs_root=theme_packs_root)
            stacked_mechanics = [cid]
            per_cell_ground = bool(mp.get("requires_per_cell_ground_graphics", False))
        except FileNotFoundError:
            pass

    return normalize_project(
        {
            "name": str(name or "untitled"),
            "theme_id": cid,
            "stacked_mechanics": stacked_mechanics,
            "width": w,
            "height": h,
            "components": {"camera": cam_spec, "vision": vis_spec},
            "tiles": tiles_from_level_builder(lvl),
            "lighting": extract_editor_lighting_from_theme(cid, theme_packs_root=theme_packs_root),
            "level_options": {
                "initialCost": 10,
                "maxCost": 99,
                "maxLifePoint": 3,
                "characterLimit": 8,
                "moveMultiplier": 0.5,
            },
            "options": {
                "per_cell_ground_graphics": per_cell_ground,
                "void_policy": "auto_outer_forbidden",
                "enable_functional_fallbacks": True,
            },
        }
    )


def get_starter_templates(theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT) -> list[dict[str, Any]]:
    """Return curated ready-to-edit starter project templates."""

    def _set(tmap: dict[tuple[int, int], dict[str, Any]], r: int, c: int, tk: str) -> None:
        defs = TILE_DEFAULTS.get(tk, {"heightType": 0, "buildableType": 1, "passableMask": 3})
        rec: dict[str, Any] = {
            "row": r,
            "col": c,
            "tile_key": tk,
            "height_type": defs["heightType"],
            "buildable_type": defs["buildableType"],
            "passable_mask": defs["passableMask"],
        }
        if tk in TILE_BLACKBOARD_DEFAULTS:
            rec["blackboard"] = copy.deepcopy(TILE_BLACKBOARD_DEFAULTS[tk])
        tmap[(r, c)] = rec

    t_sky = new_project(width=12, height=8, theme_id="act16side", name="skybridge", theme_packs_root=theme_packs_root)
    tile_map = {(t["row"], t["col"]): t for t in t_sky["tiles"]}
    _set(tile_map, 4, 3, "tile_healing")
    _set(tile_map, 5, 4, "tile_defup")
    _set(tile_map, 3, 5, "tile_woodrd")
    _set(tile_map, 3, 6, "tile_woodrd")
    _set(tile_map, 2, 5, "tile_hole")
    _set(tile_map, 2, 6, "tile_hole")
    _set(tile_map, 5, 7, "tile_telin")
    _set(tile_map, 2, 7, "tile_telout")
    _set(tile_map, 4, 8, "tile_grass")
    t_sky["tiles"] = list(tile_map.values())
    t_sky["traps"] = [{"trap_id": "trap_001_crate", "row": 4, "col": 9, "direction": "LEFT"}]
    t_sky["lights"] = [
        {"kind": "point", "row": 4, "col": 4, "color": [1.0, 0.84, 0.58], "intensity": 2.0, "range": 6.5, "height": 2.2}
    ]

    t_water = new_project(width=12, height=8, theme_id="act40side", name="waterfront", theme_packs_root=theme_packs_root)
    wmap = {(t["row"], t["col"]): t for t in t_water["tiles"]}
    for rr in (1, 2, 5, 6):
        for cc in range(4, 8):
            _set(wmap, rr, cc, "tile_deepwater")
    for rr in (3, 4):
        for cc in range(4, 8):
            _set(wmap, rr, cc, "tile_road")
    t_water["tiles"] = list(wmap.values())
    t_water["waters"] = [
        {
            "r0": 1,
            "c0": 4,
            "r1": 6,
            "c1": 7,
            "water": "act40side:MT_Courtyard_water",
            "surface_z": 0.14,
            "basin_depth": 0.55,
        }
    ]
    t_water["lights"] = [
        {"kind": "point", "row": 5, "col": 3, "color": [1.0, 0.78, 0.45], "intensity": 2.2, "range": 7.0, "height": 2.3},
        {"kind": "point", "row": 2, "col": 8, "color": [0.45, 0.82, 1.0], "intensity": 2.0, "range": 7.0, "height": 2.3},
    ]

    t_buoy = new_project(width=12, height=8, theme_id="act16side", name="buoyancy_600m", theme_packs_root=theme_packs_root)
    t_buoy["stacked_mechanics"] = ["act47side"]
    t_buoy["options"]["per_cell_ground_graphics"] = True
    bmap = {(t["row"], t["col"]): t for t in t_buoy["tiles"]}
    for rr in range(3, 6):
        for cc in range(4, 8):
            _set(bmap, rr, cc, "tile_balloon")
    t_buoy["tiles"] = list(bmap.values())

    t_poll = new_project(
        width=12,
        height=8,
        theme_id="act31side",
        include_mechanics=True,
        vision_mode="pollute",
        name="cropland_pollute",
        theme_packs_root=theme_packs_root,
    )
    t_poll["waters"] = [
        {
            "r0": 1,
            "c0": 1,
            "r1": 4,
            "c1": 10,
            "water": "act31side:MT_Cropland_water",
            "surface_z": -0.025,
            "basin_depth": 0.0,
        }
    ]
    t_poll["traps"] = [{"trap_id": "trap_140_dhsb", "row": 5, "col": 3, "direction": "DOWN"}]

    return [
        {"id": "template:skybridge", "name": "拉特兰天桥（经典地形机制）", "theme_id": "act16side", "project": t_sky},
        {"id": "template:waterfront", "name": "叙拉古水岸（官方水面景观）", "theme_id": "act40side", "project": t_water},
        {"id": "template:buoyancy_600m", "name": "高空浮岛（浮空重力机制）", "theme_id": "act16side", "project": t_buoy},
        {"id": "template:cropland_pollute", "name": "怀黍离水田（污染水域机制）", "theme_id": "act31side", "project": t_poll},
    ]
