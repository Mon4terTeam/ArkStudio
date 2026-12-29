#!/usr/bin/env python3
"""Benchmark #12 — Zero-Donor `act56side` Lucid Dream Chains (`env_056_act56side_dreamkeeper_manager_iter2`).

Demonstrates the `act56side` (星星不愿入睡) Lucid Dream Chains mechanic running on a 100% zero-donor
12x8 arena (`act56side` Morpheus starry garden visuals + `apply_theme_mechanics("act56side", level)`):
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`)
  - Official `env_056_act56side_dreamkeeper_manager_iter2` (`disable_sp_burst=1.0`, `sp_depletion_per_sec=-0.5`)
  - Luminous iridescent `tile_act56side_dream_road` (lowland) & `tile_act56side_dream_wall` (highland,
    styled cleanly from `act56side`'s `tile_wall` with Z-flush `0.004`!) carrying verified official
    blackboards (`atk=0.0`, `dreamer_periodic_sp=1.0`, `interval=4.0`, `sp_recovery_per_sec=0.5`)
  - Two official `trap_340_dctnode` Dream-Chain Nodes with `overrideTalents: DreamkeeperAura`
    matching official `act56side_08`
  - Verified live `act56side` dream enemies (`enemy_10244_dctdog`, `enemy_10245_dcttur`,
    `enemy_10246_dcttus`, `enemy_10249_dctthf`, `enemy_10252_dctmcn`) clashing with operators
    deployed directly onto starry dream tiles at 30Hz!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_12_lucid_dream.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_12_lucid_dream.py --slot sw_b2
"""
from __future__ import annotations

import argparse
import copy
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
PRE_PNG = IMAGES_DIR / "mech_12_dream_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_12_dream_live.png"
META_PATH = V2_ROOT / "mech_12_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_12_lucid_dream"

DREAM_TILE_BB: list[dict[str, Any]] = [
    {"key": "atk", "value": 0.0, "valueStr": None},
    {"key": "dreamer_periodic_sp", "value": 1.0, "valueStr": None},
    {"key": "interval", "value": 4.0, "valueStr": None},
    {"key": "sp_recovery_per_sec", "value": 0.5, "valueStr": None},
]

DREAM_ROAD_CELLS: list[tuple[int, int]] = [
    (3, 4), (4, 4),
    (3, 5), (4, 5),
    (3, 7), (4, 7),
]

DREAM_WALL_CELLS: list[tuple[int, int]] = [
    (5, 4), (5, 5),
    (2, 4), (2, 5),
]

LUA_DREAM_TELEMETRY = r"""
xlua.private_accessible(CS.Torappu.Battle.Map)
xlua.private_accessible(CS.Torappu.Battle.BattleController)
xlua.private_accessible(CS.Torappu.Battle.GlobalEnvSystemController)
local m = CS.Torappu.Battle.Map.instance
local bc = CS.Torappu.Battle.BattleController.instance
local env_ok = false
if bc ~= nil and bc.m_globalEnvSystemController ~= nil then
    local ok, s = pcall(function()
        return bc.m_globalEnvSystemController:GetEnvSystemByKey("env_056_act56side_dreamkeeper_manager_iter2")
    end)
    if ok and s ~= nil then env_ok = true end
end
local dream_roads = 0
local dream_walls = 0
if m ~= nil then
    for r = 0, m.height - 1 do
        for c = 0, m.width - 1 do
            local t = m:GetTile(CS.Torappu.GridPosition(r, c))
            if t ~= nil then
                if t.tileKey == "tile_act56side_dream_road" then
                    dream_roads = dream_roads + 1
                elseif t.tileKey == "tile_act56side_dream_wall" then
                    dream_walls = dream_walls + 1
                end
            end
        end
    end
end
local dct_nodes = 0
local op_sps = {}
if bc ~= nil and bc.m_characters ~= nil then
    for i = 0, bc.m_characters.Count - 1 do
        local ch = bc.m_characters[i]
        if ch ~= nil and ch.data ~= nil then
            local cid = tostring(ch.data.charId)
            if cid == "trap_340_dctnode" then
                dct_nodes = dct_nodes + 1
            elseif string.sub(cid, 1, 5) == "char_" then
                local sp = -1
                local ok_s, sk = pcall(function() return ch.skill and ch.skill.sp and ch.skill.sp.value end)
                if ok_s and type(sk) == "number" then sp = sk end
                table.insert(op_sps, string.format("%s=%.1f", cid, sp))
            end
        end
    end
end
table.sort(op_sps)
return string.format(
    "DREAM12|env=%s|dream_road=%d|dream_wall=%d|dct_nodes=%d|ops=%s",
    tostring(env_ok),
    dream_roads,
    dream_walls,
    dct_nodes,
    table.concat(op_sps, ",")
)
"""


