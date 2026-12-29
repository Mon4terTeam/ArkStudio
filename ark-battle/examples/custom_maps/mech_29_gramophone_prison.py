#!/usr/bin/env python3
"""Benchmark #29: Dual-Mechanic Mix — act11d0 L-44 Gramophone Capture x act15d0 Prison Device & act9d0 EMP/Flow.

Zero-donor 12x8 moonlit Wolumonde courtyard authored purely via structured `CustomLevelBuilder` +
`CustomMapBuilder.from_theme_pack("act11d0", mode="standalone")`
(ZERO `from_ascii`, ZERO synthetic assets, `preserve_backdrop=False`):

  - **North/West Wing (`act11d0` — 沃伦姆德 L-44 留声机夺权与源石祭坛)**:
    3× official `trap_014_tower` L-44 Gramophones on raised pedestals (operators deployed adjacent
    visibly charge their green/blue capture SP bars and claim ownership to fire Arts bolts!) +
    `trap_011_ore` Originium Altar + official Wolumonde enemies (`enemy_1086_ltsodr`,
    `enemy_1088_ltsmer`, `enemy_1090_mdsnpr`, `enemy_1091_mdhmmr`)!
  - **South/East Wing (`act15d0` 禁锢装置 × `act9d0` 震撼装置与源石流)**:
    2× official `trap_025_prison` Mansfield Break Imprisonment Devices (glowing red/white pylons with
    `◇5` cost badge) + `trap_002_emp` EMP Stun Device + `trap_013_blower` Originium Flow Generator +
    official Mansfield Break prisoners (`enemy_1116_liprr`, `enemy_1117_liiprr`, `enemy_1118_lidbox`)!

Outputs (under `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/`):
  - `mech_29_gramophone_prison_pre.png`  (Gramophones, Originium Altar, Prison Devices, EMP & Blower)
  - `mech_29_gramophone_prison_live.png` (captured Gramophones firing + Prison/EMP/Blower live combat!)
  - `mech_29_meta.json`                  (30Hz telemetry: Gramophone capture, Prison/EMP/Blower traps)
  - Portable bundle: `ark-battle/exports/custom_map_bundles/mech_29_gramophone_prison/`

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_29_gramophone_prison.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_29_gramophone_prison.py --slot sw_b2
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
BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_29_gramophone_prison").resolve()

OPERATORS: list[dict[str, Any]] = [
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 0},
]


def build_gramophone_prison_level() -> CustomLevelBuilder:
    """Author a 12x8 twilight Wolumonde courtyard mixing Gramophones, Originium Altar, Prison, EMP & Blower."""
    lvl = CustomLevelBuilder(
        12,
        8,
        default_tile="tile_road",
        level_id="Custom/mech_29_gramophone_prison",
        initial_cost=85,
        max_cost=99,
        life_points=20,
        character_limit=9,
        random_seed=291115,
    )

    # Outer moonlit Wolumonde courtyard walls & portals
    lvl.fill_rect(7, 1, 7, 10, "tile_wall")
    lvl.fill_rect(0, 1, 0, 10, "tile_wall")
    for r in range(8):
        lvl.set_tile(r, 0, "tile_forbidden")
        lvl.set_tile(r, 11, "tile_forbidden")

    # Sniper balconies flanking the Gramophone courtyard
    lvl.set_tile(6, 4, "tile_wall")
    lvl.set_tile(6, 5, "tile_wall")
    lvl.set_tile(1, 3, "tile_wall")
    lvl.set_tile(1, 4, "tile_wall")

    # Raised `tile_forbidden(h=1, b=0)` pedestals (exact vanilla placement from `act11d0_06/08` & `act15d0_05/07`!)
    for pr, pc in ((5, 3), (5, 5), (3, 3), (6, 7), (2, 6), (2, 8), (1, 5)):
        lvl.set_tile(pr, pc, "tile_forbidden", height_type=1, buildable_type=0)

    # --- NORTH/WEST WING (`act11d0` L-44 Gramophones & Originium Altar) ---
    lvl.add_trap("trap_014_tower", 5, 3, direction="UP", hidden=False, skill_index=0, alias="trap_014_tower#1")
    lvl.add_trap("trap_014_tower", 5, 5, direction="UP", hidden=False, skill_index=0, alias="trap_014_tower#2")
    lvl.add_trap("trap_014_tower", 3, 3, direction="UP", hidden=False, skill_index=0, alias="trap_014_tower#3")
    lvl.add_trap("trap_011_ore", 6, 7, direction="DOWN", hidden=False, skill_index=0, alias="trap_011_ore#1")

    # --- SOUTH/EAST WING (`act15d0` Prison Devices + `act9d0` EMP & Originium Flow Blower) ---
    lvl.add_trap("trap_025_prison", 2, 6, direction="DOWN", hidden=False, skill_index=0, alias="trap_025_prison#1")
    lvl.add_trap("trap_025_prison", 2, 8, direction="DOWN", hidden=False, skill_index=0, alias="trap_025_prison#2")
    lvl.add_trap("trap_002_emp", 3, 7, direction="UP", hidden=False, skill_index=0, alias="trap_002_emp#1")
    lvl.add_trap("trap_013_blower", 1, 5, direction="UP", hidden=False, skill_index=0, alias="trap_013_blower#1")

    # Portals: West sanctuary exits & East breach gates
    lvl.set_tile(4, 0, "tile_end")
    lvl.set_tile(2, 0, "tile_end")
    lvl.set_tile(5, 11, "tile_start")
    lvl.set_tile(2, 11, "tile_start")

    # Routes marching past Gramophones (North) & Prison/EMP/Blower devices (South)
    r_wolu_a = lvl.add_route((5, 11), (4, 0), checkpoints=[(5, 9), (5, 7), (4, 6), (4, 4), (4, 2), (4, 1)])
    r_wolu_b = lvl.add_route((5, 11), (4, 0), checkpoints=[(4, 9), (4, 7), (4, 5), (4, 3), (4, 1)])
    r_pris_a = lvl.add_route((2, 11), (2, 0), checkpoints=[(3, 9), (3, 7), (3, 5), (2, 4), (2, 2), (2, 1)])
    r_pris_b = lvl.add_route((2, 11), (2, 0), checkpoints=[(1, 9), (1, 7), (2, 5), (2, 3), (2, 1)])

    # Official `act11d0` Wolumonde & `act15d0` Mansfield Break enemies!
    lvl.add_spawn("enemy_1086_ltsodr", count=4, pre_delay=0.4, interval=2.2, route_index=r_wolu_a)
    lvl.add_spawn("enemy_1091_mdhmmr", count=3, pre_delay=1.2, interval=3.2, route_index=r_wolu_b)
    lvl.add_spawn("enemy_1116_liprr", count=4, pre_delay=0.5, interval=2.2, route_index=r_pris_a)
    lvl.add_spawn("enemy_1118_lidbox", count=3, pre_delay=1.4, interval=3.0, route_index=r_pris_b)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"Benchmark #29 level validation failed: {warns}")
    return lvl


def build_gramophone_prison_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build twilight Wolumonde blue-lit stone courtyard (`tw_ex8_vanilla.png` parity)."""
    w, h = level.size
    b = (
        CustomMapBuilder.from_theme_pack("act11d0", mode="standalone", map_size=(w, h))
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.10, 0.14, 0.22])  # Moonlit Wolumonde deep indigo night (`tw_ex8` parity)
        .set_albedo_gain(1.16)
    )
    b.enable_functional_tile_fallbacks(level, style_mode="auto")

    # Crisp twilight Wolumonde blue-moon lighting (`act11d0` preset tuned for vivid device contrast)
    b.apply_shadow_profile("night_lantern")
    b.set_sun(
        euler_deg=[22.0, -28.0, 36.0],
        color=[0.74, 0.88, 1.0],
        intensity=1.12,
        cast_shadows=True,
        shadow_strength=0.36,
    )
    b.set_ambient(
        sky=[0.74, 0.90, 1.24],
        equator=[0.60, 0.74, 1.02],
        ground=[0.42, 0.52, 0.74],
    )
    b.set_exposure(1.26)
    b.set_lighting_scales(tonemap_knee=1.30, spec_scale=0.34)

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Benchmark #29 map validation warnings: {warns}")
    return b


