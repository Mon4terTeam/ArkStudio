#pragma once

#include "script_engine.h"

#include "il2cpp_helpers.h"
#include "native_bindings.h"

#ifdef _MSC_VER
#pragma warning(push, 0)
#endif
#include <quickjs.h>
#ifdef _MSC_VER
#pragma warning(pop)
#endif

#include <array>
#include <charconv>
#include <cmath>
#include <cstdint>
#include <exception>
#include <map>
#include <optional>
#include <string>
#include <string_view>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace ark::engine {

enum class ScriptEasingType : std::uint8_t {
    Linear = 0,
    EaseInQuad = 1,
    EaseOutQuad = 2,
    EaseInOutQuad = 3,
    EaseInCubic = 4,
    EaseOutCubic = 5,
    EaseInOutCubic = 6,
    EaseInQuart = 7,
    EaseOutQuart = 8,
};

struct EntityStaticMeta {
    std::string id;
    bool is_enemy = false;
    bool is_char = false;
    bool is_token = false;
    bool is_trap = false;
    bool is_trap_class = false;
    std::int32_t category = 1;
    std::int32_t profession = 0;
};

struct AbilityStaticMeta {
    std::string signal_id;
    std::int32_t category = 0;
    std::int32_t family_group = 0;
    std::int32_t purpose_mask = 0;
    std::int32_t apply_way = 0;
    bool ignore_palsy = false;
};

struct CustomTrajectory {
    enum class Kind : std::uint8_t { Orbit = 0, Rebound = 1, Boomerang = 2 };
    Kind kind = Kind::Orbit;

    double x = 0.0;
    double y = 0.0;
    double hit_radius = 0.0;
    std::int32_t hit_cooldown_ticks = 8;
    std::int32_t tick_count = 0;
    bool deal_damage = false;
    std::int32_t damage_type = 1;
    double atk_scale = 1.0;
    double raw_damage = 0.0;
    std::int32_t apply_way = 3;
    std::int32_t attack_type = 8;
    std::uint32_t source_uid = 0;
    std::int32_t target_side = 2;
    std::int32_t motion_mask = 3;
    bool respect_target_free = true;
    bool respect_invincible = false;
    std::unordered_map<std::uint32_t, std::int32_t> last_hit_tick;

    // Orbit parameters
    std::uint32_t center_uid = 0;
    std::uint32_t center_proj_uid = 0;
    bool stop_with_center = false;
    double center_x = 0.0;
    double center_y = 0.0;
    double radius = 1.0;
    double angle = 0.0;
    double angular_speed = 3.141592653589793;
    double radial_speed = 0.0;

    // Rebound parameters
    double vx = 0.0;
    double vy = 0.0;
    std::int32_t max_bounces = 5;
    std::int32_t bounce_count = 0;
    bool bounce_on_highland = true;
    bool bounce_on_bounds = true;
    bool bounce_on_unpassable = false;
    bool bounce_on_enemy = false;
    bool bounce_on_source = false;
    bool bounce_on_obstacle = false;
    std::vector<std::uint32_t> bounce_on_uids;
    double bounce_entity_radius = 0.45;
    bool left_source_clearance = true;
    std::unordered_map<std::uint32_t, std::int32_t> last_bounce_tick;
    bool stop_on_max_bounces = true;
    std::int32_t start_row = -1;
    std::int32_t start_col = -1;
    bool left_start_tile = true;
    double wall_radius = 0.20;
    double speed_scale_per_bounce = 1.0;

    // Boomerang parameters
    double origin_x = 0.0;
    double origin_y = 0.0;
    double dir_x = 1.0;
    double dir_y = 0.0;
    double speed = 4.0;
    double max_dist = 3.0;
    double traveled = 0.0;
    bool return_to_source = true;
    bool returning = false;
};

