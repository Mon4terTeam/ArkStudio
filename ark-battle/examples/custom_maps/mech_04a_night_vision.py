#!/usr/bin/env python3
"""Benchmark #4A — Zero-Donor `act13side` Near Light Night Vision (`GAP-5` Dynamic HighlightCamera).

Demonstrates a 100% zero-donor 12x8 custom Kazimierz night arena running on a plain host
Zero-Shell `empty_scene` (which has ZERO baked HighlightCamera or HighlightTile):
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`)
  - Unified 3-Module Theme Adapter: `apply_theme_mechanics("act13side", level)` injects
    `map_tags=["night"]`, `globalBuffs=["night_map_default"]`, and C++ GAP-5
    `dynamic_highlight_camera_mode="night"` + `enable_env_lighting_bridge=True`
  - Authentic `NightMapController` darkness & deployment lock (dark tiles reject deploy;
    only tiles illuminated by `trap_048_neonlamp` or an operator's directional sight cone
    allow deployment!)
  - Captures before (`mech_04a_night_pre.png`) vs live 30Hz operator spotlight cones
    (`mech_04a_night_live.png`) + structured telemetry (`mech_04a_meta.json`).

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_04a_night_vision.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_04a_night_vision.py --slot sw_mech2
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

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
PRE_PNG = IMAGES_DIR / "mech_04a_night_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_04a_night_live.png"
META_PATH = V2_ROOT / "mech_04a_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_04a_night_vision"

LUA_NIGHT_TELEMETRY = r"""
xlua.private_accessible(CS.Torappu.Battle.Map)
xlua.private_accessible(CS.Torappu.Battle.Tile)
xlua.private_accessible(CS.Torappu.Rendering.HighlightTile)
xlua.private_accessible(CS.Torappu.Battle.NightMapController)
local m = CS.Torappu.Battle.Map.instance
local out = {
    has_night_ctrl = false,
    hl_tiles_total = 0,
    hl_tiles_lit = 0,
    lit_coords = {},
    bright_tiles_total = 0,
    active_hl_cameras = 0,
}
local cams = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Rendering.HighlightCamera))
if cams ~= nil then out.active_hl_cameras = cams.Length end
if m ~= nil then
    if m ~= nil then
        local ok_nc, nc = pcall(function() return m:GetController(CS.Torappu.MapTags.NIGHT) end)
        if ok_nc and nc ~= nil then out.has_night_ctrl = true end
    end
    for r = 0, m.height - 1 do
        for c = 0, m.width - 1 do
            local t = m:GetTile(CS.Torappu.GridPosition(r, c))
            if t ~= nil then
                local g = t._graphic
                if g ~= nil then
                    local hts = g:GetComponentsInChildren(typeof(CS.Torappu.Rendering.HighlightTile), true)
                    if hts ~= nil and hts.Length > 0 then
                        out.hl_tiles_total = out.hl_tiles_total + 1
                        local lit = false
                        for k = 0, hts.Length - 1 do
                            local ht = hts[k]
                            if ht ~= nil and ht.gameObject.activeInHierarchy then
                                local ok, st = pcall(function() return ht.crtStrength end)
                                if ok and type(st) == "number" and st > 0.05 then
                                    lit = true
                                end
                            end
                        end
                        if lit then
                            out.hl_tiles_lit = out.hl_tiles_lit + 1
                            table.insert(out.lit_coords, r .. "," .. c)
                        end
                    end
                end
            end
        end
    end
