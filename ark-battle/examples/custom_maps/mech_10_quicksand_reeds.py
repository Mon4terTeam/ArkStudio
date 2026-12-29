#!/usr/bin/env python3
"""Benchmark #10: act39side Recessed Pale Salt-Quicksand WaterClip & act22side 3D Silvery-White Reed Interleaving.

Zero-donor 12x8 cross-theme arena authored purely via structured `CustomLevelBuilder` +
`CustomMapBuilder.from_theme_pack("act39side", mode="standalone")` + `apply_theme_mechanics("act22side", lvl)`
(ZERO `from_ascii`, ZERO synthetic assets, `preserve_backdrop=False`):

  - **West/Center Recessed Salt-Quicksand Trench (`rows 2..5, cols 2..5`)**:
    Verbatim `act39side_02` (`EP-2`) `tile_quicksand` (`MT_hamada_background` / `Torappu/Scene/StandardFlowSand`,
    `surface_z_offset=+0.40`, `world_uv=True`, seamless recessed pale creamy-white flowing salt-sand trench
    with crisp vertical timber drop walls) + verbatim `act39side` blackboard (`move_speed=0.7`, `interval=0.2`,
    `falldown_stack_count=75.0`) + Option B `add_quicksand_clip_region(...)` (`surface_z=0.40`,
    `height_tweak=1.0`, `height_offset=0.02`, `scope="tiles"`), driving `Skeleton-AlphaSplit-WaterClip`
    (`HG_WATER_INTERSECT` + `_HGSpineClipFlag=-1.0` `discard_nz`) so sinking `enemy_10044_wintun` &
    `enemy_10043_sailor` have their lower legs razor-clipped at the sand surface while dry-deck
    enemies right next to them remain full-height unclipped (1:1 parity vs vanilla `EP-2`)!
  - **East 3D Silvery-White Waving Reed Field (`rows 1..6, cols 7..9`)**:
    Verbatim `act22side_01` (`FC-1`) `tile_reed` (melee lowland), `tile_reedf` (unbuildable lowland), and
    `tile_reedw` (highland ranged) with tall feathery silvery-white 3D `S_Outworld_reeds*` plumes
    (`RQ=2450, ZWrite=1, blend_mode="cutout", _Cull=0.0`, NO `COLOR0`) so `char_151_myrtle`, `char_136_hsguma`,
    `char_180_amgoat`, and incoming `act22side` enemies depth-interleave front & back through the reeds
    (1:1 parity vs vanilla `FC-1`)!

Outputs (under `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/`):
  - `mech_10_quicksand_reeds_pre.png`  (calm desert quicksand basin + lush 3D waving reed field)
  - `mech_10_quicksand_reeds_live.png` (razor-clipped quicksand enemies + 3D reed depth interleaving)
  - `mech_10_meta.json`                (30Hz telemetry: WaterClip globals, sinking Z, reed RQ=2450)
  - Portable bundle: `ark-battle/exports/custom_map_bundles/mech_10_quicksand_reeds/`

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_10_quicksand_reeds.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_10_quicksand_reeds.py --slot sw_b1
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
BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_10_quicksand_reeds").resolve()

OPERATORS: list[dict[str, Any]] = [
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 0},
]

QUICKSAND_BB: list[dict[str, Any]] = [
    {"key": "move_speed", "value": 0.7, "valueStr": None},
    {"key": "interval", "value": 0.2, "valueStr": None},
    {"key": "falldown_stack_count", "value": 75.0, "valueStr": None},
]


def build_quicksand_reeds_level() -> CustomLevelBuilder:
    """Author a 12x8 split Quicksand Basin (West) + 3D Waving Reed Field (East) arena."""
    lvl = CustomLevelBuilder(
        12,
        8,
        default_tile="tile_road",
        level_id="Custom/mech_10_quicksand_reeds",
        initial_cost=75,
        max_cost=99,
        life_points=12,
        character_limit=8,
        random_seed=103922,
    )

    # Outer Pale-Sea timber & sandstone perimeter walls
    lvl.fill_rect(7, 1, 7, 10, "tile_wall")
    lvl.fill_rect(0, 1, 0, 10, "tile_wall")
    for r in range(8):
        lvl.set_tile(r, 0, "tile_forbidden")
        lvl.set_tile(r, 11, "tile_forbidden")

    # Scenic sniper bastions & central stone divider framing the two terrain biomes
    lvl.fill_rect(6, 1, 6, 2, "tile_wall")
    lvl.fill_rect(1, 1, 1, 2, "tile_wall")
    lvl.fill_rect(6, 10, 6, 10, "tile_wall")
    lvl.fill_rect(1, 10, 1, 10, "tile_wall")
    lvl.set_tile(4, 6, "tile_wall")
    lvl.set_tile(3, 6, "tile_wall")

    # West/Center Recessed Salt-Quicksand Trench (rows 2..5, cols 2..5): verbatim act39side_02 EP-2 spec
    # (default buildable_type=0 NONE, recessed surface_z_offset=+0.40 matching WaterClip surface_z=0.40!)
    for r in range(2, 6):
        for c in range(2, 6):
            lvl.set_functional_tile(r, c, "tile_quicksand", buildable_type=0, blackboard=QUICKSAND_BB)

    # East 3D Silvery-White Waving Reed Field (rows 1..6, cols 7..9): verbatim act22side_01 FC-1 semantics!
    # - tile_reed  (LOWLAND, MELEE=1): buildable lowland reedbed (Myrtle & Hoshiguma deploy inside!)
    # - tile_reedf (LOWLAND, NONE=0):  unbuildable lowland reedbed in inner lanes
    # - tile_reedw (HIGHLAND, RANGED=2): highland ranged reed perch at (6, 8) & (1, 8)
    for r in range(1, 7):
        for c in range(7, 10):
            if (r, c) in ((6, 8), (1, 8)):
                lvl.set_functional_tile(r, c, "tile_reedw", height_type=1, buildable_type=2)
            elif r in (3, 4) and c == 8:
                lvl.set_functional_tile(r, c, "tile_reedf", height_type=0, buildable_type=0)
            else:
                lvl.set_functional_tile(r, c, "tile_reed", height_type=0, buildable_type=1)

    # Portals:
    # - West defense exits: (5, 0) & (2, 0)
    # - North quicksand gate: (7, 4) — drops act39side enemies directly into quicksand via dry (6, 4)
    # - East reedbed gates: (5, 11) & (2, 11) — routes act22side/act39side enemies straight through 3D reeds
    lvl.set_tile(5, 0, "tile_end")
    lvl.set_tile(2, 0, "tile_end")
    lvl.set_tile(7, 4, "tile_start")
    lvl.set_tile(5, 11, "tile_start")
    lvl.set_tile(2, 11, "tile_start")

    # Routes:
    # 1. r_sand_deep: North gate -> dry (6,4) -> straight through quicksand (5,4)->(3,4)->(2,3)->(2,0)
    #    (gives side-by-side contrast: dry unclipped trailing unit on (6,4) vs razor-clipped units in basin!)
    r_sand_deep = lvl.add_route((7, 4), (2, 0), checkpoints=[(6, 4), (5, 4), (3, 4), (2, 3), (2, 1)])
    # 2. r_sand_west: North gate -> dry (6,3) -> quicksand (5,3)->(4,2)->(5,1)->(5,0)
    r_sand_west = lvl.add_route((7, 4), (5, 0), checkpoints=[(6, 3), (5, 3), (4, 2), (5, 1)])
    # 3. r_reed_north: East gate (5,11) -> straight through North 3D reeds (5,9)->(5,7) into Hoshiguma
    r_reed_north = lvl.add_route((5, 11), (5, 0), checkpoints=[(5, 9), (5, 7), (6, 6), (6, 5), (5, 1)])
    # 4. r_reed_south: East gate (2,11) -> straight through South 3D reeds & ember reedf (2,9)->(2,7) into Myrtle
    r_reed_south = lvl.add_route((2, 11), (2, 0), checkpoints=[(2, 9), (2, 8), (2, 7), (1, 6), (1, 3), (2, 1)])

    # Spawn verified act39side & act22side enemies so both biomes peak together in the live frame!
    lvl.add_spawn("enemy_10044_wintun", count=4, pre_delay=0.3, interval=2.2, route_index=r_sand_deep)
    lvl.add_spawn("enemy_10043_sailor", count=4, pre_delay=0.8, interval=2.3, route_index=r_sand_west)
    lvl.add_spawn("enemy_1288_duskls", count=4, pre_delay=0.6, interval=2.4, route_index=r_reed_north)
    lvl.add_spawn("enemy_1166_dusbr", count=4, pre_delay=1.0, interval=2.2, route_index=r_reed_south)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"Benchmark #10 level validation failed: {warns}")
    return lvl


def build_quicksand_reeds_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build Pale-Sea desert fort + 3D feathery reed marsh with Option B Quicksand WaterClip & RQ=2450 Reeds."""
    w, h = level.size
    b = (
        CustomMapBuilder.from_theme_pack("act39side", mode="standalone", map_size=(w, h))
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.74, 0.72, 0.67])  # Pale silvery-beige salt-desert haze (EP-2 parity)
        .set_albedo_gain(1.06)
    )
    # Injects live act22side reed ignition/extinguish blackboard rune + binds verbatim EP-2 recessed
    # StandardFlowSand quicksand & verbatim FC-1 tall silvery-white RQ=2450 3D reeds!
    b.apply_theme_mechanics("act22side", level)
    b.enable_functional_tile_fallbacks(level, style_mode="auto")

    # Option B Quicksand Hard Leg-Clipping (`Skeleton-AlphaSplit-WaterClip` + `HG_WATER_INTERSECT`
    # + `_HGSpineClipFlag=-1.0` `discard_nz`, localized `scope="tiles"` ONLY on `tile_quicksand`!)
    b.add_quicksand_clip_region(
        2,
        2,
        5,
        5,
        surface_z=0.40,
        height_tweak=1.0,
        height_offset=0.02,
        tile_keys=("tile_quicksand",),
        scope="tiles",
        name="quicksand_clip_basin",
    )

    # Bright sunlit Pale-Sea daylight so pale salt sand & feathery silvery-white 3D reeds shine cleanly
    b.apply_shadow_profile("outdoor_crisp")
    b.set_sun(
        euler_deg=[33.0, 40.0, -18.0],
        color=[1.0, 0.96, 0.89],
        intensity=1.28,
        cast_shadows=True,
        shadow_strength=0.52,
    )
    b.set_ambient(
        sky=[0.66, 0.67, 0.70],
        equator=[0.56, 0.56, 0.58],
        ground=[0.40, 0.39, 0.38],
    )
    b.set_exposure(1.02)
    b.set_lighting_scales(tonemap_knee=1.32, spec_scale=0.28)

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Benchmark #10 map validation warnings: {warns}")
    return b


