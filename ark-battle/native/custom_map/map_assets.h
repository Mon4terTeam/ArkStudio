#pragma once

#include "map_config.h"
#include "map_geometry.h"
#include "map_topology.h"
#include "unityfs_transcoder.h"
#include "../il2cpp.h"

#include <array>
#include <cstdint>
#include <filesystem>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace ark::engine::custom_map {

struct LoadedMeshAsset {
    il2cpp::Object* unity_mesh = nullptr;  // Valid for current Unity scene lifetime
    std::array<float, 3> bounds_min{0.0f, 0.0f, 0.0f};
    std::array<float, 3> bounds_max{0.0f, 0.0f, 0.0f};
    std::array<float, 3> size{1.0f, 1.0f, 1.0f};
    std::int32_t vertex_count = 0;
    std::int32_t triangle_count = 0;
};

struct AssetLoadStats {
    std::int32_t textures_loaded = 0;
    std::int32_t texture_cache_hits = 0;
    std::int32_t meshes_loaded = 0;
    std::int32_t mesh_cache_hits = 0;
    std::int32_t bundle_cache_hits = 0;
    std::int32_t material_cache_hits = 0;
    std::int32_t persistent_texture_count = 0;
    std::int32_t persistent_mesh_count = 0;
    std::int32_t cached_bundle_count = 0;
    std::int32_t cached_material_count = 0;
    std::int32_t bundles_loaded = 0;
    std::int32_t tile_pads_spawned = 0;
    std::int32_t props_spawned = 0;
    std::int32_t spawned_vertices = 0;
    std::int32_t spawned_triangles = 0;
    std::vector<std::string> warnings;

    std::int32_t TotalCacheHits() const noexcept {
        return texture_cache_hits + mesh_cache_hits + bundle_cache_hits + material_cache_hits;
    }
};

// Pure-C++20 external texture, compact binary mesh (.arkm), and Unity AssetBundle (.ab) loader.
// Manages AssetBundle lifetime deterministically via RAII ScopedRoot / ScopedUnityObject while
// retaining verified persistent disk caches across live hot-rebuilds and battle switches.
class MapAssetLibrary final {
public:
    MapAssetLibrary() = default;
    ~MapAssetLibrary() = default;

    MapAssetLibrary(const MapAssetLibrary&) = delete;
    MapAssetLibrary& operator=(const MapAssetLibrary&) = delete;

    void SetAssetRoot(std::string_view root);
    void SetRealtimeLightsShader(il2cpp::Object* shader) noexcept { realtime_lights_shader_ = shader; }
    il2cpp::Object* RealtimeLightsShader() const noexcept { return realtime_lights_shader_; }

    // Preserves live-battle caches (AssetBundles, .ab meshes, derived textures, reusable Materials)
    // across RebuildLive() hot-reloads within the same battle unless asset_root changed, while
    // re-validating disk (mtime, size) stamps on next access.
    void BeginLiveRebuild(il2cpp::Runtime* rt, std::string_view new_asset_root) noexcept;
    // Unloads per-battle Unity AssetBundles and clears per-battle material/AB/derived caches while
    // retaining the bounded persistent LRU disk cache for standalone .png & .arkm assets.
    void Clear(il2cpp::Runtime* rt) noexcept;
    // Destroys & unroots ALL persistent cached Texture2D/Mesh/Shader assets (call on player Shutdown).
    void Shutdown(il2cpp::Runtime* rt) noexcept;

    il2cpp::Object* LoadTexture(il2cpp::Runtime& rt, std::string_view rel_or_abs_path,
                                bool clamp_wrap = false, bool linear = false);
    il2cpp::Object* LoadBundle(il2cpp::Runtime& rt, std::string_view rel_or_abs_path,
                               bool is_dep = false);
    il2cpp::Object* LoadBundleAsset(il2cpp::Runtime& rt, std::string_view bundle_path,
                                    std::string_view asset_name,
                                    const std::vector<std::string>& dep_bundles = {});
    il2cpp::Object* LoadMaterialFromBundle(il2cpp::Runtime& rt, const SurfaceSpec& spec);
    std::filesystem::path FindStreamingAbFile(il2cpp::Runtime& rt, std::string_view rel_dir,
                                              std::string_view prefix, std::string_view suffix);
    const LoadedMeshAsset* LoadMesh(il2cpp::Runtime& rt, std::string_view mesh_path,
                                    std::string_view bundle_path = {},
                                    std::string_view asset_name = {});

