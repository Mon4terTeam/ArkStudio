#!/usr/bin/env python3
"""Benchmark #35 — Zero-Donor Quad-Mechanic Mix: `act3d0` Volcanic Magma Vent + `act12d0` Giant Fungi & Stumps × `act39side` Salt Cannon & Sandrope + `act22side` Mire Swamp.

Demonstrates 4 classic terrain/device mechanics coexisting cleanly on a 100% zero-donor 12x8 arena
(`act12d0` emerald Acahualla jungle + mounted `act3d0_08` volcanic rock, `act39side` ship timbers, `act22side` swamp masonry):
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`, zero donor backdrop)
  - **West Wing (`act3d0` 岩浆喷射 + `act12d0` 密林巨蕈木台)**:
    * Twin verbatim 3D **`tile_volspread`** volcanic magma craters (`act3d0_08` `S_playground_small_volcano`,
      Z-flush for native `tile_volcano_02` magma eruption VFX, `cd_min=3.0, cd_max=5.0, damage=400.0`) at `(4,4)` & `(3,4)`!
    * Twin verbatim 3D **`tile_wooden_wall`** carved jungle tree-stump perches (`act12d0_02` `treebase`) at `(4,3)` & `(3,3)`!
    * Twin **`trap_015_tree`** (`巨蕈` Giant Fungi) at `(5,5)` & `(2,5)` + deployable **`trap_016_peon`** (`罗德岛临时雇员`)
      card — live-deployed onto South `(2,5)` during 30Hz combat to chop the Giant Fungus while North `(5,5)` buffs Hoshiguma!
  - **East Wing (`act39side` 盐坨子炮与悬索桥 + `act22side` 沼泽)**:
    * Official **`tile_sandrope`** `(5,7)/(5,8)` + **`tile_sandrope_2`** `(5,9)` desert suspension ropeway!
    * Official **`trap_196_cnnon`** (`盐坨子炮` Salt Cannon) at `(4,8)` wired to `"route_1"` branch (`enemy_10042_prtrop`)!
    * Official **`tile_mire`** swamp bog across `(2,7)..(2,9)` + **`trap_098_mire`** controller at `(0,0)` slowing enemies!
  - Authentic enemy mix: Obsidian Festival (`enemy_1050_lslime`), Acahualla (`enemy_1093_ccsbr`, `enemy_1094_ccspm`),
    Saltflat Pirates (`enemy_10043_sailor`, `enemy_10045_parrot`, `enemy_10042_prtrop`), & Dublinn Swamp (`enemy_1288_duskls`, `enemy_1287_ducrb`)!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_35_volspread_jungle_cannon.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_35_volspread_jungle_cannon.py --slot sw_b1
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
PRE_PNG = IMAGES_DIR / "mech_35_volspread_jungle_cannon_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_35_volspread_jungle_cannon_live.png"
META_PATH = V2_ROOT / "mech_35_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_35_volspread_jungle_cannon"

LUA_VOLSPREAD_TELEMETRY = r"""
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Map) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Tile) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Unit) end)

local m = CS.Torappu.Battle.Map.instance
local vol_cnt, wood_cnt, rope_cnt, qs_cnt, mire_cnt = 0, 0, 0, 0, 0
if m ~= nil then
    for r = 0, m.height - 1 do
        for c = 0, m.width - 1 do
            local t = m:GetTile(CS.Torappu.GridPosition(r, c))
            if t ~= nil then
                local k = tostring(t.tileKey or "")
                if k == "tile_volspread" then vol_cnt = vol_cnt + 1
                elseif k == "tile_wooden_wall" then wood_cnt = wood_cnt + 1
                elseif k == "tile_sandrope" or k == "tile_sandrope_2" then rope_cnt = rope_cnt + 1
                elseif k == "tile_quicksand" then qs_cnt = qs_cnt + 1
                elseif k == "tile_mire" then mire_cnt = mire_cnt + 1 end
            end
        end
    end
