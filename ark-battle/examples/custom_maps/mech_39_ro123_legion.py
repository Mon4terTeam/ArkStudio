#!/usr/bin/env python3
"""Benchmark #39: Dual-Mechanic Anthology — Roguelike ro1/ro2/ro3 All-Stars x Legion Fragrant Flower Garden.

Zero-donor 12x8 Crimson Solitaire carved cathedral authored purely via structured `CustomLevelBuilder` +
`CustomMapBuilder.from_theme_pack("rogue1_1-5", mode="standalone")` +
stacked `ro1` (`rogue_phantom`), `ro2` (`rogue_mizuki` + `env_027_rogue2enroll3`), `ro3` (`rogue_sami`),
and `legion` (`lt06_06` fragrant flower garden) mechanics
(ZERO `from_ascii`, ZERO synthetic assets, `preserve_backdrop=False`):

  - **North Wing (`ro1` 傀影与猩红孤钻 + `ro2` 水月与深蓝之树)**:
    `map_tags=["rogue_phantom", "rogue_mizuki"]`, `env_027_rogue2enroll3` +
    twin gleaming golden `trap_051_vultres` Unowned Wealth chests (`无主的财富`) +
    heroic `trap_079_allydonq` Tide-Hunt Knight (`猎潮的骑士` ally NPC!) +
    live `ro1` & `ro2` enemies (`enemy_2010_csdcr`, `enemy_2011_csppt`, `enemy_2013_csbot`,
    `enemy_2021_syfish`, `enemy_2022_syzeni`, `enemy_2035_sybox`)!
  - **South Wing (`ro3` 探索者的银凇止境 + `legion` 保全派驻鲜花格)**:
    `map_tags+=["rogue_sami"]`, `tile_pollution_road` & `tile_pollution_wall` Sami collapse zones +
    all 3 Sami chests (`trap_108_smbox` 宝箱, `trap_109_smrbox` 尖刺宝箱, `trap_110_smbbox` 巨壳藤蔓 wired to
    `branches["badbox0"] -> enemy_2059_smbox`) +
    `legion` `lt06_06` `tile_flower` & `tile_flowerf` fragrant flower corridor +
    live `ro3` & `legion` enemies (`enemy_2043_smsbr`, `enemy_2044_smwiz`, `enemy_2046_smwar`,
    `enemy_6011_planty`, `enemy_6012_plants`)!

Outputs (under `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/`):
  - `mech_39_ro123_legion_pre.png`  (Golden ro1 chests, Tide-Hunt Knight, 3 ro3 chests, pollution & flower tiles)
  - `mech_39_ro123_legion_live.png` (live ro1/ro2/ro3/legion clash with Tide-Hunt Knight charging & flower/collapse combat!)
  - `mech_39_meta.json`             (30Hz telemetry: ro1/ro2/ro3 traps, env_027, pollution/flower tiles, live enemies)
  - Portable bundle: `ark-battle/exports/custom_map_bundles/mech_39_ro123_legion/`

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_39_ro123_legion.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_39_ro123_legion.py --slot sw_b2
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
BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_39_ro123_legion").resolve()

OPERATORS: list[dict[str, Any]] = [
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 0},
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
    {"id": "char_103_angel", "evolvePhase": 2, "level": 90, "skillIndex": 2},
]


def build_ro123_legion_level() -> CustomLevelBuilder:
    """Author a 12x8 dual-wing arena: North ro1+ro2 Anthology x South ro3 Sami + Legion Flowers."""
    lvl = CustomLevelBuilder(
        12,
        8,
        default_tile="tile_road",
        level_id="Custom/mech_39_ro123_legion",
        initial_cost=85,
        max_cost=99,
        life_points=20,
        character_limit=9,
        random_seed=391236,
    )

    # Outer carved cathedral walls & forbidden borders
    lvl.fill_rect(7, 1, 7, 10, "tile_wall")
    lvl.fill_rect(0, 1, 0, 10, "tile_wall")
    for r in range(8):
        lvl.set_tile(r, 0, "tile_forbidden")
        lvl.set_tile(r, 11, "tile_forbidden")

    # Inner elevated terraces separating North (ro1+ro2) & South (ro3+legion) wings
    for wr, wc in ((6, 3), (4, 2), (4, 3)):
        lvl.set_tile(wr, wc, "tile_wall")

    # --- SOUTH WING TILES (`ro3` Sami Collapse + `legion` Fragrant Flower Garden) ---
    # Sami collapse highland (`tile_pollution_wall`) & lowland (`tile_pollution_road`) — exact `level_rogue3_b-6` bb
    poll_bb = [
        {"key": "attack_speed", "value": -50.0, "valueStr": None},
        {"key": "damage", "value": 50.0, "valueStr": None},
    ]
    for tr, tc in ((3, 3), (4, 6), (4, 7)):
        lvl.set_functional_tile(
            tr, tc, "tile_pollution_wall", height_type=1, buildable_type=2, passable_mask=2, blackboard=poll_bb,
        )
    for tr, tc in ((3, 5), (3, 6), (3, 7), (3, 8)):
        lvl.set_functional_tile(
            tr, tc, "tile_pollution_road", height_type=0, buildable_type=1, passable_mask=3, blackboard=poll_bb,
        )

    # Stationary Security Service (`lt06_06`) Fragrant Flower tiles (`tile_flower` & `tile_flowerf`) — exact `lt06_06` bb
    flower_bb = [
        {"key": "cd_min", "value": 6.0, "valueStr": None},
        {"key": "cd_max", "value": 8.0, "valueStr": None},
        {"key": "damage", "value": 400.0, "valueStr": None},
    ]
    for tr, tc in ((2, 4), (2, 5), (2, 6), (1, 4), (1, 5)):
        lvl.set_functional_tile(
            tr, tc, "tile_flower", height_type=0, buildable_type=1, passable_mask=3, blackboard=flower_bb,
        )
    for tr, tc in ((1, 6), (1, 7)):
        lvl.set_functional_tile(tr, tc, "tile_flowerf", height_type=0, buildable_type=0, passable_mask=3)

    # Portals: West exits & East breach gates
    lvl.set_tile(5, 0, "tile_end")
    lvl.set_tile(2, 0, "tile_end")
    lvl.set_tile(5, 11, "tile_start")
    lvl.set_tile(2, 11, "tile_start")

    # Routes across North (ro1+ro2) & South (ro3+legion) wings
    r_ro12_a = lvl.add_route((5, 11), (5, 0), checkpoints=[(5, 9), (5, 7), (5, 5), (5, 3), (5, 1)])
    r_ro12_b = lvl.add_route((5, 11), (5, 0), checkpoints=[(6, 10), (6, 7), (5, 6), (5, 3), (5, 1)])
    r_ro3l_a = lvl.add_route((2, 11), (2, 0), checkpoints=[(2, 9), (2, 7), (2, 5), (2, 3), (2, 1)])
    r_ro3l_b = lvl.add_route((2, 11), (2, 0), checkpoints=[(1, 10), (1, 8), (1, 6), (2, 5), (2, 2), (2, 1)])
    r_badbox = lvl.add_route((1, 8), (2, 0), checkpoints=[(1, 6), (2, 5), (2, 2), (2, 1)])

    # Branch for `trap_110_smbbox` (巨壳藤蔓 -> spawns `enemy_2059_smbox` cleanly on break!)
    lvl.add_branch(
        "badbox0",
        [{"preDelay": 0.0, "actions": [{"actionType": 0, "key": "enemy_2059_smbox", "count": 1, "routeIndex": r_badbox}]}],
    )

    # --- NORTH WING TRAPS (`ro1` Unowned Wealth + `ro2` Tide-Hunt Knight) ---
    # Twin gleaming golden `trap_051_vultres` (`ro1` 无主的财富)
    lvl.add_trap("trap_051_vultres", 6, 5, direction="DOWN", hidden=False, skill_index=0, alias="trap_051_vultres#1")
    lvl.add_trap("trap_051_vultres", 6, 8, direction="DOWN", hidden=False, skill_index=0, alias="trap_051_vultres#2")
    # Heroic `trap_079_allydonq` (`ro2` 猎潮的骑士 — Tide-Hunt Knight ally NPC!)
    lvl.add_trap("trap_079_allydonq", 5, 4, direction="RIGHT", hidden=False, skill_index=0, alias="trap_079_allydonq#1")

    # --- SOUTH WING TRAPS (`ro3` Sami Chest Triad: smbox + smrbox + smbbox) ---
    lvl.add_trap("trap_108_smbox", 3, 6, direction="LEFT", hidden=False, level=3, skill_index=0, alias="trap_108_smbox#1")
    lvl.add_trap("trap_109_smrbox", 3, 8, direction="LEFT", hidden=False, level=3, skill_index=0, alias="trap_109_smrbox#1")
    lvl.add_trap(
        "trap_110_smbbox", 1, 8, direction="LEFT", hidden=False, level=3, skill_index=0,
        alias="trap_110_smbbox#1",
        extra_bb=[{"key": "branch_id", "value": 0.0, "valueStr": "badbox0"}],
    )

    # Live PC 2.8.01 `ro1` Crimson Solitaire & `ro2` Caerula Arbor enemies (North wing)
    lvl.add_spawn("enemy_2010_csdcr", count=2, pre_delay=0.3, interval=2.6, route_index=r_ro12_a)
    lvl.add_spawn("enemy_2011_csppt", count=2, pre_delay=1.0, interval=2.8, route_index=r_ro12_b)
    lvl.add_spawn("enemy_2013_csbot", count=2, pre_delay=1.8, interval=3.0, route_index=r_ro12_a)
    lvl.add_spawn("enemy_2021_syfish", count=3, pre_delay=0.6, interval=2.3, route_index=r_ro12_b)
    lvl.add_spawn("enemy_2022_syzeni", count=2, pre_delay=2.0, interval=3.2, route_index=r_ro12_a)
    lvl.add_spawn("enemy_2035_sybox", count=2, pre_delay=2.8, interval=3.4, route_index=r_ro12_b)

    # Live PC 2.8.01 `ro3` Sami & `legion` lt06_06 Symbiont enemies (South wing)
    lvl.add_spawn("enemy_2043_smsbr", count=3, pre_delay=0.3, interval=2.4, route_index=r_ro3l_a)
    lvl.add_spawn("enemy_2044_smwiz", count=2, pre_delay=1.1, interval=2.8, route_index=r_ro3l_b)
    lvl.add_spawn("enemy_2046_smwar", count=2, pre_delay=1.9, interval=3.0, route_index=r_ro3l_a)
    lvl.add_spawn("enemy_6011_planty", count=2, pre_delay=0.8, interval=3.2, route_index=r_ro3l_b)
    lvl.add_spawn("enemy_6012_plants", count=3, pre_delay=1.4, interval=2.2, route_index=r_ro3l_a)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"Benchmark #39 level validation failed: {warns}")
    return lvl


def build_ro123_legion_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build warm `rogue1_1-5` cathedral arena stacking `ro1` + `ro2` (`env_027_rogue2enroll3`) + `ro3` + `legion`."""
    w, h = level.size
    b = (
        CustomMapBuilder.from_theme_pack("rogue1_1-5", mode="standalone", map_size=(w, h))
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.15, 0.16, 0.20])  # Deep gothic cathedral dusk framing warm stone & bright VFX
        .set_albedo_gain(1.14)
    )
    # Stack all 3 Roguelike presets cleanly (`rogue_phantom` + `rogue_mizuki`/`env_027_rogue2enroll3` + `rogue_sami`)
    b.apply_theme_mechanics("rogue1_1-5", level)
    b.apply_theme_mechanics("ro2", level)
    b.apply_theme_mechanics("rogue3_4-7", level)
    b.enable_functional_tile_fallbacks(level, style_mode="auto")

    # Warm sunlit cathedral lighting matching `ro1_1_5_vanilla.png` so chests, Knight, pollution & flowers pop
    b.apply_shadow_profile("outdoor_crisp")
    b.set_sun(
        euler_deg=[38.0, -22.0, 110.0],
        color=[1.0, 0.96, 0.90],
        intensity=1.12,
        cast_shadows=True,
        shadow_strength=0.44,
    )
    b.set_ambient(
        sky=[0.68, 0.70, 0.76],
        equator=[0.56, 0.57, 0.62],
        ground=[0.38, 0.39, 0.43],
    )
    b.set_exposure(1.12)
    b.set_lighting_scales(tonemap_knee=1.34, spec_scale=0.35)

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Benchmark #39 map validation warnings: {warns}")
    return b


