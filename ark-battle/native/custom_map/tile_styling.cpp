#include "tile_styling.h"

#include "custom_map_util.h"
#include "map_geometry.h"
#include "unity_graphics.h"
#include "../il2cpp_helpers.h"
#include "../native_bindings.h"

#include <array>
#include <cmath>
#include <cstdint>
#include <string>
#include <unordered_map>

namespace ark::engine::custom_map {
namespace {

using il2cpp::Object;
using il2cpp::Runtime;
using native::Color32;
using native::MethodId;
using native::Vector2;
using native::Vector3;

std::uint32_t HashCell(std::int32_t row, std::int32_t col) noexcept {
    std::uint32_t h = static_cast<std::uint32_t>(row * 73856093) ^
                      static_cast<std::uint32_t>(col * 19349663) ^ 0x9E3779B9u;
    h ^= h >> 16;
    h *= 0x85EBCA6Bu;
    h ^= h >> 13;
    h *= 0xC2B2AE35u;
    h ^= h >> 16;
    return h;
}

std::unordered_map<std::int64_t, const TileStyleRule*> IndexCellOverrides(const CustomMapConfig& cfg) {
    std::unordered_map<std::int64_t, const TileStyleRule*> map;
    map.reserve(cfg.cell_overrides.size());
    for (const auto& ov : cfg.cell_overrides) {
        map[PackGridCoord(ov.row, ov.col)] = &ov.style;
    }
    return map;
}

void ApplyRule(const TileStyleRule& rule, std::int32_t row, std::int32_t col, ResolvedCellStyle& dst) {
    const std::uint32_t h = HashCell(row, col);
    if (!rule.mesh_variants.empty()) {
        dst.mesh = &rule.mesh_variants[h % rule.mesh_variants.size()];
        dst.surface = nullptr;
    } else if (rule.mesh.has_value()) {
        dst.mesh = &(*rule.mesh);
        dst.surface = nullptr;
    } else if (!rule.surface_variants.empty()) {
        dst.surface = &rule.surface_variants[h % rule.surface_variants.size()];
        dst.mesh = nullptr;
    } else if (rule.surface.has_value()) {
        dst.surface = &(*rule.surface);
        dst.mesh = nullptr;
    }
    if (!rule.overlay_mesh_variants.empty()) {
        dst.overlay_mesh = &rule.overlay_mesh_variants[h % rule.overlay_mesh_variants.size()];
    } else if (rule.overlay_mesh.has_value()) {
        dst.overlay_mesh = &(*rule.overlay_mesh);
    }
    if (rule.decal.has_value()) dst.decal = &(*rule.decal);
    if (rule.hide_base_surface) dst.hide_base_surface = true;
    if (rule.hide_base_cell) {
        dst.hide_base_cell = true;
        dst.hide_base_surface = true;
        dst.skip_outer_skirt = true;
    }
    if (rule.skip_outer_skirt) dst.skip_outer_skirt = true;
    if (rule.world_uv) dst.world_uv = true;
    if (std::fabs(rule.surface_z_offset) > 1e-4f) dst.surface_z_offset = rule.surface_z_offset;
    if (std::fabs(rule.rotation_deg) > 1e-3f) dst.rotation_deg = rule.rotation_deg;
}

ResolvedCellStyle ResolveStyleForCell(const TileInputCell& in,
                                      const CustomMapConfig& cfg,
                                      const std::unordered_map<std::int64_t, const TileStyleRule*>& ov_index) {
    ResolvedCellStyle res;
    if (!in.tile_key.empty()) {
        if (const auto it = cfg.tile_key_styles.find(in.tile_key); it != cfg.tile_key_styles.end()) {
            ApplyRule(it->second, in.row, in.col, res);
        }
    }
    if (const auto it = ov_index.find(PackGridCoord(in.row, in.col)); it != ov_index.end()) {
        ApplyRule(*it->second, in.row, in.col, res);
    }
    if (res.surface && res.surface->blend_mode == BlendMode::Transparent) res.skip_outer_skirt = true;
    if (res.mesh && res.mesh->material.blend_mode == BlendMode::Transparent) res.skip_outer_skirt = true;
    return res;
}

MeshData BuildLocalUnitQuad(float w, float h, float rot_deg, Color32 col,
                            bool use_world_uv = false, float world_x = 0.0f, float world_y = 0.0f) {
    MeshData md;
    const float hw = 0.5f * w;
    const float hh = 0.5f * h;
    const float rad = rot_deg * 0.017453292519943295f;
    const float cs = std::cos(rad);
    const float sn = std::sin(rad);
    auto rot_xy = [&](float x, float y) -> Vector3 { return {x * cs - y * sn, x * sn + y * cs, 0.0f}; };

    const Vector3 p0 = rot_xy(-hw, -hh);
    const Vector3 p1 = rot_xy(-hw,  hh);
    const Vector3 p2 = rot_xy( hw,  hh);
    const Vector3 p3 = rot_xy( hw, -hh);

    md.positions = {p0, p1, p2, p3};
    md.normals = {{0, 0, -1}, {0, 0, -1}, {0, 0, -1}, {0, 0, -1}};
    if (use_world_uv) {
        md.uvs = {
            {world_x + p0.x, world_y + p0.y},
            {world_x + p1.x, world_y + p1.y},
            {world_x + p2.x, world_y + p2.y},
            {world_x + p3.x, world_y + p3.y},
        };
    } else {
        md.uvs = {{0.0f, 0.0f}, {0.0f, 1.0f}, {1.0f, 1.0f}, {1.0f, 0.0f}};
    }
    md.colors = {col, col, col, col};
    md.triangles = {0, 1, 2, 0, 2, 3};
    return md;
}

void SpawnDecalQuad(Runtime& rt,
                    Object* parent_tf,
                    const std::string& name,
                    const DecalSpec& decal,
                    float world_x, float world_y, float top_z,
                    const HarvestedScene& scene,
                    MapAssetLibrary& assets,
                    float albedo_gain,
                    std::int32_t& io_verts,
                    std::int32_t& io_tris,
                    std::int32_t& io_decals) {
    Object* mat = assets.GetOrBuildMaterial(rt, "decal", scene.host_primary_mat,
                                            decal.material, nullptr, albedo_gain);
    if (!mat) return;

    const MeshData md = BuildLocalUnitQuad(decal.size[0], decal.size[1], decal.rotation_deg, Color32{255, 255, 255, 255});
    Object* umesh = CreateUnityMesh(rt, name, md);
    Object* mr = nullptr;
    Object* go = SpawnMeshObject(rt, name, parent_tf, umesh, mat, false, true, &mr);
    if (!go) return;
    ApplyRendererSortingLayer(rt, mr, "Map_Tile", -1);

    Object* tf = rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    Vector3 pos{world_x + decal.offset[0], world_y + decal.offset[1], top_z + decal.z_offset};
    std::array<void*, 1> pa{&pos};
    rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetPosition), pa);

