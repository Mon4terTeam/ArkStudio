#!/usr/bin/env python3
"""Benchmark #23 — Zero-Donor Dual-Mechanic Mix: `act44side` Fortune Arcade & "斩" Execution × `act19side` Rhine Lab Powered Exo-Suits.

Demonstrates a high-energy cyberpunk arcade × Rhine Lab hangar dual-mechanic arena on a 100%
zero-donor 12x8 neon urban plaza (`act44side_07` street arcade + mounted `act19side` Rhine Lab bay):
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`, zero donor backdrop)
  - **Wing A (`act44side` 墟 · 幸运宝座与“斩”天命)**:
    * Official `env_act44side_level_ctrl` (`init_score=170`, `total_score=200`, `duration=35` +
      native `act44side_battle_ui_plugin.prefab` fortune gauge HUD!)
    * Glowing orange-bordered `tile_bnspck_road` fortune tiles + twin blue-gold `trap_252_pckstp`
      launchers + twin iconic `"PUNCH OCH!!"` `trap_253_boxnma` jackpot slot machines!
    * Official deployable **`trap_255_pckzhn` ("斩")** card in player hand!
  - **Wing B (`act19side` 绿野幻梦动力装甲)**:
    * 4 gleaming white-and-gold Rhine Lab Powered Exo-Suits parked in the East Hangar Bay:
      `2× trap_075_bgarmn` (Heavy Armored Exo-Suit -> boards into `enemy_1255_lybgpa`) +
      `2× trap_077_rmtarmn` (Ranged Cannon Exo-Suit -> boards into `enemy_1256_lyacpa`)!
    * Incoming Rhine Lab pilots (`enemy_1249_lysdb`, `enemy_1250_lyengs`, `enemy_1253_lysytc`)
      literally march into the bay and **BOARD the empty exo-suits live at 30Hz**!
  - Live 30Hz combat triggers Fortune Surge + `"斩"` execution on Wing A while Rhine pilots board
    and deploy active battle mechs on Wing B!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_23_fortune_armor.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_23_fortune_armor.py --slot sw_b1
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
PRE_PNG = IMAGES_DIR / "mech_23_fortune_armor_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_23_fortune_armor_live.png"
META_PATH = V2_ROOT / "mech_23_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_23_fortune_armor"

LUA_FORTUNE_ARMOR_TELEMETRY = r"""
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Map) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Tile) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Entity) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Unit) end)

local m = CS.Torappu.Battle.Map.instance
local bns_tiles = 0
if m ~= nil then
    for r = 0, m.height - 1 do
        for c = 0, m.width - 1 do
            local t = m:GetTile(CS.Torappu.GridPosition(r, c))
            if t ~= nil and t.tileKey == "tile_bnspck_road" then
                bns_tiles = bns_tiles + 1
            end
        end
    end
end

local pckstp, boxnma, pckzhn = 0, 0, 0
local bgarmn, rmtarmn = 0, 0
local mech_enemies, ops_cnt, enemies_cnt = 0, 0, 0
local units = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Unit))
for i = 0, units.Length - 1 do
    local u = units[i]
    if u ~= nil and u.gameObject.activeInHierarchy then
        local cls = u:GetType().Name
        local tid = ""
        pcall(function() tid = tostring(u.data.templateKey or "") end)
        if tid == "" then pcall(function() tid = tostring(u.data.id or "") end) end
        if string.find(tid, "trap_252_pckstp", 1, true) then pckstp = pckstp + 1
        elseif string.find(tid, "trap_253_boxnma", 1, true) then boxnma = boxnma + 1
        elseif string.find(tid, "trap_255_pckzhn", 1, true) then pckzhn = pckzhn + 1
        elseif string.find(tid, "trap_075_bgarmn", 1, true) then bgarmn = bgarmn + 1
        elseif string.find(tid, "trap_077_rmtarmn", 1, true) then rmtarmn = rmtarmn + 1
        elseif string.find(tid, "lybgpa", 1, true) or string.find(tid, "lyacpa", 1, true) then
            mech_enemies = mech_enemies + 1
        end
        if cls == "Character" then ops_cnt = ops_cnt + 1
        elseif cls == "Enemy" then enemies_cnt = enemies_cnt + 1 end
    end