end
return string.format(
    "NIGHT_TELEM|ctrl=%s|cams=%d|hl_total=%d|hl_lit=%d|coords=%s",
    tostring(out.has_night_ctrl),
    out.active_hl_cameras,
    out.hl_tiles_total,
    out.hl_tiles_lit,
    table.concat(out.lit_coords, ";")
)
"""


def _parse_night_telem(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k == "ctrl":
            res["has_night_controller"] = v.lower() == "true"
        elif k in ("cams", "hl_total", "hl_lit"):
            res[k] = int(v)
        elif k == "coords":
            res["lit_coords"] = [c for c in v.split(";") if c]
    return res


def build_night_vision_level() -> CustomLevelBuilder:
    """Build a structured 12x8 Kazimierz Night Arena with neon pylon + functional tiles."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_04a_night_vision",
        bgm_event="bat_kazimierz2_2",
        initial_cost=65,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=401301,
    )

    # 1. Outer forbidden perimeter & raised north/south galleries
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")
    level.fill_rect(1, 1, 6, 10, "tile_wall")

    # 2. Twin Kazimierz avenues (row 3 main boulevard, row 5 north avenue) + cross-streets
    level.fill_rect(3, 1, 3, 10, "tile_road")
    level.fill_rect(5, 2, 5, 10, "tile_road")
    level.fill_rect(2, 2, 5, 2, "tile_road")
    level.fill_rect(2, 6, 5, 6, "tile_road")
    level.fill_rect(2, 9, 5, 9, "tile_road")
    level.fill_rect(1, 2, 1, 9, "tile_floor")

    # 3. Functional tiles placed across lit & initially-dark zones
    level.set_functional_tile(3, 5, "tile_healing")
    level.set_functional_tile(3, 7, "tile_bigforce")
    level.set_functional_tile(2, 4, "tile_defbreak")
    level.set_functional_tile(5, 6, "tile_smog")

    # 4. East enemy spawn gates & West objective gate
    level.set_tile(3, 11, "tile_start")
    level.set_tile(5, 11, "tile_start")
    level.set_tile(3, 0, "tile_end")

    # 5. Kazimierz Neon Lamp at (3, 3) illuminates its 5-tile diamond:
    #    (3,3) + (4,3) highland + (2,3) highland + (3,2) lowland + (3,4) lowland!
    level.add_trap("trap_048_neonlamp", 3, 3, direction="right", alias="neonlamp_west")
    # Also grant deployable Knight Candle cards for chaining sight into darkness
    level.add_token_card("trap_049_candle", initial_cnt=2)

    # 6. Auto-compute BFS routes & Kazimierz enemies
    level.auto_routes()
    level.add_spawn("enemy_1178_dscorp", count=4, pre_delay=0.3, interval=2.2, route_index=0)
    level.add_spawn("enemy_1179_aruarw", count=3, pre_delay=0.8, interval=2.6, route_index=1)
    level.add_spawn("enemy_1140_merhd", count=2, pre_delay=1.6, interval=3.2, route_index=0)
    return level


def build_night_vision_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build zero-donor `act13side` visual + lighting + explicit `mount_vision("night")` stack."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act13side", mode="standalone", map_size=(w, h))
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.05, 0.06, 0.10])
        .set_albedo_gain(1.24)
        .apply_theme_mechanics("act13side", level)
        .mount_vision("night")
        .enable_functional_tile_fallbacks(level)
    )

    # Crisp Kazimierz architectural skyline props along the outer forbidden corners
    builder.place_prop(
        "s_outworld_building_b587746514", 7, 1, theme="act13side", offset=(-0.15, 0.25, 0.0), scale=0.72, name="nw_kazimierz_tower"
    )
    builder.place_prop(
        "s_outworld_building_b587746514", 7, 10, theme="act13side", offset=(0.20, 0.25, 0.0), scale=0.72, name="ne_kazimierz_tower"
    )
    builder.place_prop(
        "s_outworld_light_44ade3d8a9", 7, 5, theme="act13side", offset=(0.0, 0.20, 0.0), scale=0.95, name="north_neon_pylon"
    )
    builder.place_prop(
        "s_outworld_thing_83509258b2", 0, 1, theme="act13side", offset=(-0.1, -0.1, 0.0), scale=0.9, name="sw_kiosk"
    )
    builder.place_prop(
        "s_outworld_thing_99a38873bf", 0, 10, theme="act13side", offset=(0.1, -0.1, 0.0), scale=0.9, name="se_kiosk"
    )
    return builder


