#!/usr/bin/env python3
"""Benchmark #16 — Zero-Donor `act55side_08` Tundra Trench Warfare (`tile_trench` + `env_048_act55side_trench` + `trap_342_dsjhye` + `trap_341_dsjtzd`).

Demonstrates Act 55 Side (`act55side_08` 时间啊，向前！, ref TL-8) sunken trench warfare on a
100% zero-donor 12x8 frosted tundra fortification arena:
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`, zero donor backdrop)
  - Real `act55side_08` frosted snow/ice tundra slabs (`tile_road`, `base_lowland_z == 0.0`)
    cut by a U-shaped network of recessed sunken **`tile_trench`** channels (`m_baseHeight=-0.40`
    -> C++ `z=+0.40` recessed timber-and-lantern trenches!)
  - Official **`env_048_act55side_trench`** environment system (`tile.stun=5.0`,
    `tile.taunt_level=-1.0`, `attack_speed=100.0`) via `apply_theme_mechanics("act55side_08", level)`
  - Pre-placed **`trap_342_dsjhye`** wooden slatted flip-plate covers spanning most trench tiles
    while leaving exposed open trench segments showing the lantern-lit sunken timber walls,
    plus deployable **`trap_342_dsjhye`** (3 DP) and **`trap_341_dsjtzd`** Trench Bomb (20 DP)
    in player hand!
  - Authentic `act55side` enemies (`enemy_10253_dsjxb`, `enemy_10254_dsjarc`,
    `enemy_10256_dsjsld`, `enemy_10257_dsjtsz`, `enemy_10258_dsjccs`, `enemy_10261_dsjcmd`).
  - Live 30Hz combat deploys ranged operator inside the trench (gaining official trench ASPD
    & taunt-reduction buffs), deploys a flip-plate cover, AND detonates `trap_341_dsjtzd`
    Trench Bomb right in the enemy-filled trench channel!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_16_trench_warfare.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_16_trench_warfare.py --slot sw_b2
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
PRE_PNG = IMAGES_DIR / "mech_16_trench_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_16_trench_live.png"
META_PATH = V2_ROOT / "mech_16_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_16_trench_warfare"

LUA_TRENCH_TELEMETRY = r"""
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Map) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Tile) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Entity) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Unit) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Buff) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Buff.BuffContainer) end)

local m = CS.Torappu.Battle.Map.instance
local trench_cnt, recessed_cnt = 0, 0
if m ~= nil then
    for r = 0, m.height - 1 do
        for c = 0, m.width - 1 do
            local t = m:GetTile(CS.Torappu.GridPosition(r, c))
            if t ~= nil and t.tileKey == "tile_trench" then
                trench_cnt = trench_cnt + 1
                local bh = 0
                pcall(function() bh = tonumber(t.m_baseHeight) or 0 end)
                if bh < -0.1 then recessed_cnt = recessed_cnt + 1 end
            end
        end
    end
end

local flip_cnt, bomb_cnt = 0, 0
local ops_cnt, ops_trench_buff, enemies_cnt, enemies_stun = 0, 0, 0, 0
local units = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Unit))
for i = 0, units.Length - 1 do
    local u = units[i]
    if u ~= nil and u.gameObject.activeInHierarchy then
        local cls = u:GetType().Name
        local tid = ""
        pcall(function() tid = tostring(u.data.templateKey or "") end)
        if tid == "" then pcall(function() tid = tostring(u.data.id or "") end) end
        if string.find(tid, "trap_342_dsjhye", 1, true) then
            flip_cnt = flip_cnt + 1
        elseif string.find(tid, "trap_341_dsjtzd", 1, true) then
            bomb_cnt = bomb_cnt + 1
        end
        local has_trench, has_stun = false, false
        pcall(function()
            local bc = u.buffContainer
            if bc ~= nil and bc.m_buffUidMap ~= nil then
                local e = bc.m_buffUidMap:GetEnumerator()
                while e:MoveNext() do
                    local bf = e.Current.Value
                    if bf ~= nil then
                        local bk = ""
                        pcall(function() bk = string.lower(tostring(bf.templateKey or bf.key or "")) end)
                        if string.find(bk, "trench", 1, true) or string.find(bk, "act55side", 1, true) or string.find(bk, "dsj", 1, true) then
                            has_trench = true
                        end
                        if string.find(bk, "stun", 1, true) then
                            has_stun = true
                        end
                    end
                end
            end
        end)
        if cls == "Character" then
            ops_cnt = ops_cnt + 1
            if has_trench then ops_trench_buff = ops_trench_buff + 1 end
        elseif cls == "Enemy" then
            enemies_cnt = enemies_cnt + 1
            if has_stun then enemies_stun = enemies_stun + 1 end
        end
    end
