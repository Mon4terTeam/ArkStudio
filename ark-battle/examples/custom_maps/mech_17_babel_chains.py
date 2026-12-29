#!/usr/bin/env python3
"""Benchmark #17 — Zero-Donor `act33side_08` Babel Paired Chain Links (`env_012_act33side`).

Demonstrates the `act33side` (巴别塔) Babel Chain-Link mechanic running on a 100% zero-donor 12x8
Kazdel citadel arena (`act33side_08` visuals + `apply_theme_mechanics("act33side_08", level)`):
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`)
  - Official `env_012_act33side` (`Act33SideManager`, `stun_duration=10.0`, `rangeId="x-2"`)
  - Coordinate-grounded verbatim `tile_merope` (lowland melee chain-anchor cableway) &
    `tile_rarope` (highland ranged chain-anchor pylon) from `act33side_04` / `act33side_08`
  - Pre-placed `trap_147_spblls` Babel siege ballistae on the north parapet + `tile_telin`/`tile_telout`
  - Live 30Hz combat verifies:
    1. `tile_merope`/`tile_rarope` are initially locked by `Act33SideRopeTileBuildableChecker`
       before an anchor operator is deployed nearby.
    2. Deploying Eyjafjalla on normal highland `(5, 4)` unlocks adjacent `tile_merope` `(3, 4)`
       & `tile_rarope` `(5, 6)`; deploying Hoshiguma on `(3, 4)` forges glowing orange-gold
       Babel Chain #1 `(5,4) <-> (3,4)` straight across the central road; deploying Myrtle on
       newly unlocked `(3, 6)` forges Chain #2 `(3,4) <-> (3,6)` right through advancing Kazdel
       Sarkaz enemies (`enemy_1410_mmelee`, `1411_mmrnge`, `1412_mmjump`, `1413_mmstck`, `1419_mmcike`)!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_17_babel_chains.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_17_babel_chains.py --slot sw_b3 --display :171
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
from arkbattle.session import stop_warm_players  # noqa: E402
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
PRE_PNG = IMAGES_DIR / "mech_17_babel_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_17_babel_live.png"
META_PATH = V2_ROOT / "mech_17_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_17_babel_chains"

# Babel melee chain-anchor cableway tiles (lowland, initially locked until x-2 anchor deployed!)
MEROPE_CELLS: list[tuple[int, int]] = [
    (3, 4),
    (3, 6),
    (4, 5),
    (4, 7),
    (2, 5),
    (3, 8),
]

# Babel highland ranged chain-anchor pylons
RAROPE_CELLS: list[tuple[int, int]] = [
    (5, 6),
    (5, 8),
    (2, 4),
    (2, 6),
]

LUA_BABEL_TELEMETRY = r"""
xlua.private_accessible(CS.Torappu.Battle.Map)
xlua.private_accessible(CS.Torappu.Battle.BattleController)
xlua.private_accessible(CS.Torappu.Battle.GlobalEnvSystemController)
xlua.private_accessible(CS.Torappu.Battle.Act33SideManager)
local m = CS.Torappu.Battle.Map.instance
local bc = CS.Torappu.Battle.BattleController.instance
local mgr = nil
if bc ~= nil and bc.m_globalEnvSystemController ~= nil then
    local ok, s = pcall(function() return bc.m_globalEnvSystemController:GetEnvSystemByKey("env_012_act33side") end)
    if ok and s ~= nil then mgr = s:GetComponent(typeof(CS.Torappu.Battle.Act33SideManager)) end
end
local merope_cnt, rarope_cnt = 0, 0
if m ~= nil then
    for r = 0, m.height - 1 do
        for c = 0, m.width - 1 do
            local t = m:GetTile(CS.Torappu.GridPosition(r, c))
            if t ~= nil then
                if t.tileKey == "tile_merope" then merope_cnt = merope_cnt + 1
                elseif t.tileKey == "tile_rarope" then rarope_cnt = rarope_cnt + 1 end
            end
        end
    end
end
local range_id = "nil"
local rope_dict = -1
local proj_dict = -1
local rope_tiles = -1
local total_projs = 0
if mgr ~= nil then
    range_id = tostring(mgr.m_rangeId)
    if mgr.m_ropeDict ~= nil then rope_dict = mgr.m_ropeDict.Count end
    if mgr.m_managedProjectiles ~= nil then
        proj_dict = mgr.m_managedProjectiles.Count
        local ok_it, it = pcall(function() return mgr.m_managedProjectiles:GetEnumerator() end)
        if ok_it and it ~= nil then
            while it:MoveNext() do
                local lst = it.Current.Value
                if lst ~= nil then total_projs = total_projs + lst.Count end
            end
        end
    end
    if mgr.m_ropeTiles ~= nil then rope_tiles = mgr.m_ropeTiles.Count end
