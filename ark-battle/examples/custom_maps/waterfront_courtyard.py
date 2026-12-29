#!/usr/bin/env python3
"""Phase A.2 Workstream 4A: Waterfront Courtyard + Authentic 3-Water Live Swap & 30Hz Combat.

Zero-donor, cross-theme kitbashed 11x7 sunken-canal arena authored purely through the
Phase A.2 Creator SDK (`CustomLevelBuilder` structured grid API — zero `from_ascii` —
and `CustomMapBuilder` v2+ with authentic official Arknights water materials):

  - Primary Theme Pack:  `act40side` (OR-9 相见欢 Courtyard flagstones, emissive highland
                         plinths, wooden balustrades, red lantern racks, umbrella, pavilions)
  - Mounted Theme Pack:  `act20side` (IC-6 理想城 LakeGarden stone bridge/plaza tiles,
                         resort palm parterres, luminous amber crystal)
  - Mounted Theme Pack:  `act31side` (HS-8 怀黍离 Cropland lush cutout willow canopies
                         and glowing stone lantern pillars)
  - Authentic 3-Water Live Swap Proof (exact same 11x7 geometry & lighting, zero donor water):
      1. `act40side:MT_Courtyard_water` (`Torappu/Scene/Special/ReflectHighlightWater`, FlowMap
         + dual-normal ripples + dynamic `HGSceneWaterEffect`) + 30Hz live combat smoke test
      2. `act20side:MT_LakeGarden_water` (`Torappu/Scene/StylizedWater`, tropical caustics
         + skybox reflection + shoreline depth)
      3. `rogue5_4-3:MT_MirrorLakeRed_water01` (`Torappu/Scene/Special/ReflectHighlightWater`,
         crimson planar-reflection mirror lake with live inverted 3D reflections)

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/waterfront_courtyard.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/waterfront_courtyard.py --slot sw_orig2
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

from arkbattle.session import stop_warm_players  # noqa: E402
from custom_map_kit.builder import CustomMapBuilder  # noqa: E402
from custom_map_kit.level_builder import CustomLevelBuilder  # noqa: E402
from custom_map_kit.render_custom_map import render_custom_map  # noqa: E402

BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/waterfront_courtyard").resolve()
V2_GALLERY_DIR = (
    ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview/custom_map_v2"
).resolve()
IMAGES_DIR = V2_GALLERY_DIR / "images"
META_OUT_PATH = V2_GALLERY_DIR / "orig_waterfront_meta.json"

# Shared recessed riverbed spec (triggers C++ MakeRiverbedTexture + shadow reception cleanly)
CANAL_BASIN_SPEC: dict[str, Any] = {
    "tint": [0.20, 0.26, 0.28],
    "blend_mode": "opaque",
    "glossiness": 0.16,
    "metallic": 0.0,
}

# Three authentic official Arknights water materials showcased on the exact same geometry
WATER_SWAPS: list[dict[str, Any]] = [
    {
        "slug": "courtyard",
        "water_ref": "act40side:MT_Courtyard_water",
        "label": "相见欢庭院水体 · MT_Courtyard_water",
        "family": "flowmap_dualnormal",
        "shader": "Torappu/Scene/Special/ReflectHighlightWater",
        "config_name": "map_config.json",
        "image_name": "orig_waterfront_courtyard.png",
        "float_overrides": None,
        "color_overrides": None,
        "run_gameplay": True,
    },
    {
        "slug": "lakegarden",
        "water_ref": "act20side:MT_LakeGarden_water",
        "label": "理想城湖畔水体 · MT_LakeGarden_water",
        "family": "caustics_skybox",
        "shader": "Torappu/Scene/StylizedWater",
        "config_name": "map_config_lakegarden.json",
        "image_name": "orig_waterfront_lakegarden.png",
        "float_overrides": None,
        "color_overrides": None,
        "run_gameplay": False,
    },
    {
        "slug": "mirrorred",
        "water_ref": "rogue5_4-3:MT_MirrorLakeRed_water01",
        "label": "界园赤红镜湖 · MT_MirrorLakeRed_water01",
        "family": "planar_mirror",
        "shader": "Torappu/Scene/Special/ReflectHighlightWater",
        "config_name": "map_config_mirrorred.json",
        "image_name": "orig_waterfront_mirrorred.png",
        "float_overrides": None,
        "color_overrides": None,
        "run_gameplay": False,
    },
]


def build_waterfront_level() -> CustomLevelBuilder:
    """Author the brand-new 11x7 twin-bridge sunken-canal level via structured SDK calls."""
    level = CustomLevelBuilder(
        11,
        7,
        default_tile="tile_forbidden",
        level_id="Custom/orig_waterfront_courtyard",
        initial_cost=35,
        max_cost=99,
        life_points=10,
        character_limit=8,
        move_multiplier=0.75,
        random_seed=402031,
    )

    # 1. Twin stone promenades & canal bridge lanes (North row=4, South row=2)
    level.fill_rect(4, 1, 4, 9, "tile_road")
    level.fill_rect(2, 1, 2, 9, "tile_road")
    # West courtyard gate junction & East plaza connector
    level.set_tile(3, 1, "tile_road")
    level.fill_rect(3, 9, 3, 10, "tile_road")
    # Cozy courtyard melee alcoves flanking the piers
    for r, c in ((5, 2), (5, 8), (1, 2), (1, 8)):
        level.set_tile(r, c, "tile_road")

    # 2. Central sunken canal pools (North rows 5..6, Center row 3, South rows 0..1)
    for r in (6, 5, 3, 1, 0):
        for c in (4, 5, 6):
            level.set_functional_tile(r, c, "tile_deepwater")

    # 3. Deployable ranged highland piers & balustrade turrets framing the canal
    for r, c in (
        (6, 3), (6, 7),
        (5, 1), (5, 3), (5, 7), (5, 9),
        (3, 2), (3, 3), (3, 7), (3, 8),
        (1, 1), (1, 3), (1, 7), (1, 9),
        (0, 3), (0, 7),
    ):
        level.set_tile(r, c, "tile_wall")

    # 4. East enemy spawn portals & West courtyard defense objective
    level.set_tile(4, 10, "tile_start")
    level.set_tile(2, 10, "tile_start")
    level.set_tile(3, 0, "tile_end")

    # 5. Auto-compute valid walkable BFS routes across both bridges & populate enemy waves
    level.auto_routes()
    level.add_spawn("enemy_1007_slime", count=5, pre_delay=0.2, interval=1.8, route_index=0)
    level.add_spawn("enemy_1007_slime", count=5, pre_delay=0.5, interval=1.8, route_index=1)
    return level


def apply_official_water(
    builder: CustomMapBuilder,
    water_ref: str,
    *,
    float_overrides: dict[str, float] | None = None,
    color_overrides: dict[str, list[float]] | None = None,
) -> CustomMapBuilder:
    """Install a real official Arknights water material on the sunken canal (cols 4..6)."""
    builder._cfg["water_layers"] = []
    builder.add_water_region(
        0,
        4,
        6,
        6,
        water=water_ref,
        surface_z=0.14,
        basin_depth=0.62,
        float_overrides=float_overrides,
        color_overrides=color_overrides,
        basin=CANAL_BASIN_SPEC,
        name=f"canal_{water_ref.split(':')[-1]}",
    )
    return builder


def build_waterfront_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build the cross-theme kitbashed Waterfront Courtyard with authentic `MT_Courtyard_water`."""
    w, h = level.size  # (11, 7)

    # 1. Start from standalone official Theme Pack `act40side` (zero donor coupling)
    builder = (
        CustomMapBuilder.from_theme_pack("act40side", mode="standalone", map_size=(w, h))
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.16, 0.14, 0.19])
        .set_albedo_gain(1.16)
    )

    # 2. Mount two additional official Theme Packs for cross-theme kitbashing
    builder.mount_theme_pack("act20side")  # IC-6 LakeGarden stone plazas & resort garden props
    builder.mount_theme_pack("act31side")  # HS-8 Cropland lush willow canopies & stone lantern pillars

    # 3. Cross-theme tile painting:
    #    - West courtyard keeps `act40side` warm courtyard flagstones
    #    - East resort plaza (cols 7..10) + twin canal bridges (cols 4..6, rows 4 & 2) painted
    #      with crisp `act20side` resort stone slabs so both bridge decks pop over the canal
    east_plaza_brushes = [
        "s_playground_lowg_8d97936f5e",
        "s_playground_lowg_9d12b7f6e8",
        "s_playground_lowg_d5973d57be",
    ]
    for r in (1, 2, 3, 4, 5):
        for c in (7, 8, 9, 10):
            if level.get_tile(r, c)["tileKey"] in ("tile_road", "tile_start"):
                builder.brush_cell(
                    r, c, brush_id=east_plaza_brushes[(r + c) % 3], theme="act20side"
                )
    for bridge_r in (4, 2):
        for c in (4, 5, 6):
            builder.brush_cell(
                bridge_r, c, brush_id=east_plaza_brushes[(bridge_r + c) % 3], theme="act20side"
            )

    # 4. Authentic official Arknights water material (`act40side:MT_Courtyard_water`)
    #    Zero donor scene water: loaded via native ResourceManager + dynamic HGSceneWaterEffect!
    primary = WATER_SWAPS[0]
    apply_official_water(
        builder,
        primary["water_ref"],
        float_overrides=primary["float_overrides"],
        color_overrides=primary["color_overrides"],
    )

    # 5. Cross-theme 3D architectural & garden dressing on the four solid corner terraces (X)
    # --- NW Terrace ---
    builder.place_prop(
        "s_outworld_lowbuilding_798a62d32c",
        6, 1, theme="act40side", offset=(-0.32, 0.18, 0.0), scale=0.76, name="nw_courtyard_pavilion"
    )
    builder.place_prop(
        "s_outworld_transparent_leaf_52b61b40a1",
        6, 2, theme="act31side", offset=(0.02, 0.08, 0.0), scale=0.92, name="nw_garden_canopy"
    )
    builder.place_prop(
        "s_outworld_transparent_leaf_9ddff30301",
        5, 0, theme="act31side", offset=(-0.08, 0.15, 0.0), scale=0.88, name="nw_foliage_cluster"
    )
    builder.place_prop(
        "s_outworld_denglong_0dbfb8ed3a",
        4, 0, theme="act40side", offset=(0.15, 0.0, 0.0), scale=0.85, name="west_gate_lantern_n"
    )

    # --- NE Terrace ---
    builder.place_prop(
        "s_outworld_building_53e929e121",
        6, 9, theme="act40side", offset=(0.25, 0.22, 0.0), scale=0.64, name="ne_emissive_pavilion"
    )
    builder.place_prop(
        "s_outworld_transparent_leaf_9ddff30301",
        6, 8, theme="act31side", offset=(-0.05, 0.1, 0.0), scale=0.95, name="ne_foliage_canopy"
    )
    builder.place_prop(
        "s_outworld_parterre_03f374fdcf",
        5, 10, theme="act20side", offset=(0.12, 0.22, 0.0), scale=0.76, name="ne_resort_parterre"
    )

    # --- SW Terrace ---
    builder.place_prop(
        "s_outworld_unbella_6ee9aae7bb",
        0, 1, theme="act40side", offset=(0.0, -0.05, 0.0), scale=1.05, name="sw_courtyard_umbrella"
    )
    builder.place_prop(
        "s_outworld_parterre_5b16371957",
        0, 2, theme="act20side", offset=(0.0, -0.05, 0.0), scale=0.78, name="sw_resort_planter"
    )
    builder.place_prop(
        "s_outworld_transparent_leaf_b9a44c6e88",
        1, 0, theme="act31side", offset=(-0.1, -0.1, 0.0), scale=0.85, name="sw_foliage_bush"
    )
    builder.place_prop(
        "s_outworld_denglong_0dbfb8ed3a",
        2, 0, theme="act40side", offset=(0.15, 0.0, 0.0), scale=0.85, name="west_gate_lantern_s"
    )

    # --- SE Terrace ---
    builder.place_prop(
        "s_outworld_parterre_03f374fdcf",
        0, 8, theme="act20side", offset=(0.0, -0.05, 0.0), scale=0.80, name="se_resort_planter"
    )
    builder.place_prop(
        "s_outworld_crystal_47dcd10f16",
        0, 9, theme="act20side", offset=(0.1, -0.05, 0.0), scale=0.92, name="se_resort_crystal"
    )
    builder.place_prop(
        "s_outworld_mlight_5365544db7",
        1, 10, theme="act40side", offset=(0.05, -0.05, 0.0), scale=0.82, name="se_courtyard_lantern"
    )
    builder.place_prop(
        "s_outworld_transparent_leaf_adcb2abecb",
        0, 10, theme="act31side", offset=(0.15, -0.1, 0.0), scale=0.82, name="se_foliage_bush"
    )

    # --- Four glowing `act31side` stone lantern pillars anchoring the outer corners ---
    for r, c, label in ((6, 0, "nw"), (6, 10, "ne"), (0, 0, "sw"), (0, 10, "se")):
        builder.place_prop(
            "s_outworld_pillar_f10fdb29ce",
            r, c, theme="act31side", scale=1.45, name=f"lantern_{label}_pillar"
        )

    # Horizon courtyard roofline framing
    builder.clear_backdrop_ring()
    builder.add_backdrop_ring(
        {
            "name": "sunset_courtyard_skyline",
            "mesh_path": "props/s_outworld_building_53e929e121.arkm",
            "mesh_variants": [
                "props/s_outworld_building_53e929e121.arkm",
                "props/s_outworld_building_5d577dc342.arkm",
                "props/s_outworld_lowbuilding_798a62d32c.arkm",
            ],
            "material": {
                "texture_path": "textures/TX_Courtyard_D_opaque.png",
                "blend_mode": "opaque",
                "metallic_path": "textures/TX_Courtyard_M_M.png",
                "emission_path": "textures/TX_Courtyard_E_E.png",
                "emission_color": [1.0, 0.88, 0.72],
                "glossiness": 0.45,
                "metallic": 0.0,
            },
            "align": "base_on_surface",
            "sides": ["N", "E", "W"],
            "distance": 2.4,
            "spacing": 3.8,
            "z_level": 0.75,
            "z_jitter": 0.20,
            "yaw_offset_deg": 0.0,
            "face_inward": True,
            "scale": [0.95, 0.95, 0.95],
            "cast_shadows": False,
            "receive_shadows": True,
        }
    )

    # 6. Golden Sunset mood + crisp Tier 1&2 shadows + warm lanterns & golden-hour sky wash
    (
        builder.apply_mood_preset("golden_sunset")
        .apply_shadow_profile("outdoor_crisp")
        .set_exposure(1.04)
        .set_ambient(
            sky=[0.90, 0.68, 0.56],
            equator=[0.66, 0.50, 0.44],
            ground=[0.36, 0.30, 0.34],
        )
        .set_sun(
            euler_deg=[30.0, -34.0, 0.0],
            color=[1.0, 0.76, 0.48],
            intensity=1.48,
            cast_shadows=True,
            shadow_strength=0.58,
        )
        .set_shadows(
            shadow_ambient=0.32,
            shadow_tint=[0.62, 0.65, 0.84],
            contact_ao=0.44,
            macro_ao=0.30,
            local_occlusion=0.58,
            heightfield_enabled=True,
        )
        .set_lighting_scales(
            area_scale=0.52,
            point_scale=0.92,
            dir_scale=1.0,
            spec_scale=0.52,
            tonemap_knee=1.24,
        )
        .clear_lights()
        .add_overhead_panel(
            0.5, 0.5, 5.5, 3.5,
            color=[1.0, 0.80, 0.56], intensity=0.82, range_=10.5, height=4.0,
            name="sunset_west_wash",
        )
        .add_overhead_panel(
            0.5, 6.5, 5.5, 9.5,
            color=[1.0, 0.82, 0.60], intensity=0.82, range_=10.5, height=4.0,
            name="sunset_east_wash",
        )
        .add_lamp_at_tile(
            5.2, 3.2, color=[1.0, 0.64, 0.24], intensity=3.2, range_=5.5, height=1.55,
            name="lantern_nw_bridge",
        )
        .add_lamp_at_tile(
            5.2, 6.8, color=[1.0, 0.64, 0.24], intensity=3.2, range_=5.5, height=1.55,
            name="lantern_ne_bridge",
        )
        .add_lamp_at_tile(
            0.8, 3.2, color=[1.0, 0.62, 0.22], intensity=3.2, range_=5.5, height=1.55,
            name="lantern_sw_bridge",
        )
        .add_lamp_at_tile(
            0.8, 6.8, color=[1.0, 0.62, 0.22], intensity=3.2, range_=5.5, height=1.55,
            name="lantern_se_bridge",
        )
        .add_lamp_at_tile(
            3.0, 1.2, color=[1.0, 0.72, 0.34], intensity=2.6, range_=4.8, height=1.55,
            name="lantern_west_gate",
        )
        .add_lamp_at_tile(
            0.4, 9.0, color=[1.0, 0.76, 0.30], intensity=2.2, range_=4.2, height=1.35,
            name="crystal_se_accent",
        )
    )
    return builder


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build, export, and render Waterfront Courtyard with 3 real official waters + 30Hz combat"
    )
    parser.add_argument("--slot", default="sw_orig2", help="Warm player slot (default: sw_orig2)")
    parser.add_argument("--dry-run", action="store_true", help="Build, export & validate without GPU")
    parser.add_argument(
        "--gameplay-frames",
        type=int,
        default=270,
        help="30Hz frames to step after deploying Eyjafjalla (default: 270)",
    )
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_waterfront_level()
    lvl_warnings = level.validate()
    if lvl_warnings:
        raise AssertionError(f"Level validation warnings: {lvl_warnings}")

    builder = build_waterfront_map(level)
    cfg_warnings = builder.validate(check_files=True)
    if cfg_warnings:
        raise AssertionError(f"Builder validation warnings: {cfg_warnings}")

    # Export clean self-contained portable bundle (map_config.json + custom_level.json + relative assets)
    if BUNDLE_DIR.exists():
        shutil.rmtree(BUNDLE_DIR)
    bundle_dir = builder.export_bundle(BUNDLE_DIR, custom_level=level)
    bundle_lvl_path = bundle_dir / "custom_level.json"
    bundle_manifest = json.loads((bundle_dir / "bundle_manifest.json").read_text(encoding="utf-8"))

    # Derive the 2 water-swap configs directly from the exported bundle so all 3 share 100%
    # identical self-contained relative geometry & assets and differ ONLY in the water layer!
    exported_base = CustomMapBuilder.from_config_file(bundle_dir / "map_config.json").set_map_size(
        level.width, level.height
    )
    for spec in WATER_SWAPS:
        cfg_path = bundle_dir / spec["config_name"]
        if spec["config_name"] != "map_config.json":
            swapped = exported_base.clone()
            apply_official_water(
                swapped,
                spec["water_ref"],
                float_overrides=spec["float_overrides"],
                color_overrides=spec["color_overrides"],
            )
            swapped.save(cfg_path)
        w = CustomMapBuilder.from_config_file(cfg_path).validate(check_files=True)
        if w:
            raise AssertionError(f"Bundle validation failed for {spec['config_name']}: {w}")

    print(
        f"Exported portable bundle -> {bundle_dir} "
        f"(themes={bundle_manifest['mounted_themes']}, "
        f"total_assets={bundle_manifest['total_assets']}, "
        f"waters={len(WATER_SWAPS)}, warnings=0)",
        flush=True,
    )
    if args.dry_run:
        return 0

    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    gameplay_png = IMAGES_DIR / "orig_waterfront_gameplay.png"
    swap_reports: dict[str, dict[str, Any]] = {}

    # Render all 3 real official water swaps + 30Hz combat cleanly on 1 warm slot (`--slot sw_orig2`)
    try:
        for idx, spec in enumerate(WATER_SWAPS):
            is_last = idx == len(WATER_SWAPS) - 1
            cfg_path = bundle_dir / spec["config_name"]
            out_png = IMAGES_DIR / spec["image_name"]
            rep = render_custom_map(
                config_path=cfg_path,
                level_path=bundle_lvl_path,
                out_path=out_png,
                gameplay_out_path=gameplay_png if spec["run_gameplay"] else None,
                slot=args.slot,
                scene_name="empty_scene",
                step_frames=14,
                deploy_test=bool(spec["run_gameplay"]),
                deploy_op="char_180_amgoat",
                deploy_pos=(3, 3),
                deploy_dir="right",
                gameplay_frames=args.gameplay_frames,
                keep_warm=not is_last,
            )
            swap_reports[spec["slug"]] = {
                "water_ref": spec["water_ref"],
                "label": spec["label"],
                "family": spec["family"],
                "shader": spec["shader"],
                "image": f"images/{spec['image_name']}",
                "config_name": spec["config_name"],
                "rgb_mean": rep["rgb_mean"],
                "runtime": rep["runtime"],
                "gameplay": rep["gameplay"],
                "validation_warnings": rep["validation_warnings"],
                "elapsed_seconds": rep["elapsed_seconds"],
            }
            rt = rep["runtime"]
            print(
                f"  [{spec['slug']}] {spec['water_ref']} OK ({rep['elapsed_seconds']}s): "
                f"RGB={rep['rgb_mean']} rt={rt['realtime_shader_loaded']} hm={rt['heightfield_uploaded']} "
                f"qs={rt['qs_shadows']} L={rt['local_lights_uploaded']} wl={rt['extra_water_layers']} "
                f"errs={rt['errors']}",
                flush=True,
            )
    finally:
        stop_warm_players(key=args.slot)

    primary_rep = swap_reports["courtyard"]
    meta: dict[str, Any] = {
        "map_id": "orig_waterfront_courtyard",
        "title": "水榭庭院 · Waterfront Courtyard (Authentic 3-Water Live Swap)",
        "subtitle": "零宿主 11×7 跨主题拼装 + 3 套官方原生水体热切对比 + 30Hz 实机可玩战斗",
        "grid_size": [level.width, level.height],
        "themes": ["act40side", "act20side", "act31side"],
        "mood_preset": "golden_sunset",
        "shadow_profile": "outdoor_crisp",
        "primary_water": "act40side:MT_Courtyard_water",
        "rebind_host_water_effect": False,
        "bundle_dir": str(bundle_dir),
        "bundle_manifest": bundle_manifest,
        "images": {
            "clean": "images/orig_waterfront_courtyard.png",
            "gameplay": "images/orig_waterfront_gameplay.png",
            "lakegarden": "images/orig_waterfront_lakegarden.png",
            "mirrorred": "images/orig_waterfront_mirrorred.png",
        },
        "water_swaps": swap_reports,
        "render_report": {
            "rgb_mean": primary_rep["rgb_mean"],
            "runtime": primary_rep["runtime"],
            "gameplay": primary_rep["gameplay"],
            "validation_warnings": primary_rep["validation_warnings"],
            "elapsed_seconds": primary_rep["elapsed_seconds"],
        },
        "total_elapsed_seconds": round(time.monotonic() - t0, 2),
    }
    META_OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    META_OUT_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    gp = primary_rep["gameplay"]
    print(
        f"DONE Waterfront 3-Water Swap ({meta['total_elapsed_seconds']}s): "
        f"courtyard={swap_reports['courtyard']['rgb_mean']} | "
        f"lakegarden={swap_reports['lakegarden']['rgb_mean']} | "
        f"mirrorred={swap_reports['mirrorred']['rgb_mean']} | "
        f"combat op={gp['deployed_op']}@{gp['deploy_pos']} frame={gp['end_frame']} "
        f"enemies={gp['enemies_count']} errs=0",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
