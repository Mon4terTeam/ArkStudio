#!/usr/bin/env python3
"""Benchmark #4B — Zero-Donor `act31side` Cropland Polluted Paddy Water (`GAP-5` Dynamic HighlightCamera + `MT_Cropland_water`).

Demonstrates Shu's `act31side` cropland blight & irrigation system running on a 100% zero-donor
12x8 sunlit Yan paddy arena (`act31side` embankments + submerged rice seedlings + authentic
official `act31side:MT_Cropland_water` `ReflectHighlightWater` across BOTH paddy basins & north canal):
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`)
  - Two flooded lowland paddy basins separated by a raised levee + `trap_139_dhtl` (阻流阀) sluice gate:
      * West Paddy Basin seeded with `init_pollut_value="3,2:100"` -> translucent swirling
        wine-crimson reflective polluted water via C++ GAP-5 `HighlightCamera` + `HighlightPolluteTile`
      * East Paddy Basin & North Irrigation Canal stay 100% clean (`pollute=0`), reflecting bright
        sky & clouds over submerged paddy tiles & green seedlings (matching official `HS-8`!)
  - Live 30Hz step deploys `trap_140_dhsb` (泵站) pump station on the north levee `(5,3)` spraying a
    crystal waterfall stream into the polluted West Paddy, actively flushing blight while operators
    (`char_180_amgoat`, `char_136_hsguma`) defend the clean East Paddy!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_04b_cropland_pollute.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_04b_cropland_pollute.py --slot sw_mech2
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
from arkbattle.session import list_warm_players, stop_warm_players  # noqa: E402
from custom_map_kit.builder import CustomMapBuilder  # noqa: E402
from custom_map_kit.level_builder import CustomLevelBuilder  # noqa: E402
from custom_map_kit.render_custom_map import (  # noqa: E402
    DEFAULT_OPS,
    TMP_QA_ROOT,
    _mae,
    _png_is_valid,
    _rgb_mean,
)
from custom_map_kit.runtime_helpers import EMPTY_BATTLE_SCENE  # noqa: E402

V2_ROOT = ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview/custom_map_v2"
IMAGES_DIR = V2_ROOT / "images"
PRE_PNG = IMAGES_DIR / "mech_04b_pollute_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_04b_pollute_live.png"
META_PATH = V2_ROOT / "mech_04b_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_04b_cropland_pollute"

CANAL_BASIN_SPEC: dict[str, Any] = {
    "bed_color": [0.10, 0.24, 0.22],
    "wall_color": [0.22, 0.27, 0.28],
    "rim_color": [0.36, 0.40, 0.39],
    "rim_width": 0.14,
}

LUA_POLLUTE_TELEMETRY = r"""
xlua.private_accessible(CS.Torappu.Battle.Map)
xlua.private_accessible(CS.Torappu.Battle.Tile)
xlua.private_accessible(CS.Torappu.Battle.BattleController)
xlua.private_accessible(CS.Torappu.Battle.GlobalEnvSystemController)
xlua.private_accessible(CS.Torappu.Battle.PollutedAreaManager)
xlua.private_accessible(CS.Torappu.Rendering.HighlightPolluteTile)
local m = CS.Torappu.Battle.Map.instance
local bc = CS.Torappu.Battle.BattleController.instance
local mgr = nil
if bc ~= nil and bc.m_globalEnvSystemController ~= nil then
    local ok, sys = pcall(function() return bc.m_globalEnvSystemController:GetEnvSystemByKey("env_010_act31side_pollute") end)
    if ok and sys ~= nil then
        mgr = sys:GetComponent(typeof(CS.Torappu.Battle.PollutedAreaManager))
    end