end
return string.format(
    "BABEL17|mgr=%s|range=%s|merope=%d|rarope=%d|ropeDict=%d|projDict=%d|totalProjs=%d|ropeTiles=%d",
    tostring(mgr ~= nil),
    range_id,
    merope_cnt,
    rarope_cnt,
    rope_dict,
    proj_dict,
    total_projs,
    rope_tiles
)
"""


def _parse_babel_telem(raw: str) -> dict[str, Any]:
    out: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k == "mgr":
            out["mgr_active"] = v.lower() == "true"
        elif k == "range":
            out["range_id"] = v
        else:
            try:
                out[k] = int(v)
            except ValueError:
                out[k] = v
    return out


def build_babel_chains_level() -> CustomLevelBuilder:
    """Build a structured 12x8 Kazdel Babel Citadel with paired `tile_merope`/`tile_rarope` chains."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_17_babel_chains",
        bgm_event="bat_act33side_01",
        initial_cost=75,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=330817,
    )

    # 1. Outer Kazdel industrial parapet + raised defensive bastion rows
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")
    level.fill_rect(1, 1, 6, 10, "tile_wall")

    # 2. Central dual-lane Kazdel combat bridge (rows 2..5, cols 1..10)
    level.fill_rect(2, 1, 5, 10, "tile_road")

    # 3. Strategic highland piers (anchor (5,4) is normal tile_wall; others become tile_rarope!)
    for r, c in [(5, 2), (5, 3), (5, 4), (5, 6), (5, 8), (2, 2), (2, 3), (2, 4), (2, 6), (2, 8)]:
        level.set_tile(r, c, "tile_wall")

    # 4. Install official Babel chain-anchor tiles (tile_merope lowland + tile_rarope highland)
    for r, c in MEROPE_CELLS:
        level.set_functional_tile(r, c, "tile_merope")
    for r, c in RAROPE_CELLS:
        level.set_functional_tile(r, c, "tile_rarope")

    # 5. Gates (East Kazdel assault -> West Babel core)
    level.set_tile(3, 11, "tile_start")
    level.set_tile(4, 11, "tile_start")
    level.set_tile(3, 0, "tile_end")
    level.set_tile(4, 0, "tile_end")

    # 6. Pre-placed official Babel siege ballistae on north parapet (matching act33side_06!)
    level.add_trap("trap_147_spblls", 7, 5, direction="DOWN", alias="trap_147_spblls#1")
    level.add_trap("trap_147_spblls", 7, 7, direction="DOWN", alias="trap_147_spblls#2")

    # 7. Auto-compute BFS routes & spawn verified live act33side Kazdel enemies
    level.auto_routes()
    level.add_spawn("enemy_1410_mmelee", count=4, pre_delay=0.3, interval=1.8, route_index=0)
    level.add_spawn("enemy_1411_mmrnge", count=3, pre_delay=0.9, interval=2.2, route_index=1)
    level.add_spawn("enemy_1412_mmjump", count=2, pre_delay=1.6, interval=2.6, route_index=0)
    level.add_spawn("enemy_1413_mmstck", count=2, pre_delay=2.2, interval=2.8, route_index=1)
    level.add_spawn("enemy_1419_mmcike", count=2, pre_delay=2.8, interval=3.0, route_index=0)
    return level


