#!/usr/bin/env python3
"""Benchmark #11 — Zero-Donor `act34side_07` Seabed Netherbrand Creep (`CreepTile` + `trap_061_creep`).

Demonstrates the `act34side` (生路) / Stultifera Navis Seabed Netherbrand Creep mechanic running on
a 100% zero-donor 12x8 arena (`act34side_07` Aegir underwater citadel visuals + `MT_AGE_WaterEffect1`
deep-sea canals + `apply_theme_mechanics("act34side_07", level)`):
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`)
  - Contiguous `tile_creep` / `tile_creepf` (`CreepTile`) field seeded with 5 blooming `mode=1.0`
    Netherbrand origin tiles adjacent to 21 clean `mode=0.0` spreadable Aegir floor tiles
  - Official `trap_061_creep` Netherbrand controller + luminous golden `trap_155_aegiret` Aegir
    defense beacon + `trap_156_dsshell` Seaborn shells + `trap_157_bounc2` deployable token cards
  - Official `act34side_07:MT_AGE_WaterEffect1` (`Torappu/Scene/StylizedWaterDepth`) deep-sea canals
    framing the north & south edges of the Aegir citadel bridge
  - Verified live Seaborn enemies (`enemy_1230_dsbudr`, `enemy_1433_dsbasi`, `enemy_1434_dsshel`,
    `enemy_1436_dsdivi`, `enemy_1439_dslntf`) clashing with operators at 30Hz while Netherbrand
    creep visibly spreads across adjacent tiles!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_11_seabed_creep.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_11_seabed_creep.py --slot sw_b2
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
PRE_PNG = IMAGES_DIR / "mech_11_creep_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_11_creep_live.png"
META_PATH = V2_ROOT / "mech_11_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_11_seabed_creep"

# 5 blooming Netherbrand seed tiles (mode=1.0) on the eastern Seaborn breach
CREEP_SEED_CELLS: list[tuple[int, int]] = [
    (3, 9),
    (4, 9),
    (3, 8),
    (4, 8),
    (2, 8),
]

# Clean spreadable Netherbrand tiles (mode=0.0) across the central Aegir citadel hall
CREEP_CLEAN_CELLS: list[tuple[int, int]] = [
    (2, 5), (2, 6), (2, 7),
    (3, 2), (3, 3), (3, 4), (3, 5), (3, 6), (3, 7),
    (4, 2), (4, 3), (4, 4), (4, 5), (4, 6), (4, 7),
    (5, 5), (5, 6), (5, 7), (5, 8),
]

CREEP_FLOOR_CELLS: list[tuple[int, int]] = [
    (2, 9),
    (5, 9),
]

LUA_CREEP_TELEMETRY = r"""
xlua.private_accessible(CS.Torappu.Battle.Map)
xlua.private_accessible(CS.Torappu.Battle.DynamicBuffTile)
xlua.private_accessible(CS.Torappu.Battle.Tiles.CreepTile)
local m = CS.Torappu.Battle.Map.instance
local total_creep = 0
local active_mode1 = 0
local clean_mode0 = 0
local active_coords = {}
if m ~= nil then
    for r = 0, m.height - 1 do
        for c = 0, m.width - 1 do
            local t = m:GetTile(CS.Torappu.GridPosition(r, c))
            if t ~= nil and (t.tileKey == "tile_creep" or t.tileKey == "tile_creepf") then
                total_creep = total_creep + 1
                local mode = -1
                local ok_m, mv = pcall(function() return t.modeIndex end)
                if ok_m and type(mv) == "number" then
                    mode = mv
                else
                    local ok_m2, mv2 = pcall(function() return t._modeIndex end)
                    if ok_m2 and type(mv2) == "number" then mode = mv2 end
                end
                if mode == 1 then
                    active_mode1 = active_mode1 + 1
                    table.insert(active_coords, string.format("(%d,%d)", r, c))
                elseif mode == 0 then
                    clean_mode0 = clean_mode0 + 1
                end
            end
        end
    end
end
local bc = CS.Torappu.Battle.BattleController.instance
local traps = 0
if bc ~= nil and bc.m_characters ~= nil then
    for i = 0, bc.m_characters.Count - 1 do
        local ch = bc.m_characters[i]
        if ch ~= nil and ch.data ~= nil and string.sub(tostring(ch.data.charId), 1, 5) == "trap_" then
            traps = traps + 1
        end
    end
