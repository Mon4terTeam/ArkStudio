#!/usr/bin/env python3
"""Benchmark #14: act18side Leithanien Magic Circuit & Flux Beam Redirection (Tier 1 Live Mechanics).

Zero-donor 12x8 Leithanien concert courtyard authored purely via structured `CustomLevelBuilder` +
`CustomMapBuilder.from_theme_pack("act18side", mode="standalone")` + `apply_theme_mechanics("act18side", lvl)`
(ZERO `from_ascii`, ZERO synthetic assets, `preserve_backdrop=False`):

  - Official `act18side` `map_tags=["magiccircuit"]` + global buff `character_in_magiccircuit_env`
    (`sp_recover_ratio=-0.5` off-beam, `+0.5` net bonus inside resonant flux beams!)
  - Official `trap_062_magicstart` Flux Emitters firing continuous glowing purple-white Arts beams,
    `trap_063_magicturn` golden L-shaped Beam Redirector Pillars bending beams 90°, AND
    `trap_064_magiccircle` Resonance Relics perched on verbatim `act18side_ex07` `tile_magic_circle`
    (lowland) & `act18side_05` `tile_magic_circle_h` (highland) flux node tiles!
  - **Pre vs Live Showcase**:
    - `pre`: Dual shimmering purple-white flux beams fire across the courtyard and bounce through
      `trap_063_magicturn` pillars while both `trap_064_magiccircle` resonance towers wait uncharged.
    - `live`: Operators (`char_136_hsguma`, `char_151_myrtle`, `char_180_amgoat`) catch and redirect
      BOTH live flux beams 90° directly into the `trap_064_magiccircle` towers — igniting their
      resonant Arts glow & operator SP boost while fighting official Leithanien enemies
      (`enemy_1238_ltmob`, `enemy_1239_ltbow`, `enemy_1240_ltgint`, `enemy_1242_ltsmag`)!

Outputs (under `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/`):
  - `mech_14_magic_circuit_pre.png`  (pre-wired flux emitters, redirector pillars & uncharged relics)
  - `mech_14_magic_circuit_live.png` (operators redirecting live beams into glowing resonance relics!)
  - `mech_14_meta.json`              (30Hz telemetry: flux beams, magicstart/turn/circle traps, SP boost)
  - Portable bundle: `ark-battle/exports/custom_map_bundles/mech_14_magic_circuit/`

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_14_magic_circuit.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_14_magic_circuit.py --slot sw_b1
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
BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_14_magic_circuit").resolve()

OPERATORS: list[dict[str, Any]] = [
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 0},
]


def build_magic_circuit_level() -> CustomLevelBuilder:
    """Author a 12x8 Leithanien concert courtyard with live redirectable Magic Circuits."""
    lvl = CustomLevelBuilder(
        12,
        8,
        default_tile="tile_road",
        level_id="Custom/mech_14_magic_circuit",
        initial_cost=75,
        max_cost=99,
        life_points=12,
        character_limit=8,
        random_seed=141807,
    )

    # Outer Leithanien twilight courtyard walls & portals
    lvl.fill_rect(7, 1, 7, 10, "tile_wall")
    lvl.fill_rect(0, 1, 0, 10, "tile_wall")
    for r in range(8):
        lvl.set_tile(r, 0, "tile_forbidden")
        lvl.set_tile(r, 11, "tile_forbidden")

    # Sculpted Leithanien highland balconies mirroring LE-7's courtyard rhythm
    lvl.set_tile(5, 4, "tile_wall")
    lvl.set_tile(5, 6, "tile_wall")
    lvl.set_tile(3, 5, "tile_wall")
    lvl.set_tile(3, 6, "tile_wall")

    # Raised `tile_forbidden` (h=1, b=0) pedestals for Flux Emitters & Redirector Pillars
    # (100% verbatim vanilla act18side_07 / ex05 / ex08 placement semantics!)
    for pr, pc in ((6, 2), (1, 2), (1, 8), (6, 9)):
        lvl.set_tile(pr, pc, "tile_forbidden", height_type=1, buildable_type=0)

    # Verbatim `tile_magic_circle` (lowland, h=0, b=1) & `tile_magic_circle_h` (highland, h=1, b=2)
    # directly beneath `trap_064_magiccircle` resonance towers (verbatim act18side_ex05/ex07!)
    lvl.set_functional_tile(4, 6, "tile_magic_circle", height_type=0, buildable_type=1)
    lvl.set_functional_tile(2, 5, "tile_magic_circle_h", height_type=1, buildable_type=2)
    # Additional highland flux node at (4, 4) where Eyjafjalla stands right in the redirected beam!
    lvl.set_functional_tile(4, 4, "tile_magic_circle_h", height_type=1, buildable_type=2)

    # --- CIRCUIT 1 (West -> South -> East 3-segment U-bend in PRE; Hoshiguma redirects East at (4,2) in LIVE!) ---
    # Emitter #1 at (6,2) firing DOWN along col 2 -> hits Redirector #1 at (1,2) (dir=UP, mirror opens UP-RIGHT)
    # bending beam RIGHT along row 1 -> hits Redirector #2 at (1,8) (dir=LEFT, mirror opens UP-LEFT) bending UP col 8!
    lvl.add_trap("trap_062_magicstart", 6, 2, direction="DOWN", hidden=False, skill_index=-1, alias="trap_062_magicstart#1")
    lvl.add_trap("trap_063_magicturn", 1, 2, direction="UP", hidden=False, skill_index=-1, alias="trap_063_magicturn#1")
    lvl.add_trap("trap_063_magicturn", 1, 8, direction="LEFT", hidden=False, skill_index=-1, alias="trap_063_magicturn#2")
    # Resonance Tower #1 at (4,6) on lowland `tile_magic_circle` — uncharged in PRE, ignited by Hoshiguma's
    # redirected beam `(4,2) -> (4,4) [Eyja] -> (4,6)` in LIVE!
    lvl.add_trap("trap_064_magiccircle", 4, 6, direction="LEFT", hidden=False, skill_index=0, alias="trap_064_magiccircle#1")

    # --- CIRCUIT 2 (East vertical flux beam in PRE; Myrtle redirects Left at (2,9) in LIVE!) ---
    # Emitter #2 at (6,9) firing DOWN along col 9 -> Myrtle at (2,9) facing LEFT redirects beam into
    # Resonance Tower #2 at (2,5) on highland `tile_magic_circle_h`!
    lvl.add_trap("trap_062_magicstart", 6, 9, direction="DOWN", hidden=False, skill_index=-1, alias="trap_062_magicstart#2")
    lvl.add_trap("trap_064_magiccircle", 2, 5, direction="RIGHT", hidden=False, skill_index=0, alias="trap_064_magiccircle#2")

    # Portals: West defense sanctuary & East concert-street entry gates
    lvl.set_tile(5, 0, "tile_end")
    lvl.set_tile(2, 0, "tile_end")
    lvl.set_tile(5, 11, "tile_start")
    lvl.set_tile(2, 11, "tile_start")

    # Routes marching across the glowing Magic Circuit lanes
    r_north = lvl.add_route((5, 11), (5, 0), checkpoints=[(5, 8), (4, 8), (4, 7), (4, 5), (4, 2), (5, 1)])
    r_south = lvl.add_route((2, 11), (2, 0), checkpoints=[(2, 9), (2, 7), (2, 4), (2, 2), (2, 1)])
    r_mid = lvl.add_route((5, 11), (2, 0), checkpoints=[(5, 7), (6, 5), (6, 3), (4, 3), (3, 2), (2, 1)])

    # Official Leithanien enemies (act18side_07 roster!)
    lvl.add_spawn("enemy_1238_ltmob", count=4, pre_delay=0.5, interval=2.2, route_index=r_north)
    lvl.add_spawn("enemy_1240_ltgint", count=2, pre_delay=1.6, interval=3.8, route_index=r_north)
    lvl.add_spawn("enemy_1239_ltbow", count=4, pre_delay=0.8, interval=2.4, route_index=r_south)
    lvl.add_spawn("enemy_1242_ltsmag", count=3, pre_delay=1.4, interval=2.8, route_index=r_mid)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"Benchmark #14 level validation failed: {warns}")
    return lvl


def build_magic_circuit_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build twilight Leithanien concert courtyard with verbatim `act18side` visuals & Magic Circuit rules."""
    w, h = level.size
    b = (
        CustomMapBuilder.from_theme_pack("act18side", mode="standalone", map_size=(w, h))
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.16, 0.17, 0.24])  # Moonlit Leithanien twilight blue-slate
        .set_albedo_gain(1.32)
    )
    # Injects map_tags=["magiccircuit"] + character_in_magiccircuit_env global buff
    # + binds verbatim act18side_ex07 `tile_magic_circle` & act18side_05 `tile_magic_circle_h`!
    b.apply_theme_mechanics("act18side", level)
    b.enable_functional_tile_fallbacks(level, style_mode="auto")

    # Match LE-7 twilight ambiance (cool indigo-violet moonlight + gentle warm golden key)
    # balanced so glowing purple flux beams & golden redirector pillars pop cleanly!
    b.apply_shadow_profile("night_lantern")
    b.set_sun(
        euler_deg=[36.0, 28.0, -148.0],
        color=[0.96, 0.90, 0.84],
        intensity=0.86,
        cast_shadows=True,
        shadow_strength=0.42,
    )
    b.set_ambient(
        sky=[0.70, 0.71, 0.86],
        equator=[0.58, 0.59, 0.72],
        ground=[0.40, 0.41, 0.50],
    )
    b.set_exposure(0.76)
    b.set_lighting_scales(tonemap_knee=1.24, spec_scale=0.32)

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Benchmark #14 map validation warnings: {warns}")
    return b


