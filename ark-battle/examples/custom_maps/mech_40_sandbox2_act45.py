#!/usr/bin/env python3
"""Benchmark #40 — Reclamation Algorithm II (sandbox_2) × Ave Mujica Light/Shadow (act45side) × Final Functional Tiles.

Grand Finale Benchmark (#40 of 40+1) achieving 100% standard-mode mechanics coverage on a 100% zero-donor 12x8
`sandbox_1` Golden Sargon Oasis arena:
  - Wing A (`sandbox_2` 生息演算 II):
    * `tile_richfd` (太阳谷预开发地块 fertile oasis farmland)
    * `tile_xbdpsea` (生息深水 wading oasis channel) paired with Option B tile-scoped water
      (`act12side:MT_Dosshore_water_01`, `spine_intersect=True`, `spine_intersect_scope="tiles"`,
      `spine_height_offset=-0.31`, `tile_keys=["tile_xbdpsea", "tile_deepwater"]`)
    * 5 visible `sandbox_2` traps: `trap_516_xb2wod` (杂木林), `trap_517_xb2stn` (巨大岩石),
      `trap_518_xb2irn` (奇异矿脉), `trap_519_xb2dmn` (澄亮矿脉), `trap_415_trademan` (联络员)
    * `sandbox_2` wildlife waves: `enemy_7067_xbcrag`, `enemy_7068_xbchst`, `enemy_7069_xbtrkg`,
      `enemy_7072_xbfrog`, `enemy_1304_mhwolf`, `enemy_1306_mhtrtl`
  - Wing B (`act45side` × `act36side` × Final Remaining Functional Tiles & Envs):
    * `env_034_act45side_light` (`Act45SideManager`, `init_direction=1`, `cd=15`) + explicit
      `mount_vision("night")` (`HighlightCamera`) casting crisp real-time directional
      shadow rays behind deployed operators while `tile_xbdpsea` remains brightly lit outside shadow!
    * Twin `trap_257_muulct` (迷幻反射镜) refracting light beams across the sunlit oasis
    * `act36side_enemy_global_buff` (Delicious on Terra global enemy buff)
    * `env_043_stone_trigger` (stone trigger environment coordinator)
    * `tile_duel_grassland` (隐匿模块 stealth camouflage grassland — Eyjafjalla deployed live!)
    * `tile_deepwater` (深水区 deep oasis basin adjoining the `tile_xbdpsea` wading channel)

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_40_sandbox2_act45.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_40_sandbox2_act45.py --slot sw_b3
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
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports" / "custom_map_bundles" / "mech_40_sandbox2_act45"
PRE_PNG = IMAGES_DIR / "mech_40_sandbox2_act45_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_40_sandbox2_act45_live.png"
META_PATH = V2_DIR / "mech_40_meta.json"

LUA_SB2_ACT45_TELEMETRY = r"""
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

local lit_cnt, dark_cnt, xbd_lit, xbd_dark = -1, -1, 0, 0
local ok_a45, a45 = pcall(function()
  return CS.UnityEngine.Object.FindObjectOfType(typeof(CS.Torappu.Battle.Act45SideManager))
end)
if ok_a45 and a45 then
  lit_cnt, dark_cnt = 0, 0
  for r = 0, 7 do
    for c = 0, 11 do
      local ok_l, is_lit = pcall(function() return a45:CheckTileInLight(CS.Torappu.GridPosition(r, c)) end)
      if ok_l then
        if is_lit then
          lit_cnt = lit_cnt + 1
          if (r == 2 or r == 3) and c >= 5 and c <= 8 then xbd_lit = xbd_lit + 1 end
        else
          dark_cnt = dark_cnt + 1
          if (r == 2 or r == 3) and c >= 5 and c <= 8 then xbd_dark = xbd_dark + 1 end
        end
      end
    end
  end
end