end
local cams = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Rendering.HighlightCamera))
local cam_cnt = cams ~= nil and cams.Length or 0
local hpt_total = 0
local hpt_active = 0
local max_str = 0.0
local west_pv_sum, west_n = 0, 0
local east_pv_sum, east_n = 0, 0
local polluted_cells = 0
local clean_cells = 0
if m ~= nil then
    for r = 0, m.height - 1 do
        for c = 0, m.width - 1 do
            local t = m:GetTile(CS.Torappu.GridPosition(r, c))
            if t ~= nil then
                if mgr ~= nil then
                    local ok_wf, is_wf = pcall(function() return mgr:CheckTileIsWaterField(t) end)
                    if ok_wf and is_wf then
                        local ok_pv, pv = pcall(function() return mgr:GetTilePolluteValue(t) end)
                        if ok_pv and type(pv) == "number" then
                            if pv > 0 then polluted_cells = polluted_cells + 1 else clean_cells = clean_cells + 1 end
                            if c <= 4 then west_pv_sum = west_pv_sum + pv; west_n = west_n + 1 end
                            if c >= 6 then east_pv_sum = east_pv_sum + pv; east_n = east_n + 1 end
                        end
                    end
                end
                local g = t._graphic
                if g ~= nil then
                    local hpts = g:GetComponentsInChildren(typeof(CS.Torappu.Rendering.HighlightPolluteTile), true)
                    if hpts ~= nil and hpts.Length > 0 then
                        hpt_total = hpt_total + 1
                        for k = 0, hpts.Length - 1 do
                            local hp = hpts[k]
                            if hp ~= nil then
                                local ok_s, st = pcall(function() return hp.m_crtStrength end)
                                if ok_s and type(st) == "number" and st > 0.05 then
                                    hpt_active = hpt_active + 1
                                    if st > max_str then max_str = st end
                                end
                            end
                        end
                    end
                end
            end
        end
    end
end
local water_spine_cnt = 0
local global_wz = 0.0
pcall(function()
    local pid = CS.UnityEngine.Shader.PropertyToID("_HGWaterSurfaceZ")
    global_wz = CS.UnityEngine.Shader.GetGlobalFloat(pid) or 0.0
end)
pcall(function()
    local units = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Unit))
    for i = 0, units.Length - 1 do
        local u = units[i]
        if u ~= nil and u.gameObject.activeInHierarchy then
            local mrs = u:GetComponentsInChildren(typeof(CS.UnityEngine.MeshRenderer), true)
            for j = 0, mrs.Length - 1 do
                local mat = mrs[j].sharedMaterial
                if mat ~= nil and mat.shader ~= nil and string.find(mat.shader.name, "AlphaSplit-Water", 1, true) then
                    water_spine_cnt = water_spine_cnt + 1
                    break
                end
            end
        end
    end
