#!/usr/bin/env python3
"""Benchmark #24: Dual-Mechanic Mix — main_15 PRTS Unauthorized Reconstruction x main_12 Sight Reconnaissance.

Zero-donor 12x8 Rhodes Island PRTS deck authored purely via structured `CustomLevelBuilder` +
`CustomMapBuilder.from_theme_pack("main_15-09", mode="standalone")` +
dual `apply_theme_mechanics("main_15-09", lvl)` & `apply_theme_mechanics("main_12", lvl)`
(ZERO `from_ascii`, ZERO synthetic assets, `preserve_backdrop=False`):

  - **North/Center Wing (`main_15` — 离解复合 PRTS 未授权重构)**:
    `env_v060_mainline15_prtsCtrl` + twin official glitching geometric `tile_mpprts_enemy_born`
    PRTS spawn nodes + `trap_227_mpweak` Weakening Node + `trap_230_mpcatab` PRTS ice-drink turret +
    deployable `trap_229_mpcata` card + official Chapter 15 PRTS enemies (`enemy_10072_mpprhd`,
    `enemy_10073_mpcar`, `enemy_10077_mpbarr`, `enemy_10082_mpweak`)!
  - **South Wing (`main_12` — 惊霆无声视域侦察)**:
    `map_tags=["main_12"]` + `env_005_mainline12_sightSystem` + `globalBuffs=["mainline12_sightManager"]` +
    twin `trap_111_wdfarm` Street Emergency Reserves + official Norport civilians & disguised spies
    (`enemy_1313_wdfmr`, `enemy_1314_wdnjd`, `enemy_1315_wdyjd`, `enemy_1316_wdpjd`) revealing
    their true identities live when blocked by defenders!

Outputs (under `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/`):
  - `mech_24_prts_sight_pre.png`  (Rhodes PRTS deck, glitching PRTS nodes, weakening node & supply crates)
  - `mech_24_prts_sight_live.png` (live PRTS constructs + disguised Chapter 12 civilians/spies revealed!)
  - `mech_24_meta.json`           (30Hz telemetry: dual env_system, PRTS nodes, sight system & combat)
  - Portable bundle: `ark-battle/exports/custom_map_bundles/mech_24_prts_sight/`

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_24_prts_sight.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_24_prts_sight.py --slot sw_b2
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
BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_24_prts_sight").resolve()

OPERATORS: list[dict[str, Any]] = [
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 0},
]


def build_prts_sight_level() -> CustomLevelBuilder:
    """Author a 12x8 dual-wing arena: North main_15 PRTS Reconstruction x South main_12 Sight Recon."""
    lvl = CustomLevelBuilder(
        12,
        8,
        default_tile="tile_road",
        level_id="Custom/mech_24_prts_sight",
        initial_cost=85,
        max_cost=99,
        life_points=20,
        character_limit=9,
        random_seed=241512,
    )

    # Outer sleek dark Rhodes Island metallic deck walls & portals
    lvl.fill_rect(7, 1, 7, 10, "tile_wall")
    lvl.fill_rect(0, 1, 0, 10, "tile_wall")
    for r in range(8):
        lvl.set_tile(r, 0, "tile_forbidden")
        lvl.set_tile(r, 11, "tile_forbidden")

    # Tactical sniper decks & central metallic console divider
    lvl.set_tile(6, 2, "tile_wall")
    lvl.set_tile(6, 3, "tile_wall")
    lvl.set_tile(6, 7, "tile_wall")
    lvl.set_tile(4, 4, "tile_wall")
    lvl.set_tile(4, 6, "tile_wall")
    lvl.set_tile(1, 2, "tile_wall")
    lvl.set_tile(1, 3, "tile_wall")

    # --- NORTH/CENTER WING (`main_15` PRTS Unauthorized Reconstruction) ---
    # Official glitching black-white geometric `tile_mpprts_enemy_born` nodes (1:1 vs `m15_09_vanilla.png`!)
    lvl.set_functional_tile(4, 5, "tile_mpprts_enemy_born", height_type=1, buildable_type=0)
    lvl.set_functional_tile(6, 5, "tile_mpprts_enemy_born", height_type=1, buildable_type=0)

    # Official `main_15` PRTS traps: Weakening Node (`trap_227_mpweak`) + turret (`trap_230_mpcatab`) + card
    lvl.add_trap("trap_227_mpweak", 5, 3, direction="RIGHT", hidden=False, skill_index=0, alias="trap_227_mpweak#1")
    lvl.add_trap("trap_230_mpcatab", 6, 7, direction="LEFT", hidden=False, skill_index=-1, alias="trap_230_mpcatab#1")
    lvl.add_token_card("trap_229_mpcata", initial_cnt=2, skill_index=-1)

    # --- SOUTH WING (`main_12` Sight Reconnaissance & Norport Civilians/Spies) ---
    # Official `main_12` Street Emergency Reserves (`trap_111_wdfarm` on `tile_road`, verbatim `main_12-08`!)
    lvl.add_trap("trap_111_wdfarm", 2, 4, direction="UP", hidden=False, skill_index=0, alias="trap_111_wdfarm#1")
    lvl.add_trap("trap_111_wdfarm", 2, 7, direction="UP", hidden=False, skill_index=0, alias="trap_111_wdfarm#2")

    # Portals: West defense gates & East breach gates
    lvl.set_tile(5, 0, "tile_end")
    lvl.set_tile(2, 0, "tile_end")
    lvl.set_tile(5, 11, "tile_start")
    lvl.set_tile(2, 11, "tile_start")

    # Routes:
    # - North PRTS lanes (crossing past PRTS nodes & Weakening Node)
    r_prts_a = lvl.add_route((5, 11), (5, 0), checkpoints=[(5, 9), (5, 7), (5, 5), (5, 3), (5, 1)])
    r_prts_b = lvl.add_route((5, 11), (5, 0), checkpoints=[(6, 9), (6, 8), (5, 8), (5, 6), (5, 2), (5, 1)])
    # - South Sight Recon lanes (Norport civilians & disguised spies marching past supply crates into Hoshiguma/Myrtle!)
    r_sight_a = lvl.add_route((2, 11), (2, 0), checkpoints=[(2, 9), (2, 7), (2, 5), (2, 3), (2, 1)])
    r_sight_b = lvl.add_route((2, 11), (2, 0), checkpoints=[(3, 9), (3, 7), (3, 5), (3, 3), (2, 1)])

    # Pre-register any summoned PRTS / Chapter 12 enemy variants so zero AlertSpawnError occurs
    for extra_e in ("enemy_10082_mpweak", "enemy_10074_mpcata", "enemy_1071_dftman"):
        lvl.add_enemy_ref(extra_e)

    # Official `main_15` PRTS enemies (North) & `main_12` civilians/disguised spies (South)
    lvl.add_spawn("enemy_10072_mpprhd", count=4, pre_delay=0.3, interval=2.2, route_index=r_prts_a)
    lvl.add_spawn("enemy_10073_mpcar", count=3, pre_delay=0.9, interval=2.6, route_index=r_prts_b)
    lvl.add_spawn("enemy_10077_mpbarr", count=2, pre_delay=1.8, interval=3.8, route_index=r_prts_a)
    lvl.add_spawn("enemy_1313_wdfmr", count=3, pre_delay=0.4, interval=2.4, route_index=r_sight_a)
    lvl.add_spawn("enemy_1314_wdnjd", count=4, pre_delay=0.8, interval=2.2, route_index=r_sight_a)
    lvl.add_spawn("enemy_1315_wdyjd", count=3, pre_delay=1.1, interval=2.6, route_index=r_sight_b)
    lvl.add_spawn("enemy_1316_wdpjd", count=2, pre_delay=1.8, interval=3.2, route_index=r_sight_b)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"Benchmark #24 level validation failed: {warns}")
    return lvl


def build_prts_sight_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build dark Rhodes Island PRTS metallic deck hosting dual `main_15` + `main_12` env systems."""
    w, h = level.size
    b = (
        CustomMapBuilder.from_theme_pack("main_15-09", mode="standalone", map_size=(w, h))
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.14, 0.14, 0.17])  # Industrial Rhodes Island steel slate (`m15_09` parity)
        .set_albedo_gain(1.10)
    )
    # Dual non-conflicting env_system_new stacking (verified live by @ice-shader #243!):
    # 1) `env_v060_mainline15_prtsCtrl` + `tile_mpprts_enemy_born`
    # 2) `env_005_mainline12_sightSystem` + `mainline12_sightManager` + `map_tags=["main_12"]`
    b.apply_theme_mechanics("main_15-09", level)
    b.apply_theme_mechanics("main_12", level)
    b.enable_functional_tile_fallbacks(level, style_mode="auto")

    # Crisp Rhodes deck industrial lighting (`m15_09_vanilla.png` parity)
    b.apply_shadow_profile("enclosed_interior")
    b.set_sun(
        euler_deg=[20.0, 4.0, 110.0],
        color=[0.98, 0.95, 0.96],
        intensity=1.02,
        cast_shadows=True,
        shadow_strength=0.40,
    )
    b.set_ambient(
        sky=[0.74, 0.72, 0.76],
        equator=[0.62, 0.60, 0.63],
        ground=[0.44, 0.43, 0.45],
    )
    b.set_exposure(1.16)
    b.set_lighting_scales(tonemap_knee=1.30, spec_scale=0.35)

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Benchmark #24 map validation warnings: {warns}")
    return b


