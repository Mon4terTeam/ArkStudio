#!/usr/bin/env python3
"""Benchmark #18 — Zero-Donor Dual-Mechanic Mix: `act41side` Overgrown Foliage Grove × `act23side` Yumen Elevated Rampart.

Demonstrates seamless non-conflicting dual-mechanic mix-and-match on a 100% zero-donor 12x8
ancient overgrown citadel arena (`act41side` forest ruins + mounted `act23side` Yumen battlements):
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`, zero donor backdrop)
  - **Wing A (`act41side` 枯荣草毯与树丛)**:
    * Official `env_026_act41side` (`Act41SideManager` + `EnvLineCoverTiles` foliage carpet!)
    * Verbatim `tile_ftplant_road` (melee), `tile_ftplant_roadf` (unbuildable),
      `tile_ftplant_wall` (highland ranged), and `tile_ftstart` bloom nodes
    * Official `trap_218_fttree` verdant vine trees & `trap_219_fttreant` treant saplings
      (linked to `branch_treant_1` -> `enemy_10069_ftlsj`)
  - **Wing B (`act23side` 登临意云梯高台与城防路障)**:
    * Elevated walkable `tile_passable_wall` (`ht=LOWLAND, bt=RANGED`, visually raised `-0.40u`)
      linked by 4 sculpted `tile_stairs` ascent/descent ramps (`GAP-4` flush `UpdateTileHeight`)
    * Official `mapData.blockEdges` sealing parapet edges so enemies climb strictly via stairs
    * Official `trap_097_hstone` golden Yumen fortress monolith roadblocks + `trap_103_ymdgct`
  - Live 30Hz combat deploys Eyjafjalla ON the elevated `tile_passable_wall` parapet while
    Hoshiguma & Myrtle hold the `act41side` `tile_ftplant_road` foliage grove against mixed
    `act23side` Yumen & `act41side` Forest enemy waves!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_18_foliage_yumen.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_18_foliage_yumen.py --slot sw_b1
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
PRE_PNG = IMAGES_DIR / "mech_18_foliage_yumen_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_18_foliage_yumen_live.png"
META_PATH = V2_ROOT / "mech_18_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_18_foliage_yumen"

LUA_FOLIAGE_YUMEN_TELEMETRY = r"""
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Map) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Tile) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Entity) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Unit) end)

local m = CS.Torappu.Battle.Map.instance
local ft_road, ft_roadf, ft_wall, ft_start = 0, 0, 0, 0
local stairs_cnt, pwall_cnt, pwall_elev = 0, 0, 0
if m ~= nil then
    for r = 0, m.height - 1 do
        for c = 0, m.width - 1 do
            local t = m:GetTile(CS.Torappu.GridPosition(r, c))
            if t ~= nil then
                local tk = t.tileKey
                if tk == "tile_ftplant_road" then ft_road = ft_road + 1
                elseif tk == "tile_ftplant_roadf" then ft_roadf = ft_roadf + 1
                elseif tk == "tile_ftplant_wall" then ft_wall = ft_wall + 1
                elseif tk == "tile_ftstart" then ft_start = ft_start + 1
                elseif tk == "tile_stairs" then stairs_cnt = stairs_cnt + 1
                elseif tk == "tile_passable_wall" then
                    pwall_cnt = pwall_cnt + 1
                    local bh = 0
                    pcall(function() bh = tonumber(t.m_baseHeight) or 0 end)
                    if bh > 0.15 then pwall_elev = pwall_elev + 1 end
                end
            end
        end
    end
end

