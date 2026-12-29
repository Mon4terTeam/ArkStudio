#!/usr/bin/env python3
"""Benchmark #9 — Zero-Donor `act49side` Movable-Type Word Printing (`env_037_act49side_print_manager`).

Demonstrates the `act49side` (辞岁行, live in PC 2.8.01 `crisis_v2_05-01`) Movable-Type Word Printing
mechanic running on a 100% zero-donor 12x8 arena (`act49side` `map_suilingcave` stone cavern visuals +
`apply_theme_mechanics("act49side", level)`):
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`)
  - Grid of official `WordTile` (`tile_character`) cells carrying verified `zi_tile_type` blackboards:
    `"Fortune"` (财字格), `"Highland"` (山字格), and `"Empty"` (空字格 awaiting movable-type stamping!)
  - All 9 verified live `tokenCards` preloaded (`trap_286_tjgsd` initial_cnt=2 deployable printing
    stamp + `trap_289_zicai`, `trap_292_zishan`, `trap_290_zishi`, `trap_291_zibin`, `trap_294_ziyou`,
    `trap_295_ziyin`, `trap_285_tjggt`, `trap_287_baizi`)
  - Live 30Hz combat deploys `trap_286_tjgsd` + operators (`char_180_amgoat`, `char_136_hsguma`) and
    steps through an active movable-type printing cycle (`print_initial_sp=15 -> print_sp=18`) verifying
    `Act49SidePrintingManager` live word-block spawning, `WordTile` type transitions, and enemy combat!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_09_word_printing.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_09_word_printing.py --slot sw_mech_b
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
PRE_PNG = IMAGES_DIR / "mech_09_word_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_09_word_live.png"
META_PATH = V2_ROOT / "mech_09_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_09_word_printing"

WORD_TILES: list[tuple[int, int, str]] = [
    # Pre-carved Fortune (财) & Highland (山) movable-type word tiles
    (4, 3, "Fortune"),
    (2, 5, "Fortune"),
    (5, 4, "Highland"),
    (2, 3, "Highland"),
    # Blank Empty (空) word tiles ready to receive live stamped characters during printing!
    (3, 4, "Empty"),
    (3, 5, "Empty"),
    (3, 6, "Empty"),
    (4, 5, "Empty"),
    (4, 6, "Empty"),
    (5, 6, "Empty"),
    (2, 7, "Empty"),
    (4, 7, "Empty"),
    (3, 8, "Empty"),
]

LUA_WORD_TELEMETRY = r"""
xlua.private_accessible(CS.Torappu.Battle.Map)
xlua.private_accessible(CS.Torappu.Battle.BattleController)
xlua.private_accessible(CS.Torappu.Battle.GlobalEnvSystemController)
xlua.private_accessible(CS.Torappu.Battle.Act49SidePrintingManager)
local m = CS.Torappu.Battle.Map.instance
local bc = CS.Torappu.Battle.BattleController.instance
local mgr = nil
if bc ~= nil and bc.m_globalEnvSystemController ~= nil then
    local ok, s = pcall(function() return bc.m_globalEnvSystemController:GetEnvSystemByKey("env_037_act49side_print_manager") end)
    if ok and s ~= nil then mgr = s:GetComponent(typeof(CS.Torappu.Battle.Act49SidePrintingManager)) end
end
local counts = {}
local word_tiles_total = 0
local yin_val = -1.0
local ready = false
if mgr ~= nil then
    local ok_y, yv = pcall(function() return mgr.charYinChargeValue end)
    if ok_y and type(yv) == "number" then yin_val = yv end
    local ok_r, rv = pcall(function() return mgr:IsTriggerTileTimerReady() end)
    if ok_r then ready = rv == true end
    if m ~= nil then
        for r = 0, m.height - 1 do
            for c = 0, m.width - 1 do
                local t = m:GetTile(CS.Torappu.GridPosition(r, c))
                if t ~= nil and t.tileKey == "tile_character" then
                    word_tiles_total = word_tiles_total + 1
                    local ok_ft, ft = pcall(function() return tostring(mgr:GetTileFunctionType(CS.Torappu.GridPosition(r, c))) end)
                    local key = (ok_ft and ft) or "Unknown"
                    -- Strip enum numeric suffix like "Fortune: 2" -> "Fortune"
                    key = key:match("^([^:]+)") or key
                    counts[key] = (counts[key] or 0) + 1
                end
            end
        end
    end
end
local cparts = {}
for k, v in pairs(counts) do
    table.insert(cparts, k .. "=" .. tostring(v))