end

local env_active = 0
local envs = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.UnityEngine.Transform))
for i = 0, envs.Length - 1 do
    local nm = envs[i].name
    if string.find(string.lower(nm), "act55side_trench", 1, true) then
        env_active = env_active + 1
    end
end

return string.format(
    "TRENCH_TELEM|trench=%d|recessed=%d|flips=%d|bombs=%d|ops=%d|ops_trench=%d|enemies=%d|enemies_stun=%d|env=%d",
    trench_cnt, recessed_cnt, flip_cnt, bomb_cnt,
    ops_cnt, ops_trench_buff, enemies_cnt, enemies_stun, env_active
)
"""


def _parse_trench_telem(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        res[k] = int(v)
    return res


def build_trench_level() -> CustomLevelBuilder:
    """Build a structured 12x8 frosted tundra trench bastion (`act55side_08` mechanics)."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_16_trench_warfare",
        bgm_event="bat_act55side_01",
        initial_cost=80,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=405508,
    )

    # 1. Outer frozen tundra rim (row 0, row 7, col 0, col 11)
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")

    # 2. Inner flat glacial tundra battlefield (rows 1..6, cols 1..10) matching TL-8 open field
    level.fill_rect(1, 1, 6, 10, "tile_road")

    # 3. U-shaped Sunken Timber Trench Network (`tile_trench`, buildable=RANGED, walkable=ALL):
    #    - North trench channel: row 5, cols 3..8 (6 cells)
    #    - South trench channel: row 2, cols 3..8 (6 cells)
    #    - West cross-trench spine: (4, 3) & (3, 3) (2 cells)
    trench_cells: list[tuple[int, int]] = (
        [(5, c) for c in range(3, 9)]
        + [(4, 3), (3, 3)]
        + [(2, c) for c in range(3, 9)]
    )
    for r, c in trench_cells:
        level.set_functional_tile(r, c, "tile_trench")

    # 4. Pre-placed `trap_342_dsjhye` wooden slatted flip-plate covers on 11 of 14 trench cells,
    #    leaving (5, 8), (2, 7), (2, 8) uncovered to expose the recessed lantern-lit wooden trench!
    open_trench_cells = {(5, 8), (2, 7), (2, 8)}
    flip_idx = 0
    for r, c in trench_cells:
        if (r, c) in open_trench_cells:
            continue
        flip_idx += 1
        level.add_trap(
            "trap_342_dsjhye",
            r,
            c,
            direction="UP",
            skill_index=-1,
            hidden=False,
            alias=f"trap_342_dsjhye#{flip_idx}",
        )

    # 5. Deployable Trench Warfare cards in player hand (matching TL-8):
    #    - `trap_342_dsjhye` (3 DP): wooden flip-plate cover
    #    - `trap_341_dsjtzd` (20 DP): Trench Bomb (blasts covers & stuns enemies 5s!)
    level.add_token_card("trap_342_dsjhye", initial_cnt=4, skill_index=-1)
    level.add_token_card("trap_341_dsjtzd", initial_cnt=5, skill_index=-1)

    # 6. Gates: East Red Spawns (5, 10) & (2, 10) -> West Blue Boxes (5, 1) & (2, 1)
    level.set_tile(5, 10, "tile_start")
    level.set_tile(2, 10, "tile_start")
    level.set_tile(5, 1, "tile_end")
    level.set_tile(2, 1, "tile_end")

    # 7. Auto-routes (march straight through both trench lanes!) + authentic `act55side` enemies
    level.auto_routes()
    level.add_spawn("enemy_10253_dsjxb", count=4, pre_delay=0.8, interval=1.6, route_index=0)
    level.add_spawn("enemy_10257_dsjtsz", count=2, pre_delay=2.0, interval=2.2, route_index=0)
    level.add_spawn("enemy_10254_dsjarc", count=2, pre_delay=3.2, interval=2.4, route_index=0)
    level.add_spawn("enemy_10253_dsjxb", count=4, pre_delay=0.8, interval=1.6, route_index=1)
    level.add_spawn("enemy_10256_dsjsld", count=2, pre_delay=2.2, interval=2.2, route_index=1)
    level.add_spawn("enemy_10258_dsjccs", count=2, pre_delay=3.6, interval=2.4, route_index=1)
    return level


