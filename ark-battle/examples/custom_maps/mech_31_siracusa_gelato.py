#!/usr/bin/env python3
"""Benchmark #31 — Zero-Donor Dual-Mechanic Mix: `act21side` Siracusa Vengeance & Purge × `act16side` Guide Ahead Gelato Stops.

Demonstrates a noir Italian-street × Laterano-plaza dual-mechanic arena on a 100% zero-donor 12x8
boulevard (`act21side` Siracusa rain-slicked street + mounted `act16side` Laterano arches/rails):
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`, zero donor backdrop)
  - **Wing A (`act21side` 叙拉古人 · 清算时刻 / Vengeance & Purge)**:
    * Official `trap_092_vgctrl` Vengeance/Purge Controller at `(0, 0)` linked to `"vgctrl_bro"`
      branch spawning Siracusa Cleaners (`enemy_1283_sgkill`)!
    * Authentic Siracusa Mafia vehicles & syndicate units: `enemy_1281_sgcar` (vintage black
      Mafia Sedan), `enemy_1278_sgbow`, `enemy_1277_sgman`, `enemy_3004_speople`!
  - **Wing B (`act16side` 吾导先路 · 甜品补给站 / Gelato Stop)**:
    * Twin official Laterano **`trap_057_wpnsts`** Gelato Stop carts:
      - West `(4, 4)` (`skill_index=0`, ally-owned glowing cyan/gold Gelato Stop!)
      - East `(3, 7)` (`skill_index=1`, enemy-contested Gelato Stop!)
    * Authentic Laterano supply vehicles & units: `enemy_1217_rescar` (Ice-Cream Supply Car),
      `enemy_1212_mtrfol`, `enemy_1214_mtrmgc`, `enemy_1218_bomscr`!
  - Live 30Hz combat clashes vintage Siracusa Mafia Sedans & Laterano Supply Cars across BOTH
    ally-owned and contested Gelato Stops as Vengeance builds!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_31_siracusa_gelato.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_31_siracusa_gelato.py --slot sw_b1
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
PRE_PNG = IMAGES_DIR / "mech_31_siracusa_gelato_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_31_siracusa_gelato_live.png"
META_PATH = V2_ROOT / "mech_31_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_31_siracusa_gelato"

LUA_SIRACUSA_GELATO_TELEMETRY = r"""
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Entity) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Unit) end)

local vgctrl, wpnsts, ops_cnt, enemies_cnt = 0, 0, 0, 0
local units = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Unit))
for i = 0, units.Length - 1 do
    local u = units[i]
    if u ~= nil and u.gameObject.activeInHierarchy then
        local cls = u:GetType().Name
        local tid = ""
        pcall(function() tid = tostring(u.data.templateKey or "") end)
        if tid == "" then pcall(function() tid = tostring(u.data.id or "") end) end
        if string.find(tid, "trap_092_vgctrl", 1, true) then vgctrl = vgctrl + 1
        elseif string.find(tid, "trap_057_wpnsts", 1, true) then wpnsts = wpnsts + 1
        end
        if cls == "Character" then ops_cnt = ops_cnt + 1
        elseif cls == "Enemy" then enemies_cnt = enemies_cnt + 1 end
    end
end

