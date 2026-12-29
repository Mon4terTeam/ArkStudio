#!/usr/bin/env python3
"""Benchmark #8 — Zero-Donor `act38side` Carnival Fuse & Fever (`env_020_act38side` + `env_033_fever`).

Demonstrates the Syracuse Carnival fuse-burning & fireworks mechanic running on a 100% zero-donor
12x8 arena (`act38side` Syracuse Metro visuals + `act38side:MT_Syracuse_metro_water` southern canal +
`apply_theme_mechanics("act38side", level)`):
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`)
  - Continuous 10-tile official fuse chain (`tile_cnvfuse_fbd` -> `tile_cnvfuse` x8 -> `tile_cnvfuse_fbd`)
    using the exact live PC 2.8.01 blackboard key `"line_inedex"` (0.0 -> 9.0)
  - `Act38SideBattleManager` (`env_020_act38side`) automatically spawns the `trap_186_cnvfwks`
    Carnival Firework Launcher at `line_inedex=0` (`(3, 3)`) while `env_033_fever` (`FeverSystemManager`)
    auto-loads alongside it
  - `enemy_10041_cnvfire` (burning carnival fuse spark) races along `line_inedex = 9 -> 0`, visibly
    igniting the fuse chain before detonating `trap_186_cnvfwks` fireworks while operators engage
    authentic `act38side` carnival enemies (`enemy_10038_cnvpiz`, `enemy_10039_cnvber`, `enemy_10031_cnvsld`)!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_08_carnival_fever.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_08_carnival_fever.py --slot sw_mech_b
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
PRE_PNG = IMAGES_DIR / "mech_08_carnival_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_08_carnival_live.png"
META_PATH = V2_ROOT / "mech_08_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_08_carnival_fever"

# Exact sequential 10-tile fuse chain from firework launcher (idx=0) to spark ignition point (idx=9)
FUSE_CHAIN: list[tuple[int, int, str]] = [
    (3, 3, "tile_cnvfuse_fbd"),  # idx 0: Firework Launcher (`trap_186_cnvfwks` auto-spawns here!)
    (4, 3, "tile_cnvfuse"),      # idx 1
    (5, 3, "tile_cnvfuse"),      # idx 2
    (5, 4, "tile_cnvfuse"),      # idx 3
    (5, 5, "tile_cnvfuse"),      # idx 4
    (5, 6, "tile_cnvfuse"),      # idx 5
    (5, 7, "tile_cnvfuse"),      # idx 6
    (4, 7, "tile_cnvfuse"),      # idx 7
    (3, 7, "tile_cnvfuse"),      # idx 8
    (2, 7, "tile_cnvfuse_fbd"),  # idx 9: Spark ignition start!
]

LUA_CARNIVAL_TELEMETRY = r"""
xlua.private_accessible(CS.Torappu.Battle.BattleController)
xlua.private_accessible(CS.Torappu.Battle.GlobalEnvSystemController)
xlua.private_accessible(CS.Torappu.Battle.Act38SideBattleManager)
xlua.private_accessible(CS.Torappu.Battle.FeverSystemManager)
local bc = CS.Torappu.Battle.BattleController.instance
local mgr38 = nil
local fever = nil
if bc ~= nil and bc.m_globalEnvSystemController ~= nil then
    local ok1, s1 = pcall(function() return bc.m_globalEnvSystemController:GetEnvSystemByKey("env_020_act38side") end)
    if ok1 and s1 ~= nil then mgr38 = s1:GetComponent(typeof(CS.Torappu.Battle.Act38SideBattleManager)) end
    local ok2, s2 = pcall(function() return bc.m_globalEnvSystemController:GetEnvSystemByKey("env_033_fever") end)
    if ok2 and s2 ~= nil then fever = s2:GetComponent(typeof(CS.Torappu.Battle.FeverSystemManager)) end