struct PursuitSpec {
    enum class Mode : std::uint8_t {
        TargetUid = 0,
        LowestHpAlly = 1,
        LowestHpRatioAlly = 2,
        HighestAtkAlly = 3,
        NearestEnemy = 4,
        NearestAlly = 5,
        Point = 6,
    };
    Mode mode = Mode::Point;
    std::uint32_t target_uid = 0;
    double target_x = 0.0;
    double target_y = 0.0;
    double speed_scale = 1.0;
    double stop_dist = 0.25;
    bool respect_passable = true;
    bool fallback_to_route_on_lost = false;
    bool respect_target_free = true;
    bool respect_taunt = false;
    bool prefer_unblocked = false;
    ScriptEasingType easing = ScriptEasingType::Linear;
    double duration_sec = 0.0;
    double min_speed_scale = 0.0;
    double max_speed_scale = 0.0;
    // 30Hz FixedUpdate deterministic glide runtime state
    bool started = false;
    std::int32_t elapsed_ticks = 0;
    double start_x = 0.0;
    double start_y = 0.0;
    double initial_dist = 0.0;
};

struct HeightAnimSpec {
    double start_height = 0.0;
    double target_height = 0.0;
    std::int32_t elapsed_ticks = 0;
    std::int32_t total_ticks = 1;
    ScriptEasingType easing = ScriptEasingType::Linear;
    bool use_global_pos = false;
};

struct ScaledProjectileRecord {
    float orig_scale[3] = {1.0f, 1.0f, 1.0f};
    bool has_gproj = false;
    float gproj_orig_scale[3] = {1.0f, 1.0f, 1.0f};
};

struct PendingLineEffect {
    il2cpp::ScopedRoot root;
    std::uint32_t instance_uid = 0;
    std::int32_t due_frame = 0;
};

struct ScriptEngine::Impl {
    struct StrViewHash {
        using is_transparent = void;
        std::size_t operator()(std::string_view sv) const noexcept {
            return std::hash<std::string_view>{}(sv);
        }
    };
    struct StrViewEq {
        using is_transparent = void;
        bool operator()(std::string_view a, std::string_view b) const noexcept { return a == b; }
    };

    BattleHookBus* bus = nullptr;
    il2cpp::Runtime* runtime = nullptr;

    JSRuntime* js_rt = nullptr;
    JSContext* ctx = nullptr;
    JSClassID mod_class_id = 0;
    JSClassID atk_class_id = 0;
    JSClassID ability_cast_class_id = 0;
    std::unordered_map<std::string, std::vector<JSValue>, StrViewHash, StrViewEq> listeners;

    bool active = false;
    bool in_attr_override = false;
    bool in_query_max_es = false;
    std::int32_t cur_frame = 0;

    // Fast-path filters so high-frequency hooks skip JS for unwatched entities
    std::unordered_map<il2cpp::Object*, std::uint32_t> watched_attrs;
    std::unordered_set<std::uint32_t> watched_blockers;

    // O(1) RAII GC-rooted live entity lookup & immutable metadata caches
    std::unordered_map<std::uint32_t, il2cpp::ScopedRoot> live_entity_roots;
    std::unordered_map<std::uint32_t, EntityStaticMeta> entity_meta_cache;
    std::unordered_map<std::uint32_t, AbilityStaticMeta> ability_meta_cache;

    // Ordered active projectiles tracked by UID (cleared on stop/reset)
    std::map<std::uint32_t, il2cpp::Object*> live_projectiles;

    // Pure-C++ hot-path registries (ZERO per-frame QuickJS boundary overhead!)
    std::unordered_map<std::uint32_t, CustomTrajectory> custom_trajectories;
    std::unordered_map<std::uint32_t, ScaledProjectileRecord> scaled_projectiles;
    std::unordered_map<std::uint32_t, PursuitSpec> pursuits;
    std::map<std::uint32_t, HeightAnimSpec> height_anims;
    std::unordered_map<std::uint32_t, double> current_height_offset;
    std::vector<PendingLineEffect> pending_line_effects;

    // Script-emitted telemetry
    std::vector<std::string> loaded_scripts;
    std::map<std::string, double> metrics;
    std::vector<nlohmann::json> events;
    std::vector<std::string> logs;
    std::vector<std::string> errors;

