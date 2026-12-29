#!/usr/bin/env python3
"""Benchmark #3: act47side 600m Buoyancy Floating Islands on Cross-Theme Laterano Visuals (Tier 1).

Zero-donor 12x8 cross-theme custom map combining **`act16side` Laterano marble visuals** with
**`apply_theme_mechanics("act47side", lvl)`** (ZERO `from_ascii`, `preserve_backdrop=False`):

  - Activates official `env_038_act47side` (`Act47SideBattleManager`, `EnvActionToSetTileGraphicPos`,
    `EnvSetTileGraphicMat`, `EnvLineCoverTiles`, `UnitBornFinishManager`, `EnvAudioSignalToTile`)
  - Enables `per_cell_ground_graphics=True` (`GAP-2`) and real sculpted `TX_Nasiti` floating
    platform `.arkm` styling on `tile_balloon` / `tile_balloon_fbd` (`GAP-1`!)
  - Live 30Hz Buoyancy & Air-Block Proof:
      1. `mech_03_buoyancy_ground.png`: Melee defender `char_136_hsguma` deployed on the central
         4x3 buoyant island `(3, 5)` (`downForce=1 > upForce=0` -> island rests solidly at ground!).
      2. Two `enemy_10153_nsblon` hot-air balloons (`+1 upForce` each -> `upForce=2 > downForce=1`)
         hover over the buoyant island, triggering `Act47SideBattleManager._TriggerFloat` ->
         entire styled island VISIBLY RISES `-0.4u` in `-Z` with glowing `mapeff_068_range_01`
         border while `char_136_hsguma` lifts with it and **blocks a flying drone (`enemy_1005_yokai_2`)
         in mid-air** at `height >= 0.1f` (`mech_03_buoyancy_floating.png`)!

Outputs (under `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/`):
  - `mech_03_buoyancy_ground.png`
  - `mech_03_buoyancy_floating.png`
  - `mech_03_meta.json` (tile Z delta, IsTileFloating, operator Z & motionMode / air-block telemetry)
  - Portable bundle: `ark-battle/exports/custom_map_bundles/mech_03_buoyancy_600m/`

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_03_buoyancy_600m.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_03_buoyancy_600m.py --slot sw_mech1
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
BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_03_buoyancy_600m").resolve()

OPERATORS: list[dict[str, Any]] = [
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
]


def _wait_cp(seconds: float) -> dict[str, Any]:
    return {
        "type": 1,  # WAIT_FOR_SECONDS
        "time": float(seconds),
        "position": {"row": 0, "col": 0},
        "reachOffset": {"x": 0.0, "y": 0.0},
        "randomizeReachOffset": False,
        "reachDistance": 0.0,
    }


def build_buoyancy_level() -> CustomLevelBuilder:
    """Author a 12x8 floating-island arena via structured CustomLevelBuilder calls."""
    lvl = CustomLevelBuilder(
        12,
        8,
        default_tile="tile_road",
        level_id="Custom/mech_03_buoyancy_600m",
        initial_cost=60,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=470303,
    )

    # Outer Laterano marble balustrades & sky-void corners
    lvl.fill_rect(7, 1, 7, 10, "tile_wall")
    lvl.fill_rect(0, 1, 0, 10, "tile_wall")
    for r in range(8):
        lvl.set_tile(r, 0, "tile_forbidden")
        lvl.set_tile(r, 11, "tile_forbidden")

    # Static Laterano marble sniper bastions flanking the floating island (visual elevation reference!)
    lvl.fill_rect(6, 2, 6, 3, "tile_wall")
    lvl.fill_rect(6, 8, 6, 9, "tile_wall")
    lvl.fill_rect(1, 2, 1, 3, "tile_wall")
    lvl.fill_rect(1, 8, 1, 9, "tile_wall")

    # Central 4x3 Buoyant Floating Island (rows 2..4, cols 4..7):
    #   Uses BOTH `tile_balloon` (deployable deck) and `tile_balloon_fbd` (corner trim)
    #   inside one connected Act47SideBattleManager FloatAreaHolder!
    for r in range(2, 5):
        for c in range(4, 8):
            if (r, c) in ((2, 4), (4, 7)):
                lvl.set_functional_tile(r, c, "tile_balloon_fbd")
            else:
                lvl.set_functional_tile(r, c, "tile_balloon")

    # Portals: West defense gate & East ground/air spawns
    lvl.set_tile(3, 0, "tile_end")
    lvl.set_tile(3, 11, "tile_start")
    lvl.set_tile(5, 11, "tile_flystart")
    lvl.set_tile(1, 11, "tile_flystart")

    # Route 0 & 1 (FLY): Two `enemy_10153_nsblon` hot-air balloons (+1 upForce each -> total +2 > 1!)
    #   Fly in from East and hover over the buoyant island (4,6) & (2,6) so it lifts and stays floating!
    r_blon_n = lvl.add_route(
        (5, 11),
        (3, 0),
        checkpoints=[(4, 6), _wait_cp(25.0)],
        motion_mode=1,
        auto_bfs=False,
    )
    r_blon_s = lvl.add_route(
        (1, 11),
        (3, 0),
        checkpoints=[(2, 6), _wait_cp(25.0)],
        motion_mode=1,
        auto_bfs=False,
    )
    # Route 2 (FLY): Flying drone `enemy_1005_yokai_2` flying straight across row 3 into floating Hoshiguma at (3,5)!
    r_drone = lvl.add_route(
        (3, 11),
        (3, 0),
        checkpoints=[(3, 7), (3, 5), (3, 2)],
        motion_mode=1,
        auto_bfs=False,
    )
    # Route 3 (WALK): Ground originium slugs marching across the lower approach for combat contrast
    r_walk = lvl.add_route((3, 11), (3, 0), checkpoints=[(5, 9), (5, 2), (3, 1)])

    # Balloons arrive AFTER pre_delay=1.4s so ground capture at frame ~22 has upForce=0 (grounded!)
    lvl.add_spawn("enemy_10153_nsblon", count=1, pre_delay=1.4, interval=1.0, route_index=r_blon_n)
    lvl.add_spawn("enemy_10153_nsblon", count=1, pre_delay=1.6, interval=1.0, route_index=r_blon_s)
    # Flying drones arrive once the island has risen, flying straight into lifted Hoshiguma!
    lvl.add_spawn("enemy_1005_yokai_2", count=3, pre_delay=2.4, interval=1.3, route_index=r_drone)
    lvl.add_spawn("enemy_1007_slime", count=3, pre_delay=2.2, interval=2.2, route_index=r_walk)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"Benchmark #3 level validation failed: {warns}")
    return lvl


def build_buoyancy_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Cross-theme kitbash: Laterano marble visuals (`act16side`) + 600m Buoyancy (`act47side`)."""
    w, h = level.size
    b = (
        CustomMapBuilder.from_theme_pack("act16side", mode="standalone", map_size=(w, h))
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.36, 0.56, 0.78])  # High-altitude 600m cerulean sky!
        .set_albedo_gain(1.05)
    )
    # Injects env_038_act47side + per_cell_ground_graphics=True + styled TX_Nasiti tile_balloon* meshes!
    b.apply_theme_mechanics("act47side", level)
    b.enable_functional_tile_fallbacks(level, style_mode="auto")

    # Distant Laterano skyline framing N/E/W cleanly below the 600m floating sanctuary
    b.clear_backdrop_ring()
    lat_defaults = json.loads(
        (ARK_BATTLE_ROOT / "state/theme_packs/act16side/defaults.json").read_text(encoding="utf-8")
    )
    for ring in lat_defaults.get("backdrop_ring") or []:
        rc = copy.deepcopy(ring)
        rc["sides"] = ["N", "E", "W"]
        rc["distance"] = 5.2
        rc["spacing"] = 6.0
        rc["z_level"] = 4.2
        rc["cast_shadows"] = False
        b.add_backdrop_ring(rc)

    b.apply_shadow_profile("outdoor_crisp")
    b.set_sun(
        euler_deg=[34.0, -36.0, -18.0],
        color=[1.0, 0.97, 0.92],
        intensity=1.28,
        cast_shadows=True,
        shadow_strength=0.60,
    )
    b.set_exposure(1.14)
    b.set_lighting_scales(tonemap_knee=1.35, spec_scale=0.40)

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Benchmark #3 map validation warnings: {warns}")
    return b


