#!/usr/bin/env python3
"""Benchmark #33 — Dual-Mechanic Zero-Donor Mix: `main_17` Phase Transition Rifts × `act40side` Reunion Hearths.

Demonstrates TWO brand-new, non-conflicting Arknights event/mainline mechanisms running side-by-side on a
100% zero-donor 12x8 arena (`main_17-09` Ursus subterranean lab visuals):
  - **West Wing (`main_17-09` 相变临界 · 泄漏标记与异变体)**:
      * `env_v073_mainline17_ctrl` (`env_system_new` Chapter 17 Phase Transition controller)
      * Twin glowing neon-green tetrahedral `trap_329_rift` (泄漏标记) phase-leak prisms
      * Live Chapter 17 Ursus lab mutants (`enemy_10211_murad`, `10201_muinf`, `10203_mumag`, `10204_mudia`, `10205_mufly`, `10207_mubrut`)
  - **East Wing (`act40side` 相见欢 · 火灶 / 废弃火灶与“人间烟火”/“饮露餐风”)**:
      * `trap_211_cjgtow` (火灶 — `branch_id="summon_cjglon"` summoning `enemy_10061_cjglon` “人间烟火”)
      * `trap_212_cjbtow` (废弃火灶 — `branch_id="summon_cjblon"` summoning `enemy_10062_cjblon` “饮露餐风”)
      * Live Yan culinary apparitions (`enemy_10059_cjgfod`, `10060_cjbfod`, `10050_cjmeat`, `10053_cjman`, `10054_cjhot`)
      * Zero `HighlightCamera` night darkening (`act40side` preset cleanly fixed to `tier=0, highlight_camera_mode='none'`).

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_33_phase_hearth.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_33_phase_hearth.py --slot sw_b3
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
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports" / "custom_map_bundles" / "mech_33_phase_hearth"
PRE_PNG = IMAGES_DIR / "mech_33_phase_hearth_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_33_phase_hearth_live.png"
META_PATH = V2_DIR / "mech_33_meta.json"

LUA_PHASE_HEARTH_TELEMETRY = r"""
local rifts, gtows, btows = 0, 0, 0
local rift_sp, gtow_sp, btow_sp = -1, -1, -1
local ok_tr, traps = pcall(function()
  return CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Trap))
end)
if ok_tr and traps then
  for i = 0, traps.Length - 1 do
    local tr = traps[i]
    if tr and tr.data then
      local k = tostring(tr.data.id or "")
      local sp_v = -1
      pcall(function() sp_v = math.floor(tr.sp:AsFloat() * 10 + 0.5) / 10 end)
      if k == "trap_329_rift" then
        rifts = rifts + 1
        rift_sp = sp_v
      elseif k == "trap_211_cjgtow" then
        gtows = gtows + 1
        gtow_sp = sp_v
      elseif k == "trap_212_cjbtow" then
        btows = btows + 1
        btow_sp = sp_v
      end
    end
  end
end

local env17_cnt = 0
local ok_go, gos = pcall(function()
  return CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.UnityEngine.GameObject))
end)
if ok_go and gos then
  for i = 0, gos.Length - 1 do
    local nm = tostring(gos[i].name or "")
    if string.find(nm, "mainline17") or string.find(nm, "rift") or string.find(nm, "cjgtow") or string.find(nm, "cjbtow") then
      env17_cnt = env17_cnt + 1
    end
  end
end

local mu_cnt, cj_cnt, lon_cnt = 0, 0, 0
local ok_en, enemies = pcall(function()
  return CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
end)
if ok_en and enemies then
  for i = 0, enemies.Length - 1 do
    local e = enemies[i]
    local ek = ""
    pcall(function() ek = tostring(e.id or "") end)
    if string.find(ek, "_mu") then mu_cnt = mu_cnt + 1 end
    if string.find(ek, "_cj") then cj_cnt = cj_cnt + 1 end
    if string.find(ek, "cjglon") or string.find(ek, "cjblon") then lon_cnt = lon_cnt + 1 end
  end
end

