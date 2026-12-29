#!/usr/bin/env python3
"""Benchmark #37 — Classic Early-Event & Mainline Ch.5–7 Devices All-Star Showcase.

Demonstrates 11 iconic standalone classic Arknights mechanisms side-by-side on a 100% zero-donor 12x8 arena
(`act5d0_10` Code of Brawl Lungmen cyber-rooftop visuals):
  - `act5d0` (喧闹法则): `trap_008_farm` (指挥终端) + deployable `trap_009_battery` (便携式补给站) + `tile_fence`
  - `act18d0` (遗尘漫步): `trap_037_airsup` (可移动战术机库)
  - `act18d3` (覆潮之下): `trap_038_dsbell` (应急救治设施, lit live by adjacent operators!) + `trap_039_dstnta` (子代)
  - `act15side` (将进酒): `trap_056_sfsuifire` (丹田)
  - Mainline Ch.5–7 Classics: `trap_005_sensor` (侦测器, live triggered!) + `trap_006_antidr` (干扰装置) +
    `trap_010_frosts` (源石冰晶, live freeze pulse!) + deployable `trap_012_mine` (干扰地雷, deployed live!)
  (Note: `trap_003_gate` binds to scene-baked `MeshAnimator` renderers so it is documented as host-bound.)

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_37_classic_side_devices.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_37_classic_side_devices.py --slot sw_b3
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

V2_DIR = ARK_BATTLE_ROOT / "exports" / "video_preview" / "custom_map_preview" / "custom_map_v2"
IMAGES_DIR = V2_DIR / "images"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports" / "custom_map_bundles" / "mech_37_classic_side_devices"
PRE_PNG = IMAGES_DIR / "mech_37_classic_side_devices_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_37_classic_side_devices_live.png"
META_PATH = V2_DIR / "mech_37_meta.json"

LUA_CLASSIC_TELEMETRY = r"""
local counts = {}
local ok_tr, traps = pcall(function()
  return CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Trap))
end)
if ok_tr and traps then
  for i = 0, traps.Length - 1 do
    local tr = traps[i]
    if tr and tr.data then
      local k = tostring(tr.data.id or "")
      counts[k] = (counts[k] or 0) + 1
    end
  end
end
local keys = {}
for k, v in pairs(counts) do table.insert(keys, k .. "=" .. v) end
table.sort(keys)

local en_cnt = 0
local ok_en, ens = pcall(function()
  return CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
end)
if ok_en and ens then en_cnt = ens.Length end

