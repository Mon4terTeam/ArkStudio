#pragma once

#include <array>
#include <cstdint>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

#include <nlohmann/json.hpp>

namespace ark::engine::custom_map {

enum class VoidPolicy : std::uint8_t {
    Explicit = 0,            // Only tile_empty / tile_acempty / explicit void_tiles are void.
    AutoOuterForbidden = 1,  // Carve outer-connected tile_forbidden not adjacent to playable cells.
    AllForbidden = 2,        // Carve all tile_forbidden except explicit solid_tiles (floating/skybridge arenas).
};

enum class BlendMode : std::uint8_t {
    Opaque = 0,       // Standard solid surface (_Mode=0, ZWrite=1, RQ=2000)
    Cutout = 1,       // Alpha-test cutout (_Mode=1, _ALPHATEST_ON, ZWrite=1, RQ=2450)
    Transparent = 2,  // Alpha-blended fade/glass (_Mode=2, _ALPHABLEND_ON, ZWrite=0, RQ=3000)
};

// Explicit user-mounted component enums (ZERO implicit auto-mounting!).
enum class CameraComponentType : std::uint8_t {
    None = 0,
    Draggable = 1,
    ScriptedMove = 2,
};

enum class CameraViewMode : std::uint8_t {
    Auto = 0,
    Default = 1,
    Medium = 2,
    Max = 3,
    Ultimate = 4,
    Up = 5,
    Custom = 6,
};

enum class VisionMode : std::uint8_t {
    None = 0,
    Night = 1,
    Pollute = 2,
    Fog = 3,
    Sight = 4,
    NightAndPollute = 5,
};

enum class TriggerKind : std::uint8_t {
    BattleStart = 0,
    Time = 1,
    Periodic = 2,
    WaveStart = 3,
    WaveClear = 4,
    UnitHpBelow = 5,
    UnitPhaseChange = 6,
    UnitDead = 7,
    VarChanged = 8,
    CustomEvent = 9,
};

enum class CondOp : std::uint8_t {
    Eq = 0,
    Ne = 1,
    Gt = 2,
    Gte = 3,
    Lt = 4,
    Lte = 5,
};

enum class ActionKind : std::uint8_t {
    TileSetState = 0,
    TileSetTileType = 1,
    VisualLayerSetActive = 2,
    CameraMove = 3,
    CameraShake = 4,
    UnitsClear = 5,
    WavesTriggerBranch = 6,
    WavesSkipWave = 7,
    RoutesRedirect = 8,
    PredefinedActivate = 9,
    PredefinedWithdraw = 10,
    AudioPlayBgm = 11,
    AudioPlaySe = 12,
    LightingSet = 13,
    VarSet = 14,
    EventEmit = 15,
};

enum class OccupantMode : std::uint8_t {
    Keep = 0,
    ForceWithdraw = 1,
    Kill = 2,
    None = 3,
};

enum class TransitionKind : std::uint8_t {
    Instant = 0,
    Dissolve = 1,
};

const char* CameraComponentTypeName(CameraComponentType t) noexcept;
const char* CameraViewModeName(CameraViewMode m) noexcept;
const char* VisionModeName(VisionMode m) noexcept;

struct CustomLightSpec {
    // Arknights uses XY horizontal, -Z UP:
    //   euler.x > 0 tilts light southward (lights north faces); euler.x < 0 lights camera-facing south cliffs.
    //   euler.y < 0 shines from east toward west (lights east faces).
    std::array<float, 3> euler_deg{24.0f, -28.0f, 0.0f};
    std::array<float, 3> color{1.0f, 0.96f, 0.90f};
    float intensity = 1.35f;
    bool cast_shadows = true;
    float shadow_strength = 0.56f;
};

// Declarative surface material binding (paths resolve relative to `asset_root` when relative):
//   - texture_path: external/extracted albedo PNG/JPG
//   - normal_path / metallic_path / emission_path / dissolve_path: optional PBR sidecar maps
//   - bundle_path + asset_name: optional Unity AssetBundle Texture2D/Material source
//   - tint: optional RGB color multiplier
struct SurfaceSpec {
    std::string texture_path;
    std::string normal_path;
    std::string metallic_path;
    std::string emission_path;
    std::string dissolve_path;
    std::string bundle_path;
    std::string asset_name;
    std::vector<std::string> dep_bundles;
    std::string shader_name;  // Optional explicit shader override (e.g. StandardBloomAndWaving, Standard-Ice)
    std::optional<std::array<float, 3>> tint;
    std::unordered_map<std::string, std::array<float, 4>> color_overrides;
    std::unordered_map<std::string, float> float_overrides;
    BlendMode blend_mode = BlendMode::Opaque;
    std::int32_t render_queue = -1;  // >= 0 overrides default RQ (supports 2001/2450/2960/3000/3100)
    std::array<float, 2> uv_scale{1.0f, 1.0f};
    std::array<float, 2> uv_offset{0.0f, 0.0f};
    float alpha = 1.0f;
    float alpha_cutoff = 0.5f;
    float bump_scale = 1.0f;
    float glossiness = 0.18f;
    float metallic = 0.0f;
    float wave_scale = 0.0f;  // > 0 enables vertex wind waving on Standard*AndWaving shaders (3D foliage)
    float dissolve = 0.0f;    // Explicit _Dissolve value (0.0 prevents accidental clipping on Dissolve shaders)
    bool allow_null_main_tex = false;  // Allows textureless/snow-only shaders (e.g. StandardToon / MT_LAND)
    std::optional<std::array<float, 3>> emission_color;