LUA_BUOYANCY_PROBE = """
xlua.private_accessible(CS.Torappu.Battle.Tile)
xlua.private_accessible(CS.Torappu.Battle.Entity)
xlua.private_accessible(CS.Torappu.Battle.Character)
xlua.private_accessible(CS.Torappu.Battle.BattleController)
xlua.private_accessible(CS.Torappu.Battle.GlobalEnvSystemController)
local m = CS.Torappu.Battle.Map.instance
local tile = m:GetTile(3, 5)
local bc = CS.Torappu.Battle.BattleController.instance
local is_float = false
local mgr_found = false
if bc ~= nil then
    local ok, env = pcall(function() return bc:GetEnvSystemByKey("env_038_act47side") end)
    if ok and env ~= nil then
        local mgrs = env.envManagers
        if mgrs ~= nil then
            for i = 0, mgrs.Length - 1 do
                local mg = mgrs[i]
                if mg ~= nil and mg:GetType().Name == "Act47SideBattleManager" then
                    mgr_found = true
                    local ok2, fl = pcall(function() return mg:IsTileFloating(tile) end)
                    if ok2 then is_float = fl end
                end
            end
        end
    end
end
local gz = 0.0
if tile ~= nil and tile._graphic ~= nil then
    gz = tile._graphic.transform.position.z
end
local dyn_dz = 0.0
if tile ~= nil and tile.m_dynamicPositionController ~= nil then
    local okd, d = pcall(function() return tile.m_dynamicPositionController.delta end)
    if okd and d ~= nil then dyn_dz = d.z end
end
local op_z = 0.0
local op_mm = "none"
local op_blk_mode = "none"
local op_blk = 0
local blk_keys = {}
local chars = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Character))
for i = 0, chars.Length - 1 do
    local ch = chars[i]
    local ok, cid = pcall(function() return ch.data.id end)
    if ok and cid == "char_136_hsguma" then
        op_z = ch.transform.position.z
        local okm, mm = pcall(function() return tostring(ch.m_changeableMotionMode) end)
        if okm and mm ~= nil then op_mm = mm end
        local okbm, bm = pcall(function() return tostring(ch.blockMode) end)
        if okbm and bm ~= nil then op_blk_mode = bm end
        local okb, bl = pcall(function() return ch.blockedEnemies end)
        if okb and bl ~= nil then
            op_blk = bl.Count
            for j = 0, bl.Count - 1 do
                local okk, ek = pcall(function() return bl[j].data.key end)
                if okk and ek then table.insert(blk_keys, ek) end
            end
        end
    end
end
local fly_near = 0
local blon_cnt = 0
local drone_min_col = 99
local enemies = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
for i = 0, enemies.Length - 1 do
    local e = enemies[i]
    local ok, key = pcall(function() return e.data.key end)
    if ok then
        if key == "enemy_10153_nsblon" then blon_cnt = blon_cnt + 1 end
        if key == "enemy_1005_yokai_2" then
            local gp = e.gridPosition
            if gp.col < drone_min_col then drone_min_col = gp.col end
            if gp.col <= 6 and gp.col >= 4 then fly_near = fly_near + 1 end
        end
    end
end
local blk_str = #blk_keys > 0 and table.concat(blk_keys, ",") or "none"
return string.format("mgr=%s float=%s tile_gz=%.3f dyn_dz=%.3f op_z=%.3f op_mm=%s blk_mode=%s op_blk=%d blk=%s blon=%d fly_near=%d dcol=%d",
    tostring(mgr_found), tostring(is_float), gz, dyn_dz, op_z, op_mm, op_blk_mode, op_blk, blk_str, blon_cnt, fly_near, drone_min_col)
"""


