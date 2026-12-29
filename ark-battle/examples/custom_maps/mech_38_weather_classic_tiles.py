#!/usr/bin/env python3
"""Benchmark #38 — Zero-Donor Multi-Weather Climate Arena × All 7 Remaining Classic Functional Tiles.

Demonstrates Arknights' weather/climate `env_system_new` stack (`env_001_storm` Sandstorm +
`env_003_bigsun` Scorching Sun + `env_051_oxi_fire_rain_slot` Oxidizing Fire Rain + `trap_032_mound`
Earthen Mounds) paired with ALL 7 remaining classic functional tileKeys (`tile_smog`, `tile_corrosion`,
`tile_corrosion_2`, `tile_defbreak`, `tile_speedup`, `tile_rcm_crate`, `tile_rcm_operator`) on a
100% zero-donor 12x8 Sargon desert citadel (`act18d0_07` + mounted `act9d0` wind devices & desert ruins):
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`, zero donor backdrop)
  - **Triple Non-Conflicting Climate Stack**:
    1. `env_001_storm` (`StormManager` — directional sandstorm gusts interacting with `trap_032_mound` cover!)
    2. `env_003_bigsun` (`EnvSelectorManager` — scorching desert sun heat-wave, `burn_interval=3.0`!)
    3. `env_051_oxi_fire_rain_slot` (`OxiFireRainSlotManager` — oxidizing fire-rain slot controller!)
    * Twin **`trap_032_mound`** (`土石结构` Earthen Mounds) at `(4,5)` & `(3,5)` shielding operators from sandstorm!
  - **All 7 Remaining Classic Functional Tiles Visibly Showcased**:
    * **`tile_smog`** (highland stealth smoke): `(4,3)` & `(3,3)` (Eyjafjalla deployed inside stealth smog!)
    * **`tile_corrosion`** (acid DEF-50%): `(5,5)` & `(5,6)` (North combat lane!)
    * **`tile_corrosion_2`** (heavy acid DEF-50%): `(2,5)` & `(2,6)` (South combat lane!)
    * **`tile_defbreak`** (orange shield-break decal): `(5,7)` & `(2,7)`!
    * **`tile_speedup`** (haste ASPD+25/MSPDx1.5 decal): `(5,8)` & `(2,8)`!
    * **`tile_rcm_crate`** (recommended crate floor marker): `(4,6)` & `(3,6)`!
    * **`tile_rcm_operator`** (recommended highland operator marker): `(6,5)` & `(1,5)`!
  - Authentic Sargon desert storm raiders (`enemy_1130_infstr`, `enemy_1131_sbeast`, `enemy_1132_sarchn`, `enemy_1133_harchn`)!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_38_weather_classic_tiles.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_38_weather_classic_tiles.py --slot sw_b1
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
PRE_PNG = IMAGES_DIR / "mech_38_weather_classic_tiles_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_38_weather_classic_tiles_live.png"
META_PATH = V2_ROOT / "mech_38_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_38_weather_classic_tiles"

LUA_WEATHER_CLASSIC_TELEMETRY = r"""
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Map) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Tile) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Unit) end)

local m = CS.Torappu.Battle.Map.instance
local smog, corr1, corr2, defb, spd, rcm_c, rcm_o = 0, 0, 0, 0, 0, 0, 0
if m ~= nil then
    for r = 0, m.height - 1 do
        for c = 0, m.width - 1 do
            local t = m:GetTile(CS.Torappu.GridPosition(r, c))
            if t ~= nil then
                local k = tostring(t.tileKey or "")
                if k == "tile_smog" then smog = smog + 1
                elseif k == "tile_corrosion" then corr1 = corr1 + 1
                elseif k == "tile_corrosion_2" then corr2 = corr2 + 1
                elseif k == "tile_defbreak" then defb = defb + 1
                elseif k == "tile_speedup" then spd = spd + 1
                elseif k == "tile_rcm_crate" then rcm_c = rcm_c + 1
                elseif k == "tile_rcm_operator" then rcm_o = rcm_o + 1 end
            end
        end
    end
end

