#!/usr/bin/env python3
"""Benchmark #22 — Dual-Mechanic Zero-Donor Mix: `act43side` Red Velvet Film Studio × `act29side` Golden Harmonics.

Demonstrates TWO brand-new, non-conflicting Tier-1 Arknights event mechanics running side-by-side on
a 100% zero-donor 12x8 arena (`act43side` soundstage visuals + dual `env_system_new` stacking!):
  - **West Wing (`act43side` 红丝绒片场)**:
      * `env_031_act43side` (`Act43SideBattleManager`, `speed_scale=0.1`)
      * Twin gleaming red-white `trap_247_crfilm` studio film cameras (`tile_forbidden` mounts)
      * Matte-black studio floodlights `trap_248_crprop` dividing the active camera shooting zone
      * Verified live studio crew enemies (`enemy_10094_crstf`, `10096_crprp`, `10097_crshd`, `10100_crrol`)
  - **East Wing (`act29side` 崔林特尔梅之金调谐传送)**:
      * `env_008_act29side_audio_type_switcher` (`Act29SideManager` + official `act29side_battle_ui_plugin` HUD!)
      * Twin golden Leithanien gramophone conductor horns `trap_134_condtr` framed by `mapData.blockEdges`
      * Twin harmonic portal exits `trap_136_portlexi` (`interval=0.5`, activated via `duration_portal_active`)
        + deployable `trap_135_portlent` Harmonic Portal Entrance cards (`initial_cnt=3`)
      * Verified live Leithanien symphony enemies (`enemy_1371_ltnflu`, `1372_ltntpt`, `1375_ltnclr`, `1376_ltndru`)

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_22_film_harmony.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_22_film_harmony.py --slot sw_b3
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

V2_ROOT = ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview/custom_map_v2"
IMAGES_DIR = V2_ROOT / "images"
PRE_PNG = IMAGES_DIR / "mech_22_film_harmony_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_22_film_harmony_live.png"
META_PATH = V2_ROOT / "mech_22_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_22_film_harmony"

LUA_FILM_HARMONY_TELEMETRY = r"""
xlua.private_accessible(CS.Torappu.Battle.BattleController)
xlua.private_accessible(CS.Torappu.Battle.GlobalEnvSystemController)
xlua.private_accessible(CS.Torappu.Battle.Act43SideBattleManager)
xlua.private_accessible(CS.Torappu.Battle.Act29SideManager)
local bc = CS.Torappu.Battle.BattleController.instance
local mgr43, mgr29 = nil, nil
if bc ~= nil and bc.m_globalEnvSystemController ~= nil then
    local ok43, s43 = pcall(function() return bc.m_globalEnvSystemController:GetEnvSystemByKey("env_031_act43side") end)
    if ok43 and s43 ~= nil then mgr43 = s43:GetComponent(typeof(CS.Torappu.Battle.Act43SideBattleManager)) end
    local ok29, s29 = pcall(function() return bc.m_globalEnvSystemController:GetEnvSystemByKey("env_008_act29side_audio_type_switcher") end)
    if ok29 and s29 ~= nil then mgr29 = s29:GetComponent(typeof(CS.Torappu.Battle.Act29SideManager)) end
end
local cam_cnt = -1
local shoot_cells = 0
local blocker_cells = 0
if mgr43 ~= nil then
    if mgr43.m_cameraList ~= nil then
        local ok_c, cv = pcall(function() return mgr43.m_cameraList.Count end)
        if ok_c and type(cv) == "number" then cam_cnt = cv end
    end
    local ok_arr, arr = pcall(function() return mgr43.m_shootingArea end)
    if ok_arr and arr ~= nil then
        local ok_l0, l0 = pcall(function() return arr:GetLength(0) end)
        local ok_l1, l1 = pcall(function() return arr:GetLength(1) end)
        if ok_l0 and ok_l1 then
            for i = 0, l0 - 1 do
                for j = 0, l1 - 1 do
                    local ok_v, v = pcall(function() return arr:GetValue(i, j) end)
                    if ok_v and type(v) == "number" then
                        if v > 0 then shoot_cells = shoot_cells + 1
                        elseif v == -2 then blocker_cells = blocker_cells + 1 end
                    end
                end
            end
        end
    end
