#!/usr/bin/env python3
"""Hero Original Map #4: Enclosed Sci-Fi Reactor Vault (13x9 Zero-Donor Kitbash).

Stress-tests indoor presentation under ArkCustom/SceneRealtimeLights:
  - 3-theme kitbash: `act25side` (Rhine Lab metallic walkways & glass decking) +
    `main_15-15` (heavy lab floor plates & bulkhead frames) + `main_17-17` (neon conduits & pillars)
  - `apply_shadow_profile("enclosed_interior")` (`cast_from_backdrop=False` to prevent outer
    wall/roof shadow blackouts while keeping crisp contact/macro AO & tile shadows)
  - Dense `add_overhead_panel` ceiling light strips + cyan reactor core & amber containment lamps
  - Zero donor backdrop (`preserve_backdrop=False`), structured `CustomLevelBuilder` (no `from_ascii`)

Outputs:
  - Portable bundle: `ark-battle/exports/custom_map_bundles/indoor_reactor_lab/`
  - Showcase render: `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/orig_indoor_lab.png`
  - Metadata JSON:   `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/orig_indoor_lab_meta.json`
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
ARK_BATTLE_ROOT = REPO_ROOT / "ark-battle"
sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))
sys.path.insert(0, str(ARK_BATTLE_ROOT / "tools"))

from custom_map_kit.builder import CustomMapBuilder  # noqa: E402
from custom_map_kit.level_builder import CustomLevelBuilder  # noqa: E402
from custom_map_kit.render_custom_map import render_custom_map  # noqa: E402

BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/indoor_reactor_lab").resolve()
V2_IMG_DIR = (
    ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview/custom_map_v2/images"
).resolve()


def build_level() -> CustomLevelBuilder:
    """Build a 13x9 symmetrical indoor dual-corridor reactor vault using structured API."""
    lvl = CustomLevelBuilder(
        13,
        9,
        default_tile="tile_empty",
        level_id="Custom/orig_indoor_reactor_lab",
        initial_cost=30,
        life_points=10,
        character_limit=8,
    )

    # Core structural floor deck (11x7 interior inside 13x9 void boundary)
    lvl.fill_rect(1, 1, 7, 11, "tile_wall")

    # North & South main metallic corridors leading from East airlocks to West vault exit
    lvl.fill_rect(6, 2, 6, 11, "tile_road")
    lvl.fill_rect(2, 2, 2, 11, "tile_road")

    # West collector corridor converging onto West defense gate (4, 0)
    lvl.fill_rect(2, 2, 6, 2, "tile_road")
    lvl.fill_rect(4, 0, 4, 2, "tile_road")
    lvl.set_tile(4, 0, "tile_end")

    # East dual airlock spawns
    lvl.set_tile(6, 12, "tile_start")
    lvl.set_tile(2, 12, "tile_start")
    lvl.set_tile(6, 11, "tile_floor")
    lvl.set_tile(2, 11, "tile_floor")

    # Central translucent glass reactor deck bridging North & South corridors
    lvl.fill_rect(3, 5, 5, 7, "tile_floor")
    # Recessed reactor chasm slots flanking the glass bridge for dramatic depth
    lvl.set_tile(4, 4, "tile_empty")
    lvl.set_tile(4, 8, "tile_empty")

    # Elevated observation balconies flanking the reactor chamber
    lvl.fill_rect(7, 3, 7, 9, "tile_wall")
    lvl.fill_rect(1, 3, 1, 9, "tile_wall")
    # Cut outer corners cleanly so the chamber silhouette reads like a sci-fi module
    for r, c in ((1, 1), (1, 11), (7, 1), (7, 11)):
        lvl.set_tile(r, c, "tile_empty")

    # Connect twin corridors cleanly with cross-chamber vertical bypasses
    lvl.fill_rect(3, 9, 5, 9, "tile_road")

    lvl.auto_routes()
    lvl.add_default_wave(enemy_id="enemy_1007_slime", count_per_route=4, pre_delay=1.0, interval=2.2)
    return lvl


def build_map(lvl: CustomLevelBuilder) -> CustomMapBuilder:
    """Kitbash act25side + main_15-15 + main_17-17 with enclosed_interior multi-panel lighting."""
    w, h = lvl.size
    b = (
        CustomMapBuilder.from_theme_pack("act25side", mode="standalone", map_size=(w, h))
        .mount_theme_pack("main_15-15", alias="lab15")
        .mount_theme_pack("main_17-17", alias="proto17")
        .set_void_policy("all_forbidden")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.07, 0.095, 0.13])
    )

    # Floor & highground architecture: solid main_15-15 floor plates on roads,
    # Rhine Lab crisp white-metal highgrounds on walls, translucent Rhine Lab glass on central core!
    b.fill_tile_key("tile_road", brush_ids=["s_playground_low_e4ba4a5fa3"], theme="lab15")
    b.fill_tile_key(
        "tile_wall",
        brush_ids=[
            "s_playground_high_6d2072cd4b",
            "s_playground_high_8973d5ea18",
            "s_playground_high_c1e9d25b1a",
            "s_playground_high_dee23845d8",
        ],
        theme="act25side",
    )
    # Paint the central reactor deck (rows 3..5, cols 5..7) with translucent glass panels
    b.paint_rect(3, 5, 5, 7, brush_id="s_playground_type_0f83299203", theme="act25side")
    b.paint_cells([(4, 6)], brush_id="s_playground_type_e2794ee07e", theme="act25side")

    # Glass containment guardrails around elevated balconies (act25side real trim)
    rail_prop = b.get_prop("s_outworld_outside_81808b45fe", theme="act25side")
    b.add_edge_trim(
        {
            "name": "lab_balcony_trim",
            "match": "highland_outer",
            "align": "base_on_surface",
            "mesh_path": rail_prop["mesh_path"],
            "material": rail_prop["material"],
            "length_fit": 1.0,
            "thickness_scale": 0.9,
            "z_scale": 0.95,
            "outward_offset": 0.46,
            "cast_shadows": False,
            "receive_shadows": True,
        }
    )

    # Architectural props: Protocol Network neon conduit pillars + Rhine Lab consoles + reactor core
    for r, c in ((7, 4), (7, 8), (1, 4), (1, 8)):
        b.place_prop("s_outworld_pillarb_25b04c617e", r, c, theme="proto17", scale=0.78, offset=(0.0, 0.0, 0.0))
    for r, c in ((5, 3), (3, 3)):
        b.place_prop("s_outworld_objecta_edc8f29b05", r, c, theme="proto17", scale=0.76)
    # Central reactor core focal apparatus on the glass deck
    b.place_prop("s_outworld_objectd_6911bdb3f5", 4, 6, theme="proto17", scale=0.88)
    for r, c in ((7, 6), (1, 6)):
        b.place_prop("s_outworld_baijian_1fad49359e", r, c, theme="act25side", scale=0.84)
    for r, c in ((5, 10), (3, 10)):
        b.place_prop("s_outworld_baijian_747e93dfc3", r, c, theme="act25side", scale=0.80)

    # Enclosed interior lighting: crisp metallic ceiling strips + electric cyan core + warm amber airlocks
    (
        b.apply_mood_preset("sci_fi_lab")
        .apply_shadow_profile("enclosed_interior")
        .set_exposure(1.30)
        .set_albedo_gain(1.16)
        .set_ambient(
            sky=[0.60, 0.68, 0.80],
            equator=[0.44, 0.51, 0.62],
            ground=[0.28, 0.33, 0.42],
        )
        .set_sun(
            euler_deg=[24.0, -28.0, 0.0],
            color=[0.90, 0.96, 1.00],
            intensity=0.84,
            cast_shadows=True,
            shadow_strength=0.38,
        )
        .set_lighting_scales(
            area_scale=0.86,
            point_scale=1.95,
            dir_scale=0.90,
            spec_scale=0.52,
            tonemap_knee=1.32,
        )
        .clear_lights()
        # Twin overhead cool-white laboratory ceiling light strips
        .add_overhead_panel(6, 2, 6, 10, color=[0.84, 0.95, 1.00], intensity=2.10, range_=8.0, height=2.7, name="ceiling_north")
        .add_overhead_panel(2, 2, 2, 10, color=[0.84, 0.95, 1.00], intensity=2.10, range_=8.0, height=2.7, name="ceiling_south")
        # Central glowing electric-cyan reactor overhead & intense point bloom
        .add_overhead_panel(3, 5, 5, 7, color=[0.18, 0.86, 1.00], intensity=2.80, range_=7.0, height=2.2, name="reactor_core_panel")
        .add_lamp_at_tile(4, 6, color=[0.14, 0.92, 1.00], intensity=4.50, range_=6.5, height=1.35, kind="point", name="reactor_core_glow")
        # Warm amber containment beacons at East airlocks & West gate
        .add_lamp_at_tile(6, 11, color=[1.00, 0.58, 0.16], intensity=3.80, range_=6.0, height=1.9, kind="point", name="airlock_ne")
        .add_lamp_at_tile(2, 11, color=[1.00, 0.58, 0.16], intensity=3.80, range_=6.0, height=1.9, kind="point", name="airlock_se")
        .add_lamp_at_tile(4, 1, color=[0.22, 0.88, 1.00], intensity=3.40, range_=6.2, height=2.0, kind="point", name="vault_west")
        # Accent spotlights illuminating the N/S console balconies & conduit pillars
        .add_lamp_at_tile(7, 6, color=[0.28, 0.84, 1.00], intensity=2.60, range_=5.5, height=1.7, kind="spot", target_tile=(5, 6), spot_angle=60.0, name="balcony_n_spot")
        .add_lamp_at_tile(1, 6, color=[0.28, 0.84, 1.00], intensity=2.60, range_=5.5, height=1.7, kind="spot", target_tile=(3, 6), spot_angle=60.0, name="balcony_s_spot")
        .add_lamp_at_tile(4, 3, color=[1.00, 0.68, 0.28], intensity=2.40, range_=4.8, height=1.6, kind="point", name="west_conduit_warm")
    )
    return b


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export & render Hero Map #4: Enclosed Sci-Fi Reactor Vault")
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

    out_png = V2_IMG_DIR / "orig_indoor_lab.png"
    meta_json = V2_IMG_DIR / "orig_indoor_lab_meta.json"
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
    rep["title"] = "Enclosed Sci-Fi Reactor Vault"
    rep["themes"] = ["act25side", "main_15-15", "main_17-17"]
    meta_json.write_text(json.dumps(rep, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Rendered {out_png} | RGB={rep['rgb_mean']} | errs={rep['runtime']['errors']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
