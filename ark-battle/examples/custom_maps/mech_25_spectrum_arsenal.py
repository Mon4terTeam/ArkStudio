#!/usr/bin/env python3
"""Benchmark #25 — Zero-Donor Dual-Mechanic Mix: `main_16` Dynamic Spectral Contamination × `act28side`/`act37side` Waste-Heat Vents & Arsenal Command Platforms.

Demonstrates an industrial heavy-manufacturing dual-mechanic arena on a 100% zero-donor 12x8
Ursus/Victoria factory deck (`main_16` industrial foundry + mounted `act28side` & `act37side` gear):
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`, zero donor backdrop)
  - **Wing A (`main_16` 反常光谱动态污染)**:
    * Official `env_v066_mainline16_ctrl` + `env_gbuff_new: mainline16_enemy_target_free`
    * Verbatim `tile_pollution_roadf` + `trap_270_spawnp` (Contamination Spawner Core linked to
      `mcreep_route` -> `enemy_3010_mcreep`) + `trap_271_fowstn` (lowland spread crystals) +
      `trap_272_nomstn` (highland node pylons)!
  - **Wing B (`act28side` / `act37side` 废热喷口与军工厂指令平台)**:
    * Official `act28side` **`trap_124_eradio`** Blacksteel Waste-Heat Radiant Vents blasting
      blazing golden-orange thermal beams straight across the industrial lanes (`cv7_vanilla.png`)!
    * Official `act37side` **`trap_184_vtarsn`** Victoria Arsenal Command Platforms (`◇25`
      mechanical gear decks, `go8_vanilla.png`) activated live in 30Hz combat!
  - Live 30Hz combat pits Chapter 16 Ursus troopers (`uashld`, `uacann`, `uaghst`, `mcreep`) and
    Blacksteel/Victoria soldiers (`esabr`, `esheld`, `vtswd`, `vtshld`) across dynamic spectral
    contamination, blazing thermal vent beams, and an activated arsenal command deck!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_25_spectrum_arsenal.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_25_spectrum_arsenal.py --slot sw_b1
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
PRE_PNG = IMAGES_DIR / "mech_25_spectrum_arsenal_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_25_spectrum_arsenal_live.png"
META_PATH = V2_ROOT / "mech_25_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_25_spectrum_arsenal"

LUA_SPECTRUM_ARSENAL_TELEMETRY = r"""
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Map) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Tile) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Entity) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Unit) end)

local m = CS.Torappu.Battle.Map.instance
local poll_tiles = 0
if m ~= nil then
    for r = 0, m.height - 1 do
        for c = 0, m.width - 1 do
            local t = m:GetTile(CS.Torappu.GridPosition(r, c))
            if t ~= nil and t.tileKey == "tile_pollution_roadf" then
                poll_tiles = poll_tiles + 1
            end
        end
    end
end

local spawnp, fowstn, nomstn, eradio, vtarsn = 0, 0, 0, 0, 0
local mcreep_cnt, ops_cnt, enemies_cnt = 0, 0, 0
local mcreep_pos = {}
local units = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Unit))
for i = 0, units.Length - 1 do
    local u = units[i]
    if u ~= nil and u.gameObject.activeInHierarchy then
        local cls = u:GetType().Name
        local tid = ""
        pcall(function() if u.data.key ~= nil then tid = tostring(u.data.key) end end)
        if tid == "" then pcall(function() if u.data.templateKey ~= nil then tid = tostring(u.data.templateKey) end end) end
        if tid == "" then pcall(function() if u.data.id ~= nil then tid = tostring(u.data.id) end end) end
        if string.find(tid, "trap_270_spawnp", 1, true) then spawnp = spawnp + 1
        elseif string.find(tid, "trap_271_fowstn", 1, true) then fowstn = fowstn + 1
        elseif string.find(tid, "trap_272_nomstn", 1, true) then nomstn = nomstn + 1
        elseif string.find(tid, "trap_124_eradio", 1, true) then eradio = eradio + 1
        elseif string.find(tid, "trap_184_vtarsn", 1, true) then vtarsn = vtarsn + 1
        elseif string.find(tid, "mcreep", 1, true) then
            mcreep_cnt = mcreep_cnt + 1
            local r, c = -1, -1
            pcall(function()
                local gp = u.gridPosition
                if gp ~= nil then r = tonumber(gp.row) or -1; c = tonumber(gp.col) or -1 end
            end)
            if r < 0 then
                pcall(function()
                    local mp = u.mapPosition
                    if mp ~= nil then r = math.floor(tonumber(mp.y) or -1); c = math.floor(tonumber(mp.x) or -1) end
                end)
            end
            table.insert(mcreep_pos, string.format("%d,%d", r, c))
        end
        if cls == "Character" then ops_cnt = ops_cnt + 1
        elseif cls == "Enemy" then enemies_cnt = enemies_cnt + 1 end
    end