    // Builds (or returns cached) full PBR-capable Material on ArkCustom/SceneRealtimeLights or host shader.
    il2cpp::Object* BuildSurfaceMaterial(il2cpp::Runtime& rt,
                                         std::string_view label,
                                         il2cpp::Object* host_mat,
                                         const SurfaceSpec& spec,
                                         il2cpp::Object* fallback_tex,
                                         float albedo_gain);

    il2cpp::Object* GetOrBuildMaterial(il2cpp::Runtime& rt,
                                       std::string_view cache_tag,
                                       il2cpp::Object* host_mat,
                                       const SurfaceSpec& spec,
                                       il2cpp::Object* fallback_tex,
                                       float albedo_gain);

    // Spawns a sculpted 3D tile pad (optionally mounting official MeshTileGraphic directly onto it).
    bool SpawnTilePad(il2cpp::Runtime& rt,
                      il2cpp::Object* tile,
                      il2cpp::Object* parent_tf,
                      const TileMeshSpec& spec,
                      il2cpp::Object* host_mat,
                      il2cpp::Object* fallback_tex,
                      float albedo_gain,
                      std::int32_t row, std::int32_t col,
                      float world_x, float world_y,
                      float top_z, float base_lowland_z,
                      bool attach_native_highlight,
                      float rotation_deg = 0.0f,
                      il2cpp::Object** out_mr = nullptr,
                      bool protect_vanilla_effect = false,
                      bool prohibit_highlight = false,
                      bool align_base_on_surface = false);

    // Spawns a declarative 3D prop / landmark (.arkm or Unity .ab Mesh/GameObject prefab).
    bool SpawnProp(il2cpp::Runtime& rt,
                   il2cpp::Object* parent_tf,
                   const PropPlacementSpec& spec,
                   il2cpp::Object* host_mat,
                   il2cpp::Object* fallback_tex,
                   float albedo_gain,
                   const MapGridSnapshot& grid,
                   const MapTopology& topo,
                   il2cpp::Object** out_mr = nullptr);

    const AssetLoadStats& Stats() const noexcept { return stats_; }
    void RecordWarning(std::string_view msg) { Warn(msg); }
    bool IsExternalMesh(il2cpp::Object* mesh) const noexcept;
    bool IsCachedMaterial(il2cpp::Object* mat) const noexcept;
    bool IsCachedTexture(il2cpp::Object* tex) const noexcept;

private:
    static constexpr std::size_t kMaxPersistentTextures = 256u;
    static constexpr std::size_t kMaxPersistentMeshes = 384u;

    struct DiskStamp {
        std::uint64_t file_size = 0;
        std::int64_t mtime_ns = 0;
        bool valid = false;
    };

    struct LoadedBundle {
        il2cpp::ScopedRoot root;
        bool owned = false;
        std::uint64_t generation = 0;
        DiskStamp stamp;
        bool verified_this_build = false;
    };

    struct RootedAbMesh {
        il2cpp::ScopedRoot root;
        LoadedMeshAsset meta;
        std::string bundle_key;
        std::uint64_t bundle_generation = 0;
    };

    struct CachedDerivedTexture {
        il2cpp::ScopedUnityObject obj;
        il2cpp::Object* raw_ptr = nullptr;
    };

    struct CachedMaterialEntry {
        il2cpp::ScopedUnityObject obj;
        il2cpp::Object* raw_ptr = nullptr;
        std::vector<std::pair<std::filesystem::path, DiskStamp>> file_deps;
        std::vector<std::pair<std::string, std::uint64_t>> bundle_deps;
        bool verified_this_build = false;
        bool reusable_across_rebuilds = true;
    };

