#pragma once

#include "map_assets.h"
#include "map_config.h"
#include "map_topology.h"
#include "scene_harvester.h"
#include "../il2cpp.h"

#include <cstdint>
#include <vector>

namespace ark::engine::custom_map {

struct SpecialSurfaceStats {
    std::int32_t water_cells = 0;
    std::int32_t deployable_water_tiles = 0;
    bool water_effect_rebound = false;
    bool water_sorting_applied = false;
    std::int32_t dynamic_water_effects_attached = 0;
    std::int32_t spine_intersect_effects_attached = 0;
    std::int32_t dynamic_tide_rigs_attached = 0;
    std::int32_t live_spine_animators_refreshed = 0;
    std::int32_t native_water_materials_loaded = 0;
    std::int32_t extra_water_layers = 0;
    std::int32_t mirror_planes_spawned = 0;
    std::int32_t flow_sand_cells = 0;
    std::int32_t ice_cells = 0;
    std::int32_t grass_cells = 0;
    std::int32_t reed_cells = 0;
    std::int32_t portal_markers = 0;
    std::int32_t skipped_vanilla_effect_cells = 0;
};

// Pure-C++20 primitive renderer for special terrains whose static geometry vanishes when
// baked scenes are hidden: delegates standalone water/mirror/tide/Spine-clip rendering to
// water_renderer, then emits FlowSand, Ice + corner deflector curbs, and empty-effect Portal rings.
SpecialSurfaceStats SpawnSpecialSurfaces(il2cpp::Runtime& rt,
                                         il2cpp::Object* map,
                                         il2cpp::Object* root_tf,
                                         const MapGridSnapshot& grid,
                                         const MapTopology& topo,
                                         const CustomMapConfig& cfg,
                                         const HarvestedScene& scene,
                                         MapAssetLibrary& assets,
                                         std::int32_t& io_verts,
                                         std::int32_t& io_tris,
                                         const std::vector<il2cpp::Object*>* extra_underwater_mrs = nullptr,
                                         const std::vector<bool>* skip_styled_cells = nullptr,
                                         std::vector<il2cpp::ScopedRoot>* out_dynamic_water_effects = nullptr,
                                         std::vector<il2cpp::ScopedUnityObject>* out_dynamic_water_profiles = nullptr,
                                         std::vector<il2cpp::ScopedUnityObject>* out_dynamic_anim_clips = nullptr,
                                         bool* out_spine_shader_replaced = nullptr);

}  // namespace ark::engine::custom_map