LUA_PRTS_SIGHT_PROBE = """
local traps = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Trap))
local t_counts = {}
for i = 0, traps.Length - 1 do
    local ok, tid = pcall(function() return traps[i].data.id end)
    if ok and tid then t_counts[tid] = (t_counts[tid] or 0) + 1 end
end
local tc_parts = {}
for k, v in pairs(t_counts) do table.insert(tc_parts, string.format("%s=%d", k, v)) end
table.sort(tc_parts)

local prts_tiles = 0
local m = CS.Torappu.Battle.Map.instance
if m then
    for r = 0, 7 do
        for c = 0, 11 do
            local tile = m:GetTile(r, c)
            if tile and tostring(tile.tileKey) == "tile_mpprts_enemy_born" then
                prts_tiles = prts_tiles + 1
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
local e_counts = {}
for i = 0, enemies.Length - 1 do
    local ok, ek = pcall(function() return enemies[i].data.key end)
    if ok and ek then e_counts[ek] = (e_counts[ek] or 0) + 1 end
end
local ec_parts = {}
for k, v in pairs(e_counts) do table.insert(ec_parts, string.format("%s=%d", k, v)) end
table.sort(ec_parts)

return string.format("prtsTiles=%d traps=[%s] chars=%d[%s] enemies=%d[%s]",
    prts_tiles, table.concat(tc_parts, ","),
    #c_info, table.concat(c_info, "; "),
    enemies.Length, table.concat(ec_parts, ","))
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark #24: Dual-Mechanic main_15 PRTS Reconstruction x main_12 Sight Recon"
    )
    parser.add_argument("--slot", default="sw_b2", help="Warm-player slot (default: sw_b2)")
    parser.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    parser.add_argument("--dry-run", action="store_true", help="Validate & export bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after run")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_prts_sight_level()
    builder = build_prts_sight_map(level)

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
    pre_png = V2_IMG_DIR / "mech_24_prts_sight_pre.png"
    live_png = V2_IMG_DIR / "mech_24_prts_sight_live.png"
    meta_out = V2_IMG_DIR / "mech_24_meta.json"
    slot_tmp = TMP_QA_ROOT / args.slot
    slot_tmp.mkdir(parents=True, exist_ok=True)
    pre_rebuild = slot_tmp / "mech24_pre_rebuild.png"

    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_24_prts_sight",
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

            # 1. Pre-combat capture: twin PRTS nodes, weakening node, ice-drink turret & Chapter 12 crates
            _settle_and_snap(sess, pre_png, pre_rebuild, frames=16)
            probe_pre = str(sess.lua_eval(LUA_PRTS_SIGHT_PROBE))

            # 2. Deploy defenders in South Sight lane (blocking & revealing disguised Chapter 12 spies!)
            #    + Eyjafjalla on central console `(4, 4)` + deployable `trap_229_mpcata` on North PRTS lane!
            sess.deploy("char_136_hsguma", 2, 5, direction="right", commit=True)
            sess.deploy("char_151_myrtle", 5, 6, direction="right", commit=True)
            sess.deploy("char_180_amgoat", 4, 4, direction="right", commit=True)
            sess.deploy("trap_229_mpcata", 5, 4, direction="right", commit=True)

            # 3. Step live 30Hz combat (~10s) so PRTS constructs clash in North & Chapter 12 civilians/spies
            #    reveal their identities under `mainline12_sightSystem` in South!
            step_res = sess.step(frames=300, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(live_png)
            probe_live = str(sess.lua_eval(LUA_PRTS_SIGHT_PROBE))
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
        "benchmark_id": "mech_24_prts_sight",
        "title": "Benchmark #24 — Dual-Mechanic main_15 PRTS Reconstruction x main_12 Sight Recon (30Hz Live)",
        "tier": 1,
        "theme_visuals": "main_15-09",
        "theme_mechanics": ["main_15-09", "main_12"],
        "env_systems": ["env_v060_mainline15_prtsCtrl", "env_005_mainline12_sightSystem"],
        "global_buffs": ["mainline12_sightManager"],
        "map_tags": ["main_12"],
        "grid_size": list(level.size),
        "functional_elements": {
            "tiles": ["tile_mpprts_enemy_born"],
            "traps": ["trap_227_mpweak", "trap_230_mpcatab", "trap_229_mpcata", "trap_111_wdfarm"],
            "enemies": [
                "enemy_10072_mpprhd", "enemy_10073_mpcar", "enemy_10077_mpbarr",
                "enemy_1313_wdfmr", "enemy_1314_wdnjd", "enemy_1315_wdyjd", "enemy_1316_wdpjd",
            ],
        },
        "pre_image": "images/mech_24_prts_sight_pre.png",
        "live_image": "images/mech_24_prts_sight_live.png",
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
        "dual_prts_sight_30hz_telemetry": {
            "frame_live": st_live.get("frame"),
            "probe_pre": probe_pre,
            "probe_live": probe_live,
            "prts_nodes_present": "prtsTiles=2" in probe_live,
            "both_wings_traps_active": ("trap_227_mpweak" in probe_live and "trap_111_wdfarm" in probe_live),
        },
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }
    meta_out.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"DONE Benchmark #24 ({meta['elapsed_seconds']}s): PRE={meta['pre_rgb_mean']} LIVE={meta['live_rgb_mean']} "
        f"errs={meta['runtime']['errors']}\n  PRE:  {probe_pre}\n  LIVE: {probe_live}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
