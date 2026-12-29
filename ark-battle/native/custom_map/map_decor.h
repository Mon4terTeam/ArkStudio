#pragma once

#include "map_assets.h"
#include "map_config.h"
#include "map_topology.h"
#include "scene_harvester.h"
#include "../il2cpp.h"

#include <cstdint>
#include <vector>

namespace ark::engine::custom_map {

struct EdgeTrimStats {
    std::int32_t trim_segments_spawned = 0;
    std::int32_t corner_posts_spawned = 0;
};

struct WorldFramingStats {
    std::int32_t under_supports_spawned = 0;
    std::int32_t backdrop_pieces_spawned = 0;
};

// Pure-C++20 generic topology-driven edge architecture spawner (balustrades, fences, glass
// bridge railings, under-bridge support braces, and 90-degree corner posts).
EdgeTrimStats SpawnEdgeTrims(il2cpp::Runtime& rt,
                             il2cpp::Object* root_tf,
                             const MapGridSnapshot& grid,
                             const MapTopology& topo,
                             const CustomMapConfig& cfg,
                             const HarvestedScene& scene,
                             MapAssetLibrary& assets,
                             const std::vector<bool>& transparent_cell_mask);

// Pure-C++20 coordinate-free outer world framing & deep structural understructure spawner.
WorldFramingStats SpawnWorldFraming(il2cpp::Runtime& rt,
                                    il2cpp::Object* root_tf,
                                    const MapGridSnapshot& grid,
                                    const MapTopology& topo,
                                    const CustomMapConfig& cfg,
                                    const HarvestedScene& scene,
                                    MapAssetLibrary& assets,
                                    const std::vector<bool>& transparent_cell_mask);

}  // namespace ark::engine::custom_map