end
return string.format(
    "CREEP11|total=%d|active=%d|clean=%d|traps=%d|coords=%s",
    total_creep,
    active_mode1,
    clean_mode0,
    traps,
    table.concat(active_coords, ";")
)
"""


def _parse_creep_telem(raw: str) -> dict[str, Any]:
    out: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k in ("total", "active", "clean", "traps"):
            out[k] = int(v)
        elif k == "coords":
            out["active_coords"] = [x for x in v.split(";") if x]
    return out


def build_seabed_creep_level() -> CustomLevelBuilder:
    """Build a structured 12x8 Aegir Seabed Citadel with spreading Netherbrand Creep."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_11_seabed_creep",
        bgm_event="bat_act34side_01",
        initial_cost=75,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=340711,
    )

    # 1. Outer deep-sea perimeter (rows 0 & 7 cols 1..10 are recessed water canals)
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")
    level.fill_rect(0, 1, 0, 10, "tile_empty")
    level.fill_rect(7, 1, 7, 10, "tile_empty")

    # 2. Raised Aegir citadel walls framing the central bridge (rows 1 & 6)
    level.fill_rect(1, 1, 6, 10, "tile_wall")

    # 3. Central Aegir bridge lanes (rows 2..5, cols 1..10)
    level.fill_rect(2, 1, 5, 10, "tile_road")
    # Tactical highland bastion pillars for ranged operators
    for r, c in [(5, 2), (5, 3), (5, 4), (2, 2), (2, 3), (2, 4)]:
        level.set_tile(r, c, "tile_wall")

    # 4. Install official CreepTile (`tile_creep` & `tile_creepf`) field with mode=1.0 seeds + mode=0.0 targets
    for r, c in CREEP_CLEAN_CELLS:
        level.set_functional_tile(
            r, c, "tile_creep",
            blackboard=[{"key": "mode", "value": 0.0, "valueStr": None}],
        )
    for r, c in CREEP_FLOOR_CELLS:
        level.set_functional_tile(
            r, c, "tile_creepf",
            blackboard=[{"key": "mode", "value": 0.0, "valueStr": None}],
        )
    for r, c in CREEP_SEED_CELLS:
        level.set_functional_tile(
            r, c, "tile_creep",
            blackboard=[{"key": "mode", "value": 1.0, "valueStr": None}],
        )

    # 5. Gates (East Seaborn breach -> West Aegir core)
    level.set_tile(3, 11, "tile_start")
    level.set_tile(4, 11, "tile_start")
    level.set_tile(3, 0, "tile_end")
    level.set_tile(4, 0, "tile_end")

    # 6. Official act34side Netherbrand controller & Aegir / Seaborn traps (matching act34side_06/07!)
    level.add_trap("trap_061_creep", 0, 0, direction="UP", alias="trap_061_creep#1")
    level.add_trap("trap_155_aegiret", 5, 4, direction="RIGHT", alias="trap_155_aegiret#1")
    level.add_trap("trap_156_dsshell", 3, 7, direction="UP", alias="trap_156_dsshell#1")
    level.add_trap("trap_156_dsshell", 5, 7, direction="UP", alias="trap_156_dsshell#2")
    level.add_token_card("trap_157_bounc2", initial_cnt=4, skill_index=0)

    # 7. Auto-compute BFS routes & spawn verified live Seaborn enemies (incl. enemy_1230_dsbudr creeper!)
    level.auto_routes()
    level.add_spawn("enemy_1230_dsbudr", count=3, pre_delay=0.3, interval=2.2, route_index=0)
    level.add_spawn("enemy_1230_dsbudr", count=3, pre_delay=0.8, interval=2.4, route_index=1)
    level.add_spawn("enemy_1433_dsbasi", count=4, pre_delay=1.2, interval=1.8, route_index=0)
    level.add_spawn("enemy_1434_dsshel", count=2, pre_delay=2.0, interval=2.8, route_index=1)
    level.add_spawn("enemy_1436_dsdivi", count=2, pre_delay=2.6, interval=3.0, route_index=0)
    level.add_spawn("enemy_1439_dslntf", count=2, pre_delay=3.2, interval=3.2, route_index=1)
    return level


