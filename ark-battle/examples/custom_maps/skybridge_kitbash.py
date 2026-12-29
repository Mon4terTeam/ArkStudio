#!/usr/bin/env python3
"""Workstream 4A: Original Cross-Theme Skybridge Kitbash & Live Day-vs-Night Re-Lighting Demo.

Authors a brand-new, zero-donor 12x8 floating twin-lane skybridge custom map from scratch
using the Phase A Creator SDK (`CustomLevelBuilder` + `CustomMapBuilder` v2+):

  - **Primary Theme (`act16side`, Laterano)**: Sculpted marble sniper bastions, balustrades
    (`edge_trims`), stained-glass inlays, decorative courtyard flora, and distant cathedral
    spires (`backdrop_ring`).
  - **Secondary Theme (`act14side`, Kjerag)**: Translucent glacial ice skybridge spans
    (`s_playground_icegird_*`) + deep chasm bridge piers (`under_supports`).
  - **Secondary Theme (`act15side_04`, Yan)**: Standing courtyard lanterns (`s_outworld_deng_*`)
    anchoring all four bridgeheads.

Produces two showcase renders from the EXACT same geometry & assets:
  1. ``orig_skybridge_day.png``: Crisp Laterano alpine daylight (`act16side` preset + subtle
     warm lantern accent lamps + cerulean sky chasm), rendered directly from the exported
     portable bundle under ``ark-battle/exports/custom_map_bundles/skybridge_kitbash/``.
  2. ``orig_skybridge_night.png``: Same exact geometry re-lit in ~5 lines via
     ``apply_mood_preset("neon_night")`` + ``apply_shadow_profile("night_lantern")`` +
     warm amber bridgehead lantern lamps + electric-cyan overhead glacial bridge panels!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/skybridge_kitbash.py --slot sw_orig1
"""
from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
ARK_BATTLE_ROOT = REPO_ROOT / "ark-battle"
sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))
sys.path.insert(0, str(ARK_BATTLE_ROOT / "tools"))

from arkbattle.session import stop_warm_players  # noqa: E402
from custom_map_kit.builder import CustomMapBuilder  # noqa: E402
from custom_map_kit.level_builder import CustomLevelBuilder  # noqa: E402

V2_IMG_DIR = (
    ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview/custom_map_v2/images"
).resolve()
BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/skybridge_kitbash").resolve()
RENDER_CLI = (ARK_BATTLE_ROOT / "tools/custom_map_kit/render_custom_map.py").resolve()

# Bridgehead pedestals holding standing Yan lanterns (rows 3..4, cols 2 & 9)
LANTERN_PEDESTALS: list[tuple[int, int]] = [(4, 2), (3, 2), (4, 9), (3, 9)]
# Outer bastion pedestals holding Laterano architectural accents (rows 0 & 7, cols 2 & 9)
BASTION_CORNERS: list[tuple[int, int]] = [(7, 2), (7, 9), (0, 2), (0, 9)]


