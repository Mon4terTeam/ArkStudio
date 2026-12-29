#pragma once

#include "map_assets.h"
#include "map_config.h"
#include "map_lighting.h"
#include "map_topology.h"
#include "scene_harvester.h"
#include "../battle_types.h"
#include "../il2cpp.h"

#include <cstdint>
#include <map>
#include <set>
#include <string>
#include <utility>
#include <vector>

namespace ark::engine::custom_map {

struct MutableCellMaterials {
    il2cpp::Object* highland_top = nullptr;
    il2cpp::Object* highland_forbidden = nullptr;
    il2cpp::Object* lowland_road = nullptr;
    il2cpp::Object* lowland_floor = nullptr;
    il2cpp::Object* pit = nullptr;
};

struct TileMutatorStats {
    std::int32_t mutable_cells_initialized = 0;
    std::int32_t visual_layers_initialized = 0;
    std::int32_t tile_state_changes = 0;
    std::int32_t tile_type_mutations = 0;
    std::int32_t visual_layer_toggles = 0;
    std::int32_t heightfield_refreshes = 0;
};

// Shared occupant handling helper used by tile.set_state, tile.set_tile_type, and units.clear.
// Applies keep / force_withdraw (with exact Deck.Card.m_respawnTimer respawn_ratio scaling) / kill.
void WithdrawOrKillCharacter(il2cpp::Runtime& rt,
                             il2cpp::Object* bc,
                             il2cpp::Object* character,
                             OccupantMode mode,
                             float respawn_ratio);

void KillEnemyUnit(il2cpp::Runtime& rt, il2cpp::Object* enemy, std::int32_t finish_reason = 2);

// Resolves a RegionSpec into deterministically sorted in-bounds (row, col) pairs.
std::vector<std::pair<std::int32_t, std::int32_t>> ResolveRegionCells(
    const RegionSpec& region,
    const MapGridSnapshot& grid);

// Collects all cells referenced by cfg.regions or director tile.* actions so BuildMapGeometry
// emits them as per-cell mutable objects rather than static merged meshes.
std::set<std::pair<std::int32_t, std::int32_t>> CollectMutableCells(
    const CustomMapConfig& cfg,
    const MapGridSnapshot& grid);

// Owns per-cell mutable terrain GameObjects, named visual layers, 30Hz dissolve animations,
// and real vanilla BattleFactory.CreateTile runtime tile type mutation + Tier 2 heightfield refresh.
class TileMutator final {
public:
    TileMutator() = default;
    ~TileMutator() = default;

    void Clear(il2cpp::Runtime* rt) noexcept;

    void Initialize(il2cpp::Runtime& rt,
                    il2cpp::Object* map,
                    il2cpp::Object* root_tf,
                    const MapGridSnapshot& grid,
                    const MapTopology& topo,
                    const CustomMapConfig& cfg,
                    const HarvestedScene& scene,
                    const MutableCellMaterials& mats,
                    MapAssetLibrary& assets,
                    const std::set<std::pair<std::int32_t, std::int32_t>>& mutable_cells,
                    std::int32_t& io_verts,
                    std::int32_t& io_tris,
                    const std::vector<bool>* styled_skip_top = nullptr,
                    const std::vector<bool>* styled_skip_whole = nullptr);

    // Returns { (row, col) -> __MutableTile_r_c.transform } so SpawnStyledTilesAndDecals
    // parents sculpted 3D pads & decals directly under each mutable cell container.
    std::map<std::pair<std::int32_t, std::int32_t>, il2cpp::Object*> CellTransformMap(
        il2cpp::Runtime& rt) const;

    bool ApplyTileSetState(il2cpp::Runtime& rt,
                           il2cpp::Object* map,
                           const DirectorActionSpec& act,
                           const CustomMapConfig& cfg,
                           il2cpp::Object* root_go,
                           il2cpp::ScopedUnityObject& io_heightmap,
                           LightingApplyResult& io_lighting_res);

    bool ApplyTileSetTileType(il2cpp::Runtime& rt,
                              il2cpp::Object* map,
                              const DirectorActionSpec& act,
                              const CustomMapConfig& cfg,
                              il2cpp::Object* root_go,
                              il2cpp::ScopedUnityObject& io_heightmap,
                              LightingApplyResult& io_lighting_res);

    bool ApplyVisualLayerActive(il2cpp::Runtime& rt,
                                const std::string& layer_name,
                                bool visible,
                                TransitionKind transition,
                                float duration);

    // Advances deterministic 30Hz dissolve transitions (dt = 1/30 s).
    void TickDissolves(il2cpp::Runtime& rt, float dt);

    std::vector<std::pair<std::int32_t, std::int32_t>> ResolveActionRegion(
        const DirectorActionSpec& act,
        const CustomMapConfig& cfg) const;

    const MapGridSnapshot& LiveGrid() const noexcept { return grid_; }
    const MapTopology& LiveTopo() const noexcept { return topo_; }
    const TileMutatorStats& Stats() const noexcept { return stats_; }

private:
    struct MutableCellRecord {
        il2cpp::ScopedRoot go;  // __MutableTile_r_c (child of __CustomMapRoot)
        std::string initial_tile_key;
        std::int32_t initial_height_type = 0;
        TileOptions initial_options{};
        bool visible = true;
    };

    struct VisualLayerRecord {
        il2cpp::ScopedRoot root;  // child of __CustomMapRoot
        bool visible = true;
    };

    struct DissolveAnim {
        il2cpp::ScopedRoot go;
        bool target_visible = true;
        float elapsed = 0.0f;
        float duration = 0.5f;
    };

    il2cpp::Object* BuildCellVisualGo(il2cpp::Runtime& rt,
                                      il2cpp::Object* tile,
                                      il2cpp::Object* parent_tf,
                                      std::int32_t r,
                                      std::int32_t c,
                                      const TileInputCell& in,
                                      const CellTopology& cell,
                                      const CustomMapConfig& cfg,
                                      bool skip_procedural_body = false,
                                      bool use_styled_override = false,
                                      std::int32_t* out_verts = nullptr,
                                      std::int32_t* out_tris = nullptr,
                                      bool skip_top_face = false);

    void SetTileColliderEnabled(il2cpp::Runtime& rt, il2cpp::Object* tile, bool enabled);
    void EnqueueDissolve(il2cpp::Runtime& rt, il2cpp::Object* go, bool target_visible, float duration);
    void RefreshHeightfieldIfNeeded(il2cpp::Runtime& rt,
                                    il2cpp::Object* root_go,
                                    const CustomMapConfig& cfg,
                                    il2cpp::ScopedUnityObject& io_heightmap,
                                    LightingApplyResult& io_lighting_res);

    MapGridSnapshot grid_;
    MapTopology topo_;
    il2cpp::ScopedRoot mutable_root_tf_;
    il2cpp::ScopedRoot mat_high_top_;
    il2cpp::ScopedRoot mat_high_forb_;
    il2cpp::ScopedRoot mat_low_road_;
    il2cpp::ScopedRoot mat_low_floor_;
    il2cpp::ScopedRoot mat_pit_;
    il2cpp::ScopedRoot host_primary_mat_;
    il2cpp::ScopedRoot host_atlas_tex_;
    MapAssetLibrary* assets_ = nullptr;

    std::map<std::pair<std::int32_t, std::int32_t>, MutableCellRecord> cells_;
    std::map<std::string, VisualLayerRecord> visual_layers_;
    std::vector<DissolveAnim> active_dissolves_;
    TileMutatorStats stats_;
};

}  // namespace ark::engine::custom_map
