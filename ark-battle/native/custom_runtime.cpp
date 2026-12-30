#include "custom_runtime.h"

#include "custom_ep_system.h"
#include "custom_stage_system.h"
#include "il2cpp_helpers.h"
#include "native_bindings.h"
#include "script_engine.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <stdexcept>

namespace ark::engine {
namespace {

using il2cpp::Object;
using il2cpp::Runtime;
using Json = nlohmann::json;

double ReadEntityFpField(Runtime& rt, Object* ent, std::string_view field) {
    if (!ent) return 0.0;
    if (!rt.HasField(rt.GetObjectClass(ent), field)) return 0.0;
    return rt.GetField<FP>(ent, field).AsDouble();
}

double ReadEntityFpProp(Runtime& rt, Object* ent, std::string_view getter) {
    if (!ent) return 0.0;
    const auto* m = rt.TryFindMethod(ent, getter, 0);
    return m ? UnboxOr<FP>(rt, rt.Call(ent, m), FP::Zero()).AsDouble() : 0.0;
}

}  // namespace

CustomRuntime& CustomRuntime::Instance() noexcept {
    static CustomRuntime instance;
    return instance;
}

void CustomRuntime::Attach(BattleHookBus& bus) {
    bus_ = &bus;
    injector_.Attach(bus);
    bus.AddListener(this, kPriorityRuntime);
}

void CustomRuntime::RecordError(std::string_view tag, std::string_view msg) {
    if (errors_.size() < 256) {
        errors_.push_back("[ARK_CUSTOM_CPP:" + std::string(tag) + "] " + std::string(msg));
    }
}

void CustomRuntime::SyncInjectorErrors() {
    const auto& rep_errors = injector_.Report().errors;
    while (synced_injector_errors_ < rep_errors.size()) {
        RecordError("inject", rep_errors[synced_injector_errors_]);
        ++synced_injector_errors_;
    }
}

void CustomRuntime::Reset(Runtime* runtime) noexcept {
    Runtime* rt = runtime ? runtime : runtime_;
    op_instances_.clear();
    op_uids_.clear();
    enemy_instances_.clear();
    enemy_uids_.clear();
    ops_by_id_.clear();
    enemies_by_id_.clear();
    errors_.clear();
    cur_frame_ = 0;
    synced_injector_errors_ = 0;
    manifest_ = {};
    active_ = false;
    pre_converted_ = false;
    injector_.Clear(rt);
    if (bus_) bus_->SetCustomActive(false);
}

void CustomRuntime::PreparePreConvert(Runtime& runtime, const CustomManifest& manifest,
                                      Object* level_data) {
    runtime_ = &runtime;
    Reset(&runtime);
    if (manifest.Empty()) return;

    manifest_ = manifest;
    for (const auto& op : manifest_.operators) {
        ops_by_id_[op.id] = &op;
    }
    for (const auto& en : manifest_.enemies) {
        enemies_by_id_[en.id] = &en;
    }

    // Register declarative custom elements BEFORE injection / scripts
    for (const auto& ce : manifest_.custom_elements) {
        CustomElementDef def{};
        def.key = ce.key;
        def.char_break_duration = ce.char_break_duration;
        def.enemy_break_duration = ce.enemy_break_duration;
        def.char_break_buffs = ce.char_break_buffs;
        def.enemy_break_buffs = ce.enemy_break_buffs;
        def.max_ep_override = ce.max_ep_override;
        def.char_break_damage = ce.char_break_damage;
        def.enemy_break_damage = ce.enemy_break_damage;
        def.break_damage_type = ce.break_damage_type;
        def.healable = ce.healable;
        def.natural_recovery = ce.natural_recovery;
        def.respect_ep_resistance = ce.respect_ep_resistance;
        def.has_ui_color = ce.has_ui_color;
        def.ui_color = ce.ui_color;
        def.has_ui_break_color = ce.has_ui_break_color;
        def.ui_break_color = ce.ui_break_color;
        def.ui_icon_path = ce.ui_icon_path;
        CustomEpSystem::Instance().RegisterElement(std::move(def));
    }

    if (manifest_.ep_rules.has_value()) {
        const auto& er = *manifest_.ep_rules;
        EpRulesConfig cfg{};
        cfg.independent_bars = er.independent_bars;
        cfg.concurrent_breaks = er.concurrent_breaks;
        if (er.scope == "all") {
            cfg.scope = EpIndependentScope::All;
        } else if (er.scope == "allies" || er.scope == "ally") {
            cfg.scope = EpIndependentScope::Allies;
        } else if (er.scope == "none") {
            cfg.scope = EpIndependentScope::None;
        } else {
            cfg.scope = EpIndependentScope::Enemies;
        }
        cfg.retrigger_active_break_listeners = er.retrigger_active_break_listeners;
        cfg.ui_mode = (er.ui_mode == "priority") ? "priority" : "carousel";
        cfg.carousel_interval_frames = std::max<std::uint32_t>(1, er.carousel_interval_frames);
        CustomEpSystem::Instance().ApplyRules(cfg);
    }

    active_ = true;
    pre_converted_ = true;
    if (bus_) bus_->SetCustomActive(true);
    injector_.PreparePreConvert(runtime, manifest_, level_data);
    SyncInjectorErrors();
}

void CustomRuntime::PrepareForBattle(Runtime& runtime, const CustomManifest& manifest,
                                     Object* prepared_input) {
    runtime_ = &runtime;
    if (!pre_converted_) {
        PreparePreConvert(runtime, manifest, nullptr);
    }
    if (!active_) return;

    injector_.InjectPostConvert(runtime, manifest_, prepared_input);
    SyncInjectorErrors();
}

void CustomRuntime::PreSynthesizeExternalAssets(Runtime& runtime) {
    if (!active_) return;
    runtime_ = &runtime;
    injector_.PreSynthesizeExternalAssets(runtime);
    SyncInjectorErrors();
}

void CustomRuntime::PreloadManifestAssets(Runtime& runtime, Object* collector, Object* preload_configs) {
    if (!active_) return;
    runtime_ = &runtime;
    injector_.PreloadManifestAssets(runtime, collector, preload_configs, manifest_);
    SyncInjectorErrors();
}

Object* CustomRuntime::AddBuffSafe(Object* entity, std::string_view buff_key,
                                   Object* source, Object* extra_bb) {
    if (!runtime_ || !entity || buff_key.empty()) return nullptr;
    auto& rt = *runtime_;
    injector_.EnsureBuffDbSynced(rt);
    Object* src = source ? source : entity;
    if (Object* bd = injector_.FindCustomBuffData(rt, buff_key)) {
        std::array<void*, 7> args{bd, src, nullptr, extra_bb, nullptr, nullptr, nullptr};
        return rt.Call(entity, rt.FindBoundMethod(native::MethodId::EntityAddBuffData), args);
    }
    Object* ks = rt.NewString(buff_key);
    std::array<void*, 4> args{ks, src, nullptr, extra_bb};
    return rt.Call(entity, rt.FindBoundMethod(native::MethodId::EntityAddBuffById), args);
}

// ============================================================================
// Battle Lifecycle Callbacks
// ============================================================================

void CustomRuntime::OnCharacterBorn(Object* character) {
    if (!active_ || !runtime_ || !character) return;

    auto& rt = *runtime_;
    const std::string cid = ReadStrOr(rt, rt.Call(character, "get_id"));
    const auto uid = ReadUid(rt, character);
    if (uid == 0 || cid.empty()) return;

    if (ops_by_id_.contains(cid)) {
        TrackedUnit tu{};
        tu.uid = uid;
        tu.id = cid;
        tu.entity = character;
        tu.born_frame = cur_frame_;
        tu.alive = true;
        op_instances_[uid] = std::move(tu);
        if (std::find(op_uids_.begin(), op_uids_.end(), uid) == op_uids_.end()) {
            op_uids_.push_back(uid);
            std::sort(op_uids_.begin(), op_uids_.end());
        }
    }
}

void CustomRuntime::OnEntityFinish(Object* entity, std::int32_t /*reason*/) {
    if (!active_ || !runtime_ || !entity) return;
    const auto uid = ReadUid(*runtime_, entity);
    if (uid == 0) return;

    if (const auto it = op_instances_.find(uid); it != op_instances_.end()) {
        it->second.alive = false;
        it->second.skill_active = false;
        it->second.entity = nullptr;
    }
    if (const auto it = enemy_instances_.find(uid); it != enemy_instances_.end()) {
        it->second.alive = false;
        it->second.entity = nullptr;
    }
}

void CustomRuntime::OnEnemyBorn(Object* enemy) {
    if (!active_ || !runtime_ || !enemy || enemies_by_id_.empty()) return;
    auto& rt = *runtime_;
    const std::string eid = ReadStrOr(rt, rt.Call(enemy, "get_id"));
    const auto it = enemies_by_id_.find(eid);
    if (it == enemies_by_id_.end()) return;

    const auto uid = ReadUid(rt, enemy);
    if (uid == 0) return;

    TrackedUnit tu{};
    tu.uid = uid;
    tu.id = eid;
    tu.entity = enemy;
    tu.born_frame = cur_frame_;
    tu.alive = true;
    enemy_instances_[uid] = std::move(tu);
    if (std::find(enemy_uids_.begin(), enemy_uids_.end(), uid) == enemy_uids_.end()) {
        enemy_uids_.push_back(uid);
        std::sort(enemy_uids_.begin(), enemy_uids_.end());
    }

    for (const auto& bk : it->second->on_born_buff_keys) {
        try {
            AddBuffSafe(enemy, bk, enemy, nullptr);
        } catch (const std::exception& e) {
            RecordError("enemy_on_born_buff", e.what());
        }
    }
}

void CustomRuntime::OnSkillStart(Object* skill) {
    if (!active_ || !runtime_ || !skill) return;
    const auto* get_owner = runtime_->TryFindMethod(skill, "get_owner", 0);
    Object* owner = get_owner ? runtime_->Call(skill, get_owner) : nullptr;
    if (!owner) return;
    const auto uid = ReadUid(*runtime_, owner);
    if (uid == 0) return;

    if (const auto it = op_instances_.find(uid); it != op_instances_.end()) {
        it->second.skill_active = true;
    }
}

void CustomRuntime::OnSkillEnd(Object* skill) {
    if (!active_ || !runtime_ || !skill) return;
    const auto* get_owner = runtime_->TryFindMethod(skill, "get_owner", 0);
    Object* owner = get_owner ? runtime_->Call(skill, get_owner) : nullptr;
    if (!owner) return;
    const auto uid = ReadUid(*runtime_, owner);
    if (uid == 0) return;

    if (const auto it = op_instances_.find(uid); it != op_instances_.end()) {
        it->second.skill_active = false;
    }
}

void CustomRuntime::OnBattleTick(Object* /*controller*/) {
    if (!active_ || !runtime_) return;
    ++cur_frame_;
}

// ============================================================================
// Generic Structured JSON Telemetry Serialization (`custom_snapshot`)
// ============================================================================

Json CustomRuntime::SerializeSnapshotJson() const {
    const auto safe_num = [](double v) noexcept { return std::isfinite(v) ? v : 0.0; };
    const auto& rep = injector_.Report();

    Json errs = Json::array();
    for (const auto& e : errors_) errs.push_back(e);
    if (bus_) {
        for (const auto& e : bus_->Errors()) errs.push_back(e);
    }

    Json ops = Json::object();
    for (const std::uint32_t uid : op_uids_) {
        const auto it = op_instances_.find(uid);
        if (it == op_instances_.end()) continue;
        const auto& st = it->second;
        Json row{
            {"uid", st.uid},
            {"id", st.id},
            {"born_frame", st.born_frame},
            {"alive", st.alive},
            {"skill_active", st.skill_active},
        };
        if (runtime_ && st.alive && st.entity) {
            row["hp"] = safe_num(ReadEntityFpField(*runtime_, st.entity, "m_hp"));
            row["max_hp"] = safe_num(ReadEntityFpProp(*runtime_, st.entity, "get_maxHp"));
            row["es"] = safe_num(ReadEntityFpField(*runtime_, st.entity, "m_es"));
            row["atk"] = safe_num(ReadEntityFpProp(*runtime_, st.entity, "get_atk"));
            row["def"] = safe_num(ReadEntityFpProp(*runtime_, st.entity, "get_def"));
        }
        ops[std::to_string(uid)] = std::move(row);
    }

    Json enemies = Json::object();
    for (const std::uint32_t uid : enemy_uids_) {
        const auto it = enemy_instances_.find(uid);
        if (it == enemy_instances_.end()) continue;
        const auto& st = it->second;
        Json row{
            {"uid", st.uid},
            {"id", st.id},
            {"born_frame", st.born_frame},
            {"alive", st.alive},
        };
        if (runtime_ && st.alive && st.entity) {
            row["hp"] = safe_num(ReadEntityFpField(*runtime_, st.entity, "m_hp"));
            row["max_hp"] = safe_num(ReadEntityFpProp(*runtime_, st.entity, "get_maxHp"));
            row["es"] = safe_num(ReadEntityFpField(*runtime_, st.entity, "m_es"));
            row["atk"] = safe_num(ReadEntityFpProp(*runtime_, st.entity, "get_atk"));
            row["def"] = safe_num(ReadEntityFpProp(*runtime_, st.entity, "get_def"));
            if (const auto* get_mot = runtime_->TryFindMethod(st.entity, "get_changeableMotionMode", 0)) {
                const auto mot = UnboxOr<std::int32_t>(*runtime_, runtime_->Call(st.entity, get_mot), 0);
                row["motion"] = std::string(MotionModeName(mot));
            } else {
                row["motion"] = "";
            }
        }
        enemies[std::to_string(uid)] = std::move(row);
    }

    Json script_tel = ScriptEngine::Instance().SerializeTelemetryJson();
    if (script_tel.contains("errors") && script_tel["errors"].is_array()) {
        for (const auto& se : script_tel["errors"]) errs.push_back(se);
    }
    Json ep_tel = CustomEpSystem::Instance().SerializeTelemetryJson();
    if (ep_tel.contains("errors") && ep_tel["errors"].is_array()) {
        for (const auto& ee : ep_tel["errors"]) errs.push_back(ee);
    }
    Json stage_tel = CustomStageSystem::Instance().SerializeSnapshotJson();
    if (stage_tel.contains("errors") && stage_tel["errors"].is_array()) {
        for (const auto& se : stage_tel["errors"]) errs.push_back(se);
    }

    return Json{
        {"version", "ark-custom-native-cpp-v2"},
        {"active", active_},
        {"cur_frame", cur_frame_},
        {"load_report", Json{
            {"injected_ranges", rep.injected_ranges},
            {"registered_custom_elements", manifest_.custom_elements.size()},
            {"stage_zones", manifest_.stage_mechanics.zones.size()},
            {"stage_links", manifest_.stage_mechanics.links.size()},
            {"stage_meters", manifest_.stage_mechanics.meters.size()},
            {"injected_buffs", rep.injected_buffs},
            {"patched_operators", rep.patched_operators},
            {"patched_tokens", rep.patched_tokens},
            {"patched_traps", rep.patched_traps},
            {"injected_enemies", rep.injected_enemies},
            {"synthesized_prototypes", rep.synthesized_prototypes},
            {"preloaded_assets", rep.preloaded_assets},
            {"errors", rep.errors},
        }},
        {"errors", std::move(errs)},
        {"operators", std::move(ops)},
        {"enemies", std::move(enemies)},
        {"script", std::move(script_tel)},
        {"ep_system", std::move(ep_tel)},
        {"stage", std::move(stage_tel)},
    };
}

}  // namespace ark::engine
