#include "custom_ep_system.h"

#include "custom_runtime.h"
#include "il2cpp_helpers.h"
#include "native_bindings.h"
#include "native_util.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <stdexcept>
#include <utility>

namespace ark::engine {
namespace {

using il2cpp::Object;
using il2cpp::Runtime;
using Json = nlohmann::json;

constexpr std::int32_t kAttrMaxEp = 28;
constexpr std::int32_t kAttrEpRecoveryPerSec = 29;
constexpr std::int32_t kBuffEventOnEpBreakStart = 69;
constexpr std::int32_t kBuffEventOnEpBreakFinish = 70;
constexpr std::int32_t kBuffEventOnBeforeEpBreakFinish = 79;
constexpr std::int32_t kBuffEventOnBeforeEpBreakStart = 81;
constexpr std::int32_t kEntityEventOnEpBreakStart = 42;
constexpr std::int32_t kEntityEventOnEpBreakFinish = 43;
constexpr std::uint64_t kCarouselEventHoldFrames = 30;  // 1.0s @ 30Hz

// UIFollowEpSlider skips ElementType == 0 (NONE) and 6 (ENUM_CNT), indexing `_elementDatas[type - 1]`.
// Map custom element_id >= 100 deterministically to synthetic UI ElementType >= 7 (array index >= 6).
constexpr std::int32_t kCustomUiElementTypeBase = 7;

constexpr std::int32_t UiElementTypeForCustomId(std::int32_t element_id) noexcept {
    return kCustomUiElementTypeBase + (element_id - CustomEpSystem::kCustomElementIdBase);
}

std::string_view ScopeName(EpIndependentScope scope) noexcept {
    switch (scope) {
        case EpIndependentScope::None: return "none";
        case EpIndependentScope::All: return "all";
        case EpIndependentScope::Enemies: return "enemies";
        case EpIndependentScope::Allies: return "allies";
    }
    return "all";
}

double SafeNum(double v) noexcept {
    return std::isfinite(v) ? v : 0.0;
}

FP ScaleFpRatio(FP rem, FP old_max, FP new_max) noexcept {
    if (old_max.raw <= 0 || new_max.raw <= 0) return FP::Clamp(rem, FP::Zero(), new_max);
    const FP ratio = FP::Div(rem, old_max);
    return FP::Clamp(FP::Mul(ratio, new_max), FP::Zero(), new_max);
}

std::string ReadEntityId(Runtime& rt, Object* entity) {
    if (!entity) return {};
    const auto* m = rt.TryFindMethod(entity, "get_id", 0);
    return m ? ReadStrOr(rt, rt.Call(entity, m)) : std::string{};
}

std::int32_t ReadEntitySideRaw(Runtime& rt, Object* entity) {
    if (!entity) return 0;
    const auto* m = rt.TryFindMethod(entity, "get_side", 0);
    return m ? UnboxOr<std::int32_t>(rt, rt.Call(entity, m), 0) : 0;
}

Object* ReadFieldObj(Runtime& rt, Object* obj, std::string_view field) {
    if (!obj) return nullptr;
    if (!rt.HasField(rt.GetObjectClass(obj), field)) return nullptr;
    return rt.GetField<Object*>(obj, field);
}

FP ReadVanillaEpSlotFp(Runtime& rt, Object* entity, std::int32_t elem_id) {
    if (!entity || elem_id < 1 || elem_id > 5) return FP::Zero();
    Object* arr = ReadFieldObj(rt, entity, "m_epArray");
    if (!arr) return FP::Zero();
    const std::size_t len = rt.ArrayLength(arr);
    if (static_cast<std::size_t>(elem_id) >= len) return FP::Zero();
    Object* box = rt.ArrayGetValue(arr, static_cast<std::size_t>(elem_id));
    return UnboxOr<FP>(rt, box, FP::Zero());
}

double ReadVanillaEpSlot(Runtime& rt, Object* entity, std::int32_t elem_id) {
    return ReadVanillaEpSlotFp(rt, entity, elem_id).AsDouble();
}

Object* GetEpBreakBuffDbInstance(Runtime& rt) {
    auto* db_cls = rt.TryFindClass("Torappu.Battle", "EPBreakBuffDB");
    if (!db_cls) return nullptr;
    const auto* getter = rt.TryFindMethod(db_cls, "get_instance", 0, true);
    return getter ? rt.Call(nullptr, getter) : nullptr;
}

void CopyBuffUidsFromControllerList(Runtime& rt, Object* ep_controller,
                                    std::vector<std::uint32_t>& out_uids) {
    out_uids.clear();
    if (!ep_controller) return;
    Object* list = ReadFieldObj(rt, ep_controller, "m_epBreakElementBuffs");
    if (!list) return;
    const std::int32_t cnt = UnboxOr<std::int32_t>(rt, rt.Call(list, "get_Count"), 0);
    for (std::int32_t i = 0; i < cnt; ++i) {
        std::int32_t idx = i;
        std::array<void*, 1> args{&idx};
        Object* buff = rt.Call(list, "get_Item", args);
        if (!buff) continue;
        const std::uint32_t buid = ReadUid(rt, buff);
        if (buid != 0) out_uids.push_back(buid);
    }
}

void CallBuffContainerBeforeEpBreakFinish(Runtime& rt, Object* entity) {
    if (!entity) return;
    const auto* get_bc = rt.TryFindMethod(entity, "get_buffContainer", 0);
    Object* bc = get_bc ? rt.Call(entity, get_bc) : nullptr;
    if (!bc) return;
    if (const auto* before_m = rt.TryFindMethod(bc, "OnBeforeEPBreakFinish", 0)) {
        rt.Call(bc, before_m);
    }
}

void CallBuffContainerEpBreakFinish(Runtime& rt, Object* entity) {
    if (!entity) return;
    const auto* get_bc = rt.TryFindMethod(entity, "get_buffContainer", 0);
    Object* bc = get_bc ? rt.Call(entity, get_bc) : nullptr;
    if (!bc) return;
    if (const auto* fin_m = rt.TryFindMethod(bc, "OnEPBreakFinish", 0)) {
        rt.Call(bc, fin_m);
    }
}

std::string BuildBuffFilterCacheKey(Runtime& rt, Object* buff) {
    if (!buff) return {};
    std::string tmpl_key;
    if (const auto* get_tmpl = rt.TryFindMethod(buff, "get_templateKey", 0)) {
        tmpl_key = ReadStrOr(rt, rt.Call(buff, get_tmpl));
    }
    std::string buff_key;
    if (const auto* get_key = rt.TryFindMethod(buff, "get_key", 0)) {
        buff_key = ReadStrOr(rt, rt.Call(buff, get_key));
    }
    if (tmpl_key.empty() && buff_key.empty()) return {};
    return tmpl_key + "|" + buff_key;
}

template <typename Fn>
void VisitActionChildObject(Runtime& rt, Object* obj, il2cpp::Class* action_node_cls,
                            std::set<Object*>& visited, int depth, Fn&& visitor);

template <typename Fn>
void VisitActionNodeTree(Runtime& rt, Object* node, il2cpp::Class* action_node_cls,
                         std::set<Object*>& visited, int depth, Fn&& visitor) {
    constexpr int kMaxActionNodeDepth = 16;
    if (!node || depth > kMaxActionNodeDepth) return;
    if (action_node_cls && !rt.IsInstance(node, action_node_cls)) return;
    if (!visited.insert(node).second) return;
    auto* cls = rt.GetObjectClass(node);
    if (!cls) return;

    if (!visitor(node, cls)) return;

    // All 19 composite ActionNode child fields verified against 2.8.01 dump.cs:
    //  - Single ActionNode: _conditionNode, _conditionActions
    //  - ActionNode[]: _conditionsNode, _succeedNodes, _failNodes, _actions, _loopBody,
    //    _otherwiseActions, _perTargetActions, _perCharacterNodes, _attackTriggerNodes,
    //    _actionsToTarget, _upNodes, _downNodes, _leftNodes, _rightNodes,
    //    _reachedEdgeActions, _perPassengerNodes
    //  - List<ActionNode>[]: _nodes (Nodes.AlwaysExecuteNodeList)
    static constexpr std::array<std::string_view, 19> kCompositeFields = {
        "_conditionNode",
        "_conditionsNode",
        "_succeedNodes",
        "_failNodes",
        "_actions",
        "_nodes",
        "_loopBody",
        "_otherwiseActions",
        "_perTargetActions",
        "_perCharacterNodes",
        "_conditionActions",
        "_attackTriggerNodes",
        "_actionsToTarget",
        "_upNodes",
        "_downNodes",
        "_leftNodes",
        "_rightNodes",
        "_reachedEdgeActions",
        "_perPassengerNodes",
    };

    for (std::string_view fname : kCompositeFields) {
        if (!rt.HasField(cls, fname)) continue;
        auto* fcls = rt.FieldClass(cls, fname);
        if (!fcls || rt.IsValueType(fcls)) continue;
        Object* child_obj = rt.GetField<Object*>(node, fname);
        if (!child_obj) continue;
        VisitActionChildObject(rt, child_obj, action_node_cls, visited, depth + 1, visitor);
    }
}

template <typename Fn>
void VisitActionChildObject(Runtime& rt, Object* obj, il2cpp::Class* action_node_cls,
                            std::set<Object*>& visited, int depth, Fn&& visitor) {
    constexpr int kMaxActionNodeDepth = 16;
    if (!obj || depth > kMaxActionNodeDepth) return;
    if (action_node_cls && rt.IsInstance(obj, action_node_cls)) {
        VisitActionNodeTree(rt, obj, action_node_cls, visited, depth, visitor);
        return;
    }
    auto* cls = rt.GetObjectClass(obj);
    if (!cls) return;
    if (rt.ArrayElementClass(cls) != nullptr) {
        const std::size_t len = rt.ArrayLength(obj);
        for (std::size_t i = 0; i < len; ++i) {
            Object* elem = rt.ArrayGetValue(obj, i);
            if (!elem) continue;
            VisitActionChildObject(rt, elem, action_node_cls, visited, depth, visitor);
        }
        return;
    }
    if (const auto* get_cnt = rt.TryFindMethod(obj, "get_Count", 0)) {
        if (const auto* get_item = rt.TryFindMethod(obj, "get_Item", 1)) {
            const std::int32_t cnt = UnboxOr<std::int32_t>(rt, rt.Call(obj, get_cnt), 0);
            for (std::int32_t i = 0; i < cnt; ++i) {
                std::int32_t idx = i;
                std::array<void*, 1> args{&idx};
                Object* elem = rt.Call(obj, get_item, args);
                if (!elem) continue;
                VisitActionChildObject(rt, elem, action_node_cls, visited, depth, visitor);
            }
        }
    }
}

bool ActionNodeTreeHasEpTypeFilter(Runtime& rt, Object* node, il2cpp::Class* action_node_cls,
                                   il2cpp::Class* filter_type_cls,
                                   il2cpp::Class* is_in_break_cls) {
    bool found = false;
    std::set<Object*> visited;
    VisitActionNodeTree(rt, node, action_node_cls, visited, 0,
                        [&](Object* cur, il2cpp::Class* cls) -> bool {
                            if (found) return false;
                            if (filter_type_cls && rt.IsInstance(cur, filter_type_cls)) {
                                found = true;
                                return false;
                            }
                            if (is_in_break_cls && rt.IsInstance(cur, is_in_break_cls)) {
                                if (rt.HasField(cls, "_checkRecoveryType") &&
                                    rt.GetField<bool>(cur, "_checkRecoveryType")) {
                                    found = true;
                                    return false;
                                }
                            }
                            return true;
                        });
    return found;
}

}  // namespace

CustomEpSystem& CustomEpSystem::Instance() noexcept {
    static CustomEpSystem instance;
    return instance;
}

void CustomEpSystem::Attach(BattleHookBus& bus) {
    bus_ = &bus;
    bus.AddListener(this, kPriorityEpSystem);
    UpdateBusActiveFlag();
}

void CustomEpSystem::Reset() noexcept {
    rules_ = {};
    independent_bars_global_ = false;
    independent_entities_.clear();
    non_independent_entities_.clear();
    next_element_id_ = kCustomElementIdBase;
    defs_by_id_.clear();
    key_to_id_.clear();
    slider_seeded_elems_.clear();
    buff_before_finish_type_filter_cache_.clear();
    buff_start_elem_filter_cache_.clear();
    break_event_stack_.clear();
    entities_.clear();
    break_seq_counter_ = 0;
    total_custom_breaks_ = 0;
    total_concurrent_vanilla_breaks_ = 0;
    action_node_queries_ = 0;
    on_before_try_set_ep_zero_calls_ = 0;
    filter_ep_heal_overrides_ = 0;
    validator_queries_ = 0;
    before_finish_skipped_unfiltered_ = 0;
    ep_break_finish_skipped_ = 0;
    giant_boss_hud_updates_ = 0;
    errors_.clear();
    UpdateBusActiveFlag();
}

bool CustomEpSystem::HasAnyScopeRulesActive() const noexcept {
    return rules_.independent_bars && rules_.scope != EpIndependentScope::None;
}

void CustomEpSystem::UpdateBusActiveFlag() noexcept {
    if (!bus_) return;
    const bool active = independent_bars_global_ ||
                        HasAnyScopeRulesActive() ||
                        !independent_entities_.empty() ||
                        !defs_by_id_.empty();
    bus_->SetEpSystemActive(active);
}

void CustomEpSystem::RecordError(std::string_view tag, std::string_view msg) {
    if (errors_.size() < 256) {
        errors_.push_back("[ARK_EP_SYS:" + std::string(tag) + "] " + std::string(msg));
    }
}

void CustomEpSystem::ApplyRules(const EpRulesConfig& rules) noexcept {
    rules_ = rules;
    if (rules_.carousel_interval_frames == 0) {
        rules_.carousel_interval_frames = 45;
    }
    if (rules_.ui_mode != "priority" && rules_.ui_mode != "carousel") {
        rules_.ui_mode = "carousel";
    }
    independent_bars_global_ =
        rules_.independent_bars && (rules_.scope == EpIndependentScope::All);
    ReconcileNonIndependentEntities();
    UpdateBusActiveFlag();
}

void CustomEpSystem::ReconcileNonIndependentEntities() noexcept {
    if (entities_.empty()) return;
    il2cpp::Runtime* rt = bus_ ? bus_->Runtime() : nullptr;

    std::vector<std::uint32_t> candidates;
    for (const auto& [uid, st] : entities_) {
        bool any_vanilla = false;
        for (std::int32_t e = 1; e <= 5; ++e) {
            if (st.vanilla_breaks[static_cast<std::size_t>(e)].in_recovery) {
                any_vanilla = true;
                break;
            }
        }
        if (any_vanilla) candidates.push_back(uid);
    }
    if (candidates.empty()) return;

    std::map<std::uint32_t, Object*> live_by_uid;
    if (rt) {
        try {
            if (Object* bc = GetBattleController(*rt)) {
                if (const auto* get_um = rt->TryFindMethod(bc, "get_unitManager", 0)) {
                    if (Object* um = rt->Call(bc, get_um)) {
                        const std::array<std::string_view, 3> getters = {
                            "get_characters", "get_enemies", "get_neutralUnits"};
                        for (const auto getter : getters) {
                            const auto* gm = rt->TryFindMethod(um, getter, 0);
                            if (!gm) continue;
                            Object* list = rt->Call(um, gm);
                            if (!list) continue;
                            const auto n = UnboxOr<std::int32_t>(*rt, rt->Call(list, "get_count"), 0);
                            for (std::int32_t i = 0; i < n; ++i) {
                                std::int32_t idx = i;
                                std::array<void*, 1> a{&idx};
                                Object* u = rt->Call(list, "get_Item", a);
                                if (!u) continue;
                                const std::uint32_t u_uid = ReadUid(*rt, u);
                                if (u_uid != 0) live_by_uid[u_uid] = u;
                            }
                        }
                    }
                }
            }
        } catch (const std::exception& e) {
            RecordError("ReconcileNonIndependentEntities.Lookup", e.what());
        } catch (...) {}
    }

    for (std::uint32_t uid : candidates) {
        auto it = entities_.find(uid);
        if (it == entities_.end()) continue;
        Object* owner = nullptr;
        if (const auto lit = live_by_uid.find(uid); lit != live_by_uid.end()) {
            owner = lit->second;
        }
        const bool still_indep =
            (rt && owner) ? IsIndependentBars(*rt, owner, uid) : IsIndependentBars(uid);
        if (still_indep) continue;

        // Sync primary active vanilla break back to vanilla EPController so vanilla OnTick owns it,
        // then clear our independent vanilla_breaks slots so IsAnyElementBreaking never sticks true.
        if (rt && owner) {
            try {
                if (Object* ep_ctrl = ReadFieldObj(*rt, owner, "m_epController")) {
                    const std::int32_t primary = LatestActiveVanillaBreak(it->second);
                    if (primary != 0) {
                        RebuildControllerBreakBuffList(*rt, ep_ctrl, owner, it->second);
                        SyncPrimaryVanillaController(*rt, ep_ctrl, it->second);
                        if (rt->HasField(rt->GetObjectClass(ep_ctrl), "m_isInBreakRecovery") &&
                            !rt->GetField<bool>(ep_ctrl, "m_isInBreakRecovery")) {
                            bool t = true;
                            rt->SetField(ep_ctrl, "m_isInBreakRecovery", &t, sizeof(t));
                        }
                    }
                }
            } catch (const std::exception& e) {
                RecordError("ReconcileNonIndependentEntities.Sync", e.what());
            } catch (...) {}
        }

        if (auto it_post = entities_.find(uid); it_post != entities_.end()) {
            for (std::int32_t e = 1; e <= 5; ++e) {
                auto& vslot = it_post->second.vanilla_breaks[static_cast<std::size_t>(e)];
                vslot.in_recovery = false;
                vslot.total_fp = FP::Zero();
                vslot.elapsed_fp = FP::Zero();
                vslot.buff_uids.clear();
            }
        }
    }
}

std::int32_t CustomEpSystem::RegisterElement(CustomElementDef def) {
    if (def.key.empty()) return 0;
    const std::string lower_key = util::ToLowerAscii(def.key);
    // Reject collisions with vanilla ElementType enum names.
    if (lower_key == "none" || lower_key == "sanity" || lower_key == "water" ||
        lower_key == "fire" || lower_key == "dark" || lower_key == "anger") {
        RecordError("registerElement", "Cannot shadow vanilla element name: " + def.key);
        return 0;
    }
    if (const auto it = key_to_id_.find(lower_key); it != key_to_id_.end()) {
        // Idempotent update of existing custom element definition.
        def.element_id = it->second;
        defs_by_id_[it->second] = std::move(def);
        UpdateBusActiveFlag();
        return it->second;
    }
    const std::int32_t assigned = next_element_id_++;
    def.element_id = assigned;
    key_to_id_[lower_key] = assigned;
    defs_by_id_[assigned] = std::move(def);
    UpdateBusActiveFlag();
    return assigned;
}

std::int32_t CustomEpSystem::ResolveElementId(std::string_view key_or_name) const noexcept {
    if (key_or_name.empty()) return 0;
    const std::string lower = util::ToLowerAscii(key_or_name);
    if (lower == "sanity" || lower == "1") return 1;
    if (lower == "water" || lower == "2") return 2;
    if (lower == "fire" || lower == "3") return 3;
    if (lower == "dark" || lower == "4") return 4;
    if (lower == "anger" || lower == "5") return 5;
    if (const auto it = key_to_id_.find(lower); it != key_to_id_.end()) {
        return it->second;
    }
    return 0;
}

std::string CustomEpSystem::ElementName(std::int32_t element_id) const {
    if (element_id >= 0 && element_id <= 5) {
        return std::string(ElementTypeName(element_id));
    }
    if (const auto it = defs_by_id_.find(element_id); it != defs_by_id_.end()) {
        return it->second.key;
    }
    return "CUSTOM_" + std::to_string(element_id);
}

const CustomElementDef* CustomEpSystem::FindElementDef(std::int32_t element_id) const noexcept {
    const auto it = defs_by_id_.find(element_id);
    return (it != defs_by_id_.end()) ? &it->second : nullptr;
}

void CustomEpSystem::SetIndependentBarsGlobal(bool enabled) noexcept {
    independent_bars_global_ = enabled;
    rules_.independent_bars = enabled;
    if (enabled) {
        rules_.scope = EpIndependentScope::All;
    }
    non_independent_entities_.clear();
    if (!enabled) {
        ReconcileNonIndependentEntities();
    }
    UpdateBusActiveFlag();
}

void CustomEpSystem::SetIndependentBarsForEntity(std::uint32_t entity_uid, bool enabled) {
    if (entity_uid == 0) return;
    if (enabled) {
        non_independent_entities_.erase(entity_uid);
        independent_entities_.insert(entity_uid);
    } else {
        independent_entities_.erase(entity_uid);
        if (independent_bars_global_ || HasAnyScopeRulesActive()) {
            non_independent_entities_.insert(entity_uid);
        }
        ReconcileNonIndependentEntities();
    }
    UpdateBusActiveFlag();
}

bool CustomEpSystem::IsIndependentBars(std::uint32_t entity_uid) const noexcept {
    if (entity_uid != 0) {
        if (non_independent_entities_.contains(entity_uid)) return false;
        if (independent_entities_.contains(entity_uid)) return true;
    }
    if (independent_bars_global_) return true;
    if (!HasAnyScopeRulesActive()) return false;
    if (rules_.scope == EpIndependentScope::All) return true;
    if (entity_uid == 0) return false;
    const auto it = entities_.find(entity_uid);
    if (it == entities_.end() || it->second.entity_side == 0) return false;
    if (rules_.scope == EpIndependentScope::Enemies) return it->second.entity_side == 2;
    if (rules_.scope == EpIndependentScope::Allies) return it->second.entity_side == 1;
    return false;
}

std::int32_t CustomEpSystem::ResolveEntitySide(Runtime& rt, Object* entity,
                                               std::uint32_t uid) const {
    if (entity) {
        const std::int32_t live_side = ReadEntitySideRaw(rt, entity);
        if (live_side != 0) {
            return live_side;
        }
    }
    if (uid != 0) {
        if (const auto it = entities_.find(uid); it != entities_.end()) {
            return it->second.entity_side;
        }
    }
    return 0;
}

bool CustomEpSystem::IsIndependentBars(Runtime& rt, Object* entity,
                                       std::uint32_t entity_uid) const {
    if (entity_uid != 0) {
        if (non_independent_entities_.contains(entity_uid)) return false;
        if (independent_entities_.contains(entity_uid)) return true;
    }
    if (independent_bars_global_) return true;
    if (!HasAnyScopeRulesActive()) return false;
    if (rules_.scope == EpIndependentScope::All) return true;
    const std::int32_t side = ResolveEntitySide(rt, entity, entity_uid);
    if (rules_.scope == EpIndependentScope::Enemies) return side == 2;
    if (rules_.scope == EpIndependentScope::Allies) return side == 1;
    return false;
}

std::uint64_t CustomEpSystem::ReadLogicalFrame(Runtime& rt) const {
    auto* bc_cls = rt.TryFindClass("Torappu.Battle", "BattleController");
    if (!bc_cls) return 0;
    const auto* m = rt.TryFindMethod(bc_cls, "get_fixedFrameCnt", 0, true);
    if (!m) return 0;
    const std::int32_t f = UnboxOr<std::int32_t>(rt, rt.Call(nullptr, m), 0);
    return (f > 0) ? static_cast<std::uint64_t>(f) : 0ULL;
}

void CustomEpSystem::NoteSlotEvent(EntityEpState& state, std::int32_t elem_id,
                                   std::uint64_t frame) noexcept {
    if (elem_id <= 0) return;
    state.last_event_elem_id = elem_id;
    state.last_event_frame = frame;
}

bool CustomEpSystem::IsBreakEventScopeActive(Runtime& rt, Object* target, std::uint32_t uid,
                                             const BreakEventFrame*& out_frame) const {
    out_frame = nullptr;
    if (break_event_stack_.empty() || uid == 0) return false;
    const auto& top = break_event_stack_.back();
    if (top.uid != uid) return false;
    if (top.is_before_finish && top.via_set_recovery_false) {
        // Once EPController.set_isInBreakRecovery(false) clears m_isInBreakRecovery before
        // emitting Event(43) and OnEPBreakFinish(), automatically deactivate BeforeFinish scope.
        if (!IsVanillaBreakingRaw(rt, target)) {
            return false;
        }
    }
    out_frame = &top;
    return true;
}

bool CustomEpSystem::BuffBeforeFinishHasTypeFilter(Runtime& rt, Object* buff) {
    if (!buff) return false;
    const std::string cache_key = BuildBuffFilterCacheKey(rt, buff);
    if (!cache_key.empty()) {
        if (const auto it = buff_before_finish_type_filter_cache_.find(cache_key);
            it != buff_before_finish_type_filter_cache_.end()) {
            return it->second;
        }
    }

    bool has_filter = false;
    try {
        Object* outer = ReadFieldObj(rt, buff, "m_actions");
        if (outer && rt.ArrayLength(outer) > static_cast<std::size_t>(kBuffEventOnBeforeEpBreakFinish)) {
            Object* inner = rt.ArrayGetValue(outer, static_cast<std::size_t>(kBuffEventOnBeforeEpBreakFinish));
            if (inner) {
                auto* action_node_cls = rt.TryFindClass("Torappu.Battle.Action", "ActionNode");
                auto* filter_type_cls =
                    rt.TryFindClass("Torappu.Battle.Action", "Nodes+FilterEPBreakRecoveryType");
                auto* is_in_break_cls =
                    rt.TryFindClass("Torappu.Battle.Action", "Nodes+IsTargetInEPBreakRecovery");
                const std::size_t len = rt.ArrayLength(inner);
                for (std::size_t i = 0; i < len; ++i) {
                    Object* node = rt.ArrayGetValue(inner, i);
                    if (ActionNodeTreeHasEpTypeFilter(rt, node, action_node_cls, filter_type_cls,
                                                      is_in_break_cls)) {
                        has_filter = true;
                        break;
                    }
                }
            }
        }
    } catch (const std::exception& e) {
        RecordError("BuffBeforeFinishHasTypeFilter", e.what());
    }

    if (!cache_key.empty()) {
        buff_before_finish_type_filter_cache_[cache_key] = has_filter;
    }
    return has_filter;
}

std::int32_t CustomEpSystem::ResolveBuffSingleStartElementFilter(Runtime& rt, Object* buff) {
    if (!buff) return 0;
    const std::string cache_key = BuildBuffFilterCacheKey(rt, buff);
    const StartElementFilterCacheEntry* entry_ptr = nullptr;
    StartElementFilterCacheEntry local_entry{};

    if (!cache_key.empty()) {
        if (const auto it = buff_start_elem_filter_cache_.find(cache_key);
            it != buff_start_elem_filter_cache_.end()) {
            entry_ptr = &it->second;
        }
    }

    if (!entry_ptr) {
        try {
            Object* outer = ReadFieldObj(rt, buff, "m_actions");
            if (outer) {
                const std::size_t outer_len = rt.ArrayLength(outer);
                auto* action_node_cls = rt.TryFindClass("Torappu.Battle.Action", "ActionNode");
                auto* filter_type_cls =
                    rt.TryFindClass("Torappu.Battle.Action", "Nodes+FilterEPBreakRecoveryType");
                auto* is_in_break_cls =
                    rt.TryFindClass("Torappu.Battle.Action", "Nodes+IsTargetInEPBreakRecovery");
                const std::array<std::int32_t, 3> elem_filter_events = {
                    kBuffEventOnEpBreakStart, kBuffEventOnBeforeEpBreakStart,
                    kBuffEventOnEpBreakFinish};

                const auto record_fixed = [&](std::int32_t elem) {
                    if (elem <= 0 || elem == 6) return;
                    if (local_entry.fixed_elem_id == 0) {
                        local_entry.fixed_elem_id = elem;
                    } else if (local_entry.fixed_elem_id != elem) {
                        local_entry.ambiguous = true;
                    }
                };

                std::set<Object*> visited;
                for (std::int32_t ev_idx : elem_filter_events) {
                    if (outer_len <= static_cast<std::size_t>(ev_idx)) continue;
                    Object* inner = rt.ArrayGetValue(outer, static_cast<std::size_t>(ev_idx));
                    if (!inner) continue;
                    const std::size_t len = rt.ArrayLength(inner);
                    for (std::size_t i = 0; i < len; ++i) {
                        Object* node = rt.ArrayGetValue(inner, i);
                        VisitActionNodeTree(
                            rt, node, action_node_cls, visited, 0,
                            [&](Object* cur, il2cpp::Class* cls) -> bool {
                                if (local_entry.ambiguous) return false;
                                if (filter_type_cls && rt.IsInstance(cur, filter_type_cls)) {
                                    const bool from_bb = rt.HasField(cls, "_readTypeFromBb") &&
                                                         rt.GetField<bool>(cur, "_readTypeFromBb");
                                    if (from_bb) {
                                        std::string bk;
                                        if (rt.HasField(cls, "_bbKey")) {
                                            bk = ReadStrOr(rt, rt.GetField<Object*>(cur, "_bbKey"));
                                        }
                                        if (!bk.empty()) {
                                            local_entry.bb_keys.push_back(std::move(bk));
                                        } else if (rt.HasField(cls, "_recoveryType")) {
                                            record_fixed(rt.GetField<std::int32_t>(cur, "_recoveryType"));
                                        }
                                    } else if (rt.HasField(cls, "_recoveryType")) {
                                        record_fixed(rt.GetField<std::int32_t>(cur, "_recoveryType"));
                                    }
                                } else if (is_in_break_cls && rt.IsInstance(cur, is_in_break_cls)) {
                                    if (rt.HasField(cls, "_checkRecoveryType") &&
                                        rt.GetField<bool>(cur, "_checkRecoveryType") &&
                                        rt.HasField(cls, "_elementType")) {
                                        record_fixed(rt.GetField<std::int32_t>(cur, "_elementType"));
                                    }
                                }
                                return !local_entry.ambiguous;
                            });
                    }
                }
            }
        } catch (const std::exception& e) {
            RecordError("ResolveBuffSingleStartElementFilter", e.what());
            local_entry = {};
        }

        if (!cache_key.empty()) {
            entry_ptr = &buff_start_elem_filter_cache_.emplace(cache_key, std::move(local_entry))
                             .first->second;
        } else {
            entry_ptr = &local_entry;
        }
    }

    if (!entry_ptr || entry_ptr->ambiguous) return 0;
    std::int32_t resolved = entry_ptr->fixed_elem_id;
    if (!entry_ptr->bb_keys.empty()) {
        Object* bb = ReadFieldObj(rt, buff, "m_blackboard");
        if (!bb) return 0;
        for (const auto& bk : entry_ptr->bb_keys) {
            try {
                Object* str_out = nullptr;
                std::array<void*, 2> bargs{rt.NewString(bk), &str_out};
                const bool ok = UnboxOr<bool>(
                    rt, rt.Call(bb, rt.FindBoundMethod(native::MethodId::BlackboardTryGetString), bargs),
                    false);
                if (!ok || !str_out) return 0;
                const std::int32_t e = ResolveElementId(ReadStrOr(rt, str_out));
                if (e <= 0 || e == 6) return 0;
                if (resolved == 0) {
                    resolved = e;
                } else if (resolved != e) {
                    return 0;
                }
            } catch (const std::exception& e) {
                RecordError("ResolveBuffSingleStartElementFilter.BB", e.what());
                return 0;
            }
        }
    }
    return resolved;
}

void CustomEpSystem::EmitEntityEpEvent(Runtime& rt, Object* owner, std::int32_t event_id,
                                       std::int32_t elem_id) {
    if (!owner) return;
    try {
        const auto* get_pool = rt.TryFindMethod(owner, "get_eventPool", 0);
        Object* pool = get_pool ? rt.Call(owner, get_pool) : nullptr;
        if (!pool) return;
        const auto* emit_m = rt.TryFindMethod(pool, "Emit", 2);
        if (!emit_m) return;
        auto* elem_cls = rt.TryFindClass("Torappu.Battle", "ElementType");
        Object* boxed_el = nullptr;
        if (elem_cls) {
            boxed_el = rt.New(elem_cls, false);
            if (boxed_el) {
                *static_cast<std::int32_t*>(rt.Unbox(boxed_el)) = elem_id;
            }
        }
        std::int32_t ev = event_id;
        std::array<void*, 2> args{&ev, boxed_el};
        rt.Call(pool, emit_m, args);
    } catch (const std::exception& e) {
        RecordError("EmitEntityEpEvent", e.what());
    }
}

void CustomEpSystem::RebuildControllerBreakBuffList(Runtime& rt, Object* ep_controller, Object* owner,
                                                    const EntityEpState& state,
                                                    bool preserve_existing) {
    if (!ep_controller || !owner) return;
    try {
        Object* list = ReadFieldObj(rt, ep_controller, "m_epBreakElementBuffs");
        Object* bc = rt.Call(owner, "get_buffContainer");
        if (!list || !bc) return;

        std::set<std::uint32_t> seen;
        std::vector<Object*> live_buffs;
        if (preserve_existing) {
            const std::int32_t cnt = UnboxOr<std::int32_t>(rt, rt.Call(list, "get_Count"), 0);
            for (std::int32_t i = 0; i < cnt; ++i) {
                std::int32_t idx = i;
                std::array<void*, 1> ia{&idx};
                Object* b = rt.Call(list, "get_Item", ia);
                if (!b) continue;
                if (!UnboxOr<bool>(rt, rt.Call(b, "get_isValid"), false)) continue;
                const std::uint32_t buid = ReadUid(rt, b);
                if (buid != 0 && seen.insert(buid).second) {
                    live_buffs.push_back(b);
                }
            }
        }
        for (std::int32_t e = 1; e <= 5; ++e) {
            const auto& slot = state.vanilla_breaks[static_cast<std::size_t>(e)];
            if (!slot.in_recovery) continue;
            for (std::uint32_t buid : slot.buff_uids) {
                if (buid == 0 || !seen.insert(buid).second) continue;
                std::uint32_t u = buid;
                std::array<void*, 1> ga{&u};
                Object* b = rt.Call(bc, rt.FindBoundMethod(native::MethodId::BuffContainerGetBuffByUid), ga);
                if (!b) continue;
                if (!UnboxOr<bool>(rt, rt.Call(b, "get_isValid"), false)) continue;
                live_buffs.push_back(b);
            }
        }

        if (const auto* clr = rt.TryFindMethod(list, "Clear", 0)) {
            rt.Call(list, clr);
        }
        if (const auto* add_m = rt.TryFindMethod(list, "Add", 1)) {
            for (Object* b : live_buffs) {
                std::array<void*, 1> aargs{b};
                rt.Call(list, add_m, aargs);
            }
        }
    } catch (const std::exception& e) {
        RecordError("RebuildControllerBreakBuffList", e.what());
    }
}

bool CustomEpSystem::IsAnyOtherBreakActive(const EntityEpState& state,
                                           std::int32_t exclude_elem_id) const noexcept {
    for (std::int32_t e = 1; e <= 5; ++e) {
        if (e == exclude_elem_id) continue;
        if (state.vanilla_breaks[static_cast<std::size_t>(e)].in_recovery) return true;
    }
    for (const auto& [cid, slot] : state.custom_bars) {
        if (cid == exclude_elem_id) continue;
        if (slot.in_recovery) return true;
    }
    return false;
}

std::int32_t CustomEpSystem::LatestActiveVanillaBreak(const EntityEpState& state) const noexcept {
    std::int32_t primary_elem = 0;
    std::uint64_t best_seq = 0;
    for (std::int32_t e = 1; e <= 5; ++e) {
        const auto& slot = state.vanilla_breaks[static_cast<std::size_t>(e)];
        if (slot.in_recovery && slot.break_seq >= best_seq) {
            best_seq = slot.break_seq;
            primary_elem = e;
        }
    }
    return primary_elem;
}

std::int32_t CustomEpSystem::LatestActiveAnyBreak(const EntityEpState& state) const noexcept {
    std::int32_t best_elem = 0;
    std::uint64_t best_seq = 0;
    for (std::int32_t e = 1; e <= 5; ++e) {
        const auto& slot = state.vanilla_breaks[static_cast<std::size_t>(e)];
        if (slot.in_recovery && slot.break_seq >= best_seq) {
            best_seq = slot.break_seq;
            best_elem = e;
        }
    }
    for (const auto& [cid, slot] : state.custom_bars) {
        if (slot.in_recovery && slot.break_seq >= best_seq) {
            best_seq = slot.break_seq;
            best_elem = cid;
        }
    }
    return best_elem;
}

bool CustomEpSystem::IsEntityAllyChar(Runtime& rt, Object* entity) const {
    if (!entity) return false;
    auto* char_cls = rt.TryFindClass("Torappu.Battle", "Character");
    if (!char_cls || !rt.IsInstance(entity, char_cls)) return false;
    return ReadEntitySideRaw(rt, entity) == 1;  // SideType.ALLY
}

FP CustomEpSystem::ReadEntityMaxEpFp(Runtime& rt, Object* entity) const {
    if (!entity) return FP::FromInt(1000);
    const auto* get_max = rt.TryFindMethod(entity, "get_maxEp", 0);
    if (!get_max) return FP::FromInt(1000);
    const FP max_ep = UnboxOr<FP>(rt, rt.Call(entity, get_max), FP::FromInt(1000));
    return (max_ep.raw > 0) ? max_ep : FP::FromInt(1000);
}

double CustomEpSystem::ReadEntityMaxEp(Runtime& rt, Object* entity) const {
    return ReadEntityMaxEpFp(rt, entity).AsDouble();
}

FP CustomEpSystem::ReadEntityBreakRecoverSpeedFp(Runtime& rt, Object* entity) const {
    if (!entity) return FP::One();
    const auto* get_spd = rt.TryFindMethod(entity, "get_epBreakRecoverSpeed", 0);
    if (!get_spd) return FP::One();
    const FP spd = UnboxOr<FP>(rt, rt.Call(entity, get_spd), FP::One());
    return (spd.raw >= 0) ? spd : FP::One();
}

FP CustomEpSystem::ReadEntityEpRecoveryPerSecFp(Runtime& rt, Object* entity) const {
    if (!entity) return FP::Zero();
    if (const auto* sum_m = rt.TryFindMethod(entity, "get_sumUpEpRecoveryPerSec", 0)) {
        const FP v = UnboxOr<FP>(rt, rt.Call(entity, sum_m), FP::Zero());
        return (v.raw > 0) ? v : FP::Zero();
    }
    const auto* get_attrs = rt.TryFindMethod(entity, "get_attributes", 0);
    Object* attrs = get_attrs ? rt.Call(entity, get_attrs) : nullptr;
    if (!attrs) return FP::Zero();
    std::int32_t attr_type = kAttrEpRecoveryPerSec;
    std::array<void*, 1> args{&attr_type};
    const FP v = UnboxOr<FP>(
        rt, rt.Call(attrs, rt.FindBoundMethod(native::MethodId::AttributesGetValueCall), args),
        FP::Zero());
    return (v.raw > 0) ? v : FP::Zero();
}

bool CustomEpSystem::IsEntityEpFreeAll(Runtime& rt, Object* entity) const {
    if (!entity) return false;
    const auto* m = rt.TryFindMethod(entity, "get_isEPFreeAll", 0);
    return m ? UnboxOr<bool>(rt, rt.Call(entity, m), false) : false;
}

void CustomEpSystem::SeedExistingVanillaBreakIfNeeded(Runtime& rt, Object* ep_controller,
                                                      EntityEpState& state) {
    if (!ep_controller) return;
    auto* ep_cls = rt.GetObjectClass(ep_controller);
    if (!rt.HasField(ep_cls, "m_isInBreakRecovery") ||
        !rt.GetField<bool>(ep_controller, "m_isInBreakRecovery")) {
        return;
    }
    if (!rt.HasField(ep_cls, "recoveryType")) return;
    const std::int32_t rec_type = rt.GetField<std::int32_t>(ep_controller, "recoveryType");
    if (rec_type < 1 || rec_type > 5) return;
    auto& slot = state.vanilla_breaks[static_cast<std::size_t>(rec_type)];
    if (slot.in_recovery) return;
    slot.in_recovery = true;
    slot.total_fp = rt.HasField(ep_cls, "m_epRecoverTotal")
                        ? rt.GetField<FP>(ep_controller, "m_epRecoverTotal")
                        : FP::Zero();
    slot.elapsed_fp = rt.HasField(ep_cls, "m_epRecoverElapsed")
                          ? rt.GetField<FP>(ep_controller, "m_epRecoverElapsed")
                          : FP::Zero();
    slot.break_seq = ++break_seq_counter_;
    CopyBuffUidsFromControllerList(rt, ep_controller, slot.buff_uids);
}

CustomEpSystem::CustomEpSlot& CustomEpSystem::EnsureCustomSlot(Runtime& rt, Object* entity,
                                                               std::uint32_t uid,
                                                               const CustomElementDef& def) {
    auto& st = entities_[uid];
    if (st.entity_id.empty()) st.entity_id = ReadEntityId(rt, entity);
    st.entity_side = ReadEntitySideRaw(rt, entity);
    auto& slot = st.custom_bars[def.element_id];
    const FP live_max =
        (def.max_ep_override > 0.0) ? FP::FromDouble(def.max_ep_override) : ReadEntityMaxEpFp(rt, entity);
    if (!slot.initialized) {
        slot.initialized = true;
        slot.max_ep_fp = live_max;
        slot.remaining_fp = live_max;
        slot.in_recovery = false;
        slot.total_fp = FP::Zero();
        slot.elapsed_fp = FP::Zero();
        slot.recover_accum_fp = FP::Zero();
    } else if (def.max_ep_override <= 0.0 && live_max.raw > 0 && slot.max_ep_fp.raw > 0 &&
               live_max.raw != slot.max_ep_fp.raw) {
        slot.remaining_fp = ScaleFpRatio(slot.remaining_fp, slot.max_ep_fp, live_max);
        slot.max_ep_fp = live_max;
    }
    return slot;
}

bool CustomEpSystem::IsElementBreaking(std::uint32_t entity_uid, std::int32_t element_id) const noexcept {
    if (entity_uid == 0 || element_id <= 0) return false;
    const auto it = entities_.find(entity_uid);
    if (it == entities_.end()) return false;
    if (element_id >= 1 && element_id <= 5) {
        return it->second.vanilla_breaks[static_cast<std::size_t>(element_id)].in_recovery;
    }
    if (const auto cit = it->second.custom_bars.find(element_id); cit != it->second.custom_bars.end()) {
        return cit->second.in_recovery;
    }
    return false;
}

bool CustomEpSystem::IsAnyElementBreaking(std::uint32_t entity_uid) const noexcept {
    if (entity_uid == 0) return false;
    const auto it = entities_.find(entity_uid);
    if (it == entities_.end()) return false;
    for (std::size_t i = 1; i <= 5; ++i) {
        if (it->second.vanilla_breaks[i].in_recovery) return true;
    }
    for (const auto& [cid, slot] : it->second.custom_bars) {
        (void)cid;
        if (slot.in_recovery) return true;
    }
    return false;
}

bool CustomEpSystem::IsAnyCustomElementBreaking(std::uint32_t entity_uid) const noexcept {
    if (entity_uid == 0) return false;
    const auto it = entities_.find(entity_uid);
    if (it == entities_.end()) return false;
    for (const auto& [cid, slot] : it->second.custom_bars) {
        (void)cid;
        if (slot.in_recovery) return true;
    }
    return false;
}

bool CustomEpSystem::IsVanillaBreakingRaw(Runtime& rt, Object* entity) const {
    if (!entity) return false;
    if (bus_) {
        return bus_->InvokeOriginalIsInEpBreakRecovery(entity);
    }
    if (Object* ep_ctrl = ReadFieldObj(rt, entity, "m_epController")) {
        if (rt.HasField(rt.GetObjectClass(ep_ctrl), "m_isInBreakRecovery")) {
            return rt.GetField<bool>(ep_ctrl, "m_isInBreakRecovery");
        }
    }
    return false;
}

std::optional<FP> CustomEpSystem::ComputeMinNonBreakingEpRatioFp(Runtime& rt, Object* entity,
                                                                 std::uint32_t uid,
                                                                 bool healable_only) const {
    if (!entity || uid == 0) return std::nullopt;
    const FP max_ep_fp = ReadEntityMaxEpFp(rt, entity);
    if (max_ep_fp.raw <= 0) return std::nullopt;

    std::optional<FP> min_ratio;
    for (std::int32_t e = 1; e <= 5; ++e) {
        if (IsElementBreaking(uid, e)) continue;
        const FP rem_fp = ReadVanillaEpSlotFp(rt, entity, e);
        const FP ratio_fp = FP::Clamp(FP::Div(rem_fp, max_ep_fp), FP::Zero(), FP::One());
        if (!min_ratio.has_value() || ratio_fp < *min_ratio) {
            min_ratio = ratio_fp;
        }
    }
    if (const auto custom_min =
            ComputeMinCustomEpRatioFp(rt, entity, uid, healable_only, /*skip_in_recovery=*/true)) {
        if (!min_ratio.has_value() || *custom_min < *min_ratio) {
            min_ratio = *custom_min;
        }
    }
    return min_ratio;
}

std::optional<double> CustomEpSystem::ComputeMinNonBreakingEpRatio(Runtime& rt, Object* entity,
                                                                   std::uint32_t uid,
                                                                   bool healable_only) const {
    const auto r = ComputeMinNonBreakingEpRatioFp(rt, entity, uid, healable_only);
    return r.has_value() ? std::optional<double>(r->AsDouble()) : std::nullopt;
}

std::optional<FP> CustomEpSystem::ComputeMinCustomEpRatioFp(Runtime& rt, Object* entity,
                                                            std::uint32_t uid, bool healable_only,
                                                            bool skip_in_recovery) const {
    if (uid == 0 || defs_by_id_.empty()) return std::nullopt;
    const auto it = entities_.find(uid);
    if (it == entities_.end() || it->second.custom_bars.empty()) return std::nullopt;

    std::optional<FP> live_max_opt;
    const auto get_live_max = [&]() -> FP {
        if (!live_max_opt.has_value()) {
            live_max_opt = ReadEntityMaxEpFp(rt, entity);
        }
        return *live_max_opt;
    };
    std::optional<FP> min_ratio;
    for (const auto& [cid, slot] : it->second.custom_bars) {
        if (!slot.initialized) continue;
        const auto* def = FindElementDef(cid);
        if (!def) continue;
        if (healable_only && !def->healable) continue;
        if (skip_in_recovery && slot.in_recovery) continue;

        FP cap = slot.max_ep_fp;
        FP rem = slot.remaining_fp;
        if (def->max_ep_override <= 0.0 && cap.raw > 0) {
            const FP live_max = get_live_max();
            if (live_max.raw > 0 && live_max.raw != cap.raw) {
                rem = ScaleFpRatio(rem, cap, live_max);
                cap = live_max;
            }
        }
        const FP ratio =
            (cap.raw > 0) ? FP::Clamp(FP::Div(rem, cap), FP::Zero(), FP::One()) : FP::One();
        if (!min_ratio.has_value() || ratio < *min_ratio) {
            min_ratio = ratio;
        }
    }
    return min_ratio;
}

std::optional<double> CustomEpSystem::ComputeMinCustomEpRatio(Runtime& rt, Object* entity,
                                                              std::uint32_t uid, bool healable_only,
                                                              bool skip_in_recovery) const {
    const auto r = ComputeMinCustomEpRatioFp(rt, entity, uid, healable_only, skip_in_recovery);
    return r.has_value() ? std::optional<double>(r->AsDouble()) : std::nullopt;
}

bool CustomEpSystem::AreCustomBarsFull(Runtime& rt, Object* entity, std::uint32_t uid) const {
    if (uid == 0 || defs_by_id_.empty()) return true;
    const auto it = entities_.find(uid);
    if (it == entities_.end() || it->second.custom_bars.empty()) return true;

    std::optional<FP> live_max_opt;
    const auto get_live_max = [&]() -> FP {
        if (!live_max_opt.has_value()) {
            live_max_opt = ReadEntityMaxEpFp(rt, entity);
        }
        return *live_max_opt;
    };
    for (const auto& [cid, slot] : it->second.custom_bars) {
        if (!slot.initialized) continue;
        if (slot.in_recovery) return false;
        const auto* def = FindElementDef(cid);
        FP cap = slot.max_ep_fp;
        FP rem = slot.remaining_fp;
        if (def && def->max_ep_override <= 0.0 && cap.raw > 0) {
            const FP live_max = get_live_max();
            if (live_max.raw > 0 && live_max.raw != cap.raw) {
                rem = ScaleFpRatio(rem, cap, live_max);
                cap = live_max;
            }
        }
        if (rem.AsDouble() < cap.AsDouble() - 1e-5) return false;
    }
    return true;
}

void CustomEpSystem::WriteAllVanillaEpSlotsDirectly(Runtime& rt, Object* entity, FP value) {
    if (!entity) return;
    Object* arr = ReadFieldObj(rt, entity, "m_epArray");
    if (!arr) return;
    const std::size_t len = rt.ArrayLength(arr);
    if (len <= 1) return;
    auto* fp_cls = rt.TryFindClass("Torappu", "FP", "Torappu.Common");
    if (!fp_cls) return;
    const FP max_ep = ReadEntityMaxEpFp(rt, entity);
    const FP fp_val = FP::Clamp(value, FP::Zero(), max_ep);
    Object* boxed = rt.New(fp_cls, false);
    *static_cast<FP*>(rt.Unbox(boxed)) = fp_val;
    for (std::size_t i = 1; i <= 5 && i < len; ++i) {
        rt.ArraySetValue(arr, i, boxed);
    }
}

void CustomEpSystem::SyncOtherBarsDuringCustomBreak(Runtime& rt, Object* entity, std::uint32_t uid,
                                                    std::int32_t breaking_elem_id,
                                                    FP progress_0_to_1) {
    if (!entity || uid == 0 || IsIndependentBars(rt, entity, uid)) return;
    const FP progress = FP::Clamp(progress_0_to_1, FP::Zero(), FP::One());
    for (const auto& [cid, def] : defs_by_id_) {
        if (cid == breaking_elem_id) continue;
        auto& other = EnsureCustomSlot(rt, entity, uid, def);
        if (!other.in_recovery) {
            other.remaining_fp = FP::Clamp(FP::Mul(other.max_ep_fp, progress), FP::Zero(), other.max_ep_fp);
            other.recover_accum_fp = FP::Zero();
        }
    }
    const FP max_ep = ReadEntityMaxEpFp(rt, entity);
    WriteAllVanillaEpSlotsDirectly(rt, entity, FP::Mul(max_ep, progress));
}

void CustomEpSystem::SyncCustomBarsWithVanillaRecovery(Runtime& rt, Object* ep_controller,
                                                       Object* owner, std::uint32_t uid) {
    if (!ep_controller || !owner || uid == 0 || defs_by_id_.empty() ||
        IsIndependentBars(rt, owner, uid)) {
        return;
    }
    const bool vanilla_in_rec = IsVanillaBreakingRaw(rt, owner);
    if (vanilla_in_rec) {
        auto* ep_cls = rt.GetObjectClass(ep_controller);
        const FP tot = rt.HasField(ep_cls, "m_epRecoverTotal")
                           ? rt.GetField<FP>(ep_controller, "m_epRecoverTotal")
                           : FP::Zero();
        const FP ela = rt.HasField(ep_cls, "m_epRecoverElapsed")
                           ? rt.GetField<FP>(ep_controller, "m_epRecoverElapsed")
                           : FP::Zero();
        const FP progress =
            (tot.raw > 0) ? FP::Clamp(FP::Div(ela, tot), FP::Zero(), FP::One()) : FP::One();
        auto& st = entities_[uid];
        if (st.entity_id.empty()) st.entity_id = ReadEntityId(rt, owner);
        if (st.entity_side == 0) st.entity_side = ReadEntitySideRaw(rt, owner);
        st.vanilla_synced_custom_bars = true;
        for (const auto& [cid, def] : defs_by_id_) {
            (void)cid;
            auto& slot = EnsureCustomSlot(rt, owner, uid, def);
            if (!slot.in_recovery) {
                slot.remaining_fp =
                    FP::Clamp(FP::Mul(slot.max_ep_fp, progress), FP::Zero(), slot.max_ep_fp);
                slot.recover_accum_fp = FP::Zero();
            }
        }
        return;
    }

    auto it = entities_.find(uid);
    if (it != entities_.end() && it->second.vanilla_synced_custom_bars) {
        it->second.vanilla_synced_custom_bars = false;
        for (auto& [cid, slot] : it->second.custom_bars) {
            (void)cid;
            if (slot.initialized && !slot.in_recovery) {
                slot.remaining_fp = slot.max_ep_fp;
                slot.recover_accum_fp = FP::Zero();
            }
        }
    }
}

double CustomEpSystem::DealElementDamage(Runtime& rt, Object* source, Object* target,
                                         std::int32_t element_id, double raw_value,
                                         std::optional<bool> apply_resistance_override) {
    if (!bus_ || !target || element_id <= 0 || raw_value <= 0.0) return 0.0;
    if (!source) source = target;
    try {
        std::array<void*, 1> valid_args{target};
        const bool valid = UnboxOr<bool>(
            rt, rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::CheckElementModifierValid), valid_args),
            false);
        if (!valid) return 0.0;