local fttree_cnt, fttreant_cnt, hstone_cnt, ymdgct_cnt = 0, 0, 0, 0
local ops_cnt, enemies_cnt = 0, 0
local units = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Unit))
for i = 0, units.Length - 1 do
    local u = units[i]
    if u ~= nil and u.gameObject.activeInHierarchy then
        local cls = u:GetType().Name
        local tid = ""
        pcall(function() tid = tostring(u.data.templateKey or "") end)
        if tid == "" then pcall(function() tid = tostring(u.data.id or "") end) end
        if string.find(tid, "trap_218_fttree", 1, true) then fttree_cnt = fttree_cnt + 1
        elseif string.find(tid, "trap_219_fttreant", 1, true) then fttreant_cnt = fttreant_cnt + 1
        elseif string.find(tid, "trap_097_hstone", 1, true) then hstone_cnt = hstone_cnt + 1
        elseif string.find(tid, "trap_103_ymdgct", 1, true) then ymdgct_cnt = ymdgct_cnt + 1
        end
        if cls == "Character" then ops_cnt = ops_cnt + 1
        elseif cls == "Enemy" then enemies_cnt = enemies_cnt + 1 end
    end
end

local env_act41 = 0
local trs = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.UnityEngine.Transform))
for i = 0, trs.Length - 1 do
    local nm = string.lower(trs[i].name)
    if string.find(nm, "act41side", 1, true) then
        env_act41 = env_act41 + 1
    end
end