end

local env16 = 0
local trs = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.UnityEngine.Transform))
for i = 0, trs.Length - 1 do
    local nm = string.lower(trs[i].name)
    if string.find(nm, "mainline16", 1, true) then
        env16 = env16 + 1
    end
end

return string.format(
    "SA_TELEM|poll=%d|spawnp=%d|fowstn=%d|nomstn=%d|eradio=%d|vtarsn=%d|mcreep=%d|mpos=%s|ops=%d|enemies=%d|env16=%d",
    poll_tiles, spawnp, fowstn, nomstn, eradio, vtarsn, mcreep_cnt, table.concat(mcreep_pos, ";"), ops_cnt, enemies_cnt, env16
)
"""


def _parse_telem(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" in part:
            k, v = part.split("=", 1)
            res[k] = int(v) if (v and v.lstrip("-").isdigit()) else v
    return res


def build_spectrum_arsenal_level() -> CustomLevelBuilder:
    """Build a structured 12x8 industrial foundry: West `main_16` spectral contamination × East waste-heat & arsenal."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_25_spectrum_arsenal",
        bgm_event="bat_m16_01",
        initial_cost=80,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=401628,
    )

    # 1. Outer industrial foundry rim (row 0, row 7, col 0, col 11)
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")

    # 2. Inner raised factory gantries & combat lanes (rows 1..6, cols 1..10)
    level.fill_rect(1, 1, 6, 10, "tile_wall")
    level.fill_rect(5, 1, 5, 10, "tile_road")
    level.fill_rect(2, 1, 2, 10, "tile_road")
    # Center factory cross-aisle linking North/South lanes (cols 4..7, rows 3..4)
    level.fill_rect(3, 4, 4, 7, "tile_road")

    # --- WING A (Cols 2..5): `main_16` Dynamic Spectral Contamination ---
    for r, c in [(5, 4), (4, 4), (3, 4), (2, 4)]:
        level.set_functional_tile(r, c, "tile_pollution_roadf")

    # Contamination Spawner Core (`trap_270_spawnp`) at (6, 4) linked to `mcreep_route`!
    level.set_tile(6, 4, "tile_floor")
    level.add_trap(
        "trap_270_spawnp",
        6,
        4,
        direction="DOWN",
        skill_index=0,
        alias="trap_270_spawnp#1",
        extra_bb=[{"key": "talent@action_index", "value": 0.0, "valueStr": None}],
    )
    level.add_branch(
        "mcreep_route",
        [
            {
                "preDelay": 0.0,
                "actions": [
                    {"actionType": 0, "key": "enemy_3010_mcreep", "count": 1, "preDelay": 0.0, "interval": 1.0, "routeIndex": 0}
                ],
            }
        ],
    )

    # Lowland Spectral Contamination Crystals (`trap_271_fowstn`) & Highland Node Pylons (`trap_272_nomstn`)
    level.set_tile(4, 5, "tile_floor")
    level.set_tile(3, 5, "tile_floor")
    level.add_trap("trap_271_fowstn", 4, 5, direction="UP", skill_index=-1, alias="trap_271_fowstn#1")
    level.add_trap("trap_271_fowstn", 3, 5, direction="UP", skill_index=-1, alias="trap_271_fowstn#2")
    level.add_trap("trap_272_nomstn", 6, 3, direction="UP", skill_index=-1, alias="trap_272_nomstn#1")
    level.add_trap("trap_272_nomstn", 1, 3, direction="UP", skill_index=-1, alias="trap_272_nomstn#2")

    # --- WING B (Cols 6..9): `act28side` Waste-Heat Radiant Vents + `act37side` Arsenal Command Platforms ---
    # Twin Blacksteel Waste-Heat Radiant Vents (`trap_124_eradio` on `tile_forbidden`, matching CV-7!)
    #   (6, 8) facing DOWN across the North combat lane & center aisle!
    #   (1, 8) facing UP across the South combat lane & center aisle!
    level.set_tile(6, 8, "tile_forbidden")
    level.set_tile(1, 8, "tile_forbidden")
    level.add_trap("trap_124_eradio", 6, 8, direction="DOWN", skill_index=0, alias="trap_124_eradio#1")
    level.add_trap("trap_124_eradio", 1, 8, direction="UP", skill_index=0, alias="trap_124_eradio#2")

    # Twin Victoria Arsenal Command Platforms (`trap_184_vtarsn` on `tile_floor`, matching GO-7/GO-8!)
    level.set_tile(4, 6, "tile_floor")
    level.set_tile(3, 6, "tile_floor")
    level.add_trap("trap_184_vtarsn", 4, 6, direction="UP", skill_index=0, alias="trap_184_vtarsn#1")
    level.add_trap("trap_184_vtarsn", 3, 6, direction="UP", skill_index=0, alias="trap_184_vtarsn#2")

    # 3. Gates: East Red Spawns (5,10) & (2,10) -> West Blue Boxes (5,1) & (2,1)
    level.set_tile(5, 10, "tile_start")
    level.set_tile(2, 10, "tile_start")
    level.set_tile(5, 1, "tile_end")
    level.set_tile(2, 1, "tile_end")

    # 4. Auto-routes + Chapter 16 Miners (`enemy_3010_mcreep` — visibly marching/working across the
    #    crimson contamination zone, matching `m16_11_vanilla.png`!), Ursus, Blacksteel & Victoria enemies!
    level.auto_routes()
    # Spawn hard-hat pickaxe Miners (`enemy_3010_mcreep`) right at t=0.0s & t=2.4s on both lanes
    # so 4 unobstructed miners march right across the central crimson contamination zone (`cols 4..8`)!
    level.add_spawn("enemy_3010_mcreep", count=2, pre_delay=0.0, interval=2.4, route_index=0)
    level.add_spawn("enemy_3010_mcreep", count=2, pre_delay=0.3, interval=2.4, route_index=1)
    # Route 0 (North): Chapter 16 Ursus troopers + Blacksteel mercenaries behind the miners!
    level.add_spawn("enemy_10124_uashld", count=2, pre_delay=4.8, interval=2.2, route_index=0)
    level.add_spawn("enemy_1353_esabr", count=2, pre_delay=5.6, interval=2.0, route_index=0)
    level.add_spawn("enemy_10122_uacann", count=1, pre_delay=7.2, interval=2.4, route_index=0)
    # Route 1 (South): Victoria troopers + Blacksteel shieldguards + Chapter 16 ghosts behind the miners!
    level.add_spawn("enemy_10028_vtswd", count=2, pre_delay=4.8, interval=2.2, route_index=1)
    level.add_spawn("enemy_1358_esheld", count=2, pre_delay=5.8, interval=2.2, route_index=1)
    level.add_spawn("enemy_10120_uaghst", count=1, pre_delay=7.2, interval=2.2, route_index=1)
    return level


