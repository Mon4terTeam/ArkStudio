#!/usr/bin/env python3
"""Benchmark #13 — Zero-Donor `act16d5` Yin-Yang Polarity Ink Courtyard (`晦明之印` + `朝暮之印` + `trap_026_inverter`).

Demonstrates Who Is Real (`act16d5` 画中人) Yin-Yang polarity mechanics running on a 100% zero-donor
12x8 sunlit Yan ink-wash courtyard arena (`act16d5` ink-stone tiles + Yan pavilions/lanterns/bridges):
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`, zero donor backdrop)
  - Symmetrical **晦 (Yin, `dynamic=0.0`)** & **明 (Yang, `dynamic=1.0`)** `tile_yinyang_road` and
    `tile_yinyang_wall` seals across North/South lanes & central elevated courtyard, linked by
    `tile_yinyang_switch` (`朝暮之印`) enemy polarity-flipping gates!
  - Deployable **`trap_026_inverter` (改良型二踢脚)** firecracker token in player hand + authentic
    `act16d5` dual-polarity ink enemies (`enemy_1123_spsbr`/`_0`, `enemy_1122_sphond`/`_0`,
    `enemy_1126_spslme`/`_0`, `enemy_1125_spshld`, `enemy_1129_spklr`)!
  - Live 30Hz combat deploys operators onto Yin & Yang seals (showing authentic polarity aura rings &
    buffs) AND detonates `trap_026_inverter` on the center seal to flip tile & unit polarity mid-battle!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_13_yinyang_ink.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_13_yinyang_ink.py --slot sw_b3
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
PRE_PNG = IMAGES_DIR / "mech_13_yinyang_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_13_yinyang_live.png"
META_PATH = V2_ROOT / "mech_13_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_13_yinyang_ink"

# Official WR-8/WR-9/WR-10 blackboard keys for tile_yinyang_road & tile_yinyang_wall
# dynamic=0.0 -> 晦 (Yin / dark), dynamic=1.0 -> 明 (Yang / bright)
YINYANG_YIN_BB: dict[str, float] = {
    "dynamic": 0.0,
    "buff_yinyang[same].atk_scale": 0.6,
    "buff_yinyang[diff].atk_scale": 1.4,
}
YINYANG_YANG_BB: dict[str, float] = {
    "dynamic": 1.0,
    "buff_yinyang[same].atk_scale": 0.6,
    "buff_yinyang[diff].atk_scale": 1.4,
}

LUA_YINYANG_TELEMETRY = r"""
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Map) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Tile) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.DynamicBuffTile) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Entity) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Unit) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Buff) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Buff.BuffContainer) end)

local m = CS.Torappu.Battle.Map.instance
local yin_tiles, yang_tiles, switch_tiles = 0, 0, 0
local tile_modes = {}
if m ~= nil then
    for r = 0, m.height - 1 do
        for c = 0, m.width - 1 do
            local t = m:GetTile(CS.Torappu.GridPosition(r, c))
            if t ~= nil then
                local tk = t.tileKey
                if tk == "tile_yinyang_road" or tk == "tile_yinyang_wall" then
                    local mode = -1
                    pcall(function() mode = tonumber(t.modeIndex) or -1 end)
                    if mode == -1 then pcall(function() mode = tonumber(t._modeIndex) or -1 end) end
                    if mode == 0 then yin_tiles = yin_tiles + 1
                    elseif mode == 1 then yang_tiles = yang_tiles + 1 end
                    tile_modes[#tile_modes + 1] = string.format("%d,%d:%d", r, c, mode)
                elseif tk == "tile_yinyang_switch" then
                    switch_tiles = switch_tiles + 1
                end
            end
        end
    end
end

local ops_with_yy, enemies_with_yy = 0, 0
local total_ops, total_enemies = 0, 0
local units = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Unit))
for i = 0, units.Length - 1 do
    local u = units[i]
    if u ~= nil and u.gameObject.activeInHierarchy then
        local cls = u:GetType().Name
        local has_yy = false
        pcall(function()
            local bc = u.buffContainer
            if bc ~= nil and bc.m_buffUidMap ~= nil then
                local e = bc.m_buffUidMap:GetEnumerator()
                while e:MoveNext() do
                    local bf = e.Current.Value
                    if bf ~= nil then
                        local bk = ""
                        pcall(function() bk = string.lower(tostring(bf.templateKey or bf.key or "")) end)
                        if string.find(bk, "yinyang") or string.find(bk, "ming") or string.find(bk, "hui") or string.find(bk, "inverter") then
                            has_yy = true
                        end
                    end
                end
            end
        end)
        if cls == "Character" then
            total_ops = total_ops + 1
            if has_yy then ops_with_yy = ops_with_yy + 1 end
        elseif cls == "Enemy" then
            total_enemies = total_enemies + 1
            if has_yy then enemies_with_yy = enemies_with_yy + 1 end
        end
    end