return string.format(
    "FY_TELEM|ft_road=%d|ft_roadf=%d|ft_wall=%d|ft_start=%d|stairs=%d|pwall=%d|pwall_elev=%d|fttree=%d|fttreant=%d|hstone=%d|ymdgct=%d|ops=%d|enemies=%d|env41=%d",
    ft_road, ft_roadf, ft_wall, ft_start, stairs_cnt, pwall_cnt, pwall_elev,
    fttree_cnt, fttreant_cnt, hstone_cnt, ymdgct_cnt, ops_cnt, enemies_cnt, env_act41
)
"""


def _parse_telem(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" in part:
            k, v = part.split("=", 1)
            res[k] = int(v)
    return res


def build_foliage_yumen_level() -> CustomLevelBuilder:
    """Build a structured 12x8 dual-wing arena: West `act41side` foliage grove × East `act23side` Yumen parapet."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_18_foliage_yumen",
        bgm_event="bat_act41side_01",
        initial_cost=80,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=404123,
    )

    # 1. Outer stone rim (row 0, row 7, col 0, col 11)
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")

    # 2. Inner raised sanctuary walls (rows 1..6, cols 1..10)
    level.fill_rect(1, 1, 6, 10, "tile_wall")

    # 3. North & South main combat lanes (row 5 and row 2)
    level.fill_rect(5, 1, 5, 10, "tile_road")
    level.fill_rect(2, 1, 2, 10, "tile_road")

    # --- WING A (Cols 2..5): `act41side` Overgrown Foliage Carpet & Treant Grove ---
    #    Melee buildable foliage tiles on North/South lanes + unbuildable foliage connector + highland perches
    for r, c in [(5, 3), (5, 4), (2, 3), (2, 4)]:
        level.set_functional_tile(r, c, "tile_ftplant_road")
    for r, c in [(5, 5), (2, 5), (4, 4), (3, 4), (4, 5), (3, 5)]:
        level.set_functional_tile(r, c, "tile_ftplant_roadf")
    for r, c in [(4, 3), (3, 3)]:
        level.set_functional_tile(r, c, "tile_ftplant_wall")

    # Floor anchors for sprawling `trap_218_fttree` vine trees & `trap_219_fttreant` treant saplings
    for r, c in [(4, 2), (3, 2), (6, 4), (1, 4), (6, 3), (1, 3)]:
        level.set_tile(r, c, "tile_floor")

    for idx, (r, c) in enumerate([(4, 2), (3, 2), (6, 4), (1, 4)], start=1):
        level.add_trap("trap_218_fttree", r, c, direction="UP", skill_index=0, alias=f"trap_218_fttree#{idx}")
    level.add_trap(
        "trap_219_fttreant",
        6,
        3,
        direction="UP",
        skill_index=0,
        alias="trap_219_fttreant#1",
        extra_bb=[{"key": "branch_id", "value": 0.0, "valueStr": "branch_treant_1"}],
    )
    level.add_trap(
        "trap_219_fttreant",
        1,
        3,
        direction="UP",
        skill_index=0,
        alias="trap_219_fttreant#2",
        extra_bb=[{"key": "branch_id", "value": 0.0, "valueStr": "branch_treant_1"}],
    )
    level.add_branch(
        "branch_treant_1",
        [
            {
                "preDelay": 0.0,
                "actions": [
                    {
                        "actionType": 0,
                        "key": "enemy_10069_ftlsj",
                        "count": 1,
                        "preDelay": 0.0,
                        "interval": 1.0,
                        "routeIndex": 0,
                    }
                ],
            }
        ],
    )

    # --- WING B (Cols 6..9): `act23side` Yumen Elevated Battlement Rampart ---
    #    2x4 elevated walkable parapet `tile_passable_wall` (rows 2..5, cols 7..8) + 4 `tile_stairs` ramps!
    for r in range(2, 6):
        for c in (7, 8):
            level.set_functional_tile(r, c, "tile_passable_wall")
    for r, c in [(5, 9), (2, 9), (5, 6), (2, 6)]:
        level.set_functional_tile(r, c, "tile_stairs")

    # Official `blockEdges` sealing North/South/Side drops of the elevated `tile_passable_wall` deck
    # so enemies climb strictly via the East stairs (5,9)/(2,9) and descend via West stairs (5,6)/(2,6)!
    for c in (7, 8):
        level.add_block_edge(5, c, "UP", block_mask=1)
        level.add_block_edge(2, c, "DOWN", block_mask=1)
    for r in (3, 4):
        level.add_block_edge(r, 7, "LEFT", block_mask=1)
        level.add_block_edge(r, 8, "RIGHT", block_mask=1)

    # Official Yumen traps: glowing golden fortress roadblocks (`trap_097_hstone`) on elevated deck
    # + Yumen fortress controller (`trap_103_ymdgct`) at (0, 0)!
    level.add_trap("trap_097_hstone", 4, 7, direction="UP", skill_index=-1, alias="trap_097_hstone#1")
    level.add_trap("trap_097_hstone", 3, 8, direction="UP", skill_index=-1, alias="trap_097_hstone#2")
    level.add_trap("trap_103_ymdgct", 0, 0, direction="UP", skill_index=-1)

    # 4. Gates: East Red Spawns (5,10) & (2,10) -> West Blue Boxes (5,1) & (2,1)
    level.set_tile(5, 10, "tile_start")
    level.set_tile(2, 10, "tile_start")
    level.set_tile(5, 1, "tile_end")
    level.set_tile(2, 1, "tile_end")

    # 5. Auto-routes + mixed authentic `act23side` Yumen (North) & `act41side` Forest (South) enemies!
    level.auto_routes()
    level.add_enemy_ref("enemy_10069_ftlsj")
    # Route 0 (North): Yumen martial warriors climbing stairs -> parapet -> foliage grove
    level.add_spawn("enemy_1295_ymph", count=3, pre_delay=0.8, interval=1.8, route_index=0)
    level.add_spawn("enemy_1296_ymknif", count=2, pre_delay=2.0, interval=2.2, route_index=0)
    level.add_spawn("enemy_1298_ymmonk", count=2, pre_delay=3.5, interval=2.6, route_index=0)
    # Route 1 (South): Forest vine creatures crossing Yumen parapet -> blooming grove
    level.add_spawn("enemy_10065_ftzlc", count=3, pre_delay=0.8, interval=1.8, route_index=1)
    level.add_spawn("enemy_10066_ftxjl", count=2, pre_delay=2.2, interval=2.2, route_index=1)
    level.add_spawn("enemy_10067_ftsjc", count=2, pre_delay=3.6, interval=2.6, route_index=1)
    return level


