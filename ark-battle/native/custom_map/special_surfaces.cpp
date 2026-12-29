#include "special_surfaces.h"

#include "custom_map_util.h"
#include "map_geometry.h"
#include "unity_graphics.h"
#include "water_renderer.h"
#include "../il2cpp_helpers.h"
#include "../native_bindings.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <string>
#include <vector>

namespace ark::engine::custom_map {
namespace {

using il2cpp::Object;
using il2cpp::Runtime;
using native::Color;
using native::Color32;
using native::MethodId;
using native::Vector2;
using native::Vector3;

void EmitVerticalWall(MeshData& m,
                      float x0, float y0, float x1, float y1,
                      float z_top, float z_bot,
                      Vector3 outward_normal,
                      float uv_scale, float top_shade, float bot_shade) {
    if (z_bot <= z_top + 1e-4f) return;
    const Color32 ct = MakeRgba(top_shade, top_shade, top_shade, 1.0f);
    const Color32 cb = MakeRgba(bot_shade, bot_shade, bot_shade, 1.0f);
    const float u0 = (std::fabs(outward_normal.y) > 0.5f ? x0 : y0) * uv_scale;
    const float u1 = (std::fabs(outward_normal.y) > 0.5f ? x1 : y1) * uv_scale;
    EmitQuad(m,
             {x0, y0, z_top}, {x1, y1, z_top}, {x1, y1, z_bot}, {x0, y0, z_bot},
             {u0, z_top * uv_scale}, {u1, z_top * uv_scale}, {u1, z_bot * uv_scale}, {u0, z_bot * uv_scale},
             ct, ct, cb, cb, outward_normal);
}

template <typename UvFn>
void EmitSubdividedWaterGrid(MeshData& m,
                             float x0, float y0, float x1, float y1,
                             float ax, float ay,
                             int sub_per_tile,
                             const UvFn& uv_fn,
                             Color32 col) {
    const float span_x = (std::max)(0.1f, x1 - x0);
    const float span_y = (std::max)(0.1f, y1 - y0);
    const int nx = (std::max)(2, (std::min)(96, static_cast<int>(std::lround(span_x * static_cast<float>(sub_per_tile)))));
    const int ny = (std::max)(2, (std::min)(96, static_cast<int>(std::lround(span_y * static_cast<float>(sub_per_tile)))));

    const auto base = static_cast<std::int32_t>(m.positions.size());
    const Vector3 up_n{0.0f, 0.0f, -1.0f};
    const std::size_t vcount = static_cast<std::size_t>((nx + 1) * (ny + 1));
    m.positions.reserve(m.positions.size() + vcount);
    m.normals.reserve(m.normals.size() + vcount);
    m.uvs.reserve(m.uvs.size() + vcount);
    m.colors.reserve(m.colors.size() + vcount);

    for (int iy = 0; iy <= ny; ++iy) {
        const float ty = static_cast<float>(iy) / static_cast<float>(ny);
        const float wy = y0 + ty * (y1 - y0);
        for (int ix = 0; ix <= nx; ++ix) {
            const float tx = static_cast<float>(ix) / static_cast<float>(nx);
            const float wx = x0 + tx * (x1 - x0);
            m.positions.push_back({wx - ax, wy - ay, 0.0f});
            m.normals.push_back(up_n);
            m.uvs.push_back(uv_fn(wx, wy, tx, ty));
            m.colors.push_back(col);
        }
    }

    const int row_stride = nx + 1;
    m.triangles.reserve(m.triangles.size() + static_cast<std::size_t>(nx * ny * 6));
    for (int iy = 0; iy < ny; ++iy) {
        for (int ix = 0; ix < nx; ++ix) {
            const std::int32_t i0 = base + iy * row_stride + ix;
            const std::int32_t i1 = i0 + 1;
            const std::int32_t i2 = i0 + row_stride + 1;
            const std::int32_t i3 = i0 + row_stride;
            m.triangles.push_back(i0);
            m.triangles.push_back(i2);
            m.triangles.push_back(i1);
            m.triangles.push_back(i0);
            m.triangles.push_back(i3);
            m.triangles.push_back(i2);
        }
    }
}

std::vector<Color32> MakeSolidRippleTexture(int size, std::array<float, 3> base_rgb,
                                            float alpha, float band_strength) {
    const int s = (std::max)(16, size);
    std::vector<Color32> px(static_cast<std::size_t>(s * s));
    for (int y = 0; y < s; ++y) {
        for (int x = 0; x < s; ++x) {
            const float u = static_cast<float>(x) / static_cast<float>(s);
            const float v = static_cast<float>(y) / static_cast<float>(s);
            const float wave = 0.5f + 0.5f * std::sin((u * 3.0f + v * 2.0f) * 6.2831853f) *
                               std::cos((v * 4.0f - u * 1.0f) * 6.2831853f);
            const float mul = (1.0f - band_strength * 0.5f) + band_strength * wave;
            px[static_cast<std::size_t>(y * s + x)] =
                MakeRgba(base_rgb[0] * mul, base_rgb[1] * mul, base_rgb[2] * mul, alpha);
        }
    }
    return px;
}

std::vector<Color32> MakePortalRingTexture(int size, std::array<float, 3> rgb) {
    const int s = (std::max)(32, size);
    std::vector<Color32> px(static_cast<std::size_t>(s * s), Color32{0, 0, 0, 0});
    for (int y = 0; y < s; ++y) {
        for (int x = 0; x < s; ++x) {
            const float nx = (static_cast<float>(x) + 0.5f) / static_cast<float>(s) * 2.0f - 1.0f;
            const float ny = (static_cast<float>(y) + 0.5f) / static_cast<float>(s) * 2.0f - 1.0f;
            const float r = std::sqrt(nx * nx + ny * ny);
            const float ring = std::exp(-std::pow((r - 0.72f) / 0.11f, 2.0f));
            const float inner = std::exp(-std::pow((r - 0.40f) / 0.08f, 2.0f)) * 0.55f;
            const float glow = (r < 0.82f) ? (0.14f * (1.0f - r / 0.82f)) : 0.0f;
            const float a = (std::min)(1.0f, ring + inner + glow);
            if (a > 0.02f) {
                const float hot = (std::min)(1.3f, 0.85f + 0.45f * ring);
                px[static_cast<std::size_t>(y * s + x)] =
                    MakeRgba(rgb[0] * hot, rgb[1] * hot, rgb[2] * hot, a);
            }
        }
    }
    return px;
}

void EmitIceCornerCurb(MeshData& m, float wx, float wy, float z, SpecialSurfaceKind kind) {
    float ax = 0.0f, ay = 0.0f, bx = 0.0f, by = 0.0f, cx = 0.0f, cy = 0.0f;
    const float h = 0.48f;
    switch (kind) {
    case SpecialSurfaceKind::IceCornerLB: ax = wx - h; ay = wy - h; bx = wx + h; by = wy - h; cx = wx - h; cy = wy + h; break;
    case SpecialSurfaceKind::IceCornerLT: ax = wx - h; ay = wy + h; bx = wx - h; by = wy - h; cx = wx + h; cy = wy + h; break;
    case SpecialSurfaceKind::IceCornerRB: ax = wx + h; ay = wy - h; bx = wx + h; by = wy + h; cx = wx - h; cy = wy - h; break;
    case SpecialSurfaceKind::IceCornerRT: ax = wx + h; ay = wy + h; bx = wx - h; by = wy + h; cx = wx + h; cy = wy - h; break;
    default: return;
    }
    const float z_top = z - 0.16f;
    const Color32 top_c = MakeRgba(0.82f, 0.94f, 1.0f, 1.0f);
    const Color32 wall_c = MakeRgba(0.62f, 0.80f, 0.94f, 1.0f);
    const Vector3 diag_n{-(cy - by), (cx - bx), 0.0f};
    EmitQuad(m,
             {bx, by, z_top}, {cx, cy, z_top}, {cx, cy, z}, {bx, by, z},
             {0, 0}, {1, 0}, {1, 1}, {0, 1},
             top_c, top_c, wall_c, wall_c, diag_n);
    EmitQuad(m,
             {ax, ay, z_top}, {bx, by, z_top}, {cx, cy, z_top}, {ax, ay, z_top},
             {0, 0}, {1, 0}, {0, 1}, {0, 0},
             top_c, top_c, top_c, top_c, {0.0f, 0.0f, -1.0f});
}

}  // namespace

SpecialSurfaceStats SpawnSpecialSurfaces(Runtime& rt,
                                         Object* map,
                                         Object* root_tf,
                                         const MapGridSnapshot& grid,
                                         const MapTopology& topo,
                                         const CustomMapConfig& cfg,
                                         const HarvestedScene& scene,
                                         MapAssetLibrary& assets,
                                         std::int32_t& io_verts,
                                         std::int32_t& io_tris,
                                         const std::vector<Object*>* extra_underwater_mrs,
                                         const std::vector<bool>* skip_styled_cells,
                                         std::vector<il2cpp::ScopedRoot>* out_dynamic_water_effects,
                                         std::vector<il2cpp::ScopedUnityObject>* out_dynamic_water_profiles,
                                         std::vector<il2cpp::ScopedUnityObject>* out_dynamic_anim_clips,
                                         bool* out_spine_shader_replaced) {
    SpecialSurfaceStats stats;
    if (!root_tf || topo.width <= 0 || topo.height <= 0) return stats;

    const std::size_t n = static_cast<std::size_t>(topo.width * topo.height);
    const auto* get_tile = rt.FindBoundMethod(MethodId::MapGetTile);
    const auto* set_pos = rt.FindBoundMethod(MethodId::TransformSetPosition);

    // -------------------------------------------------------------------------
    // 1. Primary Explicit Water Tiles (tile_deepwater / tile_shallowwater / tile_water)
    // -------------------------------------------------------------------------
    bool has_primary_region_water_layer = false;
    if (cfg.enable_water_system) {
        for (const auto& wl : cfg.water_layers) {
            if (!wl.is_planar_mirror && !wl.invisible_surface &&
                (wl.mode == "region_bounds" || wl.region_xy.has_value())) {
                has_primary_region_water_layer = true;
                break;
            }
        }
    }

    if (cfg.enable_water_system && topo.stats.water_cells > 0 && !has_primary_region_water_layer) {
        Object* water_root = CreateGameObject(rt, "__WaterSystem", root_tf);
        Object* water_tf = rt.Call(water_root, rt.FindBoundMethod(MethodId::GameObjectGetTransform));

        const float water_z = topo.base_lowland_z + cfg.water_surface_z;
        const float deep_basin_z = topo.base_lowland_z + cfg.water_basin_depth;
        const float shallow_basin_z = topo.base_lowland_z + (std::min)(cfg.water_basin_depth, cfg.water_surface_z + 0.18f);

        Object* water_mat = nullptr;
        const bool has_explicit_water_src = cfg.water_surface.HasExplicitSource();
        const bool is_native_bundle_water = !cfg.water_surface.bundle_path.empty() && !cfg.water_surface.asset_name.empty();
        if (has_explicit_water_src) {
            SurfaceSpec eff_spec = cfg.water_surface;
            if (is_native_bundle_water && eff_spec.render_queue < 0) {
                eff_spec.render_queue = 2960;
            }
            water_mat = assets.GetOrBuildMaterial(rt, "water_surf", scene.host_primary_mat,
                                                  eff_spec, nullptr, cfg.albedo_gain);
            if (is_native_bundle_water && water_mat) {
                ++stats.native_water_materials_loaded;
                EnsureMainCameraDepthMode(rt);
            }
        }
        if (!water_mat) {
            water_mat = BuildStandaloneWaterMaterial(rt, assets, cfg.water_surface, false, "primary");
        }
        const bool use_normalized_sky_uv = MaterialUsesSkyStrengthMap(rt, water_mat);

        float min_x = 1e9f, max_x = -1e9f, min_y = 1e9f, max_y = -1e9f;
        for (std::size_t i = 0; i < n && i < topo.cells.size(); ++i) {
            if (topo.cells[i].kind == CellKind::Void) continue;
            const auto& in = grid.cells[i];
            min_x = (std::min)(min_x, in.world_x - 0.5f);
            max_x = (std::max)(max_x, in.world_x + 0.5f);
            min_y = (std::min)(min_y, in.world_y - 0.5f);
            max_y = (std::max)(max_y, in.world_y + 0.5f);
        }
        if (min_x > max_x) { min_x = -6.0f; max_x = 6.0f; min_y = -4.0f; max_y = 4.0f; }

        const float span_x = (std::max)(1.0f, max_x - min_x);
        const float span_y = (std::max)(1.0f, max_y - min_y);
        const float anchor_x = 0.5f * (min_x + max_x);
        const float anchor_y = 0.5f * (min_y + max_y);

        auto make_water_uv = [&](float wx, float wy) -> Vector2 {
            if (use_normalized_sky_uv) {
                const float ty = (std::max)(0.0f, (std::min)(1.0f, (wy - min_y) / span_y));
                const float tx = (std::max)(0.0f, (std::min)(1.0f, (wx - min_x) / span_x));
                return {0.92f - ty * 0.74f, tx};
            }
            constexpr float kRippleUv = 0.25f;
            return {(wx + 0.5f) * kRippleUv, (wy + 0.5f) * kRippleUv};
        };

        MeshData basin_md;
        MeshData surface_md;
        std::vector<DeployableTileSurface> deployable_beds;

        static constexpr int kDr[4] = {+1, 0, -1, 0};
        static constexpr int kDc[4] = {0, +1, 0, -1};
        const float uv_s = cfg.top_uv_scale;
        const Color32 bed_col = MakeRgba(0.76f, 0.78f, 0.76f, 1.0f);
        const Color32 surf_col = MakeRgba(1.0f, 1.0f, 1.0f, 1.0f);

        for (std::int32_t r = 0; r < topo.height; ++r) {
            for (std::int32_t c = 0; c < topo.width; ++c) {
                const std::size_t idx = static_cast<std::size_t>(r * topo.width + c);
                const auto& cell = topo.cells[idx];
                if (cell.is_dynamic_block || !cell.is_water) continue;
                const auto& in = grid.cells[idx];
                ++stats.water_cells;

                const float x0 = in.world_x - 0.5f;
                const float x1 = in.world_x + 0.5f;
                const float y0 = in.world_y - 0.5f;
                const float y1 = in.world_y + 0.5f;

                const bool is_deep = (in.tile_key == "tile_deepwater");
                const float bed_z = is_deep ? deep_basin_z : shallow_basin_z;

                if (cfg.enable_native_tile_highlights && cell.is_deployable) {
                    DeployableTileSurface surf;
                    surf.row = r;
                    surf.col = c;
                    surf.is_highland = false;
                    surf.world_x = in.world_x;
                    surf.world_y = in.world_y;
                    surf.top_z = bed_z;
                    EmitQuad(surf.mesh,
                             {-0.5f, -0.5f, 0.0f}, {0.5f, -0.5f, 0.0f}, {0.5f, 0.5f, 0.0f}, {-0.5f, 0.5f, 0.0f},
                             {(x0 + 0.5f) * uv_s, (y0 + 0.5f) * uv_s}, {(x1 + 0.5f) * uv_s, (y0 + 0.5f) * uv_s},
                             {(x1 + 0.5f) * uv_s, (y1 + 0.5f) * uv_s}, {(x0 + 0.5f) * uv_s, (y1 + 0.5f) * uv_s},
                             bed_col, bed_col, bed_col, bed_col, {0.0f, 0.0f, -1.0f});
                    deployable_beds.push_back(std::move(surf));
                } else {
                    EmitQuad(basin_md,
                             {x0, y0, bed_z}, {x1, y0, bed_z}, {x1, y1, bed_z}, {x0, y1, bed_z},
                             {(x0 + 0.5f) * uv_s, (y0 + 0.5f) * uv_s}, {(x1 + 0.5f) * uv_s, (y0 + 0.5f) * uv_s},
                             {(x1 + 0.5f) * uv_s, (y1 + 0.5f) * uv_s}, {(x0 + 0.5f) * uv_s, (y1 + 0.5f) * uv_s},
                             bed_col, bed_col, bed_col, bed_col, {0.0f, 0.0f, -1.0f});
                }

                for (int d = 0; d < 4; ++d) {
                    const CellTopology* nb = topo.At(r + kDr[d], c + kDc[d]);
                    if (nb && nb->is_water) continue;

                    const bool nb_void = (!nb || nb->kind == CellKind::Void);
                    if (nb_void) {
                        if (d == 0) EmitVerticalWall(basin_md, x0, y1, x1, y1, water_z, topo.skirt_bottom_z, {0, 1, 0}, cfg.cliff_uv_scale, 0.72f, 0.42f);
                        if (d == 1) EmitVerticalWall(basin_md, x1, y0, x1, y1, water_z, topo.skirt_bottom_z, {1, 0, 0}, cfg.cliff_uv_scale, 0.72f, 0.42f);
                        if (d == 2) EmitVerticalWall(basin_md, x0, y0, x1, y0, water_z, topo.skirt_bottom_z, {0, -1, 0}, cfg.cliff_uv_scale, 0.72f, 0.42f);
                        if (d == 3) EmitVerticalWall(basin_md, x0, y0, x0, y1, water_z, topo.skirt_bottom_z, {-1, 0, 0}, cfg.cliff_uv_scale, 0.72f, 0.42f);
                    } else if (nb->kind == CellKind::Lowland) {
                        if (d == 0) EmitVerticalWall(basin_md, x0, y1, x1, y1, nb->top_z, bed_z, {0, -1, 0}, cfg.cliff_uv_scale, 0.80f, 0.50f);
                        if (d == 1) EmitVerticalWall(basin_md, x1, y0, x1, y1, nb->top_z, bed_z, {-1, 0, 0}, cfg.cliff_uv_scale, 0.80f, 0.50f);
                        if (d == 2) EmitVerticalWall(basin_md, x0, y0, x1, y0, nb->top_z, bed_z, {0, 1, 0}, cfg.cliff_uv_scale, 0.80f, 0.50f);
                        if (d == 3) EmitVerticalWall(basin_md, x0, y0, x0, y1, nb->top_z, bed_z, {1, 0, 0}, cfg.cliff_uv_scale, 0.80f, 0.50f);
                    }
                }

                constexpr float kPad = 0.008f;
                const float px0 = x0 - kPad, px1 = x1 + kPad;
                const float py0 = y0 - kPad, py1 = y1 + kPad;
                EmitQuad(surface_md,
                         {px0 - anchor_x, py0 - anchor_y, 0.0f},
                         {px1 - anchor_x, py0 - anchor_y, 0.0f},
                         {px1 - anchor_x, py1 - anchor_y, 0.0f},
                         {px0 - anchor_x, py1 - anchor_y, 0.0f},
                         make_water_uv(px0, py0), make_water_uv(px1, py0),
                         make_water_uv(px1, py1), make_water_uv(px0, py1),
                         surf_col, surf_col, surf_col, surf_col, {0.0f, 0.0f, -1.0f});
            }
        }

        Object* basin_mat = nullptr;
        if (cfg.water_basin.HasExplicitSource() || cfg.water_basin.tint.has_value()) {
            basin_mat = assets.GetOrBuildMaterial(rt, "water_basin", scene.host_primary_mat,
                                                  cfg.water_basin, nullptr, cfg.albedo_gain);
        }
        if (!basin_mat) {
            basin_mat = scene.lowland_floor_mat ? scene.lowland_floor_mat : scene.lowland_road_mat;
        }

        std::vector<Object*> underwater_mrs;
        if (extra_underwater_mrs) {
            for (Object* mr : *extra_underwater_mrs) {
                if (mr) underwater_mrs.push_back(mr);
            }
        }
        if (!basin_md.Empty() && basin_mat) {
            Object* bmesh = CreateUnityMesh(rt, "__Water_BasinMesh", basin_md);
            Object* bmr = nullptr;
            SpawnMeshObject(rt, "__Water_Basin", water_tf, bmesh, basin_mat, false, true, &bmr);
            if (bmr) underwater_mrs.push_back(bmr);
            AccumulateMeshStats(basin_md, io_verts, io_tris);
        }

        if (!deployable_beds.empty() && basin_mat && map) {
            Object* beds_root = CreateGameObject(rt, "__Water_DeployableBeds", water_tf);
            Object* beds_tf = rt.Call(beds_root, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
            for (const auto& surf : deployable_beds) {
                std::int32_t rr = surf.row, cc = surf.col;
                std::array<void*, 2> t_args{&rr, &cc};
                Object* tile = rt.Call(map, get_tile, t_args);
                if (!tile) continue;
                if (SpawnNativeHighlightableTile(rt, tile, beds_tf, surf, basin_mat, false)) {
                    ++stats.deployable_water_tiles;
                    AccumulateMeshStats(surf.mesh, io_verts, io_tris);
                    if (Object* g = rt.GetFieldValue(tile, "_graphic")) {
                        if (rt.HasField(rt.GetObjectClass(g), "m_renderer")) {
                            if (Object* mr = rt.GetFieldValue(g, "m_renderer")) {
                                underwater_mrs.push_back(mr);
                            }
                        }
                    }
                }
            }
        }

        if (!surface_md.Empty() && water_mat) {
            Object* smesh = CreateUnityMesh(rt, "__Water_SurfaceMesh", surface_md);
            Object* water_mr = nullptr;
            Object* sgo = SpawnMeshObject(rt, "__Water_Surface", water_tf, smesh, water_mat, false, false, &water_mr);
            if (sgo) {
                Object* stf = rt.Call(sgo, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
                Vector3 spos{anchor_x, anchor_y, water_z};
                std::array<void*, 1> pa{&spos};
                rt.Call(stf, set_pos, pa);
                stats.water_sorting_applied = ApplyWaterSortingOrder(rt, water_mr);
                AccumulateMeshStats(surface_md, io_verts, io_tris);

                if (is_native_bundle_water && water_mr) {
                    bool needs_refl = false;
                    if (MaterialNeedsDynamicWaterEffect(rt, water_mat, needs_refl)) {
                        Object* plane_anchor_tf = CreateWaterPlaneAnchor(rt, water_tf, anchor_x, anchor_y, water_z);
                        const WaterLayerSpec default_layer{};
                        const std::vector<std::array<float, 2>> empty_tiles;
                        if (AttachDynamicWaterEffect(rt, map, water_tf, "primary", water_z, plane_anchor_tf, water_mr,
                                                     underwater_mrs, needs_refl, default_layer, empty_tiles, nullptr,
                                                     assets, out_dynamic_water_effects, out_dynamic_water_profiles,
                                                     stats.live_spine_animators_refreshed, out_spine_shader_replaced)) {
                            ++stats.dynamic_water_effects_attached;
                            stats.water_effect_rebound = true;
                        }
                    }
                }
            }
        }
    }

    // -------------------------------------------------------------------------
    // 1b. Standalone Portable Water Layers (cfg.water_layers)
    // -------------------------------------------------------------------------
    if (cfg.enable_water_system && !cfg.water_layers.empty()) {
        Object* extra_root = CreateGameObject(rt, "__ExtraWaterLayers", root_tf);
        Object* extra_tf = rt.Call(extra_root, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
        const Color32 white = MakeRgba(1.0f, 1.0f, 1.0f, 1.0f);

        for (std::size_t li = 0; li < cfg.water_layers.size(); ++li) {
            const auto& layer = cfg.water_layers[li];
            const std::string lname = layer.name.empty()
                ? ("water_layer_" + std::to_string(li))
                : layer.name;
            const float wz = layer.surface_z.has_value()
                ? (topo.base_lowland_z + *layer.surface_z)
                : (topo.base_lowland_z + cfg.water_surface_z);

            if (layer.invisible_surface) {
                if (layer.spine_intersect) {
                    bool has_targets = true;
                    if (!layer.tile_keys.empty()) {
                        has_targets = !CollectTileIntersectPositions(grid, topo, layer).empty();
                    }
                    if (has_targets &&
                        AttachDynamicSpineIntersect(rt, map, extra_tf, lname, wz, layer, assets,
                                                    out_dynamic_water_effects, out_dynamic_water_profiles,
                                                    stats.live_spine_animators_refreshed,
                                                    out_spine_shader_replaced)) {
                        ++stats.spine_intersect_effects_attached;
                    }
                }
                continue;
            }

            const bool has_explicit_surface_src = layer.surface.HasExplicitSource();
            const bool is_native_bundle_mat = !layer.surface.bundle_path.empty() && !layer.surface.asset_name.empty();
            const bool is_standalone_procedural_water = !has_explicit_surface_src;

            Object* lmat = nullptr;
            bool loaded_native_bundle_mat = false;
            if (has_explicit_surface_src) {
                SurfaceSpec eff_spec = layer.surface;
                if (is_native_bundle_mat && eff_spec.render_queue < 0) {
                    eff_spec.render_queue = 2960;
                } else if (eff_spec.blend_mode == BlendMode::Transparent && eff_spec.render_queue < 0) {
                    eff_spec.render_queue = 2960;
                }
                lmat = assets.GetOrBuildMaterial(
                    rt, "wlayer:" + lname, scene.host_primary_mat, eff_spec, nullptr, cfg.albedo_gain);
                if (is_native_bundle_mat && lmat) {
                    loaded_native_bundle_mat = true;
                    ++stats.native_water_materials_loaded;
                    EnsureMainCameraDepthMode(rt);
                }
            }
            if (!lmat) {
                lmat = BuildStandaloneWaterMaterial(
                    rt, assets, layer.surface, layer.is_planar_mirror, lname);
            }
            if (!lmat) continue;

            MeshData lmd;
            MeshData lbasin_md;
            const float basin_z = layer.basin_depth.has_value()
                ? (topo.base_lowland_z + *layer.basin_depth)
                : (wz + 0.42f);
            const bool emit_standalone_basin =
                !layer.is_planar_mirror && layer.basin_depth.has_value() && (basin_z > wz + 0.04f);

            if (loaded_native_bundle_mat) {
                CalibrateStandaloneWaterMaterial(rt, lmat, layer.surface, basin_z - wz);
            }

            float ax = 0.0f, ay = 0.0f;
            if (layer.mode == "region_bounds" || layer.region_xy.has_value()) {
                const auto rxy = layer.region_xy.value_or(std::array<float, 4>{-10.0f, -8.0f, 10.0f, 8.0f});
                ax = 0.5f * (rxy[0] + rxy[2]);
                ay = 0.5f * (rxy[1] + rxy[3]);
                const float su = layer.surface.uv_scale[0];
                const float sv = layer.surface.uv_scale[1];
                const bool sky_uv = MaterialUsesSkyStrengthMap(rt, lmat);
                const float wpad = !layer.is_planar_mirror ? 0.015f : 0.0f;
                const float wx0 = rxy[0] - wpad;
                const float wy0 = rxy[1] - wpad;
                const float wx1 = rxy[2] + wpad;
                const float wy1 = rxy[3] + wpad;
                EmitSubdividedWaterGrid(
                    lmd, wx0, wy0, wx1, wy1, ax, ay, 2,
                    [&](float wx, float wy, float tx, float ty) -> Vector2 {
                        if (sky_uv) {
                            return {0.92f - ty * 0.74f, tx};
                        }
                        if (is_standalone_procedural_water && !loaded_native_bundle_mat) {
                            constexpr float kWorldWaveTile = 0.65f;
                            return {wx * kWorldWaveTile * su, wy * kWorldWaveTile * sv};
                        }
                        return {tx * su, ty * sv};
                    },
                    white);

                if (emit_standalone_basin) {
                    const float buv = cfg.top_uv_scale;
                    const Color32 bcol = MakeRgba(0.86f, 0.88f, 0.88f, 1.0f);
                    EmitQuad(lbasin_md,
                             {rxy[0], rxy[1], basin_z},
                             {rxy[2], rxy[1], basin_z},
                             {rxy[2], rxy[3], basin_z},
                             {rxy[0], rxy[3], basin_z},
                             {rxy[0] * buv, rxy[1] * buv}, {rxy[2] * buv, rxy[1] * buv},
                             {rxy[2] * buv, rxy[3] * buv}, {rxy[0] * buv, rxy[3] * buv},
                             bcol, bcol, bcol, bcol, {0.0f, 0.0f, -1.0f});
                    constexpr float kInset = 0.012f;
                    const float bx0 = rxy[0] + kInset, bx1 = rxy[2] - kInset;
                    const float by0 = rxy[1] + kInset, by1 = rxy[3] - kInset;
                    const float wall_top = (std::min)(topo.base_lowland_z, wz);
                    if (bx1 > bx0 && by1 > by0) {
                        EmitVerticalWall(lbasin_md, bx0, by1, bx1, by1, wall_top, basin_z, {0, -1, 0}, cfg.cliff_uv_scale, 0.82f, 0.50f);
                        EmitVerticalWall(lbasin_md, bx1, by0, bx1, by1, wall_top, basin_z, {-1, 0, 0}, cfg.cliff_uv_scale, 0.82f, 0.50f);
                        EmitVerticalWall(lbasin_md, bx0, by0, bx1, by0, wall_top, basin_z, {0, 1, 0}, cfg.cliff_uv_scale, 0.82f, 0.50f);
                        EmitVerticalWall(lbasin_md, bx0, by0, bx0, by1, wall_top, basin_z, {1, 0, 0}, cfg.cliff_uv_scale, 0.82f, 0.50f);
                    }
                }
            } else {
                float lx0 = 1e9f, lx1 = -1e9f, ly0 = 1e9f, ly1 = -1e9f;
                std::vector<std::size_t> matched;
                for (std::size_t i = 0; i < n && i < topo.cells.size() && i < grid.cells.size(); ++i) {
                    const auto& cell = topo.cells[i];
                    if (cell.is_dynamic_block) continue;
                    bool hit = false;
                    if (!layer.tile_keys.empty()) {
                        hit = layer.tile_keys.contains(grid.cells[i].tile_key);
                    } else if (layer.mode == "flooded_lowland") {
                        hit = (cell.kind == CellKind::Lowland && !cell.is_forbidden);
                    } else if (layer.mode == "explicit_tiles") {
                        hit = cell.is_water;
                    }
                    if (!hit) continue;
                    matched.push_back(i);
                    lx0 = (std::min)(lx0, grid.cells[i].world_x - 0.5f);
                    lx1 = (std::max)(lx1, grid.cells[i].world_x + 0.5f);
                    ly0 = (std::min)(ly0, grid.cells[i].world_y - 0.5f);
                    ly1 = (std::max)(ly1, grid.cells[i].world_y + 0.5f);
                }
                if (matched.empty()) continue;
                ax = 0.5f * (lx0 + lx1);
                ay = 0.5f * (ly0 + ly1);
                const float lspan_x = (std::max)(1.0f, lx1 - lx0);
                const float lspan_y = (std::max)(1.0f, ly1 - ly0);
                const bool sky_uv = MaterialUsesSkyStrengthMap(rt, lmat);
                const float kRippleUv = (is_standalone_procedural_water && !loaded_native_bundle_mat) ? 0.65f : 0.25f;
                const Color32 bcol = MakeRgba(0.86f, 0.88f, 0.88f, 1.0f);
                for (std::size_t idx : matched) {
                    const auto& in = grid.cells[idx];
                    const float x0 = in.world_x - 0.506f, x1 = in.world_x + 0.506f;
                    const float y0 = in.world_y - 0.506f, y1 = in.world_y + 0.506f;
                    EmitSubdividedWaterGrid(
                        lmd, x0, y0, x1, y1, ax, ay, 2,
                        [&](float wx, float wy, float /*tx*/, float /*ty*/) -> Vector2 {
                            if (sky_uv) {
                                const float gy = (std::max)(0.0f, (std::min)(1.0f, (wy - ly0) / lspan_y));
                                const float gx = (std::max)(0.0f, (std::min)(1.0f, (wx - lx0) / lspan_x));
                                return {0.92f - gy * 0.74f, gx};
                            }
                            return {wx * kRippleUv, wy * kRippleUv};
                        },
                        white);
                    if (emit_standalone_basin) {
                        const float buv = cfg.top_uv_scale;
                        EmitQuad(lbasin_md,
                                 {in.world_x - 0.5f, in.world_y - 0.5f, basin_z},
                                 {in.world_x + 0.5f, in.world_y - 0.5f, basin_z},
                                 {in.world_x + 0.5f, in.world_y + 0.5f, basin_z},
                                 {in.world_x - 0.5f, in.world_y + 0.5f, basin_z},
                                 {(in.world_x - 0.5f) * buv, (in.world_y - 0.5f) * buv},
                                 {(in.world_x + 0.5f) * buv, (in.world_y - 0.5f) * buv},
                                 {(in.world_x + 0.5f) * buv, (in.world_y + 0.5f) * buv},
                                 {(in.world_x - 0.5f) * buv, (in.world_y + 0.5f) * buv},
                                 bcol, bcol, bcol, bcol, {0.0f, 0.0f, -1.0f});
                    }
                }
            }

            Object* lbasin_mr = nullptr;
            if (!lbasin_md.Empty()) {
                const auto wtint = layer.surface.tint.value_or(std::array<float, 3>{0.18f, 0.56f, 0.68f});
                Object* bed_fallback = nullptr;
                if (!layer.basin.HasExplicitSource()) {
                    const auto bed_px = MakeRiverbedTexture(128, wtint);
                    bed_fallback = CreateRgba32Texture(rt, "__StandaloneWaterBed_" + lname, 128, 128, bed_px, false, false);
                }
                Object* bmat = assets.GetOrBuildMaterial(
                    rt, "wbasin:" + lname, scene.host_primary_mat,
                    layer.basin, bed_fallback, cfg.albedo_gain);
                if (bmat) {
                    Object* bmesh = CreateUnityMesh(rt, "__ExtraWaterBasinMesh_" + lname, lbasin_md);
                    SpawnMeshObject(rt, "__ExtraWaterBasin_" + lname, extra_tf, bmesh, bmat, false, true, &lbasin_mr);
                    AccumulateMeshStats(lbasin_md, io_verts, io_tris);
                }
            }

            if (lmd.Empty()) continue;
            Object* lm = CreateUnityMesh(rt, "__ExtraWaterMesh_" + lname, lmd);
            Object* lmr = nullptr;
            Object* lgo = SpawnMeshObject(rt, "__ExtraWater_" + lname, extra_tf, lm, lmat, false, false, &lmr);
            if (lgo && lmr) {
                Object* ltf = rt.Call(lgo, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
                Vector3 lp{ax, ay, wz};
                std::array<void*, 1> pa{&lp};
                rt.Call(ltf, set_pos, pa);
                if (ApplyWaterSortingOrder(rt, lmr)) {
                    stats.water_sorting_applied = true;
                }
                AccumulateMeshStats(lmd, io_verts, io_tris);
                if (layer.is_planar_mirror) ++stats.mirror_planes_spawned;
                else ++stats.extra_water_layers;

                bool mat_needs_refl = false;
                const bool mat_needs_we = loaded_native_bundle_mat &&
                    MaterialNeedsDynamicWaterEffect(rt, lmat, mat_needs_refl);
                const bool want_dynamic_we =
                    layer.attach_water_effect || mat_needs_we ||
                    layer.spine_intersect || layer.distort_enable || layer.dynamic_tide;

                if (want_dynamic_we) {
                    Object* anchor_tf = CreateWaterPlaneAnchor(rt, extra_tf, ax, ay, wz);
                    std::vector<Object*> uw_list;
                    if (extra_underwater_mrs) {
                        uw_list = *extra_underwater_mrs;
                    }
                    if (lbasin_mr) {
                        uw_list.push_back(lbasin_mr);
                    }
                    Object* tide_anim = nullptr;
                    if (layer.dynamic_tide) {
                        tide_anim = AttachDynamicTideAnimationRig(
                            rt, extra_tf, lname, ax, ay, wz, basin_z, topo.base_lowland_z,
                            lgo, anchor_tf, out_dynamic_anim_clips);
                        if (tide_anim) {
                            ++stats.dynamic_tide_rigs_attached;
                        }
                    }
                    const auto tile_xy = (layer.spine_intersect &&
                                          layer.spine_intersect_mode != "clip" &&
                                          layer.spine_intersect_scope == "tiles")
                        ? CollectTileIntersectPositions(grid, topo, layer)
                        : std::vector<std::array<float, 2>>{};
                    const bool needs_refl = layer.is_planar_mirror || mat_needs_refl ||
                                            (layer.attach_water_effect && !loaded_native_bundle_mat);
                    if (AttachDynamicWaterEffect(rt, map, extra_tf, lname, wz, anchor_tf, lmr, uw_list,
                                                 needs_refl, layer, tile_xy, tide_anim, assets,
                                                 out_dynamic_water_effects, out_dynamic_water_profiles,
                                                 stats.live_spine_animators_refreshed,
                                                 out_spine_shader_replaced)) {
                        ++stats.dynamic_water_effects_attached;
                        if (layer.spine_intersect) {
                            ++stats.spine_intersect_effects_attached;
                        }
                        stats.water_effect_rebound = true;
                    }
                }
            }
        }
    }

    if (!cfg.enable_special_surfaces) return stats;

    // -------------------------------------------------------------------------
    // 2. B-Class & C-Class Surface Primitives: FlowSand, Ice + Corner Curbs, Empty-Effect Portals.
    // -------------------------------------------------------------------------
    MeshData flowsand_md;
    MeshData ice_md;
    MeshData ice_curb_md;
    MeshData portal_in_md;
    MeshData portal_out_md;

    for (std::size_t i = 0; i < n && i < topo.cells.size() && i < grid.cells.size(); ++i) {
        const auto& cell = topo.cells[i];
        if (cell.kind == CellKind::Void || cell.kind == CellKind::Pit || cell.is_dynamic_block) continue;
        if (cell.special_surface == SpecialSurfaceKind::None || cell.special_surface == SpecialSurfaceKind::Water) continue;
        if (skip_styled_cells && i < skip_styled_cells->size() && (*skip_styled_cells)[i]) continue;

        const auto& in = grid.cells[i];
        if (cfg.tile_key_styles.contains(in.tile_key)) continue;

        const float x0 = in.world_x - 0.49f, x1 = in.world_x + 0.49f;
        const float y0 = in.world_y - 0.49f, y1 = in.world_y + 0.49f;
        const float z = cell.top_z - 0.004f;

        switch (cell.special_surface) {
        case SpecialSurfaceKind::FlowSand: {
            const Color32 c = MakeRgba(0.92f, 0.82f, 0.62f, 0.92f);
            EmitQuad(flowsand_md, {x0, y0, z}, {x1, y0, z}, {x1, y1, z}, {x0, y1, z},
                     {0, 0}, {1, 0}, {1, 1}, {0, 1}, c, c, c, c, {0, 0, -1});
            ++stats.flow_sand_cells;
            break;
        }
        case SpecialSurfaceKind::Ice:
        case SpecialSurfaceKind::IceCornerLB:
        case SpecialSurfaceKind::IceCornerLT:
        case SpecialSurfaceKind::IceCornerRB:
        case SpecialSurfaceKind::IceCornerRT: {
            const Color32 c = MakeRgba(0.84f, 0.95f, 1.0f, 0.85f);
            EmitQuad(ice_md, {x0, y0, z}, {x1, y0, z}, {x1, y1, z}, {x0, y1, z},
                     {0, 0}, {1, 0}, {1, 1}, {0, 1}, c, c, c, c, {0, 0, -1});
            if (cell.special_surface != SpecialSurfaceKind::Ice) {
                EmitIceCornerCurb(ice_curb_md, in.world_x, in.world_y, cell.top_z, cell.special_surface);
            }
            ++stats.ice_cells;
            break;
        }
        case SpecialSurfaceKind::Grass:
            ++stats.grass_cells;
            break;
        case SpecialSurfaceKind::Reed:
            ++stats.reed_cells;
            break;
        case SpecialSurfaceKind::PortalIn:
        case SpecialSurfaceKind::PortalOut: {
            if (cell.has_vanilla_effect || cfg.void_policy == VoidPolicy::AllForbidden) {
                ++stats.skipped_vanilla_effect_cells;
                break;
            }
            const Color32 white = MakeRgba(1.0f, 1.0f, 1.0f, 1.0f);
            MeshData& dst = (cell.special_surface == SpecialSurfaceKind::PortalIn) ? portal_in_md : portal_out_md;
            const float pz = cell.top_z - 0.008f;
            EmitQuad(dst, {x0, y0, pz}, {x1, y0, pz}, {x1, y1, pz}, {x0, y1, pz},
                     {0, 0}, {1, 0}, {1, 1}, {0, 1}, white, white, white, white, {0, 0, -1});
            ++stats.portal_markers;
            break;
        }
        default:
            break;
        }
    }

    auto spawn_special_layer = [&](const char* name, const MeshData& md, Object* mat, bool cast_sh) {
        if (md.Empty() || !mat) return;
        Object* um = CreateUnityMesh(rt, name, md);
        SpawnMeshObject(rt, name, root_tf, um, mat, cast_sh, true);
        AccumulateMeshStats(md, io_verts, io_tris);
    };

    if (!flowsand_md.Empty() && cfg.void_policy != VoidPolicy::AllForbidden) {
        const auto px = MakeSolidRippleTexture(128, {0.86f, 0.72f, 0.48f}, 0.94f, 0.28f);
        Object* tex = CreateRgba32Texture(rt, "__FlowSandTex", 128, 128, px, false, false);
        Object* mat = nullptr;
        Object* sname = rt.NewString("Torappu/Scene/StandardFlowSand");
        std::array<void*, 1> sa{sname};
        if (Object* sh = rt.Call(nullptr, rt.FindBoundMethod(MethodId::ShaderFind), sa)) {
            auto* mat_cls = rt.FindClass("UnityEngine", "Material", "UnityEngine.CoreModule");
            mat = rt.New(mat_cls, false);
            std::array<void*, 1> ca{sh};
            rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialCtorShader), ca);
            std::array<void*, 1> ta{tex};
            rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialSetMainTexture), ta);
        } else {
            mat = CloneSceneShaderMaterial(rt, scene.host_primary_mat, tex, Color{1.0f, 0.94f, 0.80f, 1.0f},
                                           {}, assets.RealtimeLightsShader());
        }
        spawn_special_layer("__Special_FlowSand", flowsand_md, mat, false);
    }

    if (!ice_md.Empty()) {
        const auto px = MakeSolidRippleTexture(128, {0.78f, 0.92f, 1.0f}, 0.86f, 0.16f);
        Object* tex = CreateRgba32Texture(rt, "__IceSurfTex", 128, 128, px, false, false);
        Object* mat = CloneSceneShaderMaterial(rt, scene.host_primary_mat, tex, Color{0.88f, 0.96f, 1.0f, 1.0f},
                                               {}, assets.RealtimeLightsShader());
        spawn_special_layer("__Special_IceSurface", ice_md, mat, false);
        if (!ice_curb_md.Empty()) {
            spawn_special_layer("__Special_IceCornerCurbs", ice_curb_md, mat, true);
        }
    }

    if (!portal_in_md.Empty()) {
        const auto px = MakePortalRingTexture(128, {0.25f, 0.78f, 1.0f});
        Object* tex = CreateRgba32Texture(rt, "__PortalInTex", 128, 128, px, true, false);
        Object* mat = CreateTransparentOverlayMaterial(rt, tex, Color{1.0f, 1.0f, 1.0f, 0.95f}, 2970);
        spawn_special_layer("__Special_PortalIn", portal_in_md, mat, false);
    }

    if (!portal_out_md.Empty()) {
        const auto px = MakePortalRingTexture(128, {1.0f, 0.62f, 0.20f});
        Object* tex = CreateRgba32Texture(rt, "__PortalOutTex", 128, 128, px, true, false);
        Object* mat = CreateTransparentOverlayMaterial(rt, tex, Color{1.0f, 1.0f, 1.0f, 0.95f}, 2970);
        spawn_special_layer("__Special_PortalOut", portal_out_md, mat, false);
    }

    return stats;
}

}  // namespace ark::engine::custom_map