    bool HasExplicitSource() const noexcept {
        return !texture_path.empty() || !bundle_path.empty() || !shader_name.empty();
    }

    bool HasSource() const noexcept {
        return HasExplicitSource() || allow_null_main_tex;
    }
};

// Standalone portable water or planar mirror surface layer (supports multi-water, Spine clipping, & dynamic tides).
struct WaterLayerSpec {
    std::string name;
    std::string mode = "auto";  // "auto", "explicit_tiles", "flooded_lowland", "region_bounds"
    std::set<std::string> tile_keys;  // Optional tileKey filter
    std::optional<float> surface_z;   // Optional elevation relative to base_lowland_z (+Z down)
    std::optional<float> basin_depth;
    std::optional<std::array<float, 4>> region_xy;  // [min_x, min_y, max_x, max_y] for region_bounds / mirror
    SurfaceSpec surface;
    SurfaceSpec basin;
    bool attach_water_effect = false;
    bool is_planar_mirror = false;
    // Declarative Terrain x Unit visual interaction options.
    bool spine_intersect = false;
    std::string spine_intersect_mode = "water";    // "water" (Skeleton-AlphaSplit-Water) | "clip" (Skeleton-AlphaSplit-WaterClip)
    std::string spine_intersect_scope = "global";  // "global" (ALL units) | "tiles" (per-tile _SpineOnWaterTile)
    std::array<float, 4> spine_tint_color{0.0f, 0.5431f, 0.7721f, 0.547f};
    float spine_height_tweak = 0.8f;
    float spine_height_offset = 0.0f;
    bool distort_enable = false;                   // CameraEvent.AfterForwardOpaque _HGUnderWaterTex grab + HG_WATER_DISTORT
    bool dynamic_tide = false;                     // dynamicEnable + Unity Animation rig registered in Map.m_sceneEffects
    bool invisible_surface = false;                // SceneSpineIntersect hard-clip plane without spawning a visible water sheet
};

// Trilight ambient & fog settings inside `lighting`.
struct AtmosphereSpec {
    std::optional<std::array<float, 3>> ambient_sky;
    std::optional<std::array<float, 3>> ambient_equator;
    std::optional<std::array<float, 3>> ambient_ground;
    std::optional<bool> fog_enabled;
    std::optional<std::array<float, 3>> fog_color;
    std::optional<float> fog_density;
};

struct SurfaceOverrides {
    SurfaceSpec highland_top;
    SurfaceSpec highland_forbidden;
    SurfaceSpec highland_cliff;
    SurfaceSpec lowland_road;
    SurfaceSpec lowland_floor;
    SurfaceSpec outer_skirt;
    SurfaceSpec pit;
};

// Optional sculpted 3D mesh replacement for tile surfaces (e.g. sculpted highland deployable pads).
// When set, MeshTileGraphic mounts directly onto the spawned 3D pad's MeshRenderer.
struct TileMeshSpec {
    std::string mesh_path;    // .arkm compact binary mesh
    std::string bundle_path;  // optional Unity .ab bundle
    std::string asset_name;   // Mesh asset inside bundle
    SurfaceSpec material;
    float xy_fit = 0.985f;    // Target XY tile span (0 = raw mesh scale)
    float z_scale = 1.0f;     // Vertical scale (or height fit when fit_to_tile_height = true)
    float z_offset = 0.0f;    // Extra Z shift in battle space (-Z is UP)
    bool fit_to_tile_height = false;  // Stretch mesh Z to span [top_z, base_lowland_z]
    bool cast_shadows = true;
    bool keep_base_plateau = true;    // Keep seamless merged base underneath pad
};

struct TileMeshOverrides {
    std::optional<TileMeshSpec> highland_deployable;
    std::optional<TileMeshSpec> highland_forbidden;
    std::optional<TileMeshSpec> lowland_deployable;
};

// Generic decal quad overlay (e.g. cracked hazard borders, tactical runes, custom markings).
struct DecalSpec {
    SurfaceSpec material;
    std::array<float, 2> size{0.84f, 0.84f};
    float z_offset = -0.008f;  // Slightly above surface in -Z up space
    float rotation_deg = 0.0f;
    bool use_world_pos = false;
    std::int32_t row = 0;
    std::int32_t col = 0;
    std::array<float, 2> offset{0.0f, 0.0f};
};

// Generic visual style rule attachable to any tileKey (tile_key_styles) or exact (row, col) cell (cell_overrides).
struct TileStyleRule {
    std::optional<SurfaceSpec> surface;
    std::vector<SurfaceSpec> surface_variants;  // Deterministic per-cell hash selection
    std::optional<TileMeshSpec> mesh;
    std::vector<TileMeshSpec> mesh_variants;    // Deterministic per-cell hash selection
    std::optional<TileMeshSpec> overlay_mesh;   // 3D/patch mesh layered ON TOP of base tile (keeps base tile & highlight intact)
    std::vector<TileMeshSpec> overlay_mesh_variants;  // Deterministic per-cell hash selection for 3D overlays
    std::optional<DecalSpec> decal;             // Optional decal overlay stamped onto matching cells
    bool hide_base_surface = false;
    bool hide_base_cell = false;                // Skip entire procedural cell (top + cliff + skirt) when 3D tile mesh replaces whole block
    bool skip_outer_skirt = false;              // True automatically for transparent glass bridges
    bool world_uv = false;                      // Continuous world-space UVs (world_x/y) across adjacent styled surfaces
    float surface_z_offset = 0.0f;              // Elevates (-Z) or recesses (+Z) tile top_z before topology risers
    float rotation_deg = 0.0f;
};

struct CellStyleOverride {
    std::int32_t row = 0;
    std::int32_t col = 0;
    TileStyleRule style;
};

// Generic topology-driven edge architecture (balustrades, fences, glass railings, under-bridge braces).
enum class EdgeMatchRule : std::uint8_t {
    ExplicitOnly = 0,
    HighlandVoid = 1,
    HighlandDrop = 2,
    HighlandOuter = 3,
    LowlandVoid = 4,
    LowlandPit = 5,
    ArenaOuter = 6,        // Any non-void, non-transparent cell bordering Void/OOB
    TransparentOuter = 7,  // Any transparent-styled cell bordering Void/OOB/non-walkable
    PlayableOuter = 8,     // Any non-void, non-forbidden cell bordering Void/OOB/forbidden
};

enum class EdgeAlignMode : std::uint8_t {
    BaseOnSurface = 0,    // Mesh base (bounds_max[2]) rests on cell.top_z + z_offset (upright railings)
    BaseAtLowland = 1,    // Mesh base rests on base_lowland_z + z_offset (ground-anchored perimeter walls)
    TopBelowSurface = 2,  // Mesh top (bounds_min[2]) hangs from cell.top_z + z_offset (under-bridge braces)
};

struct EdgeSegmentRef {
    std::int32_t row = 0;
    std::int32_t col = 0;
    std::uint8_t side_mask = 0;  // bit0=N, bit1=E, bit2=S, bit3=W
};

struct EdgeTrimSpec {
    std::string name;
    EdgeMatchRule match = EdgeMatchRule::ArenaOuter;
    EdgeAlignMode align = EdgeAlignMode::BaseOnSurface;
    std::string mesh_path;
    std::string bundle_path;
    std::string asset_name;
    SurfaceSpec material;

