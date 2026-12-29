#pragma once

#include "map_assets.h"
#include "map_config.h"
#include "map_topology.h"
#include "scene_harvester.h"
#include "../il2cpp.h"

#include <cstdint>

namespace ark::engine::custom_map {

struct DynamicTileStats {
    std::int32_t blocks_spawned = 0;
    std::int32_t deployable_blocks = 0;
    std::int32_t non_deployable_blocks = 0;
    std::int32_t styled_blocks = 0;
    std::int32_t transform_anchors_refreshed = 0;
};

// Pure-C++20 single-cell dynamic/dissolvable island block builder (zero hooks, zero polling).
// Detached blocks carry their own complete top + 4 cliff walls + bottom cap, are parented
// strictly under __CustomMapRoot (NEVER tile.effectHolder, preventing 2x _SetPositionDelta
// displacement!), and mount official MeshTileGraphic (with SetProhibitHighLight(true) for
// non-deployable blocks) registered in tile._graphic & tile._allGraphicList so native
// Tile._SetPositionDelta, EnvSetTileGraphicMat, and HiddenTileManager drive them directly.
DynamicTileStats SpawnDynamicTiles(il2cpp::Runtime& rt,
                                   il2cpp::Object* map,
                                   il2cpp::Object* root_tf,
                                   const MapGridSnapshot& grid,
                                   const MapTopology& topo,
                                   const CustomMapConfig& cfg,
                                   const HarvestedScene& scene,
                                   MapAssetLibrary& assets,
                                   std::int32_t& io_verts,
                                   std::int32_t& io_tris);

// Refreshes Tile.m_defaultTransformStatus on live mid-battle rebuilds when a tile already has
// an active TileDynamicPositionController (preserving any in-flight dynamic offset cleanly).
std::int32_t RefreshDynamicTransformAnchors(il2cpp::Runtime& rt,
                                            il2cpp::Object* map,
                                            const MapGridSnapshot& grid);

}  // namespace ark::engine::custom_map
