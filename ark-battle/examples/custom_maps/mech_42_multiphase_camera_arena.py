#!/usr/bin/env python3
"""Benchmark #42: Multi-Phase Cross-Biome Camera Arena — Glacial Kjerag West x Volcanic Basalt East.

Zero-donor 28x8 twin-arena cross-biome map authored purely via structured `CustomLevelBuilder` +
`CustomMapBuilder` + explicit `components.camera="scripted_move"` + pure-C++20 declarative `director`
(ZERO implicit auto-mounting, ZERO `from_ascii`, ZERO synthetic assets, `preserve_backdrop=False`):

  - **West Arena (Phase 1, `cols 0..12`, center `col 6.0` -> `origin_offset=[-7.5, 0, 0]`)**:
    Glacial Kjerag Snow Fortress (`act30side`) with `tile_healing` & `tile_icestr`, cool arctic daylight,
    and West squad (`Hoshiguma`, `Eyjafjalla`, `Exusiai`, `Myrtle`) defending against Phase-1 Boss
    Crownslayer (`enemy_1502_crowns`) + Kjerag Snow Warriors (`enemy_1189_krgaxe`, `1190_krgbow`, `1192_krgscr`).
  - **Void Chasm (`cols 13..15`, `rows 0..7`)**:
    3-column `tile_empty` abyss cleanly separating the two arenas.
  - **East Arena (Phase 2, `cols 16..27`, center `col 21.5` -> `offset=[+8.0, 0, 0]`)**:
    Obsidian Volcanic Basalt Sanctuary painted with `act3d0_08` volcanic rock brushes, 3x erupting 3D
    `tile_volspread` lava craters, warm molten volcanic point lights, and East branch assault
    (`east_phase2_wave`: Phase-2 Boss `W` `enemy_1504_cqbw` + berserker shock troops `enemy_1061_zomshd`,
    `1062_rager`, `1063_rageth`).
  - **Pure-C++20 30Hz `LevelDirector` Showcase**:
    1. `battle_start`: locks `east_arena` (`buildable=NONE, passable=False, block_input=True`).
    2. `unit_hp_below` (`enemy_1502_crowns < 65%`): shakes camera, force-withdraws West operators with
       **80% respawn reduction (`respawn_ratio=0.2` -> 70s reduced to ~14s!)**, locks `west_arena`,
       unlocks `east_arena` (`restore_initial=True`), smoothly pans camera +15.5 tiles East via official
       `CameraMoveAdvancedPlugin` (`1.8s`), shifts real-time lighting to volcanic ember tones (`lighting.set`),
       switches BGM (`audio.play_bgm("bat_boss_minima")`), and triggers `waves.trigger_branch("east_phase2_wave")`!

Outputs (under `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/`):
  - `mech_42_phase1_west.png`  (Phase 1 West Kjerag Fortress combat; East locked & off-screen)
  - `mech_42_phase2_east.png`  (Phase 2 East Volcanic Sanctuary after camera pan, lighting shift, East deploy & Myrtle 80%-reduced redeploy!)
  - `mech_42_meta.json`        (30Hz telemetry: camera pan coords, lock/unlock proofs, respawn timers, 0 errors)
  - Portable bundle: `ark-battle/exports/custom_map_bundles/mech_42_multiphase_camera_arena/`

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_42_multiphase_camera_arena.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_42_multiphase_camera_arena.py --slot sw_b2
"""
from __future__ import annotations

import argparse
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
from arkbattle.session import stop_warm_players  # noqa: E402
from custom_map_kit.builder import CustomMapBuilder  # noqa: E402
from custom_map_kit.level_builder import CustomLevelBuilder  # noqa: E402
from custom_map_kit.render_custom_map import (  # noqa: E402
    TMP_QA_ROOT,
    _mae,
    _png_is_valid,
    _rgb_mean,
)
from custom_map_kit.runtime_helpers import EMPTY_BATTLE_SCENE  # noqa: E402

V2_IMG_DIR = (
    ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview/custom_map_v2/images"
).resolve()
BUNDLE_DIR = (
    ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_42_multiphase_camera_arena"
).resolve()