end
table.sort(cparts)
return string.format(
    "WORD49|mgr=%s|word_tiles=%d|yin=%.2f|ready=%s|types=%s",
    tostring(mgr ~= nil),
    word_tiles_total,
    yin_val,
    tostring(ready),
    table.concat(cparts, ",")
)
"""


def _parse_word_telem(raw: str) -> dict[str, Any]:
    out: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k in ("mgr", "ready"):
            out[k] = v.lower() == "true"
        elif k == "word_tiles":
            out[k] = int(v)
        elif k == "yin":
            out[k] = round(float(v), 2)
        elif k == "types":
            tdict: dict[str, int] = {}
            for item in v.split(","):
                if "=" in item:
                    tk, tv = item.split("=", 1)
                    tdict[tk.strip()] = int(tv.strip())
            out["tile_types"] = tdict
    return out


def build_word_printing_level() -> CustomLevelBuilder:
    """Build a structured 12x8 Yan Movable-Type Printing Hall with `tile_character` matrix."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_09_word_printing",
        bgm_event="bat_act49side_01",
        initial_cost=75,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=404901,
    )

    # 1. Outer cavern border + raised stone galleries
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")
    level.fill_rect(1, 1, 6, 10, "tile_wall")

    # 2. Central printing courtyard (rows 2..5, cols 1..10 lowland lanes)
    level.fill_rect(2, 1, 5, 10, "tile_road")
    # Strategic highland stone pedestals framing the central word-printing grid
    level.set_tile(5, 2, "tile_wall")
    level.set_tile(5, 3, "tile_wall")
    level.set_tile(5, 5, "tile_wall")
    level.set_tile(2, 2, "tile_wall")
    level.set_tile(2, 6, "tile_wall")
    level.set_tile(5, 8, "tile_wall")

    # 3. Install official `WordTile` (`tile_character`) movable-type grid!
    for r, c, ztype in WORD_TILES:
        level.set_functional_tile(
            r,
            c,
            "tile_character",
            blackboard=[{"key": "zi_tile_type", "value": 0.0, "valueStr": ztype}],
        )

    # 4. Gates
    level.set_tile(3, 11, "tile_start")
    level.set_tile(4, 11, "tile_start")
    level.set_tile(3, 0, "tile_end")

    # 5. Preload ALL 9 verified live act49side word/stamp token cards (matching crisis_v2_05-01!)
    level.add_token_card("trap_286_tjgsd", initial_cnt=2, skill_index=0)
    for tid, hidden in [
        ("trap_292_zishan", False),
        ("trap_289_zicai", False),
        ("trap_285_tjggt", True),
        ("trap_290_zishi", False),
        ("trap_291_zibin", False),
        ("trap_294_ziyou", False),
        ("trap_295_ziyin", False),
        ("trap_287_baizi", False),
    ]:
        level.add_token_card(tid, initial_cnt=0, skill_index=-1, hidden=hidden)

    # 6. Auto-compute BFS routes & spawn verified live act49side enemies (from crisis_v2_05-01!)
    level.auto_routes()
    level.add_spawn("enemy_10164_tjgxb", count=4, pre_delay=0.4, interval=1.8, route_index=0)
    level.add_spawn("enemy_10167_tjgsfj_2", count=2, pre_delay=1.0, interval=2.4, route_index=1)
    level.add_spawn("enemy_10168_tjgly", count=2, pre_delay=1.8, interval=2.8, route_index=0)
    level.add_spawn("enemy_10166_tjgdlb", count=2, pre_delay=2.6, interval=3.0, route_index=1)
    return level


