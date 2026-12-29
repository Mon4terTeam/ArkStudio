#!/usr/bin/env python3
"""Hero Original Map #5: Glacial Alpine Fortress & Frozen Lake (14x8 Zero-Donor Kitbash).

Stress-tests high-albedo snow/ice highlight rolloff & cool alpine presentation:
  - 3-theme kitbash: `act14side` (Kjerag snow roads & translucent glacial ice bridge) +
    `act46side` (fortified alpine stone walls, parapets & beacons) + `act30side` (hearth stoves,
    alpine station highgrounds & timber supplies)
  - Real official water (`act27side:MT_pool_water` StylizedWater) customized with glacial
    `shallow_color`/`deep_color`/`foam_color` overrides in a sunken alpine lake basin
  - `arctic_snow` + `arctic_glacial` shadow profile (zero white snow blowout, crisp blue shadows)
    contrasted with warm hearth-fire beacon lamps!
  - Zero donor backdrop (`preserve_backdrop=False`), structured `CustomLevelBuilder` (no `from_ascii`)

Outputs:
  - Portable bundle: `ark-battle/exports/custom_map_bundles/glacial_alpine_fortress/`
  - Showcase render: `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/orig_glacial_fortress.png`
  - Metadata JSON:   `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/orig_glacial_fortress_meta.json`
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
ARK_BATTLE_ROOT = REPO_ROOT / "ark-battle"
sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))
sys.path.insert(0, str(ARK_BATTLE_ROOT / "tools"))

from custom_map_kit.builder import CustomMapBuilder  # noqa: E402
from custom_map_kit.level_builder import CustomLevelBuilder  # noqa: E402
from custom_map_kit.render_custom_map import render_custom_map  # noqa: E402

BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/glacial_alpine_fortress").resolve()
V2_IMG_DIR = (
    ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview/custom_map_v2/images"
).resolve()


def build_level() -> CustomLevelBuilder:
    """Build a 14x8 stepped alpine mountain bastion surrounding a sunken frozen lake."""
    lvl = CustomLevelBuilder(
        14,
        8,
        default_tile="tile_empty",
        level_id="Custom/orig_glacial_alpine_fortress",
        initial_cost=30,
        life_points=10,
        character_limit=8,
    )

    # Stepped alpine mountain fortress silhouette
    lvl.fill_rect(1, 1, 6, 12, "tile_wall")
    lvl.fill_rect(7, 2, 7, 11, "tile_wall")
    lvl.fill_rect(0, 3, 0, 10, "tile_wall")

    # Upper mountain pass road (north rim)
    lvl.fill_rect(6, 1, 6, 12, "tile_road")
    # Lower cliffside bastion road (south rim)
    lvl.fill_rect(1, 1, 1, 12, "tile_road")
    # East & West gate connectors
    lvl.fill_rect(1, 2, 6, 2, "tile_road")
    lvl.fill_rect(1, 11, 6, 11, "tile_road")

    # Sunken glacial meltwater lake (rows 2..5, cols 4..9) bisected by an ice bridge at col 6..7!
    lvl.fill_rect(2, 4, 5, 9, "tile_deepwater")
    # Translucent Kjerag ice causeway spanning the middle of the lake (row 3..4, col 3..10)
    lvl.fill_rect(3, 3, 4, 10, "tile_road")
    # Re-carve deep glacial pockets north & south of the ice bridge so water shines on both sides
    lvl.fill_rect(5, 4, 5, 9, "tile_deepwater")
    lvl.fill_rect(2, 4, 2, 9, "tile_deepwater")
    # Keep water open under the outer lake bays too
    lvl.fill_rect(3, 4, 4, 5, "tile_deepwater")
    lvl.fill_rect(3, 8, 4, 9, "tile_deepwater")
    # Connect central ice causeway N->S across col 6..7 so enemies can march across the frozen lake!
    lvl.fill_rect(2, 6, 5, 7, "tile_road")

    # West fortress gate & East twin mountain approaches
    lvl.set_tile(3, 0, "tile_end")
    lvl.set_tile(3, 1, "tile_road")
    lvl.set_tile(4, 1, "tile_road")
    lvl.set_tile(6, 13, "tile_start")
    lvl.set_tile(1, 13, "tile_start")

    lvl.auto_routes()
    lvl.add_default_wave(enemy_id="enemy_1007_slime", count_per_route=4, pre_delay=1.0, interval=2.4)
    return lvl


def build_map(lvl: CustomLevelBuilder) -> CustomMapBuilder:
    """Kitbash act14side + act46side + act30side + glacial-tinted MT_pool_water."""
    w, h = lvl.size
    b = (
        CustomMapBuilder.from_theme_pack("act14side", mode="standalone", map_size=(w, h))
        .mount_theme_pack("act46side", alias="snow46")
        .mount_theme_pack("act30side", alias="alpine30")
        .set_void_policy("all_forbidden")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.27, 0.37, 0.49])
    )

    # Keep under-arena stone piers strictly beneath elevated highlands so nothing pokes into the lake!
    for us in b._cfg.get("under_supports") or []:
        if isinstance(us, dict):
            us["only_highland"] = True

    # Kjerag snow stone roads + alpine station stone bastions
    b.fill_tile_key(
        "tile_road",
        brush_ids=[
            "s_playground_gird_649ab98eeb",
            "s_playground_gird_876f5f3371",
            "s_playground_gird_9efb3da502",
        ],
        theme="act14side",
    )
    b.fill_tile_key(
        "tile_wall",
        brush_ids=[
            "s_playground_high_60cbf2db5c",
            "s_playground_high_945235493d",
            "s_playground_high_4f27357987",
        ],
        theme="alpine30",
    )

    # Kitbash snow-dusted act46side fortress paving on the East & West bridgeheads
    b.paint_rect(1, 2, 6, 2, brush_id="s_playground_floor_376e13ad3b", theme="snow46")
    b.paint_rect(1, 11, 6, 11, brush_id="s_playground_floor_5a29fcc44b", theme="snow46")

    # Translucent Kjerag glacial ice causeway spanning right across the frozen lake!
    b.paint_rect(2, 6, 5, 7, brush_id="s_playground_icegird_0ba1fccb04", theme="act14side")

    # Real official StylizedWater (`act27side:MT_pool_water`) retinted to crisp icy glacial meltwater
    b.add_water_region(
        2,
        4,
        5,
        9,
        water="act27side:MT_pool_water",
        shallow_color=[0.30, 0.72, 0.90, 0.80],
        deep_color=[0.07, 0.24, 0.44, 0.94],
        foam_color=[0.90, 0.97, 1.00, 1.00],
        bump_scale=0.90,
        caustics=0.85,
        surface_z=0.18,
        basin_depth=0.62,
        name="glacial_lake",
    )

    # Clean north battlement parapet along the fortress ridge (avoiding crowding narrow 1-tile bastions!)
    parapet = b.get_prop("s_outworld_wall_5afd2f1c93", theme="snow46")
    b.add_edge_trim(
        {
            "name": "alpine_north_parapet",
            "match": "highland_void",
            "align": "base_on_surface",
            "mesh_path": parapet["mesh_path"],
            "material": parapet["material"],
            "sides": ["N"],
            "length_fit": 1.0,
            "thickness_scale": 0.65,
            "z_scale": 0.58,
            "outward_offset": 0.44,
            "cast_shadows": True,
            "receive_shadows": True,
        }
    )

    # Alpine props: glowing Kjerag beacons + warm station hearth stoves + timber barrels
    for r, c in ((7, 3), (7, 10), (0, 4), (0, 9)):
        b.place_prop("s_outworld_baijian_9ed91d0912", r, c, theme="snow46", scale=0.84)
    for r, c in ((7, 6), (7, 7)):
        b.place_prop("s_outworld_stove_bd94a6bbe5", r, c, theme="alpine30", scale=0.85)
    for r, c in ((5, 3), (2, 3), (5, 10), (2, 10)):
        b.place_prop("s_outworld_barrel_78861e3acf", r, c, theme="alpine30", scale=0.72)

    # Keep act14side's snow-covered evergreen backdrop ring AND frame the North horizon with
    # act46side real snow-capped Kjerag mountain peaks (`s_outworld_shan_*`)!
    shan_p = b.get_prop("s_outworld_shan_07fb5d6c25", theme="snow46")
    b.add_backdrop_ring(
        {
            "name": "kjerag_snow_peaks",
            "mesh_path": shan_p["mesh_path"],
            "material": shan_p["material"],
            "align": "top_below_surface",
            "sides": ["N"],
            "distance": 4.8,
            "spacing": 5.2,
            "z_level": -1.8,
            "z_jitter": 0.6,
            "face_inward": True,
            "scale": [0.95, 0.95, 0.95],
            "cast_shadows": False,
            "receive_shadows": True,
        }
    )

    # Crisp arctic lighting calibrated to prevent high-albedo snow clipping (soft highlight knee=1.38)
    (
        b.apply_mood_preset("arctic_snow")
        .apply_shadow_profile("arctic_glacial")
        .set_exposure(1.06)
        .set_albedo_gain(1.05)
        .set_ambient(
            sky=[0.70, 0.82, 0.96],
            equator=[0.56, 0.66, 0.80],
            ground=[0.38, 0.46, 0.58],
        )
        .set_sun(
            euler_deg=[30.0, -44.0, 0.0],
            color=[0.98, 0.96, 0.94],
            intensity=1.12,
            cast_shadows=True,
            shadow_strength=0.46,
        )
        .set_lighting_scales(
            area_scale=0.60,
            point_scale=1.65,
            dir_scale=0.94,
            spec_scale=0.28,
            tonemap_knee=1.38,
        )
        .clear_lights()
        # Warm hearth-fire beacons contrasting vividly against the cool blue snow shadows!
        .add_lamp_at_tile(7, 6.5, color=[1.00, 0.58, 0.18], intensity=3.40, range_=6.8, height=1.7, kind="point", name="north_hearth_fire")
        .add_lamp_at_tile(7, 3, color=[1.00, 0.64, 0.22], intensity=2.60, range_=5.8, height=1.9, kind="point", name="nw_beacon")
        .add_lamp_at_tile(7, 10, color=[1.00, 0.64, 0.22], intensity=2.60, range_=5.8, height=1.9, kind="point", name="ne_beacon")
        .add_lamp_at_tile(0, 4, color=[1.00, 0.62, 0.20], intensity=2.50, range_=5.6, height=1.9, kind="point", name="sw_beacon")
        .add_lamp_at_tile(0, 9, color=[1.00, 0.62, 0.20], intensity=2.50, range_=5.6, height=1.9, kind="point", name="se_beacon")
        # Cool glacial ice-bridge shimmer overhead
        .add_overhead_panel(2, 6, 5, 7, color=[0.56, 0.88, 1.00], intensity=1.15, range_=6.0, height=2.7, name="ice_bridge_fill")
    )
    return b


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export & render Hero Map #5: Glacial Alpine Fortress")
    parser.add_argument("--slot", default="sw_orig3", help="Warm-player slot (default: sw_orig3)")
    parser.add_argument("--export-only", action="store_true", help="Only export & validate bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after render")
    args = parser.parse_args(argv)

    lvl = build_level()
    assert lvl.validate() == [], f"Level validation warnings: {lvl.validate()}"
    builder = build_map(lvl)
    warns = builder.validate(check_files=True)
    assert warns == [], f"Map validation warnings: {warns}"

    builder.export_bundle(BUNDLE_DIR, custom_level=lvl)
    re_warns = CustomMapBuilder.from_config_file(BUNDLE_DIR / "map_config.json").validate(check_files=True)
    assert re_warns == [], f"Exported bundle validation warnings: {re_warns}"
    print(f"Exported verified bundle -> {BUNDLE_DIR} (0 warnings)")

    if args.export_only:
        return 0

    out_png = V2_IMG_DIR / "orig_glacial_fortress.png"
    meta_json = V2_IMG_DIR / "orig_glacial_fortress_meta.json"
    rep = render_custom_map(
        config_path=BUNDLE_DIR / "map_config.json",
        level_path=BUNDLE_DIR / "custom_level.json",
        out_path=out_png,
        meta_out_path=meta_json,
        slot=args.slot,
        step_frames=14,
        keep_warm=args.keep_warm,
    )
    bm = json.loads((BUNDLE_DIR / "bundle_manifest.json").read_text(encoding="utf-8"))
    rep["bundle_manifest"] = bm
    rep["title"] = "Glacial Alpine Fortress & Frozen Lake"
    rep["themes"] = ["act14side", "act46side", "act30side", "act27side:MT_pool_water"]
    meta_json.write_text(json.dumps(rep, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Rendered {out_png} | RGB={rep['rgb_mean']} | errs={rep['runtime']['errors']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
