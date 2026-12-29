#include "battle_tracer.h"

#include "custom_ep_system.h"
#include "il2cpp_helpers.h"
#include "native_bindings.h"

#include <algorithm>
#include <array>
#include <cmath>

namespace ark::engine {
namespace {

using Json = nlohmann::json;

double SafeDouble(double v) noexcept { return std::isfinite(v) ? v : 0.0; }

Json EntityRefToJson(const EntityRef& r) {
    if (!r.valid) return nullptr;
    return Json{{"uid", r.uid}, {"id", r.id}};
}

std::pair<std::int32_t, double> CaptureBuffDigest(il2cpp::Runtime& rt, il2cpp::Object* entity) {
    std::int32_t cnt = 0;
    double rem_sum = 0.0;
    if (!entity) return {0, 0.0};
    const auto* get_bc = rt.TryFindMethod(entity, "get_buffContainer", 0);
    auto* bc = get_bc ? rt.Call(entity, get_bc) : nullptr;
    if (!bc || !rt.HasField(rt.GetObjectClass(bc), "m_buffUidMap")) return {0, 0.0};
    auto* map = rt.GetField<il2cpp::Object*>(bc, "m_buffUidMap");
    if (!map) return {0, 0.0};
    const auto* get_vals = rt.TryFindMethod(map, "get_Values", 0);
    auto* vals = get_vals ? rt.Call(map, get_vals) : nullptr;
    if (!vals) return {0, 0.0};
    const auto* get_enum = rt.TryFindMethod(vals, "GetEnumerator", 0);
    auto* iter = get_enum ? rt.Call(vals, get_enum) : nullptr;
    if (!iter) return {0, 0.0};
    const auto* move_next = rt.TryFindMethod(iter, "MoveNext", 0);
    const auto* get_cur = rt.TryFindMethod(iter, "get_Current", 0);
    if (!move_next || !get_cur) return {0, 0.0};
    while (UnboxOr<bool>(rt, rt.Call(iter, move_next), false)) {
        auto* b = rt.Call(iter, get_cur);
        if (!b) continue;
        auto* bcls = rt.GetObjectClass(b);
        if (rt.HasField(bcls, "m_isFinished") && rt.GetField<bool>(b, "m_isFinished")) continue;
        ++cnt;
        if (rt.HasField(bcls, "m_remainingTime")) {
            const double rem = rt.GetField<FP>(b, "m_remainingTime").AsDouble();
            if (rem > 0.0 && rem < 1e8) rem_sum += rem;
        }
    }
    return {cnt, rem_sum};
}

}  // namespace

BattleTracer& BattleTracer::Instance() noexcept {
    static BattleTracer instance;
    return instance;
}

void BattleTracer::Attach(BattleHookBus& bus) {
    bus_ = &bus;
    bus.AddListener(this, kPriorityTracer);
    RefreshBusTraceFlag();
}

void BattleTracer::ResetForNewBattle() noexcept {
    events_.clear();
    seq_ = 0;
    frames_.clear();
    god_uids_.clear();
    RefreshBusTraceFlag();
}

void BattleTracer::RefreshBusTraceFlag() noexcept {
    if (!bus_) return;
    bus_->SetTraceActive(trace_enabled_ || frame_rec_enabled_ || !god_uids_.empty());
}

void BattleTracer::SetTrace(bool enabled, const TraceKinds* kinds) {
    trace_enabled_ = enabled;
    if (kinds) kinds_ = *kinds;
    RefreshBusTraceFlag();
}

void BattleTracer::SetFrameRecorder(bool enabled, bool clear) {
    frame_rec_enabled_ = enabled;
    if (clear) frames_.clear();
    RefreshBusTraceFlag();
}

void BattleTracer::SetGodMode(std::uint32_t uid, bool enabled) {
    if (enabled) god_uids_.insert(uid);
    else god_uids_.erase(uid);
    RefreshBusTraceFlag();
}

bool BattleTracer::IsGodMode(std::uint32_t uid) const noexcept {
    return god_uids_.find(uid) != god_uids_.end();
}

void BattleTracer::ClearGodMode() noexcept {
    god_uids_.clear();
    RefreshBusTraceFlag();
}

std::int32_t BattleTracer::CurrentFrame() const {
    if (!bus_ || !bus_->Runtime()) return 0;
    return static_cast<std::int32_t>(GetBattleCurFrame(*bus_->Runtime()));
}

double BattleTracer::CurrentElapsed() const {
    if (!bus_ || !bus_->Runtime()) return 0.0;
    auto& rt = *bus_->Runtime();
    auto* bc_cls = rt.TryFindClass("Torappu.Battle", "BattleController");
    if (!bc_cls) return 0.0;
    const auto* getter = rt.TryFindMethod(bc_cls, "get_userFixedPlayTime", 0, true);
    if (!getter) return 0.0;
    return UnboxOr<FP>(rt, rt.Call(nullptr, getter), FP::Zero()).AsDouble();
}

EntityRef BattleTracer::SummarizeEntity(il2cpp::Object* ent) const {
    EntityRef ref{};
    if (!ent || !bus_ || !bus_->Runtime()) return ref;
    auto& rt = *bus_->Runtime();
    ref.uid = ReadUid(rt, ent);
    if (const auto* get_id = rt.TryFindMethod(ent, "get_id", 0)) {
        ref.id = ReadStrOr(rt, rt.Call(ent, get_id));
    }
    ref.valid = true;
    return ref;
}

EntityRef BattleTracer::SummarizeHost(il2cpp::Object* ent) const {
    EntityRef out{};
    if (!ent || !bus_ || !bus_->Runtime()) return out;
    auto& rt = *bus_->Runtime();
    il2cpp::Object* cur = ent;
    il2cpp::Object* root = nullptr;
    for (int hop = 0; hop < 4; ++hop) {
        const auto* fetch_host = rt.TryFindMethod(cur, "FetchHost", 0);
        if (!fetch_host) break;
        auto* nxt = rt.Call(cur, fetch_host);
        if (!nxt || nxt == cur) break;
        if (ReadUid(rt, nxt) == ReadUid(rt, cur)) break;
        root = nxt;
        cur = nxt;
    }
    if (root) return SummarizeEntity(root);
    return out;
}

void BattleTracer::PushEvent(TraceEvent ev) {
    ev.seq = ++seq_;
    ev.frame = CurrentFrame();
    ev.elapsed = CurrentElapsed();
    events_.push_back(std::move(ev));
    while (events_.size() > kMaxEvents) {
        events_.pop_front();
    }
}

void BattleTracer::OnBeforeSetHp(il2cpp::Object* entity, FP& value, bool /*force*/,
                                 bool /*no_source*/, bool /*skip_reborn*/, std::uint32_t /*depth*/) {
    if (god_uids_.empty() || !entity || !bus_ || !bus_->Runtime()) return;
    const auto uid = ReadUid(*bus_->Runtime(), entity);
    if (god_uids_.find(uid) != god_uids_.end() && value.AsDouble() < 1.0) {
        value = FP::One();
    }
}

void BattleTracer::OnAfterApplyModifier(const ApplyModifierContext& ctx) {
    if (!ctx.target || !ctx.modifier || !bus_ || !bus_->Runtime()) return;
    auto& rt = *bus_->Runtime();
    const Modifier& mod = *ctx.modifier;

    if (trace_enabled_) {
        const bool is_cancelled = mod.IsCancelled();
        const bool is_skipped = mod.IsSkippedEvent();
        const auto ttype = static_cast<ModifierTargetType>(mod.target_type);
        const auto pre_delta = static_cast<ModifierDeltaType>(ctx.pre_delta_type);

        std::string kind;
        if (is_cancelled) {
            if (kinds_.cancelled) kind = "cancelled";
        } else if (is_skipped && ttype == ModifierTargetType::Hp) {
            if (kinds_.skipped) kind = "skipped";
        } else if (ttype == ModifierTargetType::Hp) {
            if (pre_delta == ModifierDeltaType::Add || mod.IsHeal()) {
                if (kinds_.heal) kind = "heal";
            } else {
                if (kinds_.damage) kind = "damage";
            }
        } else if (ttype == ModifierTargetType::Ep) {
            if (mod.IsElementDamage() || pre_delta == ModifierDeltaType::Minus) {
                if (kinds_.ep_damage) kind = "ep_damage";
            } else if (mod.IsElementHeal() || pre_delta == ModifierDeltaType::Add) {
                if (kinds_.ep_heal) kind = "ep_heal";
            } else {
                if (kinds_.ep_damage) kind = "ep_damage";
            }
        } else if (ttype == ModifierTargetType::Sp) {
            if (kinds_.sp) kind = "sp_change";
        }

        if (!kind.empty()) {
            TraceEvent ev{};
            ev.kind = std::move(kind);
            ev.depth = ctx.depth;
            ev.has_modifier = true;
            ev.applied = ctx.applied;
            ev.target_type = std::string(TargetTypeName(mod.target_type));
            ev.pre_delta_type = std::string(DeltaTypeName(ctx.pre_delta_type));
            ev.is_skipped_event = is_skipped;
            ev.source = SummarizeEntity(mod.m_source.obj);
            ev.source_owner = SummarizeHost(mod.m_source.obj);
            ev.target = SummarizeEntity(ctx.target);
            ev.damage_type = std::string(DamageTypeName(mod.damage_type));
            ev.element_type = CustomEpSystem::Instance().ElementName(mod.element_type);
            ev.apply_way = std::string(ApplyWayName(mod.apply_way));
            ev.attack_type = std::string(AttackTypeName(mod.attack_type));
            ev.origin_atk = mod.origin_atk.AsDouble();
            ev.origin_value = mod.origin_value.AsDouble();
            ev.value = mod.m_value.AsDouble();
            ev.final_delta = mod.m_value.AsDouble();
            ev.real_delta = mod.real_delta.AsDouble();
            ev.extra_data = mod.extra_data.AsDouble();
            ev.shared_flag_mask = mod.shared_flag_mask;
            ev.ignore_for_sp = mod.ignore_for_sp;
            ev.is_cancelled = is_cancelled;
            ev.cancel_reason = std::string(CancelReasonName(mod.cancel_reason));
            ev.target_hp_before = ctx.target_hp_before;
            ev.target_es_before = ctx.target_es_before;
            auto* tcls = rt.GetObjectClass(ctx.target);
            if (rt.HasField(tcls, "m_hp")) {
                ev.target_hp_after = rt.GetField<FP>(ctx.target, "m_hp").AsDouble();
            }
            if (rt.HasField(tcls, "m_es")) {
                ev.target_es_after = rt.GetField<FP>(ctx.target, "m_es").AsDouble();
            }
            PushEvent(std::move(ev));
        }
    }

    // Native God Mode top-up AFTER tracing so tracer sees exact damage before refill!
    if (!god_uids_.empty() && mod.target_type == static_cast<std::int32_t>(ModifierTargetType::Hp) &&
        ctx.pre_delta_type == static_cast<std::int32_t>(ModifierDeltaType::Minus)) {
        const auto uid = ReadUid(rt, ctx.target);
        if (god_uids_.find(uid) != god_uids_.end()) {
            if (const auto* get_max = rt.TryFindMethod(ctx.target, "get_maxHp", 0)) {
                FP max_hp = UnboxOr<FP>(rt, rt.Call(ctx.target, get_max), FP::Zero());
                if (max_hp.raw > 0) {
                    std::array<void*, 1> args{&max_hp};
                    rt.Call(ctx.target, rt.FindBoundMethod(native::MethodId::EntitySetHpDirectly), args);
                }
            }
        }
    }
}

void BattleTracer::OnHpRecovery(il2cpp::Object* entity, double hp_before, double hp_after) {
    if (!trace_enabled_ || !kinds_.hp_recovery || !entity) return;
    TraceEvent ev{};
    ev.kind = "hp_recovery";
    ev.target = SummarizeEntity(entity);
    ev.delta = hp_after - hp_before;
    ev.target_hp_before = hp_before;
    ev.target_hp_after = hp_after;
    PushEvent(std::move(ev));
}

void BattleTracer::OnElementBreak(il2cpp::Object* ep_controller, std::int32_t element_type,
                                  bool was_in_break_recovery) {
    if (!trace_enabled_ || !kinds_.ep_break || was_in_break_recovery || !ep_controller || !bus_ ||
        !bus_->Runtime()) {
        return;
    }
    auto& rt = *bus_->Runtime();
    auto& ep_sys = CustomEpSystem::Instance();
    TraceEvent ev{};
    ev.kind = "ep_break";
    ev.element_type = ep_sys.ElementName(element_type);
    auto* ep_cls = rt.GetObjectClass(ep_controller);
    auto* owner = rt.HasField(ep_cls, "m_owner")
        ? rt.GetField<il2cpp::Object*>(ep_controller, "m_owner")
        : nullptr;
    ev.target = SummarizeEntity(owner);
    if (element_type >= CustomEpSystem::kCustomElementIdBase) {
        ev.is_in_break_recovery = true;
        if (const auto* def = ep_sys.FindElementDef(element_type)) {
            auto* char_cls = rt.TryFindClass("Torappu.Battle", "Character");
            const bool is_ally_char = owner && char_cls && rt.IsInstance(owner, char_cls) &&
                UnboxOr<std::int32_t>(rt, rt.Call(owner, "get_side"), 0) == 1;
            ev.recover_total = static_cast<double>(
                is_ally_char ? def->char_break_duration : def->enemy_break_duration);
        }
    } else {
        if (rt.HasField(ep_cls, "m_isInBreakRecovery")) {
            ev.is_in_break_recovery = rt.GetField<bool>(ep_controller, "m_isInBreakRecovery");
        }
        if (rt.HasField(ep_cls, "m_epRecoverTotal")) {
            ev.recover_total = rt.GetField<FP>(ep_controller, "m_epRecoverTotal").AsDouble();
        }
    }
    PushEvent(std::move(ev));
}

void BattleTracer::OnBuffStart(il2cpp::Object* buff) {
    if (!trace_enabled_ || !kinds_.buff || !buff || !bus_ || !bus_->Runtime()) return;
    auto& rt = *bus_->Runtime();
    auto* bcls = rt.GetObjectClass(buff);
    TraceEvent ev{};
    ev.kind = "buff_start";
    ev.buff_uid = ReadUid(rt, buff);
    if (rt.HasField(bcls, "<key>k__BackingField")) {
        ev.buff_key = ReadStrOr(rt, rt.GetField<il2cpp::Object*>(buff, "<key>k__BackingField"));
    }
    if (rt.HasField(bcls, "m_data")) {
        if (auto* bdata = rt.GetField<il2cpp::Object*>(buff, "m_data")) {
            if (rt.HasField(rt.GetObjectClass(bdata), "templateKey")) {
                ev.buff_template_key = ReadStrOr(rt, rt.GetField<il2cpp::Object*>(bdata, "templateKey"));
            }
        }
    }
    if (const auto* get_owner = rt.TryFindMethod(buff, "get_owner", 0)) {
        if (auto* owner = rt.Call(buff, get_owner)) ev.owner = SummarizeEntity(owner);
    }
    if (rt.HasField(bcls, "m_source")) {
        const auto src_ptr = rt.GetField<ObjectPtr>(buff, "m_source");
        if (src_ptr.obj) ev.source = SummarizeEntity(src_ptr.obj);
    }
    if (rt.HasField(bcls, "m_lifeTime")) {
        const double lt = rt.GetField<FP>(buff, "m_lifeTime").AsDouble();
        ev.life_time = (lt > 1e8) ? -1.0 : lt;
    }
    if (rt.HasField(bcls, "m_stackCnt")) {
        ev.stack_cnt = rt.GetField<std::int32_t>(buff, "m_stackCnt");
    }
    PushEvent(std::move(ev));
}

void BattleTracer::OnBuffFinish(il2cpp::Object* buff, bool /*immediately*/) {
    if (!trace_enabled_ || !kinds_.buff || !buff || !bus_ || !bus_->Runtime()) return;
    auto& rt = *bus_->Runtime();
    auto* bcls = rt.GetObjectClass(buff);
    TraceEvent ev{};
    ev.kind = "buff_end";
    ev.buff_uid = ReadUid(rt, buff);
    if (rt.HasField(bcls, "<key>k__BackingField")) {
        ev.buff_key = ReadStrOr(rt, rt.GetField<il2cpp::Object*>(buff, "<key>k__BackingField"));
    }
    if (rt.HasField(bcls, "m_data")) {
        if (auto* bdata = rt.GetField<il2cpp::Object*>(buff, "m_data")) {
            if (rt.HasField(rt.GetObjectClass(bdata), "templateKey")) {
                ev.buff_template_key = ReadStrOr(rt, rt.GetField<il2cpp::Object*>(bdata, "templateKey"));
            }
        }
    }
    if (const auto* get_owner = rt.TryFindMethod(buff, "get_owner", 0)) {
        if (auto* owner = rt.Call(buff, get_owner)) ev.owner = SummarizeEntity(owner);
    }
    if (rt.HasField(bcls, "m_stackCnt")) {
        ev.stack_cnt = rt.GetField<std::int32_t>(buff, "m_stackCnt");
    }
    PushEvent(std::move(ev));
}

void BattleTracer::OnSkillStart(il2cpp::Object* skill) {
    if (!trace_enabled_ || !kinds_.skill || !skill || !bus_ || !bus_->Runtime()) return;
    auto& rt = *bus_->Runtime();
    TraceEvent ev{};
    ev.kind = "skill_start";
    if (const auto* get_owner = rt.TryFindMethod(skill, "get_owner", 0)) {
        if (auto* owner = rt.Call(skill, get_owner)) {
            ev.owner = SummarizeEntity(owner);
            if (const auto* get_sp = rt.TryFindMethod(owner, "get_sp", 0)) {
                ev.sp = UnboxOr<FP>(rt, rt.Call(owner, get_sp), FP::Zero()).AsDouble();
            }
            if (const auto* get_sd = rt.TryFindMethod(owner, "get_skillData", 0)) {
                if (auto* sd = rt.Call(owner, get_sd)) {
                    if (rt.HasField(rt.GetObjectClass(sd), "skillId")) {
                        ev.skill_id = ReadStrOr(rt, rt.GetField<il2cpp::Object*>(sd, "skillId"));
                    }
                }
            }
        }
    }
    PushEvent(std::move(ev));
}

void BattleTracer::OnSkillEnd(il2cpp::Object* skill) {
    if (!trace_enabled_ || !kinds_.skill || !skill || !bus_ || !bus_->Runtime()) return;
    auto& rt = *bus_->Runtime();
    TraceEvent ev{};
    ev.kind = "skill_end";
    if (const auto* get_owner = rt.TryFindMethod(skill, "get_owner", 0)) {
        if (auto* owner = rt.Call(skill, get_owner)) {
            ev.owner = SummarizeEntity(owner);
            if (const auto* get_sp = rt.TryFindMethod(owner, "get_sp", 0)) {
                ev.sp = UnboxOr<FP>(rt, rt.Call(owner, get_sp), FP::Zero()).AsDouble();
            }
            if (const auto* get_sd = rt.TryFindMethod(owner, "get_skillData", 0)) {
                if (auto* sd = rt.Call(owner, get_sd)) {
                    if (rt.HasField(rt.GetObjectClass(sd), "skillId")) {
                        ev.skill_id = ReadStrOr(rt, rt.GetField<il2cpp::Object*>(sd, "skillId"));
                    }
                }
            }
        }
    }
    PushEvent(std::move(ev));
}

void BattleTracer::OnBattleTick(il2cpp::Object* controller) {
    if (!frame_rec_enabled_ || !controller || !bus_ || !bus_->Runtime()) return;
    RecordFrameSnapshot(controller);
}

void BattleTracer::RecordFrameSnapshot(il2cpp::Object* controller) {
    auto& rt = *bus_->Runtime();
    FrameSnapshotRow row{};
    row.frame = CurrentFrame();
    row.elapsed = CurrentElapsed();

    auto* side_cls = rt.FindClass("Torappu", "PlayerSide", "Torappu.Common");
    std::int32_t side = rt.GetStaticField<std::int32_t>(side_cls, "DEFAULT");
    std::array<void*, 1> sargs{&side};
    row.dp = UnboxOr<std::int32_t>(rt, rt.Call(controller, rt.FindBoundMethod(native::MethodId::GetCost), sargs), 0);
    row.lp = UnboxOr<std::int32_t>(rt, rt.Call(controller, rt.FindBoundMethod(native::MethodId::GetLifePoint), sargs), 0);

    auto* um = rt.Call(controller, "get_unitManager");
    if (um) {
        auto* char_cls = rt.TryFindClass("Torappu.Battle", "Character");
        if (auto* chars = rt.Call(um, "get_characters")) {
            const auto n = UnboxOr<std::int32_t>(rt, rt.Call(chars, "get_count"), 0);
            for (std::int32_t i = 0; i < n; ++i) {
                std::int32_t idx = i;
                std::array<void*, 1> ia{&idx};
                auto* u = rt.Call(chars, "get_Item", ia);
                if (!u || !IsEntityAlive(rt, u)) continue;
                const bool is_char = char_cls && rt.IsInstance(u, char_cls);
                FrameCharRow cr{};
                cr.uid = ReadUid(rt, u);
                cr.hp = rt.GetField<FP>(u, "m_hp").AsDouble();
                cr.es = rt.GetField<FP>(u, "m_es").AsDouble();
                const auto mp = UnboxOr<native::Vector2>(rt, rt.Call(u, "get_mapPosition"), {});
                cr.x = mp.x;
                cr.y = mp.y;
                cr.state_id = UnboxOr<std::int32_t>(rt, rt.Call(u, "get_currentStateId"), 0);
                if (is_char) {
                    cr.sp = UnboxOr<FP>(rt, rt.Call(u, "get_sp"), FP::Zero()).AsDouble();
                    cr.in_skill = UnboxOr<bool>(rt, rt.Call(u, "get_isInSkillState"), false) ? 1 : 0;
                    if (auto* sk = rt.Call(u, "get_skill")) {
                        if (const auto* get_rem = rt.TryFindMethod(sk, "get_remainingCount", 0)) {
                            cr.ammo = UnboxOr<std::int32_t>(rt, rt.Call(sk, get_rem), -1);
                        }
                    }
                }
                const auto [bcnt, brem] = CaptureBuffDigest(rt, u);
                cr.buff_cnt = bcnt;
                cr.buff_rem_sum = brem;
                row.chars.push_back(cr);
            }
            std::sort(row.chars.begin(), row.chars.end(),
                      [](const FrameCharRow& a, const FrameCharRow& b) { return a.uid < b.uid; });
        }

        if (auto* enemies = rt.Call(um, "get_enemies")) {
            const auto n = UnboxOr<std::int32_t>(rt, rt.Call(enemies, "get_count"), 0);
            for (std::int32_t i = 0; i < n; ++i) {
                std::int32_t idx = i;
                std::array<void*, 1> ia{&idx};
                auto* u = rt.Call(enemies, "get_Item", ia);
                if (!u || !IsEntityAlive(rt, u)) continue;
                FrameEnemyRow er{};
                er.uid = ReadUid(rt, u);
                er.hp = rt.GetField<FP>(u, "m_hp").AsDouble();
                er.es = rt.GetField<FP>(u, "m_es").AsDouble();
                const auto mp = UnboxOr<native::Vector2>(rt, rt.Call(u, "get_mapPosition"), {});
                er.x = mp.x;
                er.y = mp.y;
                er.state_id = UnboxOr<std::int32_t>(rt, rt.Call(u, "get_currentStateId"), 0);
                er.alive = UnboxOr<bool>(rt, rt.Call(u, "get_alive"), false) ? 1 : 0;
                er.finish_reason = std::string(FinishReasonName(
                    UnboxOr<std::int32_t>(rt, rt.Call(u, "get_finishReason"), 0)));
                const auto [bcnt, brem] = CaptureBuffDigest(rt, u);
                er.buff_cnt = bcnt;
                er.buff_rem_sum = brem;
                row.enemies.push_back(std::move(er));
            }
            std::sort(row.enemies.begin(), row.enemies.end(),
                      [](const FrameEnemyRow& a, const FrameEnemyRow& b) { return a.uid < b.uid; });
        }
    }

    frames_.push_back(std::move(row));
    while (frames_.size() > kMaxFrames) frames_.pop_front();
}

Json BattleTracer::SerializeTraceJson(std::uint64_t after_seq, std::string_view kind_filter,
                                      std::size_t limit) const {
    Json arr = Json::array();
    std::size_t emitted = 0;
    for (const auto& ev : events_) {
        if (ev.seq <= after_seq) continue;
        if (!kind_filter.empty() && ev.kind != kind_filter) continue;
        Json j{
            {"seq", ev.seq},
            {"frame", ev.frame},
            {"elapsed", SafeDouble(ev.elapsed)},
            {"depth", ev.depth},
            {"kind", ev.kind},
        };
        if (ev.has_modifier) {
            j["applied"] = ev.applied;
            j["target_type"] = ev.target_type;
            j["pre_delta_type"] = ev.pre_delta_type;
            j["is_skipped_event"] = ev.is_skipped_event;
            j["source"] = EntityRefToJson(ev.source);
            j["source_owner"] = EntityRefToJson(ev.source_owner);
            j["target"] = EntityRefToJson(ev.target);
            j["damage_type"] = ev.damage_type;
            j["element_type"] = ev.element_type;
            j["apply_way"] = ev.apply_way;
            j["attack_type"] = ev.attack_type;
            j["origin_atk"] = SafeDouble(ev.origin_atk);
            j["origin_value"] = SafeDouble(ev.origin_value);
            j["value"] = SafeDouble(ev.value);
            j["final_delta"] = SafeDouble(ev.final_delta);
            j["real_delta"] = SafeDouble(ev.real_delta);
            j["extra_data"] = SafeDouble(ev.extra_data);
            j["shared_flag_mask"] = ev.shared_flag_mask;
            j["ignore_for_sp"] = ev.ignore_for_sp;
            j["is_cancelled"] = ev.is_cancelled;
            j["cancel_reason"] = ev.cancel_reason;
            j["target_hp_before"] = SafeDouble(ev.target_hp_before);
            j["target_hp_after"] = SafeDouble(ev.target_hp_after);
            j["target_es_before"] = SafeDouble(ev.target_es_before);
            j["target_es_after"] = SafeDouble(ev.target_es_after);
        } else if (ev.kind == "hp_recovery") {
            j["target"] = EntityRefToJson(ev.target);
            j["delta"] = SafeDouble(ev.delta);
            j["target_hp_before"] = SafeDouble(ev.target_hp_before);
            j["target_hp_after"] = SafeDouble(ev.target_hp_after);
        } else if (ev.kind == "ep_break") {
            j["target"] = EntityRefToJson(ev.target);
            j["element_type"] = ev.element_type;
            j["is_in_break_recovery"] = ev.is_in_break_recovery;
            j["recover_total"] = SafeDouble(ev.recover_total);
        } else if (ev.kind == "buff_start" || ev.kind == "buff_end") {
            j["buff_uid"] = ev.buff_uid;
            j["key"] = ev.buff_key;
            j["template_key"] = ev.buff_template_key;
            j["owner"] = EntityRefToJson(ev.owner);
            if (ev.kind == "buff_start") {
                j["source"] = EntityRefToJson(ev.source);
                j["life_time"] = SafeDouble(ev.life_time);
            }
            j["stack_cnt"] = ev.stack_cnt;
        } else if (ev.kind == "skill_start" || ev.kind == "skill_end") {
            j["owner"] = EntityRefToJson(ev.owner);
            j["skill_id"] = ev.skill_id;
            j["sp"] = SafeDouble(ev.sp);
        }
        arr.push_back(std::move(j));
        ++emitted;
        if (limit > 0 && emitted >= limit) break;
    }
    return Json{
        {"enabled", trace_enabled_},
        {"latest_seq", seq_},
        {"events", std::move(arr)},
        {"returned", emitted},
    };
}

Json BattleTracer::SerializeFrameLogJson(std::int64_t after_frame, std::size_t limit) const {
    std::int64_t last_f = after_frame;
    const std::int64_t latest_f = frames_.empty() ? -1 : frames_.back().frame;
    Json frames = Json::array();
    std::size_t emitted = 0;
    for (const auto& r : frames_) {
        if (r.frame <= after_frame) continue;
        Json chars = Json::array();
        for (const auto& c : r.chars) {
            chars.push_back(Json::array({
                c.uid, SafeDouble(c.hp), SafeDouble(c.es), SafeDouble(c.sp),
                SafeDouble(c.x), SafeDouble(c.y), c.state_id, c.in_skill, c.ammo,
                c.buff_cnt, SafeDouble(c.buff_rem_sum),
            }));
        }
        Json enemies = Json::array();
        for (const auto& e : r.enemies) {
            enemies.push_back(Json::array({
                e.uid, SafeDouble(e.hp), SafeDouble(e.es), SafeDouble(e.x), SafeDouble(e.y),
                e.state_id, e.alive, e.finish_reason, e.buff_cnt, SafeDouble(e.buff_rem_sum),
            }));
        }
        frames.push_back(Json{
            {"f", r.frame},
            {"t", SafeDouble(r.elapsed)},
            {"dp", r.dp},
            {"lp", r.lp},
            {"chars", std::move(chars)},
            {"enemies", std::move(enemies)},
        });
        last_f = r.frame;
        ++emitted;
        if (limit > 0 && emitted >= limit) break;
    }
    return Json{
        {"enabled", frame_rec_enabled_},
        {"buffered", frames_.size()},
        {"frames", std::move(frames)},
        {"returned", emitted},
        {"last_frame", last_f},
        {"latest_frame", latest_f},
    };
}

}  // namespace ark::engine