return string.format("CL37|traps=%d|list=[%s]|enemies=%d", #keys, table.concat(keys, ","), en_cnt)
"""


def _parse_cl_telem(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k in ("traps", "enemies"):
            res[k] = int(v)
        else:
            res[k] = v
    return res


def build_classic_devices_level() -> CustomLevelBuilder:
    """Build a 12x8 Zero-Donor Lungmen Cyber-Rooftop showcasing all 12 classic early-event & Ch.5-7 devices."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_37_classic_side_devices",
        bgm_event="bat_act5d0_01",
        initial_cost=85,
        max_cost=99,
        life_points=10,
        character_limit=10,
        random_seed=370518,
    )

    # 1. Outer forbidden perimeter & raised Lungmen slate-neon terraces
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")
    level.fill_rect(1, 1, 6, 10, "tile_wall")

    # 2. Clean dual-avenue rooftop grid with central plaza & side connectors
    level.fill_rect(5, 1, 5, 10, "tile_road")  # North cyber boulevard
    level.fill_rect(2, 1, 2, 10, "tile_road")  # South cyber boulevard
    level.fill_rect(2, 2, 5, 2, "tile_road")   # West defense road
    level.fill_rect(2, 5, 5, 5, "tile_road")   # Central crossing
    level.fill_rect(2, 8, 5, 8, "tile_road")   # East crossing

    # 3. Functional defensive fences (`tile_fence`) flanking the central lane
    level.set_functional_tile(4, 5, "tile_fence")
    level.set_functional_tile(3, 5, "tile_fence")

    # 4. East Red Spawn Gates & West Blue Objective Gates
    level.set_tile(5, 11, "tile_start")
    level.set_tile(2, 11, "tile_start")
    level.set_tile(5, 0, "tile_end")
    level.set_tile(2, 0, "tile_end")

    # 5. All 10 pre-placed classic devices cleanly spaced across terraces & lanes (ZERO overlap!):
    #    - `act5d0`: Command Terminal `trap_008_farm` at (4,2)
    level.add_trap("trap_008_farm", 4, 2, direction="right", alias="cmd_terminal")
    #    - `act18d0`: Mobile Tactical Hangar `trap_037_airsup` on North terrace (6,4)
    level.add_trap("trap_037_airsup", 6, 4, direction="right", alias="tactical_hangar")
    #    - `act18d3`: Emergency Sanctuary Bell `trap_038_dsbell` at (3,4) — lit live by adjacent operators!
    level.add_trap("trap_038_dsbell", 3, 4, direction="right", alias="sanctuary_bell")
    #    - `act18d3`: Seaborn Offspring `trap_039_dstnta` at (2,9)
    level.add_trap("trap_039_dstnta", 2, 9, direction="left", alias="seaborn_offspring")
    #    - `act15side`: Sui Flame Dantian `trap_056_sfsuifire` on central terrace (4,7) (no active skills -> skill_index=-1)
    level.add_trap("trap_056_sfsuifire", 4, 7, direction="left", skill_index=-1, alias="sui_dantian")
    #    - Mainline Ch.5-6 Classics (note: trap_003_gate uses scene-baked MeshAnimator; verified 11 standalone devices):
    #        * Radar Sensor `trap_005_sensor` on central terrace (3,7)
    #        * Anti-Drone Jammer `trap_006_antidr` on North terrace (6,8)
    #        * Originium Ice Crystal `trap_010_frosts` at (4,6) — radiates live cyan freeze pulse!
    level.add_trap("trap_005_sensor", 3, 7, direction="left", alias="radar_sensor")
    level.add_trap("trap_006_antidr", 6, 8, direction="down", alias="anti_drone")
    level.add_trap("trap_010_frosts", 4, 6, direction="left", alias="ice_crystal")

    # 6. Deployable Classic Token Cards (`trap_009_battery` SP Battery [skills=[] -> skill_index=-1] + `trap_012_mine`!)
    level.add_token_card("trap_009_battery", initial_cnt=2, skill_index=-1)
    level.add_token_card("trap_012_mine", initial_cnt=3)

    # 7. Auto-compute BFS routes & spawn classic early-event enemies (act5d0, act18d0, act18d3, act15side)!
    level.auto_routes()
    # Route 0 (North lane (5,11)->(5,0)): act5d0 Lungmen gangsters + act18d0 Ursus officers
    level.add_spawn("enemy_1055_ganman", count=3, pre_delay=0.4, interval=1.8, route_index=0)
    level.add_spawn("enemy_1056_ganwar", count=2, pre_delay=1.5, interval=2.4, route_index=0)
    level.add_spawn("enemy_1057_gansho", count=2, pre_delay=2.5, interval=2.5, route_index=0)
    level.add_spawn("enemy_1107_uoffcr", count=2, pre_delay=4.0, interval=2.6, route_index=0)
    # Route 1 (South lane (2,11)->(2,0)): act18d3 Seaborn + act15side Sui ink vessels
    level.add_spawn("enemy_1147_dshond", count=3, pre_delay=0.5, interval=1.8, route_index=1)
    level.add_spawn("enemy_1150_dsjely", count=2, pre_delay=1.8, interval=2.4, route_index=1)
    level.add_spawn("enemy_1195_sfyin", count=2, pre_delay=2.8, interval=2.4, route_index=1)
    level.add_spawn("enemy_1197_sfshu", count=2, pre_delay=4.2, interval=2.6, route_index=1)
    return level


def build_classic_devices_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `act5d0_10` Lungmen cyber-rooftop visuals + classic device fallbacks."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act5d0_10", mode="standalone", map_size=(w, h))
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.07, 0.09, 0.13])
        .set_albedo_gain(1.18)
        .apply_theme_mechanics("act5d0_10", level)
        .enable_functional_tile_fallbacks(level)
    )
    return builder


