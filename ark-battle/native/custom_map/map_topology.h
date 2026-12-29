#pragma once

#include "map_config.h"

#include <cstdint>
#include <string>
#include <vector>

namespace ark::engine::custom_map {

// Cardinal direction bits (Arknights map grid: row+1 = North/+Y, col+1 = East/+X).
inline constexpr std::uint8_t kDirN = 1u << 0;
inline constexpr std::uint8_t kDirE = 1u << 1;
inline constexpr std::uint8_t kDirS = 1u << 2;
inline constexpr std::uint8_t kDirW = 1u << 3;

// Diagonal direction bits.
inline constexpr std::uint8_t kDiagNE = 1u << 0;
inline constexpr std::uint8_t kDiagSE = 1u << 1;
inline constexpr std::uint8_t kDiagSW = 1u << 2;
inline constexpr std::uint8_t kDiagNW = 1u << 3;

enum class CellKind : std::uint8_t {
    Void = 0,
    Lowland = 1,
    Highland = 2,
    Pit = 3,
};

enum class SpecialSurfaceKind : std::uint8_t {
    None = 0,
    Water = 1,        // tile_deepwater, tile_shallowwater, tile_water
    FlowSand = 2,     // tile_quicksand
    Ice = 3,          // tile_icestr
    IceCornerLB = 4,  // tile_icetur_lb
    IceCornerLT = 5,  // tile_icetur_lt
    IceCornerRB = 6,  // tile_icetur_rb
    IceCornerRT = 7,  // tile_icetur_rt
    Grass = 8,        // tile_grass
    Reed = 9,         // tile_reed, tile_reedf, tile_reedw
    PortalIn = 10,    // tile_telin
    PortalOut = 11,   // tile_telout
};

struct TileInputCell {
    std::int32_t row = 0;
    std::int32_t col = 0;
    std::string tile_key;
    std::int32_t height_type = 0;     // 0=LOWLAND, 1=HIGHLAND
    std::int32_t buildable_type = 0;  // 0=NONE, 1=MELEE, 2=RANGED, 3=ALL
    std::int32_t passable_mask = 0;   // 0=NONE, 1=WALK_ONLY, 2=FLY_ONLY, 3=ALL
    float world_x = 0.0f;
    float world_y = 0.0f;
    float world_z = 0.0f;  // -Z is UP in Arknights battle space
    bool has_dynamic_controller = false;  // Tile.m_dynamicPositionController != null
    bool has_vanilla_effect = false;      // Tile._effect non-empty or effectHolder has active children
};

struct MapGridSnapshot {
    std::int32_t width = 0;
    std::int32_t height = 0;
    std::vector<TileInputCell> cells;  // row-major [row * width + col]
};

struct CellTopology {
    CellKind kind = CellKind::Void;
    SpecialSurfaceKind special_surface = SpecialSurfaceKind::None;
    bool carved_outer_forbidden = false;
    bool is_deployable = false;
    bool is_forbidden = false;
    bool is_floor = false;
    bool is_start_or_end = false;
    bool is_dynamic_block = false;
    bool is_water = false;
    bool has_vanilla_effect = false;

    std::uint8_t same_kind_cardinal = 0;   // kDir* where neighbor has identical CellKind (and mergeable)
    std::uint8_t same_kind_diag = 0;       // kDiag* where diagonal neighbor has identical CellKind
    std::uint8_t exposed_edge_mask = 0;    // kDir* where neighbor is lower or Void
    std::uint8_t void_edge_mask = 0;       // kDir* where neighbor is Void or OOB
    std::uint8_t ao_edge_mask = 0;         // Lowland: kDir* touching a Highland cell
    std::uint8_t ao_corner_mask = 0;       // Lowland: kDiag* touching a Highland cell (outer corner shadow)

    float top_z = 0.0f;                    // Authoritative tile surface elevation (-Z is up)
    float neighbor_low_z[4]{0.0f, 0.0f, 0.0f, 0.0f};  // N, E, S, W target drop elevation
};

struct MapTopologyStats {
    std::int32_t total_cells = 0;
    std::int32_t void_cells = 0;
    std::int32_t carved_outer_forbidden = 0;
    std::int32_t lowland_cells = 0;
    std::int32_t highland_cells = 0;
    std::int32_t pit_cells = 0;
    std::int32_t dynamic_block_cells = 0;
    std::int32_t water_cells = 0;
    std::int32_t special_surface_cells = 0;
    std::int32_t exposed_highland_edges = 0;
    std::int32_t outer_skirt_edges = 0;
    std::int32_t ao_edges = 0;
    std::int32_t ao_corners = 0;
};

struct MapTopology {
    std::int32_t width = 0;
    std::int32_t height = 0;
    float base_lowland_z = 0.0f;
    float base_highland_z = -0.45f;
    float skirt_bottom_z = 0.65f;
    std::vector<CellTopology> cells;
    MapTopologyStats stats;

    const CellTopology* At(std::int32_t row, std::int32_t col) const noexcept {
        if (row < 0 || row >= height || col < 0 || col >= width) return nullptr;
        return &cells[static_cast<std::size_t>(row * width + col)];
    }
};

// Pure-C++ topology solver (zero Unity / IL2CPP dependency).
MapTopology AnalyzeMapTopology(const MapGridSnapshot& grid, const CustomMapConfig& cfg);

}  // namespace ark::engine::custom_map