        bool apply_res = true;
        if (apply_resistance_override.has_value()) {
            apply_res = *apply_resistance_override;
        } else if (const auto* def = FindElementDef(element_id)) {
            apply_res = def->respect_ep_resistance;
        }

        FP final_ep = FP::FromDouble(raw_value);
        if (apply_res) {
            std::array<void*, 2> calc_args{&final_ep, target};
            Object* calc_box = rt.Call(
                nullptr, rt.FindBoundMethod(native::MethodId::CalculateElementDamageValue), calc_args);
            final_ep = UnboxOr<FP>(rt, calc_box, final_ep);
        }
        if (final_ep.raw <= 0) return 0.0;

        std::int32_t el = element_id;
        std::array<void*, 4> mod_args{&final_ep, source, target, &el};
        Object* mod_box = rt.Call(
            nullptr, rt.FindBoundMethod(native::MethodId::NewElementDamageModifierAfterCalc), mod_args);
        Modifier mod = UnboxOr<Modifier>(rt, mod_box, Modifier{});
        ScopedBattleContextSource ctx_guard(rt, source);
        const bool applied = bus_->InvokeApplyModifier(target, mod, false);
        if (!applied || mod.IsCancelled()) return 0.0;
        const double real_abs = std::abs(mod.real_delta.AsDouble());
        return (real_abs > 0.0) ? real_abs : mod.m_value.AsDouble();
    } catch (const std::exception& e) {
        RecordError("DealElementDamage", e.what());
        return 0.0;
    }
}