end)
local west_avg = west_n > 0 and (west_pv_sum / west_n) or -1
local east_avg = east_n > 0 and (east_pv_sum / east_n) or -1
return string.format(
    "POLLUTE_TELEM|mgr=%s|cams=%d|hpt_total=%d|hpt_active=%d|max_str=%.3f|polluted=%d|clean=%d|west_avg=%.1f|east_avg=%.1f|water_spine=%d|wz=%.4f",
    tostring(mgr ~= nil),
    cam_cnt,
    hpt_total,
    hpt_active,
    max_str,
    polluted_cells,
    clean_cells,
    west_avg,
    east_avg,
    water_spine_cnt,
    global_wz
)
"""


def _parse_pollute_telem(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k == "mgr":
            res["has_polluted_area_manager"] = v.lower() == "true"
        elif k in ("cams", "hpt_total", "hpt_active", "polluted", "clean", "water_spine"):
            res[k] = int(v)
        elif k in ("max_str", "west_avg", "east_avg", "wz"):
            res[k] = round(float(v), 4)
    return res


def build_cropland_pollute_level() -> CustomLevelBuilder:
    """Build a structured 12x8 two-basin cropland irrigation & blight arena."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_04b_cropland_pollute",
        bgm_event="wetfield_bat01_ease",
        initial_cost=70,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=403101,
    )

    # 1. Outer border + northern irrigation canal (row 6, cols 2..9) cleanly separated from basins
    #    by a continuous highland embankment on row 5 (`tile_wall`) so blight NEVER leaks via canal!
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")
    level.fill_rect(6, 2, 6, 9, "tile_deepwater")
    level.fill_rect(5, 1, 5, 10, "tile_wall")

    # 2. West Blighted Cropland Basin (rows 1..4, cols 1..4) — isolated lowland water field
    level.fill_rect(1, 1, 4, 4, "tile_road")
    level.fill_rect(1, 1, 1, 4, "tile_floor")
    level.set_tile(1, 2, "tile_wall")

    # 3. Central Levee Wall (col 5, rows 1..5) dividing West & East basins, with a single sluice
    #    channel at (3, 5) guarded by `trap_139_dhtl` (阻流阀)!
    level.fill_rect(1, 5, 5, 5, "tile_wall")
    level.set_tile(3, 5, "tile_road")

    # 4. East Clean Cropland Basin (rows 1..4, cols 6..10) — starts 100% CLEAN (`pollute=0`)!
    level.fill_rect(1, 6, 4, 10, "tile_road")
    level.fill_rect(1, 6, 1, 9, "tile_floor")
    level.set_tile(1, 8, "tile_wall")

    # 5. Gates (keep East paddy pure flooded rice fields so sky reflections & seedlings read like HS-8!)
    level.set_tile(3, 11, "tile_start")
    level.set_tile(4, 11, "tile_start")
    level.set_tile(3, 0, "tile_end")

    # 6. Official act31side Traps:
    #    - Sluice Valve (阻流阀, skillIndex=1) at (3, 5) isolates West blight from East basin!
    #    - Tianshi Pillar (天桩) at (4, 8)
    #    - Deployable Pump Station (泵站) in player hand to irrigate/flush blight during live step!
    level.add_trap("trap_139_dhtl", 3, 5, direction="left", skill_index=1, alias="sluice_center")
    level.add_trap("trap_146_dhdcr", 4, 8, direction="left", skill_index=0, alias="tianshi_pillar_east")
    level.add_token_card("trap_140_dhsb", initial_cnt=2, skill_index=0)

    # 7. Auto-compute routes & authentic act31side enemies (slow pre_delay so PRE captures crisp
    #    initial half-blighted / half-clean basins before enemy combat & pump flushing!)
    level.auto_routes()
    level.add_spawn("enemy_1396_dhdts", count=2, pre_delay=5.5, interval=2.4, route_index=0)
    level.add_spawn("enemy_1390_dhsbr", count=4, pre_delay=5.8, interval=1.8, route_index=1)
    level.add_spawn("enemy_1392_dhshld", count=2, pre_delay=6.5, interval=2.6, route_index=0)
    return level