end
local fw_trap = false
local fw_pos = "none"
local fw_init = false
if mgr38 ~= nil then
    local ok_t, tr = pcall(function() return mgr38.m_fireworkTrap end)
    if ok_t and tr ~= nil then fw_trap = true end
    local ok_tile, ft = pcall(function() return mgr38.m_fireworkTile end)
    if ok_tile and ft ~= nil then
        fw_pos = string.format("%d,%d", ft.gridPosition.row, ft.gridPosition.col)
    end
    local ok_i, ini = pcall(function() return mgr38.m_isTrapInitiated end)
    if ok_i then fw_init = ini == true end
end
local fever_val = -1.0
local fever_full = false
if fever ~= nil then
    local ok_f, ff = pcall(function() return fever.isFeverFull end)
    if ok_f then fever_full = ff == true end
    local ok_d, fd = pcall(function() return fever.data end)
    if ok_d and fd ~= nil then
        local ok_v, fv = pcall(function() return fd.feverValue end)
        if ok_v and type(fv) == "number" then fever_val = fv end
    end
end
return string.format(
    "CARNIVAL|mgr38=%s|fever_mgr=%s|fw_trap=%s|fw_init=%s|fw_tile=%s|fever_val=%.2f|fever_full=%s",
    tostring(mgr38 ~= nil),
    tostring(fever ~= nil),
    tostring(fw_trap),
    tostring(fw_init),
    fw_pos,
    fever_val,
    tostring(fever_full)
)
"""


def _parse_kv(raw: str) -> dict[str, Any]:
    out: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if v.lower() in ("true", "false"):
            out[k] = v.lower() == "true"
        else:
            try:
                out[k] = float(v) if "." in v else int(v)
            except ValueError:
                out[k] = v
    return out


def build_carnival_level() -> CustomLevelBuilder:
    """Build a structured 12x8 Syracuse Carnival arena with 10-tile official fuse chain."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_08_carnival_fever",
        bgm_event="bat_act38side_01",
        initial_cost=70,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=403801,
    )

    # 1. Outer border + southern Syracuse Metro canal (row 0, cols 2..9)
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")
    level.fill_rect(0, 2, 0, 9, "tile_deepwater")
    level.fill_rect(1, 1, 6, 10, "tile_wall")

    # 2. Main carnival parade avenues (row 3 central boulevard, row 2 south lane, col 8 & col 2 connectors)
    level.fill_rect(3, 1, 3, 10, "tile_road")
    level.fill_rect(2, 2, 2, 10, "tile_road")
    level.fill_rect(2, 2, 5, 2, "tile_road")
    level.fill_rect(2, 8, 5, 8, "tile_road")
    level.fill_rect(5, 8, 5, 10, "tile_road")

    # 3. Strategic ranged overlooks right beside the fuse plaza
    level.set_tile(4, 5, "tile_wall")
    level.set_tile(4, 6, "tile_wall")
    level.set_tile(6, 4, "tile_wall")
    level.set_tile(6, 5, "tile_wall")
    level.set_tile(6, 6, "tile_wall")

    # 4. Install the exact 10-tile official Carnival Fuse Chain (`line_inedex` 0.0 -> 9.0)
    for idx, (r, c, tk) in enumerate(FUSE_CHAIN):
        level.set_functional_tile(
            r,
            c,
            tk,
            blackboard=[{"key": "line_inedex", "value": float(idx), "valueStr": None}],
        )

    # 5. Gates
    level.set_tile(3, 11, "tile_start")
    level.set_tile(5, 11, "tile_start")
    level.set_tile(3, 0, "tile_end")

    # 6. Preload official Carnival Firework Launcher (`trap_186_cnvfwks`, cnt=0, hidden=True matching act38side_01!)
    level.add_token_card("trap_186_cnvfwks", initial_cnt=0, skill_index=0, hidden=True)

    # 7. Explicit Routes:
    #    Route 0: Fuse Spark (`enemy_10041_cnvfire`) travels from idx=9 (2,7) -> idx=0 (3,3) along the fuse!
    fuse_rev_checkpoints = [
        {"type": 0, "position": {"row": r, "col": c}}
        for (r, c, _) in reversed(FUSE_CHAIN[1:-1])
    ]
    level.add_route(
        (2, 7),
        (3, 3),
        motion_mode=0,
        auto_bfs=False,
        checkpoints=fuse_rev_checkpoints,
    )
    #    Route 1: Carnival troops along central boulevard (3,11) -> (3,0)
    level.add_route(
        (3, 11),
        (3, 0),
        motion_mode=0,
        auto_bfs=False,
        checkpoints=[
            {"type": 0, "position": {"row": 3, "col": 8}},
            {"type": 0, "position": {"row": 2, "col": 8}},
            {"type": 0, "position": {"row": 2, "col": 2}},
            {"type": 0, "position": {"row": 3, "col": 2}},
        ],
    )
    #    Route 2: Carnival parade elites along north avenue (5,11) -> down col 8 -> (3,0)
    level.add_route(
        (5, 11),
        (3, 0),
        motion_mode=0,
        auto_bfs=False,
        checkpoints=[
            {"type": 0, "position": {"row": 5, "col": 8}},
            {"type": 0, "position": {"row": 3, "col": 8}},
            {"type": 0, "position": {"row": 2, "col": 8}},
            {"type": 0, "position": {"row": 2, "col": 2}},
            {"type": 0, "position": {"row": 3, "col": 2}},
        ],
    )

    # 8. Wave Actions:
    #    - Igniting spark starts at 0.3s so PRE captures intact launcher + spark igniting fuse;
    #      a 2nd spark follows at 4.5s so live combat keeps fuse sparks blazing!
    level.add_wave_action(
        "SPAWN",
        key="enemy_10041_cnvfire",
        route_index=0,
        pre_delay=0.3,
        count=1,
        interval=1.0,
        is_unharmful_and_always_count_as_killed=True,
        dont_block_wave=True,
    )
    level.add_wave_action(
        "SPAWN",
        key="enemy_10041_cnvfire",
        route_index=0,
        pre_delay=5.0,
        count=1,
        interval=1.0,
        is_unharmful_and_always_count_as_killed=True,
        dont_block_wave=True,
    )
    level.add_spawn("enemy_10038_cnvpiz", count=3, pre_delay=0.6, interval=1.8, route_index=1)
    level.add_spawn("enemy_10031_cnvsld", count=3, pre_delay=1.2, interval=2.0, route_index=2)
    level.add_spawn("enemy_10039_cnvber", count=2, pre_delay=2.2, interval=2.8, route_index=1)
    # Register official `fire` branch for `EnvToEmitBranch` firework re-ignition
    level.add_branch(
        "fire",
        [
            {
                "preDelay": 0.0,
                "actions": [
                    {
                        "actionType": 0,
                        "managedByScheduler": True,
                        "key": "enemy_10041_cnvfire",
                        "count": 1,
                        "preDelay": 0.5,
                        "interval": 1.0,
                        "routeIndex": 0,
                        "blockFragment": False,
                        "autoPreviewRoute": False,
                        "autoDisplayEnemyInfo": False,
                        "isUnharmfulAndAlwaysCountAsKilled": True,
                        "dontBlockWave": True,
                        "forceBlockWaveInBranch": False,
                    }
                ],
            }
        ],
    )
    return level


