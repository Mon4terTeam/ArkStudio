#pragma once

#include "map_assets.h"
#include "map_config.h"
#include "map_topology.h"
#include "../il2cpp.h"
#include "../native_bindings.h"

#include <array>
#include <cstdint>
#include <string>
#include <vector>

namespace ark::engine::custom_map {

// Procedural riverbed albedo texture (warm stone/sand tinted by overlying water absorption).
std::vector<native::Color32> MakeRiverbedTexture(int size, std::array<float, 3> water_rgb);

// Glossy, normal-mapped translucent PBR water material on ArkCustom/SceneRealtimeLights
// (zero host donor & zero external textures required).
il2cpp::Object* BuildStandaloneWaterMaterial(il2cpp::Runtime& rt,
                                             MapAssetLibrary& assets,
                                             const SurfaceSpec& spec,
                                             bool is_planar_mirror,
                                             const std::string& label);

// Dedicated plane-orientation anchor Transform whose .up points to Arknights UP (0, 0, -1).
il2cpp::Object* CreateWaterPlaneAnchor(il2cpp::Runtime& rt,
                                       il2cpp::Object* water_tf,
                                       float x, float y, float z);

bool MaterialUsesSkyStrengthMap(il2cpp::Runtime& rt, il2cpp::Object* mat);

// Basin-depth shoreline foam & sky-reflection exposure calibration for cloned official water materials.
void CalibrateStandaloneWaterMaterial(il2cpp::Runtime& rt,
                                      il2cpp::Object* mat,
                                      const SurfaceSpec& spec,
                                      float water_depth);

void EnsureMainCameraDepthMode(il2cpp::Runtime& rt);

bool MaterialNeedsDynamicWaterEffect(il2cpp::Runtime& rt,
                                     il2cpp::Object* mat,
                                     bool& out_needs_refl);

// Places transparent water behind Default sortingOrder=0 Spine traps, operators, and enemies.
bool ApplyWaterSortingOrder(il2cpp::Runtime& rt, il2cpp::Object* water_mr);

// Collects world XY tile centers for localized Tile-based Spine water intersection.
std::vector<std::array<float, 2>> CollectTileIntersectPositions(const MapGridSnapshot& grid,
                                                                const MapTopology& topo,
                                                                const WaterLayerSpec& layer);

// Builds a native UnityEngine.Animation tide rig driving both water mesh and surface plane anchor.
il2cpp::Object* AttachDynamicTideAnimationRig(
    il2cpp::Runtime& rt,
    il2cpp::Object* parent_tf,
    const std::string& lname,
    float ax,
    float ay,
    float wz,
    float basin_z,
    float base_lowland_z,
    il2cpp::Object* water_go,
    il2cpp::Object* anchor_tf,
    std::vector<il2cpp::ScopedUnityObject>* out_anim_clips);

// Instantiates Torappu.Rendering.SceneSpineIntersect for invisible hard-clipping surfaces (e.g. quicksand).
bool AttachDynamicSpineIntersect(
    il2cpp::Runtime& rt,
    il2cpp::Object* map,
    il2cpp::Object* parent_tf,
    const std::string& label,
    float wz,
    const WaterLayerSpec& layer,
    MapAssetLibrary& assets,
    std::vector<il2cpp::ScopedRoot>* out_effects,
    std::vector<il2cpp::ScopedUnityObject>* out_profiles,
    std::int32_t& io_refreshed,
    bool* out_spine_shader_replaced);

// Instantiates Torappu.Rendering.HGSceneWaterEffect (or HGSceneTileWaterEffect) + WaterEffectProfile
// with automatic 24-bit RenderTextureFormat.Depth RT upgrade and Spine shader replacement sync.
bool AttachDynamicWaterEffect(
    il2cpp::Runtime& rt,
    il2cpp::Object* map,
    il2cpp::Object* parent_tf,
    const std::string& label,
    float wz,
    il2cpp::Object* plane_anchor_tf,
    il2cpp::Object* water_mr,
    const std::vector<il2cpp::Object*>& underwater_mrs,
    bool needs_reflection,
    const WaterLayerSpec& layer,
    const std::vector<std::array<float, 2>>& tile_intersect_xy,
    il2cpp::Object* water_animation_trap,
    MapAssetLibrary& assets,
    std::vector<il2cpp::ScopedRoot>* out_effects,
    std::vector<il2cpp::ScopedUnityObject>* out_profiles,
    std::int32_t& io_refreshed,
    bool* out_spine_shader_replaced);

}  // namespace ark::engine::custom_map
