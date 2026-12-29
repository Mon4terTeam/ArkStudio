#!/usr/bin/env python3
"""Benchmark #15 — Zero-Donor `act26side` Destructible Walkway & Statues (`tile_woodrd` + `trap_117_ltstat` + `trap_118_rockfl` + `trap_119_rdrepair`).

Demonstrates Hortus de Escapismo (`act26side` 空想花庭, ref HE-8) destructible wooden plank
walkways, collapsing Laterano statues, rolling boulder dispensers, glowing red hazard
`blockEdges`, and player-deployable plank repair kits on a 100% zero-donor 12x8 Laterano
cathedral courtyard arena:
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`, zero donor backdrop)
  - Real `act26side` `tile_woodrd` wooden plank bridges across all visual durability states:
    intact (`dynamic=8.0`), slightly cracked (`6.0`), damaged (`4.0`), heavily cracked (`2.0`),
    and pre-broken open stone pits (`0.0`) flanked by official glowing red `blockEdges`!
  - Pre-placed **`trap_117_ltstat`** (Laterano Collapsing Statue, 20 DP) aimed north down the
    central wooden bridge span + **`trap_118_rockfl`** rolling boulder dispensers aimed south
    across both lanes + player hand **`trap_119_rdrepair`** plank repair kits & `trap_120_rdblock`!
  - Authentic `act26side` enemies (`enemy_1335_bldrat`, `enemy_1337_bhrknf`, `enemy_1338_bhrjst`,
    `enemy_1340_bthtbw`, `enemy_1341_bthtms`, plus rolling boulder `enemy_1343_ltrock`).
  - Live 30Hz combat deploys operators, repairs a broken pit (`dynamic 0 -> 8`) with
    `trap_119_rdrepair`, AND triggers `trap_117_ltstat` + `trap_118_rockfl` to collapse the
    statue and roll boulders across the wooden walkways!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_15_woodrd_statue.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_15_woodrd_statue.py --slot sw_b2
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
PRE_PNG = IMAGES_DIR / "mech_15_woodrd_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_15_woodrd_live.png"
META_PATH = V2_ROOT / "mech_15_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_15_woodrd_statue"

LUA_WOODRD_TELEMETRY = r"""
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Map) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Tile) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.DynamicBuffTile) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.DynamicBuffWoodrdTile) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Entity) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Unit) end)