def build_skybridge_level() -> CustomLevelBuilder:
    """Author the 12x8 twin-lane floating skybridge using structured CustomLevelBuilder calls."""
    lvl = CustomLevelBuilder(
        12,
        8,
        default_tile="tile_empty",
        level_id="Custom/orig_skybridge_kitbash",
        initial_cost=24,
        life_points=10,
        character_limit=8,
    )

    # Twin east-west skybridge lanes (North row=5, South row=2) + central marble cross-bridge
    lvl.fill_rect(5, 1, 5, 10, "tile_road")
    lvl.fill_rect(2, 1, 2, 10, "tile_road")
    lvl.fill_rect(3, 5, 4, 6, "tile_road")

    # East enemy spawns & West blue protection gates
    for lane_row in (5, 2):
        lvl.set_tile(lane_row, 11, "tile_start")
        lvl.set_tile(lane_row, 0, "tile_end")

    # Elevated Laterano marble sniper bastions flanking the skybridges
    for r0, c0, r1, c1 in (
        (6, 1, 6, 3), (7, 3, 7, 4),  # NW bastion
        (6, 8, 6, 10), (7, 7, 7, 8),  # NE bastion
        (1, 1, 1, 3), (0, 3, 0, 4),  # SW bastion
        (1, 8, 1, 10), (0, 7, 0, 8),  # SE bastion
        (3, 1, 4, 1), (3, 10, 4, 10),  # West & East mid terraces
    ):
        lvl.fill_rect(r0, c0, r1, c1, "tile_wall")

    # Non-deployable solid marble pedestals for Yan lanterns & corner monuments
    for r, c in (*LANTERN_PEDESTALS, *BASTION_CORNERS):
        lvl.set_tile(r, c, "tile_forbidden")

    # Route 0: North glacial skybridge straight across
    r_north = lvl.add_route((5, 11), (5, 0))
    # Route 1: South glacial skybridge straight across
    r_south = lvl.add_route((2, 11), (2, 0))
    # Route 2: Cross-bridge flanking route (North spawn -> center marble plaza -> South gate)
    r_cross = lvl.add_route((5, 11), (2, 0), checkpoints=[(5, 6), (2, 6)])

    lvl.add_spawn("enemy_1007_slime", count=4, pre_delay=1.5, interval=2.8, route_index=r_north)
    lvl.add_spawn("enemy_1007_slime", count=4, pre_delay=2.2, interval=2.8, route_index=r_south)
    lvl.add_spawn("enemy_1007_slime", count=2, pre_delay=4.5, interval=3.5, route_index=r_cross)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"CustomLevelBuilder validation failed: {warns}")
    return lvl


