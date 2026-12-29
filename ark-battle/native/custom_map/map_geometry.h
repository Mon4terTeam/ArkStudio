#pragma once

#include "map_config.h"
#include "map_topology.h"
#include "../native_bindings.h"

#include <array>
#include <cstdint>
#include <span>
#include <vector>

namespace ark::engine::custom_map {

struct MeshData {
    std::vector<native::Vector3> positions;
    std::vector<native::Vector3> normals;
    std::vector<native::Vector2> uvs;
    std::vector<native::Color32> colors;
    std::vector<std::int32_t> triangles;

    bool Empty() const noexcept { return triangles.empty(); }
    void Clear() noexcept {
        positions.clear();
        normals.clear();
        uvs.clear();
        colors.clear();
        triangles.clear();
    }
};

// Individual deployable tile surface mesh (in local tile coordinates around (world_x, world_y, top_z))
// so official Torappu.Battle.Tiles.MeshTileGraphic mounts DIRECTLY onto the tile's own textured MeshRenderer.
struct DeployableTileSurface {
    std::int32_t row = 0;
    std::int32_t col = 0;
    bool is_highland = false;
    bool is_deployable = true;
    bool is_forbidden = false;
    bool is_floor = false;
    float world_x = 0.0f;
    float world_y = 0.0f;
    float top_z = 0.0f;
    MeshData mesh;
};

struct TerrainMeshBundle {
    // Batched static layers (1 draw call each).
    MeshData highland_top_static;      // Non-deployable solid highland top faces (e.g. tile_forbidden)
    MeshData highland_cliff;           // Vertical cliff skirts below exposed highland edges
    MeshData lowland_road_static;      // Non-deployable road surfaces (e.g. start/end)
    MeshData lowland_floor_static;     // Unbuildable lowland floors (tile_floor / lowland forbidden)
    MeshData outer_skirt;              // Perimeter foundation skirt along Void boundaries
    MeshData pit_walls;                // Recessed pit interior walls & abyss floor
    MeshData contact_ao;               // Soft shadow strips & corner AO where Highland meets Lowland
    MeshData grid_lines;               // Subtle deployable tile border hairlines

    // Per-deployable-tile seamless surface meshes (for native MeshTileGraphic material highlights).
    std::vector<DeployableTileSurface> deployable_tiles;
};

struct ScenePalette {
    std::array<float, 3> highland_top{0.76f, 0.75f, 0.72f};
    std::array<float, 3> highland_forbidden{0.58f, 0.58f, 0.59f};
    std::array<float, 3> highland_cliff{0.50f, 0.50f, 0.52f};
    std::array<float, 3> lowland_road{0.64f, 0.63f, 0.61f};
    std::array<float, 3> lowland_floor{0.48f, 0.49f, 0.51f};
    std::array<float, 3> outer_skirt{0.36f, 0.37f, 0.40f};
    std::array<float, 3> accent{0.72f, 0.66f, 0.52f};
};

// Pure-C++ procedural terrain, AO, & fallback architectural surface generator (zero Unity/IL2CPP dep).
void EmitQuad(MeshData& m,
              native::Vector3 p0, native::Vector3 p1, native::Vector3 p2, native::Vector3 p3,
              native::Vector2 uv0, native::Vector2 uv1, native::Vector2 uv2, native::Vector2 uv3,
              native::Color32 c0, native::Color32 c1, native::Color32 c2, native::Color32 c3,
              native::Vector3 desired_normal);

inline void AccumulateMeshStats(const MeshData& m, std::int32_t& verts, std::int32_t& tris) noexcept {
    verts += static_cast<std::int32_t>(m.positions.size());
    tris += static_cast<std::int32_t>(m.triangles.size() / 3);
}

TerrainMeshBundle BuildTerrainMeshes(const MapGridSnapshot& grid,
                                     const MapTopology& topo,
                                     const CustomMapConfig& cfg,
                                     const std::vector<bool>* skip_top_surface = nullptr,
                                     const std::vector<bool>* skip_outer_skirt = nullptr,
                                     const std::vector<bool>* skip_whole_cell = nullptr);

std::vector<native::Color32> GenerateContactAoEdgeTexture(int size = 64);
std::vector<native::Color32> GenerateGridFrameTexture(int size = 64);

// Lazy procedural architectural surface fallback synthesizers (used only on unstyled blank maps).
ScenePalette ExtractScenePalette(std::span<const native::Color32> sampled_pixels);
std::vector<native::Color32> GenerateHighlandStoneTexture(int size,
                                                          std::array<float, 3> base_rgb,
                                                          std::array<float, 3> accent_rgb,
                                                          bool deployable_pad);
std::vector<native::Color32> GenerateLowlandPavementTexture(int size,
                                                            std::array<float, 3> base_rgb,
                                                            bool is_road);
std::vector<native::Color32> GenerateCliffMasonryTexture(int size,
                                                         std::array<float, 3> base_rgb,
                                                         std::array<float, 3> accent_rgb);

}  // namespace ark::engine::custom_map