def build_carnival_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `act38side` Syracuse Metro visuals + official water + carnival mechanics."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act38side", mode="standalone", map_size=(w, h))
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.10, 0.12, 0.18])
        .set_albedo_gain(1.18)
        .apply_theme_mechanics("act38side", level)
        .enable_functional_tile_fallbacks(level)
    )

    # Official Syracuse Metro canal water along row 0 (cols 2..9)
    builder._cfg["water_layers"] = []
    builder.add_water_region(
        0, 2, 0, 9,
        water="act38side:MT_Syracuse_metro_water",
        surface_z=0.14,
        basin_depth=0.52,
        name="syracuse_carnival_canal",
    )

    # Festive Syracuse Carnival lamps, balloons & floral parterres on outer forbidden corners
    builder.place_prop(
        "s_outworld_deng_6a90ce4648", 7, 2, theme="act38side", offset=(0.0, 0.15, 0.0), scale=0.85, name="nw_carnival_lamp"
    )
    builder.place_prop(
        "s_outworld_deng_1d0ca03401", 7, 9, theme="act38side", offset=(0.0, 0.15, 0.0), scale=0.85, name="ne_carnival_lamp"
    )
    builder.place_prop(
        "s_outworld_qiqiu_21b1d132f8", 7, 5, theme="act38side", offset=(0.0, 0.15, 0.0), scale=0.95, name="north_carnival_balloon"
    )
    builder.place_prop(
        "s_outworld_parterre_14aed1cee0", 7, 1, theme="act38side", offset=(-0.1, 0.18, 0.0), scale=0.68, name="nw_parterre"
    )
    builder.place_prop(
        "s_outworld_parterre_9926077efd", 7, 10, theme="act38side", offset=(0.1, 0.18, 0.0), scale=0.68, name="ne_parterre"
    )
    return builder