def build_skybridge_day_builder() -> CustomMapBuilder:
    """Build Original Map #1 (`orig_skybridge_day`): 3-theme kitbash under crisp Laterano daylight."""
    b = (
        CustomMapBuilder.from_theme_pack("act16side", mode="standalone", map_size=(12, 8))
        .mount_theme_pack("act14side")
        .mount_theme_pack("act15side_04")
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.42, 0.58, 0.76])  # Crisp high-altitude cerulean sky chasm
        .set_albedo_gain(1.06)
    )

    # 1. Sculpted Laterano marble threshold tiles for portals & solid pedestals
    b.fill_tile_key("tile_start", brush_ids=["s_playground_lowg_ee0fde4501"], theme="act16side")
    b.fill_tile_key("tile_end", brush_ids=["s_playground_lowg_aa4cb04b69"], theme="act16side")
    b.fill_tile_key("tile_forbidden", brush_ids=["s_playground_highg_2acc62374b"], theme="act16side")

    # 2. Twin Kjerag glacial ice skybridge lanes spanning the void chasms (cols 3..8, rows 5 & 2)
    ice_brushes = [
        "s_playground_icegird_0ba1fccb04",
        "s_playground_icegird_f7bf7eddd4",
        "s_playground_icegird_88d08e8152",
        "s_playground_icegird_d4638ec528",
    ]
    for lane_row in (5, 2):
        for col in range(3, 9):
            bid = ice_brushes[(lane_row + col) % len(ice_brushes)]
            b.brush_cell(lane_row, col, brush_id=bid, theme="act14side")

    # 3. Laterano stained-glass ceremonial inlays at bridgehead approaches & center cross-bridge
    for r, c in ((5, 1), (2, 1), (5, 10), (2, 10), (4, 5), (3, 6)):
        b.brush_cell(r, c, brush_id="s_playground_lowglass_17aec90c82", theme="act16side")

    # 4. Deep Kjerag bridge piers descending into the chasm beneath the skybridge (`under_supports`)
    kjerag_defaults = json.loads(
        (ARK_BATTLE_ROOT / "state/theme_packs/act14side/defaults.json").read_text(encoding="utf-8")
    )
    kjerag_dir = (ARK_BATTLE_ROOT / "state/theme_packs/act14side").resolve()
    for sup in kjerag_defaults.get("under_supports") or []:
        sup_copy = copy.deepcopy(sup)
        sup_copy["mesh_path"] = str((kjerag_dir / sup_copy["mesh_path"]).resolve())
        mat = sup_copy.get("material") or {}
        for k in ("texture_path", "normal_path", "metallic_path", "emission_path"):
            if mat.get(k):
                mat[k] = str((kjerag_dir / mat[k]).resolve())
        sup_copy["stride_x"] = 2
        sup_copy["stride_y"] = 2
        sup_copy["z_offset"] = 0.28
        sup_copy["only_highland"] = True
        b.add_under_support(sup_copy)

    # 5. Distant Laterano cathedral skyline framed below the floating bridge (`backdrop_ring`)
    b.clear_backdrop_ring()
    lat_defaults = json.loads(
        (ARK_BATTLE_ROOT / "state/theme_packs/act16side/defaults.json").read_text(encoding="utf-8")
    )
    for ring in lat_defaults.get("backdrop_ring") or []:
        ring_copy = copy.deepcopy(ring)
        ring_copy["sides"] = ["N", "E", "W"]
        ring_copy["distance"] = 4.6
        ring_copy["spacing"] = 5.6
        ring_copy["z_level"] = 4.2
        ring_copy["z_jitter"] = 0.40
        ring_copy["cast_shadows"] = False
        b.add_backdrop_ring(ring_copy)

    # 6. Cross-theme props:
    #    - 4 Yan standing stone lanterns (`act15side_04`) anchoring the inner bridgehead pedestals
    #    - 4 Laterano courtyard trees & decorative monoliths (`act16side`) on outer bastion corners
    lantern_ids = [
        "s_outworld_deng_2250f49697",
        "s_outworld_deng_6f6982fa0d",
        "s_outworld_deng_2250f49697",
        "s_outworld_deng_6f6982fa0d",
    ]
    for (r, c), pid in zip(LANTERN_PEDESTALS, lantern_ids):
        b.place_prop(
            pid,
            r,
            c,
            theme="act15side_04",
            scale=(0.82, 0.82, 0.92),
            cast_shadows=True,
            name=f"yan_lantern_{r}_{c}",
        )

    for (r, c), pid, scl in (
        ((7, 2), "s_outworld_tree_0a431de902", (0.58, 0.58, 0.72)),
        ((7, 9), "s_outworld_tree_51919cb286", (0.56, 0.56, 0.70)),
        ((0, 2), "s_outworld_items_6712ca63a4", (0.85, 0.85, 0.95)),
        ((0, 9), "s_outworld_items_6712ca63a4", (0.85, 0.85, 0.95)),
    ):
        b.place_prop(
            pid,
            r,
            c,
            theme="act16side",
            scale=scl,
            cast_shadows=True,
            name=f"bastion_accent_{r}_{c}",
        )

    # 7. Crisp Laterano daylight preset (`act16side` already loaded) + gentle daylight shadow profile
    #    and subtle warm lantern glow + sky-bridge ice bounce accents
    b.apply_shadow_profile("outdoor_crisp")
    b.set_sun(
        euler_deg=[36.0, -36.0, -22.0],
        color=[1.0, 0.97, 0.92],
        intensity=1.28,
        cast_shadows=True,
        shadow_strength=0.62,
    )
    b.set_exposure(1.16)
    b.set_lighting_scales(tonemap_knee=1.36, spec_scale=0.40)
    for r, c in LANTERN_PEDESTALS:
        b.add_lamp_at_tile(
            r,
            c,
            color=[1.0, 0.78, 0.42],
            intensity=1.2,
            range_=4.2,
            height=1.45,
            kind="point",
            name=f"day_lantern_accent_{r}_{c}",
        )

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Day builder validation warnings: {warns}")
    return b


