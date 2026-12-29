#!/usr/bin/env python3
"""Benchmark #6: act12side Dossoles Tide & Floating Water Platforms (Tier 0/1 Water Mechanics).

Zero-donor 12x8 sunlit Dossoles waterfront arena authored purely via structured
`CustomLevelBuilder` + `CustomMapBuilder.from_theme_pack("act12side", mode="standalone")` +
`apply_theme_mechanics("act12side", lvl)` (ZERO `from_ascii`, `preserve_backdrop=False`):

  - Authentic Dossoles `map_tags=["water"]` + sparkling official `act12side:MT_Dosshore_water_01`
    stylized turquoise water across the central `tile_deepsea` harbor canal
  - Live Low-Tide -> High-Tide transition via official `trap_042_tidectrl` (`hidden=True` in pre,
    activated live via wave `ACTIVATE_PREDEFINED` action with `duration=30.0` &
    `sea_drown[enemy].damage=14000.0`)
  - Official `trap_040_canoe` floating water platforms (pre-placed + player-deployable `tokenCards`)
    allowing `char_136_hsguma` & `char_151_myrtle` to deploy directly over `tile_deepsea` and
    intercept Dossoles boat/diver enemies (`enemy_1162_magmot`, `enemy_1158_divman`,
    `enemy_1159_swfmob`) live at 30Hz!

Outputs (under `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/`):
  - `mech_06_tide_pre.png`    (low tide calm turquoise canal + floating canoe platform)
  - `mech_06_tide_live.png`   (high tide active + operators deployed on canoes fighting motorboats!)
  - `mech_06_meta.json`       (30Hz telemetry: tidectrl activation, canoes, deepsea operator deploy)
  - Portable bundle: `ark-battle/exports/custom_map_bundles/mech_06_dossoles_tide/`

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_06_dossoles_tide.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_06_dossoles_tide.py --slot sw_mech_a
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
BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_06_dossoles_tide").resolve()

OPERATORS: list[dict[str, Any]] = [
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 0},
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
]


def build_tide_level() -> CustomLevelBuilder:
    """Author a 12x8 Dossoles harbor canal & tide arena via structured SDK calls."""
    lvl = CustomLevelBuilder(
        12,
        8,
        default_tile="tile_road",
        level_id="Custom/mech_06_dossoles_tide",
        initial_cost=65,
        max_cost=99,
        life_points=10,
        character_limit=9,
        random_seed=120606,
    )

    # Outer Dossoles resort promenade walls & West/East seawall ends
    lvl.fill_rect(7, 1, 7, 10, "tile_wall")
    lvl.fill_rect(0, 1, 0, 10, "tile_wall")
    for r in range(8):
        lvl.set_tile(r, 0, "tile_forbidden")
        lvl.set_tile(r, 11, "tile_forbidden")

    # Boardwalk sniper balconies overlooking the central deep-sea canal
    lvl.fill_rect(6, 2, 6, 3, "tile_wall")
    lvl.fill_rect(1, 2, 1, 3, "tile_wall")
    lvl.fill_rect(6, 8, 6, 9, "tile_wall")
    lvl.fill_rect(1, 8, 1, 9, "tile_wall")

    # Central 4-column Deep-Sea Flooded Canal (rows 1..6, cols 4..7)
    # Official act12side_08/09 uses buildableType=3 (ALL) on canoe-deployable tile_deepsea!
    for r in range(1, 7):
        for c in range(4, 8):
            lvl.set_functional_tile(r, c, "tile_deepsea", buildable_type=3)

    # Authentic Dossoles wooden dock planks leading onto the West quay
    lvl.set_functional_tile(4, 3, "tile_woodrd")
    lvl.set_functional_tile(3, 3, "tile_woodrd")
    lvl.set_functional_tile(4, 8, "tile_woodrd")
    lvl.set_functional_tile(3, 8, "tile_woodrd")

    # Official Deep-Sea Controller (`sktok_tidectrl_3`, skill_index=2, hidden=False):
    # applies `trap_sea_drown[enemy]` on `under_sea[tile]` so non-`buff_swim` waders/divers
    # (`divman`/`swfmob`) sink to z=+0.70 while `buff_swim` motorboats (`magmot`) ride at z=+0.20!
    lvl.add_trap(
        "trap_042_tidectrl",
        0,
        1,
        direction="UP",
        hidden=False,
        skill_index=2,
        alias="trap_042_tidectrl#deepsea",
        extra_bb=[
            {"key": "sea_drown[enemy].damage", "value": 14000.0, "valueStr": None},
        ],
    )
    # Official High-Tide Controller (`sktok_tidectrl_2`, skill_index=1, hidden=True at pre-combat):
    # activated live at t=2.0s via ACTIVATE_PREDEFINED to animate water Z rise (Low Tide -> High Tide)!
    lvl.add_trap(
        "trap_042_tidectrl",
        0,
        0,
        direction="UP",
        hidden=True,
        skill_index=1,
        alias="trap_042_tidectrl#1",
        extra_bb=[
            {"key": "duration", "value": 30.0, "valueStr": None},
            {"key": "sea_drown[enemy].damage", "value": 14000.0, "valueStr": None},
        ],
    )
    # Pre-placed floating buoy platform (`trap_040_canoe`) anchored in South canal + 6 deployable cards
    lvl.add_trap("trap_040_canoe", 2, 5, direction="UP", hidden=False, alias="trap_040_canoe#1")
    lvl.add_token_card("trap_040_canoe", initial_cnt=6)
    lvl.add_token_card("trap_046_oxygen", initial_cnt=0)

    # Portals: West defense quay & East resort entry gates
    lvl.set_tile(4, 0, "tile_end")
    lvl.set_tile(3, 0, "tile_end")
    lvl.set_tile(5, 11, "tile_start")
    lvl.set_tile(2, 11, "tile_start")

    # Routes crossing straight across the flooded `tile_deepsea` canal:
    # - r_north: motorboats (buff_swim, z=+0.20, unmasked on water surface) along row 5
    # - r_south: divers (no buff_swim, z=+0.70, Swim mode + cyan-masked) along row 2-3
    # - r_mid:   waders (no buff_swim, z=+0.70, cyan-masked in canal vs z=0.0 on dry East road!)
    r_north = lvl.add_route((5, 11), (4, 0), checkpoints=[(5, 8), (5, 6), (5, 4), (4, 3), (4, 1)])
    r_south = lvl.add_route((2, 11), (3, 0), checkpoints=[(2, 8), (3, 7), (3, 5), (3, 3), (3, 1)])
    r_mid = lvl.add_route((5, 11), (3, 0), checkpoints=[(4, 9), (4, 7), (4, 5), (4, 4), (3, 2)])

    # Activate High Tide live at t=2.0s after pre-combat capture!
    lvl.add_wave_action("ACTIVATE_PREDEFINED", key="trap_042_tidectrl#1", pre_delay=2.0)

    # Authentic Dossoles enemies: motorboat raiders, deep-sea divers & swift mercenaries
    lvl.add_spawn("enemy_1162_magmot", count=4, pre_delay=0.8, interval=3.0, route_index=r_north)
    lvl.add_spawn("enemy_1158_divman", count=4, pre_delay=0.8, interval=2.6, route_index=r_south)
    lvl.add_spawn("enemy_1159_swfmob", count=5, pre_delay=1.2, interval=2.2, route_index=r_mid)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"Benchmark #6 level validation failed: {warns}")
    return lvl


def build_tide_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build sunlit Dossoles waterfront arena with official `MT_Dosshore_water_01` & `act12side` mechanics."""
    w, h = level.size
    b = (
        CustomMapBuilder.from_theme_pack("act12side", mode="standalone", map_size=(w, h))
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.14, 0.44, 0.62])  # Sunlit tropical Caribbean turquoise horizon
        .set_albedo_gain(1.06)
    )
    # Injects map_tags=["water"] + authentic act12side tile_woodrd overrides!
    b.apply_theme_mechanics("act12side", level)
    b.enable_functional_tile_fallbacks(level, style_mode="auto")

    # Carve open recessed deep-sea canal on `tile_deepsea` (suppress solid z=0.0 floor slab so
    # `MT_Dosshore_water_01` sits crisply BELOW z=0.0 like real vanilla DH-8 and NEVER clips `trap_040_canoe`!)
    b.set_tile_key_style("tile_deepsea", {"hide_base_cell": True, "hide_base_surface": True})

    # Real official Dossoles stylized turquoise water (`MT_Dosshore_water_01`) with FULL Option B:
    # - Real verbatim `act12side` sunlit sand seabed (`TX_Doss_shore_sandground`, auto-inherited!)
    # - `distort_enable=True` (AfterForwardOpaque `_HGUnderWaterTex` seabed refraction)
    # - `spine_intersect=True` (`Skeleton-AlphaSplit-Water` + `HG_WATER_INTERSECT` cyan masking + meniscus!)
    # - `dynamic_tide=True` (live Low-Tide -> High-Tide water Z elevation wired to `Act12SideTideCtrlAnimator`!)
    # - Vanilla DH-7 parity heights: `surface_z=+0.235` (motorboats z=+0.20 float ABOVE surface,
    #   divers/waders z=+0.70 sink deeply BELOW surface onto seabed at z=+0.715, canoe ops dry at z=0.0!)
    b.add_water_region(
        1,
        4,
        6,
        7,
        water="act12side:MT_Dosshore_water_01",
        surface_z=0.235,
        basin_depth=0.48,
        spine_intersect=True,
        spine_intersect_mode="water",
        spine_intersect_scope="global",
        spine_tint_color=[0.0, 0.5431, 0.7721, 0.547],
        spine_height_tweak=0.8,
        spine_height_offset=0.0,
        distort_enable=True,
        dynamic_tide=True,
        name="dossoles_canal_water",
    )

    # Sunlit tropical Dossoles daylight with crisp ocean shadows
    b.apply_shadow_profile("outdoor_crisp")
    b.set_sun(
        euler_deg=[38.0, -34.0, -16.0],
        color=[1.0, 0.96, 0.88],
        intensity=1.26,
        cast_shadows=True,
        shadow_strength=0.52,
    )
    b.set_ambient(
        sky=[0.56, 0.78, 0.94],
        equator=[0.48, 0.62, 0.72],
        ground=[0.30, 0.36, 0.40],
    )
    b.set_exposure(1.14)
    b.set_lighting_scales(tonemap_knee=1.35, spec_scale=0.45)

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Benchmark #6 map validation warnings: {warns}")
    return b


