#include "map_decor.h"

#include "unity_graphics.h"
#include "../native_bindings.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <set>
#include <string>
#include <utility>

namespace ark::engine::custom_map {
namespace {

using il2cpp::Object;
using il2cpp::Runtime;
using native::MethodId;
using native::Vector3;

constexpr int kDr[4] = {1, 0, -1, 0};  // N, E, S, W
constexpr int kDc[4] = {0, 1, 0, -1};
constexpr float kNx[4] = {0.0f, 1.0f, 0.0f, -1.0f};
constexpr float kNy[4] = {1.0f, 0.0f, -1.0f, 0.0f};

bool IsTransparentCell(const std::vector<bool>& mask, std::size_t idx) noexcept {
    return idx < mask.size() && mask[idx];
}

std::uint32_t Hash2(std::int32_t a, std::int32_t b) noexcept {
    std::uint32_t h = static_cast<std::uint32_t>(a * 73856093) ^
                      static_cast<std::uint32_t>(b * 19349663) ^ 0x517CC1B7u;
    h ^= h >> 16;
    h *= 0x85EBCA6Bu;
    h ^= h >> 13;
    h *= 0xC2B2AE35u;
    h ^= h >> 16;
    return h;
}

std::uint8_t ComputeMatchedEdgeMask(const MapGridSnapshot& grid,
                                    const MapTopology& topo,
                                    const std::vector<bool>& transparent_mask,
                                    const EdgeTrimSpec& spec,
                                    std::int32_t r, std::int32_t c) {
    if (spec.match == EdgeMatchRule::ExplicitOnly) return 0u;
    const std::size_t idx = static_cast<std::size_t>(r * topo.width + c);
    const auto& in = grid.cells[idx];
    const auto& cell = topo.cells[idx];
    if (cell.kind == CellKind::Void || cell.kind == CellKind::Pit) return 0u;

    if (!spec.only_tile_keys.empty() && spec.only_tile_keys.find(in.tile_key) == spec.only_tile_keys.end()) return 0u;
    if (spec.exclude_tile_keys.find(in.tile_key) != spec.exclude_tile_keys.end()) return 0u;
    if (spec.exclude_cells.find({r, c}) != spec.exclude_cells.end()) return 0u;

    const bool self_trans = IsTransparentCell(transparent_mask, idx);

    auto neighbor_at = [&](int dir) -> const CellTopology* {
        const int nr = r + kDr[dir];
        const int nc = c + kDc[dir];
        if (nr < 0 || nr >= topo.height || nc < 0 || nc >= topo.width) return nullptr;
        return &topo.cells[static_cast<std::size_t>(nr * topo.width + nc)];
    };
    auto neighbor_trans = [&](int dir) -> bool {
        const int nr = r + kDr[dir];
        const int nc = c + kDc[dir];
        if (nr < 0 || nr >= topo.height || nc < 0 || nc >= topo.width) return false;
        return IsTransparentCell(transparent_mask, static_cast<std::size_t>(nr * topo.width + nc));
    };

    std::uint8_t mask = 0u;
    for (int dir = 0; dir < 4; ++dir) {
        const std::uint8_t bit = static_cast<std::uint8_t>(1u << dir);
        if ((spec.allowed_sides & bit) == 0u) continue;

        const CellTopology* nb = neighbor_at(dir);
        const bool nb_void = (nb == nullptr || nb->kind == CellKind::Void);
        const bool nb_pit = (nb != nullptr && nb->kind == CellKind::Pit);
        const bool nb_lower_low = (nb != nullptr && nb->kind == CellKind::Lowland && nb->top_z > cell.top_z + 0.08f);
        const bool nb_forb = (nb == nullptr || nb->kind == CellKind::Void || nb->is_forbidden);
        const bool nb_tr = neighbor_trans(dir);

        bool matched = false;
        switch (spec.match) {
        case EdgeMatchRule::HighlandVoid:
            matched = (cell.kind == CellKind::Highland) && nb_void;
            break;
        case EdgeMatchRule::HighlandDrop:
            matched = (cell.kind == CellKind::Highland) && (nb_lower_low || nb_pit);
            break;
        case EdgeMatchRule::HighlandOuter:
            matched = (cell.kind == CellKind::Highland) && (nb_void || nb_lower_low || nb_pit);
            break;
        case EdgeMatchRule::LowlandVoid:
            matched = (cell.kind == CellKind::Lowland) && !self_trans && nb_void;
            break;
        case EdgeMatchRule::LowlandPit:
            matched = (cell.kind == CellKind::Lowland) && nb_pit;
            break;
        case EdgeMatchRule::ArenaOuter:
            matched = !self_trans && nb_void;
            break;
        case EdgeMatchRule::TransparentOuter:
            matched = self_trans && (nb_void || nb_pit || (nb != nullptr && nb->kind == CellKind::Highland));
            break;
        case EdgeMatchRule::PlayableOuter:
            matched = !cell.is_forbidden && !self_trans && nb_forb && !nb_tr;
            break;
        case EdgeMatchRule::ExplicitOnly:
            matched = false;
            break;
        }
        if (matched) mask |= bit;
    }
    return mask;
}

float ComputeEdgeAnchorZ(const EdgeTrimSpec& spec, const CellTopology& cell,
                         const MapTopology& topo, const LoadedMeshAsset& asset) noexcept {
    const float sz = spec.z_scale;
    switch (spec.align) {
    case EdgeAlignMode::BaseAtLowland:
        return (topo.base_lowland_z + spec.z_offset) - asset.bounds_max[2] * sz;
    case EdgeAlignMode::TopBelowSurface:
        return (cell.top_z + spec.z_offset) - asset.bounds_min[2] * sz;
    case EdgeAlignMode::BaseOnSurface:
    default:
        return (cell.top_z + spec.z_offset) - asset.bounds_max[2] * sz;
    }
}

float ComputePropAlignZ(PropAlignMode align, float anchor_z, const LoadedMeshAsset& asset, float sz) noexcept {
    if (align == PropAlignMode::BaseOnSurface) return anchor_z - asset.bounds_max[2] * sz;
    if (align == PropAlignMode::TopBelowSurface) return anchor_z - asset.bounds_min[2] * sz;
    return anchor_z;
}

bool SpawnPositionedMesh(Runtime& rt,
                         Object* parent_tf,
                         const std::string& name,
                         const LoadedMeshAsset& asset,
                         Object* mat,
                         Vector3 pos,
                         Vector3 rot,
                         Vector3 scl,
                         bool cast_shadows,
                         bool receive_shadows) {
    Object* go = SpawnMeshObject(rt, name, parent_tf, asset.unity_mesh, mat, cast_shadows, receive_shadows);
    if (!go) return false;
    Object* tf = rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    std::array<void*, 1> pa{&pos}, ra{&rot}, sa{&scl};
    rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetPosition), pa);
    rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetEulerAngles), ra);
    rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetLocalScale), sa);
    return true;
}

}  // namespace

