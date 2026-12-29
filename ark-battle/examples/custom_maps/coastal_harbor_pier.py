#!/usr/bin/env python3
"""Hero Map #8: Coastal Harbor Pier & Terraced Lagoon (Zero-Donor Cross-Theme Kitbash).

Authors a brand-new, zero-donor 14x9 wide outdoor coastal harbor & terraced lagoon from
scratch using structured Creator SDK calls (`CustomLevelBuilder` — zero `from_ascii` — and
`CustomMapBuilder` v2+):

  - Primary Theme (`act12side`, DH-1 Dossoles Shore): Timber harbor pier planks, stone
    seawall terraces, tropical beach palms, coastal sea-rock outcrops, and a wide open
    expanse of authentic official ocean water (`act12side:MT_Dosshore_water_01`,
    `Torappu/Scene/StylizedWater`, caustics + skybox).
  - Mounted Theme (`act31side`, HS-8 Cropland): Lush cutout willow foliage canopies
    (`s_outworld_transparent_leaf_*`) casting crisp cutout foliage shadows onto sunlit
    sand and wooden harbor planks, plus stone harbor lanterns & waterfront pavilion.
  - Mounted Theme (`act3d0_07`, OF-8 Obsidian Festival Seashore): Sun-bleached beach sand
    promenade tiles, weathered boardwalk planks, and coastal resort structures.

Presentation stress-test targets:
  - Large open outdoor ocean water expanse (`14x5` lagoon + open bay) with `MT_Dosshore_water_01`
  - Crisp cutout foliage shadow casting onto bright sand and wooden pier planks
  - Bright midday `daylight_crisp` + `outdoor_crisp` shadows without highlight blowout

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/coastal_harbor_pier.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/coastal_harbor_pier.py --slot sw_orig1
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
BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/coastal_harbor_pier").resolve()
RENDER_CLI = (ARK_BATTLE_ROOT / "tools/custom_map_kit/render_custom_map.py").resolve()

OCEAN_BASIN_SPEC: dict[str, Any] = {
    "tint": [0.22, 0.52, 0.66],
    "blend_mode": "opaque",
    "glossiness": 0.16,
    "metallic": 0.0,
}


def build_coastal_harbor_level() -> CustomLevelBuilder:
    """Author the 14x9 wide coastal harbor pier & lagoon via structured CustomLevelBuilder calls."""
    lvl = CustomLevelBuilder(
        14,
        9,
        default_tile="tile_deepwater",
        level_id="Custom/orig_coastal_harbor_pier",
        initial_cost=28,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=123107,
    )

    # 1. North Coastal Bluff & Terraced Beach Promenade (rows 6..8)
    lvl.fill_rect(8, 0, 8, 13, "tile_forbidden")   # Northern tree-lined coastal bluff
    lvl.fill_rect(7, 0, 7, 13, "tile_wall")        # Elevated seawall sniper terrace
    #    Carve leafy garden pockets along North bluff edges (cols 0..1 & 12..13)
    lvl.fill_rect(7, 0, 7, 1, "tile_forbidden")
    lvl.fill_rect(7, 12, 7, 13, "tile_forbidden")
    #    Sandy coastal upper esplanade (row 6, cols 1..12) & main shoreline boardwalk (row 5, cols 1..12)
    lvl.fill_rect(6, 1, 6, 12, "tile_floor")
    lvl.set_tile(6, 0, "tile_forbidden")
    lvl.set_tile(6, 13, "tile_forbidden")
    lvl.fill_rect(5, 1, 5, 12, "tile_road")

    # 2. Twin Timber Harbor Piers & Cross-Bay Jetty spanning the wide southern ocean bay (rows 0..4):
    #    - West timber pier (col 3, rows 2..4) + sniper dockhead at (1, 3..4)
    lvl.fill_rect(2, 3, 4, 3, "tile_road")
    lvl.fill_rect(1, 3, 1, 4, "tile_wall")
    #    - East timber pier (col 10, rows 2..4) + sniper watchtower dockhead at (1, 9..10)
    lvl.fill_rect(2, 10, 4, 10, "tile_road")
    lvl.fill_rect(1, 9, 1, 10, "tile_wall")
    #    - Central cross-bay wooden jetty connecting West & East piers (row 2, cols 3..12)
    lvl.fill_rect(2, 3, 2, 12, "tile_road")
    #    - Central terraced lagoon atoll islet (rows 3..4, cols 6..7) overlooking all lanes
    lvl.fill_rect(3, 6, 4, 7, "tile_wall")
    lvl.set_tile(4, 6, "tile_forbidden")  # Palm & willow shade pedestal on lagoon islet

    # 3. Framing seawall corner bastions & emergent southern reef outcrops in open ocean
    lvl.set_tile(4, 0, "tile_forbidden")
    lvl.set_tile(4, 13, "tile_forbidden")
    lvl.fill_rect(0, 1, 0, 2, "tile_forbidden")    # SW coastal reef outcrop
    lvl.fill_rect(0, 11, 0, 12, "tile_forbidden")  # SE coastal reef outcrop

    # 4. East shoreline & pier spawns -> West seawall defense gate
    lvl.set_tile(5, 13, "tile_start")
    lvl.set_tile(2, 13, "tile_start")
    lvl.set_tile(5, 0, "tile_end")

    # 5. Validated coastal routes & wave spawns
    r_shore = lvl.add_route((5, 13), (5, 0))
    r_pier = lvl.add_route(
        (2, 13),
        (5, 0),
        checkpoints=[(2, 10), (2, 3), (5, 3)],
    )
    r_cross = lvl.add_route(
        (5, 13),
        (5, 0),
        checkpoints=[(5, 10), (2, 10), (2, 3), (5, 3)],
    )
    lvl.add_spawn("enemy_1007_slime", count=5, pre_delay=1.2, interval=2.4, route_index=r_shore)
    lvl.add_spawn("enemy_1007_slime", count=4, pre_delay=2.0, interval=2.6, route_index=r_pier)
    lvl.add_spawn("enemy_1007_slime", count=3, pre_delay=4.0, interval=3.0, route_index=r_cross)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"CustomLevelBuilder validation failed: {warns}")
    return lvl


def build_coastal_harbor_builder(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build Hero Map #8: Dossoles harbor piers + Cropland cutout willows + OF beach promenade."""
    w, h = level.size  # (14, 9)
    b = (
        CustomMapBuilder.from_theme_pack("act12side", mode="standalone", map_size=(w, h))
        .mount_theme_pack("act31side")
        .mount_theme_pack("act3d0_07")
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.16, 0.48, 0.70])  # Open sunlit coastal ocean & sky horizon
        .set_albedo_gain(1.04)
    )

    # 1. Cross-theme tile brushing:
    #    - Sun-bleached sandy beach esplanade (row 6, cols 1..12) + shoreline transition using `act3d0_07`
    sand_brushes = [
        "s_playground_2abbd0d504",
        "s_playground_e73e8f072e",
        "s_playground_8f3f383624",
    ]
    for c in range(1, 13):
        b.brush_cell(6, c, brush_id=sand_brushes[c % len(sand_brushes)], theme="act3d0_07")

    #    - Main shoreline promenade (row 5) mixes `act3d0_07` weathered boardwalk planks with `act12side` stone
    of_wood_planks = [
        "s_wood_ground_3cc2695a93",
        "s_wood_ground_96375fb5b8",
        "s_wood_ground_7b953a2204",
    ]
    for c in range(2, 12):
        b.brush_cell(5, c, brush_id=of_wood_planks[c % len(of_wood_planks)], theme="act3d0_07")

    #    - Over-water timber piers & cross-bay jetty (rows 2..4) brushed with `act12side` heavy harbor planks
    doss_wood_planks = [
        "s_wood_ground_1f09c13464",
        "s_wood_ground_2b4267b2ca",
        "s_wood_ground_30ab4ea244",
    ]
    for r in (2, 3, 4):
        b.brush_cell(r, 3, brush_id=doss_wood_planks[r % 3], theme="act12side")
        b.brush_cell(r, 10, brush_id=doss_wood_planks[(r + 1) % 3], theme="act12side")
    for c in range(3, 13):
        b.brush_cell(2, c, brush_id=doss_wood_planks[c % 3], theme="act12side")

    #    - Seawall portals styled cleanly
    b.fill_tile_key("tile_start", brush_ids=["s_playground_gird_ecccd44c18"], theme="act12side")
    b.fill_tile_key("tile_end", brush_ids=["s_playground_gird_7153504c56"], theme="act12side")

    # 2. Vast Open Official Ocean Bay (`act12side:MT_Dosshore_water_01`):
    #    Covers the entire 14x5 southern bay & lagoon under the cantilevered piers & lagoon islet!
    b._cfg["water_layers"] = []
    b.add_water_region(
        0,
        0,
        4,
        13,
        water="act12side:MT_Dosshore_water_01",
        surface_z=0.14,
        basin_depth=0.52,
        shallow_color=[0.18, 0.72, 0.80, 0.62],
        deep_color=[0.06, 0.36, 0.56, 0.90],
        foam_color=[0.90, 0.96, 0.98, 0.72],
        bump_scale=0.72,
        caustics=0.88,
        basin=OCEAN_BASIN_SPEC,
        name="dossoles_open_ocean_bay",
    )

    # 3. Cross-theme 3D foliage, cutout willows, tropical palms, resort props & sea rocks:
    #    Cutout willow canopies (`act31side`) placed directly along the sunlit North beach
    #    bluff & lagoon islet so their crisp cutout shadows fall across sand & wood planks!
    # --- North Coastal Bluff (row 8): Alternating cutout willows + Dossoles palms + coastal rocks ---
    b.place_prop(
        "s_outworld_plant_4b651bc470",
        8, 1, theme="act12side", scale=(0.78, 0.78, 0.82), cast_shadows=True, name="nw_beach_palm"
    )
    b.place_prop(
        "s_outworld_transparent_leaf_52b61b40a1",
        8, 3, theme="act31side", scale=1.12, cast_shadows=True, name="north_willow_cutout_a"
    )
    b.place_prop(
        "s_outworld_plant_9279ca6b0b",
        8, 5, theme="act12side", scale=(0.86, 0.86, 0.92), cast_shadows=True, name="north_center_palm"
    )
    b.place_prop(
        "s_outworld_stone_aa239e573d",
        8, 5, theme="act12side", offset=(0.0, 0.15, 0.0), scale=(0.68, 0.68, 0.72), cast_shadows=True, name="north_terrace_rock"
    )
    b.place_prop(
        "s_outworld_transparent_leaf_b9a44c6e88",
        8, 7, theme="act31side", scale=1.14, cast_shadows=True, name="north_willow_cutout_b"
    )
    b.place_prop(
        "s_outworld_plant_493ef8a608",
        8, 9, theme="act12side", scale=(0.82, 0.82, 0.86), cast_shadows=True, name="ne_beach_palm_a"
    )
    b.place_prop(
        "s_outworld_transparent_leaf_9ddff30301",
        8, 11, theme="act31side", scale=1.12, cast_shadows=True, name="north_willow_cutout_c"
    )
    b.place_prop(
        "s_outworld_plant_08a6bc3925",
        8, 13, theme="act12side", scale=(0.82, 0.82, 0.86), cast_shadows=True, name="ne_beach_palm_b"
    )

    # --- Flanking Beach Resort Corners (rows 6..7, cols 0..1 & 12..13) ---
    b.place_prop(
        "s_outworld_b2de1f6090",
        7, 0, theme="act3d0_07", offset=(-0.15, 0.12, 0.0), scale=0.72, cast_shadows=True, name="west_resort_coral"
    )
    b.place_prop(
        "s_outworld_transparent_leaf_adcb2abecb",
        7, 1, theme="act31side", scale=1.04, cast_shadows=True, name="west_esplanade_willow"
    )
    b.place_prop(
        "s_outworld_c30943161b",
        6, 0, theme="act3d0_07", offset=(-0.12, 0.10, 0.0), scale=0.76, cast_shadows=True, name="west_beach_prop"
    )
    b.place_prop(
        "s_outworld_b2de1f6090",
        7, 13, theme="act3d0_07", offset=(0.15, 0.12, 0.0), scale=0.72, cast_shadows=True, name="east_resort_coral"
    )
    b.place_prop(
        "s_outworld_transparent_leaf_52b61b40a1",
        7, 12, theme="act31side", scale=1.04, cast_shadows=True, name="east_esplanade_willow"
    )
    b.place_prop(
        "s_outworld_cf4c7fae15",
        6, 13, theme="act3d0_07", offset=(0.12, 0.10, 0.0), scale=0.86, cast_shadows=True, name="east_beach_prop"
    )

    # --- Central Lagoon Atoll Islet (4, 6): Swaying palm + cutout willow canopy + harbor lantern ---
    b.place_prop(
        "s_outworld_tree_e53344320c",
        4, 6, theme="act31side", offset=(-0.12, 0.08, 0.0), scale=0.78, cast_shadows=True, name="atoll_willow_trunk"
    )
    b.place_prop(
        "s_outworld_transparent_leaf_b9a44c6e88",
        4, 6, theme="act31side", offset=(0.08, 0.0, 0.0), scale=0.98, cast_shadows=True, name="atoll_willow_canopy"
    )

    # --- Seawall Pier Head Lantern Pillars & Coastal Sea Rocks in the Open Ocean Bay ---
    for r, c, label in ((4, 0, "west_seawall_lantern"), (4, 13, "east_seawall_lantern")):
        b.place_prop(
            "s_outworld_pillar_f10fdb29ce",
            r, c, theme="act31side", scale=1.45, cast_shadows=True, name=label
        )
    b.place_prop(
        "s_outworld_seastone_fd5f03778f",
        0, 1, theme="act12side", scale=(0.76, 0.76, 0.85), cast_shadows=True, name="sw_ocean_reef_a"
    )
    b.place_prop(
        "s_outworld_plant_72e615ad8e",
        0, 2, theme="act12side", scale=(0.72, 0.72, 0.78), cast_shadows=True, name="sw_reef_palm"
    )
    b.place_prop(
        "s_outworld_seastone_4b031b27dc",
        0, 11, theme="act12side", scale=(0.78, 0.78, 0.88), cast_shadows=True, name="se_ocean_reef_a"
    )
    b.place_prop(
        "s_outworld_seastone_c6859282b7",
        0, 12, theme="act12side", scale=0.90, cast_shadows=True, name="se_ocean_reef_b"
    )

    # 4. Distant coastal palms framing ONLY the northern shore (leaving E/W/S completely open to the ocean!)
    b.clear_backdrop_ring()
    doss_defaults = json.loads(
        (ARK_BATTLE_ROOT / "state/theme_packs/act12side/defaults.json").read_text(encoding="utf-8")
    )
    for ring in doss_defaults.get("backdrop_ring") or []:
        ring_copy = copy.deepcopy(ring)
        ring_copy["sides"] = ["N"]
        ring_copy["distance"] = 3.8
        ring_copy["spacing"] = 4.6
        ring_copy["z_level"] = 0.8
        ring_copy["z_jitter"] = 0.25
        ring_copy["cast_shadows"] = False
        b.add_backdrop_ring(ring_copy)

    # 5. Crisp Midday Coastal Daylight (`daylight_crisp` + `outdoor_crisp` shadows):
    #    High clarity sun casting crisp foliage & palm shadows onto bright sand & timber planks
    #    while preserving balanced highlight rolloff (zero blown sand/planks!).
    (
        b.apply_mood_preset("daylight_crisp")
        .apply_shadow_profile("outdoor_crisp")
        .set_exposure(1.02)
        .set_ambient(
            sky=[0.62, 0.76, 0.92],      # Crisp tropical midday azure sky
            equator=[0.54, 0.62, 0.70],
            ground=[0.36, 0.42, 0.48],
        )
        .set_sun(
            euler_deg=[30.0, -38.0, -10.0],  # Crisp angled coastal sunlight projecting lacy foliage shadows
            color=[1.0, 0.97, 0.90],
            intensity=1.38,
            cast_shadows=True,
            shadow_strength=0.64,
        )
        .set_shadows(
            shadow_ambient=0.38,
            shadow_tint=[0.66, 0.78, 0.96],
            contact_ao=0.36,
            macro_ao=0.22,
        )
        .set_lighting_scales(
            area_scale=0.55,
            point_scale=0.95,
            dir_scale=0.96,
            spec_scale=0.34,
            tonemap_knee=1.38,  # Smooth highlight rolloff on bright beach sand
        )
        .clear_lights()
    )

    # Subtle warm dockside lantern accents along the pier heads (purely complementary in daylight)
    for r, c, label in ((4, 0, "west_dock_lamp"), (4, 13, "east_dock_lamp")):
        b.add_lamp_at_tile(
            r,
            c,
            color=[1.0, 0.86, 0.56],
            intensity=1.1,
            range_=4.0,
            height=1.55,
            kind="point",
            name=label,
        )

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Coastal Harbor Pier validation warnings: {warns}")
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
        description="Build, export, and render Hero Map #8: Coastal Harbor Pier & Terraced Lagoon"
    )
    parser.add_argument("--slot", default="sw_orig1", help="Warm-player worker slot (default: sw_orig1)")
    parser.add_argument("--dry-run", action="store_true", help="Validate & export bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after render")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_coastal_harbor_level()
    builder = build_coastal_harbor_builder(level)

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
    out_png = V2_IMG_DIR / "orig_coastal_harbor.png"
    tmp_meta = bundle_path / "render_meta_tmp.json"
    meta_out = V2_IMG_DIR / "orig_coastal_harbor_meta.json"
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
        "showcase_id": "orig_coastal_harbor_pier",
        "title": "Coastal Harbor Pier & Terraced Lagoon (Wide Ocean Bay + Cutout Foliage Shadows)",
        "grid_size": list(level.size),
        "themes_kitbashed": ["act12side", "act31side", "act3d0_07"],
        "water_ref": "act12side:MT_Dosshore_water_01",
        "water_family": "caustics_skybox",
        "mood": "daylight_crisp",
        "shadow_profile": "outdoor_crisp",
        "bundle_dir": str(bundle_path),
        "bundle_manifest": bundle_manifest,
        "image": "images/orig_coastal_harbor.png",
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
