#include "map_topology.h"

#include "custom_map_util.h"

#include <algorithm>
#include <cmath>
#include <queue>
#include <string_view>
#include <unordered_map>

namespace ark::engine::custom_map {
namespace {

struct TileClassInfo {
    bool is_explicit_void = false;
    bool is_pit = false;
    bool is_dynamic = false;
    bool is_forbidden = false;
    bool is_floor = false;
    bool is_start_or_end = false;
    SpecialSurfaceKind special_surface = SpecialSurfaceKind::None;
};

const TileClassInfo& LookupTileClass(std::string_view key) noexcept {
    static const TileClassInfo kDefault{};
    static const std::unordered_map<std::string_view, TileClassInfo> kTable = {
        {"tile_empty",        {.is_explicit_void = true}},
        {"tile_acempty",      {.is_explicit_void = true}},
        {"tile_hole",         {.is_pit = true}},
        {"tile_balloon",      {.is_dynamic = true}},
        {"tile_balloon_fbd",  {.is_dynamic = true}},
        {"tile_forbidden",    {.is_forbidden = true}},
        {"tile_floor",        {.is_floor = true}},
        {"tile_start",        {.is_start_or_end = true}},
        {"tile_end",          {.is_start_or_end = true}},
        {"tile_flystart",     {.is_start_or_end = true}},
        {"tile_deepwater",    {.special_surface = SpecialSurfaceKind::Water}},
        {"tile_shallowwater", {.special_surface = SpecialSurfaceKind::Water}},
        {"tile_water",        {.special_surface = SpecialSurfaceKind::Water}},
        {"tile_quicksand",    {.special_surface = SpecialSurfaceKind::FlowSand}},
        {"tile_icestr",       {.special_surface = SpecialSurfaceKind::Ice}},
        {"tile_icetur_lb",    {.special_surface = SpecialSurfaceKind::IceCornerLB}},
        {"tile_icetur_lt",    {.special_surface = SpecialSurfaceKind::IceCornerLT}},
        {"tile_icetur_rb",    {.special_surface = SpecialSurfaceKind::IceCornerRB}},
        {"tile_icetur_rt",    {.special_surface = SpecialSurfaceKind::IceCornerRT}},
        {"tile_grass",        {.special_surface = SpecialSurfaceKind::Grass}},
        {"tile_reed",         {.special_surface = SpecialSurfaceKind::Reed}},
        {"tile_reedf",        {.special_surface = SpecialSurfaceKind::Reed}},
        {"tile_reedw",        {.special_surface = SpecialSurfaceKind::Reed}},
        {"tile_telin",        {.special_surface = SpecialSurfaceKind::PortalIn}},
        {"tile_telout",       {.special_surface = SpecialSurfaceKind::PortalOut}},
    };
    if (const auto it = kTable.find(key); it != kTable.end()) {
        return it->second;
    }
    return kDefault;
}

bool IsPlayableCell(const TileInputCell& c) noexcept {
    const auto& info = LookupTileClass(c.tile_key);
    if (info.is_explicit_void || info.is_forbidden) return false;
    // Any cell that can be walked on, deployed on, or is a portal/pit/water/dynamic/start/end is part of the arena.
    return c.buildable_type != 0 || (c.passable_mask & 1) != 0 ||
           info.is_start_or_end || info.is_pit || info.is_dynamic ||
           info.special_surface != SpecialSurfaceKind::None;
}

constexpr int kDr[4] = {+1, 0, -1, 0};  // N, E, S, W
constexpr int kDc[4] = {0, +1, 0, -1};
constexpr std::uint8_t kDirBit[4] = {kDirN, kDirE, kDirS, kDirW};

constexpr int kDiagDr[4] = {+1, -1, -1, +1};  // NE, SE, SW, NW
constexpr int kDiagDc[4] = {+1, +1, -1, -1};
constexpr std::uint8_t kDiagBit[4] = {kDiagNE, kDiagSE, kDiagSW, kDiagNW};

}  // namespace

MapTopology AnalyzeMapTopology(const MapGridSnapshot& grid, const CustomMapConfig& cfg) {
    MapTopology topo;
    topo.width = grid.width;
    topo.height = grid.height;
    const std::size_t n = static_cast<std::size_t>((std::max)(0, grid.width) * (std::max)(0, grid.height));
    topo.cells.resize(n);
    if (n == 0 || grid.cells.size() < n) return topo;

    auto idx = [&](std::int32_t r, std::int32_t c) -> std::size_t {
        return static_cast<std::size_t>(r * grid.width + c);
    };
    auto in_bounds = [&](std::int32_t r, std::int32_t c) -> bool {
        return r >= 0 && r < grid.height && c >= 0 && c < grid.width;
    };

    // Index explicit cell_overrides surface_z_offset for O(1) lookup during Pass 1.
    std::unordered_map<std::int64_t, float> cell_z_offsets;
    for (const auto& ov : cfg.cell_overrides) {
        if (std::fabs(ov.style.surface_z_offset) > 1e-4f) {
            cell_z_offsets[PackGridCoord(ov.row, ov.col)] = ov.style.surface_z_offset;
        }
    }

    // Pass 1: Compute baseline elevations & initial cell classification.
    std::vector<float> low_z_samples;
    low_z_samples.reserve(n);
    double high_z_sum = 0.0;
    int high_z_cnt = 0;

    for (std::int32_t r = 0; r < grid.height; ++r) {
        for (std::int32_t c = 0; c < grid.width; ++c) {
            const auto& in = grid.cells[idx(r, c)];
            auto& out = topo.cells[idx(r, c)];
            float z_off = 0.0f;
            if (!in.tile_key.empty()) {
                if (const auto it = cfg.tile_key_styles.find(in.tile_key); it != cfg.tile_key_styles.end()) {
                    z_off = it->second.surface_z_offset;
                }
            }
            if (!cell_z_offsets.empty()) {
                if (const auto it = cell_z_offsets.find(PackGridCoord(r, c)); it != cell_z_offsets.end()) {
                    z_off = it->second;
                }
            }
            const auto& tinfo = LookupTileClass(in.tile_key);
            out.top_z = in.world_z + z_off;
            out.is_deployable = (in.buildable_type != 0);
            out.is_forbidden = tinfo.is_forbidden;
            out.is_floor = tinfo.is_floor;
            out.is_start_or_end = tinfo.is_start_or_end;
            out.has_vanilla_effect = in.has_vanilla_effect;
            out.special_surface = tinfo.special_surface;
            out.is_water = (out.special_surface == SpecialSurfaceKind::Water);

            if (tinfo.is_explicit_void) {
                out.kind = CellKind::Void;
            } else if (tinfo.is_pit) {
                out.kind = CellKind::Pit;
                if (std::fabs(z_off) <= 1e-4f) low_z_samples.push_back(in.world_z);
            } else if (in.height_type == 1) {
                out.kind = CellKind::Highland;
                high_z_sum += in.world_z;
                ++high_z_cnt;
            } else {
                out.kind = CellKind::Lowland;
                if (std::fabs(z_off) <= 1e-4f) low_z_samples.push_back(in.world_z);
            }

            if (out.kind == CellKind::Highland || out.kind == CellKind::Lowland) {
                const bool explicit_dyn = cfg.dynamic_tiles.contains({r, c});
                const bool auto_dyn = cfg.auto_detect_dynamic_tiles &&
                                      (tinfo.is_dynamic || in.has_dynamic_controller);
                out.is_dynamic_block = explicit_dyn || auto_dyn;
            }
        }
    }

    // Use median lowland elevation so maps with many recessed tile_trench (+0.40) or
    // tile_quicksand (+0.40) cells keep base_lowland_z anchored to the main deck (0.0).
    if (!low_z_samples.empty()) {
        const std::size_t mid = low_z_samples.size() / 2;
        std::nth_element(low_z_samples.begin(), low_z_samples.begin() + static_cast<std::ptrdiff_t>(mid),
                         low_z_samples.end());
        topo.base_lowland_z = low_z_samples[mid];
    } else {
        topo.base_lowland_z = 0.0f;
    }
    topo.base_highland_z = (high_z_cnt > 0) ? static_cast<float>(high_z_sum / high_z_cnt)
                                            : (topo.base_lowland_z - 0.45f);
    topo.skirt_bottom_z = topo.base_lowland_z + cfg.skirt_depth;

    // Pass 2: Outer-perimeter forbidden carving (breaks the rigid Lego rectangle silhouette
    // while keeping every cliff/wall that borders a playable road or deployable tile intact).
    if (cfg.void_policy == VoidPolicy::AutoOuterForbidden) {
        auto touches_playable_4 = [&](std::int32_t r, std::int32_t c) -> bool {
            for (int d = 0; d < 4; ++d) {
                const int nr = r + kDr[d];
                const int nc = c + kDc[d];
                if (in_bounds(nr, nc) && IsPlayableCell(grid.cells[idx(nr, nc)])) {
                    return true;
                }
            }
            return false;
        };

        auto is_carve_candidate = [&](std::int32_t r, std::int32_t c) -> bool {
            const auto& in = grid.cells[idx(r, c)];
            if (!LookupTileClass(in.tile_key).is_forbidden) return false;
            if (cfg.solid_tiles.contains({r, c})) return false;
            return !touches_playable_4(r, c);
        };

        std::vector<std::uint8_t> visited(n, 0);
        std::queue<std::pair<std::int32_t, std::int32_t>> q;

        // Seed flood-fill from map perimeter and existing explicit void cells.
        for (std::int32_t r = 0; r < grid.height; ++r) {
            for (std::int32_t c = 0; c < grid.width; ++c) {
                const bool on_border = (r == 0 || r == grid.height - 1 || c == 0 || c == grid.width - 1);
                if (topo.cells[idx(r, c)].kind == CellKind::Void) {
                    visited[idx(r, c)] = 1;
                    q.emplace(r, c);
                } else if (on_border && is_carve_candidate(r, c)) {
                    visited[idx(r, c)] = 1;
                    topo.cells[idx(r, c)].kind = CellKind::Void;
                    topo.cells[idx(r, c)].carved_outer_forbidden = true;
                    q.emplace(r, c);
                }
            }
        }

        while (!q.empty()) {
            const auto [r, c] = q.front();
            q.pop();
            for (int d = 0; d < 4; ++d) {
                const int nr = r + kDr[d];
                const int nc = c + kDc[d];
                if (!in_bounds(nr, nc)) continue;
                const std::size_t ni = idx(nr, nc);
                if (visited[ni]) continue;
                if (is_carve_candidate(nr, nc)) {
                    visited[ni] = 1;
                    topo.cells[ni].kind = CellKind::Void;
                    topo.cells[ni].carved_outer_forbidden = true;
                    q.emplace(nr, nc);
                }
            }
        }
    } else if (cfg.void_policy == VoidPolicy::AllForbidden) {
        for (std::size_t i = 0; i < n; ++i) {
            if (topo.cells[i].kind != CellKind::Void && topo.cells[i].is_forbidden &&
                !topo.cells[i].is_deployable) {
                topo.cells[i].kind = CellKind::Void;
                topo.cells[i].carved_outer_forbidden = true;
            }
        }
    }

    // Apply explicit per-tile void/solid overrides last so user directives always win.
    for (const auto& [r, c] : cfg.void_tiles) {
        if (in_bounds(r, c)) {
            topo.cells[idx(r, c)].kind = CellKind::Void;
            topo.cells[idx(r, c)].carved_outer_forbidden = false;
        }
    }
    for (const auto& [r, c] : cfg.solid_tiles) {
        if (in_bounds(r, c)) {
            const auto& in = grid.cells[idx(r, c)];
            auto& out = topo.cells[idx(r, c)];
            out.carved_outer_forbidden = false;
            out.kind = LookupTileClass(in.tile_key).is_pit ? CellKind::Pit
                     : (in.height_type == 1 ? CellKind::Highland : CellKind::Lowland);
        }
    }

    // Pass 3: Compute 4-neighbor & 8-neighbor topology bitmasks for merging, skirts, and Contact AO.
    auto& st = topo.stats;
    st.total_cells = static_cast<std::int32_t>(n);

    for (std::int32_t r = 0; r < grid.height; ++r) {
        for (std::int32_t c = 0; c < grid.width; ++c) {
            auto& cell = topo.cells[idx(r, c)];
            if (cell.kind == CellKind::Void) {
                ++st.void_cells;
                if (cell.carved_outer_forbidden) ++st.carved_outer_forbidden;
                continue;
            }
            if (cell.kind == CellKind::Lowland) ++st.lowland_cells;
            else if (cell.kind == CellKind::Highland) ++st.highland_cells;
            else if (cell.kind == CellKind::Pit) ++st.pit_cells;
            if (cell.is_dynamic_block) ++st.dynamic_block_cells;
            if (cell.is_water) ++st.water_cells;
            if (cell.special_surface != SpecialSurfaceKind::None) ++st.special_surface_cells;

            for (int d = 0; d < 4; ++d) {
                const int nr = r + kDr[d];
                const int nc = c + kDc[d];
                const CellTopology* nb = in_bounds(nr, nc) ? &topo.cells[idx(nr, nc)] : nullptr;
                const CellKind nb_kind = nb ? nb->kind : CellKind::Void;
                const bool nb_dynamic = nb ? nb->is_dynamic_block : false;
                const bool nb_water = nb ? (nb->is_water && cfg.enable_water_system) : false;
                const bool same_height = nb && (nb_kind == cell.kind) &&
                                         !cell.is_dynamic_block && !nb_dynamic &&
                                         (std::fabs(nb->top_z - cell.top_z) < 0.08f);

                if (nb_kind == CellKind::Void) {
                    cell.void_edge_mask |= kDirBit[d];
                    cell.neighbor_low_z[d] = topo.skirt_bottom_z;
                    if (cell.kind == CellKind::Highland) {
                        cell.exposed_edge_mask |= kDirBit[d];
                        ++st.exposed_highland_edges;
                    } else if (cell.kind == CellKind::Lowland || cell.kind == CellKind::Pit) {
                        ++st.outer_skirt_edges;
                    }
                } else if (cell.kind == CellKind::Highland) {
                    const bool nb_flush_elev_low =
                        (nb_kind == CellKind::Lowland) && !cell.is_dynamic_block && !nb_dynamic &&
                        (nb->top_z <= cell.top_z + cfg.bevel_drop + 0.005f);
                    if ((same_height || (nb_flush_elev_low && std::fabs(nb->top_z - cell.top_z) < 0.08f)) &&
                        cfg.merge_highlands) {
                        cell.same_kind_cardinal |= kDirBit[d];
                    } else if ((nb_kind == CellKind::Highland || nb_kind == CellKind::Lowland) &&
                               !cell.is_dynamic_block && !nb_dynamic &&
                               nb->top_z < cell.top_z - 0.05f) {
                        // Neighbor cell is strictly higher (-Z up): let the higher neighbor
                        // emit the stepped cliff wall down to this tile's top_z instead of double-drawing.
                    } else if (nb_flush_elev_low) {
                        // Neighbor elevated lowland (e.g. tile_passable_wall at -0.40) is flush with
                        // this highland's lip: omit degenerate zero-height cliff wall.
                    } else {
                        cell.exposed_edge_mask |= kDirBit[d];
                        const float water_bed_z = topo.base_lowland_z + cfg.water_basin_depth;
                        cell.neighbor_low_z[d] = (nb_kind == CellKind::Pit)
                            ? topo.skirt_bottom_z
                            : (nb_water
                                   ? water_bed_z
                                   : ((nb_kind == CellKind::Lowland)
                                          ? nb->top_z
                                          : ((nb_kind == CellKind::Highland && nb->top_z > cell.top_z + 0.05f)
                                                 ? nb->top_z
                                                 : topo.base_lowland_z)));
                        ++st.exposed_highland_edges;
                    }
                } else if (cell.kind == CellKind::Lowland) {
                    if (same_height) {
                        cell.same_kind_cardinal |= kDirBit[d];
                    } else if ((nb_kind == CellKind::Lowland || nb_kind == CellKind::Highland) &&
                               !cell.is_dynamic_block && !nb_dynamic &&
                               nb->top_z > cell.top_z + 0.05f) {
                        // Neighbor solid tile sits strictly below this lowland tile (e.g. tile_trench or
                        // elevated tile_stairs/tile_passable_wall): record exposed riser edge so BuildLowlandCell seals it.
                        cell.exposed_edge_mask |= kDirBit[d];
                        cell.neighbor_low_z[d] = nb->top_z;
                    }
                    // Cast Contact AO only when an adjacent solid cell rises strictly above this lowland
                    // (prevents bogus shadow strips on flush tile_passable_wall next to tile_wall, while
                    // adding real step/cliff-base AO beside elevated tile_stairs / tile_passable_wall).
                    if (nb && !nb_dynamic &&
                        (nb_kind == CellKind::Highland || nb_kind == CellKind::Lowland) &&
                        nb->top_z < cell.top_z - 0.12f) {
                        cell.ao_edge_mask |= kDirBit[d];
                        ++st.ao_edges;
                    }
                }
            }

            // Diagonal neighbor masks (used for seamless highland concave/convex corners & lowland corner AO).
            for (int d = 0; d < 4; ++d) {
                const int nr = r + kDiagDr[d];
                const int nc = c + kDiagDc[d];
                const CellTopology* nb = in_bounds(nr, nc) ? &topo.cells[idx(nr, nc)] : nullptr;
                const CellKind nb_kind = nb ? nb->kind : CellKind::Void;
                const bool nb_dynamic = nb ? nb->is_dynamic_block : false;
                const bool same_height = nb && (nb_kind == cell.kind) &&
                                         !cell.is_dynamic_block && !nb_dynamic &&
                                         (std::fabs(nb->top_z - cell.top_z) < 0.08f);
                const bool diag_flush_elev_low =
                    nb && (cell.kind == CellKind::Highland) && (nb_kind == CellKind::Lowland) &&
                    !cell.is_dynamic_block && !nb_dynamic &&
                    (nb->top_z <= cell.top_z + cfg.bevel_drop + 0.005f) &&
                    (std::fabs(nb->top_z - cell.top_z) < 0.08f);

                if (cell.kind == CellKind::Highland && (same_height || diag_flush_elev_low) && cfg.merge_highlands) {
                    cell.same_kind_diag |= kDiagBit[d];
                }
                if (cell.kind == CellKind::Lowland && nb && !nb_dynamic &&
                    (nb_kind == CellKind::Highland || nb_kind == CellKind::Lowland) &&
                    nb->top_z < cell.top_z - 0.12f) {
                    // Only cast a radial corner AO quad when NEITHER adjacent cardinal edge already has an AO strip.
                    static constexpr std::uint8_t kAdjA[4] = {kDirN, kDirS, kDirS, kDirN};
                    static constexpr std::uint8_t kAdjB[4] = {kDirE, kDirE, kDirW, kDirW};
                    if ((cell.ao_edge_mask & (kAdjA[d] | kAdjB[d])) == 0) {
                        cell.ao_corner_mask |= kDiagBit[d];
                        ++st.ao_corners;
                    }
                }
            }
        }
    }

    return topo;
}

}  // namespace ark::engine::custom_map