def run_benchmark(
    *,
    slot: str = "sw_mech2",
    keep_warm: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    t0 = time.monotonic()
    level = build_night_vision_level()
    builder = build_night_vision_map(level)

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
        f"[4A Night Vision] Exported bundle -> {bundle_dir} "
        f"(tags={level.to_level_dict()['mapData']['tags']}, "
        f"gbuffs={[g['prefabKey'] for g in level.to_level_dict()['globalBuffs']]}, "
        f"hl_mode={builder.to_config().get('dynamic_highlight_camera_mode')}, warnings=0)",
        flush=True,
    )
    if dry_run:
        return {"dry_run": True, "bundle_dir": str(bundle_dir)}

    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["asset_root"] = str(bundle_dir.resolve())
    lvl_doc = json.loads(lvl_path.read_text(encoding="utf-8"))

    safe_slot = str(slot).strip().replace("/", "_") or "sw_mech2"
    slot_tmp_dir = TMP_QA_ROOT / safe_slot
    slot_tmp_dir.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    meta: dict[str, Any] = {}
    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_04a_night_vision",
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

            # Settle 24 frames (0.8s) so neonlamp + HighlightCamera render darkness & pylon cone
            sess.step(frames=24, mode="realtime")
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            if not _png_is_valid(PRE_PNG):
                raise RuntimeError(f"Invalid PNG: {PRE_PNG}")

            telem_pre = _parse_night_telem(str(sess.lua_eval(LUA_NIGHT_TELEMETRY)))

            # Verify NightMapController buildable lock: dark highland (4,8) blocked, lit highland (4,3) allowed
            bt_amgoat_pre = sess.buildable_tiles("char_180_amgoat").get("tiles") or []
            bt_pre_set = {(int(t["row"]), int(t["col"])) for t in bt_amgoat_pre}
            lit_4_3_allowed = (4, 3) in bt_pre_set
            dark_4_8_blocked = (4, 8) not in bt_pre_set

            # Deploy Eyjafjalla on neon-lit highland (4, 3) facing RIGHT -> casts large caster sight cone!
            dep1 = sess.deploy("char_180_amgoat", 4, 3, direction="right", commit=True)
            sess.step(frames=22, mode="realtime")

            # Deploy Hoshiguma on neon-lit lowland (3, 4) facing RIGHT -> casts melee sight beam & blocks!
            dep2 = sess.deploy("char_136_hsguma", 3, 4, direction="right", commit=True)
            sess.step(frames=22, mode="realtime")

            # Check chained sight-cone unlock: previously dark tiles (3, 6) & (4, 6) now lit by Eyja/Hoshi!
            bt_myrtle_mid = sess.buildable_tiles("char_151_myrtle").get("tiles") or []
            bt_mid_set = {(int(t["row"]), int(t["col"])) for t in bt_myrtle_mid}
            chained_deploy_pos = None
            for cand in [(3, 6), (3, 5), (5, 6), (3, 7)]:
                if cand in bt_mid_set:
                    chained_deploy_pos = cand
                    break
            dep3 = None
            if chained_deploy_pos is not None:
                dep3 = sess.deploy("char_151_myrtle", chained_deploy_pos[0], chained_deploy_pos[1], direction="right", commit=True)

            # Deploy Knight Candle (`trap_049_candle`) onto a newly-illuminated eastern tile
            # to chain a long Kazimierz spotlight beam deep into the eastern darkness!
            sess.step(frames=16, mode="realtime")
            dep_candle = None
            candle_pos = None
            try:
                bt_candle = sess.buildable_tiles("trap_049_candle").get("tiles") or []
                bt_cset = {(int(t["row"]), int(t["col"])) for t in bt_candle}
                # Prefer easternmost newly-illuminated tile for maximum forward spotlight reach
                for cand in sorted(bt_cset, key=lambda rc: (-rc[1], abs(rc[0] - 3))):
                    candle_pos = cand
                    break
                if candle_pos is not None:
                    res_c = sess.deploy("trap_049_candle", candle_pos[0], candle_pos[1], direction="right", commit=True)
                    dep_candle = {"pos": list(candle_pos), "dir": "right", "ok": bool(res_c.get("ok", True))}
                else:
                    dep_candle = {"ok": False, "error": "no_buildable_tile"}
            except Exception as exc:
                dep_candle = {"ok": False, "error": str(exc)}

            # Step 95 more frames (3.2s) of 30Hz combat + chained spotlight cone illumination
            step_res = sess.step(frames=95, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            if not _png_is_valid(LIVE_PNG):
                raise RuntimeError(f"Invalid PNG: {LIVE_PNG}")

            telem_live = _parse_night_telem(str(sess.lua_eval(LUA_NIGHT_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()

            env_bridge = cm.get("env_lighting") if isinstance(cm.get("env_lighting"), dict) else {}
            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)

            meta = {
                "benchmark_id": "mech_04a_night_vision",
                "title": "基准 ④A · 长夜临光零宿主夜战视野 (act13side)",
                "subtitle": "零借壳 empty_scene + C++ GAP-5 动态 HighlightCamera + NightMapController 实机照明与视野链部署",
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act13side",
                "mechanics_themes": ["act13side"],
                "images": {
                    "pre": "images/mech_04a_night_pre.png",
                    "live": "images/mech_04a_night_live.png",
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
                    "dynamic_highlight_camera_spawned": env_bridge.get(
                        "dynamic_highlight_camera_spawned",
                        cm.get("dynamic_highlight_camera_spawned"),
                    ),
                    "highlight_camera_mode": env_bridge.get("mode", cm.get("dynamic_highlight_camera_mode")),
                    "env_lighting_bridge": env_bridge,
                    "errors": cm.get("errors") or [],
                },
                "night_telemetry": {
                    "pre": telem_pre,
                    "live": telem_live,
                    "buildable_amgoat_pre_count": len(bt_pre_set),
                    "lit_tile_4_3_allowed_pre": lit_4_3_allowed,
                    "dark_tile_4_8_blocked_pre": dark_4_8_blocked,
                    "chained_deploy_pos": list(chained_deploy_pos) if chained_deploy_pos else None,
                    "deployments": {
                        "char_180_amgoat": {"pos": [4, 3], "dir": "right", "ok": bool(dep1.get("ok", True))},
                        "char_136_hsguma": {"pos": [3, 4], "dir": "right", "ok": bool(dep2.get("ok", True))},
                        "char_151_myrtle": (
                            {"pos": list(chained_deploy_pos), "dir": "right", "ok": bool(dep3.get("ok", True))}
                            if dep3 is not None and chained_deploy_pos is not None
                            else None
                        ),
                        "trap_049_candle": dep_candle,
                    },
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "snippet": (
                    'builder = CustomMapBuilder.from_theme_pack("act13side", mode="standalone", map_size=(12, 8))\n'
                    'builder.apply_theme_mechanics("act13side", level).mount_vision("night")\n'
                    'builder.enable_functional_tile_fallbacks(level)\n'
                    'level.add_trap("trap_048_neonlamp", 3, 3, direction="right")'
                ),
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(
                f"DONE [4A Night Vision] ({meta['elapsed_seconds']}s): "
                f"pre_lit={telem_pre.get('hl_lit')} -> live_lit={telem_live.get('hl_lit')} "
                f"dark(4,8)_blocked={dark_4_8_blocked} chained={chained_deploy_pos} "
                f"RGB pre={meta['rgb_mean']['pre']} live={meta['rgb_mean']['live']} "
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
    parser = argparse.ArgumentParser(description="Benchmark #4A: Zero-donor act13side Night Vision")
    parser.add_argument("--slot", default="sw_mech2", help="Warm worker slot name")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm slot alive after run")
    parser.add_argument("--dry-run", action="store_true", help="Build & validate bundle only")
    args = parser.parse_args(argv)
    run_benchmark(slot=args.slot, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
