#include "tile_mutator.h"

#include "custom_map_util.h"
#include "map_geometry.h"
#include "tile_styling.h"
#include "unity_graphics.h"
#include "../il2cpp_helpers.h"
#include "../native_bindings.h"
#include "../unity_helpers.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <unordered_map>

namespace ark::engine::custom_map {
namespace {

using il2cpp::Object;
using il2cpp::Runtime;
using native::Color32;
using native::GridPosition;
using native::MethodId;
using native::Vector3;

void EmitWall(MeshData& m,
              float x0, float y0, float x1, float y1,
              float z_top, float z_bot,
              Vector3 n,
              float uv_s, float top_shade, float bot_shade) {
    if (z_bot <= z_top + 1e-4f) return;
    const Color32 ct = MakeGray(top_shade);
    const Color32 cb = MakeGray(bot_shade);
    EmitQuad(m,
             {x0, y0, z_top}, {x1, y1, z_top}, {x1, y1, z_bot}, {x0, y0, z_bot},
             {0.0f, 0.0f}, {uv_s, 0.0f}, {uv_s, (z_bot - z_top) * uv_s}, {0.0f, (z_bot - z_top) * uv_s},
             ct, ct, cb, cb, n);
}

MeshData BuildSingleCellMesh(const CellTopology& cell,
                             const MapTopology& topo,
                             const CustomMapConfig& cfg,
                             bool& out_is_pit,
                             bool skip_top_face = false) {
    MeshData m;
    out_is_pit = (cell.kind == CellKind::Pit);
    const float h = 0.499f;
    const float uv_s = cfg.top_uv_scale;

    if (out_is_pit) {
        const float d = cfg.pit_depth;
        const Color32 dark = MakeGray(0.24f);
        EmitQuad(m, {-h, -h, d}, {h, -h, d}, {h, h, d}, {-h, h, d},
                 {0, 0}, {uv_s, 0}, {uv_s, uv_s}, {0, uv_s},
                 dark, dark, dark, dark, {0, 0, -1});
        EmitWall(m, -h, h, h, h, 0.0f, d, {0, -1, 0}, uv_s, 0.58f, 0.24f);
        EmitWall(m, h, -h, -h, -h, 0.0f, d, {0, 1, 0}, uv_s, 0.62f, 0.24f);
        EmitWall(m, h, h, h, -h, 0.0f, d, {-1, 0, 0}, uv_s, 0.54f, 0.24f);
        EmitWall(m, -h, -h, -h, h, 0.0f, d, {1, 0, 0}, uv_s, 0.54f, 0.24f);
        return m;
    }

    const bool is_high = (cell.kind == CellKind::Highland);
    const float b = is_high ? (std::min)(cfg.bevel_width, 0.11f) : 0.0f;
    const float z_lip = is_high ? cfg.bevel_drop : 0.0f;
    const float depth = is_high
        ? (std::max)(0.45f, (topo.base_lowland_z - cell.top_z) + 0.15f)
        : (std::max)(0.25f, (std::min)(cfg.skirt_depth, 0.45f));

    const float shade = cell.is_forbidden ? cfg.forbidden_shade
                      : (cell.is_floor ? cfg.floor_shade : 1.0f);
    const Color32 c_top = MakeGray(shade);
    const Color32 c_lip = MakeGray(shade * 0.86f);

    if (!skip_top_face) {
        if (is_high && b > 0.005f) {
            const float gx[4] = {-h, -h + b, h - b, h};
            const float gy[4] = {-h, -h + b, h - b, h};
            for (int j = 0; j < 3; ++j) {
                for (int i = 0; i < 3; ++i) {
                    auto cz = [&](int ci, int cj) {
                        return (ci == 0 || ci == 3 || cj == 0 || cj == 3) ? z_lip : 0.0f;
                    };
                    auto cc = [&](float z) { return (z > 1e-4f) ? c_lip : c_top; };
                    const float x0 = gx[i], x1 = gx[i + 1], y0 = gy[j], y1 = gy[j + 1];
                    const float z0 = cz(i, j), z1 = cz(i + 1, j), z2 = cz(i + 1, j + 1), z3 = cz(i, j + 1);
                    EmitQuad(m,
                             {x0, y0, z0}, {x1, y0, z1}, {x1, y1, z2}, {x0, y1, z3},
                             {(x0 + h) * uv_s, (y0 + h) * uv_s},
                             {(x1 + h) * uv_s, (y0 + h) * uv_s},
                             {(x1 + h) * uv_s, (y1 + h) * uv_s},
                             {(x0 + h) * uv_s, (y1 + h) * uv_s},
                             cc(z0), cc(z1), cc(z2), cc(z3),
                             {0, 0, -1});
                }
            }
        } else {
            EmitQuad(m, {-h, -h, 0.0f}, {h, -h, 0.0f}, {h, h, 0.0f}, {-h, h, 0.0f},
                     {0, 0}, {uv_s, 0}, {uv_s, uv_s}, {0, uv_s},
                     c_top, c_top, c_top, c_top, {0, 0, -1});
        }
    }

    const float bot_s = shade * cfg.cliff_bottom_shade;
    EmitWall(m, -h, h, h, h, z_lip, depth, {0, 1, 0}, cfg.cliff_uv_scale, shade * 0.86f, bot_s * 0.86f);
    EmitWall(m, h, -h, -h, -h, z_lip, depth, {0, -1, 0}, cfg.cliff_uv_scale, shade * 1.02f, bot_s * 1.02f);
    EmitWall(m, h, h, h, -h, z_lip, depth, {1, 0, 0}, cfg.cliff_uv_scale, shade * 0.94f, bot_s * 0.94f);
    EmitWall(m, -h, -h, -h, h, z_lip, depth, {-1, 0, 0}, cfg.cliff_uv_scale, shade * 0.90f, bot_s * 0.90f);
    return m;
}

struct CanonicalTileDefaults {
    std::int32_t height_type = 0;     // 0=LOWLAND, 1=HIGHLAND
    std::int32_t buildable_type = 1;  // 0=NONE, 1=MELEE, 2=RANGED, 3=ALL
    std::int32_t passable_mask = 3;   // 0=NONE, 2=FLY_ONLY, 3=ALL
    std::vector<std::pair<std::string_view, float>> default_bb;
};

const CanonicalTileDefaults& LookupCanonicalTileDefaults(std::string_view key) noexcept {
    static const CanonicalTileDefaults kRoad{0, 1, 3, {}};
    static const std::unordered_map<std::string_view, CanonicalTileDefaults> kMap = {
        {"tile_road",      {0, 1, 3, {}}},
        {"tile_floor",     {0, 0, 3, {}}},
        {"tile_wall",      {1, 2, 2, {}}},
        {"tile_forbidden", {1, 0, 2, {}}},
        {"tile_hole",      {0, 0, 3, {}}},
        {"tile_healing",   {0, 1, 3, {{"HP_RECOVERY_PER_SEC_BY_MAX_HP_RATIO", 0.03f}}}},
        {"tile_infection", {0, 0, 3, {{"damage", 100.0f}, {"atk", 0.5f}, {"attack_speed", 50.0f}, {"duration", 300.0f}}}},
        {"tile_defup",     {0, 1, 3, {{"def", 200.0f}}}},
        {"tile_defbreak",  {0, 1, 3, {{"def", 0.5f}}}},
        {"tile_corrosion", {0, 1, 3, {{"def", 0.5f}}}},
        {"tile_volcano",   {0, 1, 3, {{"damage", 800.0f}, {"cd_min", 10.0f}, {"cd_max", 15.0f}}}},
        {"tile_volspread", {0, 0, 3, {{"damage", 400.0f}, {"cd_min", 8.0f}, {"cd_max", 12.0f}}}},
        {"tile_telin",     {0, 0, 3, {}}},
        {"tile_telout",    {0, 0, 3, {}}},
        {"tile_deepwater", {0, 0, 2, {}}},
        {"tile_xbdpsea",   {0, 3, 3, {}}},
    };
    if (const auto it = kMap.find(key); it != kMap.end()) return it->second;
    return kRoad;
}

std::string ReadUnitId(Runtime& rt, Object* unit) {
    if (!unit) return {};
    if (const auto* get_data = rt.TryFindMethod(unit, "get_data", 0)) {
        if (Object* d = rt.Call(unit, get_data)) {
            auto* dcls = rt.GetObjectClass(d);
            if (rt.HasField(dcls, "key")) {
                const std::string k = ReadStrOr(rt, rt.GetFieldValue(d, "key"));
                if (!k.empty()) return k;
            }
            if (rt.HasField(dcls, "characterKey")) {
                const std::string id = ReadStrOr(rt, rt.GetFieldValue(d, "characterKey"));
                if (!id.empty()) return id;
            }
        }
    }
    if (const auto* get_id = rt.TryFindMethod(unit, "get_id", 0)) {
        return ReadStrOr(rt, rt.Call(unit, get_id));
    }
    return {};
}

bool MatchesNameFilter(const std::string& id, const std::string& filter) noexcept {
    if (filter.empty()) return false;
    return id == filter || id.find(filter) != std::string::npos;
}

bool MatchesAnyFilter(const std::string& id, const std::vector<std::string>& list) noexcept {
    for (const auto& f : list) {
        if (MatchesNameFilter(id, f)) return true;
    }
    return false;
}

void ToggleDontUnloadFlag(Runtime& rt, Object* obj, bool enable) {
    if (!ark::unity::IsAlive(rt, obj)) return;
    if (const auto* get_hf = rt.TryFindMethod(obj, "get_hideFlags", 0)) {
        const std::int32_t hf = UnboxOr<std::int32_t>(rt, rt.Call(obj, get_hf), 0);
        const std::int32_t next = enable
            ? (hf | ark::unity::kHideFlagsDontUnloadUnusedAsset)
            : (hf & ~ark::unity::kHideFlagsDontUnloadUnusedAsset);
        if (next != hf) {
            ark::unity::SetHideFlags(rt, obj, next);
        }
    }
}

void ClearMaterialRoot(Runtime* rt, il2cpp::ScopedRoot& root) noexcept {
    if (!root) return;
    if (!rt) {
        root.Detach();
        return;
    }
    try {
        if (Object* obj = root.Get()) {
            ToggleDontUnloadFlag(*rt, obj, false);
        }
    } catch (...) {}
    root.Reset();
}

void CallZeroArgIfPresent(Runtime& rt, Object* obj, const char* method_name) {
    if (!obj) return;
    if (const auto* m = rt.TryFindMethod(obj, method_name, 0)) {
        rt.Call(obj, m);
    }
}

}  // namespace

void WithdrawOrKillCharacter(Runtime& rt,
                             Object* bc,
                             Object* character,
                             OccupantMode mode,
                             float respawn_ratio) {
    if (!character || mode == OccupantMode::Keep || mode == OccupantMode::None) return;
    if (mode == OccupantMode::Kill) {
        std::int32_t reason = 2;  // Entity.FinishReason.HP_ZERO
        std::array<void*, 1> fa{&reason};
        rt.Call(character, rt.FindBoundMethod(MethodId::EntityFinishMe), fa);
        return;
    }

    std::uint32_t card_uid = 0;
    std::int32_t player_side = 0;
    if (rt.HasField(rt.GetObjectClass(character), "<cardUid>k__BackingField")) {
        card_uid = rt.GetField<std::uint32_t>(character, "<cardUid>k__BackingField");
    }
    if (const auto* get_ps = rt.TryFindMethod(character, "get_playerSide", 0)) {
        player_side = UnboxOr<std::int32_t>(rt, rt.Call(character, get_ps), 0);
    }

    std::int32_t reason = 4;  // Entity.FinishReason.WITHDRAW
    std::array<void*, 1> fa{&reason};
    rt.Call(character, rt.FindBoundMethod(MethodId::EntityFinishMe), fa);

    if (bc && card_uid != 0 && respawn_ratio < 0.999f) {
        std::array<void*, 1> da{&player_side};
        if (Object* deck = rt.Call(bc, rt.FindBoundMethod(MethodId::GetSideDeck), da)) {
            if (const auto* find_card = rt.TryFindMethod(deck, "FindCard", 1)) {
                std::array<void*, 1> ca{&card_uid};
                if (Object* card = rt.Call(deck, find_card, ca)) {
                    if (rt.HasField(rt.GetObjectClass(card), "m_respawnTimer")) {
                        if (Object* timer = rt.GetFieldValue(card, "m_respawnTimer")) {
                            const auto* get_pt = rt.TryFindMethod(timer, "get_periodTime", 0);
                            const auto* set_rem = rt.TryFindMethod(timer, "SetRemainingTime", 1);
                            if (get_pt && set_rem) {
                                const FP period = UnboxOr<FP>(rt, rt.Call(timer, get_pt), FP{0});
                                if (period.raw > 0) {
                                    const float r = (std::max)(0.0f, (std::min)(1.0f, respawn_ratio));
                                    FP scaled{static_cast<std::int64_t>(std::llround(
                                        static_cast<double>(period.raw) * static_cast<double>(r)))};
                                    std::array<void*, 1> sa{&scaled};
                                    rt.Call(timer, set_rem, sa);
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

void KillEnemyUnit(Runtime& rt, Object* enemy, std::int32_t finish_reason) {
    if (!enemy) return;
    std::int32_t r = finish_reason;
    std::array<void*, 1> fa{&r};
    rt.Call(enemy, rt.FindBoundMethod(MethodId::EntityFinishMe), fa);
}

std::vector<std::pair<std::int32_t, std::int32_t>> ResolveRegionCells(
    const RegionSpec& region,
    const MapGridSnapshot& grid) {
    std::set<std::pair<std::int32_t, std::int32_t>> included;
    if (grid.width <= 0 || grid.height <= 0) return {};

    auto in_bounds = [&](std::int32_t r, std::int32_t c) {
        return r >= 0 && r < grid.height && c >= 0 && c < grid.width;
    };

    for (const auto& rc : region.rects) {
        const std::int32_t r0 = (std::max)(0, (std::min)(rc[0], rc[2]));
        const std::int32_t r1 = (std::min)(grid.height - 1, (std::max)(rc[0], rc[2]));
        const std::int32_t c0 = (std::max)(0, (std::min)(rc[1], rc[3]));
        const std::int32_t c1 = (std::min)(grid.width - 1, (std::max)(rc[1], rc[3]));
        for (std::int32_t r = r0; r <= r1; ++r) {
            for (std::int32_t c = c0; c <= c1; ++c) {
                included.emplace(r, c);
            }
        }
    }
    for (const auto& [r, c] : region.tiles) {
        if (in_bounds(r, c)) included.emplace(r, c);
    }
    if (!region.tags.empty()) {
        for (const auto& cell : grid.cells) {
            for (const auto& tag : region.tags) {
                if (cell.tile_key == tag) {
                    included.emplace(cell.row, cell.col);
                    break;
                }
            }
        }
    }
    for (const auto& rc : region.exclude_rects) {
        const std::int32_t r0 = (std::min)(rc[0], rc[2]);
        const std::int32_t r1 = (std::max)(rc[0], rc[2]);
        const std::int32_t c0 = (std::min)(rc[1], rc[3]);
        const std::int32_t c1 = (std::max)(rc[1], rc[3]);
        for (std::int32_t r = r0; r <= r1; ++r) {
            for (std::int32_t c = c0; c <= c1; ++c) {
                included.erase({r, c});
            }
        }
    }
    for (const auto& [r, c] : region.exclude_tiles) {
        included.erase({r, c});
    }

    return std::vector<std::pair<std::int32_t, std::int32_t>>(included.begin(), included.end());
}

std::set<std::pair<std::int32_t, std::int32_t>> CollectMutableCells(
    const CustomMapConfig& cfg,
    const MapGridSnapshot& grid) {
    std::set<std::pair<std::int32_t, std::int32_t>> out;
    for (const auto& [name, reg] : cfg.regions) {
        (void)name;
        for (const auto& rc : ResolveRegionCells(reg, grid)) {
            out.insert(rc);
        }
    }
    for (const auto& rule : cfg.director) {
        for (const auto& act : rule.actions) {
            if (act.kind != ActionKind::TileSetState && act.kind != ActionKind::TileSetTileType) {
                continue;
            }
            if (act.has_inline_region) {
                for (const auto& rc : ResolveRegionCells(act.inline_region, grid)) {
                    out.insert(rc);
                }
            }
        }
    }
    return out;
}

void TileMutator::Clear(Runtime* rt) noexcept {
    if (!rt) {
        for (auto& [rc, rec] : cells_) {
            (void)rc;
            rec.go.Detach();
        }
        for (auto& [nm, vl] : visual_layers_) {
            (void)nm;
            vl.root.Detach();
        }
        for (auto& da : active_dissolves_) {
            da.go.Detach();
        }
        mutable_root_tf_.Detach();
    } else {
        mutable_root_tf_.Reset();
    }
    cells_.clear();
    visual_layers_.clear();
    active_dissolves_.clear();

    ClearMaterialRoot(rt, mat_high_top_);
    ClearMaterialRoot(rt, mat_high_forb_);
    ClearMaterialRoot(rt, mat_low_road_);
    ClearMaterialRoot(rt, mat_low_floor_);
    ClearMaterialRoot(rt, mat_pit_);
    ClearMaterialRoot(rt, host_primary_mat_);
    ClearMaterialRoot(rt, host_atlas_tex_);
    assets_ = nullptr;
    grid_ = {};
    topo_ = {};
    stats_ = {};
}

Object* TileMutator::BuildCellVisualGo(Runtime& rt,
                                       Object* tile,
                                       Object* parent_tf,
                                       std::int32_t r,
                                       std::int32_t c,
                                       const TileInputCell& in,
                                       const CellTopology& cell,
                                       const CustomMapConfig& cfg,
                                       bool skip_procedural_body,
                                       bool use_styled_override,
                                       std::int32_t* out_verts,
                                       std::int32_t* out_tris,
                                       bool skip_top_face) {
    const std::string name = "__MutableTile_" + std::to_string(r) + "_" + std::to_string(c);
    Object* cell_go = CreateGameObject(rt, name, parent_tf);
    Object* cell_tf = rt.Call(cell_go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    Vector3 wpos{in.world_x, in.world_y, cell.top_z};
    std::array<void*, 1> pa{&wpos};
    rt.Call(cell_tf, rt.FindBoundMethod(MethodId::TransformSetPosition), pa);

    if (skip_procedural_body) {
        return cell_go;
    }

    if (use_styled_override && assets_ != nullptr) {
        const auto resolved = ResolveTileStyleForCell(in, cfg);
        if (resolved.mesh != nullptr) {
            Object* hmat = host_primary_mat_.Get();
            Object* hatlas = host_atlas_tex_.Get();
            const bool attach_hl = (cell.kind != CellKind::Pit) && cfg.enable_native_tile_highlights && cell.is_deployable;
            if (assets_->SpawnTilePad(rt, tile, cell_tf, *resolved.mesh, hmat, hatlas, cfg.albedo_gain,
                                      r, c, in.world_x, in.world_y, cell.top_z, topo_.base_lowland_z,
                                      attach_hl, resolved.rotation_deg, nullptr, false, !attach_hl)) {
                return cell_go;
            }
        }
    }

    bool is_pit = false;
    const MeshData md = BuildSingleCellMesh(cell, topo_, cfg, is_pit, skip_top_face);
    if (out_verts) *out_verts += static_cast<std::int32_t>(md.positions.size());
    if (out_tris) *out_tris += static_cast<std::int32_t>(md.triangles.size() / 3);

    auto alive_root = [&](const il2cpp::ScopedRoot& h) -> Object* {
        Object* o = h.Get();
        return ark::unity::IsAlive(rt, o) ? o : nullptr;
    };

    Object* mat = nullptr;
    if (is_pit) {
        mat = alive_root(mat_pit_);
    } else if (cell.kind == CellKind::Highland) {
        mat = cell.is_forbidden ? alive_root(mat_high_forb_) : alive_root(mat_high_top_);
        if (!mat) mat = alive_root(mat_high_top_);
    } else {
        mat = cell.is_floor ? alive_root(mat_low_floor_) : alive_root(mat_low_road_);
        if (!mat) mat = alive_root(mat_low_road_);
    }
    if (!mat) mat = alive_root(mat_low_road_);
    if (!mat) mat = alive_root(mat_high_top_);
    if (!mat) mat = alive_root(host_primary_mat_);

    if (!md.Empty() && mat) {
        const bool cast_sh = (cell.kind == CellKind::Highland);
        bool mounted = false;
        if (!skip_top_face && tile && cfg.enable_native_tile_highlights && !is_pit && cell.kind != CellKind::Void) {
            DeployableTileSurface surf;
            surf.row = r;
            surf.col = c;
            surf.world_x = in.world_x;
            surf.world_y = in.world_y;
            surf.top_z = cell.top_z;
            surf.is_highland = (cell.kind == CellKind::Highland);
            surf.is_deployable = cell.is_deployable;
            surf.is_forbidden = cell.is_forbidden;
            surf.is_floor = cell.is_floor;
            surf.mesh = md;
            mounted = SpawnNativeHighlightableTile(rt, tile, cell_tf, surf, mat, cast_sh, cell.is_deployable);
        }
        if (!mounted) {
            Object* mesh = CreateUnityMesh(rt, name + "_Mesh", md);
            SpawnMeshObject(rt, skip_top_face ? (name + "_Walls") : (name + "_Body"),
                            cell_tf, mesh, mat, cast_sh, true);
        }
    }

    return cell_go;
}

void TileMutator::Initialize(Runtime& rt,
                             Object* map,
                             Object* root_tf,
                             const MapGridSnapshot& grid,
                             const MapTopology& topo,
                             const CustomMapConfig& cfg,
                             const HarvestedScene& scene,
                             const MutableCellMaterials& mats,
                             MapAssetLibrary& assets,
                             const std::set<std::pair<std::int32_t, std::int32_t>>& mutable_cells,
                             std::int32_t& io_verts,
                             std::int32_t& io_tris,
                             const std::vector<bool>* styled_skip_top,
                             const std::vector<bool>* styled_skip_whole) {
    Clear(&rt);
    grid_ = grid;
    topo_ = topo;
    if (!map || !root_tf) return;

    auto root_mat = [&](il2cpp::ScopedRoot& dst, Object* m) {
        if (!ark::unity::IsAlive(rt, m)) return;
        ToggleDontUnloadFlag(rt, m, true);
        dst.Reset(rt, m);
    };
    root_mat(mat_high_top_, mats.highland_top);
    root_mat(mat_high_forb_, mats.highland_forbidden);
    root_mat(mat_low_road_, mats.lowland_road);
    root_mat(mat_low_floor_, mats.lowland_floor);
    root_mat(mat_pit_, mats.pit);
    root_mat(host_primary_mat_, scene.host_primary_mat);
    root_mat(host_atlas_tex_, scene.host_atlas_tex);
    assets_ = &assets;

    Object* mut_root = CreateGameObject(rt, "__MutableTiles", root_tf);
    Object* mut_tf = rt.Call(mut_root, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    mutable_root_tf_.Reset(rt, mut_tf);

    const auto* get_tile = rt.FindBoundMethod(MethodId::MapGetTile);

    for (const auto& [r, c] : mutable_cells) {
        if (r < 0 || r >= grid_.height || c < 0 || c >= grid_.width) continue;
        const std::size_t idx = static_cast<std::size_t>(r * grid_.width + c);
        if (idx >= grid_.cells.size() || idx >= topo_.cells.size()) continue;
        const auto& in = grid_.cells[idx];
        const auto& cell = topo_.cells[idx];
        if (cell.is_dynamic_block || (cfg.enable_water_system && cell.is_water)) continue;

        std::int32_t rr = r, cc = c;
        std::array<void*, 2> ta{&rr, &cc};
        Object* tile = rt.Call(map, get_tile, ta);

        MutableCellRecord rec;
        rec.initial_tile_key = in.tile_key;
        rec.initial_height_type = in.height_type;
        if (tile && rt.HasField(rt.GetObjectClass(tile), "m_cachedOptions")) {
            rec.initial_options = rt.GetField<TileOptions>(tile, "m_cachedOptions");
        } else {
            rec.initial_options.buildable_type = in.buildable_type;
            rec.initial_options.passable_mask = in.passable_mask;
            rec.initial_options.height_type = in.height_type;
        }

        const bool has_whole_style = styled_skip_whole && idx < styled_skip_whole->size() && (*styled_skip_whole)[idx];
        const bool has_top_style = styled_skip_top && idx < styled_skip_top->size() && (*styled_skip_top)[idx];
        bool has_full_body_highland_pad = false;
        if (has_top_style && cell.kind == CellKind::Highland && !has_whole_style) {
            const auto resolved = ResolveTileStyleForCell(in, cfg);
            if (resolved.mesh != nullptr) {
                if (const LoadedMeshAsset* pad_asset = assets.LoadMesh(
                        rt, resolved.mesh->mesh_path, resolved.mesh->bundle_path, resolved.mesh->asset_name);
                    pad_asset && pad_asset->unity_mesh &&
                    (pad_asset->size[2] * resolved.mesh->z_scale) >= 0.30f) {
                    has_full_body_highland_pad = true;
                }
            }
        }
        const bool skip_body = has_whole_style || has_full_body_highland_pad ||
                               (has_top_style && cell.kind != CellKind::Highland);
        const bool skip_top = has_top_style && cell.kind == CellKind::Highland && !has_full_body_highland_pad;
        if (Object* cgo = BuildCellVisualGo(rt, tile, mut_tf, r, c, in, cell, cfg, skip_body, false, &io_verts, &io_tris, skip_top)) {
            rec.go.Reset(rt, cgo);
        }
        cells_.emplace(std::make_pair(r, c), std::move(rec));
        ++stats_.mutable_cells_initialized;
    }

    if (!cfg.visual_layers.empty()) {
        Object* vl_root = CreateGameObject(rt, "__VisualLayers", root_tf);
        Object* vl_root_tf = rt.Call(vl_root, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
        const auto* set_active = rt.FindBoundMethod(MethodId::GameObjectSetActive);

        for (const auto& vl : cfg.visual_layers) {
            if (vl.name.empty()) continue;
            Object* lgo = CreateGameObject(rt, "__VisualLayer_" + vl.name, vl_root_tf);
            Object* ltf = rt.Call(lgo, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
            for (const auto& prop : vl.props) {
                Object* mr = nullptr;
                assets.SpawnProp(rt, ltf, prop, scene.host_primary_mat, scene.host_atlas_tex,
                                 cfg.albedo_gain, grid_, topo_, &mr);
            }
            for (const auto& ov : vl.tile_overrides) {
                if (ov.row < 0 || ov.row >= grid_.height || ov.col < 0 || ov.col >= grid_.width) continue;
                const std::size_t idx = static_cast<std::size_t>(ov.row * grid_.width + ov.col);
                const auto& in = grid_.cells[idx];
                const auto& cell = topo_.cells[idx];
                if (ov.style.mesh.has_value()) {
                    assets.SpawnTilePad(rt, nullptr, ltf, *ov.style.mesh,
                                        scene.host_primary_mat, scene.host_atlas_tex, cfg.albedo_gain,
                                        ov.row, ov.col, in.world_x, in.world_y, cell.top_z,
                                        topo_.base_lowland_z, false, ov.style.rotation_deg, nullptr, false);
                } else if (ov.style.overlay_mesh.has_value()) {
                    assets.SpawnTilePad(rt, nullptr, ltf, *ov.style.overlay_mesh,
                                        scene.host_primary_mat, scene.host_atlas_tex, cfg.albedo_gain,
                                        ov.row, ov.col, in.world_x, in.world_y, cell.top_z - 0.01f,
                                        topo_.base_lowland_z, false, ov.style.rotation_deg, nullptr, false);
                }
            }
            bool vis = vl.initial_visible;
            std::array<void*, 1> va{&vis};
            rt.Call(lgo, set_active, va);

            VisualLayerRecord rec;
            rec.root.Reset(rt, lgo);
            rec.visible = vl.initial_visible;
            visual_layers_.emplace(vl.name, std::move(rec));
            ++stats_.visual_layers_initialized;
        }
    }
}

std::map<std::pair<std::int32_t, std::int32_t>, Object*> TileMutator::CellTransformMap(
    Runtime& rt) const {
    std::map<std::pair<std::int32_t, std::int32_t>, Object*> out;
    const auto* get_tf = rt.FindBoundMethod(MethodId::GameObjectGetTransform);
    for (const auto& [rc, rec] : cells_) {
        if (Object* go = rec.go.Get()) {
            if (Object* tf = rt.Call(go, get_tf)) {
                out.emplace(rc, tf);
            }
        }
    }
    return out;
}

void TileMutator::SetTileColliderEnabled(Runtime& rt, Object* tile, bool enabled) {
    if (!tile) return;
    auto* col_cls = rt.TryFindClass("UnityEngine", "Collider", "UnityEngine.PhysicsModule");
    if (!col_cls) return;
    const auto* set_en = rt.TryFindMethod(col_cls, "set_enabled", 1);
    if (!set_en) return;
    Object* tgo = rt.Call(tile, "get_gameObject");
    if (!tgo) return;
    Object* col_t = rt.ClassTypeObject(col_cls);
    bool inc = true;
    std::array<void*, 2> ca{col_t, &inc};
    if (Object* arr = rt.Call(tgo, rt.FindBoundMethod(MethodId::GameObjectGetComponentsInChildren), ca)) {
        const std::size_t n = rt.ArrayLength(arr);
        for (std::size_t i = 0; i < n; ++i) {
            if (Object* col = rt.ArrayGetValue(arr, i)) {
                bool en = enabled;
                std::array<void*, 1> ea{&en};
                rt.Call(col, set_en, ea);
            }
        }
    }
}

void TileMutator::EnqueueDissolve(Runtime& rt, Object* go, bool target_visible, float duration) {
    if (!go) return;
    const auto* set_active = rt.FindBoundMethod(MethodId::GameObjectSetActive);
    if (duration <= 0.01f) {
        bool vis = target_visible;
        std::array<void*, 1> va{&vis};
        rt.Call(go, set_active, va);
        if (Object* tf = rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectGetTransform))) {
            Vector3 one{1.0f, 1.0f, 1.0f};
            std::array<void*, 1> sa{&one};
            rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetLocalScale), sa);
        }
        return;
    }

    if (target_visible) {
        bool on = true;
        std::array<void*, 1> va{&on};
        rt.Call(go, set_active, va);
    }

    for (auto it = active_dissolves_.begin(); it != active_dissolves_.end();) {
        if (it->go.Get() == go) {
            it = active_dissolves_.erase(it);
        } else {
            ++it;
        }
    }

    DissolveAnim anim;
    anim.go.Reset(rt, go);
    anim.target_visible = target_visible;
    anim.elapsed = 0.0f;
    anim.duration = duration;
    active_dissolves_.push_back(std::move(anim));
}

void TileMutator::TickDissolves(Runtime& rt, float dt) {
    if (active_dissolves_.empty()) return;
    const auto* set_active = rt.FindBoundMethod(MethodId::GameObjectSetActive);
    const auto* set_scale = rt.FindBoundMethod(MethodId::TransformSetLocalScale);
    const auto* get_tf = rt.FindBoundMethod(MethodId::GameObjectGetTransform);

    for (auto it = active_dissolves_.begin(); it != active_dissolves_.end();) {
        it->elapsed += dt;
        const float t = (std::min)(1.0f, it->elapsed / (std::max)(0.01f, it->duration));
        const float vis_amt = it->target_visible ? t : (1.0f - t);

        Object* go = it->go.Get();
        if (go && ark::unity::IsAlive(rt, go)) {
            if (Object* tf = rt.Call(go, get_tf)) {
                const float sz = (std::max)(0.02f, vis_amt);
                Vector3 sc{1.0f, 1.0f, sz};
                std::array<void*, 1> sa{&sc};
                rt.Call(tf, set_scale, sa);
                if (t >= 1.0f) {
                    bool fin_vis = it->target_visible;
                    std::array<void*, 1> va{&fin_vis};
                    rt.Call(go, set_active, va);
                    Vector3 one{1.0f, 1.0f, 1.0f};
                    std::array<void*, 1> oa{&one};
                    rt.Call(tf, set_scale, oa);
                }
            }
        }
        if (t >= 1.0f || !go) {
            it = active_dissolves_.erase(it);
        } else {
            ++it;
        }
    }
}

void TileMutator::RefreshHeightfieldIfNeeded(Runtime& rt,
                                             Object* root_go,
                                             const CustomMapConfig& cfg,
                                             il2cpp::ScopedUnityObject& io_heightmap,
                                             LightingApplyResult& io_lighting_res) {
    FinalizeRealtimeShadowsAndOcclusion(
        rt, root_go, grid_, topo_, cfg, io_heightmap, io_lighting_res);
    ++stats_.heightfield_refreshes;
}

std::vector<std::pair<std::int32_t, std::int32_t>> TileMutator::ResolveActionRegion(
    const DirectorActionSpec& act,
    const CustomMapConfig& cfg) const {
    if (act.has_inline_region) {
        return ResolveRegionCells(act.inline_region, grid_);
    }
    if (!act.region_name.empty()) {
        if (const auto it = cfg.regions.find(act.region_name); it != cfg.regions.end()) {
            return ResolveRegionCells(it->second, grid_);
        }
    }
    return {};
}

bool TileMutator::ApplyTileSetState(Runtime& rt,
                                    Object* map,
                                    const DirectorActionSpec& act,
                                    const CustomMapConfig& cfg,
                                    Object* root_go,
                                    il2cpp::ScopedUnityObject& io_heightmap,
                                    LightingApplyResult& io_lighting_res) {
    if (!map) return false;
    const auto coords = ResolveActionRegion(act, cfg);
    if (coords.empty()) return false;

    Object* bc = GetBattleController(rt);
    const auto* get_tile = rt.FindBoundMethod(MethodId::MapGetTile);
    const auto* rewrite_opts = rt.FindBoundMethod(MethodId::TileRewriteOptions);
    const auto* update_pass = rt.FindBoundMethod(MethodId::MapUpdatePassableMap);

    CallZeroArgIfPresent(rt, map, "BeginBatchTileUpdate");

    bool height_visual_changed = false;

    for (const auto& [r, c] : coords) {
        std::int32_t rr = r, cc = c;
        std::array<void*, 2> ta{&rr, &cc};
        Object* tile = rt.Call(map, get_tile, ta);
        if (!tile) continue;

        if (act.occupants_mode != OccupantMode::Keep && act.occupants_mode != OccupantMode::None) {
            if (const auto* get_ch = rt.TryFindMethod(tile, "GetCharacter", 0)) {
                if (Object* ch = rt.Call(tile, get_ch)) {
                    const std::string cid = ReadUnitId(rt, ch);
                    if (!MatchesNameFilter(cid, act.exclude_unit_path) &&
                        !MatchesAnyFilter(cid, act.exclude_traps)) {
                        WithdrawOrKillCharacter(rt, bc, ch, act.occupants_mode, act.respawn_ratio);
                    }
                }
            }
            if (act.occupants_mode == OccupantMode::Kill) {
                if (const auto* get_en = rt.TryFindMethod(tile, "GetEnemies", 0)) {
                    if (Object* elist = rt.Call(tile, get_en)) {
                        if (rt.HasField(rt.GetObjectClass(elist), "m_internalList")) {
                            if (Object* items = rt.GetFieldValue(elist, "m_internalList")) {
                                const auto ecnt = UnboxOr<std::int32_t>(rt, rt.Call(items, "get_Count"), 0);
                                std::vector<Object*> victims;
                                for (std::int32_t i = 0; i < ecnt; ++i) {
                                    std::int32_t idx = i;
                                    std::array<void*, 1> ia{&idx};
                                    Object* ptr_box = rt.Call(items, "get_Item", ia);
                                    if (!ptr_box || !rt.HasField(rt.GetObjectClass(ptr_box), "obj")) continue;
                                    Object* en = rt.GetFieldValue(ptr_box, "obj");
                                    if (!en) continue;
                                    const std::string eid = ReadUnitId(rt, en);
                                    if (!MatchesNameFilter(eid, act.exclude_unit_path)) {
                                        victims.push_back(en);
                                    }
                                }
                                for (Object* v : victims) {
                                    KillEnemyUnit(rt, v, 2);
                                }
                            }
                        }
                    }
                }
            }
        }

        auto cit = cells_.find({r, c});
        if (act.restore_initial) {
            CallZeroArgIfPresent(rt, tile, "RestoreOptions");
            if (cit != cells_.end()) {
                TileOptions orig = cit->second.initial_options;
                std::array<void*, 1> oa{&orig};
                rt.Call(tile, rewrite_opts, oa);
            }
        } else if (rt.HasField(rt.GetObjectClass(tile), "m_cachedOptions")) {
            TileOptions opts = rt.GetField<TileOptions>(tile, "m_cachedOptions");
            if (act.has_buildable) opts.buildable_type = act.buildable_type;
            if (act.has_passable) {
                opts.passable_mask = act.passable ? 3 : 2;
                if (!act.passable && opts.buildable_type == 0) {
                    opts.passable_mask = 0;
                }
            }
            std::array<void*, 1> oa{&opts};
            rt.Call(tile, rewrite_opts, oa);
        }
        {
            std::array<void*, 1> pa{tile};
            rt.Call(map, update_pass, pa);
        }

        if (act.restore_initial && !act.has_block_input) {
            SetTileColliderEnabled(rt, tile, true);
        } else if (act.has_block_input) {
            SetTileColliderEnabled(rt, tile, !act.block_input);
        }

        if (act.has_visible && cit != cells_.end()) {
            const bool want_vis = act.visible;
            if (cit->second.visible != want_vis) {
                cit->second.visible = want_vis;
                height_visual_changed = true;
            }
            if (Object* cgo = cit->second.go.Get()) {
                const float dur = (act.transition_kind == TransitionKind::Dissolve) ? act.transition_duration : 0.0f;
                EnqueueDissolve(rt, cgo, want_vis, dur);
            }
            if (rt.HasField(rt.GetObjectClass(tile), "_graphic")) {
                if (Object* g = rt.GetFieldValue(tile, "_graphic")) {
                    bool prohibit = !want_vis;
                    std::array<void*, 1> pha{&prohibit};
                    rt.Call(g, rt.FindBoundMethod(MethodId::TileGraphicSetProhibitHighlight), pha);
                }
            }
            const std::size_t idx = static_cast<std::size_t>(r * grid_.width + c);
            if (idx < topo_.cells.size()) {
                if (!want_vis) {
                    topo_.cells[idx].kind = CellKind::Void;
                } else {
                    topo_.cells[idx].kind = (cit->second.initial_height_type == 1)
                        ? CellKind::Highland
                        : ((cit->second.initial_tile_key == "tile_hole") ? CellKind::Pit : CellKind::Lowland);
                }
            }
        }
        ++stats_.tile_state_changes;
    }

    if (const auto* acc_m = rt.TryFindMethod(map, "AccumulateDirtyRoutes", 1)) {
        std::int32_t all_mask = 3;
        std::array<void*, 1> ma{&all_mask};
        rt.Call(map, acc_m, ma);
    }
    CallZeroArgIfPresent(rt, map, "EndBatchTileUpdate");
    if (const auto* set_bd = rt.TryFindMethod(map, "SetBuildableDirty", 1)) {
        bool dirty = true;
        std::array<void*, 1> da{&dirty};
        rt.Call(map, set_bd, da);
    }
    CallZeroArgIfPresent(rt, map, "UpdateAllRoutes");

    if (height_visual_changed) {
        RefreshHeightfieldIfNeeded(rt, root_go, cfg, io_heightmap, io_lighting_res);
    }
    return true;
}

bool TileMutator::ApplyTileSetTileType(Runtime& rt,
                                       Object* map,
                                       const DirectorActionSpec& act,
                                       const CustomMapConfig& cfg,
                                       Object* root_go,
                                       il2cpp::ScopedUnityObject& io_heightmap,
                                       LightingApplyResult& io_lighting_res) {
    if (!map || act.tile_key.empty()) return false;
    const auto coords = ResolveActionRegion(act, cfg);
    if (coords.empty()) return false;

    Object* bc = GetBattleController(rt);
    Object* factory = nullptr;
    if (bc) {
        if (const auto* get_fac = rt.TryFindMethod(bc, "get_factory", 0)) {
            factory = rt.Call(bc, get_fac);
        }
    }
    auto* map_cls = rt.GetObjectClass(map);
    Object* tiles_container = rt.HasField(map_cls, "_tilesContainer") ? rt.GetFieldValue(map, "_tilesContainer") : nullptr;
    Object* tiles2d = rt.HasField(map_cls, "_tiles") ? rt.GetFieldValue(map, "_tiles") : nullptr;
    if (!factory || !tiles_container || !tiles2d) return false;

    const auto& defaults = LookupCanonicalTileDefaults(act.tile_key);
    const std::int32_t target_ht = act.has_height_type ? act.height_type : defaults.height_type;
    const std::int32_t target_bt = act.has_buildable ? act.buildable_type : defaults.buildable_type;
    const std::int32_t target_pm = act.has_passable ? (act.passable ? 3 : 2) : defaults.passable_mask;

    const auto* get_tile = rt.FindBoundMethod(MethodId::MapGetTile);
    const auto* update_pass = rt.FindBoundMethod(MethodId::MapUpdatePassableMap);
    const auto* set_pos = rt.FindBoundMethod(MethodId::TransformSetPosition);
    const auto* set_active = rt.FindBoundMethod(MethodId::GameObjectSetActive);
    const auto* create_tile_m = rt.TryFindMethod(factory, "CreateTile", 2);
    if (!create_tile_m) return false;

    auto* tile_data_cls = rt.TryFindClass("Torappu", "TileData");
    auto* dp_cls = rt.TryFindClass("Torappu", "Blackboard+DataPair");
    const auto* dp_ctor = rt.FindBoundMethod(MethodId::ConstructBlackboardFloat);

    CallZeroArgIfPresent(rt, map, "BeginBatchTileUpdate");

    for (const auto& [r, c] : coords) {
        if (r < 0 || r >= grid_.height || c < 0 || c >= grid_.width) continue;
        const std::size_t idx = static_cast<std::size_t>(r * grid_.width + c);
        if (idx >= grid_.cells.size() || idx >= topo_.cells.size()) continue;

        std::int32_t rr = r, cc = c;
        std::array<void*, 2> ta{&rr, &cc};
        Object* old_tile = rt.Call(map, get_tile, ta);
        if (!old_tile) continue;

        std::vector<Object*> live_enemies;
        if (const auto* get_en = rt.TryFindMethod(old_tile, "GetEnemies", 0)) {
            if (Object* elist = rt.Call(old_tile, get_en)) {
                if (rt.HasField(rt.GetObjectClass(elist), "m_internalList")) {
                    if (Object* items = rt.GetFieldValue(elist, "m_internalList")) {
                        const auto ecnt = UnboxOr<std::int32_t>(rt, rt.Call(items, "get_Count"), 0);
                        for (std::int32_t i = 0; i < ecnt; ++i) {
                            std::int32_t ii = i;
                            std::array<void*, 1> ia{&ii};
                            if (Object* ptr_box = rt.Call(items, "get_Item", ia)) {
                                if (rt.HasField(rt.GetObjectClass(ptr_box), "obj")) {
                                    if (Object* en = rt.GetFieldValue(ptr_box, "obj")) {
                                        live_enemies.push_back(en);
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        Object* kept_char = nullptr;
        if (const auto* get_ch = rt.TryFindMethod(old_tile, "GetCharacter", 0)) {
            if (Object* ch = rt.Call(old_tile, get_ch)) {
                const std::string cid = ReadUnitId(rt, ch);
                const bool excluded = MatchesNameFilter(cid, act.exclude_unit_path) ||
                                      MatchesAnyFilter(cid, act.exclude_traps);
                if (!excluded && act.occupants_mode != OccupantMode::Keep && act.occupants_mode != OccupantMode::None) {
                    WithdrawOrKillCharacter(rt, bc, ch, act.occupants_mode, act.respawn_ratio);
                } else {
                    kept_char = ch;
                }
            }
        }

        if (act.occupants_mode == OccupantMode::Kill) {
            std::vector<Object*> surviving;
            for (Object* en : live_enemies) {
                const std::string eid = ReadUnitId(rt, en);
                if (!MatchesNameFilter(eid, act.exclude_unit_path)) {
                    KillEnemyUnit(rt, en, 2);
                } else {
                    surviving.push_back(en);
                }
            }
            live_enemies.swap(surviving);
        }

        Object* new_data = nullptr;
        if (rt.HasField(rt.GetObjectClass(old_tile), "m_data")) {
            if (Object* old_data = rt.GetFieldValue(old_tile, "m_data")) {
                if (const auto* clone_m = rt.TryFindMethod(old_data, "DeepClone", 0)) {
                    new_data = rt.Call(old_data, clone_m);
                }
            }
        }
        if (!new_data && tile_data_cls) {
            new_data = rt.New(tile_data_cls, true);
        }
        if (!new_data) continue;

        auto* nd_cls = rt.GetObjectClass(new_data);
        SetStr(rt, new_data, "tileKey", act.tile_key);
        rt.SetField<std::int32_t>(new_data, "heightType", target_ht);
        rt.SetField<std::int32_t>(new_data, "buildableType", target_bt);
        rt.SetField<std::int32_t>(new_data, "passableMask", target_pm);
        if (rt.HasField(nd_cls, "advancedBuildableMask")) {
            rt.SetField<std::int32_t>(new_data, "advancedBuildableMask", 1);
        }
        if (rt.HasField(nd_cls, "playerSideMask")) {
            rt.SetField<std::int32_t>(new_data, "playerSideMask", 3);
        }

        const bool has_explicit_bb = !act.tile_blackboard_floats.empty() || !act.tile_blackboard_strings.empty();
        if ((has_explicit_bb || !defaults.default_bb.empty()) && rt.HasField(nd_cls, "blackboard")) {
            Object* bb_list = rt.GetFieldValue(new_data, "blackboard");
            if (bb_list) {
                CallZeroArgIfPresent(rt, bb_list, "Clear");
            } else if (tile_data_cls) {
                if (auto* list_cls = rt.FieldClass(tile_data_cls, "blackboard")) {
                    bb_list = rt.New(list_cls, true);
                    SetRef(rt, new_data, "blackboard", bb_list);
                }
            }
            if (bb_list && dp_cls && dp_ctor) {
                const bool has_val_str = rt.HasField(dp_cls, "valueStr");
                auto add_pair = [&](std::string_view k, float v, const std::string* sv) {
                    Object* dp = rt.New(dp_cls, false);
                    Object* ks = rt.NewString(k);
                    float fv = v;
                    std::array<void*, 2> da{ks, &fv};
                    rt.Call(dp, dp_ctor, da);
                    if (sv && has_val_str) {
                        SetStr(rt, dp, "valueStr", *sv);
                    }
                    void* unboxed_dp = rt.Unbox(dp);
                    std::array<void*, 1> aa{unboxed_dp};
                    rt.Call(bb_list, "Add", aa);
                };
                if (has_explicit_bb) {
                    for (const auto& [k, v] : act.tile_blackboard_floats) add_pair(k, v, nullptr);
                    for (const auto& [k, sv] : act.tile_blackboard_strings) add_pair(k, 0.0f, &sv);
                } else {
                    for (const auto& [k, v] : defaults.default_bb) add_pair(k, v, nullptr);
                }
            }
        }

        Object* tk_str = rt.NewString(act.tile_key);
        std::array<void*, 2> ca{tk_str, tiles_container};
        Object* new_tile = rt.Call(factory, create_tile_m, ca);
        if (!new_tile) continue;

        const float new_z = (target_ht == 1) ? topo_.base_highland_z : topo_.base_lowland_z;
        auto& in = grid_.cells[idx];
        auto& cell = topo_.cells[idx];
        if (Object* ntf = rt.Call(new_tile, "get_transform")) {
            Vector3 wpos{in.world_x, in.world_y, new_z};
            std::array<void*, 1> pa{&wpos};
            rt.Call(ntf, set_pos, pa);
        }

        std::int32_t map_layer = 0;
        if (rt.HasField(rt.GetObjectClass(old_tile), "_mapLayer")) {
            map_layer = rt.GetField<std::int32_t>(old_tile, "_mapLayer");
        }
        GridPosition gpos{r, c};
        if (const auto* set_data = rt.TryFindMethod(new_tile, "SetData", 4)) {
            std::array<void*, 4> sda{new_data, &gpos, map, &map_layer};
            rt.Call(new_tile, set_data, sda);
        }
        if (const auto* init_m = rt.TryFindMethod(new_tile, "Init", 2)) {
            std::array<void*, 2> ina{new_data, &gpos};
            rt.Call(new_tile, init_m, ina);
        }
        CallZeroArgIfPresent(rt, new_tile, "_InitCollider");

        if (const auto* set_item = rt.TryFindMethod(tiles2d, "set_Item", 3)) {
            std::array<void*, 3> sia{&rr, &cc, new_tile};
            rt.Call(tiles2d, set_item, sia);
        }
        if (rt.HasField(map_cls, "m_updateableTiles")) {
            if (Object* upd_list = rt.GetFieldValue(map, "m_updateableTiles")) {
                if (const auto* rem_m = rt.TryFindMethod(upd_list, "Remove", 1)) {
                    std::array<void*, 1> ra{old_tile};
                    rt.Call(upd_list, rem_m, ra);
                }
                auto* iupd_cls = rt.TryFindClass("Torappu.Battle", "IUpdateable");
                auto* new_cls = rt.GetObjectClass(new_tile);
                if (iupd_cls && new_cls && rt.IsAssignable(iupd_cls, new_cls)) {
                    if (const auto* add_m = rt.TryFindMethod(upd_list, "Add", 1)) {
                        std::array<void*, 1> aa{new_tile};
                        rt.Call(upd_list, add_m, aa);
                    }
                }
            }
        }
        CallZeroArgIfPresent(rt, new_tile, "OnGameStart");
        CallZeroArgIfPresent(rt, new_tile, "GenerateTileEffect");

        CallZeroArgIfPresent(rt, old_tile, "ClearAllTileEffects");
        CallZeroArgIfPresent(rt, old_tile, "ClearAllGraphic");
        if (Object* ogo = rt.Call(old_tile, "get_gameObject")) {
            bool off = false;
            std::array<void*, 1> oa{&off};
            rt.Call(ogo, set_active, oa);
        }

        in.tile_key = act.tile_key;
        in.height_type = target_ht;
        in.buildable_type = target_bt;
        in.passable_mask = target_pm;
        in.world_z = new_z;

        cell.top_z = new_z;
        cell.is_deployable = (target_bt != 0);
        cell.is_forbidden = (act.tile_key == "tile_forbidden");
        cell.is_floor = (act.tile_key == "tile_floor");
        cell.kind = (act.tile_key == "tile_hole") ? CellKind::Pit
                  : ((target_ht == 1) ? CellKind::Highland : CellKind::Lowland);

        if (Object* mut_tf = mutable_root_tf_.Get()) {
            auto& rec = cells_[{r, c}];
            if (Object* old_vgo = rec.go.Get()) {
                ark::unity::DestroyImmediate(rt, old_vgo);
            }
            rec.go.Reset();
            if (Object* new_vgo = BuildCellVisualGo(rt, new_tile, mut_tf, r, c, in, cell, cfg, false, true)) {
                rec.go.Reset(rt, new_vgo);
                rec.visible = true;
                if (act.transition_kind == TransitionKind::Dissolve && act.transition_duration > 0.01f) {
                    EnqueueDissolve(rt, new_vgo, true, act.transition_duration);
                }
            }
        }

        {
            std::array<void*, 1> pa{new_tile};
            rt.Call(map, update_pass, pa);
        }

        for (Object* en : live_enemies) {
            if (const auto* upd_tile = rt.TryFindMethod(en, "UpdateCurrentTile", 1)) {
                bool force = true;
                std::array<void*, 1> ua{&force};
                rt.Call(en, upd_tile, ua);
            }
        }

        if (kept_char) {
            std::array<void*, 1> ca_ch{kept_char};
            if (const auto* clr_ch = rt.TryFindMethod(old_tile, "ClearCharacterInBuildSlots", 1)) {
                rt.Call(old_tile, clr_ch, ca_ch);
            }
            if (rt.HasField(rt.GetObjectClass(kept_char), "m_rootTile")) {
                SetRef(rt, kept_char, "m_rootTile", new_tile);
            }
            if (const auto* reg_ch = rt.TryFindMethod(new_tile, "RegisterCharacter", 1)) {
                rt.Call(new_tile, reg_ch, ca_ch);
            }
        }

        ++stats_.tile_type_mutations;
    }

    if (const auto* acc_m = rt.TryFindMethod(map, "AccumulateDirtyRoutes", 1)) {
        std::int32_t all_mask = 3;
        std::array<void*, 1> ma{&all_mask};
        rt.Call(map, acc_m, ma);
    }
    CallZeroArgIfPresent(rt, map, "EndBatchTileUpdate");
    if (const auto* set_bd = rt.TryFindMethod(map, "SetBuildableDirty", 1)) {
        bool dirty = true;
        std::array<void*, 1> da{&dirty};
        rt.Call(map, set_bd, da);
    }
    CallZeroArgIfPresent(rt, map, "UpdateAllRoutes");

    RefreshHeightfieldIfNeeded(rt, root_go, cfg, io_heightmap, io_lighting_res);
    return true;
}

bool TileMutator::ApplyVisualLayerActive(Runtime& rt,
                                         const std::string& layer_name,
                                         bool visible,
                                         TransitionKind transition,
                                         float duration) {
    const auto it = visual_layers_.find(layer_name);
    if (it == visual_layers_.end()) return false;
    Object* lgo = it->second.root.Get();
    if (!lgo) return false;
    it->second.visible = visible;
    const float dur = (transition == TransitionKind::Dissolve) ? duration : 0.0f;
    EnqueueDissolve(rt, lgo, visible, dur);
    ++stats_.visual_layer_toggles;
    return true;
}

}  // namespace ark::engine::custom_map