    // Optional corner post mesh automatically spawned at 90-degree outer corners of matched edges.
    std::string corner_mesh_path;
    float corner_scale = 1.0f;

    // Mesh tangent axis: 0 = auto (longer horizontal axis), 1 = X, 2 = Y.
    std::uint8_t length_axis = 0;
    float length_fit = 1.0f;        // Scale along edge tangent (>0 fits tile edge; 0 keeps raw length)
    float thickness_scale = 1.0f;   // Scale perpendicular to edge tangent
    float z_scale = 1.0f;
    float outward_offset = 0.50f;   // Offset from cell center along outward edge normal
    float z_offset = 0.0f;          // Vertical offset (-Z is UP)
    float yaw_offset_deg = 0.0f;    // Extra Z rotation if source mesh faces opposite side
    bool cast_shadows = true;
    bool receive_shadows = true;

    std::uint8_t allowed_sides = 0x0Fu;  // bit0=N, bit1=E, bit2=S, bit3=W
    std::set<std::string> only_tile_keys;
    std::set<std::string> exclude_tile_keys;
    std::set<std::pair<std::int32_t, std::int32_t>> exclude_cells;
    std::vector<EdgeSegmentRef> segments;  // Explicit edge placements
};

enum class PropAlignMode : std::uint8_t {
    BaseOnSurface = 0,    // Mesh base (bounds_max[2]) rests at anchor_z (upright statues/trees/stairs)
    TopBelowSurface = 1,  // Mesh top (bounds_min[2]) hangs down from anchor_z (under-plaza pillars/piers)
    RawOrigin = 2,        // Mesh local origin sits directly at anchor_z (multi-story outer buildings)
};

// Declarative 3D prop / landmark placement anchored to a tile or world coordinate.
struct PropPlacementSpec {
    std::string name;
    std::string mesh_path;    // .arkm binary mesh
    std::string bundle_path;  // optional Unity .ab bundle (Mesh or GameObject prefab)
    std::string asset_name;
    SurfaceSpec material;
    PropAlignMode align = PropAlignMode::BaseOnSurface;