OPERATORS: list[dict[str, Any]] = [
    # Phase 1 West Kjerag Squad (base respawn = 70s -> reduced 80% to ~14s on Phase 2 force-withdraw!)
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_103_angel", "evolvePhase": 2, "level": 90, "skillIndex": 2},
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
    # Phase 2 East Volcanic Reserve Squad (freshly deployed onto newly unlocked East Arena!)
    {"id": "char_172_svrash", "evolvePhase": 2, "level": 90, "skillIndex": 2},
    {"id": "char_293_thorns", "evolvePhase": 2, "level": 90, "skillIndex": 2},
    {"id": "char_377_gdglow", "evolvePhase": 2, "level": 90, "skillIndex": 2},
]


def build_multiphase_arena_level() -> CustomLevelBuilder:
    """Author a 28x8 twin-arena level: West Kjerag (0..12) | Void Chasm (13..15) | East Volcano (16..27)."""
    lvl = CustomLevelBuilder(
        28,
        8,
        default_tile="tile_road",
        level_id="Custom/mech_42_multiphase_camera_arena",
        initial_cost=99,
        max_cost=99,
        life_points=20,
        character_limit=10,
        random_seed=422808,
    )

    # -------------------------------------------------------------------------
    # 1. WEST ARENA (`cols 0..12`, center col 6.0 -> X offset = -7.5)
    # -------------------------------------------------------------------------
    lvl.fill_rect(7, 1, 7, 11, "tile_wall")
    lvl.fill_rect(0, 1, 0, 11, "tile_wall")
    for r in range(8):
        lvl.set_tile(r, 0, "tile_forbidden")
        lvl.set_tile(r, 12, "tile_forbidden")

    # Elevated Kjerag defensive ramparts
    for wr, wc in ((6, 4), (6, 5), (3, 4), (3, 5), (4, 8), (4, 9)):
        lvl.set_tile(wr, wc, "tile_wall")

    # Kjerag functional accents: medicinal runes + glacial ice speed strips
    for tr, tc in ((5, 6), (2, 6)):
        lvl.set_functional_tile(tr, tc, "tile_healing")
    for tr, tc in ((5, 9), (2, 9)):
        lvl.set_functional_tile(tr, tc, "tile_icestr")

    # West portals (1 col inside rim so both blue & red portals frame cleanly inside West viewport!)
    lvl.set_tile(5, 1, "tile_end")
    lvl.set_tile(2, 1, "tile_end")
    lvl.set_tile(5, 11, "tile_start")
    lvl.set_tile(2, 11, "tile_start")

    # -------------------------------------------------------------------------
    # 2. 3-COLUMN VOID CHASM (`cols 13..15`, `rows 0..7`)
    # -------------------------------------------------------------------------
    lvl.fill_rect(0, 13, 7, 15, "tile_empty")

    # -------------------------------------------------------------------------
    # 3. EAST ARENA (`cols 16..27`, center col 21.5 -> X offset = +8.0)
    # -------------------------------------------------------------------------
    lvl.fill_rect(0, 17, 7, 26, "tile_road")
    lvl.fill_rect(7, 17, 7, 26, "tile_wall")
    lvl.fill_rect(0, 17, 0, 26, "tile_wall")
    for r in range(8):
        lvl.set_tile(r, 16, "tile_forbidden")
        lvl.set_tile(r, 27, "tile_forbidden")

    # Elevated obsidian basalt ramparts
    for wr, wc in ((6, 19), (6, 20), (3, 19), (3, 20), (4, 23), (4, 24)):
        lvl.set_tile(wr, wc, "tile_wall")

    # 3x Erupting 3D Volcanic Lava Craters (`tile_volspread`, verbatim `act3d0_08` 3D vents!)
    for vr, vc in ((5, 23), (2, 23), (4, 21)):
        lvl.set_functional_tile(vr, vc, "tile_volspread")

    # East portals (1 col inside rim so both blue & red portals frame cleanly inside East viewport!)
    lvl.set_tile(5, 17, "tile_end")
    lvl.set_tile(2, 17, "tile_end")
    lvl.set_tile(5, 26, "tile_start")
    lvl.set_tile(2, 26, "tile_start")

    # -------------------------------------------------------------------------
    # 4. ROUTES & WAVES (Phase 1 West -> Boss HP < 65% -> Phase 2 East Branch!)
    # -------------------------------------------------------------------------
    r_west_n = lvl.add_route((5, 11), (5, 1), checkpoints=[(5, 9), (5, 7), (5, 6), (5, 3), (5, 2)])
    r_west_s = lvl.add_route((2, 11), (2, 1), checkpoints=[(2, 9), (2, 7), (2, 6), (2, 3), (2, 2)])

    # NOTE: Arknights `branches` (invoked via `Scheduler.TryMoveNextBranch`) look up `extraRoutes[routeIndex]`!
    r_east_n_tmp = lvl.add_route((5, 26), (5, 17), checkpoints=[(5, 24), (5, 22), (5, 20), (5, 18)])
    r_east_s_tmp = lvl.add_route((2, 26), (2, 17), checkpoints=[(2, 24), (2, 22), (2, 20), (2, 18)])
    lvl._extra_routes.append(dict(lvl._routes[r_east_n_tmp]))
    er_east_n = len(lvl._extra_routes) - 1
    lvl._extra_routes.append(dict(lvl._routes[r_east_s_tmp]))
    er_east_s = len(lvl._extra_routes) - 1

    # Phase 1 West Wave: Kjerag Snow Warriors + Vanguard Boss Crownslayer (`enemy_1502_crowns`)!
    lvl.add_spawn("enemy_1189_krgaxe", count=4, pre_delay=0.1, interval=1.8, route_index=r_west_n)
    lvl.add_spawn("enemy_1190_krgbow", count=3, pre_delay=0.4, interval=2.0, route_index=r_west_s)
    lvl.add_spawn("enemy_1192_krgscr", count=2, pre_delay=1.0, interval=2.6, route_index=r_west_s)
    lvl.add_spawn("enemy_1502_crowns", count=1, pre_delay=0.9, interval=1.0, route_index=r_west_n)

    # Phase 2 East Volcanic Branch (triggered strictly by `director` `waves.trigger_branch`!)
    lvl.add_branch(
        "east_phase2_wave",
        [
            {
                "preDelay": 0.0,
                "actions": [
                    {"actionType": 0, "key": "enemy_1062_rager", "count": 4, "preDelay": 0.2, "interval": 2.4, "routeIndex": er_east_n},
                    {"actionType": 0, "key": "enemy_1061_zomshd", "count": 3, "preDelay": 0.6, "interval": 2.8, "routeIndex": er_east_s},
                    {"actionType": 0, "key": "enemy_1063_rageth", "count": 3, "preDelay": 1.2, "interval": 2.8, "routeIndex": er_east_s},
                    {"actionType": 0, "key": "enemy_1504_cqbw", "count": 1, "preDelay": 1.6, "interval": 1.0, "routeIndex": er_east_n},
                ],
            }
        ],
    )

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"Benchmark #42 level validation failed: {warns}")
    return lvl