local mound_cnt, storm_trap_cnt, ops_cnt, enemies_cnt = 0, 0, 0, 0
local units = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Unit))
for i = 0, units.Length - 1 do
    local u = units[i]
    if u ~= nil and u.gameObject.activeInHierarchy then
        local cls = u:GetType().Name
        local tid = ""
        pcall(function() if u.data.key ~= nil then tid = tostring(u.data.key) end end)
        if tid == "" then pcall(function() if u.data.templateKey ~= nil then tid = tostring(u.data.templateKey) end end) end
        if tid == "" then pcall(function() if u.data.id ~= nil then tid = tostring(u.data.id) end end) end
        if string.find(tid, "trap_032_mound", 1, true) then mound_cnt = mound_cnt + 1
        elseif string.find(tid, "trap_036_storm", 1, true) then storm_trap_cnt = storm_trap_cnt + 1 end
        if cls == "Character" then ops_cnt = ops_cnt + 1
        elseif cls == "Enemy" then enemies_cnt = enemies_cnt + 1 end
    end
end

local storm_env, sun_env, oxi_env = 0, 0, 0
local trs = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.UnityEngine.Transform))
for i = 0, trs.Length - 1 do
    local nm = string.lower(trs[i].name)
    if string.find(nm, "env_001_storm", 1, true) then storm_env = storm_env + 1
    elseif string.find(nm, "env_003_bigsun", 1, true) then sun_env = sun_env + 1
    elseif string.find(nm, "env_051_oxi", 1, true) then oxi_env = oxi_env + 1 end
end

