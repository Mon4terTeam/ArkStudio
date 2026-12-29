#!/usr/bin/env python3
"""Benchmark #43 — 「众生行记 × 熄日」 Dynamic Terrain Expansion + Collapse + Visual Layer + Real Runtime Tile Mutation.

Zero-donor 14x9 (`rogue6_b-7` × `act42side_10` × `act42side_09`) arena exercising EVERY dynamic terrain
capability of the pure-C++20 `LevelDirector` & `TileMutator` with 100% explicit component mounting
(`components.camera.type = "none"`, `components.vision.mode = "none"`, ZERO implicit auto-mounting!):
  1. **「众生行记」 Expansion (`outer_ring`)**:
     - `battle_start` hides & input-blocks North/South expansion terraces (`rows 0, 8, cols 2..11`).
     - Phase 2 (`t = 4.2s`) dissolves & reveals `outer_ring` (`restore_initial=True, visible=True, block_input=False`).
     - Empirically verified: `char_103_angel` CANNOT deploy on `(0, 6)` in Phase 1 -> deploys LIVE on `(0, 6)` in Phase 2/3!
  2. **「熄日」 Collapse + `exclude_unit_path` + `eclipse_temple` 3D Visual Layer + `routes.redirect`**:
     - Phase 2 dissolves `collapse_zone` (`rows 2..3, cols 6..9`) while protecting marching `enemy_1006_shield`
       via `exclude_unit_path="enemy_1006_shield"`, redirects it onto the Central bypass via `routes.redirect`,
       materializes the 6-pillar `eclipse_temple` 3D visual layer (`initial_visible=False -> True`), shakes the
       camera, and shifts real-time directional lighting to golden-crimson Eclipse twilight!
  3. **Real Vanilla Runtime `tile_road -> tile_hole` (`HoleTile`)**:
     - Phase 2 morphs `pit_trap_cells` (`(7, 7), (7, 8)`) on the isolated North Trap Bridge into genuine
       `HoleTile`s via `BattleFactory.CreateTile("tile_hole")` -> empirically proves ground `enemy_1007_slime`
       enemies fall into the newly opened 3D pit & die with ZERO operators attacking row 7!
  4. **Real Vanilla Runtime `tile_road -> tile_wall` + `tile_healing` & `tile_infection` (`BuffTile`)**:
     - Phase 2 raises `wall_raise_cells` (`(4, 6), (4, 7)`) from flat `tile_road` into genuine `HIGHLAND`
       `tile_wall` -> proves `char_180_amgoat` deploys LIVE atop `(4, 6)`, marching ground enemies automatically
       reroute UP through `row 5`, and Tier 2 heightfield shadows update in real time!
     - Phase 2 simultaneously morphs `(4, 4)` underneath Hoshiguma into a real `BuffTile` (`tile_healing`,
       `occupants="keep"`) AND `(5, 6)` on the upper reroute lane into a real `BuffTile` (`tile_infection`),
       empirically proving real vanilla buffs applied to live units!

Captures 3 verified 30Hz PNGs:
  1. `images/mech_43_phase1_compact.png`      — Phase 1 compact arena (`outer_ring` & `eclipse_temple` hidden, roads intact)
  2. `images/mech_43_phase2_mutated.png`      — Phase 2 transformed arena (expanded, collapsed, 3D temple pillars, pit/wall/buffs!)
  3. `images/mech_43_phase3_combat_proof.png` — Phase 3 live combat proof (ops on outer_ring & raised wall, pit falls, reroute, buffs!)

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_43_dynamic_terrain_mutation.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_43_dynamic_terrain_mutation.py --slot sw_b3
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
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports" / "custom_map_bundles" / "mech_43_dynamic_terrain_mutation"
PHASE1_PNG = IMAGES_DIR / "mech_43_phase1_compact.png"
PHASE2_PNG = IMAGES_DIR / "mech_43_phase2_mutated.png"
PHASE3_PNG = IMAGES_DIR / "mech_43_phase3_combat_proof.png"
META_PATH = V2_DIR / "mech_43_meta.json"

LUA_MUTATION_PROBE = r"""
local bc = CS.Torappu.Battle.BattleController.instance
local mp = bc and bc.map
if not mp then return "MUT43|NO_MAP" end