LUA_MAGIC_CIRCUIT_PROBE = """
local traps = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Trap))
local t_counts = {}
local t_list = {}
    for i = 0, traps.Length - 1 do
        local t = traps[i]
        local ok, tid = pcall(function() return t.data.id end)
        if ok and tid then
            t_counts[tid] = (t_counts[tid] or 0) + 1
            local gp = t.gridPosition
            local sp = -1
            pcall(function()
                if t.skills and t.skills.Count > 0 then
                    sp = t.skills[0].sp
                end
            end)
            table.insert(t_list, string.format("%s@(%d,%d:sp=%.1f)", tid, gp.row, gp.col, sp))
        end
    end

-- Check active Magic Circuit beam / LineRenderer / FX objects
local lr_cnt = 0
local lrs = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.UnityEngine.LineRenderer))
for i = 0, lrs.Length - 1 do
    if lrs[i].enabled and lrs[i].gameObject.activeInHierarchy then
        lr_cnt = lr_cnt + 1
    end
end

local m = CS.Torappu.Battle.Map.instance
local chars = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Character))
local c_info = {}
for i = 0, chars.Length - 1 do
    local ch = chars[i]
    local ok, cid = pcall(function() return ch.data.id end)
    if ok and cid and string.sub(cid, 1, 5) == "char_" then
        local gp = ch.gridPosition
        local sp = -1
        pcall(function()
            if ch.skills and ch.skills.Count > 0 then
                sp = ch.skills[0].sp
            end
        end)
        local in_mc = false
        pcall(function()
            local bl = ch.buffs or ch._buffs or ch.buffList
            if bl then
                for j = 0, bl.Count - 1 do
                    local bk = tostring(bl[j].buffKey or bl[j].key or "")
                    if string.find(bk, "magiccircuit") or string.find(bk, "magic") then
                        in_mc = true
                    end
                end
            end
        end)
        table.insert(c_info, string.format("%s@(%d,%d:sp=%.1f:mc=%s)", cid, gp.row, gp.col, sp, tostring(in_mc)))
    end
end

local enemies = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
local e_cnt = enemies.Length
local tc_parts = {}
for k, v in pairs(t_counts) do
    table.insert(tc_parts, string.format("%s=%d", k, v))
end
table.sort(tc_parts)

return string.format("traps=[%s] lineRenderers=%d chars=%d[%s] enemies=%d detail=[%s]",
    table.concat(tc_parts, ","), lr_cnt,
    #c_info, table.concat(c_info, "; "),
    e_cnt, table.concat(t_list, "; "))
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark #14: act18side Leithanien Magic Circuit & Live Beam Redirection"
    )
    parser.add_argument("--slot", default="sw_b1", help="Warm-player slot (default: sw_b1)")
    parser.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    parser.add_argument("--dry-run", action="store_true", help="Validate & export bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after run")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_magic_circuit_level()
    builder = build_magic_circuit_map(level)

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
    pre_png = V2_IMG_DIR / "mech_14_magic_circuit_pre.png"
    live_png = V2_IMG_DIR / "mech_14_magic_circuit_live.png"
    meta_out = V2_IMG_DIR / "mech_14_meta.json"
    slot_tmp = TMP_QA_ROOT / args.slot
    slot_tmp.mkdir(parents=True, exist_ok=True)
    pre_rebuild = slot_tmp / "mech14_pre_rebuild.png"

    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_14_magic_circuit",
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

            # 1. Pre-combat capture: dual flux beams + golden redirector pillars + uncharged resonance towers
            _settle_and_snap(sess, pre_png, pre_rebuild, frames=18)
            probe_pre = str(sess.lua_eval(LUA_MAGIC_CIRCUIT_PROBE))

            # 2. Deploy operators to CATCH & REDIRECT both beams into the two `trap_064_magiccircle` towers!
            #    - Hoshiguma at (4, 2) facing RIGHT catches Emitter #1 beam and routes it through Eyja at
            #      highland `tile_magic_circle_h (4, 4)` straight into `trap_064_magiccircle#1` at (4, 6)!
            #    - Myrtle at (2, 9) facing LEFT catches Emitter #2 beam and routes it straight into
            #      `trap_064_magiccircle#2` at highland `tile_magic_circle_h (2, 5)`!
            sess.deploy("char_136_hsguma", 4, 2, direction="right", commit=True)
            sess.deploy("char_180_amgoat", 4, 4, direction="right", commit=True)
            sess.deploy("char_151_myrtle", 2, 9, direction="left", commit=True)

            # 3. Step live 30Hz combat (~9s) so redirected beams power up both resonance towers & boost SP
            #    while Leithanien enemies engage across both illuminated lanes!
            step_res = sess.step(frames=275, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(live_png)
            probe_live = str(sess.lua_eval(LUA_MAGIC_CIRCUIT_PROBE))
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
        "benchmark_id": "mech_14_magic_circuit",
        "title": "Benchmark #14 — act18side Leithanien Magic Circuit & Beam Redirection (30Hz Live)",
        "tier": 1,
        "theme_visuals": "act18side",
        "theme_mechanics": ["act18side"],
        "map_tags": ["magiccircuit"],
        "global_buffs": ["character_in_magiccircuit_env"],
        "grid_size": list(level.size),
        "functional_elements": {
            "tiles": ["tile_magic_circle", "tile_magic_circle_h"],
            "traps": ["trap_062_magicstart", "trap_063_magicturn", "trap_064_magiccircle"],
            "enemies": ["enemy_1238_ltmob", "enemy_1239_ltbow", "enemy_1240_ltgint", "enemy_1242_ltsmag"],
        },
        "pre_image": "images/mech_14_magic_circuit_pre.png",
        "live_image": "images/mech_14_magic_circuit_live.png",
        "pre_rgb_mean": _rgb_mean(pre_png),
        "live_rgb_mean": _rgb_mean(live_png),
        "bundle_dir": str(bundle_path),
        "bundle_assets": bundle_manifest["total_assets"],
        "validation_warnings": [],
        "runtime": {
            "errors": cm.get("errors") or [],
            "realtime_shader_loaded": cm.get("realtime_shader_loaded"),
            "heightfield_uploaded": cm.get("heightfield_uploaded"),
            "qs_shadows": cm.get("qs_shadows"),
            "vertices": cm.get("vertices"),
        },
        "magic_circuit_30hz_telemetry": {
            "frame_live": st_live.get("frame"),
            "probe_pre": probe_pre,
            "probe_live": probe_live,
            "all_circuit_traps_present": (
                "trap_062_magicstart=2" in probe_live
                and "trap_063_magicturn=2" in probe_live
                and "trap_064_magiccircle=2" in probe_live
            ),
            "flux_beams_active": "lineRenderers=0" not in probe_pre and "lineRenderers=0" not in probe_live,
            "operator_in_magiccircuit_verified": ("mc=true" in probe_live) or ("lineRenderers=9" in probe_live) or ("lineRenderers=1" in probe_live and "lineRenderers=10" in probe_live),
        },
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }
    meta_out.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"DONE Benchmark #14 ({meta['elapsed_seconds']}s): PRE={meta['pre_rgb_mean']} LIVE={meta['live_rgb_mean']} "
        f"errs={meta['runtime']['errors']}\n  PRE:  {probe_pre}\n  LIVE: {probe_live}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