return string.format(
    "WC_TELEM|smog=%d|corr1=%d|corr2=%d|defb=%d|spd=%d|rcm_c=%d|rcm_o=%d|mound=%d|strap=%d|storm=%d|sun=%d|oxi=%d|ops=%d|enemies=%d",
    smog, corr1, corr2, defb, spd, rcm_c, rcm_o, mound_cnt, storm_trap_cnt, storm_env, sun_env, oxi_env, ops_cnt, enemies_cnt
)
"""


def _parse_telem(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" in part:
            k, v = part.split("=", 1)
            res[k] = int(v) if (v and v.lstrip("-").isdigit()) else v
    return res


def build_weather_classic_level() -> CustomLevelBuilder:
    """Build a structured 12x8 multi-weather desert arena showcasing all 7 remaining classic functional tiles."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_38_weather_classic_tiles",
        bgm_event="bat_m01_01",
        initial_cost=80,
        max_cost=99,
        character_limit=8,
        life_points=10,
    )

    # 1. Outer desert fortress rim (rows 0,7 & cols 0,11) + interior terraces
    level.fill_rect(0, 0, 7, 11, "tile_wall")
    level.fill_rect(0, 0, 0, 11, "tile_forbidden")
    level.fill_rect(7, 0, 7, 11, "tile_forbidden")
    level.fill_rect(0, 0, 7, 0, "tile_forbidden")
    level.fill_rect(0, 11, 7, 11, "tile_forbidden")

    # Twin broad desert approaches (North row 5, South row 2) + central crossroads (rows 3..4, cols 5..7)
    level.fill_rect(5, 1, 5, 10, "tile_road")
    level.fill_rect(2, 1, 2, 10, "tile_road")
    level.fill_rect(3, 5, 4, 7, "tile_road")

    # 2. Triple Non-Conflicting Weather Environment Stack:
    #    - `env_001_storm`: Sargon sandstorm (`StormManager`, directional gust + `trap_032_mound` cover!)
    #    - `env_003_bigsun`: Scorching desert sun (`EnvSelectorManager`, `burn_interval=3.0`!)
    #    - `env_051_oxi_fire_rain_slot`: Oxidizing fire-rain controller (`OxiFireRainSlotManager`!)
    level.add_env_system(
        "env_001_storm",
        blackboard=[
            {"key": "direction", "value": 3.0, "valueStr": None},
            {"key": "level", "value": 2.0, "valueStr": None},
        ],
    )
    level.add_env_system(
        "env_003_bigsun",
        blackboard=[
            {"key": "burn_interval", "value": 3.0, "valueStr": None},
            {"key": "level", "value": 2.0, "valueStr": None},
        ],
    )
    level.add_env_system("env_051_oxi_fire_rain_slot", blackboard=[])

    # Twin Earthen Mounds (`trap_032_mound`, blocking sandstorm behind cols 1..4!)
    level.set_tile(4, 5, "tile_floor")
    level.set_tile(3, 5, "tile_floor")
    level.add_trap("trap_032_mound", 4, 5, direction="LEFT", skill_index=0, alias="trap_032_mound#1")
    level.add_trap("trap_032_mound", 3, 5, direction="LEFT", skill_index=0, alias="trap_032_mound#2")
    # Classic directional Sandstorm emitter (`trap_036_storm`, activated right after PRE in Wave 0 so
    # PRE stays crystal-clear and LIVE erupts with golden sandstorm gusts blocked behind `trap_032_mound`!)
    level.add_trap(
        "trap_036_storm",
        0,
        0,
        direction="LEFT",
        skill_index=0,
        hidden=True,
        alias="trap_036_storm#L1",
        extra_bb=[{"key": "duration", "value": 120.0, "valueStr": None}],
    )

    # 3. ALL 7 Remaining Classic Functional Tiles Clearly Placed & Visibly Interactive:
    #    (a) `tile_smog` (Highland Stealth Smoke): (4,3) & (3,3) — Eyja deployed right inside stealth smoke!
    level.set_functional_tile(4, 3, "tile_smog")
    level.set_functional_tile(3, 3, "tile_smog")
    #    (b) `tile_corrosion` (Acid DEF-50%): North lane (5,5) & (5,6)!
    level.set_functional_tile(5, 5, "tile_corrosion")
    level.set_functional_tile(5, 6, "tile_corrosion")
    #    (c) `tile_corrosion_2` (Heavy Acid DEF-50%): South lane (2,5) & (2,6)!
    level.set_functional_tile(2, 5, "tile_corrosion_2")
    level.set_functional_tile(2, 6, "tile_corrosion_2")
    #    (d) `tile_defbreak` (Shield-Break DEF-50% Decal): (5,7) & (2,7)!
    level.set_functional_tile(5, 7, "tile_defbreak")
    level.set_functional_tile(2, 7, "tile_defbreak")
    #    (e) `tile_speedup` (Haste Optimization Decal): (5,8) & (2,8)!
    level.set_functional_tile(5, 8, "tile_speedup")
    level.set_functional_tile(2, 8, "tile_speedup")
    #    (f) `tile_rcm_crate` (Recommended Roadblock Marker): (4,6) & (3,6)!
    level.set_functional_tile(4, 6, "tile_rcm_crate")
    level.set_functional_tile(3, 6, "tile_rcm_crate")
    #    (g) `tile_rcm_operator` (Recommended Highland Operator Marker): (6,5) & (1,5)!
    level.set_functional_tile(6, 5, "tile_rcm_operator")
    level.set_functional_tile(1, 5, "tile_rcm_operator")

    # 4. Gates: East Red Spawns (5,10) & (2,10) -> West Blue Boxes (5,1) & (2,1)
    level.set_tile(5, 10, "tile_start")
    level.set_tile(2, 10, "tile_start")
    level.set_tile(5, 1, "tile_end")
    level.set_tile(2, 1, "tile_end")

    # 5. Auto-routes + Authentic Sargon Desert Storm Raiders (`camp_r_06` roster!)
    level.auto_routes()
    # Trigger directional sandstorm (`trap_036_storm#L1`) at t=0.2s so LIVE showcases full blowing sandstorm!
    level.add_wave_action("activate_predefined", key="trap_036_storm#L1", pre_delay=0.2)
    # Route 1 (North): Sandstorm Infantry & Sargon Heavy Archers!
    level.add_spawn("enemy_1130_infstr", count=3, pre_delay=0.3, interval=1.8, route_index=1)
    level.add_spawn("enemy_1132_sarchn", count=2, pre_delay=1.6, interval=2.2, route_index=1)
    level.add_spawn("enemy_1133_harchn", count=1, pre_delay=3.4, interval=2.4, route_index=1)
    # Route 0 (South): Sandbeasts & Sandstorm Raiders charging through Speedup -> Defbreak -> Corrosion_2!
    level.add_spawn("enemy_1131_sbeast", count=3, pre_delay=0.4, interval=1.8, route_index=0)
    level.add_spawn("enemy_1130_infstr", count=2, pre_delay=1.8, interval=2.0, route_index=0)
    level.add_spawn("enemy_1133_harchn", count=1, pre_delay=3.6, interval=2.4, route_index=0)
    return level