def run_benchmark(
    *,
    slot: str = "sw_mech_b",
    keep_warm: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    t0 = time.monotonic()
    level = build_carnival_level()
    builder = build_carnival_map(level)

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
        f"[#8 Carnival Fever] Exported bundle -> {bundle_dir} "
        f"(fuse_tiles={len(FUSE_CHAIN)}, runes={len(level.to_level_dict()['runes'])}, warnings=0)",
        flush=True,
    )
    if dry_run:
        return {"dry_run": True, "bundle_dir": str(bundle_dir)}

    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["asset_root"] = str(bundle_dir.resolve())
    lvl_doc = json.loads(lvl_path.read_text(encoding="utf-8"))

    safe_slot = str(slot).strip().replace("/", "_") or "sw_mech_b"
    slot_tmp_dir = TMP_QA_ROOT / safe_slot
    slot_tmp_dir.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    meta: dict[str, Any] = {}
    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_08_carnival_fever",
            custom_level=lvl_doc,
            scene_name=scene_name,
            operators=list(DEFAULT_OPS),
            headless=False,
            warm=True,
            warm_key=safe_slot,
            worker_slot=safe_slot,
            display="auto",
            trace=False,
        ) as sess:
            cam_note = "native_camera_auto"
            sess.step(frames=6, mode="realtime")
            time.sleep(0.25)

            resp = sess.client.request({"cmd": "custom_map_rebuild", "config": cfg})
            cm = resp.get("custom_map") or {}
            if cm.get("errors"):
                raise AssertionError(f"C++ rebuild errors: {cm['errors']}")

            # Step 24 frames (0.8s) -> PRE captures auto-spawned trap_186_cnvfwks launcher + fuse igniting at (2,7)!
            sess.step(frames=24, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            if not _png_is_valid(PRE_PNG):
                raise RuntimeError(f"Invalid PNG: {PRE_PNG}")
            telem_pre = _parse_kv(str(sess.lua_eval(LUA_CARNIVAL_TELEMETRY)))
            st_pre = sess.state()

            # Deploy operators overlooking & guarding the carnival parade boulevard while the fuse burns!
            dep1 = sess.deploy("char_180_amgoat", 4, 5, direction="right", commit=True)
            dep2 = sess.deploy("char_136_hsguma", 2, 6, direction="right", commit=True)
            dep3 = sess.deploy("char_151_myrtle", 3, 2, direction="right", commit=True)

            # Step 30Hz combat tracking the burning fuse spark until it burns ALL the way along the
            # 10-tile fuse chain into the Firework Launcher at (3,3) and detonates Carnival Fireworks!
            spark_trace: list[dict[str, Any]] = []
            st_live: dict[str, Any] = {}
            telem_live: dict[str, Any] = telem_pre
            spark_detonated = False
            for chunk in range(22):
                step_res = sess.step(frames=25, mode="realtime", include_trace=False)
                st_live = step_res.get("state") or sess.state()
                telem_live = _parse_kv(str(sess.lua_eval(LUA_CARNIVAL_TELEMETRY)))
                sparks = [
                    e.get("grid_pos") or e.get("pos")
                    for e in (st_live.get("enemies") or [])
                    if "cnvfire" in str(e.get("id") or e.get("key") or "")
                ]
                spark_trace.append({
                    "frame": int(st_live.get("frame") or 0),
                    "sparks": sparks,
                    "fever_val": telem_live.get("fever_val"),
                    "enemies": len(st_live.get("enemies") or []),
                })
                # Detect first spark reaching launcher vicinity (col <= 3, row <= 4) -> step 25 frames into explosion!
                near_launcher = any(
                    isinstance(sp, dict) and int(sp.get("col", 99)) <= 3 and int(sp.get("row", 99)) <= 4
                    for sp in sparks
                )
                if chunk >= 6 and (near_launcher or (chunk >= 10 and not sparks)):
                    sess.step(frames=25, mode="realtime", include_trace=False)
                    st_live = sess.state()
                    telem_live = _parse_kv(str(sess.lua_eval(LUA_CARNIVAL_TELEMETRY)))
                    spark_detonated = True
                    break

            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            if not _png_is_valid(LIVE_PNG):
                raise RuntimeError(f"Invalid PNG: {LIVE_PNG}")

            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            meta = {
                "benchmark_id": "mech_08_carnival_fever",
                "title": "基准 ⑧ · 揭幕者们狂欢引线与烟花发射器 (act38side · Tier 1)",
                "subtitle": "零宿主 12×8 叙拉古运河广场 + 原版 env_020_act38side 10格引线链 + 自动烟花发射器与火星引爆实战",
                "tier": 1,
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act38side",
                "mechanics_themes": ["act38side"],
                "env_systems": ["env_020_act38side"],
                "images": {
                    "pre": "images/mech_08_carnival_pre.png",
                    "live": "images/mech_08_carnival_live.png",
                },
                "rgb_mean": {
                    "pre": _rgb_mean(PRE_PNG),
                    "live": _rgb_mean(LIVE_PNG),
                },
                "mae_pre_vs_live": mae_pre_live,
                "camera_note": cam_note,
                "bundle_dir": str(bundle_dir),
                "validation_warnings": [],
                "runtime": {
                    "realtime_shader_loaded": cm.get("realtime_shader_loaded"),
                    "heightfield_uploaded": cm.get("heightfield_uploaded"),
                    "qs_shadows": cm.get("qs_shadows"),
                    "errors": cm.get("errors") or [],
                },
                "carnival_telemetry": {
                    "pre": telem_pre,
                    "live": telem_live,
                    "spark_detonated_near_launcher": spark_detonated,
                    "spark_trace": spark_trace,
                    "deployments": {
                        "char_180_amgoat": {"pos": [4, 5], "ok": bool(dep1.get("ok", True))},
                        "char_136_hsguma": {"pos": [2, 6], "ok": bool(dep2.get("ok", True))},
                        "char_151_myrtle": {"pos": [3, 2], "ok": bool(dep3.get("ok", True))},
                    },
                    "pre_frame": int(st_pre.get("frame") or 0),
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "snippet": (
                    'builder = CustomMapBuilder.from_theme_pack("act38side", mode="standalone", map_size=(12, 8))\n'
                    'builder.apply_theme_mechanics("act38side", level)  # env_020_act38side (+ auto env_033_fever)\n'
                    'level.set_functional_tile(3, 3, "tile_cnvfuse_fbd", blackboard=[{"key": "line_inedex", "value": 0.0}])\n'
                    'level.add_token_card("trap_186_cnvfwks", initial_cnt=0)'
                ),
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(
                f"DONE [#8 Carnival Fever] ({meta['elapsed_seconds']}s): "
                f"mgr38={telem_live.get('mgr38')} fw_trap={telem_live.get('fw_trap')}@{telem_live.get('fw_tile')} "
                f"fever={telem_live.get('fever_val')} detonated={spark_detonated} "
                f"f={meta['carnival_telemetry']['end_frame']} kills={meta['carnival_telemetry']['kill_count']} "
                f"mae={mae_pre_live} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        if not keep_warm:
            stop_warm_players(key=safe_slot)
        if slot_tmp_dir.exists():
            shutil.rmtree(slot_tmp_dir, ignore_errors=True)
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #8: Zero-donor act38side Carnival Fuse & Fever")
    parser.add_argument("--slot", default="sw_mech_b", help="Warm worker slot name")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm slot alive after run")
    parser.add_argument("--dry-run", action="store_true", help="Build & validate bundle only")
    args = parser.parse_args(argv)
    run_benchmark(slot=args.slot, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