return string.format("SG_TELEM|vgctrl=%d|wpnsts=%d|ops=%d|enemies=%d", vgctrl, wpnsts, ops_cnt, enemies_cnt)
"""


def _parse_telem(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" in part:
            k, v = part.split("=", 1)
            res[k] = int(v)
    return res


def build_siracusa_gelato_level() -> CustomLevelBuilder:
    """Build a structured 12x8 arena: `act21side` Siracusa Vengeance × `act16side` Laterano Gelato Stops."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_31_siracusa_gelato",
        bgm_event="bat_act21side_01",
        initial_cost=80,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=402116,
    )

    # 1. Outer noir boulevard perimeter (row 0, row 7, col 0, col 11)
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")

    # 2. Inner raised stone galleries & wide dual boulevard (rows 1..6, cols 1..10)
    level.fill_rect(1, 1, 6, 10, "tile_wall")
    level.fill_rect(5, 1, 5, 10, "tile_road")
    level.fill_rect(2, 1, 2, 10, "tile_road")
    # Open center promenade linking North & South boulevards (rows 3..4, cols 3..8)
    level.fill_rect(3, 3, 4, 8, "tile_road")

    # --- WING A (`act21side` Siracusa Vengeance & Purge) ---
    # Official `trap_092_vgctrl` at (0, 0) + `"vgctrl_bro"` branch spawning `enemy_1283_sgkill` Cleaner!
    level.add_trap("trap_092_vgctrl", 0, 0, direction="UP", skill_index=0, alias="trap_092_vgctrl#1")
    level.add_branch(
        "vgctrl_bro",
        [
            {
                "preDelay": 0.0,
                "actions": [
                    {
                        "actionType": 0,
                        "key": "enemy_1283_sgkill",
                        "count": 1,
                        "preDelay": 2.0,
                        "interval": 1.0,
                        "routeIndex": 0,
                    },
                    {
                        "actionType": 0,
                        "key": "enemy_1283_sgkill",
                        "count": 1,
                        "preDelay": 2.5,
                        "interval": 1.0,
                        "routeIndex": 1,
                    },
                ],
            }
        ],
    )

    # --- WING B (`act16side` Guide Ahead Gelato Stops) ---
    # Twin official `trap_057_wpnsts` Gelato Stop carts on `tile_forbidden` (matching GA-6 / GA-8!):
    #   (4, 4): Ally-owned (`skill_index=0`) Gelato Stop boosting our frontline!
    #   (3, 7): Enemy-contested (`skill_index=1`) Gelato Stop in the East square!
    level.set_tile(4, 4, "tile_forbidden")
    level.set_tile(3, 7, "tile_forbidden")
    level.add_trap("trap_057_wpnsts", 4, 4, direction="UP", skill_index=0, alias="trap_057_wpnsts#1")
    level.add_trap("trap_057_wpnsts", 3, 7, direction="UP", skill_index=1, alias="trap_057_wpnsts#2")

    # Central elevated ranged sniper balconies overlooking BOTH Gelato Stops
    level.set_tile(4, 6, "tile_wall")
    level.set_tile(3, 5, "tile_wall")

    # 3. Gates: East Red Spawns (5,10) & (2,10) -> West Blue Boxes (5,1) & (2,1)
    level.set_tile(5, 10, "tile_start")
    level.set_tile(2, 10, "tile_start")
    level.set_tile(5, 1, "tile_end")
    level.set_tile(2, 1, "tile_end")

    # 4. Auto-routes + iconic Siracusa (`act21side`) & Laterano (`act16side`) vehicles & squads!
    level.auto_routes()
    level.add_enemy_ref("enemy_1283_sgkill")
    # Route 0 (North): Siracusa black Mafia Sedan (`sgcar`), Mafioso crossbows (`sgbow`) & civilians!
    level.add_spawn("enemy_1281_sgcar", count=2, pre_delay=0.6, interval=2.8, route_index=0)
    level.add_spawn("enemy_1278_sgbow", count=3, pre_delay=1.4, interval=1.8, route_index=0)
    level.add_spawn("enemy_3004_speople", count=2, pre_delay=2.4, interval=2.2, route_index=0)
    # Route 1 (South): Laterano Ice-Cream Supply Car (`rescar`), Laterano Gunners (`mtrfol`/`mtrmgc`) & Bombers!
    level.add_spawn("enemy_1217_rescar", count=2, pre_delay=0.6, interval=2.8, route_index=1)
    level.add_spawn("enemy_1212_mtrfol", count=3, pre_delay=1.5, interval=1.8, route_index=1)
    level.add_spawn("enemy_1214_mtrmgc", count=2, pre_delay=2.8, interval=2.2, route_index=1)
    return level