double CustomEpSystem::DealElementHeal(Runtime& rt, Object* source, Object* target,
                                       double value, bool is_cont) {
    if (!bus_ || !target || value <= 0.0) return 0.0;
    if (!source) source = target;
    try {
        FP val_fp = FP::FromDouble(value);
        bool cont = is_cont;
        std::array<void*, 4> args{&val_fp, source, target, &cont};
        Object* mod_box = rt.Call(
            nullptr, rt.FindBoundMethod(native::MethodId::NewElementHealModifier), args);
        Modifier mod = UnboxOr<Modifier>(rt, mod_box, Modifier{});
        ScopedBattleContextSource ctx_guard(rt, source);
        const bool applied = bus_->InvokeApplyModifier(target, mod, false);
        if (!applied || mod.IsCancelled()) return 0.0;
        return std::max(0.0, mod.real_delta.AsDouble());
    } catch (const std::exception& e) {
        RecordError("DealElementHeal", e.what());
        return 0.0;
    }
}

bool CustomEpSystem::ReduceBreakCooldown(Runtime& rt, Object* target, double delta_seconds) {
    if (!target || delta_seconds <= 0.0) return false;
    try {
        Object* ep_ctrl = rt.GetField<Object*>(target, "m_epController");
        if (!ep_ctrl) return false;
        FP delta_fp = FP::FromDouble(delta_seconds);
        std::array<void*, 1> args{&delta_fp};
        rt.Call(ep_ctrl, "ReduceEpBreakCooldownDuration", args);
        return true;
    } catch (const std::exception& e) {
        RecordError("ReduceBreakCooldown", e.what());
        return false;
    }
}

void CustomEpSystem::TriggerCustomBreak(Runtime& rt, Object* entity, Object* source,
                                        std::uint32_t uid, const CustomElementDef& def) {
    const bool is_ally_char = IsEntityAllyChar(rt, entity);
    const float duration = is_ally_char ? def.char_break_duration : def.enemy_break_duration;
    const auto& buff_keys = is_ally_char ? def.char_break_buffs : def.enemy_break_buffs;
    const FP total_dur_fp = FP::FromFloat(std::max(0.0f, duration));
    const bool indep = IsIndependentBars(rt, entity, uid);
    const std::uint64_t frame = ReadLogicalFrame(rt);

    {
        auto& slot = EnsureCustomSlot(rt, entity, uid, def);
        slot.remaining_fp = FP::Zero();
        slot.in_recovery = true;
        slot.total_fp = total_dur_fp;
        slot.elapsed_fp = FP::Zero();
        slot.recover_accum_fp = FP::Zero();
        slot.break_seq = ++break_seq_counter_;
        ++slot.break_count;
        ++total_custom_breaks_;
        slot.pending_break_anim = true;
        slot.pending_hit_anim = false;
        slot.buff_uids.clear();
        NoteSlotEvent(entities_[uid], def.element_id, frame);
    }

    // Default (non-independent) mode: mirror vanilla SetAllEpInternal(0) symmetry.
    if (!indep) {
        SyncOtherBarsDuringCustomBreak(rt, entity, uid, def.element_id,
                                       (total_dur_fp.raw > 0) ? FP::Zero() : FP::One());
        if (Object* ep_ctrl = ReadFieldObj(rt, entity, "m_epController")) {
            if (rt.HasField(rt.GetObjectClass(ep_ctrl), "recoveryType")) {
                std::int32_t none_type = 0;
                rt.SetField(ep_ctrl, "recoveryType", &none_type, sizeof(none_type));
            }
        }
    }

    try {
        if (Object* buff_container = rt.Call(entity, "get_buffContainer")) {
            const bool strict_start = indep && !rules_.retrigger_active_break_listeners;
            std::optional<ScopedBreakEvent> guard;
            if (strict_start) {
                guard.emplace(break_event_stack_,
                              BreakEventFrame{uid, def.element_id, false, false, false, true, false});
            }
            rt.Call(buff_container, "OnBeforeEPBreakStart");
        }
    } catch (const std::exception& e) {
        RecordError("TriggerCustomBreak.BeforeStart", e.what());
    }

    if (!IsEntityAlive(rt, entity) || !entities_.contains(uid)) return;

    // Spawn configured break buffs with `ep_break_duration` blackboard (matching `_CreateBrokenBuff`).
    std::vector<std::uint32_t> spawned_uids;
    if (!buff_keys.empty()) {
        Object* bb = nullptr;
        try {
            bb = rt.New(rt.FindClass("Torappu", "Blackboard"), true);
            float dur_f = duration;
            std::array<void*, 2> aa{rt.NewString("ep_break_duration"), &dur_f};
            rt.Call(bb, rt.FindBoundMethod(native::MethodId::AssignBlackboardFloat), aa);
        } catch (const std::exception& e) {
            RecordError("TriggerCustomBreak.Blackboard", e.what());
        }
        auto& inj = CustomRuntime::Instance().Injector();
        inj.EnsureBuffDbSynced(rt);
        Object* src = source ? source : entity;
        for (const auto& bkey : buff_keys) {
            if (bkey.empty()) continue;
            if (!IsEntityAlive(rt, entity) || !entities_.contains(uid)) break;
            try {
                Object* b = nullptr;
                if (Object* bd = inj.FindCustomBuffData(rt, bkey)) {
                    std::array<void*, 7> args{bd, src, nullptr, bb, nullptr, nullptr, nullptr};
                    b = rt.Call(entity, rt.FindBoundMethod(native::MethodId::EntityAddBuffData), args);
                } else {
                    Object* ks = rt.NewString(bkey);
                    std::array<void*, 4> args{ks, src, nullptr, bb};
                    b = rt.Call(entity, rt.FindBoundMethod(native::MethodId::EntityAddBuffById), args);
                }
                if (b) {
                    if (rt.HasField(rt.GetObjectClass(b), "m_isEpBreakBuff")) {
                        bool is_ep_brk = true;
                        rt.SetField(b, "m_isEpBreakBuff", &is_ep_brk, sizeof(is_ep_brk));
                    }
                    const std::uint32_t buid = ReadUid(rt, b);
                    if (buid != 0) spawned_uids.push_back(buid);
                }
            } catch (const std::exception& e) {
                RecordError("TriggerCustomBreak.AddBuff", bkey + ": " + e.what());
            }
        }
    }

    if (!IsEntityAlive(rt, entity) || !entities_.contains(uid)) return;

    if (auto it = entities_.find(uid); it != entities_.end()) {
        if (auto cit = it->second.custom_bars.find(def.element_id); cit != it->second.custom_bars.end()) {
            cit->second.buff_uids = std::move(spawned_uids);
        }
    }

    // Optional instant burst damage routed through BattleFormula.CalculateDamage.
    const double burst_dmg = is_ally_char ? def.char_break_damage : def.enemy_break_damage;
    if (burst_dmg > 0.0 && bus_) {
        try {
            const FP raw_fp = FP::FromDouble(burst_dmg);
            const std::int32_t dtype = (def.break_damage_type > 0)
                                           ? def.break_damage_type
                                           : static_cast<std::int32_t>(DamageType::Element);
            Object* src = source ? source : entity;

            AttackInfo info{};
            info.damage_type = dtype;
            info.origin_atk = raw_fp;
            info.atk = raw_fp;
            info.atk_scale = FP::One();
            info.atk_addition = FP::Zero();

            bool trig_target = true;
            bool trig_source = (source != nullptr);
            std::array<void*, 5> calc_args{entity, src, &trig_target, &trig_source, &info};
            Object* calc_box = rt.Call(
                nullptr, rt.FindBoundMethod(native::MethodId::CalculateDamageWithEvent), calc_args);
            FP final_dmg = UnboxOr<FP>(rt, calc_box, raw_fp);

            std::int32_t eff_dtype = info.damage_type;
            std::int32_t aw = static_cast<std::int32_t>(SourceApplyWay::None);
            std::int32_t at = static_cast<std::int32_t>(SourceAttackType::Buff);
            FP orig_atk = info.origin_atk;
            std::array<void*, 7> args{&final_dmg, &eff_dtype, &aw, src, entity, &at, &orig_atk};
            Object* box = rt.Call(
                nullptr, rt.FindBoundMethod(native::MethodId::NewDamageModifierAfterCalc), args);
            Modifier dmg_mod = UnboxOr<Modifier>(rt, box, Modifier{});
            ScopedBattleContextSource ctx_guard(rt, source);
            bus_->InvokeApplyModifier(entity, dmg_mod, false);
        } catch (const std::exception& e) {
            RecordError("TriggerCustomBreak.BreakDamage", e.what());
        }
    }

    if (!IsEntityAlive(rt, entity) || !entities_.contains(uid)) return;

    try {
        if (Object* buff_container = rt.Call(entity, "get_buffContainer")) {
            const bool strict_start = indep && !rules_.retrigger_active_break_listeners;
            std::optional<ScopedBreakEvent> guard;
            if (strict_start) {
                guard.emplace(break_event_stack_,
                              BreakEventFrame{uid, def.element_id, false, false, false, true, false});
            }
            rt.Call(buff_container, "OnEPBreakStart");
        }
    } catch (const std::exception& e) {
        RecordError("TriggerCustomBreak.Start", e.what());
    }

    // Notify BattleTracer & ScriptEngine (ark.on("elementBreak", ...)) via BattleHookBus!
    if (bus_) {
        Object* ep_ctrl = ReadFieldObj(rt, entity, "m_epController");
        bus_->NotifyElementBreak(ep_ctrl, def.element_id, false);
    }

    if (total_dur_fp.raw <= 0 && IsEntityAlive(rt, entity) && entities_.contains(uid)) {
        FinishCustomBreakSlot(rt, entity, uid, def.element_id);
    }
}

void CustomEpSystem::SyncPrimaryVanillaController(Runtime& rt, Object* ep_controller,
                                                  const EntityEpState& state) const {
    if (!ep_controller) return;
    const std::int32_t primary_elem = LatestActiveVanillaBreak(state);
    auto* ep_cls = rt.GetObjectClass(ep_controller);
    if (primary_elem != 0) {
        const auto& slot = state.vanilla_breaks[static_cast<std::size_t>(primary_elem)];
        if (rt.HasField(ep_cls, "recoveryType")) {
            std::int32_t p = primary_elem;
            rt.SetField(ep_controller, "recoveryType", &p, sizeof(p));
        }
        if (rt.HasField(ep_cls, "m_epRecoverTotal")) {
            FP tot = slot.total_fp;
            rt.SetField(ep_controller, "m_epRecoverTotal", &tot, sizeof(tot));
        }
        if (rt.HasField(ep_cls, "m_epRecoverElapsed")) {
            FP ela = slot.elapsed_fp;
            rt.SetField(ep_controller, "m_epRecoverElapsed", &ela, sizeof(ela));
        }
    } else {
        FP z = FP::Zero();
        if (rt.HasField(ep_cls, "m_epRecoverTotal")) {
            rt.SetField(ep_controller, "m_epRecoverTotal", &z, sizeof(z));
        }
        if (rt.HasField(ep_cls, "m_epRecoverElapsed")) {
            rt.SetField(ep_controller, "m_epRecoverElapsed", &z, sizeof(z));
        }
    }
}

