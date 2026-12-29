#!/usr/bin/env python3
"""Benchmark #19 — Zero-Donor Dual-Mechanic Mix: `act27side` Volcanic Steam Vents × `act14side`/`act30side` 4-Corner Ice Chicane & Blizzard Heaters.

Demonstrates a dramatic Fire-and-Ice dual-mechanic arena on a 100% zero-donor 12x8 glacial resort
fortress (`act14side` glacial visuals + mounted `act27side` & `act30side` resort/winter props):
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`, zero donor backdrop)
  - **Wing A (`act27side` 火山旅梦蒸汽喷泉)**:
    * Official `env_007_act27side` (`Act27SideBattleManager`) + `act27sisde_enemy_global_buff`
      + `map_tags=["water", "27sideday"]` via `apply_theme_mechanics("act27side", level)`
    * Verbatim `tile_act27side` (native `mapeff_pool_outline_01` hot-spring floor) + twin
      `trap_122_stmpq` volcanic steam fountains + deployable `trap_123_stmbot` soda bottle crates!
  - **Wing B (`act14side` / `act30side` 冰面转角滑行与暴风雪供暖)**:
    * Complete continuous 4-corner 90° ice chicane showcasing `tile_icestr` AND ALL FOUR
      coordinate-grounded 3D corner ice ramps: `tile_icetur_lt`, `tile_icetur_rb`,
      `tile_icetur_lb`, `tile_icetur_rt` (`act14side_06`)!
    * Official `trap_050_blizzard` activated via wave `ACTIVATE_PREDEFINED` + `TRIGGER_PREDEFINED`
      (`:Left` -> `:Right` live wind flip!)
    * Official `trap_137_winfire` emergency heaters (`talent@init_mode=1.0` lit golden-orange
      3x3 heat zone in the heart of the ice chicane + `0.0` unlit stove on south flank) +
      `trap_138_winstone` heater blower cards in player hand!
  - Live 30Hz combat unleashes howling blizzard winds across the 4-corner ice chicane while
    deploying `trap_123_stmbot` in the West volcanic steam deck against mixed `act27side` sheep
    and `act14side`/`act30side` Kjerag winter warriors!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_19_steam_blizzard.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_19_steam_blizzard.py --slot sw_b1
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
PRE_PNG = IMAGES_DIR / "mech_19_steam_blizzard_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_19_steam_blizzard_live.png"
META_PATH = V2_ROOT / "mech_19_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_19_steam_blizzard"

LUA_STEAM_BLIZZARD_TELEMETRY = r"""
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Map) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Tile) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Entity) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Unit) end)

local m = CS.Torappu.Battle.Map.instance
local steam_tiles, icestr, icelt, icerb, icelb, icert = 0, 0, 0, 0, 0, 0
if m ~= nil then
    for r = 0, m.height - 1 do
        for c = 0, m.width - 1 do
            local t = m:GetTile(CS.Torappu.GridPosition(r, c))
            if t ~= nil then
                local tk = t.tileKey
                if tk == "tile_act27side" then steam_tiles = steam_tiles + 1
                elseif tk == "tile_icestr" then icestr = icestr + 1
                elseif tk == "tile_icetur_lt" then icelt = icelt + 1
                elseif tk == "tile_icetur_rb" then icerb = icerb + 1
                elseif tk == "tile_icetur_lb" then icelb = icelb + 1
                elseif tk == "tile_icetur_rt" then icert = icert + 1
                end
            end
        end
    end
end

local stmpq_cnt, stmbot_cnt, blizzard_cnt, winfire_cnt = 0, 0, 0, 0
local ops_cnt, enemies_cnt = 0, 0
local units = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Unit))
for i = 0, units.Length - 1 do
    local u = units[i]
    if u ~= nil and u.gameObject.activeInHierarchy then
        local cls = u:GetType().Name
        local tid = ""
        pcall(function() tid = tostring(u.data.templateKey or "") end)
        if tid == "" then pcall(function() tid = tostring(u.data.id or "") end) end
        if string.find(tid, "trap_122_stmpq", 1, true) then stmpq_cnt = stmpq_cnt + 1
        elseif string.find(tid, "trap_123_stmbot", 1, true) then stmbot_cnt = stmbot_cnt + 1
        elseif string.find(tid, "trap_050_blizzard", 1, true) then blizzard_cnt = blizzard_cnt + 1
        elseif string.find(tid, "trap_137_winfire", 1, true) then winfire_cnt = winfire_cnt + 1
        end
        if cls == "Character" then ops_cnt = ops_cnt + 1
        elseif cls == "Enemy" then enemies_cnt = enemies_cnt + 1 end
    end