LUA_QUICKSAND_REED_PROBE = """
local Shader = CS.UnityEngine.Shader
local water_z = Shader.GetGlobalFloat(Shader.PropertyToID("_HGWaterSurfaceZ"))
local clip_flag = Shader.GetGlobalFloat(Shader.PropertyToID("_HGSpineClipFlag"))
local h_tweak = Shader.GetGlobalFloat(Shader.PropertyToID("_HGSpineHeightTweak"))
local h_off = Shader.GetGlobalFloat(Shader.PropertyToID("_HGSpineHeightOffset"))
local ssi_cnt = 0
pcall(function()
    local ssis = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Rendering.SceneSpineIntersect))
    ssi_cnt = ssis.Length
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

-- Check StandardFlowSand quicksand & 3D cutout reed overlay render queues in __CustomMapRoot
local reed_rqs = {}
local flowsand_cnt = 0
local root = CS.UnityEngine.GameObject.Find("__CustomMapRoot")
if root then
    local mrs = root:GetComponentsInChildren(typeof(CS.UnityEngine.MeshRenderer), true)
    for i = 0, mrs.Length - 1 do
        local mat = mrs[i].sharedMaterial
        if mat then
            local rq = mat.renderQueue
            if rq == 2450 then
                reed_rqs[rq] = (reed_rqs[rq] or 0) + 1
            end
            if mat.shader and string.find(mat.shader.name, "StandardFlowSand") then
                flowsand_cnt = flowsand_cnt + 1
            end
        end
    end
end
local rq_parts = {}
for k, v in pairs(reed_rqs) do
    table.insert(rq_parts, string.format("%d:%d", k, v))
end

local m = CS.Torappu.Battle.Map.instance
local chars = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Character))
local c_info = {}
for i = 0, chars.Length - 1 do
    local ch = chars[i]
    local ok, cid = pcall(function() return ch.data.id end)
    if ok and cid and string.sub(cid, 1, 5) == "char_" then
        local gp = ch.gridPosition
        local tile = m:GetTile(gp.row, gp.col)
        local tk = tile and tile.tileKey or "nil"
        local wz = ch.transform.position.z
        local sh, onw = unit_spine_info(ch.gameObject)
        table.insert(c_info, string.format("%s@(%d,%d:%s:z=%.2f:%s:w=%.0f)", cid, gp.row, gp.col, tk, wz, sh:gsub("Torappu/Spine/", ""), onw))
    end
end

local enemies = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
local e_info = {}
for i = 0, enemies.Length - 1 do
    local e = enemies[i]
    local ok, ek = pcall(function() return e.data.key end)
    if ok and ek then
        local gp = e.gridPosition
        local tile = m:GetTile(gp.row, gp.col)
        local tk = tile and tile.tileKey or "nil"
        local wz = e.transform.position.z
        local sh, onw = unit_spine_info(e.gameObject)
        table.insert(e_info, string.format("%s@(%d,%d:%s:z=%.3f:%s:w=%.0f)", ek, gp.row, gp.col, tk, wz, sh:gsub("Torappu/Spine/", ""), onw))
    end
end

return string.format("globals(waterZ=%.3f,clip=%.2f,tweak=%.2f,off=%.2f,ssi=%d,flowSand=%d) reedRQs=[%s] chars=%d[%s] enemies=%d[%s]",
    water_z, clip_flag, h_tweak, h_off, ssi_cnt, flowsand_cnt,
    table.concat(rq_parts, ","),
    #c_info, table.concat(c_info, "; "),
    #e_info, table.concat(e_info, "; "))
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark #10: act39side Quicksand Hard-Clip & act22side 3D Reed Interleaving"
    )
    parser.add_argument("--slot", default="sw_b1", help="Warm-player slot (default: sw_b1)")
    parser.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    parser.add_argument("--dry-run", action="store_true", help="Validate & export bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after run")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_quicksand_reeds_level()
    builder = build_quicksand_reeds_map(level)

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
    pre_png = V2_IMG_DIR / "mech_10_quicksand_reeds_pre.png"
    live_png = V2_IMG_DIR / "mech_10_quicksand_reeds_live.png"
    meta_out = V2_IMG_DIR / "mech_10_meta.json"
    slot_tmp = TMP_QA_ROOT / args.slot
    slot_tmp.mkdir(parents=True, exist_ok=True)
    pre_rebuild = slot_tmp / "mech10_pre_rebuild.png"

    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_10_quicksand_reeds",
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

            # 1. Pre-combat clean capture showing desert quicksand basin + lush 3D reed field
            _settle_and_snap(sess, pre_png, pre_rebuild, frames=12)
            probe_pre = str(sess.lua_eval(LUA_QUICKSAND_REED_PROBE))

            # 2. Deploy operators directly INSIDE the 3D silvery-white reed field (both lowland tile_reed
            #    AND highland tile_reedw for front/back RQ=2450 depth interleaving!)
            sess.deploy("char_136_hsguma", 5, 7, direction="right", commit=True)
            sess.deploy("char_151_myrtle", 2, 7, direction="right", commit=True)
            sess.deploy("char_180_amgoat", 6, 8, direction="down", commit=True)

            # 3. Step live 30Hz combat (~11.5s) so quicksand enemies sink knee/waist-deep (z ~ 0.45-0.60, razor-clipped!)
            #    while reedbed enemies wade right through 3D stalks into Hoshiguma & Myrtle!
            step_res = sess.step(frames=345, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(live_png)
            probe_live = str(sess.lua_eval(LUA_QUICKSAND_REED_PROBE))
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
        "benchmark_id": "mech_10_quicksand_reeds",
        "title": "Benchmark #10 — act39side Quicksand WaterClip & act22side 3D Reed Interleaving (30Hz Live)",
        "tier": 1,
        "theme_visuals": "act39side",
        "theme_mechanics": ["act39side", "act22side"],
        "grid_size": list(level.size),
        "functional_elements": {
            "tiles": ["tile_quicksand", "tile_reed", "tile_reedf", "tile_reedw"],
            "option_b_layers": ["quicksand_clip_basin (Skeleton-AlphaSplit-WaterClip, scope=tiles, z=0.40)"],
            "enemies": ["enemy_10044_wintun", "enemy_10043_sailor", "enemy_1288_duskls", "enemy_1166_dusbr"],
        },
        "pre_image": "images/mech_10_quicksand_reeds_pre.png",
        "live_image": "images/mech_10_quicksand_reeds_live.png",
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
        "quicksand_reed_30hz_telemetry": {
            "frame_live": st_live.get("frame"),
            "probe_pre": probe_pre,
            "probe_live": probe_live,
            "waterclip_active": "clip=-1.00" in probe_live and "Skeleton-AlphaSplit-WaterClip" in probe_live,
            "flowsand_active": "flowSand=16" in probe_live or ("flowSand=" in probe_live and "flowSand=0" not in probe_live),
            "reed_rq2450_verified": "2450:" in probe_live,
        },
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }
    meta_out.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"DONE Benchmark #10 ({meta['elapsed_seconds']}s): PRE={meta['pre_rgb_mean']} LIVE={meta['live_rgb_mean']} "
        f"errs={meta['runtime']['errors']}\n  PRE:  {probe_pre}\n  LIVE: {probe_live}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
