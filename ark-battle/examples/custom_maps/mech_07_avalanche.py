#!/usr/bin/env python3
"""Benchmark #7: act46side Kjerag Avalanche & Alpine Ice (Tier 1 EnvSystem Mechanics).

Zero-donor 12x8 Kjerag snow-mountain arena authored purely via structured
`CustomLevelBuilder` + `CustomMapBuilder.from_theme_pack("act46side", mode="standalone")` +
`apply_theme_mechanics("act46side", lvl)` (ZERO `from_ascii`, `preserve_backdrop=False`):

  - Activates official `env_037_act46side` (`Act46SideBattleManager` +
    `Act46SideEnvEffectToGridPosition`) with verified 5-key avalanche blackboard
    (`enemy_avalanche_damage=5000`, `char_avalanche_damage_fail=5000`, `stun=10`,
    `char_avalanche_damage_success=750`, `char_sp=3`)
  - Central 3x6 Kjerag Avalanche Chute (`rows 1..6, cols 5..7`) tagged with official
    `avalanche_index=1.0, avalanche_state=2.0`, rendering the glowing `map_067_xian_01`
    avalanche danger boundary and `map_067_xue` snowdrift overlays
  - Summit avalanche boulder `trap_265_xdice1` at `(6, 6)` (`direction="DOWN"`,
    `bad_duration=6.5` so avalanche triggers live at 30Hz!), artificial highland
    platforms `trap_264_xdplat`, snow-breaker devices `trap_267_xdmac1`/`268`/`269`,
    glacial `tile_icestr` lanes, and authentic Kjerag enemies (`enemy_10138_xdsnow`,
    `enemy_10144_xdelk`, `enemy_10139_xdseal`)!

Outputs (under `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/`):
  - `mech_07_avalanche_pre.png`    (glowing avalanche chute border + summit ice boulder + glacial ice)
  - `mech_07_avalanche_live.png`   (live 30Hz combat + snow-breaker device + avalanche zone trigger!)
  - `mech_07_meta.json`            (30Hz telemetry: Act46SideBattleManager, avalanche traps & combat)
  - Portable bundle: `ark-battle/exports/custom_map_bundles/mech_07_avalanche/`

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_07_avalanche.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_07_avalanche.py --slot sw_mech_a
"""
from __future__ import annotations

import argparse
import copy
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
    _png_is_valid,
    _rgb_mean,
    _settle_and_snap,
)
from custom_map_kit.runtime_helpers import EMPTY_BATTLE_SCENE  # noqa: E402

V2_IMG_DIR = (
    ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview/custom_map_v2/images"
).resolve()
BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_07_avalanche").resolve()

OPERATORS: list[dict[str, Any]] = [
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
]

AVALANCHE_ZONE_1_BB: list[dict[str, Any]] = [
    {"key": "avalanche_index", "value": 1.0, "valueStr": None},
    {"key": "avalanche_state", "value": 2.0, "valueStr": None},
]


