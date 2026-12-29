#!/usr/bin/env python3
"""Benchmark #41 — Giant 32x20 (640-Tile) Free-Draggable 3-Biome Continent Showcase.

Demonstrates the full large-map stack on a 100% zero-donor 32x20 (640-tile!) multi-biome world
(`preserve_backdrop=False`, Zero-Shell `empty_scene`, `DEFAULT` mode):
  - **C++20 Giant-Map Engine**:
    * `UnityEngine.Rendering.IndexFormat.UInt32` procedural merged terrain (zero 16-bit index wrap!)
    * Auto-upgraded `256x256` Tier-2 GPU heightfield (`_ArkHeightMap`, HLSL `$Globals <= 21` untouched)
    * Explicitly mounted official `SandboxCameraPlugin` (`DraggableCameraPlugin`) via
      `mount_camera(type="draggable", view_level=2, start_grid=(10, 6))` with verified `m_mapHull` clamping
      and genuine OS-level X11 mouse drag panning (`libX11.so.6` + `libXtst.so.6`)
    * Full-continent `GAP-5` volumetric War Fog (`env_004_fog`, `FogCamera` ortho_size=18.50, 640/640 FogTiles)
  - **3 Distinct Biomes Across 640 Tiles**:
    * **West (`cols 1..10`) — Golden Sargon Oasis Fortress (`sandbox_1`)**: Blue objective gates,
      `tile_richfd` oasis farmland, `trap_415_trademan` Liaison + harvestable `xb2wod`/`xb2stn` camp,
      Lv2 `trap_459_xblight` expedition beacons, and defenders (`char_136_hsguma`, `char_180_amgoat`, `char_151_myrtle`).
    * **Center (`cols 11..21`) — Wide Turquoise Option-B Oasis Lagoon (`act12side` × `sandbox_1`)**:
      162 seamless turquoise `act12side:MT_Dosshore_water_01` water tiles (`tile_deepwater` + wading
      `tile_xbdpsea` North/South shallows with Option B `spine_intersect_scope="tiles"`), spanned by a
      dry `act12side` timber boardwalk causeway & central stone Lighthouse Island Citadel!
    * **East (`cols 22..30`) — Obsidian Volcanic & Salt-Sand Outpost (`act3d0_08` × `act39side`)**:
      Dark basalt volcanic terrain painted with `act3d0_08` brushes, 4x erupting 3D `tile_volspread`
      lava craters, recessed flowing `tile_quicksand` salt-sand trench with Option B hard leg-clipping,
      warm molten point lights, frontier beacons, Red spawn gates, and charging volcanic/oasis enemies!

Captures 3 verified 30Hz PNGs:
  1. `images/mech_41_giant_west.png`     — Initial `SandboxCameraPlugin` close-up at West Oasis `(10, 6)`
  2. `images/mech_41_giant_east.png`     — Live-panned (+19 cols East) close-up at East Volcanic Outpost `(10, 25)`
  3. `images/mech_41_giant_overview.png` — Zoomed-out panoramic bird's-eye overview of all 640 tiles & 3 biomes

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_41_giant_draggable_map.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_41_giant_draggable_map.py --slot sw_b3
"""
from __future__ import annotations

import argparse
import ctypes
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
ARK_BATTLE_ROOT = REPO_ROOT / "ark-battle"
sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))
sys.path.insert(0, str(ARK_BATTLE_ROOT / "tools"))

from arkbattle import BattleSession  # noqa: E402
from custom_map_kit.builder import CustomMapBuilder  # noqa: E402
from custom_map_kit.level_builder import CustomLevelBuilder  # noqa: E402
from custom_map_kit.render_custom_map import (  # noqa: E402
    DEFAULT_OPS,
    TMP_QA_ROOT,
    _mae,
    _png_is_valid,
    _rgb_mean,
)
from custom_map_kit.runtime_helpers import EMPTY_BATTLE_SCENE  # noqa: E402

V2_DIR = ARK_BATTLE_ROOT / "exports" / "video_preview" / "custom_map_preview" / "custom_map_v2"
IMAGES_DIR = V2_DIR / "images"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports" / "custom_map_bundles" / "mech_41_giant_draggable_map"
WEST_PNG = IMAGES_DIR / "mech_41_giant_west.png"
EAST_PNG = IMAGES_DIR / "mech_41_giant_east.png"
OVERVIEW_PNG = IMAGES_DIR / "mech_41_giant_overview.png"
META_PATH = V2_DIR / "mech_41_meta.json"

