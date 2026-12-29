#!/usr/bin/env python3
"""Benchmark #34 — Zero-Donor Dual-Mechanic Mix: `act50side` Monster Hunter Wyvern Riding × `ro6` Blackstream Storm & Altar.

Demonstrates a lush emerald bamboo-canyon × mystical Blackstream-storm dual-mechanic arena on a 100%
zero-donor 12x8 sanctuary (`act50side_05` emerald bamboo canyon + mounted `rogue6_b-6` bioluminescent flora):
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`, zero donor backdrop)
  - **Dual Live `env_system_new` Stacking (Zero HighlightCamera Conflict)**:
    1. `env_039_act50side` (`Act50SideRidingManager` — official Monster Hunter Wyvern Riding gauge HUD)
    2. `env_047_rogue6_storm` (`StormManager` — official Rogue 6 directional storm & tile shelter mechanics)
  - **Wing A (`act50side` 炽热龙骑与翔虫狩猎 / Monster Hunter Collab)**:
    * Official `trap_277_pycblk` (`盘踞岩峰` crag perch) + deployable Wirebug Hunter Art token cards:
      `trap_275_pycfly` (`翔虫闪击`), `trap_276_pycstp` (`束缚铁虫丝`), `trap_284_ctlzog` (`御龙：雷狼龙`)!
    * Authentic Monster Hunter boss & wyvern pack: `enemy_1573_pyczog` (Zinogre 雷狼龙 with live riding gauge!),
      `enemy_10134_pycspy` (Shadowsilk Spider), `enemy_10136_pycblk` (Crag-Armor Beast), `enemy_10129_pycdog`!
  - **Wing B (`ro6` 沉沦者的黑流树海 · 荒原风暴、祭台与探险者)**:
    * Official `trap_343_shmetr` (`祭台` Storm Altar), `trap_344_shadvr` & `trap_348_shadvr2` (`探险者` Explorers),
      and twin `trap_325_shfort` (`“危朽”` Blackstream crumbling rune monoliths)!
    * Authentic Rogue 6 Blackstream enemies: `enemy_2133_shdopl`, `enemy_2135_shkrbt`,
      `enemy_2136_shcolo`, `enemy_2152_shezlc`!
  - Live 30Hz combat deploys operators + live Wirebug Hunter Arts (`trap_275_pycfly` / `trap_276_pycstp`)
    directly against Zinogre & Blackstream beasts under an active Rogue 6 directional storm!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_34_dragon_storm.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_34_dragon_storm.py --slot sw_b1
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
PRE_PNG = IMAGES_DIR / "mech_34_dragon_storm_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_34_dragon_storm_live.png"
META_PATH = V2_ROOT / "mech_34_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_34_dragon_storm"

LUA_DRAGON_STORM_TELEMETRY = r"""
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Unit) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Act50SideRidingManager) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.StormManager) end)

local pycblk, shmetr, shadvr, shfort, wirebug = 0, 0, 0, 0, 0
local zog_cnt, mh_cnt, ro6_cnt, ops_cnt, enemies_cnt = 0, 0, 0, 0, 0
local units = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Unit))
for i = 0, units.Length - 1 do
    local u = units[i]
    if u ~= nil and u.gameObject.activeInHierarchy then
        local cls = u:GetType().Name
        local tid = ""
        pcall(function() if u.data.key ~= nil then tid = tostring(u.data.key) end end)
        if tid == "" then pcall(function() if u.data.templateKey ~= nil then tid = tostring(u.data.templateKey) end end) end
        if tid == "" then pcall(function() if u.data.id ~= nil then tid = tostring(u.data.id) end end) end
        if string.find(tid, "trap_277_pycblk", 1, true) then pycblk = pycblk + 1
        elseif string.find(tid, "trap_343_shmetr", 1, true) then shmetr = shmetr + 1
        elseif string.find(tid, "trap_344_shadvr", 1, true) or string.find(tid, "trap_348_shadvr2", 1, true) then shadvr = shadvr + 1
        elseif string.find(tid, "trap_325_shfort", 1, true) then shfort = shfort + 1
        elseif string.find(tid, "trap_275_pycfly", 1, true) or string.find(tid, "trap_276_pycstp", 1, true) then wirebug = wirebug + 1
        elseif string.find(tid, "pyczog", 1, true) then zog_cnt = zog_cnt + 1; mh_cnt = mh_cnt + 1
        elseif string.find(tid, "pyc", 1, true) and cls == "Enemy" then mh_cnt = mh_cnt + 1
        elseif string.find(tid, "_sh", 1, true) and cls == "Enemy" then ro6_cnt = ro6_cnt + 1
        end
        if cls == "Character" then ops_cnt = ops_cnt + 1
        elseif cls == "Enemy" then enemies_cnt = enemies_cnt + 1 end
    end