def build_spectrum_arsenal_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `main_16` industrial foundry + mounted `act28side` & `act37side` industrial props."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("main_16", mode="standalone", map_size=(w, h))
        .mount_theme_pack("act28side")
        .mount_theme_pack("act37side_08")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.14, 0.16, 0.20])
        .set_albedo_gain(1.08)
        .apply_theme_mechanics("main_16", level)
        .enable_functional_tile_fallbacks(level)
    )

    # West Wing (`main_16` steel foundry pipes & red hazard railings)
    builder.place_prop("s_outworld_fence_001698cf11", 7, 2, theme="main_16", scale=1.0, name="foundry_rail_nw")
    builder.place_prop("s_outworld_fence_001698cf11", 0, 2, theme="main_16", scale=1.0, name="foundry_rail_sw")
    builder.place_prop("s_outworld_pipe_c69cc200b6", 7, 5, theme="main_16", scale=0.85, name="foundry_pipe_n")

    # East Wing (`act28side` exhaust chimney/AC units + `act37side_08` industrial factory trim)
    builder.place_prop("s_outworld_chimney_da173dcc14", 7, 9, theme="act28side", scale=0.82, name="thermal_chimney_ne")
    builder.place_prop("s_outworld_airconditioner_b4185817b0", 0, 9, theme="act28side", scale=0.92, name="thermal_ac_se")
    builder.place_prop("s_outworld_fence_b078fea8b4", 7, 7, theme="act28side", scale=1.0, name="bs_rail_n")
    builder.place_prop("s_outworld_fence_b078fea8b4", 0, 7, theme="act28side", scale=1.0, name="bs_rail_s")

    # Cold Spectral Blue-Violet Foundry (West) vs Blazing Amber-Orange Thermal Arsenal (East)!
    builder.add_lamp_at_tile(4, 4, color=[0.74, 0.84, 1.0], intensity=1.25, range_=5.2, height=2.1, kind="point", name="spectral_w")
    builder.add_lamp_at_tile(5, 8, color=[1.0, 0.76, 0.42], intensity=1.55, range_=5.0, height=1.9, kind="point", name="thermal_ne")
    builder.add_lamp_at_tile(2, 8, color=[1.0, 0.76, 0.42], intensity=1.55, range_=5.0, height=1.9, kind="point", name="thermal_se")
    builder.add_lamp_at_tile(4, 6, color=[1.0, 0.86, 0.56], intensity=1.20, range_=4.5, height=2.0, kind="point", name="arsenal_core")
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
    level = build_spectrum_arsenal_level()
    builder = build_spectrum_arsenal_map(level)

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
        f"[25 Spectrum x Arsenal] Exported bundle -> {bundle_dir} "
        f"(poll_tiles={len(level.find_tiles('tile_pollution_roadf'))}, warnings=0)",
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
            stage="custom_mech_25_spectrum_arsenal",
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

            # Step 15 frames so main_16 crystals, spawner core, waste-heat vents & arsenal decks settle on PRE
            sess.step(frames=15, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            if not _png_is_valid(PRE_PNG):
                raise RuntimeError(f"Invalid PNG: {PRE_PNG}")
            telem_pre = _parse_telem(str(sess.lua_eval(LUA_SPECTRUM_ARSENAL_TELEMETRY)))

            # Live 30Hz combat:
            # 1) Pick buildable tiles dynamically (respecting live main_16 dynamic contamination!)
            sess.set_cost(99)
            def _pick_deploy(cid: str, prefs: list[tuple[int, int]], direction: str = "right") -> dict[str, Any]:
                bt = sess.buildable_tiles(cid).get("tiles") or []
                bset = {(int(t["row"]), int(t["col"])) for t in bt}
                chosen = next((p for p in prefs if p in bset), sorted(bset)[0] if bset else None)
                if chosen is None:
                    return {"ok": False, "pos": None, "buildable_cnt": 0}
                r = sess.deploy(cid, chosen[0], chosen[1], direction=direction, commit=True)
                return {"ok": bool(r.get("ok", True)), "pos": list(chosen), "buildable_cnt": len(bset)}

            dep_hoshi = _pick_deploy("char_136_hsguma", [(5, 2), (5, 3), (5, 6), (5, 7), (5, 5)], "right")
            dep_myrtle = _pick_deploy("char_151_myrtle", [(2, 2), (2, 3), (2, 6), (2, 7), (2, 5)], "right")
            dep_amgoat = _pick_deploy("char_180_amgoat", [(4, 2), (3, 2), (6, 2), (1, 2), (4, 8), (3, 8)], "right")

            # 2) Step 330 frames (~11.0s) so all 4 Chapter 16 Miners (`enemy_3010_mcreep`) advance
            #    right into the central glowing crimson contamination zone (`cols 5..8`) while
            #    waste-heat vents warm up and Ursus/Blacksteel troops close in behind them!
            sess.step(frames=330, mode="realtime", include_trace=False)

            # 3) Try triggering Victoria Arsenal Command Platform (`trap_184_vtarsn`, ◇25) if ready!
            sess.set_cost(99)
            arsenal_res: dict[str, Any] = {"ok": False}
            try:
                st_m = sess.state()
                ars_entries = [
                    c for c in (st_m.get("characters") or [])
                    if "trap_184_vtarsn" in str(c.get("id") or c.get("char_id") or "")
                ]
                if ars_entries and ars_entries[0].get("skill_ready"):
                    uid = ars_entries[0].get("instance_uid")
                    r_a = sess.skill(int(uid) if uid is not None else "trap_184_vtarsn", commit=True)
                    arsenal_res = {"ok": bool(r_a.get("ok", True)), "uid": uid, "error": r_a.get("error")}
                else:
                    arsenal_res = {"ok": False, "ready": False, "found": len(ars_entries)}
            except Exception as exc:
                arsenal_res = {"ok": False, "error": str(exc)}

            step_res = sess.step(frames=45, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            if not _png_is_valid(LIVE_PNG):
                raise RuntimeError(f"Invalid PNG: {LIVE_PNG}")

            telem_live = _parse_telem(str(sess.lua_eval(LUA_SPECTRUM_ARSENAL_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()
            lua_mpos = [
                [int(xy.split(",")[0]), int(xy.split(",")[1])]
                for xy in str(telem_live.get("mpos") or "").split(";")
                if "," in xy
            ]
            telem_live["miner_positions"] = lua_mpos

            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            meta = {
                "benchmark_id": "mech_25_spectrum_arsenal",
                "title": "基准 ㉕ · 反常光谱动态污染与十六章矿工 × 废热喷口与军工厂指令平台双机制混搭 (main_16 × act28side/act37side)",
                "subtitle": "西翼 main_16 动态污染源/晶簇 + 真实十六章矿工(enemy_3010_mcreep)行进作业 + 东翼 act28side 废热喷口与 act37side 军工厂指令平台实机混搭",
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "main_16",
                "mechanics_themes": ["main_16", "act28side", "act37side_08"],
                "images": {
                    "pre": "images/mech_25_spectrum_arsenal_pre.png",
                    "live": "images/mech_25_spectrum_arsenal_live.png",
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
                        "char_136_hsguma": dep_hoshi,
                        "char_151_myrtle": dep_myrtle,
                        "char_180_amgoat": dep_amgoat,
                    },
                    "triggers": {
                        "trap_184_vtarsn": arsenal_res,
                    },
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "snippet": (
                    'builder = CustomMapBuilder.from_theme_pack("main_16", mode="standalone", map_size=(12, 8)).mount_theme_pack("act28side").mount_theme_pack("act37side_08")\n'
                    'builder.apply_theme_mechanics("main_16", level).enable_functional_tile_fallbacks(level)\n'
                    'level.set_functional_tile(5, 4, "tile_pollution_roadf").add_trap("trap_270_spawnp", 6, 4).add_trap("trap_271_fowstn", 4, 5, skill_index=-1)\n'
                    'level.add_trap("trap_124_eradio", 6, 8, direction="DOWN").add_trap("trap_184_vtarsn", 4, 6)'
                ),
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(
                f"DONE [25 Spectrum x Arsenal] ({meta['elapsed_seconds']}s): "
                f"poll={telem_pre.get('poll')} spawnp={telem_pre.get('spawnp')} fow={telem_pre.get('fowstn')} nom={telem_pre.get('nomstn')} "
                f"eradio={telem_pre.get('eradio')} vtarsn={telem_pre.get('vtarsn')} ars_trig={arsenal_res.get('ok')} "
                f"mcreep={telem_live.get('mcreep')} env16={telem_live.get('env16')} kills={meta['dual_telemetry']['kill_count']} "
                f"mae={mae_pre_live} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        _cleanup_slot(safe_slot, slot_tmp_dir, keep_warm)
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #25: main_16 Spectrum Contamination x act28/37 Heat & Arsenal")
    parser.add_argument("--slot", default="sw_b1", help="Warm worker slot name")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm slot alive after run")
    parser.add_argument("--dry-run", action="store_true", help="Build & validate bundle only")
    args = parser.parse_args(argv)
    run_benchmark(slot=args.slot, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
