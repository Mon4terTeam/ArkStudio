#!/usr/bin/env python3
"""Benchmark #32: Dual-Mechanic Mix — ro5 Sui Garden Transformation & Relics x ro4 Sarkaz Era Spine, Packbeast & Storm.

Zero-donor 12x8 Yan Sui Temple courtyard authored purely via structured `CustomLevelBuilder` +
`CustomMapBuilder.from_theme_pack("rogue5_2-2", mode="standalone")` +
dual `ro5` (`rogue_yan`) & `ro4` (`rogue_skz` + `env_008_lightning_ally_enemy`) mechanics
(ZERO `from_ascii`, ZERO synthetic assets, `preserve_backdrop=False`):

  - **North Wing (`ro5` — 岁的界园志异: 化境地块 / 遗物中枢 / 雕伥 / 宝葫芦)**:
    `map_tags=["rogue_yan"]`, A-class golden-glowing `tile_dygmny_1` (lowland melee),
    `tile_dygmny_2` (lowland unbuildable), and `tile_dygmny_3` (highland ranged) +
    `trap_251_buftrp` Relic Hub (`遗物中枢`, `skill_index=-1`) + twin spaced `trap_222_rgdysm`
    Carved Specters (`雕伥`, periodically summoning unharmful `enemy_2101_dyspll`) +
    twin `trap_223_dynbox` Sui Treasure Gourds (`宝葫芦`) + live `ro5` enemies
    (`enemy_2101_dyspll`, `enemy_2102_dytmbr`, `enemy_2104_dycast`, `enemy_2105_dyrnge`, `enemy_2106_dyremy`)!
  - **South Wing (`ro4` — 萨卡兹的无终奇语: 年代之刺 / 驮兽旅行家 / 雷暴天气)**:
    `map_tags=["rogue_skz"]`, `rogue_4_parasitic_buff`, twin glowing `trap_760_skztzs`
    Spines of Epochs (`年代之刺`, `skill_index=-1`, high-aggro objective construct with purple Epoch aura) +
    `trap_764_skzshp` Traveling Packbeast (`驮兽旅行家`, `skill_index=-1`, +2 DP every 5s) +
    `env_008_lightning_ally_enemy` (`env_system_new` storm lightning `map_thunder_ground_1`) +
    live `ro4` enemies (`enemy_2065_skzjs`, `enemy_2067_skzcy`, `enemy_2069_skzbox`, `enemy_2086_skzdwx`)!

Outputs (under `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/`):
  - `mech_32_rogue_dygmny_spine_pre.png`  (Sui transformation tiles, Carved Specters, Gourds, Era Spines & Packbeast)
  - `mech_32_rogue_dygmny_spine_live.png` (live Sui Garden + Sarkaz Era Spine clash under active storm lightning!)
  - `mech_32_meta.json`                   (30Hz telemetry: dygmny tiles, ro5/ro4 traps, Packbeast, lightning VFX)
  - Portable bundle: `ark-battle/exports/custom_map_bundles/mech_32_rogue_dygmny_spine/`

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_32_rogue_dygmny_spine.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_32_rogue_dygmny_spine.py --slot sw_b2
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
    TMP_QA_ROOT,
    _png_is_valid,
    _rgb_mean,
    _settle_and_snap,
)
from custom_map_kit.runtime_helpers import EMPTY_BATTLE_SCENE  # noqa: E402

V2_IMG_DIR = (
    ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview/custom_map_v2/images"
).resolve()
BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_32_rogue_dygmny_spine").resolve()

OPERATORS: list[dict[str, Any]] = [
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 0},
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
    {"id": "char_103_angel", "evolvePhase": 2, "level": 90, "skillIndex": 2},
]


def build_rogue_dygmny_spine_level() -> CustomLevelBuilder:
    """Author a 12x8 dual-wing arena: North ro5 Sui Transformation x South ro4 Era Spine & Storm."""
    lvl = CustomLevelBuilder(
        12,
        8,
        default_tile="tile_road",
        level_id="Custom/mech_32_rogue_dygmny_spine",
        initial_cost=85,
        max_cost=99,
        life_points=20,
        character_limit=9,
        random_seed=320504,
    )

    # Outer Yan Temple carved walls & forbidden borders
    lvl.fill_rect(7, 1, 7, 10, "tile_wall")
    lvl.fill_rect(0, 1, 0, 10, "tile_wall")
    for r in range(8):
        lvl.set_tile(r, 0, "tile_forbidden")
        lvl.set_tile(r, 11, "tile_forbidden")

    # Inner elevated terraces separating North Sui Courtyard & South Sarkaz Era Spine lane
    for wr, wc in ((4, 2), (4, 3), (3, 3), (3, 8), (3, 9)):
        lvl.set_tile(wr, wc, "tile_wall")

    # --- NORTH WING (`ro5` — 岁的界园志异: 化境地块 + 遗物中枢 + 雕伥 + 宝葫芦) ---
    # 5 deployable lowland Sui transformation tiles (`tile_dygmny_1`)
    for tr, tc in ((5, 4), (5, 5), (5, 6), (6, 5), (6, 6)):
        lvl.set_functional_tile(tr, tc, "tile_dygmny_1", height_type=0, buildable_type=1, passable_mask=3)
    # 2 horizontally spaced unbuildable lowland Sui transformation tiles (`tile_dygmny_2`) for Carved Specters
    for tr, tc in ((6, 7), (6, 9)):
        lvl.set_functional_tile(tr, tc, "tile_dygmny_2", height_type=0, buildable_type=0, passable_mask=3)
    # 3 deployable highland Sui transformation tiles (`tile_dygmny_3`) for ranged casters
    for tr, tc in ((6, 3), (6, 4), (4, 6)):
        lvl.set_functional_tile(tr, tc, "tile_dygmny_3", height_type=1, buildable_type=2, passable_mask=2)

    # `trap_251_buftrp` (遗物中枢 Relic Hub — exact vanilla corner position `(0,0)`, skills=[])
    lvl.add_trap("trap_251_buftrp", 0, 0, direction="UP", hidden=False, skill_index=-1)
    # Twin spaced `trap_222_rgdysm` (雕伥 Carved Specters — zero sprite overlap across col 7 & col 9!)
    rgdysm_bb = [
        {"key": "talent@interval", "value": 8.0, "valueStr": None},
        {"key": "attack@enemy_key", "value": 0.0, "valueStr": "enemy_2101_dyspll"},
        {"key": "enemy_key", "value": 0.0, "valueStr": "enemy_2101_dyspll"},
        {"key": "attack@is_unharmful", "value": 1.0, "valueStr": None},
    ]
    lvl.add_trap(
        "trap_222_rgdysm", 6, 7, direction="LEFT", hidden=False, level=2,
        skill_index=0, alias="trap_222_rgdysm#1", extra_bb=rgdysm_bb,
    )
    lvl.add_trap(
        "trap_222_rgdysm", 6, 9, direction="LEFT", hidden=False, level=2,
        skill_index=0, alias="trap_222_rgdysm#2", extra_bb=rgdysm_bb,
    )
    # Twin `trap_223_dynbox` (宝葫芦 Sui Treasure Gourds resting on `tile_dygmny_1` matching vanilla `ro5`)
    lvl.add_trap(
        "trap_223_dynbox", 6, 5, direction="UP", hidden=False, level=2,
        skill_index=0, alias="trap_223_dynbox#1",
    )
    lvl.add_trap(
        "trap_223_dynbox", 5, 6, direction="UP", hidden=False, level=2,
        skill_index=0, alias="trap_223_dynbox#2",
    )

    # --- SOUTH WING (`ro4` — 萨卡兹的无终奇语: 年代之刺 + 驮兽旅行家 + 雷暴天气) ---
    # Twin `trap_760_skztzs` (年代之刺 Spine of Epochs — skills=[], high-aggro constructs with purple Epoch aura)
    lvl.add_trap(
        "trap_760_skztzs", 3, 5, direction="LEFT", hidden=False,
        skill_index=-1, alias="trap_760_skztzs#1",
    )
    lvl.add_trap(
        "trap_760_skztzs", 2, 7, direction="LEFT", hidden=False,
        skill_index=-1, alias="trap_760_skztzs#2",
    )
    # `trap_764_skzshp` (驮兽旅行家 Traveling Packbeast — skills=[], +2 DP every 5s, open South promenade)
    lvl.add_trap(
        "trap_764_skzshp", 1, 3, direction="RIGHT", hidden=False,
        skill_index=-1, alias="trap_764_skzshp#1",
    )
    # `env_008_lightning_ally_enemy` (exact `level_rogue4_b-7` storm lightning controller)
    lvl.add_env_system(
        "env_008_lightning_ally_enemy",
        blackboard=[
            {"key": "interval", "value": 8.0, "valueStr": None},
            {"key": "value", "value": 1500.0, "valueStr": None},
            {"key": "delay", "value": 3.0, "valueStr": None},
            {"key": "level", "value": 2.0, "valueStr": None},
            {"key": "lightning_effect", "value": 0.0, "valueStr": "map_thunder_ground_1"},
            {"key": "times", "value": 3.0, "valueStr": None},
            {"key": "cnt", "value": 3.0, "valueStr": None},
        ],
    )

    # Portals: West exits & East breach gates
    lvl.set_tile(5, 0, "tile_end")
    lvl.set_tile(2, 0, "tile_end")
    lvl.set_tile(5, 11, "tile_start")
    lvl.set_tile(2, 11, "tile_start")

    # Routes across North Sui Transformation Garden & South Sarkaz Era Spine lane
    r_ro5_a = lvl.add_route((5, 11), (5, 0), checkpoints=[(5, 9), (5, 7), (5, 5), (5, 3), (5, 1)])
    r_ro5_b = lvl.add_route((5, 11), (5, 0), checkpoints=[(5, 9), (6, 8), (6, 6), (5, 5), (5, 2), (5, 1)])
    r_ro4_a = lvl.add_route((2, 11), (2, 0), checkpoints=[(2, 9), (2, 7), (2, 5), (2, 3), (2, 1)])
    r_ro4_b = lvl.add_route((2, 11), (2, 0), checkpoints=[(1, 10), (1, 8), (1, 6), (2, 5), (2, 2), (2, 1)])

    # Live PC 2.8.01 `ro5` Sui Garden enemies (North wing — guarantees `enemy_2101_dyspll` in enemyDbRefs!)
    lvl.add_spawn("enemy_2101_dyspll", count=3, pre_delay=0.2, interval=2.2, route_index=r_ro5_a)
    lvl.add_spawn("enemy_2102_dytmbr", count=3, pre_delay=0.8, interval=2.5, route_index=r_ro5_b)
    lvl.add_spawn("enemy_2104_dycast", count=2, pre_delay=1.5, interval=3.0, route_index=r_ro5_a)
    lvl.add_spawn("enemy_2105_dyrnge", count=2, pre_delay=2.1, interval=3.0, route_index=r_ro5_b)
    lvl.add_spawn("enemy_2106_dyremy", count=2, pre_delay=2.7, interval=3.2, route_index=r_ro5_a)

    # Live PC 2.8.01 `ro4` Sarkaz enemies (South wing — guarantees `enemy_2065_skzjs` in enemyDbRefs!)
    lvl.add_spawn("enemy_2065_skzjs", count=3, pre_delay=0.2, interval=2.2, route_index=r_ro4_a)
    lvl.add_spawn("enemy_2067_skzcy", count=3, pre_delay=0.9, interval=2.5, route_index=r_ro4_b)
    lvl.add_spawn("enemy_2069_skzbox", count=2, pre_delay=1.6, interval=2.8, route_index=r_ro4_a)
    lvl.add_spawn("enemy_2086_skzdwx", count=2, pre_delay=2.3, interval=3.2, route_index=r_ro4_b)

    # Pre-register summoned apopsis sub-enemies (`trap_760_skztzs` dynamically summons `enemy_2088_skzdwz`!)
    for sub_id in ("enemy_2087_skzdwy", "enemy_2088_skzdwz", "enemy_2085_skzjxd", "enemy_2121_dyspl2"):
        lvl.add_enemy_ref(sub_id)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"Benchmark #32 level validation failed: {warns}")
    return lvl


def build_rogue_dygmny_spine_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build bronze-and-ivory `rogue5_2-2` Yan Temple arena stacking `ro5` (`rogue_yan`) + `ro4` (`rogue_skz`)."""
    w, h = level.size
    b = (
        CustomMapBuilder.from_theme_pack("rogue5_2-2", mode="standalone", map_size=(w, h))
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.14, 0.22, 0.20])  # Jade-pine pond horizon matching `ro5_2_2_v2_shadows.png`
        .set_albedo_gain(1.12)
    )
    # Stack dual roguelike mechanics (`rogue_yan` from ro5 + `rogue_skz` & `rogue_4_parasitic_buff` from ro4)
    b.apply_theme_mechanics("rogue5_2-2", level)
    b.apply_theme_mechanics("rogue4_b-3-c", level)
    b.enable_functional_tile_fallbacks(level, style_mode="auto")

    # Warm Yan temple daylight so inlaid gold courtyard stone, golden `tile_dygmny_*`, Era Spines & lightning pop
    b.apply_shadow_profile("outdoor_crisp")
    b.set_sun(
        euler_deg=[36.0, -18.0, 112.0],
        color=[1.0, 0.95, 0.90],
        intensity=1.10,
        cast_shadows=True,
        shadow_strength=0.42,
    )
    b.set_ambient(
        sky=[0.68, 0.72, 0.78],
        equator=[0.56, 0.58, 0.64],
        ground=[0.38, 0.40, 0.44],
    )
    b.set_exposure(1.14)
    b.set_lighting_scales(tonemap_knee=1.34, spec_scale=0.34)

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Benchmark #32 map validation warnings: {warns}")
    return b