    JSValue WrapModifier(Modifier* mod) const {
        if (!mod) return JS_NULL;
        JSValue obj = JS_NewObjectClass(ctx, static_cast<int>(mod_class_id));
        JS_SetOpaque(obj, mod);
        return obj;
    }

    JSValue WrapAttackInfo(AttackInfo* info) const {
        if (!info) return JS_NULL;
        JSValue obj = JS_NewObjectClass(ctx, static_cast<int>(atk_class_id));
        JS_SetOpaque(obj, info);
        return obj;
    }

    JSValue WrapAbilityCast(AbilitySpellStartContext* cast) const {
        if (!cast) return JS_NULL;
        JSValue obj = JS_NewObjectClass(ctx, static_cast<int>(ability_cast_class_id));
        JS_SetOpaque(obj, cast);
        return obj;
    }

    bool HasListeners(std::string_view ev) const noexcept {
        const auto it = listeners.find(ev);
        return it != listeners.end() && !it->second.empty();
    }

    template <typename Fn>
    void ForEachListener(std::string_view ev, Fn&& fn) const {
        const auto it = listeners.find(ev);
        if (it == listeners.end() || it->second.empty()) return;
        const auto& vec = it->second;
        if (vec.size() <= 8) {
            std::array<JSValue, 8> stack_copy{};
            const std::size_t n = vec.size();
            for (std::size_t i = 0; i < n; ++i) stack_copy[i] = vec[i];
            for (std::size_t i = 0; i < n; ++i) {
                if (!fn(stack_copy[i])) break;
            }
            return;
        }
        const auto heap_copy = vec;
        for (JSValue cb : heap_copy) {
            if (!fn(cb)) break;
        }
    }

    void SyncHotHookFlags() const noexcept;
    void RecordError(std::string_view tag, std::string_view message);
    void CaptureJsException(std::string_view tag);
    void RememberLiveEntity(il2cpp::Runtime& rt, il2cpp::Object* ent);
    il2cpp::Object* LookupCachedLiveEntity(il2cpp::Runtime& rt, std::uint32_t uid);
    const EntityStaticMeta& GetOrCacheEntityMeta(il2cpp::Runtime& rt, il2cpp::Object* ent,
                                                 std::uint32_t uid);
    void RegisterStageCallbacks();
    void FlushExpiredLineEffects();
    void StepHeightAnims();
    void DispatchCheckBuildable(il2cpp::Object* tile, il2cpp::Object* char_data,
                                bool spawn_manually, std::string_view phase,
                                std::optional<bool>& out_allow, bool& out_overlap);
};

// All QuickJS-NG `ark.*` API entrypoints (referenced by `ark_script_api.inl`).
struct ScriptApi {
    static ScriptEngine* Eng(JSContext* ctx) noexcept {
        return static_cast<ScriptEngine*>(JS_GetContextOpaque(ctx));
    }
    static ScriptEngine::Impl* ImplOf(JSContext* ctx) noexcept {
        auto* eng = Eng(ctx);
        return eng ? eng->impl_.get() : nullptr;
    }