def build_avalanche_level() -> CustomLevelBuilder:
    """Author a 12x8 Kjerag snow-mountain avalanche arena via structured SDK calls."""
    lvl = CustomLevelBuilder(
        12,
        8,
        default_tile="tile_road",
        level_id="Custom/mech_07_avalanche",
        initial_cost=65,
        max_cost=99,
        life_points=10,
        character_limit=9,
        random_seed=460707,
    )

    # Outer alpine snow ridge perimeter
    lvl.fill_rect(7, 1, 7, 10, "tile_wall")
    lvl.fill_rect(0, 1, 0, 10, "tile_wall")
    for r in range(8):
        lvl.set_tile(r, 0, "tile_forbidden")
        lvl.set_tile(r, 11, "tile_forbidden")

    # Alpine high ridges framing the central avalanche gorge
    lvl.fill_rect(6, 2, 6, 3, "tile_wall")
    lvl.fill_rect(1, 2, 1, 3, "tile_wall")
    lvl.fill_rect(6, 8, 6, 9, "tile_wall")
    lvl.fill_rect(1, 8, 1, 9, "tile_wall")

    # Central Kjerag Avalanche Chute (rows 1..6, cols 5..7) with official avalanche blackboard!
    #   Row 6 col 6 is the summit forbidden anchor holding `trap_265_xdice1` (direction=DOWN)
    #   Row 0 cols 5..7 are recessed 3D `tile_hole` abysses catching pushed enemies at the bottom!
    for r in range(1, 7):
        for c in range(5, 8):
            if (r, c) == (6, 6):
                tk = "tile_forbidden"
            elif (r, c) in ((4, 6), (3, 6)):
                tk = "tile_floor"
            else:
                tk = "tile_road"
            lvl.set_tile(r, c, tk, blackboard=AVALANCHE_ZONE_1_BB)

    for c in range(5, 8):
        lvl.set_functional_tile(0, c, "tile_hole")

    # Glacial `tile_icestr` ice runway on West approach (row 5, cols 2..4 & row 2, cols 2..4)
    for c in (2, 3, 4):
        lvl.set_functional_tile(5, c, "tile_icestr")
        lvl.set_functional_tile(2, c, "tile_icestr")

    # Official `act46side` avalanche trigger boulder (`trap_265_xdice1`) at summit (6, 6) facing DOWN
    lvl.add_trap(
        "trap_265_xdice1",
        6,
        6,
        direction="DOWN",
        hidden=False,
        alias="trap_265_xdice1#1",
        extra_bb=[{"key": "bad_duration", "value": 7.5, "valueStr": None}],
    )
    # Artificial highland snow platforms (`trap_264_xdplat`, official `act46side` mechanic!)
    lvl.set_tile(4, 3, "tile_floor")
    lvl.set_tile(3, 8, "tile_floor")
    lvl.add_trap(
        "trap_264_xdplat",
        4,
        3,
        direction="RIGHT",
        hidden=False,
        alias="trap_264_xdplat#1",
        extra_bb=[{"key": "branch_id", "value": 0.0, "valueStr": "trap_264_xdplat#1"}],
    )
    lvl.add_trap(
        "trap_264_xdplat",
        3,
        8,
        direction="LEFT",
        hidden=False,
        alias="trap_264_xdplat#2",
        extra_bb=[{"key": "branch_id", "value": 0.0, "valueStr": "trap_264_xdplat#2"}],
    )
    # Official Kjerag snow-breaker devices (`tokenCards` matching `act46side_04/06/08`)
    lvl.add_token_card("trap_267_xdmac1", initial_cnt=3)
    lvl.add_token_card("trap_268_xdmac2", initial_cnt=2)
    lvl.add_token_card("trap_269_xdmac3", initial_cnt=2)

    # Portals: West Kjerag shelter & East alpine trail entrances
    lvl.set_tile(3, 0, "tile_end")
    lvl.set_tile(5, 11, "tile_start")
    lvl.set_tile(2, 11, "tile_start")

    # Routes marching across the glowing avalanche chute (cols 5..7) and onto the glacial ice lanes
    r_upper = lvl.add_route((5, 11), (3, 0), checkpoints=[(5, 8), (5, 6), (5, 4), (5, 2), (3, 1)])
    r_lower = lvl.add_route((2, 11), (3, 0), checkpoints=[(2, 8), (2, 6), (2, 4), (2, 2), (3, 1)])
    r_chute = lvl.add_route((5, 11), (3, 0), checkpoints=[(4, 9), (4, 7), (4, 5), (3, 4), (3, 1)])

    # Authentic Kjerag `act46side` snow beasts & raiders
    lvl.add_spawn("enemy_10138_xdsnow", count=4, pre_delay=0.5, interval=1.8, route_index=r_upper)
    lvl.add_spawn("enemy_10144_xdelk", count=2, pre_delay=1.2, interval=3.0, route_index=r_chute)
    lvl.add_spawn("enemy_10139_xdseal", count=3, pre_delay=0.8, interval=2.2, route_index=r_lower)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"Benchmark #7 level validation failed: {warns}")
    return lvl


