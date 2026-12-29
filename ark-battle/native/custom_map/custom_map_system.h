#pragma once

#include "camera_component.h"
#include "dynamic_tiles.h"
#include "env_lighting_bridge.h"
#include "level_director.h"
#include "map_assets.h"
#include "map_config.h"
#include "map_decor.h"
#include "map_lighting.h"
#include "map_topology.h"
#include "special_surfaces.h"
#include "tile_mutator.h"
#include "tile_styling.h"
#include "../battle_hooks.h"
#include "../il2cpp.h"

#include <array>
#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

#include <nlohmann/json.hpp>

namespace ark::engine::custom_map {

struct CustomMapBuildReport {
    bool built = false;
    double build_ms = 0.0;
    double stage_grid_ms = 0.0;
    double stage_teardown_ms = 0.0;
    double stage_mesh_ms = 0.0;
    double stage_harvest_ms = 0.0;
    double stage_lighting_ms = 0.0;
    double stage_terrain_ms = 0.0;
    double stage_tiles_ms = 0.0;
    double stage_extras_ms = 0.0;
    double stage_shadows_ms = 0.0;
    std::int32_t width = 0;
    std::int32_t height = 0;
    std::int32_t total_vertices = 0;
    std::int32_t total_triangles = 0;
    std::string mesh_index_format = "UInt16";
    std::int32_t native_highlights_attached = 0;
    std::int32_t pre_imports_performed = 0;
    std::string primary_shader;
    std::int32_t hidden_baked_renderers = 0;
    bool realtime_shader_loaded = false;
    std::string resolved_shader_bundle;
    std::int32_t local_lights_uploaded = 0;
    float lighting_exposure = 1.0f;
    bool heightfield_uploaded = false;
    std::int32_t heightfield_size = 0;
    std::int32_t shadow_casters_upgraded = 0;
    std::int32_t qs_shadows = -1;
    std::int32_t qs_shadow_res = -1;
    std::int32_t qs_shadow_casc = -1;
    float qs_shadow_dist = -1.0f;
    std::int32_t cam_depth_mode = -1;
    std::int32_t active_directional_lights = 0;
    std::int32_t spawned_lights = 0;
    std::array<float, 3> palette_highland_rgb{0.76f, 0.75f, 0.72f};
    std::array<float, 3> palette_road_rgb{0.64f, 0.63f, 0.61f};
    AssetLoadStats assets;
    TileStylingStats styling;
    EdgeTrimStats edge_trims;
    WorldFramingStats world_framing;
    DynamicTileStats dynamic_tiles;
    SpecialSurfaceStats special_surfaces;
    EnvLightingBridgeStats env_lighting;
    CameraComponentStats camera_component;
    MapTopologyStats topology;
};

// Pure-C++20 decoupled custom map & procedural terrain subsystem.
// Completely independent of CustomRuntime / CustomInjector / ScriptEngine.
class CustomMapSystem final : public IBattleHookListener {
public:
    static CustomMapSystem& Instance() noexcept;

    CustomMapSystem(const CustomMapSystem&) = delete;
    CustomMapSystem& operator=(const CustomMapSystem&) = delete;

    void Attach(BattleHookBus& bus);

    // Called from BattleStartup before battle scene loads.
    void ConfigureForBattle(const CustomMapConfig& config, bool force_reimport);

    // Called on battle cleanup; destroys __CustomMapRoot and clears per-battle state while
    // retaining persistent standalone disk Texture2D/.arkm caches across switches.
    void Reset(il2cpp::Runtime* runtime = nullptr) noexcept;
    // Called on player shutdown before IL2CPP domain teardown; releases all persistent caches too.
    void Shutdown(il2cpp::Runtime* runtime = nullptr) noexcept;

    // Live hot-rebuild from DevChannel (zero XLua, zero process restart).
    nlohmann::json RebuildLive(il2cpp::Runtime& runtime, const nlohmann::json* config_override = nullptr);
    // Live camera move from DevChannel (for multi-viewpoint 3D preview & inspection).
    nlohmann::json MoveCameraLive(il2cpp::Runtime& runtime,
                                  bool has_offset,
                                  const std::array<float, 3>& offset,
                                  bool has_target_grid,
                                  const std::array<std::int32_t, 2>& target_grid,
                                  float duration,
                                  bool tween);
    nlohmann::json SerializeStatusJson() const;

    // IBattleHookListener overrides (Map.Init + deterministic 30Hz LevelDirector lifecycle).
    void OnBattleReset(il2cpp::Runtime* rt) noexcept override { Reset(rt); }
    void OnEngineShutdown(il2cpp::Runtime* rt) noexcept override { Shutdown(rt); }
    void OnBeforeMapInit(il2cpp::Object* map, il2cpp::Object* map_data,
                         il2cpp::Object* level_data, il2cpp::Object* disallow_list,
                         il2cpp::Object* theme_id) override;
    void OnAfterMapInit(il2cpp::Object* map, il2cpp::Object* map_data,
                        il2cpp::Object* level_data, il2cpp::Object* disallow_list,
                        il2cpp::Object* theme_id) override;
    void OnBattleTick(il2cpp::Object* controller) override;
    void OnEntityFinish(il2cpp::Object* entity, std::int32_t reason) override;
    void OnEnemyBorn(il2cpp::Object* enemy) override;
    void OnCharacterBorn(il2cpp::Object* character) override;

private:
    CustomMapSystem() = default;

    void BuildForMap(il2cpp::Runtime& rt, il2cpp::Object* map, bool is_live_rebuild = false);
    void DestroyCurrentRoot(il2cpp::Runtime* rt) noexcept;
    void RecordError(std::string_view tag, std::string_view msg);

    BattleHookBus* bus_ = nullptr;
    CustomMapConfig config_;
    bool force_reimport_ = false;
    il2cpp::ScopedUnityObject root_go_;
    il2cpp::ScopedUnityObject heightmap_tex_;
    std::vector<il2cpp::ScopedRoot> dynamic_water_effects_;
    std::vector<il2cpp::ScopedUnityObject> dynamic_water_profiles_;
    std::vector<il2cpp::ScopedUnityObject> dynamic_anim_clips_;
    bool dynamic_spine_shader_replaced_ = false;
    std::vector<il2cpp::ScopedRoot> dynamic_highlight_cameras_;
    std::vector<il2cpp::ScopedRoot> dynamic_fog_cameras_;
    std::vector<il2cpp::ScopedUnityObject> dynamic_env_profiles_;
    il2cpp::ScopedUnityObject dynamic_camera_plugin_go_;
    MapAssetLibrary asset_lib_;
    TileMutator tile_mutator_;
    LevelDirector director_;
    LightingApplyResult live_lighting_res_;
    CustomMapBuildReport last_report_;
    std::vector<std::string> errors_;
};

}  // namespace ark::engine::custom_map