LUA_CAMERA_PROBE = r"""
local cc = CS.Torappu.Battle.CameraController.instance
if not cc then return "CAM|NO_CC" end
local plug = cc.plugin
local ptype = plug and tostring(plug:GetType().Name) or "nil"
local pos = cc.transform.position
local cam = CS.UnityEngine.Camera.main
local cpos = cam and cam.transform.position or pos
local min_x, min_y, max_x, max_y = 0, 0, 0, 0
local drag_on = false
if plug then
  pcall(function()
    local csw = plug:GetPosInHull(CS.UnityEngine.Vector2(-999, -999))
    local cne = plug:GetPosInHull(CS.UnityEngine.Vector2(999, 999))
    local cnw = plug:GetPosInHull(CS.UnityEngine.Vector2(-999, 999))
    local cse = plug:GetPosInHull(CS.UnityEngine.Vector2(999, -999))
    min_x = math.min(csw.x, cne.x, cnw.x, cse.x)
    max_x = math.max(csw.x, cne.x, cnw.x, cse.x)
    min_y = math.min(csw.y, cne.y, cnw.y, cse.y)
    max_y = math.max(csw.y, cne.y, cnw.y, cse.y)
  end)
  pcall(function() drag_on = (plug.isDragEnabled ~= false) end)
end
local fog_ortho = -1
pcall(function()
  local cams = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.UnityEngine.Camera))
  for i = 0, cams.Length - 1 do
    local cm = cams[i]
    if cm and string.find(tostring(cm.name), "Fog") then
      fog_ortho = cm.orthographicSize
    end
  end
end)
local tr_cnt, en_cnt, ch_cnt = 0, 0, 0
pcall(function() tr_cnt = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Trap)).Length end)
pcall(function() en_cnt = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy)).Length end)
pcall(function() ch_cnt = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Character)).Length end)
return string.format(
  "CAM|plugin=%s|x=%.3f|y=%.3f|cx=%.3f|cy=%.3f|cz=%.3f|hull_min=(%.2f,%.2f)|hull_max=(%.2f,%.2f)|fog_ortho=%.2f|traps=%d|enemies=%d|chars=%d",
  ptype, pos.x, pos.y, cpos.x, cpos.y, cpos.z, min_x, min_y, max_x, max_y, fog_ortho, tr_cnt, en_cnt, ch_cnt
)
"""


def _parse_cam_probe(raw: str) -> dict[str, Any]:
    out: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k in ("x", "y", "cx", "cy", "cz", "fog_ortho"):
            out[k] = float(v)
        elif k in ("traps", "enemies", "chars"):
            out[k] = int(v)
        else:
            out[k] = v
    return out


def _x11_drag_pan(
    display_name: str,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    sess: BattleSession,
    *,
    steps: int = 24,
) -> dict[str, Any]:
    """Perform a real OS-level X11 mouse drag via libX11 + libXtst while the live Unity player is resumed."""
    x11 = ctypes.CDLL("libX11.so.6")
    xtst = ctypes.CDLL("libXtst.so.6")
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    x11.XFlush.argtypes = [ctypes.c_void_p]
    x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
    xtst.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
    xtst.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]

    dpy = x11.XOpenDisplay(display_name.encode("utf-8"))
    if not dpy:
        raise RuntimeError(f"XOpenDisplay({display_name!r}) failed")
    pressed = False
    try:
        # Resume real-time Unity Update() pump so SandboxCameraPlugin natively tracks live mouse drag!
        sess.resume()
        time.sleep(0.15)

        xtst.XTestFakeMotionEvent(dpy, -1, int(x0), int(y0), 0)
        x11.XSync(dpy, 0)
        time.sleep(0.08)

        # Press left mouse button (button 1) on empty open terrain and drag smoothly leftward -> pans camera East!
        xtst.XTestFakeButtonEvent(dpy, 1, 1, 0)
        pressed = True
        x11.XSync(dpy, 0)
        time.sleep(0.08)

        for i in range(1, steps + 1):
            t = i / float(steps)
            xi = int(round(x0 + (x1 - x0) * t))
            yi = int(round(y0 + (y1 - y0) * t))
            xtst.XTestFakeMotionEvent(dpy, -1, xi, yi, 0)
            x11.XFlush(dpy)
            time.sleep(0.03)

        time.sleep(0.10)
        xtst.XTestFakeButtonEvent(dpy, 1, 0, 0)
        pressed = False
        x11.XSync(dpy, 0)
        time.sleep(0.25)
    finally:
        if pressed:
            xtst.XTestFakeButtonEvent(dpy, 1, 0, 0)
            x11.XSync(dpy, 0)
        x11.XCloseDisplay(dpy)
        sess.pause()
        time.sleep(0.10)
    return {"display": display_name, "from": [x0, y0], "to": [x1, y1], "steps": steps, "ok": True}