end

local tree_cnt, peon_cnt, cnnon_cnt, mire_ctrl, ops_cnt, enemies_cnt = 0, 0, 0, 0, 0, 0
local units = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Unit))
for i = 0, units.Length - 1 do
    local u = units[i]
    if u ~= nil and u.gameObject.activeInHierarchy then
        local cls = u:GetType().Name
        local tid = ""
        pcall(function() if u.data.key ~= nil then tid = tostring(u.data.key) end end)
        if tid == "" then pcall(function() if u.data.templateKey ~= nil then tid = tostring(u.data.templateKey) end end) end
        if tid == "" then pcall(function() if u.data.id ~= nil then tid = tostring(u.data.id) end end) end
        if string.find(tid, "trap_015_tree", 1, true) then tree_cnt = tree_cnt + 1
        elseif string.find(tid, "trap_016_peon", 1, true) then peon_cnt = peon_cnt + 1
        elseif string.find(tid, "trap_196_cnnon", 1, true) then cnnon_cnt = cnnon_cnt + 1
        elseif string.find(tid, "trap_098_mire", 1, true) then mire_ctrl = mire_ctrl + 1 end
        if cls == "Character" then ops_cnt = ops_cnt + 1
        elseif cls == "Enemy" then enemies_cnt = enemies_cnt + 1 end
    end
end

local bridge_objs, bridge_fin = 0, 0
local trs = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.UnityEngine.Transform))
for i = 0, trs.Length - 1 do
    local nm = string.lower(trs[i].name)
    if string.find(nm, "map_057_tunnel", 1, true) then
        bridge_objs = bridge_objs + 1
        if string.find(nm, "finished", 1, true) then bridge_fin = bridge_fin + 1 end
    end
end

