#pragma once

#include "map_assets.h"
#include "map_config.h"
#include "map_topology.h"
#include "scene_harvester.h"
#include "../il2cpp.h"

#include <cstdint>
#include <map>
#include <utility>
#include <vector>

namespace ark::engine::custom_map {

struct TileStylingStats {
    std::int32_t styled_surface_cells = 0;
    std::int32_t styled_mesh_cells = 0;
    std::int32_t decals_spawned = 0;
    std::int32_t native_highlights_attached = 0;
};

struct ResolvedCellStyle {
    const SurfaceSpec* surface = nullptr;
    const TileMeshSpec* mesh = nullptr;
    const TileMeshSpec* overlay_mesh = nullptr;
    const DecalSpec* decal = nullptr;
    bool hide_base_surface = false;
    bool hide_base_cell = false;
    bool skip_outer_skirt = false;
    bool world_uv = false;
    float surface_z_offset = 0.0f;
    float rotation_deg = 0.0f;

    bool ReplacesTopSurface() const noexcept {
        return hide_base_surface || hide_base_cell || surface != nullptr || mesh != nullptr;
    }
};

// Resolves tile_key_styles + cell_overrides for a single grid cell (shared with dynamic_tiles).
ResolvedCellStyle ResolveTileStyleForCell(const TileInputCell& in, const CustomMapConfig& cfg);

// Pre-computes per-cell geometry suppression masks from generic tile_key_styles and cell_overrides
// so BuildTerrainMeshes avoids double-drawing base quads underneath multi-variant / glass / 3D cells.
void ComputeStyledCellMasks(const MapGridSnapshot& grid,
                            const MapTopology& topo,
                            const CustomMapConfig& cfg,
                            std::vector<bool>& out_skip_top_surface,
                            std::vector<bool>& out_skip_outer_skirt,
                            std::vector<bool>* out_skip_whole_cell = nullptr);

// Spawns per-cell multi-variant surfaces, sculpted 3D tile overrides (including transparent glass
// tiles), automatic tileKey decals, and standalone ground/highland decal overlays.
TileStylingStats SpawnStyledTilesAndDecals(
    il2cpp::Runtime& rt,
    il2cpp::Object* map,
    il2cpp::Object* root_tf,
    const MapGridSnapshot& grid,
    const MapTopology& topo,
    const CustomMapConfig& cfg,
    const HarvestedScene& scene,
    MapAssetLibrary& assets,
    std::int32_t& io_verts,
    std::int32_t& io_tris,
    std::vector<il2cpp::Object*>* out_opaque_mrs = nullptr,
    const std::map<std::pair<std::int32_t, std::int32_t>, il2cpp::Object*>* mutable_cell_parents = nullptr);

}  // namespace ark::engine::custom_map