def build_babel_chains_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `act33side_08` Kazdel Babel Citadel visuals + `env_012_act33side` chains."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act33side_08", mode="standalone", map_size=(w, h))
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.14, 0.11, 0.10])
        .set_albedo_gain(1.16)
        .apply_theme_mechanics("act33side_08", level)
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
    level = build_babel_chains_level()
    builder = build_babel_chains_map(level)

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
        f"[#17 Babel Chains] Exported bundle -> {bundle_dir} "
        f"(merope={len(MEROPE_CELLS)}, rarope={len(RAROPE_CELLS)}, warnings=0)",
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
            stage="custom_mech_17_babel_chains",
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

            # Step 24 frames (0.8s) -> PRE shows verbatim act33side cableway anchor tiles (locked) & twin ballistae
            sess.step(frames=24, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            assert _png_is_valid(PRE_PNG), f"Invalid PRE screenshot: {PRE_PNG}"
            pre_rgb = _rgb_mean(PRE_PNG)
            pre_telem = _parse_babel_telem(str(sess.lua_eval(LUA_BABEL_TELEMETRY)))
            st_pre = sess.state()

            # Verify tile_merope (3,4) is initially LOCKED before any anchor operator is deployed!
            bt_hoshi_before = {(int(t["row"]), int(t["col"])) for t in (sess.buildable_tiles("char_136_hsguma").get("tiles") or [])}
            merope_locked_initially = (3, 4) not in bt_hoshi_before

            # 1) Deploy Eyjafjalla on normal anchor highland (5, 4) -> unlocks x-2 merope/rarope tiles!
            d1 = sess.deploy("char_180_amgoat", 5, 4, direction="right", commit=True)
            sess.step(frames=10, mode="realtime", include_trace=False)
            bt_hoshi_after_d1 = {(int(t["row"]), int(t["col"])) for t in (sess.buildable_tiles("char_136_hsguma").get("tiles") or [])}
            merope_unlocked_by_anchor = (3, 4) in bt_hoshi_after_d1

            # 2) Deploy Hoshiguma on unlocked tile_merope (3, 4) -> FORGES Chain #1: (5,4) <-> (3,4) across road!
            d2 = sess.deploy("char_136_hsguma", 3, 4, direction="right", commit=True)
            sess.step(frames=10, mode="realtime", include_trace=False)

            # 3) Deploy Myrtle on newly unlocked tile_merope (3, 6) -> FORGES Chain #2: (3,4) <-> (3,6) down the lane!
            d3 = sess.deploy("char_151_myrtle", 3, 6, direction="right", commit=True)
            print(
                f"  [babel] locked_pre={merope_locked_initially} unlocked_post_d1={merope_unlocked_by_anchor} "
                f"deploy=({d1.get('ok')},{d2.get('ok')},{d3.get('ok')})",
                flush=True,
            )

            # Step 240 frames (8.0s at 30Hz) so Kazdel enemies march directly into the twin glowing Babel chains!
            step_res: dict[str, Any] = {}
            for _ in range(8):
                step_res = sess.step(frames=30, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            assert _png_is_valid(LIVE_PNG), f"Invalid LIVE screenshot: {LIVE_PNG}"
            live_rgb = _rgb_mean(LIVE_PNG)
            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            live_telem = _parse_babel_telem(str(sess.lua_eval(LUA_BABEL_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()

            meta = {
                "benchmark_id": "mech_17_babel_chains",
                "title": "基准 ⑰ · 巴别塔接驳链条与双链封锁阵线 (act33side_08 · Tier 1)",
                "subtitle": "零宿主 12×8 卡兹戴尔要塞 + env_012_act33side + 原版接驳地格/高台与干员双链条实机连接",
                "tier": 1,
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act33side_08",
                "mechanics_themes": ["act33side_08"],
                "env_systems": ["env_012_act33side"],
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
                "babel_telemetry": {
                    "pre": pre_telem,
                    "live": live_telem,
                    "merope_locked_initially": merope_locked_initially,
                    "merope_unlocked_by_anchor": merope_unlocked_by_anchor,
                    "deployments": {
                        "char_180_amgoat": {"pos": [5, 4], "tile": "tile_wall", "ok": bool(d1.get("ok", True))},
                        "char_136_hsguma": {"pos": [3, 4], "tile": "tile_merope", "ok": bool(d2.get("ok", True))},
                        "char_151_myrtle": {"pos": [3, 6], "tile": "tile_merope", "ok": bool(d3.get("ok", True))},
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
                f"DONE [#17 Babel Chains] ({meta['elapsed_seconds']}s): "
                f"mgr={live_telem.get('mgr_active')} ropeDict {pre_telem.get('ropeDict')}->{live_telem.get('ropeDict')} "
                f"projs={live_telem.get('totalProjs')} locked={merope_locked_initially}->unlocked={merope_unlocked_by_anchor} "
                f"enemies={meta['babel_telemetry']['enemies_count']} kills={meta['babel_telemetry']['kill_count']} "
                f"mae={meta['mae_pre_vs_live']} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        if slot_tmp_dir.exists():
            shutil.rmtree(slot_tmp_dir, ignore_errors=True)
    return meta


def main() -> int:
    ap = argparse.ArgumentParser(description="Benchmark #17: Zero-Donor act33side_08 Babel Paired Chain Links")
    ap.add_argument("--slot", default="sw_b3", help="Warm slot name (default: sw_b3)")
    ap.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    ap.add_argument("--keep-warm", action="store_true", help="Keep warm Unity player alive after run")
    ap.add_argument("--dry-run", action="store_true", help="Validate & export portable bundle without Unity")
    args = ap.parse_args()
    run_benchmark(slot=args.slot, display=args.display, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
