#include "map_geometry.h"

#include "custom_map_util.h"

#include <algorithm>
#include <cmath>

namespace ark::engine::custom_map {

void EmitQuad(MeshData& m,
              native::Vector3 p0, native::Vector3 p1, native::Vector3 p2, native::Vector3 p3,
              native::Vector2 uv0, native::Vector2 uv1, native::Vector2 uv2, native::Vector2 uv3,
              native::Color32 c0, native::Color32 c1, native::Color32 c2, native::Color32 c3,
              native::Vector3 desired_normal) {
    const native::Vector3 n = VecNormalize(desired_normal);
    const auto base = static_cast<std::int32_t>(m.positions.size());
    m.positions.push_back(p0);
    m.positions.push_back(p1);
    m.positions.push_back(p2);
    m.positions.push_back(p3);
    m.normals.push_back(n);
    m.normals.push_back(n);
    m.normals.push_back(n);
    m.normals.push_back(n);
    m.uvs.push_back(uv0);
    m.uvs.push_back(uv1);
    m.uvs.push_back(uv2);
    m.uvs.push_back(uv3);
    m.colors.push_back(c0);
    m.colors.push_back(c1);
    m.colors.push_back(c2);
    m.colors.push_back(c3);

    const native::Vector3 face_n = VecCross(VecSub(p1, p0), VecSub(p2, p0));
    if (VecDot(face_n, n) >= 0.0f) {
        m.triangles.push_back(base + 0);
        m.triangles.push_back(base + 1);
        m.triangles.push_back(base + 2);
        m.triangles.push_back(base + 0);
        m.triangles.push_back(base + 2);
        m.triangles.push_back(base + 3);
    } else {
        m.triangles.push_back(base + 0);
        m.triangles.push_back(base + 2);
        m.triangles.push_back(base + 1);
        m.triangles.push_back(base + 0);
        m.triangles.push_back(base + 3);
        m.triangles.push_back(base + 2);
    }
}

namespace {

using native::Color32;
using native::Vector2;
using native::Vector3;

void EmitQuadAutoNormal(MeshData& m,
                        Vector3 p0, Vector3 p1, Vector3 p2, Vector3 p3,
                        Vector2 uv0, Vector2 uv1, Vector2 uv2, Vector2 uv3,
                        Color32 c0, Color32 c1, Color32 c2, Color32 c3,
                        Vector3 upward_hint) {
    Vector3 n = VecCross(VecSub(p1, p0), VecSub(p2, p0));
    if (VecDot(n, upward_hint) < 0.0f) {
        n = {-n.x, -n.y, -n.z};
    }
    EmitQuad(m, p0, p1, p2, p3, uv0, uv1, uv2, uv3, c0, c1, c2, c3, n);
}

void EmitVerticalWall(MeshData& m,
                      float x0, float y0, float x1, float y1,
                      float z_top, float z_bot,
                      Vector3 outward_normal,
                      float uv_scale,
                      float top_shade, float bot_shade) {
    if (z_bot <= z_top + 1e-4f) return;
    float dir_mul = 1.0f;
    if (outward_normal.y < -0.5f) dir_mul = 1.02f;
    else if (outward_normal.y > 0.5f) dir_mul = 0.86f;
    else if (outward_normal.x > 0.5f) dir_mul = 0.94f;
    else if (outward_normal.x < -0.5f) dir_mul = 0.90f;

    const Color32 ct = MakeGray(top_shade * dir_mul);
    const Color32 cb = MakeGray(bot_shade * dir_mul);

    const float u0 = (std::fabs(outward_normal.y) > 0.5f ? x0 : y0) * uv_scale;
    const float u1 = (std::fabs(outward_normal.y) > 0.5f ? x1 : y1) * uv_scale;
    const float v0 = z_top * uv_scale;
    const float v1 = z_bot * uv_scale;

    EmitQuad(m,
             {x0, y0, z_top}, {x1, y1, z_top}, {x1, y1, z_bot}, {x0, y0, z_bot},
             {u0, v0}, {u1, v0}, {u1, v1}, {u0, v1},
             ct, ct, cb, cb,
             outward_normal);
}

void EmitHighlandTopPatches(MeshData& dst,
                            const TileInputCell& in,
                            const CellTopology& cell,
                            const CustomMapConfig& cfg,
                            bool local_space) {
    const float ox = local_space ? in.world_x : 0.0f;
    const float oy = local_space ? in.world_y : 0.0f;
    const float oz = local_space ? cell.top_z : 0.0f;

    const float x0 = in.world_x - 0.5f;
    const float x1 = in.world_x + 0.5f;
    const float y0 = in.world_y - 0.5f;
    const float y1 = in.world_y + 0.5f;

    const float b = cfg.bevel_width;
    const float z_top = cell.top_z;
    const float z_lip = z_top + cfg.bevel_drop;

    const bool conn_n = (cell.same_kind_cardinal & kDirN) != 0;
    const bool conn_e = (cell.same_kind_cardinal & kDirE) != 0;
    const bool conn_s = (cell.same_kind_cardinal & kDirS) != 0;
    const bool conn_w = (cell.same_kind_cardinal & kDirW) != 0;

    const bool conn_ne = (cell.same_kind_diag & kDiagNE) != 0;
    const bool conn_se = (cell.same_kind_diag & kDiagSE) != 0;
    const bool conn_sw = (cell.same_kind_diag & kDiagSW) != 0;
    const bool conn_nw = (cell.same_kind_diag & kDiagNW) != 0;

    const float gx[4] = {x0, x0 + b, x1 - b, x1};
    const float gy[4] = {y0, y0 + b, y1 - b, y1};

    float gz[4][4];
    for (int j = 0; j < 4; ++j) {
        for (int i = 0; i < 4; ++i) {
            gz[j][i] = z_top;
        }
    }
    if (!conn_s) { gz[0][1] = z_lip; gz[0][2] = z_lip; }
    if (!conn_n) { gz[3][1] = z_lip; gz[3][2] = z_lip; }
    if (!conn_w) { gz[1][0] = z_lip; gz[2][0] = z_lip; }
    if (!conn_e) { gz[1][3] = z_lip; gz[2][3] = z_lip; }

    gz[0][0] = (conn_s && conn_w && conn_sw) ? z_top : z_lip;
    gz[0][3] = (conn_s && conn_e && conn_se) ? z_top : z_lip;
    gz[3][3] = (conn_n && conn_e && conn_ne) ? z_top : z_lip;
    gz[3][0] = (conn_n && conn_w && conn_nw) ? z_top : z_lip;

    const float base_shade = cell.is_forbidden ? cfg.forbidden_shade : 1.0f;
    const float lip_shade = base_shade * 0.84f;
    const float uv_s = cfg.top_uv_scale;

    auto vert_color = [&](float z) -> Color32 {
        return (z > z_top + 1e-4f) ? MakeGray(lip_shade) : MakeGray(base_shade);
    };

    for (int j = 0; j < 3; ++j) {
        for (int i = 0; i < 3; ++i) {
            const float wx0 = gx[i],     wy0 = gy[j],     wz0 = gz[j][i];
            const float wx1 = gx[i + 1], wy1 = gy[j],     wz1 = gz[j][i + 1];
            const float wx2 = gx[i + 1], wy2 = gy[j + 1], wz2 = gz[j + 1][i + 1];
            const float wx3 = gx[i],     wy3 = gy[j + 1], wz3 = gz[j + 1][i];

            EmitQuadAutoNormal(dst,
                               {wx0 - ox, wy0 - oy, wz0 - oz},
                               {wx1 - ox, wy1 - oy, wz1 - oz},
                               {wx2 - ox, wy2 - oy, wz2 - oz},
                               {wx3 - ox, wy3 - oy, wz3 - oz},
                               {(wx0 + 0.5f) * uv_s, (wy0 + 0.5f) * uv_s},
                               {(wx1 + 0.5f) * uv_s, (wy1 + 0.5f) * uv_s},
                               {(wx2 + 0.5f) * uv_s, (wy2 + 0.5f) * uv_s},
                               {(wx3 + 0.5f) * uv_s, (wy3 + 0.5f) * uv_s},
                               vert_color(wz0), vert_color(wz1),
                               vert_color(wz2), vert_color(wz3),
                               {0.0f, 0.0f, -1.0f});
        }
    }
}

void BuildHighlandCell(TerrainMeshBundle& out,
                       const TileInputCell& in,
                       const CellTopology& cell,
                       const CustomMapConfig& cfg,
                       bool skip_top) {
    if (!skip_top) {
        if ((cfg.enable_native_tile_highlights && cell.is_deployable) || cfg.per_cell_ground_graphics) {
            DeployableTileSurface surf;
            surf.row = in.row;
            surf.col = in.col;
            surf.is_highland = true;
            surf.is_deployable = cell.is_deployable;
            surf.is_forbidden = cell.is_forbidden;
            surf.is_floor = cell.is_floor;
            surf.world_x = in.world_x;
            surf.world_y = in.world_y;
            surf.top_z = cell.top_z;
            EmitHighlandTopPatches(surf.mesh, in, cell, cfg, true);
            out.deployable_tiles.push_back(std::move(surf));
        } else {
            EmitHighlandTopPatches(out.highland_top_static, in, cell, cfg, false);
        }
    }

    const float x0 = in.world_x - 0.5f;
    const float x1 = in.world_x + 0.5f;
    const float y0 = in.world_y - 0.5f;
    const float y1 = in.world_y + 0.5f;
    const float z_lip = cell.top_z + cfg.bevel_drop;

    const float base_shade = cell.is_forbidden ? cfg.forbidden_shade : 1.0f;
    const float wall_top_shade = base_shade * 0.86f;
    const float wall_bot_shade = base_shade * cfg.cliff_bottom_shade;
    if (cell.exposed_edge_mask & kDirN) {
        EmitVerticalWall(out.highland_cliff, x0, y1, x1, y1, z_lip, cell.neighbor_low_z[0],
                         {0.0f, 1.0f, 0.0f}, cfg.cliff_uv_scale, wall_top_shade, wall_bot_shade);
    }
    if (cell.exposed_edge_mask & kDirE) {
        EmitVerticalWall(out.highland_cliff, x1, y0, x1, y1, z_lip, cell.neighbor_low_z[1],
                         {1.0f, 0.0f, 0.0f}, cfg.cliff_uv_scale, wall_top_shade, wall_bot_shade);
    }
    if (cell.exposed_edge_mask & kDirS) {
        EmitVerticalWall(out.highland_cliff, x0, y0, x1, y0, z_lip, cell.neighbor_low_z[2],
                         {0.0f, -1.0f, 0.0f}, cfg.cliff_uv_scale, wall_top_shade, wall_bot_shade);
    }
    if (cell.exposed_edge_mask & kDirW) {
        EmitVerticalWall(out.highland_cliff, x0, y0, x0, y1, z_lip, cell.neighbor_low_z[3],
                         {-1.0f, 0.0f, 0.0f}, cfg.cliff_uv_scale, wall_top_shade, wall_bot_shade);
    }
}

void BuildLowlandCell(TerrainMeshBundle& out,
                      const TileInputCell& in,
                      const CellTopology& cell,
                      const MapTopology& topo,
                      const CustomMapConfig& cfg,
                      bool skip_top,
                      bool skip_skirt) {
    const float x0 = in.world_x - 0.5f;
    const float x1 = in.world_x + 0.5f;
    const float y0 = in.world_y - 0.5f;
    const float y1 = in.world_y + 0.5f;
    const float z = cell.top_z;
    const float uv_s = cfg.top_uv_scale;

    float shade = 1.0f;
    if (cell.is_forbidden) shade = cfg.forbidden_shade;
    else if (cell.is_floor) shade = cfg.floor_shade;
    const Color32 col = MakeGray(shade);

    if (!skip_top) {
        if ((cfg.enable_native_tile_highlights && cell.is_deployable) || cfg.per_cell_ground_graphics) {
            DeployableTileSurface surf;
            surf.row = in.row;
            surf.col = in.col;
            surf.is_highland = false;
            surf.is_deployable = cell.is_deployable;
            surf.is_forbidden = cell.is_forbidden;
            surf.is_floor = cell.is_floor;
            surf.world_x = in.world_x;
            surf.world_y = in.world_y;
            surf.top_z = z;
            EmitQuad(surf.mesh,
                     {-0.5f, -0.5f, 0.0f}, {0.5f, -0.5f, 0.0f}, {0.5f, 0.5f, 0.0f}, {-0.5f, 0.5f, 0.0f},
                     {(x0 + 0.5f) * uv_s, (y0 + 0.5f) * uv_s}, {(x1 + 0.5f) * uv_s, (y0 + 0.5f) * uv_s},
                     {(x1 + 0.5f) * uv_s, (y1 + 0.5f) * uv_s}, {(x0 + 0.5f) * uv_s, (y1 + 0.5f) * uv_s},
                     col, col, col, col,
                     {0.0f, 0.0f, -1.0f});
            out.deployable_tiles.push_back(std::move(surf));
        } else {
            MeshData& dst = (cell.is_floor || cell.is_forbidden)
                ? out.lowland_floor_static
                : out.lowland_road_static;
            EmitQuad(dst,
                     {x0, y0, z}, {x1, y0, z}, {x1, y1, z}, {x0, y1, z},
                     {(x0 + 0.5f) * uv_s, (y0 + 0.5f) * uv_s}, {(x1 + 0.5f) * uv_s, (y0 + 0.5f) * uv_s},
                     {(x1 + 0.5f) * uv_s, (y1 + 0.5f) * uv_s}, {(x0 + 0.5f) * uv_s, (y1 + 0.5f) * uv_s},
                     col, col, col, col,
                     {0.0f, 0.0f, -1.0f});
        }
    }

    // Step risers where this lowland tile sits higher than an adjacent recessed lowland tile
    // (e.g. tile_trench / UpdateTileHeight elevated tile_stairs).
    if (!skip_skirt && cell.exposed_edge_mask != 0) {
        const float top_sh = shade * 0.84f;
        const float bot_sh = shade * cfg.cliff_bottom_shade;
        if (cell.exposed_edge_mask & kDirN) {
            EmitVerticalWall(out.highland_cliff, x0, y1, x1, y1, z, cell.neighbor_low_z[0],
                             {0.0f, 1.0f, 0.0f}, cfg.cliff_uv_scale, top_sh, bot_sh);
        }
        if (cell.exposed_edge_mask & kDirE) {
            EmitVerticalWall(out.highland_cliff, x1, y0, x1, y1, z, cell.neighbor_low_z[1],
                             {1.0f, 0.0f, 0.0f}, cfg.cliff_uv_scale, top_sh, bot_sh);
        }
        if (cell.exposed_edge_mask & kDirS) {
            EmitVerticalWall(out.highland_cliff, x0, y0, x1, y0, z, cell.neighbor_low_z[2],
                             {0.0f, -1.0f, 0.0f}, cfg.cliff_uv_scale, top_sh, bot_sh);
        }
        if (cell.exposed_edge_mask & kDirW) {
            EmitVerticalWall(out.highland_cliff, x0, y0, x0, y1, z, cell.neighbor_low_z[3],
                             {-1.0f, 0.0f, 0.0f}, cfg.cliff_uv_scale, top_sh, bot_sh);
        }
    }

    // Organic perimeter skirt ONLY where this lowland tile borders Void or out-of-bounds
    // (skipped underneath transparent glass bridge cells).
    if (!skip_skirt) {
        const float top_sh = shade * 0.80f;
        const float bot_sh = shade * cfg.cliff_bottom_shade * 0.85f;
        if (cell.void_edge_mask & kDirN) {
            EmitVerticalWall(out.outer_skirt, x0, y1, x1, y1, z, topo.skirt_bottom_z,
                             {0.0f, 1.0f, 0.0f}, cfg.cliff_uv_scale, top_sh, bot_sh);
        }
        if (cell.void_edge_mask & kDirE) {
            EmitVerticalWall(out.outer_skirt, x1, y0, x1, y1, z, topo.skirt_bottom_z,
                             {1.0f, 0.0f, 0.0f}, cfg.cliff_uv_scale, top_sh, bot_sh);
        }
        if (cell.void_edge_mask & kDirS) {
            EmitVerticalWall(out.outer_skirt, x0, y0, x1, y0, z, topo.skirt_bottom_z,
                             {0.0f, -1.0f, 0.0f}, cfg.cliff_uv_scale, top_sh, bot_sh);
        }
        if (cell.void_edge_mask & kDirW) {
            EmitVerticalWall(out.outer_skirt, x0, y0, x0, y1, z, topo.skirt_bottom_z,
                             {-1.0f, 0.0f, 0.0f}, cfg.cliff_uv_scale, top_sh, bot_sh);
        }
    }

    // Soft Contact AO strips & outer corner shadows where Highland rises above this Lowland cell.
    if (cfg.contact_ao_enabled && cfg.contact_ao_strength > 0.005f) {
        const float ao_z = z - 0.004f;
        const float w = cfg.contact_ao_width;
        const Color32 ao_c = MakeRgba(0.02f, 0.025f, 0.045f, cfg.contact_ao_strength);

        if (cell.ao_edge_mask & kDirN) {
            EmitQuad(out.contact_ao,
                     {x0, y1, ao_z}, {x1, y1, ao_z}, {x1, y1 - w, ao_z}, {x0, y1 - w, ao_z},
                     {0.0f, 0.0f}, {0.0f, 1.0f}, {1.0f, 1.0f}, {1.0f, 0.0f},
                     ao_c, ao_c, ao_c, ao_c, {0.0f, 0.0f, -1.0f});
        }
        if (cell.ao_edge_mask & kDirS) {
            EmitQuad(out.contact_ao,
                     {x0, y0, ao_z}, {x1, y0, ao_z}, {x1, y0 + w, ao_z}, {x0, y0 + w, ao_z},
                     {0.0f, 0.0f}, {0.0f, 1.0f}, {1.0f, 1.0f}, {1.0f, 0.0f},
                     ao_c, ao_c, ao_c, ao_c, {0.0f, 0.0f, -1.0f});
        }
        if (cell.ao_edge_mask & kDirE) {
            EmitQuad(out.contact_ao,
                     {x1, y0, ao_z}, {x1, y1, ao_z}, {x1 - w, y1, ao_z}, {x1 - w, y0, ao_z},
                     {0.0f, 0.0f}, {0.0f, 1.0f}, {1.0f, 1.0f}, {1.0f, 0.0f},
                     ao_c, ao_c, ao_c, ao_c, {0.0f, 0.0f, -1.0f});
        }
        if (cell.ao_edge_mask & kDirW) {
            EmitQuad(out.contact_ao,
                     {x0, y0, ao_z}, {x0, y1, ao_z}, {x0 + w, y1, ao_z}, {x0 + w, y0, ao_z},
                     {0.0f, 0.0f}, {0.0f, 1.0f}, {1.0f, 1.0f}, {1.0f, 0.0f},
                     ao_c, ao_c, ao_c, ao_c, {0.0f, 0.0f, -1.0f});
        }

        const Color32 corner_c = MakeRgba(0.02f, 0.025f, 0.045f, cfg.contact_ao_strength * 0.72f);
        const Color32 zero_c = MakeRgba(0.02f, 0.025f, 0.045f, 0.0f);
        const float cw = w * 0.85f;
        if (cell.ao_corner_mask & kDiagNE) {
            EmitQuad(out.contact_ao,
                     {x1, y1, ao_z}, {x1 - cw, y1, ao_z}, {x1 - cw, y1 - cw, ao_z}, {x1, y1 - cw, ao_z},
                     {0.0f, 0.0f}, {1.0f, 0.0f}, {1.0f, 1.0f}, {0.0f, 1.0f},
                     corner_c, zero_c, zero_c, zero_c, {0.0f, 0.0f, -1.0f});
        }
        if (cell.ao_corner_mask & kDiagSE) {
            EmitQuad(out.contact_ao,
                     {x1, y0, ao_z}, {x1 - cw, y0, ao_z}, {x1 - cw, y0 + cw, ao_z}, {x1, y0 + cw, ao_z},
                     {0.0f, 0.0f}, {1.0f, 0.0f}, {1.0f, 1.0f}, {0.0f, 1.0f},
                     corner_c, zero_c, zero_c, zero_c, {0.0f, 0.0f, -1.0f});
        }
        if (cell.ao_corner_mask & kDiagSW) {
            EmitQuad(out.contact_ao,
                     {x0, y0, ao_z}, {x0 + cw, y0, ao_z}, {x0 + cw, y0 + cw, ao_z}, {x0, y0 + cw, ao_z},
                     {0.0f, 0.0f}, {1.0f, 0.0f}, {1.0f, 1.0f}, {0.0f, 1.0f},
                     corner_c, zero_c, zero_c, zero_c, {0.0f, 0.0f, -1.0f});
        }
        if (cell.ao_corner_mask & kDiagNW) {
            EmitQuad(out.contact_ao,
                     {x0, y1, ao_z}, {x0 + cw, y1, ao_z}, {x0 + cw, y1 - cw, ao_z}, {x0, y1 - cw, ao_z},
                     {0.0f, 0.0f}, {1.0f, 0.0f}, {1.0f, 1.0f}, {0.0f, 1.0f},
                     corner_c, zero_c, zero_c, zero_c, {0.0f, 0.0f, -1.0f});
        }
    }
}

void BuildPitCell(TerrainMeshBundle& out,
                  const TileInputCell& in,
                  const CellTopology& cell,
                  const CustomMapConfig& cfg) {
    const float x0 = in.world_x - 0.5f;
    const float x1 = in.world_x + 0.5f;
    const float y0 = in.world_y - 0.5f;
    const float y1 = in.world_y + 0.5f;
    const float z_top = cell.top_z;
    const float z_bot = z_top + cfg.pit_depth;
    const float rim = 0.08f;

    const Color32 rim_c = MakeGray(0.82f);
    EmitQuad(out.pit_walls, {x0, y1 - rim, z_top}, {x1, y1 - rim, z_top}, {x1, y1, z_top}, {x0, y1, z_top},
             {0, 0}, {1, 0}, {1, 0.12f}, {0, 0.12f}, rim_c, rim_c, rim_c, rim_c, {0, 0, -1});
    EmitQuad(out.pit_walls, {x0, y0, z_top}, {x1, y0, z_top}, {x1, y0 + rim, z_top}, {x0, y0 + rim, z_top},
             {0, 0}, {1, 0}, {1, 0.12f}, {0, 0.12f}, rim_c, rim_c, rim_c, rim_c, {0, 0, -1});
    EmitQuad(out.pit_walls, {x0, y0 + rim, z_top}, {x0 + rim, y0 + rim, z_top},
             {x0 + rim, y1 - rim, z_top}, {x0, y1 - rim, z_top},
             {0, 0}, {0.12f, 0}, {0.12f, 1}, {0, 1}, rim_c, rim_c, rim_c, rim_c, {0, 0, -1});
    EmitQuad(out.pit_walls, {x1 - rim, y0 + rim, z_top}, {x1, y0 + rim, z_top},
             {x1, y1 - rim, z_top}, {x1 - rim, y1 - rim, z_top},
             {0, 0}, {0.12f, 0}, {0.12f, 1}, {0, 1}, rim_c, rim_c, rim_c, rim_c, {0, 0, -1});

    const float ix0 = x0 + rim, ix1 = x1 - rim, iy0 = y0 + rim, iy1 = y1 - rim;
    EmitVerticalWall(out.pit_walls, ix0, iy1, ix1, iy1, z_top, z_bot,
                     {0.0f, -1.0f, 0.0f}, cfg.cliff_uv_scale, 0.78f, 0.28f);
    EmitVerticalWall(out.pit_walls, ix0, iy0, ix1, iy0, z_top, z_bot,
                     {0.0f, 1.0f, 0.0f}, cfg.cliff_uv_scale, 0.78f, 0.28f);
    EmitVerticalWall(out.pit_walls, ix0, iy0, ix0, iy1, z_top, z_bot,
                     {1.0f, 0.0f, 0.0f}, cfg.cliff_uv_scale, 0.78f, 0.28f);
    EmitVerticalWall(out.pit_walls, ix1, iy0, ix1, iy1, z_top, z_bot,
                     {-1.0f, 0.0f, 0.0f}, cfg.cliff_uv_scale, 0.78f, 0.28f);

    const Color32 abyss = MakeGray(0.22f);
    EmitQuad(out.pit_walls, {ix0, iy0, z_bot}, {ix1, iy0, z_bot}, {ix1, iy1, z_bot}, {ix0, iy1, z_bot},
             {0, 0}, {1, 0}, {1, 1}, {0, 1}, abyss, abyss, abyss, abyss, {0, 0, -1});
}

void EmitGridHairline(MeshData& m, const TileInputCell& in, const CellTopology& cell, float alpha) {
    const float half = (cell.kind == CellKind::Highland) ? 0.475f : 0.490f;
    const float x0 = in.world_x - half;
    const float x1 = in.world_x + half;
    const float y0 = in.world_y - half;
    const float y1 = in.world_y + half;
    const float z = cell.top_z - 0.005f;
    const Color32 c = (cell.kind == CellKind::Highland)
        ? MakeRgba(0.18f, 0.20f, 0.24f, alpha)
        : MakeRgba(0.15f, 0.17f, 0.21f, alpha * 0.85f);

    EmitQuad(m,
             {x0, y0, z}, {x1, y0, z}, {x1, y1, z}, {x0, y1, z},
             {0.0f, 0.0f}, {1.0f, 0.0f}, {1.0f, 1.0f}, {0.0f, 1.0f},
             c, c, c, c,
             {0.0f, 0.0f, -1.0f});
}

}  // namespace

TerrainMeshBundle BuildTerrainMeshes(const MapGridSnapshot& grid,
                                     const MapTopology& topo,
                                     const CustomMapConfig& cfg,
                                     const std::vector<bool>* skip_top_surface,
                                     const std::vector<bool>* skip_outer_skirt,
                                     const std::vector<bool>* skip_whole_cell) {
    TerrainMeshBundle bundle;
    const std::size_t n = static_cast<std::size_t>(topo.width * topo.height);
    if (n == 0 || topo.cells.size() < n || grid.cells.size() < n) return bundle;

    for (std::size_t i = 0; i < n; ++i) {
        if (skip_whole_cell && i < skip_whole_cell->size() && (*skip_whole_cell)[i]) {
            continue;
        }
        const auto& in = grid.cells[i];
        const auto& cell = topo.cells[i];
        const bool skip_top = (skip_top_surface && i < skip_top_surface->size()) ? (*skip_top_surface)[i] : false;
        const bool skip_skirt = (skip_outer_skirt && i < skip_outer_skirt->size()) ? (*skip_outer_skirt)[i] : false;
        switch (cell.kind) {
        case CellKind::Void:
            break;
        case CellKind::Highland:
            BuildHighlandCell(bundle, in, cell, cfg, skip_top);
            break;
        case CellKind::Lowland:
            BuildLowlandCell(bundle, in, cell, topo, cfg, skip_top, skip_skirt);
            break;
        case CellKind::Pit:
            BuildPitCell(bundle, in, cell, cfg);
            break;
        }
        if (cfg.grid_lines_enabled && cfg.grid_line_alpha > 0.005f && cell.is_deployable &&
            (cell.kind == CellKind::Highland || cell.kind == CellKind::Lowland)) {
            EmitGridHairline(bundle.grid_lines, in, cell, cfg.grid_line_alpha);
        }
    }
    return bundle;
}

std::vector<Color32> GenerateContactAoEdgeTexture(int size) {
    const int s = (std::max)(8, size);
    std::vector<Color32> px(static_cast<std::size_t>(s * s));
    for (int y = 0; y < s; ++y) {
        for (int x = 0; x < s; ++x) {
            const float u = static_cast<float>(x) / static_cast<float>(s - 1);
            const float t = (std::max)(0.0f, 1.0f - u);
            const float alpha = t * t * (0.65f + 0.35f * t);
            px[static_cast<std::size_t>(y * s + x)] = Color32{255, 255, 255, ToByte(alpha)};
        }
    }
    return px;
}

std::vector<Color32> GenerateGridFrameTexture(int size) {
    const int s = (std::max)(16, size);
    std::vector<Color32> px(static_cast<std::size_t>(s * s), Color32{255, 255, 255, 0});
    const float border = 2.0f;
    for (int y = 0; y < s; ++y) {
        for (int x = 0; x < s; ++x) {
            const float dx = static_cast<float>((std::min)(x, s - 1 - x));
            const float dy = static_cast<float>((std::min)(y, s - 1 - y));
            const float d = (std::min)(dx, dy);
            if (d <= border) {
                const float a = (d <= 1.0f) ? 1.0f : (1.0f - (d - 1.0f) / (border - 1.0f));
                px[static_cast<std::size_t>(y * s + x)] = Color32{255, 255, 255, ToByte(a)};
            }
        }
    }
    return px;
}

namespace {

float Hash2D(int x, int y, std::uint32_t seed) noexcept {
    std::uint32_t h = static_cast<std::uint32_t>(x) * 374761393u +
                      static_cast<std::uint32_t>(y) * 668265263u + seed * 1442695041u;
    h = (h ^ (h >> 13)) * 1274126177u;
    h ^= (h >> 16);
    return static_cast<float>(h & 0xFFFFu) / 65535.0f;
}

float TileableNoise(float u, float v, int period, std::uint32_t seed) noexcept {
    const float fx = u * static_cast<float>(period);
    const float fy = v * static_cast<float>(period);
    const int x0 = static_cast<int>(std::floor(fx));
    const int y0 = static_cast<int>(std::floor(fy));
    const float tx = fx - static_cast<float>(x0);
    const float ty = fy - static_cast<float>(y0);
    const float sx = tx * tx * (3.0f - 2.0f * tx);
    const float sy = ty * ty * (3.0f - 2.0f * ty);

    auto wrap = [&](int a) -> int {
        const int m = a % period;
        return m < 0 ? m + period : m;
    };
    const int wx0 = wrap(x0), wx1 = wrap(x0 + 1);
    const int wy0 = wrap(y0), wy1 = wrap(y0 + 1);

    const float n00 = Hash2D(wx0, wy0, seed);
    const float n10 = Hash2D(wx1, wy0, seed);
    const float n01 = Hash2D(wx0, wy1, seed);
    const float n11 = Hash2D(wx1, wy1, seed);
    const float nx0 = n00 + (n10 - n00) * sx;
    const float nx1 = n01 + (n11 - n01) * sx;
    return nx0 + (nx1 - nx0) * sy;
}

float FbmTileable(float u, float v, int base_period, std::uint32_t seed) noexcept {
    float val = 0.0f;
    float amp = 0.55f;
    int p = base_period;
    for (int oct = 0; oct < 4; ++oct) {
        val += amp * TileableNoise(u, v, p, seed + static_cast<std::uint32_t>(oct) * 31u);
        p *= 2;
        amp *= 0.45f;
    }
    return val;
}

std::array<float, 3> ScaleRgb(std::array<float, 3> rgb, float mul, float desat = 0.0f) noexcept {
    const float lum = 0.299f * rgb[0] + 0.587f * rgb[1] + 0.114f * rgb[2];
    std::array<float, 3> out;
    for (int i = 0; i < 3; ++i) {
        const float c = rgb[i] + (lum - rgb[i]) * desat;
        out[i] = Clamp01(c * mul);
    }
    return out;
}

}  // namespace

ScenePalette ExtractScenePalette(std::span<const Color32> sampled_pixels) {
    ScenePalette pal;
    struct Sample {
        float lum;
        float r, g, b;
    };
    std::vector<Sample> architectural;
    std::vector<Sample> accents;
    architectural.reserve(sampled_pixels.size());

    for (const auto& px : sampled_pixels) {
        const float r = static_cast<float>(px.r) / 255.0f;
        const float g = static_cast<float>(px.g) / 255.0f;
        const float b = static_cast<float>(px.b) / 255.0f;
        const float mx = (std::max)({r, g, b});
        const float mn = (std::min)({r, g, b});
        const float lum = 0.299f * r + 0.587f * g + 0.114f * b;
        const float sat = (mx > 1e-4f) ? ((mx - mn) / mx) : 0.0f;

        if (lum < 0.08f || lum > 0.96f) continue;
        if (sat <= 0.22f) architectural.push_back({lum, r, g, b});
        else if (lum >= 0.20f && lum <= 0.85f) accents.push_back({lum, r, g, b});
    }

    if (architectural.size() < 24) {
        for (const auto& px : sampled_pixels) {
            const float r = static_cast<float>(px.r) / 255.0f;
            const float g = static_cast<float>(px.g) / 255.0f;
            const float b = static_cast<float>(px.b) / 255.0f;
            const float mx = (std::max)({r, g, b});
            const float mn = (std::min)({r, g, b});
            const float lum = 0.299f * r + 0.587f * g + 0.114f * b;
            const float sat = (mx > 1e-4f) ? ((mx - mn) / mx) : 0.0f;
            if (lum >= 0.08f && lum <= 0.95f && sat > 0.22f && sat <= 0.48f) {
                architectural.push_back({lum, r, g, b});
            }
        }
    }
    if (architectural.size() < 16) {
        for (const auto& px : sampled_pixels) {
            const float r = static_cast<float>(px.r) / 255.0f;
            const float g = static_cast<float>(px.g) / 255.0f;
            const float b = static_cast<float>(px.b) / 255.0f;
            const float lum = 0.299f * r + 0.587f * g + 0.114f * b;
            if (lum >= 0.06f && lum <= 0.95f) architectural.push_back({lum, r, g, b});
        }
    }
    if (architectural.empty()) return pal;

    std::sort(architectural.begin(), architectural.end(),
              [](const Sample& a, const Sample& b) { return a.lum < b.lum; });

    auto band_avg = [&](float lo_q, float hi_q) -> std::array<float, 3> {
        const std::size_t n = architectural.size();
        const std::size_t i0 = static_cast<std::size_t>(lo_q * static_cast<float>(n - 1));
        const std::size_t i1 = (std::max)(i0 + 1, static_cast<std::size_t>(hi_q * static_cast<float>(n)));
        double sr = 0.0, sg = 0.0, sb = 0.0;
        std::size_t cnt = 0;
        for (std::size_t i = i0; i < i1 && i < n; ++i) {
            sr += architectural[i].r;
            sg += architectural[i].g;
            sb += architectural[i].b;
            ++cnt;
        }
        if (cnt == 0) return {0.6f, 0.6f, 0.6f};
        return {
            static_cast<float>(sr / static_cast<double>(cnt)),
            static_cast<float>(sg / static_cast<double>(cnt)),
            static_cast<float>(sb / static_cast<double>(cnt)),
        };
    };

    const auto light_stone = band_avg(0.72f, 0.94f);
    const auto mid_stone = band_avg(0.50f, 0.74f);
    const auto dark_stone = band_avg(0.20f, 0.44f);

    pal.highland_top = ScaleRgb(light_stone, 1.08f, 0.12f);
    pal.lowland_road = ScaleRgb(mid_stone, 1.08f, 0.10f);
    pal.highland_forbidden = ScaleRgb(mid_stone, 0.84f, 0.18f);
    pal.lowland_floor = ScaleRgb(dark_stone, 0.96f, 0.16f);
    pal.highland_cliff = ScaleRgb(dark_stone, 0.88f, 0.14f);
    pal.outer_skirt = ScaleRgb(dark_stone, 0.68f, 0.16f);

    if (!accents.empty()) {
        std::sort(accents.begin(), accents.end(),
                  [](const Sample& a, const Sample& b) { return a.lum < b.lum; });
        const auto& mid = accents[accents.size() / 2];
        pal.accent = {mid.r, mid.g, mid.b};
    } else {
        pal.accent = ScaleRgb(light_stone, 0.92f, 0.0f);
    }
    return pal;
}

std::vector<Color32> GenerateHighlandStoneTexture(int size,
                                                  std::array<float, 3> base_rgb,
                                                  std::array<float, 3> accent_rgb,
                                                  bool deployable_pad) {
    const int s = (std::max)(32, size);
    std::vector<Color32> px(static_cast<std::size_t>(s * s));

    for (int y = 0; y < s; ++y) {
        const float v = static_cast<float>(y) / static_cast<float>(s);
        for (int x = 0; x < s; ++x) {
            const float u = static_cast<float>(x) / static_cast<float>(s);
            const float broad = FbmTileable(u, v, 4, 101u);
            const float fine = TileableNoise(u, v, 32, 307u);
            float shade = 0.93f + (broad - 0.5f) * 0.11f + (fine - 0.5f) * 0.045f;

            const float gu = std::fmod(u * 2.0f, 1.0f);
            const float gv = std::fmod(v * 2.0f, 1.0f);
            const float edge_d = (std::min)({gu, 1.0f - gu, gv, 1.0f - gv});

            float accent_blend = 0.0f;
            if (edge_d < 0.018f) {
                shade *= 0.80f;
            } else if (edge_d < 0.042f) {
                shade *= 1.035f;
                if (deployable_pad) accent_blend = 0.14f;
            } else if (deployable_pad && edge_d > 0.075f && edge_d < 0.095f) {
                shade *= 0.94f;
                accent_blend = 0.22f;
            }

            std::array<float, 3> c;
            for (int k = 0; k < 3; ++k) {
                const float mixed = base_rgb[k] * (1.0f - accent_blend) + accent_rgb[k] * accent_blend;
                c[k] = Clamp01(mixed * shade);
            }
            px[static_cast<std::size_t>(y * s + x)] = Color32{ToByte(c[0]), ToByte(c[1]), ToByte(c[2]), 255};
        }
    }
    return px;
}

std::vector<Color32> GenerateLowlandPavementTexture(int size,
                                                    std::array<float, 3> base_rgb,
                                                    bool is_road) {
    const int s = (std::max)(32, size);
    std::vector<Color32> px(static_cast<std::size_t>(s * s));

    for (int y = 0; y < s; ++y) {
        const float v = static_cast<float>(y) / static_cast<float>(s);
        for (int x = 0; x < s; ++x) {
            const float u = static_cast<float>(x) / static_cast<float>(s);
            const float broad = FbmTileable(u, v, 4, 521u);
            const float grain = TileableNoise(u, v, 48, 811u);
            float shade = 0.92f + (broad - 0.5f) * 0.13f + (grain - 0.5f) * 0.055f;

            const float gu = std::fmod(u * 2.0f, 1.0f);
            const float gv = std::fmod(v * 2.0f, 1.0f);
            const float edge_d = (std::min)({gu, 1.0f - gu, gv, 1.0f - gv});
            if (edge_d < 0.015f) {
                shade *= 0.78f;
            } else if (is_road) {
                const float mid_d = (std::min)(std::fabs(gu - 0.5f), std::fabs(gv - 0.5f));
                if (mid_d < 0.008f) shade *= 0.91f;
            } else {
                const float diag = std::fmod((u + v) * 8.0f, 1.0f);
                if (diag < 0.10f) shade *= 0.93f;
            }

            px[static_cast<std::size_t>(y * s + x)] = Color32{
                ToByte(base_rgb[0] * shade),
                ToByte(base_rgb[1] * shade),
                ToByte(base_rgb[2] * shade),
                255,
            };
        }
    }
    return px;
}

std::vector<Color32> GenerateCliffMasonryTexture(int size,
                                                 std::array<float, 3> base_rgb,
                                                 std::array<float, 3> accent_rgb) {
    const int s = (std::max)(32, size);
    std::vector<Color32> px(static_cast<std::size_t>(s * s));

    for (int y = 0; y < s; ++y) {
        const float v = static_cast<float>(y) / static_cast<float>(s);
        for (int x = 0; x < s; ++x) {
            const float u = static_cast<float>(x) / static_cast<float>(s);
            const float broad = FbmTileable(u, v, 4, 919u);
            const float grain = TileableNoise(u, v, 32, 1201u);
            float shade = 0.90f + (broad - 0.5f) * 0.14f + (grain - 0.5f) * 0.05f;

            const float row_f = v * 4.0f;
            const int row_i = static_cast<int>(std::floor(row_f));
            const float rv = row_f - static_cast<float>(row_i);
            const float ru = std::fmod(u * 2.0f + ((row_i & 1) ? 0.5f : 0.0f), 1.0f);

            float accent_blend = 0.0f;
            if (rv < 0.055f || rv > 0.965f || ru < 0.025f || ru > 0.975f) {
                shade *= 0.72f;
            } else if (rv < 0.14f) {
                shade *= 1.06f;
                accent_blend = 0.16f;
            }

            std::array<float, 3> c;
            for (int k = 0; k < 3; ++k) {
                const float mixed = base_rgb[k] * (1.0f - accent_blend) + accent_rgb[k] * accent_blend;
                c[k] = Clamp01(mixed * shade);
            }
            px[static_cast<std::size_t>(y * s + x)] = Color32{ToByte(c[0]), ToByte(c[1]), ToByte(c[2]), 255};
        }
    }
    return px;
}

}  // namespace ark::engine::custom_map