void CustomEpSystem::FinishVanillaBreakSlot(Runtime& rt, Object* ep_controller, Object* owner,
                                            std::uint32_t uid, std::int32_t elem_id, FP max_ep_fp) {
    if (!bus_ || elem_id < 1 || elem_id > 5) return;
    bool any_other = false;
    {
        auto it = entities_.find(uid);
        if (it == entities_.end()) return;
        if (!it->second.vanilla_breaks[static_cast<std::size_t>(elem_id)].in_recovery) return;
        any_other = IsAnyOtherBreakActive(it->second, elem_id);
    }

    // Restore ONLY this element's bar in m_epArray (never touches other concurrent bars).
    bus_->InvokeOriginalSetEpInternal(owner, max_ep_fp, true, elem_id);
    if (!IsEntityAlive(rt, owner) || !entities_.contains(uid)) return;

    if (any_other) {
        // Scheme 2A partial finish:
        // 1. Keep slot.in_recovery == true while firing OnBeforeEPBreakFinish under BeforeFinish(elem_id, partial=true).
        //    Type-filtered listeners match ONLY elem_id; unfiltered listeners defer until last break ends.
        if (ep_controller && rt.HasField(rt.GetObjectClass(ep_controller), "recoveryType")) {
            std::int32_t el = elem_id;
            rt.SetField(ep_controller, "recoveryType", &el, sizeof(el));
        }
        {
            ScopedBreakEvent scope(
                break_event_stack_,
                BreakEventFrame{uid, elem_id, /*is_before_finish=*/true, /*is_finish=*/false,
                                /*partial_finish=*/true, false, false});
            CallBuffContainerBeforeEpBreakFinish(rt, owner);
        }

        // 2. Re-lookup & flip ONLY this slot off; sync controller mirror to remaining active vanilla breaks.
        auto it_post = entities_.find(uid);
        if (it_post == entities_.end() || !IsEntityAlive(rt, owner)) {
            return;
        }
        {
            auto& live_slot = it_post->second.vanilla_breaks[static_cast<std::size_t>(elem_id)];
            live_slot.in_recovery = false;
            live_slot.total_fp = FP::Zero();
            live_slot.elapsed_fp = FP::Zero();
            live_slot.buff_uids.clear();
            RebuildControllerBreakBuffList(rt, ep_controller, owner, it_post->second);
            SyncPrimaryVanillaController(rt, ep_controller, it_post->second);
        }

        // 3. Emit per-element Entity.Event(43), run element-bound OnEPBreakFinish under partial_finish=true,
        //    and notify BattleHookBus elementBreakEnd.
        EmitEntityEpEvent(rt, owner, kEntityEventOnEpBreakFinish, elem_id);
        if (IsEntityAlive(rt, owner)) {
            ScopedBreakEvent scope(
                break_event_stack_,
                BreakEventFrame{uid, elem_id, /*is_before_finish=*/false, /*is_finish=*/true,
                                /*partial_finish=*/true, false, false});
            CallBuffContainerEpBreakFinish(rt, owner);
        }
        bus_->NotifyElementBreakEnd(ep_controller, elem_id);
        return;
    }

    // Last concurrent break finishing on this entity!
    if (ep_controller && rt.HasField(rt.GetObjectClass(ep_controller), "recoveryType")) {
        std::int32_t el = elem_id;
        rt.SetField(ep_controller, "recoveryType", &el, sizeof(el));
    }

    const bool ctrl_flag =
        ep_controller && rt.HasField(rt.GetObjectClass(ep_controller), "m_isInBreakRecovery") &&
        rt.GetField<bool>(ep_controller, "m_isInBreakRecovery");
    if (ctrl_flag) {
        if (auto it = entities_.find(uid); it != entities_.end()) {
            auto& slot = it->second.vanilla_breaks[static_cast<std::size_t>(elem_id)];
            slot.in_recovery = false;
            slot.total_fp = FP::Zero();
            slot.elapsed_fp = FP::Zero();
            slot.buff_uids.clear();
        }
        // set_isInBreakRecovery(false) runs:
        //   OnBeforeEPBreakFinish (while m_isInBreakRecovery==true -> BeforeFinish scope active) ->
        //   m_isInBreakRecovery=false (BeforeFinish deactivates; OnEPBreakFinish filter activates) ->
        //   Event(43, elem_id) -> OnEPBreakFinish() -> m_epBreakElementBuffs.Clear().
        ScopedBreakEvent scope(
            break_event_stack_,
            BreakEventFrame{uid, elem_id, /*is_before_finish=*/true, /*is_finish=*/true,
                            /*partial_finish=*/false, false, /*via_set_recovery_false=*/true});
        try {
            bool flag = false;
            std::array<void*, 1> args{&flag};
            rt.Call(ep_controller, rt.FindBoundMethod(native::MethodId::EpControllerSetInBreakRecovery),
                    args);
        } catch (const std::exception& e) {
            RecordError("FinishVanillaBreakSlot.SetRecoveryFalse", e.what());
        }
    } else {
        // Keep slot.in_recovery == true until AFTER OnBeforeEPBreakFinish so isInEpBreakRecovery stays true.
        {
            ScopedBreakEvent scope(
                break_event_stack_,
                BreakEventFrame{uid, elem_id, /*is_before_finish=*/true, /*is_finish=*/false,
                                /*partial_finish=*/false, false, false});
            CallBuffContainerBeforeEpBreakFinish(rt, owner);
        }
        auto it_post = entities_.find(uid);
        if (it_post == entities_.end() || !IsEntityAlive(rt, owner)) {
            return;
        }
        {
            auto& live_slot = it_post->second.vanilla_breaks[static_cast<std::size_t>(elem_id)];
            live_slot.in_recovery = false;
            live_slot.total_fp = FP::Zero();
            live_slot.elapsed_fp = FP::Zero();
            live_slot.buff_uids.clear();
        }
        EmitEntityEpEvent(rt, owner, kEntityEventOnEpBreakFinish, elem_id);
        if (IsEntityAlive(rt, owner)) {
            ScopedBreakEvent scope(
                break_event_stack_,
                BreakEventFrame{uid, elem_id, /*is_before_finish=*/false, /*is_finish=*/true,
                                /*partial_finish=*/false, false, false});
            CallBuffContainerEpBreakFinish(rt, owner);
        }
    }

    if (auto it = entities_.find(uid); it != entities_.end()) {
        SyncPrimaryVanillaController(rt, ep_controller, it->second);
    }
    bus_->NotifyElementBreakEnd(ep_controller, elem_id);
}

void CustomEpSystem::FinishCustomBreakSlot(Runtime& rt, Object* entity, std::uint32_t uid,
                                           std::int32_t cid) {
    bool indep = false;
    bool any_other = false;
    {
        auto it = entities_.find(uid);
        if (it == entities_.end()) return;
        auto cit = it->second.custom_bars.find(cid);
        if (cit == it->second.custom_bars.end() || !cit->second.in_recovery) return;
        indep = IsIndependentBars(rt, entity, uid);
        any_other = indep ? IsAnyOtherBreakActive(it->second, cid) : false;
    }

    Object* ep_ctrl = ReadFieldObj(rt, entity, "m_epController");

    if (any_other) {
        {
            ScopedBreakEvent scope(
                break_event_stack_,
                BreakEventFrame{uid, cid, /*is_before_finish=*/true, /*is_finish=*/false,
                                /*partial_finish=*/true, false, false});
            CallBuffContainerBeforeEpBreakFinish(rt, entity);
        }
        auto it_post = entities_.find(uid);
        if (it_post == entities_.end() || !IsEntityAlive(rt, entity)) {
            return;
        }
        if (auto cit_post = it_post->second.custom_bars.find(cid);
            cit_post != it_post->second.custom_bars.end()) {
            cit_post->second.remaining_fp = cit_post->second.max_ep_fp;
            cit_post->second.in_recovery = false;
            cit_post->second.total_fp = FP::Zero();
            cit_post->second.elapsed_fp = FP::Zero();
            cit_post->second.buff_uids.clear();
        }
        if (IsEntityAlive(rt, entity)) {
            ScopedBreakEvent scope(
                break_event_stack_,
                BreakEventFrame{uid, cid, /*is_before_finish=*/false, /*is_finish=*/true,
                                /*partial_finish=*/true, false, false});
            CallBuffContainerEpBreakFinish(rt, entity);
        }
        if (bus_) {
            bus_->NotifyElementBreakEnd(ep_ctrl, cid);
        }
        return;
    }

    // Last concurrent break (or non-independent single custom break) finishing.
    const bool ctrl_flag =
        indep && ep_ctrl && rt.HasField(rt.GetObjectClass(ep_ctrl), "m_isInBreakRecovery") &&
        rt.GetField<bool>(ep_ctrl, "m_isInBreakRecovery");

    if (ctrl_flag) {
        if (auto it = entities_.find(uid); it != entities_.end()) {
            if (auto cit = it->second.custom_bars.find(cid); cit != it->second.custom_bars.end()) {
                cit->second.remaining_fp = cit->second.max_ep_fp;
                cit->second.in_recovery = false;
                cit->second.total_fp = FP::Zero();
                cit->second.elapsed_fp = FP::Zero();
                cit->second.buff_uids.clear();
            }
        }
        if (rt.HasField(rt.GetObjectClass(ep_ctrl), "recoveryType")) {
            std::int32_t none_type = 0;
            rt.SetField(ep_ctrl, "recoveryType", &none_type, sizeof(none_type));
        }
        ScopedBreakEvent scope(
            break_event_stack_,
            BreakEventFrame{uid, cid, /*is_before_finish=*/true, /*is_finish=*/true,
                            /*partial_finish=*/false, false, /*via_set_recovery_false=*/true});
        try {
            bool flag = false;
            std::array<void*, 1> args{&flag};
            rt.Call(ep_ctrl, rt.FindBoundMethod(native::MethodId::EpControllerSetInBreakRecovery), args);
        } catch (const std::exception& e) {
            RecordError("FinishCustomBreakSlot.SetRecoveryFalse", e.what());
        }
    } else {
        // Keep slot.in_recovery == true until AFTER OnBeforeEPBreakFinish so isInEpBreakRecovery stays true.
        {
            ScopedBreakEvent scope(
                break_event_stack_,
                BreakEventFrame{uid, cid, /*is_before_finish=*/true, /*is_finish=*/false,
                                /*partial_finish=*/false, false, false});
            CallBuffContainerBeforeEpBreakFinish(rt, entity);
        }
        auto it_post = entities_.find(uid);
        if (it_post == entities_.end() || !IsEntityAlive(rt, entity)) {
            return;
        }
        if (auto cit_post = it_post->second.custom_bars.find(cid);
            cit_post != it_post->second.custom_bars.end()) {
            cit_post->second.remaining_fp = cit_post->second.max_ep_fp;
            cit_post->second.in_recovery = false;
            cit_post->second.total_fp = FP::Zero();
            cit_post->second.elapsed_fp = FP::Zero();
            cit_post->second.buff_uids.clear();
        }
        if (!indep) {
            SyncOtherBarsDuringCustomBreak(rt, entity, uid, cid, FP::One());
        }
        if (IsEntityAlive(rt, entity)) {
            ScopedBreakEvent scope(
                break_event_stack_,
                BreakEventFrame{uid, cid, /*is_before_finish=*/false, /*is_finish=*/true,
                                /*partial_finish=*/false, false, false});
            CallBuffContainerEpBreakFinish(rt, entity);
        }
    }

    if (bus_) {
        bus_->NotifyElementBreakEnd(ep_ctrl, cid);
    }
}

void CustomEpSystem::TickCustomBars(Runtime& rt, Object* entity, std::uint32_t uid, FP dt_scaled_fp) {
    auto it = entities_.find(uid);
    if (it == entities_.end() || it->second.custom_bars.empty()) return;

    std::vector<std::int32_t> active_cids;
    for (const auto& [cid, slot] : it->second.custom_bars) {
        if (slot.in_recovery) active_cids.push_back(cid);
    }
    if (active_cids.empty()) return;

    const bool indep = IsIndependentBars(rt, entity, uid);
    for (std::int32_t cid : active_cids) {
        auto it_cur = entities_.find(uid);
        if (it_cur == entities_.end()) return;
        auto cit = it_cur->second.custom_bars.find(cid);
        if (cit == it_cur->second.custom_bars.end() || !cit->second.in_recovery) continue;
        auto& slot = cit->second;

        if (slot.total_fp.raw <= 0) {
            FinishCustomBreakSlot(rt, entity, uid, cid);
            continue;
        }
        slot.elapsed_fp = slot.elapsed_fp + dt_scaled_fp;
        if (slot.elapsed_fp < slot.total_fp) {
            const FP progress = FP::Clamp(FP::Div(slot.elapsed_fp, slot.total_fp), FP::Zero(), FP::One());
            slot.remaining_fp = FP::Clamp(FP::Mul(slot.max_ep_fp, progress), FP::Zero(), slot.max_ep_fp);
            if (!indep) SyncOtherBarsDuringCustomBreak(rt, entity, uid, cid, progress);
        } else {
            FinishCustomBreakSlot(rt, entity, uid, cid);
        }
    }
}

std::vector<std::uint32_t> CustomEpSystem::SubtractBuffRemainingTimes(
    Runtime& rt, Object* owner, std::vector<std::uint32_t> buff_uids, FP delta_fp) {
    std::vector<std::uint32_t> alive_uids;
    if (!owner || buff_uids.empty()) return alive_uids;
    try {
        Object* bc = rt.Call(owner, "get_buffContainer");
        if (!bc) return alive_uids;
        alive_uids.reserve(buff_uids.size());
        for (std::uint32_t buid : buff_uids) {
            if (!IsEntityAlive(rt, owner)) break;
            std::uint32_t u = buid;
            std::array<void*, 1> ga{&u};
            Object* b = rt.Call(bc, rt.FindBoundMethod(native::MethodId::BuffContainerGetBuffByUid), ga);
            if (!b) continue;
            if (!UnboxOr<bool>(rt, rt.Call(b, "get_isValid"), false)) continue;
            FP d = delta_fp;
            std::array<void*, 1> sa{&d};
            rt.Call(b, rt.FindBoundMethod(native::MethodId::BuffSubtractRemainingTime), sa);
            if (IsEntityAlive(rt, owner) && UnboxOr<bool>(rt, rt.Call(b, "get_isValid"), false)) {
                alive_uids.push_back(buid);
            }
        }
    } catch (const std::exception& e) {
        RecordError("SubtractBuffRemainingTimes", e.what());
    }
    return alive_uids;
}

// ============================================================================
// IBattleHookListener Implementations
// ============================================================================

void CustomEpSystem::OnBeforeApplyModifier(ApplyModifierContext& ctx) {
    if (!bus_ || !bus_->Runtime() || !ctx.target || !ctx.modifier || ctx.force) return;
    Modifier& mod = *ctx.modifier;
    if (!mod.IsElementDamage() || mod.IsCancelled()) return;

    auto& rt = *bus_->Runtime();
    const std::uint32_t uid = ReadUid(rt, ctx.target);
    if (uid == 0) return;
    const bool indep = IsIndependentBars(rt, ctx.target, uid);

    // Default (non-independent) mode symmetric mutual exclusion:
    // Cancel ALL incoming EP damage BEFORE OnTakeEPDamage shields waste charges.
    if (!indep && IsAnyCustomElementBreaking(uid)) {
        mod.delta_type = static_cast<std::int32_t>(ModifierDeltaType::Cancelled);
        mod.cancel_reason = static_cast<std::int32_t>(CancelReason::None);
        return;
    }

    // If independent_bars=true but concurrent_breaks=false, block damage while ANY break is active.
    if (indep && !rules_.concurrent_breaks && IsAnyElementBreaking(uid)) {
        mod.delta_type = static_cast<std::int32_t>(ModifierDeltaType::Cancelled);
        mod.cancel_reason = static_cast<std::int32_t>(CancelReason::None);
        return;
    }

    // Cancel EP damage BEFORE OnTakeEPDamage shields execute if THIS specific element bar is
    // already in break recovery (protects BlockElementDamage shield charges!).
    if (mod.element_type >= kCustomElementIdBase) {
        if (IsElementBreaking(uid, mod.element_type)) {
            mod.delta_type = static_cast<std::int32_t>(ModifierDeltaType::Cancelled);
            mod.cancel_reason = static_cast<std::int32_t>(CancelReason::None);
        }
    } else if (mod.element_type >= 1 && mod.element_type <= 5 && indep) {
        if (IsElementBreaking(uid, mod.element_type)) {
            mod.delta_type = static_cast<std::int32_t>(ModifierDeltaType::Cancelled);
            mod.cancel_reason = static_cast<std::int32_t>(CancelReason::None);
        }
    }
}

void CustomEpSystem::OnElementBreak(Object* ep_controller, std::int32_t element_type,
                                    bool was_in_break_recovery) {
    if (!bus_ || !bus_->Runtime() || !ep_controller || was_in_break_recovery) return;
    if (element_type < 1 || element_type > 5 || defs_by_id_.empty()) return;

    auto& rt = *bus_->Runtime();
    Object* owner = ReadFieldObj(rt, ep_controller, "m_owner");
    if (!owner) return;
    const std::uint32_t uid = ReadUid(rt, owner);
    if (uid == 0 || IsIndependentBars(rt, owner, uid)) return;

    // Default (non-independent) mode: mirror vanilla break onto custom 100+ bars.
    SyncCustomBarsWithVanillaRecovery(rt, ep_controller, owner, uid);
}

void CustomEpSystem::OnEntityFinish(Object* entity, std::int32_t /*reason*/) {
    if (!bus_ || !bus_->Runtime() || !entity) return;
    const std::uint32_t uid = ReadUid(*bus_->Runtime(), entity);
    if (uid == 0) return;
    entities_.erase(uid);
    independent_entities_.erase(uid);
    non_independent_entities_.erase(uid);
    UpdateBusActiveFlag();
}

void CustomEpSystem::OnAfterEpControllerReset(Object* /*ep_controller*/, Object* owner) {
    if (!bus_ || !bus_->Runtime() || !owner) return;
    const std::uint32_t uid = ReadUid(*bus_->Runtime(), owner);
    if (uid == 0) return;
    entities_.erase(uid);
}

void CustomEpSystem::OnBeforeEpControllerFinish(Object* ep_controller) {
    if (!bus_ || !bus_->Runtime() || !ep_controller) return;
    auto& rt = *bus_->Runtime();
    Object* owner = ReadFieldObj(rt, ep_controller, "m_owner");
    if (!owner) return;
    const std::uint32_t uid = ReadUid(rt, owner);
    if (uid == 0) return;
    entities_.erase(uid);
}

bool CustomEpSystem::OnOverrideBuffBeforeEpBreakFinish(Object* buff) {
    if (break_event_stack_.empty() || !bus_ || !bus_->Runtime() || !buff) return false;
    const auto& top = break_event_stack_.back();
    if (!top.is_before_finish || !top.partial_finish) return false;

    auto& rt = *bus_->Runtime();
    Object* owner = nullptr;
    if (const auto* get_owner = rt.TryFindMethod(buff, "get_owner", 0)) {
        owner = rt.Call(buff, get_owner);
    }
    const std::uint32_t owner_uid = ReadUid(rt, owner);
    if (owner_uid != top.uid) return false;

    // Scheme 2A:
    //  - Type-filtered BeforeFinish listeners (e.g. cello_e_002_weak[element]) run NOW under BeforeFinish(E).
    //  - Unfiltered BeforeFinish listeners (e.g. nymph_t_1[ep_damage]) skip during partial finish
    //    and will execute cleanly when the LAST concurrent break finishes.
    if (BuffBeforeFinishHasTypeFilter(rt, buff)) {
        return false;
    }
    ++before_finish_skipped_unfiltered_;
    return true;
}

bool CustomEpSystem::OnOverrideBuffEpBreakFinish(Object* buff) {
    if (break_event_stack_.empty() || !bus_ || !bus_->Runtime() || !buff) return false;
    const auto& top = break_event_stack_.back();
    if (!top.is_finish) return false;

    auto& rt = *bus_->Runtime();
    Object* owner = nullptr;
    if (const auto* get_owner = rt.TryFindMethod(buff, "get_owner", 0)) {
        owner = rt.Call(buff, get_owner);
    }
    const std::uint32_t owner_uid = ReadUid(rt, owner);
    if (owner_uid != top.uid) return false;
    if (top.via_set_recovery_false && IsVanillaBreakingRaw(rt, owner)) return false;

    // Fast path: if this buff has no ON_EP_BREAK_FINISH (70) actions, let original no-op run.
    Object* outer = ReadFieldObj(rt, buff, "m_actions");
    if (!outer || rt.ArrayLength(outer) <= static_cast<std::size_t>(kBuffEventOnEpBreakFinish)) {
        return false;
    }
    Object* finish_actions = rt.ArrayGetValue(outer, static_cast<std::size_t>(kBuffEventOnEpBreakFinish));
    if (!finish_actions || rt.ArrayLength(finish_actions) == 0) {
        return false;
    }

    const std::int32_t bound_elem = ResolveBuffSingleStartElementFilter(rt, buff);
    if (top.partial_finish) {
        // Partial finish of E: allow ONLY buffs whose start-event filter uniquely binds to E.
        if (bound_elem == top.elem_id) {
            return false;
        }
        ++ep_break_finish_skipped_;
        return true;
    }

    // Final finish of E: allow unfiltered buffs (0) AND E-bound buffs (== E);
    // skip buffs uniquely bound to a DIFFERENT element E' != E (already finished on partial finish).
    if (bound_elem != 0 && bound_elem != top.elem_id) {
        ++ep_break_finish_skipped_;
        return true;
    }
    return false;
}