LUA_TIDE_PROBE = """
local Shader = CS.UnityEngine.Shader
local water_z = Shader.GetGlobalFloat(Shader.PropertyToID("_HGWaterSurfaceZ"))
local h_tweak = Shader.GetGlobalFloat(Shader.PropertyToID("_HGSpineHeightTweak"))
local h_off = Shader.GetGlobalFloat(Shader.PropertyToID("_HGSpineHeightOffset"))
local kw_int = "n/a"
local kw_dist = "n/a"
pcall(function()
    if Shader.IsKeywordEnabled then
        kw_int = tostring(Shader.IsKeywordEnabled("HG_WATER_INTERSECT"))
        kw_dist = tostring(Shader.IsKeywordEnabled("HG_WATER_DISTORT"))
    end
end)
local we_cnt = 0
local we_dist = false
local we_spint = false
pcall(function()
    local wes = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Rendering.HGSceneWaterEffect))
    we_cnt = wes.Length
    local bf = CS.System.Reflection.BindingFlags
    local flags = bf.Public + bf.NonPublic + bf.Instance
    for i = 0, wes.Length - 1 do
        local t = wes[i]:GetType()
        local f = t:GetField("_profile", flags) or t:GetField("profile", flags)
        local p = f and f:GetValue(wes[i]) or nil
        if p then
            if p.distortEnable then we_dist = true end
            if p.spineIntersect then we_spint = true end
        end
    end
end)

local function unit_spine_info(go)
    local mrs = go:GetComponentsInChildren(typeof(CS.UnityEngine.MeshRenderer), true)
    for j = 0, mrs.Length - 1 do
        local mat = mrs[j].sharedMaterial
        if mat and mat.shader and string.find(mat.shader.name, "Spine") then
            local onw = mat:HasProperty("_SpineOnWaterTile") and mat:GetFloat("_SpineOnWaterTile") or -1
            return mat.shader.name, onw
        end
    end
    return "none", -1
end

local traps = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Trap))
local tide_cnt = 0
local tide_alive = 0
local canoe_pos = {}
for i = 0, traps.Length - 1 do
    local t = traps[i]
    local ok, tid = pcall(function() return t.data.id end)
    if ok and tid == "trap_042_tidectrl" then
        tide_cnt = tide_cnt + 1
        local oka, al = pcall(function() return t.isAlive end)
        if oka and al then tide_alive = tide_alive + 1 end
    elseif ok and tid == "trap_040_canoe" then
        local gp = t.gridPosition
        table.insert(canoe_pos, string.format("(%d,%d)", gp.row, gp.col))
    end
end
local chars = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Character))
local char_pos = {}
local m = CS.Torappu.Battle.Map.instance
for i = 0, chars.Length - 1 do
    local ch = chars[i]
    local ok, cid = pcall(function() return ch.data.id end)
    if ok and cid then
        local gp = ch.gridPosition
        if cid == "trap_040_canoe" then
            table.insert(canoe_pos, string.format("(%d,%d)", gp.row, gp.col))
        elseif string.sub(cid, 1, 5) == "char_" then
            local tile = m:GetTile(gp.row, gp.col)
            local tk = tile and tile.tileKey or "nil"
            local wz = ch.transform.position.z
            local sh, onw = unit_spine_info(ch.gameObject)
            table.insert(char_pos, string.format("%s@(%d,%d:%s:z=%.2f:%s:w=%.0f)", cid, gp.row, gp.col, tk, wz, sh:gsub("Torappu/Spine/", ""), onw))
        end
    end
end
local enemies = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
local e_pos = {}
for i = 0, enemies.Length - 1 do
    local e = enemies[i]
    local ok, ek = pcall(function() return e.data.key end)
    if ok and ek then
        local gp = e.gridPosition
        local tile = m:GetTile(gp.row, gp.col)
        local tk = tile and tile.tileKey or "nil"
        local wz = e.transform.position.z
        local sh, onw = unit_spine_info(e.gameObject)
        table.insert(e_pos, string.format("%s@(%d,%d:%s:z=%.2f:%s:w=%.0f)", ek, gp.row, gp.col, tk, wz, sh:gsub("Torappu/Spine/", ""), onw))
    end
end
return string.format("globals(waterZ=%.3f,tweak=%.2f,off=%.2f,we=%d,spInt=%s,dist=%s,kwInt=%s,kwDist=%s) tide=%d/%d canoes=%d[%s] chars=%d[%s] enemies=%d[%s]",
    water_z, h_tweak, h_off, we_cnt, tostring(we_spint), tostring(we_dist), kw_int, kw_dist,
    tide_alive, tide_cnt, #canoe_pos, table.concat(canoe_pos, ","),
    #char_pos, table.concat(char_pos, "; "),
    #e_pos, table.concat(e_pos, "; "))
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #6: act12side Dossoles Tide & Water Platforms (Option B)")
    parser.add_argument("--slot", default="sw_b1", help="Warm-player slot (default: sw_b1)")
    parser.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    parser.add_argument("--dry-run", action="store_true", help="Validate & export bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after run")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_tide_level()
    builder = build_tide_map(level)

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
    pre_png = V2_IMG_DIR / "mech_06_tide_pre.png"
    live_png = V2_IMG_DIR / "mech_06_tide_live.png"
    meta_out = V2_IMG_DIR / "mech_06_meta.json"
    slot_tmp = TMP_QA_ROOT / args.slot
    slot_tmp.mkdir(parents=True, exist_ok=True)
    pre_rebuild = slot_tmp / "mech06_pre_rebuild.png"

    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_06_dossoles_tide",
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

            # 1. Pre-tide calm capture (before t=2.0s ACTIVATE_PREDEFINED on trap_042_tidectrl#1)
            _settle_and_snap(sess, pre_png, pre_rebuild, frames=14)
            probe_pre = str(sess.lua_eval(LUA_TIDE_PROBE))

            # 2. Deploy a floating `trap_040_canoe` onto `tile_deepsea (4, 5)` + deploy Hoshiguma onto it!
            #    Also deploy Myrtle onto pre-placed canoe `(2, 5)` and Eyja on boardwalk `(6, 2)`!
            sess.deploy("trap_040_canoe", 4, 5, direction="up", commit=True)
            sess.step(frames=8, mode="realtime", include_trace=False)
            sess.deploy("char_136_hsguma", 4, 5, direction="right", commit=True)
            sess.deploy("char_151_myrtle", 2, 5, direction="right", commit=True)
            sess.deploy("char_180_amgoat", 6, 2, direction="right", commit=True)

            # 3. Step live 30Hz combat past High Tide trigger so multiple divers/waders (cyan-masked at z=+0.70)
            #    and motorboats (unmasked at z=+0.20) clash clearly inside the sunlit refracted canal!
            step_res = sess.step(frames=450, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(live_png)
            probe_live = str(sess.lua_eval(LUA_TIDE_PROBE))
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
        "benchmark_id": "mech_06_dossoles_tide",
        "title": "Benchmark #6 — act12side Dossoles Tide & Floating Water Platforms (30Hz Live)",
        "tier": 1,
        "theme_visuals": "act12side",
        "theme_mechanics": ["act12side"],
        "map_tags": ["water"],
        "official_water": "act12side:MT_Dosshore_water_01",
        "grid_size": list(level.size),
        "functional_elements": {
            "tiles": ["tile_deepsea", "tile_woodrd"],
            "traps": ["trap_042_tidectrl", "trap_040_canoe"],
            "enemies": ["enemy_1162_magmot", "enemy_1158_divman", "enemy_1159_swfmob"],
        },
        "pre_image": "images/mech_06_tide_pre.png",
        "live_image": "images/mech_06_tide_live.png",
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
        "tide_30hz_telemetry": {
            "frame_live": st_live.get("frame"),
            "probe_pre_tide": probe_pre,
            "probe_live_high_tide": probe_live,
            "tide_activated": ("tide=2/2" in probe_live) or ("tide=1/1" in probe_live),
            "tide_water_z_rose": ("waterZ=0.235" in probe_pre and "waterZ=0.135" in probe_live),
            "deepsea_canoe_deploy_verified": "char_136_hsguma@(4,5:tile_deepsea" in probe_live,
            "option_b_spine_intersect_active": ("we=1" in probe_live and "Skeleton-AlphaSplit-Water" in probe_live),
            "option_b_refraction_configured": bool((cfg.get("water_layers") or [{}])[0].get("distort_enable")),
        },
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }
    meta_out.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"DONE Benchmark #6 ({meta['elapsed_seconds']}s): PRE={meta['pre_rgb_mean']} LIVE={meta['live_rgb_mean']} "
        f"errs={meta['runtime']['errors']}\n  PRE:  {probe_pre}\n  LIVE: {probe_live}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