end

local env27 = 0
local trs = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.UnityEngine.Transform))
for i = 0, trs.Length - 1 do
    local nm = string.lower(trs[i].name)
    if string.find(nm, "act27side", 1, true) then
        env27 = env27 + 1
    end
end

return string.format(
    "SB_TELEM|steam=%d|icestr=%d|lt=%d|rb=%d|lb=%d|rt=%d|stmpq=%d|stmbot=%d|bliz=%d|winfire=%d|ops=%d|enemies=%d|env27=%d",
    steam_tiles, icestr, icelt, icerb, icelb, icert,
    stmpq_cnt, stmbot_cnt, blizzard_cnt, winfire_cnt, ops_cnt, enemies_cnt, env27
)
"""


def _parse_telem(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" in part:
            k, v = part.split("=", 1)
            res[k] = int(v)
    return res


def build_steam_blizzard_level() -> CustomLevelBuilder:
    """Build a structured 12x8 Fire-and-Ice arena: West `act27side` steam deck × East 4-corner ice & blizzard."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_19_steam_blizzard",
        bgm_event="bat_act14side_01",
        initial_cost=80,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=402714,
    )

    # 1. Outer glacial perimeter (row 0, row 7, col 0, col 11)
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")

    # 2. Inner raised snow cliffs framing the lanes (rows 1..6, cols 1..10)
    level.fill_rect(1, 1, 6, 10, "tile_wall")

    # --- WING A (Cols 1..3): `act27side` Volcanic Hot-Spring Steam Deck ---
    level.fill_rect(5, 1, 5, 3, "tile_road")
    level.fill_rect(2, 1, 2, 3, "tile_road")
    # Native `tile_act27side` hot-spring deck tiles across West combat junctions
    for r, c in [(5, 2), (5, 3), (4, 3), (3, 3), (2, 2), (2, 3)]:
        level.set_functional_tile(r, c, "tile_act27side")

    # Twin `trap_122_stmpq` volcanic steam fountains on forbidden vents flanking the West steam deck!
    level.set_tile(6, 3, "tile_forbidden")
    level.set_tile(1, 3, "tile_forbidden")
    level.add_trap("trap_122_stmpq", 6, 3, direction="DOWN", skill_index=0, alias="trap_122_stmpq#1")
    level.add_trap("trap_122_stmpq", 1, 3, direction="UP", skill_index=0, alias="trap_122_stmpq#2")
    # Player-deployable `trap_123_stmbot` Volcanic Soda Bottle Crates (5 DP)
    level.add_token_card("trap_123_stmbot", initial_cnt=6, skill_index=0)

    # --- WING B (Cols 4..10): `act14side` 4-Corner 90° Ice Chicane + `act30side` Blizzard & Heaters ---
    # North Route: continuous 4-corner ice S-chicane using ALL FOUR 3D corner ice ramps!
    #   (5,10) Start -> (5,9) road -> (5,8) == -> (5,7) LT -> (4,7) == -> (3,7) RB
    #   -> (3,6) == -> (3,5) LB -> (4,5) == -> (5,5) RT -> (5,4) == -> West steam deck (5,3..1)!
    level.set_tile(5, 9, "tile_road")
    level.set_functional_tile(5, 8, "tile_icestr")
    level.set_functional_tile(5, 7, "tile_icetur_lt")
    level.set_functional_tile(4, 7, "tile_icestr")
    level.set_functional_tile(3, 7, "tile_icetur_rb")
    level.set_functional_tile(3, 6, "tile_icestr")
    level.set_functional_tile(3, 5, "tile_icetur_lb")
    level.set_functional_tile(4, 5, "tile_icestr")
    level.set_functional_tile(5, 5, "tile_icetur_rt")
    level.set_functional_tile(5, 4, "tile_icestr")

    # South Route: straight high-speed glacial ice runway leading into the South steam plaza!
    level.set_tile(2, 9, "tile_road")
    for c in (8, 7, 6, 5, 4):
        level.set_functional_tile(2, c, "tile_icestr")

    # Official `act30side` Emergency Stove Heaters (`trap_137_winfire`):
    #   - (4, 6) center island of the 4-corner ice chicane: PRE-LIT (`init_mode=1.0`) glowing orange 3x3 heat field!
    #   - (1, 7) south flank overlooking ice runway: unlit (`init_mode=0.0`) stove ready to ignite!
    level.set_tile(4, 6, "tile_floor")
    level.set_tile(1, 7, "tile_floor")
    level.add_trap(
        "trap_137_winfire",
        4,
        6,
        direction="UP",
        skill_index=0,
        alias="trap_137_winfire#1",
        extra_bb=[{"key": "talent@init_mode", "value": 1.0, "valueStr": None}],
    )
    level.add_trap(
        "trap_137_winfire",
        1,
        7,
        direction="UP",
        skill_index=0,
        alias="trap_137_winfire#2",
        extra_bb=[{"key": "talent@init_mode", "value": 0.0, "valueStr": None}],
    )
    level.add_token_card("trap_138_winstone", initial_cnt=4, skill_index=0)

    # Official `act14side` Blizzard Controller (`trap_050_blizzard`) at (0, 0), triggered live via wave actions!
    level.add_trap(
        "trap_050_blizzard",
        0,
        0,
        direction="LEFT",
        skill_index=0,
        hidden=True,
        alias="trap_050_blizzard#1",
        extra_bb=[{"key": "duration", "value": 999.0, "valueStr": None}],
    )

    # 3. Gates: East Red Spawns (5,10) & (2,10) -> West Blue Boxes (5,1) & (2,1)
    level.set_tile(5, 10, "tile_start")
    level.set_tile(2, 10, "tile_start")
    level.set_tile(5, 1, "tile_end")
    level.set_tile(2, 1, "tile_end")

    # 4. Auto-routes + blizzard wind activation/flip + mixed `act27side` & `act14side`/`act30side` enemies!
    level.auto_routes()
    # Activate blizzard & trigger Left wind at 1.0s, then reverse wind to Right at 5.5s!
    level.add_wave_action("ACTIVATE_PREDEFINED", key="trap_050_blizzard#1", pre_delay=0.8)
    level.add_wave_action("TRIGGER_PREDEFINED", key="trap_050_blizzard#1:Left", pre_delay=1.0)
    level.add_wave_action("TRIGGER_PREDEFINED", key="trap_050_blizzard#1:Right", pre_delay=5.5)

    # Route 0 (4-Corner Ice Chicane -> West Steam Deck): Volcanic Sheep + Kjerag Ice Warriors!
    level.add_spawn("enemy_1344_ddlamb", count=3, pre_delay=0.8, interval=1.8, route_index=0)
    level.add_spawn("enemy_1187_krghd", count=2, pre_delay=1.8, interval=2.0, route_index=0)
    level.add_spawn("enemy_1350_mgcshp", count=2, pre_delay=3.2, interval=2.4, route_index=0)
    # Route 1 (South Ice Runway -> West Steam Deck): Winter Troopers + Volcanic Sheep!
    level.add_spawn("enemy_1381_winman", count=3, pre_delay=0.8, interval=1.8, route_index=1)
    level.add_spawn("enemy_1346_ynshp", count=2, pre_delay=2.0, interval=2.0, route_index=1)
    level.add_spawn("enemy_1189_krgaxe", count=2, pre_delay=3.4, interval=2.4, route_index=1)
    return level


