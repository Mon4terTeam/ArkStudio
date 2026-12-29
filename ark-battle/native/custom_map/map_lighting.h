#pragma once

#include "map_assets.h"
#include "map_config.h"
#include "map_topology.h"
#include "../il2cpp.h"

#include <array>
#include <cstdint>
#include <string>

namespace ark::engine::custom_map {

struct LightingApplyResult {
    bool realtime_shader_loaded = false;
    std::string resolved_shader_bundle;
    std::int32_t active_directional_lights = 0;
    std::int32_t spawned_lights = 0;
    std::int32_t local_lights_uploaded = 0;
    float exposure = 1.0f;
    bool heightfield_uploaded = false;
    std::int32_t heightfield_size = 0;
    bool highlight_map_enabled = false;
    std::int32_t shadow_casters_upgraded = 0;
    std::int32_t qs_shadows = -1;
    std::int32_t qs_shadow_res = -1;
    std::int32_t qs_shadow_casc = -1;
    float qs_shadow_dist = -1.0f;
    std::int32_t cam_depth_mode = -1;
};

// Loads ArkCustom/SceneRealtimeLights (resolving explicit cfg.lighting.shader_bundle
// or auto-discovering ark_scene_realtime_lights.ab).
il2cpp::Object* LoadRealtimePbrShader(il2cpp::Runtime& rt,
                                      const CustomMapConfig& cfg,
                                      MapAssetLibrary& assets,
                                      std::string* out_resolved_path = nullptr);

// Applies deterministic physical RealtimePbr scene lighting + GPU uniform/local-light upload.
LightingApplyResult ApplyCustomMapLighting(il2cpp::Runtime& rt,
                                           il2cpp::Object* map,
                                           il2cpp::Object* custom_root,
                                           const CustomMapConfig& cfg);

// Tier 1 + Tier 2 Real-Time Shadows & GPU Heightfield Occlusion finalization (called after all
// terrain, 3D tile pads, dynamic blocks, and custom props have been spawned under custom_root_go):
//   - Tier 1: Upgrades shadowCastingMode on raised opaque/cutout tile pads & custom props.
//   - Tier 2: Rasterizes live grid topology + 3D world bounds into a 128x128 (or 256x256) RGBA32
//             linear GPU heightfield texture (_ArkHeightMap) and uploads bounds/shadow metadata.
void FinalizeRealtimeShadowsAndOcclusion(il2cpp::Runtime& rt,
                                         il2cpp::Object* custom_root_go,
                                         const MapGridSnapshot& grid,
                                         const MapTopology& topo,
                                         const CustomMapConfig& cfg,
                                         il2cpp::ScopedUnityObject& io_heightmap,
                                         LightingApplyResult& io_res);

// Lightweight runtime lighting adjustment used by LevelDirector's `lighting.set` action.
void ApplyRuntimeLightingOverride(il2cpp::Runtime& rt,
                                  const MapLightingSpec& base_lighting,
                                  bool has_exposure,
                                  float exposure,
                                  bool has_dir_color,
                                  const std::array<float, 3>& dir_color,
                                  bool has_dir_intensity,
                                  float dir_intensity,
                                  bool has_ambient_scale,
                                  float ambient_scale);

}  // namespace ark::engine::custom_map