EdgeTrimStats SpawnEdgeTrims(Runtime& rt,
                             Object* root_tf,
                             const MapGridSnapshot& grid,
                             const MapTopology& topo,
                             const CustomMapConfig& cfg,
                             const HarvestedScene& scene,
                             MapAssetLibrary& assets,
                             const std::vector<bool>& transparent_cell_mask) {
    EdgeTrimStats stats;
    if (cfg.edge_trims.empty() || topo.width <= 0 || topo.height <= 0) return stats;

    Object* trims_root = CreateGameObject(rt, "__EdgeTrims", root_tf);
    Object* trims_tf = rt.Call(trims_root, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    const std::size_t n = static_cast<std::size_t>(topo.width * topo.height);

    for (std::size_t rule_i = 0; rule_i < cfg.edge_trims.size(); ++rule_i) {
        const auto& spec = cfg.edge_trims[rule_i];
        const LoadedMeshAsset* seg_asset = assets.LoadMesh(rt, spec.mesh_path, spec.bundle_path, spec.asset_name);
        if (!seg_asset || !seg_asset->unity_mesh) continue;

        Object* mat = assets.GetOrBuildMaterial(rt, "edge_trim", scene.host_primary_mat,
                                                spec.material, scene.host_atlas_tex, cfg.albedo_gain);
        if (!mat) continue;

        const LoadedMeshAsset* corner_asset = spec.corner_mesh_path.empty()
            ? nullptr
            : assets.LoadMesh(rt, spec.corner_mesh_path);

        std::vector<std::uint8_t> cell_masks(n, 0u);
        for (std::int32_t r = 0; r < topo.height; ++r) {
            for (std::int32_t c = 0; c < topo.width; ++c) {
                const std::size_t idx = static_cast<std::size_t>(r * topo.width + c);
                cell_masks[idx] = ComputeMatchedEdgeMask(grid, topo, transparent_cell_mask, spec, r, c);
            }
        }
        for (const auto& seg : spec.segments) {
            if (seg.row >= 0 && seg.row < topo.height && seg.col >= 0 && seg.col < topo.width) {
                cell_masks[static_cast<std::size_t>(seg.row * topo.width + seg.col)] |= seg.side_mask;
            }
        }

        const std::string tag = spec.name.empty() ? ("trim" + std::to_string(rule_i)) : spec.name;
        const bool cast_sh = spec.cast_shadows && (spec.material.blend_mode != BlendMode::Transparent);
        const bool native_x = (spec.length_axis == 1)
            ? true
            : ((spec.length_axis == 2) ? false : (seg_asset->size[0] >= seg_asset->size[1]));
        const float sx = native_x
            ? ((spec.length_fit > 0.0f) ? (spec.length_fit / (std::max)(0.05f, seg_asset->size[0])) : 1.0f)
            : spec.thickness_scale;
        const float sy = native_x
            ? spec.thickness_scale
            : ((spec.length_fit > 0.0f) ? (spec.length_fit / (std::max)(0.05f, seg_asset->size[1])) : 1.0f);
        std::set<std::pair<std::int32_t, std::int32_t>> spawned_corners;

        for (std::int32_t r = 0; r < topo.height; ++r) {
            for (std::int32_t c = 0; c < topo.width; ++c) {
                const std::size_t idx = static_cast<std::size_t>(r * topo.width + c);
                const std::uint8_t m = cell_masks[idx];
                if (m == 0u) continue;

                const auto& in = grid.cells[idx];
                const auto& cell = topo.cells[idx];
                const float seg_z = ComputeEdgeAnchorZ(spec, cell, topo, *seg_asset);

                for (int dir = 0; dir < 4; ++dir) {
                    if ((m & (1u << dir)) == 0u) continue;
                    float yaw = 0.0f;
                    if (native_x) yaw = (dir == 0) ? 0.0f : (dir == 1 ? -90.0f : (dir == 2 ? 180.0f : 90.0f));
                    else yaw = (dir == 0) ? 90.0f : (dir == 1 ? 0.0f : (dir == 2 ? -90.0f : 180.0f));
                    yaw += spec.yaw_offset_deg;

                    const std::string nm = tag + "_" + std::to_string(r) + "_" + std::to_string(c) + "_" + std::to_string(dir);
                    if (SpawnPositionedMesh(rt, trims_tf, nm, *seg_asset, mat,
                                            {in.world_x + kNx[dir] * spec.outward_offset,
                                             in.world_y + kNy[dir] * spec.outward_offset, seg_z},
                                            {0.0f, 0.0f, yaw},
                                            {sx, sy, spec.z_scale},
                                            cast_sh, spec.receive_shadows)) {
                        ++stats.trim_segments_spawned;
                    }
                }

                if (corner_asset && corner_asset->unity_mesh) {
                    struct CornerDef { std::uint8_t req; float ox; float oy; int dr; int dc; };
                    const CornerDef corners[4] = {
                        {static_cast<std::uint8_t>((1u << 0) | (1u << 1)),  spec.outward_offset,  spec.outward_offset, 1, 1},
                        {static_cast<std::uint8_t>((1u << 2) | (1u << 1)),  spec.outward_offset, -spec.outward_offset, 0, 1},
                        {static_cast<std::uint8_t>((1u << 2) | (1u << 3)), -spec.outward_offset, -spec.outward_offset, 0, 0},
                        {static_cast<std::uint8_t>((1u << 0) | (1u << 3)), -spec.outward_offset,  spec.outward_offset, 1, 0},
                    };
                    const float post_z = ComputeEdgeAnchorZ(spec, cell, topo, *corner_asset);
                    for (int ci = 0; ci < 4; ++ci) {
                        if ((m & corners[ci].req) != corners[ci].req) continue;
                        const std::pair<std::int32_t, std::int32_t> ck{r + corners[ci].dr, c + corners[ci].dc};
                        if (!spawned_corners.insert(ck).second) continue;

                        const std::string pnm = tag + "_post_" + std::to_string(ck.first) + "_" + std::to_string(ck.second);
                        if (SpawnPositionedMesh(rt, trims_tf, pnm, *corner_asset, mat,
                                                {in.world_x + corners[ci].ox, in.world_y + corners[ci].oy, post_z},
                                                {0.0f, 0.0f, 0.0f},
                                                {spec.corner_scale, spec.corner_scale, spec.z_scale},
                                                cast_sh, spec.receive_shadows)) {
                            ++stats.corner_posts_spawned;
                        }
                    }
                }
            }
        }
    }
    return stats;
}

WorldFramingStats SpawnWorldFraming(Runtime& rt,
                                    Object* root_tf,
                                    const MapGridSnapshot& grid,
                                    const MapTopology& topo,
                                    const CustomMapConfig& cfg,
                                    const HarvestedScene& scene,
                                    MapAssetLibrary& assets,
                                    const std::vector<bool>& transparent_cell_mask) {
    WorldFramingStats stats;
    if ((cfg.under_supports.empty() && cfg.backdrop_ring.empty()) || topo.width <= 0 || topo.height <= 0) {
        return stats;
    }

    Object* frame_root = CreateGameObject(rt, "__WorldFraming", root_tf);
    Object* frame_tf = rt.Call(frame_root, rt.FindBoundMethod(MethodId::GameObjectGetTransform));

    float min_x = 1e9f, max_x = -1e9f, min_y = 1e9f, max_y = -1e9f;
    bool has_solid = false;
    const std::size_t n = static_cast<std::size_t>(topo.width * topo.height);
    for (std::size_t i = 0; i < n && i < grid.cells.size() && i < topo.cells.size(); ++i) {
        if (topo.cells[i].kind == CellKind::Void) continue;
        min_x = (std::min)(min_x, grid.cells[i].world_x - 0.5f);
        max_x = (std::max)(max_x, grid.cells[i].world_x + 0.5f);
        min_y = (std::min)(min_y, grid.cells[i].world_y - 0.5f);
        max_y = (std::max)(max_y, grid.cells[i].world_y + 0.5f);
        has_solid = true;
    }
    if (!has_solid) return stats;

    // 1. Topology-driven under-arena deep support piers.
    for (std::size_t ui = 0; ui < cfg.under_supports.size(); ++ui) {
        const auto& u = cfg.under_supports[ui];
        Object* mat = assets.GetOrBuildMaterial(rt, "under_support", scene.host_primary_mat,
                                                u.material, scene.host_atlas_tex, cfg.albedo_gain);
        if (!mat) continue;

        const bool cast_sh = u.cast_shadows && (u.material.blend_mode != BlendMode::Transparent);
        const std::string tag = u.name.empty() ? ("support" + std::to_string(ui)) : u.name;

        for (std::int32_t r = 0; r < topo.height; r += u.stride_y) {
            for (std::int32_t c = 0; c < topo.width; c += u.stride_x) {
                const std::size_t idx = static_cast<std::size_t>(r * topo.width + c);
                const auto& cell = topo.cells[idx];
                if (cell.kind == CellKind::Void || cell.kind == CellKind::Pit) continue;
                if (idx < transparent_cell_mask.size() && transparent_cell_mask[idx]) continue;
                if (u.only_highland && cell.kind != CellKind::Highland) continue;

                const std::uint32_t h = Hash2(r, c);
                const std::string& mp = !u.mesh_variants.empty()
                    ? u.mesh_variants[h % u.mesh_variants.size()]
                    : u.mesh_path;
                const LoadedMeshAsset* asset = assets.LoadMesh(rt, mp);
                if (!asset || !asset->unity_mesh) continue;

                const auto& in = grid.cells[idx];
                const float pz = ComputePropAlignZ(PropAlignMode::TopBelowSurface,
                                                   topo.base_lowland_z + u.z_offset, *asset, u.scale[2]);
                const float yaw = u.random_yaw ? static_cast<float>((h % 4u) * 90u) : u.yaw_deg;

                if (SpawnPositionedMesh(rt, frame_tf,
                                        tag + "_" + std::to_string(r) + "_" + std::to_string(c),
                                        *asset, mat,
                                        {in.world_x, in.world_y, pz},
                                        {0.0f, 0.0f, yaw},
                                        {u.scale[0], u.scale[1], u.scale[2]},
                                        cast_sh, u.receive_shadows)) {
                    ++stats.under_supports_spawned;
                }
            }
        }
    }

    // 2. Bounding-box-driven outer perimeter backdrop ring.
    for (std::size_t bi = 0; bi < cfg.backdrop_ring.size(); ++bi) {
        const auto& b = cfg.backdrop_ring[bi];
        Object* mat = assets.GetOrBuildMaterial(rt, "backdrop_ring", scene.host_primary_mat,
                                                b.material, scene.host_atlas_tex, cfg.albedo_gain);
        if (!mat) continue;

        const bool cast_sh = b.cast_shadows && (b.material.blend_mode != BlendMode::Transparent);
        const std::string tag = b.name.empty() ? ("backdrop" + std::to_string(bi)) : b.name;

        auto spawn_along = [&](int side_idx, float x0, float y0, float x1, float y1, float inward_yaw) {
            const float dx = x1 - x0;
            const float dy = y1 - y0;
            const float len = std::sqrt(dx * dx + dy * dy);
            const int count = (std::max)(1, static_cast<int>(std::floor(len / b.spacing)) + 1);
            for (int k = 0; k < count; ++k) {
                const float t = (count == 1) ? 0.5f : (static_cast<float>(k) / static_cast<float>(count - 1));
                const std::uint32_t h = Hash2(side_idx * 31 + static_cast<int>(bi) * 7, k);
                const std::string& mp = !b.mesh_variants.empty()
                    ? b.mesh_variants[h % b.mesh_variants.size()]
                    : b.mesh_path;
                const LoadedMeshAsset* asset = assets.LoadMesh(rt, mp);
                if (!asset || !asset->unity_mesh) continue;

                const float jitter_norm = (static_cast<float>(h % 100u) / 99.0f) * 2.0f - 1.0f;
                const float pz = ComputePropAlignZ(b.align, b.z_level + jitter_norm * b.z_jitter, *asset, b.scale[2]);
                const float yaw = (b.face_inward ? inward_yaw : 0.0f) + b.yaw_offset_deg;

                if (SpawnPositionedMesh(rt, frame_tf,
                                        tag + "_s" + std::to_string(side_idx) + "_" + std::to_string(k),
                                        *asset, mat,
                                        {x0 + dx * t, y0 + dy * t, pz},
                                        {0.0f, 0.0f, yaw},
                                        {b.scale[0], b.scale[1], b.scale[2]},
                                        cast_sh, b.receive_shadows)) {
                    ++stats.backdrop_pieces_spawned;
                }
            }
        };

        if (b.sides & (1u << 0)) spawn_along(0, min_x - 1.0f, max_y + b.distance, max_x + 1.0f, max_y + b.distance, 180.0f);
        if (b.sides & (1u << 1)) spawn_along(1, max_x + b.distance, min_y - 0.5f, max_x + b.distance, max_y + 0.5f, 90.0f);
        if (b.sides & (1u << 2)) spawn_along(2, min_x - 1.0f, min_y - b.distance, max_x + 1.0f, min_y - b.distance, 0.0f);
        if (b.sides & (1u << 3)) spawn_along(3, min_x - b.distance, min_y - 0.5f, min_x - b.distance, max_y + 0.5f, -90.0f);
    }

    return stats;
}

}  // namespace ark::engine::custom_map
