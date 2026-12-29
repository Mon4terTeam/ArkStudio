#!/usr/bin/env python3
"""Build editable 30x9 Dual-Arena Map (`赤镜曲亭 × 雷阙折雷水田`) for the live Web Map Editor.

Outputs:
  - `ark-battle/state/editor_projects/leizi2_mirrorlake_arena.json`

Architecture (100% official Arknights 2.8.01 assets, ZERO custom-drawn art):
  - **Canvas**: `30×9` (matching official `height=9` flagship Boss stages like `怀黍离 HS-8`,
    `岁的界园志异 b-10`, `不容拒绝`, and `30×9` dual-arena `16-4`), unlocking 7 full playable
    rows (`rows 1..7`) cleanly framed between Top HUD & Bottom Card Dock via `origin_offset`
    pull-back (`dz=-1.49`) with a 4-column Void Chasm (`cols 13..16`) for zero cross-arena bleed!
  - **West Arena — Phase 1「明镜水榭 · 折镜伏雷庭」(`cols 0..12`, `rows 0..8`)**:
    Asymmetric floating-island mirror courtyard (`rogue5_4-3`) carved by 9 penetrating crimson
    mirror-lake coves (zero flat wall-to-wall border rails!). Decoupled Boss P1 north-pavilion
    entry `S_BOSS=(7,4)` descending across translucent unbuildable jade footbridges `,(6,4)` &
    `,(5,5)` with tactical pauses (`5s@(6,5)`, `4s@(4,8)`), contrasted against Lower-Left mobs
    `S2=(2,1)`, Upper-Left flankers `S1=(6,1)`, and North aerial `便符` `F=(7,6)`. Staggered
    highground divides cleanly into:
      * **Greedy Thrones (`d_∞=1`)**: solo center-north pedestal `#(5,6)`, dual-lane pier `#(3,6)`,
        NW L-pavilion `#(5,3..4)+#(4,4)`, and final gate watchtowers `#(4,10), #(2,10)` — maximum
        coverage at direct 3-hop diagonal chain-lightning risk!
      * **Moated Chain-Safe Islands (`d_∞≥2`)**: NE island `#(7,8..10)`, SE island `#(1,9..10)`,
        and West overlook `#(4,1)` — 100% immune to chain jumps from frontline blockers!
  - **East Arena — Phase 2「雷阙镜台 · 折雷水田」(`cols 17..29`, `rows 0..8`)**:
    Dramatic spatial & hydrological shift into a 3-zone `act31side` (怀黍离) real paddy sanctum
    with multi-axis threats (West Floodgate `S_E1=(3,18)` + North-East Dry Causeway Flank
    `S_E2=(7,25)` for `肮` + Aerial Figure-8 `F=(6,18)` for Boss P2!):
      * **West Polluted Crimson Paddy (`rows 1..4, cols 18..21`)**: `pollute=100` (`100/s` linear
        Disorder conduction + `秽`/`田鼷` stealth), guarded by 2 staggered `trap_288_sunmao` (镇岁柱).
      * **East Clean Emerald Paddy (`rows 1..4, cols 23..28`)**: `pollute=0` (`0/s` refuge unless
        `V_MID=(3,22)` or `V_NE=(5,26)` is breached or `肮` dies inside!), guarded by 2 staggered
        `trap_550_xb2ltr` (引雷针, `skill_index=-1`) + SE crimson shelter baffle `#(2,26)`.
      * **North Dry Elevated Jade Veranda (`row 6, cols 20..26`)**: 100% sealed dry stone corridor
        above the paddy basins (zero water mesh) enabling deliberate Boss「通明」baiting & dry
        `肮` interception BEFORE it crosses `V_NE=(5,26)`!
      * Clean asset language: ONLY `2× 镇岁柱 + 2× 引雷针 + 3× 阻流阀` (no `trap_1077_acarm077`!).
  - **Control Layer**:
    Named regions (`west_arena`, `east_arena`, `east_water_pool`, `boss_fly_loop`), explicit
    `components.camera="scripted_move"` (`origin_offset=[-8.5, -0.28, -1.49]`, `move_time=4.5`),
    explicit `components.vision="pollute"`, and `director` rules implementing the 奎隆-style
    5.0s West hold + Boss sky-ascension + 4.5s smooth camera pan + 100% redeploy CD reset!
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
ARK_BATTLE_ROOT = REPO_ROOT / "ark-battle"
sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))
sys.path.insert(0, str(ARK_BATTLE_ROOT / "tools"))

from custom_map_kit.level_builder import TILE_BLACKBOARD_DEFAULTS, TILE_DEFAULTS  # noqa: E402
from map_editor._paths import EDITOR_PROJECTS_DIR  # noqa: E402
from map_editor.project import (  # noqa: E402
    compile_project,
    compute_component_hints,
    extract_editor_lighting_from_theme as _extract_editor_lighting_from_theme,
    normalize_project,
)

PROJECT_NAME = "leizi2_mirrorlake_arena"
WIDTH = 30
HEIGHT = 9


def _make_editor_tile(row: int, col: int, tile_key: str) -> dict[str, Any]:
    defs = TILE_DEFAULTS.get(
        tile_key,
        {"heightType": 0, "buildableType": 0, "passableMask": 3},
    )
    rec: dict[str, Any] = {
        "row": int(row),
        "col": int(col),
        "tile_key": str(tile_key),
        "height_type": int(defs["heightType"]),
        "buildable_type": int(defs["buildableType"]),
        "passable_mask": int(defs["passableMask"]),
    }
    if tile_key in TILE_BLACKBOARD_DEFAULTS:
        rec["blackboard"] = copy.deepcopy(TILE_BLACKBOARD_DEFAULTS[tile_key])
    return rec


def _cp(
    row: int,
    col: int,
    cp_type: int = 0,
    wait: float = 0.0,
    *,
    reach_offset: tuple[float, float] = (0.0, 0.0),
    randomize_reach_offset: bool = False,
    reach_distance: float = 0.0,
) -> dict[str, Any]:
    return {
        "type": int(cp_type),
        "time": float(wait),
        "position": {"row": int(row), "col": int(col)},
        "reachOffset": {"x": float(reach_offset[0]), "y": float(reach_offset[1])},
        "randomizeReachOffset": bool(randomize_reach_offset),
        "reachDistance": float(reach_distance),
    }


def _wait(row: int, col: int, sec: float) -> dict[str, Any]:
    # Official `WAIT_FOR_SECONDS` checkpoint (`type=1`) on the exact tile
    return _cp(row, col, cp_type=1, wait=sec)


def _wait_wave(row: int, col: int, wave_sec: float) -> dict[str, Any]:
    # Official `WAIT_CURRENT_WAVE_TIME` checkpoint (`type=4`): synchronize multi-lane push by wave clock
    return _cp(row, col, cp_type=4, wait=wave_sec)


def _alert(row: int, col: int) -> dict[str, Any]:
    # Official `ALERT` checkpoint (`type=7`): emit tactical alert VFX along route
    return _cp(row, col, cp_type=7, wait=0.0)


def _route(
    start: tuple[int, int],
    end: tuple[int, int],
    checkpoints: list[tuple[int, int] | dict[str, Any]],
    *,
    motion_mode: int = 0,
    allow_diagonal: bool = True,
    spawn_random_range: tuple[float, float] = (0.0, 0.0),
    visit_every_tile_center: bool = False,
    visit_every_node_center: bool = False,
) -> dict[str, Any]:
    cps: list[dict[str, Any]] = []
    for item in checkpoints:
        if isinstance(item, dict):
            cps.append(item)
        else:
            cps.append(_cp(item[0], item[1]))
    return {
        "motionMode": int(motion_mode),
        "startPosition": {"row": int(start[0]), "col": int(start[1])},
        "endPosition": {"row": int(end[0]), "col": int(end[1])},
        "spawnRandomRange": {"x": float(spawn_random_range[0]), "y": float(spawn_random_range[1])},
        "spawnOffset": {"x": 0.0, "y": 0.0},
        "checkpoints": cps,
        "allowDiagonalMove": bool(allow_diagonal),
        "visitEveryTileCenter": bool(visit_every_tile_center),
        "visitEveryNodeCenter": bool(visit_every_node_center),
        "visitEveryCheckPoint": False,
    }


def build_project() -> dict[str, Any]:
    # Start with tile_forbidden everywhere, then carve West Arena, 4-col Void Chasm, East Arena.
    grid: list[list[str]] = [["tile_forbidden" for _ in range(WIDTH)] for _ in range(HEIGHT)]

    def fill_rect(r0: int, c0: int, r1: int, c1: int, tk: str) -> None:
        for r in range(min(r0, r1), max(r0, r1) + 1):
            for c in range(min(c0, c1), max(c0, c1) + 1):
                grid[r][c] = tk

    def set_tiles(coords: list[tuple[int, int]], tk: str) -> None:
        for r, c in coords:
            grid[r][c] = tk

    # =========================================================================
    # 1. WEST ARENA — Phase 1「明镜水榭 · 折镜伏雷庭」(`cols 0..12`, `rows 0..8`)
    #    Asymmetric floating island courtyard with 9 penetrating mirror-lake coves,
    #    floating translucent unbuildable jade bridges, decoupled Boss north entry,
    #    Greedy Thrones (d_∞=1) vs Moated 100% Chain-Safe Islands (d_∞≥2)!
    # =========================================================================
    # Open North & South Mirror Lakes (`r=8` & `r=0`, cols 1..11) + 9 penetrating water coves
    fill_rect(8, 1, 8, 11, "tile_deepwater")
    fill_rect(0, 1, 0, 11, "tile_deepwater")
    set_tiles(
        [
            (7, 5), (7, 7),
            (6, 7), (6, 8), (6, 9),
            (5, 2), (4, 2), (3, 2),
            (2, 8), (2, 9),
            (1, 4), (1, 8),
        ],
        "tile_deepwater",
    )

    # Playable translucent jade walkways (`tile_road`)
    set_tiles(
        [
            (6, 3), (6, 5), (6, 6),
            (5, 7), (5, 8), (5, 9),
            (4, 3), (4, 5), (4, 6), (4, 7), (4, 8), (4, 9),
            (3, 3), (3, 4), (3, 5), (3, 7), (3, 8), (3, 9), (3, 10),
            (2, 3), (2, 4), (2, 5), (2, 6), (2, 7),
        ],
        "tile_road",
    )

    # Anti-spawncamp & floating jade-glass footbridges (`tile_floor`: walkable, unbuildable!)
    set_tiles([(6, 2), (6, 4), (5, 5), (2, 2)], "tile_floor")

    # Staggered asymmetric highground islands (`tile_wall` — ZERO continuous flat rails!)
    set_tiles(
        [
            # NW Terrace & Asymmetric L-Pavilion
            (7, 2), (7, 3), (5, 3), (5, 4), (4, 4),
            # NE Moated 100% Chain-Safe Island (d_∞ >= 2 from all roads!)
            (7, 8), (7, 9), (7, 10),
            # West Overlook (moated behind ~(5..3, 2))
            (4, 1),
            # Greedy Central Thrones (d_∞ = 1 from chokes -> high coverage vs 3-hop chain!)
            (5, 6), (3, 6),
            # East Watchtower & Final Gate Towers
            (5, 10), (4, 10), (4, 11), (2, 10), (2, 11),
            # SW Terrace, South Terrace & SE Moated 100% Chain-Safe Island (d_∞ >= 2!)
            (1, 2), (1, 3), (1, 5), (1, 6), (1, 7), (1, 9), (1, 10),
        ],
        "tile_wall",
    )

    # Decoupled Spawns & Protection Goal
    grid[7][4] = "tile_start"     # S_BOSS: Boss P1 North Crimson Pavilion Entry!
    grid[6][1] = "tile_start"     # S1: Upper-Left Flankers
    grid[2][1] = "tile_start"     # S2: Lower-Left Main Mobs & Cross-Cut
    grid[7][6] = "tile_flystart"  # F: North Aerial `便符` harassing NE Safe Island!
    grid[3][11] = "tile_end"      # E_WEST: East Courtyard Gate

    # =========================================================================
    # 2. VOID CHASM (`cols 13..16`, `rows 0..8` — 4 full cols, ZERO cross-arena bleed!)
    # =========================================================================
    fill_rect(0, 13, 8, 16, "tile_empty")

    # =========================================================================
    # 3. EAST ARENA — Phase 2「雷阙镜台 · 折雷水田」(`cols 17..29`, `rows 0..8`)
    #    3-Zone Hydrological Sanctum:
    #      - West Crimson Polluted Paddy (`rows 1..4, cols 18..21`, pollute=100)
    #      - East Clean Emerald Paddy (`rows 1..4, cols 23..28`, pollute=0)
    #      - North Dry Elevated Jade Veranda (`row 6, cols 20..26`, 100% DRY!)
    #    Multi-Axis Spawns: West Floodgate `S_E1=(3,18)` + NE Flank `S_E2=(7,25)` + Sky `F=(6,18)`!
    # =========================================================================
    # North decorative clean emerald irrigation canals (sealed by row 7 + Gatehouse (8,25)!)
    fill_rect(8, 19, 8, 24, "tile_deepwater")
    fill_rect(8, 26, 8, 27, "tile_deepwater")

    # Zone C: Elevated Dry Jade Veranda (`row 6, cols 20..26`, sealed by V_NW=(5,21) & V_NE=(5,26)!)
    fill_rect(6, 20, 6, 26, "tile_road")

    # Zone A: West Polluted Crimson Paddy (irregular octagonal basin, cols 18..21, rows 1..4)
    set_tiles(
        [
            (4, 20), (4, 21),
            (3, 20), (3, 21),
            (2, 19), (2, 20), (2, 21),
            (1, 20), (1, 21),
        ],
        "tile_road",
    )
    grid[3][19] = "tile_floor"  # Anti-spawncamp flooded approach right outside S_E1=(3,18)!

    # Zone B: East Clean Emerald Paddy (irregular basin w/ SE sheltered pocket (2,27)!)
    set_tiles(
        [
            (4, 23), (4, 24), (4, 25), (4, 26), (4, 27),
            (3, 23), (3, 24), (3, 25), (3, 26), (3, 27),
            (2, 23), (2, 24), (2, 25), (2, 27),
            (1, 23), (1, 24), (1, 25),
        ],
        "tile_road",
    )

    # 3 Hydrological Sluice Bottlenecks (walkable `tile_road` hosting `trap_139_dhtl`!)
    set_tiles([(5, 21), (3, 22), (5, 26)], "tile_road")

    # Asymmetric Crimson Highground Piers, Balcony & SE Ricochet Shelter Baffle `#(2,26)`
    set_tiles(
        [
            # North Rim (broken by lantern `(7,23)`, `S_E2=(7,25)`, & willow corners `(7,19),(7,27)`)
            (7, 20), (7, 21), (7, 22), (7, 24), (7, 26),
            # Veranda Bookends
            (6, 19), (6, 27), (6, 28),
            # Row 5 Sluice Frame + Grand Balcony `(5,22..24)` (broken by focal lantern `(5,25)`!)
            (5, 19), (5, 20), (5, 22), (5, 23), (5, 24), (5, 27),
            # West & East Flank Piers + Central Sluice Spine `(4,22),(2,22),(1,22)` + SE Shelter Baffle `(2,26)`
            (4, 18), (4, 19), (4, 22), (4, 28),
            (2, 18), (2, 22), (2, 26), (2, 28),
            (1, 19), (1, 22), (1, 26), (1, 27),
        ],
        "tile_wall",
    )

    # Multi-Axis East Spawns & Protection Goal
    grid[3][18] = "tile_start"     # S_E1: West Floodgate Entry (into Crimson Paddy)
    grid[7][25] = "tile_start"     # S_E2: North-East Dry Causeway Flank (`肮` & `靳天师`!)
    grid[6][18] = "tile_flystart"  # F_E: Boss P2 & `便符` Aerial Figure-8 Entry!
    grid[3][28] = "tile_end"       # E_EAST: East Mirror Sanctum Gate

    # Serialize tiles in canonical row-major order
    tiles: list[dict[str, Any]] = [
        _make_editor_tile(r, c, grid[r][c])
        for r in range(HEIGHT)
        for c in range(WIDTH)
    ]

    # =========================================================================
    # 4. 3D CELL BRUSHES (100% official `rogue5_4-3` & `act31side` brushes)
    # =========================================================================
    brushes: list[dict[str, Any]] = []

    # West Arena walkways + bridges: translucent pale-jade mirror-lake glass tiles floating over mirror water!
    for r in range(1, 8):
        for c in range(1, 12):
            if grid[r][c] in ("tile_road", "tile_floor"):
                brushes.append(
                    {
                        "row": r,
                        "col": c,
                        "brush_id": "s_playground_ground_7c3b17256d",
                        "theme": "rogue5_4-3",
                        "rotation_deg": 0.0,
                        "z_offset": 0.0,
                    }
                )

    # East Arena North Dry Jade Veranda (`row 6, cols 20..26`): translucent jade pavilion walkway (ZERO mud/water!)
    for c in range(20, 27):
        brushes.append(
            {
                "row": 6,
                "col": c,
                "brush_id": "s_playground_ground_7c3b17256d",
                "theme": "rogue5_4-3",
                "rotation_deg": 0.0,
                "z_offset": 0.0,
            }
        )

    # East Arena Flooded 怀黍离 Paddy Water Basins (`rows 1..4`, West cols 19..21 & East cols 23..27):
    # Authentic `act31side` submerged paddy soil & lush green rice seedlings along south rim!
    paddy_mud_brushes = [
        "s_playground_low_9169ac4e3b",
        "s_playground_low_14a824cd7c",
        "s_playground_low_703269fa56",
        "s_playground_low_1395a25dd4",
    ]
    for r in range(1, 5):
        for c in range(19, 28):
            if grid[r][c] in ("tile_road", "tile_floor") and c != 22:
                if r == 1:
                    bid = "s_playground_patch_983ef813d3"  # Submerged green rice seedlings along south rim
                else:
                    bid = paddy_mud_brushes[(r * 3 + c) % len(paddy_mud_brushes)]
                brushes.append(
                    {
                        "row": r,
                        "col": c,
                        "brush_id": bid,
                        "theme": "act31side",
                        "rotation_deg": 0.0,
                    }
                )

    # =========================================================================
    # 5. OFFICIAL WATERS (`rogue5_4-3` Mirror Lake + `act31side` Twin Paddy Pools + Canals)
    # =========================================================================
    waters: list[dict[str, Any]] = [
        # West Arena: official mirror-lake reflective crimson water underneath translucent jade walkways & coves
        {
            "name": "west_mirrorlake_red",
            "r0": 0,
            "c0": 1,
            "r1": 8,
            "c1": 11,
            "water": "rogue5_4-3:MT_MirrorLakeRed_water01",
            "surface_z": 0.14,
            "basin_depth": 0.55,
        },
        # East Arena West Basin: 怀黍离 polluted wine-crimson paddy water (`init_pollut_value="3,20:100"`)
        {
            "name": "east_paddy_polluted_west",
            "r0": 1,
            "c0": 19,
            "r1": 4,
            "c1": 21,
            "water": "act31side:MT_Cropland_water",
            "surface_z": -0.025,
            "basin_depth": 0.0,
        },
        # East Arena East Basin: 怀黍离 clean sky-reflecting emerald paddy water (`pollute=0`)
        {
            "name": "east_paddy_clean_east",
            "r0": 1,
            "c0": 23,
            "r1": 4,
            "c1": 27,
            "water": "act31side:MT_Cropland_water",
            "surface_z": -0.025,
            "basin_depth": 0.0,
        },
        # East Arena North Clean Canals (split cleanly by Gatehouse `(8,25)`)
        {
            "name": "east_north_canal_w",
            "r0": 8,
            "c0": 19,
            "r1": 8,
            "c1": 24,
            "water": "act31side:MT_Cropland_water",
            "surface_z": 0.06,
            "basin_depth": 0.45,
        },
        {
            "name": "east_north_canal_e",
            "r0": 8,
            "c0": 26,
            "r1": 8,
            "c1": 27,
            "water": "act31side:MT_Cropland_water",
            "surface_z": 0.06,
            "basin_depth": 0.45,
        },
    ]

    # =========================================================================
    # 6. OFFICIAL 4-LAYER 3D PROPS (`rogue5_4-3` bigting eaves, balustrades, lanterns,
    #    water-stairs, dense organic lotus clusters + `act31side` weeping willows)
    # =========================================================================
    def _prop(
        name: str,
        prop_id: str,
        row: int,
        col: int,
        *,
        theme: str = "rogue5_4-3",
        offset: list[float] | None = None,
        rot: float = 0.0,
        scale: float = 1.0,
    ) -> dict[str, Any]:
        return {
            "name": name,
            "prop_id": prop_id,
            "theme": theme,
            "row": int(row),
            "col": int(col),
            "align": "base_on_surface",
            "offset": offset or [0.0, 0.0, 0.0],
            "rotation_deg": [0.0, 0.0, float(rot)],
            "scale": [float(scale), float(scale), float(scale)],
        }

    props: list[dict[str, Any]] = [
        # --- Layer 1: Outer Macro-Silhouette Grand Pavilion Eaves (outside playable grid!) ---
        _prop("west_bigting_nw", "s_outworld_bigting_9409c7f46c", 8, 0, offset=[-0.45, 0.25, 0.0], scale=0.72),
        _prop("west_bigting_ne", "s_outworld_bigting_6bd382f763", 8, 12, offset=[0.35, 0.20, 0.0], rot=90.0, scale=0.62),
        _prop("east_bigting_nw", "s_outworld_bigting_9409c7f46c", 8, 17, offset=[-0.35, 0.20, 0.0], scale=0.68),
        _prop("east_bigting_ne", "s_outworld_bigting_6bd382f763", 8, 29, offset=[0.35, 0.20, 0.0], rot=90.0, scale=0.62),

        # --- Layer 2: West Arena Architectural Balustrade Railings framing Mirror Coves ---
        _prop("west_rail_ne_cove_1", "s_outworld_kweilan_178a060076", 5, 7, offset=[0.0, 0.44, 0.0]),
        _prop("west_rail_ne_cove_2", "s_outworld_kweilan_178a060076", 5, 8, offset=[0.0, 0.44, 0.0]),
        _prop("west_rail_ne_cove_3", "s_outworld_kweilan_178a060076", 5, 9, offset=[0.0, 0.44, 0.0]),
        _prop("west_rail_se_cove_1", "s_outworld_kweilan_178a060076", 3, 8, offset=[0.0, -0.44, 0.0]),
        _prop("west_rail_se_cove_2", "s_outworld_kweilan_178a060076", 3, 9, offset=[0.0, -0.44, 0.0]),
        _prop("west_rail_w_cove", "s_outworld_kweilan_8e12dfbb22", 4, 3, offset=[-0.44, 0.0, 0.0]),

        # --- Layer 3: West Arena Asymmetric Lantern Pavilions, Bonsai & Scholar's Rocks ---
        _prop("west_lantern_cove_ne", "s_outworld_ltingzi_bd8a8ddbd1", 6, 10, scale=0.86),
        _prop("west_lantern_nw_rim", "s_outworld_ltingzi_2fb505b721", 7, 1, scale=0.72),
        _prop("west_lantern_ne_corner", "s_outworld_ltingzi_ea34e7d32e", 7, 11, scale=0.78),
        _prop("west_bonsai_sw", "s_outworld_item_4defd05ff3", 1, 1, scale=0.82),
        _prop("west_basin_se", "s_outworld_item_8691f7bcc6", 1, 11, scale=0.82),
        _prop("west_rock_w", "s_outworld_stone_baa24d26f4", 3, 1, rot=18.0, scale=0.80),
        _prop("west_rock_se", "s_outworld_stone_bf794cc7e1", 0, 12, rot=-22.0, scale=0.82),

        # --- Layer 4: West Arena Organic Multi-Piece Lotus Blossom & Leaf Clusters ---
        # Cluster A: NE Mirror Cove `(6, 7..9)`
        _prop("west_lotus_ne0", "s_outworld_lianhua_d447d0ea1c", 6, 7, offset=[0.12, -0.05, -0.02], rot=-22.0, scale=1.08),
        _prop("west_leaf_ne0", "s_outworld_heyel_1750afcf4e", 6, 7, offset=[-0.18, 0.16, -0.02], rot=30.0, scale=0.98),
        _prop("west_lotus_ne1", "s_outworld_lianhua_8a7299210e", 6, 8, offset=[0.08, 0.06, -0.02], rot=18.0, scale=1.18),
        _prop("west_leaf_ne1", "s_outworld_heyel_8ba40456e0", 6, 8, offset=[-0.26, -0.14, -0.02], rot=-24.0, scale=1.05),
        _prop("west_leaf_ne2", "s_outworld_heyel_aec03cfa27", 6, 9, offset=[-0.12, 0.14, -0.02], rot=42.0, scale=0.98),
        _prop("west_lotus_ne2", "s_outworld_lianhua_aab8017353", 6, 9, offset=[0.22, -0.12, -0.02], rot=-35.0, scale=1.02),
        # Cluster B: SE Mirror Cove `(2, 8..9)`
        _prop("west_lotus_se0", "s_outworld_lianhua_8a7299210e", 2, 8, offset=[-0.14, 0.10, -0.02], rot=-12.0, scale=1.08),
        _prop("west_lotus_se1", "s_outworld_lianhua_d447d0ea1c", 2, 9, offset=[-0.06, 0.08, -0.02], rot=32.0, scale=1.15),
        _prop("west_leaf_se1", "s_outworld_heyel_df373b2213", 2, 8, offset=[0.20, -0.10, -0.02], rot=-15.0, scale=1.02),
        _prop("west_leaf_se2", "s_outworld_heye_7c58431d4f", 2, 9, offset=[0.24, -0.20, -0.02], rot=68.0, scale=0.95),
        # Cluster C: West Mirror Cove `(5..3, 2)`
        _prop("west_lotus_w1", "s_outworld_lianhua_757ba16179", 4, 2, offset=[0.05, 0.12, -0.02], rot=-40.0, scale=1.12),
        _prop("west_leaf_w1", "s_outworld_heyel_1750afcf4e", 3, 2, offset=[-0.10, 0.16, -0.02], rot=22.0, scale=1.02),
        _prop("west_leaf_w2", "s_outworld_heye_b6f43dd793", 5, 2, offset=[0.12, -0.14, -0.02], rot=55.0, scale=0.95),
        # Cluster D: North & South Outer Mirror Lake
        _prop("west_lotus_n1", "s_outworld_lianhua_8a7299210e", 8, 3, offset=[0.0, -0.08, -0.02], rot=12.0, scale=1.20),
        _prop("west_leaf_n1", "s_outworld_heyel_8ba40456e0", 8, 4, offset=[-0.18, 0.06, -0.02], rot=-28.0, scale=1.08),
        _prop("west_lotus_n2", "s_outworld_lianhua_aab8017353", 8, 9, offset=[0.06, -0.06, -0.02], rot=48.0, scale=1.18),
        _prop("west_leaf_n2", "s_outworld_heyel_c620fbb1e1", 8, 8, offset=[0.16, 0.10, -0.02], rot=14.0, scale=1.02),
        _prop("west_lotus_s1", "s_outworld_lianhua_d447d0ea1c", 0, 3, offset=[0.0, 0.08, -0.02], rot=-30.0, scale=1.18),
        _prop("west_leaf_s1", "s_outworld_heyel_df373b2213", 0, 4, offset=[-0.14, -0.04, -0.02], rot=25.0, scale=1.06),
        _prop("west_lotus_s2", "s_outworld_lianhua_757ba16179", 0, 8, offset=[0.08, 0.06, -0.02], rot=58.0, scale=1.16),
        _prop("west_leaf_s2", "s_outworld_heyel_aec03cfa27", 0, 9, offset=[-0.18, -0.08, -0.02], rot=-18.0, scale=1.04),

        # --- East Arena Architectural Landmarks, Dry Veranda Railings & 怀黍离 Weeping Willows ---
        # Focal Crimson Lantern Pavilion right beside `V_NE=(5,26)` breaking up the Grand Balcony!
        _prop("east_lantern_balcony_ne", "s_outworld_ltingzi_bd8a8ddbd1", 5, 25, scale=0.86),
        _prop("east_lantern_north_mid", "s_outworld_ltingzi_2fb505b721", 7, 23, scale=0.76),
        _prop("east_lantern_gatehouse", "s_outworld_ltingzi_ea34e7d32e", 8, 25, scale=0.84),
        _prop("east_lantern_sw", "s_outworld_ltingzi_ea34e7d32e", 1, 18, scale=0.82),
        _prop("east_bonsai_se", "s_outworld_item_4defd05ff3", 0, 27, scale=0.84),
        _prop("east_basin_sw", "s_outworld_item_8691f7bcc6", 0, 20, scale=0.84),
        _prop("east_rock_south", "s_outworld_stone_baa24d26f4", 0, 23, rot=12.0, scale=0.85),
        # Low jade balustrade railings framing the Dry Jade Veranda (`row 6`) above the paddy basins!
        _prop("east_veranda_rail_1", "s_outworld_kweilan_178a060076", 6, 22, offset=[0.0, -0.44, 0.0]),
        _prop("east_veranda_rail_2", "s_outworld_kweilan_178a060076", 6, 23, offset=[0.0, -0.44, 0.0]),
        _prop("east_veranda_rail_3", "s_outworld_kweilan_178a060076", 6, 24, offset=[0.0, -0.44, 0.0]),
        # Authentic `act31side` weeping willows framing the East irrigation terraces!
        _prop("east_willow_nw", "s_outworld_transparent_leaf_52b61b40a1", 7, 19, theme="act31side", offset=[0.05, 0.08, 0.0], scale=0.78),
        _prop("east_willow_ne", "s_outworld_transparent_leaf_9ddff30301", 7, 27, theme="act31side", offset=[-0.05, 0.08, 0.0], scale=0.80),
        _prop("east_willow_se", "s_outworld_transparent_leaf_713970d363", 1, 28, theme="act31side", offset=[0.06, -0.05, 0.0], scale=0.82),
    ]

    # =========================================================================
    # 7. COHESIVE EAST ARENA TRAPS (ZERO `trap_1077_acarm077`!)
    #    - 2x `trap_288_sunmao` (镇岁柱, staggered West Crimson pinball bumpers)
    #    - 2x `trap_550_xb2ltr` (引雷针, `skill_index=-1`, staggered East Clean bumpers)
    #    - 3x `trap_139_dhtl` (阻流阀, `skill_index=1`, sealing West Crimson / East Clean / Dry Veranda!)
    # =========================================================================
    traps: list[dict[str, Any]] = [
        # West Polluted Crimson Paddy — 2x 镇岁柱 (asymmetric diagonal bumpers!)
        {
            "trap_id": "trap_288_sunmao",
            "row": 4,
            "col": 20,
            "direction": "RIGHT",
            "hidden": False,
            "alias": "pillar_sunmao_nw",
            "skill_index": 0,
            "main_skill_lvl": 1,
        },
        {
            "trap_id": "trap_288_sunmao",
            "row": 2,
            "col": 21,
            "direction": "RIGHT",
            "hidden": False,
            "alias": "pillar_sunmao_sw",
            "skill_index": 0,
            "main_skill_lvl": 1,
        },
        # East Clean Emerald Paddy — 2x 引雷针 (asymmetric diagonal bumpers, skill_index=-1!)
        {
            "trap_id": "trap_550_xb2ltr",
            "row": 4,
            "col": 24,
            "direction": "LEFT",
            "hidden": False,
            "alias": "pillar_xb2ltr_ne",
            "skill_index": -1,
            "main_skill_lvl": 1,
        },
        {
            "trap_id": "trap_550_xb2ltr",
            "row": 2,
            "col": 25,
            "direction": "LEFT",
            "hidden": True,
            "alias": "pillar_xb2ltr_se",
            "skill_index": -1,
            "main_skill_lvl": 1,
        },
        # 3x Official `act31side` Sluice Valves isolating West Crimson / East Clean / North Dry Veranda!
        {
            "trap_id": "trap_139_dhtl",
            "row": 5,
            "col": 21,
            "direction": "DOWN",
            "hidden": False,
            "alias": "sluice_nw_veranda",
            "skill_index": 1,
            "main_skill_lvl": 1,
        },
        {
            "trap_id": "trap_139_dhtl",
            "row": 3,
            "col": 22,
            "direction": "LEFT",
            "hidden": False,
            "alias": "sluice_mid_dam",
            "skill_index": 1,
            "main_skill_lvl": 1,
        },
        {
            "trap_id": "trap_139_dhtl",
            "row": 5,
            "col": 26,
            "direction": "DOWN",
            "hidden": False,
            "alias": "sluice_ne_flank",
            "skill_index": 1,
            "main_skill_lvl": 1,
        },
    ]

    # =========================================================================
    # 8. NAMED REGIONS, VARS & PURE-C++20 30Hz LEVEL DIRECTOR
    # =========================================================================
    regions: dict[str, dict[str, Any]] = {
        "west_arena": {
            "rects": [[0, 0, 8, 12]],
            "tiles": [],
        },
        "east_arena": {
            "rects": [[0, 17, 8, 29]],
            "tiles": [],
        },
        "east_water_pool": {
            "rects": [
                [1, 19, 4, 21],  # West Polluted Crimson Paddy Basin
                [1, 23, 4, 27],  # East Clean Emerald Paddy Basin
            ],
            "tiles": [],
        },
        "east_dry_veranda": {
            "rects": [[6, 20, 6, 26]],
            "tiles": [],
        },
        "boss_fly_loop": {
            "rects": [],
            "tiles": [[6, 20], [4, 23], [2, 26], [5, 26], [3, 20], [2, 22]],
        },
    }

    phase2_actions: list[dict[str, Any]] = [
        {"delay": 0.0, "action": "var.set", "key": "phase", "value": 2},
        {"delay": 0.0, "action": "camera.shake", "duration": 0.55, "intensity": 0.25},
        # Clear any remaining Act-1 wave immediately so speed-killing Boss P1 never leaks mobs into locked West!
        {"delay": 0.0, "action": "waves.skip_wave"},
        # Opera.KillAllEnemy(NORMAL|ELITE) parity: wipe all West mobs while keeping Boss P1 alive for sky ascension,
        # and force-withdraw West allies with 100% redeploy CD reset!
        {
            "delay": 0.0,
            "action": "units.clear",
            "region": "west_arena",
            "characters": {"mode": "force_withdraw", "respawn_ratio": 0.0},
            "enemies": {"mode": "kill", "enemy_level_mask": ["NORMAL", "ELITE"]},
        },
        {
            "delay": 0.0,
            "action": "tile.set_state",
            "region": "west_arena",
            "buildable": "NONE",
            "passable": False,
            "visible": True,
            "block_input": True,
        },
        # At t=5.0s (right after Boss P1 ascends at t=4.5s), unlock East & glide smoothly over 3.5s!
        {
            "delay": 5.0,
            "action": "tile.set_state",
            "region": "east_arena",
            "restore_initial": True,
            "visible": True,
            "block_input": False,
        },
        # Awaken the hidden SE East Lightning Rod on-map via native BattleController.SpawnPredefinedInstanceByAlias!
        {
            "delay": 5.2,
            "action": "predefined.activate",
            "alias": "pillar_xb2ltr_se",
        },
        {
            "delay": 5.0,
            "action": "camera.move",
            "offset": [8.5, -0.88, -1.72],
            "duration": 3.5,
            "tween": True,
        },
        {
            "delay": 5.0,
            "action": "lighting.set",
            "exposure": 1.38,
            "dir_color": [0.78, 0.88, 1.0],
            "dir_intensity": 1.18,
            "ambient_scale": 0.80,
            "duration": 3.5,
        },
        {
            "delay": 5.0,
            "action": "audio.play_bgm",
            "bgm": "bat_boss_minima",
        },
        {
            "delay": 5.5,
            "action": "waves.trigger_branch",
            "branch": "east_phase2_wave",
            "loop": False,
        },
    ]

    director: list[dict[str, Any]] = [
        {
            "id": "phase1_lock_east",
            "once": True,
            "on": {"event": "battle_start"},
            "do": [
                {"delay": 0.0, "action": "var.set", "key": "phase", "value": 1},
                {
                    "delay": 0.0,
                    "action": "tile.set_state",
                    "region": "east_arena",
                    "buildable": "NONE",
                    "passable": False,
                    "visible": True,
                    "block_input": True,
                },
            ],
        },
        {
            "id": "phase2_shift_to_east",
            "once": True,
            "on": {"event": "unit_hp_below", "unit": "enemy_boss_leizi2", "ratio": 0.00005},
            "if": [{"var": "phase", "op": "eq", "value": 1}],
            "do": copy.deepcopy(phase2_actions),
        },
        {
            "id": "phase2_shift_to_east_signal",
            "once": True,
            "on": {"event": "custom_event", "name": "enter_phase2"},
            "if": [{"var": "phase", "op": "eq", "value": 1}],
            "do": copy.deepcopy(phase2_actions),
        },
        {
            "id": "phase2_hp78",
            "once": True,
            "on": {"event": "unit_hp_below", "unit": "enemy_boss_leizi2_p2", "ratio": 0.78},
            "if": [{"var": "phase", "op": "eq", "value": 2}],
            "do": [
                {"delay": 0.0, "action": "camera.shake", "duration": 0.28, "intensity": 0.12},
                {
                    "delay": 1.0,
                    "action": "waves.trigger_branch",
                    "branch": "east_phase2_hp78",
                    "loop": False,
                },
            ],
        },
        {
            "id": "phase2_hp42",
            "once": True,
            "on": {"event": "unit_hp_below", "unit": "enemy_boss_leizi2_p2", "ratio": 0.42},
            "if": [{"var": "phase", "op": "eq", "value": 2}],
            "do": [
                {"delay": 0.0, "action": "camera.shake", "duration": 0.35, "intensity": 0.16},
                {
                    "delay": 1.0,
                    "action": "waves.trigger_branch",
                    "branch": "east_phase2_hp42",
                    "loop": False,
                },
            ],
        },
        {
            "id": "phase2_boss_dead",
            "once": True,
            "on": {"event": "unit_dead", "unit": "enemy_boss_leizi2_p2"},
            "if": [{"var": "phase", "op": "eq", "value": 2}],
            "do": [
                {"delay": 0.0, "action": "var.set", "key": "phase", "value": 3},
            ],
        },
    ]

    # =========================================================================
    # 9. AUTHENTIC 3-TONE LIGHTING (`rogue5_4-3` Moonlit Vermilion Twilight -> East Storm Contrast)
    # =========================================================================
    lighting = _extract_editor_lighting_from_theme("rogue5_4-3")
    lighting["exposure"] = 1.78
    lighting["sun_color"] = [0.96, 0.95, 1.0]
    lighting["sun_intensity"] = 1.08
    lighting["shadow_strength"] = 0.36
    lighting["backdrop_color"] = [0.16, 0.14, 0.22]

    lights: list[dict[str, Any]] = [
        # West Arena: vermilion crimson mirror-lake pools + tight golden pavilion lanterns
        {
            "name": "west_vermilion_pool_ne",
            "kind": "point",
            "row": 6,
            "col": 8,
            "color": [0.92, 0.30, 0.24],
            "intensity": 2.4,
            "range": 5.5,
            "height": 2.4,
        },
        {
            "name": "west_vermilion_pool_sw",
            "kind": "point",
            "row": 3,
            "col": 3,
            "color": [0.90, 0.28, 0.24],
            "intensity": 2.2,
            "range": 5.2,
            "height": 2.4,
        },
        {
            "name": "west_lantern_gold_ne",
            "kind": "point",
            "row": 6,
            "col": 10,
            "color": [1.0, 0.74, 0.32],
            "intensity": 2.1,
            "range": 3.4,
            "height": 1.8,
        },
        {
            "name": "west_lantern_gold_nw",
            "kind": "point",
            "row": 7,
            "col": 1,
            "color": [1.0, 0.72, 0.30],
            "intensity": 2.0,
            "range": 3.4,
            "height": 1.8,
        },
        # East Arena: cool thunder-cyan basin shimmer + warm balcony lantern accent
        {
            "name": "east_thunder_pool_glow",
            "kind": "point",
            "row": 3,
            "col": 24,
            "color": [0.64, 0.90, 1.0],
            "intensity": 1.8,
            "range": 6.5,
            "height": 2.5,
        },
        {
            "name": "east_balcony_lantern_ne",
            "kind": "point",
            "row": 5,
            "col": 25,
            "color": [1.0, 0.72, 0.34],
            "intensity": 1.9,
            "range": 3.8,
            "height": 1.9,
        },
    ]

    # =========================================================================
    # 10. AUTHENTIC 怀黍离 + 炎国 ENEMIES (2.8.01 overwrittenData), SYNCHRONIZED ROUTES,
    #     MULTI-WAVE/MULTI-FRAGMENT ACT 1, BRANCH ACT 2 & LAYER 4 AFFIXES / CRISIS POOL
    # =========================================================================
    enemies: list[dict[str, Any]] = [
        # 自定义领袖敌军 (`boss_leizi2.manifest.json`)
        {"id": "enemy_boss_leizi2", "level": 0},      # 司霆惊蛰 (P1)
        {"id": "enemy_boss_leizi2_p2", "level": 0},   # 司霆惊蛰 (P2)
        # 炎国敌军 (`ro5` / `act49side`) — 使用真实 2.8.01 可覆写字段精调行为
        {
            "id": "enemy_2102_dytmbr",
            "level": 0,
            "overrides": {
                # 皮书生：血量低于 55% 即吞符回血（原 40%），更早与便符联动
                "talentBlackboard": {"Eat.hp_ratio": 0.55},
            },
        },
        {
            "id": "enemy_2103_dykens",
            "level": 0,
            "overrides": {
                # 平剑客：重量提升至 4，初始与上限便符增至 4 张（spData 覆写）
                "massLevel": 4,
                "spData": {"maxSp": 4, "initSp": 4},
            },
        },
        {
            "id": "enemy_2104_dycast",
            "level": 0,
            "overrides": {
                # 靳天师：缩短全图贴符技能 GlobalAttack 初动与冷却（20s/20s -> 12s/16s）
                "skills": [
                    {"prefabKey": "GlobalAttack", "initCooldown": 12.0, "cooldown": 16.0},
                ],
            },
        },
        {"id": "enemy_10165_tjggb", "level": 0},   # 挽弓
        {"id": "enemy_2101_dyspll", "level": 0},   # 便符 (FLY)
        {"id": "enemy_2121_dyspl2", "level": 0},   # 附着便符 (必须预注册 enemyDbRefs!)
        # 怀黍离病害敌军 (`act31side`)
        {"id": "enemy_1390_dhsbr", "level": 0},    # 秽 (病害隐匿)
        {"id": "enemy_1391_dhbow", "level": 0},    # 蚀 (远程病害)
        {
            "id": "enemy_1392_dhshld",
            "level": 0,
            "overrides": {
                # 肮 (ELITE)：2 阻挡重装体 + 晕眩/沉睡免疫 + 倒地病害扩散加重至 25，强调东北干廊(6,25)拦截
                "massLevel": 4,
                "blockVolume": 2,
                "immunities": {"stunImmune": True, "sleepImmune": True},
                "talentBlackboard": {"Passive.extra_value": 25.0},
            },
        },
        {
            "id": "enemy_1394_dhzts",
            "level": 0,
            "overrides": {
                # 瘴 (ELITE)：冻结/浮空免疫 + 重生更快(4.0s)且吸污护甲加成提升至 +45%
                "immunities": {"frozenImmune": True, "levitateImmune": True},
                "talentBlackboard": {"Reborning.duration": 4.0, "Reborning.def_add": 0.45},
            },
        },
        {
            "id": "enemy_1395_dhxts",
            "level": 0,
            "overrides": {
                # 田鼷：略提移速(2.1)与咬阀射程(0.7)，制造阻流阀防守紧迫感
                "moveSpeed": 2.1,
                "rangeRadius": 0.7,
            },
        },
    ]

    # West Arena routes — 5 purpose-built lanes (ALL start with MOVE(0) — zero 2.8.01 NRE!)
    routes: list[dict[str, Any]] = [
        # routes[0]: Boss P1 御道 — North Pavilion (7,4) -> 6s overlook @(6,5) + ALERT -> Jade Bridge (5,5) -> 6s centerpiece duel @(4,8) -> Gate (3,11)
        _route(
            (7, 4),
            (3, 11),
            [
                (6, 4),
                (6, 5),
                _wait(6, 5, 6.0),
                _alert(6, 5),
                (5, 5),
                (4, 5),
                (4, 8),
                _wait(4, 8, 6.0),
                (3, 8),
                (3, 10),
            ],
        ),
        # routes[1]: Upper Jade Bridge Flank S1(6,1) -> (6,5) -> (5,5) -> Central Plaza -> Gate (3,11)
        _route(
            (6, 1),
            (3, 11),
            [
                (6, 2),
                (6, 5),
                (5, 5),
                (4, 5),
                _cp(4, 9, reach_offset=(0.0, 0.08), randomize_reach_offset=True),
                (3, 9),
                (3, 10),
            ],
            spawn_random_range=(0.12, 0.12),
        ),
        # routes[2]: Lower Promenade Mainline S2(2,1) -> (2,7) -> turns N@(3,7) -> Gate (3,11)
        _route(
            (2, 1),
            (3, 11),
            [(2, 2), (2, 7), (3, 7), (3, 10)],
            spawn_random_range=(0.10, 0.10),
        ),
        # routes[3]: NW Pavilion Anchor (`靳天师`) — camps 12s @(4,3) + ALERT casting GlobalAttack before joining plaza!
        _route(
            (2, 1),
            (3, 11),
            [
                (2, 2),
                (2, 3),
                (4, 3),
                _alert(4, 3),
                _wait(4, 3, 12.0),
                (3, 3),
                (3, 5),
                (4, 5),
                (4, 8),
                (3, 8),
                (3, 10),
            ],
            visit_every_node_center=True,
        ),
        # routes[4]: North Aerial `便符` F(7,6) -> 2.5s hover warning @(6,8) over NE Moated Safe Island -> Gate (3,11)
        _route((7, 6), (3, 11), [(6, 8), _wait(6, 8, 2.5), (4, 8), (3, 10)], motion_mode=1),
    ]

    # East Arena hydrological routes in extra_routes[] (ALL start with MOVE(0) — zero 2.8.01 NRE!)
    extra_routes: list[dict[str, Any]] = [
        # extra_routes[0]: West Polluted Floodgate Mainline S_E1(3,18) -> V_MID(3,22) -> East Clean -> Gate (3,28)
        _route((3, 18), (3, 28), [(3, 19), (3, 21), (3, 22), (3, 27)], spawn_random_range=(0.10, 0.10)),
        # extra_routes[1]: `田鼷` Middle-Sluice Rush — 1.5s readable crouch @(2,20) before sprinting into V_MID(3,22)!
        _route(
            (3, 18),
            (3, 28),
            [(3, 19), (2, 19), (2, 20), _wait(2, 20, 1.5), (3, 20), (3, 22), (3, 27)],
            spawn_random_range=(0.08, 0.08),
            visit_every_tile_center=True,
        ),
        # extra_routes[2]: Boss P2 Sky Figure-8 Patrol (`motionMode=1`) sweeping all 4 quadrants with ALERT @(6,20)
        _route(
            (6, 18),
            (3, 28),
            [(6, 20), _alert(6, 20), (4, 23), (2, 26), (5, 26), (3, 20), (2, 22), (3, 27)],
            motion_mode=1,
        ),
        # extra_routes[3]: `田鼷` Twin-Sluice Upper Veranda Bypass (`V_NW=(5,21)` -> Dry Veranda -> `V_NE=(5,26)`)
        _route(
            (3, 18),
            (3, 28),
            [(3, 19), (3, 21), (4, 21), (5, 21), (6, 21), (6, 26), (5, 26), (4, 26), (3, 27)],
            visit_every_tile_center=True,
        ),
        # extra_routes[4]: NE Dry-Veranda Flank (`肮`) — 5.0s dry-stone interception window @(6,25) + ALERT before V_NE(5,26)!
        _route(
            (7, 25),
            (3, 28),
            [(6, 25), _alert(6, 25), _wait(6, 25, 5.0), (6, 26), (5, 26), (4, 26), (3, 27)],
            visit_every_tile_center=True,
        ),
    ]

    # =========================================================================
    # ACT 1 — 西区主波次（纯炎国敌军，单 Wave × 4 Fragments）
    #   单 Wave 内分 4 段，Boss P1 击破触发 waves.skip_wave 可直接终止全部剩余片段。
    # =========================================================================
    waves: list[dict[str, Any]] = [
        {
            "preDelay": 1.5,
            "postDelay": 0.0,
            "maxTimeWaitingForNextWave": -1.0,
            "fragments": [
                {
                    # Fragment 0: 开局布防期（1.5s..11.5s），下廊挽弓 + 上桥皮书生
                    "preDelay": 0.0,
                    "actions": [
                        {
                            "actionType": 1,  # PREVIEW_CURSOR: 预告下廊
                            "key": "",
                            "count": 1,
                            "preDelay": 0.0,
                            "interval": 0.3,
                            "routeIndex": 2,
                            "autoPreviewRoute": False,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_10165_tjggb",  # 挽弓斥候 ×2 (下廊)
                            "count": 2,
                            "preDelay": 1.5,
                            "interval": 4.5,
                            "routeIndex": 2,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_2102_dytmbr",  # 皮书生 ×2 (上桥)
                            "count": 2,
                            "preDelay": 4.5,
                            "interval": 5.5,
                            "routeIndex": 1,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                    ],
                },
                {
                    # Fragment 1: Boss P1 登场 + 东北安全岛对空试探 + 单名平剑客策应
                    "preDelay": 3.5,
                    "actions": [
                        {
                            "actionType": 1,  # PREVIEW_CURSOR: 3 秒北亭专属红线聚焦 Boss 入场
                            "key": "",
                            "count": 1,
                            "preDelay": 0.0,
                            "interval": 0.3,
                            "routeIndex": 0,
                            "autoPreviewRoute": False,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_boss_leizi2",  # 司霆惊蛰 P1 (北亭 -> (6,5)停驻6s)
                            "count": 1,
                            "preDelay": 3.0,
                            "interval": 1.0,
                            "routeIndex": 0,
                            "autoPreviewRoute": True,
                            "autoDisplayEnemyInfo": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_2101_dyspll",  # 便符 ×2 掠过东北安全岛（不阻塞波次）
                            "count": 2,
                            "preDelay": 6.0,
                            "interval": 4.5,
                            "routeIndex": 4,
                            "autoPreviewRoute": True,
                            "dontBlockWave": True,
                            "notCountInTotal": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_2103_dykens",  # 单名平剑客下廊策应，清晰可读
                            "count": 1,
                            "preDelay": 8.0,
                            "interval": 1.0,
                            "routeIndex": 2,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                    ],
                },
                {
                    # Fragment 2: 靳天师驻亭贴符 + 上下路错峰推进
                    "preDelay": 4.5,
                    "actions": [
                        {
                            "actionType": 1,  # PREVIEW_CURSOR: 预告西北伏亭锚点线
                            "key": "",
                            "count": 1,
                            "preDelay": 0.0,
                            "interval": 0.3,
                            "routeIndex": 3,
                            "autoPreviewRoute": False,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_2104_dycast",  # 靳天师 (慢步至(4,3)驻亭12s全图贴符)
                            "count": 1,
                            "preDelay": 1.5,
                            "interval": 1.0,
                            "routeIndex": 3,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_2102_dytmbr",  # 上桥皮书生 ×2（配合天师贴符吞符续航）
                            "count": 2,
                            "preDelay": 6.0,
                            "interval": 5.5,
                            "routeIndex": 1,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_2103_dykens",  # 下廊平剑客 ×2（与上桥错峰 4s）
                            "count": 2,
                            "preDelay": 10.0,
                            "interval": 6.0,
                            "routeIndex": 2,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_10165_tjggb",  # 挽弓 ×2 紧随剑客后方掩护
                            "count": 2,
                            "preDelay": 12.5,
                            "interval": 4.0,
                            "routeIndex": 2,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            # 危机合约 `contract_west_ambush_2` 启用的隐藏伏兵
                            "actionType": 0,
                            "key": "enemy_2103_dykens",
                            "count": 1,
                            "preDelay": 8.0,
                            "interval": 2.0,
                            "routeIndex": 1,
                            "autoPreviewRoute": True,
                            "hiddenGroup": "west_elite_ambush",
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_2104_dycast",
                            "count": 1,
                            "preDelay": 14.0,
                            "interval": 2.0,
                            "routeIndex": 3,
                            "autoPreviewRoute": True,
                            "hiddenGroup": "west_elite_ambush",
                        },
                    ],
                },
                {
                    # Fragment 3: 10 秒喘息后，配合 Boss 进逼蓝门的终盘护卫
                    "preDelay": 10.0,
                    "actions": [
                        {
                            "actionType": 0,
                            "key": "enemy_2102_dytmbr",  # 上桥收尾书生
                            "count": 1,
                            "preDelay": 0.0,
                            "interval": 1.0,
                            "routeIndex": 1,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_2103_dykens",  # 下廊收尾剑客
                            "count": 1,
                            "preDelay": 2.0,
                            "interval": 1.0,
                            "routeIndex": 2,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_2104_dycast",  # 压轴靳天师
                            "count": 1,
                            "preDelay": 5.5,
                            "interval": 1.0,
                            "routeIndex": 3,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_2101_dyspll",  # 空中便符 ×2 终盘骚扰安全岛
                            "count": 2,
                            "preDelay": 7.5,
                            "interval": 4.5,
                            "routeIndex": 4,
                            "autoPreviewRoute": True,
                            "dontBlockWave": True,
                            "notCountInTotal": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_2103_dykens",
                            "count": 1,
                            "preDelay": 4.0,
                            "interval": 2.0,
                            "routeIndex": 1,
                            "autoPreviewRoute": True,
                            "hiddenGroup": "west_elite_ambush",
                        },
                    ],
                },
            ],
        },
    ]

    # =========================================================================
    # ACT 2 — 东区分支波次（纯怀黍离病害敌军，随 Boss P2 血线分三段触发）
    #   - east_phase2_wave : 转场 +5.5s 触发（留 3.5s 等镜头停稳，+14.5s 刷 Boss P2）
    #   - east_phase2_hp78 : Boss P2 <= 78% HP 触发（绕北双阀田鼷 + 瘴 + 蚀）
    #   - east_phase2_hp42 : Boss P2 <= 42% HP 触发（东北干廊肮 + 瘴 + 秽 + 中阀田鼷）
    # =========================================================================
    branches: dict[str, Any] = {
        "east_phase2_wave": {
            "phases": [
                {
                    "preDelay": 0.0,
                    "actions": [
                        # 等待 3.5s 镜头完全停稳于东镜台（t_shift=5.5+3.5=9.0s）后再出红线与先遣！
                        {
                            "actionType": 1,  # PREVIEW_CURSOR: 预告西红水正道
                            "key": "",
                            "count": 1,
                            "preDelay": 3.5,
                            "interval": 0.3,
                            "routeIndex": 0,
                            "useExtraRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_1390_dhsbr",  # 秽 ×2 轻装先遣（给玩家从容布防东岸净水田）
                            "count": 2,
                            "preDelay": 4.5,
                            "interval": 4.5,
                            "routeIndex": 0,
                            "useExtraRoute": True,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 1,  # PREVIEW_CURSOR: 预告中阀快袭路线
                            "key": "",
                            "count": 1,
                            "preDelay": 7.5,
                            "interval": 0.3,
                            "routeIndex": 1,
                            "useExtraRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_1395_dhxts",  # 田鼷 ×2 首次中阀 V_MID 教学考题！
                            "count": 2,
                            "preDelay": 9.0,
                            "interval": 4.0,
                            "routeIndex": 1,
                            "useExtraRoute": True,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 1,  # PREVIEW_CURSOR: Boss P2 降临前 3 秒空域红线预警
                            "key": "",
                            "count": 1,
                            "preDelay": 11.5,
                            "interval": 0.3,
                            "routeIndex": 2,
                            "useExtraRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_boss_leizi2_p2",  # 精确对齐 REVIVE_FRAMES=600 (5.5+14.5=20.0s!)
                            "count": 1,
                            "preDelay": 14.5,
                            "interval": 1.0,
                            "routeIndex": 2,
                            "useExtraRoute": True,
                            "autoPreviewRoute": True,
                            "autoDisplayEnemyInfo": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 1,  # PREVIEW_CURSOR: 预告东北干廊侧袭 (`ER4`)
                            "key": "",
                            "count": 1,
                            "preDelay": 19.0,
                            "interval": 0.3,
                            "routeIndex": 4,
                            "useExtraRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_1392_dhshld",  # 肮 ×1 独角戏：在北干廊 (6,25) 停驻 5s，考截污！
                            "count": 1,
                            "preDelay": 21.5,
                            "interval": 1.0,
                            "routeIndex": 4,
                            "useExtraRoute": True,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_1391_dhbow",  # 蚀 ×2 西红水远程策应
                            "count": 2,
                            "preDelay": 23.5,
                            "interval": 4.5,
                            "routeIndex": 0,
                            "useExtraRoute": True,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                    ],
                }
            ]
        },
        "east_phase2_hp78": {
            "phases": [
                {
                    "preDelay": 0.0,
                    "actions": [
                        {
                            "actionType": 1,  # PREVIEW_CURSOR: 预告北干廊双阀绕袭 (`ER3`)
                            "key": "",
                            "count": 1,
                            "preDelay": 0.0,
                            "interval": 0.3,
                            "routeIndex": 3,
                            "useExtraRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_1395_dhxts",  # 田鼷 ×2 绕袭北阀 V_NW -> 干廊 -> V_NE！
                            "count": 2,
                            "preDelay": 2.5,
                            "interval": 4.5,
                            "routeIndex": 3,
                            "useExtraRoute": True,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_1394_dhzts",  # 瘴 ×1 (ELITE) 西红水正面吸污碾压中阀
                            "count": 1,
                            "preDelay": 4.5,
                            "interval": 1.0,
                            "routeIndex": 0,
                            "useExtraRoute": True,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_1391_dhbow",  # 蚀 ×2 护卫瘴推进
                            "count": 2,
                            "preDelay": 7.5,
                            "interval": 4.5,
                            "routeIndex": 0,
                            "useExtraRoute": True,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                        # 危机合约 `contract_east_blight_3` 启用的隐藏浊浪增援
                        {
                            "actionType": 0,
                            "key": "enemy_1392_dhshld",
                            "count": 1,
                            "preDelay": 5.0,
                            "interval": 2.0,
                            "routeIndex": 4,
                            "useExtraRoute": True,
                            "autoPreviewRoute": True,
                            "hiddenGroup": "east_blight_surge",
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_1395_dhxts",
                            "count": 1,
                            "preDelay": 9.0,
                            "interval": 2.0,
                            "routeIndex": 3,
                            "useExtraRoute": True,
                            "autoPreviewRoute": True,
                            "hiddenGroup": "east_blight_surge",
                        },
                    ],
                }
            ]
        },
        "east_phase2_hp42": {
            "phases": [
                {
                    "preDelay": 0.0,
                    "actions": [
                        {
                            "actionType": 1,  # PREVIEW_CURSOR: 预告东北干廊终局截污
                            "key": "",
                            "count": 1,
                            "preDelay": 0.0,
                            "interval": 0.3,
                            "routeIndex": 4,
                            "useExtraRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_1392_dhshld",  # 肮 ×1 东北干廊终局压迫
                            "count": 1,
                            "preDelay": 2.0,
                            "interval": 1.0,
                            "routeIndex": 4,
                            "useExtraRoute": True,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_1394_dhzts",  # 瘴 ×1 西红水正面决战锚点
                            "count": 1,
                            "preDelay": 4.0,
                            "interval": 1.0,
                            "routeIndex": 0,
                            "useExtraRoute": True,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_1390_dhsbr",  # 秽 ×2 随瘴推进
                            "count": 2,
                            "preDelay": 6.0,
                            "interval": 3.5,
                            "routeIndex": 0,
                            "useExtraRoute": True,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_1395_dhxts",  # 田鼷 ×2 终局中阀冲刺
                            "count": 2,
                            "preDelay": 8.5,
                            "interval": 4.0,
                            "routeIndex": 1,
                            "useExtraRoute": True,
                            "autoPreviewRoute": True,
                            "hiddenGroup": None,
                        },
                        # 危机合约 `contract_east_blight_3` 启用的隐藏浊浪增援
                        {
                            "actionType": 0,
                            "key": "enemy_1394_dhzts",
                            "count": 1,
                            "preDelay": 10.0,
                            "interval": 2.0,
                            "routeIndex": 0,
                            "useExtraRoute": True,
                            "autoPreviewRoute": True,
                            "hiddenGroup": "east_blight_surge",
                        },
                        {
                            "actionType": 0,
                            "key": "enemy_1395_dhxts",
                            "count": 1,
                            "preDelay": 11.5,
                            "interval": 2.0,
                            "routeIndex": 3,
                            "useExtraRoute": True,
                            "autoPreviewRoute": True,
                            "hiddenGroup": "east_blight_surge",
                        },
                    ],
                }
            ]
        },
    }

    # =========================================================================
    # 11. LAYER 4 AFFIXES (SSOT Pure RuneManager: Always EnvSystem + Challenge + Crisis Pool)
    # =========================================================================
    affixes: list[dict[str, Any]] = [
        {
            "id": "mirrorlake_blight_env",
            "name": "常驻环境：怀黍离田地病害",
            "description": "东镜湖西水田初始染病（3,20 病害值 100），由三道阻流阀与东侧净水田、北侧干廊隔离。",
            "enabled": True,
            "category": "mechanic",
            "scope": "always",
            "score": 0,
            "mutex_group": None,
            "essential": False,
            "source": "custom",
            "runes": [
                {
                    "key": "env_system_new",
                    "blackboard": {
                        "key": "env_010_act31side_pollute",
                        "init_pollut_value": "3,20:100",
                        "hp_recovery_per_sec": 50.0,
                        "damage_ratio": 3.0,
                        "basic_damage": 20.0,
                        "first_basic_damage": 100.0,
                        "first_damage_ratio": 9.0,
                    },
                    "selector": {"professionMask": 1023, "buildableMask": 3},
                }
            ],
        },
        {
            "id": "mirrorlake_challenge",
            "name": "突袭：雷霆威压",
            "description": "所有敌方生命值提升至 125%、攻击力提升至 120%，且西镜湖中枢高台 (5,6) 禁止部署。",
            "enabled": True,
            "category": "enemy",
            "scope": "challenge",
            "score": 0,
            "mutex_group": None,
            "essential": False,
            "source": "custom",
            "runes": [
                {
                    "key": "enemy_attribute_mul",
                    "blackboard": {"max_hp": 1.25, "atk": 1.2},
                },
                {
                    "key": "global_forbid_location",
                    "blackboard": {"location": "(5,6)"},
                },
            ],
        },
        # --- 镜湖危机合约可选池（默认均未勾选，在「出战整备」按需组合凑分） ---
        {
            "id": "contract_boss_thunder_2",
            "name": "司霆惊蛰：天威难测 II",
            "description": "<司霆惊蛰> 一、二阶段生命值 +40%，攻击力 +15%。",
            "enabled": False,
            "category": "enemy",
            "scope": "optional",
            "score": 2,
            "mutex_group": "boss_tier",
            "essential": False,
            "source": "custom",
            "runes": [
                {
                    "key": "enemy_attribute_additive_mul",
                    "blackboard": {"enemy": "enemy_boss_leizi2", "max_hp": 0.4, "atk": 0.15},
                },
                {
                    "key": "enemy_attribute_additive_mul",
                    "blackboard": {"enemy": "enemy_boss_leizi2_p2", "max_hp": 0.4, "atk": 0.15},
                },
            ],
        },
        {
            "id": "contract_boss_thunder_3",
            "name": "司霆惊蛰：天威难测 III",
            "description": "<司霆惊蛰> 一、二阶段生命值 +80%，攻击力 +30%，攻击速度 +20。",
            "enabled": False,
            "category": "enemy",
            "scope": "optional",
            "score": 3,
            "mutex_group": "boss_tier",
            "essential": False,
            "source": "custom",
            "runes": [
                {
                    "key": "enemy_attribute_additive_mul",
                    "blackboard": {"enemy": "enemy_boss_leizi2", "max_hp": 0.8, "atk": 0.3},
                },
                {
                    "key": "enemy_attribute_additive_mul",
                    "blackboard": {"enemy": "enemy_boss_leizi2_p2", "max_hp": 0.8, "atk": 0.3},
                },
                {
                    "key": "enemy_attribute_add",
                    "blackboard": {"enemy": "enemy_boss_leizi2", "attack_speed": 20.0},
                },
                {
                    "key": "enemy_attribute_add",
                    "blackboard": {"enemy": "enemy_boss_leizi2_p2", "attack_speed": 20.0},
                },
            ],
        },
        {
            "id": "contract_west_ambush_2",
            "name": "目标：赤镜伏兵",
            "description": "第一幕西镜湖启用隐藏伏兵组（额外 <平剑客> 与 <靳天师>），所有敌方移速提升 15%。",
            "enabled": False,
            "category": "enemy",
            "scope": "optional",
            "score": 2,
            "mutex_group": None,
            "essential": False,
            "source": "custom",
            "runes": [
                {
                    "key": "level_hidden_group_enable",
                    "blackboard": {"key": "west_elite_ambush"},
                },
                {
                    "key": "enemy_attribute_mul",
                    "blackboard": {"move_speed": 1.15},
                },
            ],
        },
        {
            "id": "contract_east_blight_3",
            "name": "目标：浊浪翻涌",
            "description": "第二幕东镜湖启用隐藏浊浪精锐组（额外 <肮>、<瘴> 与双路 <田鼷>），且 <肮> 与 <瘴> 生命值 +40%。",
            "enabled": False,
            "category": "enemy",
            "scope": "optional",
            "score": 3,
            "mutex_group": None,
            "essential": False,
            "source": "custom",
            "runes": [
                {
                    "key": "level_hidden_group_enable",
                    "blackboard": {"key": "east_blight_surge"},
                },
                {
                    "key": "enemy_attribute_additive_mul",
                    "blackboard": {"enemy": "enemy_1392_dhshld", "max_hp": 0.4},
                },
                {
                    "key": "enemy_attribute_additive_mul",
                    "blackboard": {"enemy": "enemy_1394_dhzts", "max_hp": 0.4},
                },
            ],
        },
        {
            "id": "contract_dp_tax_2",
            "name": "环境：重税行军",
            "description": "所有我方单位部署费用 +4。",
            "enabled": False,
            "category": "ally",
            "scope": "optional",
            "score": 2,
            "mutex_group": "ally_constraint",
            "essential": False,
            "source": "custom",
            "runes": [
                {
                    "key": "char_cost_add",
                    "blackboard": {"value": 4.0},
                    "selector": {"professionMask": 1023, "buildableMask": 3},
                }
            ],
        },
        {
            "id": "contract_life_seal_2",
            "name": "环境：背水一战",
            "description": "我方目标生命上限降至 1。",
            "enabled": False,
            "category": "global",
            "scope": "optional",
            "score": 2,
            "mutex_group": "ally_constraint",
            "essential": False,
            "source": "custom",
            "runes": [
                {
                    "key": "global_lifepoint",
                    "blackboard": {"value": 1.0},
                }
            ],
        },
    ]

    project: dict[str, Any] = {
        "name": PROJECT_NAME,
        "theme_id": "rogue5_4-3",
        "mounted_themes": ["act31side"],
        "stacked_mechanics": [],
        "width": WIDTH,
        "height": HEIGHT,
        "components": {
            "camera": {
                "type": "scripted_move",
                "origin_offset": [-8.5, -0.88, -1.72],
                "move_time": 3.5,
            },
            "vision": {
                "mode": "pollute",
            },
        },
        "regions": regions,
        "visual_layers": [],
        "vars": {"phase": 1},
        "director": director,
        "tiles": tiles,
        "surface_overrides": {},
        "tile_surface_overrides": {},
        "brushes": brushes,
        "props": props,
        "traps": traps,
        "token_cards": [],
        "waters": waters,
        "lights": lights,
        "lighting": lighting,
        "custom_manifests": [
            "ark-battle/custom_units/exports/boss_leizi2/boss_leizi2.manifest.json",
        ],
        "enemies": enemies,
        "routes": routes,
        "extra_routes": extra_routes,
        "branches": branches,
        "waves": waves,
        "affixes": affixes,
        "level_options": {
            "initialCost": 30,
            "maxCost": 99,
            "maxLifePoint": 10,
            "characterLimit": 9,
            "moveMultiplier": 0.5,
            "bgmEvent": "wetfield_bat01_ease",
        },
        "options": {
            "per_cell_ground_graphics": False,
            "void_policy": "explicit",
            "enable_functional_fallbacks": True,
            "use_theme_backdrop_ring": False,
        },
    }
    return normalize_project(project)


def main() -> int:
    proj = build_project()
    compiled = compile_project(proj)
    hints = compute_component_hints(proj)
    print(
        f"Compiled {proj['name']} ({proj['width']}x{proj['height']}): "
        f"tiles={len(proj['tiles'])}, brushes={len(proj['brushes'])}, "
        f"props={len(proj['props'])}, traps={len(proj['traps'])}, "
        f"waters={len(proj['waters'])}, regions={list(proj['regions'].keys())}, "
        f"director={len(proj['director'])}, waves={len(proj['waves'])}, "
        f"affixes={len(proj['affixes'])} (active={compiled.active_affix_count}), "
        f"rune_packages={len(compiled.rune_packages)}, "
        f"errors={len(compiled.errors)}, warnings={len(compiled.warnings)}, hints={len(hints)}"
    )
    if compiled.errors:
        print("ERRORS:", compiled.errors)
        return 1
    if compiled.warnings:
        print("WARNINGS:", compiled.warnings)
        return 1

    EDITOR_PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = EDITOR_PROJECTS_DIR / f"{PROJECT_NAME}.json"
    out_path.write_text(
        json.dumps(proj, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(f"Saved -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