end

local act50_env, rideable_cnt, storm_env, storm_dir = 0, 0, 0, -1
pcall(function()
    local rms = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Act50SideRidingManager))
    act50_env = rms.Length
    if rms.Length > 0 then
        local d = rms[0].m_rideableEnemyDict
        if d ~= nil then rideable_cnt = d.Count end
    end
end)
pcall(function()
    local sms = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.StormManager))
    storm_env = sms.Length
    if sms.Length > 0 then
        storm_dir = tonumber(sms[0].StormDirection) or 0
    end
end)

local env_objs = 0
local trs = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.UnityEngine.Transform))
for i = 0, trs.Length - 1 do
    local nm = string.lower(trs[i].name)
    if string.find(nm, "act50side", 1, true) or string.find(nm, "rogue6_storm", 1, true) then
        env_objs = env_objs + 1
    end
end

return string.format(
    "DS_TELEM|pycblk=%d|shmetr=%d|shadvr=%d|shfort=%d|wirebug=%d|zog=%d|mh=%d|ro6=%d|ops=%d|enemies=%d|act50_env=%d|rideable=%d|storm_env=%d|storm_dir=%d|env_objs=%d",
    pycblk, shmetr, shadvr, shfort, wirebug, zog_cnt, mh_cnt, ro6_cnt, ops_cnt, enemies_cnt, act50_env, rideable_cnt, storm_env, storm_dir, env_objs
)
"""


def _parse_telem(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" in part:
            k, v = part.split("=", 1)
            res[k] = int(v) if (v and v.lstrip("-").isdigit()) else v
    return res


def build_dragon_storm_level() -> CustomLevelBuilder:
    """Build a structured 12x8 Bamboo Canyon × Blackstream Storm dual-mechanic sanctuary."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_34_dragon_storm",
        bgm_event="bat_m01_01",
        initial_cost=80,
        max_cost=99,
        character_limit=8,
        life_points=10,
    )

    # 1. Outer highland canyon rim (rows 0,7 & cols 0,11) + central sanctuary terrace
    level.fill_rect(0, 0, 7, 11, "tile_wall")
    level.fill_rect(0, 0, 0, 11, "tile_forbidden")
    level.fill_rect(7, 0, 7, 11, "tile_forbidden")
    level.fill_rect(0, 0, 7, 0, "tile_forbidden")
    level.fill_rect(0, 11, 7, 11, "tile_forbidden")

    # Twin broad combat canyons:
    #   North Wyvern Canyon (row 5, cols 1..10): Zinogre & MH monsters charge West!
    #   South Blackstream Trail (row 2, cols 1..10): Rogue 6 beasts charge West under the storm!
    #   Central crossroads (rows 2..5, cols 4..7) bridging both mechanics!
    level.fill_rect(5, 1, 5, 10, "tile_road")
    level.fill_rect(2, 1, 2, 10, "tile_road")
    level.fill_rect(3, 4, 4, 7, "tile_road")
    # Center ranged hunting perches flanked by canyon walls
    level.set_tile(4, 2, "tile_wall")
    level.set_tile(3, 2, "tile_wall")
    level.set_tile(4, 3, "tile_wall")
    level.set_tile(3, 3, "tile_wall")
    level.set_tile(6, 4, "tile_wall")
    level.set_tile(1, 4, "tile_wall")
    level.set_tile(4, 8, "tile_wall")
    level.set_tile(3, 8, "tile_wall")
    level.set_tile(4, 9, "tile_wall")
    level.set_tile(3, 9, "tile_wall")

    # 2. Dual env_system_new:
    #    - `env_039_act50side` is injected via `apply_theme_mechanics("act50side_05", level)`
    #    - `env_047_rogue6_storm` (`StormManager`) blows East->West storm gusts (direction=3)!
    level.add_env_system(
        "env_047_rogue6_storm",
        blackboard=[{"key": "direction", "value": 3.0, "valueStr": None}],
    )
    level.add_map_tag("rogue_6")

    # --- WING A (`act50side` Monster Hunter Wyvern Riding & Wirebug Hunter Arts) ---
    # Official rocky crag perch (`trap_277_pycblk`) on center-west floor + deployable Wirebug cards!
    level.set_tile(4, 4, "tile_floor")
    level.add_trap("trap_277_pycblk", 4, 4, direction="RIGHT", skill_index=-1, alias="trap_277_pycblk#1")
    # Official Wirebug Hunter Arts & Wyvern Riding token cards in player's bar!
    level.add_token_card("trap_275_pycfly", initial_cnt=2, skill_index=0, hidden=False)
    level.add_token_card("trap_276_pycstp", initial_cnt=2, skill_index=0, hidden=False)
    level.add_token_card("trap_284_ctlzog", initial_cnt=1, skill_index=0, hidden=False)

    # --- WING B (`ro6` Blackstream Storm Altar, Explorers & Crumbling Monoliths) ---
    # Official Storm Altar (`trap_343_shmetr`) anchoring the central-east sanctuary!
    level.set_tile(3, 7, "tile_floor")
    level.add_trap("trap_343_shmetr", 3, 7, direction="LEFT", skill_index=0, alias="trap_343_shmetr#1")
    # Twin Expedition Explorers (`trap_344_shadvr` & `trap_348_shadvr2`) holding the crossroad!
    level.add_trap("trap_344_shadvr", 4, 6, direction="RIGHT", skill_index=0, alias="trap_344_shadvr#1")
    level.add_trap("trap_348_shadvr2", 3, 5, direction="RIGHT", skill_index=0, alias="trap_348_shadvr2#1")
    # Twin Blackstream Crumbling Rune Monoliths (`trap_325_shfort`, matching ro6_b6!)
    level.set_tile(6, 7, "tile_floor")
    level.set_tile(1, 7, "tile_floor")
    level.add_trap("trap_325_shfort", 6, 7, direction="LEFT", skill_index=0, alias="trap_325_shfort#1")
    level.add_trap("trap_325_shfort", 1, 7, direction="LEFT", skill_index=0, alias="trap_325_shfort#2")

    # 3. Gates: East Red Spawns (5,10) & (2,10) -> West Blue Boxes (5,1) & (2,1)
    level.set_tile(5, 10, "tile_start")
    level.set_tile(2, 10, "tile_start")
    level.set_tile(5, 1, "tile_end")
    level.set_tile(2, 1, "tile_end")

    # 4. Auto-routes + Authentic Monster Hunter (Zinogre + Wyvern pack) & Rogue 6 Blackstream waves!
    #    (Note: `enemy_2133_shdopl` is a ro6 mimic requiring ro6 run-pool data; use verified standalone enemies.)
    level.auto_routes()
    # Route 0 (North): ⚡ Zinogre (`enemy_1573_pyczog`) leading Crag-Armor Beast, Reverse-Shell Turtle & Wyvern Hounds!
    level.add_spawn("enemy_1573_pyczog", count=1, pre_delay=0.2, interval=2.0, route_index=0)
    level.add_spawn("enemy_10136_pycblk", count=1, pre_delay=1.4, interval=2.5, route_index=0)
    level.add_spawn("enemy_10133_pycrol", count=1, pre_delay=2.4, interval=2.5, route_index=0)
    level.add_spawn("enemy_10129_pycdog", count=2, pre_delay=3.2, interval=1.8, route_index=0)
    # Route 1 (South): Rogue 6 Blackstream Forest pack (`shcolo`, `shkrbt`, `shezlc`)!
    level.add_spawn("enemy_2136_shcolo", count=1, pre_delay=0.4, interval=2.5, route_index=1)
    level.add_spawn("enemy_2135_shkrbt", count=2, pre_delay=1.4, interval=2.0, route_index=1)
    level.add_spawn("enemy_2152_shezlc", count=2, pre_delay=2.6, interval=2.0, route_index=1)
    return level


