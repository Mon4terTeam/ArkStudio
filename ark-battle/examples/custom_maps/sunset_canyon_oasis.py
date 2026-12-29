#!/usr/bin/env python3
"""Hero Map #6: Volcanic Sunset Canyon Oasis (Zero-Donor Cross-Theme Kitbash).

Authors a brand-new, zero-donor 13x8 S-curve desert canyon oasis from scratch using
structured Creator SDK calls (`CustomLevelBuilder` — zero `from_ascii` — and
`CustomMapBuilder` v2+):

  - Primary Theme (`act35side`, AS-8 Sargon Palace): Carved sandstone pavers & cliffs
    with PBR normal/metallic relief (`TX_Sargon_N_N`, `TX_Sargon_M_M`), desert cat & hawk
    guardian statues, cutout desert oasis flora, and authentic official Arknights oasis
    water (`act35side:MT_Sargon_Pool`, `Torappu/Scene/StylizedWater`, caustics + skybox).
  - Mounted Theme (`act27side`, SL-8 Volcanic Resort): Sun-warmed oasis promenade decks,
    tall resort palms, sunset signage beacons, and poolside accents lining the turquoise
    sunken basins.
  - Mounted Theme (`act18d0_07`, WD-8 Desert Ruins): Weathered sandstone ruin highground
    terraces and tall canyon monolith towers casting dramatic raking sunset shadows.

Presentation stress-test targets:
  - Low-angle raking `golden_sunset` directional shadows across sculpted sandstone ledges
  - Sandstone PBR normal/specular relief + warm amber / cool twilight shadow contrast
  - Twin turquoise sunken oasis water basins (`MT_Sargon_Pool`) contrasting warm sandstone

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/sunset_canyon_oasis.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/sunset_canyon_oasis.py --slot sw_orig1
"""
from __future__ import annotations

import argparse
import copy
import json
import shutil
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
BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/sunset_canyon_oasis").resolve()
RENDER_CLI = (ARK_BATTLE_ROOT / "tools/custom_map_kit/render_custom_map.py").resolve()

OASIS_BASIN_SPEC: dict[str, Any] = {
    "tint": [0.16, 0.28, 0.30],
    "blend_mode": "opaque",
    "glossiness": 0.14,
    "metallic": 0.0,
}


def build_sunset_oasis_level() -> CustomLevelBuilder:
    """Author the 13x8 S-curve desert canyon oasis via structured CustomLevelBuilder calls."""
    lvl = CustomLevelBuilder(
        13,
        8,
        default_tile="tile_forbidden",
        level_id="Custom/orig_sunset_canyon_oasis",
        initial_cost=26,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=352718,
    )

    # 1. Sweeping S-curve canyon roadway wrapping around two recessed oasis lagoons:
    #    - Upper East-North canyon pass (row 6, cols 6..11) -> descent at col 6 (rows 4..6)
    lvl.fill_rect(6, 6, 6, 11, "tile_road")
    lvl.fill_rect(4, 6, 5, 6, "tile_road")
    #    - Central oasis promenade running West between the two turquoise lagoons (row 4, cols 1..5)
    lvl.fill_rect(4, 1, 4, 5, "tile_floor")
    #    - West canyon switchback descending toward the sanctuary gate (cols 1..2, rows 1..3)
    lvl.fill_rect(1, 1, 3, 2, "tile_road")
    #    - Lower East-South canyon road skirting the South Oasis Lagoon (row 3, cols 9..11 -> col 9 -> row 1, cols 3..9)
    lvl.fill_rect(3, 9, 3, 11, "tile_road")
    lvl.fill_rect(1, 9, 2, 10, "tile_road")
    lvl.fill_rect(1, 3, 1, 8, "tile_road")

    # 2. Twin sunken oasis water basins nestled inside the bends of the S-curve:
    #    - North-West Oasis Lagoon (rows 5..6, cols 1..4)
    for r in (5, 6):
        for c in range(1, 5):
            lvl.set_functional_tile(r, c, "tile_deepwater")
    #    - South-East Oasis Lagoon (rows 2..3, cols 5..8)
    for r in (2, 3):
        for c in range(5, 9):
            lvl.set_functional_tile(r, c, "tile_deepwater")

    # 3. Sculpted sandstone sniper mesas & overlooking rim galleries (tile_wall)
    for r0, c0, r1, c1 in (
        (7, 5, 7, 10),  # North canyon rim overlook
        (5, 5, 6, 5),   # Oasis dividing stone spur
        (5, 7, 5, 10),  # Central sandstone mesa (north ridge)
        (4, 7, 4, 10),  # Central sandstone mesa (south ridge)
        (2, 3, 3, 4),   # West oasis overlook bastion
        (0, 4, 0, 9),   # South canyon rim sniper gallery
    ):
        lvl.fill_rect(r0, c0, r1, c1, "tile_wall")

    # 4. East canyon entry portals & West sanctuary protection gate
    lvl.set_tile(6, 12, "tile_start")
    lvl.set_tile(3, 12, "tile_start")
    lvl.set_tile(1, 0, "tile_end")

    # 5. Validated S-curve routes & wave spawns
    r_upper = lvl.add_route(
        (6, 12),
        (1, 0),
        checkpoints=[(6, 6), (4, 6), (4, 2), (1, 2)],
    )
    r_lower = lvl.add_route(
        (3, 12),
        (1, 0),
        checkpoints=[(3, 9), (1, 9), (1, 2)],
    )
    lvl.add_spawn("enemy_1007_slime", count=5, pre_delay=1.2, interval=2.5, route_index=r_upper)
    lvl.add_spawn("enemy_1007_slime", count=4, pre_delay=2.0, interval=2.8, route_index=r_lower)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"CustomLevelBuilder validation failed: {warns}")
    return lvl