def build_seabed_creep_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `act34side_07` Aegir underwater citadel visuals + MT_AGE_WaterEffect1 canals."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act34side_07", mode="standalone", map_size=(w, h))
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.07, 0.11, 0.16])
        .set_albedo_gain(1.22)
        .apply_theme_mechanics("act34side_07", level)
        .enable_functional_tile_fallbacks(level)
    )

    # Official Aegir deep-sea water canals framing north & south citadel bridge edges
    builder.add_water_region(
        7, 1, 7, 10,
        water="act34side_07:MT_AGE_WaterEffect1",
        surface_z=0.14,
        basin_depth=0.55,
        name="aegir_north_canal",
        map_size=(w, h),
    )
    builder.add_water_region(
        0, 1, 0, 10,
        water="act34side_07:MT_AGE_WaterEffect1",
        surface_z=0.14,
        basin_depth=0.55,
        name="aegir_south_canal",
        map_size=(w, h),
    )

    # Official act34side_07 Aegir architectural statues & small doors on bastion corners
    builder.place_prop(
        "s_outworld_diaosu_8d2660a51e", 6, 1, theme="act34side_07",
        offset=(0.0, 0.0, 0.0), scale=0.88, name="nw_aegir_statue",
    )
    builder.place_prop(
        "s_outworld_diaosu_99fbf723dc", 6, 10, theme="act34side_07",
        offset=(0.0, 0.0, 0.0), scale=0.88, name="ne_aegir_statue",
    )
    builder.place_prop(
        "s_outworld_smalldoor_aff10cb49f", 1, 1, theme="act34side_07",
        offset=(0.0, -0.08, 0.0), scale=0.72, name="sw_aegir_gate",
    )
    builder.place_prop(
        "s_outworld_smalldoor_f8e51e4044", 1, 10, theme="act34side_07",
        offset=(0.0, -0.08, 0.0), scale=0.72, name="se_aegir_gate",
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
    level = build_seabed_creep_level()
    builder = build_seabed_creep_map(level)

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
        f"[#11 Seabed Creep] Exported bundle -> {bundle_dir} "
        f"(seed_creep={len(CREEP_SEED_CELLS)}, clean_creep={len(CREEP_CLEAN_CELLS) + len(CREEP_FLOOR_CELLS)}, warnings=0)",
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
            stage="custom_mech_11_seabed_creep",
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

            # Step 24 frames (0.8s) -> PRE shows 5 initial blooming Netherbrand seed tiles + Aegir canals
            sess.step(frames=24, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            assert _png_is_valid(PRE_PNG), f"Invalid PRE screenshot: {PRE_PNG}"
            pre_rgb = _rgb_mean(PRE_PNG)
            pre_telem = _parse_creep_telem(str(sess.lua_eval(LUA_CREEP_TELEMETRY)))
            st_pre = sess.state()

            # Deploy operators holding the Aegir citadel line against spreading Netherbrand & Seaborn
            d1 = sess.deploy("char_136_hsguma", 3, 3, direction="right", commit=True)
            d2 = sess.deploy("char_180_amgoat", 5, 3, direction="right", commit=True)
            d3 = sess.deploy("char_151_myrtle", 4, 2, direction="right", commit=True)
            print(f"  [deploy] hsguma={d1.get('ok')} amgoat={d2.get('ok')} myrtle={d3.get('ok')}", flush=True)

            # Step 510 frames (17.0s at 30Hz) in 30-frame chunks so CreepTile spreads Netherbrand visibly!
            step_res: dict[str, Any] = {}
            for _ in range(17):
                step_res = sess.step(frames=30, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            assert _png_is_valid(LIVE_PNG), f"Invalid LIVE screenshot: {LIVE_PNG}"
            live_rgb = _rgb_mean(LIVE_PNG)
            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            live_telem = _parse_creep_telem(str(sess.lua_eval(LUA_CREEP_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()

            meta = {
                "benchmark_id": "mech_11_seabed_creep",
                "title": "基准 ⑪ · 生路海底溟痕蔓延与阿戈尔防线 (act34side_07 · Tier 1)",
                "subtitle": "零宿主 12×8 阿戈尔水下要塞 + MT_AGE_WaterEffect1 深海水道 + CreepTile 溟痕实机扩散与海嗣交战",
                "tier": 1,
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act34side_07",
                "mechanics_themes": ["act34side_07"],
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
                    "water_layers_built": cm.get("water_layers_built"),
                    "errors": cm.get("errors") or [],
                },
                "creep_telemetry": {
                    "pre": pre_telem,
                    "live": live_telem,
                    "deployments": {
                        "char_136_hsguma": {"pos": [3, 3], "ok": bool(d1.get("ok", True))},
                        "char_180_amgoat": {"pos": [5, 3], "ok": bool(d2.get("ok", True))},
                        "char_151_myrtle": {"pos": [4, 2], "ok": bool(d3.get("ok", True))},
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
                f"DONE [#11 Seabed Creep] ({meta['elapsed_seconds']}s): "
                f"creep_active {pre_telem.get('active')}->{live_telem.get('active')} / {live_telem.get('total')} "
                f"traps={live_telem.get('traps')} enemies={meta['creep_telemetry']['enemies_count']} "
                f"kills={meta['creep_telemetry']['kill_count']} mae={meta['mae_pre_vs_live']} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        if not keep_warm:
            stop_warm_players(key=safe_slot)
        if slot_tmp_dir.exists():
            shutil.rmtree(slot_tmp_dir, ignore_errors=True)
    return meta


def main() -> int:
    ap = argparse.ArgumentParser(description="Benchmark #11: Zero-Donor act34side_07 Seabed Netherbrand Creep")
    ap.add_argument("--slot", default="sw_b2", help="Warm slot name (default: sw_b2)")
    ap.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    ap.add_argument("--keep-warm", action="store_true", help="Keep warm Unity player alive after run")
    ap.add_argument("--dry-run", action="store_true", help="Validate & export portable bundle without Unity")
    args = ap.parse_args()
    run_benchmark(slot=args.slot, display=args.display, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
