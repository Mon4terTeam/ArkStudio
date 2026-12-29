#!/usr/bin/env python3
"""Benchmark #27 — Dual-Mechanic Zero-Donor Mix: `sandbox_1` War Fog/Oasis/Steam × `act20side` Ideal City Auto-Cars.

Demonstrates TWO brand-new, non-conflicting Arknights event mechanics running side-by-side on a
100% zero-donor 12x8 arena (`sandbox_1` desert oasis visuals + GAP-5 zero-host FogCamera):
  - **West Wing (`sandbox_1` 战争迷雾、池沼与隐焰)**:
      * `env_004_fog` + `map_tags=["sandbox_1"]` + GAP-5 zero-host `FogCamera` + `FogTile` volumetric War Fog
      * Verbatim `sandbox1_10` recessed 3D desert oasis puddles (`tile_puddle`)
      * Native subterranean volcanic steam vents (`tile_steam`, `cd_min/cd_max/damage`)
      * Destructible ruins (`trap_413_hiddenstone`) + Expedition Fog Beacons (`trap_459_xblight`, inst + deployable card)
      * Live `sandbox_1` desert wildlife (`enemy_7005_xbbull`, `7020_xbtor`, `7021_xbmoth`, `7015_xbcrab2`)
  - **East Wing (`act20side` 理想城自走车赛道)**:
      * `trap_080_garage` (自走车出发点 — active skill `CastSkillForTrapGarage`, spends 3 DP to launch `enemy_1265_durcar`)
      * `trap_081_turngear` (自走车单行道 — 3 pre-placed directional chevrons forming a live loop + deployable card)
      * Live `act20side` Durin beach enemies (`enemy_1258_durman`, `1259_durwar`, `1260_durmag`, `1261_dursho`)

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_27_fog_autocars.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_27_fog_autocars.py --slot sw_b3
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

V2_DIR = ARK_BATTLE_ROOT / "exports" / "video_preview" / "custom_map_preview" / "custom_map_v2"
IMAGES_DIR = V2_DIR / "images"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports" / "custom_map_bundles" / "mech_27_fog_autocars"
PRE_PNG = IMAGES_DIR / "mech_27_fog_autocars_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_27_fog_autocars_live.png"
META_PATH = V2_DIR / "mech_27_meta.json"

LUA_FOG_CAR_TELEMETRY = r"""
local bc = CS.Torappu.Battle.BattleController.instance
local mp = bc and bc.map
local fog_cams = 0
local ok_fc, fcs = pcall(function()
  return CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Rendering.FogCamera))
end)
if ok_fc and fcs then fog_cams = fcs.Length end

local fog_tiles, fog_lit = 0, 0
local ok_ft, fts = pcall(function()
  return CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Rendering.FogTile))
end)
if ok_ft and fts then fog_tiles = fts.Length end

local tile_in_fog, tile_clear, tile_total = 0, 0, 0
local tile_info_sample = ""
pcall(function()
  if mp then
    local h = mp.height or 8
    local w = mp.width or 12
    for r = 0, h - 1 do
      for c = 0, w - 1 do
        local ok_t, t = pcall(function() return mp:GetTile(CS.Torappu.GridPosition(r, c)) end)
        if not ok_t or not t then
          ok_t, t = pcall(function() return mp:GetTile(r, c) end)
        end
        if ok_t and t then
          tile_total = tile_total + 1
          local ok_i, info = pcall(function() return tostring(t.tileInfo) end)
          if ok_i and info then
            if tile_info_sample == "" then tile_info_sample = info end
            -- Sandbox fog marks revealed tiles with REVEALED/LIGHT or clears FOG_OF_WAR bit
            if string.find(info, "FOG") or string.find(info, "DARK") or info == "4" or info == "12" then
              tile_in_fog = tile_in_fog + 1
            else
              tile_clear = tile_clear + 1
            end
          end
        end
      end
    end
  end
end)

local garage_cnt, garage_sp, turngear_cnt, beacon_cnt, stone_cnt = 0, -1, 0, 0, 0
local ok_tr, traps = pcall(function()
  return CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Trap))