local m = CS.Torappu.Battle.Map.instance
local intact, cracked, broken = 0, 0, 0
local tile_modes = {}
if m ~= nil then
    for r = 0, m.height - 1 do
        for c = 0, m.width - 1 do
            local t = m:GetTile(CS.Torappu.GridPosition(r, c))
            if t ~= nil and t.tileKey == "tile_woodrd" then
                local mode = -1
                pcall(function() mode = tonumber(t.modeIndex) or -1 end)
                if mode == -1 then pcall(function() mode = tonumber(t._modeIndex) or -1 end) end
                if mode == 0 then broken = broken + 1
                elseif mode >= 8 then intact = intact + 1
                elseif mode > 0 then cracked = cracked + 1 end
                tile_modes[#tile_modes + 1] = string.format("%d,%d:%d", r, c, mode)
            end
        end
    end
end

local stat_uids, rockfl_uids = {}, {}
local boulder_cnt, ops_cnt, enemies_cnt = 0, 0, 0
local units = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Unit))
for i = 0, units.Length - 1 do
    local u = units[i]
    if u ~= nil and u.gameObject.activeInHierarchy then
        local cls = u:GetType().Name
        local tid = ""
        local uid = -1
        pcall(function() tid = tostring(u.data.templateKey or "") end)
        if tid == "" then pcall(function() tid = tostring(u.data.id or "") end) end
        pcall(function() uid = tonumber(u.uid) or -1 end)
        if string.find(tid, "trap_117_ltstat", 1, true) then
            stat_uids[#stat_uids + 1] = tostring(uid)
        elseif string.find(tid, "trap_118_rockfl", 1, true) then
            rockfl_uids[#rockfl_uids + 1] = tostring(uid)
        elseif string.find(tid, "enemy_1343_ltrock", 1, true) then
            boulder_cnt = boulder_cnt + 1
        end
        if cls == "Character" then
            ops_cnt = ops_cnt + 1
        elseif cls == "Enemy" then
            enemies_cnt = enemies_cnt + 1
        end
    end
end

return string.format(
    "WOODRD_TELEM|intact=%d|cracked=%d|broken=%d|ops=%d|enemies=%d|boulders=%d|statues=%s|rockfls=%s|modes=%s",
    intact, cracked, broken, ops_cnt, enemies_cnt, boulder_cnt,
    table.concat(stat_uids, ","),
    table.concat(rockfl_uids, ","),
    table.concat(tile_modes, ";")
)
"""


def _parse_woodrd_telem(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k == "modes":
            modes: dict[str, int] = {}
            for item in v.split(";"):
                if ":" in item:
                    rc, m = item.split(":", 1)
                    modes[rc] = int(m)
            res["tile_modes"] = modes
        elif k in ("statues", "rockfls"):
            res[k] = [int(x) for x in v.split(",") if x.strip().lstrip("-").isdigit()]
        else:
            res[k] = int(v)
    return res


def build_woodrd_level() -> CustomLevelBuilder:
    """Build a structured 12x8 Laterano cathedral courtyard with destructible wooden walkways."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_15_woodrd_statue",
        bgm_event="bat_act26side_01",
        initial_cost=80,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=402608,
    )

    # 1. Outer cathedral rim (row 0, row 7, col 0, col 11)
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")

    # 2. Inner raised stone nave & ranged balconies (rows 1..6, cols 1..10)
    level.fill_rect(1, 1, 6, 10, "tile_wall")

    # 3. North & South stone combat lanes (row 5 and row 2)
    level.fill_rect(5, 1, 5, 10, "tile_road")
    level.fill_rect(2, 1, 2, 10, "tile_road")

    # 4. Central Destructible Wooden Bridge Chasm (rows 2..5, cols 4..6):
    #    - Row 5 (North lane) & Row 2 (South lane): intact (8.0) & cracked (4.0 / 2.0) walkable bridges
    #    - Row 4..3 (Center span): showcases intact (8.0), slightly cracked (6.0), damaged (4.0),
    #      AND TWO open broken pits (0.0) at (4, 5) and (3, 6) ready for trap_119_rdrepair!
    woodrd_layout: dict[tuple[int, int], float] = {
        (5, 4): 8.0,
        (5, 5): 4.0,
        (5, 6): 8.0,
        (4, 4): 8.0,
        (4, 5): 0.0,  # Pre-broken pit: live-repaired by trap_119_rdrepair (0 -> 8)!
        (4, 6): 6.0,
        (3, 4): 4.0,
        (3, 5): 8.0,
        (3, 6): 0.0,  # Pre-broken pit: stays open for pit-contrast parity with HE-8!
        (2, 4): 8.0,
        (2, 5): 2.0,  # Heavily cracked plank directly in front of collapsing statue!
        (2, 6): 8.0,
    }
    for (r, c), dyn_val in woodrd_layout.items():
        level.set_functional_tile(r, c, "tile_woodrd", blackboard={"dynamic": dyn_val})

    # 5. Pedestal & Dispenser floor pads (`tile_floor` matching act26side_07/08)
    #    - (1, 5): Laterano Collapsing Statue (`trap_117_ltstat`, facing UP right down col 5!)
    #    - (6, 4) & (6, 6): Rolling Boulder Dispensers (`trap_118_rockfl`, facing DOWN down cols 4 & 6!)
    level.set_tile(1, 5, "tile_road")
    level.set_tile(6, 4, "tile_floor")
    level.set_tile(6, 6, "tile_floor")

    # 6. Official glowing red hazard `blockEdges` (`blockMask=2` flanking the wooden bridge chasm,
    #    just like HE-8 `act26side_08`, plus `blockMask=1` on the statue's non-collapse sides!)
    for r in (3, 4):
        level.add_block_edge(r, 4, "LEFT", block_mask=2)
        level.add_block_edge(r, 6, "RIGHT", block_mask=2)
    for c in (4, 5, 6):
        level.add_block_edge(6, c, "DOWN", block_mask=2)
    level.add_block_edge(1, 4, "UP", block_mask=2)
    level.add_block_edge(1, 6, "UP", block_mask=2)
    level.add_block_edge(1, 5, "LEFT", block_mask=1)
    level.add_block_edge(1, 5, "RIGHT", block_mask=1)
    level.add_block_edge(1, 5, "DOWN", block_mask=1)

    # 7. Gates: East Red Spawns (5, 10) & (2, 10) -> West Blue Boxes (5, 1) & (2, 1)
    level.set_tile(5, 10, "tile_start")
    level.set_tile(2, 10, "tile_start")
    level.set_tile(5, 1, "tile_end")
    level.set_tile(2, 1, "tile_end")

    # 8. Official `act26side` Traps (`predefines`):
    #    - `trap_117_ltstat` (Laterano Collapsing Statue, 20 DP, skillIndex=0) at (1, 5) facing UP
    #    - `trap_118_rockfl` (Rolling Boulder Dispenser, skillIndex=0) at (6, 4) & (6, 6) facing DOWN
    #    - `trap_119_rdrepair` (Wooden Plank Repair Kit, 10 DP) & `trap_120_rdblock` in hand!
    level.add_trap(
        "trap_117_ltstat",
        1,
        5,
        direction="UP",
        skill_index=0,
        hidden=False,
        alias="trap_117_ltstat#1",
    )
    level.add_trap(
        "trap_118_rockfl",
        6,
        4,
        direction="DOWN",
        skill_index=0,
        hidden=False,
        alias="trap_118_rockfl#1",
        extra_bb=[
            {"key": "talent@isBossLevel", "value": 0.0, "valueStr": None},
            {"key": "enemy_key", "value": 0.0, "valueStr": "enemy_1343_ltrock"},
        ],
    )
    level.add_trap(
        "trap_118_rockfl",
        6,
        6,
        direction="DOWN",
        skill_index=0,
        hidden=False,
        alias="trap_118_rockfl#2",
        extra_bb=[
            {"key": "talent@isBossLevel", "value": 0.0, "valueStr": None},
            {"key": "enemy_key", "value": 0.0, "valueStr": "enemy_1343_ltrock"},
        ],
    )
    level.add_token_card("trap_119_rdrepair", initial_cnt=6, skill_index=0)
    level.add_token_card("trap_120_rdblock", initial_cnt=2, skill_index=0)

    # 9. Auto-routes (strictly along North row 5 & South row 2) + authentic `act26side` enemies
    level.auto_routes()
    level.add_enemy_ref("enemy_1343_ltrock")  # Rolling boulder spawned by statue/dispenser!
    level.add_spawn("enemy_1335_bldrat", count=3, pre_delay=1.0, interval=1.8, route_index=0)
    level.add_spawn("enemy_1337_bhrknf", count=3, pre_delay=1.8, interval=2.0, route_index=0)
    level.add_spawn("enemy_1338_bhrjst", count=2, pre_delay=3.6, interval=2.6, route_index=0)
    level.add_spawn("enemy_1335_bldrat", count=3, pre_delay=1.0, interval=1.8, route_index=1)
    level.add_spawn("enemy_1340_bthtbw", count=2, pre_delay=2.2, interval=2.2, route_index=1)
    level.add_spawn("enemy_1341_bthtms", count=2, pre_delay=3.4, interval=2.6, route_index=1)
    return level


def build_woodrd_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `act26side` Laterano cathedral courtyard visuals + destructible walkway setup."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act26side", mode="standalone", map_size=(w, h))
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.14, 0.15, 0.18])
        .set_albedo_gain(1.16)
        .apply_theme_mechanics("act26side", level)
        .enable_functional_tile_fallbacks(level)
    )

    # Authentic `act26side` gothic cathedral framing (low-profile pillars, balustrades & braziers)
    for pr, pc, pname in [
        (7, 2, "pillar_nw"),
        (7, 9, "pillar_ne"),
        (0, 2, "pillar_sw"),
        (0, 9, "pillar_se"),
    ]:
        builder.place_prop(
            "s_outworld_pillartypeb_f689e3df87",
            pr,
            pc,
            theme="act26side",
            offset=(0.0, 0.0, 0.0),
            scale=0.92,
            name=pname,
        )
    builder.place_prop(
        "s_outworld_walld_a9bf873b71",
        7,
        5,
        theme="act26side",
        offset=(0.5, 0.15, 0.0),
        scale=0.95,
        name="north_nave_wall",
    )
    builder.place_prop(
        "s_outworld_fencea_b912cc519c",
        0,
        4,
        theme="act26side",
        offset=(0.0, -0.1, 0.0),
        scale=0.95,
        name="south_fence_w",
    )
    builder.place_prop(
        "s_outworld_fencea_b912cc519c",
        0,
        7,
        theme="act26side",
        offset=(0.0, -0.1, 0.0),
        scale=0.95,
        name="south_fence_e",
    )
    # Warm gothic candlelit braziers at 4 inner courtyard corners (matching HE-8 warm sconces!)
    for br, bc, bname, lname in [
        (6, 2, "brazier_nw", "candle_nw"),
        (6, 9, "brazier_ne", "candle_ne"),
        (1, 2, "brazier_sw", "candle_sw"),
        (1, 9, "brazier_se", "candle_se"),
    ]:
        builder.place_prop(
            "s_outworld_fire_cf7437da55",
            br,
            bc,
            theme="act26side",
            offset=(0.0, 0.0, 0.0),
            scale=0.95,
            name=bname,
        )
        builder.add_lamp_at_tile(
            br,
            bc,
            color=[1.0, 0.80, 0.46],
            intensity=1.45,
            range_=5.2,
            height=1.7,
            kind="point",
            name=lname,
        )
    return builder