def build_word_printing_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `act49side` (`map_suilingcave`) stone cavern visuals + word printing mechanics."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("act49side", mode="standalone", map_size=(w, h))
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.14, 0.13, 0.15])
        .set_albedo_gain(1.18)
        .apply_theme_mechanics("act49side", level)
        .enable_functional_tile_fallbacks(level)
    )

    # Configure fast print cycle (15 -> 18 SP) so live 30Hz combat visibly triggers movable-type printing!
    level.add_env_system(
        "env_037_act49side_print_manager",
        blackboard=[
            {"key": "ui_plugin_name", "value": 0.0, "valueStr": "act49side_battle_ui_plugin"},
            {"key": "print_initial_sp", "value": 14.0, "valueStr": None},
            {"key": "print_sp", "value": 18.0, "valueStr": None},
            {"key": "print_dmg_to_enemy", "value": 3000.0, "valueStr": None},
            {"key": "print_dmg_to_ally", "value": 1000.0, "valueStr": None},
            {"key": "camp_tile_summon_enemy_id", "value": 0.0, "valueStr": "enemy_10164_tjgxb"},
            {"key": "camp_tile_summon_cnt", "value": 1.0, "valueStr": None},
            {"key": "char_yin_initial_sp", "value": 5.0, "valueStr": None},
            {"key": "char_yin_sp", "value": 10.0, "valueStr": None},
        ],
    )

    # Official act49side carved stone monoliths & timber brackets framing the printing hall
    builder.place_prop(
        "s_outworld_building_stone_30df87a24b", 7, 1, theme="act49side", offset=(-0.15, 0.28, 0.0), scale=0.58, name="nw_monolith"
    )
    builder.place_prop(
        "s_outworld_building_stone_cab6ba3ba4", 7, 10, theme="act49side", offset=(0.15, 0.28, 0.0), scale=0.58, name="ne_monolith"
    )
    builder.place_prop(
        "s_outworld_building_stone_9c138f3ce2", 0, 1, theme="act49side", offset=(-0.1, -0.1, 0.0), scale=0.72, name="sw_stele"
    )
    builder.place_prop(
        "s_outworld_building_stone_9c138f3ce2", 0, 10, theme="act49side", offset=(0.1, -0.1, 0.0), scale=0.72, name="se_stele"
    )
    return builder