def build_foliage_yumen_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `act41side` forest ruin visuals + mounted `act23side` Yumen citadel framing."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act41side", mode="standalone", map_size=(w, h))
        .mount_theme_pack("act23side")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.15, 0.17, 0.14])
        .set_albedo_gain(1.08)
        .apply_theme_mechanics("act41side", level)
        .apply_theme_mechanics("act23side", level)
        .enable_functional_tile_fallbacks(level)
    )

    # West Wing (`act41side` overgrown stone sanctuary props)
    builder.place_prop("s_outworld_stone_dd34cb70f8", 7, 2, theme="act41side", scale=0.88, name="west_ruin_nw")
    builder.place_prop("s_outworld_stone_dd34cb70f8", 0, 2, theme="act41side", scale=0.88, name="west_ruin_sw")
    builder.place_prop("s_outworld_building_wall_3c2055ce0a", 7, 4, theme="act41side", scale=0.85, name="west_wall_n")
    builder.place_prop("s_outworld_stone_41b5e8d477", 0, 4, theme="act41side", scale=0.85, name="west_stone_s")

    # East Wing (`act23side` Yumen fortress battlements & corner walls!)
    builder.place_prop("s_outworld_weiqiang_0a35437ebc", 7, 9, theme="act23side", scale=0.95, name="yumen_corner_ne")
    builder.place_prop("s_outworld_weiqiang_1547d64e5b", 0, 9, theme="act23side", scale=0.95, name="yumen_corner_se")
    builder.place_prop("s_outworld_weiqiang_74a8b5af2b", 7, 7, theme="act23side", scale=1.0, name="yumen_parapet_n1")
    builder.place_prop("s_outworld_weiqiang_74a8b5af2b", 7, 8, theme="act23side", scale=1.0, name="yumen_parapet_n2")
    builder.place_prop("s_outworld_weiqiang_74a8b5af2b", 0, 7, theme="act23side", scale=1.0, name="yumen_parapet_s1")
    builder.place_prop("s_outworld_weiqiang_74a8b5af2b", 0, 8, theme="act23side", scale=1.0, name="yumen_parapet_s2")

    # Balanced sunlit lamps emphasizing the Emerald Grove (West) vs Golden Yumen Parapet (East)
    builder.add_lamp_at_tile(4, 3, color=[0.84, 1.0, 0.72], intensity=1.15, range_=5.2, height=2.1, kind="point", name="grove_glow")
    builder.add_lamp_at_tile(4, 8, color=[1.0, 0.86, 0.56], intensity=1.35, range_=5.4, height=2.2, kind="point", name="yumen_sun_ne")
    builder.add_lamp_at_tile(3, 7, color=[1.0, 0.86, 0.56], intensity=1.20, range_=5.0, height=2.2, kind="point", name="yumen_sun_sw")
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
    level = build_foliage_yumen_level()
    builder = build_foliage_yumen_map(level)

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
        f"[18 Foliage x Yumen] Exported bundle -> {bundle_dir} "
        f"(ftplant={len(level.find_tiles('tile_ftplant_road'))}+{len(level.find_tiles('tile_ftplant_roadf'))}+{len(level.find_tiles('tile_ftplant_wall'))}, "
        f"pwall={len(level.find_tiles('tile_passable_wall'))}, stairs={len(level.find_tiles('tile_stairs'))}, warnings=0)",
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
            stage="custom_mech_18_foliage_yumen",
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

            # Step 15 frames so foliage tiles, trees, elevated Yumen rampart & monoliths settle cleanly on PRE
            sess.step(frames=15, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            if not _png_is_valid(PRE_PNG):
                raise RuntimeError(f"Invalid PNG: {PRE_PNG}")
            telem_pre = _parse_telem(str(sess.lua_eval(LUA_FOLIAGE_YUMEN_TELEMETRY)))

            # Live 30Hz combat:
            # 1) Deploy Eyjafjalla ON elevated `tile_passable_wall (4, 8)` (proving RANGED buildable parapet!)
            # 2) Deploy Hoshiguma & Myrtle ON `act41side` `tile_ftplant_road (5, 4)` & `(2, 4)`!
            sess.set_cost(99)
            dep_amgoat = sess.deploy("char_180_amgoat", 4, 8, direction="right", commit=True)
            dep_hoshi = sess.deploy("char_136_hsguma", 5, 4, direction="right", commit=True)
            dep_myrtle = sess.deploy("char_151_myrtle", 2, 4, direction="right", commit=True)

            # Step 240 frames (~8.0s) so Yumen & Forest enemies ascend East stairs, traverse elevated
            # `tile_passable_wall` past `trap_097_hstone`, descend West stairs, and clash in the foliage grove!
            step_res = sess.step(frames=240, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            if not _png_is_valid(LIVE_PNG):
                raise RuntimeError(f"Invalid PNG: {LIVE_PNG}")

            telem_live = _parse_telem(str(sess.lua_eval(LUA_FOLIAGE_YUMEN_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()

            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            meta = {
                "benchmark_id": "mech_18_foliage_yumen",
                "title": "基准 ⑱ · 枯荣草毯树丛 × 登临意云梯高台城防双机制混搭 (act41side × act23side)",
                "subtitle": "西翼 act41side 枯荣草毯/树丛/树人 + 东翼 act23side 登临意可通行高台/云梯/城防石碑实机混搭",
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act41side",
                "mechanics_themes": ["act41side", "act23side"],
                "images": {
                    "pre": "images/mech_18_foliage_yumen_pre.png",
                    "live": "images/mech_18_foliage_yumen_live.png",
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
                        "char_180_amgoat": {"pos": [4, 8], "tile": "tile_passable_wall", "ok": bool(dep_amgoat.get("ok", True))},
                        "char_136_hsguma": {"pos": [5, 4], "tile": "tile_ftplant_road", "ok": bool(dep_hoshi.get("ok", True))},
                        "char_151_myrtle": {"pos": [2, 4], "tile": "tile_ftplant_road", "ok": bool(dep_myrtle.get("ok", True))},
                    },
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "snippet": (
                    'builder = CustomMapBuilder.from_theme_pack("act41side", mode="standalone", map_size=(12, 8)).mount_theme_pack("act23side")\n'
                    'builder.apply_theme_mechanics("act41side", level).apply_theme_mechanics("act23side", level).enable_functional_tile_fallbacks(level)\n'
                    'level.set_functional_tile(5, 4, "tile_ftplant_road").add_trap("trap_218_fttree", 4, 2)\n'
                    'level.set_functional_tile(4, 8, "tile_passable_wall").set_functional_tile(5, 9, "tile_stairs").add_trap("trap_097_hstone", 4, 7, skill_index=-1)'
                ),
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(
                f"DONE [18 Foliage x Yumen] ({meta['elapsed_seconds']}s): "
                f"ft={telem_pre.get('ft_road')}+{telem_pre.get('ft_roadf')}+{telem_pre.get('ft_wall')}+{telem_pre.get('ft_start')} "
                f"pwall={telem_pre.get('pwall_elev')}/{telem_pre.get('pwall')} stairs={telem_pre.get('stairs')} "
                f"traps(tree={telem_pre.get('fttree')},treant={telem_pre.get('fttreant')},hstone={telem_pre.get('hstone')}) "
                f"env41={telem_live.get('env41')} kills={meta['dual_telemetry']['kill_count']} mae={mae_pre_live} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        _cleanup_slot(safe_slot, slot_tmp_dir, keep_warm)
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #18: act41side Foliage x act23side Yumen Rampart")
    parser.add_argument("--slot", default="sw_b1", help="Warm worker slot name")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm slot alive after run")
    parser.add_argument("--dry-run", action="store_true", help="Build & validate bundle only")
    args = parser.parse_args(argv)
    run_benchmark(slot=args.slot, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