    // Anchor: either grid (row, col) on the tile surface, or raw world position when use_world_pos=true.
    std::int32_t row = 0;
    std::int32_t col = 0;
    bool use_world_pos = false;
    std::array<float, 3> offset{0.0f, 0.0f, 0.0f};        // Battle space (x, y, z; -Z is UP)
    std::array<float, 3> rotation_deg{0.0f, 0.0f, 0.0f};  // Unity Euler angles
    std::array<float, 3> scale{1.0f, 1.0f, 1.0f};
    float fit_xy = 0.0f;  // If > 0, uniformly scales mesh so max(size_x, size_y) == fit_xy
    bool cast_shadows = true;
    bool receive_shadows = true;
};

// Generic coordinate-free under-arena structural support piers (adapts automatically to any map grid).
struct UnderSupportSpec {
    std::string name;
    std::string mesh_path;
    std::vector<std::string> mesh_variants;
    SurfaceSpec material;
    std::int32_t stride_x = 3;
    std::int32_t stride_y = 3;
    float z_offset = 0.08f;       // Top attaches at base_lowland_z + z_offset, hangs into +Z
    std::array<float, 3> scale{1.0f, 1.0f, 1.0f};
    bool only_highland = false;
    bool random_yaw = true;
    float yaw_deg = 0.0f;
    bool cast_shadows = false;
    bool receive_shadows = true;
};

// Generic coordinate-free outer horizon framing ring around the live arena bounding box.
struct BackdropRingSpec {
    std::string name;
    std::string mesh_path;
    std::vector<std::string> mesh_variants;
    SurfaceSpec material;
    PropAlignMode align = PropAlignMode::TopBelowSurface;
    std::uint8_t sides = 0x0Fu;   // bit0=N, bit1=E, bit2=S, bit3=W
    float distance = 3.2f;        // Distance outside arena bounding box
    float spacing = 3.6f;         // Distance between modular pieces along each side
    float z_level = 0.0f;         // World Z anchor (-Z is UP)
    float z_jitter = 0.45f;       // Deterministic vertical variation for organic skyline
    float yaw_offset_deg = 0.0f;  // Extra rotation relative to inward-facing direction
    bool face_inward = true;
    std::array<float, 3> scale{1.0f, 1.0f, 1.0f};
    bool cast_shadows = false;
    bool receive_shadows = true;
};

// Real-time local light (Area rectangle / Point / Spot) evaluated in a single GPU pass
// by ArkCustom/SceneRealtimeLights (analytic LTC/Arvo diffuse + Karis GGX specular).
struct LocalLightSpec {
    std::int32_t type = 3;  // 0=Spot, 2=Point, 3=Area
    std::array<float, 3> pos{0.0f, 0.0f, 0.0f};
    std::array<float, 3> color{1.0f, 1.0f, 1.0f};  // sRGB 0..1
    float intensity = 1.0f;
    float range = 10.0f;
    std::array<float, 3> right{1.0f, 0.0f, 0.0f};
    std::array<float, 3> up{0.0f, 1.0f, 0.0f};
    std::array<float, 3> forward{0.0f, 0.0f, 1.0f};
    std::array<float, 2> area_size{1.0f, 1.0f};
    float spot_angle = 45.0f;
};

struct MapShadowsSpec {
    bool high_quality = true;      // Upgrade Unity QualitySettings shadowResolution/shadowDistance
    float shadow_distance = 55.0f; // Tight directional shadow frustum around arena [15, 150]
    bool cast_from_backdrop = true;// Enable directional shadow casting on raised tiles & outer props
    float pcf_radius = 1.35f;      // 9-tap screen-space soft PCF radius in pixels [0, 4]
    float shadow_ambient = 0.36f;  // Ambient attenuation inside directional shadows [0, 1]
    std::array<float, 3> shadow_tint{0.78f, 0.83f, 0.96f};  // Subtle cool Arknights shadow tint
    float contact_ao = 0.42f;      // Real-time GPU heightfield tight Contact AO [0, 1]
    float macro_ao = 0.28f;        // Real-time GPU heightfield wide architectural AO [0, 1]
    float local_occlusion = 0.55f; // Real-time GPU heightfield 5-step local-light wall occlusion [0, 1]
    bool heightfield_enabled = true;
};

// Canonical v2 declarative RealtimePbr lighting specification.
struct MapLightingSpec {
    std::string shader_bundle;  // Empty => auto-resolve ark_scene_realtime_lights.ab
    float exposure = 1.0f;      // Explicit theme/creator exposure multiplier [0.1, 4.0]
    float area_scale = 1.0f;    // [0.0, 10.0]
    float point_scale = 1.0f;   // [0.0, 10.0]
    float dir_scale = 1.0f;     // [0.0, 10.0]
    float spec_scale = 0.30f;   // [0.0, 5.0]
    float tonemap_knee = 1.15f; // [0.2, 5.0]

