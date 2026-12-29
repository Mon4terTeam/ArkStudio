#!/usr/bin/env python3
"""Benchmark #1: Classic Functional Bundle (Tier 0 Zero-Donor 30Hz Verification).

Zero-donor 12x8 Laterano (`act16side`) arena authored purely through structured
`CustomLevelBuilder` + `CustomMapBuilder` v2+ (ZERO `from_ascii`, `preserve_backdrop=False`):

  - Native-effect tiles (Z-flush >= 0.004u): `tile_infection` (Originium altar),
    `tile_volcano` (Heat pump vent), `tile_corrosion` (Corrosion floor)
  - Verbatim official Arknights `overlay_mesh` floor runes (`S_patch_*` / `S_common_nopass_*`):
    `tile_healing`, `tile_defup`, `tile_bigforce`, `tile_gazebo`
  - Verbatim official 3D & overlay functional tiles (`mesh_3d` via `enable_functional_tile_fallbacks`):
    `tile_telin` <-> `tile_telout` (official yellow IN/OUT arrows + `link_portal_pair`),
    `tile_icestr` (ice runway), `tile_grass` (3D multi-blade lush grass tuft),
    `tile_reed` (3D flammable reeds), `tile_woodrd` (intact walkable wooden bridge via C++ GAP-3!),
    `tile_hole` (3D recessed concrete architectural pit shaft)
  - Official trap: `trap_001_crate`

Outputs (under `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/`):
  - `mech_01_classic_pre.png`   (clean pre-combat view of all decals/3D/native tiles)
  - `mech_01_classic_live.png`  (30Hz live combat: operator on tile_healing & tile_defup,
                                 enemies teleporting, burning on tile_infection, sliding on
                                 tile_icestr, crossing intact tile_woodrd!)
  - `mech_01_meta.json`
  - Portable bundle: `ark-battle/exports/custom_map_bundles/mech_01_classic_bundle/`

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_01_classic_bundle.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_01_classic_bundle.py --slot sw_mech1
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
BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_01_classic_bundle").resolve()

OPERATORS: list[dict[str, Any]] = [
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
]


def build_classic_level() -> CustomLevelBuilder:
    """Author a 12x8 classic functional showcase arena using structured SDK calls."""
    lvl = CustomLevelBuilder(
        12,
        8,
        default_tile="tile_road",
        level_id="Custom/mech_01_classic_bundle",
        initial_cost=60,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=160101,
    )

    # Outer North & South marble galleries + corner forbidden pedestals
    lvl.fill_rect(7, 1, 7, 10, "tile_wall")
    lvl.fill_rect(0, 1, 0, 10, "tile_wall")
    for r in range(8):
        lvl.set_tile(r, 0, "tile_forbidden")
        lvl.set_tile(r, 11, "tile_forbidden")

    # Inner elevated sniper islands framing the twin lanes (keep (4,7) open so tile_telin (5,7) is unobstructed!)
    lvl.fill_rect(6, 3, 6, 4, "tile_wall")
    lvl.fill_rect(6, 7, 6, 8, "tile_wall")
    lvl.set_tile(3, 2, "tile_wall")

    # --- 1. Native-effect tiles (Z-flush >= 0.004u) ---
    lvl.set_functional_tile(5, 9, "tile_infection")
    lvl.set_functional_tile(5, 8, "tile_infection")
    lvl.set_functional_tile(2, 6, "tile_volcano")
    lvl.set_functional_tile(2, 5, "tile_volcano")
    lvl.set_functional_tile(2, 3, "tile_corrosion")

    # --- 2. Flat-decal floor runes stamped cleanly onto Laterano marble ---
    lvl.set_functional_tile(4, 3, "tile_healing")
    lvl.set_functional_tile(6, 4, "tile_defup")
    lvl.set_functional_tile(3, 4, "tile_bigforce")
    lvl.set_functional_tile(6, 7, "tile_gazebo")

    # --- 3. Real 3D functional tiles (mesh_3d via _common_functional) ---
    # Portal pair: upper lane (5, 7) -> lower lane (2, 7)
    lvl.link_portal_pair((5, 7), (2, 7), wait_time=0.4)
    # Ice runway along upper-west lane (row 5, cols 3..5)
    for c in (3, 4, 5):
        lvl.set_functional_tile(5, c, "tile_icestr")
    # Camouflage grass & flammable reeds
    lvl.set_functional_tile(4, 2, "tile_grass")
    lvl.set_functional_tile(1, 3, "tile_grass")
    lvl.set_functional_tile(1, 6, "tile_reed")
    lvl.set_functional_tile(1, 7, "tile_reed")
    # Intact walkable wooden bridge (`tile_woodrd`, GAP-3!) spanning across real `tile_hole` pits!
    lvl.set_functional_tile(4, 5, "tile_hole")
    lvl.set_functional_tile(1, 5, "tile_hole")
    lvl.set_functional_tile(3, 5, "tile_woodrd")
    lvl.set_functional_tile(3, 6, "tile_woodrd")

    # --- 4. Official trap (`trap_001_crate`) ---
    lvl.add_trap("trap_001_crate", 4, 8, direction="LEFT")
    lvl.add_trap("trap_001_crate", 1, 9, direction="LEFT")

    # --- 5. Portals & validated 30Hz combat routes ---
    lvl.set_tile(5, 11, "tile_start")
    lvl.set_tile(3, 11, "tile_start")
    lvl.set_tile(4, 0, "tile_end")
    lvl.set_tile(2, 0, "tile_end")

    # Route 0 (Portal + Infection + Volcano): (5,11) -> tile_infection (5,9..8) -> tile_telin (5,7)
    #   -> authentic Arknights DISAPPEAR (5) -> WAIT (1) -> APPEAR_AT_POS (6) at tile_telout (2,7)
    #   -> tile_volcano (2,6..5) -> tile_corrosion (2,3) -> (2,0)
    r_portal = lvl.add_route(
        (5, 11),
        (2, 0),
        checkpoints=[
            (5, 9),
            (5, 7),  # enters tile_telin!
            {"type": 5, "time": 0.0, "position": {"row": 0, "col": 0}, "reachOffset": {"x": 0.0, "y": 0.0}, "randomizeReachOffset": False, "reachDistance": 0.0},
            {"type": 1, "time": 0.4, "position": {"row": 0, "col": 0}, "reachOffset": {"x": 0.0, "y": 0.0}, "randomizeReachOffset": False, "reachDistance": 0.0},
            {"type": 6, "time": 0.0, "position": {"row": 2, "col": 7}, "reachOffset": {"x": 0.0, "y": 0.0}, "randomizeReachOffset": False, "reachDistance": 0.0},
            (2, 5),
            (2, 2),
        ],
        auto_bfs=False,
    )
    # Route 1 (Intact tile_woodrd bridge across tile_hole pits -> tile_bigforce -> tile_healing clash!):
    #   (3,11) -> (3,8) -> (3,6..5 tile_woodrd) -> (3,4 tile_bigforce) -> (4,3 tile_healing) -> (4,0)
    r_bridge = lvl.add_route(
        (3, 11),
        (4, 0),
        checkpoints=[(3, 8), (3, 6), (3, 5), (3, 4), (4, 3), (4, 1)],
    )
    # Route 2 (Upper ice-slide sprint straight across tile_icestr 5,5..5,3!):
    r_ice = lvl.add_route(
        (5, 11),
        (4, 0),
        checkpoints=[(5, 6), (5, 3), (4, 3), (4, 1)],
    )

    lvl.add_spawn("enemy_1007_slime", count=5, pre_delay=0.0, interval=1.3, route_index=r_portal)
    lvl.add_spawn("enemy_1006_shield", count=3, pre_delay=0.0, interval=2.0, route_index=r_bridge)
    lvl.add_spawn("enemy_1007_slime", count=4, pre_delay=0.4, interval=1.4, route_index=r_ice)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"Benchmark #1 level validation failed: {warns}")
    return lvl


def build_classic_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build crisp Laterano marble arena with split flat_decal runes + mesh_3d functional fallbacks."""
    w, h = level.size
    b = (
        CustomMapBuilder.from_theme_pack("act16side", mode="standalone", map_size=(w, h))
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.38, 0.52, 0.70])
        .set_albedo_gain(1.04)
    )
    # Auto physical-form split: flat_decal runes on Laterano marble + mesh_3d portals/ice/grass/reed/woodrd!
    b.enable_functional_tile_fallbacks(level, style_mode="auto")

    # Clean distant Laterano skyline framing N/E/W
    b.clear_backdrop_ring()
    lat_defaults = json.loads(
        (ARK_BATTLE_ROOT / "state/theme_packs/act16side/defaults.json").read_text(encoding="utf-8")
    )
    for ring in lat_defaults.get("backdrop_ring") or []:
        rc = copy.deepcopy(ring)
        rc["sides"] = ["N", "E", "W"]
        rc["distance"] = 5.2
        rc["spacing"] = 6.0
        rc["z_level"] = 4.0
        rc["cast_shadows"] = False
        b.add_backdrop_ring(rc)

    b.apply_shadow_profile("outdoor_crisp")
    b.set_sun(
        euler_deg=[36.0, -34.0, -18.0],
        color=[1.0, 0.97, 0.92],
        intensity=1.26,
        cast_shadows=True,
        shadow_strength=0.58,
    )
    b.set_exposure(1.12)
    b.set_lighting_scales(tonemap_knee=1.34, spec_scale=0.38)

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Benchmark #1 map validation warnings: {warns}")
    return b


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #1: Classic Functional Bundle (30Hz Live)")
    parser.add_argument("--slot", default="sw_mech1", help="Warm-player slot (default: sw_mech1)")
    parser.add_argument("--dry-run", action="store_true", help="Validate & export bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after run")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_classic_level()
    builder = build_classic_map(level)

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
    pre_png = V2_IMG_DIR / "mech_01_classic_pre.png"
    live_png = V2_IMG_DIR / "mech_01_classic_live.png"
    meta_out = V2_IMG_DIR / "mech_01_meta.json"
    slot_tmp = TMP_QA_ROOT / args.slot
    slot_tmp.mkdir(parents=True, exist_ok=True)
    pre_rebuild = slot_tmp / "mech01_pre_rebuild.png"

    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_01_classic_bundle",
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

            # 1. Pre-combat clean capture showing all flat_decal runes + 3D + native tiles
            _settle_and_snap(sess, pre_png, pre_rebuild, frames=10)

            # 2. Deploy operators on tile_healing (4,3) & tile_defup (6,4) and run 30Hz combat!
            sess.deploy("char_136_hsguma", 4, 3, direction="right", commit=True)
            sess.deploy("char_180_amgoat", 6, 4, direction="down", commit=True)
            step_res = sess.step(frames=495, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(live_png)

            st_live = step_res.get("state") or sess.state()
            telemetry_lua = sess.lua_eval(
                """
local m = CS.Torappu.Battle.Map.instance
local w = m:GetTile(3, 5)
local w_key = w and w.tileKey or "nil"
local w_h = w and tostring(w.heightType) or "nil"
local objs = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
local chars = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Character))
local pos_list = {}
for i = 0, objs.Length - 1 do
    local e = objs[i]
    local ok, key = pcall(function() return e.data.key end)
    if ok and key then
        local gp = e.gridPosition
        table.insert(pos_list, string.format("%s@(%d,%d)", key, gp.row, gp.col))
    end
end
return string.format("woodrd=%s(%s) active_enemies=%d active_chars=%d [%s]",
    w_key, w_h, objs.Length, chars.Length, table.concat(pos_list, ","))
"""
            )
    finally:
        if not args.keep_warm:
            stop_warm_players(key=args.slot)
            if slot_tmp.exists():
                shutil.rmtree(slot_tmp, ignore_errors=True)

    for p in (pre_png, live_png):
        if not _png_is_valid(p):
            raise RuntimeError(f"Invalid PNG: {p}")

    meta = {
        "benchmark_id": "mech_01_classic_bundle",
        "title": "Benchmark #1 — Classic Functional Bundle (Tier 0: Verbatim Official Overlays + 3D Portals/Grass/Pit Shaft + Intact Wood Bridge)",
        "tier": 0,
        "theme_visuals": "act16side",
        "grid_size": list(level.size),
        "functional_tiles": {
            "native_effect": ["tile_infection", "tile_volcano", "tile_corrosion"],
            "flat_decal": ["tile_healing", "tile_defup", "tile_bigforce", "tile_gazebo"],
            "mesh_3d": ["tile_telin", "tile_telout", "tile_icestr", "tile_grass", "tile_reed", "tile_woodrd", "tile_hole"],
            "traps": ["trap_001_crate"],
        },
        "pre_image": "images/mech_01_classic_pre.png",
        "live_image": "images/mech_01_classic_live.png",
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
        "combat_30hz": {
            "frame": st_live.get("frame"),
            "time_sec": round(float(st_live.get("frame") or 0) / 30.0, 2),
            "life_points": st_live.get("life_points"),
            "kill_count": st_live.get("kill_count"),
            "cost": st_live.get("cost"),
            "deployed": [
                {"id": "char_136_hsguma", "pos": [4, 3], "tile": "tile_healing"},
                {"id": "char_180_amgoat", "pos": [6, 4], "tile": "tile_defup"},
            ],
            "lua_telemetry": str(telemetry_lua),
        },
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }
    meta_out.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"DONE Benchmark #1 ({meta['elapsed_seconds']}s): PRE={meta['pre_rgb_mean']} LIVE={meta['live_rgb_mean']} "
        f"errs={meta['runtime']['errors']} | {telemetry_lua}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