def build_siracusa_gelato_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `act21side` noir Siracusa street + mounted `act16side` Laterano railings/trim."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act21side", mode="standalone", map_size=(w, h))
        .mount_theme_pack("act16side")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.15, 0.16, 0.19])
        .set_albedo_gain(1.08)
        .apply_theme_mechanics("act21side", level)
        .apply_theme_mechanics("act16side", level)
        .enable_functional_tile_fallbacks(level)
    )

    # West Wing (`act21side` Siracusa pillars, planters & noir balconies)
    builder.place_prop("s_outworld_parterre_c57dc301a3", 7, 2, theme="act21side", scale=0.82, name="sira_planter_nw")
    builder.place_prop("s_outworld_parterre_c57dc301a3", 0, 2, theme="act21side", scale=0.82, name="sira_planter_sw")
    builder.place_prop("s_outworld_pillar_b16d889537", 7, 4, theme="act21side", scale=0.90, name="sira_pillar_n")
    builder.place_prop("s_outworld_pillar_b16d889537", 0, 4, theme="act21side", scale=0.90, name="sira_pillar_s")

    # East Wing (`act16side` sunlit white-gold Laterano plaza railings)
    builder.place_prop("s_outworld_langan_ea7f08dd61", 7, 7, theme="act16side", scale=1.0, name="laterano_rail_n1")
    builder.place_prop("s_outworld_langang_f5c0b1b7dd", 7, 9, theme="act16side", scale=0.92, name="laterano_rail_n2")
    builder.place_prop("s_outworld_langan_ea7f08dd61", 0, 7, theme="act16side", scale=1.0, name="laterano_rail_s1")
    builder.place_prop("s_outworld_langang_f5c0b1b7dd", 0, 9, theme="act16side", scale=0.92, name="laterano_rail_s2")

    # Warm amber Siracusa streetlamps (West) vs crisp warm Laterano plaza glow over Gelato Stops!
    builder.add_lamp_at_tile(4, 4, color=[0.84, 0.96, 1.0], intensity=1.40, range_=5.2, height=2.0, kind="point", name="gelato_west")
    builder.add_lamp_at_tile(3, 7, color=[1.0, 0.84, 0.56], intensity=1.45, range_=5.2, height=2.0, kind="point", name="gelato_east")
    builder.add_lamp_at_tile(5, 2, color=[1.0, 0.78, 0.44], intensity=1.25, range_=4.8, height=2.1, kind="point", name="noir_lamp_nw")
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
    level = build_siracusa_gelato_level()
    builder = build_siracusa_gelato_map(level)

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
        f"[31 Siracusa x Gelato] Exported bundle -> {bundle_dir} (warnings=0)",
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
            stage="custom_mech_31_siracusa_gelato",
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

            # Step 15 frames so Siracusa Vengeance HUD & twin Gelato Stop carts render crisply on PRE
            sess.step(frames=15, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            if not _png_is_valid(PRE_PNG):
                raise RuntimeError(f"Invalid PNG: {PRE_PNG}")
            telem_pre = _parse_telem(str(sess.lua_eval(LUA_SIRACUSA_GELATO_TELEMETRY)))

            # Live 30Hz combat:
            # Deploy Hoshiguma beside ally Gelato Stop (5,4), Myrtle on South (2,4), and Eyjafjalla on
            # center balcony (4,6) facing RIGHT to recapture the East contested Gelato Stop (3,7) & engage!
            sess.set_cost(99)
            dep_hoshi = sess.deploy("char_136_hsguma", 5, 4, direction="right", commit=True)
            dep_myrtle = sess.deploy("char_151_myrtle", 2, 4, direction="right", commit=True)
            dep_amgoat = sess.deploy("char_180_amgoat", 4, 6, direction="right", commit=True)

            # Step 210 frames (~7.0s) so Siracusa Mafia Cars & Laterano Supply Cars surge into the boulevard!
            step_res = sess.step(frames=210, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            if not _png_is_valid(LIVE_PNG):
                raise RuntimeError(f"Invalid PNG: {LIVE_PNG}")

            telem_live = _parse_telem(str(sess.lua_eval(LUA_SIRACUSA_GELATO_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()
            enemy_ids = sorted({str(e.get("id") or "") for e in (st_live.get("enemies") or [])})

            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            meta = {
                "benchmark_id": "mech_31_siracusa_gelato",
                "title": "基准 ㉛ · 叙拉古清算时刻 × 吾导先路甜品补给站双机制混搭 (act21side × act16side)",
                "subtitle": "西翼 act21side 叙拉古清算控制器/黑帮轿车与清理人 + 东翼 act16side 敌我双态甜品补给站实机争夺混搭",
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act21side",
                "mechanics_themes": ["act21side", "act16side"],
                "images": {
                    "pre": "images/mech_31_siracusa_gelato_pre.png",
                    "live": "images/mech_31_siracusa_gelato_live.png",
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
                        "char_180_amgoat": {"pos": [4, 6], "ok": bool(dep_amgoat.get("ok", True))},
                    },
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "snippet": (
                    'builder = CustomMapBuilder.from_theme_pack("act21side", mode="standalone", map_size=(12, 8)).mount_theme_pack("act16side")\n'
                    'builder.apply_theme_mechanics("act21side", level).apply_theme_mechanics("act16side", level).enable_functional_tile_fallbacks(level)\n'
                    'level.add_trap("trap_092_vgctrl", 0, 0).add_trap("trap_057_wpnsts", 4, 4, skill_index=0).add_trap("trap_057_wpnsts", 3, 7, skill_index=1)'
                ),
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(
                f"DONE [31 Siracusa x Gelato] ({meta['elapsed_seconds']}s): "
                f"vgctrl={telem_pre.get('vgctrl')} wpnsts={telem_pre.get('wpnsts')} "
                f"enemies={telem_live.get('enemies')} ids={enemy_ids} kills={meta['dual_telemetry']['kill_count']} "
                f"mae={mae_pre_live} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        _cleanup_slot(safe_slot, slot_tmp_dir, keep_warm)
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #31: act21side Siracusa Vengeance x act16side Gelato Stops")
    parser.add_argument("--slot", default="sw_b1", help="Warm worker slot name")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm slot alive after run")
    parser.add_argument("--dry-run", action="store_true", help="Build & validate bundle only")
    args = parser.parse_args(argv)
    run_benchmark(slot=args.slot, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