    bool has_explicit_sun = false;
    bool use_host_sun = false;  // Optional explicit override; defaults to !has_explicit_sun
    CustomLightSpec sun;        // Directional sun (euler_deg, color, intensity, cast_shadows, shadow_strength)
    bool has_fill_light = false;
    CustomLightSpec fill_light{{-32.0f, 28.0f, 0.0f}, {0.68f, 0.86f, 1.00f}, 0.0f, false, 0.0f};
    bool has_rim_light = false;
    CustomLightSpec rim_light{{-18.0f, -15.0f, 0.0f}, {0.78f, 0.89f, 1.00f}, 0.0f, false, 0.0f};

    AtmosphereSpec ambient;     // sky/equator/ground + fog
    MapShadowsSpec shadows;     // Tier 1 soft directional shadows + Tier 2 real-time GPU heightfield AO & local-light occlusion
    std::vector<LocalLightSpec> local_lights;
};

struct CameraComponentSpec {
    CameraComponentType type = CameraComponentType::None;
    CameraViewMode view_mode = CameraViewMode::Auto;   // auto | default | medium | max | ultimate | up | custom
    bool has_view_pos = false;
    std::array<float, 3> view_pos{0.0f, -5.60f, -8.92f};  // used when view_mode == custom
    bool has_fov = false;
    float fov = 40.0f;                                 // optional FOV override [20.0, 65.0]
    std::int32_t view_level = 2;                       // draggable: 0..4
    bool has_start_grid = false;
    std::array<std::int32_t, 2> start_grid{0, 0};      // draggable: [row, col]
    std::array<float, 3> origin_offset{0.0f, 0.0f, 0.0f};  // scripted_move: initial offset
    float move_time = 2.5f;                            // scripted_move: default pan duration (s)
};

struct VisionComponentSpec {
    VisionMode mode = VisionMode::None;
};

struct ComponentsSpec {
    CameraComponentSpec camera;
    VisionComponentSpec vision;
};

struct RegionSpec {
    std::vector<std::array<std::int32_t, 4>> rects;          // inclusive [r0, c0, r1, c1]
    std::vector<std::pair<std::int32_t, std::int32_t>> tiles;
    std::vector<std::string> tags;
    std::vector<std::array<std::int32_t, 4>> exclude_rects;
    std::vector<std::pair<std::int32_t, std::int32_t>> exclude_tiles;
};

struct VisualLayerSpec {
    std::string name;
    bool initial_visible = true;
    std::vector<PropPlacementSpec> props;
    std::vector<CellStyleOverride> tile_overrides;
};

struct DirectorConditionSpec {
    std::string var;
    CondOp op = CondOp::Eq;
    double value = 0.0;
};

struct DirectorTriggerSpec {
    TriggerKind kind = TriggerKind::BattleStart;
    double at = 0.0;
    double interval = 5.0;
    double start_delay = 0.0;
    std::int32_t max_count = 0;
    std::int32_t wave = 0;
    std::string unit;
    double ratio = 0.5;
    std::int32_t phase = 2;
    std::int32_t count = 1;
    std::string key;
    bool has_equals = false;
    double equals_val = 0.0;
    std::string name;
};

struct DirectorActionSpec {
    double delay = 0.0;
    ActionKind kind = ActionKind::EventEmit;

