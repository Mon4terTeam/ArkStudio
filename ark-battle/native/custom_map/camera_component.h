#pragma once

#include "map_assets.h"
#include "map_config.h"
#include "../il2cpp.h"
#include "../native_bindings.h"

#include <array>
#include <cstdint>

namespace ark::engine::custom_map {

struct CameraComponentStats {
    CameraComponentType type = CameraComponentType::None;
    bool attached = false;
    bool spawned = false;
    bool auto_framed = false;
    std::array<float, 3> default_view_pos{0.0f, 0.0f, 0.0f};
    std::int32_t moves_executed = 0;
    std::int32_t shakes_executed = 0;
};

// Computes Arknights' canonical default camera localPosition along the official
// Torappu.Battle.Consts.CAMERA_VIEWS (-30 deg pitch, FOV 40) ray for a W x H grid.
native::Vector3 ComputeCustomGridCameraLocalPos(std::int32_t map_width,
                                                std::int32_t map_height) noexcept;

// Resolves the default camera localPosition from CameraComponentSpec.view_mode
// (Auto -> ComputeCustomGridCameraLocalPos, official presets -> Consts.CAMERA_VIEWS,
// Custom -> view_pos).
native::Vector3 ResolveCameraDefaultViewPos(const CameraComponentSpec& spec,
                                            std::int32_t map_width,
                                            std::int32_t map_height) noexcept;

// Applies native CameraController default-view framing & optional FOV override:
//   - camera.type == None (when cfg.enabled): applies Auto or explicit view_mode + optional fov.
//   - camera.type == ScriptedMove / Draggable: applies ONLY when view_mode != Auto or has_fov
//     (leaving Auto baseline 100% untouched).
//   - cfg.enabled == false: applies ONLY when view_mode != Auto or has_fov (native official stage
//     explicit camera override).
// Keeps CameraController enabled (Focus / SideBy / Shake / aspect adaptation intact).
bool ApplyCustomGridCameraFraming(il2cpp::Runtime& rt,
                                  const CustomMapConfig& cfg,
                                  std::int32_t map_width,
                                  std::int32_t map_height);

// Explicitly attaches the requested official camera plugin when cfg.enabled &&
// cfg.components.camera.type != CameraComponentType::None, or applies native custom-grid
// auto-framing when cfg.enabled && cfg.components.camera.type == CameraComponentType::None.
void AttachCameraComponent(il2cpp::Runtime& rt,
                           const CustomMapConfig& cfg,
                           MapAssetLibrary& assets,
                           il2cpp::ScopedUnityObject& io_plugin_go,
                           CameraComponentStats& io_stats);

// Cleanly detaches & destroys any dynamically spawned camera plugin on battle Reset().
void DetachCameraComponent(il2cpp::Runtime* rt,
                           il2cpp::ScopedUnityObject& io_plugin_go) noexcept;

// Clears per-battle baseline camera localPosition snapshot (call on battle Reset()).
void ResetCameraBaseline() noexcept;

// Executes a declarative `camera.move` director action against the mounted camera component.
bool ExecuteCameraMove(il2cpp::Runtime& rt,
                       const CameraComponentSpec& cam_cfg,
                       std::int32_t map_width,
                       std::int32_t map_height,
                       bool has_offset,
                       const std::array<float, 3>& offset,
                       bool has_target_grid,
                       const std::array<std::int32_t, 2>& target_grid,
                       float duration,
                       bool tween);

// Executes a declarative `camera.shake` director action via vanilla CameraController.ShakeCamera.
bool ExecuteCameraShake(il2cpp::Runtime& rt, float duration, float intensity);

}  // namespace ark::engine::custom_map
