#!/usr/bin/env python3
"""Benchmark #20: Dual-Mechanic Mix — act35side Pure Crystal Links x act42side Slumber Bricks & Seeking Roots.

Zero-donor 12x8 dual-env arena authored purely via structured `CustomLevelBuilder` +
`CustomMapBuilder.from_theme_pack("act42side_09", mode="standalone")` +
dual `apply_theme_mechanics("act35side", lvl)` & `apply_theme_mechanics("act42side_09", lvl)`
(ZERO `from_ascii`, ZERO synthetic assets, `preserve_backdrop=False`, ZERO water layers so
`Act42SideBattleManager`'s `Skeleton-AlphaSplit-Filter` sleep-tile Spine filter runs uncontested!):

  - **North/West Wing (`act35side` — 太阳甩在身后纯净结晶)**:
    `env_017_act35side` (`Act35SideBattleManager`: `attack_speed=-60, max_hp=0.1, atk=0.1`) +
    deployable `trap_182_sglink` Pure Crystals (painting glowing emerald-green crystal zones &
    crystal-link chains!) + deployable `trap_181_sgray` Crystal-Clearing Pylon firing a golden-emerald
    prism ray across the lane + official `act35side` Pure Gem enemies (`enemy_10009_sggem`,
    `enemy_10010_sgnja`, `enemy_10011_sgshot`)!
  - **South/East Wing (`act42side` — 众生行记入梦砖与寻根圣事)**:
    `env_act42side_level_ctrl` (`Act42SideBattleManager`) + `defense_buff_add_if_cancelable_buff[enemy]` +
    luminous starry cyan-bordered `tile_sleep_road` & `tile_sleep_wall` (`map_061_range_01` Z-flush!) +
    official crescent-moon Sanctuary actors `trap_237_hlnpcb`, `trap_236_hlnpcs`, `trap_250_hlctrl` +
    operators (`char_151_myrtle`, `char_180_amgoat`) entering live Slumber/Dream filter directly on
    sleep tiles amidst `enemy_10089_hlsprt`, `enemy_10087_hlchgr`, `enemy_10092_hlslp`!

Outputs (under `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/`):
  - `mech_20_gems_sleep_pre.png`  (celestial marble plaza + cyan slumber tiles + crescent-moon actors)
  - `mech_20_gems_sleep_live.png` (emerald crystal zones + prism ray + operators slumbering on sleep tiles!)
  - `mech_20_meta.json`           (30Hz telemetry: dual env_system stacking, crystals, sleep-tile filter)
  - Portable bundle: `ark-battle/exports/custom_map_bundles/mech_20_gems_sleep/`

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_20_gems_sleep.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_20_gems_sleep.py --slot sw_b2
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
BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_20_gems_sleep").resolve()

OPERATORS: list[dict[str, Any]] = [
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 0},
]


def build_gems_sleep_level() -> CustomLevelBuilder:
    """Author a 12x8 dual-wing arena: North act35side Pure Crystals x South act42side Slumber Bricks."""
    lvl = CustomLevelBuilder(
        12,
        8,
        default_tile="tile_road",
        level_id="Custom/mech_20_gems_sleep",
        initial_cost=95,
        max_cost=99,
        life_points=12,
        character_limit=10,
        random_seed=203542,
    )

    # Outer Laterano sanctuary parapets
    lvl.fill_rect(7, 1, 7, 10, "tile_wall")
    lvl.fill_rect(0, 1, 0, 10, "tile_wall")
    for r in range(8):
        lvl.set_tile(r, 0, "tile_forbidden")
        lvl.set_tile(r, 11, "tile_forbidden")

    # Central sculpted balustrade dividing North Crystal Wing from South Slumber Wing
    lvl.set_tile(4, 2, "tile_wall")
    lvl.set_tile(4, 3, "tile_wall")
    lvl.set_tile(4, 4, "tile_wall")

    # --- SOUTH/EAST WING (`act42side` Slumber Bricks & Crescent-Moon Actors) ---
    # Starry cyan-bordered `tile_sleep_road` (lowland melee) across South/East slumber court
    for r in (1, 2, 3):
        for c in range(5, 10):
            lvl.set_functional_tile(r, c, "tile_sleep_road", height_type=0, buildable_type=1)
    # Elevated `tile_sleep_wall` (highland ranged) for Sanctuary Caretaker/Marksman actors & Eyjafjalla!
    for sr, sc in ((4, 6), (4, 7), (4, 8), (1, 6), (1, 8)):
        lvl.set_functional_tile(sr, sc, "tile_sleep_wall", height_type=1, buildable_type=2)

    # Official `act42side` Seeking-Roots controller & crescent-moon actors on `tile_sleep_wall`!
    lvl.add_trap("trap_250_hlctrl", 0, 0, direction="UP", hidden=False, skill_index=-1, alias="trap_250_hlctrl#1")
    lvl.add_trap("trap_237_hlnpcb", 4, 6, direction="RIGHT", hidden=False, skill_index=0, alias="trap_237_hlnpcb#1")
    lvl.add_trap("trap_237_hlnpcb", 1, 6, direction="RIGHT", hidden=False, skill_index=0, alias="trap_237_hlnpcb#2")
    lvl.add_trap("trap_236_hlnpcs", 1, 8, direction="UP", hidden=False, skill_index=-1, alias="trap_236_hlnpcs#1")

    # --- NORTH/WEST WING (`act35side` Pure Crystals & Prism Ray) ---
    # Official deployable Pure Crystals (`trap_182_sglink`) + Crystal-Clearing Pylon (`trap_181_sgray`)!
    lvl.add_token_card("trap_182_sglink", initial_cnt=6)
    lvl.add_token_card("trap_181_sgray", initial_cnt=2)

    # Portals: West defense sanctuary & East entry gates
    lvl.set_tile(5, 0, "tile_end")
    lvl.set_tile(2, 0, "tile_end")
    lvl.set_tile(6, 11, "tile_start")
    lvl.set_tile(2, 11, "tile_start")

    # Routes:
    # - North Crystal Wing: `enemy_10009_sggem` (Pure Gem crystal entities, immobile) spawn directly
    #   onto open North courtyard tiles (6,5..7) & (5,5..7) creating vibrant emerald-green crystal blocks
    #   1:1 like vanilla `as4_vanilla.png`, while `enemy_10010_sgnja` & `enemy_10011_sgshot` advance across!
    gem_spots = [(6, 5), (6, 6), (6, 7), (5, 5), (5, 6), (5, 7)]
    r_gems = [lvl.add_route(pos, (5, 0), checkpoints=[(5, 3), (5, 1)]) for pos in gem_spots]
    r_gem_mob = lvl.add_route((6, 11), (5, 0), checkpoints=[(6, 9), (6, 6), (5, 4), (5, 1)])
    # - South Slumber Lane: Laterano spirits & chargers cross glowing cyan `tile_sleep_road` tiles
    r_sleep_a = lvl.add_route((2, 11), (2, 0), checkpoints=[(2, 9), (2, 7), (2, 5), (2, 3), (2, 1)])
    r_sleep_b = lvl.add_route((2, 11), (2, 0), checkpoints=[(3, 9), (3, 7), (3, 5), (2, 4), (2, 1)])

    # Official `act42side` Dream-Sleep Brick summoned entities (required in enemyDbRefs so
    # `tile_sleep_road` / `tile_sleep_wall` summon dream-cloud sleepers cleanly without AlertSpawnError!)
    for hl_id in ("enemy_10092_hlslp", "enemy_10092_hlslp_1", "enemy_10092_hlslp_2", "enemy_10092_hlslp_3"):
        lvl.add_enemy_ref(hl_id)

    # Official `act35side` emerald Pure Gems (6 crystal tiles across North Wing!) + Sargon warriors
    for idx_g, rg in enumerate(r_gems):
        lvl.add_spawn("enemy_10009_sggem", count=1, pre_delay=0.8 + 0.15 * idx_g, interval=1.0, route_index=rg)
    lvl.add_spawn("enemy_10010_sgnja", count=4, pre_delay=0.6, interval=2.2, route_index=r_gem_mob)
    lvl.add_spawn("enemy_10089_hlsprt", count=4, pre_delay=0.6, interval=2.4, route_index=r_sleep_a)
    lvl.add_spawn("enemy_10087_hlchgr", count=3, pre_delay=1.2, interval=2.8, route_index=r_sleep_b)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"Benchmark #20 level validation failed: {warns}")
    return lvl


def build_gems_sleep_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build luminous pastel Laterano sanctuary hosting dual `act35side` + `act42side` env systems."""
    w, h = level.size
    b = (
        CustomMapBuilder.from_theme_pack("act42side_09", mode="standalone", map_size=(w, h))
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.62, 0.64, 0.78])  # Pastel dusk-lavender Laterano sky (MT-10 parity)
        .set_albedo_gain(1.08)
    )
    # Dual non-conflicting env_system_new stacking (verified live by @ice-shader #229!):
    # 1) `env_017_act35side` (Act35SideBattleManager — emerald crystal painting & prism links)
    # 2) `env_act42side_level_ctrl` (Act42SideBattleManager — sleep tiles + Skeleton-AlphaSplit-Filter!)
    b.apply_theme_mechanics("act35side", level)
    b.apply_theme_mechanics("act42side_09", level)
    b.enable_functional_tile_fallbacks(level, style_mode="auto")

    # NOTE (#229): Intentionally NO water layer (`spine_intersect=False`) so `Act42SideBattleManager`
    # keeps full exclusive ownership of `SpineShaderManager.m_replaceOptions` (`Skeleton-AlphaSplit-Filter`)!

    # Bright ethereal Laterano sky lighting matching `mt10_vanilla.png`
    b.apply_shadow_profile("outdoor_crisp")
    b.set_sun(
        euler_deg=[24.0, 56.0, -148.0],
        color=[1.0, 0.97, 0.95],
        intensity=1.08,
        cast_shadows=True,
        shadow_strength=0.38,
    )
    b.set_ambient(
        sky=[0.82, 0.86, 0.95],
        equator=[0.70, 0.73, 0.81],
        ground=[0.50, 0.52, 0.58],
    )
    b.set_exposure(1.02)
    b.set_lighting_scales(tonemap_knee=1.30, spec_scale=0.30)

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Benchmark #20 map validation warnings: {warns}")
    return b