    if (parent_tf) {
        if (const auto* get_ls = rt.TryFindMethod(parent_tf, "get_lossyScale", 0)) {
            const Vector3 pls = UnboxOr<Vector3>(rt, rt.Call(parent_tf, get_ls), Vector3{1.0f, 1.0f, 1.0f});
            if (std::fabs(pls.x - 1.0f) > 1e-3f || std::fabs(pls.y - 1.0f) > 1e-3f || std::fabs(pls.z - 1.0f) > 1e-3f) {
                Vector3 inv{
                    (std::fabs(pls.x) > 0.05f) ? (1.0f / pls.x) : 1.0f,
                    (std::fabs(pls.y) > 0.05f) ? (1.0f / pls.y) : 1.0f,
                    (std::fabs(pls.z) > 0.05f) ? (1.0f / pls.z) : 1.0f,
                };
                std::array<void*, 1> sa{&inv};
                rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetLocalScale), sa);
            }
        }
    }

    io_verts += static_cast<std::int32_t>(md.positions.size());
    io_tris += static_cast<std::int32_t>(md.triangles.size() / 3);
    ++io_decals;
}

Object* TryTileGraphicTransform(Runtime& rt, Object* tile) {
    if (!tile || !rt.HasField(rt.GetObjectClass(tile), "_graphic")) return nullptr;
    if (Object* g = rt.GetFieldValue(tile, "_graphic")) {
        return rt.Call(g, "get_transform");
    }
    return nullptr;
}

}  // namespace