LUA_ROGUE_DYGMNY_SPINE_PROBE = """
local t_counts = {}
local seen_trap_iid = {}
local traps = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Trap))
for i = 0, traps.Length - 1 do
    local tr = traps[i]
    local ok, tid = pcall(function() return tr.data.id end)
    local oki, iid = pcall(function() return tr:GetInstanceID() end)
    if ok and tid then
        if oki and iid then seen_trap_iid[iid] = true end
        t_counts[tid] = (t_counts[tid] or 0) + 1
    end
end

local chars = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Character))
local c_info = {}
for i = 0, chars.Length - 1 do
    local ch = chars[i]
    local ok, cid = pcall(function() return ch.data.id end)
    local oki, iid = pcall(function() return ch:GetInstanceID() end)
    if ok and cid then
        if string.sub(cid, 1, 5) == "char_" then
            local gp = ch.gridPosition
            table.insert(c_info, string.format("%s@(%d,%d)", cid, gp.row, gp.col))
        elseif string.sub(cid, 1, 5) == "trap_" and not (oki and iid and seen_trap_iid[iid]) then
            t_counts[cid] = (t_counts[cid] or 0) + 1
        end
    end
end
table.sort(c_info)

local tc_parts = {}
for k, v in pairs(t_counts) do table.insert(tc_parts, string.format("%s=%d", k, v)) end
table.sort(tc_parts)

local dyg_counts = {d1=0, d2=0, d3=0}
local m = CS.Torappu.Battle.Map.instance
if m then
    for r = 0, 7 do
        for c = 0, 11 do
            local tile = m:GetTile(r, c)
            if tile then
                local tk = tostring(tile.tileKey)
                if tk == "tile_dygmny_1" then dyg_counts.d1 = dyg_counts.d1 + 1
                elseif tk == "tile_dygmny_2" then dyg_counts.d2 = dyg_counts.d2 + 1
                elseif tk == "tile_dygmny_3" then dyg_counts.d3 = dyg_counts.d3 + 1
                end
            end
        end
    end
end

local thunder_go = 0
local all_go = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.UnityEngine.Transform))
for i = 0, all_go.Length - 1 do
    local nm = tostring(all_go[i].name)
    if string.find(nm, "thunder") or string.find(nm, "lightning") then
        thunder_go = thunder_go + 1
    end
end

local enemies = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
return string.format(
    "dyg=[d1=%d,d2=%d,d3=%d] traps=[%s] thunderGO=%d chars=%d[%s] enemies=%d",
    dyg_counts.d1, dyg_counts.d2, dyg_counts.d3,
    table.concat(tc_parts, ","), thunder_go,
    #c_info, table.concat(c_info, "; "), enemies.Length
)
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark #32: Dual-Mechanic ro5 Sui Transformation x ro4 Era Spine, Packbeast & Storm"
    )
    parser.add_argument("--slot", default="sw_b2", help="Warm-player slot (default: sw_b2)")
    parser.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    parser.add_argument("--dry-run", action="store_true", help="Validate & export bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after run")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_rogue_dygmny_spine_level()
    builder = build_rogue_dygmny_spine_map(level)

    if BUNDLE_DIR.exists():
        shutil.rmtree(BUNDLE_DIR)
    bundle_path = builder.export_bundle(BUNDLE_DIR, custom_level=level)
    exported = CustomMapBuilder.from_config_file(bundle_path / "map_config.json")
    exported.set_map_size(*level.size)
    bundle_warns = exported.validate(check_files=True)
    if bundle_warns:
        raise AssertionError(f"Exported bundle warnings: {bundle_warns}")

    bundle_manifest = json.loads((bundle_path / "bundle_manifest.json").read_text(encoding="utf-8"))
    print(
        f"Exported bundle -> {bundle_path} (assets={bundle_manifest['total_assets']}, warns=0)",
        flush=True,
    )
    if args.dry_run:
        return 0

    cfg = exported.to_config()
    cfg["asset_root"] = str(bundle_path)
    lvl_doc = json.loads((bundle_path / "custom_level.json").read_text(encoding="utf-8"))

    V2_IMG_DIR.mkdir(parents=True, exist_ok=True)
    pre_png = V2_IMG_DIR / "mech_32_rogue_dygmny_spine_pre.png"
    live_png = V2_IMG_DIR / "mech_32_rogue_dygmny_spine_live.png"
    meta_out = V2_IMG_DIR / "mech_32_meta.json"
    slot_tmp = TMP_QA_ROOT / args.slot
    slot_tmp.mkdir(parents=True, exist_ok=True)
    pre_rebuild = slot_tmp / "mech32_pre_rebuild.png"

    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_32_rogue_dygmny_spine",
            custom_level=lvl_doc,
            scene_name=scene_name,
            operators=OPERATORS,
            headless=False,
            warm=True,
            warm_key=args.slot,
            worker_slot=args.slot,
            display=args.display,
            trace=False,
        ) as sess:
            sess.step(frames=6, mode="realtime")
            time.sleep(0.25)
            sess.screenshot(pre_rebuild)

            resp = sess.client.request({"cmd": "custom_map_rebuild", "config": cfg})
            cm = resp.get("custom_map") or {}
            if cm.get("errors"):
                raise AssertionError(f"custom_map_rebuild errors: {cm['errors']}")

            # 1. Pre-combat capture: golden Sui transformation tiles, spaced Carved Specters, Gourds, Spines & Packbeast
            _settle_and_snap(sess, pre_png, pre_rebuild, frames=16)
            probe_pre = str(sess.lua_eval(LUA_ROGUE_DYGMNY_SPINE_PROBE))
            st_pre = sess.state()

            # 2. Deploy operators onto golden Sui transformation tiles (North) & overlooking Era Spines/Packbeast (South)
            sess.deploy("char_136_hsguma", 5, 5, direction="right", commit=True)
            sess.deploy("char_180_amgoat", 6, 3, direction="right", commit=True)
            sess.deploy("char_151_myrtle", 2, 5, direction="right", commit=True)
            sess.deploy("char_103_angel", 3, 3, direction="right", commit=True)

            # 3. Step live 30Hz combat (~11.5s — active combat clash in BOTH wings + 2nd storm lightning burst + Packbeast DP!)
            step_res = sess.step(frames=345, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(live_png)
            probe_live = str(sess.lua_eval(LUA_ROGUE_DYGMNY_SPINE_PROBE))
            st_live = step_res.get("state") or sess.state()
    finally:
        if not args.keep_warm:
            stop_warm_players(key=args.slot)
            if slot_tmp.exists():
                shutil.rmtree(slot_tmp, ignore_errors=True)

    for p in (pre_png, live_png):
        if not _png_is_valid(p):
            raise RuntimeError(f"Invalid PNG: {p}")

    meta = {
        "benchmark_id": "mech_32_rogue_dygmny_spine",
        "title": "Benchmark #32 — Dual-Mechanic ro5 Sui Transformation x ro4 Era Spine, Packbeast & Storm (30Hz Live)",
        "theme_pack": "rogue5_2-2",
        "mechanics_wings": [
            "ro5 (rogue_yan + tile_dygmny_1/2/3 + trap_251_buftrp + 2x trap_222_rgdysm + 2x trap_223_dynbox + ro5 enemies)",
            "ro4 (rogue_skz + rogue_4_parasitic_buff + 2x trap_760_skztzs + trap_764_skzshp + env_008_lightning_ally_enemy + ro4 enemies)",
        ],
        "scene_name": EMPTY_BATTLE_SCENE,
        "preserve_backdrop": False,
        "zero_synthetic_assets": True,
        "zero_from_ascii": True,
        "map_size": list(level.size),
        "bundle_dir": str(bundle_path),
        "bundle_assets": int(bundle_manifest["total_assets"]),
        "pre_png": str(pre_png),
        "live_png": str(live_png),
        "pre_rgb": list(_rgb_mean(pre_png)),
        "live_rgb": list(_rgb_mean(live_png)),
        "pre_cost": st_pre.get("cost"),
        "live_frame": st_live.get("frame"),
        "live_cost": st_live.get("cost"),
        "live_life_point": st_live.get("life_point"),
        "live_enemies_alive": len(st_live.get("enemies") or []),
        "probe_pre": probe_pre,
        "probe_live": probe_live,
        "elapsed_s": round(time.monotonic() - t0, 2),
    }
    meta_out.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Benchmark #32 OK in {meta['elapsed_s']}s -> {pre_png.name}, {live_png.name}", flush=True)
    print(f"  pre:  {probe_pre}", flush=True)
    print(f"  live: {probe_live}", flush=True)
    print(
        f"  state: frame={meta['live_frame']}, cost={meta['pre_cost']}->{meta['live_cost']}, "
        f"lp={meta['live_life_point']}, enemies={meta['live_enemies_alive']}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