local function tile_info(r, c)
  local ok, t = pcall(function() return mp:GetTile(CS.Torappu.GridPosition(r, c)) end)
  if not ok or not t then return "nil" end
  local tname = tostring(t:GetType().Name)
  local key = t.data and tostring(t.data.tileKey) or "?"
  local ht = tostring(t.heightType)
  local bt = tostring(t.buildableType)
  local pm = tostring(t.passableMask)
  return string.format("%s(%s,%s,%s,%s)", tname, key, ht, bt, pm)
end

local pit7 = tile_info(7, 7)
local pit8 = tile_info(7, 8)
local wall6 = tile_info(4, 6)
local heal4 = tile_info(4, 4)
local inf58 = tile_info(5, 8)
local out06 = tile_info(0, 6)
local col27 = tile_info(2, 7)

-- Inspect Hoshiguma live `tile_healing` BuffTile buff via Entity.buffContainer + BuffTile.m_charBuffUids
local hosh_heal_buff = 0
local heal_tile_uids = 0
pcall(function()
  local ht = mp:GetTile(CS.Torappu.GridPosition(4, 4))
  if ht and ht.m_charBuffUids then heal_tile_uids = ht.m_charBuffUids.Count end
end)
local ok_ch, chars = pcall(function()
  return CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Character))
end)
if ok_ch and chars then
  for i = 0, chars.Length - 1 do
    local ch = chars[i]
    if ch and ch.data and tostring(ch.data.id) == "char_136_hsguma" then
      pcall(function()
        if ch.buffContainer and ch.buffContainer:GetFirstBuffByKey("tile_healing") ~= nil then
          hosh_heal_buff = 1
        end
      end)
    end
  end
end

local en_total, pit_lane_alive, row5_rerouted, infected_enemies, shield_pos = 0, 0, 0, 0, "none"
local ok_en, ens = pcall(function()
  return CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
end)
if ok_en and ens then
  en_total = ens.Length
  for i = 0, ens.Length - 1 do
    local e = ens[i]
    if e then
      local eid = tostring(e.id or "")
      local gp = e.gridPosition
      local er, ec = gp.row, gp.col
      if er == 7 then pit_lane_alive = pit_lane_alive + 1 end
      if er == 5 and ec >= 4 and ec <= 9 then row5_rerouted = row5_rerouted + 1 end
      if eid == "enemy_1006_shield" then shield_pos = string.format("(%d,%d)", er, ec) end
      pcall(function()
        if e.buffContainer and e.buffContainer:GetFirstBuffByKey("tile_infection") ~= nil then
          infected_enemies = infected_enemies + 1
        end
      end)
    end
  end
end

local life_pt = 0
pcall(function() life_pt = tonumber(bc.lifePoint) or 0 end)