LUA_GRAMOPHONE_PRISON_PROBE = """
local traps = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Trap))
local t_counts = {}
for i = 0, traps.Length - 1 do
    local ok, tid = pcall(function() return traps[i].data.id end)
    if ok and tid then t_counts[tid] = (t_counts[tid] or 0) + 1 end
end
local tc_parts = {}
for k, v in pairs(t_counts) do table.insert(tc_parts, string.format("%s=%d", k, v)) end
table.sort(tc_parts)

local chars = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Character))
local c_info = {}
for i = 0, chars.Length - 1 do
    local ch = chars[i]
    local ok, cid = pcall(function() return ch.data.id end)
    if ok and cid and string.sub(cid, 1, 5) == "char_" then
        local gp = ch.gridPosition
        table.insert(c_info, string.format("%s@(%d,%d)", cid, gp.row, gp.col))
    end
end

local enemies = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
return string.format("traps=[%s] chars=%d[%s] enemies=%d",
    table.concat(tc_parts, ","), #c_info, table.concat(c_info, "; "), enemies.Length)
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark #29: Dual-Mechanic act11d0 Gramophones x act15d0 Prison & act9d0 EMP/Flow"
    )
    parser.add_argument("--slot", default="sw_b2", help="Warm-player slot (default: sw_b2)")
    parser.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    parser.add_argument("--dry-run", action="store_true", help="Validate & export bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after run")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_gramophone_prison_level()
    builder = build_gramophone_prison_map(level)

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
    pre_png = V2_IMG_DIR / "mech_29_gramophone_prison_pre.png"
    live_png = V2_IMG_DIR / "mech_29_gramophone_prison_live.png"
    meta_out = V2_IMG_DIR / "mech_29_meta.json"
    slot_tmp = TMP_QA_ROOT / args.slot
    slot_tmp.mkdir(parents=True, exist_ok=True)
    pre_rebuild = slot_tmp / "mech29_pre_rebuild.png"

    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_29_gramophone_prison",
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

            # 1. Pre-combat capture: 3 L-44 Gramophones, Originium Altar, 2 Prison Devices, EMP & Blower
            _settle_and_snap(sess, pre_png, pre_rebuild, frames=16)
            probe_pre = str(sess.lua_eval(LUA_GRAMOPHONE_PRISON_PROBE))

            # 2. Deploy operators directly adjacent to all 3 L-44 Gramophones so they charge & flip blue!
            sess.deploy("char_136_hsguma", 4, 3, direction="right", commit=True)
            sess.deploy("char_151_myrtle", 4, 5, direction="right", commit=True)
            sess.deploy("char_180_amgoat", 6, 4, direction="down", commit=True)

            # 3. Step live 30Hz combat (~11s = 330 frames) so Gramophones charge/capture & fire Arts bolts,
            #    Originium Altar pulses, Blower sends Originium streams & prisoners clash by Prison/EMP devices!
            step_res = sess.step(frames=330, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(live_png)
            probe_live = str(sess.lua_eval(LUA_GRAMOPHONE_PRISON_PROBE))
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
        "benchmark_id": "mech_29_gramophone_prison",
        "title": "Benchmark #29 — Dual-Mechanic act11d0 L-44 Gramophones x act15d0 Prison & act9d0 EMP/Flow (30Hz Live)",
        "tier": 0,
        "theme_visuals": "act11d0",
        "theme_mechanics": ["act11d0", "act15d0", "act9d0"],
        "grid_size": list(level.size),
        "functional_elements": {
            "traps": [
                "trap_014_tower", "trap_011_ore", "trap_025_prison",
                "trap_002_emp", "trap_013_blower",
            ],
            "enemies": [
                "enemy_1086_ltsodr", "enemy_1091_mdhmmr",
                "enemy_1116_liprr", "enemy_1118_lidbox",
            ],
        },
        "pre_image": "images/mech_29_gramophone_prison_pre.png",
        "live_image": "images/mech_29_gramophone_prison_live.png",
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
        "dual_gramophone_prison_30hz_telemetry": {
            "frame_live": st_live.get("frame"),
            "probe_pre": probe_pre,
            "probe_live": probe_live,
            "all_devices_present": (
                "trap_014_tower=3" in probe_live
                and "trap_011_ore=1" in probe_live
                and "trap_025_prison=2" in probe_live
                and "trap_002_emp=1" in probe_live
                and "trap_013_blower=1" in probe_live
            ),
        },
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }
    meta_out.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"DONE Benchmark #29 ({meta['elapsed_seconds']}s): PRE={meta['pre_rgb_mean']} LIVE={meta['live_rgb_mean']} "
        f"errs={meta['runtime']['errors']}\n  PRE:  {probe_pre}\n  LIVE: {probe_live}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
