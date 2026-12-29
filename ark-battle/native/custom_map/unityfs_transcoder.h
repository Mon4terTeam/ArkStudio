#pragma once

#include "map_geometry.h"

#include <array>
#include <cstdint>
#include <filesystem>
#include <string>

namespace ark::engine::custom_map {

// Compact native binary mesh format (.arkm v1, little-endian, Arknights XY / -Z up space).
// Zero JSON parsing overhead — single contiguous read + pinned memcpy directly into UnityEngine.Mesh.
inline constexpr std::uint32_t kArkmVersion = 1u;
inline constexpr std::uint32_t kArkmFlagNormals = 1u << 0;
inline constexpr std::uint32_t kArkmFlagUvs = 1u << 1;
inline constexpr std::uint32_t kArkmFlagColors32 = 1u << 2;

struct ArkmHeader {
    char magic[4];
    std::uint32_t version;
    std::uint32_t flags;
    std::uint32_t vertex_count;
    std::uint32_t index_count;
    float bounds_min[3];
    float bounds_max[3];
};
static_assert(sizeof(ArkmHeader) == 44);

// Pure-C++ binary .arkm parser (zero Unity/IL2CPP dependency).
bool ReadArkmFile(const std::filesystem::path& path, MeshData& out_mesh,
                  std::array<float, 3>& out_min, std::array<float, 3>& out_max,
                  std::string& out_error);

// Pure-C++20 UnityFS v8 LZ4AK (compression type 4) -> standard Unity LZ4 (type 2) transcoder.
// Stages never-before-played official Arknights .ab bundles into StreamingAssets/AB/Windows
// cleanly on demand with zero external DLLs and zero /tmp writes.
namespace unityfs_lz4ak {

bool TranscodeFile(const std::filesystem::path& src_path, const std::filesystem::path& dst_path);

}  // namespace unityfs_lz4ak

}  // namespace ark::engine::custom_map