end
local audio_type = "nil"
local audio_stage = -1
if mgr29 ~= nil then
    local ok_at, at = pcall(function() return tostring(mgr29.m_currentAudioType) end)
    if ok_at then audio_type = at end
    local ok_st, st = pcall(function() return mgr29.m_currentStage end)
    if ok_st and type(st) == "number" then audio_stage = st end
end
return string.format(
    "FH22|mgr43=%s|cams=%d|shoot=%d|blockers=%d|mgr29=%s|audio=%s|stage=%d",
    tostring(mgr43 ~= nil),
    cam_cnt,
    shoot_cells,
    blocker_cells,
    tostring(mgr29 ~= nil),
    audio_type,
    audio_stage
)
"""


def _parse_fh_telem(raw: str) -> dict[str, Any]:
    out: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k in ("mgr43", "mgr29"):
            out[k] = v.lower() == "true"
        elif k in ("cams", "shoot", "blockers", "stage"):
            try:
                out[k] = int(v)
            except ValueError:
                out[k] = v
        else:
            out[k] = v
    return out


def build_film_harmony_level() -> CustomLevelBuilder:
    """Build a structured 12x8 Dual-Wing Symphony Film Studio (`act43side` × `act29side`)."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_22_film_harmony",
        bgm_event="bat_act29side_01",
        initial_cost=80,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=432922,
    )

    # 1. Outer perimeter parapet & raised studio/concert balconies
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")
    level.fill_rect(1, 1, 6, 10, "tile_wall")

    # 2. Central soundstage & concert nave (rows 2..5, cols 1..10)
    level.fill_rect(2, 1, 5, 10, "tile_road")

    # West Wing (act43side Film Studio):
    # Raised camera mounts (tile_forbidden) for twin trap_247_crfilm + tactical ranged highland (5,5)
    level.set_tile(4, 2, "tile_forbidden")
    level.set_tile(2, 2, "tile_forbidden")
    level.set_tile(5, 5, "tile_wall")
    level.set_tile(2, 5, "tile_wall")

    # East Wing (act29side Golden Symphony):
    # Conductor gramophone horn pedestals (tile_floor + 4-side blockEdges) at (4,7) & (2,7)
    # Plus harmonic portal exit perches (tile_forbidden) at (6,8) & (1,8)
    level.set_tile(4, 7, "tile_floor")
    level.set_tile(2, 7, "tile_floor")
    level.set_tile(6, 8, "tile_forbidden")
    level.set_tile(1, 8, "tile_forbidden")
    for hr, hc in [(4, 7), (2, 7)]:
        for d in ("UP", "RIGHT", "DOWN", "LEFT"):
            level.add_block_edge(hr, hc, d, block_mask="WALK_ONLY")

    # 3. Gates: North-West film set entry + East symphony entries -> West blue sanctuary
    level.set_tile(5, 11, "tile_start")
    level.set_tile(3, 11, "tile_start")
    level.set_tile(3, 0, "tile_end")
    level.set_tile(4, 0, "tile_end")

    # 4. Wing A Traps (act43side Red Velvet Film Studio — matching act43side_06!)
    level.add_trap("trap_247_crfilm", 4, 2, direction="UP", skill_index=-1, alias="trap_247_crfilm#1")
    level.add_trap("trap_247_crfilm", 2, 2, direction="UP", skill_index=-1, alias="trap_247_crfilm#2")
    level.add_trap("trap_248_crprop", 4, 4, direction="UP", skill_index=-1, alias="trap_248_crprop#1")
    level.add_trap("trap_248_crprop", 2, 4, direction="UP", skill_index=-1, alias="trap_248_crprop#2")
    level.add_trap("trap_248_crprop", 3, 5, direction="UP", skill_index=-1, alias="trap_248_crprop#3")

    # 5. Wing B Traps (act29side Golden Harmonics & Portals — matching act29side_04/08!)
    level.add_trap("trap_134_condtr", 4, 7, direction="RIGHT", skill_index=0, alias="trap_134_condtr#1")
    level.add_trap("trap_134_condtr", 2, 7, direction="LEFT", skill_index=0, alias="trap_134_condtr#2")
    level.add_trap(
        "trap_136_portlexi", 6, 8, direction="DOWN", skill_index=0,
        alias="trap_136_portlexi#1",
        extra_bb=[{"key": "interval", "value": 0.5, "valueStr": None}],
    )
    level.add_trap(
        "trap_136_portlexi", 1, 8, direction="UP", skill_index=0,
        alias="trap_136_portlexi#2",
        extra_bb=[{"key": "interval", "value": 0.5, "valueStr": None}],
    )
    level.add_token_card("trap_135_portlent", initial_cnt=3, skill_index=0)

    # 6. Auto-compute BFS routes & spawn BOTH act43side film-crew AND act29side brass/woodwind enemies!
    level.auto_routes()
    # Route 0 (North lane from (5,11)): act43side studio crew
    level.add_spawn("enemy_10094_crstf", count=3, pre_delay=0.3, interval=1.8, route_index=0)
    level.add_spawn("enemy_10096_crprp", count=2, pre_delay=1.2, interval=2.2, route_index=0)
    level.add_spawn("enemy_10097_crshd", count=2, pre_delay=2.2, interval=2.6, route_index=0)
    # Route 1 (South lane from (3,11)): act29side Leithanien symphony ensemble
    level.add_spawn("enemy_1371_ltnflu", count=3, pre_delay=0.5, interval=1.8, route_index=1)
    level.add_spawn("enemy_1372_ltntpt", count=2, pre_delay=1.4, interval=2.4, route_index=1)
    level.add_spawn("enemy_1376_ltndru", count=2, pre_delay=2.4, interval=2.8, route_index=1)
    return level