end

local env44 = 0
local trs = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.UnityEngine.Transform))
for i = 0, trs.Length - 1 do
    local nm = string.lower(trs[i].name)
    if string.find(nm, "act44side", 1, true) then
        env44 = env44 + 1
    end
end

return string.format(
    "FA_TELEM|bns=%d|pckstp=%d|boxnma=%d|pckzhn=%d|bgarmn=%d|rmtarmn=%d|mechs=%d|ops=%d|enemies=%d|env44=%d",
    bns_tiles, pckstp, boxnma, pckzhn, bgarmn, rmtarmn, mech_enemies, ops_cnt, enemies_cnt, env44
)
"""


def _parse_telem(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" in part:
            k, v = part.split("=", 1)
            res[k] = int(v)
    return res


def build_fortune_armor_level() -> CustomLevelBuilder:
    """Build a structured 12x8 arena: West `act44side` Fortune Arcade × East `act19side` Exo-Suit Hangar."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_23_fortune_armor",
        bgm_event="bat_act44side_01",
        initial_cost=80,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=404419,
    )

    # 1. Outer urban arcade perimeter (row 0, row 7, col 0, col 11)
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")

    # 2. Inner raised platforms & combat deck (rows 1..6, cols 1..10)
    level.fill_rect(1, 1, 6, 10, "tile_wall")
    level.fill_rect(5, 1, 5, 10, "tile_road")
    level.fill_rect(2, 1, 2, 10, "tile_road")
    # Central arena courtyard linking Fortune Arcade (cols 3..5) and Exo-Suit Bay (cols 6..8)
    level.fill_rect(3, 3, 4, 8, "tile_road")

    # --- WING A (Cols 2..5): `act44side` Fortune Arcade, Jackpot Machines & "斩" ---
    # Glowing amber-orange `tile_bnspck_road` fortune tiles
    for r, c in [(5, 3), (5, 4), (4, 3), (3, 3), (2, 3), (2, 4)]:
        level.set_functional_tile(r, c, "tile_bnspck_road")

    # Twin blue-gold Fortune Launchers (`trap_252_pckstp`) on North/South arcade perches
    level.set_tile(6, 3, "tile_floor")
    level.set_tile(1, 3, "tile_floor")
    level.add_trap(
        "trap_252_pckstp",
        6,
        3,
        direction="DOWN",
        skill_index=0,
        alias="trap_252_pckstp#1",
        extra_bb=[
            {"key": "attack@branch_id", "value": 0.0, "valueStr": "ymgpck_list"},
            {"key": "attack@action_index", "value": 0.0, "valueStr": None},
            {"key": "attack@force", "value": 6.0, "valueStr": None},
        ],
    )
    level.add_trap(
        "trap_252_pckstp",
        1,
        3,
        direction="UP",
        skill_index=0,
        alias="trap_252_pckstp#2",
        extra_bb=[
            {"key": "attack@branch_id", "value": 0.0, "valueStr": "ymgpck_list"},
            {"key": "attack@action_index", "value": 1.0, "valueStr": None},
            {"key": "attack@force", "value": 6.0, "valueStr": None},
        ],
    )

    # Twin iconic "PUNCH OCH!!" Fortune Slot Machines (`trap_253_boxnma`) in West Arcade courtyard
    level.set_tile(4, 4, "tile_floor")
    level.set_tile(3, 4, "tile_floor")
    for idx, (br, bc) in enumerate([(4, 4), (3, 4)]):
        level.add_trap(
            "trap_253_boxnma",
            br,
            bc,
            direction="UP",
            skill_index=0,
            alias=f"trap_253_boxnma#{idx + 1}",
            extra_bb=[
                {"key": "action_index", "value": float(idx), "valueStr": None},
                {"key": "born_duration", "value": 150.0, "valueStr": None},
                {"key": "branch_id", "value": 0.0, "valueStr": "boxnma_route"},
                {"key": "enemy_key", "value": 0.0, "valueStr": "enemy_10119_ymgbxm"},
                {"key": "talent@force", "value": 6.0, "valueStr": None},
                {"key": "talent@hp_ratio", "value": 0.1, "valueStr": None},
                {"key": "talent@left", "value": 1.0, "valueStr": None},
                {"key": "talent@right", "value": 1.0, "valueStr": None},
                {"key": "talent@up", "value": 1.0, "valueStr": None},
                {"key": "talent@down", "value": 1.0, "valueStr": None},
            ],
        )

    # Official `act44side` "斩" (`trap_255_pckzhn`) token card in hand!
    level.add_token_card("trap_255_pckzhn", initial_cnt=2, skill_index=0)

    # Branches for `trap_252_pckstp` & `trap_253_boxnma`
    level.add_branch(
        "ymgpck_list",
        [
            {
                "preDelay": 0.0,
                "actions": [
                    {"actionType": 0, "key": "enemy_10111_ymgpck", "count": 1, "preDelay": 0.0, "interval": 1.0, "routeIndex": 0},
                    {"actionType": 0, "key": "enemy_10111_ymgpck", "count": 1, "preDelay": 0.0, "interval": 1.0, "routeIndex": 1},
                ],
            }
        ],
    )
    level.add_branch(
        "boxnma_route",
        [
            {
                "preDelay": 0.0,
                "actions": [
                    {"actionType": 0, "key": "enemy_10119_ymgbxm", "count": 1, "preDelay": 0.0, "interval": 1.0, "routeIndex": 0},
                    {"actionType": 0, "key": "enemy_10119_ymgbxm", "count": 1, "preDelay": 0.0, "interval": 1.0, "routeIndex": 1},
                ],
            }
        ],
    )

    # --- WING B (Cols 6..9): `act19side` Rhine Lab Powered Exo-Suit Hangar ---
    # 4 gleaming white-gold Powered Exo-Suits parked in 2x2 formation (matching DV-8 `dv8_vanilla.png`!)
    #   (4, 6) & (3, 6): Heavy Armored Exo-Suits (`trap_075_bgarmn` -> boarded `enemy_1255_lybgpa`)
    #   (4, 7) & (3, 7): Ranged Cannon Exo-Suits (`trap_077_rmtarmn` -> boarded `enemy_1256_lyacpa`)
    for r, c in [(4, 6), (3, 6), (4, 7), (3, 7)]:
        level.set_tile(r, c, "tile_floor")
    level.add_trap(
        "trap_075_bgarmn",
        4,
        6,
        direction="LEFT",
        skill_index=0,
        alias="trap_075_bgarmn#1",
        extra_bb=[
            {"key": "branch_id", "value": 0.0, "valueStr": "line_01"},
            {"key": "action_index", "value": 0.0, "valueStr": None},
        ],
    )
    level.add_trap(
        "trap_075_bgarmn",
        3,
        6,
        direction="LEFT",
        skill_index=0,
        alias="trap_075_bgarmn#2",
        extra_bb=[
            {"key": "branch_id", "value": 0.0, "valueStr": "line_02"},
            {"key": "action_index", "value": 0.0, "valueStr": None},
        ],
    )
    level.add_trap(
        "trap_077_rmtarmn",
        4,
        7,
        direction="LEFT",
        skill_index=0,
        alias="trap_077_rmtarmn#1",
        extra_bb=[
            {"key": "branch_id", "value": 0.0, "valueStr": "line_03"},
            {"key": "action_index", "value": 0.0, "valueStr": None},
        ],
    )
    level.add_trap(
        "trap_077_rmtarmn",
        3,
        7,
        direction="LEFT",
        skill_index=0,
        alias="trap_077_rmtarmn#2",
        extra_bb=[
            {"key": "branch_id", "value": 0.0, "valueStr": "line_04"},
            {"key": "action_index", "value": 0.0, "valueStr": None},
        ],
    )
    for bname, ekey, ridx in [
        ("line_01", "enemy_1255_lybgpa", 0),
        ("line_02", "enemy_1255_lybgpa", 1),
        ("line_03", "enemy_1256_lyacpa", 0),
        ("line_04", "enemy_1256_lyacpa", 1),
    ]:
        level.add_branch(
            bname,
            [
                {
                    "preDelay": 0.0,
                    "actions": [
                        {"actionType": 0, "key": ekey, "count": 1, "preDelay": 0.0, "interval": 1.0, "routeIndex": ridx}
                    ],
                }
            ],
        )

    # 3. Gates: East Red Spawns (5,10) & (2,10) -> West Blue Boxes (5,1) & (2,1)
    level.set_tile(5, 10, "tile_start")
    level.set_tile(2, 10, "tile_start")
    level.set_tile(5, 1, "tile_end")
    level.set_tile(2, 1, "tile_end")

    # 4. Auto-routes + mixed `act44side` arcade fighters & `act19side` Rhine Lab exo-suit pilots!
    level.auto_routes()
    for extra_ref in ("enemy_10111_ymgpck", "enemy_10119_ymgbxm", "enemy_1255_lybgpa", "enemy_1256_lyacpa"):
        level.add_enemy_ref(extra_ref)
    # Route 0 (North): Rhine pilots (`lyengs`, `lysdb`) who board exo-suits + `act44side` thugs!
    level.add_spawn("enemy_1250_lyengs", count=3, pre_delay=0.8, interval=1.8, route_index=0)
    level.add_spawn("enemy_10112_ymgds", count=2, pre_delay=1.6, interval=2.0, route_index=0)
    level.add_spawn("enemy_1253_lysytc", count=2, pre_delay=3.2, interval=2.4, route_index=0)
    # Route 1 (South): Rhine pilots (`lyengs`, `lysdb`) + `act44side` arcade brawlers!
    level.add_spawn("enemy_1250_lyengs", count=3, pre_delay=0.8, interval=1.8, route_index=1)
    level.add_spawn("enemy_10114_ymgsld", count=2, pre_delay=1.8, interval=2.0, route_index=1)
    level.add_spawn("enemy_1249_lysdb", count=2, pre_delay=3.2, interval=2.2, route_index=1)
    return level