def _cleanup_slot(slot: str, slot_tmp_dir: Path, keep_warm: bool) -> None:
    if not keep_warm:
        for wp in list_warm_players():
            wkey = str(wp.get("key") or "")
            if wkey == slot or wkey.startswith(f"{slot}-"):
                stop_warm_players(key=wkey)
    if slot_tmp_dir.exists():
        shutil.rmtree(slot_tmp_dir, ignore_errors=True)


def _pick_free_display() -> str:
    for d in range(96, 400):
        if not Path(f"/tmp/.X{d}-lock").exists() and not Path(f"/tmp/.X11-unix/X{d}").exists():
            return f":{d}"
    return "auto"


def run_benchmark(
    *,
    slot: str = "sw_b2",
    keep_warm: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    t0 = time.monotonic()
    level = build_woodrd_level()
    builder = build_woodrd_map(level)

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
        f"[15 Woodrd & Statues] Exported bundle -> {bundle_dir} "
        f"(woodrd_tiles={len(level.find_tiles('tile_woodrd'))}, warnings=0)",
        flush=True,
    )
    if dry_run:
        return {"dry_run": True, "bundle_dir": str(bundle_dir)}

    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["asset_root"] = str(bundle_dir.resolve())
    lvl_doc = json.loads(lvl_path.read_text(encoding="utf-8"))

    safe_slot = str(slot).strip().replace("/", "_") or "sw_b2"
    slot_tmp_dir = TMP_QA_ROOT / safe_slot
    slot_tmp_dir.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    meta: dict[str, Any] = {}
    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_15_woodrd_statue",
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

            # Step 15 frames so native DynamicBuffWoodrdTile wooden bridges, crack overlays,
            # glowing red blockEdges, statue & dispensers finish spawning cleanly on PRE
            sess.step(frames=15, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            if not _png_is_valid(PRE_PNG):
                raise RuntimeError(f"Invalid PNG: {PRE_PNG}")
            telem_pre = _parse_woodrd_telem(str(sess.lua_eval(LUA_WOODRD_TELEMETRY)))

            # Live 30Hz combat:
            # 1) Deploy operators holding North & South approaches + overlooking bridge chasm
            sess.set_cost(99)
            dep_hoshi = sess.deploy("char_136_hsguma", 5, 3, direction="right", commit=True)
            dep_myrtle = sess.deploy("char_151_myrtle", 2, 3, direction="right", commit=True)
            dep_amgoat = sess.deploy("char_180_amgoat", 4, 7, direction="left", commit=True)

            # 2) Deploy `trap_119_rdrepair` directly onto broken open pit (4, 5) to repair it (0 -> 8)!
            dep_repair: dict[str, Any] = {"ok": False}
            try:
                bt_rep = sess.buildable_tiles("trap_119_rdrepair").get("tiles") or []
                bt_set = {(int(t["row"]), int(t["col"])) for t in bt_rep}
                rep_pos = (4, 5) if (4, 5) in bt_set else (sorted(bt_set)[0] if bt_set else None)
                if rep_pos is not None:
                    res_rep = sess.deploy("trap_119_rdrepair", rep_pos[0], rep_pos[1], direction="right", commit=True)
                    dep_repair = {
                        "pos": list(rep_pos),
                        "ok": bool(res_rep.get("ok", True)),
                        "buildable_cnt": len(bt_set),
                    }
                else:
                    dep_repair = {"ok": False, "error": "no_buildable_tile", "buildable_cnt": 0}
            except Exception as exc:
                dep_repair = {"ok": False, "error": str(exc)}

            # 3) Step 210 frames (~7.0s) so repair completes, enemies engage across both wooden bridges,
            #    AND `trap_117_ltstat` reaches full 15/15 SP!
            sess.step(frames=210, mode="realtime", include_trace=False)
            telem_after_repair = _parse_woodrd_telem(str(sess.lua_eval(LUA_WOODRD_TELEMETRY)))

            # 4) Trigger `trap_117_ltstat` (Laterano Statue) AND wait for BOTH `trap_118_rockfl`
            #    boulder monoliths (6,4) & (6,6) to launch rolling `enemy_1343_ltrock` boulders
            #    straight down cols 4 & 6 across the wooden plank bridges (~11.5s / frame ~355)!
            sess.set_cost(99)
            st_mid = sess.state()
            chars_mid = st_mid.get("characters") or []
            stat_entries = [
                c for c in chars_mid if "trap_117_ltstat" in str(c.get("id") or c.get("char_id") or "")
            ]
            statue_res: dict[str, Any] = {"ok": False}
            try:
                target_stat = (
                    int(stat_entries[0]["instance_uid"])
                    if stat_entries and stat_entries[0].get("instance_uid") is not None
                    else "trap_117_ltstat"
                )
                sr = sess.skill(target_stat, commit=True)
                statue_res = {"target": target_stat, "ok": bool(sr.get("ok", True)), "error": sr.get("error")}
            except Exception as exc:
                statue_res = {"ok": False, "error": str(exc)}

            # 5) Step 135 frames (~4.5s, reaching ~frame 360) so BOTH rolling boulders `enemy_1343_ltrock`
            #    are mid-roll right across the wooden bridges, visibly cracking planks & crushing enemies!
            step_res = sess.step(frames=135, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            if not _png_is_valid(LIVE_PNG):
                raise RuntimeError(f"Invalid PNG: {LIVE_PNG}")

            telem_live = _parse_woodrd_telem(str(sess.lua_eval(LUA_WOODRD_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()
            boulders_live_list = [
                {"id": e.get("id"), "pos": e.get("grid_pos")}
                for e in (st_live.get("enemies") or [])
                if "ltrock" in str(e.get("id") or "")
            ]
            telem_live["boulders"] = len(boulders_live_list)
            telem_live["boulder_positions"] = boulders_live_list

            # Step 60 more frames to track continued boulder bridge-shattering telemetry
            sess.step(frames=60, mode="realtime", include_trace=False)
            telem_post = _parse_woodrd_telem(str(sess.lua_eval(LUA_WOODRD_TELEMETRY)))
            st_post = sess.state()
            boulders_post_list = [
                {"id": e.get("id"), "pos": e.get("grid_pos")}
                for e in (st_post.get("enemies") or [])
                if "ltrock" in str(e.get("id") or "")
            ]
            telem_post["boulders"] = len(boulders_post_list)
            telem_post["boulder_positions"] = boulders_post_list

            pre_modes = telem_pre.get("tile_modes") or {}
            rep_modes = telem_after_repair.get("tile_modes") or {}
            live_modes = telem_live.get("tile_modes") or {}
            post_modes = telem_post.get("tile_modes") or {}
            repaired_tiles = [
                rc for rc, mv in pre_modes.items() if rc in rep_modes and rep_modes[rc] > mv
            ]
            damaged_tiles = [
                rc for rc, mv in rep_modes.items() if rc in post_modes and post_modes[rc] < mv
            ]
            damaged_at_shot = [
                rc for rc, mv in rep_modes.items() if rc in live_modes and live_modes[rc] < mv
            ]

            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            meta = {
                "benchmark_id": "mech_15_woodrd_statue",
                "title": "基准 ⑮ · 空想花庭零宿主木桥损毁修补与倒塌雕像滚石 (act26side · Woodrd & Statues)",
                "subtitle": "零宿主拉特兰大教堂庭院 + tile_woodrd 四态木桥/深坑 + 红色阻挡边 + 倒塌雕像/滚石机关/修桥工具实机联动",
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act26side",
                "mechanics_themes": ["act26side"],
                "images": {
                    "pre": "images/mech_15_woodrd_pre.png",
                    "live": "images/mech_15_woodrd_live.png",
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
                "woodrd_telemetry": {
                    "pre": telem_pre,
                    "after_repair": telem_after_repair,
                    "live_at_shot": telem_live,
                    "post_collapse": telem_post,
                    "repaired_tiles": repaired_tiles,
                    "damaged_at_shot": damaged_at_shot,
                    "damaged_tiles": damaged_tiles,
                    "deployments": {
                        "char_136_hsguma": {"pos": [5, 3], "ok": bool(dep_hoshi.get("ok", True))},
                        "char_151_myrtle": {"pos": [2, 3], "ok": bool(dep_myrtle.get("ok", True))},
                        "char_180_amgoat": {"pos": [4, 7], "ok": bool(dep_amgoat.get("ok", True))},
                        "trap_119_rdrepair": dep_repair,
                    },
                    "triggers": {
                        "trap_117_ltstat": statue_res,
                        "trap_118_rockfl_auto_boulders": len(boulders_live_list),
                    },
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "snippet": (
                    'builder = CustomMapBuilder.from_theme_pack("act26side", mode="standalone", map_size=(12, 8))\n'
                    'builder.apply_theme_mechanics("act26side", level).enable_functional_tile_fallbacks(level)\n'
                    'level.set_functional_tile(5, 5, "tile_woodrd", blackboard={"dynamic": 4.0})\n'
                    'level.set_functional_tile(4, 5, "tile_woodrd", blackboard={"dynamic": 0.0})\n'
                    'level.add_block_edge(4, 4, "LEFT", block_mask=2)\n'
                    'level.add_trap("trap_117_ltstat", 1, 5, direction="UP").add_token_card("trap_119_rdrepair", initial_cnt=6)'
                ),
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(
                f"DONE [15 Woodrd & Statues] ({meta['elapsed_seconds']}s): "
                f"pre(intact={telem_pre.get('intact')},cracked={telem_pre.get('cracked')},broken={telem_pre.get('broken')}) "
                f"repaired={repaired_tiles} damaged={damaged_tiles} "
                f"boulders_live={telem_live.get('boulders')} boulders_post={telem_post.get('boulders')} "
                f"mae={mae_pre_live} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        _cleanup_slot(safe_slot, slot_tmp_dir, keep_warm)
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #15: Zero-donor act26side Destructible Walkway & Statues")
    parser.add_argument("--slot", default="sw_b2", help="Warm worker slot name")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm slot alive after run")
    parser.add_argument("--dry-run", action="store_true", help="Build & validate bundle only")
    args = parser.parse_args(argv)
    run_benchmark(slot=args.slot, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