return string.format(
  "MUT43|pit7=%s|pit8=%s|wall6=%s|heal4=%s|inf58=%s|out06=%s|col27=%s|hosh_heal=%d|heal_uids=%d|en=%d|pit_alive=%d|row5=%d|inf_en=%d|shield=%s|life=%d",
  pit7, pit8, wall6, heal4, inf58, out06, col27,
  hosh_heal_buff, heal_tile_uids, en_total, pit_lane_alive, row5_rerouted, infected_enemies, shield_pos, life_pt
)
"""


def _parse_mut_probe(raw: str) -> dict[str, Any]:
    out: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k in ("hosh_heal", "heal_uids", "en", "pit_alive", "row5", "inf_en", "life"):
            out[k] = int(v)
        else:
            out[k] = v
    return out


def build_dynamic_mutation_level() -> tuple[CustomLevelBuilder, int]:
    """Build a 14x9 zero-donor Sanctuary designed to empirically prove ALL 4 runtime terrain mutations."""
    level = CustomLevelBuilder(
        14,
        9,
        level_id="Custom/mech_43_dynamic_terrain_mutation",
        bgm_event="bat_act42side_01",
        initial_cost=95,
        max_cost=99,
        life_points=20,
        character_limit=10,
        random_seed=431409,
    )

    # 1. Start with solid forbidden perimeter & highland sanctuary canvas
    level.fill_rect(0, 0, 8, 13, "tile_forbidden")
    level.fill_rect(1, 1, 7, 12, "tile_wall")

    # 2. `outer_ring` (「众生行记」 Expansion Wings: Row 8 & Row 0, cols 2..11 — hidden at battle_start, revealed in Phase 2!)
    for r in (0, 8):
        level.fill_rect(r, 2, r, 11, "tile_wall")  # Raised outer highland terraces (`(0,6)` for Exusiai deploy!)
        level.set_tile(r, 2, "tile_road")
        level.set_tile(r, 3, "tile_road")
        level.set_tile(r, 10, "tile_road")
        level.set_tile(r, 11, "tile_road")

    # 3. North Trap Bridge (`row 7`, cols 1..12) — isolated single-lane corridor for genuine `tile_road -> tile_hole` proof!
    #    Row 6 cols 4..10 remain `tile_wall`, so ground slugs on row 7 MUST walk directly across `pit_trap_cells` `(7,7)-(7,8)`!
    level.fill_rect(7, 1, 7, 12, "tile_road")
    level.set_tile(7, 13, "tile_start")
    level.set_tile(7, 0, "tile_end")

    # 4. Central Boulevard (`row 4`, cols 1..12) + Upper Bypass Detour (`row 5`, cols 4..9):
    #    - `(4, 6), (4, 7)` start as flat `tile_road` -> morph to `tile_wall` (HIGHLAND RANGED) in Phase 2!
    #    - Enemies automatically reroute UP via `(4,9)->(5,9)->(5,6)->(5,4)->(4,4)`!
    #    - `(4, 4)` morphs to `tile_healing` (underneath Hoshiguma!); `(5, 6)` morphs to `tile_infection` (on reroute path!)
    level.fill_rect(4, 1, 4, 12, "tile_road")
    level.fill_rect(5, 4, 5, 9, "tile_road")
    level.set_tile(4, 13, "tile_start")
    level.set_tile(4, 0, "tile_end")

    # 5. South Sanctuary Corridor (`row 2`, cols 1..12) + Connector at col 10 (`(2,10)->(3,10)->(4,10)`):
    #    - `collapse_zone` (`rows 2..3, cols 6..9`) collapses in Phase 2 while protecting `enemy_1006_shield` via
    #      `exclude_unit_path`, and `routes.redirect` diverts it cleanly up col 10 -> Central Boulevard!
    level.fill_rect(2, 1, 2, 12, "tile_road")
    level.set_tile(3, 10, "tile_road")
    level.set_tile(3, 3, "tile_road")
    level.set_tile(2, 13, "tile_start")
    level.set_tile(2, 0, "tile_end")

    # 6. Explicit Routes:
    #    - Route 0 (`rt_pit`): North Trap Bridge `(7,13) -> (7,0)` (100% isolated from operators -> proves genuine HoleTile kills!)
    rt_pit = level.add_route((7, 13), (7, 0))
    #    - Route 1 (`rt_center`): Central Boulevard `(4,13) -> (4,0)` (reroutes dynamically via row 5 when `(4,6..7)` raises!)
    rt_center = level.add_route((4, 13), (4, 0))
    #    - Route 2 (`rt_south`): South Corridor `(2,13) -> (2,0)` (heavy elite `enemy_1006_shield` protected & redirected!)
    rt_south = level.add_route((2, 13), (2, 0))
    #    - Route 3 (`rt_redirect`): Redirect route for `enemy_1006_shield` via col 10 -> row 4 -> row 5 -> `(4,0)`!
    rt_redirect = level.add_route((2, 13), (4, 0), checkpoints=[(2, 10), (4, 10), (5, 9), (5, 4), (4, 4)])

    # 7. Enemy Waves:
    #    - North Pit Bridge: 5 fast Hounds (`enemy_1000_gopro`, speed ~1.4u/s) spawned at t=0.0s -> right on
    #      `(7,8)-(7,7)` at t=4.2s when `tile_road -> tile_hole` opens underneath them, falling in & dying with 0 ops on row 7!
    level.add_spawn("enemy_1000_gopro", count=5, pre_delay=0.0, interval=0.85, route_index=rt_pit)
    #    - Central Reroute Lane: soldiers & swordsmen rerouting UP around raised `(4,6..7)` onto `row 5` & `tile_infection (5,8)`!
    level.add_spawn("enemy_1007_slime", count=4, pre_delay=0.6, interval=1.4, route_index=rt_center)
    level.add_spawn("enemy_1002_nsabr", count=4, pre_delay=2.4, interval=1.4, route_index=rt_center)
    #    - South Collapse Corridor: Heavy Shielded Defender elite (`enemy_1006_shield`) protected by `exclude_unit_path` & redirected!
    level.add_spawn("enemy_1006_shield", count=2, pre_delay=0.0, interval=3.0, route_index=rt_south)
    return level, rt_redirect


def build_dynamic_mutation_map(level: CustomLevelBuilder, rt_redirect: int) -> CustomMapBuilder:
    """Zero-donor `rogue6_b-7` × `act42side_10` × `act42side_09` with EXPLICIT components & declarative `LevelDirector`."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("rogue6_b-7", mode="standalone", map_size=(w, h))
        .mount_theme_pack("act42side_10")
        .mount_theme_pack("act42side_09")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.07, 0.08, 0.11])
        .set_albedo_gain(1.16)
        # 100% EXPLICIT zero-auto-mount components!
        .mount_camera(type="none")
        .mount_vision(mode="none")
    )

    # 1. Named Regions (`regions` block matching locked schema!)
    builder.define_region("outer_ring", rects=[[0, 2, 0, 11], [8, 2, 8, 11]])
    builder.define_region("collapse_zone", rects=[[2, 6, 3, 9]])
    builder.define_region("pit_trap_cells", tiles=[[7, 7], [7, 8]])
    builder.define_region("wall_raise_cells", tiles=[[4, 6], [4, 7]])
    builder.define_region("buff_morph_cells", tiles=[[4, 4]])
    builder.define_region("buff_infect_cells", tiles=[[5, 8]])

    # 2. Toggleable 3D Visual Layer (`eclipse_temple`, `initial_visible=False`) with verbatim official sanctuary pillars!
    builder.add_visual_layer("eclipse_temple", initial_visible=False)
    for idx, (r, c) in enumerate([(8, 2), (8, 11), (0, 2), (0, 11)]):
        builder.add_prop_to_layer(
            "eclipse_temple",
            "s_outworld_pillar_5572208c24",
            r,
            c,
            theme="act42side_10",
            scale=0.92,
            name=f"eclipse_outer_pillar_{idx}",
            initial_visible=False,
        )
    for idx, (r, c) in enumerate([(6, 5), (6, 9)]):
        builder.add_prop_to_layer(
            "eclipse_temple",
            "s_outworld_zhuzi_a371339504",
            r,
            c,
            theme="act42side_09",
            scale=1.15,
            name=f"eclipse_inner_monolith_{idx}",
            initial_visible=False,
        )

    # 3. Director Variables
    builder.set_var("phase", 1)

    # 4. Declarative 30Hz `LevelDirector` Rules:
    #    - Rule 1 (`battle_start`): 「众生行记」 Compact Phase 1 — hide & input-block `outer_ring`!
    builder.add_director_rule(
        "phase1_hide_outer_ring",
        once=True,
        on={"event": "battle_start"},
        do=[
            {
                "delay": 0.0,
                "action": "tile.set_state",
                "region": "outer_ring",
                "buildable": "NONE",
                "passable": False,
                "visible": False,
                "block_input": True,
                "transition": {"type": "instant", "duration": 0.0},
            }
        ],
    )

    #    - Rule 2 (`time at=4.2s`): Phase 2 Grand Cataclysm — ALL 4 dynamic transformations in ONE battle!
    builder.add_director_rule(
        "phase2_cataclysm_transform",
        once=True,
        on={"event": "time", "at": 4.2},
        conditions=[{"var": "phase", "op": "eq", "value": 1}],
        do=[
            {"delay": 0.0, "action": "var.set", "key": "phase", "value": 2},
            {"delay": 0.0, "action": "camera.shake", "duration": 0.45, "intensity": 0.25},
            # (A) 「众生行记」 Expand outer_ring!
            {
                "delay": 0.0,
                "action": "tile.set_state",
                "region": "outer_ring",
                "restore_initial": True,
                "visible": True,
                "block_input": False,
                "transition": {"type": "dissolve", "duration": 0.7},
            },
            # (B) 「熄日」 Collapse collapse_zone (protecting marching Heavy Defender!) + activate 3D temple layer + redirect!
            {
                "delay": 0.0,
                "action": "tile.set_state",
                "region": "collapse_zone",
                "buildable": "NONE",
                "passable": False,
                "visible": False,
                "block_input": True,
                "exclude_unit_path": "enemy_1006_shield",
                "transition": {"type": "dissolve", "duration": 0.7},
            },
            {
                "delay": 0.0,
                "action": "visual_layer.set_active",
                "layer": "eclipse_temple",
                "visible": True,
                "transition": {"type": "dissolve", "duration": 0.7},
            },
            {
                "delay": 0.1,
                "action": "routes.redirect",
                "enemy": "enemy_1006_shield",
                "route_index": int(rt_redirect),
            },
            # (C) Real Vanilla Runtime `tile_road -> tile_hole` (`HoleTile`) on North Trap Bridge!
            {
                "delay": 0.0,
                "action": "tile.set_tile_type",
                "region": "pit_trap_cells",
                "tile_key": "tile_hole",
                "height_type": "LOWLAND",
                "buildable": "NONE",
                "passable": True,
                "occupants": {"mode": "keep", "respawn_ratio": 1.0},
                "transition": {"type": "dissolve", "duration": 0.4},
            },
            # (D) Real Vanilla Runtime `tile_road -> tile_wall` (HIGHLAND RANGED) on Central Boulevard!
            {
                "delay": 0.0,
                "action": "tile.set_tile_type",
                "region": "wall_raise_cells",
                "tile_key": "tile_wall",
                "height_type": "HIGHLAND",
                "buildable": "RANGED",
                "passable": False,
                "occupants": {"mode": "keep", "respawn_ratio": 1.0},
                "transition": {"type": "dissolve", "duration": 0.5},
            },
            # (E) Real Vanilla Runtime `tile_road -> tile_healing` & `tile_infection` (`BuffTile`s)!
            {
                "delay": 0.0,
                "action": "tile.set_tile_type",
                "region": "buff_morph_cells",
                "tile_key": "tile_healing",
                "height_type": "LOWLAND",
                "buildable": "MELEE",
                "passable": True,
                "occupants": {"mode": "keep", "respawn_ratio": 1.0},
                "transition": {"type": "dissolve", "duration": 0.5},
            },
            {
                "delay": 0.0,
                "action": "tile.set_tile_type",
                "region": "buff_infect_cells",
                "tile_key": "tile_infection",
                "height_type": "LOWLAND",
                "buildable": "NONE",
                "passable": True,
                "occupants": {"mode": "keep", "respawn_ratio": 1.0},
                "transition": {"type": "dissolve", "duration": 0.5},
            },
            # (F) Dramatic Eclipse golden-amber twilight lighting shift!
            {
                "delay": 0.0,
                "action": "lighting.set",
                "exposure": 1.08,
                "dir_color": [1.0, 0.78, 0.56],
                "dir_intensity": 1.45,
                "ambient_scale": 0.85,
                "duration": 0.8,
            },
        ],
    )

    # Enable functional tile fallbacks AFTER director rules so `tile_hole`, `tile_healing`, `tile_infection`
    # styles & portable bundle assets are automatically included!
    builder.enable_functional_tile_fallbacks(level, style_mode="auto")
    return builder


