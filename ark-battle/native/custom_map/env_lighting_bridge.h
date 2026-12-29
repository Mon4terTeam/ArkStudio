#pragma once

#include "map_assets.h"
#include "map_config.h"
#include "map_topology.h"
#include "scene_harvester.h"
#include "../il2cpp.h"

#include <cstdint>
#include <vector>

namespace ark::engine::custom_map {

struct SavedTileLitState {
    bool has_host_hl_effect = false;
    bool has_strength = false;
    float strength = 0.0f;
    float anm_time = 0.0f;
    bool has_lit_bool = false;
    bool lit_on = false;
};

struct EnvLightingBridgeStats {
    bool active = false;
    VisionMode mode = VisionMode::None;
    std::int32_t carrier_graphics_created = 0;
    std::int32_t highlight_children_attached = 0;
    std::int32_t states_restored = 0;
    bool shadow_camera_disabled = false;
    bool dynamic_highlight_camera_spawned = false;
    bool dynamic_fog_camera_spawned = false;
    std::int32_t target_layer = -1;
};

// Captures any active per-tile highlight/pollution strength from existing TileGraphics
// right before a live hot-rebuild replaces tile._graphic so mid-battle states are preserved.
std::vector<SavedTileLitState> SnapshotTileHighlightStates(il2cpp::Runtime& rt,
                                                           il2cpp::Object* map,
                                                           const MapGridSnapshot& grid);

// Pure-C++20 zero-hook, zero-polling standalone bridge into Arknights' native
// TileGraphic.SetLitState / SetLitStrength + HighlightCamera / FogCamera pipelines
// (PollutedArea / Night / Ch12 Sight / Fog), driven strictly by `components.vision.mode`.
EnvLightingBridgeStats AttachEnvLightingBridge(
    il2cpp::Runtime& rt,
    il2cpp::Object* map,
    il2cpp::Object* root_tf,
    const MapGridSnapshot& grid,
    const MapTopology& topo,
    const CustomMapConfig& cfg,
    const HarvestedScene& scene,
    MapAssetLibrary& assets,
    const std::vector<SavedTileLitState>* saved_states = nullptr,
    std::vector<il2cpp::ScopedRoot>* out_dynamic_highlight_cameras = nullptr,
    std::vector<il2cpp::ScopedRoot>* out_dynamic_fog_cameras = nullptr,
    std::vector<il2cpp::ScopedUnityObject>* out_dynamic_profiles = nullptr);

}  // namespace ark::engine::custom_map
