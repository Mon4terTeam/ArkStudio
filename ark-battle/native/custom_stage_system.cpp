#include "custom_stage_system.h"

#include "battle_types.h"
#include "custom_runtime.h"
#include "il2cpp_helpers.h"
#include "native_bindings.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <stdexcept>

namespace ark::engine {
namespace {

using il2cpp::Object;
using il2cpp::Runtime;
using Json = nlohmann::json;

bool IsClassOrSub(Runtime& rt, Object* obj, std::string_view ns, std::string_view name) {
    if (!obj) return false;
    auto* target = rt.TryFindClass(ns, name);
    auto* cur = rt.GetObjectClass(obj);
    return target && cur && rt.IsAssignable(target, cur);
}

Object* SingletonInstance(Runtime& rt, std::string_view ns, std::string_view name) {
    auto* cls = rt.TryFindClass(ns, name);
    if (!cls) return nullptr;
    const auto* getter = rt.TryFindMethod(cls, "get_instance", 0, true);
    return getter ? rt.Call(nullptr, getter) : nullptr;
}

bool ReadMapSize(Runtime& rt, Object* map, std::int32_t& out_w, std::int32_t& out_h) {
    out_w = 0;
    out_h = 0;
    if (!map) return false;
    const auto* gw = rt.TryFindMethod(map, "get_width", 0);
    const auto* gh = rt.TryFindMethod(map, "get_height", 0);
    if (!gw || !gh) return false;
    out_w = UnboxOr<std::int32_t>(rt, rt.Call(map, gw), 0);
    out_h = UnboxOr<std::int32_t>(rt, rt.Call(map, gh), 0);
    return out_w > 0 && out_h > 0;
}

std::int32_t ReadUnitSide(Runtime& rt, Object* unit) {
    if (rt.HasField(rt.GetObjectClass(unit), "<side>k__BackingField")) {
        return rt.GetField<std::int32_t>(unit, "<side>k__BackingField");
    }
    return IsClassOrSub(rt, unit, "Torappu.Battle", "Enemy") ? 2 : 1;
}

std::pair<std::int32_t, std::int32_t> RotateOffset(std::int32_t dr, std::int32_t dc,
                                                    std::int32_t dir) noexcept {
    // Matches Arknights SharedConsts.Direction: 0=UP, 1=RIGHT (canonical), 2=DOWN, 3=LEFT.
    switch (dir) {
    case 0: return {dc, -dr};
    case 2: return {-dc, dr};
    case 3: return {-dr, -dc};
    case 1:
    default: return {dr, dc};
    }
}

bool HasSideOverlap(std::int32_t unit_side, std::int32_t side_mask) noexcept {
    if (side_mask == 0 || side_mask == 7) return true;
    return (unit_side & side_mask) != 0;
}

bool HasMotionOverlap(std::int32_t motion_mode, std::int32_t motion_mask) noexcept {
    if (motion_mask == 0 || motion_mask == 3) return true;
    const std::int32_t bit = (motion_mode == 1) ? 2 : 1;
    return (motion_mask & bit) != 0;
}

}  // namespace

CustomStageSystem& CustomStageSystem::Instance() noexcept {
    static CustomStageSystem instance;
    return instance;
}

void CustomStageSystem::Attach(BattleHookBus& bus) {
    bus_ = &bus;
    bus.AddListener(this, kPriorityStage);
}

void CustomStageSystem::SetCallbacks(EventCallbacks callbacks) {
    callbacks_ = std::move(callbacks);
}

void CustomStageSystem::RecordError(std::string_view tag, std::string_view msg) {
    if (errors_.size() < 256) {
        errors_.push_back("[ARK_STAGE:" + std::string(tag) + "] " + std::string(msg));
    }
}

void CustomStageSystem::Reset() noexcept {
    active_ = false;
    initial_applied_ = false;
    unit_topology_dirty_ = false;
    cur_frame_ = 0;
    next_seq_ = 0;
    zones_.clear();
    tile_to_zones_.clear();
    zone_buff_refcounts_.clear();
    links_.clear();
    schedule_queue_.clear();
    meters_.clear();
    events_.clear();
    errors_.clear();
}

void CustomStageSystem::PrepareForBattle(Runtime& runtime, const StageMechanicsDef& def) {
    runtime_ = &runtime;
    Reset();
    if (def.Empty()) return;

    active_ = true;
    for (const auto& z : def.zones) {
        CreateOrUpdateZone(z);
    }
    for (const auto& l : def.links) {
        CreateOrUpdateLink(l);
    }
    for (const auto& m : def.meters) {
        CreateOrUpdateMeter(m);
    }
}

Object* CustomStageSystem::GetBattleController() const {
    return runtime_ ? ark::engine::GetBattleController(*runtime_) : nullptr;
}

Object* CustomStageSystem::FindAliveEntityByUid(Object* controller, std::uint32_t uid) const {
    if (!runtime_ || !controller || uid == 0) return nullptr;
    auto& rt = *runtime_;
    const auto* get_um = rt.TryFindMethod(controller, "get_unitManager", 0);
    Object* um = get_um ? rt.Call(controller, get_um) : nullptr;
    if (!um) return nullptr;
    const std::array<std::string_view, 3> getters = {
        "get_characters", "get_enemies", "get_neutralUnits"};
    for (const auto getter : getters) {
        const auto* gm = rt.TryFindMethod(um, getter, 0);
        if (!gm) continue;
        Object* list = rt.Call(um, gm);
        if (!list) continue;
        const auto n = UnboxOr<std::int32_t>(rt, rt.Call(list, "get_count"), 0);
        for (std::int32_t i = 0; i < n; ++i) {
            std::int32_t idx = i;
            std::array<void*, 1> a{&idx};
            Object* u = rt.Call(list, "get_Item", a);
            if (!u || !IsEntityAlive(rt, u)) continue;
            if (ReadUid(rt, u) == uid) return u;
        }
    }
    return nullptr;
}

bool CustomStageSystem::IsStackingBuff(std::string_view buff_key) const {
    if (!runtime_ || buff_key.empty()) return false;
    auto& rt = *runtime_;
    Object* bd = CustomRuntime::Instance().Injector().FindCustomBuffData(rt, buff_key);
    if (!bd) {
        if (Object* bdb = SingletonInstance(rt, "Torappu.Battle", "BuffDB")) {
            if (rt.HasField(rt.GetObjectClass(bdb), "m_dataMap")) {
                if (Object* dmap = rt.GetField<Object*>(bdb, "m_dataMap")) {
                    Object* ks = rt.NewString(buff_key);
                    std::array<void*, 1> ka{ks};
                    if (UnboxOr<bool>(rt, rt.Call(dmap, "ContainsKey", ka), false)) {
                        bd = rt.Call(dmap, "get_Item", ka);
                    }
                }
            }
        }
    }
    if (bd) {
        // BuffData.OverrideType: DEFAULT=0, STACK=1, UNIQUE=2, EXTEND=3, EXTEND_TIME=4
        return GetEnumField(rt, bd, "overrideType", 2) == 1;
    }
    return false;
}

bool CustomStageSystem::AddBuffDirect(Object* target, std::string_view buff_key, Object* source) {
    if (!runtime_ || !target || buff_key.empty()) return false;
    auto& rt = *runtime_;
    Object* src = source ? source : target;
    try {
        auto& inj = CustomRuntime::Instance().Injector();
        inj.EnsureBuffDbSynced(rt);
        if (Object* bd = inj.FindCustomBuffData(rt, buff_key)) {
            std::array<void*, 7> args{bd, src, nullptr, nullptr, nullptr, nullptr, nullptr};
            return rt.Call(target, rt.FindBoundMethod(native::MethodId::EntityAddBuffData), args) != nullptr;
        }
        Object* ks = rt.NewString(buff_key);
        std::array<void*, 4> args{ks, src, nullptr, nullptr};
        return rt.Call(target, rt.FindBoundMethod(native::MethodId::EntityAddBuffById), args) != nullptr;
    } catch (const std::exception& e) {
        RecordError("add_buff", e.what());
        return false;
    }
}

void CustomStageSystem::RemoveBuffDirect(Object* target, std::string_view buff_key, bool dec_stack) {
    if (!runtime_ || !target || buff_key.empty()) return;
    auto& rt = *runtime_;
    try {
        Object* ks = rt.NewString(buff_key);
        bool update_map = true;
        std::int32_t dec_cnt = 1;
        std::array<void*, 5> args{ks, &dec_stack, &update_map, &dec_cnt, nullptr};
        rt.Call(target, rt.FindBoundMethod(native::MethodId::EntityRemoveBuffsByKey), args);
    } catch (const std::exception& e) {
        RecordError("remove_buff", e.what());
    }
}

void CustomStageSystem::AcquireZoneBuff(Object* controller, Object* target, std::uint32_t uid,
                                        const StageZoneBuffDef& rule) {
    if (!target || uid == 0) return;
    Object* src = (rule.source_uid != 0 && controller)
                      ? FindAliveEntityByUid(controller, rule.source_uid)
                      : nullptr;
    for (const auto& bk : rule.buff_keys) {
        if (bk.empty()) continue;
        auto& rc = zone_buff_refcounts_[{uid, bk}];
        ++rc;
        AddBuffDirect(target, bk, src);
    }
}

void CustomStageSystem::ReleaseZoneBuff(Object* controller, std::uint32_t uid,
                                        const StageZoneBuffDef& rule) {
    if (uid == 0) return;
    Object* target = (runtime_ && controller) ? FindAliveEntityByUid(controller, uid) : nullptr;
    for (const auto& bk : rule.buff_keys) {
        if (bk.empty()) continue;
        std::int32_t remaining = 0;
        const auto it = zone_buff_refcounts_.find({uid, bk});
        if (it != zone_buff_refcounts_.end()) {
            --(it->second);
            remaining = it->second;
            if (remaining <= 0) {
                zone_buff_refcounts_.erase(it);
                remaining = 0;
            }
        }
        if (target && (remaining <= 0 || IsStackingBuff(bk))) {
            RemoveBuffDirect(target, bk, true);
        }
    }
}

bool CustomStageSystem::UnitMatchesZoneBuffFilter(Object* unit, const StageZoneBuffDef& rule) const {
    if (!runtime_ || !unit) return false;
    auto& rt = *runtime_;
    const std::int32_t side = ReadUnitSide(rt, unit);
    if (!HasSideOverlap(side, rule.target_side)) return false;

    const auto* get_mm = rt.TryFindMethod(unit, "get_changeableMotionMode", 0);
    const std::int32_t mm = get_mm ? UnboxOr<std::int32_t>(rt, rt.Call(unit, get_mm), 0) : 0;
    if (!HasMotionOverlap(mm, rule.target_motion)) return false;

    const bool is_enemy = IsClassOrSub(rt, unit, "Torappu.Battle", "Enemy");
    if (!is_enemy) {
        const bool is_token = IsClassOrSub(rt, unit, "Torappu.Battle", "Token");
        const bool is_trap_cls = is_token && IsClassOrSub(rt, unit, "Torappu.Battle", "Trap");
        const auto* get_cat = rt.TryFindMethod(unit, "get_category", 0);
        const std::int32_t cat = get_cat ? UnboxOr<std::int32_t>(rt, rt.Call(unit, get_cat), 1) : 1;
        const bool is_trap = is_trap_cls || (is_token && cat == 2);
        if (is_trap && !rule.include_traps) return false;
        if (is_token && !is_trap && !rule.include_tokens) return false;
    }
    return true;
}

void CustomStageSystem::RecomputeZoneTiles(ZoneRuntime& z, Object* controller) {
    z.resolved_tiles.clear();
    z.has_center = false;

    std::int32_t mw = 0;
    std::int32_t mh = 0;
    bool has_bounds = false;
    if (runtime_ && controller) {
        if (const auto* get_map = runtime_->TryFindMethod(controller, "get_map", 0)) {
            Object* map = runtime_->Call(controller, get_map);
            has_bounds = ReadMapSize(*runtime_, map, mw, mh);
        }
    }

    const auto insert_tile = [&](std::int32_t r, std::int32_t c) {
        if (has_bounds && (r < 0 || r >= mh || c < 0 || c >= mw)) return;
        z.resolved_tiles.insert({r, c});
    };

    if (z.def.host_uid != 0) {
        if (!runtime_ || !controller) return;
        Object* host = FindAliveEntityByUid(controller, z.def.host_uid);
        if (!host) return;
        auto& rt = *runtime_;
        const auto* get_gp = rt.TryFindMethod(host, "get_gridPosition", 0);
        if (!get_gp) return;
        const auto gp = UnboxOr<native::GridPosition>(rt, rt.Call(host, get_gp), {});
        z.resolved_center = {gp.row, gp.col};
        z.has_center = true;
        std::int32_t dir = 1;
        if (const auto* get_dir = rt.TryFindMethod(host, "get_direction", 0)) {
            dir = UnboxOr<std::int32_t>(rt, rt.Call(host, get_dir), 1);
        }

        if (!z.def.range_id.empty()) {
            Object* rdb = SingletonInstance(rt, "Torappu", "RangeDB");
            Object* rmap = (rdb && rt.HasField(rt.GetObjectClass(rdb), "m_dataMap"))
                               ? rt.GetField<Object*>(rdb, "m_dataMap")
                               : nullptr;
            if (rmap) {
                Object* rkey = rt.NewString(z.def.range_id);
                std::array<void*, 1> ka{rkey};
                if (UnboxOr<bool>(rt, rt.Call(rmap, "ContainsKey", ka), false)) {
                    Object* rdata = rt.Call(rmap, "get_Item", ka);
                    Object* grids = (rdata && rt.HasField(rt.GetObjectClass(rdata), "grids"))
                                        ? rt.GetField<Object*>(rdata, "grids")
                                        : nullptr;
                    if (grids) {
                        std::int32_t src_dir = GetEnumField(rt, rdata, "direction", 1);
                        const auto gcnt = UnboxOr<std::int32_t>(rt, rt.Call(grids, "get_Count"), 0);
                        const auto* rot_m = rt.FindBoundMethod(native::MethodId::GridPositionRotateVector);
                        for (std::int32_t i = 0; i < gcnt; ++i) {
                            std::int32_t idx = i;
                            std::array<void*, 1> ia{&idx};
                            auto g = UnboxOr<native::GridPosition>(rt, rt.Call(grids, "get_Item", ia), {});
                            std::array<void*, 3> rargs{&g, &src_dir, &dir};
                            const auto rg = UnboxOr<native::GridPosition>(rt, rt.Call(nullptr, rot_m, rargs), g);
                            insert_tile(gp.row + rg.row, gp.col + rg.col);
                        }
                    }
                }
            }
        }
        if (!z.def.offsets.empty()) {
            for (const auto& [dr, dc] : z.def.offsets) {
                const auto [rr, cc] = RotateOffset(dr, dc, dir);
                insert_tile(gp.row + rr, gp.col + cc);
            }
        }
        if (z.def.radius >= 0) {
            for (std::int32_t dr = -z.def.radius; dr <= z.def.radius; ++dr) {
                for (std::int32_t dc = -z.def.radius; dc <= z.def.radius; ++dc) {
                    insert_tile(gp.row + dr, gp.col + dc);
                }
            }
        }
        if (z.resolved_tiles.empty()) {
            insert_tile(gp.row, gp.col);
        }
        return;
    }

    // Fixed-coordinate / center-expanded zone
    for (const auto& [r, c] : z.def.tiles) {
        insert_tile(r, c);
    }
    if (z.def.center.has_value()) {
        const auto [cr, cc] = *z.def.center;
        z.resolved_center = {cr, cc};
        z.has_center = true;
        if (z.def.radius >= 0) {
            for (std::int32_t dr = -z.def.radius; dr <= z.def.radius; ++dr) {
                for (std::int32_t dc = -z.def.radius; dc <= z.def.radius; ++dc) {
                    insert_tile(cr + dr, cc + dc);
                }
            }
        }
        for (const auto& [dr, dc] : z.def.offsets) {
            insert_tile(cr + dr, cc + dc);
        }
        if (z.resolved_tiles.empty()) {
            insert_tile(cr, cc);
        }
    } else if (!z.resolved_tiles.empty()) {
        double sum_r = 0.0;
        double sum_c = 0.0;
        for (const auto& [r, c] : z.resolved_tiles) {
            sum_r += static_cast<double>(r);
            sum_c += static_cast<double>(c);
        }
        z.resolved_center = {
            static_cast<std::int32_t>(std::llround(sum_r / static_cast<double>(z.resolved_tiles.size()))),
            static_cast<std::int32_t>(std::llround(sum_c / static_cast<double>(z.resolved_tiles.size()))),
        };
        z.has_center = true;
    }
}

void CustomStageSystem::RebuildTileIndex() {
    tile_to_zones_.clear();
    for (const auto& [id, z] : zones_) {
        for (const auto& coord : z.resolved_tiles) {
            tile_to_zones_[coord].push_back(id);
        }
    }
}

void CustomStageSystem::ApplyTileRewriteToTile(Object* tile, const StageTileRewriteDef& rw) {
    if (!runtime_ || !tile || !rw.enabled) return;
    auto& rt = *runtime_;
    TileOptions opts = rt.GetField<TileOptions>(tile, "m_cachedOptions");
    if (rw.passable_mask.has_value()) {
        opts.passable_mask = *rw.passable_mask;
    }
    if (rw.buildable_type.has_value()) {
        opts.buildable_type = *rw.buildable_type;
    }
    if (rw.height_type.has_value()) {
        opts.height_type = *rw.height_type;
        opts.force_set_height_type = true;
    }
    if (rw.advanced_build_mask.has_value()) {
        opts.advanced_build_mask = *rw.advanced_build_mask;
    }
    std::array<void*, 1> rargs{&opts};
    rt.Call(tile, rt.FindBoundMethod(native::MethodId::TileRewriteOptions), rargs);
}

void CustomStageSystem::ApplyZoneTileRewrite(ZoneRuntime& z, Object* controller) {
    if (!runtime_ || !controller || !z.def.tile_rewrite.enabled || z.tile_rewrite_applied || !z.def.active) {
        return;
    }
    auto& rt = *runtime_;
    try {
        Object* map = rt.Call(controller, "get_map");
        if (!map) return;
        std::int32_t mw = 0;
        std::int32_t mh = 0;
        if (!ReadMapSize(rt, map, mw, mh)) return;

        bool changed = false;
        for (const auto& [r, c] : z.resolved_tiles) {
            if (r < 0 || r >= mh || c < 0 || c >= mw) continue;
            std::int32_t row = r;
            std::int32_t col = c;
            std::array<void*, 2> targs{&row, &col};
            Object* tile = rt.Call(map, rt.FindBoundMethod(native::MethodId::MapGetTile), targs);
            if (!tile) continue;

            ApplyTileRewriteToTile(tile, z.def.tile_rewrite);
            std::array<void*, 1> pargs{tile};
            rt.Call(map, rt.FindBoundMethod(native::MethodId::MapUpdatePassableMap), pargs);
            z.rewritten_tiles.insert({r, c});
            changed = true;
        }
        if (changed && z.def.tile_rewrite.update_routes) {
            std::int32_t walk = 0;
            std::int32_t fly = 1;
            std::array<void*, 1> wargs{&walk};
            std::array<void*, 1> fargs{&fly};
            rt.Call(map, rt.FindBoundMethod(native::MethodId::MapUpdateRoutes), wargs);
            rt.Call(map, rt.FindBoundMethod(native::MethodId::MapUpdateRoutes), fargs);
        }
        z.tile_rewrite_applied = true;
    } catch (const std::exception& e) {
        RecordError("tile_rewrite", e.what());
    }
}

void CustomStageSystem::RestoreZoneTileRewrite(ZoneRuntime& z, Object* controller) {
    if (!z.tile_rewrite_applied) return;
    z.tile_rewrite_applied = false;
    const auto tiles = std::move(z.rewritten_tiles);
    z.rewritten_tiles.clear();
    if (!runtime_ || !controller || tiles.empty()) {
        return;
    }
    auto& rt = *runtime_;
    try {
        Object* map = rt.Call(controller, "get_map");
        if (!map) return;
        bool changed = false;
        bool need_route_update = z.def.tile_rewrite.update_routes;
        for (const auto& [r, c] : tiles) {
            std::int32_t row = r;
            std::int32_t col = c;
            std::array<void*, 2> targs{&row, &col};
            Object* tile = rt.Call(map, rt.FindBoundMethod(native::MethodId::MapGetTile), targs);
            if (!tile) continue;
            rt.Call(tile, rt.FindBoundMethod(native::MethodId::TileRestoreOptions));
            for (const auto& [_, oz] : zones_) {
                if (&oz == &z || !oz.def.active || !oz.def.tile_rewrite.enabled || !oz.tile_rewrite_applied) {
                    continue;
                }
                if (oz.resolved_tiles.contains({r, c})) {
                    ApplyTileRewriteToTile(tile, oz.def.tile_rewrite);
                    if (oz.def.tile_rewrite.update_routes) need_route_update = true;
                }
            }
            std::array<void*, 1> pargs{tile};
            rt.Call(map, rt.FindBoundMethod(native::MethodId::MapUpdatePassableMap), pargs);
            changed = true;
        }
        if (changed && need_route_update) {
            std::int32_t walk = 0;
            std::int32_t fly = 1;
            std::array<void*, 1> wargs{&walk};
            std::array<void*, 1> fargs{&fly};
            rt.Call(map, rt.FindBoundMethod(native::MethodId::MapUpdateRoutes), wargs);
            rt.Call(map, rt.FindBoundMethod(native::MethodId::MapUpdateRoutes), fargs);
        }
    } catch (const std::exception& e) {
        RecordError("tile_restore", e.what());
    }
}

void CustomStageSystem::DetachZoneBuffs(ZoneRuntime& z, Object* controller) {
    if (z.buff_members.empty()) return;
    for (const auto& [rule_idx, uids] : z.buff_members) {
        if (rule_idx >= z.def.zone_buffs.size()) continue;
        const auto& rule = z.def.zone_buffs[rule_idx];
        for (const auto uid : uids) {
            ReleaseZoneBuff(controller, uid, rule);
        }
    }
    z.buff_members.clear();
}

bool CustomStageSystem::CreateOrUpdateZone(StageZoneDef def) {
    if (def.id.empty()) return false;
    active_ = true;
    Object* bc = GetBattleController();
    const auto it = zones_.find(def.id);
    if (it != zones_.end()) {
        RestoreZoneTileRewrite(it->second, bc);
        DetachZoneBuffs(it->second, bc);
    }

    ZoneRuntime zr{};
    zr.def = std::move(def);
    RecomputeZoneTiles(zr, bc);
    const std::string id = zr.def.id;
    zones_[id] = std::move(zr);
    RebuildTileIndex();
    if (bc && initial_applied_) {
        auto& live = zones_[id];
        ApplyZoneTileRewrite(live, bc);
        SyncZoneMembers(live, bc, true);
    }
    return true;
}

bool CustomStageSystem::RemoveZone(std::string_view zone_id, std::string_view reason) {
    const auto it = zones_.find(zone_id);
    if (it == zones_.end()) return false;
    Object* bc = GetBattleController();
    const std::string zid = it->first;
    RestoreZoneTileRewrite(it->second, bc);
    DetachZoneBuffs(it->second, bc);

    const auto prev_members = it->second.members;
    zones_.erase(it);
    RebuildTileIndex();

    if (callbacks_.on_zone_exit) {
        for (const auto uid : prev_members) {
            callbacks_.on_zone_exit(zid, uid);
        }
    }
    BreakLinksForZone(zid, reason);
    return true;
}

bool CustomStageSystem::SetZoneActive(std::string_view zone_id, bool active) {
    const auto it = zones_.find(zone_id);
    if (it == zones_.end()) return false;
    if (it->second.def.active == active) return true;
    it->second.def.active = active;
    Object* bc = GetBattleController();
    if (active) {
        ApplyZoneTileRewrite(it->second, bc);
        if (bc) SyncZoneMembers(it->second, bc, true);
    } else {
        RestoreZoneTileRewrite(it->second, bc);
        DetachZoneBuffs(it->second, bc);
        const auto prev = it->second.members;
        it->second.members.clear();
        if (callbacks_.on_zone_exit) {
            for (const auto uid : prev) {
                callbacks_.on_zone_exit(it->first, uid);
            }
        }
    }
    return true;
}

std::vector<std::string> CustomStageSystem::GetZonesAt(std::int32_t row, std::int32_t col,
                                                       bool active_only) const {
    std::vector<std::string> out;
    const auto it = tile_to_zones_.find({row, col});
    if (it == tile_to_zones_.end()) return out;
    for (const auto& id : it->second) {
        const auto zit = zones_.find(id);
        if (zit == zones_.end()) continue;
        if (active_only && !zit->second.def.active) continue;
        out.push_back(id);
    }
    return out;
}

std::vector<Object*> CustomStageSystem::CollectUnitsInZone(std::string_view zone_id,
                                                           std::int32_t side_mask,
                                                           std::int32_t motion_mask) const {
    std::vector<Object*> out;
    if (!runtime_) return out;
    const auto zit = zones_.find(zone_id);
    if (zit == zones_.end() || !zit->second.def.active || zit->second.resolved_tiles.empty()) {
        return out;
    }
    Object* bc = GetBattleController();
    if (!bc) return out;

    auto& rt = *runtime_;
    std::map<std::uint32_t, Object*> by_uid;
    try {
        Object* um = rt.Call(bc, "get_unitManager");
        if (!um) return out;
        const std::array<std::string_view, 3> getters = {
            "get_characters", "get_enemies", "get_neutralUnits"};
        for (const auto getter : getters) {
            const auto* gm = rt.TryFindMethod(um, getter, 0);
            if (!gm) continue;
            Object* list = rt.Call(um, gm);
            if (!list) continue;
            const auto n = UnboxOr<std::int32_t>(rt, rt.Call(list, "get_count"), 0);
            for (std::int32_t i = 0; i < n; ++i) {
                std::int32_t idx = i;
                std::array<void*, 1> a{&idx};
                Object* u = rt.Call(list, "get_Item", a);
                if (!u || !IsEntityAlive(rt, u)) continue;
                const auto uid = ReadUid(rt, u);
                if (uid == 0 || by_uid.contains(uid)) continue;

                const std::int32_t side = ReadUnitSide(rt, u);
                if (!HasSideOverlap(side, side_mask)) continue;

                const auto* get_mm = rt.TryFindMethod(u, "get_changeableMotionMode", 0);
                const std::int32_t mm = get_mm ? UnboxOr<std::int32_t>(rt, rt.Call(u, get_mm), 0) : 0;
                if (!HasMotionOverlap(mm, motion_mask)) continue;

                const auto gp = UnboxOr<native::GridPosition>(rt, rt.Call(u, "get_gridPosition"), {});
                if (!zit->second.resolved_tiles.contains({gp.row, gp.col})) continue;
                by_uid[uid] = u;
            }
        }
    } catch (const std::exception& e) {
        const_cast<CustomStageSystem*>(this)->RecordError("collect_zone_units", e.what());
    }
    out.reserve(by_uid.size());
    for (const auto& [_, obj] : by_uid) {
        out.push_back(obj);
    }
    return out;
}

Json CustomStageSystem::BuildZoneJson(std::string_view zone_id) const {
    const auto it = zones_.find(zone_id);
    if (it == zones_.end()) return nullptr;
    const auto& z = it->second;
    Json tiles = Json::array();
    for (const auto& [r, c] : z.resolved_tiles) {
        tiles.push_back(Json{{"row", r}, {"col", c}});
    }
    Json members = Json::array();
    for (const auto uid : z.members) {
        members.push_back(uid);
    }
    Json out{
        {"id", z.def.id},
        {"kind", z.def.kind},
        {"style", z.def.style},
        {"active", z.def.active},
        {"hostUid", z.def.host_uid},
        {"tiles", std::move(tiles)},
        {"members", std::move(members)},
        {"tags", z.def.tags},
        {"params", z.def.params},
    };
    if (z.has_center) {
        out["center"] = Json{{"row", z.resolved_center.first}, {"col", z.resolved_center.second}};
    }
    return out;
}

bool CustomStageSystem::CreateOrUpdateLink(StageLinkDef def) {
    if (def.from_zone.empty() || def.to_zone.empty()) return false;
    active_ = true;
    if (def.id.empty()) def.id = def.from_zone + "->" + def.to_zone;
    const std::string id = def.id;
    links_[id] = LinkRuntime{std::move(def)};
    return true;
}

bool CustomStageSystem::RemoveLink(std::string_view link_id, std::string_view reason) {
    const auto it = links_.find(link_id);
    if (it == links_.end()) return false;
    const std::string lid = it->first;
    const std::string fz = it->second.def.from_zone;
    const std::string tz = it->second.def.to_zone;
    links_.erase(it);
    if (callbacks_.on_link_broken) {
        callbacks_.on_link_broken(lid, fz, tz, reason);
    }
    return true;
}

void CustomStageSystem::BreakLinksForZone(std::string_view zone_id, std::string_view reason) {
    std::vector<std::string> to_remove;
    for (const auto& [lid, lk] : links_) {
        if (lk.def.from_zone == zone_id || lk.def.to_zone == zone_id) {
            to_remove.push_back(lid);
        }
    }
    for (const auto& lid : to_remove) {
        RemoveLink(lid, reason);
    }
}

Json CustomStageSystem::BuildLinksJson(std::string_view from_zone_filter, bool active_only) const {
    Json arr = Json::array();
    for (const auto& [_, lk] : links_) {
        const auto& d = lk.def;
        if (active_only && !d.active) continue;
        if (from_zone_filter.empty()) {
            arr.push_back(Json{
                {"id", d.id},
                {"fromZone", d.from_zone},
                {"toZone", d.to_zone},
                {"bidirectional", d.bidirectional},
                {"kind", d.kind},
                {"style", d.style},
                {"delayFrames", d.delay_frames},
                {"active", d.active},
                {"tags", d.tags},
                {"params", d.params},
            });
        } else {
            if (d.from_zone == from_zone_filter) {
                arr.push_back(Json{
                    {"id", d.id},
                    {"fromZone", d.from_zone},
                    {"toZone", d.to_zone},
                    {"bidirectional", d.bidirectional},
                    {"reversed", false},
                    {"kind", d.kind},
                    {"style", d.style},
                    {"delayFrames", d.delay_frames},
                    {"active", d.active},
                    {"tags", d.tags},
                    {"params", d.params},
                });
            }
            if (d.bidirectional && d.to_zone == from_zone_filter && d.to_zone != d.from_zone) {
                arr.push_back(Json{
                    {"id", d.id},
                    {"fromZone", d.to_zone},
                    {"toZone", d.from_zone},
                    {"bidirectional", true},
                    {"reversed", true},
                    {"kind", d.kind},
                    {"style", d.style},
                    {"delayFrames", d.delay_frames},
                    {"active", d.active},
                    {"tags", d.tags},
                    {"params", d.params},
                });
            }
        }
    }
    return arr;
}

std::uint64_t CustomStageSystem::Schedule(std::int32_t delay_frames, std::string tag, Json payload,
                                          std::string group_key, ScheduledVisualHint visual) {
    active_ = true;
    if (runtime_) {
        const std::int32_t new_frame = static_cast<std::int32_t>(GetBattleCurFrame(*runtime_));
        if (new_frame < cur_frame_) {
            schedule_queue_.clear();
        }
        cur_frame_ = new_frame;
    }
    const std::int32_t clamped_delay = std::max<std::int32_t>(1, delay_frames);
    const std::uint64_t seq = ++next_seq_;
    ScheduledEvent ev{};
    ev.seq = seq;
    ev.created_frame = cur_frame_;
    ev.due_frame = cur_frame_ + clamped_delay;
    ev.tag = std::move(tag);
    ev.group_key = std::move(group_key);
    ev.payload = std::move(payload);
    ev.visual = std::move(visual);
    schedule_queue_.emplace(std::make_pair(ev.due_frame, seq), std::move(ev));
    return seq;
}

std::int32_t CustomStageSystem::CancelScheduledBySeq(std::uint64_t seq) {
    for (auto it = schedule_queue_.begin(); it != schedule_queue_.end(); ++it) {
        if (it->first.second == seq) {
            schedule_queue_.erase(it);
            return 1;
        }
    }
    return 0;
}

std::int32_t CustomStageSystem::CancelScheduledByGroup(std::string_view group_key) {
    if (group_key.empty()) return 0;
    std::int32_t removed = 0;
    for (auto it = schedule_queue_.begin(); it != schedule_queue_.end();) {
        if (it->second.group_key == group_key) {
            it = schedule_queue_.erase(it);
            ++removed;
        } else {
            ++it;
        }
    }
    return removed;
}

bool CustomStageSystem::CreateOrUpdateMeter(StageMeterDef def) {
    if (def.id.empty()) return false;
    active_ = true;
    MeterRuntime mr{};
    mr.def = std::move(def);
    mr.value = std::clamp(mr.def.value, mr.def.min_value, mr.def.max_value);
    mr.sorted_thresholds = mr.def.thresholds;
    std::sort(mr.sorted_thresholds.begin(), mr.sorted_thresholds.end());
    const std::string id = mr.def.id;
    meters_[id] = std::move(mr);
    return true;
}

std::optional<double> CustomStageSystem::SetMeterValue(std::string_view meter_id, double value) {
    const auto it = meters_.find(meter_id);
    if (it == meters_.end()) return std::nullopt;
    auto& m = it->second;
    const std::string mid = m.def.id;
    const double old_v = m.value;
    const double new_v = std::clamp(value, m.def.min_value, m.def.max_value);
    m.value = new_v;

    if (callbacks_.on_meter_change && new_v != old_v) {
        const auto thresholds = m.sorted_thresholds;
        const bool is_act = m.active;
        const std::int32_t rem_f = m.active_remaining_frames;
        if (new_v > old_v) {
            for (const double th : thresholds) {
                if (old_v < th && new_v >= th) {
                    callbacks_.on_meter_change(MeterChangeInfo{
                        mid, "threshold", "up", old_v, new_v, th, is_act, rem_f});
                }
            }
        } else {
            for (auto rit = thresholds.rbegin(); rit != thresholds.rend(); ++rit) {
                const double th = *rit;
                if (old_v > th && new_v <= th) {
                    callbacks_.on_meter_change(MeterChangeInfo{
                        mid, "threshold", "down", old_v, new_v, th, is_act, rem_f});
                }
            }
        }
    }

    const auto it_post = meters_.find(mid);
    if (it_post == meters_.end()) return new_v;
    auto& mp = it_post->second;
    if (old_v < mp.def.max_value && new_v >= mp.def.max_value) {
        if (mp.def.active_duration_sec > 0.0) {
            mp.active = true;
            mp.active_remaining_frames =
                std::max<std::int32_t>(1, static_cast<std::int32_t>(std::llround(mp.def.active_duration_sec * 30.0)));
        }
        const bool want_reset = mp.def.auto_reset_on_max;
        const double min_v = mp.def.min_value;
        const double max_v = mp.def.max_value;
        const bool is_act = mp.active;
        const std::int32_t rem_f = mp.active_remaining_frames;
        if (callbacks_.on_meter_change) {
            callbacks_.on_meter_change(MeterChangeInfo{
                mid, "max_reached", "up", old_v, new_v, max_v, is_act, rem_f});
        }
        if (want_reset) {
            if (auto it_r = meters_.find(mid); it_r != meters_.end() && it_r->second.value == new_v) {
                it_r->second.value = min_v;
            }
        }
    }

    const auto it_ret = meters_.find(mid);
    return it_ret != meters_.end() ? std::optional<double>(it_ret->second.value) : std::optional<double>(new_v);
}

std::optional<double> CustomStageSystem::AddMeterValue(std::string_view meter_id, double delta) {
    const auto it = meters_.find(meter_id);
    if (it == meters_.end()) return std::nullopt;
    return SetMeterValue(meter_id, it->second.value + delta);
}

Json CustomStageSystem::BuildMeterJson(std::string_view meter_id) const {
    const auto it = meters_.find(meter_id);
    if (it == meters_.end()) return nullptr;
    const auto& m = it->second;
    return Json{
        {"id", m.def.id},
        {"value", m.value},
        {"min", m.def.min_value},
        {"max", m.def.max_value},
        {"active", m.active},
        {"remainingFrames", m.active_remaining_frames},
        {"thresholds", m.sorted_thresholds},
        {"style", m.def.style},
    };
}

void CustomStageSystem::EmitEvent(Json ev) {
    if (!ev.is_object()) return;
    if (!ev.contains("frame")) ev["frame"] = cur_frame_;
    if (events_.size() < 512) {
        events_.push_back(std::move(ev));
    }
}

void CustomStageSystem::SyncZoneMembers(ZoneRuntime& z, Object* controller, bool emit_events) {
    if (!z.def.active || !runtime_ || !controller) return;
    const auto units = CollectUnitsInZone(z.def.id, 7, 3);
    std::map<std::uint32_t, Object*> current_map;
    for (Object* u : units) {
        const auto uid = ReadUid(*runtime_, u);
        if (uid != 0) current_map[uid] = u;
    }
    SyncZoneMembersFromUnits(z, controller, current_map, emit_events);
}

void CustomStageSystem::SyncZoneMembersFromUnits(
    ZoneRuntime& z, Object* controller,
    const std::map<std::uint32_t, Object*>& current_map,
    bool emit_events) {
    if (!z.def.active || !runtime_ || !controller) return;

    std::vector<std::uint32_t> entered;
    std::vector<std::uint32_t> exited;
    for (const auto& [uid, _] : current_map) {
        if (!z.members.contains(uid)) entered.push_back(uid);
    }
    for (const auto uid : z.members) {
        if (!current_map.contains(uid)) exited.push_back(uid);
    }
    z.members.clear();
    for (const auto& [uid, _] : current_map) {
        z.members.insert(uid);
    }

    for (std::size_t ri = 0; ri < z.def.zone_buffs.size(); ++ri) {
        const auto& rule = z.def.zone_buffs[ri];
        auto& prev = z.buff_members[ri];
        std::set<std::uint32_t> desired;
        for (const auto& [uid, u] : current_map) {
            if (UnitMatchesZoneBuffFilter(u, rule)) {
                desired.insert(uid);
                if (!prev.contains(uid)) {
                    AcquireZoneBuff(controller, u, uid, rule);
                }
            }
        }
        for (const auto uid : prev) {
            if (!desired.contains(uid)) {
                ReleaseZoneBuff(controller, uid, rule);
            }
        }
        prev = std::move(desired);
    }

    if (emit_events) {
        if (callbacks_.on_zone_exit) {
            for (const auto uid : exited) {
                unit_topology_dirty_ = true;
                callbacks_.on_zone_exit(z.def.id, uid);
            }
        }
        if (callbacks_.on_zone_enter) {
            for (const auto uid : entered) {
                unit_topology_dirty_ = true;
                callbacks_.on_zone_enter(z.def.id, uid);
            }
        }
    }
}

void CustomStageSystem::TickZones(Object* controller) {
    if (zones_.empty()) return;
    bool index_dirty = false;
    std::vector<std::string> dead_host_zones;
    for (auto& [zid, z] : zones_) {
        if (z.def.host_uid != 0) {
            Object* host = FindAliveEntityByUid(controller, z.def.host_uid);
            if (!host) {
                dead_host_zones.push_back(zid);
                continue;
            }
            const auto prev_tiles = z.resolved_tiles;
            RecomputeZoneTiles(z, controller);
            if (z.resolved_tiles != prev_tiles) {
                index_dirty = true;
            }
        }
        if (z.def.active && z.def.tile_rewrite.enabled && !z.tile_rewrite_applied) {
            ApplyZoneTileRewrite(z, controller);
        }
    }
    for (const auto& dz : dead_host_zones) {
        RemoveZone(dz, "host_finished");
        index_dirty = false;
    }
    if (index_dirty) {
        RebuildTileIndex();
    }

    std::vector<std::string> zids;
    zids.reserve(zones_.size());
    for (const auto& [zid, z] : zones_) {
        if (z.def.active) zids.push_back(zid);
    }
    if (zids.empty()) return;

    std::map<std::string, std::map<std::uint32_t, Object*>, std::less<>> zone_units;
    if (runtime_ && controller && !tile_to_zones_.empty()) {
        auto& rt = *runtime_;
        std::set<std::uint32_t> seen_uids;
        try {
            Object* um = rt.Call(controller, "get_unitManager");
            if (um) {
                const std::array<std::string_view, 3> getters = {
                    "get_characters", "get_enemies", "get_neutralUnits"};
                for (const auto getter : getters) {
                    const auto* gm = rt.TryFindMethod(um, getter, 0);
                    if (!gm) continue;
                    Object* list = rt.Call(um, gm);
                    if (!list) continue;
                    const auto n = UnboxOr<std::int32_t>(rt, rt.Call(list, "get_count"), 0);
                    for (std::int32_t i = 0; i < n; ++i) {
                        std::int32_t idx = i;
                        std::array<void*, 1> a{&idx};
                        Object* u = rt.Call(list, "get_Item", a);
                        if (!u || !IsEntityAlive(rt, u)) continue;
                        const auto uid = ReadUid(rt, u);
                        if (uid == 0 || !seen_uids.insert(uid).second) continue;
                        const auto gp = UnboxOr<native::GridPosition>(rt, rt.Call(u, "get_gridPosition"), {});
                        const auto tit = tile_to_zones_.find({gp.row, gp.col});
                        if (tit == tile_to_zones_.end()) continue;
                        for (const auto& zid : tit->second) {
                            zone_units[zid][uid] = u;
                        }
                    }
                }
            }
        } catch (const std::exception& e) {
            RecordError("tick_zones_collect", e.what());
        }
    }

    unit_topology_dirty_ = false;
    static const std::map<std::uint32_t, Object*> kEmptyUnits;
    for (const auto& zid : zids) {
        const auto it = zones_.find(zid);
        if (it == zones_.end() || !it->second.def.active) continue;
        if (unit_topology_dirty_) {
            SyncZoneMembers(it->second, controller, true);
        } else {
            const auto uit = zone_units.find(zid);
            SyncZoneMembersFromUnits(it->second, controller,
                                     uit != zone_units.end() ? uit->second : kEmptyUnits, true);
        }
    }
}

void CustomStageSystem::TickMeters() {
    std::vector<std::string> mids;
    mids.reserve(meters_.size());
    for (const auto& [id, _] : meters_) mids.push_back(id);
    for (const auto& mid : mids) {
        const auto it = meters_.find(mid);
        if (it == meters_.end() || !it->second.active) continue;
        auto& m = it->second;
        if (m.active_remaining_frames > 0) {
            --m.active_remaining_frames;
        }
        if (m.active_remaining_frames <= 0) {
            m.active = false;
            const double old_v = m.value;
            if (m.def.reset_on_active_end) {
                m.value = m.def.min_value;
            }
            const double new_v = m.value;
            const double max_v = m.def.max_value;
            if (callbacks_.on_meter_change) {
                callbacks_.on_meter_change(MeterChangeInfo{
                    mid, "active_end", "", old_v, new_v, max_v, false, 0});
            }
        }
    }
}

void CustomStageSystem::TickSchedule() {
    while (!schedule_queue_.empty()) {
        auto it = schedule_queue_.begin();
        if (it->first.first > cur_frame_) break;
        ScheduledEvent ev = std::move(it->second);
        schedule_queue_.erase(it);
        if (callbacks_.on_timer) {
            try {
                callbacks_.on_timer(ev);
            } catch (const std::exception& e) {
                RecordError("timer_cb", e.what());
            }
        }
    }
}

void CustomStageSystem::OnBattleTick(Object* controller) {
    if (!active_ || !runtime_ || !controller) return;
    const std::int32_t new_frame = static_cast<std::int32_t>(GetBattleCurFrame(*runtime_));
    if (new_frame < cur_frame_) {
        // Backward logical frame jump (e.g. AutoChess ClearRunTimeData resetting s_fixedFrameCnt
        // to 0 between rounds): discard stale scheduled timers from the previous round.
        schedule_queue_.clear();
    }
    cur_frame_ = new_frame;

    if (!initial_applied_) {
        initial_applied_ = true;
        for (auto& [_, z] : zones_) {
            RecomputeZoneTiles(z, controller);
        }
        RebuildTileIndex();
        for (auto& [_, z] : zones_) {
            if (z.def.active && z.def.tile_rewrite.enabled) {
                ApplyZoneTileRewrite(z, controller);
            }
        }
    }

    TickZones(controller);
    TickMeters();
    TickSchedule();
}

void CustomStageSystem::OnCharacterBorn(Object* /*character*/) {
    unit_topology_dirty_ = true;
}

void CustomStageSystem::OnEnemyBorn(Object* /*enemy*/) {
    unit_topology_dirty_ = true;
}

void CustomStageSystem::OnEntityFinish(Object* entity, std::int32_t /*reason*/) {
    unit_topology_dirty_ = true;
    if (!active_ || !runtime_ || !entity) return;
    const auto uid = ReadUid(*runtime_, entity);
    if (uid == 0) return;

    std::vector<std::string> hosted_zones;
    for (auto& [zid, z] : zones_) {
        if (z.def.host_uid == uid) {
            hosted_zones.push_back(zid);
        } else {
            const bool erased = (z.members.erase(uid) > 0);
            for (auto& [ri, bm] : z.buff_members) {
                if (bm.erase(uid) > 0 && ri < z.def.zone_buffs.size()) {
                    for (const auto& bk : z.def.zone_buffs[ri].buff_keys) {
                        if (auto rc_it = zone_buff_refcounts_.find({uid, bk}); rc_it != zone_buff_refcounts_.end()) {
                            --(rc_it->second);
                            if (rc_it->second <= 0) zone_buff_refcounts_.erase(rc_it);
                        }
                    }
                }
            }
            if (erased && callbacks_.on_zone_exit) {
                callbacks_.on_zone_exit(zid, uid);
            }
        }
    }
    for (const auto& hz : hosted_zones) {
        RemoveZone(hz, "host_finished");
    }
}

Json CustomStageSystem::SerializeSnapshotJson() const {
    Json zones_arr = Json::array();
    for (const auto& [zid, _] : zones_) {
        zones_arr.push_back(BuildZoneJson(zid));
    }

    Json in_flight = Json::array();
    for (const auto& [_, ev] : schedule_queue_) {
        const std::int32_t total = std::max<std::int32_t>(1, ev.due_frame - ev.created_frame);
        const double progress = std::clamp(
            static_cast<double>(cur_frame_ - ev.created_frame) / static_cast<double>(total), 0.0, 1.0);
        in_flight.push_back(Json{
            {"seq", ev.seq},
            {"tag", ev.tag},
            {"groupKey", ev.group_key},
            {"createdFrame", ev.created_frame},
            {"dueFrame", ev.due_frame},
            {"progress", progress},
            {"fromZone", ev.visual.from_zone},
            {"toZone", ev.visual.to_zone},
            {"kind", ev.visual.kind},
            {"side", ev.visual.side},
            {"meta", ev.visual.meta},
        });
    }

    Json meters_arr = Json::array();
    for (const auto& [mid, _] : meters_) {
        meters_arr.push_back(BuildMeterJson(mid));
    }

    return Json{
        {"schema_version", 1},
        {"active", active_},
        {"frame", cur_frame_},
        {"zones", std::move(zones_arr)},
        {"links", BuildLinksJson({}, false)},
        {"inFlight", std::move(in_flight)},
        {"meters", std::move(meters_arr)},
        {"events", events_},
        {"errors", errors_},
    };
}

}  // namespace ark::engine