end)
if ok_tr and traps then
  for i = 0, traps.Length - 1 do
    local tr = traps[i]
    if tr and tr.data then
      local k = tostring(tr.data.id or "")
      if k == "trap_080_garage" then
        garage_cnt = garage_cnt + 1
        local ok_s, sp = pcall(function() return tr.sp:AsFloat() end)
        if ok_s and sp then garage_sp = math.floor(sp * 10 + 0.5) / 10 end
      elseif k == "trap_081_turngear" then
        turngear_cnt = turngear_cnt + 1
      elseif k == "trap_459_xblight" then
        beacon_cnt = beacon_cnt + 1
      elseif k == "trap_413_hiddenstone" then
        stone_cnt = stone_cnt + 1
      end
    end
  end
end

local car_cnt = 0
local enemy_keys = {}
local ok_en, enemies = pcall(function()
  return CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
end)
if ok_en and enemies then
  for i = 0, enemies.Length - 1 do
    local e = enemies[i]
    if e then
      local ek = ""
      pcall(function() ek = tostring(e.id or "") end)
      if ek == "" then pcall(function() ek = tostring(e.data.key or "") end) end
      enemy_keys[ek] = (enemy_keys[ek] or 0) + 1
      if string.find(ek, "car") or ek == "enemy_1265_durcar" then
        car_cnt = car_cnt + 1
      end
    end
  end
end
local ek_list = {}
for k, v in pairs(enemy_keys) do table.insert(ek_list, k .. ":" .. v) end
table.sort(ek_list)

return string.format(
  "FC27|fog_cams=%d|fog_tiles=%d|fog_lit=%d|tile_vis=%d/%d|sample=%s|garage=%d|garage_sp=%.1f|turngear=%d|beacons=%d|stones=%d|cars=%d|ek=%s",
  fog_cams, fog_tiles, fog_lit, tile_clear, tile_total, tile_info_sample,
  garage_cnt, garage_sp, turngear_cnt, beacon_cnt, stone_cnt, car_cnt, table.concat(ek_list, ",")
)
"""

LUA_TRIGGER_GARAGE = r"""
local ok_tr, traps = pcall(function()
  return CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Trap))
end)
if not ok_tr or not traps then return "NO_TRAPS" end
for i = 0, traps.Length - 1 do
  local tr = traps[i]
  if tr and tr.data and tostring(tr.data.id) == "trap_080_garage" then
    local sp_v = -1
    pcall(function() sp_v = tr.sp:AsFloat() end)
    return string.format("GARAGE_FOUND|sp=%.1f", sp_v)
  end
