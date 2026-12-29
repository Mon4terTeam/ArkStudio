#include "dynamic_tiles.h"

#include "custom_map_util.h"
#include "map_geometry.h"
#include "tile_styling.h"
#include "unity_graphics.h"
#include "../il2cpp_helpers.h"
#include "../native_bindings.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <string>

namespace ark::engine::custom_map {
namespace {

using il2cpp::Object;
using il2cpp::Runtime;
using native::Color32;
using native::MethodId;
using native::Vector2;
using native::Vector3;

void EmitWall(MeshData& m,
              float x0, float y0, float x1, float y1,
              float z_top, float z_bot,
              Vector3 outward_normal,
              float uv_scale, float top_shade, float bot_shade) {
    if (z_bot <= z_top + 1e-4f) return;
    float dir_mul = 1.0f;
    if (outward_normal.y < -0.5f) dir_mul = 1.02f;
    else if (outward_normal.y > 0.5f) dir_mul = 0.86f;
    else if (outward_normal.x > 0.5f) dir_mul = 0.94f;
    else if (outward_normal.x < -0.5f) dir_mul = 0.90f;

    const Color32 ct = MakeGray(top_shade * dir_mul);
    const Color32 cb = MakeGray(bot_shade * dir_mul);
    const float v1 = (z_bot - z_top) * uv_scale;

    EmitQuad(m,
             {x0, y0, z_top}, {x1, y1, z_top}, {x1, y1, z_bot}, {x0, y0, z_bot},
             {0.0f, 0.0f}, {uv_scale, 0.0f}, {uv_scale, v1}, {0.0f, v1},
             ct, ct, cb, cb, outward_normal);
}

MeshData BuildDynamicBlockMesh(const TileInputCell& in,
                               const CellTopology& cell,
                               const MapTopology& topo,
                               const CustomMapConfig& cfg) {
    MeshData m;
    const bool is_high = (cell.kind == CellKind::Highland);
    const float h = 0.498f;
    const float b = is_high ? (std::min)(cfg.bevel_width, 0.12f) : 0.03f;
    const float z_lip = is_high ? cfg.bevel_drop : 0.02f;
    const float block_depth = is_high
        ? (std::max)(0.42f, (topo.base_lowland_z - cell.top_z) + 0.12f)
        : (std::max)(0.30f, (std::min)(cfg.skirt_depth, 0.55f));

    const float base_shade = cell.is_forbidden ? cfg.forbidden_shade
                           : (cell.is_floor ? cfg.floor_shade : 1.0f);
    const float lip_shade = base_shade * 0.86f;
    const float uv_s = cfg.top_uv_scale;
    const float gx[4] = {-h, -h + b, h - b, h};
    const float gy[4] = {-h, -h + b, h - b, h};

    for (int j = 0; j < 3; ++j) {
        for (int i = 0; i < 3; ++i) {
            auto corner_z = [&](int ci, int cj) -> float {
                return (ci == 0 || ci == 3 || cj == 0 || cj == 3) ? z_lip : 0.0f;
            };
            auto corner_c = [&](float z) -> Color32 {
                return (z > 1e-4f) ? MakeGray(lip_shade) : MakeGray(base_shade);
            };
            const float lx0 = gx[i], ly0 = gy[j], lz0 = corner_z(i, j);
            const float lx1 = gx[i + 1], ly1 = gy[j], lz1 = corner_z(i + 1, j);
            const float lx2 = gx[i + 1], ly2 = gy[j + 1], lz2 = corner_z(i + 1, j + 1);
            const float lx3 = gx[i], ly3 = gy[j + 1], lz3 = corner_z(i, j + 1);

            Vector3 n = VecCross(VecSub({lx1, ly1, lz1}, {lx0, ly0, lz0}),
                                 VecSub({lx2, ly2, lz2}, {lx0, ly0, lz0}));
            if (n.z > 0.0f) n = {-n.x, -n.y, -n.z};

            EmitQuad(m,
                     {lx0, ly0, lz0}, {lx1, ly1, lz1}, {lx2, ly2, lz2}, {lx3, ly3, lz3},
                     {(in.world_x + lx0 + 0.5f) * uv_s, (in.world_y + ly0 + 0.5f) * uv_s},
                     {(in.world_x + lx1 + 0.5f) * uv_s, (in.world_y + ly1 + 0.5f) * uv_s},
                     {(in.world_x + lx2 + 0.5f) * uv_s, (in.world_y + ly2 + 0.5f) * uv_s},
                     {(in.world_x + lx3 + 0.5f) * uv_s, (in.world_y + ly3 + 0.5f) * uv_s},
                     corner_c(lz0), corner_c(lz1), corner_c(lz2), corner_c(lz3), n);
        }
    }

    const float w_top = base_shade * 0.84f;
    const float w_bot = base_shade * cfg.cliff_bottom_shade;
    EmitWall(m, -h,  h,  h,  h, z_lip, block_depth, { 0.0f,  1.0f, 0.0f}, cfg.cliff_uv_scale, w_top, w_bot);
    EmitWall(m,  h, -h,  h,  h, z_lip, block_depth, { 1.0f,  0.0f, 0.0f}, cfg.cliff_uv_scale, w_top, w_bot);
    EmitWall(m, -h, -h,  h, -h, z_lip, block_depth, { 0.0f, -1.0f, 0.0f}, cfg.cliff_uv_scale, w_top, w_bot);
    EmitWall(m, -h, -h, -h,  h, z_lip, block_depth, {-1.0f,  0.0f, 0.0f}, cfg.cliff_uv_scale, w_top, w_bot);

    const Color32 bot_c = MakeGray(base_shade * 0.35f);
    EmitQuad(m,
             {-h, -h, block_depth}, {h, -h, block_depth}, {h, h, block_depth}, {-h, h, block_depth},
             {0.0f, 0.0f}, {1.0f, 0.0f}, {1.0f, 1.0f}, {0.0f, 1.0f},
             bot_c, bot_c, bot_c, bot_c, {0.0f, 0.0f, 1.0f});
    return m;
}

}  // namespace

DynamicTileStats SpawnDynamicTiles(Runtime& rt,
                                   Object* map,
                                   Object* root_tf,
                                   const MapGridSnapshot& grid,
                                   const MapTopology& topo,
                                   const CustomMapConfig& cfg,
                                   const HarvestedScene& scene,
                                   MapAssetLibrary& assets,
                                   std::int32_t& io_verts,
                                   std::int32_t& io_tris) {
    DynamicTileStats stats;
    if (!map || !root_tf || topo.stats.dynamic_block_cells <= 0) return stats;

    Object* dyn_root = CreateGameObject(rt, "__DynamicTiles", root_tf);
    Object* dyn_tf = rt.Call(dyn_root, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    const auto* get_tile = rt.FindBoundMethod(MethodId::MapGetTile);
    const auto* set_pos = rt.FindBoundMethod(MethodId::TransformSetPosition);
    const auto* set_euler = rt.FindBoundMethod(MethodId::TransformSetEulerAngles);
    const auto* set_scale = rt.FindBoundMethod(MethodId::TransformSetLocalScale);

    const std::size_t n = static_cast<std::size_t>(topo.width * topo.height);
    for (std::size_t i = 0; i < n && i < grid.cells.size() && i < topo.cells.size(); ++i) {
        const auto& cell = topo.cells[i];
        if (!cell.is_dynamic_block) continue;
        if (cell.kind != CellKind::Highland && cell.kind != CellKind::Lowland) continue;

        const auto& in = grid.cells[i];
        std::int32_t rr = in.row, cc = in.col;
        std::array<void*, 2> t_args{&rr, &cc};
        Object* tile = rt.Call(map, get_tile, t_args);
        if (!tile) continue;

        const bool is_high = (cell.kind == CellKind::Highland);
        Object* default_mat = is_high
            ? (cell.is_deployable ? scene.highland_top_mat : scene.highland_forbidden_mat)
            : (cell.is_floor || cell.is_forbidden ? scene.lowland_floor_mat : scene.lowland_road_mat);
        if (!default_mat) default_mat = scene.highland_top_mat ? scene.highland_top_mat : scene.lowland_road_mat;

        const ResolvedCellStyle resolved = ResolveTileStyleForCell(in, cfg);
        const std::string name = "dyn_tile_" + std::to_string(in.row) + "_" + std::to_string(in.col);
        Object* root_block_go = nullptr;
        bool was_styled = false;
        std::int32_t added_verts = 0;
        std::int32_t added_tris = 0;

        if (resolved.mesh != nullptr) {
            const auto& mspec = *resolved.mesh;
            const LoadedMeshAsset* asset = assets.LoadMesh(rt, mspec.mesh_path, mspec.bundle_path, mspec.asset_name);
            Object* pad_mat = asset
                ? assets.GetOrBuildMaterial(rt, "dyn_pad:" + mspec.mesh_path,
                                            scene.host_primary_mat, mspec.material,
                                            scene.host_atlas_tex, cfg.albedo_gain)
                : nullptr;
            if (asset && asset->unity_mesh && pad_mat) {
                const float sx = (mspec.xy_fit > 0.0f) ? (mspec.xy_fit / (std::max)(0.2f, asset->size[0])) : 1.0f;
                const float sy = (mspec.xy_fit > 0.0f) ? (mspec.xy_fit / (std::max)(0.2f, asset->size[1])) : 1.0f;
                float sz = mspec.z_scale;
                const float eff_z_off = cell.has_vanilla_effect ? (std::max)(mspec.z_offset, 0.004f) : mspec.z_offset;
                if (mspec.fit_to_tile_height) {
                    const float target_h = (std::max)(0.12f, topo.base_lowland_z - (cell.top_z + eff_z_off));
                    sz = (target_h / (std::max)(0.05f, asset->size[2])) * mspec.z_scale;
                }
                const float pos_z = (cell.top_z + eff_z_off) - asset->bounds_min[2] * sz;
                const bool cast_sh = mspec.cast_shadows && (mspec.material.blend_mode != BlendMode::Transparent);
                const float mesh_thickness = asset->size[2] * sz;
                const bool needs_closed_hull =
                    (mesh_thickness < 0.25f) && !mspec.fit_to_tile_height && mspec.keep_base_plateau && default_mat;

                if (needs_closed_hull) {
                    const MeshData md = BuildDynamicBlockMesh(in, cell, topo, cfg);
                    Object* umesh = CreateUnityMesh(rt, name + "_hull", md);
                    root_block_go = SpawnMeshObject(rt, name, dyn_tf, umesh, default_mat, true, true);
                    if (root_block_go) {
                        Object* rtf = rt.Call(root_block_go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
                        Vector3 rpos{in.world_x, in.world_y, cell.top_z + 0.012f};
                        std::array<void*, 1> rpa{&rpos};
                        rt.Call(rtf, set_pos, rpa);
                        added_verts += static_cast<std::int32_t>(md.positions.size());
                        added_tris += static_cast<std::int32_t>(md.triangles.size() / 3);

                        if (Object* cap_go = SpawnMeshObject(rt, name + "_cap", rtf, asset->unity_mesh, pad_mat, cast_sh, true)) {
                            Object* ctf = rt.Call(cap_go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
                            Vector3 cpos{in.world_x, in.world_y, pos_z};
                            Vector3 cscl{sx, sy, sz};
                            std::array<void*, 1> cpa{&cpos}, csa{&cscl};
                            rt.Call(ctf, set_pos, cpa);
                            if (std::fabs(resolved.rotation_deg) > 1e-3f) {
                                Vector3 crot{0.0f, 0.0f, resolved.rotation_deg};
                                std::array<void*, 1> cra{&crot};
                                rt.Call(ctf, set_euler, cra);
                            }
                            rt.Call(ctf, set_scale, csa);
                            added_verts += asset->vertex_count;
                            added_tris += asset->triangle_count;
                            was_styled = true;
                        }
                    }
                } else {
                    root_block_go = SpawnMeshObject(rt, name, dyn_tf, asset->unity_mesh, pad_mat, cast_sh, true);
                    if (root_block_go) {
                        Object* tf = rt.Call(root_block_go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
                        Vector3 pos{in.world_x, in.world_y, pos_z};
                        Vector3 scl{sx, sy, sz};
                        std::array<void*, 1> pa{&pos}, sa{&scl};
                        rt.Call(tf, set_pos, pa);
                        if (std::fabs(resolved.rotation_deg) > 1e-3f) {
                            Vector3 rot{0.0f, 0.0f, resolved.rotation_deg};
                            std::array<void*, 1> ra{&rot};
                            rt.Call(tf, set_euler, ra);
                        }
                        rt.Call(tf, set_scale, sa);
                        added_verts += asset->vertex_count;
                        added_tris += asset->triangle_count;
                        was_styled = true;
                    }
                }
            }
        }

        if (!root_block_go) {
            Object* block_mat = default_mat;
            bool cast_sh = true;
            if (resolved.surface != nullptr) {
                if (Object* smat = assets.GetOrBuildMaterial(rt, "dyn_surf",
                                                             scene.host_primary_mat, *resolved.surface,
                                                             nullptr, cfg.albedo_gain)) {
                    block_mat = smat;
                    cast_sh = (resolved.surface->blend_mode != BlendMode::Transparent);
                    was_styled = true;
                }
            }
            if (!block_mat) continue;

            const MeshData md = BuildDynamicBlockMesh(in, cell, topo, cfg);
            Object* umesh = CreateUnityMesh(rt, name, md);
            root_block_go = SpawnMeshObject(rt, name, dyn_tf, umesh, block_mat, cast_sh, true);
            if (!root_block_go) continue;

            Object* tf = rt.Call(root_block_go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
            Vector3 pos{in.world_x, in.world_y, cell.top_z};
            std::array<void*, 1> pa{&pos};
            rt.Call(tf, set_pos, pa);
            added_verts += static_cast<std::int32_t>(md.positions.size());
            added_tris += static_cast<std::int32_t>(md.triangles.size() / 3);
        }

        if (resolved.overlay_mesh != nullptr && root_block_go) {
            Object* rtf = rt.Call(root_block_go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
            TileMeshSpec ov_spec = *resolved.overlay_mesh;
            if (ov_spec.material.blend_mode == BlendMode::Transparent && ov_spec.material.render_queue < 0) {
                ov_spec.material.render_queue = 2975;
            }
            if (assets.SpawnTilePad(rt, nullptr, rtf, ov_spec,
                                    scene.host_primary_mat, scene.host_atlas_tex, cfg.albedo_gain,
                                    in.row, in.col, in.world_x, in.world_y,
                                    cell.top_z, topo.base_lowland_z,
                                    false, resolved.rotation_deg, nullptr,
                                    false, true, true)) {
                was_styled = true;
            }
        }

        if (resolved.decal != nullptr && root_block_go) {
            const auto& dec = *resolved.decal;
            if (Object* dmat = assets.GetOrBuildMaterial(rt, "dyn_decal", scene.host_primary_mat,
                                                         dec.material, nullptr, cfg.albedo_gain)) {
                MeshData dmd;
                const float hw = 0.5f * dec.size[0];
                const float hh = 0.5f * dec.size[1];
                const float rad = dec.rotation_deg * 0.017453292519943295f;
                const float cs = std::cos(rad), sn = std::sin(rad);
                auto rxy = [&](float x, float y) -> Vector3 { return {x * cs - y * sn, x * sn + y * cs, 0.0f}; };
                const Color32 white{255, 255, 255, 255};
                dmd.positions = {rxy(-hw, -hh), rxy(-hw, hh), rxy(hw, hh), rxy(hw, -hh)};
                dmd.normals = {{0, 0, -1}, {0, 0, -1}, {0, 0, -1}, {0, 0, -1}};
                dmd.uvs = {{0, 0}, {0, 1}, {1, 1}, {1, 0}};
                dmd.colors = {white, white, white, white};
                dmd.triangles = {0, 1, 2, 0, 2, 3};

                Object* rtf = rt.Call(root_block_go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
                Object* dmesh = CreateUnityMesh(rt, name + "_decal", dmd);
                if (Object* dgo = SpawnMeshObject(rt, name + "_decal", rtf, dmesh, dmat, false, true)) {
                    Object* dtf = rt.Call(dgo, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
                    Vector3 dpos{in.world_x + dec.offset[0], in.world_y + dec.offset[1], cell.top_z + dec.z_offset};
                    std::array<void*, 1> dpa{&dpos};
                    rt.Call(dtf, set_pos, dpa);
                    if (const auto* get_ls = rt.TryFindMethod(rtf, "get_lossyScale", 0)) {
                        const Vector3 pls = UnboxOr<Vector3>(rt, rt.Call(rtf, get_ls), Vector3{1.0f, 1.0f, 1.0f});
                        if (std::fabs(pls.x - 1.0f) > 1e-3f || std::fabs(pls.y - 1.0f) > 1e-3f || std::fabs(pls.z - 1.0f) > 1e-3f) {
                            Vector3 inv{
                                (std::fabs(pls.x) > 0.05f) ? (1.0f / pls.x) : 1.0f,
                                (std::fabs(pls.y) > 0.05f) ? (1.0f / pls.y) : 1.0f,
                                (std::fabs(pls.z) > 0.05f) ? (1.0f / pls.z) : 1.0f,
                            };
                            std::array<void*, 1> dsa{&inv};
                            rt.Call(dtf, set_scale, dsa);
                        }
                    }
                    added_verts += 4;
                    added_tris += 2;
                    was_styled = true;
                }
            }
        }

        const bool allow_hl = cfg.enable_native_tile_highlights && cell.is_deployable;
        if (AttachMeshTileGraphic(rt, tile, root_block_go, allow_hl)) {
            ++stats.blocks_spawned;
            if (cell.is_deployable) ++stats.deployable_blocks;
            else ++stats.non_deployable_blocks;
            if (was_styled) ++stats.styled_blocks;
            io_verts += added_verts;
            io_tris += added_tris;
        }
    }
    return stats;
}

std::int32_t RefreshDynamicTransformAnchors(Runtime& rt, Object* map, const MapGridSnapshot& grid) {
    if (!map || grid.width <= 0 || grid.height <= 0) return 0;

    std::int32_t refreshed = 0;
    const auto* get_tile = rt.FindBoundMethod(MethodId::MapGetTile);
    const auto* init_status = rt.FindBoundMethod(MethodId::TileInitDefaultTransformStatus);
    const auto* get_pos = rt.FindBoundMethod(MethodId::TransformGetPosition);
    const auto* set_pos = rt.FindBoundMethod(MethodId::TransformSetPosition);

    for (std::int32_t r = 0; r < grid.height; ++r) {
        for (std::int32_t c = 0; c < grid.width; ++c) {
            std::int32_t rr = r, cc = c;
            std::array<void*, 2> t_args{&rr, &cc};
            Object* tile = rt.Call(map, get_tile, t_args);
            if (!tile) continue;

            auto* tcls = rt.GetObjectClass(tile);
            if (!rt.HasField(tcls, "m_dynamicPositionController") ||
                !rt.HasField(tcls, "m_defaultTransformStatus")) {
                continue;
            }
            Object* ctrl = rt.GetFieldValue(tile, "m_dynamicPositionController");
            Object* default_dict = rt.GetFieldValue(tile, "m_defaultTransformStatus");
            if (!ctrl || !default_dict) continue;

            const Vector3 delta = UnboxOr<Vector3>(rt, rt.Call(tile, "GetDynamicPositionDelta"), Vector3{});
            const bool has_offset = (std::fabs(delta.x) > 1e-4f ||
                                     std::fabs(delta.y) > 1e-4f ||
                                     std::fabs(delta.z) > 1e-4f);

            Object* eh_tf = nullptr;
            Vector3 eh_live_pos{};
            if (has_offset) {
                if (Object* eh = rt.Call(tile, "get_effectHolder")) {
                    eh_tf = eh;
                    eh_live_pos = UnboxOr<Vector3>(rt, rt.Call(eh_tf, get_pos), Vector3{});
                    Vector3 eh_rest{eh_live_pos.x - delta.x, eh_live_pos.y - delta.y, eh_live_pos.z + delta.z};
                    std::array<void*, 1> pa{&eh_rest};
                    rt.Call(eh_tf, set_pos, pa);
                }
            }

            rt.Call(default_dict, "Clear");
            rt.Call(tile, init_status);

            if (has_offset) {
                if (eh_tf) {
                    std::array<void*, 1> pa{&eh_live_pos};
                    rt.Call(eh_tf, set_pos, pa);
                }
                if (Object* g = rt.GetFieldValue(tile, "_graphic")) {
                    if (Object* gtf = rt.Call(g, "get_transform")) {
                        const Vector3 gp = UnboxOr<Vector3>(rt, rt.Call(gtf, get_pos), Vector3{});
                        Vector3 glive{gp.x + delta.x, gp.y + delta.y, gp.z - delta.z};
                        std::array<void*, 1> pa{&glive};
                        rt.Call(gtf, set_pos, pa);
                    }
                }
            }
            ++refreshed;
        }
    }
    return refreshed;
}

}  // namespace ark::engine::custom_map