def _parse_dream_telem(raw: str) -> dict[str, Any]:
    out: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k == "env":
            out["env_active"] = v.lower() == "true"
        elif k in ("dream_road", "dream_wall", "dct_nodes"):
            out[k] = int(v)
        elif k == "ops":
            out["operator_sp"] = [x for x in v.split(",") if x]
    return out


def build_lucid_dream_level() -> CustomLevelBuilder:
    """Build a structured 12x8 Morpheus Starry Dream Park with dream tiles & Dream-Chain Nodes."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_12_lucid_dream",
        bgm_event="bat_act56side_01",
        initial_cost=75,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=560812,
    )

    # 1. Outer storybook hedge perimeter + raised pearlescent dream terraces
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")
    level.fill_rect(1, 1, 6, 10, "tile_wall")

    # 2. Central emerald dream lawn (rows 2..5, cols 1..10)
    level.fill_rect(2, 1, 5, 10, "tile_road")
    # Framing highland pedestals for dream-wall operators & dream-chain nodes
    for r, c in [(5, 3), (5, 4), (5, 5), (5, 6), (2, 3), (2, 4), (2, 5), (2, 6)]:
        level.set_tile(r, c, "tile_wall")

    # 3. Install official starry dream tiles (lowland road + highland wall) with exact act56side blackboards
    for r, c in DREAM_ROAD_CELLS:
        level.set_functional_tile(
            r, c, "tile_act56side_dream_road",
            blackboard=copy.deepcopy(DREAM_TILE_BB),
        )
    for r, c in DREAM_WALL_CELLS:
        level.set_functional_tile(
            r, c, "tile_act56side_dream_wall",
            blackboard=copy.deepcopy(DREAM_TILE_BB),
        )

    # 4. Gates (East dream rift -> West starry sanctuary)
    level.set_tile(3, 11, "tile_start")
    level.set_tile(4, 11, "tile_start")
    level.set_tile(3, 0, "tile_end")
    level.set_tile(4, 0, "tile_end")

    # 5. Two official `trap_340_dctnode` Dream-Chain Nodes on the north & south dream terraces
    level.add_trap("trap_340_dctnode", 6, 6, direction="DOWN", alias="trap_340_dctnode#1")
    level.add_trap("trap_340_dctnode", 1, 6, direction="UP", alias="trap_340_dctnode#2")

    # 6. Auto-compute BFS routes & spawn verified live act56side dream enemies
    level.auto_routes()
    level.add_spawn("enemy_10244_dctdog", count=4, pre_delay=0.3, interval=1.8, route_index=0)
    level.add_spawn("enemy_10245_dcttur", count=3, pre_delay=0.9, interval=2.2, route_index=1)
    level.add_spawn("enemy_10246_dcttus", count=2, pre_delay=1.8, interval=2.8, route_index=0)
    level.add_spawn("enemy_10249_dctthf", count=2, pre_delay=2.4, interval=2.6, route_index=1)
    level.add_spawn("enemy_10252_dctmcn", count=2, pre_delay=3.2, interval=3.0, route_index=0)
    return level


def build_lucid_dream_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `act56side` Morpheus starry park visuals + Lucid Dream mechanics."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act56side", mode="standalone", map_size=(w, h))
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.11, 0.14, 0.22])
        .set_albedo_gain(1.14)
        .apply_theme_mechanics("act56side", level)
        .enable_functional_tile_fallbacks(level)
    )

    # Official act56side storybook park topiaries & dreamy giraffe sign along the south terrace
    builder.place_prop(
        "s_outworld_parterre_07cf8c0e7a", 0, 2, theme="act56side",
        offset=(0.0, -0.05, 0.0), scale=0.65, name="sw_dream_cypress",
    )
    builder.place_prop(
        "s_outworld_parterre_2f4bd6579f", 0, 9, theme="act56side",
        offset=(0.0, -0.05, 0.0), scale=0.65, name="se_dream_cypress",
    )
    builder.place_prop(
        "s_outworld_lulu_be5afedf3e", 0, 5, theme="act56side",
        offset=(0.0, -0.05, 0.0), scale=0.65, name="s_dream_sign",
    )
    return builder


def run_benchmark(
    *,
    slot: str = "sw_b2",
    display: str = "auto",
    keep_warm: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    t0 = time.monotonic()
    level = build_lucid_dream_level()
    builder = build_lucid_dream_map(level)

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
        f"[#12 Lucid Dream] Exported bundle -> {bundle_dir} "
        f"(dream_road={len(DREAM_ROAD_CELLS)}, dream_wall={len(DREAM_WALL_CELLS)}, warnings=0)",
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
            stage="custom_mech_12_lucid_dream",
            custom_level=lvl_doc,
            scene_name=scene_name,
            operators=list(DEFAULT_OPS),
            headless=False,
            warm=True,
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

            # Step 24 frames (0.8s) -> PRE shows glowing starry dream tiles & twin trap_340_dctnode carts
            sess.step(frames=24, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            assert _png_is_valid(PRE_PNG), f"Invalid PRE screenshot: {PRE_PNG}"
            pre_rgb = _rgb_mean(PRE_PNG)
            pre_telem = _parse_dream_telem(str(sess.lua_eval(LUA_DREAM_TELEMETRY)))
            st_pre = sess.state()

            # Deploy operators directly onto starry dream tiles to activate Lucid Dream interactions!
            d1 = sess.deploy("char_136_hsguma", 3, 4, direction="right", commit=True)
            d2 = sess.deploy("char_180_amgoat", 5, 4, direction="right", commit=True)
            d3 = sess.deploy("char_151_myrtle", 4, 4, direction="right", commit=True)
            print(f"  [deploy] hsguma={d1.get('ok')} amgoat={d2.get('ok')} myrtle={d3.get('ok')}", flush=True)

            # Step 330 frames (11.0s at 30Hz) in 30-frame chunks so dream enemies clash inside dream tiles!
            step_res: dict[str, Any] = {}
            for _ in range(11):
                step_res = sess.step(frames=30, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            assert _png_is_valid(LIVE_PNG), f"Invalid LIVE screenshot: {LIVE_PNG}"
            live_rgb = _rgb_mean(LIVE_PNG)
            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            live_telem = _parse_dream_telem(str(sess.lua_eval(LUA_DREAM_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()
            chars_pre = st_pre.get("characters") or []
            chars_live = st_live.get("characters") or []
            pre_telem["dct_nodes"] = sum(1 for c in chars_pre if "dctnode" in str(c.get("id") or c.get("key") or ""))
            live_telem["dct_nodes"] = sum(1 for c in chars_live if "dctnode" in str(c.get("id") or c.get("key") or ""))
            live_telem["operator_sp"] = [
                f"{c.get('id') or c.get('key')}={round(float(c.get('sp') or 0.0), 1)}"
                for c in chars_live
                if str(c.get("id") or c.get("key") or "").startswith("char_")
            ]

            meta = {
                "benchmark_id": "mech_12_lucid_dream",
                "title": "基准 ⑫ · 星星不愿入睡梦境链路与星光字格 (act56side · Tier 1)",
                "subtitle": "零宿主 12×8 梦境游园 + env_056_act56side_dreamkeeper_manager_iter2 + 原版星光梦境格与双梦境节点",
                "tier": 1,
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act56side",
                "mechanics_themes": ["act56side"],
                "env_systems": ["env_056_act56side_dreamkeeper_manager_iter2"],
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
                "dream_telemetry": {
                    "pre": pre_telem,
                    "live": live_telem,
                    "deployments": {
                        "char_136_hsguma": {"pos": [3, 4], "ok": bool(d1.get("ok", True))},
                        "char_180_amgoat": {"pos": [5, 4], "ok": bool(d2.get("ok", True))},
                        "char_151_myrtle": {"pos": [4, 4], "ok": bool(d3.get("ok", True))},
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
                f"DONE [#12 Lucid Dream] ({meta['elapsed_seconds']}s): "
                f"env={live_telem.get('env_active')} road={live_telem.get('dream_road')} wall={live_telem.get('dream_wall')} "
                f"dct_nodes={live_telem.get('dct_nodes')} ops={live_telem.get('operator_sp')} "
                f"enemies={meta['dream_telemetry']['enemies_count']} kills={meta['dream_telemetry']['kill_count']} "
                f"mae={meta['mae_pre_vs_live']} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        if not keep_warm:
            stop_warm_players(key=safe_slot)
        if slot_tmp_dir.exists():
            shutil.rmtree(slot_tmp_dir, ignore_errors=True)
    return meta


def main() -> int:
    ap = argparse.ArgumentParser(description="Benchmark #12: Zero-Donor act56side Lucid Dream Chains")
    ap.add_argument("--slot", default="sw_b2", help="Warm slot name (default: sw_b2)")
    ap.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    ap.add_argument("--keep-warm", action="store_true", help="Keep warm Unity player alive after run")
    ap.add_argument("--dry-run", action="store_true", help="Validate & export portable bundle without Unity")
    args = ap.parse_args()
    run_benchmark(slot=args.slot, display=args.display, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