bool CustomEpSystem::OnOverrideDoApplyModifier(Object* entity, Modifier* mod, bool force,
                                               bool& out_applied) {
    if (!bus_ || !bus_->Runtime() || !entity || !mod) return false;
    if (mod->target_type != static_cast<std::int32_t>(ModifierTargetType::Ep)) return false;
    if (mod->delta_type != static_cast<std::int32_t>(ModifierDeltaType::Minus)) return false;
    if (mod->element_type < kCustomElementIdBase) return false;

    auto& rt = *bus_->Runtime();
    const auto* def = FindElementDef(mod->element_type);
    if (!def) {
        out_applied = false;
        return true;
    }

    if (!force && IsEntityEpFreeAll(rt, entity)) {
        out_applied = false;
        return true;
    }
    if (!force && !IsEntityAlive(rt, entity)) {
        out_applied = false;
        return true;
    }

    const std::uint32_t uid = ReadUid(rt, entity);
    if (uid == 0) {
        out_applied = false;
        return true;
    }

    auto& slot = EnsureCustomSlot(rt, entity, uid, *def);
    if (!force && slot.in_recovery) {
        out_applied = false;
        return true;
    }

    const FP dmg_fp = mod->m_value;
    if (dmg_fp.raw <= 0) {
        out_applied = true;
        return true;
    }

    const FP pre_check_fp = slot.remaining_fp - dmg_fp;
    const std::int32_t elem_id = mod->element_type;

    // Gap 4: Fire BuffContainer.OnBeforeTrySetEpZero() BEFORE clamping/writing/triggering break.
    if (pre_check_fp.raw <= 0) {
        ++on_before_try_set_ep_zero_calls_;
        try {
            if (Object* bc = rt.Call(entity, "get_buffContainer")) {
                rt.Call(bc, "OnBeforeTrySetEpZero");
            }
        } catch (const std::exception& e) {
            RecordError("OnOverrideDoApplyModifier.BeforeTrySetEpZero", e.what());
        }
    }

    if (!IsEntityAlive(rt, entity)) {
        out_applied = false;
        return true;
    }
    auto it_post = entities_.find(uid);
    if (it_post == entities_.end()) {
        out_applied = true;
        return true;
    }
    auto cit_post = it_post->second.custom_bars.find(elem_id);
    if (cit_post == it_post->second.custom_bars.end()) {
        out_applied = true;
        return true;
    }
    auto& slot_post = cit_post->second;
    if (!force && slot_post.in_recovery) {
        out_applied = false;
        return true;
    }
    // Preserve any EP mutation performed inside OnBeforeTrySetEpZero!
    const FP cur_before_fp = slot_post.remaining_fp;
    const FP raw_after_fp = cur_before_fp - dmg_fp;
    const FP after_fp = FP::Clamp(raw_after_fp, FP::Zero(), slot_post.max_ep_fp);
    slot_post.remaining_fp = after_fp;
    const FP delta_fp = after_fp - cur_before_fp;  // negative
    slot_post.total_damage_taken += (-delta_fp.AsDouble());
    if (delta_fp.raw < 0) {
        slot_post.pending_hit_anim = true;
        NoteSlotEvent(it_post->second, elem_id, ReadLogicalFrame(rt));
    }
    mod->real_delta = mod->real_delta + delta_fp;

    if (after_fp.raw <= 0 && !slot_post.in_recovery && IsEntityAlive(rt, entity)) {
        TriggerCustomBreak(rt, entity, mod->m_source.obj, uid, *def);
    }

    out_applied = true;
    return true;
}

void CustomEpSystem::OnAfterDoApplyModifier(Object* entity, Modifier* mod, bool force,
                                            bool& in_out_applied) {
    if (!bus_ || !bus_->Runtime() || !entity || !mod) return;
    if (mod->target_type != static_cast<std::int32_t>(ModifierTargetType::Ep)) return;

    auto& rt = *bus_->Runtime();
    const std::uint32_t uid = ReadUid(rt, entity);
    if (uid == 0) return;

    // Track latest vanilla EP hit for deterministic HUD carousel hold & hit animation feedback.
    if (in_out_applied && mod->delta_type == static_cast<std::int32_t>(ModifierDeltaType::Minus) &&
        mod->element_type >= 1 && mod->element_type <= 5 && IsIndependentBars(rt, entity, uid)) {
        if (!IsEntityAlive(rt, entity)) return;
        auto& st = entities_[uid];
        if (st.entity_id.empty()) st.entity_id = ReadEntityId(rt, entity);
        st.entity_side = ReadEntitySideRaw(rt, entity);
        auto& vslot = st.vanilla_breaks[static_cast<std::size_t>(mod->element_type)];
        if (!vslot.in_recovery && (mod->real_delta.raw < 0 || mod->m_value.raw > 0)) {
            vslot.pending_hit_anim = true;
        }
        NoteSlotEvent(st, mod->element_type, ReadLogicalFrame(rt));
        return;
    }

    if (mod->delta_type != static_cast<std::int32_t>(ModifierDeltaType::Add)) return;
    if (defs_by_id_.empty()) return;

    if (!force && IsEntityEpFreeAll(rt, entity)) return;
    if (!force && !IsEntityAlive(rt, entity)) return;

    auto it = entities_.find(uid);
    if (it == entities_.end() || it->second.custom_bars.empty()) return;

    const FP heal_fp = mod->m_value;
    if (heal_fp.raw <= 0) return;

    FP added_total = FP::Zero();
    for (auto& [cid, slot] : it->second.custom_bars) {
        const auto* def = FindElementDef(cid);
        if (!def || !def->healable || !slot.initialized) continue;
        if (!force && slot.in_recovery) continue;
        const FP before = slot.remaining_fp;
        const FP after = FP::Clamp(before + heal_fp, FP::Zero(), slot.max_ep_fp);
        const FP delta = after - before;
        if (delta.raw > 0) {
            slot.remaining_fp = after;
            slot.total_healed += delta.AsDouble();
            added_total = added_total + delta;
        }
    }
    if (added_total.raw > 0) {
        mod->real_delta = mod->real_delta + added_total;
        in_out_applied = true;
    }
}

bool CustomEpSystem::OnOverrideSetEpInternal(Object* entity, FP value, bool force,
                                             std::int32_t cur_type, bool& out_result) {
    if (!bus_ || !bus_->Runtime() || !entity) return false;
    if (cur_type < 1 || cur_type > 5 || force) return false;

    auto& rt = *bus_->Runtime();
    const std::uint32_t uid = ReadUid(rt, entity);
    if (uid == 0) return false;

    if (!IsIndependentBars(rt, entity, uid)) {
        if (IsAnyCustomElementBreaking(uid)) {
            out_result = false;
            return true;
        }
        return false;
    }

    if (IsElementBreaking(uid, cur_type)) {
        out_result = false;
        return true;
    }
    (void)value;
    return false;
}

void CustomEpSystem::OnAfterSetAllEpInternal(Object* entity, FP value, bool force, bool /*applied*/) {
    if (!bus_ || !bus_->Runtime() || !entity) return;
    auto& rt = *bus_->Runtime();
    const std::uint32_t uid = ReadUid(rt, entity);
    if (uid == 0) return;

    const bool indep = IsIndependentBars(rt, entity, uid);
    // In non-independent mode, vanilla EPController.OnTick calls SetAllEpInternal every tick;
    // ignore those recovery ticks (handled by SyncCustomBarsWithVanillaRecovery).
    if (!indep && IsVanillaBreakingRaw(rt, entity)) return;

    auto it = entities_.find(uid);
    if (it == entities_.end()) return;

    const FP max_ep = ReadEntityMaxEpFp(rt, entity);
    const FP progress =
        (max_ep.raw > 0) ? FP::Clamp(FP::Div(value, max_ep), FP::Zero(), FP::One()) : FP::One();

    bool cleared_any_custom = false;
    for (auto& [cid, slot] : it->second.custom_bars) {
        if (!slot.initialized) continue;
        if (force && value >= max_ep && slot.in_recovery) {
            slot.in_recovery = false;
            slot.total_fp = FP::Zero();
            slot.elapsed_fp = FP::Zero();
            slot.buff_uids.clear();
            cleared_any_custom = true;
        }
        if (!slot.in_recovery) {
            slot.remaining_fp =
                FP::Clamp(FP::Mul(slot.max_ep_fp, progress), FP::Zero(), slot.max_ep_fp);
            slot.recover_accum_fp = FP::Zero();
        }
    }

    if (indep && force && value >= max_ep) {
        // External forced full cleanse/phase reset: clear stale vanilla concurrent break slots
        // and release EPController.m_isInBreakRecovery so entity is never locked in recovery.
        bool cleared_any_vanilla = false;
        std::int32_t last_cleared_elem = 0;
        for (std::int32_t e = 1; e <= 5; ++e) {
            auto& vslot = it->second.vanilla_breaks[static_cast<std::size_t>(e)];
            if (vslot.in_recovery) {
                vslot.in_recovery = false;
                vslot.total_fp = FP::Zero();
                vslot.elapsed_fp = FP::Zero();
                vslot.buff_uids.clear();
                cleared_any_vanilla = true;
                last_cleared_elem = e;
            }
        }
        if (Object* ep_ctrl = ReadFieldObj(rt, entity, "m_epController")) {
            SyncPrimaryVanillaController(rt, ep_ctrl, it->second);
            const bool ctrl_flag =
                rt.HasField(rt.GetObjectClass(ep_ctrl), "m_isInBreakRecovery") &&
                rt.GetField<bool>(ep_ctrl, "m_isInBreakRecovery");
            if ((cleared_any_vanilla || cleared_any_custom) && ctrl_flag &&
                !IsAnyElementBreaking(uid)) {
                try {
                    std::optional<ScopedBreakEvent> guard;
                    if (last_cleared_elem != 0) {
                        guard.emplace(
                            break_event_stack_,
                            BreakEventFrame{uid, last_cleared_elem, /*is_before_finish=*/true,
                                            /*is_finish=*/true, /*partial_finish=*/false, false,
                                            /*via_set_recovery_false=*/true});
                    }
                    bool flag = false;
                    std::array<void*, 1> args{&flag};
                    rt.Call(ep_ctrl,
                            rt.FindBoundMethod(native::MethodId::EpControllerSetInBreakRecovery),
                            args);
                } catch (const std::exception& e) {
                    RecordError("OnAfterSetAllEpInternal.SetRecoveryFalse", e.what());
                }
            }
        }
    }
}

void CustomEpSystem::OnOverrideEntityEpRecoveryType(Object* entity, std::int32_t /*base_type*/,
                                                    std::optional<std::int32_t>& out_type) {
    if (!bus_ || !bus_->Runtime() || !entity) return;
    auto& rt = *bus_->Runtime();
    const std::uint32_t uid = ReadUid(rt, entity);
    if (uid == 0) return;

    const BreakEventFrame* frame = nullptr;
    if (IsBreakEventScopeActive(rt, entity, uid, frame) && frame) {
        // Never return >= 6 from Entity.get_epRecoveryType() (vanilla ElementType enum safety).
        out_type = (frame->elem_id >= 1 && frame->elem_id <= 5) ? frame->elem_id : 0;
        return;
    }

    if (!IsIndependentBars(rt, entity, uid)) return;
    const auto it = entities_.find(uid);
    if (it == entities_.end()) return;
    const std::int32_t latest = LatestActiveVanillaBreak(it->second);
    if (latest > 0) {
        out_type = latest;
    }
}

bool CustomEpSystem::OnOverrideElementBreak(Object* ep_controller, std::int32_t element_type,
                                            bool& out_was_in_break) {
    if (!bus_ || !bus_->Runtime() || !ep_controller) return false;
    if (element_type < 1 || element_type > 5) return false;

    auto& rt = *bus_->Runtime();
    Object* owner = ReadFieldObj(rt, ep_controller, "m_owner");
    if (!owner) return false;
    const std::uint32_t uid = ReadUid(rt, owner);
    if (uid == 0) return false;
    const bool indep = IsIndependentBars(rt, owner, uid);
    if (!indep) {
        if (IsAnyCustomElementBreaking(uid)) {
            out_was_in_break = true;
            return true;
        }
        return false;
    }

    if (!rules_.concurrent_breaks && IsAnyElementBreaking(uid)) {
        out_was_in_break = true;
        return true;
    }

    {
        auto& state = entities_[uid];
        if (state.entity_id.empty()) state.entity_id = ReadEntityId(rt, owner);
        state.entity_side = ReadEntitySideRaw(rt, owner);
        SeedExistingVanillaBreakIfNeeded(rt, ep_controller, state);
        if (state.vanilla_breaks[static_cast<std::size_t>(element_type)].in_recovery) {
            out_was_in_break = true;
            return true;
        }
    }

    out_was_in_break = false;

    // 1. Fetch official EPBreakBuffData from EPBreakBuffDB.
    Object* db = GetEpBreakBuffDbInstance(rt);
    if (!db) return false;
    Object* break_data = nullptr;
    std::int32_t el = element_type;
    std::array<void*, 2> get_args{&el, &break_data};
    const bool found = UnboxOr<bool>(
        rt, rt.Call(db, rt.FindBoundMethod(native::MethodId::EpBreakDbGetBreakData), get_args), false);
    if (!found || !break_data) {
        return true;
    }

    // 2. Compute official break duration via EPController._GetEpBreakDuration(data).
    std::array<void*, 1> dur_args{break_data};
    const float duration = UnboxOr<float>(
        rt, rt.Call(ep_controller, rt.FindBoundMethod(native::MethodId::EpControllerGetBreakDuration), dur_args),
        10.0f);

    if (!IsEntityAlive(rt, owner)) return true;
    {
        auto it = entities_.find(uid);
        if (it == entities_.end()) return true;
        bool had_active_vanilla = false;
        for (std::int32_t e = 1; e <= 5; ++e) {
            if (it->second.vanilla_breaks[static_cast<std::size_t>(e)].in_recovery) {
                had_active_vanilla = true;
                break;
            }
        }
        if (had_active_vanilla) {
            ++total_concurrent_vanilla_breaks_;
        }
    }

    // 3. Set recoveryType + invoke BuffContainer.OnBeforeEPBreakStart() + _CreateBrokenBuff().
    //    NEVER hold EntityEpState& or VanillaBreakSlot& across managed calls!
    rt.SetField(ep_controller, "recoveryType", &el, sizeof(el));
    const bool strict_start = !rules_.retrigger_active_break_listeners;
    try {
        if (Object* buff_container = rt.Call(owner, "get_buffContainer")) {
            std::optional<ScopedBreakEvent> guard;
            if (strict_start) {
                guard.emplace(break_event_stack_,
                              BreakEventFrame{uid, element_type, false, false, false, true, false});
            }
            rt.Call(buff_container, "OnBeforeEPBreakStart");
        }
    } catch (const std::exception& e) {
        RecordError("OnOverrideElementBreak.BeforeStart", e.what());
    }

    if (!IsEntityAlive(rt, owner)) return true;
    std::set<std::uint32_t> pre_excluded_buff_uids;
    {
        auto it = entities_.find(uid);
        if (it == entities_.end()) return true;
        if (it->second.vanilla_breaks[static_cast<std::size_t>(element_type)].in_recovery) {
            out_was_in_break = true;
            return true;
        }
        std::vector<std::uint32_t> pre_ctrl;
        CopyBuffUidsFromControllerList(rt, ep_controller, pre_ctrl);
        pre_excluded_buff_uids.insert(pre_ctrl.begin(), pre_ctrl.end());
        for (std::int32_t e = 1; e <= 5; ++e) {
            if (e == element_type) continue;
            const auto& other = it->second.vanilla_breaks[static_cast<std::size_t>(e)];
            pre_excluded_buff_uids.insert(other.buff_uids.begin(), other.buff_uids.end());
        }
    }

    rt.SetField(ep_controller, "recoveryType", &el, sizeof(el));
    try {
        float dur_arg = duration;
        std::array<void*, 2> cb_args{break_data, &dur_arg};
        rt.Call(ep_controller, rt.FindBoundMethod(native::MethodId::EpControllerCreateBrokenBuff), cb_args);
    } catch (const std::exception& e) {
        RecordError("OnOverrideElementBreak.CreateBrokenBuff", e.what());
    }

    // Re-lookup & verify survival after _CreateBrokenBuff (e.g. Fire/Sanity burst may kill owner).
    if (!IsEntityAlive(rt, owner)) return true;
    const FP total_dur_fp = FP::FromFloat(std::max(0.0f, duration));
    {
        auto it = entities_.find(uid);
        if (it == entities_.end()) return true;
        auto& state = it->second;
        if (state.vanilla_breaks[static_cast<std::size_t>(element_type)].in_recovery) {
            out_was_in_break = true;
            return true;
        }

        // Exclude any buff UIDs from before _CreateBrokenBuff OR claimed by re-entrant nested breaks!
        std::set<std::uint32_t> excluded = std::move(pre_excluded_buff_uids);
        for (std::int32_t e = 1; e <= 5; ++e) {
            if (e == element_type) continue;
            const auto& other = state.vanilla_breaks[static_cast<std::size_t>(e)];
            excluded.insert(other.buff_uids.begin(), other.buff_uids.end());
        }
        for (const auto& [cid, cslot] : state.custom_bars) {
            (void)cid;
            excluded.insert(cslot.buff_uids.begin(), cslot.buff_uids.end());
        }

        std::vector<std::uint32_t> ctrl_uids;
        CopyBuffUidsFromControllerList(rt, ep_controller, ctrl_uids);
        std::vector<std::uint32_t> owned_uids;
        owned_uids.reserve(ctrl_uids.size());
        for (std::uint32_t buid : ctrl_uids) {
            if (buid != 0 && !excluded.contains(buid)) {
                owned_uids.push_back(buid);
            }
        }

        // 4. Record independent break slot WITHOUT calling SetAllEpInternal(0)!
        auto& slot = state.vanilla_breaks[static_cast<std::size_t>(element_type)];
        slot.in_recovery = true;
        slot.total_fp = total_dur_fp;
        slot.elapsed_fp = FP::Zero();
        slot.break_seq = ++break_seq_counter_;
        ++slot.break_count;
        slot.pending_break_anim = true;
        slot.pending_hit_anim = false;
        slot.buff_uids = std::move(owned_uids);
        NoteSlotEvent(state, element_type, ReadLogicalFrame(rt));
        RebuildControllerBreakBuffList(rt, ep_controller, owner, state, /*preserve_existing=*/true);
        SyncPrimaryVanillaController(rt, ep_controller, state);
    }

    // Sync HUD controller fields & toggle m_isInBreakRecovery (without wiping other bars!).
    const bool already_flag = rt.GetField<bool>(ep_controller, "m_isInBreakRecovery");
    if (!already_flag) {
        try {
            std::optional<ScopedBreakEvent> guard;
            if (strict_start) {
                guard.emplace(break_event_stack_,
                              BreakEventFrame{uid, element_type, false, false, false, true, false});
            }
            bool t = true;
            std::array<void*, 1> args{&t};
            rt.Call(ep_controller, rt.FindBoundMethod(native::MethodId::EpControllerSetInBreakRecovery),
                    args);
        } catch (const std::exception& e) {
            RecordError("OnOverrideElementBreak.SetRecoveryTrue", e.what());
        }
    } else {
        // Already in recovery from another concurrent element: emit Entity.Event(42, elem_id)
        // for HUD break animation AND dispatch BuffContainer.OnEPBreakStart().
        EmitEntityEpEvent(rt, owner, kEntityEventOnEpBreakStart, element_type);
        if (IsEntityAlive(rt, owner) && entities_.contains(uid)) {
            try {
                if (Object* buff_container = rt.Call(owner, "get_buffContainer")) {
                    std::optional<ScopedBreakEvent> guard;
                    if (strict_start) {
                        guard.emplace(break_event_stack_,
                                      BreakEventFrame{uid, element_type, false, false, false, true, false});
                    }
                    if (const auto* m = rt.TryFindMethod(buff_container, "OnEPBreakStart", 0)) {
                        rt.Call(buff_container, m);
                    }
                }
            } catch (const std::exception& e) {
                RecordError("OnOverrideElementBreak.ConcurrentStart", e.what());
            }
        }
    }

    // Re-lookup & verify survival after OnEPBreakStart / set_isInBreakRecovery(true).
    if (!IsEntityAlive(rt, owner) || !entities_.contains(uid)) return true;

    // Immediate finish if duration <= 0 (matches _StartEPRecovery edge case).
    if (total_dur_fp.raw <= 0) {
        FinishVanillaBreakSlot(rt, ep_controller, owner, uid, element_type,
                               ReadEntityMaxEpFp(rt, owner));
        if (!IsEntityAlive(rt, owner) || !entities_.contains(uid)) return true;
    }

    // 5. Log BattleLogger.LogEpBreakModifier(srcChar, elementType) matching vanilla OnElementBreak.
    if (Object* bc = GetBattleController(rt)) {
        const auto* get_ctx = rt.TryFindMethod(bc, "get_context", 0);
        Object* ctx = get_ctx ? rt.Call(bc, get_ctx) : nullptr;
        const auto* get_src = ctx ? rt.TryFindMethod(ctx, "get_source", 0) : nullptr;
        Object* src_stack = get_src ? rt.Call(ctx, get_src) : nullptr;
        const auto* get_top = src_stack ? rt.TryFindMethod(src_stack, "get_top", 0) : nullptr;
        Object* src_ent = get_top ? rt.Call(src_stack, get_top) : nullptr;
        auto* char_cls = rt.TryFindClass("Torappu.Battle", "Character");
        if (src_ent && char_cls && rt.IsInstance(src_ent, char_cls)) {
            if (const auto* get_log = rt.TryFindMethod(bc, "get_logger", 0)) {
                if (Object* logger = rt.Call(bc, get_log)) {
                    std::int32_t log_el = element_type;
                    std::array<void*, 2> largs{src_ent, &log_el};
                    rt.Call(logger, rt.FindBoundMethod(native::MethodId::BattleLoggerLogEpBreak), largs);
                }
            }
        }
    }

    return true;
}