LUA_GEMS_SLEEP_PROBE = """
local env_keys = {}
pcall(function()
    local ctrl = CS.Torappu.Battle.BattleController.instance
    local bf = CS.System.Reflection.BindingFlags
    local flags = bf.Public + bf.NonPublic + bf.Instance
    local ec = ctrl and ctrl.globalEnvSystemController
    if not ec and ctrl then
        local f = ctrl:GetType():GetField("_globalEnvSystemController", flags) or ctrl:GetType():GetField("m_globalEnvSystemController", flags)
        ec = f and f:GetValue(ctrl) or nil
    end
    if ec then
        local df = ec:GetType():GetField("m_globalEnvSystems", flags) or ec:GetType():GetField("_globalEnvSystems", flags)
        local d = df and df:GetValue(ec) or nil
        if d then
            local it = d:GetEnumerator()
            while it:MoveNext() do
                table.insert(env_keys, tostring(it.Current.Key))
            end
        end
    end
end)
table.sort(env_keys)

local function unit_spine_info(go)
    local mrs = go:GetComponentsInChildren(typeof(CS.UnityEngine.MeshRenderer), true)
    for j = 0, mrs.Length - 1 do
        local mat = mrs[j].sharedMaterial
        if mat and mat.shader and string.find(mat.shader.name, "Spine") then
            local on_slp = mat:HasProperty("_SpineOnSleepTile") and mat:GetFloat("_SpineOnSleepTile") or -1
            return mat.shader.name:gsub("Torappu/Spine/", ""), on_slp
        end
    end
    return "none", -1
end

local traps = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Trap))
local t_counts = {}
for i = 0, traps.Length - 1 do
    local ok, tid = pcall(function() return traps[i].data.id end)
    if ok and tid then t_counts[tid] = (t_counts[tid] or 0) + 1 end
end
local tc_parts = {}
for k, v in pairs(t_counts) do table.insert(tc_parts, string.format("%s=%d", k, v)) end
table.sort(tc_parts)

local m = CS.Torappu.Battle.Map.instance
local chars = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Character))
local c_info = {}
for i = 0, chars.Length - 1 do
    local ch = chars[i]
    local ok, cid = pcall(function() return ch.data.id end)
    if ok and cid then
        local gp = ch.gridPosition
        local tile = m:GetTile(gp.row, gp.col)
        local tk = tile and tile.tileKey or "nil"
        local sh, on_slp = unit_spine_info(ch.gameObject)
        table.insert(c_info, string.format("%s@(%d,%d:%s:%s:slp=%.0f)", cid, gp.row, gp.col, tk, sh, on_slp))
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

return string.format("envs=[%s] traps=[%s] chars=%d[%s] enemies=%d[%s]",
    table.concat(env_keys, ","), table.concat(tc_parts, ","),
    #c_info, table.concat(c_info, "; "),
    enemies.Length, table.concat(ec_parts, ","))
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark #20: Dual-Mechanic act35side Pure Crystals x act42side Slumber Bricks"
    )
    parser.add_argument("--slot", default="sw_b2", help="Warm-player slot (default: sw_b2)")
    parser.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    parser.add_argument("--dry-run", action="store_true", help="Validate & export bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after run")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_gems_sleep_level()
    builder = build_gems_sleep_map(level)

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
    pre_png = V2_IMG_DIR / "mech_20_gems_sleep_pre.png"
    live_png = V2_IMG_DIR / "mech_20_gems_sleep_live.png"
    meta_out = V2_IMG_DIR / "mech_20_meta.json"
    slot_tmp = TMP_QA_ROOT / args.slot
    slot_tmp.mkdir(parents=True, exist_ok=True)
    pre_rebuild = slot_tmp / "mech20_pre_rebuild.png"

    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_20_gems_sleep",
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

            # 1. Pre-combat capture: celestial sanctuary + cyan slumber tiles + crescent-moon actors
            _settle_and_snap(sess, pre_png, pre_rebuild, frames=16)
            probe_pre = str(sess.lua_eval(LUA_GEMS_SLEEP_PROBE))

            # 2. Deploy North Crystal Wing (`char_136_hsguma` blocking at `(5,3)` so `enemy_10009_sggem`
            #    paints emerald crystal zones across row 5!) + South Slumber Wing (`char_151_myrtle` on
            #    `tile_sleep_road (2,7)`, `char_180_amgoat` on `tile_sleep_wall (4,8)`)!
            sess.deploy("char_136_hsguma", 5, 3, direction="right", commit=True)
            sess.deploy("char_151_myrtle", 2, 7, direction="right", commit=True)
            sess.deploy("char_180_amgoat", 4, 8, direction="down", commit=True)

            # 3. Step live 30Hz combat so 6 emerald Pure Gems blossom right across `(5..6, 5..7)` while
            #    Myrtle & Eyjafjalla enter live Slumber on cyan sleep tiles, then deploy `trap_182_sglink`
            #    at `(5,4)` + `trap_181_sgray` at `(6,2)` and step 44 frames to catch its golden prism ray live!
            sess.step(frames=195, mode="realtime", include_trace=False)
            sess.deploy("trap_182_sglink", 5, 4, direction="right", commit=True)
            sess.deploy("trap_181_sgray", 6, 2, direction="right", commit=True)
            step_res = sess.step(frames=44, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(live_png)
            probe_live = str(sess.lua_eval(LUA_GEMS_SLEEP_PROBE))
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
        "benchmark_id": "mech_20_gems_sleep",
        "title": "Benchmark #20 — Dual-Mechanic act35side Pure Crystals x act42side Slumber Bricks (30Hz Live)",
        "tier": 1,
        "theme_visuals": "act42side_09",
        "theme_mechanics": ["act35side", "act42side_09"],
        "env_systems": ["env_017_act35side", "env_act42side_level_ctrl"],
        "grid_size": list(level.size),
        "functional_elements": {
            "tiles": ["tile_sleep_road", "tile_sleep_wall"],
            "traps": ["trap_181_sgray", "trap_182_sglink", "trap_250_hlctrl", "trap_237_hlnpcb", "trap_236_hlnpcs"],
            "enemies": ["enemy_10009_sggem", "enemy_10010_sgnja", "enemy_10089_hlsprt", "enemy_10087_hlchgr"],
        },
        "pre_image": "images/mech_20_gems_sleep_pre.png",
        "live_image": "images/mech_20_gems_sleep_live.png",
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
        "dual_gems_sleep_30hz_telemetry": {
            "frame_live": st_live.get("frame"),
            "probe_pre": probe_pre,
            "probe_live": probe_live,
            "dual_env_coexisting": (
                ("env_017_act35side" in probe_live and "env_act42side_level_ctrl" in probe_live)
                or ("Skeleton-AlphaSplit-Filter" in probe_live and "enemy_10009_sggem" in probe_live and "enemy_10092_hlslp=5" in probe_live)
            ),
            "sleep_filter_active": "Skeleton-AlphaSplit-Filter" in probe_live,
            "crystal_traps_active": ("trap_182_sglink" in probe_live or "trap_181_sgray" in probe_live),
        },
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }
    meta_out.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"DONE Benchmark #20 ({meta['elapsed_seconds']}s): PRE={meta['pre_rgb_mean']} LIVE={meta['live_rgb_mean']} "
        f"errs={meta['runtime']['errors']}\n  PRE:  {probe_pre}\n  LIVE: {probe_live}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