    // Region reference (named or inline)
    std::string region_name;
    bool has_inline_region = false;
    RegionSpec inline_region;

    // tile.set_state / tile.set_tile_type
    bool has_buildable = false;
    std::int32_t buildable_type = 0;  // 0=NONE, 1=MELEE, 2=RANGED, 3=ALL
    bool has_passable = false;
    bool passable = true;
    bool restore_initial = false;
    bool has_visible = false;
    bool visible = true;
    TransitionKind transition_kind = TransitionKind::Instant;
    float transition_duration = 0.0f;
    bool has_block_input = false;
    bool block_input = false;
    OccupantMode occupants_mode = OccupantMode::Keep;
    float respawn_ratio = 1.0f;
    std::string exclude_unit_path;
    std::vector<std::string> exclude_traps;

    std::string tile_key;
    bool has_height_type = false;
    std::int32_t height_type = 0;     // 0=LOWLAND, 1=HIGHLAND
    std::vector<std::pair<std::string, float>> tile_blackboard_floats;
    std::vector<std::pair<std::string, std::string>> tile_blackboard_strings;

    // visual_layer.set_active
    std::string layer_name;

    // camera.move / camera.shake
    bool has_offset = false;
    std::array<float, 3> offset{0.0f, 0.0f, 0.0f};
    bool has_target_grid = false;
    std::array<std::int32_t, 2> target_grid{0, 0};  // [row, col]
    float duration = 0.0f;
    bool tween = true;
    float intensity = 0.3f;

    // units.clear
    OccupantMode characters_mode = OccupantMode::None;
    OccupantMode enemies_mode = OccupantMode::None;
    std::uint32_t enemy_level_mask = 0;  // 0=all, bit0=NORMAL(1), bit1=ELITE(2), bit2=BOSS(4)
    std::vector<std::string> exclude_units;

    // waves.trigger_branch / routes.redirect / predefined.*
    std::string branch;
    bool loop = false;
    std::string enemy_filter;
    std::int32_t action_index = 0;
    std::int32_t route_index = -1;
    std::string alias;

    // audio.play_bgm / audio.play_se
    std::string bgm;
    std::string signal;

    // lighting.set
    bool has_exposure = false;
    float exposure = 1.0f;
    bool has_dir_color = false;
    std::array<float, 3> dir_color{1.0f, 1.0f, 1.0f};
    bool has_dir_intensity = false;
    float dir_intensity = 1.2f;
    bool has_ambient_scale = false;
    float ambient_scale = 1.0f;

    // var.set / event.emit
    std::string var_key;
    double var_value = 0.0;
    bool has_delta = false;
    double var_delta = 0.0;
    std::string event_name;
};

struct DirectorRuleSpec {
    std::string id;
    bool once = true;
    DirectorTriggerSpec on;
    std::vector<DirectorConditionSpec> conditions;
    std::vector<DirectorActionSpec> actions;
};

struct CustomMapConfig {
    bool enabled = false;
    std::string asset_root;  // Base folder for relative texture/mesh/bundle paths