def build_sunset_oasis_builder(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build Hero Map #6: Sargon sandstone + resort decks + desert ruins at golden sunset."""
    w, h = level.size  # (13, 8)
    b = (
        CustomMapBuilder.from_theme_pack("act35side", mode="standalone", map_size=(w, h))
        .mount_theme_pack("act27side")
        .mount_theme_pack("act18d0_07")
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.34, 0.22, 0.20])  # Warm desert dusk canyon horizon
        .set_albedo_gain(1.08)
    )

    # 1. Cross-theme surface kitbashing:
    #    - Central oasis promenade (row 4, cols 1..5) + South oasis skirt (row 1, cols 5..8)
    #      painted with `act27side` sun-warmed resort deck tiles
    resort_decks = [
        "s_playground_type_43283b6a07",
        "s_playground_type_7f31b93e05",
        "s_playground_type_6dda1776f4",
    ]
    for c in range(1, 6):
        b.brush_cell(4, c, brush_id=resort_decks[c % len(resort_decks)], theme="act27side")
    for c in range(5, 9):
        b.brush_cell(1, c, brush_id=resort_decks[(c + 1) % len(resort_decks)], theme="act27side")

    #    - Outer weathered canyon ruin cliffs (North-West & South-East mesas + rim overlooks)
    #      dressed with `act18d0_07` desert ruin highground stone blocks
    ruin_highlands = [
        "s_ground_tiles_wilds_3fbe88dc95",
        "s_ground_tiles_wilds_4e852b48a9",
        "s_ground_tiles_wilds_a81b53cb13",
    ]
    for r, c in (
        (7, 5), (7, 6), (7, 7), (7, 8), (7, 9), (7, 10),
        (5, 8), (5, 9), (4, 8), (4, 9),
        (0, 5), (0, 6), (0, 7), (0, 8),
    ):
        b.brush_cell(r, c, brush_id=ruin_highlands[(r + c) % len(ruin_highlands)], theme="act18d0_07")

    #    - Sargon carved ceremonial sandstone around portals & overlook terraces
    b.fill_tile_key("tile_start", brush_ids=["s_playground_low_06299dfeaf"], theme="act35side")
    b.fill_tile_key("tile_end", brush_ids=["s_playground_low_14d2217511"], theme="act35side")

    # 2. Authentic Official Arknights Oasis Water (`act35side:MT_Sargon_Pool`):
    #    Crisp cool turquoise oasis water with sparkling caustics contrasting golden sunset sandstone
    b._cfg["water_layers"] = []
    water_kwargs: dict[str, Any] = {
        "water": "act35side:MT_Sargon_Pool",
        "surface_z": 0.14,
        "basin_depth": 0.58,
        "shallow_color": [0.16, 0.54, 0.64, 0.55],
        "deep_color": [0.10, 0.30, 0.42, 0.86],
        "foam_color": [0.82, 0.78, 0.68, 0.62],
        "bump_scale": 0.68,
        "caustics": 0.85,
        "basin": OASIS_BASIN_SPEC,
    }
    b.add_water_region(5, 1, 6, 4, name="nw_sargon_oasis", **water_kwargs)
    b.add_water_region(2, 5, 3, 8, name="se_sargon_oasis", **water_kwargs)

    # 3. Cross-theme 3D props on solid canyon rims (`tile_forbidden`) — placed so raking sunset
    #    shadows stretch across the sandstone road, resort decks, and oasis edges:
    # --- NW Canyon Cliff overlooking NW Oasis Lagoon ---
    b.place_prop(
        "s_outworld_build_25c242ae72",
        7, 1, theme="act18d0_07", scale=(0.74, 0.74, 0.80), rotation_deg=(0.0, 0.0, 90.0), cast_shadows=True, name="nw_ruin_tower"
    )
    b.place_prop(
        "s_outworld_plant_d7f03d5d9a",
        7, 3, theme="act27side", scale=(0.82, 0.82, 0.88), cast_shadows=True, name="nw_oasis_palm_tall"
    )
    b.place_prop(
        "s_outworld_statuehawk_fabf9fa41e",
        7, 4, theme="act35side", scale=1.05, cast_shadows=True, name="nw_hawk_guardian"
    )
    b.place_prop(
        "s_outworld_plant_194ebe794d",
        6, 0, theme="act35side", scale=0.92, cast_shadows=True, name="nw_cutout_flora_a"
    )
    b.place_prop(
        "s_outworld_buildingsmalla_6492ab8045",
        7, 0, theme="act35side", scale=0.90, cast_shadows=True, name="nw_sandstone_tower"
    )

    # --- NE Canyon Rim & East Mesa Ruins ---
    b.place_prop(
        "s_outworld_build_25c242ae72",
        7, 11, theme="act18d0_07", scale=(0.76, 0.76, 0.82), cast_shadows=True, name="ne_desert_ruin_tower"
    )
    b.place_prop(
        "s_outworld_statuecat_d4d50c1d0d",
        7, 12, theme="act35side", scale=1.05, cast_shadows=True, name="ne_cat_guardian"
    )
    b.place_prop(
        "s_outworld_buildingf_08cf47cf7a",
        5, 11, theme="act35side", scale=0.92, cast_shadows=True, name="east_sandstone_spire"
    )
    b.place_prop(
        "s_outworld_plant_6f6cc2b6ee",
        5, 12, theme="act27side", scale=0.84, cast_shadows=True, name="east_mesa_palm"
    )
    b.place_prop(
        "s_outworld_plant_1d353de281",
        4, 11, theme="act35side", scale=0.95, cast_shadows=True, name="east_cutout_shrub"
    )
    b.place_prop(
        "s_outworld_build_c788146a81",
        4, 12, theme="act18d0_07", scale=0.88, cast_shadows=True, name="east_ruin_bastion"
    )

    # --- West Sanctuary Canyon Rim ---
    b.place_prop(
        "s_outworld_buildingsmalla_6492ab8045",
        3, 0, theme="act35side", scale=0.92, cast_shadows=True, name="west_sanctuary_kiosk"
    )
    b.place_prop(
        "s_outworld_plant_7355989fa4",
        2, 0, theme="act35side", scale=1.05, cast_shadows=True, name="west_gate_flora"
    )
    b.place_prop(
        "s_outworld_statuecat_d4d50c1d0d",
        5, 0, theme="act35side", scale=1.05, cast_shadows=True, name="west_cat_guardian"
    )

    # --- SW & SE Canyon Rims ---
    b.place_prop(
        "s_outworld_plant_a6a07f7513",
        0, 1, theme="act27side", scale=0.84, cast_shadows=True, name="sw_oasis_palm"
    )
    b.place_prop(
        "s_outworld_baijian_80d8ad5ccb",
        0, 2, theme="act27side", scale=0.95, cast_shadows=True, name="sw_resort_deck_prop"
    )
    b.place_prop(
        "s_outworld_plant_1d353de281",
        0, 3, theme="act35side", scale=0.92, cast_shadows=True, name="sw_cutout_flora"
    )
    b.place_prop(
        "s_outworld_buildingsmalla_6492ab8045",
        0, 10, theme="act35side", scale=0.90, cast_shadows=True, name="se_sargon_kiosk"
    )
    b.place_prop(
        "s_outworld_plant_ea8d961830",
        0, 11, theme="act27side", scale=(0.76, 0.76, 0.80), cast_shadows=True, name="se_oasis_palm_south"
    )
    b.place_prop(
        "s_outworld_plant_d7f03d5d9a",
        1, 11, theme="act27side", scale=0.78, cast_shadows=True, name="se_oasis_palm"
    )
    b.place_prop(
        "s_outworld_build_c788146a81",
        2, 12, theme="act18d0_07", scale=0.92, cast_shadows=True, name="se_ruin_buttress"
    )
    b.place_prop(
        "s_outworld_statuehawk_fabf9fa41e",
        0, 12, theme="act35side", scale=1.05, cast_shadows=True, name="se_hawk_guardian"
    )

    # 4. Distant Sargon canyon mesa skyline (`backdrop_ring`) along N/E/W — pushed back cleanly
    b.clear_backdrop_ring()
    sargon_defaults = json.loads(
        (ARK_BATTLE_ROOT / "state/theme_packs/act35side/defaults.json").read_text(encoding="utf-8")
    )
    for ring in sargon_defaults.get("backdrop_ring") or []:
        ring_copy = copy.deepcopy(ring)
        ring_copy["sides"] = ["N", "E", "W"]
        ring_copy["distance"] = 6.2
        ring_copy["spacing"] = 6.4
        ring_copy["z_level"] = 3.8
        ring_copy["z_jitter"] = 0.35
        ring_copy["cast_shadows"] = False
        b.add_backdrop_ring(ring_copy)

    # 5. Low-angle Golden Sunset lighting (`golden_sunset` + `outdoor_crisp` shadows):
    #    Strong warm amber raking sunlight paired with cool twilight-blue sky ambient &
    #    indigo shadow tint for dramatic warm/cool contrast across sandstone normal relief!
    (
        b.apply_mood_preset("golden_sunset")
        .apply_shadow_profile("outdoor_crisp")
        .set_exposure(1.06)
        .set_ambient(
            sky=[0.46, 0.50, 0.70],      # Cool dusk sky fill in shadowed sandstone crevices
            equator=[0.54, 0.42, 0.40],  # Warm terracotta canyon bounce
            ground=[0.30, 0.22, 0.24],
        )
        .set_sun(
            euler_deg=[24.0, -56.0, 0.0],  # Low-angle raking golden-hour sun (sun_fwd.z ~ 0.51)
            color=[1.0, 0.70, 0.36],
            intensity=1.62,
            cast_shadows=True,
            shadow_strength=0.64,
        )
        .set_shadows(
            shadow_ambient=0.36,
            shadow_tint=[0.54, 0.62, 0.88],  # Crisp cool dusk shadows contrasting warm sunlight
            contact_ao=0.40,
            macro_ao=0.26,
        )
        .set_lighting_scales(
            area_scale=0.68,
            point_scale=1.15,
            dir_scale=1.08,
            spec_scale=0.38,
            tonemap_knee=1.28,
        )
        .clear_lights()
    )

    # Warm amber sunset torches along canyon arches & oasis decks + subtle cool oasis rim bounce
    for r, c, label in (
        (6, 6, "upper_bend_torch"),
        (4, 2, "west_promenade_torch"),
        (3, 9, "east_bend_torch"),
        (1, 5, "south_deck_torch"),
        (0, 11, "se_beacon_lamp"),
    ):
        b.add_lamp_at_tile(
            r,
            c,
            color=[1.0, 0.66, 0.26],
            intensity=2.6,
            range_=5.2,
            height=1.65,
            kind="point",
            name=label,
        )

    # Subtle turquoise caustic shimmer upward bounce framing both sunken oasis lagoons
    b.add_overhead_panel(
        5, 1, 6, 4,
        color=[0.24, 0.84, 0.94],
        intensity=1.35,
        range_=5.5,
        height=1.8,
        name="nw_oasis_cool_bounce",
    )
    b.add_overhead_panel(
        2, 5, 3, 8,
        color=[0.24, 0.84, 0.94],
        intensity=1.35,
        range_=5.5,
        height=1.8,
        name="se_oasis_cool_bounce",
    )

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Sunset Canyon Oasis validation warnings: {warns}")
    return b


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
        description="Build, export, and render Hero Map #6: Volcanic Sunset Canyon Oasis"
    )
    parser.add_argument("--slot", default="sw_orig1", help="Warm-player worker slot (default: sw_orig1)")
    parser.add_argument("--dry-run", action="store_true", help="Validate & export bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after render")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_sunset_oasis_level()
    builder = build_sunset_oasis_builder(level)

    if BUNDLE_DIR.exists():
        shutil.rmtree(BUNDLE_DIR)
    bundle_path = builder.export_bundle(BUNDLE_DIR, custom_level=level)

    exported = CustomMapBuilder.from_config_file(bundle_path / "map_config.json")
    exported.set_map_size(*level.size)
    bundle_warns = exported.validate(check_files=True)
    if bundle_warns:
        raise AssertionError(f"Exported bundle has validation warnings: {bundle_warns}")

    bundle_manifest = json.loads((bundle_path / "bundle_manifest.json").read_text(encoding="utf-8"))
    print(
        f"Exported portable bundle -> {bundle_path} "
        f"(assets={bundle_manifest['total_assets']}, themes={bundle_manifest['mounted_themes']}, warns=0)",
        flush=True,
    )

    if args.dry_run:
        return 0

    V2_IMG_DIR.mkdir(parents=True, exist_ok=True)
    out_png = V2_IMG_DIR / "orig_sunset_oasis.png"
    tmp_meta = bundle_path / "render_meta_tmp.json"
    meta_out = V2_IMG_DIR / "orig_sunset_oasis_meta.json"
    tmp_qa = ARK_BATTLE_ROOT / "state/tmp_qa" / args.slot

    try:
        rep = _run_render_cli(
            config_path=bundle_path / "map_config.json",
            level_path=bundle_path / "custom_level.json",
            out_path=out_png,
            meta_path=tmp_meta,
            slot=args.slot,
            keep_warm=args.keep_warm,
        )
    finally:
        if not args.keep_warm:
            stop_warm_players(key=args.slot)
            if tmp_qa.exists():
                shutil.rmtree(tmp_qa, ignore_errors=True)
        if tmp_meta.exists():
            tmp_meta.unlink()

    meta = {
        "showcase_id": "orig_sunset_canyon_oasis",
        "title": "Volcanic Sunset Canyon Oasis (S-Curve Sandstone + Sargon Oasis Water)",
        "grid_size": list(level.size),
        "themes_kitbashed": ["act35side", "act27side", "act18d0_07"],
        "water_ref": "act35side:MT_Sargon_Pool",
        "water_family": "caustics_skybox",
        "mood": "golden_sunset",
        "shadow_profile": "outdoor_crisp",
        "bundle_dir": str(bundle_path),
        "bundle_manifest": bundle_manifest,
        "image": "images/orig_sunset_oasis.png",
        "rgb_mean": rep["rgb_mean"],
        "runtime": rep["runtime"],
        "validation_warnings": rep["validation_warnings"],
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }
    meta_out.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"DONE ({meta['elapsed_seconds']}s): RGB={rep['rgb_mean']} "
        f"errs={rep['runtime']['errors']} -> {meta_out}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