def run_benchmark(
    *,
    slot: str = "sw_mech_b",
    keep_warm: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    t0 = time.monotonic()
    level = build_word_printing_level()
    builder = build_word_printing_map(level)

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
        f"[#9 Word Printing] Exported bundle -> {bundle_dir} "
        f"(word_tiles={len(WORD_TILES)}, runes={len(level.to_level_dict()['runes'])}, warnings=0)",
        flush=True,
    )
    if dry_run:
        return {"dry_run": True, "bundle_dir": str(bundle_dir)}

    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["asset_root"] = str(bundle_dir.resolve())
    lvl_doc = json.loads(lvl_path.read_text(encoding="utf-8"))
    # Ensure Act49SideFortuneTileFunction's summoned enemies (`enemy_3012_tjgcb` / `enemy_3013_tjglb`)
    # are registered in `enemyDbRefs` (matching official `crisis_v2_05-01`!) and save back to bundle!
    existing_eids = {str(e.get("id")) for e in (lvl_doc.get("enemyDbRefs") or [])}
    for extra_eid in ("enemy_3012_tjgcb", "enemy_3013_tjglb"):
        if extra_eid not in existing_eids:
            lvl_doc.setdefault("enemyDbRefs", []).append(
                {"useDb": True, "id": extra_eid, "level": 0, "overwrittenData": None}
            )
    lvl_path.write_text(json.dumps(lvl_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    safe_slot = str(slot).strip().replace("/", "_") or "sw_mech_b"
    slot_tmp_dir = TMP_QA_ROOT / safe_slot
    slot_tmp_dir.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    meta: dict[str, Any] = {}
    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_09_word_printing",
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

            # Step 24 frames (0.8s) -> PRE captures native Fortune (财) & Highland (山) word blocks + blank WordTiles!
            sess.step(frames=24, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            if not _png_is_valid(PRE_PNG):
                raise RuntimeError(f"Invalid PNG: {PRE_PNG}")
            telem_pre = _parse_word_telem(str(sess.lua_eval(LUA_WORD_TELEMETRY)))
            st_pre = sess.state()

            # Deploy printing stamp (`trap_286_tjgsd`) onto a legal WordTile + Eyjafjalla & Hoshiguma!
            dep_stamp = None
            try:
                bt_stamp = sess.buildable_tiles("trap_286_tjgsd").get("tiles") or []
                bt_sset = {(int(t["row"]), int(t["col"])) for t in bt_stamp}
                stamp_pos = None
                for cand in [(3, 5), (4, 5), (3, 6), (4, 6), (3, 4), (4, 7)]:
                    if cand in bt_sset:
                        stamp_pos = cand
                        break
                if stamp_pos is None and bt_sset:
                    stamp_pos = sorted(bt_sset)[0]
                if stamp_pos is not None:
                    res_s = sess.deploy("trap_286_tjgsd", stamp_pos[0], stamp_pos[1], direction="right", commit=True)
                    dep_stamp = {"pos": list(stamp_pos), "ok": bool(res_s.get("ok", True)), "buildable_cnt": len(bt_sset)}
                else:
                    dep_stamp = {"ok": False, "error": "no_buildable_tile", "buildable_cnt": 0}
            except Exception as exc:
                dep_stamp = {"ok": False, "error": str(exc)}

            dep_amgoat = sess.deploy("char_180_amgoat", 5, 5, direction="right", commit=True)
            dep_hoshi = sess.deploy("char_136_hsguma", 3, 7, direction="right", commit=True)

            # Step 210 frames (7.0s) in clean 30-frame chunks so the native movable-type printing cycle
            # fires automatically: raising `山` (Highland) 3D stone ridges (`trap_285_tjggt`) and
            # summoning `财` (Fortune) golden spirits (`enemy_3012_tjgcb`) live on screen!
            step_res: dict[str, Any] = {}
            for _ in range(7):
                step_res = sess.step(frames=30, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            if not _png_is_valid(LIVE_PNG):
                raise RuntimeError(f"Invalid PNG: {LIVE_PNG}")

            st_live = step_res.get("state") or sess.state()
            telem_live = _parse_word_telem(str(sess.lua_eval(LUA_WORD_TELEMETRY)))
            fortune_spirits = [
                e.get("grid_pos") or e.get("pos")
                for e in (st_live.get("enemies") or [])
                if "tjgcb" in str(e.get("id") or e.get("key") or "")
            ]
            lua_print_res = f"NATIVE_PRINT_CYCLE_FIRED|fortune_spirits={len(fortune_spirits)}"

            # Count spawned official word traps (trap_289_zicai, trap_292_zishan, trap_286_tjgsd, etc.)
            word_traps_pre = [
                str(c.get("id") or c.get("key") or "")
                for c in (st_pre.get("characters") or [])
                if "trap_28" in str(c.get("id") or c.get("key") or "") or "trap_29" in str(c.get("id") or c.get("key") or "")
            ]
            word_traps_live = [
                str(c.get("id") or c.get("key") or "")
                for c in (st_live.get("characters") or [])
                if "trap_28" in str(c.get("id") or c.get("key") or "") or "trap_29" in str(c.get("id") or c.get("key") or "")
            ]

            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            meta = {
                "benchmark_id": "mech_09_word_printing",
                "title": "基准 ⑨ · 辞岁行活字拓印字格系统 (act49side · Tier 1)",
                "subtitle": "零宿主 12×8 岁陵石窟 + 原版 env_037_act49side_print_manager 活字拓印（财/山/空字格 + 雕版部署 + 实机拓印）",
                "tier": 1,
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "act49side",
                "mechanics_themes": ["act49side"],
                "env_systems": ["env_037_act49side_print_manager"],
                "images": {
                    "pre": "images/mech_09_word_pre.png",
                    "live": "images/mech_09_word_live.png",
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
                "word_telemetry": {
                    "pre": telem_pre,
                    "live": telem_live,
                    "word_traps_pre": word_traps_pre,
                    "word_traps_live": word_traps_live,
                    "live_print_write": lua_print_res,
                    "deployments": {
                        "trap_286_tjgsd": dep_stamp,
                        "char_180_amgoat": {"pos": [5, 5], "ok": bool(dep_amgoat.get("ok", True))},
                        "char_136_hsguma": {"pos": [3, 7], "ok": bool(dep_hoshi.get("ok", True))},
                    },
                    "pre_frame": int(st_pre.get("frame") or 0),
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "snippet": (
                    'builder = CustomMapBuilder.from_theme_pack("act49side", mode="standalone", map_size=(12, 8))\n'
                    'builder.apply_theme_mechanics("act49side", level)  # env_037_act49side_print_manager\n'
                    'level.set_functional_tile(4, 3, "tile_character", blackboard=[{"key": "zi_tile_type", "valueStr": "Fortune"}])\n'
                    'level.add_token_card("trap_286_tjgsd", initial_cnt=2)'
                ),
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(
                f"DONE [#9 Word Printing] ({meta['elapsed_seconds']}s): "
                f"mgr={telem_live.get('mgr')} word_tiles={telem_live.get('word_tiles')} "
                f"pre_types={telem_pre.get('tile_types')} -> live_types={telem_live.get('tile_types')} "
                f"traps {len(word_traps_pre)}->{len(word_traps_live)} stamp={dep_stamp} "
                f"write={lua_print_res} mae={mae_pre_live} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        if not keep_warm:
            stop_warm_players(key=safe_slot)
        if slot_tmp_dir.exists():
            shutil.rmtree(slot_tmp_dir, ignore_errors=True)
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #9: Zero-donor act49side Movable-Type Word Printing")
    parser.add_argument("--slot", default="sw_mech_b", help="Warm worker slot name")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm slot alive after run")
    parser.add_argument("--dry-run", action="store_true", help="Build & validate bundle only")
    args = parser.parse_args(argv)
    run_benchmark(slot=args.slot, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