def _parse_probe(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for tok in str(raw).split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            if v in ("true", "True"):
                res[k] = True
            elif v in ("false", "False"):
                res[k] = False
            else:
                try:
                    res[k] = float(v) if "." in v else int(v)
                except ValueError:
                    res[k] = v
    return res


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #3: act47side 600m Buoyancy Floating Islands (30Hz)")
    parser.add_argument("--slot", default="sw_mech1", help="Warm-player slot (default: sw_mech1)")
    parser.add_argument("--dry-run", action="store_true", help="Validate & export bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after run")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_buoyancy_level()
    builder = build_buoyancy_map(level)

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
    ground_png = V2_IMG_DIR / "mech_03_buoyancy_ground.png"
    float_png = V2_IMG_DIR / "mech_03_buoyancy_floating.png"
    meta_out = V2_IMG_DIR / "mech_03_meta.json"
    slot_tmp = TMP_QA_ROOT / args.slot
    slot_tmp.mkdir(parents=True, exist_ok=True)
    pre_rebuild = slot_tmp / "mech03_pre_rebuild.png"

    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_03_buoyancy_600m",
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

            # 1. Deploy Hoshiguma (MELEE) on buoyant island (3,5) + Eyja on static marble bastion (6,3)
            sess.deploy("char_136_hsguma", 3, 5, direction="right", commit=True)
            sess.deploy("char_180_amgoat", 6, 3, direction="right", commit=True)
            _settle_and_snap(sess, ground_png, pre_rebuild, frames=14)
            probe_ground = _parse_probe(str(sess.lua_eval(LUA_BUOYANCY_PROBE)))
            print("  GROUND probe:", probe_ground["raw"], flush=True)

            # 2. Step 30Hz until both balloons arrive, island floats, AND lifted Hoshiguma blocks a flying drone!
            probe_float = probe_ground
            total_stepped = 0
            for _ in range(44):
                sess.step(frames=15, mode="realtime", include_trace=False)
                total_stepped += 15
                probe_float = _parse_probe(str(sess.lua_eval(LUA_BUOYANCY_PROBE)))
                if probe_float.get("float") and int(probe_float.get("op_blk", 0)) > 0:
                    # Capture immediately while lifted Hoshiguma is actively blocking the flying drone!
                    break
            time.sleep(0.35)
            sess.screenshot(float_png)
            print(f"  FLOAT  probe (+{total_stepped}f):", probe_float["raw"], flush=True)
            st_live = sess.state()
    finally:
        if not args.keep_warm:
            stop_warm_players(key=args.slot)
            if slot_tmp.exists():
                shutil.rmtree(slot_tmp, ignore_errors=True)

    for p in (ground_png, float_png):
        if not _png_is_valid(p):
            raise RuntimeError(f"Invalid PNG: {p}")

    tile_dz = round(float(probe_float.get("tile_gz", 0.0)) - float(probe_ground.get("tile_gz", 0.0)), 3)
    op_dz = round(float(probe_float.get("op_z", 0.0)) - float(probe_ground.get("op_z", 0.0)), 3)

    meta = {
        "benchmark_id": "mech_03_buoyancy_600m",
        "title": "Benchmark #3 — act47side 600m Buoyancy Floating Islands on Cross-Theme Laterano Visuals (Tier 1)",
        "tier": 1,
        "theme_visuals": "act16side",
        "theme_mechanics": ["act47side"],
        "env_systems": ["env_038_act47side"],
        "per_cell_ground_graphics": True,
        "grid_size": list(level.size),
        "functional_elements": {
            "tiles": ["tile_balloon", "tile_balloon_fbd"],
            "enemies": ["enemy_10153_nsblon", "enemy_1005_yokai_2", "enemy_1007_slime"],
        },
        "ground_image": "images/mech_03_buoyancy_ground.png",
        "floating_image": "images/mech_03_buoyancy_floating.png",
        "ground_rgb_mean": _rgb_mean(ground_png),
        "floating_rgb_mean": _rgb_mean(float_png),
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
        "buoyancy_30hz_telemetry": {
            "frame_floating": st_live.get("frame"),
            "ground_state": probe_ground,
            "floating_state": probe_float,
            "tile_graphic_delta_z": tile_dz,
            "operator_delta_z": op_dz,
            "lifted_successfully": bool(probe_float.get("float")) and tile_dz < -0.1,
            "air_block_verified": int(probe_float.get("op_blk", 0)) > 0,
        },
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }
    meta_out.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"DONE Benchmark #3 ({meta['elapsed_seconds']}s): tile_dz={tile_dz} op_dz={op_dz} "
        f"float={probe_float.get('float')} op_blk={probe_float.get('op_blk')} errs={meta['runtime']['errors']}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