return string.format(
    "VJC_TELEM|vol=%d|wood=%d|rope=%d|qs=%d|bridge=%d|bfin=%d|mire=%d|tree=%d|peon=%d|cnnon=%d|mctrl=%d|ops=%d|enemies=%d",
    vol_cnt, wood_cnt, rope_cnt, qs_cnt, bridge_objs, bridge_fin, mire_cnt, tree_cnt, peon_cnt, cnnon_cnt, mire_ctrl, ops_cnt, enemies_cnt
)
"""


def _parse_telem(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" in part:
            k, v = part.split("=", 1)
            res[k] = int(v) if (v and v.lstrip("-").isdigit()) else v
    return res


def build_volspread_jungle_cannon_level() -> CustomLevelBuilder:
    """Build a structured 12x8 quad-mechanic arena: Volcanic Vent + Jungle Fungi × Salt Cannon + Mire Swamp."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_35_volspread_jungle_cannon",
        bgm_event="bat_m01_01",
        initial_cost=80,
        max_cost=99,
        character_limit=8,
        life_points=10,
    )

    # 1. Outer highland rim (rows 0,7 & cols 0,11) + interior walls
    level.fill_rect(0, 0, 7, 11, "tile_wall")
    level.fill_rect(0, 0, 0, 11, "tile_forbidden")
    level.fill_rect(7, 0, 7, 11, "tile_forbidden")
    level.fill_rect(0, 0, 7, 0, "tile_forbidden")
    level.fill_rect(0, 11, 7, 11, "tile_forbidden")

    # Twin broad combat lanes (North row 5, South row 2) + central combat plaza (cols 5..6)
    level.fill_rect(5, 1, 5, 10, "tile_road")
    level.fill_rect(2, 1, 2, 10, "tile_road")
    level.fill_rect(3, 5, 4, 6, "tile_road")

    # --- WEST WING (`act3d0` Volcanic Magma Vents + `act12d0` Giant Tree Stumps & Fungi) ---
    # Twin verbatim 3D `tile_wooden_wall` carved tree-stump perches at (4,3) & (3,3)!
    level.set_tile(4, 3, "tile_wooden_wall")
    level.set_tile(3, 3, "tile_wooden_wall")
    # Twin verbatim 3D `tile_volspread` volcanic eruption craters at (4,4) & (3,4)!
    vol_bb = [
        {"key": "damage", "value": 100.0, "valueStr": None},
        {"key": "cd_min", "value": 3.0, "valueStr": None},
        {"key": "cd_max", "value": 4.2, "valueStr": None},
    ]
    level.set_functional_tile(4, 4, "tile_volspread", blackboard=vol_bb)
    level.set_functional_tile(3, 4, "tile_volspread", blackboard=vol_bb)
    # Twin Giant Fungi (`trap_015_tree`) on road + Rhodes Island Temp Worker card (`trap_016_peon`)!
    level.add_trap("trap_015_tree", 5, 5, direction="RIGHT", skill_index=0, alias="trap_015_tree#1")
    level.add_trap("trap_015_tree", 2, 5, direction="RIGHT", skill_index=0, alias="trap_015_tree#2")
    level.add_token_card("trap_016_peon", initial_cnt=5, skill_index=-1, hidden=False)

    # --- EAST WING (`act39side` Real 3D Suspension Bridge & Salt Cannon + `act22side` Mire Swamp) ---
    # North approach: official `act39side` Suspension Bridge (`悬索桥`) over recessed salt channel!
    #   - East anchor (5,9): `tile_sandrope` facing LEFT (`enemy_10042_prtrop` spawns here at t=0.0s!)
    #   - 2-tile salt chasm (5,8) & (5,7): `tile_quicksand` -> `DynamicBuffQuickSandTile` switches
    #     mode 0 -> 1..4 -> 5..8, spawning the verbatim 3D wooden-plank + rope-pole Suspension Bridge
    #     (`map_057_tunnel_*_finished`) in 5.0s (150 frames)!
    #   - West anchor (5,6): `tile_sandrope_2` facing RIGHT framing the opposite bank!
    level.set_functional_tile(5, 9, "tile_sandrope", blackboard=[{"key": "direction", "value": 0.0, "valueStr": "left"}])
    level.set_functional_tile(5, 8, "tile_quicksand")
    level.set_functional_tile(5, 7, "tile_quicksand")
    level.set_functional_tile(5, 6, "tile_sandrope_2", blackboard=[{"key": "direction", "value": 0.0, "valueStr": "right"}])

    # Official `trap_196_cnnon` (Salt Cannon) at (4,8) firing `route_1` salt pirates West!
    level.set_tile(4, 8, "tile_floor")
    level.add_trap(
        "trap_196_cnnon",
        4,
        8,
        direction="LEFT",
        skill_index=0,
        alias="trap_196_cnnon#1",
        extra_bb=[{"key": "talent@branch_id", "value": 0.0, "valueStr": "route_1"}],
    )
    level.add_branch(
        "route_1",
        phases=[
            {
                "preDelay": 0.0,
                "actions": [
                    {
                        "actionType": 0,
                        "key": "enemy_10042_prtrop",
                        "count": 1,
                        "preDelay": 0.0,
                        "interval": 1.0,
                        "routeIndex": 1,
                    }
                ],
            }
        ],
    )
    level.add_enemy_ref("enemy_10042_prtrop")

    # South approach: official `tile_mire` swamp bog (2,7)..(2,9) + `trap_098_mire` controller at (0,0)!
    level.set_tile(2, 7, "tile_mire")
    level.set_tile(2, 8, "tile_mire")
    level.set_tile(2, 9, "tile_mire")
    level.add_trap(
        "trap_098_mire",
        0,
        0,
        direction="UP",
        skill_index=0,
        alias="trap_098_mire#1",
        extra_bb=[
            {"key": "attack_speed", "value": -0.05, "valueStr": None},
            {"key": "max_stack_cnt", "value": 10.0, "valueStr": None},
            {"key": "move_speed", "value": -0.05, "valueStr": None},
            {"key": "value", "value": 3.0, "valueStr": None},
        ],
    )

    # 3. Gates: East Red Spawns (5,10) & (2,10) -> West Blue Boxes (5,1) & (2,1)
    level.set_tile(5, 10, "tile_start")
    level.set_tile(2, 10, "tile_start")
    level.set_tile(5, 1, "tile_end")
    level.set_tile(2, 1, "tile_end")

    # 4. Auto-routes + dedicated Bridge-Builder (`enemy_10042_prtrop`) route starting directly on
    #    the `tile_sandrope` anchor (5,9) -> builds the 2-tile 3D Suspension Bridge across (5,8)-(5,7) in 5.0s!
    #    Note: auto_routes() sorts by (start_row, start_col) -> route 0 = South (2,10), route 1 = North (5,10)
    level.auto_routes()
    prtrop_route = level.add_route((5, 9), (5, 1), checkpoints=[(5, 9)], auto_bfs=False)
    level.add_spawn("enemy_10042_prtrop", count=1, pre_delay=0.0, interval=1.0, route_index=prtrop_route)
    # Route 1 (North — Suspension Bridge + Salt Cannon + Giant Fungus): Pirates charge RIGHT across the completed bridge!
    level.add_spawn("enemy_10043_sailor", count=2, pre_delay=4.0, interval=1.8, route_index=1)
    level.add_spawn("enemy_10045_parrot", count=2, pre_delay=4.8, interval=2.0, route_index=1)
    level.add_spawn("enemy_1093_ccsbr", count=2, pre_delay=5.6, interval=1.8, route_index=1)
    level.add_spawn("enemy_1050_lslime", count=2, pre_delay=6.2, interval=1.8, route_index=1)
    # Route 0 (South — Mire Swamp + Volcanic Crater): Dublinn Swamp + Acahualla Spearman + Lava Slugs!
    level.add_spawn("enemy_1288_duskls", count=2, pre_delay=0.4, interval=2.0, route_index=0)
    level.add_spawn("enemy_1287_ducrb", count=2, pre_delay=1.5, interval=2.2, route_index=0)
    level.add_spawn("enemy_1094_ccspm", count=2, pre_delay=2.5, interval=2.0, route_index=0)
    level.add_spawn("enemy_1050_lslime", count=2, pre_delay=3.5, interval=1.8, route_index=0)
    return level


