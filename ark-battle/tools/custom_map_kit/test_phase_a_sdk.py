#!/usr/bin/env python3
"""Comprehensive Unit & Integration Test Suite for Phase A Custom Map Creator SDK.

Verifies:
  1. 121 Canonical Official Theme IDs & 4 Shadow Profiles (`official_theme_registry` + `theme_lighting_presets`)
  2. All 121 standalone Theme Packs v2 (`from_theme_pack(cid).validate(check_files=True) == []`)
  3. Cross-theme kitbashing (`mount_theme_pack`, `list_brushes`, `list_props`, `brush_cell`,
     `paint_rect`, `paint_cells`, `fill_tile_key`, `place_prop`, `add_lamp_at_tile`,
     `add_overhead_panel`, `add_water_region`, `apply_shadow_profile`)
  4. Upgraded `validate(check_files=...)` lint detection (grazing sun, area overlap, missing files, transparent tiles)
  5. `CustomLevelBuilder` (ASCII + programmatic W x H grids, inverted `mapData.map`, BFS waypoints, waves)
  6. Portable `export_bundle(...)` (relative paths, cross-theme asset copying & collision disambiguation)
  7. 100% backward compatibility with legacy 2-arg `from_theme_pack` and `run_all_themes_v2.py --all --dry-run`

Never writes to `/tmp`; temporary test artifacts live under `ark-battle/state/tmp_qa/test_phase_a_sdk/`
and are always cleaned up in `finally:`.
"""
from __future__ import annotations

import argparse
import json
import math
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

from custom_map_kit.builder import (  # noqa: E402
    DEFAULT_SCENE_PACKS_ROOT,
    DEFAULT_THEME_PACKS_ROOT,
    LIGHT_TYPE_AREA,
    LIGHT_TYPE_POINT,
    LIGHT_TYPE_SPOT,
    WATER_PRESETS,
    CustomMapBuilder,
    cross3,
    dot3,
    get_theme_mechanics,
    list_theme_mechanics,
)
from custom_map_kit.level_builder import CustomLevelBuilder  # noqa: E402
from theme_adapters.theme_lighting_presets import (  # noqa: E402
    build_theme_lighting,
    get_theme_adapter,
    reload_theme_adapters,
)

TMP_TEST_ROOT = (ARK_BATTLE_ROOT / "state/tmp_qa/test_phase_a_sdk").resolve()