def build_steam_blizzard_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `act14side` glacial visuals + mounted `act27side` & `act30side` Fire-and-Ice framing."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act14side", mode="standalone", map_size=(w, h))
        .mount_theme_pack("act27side")
        .mount_theme_pack("act30side")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.16, 0.21, 0.28])
        .set_albedo_gain(1.06)
        .apply_theme_mechanics("act27side", level)
        .enable_functional_tile_fallbacks(level)
    )

    # West Wing: `act27side` resort deck trim + warm volcanic steam glow
    builder.place_prop("s_outworld_weilan_b99bf34c8c", 7, 2, theme="act27side", scale=1.0, name="resort_rail_nw")
    builder.place_prop("s_outworld_weilan_b99bf34c8c", 0, 2, theme="act27side", scale=1.0, name="resort_rail_sw")
    builder.place_prop("s_outworld_baijian_80d8ad5ccb", 7, 1, theme="act27side", scale=0.90, name="resort_prop_nw")
    builder.place_prop("s_outworld_baijian_376e2d78ce", 0, 1, theme="act27side", scale=0.90, name="resort_prop_sw")

    # East Wing: `act14side` glacial pines + `act30side` winter barrels & rail baseboards
    builder.place_prop("s_outworld_tree_0d6feef33a", 7, 9, theme="act14side", scale=0.72, name="pine_ne")
    builder.place_prop("s_outworld_tree_0d6feef33a", 0, 9, theme="act14side", scale=0.72, name="pine_se")
    builder.place_prop("s_outworld_barrel_78861e3acf", 7, 6, theme="act30side", scale=0.88, name="winter_barrel_n")
    builder.place_prop("s_outworld_barrel_1f2c472dac", 0, 6, theme="act30side", scale=0.88, name="winter_barrel_s")

    # Fire-and-Ice lighting contrast: Warm Rose/Amber Volcanic Steam (West) + Warm Stove Core (4,6) + Crisp Ice Cyan (East)!
    builder.add_lamp_at_tile(5, 3, color=[1.0, 0.68, 0.54], intensity=1.45, range_=5.2, height=1.9, kind="point", name="volcanic_nw")
    builder.add_lamp_at_tile(2, 3, color=[1.0, 0.68, 0.54], intensity=1.45, range_=5.2, height=1.9, kind="point", name="volcanic_sw")
    builder.add_lamp_at_tile(4, 6, color=[1.0, 0.72, 0.34], intensity=1.65, range_=4.6, height=1.6, kind="point", name="stove_hearth")
    builder.add_lamp_at_tile(4, 9, color=[0.56, 0.86, 1.0], intensity=1.15, range_=5.2, height=2.2, kind="point", name="glacial_e")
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
    level = build_steam_blizzard_level()
    builder = build_steam_blizzard_map(level)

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
        f"[19 Steam x Blizzard] Exported bundle -> {bundle_dir} "
        f"(steam={len(level.find_tiles('tile_act27side'))}, icestr={len(level.find_tiles('tile_icestr'))}, "
        f"corners=4, warnings=0)",
        flush=True,
    )
    if dry_run:
        return {"dry_run": True, "bundle_dir": str(bundle_dir)}

    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["asset_root"] = str(bundle_dir.resolve())
    lvl_doc = json.loads(lvl_path.read_text(encoding="utf-8"))

    safe_slot = str(slot).strip().replace("/", "_") or "sw_b1"
    slot_tmp_dir = TMP_QA_ROOT / safe_slot
    slot_tmp_dir.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    meta: dict[str, Any] = {}
    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_19_steam_blizzard",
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

            # Step 15 frames so volcanic steam vents, 4-corner 3D ice ramps & lit stove heat field settle on PRE
            sess.step(frames=15, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            if not _png_is_valid(PRE_PNG):
                raise RuntimeError(f"Invalid PNG: {PRE_PNG}")
            telem_pre = _parse_telem(str(sess.lua_eval(LUA_STEAM_BLIZZARD_TELEMETRY)))

            # Live 30Hz combat:
            # 1) Deploy operators holding West volcanic steam deck + overlooking center ice chicane!
            sess.set_cost(99)
            dep_hoshi = sess.deploy("char_136_hsguma", 5, 3, direction="right", commit=True)
            dep_myrtle = sess.deploy("char_151_myrtle", 2, 3, direction="right", commit=True)
            dep_amgoat = sess.deploy("char_180_amgoat", 4, 2, direction="right", commit=True)

            # 2) Step 150 frames (~5.0s) so blizzard activates (:Left), steam vents erupt, and enemies
            #    slide around the 4-corner ice chicane & clash on the volcanic steam deck!
            sess.step(frames=150, mode="realtime", include_trace=False)

            # 3) Deploy `trap_123_stmbot` Volcanic Soda Bottle Crate on West steam deck & step 45 frames
            #    (crossing the 5.5s blizzard wind-reversal trigger `:Right`!)
            sess.set_cost(99)
            dep_stmbot: dict[str, Any] = {"ok": False}
            try:
                bt_sb = sess.buildable_tiles("trap_123_stmbot").get("tiles") or []
                bt_set = {(int(t["row"]), int(t["col"])) for t in bt_sb}
                sb_pos = None
                for cand in [(4, 3), (3, 3), (5, 2), (2, 2), (5, 4), (2, 4)]:
                    if cand in bt_set:
                        sb_pos = cand
                        break
                if sb_pos is None and bt_set:
                    sb_pos = sorted(bt_set)[0]
                if sb_pos is not None:
                    r_sb = sess.deploy("trap_123_stmbot", sb_pos[0], sb_pos[1], direction="right", commit=True)
                    dep_stmbot = {"pos": list(sb_pos), "ok": bool(r_sb.get("ok", True)), "buildable_cnt": len(bt_set)}
                else:
                    dep_stmbot = {"ok": False, "error": "no_buildable_tile", "buildable_cnt": 0}
            except Exception as exc:
                dep_stmbot = {"ok": False, "error": str(exc)}

            step_res = sess.step(frames=45, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            if not _png_is_valid(LIVE_PNG):
                raise RuntimeError(f"Invalid PNG: {LIVE_PNG}")

            telem_live = _parse_telem(str(sess.lua_eval(LUA_STEAM_BLIZZARD_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()

            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            meta = {
                "benchmark_id": "mech_19_steam_blizzard",
                "title": "基准 ⑲ · 火山蒸汽喷泉 × 四向冰面转角滑行与暴风雪供暖双机制混搭 (act27side × act14side/act30side)",
                "subtitle": "西翼 act27side 火山蒸汽喷泉/汽水箱 + 东翼 act14side 四向3D转角冰面回廊 + 暴风雪风向翻转 + act30side 暖炉热区实机混搭",
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act14side",
                "mechanics_themes": ["act27side", "act14side", "act30side"],
                "images": {
                    "pre": "images/mech_19_steam_blizzard_pre.png",
                    "live": "images/mech_19_steam_blizzard_live.png",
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
                    "deployments": {
                        "char_136_hsguma": {"pos": [5, 3], "tile": "tile_act27side", "ok": bool(dep_hoshi.get("ok", True))},
                        "char_151_myrtle": {"pos": [2, 3], "tile": "tile_act27side", "ok": bool(dep_myrtle.get("ok", True))},
                        "char_180_amgoat": {"pos": [4, 2], "tile": "tile_wall", "ok": bool(dep_amgoat.get("ok", True))},
                        "trap_123_stmbot": dep_stmbot,
                    },
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "snippet": (
                    'builder = CustomMapBuilder.from_theme_pack("act14side", mode="standalone", map_size=(12, 8)).mount_theme_pack("act27side").mount_theme_pack("act30side")\n'
                    'builder.apply_theme_mechanics("act27side", level).enable_functional_tile_fallbacks(level)\n'
                    'level.set_functional_tile(5, 3, "tile_act27side").add_trap("trap_122_stmpq", 6, 3, direction="DOWN").add_token_card("trap_123_stmbot", initial_cnt=6)\n'
                    'level.set_functional_tile(5, 7, "tile_icetur_lt").set_functional_tile(3, 7, "tile_icetur_rb").set_functional_tile(3, 5, "tile_icetur_lb").set_functional_tile(5, 5, "tile_icetur_rt")\n'
                    'level.add_trap("trap_137_winfire", 4, 6, extra_bb={"talent@init_mode": 1.0}).add_trap("trap_050_blizzard", 0, 0, hidden=True, alias="trap_050_blizzard#1")'
                ),
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(
                f"DONE [19 Steam x Blizzard] ({meta['elapsed_seconds']}s): "
                f"steam={telem_pre.get('steam')} ice={telem_pre.get('icestr')}+(lt={telem_pre.get('lt')},rb={telem_pre.get('rb')},lb={telem_pre.get('lb')},rt={telem_pre.get('rt')}) "
                f"stmpq={telem_live.get('stmpq')} stmbot={telem_live.get('stmbot')} bliz={telem_live.get('bliz')} winfire={telem_live.get('winfire')} "
                f"env27={telem_live.get('env27')} kills={meta['dual_telemetry']['kill_count']} mae={mae_pre_live} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        _cleanup_slot(safe_slot, slot_tmp_dir, keep_warm)
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #19: act27side Steam Vents x act14side/30side Ice & Blizzard")
    parser.add_argument("--slot", default="sw_b1", help="Warm worker slot name")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm slot alive after run")
    parser.add_argument("--dry-run", action="store_true", help="Build & validate bundle only")
    args = parser.parse_args(argv)
    run_benchmark(slot=args.slot, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