bool CustomEpSystem::OnOverrideEpControllerTick(Object* ep_controller, FP delta_time) {
    if (!independent_bars_global_ && !HasAnyScopeRulesActive() && independent_entities_.empty()) {
        return false;
    }
    if (!bus_ || !bus_->Runtime() || !ep_controller) return false;
    auto& rt = *bus_->Runtime();
    Object* owner = ReadFieldObj(rt, ep_controller, "m_owner");
    if (!owner) return false;
    const std::uint32_t uid = ReadUid(rt, owner);
    if (uid == 0 || !IsIndependentBars(rt, owner, uid)) {
        return false;
    }

    auto it = entities_.find(uid);
    if (it == entities_.end()) {
        const bool in_rec = rt.HasField(rt.GetObjectClass(ep_controller), "m_isInBreakRecovery") &&
                            rt.GetField<bool>(ep_controller, "m_isInBreakRecovery");
        if (!in_rec) return true;
        auto& st = entities_[uid];
        if (st.entity_id.empty()) st.entity_id = ReadEntityId(rt, owner);
        st.entity_side = ReadEntitySideRaw(rt, owner);
        SeedExistingVanillaBreakIfNeeded(rt, ep_controller, st);
        it = entities_.find(uid);
    }

    const FP speed_fp = ReadEntityBreakRecoverSpeedFp(rt, owner);
    const FP step_fp = FP::Mul(delta_time, speed_fp);
    const FP max_ep_fp = ReadEntityMaxEpFp(rt, owner);

    bool any_vanilla = false;
    for (std::int32_t e = 1; e <= 5; ++e) {
        if (!IsEntityAlive(rt, owner)) break;
        auto it_cur = entities_.find(uid);
        if (it_cur == entities_.end()) break;
        auto& slot = it_cur->second.vanilla_breaks[static_cast<std::size_t>(e)];
        if (!slot.in_recovery) continue;
        any_vanilla = true;
        if (slot.total_fp.raw <= 0) {
            FinishVanillaBreakSlot(rt, ep_controller, owner, uid, e, max_ep_fp);
            continue;
        }
        slot.elapsed_fp = slot.elapsed_fp + step_fp;
        if (slot.elapsed_fp < slot.total_fp) {
            const FP progress = FP::Clamp(FP::Div(slot.elapsed_fp, slot.total_fp), FP::Zero(), FP::One());
            const FP val = FP::Clamp(FP::Mul(max_ep_fp, progress), FP::Zero(), max_ep_fp);
            bus_->InvokeOriginalSetEpInternal(owner, val, true, e);
        } else {
            FinishVanillaBreakSlot(rt, ep_controller, owner, uid, e, max_ep_fp);
        }
    }

    if (any_vanilla) {
        if (auto it_post = entities_.find(uid); it_post != entities_.end()) {
            SyncPrimaryVanillaController(rt, ep_controller, it_post->second);
        }
    }
    return true;
}

void CustomEpSystem::OnAfterEpControllerTick(Object* ep_controller, FP delta_time) {
    if (!bus_ || !bus_->Runtime() || !ep_controller || defs_by_id_.empty()) return;
    auto& rt = *bus_->Runtime();
    const bool vanilla_in_rec = rt.HasField(rt.GetObjectClass(ep_controller), "m_isInBreakRecovery") &&
                                rt.GetField<bool>(ep_controller, "m_isInBreakRecovery");
    if (!vanilla_in_rec && entities_.empty()) return;

    Object* owner = ReadFieldObj(rt, ep_controller, "m_owner");
    if (!owner) return;
    const std::uint32_t uid = ReadUid(rt, owner);
    if (uid == 0) return;

    const auto it_pre = entities_.find(uid);
    const bool had_synced = (it_pre != entities_.end() && it_pre->second.vanilla_synced_custom_bars);

    if ((vanilla_in_rec || had_synced) && !IsIndependentBars(rt, owner, uid)) {
        SyncCustomBarsWithVanillaRecovery(rt, ep_controller, owner, uid);
    }

    const auto it = entities_.find(uid);
    if (it == entities_.end() || it->second.custom_bars.empty()) return;

    bool any_custom_breaking = false;
    for (const auto& [cid, slot] : it->second.custom_bars) {
        (void)cid;
        if (slot.in_recovery) {
            any_custom_breaking = true;
            break;
        }
    }
    if (!any_custom_breaking) return;

    const FP step_fp = FP::Mul(delta_time, ReadEntityBreakRecoverSpeedFp(rt, owner));
    TickCustomBars(rt, owner, uid, step_fp);
}

bool CustomEpSystem::OnOverrideEpReduceCooldown(Object* ep_controller, FP delta_seconds) {
    if (!bus_ || !bus_->Runtime() || !ep_controller) return false;
    if (delta_seconds.raw <= 0) return false;

    auto& rt = *bus_->Runtime();
    Object* owner = ReadFieldObj(rt, ep_controller, "m_owner");
    if (!owner) return false;
    const std::uint32_t uid = ReadUid(rt, owner);
    if (uid == 0) return false;

    const bool indep = IsIndependentBars(rt, owner, uid);

    // Always reduce active custom 100+ break cooldowns first.
    if (auto it = entities_.find(uid); it != entities_.end()) {
        std::vector<std::int32_t> active_cids;
        for (const auto& [cid, slot] : it->second.custom_bars) {
            if (slot.in_recovery) active_cids.push_back(cid);
        }
        for (std::int32_t cid : active_cids) {
            if (!IsEntityAlive(rt, owner)) break;
            std::vector<std::uint32_t> uids_copy;
            {
                auto it_cur = entities_.find(uid);
                if (it_cur == entities_.end()) break;
                auto cit = it_cur->second.custom_bars.find(cid);
                if (cit == it_cur->second.custom_bars.end() || !cit->second.in_recovery) continue;
                uids_copy = cit->second.buff_uids;
            }
            auto alive_uids = SubtractBuffRemainingTimes(rt, owner, std::move(uids_copy), delta_seconds);
            if (!IsEntityAlive(rt, owner)) break;
            auto it_post = entities_.find(uid);
            if (it_post == entities_.end()) break;
            auto cit_post = it_post->second.custom_bars.find(cid);
            if (cit_post == it_post->second.custom_bars.end() || !cit_post->second.in_recovery) continue;
            auto& slot = cit_post->second;
            slot.buff_uids = std::move(alive_uids);
            slot.total_fp = FP::Max(FP::Zero(), slot.total_fp - delta_seconds);
            if (slot.total_fp.raw <= 0 || slot.elapsed_fp >= slot.total_fp) {
                FinishCustomBreakSlot(rt, owner, uid, cid);
            } else {
                const FP progress =
                    FP::Clamp(FP::Div(slot.elapsed_fp, slot.total_fp), FP::Zero(), FP::One());
                slot.remaining_fp =
                    FP::Clamp(FP::Mul(slot.max_ep_fp, progress), FP::Zero(), slot.max_ep_fp);
                if (!indep) SyncOtherBarsDuringCustomBreak(rt, owner, uid, cid, progress);
            }
        }
    }

    if (!indep) {
        return false;
    }

    if (!IsEntityAlive(rt, owner)) return true;
    if (!entities_.contains(uid)) {
        const bool in_rec = rt.HasField(rt.GetObjectClass(ep_controller), "m_isInBreakRecovery") &&
                            rt.GetField<bool>(ep_controller, "m_isInBreakRecovery");
        if (!in_rec) return true;
        auto& st = entities_[uid];
        if (st.entity_id.empty()) st.entity_id = ReadEntityId(rt, owner);
        st.entity_side = ReadEntitySideRaw(rt, owner);
        SeedExistingVanillaBreakIfNeeded(rt, ep_controller, st);
    }

    const FP max_ep_fp = ReadEntityMaxEpFp(rt, owner);
    bool any_vanilla = false;
    for (std::int32_t e = 1; e <= 5; ++e) {
        if (!IsEntityAlive(rt, owner)) break;
        std::vector<std::uint32_t> uids_copy;
        {
            auto it_cur = entities_.find(uid);
            if (it_cur == entities_.end()) break;
            auto& slot = it_cur->second.vanilla_breaks[static_cast<std::size_t>(e)];
            if (!slot.in_recovery) continue;
            any_vanilla = true;
            uids_copy = slot.buff_uids;
        }
        auto alive_uids = SubtractBuffRemainingTimes(rt, owner, std::move(uids_copy), delta_seconds);
        if (!IsEntityAlive(rt, owner)) break;
        auto it_post = entities_.find(uid);
        if (it_post == entities_.end()) break;
        auto& slot_post = it_post->second.vanilla_breaks[static_cast<std::size_t>(e)];
        if (!slot_post.in_recovery) continue;
        slot_post.buff_uids = std::move(alive_uids);
        slot_post.total_fp = FP::Max(FP::Zero(), slot_post.total_fp - delta_seconds);
        if (slot_post.total_fp.raw <= 0 || slot_post.elapsed_fp >= slot_post.total_fp) {
            FinishVanillaBreakSlot(rt, ep_controller, owner, uid, e, max_ep_fp);
        } else {
            const FP progress =
                FP::Clamp(FP::Div(slot_post.elapsed_fp, slot_post.total_fp), FP::Zero(), FP::One());
            const FP val = FP::Clamp(FP::Mul(max_ep_fp, progress), FP::Zero(), max_ep_fp);
            bus_->InvokeOriginalSetEpInternal(owner, val, true, e);
        }
    }
    if (any_vanilla) {
        if (auto it_post = entities_.find(uid); it_post != entities_.end()) {
            SyncPrimaryVanillaController(rt, ep_controller, it_post->second);
        }
    }
    return true;
}

void CustomEpSystem::OnAfterEpReduceCooldown(Object* ep_controller, FP /*delta_seconds*/) {
    if (!bus_ || !bus_->Runtime() || !ep_controller || defs_by_id_.empty()) return;
    auto& rt = *bus_->Runtime();
    Object* owner = ReadFieldObj(rt, ep_controller, "m_owner");
    if (!owner) return;
    const std::uint32_t uid = ReadUid(rt, owner);
    if (uid == 0 || IsIndependentBars(rt, owner, uid)) return;
    SyncCustomBarsWithVanillaRecovery(rt, ep_controller, owner, uid);
}

void CustomEpSystem::OnOverrideEpAbnormalFlagMask(Object* ep_controller,
                                                  std::optional<std::int64_t>& out_mask) {
    if (!independent_bars_global_ && !HasAnyScopeRulesActive() && independent_entities_.empty()) return;
    if (!bus_ || !bus_->Runtime() || !ep_controller) return;
    auto& rt = *bus_->Runtime();
    Object* owner = ReadFieldObj(rt, ep_controller, "m_owner");
    if (!owner) return;
    const std::uint32_t uid = ReadUid(rt, owner);
    if (uid != 0 && IsIndependentBars(rt, owner, uid) && rules_.concurrent_breaks) {
        // Do NOT assert global AbnormalFlag.EP_FREE_ALL (1 << 21) from EPController when
        // concurrent independent breaks are enabled; external boss/buff immunity stays intact!
        out_mask = 0;
    }
}

void CustomEpSystem::OnAfterUpdateEpRecovery(Object* entity, FP delta_time) {
    if (!bus_ || !bus_->Runtime() || !entity || defs_by_id_.empty() || entities_.empty()) return;
    auto& rt = *bus_->Runtime();
    const std::uint32_t uid = ReadUid(rt, entity);
    if (uid == 0) return;
    auto it = entities_.find(uid);
    if (it == entities_.end() || it->second.custom_bars.empty()) return;

    bool any_needs_recovery = false;
    for (auto& [cid, slot] : it->second.custom_bars) {
        const auto* def = FindElementDef(cid);
        if (!def || !def->natural_recovery || !slot.initialized) continue;
        if (slot.in_recovery || slot.remaining_fp >= slot.max_ep_fp) {
            slot.recover_accum_fp = FP::Zero();
            continue;
        }
        any_needs_recovery = true;
    }
    if (!any_needs_recovery) return;

    if (!IsIndependentBars(rt, entity, uid) &&
        (IsVanillaBreakingRaw(rt, entity) || IsAnyCustomElementBreaking(uid))) {
        return;
    }

    const FP rec_per_sec_fp = ReadEntityEpRecoveryPerSecFp(rt, entity);
    if (rec_per_sec_fp.raw <= 0 || delta_time.raw <= 0) return;
    const FP add_fp = FP::Mul(delta_time, rec_per_sec_fp);

    for (auto& [cid, slot] : it->second.custom_bars) {
        const auto* def = FindElementDef(cid);
        if (!def || !def->natural_recovery || !slot.initialized) continue;
        if (slot.in_recovery || slot.remaining_fp >= slot.max_ep_fp) {
            slot.recover_accum_fp = FP::Zero();
            continue;
        }
        slot.recover_accum_fp = slot.recover_accum_fp + add_fp;
        if (slot.recover_accum_fp >= FP::One()) {
            const FP whole = FP::Floor(slot.recover_accum_fp);
            slot.recover_accum_fp = slot.recover_accum_fp - whole;
            slot.remaining_fp = FP::Min(slot.max_ep_fp, slot.remaining_fp + whole);
        }
    }
}

void CustomEpSystem::OnAfterAttributeDirty(Object* entity, std::int32_t attr_type, FP /*old_value*/) {
    if (attr_type != kAttrMaxEp || !bus_ || !bus_->Runtime() || !entity || defs_by_id_.empty()) return;
    auto& rt = *bus_->Runtime();
    const std::uint32_t uid = ReadUid(rt, entity);
    if (uid == 0) return;
    auto it = entities_.find(uid);
    if (it == entities_.end() || it->second.custom_bars.empty()) return;

    const FP new_max = ReadEntityMaxEpFp(rt, entity);
    if (new_max.raw <= 0) return;

    for (auto& [cid, slot] : it->second.custom_bars) {
        const auto* def = FindElementDef(cid);
        if (!def || def->max_ep_override > 0.0 || !slot.initialized || slot.max_ep_fp.raw <= 0) continue;
        if (new_max.raw == slot.max_ep_fp.raw) continue;
        slot.remaining_fp = ScaleFpRatio(slot.remaining_fp, slot.max_ep_fp, new_max);
        slot.max_ep_fp = new_max;
    }
}

bool CustomEpSystem::OnOverrideIsTargetInEpBreakNode(Object* node, Object* /*bb*/,
                                                     std::int32_t /*source_type*/,
                                                     ContextSnapshot* snapshot, bool& out_result) {
    if (!bus_ || !bus_->Runtime() || !node || !snapshot) return false;
    auto& rt = *bus_->Runtime();
    try {
        std::int32_t target_type = rt.GetField<std::int32_t>(node, "_target");
        std::array<void*, 2> targs{snapshot, &target_type};
        Object* target = rt.Call(
            nullptr, rt.FindBoundMethod(native::MethodId::NodesGetActionTarget), targs);
        if (!target) {
            out_result = false;
            return true;
        }
        const std::uint32_t uid = ReadUid(rt, target);
        if (uid == 0) return false;
        const bool is_indep = IsIndependentBars(rt, target, uid);
        const bool has_custom = entities_.contains(uid) && !entities_.at(uid).custom_bars.empty();
        if (!is_indep && !has_custom) return false;

        ++action_node_queries_;
        const bool check_type = rt.GetField<bool>(node, "_checkRecoveryType");
        const BreakEventFrame* frame = nullptr;
        const bool in_scope = IsBreakEventScopeActive(rt, target, uid, frame);

        if (!check_type) {
            if (in_scope && frame && frame->is_before_finish) {
                out_result = true;
                return true;
            }
            const bool vanilla_flag = IsVanillaBreakingRaw(rt, target);
            out_result = vanilla_flag || IsAnyElementBreaking(uid);
            return true;
        }

        const std::int32_t elem_type = rt.GetField<std::int32_t>(node, "_elementType");
        // Only apply is_before_finish override here; state queries (IsTargetInEPBreakRecovery)
        // must NOT apply strict_start so cross-element state checks (e.g. caledo_t_1) still see
        // other active concurrent breaks when retrigger_active_break_listeners == false.
        if (in_scope && frame && frame->is_before_finish) {
            out_result = (elem_type == frame->elem_id);
            return true;
        }

        if (elem_type >= 1 && elem_type <= 5) {
            if (is_indep) {
                out_result = IsElementBreaking(uid, elem_type);
                return true;
            }
            if (!IsVanillaBreakingRaw(rt, target)) {
                out_result = false;
                return true;
            }
            return false;
        }
        out_result = IsElementBreaking(uid, elem_type);
        return true;
    } catch (const std::exception& e) {
        RecordError("Nodes.IsTargetInEPBreakRecovery", e.what());
        return false;
    }
}

bool CustomEpSystem::OnOverrideFilterEpBreakTypeNode(Object* node, Object* bb,
                                                     std::int32_t /*source_type*/,
                                                     ContextSnapshot* snapshot, bool& out_result) {
    if (!bus_ || !bus_->Runtime() || !node || !snapshot) return false;
    auto& rt = *bus_->Runtime();
    try {
        std::int32_t target_type = rt.GetField<std::int32_t>(node, "_target");
        std::array<void*, 2> targs{snapshot, &target_type};
        Object* target = rt.Call(
            nullptr, rt.FindBoundMethod(native::MethodId::NodesGetActionTarget), targs);
        if (!target) {
            out_result = false;
            return true;
        }
        const std::uint32_t uid = ReadUid(rt, target);
        if (uid == 0) return false;
        const bool is_indep = IsIndependentBars(rt, target, uid);
        const bool has_custom = entities_.contains(uid) && !entities_.at(uid).custom_bars.empty();
        if (!is_indep && !has_custom) return false;

        std::int32_t recover_type = rt.GetField<std::int32_t>(node, "_recoveryType");
        const bool read_from_bb = rt.GetField<bool>(node, "_readTypeFromBb");
        if (read_from_bb && bb) {
            Object* bb_key = rt.GetField<Object*>(node, "_bbKey");
            if (bb_key) {
                Object* str_out = nullptr;
                std::array<void*, 2> bargs{bb_key, &str_out};
                const bool ok = UnboxOr<bool>(
                    rt, rt.Call(bb, rt.FindBoundMethod(native::MethodId::BlackboardTryGetString), bargs),
                    false);
                if (ok && str_out) {
                    const std::string parsed = ReadStrOr(rt, str_out);
                    const std::int32_t resolved = ResolveElementId(parsed);
                    if (resolved != 0) recover_type = resolved;
                }
            }
        }

        if (recover_type == 0 || recover_type == 6) {
            out_result = false;
            return true;
        }

        ++action_node_queries_;
        const BreakEventFrame* frame = nullptr;
        if (IsBreakEventScopeActive(rt, target, uid, frame) && frame &&
            (frame->is_before_finish || frame->strict_start)) {
            out_result = (recover_type == frame->elem_id);
            return true;
        }

        const bool skip_check = rt.GetField<bool>(node, "_skipInEPBreakRecoveryCheck");
        if (recover_type >= 1 && recover_type <= 5) {
            if (!is_indep) {
                if (!skip_check && !IsVanillaBreakingRaw(rt, target)) {
                    out_result = false;
                    return true;
                }
                return false;
            }
            if (IsElementBreaking(uid, recover_type)) {
                out_result = true;
                return true;
            }
            if (skip_check) {
                const std::int32_t rec = bus_->InvokeOriginalGetEpRecoveryType(target);
                out_result = (rec == recover_type);
                return true;
            }
            out_result = false;
            return true;
        }

        // Custom 100+ element type
        out_result = IsElementBreaking(uid, recover_type);
        return true;
    } catch (const std::exception& e) {
        RecordError("Nodes.FilterEPBreakRecoveryType", e.what());
        return false;
    }
}

bool CustomEpSystem::OnOverrideAssignEpBreakRecoveryToBbNode(Object* node, Object* bb,
                                                             std::int32_t /*source_type*/,
                                                             ContextSnapshot* snapshot,
                                                             bool& out_result) {
    if (!bus_ || !bus_->Runtime() || !node || !bb || !snapshot) return false;
    auto& rt = *bus_->Runtime();
    try {
        std::int32_t target_type = rt.GetField<std::int32_t>(node, "_target");
        std::array<void*, 2> targs{snapshot, &target_type};
        Object* target = rt.Call(
            nullptr, rt.FindBoundMethod(native::MethodId::NodesGetActionTarget), targs);
        if (!target) {
            out_result = false;
            return true;
        }
        const std::uint32_t uid = ReadUid(rt, target);
        if (uid == 0) return false;
        const bool is_indep = IsIndependentBars(rt, target, uid);
        const bool has_custom = entities_.contains(uid) && !entities_.at(uid).custom_bars.empty();
        if (!is_indep && !has_custom) return false;

        std::int32_t elem_id = 0;
        const BreakEventFrame* frame = nullptr;
        if (IsBreakEventScopeActive(rt, target, uid, frame) && frame) {
            elem_id = frame->elem_id;
        } else if (const auto it = entities_.find(uid); it != entities_.end()) {
            elem_id = LatestActiveAnyBreak(it->second);
        }
        if (elem_id == 0 && IsVanillaBreakingRaw(rt, target)) {
            elem_id = bus_->InvokeOriginalGetEpRecoveryType(target);
        }
        if (elem_id == 0) {
            out_result = false;
            return true;
        }

        Object* bb_key = rt.GetField<Object*>(node, "_blackboardKey");
        if (!bb_key) {
            out_result = false;
            return true;
        }
        float val = static_cast<float>(elem_id);
        std::array<void*, 2> aargs{bb_key, &val};
        rt.Call(bb, rt.FindBoundMethod(native::MethodId::AssignBlackboardFloat), aargs);
        ++action_node_queries_;
        out_result = true;
        return true;
    } catch (const std::exception& e) {
        RecordError("Nodes.AssignEPBreakRecoveryToBB", e.what());
        return false;
    }
}

void CustomEpSystem::OnOverrideEntityMinEpRatio(Object* entity, FP base_ratio,
                                                std::optional<FP>& out_ratio) {
    if (!bus_ || !bus_->Runtime() || !entity) return;
    auto& rt = *bus_->Runtime();
    const std::uint32_t uid = ReadUid(rt, entity);
    if (uid == 0) return;

    if (IsIndependentBars(rt, entity, uid)) {
        if (const auto ratio = ComputeMinNonBreakingEpRatio(rt, entity, uid, /*healable_only=*/false)) {
            out_ratio = FP::FromDouble(std::clamp(*ratio, 0.0, 1.0));
        }
        return;
    }

    if (defs_by_id_.empty()) return;
    const auto custom_min = ComputeMinCustomEpRatio(
        rt, entity, uid, /*healable_only=*/false, /*skip_in_recovery=*/false);
    if (custom_min.has_value() && *custom_min < base_ratio.AsDouble()) {
        out_ratio = FP::FromDouble(std::clamp(*custom_min, 0.0, 1.0));
    }
}