    // Core VM, RNG & Telemetry (`script_engine.cpp`)
    static JSValue On(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue Frame(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue Random(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue Dice(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue IncMetric(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SetMetric(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue PushEvent(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue Log(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);

    // Combat, Entities, Buffs, EP & Watchers (`script_api_combat.cpp`)
    static JSValue GetEntity(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue ListUnits(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv, int magic);
    static JSValue GetBlockedEnemies(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue GetBlocker(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue WatchAttributes(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue WatchBlock(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue HasBuff(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue AddBuff(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue RemoveBuff(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SetHp(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SetEs(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SetMaxEsRatio(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SetMotionMode(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue ResetMotionMode(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue FinishEntity(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue TriggerEnemySkill(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue DealDamage(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue DealRawDamage(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue DealElementDamage(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue RegisterElement(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SetIndependentEpBars(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue DealCustomElementDamage(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue DealElementHeal(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue ReduceEpBreakCooldown(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue GetEpState(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue IsInElementBreak(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue Heal(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue ModifySp(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue KnockBack(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SwitchSide(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SetEnemyBlockMask(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SwitchCategory(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue GetFieldNumber(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SetFieldNumber(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue GetFieldString(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);

    // World: Spawners, Projectiles, Effects, Map/Tile & Deck/Cost (`script_api_world.cpp`)
    static JSValue ListProjectiles(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue GetProjectile(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SpawnToken(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SpawnStaticProjectile(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SpawnProjectile(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SpawnEffect(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SpawnLineEffect(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue PlayAnim(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue ReplaceAnim(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SetProjectileLifeTime(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue StopProjectile(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue GetMapSize(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue GetTileInfo(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue GetTilePolluteInfo(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue RewriteTile(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue RestoreTile(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue UpdateMapRoutes(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue GetTileSlotCount(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue GetTileUnits(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SpawnEnemy(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue GetCost(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue GetMaxCost(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue GetMinCost(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue GetCostTimerPeriod(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue ModifyCost(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SetMinCost(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SetMaxCost(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue AddCostTimerModifier(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue RemoveCostTimerModifier(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue OverrideRawCosts(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue ClearRawCostOverride(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SortDeck(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue MoveCardToIndex(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue ListDeckCards(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue HideCard(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue ForceRechargeCard(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue GetCardInfo(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue RechargeCard(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue GetRemainingDeployCnt(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);

    // Stage Mechanics, Kinematics Registration & 2D Geometry (`script_api_stage.cpp`)
    static JSValue SetProjectileTrajectory(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue ClearProjectileTrajectory(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue SetUnitPursuit(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue ClearUnitPursuit(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue AnimateHeight(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue GetHeightOffset(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue StageCreateZone(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue StageRemoveZone(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue StageSetZoneActive(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue StageGetZone(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue StageGetZonesAt(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue StageUnitsInZone(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue StageLinkZones(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue StageUnlinkZones(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue StageGetLinks(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue StageSchedule(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue StageCancelScheduled(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue StageCreateMeter(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue StageSetMeter(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue StageAddMeter(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue StageGetMeter(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue StageRunTagged(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue StageEmitEvent(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue Dist(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue PointToSegmentDist(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
    static JSValue PointInPolygon(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv);
};

namespace script_internal {

// Convert C++ exceptions cleanly into QuickJS InternalError exceptions (preserving JS stack traces).
template <typename Fn>
inline JSValue CatchToJsException(JSContext* ctx, Fn&& fn) noexcept {
    try {
        return fn();
    } catch (const std::exception& e) {
        return JS_ThrowInternalError(ctx, "%s", e.what());
    }
}

struct ScopedJsValue final {
    JSContext* ctx = nullptr;
    JSValue val = JS_UNDEFINED;

    ScopedJsValue(JSContext* c, JSValue v) noexcept : ctx(c), val(v) {}
    ~ScopedJsValue() noexcept {
        if (ctx) JS_FreeValue(ctx, val);
    }
    ScopedJsValue(const ScopedJsValue&) = delete;
    ScopedJsValue& operator=(const ScopedJsValue&) = delete;

    JSValue Release() noexcept {
        ctx = nullptr;
        return std::exchange(val, JS_UNDEFINED);
    }
};

struct ScopedJsProps final {
    JSContext* ctx = nullptr;
    JSPropertyEnum* props = nullptr;
    std::uint32_t count = 0;

    ScopedJsProps() noexcept = default;
    ~ScopedJsProps() noexcept {
        if (ctx && props) {
            for (std::uint32_t i = 0; i < count; ++i) {
                JS_FreeAtom(ctx, props[i].atom);
            }
            js_free(ctx, props);
        }
    }
    ScopedJsProps(const ScopedJsProps&) = delete;
    ScopedJsProps& operator=(const ScopedJsProps&) = delete;

    bool Acquire(JSContext* c, JSValueConst obj, int flags = JS_GPN_STRING_MASK | JS_GPN_ENUM_ONLY) noexcept {
        ctx = c;
        return JS_GetOwnPropertyNames(c, &props, &count, obj, flags) == 0;
    }
};

struct ScopedOpaqueGuard final {
    JSValue obj;
    explicit ScopedOpaqueGuard(JSValue v) noexcept : obj(v) {}
    ~ScopedOpaqueGuard() noexcept {
        if (JS_IsObject(obj)) JS_SetOpaque(obj, nullptr);
    }
    ScopedOpaqueGuard(const ScopedOpaqueGuard&) = delete;
    ScopedOpaqueGuard& operator=(const ScopedOpaqueGuard&) = delete;
};

inline bool IsClassOrSub(il2cpp::Runtime& rt, il2cpp::Object* obj,
                         std::string_view ns, std::string_view name) {
    if (!obj) return false;
    auto* target = rt.TryFindClass(ns, name);
    if (!target) return false;
    auto* cur = rt.GetObjectClass(obj);
    return cur && rt.IsAssignable(target, cur);
}

inline std::int32_t TryReadSide(il2cpp::Runtime& rt, il2cpp::Object* obj, std::int32_t fallback) {
    if (!obj) return fallback;
    if (!rt.HasField(rt.GetObjectClass(obj), "<side>k__BackingField")) return fallback;
    return rt.GetField<std::int32_t>(obj, "<side>k__BackingField");
}

inline std::int32_t TryReadMotionMode(il2cpp::Runtime& rt, il2cpp::Object* obj,
                                      std::int32_t fallback = 0) {
    if (!obj) return fallback;
    if (!rt.HasField(rt.GetObjectClass(obj), "m_changeableMotionMode")) return fallback;
    return rt.GetField<std::int32_t>(obj, "m_changeableMotionMode");
}

inline std::string JsToString(JSContext* ctx, JSValueConst val) {
    const char* s = JS_ToCString(ctx, val);
    if (!s) return {};
    std::string out(s);
    JS_FreeCString(ctx, s);
    return out;
}

inline double JsToDouble(JSContext* ctx, JSValueConst val, double fallback = 0.0) {
    double d = fallback;
    if (JS_ToFloat64(ctx, &d, val) != 0 || !std::isfinite(d)) return fallback;
    return d;
}

inline std::int32_t JsToInt32(JSContext* ctx, JSValueConst val, std::int32_t fallback = 0) {
    std::int32_t i = fallback;
    if (JS_ToInt32(ctx, &i, val) != 0) return fallback;
    return i;
}

inline std::uint32_t JsExtractUid(JSContext* ctx, JSValueConst val) {
    if (JS_IsNumber(val)) {
        std::uint32_t u = 0;
        if (JS_ToUint32(ctx, &u, val) == 0) return u;
        return 0;
    }
    if (JS_IsObject(val)) {
        JSValue uv = JS_GetPropertyStr(ctx, val, "uid");
        std::uint32_t u = 0;
        if (JS_IsNumber(uv)) JS_ToUint32(ctx, &u, uv);
        JS_FreeValue(ctx, uv);
        return u;
    }
    return 0;
}

inline bool JsReadBoolProp(JSContext* ctx, JSValueConst obj, const char* prop, bool def) {
    JSValue v = JS_GetPropertyStr(ctx, obj, prop);
    const bool r = JS_IsBool(v) ? (JS_ToBool(ctx, v) > 0) : def;
    JS_FreeValue(ctx, v);
    return r;
}

inline std::int32_t JsReadIntProp(JSContext* ctx, JSValueConst obj, const char* prop,
                                  std::int32_t def) {
    JSValue v = JS_GetPropertyStr(ctx, obj, prop);
    const std::int32_t r = JS_IsNumber(v) ? JsToInt32(ctx, v, def) : def;
    JS_FreeValue(ctx, v);
    return r;
}

inline double JsReadNumProp(JSContext* ctx, JSValueConst obj, const char* prop, double def) {
    JSValue v = JS_GetPropertyStr(ctx, obj, prop);
    const double r = JS_IsNumber(v) ? JsToDouble(ctx, v, def) : def;
    JS_FreeValue(ctx, v);
    return r;
}

inline std::uint32_t JsReadUidProp(JSContext* ctx, JSValueConst obj, const char* prop,
                                   std::uint32_t def) {
    JSValue v = JS_GetPropertyStr(ctx, obj, prop);
    const std::uint32_t r =
        (JS_IsNumber(v) || (JS_IsObject(v) && !JS_IsNull(v))) ? JsExtractUid(ctx, v) : def;
    JS_FreeValue(ctx, v);
    return r;
}

inline std::int32_t TileCoordFromPos(double v) noexcept {
    return static_cast<std::int32_t>(std::floor(v + 0.5));
}

inline bool ParseUintStrict(std::string_view s, std::uint32_t& out) noexcept {
    if (s.empty()) return false;
    std::uint32_t val = 0;
    const auto [ptr, ec] = std::from_chars(s.data(), s.data() + s.size(), val);
    if (ec != std::errc{} || ptr != s.data() + s.size()) return false;
    out = val;
    return true;
}

// Shared helpers defined in `script_engine.cpp`
nlohmann::json JsValueToJson(JSContext* ctx, JSValueConst val, int depth = 0);
il2cpp::Object* FindLiveEntityByUid(ScriptEngine::Impl& impl, il2cpp::Runtime& rt,
                                    std::uint32_t target_uid);
il2cpp::Object* FindLiveEntityById(il2cpp::Runtime& rt, std::string_view id_str);
il2cpp::Object* JsResolveEntity(JSContext* ctx, ScriptEngine::Impl& impl, il2cpp::Runtime& rt,
                                JSValueConst val);
il2cpp::Object* BuildBlackboardFromJs(JSContext* ctx, il2cpp::Runtime& rt, JSValueConst bb_obj);
JSValue MakeEntitySnapshotJs(JSContext* ctx, ScriptEngine::Impl& impl, il2cpp::Runtime& rt,
                             il2cpp::Object* ent);
JSValue MakeProjectileSnapshotJs(JSContext* ctx, il2cpp::Runtime& rt, il2cpp::Object* proj);
bool ReadMapSize(il2cpp::Runtime& rt, il2cpp::Object* map,
                 std::int32_t& out_w, std::int32_t& out_h);
bool IsHighlandTile(il2cpp::Runtime& rt, il2cpp::Object* map, std::int32_t w, std::int32_t h,
                    std::int32_t row, std::int32_t col);
bool IsUnpassableTile(il2cpp::Runtime& rt, il2cpp::Object* map, std::int32_t w, std::int32_t h,
                      std::int32_t row, std::int32_t col);

// Combat helper defined in `script_api_combat.cpp`
double DealDamageNative(il2cpp::Runtime& rt, BattleHookBus& bus, il2cpp::Object* src,
                        il2cpp::Object* tgt, std::int32_t dmg_type, double atk_scale,
                        double raw_damage, std::int32_t apply_way, std::int32_t attack_type);

// Kinematics & easing helpers defined in `script_kinematics.cpp`
bool ParseEasingType(std::string_view name, ScriptEasingType& out) noexcept;
double EvalEasing(ScriptEasingType easing, double t_raw) noexcept;
double EvalSpeedCurve(ScriptEasingType easing, double u_raw) noexcept;
bool ApplyUnitGraphicHeightOffset(il2cpp::Runtime& rt, il2cpp::Object* unit, double height_offset,
                                  bool use_global_pos);
std::optional<double> ReadLiveUnitGraphicHeightOffset(il2cpp::Runtime& rt, il2cpp::Object* unit);

}  // namespace script_internal

}  // namespace ark::engine