def apply_night_relighting(day_builder: CustomMapBuilder) -> CustomMapBuilder:
    """Re-light the exact same skybridge geometry into neon midnight in ~5 fluent SDK calls!"""
    night = copy.deepcopy(day_builder)
    (
        night.apply_mood_preset("neon_night")
        .apply_shadow_profile("night_lantern")
        .set_backdrop_color([0.04, 0.06, 0.13])
        .set_ambient(
            sky=[0.24, 0.30, 0.48],
            equator=[0.18, 0.22, 0.36],
            ground=[0.10, 0.12, 0.20],
        )
        .set_sun(
            euler_deg=[30.0, 32.0, 148.0],
            color=[0.52, 0.68, 1.0],
            intensity=0.42,
            cast_shadows=True,
            shadow_strength=0.36,
        )
        .set_exposure(1.26)
        .set_lighting_scales(area_scale=0.88, point_scale=1.35, spec_scale=0.44, tonemap_knee=1.32)
        .clear_lights()
    )

    # Warm amber-gold Yan lantern pools at all 4 bridgehead pedestals
    for r, c in LANTERN_PEDESTALS:
        night.add_lamp_at_tile(
            r,
            c,
            color=[1.0, 0.68, 0.28],
            intensity=4.6,
            range_=5.8,
            height=1.55,
            kind="point",
            name=f"night_lantern_gold_{r}_{c}",
        )

    # Electric-cyan overhead area light panels illuminating the twin Kjerag glacial ice bridges
    night.add_overhead_panel(
        5, 3, 5, 8,
        color=[0.18, 0.86, 1.0],
        intensity=3.6,
        range_=7.5,
        height=1.75,
        pad=0.1,
        name="night_north_ice_bridge_panel",
    )
    night.add_overhead_panel(
        2, 3, 2, 8,
        color=[0.18, 0.86, 1.0],
        intensity=3.6,
        range_=7.5,
        height=1.75,
        pad=0.1,
        name="night_south_ice_bridge_panel",
    )
    # Soft violet-white spotlight down onto the central stained-glass marble cross-bridge
    night.add_lamp_at_tile(
        3.5,
        5.5,
        color=[0.88, 0.78, 1.0],
        intensity=6.5,
        range_=8.0,
        height=3.2,
        kind="spot",
        target_tile=(3.5, 5.5),
        spot_angle=56.0,
        name="night_center_sanctuary_spot",
    )
    # Subtle warm bastion uplights on all 4 outer corner accents (north trees + south obelisks)
    for r, c in BASTION_CORNERS:
        night.add_lamp_at_tile(
            r,
            c,
            color=[1.0, 0.78, 0.45] if r == 0 else [0.76, 0.92, 1.0],
            intensity=2.6,
            range_=4.8,
            height=1.55,
            kind="point",
            name=f"night_bastion_accent_{r}_{c}",
        )

    warns = night.validate(check_files=True)
    if warns:
        raise AssertionError(f"Night builder validation warnings: {warns}")
    return night


