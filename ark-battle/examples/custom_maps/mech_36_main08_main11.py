#!/usr/bin/env python3
"""Benchmark #36: Dual-Mechanic Mix — main_08 Shieldguards, Energy Aggregates & Friendly Relics x main_11 Larva Roots & Allerdale.

Zero-donor 12x8 Londinium fortress deck authored purely via structured `CustomLevelBuilder` +
`CustomMapBuilder.from_theme_pack("main_11-08", mode="standalone")` +
`main_08` & `main_11` (`map_tags=["main_11"]`) mechanics
(ZERO `from_ascii`, ZERO synthetic assets, `preserve_backdrop=False`):

  - **North Wing (`main_08` — 怒号光明: 盾卫 / 道路障碍物 / 能量聚合体 / 霜星源石冰晶 / 爱国者源石祭坛)**:
    Twin heroic Ursus `trap_024_npcsld` Shieldguards (`盾卫`) + `trap_020_roadblock` (`道路障碍物`) +
    twin blazing `trap_021_flame` Energy Aggregates (`能量聚合体`) +
    `trap_022_frosts_friend` FrostNova's Friendly Originium Ice Crystal (`霜星的源石冰晶`) +
    `trap_023_ore_friend` Patriot's Friendly Originium Altar (`爱国者的源石祭坛`) +
    live Chapter 8 Ursus enemies (`enemy_1107_uoffcr`, `enemy_1108_uterer`, `enemy_1110_uamord`, `enemy_1111_ucommd`)!
  - **South Wing (`main_11` — 淬火尘霾: “汲营枯枝” + 阿勒黛的卫护)**:
    `map_tags=["main_11"]` + triple `trap_086_larva` Blood-Drinking Rooted Branches (`“汲营枯枝”`) wired to
    `branches["larva_branch_1..3"]` spawning `enemy_1266_nhapos` + deployable `trap_087_allady`
    Allerdale's Protection (`阿勒黛的卫护`, `tokenCard` deployed live during combat!) +
    live Chapter 11 Sarkaz enemies (`enemy_1266_nhapos`, `enemy_1267_nhpbr`, `enemy_1268_nhnrs`, `enemy_1270_nhstlk`, `enemy_1272_nhtank`)!

Outputs (under `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/`):
  - `mech_36_main08_main11_pre.png`  (Shieldguards, Roadblock, Energy Aggregates, Frost Crystal, Altar & Larva Roots)
  - `mech_36_main08_main11_live.png` (live Chapter 8 x Chapter 11 clash + live-deployed Allerdale's Protection banner!)
  - `mech_36_meta.json`              (30Hz telemetry: all 7 main_08/main_11 traps, Allerdale deploy, live enemies)
  - Portable bundle: `ark-battle/exports/custom_map_bundles/mech_36_main08_main11/`

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_36_main08_main11.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_36_main08_main11.py --slot sw_b2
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
BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_36_main08_main11").resolve()

OPERATORS: list[dict[str, Any]] = [
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 0},
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
    {"id": "char_103_angel", "evolvePhase": 2, "level": 90, "skillIndex": 2},
]


def build_main08_main11_level() -> CustomLevelBuilder:
    """Author a 12x8 dual-wing arena: North main_08 Ursus Defense x South main_11 Londinium Roots."""
    lvl = CustomLevelBuilder(
        12,
        8,
        default_tile="tile_road",
        level_id="Custom/mech_36_main08_main11",
        initial_cost=85,
        max_cost=99,
        life_points=20,
        character_limit=9,
        random_seed=360811,
    )

    # Outer Londinium rampart walls & forbidden borders
    lvl.fill_rect(7, 1, 7, 10, "tile_wall")
    lvl.fill_rect(0, 1, 0, 10, "tile_wall")
    for r in range(8):
        lvl.set_tile(r, 0, "tile_forbidden")
        lvl.set_tile(r, 11, "tile_forbidden")

    # Inner elevated sniper/caster ramparts framing North & South corridors
    for wr, wc in ((6, 3), (4, 2), (4, 3), (3, 3), (4, 7), (4, 8)):
        lvl.set_tile(wr, wc, "tile_wall")

    # --- NORTH WING (`main_08` — 怒号光明: 盾卫 + 障碍物 + 能量聚合体 + 霜星冰晶 + 爱国者祭坛) ---
    # Twin heroic Ursus Shieldguards (`trap_024_npcsld`) holding the Northern flank
    lvl.add_trap("trap_024_npcsld", 5, 4, direction="RIGHT", hidden=False, skill_index=0, alias="trap_024_npcsld#1")
    lvl.add_trap("trap_024_npcsld", 6, 5, direction="RIGHT", hidden=False, skill_index=0, alias="trap_024_npcsld#2")
    # Chapter 8 Roadblock (`trap_020_roadblock`) funneling Ursus raiders through row 5
    lvl.add_trap("trap_020_roadblock", 6, 6, direction="RIGHT", hidden=False, skill_index=0, alias="trap_020_roadblock#1")
    # Twin blazing Energy Aggregates (`trap_021_flame`, JT8-3 iconic hazard)
    lvl.add_trap("trap_021_flame", 5, 7, direction="UP", hidden=False, skill_index=0, alias="trap_021_flame#1")
    lvl.add_trap("trap_021_flame", 6, 8, direction="UP", hidden=False, skill_index=0, alias="trap_021_flame#2")
    # FrostNova's Friendly Originium Ice Crystal (`trap_022_frosts_friend`) & Patriot's Friendly Altar (`trap_023_ore_friend`)
    lvl.add_trap("trap_022_frosts_friend", 5, 2, direction="UP", hidden=False, skill_index=0, alias="trap_022_frosts_friend#1")
    lvl.add_trap("trap_023_ore_friend", 4, 5, direction="UP", hidden=False, skill_index=0, alias="trap_023_ore_friend#1")

    # --- SOUTH WING (`main_11` — 淬火尘霾: “汲营枯枝” + 阿勒黛的卫护) ---
    # Portals: West exits & East breach gates
    lvl.set_tile(5, 0, "tile_end")
    lvl.set_tile(2, 0, "tile_end")
    lvl.set_tile(5, 11, "tile_start")
    lvl.set_tile(2, 11, "tile_start")

    # Main routes for Chapter 8 (North) & Chapter 11 (South)
    r_m08_a = lvl.add_route((5, 11), (5, 0), checkpoints=[(5, 9), (5, 7), (5, 5), (5, 3), (5, 1)])
    r_m08_b = lvl.add_route((5, 11), (5, 0), checkpoints=[(6, 10), (6, 8), (5, 7), (5, 4), (5, 1)])
    r_m11_a = lvl.add_route((2, 11), (2, 0), checkpoints=[(2, 9), (2, 7), (2, 5), (2, 3), (2, 1)])
    r_m11_b = lvl.add_route((2, 11), (2, 0), checkpoints=[(1, 10), (1, 8), (1, 6), (2, 5), (2, 2), (2, 1)])

    # Dedicated branch routes originating AT each `trap_086_larva` root (matching `level_main_11-08`!)
    r_larva_1 = lvl.add_route((2, 6), (2, 0), checkpoints=[(2, 4), (2, 2), (2, 1)])
    r_larva_2 = lvl.add_route((1, 8), (2, 0), checkpoints=[(1, 6), (2, 5), (2, 2), (2, 1)])
    r_larva_3 = lvl.add_route((3, 8), (2, 0), checkpoints=[(3, 6), (2, 5), (2, 2), (2, 1)])

    lvl.add_branch("larva_branch_1", [{"preDelay": 0.0, "actions": [{"actionType": 0, "key": "enemy_1266_nhapos", "count": 1, "routeIndex": r_larva_1}]}])
    lvl.add_branch("larva_branch_2", [{"preDelay": 0.0, "actions": [{"actionType": 0, "key": "enemy_1266_nhapos", "count": 1, "routeIndex": r_larva_2}]}])
    lvl.add_branch("larva_branch_3", [{"preDelay": 0.0, "actions": [{"actionType": 0, "key": "enemy_1266_nhapos", "count": 1, "routeIndex": r_larva_3}]}])

    # Triple `trap_086_larva` (“汲营枯枝”) with exact `level_main_11-08` branch_id + action_index blackboard
    for idx, (lr, lc, bid) in enumerate(
        ((2, 6, "larva_branch_1"), (1, 8, "larva_branch_2"), (3, 8, "larva_branch_3")),
        start=1,
    ):
        lvl.add_trap(
            "trap_086_larva", lr, lc, direction="UP", hidden=False, skill_index=0,
            alias=f"trap_086_larva#{idx}",
            extra_bb=[
                {"key": "branch_id", "value": 0.0, "valueStr": bid},
                {"key": "action_index", "value": 0.0, "valueStr": None},
            ],
        )

    # Deployable `trap_087_allady` (阿勒黛的卫护 — exact `level_main_11-08` tokenCard!)
    lvl.add_token_card("trap_087_allady", initial_cnt=3, skill_index=0, alias="trap_087_allady")

    # Live PC 2.8.01 Chapter 8 Ursus enemies (North wing)
    lvl.add_spawn("enemy_1107_uoffcr", count=3, pre_delay=0.3, interval=2.4, route_index=r_m08_a)
    lvl.add_spawn("enemy_1108_uterer", count=4, pre_delay=0.8, interval=2.2, route_index=r_m08_b)
    lvl.add_spawn("enemy_1110_uamord", count=2, pre_delay=1.8, interval=3.2, route_index=r_m08_a)
    lvl.add_spawn("enemy_1111_ucommd", count=2, pre_delay=2.6, interval=3.4, route_index=r_m08_b)

    # Live PC 2.8.01 Chapter 11 Sarkaz enemies (South wing)
    lvl.add_spawn("enemy_1266_nhapos", count=3, pre_delay=0.3, interval=2.2, route_index=r_m11_a)
    lvl.add_spawn("enemy_1267_nhpbr", count=3, pre_delay=0.9, interval=2.4, route_index=r_m11_b)
    lvl.add_spawn("enemy_1268_nhnrs", count=3, pre_delay=1.6, interval=2.8, route_index=r_m11_a)
    lvl.add_spawn("enemy_1270_nhstlk", count=2, pre_delay=2.2, interval=3.0, route_index=r_m11_b)
    lvl.add_spawn("enemy_1272_nhtank", count=2, pre_delay=2.9, interval=3.6, route_index=r_m11_a)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"Benchmark #36 level validation failed: {warns}")
    return lvl


def build_main08_main11_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build crisp `main_11-08` Londinium industrial deck hosting `main_08` + `main_11` mechanics."""
    w, h = level.size
    b = (
        CustomMapBuilder.from_theme_pack("main_11-08", mode="standalone", map_size=(w, h))
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.16, 0.19, 0.22])  # Overcast Londinium steel-slate horizon
        .set_albedo_gain(1.14)
    )
    b.apply_theme_mechanics("main_11-08", level)
    b.enable_functional_tile_fallbacks(level, style_mode="auto")

    # Crisp overcast fortress daylight so Frost Crystal blue, Flame/Altar orange, Larva teal & Allerdale banner pop
    b.apply_shadow_profile("outdoor_crisp")
    b.set_sun(
        euler_deg=[38.0, -24.0, 108.0],
        color=[0.96, 0.97, 1.0],
        intensity=1.12,
        cast_shadows=True,
        shadow_strength=0.44,
    )
    b.set_ambient(
        sky=[0.66, 0.70, 0.76],
        equator=[0.54, 0.57, 0.62],
        ground=[0.36, 0.39, 0.43],
    )
    b.set_exposure(1.10)
    b.set_lighting_scales(tonemap_knee=1.32, spec_scale=0.35)

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Benchmark #36 map validation warnings: {warns}")
    return b