return string.format(
  "PH33|rifts=%d|rift_sp=%.1f|gtows=%d|gtow_sp=%.1f|btows=%d|btow_sp=%.1f|env17=%d|mu=%d|cj=%d|lons=%d",
  rifts, rift_sp, gtows, gtow_sp, btows, btow_sp, env17_cnt, mu_cnt, cj_cnt, lon_cnt
)
"""


def _parse_ph_telem(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k.endswith("_sp"):
            res[k] = float(v)
        else:
            try:
                res[k] = int(v)
            except ValueError:
                res[k] = v
    return res


def build_phase_hearth_level() -> CustomLevelBuilder:
    """Build a 12x8 Zero-Donor Chapter 17 Phase-Rift Reactor × act40side Yan Culinary Hearth Arena."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_33_phase_hearth",
        bgm_event="bat_m17_01",
        initial_cost=85,
        max_cost=99,
        life_points=10,
        character_limit=9,
        random_seed=331740,
    )

    # 1. Outer forbidden frame & raised terracotta lab platforms
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")
    level.fill_rect(1, 1, 6, 10, "tile_wall")

    # 2. Symmetric dual-lane battlefield (Row 5 North Corridor + Row 2 South Corridor + vertical connectors)
    level.fill_rect(5, 1, 5, 10, "tile_road")
    level.fill_rect(2, 1, 2, 10, "tile_road")
    level.fill_rect(2, 3, 5, 3, "tile_road")   # West reactor crossway
    level.fill_rect(2, 5, 5, 6, "tile_road")   # Central convergence hall
    level.fill_rect(2, 9, 5, 9, "tile_road")   # East kitchen approach
    level.fill_rect(1, 5, 2, 6, "tile_road")   # Throat into shared Blue Box

    # 3. Spawn Gates & Shared Objective:
    #    - West Red Gates (5,0) & (2,0): Chapter 17 mutated Ursus lab creatures & leakage sources
    #    - East Red Gates (5,11) & (2,11): act40side culinary spirits feeding Good & Abandoned Hearths!
    #    - South-Center Blue Box (1,5)
    level.set_tile(5, 0, "tile_start")
    level.set_tile(2, 0, "tile_start")
    level.set_tile(5, 11, "tile_start")
    level.set_tile(2, 11, "tile_start")
    level.set_tile(1, 5, "tile_end")

    # 4. West Wing (`main_17` Phase Transition Rifts):
    #    - Twin glowing neon-green tetrahedral `trap_329_rift` prisms on raised reactor pedestals (4,2) & (3,2)
    level.add_trap("trap_329_rift", 4, 2, direction="right", alias="rift_nw", extra_bb=[{"key": "talent@sp", "value": 45.0, "valueStr": None}])
    level.add_trap("trap_329_rift", 3, 2, direction="right", alias="rift_sw", extra_bb=[{"key": "talent@sp", "value": 45.0, "valueStr": None}])

    # 5. East Wing (`act40side` Good Hearth `trap_211_cjgtow` + Abandoned Hearth `trap_212_cjbtow`):
    #    - `trap_211_cjgtow` (火灶) at (4,8) adjacent to North culinary lane (5,8) -> spawns `enemy_10061_cjglon`
    #    - `trap_212_cjbtow` (废弃火灶) at (3,8) adjacent to South culinary lane (2,8) -> spawns `enemy_10062_cjblon`
    level.add_trap(
        "trap_211_cjgtow",
        4,
        8,
        direction="left",
        alias="good_hearth_ne",
        extra_bb=[
            {"key": "hint_sp", "value": 8.0, "valueStr": None},
            {"key": "branch_id", "value": 0.0, "valueStr": "summon_cjglon"},
        ],
    )
    level.add_trap(
        "trap_212_cjbtow",
        3,
        8,
        direction="left",
        alias="bad_hearth_se",
        extra_bb=[
            {"key": "hint_sp", "value": 8.0, "valueStr": None},
            {"key": "branch_id", "value": 0.0, "valueStr": "summon_cjblon"},
        ],
    )

    # 6. Auto-routes:
    #    - Route 0: (5,0) -> (1,5)  [West North main_17]
    #    - Route 1: (2,0) -> (1,5)  [West South main_17]
    #    - Route 2: (5,11) -> (1,5) [East North act40side Good Hearth]
    #    - Route 3: (2,11) -> (1,5) [East South act40side Abandoned Hearth]
    level.auto_routes()
    r_glon = level.add_route((5, 8), (1, 5), checkpoints=[(5, 8), (5, 6), (2, 6), (1, 5)], auto_bfs=False)
    r_blon = level.add_route((2, 8), (1, 5), checkpoints=[(2, 8), (2, 6), (1, 5)], auto_bfs=False)

    # 7. Register authentic `act40side` hearth summon branches!
    level.add_branch(
        "summon_cjglon",
        [{"preDelay": 0.0, "actions": [{"actionType": 0, "key": "enemy_10061_cjglon", "routeIndex": r_glon, "count": 1}]}],
    )
    level.add_branch(
        "summon_cjblon",
        [{"preDelay": 0.0, "actions": [{"actionType": 0, "key": "enemy_10062_cjblon", "routeIndex": r_blon, "count": 1}]}],
    )

    # 8. Spawn Chapter 17 Ursus lab mutants (West) & act40side culinary spirits/dragons (East)!
    level.add_spawn("enemy_10211_murad", count=2, pre_delay=0.3, interval=2.8, route_index=0)
    level.add_spawn("enemy_10201_muinf", count=3, pre_delay=0.8, interval=1.8, route_index=0)
    level.add_spawn("enemy_10203_mumag", count=2, pre_delay=1.5, interval=2.2, route_index=1)
    level.add_spawn("enemy_10204_mudia", count=2, pre_delay=2.0, interval=2.5, route_index=1)
    level.add_spawn("enemy_10207_mubrut", count=1, pre_delay=3.2, interval=3.5, route_index=0)
    level.add_spawn("enemy_10205_mufly", count=2, pre_delay=2.6, interval=2.5, route_index=1)

    # East North (Good Hearth): `cjgfod` (饮啄) + `cjman` + `cjglon` (“人间烟火”)
    level.add_spawn("enemy_10059_cjgfod", count=4, pre_delay=0.3, interval=1.4, route_index=2)
    level.add_spawn("enemy_10053_cjman", count=2, pre_delay=1.6, interval=2.4, route_index=2)
    level.add_spawn("enemy_10061_cjglon", count=1, pre_delay=3.5, interval=4.0, route_index=2)
    # East South (Abandoned Hearth): `cjbfod` (无谓) + `cjhot` + `cjmeat` + `cjblon` (“饮露餐风”)
    level.add_spawn("enemy_10060_cjbfod", count=4, pre_delay=0.4, interval=1.4, route_index=3)
    level.add_spawn("enemy_10054_cjhot", count=2, pre_delay=1.8, interval=2.4, route_index=3)
    level.add_spawn("enemy_10050_cjmeat", count=2, pre_delay=2.4, interval=2.6, route_index=3)
    level.add_spawn("enemy_10062_cjblon", count=1, pre_delay=3.6, interval=4.0, route_index=3)
    return level