def build_fortune_armor_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `act44side_07` neon street arcade + mounted `act19side` Rhine Lab hangar props."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act44side_07", mode="standalone", map_size=(w, h))
        .mount_theme_pack("act19side")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.14, 0.15, 0.19])
        .set_albedo_gain(1.08)
        .apply_theme_mechanics("act44side_07", level)
        .enable_functional_tile_fallbacks(level)
    )
    # Set `init_score=170` inside `env_act44side_level_ctrl` so Fortune Surge triggers rapidly in LIVE!
    level.add_env_system(
        "env_act44side_level_ctrl",
        blackboard={"init_score": 170.0, "total_score": 200.0},
    )

    # West Wing (`act44side_07` arcade railings, roadblocks & neon signs)
    builder.place_prop("s_outworld_langan_145892af9f", 7, 2, theme="act44side_07", scale=1.0, name="arcade_rail_nw")
    builder.place_prop("s_outworld_guanggaopai_d6f1237b2b", 7, 4, theme="act44side_07", scale=1.0, name="arcade_sign_n")
    builder.place_prop("s_outworld_luzhang_baf058cb1c", 0, 2, theme="act44side_07", scale=0.92, name="arcade_cone_sw")
    builder.place_prop("s_outworld_langan_145892af9f", 0, 4, theme="act44side_07", scale=1.0, name="arcade_rail_sw")

    # East Wing (`act19side` Rhine Lab industrial bay consoles & crates)
    builder.place_prop("s_outworld_items_83838c0891", 7, 7, theme="act19side", scale=0.90, name="rhine_console_n")
    builder.place_prop("s_outworld_items_b1c56c1b84", 7, 9, theme="act19side", scale=0.90, name="rhine_crate_ne")
    builder.place_prop("s_outworld_items_6dcfbb8be7", 0, 7, theme="act19side", scale=0.90, name="rhine_crate_s")
    builder.place_prop("s_outworld_items_fbc31aa4f9", 0, 9, theme="act19side", scale=0.90, name="rhine_console_se")

    # Neon Amber-Gold Arcade Glow (West) vs Clean White-Blue Rhine Hangar Bay (East)!
    builder.add_lamp_at_tile(4, 3, color=[1.0, 0.78, 0.40], intensity=1.45, range_=5.2, height=2.0, kind="point", name="arcade_gold")
    builder.add_lamp_at_tile(3, 3, color=[1.0, 0.72, 0.36], intensity=1.25, range_=4.8, height=2.0, kind="point", name="arcade_warm")
    builder.add_lamp_at_tile(4, 7, color=[0.80, 0.92, 1.0], intensity=1.35, range_=5.4, height=2.2, kind="point", name="hangar_bay_n")
    builder.add_lamp_at_tile(3, 7, color=[0.80, 0.92, 1.0], intensity=1.35, range_=5.4, height=2.2, kind="point", name="hangar_bay_s")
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
    level = build_fortune_armor_level()
    builder = build_fortune_armor_map(level)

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
        f"[23 Fortune x Exo-Armor] Exported bundle -> {bundle_dir} "
        f"(bns_tiles={len(level.find_tiles('tile_bnspck_road'))}, warnings=0)",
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
            stage="custom_mech_23_fortune_armor",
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

            # Step 15 frames so Fortune Arcade HUD, slot machines, launchers & 4 exo-suits settle cleanly on PRE
            sess.step(frames=15, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            if not _png_is_valid(PRE_PNG):
                raise RuntimeError(f"Invalid PNG: {PRE_PNG}")
            telem_pre = _parse_telem(str(sess.lua_eval(LUA_FORTUNE_ARMOR_TELEMETRY)))

            # Live 30Hz combat:
            # 1) Deploy operators onto `tile_bnspck_road` (earning Fortune points!) + West highland perch
            sess.set_cost(99)
            dep_hoshi = sess.deploy("char_136_hsguma", 5, 3, direction="right", commit=True)
            dep_myrtle = sess.deploy("char_151_myrtle", 2, 3, direction="right", commit=True)
            dep_amgoat = sess.deploy("char_180_amgoat", 6, 2, direction="right", commit=True)

            # 2) Step 265 frames (~8.8s) so Rhine Lab pilots march all the way into the Exo-Suit Bay
            #    (cols 6..7) and BOARD the parked exo-suits into live battle mechs (`lybgpa`/`lyacpa`)!
            sess.step(frames=265, mode="realtime", include_trace=False)

            # 3) Deploy `trap_255_pckzhn` ("斩") right onto the advancing combat lane!
            sess.set_cost(99)
            dep_zhn: dict[str, Any] = {"ok": False}
            try:
                bt_z = sess.buildable_tiles("trap_255_pckzhn").get("tiles") or []
                bt_set = {(int(t["row"]), int(t["col"])) for t in bt_z}
                z_pos = None
                for cand in [(5, 5), (5, 4), (4, 5), (2, 5), (2, 4), (3, 5)]:
                    if cand in bt_set:
                        z_pos = cand
                        break
                if z_pos is None and bt_set:
                    z_pos = sorted(bt_set)[0]
                if z_pos is not None:
                    r_z = sess.deploy("trap_255_pckzhn", z_pos[0], z_pos[1], direction="right", commit=True)
                    dep_zhn = {"pos": list(z_pos), "ok": bool(r_z.get("ok", True)), "buildable_cnt": len(bt_set)}
                else:
                    dep_zhn = {"ok": False, "error": "no_buildable_tile", "buildable_cnt": 0}
            except Exception as exc:
                dep_zhn = {"ok": False, "error": str(exc)}

            # Step 24 frames (~0.8s) to capture "斩" execution slash + newly boarded Rhine battle mechs!
            step_res = sess.step(frames=24, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            if not _png_is_valid(LIVE_PNG):
                raise RuntimeError(f"Invalid PNG: {LIVE_PNG}")

            telem_live = _parse_telem(str(sess.lua_eval(LUA_FORTUNE_ARMOR_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()

            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            meta = {
                "benchmark_id": "mech_23_fortune_armor",
                "title": "基准 ㉓ · 墟幸运宝座“斩”天命 × 绿野幻梦动力装甲登机双机制混搭 (act44side × act19side)",
                "subtitle": "西翼 act44side 幸运地格/推杆/老虎机/“斩”天命爆发 + 东翼 act19side 莱茵动力装甲机库实机登机混搭",
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act44side_07",
                "mechanics_themes": ["act44side_07", "act19side"],
                "images": {
                    "pre": "images/mech_23_fortune_armor_pre.png",
                    "live": "images/mech_23_fortune_armor_live.png",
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
                        "char_136_hsguma": {"pos": [5, 3], "tile": "tile_bnspck_road", "ok": bool(dep_hoshi.get("ok", True))},
                        "char_151_myrtle": {"pos": [2, 3], "tile": "tile_bnspck_road", "ok": bool(dep_myrtle.get("ok", True))},
                        "char_180_amgoat": {"pos": [6, 2], "tile": "tile_wall", "ok": bool(dep_amgoat.get("ok", True))},
                        "trap_255_pckzhn": dep_zhn,
                    },
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "snippet": (
                    'builder = CustomMapBuilder.from_theme_pack("act44side_07", mode="standalone", map_size=(12, 8)).mount_theme_pack("act19side")\n'
                    'builder.apply_theme_mechanics("act44side_07", level).enable_functional_tile_fallbacks(level)\n'
                    'level.set_functional_tile(5, 3, "tile_bnspck_road").add_trap("trap_253_boxnma", 4, 4).add_token_card("trap_255_pckzhn", initial_cnt=2)\n'
                    'level.add_trap("trap_075_bgarmn", 4, 6, direction="LEFT").add_trap("trap_077_rmtarmn", 4, 7, direction="LEFT")'
                ),
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(
                f"DONE [23 Fortune x Exo-Armor] ({meta['elapsed_seconds']}s): "
                f"bns={telem_pre.get('bns')} pckstp={telem_pre.get('pckstp')} boxnma={telem_pre.get('boxnma')} "
                f"suits_pre={telem_pre.get('bgarmn')}+{telem_pre.get('rmtarmn')} -> suits_live={telem_live.get('bgarmn')}+{telem_live.get('rmtarmn')} "
                f"mechs={telem_live.get('mechs')} zhn={dep_zhn.get('ok')} env44={telem_live.get('env44')} "
                f"kills={meta['dual_telemetry']['kill_count']} mae={mae_pre_live} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        _cleanup_slot(safe_slot, slot_tmp_dir, keep_warm)
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #23: act44side Fortune Arcade x act19side Powered Exo-Suits")
    parser.add_argument("--slot", default="sw_b1", help="Warm worker slot name")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm slot alive after run")
    parser.add_argument("--dry-run", action="store_true", help="Build & validate bundle only")
    args = parser.parse_args(argv)
    run_benchmark(slot=args.slot, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