def _run_render_cli(
    *,
    config_path: Path,
    level_path: Path,
    out_path: Path,
    meta_path: Path,
    slot: str,
    keep_warm: bool,
) -> dict[str, Any]:
    cmd = [
        sys.executable,
        str(RENDER_CLI),
        "--config",
        str(config_path),
        "--level",
        str(level_path),
        "--out",
        str(out_path),
        "--meta-out",
        str(meta_path),
        "--slot",
        slot,
        "--step-frames",
        "14",
    ]
    if keep_warm:
        cmd.append("--keep-warm")
    proc = subprocess.run(cmd, check=True, text=True, capture_output=True)
    if proc.stdout.strip():
        print(proc.stdout.strip(), flush=True)
    if proc.stderr.strip():
        print(proc.stderr.strip(), file=sys.stderr, flush=True)
    return json.loads(meta_path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build, export, and render Original Cross-Theme Skybridge (Day + Night)"
    )
    parser.add_argument("--slot", default="sw_orig1", help="Warm-player worker slot (default: sw_orig1)")
    parser.add_argument("--export-only", action="store_true", help="Export bundle without rendering")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_skybridge_level()
    day_builder = build_skybridge_day_builder()

    # Export portable self-contained Day bundle (relative paths + copied cross-theme assets)
    if BUNDLE_DIR.exists():
        # Preserve clean export directory
        for child in BUNDLE_DIR.iterdir():
            if child.is_file():
                child.unlink()
    bundle_path = day_builder.export_bundle(BUNDLE_DIR, custom_level=level)

    # Re-load exported standalone bundle & verify 0 warnings with check_files=True!
    exported_day = CustomMapBuilder.from_config_file(bundle_path / "map_config.json")
    exported_day.set_map_size(12, 8)
    day_bundle_warns = exported_day.validate(check_files=True)
    if day_bundle_warns:
        raise AssertionError(f"Exported standalone bundle has warnings: {day_bundle_warns}")

    # Derive Night config DIRECTLY from the exported bundle so both Day & Night share 100%
    # identical self-contained geometry & relative assets!
    exported_night = apply_night_relighting(exported_day)
    night_cfg_path = bundle_path / "map_config_night.json"
    exported_night.save(night_cfg_path)
    night_bundle_warns = CustomMapBuilder.from_config_file(night_cfg_path).validate(check_files=True)
    if night_bundle_warns:
        raise AssertionError(f"Exported night config has warnings: {night_bundle_warns}")

    bundle_manifest = json.loads((bundle_path / "bundle_manifest.json").read_text(encoding="utf-8"))
    print(
        f"Exported portable bundle -> {bundle_path} "
        f"(assets={bundle_manifest['total_assets']}, themes={bundle_manifest['mounted_themes']}, "
        f"day_warns=0, night_warns=0)",
        flush=True,
    )

    if args.export_only:
        return 0

    V2_IMG_DIR.mkdir(parents=True, exist_ok=True)
    day_png = V2_IMG_DIR / "orig_skybridge_day.png"
    night_png = V2_IMG_DIR / "orig_skybridge_night.png"
    day_meta_tmp = bundle_path / "render_meta_day.json"
    night_meta_tmp = bundle_path / "render_meta_night.json"
    combined_meta_path = V2_IMG_DIR / "orig_skybridge_meta.json"

    try:
        day_rep = _run_render_cli(
            config_path=bundle_path / "map_config.json",
            level_path=bundle_path / "custom_level.json",
            out_path=day_png,
            meta_path=day_meta_tmp,
            slot=args.slot,
            keep_warm=True,
        )
        night_rep = _run_render_cli(
            config_path=night_cfg_path,
            level_path=bundle_path / "custom_level.json",
            out_path=night_png,
            meta_path=night_meta_tmp,
            slot=args.slot,
            keep_warm=False,
        )
    finally:
        stop_warm_players(key=args.slot)
        for p in (day_meta_tmp, night_meta_tmp):
            if p.exists():
                p.unlink()

    combined = {
        "showcase_id": "orig_skybridge_kitbash",
        "title": "Floating Twin-Lane Skybridge (Cross-Theme Kitbash + Live Day/Night Re-Lighting)",
        "grid_size": [12, 8],
        "themes_kitbashed": ["act16side", "act14side", "act15side_04"],
        "bundle_dir": str(bundle_path),
        "bundle_manifest": bundle_manifest,
        "day": {
            "image": "images/orig_skybridge_day.png",
            "rgb_mean": day_rep["rgb_mean"],
            "runtime": day_rep["runtime"],
            "validation_warnings": day_rep["validation_warnings"],
            "elapsed_seconds": day_rep["elapsed_seconds"],
        },
        "night": {
            "image": "images/orig_skybridge_night.png",
            "rgb_mean": night_rep["rgb_mean"],
            "runtime": night_rep["runtime"],
            "validation_warnings": night_rep["validation_warnings"],
            "elapsed_seconds": night_rep["elapsed_seconds"],
        },
        "total_elapsed_seconds": round(time.monotonic() - t0, 2),
    }
    combined_meta_path.write_text(
        json.dumps(combined, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(
        f"DONE ({combined['total_elapsed_seconds']}s): "
        f"DAY RGB={day_rep['rgb_mean']} errs={day_rep['runtime']['errors']} | "
        f"NIGHT RGB={night_rep['rgb_mean']} errs={night_rep['runtime']['errors']} -> {combined_meta_path}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
