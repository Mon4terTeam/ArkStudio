#!/usr/bin/env python3
"""Overnight Track 3B — Hero Map #7: Twilight Gothic Mirror Cloister (`orig_gothic_cloister`).

Brand-new, zero-donor 12x9 symmetrical cathedral cloister authored purely with structured
`CustomLevelBuilder` calls (zero `from_ascii`) and Phase A.2 `CustomMapBuilder` v2+:

  - Primary Theme Pack:  `act26side` (HE-8 Gothic monastery slate flagstones, dark stone
                         highland plinths, iron-stone `edge_trims`, towering columns,
                         cathedral stained-glass window wall, statues, glowing braziers,
                         and cutout gothic vines)
  - Mounted Theme Pack:  `act13side` (NL-1 Kazimierz spotlight beacons & inlaid night grid
                         floor accents along the sanctuary nave)
  - Real Official Water: `act53side_ex08:MT_Mirrorsky_water1` (`Torappu/Scene/MirrorWater`,
                         planar mirror reflecting pool with dynamic `HGSceneWaterEffect`
                         centered inside the 4-sided cloister arcade)
  - Moody Lighting:      `twilight_blue` moonlight + `night_lantern` Tier 1&2 shadows +
                         4 dramatic directional spotlight beams (`kind="spot"`) raking across
                         the cloister & mirror pool + 4 warm amber brazier point lamps

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/gothic_mirror_cloister.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/gothic_mirror_cloister.py --slot sw_orig2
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

BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/gothic_mirror_cloister").resolve()
V2_GALLERY_DIR = (
    ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview/custom_map_v2"
).resolve()
IMAGES_DIR = V2_GALLERY_DIR / "images"
META_OUT_PATH = V2_GALLERY_DIR / "orig_gothic_cloister_meta.json"

WATER_REF = "act53side_ex08:MT_Mirrorsky_water1"

CLOISTER_BASIN_SPEC: dict[str, Any] = {
    "tint": [0.12, 0.16, 0.24],
    "blend_mode": "opaque",
    "glossiness": 0.24,
    "metallic": 0.05,
}


def build_cloister_level() -> CustomLevelBuilder:
    """Author the symmetrical 12x9 Gothic Mirror Cloister via structured SDK calls."""
    level = CustomLevelBuilder(
        12,
        9,
        default_tile="tile_forbidden",
        level_id="Custom/orig_gothic_cloister",
        initial_cost=30,
        max_cost=99,
        life_points=10,
        character_limit=8,
        move_multiplier=0.65,
        random_seed=265313,
    )

    # 1. Symmetrical 4-sided cloister ambulatory walkways (`tile_road`) encircling the mirror pool
    level.fill_rect(6, 2, 6, 10, "tile_road")  # North cloister gallery
    level.fill_rect(2, 2, 2, 10, "tile_road")  # South cloister gallery
    level.fill_rect(2, 2, 6, 2, "tile_road")   # West nave crosswalk
    level.fill_rect(2, 9, 6, 9, "tile_road")   # East nave crosswalk
    # West Sanctuary Altar approach -> Blue Gate (4, 0) & East central vestibule (4, 10)
    level.fill_rect(4, 1, 4, 2, "tile_road")
    level.set_tile(4, 10, "tile_road")

    # 2. Central 4x3 sunken Mirror Reflecting Pool (`tile_deepwater`, rows 3..5, cols 4..7)
    for r in range(3, 6):
        for c in range(4, 8):
            level.set_functional_tile(r, c, "tile_deepwater")

    # 3. Deployable Gothic Arcade Highgrounds (`tile_wall`) overlooking the walkways & mirror pool
    level.fill_rect(7, 3, 7, 8, "tile_wall")   # North clerestory sniper gallery
    level.fill_rect(1, 3, 1, 8, "tile_wall")   # South cloister sniper gallery
    for r, c in (
        (5, 3), (4, 3), (3, 3),  # West mirror colonnade piers
        (5, 8), (4, 8), (3, 8),  # East mirror colonnade piers
        (5, 1), (3, 1),          # West sanctuary flanking perches
    ):
        level.set_tile(r, c, "tile_wall")

    # 4. East twin cloister portals (North & South galleries) & West Sanctuary Defense Gate
    level.set_tile(6, 11, "tile_start")
    level.set_tile(2, 11, "tile_start")
    level.set_tile(4, 0, "tile_end")

    # 5. Walkable BFS routes around both sides of the reflecting pool + enemy waves
    level.auto_routes()
    level.add_spawn("enemy_1007_slime", count=4, pre_delay=0.5, interval=2.2, route_index=0)
    level.add_spawn("enemy_1007_slime", count=4, pre_delay=1.0, interval=2.2, route_index=1)
    return level


def build_cloister_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build Hero Map #7: Twilight Gothic Mirror Cloister with real `MT_Mirrorsky_water1`."""
    w, h = level.size  # (12, 9)

    # 1. Start from standalone official Theme Pack `act26side` (Gothic Monastery)
    builder = (
        CustomMapBuilder.from_theme_pack("act26side", mode="standalone", map_size=(w, h))
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.07, 0.09, 0.16])
        .set_albedo_gain(1.12)
    )

    # 2. Mount `act13side` (Kazimierz spotlight beacons & glowing night grid inlays)
    builder.mount_theme_pack("act13side")

    # 3. Cross-theme floor detailing:
    #    - Paint the West Sanctuary approach & East nave landings with `act13side` metallic night
    #      grid tiles for subtle specular contrast under the twilight spotlights
    nav_brushes = [
        "s_playground_grid_2950780714",
        "s_playground_grid_985c8348c0",
    ]
    for r, c in ((4, 1), (4, 2), (5, 2), (3, 2), (5, 9), (4, 9), (3, 9), (4, 10)):
        builder.brush_cell(r, c, brush_id=nav_brushes[(r + c) % 2], theme="act13side")

    # 4. Real official planar reflecting pool (`act53side_ex08:MT_Mirrorsky_water1`)
    #    Centered at rows 3..5, cols 4..7 — tuned to moonlit twilight silver-indigo reflectance!
    #    Keep `act26side` crypt `under_supports` strictly beneath elevated highlands so zero pillars
    #    protrude inside the recessed mirror reflecting pool.
    for sup in builder._cfg.get("under_supports") or []:
        sup["only_highland"] = True
        sup["z_offset"] = 0.36

    builder.add_water_region(
        3,
        4,
        5,
        7,
        water=WATER_REF,
        surface_z=0.14,
        basin_depth=0.58,
        is_planar_mirror=True,
        color_overrides={
            "_WaterColor": [0.06, 0.11, 0.28, 1.0],
            "_DeepWaterColor": [0.04, 0.12, 0.28, 1.0],
        },
        float_overrides={
            "_ReflectBrightness": 0.32,
            "_ReflectIntensity": 0.90,
            "_ReflectSaturation": 0.65,
            "_PlanarReflectBrightness": 0.95,
            "_Caustics_Brightness": 0.52,
        },
        basin=CLOISTER_BASIN_SPEC,
        name="cloister_mirror_pool",
    )

    # 5. Gothic Cathedral Architecture, Cutout Vines, Braziers & Spotlight Beacons (on solid `X` cells)
    # --- North Clerestory Wall (row 8): grand stained-glass gothic window + 4 towering columns ---
    builder.place_prop(
        "s_outworld_windowb_4230891c4b",
        8, 5, theme="act26side",
        offset=(0.5, 0.25, 0.0), scale=(0.82, 0.72, 0.36),
        cast_shadows=True, name="north_cathedral_window",
    )
    for col, pid, label in (
        (2, "s_outworld_pillartypeb_438478b8bf", "col_n1"),
        (4, "s_outworld_pillartypeb_b2671788a9", "col_n2"),
        (7, "s_outworld_pillartypeb_438478b8bf", "col_n3"),
        (9, "s_outworld_pillartypeb_b2671788a9", "col_n4"),
    ):
        builder.place_prop(
            pid, 8, col, theme="act26side",
            offset=(0.0, 0.1, 0.0), scale=(0.88, 0.88, 0.42),
            cast_shadows=True, name=label,
        )

    # --- South Cloister Buttresses (row 0): twin gothic plinths & columns framing the foreground ---
    for col, label in ((2, "col_s1"), (4, "plinth_s2"), (7, "plinth_s3"), (9, "col_s4")):
        is_tall = col in (2, 9)
        builder.place_prop(
            "s_outworld_pillartypeb_438478b8bf" if is_tall else "s_outworld_pillartypeb_f689e3df87",
            0, col, theme="act26side",
            offset=(0.0, -0.05, 0.0),
            scale=(0.82, 0.82, 0.30) if is_tall else (0.95, 0.95, 0.95),
            cast_shadows=True, name=label,
        )

    # --- West Sanctuary Statues flanking the Blue Gate (`(5,0)` and `(3,0)`) ---
    builder.place_prop(
        "s_church_statue_0deaba7f5c",
        5, 0, theme="act26side",
        offset=(0.05, 0.1, 0.0), rotation_deg=(0.0, 0.0, -90.0), scale=0.68,
        cast_shadows=True, name="sanctuary_statue_n",
    )
    builder.place_prop(
        "s_church_statue_0deaba7f5c",
        3, 0, theme="act26side",
        offset=(0.05, -0.1, 0.0), rotation_deg=(0.0, 0.0, -90.0), scale=0.68,
        cast_shadows=True, name="sanctuary_statue_s",
    )

    # --- Cutout Gothic Vines casting crisp foliage shadows along the cloister corners ---
    for r, c, label in (
        (7, 1, "vine_nw"),
        (7, 10, "vine_ne"),
        (1, 1, "vine_sw"),
        (1, 10, "vine_se"),
    ):
        builder.place_prop(
            "s_outworld_leaf_0c322b60c4",
            r, c, theme="act26side",
            scale=(1.05, 1.05, 0.68), cast_shadows=True, name=label,
        )

    # --- 6 Glowing Monastery Braziers along the cloister bays & East entry ---
    for r, c, label in (
        (7, 2, "brazier_nw"),
        (7, 9, "brazier_ne"),
        (1, 2, "brazier_sw"),
        (1, 9, "brazier_se"),
        (5, 11, "brazier_east_n"),
        (3, 11, "brazier_east_s"),
    ):
        builder.place_prop(
            "s_outworld_fire_5b9a585d00",
            r, c, theme="act26side",
            scale=1.18, cast_shadows=True, name=label,
        )

    # --- 4 Kazimierz Spotlight Beacons (`act13side`) anchoring the 4 outer cloister corners ---
    for r, c, label in (
        (8, 1, "beacon_nw"),
        (8, 10, "beacon_ne"),
        (0, 1, "beacon_sw"),
        (0, 10, "beacon_se"),
    ):
        builder.place_prop(
            "s_outworld_light_44ade3d8a9",
            r, c, theme="act13side",
            scale=1.05, cast_shadows=True, name=label,
        )

    # --- Clean Gothic Cathedral Horizon Ring (`backdrop_ring`) ---
    plat_mat = dict(builder.get_prop("s_outworld_platform_30f745ff1e", theme="act26side")["material"])
    if plat_mat.get("emission_path"):
        plat_mat["emission_color"] = [0.78, 0.88, 1.0]
    builder.clear_backdrop_ring()
    builder.add_backdrop_ring(
        {
            "name": "gothic_abbey_horizon",
            "mesh_path": "props/s_outworld_platform_30f745ff1e.arkm",
            "mesh_variants": [
                "props/s_outworld_platform_30f745ff1e.arkm",
            ],
            "material": plat_mat,
            "align": "base_on_surface",
            "sides": ["N", "E", "W"],
            "distance": 3.8,
            "spacing": 5.2,
            "z_level": 1.4,
            "z_jitter": 0.25,
            "yaw_offset_deg": 0.0,
            "face_inward": True,
            "scale": [0.85, 0.85, 0.72],
            "cast_shadows": False,
            "receive_shadows": True,
        }
    )

    # 6. Moody `twilight_blue` Lighting + `night_lantern` Shadows + 4 Dramatic Directional Spotlights
    (
        builder.apply_mood_preset("twilight_blue")
        .apply_shadow_profile("night_lantern")
        .set_exposure(1.34)
        .set_ambient(
            sky=[0.44, 0.56, 0.82],
            equator=[0.32, 0.40, 0.62],
            ground=[0.18, 0.23, 0.36],
        )
        .set_sun(
            euler_deg=[34.0, -30.0, 0.0],
            color=[0.72, 0.85, 1.0],
            intensity=0.96,
            cast_shadows=True,
            shadow_strength=0.56,
        )
        .set_shadows(
            shadow_ambient=0.34,
            shadow_tint=[0.52, 0.62, 0.90],
            contact_ao=0.40,
            macro_ao=0.26,
            local_occlusion=0.48,
            heightfield_enabled=True,
        )
        .set_lighting_scales(
            area_scale=0.72,
            point_scale=1.24,
            dir_scale=1.0,
            spec_scale=0.62,
            tonemap_knee=1.30,
        )
        .clear_lights()
        # Soft twilight moonlight overhead wash across the cloister
        .add_overhead_panel(
            1.5, 1.5, 6.5, 9.5,
            color=[0.50, 0.70, 1.0], intensity=0.65, range_=14.0, height=4.8,
            name="twilight_moon_wash",
        )
        # 4 Dramatic Directional Spotlight Beams (`kind="spot"`) raking from corner beacons onto
        # the central reflecting pool & sanctuary approaches!
        .add_lamp_at_tile(
            8.0, 1.0,
            color=[0.48, 0.86, 1.0], intensity=8.8, range_=12.0, height=3.6,
            kind="spot", target_tile=(5.2, 4.5), spot_angle=44.0,
            name="spot_nw_to_mirror",
        )
        .add_lamp_at_tile(
            8.0, 10.0,
            color=[0.52, 0.84, 1.0], intensity=8.8, range_=12.0, height=3.6,
            kind="spot", target_tile=(5.2, 6.8), spot_angle=44.0,
            name="spot_ne_to_mirror",
        )
        .add_lamp_at_tile(
            0.0, 1.0,
            color=[0.76, 0.70, 1.0], intensity=8.4, range_=11.5, height=3.4,
            kind="spot", target_tile=(3.0, 3.8), spot_angle=46.0,
            name="spot_sw_to_sanctuary",
        )
        .add_lamp_at_tile(
            0.0, 10.0,
            color=[0.76, 0.70, 1.0], intensity=8.4, range_=11.5, height=3.4,
            kind="spot", target_tile=(3.0, 7.6), spot_angle=46.0,
            name="spot_se_to_east_nave",
        )
        # 6 Warm Amber Monastery Brazier Point Lamps (warm/cool cathedral contrast across all bays!)
        .add_lamp_at_tile(
            7.0, 2.2, color=[1.0, 0.68, 0.28], intensity=4.0, range_=5.6, height=1.55,
            name="brazier_lamp_nw",
        )
        .add_lamp_at_tile(
            7.0, 8.8, color=[1.0, 0.68, 0.28], intensity=4.0, range_=5.6, height=1.55,
            name="brazier_lamp_ne",
        )
        .add_lamp_at_tile(
            1.0, 2.2, color=[1.0, 0.66, 0.26], intensity=4.0, range_=5.6, height=1.55,
            name="brazier_lamp_sw",
        )
        .add_lamp_at_tile(
            1.0, 8.8, color=[1.0, 0.66, 0.26], intensity=4.0, range_=5.6, height=1.55,
            name="brazier_lamp_se",
        )
        .add_lamp_at_tile(
            5.0, 10.4, color=[1.0, 0.66, 0.28], intensity=3.2, range_=5.0, height=1.55,
            name="brazier_lamp_east_n",
        )
        .add_lamp_at_tile(
            3.0, 10.4, color=[1.0, 0.66, 0.28], intensity=3.2, range_=5.0, height=1.55,
            name="brazier_lamp_east_s",
        )
        # Warm Sanctuary Altar Glow illuminating the statues & West gate
        .add_lamp_at_tile(
            4.0, 1.2, color=[1.0, 0.80, 0.46], intensity=3.4, range_=5.4, height=1.8,
            name="sanctuary_altar_glow",
        )
    )
    return builder


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build, export, and render Hero Map #7: Twilight Gothic Mirror Cloister"
    )
    parser.add_argument("--slot", default="sw_orig2", help="Warm player slot (default: sw_orig2)")
    parser.add_argument("--dry-run", action="store_true", help="Build, export & validate without GPU")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_cloister_level()
    lvl_warns = level.validate()
    if lvl_warns:
        raise AssertionError(f"Level validation warnings: {lvl_warns}")

    builder = build_cloister_map(level)
    cfg_warns = builder.validate(check_files=True)
    if cfg_warns:
        raise AssertionError(f"Builder validation warnings: {cfg_warns}")

    # Export clean self-contained portable bundle
    if BUNDLE_DIR.exists():
        shutil.rmtree(BUNDLE_DIR)
    bundle_dir = builder.export_bundle(BUNDLE_DIR, custom_level=level)
    bundle_cfg_path = bundle_dir / "map_config.json"
    bundle_lvl_path = bundle_dir / "custom_level.json"
    bundle_manifest = json.loads((bundle_dir / "bundle_manifest.json").read_text(encoding="utf-8"))

    exp_warns = CustomMapBuilder.from_config_file(bundle_cfg_path).validate(check_files=True)
    if exp_warns:
        raise AssertionError(f"Exported bundle validation warnings: {exp_warns}")

    print(
        f"Exported portable bundle -> {bundle_dir} "
        f"(themes={bundle_manifest['mounted_themes']}, "
        f"total_assets={bundle_manifest['total_assets']}, warnings=0)",
        flush=True,
    )
    if args.dry_run:
        return 0

    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    out_png = IMAGES_DIR / "orig_gothic_cloister.png"

    try:
        rep = render_custom_map(
            config_path=bundle_cfg_path,
            level_path=bundle_lvl_path,
            out_path=out_png,
            slot=args.slot,
            scene_name="empty_scene",
            step_frames=14,
            deploy_test=False,
            keep_warm=False,
        )
    finally:
        stop_warm_players(key=args.slot)

    meta: dict[str, Any] = {
        "map_id": "orig_gothic_cloister",
        "title": "暮色哥特镜廊 · Twilight Gothic Mirror Cloister",
        "subtitle": "零宿主 12×9 对称教堂回廊 · 暮蓝聚光灯束 · 镂空藤蔓阴影 · 平面镜湖倒影池",
        "grid_size": [level.width, level.height],
        "themes": ["act26side", "act13side", "act53side_ex08"],
        "mood_preset": "twilight_blue",
        "shadow_profile": "night_lantern",
        "water_ref": WATER_REF,
        "water_family": "planar_mirror",
        "bundle_dir": str(bundle_dir),
        "bundle_manifest": bundle_manifest,
        "image": "images/orig_gothic_cloister.png",
        "rgb_mean": rep["rgb_mean"],
        "runtime": rep["runtime"],
        "validation_warnings": rep["validation_warnings"],
        "elapsed_seconds": rep["elapsed_seconds"],
        "total_elapsed_seconds": round(time.monotonic() - t0, 2),
    }
    META_OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    META_OUT_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    rt = rep["runtime"]
    print(
        f"DONE Gothic Mirror Cloister ({meta['total_elapsed_seconds']}s): "
        f"RGB={rep['rgb_mean']} rt={rt['realtime_shader_loaded']} hm={rt['heightfield_uploaded']} "
        f"qs={rt['qs_shadows']} L={rt['local_lights_uploaded']} wl={rt['extra_water_layers']} "
        f"verts={rt['total_vertices']} errs={rt['errors']}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