end

return string.format(
    "YY_TELEM|yin=%d|yang=%d|switch=%d|ops=%d|ops_yy=%d|enemies=%d|enemies_yy=%d|modes=%s",
    yin_tiles, yang_tiles, switch_tiles,
    total_ops, ops_with_yy, total_enemies, enemies_with_yy,
    table.concat(tile_modes, ";")
)
"""


def _parse_yinyang_telem(raw: str) -> dict[str, Any]:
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
        else:
            res[k] = int(v)
    return res


def build_yinyang_level() -> CustomLevelBuilder:
    """Build a structured 12x8 Yin-Yang Polarity ink courtyard arena."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_13_yinyang_ink",
        bgm_event="bat_act16d5_01",
        initial_cost=75,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=401605,
    )

    # 1. Outer courtyard border (row 0, row 7, col 0, col 11)
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")

    # 2. Inner raised ink courtyard core (rows 1..6, cols 1..10)
    level.fill_rect(1, 1, 6, 10, "tile_wall")

    # 3. North & South combat lanes (row 5 and row 2) + central cross-bridge (col 5, rows 2..5)
    level.fill_rect(5, 1, 5, 10, "tile_road")
    level.fill_rect(2, 1, 2, 10, "tile_road")
    level.fill_rect(2, 5, 5, 5, "tile_road")

    # 4. Symmetrical Yin (晦 dynamic=0) & Yang (明 dynamic=1) Ground Seals (`tile_yinyang_road`)
    #    North lane: (5,8) Switch -> (5,6) Yang -> (5,5) Yin -> (5,3) Yin
    #    South lane: (2,7) Yin -> (2,5) Switch -> (2,3) Yang
    #    Center cross: (4,5) Yang, (3,5) Yin (prime blast center for trap_026_inverter!)
    level.set_functional_tile(5, 6, "tile_yinyang_road", blackboard=YINYANG_YANG_BB)
    level.set_functional_tile(5, 5, "tile_yinyang_road", blackboard=YINYANG_YIN_BB)
    level.set_functional_tile(5, 3, "tile_yinyang_road", blackboard=YINYANG_YIN_BB)
    level.set_functional_tile(4, 5, "tile_yinyang_road", blackboard=YINYANG_YANG_BB)
    level.set_functional_tile(3, 5, "tile_yinyang_road", blackboard=YINYANG_YIN_BB)
    level.set_functional_tile(2, 7, "tile_yinyang_road", blackboard=YINYANG_YIN_BB)
    level.set_functional_tile(2, 3, "tile_yinyang_road", blackboard=YINYANG_YANG_BB)

    # 5. Polarity-Flipper Gates (`tile_yinyang_switch` 朝暮之印)
    #    - North lane has switch at (5,8) so incoming Yang ink enemies flip to Yin BEFORE reaching (5,5)/(5,3)!
    #    - South lane keeps enemies Yang through (2,7) then flips at (2,5) -> creates live dual-polarity contrast!
    level.set_functional_tile(5, 8, "tile_yinyang_switch")
    level.set_functional_tile(2, 5, "tile_yinyang_switch")

    # 6. Elevated Yin & Yang Ranged Perches (`tile_yinyang_wall`) flanking the cross-courtyard
    level.set_functional_tile(4, 4, "tile_yinyang_wall", blackboard=YINYANG_YIN_BB)
    level.set_functional_tile(4, 6, "tile_yinyang_wall", blackboard=YINYANG_YANG_BB)
    level.set_functional_tile(3, 4, "tile_yinyang_wall", blackboard=YINYANG_YANG_BB)
    level.set_functional_tile(3, 6, "tile_yinyang_wall", blackboard=YINYANG_YIN_BB)
    level.set_functional_tile(6, 5, "tile_yinyang_wall", blackboard=YINYANG_YANG_BB)
    level.set_functional_tile(1, 5, "tile_yinyang_wall", blackboard=YINYANG_YIN_BB)

    # 7. Gates: East Red Spawns (5,10) & (2,10) -> West Blue Boxes (5,1) & (2,1)
    level.set_tile(5, 10, "tile_start")
    level.set_tile(2, 10, "tile_start")
    level.set_tile(5, 1, "tile_end")
    level.set_tile(2, 1, "tile_end")

    # 8. Official act16d5 Deployable Firecracker Polarity Inverter (`trap_026_inverter`, 改良型二踢脚)
    level.add_token_card("trap_026_inverter", initial_cnt=6, skill_index=0, alias="trap_026_inverter#1")

    # 9. Auto-routes + verified live enemy_database.json act16d5 ink enemies (default Yang 1.0;
    #    Route 0 crosses `tile_yinyang_switch` at (5,8) flipping them live to Yin 0.0!)
    level.auto_routes()
    level.add_spawn("enemy_1123_spsbr", count=3, pre_delay=1.2, interval=2.0, route_index=0)
    level.add_spawn("enemy_1122_sphond", count=3, pre_delay=2.0, interval=1.8, route_index=0)
    level.add_spawn("enemy_1125_spshld", count=2, pre_delay=4.0, interval=2.6, route_index=0)
    level.add_spawn("enemy_1123_spsbr", count=3, pre_delay=1.2, interval=2.0, route_index=1)
    level.add_spawn("enemy_1124_spbow", count=2, pre_delay=2.4, interval=2.2, route_index=1)
    level.add_spawn("enemy_1126_spslme", count=3, pre_delay=3.6, interval=2.0, route_index=1)
    level.add_spawn("enemy_1127_sptrkg", count=1, pre_delay=5.0, interval=3.0, route_index=1)
    return level