def build_cropland_pollute_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `act31side` sunlit paddy architecture + real `MT_Cropland_water` + explicit `mount_vision("pollute")`."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act31side", mode="standalone", map_size=(w, h))
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.36, 0.43, 0.50])
        .set_albedo_gain(1.10)
        .apply_theme_mechanics("act31side", level)
        .mount_vision("pollute")
        .enable_functional_tile_fallbacks(level)
    )

    # Seed West Basin (3, 2) with 100% blight (merges cleanly into env_010_act31side_pollute rune!)
    level.add_env_system(
        "env_010_act31side_pollute",
        blackboard={"init_pollut_value": "3,2:100"},
    )

    # Official `act31side:MT_Cropland_water` (`Torappu/Scene/Special/ReflectHighlightWater`) + Option B
    # `spine_intersect=True` (matching HS-8 `WE_cropland_WEProfiles`: subtle ankle water tinting on wading units!):
    # 1) Flooded paddy sheet over BOTH West (polluted) & East (clean) basins at surface_z=-0.025
    #    (no fake basin box so real act31side paddy tiles & green rice seedlings show cleanly underneath!)
    # 2) Crisp sky-reflecting north irrigation canal (row 6, cols 2..9) at surface_z=0.06
    builder._cfg["water_layers"] = []
    builder.add_water_region(
        1, 1, 4, 10,
        water="act31side:MT_Cropland_water",
        surface_z=-0.025,
        spine_intersect=True,
        spine_intersect_mode="water",
        spine_intersect_scope="global",
        spine_tint_color=[0.7426, 0.7426, 0.7426, 0.502],
        spine_height_tweak=1.0,
        spine_height_offset=0.04,
        name="cropland_paddy_water",
    )
    builder.add_water_region(
        6, 2, 6, 9,
        water="act31side:MT_Cropland_water",
        surface_z=0.06,
        basin_depth=0.45,
        spine_intersect=False,
        name="north_irrigation_canal",
    )

    # Official act31side agricultural willow canopies & low embankments neatly framed on outer corners
    builder.place_prop(
        "s_outworld_transparent_leaf_52b61b40a1", 7, 1, theme="act31side", offset=(0.05, 0.12, 0.0), scale=0.82, name="nw_willow"
    )
    builder.place_prop(
        "s_outworld_transparent_leaf_9ddff30301", 7, 10, theme="act31side", offset=(-0.05, 0.12, 0.0), scale=0.84, name="ne_willow"
    )
    builder.place_prop(
        "s_outworld_prop_400987c87e", 7, 5, theme="act31side", offset=(0.0, 0.05, 0.0), scale=0.85, name="north_sluice_prop"
    )
    builder.place_prop(
        "s_outworld_lowwall_5120a03bc1", 0, 1, theme="act31side", offset=(0.0, 0.0, 0.0), scale=0.90, name="sw_embankment"
    )
    builder.place_prop(
        "s_outworld_lowwall_6578a68460", 0, 10, theme="act31side", offset=(0.0, 0.0, 0.0), scale=0.90, name="se_embankment"
    )
    return builder


def _pick_free_display() -> str:
    for d in range(96, 240):
        if not Path(f"/tmp/.X{d}-lock").exists() and not Path(f"/tmp/.X11-unix/X{d}").exists():
            return f":{d}"
    return "auto"