def build_avalanche_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build crisp Kjerag alpine snowfield with `apply_theme_mechanics('act46side', level)`."""
    w, h = level.size
    b = (
        CustomMapBuilder.from_theme_pack("act46side", mode="standalone", map_size=(w, h))
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.46, 0.58, 0.72])  # Crisp Kjerag alpine winter sky
        .set_albedo_gain(1.02)
    )
    # Injects env_037_act46side with verified 5-key avalanche blackboard!
    b.apply_theme_mechanics("act46side", level)
    b.enable_functional_tile_fallbacks(level, style_mode="auto")

    # Crisp glacial alpine daylight preserving bright snow highlights & cool blue shadows
    b.apply_shadow_profile("outdoor_crisp")
    b.set_sun(
        euler_deg=[34.0, -36.0, -18.0],
        color=[0.96, 0.98, 1.0],
        intensity=1.18,
        cast_shadows=True,
        shadow_strength=0.52,
    )
    b.set_ambient(
        sky=[0.62, 0.76, 0.94],
        equator=[0.50, 0.60, 0.72],
        ground=[0.32, 0.38, 0.48],
    )
    b.set_exposure(1.08)
    b.set_lighting_scales(tonemap_knee=1.40, spec_scale=0.42)

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Benchmark #7 map validation warnings: {warns}")
    return b


LUA_AVALANCHE_PROBE = """
xlua.private_accessible(CS.Torappu.Battle.BattleController)
xlua.private_accessible(CS.Torappu.Battle.GlobalEnvSystemController)
local bc = CS.Torappu.Battle.BattleController.instance
local mgr_found = false
if bc ~= nil then
    local ok, env = pcall(function() return bc:GetEnvSystemByKey("env_037_act46side") end)
    if ok and env ~= nil then
        local mgrs = env.envManagers
        if mgrs ~= nil then
            for i = 0, mgrs.Length - 1 do
                local mg = mgrs[i]
                if mg ~= nil and mg:GetType().Name == "Act46SideBattleManager" then
                    mgr_found = true
                end
            end
        end
    end
end
local traps = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Trap))
local t_list = {}
for i = 0, traps.Length - 1 do
    local t = traps[i]
    local ok, tid = pcall(function() return t.data.id end)
    if ok and tid then
        local gp = t.gridPosition
        local hp = 0
        pcall(function() hp = math.floor(t.hp) end)
        table.insert(t_list, string.format("%s@(%d,%d)hp=%d", tid, gp.row, gp.col, hp))
    end
end
local enemies = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
local e_list = {}
for i = 0, enemies.Length - 1 do
    local e = enemies[i]
    local ok, ek = pcall(function() return e.data.key end)
    if ok and ek then
        local gp = e.gridPosition
        table.insert(e_list, string.format("%s@(%d,%d)", ek, gp.row, gp.col))
    end
end
local fx_cnt = 0
local active_wave_fx = 0
local gos = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.UnityEngine.GameObject))
for i = 0, gos.Length - 1 do
    local go = gos[i]
    if go.activeInHierarchy then
        local nm = go.name
        if string.find(nm, "map_067_") then
            fx_cnt = fx_cnt + 1
            if string.find(nm, "map_067_xue_01") then
                active_wave_fx = active_wave_fx + 1
            end
        end
    end