def build_dragon_storm_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `act50side_05` emerald bamboo canyon + mounted `rogue6_b-6` bioluminescent flora."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act50side_05", mode="standalone", map_size=(w, h))
        .mount_theme_pack("rogue6_b-6")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.11, 0.16, 0.15])
        .set_albedo_gain(1.10)
        .apply_theme_mechanics("act50side_05", level)
        .enable_functional_tile_fallbacks(level)
    )

    # West Wing (`act50side_05` lush emerald bamboo & canyon stones)
    builder.place_prop("s_outworld_bamboobranch_c5c990cc63", 7, 2, theme="act50side_05", scale=0.95, name="mh_bamboo_nw")
    builder.place_prop("s_outworld_plantshrub_e6a2e10803", 0, 2, theme="act50side_05", scale=0.95, name="mh_shrub_sw")
    builder.place_prop("s_outworld_outstone_83179bc50e", 7, 4, theme="act50side_05", scale=0.92, name="mh_stone_n")
    builder.place_prop("s_outworld_plantshrub_32b3fdf0c4", 0, 4, theme="act50side_05", scale=0.88, name="mh_shrub_s")

    # East Wing (`rogue6_b-6` bioluminescent Blackstream Forest flora & vines)
    builder.place_prop("s_outworld_plant_flower_0792e7688b", 7, 8, theme="rogue6_b-6", scale=1.05, name="ro6_flower_ne")
    builder.place_prop("s_outworld_plant_flower_2b5ded67db", 0, 8, theme="rogue6_b-6", scale=1.0, name="ro6_flower_se")
    builder.place_prop("s_outworld_plant_flower_122b05ff1f", 7, 10, theme="rogue6_b-6", scale=0.85, name="ro6_bloom_ne")
    builder.place_prop("s_outworld_plant_flower_0ebaa2334f", 0, 10, theme="rogue6_b-6", scale=1.0, name="ro6_bloom_se")

    # Atmospheric dual lighting: emerald-thunder cyan over Zinogre canyon vs mystical teal-violet over Storm Altar!
    builder.add_lamp_at_tile(5, 5, color=[0.62, 0.96, 1.0], intensity=1.45, range_=5.2, height=2.1, kind="point", name="zinogre_thunder")
    builder.add_lamp_at_tile(3, 7, color=[0.74, 0.82, 1.0], intensity=1.45, range_=5.2, height=2.0, kind="point", name="storm_altar_glow")
    builder.add_lamp_at_tile(4, 3, color=[0.88, 1.0, 0.78], intensity=1.15, range_=4.8, height=2.1, kind="point", name="bamboo_sun")
    return builder