def run_benchmark(
    *,
    slot: str = "sw_mech2",
    keep_warm: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    t0 = time.monotonic()
    level = build_cropland_pollute_level()
    builder = build_cropland_pollute_map(level)

    lvl_warnings = level.validate()
    cfg_warnings = builder.validate(check_files=True)
    if lvl_warnings:
        raise AssertionError(f"Level warnings: {lvl_warnings}")
    if cfg_warnings:
        raise AssertionError(f"Builder warnings: {cfg_warnings}")

    if BUNDLE_DIR.exists():
        shutil.rmtree(BUNDLE_DIR)
    bundle_dir = builder.export_bundle(BUNDLE_DIR, custom_level=level)
    cfg_path = bundle_dir / "map_config.json"
    lvl_path = bundle_dir / "custom_level.json"
    bundle_warnings = CustomMapBuilder.from_config_file(cfg_path).validate(check_files=True)
    if bundle_warnings:
        raise AssertionError(f"Bundle warnings: {bundle_warnings}")

    print(
        f"[4B Cropland Pollute] Exported bundle -> {bundle_dir} "
        f"(runes={len(level.to_level_dict()['runes'])}, "
        f"hl_mode={builder.to_config().get('dynamic_highlight_camera_mode')}, warnings=0)",
        flush=True,
    )
    if dry_run:
        return {"dry_run": True, "bundle_dir": str(bundle_dir)}

    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["asset_root"] = str(bundle_dir.resolve())
    lvl_doc = json.loads(lvl_path.read_text(encoding="utf-8"))

    safe_slot = str(slot).strip().replace("/", "_") or "sw_mech2"
    slot_tmp_dir = TMP_QA_ROOT / safe_slot
    slot_tmp_dir.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    meta: dict[str, Any] = {}
    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_04b_cropland_pollute",
            custom_level=lvl_doc,
            scene_name=scene_name,
            operators=list(DEFAULT_OPS),
            headless=False,
            warm=True,
            warm_key=safe_slot,
            worker_slot=safe_slot,
            display=_pick_free_display(),
            trace=False,
        ) as sess:
            cam_note = "native_camera_auto"
            sess.step(frames=6, mode="realtime")
            time.sleep(0.25)

            resp = sess.client.request({"cmd": "custom_map_rebuild", "config": cfg})
            cm = resp.get("custom_map") or {}
            if cm.get("errors"):
                raise AssertionError(f"C++ rebuild errors: {cm['errors']}")

            # Step until PollutedAreaManager runs its initial blight tick (~5.5s = 165 frames) so PRE
            # captures the crisp split: West Basin deep crimson blight vs East Basin 100% clean stone!
            telem_pre: dict[str, Any] = {}
            for _ in range(8):
                sess.step(frames=25, mode="realtime", include_trace=False)
                telem_pre = _parse_pollute_telem(str(sess.lua_eval(LUA_POLLUTE_TELEMETRY)))
                if int(telem_pre.get("hpt_active") or 0) > 0:
                    sess.step(frames=15, mode="realtime", include_trace=False)
                    telem_pre = _parse_pollute_telem(str(sess.lua_eval(LUA_POLLUTE_TELEMETRY)))
                    break
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            if not _png_is_valid(PRE_PNG):
                raise RuntimeError(f"Invalid PNG: {PRE_PNG}")

            # Live 30Hz combat + irrigation/pollution dynamics:
            # 1) Query legal buildable tiles for Pump Station (`trap_140_dhsb`) & deploy to flush West Basin!
            dep_pump = None
            try:
                bt_pump = sess.buildable_tiles("trap_140_dhsb").get("tiles") or []
                bt_pset = {(int(t["row"]), int(t["col"])) for t in bt_pump}
                # Prefer a tile adjacent to West Basin (cols 1..5) so pump flushes clean water into West!
                pump_pos = None
                for cand in [(5, 3), (5, 2), (4, 5), (2, 5), (3, 3), (3, 4), (2, 3), (4, 3)]:
                    if cand in bt_pset:
                        pump_pos = cand
                        break
                if pump_pos is None and bt_pset:
                    pump_pos = sorted(bt_pset, key=lambda rc: (rc[1], rc[0]))[0]
                if pump_pos is not None:
                    pdir = "down" if pump_pos[0] >= 5 else "left"
                    res_p = sess.deploy("trap_140_dhsb", pump_pos[0], pump_pos[1], direction=pdir, commit=True)
                    dep_pump = {"pos": list(pump_pos), "dir": pdir, "ok": bool(res_p.get("ok", True)), "buildable_cnt": len(bt_pset)}
                else:
                    dep_pump = {"ok": False, "error": "no_buildable_tile", "buildable_cnt": 0}
            except Exception as exc:
                dep_pump = {"ok": False, "error": str(exc)}

            # 2) Deploy Eyjafjalla on central levee (4, 5) or (5, 6) + Hoshiguma at East Basin (3, 7)
            amgoat_pos = (5, 6) if (dep_pump and dep_pump.get("pos") == [4, 5]) else (4, 5)
            dep_amgoat = sess.deploy("char_180_amgoat", amgoat_pos[0], amgoat_pos[1], direction="right", commit=True)
            dep_hoshi = sess.deploy("char_136_hsguma", 3, 7, direction="right", commit=True)

            # Step 240 frames (8.0s realtime) so Pump Station actively flushes/reduces blight &
            # enemies engage Hoshiguma & Eyjafjalla on the East Basin!
            step_res = sess.step(frames=240, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            if not _png_is_valid(LIVE_PNG):
                raise RuntimeError(f"Invalid PNG: {LIVE_PNG}")

            telem_live = _parse_pollute_telem(str(sess.lua_eval(LUA_POLLUTE_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()

            env_bridge = cm.get("env_lighting") if isinstance(cm.get("env_lighting"), dict) else {}
            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)

            meta = {
                "benchmark_id": "mech_04b_cropland_pollute",
                "title": "基准 ④B · 怀黍离零宿主反射病害水田与泵站冲洗 (act31side · MT_Cropland_water)",
                "subtitle": "零宿主大荒城水田 + 原生 ReflectHighlightWater 天空倒影 + C++ GAP-5 动态 HighlightPolluteTile 暗红病害水体与泵站实机冲洗",
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act31side",
                "mechanics_themes": ["act31side"],
                "images": {
                    "pre": "images/mech_04b_pollute_pre.png",
                    "live": "images/mech_04b_pollute_live.png",
                },
                "rgb_mean": {
                    "pre": _rgb_mean(PRE_PNG),
                    "live": _rgb_mean(LIVE_PNG),
                },
                "mae_pre_vs_live": mae_pre_live,
                "camera_note": cam_note,
                "runtime": {
                    "realtime_shader_loaded": cm.get("realtime_shader_loaded"),
                    "heightfield_uploaded": cm.get("heightfield_uploaded"),
                    "qs_shadows": cm.get("qs_shadows"),
                    "dynamic_highlight_camera_spawned": env_bridge.get(
                        "dynamic_highlight_camera_spawned",
                        cm.get("dynamic_highlight_camera_spawned"),
                    ),
                    "highlight_camera_mode": env_bridge.get("mode", cm.get("dynamic_highlight_camera_mode")),
                    "env_lighting_bridge": env_bridge,
                    "errors": cm.get("errors") or [],
                },
                "pollute_telemetry": {
                    "pre": telem_pre,
                    "live": telem_live,
                    "deployments": {
                        "trap_140_dhsb": dep_pump,
                        "char_180_amgoat": {"pos": [4, 5], "dir": "right", "ok": bool(dep_amgoat.get("ok", True))},
                        "char_136_hsguma": {"pos": [3, 7], "dir": "right", "ok": bool(dep_hoshi.get("ok", True))},
                    },
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "snippet": (
                    'builder = CustomMapBuilder.from_theme_pack("act31side", mode="standalone", map_size=(12, 8))\n'
                    'builder.apply_theme_mechanics("act31side", level).mount_vision("pollute")\n'
                    'builder.add_water_region(1, 1, 4, 10, water="act31side:MT_Cropland_water", surface_z=-0.025, spine_intersect=True)\n'
                    'builder.add_water_region(6, 2, 6, 9, water="act31side:MT_Cropland_water", surface_z=0.06, basin_depth=0.45)\n'
                    'level.add_env_system("env_010_act31side_pollute", blackboard={"init_pollut_value": "3,2:100"})'
                ),
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(
                f"DONE [4B Cropland Pollute] ({meta['elapsed_seconds']}s): "
                f"pre(west={telem_pre.get('west_avg')}, east={telem_pre.get('east_avg')}, hpt_act={telem_pre.get('hpt_active')}, str={telem_pre.get('max_str')}) -> "
                f"live(west={telem_live.get('west_avg')}, east={telem_live.get('east_avg')}, hpt_act={telem_live.get('hpt_active')}, str={telem_live.get('max_str')}) "
                f"mae={mae_pre_live} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        if not keep_warm:
            for wp in list_warm_players():
                wkey = str(wp.get("key") or "")
                if wkey == safe_slot or wkey.startswith(f"{safe_slot}-"):
                    stop_warm_players(key=wkey)
        if slot_tmp_dir.exists():
            shutil.rmtree(slot_tmp_dir, ignore_errors=True)
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #4B: Zero-donor act31side Cropland Pollution")
    parser.add_argument("--slot", default="sw_mech2", help="Warm worker slot name")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm slot alive after run")
    parser.add_argument("--dry-run", action="store_true", help="Build & validate bundle only")
    args = parser.parse_args(argv)
    run_benchmark(slot=args.slot, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