ResolvedCellStyle ResolveTileStyleForCell(const TileInputCell& in, const CustomMapConfig& cfg) {
    ResolvedCellStyle res;
    if (!in.tile_key.empty()) {
        if (const auto it = cfg.tile_key_styles.find(in.tile_key); it != cfg.tile_key_styles.end()) {
            ApplyRule(it->second, in.row, in.col, res);
        }
    }
    for (const auto& ov : cfg.cell_overrides) {
        if (ov.row == in.row && ov.col == in.col) {
            ApplyRule(ov.style, in.row, in.col, res);
            break;
        }
    }
    if (res.surface && res.surface->blend_mode == BlendMode::Transparent) res.skip_outer_skirt = true;
    if (res.mesh && res.mesh->material.blend_mode == BlendMode::Transparent) res.skip_outer_skirt = true;
    return res;
}

void ComputeStyledCellMasks(const MapGridSnapshot& grid,
                            const MapTopology& topo,
                            const CustomMapConfig& cfg,
                            std::vector<bool>& out_skip_top_surface,
                            std::vector<bool>& out_skip_outer_skirt,
                            std::vector<bool>* out_skip_whole_cell) {
    const std::size_t n = static_cast<std::size_t>(topo.width * topo.height);
    out_skip_top_surface.assign(n, false);
    out_skip_outer_skirt.assign(n, false);
    if (out_skip_whole_cell) out_skip_whole_cell->assign(n, false);
    if (cfg.tile_key_styles.empty() && cfg.cell_overrides.empty()) return;

    const auto ov_index = IndexCellOverrides(cfg);
    for (std::size_t i = 0; i < n && i < grid.cells.size() && i < topo.cells.size(); ++i) {
        const auto& cell = topo.cells[i];
        if (cell.kind == CellKind::Void || cell.is_dynamic_block ||
            (cfg.enable_water_system && cell.is_water)) {
            continue;
        }
        const auto resolved = ResolveStyleForCell(grid.cells[i], cfg, ov_index);
        if (cell.kind == CellKind::Pit) {
            if (out_skip_whole_cell && (resolved.mesh != nullptr || resolved.hide_base_cell)) {
                (*out_skip_whole_cell)[i] = true;
            }
            continue;
        }
        out_skip_top_surface[i] = resolved.ReplacesTopSurface();
        out_skip_outer_skirt[i] = resolved.skip_outer_skirt;
        if (out_skip_whole_cell && resolved.hide_base_cell) (*out_skip_whole_cell)[i] = true;
    }
}