def build_volspread_jungle_cannon_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `act12d0` jungle base + mounted `act3d0_08`, `act39side` & `act22side` props."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act12d0", mode="standalone", map_size=(w, h))
        .mount_theme_pack("act3d0_08")
        .mount_theme_pack("act39side")
        .mount_theme_pack("act22side")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.13, 0.17, 0.14])
        .set_albedo_gain(1.08)
        .enable_functional_tile_fallbacks(level)
    )

    # West Jungle & Volcanic Rim (`act12d0` mossy stones & grass + `act3d0_08` volcanic spires)
    builder.place_prop("s_grass_a6b7eff393", 7, 2, theme="act12d0", scale=0.95, name="jungle_grass_nw")
    builder.place_prop("s_grass_a6b7eff393", 0, 2, theme="act12d0", scale=0.95, name="jungle_grass_sw")
    builder.place_prop("s_outworld_cube_3c918db691", 7, 4, theme="act3d0_08", scale=1.0, name="vol_spire_n")
    builder.place_prop("s_outworld_cube_3c918db691", 0, 4, theme="act3d0_08", scale=1.0, name="vol_spire_s")

    # East Pirate Deck & Swamp Rim (`act39side` ship engine/railings + `act22side` swamp lamp & ruins)
    builder.place_prop("s_outworld_engine_3141d1db09", 7, 8, theme="act39side", scale=0.82, name="ship_engine_ne")
    builder.place_prop("s_outworld_fencec_d2d09fd1ca", 7, 10, theme="act39side", scale=1.0, name="ship_fence_ne")
    builder.place_prop("s_outworld_light_1bc3966910", 0, 8, theme="act22side", scale=1.05, name="swamp_lamp_se")
    builder.place_prop("s_outworld_bricks_a33b701f62", 0, 10, theme="act22side", scale=0.95, name="swamp_ruin_se")

    # Dual-zone lighting: blazing molten magma orange over `tile_volspread` vs sunlit golden deck & emerald swamp!
    builder.add_lamp_at_tile(4, 4, color=[1.0, 0.56, 0.24], intensity=1.60, range_=4.8, height=1.8, kind="point", name="volcano_glow")
    builder.add_lamp_at_tile(4, 8, color=[1.0, 0.88, 0.58], intensity=1.40, range_=5.0, height=2.1, kind="point", name="cannon_sun")
    builder.add_lamp_at_tile(2, 8, color=[0.66, 0.94, 0.72], intensity=1.25, range_=4.8, height=2.0, kind="point", name="mire_glow")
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
    level = build_volspread_jungle_cannon_level()
    builder = build_volspread_jungle_cannon_map(level)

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
        f"[35 Volspread x Jungle x Cannon x Mire] Exported bundle -> {bundle_dir} (warnings=0)",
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
            stage="custom_mech_35_volspread_jungle_cannon",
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

            # Step 15 frames so volcanic craters, tree stumps, Giant Fungi, Salt Cannon, Sandrope & Mire render crisply
            sess.step(frames=15, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            if not _png_is_valid(PRE_PNG):
                raise RuntimeError(f"Invalid PNG: {PRE_PNG}")
            telem_pre = _parse_telem(str(sess.lua_eval(LUA_VOLSPREAD_TELEMETRY)))

            # Live 30Hz combat:
            # 1) Deploy Eyja directly atop the 3D `tile_wooden_wall` tree stump at (4,3),
            #    Hoshiguma on North (5,4) beside Giant Fungus (5,5), and Myrtle on South (2,4)!
            sess.set_cost(99)
            dep_amgoat = sess.deploy("char_180_amgoat", 4, 3, direction="right", commit=True)
            dep_hoshi = sess.deploy("char_136_hsguma", 5, 4, direction="right", commit=True)
            dep_myrtle = sess.deploy("char_151_myrtle", 2, 4, direction="right", commit=True)

            # 2) Deploy Rhodes Island Temp Worker (`trap_016_peon`) right beside South Giant Fungus (2,5)
            #    to chop it into a wooden stump live!
            peon_dep: dict[str, Any] = {"ok": False}
            try:
                bt = sess.buildable_tiles("trap_016_peon").get("tiles") or []
                bset = {(int(t["row"]), int(t["col"])) for t in bt}
                target = (2, 6) if (2, 6) in bset else ((3, 5) if (3, 5) in bset else (sorted(bset)[0] if bset else None))
                if target is not None:
                    rp = sess.deploy("trap_016_peon", target[0], target[1], direction="left", commit=True)
                    peon_dep = {"ok": bool(rp.get("ok", True)), "pos": list(target), "buildable": len(bset)}
            except Exception as exc:
                peon_dep = {"ok": False, "error": str(exc)}

            # 3) Step 260 frames (~8.7s) so `enemy_10042_prtrop` completes the full 2-tile 3D Suspension Bridge
            #    (`map_057_tunnel_*_finished`, 5.0s build) across (5,8)-(5,7) with pirates sprinting over its planks,
            #    while volcanic craters erupt lava, Temp Worker chops the fungus, and Dublinn troops wade through Mire!
            step_res = sess.step(frames=260, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            if not _png_is_valid(LIVE_PNG):
                raise RuntimeError(f"Invalid PNG: {LIVE_PNG}")

            telem_live = _parse_telem(str(sess.lua_eval(LUA_VOLSPREAD_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()
            enemy_ids = sorted({str(e.get("id") or "") for e in (st_live.get("enemies") or [])})

            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            meta = {
                "benchmark_id": "mech_35_volspread_jungle_cannon",
                "title": "基准 ㉟ · 岩浆喷射与密林巨蕈木台 × 盐坨子炮悬索桥与湿地沼泽四机制混搭 (act3d0/act12d0 × act39side/act22side)",
                "subtitle": "西翼 act3d0 3D 岩浆喷射火山口 + act12d0 3D 木桩高台/巨蕈与伐木雇员 + 东翼 act39side 盐坨子炮/悬索桥 + act22side 湿地沼泽实机混搭",
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act12d0",
                "mechanics_themes": ["act3d0_08", "act12d0", "act39side", "act22side"],
                "images": {
                    "pre": "images/mech_35_volspread_jungle_cannon_pre.png",
                    "live": "images/mech_35_volspread_jungle_cannon_live.png",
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
                        "char_136_hsguma": {"pos": [5, 4], "ok": bool(dep_hoshi.get("ok", True))},
                        "char_151_myrtle": {"pos": [2, 4], "ok": bool(dep_myrtle.get("ok", True))},
                        "trap_016_peon": peon_dep,
                    },
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "snippet": (
                    'builder = CustomMapBuilder.from_theme_pack("act12d0", mode="standalone", map_size=(12, 8)).mount_theme_pack("act3d0_08").mount_theme_pack("act39side").mount_theme_pack("act22side")\n'
                    'builder.enable_functional_tile_fallbacks(level)\n'
                    'level.set_functional_tile(4, 4, "tile_volspread", blackboard=[{"key":"damage","value":100.0},{"key":"cd_min","value":3.0},{"key":"cd_max","value":4.2}])\n'
                    'level.set_tile(4, 3, "tile_wooden_wall").add_trap("trap_015_tree", 5, 5).add_token_card("trap_016_peon", initial_cnt=5, skill_index=-1)\n'
                    'level.set_functional_tile(5, 9, "tile_sandrope", blackboard=[{"key":"direction","valueStr":"left"}]).set_functional_tile(5, 8, "tile_quicksand").set_functional_tile(5, 7, "tile_quicksand").set_functional_tile(5, 6, "tile_sandrope_2", blackboard=[{"key":"direction","valueStr":"right"}])\n'
                    'prtrop_rt = level.add_route((5, 9), (5, 1), checkpoints=[(5, 9)], auto_bfs=False); level.add_spawn("enemy_10042_prtrop", count=1, pre_delay=0.0, route_index=prtrop_rt)\n'
                    'level.add_trap("trap_196_cnnon", 4, 8, direction="LEFT").set_tile(2, 7, "tile_mire").add_trap("trap_098_mire", 0, 0)'
                ),
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(
                f"DONE [35 Volspread x Jungle x Cannon x Mire] ({meta['elapsed_seconds']}s): "
                f"vol={telem_pre.get('vol')} wood={telem_pre.get('wood')} rope={telem_pre.get('rope')} qs={telem_pre.get('qs')} "
                f"bridge={telem_live.get('bridge')} bfin={telem_live.get('bfin')} mire={telem_pre.get('mire')} "
                f"tree={telem_pre.get('tree')}->{telem_live.get('tree')} peon_dep={peon_dep.get('ok')} cnnon={telem_pre.get('cnnon')} mctrl={telem_pre.get('mctrl')} "
                f"enemies={telem_live.get('enemies')} ids={enemy_ids} mae={mae_pre_live} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        _cleanup_slot(safe_slot, slot_tmp_dir, keep_warm)
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #35: act3d0/act12d0 x act39side/act22side Quad-Mechanic Mix")
    parser.add_argument("--slot", default="sw_b1", help="Warm worker slot name")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm slot alive after run")
    parser.add_argument("--dry-run", action="store_true", help="Build & validate bundle only")
    args = parser.parse_args(argv)
    run_benchmark(slot=args.slot, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