def build_film_harmony_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `act43side` Soundstage visuals + dual-stacked `act43side` × `act29side` mechanics."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act43side", mode="standalone", map_size=(w, h))
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.13, 0.12, 0.14])
        .set_albedo_gain(1.16)
        .apply_theme_mechanics("act43side", level)
        .apply_theme_mechanics("act29side", level)
        .enable_functional_tile_fallbacks(level)
    )

    # Configure act29side audio switcher to enter vibrant Enthusiastic harmony quickly + load official music HUD!
    level.add_env_system(
        "env_008_act29side_audio_type_switcher",
        blackboard=[
            {"key": "none", "value": 0.5, "valueStr": None},
            {"key": "enthusiastic", "value": 60.0, "valueStr": None},
            {"key": "duration_audio_buff", "value": 55.0, "valueStr": None},
            {"key": "duration_portal_active", "value": 45.0, "valueStr": None},
            {"key": "ui_plugin_name", "value": 0.0, "valueStr": "act29side_battle_ui_plugin"},
        ],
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
    level = build_film_harmony_level()
    builder = build_film_harmony_map(level)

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
        f"[#22 Film x Harmony] Exported bundle -> {bundle_dir} "
        f"(runes={len(level.to_level_dict()['runes'])}, blockEdges={len(level.to_level_dict()['mapData']['blockEdges'])}, warnings=0)",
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
            stage="custom_mech_22_film_harmony",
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

            # Step 24 frames (0.8s) -> PRE captures studio cameras, floodlights, golden conductor horns & portal exits
            sess.step(frames=24, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            assert _png_is_valid(PRE_PNG), f"Invalid PRE screenshot: {PRE_PNG}"
            pre_rgb = _rgb_mean(PRE_PNG)
            pre_telem = _parse_fh_telem(str(sess.lua_eval(LUA_FILM_HARMONY_TELEMETRY)))
            st_pre = sess.state()

            # Deploy operators FACING each trap_247_crfilm camera (at (4,1)->(4,2) & (2,1)->(2,2)) to activate
            # BOTH 3-tile-wide glowing studio shooting areas across the soundstage + deploy Harmonic Portal!
            d1 = sess.deploy("char_180_amgoat", 5, 5, direction="right", commit=True)
            d2 = sess.deploy("char_136_hsguma", 4, 1, direction="right", commit=True)
            d3 = sess.deploy("char_151_myrtle", 2, 1, direction="right", commit=True)
            dep_portal = None
            try:
                bt_p = sess.buildable_tiles("trap_135_portlent").get("tiles") or []
                bt_pset = {(int(t["row"]), int(t["col"])) for t in bt_p}
                p_pos = next((c for c in [(3, 8), (5, 8), (4, 8), (2, 8), (3, 9)] if c in bt_pset), None)
                if p_pos is None and bt_pset:
                    p_pos = sorted(bt_pset)[0]
                if p_pos is not None:
                    rp = sess.deploy("trap_135_portlent", p_pos[0], p_pos[1], direction="left", commit=True)
                    dep_portal = {"pos": list(p_pos), "ok": bool(rp.get("ok", True)), "buildable_cnt": len(bt_pset)}
                else:
                    dep_portal = {"ok": False, "buildable_cnt": 0}
            except Exception as exc:
                dep_portal = {"ok": False, "error": str(exc)}
            print(f"  [deploy] amgoat={d1.get('ok')} hsguma={d2.get('ok')} myrtle={d3.get('ok')} portal={dep_portal}", flush=True)

            # Step 300 frames (10.0s at 30Hz) so Enthusiastic harmony, portal exits, film cameras & mixed waves clash!
            step_res: dict[str, Any] = {}
            for _ in range(10):
                step_res = sess.step(frames=30, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            assert _png_is_valid(LIVE_PNG), f"Invalid LIVE screenshot: {LIVE_PNG}"
            live_rgb = _rgb_mean(LIVE_PNG)
            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            live_telem = _parse_fh_telem(str(sess.lua_eval(LUA_FILM_HARMONY_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()

            meta = {
                "benchmark_id": "mech_22_film_harmony",
                "title": "基准 ㉒ · 红丝绒片场摄影机 × 崔林特尔梅调谐传送双机制混搭 (act43side × act29side · Tier 1)",
                "subtitle": "零宿主 12×8 交响电影片场 + 双 env_system 共存（摄影机拍摄区/片场灯架 × 留声指挥台/和声传送门/乐章 HUD）",
                "tier": 1,
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act43side",
                "mechanics_themes": ["act43side", "act29side"],
                "env_systems": ["env_031_act43side", "env_008_act29side_audio_type_switcher"],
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
                "film_harmony_telemetry": {
                    "pre": pre_telem,
                    "live": live_telem,
                    "deployments": {
                        "char_180_amgoat": {"pos": [5, 5], "ok": bool(d1.get("ok", True))},
                        "char_136_hsguma": {"pos": [4, 1], "dir": "right", "activates": "trap_247_crfilm@(4,2)", "ok": bool(d2.get("ok", True))},
                        "char_151_myrtle": {"pos": [2, 1], "dir": "right", "activates": "trap_247_crfilm@(2,2)", "ok": bool(d3.get("ok", True))},
                        "trap_135_portlent": dep_portal,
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
                f"DONE [#22 Film x Harmony] ({meta['elapsed_seconds']}s): "
                f"mgr43={live_telem.get('mgr43')} cams={live_telem.get('cams')} shoot={live_telem.get('shoot')} blockers={live_telem.get('blockers')} | "
                f"mgr29={live_telem.get('mgr29')} audio={pre_telem.get('audio')}->{live_telem.get('audio')} portal={dep_portal} | "
                f"enemies={meta['film_harmony_telemetry']['enemies_count']} kills={meta['film_harmony_telemetry']['kill_count']} "
                f"mae={meta['mae_pre_vs_live']} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        if slot_tmp_dir.exists():
            shutil.rmtree(slot_tmp_dir, ignore_errors=True)
    return meta


def main() -> int:
    ap = argparse.ArgumentParser(description="Benchmark #22: Zero-Donor act43side Film Studio x act29side Golden Harmonics")
    ap.add_argument("--slot", default="sw_b3", help="Warm slot name (default: sw_b3)")
    ap.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    ap.add_argument("--keep-warm", action="store_true", help="Keep warm Unity player alive after run")
    ap.add_argument("--dry-run", action="store_true", help="Validate & export portable bundle without Unity")
    args = ap.parse_args()
    run_benchmark(slot=args.slot, display=args.display, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