LUA_MAIN08_MAIN11_PROBE = """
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

local enemies = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
return string.format("traps=[%s] chars=%d[%s] enemies=%d",
    table.concat(tc_parts, ","), #c_info, table.concat(c_info, "; "), enemies.Length)
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark #36: Dual-Mechanic main_08 Shieldguards/Relics x main_11 Larva Roots & Allerdale"
    )
    parser.add_argument("--slot", default="sw_b2", help="Warm-player slot (default: sw_b2)")
    parser.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    parser.add_argument("--dry-run", action="store_true", help="Validate & export bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after run")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_main08_main11_level()
    builder = build_main08_main11_map(level)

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
    pre_png = V2_IMG_DIR / "mech_36_main08_main11_pre.png"
    live_png = V2_IMG_DIR / "mech_36_main08_main11_live.png"
    meta_out = V2_IMG_DIR / "mech_36_meta.json"
    slot_tmp = TMP_QA_ROOT / args.slot
    slot_tmp.mkdir(parents=True, exist_ok=True)
    pre_rebuild = slot_tmp / "mech36_pre_rebuild.png"

    allady_deployed = False
    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_36_main08_main11",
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

            # 1. Pre-combat capture: Shieldguards, Roadblock, Flames, Frost Crystal, Patriot Altar & Larva Roots
            _settle_and_snap(sess, pre_png, pre_rebuild, frames=16)
            probe_pre = str(sess.lua_eval(LUA_MAIN08_MAIN11_PROBE))

            # 2. Deploy operators into both wings (Hoshiguma at `(5,6)` cleanly clear of both Shieldguards!)
            sess.deploy("char_136_hsguma", 5, 6, direction="right", commit=True)
            sess.deploy("char_180_amgoat", 6, 3, direction="right", commit=True)
            sess.deploy("char_151_myrtle", 2, 4, direction="right", commit=True)
            sess.deploy("char_103_angel", 3, 3, direction="right", commit=True)

            # 3. Step live 30Hz combat (~10s) so Chapter 8 & Chapter 11 waves clash head-on,
            #    then deploy `trap_087_allady` (Allerdale's Protection!) right into the South clash
            #    and snap ~1.2s later while Allerdale's active protection VFX is glowing live!
            sess.step(frames=300, mode="realtime", include_trace=False)
            for ar, ac in ((2, 5), (1, 5), (1, 4)):
                try:
                    sess.deploy("trap_087_allady", ar, ac, direction="right", commit=True)
                    allady_deployed = True
                    break
                except Exception:
                    continue
            step_res = sess.step(frames=36, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(live_png)
            probe_live = str(sess.lua_eval(LUA_MAIN08_MAIN11_PROBE))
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
        "benchmark_id": "mech_36_main08_main11",
        "title": "Benchmark #36 — Dual-Mechanic main_08 Shieldguards & Relics x main_11 Larva Roots & Allerdale (30Hz Live)",
        "theme_pack": "main_11-08",
        "mechanics_wings": [
            "main_08 (2x trap_024_npcsld + trap_020_roadblock + 2x trap_021_flame + trap_022_frosts_friend + trap_023_ore_friend + Ch8 Ursus enemies)",
            "main_11 (map_tags=main_11 + 3x trap_086_larva w/ branches + live-deployed trap_087_allady + Ch11 Sarkaz enemies)",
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
        "allady_deployed": allady_deployed,
        "live_frame": st_live.get("frame"),
        "live_cost": st_live.get("cost"),
        "live_life_point": st_live.get("life_point"),
        "live_enemies_alive": len(st_live.get("enemies") or []),
        "probe_pre": probe_pre,
        "probe_live": probe_live,
        "elapsed_s": round(time.monotonic() - t0, 2),
    }
    meta_out.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Benchmark #36 OK in {meta['elapsed_s']}s -> {pre_png.name}, {live_png.name}", flush=True)
    print(f"  pre:  {probe_pre}", flush=True)
    print(f"  live: {probe_live}", flush=True)
    print(
        f"  state: frame={meta['live_frame']}, allady_deployed={allady_deployed}, "
        f"cost={meta['live_cost']}, lp={meta['live_life_point']}, enemies={meta['live_enemies_alive']}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
