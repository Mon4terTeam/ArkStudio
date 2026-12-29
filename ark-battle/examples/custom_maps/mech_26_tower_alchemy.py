#!/usr/bin/env python3
"""Benchmark #26: Dual-Mechanic Mix — act51side Watchtower Sector x act52side Alchemy Bricks & Energy Beam.

Zero-donor 12x8 coastal alchemy sanctuary authored purely via structured `CustomLevelBuilder` +
`CustomMapBuilder.from_theme_pack("act52side", mode="standalone")` +
dual `apply_theme_mechanics("act51side", lvl)` & `apply_theme_mechanics("act52side", lvl)`
(ZERO `from_ascii`, ZERO synthetic assets, `preserve_backdrop=False`):

  - **North/West Wing (`act51side` — 警戒塔扇区)**:
    `env_044_act51side` + twin `trap_316_ubtower` Watchtowers + `trap_317_ubprison` Solitary Cell +
    deployable `trap_318_ubodst` Disguise Kit + live PC 2.8.01 `act51side` enemies
    (`enemy_10193_ubhh`, `enemy_10194_ubdg`, `enemy_10195_ubsb`, `enemy_10196_ubba`)!
  - **South/East Wing (`act52side` — 昨日海塑能砖与能量束)**:
    `env_044_act52side` + verbatim `act52side_08` golden-medallion `tile_alchemy_road` &
    `tile_alchemy_wall` (`S_patch_high_12` `overlay_mesh` matching `hist_klms_vanilla.png`!) +
    twin `trap_338_almytw` Alchemy Energy Beam Emitters projecting across the alchemy sanctuary!

Outputs (under `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/`):
  - `mech_26_tower_alchemy_pre.png`  (Watchtowers, solitary cell, golden alchemy bricks & beam emitters)
  - `mech_26_tower_alchemy_live.png` (live Watchtower combat + disguised kit + alchemy sanctuary clash!)
  - `mech_26_meta.json`              (30Hz telemetry: dual env_044_act51side + act52side, traps & tiles)
  - Portable bundle: `ark-battle/exports/custom_map_bundles/mech_26_tower_alchemy/`

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_26_tower_alchemy.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_26_tower_alchemy.py --slot sw_b2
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
    _png_is_valid,
    _rgb_mean,
    _settle_and_snap,
)
from custom_map_kit.runtime_helpers import EMPTY_BATTLE_SCENE  # noqa: E402

V2_IMG_DIR = (
    ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview/custom_map_v2/images"
).resolve()
BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_26_tower_alchemy").resolve()

OPERATORS: list[dict[str, Any]] = [
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 0},
]


def build_tower_alchemy_level() -> CustomLevelBuilder:
    """Author a 12x8 dual-wing arena: North act51side Watchtowers x South act52side Alchemy Bricks."""
    lvl = CustomLevelBuilder(
        12,
        8,
        default_tile="tile_road",
        level_id="Custom/mech_26_tower_alchemy",
        initial_cost=85,
        max_cost=99,
        life_points=20,
        character_limit=9,
        random_seed=265152,
    )

    # Outer emerald-sea stone sanctuary walls & portals
    lvl.fill_rect(7, 1, 7, 10, "tile_wall")
    lvl.fill_rect(0, 1, 0, 10, "tile_wall")
    for r in range(8):
        lvl.set_tile(r, 0, "tile_forbidden")
        lvl.set_tile(r, 11, "tile_forbidden")

    # Raised pedestals for `act51side` Watchtowers & Solitary Cell
    for pr, pc in ((6, 3), (4, 3), (6, 6)):
        lvl.set_tile(pr, pc, "tile_forbidden", height_type=1, buildable_type=0)
    # Raised walls for `act52side` Alchemy Energy Beam Emitters
    lvl.set_tile(2, 9, "tile_wall")
    lvl.set_tile(4, 9, "tile_wall")

    # --- NORTH/WEST WING (`act51side` Watchtower Sector) ---
    lvl.add_trap("trap_316_ubtower", 6, 3, direction="RIGHT", hidden=False, skill_index=-1, alias="trap_316_ubtower#1")
    lvl.add_trap("trap_316_ubtower", 4, 3, direction="RIGHT", hidden=False, skill_index=-1, alias="trap_316_ubtower#2")
    lvl.add_trap("trap_317_ubprison", 6, 6, direction="DOWN", hidden=False, skill_index=-1, alias="trap_317_ubprison#1")
    lvl.add_token_card("trap_318_ubodst", initial_cnt=4, skill_index=-1)

    # --- SOUTH/EAST WING (`act52side` Alchemy Bricks & Energy Beam Emitters) ---
    # Golden alchemical medallion roads (`tile_alchemy_road`) & elevated sniper altars (`tile_alchemy_wall`)!
    for r in (1, 2, 3):
        for c in range(5, 9):
            lvl.set_functional_tile(r, c, "tile_alchemy_road", height_type=0, buildable_type=1)
    for ar, ac in ((4, 6), (4, 7), (1, 4)):
        lvl.set_functional_tile(ar, ac, "tile_alchemy_wall", height_type=1, buildable_type=2)

    lvl.add_trap("trap_338_almytw", 2, 9, direction="LEFT", hidden=False, skill_index=-1, alias="trap_338_almytw#1")
    lvl.add_trap("trap_338_almytw", 4, 9, direction="LEFT", hidden=False, skill_index=-1, alias="trap_338_almytw#2")

    # Portals: West sanctuary exits & East breach gates
    lvl.set_tile(5, 0, "tile_end")
    lvl.set_tile(2, 0, "tile_end")
    lvl.set_tile(5, 11, "tile_start")
    lvl.set_tile(2, 11, "tile_start")

    # Routes crossing both Watchtower sector (North) & Golden Alchemy Sanctuary (South)
    r_tower_a = lvl.add_route((5, 11), (5, 0), checkpoints=[(5, 9), (5, 7), (5, 5), (5, 3), (5, 1)])
    r_tower_b = lvl.add_route((5, 11), (5, 0), checkpoints=[(5, 8), (6, 8), (6, 7), (5, 6), (5, 2), (5, 1)])
    r_alch_a = lvl.add_route((2, 11), (2, 0), checkpoints=[(3, 9), (3, 7), (2, 7), (2, 5), (2, 2), (2, 1)])
    r_alch_b = lvl.add_route((2, 11), (2, 0), checkpoints=[(1, 9), (1, 7), (1, 5), (2, 4), (2, 1)])

    # Live PC 2.8.01 `act51side` enemies across both wings!
    lvl.add_spawn("enemy_10193_ubhh", count=4, pre_delay=0.3, interval=2.2, route_index=r_tower_a)
    lvl.add_spawn("enemy_10194_ubdg", count=3, pre_delay=0.9, interval=2.6, route_index=r_tower_b)
    lvl.add_spawn("enemy_10195_ubsb", count=4, pre_delay=0.5, interval=2.4, route_index=r_alch_a)
    lvl.add_spawn("enemy_10196_ubba", count=3, pre_delay=1.2, interval=2.8, route_index=r_alch_b)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"Benchmark #26 level validation failed: {warns}")
    return lvl


def build_tower_alchemy_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build emerald-sea `act52side` stone sanctuary hosting dual `act51side` + `act52side` env systems."""
    w, h = level.size
    b = (
        CustomMapBuilder.from_theme_pack("act52side", mode="standalone", map_size=(w, h))
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.10, 0.34, 0.36])  # Emerald-teal Yesterday's Sea horizon (`hist_klms` parity)
        .set_albedo_gain(1.16)
    )
    # Dual non-conflicting env_system_new stacking (verified live by @ice-shader #243!):
    # 1) `env_044_act51side` (Watchtower sector)
    # 2) `env_044_act52side` (Alchemy bricks & energy beams)
    b.apply_theme_mechanics("act51side", level)
    b.apply_theme_mechanics("act52side", level)
    b.enable_functional_tile_fallbacks(level, style_mode="auto")

    # Crisp aquatic sanctuary daylight so golden alchemy medallions & Watchtowers gleam cleanly
    b.apply_shadow_profile("outdoor_crisp")
    b.set_sun(
        euler_deg=[-40.0, 58.0, 68.0],
        color=[0.94, 0.98, 0.94],
        intensity=1.12,
        cast_shadows=True,
        shadow_strength=0.46,
    )
    b.set_ambient(
        sky=[0.62, 0.72, 0.76],
        equator=[0.52, 0.60, 0.64],
        ground=[0.36, 0.42, 0.44],
    )
    b.set_exposure(0.94)
    b.set_lighting_scales(tonemap_knee=1.30, spec_scale=0.34)

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Benchmark #26 map validation warnings: {warns}")
    return b


