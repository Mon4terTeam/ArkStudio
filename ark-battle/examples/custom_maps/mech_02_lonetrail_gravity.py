#!/usr/bin/env python3
"""Benchmark #2: act25side Lonetrail Gravity Inversion & Rolling Planetary Boulders (Tier 1).

Zero-donor 12x8 arena authored purely via structured `CustomLevelBuilder` +
`CustomMapBuilder.from_theme_pack("act25side", mode="standalone")` +
`apply_theme_mechanics("act25side", lvl)` (ZERO `from_ascii`, `preserve_backdrop=False`):

  - Activates official `env_006_act25side_extra` (`Act25SideExtraManager`) + map tag
    `act25side_extra` via `apply_theme_mechanics("act25side", lvl)`
  - Predefined gravity controller `trap_121_gractrl` initialized to `DOWN` (`2`),
    pinning two `enemy_1334_ristar` ("行星碎屑") planetary boulders at the South end
    of twin `tile_ristar_road` / `tile_ristar_road_forbidden` tracks (`col=5` & `col=8`)
  - Twin `tile_grvtybtn` 3-part official 3D Lonetrail Attitude Switch plates
    (copper-amber 3D `"UP — ATTITUDE SWITCH"` at `(4, 2)` & mint-teal 3D `"DOWN — ATTITUDE SWITCH"`
    at `(3, 2)` from `act25side`): deploying `char_136_hsguma` (block=3 >= 1) onto the UP plate
    flips gravity NORTH (`0`), launching both planetary boulders up the tracks to smash Rhine troops!

Outputs (under `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/`):
  - `mech_02_gravity_pre.png`   (boulders pinned South under DOWN gravity)
  - `mech_02_gravity_live.png`  (Hoshiguma triggers UP gravity plate; boulders roll NORTH!)
  - `mech_02_meta.json`         (exact 30Hz boulder coordinates before/after + gravity flip proof)
  - Portable bundle: `ark-battle/exports/custom_map_bundles/mech_02_lonetrail_gravity/`

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_02_lonetrail_gravity.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_02_lonetrail_gravity.py --slot sw_mech1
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
BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_02_lonetrail_gravity").resolve()

OPERATORS: list[dict[str, Any]] = [
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
]

WAIT_FOREVER_CP: dict[str, Any] = {
    "type": 1,  # WAIT_FOR_SECONDS
    "time": 999.0,
    "position": {"row": 0, "col": 0},
    "reachOffset": {"x": 0.0, "y": 0.0},
    "randomizeReachOffset": False,
    "reachDistance": 0.0,
}


def build_lonetrail_level() -> CustomLevelBuilder:
    """Author a 12x8 Lonetrail gravity & rolling-boulder arena via structured SDK calls."""
    lvl = CustomLevelBuilder(
        12,
        8,
        default_tile="tile_road",
        level_id="Custom/mech_02_lonetrail_gravity",
        initial_cost=60,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=250202,
    )

    # Outer lab wall perimeter & sniper observation decks
    lvl.fill_rect(7, 1, 7, 10, "tile_wall")
    lvl.fill_rect(0, 1, 0, 10, "tile_wall")
    for r in range(8):
        lvl.set_tile(r, 0, "tile_forbidden")
        lvl.set_tile(r, 11, "tile_forbidden")

    # Lab highland consoles separating the gravity-button bay and boulder tracks
    lvl.fill_rect(6, 1, 6, 3, "tile_wall")
    lvl.fill_rect(1, 1, 1, 3, "tile_wall")
    lvl.fill_rect(3, 6, 4, 7, "tile_wall")
    lvl.fill_rect(3, 9, 4, 9, "tile_wall")

    # Twin North-South planetary boulder tracks (cols 5 & 8, rows 1..6)
    for col in (5, 8):
        for r in range(1, 7):
            # Middle rows (3..4) deployable `tile_ristar_road`, ends `tile_ristar_road_forbidden`
            tk = "tile_ristar_road" if r in (3, 4) else "tile_ristar_road_forbidden"
            lvl.set_functional_tile(r, col, tk)

    # Twin gravity pressure plates (`tile_grvtybtn`) in the accessible West control bay:
    #   (4, 2) -> flips gravity UP (source_direction=0.0)
    #   (3, 2) -> flips gravity DOWN (source_direction=2.0)
    lvl.set_functional_tile(
        4,
        2,
        "tile_grvtybtn",
        blackboard=[
            {"key": "source_direction", "value": 0.0, "valueStr": None},
            {"key": "activate_block_cnt", "value": 1.0, "valueStr": None},
        ],
    )
    lvl.set_functional_tile(
        3,
        2,
        "tile_grvtybtn",
        blackboard=[
            {"key": "source_direction", "value": 2.0, "valueStr": None},
            {"key": "activate_block_cnt", "value": 1.0, "valueStr": None},
        ],
    )

    # Predefined gravity controller (`trap_121_gractrl`) initialized to DOWN (direction=2)
    lvl.add_trap("trap_121_gractrl", 0, 0, direction="DOWN")

    # East enemy entry portals & West lab defense gate
    lvl.set_tile(5, 11, "tile_start")
    lvl.set_tile(2, 11, "tile_start")
    lvl.set_tile(4, 0, "tile_end")

    # Routes 0 & 1: Planetary boulders (`enemy_1334_ristar`) spawned at SOUTH ends (1,5) & (1,8)
    # with WAIT_FOR_SECONDS(999) so gravity inversion drives their movement along cols 5 & 8!
    r_boulder_w = lvl.add_route((1, 5), (6, 5), checkpoints=[WAIT_FOREVER_CP], auto_bfs=False)
    r_boulder_e = lvl.add_route((1, 8), (6, 8), checkpoints=[WAIT_FOREVER_CP], auto_bfs=False)
    # Routes 2 & 3: Rhine Lab enemy troops marching across BOTH boulder tracks toward West gate
    r_north = lvl.add_route((5, 11), (4, 0), checkpoints=[(5, 8), (5, 5), (5, 3), (4, 3), (4, 1)])
    r_south = lvl.add_route((2, 11), (4, 0), checkpoints=[(2, 8), (2, 5), (2, 3), (4, 3), (4, 1)])

    lvl.add_wave_action(
        "SPAWN",
        key="enemy_1334_ristar",
        route_index=r_boulder_w,
        pre_delay=0.0,
        count=1,
        dont_block_wave=True,
    )
    lvl.add_wave_action(
        "SPAWN",
        key="enemy_1334_ristar",
        route_index=r_boulder_e,
        pre_delay=0.0,
        count=1,
        dont_block_wave=True,
    )
    lvl.add_spawn("enemy_1326_cbagen", count=4, pre_delay=1.6, interval=1.8, route_index=r_north)
    lvl.add_spawn("enemy_1325_cbgpro", count=4, pre_delay=1.8, interval=1.6, route_index=r_south)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"Benchmark #2 level validation failed: {warns}")
    return lvl


def build_lonetrail_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build Lonetrail Rhine Lab arena with `apply_theme_mechanics('act25side', level)`."""
    w, h = level.size
    b = (
        CustomMapBuilder.from_theme_pack("act25side", mode="standalone", map_size=(w, h))
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.10, 0.14, 0.22])
        .set_albedo_gain(1.06)
    )
    # Injects env_006_act25side_extra + map tag 'act25side_extra' onto level!
    b.apply_theme_mechanics("act25side", level)
    # Attach verbatim 3-part official 3D Lonetrail Attitude Switch assembly onto tile_grvtybtn!
    b.enable_functional_tile_fallbacks(level, style_mode="auto")

    # Match real CW-8: (4,2) is copper-amber "UP — ATTITUDE SWITCH", (3,2) is mint-teal "DOWN — ATTITUDE SWITCH"
    act25_dir = ARK_BATTLE_ROOT / "state/theme_packs/act25side"
    down_patch = act25_dir / "props/s_patch87_down_0be7f9c69b.arkm"
    down_btn = act25_dir / "tiles/s_playground_button_down_e07d11a2fa.arkm"
    grv_style = copy.deepcopy(b._cfg.get("tile_key_styles", {}).get("tile_grvtybtn") or {})
    if down_patch.is_file() and down_btn.is_file() and grv_style.get("mesh_variants") and grv_style.get("overlay_mesh"):
        down_overlay = copy.deepcopy(grv_style["overlay_mesh"])
        down_overlay["mesh_path"] = "props/s_patch87_down_0be7f9c69b.arkm"
        b.brush_cell(
            3,
            2,
            mesh=copy.deepcopy(grv_style["mesh_variants"][0]),
            overlay_mesh=down_overlay,
            hide_base_surface=True,
        )
        for pr in b._cfg.get("props") or []:
            if pr.get("row") == 3 and pr.get("col") == 2 and "button_up" in str(pr.get("mesh_path", "")):
                pr["name"] = "act25side_s_playground_button_down_e07d11a2fa"
                pr["mesh_path"] = "tiles/s_playground_button_down_e07d11a2fa.arkm"

    # Crisp Rhine Lab sci-fi lighting with subtle amber track beacons
    b.apply_mood_preset("sci_fi_lab")
    b.apply_shadow_profile("enclosed_interior")
    b.set_exposure(1.16)
    b.set_ambient(
        sky=[0.46, 0.56, 0.72],
        equator=[0.36, 0.42, 0.54],
        ground=[0.22, 0.26, 0.34],
    )
    b.set_sun(
        euler_deg=[38.0, -32.0, -14.0],
        color=[0.94, 0.96, 1.0],
        intensity=1.08,
        cast_shadows=True,
        shadow_strength=0.40,
    )
    b.add_overhead_panel(
        1, 5, 6, 5, color=[0.30, 0.84, 1.0], intensity=2.0, range_=6.0, height=2.2, name="track_w_panel"
    )
    b.add_overhead_panel(
        1, 8, 6, 8, color=[0.30, 0.84, 1.0], intensity=2.0, range_=6.0, height=2.2, name="track_e_panel"
    )
    b.add_lamp_at_tile(
        3.5, 2.0, color=[1.0, 0.76, 0.32], intensity=3.2, range_=5.0, height=1.8, kind="point", name="btn_bay_lamp"
    )

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Benchmark #2 map validation warnings: {warns}")
    return b