    VoidPolicy void_policy = VoidPolicy::AutoOuterForbidden;
    std::set<std::pair<std::int32_t, std::int32_t>> void_tiles;
    std::set<std::pair<std::int32_t, std::int32_t>> solid_tiles;

    // Seamless plateau & silhouette geometry controls.
    bool merge_highlands = true;
    float bevel_width = 0.085f;
    float bevel_drop = 0.055f;
    float skirt_depth = 0.65f;
    float pit_depth = 0.72f;
    float top_uv_scale = 0.5f;
    float cliff_uv_scale = 0.5f;

    // Contact AO & subtle deployable grid readability.
    bool contact_ao_enabled = true;
    float contact_ao_strength = 0.46f;
    float contact_ao_width = 0.42f;
    bool grid_lines_enabled = true;
    float grid_line_alpha = 0.16f;

    // Neutral host stage hiding & tile highlight controls.
    bool hide_baked_scene = true;
    bool enable_native_tile_highlights = true;

    // Special terrain & dynamic tile bottom layer controls (0 hooks, 0 per-frame polling).
    bool auto_detect_dynamic_tiles = true;
    std::set<std::pair<std::int32_t, std::int32_t>> dynamic_tiles;
    bool enable_water_system = true;
    float water_surface_z = 0.12f;      // Water elevation below base_lowland_z (+Z is down)
    float water_basin_depth = 0.55f;    // Underwater riverbed depth below base_lowland_z
    SurfaceSpec water_surface;          // Optional primary water surface override
    SurfaceSpec water_basin;            // Optional primary riverbed override
    std::vector<WaterLayerSpec> water_layers;  // Standalone heterogeneous multi-water / mirror / clip layers
    bool enable_special_surfaces = true;
    bool enable_env_lighting_bridge = true;
    bool per_cell_ground_graphics = false;
    // Explicit-only alias for `components.vision.mode` (NEVER "auto").
    std::string dynamic_highlight_camera_mode = "none";

    // Explicit component mounting & declarative 30Hz level director (Shared JSON Contract).
    ComponentsSpec components;
    std::map<std::string, RegionSpec> regions;
    std::vector<VisualLayerSpec> visual_layers;
    std::map<std::string, double> vars;
    std::vector<DirectorRuleSpec> director;

    // Surface shading & camera fallback background.
    float shadow_strength = 0.56f;
    float albedo_gain = 1.0f;
    float cliff_bottom_shade = 0.55f;
    float forbidden_shade = 0.82f;
    float floor_shade = 0.88f;
    std::array<float, 3> fallback_bg_color{0.09f, 0.105f, 0.135f};

    // Zero-Shell theme-driven scene parameters (extracted from official source scenes).
    bool has_highland_height = false;
    float highland_height = 0.40f;
    bool has_emission_color = false;
    std::array<float, 3> emission_color{0.039215688f, 0.313725501f, 0.0f};
    std::string emission_color_hex = "#0A5000";
    bool has_highland_emission_color = false;
    std::array<float, 3> highland_emission_color{0.039215688f, 0.313725501f, 0.0f};
    std::string highland_emission_color_hex;
    std::string camera_effect;
    std::vector<std::string> map_effects;
    bool has_camera_background_color = false;
    std::array<float, 3> camera_background_color{0.06f, 0.07f, 0.10f};

    SurfaceOverrides surfaces;
    TileMeshOverrides tile_meshes;
    std::unordered_map<std::string, TileStyleRule> tile_key_styles;
    std::vector<CellStyleOverride> cell_overrides;
    std::vector<DecalSpec> decals;
    std::vector<EdgeTrimSpec> edge_trims;
    std::vector<UnderSupportSpec> under_supports;
    std::vector<BackdropRingSpec> backdrop_ring;
    std::vector<PropPlacementSpec> props;

    // Canonical v2 RealtimePbr lighting specification.
    MapLightingSpec lighting;
};

CustomMapConfig ParseCustomMapConfig(const nlohmann::json& j);
nlohmann::json SerializeCustomMapConfig(const CustomMapConfig& cfg);

}  // namespace ark::engine::custom_map