def build_trench_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `act55side_08` frosted tundra fortification visuals + `env_048_act55side_trench`."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act55side_08", mode="standalone", map_size=(w, h))
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.16, 0.20, 0.25])
        .set_albedo_gain(1.08)
        .apply_theme_mechanics("act55side_08", level)
        # Keep outer perimeter purely frosted tundra stone/snow slabs (zero accidental trench meshes
        # on tile_forbidden, matching TL-8 vanilla perimeter parity!)
        .fill_tile_key(
            "tile_forbidden",
            brush_ids=[
                "s_playground_low_4c5ae6ede2",
                "s_playground_low_704022421f",
                "s_playground_low_096abaa076",
                "s_playground_low_4a9f9973ea",
            ],
            hide_base_surface=True,
        )
        # Bind act55side_08's native TL-8 lantern-lit timber tundra trench walls (size_z=0.41,
        # typical_z_offset=-0.3982 -> rim sits flush at z=0.0 while recessed floor sits at z=+0.40!)
        .fill_tile_key(
            "tile_trench",
            brush_ids=["s_playground_low_b9b38d8d64", "s_playground_low_c0fcbcc7cb"],
            hide_base_surface=True,
            hide_base_cell=True,
        )
        .enable_functional_tile_fallbacks(level)
    )

    # Authentic `act55side_08` tundra perimeter framing (snow boulders, timber fences, crates, field lamps)
    for rr, rc, prop_id, rname in [
        (7, 1, "s_outworld_rock_ac99558f0c", "tundra_rock_nw"),
        (7, 10, "s_outworld_rock_0a1d330d23", "tundra_rock_ne"),
        (0, 1, "s_outworld_rock_0a1d330d23", "tundra_rock_sw"),
        (0, 10, "s_outworld_rock_ac99558f0c", "tundra_rock_se"),
    ]:
        builder.place_prop(prop_id, rr, rc, theme="act55side_08", scale=0.95, name=rname)

    builder.place_prop("s_outworld_lan_87b67bf557", 7, 4, theme="act55side_08", offset=(0.0, 0.1, 0.0), scale=1.0, name="fence_n1")
    builder.place_prop("s_outworld_lan_87b67bf557", 7, 7, theme="act55side_08", offset=(0.0, 0.1, 0.0), scale=1.0, name="fence_n2")
    builder.place_prop("s_outworld_cube_66db34b8d5", 0, 4, theme="act55side_08", scale=0.95, name="crate_s1")
    builder.place_prop("s_outworld_cube_c6f483cce5", 0, 8, theme="act55side_08", scale=0.90, name="crate_s2")
    builder.place_prop("s_outworld_plant_flower_6a3487a46e", 7, 3, theme="act55side_08", scale=0.85, name="flora_nw")
    builder.place_prop("s_outworld_plant_flower_6a3487a46e", 7, 8, theme="act55side_08", scale=0.85, name="flora_ne")
    builder.place_prop("s_outworld_plant_grass_1759a9b11f", 0, 6, theme="act55side_08", scale=0.90, name="grass_s")

    # Warm tundra field lamps framing the trench approaches
    for lr, lc, pname, lname in [
        (6, 1, "lamp_prop_nw", "field_lamp_nw"),
        (6, 10, "lamp_prop_ne", "field_lamp_ne"),
        (1, 1, "lamp_prop_sw", "field_lamp_sw"),
        (1, 10, "lamp_prop_se", "field_lamp_se"),
    ]:
        builder.place_prop("s_outworld_deng_73b2d7beea", lr, lc, theme="act55side_08", scale=0.92, name=pname)
        builder.add_lamp_at_tile(
            lr,
            lc,
            color=[1.0, 0.86, 0.62],
            intensity=1.20,
            range_=4.8,
            height=1.5,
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
    level = build_trench_level()
    builder = build_trench_map(level)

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
        f"[16 Trench Warfare] Exported bundle -> {bundle_dir} "
        f"(trench_tiles={len(level.find_tiles('tile_trench'))}, warnings=0)",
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
            stage="custom_mech_16_trench_warfare",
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

            # Step 15 frames so sunken tile_trench + trap_342_dsjhye flip-plates settle cleanly on PRE
            sess.step(frames=15, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            if not _png_is_valid(PRE_PNG):
                raise RuntimeError(f"Invalid PNG: {PRE_PNG}")
            telem_pre = _parse_trench_telem(str(sess.lua_eval(LUA_TRENCH_TELEMETRY)))

            # Live 30Hz combat:
            # 1) Deploy ranged operator directly onto `tile_trench` (4, 3) (gaining official
            #    env_048_act55side_trench ASPD +100 & taunt -1 buff!) + melee blockers at trench exits!
            sess.set_cost(99)
            dep_amgoat = sess.deploy("char_180_amgoat", 4, 3, direction="right", commit=True)
            dep_hoshi = sess.deploy("char_136_hsguma", 5, 2, direction="right", commit=True)
            dep_myrtle = sess.deploy("char_151_myrtle", 2, 2, direction="right", commit=True)

            # 2) Deploy extra `trap_342_dsjhye` flip-plate cover onto open South Trench (2, 7)
            dep_flip: dict[str, Any] = {"ok": False}
            try:
                bt_fl = sess.buildable_tiles("trap_342_dsjhye").get("tiles") or []
                bt_set = {(int(t["row"]), int(t["col"])) for t in bt_fl}
                fl_pos = (2, 7) if (2, 7) in bt_set else (sorted(bt_set)[0] if bt_set else None)
                if fl_pos is not None:
                    res_fl = sess.deploy("trap_342_dsjhye", fl_pos[0], fl_pos[1], direction="up", commit=True)
                    dep_flip = {"pos": list(fl_pos), "ok": bool(res_fl.get("ok", True)), "buildable_cnt": len(bt_set)}
                else:
                    dep_flip = {"ok": False, "error": "no_buildable_tile", "buildable_cnt": 0}
            except Exception as exc:
                dep_flip = {"ok": False, "error": str(exc)}

            # 3) Step 210 frames (~7.0s) so act55side enemies march deep into both trench channels!
            sess.step(frames=210, mode="realtime", include_trace=False)
            telem_mid = _parse_trench_telem(str(sess.lua_eval(LUA_TRENCH_TELEMETRY)))

            # 4) Deploy `trap_341_dsjtzd` Trench Bomb right onto the advancing enemy column in the North Trench!
            sess.set_cost(99)
            dep_bomb: dict[str, Any] = {"ok": False}
            try:
                bt_bm = sess.buildable_tiles("trap_341_dsjtzd").get("tiles") or []
                bt_set = {(int(t["row"]), int(t["col"])) for t in bt_bm}
                bm_pos = None
                for cand in [(5, 7), (5, 6), (5, 8), (5, 5), (2, 7), (2, 6), (2, 8)]:
                    if cand in bt_set:
                        bm_pos = cand
                        break
                if bm_pos is None and bt_set:
                    bm_pos = sorted(bt_set)[0]
                if bm_pos is not None:
                    res_bm = sess.deploy("trap_341_dsjtzd", bm_pos[0], bm_pos[1], direction="right", commit=True)
                    dep_bomb = {"pos": list(bm_pos), "ok": bool(res_bm.get("ok", True)), "buildable_cnt": len(bt_set)}
                else:
                    dep_bomb = {"ok": False, "error": "no_buildable_tile", "buildable_cnt": 0}
            except Exception as exc:
                dep_bomb = {"ok": False, "error": str(exc)}

            # 5) Step 75 frames (~2.5s) so Trench Bomb arms/detonates right inside the enemy-filled trench
            #    while Eyjafjalla (ASPD+100 in trench!) and Hoshiguma engage!
            step_res = sess.step(frames=75, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            if not _png_is_valid(LIVE_PNG):
                raise RuntimeError(f"Invalid PNG: {LIVE_PNG}")

            telem_live = _parse_trench_telem(str(sess.lua_eval(LUA_TRENCH_TELEMETRY)))
            # Step 60 more frames to verify post-blast flip-plate delta & stun propagation
            sess.step(frames=60, mode="realtime", include_trace=False)
            telem_post = _parse_trench_telem(str(sess.lua_eval(LUA_TRENCH_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()

            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            meta = {
                "benchmark_id": "mech_16_trench_warfare",
                "title": "基准 ⑯ · 时间啊向前零宿主冻土堑壕战与爆破翻板 (act55side_08 · Trench Warfare)",
                "subtitle": "零宿主冰原冻土防线 + tile_trench 下沉木壁堑壕 + env_048_act55side_trench + 翻板掩体与爆破装置实机联动",
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act55side_08",
                "mechanics_themes": ["act55side_08"],
                "images": {
                    "pre": "images/mech_16_trench_pre.png",
                    "live": "images/mech_16_trench_live.png",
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
                "trench_telemetry": {
                    "pre": telem_pre,
                    "mid_before_bomb": telem_mid,
                    "live_at_shot": telem_live,
                    "post_blast": telem_post,
                    "deployments": {
                        "char_180_amgoat": {"pos": [4, 3], "tile": "tile_trench", "ok": bool(dep_amgoat.get("ok", True))},
                        "char_136_hsguma": {"pos": [5, 2], "ok": bool(dep_hoshi.get("ok", True))},
                        "char_151_myrtle": {"pos": [2, 2], "ok": bool(dep_myrtle.get("ok", True))},
                        "trap_342_dsjhye": dep_flip,
                        "trap_341_dsjtzd": dep_bomb,
                    },
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "snippet": (
                    'builder = CustomMapBuilder.from_theme_pack("act55side_08", mode="standalone", map_size=(12, 8))\n'
                    'builder.apply_theme_mechanics("act55side_08", level).enable_functional_tile_fallbacks(level)\n'
                    'level.set_functional_tile(5, 5, "tile_trench")\n'
                    'level.add_trap("trap_342_dsjhye", 5, 5, direction="UP", skill_index=-1)\n'
                    'level.add_token_card("trap_341_dsjtzd", initial_cnt=5, skill_index=-1)'
                ),
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(
                f"DONE [16 Trench Warfare] ({meta['elapsed_seconds']}s): "
                f"trench={telem_pre.get('trench')} recessed={telem_pre.get('recessed')} "
                f"flips={telem_pre.get('flips')}->{telem_mid.get('flips')}->{telem_post.get('flips')} "
                f"ops_trench={telem_live.get('ops_trench')}/{telem_live.get('ops')} "
                f"stun={telem_live.get('enemies_stun')}/{telem_post.get('enemies_stun')} "
                f"mae={mae_pre_live} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        _cleanup_slot(safe_slot, slot_tmp_dir, keep_warm)
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #16: Zero-donor act55side_08 Trench Warfare")
    parser.add_argument("--slot", default="sw_b2", help="Warm worker slot name")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm slot alive after run")
    parser.add_argument("--dry-run", action="store_true", help="Build & validate bundle only")
    args = parser.parse_args(argv)
    run_benchmark(slot=args.slot, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