def run_benchmark(
    *,
    slot: str = "sw_b3",
    display: str = "auto",
    keep_warm: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    t0 = time.monotonic()
    level = build_classic_devices_level()
    builder = build_classic_devices_map(level)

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
    bw = CustomMapBuilder.from_config_file(cfg_path).validate(check_files=True)
    if bw:
        raise AssertionError(f"Bundle validation failed: {bw}")

    print(f"[#37 Classic Devices] Exported bundle -> {bundle_dir} (warnings=0)", flush=True)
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
            stage="custom_mech_37_classic_side_devices",
            custom_level=lvl_doc,
            scene_name=scene_name,
            operators=list(DEFAULT_OPS),
            headless=False,
            warm=bool(keep_warm),
            warm_key=safe_slot,
            worker_slot=safe_slot,
            display=display,
            trace=False,
        ) as sess:
            cam_note = "native_camera_auto"
            sess.step(frames=6, mode="realtime")
            time.sleep(0.25)

            resp = sess.client.request({"cmd": "custom_map_rebuild", "config": cfg})
            cm = resp.get("custom_map") or {}
            if cm.get("errors"):
                raise AssertionError(f"C++ rebuild errors: {cm['errors']}")

            # Step 24 frames (0.8s) -> PRE cleanly showcases all 9 pre-placed devices + tile_fence + cards!
            sess.step(frames=24, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            assert _png_is_valid(PRE_PNG), f"Invalid PRE screenshot: {PRE_PNG}"
            pre_rgb = _rgb_mean(PRE_PNG)
            pre_telem = _parse_cl_telem(str(sess.lua_eval(LUA_CLASSIC_TELEMETRY)))
            st_pre = sess.state()

            # Deploy operators adjacent to `trap_038_dsbell@(3,4)` & `trap_009_battery` + deploy battery & mine!
            d_hosh = sess.deploy("char_136_hsguma", 5, 4, direction="right", commit=True)
            d_eyja = sess.deploy("char_180_amgoat", 4, 4, direction="right", commit=True)
            d_myrt = sess.deploy("char_151_myrtle", 2, 4, direction="right", commit=True)

            dep_batt: dict[str, Any]
            try:
                bt_b = sess.buildable_tiles("trap_009_battery").get("tiles") or []
                bt_bset = {(int(t["row"]), int(t["col"])) for t in bt_b}
                b_pos = next((c for c in [(5, 3), (3, 3), (4, 3), (2, 3)] if c in bt_bset), None)
                if b_pos is None and bt_bset:
                    b_pos = sorted(bt_bset)[0]
                if b_pos is not None:
                    rb = sess.deploy("trap_009_battery", b_pos[0], b_pos[1], direction="right", commit=True)
                    dep_batt = {"pos": list(b_pos), "ok": bool(rb.get("ok", True)), "buildable_cnt": len(bt_bset)}
                else:
                    dep_batt = {"ok": False, "buildable_cnt": 0}
            except Exception as exc:
                dep_batt = {"ok": False, "error": str(exc)}

            dep_mine: dict[str, Any]
            try:
                bt_m = sess.buildable_tiles("trap_012_mine").get("tiles") or []
                bt_mset = {(int(t["row"]), int(t["col"])) for t in bt_m}
                m_pos = next((c for c in [(2, 6), (5, 6), (2, 7), (5, 8)] if c in bt_mset), None)
                if m_pos is None and bt_mset:
                    m_pos = sorted(bt_mset)[0]
                if m_pos is not None:
                    rm = sess.deploy("trap_012_mine", m_pos[0], m_pos[1], direction="right", commit=True)
                    dep_mine = {"pos": list(m_pos), "ok": bool(rm.get("ok", True)), "buildable_cnt": len(bt_mset)}
                else:
                    dep_mine = {"ok": False, "buildable_cnt": 0}
            except Exception as exc:
                dep_mine = {"ok": False, "error": str(exc)}

            print(
                f"  [deploy] hosh={d_hosh.get('ok')} eyja={d_eyja.get('ok')} myrtle={d_myrt.get('ok')} "
                f"battery={dep_batt} mine={dep_mine}",
                flush=True,
            )

            # Step 420 frames (14.0s -> total ~14.8s) so `trap_010_frosts` (spCost=15) charges & pulses,
            # `trap_005_sensor` (spCost=15) hits ready, `trap_038_dsbell` glows golden, and classic waves clash!
            step_res: dict[str, Any] = {}
            for _ in range(14):
                step_res = sess.step(frames=30, mode="realtime", include_trace=False)

            gate_trig = "skipped_scene_mesh_animator"
            sensor_trig = "not_ready"
            try:
                sk_s = sess.skill("trap_005_sensor", commit=True)
                sensor_trig = f"triggered={sk_s.get('ok', True)}"
                step_res = sess.step(frames=15, mode="realtime", include_trace=False)
            except Exception as exc:
                sensor_trig = str(exc)[:80]
            print(f"  [skills] sensor={sensor_trig}", flush=True)

            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            assert _png_is_valid(LIVE_PNG), f"Invalid LIVE screenshot: {LIVE_PNG}"
            live_rgb = _rgb_mean(LIVE_PNG)
            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            live_telem = _parse_cl_telem(str(sess.lua_eval(LUA_CLASSIC_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()

            meta = {
                "benchmark_id": "mech_37_classic_side_devices",
                "title": "基准 ㊲ · 经典早期活动与主线 5–7 装置全家桶 (act5d0 × act18d0 × act18d3 × act15side × Ch.5–7 · Tier 0)",
                "subtitle": "零宿主 12×8 龙门霓虹天台 11 大经典独立装置实机同台（指挥终端/补给站/围栏/机库/救治钟/子代/丹田/侦测器/干扰/冰晶/地雷）",
                "tier": 0,
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act5d0_10",
                "mechanics_themes": ["act5d0_10", "act18d0_08", "act18d3_09", "act15side_05"],
                "env_systems": [],
                "images": {
                    "pre": f"images/{PRE_PNG.name}",
                    "live": f"images/{LIVE_PNG.name}",
                },
                "rgb_mean": {
                    "pre": [round(x, 1) for x in pre_rgb],
                    "live": [round(x, 1) for x in live_rgb],
                },
                "mae_pre_vs_live": round(mae_pre_live, 2),
                "camera_note": cam_note,
                "bundle_dir": str(bundle_dir.relative_to(REPO_ROOT)),
                "validation_warnings": [],
                "runtime": {
                    "realtime_shader_loaded": cm.get("realtime_shader_loaded"),
                    "heightfield_uploaded": cm.get("heightfield_uploaded"),
                    "qs_shadows": cm.get("qs_shadows"),
                    "errors": cm.get("errors") or [],
                },
                "classic_devices_telemetry": {
                    "pre": pre_telem,
                    "live": live_telem,
                    "gate_skill": gate_trig,
                    "sensor_skill": sensor_trig,
                    "deployments": {
                        "char_136_hsguma": {"pos": [5, 4], "ok": bool(d_hosh.get("ok", True))},
                        "char_180_amgoat": {"pos": [4, 4], "ok": bool(d_eyja.get("ok", True))},
                        "char_151_myrtle": {"pos": [2, 4], "ok": bool(d_myrt.get("ok", True))},
                        "trap_009_battery": dep_batt,
                        "trap_012_mine": dep_mine,
                    },
                    "pre_frame": int(st_pre.get("frame") or 0),
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(
                f"DONE [#37 Classic Devices] ({meta['elapsed_seconds']}s): "
                f"traps={pre_telem.get('traps')}->{live_telem.get('traps')} {live_telem.get('list')} | "
                f"gate={gate_trig} sensor={sensor_trig} | "
                f"enemies={meta['classic_devices_telemetry']['enemies_count']} kills={meta['classic_devices_telemetry']['kill_count']} "
                f"mae={meta['mae_pre_vs_live']} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        if slot_tmp_dir.exists():
            shutil.rmtree(slot_tmp_dir, ignore_errors=True)
    return meta


def main() -> int:
    ap = argparse.ArgumentParser(description="Benchmark #37: Zero-Donor Classic Early-Event & Ch.5-7 Devices All-Star")
    ap.add_argument("--slot", default="sw_b3", help="Warm slot name (default: sw_b3)")
    ap.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    ap.add_argument("--keep-warm", action="store_true", help="Keep warm Unity player alive after run")
    ap.add_argument("--dry-run", action="store_true", help="Validate & export portable bundle without Unity")
    args = ap.parse_args()
    run_benchmark(slot=args.slot, display=args.display, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