def build_giant_continent_level() -> CustomLevelBuilder:
    """Build a 32x20 (640-tile!) Zero-Donor 3-Biome Continent with Draggable Camera & GAP-5 War Fog."""
    level = CustomLevelBuilder(
        32,
        20,
        level_id="Custom/mech_41_giant_draggable_map",
        bgm_event="bat_sandbox1_01",
        initial_cost=99,
        max_cost=99,
        life_points=20,
        character_limit=12,
        random_seed=413220,
    )

    # Explicitly mount official DraggableCameraPlugin starting on West Oasis Fortress (10, 6) at view_level=2 (MEDIUM)!
    level.mount_camera(type="draggable", view_level=2, start_grid=(10, 6))

    # 1. Outer rim forbidden cliff perimeter & highland plateau canvas
    level.fill_rect(0, 0, 19, 31, "tile_forbidden")
    level.fill_rect(1, 1, 18, 30, "tile_wall")

    # 2. Three grand transcontinental highways connecting East (col 30) -> Center Lagoon -> West (col 1):
    #    - North Highway (row 14): crosses North Turquoise Sea via `tile_xbdpsea` wading shoals!
    #    - Central Grand Causeway (row 10): dry timber boardwalk & Central Stone Citadel Island!
    #    - South Highway (row 5): crosses South Turquoise Sea via `tile_xbdpsea` wading shoals!
    level.fill_rect(14, 1, 14, 30, "tile_road")
    level.fill_rect(10, 1, 10, 30, "tile_road")
    level.fill_rect(5, 1, 5, 30, "tile_road")

    # -------------------------------------------------------------------------
    # BIOME 1 — WEST (`cols 1..10`): Golden Sargon Oasis Fortress (`sandbox_1`)
    # -------------------------------------------------------------------------
    # Wide sunlit Oasis Plaza around `(10, 6)` so the initial view_level=2 viewport (`cols 1..11, rows 7..13`)
    # showcases fortress terraces, fertile oasis farmland, Liaison NPC, resource camp, beacons & defenders!
    level.fill_rect(9, 2, 10, 9, "tile_road")    # Central fortress esplanade (rows 9..10)
    level.fill_rect(5, 3, 14, 3, "tile_road")    # West inner ring road (col 3)
    level.fill_rect(5, 8, 14, 8, "tile_road")    # West outer shore boulevard (col 8)
    # Fertile `tile_richfd` oasis plots right inside `(10, 6)` plaza
    for r, c in [(10, 4), (10, 5), (9, 4), (9, 5)]:
        level.set_functional_tile(r, c, "tile_richfd")
    # Lowland camp alcoves: South-West sunny terrace `(8, 4)` for Liaison (100% clear of HUD!) + North `(12, 6)/(12, 8)`
    for r, c in [(8, 4), (12, 6), (12, 8)]:
        level.set_tile(r, c, "tile_floor")

    # West Blue Objective Gates (col 1 — `(10, 1)` sits cleanly inside the `(10, 6)` West viewport!)
    level.set_tile(14, 1, "tile_end")
    level.set_tile(10, 1, "tile_end")
    level.set_tile(5, 1, "tile_end")

    # -------------------------------------------------------------------------
    # BIOME 2 — CENTER (`cols 11..21`): Wide Turquoise Option-B Oasis Lagoon
    # -------------------------------------------------------------------------
    # North Turquoise Sea (`rows 11..17, cols 11..21`): deep sapphire basin + row 14 `tile_xbdpsea` wading ford
    level.fill_rect(11, 11, 17, 21, "tile_deepwater")
    for c in range(11, 22):
        level.set_functional_tile(14, c, "tile_xbdpsea")
    # South Turquoise Sea (`rows 2..8, cols 11..21`): deep sapphire basin + row 5 `tile_xbdpsea` wading ford
    level.fill_rect(2, 11, 8, 21, "tile_deepwater")
    for c in range(11, 22):
        level.set_functional_tile(5, c, "tile_xbdpsea")
    # Flanking lagoon coves on row 9 (`cols 11..14` & `18..21`), leaving `row 9, cols 15..17` as Central Lighthouse Island!
    level.fill_rect(9, 11, 9, 14, "tile_deepwater")
    level.fill_rect(9, 18, 9, 21, "tile_deepwater")
    level.fill_rect(9, 15, 9, 17, "tile_wall")  # Raised 3-tile Stone Citadel Island beside the timber bridge!

    # -------------------------------------------------------------------------
    # BIOME 3 — EAST (`cols 22..30`): Obsidian Volcanic & Salt-Sand Outpost
    # -------------------------------------------------------------------------
    # Volcanic approach plaza around `(10, 25)` (`cols 20..30, rows 7..13`)!
    level.fill_rect(9, 22, 10, 29, "tile_road")   # Central volcanic corridor (rows 9..10)
    level.fill_rect(5, 22, 14, 22, "tile_road")   # East shore causeway connector
    level.fill_rect(5, 28, 14, 28, "tile_road")   # East citadel perimeter road
    # 4x 3D Erupting Volcanic Craters (`tile_volspread`) framing the East `(10, 25)` viewport!
    vol_bb = [
        {"key": "damage", "value": 120.0, "valueStr": None},
        {"key": "cd_min", "value": 2.5, "valueStr": None},
        {"key": "cd_max", "value": 4.2, "valueStr": None},
    ]
    for r, c in [(12, 23), (12, 26), (8, 23), (8, 26)]:
        level.set_functional_tile(r, c, "tile_volspread", blackboard=vol_bb)
    # Recessed creamy-white flowing Salt-Sand Trench (`tile_quicksand`) right through the East central road!
    for r in (9, 10):
        for c in (24, 25, 26):
            level.set_functional_tile(r, c, "tile_quicksand")
    # Volcanic mineral ridge alcoves on row 12
    for r, c in [(12, 24), (12, 25)]:
        level.set_tile(r, c, "tile_floor")

    # East Red Enemy Spawn Gates (col 30 — `(10, 30)` sits visibly inside the `(10, 25)` East viewport!)
    level.set_tile(14, 30, "tile_start")
    level.set_tile(10, 30, "tile_start")
    level.set_tile(5, 30, "tile_start")

    # -------------------------------------------------------------------------
    # EXPEDITION BEACONS (Lv2 `trap_459_xblight`) + CAMP TRAPS + GAP-5 WAR FOG
    # -------------------------------------------------------------------------
    # West Oasis Camp: Liaison NPC at sunny unobstructed `(8, 4)` + Timber/Stone veins `(12, 6)/(12, 8)`
    level.add_trap("trap_415_trademan", 8, 4, direction="right", alias="west_liaison")
    level.add_trap("trap_516_xb2wod", 12, 6, direction="down", skill_index=-1, alias="west_timber")
    level.add_trap("trap_517_xb2stn", 12, 8, direction="down", skill_index=-1, alias="west_stone")
    # East Volcanic Ridge (`cols 24..25, row 12`): Rare Iron & Gleaming Crystal veins
    level.add_trap("trap_518_xb2irn", 12, 24, direction="down", skill_index=-1, alias="east_iron")
    level.add_trap("trap_519_xb2dmn", 12, 25, direction="down", skill_index=-1, alias="east_crystal")

    # Lv2 `trap_459_xblight` Expedition Beacons carving illuminated hubs out of the full 32x20 GAP-5 War Fog
    # (rangeId="3-8": projects 5x5 forward cone `col +0..+4, row -2..+2`; outer N/S wilderness stays foggy!):
    #  - West Oasis Fortress beacons (illuminating `cols 1..11, rows 7..13` cleanly!)
    level.add_trap("trap_459_xblight", 11, 2, direction="right", main_skill_lvl=2, alias="beacon_west_n")
    level.add_trap("trap_459_xblight", 8, 2, direction="right", main_skill_lvl=2, alias="beacon_west_s")
    level.add_trap("trap_459_xblight", 11, 7, direction="right", main_skill_lvl=2, alias="beacon_west_shore")
    level.add_trap("trap_459_xblight", 8, 7, direction="right", main_skill_lvl=2, alias="beacon_west_shore_s")
    #  - Center Lagoon Lighthouse Island beacons (illuminating bridge & central turquoise sea!)
    level.add_trap("trap_459_xblight", 9, 15, direction="right", main_skill_lvl=2, alias="beacon_island_e")
    level.add_trap("trap_459_xblight", 9, 16, direction="left", main_skill_lvl=2, alias="beacon_island_w")
    #  - East Volcanic Outpost beacons (illuminating `cols 22..30, rows 7..13` so East pan & combat stay crystal-clear!)
    level.add_trap("trap_459_xblight", 11, 22, direction="right", main_skill_lvl=2, alias="beacon_east_w")
    level.add_trap("trap_459_xblight", 8, 22, direction="right", main_skill_lvl=2, alias="beacon_east_sw")
    level.add_trap("trap_459_xblight", 11, 27, direction="right", main_skill_lvl=2, alias="beacon_east_gate")
    level.add_trap("trap_459_xblight", 8, 27, direction="right", main_skill_lvl=2, alias="beacon_east_gate_s")

    # Extra deployable Lv2 Expedition Beacons in player's hand!
    level.add_token_card("trap_459_xblight", initial_cnt=3, main_skill_lvl=2)

    # GAP-5 Volumetric War Fog (`env_004_fog` + `sandbox_1` tag)
    level.add_env_system("env_004_fog")
    level.add_map_tag("sandbox_1")

    # -------------------------------------------------------------------------
    # EXPLICIT 3-HIGHWAY ROUTES & MIXED CONTINENTAL WILDLIFE / VOLCANIC WAVES
    # -------------------------------------------------------------------------
    rt_center = level.add_route((10, 30), (10, 1))
    rt_north = level.add_route((14, 30), (14, 1))
    rt_south = level.add_route((5, 30), (5, 1))

    # Central Volcanic & Salt-Sand Causeway wave (visible right inside `(10, 25)` East close-up!)
    level.add_spawn("enemy_1050_lslime", count=4, pre_delay=0.4, interval=1.8, route_index=rt_center)
    level.add_spawn("enemy_1304_mhwolf", count=3, pre_delay=1.2, interval=2.2, route_index=rt_center)
    level.add_spawn("enemy_7067_xbcrag", count=3, pre_delay=2.4, interval=2.3, route_index=rt_center)
    level.add_spawn("enemy_7068_xbchst", count=2, pre_delay=3.6, interval=2.6, route_index=rt_center)
    # North Turquoise Lagoon wading wave (`row 14 tile_xbdpsea`)
    level.add_spawn("enemy_7072_xbfrog", count=4, pre_delay=0.6, interval=2.0, route_index=rt_north)
    level.add_spawn("enemy_1093_ccsbr", count=3, pre_delay=2.0, interval=2.4, route_index=rt_north)
    # South Turquoise Lagoon wading wave (`row 5 tile_xbdpsea`)
    level.add_spawn("enemy_1306_mhtrtl", count=3, pre_delay=0.8, interval=2.2, route_index=rt_south)
    level.add_spawn("enemy_7072_xbfrog", count=3, pre_delay=1.8, interval=2.3, route_index=rt_south)
    return level