void CustomEpSystem::OnOverrideEntityEpIsFull(Object* entity, bool base_value,
                                              std::optional<bool>& out_value) {
    if (!bus_ || !bus_->Runtime() || !entity) return;
    auto& rt = *bus_->Runtime();
    const std::uint32_t uid = ReadUid(rt, entity);
    if (uid == 0) return;

    if (IsIndependentBars(rt, entity, uid)) {
        if (IsAnyElementBreaking(uid)) {
            out_value = false;
            return;
        }
        const double max_ep = ReadEntityMaxEp(rt, entity);
        for (std::int32_t e = 1; e <= 5; ++e) {
            if (ReadVanillaEpSlot(rt, entity, e) < max_ep - 1e-5) {
                out_value = false;
                return;
            }
        }
        out_value = AreCustomBarsFull(rt, entity, uid);
        return;
    }

    if (!base_value || defs_by_id_.empty()) return;
    if (!AreCustomBarsFull(rt, entity, uid) || IsAnyCustomElementBreaking(uid)) {
        out_value = false;
    }
}

void CustomEpSystem::OnOverrideEntityIsEpFreeAll(Object* entity, bool base_value,
                                                 std::optional<bool>& out_value) {
    if (base_value || !bus_ || !bus_->Runtime() || !entity || defs_by_id_.empty()) return;
    auto& rt = *bus_->Runtime();
    const std::uint32_t uid = ReadUid(rt, entity);
    if (uid != 0 && !IsIndependentBars(rt, entity, uid) && IsAnyCustomElementBreaking(uid)) {
        out_value = true;
    }
}

void CustomEpSystem::OnOverrideEntityIsInEpBreak(Object* entity, bool base_value,
                                                 std::optional<bool>& out_value) {
    if (base_value || !bus_ || !bus_->Runtime() || !entity) return;
    auto& rt = *bus_->Runtime();
    const std::uint32_t uid = ReadUid(rt, entity);
    if (uid == 0) return;
    const BreakEventFrame* frame = nullptr;
    if (IsBreakEventScopeActive(rt, entity, uid, frame) && frame && frame->is_before_finish) {
        out_value = true;
        return;
    }
    if (IsAnyElementBreaking(uid)) {
        out_value = true;
    }
}

bool CustomEpSystem::OnOverrideCheckTargetEpIsFullNode(Object* node, Object* /*bb*/,
                                                       std::int32_t /*source_type*/,
                                                       ContextSnapshot* snapshot,
                                                       bool& out_result) {
    if (!bus_ || !bus_->Runtime() || !node || !snapshot) return false;
    auto& rt = *bus_->Runtime();
    try {
        std::int32_t target_type = rt.GetField<std::int32_t>(node, "_targetType");
        std::array<void*, 2> targs{snapshot, &target_type};
        Object* target = rt.Call(
            nullptr, rt.FindBoundMethod(native::MethodId::NodesGetActionTarget), targs);
        if (!target) {
            out_result = false;
            return true;
        }
        const std::uint32_t uid = ReadUid(rt, target);
        if (uid == 0) return false;
        const bool indep = IsIndependentBars(rt, target, uid);
        if (defs_by_id_.empty() && !indep) return false;

        const std::int32_t elem_type = rt.GetField<std::int32_t>(node, "_elementType");
        if (elem_type == 0) {  // ElementType.NONE -> check ALL elements
            ++action_node_queries_;
            if (!AreCustomBarsFull(rt, target, uid) || IsAnyElementBreaking(uid)) {
                out_result = false;
                return true;
            }
            if (indep) {
                const double max_ep = ReadEntityMaxEp(rt, target);
                for (std::int32_t e = 1; e <= 5; ++e) {
                    if (ReadVanillaEpSlot(rt, target, e) < max_ep - 1e-5) {
                        out_result = false;
                        return true;
                    }
                }
                out_result = true;
                return true;
            }
            return false;  // Let vanilla check m_epArray[1..5]
        }
        if (elem_type >= 1 && elem_type <= 5) {
            if (!indep) return false;
            ++action_node_queries_;
            if (IsElementBreaking(uid, elem_type)) {
                out_result = false;
                return true;
            }
            const double max_ep = ReadEntityMaxEp(rt, target);
            out_result = (ReadVanillaEpSlot(rt, target, elem_type) >= max_ep - 1e-5);
            return true;
        }
        if (elem_type >= kCustomElementIdBase) {
            ++action_node_queries_;
            const auto it = entities_.find(uid);
            if (it == entities_.end()) {
                out_result = true;
                return true;
            }
            const auto cit = it->second.custom_bars.find(elem_type);
            if (cit == it->second.custom_bars.end() || !cit->second.initialized) {
                out_result = true;
                return true;
            }
            const auto& slot = cit->second;
            if (slot.in_recovery) {
                out_result = false;
                return true;
            }
            const auto* def = FindElementDef(elem_type);
            const FP live_max = ReadEntityMaxEpFp(rt, target);
            FP cap = slot.max_ep_fp;
            FP rem = slot.remaining_fp;
            if (def && def->max_ep_override <= 0.0 && live_max.raw > 0 && cap.raw > 0 &&
                live_max.raw != cap.raw) {
                rem = ScaleFpRatio(rem, cap, live_max);
                cap = live_max;
            }
            out_result = (rem.AsDouble() >= cap.AsDouble() - 1e-5);
            return true;
        }
        return false;
    } catch (const std::exception& e) {
        RecordError("Nodes.CheckTargetEpIsFull", e.what());
        return false;
    }
}

bool CustomEpSystem::OnOverrideFilterByTargetEpRatioNode(Object* node, Object* bb,
                                                         std::int32_t /*source_type*/,
                                                         ContextSnapshot* snapshot,
                                                         bool& out_result) {
    if (!bus_ || !bus_->Runtime() || !node || !snapshot) return false;
    auto& rt = *bus_->Runtime();
    try {
        std::int32_t target_type = rt.GetField<std::int32_t>(node, "_targetType");
        std::array<void*, 2> targs{snapshot, &target_type};
        Object* target = rt.Call(
            nullptr, rt.FindBoundMethod(native::MethodId::NodesGetActionTarget), targs);
        if (!target) {
            out_result = false;
            return true;
        }
        const std::uint32_t uid = ReadUid(rt, target);
        if (uid == 0) return false;
        const bool indep = IsIndependentBars(rt, target, uid);
        const auto it = entities_.find(uid);
        const bool has_custom = (it != entities_.end() && !it->second.custom_bars.empty());
        if (!indep && !has_custom) return false;

        const FP max_ep_fp = ReadEntityMaxEpFp(rt, target);
        if (max_ep_fp.raw <= 0) {
            out_result = false;
            return true;
        }

        ++action_node_queries_;
        FP ratio_fp = FP::One();
        if (indep) {
            if (const auto r = ComputeMinNonBreakingEpRatioFp(rt, target, uid, /*healable_only=*/false)) {
                ratio_fp = *r;
            }
        } else if (!IsVanillaBreakingRaw(rt, target) && !IsAnyElementBreaking(uid)) {
            ratio_fp = UnboxOr<FP>(rt, rt.Call(target, "get_minEpRatio"), FP::One());
        }
        FP threshold_fp = FP::FromFloat(rt.GetField<float>(node, "_epRatio"));
        if (bb) {
            bool show_warn = false;
            std::array<void*, 3> bargs{rt.NewString("ep_ratio"), &threshold_fp, &show_warn};
            threshold_fp = UnboxOr<FP>(
                rt, rt.Call(bb, rt.FindBoundMethod(native::MethodId::BlackboardGetFpOrDefault), bargs),
                threshold_fp);
        }
        std::int32_t cond_type = rt.GetField<std::int32_t>(node, "_condType");
        std::array<void*, 3> cargs{&ratio_fp, &threshold_fp, &cond_type};
        out_result = UnboxOr<bool>(
            rt, rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::MathUtilCompareFp), cargs),
            false);
        return true;
    } catch (const std::exception& e) {
        RecordError("Nodes.FilterByTargetEpRatio", e.what());
        return false;
    }
}

void CustomEpSystem::PatchEpHealFilter(Object* candidate, FP* ep_weight_ptr, FP hp_ratio,
                                       bool& in_out_result) {
    if (!bus_ || !bus_->Runtime() || !candidate || !ep_weight_ptr) return;
    auto& rt = *bus_->Runtime();
    const std::uint32_t uid = ReadUid(rt, candidate);
    if (uid == 0) return;

    const bool indep = IsIndependentBars(rt, candidate, uid);
    const auto it = entities_.find(uid);
    const bool has_custom = (it != entities_.end() && !it->second.custom_bars.empty());
    if (!indep && !has_custom) return;

    const double max_ep = ReadEntityMaxEp(rt, candidate);
    constexpr double kEps = 1e-5;
    const bool hp_not_full = (hp_ratio.AsDouble() < 1.0 - kEps);

    if (!indep) {
        if (IsVanillaBreakingRaw(rt, candidate) || IsAnyCustomElementBreaking(uid)) {
            *ep_weight_ptr = FP::FromDouble(max_ep);
            in_out_result = hp_not_full;
            return;
        }
        const auto custom_min = ComputeMinCustomEpRatio(
            rt, candidate, uid, /*healable_only=*/true, /*skip_in_recovery=*/true);
        if (custom_min.has_value()) {
            const double custom_ep = (*custom_min) * max_ep;
            if (custom_ep < ep_weight_ptr->AsDouble()) {
                *ep_weight_ptr = FP::FromDouble(custom_ep);
                ++filter_ep_heal_overrides_;
            }
            if (ep_weight_ptr->AsDouble() < max_ep - kEps) {
                in_out_result = true;
            }
        }
        return;
    }

    double min_ep = max_ep;
    for (std::int32_t e = 1; e <= 5; ++e) {
        if (!IsElementBreaking(uid, e)) {
            min_ep = std::min(min_ep, ReadVanillaEpSlot(rt, candidate, e));
        }
    }
    if (const auto custom_min = ComputeMinCustomEpRatio(
            rt, candidate, uid, /*healable_only=*/true, /*skip_in_recovery=*/true)) {
        min_ep = std::min(min_ep, (*custom_min) * max_ep);
    }
    *ep_weight_ptr = FP::FromDouble(min_ep);
    in_out_result = hp_not_full || (min_ep < max_ep - kEps);
    ++filter_ep_heal_overrides_;
}

void CustomEpSystem::OnAfterFilterEpMinAscHpRatioAsc(Object* candidate, Object* /*source*/,
                                                     FP* out_weight, FP* out_prior_weight,
                                                     bool& in_out_result) {
    if (!out_weight || !out_prior_weight) return;
    PatchEpHealFilter(candidate, out_weight, *out_prior_weight, in_out_result);
}

void CustomEpSystem::OnAfterFilterHpRatioAscEpMinAsc(Object* candidate, Object* /*source*/,
                                                     FP* out_weight, FP* out_prior_weight,
                                                     bool& in_out_result) {
    if (!out_weight || !out_prior_weight) return;
    PatchEpHealFilter(candidate, out_prior_weight, *out_weight, in_out_result);
}

void CustomEpSystem::OnAfterFilterPreferNotInEpBreak(Object* candidate, Object* /*source*/,
                                                     FP* /*out_weight*/, FP* out_prior_weight,
                                                     bool& /*in_out_result*/) {
    if (!bus_ || !bus_->Runtime() || !candidate || !out_prior_weight) return;
    const std::uint32_t uid = ReadUid(*bus_->Runtime(), candidate);
    if (uid != 0 && IsAnyElementBreaking(uid)) {
        *out_prior_weight = FP::FromInt(1);
    }
}

void CustomEpSystem::OnAfterFilterPreferInEpBreakAndMinEp(Object* candidate, Object* /*source*/,
                                                          FP* /*out_weight*/, FP* out_prior_weight,
                                                          bool& /*in_out_result*/) {
    if (!bus_ || !bus_->Runtime() || !candidate || !out_prior_weight) return;
    auto& rt = *bus_->Runtime();
    const std::uint32_t uid = ReadUid(rt, candidate);
    if (uid == 0) return;
    if (IsAnyElementBreaking(uid)) {
        *out_prior_weight = FP::Zero();
        return;
    }
    if (const auto custom_min = ComputeMinCustomEpRatio(
            rt, candidate, uid, /*healable_only=*/false, /*skip_in_recovery=*/false)) {
        if (*custom_min < out_prior_weight->AsDouble()) {
            *out_prior_weight = FP::FromDouble(std::clamp(*custom_min, 0.0, 1.0));
        }
    }
}

bool CustomEpSystem::OnOverrideFilterIsInEpBreakValidator(Object* validator, Object* target,
                                                          bool& out_result) {
    if (!bus_ || !bus_->Runtime() || !validator || !target) return false;
    auto& rt = *bus_->Runtime();
    try {
        const std::uint32_t uid = ReadUid(rt, target);
        if (uid == 0) return false;
        const bool filter_type = rt.GetField<bool>(validator, "_filterElementDamageType");
        const std::int32_t elem_type = rt.GetField<std::int32_t>(validator, "_elementType");
        const bool indep = IsIndependentBars(rt, target, uid);
        const bool has_custom = entities_.contains(uid) && !entities_.at(uid).custom_bars.empty();
        if (!indep && !has_custom && elem_type < kCustomElementIdBase) {
            return false;
        }

        std::array<void*, 1> args{target};
        const bool base_ok = UnboxOr<bool>(
            rt, rt.Call(validator, rt.FindBoundMethod(native::MethodId::FilterIsInEpBreakBaseValidate), args),
            false);
        if (!base_ok) {
            out_result = false;
            return true;
        }

        ++validator_queries_;
        if (!filter_type) {
            out_result = IsVanillaBreakingRaw(rt, target) || IsAnyElementBreaking(uid);
            return true;
        }
        if (elem_type >= kCustomElementIdBase) {
            out_result = IsElementBreaking(uid, elem_type);
            return true;
        }
        if (elem_type >= 1 && elem_type <= 5) {
            if (indep) {
                out_result = IsElementBreaking(uid, elem_type);
            } else {
                const bool v_brk = IsVanillaBreakingRaw(rt, target);
                const std::int32_t rec = bus_->InvokeOriginalGetEpRecoveryType(target);
                out_result = v_brk && (rec == elem_type);
            }
            return true;
        }
        out_result = false;
        return true;
    } catch (const std::exception& e) {
        RecordError("FilterIsInEpBreakRecoveryValidator.Validate", e.what());
        return false;
    }
}

// ============================================================================
// Telemetry & Inspection JSON
// ============================================================================

Json CustomEpSystem::BuildEntityEpStateJson(Runtime& rt, Object* entity) const {
    if (!entity) return Json(nullptr);
    const std::uint32_t uid = ReadUid(rt, entity);
    const double max_ep = ReadEntityMaxEp(rt, entity);
    const bool is_ep_free = IsEntityEpFreeAll(rt, entity);
    const bool vanilla_in_break = IsVanillaBreakingRaw(rt, entity);
    const std::int32_t vanilla_rec_type =
        bus_ ? bus_->InvokeOriginalGetEpRecoveryType(entity) : 0;

    const auto it = entities_.find(uid);
    const bool indep = IsIndependentBars(rt, entity, uid);

    Json vanilla_obj = Json::object();
    for (std::int32_t e = 1; e <= 5; ++e) {
        const std::string name = std::string(ElementTypeName(e));
        const double rem = ReadVanillaEpSlot(rt, entity, e);
        bool in_rec = false;
        double tot = 0.0;
        double ela = 0.0;
        std::int32_t cnt = 0;
        if (indep && it != entities_.end()) {
            const auto& slot = it->second.vanilla_breaks[static_cast<std::size_t>(e)];
            in_rec = slot.in_recovery;
            tot = slot.total_fp.AsDouble();
            ela = slot.elapsed_fp.AsDouble();
            cnt = slot.break_count;
        } else if (vanilla_in_break && vanilla_rec_type == e) {
            in_rec = true;
            if (Object* ep_ctrl = ReadFieldObj(rt, entity, "m_epController")) {
                auto* ep_cls = rt.GetObjectClass(ep_ctrl);
                if (rt.HasField(ep_cls, "m_epRecoverTotal")) {
                    tot = rt.GetField<FP>(ep_ctrl, "m_epRecoverTotal").AsDouble();
                }
                if (rt.HasField(ep_cls, "m_epRecoverElapsed")) {
                    ela = rt.GetField<FP>(ep_ctrl, "m_epRecoverElapsed").AsDouble();
                }
            }
        }
        vanilla_obj[name] = Json{
            {"elementId", e},
            {"remaining", SafeNum(rem)},
            {"maxEp", SafeNum(max_ep)},
            {"inBreak", in_rec},
            {"recoverTotal", SafeNum(tot)},
            {"recoverElapsed", SafeNum(ela)},
            {"breakCount", cnt},
        };
    }

    Json custom_obj = Json::object();
    for (const auto& [cid, def] : defs_by_id_) {
        double rem = (def.max_ep_override > 0.0) ? def.max_ep_override : max_ep;
        double cap = rem;
        bool in_rec = false;
        double tot = 0.0;
        double ela = 0.0;
        std::int32_t cnt = 0;
        double dmg_taken = 0.0;
        double healed = 0.0;
        if (it != entities_.end()) {
            if (const auto cit = it->second.custom_bars.find(cid); cit != it->second.custom_bars.end()) {
                const auto& slot = cit->second;
                FP rem_fp = slot.remaining_fp;
                FP cap_fp = slot.max_ep_fp;
                const FP live_max = FP::FromDouble(max_ep);
                if (def.max_ep_override <= 0.0 && live_max.raw > 0 && cap_fp.raw > 0 &&
                    live_max.raw != cap_fp.raw) {
                    rem_fp = ScaleFpRatio(rem_fp, cap_fp, live_max);
                    cap_fp = live_max;
                }
                rem = rem_fp.AsDouble();
                cap = cap_fp.AsDouble();
                in_rec = slot.in_recovery;
                tot = slot.total_fp.AsDouble();
                ela = slot.elapsed_fp.AsDouble();
                cnt = slot.break_count;
                dmg_taken = slot.total_damage_taken;
                healed = slot.total_healed;
            }
        }
        custom_obj[def.key] = Json{
            {"elementId", cid},
            {"remaining", SafeNum(rem)},
            {"maxEp", SafeNum(cap)},
            {"inBreak", in_rec},
            {"recoverTotal", SafeNum(tot)},
            {"recoverElapsed", SafeNum(ela)},
            {"breakCount", cnt},
            {"totalDamageTaken", SafeNum(dmg_taken)},
            {"totalHealed", SafeNum(healed)},
        };
    }

    Json active_breaks = Json::array();
    for (std::int32_t e = 1; e <= 5; ++e) {
        const bool brk = (indep && it != entities_.end())
                             ? IsElementBreaking(uid, e)
                             : (vanilla_in_break && vanilla_rec_type == e);
        if (brk) active_breaks.push_back(std::string(ElementTypeName(e)));
    }
    for (const auto& [cid, def] : defs_by_id_) {
        if (IsElementBreaking(uid, cid)) active_breaks.push_back(def.key);
    }

    return Json{
        {"uid", uid},
        {"id", ReadEntityId(rt, entity)},
        {"independentBars", indep},
        {"maxEp", SafeNum(max_ep)},
        {"isEpFreeAll", is_ep_free},
        {"vanillaInBreak", vanilla_in_break},
        {"vanillaRecoveryType", std::string(ElementTypeName(vanilla_rec_type))},
        {"activeBreaks", std::move(active_breaks)},
        {"vanilla", std::move(vanilla_obj)},
        {"custom", std::move(custom_obj)},
    };
}

Json CustomEpSystem::SerializeTelemetryJson() const {
    Json defs = Json::array();
    for (const auto& [cid, def] : defs_by_id_) {
        defs.push_back(Json{
            {"key", def.key},
            {"element_id", cid},
            {"char_break_duration", def.char_break_duration},
            {"enemy_break_duration", def.enemy_break_duration},
            {"max_ep_override", SafeNum(def.max_ep_override)},
            {"char_break_damage", SafeNum(def.char_break_damage)},
            {"enemy_break_damage", SafeNum(def.enemy_break_damage)},
            {"break_damage_type", def.break_damage_type},
            {"healable", def.healable},
            {"natural_recovery", def.natural_recovery},
            {"respect_ep_resistance", def.respect_ep_resistance},
            {"char_break_buffs", def.char_break_buffs},
            {"enemy_break_buffs", def.enemy_break_buffs},
            {"ui_color", Json::array({def.ui_color[0], def.ui_color[1], def.ui_color[2], def.ui_color[3]})},
            {"ui_break_color", Json::array({def.ui_break_color[0], def.ui_break_color[1], def.ui_break_color[2], def.ui_break_color[3]})},
            {"ui_icon_path", def.ui_icon_path},
        });
    }

    Json ents = Json::object();
    for (const auto& [uid, st] : entities_) {
        Json vbreaks = Json::object();
        for (std::int32_t e = 1; e <= 5; ++e) {
            const auto& slot = st.vanilla_breaks[static_cast<std::size_t>(e)];
            if (slot.in_recovery || slot.break_count > 0) {
                vbreaks[std::string(ElementTypeName(e))] = Json{
                    {"in_recovery", slot.in_recovery},
                    {"total", SafeNum(slot.total_fp.AsDouble())},
                    {"elapsed", SafeNum(slot.elapsed_fp.AsDouble())},
                    {"break_count", slot.break_count},
                };
            }
        }
        Json cbars = Json::object();
        for (const auto& [cid, slot] : st.custom_bars) {
            cbars[ElementName(cid)] = Json{
                {"element_id", cid},
                {"remaining", SafeNum(slot.remaining_fp.AsDouble())},
                {"max_ep", SafeNum(slot.max_ep_fp.AsDouble())},
                {"in_recovery", slot.in_recovery},
                {"total", SafeNum(slot.total_fp.AsDouble())},
                {"elapsed", SafeNum(slot.elapsed_fp.AsDouble())},
                {"break_count", slot.break_count},
                {"total_damage_taken", SafeNum(slot.total_damage_taken)},
                {"total_healed", SafeNum(slot.total_healed)},
            };
        }
        ents[std::to_string(uid)] = Json{
            {"id", st.entity_id},
            {"side", st.entity_side},
            {"independent_bars", IsIndependentBars(uid)},
            {"vanilla_breaks", std::move(vbreaks)},
            {"custom_bars", std::move(cbars)},
        };
    }

    return Json{
        {"active", bus_ ? bus_->EpSystemActive() : false},
        {"independent_bars_global", independent_bars_global_},
        {"ep_rules",
         Json{
             {"independent_bars", rules_.independent_bars},
             {"concurrent_breaks", rules_.concurrent_breaks},
             {"scope", std::string(ScopeName(rules_.scope))},
             {"retrigger_active_break_listeners", rules_.retrigger_active_break_listeners},
             {"ui_mode", rules_.ui_mode},
             {"carousel_interval_frames", rules_.carousel_interval_frames},
         }},
        {"registered_elements", std::move(defs)},
        {"total_custom_breaks", total_custom_breaks_},
        {"total_concurrent_vanilla_breaks", total_concurrent_vanilla_breaks_},
        {"action_node_queries", action_node_queries_},
        {"on_before_try_set_ep_zero_calls", on_before_try_set_ep_zero_calls_},
        {"filter_ep_heal_overrides", filter_ep_heal_overrides_},
        {"validator_queries", validator_queries_},
        {"before_finish_skipped_unfiltered", before_finish_skipped_unfiltered_},
        {"ep_break_finish_skipped", ep_break_finish_skipped_},
        {"giant_boss_hud_updates", giant_boss_hud_updates_},
        {"entities", std::move(ents)},
        {"errors", errors_},
    };
}