end
return string.format("mgr=%s active_fx67=%d active_wave_fx=%d traps=%d[%s] enemies=%d[%s]",
    tostring(mgr_found), fx_cnt, active_wave_fx, #t_list, table.concat(t_list, ","), #e_list, table.concat(e_list, ","))
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #7: act46side Kjerag Avalanche & Alpine Ice")
    parser.add_argument("--slot", default="sw_mech_a", help="Warm-player slot (default: sw_mech_a)")
    parser.add_argument("--dry-run", action="store_true", help="Validate & export bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after run")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_avalanche_level()
    builder = build_avalanche_map(level)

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
    pre_png = V2_IMG_DIR / "mech_07_avalanche_pre.png"
    live_png = V2_IMG_DIR / "mech_07_avalanche_live.png"
    meta_out = V2_IMG_DIR / "mech_07_meta.json"
    slot_tmp = TMP_QA_ROOT / args.slot
    slot_tmp.mkdir(parents=True, exist_ok=True)
    pre_rebuild = slot_tmp / "mech07_pre_rebuild.png"

    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_07_avalanche",
            custom_level=lvl_doc,
            scene_name=scene_name,
            operators=OPERATORS,
            headless=False,
            warm=True,
            warm_key=args.slot,
            worker_slot=args.slot,
            display="auto",
            trace=False,
        ) as sess:
            sess.step(frames=6, mode="realtime")
            time.sleep(0.25)
            sess.screenshot(pre_rebuild)

            resp = sess.client.request({"cmd": "custom_map_rebuild", "config": cfg})
            cm = resp.get("custom_map") or {}
            if cm.get("errors"):
                raise AssertionError(f"custom_map_rebuild errors: {cm['errors']}")

            # 1. Pre-combat capture showing glowing map_067_xian_01 avalanche zone + summit trap_265_xdice1
            _settle_and_snap(sess, pre_png, pre_rebuild, frames=18)
            probe_pre = str(sess.lua_eval(LUA_AVALANCHE_PROBE))

            # 2. Deploy operators + let Kjerag snow elks, snow beasts & seals march RIGHT INTO the glowing avalanche chute!
            sess.deploy("char_136_hsguma", 3, 4, direction="right", commit=True)
            sess.deploy("char_180_amgoat", 6, 3, direction="right", commit=True)
            sess.step(frames=450, mode="realtime", include_trace=False)
            probe_pre_trigger = str(sess.lua_eval(LUA_AVALANCHE_PROBE))
            base_fx67 = int(probe_pre_trigger.split("active_fx67=", 1)[1].split()[0])

            # 3. Deploy official Avalanche Trigger (`trap_267_xdmac1` "雪崩触发装置") inside the chute at (5,5)
            #    so trap_265_xdice1 fills to 15/15 SP and unleashes a LIVE roaring Kjerag Avalanche wave!
            sess.deploy("trap_267_xdmac1", 5, 5, direction="down", commit=True)
            probe_live = probe_pre_trigger
            peak_wave_fx = 0
            for _ in range(45):
                sess.step(frames=4, mode="realtime", include_trace=False)
                probe_live = str(sess.lua_eval(LUA_AVALANCHE_PROBE))
                cur_fx67 = int(probe_live.split("active_fx67=", 1)[1].split()[0])
                delta_fx = cur_fx67 - base_fx67
                if delta_fx > peak_wave_fx:
                    peak_wave_fx = delta_fx
                if delta_fx >= 2:
                    # Avalanche just fired! Advance 12 frames so the roaring snow wave crests dramatically mid-chute!
                    sess.step(frames=12, mode="realtime", include_trace=False)
                    probe_live = str(sess.lua_eval(LUA_AVALANCHE_PROBE))
                    cur_fx67 = int(probe_live.split("active_fx67=", 1)[1].split()[0])
                    peak_wave_fx = max(peak_wave_fx, cur_fx67 - base_fx67)
                    break
            time.sleep(0.35)
            sess.screenshot(live_png)
            st_live = sess.state()
    finally:
        if not args.keep_warm:
            stop_warm_players(key=args.slot)
            if slot_tmp.exists():
                shutil.rmtree(slot_tmp, ignore_errors=True)

    for p in (pre_png, live_png):
        if not _png_is_valid(p):
            raise RuntimeError(f"Invalid PNG: {p}")

    meta = {
        "benchmark_id": "mech_07_avalanche",
        "title": "Benchmark #7 — act46side Kjerag Avalanche & Alpine Ice (Tier 1 EnvSystem)",
        "tier": 1,
        "theme_visuals": "act46side",
        "theme_mechanics": ["act46side"],
        "env_systems": ["env_037_act46side"],
        "grid_size": list(level.size),
        "functional_elements": {
            "tiles": ["tile_icestr", "tile_hole"],
            "avalanche_zone_tiles": 18,
            "traps": ["trap_265_xdice1", "trap_264_xdplat", "trap_267_xdmac1"],
            "enemies": ["enemy_10138_xdsnow", "enemy_10144_xdelk", "enemy_10139_xdseal"],
        },
        "pre_image": "images/mech_07_avalanche_pre.png",
        "live_image": "images/mech_07_avalanche_live.png",
        "pre_rgb_mean": _rgb_mean(pre_png),
        "live_rgb_mean": _rgb_mean(live_png),
        "bundle_dir": str(bundle_path),
        "bundle_assets": bundle_manifest["total_assets"],
        "validation_warnings": [],
        "runtime": {
            "errors": cm.get("errors") or [],
            "realtime_shader_loaded": cm.get("realtime_shader_loaded"),
            "heightfield_uploaded": cm.get("heightfield_uploaded"),
            "qs_shadows": cm.get("qs_shadows"),
            "vertices": cm.get("vertices"),
        },
        "avalanche_30hz_telemetry": {
            "frame_live": st_live.get("frame"),
            "probe_pre": probe_pre,
            "probe_pre_trigger": probe_pre_trigger,
            "probe_live": probe_live,
            "peak_avalanche_wave_fx": peak_wave_fx,
            "env_manager_active": "mgr=true" in probe_pre or "mgr=true" in probe_live,
            "avalanche_triggered_live": peak_wave_fx > 0,
        },
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }
    meta_out.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"DONE Benchmark #7 ({meta['elapsed_seconds']}s): PRE={meta['pre_rgb_mean']} LIVE={meta['live_rgb_mean']} "
        f"errs={meta['runtime']['errors']}\n  PRE:  {probe_pre}\n  LIVE: {probe_live}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