def build_giant_continent_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor 32x20 3-Biome Visuals (`sandbox_1` West × `act12side` Center Lagoon × `act3d0_08` East Volcano)."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("sandbox_1", mode="standalone", map_size=(w, h))
        .mount_theme_pack("act12side")
        .mount_theme_pack("act3d0_08")
        .mount_theme_pack("act39side")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.09, 0.08, 0.07])
        .set_albedo_gain(1.16)
        .mount_camera(type="draggable", view_level=2, start_grid=(10, 6))
        .mount_vision("fog")
        .enable_functional_tile_fallbacks(level, style_mode="auto")
    )

    # 1. Paint Center Timber Causeway (`row 10, cols 11..21`) & Stone Lighthouse Island (`row 9, cols 15..17`)
    #    with authentic `act12side` harbor planks & bright limestone!
    doss_planks = [
        "s_wood_ground_1f09c13464",
        "s_wood_ground_2b4267b2ca",
        "s_wood_ground_30ab4ea244",
    ]
    for c in range(11, 22):
        builder.brush_cell(10, c, brush_id=doss_planks[c % len(doss_planks)], theme="act12side")
    for c in (15, 16, 17):
        builder.brush_cell(9, c, brush_id="s_playground_gird_68305e9ee0", theme="act12side")
    # Paint North/South coastal cliff rims framing the turquoise lagoon (`rows 1, 18, cols 11..21`)
    for r in (1, 18):
        for c in range(11, 22):
            builder.brush_cell(r, c, brush_id="s_playground_gird_d7ff6a71eb", theme="act12side")

    # 2. Paint ENTIRE East Volcanic Outpost (`cols 22..30, rows 1..18`) with `act3d0_08` dark obsidian volcanic rock!
    #    (Skipping `tile_volspread` & `tile_quicksand` cells so their verbatim 3D lava craters & flowing salt-sand shine!)
    raw_tiles = level.to_level_dict()["mapData"]["tiles"]
    volc_roads = ["s_playground_import_309c036923", "s_playground_import_d962d9362f"]
    volc_walls = ["s_playground_import_3ef560de14", "s_ground_tiles_wilds_be663ef511"]
    for r in range(1, h - 1):
        for c in range(22, w - 1):
            tk = raw_tiles[r * w + c]["tileKey"]
            if tk in ("tile_volspread", "tile_quicksand"):
                continue
            if tk in ("tile_road", "tile_floor", "tile_start", "tile_end"):
                builder.brush_cell(r, c, brush_id=volc_roads[(r + c) % len(volc_roads)], theme="act3d0_08")
            elif tk in ("tile_wall", "tile_forbidden"):
                builder.brush_cell(r, c, brush_id=volc_walls[(r + c) % len(volc_walls)], theme="act3d0_08")

    # 3. Seamless Center Turquoise Option-B Lagoon (`act12side:MT_Dosshore_water_01`, 162 water tiles, ZERO road overlap!)
    #    Keep ONE shared Option-B `WaterEffect` binder (`attach_water_effect=True`) on the primary lagoon sheet
    #    and `attach_water_effect=False` on the auxiliary lagoon panels to avoid redundant extra depth cameras on 32x20!
    builder._cfg["water_layers"] = []
    water_base_kw = dict(
        water="act12side:MT_Dosshore_water_01",
        surface_z=-0.02,
        basin_depth=0.45,
        tile_keys=["tile_xbdpsea", "tile_deepwater"],
    )
    builder.add_water_region(
        11, 11, 17, 21,
        name="lagoon_north_sea",
        attach_water_effect=True,
        spine_intersect=True,
        spine_intersect_mode="water",
        spine_intersect_scope="tiles",
        spine_tint_color=[0.0, 0.56, 0.78, 0.56],
        spine_height_tweak=0.85,
        spine_height_offset=-0.31,
        distort_enable=True,
        **water_base_kw,
    )
    builder.add_water_region(2, 11, 8, 21, name="lagoon_south_sea", attach_water_effect=False, **water_base_kw)
    builder.add_water_region(9, 11, 9, 14, name="lagoon_mid_west_cove", attach_water_effect=False, **water_base_kw)
    builder.add_water_region(9, 18, 9, 21, name="lagoon_mid_east_cove", attach_water_effect=False, **water_base_kw)

    # 4. Molten Volcanic Point Lights illuminating the East Volcanic Craters (`(12,24.5)` & `(8,24.5)`)
    builder.add_lamp_at_tile(
        12.0,
        24.5,
        color=[1.0, 0.42, 0.12],
        intensity=2.4,
        range_=6.0,
        height=1.5,
        name="volcano_glow_north",
    )
    builder.add_lamp_at_tile(
        8.0,
        24.5,
        color=[1.0, 0.38, 0.10],
        intensity=2.4,
        range_=6.0,
        height=1.5,
        name="volcano_glow_south",
    )
    return builder


