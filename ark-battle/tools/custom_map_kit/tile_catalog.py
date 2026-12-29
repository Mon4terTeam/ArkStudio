"""Static Arknights tile, enum, blackboard, and ASCII catalog tables for `CustomLevelBuilder`."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import copy
from typing import Any

# Canonical Arknights tile enums
HEIGHT_LOWLAND = 0
HEIGHT_HIGHLAND = 1

BUILDABLE_NONE = 0
BUILDABLE_MELEE = 1
BUILDABLE_RANGED = 2
BUILDABLE_ALL = 3

PASSABLE_NONE = 0
PASSABLE_WALK_ONLY = 1
PASSABLE_FLY_ONLY = 2
PASSABLE_ALL = 3

MOTION_WALK = 0
MOTION_FLY = 1

# Official Arknights Torappu.Battle.CameraViewLevel enum (for enable_large_map_camera)
CAMERA_VIEW_LEVEL_DEFAULT = 0
CAMERA_VIEW_LEVEL_MAX = 1
CAMERA_VIEW_LEVEL_MEDIUM = 2
CAMERA_VIEW_LEVEL_ULTIMATE = 3
CAMERA_VIEW_LEVEL_UP = 4

# Official Arknights LevelData.Difficulty bitmask
DIFFICULTY_NONE = 0
DIFFICULTY_NORMAL = 1
DIFFICULTY_FOUR_STAR = 2
DIFFICULTY_EASY = 4
DIFFICULTY_SIX_STAR = 8
DIFFICULTY_ALL = 15

DIFFICULTY_MASK_MAP: dict[str, int] = {
    "none": DIFFICULTY_NONE,
    "normal": DIFFICULTY_NORMAL,
    "four_star": DIFFICULTY_FOUR_STAR,
    "easy": DIFFICULTY_EASY,
    "six_star": DIFFICULTY_SIX_STAR,
    "all": DIFFICULTY_ALL,
}

# Official Arknights ProfessionCategory bitmask (ALL = 1023)
PROFESSION_NONE = 0
PROFESSION_WARRIOR = 1
PROFESSION_SNIPER = 2
PROFESSION_TANK = 4
PROFESSION_MEDIC = 8
PROFESSION_SUPPORT = 16
PROFESSION_CASTER = 32
PROFESSION_SPECIAL = 64
PROFESSION_TOKEN = 128
PROFESSION_TRAP = 256
PROFESSION_PIONEER = 512
PROFESSION_ALL = 1023

PROFESSION_MASK_MAP: dict[str, int] = {
    "none": PROFESSION_NONE,
    "warrior": PROFESSION_WARRIOR,
    "sniper": PROFESSION_SNIPER,
    "tank": PROFESSION_TANK,
    "medic": PROFESSION_MEDIC,
    "support": PROFESSION_SUPPORT,
    "caster": PROFESSION_CASTER,
    "special": PROFESSION_SPECIAL,
    "token": PROFESSION_TOKEN,
    "trap": PROFESSION_TRAP,
    "pioneer": PROFESSION_PIONEER,
    "all": PROFESSION_ALL,
}

BUILDABLE_MASK_MAP: dict[str, int] = {
    "none": BUILDABLE_NONE,
    "melee": BUILDABLE_MELEE,
    "ranged": BUILDABLE_RANGED,
    "all": BUILDABLE_ALL,
}

PASSABLE_MASK_MAP: dict[str, int] = {
    "none": PASSABLE_NONE,
    "walk_only": PASSABLE_WALK_ONLY,
    "walk": PASSABLE_WALK_ONLY,
    "fly_only": PASSABLE_FLY_ONLY,
    "fly": PASSABLE_FLY_ONLY,
    "all": PASSABLE_ALL,
}

# Official Arknights LevelData.WaveData.FragmentData.ActionData.ActionType enum
ACTION_TYPE_MAP: dict[str, int] = {
    "spawn": 0,
    "preview_cursor": 1,
    "story": 2,
    "tutorial": 3,
    "play_bgm": 4,
    "display_enemy_info": 5,
    "activate_predefined": 6,
    "play_opera": 7,
    "trigger_predefined": 8,
    "battle_events": 9,
    "withdraw_predefined": 10,
    "dialog": 11,
    "show_all_hidden_cards": 12,
    "empty": 13,
}

# Canonical lowercase mapData.tags aliases (official PC 2.8.01 levels emit lowercase tags)
_CANONICAL_MAP_TAG_LOWER = frozenset((
    "default",
    "night",
    "magiccircuit",
    "water",
    "savage",
    "act25side_extra",
    "27sidenight",
    "27sideday",
))

# Official Arknights SharedConsts.Direction enum
DIRECTION_MAP: dict[str, int] = {
    "up": 0,
    "north": 0,
    "right": 1,
    "east": 1,
    "down": 2,
    "south": 2,
    "left": 3,
    "west": 3,
}

# Non-walkable tile keys for ground BFS (even when passableMask allows push/fall)
_NON_WALKABLE_BFS_KEYS = frozenset((
    "tile_hole",
    "tile_deepwater",
    "tile_empty",
    "tile_forbidden",
    "tile_wall",
    "tile_fence",
    "tile_fence_bound",
))

# Verified official Arknights tile defaults (extracted directly from client FlatBuffers)
TILE_DEFAULTS: dict[str, dict[str, int]] = {
    "tile_road": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_floor": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_wall": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_FLY_ONLY},
    "tile_forbidden": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_FLY_ONLY},
    "tile_empty": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_FLY_ONLY},
    "tile_start": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_end": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_flystart": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_FLY_ONLY},
    "tile_hole": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_deepwater": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_FLY_ONLY},
    "tile_shallowwater": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_healing": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_infection": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_volcano": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_defup": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_FLY_ONLY},
    "tile_defbreak": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_corrosion": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_corrosion_2": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_bigforce": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_gazebo": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_FLY_ONLY},
    "tile_speedup": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_ALL, "passableMask": PASSABLE_ALL},
    "tile_smog": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_FLY_ONLY},
    "tile_rcm_crate": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_rcm_operator": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_FLY_ONLY},
    "tile_telin": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_telout": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_icestr": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_icetur_lb": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_icetur_lt": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_icetur_rb": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_icetur_rt": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_ice": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_reed": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_reedf": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_reedw": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_FLY_ONLY},
    "tile_grass": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_fence": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_FLY_ONLY},
    "tile_fence_bound": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_FLY_ONLY},
    "tile_quicksand": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_mire": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_stairs": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_passable_wall": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_ALL},
    "tile_passable_wall_forbidden": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_wooden_wall": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_FLY_ONLY},
    "tile_woodrd": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_trench": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_ALL},
    "tile_balloon": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_ALL, "passableMask": PASSABLE_ALL},
    "tile_balloon_fbd": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_grvtybtn": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_ristar_road": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_ristar_road_forbidden": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_pollution_road": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_pollution_roadf": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_pollution_wall": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_FLY_ONLY},
    "tile_pollution_wallf": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_FLY_ONLY},
    "tile_deepsea": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_creep": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_creepf": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_yinyang_road": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_yinyang_wall": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_FLY_ONLY},
    "tile_yinyang_switch": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_cnvfuse": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_character": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_characterf": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_sleep_road": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_sleep_wall": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_FLY_ONLY},
    "tile_act56side_dream_road": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_act56side_dream_wall": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_FLY_ONLY},
    "tile_flower": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_flowerf": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_magic_circle": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_magic_circle_h": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_FLY_ONLY},
    "tile_merope": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_rarope": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_FLY_ONLY},
    "tile_ftstart": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_ftplant_road": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_ftplant_roadf": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_ftplant_wall": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_FLY_ONLY},
    "tile_bnspck_road": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_toxic": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_toxicroad": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_toxicwall": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_FLY_ONLY},
    "tile_toxichill": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_FLY_ONLY},
    "tile_mpprts_enemy_born": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_FLY_ONLY},
    "tile_puddle": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_ALL, "passableMask": PASSABLE_ALL},
    "tile_steam": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_alchemy_road": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_alchemy_wall": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_FLY_ONLY},
    "tile_rabbithole_in_1": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_rabbithole_out_1": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_rabbithole_out_2": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_replace_road": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_replace_wall": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_FLY_ONLY},
    "tile_act27side": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_act48side": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_FLY_ONLY},
    "tile_dygmny_1": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_dygmny_2": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_dygmny_3": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_RANGED, "passableMask": PASSABLE_FLY_ONLY},
    "tile_volspread": {"heightType": HEIGHT_HIGHLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_FLY_ONLY},
    "tile_sandrope": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_sandrope_2": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
    "tile_richfd": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_MELEE, "passableMask": PASSABLE_ALL},
    "tile_xbdpsea": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_ALL, "passableMask": PASSABLE_ALL},
    "tile_duel_grassland": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_ALL, "passableMask": PASSABLE_ALL},
    "tile_cnvfuse_fbd": {"heightType": HEIGHT_LOWLAND, "buildableType": BUILDABLE_NONE, "passableMask": PASSABLE_ALL},
}

# Verified official Arknights functional tile blackboards (used by set_functional_tile)
TILE_BLACKBOARD_DEFAULTS: dict[str, list[dict[str, Any]]] = {
    "tile_healing": [{"key": "HP_RECOVERY_PER_SEC_BY_MAX_HP_RATIO", "value": 0.03, "valueStr": None}],
    "tile_infection": [
        {"key": "damage", "value": 100.0, "valueStr": None},
        {"key": "atk", "value": 0.5, "valueStr": None},
        {"key": "attack_speed", "value": 50.0, "valueStr": None},
        {"key": "duration", "value": 300.0, "valueStr": None},
    ],
    "tile_volcano": [
        {"key": "damage", "value": 800.0, "valueStr": None},
        {"key": "cd_min", "value": 10.0, "valueStr": None},
        {"key": "cd_max", "value": 15.0, "valueStr": None},
    ],
    "tile_volspread": [
        {"key": "damage", "value": 400.0, "valueStr": None},
        {"key": "cd_min", "value": 8.0, "valueStr": None},
        {"key": "cd_max", "value": 12.0, "valueStr": None},
    ],
    "tile_defup": [{"key": "def", "value": 200.0, "valueStr": None}],
    "tile_defbreak": [{"key": "def", "value": 0.5, "valueStr": None}],
    "tile_corrosion": [{"key": "def", "value": 0.5, "valueStr": None}],
    "tile_corrosion_2": [{"key": "def", "value": 0.5, "valueStr": None}],
    "tile_bigforce": [{"key": "base_force_level", "value": 1.0, "valueStr": None}],
    "tile_gazebo": [
        {"key": "attack_speed", "value": -20.0, "valueStr": None},
        {"key": "atk_scale", "value": 1.7, "valueStr": None},
    ],
    "tile_speedup": [
        {"key": "attack_speed", "value": 25.0, "valueStr": None},
        {"key": "move_speed", "value": 1.5, "valueStr": None},
    ],
    "tile_quicksand": [
        {"key": "move_speed", "value": 0.7, "valueStr": None},
        {"key": "interval", "value": 0.2, "valueStr": None},
        {"key": "falldown_stack_count", "value": 75.0, "valueStr": None},
    ],
    "tile_grvtybtn": [{"key": "activate_block_cnt", "value": 1.0, "valueStr": None}],
    "tile_pollution_road": [
        {"key": "attack_speed", "value": -50.0, "valueStr": None},
        {"key": "damage", "value": 50.0, "valueStr": None},
    ],
    "tile_pollution_wall": [
        {"key": "attack_speed", "value": -50.0, "valueStr": None},
        {"key": "damage", "value": 50.0, "valueStr": None},
    ],
    "tile_woodrd": [{"key": "dynamic", "value": 8.0, "valueStr": None}],
    "tile_ftplant_road": [
        {"key": "interval", "value": 1.0, "valueStr": None},
        {"key": "value", "value": 75.0, "valueStr": None},
        {"key": "tree_target", "value": 1.0, "valueStr": None},
    ],
    "tile_ftplant_roadf": [
        {"key": "interval", "value": 1.0, "valueStr": None},
        {"key": "value", "value": 75.0, "valueStr": None},
        {"key": "tree_target", "value": 1.0, "valueStr": None},
    ],
    "tile_ftplant_wall": [
        {"key": "interval", "value": 1.0, "valueStr": None},
        {"key": "value", "value": 75.0, "valueStr": None},
        {"key": "tree_target", "value": 1.0, "valueStr": None},
    ],
    "tile_toxicroad": [{"key": "dynamic", "value": 1.0, "valueStr": None}],
    "tile_steam": [
        {"key": "damage", "value": 500.0, "valueStr": None},
        {"key": "cd_min", "value": 8.0, "valueStr": None},
        {"key": "cd_max", "value": 12.0, "valueStr": None},
    ],
    "tile_creep": [
        {"key": "cooldown", "value": 12.0, "valueStr": None},
        {"key": "mode", "value": 0.0, "valueStr": None},
    ],
    "tile_creepf": [
        {"key": "cooldown", "value": 12.0, "valueStr": None},
        {"key": "mode", "value": 0.0, "valueStr": None},
    ],
    "tile_yinyang_road": [
        {"key": "dynamic", "value": 0.0, "valueStr": None},
        {"key": "buff_yinyang[diff].atk_scale", "value": 1.4, "valueStr": None},
        {"key": "buff_yinyang[same].atk_scale", "value": 0.6, "valueStr": None},
    ],
    "tile_yinyang_wall": [
        {"key": "dynamic", "value": 0.0, "valueStr": None},
        {"key": "buff_yinyang[diff].atk_scale", "value": 1.4, "valueStr": None},
        {"key": "buff_yinyang[same].atk_scale", "value": 0.6, "valueStr": None},
    ],
    "tile_character": [{"key": "zi_tile_type", "value": 0.0, "valueStr": "Empty"}],
    "tile_act56side_dream_road": [
        {"key": "atk", "value": 0.0, "valueStr": None},
        {"key": "dreamer_periodic_sp", "value": 1.0, "valueStr": None},
        {"key": "interval", "value": 4.0, "valueStr": None},
        {"key": "sp_recovery_per_sec", "value": 0.5, "valueStr": None},
    ],
    "tile_act56side_dream_wall": [
        {"key": "atk", "value": 0.0, "valueStr": None},
        {"key": "dreamer_periodic_sp", "value": 1.0, "valueStr": None},
        {"key": "interval", "value": 4.0, "valueStr": None},
        {"key": "sp_recovery_per_sec", "value": 0.5, "valueStr": None},
    ],
    "tile_flower": [
        {"key": "damage", "value": 600.0, "valueStr": None},
        {"key": "cd_min", "value": 10.0, "valueStr": None},
        {"key": "cd_max", "value": 12.0, "valueStr": None},
    ],
    "tile_sandrope": [{"key": "direction", "value": 0.0, "valueStr": "left"}],
    "tile_sandrope_2": [{"key": "direction", "value": 0.0, "valueStr": "left"}],
}

DEFAULT_ASCII_LEGEND: dict[str, str] = {
    ".": "tile_road",
    ",": "tile_floor",
    "f": "tile_floor",
    "#": "tile_wall",
    "W": "tile_wall",
    "X": "tile_forbidden",
    "F": "tile_forbidden",
    "_": "tile_empty",
    "V": "tile_empty",
    "S": "tile_start",
    "E": "tile_end",
    "H": "tile_hole",
    "O": "tile_hole",
    "~": "tile_deepwater",
    "w": "tile_shallowwater",
    "I": "tile_icestr",
    "+": "tile_healing",
    "g": "tile_grass",
}

_TILE_TO_ASCII: dict[str, str] = {
    "tile_road": ".",
    "tile_floor": ",",
    "tile_wall": "#",
    "tile_forbidden": "X",
    "tile_empty": "_",
    "tile_start": "S",
    "tile_end": "E",
    "tile_hole": "H",
    "tile_deepwater": "~",
    "tile_shallowwater": "w",
    "tile_ice": "I",
    "tile_icestr": "I",
    "tile_healing": "+",
    "tile_grass": "g",
    "tile_reed": "r",
    "tile_telin": ">",
    "tile_telout": "<",
}


def parse_direction(direction: str | int) -> int:
    if isinstance(direction, int) and not isinstance(direction, bool):
        if direction not in (0, 1, 2, 3):
            raise ValueError(f"Direction integer must be 0..3 (UP/RIGHT/DOWN/LEFT), got {direction}")
        return int(direction)
    key = str(direction).strip().lower()
    if key in DIRECTION_MAP:
        return DIRECTION_MAP[key]
    raise ValueError(f"Invalid direction {direction!r}; expected UP/RIGHT/DOWN/LEFT (or 0..3)")


def parse_bitmask(raw: str | int, mapping: Mapping[str, int], label: str) -> int:
    if isinstance(raw, int) and not isinstance(raw, bool):
        return int(raw)
    text = str(raw).strip()
    if not text:
        raise ValueError(f"{label} cannot be empty")
    if text.isdigit():
        return int(text)
    total = 0
    for part in text.replace(",", "|").split("|"):
        tok = part.strip().lower()
        if not tok:
            continue
        if tok not in mapping:
            raise ValueError(
                f"Invalid {label} token {part!r}; expected one of {sorted(mapping.keys())} or int"
            )
        total |= mapping[tok]
    return total


def parse_difficulty_mask(mask: str | int) -> int:
    return parse_bitmask(mask, DIFFICULTY_MASK_MAP, "difficulty_mask")


def parse_profession_mask(mask: str | int) -> int:
    return parse_bitmask(mask, PROFESSION_MASK_MAP, "profession_mask")


def parse_buildable_mask(mask: str | int) -> int:
    return parse_bitmask(mask, BUILDABLE_MASK_MAP, "buildable_mask")


def parse_passable_mask(mask: str | int) -> int:
    return parse_bitmask(mask, PASSABLE_MASK_MAP, "block_mask")


def parse_action_type(action_type: str | int) -> int:
    if isinstance(action_type, int) and not isinstance(action_type, bool):
        if not (0 <= action_type <= 13):
            raise ValueError(f"ActionType integer must be 0..13, got {action_type}")
        return int(action_type)
    key = str(action_type).strip().lower()
    if key in ACTION_TYPE_MAP:
        return ACTION_TYPE_MAP[key]
    raise ValueError(
        f"Invalid action_type {action_type!r}; expected one of {sorted(ACTION_TYPE_MAP.keys())} or 0..13"
    )


def normalize_map_tag(tag: str) -> str:
    raw = str(tag).strip()
    if not raw:
        raise ValueError("map tag cannot be empty")
    low = raw.lower()
    return low if low in _CANONICAL_MAP_TAG_LOWER else raw


def normalize_blackboard(
    bb: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None,
) -> list[dict[str, Any]] | None:
    if bb is None:
        return None
    if isinstance(bb, Mapping):
        out: list[dict[str, Any]] = []
        for k, v in bb.items():
            if isinstance(v, str):
                out.append({"key": str(k), "value": 0.0, "valueStr": v})
            elif v is None:
                out.append({"key": str(k), "value": 0.0, "valueStr": None})
            else:
                out.append({"key": str(k), "value": float(v), "valueStr": None})
        return out
    out_list: list[dict[str, Any]] = []
    for item in bb:
        d = copy.deepcopy(dict(item))
        if "key" not in d:
            continue
        d["key"] = str(d["key"])
        d["value"] = float(d.get("value", 0.0) or 0.0)
        vs = d.get("valueStr")
        d["valueStr"] = None if vs is None else str(vs)
        out_list.append(d)
    return out_list


def make_tile(
    tile_key: str,
    *,
    height_type: int | None = None,
    buildable_type: int | None = None,
    passable_mask: int | None = None,
    player_side_mask: int = 0,
    advanced_buildable_mask: int = 0,
    blackboard: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None = None,
    effects: list[dict[str, Any]] | None = None,
    use_default_blackboard: bool = False,
) -> dict[str, Any]:
    defaults = TILE_DEFAULTS.get(
        tile_key,
        {
            "heightType": HEIGHT_LOWLAND,
            "buildableType": BUILDABLE_NONE,
            "passableMask": PASSABLE_ALL,
        },
    )
    eff_bb = normalize_blackboard(blackboard)
    if eff_bb is None and use_default_blackboard and tile_key in TILE_BLACKBOARD_DEFAULTS:
        eff_bb = copy.deepcopy(TILE_BLACKBOARD_DEFAULTS[tile_key])
    tile_dict: dict[str, Any] = {
        "tileKey": str(tile_key),
        "heightType": int(defaults["heightType"] if height_type is None else height_type),
        "buildableType": int(defaults["buildableType"] if buildable_type is None else buildable_type),
        "passableMask": int(defaults["passableMask"] if passable_mask is None else passable_mask),
        "playerSideMask": int(player_side_mask),
        "blackboard": eff_bb,
        "effects": copy.deepcopy(effects) if effects is not None else None,
    }
    if int(advanced_buildable_mask):
        tile_dict["advancedBuildableMask"] = int(advanced_buildable_mask)
    return tile_dict


def make_checkpoint(
    row: int,
    col: int,
    *,
    cp_type: int = 0,
    wait_time: float = 0.0,
) -> dict[str, Any]:
    return {
        "type": int(cp_type),
        "time": float(wait_time),
        "position": {"row": int(row), "col": int(col)},
        "reachOffset": {"x": 0.0, "y": 0.0},
        "randomizeReachOffset": False,
        "reachDistance": 0.0,
    }


__all__ = [
    "ACTION_TYPE_MAP",
    "BUILDABLE_ALL",
    "BUILDABLE_MASK_MAP",
    "BUILDABLE_MELEE",
    "BUILDABLE_NONE",
    "BUILDABLE_RANGED",
    "CAMERA_VIEW_LEVEL_DEFAULT",
    "CAMERA_VIEW_LEVEL_MAX",
    "CAMERA_VIEW_LEVEL_MEDIUM",
    "CAMERA_VIEW_LEVEL_ULTIMATE",
    "CAMERA_VIEW_LEVEL_UP",
    "DEFAULT_ASCII_LEGEND",
    "DIFFICULTY_ALL",
    "DIFFICULTY_EASY",
    "DIFFICULTY_FOUR_STAR",
    "DIFFICULTY_MASK_MAP",
    "DIFFICULTY_NONE",
    "DIFFICULTY_NORMAL",
    "DIFFICULTY_SIX_STAR",
    "DIRECTION_MAP",
    "HEIGHT_HIGHLAND",
    "HEIGHT_LOWLAND",
    "MOTION_FLY",
    "MOTION_WALK",
    "PASSABLE_ALL",
    "PASSABLE_FLY_ONLY",
    "PASSABLE_MASK_MAP",
    "PASSABLE_NONE",
    "PASSABLE_WALK_ONLY",
    "PROFESSION_ALL",
    "PROFESSION_CASTER",
    "PROFESSION_MASK_MAP",
    "PROFESSION_MEDIC",
    "PROFESSION_NONE",
    "PROFESSION_PIONEER",
    "PROFESSION_SNIPER",
    "PROFESSION_SPECIAL",
    "PROFESSION_SUPPORT",
    "PROFESSION_TANK",
    "PROFESSION_TOKEN",
    "PROFESSION_TRAP",
    "PROFESSION_WARRIOR",
    "TILE_BLACKBOARD_DEFAULTS",
    "TILE_DEFAULTS",
    "_CANONICAL_MAP_TAG_LOWER",
    "_NON_WALKABLE_BFS_KEYS",
    "_TILE_TO_ASCII",
    "make_checkpoint",
    "make_tile",
    "normalize_blackboard",
    "normalize_map_tag",
    "parse_action_type",
    "parse_bitmask",
    "parse_buildable_mask",
    "parse_difficulty_mask",
    "parse_direction",
    "parse_passable_mask",
    "parse_profession_mask",
]
