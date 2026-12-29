#pragma once

#include "map_assets.h"
#include "map_config.h"
#include "../il2cpp.h"

#include <array>
#include <cstdint>
#include <string>

namespace ark::engine::custom_map {

struct HarvestedScene {
    il2cpp::Object* host_primary_mat = nullptr;
    il2cpp::Object* host_atlas_tex = nullptr;

    il2cpp::Object* highland_top_mat = nullptr;
    il2cpp::Object* highland_forbidden_mat = nullptr;
    il2cpp::Object* highland_cliff_mat = nullptr;
    il2cpp::Object* lowland_road_mat = nullptr;
    il2cpp::Object* lowland_floor_mat = nullptr;
    il2cpp::Object* outer_skirt_mat = nullptr;
    il2cpp::Object* pit_mat = nullptr;

    std::string primary_shader_name;
    std::int32_t scanned_renderers = 0;
    std::int32_t harvested_opaque_mats = 0;
    std::int32_t hidden_baked_renderers = 0;
    bool palette_sampled_from_scene = false;
    std::array<float, 3> palette_highland_rgb{0.76f, 0.75f, 0.72f};
    std::array<float, 3> palette_road_rgb{0.64f, 0.63f, 0.61f};

    // Host ShadowCamera (disabled when dynamic HighlightCamera is mounted to avoid _HGShadowMatrix conflict).
    il2cpp::Object* shadow_camera = nullptr;
};

// Hides the neutral host donor terrain/particles/water/screen-FX, resolves the 7 base terrain
// surface materials (external PNG / AssetBundle > lazy procedural fallback), and discovers any
// host ShadowCamera.
HarvestedScene HarvestAndPrepareScene(il2cpp::Runtime& rt,
                                      il2cpp::Object* map,
                                      const CustomMapConfig& cfg,
                                      MapAssetLibrary& assets);

}  // namespace ark::engine::custom_map
