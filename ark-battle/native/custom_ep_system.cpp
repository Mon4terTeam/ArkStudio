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
// UIFollowEpSlider skips ElementType == 0 (NONE) and 6 (ENUM_CNT), indexing `_elementDatas[type - 1]`.
// Map custom element_id >= 100 deterministically to synthetic UI ElementType >= 7 (array index >= 6).
constexpr std::int32_t kCustomUiElementTypeBase = 7;

constexpr std::int32_t UiElementTypeForCustomId(std::int32_t element_id) noexcept {
    return kCustomUiElementTypeBase + (element_id - CustomEpSystem::kCustomElementIdBase);
}

double SafeNum(double v) noexcept {
    return std::isfinite(v) ? v : 0.0;
}

std::string ReadEntityId(Runtime& rt, Object* entity) {
    if (!entity) return {};
    const auto* m = rt.TryFindMethod(entity, "get_id", 0);
    return m ? ReadStrOr(rt, rt.Call(entity, m)) : std::string{};
}

Object* ReadFieldObj(Runtime& rt, Object* obj, std::string_view field) {
    if (!obj) return nullptr;
    if (!rt.HasField(rt.GetObjectClass(obj), field)) return nullptr;
    return rt.GetField<Object*>(obj, field);
}

double ReadVanillaEpSlot(Runtime& rt, Object* entity, std::int32_t elem_id) {
    if (!entity || elem_id < 1 || elem_id > 5) return 0.0;
    Object* arr = ReadFieldObj(rt, entity, "m_epArray");
    if (!arr) return 0.0;
    const std::size_t len = rt.ArrayLength(arr);
    if (static_cast<std::size_t>(elem_id) >= len) return 0.0;
    Object* box = rt.ArrayGetValue(arr, static_cast<std::size_t>(elem_id));
    return UnboxOr<FP>(rt, box, FP::Zero()).AsDouble();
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

void NotifyBuffContainerEpBreakFinish(Runtime& rt, Object* entity) {
    if (!entity) return;
    const auto* get_bc = rt.TryFindMethod(entity, "get_buffContainer", 0);
    Object* bc = get_bc ? rt.Call(entity, get_bc) : nullptr;
    if (!bc) return;
    if (const auto* before_m = rt.TryFindMethod(bc, "OnBeforeEPBreakFinish", 0)) {
        rt.Call(bc, before_m);
    }
    if (const auto* fin_m = rt.TryFindMethod(bc, "OnEPBreakFinish", 0)) {
        rt.Call(bc, fin_m);
    }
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
    independent_bars_global_ = false;
    independent_entities_.clear();
    non_independent_entities_.clear();
    next_element_id_ = kCustomElementIdBase;
    defs_by_id_.clear();
    key_to_id_.clear();
    slider_seeded_elems_.clear();
    entities_.clear();
    break_seq_counter_ = 0;
    total_custom_breaks_ = 0;
    total_concurrent_vanilla_breaks_ = 0;
    action_node_queries_ = 0;
    on_before_try_set_ep_zero_calls_ = 0;
    filter_ep_heal_overrides_ = 0;
    validator_queries_ = 0;
    errors_.clear();
    UpdateBusActiveFlag();
}

void CustomEpSystem::UpdateBusActiveFlag() noexcept {
    if (!bus_) return;
    const bool active = independent_bars_global_ ||
                        !independent_entities_.empty() ||
                        !defs_by_id_.empty();
    bus_->SetEpSystemActive(active);
}

void CustomEpSystem::RecordError(std::string_view tag, std::string_view msg) {
    if (errors_.size() < 256) {
        errors_.push_back("[ARK_EP_SYS:" + std::string(tag) + "] " + std::string(msg));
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
    non_independent_entities_.clear();
    UpdateBusActiveFlag();
}

void CustomEpSystem::SetIndependentBarsForEntity(std::uint32_t entity_uid, bool enabled) {
    if (entity_uid == 0) return;
    if (enabled) {
        non_independent_entities_.erase(entity_uid);
        independent_entities_.insert(entity_uid);
    } else {
        independent_entities_.erase(entity_uid);
        if (independent_bars_global_) {
            non_independent_entities_.insert(entity_uid);
        }
    }
    UpdateBusActiveFlag();
}

bool CustomEpSystem::IsIndependentBars(std::uint32_t entity_uid) const noexcept {
    if (entity_uid != 0) {
        if (non_independent_entities_.contains(entity_uid)) return false;
        if (independent_entities_.contains(entity_uid)) return true;
    }
    return independent_bars_global_;
}

bool CustomEpSystem::IsEntityAllyChar(Runtime& rt, Object* entity) const {
    if (!entity) return false;
    auto* char_cls = rt.TryFindClass("Torappu.Battle", "Character");
    if (!char_cls || !rt.IsInstance(entity, char_cls)) return false;
    const auto* get_side = rt.TryFindMethod(entity, "get_side", 0);
    if (!get_side) return false;
    const std::int32_t side = UnboxOr<std::int32_t>(rt, rt.Call(entity, get_side), 0);
    return side == 1;  // SideType.ALLY
}

double CustomEpSystem::ReadEntityMaxEp(Runtime& rt, Object* entity) const {
    if (!entity) return 1000.0;
    const auto* get_max = rt.TryFindMethod(entity, "get_maxEp", 0);
    if (!get_max) return 1000.0;
    const double max_ep = UnboxOr<FP>(rt, rt.Call(entity, get_max), FP::FromInt(1000)).AsDouble();
    return (std::isfinite(max_ep) && max_ep > 0.0) ? max_ep : 1000.0;
}

double CustomEpSystem::ReadEntityBreakRecoverSpeed(Runtime& rt, Object* entity) const {
    if (!entity) return 1.0;
    const auto* get_spd = rt.TryFindMethod(entity, "get_epBreakRecoverSpeed", 0);
    if (!get_spd) return 1.0;
    const double spd = UnboxOr<FP>(rt, rt.Call(entity, get_spd), FP::One()).AsDouble();
    return (std::isfinite(spd) && spd >= 0.0) ? spd : 1.0;
}

double CustomEpSystem::ReadEntityEpRecoveryPerSec(Runtime& rt, Object* entity) const {
    if (!entity) return 0.0;
    const auto* get_attrs = rt.TryFindMethod(entity, "get_attributes", 0);
    Object* attrs = get_attrs ? rt.Call(entity, get_attrs) : nullptr;
    if (!attrs) return 0.0;
    std::int32_t attr_type = kAttrEpRecoveryPerSec;
    std::array<void*, 1> args{&attr_type};
    const double v = UnboxOr<FP>(
        rt, rt.Call(attrs, rt.FindBoundMethod(native::MethodId::AttributesGetValueCall), args),
        FP::Zero()).AsDouble();
    return (std::isfinite(v) && v > 0.0) ? v : 0.0;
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
    slot.total = rt.HasField(ep_cls, "m_epRecoverTotal")
                     ? rt.GetField<FP>(ep_controller, "m_epRecoverTotal").AsDouble()
                     : 0.0;
    slot.elapsed = rt.HasField(ep_cls, "m_epRecoverElapsed")
                       ? rt.GetField<FP>(ep_controller, "m_epRecoverElapsed").AsDouble()
                       : 0.0;
    slot.break_seq = ++break_seq_counter_;
    CopyBuffUidsFromControllerList(rt, ep_controller, slot.buff_uids);
}

CustomEpSystem::CustomEpSlot& CustomEpSystem::EnsureCustomSlot(Runtime& rt, Object* entity,
                                                               std::uint32_t uid,
                                                               const CustomElementDef& def) {
    auto& st = entities_[uid];
    if (st.entity_id.empty()) st.entity_id = ReadEntityId(rt, entity);
    auto& slot = st.custom_bars[def.element_id];
    const double live_max = (def.max_ep_override > 0.0) ? def.max_ep_override : ReadEntityMaxEp(rt, entity);
    if (!slot.initialized) {
        slot.initialized = true;
        slot.max_ep = live_max;
        slot.remaining = live_max;
        slot.in_recovery = false;
        slot.total = 0.0;
        slot.elapsed = 0.0;
        slot.recover_accum = 0.0;
    } else if (def.max_ep_override <= 0.0 && live_max > 0.0 && slot.max_ep > 0.0 &&
               std::abs(live_max - slot.max_ep) > 1e-6) {
        slot.remaining = std::clamp((slot.remaining / slot.max_ep) * live_max, 0.0, live_max);
        slot.max_ep = live_max;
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

std::optional<double> CustomEpSystem::ComputeMinCustomEpRatio(Runtime& rt, Object* entity,
                                                              std::uint32_t uid, bool healable_only,
                                                              bool skip_in_recovery) const {
    if (uid == 0 || defs_by_id_.empty()) return std::nullopt;
    const auto it = entities_.find(uid);
    if (it == entities_.end() || it->second.custom_bars.empty()) return std::nullopt;

    std::optional<double> live_max_opt;
    const auto get_live_max = [&]() -> double {
        if (!live_max_opt.has_value()) {
            live_max_opt = ReadEntityMaxEp(rt, entity);
        }
        return *live_max_opt;
    };
    std::optional<double> min_ratio;
    for (const auto& [cid, slot] : it->second.custom_bars) {
        if (!slot.initialized) continue;
        const auto* def = FindElementDef(cid);
        if (!def) continue;
        if (healable_only && !def->healable) continue;
        if (skip_in_recovery && slot.in_recovery) continue;

        double cap = slot.max_ep;
        double rem = slot.remaining;
        if (def->max_ep_override <= 0.0 && cap > 0.0) {
            const double live_max = get_live_max();
            if (live_max > 0.0 && std::abs(live_max - cap) > 1e-6) {
                rem = std::clamp((rem / cap) * live_max, 0.0, live_max);
                cap = live_max;
            }
        }
        const double ratio = (cap > 0.0) ? std::clamp(rem / cap, 0.0, 1.0) : 1.0;
        if (!min_ratio.has_value() || ratio < *min_ratio) {
            min_ratio = ratio;
        }
    }
    return min_ratio;
}

bool CustomEpSystem::AreCustomBarsFull(Runtime& rt, Object* entity,
                                       std::uint32_t uid) const {
    if (uid == 0 || defs_by_id_.empty()) return true;
    const auto it = entities_.find(uid);
    if (it == entities_.end() || it->second.custom_bars.empty()) return true;

    std::optional<double> live_max_opt;
    const auto get_live_max = [&]() -> double {
        if (!live_max_opt.has_value()) {
            live_max_opt = ReadEntityMaxEp(rt, entity);
        }
        return *live_max_opt;
    };
    for (const auto& [cid, slot] : it->second.custom_bars) {
        if (!slot.initialized) continue;
        if (slot.in_recovery) return false;
        const auto* def = FindElementDef(cid);
        double cap = slot.max_ep;
        double rem = slot.remaining;
        if (def && def->max_ep_override <= 0.0 && cap > 0.0) {
            const double live_max = get_live_max();
            if (live_max > 0.0 && std::abs(live_max - cap) > 1e-6) {
                rem = std::clamp((rem / cap) * live_max, 0.0, live_max);
                cap = live_max;
            }
        }
        if (rem < cap - 1e-5) return false;
    }
    return true;
}

void CustomEpSystem::WriteAllVanillaEpSlotsDirectly(Runtime& rt, Object* entity,
                                                    double value) {
    if (!entity) return;
    Object* arr = ReadFieldObj(rt, entity, "m_epArray");
    if (!arr) return;
    const std::size_t len = rt.ArrayLength(arr);
    if (len <= 1) return;
    auto* fp_cls = rt.TryFindClass("Torappu", "FP", "Torappu.Common");
    if (!fp_cls) return;
    const double max_ep = ReadEntityMaxEp(rt, entity);
    const FP fp_val = FP::FromDouble(std::clamp(value, 0.0, max_ep));
    Object* boxed = rt.New(fp_cls, false);
    *static_cast<FP*>(rt.Unbox(boxed)) = fp_val;
    for (std::size_t i = 1; i <= 5 && i < len; ++i) {
        rt.ArraySetValue(arr, i, boxed);
    }
}

void CustomEpSystem::SyncOtherBarsDuringCustomBreak(Runtime& rt, Object* entity, std::uint32_t uid,
                                                    std::int32_t breaking_elem_id,
                                                    double progress_0_to_1) {
    if (!entity || uid == 0 || IsIndependentBars(uid)) return;
    const double progress = std::clamp(progress_0_to_1, 0.0, 1.0);
    for (const auto& [cid, def] : defs_by_id_) {
        if (cid == breaking_elem_id) continue;
        auto& other = EnsureCustomSlot(rt, entity, uid, def);
        if (!other.in_recovery) {
            other.remaining = std::clamp(other.max_ep * progress, 0.0, other.max_ep);
            other.recover_accum = 0.0;
        }
    }
    const double max_ep = ReadEntityMaxEp(rt, entity);
    WriteAllVanillaEpSlotsDirectly(rt, entity, max_ep * progress);
}

void CustomEpSystem::SyncCustomBarsWithVanillaRecovery(Runtime& rt, Object* ep_controller,
                                                       Object* owner, std::uint32_t uid) {
    if (!ep_controller || !owner || uid == 0 || defs_by_id_.empty() || IsIndependentBars(uid)) return;
    const bool vanilla_in_rec = IsVanillaBreakingRaw(rt, owner);
    if (vanilla_in_rec) {
        auto* ep_cls = rt.GetObjectClass(ep_controller);
        const double tot = rt.HasField(ep_cls, "m_epRecoverTotal")
                               ? rt.GetField<FP>(ep_controller, "m_epRecoverTotal").AsDouble()
                               : 0.0;
        const double ela = rt.HasField(ep_cls, "m_epRecoverElapsed")
                               ? rt.GetField<FP>(ep_controller, "m_epRecoverElapsed").AsDouble()
                               : 0.0;
        const double progress = (tot > 0.0) ? std::clamp(ela / tot, 0.0, 1.0) : 1.0;
        auto& st = entities_[uid];
        if (st.entity_id.empty()) st.entity_id = ReadEntityId(rt, owner);
        st.vanilla_synced_custom_bars = true;
        for (const auto& [cid, def] : defs_by_id_) {
            (void)cid;
            auto& slot = EnsureCustomSlot(rt, owner, uid, def);
            if (!slot.in_recovery) {
                slot.remaining = std::clamp(slot.max_ep * progress, 0.0, slot.max_ep);
                slot.recover_accum = 0.0;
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
                slot.remaining = slot.max_ep;
                slot.recover_accum = 0.0;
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
        // 1. Official neutral / EP-eligibility check (`BattleUtil.CheckElementModifierValid`).
        std::array<void*, 1> valid_args{target};
        const bool valid = UnboxOr<bool>(
            rt, rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::CheckElementModifierValid), valid_args),
            false);
        if (!valid) return 0.0;

        // 2. Official EP_RESISTANCE + 5% MIN_ATK_FACTOR floor via `BattleFormula.CalculateElementDamage`.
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

        // 3. Construct REAL vanilla `Modifier (TargetType.EP, DeltaType.MINUS)` and route through
        //    `Entity.ApplyModifier` -> `Entity.OnTakeEPDamage` (shields, scales, unhurtable, isEPFreeAll)
        //    -> `Entity.DoApplyModifier` (native 1..5 or CustomEpSystem 100+).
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
    const double total_dur = static_cast<double>(std::max(0.0f, duration));

    {
        auto& slot = EnsureCustomSlot(rt, entity, uid, def);
        slot.remaining = 0.0;
        slot.in_recovery = true;
        slot.total = total_dur;
        slot.elapsed = 0.0;
        slot.recover_accum = 0.0;
        slot.break_seq = ++break_seq_counter_;
        ++slot.break_count;
        ++total_custom_breaks_;
        slot.pending_break_anim = true;
        slot.pending_hit_anim = false;
        slot.buff_uids.clear();
    }

    // Default (non-independent) mode: mirror vanilla SetAllEpInternal(0) symmetry by clearing
    // all other custom 100+ bars and vanilla m_epArray[1..5] safely without triggering a fake break.
    if (!IsIndependentBars(uid)) {
        SyncOtherBarsDuringCustomBreak(rt, entity, uid, def.element_id, (total_dur > 0.0) ? 0.0 : 1.0);
        if (Object* ep_ctrl = ReadFieldObj(rt, entity, "m_epController")) {
            if (rt.HasField(rt.GetObjectClass(ep_ctrl), "recoveryType")) {
                std::int32_t none_type = 0;
                rt.SetField(ep_ctrl, "recoveryType", &none_type, sizeof(none_type));
            }
        }
    }

    Object* buff_container = nullptr;
    try {
        buff_container = rt.Call(entity, "get_buffContainer");
        if (buff_container) {
            rt.Call(buff_container, "OnBeforeEPBreakStart");
        }
    } catch (const std::exception& e) {
        RecordError("TriggerCustomBreak.BeforeStart", e.what());
    }

    // Spawn all configured break buffs with `ep_break_duration` blackboard (matching `_CreateBrokenBuff`).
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
                    const std::uint32_t buid = ReadUid(rt, b);
                    if (buid != 0) spawned_uids.push_back(buid);
                }
            } catch (const std::exception& e) {
                RecordError("TriggerCustomBreak.AddBuff", bkey + ": " + e.what());
            }
        }
    }
    if (auto it = entities_.find(uid); it != entities_.end()) {
        if (auto cit = it->second.custom_bars.find(def.element_id); cit != it->second.custom_bars.end()) {
            cit->second.buff_uids = std::move(spawned_uids);
        }
    }

    // Optional instant burst damage on break, routed through BattleFormula.CalculateDamage
    // so EP_DAMAGE_RESISTANCE / DEF / MR / OnCalculateDamage hooks are 100% respected.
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

    if (total_dur <= 0.0) {
        if (auto it = entities_.find(uid); it != entities_.end()) {
            if (auto cit = it->second.custom_bars.find(def.element_id); cit != it->second.custom_bars.end()) {
                cit->second.remaining = cit->second.max_ep;
                cit->second.in_recovery = false;
                cit->second.total = 0.0;
                cit->second.elapsed = 0.0;
                cit->second.buff_uids.clear();
            }
            if (!IsIndependentBars(uid)) {
                SyncOtherBarsDuringCustomBreak(rt, entity, uid, def.element_id, 1.0);
            }
        }
    }

    try {
        if (buff_container) {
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
}

void CustomEpSystem::SyncPrimaryVanillaController(Runtime& rt, Object* ep_controller,
                                                  const EntityEpState& state) const {
    if (!ep_controller) return;
    std::int32_t primary_elem = 0;
    std::uint64_t best_seq = 0;
    for (std::int32_t e = 1; e <= 5; ++e) {
        const auto& slot = state.vanilla_breaks[static_cast<std::size_t>(e)];
        if (slot.in_recovery && slot.break_seq >= best_seq) {
            best_seq = slot.break_seq;
            primary_elem = e;
        }
    }
    auto* ep_cls = rt.GetObjectClass(ep_controller);
    if (primary_elem != 0) {
        const auto& slot = state.vanilla_breaks[static_cast<std::size_t>(primary_elem)];
        if (rt.HasField(ep_cls, "recoveryType")) {
            rt.SetField(ep_controller, "recoveryType", &primary_elem, sizeof(primary_elem));
        }
        FP tot = FP::FromDouble(slot.total);
        FP ela = FP::FromDouble(slot.elapsed);
        if (rt.HasField(ep_cls, "m_epRecoverTotal")) {
            rt.SetField(ep_controller, "m_epRecoverTotal", &tot, sizeof(tot));
        }
        if (rt.HasField(ep_cls, "m_epRecoverElapsed")) {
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
                                            EntityEpState& state, std::int32_t elem_id,
                                            double max_ep) {
    if (!bus_ || elem_id < 1 || elem_id > 5) return;
    auto& slot = state.vanilla_breaks[static_cast<std::size_t>(elem_id)];
    slot.in_recovery = false;
    slot.total = 0.0;
    slot.elapsed = 0.0;
    slot.buff_uids.clear();

    // Restore ONLY this element's bar in m_epArray (never touches other elements!).
    bus_->InvokeOriginalSetEpInternal(owner, FP::FromDouble(max_ep), true, elem_id);

    bool any_other_vanilla = false;
    for (std::int32_t e = 1; e <= 5; ++e) {
        if (state.vanilla_breaks[static_cast<std::size_t>(e)].in_recovery) {
            any_other_vanilla = true;
            break;
        }
    }

    if (any_other_vanilla) {
        // Keep m_isInBreakRecovery=true and smoothly point HUD fields to the remaining active slot.
        SyncPrimaryVanillaController(rt, ep_controller, state);
        NotifyBuffContainerEpBreakFinish(rt, owner);
    } else {
        SyncPrimaryVanillaController(rt, ep_controller, state);
        try {
            bool flag = false;
            std::array<void*, 1> args{&flag};
            rt.Call(ep_controller, rt.FindBoundMethod(native::MethodId::EpControllerSetInBreakRecovery), args);
        } catch (const std::exception& e) {
            RecordError("FinishVanillaBreakSlot.SetRecoveryFalse", e.what());
        }
    }
}

void CustomEpSystem::TickCustomBars(Runtime& rt, Object* entity, std::uint32_t uid, double dt_scaled) {
    auto it = entities_.find(uid);
    if (it == entities_.end() || it->second.custom_bars.empty()) return;

    std::vector<std::int32_t> active_cids;
    for (const auto& [cid, slot] : it->second.custom_bars) {
        if (slot.in_recovery) active_cids.push_back(cid);
    }
    if (active_cids.empty()) return;

    const bool indep = IsIndependentBars(uid);
    for (std::int32_t cid : active_cids) {
        auto it_cur = entities_.find(uid);
        if (it_cur == entities_.end()) return;
        auto cit = it_cur->second.custom_bars.find(cid);
        if (cit == it_cur->second.custom_bars.end() || !cit->second.in_recovery) continue;
        auto& slot = cit->second;

        if (slot.total <= 0.0) {
            slot.remaining = slot.max_ep;
            slot.in_recovery = false;
            slot.elapsed = 0.0;
            slot.buff_uids.clear();
            if (!indep) SyncOtherBarsDuringCustomBreak(rt, entity, uid, cid, 1.0);
            continue;
        }
        slot.elapsed += dt_scaled;
        if (slot.elapsed < slot.total) {
            const double progress = std::clamp(slot.elapsed / slot.total, 0.0, 1.0);
            slot.remaining = slot.max_ep * progress;
            if (!indep) SyncOtherBarsDuringCustomBreak(rt, entity, uid, cid, progress);
        } else {
            slot.remaining = slot.max_ep;
            slot.in_recovery = false;
            slot.total = 0.0;
            slot.elapsed = 0.0;
            slot.buff_uids.clear();
            if (!indep) SyncOtherBarsDuringCustomBreak(rt, entity, uid, cid, 1.0);
            NotifyBuffContainerEpBreakFinish(rt, entity);
            if (bus_) {
                Object* ep_ctrl = ReadFieldObj(rt, entity, "m_epController");
                bus_->NotifyElementBreakEnd(ep_ctrl, cid);
            }
        }
    }
}

void CustomEpSystem::SubtractBuffRemainingTimes(Runtime& rt, Object* owner,
                                                std::vector<std::uint32_t>& buff_uids,
                                                FP delta_fp) {
    if (!owner || buff_uids.empty()) return;
    try {
        Object* bc = rt.Call(owner, "get_buffContainer");
        if (!bc) return;
        std::vector<std::uint32_t> alive_uids;
        alive_uids.reserve(buff_uids.size());
        for (std::uint32_t buid : buff_uids) {
            std::uint32_t u = buid;
            std::array<void*, 1> ga{&u};
            Object* b = rt.Call(bc, rt.FindBoundMethod(native::MethodId::BuffContainerGetBuffByUid), ga);
            if (!b) continue;
            if (!UnboxOr<bool>(rt, rt.Call(b, "get_isValid"), false)) continue;
            FP d = delta_fp;
            std::array<void*, 1> sa{&d};
            rt.Call(b, rt.FindBoundMethod(native::MethodId::BuffSubtractRemainingTime), sa);
            if (UnboxOr<bool>(rt, rt.Call(b, "get_isValid"), false)) {
                alive_uids.push_back(buid);
            }
        }
        buff_uids = std::move(alive_uids);
    } catch (const std::exception& e) {
        RecordError("SubtractBuffRemainingTimes", e.what());
    }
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

    // Default (non-independent) mode symmetric mutual exclusion:
    // If ANY custom 100+ element is in break recovery, cancel ALL incoming EP damage
    // (both vanilla 1..5 AND other custom 100+ elements) BEFORE OnTakeEPDamage shields
    // waste charges, matching vanilla OnTakeEPDamage's isEPFreeAll Cancel(CancelReason.None).
    if (!IsIndependentBars(uid) && IsAnyCustomElementBreaking(uid)) {
        mod.delta_type = static_cast<std::int32_t>(ModifierDeltaType::Cancelled);
        mod.cancel_reason = static_cast<std::int32_t>(CancelReason::None);
        return;
    }

    // Cancel EP damage BEFORE OnTakeEPDamage shields execute if THIS specific element bar is
    // already in break recovery (matches vanilla OnTakeEPDamage per-element semantics!).
    if (mod.element_type >= kCustomElementIdBase) {
        if (IsElementBreaking(uid, mod.element_type)) {
            mod.delta_type = static_cast<std::int32_t>(ModifierDeltaType::Cancelled);
            mod.cancel_reason = static_cast<std::int32_t>(CancelReason::None);
        }
    } else if (mod.element_type >= 1 && mod.element_type <= 5 && IsIndependentBars(uid)) {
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
    if (uid == 0 || IsIndependentBars(uid)) return;

    // Default (non-independent) mode: a vanilla element just broke — symmetrically clear all
    // custom 100+ bars to 0 (or restore to maxEp if duration <= 0) and sync them during recovery!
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

    // Respect genuine Entity.isEPFreeAll (e.g., boss immunity phases or vanilla break when non-independent).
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

    const double dmg = mod->m_value.AsDouble();
    if (dmg <= 0.0) {
        out_applied = true;
        return true;
    }

    const double before = slot.remaining;
    const double raw_after = before - dmg;
    const std::int32_t elem_id = mod->element_type;

    // Gap 4: Exact Entity.SetEpInternal parity — fire BuffContainer.OnBeforeTrySetEpZero()
    // when newValue <= 0, BEFORE clamping/writing/triggering break.
    if (raw_after <= 1e-5) {
        ++on_before_try_set_ep_zero_calls_;
        try {
            if (Object* bc = rt.Call(entity, "get_buffContainer")) {
                rt.Call(bc, "OnBeforeTrySetEpZero");
            }
        } catch (const std::exception& e) {
            RecordError("OnOverrideDoApplyModifier.BeforeTrySetEpZero", e.what());
        }
    }

    // Re-lookup slot after OnBeforeTrySetEpZero in case a listener mutated/finished the entity.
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
    const double after = std::clamp(raw_after, 0.0, slot_post.max_ep);
    slot_post.remaining = after;
    const double delta = after - before;  // negative
    slot_post.total_damage_taken += (-delta);
    if (delta < -1e-5) {
        slot_post.pending_hit_anim = true;
    }
    mod->real_delta = FP::FromDouble(mod->real_delta.AsDouble() + delta);

    if (after <= 1e-5 && !slot_post.in_recovery && IsEntityAlive(rt, entity)) {
        TriggerCustomBreak(rt, entity, mod->m_source.obj, uid, *def);
    }

    out_applied = true;
    return true;
}

void CustomEpSystem::OnAfterDoApplyModifier(Object* entity, Modifier* mod, bool force,
                                            bool& in_out_applied) {
    if (!bus_ || !bus_->Runtime() || !entity || !mod) return;
    if (mod->target_type != static_cast<std::int32_t>(ModifierTargetType::Ep)) return;
    if (mod->delta_type != static_cast<std::int32_t>(ModifierDeltaType::Add)) return;
    if (defs_by_id_.empty()) return;

    auto& rt = *bus_->Runtime();
    if (!force && IsEntityEpFreeAll(rt, entity)) return;
    if (!force && !IsEntityAlive(rt, entity)) return;

    const std::uint32_t uid = ReadUid(rt, entity);
    if (uid == 0) return;
    auto it = entities_.find(uid);
    if (it == entities_.end() || it->second.custom_bars.empty()) return;

    const double heal_val = mod->m_value.AsDouble();
    if (heal_val <= 0.0) return;

    double added_total = 0.0;
    for (auto& [cid, slot] : it->second.custom_bars) {
        const auto* def = FindElementDef(cid);
        if (!def || !def->healable || !slot.initialized) continue;
        if (!force && slot.in_recovery) continue;
        const double before = slot.remaining;
        const double after = std::clamp(before + heal_val, 0.0, slot.max_ep);
        const double delta = after - before;
        if (delta > 0.0) {
            slot.remaining = after;
            slot.total_healed += delta;
            added_total += delta;
        }
    }
    if (added_total > 0.0) {
        mod->real_delta = FP::FromDouble(mod->real_delta.AsDouble() + added_total);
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

    if (!IsIndependentBars(uid)) {
        // Default mode symmetric mutual exclusion: block non-forced vanilla SetEpInternal
        // (including _UpdateEpRecovery natural recovery) while any custom 100+ element is breaking.
        if (IsAnyCustomElementBreaking(uid)) {
            out_result = false;
            return true;
        }
        return false;
    }

    // In independent mode, block non-forced EP changes ONLY on elements that are themselves breaking.
    if (IsElementBreaking(uid, cur_type)) {
        out_result = false;
        return true;
    }
    (void)value;
    return false;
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
    if (!IsIndependentBars(uid)) {
        // Default mode symmetric mutual exclusion: ignore vanilla break while a custom break is active.
        if (IsAnyCustomElementBreaking(uid)) {
            out_was_in_break = true;
            return true;
        }
        return false;
    }

    auto& state = entities_[uid];
    if (state.entity_id.empty()) state.entity_id = ReadEntityId(rt, owner);
    SeedExistingVanillaBreakIfNeeded(rt, ep_controller, state);

    auto& slot = state.vanilla_breaks[static_cast<std::size_t>(element_type)];
    if (slot.in_recovery) {
        out_was_in_break = true;
        return true;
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

    // Count how many vanilla elements were already breaking before this one (telemetry).
    bool had_active_vanilla = false;
    for (std::int32_t e = 1; e <= 5; ++e) {
        if (state.vanilla_breaks[static_cast<std::size_t>(e)].in_recovery) {
            had_active_vanilla = true;
            break;
        }
    }
    if (had_active_vanilla) {
        ++total_concurrent_vanilla_breaks_;
    }

    // 3. Set recoveryType + invoke BuffContainer.OnBeforeEPBreakStart() + _CreateBrokenBuff().
    rt.SetField(ep_controller, "recoveryType", &el, sizeof(el));
    Object* buff_container = nullptr;
    try {
        buff_container = rt.Call(owner, "get_buffContainer");
        if (buff_container) {
            rt.Call(buff_container, "OnBeforeEPBreakStart");
        }
    } catch (const std::exception& e) {
        RecordError("OnOverrideElementBreak.BeforeStart", e.what());
    }

    try {
        float dur_arg = duration;
        std::array<void*, 2> cb_args{break_data, &dur_arg};
        rt.Call(ep_controller, rt.FindBoundMethod(native::MethodId::EpControllerCreateBrokenBuff), cb_args);
    } catch (const std::exception& e) {
        RecordError("OnOverrideElementBreak.CreateBrokenBuff", e.what());
    }

    // 4. Record independent break slot WITHOUT calling SetAllEpInternal(0)!
    slot.in_recovery = true;
    slot.total = static_cast<double>(std::max(0.0f, duration));
    slot.elapsed = 0.0;
    slot.break_seq = ++break_seq_counter_;
    ++slot.break_count;
    CopyBuffUidsFromControllerList(rt, ep_controller, slot.buff_uids);

    // Sync HUD controller fields & toggle m_isInBreakRecovery (without wiping other bars!).
    SyncPrimaryVanillaController(rt, ep_controller, state);
    const bool already_flag = rt.GetField<bool>(ep_controller, "m_isInBreakRecovery");
    if (!already_flag) {
        try {
            bool t = true;
            std::array<void*, 1> args{&t};
            rt.Call(ep_controller, rt.FindBoundMethod(native::MethodId::EpControllerSetInBreakRecovery), args);
        } catch (const std::exception& e) {
            RecordError("OnOverrideElementBreak.SetRecoveryTrue", e.what());
        }
    } else if (buff_container) {
        // Already in recovery from another concurrent element: still emit OnEPBreakStart for this break.
        if (const auto* m = rt.TryFindMethod(buff_container, "OnEPBreakStart", 0)) {
            rt.Call(buff_container, m);
        }
    }

    // Immediate finish if duration <= 0 (matches _StartEPRecovery edge case).
    if (slot.total <= 0.0) {
        FinishVanillaBreakSlot(rt, ep_controller, owner, state, element_type, ReadEntityMaxEp(rt, owner));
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
    if (!independent_bars_global_ && independent_entities_.empty()) return false;
    if (!bus_ || !bus_->Runtime() || !ep_controller) return false;
    auto& rt = *bus_->Runtime();
    Object* owner = ReadFieldObj(rt, ep_controller, "m_owner");
    if (!owner) return false;
    const std::uint32_t uid = ReadUid(rt, owner);
    if (uid == 0 || !IsIndependentBars(uid)) {
        // Non-independent mode: let original OnTick handle vanilla 1..5, and tick custom 100+ in AfterTick.
        return false;
    }

    auto it = entities_.find(uid);
    if (it == entities_.end()) {
        // Check if vanilla recovery started before independent mode was toggled on.
        const bool in_rec = rt.HasField(rt.GetObjectClass(ep_controller), "m_isInBreakRecovery") &&
                            rt.GetField<bool>(ep_controller, "m_isInBreakRecovery");
        if (!in_rec) return true;
        auto& st = entities_[uid];
        if (st.entity_id.empty()) st.entity_id = ReadEntityId(rt, owner);
        SeedExistingVanillaBreakIfNeeded(rt, ep_controller, st);
        it = entities_.find(uid);
    }

    auto& state = it->second;
    const double dt_sec = delta_time.AsDouble();
    const double speed = ReadEntityBreakRecoverSpeed(rt, owner);
    const double step = dt_sec * speed;
    const double max_ep = ReadEntityMaxEp(rt, owner);

    bool any_vanilla = false;
    for (std::int32_t e = 1; e <= 5; ++e) {
        auto& slot = state.vanilla_breaks[static_cast<std::size_t>(e)];
        if (!slot.in_recovery) continue;
        any_vanilla = true;
        if (slot.total <= 0.0) {
            FinishVanillaBreakSlot(rt, ep_controller, owner, state, e, max_ep);
            continue;
        }
        slot.elapsed += step;
        if (slot.elapsed < slot.total) {
            const double val = max_ep * (slot.elapsed / slot.total);
            bus_->InvokeOriginalSetEpInternal(owner, FP::FromDouble(val), true, e);
        } else {
            FinishVanillaBreakSlot(rt, ep_controller, owner, state, e, max_ep);
        }
    }

    if (any_vanilla) {
        SyncPrimaryVanillaController(rt, ep_controller, state);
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

    // Default mode: keep custom 100+ bars synchronized with vanilla recovery progress & finish!
    if ((vanilla_in_rec || had_synced) && !IsIndependentBars(uid)) {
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

    const double step = delta_time.AsDouble() * ReadEntityBreakRecoverSpeed(rt, owner);
    TickCustomBars(rt, owner, uid, step);
}

bool CustomEpSystem::OnOverrideEpReduceCooldown(Object* ep_controller, FP delta_seconds) {
    if (!bus_ || !bus_->Runtime() || !ep_controller) return false;
    const double delta_sec = delta_seconds.AsDouble();
    if (delta_sec <= 0.0) return false;

    auto& rt = *bus_->Runtime();
    Object* owner = ReadFieldObj(rt, ep_controller, "m_owner");
    if (!owner) return false;
    const std::uint32_t uid = ReadUid(rt, owner);
    if (uid == 0) return false;

    const bool indep = IsIndependentBars(uid);

    // Always reduce active custom 100+ break cooldowns first.
    if (auto it = entities_.find(uid); it != entities_.end()) {
        std::vector<std::int32_t> active_cids;
        for (const auto& [cid, slot] : it->second.custom_bars) {
            if (slot.in_recovery) active_cids.push_back(cid);
        }
        for (std::int32_t cid : active_cids) {
            auto it_cur = entities_.find(uid);
            if (it_cur == entities_.end()) break;
            auto cit = it_cur->second.custom_bars.find(cid);
            if (cit == it_cur->second.custom_bars.end() || !cit->second.in_recovery) continue;
            auto& slot = cit->second;
            SubtractBuffRemainingTimes(rt, owner, slot.buff_uids, delta_seconds);
            slot.total = std::max(0.0, slot.total - delta_sec);
            if (slot.total <= 0.0 || slot.elapsed >= slot.total) {
                slot.remaining = slot.max_ep;
                slot.in_recovery = false;
                slot.total = 0.0;
                slot.elapsed = 0.0;
                slot.buff_uids.clear();
                if (!indep) SyncOtherBarsDuringCustomBreak(rt, owner, uid, cid, 1.0);
                NotifyBuffContainerEpBreakFinish(rt, owner);
                if (bus_) {
                    bus_->NotifyElementBreakEnd(ep_controller, cid);
                }
            } else {
                const double progress = std::clamp(slot.elapsed / slot.total, 0.0, 1.0);
                slot.remaining = slot.max_ep * progress;
                if (!indep) SyncOtherBarsDuringCustomBreak(rt, owner, uid, cid, progress);
            }
        }
    }

    if (!indep) {
        // Non-independent mode: let vanilla handle 1..5 as usual (OnAfterEpReduceCooldown syncs custom bars).
        return false;
    }

    auto it = entities_.find(uid);
    if (it == entities_.end()) return true;

    auto& state = it->second;
    const double max_ep = ReadEntityMaxEp(rt, owner);
    bool any_vanilla = false;
    for (std::int32_t e = 1; e <= 5; ++e) {
        auto& slot = state.vanilla_breaks[static_cast<std::size_t>(e)];
        if (!slot.in_recovery) continue;
        any_vanilla = true;
        SubtractBuffRemainingTimes(rt, owner, slot.buff_uids, delta_seconds);
        slot.total = std::max(0.0, slot.total - delta_sec);
        if (slot.total <= 0.0 || slot.elapsed >= slot.total) {
            FinishVanillaBreakSlot(rt, ep_controller, owner, state, e, max_ep);
        } else {
            const double val = max_ep * (slot.elapsed / slot.total);
            bus_->InvokeOriginalSetEpInternal(owner, FP::FromDouble(val), true, e);
        }
    }
    if (any_vanilla) {
        SyncPrimaryVanillaController(rt, ep_controller, state);
    }
    return true;
}

void CustomEpSystem::OnAfterEpReduceCooldown(Object* ep_controller, FP /*delta_seconds*/) {
    if (!bus_ || !bus_->Runtime() || !ep_controller || defs_by_id_.empty()) return;
    auto& rt = *bus_->Runtime();
    Object* owner = ReadFieldObj(rt, ep_controller, "m_owner");
    if (!owner) return;
    const std::uint32_t uid = ReadUid(rt, owner);
    if (uid == 0 || IsIndependentBars(uid)) return;
    SyncCustomBarsWithVanillaRecovery(rt, ep_controller, owner, uid);
}

void CustomEpSystem::OnOverrideEpAbnormalFlagMask(Object* ep_controller,
                                                  std::optional<std::int64_t>& out_mask) {
    if (!independent_bars_global_ && independent_entities_.empty()) return;
    if (!bus_ || !bus_->Runtime() || !ep_controller) return;
    auto& rt = *bus_->Runtime();
    Object* owner = ReadFieldObj(rt, ep_controller, "m_owner");
    if (!owner) return;
    const std::uint32_t uid = ReadUid(rt, owner);
    if (uid != 0 && IsIndependentBars(uid)) {
        // Do NOT assert global AbnormalFlag.EP_FREE_ALL (1 << 21) from EPController when
        // independent bars are enabled! External boss/buff EP_FREE_ALL modifiers still work!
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
        if (slot.in_recovery || slot.remaining >= slot.max_ep) {
            slot.recover_accum = 0.0;
            continue;
        }
        any_needs_recovery = true;
    }
    if (!any_needs_recovery) return;

    // Default mode: natural EP recovery never interferes with active break recovery.
    if (!IsIndependentBars(uid) &&
        (IsVanillaBreakingRaw(rt, entity) || IsAnyCustomElementBreaking(uid))) {
        return;
    }

    const double rec_per_sec = ReadEntityEpRecoveryPerSec(rt, entity);
    if (rec_per_sec <= 0.0) return;
    const double dt_sec = delta_time.AsDouble();
    if (dt_sec <= 0.0) return;

    for (auto& [cid, slot] : it->second.custom_bars) {
        const auto* def = FindElementDef(cid);
        if (!def || !def->natural_recovery || !slot.initialized) continue;
        if (slot.in_recovery || slot.remaining >= slot.max_ep) {
            slot.recover_accum = 0.0;
            continue;
        }
        slot.recover_accum += dt_sec * rec_per_sec;
        if (slot.recover_accum >= 1.0) {
            const double whole = std::floor(slot.recover_accum);
            slot.recover_accum -= whole;
            slot.remaining = std::min(slot.max_ep, slot.remaining + whole);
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

    const double new_max = ReadEntityMaxEp(rt, entity);
    if (new_max <= 0.0) return;

    for (auto& [cid, slot] : it->second.custom_bars) {
        const auto* def = FindElementDef(cid);
        if (!def || def->max_ep_override > 0.0 || !slot.initialized || slot.max_ep <= 0.0) continue;
        if (std::abs(new_max - slot.max_ep) <= 1e-6) continue;
        slot.remaining = std::clamp((slot.remaining / slot.max_ep) * new_max, 0.0, new_max);
        slot.max_ep = new_max;
    }
}

bool CustomEpSystem::OnOverrideIsTargetInEpBreakNode(Object* node, Object* /*bb*/,
                                                     std::int32_t /*source_type*/,
                                                     ContextSnapshot* snapshot,
                                                     bool& out_result) {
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
        const bool is_indep = IsIndependentBars(uid);
        const bool has_custom = entities_.contains(uid) && !entities_.at(uid).custom_bars.empty();
        if (!is_indep && !has_custom) return false;

        ++action_node_queries_;
        const bool check_type = rt.GetField<bool>(node, "_checkRecoveryType");
        if (!check_type) {
            const bool vanilla_flag = IsVanillaBreakingRaw(rt, target);
            out_result = vanilla_flag || IsAnyElementBreaking(uid);
            return true;
        }
        const std::int32_t elem_type = rt.GetField<std::int32_t>(node, "_elementType");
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
                                                     ContextSnapshot* snapshot,
                                                     bool& out_result) {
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
        const bool is_indep = IsIndependentBars(uid);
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
                const std::int32_t rec = UnboxOr<std::int32_t>(rt, rt.Call(target, "get_epRecoveryType"), 0);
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

void CustomEpSystem::OnOverrideEntityMinEpRatio(Object* entity, FP base_ratio,
                                                std::optional<FP>& out_ratio) {
    if (!bus_ || !bus_->Runtime() || !entity || defs_by_id_.empty()) return;
    auto& rt = *bus_->Runtime();
    const std::uint32_t uid = ReadUid(rt, entity);
    if (uid == 0) return;
    const auto custom_min = ComputeMinCustomEpRatio(
        rt, entity, uid, /*healable_only=*/false, /*skip_in_recovery=*/false);
    if (custom_min.has_value() && *custom_min < base_ratio.AsDouble()) {
        out_ratio = FP::FromDouble(std::clamp(*custom_min, 0.0, 1.0));
    }
}

void CustomEpSystem::OnOverrideEntityEpIsFull(Object* entity, bool base_value,
                                              std::optional<bool>& out_value) {
    if (!base_value || !bus_ || !bus_->Runtime() || !entity || defs_by_id_.empty()) return;
    auto& rt = *bus_->Runtime();
    const std::uint32_t uid = ReadUid(rt, entity);
    if (uid != 0 && (!AreCustomBarsFull(rt, entity, uid) || IsAnyCustomElementBreaking(uid))) {
        out_value = false;
    }
}

void CustomEpSystem::OnOverrideEntityIsEpFreeAll(Object* entity, bool base_value,
                                                 std::optional<bool>& out_value) {
    if (base_value || !bus_ || !bus_->Runtime() || !entity || defs_by_id_.empty()) return;
    auto& rt = *bus_->Runtime();
    const std::uint32_t uid = ReadUid(rt, entity);
    if (uid != 0 && !IsIndependentBars(uid) && IsAnyCustomElementBreaking(uid)) {
        out_value = true;
    }
}

void CustomEpSystem::OnOverrideEntityIsInEpBreak(Object* entity, bool base_value,
                                                 std::optional<bool>& out_value) {
    if (base_value || !bus_ || !bus_->Runtime() || !entity) return;
    auto& rt = *bus_->Runtime();
    const std::uint32_t uid = ReadUid(rt, entity);
    if (uid != 0 && IsAnyElementBreaking(uid)) {
        out_value = true;
    }
}

bool CustomEpSystem::OnOverrideCheckTargetEpIsFullNode(Object* node, Object* /*bb*/,
                                                       std::int32_t /*source_type*/,
                                                       ContextSnapshot* snapshot,
                                                       bool& out_result) {
    if (!bus_ || !bus_->Runtime() || !node || !snapshot || defs_by_id_.empty()) return false;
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

        const std::int32_t elem_type = rt.GetField<std::int32_t>(node, "_elementType");
        if (elem_type == 0) {  // ElementType.NONE -> check ALL elements (vanilla 1..5 AND custom 100+)
            if (!AreCustomBarsFull(rt, target, uid)) {
                ++action_node_queries_;
                out_result = false;
                return true;
            }
            return false;  // Let vanilla check m_epArray[1..5]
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
            const double live_max = ReadEntityMaxEp(rt, target);
            double cap = slot.max_ep;
            double rem = slot.remaining;
            if (def && def->max_ep_override <= 0.0 && live_max > 0.0 && cap > 0.0 &&
                std::abs(live_max - cap) > 1e-6) {
                rem = std::clamp((rem / cap) * live_max, 0.0, live_max);
                cap = live_max;
            }
            out_result = (rem >= cap - 1e-5);
            return true;
        }
        return false;
    } catch (const std::exception& e) {
        RecordError("Nodes.CheckTargetEpIsFull", e.what());
        return false;
    }
}

bool CustomEpSystem::OnOverrideFilterByTargetEpRatioNode(Object* node, Object* /*bb*/,
                                                         std::int32_t /*source_type*/,
                                                         ContextSnapshot* snapshot,
                                                         bool& out_result) {
    if (!bus_ || !bus_->Runtime() || !node || !snapshot || defs_by_id_.empty()) return false;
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
        const auto it = entities_.find(uid);
        if (it == entities_.end() || it->second.custom_bars.empty()) return false;

        const double max_ep = ReadEntityMaxEp(rt, target);
        if (max_ep <= 0.0) {
            out_result = false;
            return true;
        }

        ++action_node_queries_;
        double ratio = 1.0;
        if (!IsVanillaBreakingRaw(rt, target) && !IsAnyElementBreaking(uid)) {
            ratio = UnboxOr<FP>(rt, rt.Call(target, "get_minEpRatio"), FP::One()).AsDouble();
        }
        const std::int32_t cond_type = rt.GetField<std::int32_t>(node, "_condType");
        const double threshold = static_cast<double>(rt.GetField<float>(node, "_epRatio"));
        constexpr double kEps = 1e-5;
        switch (cond_type) {
            case 0:  // CompareType.LT
                out_result = (ratio < threshold - kEps);
                break;
            case 1:  // CompareType.LE
                out_result = (ratio < threshold + kEps);
                break;
            case 2:  // CompareType.GT
                out_result = (ratio > threshold + kEps);
                break;
            case 3:  // CompareType.GE
                out_result = (ratio > threshold - kEps);
                break;
            case 4:  // CompareType.EQUALS
                out_result = (std::abs(ratio - threshold) < kEps);
                break;
            default:
                out_result = false;
                break;
        }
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

    const bool indep = IsIndependentBars(uid);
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

    // Independent mode: take minimum across all non-breaking vanilla 1..5 AND healable custom 100+ bars.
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
    // FilterType 37: priorWeight = hpRatio, weight = ep.
    PatchEpHealFilter(candidate, out_weight, *out_prior_weight, in_out_result);
}

void CustomEpSystem::OnAfterFilterHpRatioAscEpMinAsc(Object* candidate, Object* /*source*/,
                                                     FP* out_weight, FP* out_prior_weight,
                                                     bool& in_out_result) {
    if (!out_weight || !out_prior_weight) return;
    // FilterType 38: priorWeight = ep, weight = hpRatio.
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
        const bool indep = IsIndependentBars(uid);
        const bool has_custom = entities_.contains(uid) && !entities_.at(uid).custom_bars.empty();
        if (!indep && !has_custom && elem_type < kCustomElementIdBase) {
            return false;
        }

        // Preserve base TargetValidator.Validate(target) checks cleanly via non-virtual base proxy!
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
                const std::int32_t rec = UnboxOr<std::int32_t>(rt, rt.Call(target, "get_epRecoveryType"), 0);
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
    bool vanilla_in_break = IsVanillaBreakingRaw(rt, entity);
    std::int32_t vanilla_rec_type = 0;
    if (const auto* get_rec = rt.TryFindMethod(entity, "get_epRecoveryType", 0)) {
        vanilla_rec_type = UnboxOr<std::int32_t>(rt, rt.Call(entity, get_rec), 0);
    }

    const auto it = entities_.find(uid);
    const bool indep = IsIndependentBars(uid);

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
            tot = slot.total;
            ela = slot.elapsed;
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
                rem = slot.remaining;
                cap = slot.max_ep;
                if (def.max_ep_override <= 0.0 && max_ep > 0.0 && cap > 0.0 &&
                    std::abs(max_ep - cap) > 1e-6) {
                    rem = std::clamp((rem / cap) * max_ep, 0.0, max_ep);
                    cap = max_ep;
                }
                in_rec = slot.in_recovery;
                tot = slot.total;
                ela = slot.elapsed;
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
        const bool brk = indep ? IsElementBreaking(uid, e)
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
                    {"total", SafeNum(slot.total)},
                    {"elapsed", SafeNum(slot.elapsed)},
                    {"break_count", slot.break_count},
                };
            }
        }
        Json cbars = Json::object();
        for (const auto& [cid, slot] : st.custom_bars) {
            cbars[ElementName(cid)] = Json{
                {"element_id", cid},
                {"remaining", SafeNum(slot.remaining)},
                {"max_ep", SafeNum(slot.max_ep)},
                {"in_recovery", slot.in_recovery},
                {"total", SafeNum(slot.total)},
                {"elapsed", SafeNum(slot.elapsed)},
                {"break_count", slot.break_count},
                {"total_damage_taken", SafeNum(slot.total_damage_taken)},
                {"total_healed", SafeNum(slot.total_healed)},
            };
        }
        ents[std::to_string(uid)] = Json{
            {"id", st.entity_id},
            {"independent_bars", IsIndependentBars(uid)},
            {"vanilla_breaks", std::move(vbreaks)},
            {"custom_bars", std::move(cbars)},
        };
    }

    return Json{
        {"active", bus_ ? bus_->EpSystemActive() : false},
        {"independent_bars_global", independent_bars_global_},
        {"registered_elements", std::move(defs)},
        {"total_custom_breaks", total_custom_breaks_},
        {"total_concurrent_vanilla_breaks", total_concurrent_vanilla_breaks_},
        {"action_node_queries", action_node_queries_},
        {"on_before_try_set_ep_zero_calls", on_before_try_set_ep_zero_calls_},
        {"filter_ep_heal_overrides", filter_ep_heal_overrides_},
        {"validator_queries", validator_queries_},
        {"entities", std::move(ents)},
        {"errors", errors_},
    };
}

std::int32_t CustomEpSystem::PickDisplayCustomElement(Runtime& rt, Object* owner,
                                                      std::uint32_t uid) const {
    if (!owner || uid == 0 || defs_by_id_.empty()) return 0;
    const auto it = entities_.find(uid);
    if (it == entities_.end() || it->second.custom_bars.empty()) return 0;

    // 1. Any currently breaking custom element takes display priority (most recent break wins).
    std::int32_t best_break_id = 0;
    std::uint64_t best_break_seq = 0;
    for (const auto& [cid, slot] : it->second.custom_bars) {
        if (!slot.initialized || !slot.in_recovery) continue;
        if (best_break_id == 0 || slot.break_seq >= best_break_seq) {
            best_break_id = cid;
            best_break_seq = slot.break_seq;
        }
    }
    if (best_break_id != 0) return best_break_id;

    // 2. If a vanilla element is breaking, let vanilla UI render it.
    if (IsVanillaBreakingRaw(rt, owner)) return 0;

    // 3. Otherwise pick the lowest-ratio active custom bar if strictly lower than vanilla's lowest ratio.
    const double live_max = ReadEntityMaxEp(rt, owner);
    double best_custom_ratio = 1.0;
    std::int32_t best_custom_id = 0;
    for (const auto& [cid, slot] : it->second.custom_bars) {
        if (!slot.initialized) continue;
        const auto* def = FindElementDef(cid);
        if (!def) continue;
        double cap = slot.max_ep;
        double rem = slot.remaining;
        if (def->max_ep_override <= 0.0 && live_max > 0.0 && cap > 0.0 &&
            std::abs(live_max - cap) > 1e-6) {
            rem = std::clamp((rem / cap) * live_max, 0.0, live_max);
            cap = live_max;
        }
        if (cap <= 0.0 || rem >= cap - 1e-4) continue;
        const double ratio = std::clamp(rem / cap, 0.0, 1.0);
        if (best_custom_id == 0 || ratio < best_custom_ratio) {
            best_custom_ratio = ratio;
            best_custom_id = cid;
        }
    }
    if (best_custom_id == 0) return 0;

    double vanilla_min_ratio = 1.0;
    if (live_max > 0.0) {
        for (std::int32_t e = 1; e <= 5; ++e) {
            const double v = ReadVanillaEpSlot(rt, owner, e);
            const double r = std::clamp(v / live_max, 0.0, 1.0);
            if (r < vanilla_min_ratio) vanilla_min_ratio = r;
        }
    }
    return (best_custom_ratio < vanilla_min_ratio - 1e-5 || vanilla_min_ratio >= 1.0 - 1e-4)
               ? best_custom_id
               : 0;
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
        native::Color c_brk{def.ui_break_color[0], def.ui_break_color[1], def.ui_break_color[2], def.ui_break_color[3]};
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

void CustomEpSystem::OnOverrideHudEpSliderNeedToShow(Object* slider, bool base_value,
                                                     std::optional<bool>& out_value) {
    if (base_value || !bus_ || !bus_->Runtime() || !slider || defs_by_id_.empty()) return;
    auto& rt = *bus_->Runtime();
    Object* owner = ReadFieldObj(rt, slider, "m_owner");
    if (!owner) return;
    const std::uint32_t uid = ReadUid(rt, owner);
    if (uid == 0) return;
    if (!AreCustomBarsFull(rt, owner, uid)) {
        out_value = true;
    }
}

bool CustomEpSystem::OnOverrideHudEpSliderUpdatePlugin(Object* slider) {
    if (!bus_ || !bus_->Runtime() || !slider || defs_by_id_.empty()) return false;
    auto& rt = *bus_->Runtime();
    try {
        Object* owner = ReadFieldObj(rt, slider, "m_owner");
        if (!owner) return false;
        const std::uint32_t uid = ReadUid(rt, owner);
        if (uid == 0) return false;

        const std::int32_t elem_id = PickDisplayCustomElement(rt, owner, uid);
        if (elem_id < kCustomElementIdBase) return false;

        const auto* def = FindElementDef(elem_id);
        if (!def) return false;
        auto it = entities_.find(uid);
        if (it == entities_.end()) return false;
        auto cit = it->second.custom_bars.find(elem_id);
        if (cit == it->second.custom_bars.end() || !cit->second.initialized) return false;
        auto& slot = cit->second;

        if (!EnsureSliderElementDatas(rt, slider, elem_id, *def)) return false;

        std::int32_t ui_type = UiElementTypeForCustomId(elem_id);
        double cap = slot.max_ep;
        double rem = slot.remaining;
        const double live_max = ReadEntityMaxEp(rt, owner);
        if (def->max_ep_override <= 0.0 && live_max > 0.0 && cap > 0.0 &&
            std::abs(live_max - cap) > 1e-6) {
            rem = std::clamp((rem / cap) * live_max, 0.0, live_max);
            cap = live_max;
        }
        float cur_f = static_cast<float>(rem);
        float max_f = static_cast<float>(cap > 0.0 ? cap : 1000.0);
        std::array<void*, 2> vargs{&cur_f, &max_f};
        rt.Call(slider, rt.FindBoundMethod(native::MethodId::UiTextSliderSetValue), vargs);

        bool in_rec = slot.in_recovery;
        std::array<void*, 2> rargs{&in_rec, &ui_type};
        rt.Call(slider, rt.FindBoundMethod(native::MethodId::UiFollowEpSliderSetInRecovery), rargs);

        std::array<void*, 1> targs{&ui_type};
        rt.Call(slider, rt.FindBoundMethod(native::MethodId::UiFollowEpSliderSetElementType), targs);

        if (slot.pending_break_anim) {
            slot.pending_break_anim = false;
            slot.pending_hit_anim = false;
            rt.Call(slider, rt.FindBoundMethod(native::MethodId::UiFollowEpSliderSetEpBreakAnim), targs);
        } else if (slot.pending_hit_anim) {
            slot.pending_hit_anim = false;
            rt.Call(slider, rt.FindBoundMethod(native::MethodId::UiFollowEpSliderSetEpHitAnim), targs);
        }
        return true;
    } catch (const std::exception& e) {
        RecordError("OnOverrideHudEpSliderUpdatePlugin", e.what());
        return false;
    }
}

}  // namespace ark::engine