def _make_synthetic_pack(
    root: Path,
    canonical_id: str,
    *,
    legacy_tag: str,
    with_transparent: bool = False,
    with_water: bool = False,
    shared_tex_name: str = "TX_shared.png",
    mechanics_preset: dict[str, Any] | None = None,
) -> Path:
    pack_dir = root / canonical_id
    for sub in ("catalogs", "tiles", "props", "textures"):
        (pack_dir / sub).mkdir(parents=True, exist_ok=True)

    # Minimal stub files for check_files=True & export_bundle testing
    (pack_dir / "textures" / shared_tex_name).write_bytes(f"PNG_STUB_{canonical_id}".encode("utf-8"))
    (pack_dir / "textures" / f"TX_{canonical_id}_N.png").write_bytes(b"NORMAL_STUB")
    (pack_dir / "tiles" / f"{canonical_id}_road.arkm").write_bytes(b"ARKM_ROAD")
    (pack_dir / "tiles" / f"{canonical_id}_wall.arkm").write_bytes(b"ARKM_WALL")
    (pack_dir / "props" / f"{canonical_id}_lamp.arkm").write_bytes(b"ARKM_PROP")

    mat_opaque = {
        "texture_path": f"textures/{shared_tex_name}",
        "normal_path": f"textures/TX_{canonical_id}_N.png",
        "blend_mode": "opaque",
        "glossiness": 0.3,
    }
    brushes: list[dict[str, Any]] = [
        {
            "brush_id": f"{canonical_id}_road_01",
            "role": "road",
            "roles": ["road", "floor"],
            "mesh_path": f"tiles/{canonical_id}_road.arkm",
            "material": mat_opaque,
            "size": [1.0, 1.0, 0.05],
            "typical_z_offset": 0.02,
            "blend_mode": "opaque",
            "uses": 10,
            "sample_go": "S_road_01",
        },
        {
            "brush_id": f"{canonical_id}_wall_01",
            "role": "highland",
            "roles": ["highland", "wall"],
            "mesh_path": f"tiles/{canonical_id}_wall.arkm",
            "material": mat_opaque,
            "size": [1.0, 1.0, 0.45],
            "typical_z_offset": 0.0,
            "blend_mode": "opaque",
            "uses": 8,
            "sample_go": "S_wall_01",
        },
    ]
    if with_transparent:
        (pack_dir / "tiles" / f"{canonical_id}_glass.arkm").write_bytes(b"ARKM_GLASS")
        brushes.append(
            {
                "brush_id": f"{canonical_id}_glass_01",
                "role": "glass",
                "roles": ["glass", "road"],
                "mesh_path": f"tiles/{canonical_id}_glass.arkm",
                "material": {
                    "texture_path": f"textures/{shared_tex_name}",
                    "blend_mode": "transparent",
                    "render_queue": 3000,
                    "alpha": 0.65,
                    "glossiness": 0.85,
                },
                "size": [1.0, 1.0, 0.06],
                "typical_z_offset": 0.02,
                "blend_mode": "transparent",
                "uses": 4,
                "sample_go": "S_glass_01",
            }
        )

    props = [
        {
            "prop_id": f"{canonical_id}_lantern_01",
            "role": "light_fixture",
            "mesh_path": f"props/{canonical_id}_lamp.arkm",
            "material": mat_opaque,
            "size": [0.4, 0.4, 1.6],
            "default_align": "base_on_surface",
            "blend_mode": "opaque",
            "uses": 6,
        }
    ]

    manifest = {
        "schema_version": 2,
        "canonical_id": canonical_id,
        "series_id": canonical_id,
        "stage_id": f"{canonical_id}_01",
        "official_code": canonical_id.upper(),
        "official_name": canonical_id,
        "activity_name": canonical_id,
        "legacy_tag": legacy_tag,
        "theme_label": f"map_{canonical_id}",
        "source_mode": "standard",
        "capabilities": {
            "has_water": with_water,
            "has_transparent": with_transparent,
            "has_cutout": False,
            "has_pbr_normal": True,
            "has_pbr_metallic": False,
            "has_pbr_emission": False,
            "raw_local_light_count": 2,
        },
        "stats": {
            "brushes": len(brushes),
            "props": len(props),
            "textures": 2,
            "tile_key_styles": 2,
        },
    }
    defaults: dict[str, Any] = {
        "surfaces": {
            "highland_top": mat_opaque,
            "highland_forbidden": mat_opaque,
            "highland_cliff": mat_opaque,
            "lowland_road": mat_opaque,
            "lowland_floor": mat_opaque,
            "outer_skirt": mat_opaque,
            "pit": mat_opaque,
        },
        "tile_key_styles": {
            "tile_road": {
                "hide_base_surface": True,
                "mesh_variants": [
                    {
                        "mesh_path": f"tiles/{canonical_id}_road.arkm",
                        "material": mat_opaque,
                        "xy_fit": 0.0,
                        "z_scale": 1.0,
                        "z_offset": 0.02,
                        "cast_shadows": True,
                    }
                ],
            }
        },
        "edge_trims": [],
        "under_supports": [],
        "backdrop_ring": [],
        "water_preset": (
            {
                "preset_name": "clear_turquoise",
                "surface": {
                    "texture_path": f"textures/{shared_tex_name}",
                    "tint": [0.20, 0.72, 0.80],
                    "blend_mode": "transparent",
                    "render_queue": 3000,
                    "alpha": 0.72,
                    "glossiness": 0.88,
                },
                "basin": mat_opaque,
                "surface_z": 0.14,
                "basin_depth": 0.55,
                "rebind_host_water_effect": False,
                "is_planar_mirror": False,
            }
            if with_water
            else None
        ),
        "fallback_bg_color": [0.10, 0.12, 0.16],
        "void_policy": "auto_outer_forbidden",
        "preserve_backdrop": False,
        "preserve_animated_props": False,
    }
    lighting_preset = {
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.05,
        "ambient": {
            "sky": [0.68, 0.75, 0.88],
            "equator": [0.55, 0.60, 0.70],
            "ground": [0.36, 0.40, 0.48],
        },
        "sun": {
            "euler_deg": [26.0, -32.0, 0.0],
            "color": [1.0, 0.96, 0.90],
            "intensity": 1.05,
            "cast_shadows": True,
            "shadow_strength": 0.52,
        },
        "fill_light": {
            "euler_deg": [-32.0, 28.0, 0.0],
            "color": [0.7, 0.85, 1.0],
            "intensity": 0.0,
            "cast_shadows": False,
            "shadow_strength": 0.0,
        },
        "shadows": {
            "high_quality": True,
            "shadow_distance": 65.0,
            "cast_from_backdrop": True,
            "pcf_radius": 1.4,
            "shadow_ambient": 0.40,
            "shadow_tint": [0.76, 0.82, 0.96],
            "contact_ao": 0.38,
            "macro_ao": 0.24,
            "local_occlusion": 0.55,
            "heightfield_enabled": True,
        },
        "area_scale": 0.55,
        "point_scale": 0.90,
        "dir_scale": 0.95,
        "spec_scale": 0.28,
        "tonemap_knee": 1.24,
        "local_lights": [],
        "donor_local_lights_sample": [
            {
                "type": 2,
                "pos": [0.0, 0.0, -2.0],
                "color": [1.0, 0.85, 0.6],
                "intensity": 2.0,
                "range": 7.0,
                "right": [1.0, 0.0, 0.0],
                "up": [0.0, 1.0, 0.0],
                "forward": [0.0, 0.0, 1.0],
                "area_size": [1.0, 1.0],
                "spot_angle": 45.0,
            }
        ],
    }

    (pack_dir / "pack_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (pack_dir / "defaults.json").write_text(json.dumps(defaults, indent=2), encoding="utf-8")
    (pack_dir / "lighting_preset.json").write_text(json.dumps(lighting_preset, indent=2), encoding="utf-8")
    if mechanics_preset is not None:
        (pack_dir / "mechanics_preset.json").write_text(
            json.dumps(mechanics_preset, indent=2), encoding="utf-8"
        )
    (pack_dir / "catalogs" / "brushes.json").write_text(json.dumps(brushes, indent=2), encoding="utf-8")
    (pack_dir / "catalogs" / "props.json").write_text(json.dumps(props, indent=2), encoding="utf-8")
    (pack_dir / "catalogs" / "decals.json").write_text("[]\n", encoding="utf-8")
    return pack_dir


def test_level_builder() -> None:
    # 1. Structured creator API (fill_rect, set_tile, set_functional_tile, link_portal_pair, add_trap)
    lvl_s = CustomLevelBuilder(12, 8, default_tile="tile_empty", initial_cost=35, life_points=10, character_limit=8)
    lvl_s.fill_rect(1, 1, 6, 10, "tile_wall")
    lvl_s.fill_rect(5, 0, 5, 4, "tile_road")
    lvl_s.fill_rect(2, 7, 2, 11, "tile_road")
    lvl_s.set_tile(2, 11, "tile_start")
    lvl_s.set_tile(5, 0, "tile_end")
    # Functional A-class & B-class tiles
    lvl_s.set_functional_tile(5, 2, "tile_healing")
    lvl_s.set_functional_tile(2, 9, "tile_infection")
    lvl_s.set_functional_tile(2, 8, "tile_volcano")
    lvl_s.set_functional_tile(3, 8, "tile_defup")
    lvl_s.set_functional_tile(5, 3, "tile_icestr")
    lvl_s.set_functional_tile(6, 3, "tile_reed")
    lvl_s.set_functional_tile(4, 5, "tile_hole")
    # Linked portal bridges across disconnected halves!
    lvl_s.link_portal_pair((2, 7), (5, 4), wait_time=0.5)
    # D-class official trap
    lvl_s.add_trap("trap_001_crate", 5, 1, direction="LEFT", extra_bb={"hp": 2500})

    assert lvl_s.get_tile(5, 2)["blackboard"][0]["key"] == "HP_RECOVERY_PER_SEC_BY_MAX_HP_RATIO"
    assert lvl_s.get_tile(3, 8)["heightType"] == 1 and lvl_s.get_tile(3, 8)["buildableType"] == 2
    lvl_s.auto_routes().add_default_wave()
    assert lvl_s.validate() == [], f"Structured level warnings: {lvl_s.validate()}"
    s_doc = lvl_s.to_level_dict()
    assert len(s_doc["routes"]) == 1
    cp_types = [cp["type"] for cp in s_doc["routes"][0]["checkpoints"]]
    assert 5 in cp_types and 6 in cp_types, f"Expected portal DISAPPEAR(5)/APPEAR(6) checkpoints, got {cp_types}"
    assert len(s_doc["predefines"]["tokenInsts"]) == 1
    assert s_doc["predefines"]["tokenInsts"][0]["direction"] == 3  # LEFT
    assert s_doc["predefines"]["tokenInsts"][0]["inst"]["characterKey"] == "trap_001_crate"

    # 2. from_matrix(tile_rows)
    mat_lvl = CustomLevelBuilder.from_matrix(
        [
            ["tile_forbidden", "tile_wall", "tile_wall", "tile_forbidden"],
            ["tile_end", "tile_healing", "tile_road", "tile_start"],
            ["tile_forbidden", "tile_defup", "tile_wall", "tile_forbidden"],
        ]
    )
    assert mat_lvl.size == (4, 3)
    assert mat_lvl.get_tile(1, 0)["tileKey"] == "tile_end"
    assert mat_lvl.get_tile(1, 1)["tileKey"] == "tile_healing"
    assert mat_lvl.get_tile(0, 1)["tileKey"] == "tile_defup"
    mat_doc = mat_lvl.to_level_dict()
    assert len(mat_doc["routes"]) == 1 and len(mat_doc["waves"]) == 1

    # 3. from_stage(stage_id) — real official Arknights stage decoding & remixing
    st_lvl = CustomLevelBuilder.from_stage("main_01-07")
    assert st_lvl.size == (11, 7), f"Expected main_01-07 11x7, got {st_lvl.size}"
    assert len(st_lvl.find_tiles("tile_start")) == 3
    assert len(st_lvl.find_tiles("tile_end")) == 1
    assert st_lvl.validate() == [], f"from_stage('main_01-07') warnings: {st_lvl.validate()}"
    st_lvl.set_functional_tile(3, 5, "tile_healing").add_trap("trap_001_crate", 3, 6, direction="RIGHT")
    st_doc = st_lvl.to_level_dict()
    assert len(st_doc["predefines"]["tokenInsts"]) >= 2

    ga2_lvl = CustomLevelBuilder.from_stage("GA-2")
    assert ga2_lvl.size == (11, 7)

    # 4. Backward-compatible from_ascii test helper
    ascii_skybridge = """
    ____________
    _#..####..#_
    E...____...S
    _#.######.#_
    _#..####..#_
    E...____...S
    _#..####..#_
    ____________
    """
    lvl_b = CustomLevelBuilder.from_ascii(
        ascii_skybridge,
        initial_cost=30,
        life_points=12,
        character_limit=9,
    )
    assert lvl_b.size == (12, 8), f"expected (12, 8), got {lvl_b.size}"
    assert lvl_b.get_tile(5, 0)["tileKey"] == "tile_end"
    assert lvl_b.get_tile(5, 11)["tileKey"] == "tile_start"
    assert lvl_b.get_tile(2, 0)["tileKey"] == "tile_end"
    assert lvl_b.get_tile(2, 11)["tileKey"] == "tile_start"
    assert lvl_b.get_tile(7, 0)["tileKey"] == "tile_empty"

    lvl_b.fill_rect(5, 3, 5, 8, "tile_road")
    lvl_b.fill_rect(2, 3, 2, 8, "tile_road")
    lvl_b.auto_routes()
    lvl_b.add_default_wave(enemy_id="enemy_1007_slime", count_per_route=3)

    warns = lvl_b.validate()
    assert warns == [], f"Unexpected level warnings: {warns}"

    doc = lvl_b.to_level_dict()
    assert doc["options"]["initialCost"] == 30
    assert doc["options"]["maxLifePoint"] == 12
    assert doc["options"]["characterLimit"] == 9
    assert len(doc["mapData"]["map"]) == 8
    assert len(doc["mapData"]["map"][0]) == 12
    assert len(doc["mapData"]["tiles"]) == 96
    assert doc["mapData"]["map"][0][0] == 7 * 12 + 0
    assert doc["mapData"]["map"][7][0] == 0
    assert len(doc["routes"]) == 2
    assert len(doc["enemyDbRefs"]) == 1 and doc["enemyDbRefs"][0]["id"] == "enemy_1007_slime"
    assert len(doc["waves"]) == 1 and len(doc["waves"][0]["fragments"][0]["actions"]) == 2

    # Unreachable ground route must raise ValueError cleanly
    blocked = CustomLevelBuilder.from_ascii(["E.#.S", "#####"])
    try:
        blocked.auto_routes()
        raise AssertionError("Expected ValueError for unreachable route")
    except ValueError:
        pass

    canal = CustomLevelBuilder.from_ascii(
        """
        XXXXXXXXXXX
        X##.....##X
        E..~~~~~..S
        X..~~~~~..X
        X..wwwww..X
        X##.....##X
        XXXXXXXXXXX
        """
    )
    assert canal.size == (11, 7)
    canal_doc = canal.to_level_dict(ensure_playable=True)
    assert len(canal_doc["routes"]) == 1
    assert len(canal_doc["routes"][0]["checkpoints"]) >= 2
    assert len(canal_doc["waves"]) == 1

    # 5. SDK-1 Full LevelData passthrough (env_systems, globalBuffs, runes, tags, blockEdges,
    #    configBlackBoard, wave actions, branches, operaConfig, auto enemyDbRefs, Tier 0-2 tiles)
    sdk1 = (
        CustomLevelBuilder(12, 8, default_tile="tile_wall")
        .fill_rect(3, 1, 3, 10, "tile_road")
        .set_tile(3, 10, "tile_start")
        .set_tile(3, 1, "tile_end")
        .set_functional_tile(3, 5, "tile_balloon")
        .set_functional_tile(3, 6, "tile_balloon_fbd")
        .set_functional_tile(3, 4, "tile_grvtybtn")
        .set_functional_tile(3, 7, "tile_pollution_road")
        .set_functional_tile(3, 8, "tile_woodrd")
        .set_functional_tile(3, 3, "tile_stairs")
        .set_functional_tile(3, 2, "tile_passable_wall")
        .set_functional_tile(4, 5, "tile_trench")
        .set_functional_tile(4, 6, "tile_act56side_dream_road")
        .set_functional_tile(5, 6, "tile_act56side_dream_wall")
        .set_functional_tile(4, 7, "tile_character")
        .set_functional_tile(4, 4, "tile_defbreak")
        .set_functional_tile(4, 3, "tile_speedup")
        .add_env_system("env_038_act47side", blackboard={"floating_height": 0.4})
        .add_env_system("env_038_act47side", blackboard={"extra_flag": 1.0})  # merges into same env_system
        .add_env_system("env_006_act25side_extra")
        .add_global_buff("night_map_default")
        .add_global_buff("character_in_magiccircuit_env", via_rune=True, blackboard={"sp_recover_ratio": 0.5})
        .add_rune("global_lifepoint", blackboard={"value": 5.0})
        .add_rune("enemy_attribute_mul", blackboard={"atk": 1.2}, optional=True, optional_group="sixstar")
        .set_map_tags(["NIGHT", "water"])
        .add_map_tag("MAGICCIRCUIT")
        .add_block_edge(3, 4, "LEFT")
        .set_config_blackboard("enable_war_fog", 1.0)
        .set_config_blackboard("rect_1", "(0,0),(2,2)")
        .add_token_card("trap_140_dhsb", initial_cnt=3)
        .auto_routes()
        .add_wave_action("SPAWN", key="enemy_10153_nsblon", route_index=0, pre_delay=2.0, count=2)
        .add_wave_action("ACTIVATE_PREDEFINED", key="trap_121_gractrl#1", pre_delay=4.0)
        .add_wave_action("PLAY_OPERA", key="fire_effect", pre_delay=6.0)
        .add_branch(
            "branch_balloon_reinforce",
            [
                {
                    "preDelay": 1.0,
                    "actions": [
                        {"actionType": "SPAWN", "key": "enemy_10150_nsheat", "routeIndex": 0, "count": 1}
                    ],
                }
            ],
        )
        .set_opera_config("level_act46side_test")
        .set_camera_plugin("common_camera_move_plugin")
    )
    assert sdk1.get_tile(3, 5)["buildableType"] == 3  # tile_balloon ALL buildable
    assert sdk1.get_tile(3, 6)["buildableType"] == 0  # tile_balloon_fbd NONE buildable
    assert sdk1.validate() == [], f"SDK-1 level warnings: {sdk1.validate()}"
    sdk1_doc = sdk1.to_level_dict()
    assert sdk1_doc["mapData"]["tags"] == ["night", "water", "magiccircuit"]
    assert sdk1_doc["mapData"]["blockEdges"] == [{"pos": {"row": 3, "col": 4}, "direction": 3, "blockMask": 1}]
    assert sdk1_doc["globalBuffs"][0]["prefabKey"] == "night_map_default"
    env_runes = [r for r in sdk1_doc["runes"] if r["key"] == "env_system_new"]
    assert len(env_runes) == 2
    assert env_runes[0]["difficultyMask"] == 15 and env_runes[0]["professionMask"] == 1023 and env_runes[0]["buildableMask"] == 3
    assert env_runes[0]["blackboard"][0] == {"key": "key", "value": 0.0, "valueStr": "env_038_act47side"}
    env0_bb_keys = {item["key"] for item in env_runes[0]["blackboard"]}
    assert {"key", "floating_height", "extra_flag"}.issubset(env0_bb_keys)
    assert "sixstar" in sdk1_doc["optionalRunes"]
    cbb = {x["key"]: x for x in sdk1_doc["options"]["configBlackBoard"]}
    assert cbb["enable_war_fog"]["value"] == 1.0 and cbb["rect_1"]["valueStr"] == "(0,0),(2,2)"
    ref_ids = {r["id"] for r in sdk1_doc["enemyDbRefs"]}
    assert {"enemy_10153_nsblon", "enemy_10150_nsheat"}.issubset(ref_ids), f"Auto enemyDbRefs missing IDs: {ref_ids}"
    assert sdk1_doc["operaConfig"] == "level_act46side_test"
    assert sdk1_doc["cameraPlugin"] == "common_camera_move_plugin"
    assert len(sdk1_doc["predefines"]["tokenCards"]) == 1

    # 6. Verify upgraded from_stage() preserves official mechanics (tags, globalBuffs, runes, blockEdges, branches, opera)
    st_night = CustomLevelBuilder.from_stage("act13side_01")
    st_night_doc = st_night.to_level_dict(ensure_playable=False)
    assert "night" in (st_night_doc["mapData"]["tags"] or []), f"Expected night tag on act13side_01"
    assert any(gb.get("prefabKey") == "night_map_default" for gb in (st_night_doc["globalBuffs"] or []))

    st_shu = CustomLevelBuilder.from_stage("act31side_08")
    st_shu_doc = st_shu.to_level_dict(ensure_playable=False)
    assert any(r.get("key") == "env_system_new" for r in (st_shu_doc["runes"] or []))
    assert st_shu_doc["branches"] and len(st_shu_doc["branches"]) >= 1

    st_wb = CustomLevelBuilder.from_stage("act23side_01")
    assert st_wb.to_level_dict(ensure_playable=False)["mapData"]["blockEdges"], "Expected blockEdges on act23side_01"

    st_46 = CustomLevelBuilder.from_stage("act46side_08")
    st_46_doc = st_46.to_level_dict(ensure_playable=False)
    assert st_46_doc["operaConfig"] and st_46_doc["options"]["configBlackBoard"]
    print("  [PASS] CustomLevelBuilder (SDK-1 full passthrough, auto enemyDbRefs, from_stage mechanics, portals, traps, BFS)")


def test_sdk_kitbash_and_bundle(tmp_root: Path) -> None:
    synth_packs = tmp_root / "synth_packs"
    _make_synthetic_pack(
        synth_packs,
        "pack_alpha",
        legacy_tag="alpha",
        with_transparent=False,
        with_water=False,
        mechanics_preset={
            "schema_version": 2,
            "canonical_id": "pack_alpha",
            "tier": 1,
            "summary": "Buoyancy floating platforms",
            "env_systems": [{"prefab_key": "env_038_act47side", "blackboard": []}],
            "global_buffs": [],
            "extra_runes": [],
            "map_tags": [],
            "config_blackboard": {"balloon_test": 1.0},
            "requires_per_cell_ground_graphics": True,
            "requires_dynamic_highlight_camera": False,
            "highlight_camera_mode": "none",
            "functional_tile_keys": ["tile_balloon", "tile_balloon_fbd"],
            "recommended_traps": [],
            "recommended_enemies": ["enemy_10153_nsblon"],
            "tile_visual_overrides": {},
        },
    )
    _make_synthetic_pack(
        synth_packs,
        "pack_beta",
        legacy_tag="beta",
        with_transparent=True,
        with_water=True,
        mechanics_preset={
            "schema_version": 2,
            "canonical_id": "pack_beta",
            "tier": 1,
            "summary": "Lonetrail gravity",
            "env_systems": [{"prefab_key": "env_006_act25side_extra", "blackboard": []}],
            "global_buffs": [],
            "extra_runes": [],
            "map_tags": ["act25side_extra"],
            "config_blackboard": {},
            "requires_per_cell_ground_graphics": False,
            "requires_dynamic_highlight_camera": False,
            "highlight_camera_mode": "none",
            "functional_tile_keys": ["tile_grvtybtn"],
            "recommended_traps": ["trap_121_gractrl"],
            "recommended_enemies": [],
            "tile_visual_overrides": {},
        },
    )
    _make_synthetic_pack(
        synth_packs,
        "pack_night",
        legacy_tag="night_t",
        mechanics_preset={
            "schema_version": 2,
            "canonical_id": "pack_night",
            "tier": 2,
            "summary": "Night vision",
            "env_systems": [],
            "global_buffs": [{"prefab_key": "night_map_default", "blackboard": []}],
            "extra_runes": [],
            "map_tags": ["NIGHT"],
            "config_blackboard": {},
            "requires_per_cell_ground_graphics": False,
            "requires_dynamic_highlight_camera": True,
            "highlight_camera_mode": "night",
            "functional_tile_keys": [],
            "recommended_traps": [],
            "recommended_enemies": [],
            "tile_visual_overrides": {},
        },
    )
    _make_synthetic_pack(
        synth_packs,
        "pack_pollute",
        legacy_tag="pollute_t",
        mechanics_preset={
            "schema_version": 2,
            "canonical_id": "pack_pollute",
            "tier": 2,
            "summary": "Cropland pollution",
            "env_systems": [{"prefab_key": "env_010_act31side_pollute", "blackboard": [{"key": "init_pollut_value", "value": 0.0, "valueStr": "2,2:100"}]}],
            "global_buffs": [],
            "extra_runes": [],
            "map_tags": [],
            "config_blackboard": {},
            "requires_per_cell_ground_graphics": False,
            "requires_dynamic_highlight_camera": True,
            "highlight_camera_mode": "pollute",
            "functional_tile_keys": ["tile_pollution_road"],
            "recommended_traps": ["trap_140_dhsb"],
            "recommended_enemies": [],
            "tile_visual_overrides": {},
        },
    )

    b = CustomMapBuilder.from_theme_pack(
        "pack_alpha",
        theme_packs_root=synth_packs,
        map_size=(12, 8),
    )
    assert b.to_config()["preserve_backdrop"] is False
    assert b.to_config()["void_policy"] == "auto_outer_forbidden"
    assert b.to_config()["lighting"]["local_lights"] == []
    assert "donor_local_lights_sample" not in b.to_config()["lighting"]
    assert b.validate(check_files=True) == []

    # Cross-theme mount + alias + catalog queries
    b.mount_theme_pack("pack_beta", alias="ice_beta", theme_packs_root=synth_packs)
    alpha_brushes = b.list_brushes(theme="pack_alpha", role="road")
    beta_glass = b.list_brushes(theme="ice_beta", role="glass")
    beta_props = b.list_props(theme="ice_beta", role="light_fixture")
    assert len(alpha_brushes) == 1 and not Path(alpha_brushes[0]["mesh_path"]).is_absolute()
    assert len(beta_glass) == 1 and Path(beta_glass[0]["mesh_path"]).is_absolute()
    assert len(beta_props) == 1 and Path(beta_props[0]["mesh_path"]).is_absolute()

    # Tier 1 creator operations
    b.apply_shadow_profile("night_lantern")
    assert b.to_config()["lighting"]["sun"]["shadow_strength"] == 0.34
    assert b.to_config()["lighting"]["shadows"]["shadow_ambient"] == 0.34

    b.apply_shadow_profile("enclosed_interior")
    assert b.to_config()["lighting"]["shadows"]["cast_from_backdrop"] is False

    b.set_albedo_gain(1.08).set_backdrop_color([0.05, 0.07, 0.12])
    b.set_preserve_backdrop(False, preserve_animated_props=False)

    # Painting cells with primary and cross-theme transparent glass brush
    b.paint_rect(2, 3, 2, 5, brush_id="pack_beta_glass_01", theme="ice_beta")
    b.paint_cells([(5, 3), (5, 4)], brush_id="pack_alpha_road_01")
    b.fill_tile_key("tile_wall", brush_ids=["pack_alpha_wall_01", ("ice_beta", "pack_beta_wall_01")])
    b.place_prop("pack_beta_lantern_01", 3, 4, theme="ice_beta", scale=1.2)
    b.add_under_support({"name": "pier", "mesh_path": beta_props[0]["mesh_path"], "material": beta_props[0]["material"]})
    b.add_backdrop_ring({"name": "ring", "mesh_path": beta_props[0]["mesh_path"], "material": beta_props[0]["material"]})
    assert len(b.to_config()["backdrop_ring"]) == 1
    b.clear_backdrop_ring()
    assert b.to_config()["backdrop_ring"] == []

    # Tile-coordinate lighting helpers (-Z up + orthonormal basis)
    b.add_lamp_at_tile(3, 4, color=[1.0, 0.78, 0.42], intensity=2.2, range_=7.0, height=2.4, kind="point", name="lantern_a")
    b.add_lamp_at_tile(
        4,
        8,
        color=[0.4, 0.85, 1.0],
        intensity=3.0,
        range_=9.0,
        height=3.0,
        kind="spot",
        target_tile=(2, 6),
        spot_angle=50.0,
        name="spot_b",
    )
    b.add_overhead_panel(2, 3, 5, 8, color=[0.85, 0.90, 1.0], intensity=1.4, range_=9.0, height=3.2, pad=0.5, name="panel_c")

    lights = b.to_config()["lighting"]["local_lights"]
    assert len(lights) == 3
    assert lights[0]["type"] == LIGHT_TYPE_POINT and lights[0]["pos"][2] == -2.4
    assert lights[1]["type"] == LIGHT_TYPE_SPOT and lights[1]["forward"][2] > 0.0
    assert lights[2]["type"] == LIGHT_TYPE_AREA and lights[2]["area_size"] == [7.0, 5.0]
    assert abs(dot3(cross3(lights[2]["right"], lights[2]["up"]), lights[2]["forward"]) - 1.0) < 1e-4

    # All 5 built-in standalone water presets + theme water preset
    for p_name in WATER_PRESETS:
        wb = b.clone().add_water_region(1, 2, 3, 5, preset=p_name)
        wl = wb.to_config()["water_layers"][-1]
        assert wl["rebind_host_water_effect"] is False
        assert wl["mode"] == "region_bounds"
        assert wl["region_xy"] == [-4.0, -3.0, 0.0, 0.0]
        assert not wl["surface"].get("allow_null_main_tex"), f"{p_name} must omit allow_null_main_tex for C++ PBR water"
        assert not wl["basin"].get("allow_null_main_tex"), f"{p_name} basin must omit allow_null_main_tex for C++ riverbed"
        assert wl["surface"].get("render_queue") == 2960
        assert wb.validate(check_files=True) == []

    # Also test theme water preset without texture_path (must strip inherited allow_null_main_tex)
    b_wtheme = CustomMapBuilder.from_theme_pack("pack_alpha", theme_packs_root=synth_packs, map_size=(12, 8))
    b_wtheme.add_water_region(1, 2, 3, 5, preset="clear_turquoise")
    wl_wt = b_wtheme.to_config()["water_layers"][-1]
    assert not wl_wt["surface"].get("allow_null_main_tex")
    assert wl_wt["surface"].get("render_queue") == 2960

    b.add_water_region(1, 2, 3, 5, preset="clear_turquoise", theme="ice_beta", surface_z=0.16, basin_depth=0.60)
    assert b.validate(check_files=True) == []

    # Export portable bundle (verifying collision-safe dedup of TX_shared.png across alpha & beta!)
    lvl = CustomLevelBuilder.from_ascii(
        [
            "XXXXXXXXXXXX",
            "X##......##X",
            "E..........S",
            "X##......##X",
            "X##......##X",
            "E..........S",
            "X##......##X",
            "XXXXXXXXXXXX",
        ]
    )
    bundle_dir = tmp_root / "exported_bundle"
    b.export_bundle(bundle_dir, custom_level=lvl)
    assert (bundle_dir / "map_config.json").is_file()
    assert (bundle_dir / "custom_level.json").is_file()
    assert (bundle_dir / "bundle_manifest.json").is_file()

    # Verify BOTH colliding TX_shared.png files were copied cleanly without overwriting each other!
    tex_files = list((bundle_dir / "textures").glob("*TX_shared.png"))
    assert len(tex_files) == 2, f"Expected 2 disambiguated TX_shared.png copies, got {tex_files}"

    # Verify exported bundle has zero absolute paths (except asset_root) and validates cleanly
    reloaded = CustomMapBuilder.from_config_file(bundle_dir / "map_config.json")
    reloaded_cfg = reloaded.to_config()
    for ov in reloaded_cfg.get("cell_overrides", []):
        mp = (ov.get("mesh") or {}).get("mesh_path", "")
        assert not Path(mp).is_absolute(), f"Expected relative mesh_path in exported bundle, got {mp}"
    warns = reloaded.validate(check_files=True)
    assert warns == [], f"Exported bundle validate(check_files=True) warnings: {warns}"
    # Also test synthetic official water catalog + _common_functional two-tier fallback!
    fake_ab_dir = tmp_root / "game" / "Arknights" / "Arknights_Data" / "StreamingAssets" / "AB" / "Windows"
    fake_ab_dir.mkdir(parents=True, exist_ok=True)
    water_ab = fake_ab_dir / "pack_beta_water.ab"
    dep_ab = fake_ab_dir / "pack_beta_dep.ab"
    water_ab.write_bytes(b"FAKE_WATER_AB")
    dep_ab.write_bytes(b"FAKE_DEP_AB")

    water_entry = {
        "water_id": "MT_Beta_water",
        "canonical_theme_id": "pack_beta",
        "bundle_rel": "pack_beta_water.ab",
        "bundle_path": str(water_ab),
        "dep_bundles": [str(dep_ab)],
        "asset_name": "assets/torappu/dynamicassets/arts/maps/pack_beta/mt_beta_water.mat",
        "water_family": "planar_mirror",
        "attach_water_effect": True,
        "spine_intersect": True,
        "spine_intersect_mode": "water",
        "spine_intersect_scope": "global",
        "spine_tint_color": [0.0, 0.5431, 0.7721, 0.547],
        "spine_height_tweak": 0.8,
        "spine_height_offset": 0.0,
        "distort_enable": True,
        "default_colors": {"_ShallowWaterColor": [0.2, 0.7, 0.8, 1.0]},
        "default_floats": {"_BumpScale": 1.0},
    }
    (synth_packs / "pack_beta" / "catalogs" / "waters.json").write_text(
        json.dumps([water_entry], indent=2), encoding="utf-8"
    )
    (synth_packs / "_water_catalog.json").write_text(
        json.dumps({"waters": [water_entry]}, indent=2), encoding="utf-8"
    )

    # Synthetic _common_functional pack with verbatim overlay_mesh + legacy decal + keep_theme_base_tile + overlay_prop offset
    func_dir = synth_packs / "_common_functional"
    (func_dir / "tiles").mkdir(parents=True, exist_ok=True)
    (func_dir / "props").mkdir(parents=True, exist_ok=True)
    (func_dir / "textures").mkdir(parents=True, exist_ok=True)
    (func_dir / "decals").mkdir(parents=True, exist_ok=True)
    (func_dir / "tiles" / "func_portal_arrow.arkm").write_bytes(b"ARKM_PORTAL_ARROW")
    (func_dir / "tiles" / "func_heal_patch.arkm").write_bytes(b"ARKM_HEAL_PATCH")
    (func_dir / "tiles" / "func_grvty_bezel.arkm").write_bytes(b"ARKM_GRVTY_BEZEL")
    (func_dir / "tiles" / "func_grvty_label.arkm").write_bytes(b"ARKM_GRVTY_LABEL")
    (func_dir / "props" / "func_grvty_btn.arkm").write_bytes(b"ARKM_GRVTY_BTN")
    (func_dir / "textures" / "TX_func.png").write_bytes(b"PNG_FUNC")
    (func_dir / "decals" / "legacy_decal.png").write_bytes(b"PNG_LEGACY_DECAL")
    func_cat = {
        "flat_decal_fallbacks": {
            "tile_healing": {
                "visual_kind": "flat_decal",
                "rule": {
                    "overlay_mesh": {
                        "mesh_path": "tiles/func_heal_patch.arkm",
                        "material": {"texture_path": "textures/TX_func.png", "blend_mode": "transparent", "render_queue": 2920},
                        "xy_fit": 0.0,
                        "z_scale": 1.0,
                        "z_offset": -0.008,
                        "cast_shadows": False,
                    }
                },
            },
            "tile_defup": {
                "visual_kind": "flat_decal",
                "decal": {
                    "size": [0.78, 0.78],
                    "z_offset": -0.012,
                    "rotation_deg": 0.0,
                    "material": {
                        "texture_path": "decals/legacy_decal.png",
                        "blend_mode": "transparent",
                        "render_queue": 2920,
                    },
                },
            },
        },
        "b_class_3d_fallbacks": {
            "tile_telin": {
                "visual_kind": "mesh_3d",
                "keep_theme_base_tile": True,
                "rule": {
                    "overlay_mesh": {
                        "mesh_path": "tiles/func_portal_arrow.arkm",
                        "material": {"texture_path": "textures/TX_func.png", "blend_mode": "opaque"},
                        "xy_fit": 0.0,
                        "z_scale": 1.0,
                        "z_offset": -0.006,
                        "cast_shadows": False,
                    }
                },
            },
            "tile_grvtybtn": {
                "visual_kind": "mesh_3d",
                "rule": {
                    "hide_base_surface": True,
                    "mesh_variants": [
                        {
                            "mesh_path": "tiles/func_grvty_bezel.arkm",
                            "material": {"texture_path": "textures/TX_func.png", "blend_mode": "opaque"},
                            "xy_fit": 0.0,
                            "z_scale": 1.0,
                            "z_offset": 0.01,
                            "cast_shadows": True,
                        }
                    ],
                    "overlay_mesh": {
                        "mesh_path": "tiles/func_grvty_label.arkm",
                        "material": {"texture_path": "textures/TX_func.png", "blend_mode": "opaque"},
                        "xy_fit": 0.0,
                        "z_scale": 1.0,
                        "z_offset": -0.008,
                        "cast_shadows": False,
                    },
                },
                "overlay_prop": {
                    "prop_id": "grvty_btn_up",
                    "mesh_path": "props/func_grvty_btn.arkm",
                    "material": {"texture_path": "textures/TX_func.png", "blend_mode": "opaque"},
                    "align": "top_below_surface",
                    "offset": [0.0, 0.0, -0.02],
                },
            },
        },
        "a_class_native_effects": {
            "tile_infection": {"visual_kind": "native_effect", "description": "Active Originium", "keep_top_z_flush": True},
        },
        "d_class_traps": [
            {"trap_id": "trap_001_crate", "name": "Roadblock Crate"},
        ],
    }
    (func_dir / "functional_catalog.json").write_text(json.dumps(func_cat, indent=2), encoding="utf-8")

    b_a2 = CustomMapBuilder.from_theme_pack(
        "pack_alpha", theme_packs_root=synth_packs, map_size=(12, 8), include_mechanics=True
    )
    assert b_a2.to_config().get("per_cell_ground_graphics") is True
    assert len(b_a2.list_waters(theme="pack_beta")) == 1
    assert len(b_a2.list_waters(family="planar_mirror")) == 1
    ft_info = b_a2.list_functional_tiles()
    assert "tile_telin" in ft_info["b_class_3d_fallbacks"]
    assert "tile_healing" in ft_info["flat_decal_fallbacks"]
    assert b_a2.list_traps()[0]["trap_id"] == "trap_001_crate"

    # Test unified apply_theme_mechanics() stacking & non-blocking validate() (User Q5):
    # Case A: buoyancy (pack_alpha) + gravity (pack_beta)
    lvl_mix1 = (
        CustomLevelBuilder(6, 4)
        .fill_rect(1, 1, 1, 4, "tile_road")
        .set_tile(1, 4, "tile_start")
        .set_tile(1, 1, "tile_end")
    )
    b_mix1 = CustomMapBuilder.from_theme_pack("pack_alpha", theme_packs_root=synth_packs, map_size=(6, 4))
    b_mix1.apply_theme_mechanics("pack_alpha", lvl_mix1).apply_theme_mechanics(
        "pack_beta", lvl_mix1, include_recommended_traps=True
    )
    assert b_mix1.to_config()["per_cell_ground_graphics"] is True  # sticky OR preserved!
    assert b_mix1.validate(check_files=True) == []
    assert lvl_mix1.validate() == []
    m1_doc = lvl_mix1.to_level_dict()
    m1_envs = [r["blackboard"][0]["valueStr"] for r in m1_doc["runes"] if r["key"] == "env_system_new"]
    assert m1_envs == ["env_038_act47side", "env_006_act25side_extra"]
    assert len(m1_doc["predefines"]["tokenCards"]) == 1

    # Case B: night vision (pack_night) + cropland pollution (pack_pollute)
    # Zero implicit auto-mounting: apply_theme_mechanics leaves vision="none" unless explicitly mounted!
    lvl_mix2 = (
        CustomLevelBuilder(6, 4)
        .fill_rect(1, 1, 1, 4, "tile_road")
        .set_tile(1, 4, "tile_start")
        .set_tile(1, 1, "tile_end")
    )
    b_mix2 = CustomMapBuilder.from_theme_pack("pack_alpha", theme_packs_root=synth_packs, map_size=(6, 4))
    b_mix2.apply_theme_mechanics("pack_night", lvl_mix2).apply_theme_mechanics("pack_pollute", lvl_mix2)
    m2_cfg_unmounted = b_mix2.to_config()
    assert m2_cfg_unmounted["components"]["vision"]["mode"] == "none"
    assert m2_cfg_unmounted["components"]["camera"]["type"] == "none"

    # Explicit opt-in composition via mount_vision=True (or explicit .mount_vision("night+pollute")) -> NEVER "auto"!
    b_mix2.apply_theme_mechanics("pack_night", mount_vision=True).apply_theme_mechanics("pack_pollute", mount_vision=True)
    m2_cfg = b_mix2.to_config()
    assert m2_cfg["enable_env_lighting_bridge"] is True
    assert m2_cfg["components"]["vision"]["mode"] == "night+pollute"
    assert m2_cfg["dynamic_highlight_camera_mode"] == "night+pollute"
    assert b_mix2.validate(check_files=True) == []
    assert lvl_mix2.validate() == []
    m2_doc = lvl_mix2.to_level_dict()
    assert "night" in m2_doc["mapData"]["tags"]
    assert m2_doc["globalBuffs"][0]["prefabKey"] == "night_map_default"
    assert any(r["blackboard"][0]["valueStr"] == "env_010_act31side_pollute" for r in m2_doc["runes"])

    # Reject implicit "auto" vision mode cleanly
    try:
        b_mix2.mount_vision("auto")
        raise AssertionError("Expected ValueError for implicit mount_vision('auto')")
    except ValueError:
        pass

    # Verify explicit components.camera, regions, visual_layers, vars & LevelDirector schema + bundle export
    b_dir = (
        CustomMapBuilder.from_theme_pack("pack_alpha", theme_packs_root=synth_packs, map_size=(6, 4))
        .mount_camera("scripted_move", origin_offset=(-7.5, 0.0, 0.0), move_time=1.8)
        .mount_vision("fog")
        .define_region("east_arena", rects=[[1, 3, 2, 4]], exclude_tiles=[[2, 4]])
        .add_visual_layer("eclipse_temple", initial_visible=False)
        .add_prop_to_layer("eclipse_temple", "pack_alpha_lantern_01", 1, 3)
        .set_var("phase", 1)
        .add_director_rule(
            "phase_2",
            on={"event": "time", "at": 10.0},
            conditions=[{"var": "phase", "op": "eq", "value": 1}],
            do=[
                {"delay": 0.0, "action": "camera.move", "offset": [7.5, 0.0, 0.0], "duration": 1.8, "tween": True},
                {"delay": 0.2, "action": "tile.set_tile_type", "region": "east_arena", "tile_key": "tile_hole", "height_type": "LOWLAND", "buildable": "NONE", "passable": True},
                {"delay": 0.4, "action": "visual_layer.set_active", "layer": "eclipse_temple", "visible": True, "transition": {"type": "dissolve", "duration": 0.8}},
                {"delay": 0.5, "action": "audio.play_bgm", "bgm": "calamity"},
                {"delay": 0.5, "action": "var.set", "key": "phase", "value": 2},
            ],
        )
    )
    assert b_dir.validate(check_files=True) == [], f"Director builder warnings: {b_dir.validate(check_files=True)}"
    dir_bundle = TMP_TEST_ROOT / "director_bundle"
    b_dir.export_bundle(dir_bundle, custom_level=lvl_mix2)
    re_dir = CustomMapBuilder.from_config_file(dir_bundle / "map_config.json")
    assert re_dir.validate(check_files=True) == [], f"Director bundle warnings: {re_dir.validate(check_files=True)}"
    re_dir_cfg = re_dir.to_config()
    assert re_dir_cfg["components"]["camera"]["type"] == "scripted_move"
    assert re_dir_cfg["components"]["vision"]["mode"] == "fog"
    assert re_dir_cfg["visual_layers"][0]["props"][0]["mesh_path"].startswith("props/")
    # Invalid region/layer/auto checks in validate()
    bad_dir_cfg = json.loads(json.dumps(re_dir_cfg))
    bad_dir_cfg["components"]["vision"]["mode"] = "auto"
    bad_dir_cfg["director"][0]["do"][1]["region"] = "nonexistent_region"
    bad_dir_cfg["director"][0]["do"][2]["layer"] = "nonexistent_layer"
    bad_warns = CustomMapBuilder(bad_dir_cfg).validate()
    assert any("auto" in w for w in bad_warns), bad_warns
    assert any("nonexistent_region" in w for w in bad_warns), bad_warns
    assert any("nonexistent_layer" in w for w in bad_warns), bad_warns

    b_a2.add_water_region(
        2,
        2,
        4,
        6,
        water="pack_beta:MT_Beta_water",
        shallow_color=[0.12, 0.65, 0.72],
        deep_color=[0.04, 0.22, 0.36, 1.0],
        foam_color=[0.95, 0.98, 1.0],
        bump_scale=1.25,
        flow_strength=0.45,
        caustics=0.80,
        dynamic_tide=True,
    )
    wl_a2 = b_a2.to_config()["water_layers"][-1]
    assert wl_a2["attach_water_effect"] is True
    assert wl_a2["surface"]["bundle_path"] == str(water_ab)
    assert wl_a2["surface"]["dep_bundles"] == [str(dep_ab)]
    assert wl_a2["surface"]["color_overrides"]["_ShallowWaterColor"] == [0.12, 0.65, 0.72, 1.0]
    assert wl_a2["surface"]["float_overrides"]["_BumpScale"] == 1.25
    assert wl_a2["surface"]["float_overrides"]["_FlowStrength"] == 0.45
    assert wl_a2["surface"]["float_overrides"]["_CausticsBrightness"] == 0.8
    # Option B catalog auto-inheritance + explicit override + cross-theme defaults.json basin resolution!
    assert wl_a2["spine_intersect"] is True
    assert wl_a2["spine_intersect_mode"] == "water"
    assert wl_a2["spine_intersect_scope"] == "global"
    assert wl_a2["spine_tint_color"] == [0.0, 0.5431, 0.7721, 0.547]
    assert wl_a2["spine_height_tweak"] == 0.8
    assert wl_a2["spine_height_offset"] == 0.0
    assert wl_a2["distort_enable"] is True
    assert wl_a2["dynamic_tide"] is True
    # Basin inherited from pack_beta/defaults.json -> resolved to absolute path since primary pack is pack_alpha
    assert Path(wl_a2["basin"]["texture_path"]).is_absolute() and Path(wl_a2["basin"]["texture_path"]).is_file()
    assert Path(wl_a2["basin"]["normal_path"]).is_absolute() and Path(wl_a2["basin"]["normal_path"]).is_file()

    # Option B convenience helper: add_quicksand_clip_region + explicit basin_surface override
    b_a2.add_quicksand_clip_region(1, 2, 1, 5, surface_z=0.40, height_tweak=1.0, height_offset=0.02)
    wl_qs = b_a2.to_config()["water_layers"][-1]
    assert wl_qs["spine_intersect"] is True
    assert wl_qs["spine_intersect_mode"] == "clip"
    assert wl_qs["spine_intersect_scope"] == "tiles"
    assert wl_qs["invisible_surface"] is True
    assert wl_qs["attach_water_effect"] is True
    assert wl_qs["surface_z"] == 0.4
    assert wl_qs["basin_depth"] == 0.0
    assert wl_qs["tile_keys"] == ["tile_quicksand"]
    assert b_a2.validate(check_files=True) == []

    # Split functional fallbacks: verbatim overlay_mesh (tile_healing, tile_telin, tile_grvtybtn) + legacy decal (tile_defup)
    lvl_fn = (
        CustomLevelBuilder(6, 4)
        .set_functional_tile(1, 2, "tile_telin")
        .set_functional_tile(1, 3, "tile_healing")
        .set_functional_tile(1, 4, "tile_infection")
        .set_functional_tile(2, 2, "tile_defup")
        .set_functional_tile(2, 3, "tile_grvtybtn")
    )
    b_a2.enable_functional_tile_fallbacks(lvl_fn, style_mode="auto")
    tks = b_a2.to_config()["tile_key_styles"]
    # tile_telin keeps theme base tile AND attaches overlay_mesh
    assert "tile_telin" in tks and "mesh_variants" in tks["tile_telin"]
    assert "overlay_mesh" in tks["tile_telin"] and Path(tks["tile_telin"]["overlay_mesh"]["mesh_path"]).is_absolute()
    # tile_healing keeps theme base tile AND attaches overlay_mesh
    assert "tile_healing" in tks and tks["tile_healing"]["mesh_variants"][0]["z_offset"] >= 0.004
    assert "overlay_mesh" in tks["tile_healing"] and Path(tks["tile_healing"]["overlay_mesh"]["mesh_path"]).is_absolute()
    # tile_defup legacy decal backward compat
    assert "decal" in tks["tile_defup"] and Path(tks["tile_defup"]["decal"]["material"]["texture_path"]).is_absolute()
    # tile_grvtybtn 3-part 3D assembly (bezel mesh_variants + label overlay_mesh + button overlay_prop with offset)
    assert "tile_grvtybtn" in tks and "overlay_mesh" in tks["tile_grvtybtn"]
    grv_props = [p for p in (b_a2.to_config().get("props") or []) if p.get("name") == "grvty_btn_up"]
    assert len(grv_props) == 1 and grv_props[0]["align"] == "top_below_surface" and grv_props[0]["offset"] == [0.0, 0.0, -0.02]
    assert "tile_infection" in tks and "decal" not in tks["tile_infection"] and "overlay_mesh" not in tks["tile_infection"]
    assert b_a2.validate(check_files=True) == []

    # mesh3d style_mode omits flat_decal overlays on tile_healing/tile_defup while keeping tile_grvtybtn 3D
    b_mesh3d = CustomMapBuilder.from_theme_pack("pack_alpha", theme_packs_root=synth_packs, map_size=(6, 4))
    b_mesh3d.enable_functional_tile_fallbacks(lvl_fn, style_mode="mesh3d")
    assert "overlay_mesh" not in b_mesh3d.to_config()["tile_key_styles"]["tile_healing"]
    assert "decal" not in b_mesh3d.to_config()["tile_key_styles"].get("tile_defup", {})
    assert "overlay_mesh" in b_mesh3d.to_config()["tile_key_styles"]["tile_grvtybtn"]

    # Export bundle copies overlay_mesh .arkm/.png AND decals/*.png relative while preserving client AB water
    a2_bundle = tmp_root / "exported_a2_bundle"
    b_a2.export_bundle(a2_bundle, custom_level=lvl_fn)
    re_a2 = CustomMapBuilder.from_config_file(a2_bundle / "map_config.json")
    assert re_a2.validate(check_files=True) == []
    re_a2_cfg = re_a2.to_config()
    assert not Path(re_a2_cfg["tile_key_styles"]["tile_telin"]["overlay_mesh"]["mesh_path"]).is_absolute()
    assert not Path(re_a2_cfg["tile_key_styles"]["tile_healing"]["overlay_mesh"]["mesh_path"]).is_absolute()
    assert not Path(re_a2_cfg["tile_key_styles"]["tile_grvtybtn"]["overlay_mesh"]["mesh_path"]).is_absolute()
    decal_rel = re_a2_cfg["tile_key_styles"]["tile_defup"]["decal"]["material"]["texture_path"]
    assert decal_rel.startswith("decals/") and (a2_bundle / decal_rel).is_file()
    assert re_a2_cfg["water_layers"][0]["surface"]["bundle_path"] == str(water_ab)
    # Cross-theme basin texture copied cleanly to relative path inside portable bundle!
    basin_rel = re_a2_cfg["water_layers"][0]["basin"]["texture_path"]
    assert not Path(basin_rel).is_absolute() and (a2_bundle / basin_rel).is_file()
    assert re_a2_cfg["water_layers"][1]["spine_intersect_mode"] == "clip"
    assert re_a2_cfg["water_layers"][1]["invisible_surface"] is True
    a2_mf = json.loads((a2_bundle / "bundle_manifest.json").read_text(encoding="utf-8"))
    assert str(water_ab) in a2_mf["external_water_bundles"]
    assert a2_mf["assets"]["decals"] == 1
    print("  [PASS] Cross-theme kitbashing, apply_theme_mechanics stacking, overlay_mesh + decal fallbacks, export_bundle")


def test_validate_lint_rules(tmp_root: Path) -> None:
    # 1. Grazing sun angle warning
    b_sun = CustomMapBuilder().set_sun([86.0, 0.0, 0.0], [1.0, 0.9, 0.8], intensity=1.0, cast_shadows=True)
    w_sun = b_sun.validate()
    assert any("grazing shadow angle" in w for w in w_sun), f"Expected grazing sun warning, got {w_sun}"

    # 2. Area-light overlap overexposure warning
    b_area = CustomMapBuilder().set_lighting_scales(area_scale=1.1)
    for i in range(10):
        b_area.add_area_light([float(i), 0.0, -3.0], [1.0, 1.0, 1.0], intensity=2.0, range_=12.0, size=(5.0, 5.0))
    w_area = b_area.validate()
    assert any("overlapping Area lights" in w for w in w_area), f"Expected area overlap warning, got {w_area}"

    # 3. Missing referenced file warning when check_files=True (and quiet when check_files=False)
    b_miss = CustomMapBuilder().set_asset_root(tmp_root).add_prop("bad_prop", "props/does_not_exist.arkm")
    assert b_miss.validate(check_files=False) == []
    w_miss = b_miss.validate(check_files=True)
    assert any("referenced asset file not found" in w for w in w_miss), f"Expected missing file warning, got {w_miss}"

    # 4. Transparent tile missing skip_outer_skirt=True or cast_shadows=False
    b_tr = CustomMapBuilder().brush_cell(
        1,
        2,
        mesh={
            "mesh_path": "tiles/glass.arkm",
            "material": {"texture_path": "textures/glass.png", "blend_mode": "transparent"},
            "cast_shadows": True,
        },
        skip_outer_skirt=False,
    )
    w_tr = b_tr.validate()
    assert any("skip_outer_skirt=True" in w for w in w_tr), f"Expected skip_outer_skirt warning, got {w_tr}"
    assert any("cast_shadows=False" in w for w in w_tr), f"Expected cast_shadows warning, got {w_tr}"
    # 5. Invalid color_overrides / float_overrides / dep_bundles on water_layers
    b_wo = CustomMapBuilder().set_map_size(10, 6).add_water_region(
        1, 1, 3, 4, preset="clear_turquoise", color_overrides={"_ShallowWaterColor": [0.2, 0.5, 0.8]}
    )
    assert b_wo.validate() == []
    bad_cfg = b_wo.to_config()
    bad_cfg["water_layers"][0]["surface"]["color_overrides"]["_BadColor"] = [0.2, 0.5]
    bad_cfg["water_layers"][0]["surface"]["float_overrides"] = {"_BadFloat": "nope"}
    bad_cfg["water_layers"][0]["surface"]["dep_bundles"] = [str(tmp_root / "missing_dep.ab")]
    w_wo = CustomMapBuilder(bad_cfg).validate(check_files=True)
    assert any("color_overrides._BadColor" in w for w in w_wo), f"Expected color_overrides warning, got {w_wo}"
    assert any("float_overrides._BadFloat" in w for w in w_wo), f"Expected float_overrides warning, got {w_wo}"
    assert any("missing_dep.ab" in w for w in w_wo), f"Expected missing dep_bundle warning, got {w_wo}"

    # 6. Invalid Option B WaterLayerSpec knobs caught by validate()
    bad_optb = b_wo.to_config()
    bad_optb["water_layers"][0].update({
        "spine_intersect": "yes",
        "spine_intersect_mode": "invalid_mode",
        "spine_intersect_scope": "bad_scope",
        "spine_tint_color": [0.1, 0.2],
        "spine_height_tweak": 99.0,
        "spine_height_offset": -9.0,
        "distort_enable": 123,
        "tile_keys": [""],
    })
    w_optb = CustomMapBuilder(bad_optb).validate()
    assert any("spine_intersect: expected bool" in w for w in w_optb), f"Missing spine_intersect warn: {w_optb}"
    assert any("spine_intersect_mode" in w for w in w_optb), f"Missing mode warn: {w_optb}"
    assert any("spine_intersect_scope" in w for w in w_optb), f"Missing scope warn: {w_optb}"
    assert any("spine_tint_color" in w for w in w_optb), f"Missing tint warn: {w_optb}"
    assert any("spine_height_tweak" in w for w in w_optb), f"Missing tweak warn: {w_optb}"
    assert any("spine_height_offset" in w for w in w_optb), f"Missing offset warn: {w_optb}"
    assert any("distort_enable: expected bool" in w for w in w_optb), f"Missing distort warn: {w_optb}"
    assert any("tile_keys" in w for w in w_optb), f"Missing tile_keys warn: {w_optb}"

    # 7. TileStyleRule Track 2 fields (surface_z_offset, world_uv, overlay_mesh_variants)
    b_tsr = (
        CustomMapBuilder()
        .set_asset_root(tmp_root)
        .set_tile_key_style(
            "tile_quicksand",
            {
                "surface_z_offset": 0.40,
                "world_uv": True,
                "surface": {"texture_path": "textures/road.png", "tint": [1.0, 0.96, 0.88]},
            },
        )
        .brush_cell(
            2,
            3,
            world_uv=True,
            surface_z_offset=0.35,
            overlay_mesh_variants=[
                {
                    "mesh_path": "tiles/road.arkm",
                    "material": {
                        "texture_path": "textures/road.png",
                        "blend_mode": "cutout",
                        "render_queue": 2450,
                        "float_overrides": {"_Cull": 0.0},
                    },
                }
            ],
        )
    )
    assert b_tsr.validate(check_files=False) == [], f"Unexpected valid TileStyleRule warnings: {b_tsr.validate(check_files=False)}"
    bad_tsr_cfg = b_tsr.to_config()
    bad_tsr_cfg["tile_key_styles"]["tile_quicksand"]["surface_z_offset"] = 9.5
    bad_tsr_cfg["tile_key_styles"]["tile_quicksand"]["world_uv"] = "yes"
    bad_tsr_cfg["tile_key_styles"]["tile_quicksand"]["overlay_mesh_variants"] = "not_a_list"
    w_tsr = CustomMapBuilder(bad_tsr_cfg).validate(check_files=False)
    assert any("surface_z_offset" in w for w in w_tsr), f"Missing surface_z_offset warn: {w_tsr}"
    assert any("world_uv: expected bool" in w for w in w_tsr), f"Missing world_uv warn: {w_tsr}"
    assert any("overlay_mesh_variants" in w for w in w_tsr), f"Missing overlay_mesh_variants warn: {w_tsr}"
    print("  [PASS] Upgraded validate(check_files=...) catches all lint conditions (incl. water overrides/deps, Option B & TileStyleRule)")


def test_121_official_registry_and_packs() -> None:
    from theme_adapters.official_theme_registry import (
        LEGACY_TAG_TO_CANONICAL,
        OFFICIAL_THEMES,
        SHADOW_PROFILES,
        get_shadow_profile,
        resolve_canonical_id,
    )

    assert len(OFFICIAL_THEMES) == 121, f"Expected 121 OFFICIAL_THEMES, got {len(OFFICIAL_THEMES)}"
    assert len(LEGACY_TAG_TO_CANONICAL) == 121
    assert set(SHADOW_PROFILES.keys()) == {
        "outdoor_crisp",
        "enclosed_interior",
        "night_lantern",
        "arctic_glacial",
    }
    for sp_name in SHADOW_PROFILES:
        assert isinstance(get_shadow_profile(sp_name), dict)

    # Check reload_theme_adapters() and canonical ID lookup
    loaded = reload_theme_adapters(reload_modules=False)
    assert len(loaded) == 121, f"Expected 121 loaded adapters, got {len(loaded)}"

    assert resolve_canonical_id("ga2") == "act16side"
    assert resolve_canonical_id("act16side") == "act16side"
    assert resolve_canonical_id("GA-2") == "act16side"
    assert resolve_canonical_id("at7") == "act44side_07"
    assert resolve_canonical_id("at8") == "act44side_08"

    # Verify index.json and all 121 standalone theme packs
    index_path = DEFAULT_THEME_PACKS_ROOT / "index.json"
    assert index_path.is_file(), f"Missing {index_path}"

    pack_dirs = sorted(
        p.name for p in DEFAULT_THEME_PACKS_ROOT.iterdir()
        if p.is_dir() and not p.name.startswith("_") and (p / "pack_manifest.json").is_file()
    )
    assert len(pack_dirs) == 121, f"Expected 121 theme packs under {DEFAULT_THEME_PACKS_ROOT}, got {len(pack_dirs)}"
    assert set(pack_dirs) == set(OFFICIAL_THEMES.keys()), "Theme pack dir names mismatch OFFICIAL_THEMES!"
    idx_doc = json.loads(index_path.read_text(encoding="utf-8"))
    idx_entries = idx_doc if isinstance(idx_doc, list) else (idx_doc.get("themes") or idx_doc.get("packs") or [])
    assert len(idx_entries) == 121, f"Expected strictly 121 entries in index.json, got {len(idx_entries)}"

    total_brushes = 0
    total_props = 0
    failures: list[str] = []
    required_tks = ("tile_road", "tile_floor", "tile_wall", "tile_forbidden")
    for cid, meta in sorted(OFFICIAL_THEMES.items()):
        # Verify theme_lighting_presets accepts canonical_id seamlessly
        ad = get_theme_adapter(cid)
        assert isinstance(ad, dict)
        lp = build_theme_lighting(cid)
        assert lp["renderer"] == "realtime_pbr"

        b = CustomMapBuilder.from_theme_pack(cid)
        cfg = b.to_config()
        if cfg.get("preserve_backdrop") is not False:
            failures.append(f"{cid}: preserve_backdrop={cfg.get('preserve_backdrop')!r}")
        if cfg.get("lighting", {}).get("shader_bundle") != "":
            failures.append(f"{cid}: non-empty shader_bundle")
        if cfg.get("lighting", {}).get("local_lights") != []:
            failures.append(f"{cid}: standalone base should have empty local_lights")
        warns = b.validate(check_files=True)
        if warns:
            failures.append(f"{cid}: validate(check_files=True) -> {warns[:3]}")

        # Presentation Layer regression checks (#97):
        # 1. Core tile_key_styles coverage (prevents scrambled procedural borders)
        tks = cfg.get("tile_key_styles") or {}
        missing_tks = [k for k in required_tks if k not in tks]
        if missing_tks:
            failures.append(f"{cid}: missing tile_key_styles for {missing_tks}")

        # 2. Zero raw multi-piece packed atlases on procedural surfaces
        surfs = cfg.get("surfaces") or {}
        for slot, s_spec in surfs.items():
            if not isinstance(s_spec, dict):
                continue
            tp = str(s_spec.get("texture_path") or "")
            if tp and not Path(tp).name.startswith("_surf_") and not s_spec.get("atlas_rect") and not s_spec.get("allow_null_main_tex"):
                failures.append(f"{cid}: surfaces.{slot} uses uncropped raw atlas {tp!r}")

        # 3. Standalone visibility guard (no pitch-black night themes with local_lights=[])
        bg = cfg.get("fallback_bg_color") or [0.0, 0.0, 0.0]
        bg_lum = 0.2126 * float(bg[0]) + 0.7152 * float(bg[1]) + 0.0722 * float(bg[2])
        if bg_lum < 0.05:
            failures.append(f"{cid}: fallback_bg_color too dark ({bg}, lum={bg_lum:.3f})")
        lg = cfg.get("lighting") or {}
        sky = (lg.get("ambient") or {}).get("sky") or [0.0, 0.0, 0.0]
        sun = lg.get("sun") or {}
        s_col = sun.get("color") or [1.0, 1.0, 1.0]
        lin_amb = sum(w * (max(0.0, float(c)) ** 2.2) for w, c in zip((0.2126, 0.7152, 0.0722), sky))
        lin_sun = float(sun.get("intensity", 0.0)) * float(lg.get("dir_scale", 1.0)) * sum(
            w * (max(0.0, float(c)) ** 2.2) for w, c in zip((0.2126, 0.7152, 0.0722), s_col)
        )
        eff_lin = float(lg.get("exposure", 1.0)) * float(cfg.get("albedo_gain", 1.0)) * (lin_amb + 0.45 * lin_sun)
        if eff_lin < 0.40:
            failures.append(f"{cid}: standalone lighting too dark (eff_lin={eff_lin:.3f} < 0.40)")

        total_brushes += len(b.list_brushes())
        total_props += len(b.list_props())

        # 4. Unified 3-module Theme Pack: mechanics_preset.json present & valid on all 121 packs
        mp_path = DEFAULT_THEME_PACKS_ROOT / cid / "mechanics_preset.json"
        if not mp_path.is_file():
            failures.append(f"{cid}: missing mechanics_preset.json")
        else:
            mp = get_theme_mechanics(cid)
            if mp.get("schema_version") != 2 or mp.get("canonical_id") != cid:
                failures.append(f"{cid}: invalid mechanics_preset header {mp.get('schema_version')}/{mp.get('canonical_id')}")
            if mp.get("tier") not in (0, 1, 2, 3):
                failures.append(f"{cid}: invalid mechanics_preset tier={mp.get('tier')!r}")

    assert not failures, f"Standalone Theme Pack failures ({len(failures)}):\n" + "\n".join(failures[:15])

    # Verify master _mechanics_catalog.json & list_theme_mechanics() cover all 121 packs
    mech_cat_path = DEFAULT_THEME_PACKS_ROOT / "_mechanics_catalog.json"
    assert mech_cat_path.is_file(), f"Missing {mech_cat_path}"
    all_mechs = list_theme_mechanics()
    assert len(all_mechs) == 121, f"Expected 121 mechanics presets, got {len(all_mechs)}"

    # Verify real unblocked cross-mechanic stacking on live 121 Theme Packs (User Q5):
    # (a) act47side buoyancy + act25side gravity on act16side visuals
    real_mix1_lvl = (
        CustomLevelBuilder(12, 8, default_tile="tile_wall")
        .fill_rect(3, 1, 3, 10, "tile_road")
        .set_tile(3, 10, "tile_start")
        .set_tile(3, 1, "tile_end")
        .set_functional_tile(3, 5, "tile_balloon")
        .set_functional_tile(3, 6, "tile_grvtybtn")
    )
    real_mix1_map = (
        CustomMapBuilder.from_theme_pack("act16side", map_size=real_mix1_lvl.size)
        .apply_theme_mechanics("act47side", real_mix1_lvl)
        .apply_theme_mechanics("act25side", real_mix1_lvl)
        .enable_functional_tile_fallbacks(real_mix1_lvl)
    )
    assert real_mix1_map.to_config().get("per_cell_ground_graphics") is True
    assert real_mix1_map.validate(check_files=True) == [], f"act47+act25 map warnings: {real_mix1_map.validate(check_files=True)}"
    assert real_mix1_lvl.validate() == [], f"act47+act25 level warnings: {real_mix1_lvl.validate()}"
    m1_real_doc = real_mix1_lvl.to_level_dict()
    m1_real_envs = [r["blackboard"][0]["valueStr"] for r in (m1_real_doc.get("runes") or []) if r.get("key") == "env_system_new"]
    assert "env_038_act47side" in m1_real_envs and "env_006_act25side_extra" in m1_real_envs, f"Missing stacked envs: {m1_real_envs}"

    # (b) act13side night vision + act31side cropland pollution on act16side visuals (explicit mount_vision!)
    real_mix2_lvl = (
        CustomLevelBuilder(12, 8, default_tile="tile_wall")
        .fill_rect(3, 1, 3, 10, "tile_road")
        .set_tile(3, 10, "tile_start")
        .set_tile(3, 1, "tile_end")
        .set_functional_tile(3, 5, "tile_pollution_road")
    )
    real_mix2_map = (
        CustomMapBuilder.from_theme_pack("act16side", map_size=real_mix2_lvl.size)
        .apply_theme_mechanics("act13side", real_mix2_lvl)
        .apply_theme_mechanics("act31side", real_mix2_lvl)
        .mount_vision("night+pollute")
        .enable_functional_tile_fallbacks(real_mix2_lvl)
    )
    assert real_mix2_map.to_config().get("enable_env_lighting_bridge") is True
    assert real_mix2_map.to_config()["components"]["vision"]["mode"] == "night+pollute"
    assert real_mix2_map.to_config().get("dynamic_highlight_camera_mode") == "night+pollute"
    assert real_mix2_map.validate(check_files=True) == [], f"act13+act31 map warnings: {real_mix2_map.validate(check_files=True)}"
    assert real_mix2_lvl.validate() == [], f"act13+act31 level warnings: {real_mix2_lvl.validate()}"
    m2_real_doc = real_mix2_lvl.to_level_dict()
    assert "night" in (m2_real_doc["mapData"].get("tags") or [])
    assert any(r["blackboard"][0]["valueStr"] == "env_010_act31side_pollute" for r in (m2_real_doc.get("runes") or []) if r.get("key") == "env_system_new")

    # Spot-check real cross-theme kitbash + export_bundle using act16side + act14side + act15side_04!
    kb = (
        CustomMapBuilder.from_theme_pack("act16side", map_size=(12, 8))
        .mount_theme_pack("act14side")
        .mount_theme_pack("act15side_04")
    )
    ice_brushes = kb.list_brushes(theme="act14side")
    lantern_props = kb.list_props(theme="act15side_04")
    assert ice_brushes, "Expected brushes in act14side"
    assert lantern_props, "Expected props in act15side_04"
    kb.paint_rect(2, 2, 2, 5, brush_id=ice_brushes[0]["brush_id"], theme="act14side")
    kb.place_prop(lantern_props[0]["prop_id"], 3, 4, theme="act15side_04")
    kb.add_lamp_at_tile(3, 4, color=[1.0, 0.80, 0.45], height=2.2)
    kb.add_water_region(4, 2, 5, 4, preset="icy_glacial")
    assert kb.validate(check_files=True) == []

    real_bundle = TMP_TEST_ROOT / "real_kitbash_bundle"
    kb.export_bundle(real_bundle)
    re_kb = CustomMapBuilder.from_config_file(real_bundle / "map_config.json")
    assert re_kb.validate(check_files=True) == []

    # Verify ALL 78 real official water entries across 40 themes resolve cleanly & pass validate(check_files=True)!
    master_waters = kb.list_waters()
    water_themes = {w.get("canonical_theme_id") for w in master_waters if w.get("canonical_theme_id")}
    assert len(master_waters) >= 78 and len(water_themes) >= 40, (
        f"Expected >=78 waters across >=40 themes, got {len(master_waters)} across {len(water_themes)}"
    )
    water_failures: list[str] = []
    base_water_test = CustomMapBuilder.from_theme_pack("act40side", map_size=(11, 7))
    for w_entry in master_waters:
        w_cid = str(w_entry.get("canonical_theme_id") or "")
        w_id = str(w_entry.get("water_id") or "")
        wsel = f"{w_cid}:{w_id}"
        wb_real = base_water_test.clone().add_water_region(2, 2, 4, 8, water=wsel, bump_scale=1.1)
        w_warns = wb_real.validate(check_files=True)
        if w_warns:
            water_failures.append(f"{wsel}: {w_warns[:2]}")
    assert not water_failures, f"Official water validation failures ({len(water_failures)}):\n" + "\n".join(water_failures[:10])

    ft = kb.list_functional_tiles()
    traps = kb.list_traps()
    assert len(ft["b_class_3d_fallbacks"]) >= 20, f"Expected >=20 mesh_3d fallbacks, got {ft}"
    assert len(ft["flat_decal_fallbacks"]) >= 6, f"Expected >=6 flat_decal fallbacks, got {ft}"
    assert len(traps) >= 1, f"Expected verified D-class traps, got {traps}"

    # Zero-synthetic-asset gate: NO hand-drawn PIL decals/rune_*.png under _common_functional
    old_pil_decals = list((DEFAULT_THEME_PACKS_ROOT / "_common_functional").glob("decals/rune_*.png"))
    assert not old_pil_decals, f"Forbidden hand-drawn PIL decals still exist: {old_pil_decals}"

    fn_lvl = (
        CustomLevelBuilder(12, 8, default_tile="tile_wall")
        .fill_rect(2, 1, 2, 10, "tile_road")
        .set_tile(2, 10, "tile_start")
        .set_tile(2, 1, "tile_end")
        .set_functional_tile(2, 3, "tile_healing")
        .set_functional_tile(2, 4, "tile_infection")
        .set_functional_tile(2, 5, "tile_volcano")
        .set_functional_tile(3, 5, "tile_defup")
        .set_functional_tile(2, 6, "tile_icestr")
        .set_functional_tile(2, 7, "tile_reed")
        .set_functional_tile(4, 4, "tile_fence")
        .set_functional_tile(3, 6, "tile_gazebo")
        .set_functional_tile(2, 9, "tile_bigforce")
        .set_functional_tile(4, 5, "tile_balloon")
        .set_functional_tile(4, 6, "tile_stairs")
        .set_functional_tile(4, 7, "tile_grvtybtn")
        .set_functional_tile(4, 8, "tile_hole")
        .set_functional_tile(4, 9, "tile_grass")
        .link_portal_pair((2, 8), (2, 2))
        .add_trap("trap_001_crate", 2, 9, direction="LEFT")
    )
    fn_b = CustomMapBuilder.from_theme_pack("act16side", map_size=fn_lvl.size).enable_functional_tile_fallbacks(fn_lvl)
    assert fn_b.validate(check_files=True) == [], f"Functional fallback warnings: {fn_b.validate(check_files=True)}"
    fn_tks = fn_b.to_config()["tile_key_styles"]
    assert "overlay_mesh" in fn_tks["tile_healing"], "Expected verbatim official overlay_mesh on tile_healing"
    assert "overlay_mesh" in fn_tks["tile_defup"], "Expected verbatim official overlay_mesh on tile_defup"
    assert "overlay_mesh" in fn_tks["tile_telin"], "Expected verbatim official portal arrow overlay_mesh on tile_telin"
    assert "overlay_mesh" in fn_tks["tile_grass"], "Expected verbatim official 3D grass overlay_mesh on tile_grass"
    # Option B Track B + C + Track 2 assertions: tile_reed* RQ=2450 cutout (single overlay_mesh or overlay_mesh_variants)
    for rtk in ("tile_reed", "tile_reedf", "tile_reedw"):
        rb = CustomMapBuilder.from_theme_pack("act16side", map_size=(6, 4)).enable_functional_tile_fallbacks(tile_keys=[rtk])
        r_rule = rb.to_config()["tile_key_styles"][rtk]
        r_ovs = r_rule.get("overlay_mesh_variants") or ([r_rule["overlay_mesh"]] if "overlay_mesh" in r_rule else [])
        assert r_ovs, f"Expected overlay_mesh or overlay_mesh_variants on {rtk}, got {r_rule}"
        for r_ov_item in r_ovs:
            r_ov = r_ov_item["material"]
            assert r_ov.get("render_queue") == 2450, f"Expected {rtk} overlay_mesh RQ=2450, got {r_ov.get('render_queue')}"
            assert r_ov.get("blend_mode") == "cutout", f"Expected {rtk} overlay_mesh cutout, got {r_ov.get('blend_mode')}"
        assert rb.validate(check_files=True) == [], f"{rtk} fallback validation failed: {rb.validate(check_files=True)}"
    doss_b = CustomMapBuilder.from_theme_pack("act12side", map_size=(12, 8)).add_water_region(
        1, 1, 4, 8, water="act12side:MT_Dosshore_water_01", dynamic_tide=True
    )
    doss_wl = doss_b.to_config()["water_layers"][0]
    assert doss_wl.get("spine_intersect") is True and doss_wl.get("distort_enable") is True
    assert doss_wl.get("dynamic_tide") is True and doss_wl.get("spine_height_tweak") == 0.8
    assert "TX_Doss_shore_sandground" in str((doss_wl.get("basin") or {}).get("texture_path") or "")
    assert doss_b.validate(check_files=True) == []
    # Cross-theme Dossoles water + sand seabed mounted onto act16side -> absolute basin texture copied cleanly into bundle!
    cross_doss = CustomMapBuilder.from_theme_pack("act16side", map_size=(12, 8)).add_water_region(
        1, 1, 4, 8, water="act12side:MT_Dosshore_water_01"
    )
    assert Path(cross_doss.to_config()["water_layers"][0]["basin"]["texture_path"]).is_absolute()
    assert cross_doss.validate(check_files=True) == []
    assert "overlay_mesh" not in fn_tks["tile_infection"] and "decal" not in fn_tks["tile_infection"]
    assert "tile_balloon" in fn_tks and "tile_stairs" in fn_tks and "tile_grvtybtn" in fn_tks
    assert "tile_hole" in fn_tks and any(fn_tks["tile_hole"].get(k) for k in ("mesh", "mesh_variants")), (
        f"Expected bare act16side tile_hole surface placeholder to upgrade to real 3D pit shaft, got {fn_tks.get('tile_hole')}"
    )
    fn_bundle = TMP_TEST_ROOT / "real_functional_bundle"
    fn_b.export_bundle(fn_bundle, custom_level=fn_lvl)
    re_fn = CustomMapBuilder.from_config_file(fn_bundle / "map_config.json")
    assert re_fn.validate(check_files=True) == []
    fn_ov_rel = re_fn.to_config()["tile_key_styles"]["tile_healing"]["overlay_mesh"]["mesh_path"]
    assert not Path(fn_ov_rel).is_absolute() and (fn_bundle / fn_ov_rel).is_file()
    print(
        f"  [PASS] All 121 official standalone Theme Packs (121/121 mechanics_preset.json, 0 raw atlases, "
        f"121/121 tile_key_styles, unblocked stacking OK) + ALL {len(master_waters)}/{len(water_themes)} "
        f"official waters + 100% verbatim overlay_mesh/mesh_3d _common_functional validated with 0 warnings!"
    )


def test_backward_compat_and_dry_run(*, run_dry_run: bool) -> None:
    ga2_cfg = DEFAULT_SCENE_PACKS_ROOT / "ga2" / "map_config.json"
    b_legacy = CustomMapBuilder.from_theme_pack(ga2_cfg, "ga2", stage_id="act16side_02")
    assert b_legacy.validate() == []
    cfg = b_legacy.to_config()
    assert cfg["lighting"]["renderer"] == "realtime_pbr"
    assert cfg["lighting"]["shader_bundle"] == ""
    assert len(cfg["lighting"]["local_lights"]) > 0

    if run_dry_run:
        cmd = [
            sys.executable,
            str(ARK_BATTLE_ROOT / "tools/custom_map_kit/scripts/run_all_themes_v2.py"),
            "--all",
            "--slot",
            "dry_test",
            "--dry-run",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode != 0:
            raise AssertionError(
                f"run_all_themes_v2.py --all --dry-run failed (rc={res.returncode}):\n"
                f"{res.stdout[-1500:]}\n{res.stderr[-1500:]}"
            )
        assert "ok=121" in res.stdout and "failed=0" in res.stdout, (
            f"Expected ok=121 failed=0 in dry-run summary:\n{res.stdout[-800:]}"
        )
        print("  [PASS] Legacy 2-arg from_theme_pack + run_all_themes_v2.py --all --dry-run (121/121 OK)")
    else:
        print("  [PASS] Legacy 2-arg from_theme_pack OK (dry-run skipped via --skip-dry-run)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase A Custom Map Creator SDK Test Suite")
    parser.add_argument(
        "--unit-only",
        action="store_true",
        help="Run synthetic SDK, CustomLevelBuilder, validate(), and backward-compat tests without requiring exported 121 theme_packs/",
    )
    parser.add_argument(
        "--skip-dry-run",
        action="store_true",
        help="Skip spawning run_all_themes_v2.py --all --dry-run subprocess",
    )
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    TMP_TEST_ROOT.mkdir(parents=True, exist_ok=True)
    try:
        test_level_builder()
        test_sdk_kitbash_and_bundle(TMP_TEST_ROOT)
        test_validate_lint_rules(TMP_TEST_ROOT)
        if not args.unit_only:
            test_121_official_registry_and_packs()
        test_backward_compat_and_dry_run(run_dry_run=not args.skip_dry_run)
    finally:
        if TMP_TEST_ROOT.exists():
            shutil.rmtree(TMP_TEST_ROOT, ignore_errors=True)

    print(f"\nALL PHASE A SDK TESTS PASSED in {time.monotonic() - t0:.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