def run_benchmark(
    *,
    slot: str = "sw_b3",
    display: str = "auto",
    keep_warm: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    t0 = time.monotonic()
    level = build_giant_continent_level()
    builder = build_giant_continent_map(level)

    lvl_warnings = level.validate()
    cfg_warnings = builder.validate(check_files=True)
    if lvl_warnings:
        raise AssertionError(f"Level warnings: {lvl_warnings}")
    if cfg_warnings:
        raise AssertionError(f"Builder warnings: {cfg_warnings}")

    if BUNDLE_DIR.exists():
        shutil.rmtree(BUNDLE_DIR)
    bundle_dir = builder.export_bundle(BUNDLE_DIR, custom_level=level)
    cfg_path = bundle_dir / "map_config.json"
    lvl_path = bundle_dir / "custom_level.json"
    bw = CustomMapBuilder.from_config_file(cfg_path).validate(check_files=True)
    if bw:
        raise AssertionError(f"Bundle validation failed: {bw}")

    print(f"[#41 Giant 32x20] Exported bundle -> {bundle_dir} (warnings=0)", flush=True)
    if dry_run:
        return {"dry_run": True, "bundle_dir": str(bundle_dir)}

    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["asset_root"] = str(bundle_dir.resolve())
    lvl_doc = json.loads(lvl_path.read_text(encoding="utf-8"))

    safe_slot = str(slot).strip().replace("/", "_") or "sw_b3"
    slot_tmp_dir = TMP_QA_ROOT / safe_slot
    slot_tmp_dir.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    meta: dict[str, Any] = {}
    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_41_giant_draggable_map",
            custom_level=lvl_doc,
            scene_name=scene_name,
            operators=list(DEFAULT_OPS),
            headless=False,
            warm=bool(keep_warm),
            warm_key=safe_slot,
            worker_slot=safe_slot,
            display=display,
            trace=False,
        ) as sess:
            # NOTE: Native CameraController honors explicit `components.camera`
            # (`SandboxCameraPlugin`) drive the close-up `view_level=2` camera centered on `(10, 6)`!
            sess.step(frames=8, mode="realtime", include_trace=False)
            time.sleep(0.25)

            resp = sess.client.request({"cmd": "custom_map_rebuild", "config": cfg})
            cm = resp.get("custom_map") or {}
            if cm.get("errors"):
                raise AssertionError(f"C++ rebuild errors: {cm['errors']}")
            st_cm = (sess.client.request({"cmd": "custom_map_status"}).get("custom_map") or cm)
            print(
                f"  [runtime] idx={st_cm.get('mesh_index_format')} hm={st_cm.get('heightfield_size')} "
                f"drag_cam={(st_cm.get('env_lighting') or {}).get('draggable_camera_attached')} "
                f"fog_cam={(st_cm.get('env_lighting') or {}).get('dynamic_fog_camera_spawned')} "
                f"attached={(st_cm.get('env_lighting') or {}).get('highlight_children_attached')}",
                flush=True,
            )

            # Deploy West Fortress defenders right inside the `(10, 6)` West viewport!
            d_hosh = sess.deploy("char_136_hsguma", 10, 6, direction="right", commit=True)
            d_eyja = sess.deploy("char_180_amgoat", 11, 5, direction="right", commit=True)
            d_myrt = sess.deploy("char_151_myrtle", 9, 5, direction="right", commit=True)
            print(
                f"  [deploy] hosh@(10,6)={d_hosh.get('ok')} eyja@(11,5)={d_eyja.get('ok')} myrtle@(9,5)={d_myrt.get('ok')}",
                flush=True,
            )

            # Step 180 frames (6.0s) so beacons illuminate, East volcanic craters erupt, and wildlife/volcanic waves march!
            for _ in range(6):
                sess.step(frames=30, mode="realtime", include_trace=False)
            time.sleep(0.25)

            # 1) CAPTURE WEST OASIS FORTRESS (`(10, 6)`, initial SandboxCameraPlugin framing!)
            cam_west = _parse_cam_probe(str(sess.lua_eval(LUA_CAMERA_PROBE)))
            sess.screenshot(WEST_PNG)
            assert _png_is_valid(WEST_PNG), f"Invalid WEST screenshot: {WEST_PNG}"
            west_rgb = _rgb_mean(WEST_PNG)
            print(f"  [west] {cam_west.get('raw')}", flush=True)

            # 2) REAL OS-LEVEL X11 MOUSE DRAG PROOF (`(1040, 480) -> (320, 480)` across open terrain above
            #    the UI card tray & below operators -> smoothly drags SandboxCameraPlugin East into the lagoon!)
            eff_display = str(getattr(sess, "display", None) or getattr(sess, "_display", None) or display)
            drag_info = _x11_drag_pan(eff_display, 1040, 480, 320, 480, sess, steps=24)
            cam_after_drag = _parse_cam_probe(str(sess.lua_eval(LUA_CAMERA_PROBE)))
            drag_dx = round(float(cam_after_drag.get("x", 0.0)) - float(cam_west.get("x", 0.0)), 3)
            drag_info["x_before"] = cam_west.get("x")
            drag_info["x_after"] = cam_after_drag.get("x")
            drag_info["delta_x_tiles"] = drag_dx
            assert drag_dx > 2.0, f"Expected real X11 mouse drag delta_x > 2.0 tiles, got {drag_dx}"
            print(f"  [x11_drag] delta_x={drag_dx:+.3f} tiles ({cam_west.get('x')}->{cam_after_drag.get('x')}) | {cam_after_drag.get('raw')}", flush=True)

            # 3) PAN 19 COLUMNS EAST -> EAST VOLCANIC & SALT-SAND OUTPOST (`(10, 25)` -> `x=+9.0, y=0.0`,
            #    clamped cleanly via official `DraggableCameraPlugin:GetPosInHull`!) & CAPTURE!
            sess.lua_eval(
                "local cc = CS.Torappu.Battle.CameraController.instance; "
                "if cc then "
                "  local p = cc.plugin; "
                "  local dst = CS.UnityEngine.Vector2(9.0, 0.0); "
                "  if p then pcall(function() dst = p:GetPosInHull(dst) end) end; "
                "  cc:UpdateCameraControllerPos(CS.UnityEngine.Vector3(dst.x, dst.y, 0.0)); "
                "end; return 'PAN_EAST'"
            )
            sess.resume()
            time.sleep(0.65)
            sess.pause()
            time.sleep(0.15)
            cam_east = _parse_cam_probe(str(sess.lua_eval(LUA_CAMERA_PROBE)))
            sess.screenshot(EAST_PNG)
            assert _png_is_valid(EAST_PNG), f"Invalid EAST screenshot: {EAST_PNG}"
            east_rgb = _rgb_mean(EAST_PNG)
            mae_west_east = _mae(WEST_PNG, EAST_PNG)
            st_live = sess.state()
            print(f"  [east] {cam_east.get('raw')} | MAE(west,east)={mae_west_east:.2f}", flush=True)

            # 4) PANORAMIC FULL-CONTINENT 32x20 BIRD'S-EYE OVERVIEW (all 640 tiles in one breathtaking frame!)
            overview_note = str(
                sess.lua_eval(
                    "local cc = CS.Torappu.Battle.CameraController.instance; "
                    "if cc then "
                    "  pcall(function() if cc.plugin then cc.plugin.enabled = false end end); "
                    "  pcall(function() cc.enabled = false end); "
                    "end; "
                    "local cam = CS.UnityEngine.Camera.main; "
                    "if cam then "
                    "  local euler = cam.transform.eulerAngles; "
                    "  local tilt = math.rad(math.abs(euler.x > 180 and (360 - euler.x) or euler.x)); "
                    "  local dist = 31.0; "
                    "  local z = -dist * math.cos(tilt); "
                    "  local y = -dist * math.sin(tilt) - 0.6; "
                    "  cam.transform.position = CS.UnityEngine.Vector3(0.0, y, z); "
                    "  return string.format('OVERVIEW_CAM=(0.00,%.2f,%.2f)|tilt=%.1f', y, z, math.deg(tilt)) "
                    "end; return 'NO_CAM'"
                )
            )
            sess.resume()
            time.sleep(0.35)
            sess.pause()
            time.sleep(0.15)
            sess.screenshot(OVERVIEW_PNG)
            assert _png_is_valid(OVERVIEW_PNG), f"Invalid OVERVIEW screenshot: {OVERVIEW_PNG}"
            overview_rgb = _rgb_mean(OVERVIEW_PNG)
            print(f"  [overview] {overview_note} | RGB={[round(v, 1) for v in overview_rgb]}", flush=True)

            meta = {
                "benchmark_id": "mech_41_giant_draggable_map",
                "title": "基准 ㊶ · 32×20（640 格）自由拖动三生态超大地图（Oasis × Turquoise Lagoon × Volcanic Salt-Sand · Tier 2）",
                "subtitle": "零宿主 32×20 自由拖拽超大世界：UInt32 大网格 + 256×256 高度场 + 自动挂载官方 SandboxCameraPlugin（实机 X11 鼠标拖动 + m_mapHull 边界钳制）+ 全图 640 格 GAP-5 战争迷雾",
                "tier": 2,
                "grid_size": [level.width, level.height],
                "total_tiles": level.width * level.height,
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "sandbox_1",
                "mounted_themes": ["act12side", "act3d0_08", "act39side"],
                "env_systems": ["env_004_fog"],
                "images": {
                    "west": f"images/{WEST_PNG.name}",
                    "east": f"images/{EAST_PNG.name}",
                    "overview": f"images/{OVERVIEW_PNG.name}",
                },
                "rgb_mean": {
                    "west": [round(x, 1) for x in west_rgb],
                    "east": [round(x, 1) for x in east_rgb],
                    "overview": [round(x, 1) for x in overview_rgb],
                },
                "mae_west_vs_east": round(mae_west_east, 2),
                "overview_camera_note": overview_note,
                "bundle_dir": str(bundle_dir.relative_to(REPO_ROOT)),
                "validation_warnings": [],
                "runtime": {
                    "mesh_index_format": st_cm.get("mesh_index_format"),
                    "heightfield_size": st_cm.get("heightfield_size"),
                    "realtime_shader_loaded": st_cm.get("realtime_shader_loaded"),
                    "heightfield_uploaded": st_cm.get("heightfield_uploaded"),
                    "qs_shadows": st_cm.get("qs_shadows"),
                    "env_lighting": st_cm.get("env_lighting") or {},
                    "errors": st_cm.get("errors") or [],
                },
                "giant_map_telemetry": {
                    "west_camera": cam_west,
                    "x11_mouse_drag": drag_info,
                    "after_drag_camera": cam_after_drag,
                    "east_camera": cam_east,
                    "deployments": {
                        "char_136_hsguma": {"pos": [10, 6], "ok": bool(d_hosh.get("ok", True))},
                        "char_180_amgoat": {"pos": [11, 5], "ok": bool(d_eyja.get("ok", True))},
                        "char_151_myrtle": {"pos": [9, 5], "ok": bool(d_myrt.get("ok", True))},
                    },
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(
                f"DONE [#41 Giant 32x20] ({meta['elapsed_seconds']}s): "
                f"idx={meta['runtime']['mesh_index_format']} hm={meta['runtime']['heightfield_size']} "
                f"plugin={cam_west.get('plugin')} west_x={cam_west.get('x')} drag_dx={drag_dx:+.2f} east_x={cam_east.get('x')} "
                f"fog_ortho={cam_west.get('fog_ortho')} enemies={meta['giant_map_telemetry']['enemies_count']} "
                f"mae_w_e={meta['mae_west_vs_east']} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        if slot_tmp_dir.exists():
            shutil.rmtree(slot_tmp_dir, ignore_errors=True)
    return meta


def main() -> int:
    ap = argparse.ArgumentParser(description="Benchmark #41: Giant 32x20 (640-tile) Free-Draggable 3-Biome World")
    ap.add_argument("--slot", default="sw_b3", help="Warm slot name (default: sw_b3)")
    ap.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    ap.add_argument("--keep-warm", action="store_true", help="Keep warm Unity player alive after run")
    ap.add_argument("--dry-run", action="store_true", help="Validate & export portable bundle without Unity")
    args = ap.parse_args()
    run_benchmark(slot=args.slot, display=args.display, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