end
return "NO_GARAGE"
"""


def _parse_fc_telem(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k == "tile_vis" and "/" in v:
            a, b = v.split("/", 1)
            res["tile_vis"] = int(a)
            res["tile_total"] = int(b)
        elif k == "garage_sp":
            res[k] = float(v)
        else:
            try:
                res[k] = int(v)
            except ValueError:
                res[k] = v
    return res


def build_fog_autocars_level() -> CustomLevelBuilder:
    """Build a 12x8 Zero-Donor Desert Oasis & Ideal City Auto-Car Track."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_27_fog_autocars",
        bgm_event="bat_sandbox1_01",
        initial_cost=85,
        max_cost=99,
        life_points=10,
        character_limit=9,
        random_seed=272004,
    )

    # 1. Outer forbidden perimeter + raised sandbox sandstone interior
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")
    level.fill_rect(1, 1, 6, 10, "tile_wall")

    # 2. West Wing (`sandbox_1` Desert Oasis & Steam Canyon, cols 1..5)
    #    - North road row 5 (cols 1..5) + South road row 2 (cols 1..5)
    #    - West connector col 1 (rows 2..5) + central oasis col 2..5
    level.fill_rect(5, 1, 5, 10, "tile_road")  # Main trans-arena northern highway!
    level.fill_rect(2, 1, 2, 10, "tile_road")  # Main trans-arena southern boulevard!
    level.fill_rect(2, 2, 5, 2, "tile_road")   # West desert crossing
    level.fill_rect(2, 6, 5, 6, "tile_road")   # Central auto-car turn lane!
    level.fill_rect(2, 10, 5, 10, "tile_road") # East auto-car launch straightaway!
    level.fill_rect(1, 5, 2, 5, "tile_road")   # Exit throat into Blue Box (1,5)

    # 3. Verbatim `sandbox_1` functional tiles:
    #    - 2x2 Recessed 3D Oasis Puddle (`tile_puddle`) in the heart of West Oasis
    for r, c in [(3, 3), (3, 4), (4, 3), (4, 4)]:
        level.set_functional_tile(r, c, "tile_puddle")
    #    - Subterranean Volcanic Steam Vents (`tile_steam`) erupting along West approaches
    steam_bb = [
        {"key": "cd_max", "value": 3.2, "valueStr": None},
        {"key": "cd_min", "value": 2.0, "valueStr": None},
        {"key": "damage", "value": 120.0, "valueStr": None},
    ]
    for r, c in [(5, 2), (5, 4), (2, 2), (2, 4)]:
        level.set_functional_tile(r, c, "tile_steam", blackboard=steam_bb)

    # 4. Spawn & Objective Gates:
    #    - West Red Gate (5,0): sandbox_1 desert beasts marching through steam & war fog
    #    - East Red Gate (5,11): act20side Durin beach squad entering the auto-car track
    #    - South-Center Blue Box (1,5): shared defense objective
    level.set_tile(5, 0, "tile_start")
    level.set_tile(5, 11, "tile_start")
    level.set_tile(1, 5, "tile_end")

    # 5. West Wing Traps (`sandbox_1`):
    #    - Destructible desert ruins (`trap_413_hiddenstone`) on West flanks
    level.add_trap("trap_413_hiddenstone", 3, 2, direction="right", alias="hidden_stone_nw")
    level.add_trap("trap_413_hiddenstone", 2, 3, direction="right", alias="hidden_stone_sw")
    #    - One pre-placed Lv2 Expedition Beacon (`trap_459_xblight`, directional rangeId="3-8" -> rows 2..4, cols 7..10)
    #      on East terrace (3,7) facing RIGHT so PRE cleanly contrasts thick sepia War Fog across the ENTIRE West Oasis
    #      (cols 0..6) vs 100% sunlit East Auto-Car racetrack (cols 7..10, keeping BOTH launched `enemy_1265_durcar`
    #      cars at full alpha=1.00!); deploy 2nd Lv2 beacon at (4,1) facing RIGHT in LIVE to lift West Fog!
    level.add_trap("trap_459_xblight", 3, 7, direction="right", level=2, alias="beacon_east_pre")
    level.add_token_card("trap_459_xblight", initial_cnt=2, level=2)

    # 6. East Wing Traps (`act20side` Ideal City Self-Driving Car Circuit):
    #    - `trap_080_garage` at (2,10) facing UP -> launches `enemy_1265_durcar` north up col 10!
    #    - `trap_081_turngear` loop: (5,10) LEFT -> (5,6) DOWN -> (2,6) RIGHT
    #    - Plus 4 deployable `trap_081_turngear` cards so player can dynamically re-route cars!
    level.add_trap("trap_080_garage", 2, 10, direction="up", alias="durin_garage")
    level.add_trap("trap_081_turngear", 5, 10, direction="left", alias="turn_ne_left")
    level.add_trap("trap_081_turngear", 5, 6, direction="down", alias="turn_nw_down")
    level.add_trap("trap_081_turngear", 2, 6, direction="right", alias="turn_sw_right")
    level.add_token_card("trap_081_turngear", initial_cnt=4)

    # 7. Ensure `enemy_1265_durcar` is registered in enemyDbRefs for TrapGarageSummonEnemy!
    level.add_enemy_ref("enemy_1265_durcar")

    # 8. Auto-compute BFS routes & spawn BOTH sandbox_1 wildlife AND act20side Durin squads!
    #    Timed so at live capture (~22.5s) BOTH wings are mid-clash AND 2 unobstructed self-driving cars
    #    are visibly cruising & turning on the sunlit East racetrack loop!
    level.auto_routes()
    # Route 0 (West gate (5,0) -> (1,5)): sandbox_1 desert beasts
    level.add_spawn("enemy_7020_xbtor", count=3, pre_delay=10.5, interval=2.2, route_index=0)
    level.add_spawn("enemy_7005_xbbull", count=2, pre_delay=11.8, interval=2.8, route_index=0)
    level.add_spawn("enemy_7021_xbmoth", count=2, pre_delay=12.8, interval=3.0, route_index=0)
    level.add_spawn("enemy_7015_xbcrab2", count=1, pre_delay=14.2, interval=4.0, route_index=0)
    # Route 1 (East gate (5,11) -> (1,5)): act20side Durin beach crew (spaced cleanly off col 10)
    level.add_spawn("enemy_1258_durman", count=3, pre_delay=11.0, interval=2.1, route_index=1)
    level.add_spawn("enemy_1259_durwar", count=2, pre_delay=12.6, interval=2.6, route_index=1)
    level.add_spawn("enemy_1260_durmag", count=2, pre_delay=14.2, interval=2.8, route_index=1)
    level.add_spawn("enemy_1261_dursho", count=1, pre_delay=16.5, interval=3.5, route_index=1)
    return level