// ============================================================================
// Dual-Entry HUD Display (UIHudUnitEpSlider + UIEnemyGiantBossInfoPanel)
// ============================================================================

CustomEpSystem::DisplaySlotSelection CustomEpSystem::PickDisplaySlot(Runtime& rt, Object* owner,
                                                                     std::uint32_t uid, bool indep) {
    if (!owner || uid == 0) return {};

    // Non-independent mode: only hijack slider when a custom 100+ element should take precedence.
    if (!indep) {
        if (defs_by_id_.empty()) return {};
        const auto it = entities_.find(uid);
        if (it == entities_.end() || it->second.custom_bars.empty()) return {};

        std::int32_t best_break_id = 0;
        std::uint64_t best_break_seq = 0;
        for (const auto& [cid, slot] : it->second.custom_bars) {
            if (!slot.initialized || !slot.in_recovery) continue;
            if (best_break_id == 0 || slot.break_seq >= best_break_seq) {
                best_break_id = cid;
                best_break_seq = slot.break_seq;
            }
        }
        if (best_break_id != 0) return {best_break_id, true};
        if (IsVanillaBreakingRaw(rt, owner)) return {};

        const double live_max = ReadEntityMaxEp(rt, owner);
        double best_custom_ratio = 1.0;
        std::int32_t best_custom_id = 0;
        for (const auto& [cid, slot] : it->second.custom_bars) {
            if (!slot.initialized) continue;
            const auto* def = FindElementDef(cid);
            if (!def) continue;
            FP cap = slot.max_ep_fp;
            FP rem = slot.remaining_fp;
            const FP live_max_fp = FP::FromDouble(live_max);
            if (def->max_ep_override <= 0.0 && live_max_fp.raw > 0 && cap.raw > 0 &&
                live_max_fp.raw != cap.raw) {
                rem = ScaleFpRatio(rem, cap, live_max_fp);
                cap = live_max_fp;
            }
            if (cap.raw <= 0 || rem.AsDouble() >= cap.AsDouble() - 1e-4) continue;
            const double ratio = std::clamp(rem.AsDouble() / cap.AsDouble(), 0.0, 1.0);
            if (best_custom_id == 0 || ratio < best_custom_ratio) {
                best_custom_ratio = ratio;
                best_custom_id = cid;
            }
        }
        if (best_custom_id == 0) return {};

        double vanilla_min_ratio = 1.0;
        if (live_max > 0.0) {
            for (std::int32_t e = 1; e <= 5; ++e) {
                const double r = std::clamp(ReadVanillaEpSlot(rt, owner, e) / live_max, 0.0, 1.0);
                if (r < vanilla_min_ratio) vanilla_min_ratio = r;
            }
        }
        if (best_custom_ratio < vanilla_min_ratio - 1e-5 || vanilla_min_ratio >= 1.0 - 1e-4) {
            return {best_custom_id, false};
        }
        return {};
    }

    // Independent mode: unified candidate pool across vanilla 1..5 AND custom 100+.
    const auto it = entities_.find(uid);

    struct BreakCand {
        std::int32_t elem_id = 0;
        std::uint64_t seq = 0;
    };
    std::vector<BreakCand> breaking;
    if (it != entities_.end()) {
        for (std::int32_t e = 1; e <= 5; ++e) {
            const auto& slot = it->second.vanilla_breaks[static_cast<std::size_t>(e)];
            if (slot.in_recovery) breaking.push_back({e, slot.break_seq});
        }
        for (const auto& [cid, slot] : it->second.custom_bars) {
            if (slot.initialized && slot.in_recovery) breaking.push_back({cid, slot.break_seq});
        }
    } else if (IsVanillaBreakingRaw(rt, owner)) {
        const std::int32_t rec = bus_ ? bus_->InvokeOriginalGetEpRecoveryType(owner) : 0;
        if (rec >= 1 && rec <= 5) breaking.push_back({rec, 1});
    }

    if (!breaking.empty()) {
        std::sort(breaking.begin(), breaking.end(), [](const BreakCand& a, const BreakCand& b) {
            return (a.seq != b.seq) ? (a.seq < b.seq) : (a.elem_id < b.elem_id);
        });
        if (breaking.size() == 1 || rules_.ui_mode == "priority") {
            return {breaking.back().elem_id, true};
        }
        const std::uint64_t frame = ReadLogicalFrame(rt);
        if (it != entities_.end() && it->second.last_event_elem_id > 0 &&
            frame >= it->second.last_event_frame &&
            (frame - it->second.last_event_frame) < kCarouselEventHoldFrames) {
            for (const auto& c : breaking) {
                if (c.elem_id == it->second.last_event_elem_id) {
                    return {c.elem_id, true};
                }
            }
        }
        const std::uint64_t interval = std::max<std::uint64_t>(1, rules_.carousel_interval_frames);
        const std::size_t idx = static_cast<std::size_t>((frame / interval) % breaking.size());
        return {breaking[idx].elem_id, true};
    }

    // No active breaks: gather all partially accumulated (remaining < maxEp) slots.
    struct DmgCand {
        std::int32_t elem_id = 0;
        double ratio = 1.0;
    };
    std::vector<DmgCand> damaged;
    const double live_max = ReadEntityMaxEp(rt, owner);
    if (live_max > 0.0) {
        for (std::int32_t e = 1; e <= 5; ++e) {
            const double rem = ReadVanillaEpSlot(rt, owner, e);
            if (rem < live_max - 1e-4) {
                damaged.push_back({e, std::clamp(rem / live_max, 0.0, 1.0)});
            }
        }
    }
    if (it != entities_.end()) {
        const FP live_max_fp = FP::FromDouble(live_max);
        for (const auto& [cid, slot] : it->second.custom_bars) {
            if (!slot.initialized) continue;
            const auto* def = FindElementDef(cid);
            if (!def) continue;
            FP cap = slot.max_ep_fp;
            FP rem = slot.remaining_fp;
            if (def->max_ep_override <= 0.0 && live_max_fp.raw > 0 && cap.raw > 0 &&
                live_max_fp.raw != cap.raw) {
                rem = ScaleFpRatio(rem, cap, live_max_fp);
                cap = live_max_fp;
            }
            if (cap.raw > 0 && rem.AsDouble() < cap.AsDouble() - 1e-4) {
                damaged.push_back({cid, std::clamp(rem.AsDouble() / cap.AsDouble(), 0.0, 1.0)});
            }
        }
    }
    if (damaged.empty()) return {};

    std::sort(damaged.begin(), damaged.end(), [](const DmgCand& a, const DmgCand& b) {
        if (std::abs(a.ratio - b.ratio) > 1e-6) return a.ratio < b.ratio;
        return a.elem_id < b.elem_id;
    });
    if (damaged.size() == 1 || rules_.ui_mode == "priority") {
        return {damaged.front().elem_id, false};
    }

    const std::uint64_t frame = ReadLogicalFrame(rt);
    if (it != entities_.end() && it->second.last_event_elem_id > 0 &&
        frame >= it->second.last_event_frame &&
        (frame - it->second.last_event_frame) < kCarouselEventHoldFrames) {
        for (const auto& c : damaged) {
            if (c.elem_id == it->second.last_event_elem_id) {
                return {c.elem_id, false};
            }
        }
    }
    const std::uint64_t interval = std::max<std::uint64_t>(1, rules_.carousel_interval_frames);
    const std::size_t idx = static_cast<std::size_t>((frame / interval) % damaged.size());
    return {damaged[idx].elem_id, false};
}

bool CustomEpSystem::ApplySliderDisplay(Runtime& rt, Object* slider, Object* owner, std::uint32_t uid,
                                        const DisplaySlotSelection& sel) {
    if (!slider || !owner || sel.elem_id <= 0) return false;
    const FP live_max_fp = ReadEntityMaxEpFp(rt, owner);
    const double live_max = live_max_fp.AsDouble();

    std::int32_t ui_type = sel.elem_id;
    float cur_f = 0.0f;
    float max_f = static_cast<float>(live_max > 0.0 ? live_max : 1000.0);
    bool in_rec = sel.in_recovery;
    bool play_break = false;
    bool play_hit = false;

    if (sel.elem_id >= kCustomElementIdBase) {
        const auto* def = FindElementDef(sel.elem_id);
        if (!def) return false;
        auto it = entities_.find(uid);
        if (it == entities_.end()) return false;
        auto cit = it->second.custom_bars.find(sel.elem_id);
        if (cit == it->second.custom_bars.end() || !cit->second.initialized) return false;
        auto& slot = cit->second;
        if (!EnsureSliderElementDatas(rt, slider, sel.elem_id, *def)) return false;

        ui_type = UiElementTypeForCustomId(sel.elem_id);
        FP cap = slot.max_ep_fp;
        FP rem = slot.remaining_fp;
        if (def->max_ep_override <= 0.0 && live_max_fp.raw > 0 && cap.raw > 0 &&
            live_max_fp.raw != cap.raw) {
            rem = ScaleFpRatio(rem, cap, live_max_fp);
            cap = live_max_fp;
        }
        cur_f = rem.AsFloat();
        max_f = (cap.raw > 0) ? cap.AsFloat() : 1000.0f;
        in_rec = slot.in_recovery;
        if (slot.pending_break_anim) {
            slot.pending_break_anim = false;
            slot.pending_hit_anim = false;
            play_break = true;
        } else if (slot.pending_hit_anim) {
            slot.pending_hit_anim = false;
            play_hit = true;
        }
    } else if (sel.elem_id >= 1 && sel.elem_id <= 5) {
        ui_type = sel.elem_id;
        cur_f = static_cast<float>(ReadVanillaEpSlot(rt, owner, sel.elem_id));
        if (auto it = entities_.find(uid); it != entities_.end()) {
            auto& slot = it->second.vanilla_breaks[static_cast<std::size_t>(sel.elem_id)];
            in_rec = slot.in_recovery;
            if (slot.pending_break_anim) {
                slot.pending_break_anim = false;
                slot.pending_hit_anim = false;
                play_break = true;
            } else if (slot.pending_hit_anim) {
                slot.pending_hit_anim = false;
                play_hit = true;
            }
        }
    } else {
        return false;
    }

    std::array<void*, 2> vargs{&cur_f, &max_f};
    rt.Call(slider, rt.FindBoundMethod(native::MethodId::UiTextSliderSetValue), vargs);

    std::array<void*, 2> rargs{&in_rec, &ui_type};
    rt.Call(slider, rt.FindBoundMethod(native::MethodId::UiFollowEpSliderSetInRecovery), rargs);

    std::array<void*, 1> targs{&ui_type};
    rt.Call(slider, rt.FindBoundMethod(native::MethodId::UiFollowEpSliderSetElementType), targs);

    if (play_break) {
        rt.Call(slider, rt.FindBoundMethod(native::MethodId::UiFollowEpSliderSetEpBreakAnim), targs);
    } else if (play_hit) {
        rt.Call(slider, rt.FindBoundMethod(native::MethodId::UiFollowEpSliderSetEpHitAnim), targs);
    }
    return true;
}

Object* CustomEpSystem::LoadCustomElementSprite(Runtime& rt, const CustomElementDef& def) {
    if (def.ui_icon_path.empty()) return nullptr;
    const std::string resolved = util::NormalizeNativeFilePath(def.ui_icon_path);
    return CustomRuntime::Instance().Injector().LoadExternalUiSprite(rt, resolved);
}

bool CustomEpSystem::EnsureSliderElementDatas(Runtime& rt, Object* slider,
                                              std::int32_t elem_id, const CustomElementDef& def) {
    if (!slider || elem_id < kCustomElementIdBase) return false;
    const std::int32_t ui_type = UiElementTypeForCustomId(elem_id);
    const std::size_t target_idx = static_cast<std::size_t>(ui_type - 1);
    const std::size_t req_len = target_idx + 1;

    try {
        Object* arr = rt.GetField<Object*>(slider, "_elementDatas");
        if (!arr) return false;
        const std::int32_t slider_iid = UnboxOr<std::int32_t>(rt, rt.Call(slider, "GetInstanceID"), 0);
        const std::size_t cur_len = rt.ArrayLength(arr);
        if (cur_len >= req_len && slider_seeded_elems_[slider_iid].count(elem_id) > 0) {
            return true;
        }

        auto* elem_cls = rt.ArrayElementClass(rt.GetObjectClass(arr));
        if (!elem_cls) return false;

        Object* fallback_icon = nullptr;
        if (cur_len > 0) {
            if (Object* first_box = rt.ArrayGetValue(arr, 0)) {
                fallback_icon = rt.GetField<Object*>(first_box, "elementIcon");
            }
        }

        Object* target_arr = arr;
        if (cur_len < req_len) {
            target_arr = rt.NewArray(elem_cls, req_len);
            if (!target_arr) return false;
            std::int32_t copy_len = static_cast<std::int32_t>(cur_len);
            std::array<void*, 3> cargs{arr, target_arr, &copy_len};
            rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::CopyArray), cargs);
            SetRef(rt, slider, "_elementDatas", target_arr);
        }

        Object* custom_icon = LoadCustomElementSprite(rt, def);
        Object* boxed = rt.New(elem_cls, false);
        native::Color c_main{def.ui_color[0], def.ui_color[1], def.ui_color[2], def.ui_color[3]};
        native::Color c_brk{def.ui_break_color[0], def.ui_break_color[1], def.ui_break_color[2],
                            def.ui_break_color[3]};
        rt.SetField(boxed, "elementColor", &c_main, sizeof(c_main));
        SetRef(rt, boxed, "elementIcon", custom_icon ? custom_icon : fallback_icon);
        rt.SetField(boxed, "epBreakColor", &c_brk, sizeof(c_brk));
        rt.ArraySetValue(target_arr, target_idx, boxed);

        slider_seeded_elems_[slider_iid].insert(elem_id);
        return true;
    } catch (const std::exception& e) {
        RecordError("EnsureSliderElementDatas", e.what());
        return false;
    }
}

bool CustomEpSystem::ShouldSuppressHudDirectAnim(Runtime& rt, Object* owner, Object* arg,
                                                 bool is_modifier) const {
    if (!owner) return false;
    const std::uint32_t uid = ReadUid(rt, owner);
    if (uid != 0 && IsIndependentBars(rt, owner, uid)) {
        return true;
    }
    if (uid != 0 && IsAnyCustomElementBreaking(uid)) {
        return true;
    }
    if (arg) {
        if (is_modifier) {
            auto* mod_cls = rt.TryFindClass("Torappu.Battle", "Modifier");
            if (mod_cls && rt.IsInstance(arg, mod_cls)) {
                const Modifier mod = UnboxOr<Modifier>(rt, arg, Modifier{});
                if (mod.element_type >= kCustomElementIdBase || mod.element_type >= 6 ||
                    mod.element_type < 0) {
                    return true;
                }
            }
        } else {
            auto* elem_cls = rt.TryFindClass("Torappu.Battle", "ElementType");
            if (elem_cls && rt.IsInstance(arg, elem_cls)) {
                const std::int32_t elem_type = UnboxOr<std::int32_t>(rt, arg, 0);
                if (elem_type >= kCustomElementIdBase || elem_type >= 6 || elem_type < 0) {
                    return true;
                }
            }
        }
    }
    return false;
}

bool CustomEpSystem::OnOverrideHudEpSliderUpdatePlugin(Object* slider) {
    if (!bus_ || !bus_->Runtime() || !slider) return false;
    auto& rt = *bus_->Runtime();
    try {
        Object* owner = ReadFieldObj(rt, slider, "m_owner");
        if (!owner) return false;
        const std::uint32_t uid = ReadUid(rt, owner);
        if (uid == 0) return false;
        const bool indep = IsIndependentBars(rt, owner, uid);
        if (defs_by_id_.empty() && !indep) return false;

        const DisplaySlotSelection sel = PickDisplaySlot(rt, owner, uid, indep);
        if (sel.elem_id == 0) return false;
        return ApplySliderDisplay(rt, slider, owner, uid, sel);
    } catch (const std::exception& e) {
        RecordError("OnOverrideHudEpSliderUpdatePlugin", e.what());
        return false;
    }
}

bool CustomEpSystem::OnOverrideHudEpSliderAppliedModifier(Object* slider, Object* arg) {
    if (!bus_ || !bus_->Runtime() || !slider) return false;
    auto& rt = *bus_->Runtime();
    try {
        Object* owner = ReadFieldObj(rt, slider, "m_owner");
        return ShouldSuppressHudDirectAnim(rt, owner, arg, /*is_modifier=*/true);
    } catch (const std::exception& e) {
        RecordError("OnOverrideHudEpSliderAppliedModifier", e.what());
        return false;
    }
}

bool CustomEpSystem::OnOverrideHudEpSliderElementBreak(Object* slider, Object* arg) {
    if (!bus_ || !bus_->Runtime() || !slider) return false;
    auto& rt = *bus_->Runtime();
    try {
        Object* owner = ReadFieldObj(rt, slider, "m_owner");
        return ShouldSuppressHudDirectAnim(rt, owner, arg, /*is_modifier=*/false);
    } catch (const std::exception& e) {
        RecordError("OnOverrideHudEpSliderElementBreak", e.what());
        return false;
    }
}

bool CustomEpSystem::OnOverrideGiantBossUpdateEp(Object* panel, Object* owner_iface) {
    if (!bus_ || !bus_->Runtime() || !panel) return false;
    auto& rt = *bus_->Runtime();
    try {
        Object* slider = ReadFieldObj(rt, panel, "_epSlider");
        if (!slider) return false;

        Object* owner = nullptr;
        auto* ent_cls = rt.TryFindClass("Torappu.Battle", "Entity");
        if (owner_iface && ent_cls && rt.IsInstance(owner_iface, ent_cls)) {
            owner = owner_iface;
        } else if (rt.HasField(rt.GetObjectClass(panel), "m_ownerEntityPtr")) {
            const ObjectPtr ptr = rt.GetField<ObjectPtr>(panel, "m_ownerEntityPtr");
            owner = ptr.obj;
        }
        if (!owner) return false;

        const std::uint32_t uid = ReadUid(rt, owner);
        if (uid == 0) return false;
        const bool indep = IsIndependentBars(rt, owner, uid);
        if (defs_by_id_.empty() && !indep) return false;

        const DisplaySlotSelection sel = PickDisplaySlot(rt, owner, uid, indep);
        if (sel.elem_id == 0) {
            if (!indep) return false;  // Let vanilla hide or render vanilla bars cleanly
            bool in_rec = false;
            std::int32_t none_type = 0;
            std::array<void*, 2> rargs{&in_rec, &none_type};
            rt.Call(slider, rt.FindBoundMethod(native::MethodId::UiFollowEpSliderSetInRecovery), rargs);
            if (const auto* get_go = rt.TryFindMethod(slider, "get_gameObject", 0)) {
                if (Object* go = rt.Call(slider, get_go)) {
                    bool active = false;
                    std::array<void*, 1> aargs{&active};
                    rt.Call(go, rt.FindBoundMethod(native::MethodId::GameObjectSetActive), aargs);
                }
            }
            ++giant_boss_hud_updates_;
            return true;
        }

        if (const auto* get_go = rt.TryFindMethod(slider, "get_gameObject", 0)) {
            if (Object* go = rt.Call(slider, get_go)) {
                bool active = true;
                std::array<void*, 1> aargs{&active};
                rt.Call(go, rt.FindBoundMethod(native::MethodId::GameObjectSetActive), aargs);
            }
        }
        if (ApplySliderDisplay(rt, slider, owner, uid, sel)) {
            ++giant_boss_hud_updates_;
            return true;
        }
        return false;
    } catch (const std::exception& e) {
        RecordError("OnOverrideGiantBossUpdateEp", e.what());
        return false;
    }
}

bool CustomEpSystem::OnOverrideGiantBossElementBreak(Object* panel, Object* arg) {
    if (!bus_ || !bus_->Runtime() || !panel) return false;
    auto& rt = *bus_->Runtime();
    try {
        Object* owner = nullptr;
        if (rt.HasField(rt.GetObjectClass(panel), "m_ownerEntityPtr")) {
            const ObjectPtr ptr = rt.GetField<ObjectPtr>(panel, "m_ownerEntityPtr");
            owner = ptr.obj;
        }
        return ShouldSuppressHudDirectAnim(rt, owner, arg, /*is_modifier=*/false);
    } catch (const std::exception& e) {
        RecordError("OnOverrideGiantBossElementBreak", e.what());
        return false;
    }
}

}  // namespace ark::engine