def build_phase_hearth_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `main_17-09` Ursus reactor visuals + `main_17-09` × `act40side` mechanics (zero HighlightCamera!)."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("main_17-09", mode="standalone", map_size=(w, h))
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.07, 0.10, 0.11])
        .set_albedo_gain(1.18)
        .apply_theme_mechanics("main_17-09", level)
        .apply_theme_mechanics("act40side", level)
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
    level = build_phase_hearth_level()
    builder = build_phase_hearth_map(level)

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

    print(
        f"[#33 Phase x Hearth] Exported bundle -> {bundle_dir} "
        f"(hl_mode={builder.to_config().get('dynamic_highlight_camera_mode')}, "
        f"branches={sorted((level.to_level_dict().get('branches') or {}).keys())}, warnings=0)",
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
            stage="custom_mech_33_phase_hearth",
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

            # Step 24 frames (0.8s) -> PRE captures twin neon-green Rifts & twin Yan Kitchen Hearths cleanly!
            sess.step(frames=24, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            assert _png_is_valid(PRE_PNG), f"Invalid PRE screenshot: {PRE_PNG}"
            pre_rgb = _rgb_mean(PRE_PNG)
            pre_telem = _parse_ph_telem(str(sess.lua_eval(LUA_PHASE_HEARTH_TELEMETRY)))
            st_pre = sess.state()

            # Deploy operators in center holding both Chapter 17 & act40side lanes!
            d_eyja = sess.deploy("char_180_amgoat", 4, 4, direction="left", commit=True)
            d_hosh = sess.deploy("char_136_hsguma", 5, 5, direction="right", commit=True)
            d_myrt = sess.deploy("char_151_myrtle", 2, 6, direction="right", commit=True)
            print(f"  [deploy] eyja={d_eyja.get('ok')} hosh={d_hosh.get('ok')} myrtle={d_myrt.get('ok')}", flush=True)

            # Step 300 frames (10.0s) in realtime so Rifts charge & emit phase anomalies,
            # culinary spirits feed the Hearths, and auspicious/ominous Yan dragons clash with operators!
            step_res: dict[str, Any] = {}
            for _ in range(10):
                step_res = sess.step(frames=30, mode="realtime", include_trace=False)

            # Try activating `trap_211_cjgtow` if ready (MANUAL skill `灶火起`)
            gtow_trig = "not_ready"
            try:
                sk_g = sess.skill("trap_211_cjgtow", commit=True)
                gtow_trig = f"triggered={sk_g.get('ok', True)}"
                step_res = sess.step(frames=30, mode="realtime", include_trace=False)
            except Exception as exc:
                gtow_trig = str(exc)[:80]
            print(f"  [gtow_skill] {gtow_trig}", flush=True)

            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            assert _png_is_valid(LIVE_PNG), f"Invalid LIVE screenshot: {LIVE_PNG}"
            live_rgb = _rgb_mean(LIVE_PNG)
            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            live_telem = _parse_ph_telem(str(sess.lua_eval(LUA_PHASE_HEARTH_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()

            meta = {
                "benchmark_id": "mech_33_phase_hearth",
                "title": "基准 ㉝ · 相变临界泄漏标记 × 相见欢双火灶烟火龙双机制混搭 (main_17 × act40side · Tier 1)",
                "subtitle": "零宿主 12×8 乌萨斯相变反应堆与炎国厨房火灶（env_v073_mainline17_ctrl + 双泄漏标记 × 火灶/废弃火灶 + 人间烟火/饮露餐风）",
                "tier": 1,
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "main_17-09",
                "mechanics_themes": ["main_17-09", "act40side"],
                "env_systems": ["env_v073_mainline17_ctrl"],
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
                "phase_hearth_telemetry": {
                    "pre": pre_telem,
                    "live": live_telem,
                    "gtow_skill": gtow_trig,
                    "deployments": {
                        "char_180_amgoat": {"pos": [4, 4], "ok": bool(d_eyja.get("ok", True))},
                        "char_136_hsguma": {"pos": [5, 5], "ok": bool(d_hosh.get("ok", True))},
                        "char_151_myrtle": {"pos": [2, 6], "ok": bool(d_myrt.get("ok", True))},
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
                f"DONE [#33 Phase x Hearth] ({meta['elapsed_seconds']}s): "
                f"rifts={live_telem.get('rifts')} (sp={pre_telem.get('rift_sp')}->{live_telem.get('rift_sp')}) env17={live_telem.get('env17')} | "
                f"gtows={live_telem.get('gtows')} (sp={live_telem.get('gtow_sp')}) btows={live_telem.get('btows')} (sp={live_telem.get('btow_sp')}) | "
                f"mu={live_telem.get('mu')} cj={live_telem.get('cj')} lons={live_telem.get('lons')} enemies={meta['phase_hearth_telemetry']['enemies_count']} "
                f"mae={meta['mae_pre_vs_live']} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        if slot_tmp_dir.exists():
            shutil.rmtree(slot_tmp_dir, ignore_errors=True)
    return meta


def main() -> int:
    ap = argparse.ArgumentParser(description="Benchmark #33: Zero-Donor main_17 Phase Transition x act40side Reunion Hearths")
    ap.add_argument("--slot", default="sw_b3", help="Warm slot name (default: sw_b3)")
    ap.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    ap.add_argument("--keep-warm", action="store_true", help="Keep warm Unity player alive after run")
    ap.add_argument("--dry-run", action="store_true", help="Validate & export portable bundle without Unity")
    args = ap.parse_args()
    run_benchmark(slot=args.slot, display=args.display, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