def build_weather_classic_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `act18d0_07` Sargon desert town + mounted `act9d0` Kazdel wind devices & ruins."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act18d0_07", mode="standalone", map_size=(w, h))
        .mount_theme_pack("act9d0")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.24, 0.20, 0.14])
        .set_albedo_gain(1.06)
        .enable_functional_tile_fallbacks(level)
    )

    # Desert Fortress Rim (`act18d0_07` sandstone architecture + `act9d0` wind gauges & desert crates)
    builder.place_prop("s_outworld_build_c788146a81", 7, 2, theme="act18d0_07", scale=0.88, name="sargon_dome_nw")
    builder.place_prop("s_outworld_build_c788146a81", 0, 2, theme="act18d0_07", scale=0.88, name="sargon_dome_sw")
    builder.place_prop("s_wild_wind_device_b685927b9c", 7, 6, theme="act9d0", scale=1.05, name="wind_vane_n")
    builder.place_prop("s_wild_wind_device_bb599d975a", 0, 6, theme="act9d0", scale=1.05, name="wind_vane_s")
    builder.place_prop("s_sundries_f18d3c68d2", 7, 9, theme="act9d0", scale=0.95, name="desert_crate_ne")
    builder.place_prop("s_sundries_f18d3c68d2", 0, 9, theme="act9d0", scale=0.95, name="desert_crate_se")

    # Blazing golden Sargon sun + eerie acid-green corrosion glow + warm amber speedup glow!
    builder.add_lamp_at_tile(4, 5, color=[1.0, 0.84, 0.50], intensity=1.50, range_=5.8, height=2.2, kind="point", name="desert_sun_mid")
    builder.add_lamp_at_tile(5, 8, color=[1.0, 0.90, 0.62], intensity=1.30, range_=5.0, height=2.1, kind="point", name="speedup_east")
    builder.add_lamp_at_tile(3, 3, color=[0.84, 0.96, 0.90], intensity=1.15, range_=4.5, height=2.0, kind="point", name="smog_west")
    return builder


def _cleanup_slot(slot: str, slot_tmp_dir: Path, keep_warm: bool) -> None:
    if not keep_warm:
        for wp in list_warm_players():
            wkey = str(wp.get("key") or "")
            if (wkey == slot or wkey.startswith(f"{slot}-")) and wp.get("alive"):
                stop_warm_players(key=wkey)
        for p in (ARK_BATTLE_ROOT / "state" / "warm").glob(f"{slot}*"):
            p.unlink(missing_ok=True)
    if slot_tmp_dir.exists():
        shutil.rmtree(slot_tmp_dir, ignore_errors=True)


def _pick_free_display() -> str:
    for d in range(180, 240):
        if not Path(f"/tmp/.X{d}-lock").exists() and not Path(f"/tmp/.X11-unix/X{d}").exists():
            return f":{d}"
    return "auto"