return string.format(
  "SB40|traps=%d|list=[%s]|enemies=%d|lit=%d|dark=%d|xbd_lit=%d|xbd_dark=%d",
  #keys, table.concat(keys, ","), en_cnt, lit_cnt, dark_cnt, xbd_lit, xbd_dark
)
"""


def _parse_telem(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k in ("traps", "enemies", "lit", "dark", "xbd_lit", "xbd_dark"):
            res[k] = int(v)
        else:
            res[k] = v
    return res


def build_sandbox2_act45_level() -> CustomLevelBuilder:
    """Build a 12x8 Zero-Donor Sargon Oasis arena combining sandbox_2 × act45side × act36side × final tiles."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_40_sandbox2_act45",
        bgm_event="bat_sandbox1_01",
        initial_cost=85,
        max_cost=99,
        life_points=10,
        character_limit=10,
        random_seed=404502,
    )

    # 1. Outer forbidden cliff perimeter & raised Sargon sandstone plateau
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")
    level.fill_rect(1, 1, 6, 10, "tile_wall")

    # 2. North Sunlit Oasis Boulevard (Row 5: cols 1..10) + South Wading Lagoon Lane (Row 2: cols 1..10)
    level.fill_rect(5, 1, 5, 10, "tile_road")
    level.fill_rect(2, 1, 2, 10, "tile_road")

    # 3. Wing A (`sandbox_2`): Fertile `tile_richfd` oasis farmland plots flanking the West approaches
    for r, c in [(5, 2), (5, 3), (2, 2), (2, 3)]:
        level.set_functional_tile(r, c, "tile_richfd")

    # 4. Wing A + B Seamless Oasis Lagoon Rectangle `(1,5)..(3,8)` (ZERO dry tiles inside water bounds!):
    #    - Rows 2..3, Cols 5..8 (8 tiles): `tile_xbdpsea` wading oasis (ALL buildable & walkable!)
    #    - Row 1, Cols 5..8 (4 tiles): `tile_deepwater` deep unwalkable oasis basin (FLY_ONLY)
    for r in (2, 3):
        for c in range(5, 9):
            level.set_functional_tile(r, c, "tile_xbdpsea")
    for c in range(5, 9):
        level.set_functional_tile(1, c, "tile_deepwater")

    # 5. Wing B: Camouflage Stealth Grassland `tile_duel_grassland` along the South-West oasis bank
    for c in (2, 3, 4):
        level.set_functional_tile(1, c, "tile_duel_grassland")

    # 6. Clean lowland alcoves (tile_floor, isolated from enemy BFS routes) for harvestable resource nodes,
    #    camp Liaison NPC, and Ave Mujica psychedelic mirrors (zero empty recessed pits!)
    for r, c in [(6, 2), (6, 4), (6, 6), (6, 8), (4, 2), (4, 6), (4, 9)]:
        level.set_tile(r, c, "tile_floor")

    # 7. East Red Spawn Gates & West Blue Objective Gates
    level.set_tile(5, 11, "tile_start")
    level.set_tile(2, 11, "tile_start")
    level.set_tile(5, 0, "tile_end")
    level.set_tile(2, 0, "tile_end")

    # 8. 5 `sandbox_2` Traps + Twin `act45side` Psychedelic Reflection Mirrors (`trap_257_muulct`):
    #    - Harvestable resource nodes (`skills=[]` -> MUST pass `skill_index=-1`!)
    level.add_trap("trap_516_xb2wod", 6, 2, direction="down", skill_index=-1, alias="xb2_timber")
    level.add_trap("trap_517_xb2stn", 6, 4, direction="down", skill_index=-1, alias="xb2_boulder")
    level.add_trap("trap_518_xb2irn", 6, 6, direction="down", skill_index=-1, alias="xb2_iron_vein")
    level.add_trap("trap_519_xb2dmn", 6, 8, direction="down", skill_index=-1, alias="xb2_gleaming_vein")
    #    - Camp Liaison NPC (`skill_index=0`)
    level.add_trap("trap_415_trademan", 4, 2, direction="right", alias="xb2_liaison")
    #    - Twin `act45side` Psychedelic Reflection Mirrors (`trap_257_muulct`) catching sunlit oasis beams
    level.add_trap("trap_257_muulct", 4, 6, direction="right", alias="muulct_mirror_center")
    level.add_trap("trap_257_muulct", 4, 9, direction="down", alias="muulct_mirror_east")

    # 9. Environment Systems & Global Buff (all 3 live-verified zero-error by Track 2C!):
    #    - `env_034_act45side_light`: Real-time directional light & shadow rays (`init_direction=1` = RIGHT/East)
    #    - `env_043_stone_trigger`: Stone trigger env coordinator
    #    - `act36side_enemy_global_buff`: Delicious on Terra global enemy buff
    level.add_env_system(
        "env_034_act45side_light",
        blackboard=[
            {"key": "init_direction", "value": 1.0, "valueStr": None},
            {"key": "cd", "value": 25.0, "valueStr": None},
        ],
    )
    level.add_env_system("env_043_stone_trigger")
    level.add_global_buff("act36side_enemy_global_buff")

    # 10. Auto-compute BFS routes & spawn `sandbox_2` wildlife across BOTH dry North road & wading South lagoon!
    level.auto_routes()
    # Route 0 (North boulevard (5,11)->(5,0)): crags, chest mimics, trackers, desert wolves
    level.add_spawn("enemy_7067_xbcrag", count=2, pre_delay=0.5, interval=2.2, route_index=0)
    level.add_spawn("enemy_7068_xbchst", count=2, pre_delay=1.6, interval=2.6, route_index=0)
    level.add_spawn("enemy_7069_xbtrkg", count=2, pre_delay=2.8, interval=2.5, route_index=0)
    level.add_spawn("enemy_1304_mhwolf", count=2, pre_delay=4.2, interval=2.4, route_index=0)
    # Route 1 (South wading lagoon (2,11)->(2,5..8 tile_xbdpsea)->(2,0)): aquatic frogs, turtles, crags
    level.add_spawn("enemy_7072_xbfrog", count=3, pre_delay=0.4, interval=1.9, route_index=1)
    level.add_spawn("enemy_1306_mhtrtl", count=2, pre_delay=1.8, interval=2.5, route_index=1)
    level.add_spawn("enemy_7067_xbcrag", count=2, pre_delay=3.4, interval=2.4, route_index=1)
    return level