def build_yinyang_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `act16d5` Yan ink-wash courtyard visuals + Yin-Yang mechanics."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act16d5", mode="standalone", map_size=(w, h))
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.19, 0.21, 0.24])
        .set_albedo_gain(1.06)
        .apply_theme_mechanics("act16d5", level)
        .enable_functional_tile_fallbacks(level)
    )

    # Frame the ink-wash courtyard cleanly with official act16d5 pavilions, lanterns & trees
    builder.place_prop(
        "s_outworld_building_30b6489676", 7, 2, theme="act16d5", offset=(0.0, 0.15, 0.0), scale=0.72, name="nw_pavilion"
    )
    builder.place_prop(
        "s_outworld_building_2a7493ed5b", 7, 9, theme="act16d5", offset=(0.0, 0.15, 0.0), scale=0.68, name="ne_pavilion"
    )
    builder.place_prop(
        "s_outworld_deng_0ae658c051", 6, 3, theme="act16d5", offset=(0.0, 0.0, 0.0), scale=0.95, name="north_lantern_w"
    )
    builder.place_prop(
        "s_outworld_deng_5fd865d5e3", 6, 8, theme="act16d5", offset=(0.0, 0.0, 0.0), scale=0.95, name="north_lantern_e"
    )
    builder.place_prop(
        "s_outworld_deng_cb87268ae2", 1, 3, theme="act16d5", offset=(0.0, 0.0, 0.0), scale=0.95, name="south_lantern_w"
    )
    builder.place_prop(
        "s_outworld_deng_0ae658c051", 1, 8, theme="act16d5", offset=(0.0, 0.0, 0.0), scale=0.95, name="south_lantern_e"
    )
    builder.place_prop(
        "s_outworld_tree_c89b2a96b9", 0, 2, theme="act16d5", offset=(0.0, -0.05, 0.0), scale=0.92, name="sw_ink_tree"
    )
    builder.place_prop(
        "s_outworld_tree_c89b2a96b9", 0, 9, theme="act16d5", offset=(0.0, -0.05, 0.0), scale=0.92, name="se_ink_tree"
    )
    # Warm subtle lantern point lights matching the 4 courtyard stone lamps
    for lr, lc, lname in [
        (6, 3, "lamp_nw"),
        (6, 8, "lamp_ne"),
        (1, 3, "lamp_sw"),
        (1, 8, "lamp_se"),
    ]:
        builder.add_lamp_at_tile(
            lr, lc, color=[1.0, 0.84, 0.56], intensity=1.25, range_=4.8, height=1.8, kind="point", name=lname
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
    for d in range(96, 240):
        if not Path(f"/tmp/.X{d}-lock").exists() and not Path(f"/tmp/.X11-unix/X{d}").exists():
            return f":{d}"
    return "auto"


def run_benchmark(
    *,
    slot: str = "sw_b3",
    keep_warm: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    t0 = time.monotonic()
    level = build_yinyang_level()
    builder = build_yinyang_map(level)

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
        f"[13 Yin-Yang Ink] Exported bundle -> {bundle_dir} "
        f"(yinyang tiles={len(level.find_tiles('tile_yinyang_road'))}+{len(level.find_tiles('tile_yinyang_wall'))}+"
        f"{len(level.find_tiles('tile_yinyang_switch'))}, warnings=0)",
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
            stage="custom_mech_13_yinyang_ink",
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

            # Step 15 frames so native Yin/Yang ink seal particle rings render crisply on PRE
            sess.step(frames=15, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            if not _png_is_valid(PRE_PNG):
                raise RuntimeError(f"Invalid PNG: {PRE_PNG}")
            telem_pre = _parse_yinyang_telem(str(sess.lua_eval(LUA_YINYANG_TELEMETRY)))

            # Live 30Hz combat:
            # 1) Deploy operators directly on Yin & Yang seals so polarity aura rings appear!
            sess.set_cost(99)
            dep_hoshi = sess.deploy("char_136_hsguma", 5, 3, direction="right", commit=True)   # Yin ground seal
            dep_myrtle = sess.deploy("char_151_myrtle", 2, 3, direction="right", commit=True)  # Yang ground seal
            dep_amgoat = sess.deploy("char_180_amgoat", 4, 6, direction="right", commit=True)  # Yang highland seal

            # 2) Step 165 frames (5.5s realtime) so ink enemies march through switch gates & engage!
            sess.step(frames=165, mode="realtime", include_trace=False)
            telem_mid = _parse_yinyang_telem(str(sess.lua_eval(LUA_YINYANG_TELEMETRY)))

            # 3) Deploy `trap_026_inverter` (改良型二踢脚) on central Yin-Yang seal (4, 5) to trigger
            #    polarity-inversion blast flipping adjacent Yin/Yang tiles & combat units!
            dep_inv: dict[str, Any] = {"ok": False}
            try:
                bt_inv = sess.buildable_tiles("trap_026_inverter").get("tiles") or []
                bt_set = {(int(t["row"]), int(t["col"])) for t in bt_inv}
                inv_pos = None
                for cand in [(4, 5), (3, 5), (5, 5), (2, 5), (5, 7), (2, 7)]:
                    if cand in bt_set:
                        inv_pos = cand
                        break
                if inv_pos is None and bt_set:
                    inv_pos = sorted(bt_set)[0]
                if inv_pos is not None:
                    res_inv = sess.deploy("trap_026_inverter", inv_pos[0], inv_pos[1], direction="right", commit=True)
                    dep_inv = {
                        "pos": list(inv_pos),
                        "ok": bool(res_inv.get("ok", True)),
                        "buildable_cnt": len(bt_set),
                    }
                else:
                    dep_inv = {"ok": False, "error": "no_buildable_tile", "buildable_cnt": 0}
            except Exception as exc:
                dep_inv = {"ok": False, "error": str(exc)}

            # Step 24 frames (~0.8s) to capture mid-blast / freshly flipped Yin-Yang tiles & ink combat!
            step_res = sess.step(frames=24, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            if not _png_is_valid(LIVE_PNG):
                raise RuntimeError(f"Invalid PNG: {LIVE_PNG}")

            telem_live = _parse_yinyang_telem(str(sess.lua_eval(LUA_YINYANG_TELEMETRY)))
            # Step 45 more frames to verify post-detonation polarity flip count if firecracker has short fuse
            sess.step(frames=45, mode="realtime", include_trace=False)
            telem_post = _parse_yinyang_telem(str(sess.lua_eval(LUA_YINYANG_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()

            pre_modes = telem_pre.get("tile_modes") or {}
            post_modes = telem_post.get("tile_modes") or {}
            flipped_tiles = [
                rc for rc, mv in pre_modes.items() if rc in post_modes and post_modes[rc] != mv
            ]

            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            meta = {
                "benchmark_id": "mech_13_yinyang_ink",
                "title": "基准 ⑬ · 画中人零宿主晦明之印与二踢脚极性反转 (act16d5 · Yin-Yang Polarity)",
                "subtitle": "零宿主水墨庭院 + 晦/明双态地格与高台 + 朝暮之印敌军翻转 + 改良型二踢脚实机引爆翻转",
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act16d5",
                "mechanics_themes": ["act16d5"],
                "images": {
                    "pre": "images/mech_13_yinyang_pre.png",
                    "live": "images/mech_13_yinyang_live.png",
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
                "yinyang_telemetry": {
                    "pre": telem_pre,
                    "mid_before_inverter": telem_mid,
                    "live_at_shot": telem_live,
                    "post_detonation": telem_post,
                    "flipped_tiles": flipped_tiles,
                    "flipped_count": len(flipped_tiles),
                    "deployments": {
                        "char_136_hsguma": {"pos": [5, 3], "seal": "yin", "ok": bool(dep_hoshi.get("ok", True))},
                        "char_151_myrtle": {"pos": [2, 3], "seal": "yang", "ok": bool(dep_myrtle.get("ok", True))},
                        "char_180_amgoat": {"pos": [4, 6], "seal": "yang", "ok": bool(dep_amgoat.get("ok", True))},
                        "trap_026_inverter": dep_inv,
                    },
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "snippet": (
                    'builder = CustomMapBuilder.from_theme_pack("act16d5", mode="standalone", map_size=(12, 8))\n'
                    'builder.apply_theme_mechanics("act16d5", level).enable_functional_tile_fallbacks(level)\n'
                    'level.set_functional_tile(5, 3, "tile_yinyang_road", blackboard=YINYANG_YIN_BB)\n'
                    'level.set_functional_tile(2, 3, "tile_yinyang_road", blackboard=YINYANG_YANG_BB)\n'
                    'level.set_functional_tile(5, 6, "tile_yinyang_switch")\n'
                    'level.add_token_card("trap_026_inverter", initial_cnt=6)'
                ),
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(
                f"DONE [13 Yin-Yang Ink] ({meta['elapsed_seconds']}s): "
                f"yin={telem_pre.get('yin')} yang={telem_pre.get('yang')} sw={telem_pre.get('switch')} "
                f"ops_yy={telem_live.get('ops_yy')}/{telem_live.get('ops')} "
                f"enemies_yy={telem_live.get('enemies_yy')}/{telem_live.get('enemies')} "
                f"flipped={len(flipped_tiles)} mae={mae_pre_live} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        _cleanup_slot(safe_slot, slot_tmp_dir, keep_warm)
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #13: Zero-donor act16d5 Yin-Yang Polarity")
    parser.add_argument("--slot", default="sw_b3", help="Warm worker slot name")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm slot alive after run")
    parser.add_argument("--dry-run", action="store_true", help="Build & validate bundle only")
    args = parser.parse_args(argv)
    run_benchmark(slot=args.slot, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