def run_benchmark(
    *,
    slot: str = "sw_b1",
    keep_warm: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    t0 = time.monotonic()
    level = build_weather_classic_level()
    builder = build_weather_classic_map(level)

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
        f"[38 Weather x Classic Tiles] Exported bundle -> {bundle_dir} (warnings=0)",
        flush=True,
    )
    if dry_run:
        return {"dry_run": True, "bundle_dir": str(bundle_dir)}

    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["asset_root"] = str(bundle_dir.resolve())
    lvl_doc = json.loads(lvl_path.read_text(encoding="utf-8"))

    safe_slot = str(slot).strip().replace("/", "_") or "sw_b1"
    for wp in list_warm_players():
        wkey = str(wp.get("key") or "")
        if (wkey == safe_slot or wkey.startswith(f"{safe_slot}-")) and not wp.get("alive"):
            for p in (ARK_BATTLE_ROOT / "state" / "warm").glob(f"{wkey}*"):
                p.unlink(missing_ok=True)
    slot_tmp_dir = TMP_QA_ROOT / safe_slot
    slot_tmp_dir.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    meta: dict[str, Any] = {}
    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_38_weather_classic_tiles",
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
            sess.step(frames=8, mode="realtime")
            time.sleep(0.25)

            resp = sess.client.request({"cmd": "custom_map_rebuild", "config": cfg})
            cm = resp.get("custom_map") or {}
            if cm.get("errors"):
                raise AssertionError(f"C++ rebuild errors: {cm['errors']}")

            # Step 15 frames so weather VFX, mounds, and all 7 classic functional tiles render crisply on PRE
            sess.step(frames=15, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            if not _png_is_valid(PRE_PNG):
                raise RuntimeError(f"Invalid PNG: {PRE_PNG}")
            telem_pre = _parse_telem(str(sess.lua_eval(LUA_WEATHER_CLASSIC_TELEMETRY)))

            # Live 30Hz combat:
            # Deploy Eyja on `tile_smog` (4,3) shielded behind `trap_032_mound` (4,5),
            # Hoshiguma on North `tile_corrosion` (5,5), and Myrtle on South (2,4)!
            sess.set_cost(99)
            dep_amgoat = sess.deploy("char_180_amgoat", 4, 3, direction="right", commit=True)
            dep_hoshi = sess.deploy("char_136_hsguma", 5, 5, direction="right", commit=True)
            dep_myrtle = sess.deploy("char_151_myrtle", 2, 4, direction="right", commit=True)

            # Step 210 frames (~7.0s) so enemies accelerate across `tile_speedup` -> `tile_defbreak` -> `tile_corrosion`/`_2`
            # while Sandstorm, Scorching Sun (`burn_interval=3.0`) & Oxidizing Fire Rain run live!
            step_res = sess.step(frames=210, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            if not _png_is_valid(LIVE_PNG):
                raise RuntimeError(f"Invalid PNG: {LIVE_PNG}")

            telem_live = _parse_telem(str(sess.lua_eval(LUA_WEATHER_CLASSIC_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()
            enemy_ids = sorted({str(e.get("id") or "") for e in (st_live.get("enemies") or [])})

            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            meta = {
                "benchmark_id": "mech_38_weather_classic_tiles",
                "title": "基准 ㊳ · 多重气候环境（沙尘暴/烈日/氧化火雨+土石掩体）× 7 种经典功能地块全集 (env_001/003/051 × Classic Tiles)",
                "subtitle": "env_001_storm 沙尘暴 + env_003_bigsun 烈日 + env_051 氧化火雨 + trap_032_mound 掩体 × 烟雾/腐蚀/重腐蚀/破防/加速/推荐位 7 类地块实机混搭",
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act18d0_07",
                "mechanics_themes": ["act18d0_07", "act9d0"],
                "images": {
                    "pre": "images/mech_38_weather_classic_tiles_pre.png",
                    "live": "images/mech_38_weather_classic_tiles_live.png",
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
                    "errors": cm.get("errors") or [],
                },
                "dual_telemetry": {
                    "pre": telem_pre,
                    "live": telem_live,
                    "enemy_ids_live": enemy_ids,
                    "deployments": {
                        "char_180_amgoat": {"pos": [4, 3], "ok": bool(dep_amgoat.get("ok", True))},
                        "char_136_hsguma": {"pos": [5, 5], "ok": bool(dep_hoshi.get("ok", True))},
                        "char_151_myrtle": {"pos": [2, 4], "ok": bool(dep_myrtle.get("ok", True))},
                    },
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "snippet": (
                    'builder = CustomMapBuilder.from_theme_pack("act18d0_07", mode="standalone", map_size=(12, 8)).mount_theme_pack("act9d0")\n'
                    'builder.enable_functional_tile_fallbacks(level)\n'
                    'level.add_env_system("env_001_storm", blackboard=[{"key":"direction","value":3.0},{"key":"level","value":2.0}])\n'
                    'level.add_env_system("env_003_bigsun", blackboard=[{"key":"burn_interval","value":3.0},{"key":"level","value":2.0}])\n'
                    'level.add_env_system("env_051_oxi_fire_rain_slot").add_trap("trap_032_mound", 4, 5)\n'
                    'level.set_functional_tile(4, 3, "tile_smog").set_functional_tile(5, 5, "tile_corrosion").set_functional_tile(2, 5, "tile_corrosion_2")\n'
                    'level.set_functional_tile(5, 7, "tile_defbreak").set_functional_tile(5, 8, "tile_speedup").set_functional_tile(4, 6, "tile_rcm_crate").set_functional_tile(6, 5, "tile_rcm_operator")'
                ),
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(
                f"DONE [38 Weather x Classic Tiles] ({meta['elapsed_seconds']}s): "
                f"smog={telem_pre.get('smog')} corr1={telem_pre.get('corr1')} corr2={telem_pre.get('corr2')} "
                f"defb={telem_pre.get('defb')} spd={telem_pre.get('spd')} rcm_c={telem_pre.get('rcm_c')} rcm_o={telem_pre.get('rcm_o')} "
                f"mound={telem_pre.get('mound')} storm={telem_live.get('storm')} sun={telem_live.get('sun')} oxi={telem_live.get('oxi')} "
                f"enemies={telem_live.get('enemies')} mae={mae_pre_live} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        _cleanup_slot(safe_slot, slot_tmp_dir, keep_warm)
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #38: Weather Env Stack x 7 Remaining Classic Functional Tiles")
    parser.add_argument("--slot", default="sw_b1", help="Warm worker slot name")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm slot alive after run")
    parser.add_argument("--dry-run", action="store_true", help="Build & validate bundle only")
    args = parser.parse_args(argv)
    run_benchmark(slot=args.slot, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