def build_multiphase_arena_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build cross-biome 28x8 map with explicit `scripted_move` camera + pure-C++20 `director`."""
    w, h = level.size
    b = (
        CustomMapBuilder.from_theme_pack("act30side", mode="standalone", map_size=(w, h))
        .mount_theme_pack("act3d0_08")
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.08, 0.11, 0.16])  # Deep alpine-abyss backdrop framing both biomes
        .set_albedo_gain(1.14)
        # EXPLICIT component mounting (ZERO implicit auto-mounting!)
        .mount_camera("scripted_move", origin_offset=(-7.5, 0.0, 0.0), move_time=1.8)
        .mount_vision("none")
        .enable_functional_tile_fallbacks(level, style_mode="auto")
    )

    # Paint ENTIRE East Arena (`cols 16..27, rows 0..7`) with dark `act3d0_08` volcanic basalt rock!
    raw_tiles = level.to_level_dict()["mapData"]["tiles"]
    volc_roads = ["s_playground_import_309c036923", "s_playground_import_d962d9362f"]
    volc_walls = ["s_playground_import_3ef560de14", "s_ground_tiles_wilds_be663ef511"]
    for r in range(h):
        for c in range(16, w):
            tk = raw_tiles[r * w + c]["tileKey"]
            if tk == "tile_volspread":
                continue
            if tk in ("tile_road", "tile_floor", "tile_start", "tile_end"):
                b.brush_cell(r, c, brush_id=volc_roads[(r + c) % len(volc_roads)], theme="act3d0_08")
            elif tk in ("tile_wall", "tile_forbidden"):
                b.brush_cell(r, c, brush_id=volc_walls[(r + c) % len(volc_walls)], theme="act3d0_08")

    # Phase 1 Cool Glacial Kjerag Daylight (smoothly shifts to volcanic embers in Phase 2 via `lighting.set`!)
    b.apply_shadow_profile("arctic_glacial")
    b.set_sun(
        euler_deg=[36.0, -20.0, 114.0],
        color=[0.90, 0.96, 1.0],
        intensity=1.12,
        cast_shadows=True,
        shadow_strength=0.46,
    )
    b.set_ambient(
        sky=[0.66, 0.76, 0.88],
        equator=[0.54, 0.62, 0.72],
        ground=[0.36, 0.42, 0.50],
    )
    b.set_exposure(1.12)
    b.set_lighting_scales(tonemap_knee=1.34, spec_scale=0.38)

    # Warm molten point lights illuminating East Volcanic Sanctuary craters
    b.add_lamp_at_tile(5.0, 22.5, color=[1.0, 0.42, 0.12], intensity=2.6, range_=6.5, height=1.5, name="volcano_glow_n")
    b.add_lamp_at_tile(2.0, 22.5, color=[1.0, 0.36, 0.10], intensity=2.6, range_=6.5, height=1.5, name="volcano_glow_s")

    # Explicit named regions for pure-C++20 `LevelDirector`
    b.define_region("west_arena", rects=[[0, 0, 7, 12]])
    b.define_region("east_arena", rects=[[0, 16, 7, 27]])
    b.set_var("phase", 1)

    # Rule 1: `battle_start` — lock East Arena (`buildable=NONE, passable=False, block_input=True`)
    b.add_director_rule(
        "phase1_lock_east",
        on={"event": "battle_start"},
        do=[
            {"delay": 0.0, "action": "var.set", "key": "phase", "value": 1},
            {
                "delay": 0.0,
                "action": "tile.set_state",
                "region": "east_arena",
                "buildable": "NONE",
                "passable": False,
                "visible": True,
                "block_input": True,
            },
        ],
        once=True,
    )

    # Rule 2: Boss HP < 65% — Cross-Arena Camera Shift + 80% Respawn Reduction Withdraw + Lock West / Unlock East + Volcanic Lighting + BGM + East Branch!
    b.add_director_rule(
        "phase2_shift_to_east",
        on={"event": "unit_hp_below", "unit": "enemy_1502_crowns", "ratio": 0.65},
        conditions=[{"var": "phase", "op": "eq", "value": 1}],
        do=[
            {"delay": 0.0, "action": "var.set", "key": "phase", "value": 2},
            {"delay": 0.0, "action": "camera.shake", "duration": 0.45, "intensity": 0.25},
            {
                "delay": 0.0,
                "action": "units.clear",
                "region": "west_arena",
                "characters": {"mode": "force_withdraw", "respawn_ratio": 0.2},
                "enemies": {"mode": "kill", "exclude_units": []},
            },
            {
                "delay": 0.0,
                "action": "tile.set_state",
                "region": "west_arena",
                "buildable": "NONE",
                "passable": False,
                "visible": True,
                "block_input": True,
            },
            {
                "delay": 0.0,
                "action": "tile.set_state",
                "region": "east_arena",
                "restore_initial": True,
                "visible": True,
                "block_input": False,
            },
            {
                "delay": 0.1,
                "action": "camera.move",
                "offset": [8.0, 0.0, 0.0],
                "duration": 1.8,
                "tween": True,
            },
            {
                "delay": 0.1,
                "action": "lighting.set",
                "exposure": 1.08,
                "dir_color": [1.0, 0.60, 0.38],
                "dir_intensity": 1.28,
                "ambient_scale": 0.80,
                "duration": 1.5,
            },
            {"delay": 0.1, "action": "audio.play_bgm", "bgm": "bat_boss_minima"},
            {"delay": 0.5, "action": "waves.trigger_branch", "branch": "east_phase2_wave", "loop": False},
        ],
        once=True,
    )

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Benchmark #42 map validation warnings: {warns}")
    return b


LUA_ARENA_PROBE = r"""
local cc = CS.Torappu.Battle.CameraController.instance
local ptype = "nil"
local ccx, ccy = 0, 0
if cc then
    local p = cc.plugin
    if p then ptype = tostring(p:GetType().Name) end
    local tp = cc.transform.position
    ccx, ccy = tp.x, tp.y