LUA_GRAVITY_PROBE = """
local out = {}
local enemies = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
for i = 0, enemies.Length - 1 do
    local e = enemies[i]
    local ok, key = pcall(function() return e.data.key end)
    if ok and key == "enemy_1334_ristar" then
        local p = e.transform.position
        local gp = e.gridPosition
        table.insert(out, string.format("ristar@(%d,%d)[%.2f,%.2f,%.2f]", gp.row, gp.col, p.x, p.y, p.z))
    end
end
local traps = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Trap))
for i = 0, traps.Length - 1 do
    local t = traps[i]
    local ok, tid = pcall(function() return t.data.id end)
    if ok and tid == "trap_121_gractrl" then
        table.insert(out, string.format("gractrl_dir=%s", tostring(t.direction)))
    end
end
return table.concat(out, " | ")
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #2: act25side Lonetrail Gravity & Rolling Boulders")
    parser.add_argument("--slot", default="sw_mech1", help="Warm-player slot (default: sw_mech1)")
    parser.add_argument("--dry-run", action="store_true", help="Validate & export bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after run")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_lonetrail_level()
    builder = build_lonetrail_map(level)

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
    pre_png = V2_IMG_DIR / "mech_02_gravity_pre.png"
    live_png = V2_IMG_DIR / "mech_02_gravity_live.png"
    meta_out = V2_IMG_DIR / "mech_02_meta.json"
    slot_tmp = TMP_QA_ROOT / args.slot
    slot_tmp.mkdir(parents=True, exist_ok=True)
    pre_rebuild = slot_tmp / "mech02_pre_rebuild.png"

    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_02_lonetrail_gravity",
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

            # 1. Step until BOTH planetary boulders spawn & settle at SOUTH end (1,5) & (1,8) under DOWN gravity
            probe_pre = ""
            for _ in range(10):
                sess.step(frames=15, mode="realtime", include_trace=False)
                probe_pre = str(sess.lua_eval(LUA_GRAVITY_PROBE))
                if probe_pre.count("ristar@") >= 2:
                    break
            _settle_and_snap(sess, pre_png, pre_rebuild, frames=12)
            probe_pre = str(sess.lua_eval(LUA_GRAVITY_PROBE))

            # 2. Deploy Hoshiguma onto UP gravity button (4, 2) + Eyja on (6, 3) to flip gravity NORTH!
            sess.deploy("char_136_hsguma", 4, 2, direction="right", commit=True)
            sess.deploy("char_180_amgoat", 6, 3, direction="right", commit=True)
            sess.step(frames=18, mode="realtime", include_trace=False)
            probe_mid = str(sess.lua_eval(LUA_GRAVITY_PROBE))
            step_res = sess.step(frames=132, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(live_png)
            probe_live = str(sess.lua_eval(LUA_GRAVITY_PROBE))
            st_live = step_res.get("state") or sess.state()
    finally:
        if not args.keep_warm:
            stop_warm_players(key=args.slot)
            if slot_tmp.exists():
                shutil.rmtree(slot_tmp, ignore_errors=True)

    for p in (pre_png, live_png):
        if not _png_is_valid(p):
            raise RuntimeError(f"Invalid PNG: {p}")

    meta = {
        "benchmark_id": "mech_02_lonetrail_gravity",
        "title": "Benchmark #2 — act25side Lonetrail Gravity Inversion & Rolling Planetary Boulders (Tier 1)",
        "tier": 1,
        "theme_visuals": "act25side",
        "theme_mechanics": ["act25side"],
        "env_systems": ["env_006_act25side_extra"],
        "map_tags": ["act25side_extra"],
        "grid_size": list(level.size),
        "functional_elements": {
            "tiles": ["tile_grvtybtn", "tile_ristar_road", "tile_ristar_road_forbidden"],
            "traps": ["trap_121_gractrl"],
            "enemies": ["enemy_1334_ristar", "enemy_1326_cbagen", "enemy_1325_cbgpro"],
        },
        "pre_image": "images/mech_02_gravity_pre.png",
        "live_image": "images/mech_02_gravity_live.png",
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
        "gravity_30hz_telemetry": {
            "frame_live": st_live.get("frame"),
            "probe_before_flip": probe_pre,
            "probe_mid_roll": probe_mid,
            "probe_after_flip": probe_live,
            "trigger_deploy": {"operator": "char_136_hsguma", "pos": [4, 2], "tile": "tile_grvtybtn (UP=0)"},
        },
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }
    meta_out.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"DONE Benchmark #2 ({meta['elapsed_seconds']}s): PRE={meta['pre_rgb_mean']} LIVE={meta['live_rgb_mean']} "
        f"errs={meta['runtime']['errors']}\n  BEFORE: {probe_pre}\n  MID:    {probe_mid}\n  AFTER:  {probe_live}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