def run_benchmark(
    *,
    slot: str = "sw_b3",
    display: str = "auto",
    keep_warm: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    t0 = time.monotonic()
    level, rt_redirect = build_dynamic_mutation_level()
    builder = build_dynamic_mutation_map(level, rt_redirect)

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

    print(f"[#43 Dynamic Mutation] Exported bundle -> {bundle_dir} (warnings=0)", flush=True)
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
        ops = list(DEFAULT_OPS) + [
            {"id": "char_103_angel", "evolvePhase": 2, "level": 90, "skillIndex": 2},
        ]
        # Pass `custom_map=cfg` so planner stages `tile_hole`/`tile_healing`/`tile_infection` ABs
        # AND C++ mounts explicit `components` + `LevelDirector` BEFORE frame 0!
        with BattleSession.start(
            stage="custom_mech_43_dynamic_terrain_mutation",
            custom_level=lvl_doc,
            custom_map=cfg,
            scene_name=scene_name,
            operators=ops,
            headless=False,
            warm=bool(keep_warm),
            warm_key=safe_slot,
            worker_slot=safe_slot,
            display=display,
            trace=False,
        ) as sess:
            cam_note = "native_camera_auto"
            sess.step(frames=8, mode="realtime", include_trace=False)
            time.sleep(0.25)

            st_cm = sess.client.request({"cmd": "custom_map_status"}).get("custom_map") or {}
            if st_cm.get("errors"):
                raise AssertionError(f"C++ runtime errors: {st_cm['errors']}")

            # Deploy Hoshiguma on ordinary `tile_road (4,4)` in Phase 1 (before `(4,4)` morphs to `tile_healing`!)
            d_hosh = sess.deploy("char_136_hsguma", 4, 4, direction="right", commit=True)

            # Verify Phase 1 NEGATIVE deploy assertions:
            #  - Hidden `outer_ring` `(0,6)` MUST NOT be buildable for Exusiai (`char_103_angel`)!
            #  - Flat lowland `tile_road` `(4,6)` MUST NOT be buildable for ranged Eyja (`char_180_amgoat`)!
            bt_angel_p1 = {(int(t["row"]), int(t["col"])) for t in (sess.buildable_tiles("char_103_angel").get("tiles") or [])}
            bt_eyja_p1 = {(int(t["row"]), int(t["col"])) for t in (sess.buildable_tiles("char_180_amgoat").get("tiles") or [])}
            outer_blocked_p1 = (0, 6) not in bt_angel_p1
            wall_not_ranged_p1 = (4, 6) not in bt_eyja_p1

            # Step to t = 2.0s (frame ~60) -> capture PHASE 1 COMPACT ARENA!
            for _ in range(2):
                sess.step(frames=26, mode="realtime", include_trace=False)
            time.sleep(0.30)
            sess.screenshot(PHASE1_PNG)
            assert _png_is_valid(PHASE1_PNG), f"Invalid PHASE1 screenshot: {PHASE1_PNG}"
            p1_rgb = _rgb_mean(PHASE1_PNG)
            st_p1 = sess.state() or {}
            p1_probe = _parse_mut_probe(str(sess.lua_eval(LUA_MUTATION_PROBE)))
            p1_probe["remaining_enemies"] = int(st_p1.get("remaining_enemies") or 15)
            p1_probe["defeated"] = 15 - p1_probe["remaining_enemies"]
            p1_probe["life_point"] = int(st_p1.get("life_point") or 0)
            print(
                f"  [phase1] outer_blocked={outer_blocked_p1} wall_not_ranged={wall_not_ranged_p1} "
                f"defeated={p1_probe['defeated']}/15 life={p1_probe['life_point']} | {p1_probe.get('raw')}",
                flush=True,
            )

            # Step across Phase 2 Cataclysm (`t = 4.2s`, +0.9s dissolve -> `t = 5.4s`, ~102 more frames)!
            for _ in range(4):
                sess.step(frames=26, mode="realtime", include_trace=False)
            time.sleep(0.30)
            sess.screenshot(PHASE2_PNG)
            assert _png_is_valid(PHASE2_PNG), f"Invalid PHASE2 screenshot: {PHASE2_PNG}"
            p2_rgb = _rgb_mean(PHASE2_PNG)
            st_p2 = sess.state() or {}
            p2_probe = _parse_mut_probe(str(sess.lua_eval(LUA_MUTATION_PROBE)))
            p2_probe["remaining_enemies"] = int(st_p2.get("remaining_enemies") or 15)
            p2_probe["defeated"] = 15 - p2_probe["remaining_enemies"]
            p2_probe["life_point"] = int(st_p2.get("life_point") or 0)
            mae_p1_p2 = _mae(PHASE1_PNG, PHASE2_PNG)
            print(f"  [phase2] MAE(p1,p2)={mae_p1_p2:.2f} defeated={p2_probe['defeated']}/15 life={p2_probe['life_point']} | {p2_probe.get('raw')}", flush=True)

            # Phase 3 Empirical Gameplay Proofs:
            #  1) Deploy Exusiai (`char_103_angel`) onto PREVIOUSLY HIDDEN `outer_ring` highland `(0, 6)`!
            #  2) Deploy Eyjafjalla (`char_180_amgoat`) onto PREVIOUSLY FLAT ROAD now raised `tile_wall` `(4, 6)`!
            bt_angel_p2 = {(int(t["row"]), int(t["col"])) for t in (sess.buildable_tiles("char_103_angel").get("tiles") or [])}
            bt_eyja_p2 = {(int(t["row"]), int(t["col"])) for t in (sess.buildable_tiles("char_180_amgoat").get("tiles") or [])}
            outer_unlocked_p2 = (0, 6) in bt_angel_p2
            wall_ranged_p2 = (4, 6) in bt_eyja_p2

            d_angel = sess.deploy("char_103_angel", 0, 6, direction="up", commit=True) if outer_unlocked_p2 else {"ok": False}
            d_eyja = sess.deploy("char_180_amgoat", 4, 6, direction="right", commit=True) if wall_ranged_p2 else {"ok": False}
            print(
                f"  [phase3_deploy] outer_(0,6)={outer_unlocked_p2}/{d_angel.get('ok')} "
                f"raised_wall_(4,6)={wall_ranged_p2}/{d_eyja.get('ok')}",
                flush=True,
            )

            # Step 300 more frames (+10.0s -> t ≈ 15.4s) so:
            #  - All 5/5 North Bridge Hounds fall into the genuine `HoleTile` pit `(7,7)-(7,8)` & die (0 ops reach row 7!),
            #  - Central ground enemies visibly reroute UP around raised `(4,6..7)` onto `row 5` & catch `tile_infection (5,8)` buff,
            #  - Hoshiguma holds `(4,4)` with live `tile_healing` BuffTile buff (`hosh_heal=1`),
            #  - Protected `enemy_1006_shield` climbs NORTH up `(3,10)->(4,10)` around collapsed void!
            max_row5_rerouted = 0
            max_inf_enemies = 0
            max_hosh_heal = int(p2_probe.get("hosh_heal", 0))
            for _ in range(10):
                sess.step(frames=30, mode="realtime", include_trace=False)
                mid_p = _parse_mut_probe(str(sess.lua_eval(LUA_MUTATION_PROBE)))
                max_row5_rerouted = max(max_row5_rerouted, int(mid_p.get("row5", 0)))
                max_inf_enemies = max(max_inf_enemies, int(mid_p.get("inf_en", 0)))
                max_hosh_heal = max(max_hosh_heal, int(mid_p.get("hosh_heal", 0)))

            time.sleep(0.30)
            sess.screenshot(PHASE3_PNG)
            assert _png_is_valid(PHASE3_PNG), f"Invalid PHASE3 screenshot: {PHASE3_PNG}"
            p3_rgb = _rgb_mean(PHASE3_PNG)
            p3_probe = _parse_mut_probe(str(sess.lua_eval(LUA_MUTATION_PROBE)))
            mae_p1_p3 = _mae(PHASE1_PNG, PHASE3_PNG)
            st_cm_end = sess.client.request({"cmd": "custom_map_status"}).get("custom_map") or st_cm
            st_live = sess.state() or {}
            p3_probe["remaining_enemies"] = int(st_live.get("remaining_enemies") or 0)
            p3_probe["defeated"] = 15 - p3_probe["remaining_enemies"]
            p3_probe["life_point"] = int(st_live.get("life_point") or 0)
            pit_falls_verified = max(0, 5 - int(p3_probe.get("pit_alive", 5)))
            assert outer_blocked_p1 and outer_unlocked_p2 and d_angel.get("ok"), "outer_ring expansion proof failed"
            assert wall_not_ranged_p1 and wall_ranged_p2 and d_eyja.get("ok"), "tile_wall highland raise proof failed"
            assert pit_falls_verified >= 5 and p3_probe["life_point"] == 20, f"HoleTile pitfall proof failed: falls={pit_falls_verified}, life={p3_probe['life_point']}"
            assert max_hosh_heal >= 1, "BuffTile tile_healing proof failed"
            assert max_row5_rerouted >= 1, "tile_wall dynamic reroute proof failed"
            assert max_inf_enemies >= 1, "BuffTile tile_infection proof failed"

            meta = {
                "benchmark_id": "mech_43_dynamic_terrain_mutation",
                "title": "基准 ㊸ · 「众生行记 × 熄日」动态扩图 + 地形坍塌 + 3D 视觉层 + 真原版实时地块变换 (LevelDirector × TileMutator · Tier 2)",
                "subtitle": "零宿主 14×9 显式零自动挂载声明式导演实机：外环扩图部署 + 坍塌避让重路由 + 神殿 3D 视觉层 + 真原版 tile_hole 坠落致死 / tile_wall 升台绕路 / BuffTile 实装",
                "tier": 2,
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "rogue6_b-7",
                "mounted_themes": ["act42side_10", "act42side_09"],
                "components": cfg.get("components"),
                "images": {
                    "phase1": f"images/{PHASE1_PNG.name}",
                    "phase2": f"images/{PHASE2_PNG.name}",
                    "phase3": f"images/{PHASE3_PNG.name}",
                },
                "rgb_mean": {
                    "phase1": [round(x, 1) for x in p1_rgb],
                    "phase2": [round(x, 1) for x in p2_rgb],
                    "phase3": [round(x, 1) for x in p3_rgb],
                },
                "mae_phase1_vs_phase2": round(mae_p1_p2, 2),
                "mae_phase1_vs_phase3": round(mae_p1_p3, 2),
                "camera_note": cam_note,
                "bundle_dir": str(bundle_dir.relative_to(REPO_ROOT)),
                "validation_warnings": [],
                "runtime": {
                    "realtime_shader_loaded": st_cm_end.get("realtime_shader_loaded"),
                    "heightfield_uploaded": st_cm_end.get("heightfield_uploaded"),
                    "qs_shadows": st_cm_end.get("qs_shadows"),
                    "components": st_cm_end.get("components") or {},
                    "director": st_cm_end.get("director") or {},
                    "env_lighting": st_cm_end.get("env_lighting") or {},
                    "errors": st_cm_end.get("errors") or [],
                },
                "mutation_telemetry": {
                    "phase1": p1_probe,
                    "phase2": p2_probe,
                    "phase3": p3_probe,
                    "empirical_checks": {
                        "zero_auto_mount_camera": not bool(((st_cm_end.get("components") or {}).get("camera") or {}).get("attached", True)),
                        "zero_auto_mount_vision": not bool(((st_cm_end.get("components") or {}).get("vision") or {}).get("active", True)),
                        "outer_ring_blocked_phase1": outer_blocked_p1,
                        "outer_ring_unlocked_phase2": outer_unlocked_p2,
                        "outer_ring_deploy_exusiai": bool(d_angel.get("ok", False)),
                        "wall_not_ranged_phase1": wall_not_ranged_p1,
                        "wall_ranged_phase2": wall_ranged_p2,
                        "raised_wall_deploy_eyja": bool(d_eyja.get("ok", False)),
                        "pit_hole_falls_verified": pit_falls_verified,
                        "life_point_intact": p3_probe["life_point"],
                        "total_defeated_enemies": p3_probe["defeated"],
                        "hoshiguma_tile_healing_buff": bool(max_hosh_heal > 0),
                        "max_row5_rerouted_enemies": max_row5_rerouted,
                        "max_infected_enemies": max_inf_enemies,
                    },
                    "deployments": {
                        "char_136_hsguma": {"pos": [4, 4], "ok": bool(d_hosh.get("ok", True))},
                        "char_103_angel": {"pos": [0, 6], "ok": bool(d_angel.get("ok", False))},
                        "char_180_amgoat": {"pos": [4, 6], "ok": bool(d_eyja.get("ok", False))},
                    },
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "remaining_enemies": p3_probe["remaining_enemies"],
                    "defeated_enemies": p3_probe["defeated"],
                    "life_point": p3_probe["life_point"],
                },
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(
                f"DONE [#43 Dynamic Mutation] ({meta['elapsed_seconds']}s): "
                f"outer={outer_blocked_p1}->{outer_unlocked_p2} wall={wall_not_ranged_p1}->{wall_ranged_p2} "
                f"pit_falls={pit_falls_verified}/5 defeated={p3_probe['defeated']}/15 life={p3_probe['life_point']}/20 "
                f"hosh_heal={max_hosh_heal} row5_reroute={max_row5_rerouted} inf_en={max_inf_enemies} "
                f"shield={p3_probe.get('shield')} "
                f"mae12={meta['mae_phase1_vs_phase2']} mae13={meta['mae_phase1_vs_phase3']} "
                f"errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        if slot_tmp_dir.exists():
            shutil.rmtree(slot_tmp_dir, ignore_errors=True)
    return meta


def main() -> int:
    ap = argparse.ArgumentParser(description="Benchmark #43: Dynamic Terrain Expansion, Collapse & Real Runtime Tile Mutation")
    ap.add_argument("--slot", default="sw_b3", help="Warm slot name (default: sw_b3)")
    ap.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    ap.add_argument("--keep-warm", action="store_true", help="Keep warm Unity player alive after run")
    ap.add_argument("--dry-run", action="store_true", help="Validate & export portable bundle without Unity")
    args = ap.parse_args()
    run_benchmark(slot=args.slot, display=args.display, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