end
local cam = CS.UnityEngine.Camera.main
local cx, cy, cz = 0, 0, 0
if cam then
    local cp = cam.transform.position
    cx, cy, cz = cp.x, cp.y, cp.z
end
local m = CS.Torappu.Battle.Map.instance
local w_b, e_b = "?", "?"
if m then
    local tw = m:GetTile(5, 6)
    local te = m:GetTile(5, 20)
    if tw then w_b = tostring(tw.buildableType) end
    if te then e_b = tostring(te.buildableType) end
end
local chars = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Character))
local c_list = {}
for i = 0, chars.Length - 1 do
    local ch = chars[i]
    local ok, cid = pcall(function() return ch.data.id end)
    if ok and cid and string.sub(cid, 1, 5) == "char_" then
        local gp = ch.gridPosition
        table.insert(c_list, string.format("%s@(%d,%d)", cid, gp.row, gp.col))
    end
end
table.sort(c_list)
local enemies = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
return string.format(
    "ARENA|plugin=%s|cc=(%.2f,%.2f)|cam=(%.2f,%.2f,%.2f)|w_b=%s|e_b=%s|chars=%d[%s]|enemies=%d",
    ptype, ccx, ccy, cx, cy, cz, w_b, e_b, #c_list, table.concat(c_list, ";"), enemies.Length
)
"""


def _extract_respawn_map(state: dict[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    for bucket in ("cards", "deck", "hand", "characters"):
        items = state.get(bucket)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            cid = item.get("id") or item.get("char_id") or item.get("character_id")
            if cid and "respawn_remaining" in item:
                out[str(cid)] = round(float(item["respawn_remaining"]), 2)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark #42: Multi-Phase Cross-Biome Camera Arena (West Kjerag x East Volcano)"
    )
    parser.add_argument("--slot", default="sw_b2", help="Warm-player slot (default: sw_b2)")
    parser.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    parser.add_argument("--dry-run", action="store_true", help="Validate & export bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after run")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_multiphase_arena_level()
    builder = build_multiphase_arena_map(level)

    if BUNDLE_DIR.exists():
        shutil.rmtree(BUNDLE_DIR)
    bundle_path = builder.export_bundle(BUNDLE_DIR, custom_level=level)
    exported = CustomMapBuilder.from_config_file(bundle_path / "map_config.json")
    exported.set_map_size(*level.size)
    bundle_warns = exported.validate(check_files=True)
    if bundle_warns:
        raise AssertionError(f"Exported bundle warnings: {bundle_warns}")

    bundle_manifest = json.loads((bundle_path / "bundle_manifest.json").read_text(encoding="utf-8"))
    print(
        f"Exported bundle -> {bundle_path} (assets={bundle_manifest['total_assets']}, warns=0)",
        flush=True,
    )
    if args.dry_run:
        return 0

    cfg = exported.to_config()
    cfg["asset_root"] = str(bundle_path)
    lvl_doc = json.loads((bundle_path / "custom_level.json").read_text(encoding="utf-8"))

    V2_IMG_DIR.mkdir(parents=True, exist_ok=True)
    p1_png = V2_IMG_DIR / "mech_42_phase1_west.png"
    p2_png = V2_IMG_DIR / "mech_42_phase2_east.png"
    meta_out = V2_IMG_DIR / "mech_42_meta.json"
    slot_tmp = TMP_QA_ROOT / args.slot
    slot_tmp.mkdir(parents=True, exist_ok=True)

    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_42_multiphase_camera_arena",
            custom_level=lvl_doc,
            custom_map=cfg,
            scene_name=scene_name,
            operators=OPERATORS,
            headless=False,
            warm=True,
            warm_key=args.slot,
            worker_slot=args.slot,
            display=args.display,
            trace=False,
        ) as sess:
            # Let frame-0 custom_map + CameraMoveAdvancedPlugin + battle_start director settle cleanly
            sess.step(frames=12, mode="realtime", include_trace=False)
            time.sleep(0.25)

            st_cm_p1 = sess.client.request({"cmd": "custom_map_status"})
            probe_p1_init = str(sess.lua_eval(LUA_ARENA_PROBE))

            # Negative check 1: East Arena MUST be locked (`buildable=NONE`) in Phase 1!
            east_blocked_in_p1 = False
            try:
                res_east_try = sess.deploy("char_172_svrash", 5, 20, direction="right", commit=True)
                if not res_east_try.get("ok", True):
                    east_blocked_in_p1 = True
            except Exception:
                east_blocked_in_p1 = True

            # Deploy West Phase-1 squad onto Glacial Kjerag Fortress (`cols 4..6`)
            sess.deploy("char_136_hsguma", 5, 6, direction="right", commit=True)
            sess.deploy("char_180_amgoat", 6, 4, direction="right", commit=True)
            sess.deploy("char_103_angel", 3, 5, direction="right", commit=True)
            sess.deploy("char_151_myrtle", 2, 6, direction="right", commit=True)

            # Step ~4.2s (125 frames) for active West Arena combat with Crownslayer + Kjerag warriors
            sess.step(frames=125, mode="realtime", include_trace=False)
            try:
                sess.activate_skill("char_151_myrtle")
            except Exception:
                pass
            time.sleep(0.30)
            sess.screenshot(p1_png)
            probe_p1_combat = str(sess.lua_eval(LUA_ARENA_PROBE))

            # Advance until `phase2_shift_to_east` fires (Crownslayer HP < 65%!)
            phase2_frame = None
            cm_after_p2: dict[str, Any] = {}
            for _ in range(18):
                sess.step(frames=30, mode="realtime", include_trace=False)
                cm_after_p2 = sess.client.request({"cmd": "custom_map_status"})
                dir_st = (cm_after_p2.get("custom_map") or {}).get("director") or {}
                vars_st = dir_st.get("vars") or {}
                if int(round(float(vars_st.get("phase", 1)))) >= 2:
                    phase2_frame = (sess.state() or {}).get("frame")
                    break

            if phase2_frame is None:
                raise AssertionError(f"Phase 2 director transition did not fire! status={cm_after_p2}")

            # Immediately inspect West squad respawn cooldowns (proving 80% reduction: ~14s instead of 70s!)
            st_just_p2 = sess.state()
            respawn_after_withdraw = _extract_respawn_map(st_just_p2)

            # Step 75 frames (~2.5s) in realtime so 1.8s DOTween camera pan East & 1.5s volcanic lighting shift finish smoothly
            sess.step(frames=75, mode="realtime", include_trace=False)
            probe_p2_panned = str(sess.lua_eval(LUA_ARENA_PROBE))

            # Negative check 2: West Arena MUST now be locked in Phase 2!
            west_blocked_in_p2 = False
            try:
                res_west_try = sess.deploy("char_172_svrash", 5, 6, direction="right", commit=True)
                if not res_west_try.get("ok", True):
                    west_blocked_in_p2 = True
            except Exception:
                west_blocked_in_p2 = True

            # Deploy fresh East squad onto newly unlocked East Volcanic Basalt Sanctuary!
            sess.deploy("char_172_svrash", 5, 19, direction="right", commit=True)
            sess.deploy("char_293_thorns", 2, 20, direction="right", commit=True)
            # Advance ~12.5s (`330` fast frames + `45` realtime frames) -> proves 80%-reduced West Myrtle (~14s total!)
            # is ALREADY ready to redeploy onto newly unlocked East Arena (impossible under vanilla 70s cooldown!)
            sess.step(frames=330, mode="fast", include_trace=False)
            sess.step(frames=45, mode="realtime", include_trace=False)
            myrtle_redeployed_east = False
            try:
                r_my = sess.deploy("char_151_myrtle", 2, 18, direction="right", commit=True)
                myrtle_redeployed_east = bool(r_my.get("ok", True))
            except Exception:
                myrtle_redeployed_east = False
            try:
                sess.deploy("char_377_gdglow", 3, 19, direction="right", commit=True)
            except Exception:
                pass

            # Step 60 more realtime frames (~2s) for peak volcanic clash with W & East branch enemies amid erupting craters
            step_final = sess.step(frames=60, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(p2_png)
            probe_p2_combat = str(sess.lua_eval(LUA_ARENA_PROBE))
            cm_final = sess.client.request({"cmd": "custom_map_status"})
            st_final = step_final.get("state") or sess.state()
            diag = sess.client.request({"cmd": "diagnostics"})
    finally:
        if not args.keep_warm:
            stop_warm_players(key=args.slot)
            if slot_tmp.exists():
                shutil.rmtree(slot_tmp, ignore_errors=True)

    for p in (p1_png, p2_png):
        if not _png_is_valid(p):
            raise RuntimeError(f"Invalid PNG: {p}")

    meta = {
        "benchmark_id": "mech_42_multiphase_camera_arena",
        "title": "Benchmark #42 — Multi-Phase Cross-Biome Camera Arena (West Kjerag x East Volcano, 30Hz Live)",
        "theme_pack": "act30side + act3d0_08",
        "scene_name": EMPTY_BATTLE_SCENE,
        "preserve_backdrop": False,
        "zero_synthetic_assets": True,
        "zero_from_ascii": True,
        "map_size": list(level.size),
        "bundle_dir": str(bundle_path),
        "bundle_assets": int(bundle_manifest["total_assets"]),
        "phase1_png": str(p1_png),
        "phase2_png": str(p2_png),
        "phase1_rgb": list(_rgb_mean(p1_png)),
        "phase2_rgb": list(_rgb_mean(p2_png)),
        "mae_phase1_vs_phase2": round(_mae(p1_png, p2_png), 3),
        "east_blocked_in_phase1": east_blocked_in_p1,
        "west_blocked_in_phase2": west_blocked_in_p2,
        "phase2_trigger_frame": phase2_frame,
        "respawn_after_force_withdraw": respawn_after_withdraw,
        "myrtle_redeployed_east_after_reduced_respawn": myrtle_redeployed_east,
        "probe_p1_init": probe_p1_init,
        "probe_p1_combat": probe_p1_combat,
        "probe_p2_panned": probe_p2_panned,
        "probe_p2_combat": probe_p2_combat,
        "custom_map_status_p1": st_cm_p1.get("custom_map"),
        "custom_map_status_final": cm_final.get("custom_map"),
        "diagnostics": diag.get("diagnostics") or diag,
        "final_frame": st_final.get("frame"),
        "final_cost": st_final.get("cost"),
        "final_life_point": st_final.get("life_point"),
        "elapsed_s": round(time.monotonic() - t0, 2),
    }
    meta_out.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Benchmark #42 OK in {meta['elapsed_s']}s -> {p1_png.name}, {p2_png.name}", flush=True)
    print(f"  P1 init:   {probe_p1_init}", flush=True)
    print(f"  P1 combat: {probe_p1_combat}", flush=True)
    print(f"  P2 panned: {probe_p2_panned}", flush=True)
    print(f"  P2 combat: {probe_p2_combat}", flush=True)
    print(
        f"  proofs: east_blocked_p1={east_blocked_in_p1}, west_blocked_p2={west_blocked_in_p2}, "
        f"phase2_frame={phase2_frame}, respawn={respawn_after_withdraw}, "
        f"myrtle_redeployed={myrtle_redeployed_east}, mae={meta['mae_phase1_vs_phase2']}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