TileStylingStats SpawnStyledTilesAndDecals(
    Runtime& rt,
    Object* map,
    Object* root_tf,
    const MapGridSnapshot& grid,
    const MapTopology& topo,
    const CustomMapConfig& cfg,
    const HarvestedScene& scene,
    MapAssetLibrary& assets,
    std::int32_t& io_verts,
    std::int32_t& io_tris,
    std::vector<Object*>* out_opaque_mrs,
    const std::map<std::pair<std::int32_t, std::int32_t>, Object*>* mutable_cell_parents) {
    TileStylingStats stats;
    if (cfg.tile_key_styles.empty() && cfg.cell_overrides.empty() && cfg.decals.empty()) {
        return stats;
    }

    Object* styled_root = CreateGameObject(rt, "__StyledTiles", root_tf);
    Object* styled_tf = rt.Call(styled_root, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    Object* decal_root = CreateGameObject(rt, "__TileDecals", root_tf);
    Object* decal_tf = rt.Call(decal_root, rt.FindBoundMethod(MethodId::GameObjectGetTransform));

    const auto* get_tile = rt.FindBoundMethod(MethodId::MapGetTile);
    const auto ov_index = IndexCellOverrides(cfg);
    const std::size_t n = static_cast<std::size_t>(topo.width * topo.height);

    for (std::size_t i = 0; i < n && i < grid.cells.size() && i < topo.cells.size(); ++i) {
        const auto& in = grid.cells[i];
        const auto& cell = topo.cells[i];
        if (cell.kind == CellKind::Void || cell.is_dynamic_block ||
            (cfg.enable_water_system && cell.is_water)) {
            continue;
        }

        const auto resolved = ResolveStyleForCell(in, cfg, ov_index);
        if (!resolved.ReplacesTopSurface() && !resolved.overlay_mesh && !resolved.decal) continue;

        Object* cell_styled_tf = styled_tf;
        Object* cell_decal_tf = decal_tf;
        if (mutable_cell_parents) {
            if (const auto mit = mutable_cell_parents->find({in.row, in.col});
                mit != mutable_cell_parents->end() && mit->second != nullptr) {
                cell_styled_tf = mit->second;
                cell_decal_tf = mit->second;
            }
        }

        const bool is_pit = (cell.kind == CellKind::Pit);
        const bool is_highland = (cell.kind == CellKind::Highland);
        const bool attach_hl = !is_pit && cfg.enable_native_tile_highlights && cell.is_deployable;
        const bool attach_graphic = attach_hl || (!is_pit && cfg.per_cell_ground_graphics);
        Object* tile = nullptr;
        if ((attach_graphic || cfg.per_cell_ground_graphics) && map) {
            std::int32_t rr = in.row, cc = in.col;
            std::array<void*, 2> t_args{&rr, &cc};
            tile = rt.Call(map, get_tile, t_args);
        }

        if (resolved.mesh != nullptr) {
            Object* pad_mr = nullptr;
            if (assets.SpawnTilePad(rt, tile, cell_styled_tf, *resolved.mesh,
                                    scene.host_primary_mat, scene.host_atlas_tex, cfg.albedo_gain,
                                    in.row, in.col, in.world_x, in.world_y,
                                    cell.top_z, topo.base_lowland_z,
                                    attach_graphic, resolved.rotation_deg, &pad_mr,
                                    cell.has_vanilla_effect, !attach_hl)) {
                ++stats.styled_mesh_cells;
                if (attach_hl && tile) ++stats.native_highlights_attached;
                if (out_opaque_mrs && pad_mr && resolved.mesh->material.blend_mode == BlendMode::Opaque) {
                    out_opaque_mrs->push_back(pad_mr);
                }
            }
        } else if (resolved.surface != nullptr && !is_pit) {
            Object* mat = assets.GetOrBuildMaterial(rt, "styled_surf", scene.host_primary_mat,
                                                    *resolved.surface, nullptr, cfg.albedo_gain);
            if (mat) {
                float shade = 1.0f;
                if (cell.is_forbidden) shade = cfg.forbidden_shade;
                else if (cell.is_floor) shade = cfg.floor_shade;
                const Color32 col = MakeGray(shade);
                const bool cast_sh = is_highland && (resolved.surface->blend_mode != BlendMode::Transparent);
                const float surf_z = cell.has_vanilla_effect ? (cell.top_z + 0.004f) : cell.top_z;

                DeployableTileSurface surf;
                surf.row = in.row;
                surf.col = in.col;
                surf.is_highland = is_highland;
                surf.is_deployable = cell.is_deployable;
                surf.is_forbidden = cell.is_forbidden;
                surf.is_floor = cell.is_floor;
                surf.world_x = in.world_x;
                surf.world_y = in.world_y;
                surf.top_z = surf_z;
                surf.mesh = BuildLocalUnitQuad(1.0f, 1.0f, resolved.rotation_deg, col,
                                               resolved.world_uv, in.world_x, in.world_y);

                if (attach_graphic && tile) {
                    if (SpawnNativeHighlightableTile(rt, tile, cell_styled_tf, surf, mat, cast_sh, attach_hl)) {
                        ++stats.styled_surface_cells;
                        if (attach_hl) ++stats.native_highlights_attached;
                        io_verts += static_cast<std::int32_t>(surf.mesh.positions.size());
                        io_tris += static_cast<std::int32_t>(surf.mesh.triangles.size() / 3);
                    }
                } else {
                    const std::string nm = "styled_tile_" + std::to_string(in.row) + "_" + std::to_string(in.col);
                    Object* umesh = CreateUnityMesh(rt, nm, surf.mesh);
                    Object* smr = nullptr;
                    Object* go = SpawnMeshObject(rt, nm, cell_styled_tf, umesh, mat, cast_sh, true, &smr);
                    if (go) {
                        ApplyRendererSortingLayer(rt, smr, "Map_Tile", -1);
                        Object* tf = rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
                        Vector3 pos{in.world_x, in.world_y, surf_z};
                        std::array<void*, 1> pa{&pos};
                        rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetPosition), pa);
                        ++stats.styled_surface_cells;
                        io_verts += static_cast<std::int32_t>(surf.mesh.positions.size());
                        io_tris += static_cast<std::int32_t>(surf.mesh.triangles.size() / 3);
                    }
                }
            }
        }

        if (resolved.overlay_mesh != nullptr) {
            Object* ov_parent = cell_decal_tf;
            if (cfg.per_cell_ground_graphics && cell_decal_tf == decal_tf) {
                if (Object* gtf = TryTileGraphicTransform(rt, tile)) ov_parent = gtf;
            }
            TileMeshSpec ov_spec = *resolved.overlay_mesh;
            if (ov_spec.material.blend_mode == BlendMode::Transparent && ov_spec.material.render_queue < 0) {
                ov_spec.material.render_queue = 2975;
            }
            if (assets.SpawnTilePad(rt, nullptr, ov_parent, ov_spec,
                                    scene.host_primary_mat, scene.host_atlas_tex, cfg.albedo_gain,
                                    in.row, in.col, in.world_x, in.world_y,
                                    cell.top_z, topo.base_lowland_z,
                                    false, resolved.rotation_deg, nullptr,
                                    false, true, true)) {
                ++stats.decals_spawned;
            }
        }

        if (resolved.decal != nullptr) {
            Object* d_parent = cell_decal_tf;
            if (cfg.per_cell_ground_graphics && cell_decal_tf == decal_tf) {
                if (Object* gtf = TryTileGraphicTransform(rt, tile)) d_parent = gtf;
            }
            const std::string dname = "decal_" + std::to_string(in.row) + "_" + std::to_string(in.col);
            SpawnDecalQuad(rt, d_parent, dname, *resolved.decal,
                           in.world_x, in.world_y, cell.top_z,
                           scene, assets, cfg.albedo_gain,
                           io_verts, io_tris, stats.decals_spawned);
        }
    }

    for (std::size_t idx = 0; idx < cfg.decals.size(); ++idx) {
        const auto& d = cfg.decals[idx];
        float wx = 0.0f, wy = 0.0f, tz = topo.base_lowland_z;
        if (!d.use_world_pos) {
            if (d.row < 0 || d.row >= grid.height || d.col < 0 || d.col >= grid.width) continue;
            const std::size_t ci = static_cast<std::size_t>(d.row * grid.width + d.col);
            wx = grid.cells[ci].world_x;
            wy = grid.cells[ci].world_y;
            tz = (topo.cells[ci].kind == CellKind::Void) ? topo.base_highland_z : topo.cells[ci].top_z;
        }
        SpawnDecalQuad(rt, decal_tf, "custom_decal_" + std::to_string(idx), d,
                       wx, wy, tz, scene, assets, cfg.albedo_gain,
                       io_verts, io_tris, stats.decals_spawned);
    }

    return stats;
}

}  // namespace ark::engine::custom_map