def _cleanup_slot(slot: str, slot_tmp_dir: Path, keep_warm: bool) -> None:
    if not keep_warm:
        for wp in list_warm_players():
            wkey = str(wp.get("key") or "")
            if (wkey == slot or wkey.startswith(f"{slot}-")) and wp.get("alive"):
                stop_warm_players(key=wkey)
        for p in (ARK_BATTLE_ROOT / "state" / "warm").glob(f"{slot}*.json"):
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
    level = build_dragon_storm_level()
    builder = build_dragon_storm_map(level)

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
        f"[34 Dragon x Storm] Exported bundle -> {bundle_dir} (warnings=0)",
        flush=True,
    )
    if dry_run:
        return {"dry_run": True, "bundle_dir": str(bundle_dir)}

    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["asset_root"] = str(bundle_dir.resolve())
    lvl_doc = json.loads(lvl_path.read_text(encoding="utf-8"))

    safe_slot = str(slot).strip().replace("/", "_") or "sw_b1"
    # Guard against stale dead warm descriptors from previous PID namespaces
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
            stage="custom_mech_34_dragon_storm",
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

            # Step 15 frames so Storm wind VFX, Crag Perch, Altar, Explorers & Wirebug cards render cleanly on PRE
            sess.step(frames=15, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            if not _png_is_valid(PRE_PNG):
                raise RuntimeError(f"Invalid PNG: {PRE_PNG}")
            print("[34] PRE_PNG captured -> running PRE Lua...", flush=True)
            telem_pre = _parse_telem(str(sess.lua_eval(LUA_DRAGON_STORM_TELEMETRY)))
            print(f"[34] PRE Lua ok: {telem_pre.get('raw')}", flush=True)

            # Live 30Hz combat:
            # 1) Deploy Hoshiguma on North Wyvern lane (5,4), Myrtle on South Blackstream lane (2,4),
            #    and Eyjafjalla on central highland (4,3) facing RIGHT to light up Zinogre's riding gauge!
            sess.set_cost(99)
            dep_hoshi = sess.deploy("char_136_hsguma", 5, 4, direction="right", commit=True)
            dep_myrtle = sess.deploy("char_151_myrtle", 2, 4, direction="right", commit=True)
            dep_amgoat = sess.deploy("char_180_amgoat", 4, 3, direction="right", commit=True)
            print("[34] Ops deployed -> stepping 240 frames...", flush=True)

            # 2) Step 240 frames (~8.0s) so Zinogre, MH beasts & Rogue 6 pack surge deep into the canyon!
            sess.step(frames=240, mode="realtime", include_trace=False)
            print("[34] Step 240 done -> trying Wirebug card...", flush=True)

            # 3) Live-deploy Wirebug Hunter Art (`trap_276_pycstp` Binding Ironsilk onto Eyja at (4,3),
            #    or `trap_275_pycfly` onto Hoshiguma at (5,4)) if buildable!
            sess.set_cost(99)
            wirebug_dep: dict[str, Any] = {"ok": False}
            for wkey, pref in [("trap_276_pycstp", (4, 3)), ("trap_275_pycfly", (5, 4))]:
                try:
                    bt = sess.buildable_tiles(wkey).get("tiles") or []
                    bset = {(int(t["row"]), int(t["col"])) for t in bt}
                    target = pref if pref in bset else (sorted(bset)[0] if bset else None)
                    if target is not None:
                        rw = sess.deploy(wkey, target[0], target[1], direction="right", commit=True)
                        wirebug_dep = {"ok": bool(rw.get("ok", True)), "card": wkey, "pos": list(target), "buildable": len(bset)}
                        break
                except Exception as exc:
                    wirebug_dep = {"ok": False, "card": wkey, "error": str(exc)}
            print(f"[34] Wirebug result: {wirebug_dep} -> stepping 45 frames...", flush=True)

            step_res = sess.step(frames=45, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            if not _png_is_valid(LIVE_PNG):
                raise RuntimeError(f"Invalid PNG: {LIVE_PNG}")
            print("[34] LIVE_PNG captured -> running LIVE Lua...", flush=True)

            telem_live = _parse_telem(str(sess.lua_eval(LUA_DRAGON_STORM_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()
            enemy_ids = sorted({str(e.get("id") or "") for e in (st_live.get("enemies") or [])})

            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            meta = {
                "benchmark_id": "mech_34_dragon_storm",
                "title": "基准 ㉞ · 怪物猎人雷狼龙御龙与翔虫 × 黑流树海荒原风暴与祭台双机制混搭 (act50side × ro6)",
                "subtitle": "西翼 act50side 雷狼龙御龙环境/盘踞岩峰与翔虫猎技卡 + 东翼 ro6 荒原风暴/祭台/探险者与危朽碑石双环境实机混搭",
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act50side_05",
                "mechanics_themes": ["act50side_05", "rogue6_b-6"],
                "images": {
                    "pre": "images/mech_34_dragon_storm_pre.png",
                    "live": "images/mech_34_dragon_storm_live.png",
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
                        "char_136_hsguma": {"pos": [5, 4], "ok": bool(dep_hoshi.get("ok", True))},
                        "char_151_myrtle": {"pos": [2, 4], "ok": bool(dep_myrtle.get("ok", True))},
                        "char_180_amgoat": {"pos": [4, 3], "ok": bool(dep_amgoat.get("ok", True))},
                        "wirebug_art": wirebug_dep,
                    },
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "snippet": (
                    'builder = CustomMapBuilder.from_theme_pack("act50side_05", mode="standalone", map_size=(12, 8)).mount_theme_pack("rogue6_b-6")\n'
                    'builder.apply_theme_mechanics("act50side_05", level).enable_functional_tile_fallbacks(level)\n'
                    'level.add_env_system("env_047_rogue6_storm", blackboard=[{"key": "direction", "value": 3.0}])\n'
                    'level.add_trap("trap_277_pycblk", 4, 4, skill_index=-1).add_token_card("trap_275_pycfly", initial_cnt=2).add_token_card("trap_276_pycstp", initial_cnt=2)\n'
                    'level.add_trap("trap_343_shmetr", 3, 7).add_trap("trap_344_shadvr", 4, 6).add_trap("trap_325_shfort", 6, 7)'
                ),
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(
                f"DONE [34 Dragon x Storm] ({meta['elapsed_seconds']}s): "
                f"act50_env={telem_live.get('act50_env')} rideable={telem_live.get('rideable')} "
                f"storm_env={telem_live.get('storm_env')} storm_dir={telem_live.get('storm_dir')} "
                f"pycblk={telem_pre.get('pycblk')} shmetr={telem_pre.get('shmetr')} shadvr={telem_pre.get('shadvr')} shfort={telem_pre.get('shfort')} "
                f"zog={telem_live.get('zog')} mh={telem_live.get('mh')} ro6={telem_live.get('ro6')} wirebug_dep={wirebug_dep.get('ok')} "
                f"mae={mae_pre_live} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        _cleanup_slot(safe_slot, slot_tmp_dir, keep_warm)
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #34: act50side Monster Hunter Wyvern Riding x ro6 Storm & Altar")
    parser.add_argument("--slot", default="sw_b1", help="Warm worker slot name")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm slot alive after run")
    parser.add_argument("--dry-run", action="store_true", help="Build & validate bundle only")
    args = parser.parse_args(argv)
    run_benchmark(slot=args.slot, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