LUA_RO123_LEGION_PROBE = """
local t_counts = {}
local seen_iid = {}
local traps = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Trap))
for i = 0, traps.Length - 1 do
    local tr = traps[i]
    local ok, tid = pcall(function() return tr.data.id end)
    local oki, iid = pcall(function() return tr:GetInstanceID() end)
    if ok and tid then
        if oki and iid then seen_iid[iid] = true end
        t_counts[tid] = (t_counts[tid] or 0) + 1
    end
end

local chars = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Character))
local c_info = {}
for i = 0, chars.Length - 1 do
    local ch = chars[i]
    local ok, cid = pcall(function() return ch.data.id end)
    local oki, iid = pcall(function() return ch:GetInstanceID() end)
    if ok and cid then
        if string.sub(cid, 1, 5) == "char_" then
            local gp = ch.gridPosition
            table.insert(c_info, string.format("%s@(%d,%d)", cid, gp.row, gp.col))
        elseif string.sub(cid, 1, 5) == "trap_" and not (oki and iid and seen_iid[iid]) then
            t_counts[cid] = (t_counts[cid] or 0) + 1
        end
    end
end
table.sort(c_info)

local tc_parts = {}
for k, v in pairs(t_counts) do table.insert(tc_parts, string.format("%s=%d", k, v)) end
table.sort(tc_parts)

local fl_n, pol_n = 0, 0
local m = CS.Torappu.Battle.Map.instance
if m then
    for r = 0, 7 do
        for c = 0, 11 do
            local tile = m:GetTile(r, c)
            if tile then
                local tk = tostring(tile.tileKey)
                if tk == "tile_flower" or tk == "tile_flowerf" then fl_n = fl_n + 1 end
                if string.find(tk, "pollution") then pol_n = pol_n + 1 end
            end
        end
    end
end

local env27 = 0
local all_go = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.UnityEngine.Transform))
for i = 0, all_go.Length - 1 do
    local nm = tostring(all_go[i].name)
    if string.find(nm, "rogue2") or string.find(nm, "env_027") then
        env27 = env27 + 1
    end
end

local enemies = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
return string.format("flower=%d poll=%d env27=%d traps=[%s] chars=%d[%s] enemies=%d",
    fl_n, pol_n, env27, table.concat(tc_parts, ","),
    #c_info, table.concat(c_info, "; "), enemies.Length)
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark #39: Roguelike ro1/ro2/ro3 Anthology x Legion Fragrant Flower Garden"
    )
    parser.add_argument("--slot", default="sw_b2", help="Warm-player slot (default: sw_b2)")
    parser.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    parser.add_argument("--dry-run", action="store_true", help="Validate & export bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after run")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_ro123_legion_level()
    builder = build_ro123_legion_map(level)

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
    pre_png = V2_IMG_DIR / "mech_39_ro123_legion_pre.png"
    live_png = V2_IMG_DIR / "mech_39_ro123_legion_live.png"
    meta_out = V2_IMG_DIR / "mech_39_meta.json"
    slot_tmp = TMP_QA_ROOT / args.slot
    slot_tmp.mkdir(parents=True, exist_ok=True)
    pre_rebuild = slot_tmp / "mech39_pre_rebuild.png"

    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_39_ro123_legion",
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

            # 1. Pre-combat capture: ro1 golden chests, ro2 Tide-Hunt Knight, 3 ro3 chests, pollution & flower tiles
            _settle_and_snap(sess, pre_png, pre_rebuild, frames=16)
            probe_pre = str(sess.lua_eval(LUA_RO123_LEGION_PROBE))

            # 2. Deploy operators into both wings
            sess.deploy("char_136_hsguma", 5, 6, direction="right", commit=True)
            sess.deploy("char_180_amgoat", 6, 3, direction="right", commit=True)
            sess.deploy("char_151_myrtle", 2, 5, direction="right", commit=True)
            sess.deploy("char_103_angel", 3, 3, direction="right", commit=True)

            # 3. Step live 30Hz combat (~11s) across ro1/ro2/ro3 & legion flower garden!
            step_res = sess.step(frames=330, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(live_png)
            probe_live = str(sess.lua_eval(LUA_RO123_LEGION_PROBE))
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
        "benchmark_id": "mech_39_ro123_legion",
        "title": "Benchmark #39 — Roguelike ro1/ro2/ro3 Anthology x Legion Fragrant Flower Garden (30Hz Live)",
        "theme_pack": "rogue1_1-5",
        "mechanics_wings": [
            "ro1 + ro2 (rogue_phantom + rogue_mizuki + env_027_rogue2enroll3 + 2x trap_051_vultres + trap_079_allydonq + ro1/ro2 enemies)",
            "ro3 + legion (rogue_sami + tile_pollution_road/wall + trap_108_smbox/109_smrbox/110_smbbox + tile_flower/flowerf + ro3/lt06_06 enemies)",
        ],
        "scene_name": EMPTY_BATTLE_SCENE,
        "preserve_backdrop": False,
        "zero_synthetic_assets": True,
        "zero_from_ascii": True,
        "map_size": list(level.size),
        "bundle_dir": str(bundle_path),
        "bundle_assets": int(bundle_manifest["total_assets"]),
        "pre_png": str(pre_png),
        "live_png": str(live_png),
        "pre_rgb": list(_rgb_mean(pre_png)),
        "live_rgb": list(_rgb_mean(live_png)),
        "live_frame": st_live.get("frame"),
        "live_cost": st_live.get("cost"),
        "live_life_point": st_live.get("life_point"),
        "live_enemies_alive": len(st_live.get("enemies") or []),
        "probe_pre": probe_pre,
        "probe_live": probe_live,
        "elapsed_s": round(time.monotonic() - t0, 2),
    }
    meta_out.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Benchmark #39 OK in {meta['elapsed_s']}s -> {pre_png.name}, {live_png.name}", flush=True)
    print(f"  pre:  {probe_pre}", flush=True)
    print(f"  live: {probe_live}", flush=True)
    print(
        f"  state: frame={meta['live_frame']}, cost={meta['live_cost']}, "
        f"lp={meta['live_life_point']}, enemies={meta['live_enemies_alive']}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