    struct PersistentTextureEntry {
        il2cpp::ScopedUnityObject obj;
        il2cpp::Object* raw_ptr = nullptr;
        std::uint64_t file_size = 0;
        std::int64_t mtime_ns = 0;
        std::uint64_t last_use_seq = 0;
    };

    struct PersistentMeshEntry {
        il2cpp::ScopedUnityObject obj;
        LoadedMeshAsset meta;
        std::uint64_t file_size = 0;
        std::int64_t mtime_ns = 0;
        std::uint64_t last_use_seq = 0;
    };

    struct PersistentShaderBundleEntry {
        il2cpp::ScopedRoot ab_root;
        il2cpp::ScopedRoot shader_root;
        std::uint64_t file_size = 0;
        std::int64_t mtime_ns = 0;
    };

    il2cpp::Object* BuildSurfaceMaterialImpl(il2cpp::Runtime& rt,
                                             std::string_view label,
                                             il2cpp::Object* host_mat,
                                             const SurfaceSpec& spec,
                                             il2cpp::Object* fallback_tex,
                                             float albedo_gain,
                                             bool track_in_owned);
    il2cpp::Object* LoadMaterialFromBundleImpl(il2cpp::Runtime& rt, const SurfaceSpec& spec,
                                               bool track_in_owned);
    void CollectSurfaceDeps(il2cpp::Runtime& rt,
                            const SurfaceSpec& spec,
                            std::vector<std::pair<std::filesystem::path, DiskStamp>>& out_files,
                            std::vector<std::pair<std::string, std::uint64_t>>& out_bundles);
    bool ValidateCachedMaterial(il2cpp::Runtime& rt, CachedMaterialEntry& entry);
    void InvalidateBundleDependents(il2cpp::Runtime* rt, const std::string& bundle_key) noexcept;

    void EvictOldestPersistentTexture(il2cpp::Runtime& rt) noexcept;
    void EvictOldestPersistentMesh(il2cpp::Runtime& rt) noexcept;
    void UnloadBundleEntry(il2cpp::Runtime* rt, LoadedBundle& entry) noexcept;
    void ReleasePersistentShaderBundle(il2cpp::Runtime* rt, PersistentShaderBundleEntry& entry) noexcept;

    std::filesystem::path ResolvePath(std::string_view p) const;
    std::filesystem::path ResolveBundlePath(il2cpp::Runtime& rt, std::string_view p);
    const std::filesystem::path& StreamingAbRoot(il2cpp::Runtime& rt);
    bool EnsureTranscodedInStreamingAb(il2cpp::Runtime& rt, std::string_view bundle_path);
    il2cpp::Object* FindAlreadyLoadedBundle(il2cpp::Runtime& rt, const std::filesystem::path& resolved) const;
    void Warn(std::string_view msg);

    std::filesystem::path asset_root_;
    std::filesystem::path streaming_ab_root_;
    bool streaming_ab_root_checked_ = false;
    il2cpp::Object* realtime_lights_shader_ = nullptr;
    std::unordered_map<std::string, il2cpp::Object*> textures_;
    std::unordered_map<std::string, LoadedMeshAsset> meshes_;
    std::unordered_map<std::string, RootedAbMesh> ab_meshes_;
    std::unordered_map<std::string, CachedDerivedTexture> live_derived_textures_;
    std::unordered_map<std::string, PersistentTextureEntry> persistent_textures_;
    std::unordered_map<std::string, PersistentMeshEntry> persistent_meshes_;
    std::unordered_map<std::string, PersistentShaderBundleEntry> persistent_shader_bundles_;
    std::uint64_t cache_use_seq_ = 0;
    std::uint64_t bundle_gen_seq_ = 0;
    std::unordered_map<std::string, CachedMaterialEntry> materials_;
    std::vector<il2cpp::ScopedUnityObject> owned_materials_;
    std::unordered_map<std::string, LoadedBundle> bundles_;
    std::vector<std::string> bundle_load_order_;
    AssetLoadStats stats_;
};

}  // namespace ark::engine::custom_map