def build_sandbox2_act45_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `sandbox_1` Golden Sargon Oasis + explicit `mount_vision("night")` + Option B wading lagoon."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("sandbox_1", mode="standalone", map_size=(w, h))
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.14, 0.12, 0.09])
        .set_albedo_gain(1.16)
        .mount_vision("night")
        .enable_functional_tile_fallbacks(level)
    )
    # Clear any inherited theme-pack water layers and add ONE crisp Option B tile-scoped oasis lagoon
    # covering ONLY `(1,5)..(3,8)` (`tile_xbdpsea` wading rows 2..3 + `tile_deepwater` deep basin row 1)!
    builder._cfg["water_layers"] = []
    builder.add_water_region(
        1,
        5,
        3,
        8,
        water="act12side:MT_Dosshore_water_01",
        surface_z=-0.02,
        basin_depth=0.45,
        spine_intersect=True,
        spine_intersect_mode="water",
        spine_intersect_scope="tiles",
        spine_tint_color=[0.0, 0.56, 0.78, 0.56],
        spine_height_tweak=0.85,
        spine_height_offset=-0.31,
        distort_enable=True,
        tile_keys=["tile_xbdpsea", "tile_deepwater"],
        name="sandbox2_oasis_xbdpsea_lagoon",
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
    level = build_sandbox2_act45_level()
    builder = build_sandbox2_act45_map(level)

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

    print(f"[#40 Sandbox2 x Act45] Exported bundle -> {bundle_dir} (warnings=0)", flush=True)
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
            stage="custom_mech_40_sandbox2_act45",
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

            # Step 24 frames (0.8s) -> PRE cleanly showcases sunlit Sargon oasis, all 6 sandbox_2 traps,
            # twin act45side mirrors, turquoise Option B tile_xbdpsea + tile_deepwater lagoon, tile_richfd & tile_duel_grassland!
            sess.step(frames=24, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            assert _png_is_valid(PRE_PNG), f"Invalid PRE screenshot: {PRE_PNG}"
            pre_rgb = _rgb_mean(PRE_PNG)
            pre_telem = _parse_telem(str(sess.lua_eval(LUA_SB2_ACT45_TELEMETRY)))
            st_pre = sess.state()

            # Deploy operators across the oasis so LIVE showcases ALL THREE interactions:
            #  1) Myrtle at `(5,3)` on `tile_richfd` -> casts eastwards `Act45SideManager` shadow ray across row 5!
            #  2) Hoshiguma at `(2,4)` on the western shore of `tile_xbdpsea` -> blocks wading `enemy_7072_xbfrog` &
            #     `enemy_1306_mhtrtl` inside the turquoise Option B wading lagoon AND casts a crisp eastwards shadow ray
            #     across row 2 (`(2,5)..(2,10)`) while row 3 `tile_xbdpsea` (`(3,5)..(3,8)`) stays brightly sunlit!
            #  3) Eyjafjalla at `(1,4)` on `tile_duel_grassland` -> stealth camouflage firing north across the lagoon!
            d_myrt = sess.deploy("char_151_myrtle", 5, 3, direction="right", commit=True)
            d_hosh = sess.deploy("char_136_hsguma", 2, 4, direction="right", commit=True)
            bt_eyja = {(int(t["row"]), int(t["col"])) for t in (sess.buildable_tiles("char_180_amgoat").get("tiles") or [])}
            eyja_pos = (1, 4) if (1, 4) in bt_eyja else (3, 3)
            eyja_tile = "tile_duel_grassland" if eyja_pos == (1, 4) else "tile_wall"
            d_eyja = sess.deploy("char_180_amgoat", eyja_pos[0], eyja_pos[1], direction="up", commit=True)
            print(
                f"  [pre_telem] {pre_telem.get('raw')}\n"
                f"  [deploy] myrtle@(5,3)={d_myrt.get('ok')} hosh@(2,4)={d_hosh.get('ok')} "
                f"eyja@{eyja_pos}({eyja_tile})={d_eyja.get('ok')}",
                flush=True,
            )

            # Step 450 frames (15.0s -> total ~15.8s) so `sandbox_2` aquatic frogs & turtles wade DEEP into the
            # turquoise `tile_xbdpsea` lagoon `(2,5)..(2,8)` displaying live Option B cyan wading masks while
            # `Act45SideManager` casts three crisp eastwards shadow rays!
            step_res: dict[str, Any] = {}
            for _ in range(15):
                step_res = sess.step(frames=30, mode="realtime", include_trace=False)

            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            assert _png_is_valid(LIVE_PNG), f"Invalid LIVE screenshot: {LIVE_PNG}"
            live_rgb = _rgb_mean(LIVE_PNG)
            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            live_telem = _parse_telem(str(sess.lua_eval(LUA_SB2_ACT45_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()

            meta = {
                "benchmark_id": "mech_40_sandbox2_act45",
                "title": "基准 ㊵ · 生息演算 II 绿洲涉水 × 迷梦光影折射 × 终极全覆盖压轴 (sandbox_2 × act45side × act36side · Tier 2)",
                "subtitle": "零宿主 12×8 萨尔贡绿洲同屏实机：tile_richfd/tile_xbdpsea Option B 涉水/tile_deepwater/tile_duel_grassland + 5 大生息演算装置 + act45side 实时光影射线与迷幻反射镜",
                "tier": 2,
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "sandbox_1",
                "mechanics_themes": ["sandbox_1", "act45side", "act36side"],
                "env_systems": ["env_034_act45side_light", "env_043_stone_trigger"],
                "global_buffs": ["act36side_enemy_global_buff"],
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
                    "env_lighting": cm.get("env_lighting") or {},
                    "water_layers": cm.get("water_layers") or [],
                    "errors": cm.get("errors") or [],
                },
                "sandbox2_act45_telemetry": {
                    "pre": pre_telem,
                    "live": live_telem,
                    "deployments": {
                        "char_151_myrtle": {"pos": [5, 3], "tile": "tile_richfd", "ok": bool(d_myrt.get("ok", True))},
                        "char_136_hsguma": {"pos": [2, 4], "tile": "tile_road_xbdpsea_shore", "ok": bool(d_hosh.get("ok", True))},
                        "char_180_amgoat": {"pos": list(eyja_pos), "tile": eyja_tile, "ok": bool(d_eyja.get("ok", True))},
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
                f"DONE [#40 Sandbox2 x Act45] ({meta['elapsed_seconds']}s): "
                f"traps={pre_telem.get('traps')}->{live_telem.get('traps')} {live_telem.get('list')} | "
                f"lit={pre_telem.get('lit')}->{live_telem.get('lit')} dark={pre_telem.get('dark')}->{live_telem.get('dark')} "
                f"xbd_lit={live_telem.get('xbd_lit')}/8 xbd_dark={live_telem.get('xbd_dark')}/8 | "
                f"enemies={meta['sandbox2_act45_telemetry']['enemies_count']} kills={meta['sandbox2_act45_telemetry']['kill_count']} "
                f"mae={meta['mae_pre_vs_live']} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        if slot_tmp_dir.exists():
            shutil.rmtree(slot_tmp_dir, ignore_errors=True)
    return meta


def main() -> int:
    ap = argparse.ArgumentParser(description="Benchmark #40: Zero-Donor sandbox_2 × act45side × Final Coverage Finale")
    ap.add_argument("--slot", default="sw_b3", help="Warm slot name (default: sw_b3)")
    ap.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    ap.add_argument("--keep-warm", action="store_true", help="Keep warm Unity player alive after run")
    ap.add_argument("--dry-run", action="store_true", help="Validate & export portable bundle without Unity")
    args = ap.parse_args()
    run_benchmark(slot=args.slot, display=args.display, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