def build_fog_autocars_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `sandbox_1` Desert Oasis visuals + explicit `mount_vision("fog")` + `act20side` auto-car circuit."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("sandbox_1", mode="standalone", map_size=(w, h))
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.16, 0.14, 0.10])
        .set_albedo_gain(1.12)
        .apply_theme_mechanics("sandbox_1", level)
        .apply_theme_mechanics("act20side", level)
        .mount_vision("fog")
        .enable_functional_tile_fallbacks(level)
    )
    return builder


def run_benchmark(
    *,
    slot: str = "sw_b3",
    display: str = "auto",
    keep_warm: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    t0 = time.monotonic()
    level = build_fog_autocars_level()
    builder = build_fog_autocars_map(level)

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
    bw = CustomMapBuilder.from_config_file(cfg_path).validate(check_files=True)
    if bw:
        raise AssertionError(f"Bundle validation failed: {bw}")

    print(
        f"[#27 Fog x AutoCars] Exported bundle -> {bundle_dir} "
        f"(tags={level.to_level_dict()['mapData']['tags']}, "
        f"hl_mode={builder.to_config().get('dynamic_highlight_camera_mode')}, warnings=0)",
        flush=True,
    )
    if dry_run:
        return {"dry_run": True, "bundle_dir": str(bundle_dir)}

    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["asset_root"] = str(bundle_dir.resolve())
    lvl_doc = json.loads(lvl_path.read_text(encoding="utf-8"))

    safe_slot = str(slot).strip().replace("/", "_") or "sw_b3"
    slot_tmp_dir = TMP_QA_ROOT / safe_slot
    slot_tmp_dir.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    meta: dict[str, Any] = {}
    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_27_fog_autocars",
            custom_level=lvl_doc,
            scene_name=scene_name,
            operators=list(DEFAULT_OPS),
            headless=False,
            warm=bool(keep_warm),
            warm_key=safe_slot,
            worker_slot=safe_slot,
            display=display,
            trace=False,
        ) as sess:
            cam_note = "native_camera_auto"
            sess.step(frames=6, mode="realtime")
            time.sleep(0.25)

            resp = sess.client.request({"cmd": "custom_map_rebuild", "config": cfg})
            cm = resp.get("custom_map") or {}
            if cm.get("errors"):
                raise AssertionError(f"C++ rebuild errors: {cm['errors']}")

            # Step 24 frames (0.8s) -> PRE captures FogCamera contrast (fogged West vs east beacon),
            # 3D oasis puddles, hidden stones, orange garage & 3 directional turngears!
            sess.step(frames=24, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            assert _png_is_valid(PRE_PNG), f"Invalid PRE screenshot: {PRE_PNG}"
            pre_rgb = _rgb_mean(PRE_PNG)
            pre_telem = _parse_fc_telem(str(sess.lua_eval(LUA_FOG_CAR_TELEMETRY)))
            st_pre = sess.state()

            # Deploy operators in West & Central + deploy 2nd Expedition Beacon (`trap_459_xblight`)
            # directly into the foggy West Oasis to pierce the war fog + deploy a live `trap_081_turngear`!
            d_eyja = sess.deploy("char_180_amgoat", 4, 5, direction="left", commit=True)
            d_hosh = sess.deploy("char_136_hsguma", 5, 5, direction="right", commit=True)
            d_myrt = sess.deploy("char_151_myrtle", 2, 5, direction="left", commit=True)

            dep_beacon: dict[str, Any]
            try:
                bt_b = sess.buildable_tiles("trap_459_xblight").get("tiles") or []
                bt_bset = {(int(t["row"]), int(t["col"])) for t in bt_b}
                b_pos = next((c for c in [(4, 1), (3, 1), (6, 2), (4, 2), (3, 3), (4, 3)] if c in bt_bset), None)
                if b_pos is None and bt_bset:
                    b_pos = sorted(bt_bset)[0]
                if b_pos is not None:
                    rb = sess.deploy("trap_459_xblight", b_pos[0], b_pos[1], direction="right", commit=True)
                    dep_beacon = {"pos": list(b_pos), "ok": bool(rb.get("ok", True)), "buildable_cnt": len(bt_bset)}
                else:
                    dep_beacon = {"ok": False, "buildable_cnt": 0}
            except Exception as exc:
                dep_beacon = {"ok": False, "error": str(exc)}

            dep_turn: dict[str, Any]
            try:
                bt_t = sess.buildable_tiles("trap_081_turngear").get("tiles") or []
                bt_tset = {(int(t["row"]), int(t["col"])) for t in bt_t}
                # Place 4th turngear along the loop (e.g. (5,8) LEFT or (3,6) DOWN) so cars boost & stay on-track!
                t_pos = next((c for c in [(5, 8), (3, 6), (2, 8), (4, 6)] if c in bt_tset), None)
                t_dir = "left" if t_pos == (5, 8) else ("down" if t_pos in ((3, 6), (4, 6)) else "right")
                if t_pos is None and bt_tset:
                    t_pos = sorted(bt_tset)[0]
                if t_pos is not None:
                    rt = sess.deploy("trap_081_turngear", t_pos[0], t_pos[1], direction=t_dir, commit=True)
                    dep_turn = {"pos": list(t_pos), "dir": t_dir, "ok": bool(rt.get("ok", True)), "buildable_cnt": len(bt_tset)}
                else:
                    dep_turn = {"ok": False, "buildable_cnt": 0}
            except Exception as exc:
                dep_turn = {"ok": False, "error": str(exc)}

            print(
                f"  [deploy] eyja={d_eyja.get('ok')} hosh={d_hosh.get('ok')} myrtle={d_myrt.get('ok')} "
                f"beacon={dep_beacon} turngear={dep_turn}",
                flush=True,
            )

            # Fast-forward 310 frames (~10.3s) so trap_080_garage naturally hits 10/10 SP -> launch Car #1!
            sess.step(frames=310, mode="fast", include_trace=False)
            garage_probe_1 = str(sess.lua_eval(LUA_TRIGGER_GARAGE))
            sk_r1 = sess.skill("trap_080_garage", commit=True)
            print(f"  [garage #1] {garage_probe_1}|sess_skill={sk_r1.get('ok', True)}", flush=True)

            # Step 310 frames (~10.3s) in fast/realtime mix so Car #1 completes the turngear loop onto the
            # open South boulevard (2,7..9) AND trap_080_garage recharges to 10/10 SP -> launch Car #2!
            sess.step(frames=220, mode="fast", include_trace=False)
            for _ in range(3):
                sess.step(frames=30, mode="realtime", include_trace=False)
            garage_probe_2 = str(sess.lua_eval(LUA_TRIGGER_GARAGE))
            sk_r2 = sess.skill("trap_080_garage", commit=True)
            garage_launch = f"car1={sk_r1.get('ok', True)}|car2={sk_r2.get('ok', True)}({garage_probe_2})"
            print(f"  [garage #2] {garage_launch}", flush=True)

            # Step 50 frames (~1.67s) in realtime so Car #2 zooms completely unobstructed up sunlit col 10
            # (row ~3.6) while Car #1 cruises East along wide-open sunlit row 2 (col ~8.5), BOTH at alpha=1.00!
            step_res: dict[str, Any] = {}
            for step_idx in range(2):
                step_res = sess.step(frames=25, mode="realtime", include_trace=False)
            car_positions = str(
                sess.lua_eval(
                    r"""
local out = {}
local ens = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
for i = 0, ens.Length - 1 do
  local e = ens[i]
  local k = ""
  pcall(function() k = tostring(e.id or "") end)
  if string.find(k, "1265") or string.find(k, "durcar") then
    local p = e.transform.position
    local gp = ""
    pcall(function() gp = tostring(e.mapPosition) end)
    local alpha = -1
    pcall(function()
      local sa = e.gameObject:GetComponentInChildren(typeof(CS.Spine.Unity.SkeletonAnimation), true)
      if sa and sa.skeleton then alpha = sa.skeleton.A end
    end)
    table.insert(out, string.format("%s@gp=%s/world=(%.2f,%.2f)/a=%.2f", k, gp, p.x, p.y, alpha))
  end
end
return table.concat(out, "; ")
"""
                )
            )
            print(f"  [cars_live] {car_positions}", flush=True)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            assert _png_is_valid(LIVE_PNG), f"Invalid LIVE screenshot: {LIVE_PNG}"
            live_rgb = _rgb_mean(LIVE_PNG)
            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            live_telem = _parse_fc_telem(str(sess.lua_eval(LUA_FOG_CAR_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()

            env_bridge = cm.get("env_lighting_bridge") or {}
            meta = {
                "benchmark_id": "mech_27_fog_autocars",
                "title": "基准 ㉗ · 生息演算战争迷雾/池沼/隐焰 × 理想城自走车双机制混搭 (sandbox_1 × act20side · Tier 2)",
                "subtitle": "零宿主 12×8 沙漠绿洲与自走车赛道 + GAP-5 FogCamera 实时迷雾破雾（监视哨站/遗迹残骸/池沼/隐焰 × 自走车出发点/单行道）",
                "tier": 2,
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "sandbox_1",
                "mechanics_themes": ["sandbox_1", "act20side"],
                "env_systems": ["env_004_fog"],
                "images": {
                    "pre": f"images/{PRE_PNG.name}",
                    "live": f"images/{LIVE_PNG.name}",
                },
                "rgb_mean": {
                    "pre": [round(x, 1) for x in pre_rgb],
                    "live": [round(x, 1) for x in live_rgb],
                },
                "mae_pre_vs_live": round(mae_pre_live, 2),
                "camera_note": cam_note,
                "bundle_dir": str(bundle_dir.relative_to(REPO_ROOT)),
                "validation_warnings": [],
                "runtime": {
                    "realtime_shader_loaded": cm.get("realtime_shader_loaded"),
                    "heightfield_uploaded": cm.get("heightfield_uploaded"),
                    "dynamic_fog_camera_spawned": env_bridge.get(
                        "dynamic_fog_camera_spawned",
                        cm.get("dynamic_fog_camera_spawned"),
                    ),
                    "highlight_camera_mode": env_bridge.get("mode", cm.get("dynamic_highlight_camera_mode")),
                    "qs_shadows": cm.get("qs_shadows"),
                    "errors": cm.get("errors") or [],
                },
                "fog_autocars_telemetry": {
                    "pre": pre_telem,
                    "live": live_telem,
                    "garage_launch": garage_launch,
                    "cars_live_positions": car_positions,
                    "deployments": {
                        "char_180_amgoat": {"pos": [4, 5], "ok": bool(d_eyja.get("ok", True))},
                        "char_136_hsguma": {"pos": [5, 5], "ok": bool(d_hosh.get("ok", True))},
                        "char_151_myrtle": {"pos": [2, 5], "ok": bool(d_myrt.get("ok", True))},
                        "trap_459_xblight": dep_beacon,
                        "trap_081_turngear": dep_turn,
                    },
                    "pre_frame": int(st_pre.get("frame") or 0),
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(
                f"DONE [#27 Fog x AutoCars] ({meta['elapsed_seconds']}s): "
                f"fog_cams={live_telem.get('fog_cams')} fog_lit={pre_telem.get('fog_lit')}->{live_telem.get('fog_lit')}/{live_telem.get('fog_tiles')} "
                f"tile_vis={pre_telem.get('tile_vis')}->{live_telem.get('tile_vis')} | "
                f"beacons={pre_telem.get('beacons')}->{live_telem.get('beacons')} stones={live_telem.get('stones')} | "
                f"garage={garage_launch} cars={live_telem.get('cars')} turngear={pre_telem.get('turngear')}->{live_telem.get('turngear')} | "
                f"enemies={meta['fog_autocars_telemetry']['enemies_count']} kills={meta['fog_autocars_telemetry']['kill_count']} "
                f"mae={meta['mae_pre_vs_live']} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        if slot_tmp_dir.exists():
            shutil.rmtree(slot_tmp_dir, ignore_errors=True)
    return meta


def main() -> int:
    ap = argparse.ArgumentParser(description="Benchmark #27: Zero-Donor sandbox_1 War Fog x act20side Ideal City Auto-Cars")
    ap.add_argument("--slot", default="sw_b3", help="Warm slot name (default: sw_b3)")
    ap.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    ap.add_argument("--keep-warm", action="store_true", help="Keep warm Unity player alive after run")
    ap.add_argument("--dry-run", action="store_true", help="Validate & export portable bundle without Unity")
    args = ap.parse_args()
    run_benchmark(slot=args.slot, display=args.display, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