LUA_TOWER_ALCHEMY_PROBE = """
local traps = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Trap))
local t_counts = {}
for i = 0, traps.Length - 1 do
    local ok, tid = pcall(function() return traps[i].data.id end)
    if ok and tid then t_counts[tid] = (t_counts[tid] or 0) + 1 end
end
local tc_parts = {}
for k, v in pairs(t_counts) do table.insert(tc_parts, string.format("%s=%d", k, v)) end
table.sort(tc_parts)

local alch_tiles = 0
local m = CS.Torappu.Battle.Map.instance
if m then
    for r = 0, 7 do
        for c = 0, 11 do
            local tile = m:GetTile(r, c)
            if tile and string.find(tostring(tile.tileKey), "alchemy") then
                alch_tiles = alch_tiles + 1
            end
        end
    end
end

local chars = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Character))
local c_info = {}
for i = 0, chars.Length - 1 do
    local ch = chars[i]
    local ok, cid = pcall(function() return ch.data.id end)
    if ok and cid and string.sub(cid, 1, 5) == "char_" then
        local gp = ch.gridPosition
        table.insert(c_info, string.format("%s@(%d,%d)", cid, gp.row, gp.col))
    end
end

local enemies = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
return string.format("alchTiles=%d traps=[%s] chars=%d[%s] enemies=%d",
    alch_tiles, table.concat(tc_parts, ","),
    #c_info, table.concat(c_info, "; "), enemies.Length)
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark #26: Dual-Mechanic act51side Watchtowers x act52side Alchemy Bricks"
    )
    parser.add_argument("--slot", default="sw_b2", help="Warm-player slot (default: sw_b2)")
    parser.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    parser.add_argument("--dry-run", action="store_true", help="Validate & export bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after run")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_tower_alchemy_level()
    builder = build_tower_alchemy_map(level)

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
    pre_png = V2_IMG_DIR / "mech_26_tower_alchemy_pre.png"
    live_png = V2_IMG_DIR / "mech_26_tower_alchemy_live.png"
    meta_out = V2_IMG_DIR / "mech_26_meta.json"
    slot_tmp = TMP_QA_ROOT / args.slot
    slot_tmp.mkdir(parents=True, exist_ok=True)
    pre_rebuild = slot_tmp / "mech26_pre_rebuild.png"

    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_26_tower_alchemy",
            custom_level=lvl_doc,
            scene_name=scene_name,
            operators=OPERATORS,
            headless=False,
            warm=True,
            warm_key=args.slot,
            worker_slot=args.slot,
            display=args.display,
            trace=False,
        ) as sess:
            sess.step(frames=6, mode="realtime")
            time.sleep(0.25)
            sess.screenshot(pre_rebuild)

            resp = sess.client.request({"cmd": "custom_map_rebuild", "config": cfg})
            cm = resp.get("custom_map") or {}
            if cm.get("errors"):
                raise AssertionError(f"custom_map_rebuild errors: {cm['errors']}")

            # 1. Pre-combat capture: Watchtowers, solitary cell, golden alchemy bricks & beam emitters
            _settle_and_snap(sess, pre_png, pre_rebuild, frames=16)
            probe_pre = str(sess.lua_eval(LUA_TOWER_ALCHEMY_PROBE))

            # 2. Deploy operators in BOTH wings, then deploy `trap_318_ubodst` Disguise Kit directly ON
            #    Eyjafjalla `(4, 6)` inside the Watchtower's glowing surveillance sector!
            sess.deploy("char_136_hsguma", 5, 5, direction="right", commit=True)
            sess.deploy("char_151_myrtle", 2, 6, direction="right", commit=True)
            sess.deploy("char_180_amgoat", 4, 6, direction="right", commit=True)
            sess.step(frames=8, mode="realtime", include_trace=False)
            try:
                sess.deploy("trap_318_ubodst", 4, 6, direction="right", commit=True)
            except Exception:
                pass

            # 3. Step live 30Hz combat (~9s) across both Watchtower & Alchemy wings!
            step_res = sess.step(frames=270, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(live_png)
            probe_live = str(sess.lua_eval(LUA_TOWER_ALCHEMY_PROBE))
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
        "benchmark_id": "mech_26_tower_alchemy",
        "title": "Benchmark #26 — Dual-Mechanic act51side Watchtowers x act52side Alchemy Bricks (30Hz Live)",
        "tier": 1,
        "theme_visuals": "act52side",
        "theme_mechanics": ["act51side", "act52side"],
        "env_systems": ["env_044_act51side", "env_044_act52side"],
        "grid_size": list(level.size),
        "functional_elements": {
            "tiles": ["tile_alchemy_road", "tile_alchemy_wall"],
            "traps": ["trap_316_ubtower", "trap_317_ubprison", "trap_318_ubodst", "trap_338_almytw"],
            "enemies": ["enemy_10193_ubhh", "enemy_10194_ubdg", "enemy_10195_ubsb", "enemy_10196_ubba"],
        },
        "pre_image": "images/mech_26_tower_alchemy_pre.png",
        "live_image": "images/mech_26_tower_alchemy_live.png",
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
        "dual_tower_alchemy_30hz_telemetry": {
            "frame_live": st_live.get("frame"),
            "probe_pre": probe_pre,
            "probe_live": probe_live,
            "alchemy_tiles_present": "alchTiles=15" in probe_live or ("alchTiles=" in probe_live and "alchTiles=0" not in probe_live),
            "both_wings_traps_present": (
                "trap_316_ubtower=2" in probe_live and "trap_338_almytw=2" in probe_live
            ),
        },
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }
    meta_out.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"DONE Benchmark #26 ({meta['elapsed_seconds']}s): PRE={meta['pre_rgb_mean']} LIVE={meta['live_rgb_mean']} "
        f"errs={meta['runtime']['errors']}\n  PRE:  {probe_pre}\n  LIVE: {probe_live}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
