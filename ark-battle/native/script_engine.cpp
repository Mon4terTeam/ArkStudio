#include "script_engine_internal.h"

#include "custom_ep_system.h"
#include "custom_stage_system.h"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <stdexcept>

namespace ark::engine {

using il2cpp::Object;
using il2cpp::Runtime;
using Json = nlohmann::json;
using namespace script_internal;

// ============================================================================
// Shared Internal Helpers (declared in script_engine_internal.h)
// ============================================================================

namespace script_internal {

Json JsValueToJson(JSContext* ctx, JSValueConst val, int depth) {
    if (depth > 8) return nullptr;
    if (JS_IsNull(val) || JS_IsUndefined(val)) return nullptr;
    if (JS_IsBool(val)) return JS_ToBool(ctx, val) != 0;
    if (JS_IsNumber(val)) {
        double d = 0.0;
        JS_ToFloat64(ctx, &d, val);
        return std::isfinite(d) ? Json(d) : Json(0.0);
    }
    if (JS_IsString(val)) return JsToString(ctx, val);
    if (JS_IsArray(val)) {
        Json arr = Json::array();
        JSValue len_v = JS_GetPropertyStr(ctx, val, "length");
        std::uint32_t len = 0;
        JS_ToUint32(ctx, &len, len_v);
        JS_FreeValue(ctx, len_v);
        for (std::uint32_t i = 0; i < len && i < 256; ++i) {
            ScopedJsValue item(ctx, JS_GetPropertyUint32(ctx, val, i));
            arr.push_back(JsValueToJson(ctx, item.val, depth + 1));
        }
        return arr;
    }
    if (JS_IsObject(val)) {
        Json obj = Json::object();
        ScopedJsProps props;
        if (props.Acquire(ctx, val)) {
            for (std::uint32_t i = 0; i < props.count && i < 128; ++i) {
                const char* k = JS_AtomToCString(ctx, props.props[i].atom);
                if (k) {
                    ScopedJsValue pv(ctx, JS_GetProperty(ctx, val, props.props[i].atom));
                    obj[k] = JsValueToJson(ctx, pv.val, depth + 1);
                    JS_FreeCString(ctx, k);
                }
            }
        }
        return obj;
    }
    return nullptr;
}

template <typename Pred>
Object* FindInUnitManager(Runtime& rt, Pred&& pred) {
    Object* bc = GetBattleController(rt);
    if (!bc) return nullptr;
    const auto* get_um = rt.TryFindMethod(bc, "get_unitManager", 0);
    Object* um = get_um ? rt.Call(bc, get_um) : nullptr;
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
            Object* item = rt.Call(list, "get_Item", a);
            if (item && pred(item)) return item;
        }
    }
    return nullptr;
}

Object* FindLiveEntityByUid(ScriptEngine::Impl& impl, Runtime& rt, std::uint32_t target_uid) {
    if (target_uid == 0) return nullptr;
    if (Object* cached = impl.LookupCachedLiveEntity(rt, target_uid)) {
        return cached;
    }
    return FindInUnitManager(rt, [&](Object* item) {
        if (ReadUid(rt, item) != target_uid) return false;
        if (IsEntityAlive(rt, item)) impl.RememberLiveEntity(rt, item);
        return true;
    });
}

Object* FindLiveEntityById(Runtime& rt, std::string_view id_str) {
    if (id_str.empty()) return nullptr;
    return FindInUnitManager(rt, [&](Object* item) {
        if (!IsEntityAlive(rt, item)) return false;
        const auto* get_id = rt.TryFindMethod(item, "get_id", 0);
        return get_id && ReadStrOr(rt, rt.Call(item, get_id)) == id_str;
    });
}

Object* JsResolveEntity(JSContext* ctx, ScriptEngine::Impl& impl, Runtime& rt, JSValueConst val) {
    if (JS_IsString(val)) {
        return FindLiveEntityById(rt, JsToString(ctx, val));
    }
    const std::uint32_t uid = JsExtractUid(ctx, val);
    if (uid != 0) return FindLiveEntityByUid(impl, rt, uid);
    return nullptr;
}

Object* BuildBlackboardFromJs(JSContext* ctx, Runtime& rt, JSValueConst bb_obj) {
    if (!JS_IsObject(bb_obj) || JS_IsNull(bb_obj)) return nullptr;
    Object* bb = rt.New(rt.FindClass("Torappu", "Blackboard"), true);
    auto* dp_cls = rt.FindClass("Torappu", "Blackboard+DataPair");
    const auto* dp_ctor = rt.FindBoundMethod(native::MethodId::ConstructBlackboardFloat);
    const auto* assign_float = rt.FindBoundMethod(native::MethodId::AssignBlackboardFloat);
    ScopedJsProps props;
    if (props.Acquire(ctx, bb_obj)) {
        for (std::uint32_t i = 0; i < props.count; ++i) {
            const char* k = JS_AtomToCString(ctx, props.props[i].atom);
            if (!k) continue;
            std::string key_copy(k);
            JS_FreeCString(ctx, k);
            ScopedJsValue pv(ctx, JS_GetProperty(ctx, bb_obj, props.props[i].atom));
            if (JS_IsNumber(pv.val)) {
                float fv = static_cast<float>(JsToDouble(ctx, pv.val));
                std::array<void*, 2> a{rt.NewString(key_copy), &fv};
                rt.Call(bb, assign_float, a);
            } else if (JS_IsBool(pv.val)) {
                float fv = (JS_ToBool(ctx, pv.val) > 0) ? 1.0f : 0.0f;
                std::array<void*, 2> a{rt.NewString(key_copy), &fv};
                rt.Call(bb, assign_float, a);
            } else if (JS_IsString(pv.val)) {
                const std::string sv = JsToString(ctx, pv.val);
                Object* pair = rt.New(dp_cls, false);
                float fv = 0.0f;
                std::array<void*, 2> cargs{rt.NewString(key_copy), &fv};
                rt.Call(pair, dp_ctor, cargs);
                SetStr(rt, pair, "valueStr", sv);
                std::array<void*, 1> add_args{rt.Unbox(pair)};
                rt.Call(bb, "Add", add_args);
            }
        }
    }
    return bb;
}

JSValue MakeEntitySnapshotJs(JSContext* ctx, ScriptEngine::Impl& impl, Runtime& rt, Object* ent) {
    if (!ent) return JS_NULL;

    ScopedJsValue o(ctx, JS_NewObject(ctx));
    const std::uint32_t uid = ReadUid(rt, ent);
    const auto& meta = impl.GetOrCacheEntityMeta(rt, ent, uid);
    const bool alive = IsEntityAlive(rt, ent);
    const std::int32_t side = TryReadSide(rt, ent, meta.is_enemy ? 2 : 1);
    const bool is_ally_mover = meta.is_enemy && (side == 1);

    JS_SetPropertyStr(ctx, o.val, "uid", JS_NewUint32(ctx, uid));
    JS_SetPropertyStr(ctx, o.val, "id", JS_NewStringLen(ctx, meta.id.data(), meta.id.size()));
    JS_SetPropertyStr(ctx, o.val, "alive", JS_NewBool(ctx, alive ? 1 : 0));
    JS_SetPropertyStr(ctx, o.val, "isEnemy", JS_NewBool(ctx, meta.is_enemy ? 1 : 0));
    JS_SetPropertyStr(ctx, o.val, "isChar", JS_NewBool(ctx, meta.is_char ? 1 : 0));
    JS_SetPropertyStr(ctx, o.val, "isToken", JS_NewBool(ctx, meta.is_token ? 1 : 0));
    JS_SetPropertyStr(ctx, o.val, "isTrap", JS_NewBool(ctx, meta.is_trap ? 1 : 0));
    JS_SetPropertyStr(ctx, o.val, "isTrapClass", JS_NewBool(ctx, meta.is_trap_class ? 1 : 0));
    JS_SetPropertyStr(ctx, o.val, "category", JS_NewInt32(ctx, meta.category));
    JS_SetPropertyStr(ctx, o.val, "profession", JS_NewInt32(ctx, meta.profession));
    JS_SetPropertyStr(ctx, o.val, "isAllyMover", JS_NewBool(ctx, is_ally_mover ? 1 : 0));
    JS_SetPropertyStr(ctx, o.val, "side", JS_NewInt32(ctx, side));

    if (IsClassOrSub(rt, ent, "Torappu.Battle", "Entity")) {
        auto* cls = rt.GetObjectClass(ent);
        const bool has_attrs = rt.HasField(cls, "m_attributes") &&
                               (rt.GetField<Object*>(ent, "m_attributes") != nullptr);
        JS_SetPropertyStr(ctx, o.val, "hp", JS_NewFloat64(ctx, rt.GetField<FP>(ent, "m_hp").AsDouble()));
        JS_SetPropertyStr(ctx, o.val, "es", JS_NewFloat64(ctx, rt.GetField<FP>(ent, "m_es").AsDouble()));
        if (has_attrs) {
            JS_SetPropertyStr(ctx, o.val, "maxEs", JS_NewFloat64(ctx, UnboxOr<FP>(rt, rt.Call(ent, "get_maxEs"), FP::Zero()).AsDouble()));
            JS_SetPropertyStr(ctx, o.val, "maxHp", JS_NewFloat64(ctx, UnboxOr<FP>(rt, rt.Call(ent, "get_maxHp"), FP::Zero()).AsDouble()));
            JS_SetPropertyStr(ctx, o.val, "atk", JS_NewFloat64(ctx, UnboxOr<FP>(rt, rt.Call(ent, "get_atk"), FP::Zero()).AsDouble()));
            JS_SetPropertyStr(ctx, o.val, "def", JS_NewFloat64(ctx, UnboxOr<FP>(rt, rt.Call(ent, "get_def"), FP::Zero()).AsDouble()));
            JS_SetPropertyStr(ctx, o.val, "mr", JS_NewFloat64(ctx, UnboxOr<FP>(rt, rt.Call(ent, "get_magicResistance"), FP::Zero()).AsDouble()));
            JS_SetPropertyStr(ctx, o.val, "epRes", JS_NewFloat64(ctx, UnboxOr<FP>(rt, rt.Call(ent, "get_epResistance"), FP::Zero()).AsDouble()));
            JS_SetPropertyStr(ctx, o.val, "epDmgRes", JS_NewFloat64(ctx, UnboxOr<FP>(rt, rt.Call(ent, "get_epDamageResistance"), FP::Zero()).AsDouble()));
            JS_SetPropertyStr(ctx, o.val, "aspd", JS_NewFloat64(ctx, UnboxOr<FP>(rt, rt.Call(ent, "get_attackSpeed"), FP::Zero()).AsDouble()));
            JS_SetPropertyStr(ctx, o.val, "blockCnt", JS_NewInt32(ctx, UnboxOr<std::int32_t>(rt, rt.Call(ent, "get_blockCnt"), 0)));
        }
        JS_SetPropertyStr(ctx, o.val, "sp", JS_NewFloat64(ctx, UnboxOr<FP>(rt, rt.Call(ent, "get_sp"), FP::Zero()).AsDouble()));

        std::int32_t blocked_cnt = 0;
        if (const auto* get_bl = rt.TryFindMethod(ent, "get_blockedEnemies", 0)) {
            if (Object* bl = rt.Call(ent, get_bl)) {
                blocked_cnt = UnboxOr<std::int32_t>(rt, rt.Call(bl, "get_Count"), 0);
            }
        }
        JS_SetPropertyStr(ctx, o.val, "blockedCount", JS_NewInt32(ctx, blocked_cnt));

        const auto pos = UnboxOr<native::Vector2>(rt, rt.Call(ent, "get_mapPosition"), {});
        JS_SetPropertyStr(ctx, o.val, "x", JS_NewFloat64(ctx, static_cast<double>(pos.x)));
        JS_SetPropertyStr(ctx, o.val, "y", JS_NewFloat64(ctx, static_cast<double>(pos.y)));
        const auto gp = UnboxOr<native::GridPosition>(rt, rt.Call(ent, "get_gridPosition"), {});
        JS_SetPropertyStr(ctx, o.val, "row", JS_NewInt32(ctx, gp.row));
        JS_SetPropertyStr(ctx, o.val, "col", JS_NewInt32(ctx, gp.col));
        JS_SetPropertyStr(ctx, o.val, "motionMode", JS_NewInt32(ctx, TryReadMotionMode(rt, ent, 0)));
        JS_SetPropertyStr(ctx, o.val, "isTargetFree", JS_NewBool(ctx, UnboxOr<bool>(rt, rt.Call(ent, "get_isTargetFree"), false) ? 1 : 0));
        JS_SetPropertyStr(ctx, o.val, "isHealFree", JS_NewBool(ctx, UnboxOr<bool>(rt, rt.Call(ent, "get_isHealFree"), false) ? 1 : 0));
        JS_SetPropertyStr(ctx, o.val, "isInvincible", JS_NewBool(ctx, UnboxOr<bool>(rt, rt.Call(ent, "get_isInvincible"), false) ? 1 : 0));
    }

    if (meta.is_char) {
        if (const auto* m_skill = rt.TryFindMethod(ent, "get_isInSkillState", 0)) {
            JS_SetPropertyStr(ctx, o.val, "inSkill", JS_NewBool(ctx, UnboxOr<bool>(rt, rt.Call(ent, m_skill), false) ? 1 : 0));
        }
        if (const auto* m_occ = rt.TryFindMethod(ent, "get_occupiedRemainingCharacterCnt", 0)) {
            JS_SetPropertyStr(ctx, o.val, "occupyDeployCnt", JS_NewBool(ctx, UnboxOr<bool>(rt, rt.Call(ent, m_occ), false) ? 1 : 0));
        }
        if (const auto* m_host = rt.TryFindMethod(ent, "FetchHost", 0)) {
            Object* host = rt.Call(ent, m_host);
            JS_SetPropertyStr(ctx, o.val, "hostUid", JS_NewUint32(ctx, (host && host != ent) ? ReadUid(rt, host) : 0));
        }
    }
    return o.Release();
}

JSValue MakeProjectileSnapshotJs(JSContext* ctx, Runtime& rt, Object* proj) {
    if (!proj) return JS_NULL;
    ScopedJsValue o(ctx, JS_NewObject(ctx));
    auto* cls = rt.GetObjectClass(proj);
    JS_SetPropertyStr(ctx, o.val, "uid", JS_NewUint32(ctx, ReadUid(rt, proj)));

    std::string key;
    if (rt.HasField(cls, "<key>k__BackingField")) {
        key = ReadStrOr(rt, rt.GetField<Object*>(proj, "<key>k__BackingField"));
    }
    JS_SetPropertyStr(ctx, o.val, "key", JS_NewStringLen(ctx, key.data(), key.size()));

    if (rt.HasField(cls, "m_source")) {
        const auto src = rt.GetField<ObjectPtr>(proj, "m_source");
        JS_SetPropertyStr(ctx, o.val, "sourceUid", JS_NewUint32(ctx, src.obj ? ReadUid(rt, src.obj) : 0));
    }
    if (const auto* m_pos = rt.TryFindMethod(proj, "get_mapPosition", 0)) {
        const auto pos = UnboxOr<native::Vector2>(rt, rt.Call(proj, m_pos), {});
        JS_SetPropertyStr(ctx, o.val, "x", JS_NewFloat64(ctx, static_cast<double>(pos.x)));
        JS_SetPropertyStr(ctx, o.val, "y", JS_NewFloat64(ctx, static_cast<double>(pos.y)));
    }
    if (const auto* m_time = rt.TryFindMethod(proj, "get_currentTime", 0)) {
        JS_SetPropertyStr(ctx, o.val, "currentTime",
                          JS_NewFloat64(ctx, UnboxOr<FP>(rt, rt.Call(proj, m_time), FP::Zero()).AsDouble()));
    }
    if (rt.HasField(cls, "m_lifeTime")) {
        JS_SetPropertyStr(ctx, o.val, "lifeTime", JS_NewFloat64(ctx, rt.GetField<FP>(proj, "m_lifeTime").AsDouble()));
    }
    if (rt.HasField(cls, "m_isStopped")) {
        JS_SetPropertyStr(ctx, o.val, "isStopped", JS_NewBool(ctx, rt.GetField<bool>(proj, "m_isStopped") ? 1 : 0));
    }
    return o.Release();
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

bool IsHighlandTile(Runtime& rt, Object* map, std::int32_t w, std::int32_t h,
                    std::int32_t row, std::int32_t col) {
    if (!map || row < 0 || row >= h || col < 0 || col >= w) return false;
    std::int32_t r = row;
    std::int32_t c = col;
    std::array<void*, 2> args{&r, &c};
    Object* tile = rt.Call(map, rt.FindBoundMethod(native::MethodId::MapGetTile), args);
    if (!tile) return false;
    const std::int32_t ht = UnboxOr<std::int32_t>(rt, rt.Call(tile, "get_heightType"), 0);
    return ht == 1;
}

bool IsUnpassableTile(Runtime& rt, Object* map, std::int32_t w, std::int32_t h,
                      std::int32_t row, std::int32_t col) {
    if (!map || row < 0 || row >= h || col < 0 || col >= w) return false;
    std::int32_t r = row;
    std::int32_t c = col;
    std::array<void*, 2> args{&r, &c};
    Object* tile = rt.Call(map, rt.FindBoundMethod(native::MethodId::MapGetTile), args);
    if (!tile) return false;
    const std::int32_t pm = UnboxOr<std::int32_t>(rt, rt.Call(tile, "get_passableMask"), 3);
    return (pm & 1) == 0;
}

}  // namespace script_internal

// ============================================================================
// QuickJS Native Proxies (Modifier / AttackInfo / AbilityCastEvent)
// ============================================================================

namespace {

JSValue ModGetProp(JSContext* ctx, JSValueConst this_val, int /*argc*/, JSValueConst* /*argv*/, int magic) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* mod = static_cast<Modifier*>(JS_GetOpaque(this_val, JS_GetClassID(this_val)));
        if (!mod) return JS_ThrowTypeError(ctx, "Modifier proxy expired outside hook callback");
        switch (magic) {
        case 0: return JS_NewFloat64(ctx, mod->m_value.AsDouble());
        case 1: return JS_NewFloat64(ctx, mod->origin_value.AsDouble());
        case 2: return JS_NewFloat64(ctx, mod->origin_atk.AsDouble());
        case 3: return JS_NewInt32(ctx, mod->damage_type);
        case 4: return JS_NewInt32(ctx, mod->delta_type);
        case 5: return JS_NewInt32(ctx, mod->target_type);
        case 6: return JS_NewInt32(ctx, mod->element_type);
        case 7: return JS_NewInt32(ctx, mod->attack_type);
        case 8: return JS_NewInt32(ctx, mod->apply_way);
        case 9: return JS_NewInt32(ctx, mod->cancel_reason);
        case 10: return JS_NewInt32(ctx, mod->shared_flag_mask);
        case 11: return JS_NewBool(ctx, mod->IsCancelled() ? 1 : 0);
        case 12: return JS_NewBool(ctx, mod->IsDamage() ? 1 : 0);
        case 13: return JS_NewBool(ctx, mod->IsHeal() ? 1 : 0);
        case 14: {
            auto* rt = BattleHookBus::Instance().Runtime();
            return JS_NewUint32(ctx, (rt && mod->m_source.obj) ? ReadUid(*rt, mod->m_source.obj) : 0);
        }
        case 15: {
            auto* rt = BattleHookBus::Instance().Runtime();
            return JS_NewUint32(ctx, (rt && mod->m_target.obj) ? ReadUid(*rt, mod->m_target.obj) : 0);
        }
        case 16: {
            auto* impl = ScriptApi::ImplOf(ctx);
            if (!impl || !impl->runtime || !mod->m_source.obj) return JS_NewString(ctx, "");
            const std::uint32_t suid = ReadUid(*impl->runtime, mod->m_source.obj);
            const auto& meta = impl->GetOrCacheEntityMeta(*impl->runtime, mod->m_source.obj, suid);
            return JS_NewStringLen(ctx, meta.id.data(), meta.id.size());
        }
        case 17: return JS_NewFloat64(ctx, mod->real_delta.AsDouble());
        case 18: return JS_NewBool(ctx, mod->IsElementDamage() ? 1 : 0);
        case 19: return JS_NewBool(ctx, mod->IsElementHeal() ? 1 : 0);
        case 20: return JS_NewBool(ctx, mod->IsSkippedEvent() ? 1 : 0);
        default: return JS_UNDEFINED;
        }
    });
}

JSValue ModSetProp(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv, int magic) {
    if (argc < 1) return JS_UNDEFINED;
    JSValueConst val = argv[0];
    auto* mod = static_cast<Modifier*>(JS_GetOpaque(this_val, JS_GetClassID(this_val)));
    if (!mod) return JS_ThrowTypeError(ctx, "Modifier proxy expired outside hook callback");
    switch (magic) {
    case 0: mod->m_value = FP::FromDouble(JsToDouble(ctx, val)); break;
    case 1: mod->origin_value = FP::FromDouble(JsToDouble(ctx, val)); break;
    case 2: mod->origin_atk = FP::FromDouble(JsToDouble(ctx, val)); break;
    case 3: mod->damage_type = JsToInt32(ctx, val); break;
    case 4: mod->delta_type = JsToInt32(ctx, val); break;
    case 5: mod->target_type = JsToInt32(ctx, val); break;
    case 6: mod->element_type = JsToInt32(ctx, val); break;
    case 7: mod->attack_type = JsToInt32(ctx, val); break;
    case 8: mod->apply_way = JsToInt32(ctx, val); break;
    case 9: mod->cancel_reason = JsToInt32(ctx, val); break;
    case 10: mod->shared_flag_mask = JsToInt32(ctx, val); break;
    default: break;
    }
    return JS_UNDEFINED;
}

JSValue ModCancelFn(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv) {
    auto* mod = static_cast<Modifier*>(JS_GetOpaque(this_val, JS_GetClassID(this_val)));
    if (!mod) return JS_ThrowTypeError(ctx, "Modifier proxy expired outside hook callback");
    const std::int32_t reason = (argc > 0) ? JsToInt32(ctx, argv[0], 0) : 0;
    mod->delta_type = static_cast<std::int32_t>(ModifierDeltaType::Cancelled);
    mod->cancel_reason = reason;
    return JS_UNDEFINED;
}

JSValue AtkGetProp(JSContext* ctx, JSValueConst this_val, int /*argc*/, JSValueConst* /*argv*/, int magic) {
    auto* info = static_cast<AttackInfo*>(JS_GetOpaque(this_val, JS_GetClassID(this_val)));
    if (!info) return JS_ThrowTypeError(ctx, "AttackInfo proxy expired outside hook callback");
    switch (magic) {
    case 0: return JS_NewInt32(ctx, info->damage_type);
    case 1: return JS_NewFloat64(ctx, info->origin_atk.AsDouble());
    case 2: return JS_NewFloat64(ctx, info->atk.AsDouble());
    case 3: return JS_NewFloat64(ctx, info->atk_scale.AsDouble());
    case 4: return JS_NewFloat64(ctx, info->atk_addition.AsDouble());
    default: return JS_UNDEFINED;
    }
}

JSValue AtkSetProp(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv, int magic) {
    if (argc < 1) return JS_UNDEFINED;
    JSValueConst val = argv[0];
    auto* info = static_cast<AttackInfo*>(JS_GetOpaque(this_val, JS_GetClassID(this_val)));
    if (!info) return JS_ThrowTypeError(ctx, "AttackInfo proxy expired outside hook callback");
    switch (magic) {
    case 0: info->damage_type = JsToInt32(ctx, val); break;
    case 1: info->origin_atk = FP::FromDouble(JsToDouble(ctx, val)); break;
    case 2: info->atk = FP::FromDouble(JsToDouble(ctx, val)); break;
    case 3: info->atk_scale = FP::FromDouble(JsToDouble(ctx, val)); break;
    case 4: info->atk_addition = FP::FromDouble(JsToDouble(ctx, val)); break;
    default: break;
    }
    return JS_UNDEFINED;
}

JSValue AbilityCastGetProp(JSContext* ctx, JSValueConst this_val, int /*argc*/, JSValueConst* /*argv*/, int magic) {
    auto* cast = static_cast<AbilitySpellStartContext*>(JS_GetOpaque(this_val, JS_GetClassID(this_val)));
    if (!cast) return JS_ThrowTypeError(ctx, "AbilityCastEvent proxy expired outside hook callback");
    switch (magic) {
    case 0: return JS_NewBool(ctx, cast->cancelled ? 1 : 0);
    case 1: return JS_NewInt32(ctx, cast->finish_reason);
    case 2: return JS_NewBool(ctx, cast->reset_cd ? 1 : 0);
    default: return JS_UNDEFINED;
    }
}

JSValue AbilityCastCancelFn(JSContext* ctx, JSValueConst this_val, int argc, JSValueConst* argv) {
    auto* cast = static_cast<AbilitySpellStartContext*>(JS_GetOpaque(this_val, JS_GetClassID(this_val)));
    if (!cast) return JS_ThrowTypeError(ctx, "AbilityCastEvent proxy expired outside hook callback");
    // Explicitly guard undefined/null because JS_ToInt32(undefined) returns 0 (NORMAL_EXIT) instead of failing.
    const std::int32_t reason =
        (argc > 0 && !JS_IsUndefined(argv[0]) && !JS_IsNull(argv[0])) ? JsToInt32(ctx, argv[0], 4) : 4;
    const bool reset_cd =
        (argc > 1 && !JS_IsUndefined(argv[1]) && !JS_IsNull(argv[1])) ? (JS_ToBool(ctx, argv[1]) > 0) : false;
    cast->cancelled = true;
    cast->finish_reason = reason;
    cast->reset_cd = reset_cd;
    return JS_UNDEFINED;
}

void DefineAccessor(JSContext* ctx, JSValue proto, const char* name,
                    JSCFunctionMagic* getter, JSCFunctionMagic* setter, int magic) {
    JSAtom atom = JS_NewAtom(ctx, name);
    JSValue g = getter ? JS_NewCFunctionMagic(ctx, getter, name, 0, JS_CFUNC_generic_magic, magic) : JS_UNDEFINED;
    JSValue s = setter ? JS_NewCFunctionMagic(ctx, setter, name, 1, JS_CFUNC_generic_magic, magic) : JS_UNDEFINED;
    JS_DefinePropertyGetSet(ctx, proto, atom, g, s, JS_PROP_ENUMERABLE | JS_PROP_CONFIGURABLE);
    JS_FreeAtom(ctx, atom);
}

std::string ReadAuraId(Runtime& rt, Object* ability) {
    std::string aura_id;
    auto* cls = rt.GetObjectClass(ability);
    if (rt.HasField(cls, "_metadata")) {
        if (Object* mbox = rt.GetFieldValue(ability, "_metadata")) {
            if (rt.HasField(rt.GetObjectClass(mbox), "namedAsAlias")) {
                aura_id = ReadStrOr(rt, rt.GetField<Object*>(mbox, "namedAsAlias"));
            }
        }
    }
    if (aura_id.empty()) {
        if (const auto* get_name = rt.TryFindMethod(ability, "get_name", 0)) {
            aura_id = ReadStrOr(rt, rt.Call(ability, get_name));
        }
    }
    return aura_id;
}

void DispatchApplyModifierEvent(ScriptEngine::Impl& impl, std::string_view ev_name,
                                const ApplyModifierContext& ctx, bool include_applied) {
    if (!impl.active || !impl.runtime || !ctx.modifier || !impl.HasListeners(ev_name)) return;
    JSContext* jctx = impl.ctx;

    static const std::string kEmpty;
    const std::uint32_t target_uid = ReadUid(*impl.runtime, ctx.target);
    const std::string& target_id =
        ctx.target ? impl.GetOrCacheEntityMeta(*impl.runtime, ctx.target, target_uid).id : kEmpty;

    ScopedJsValue mod_proxy(jctx, impl.WrapModifier(ctx.modifier));
    ScopedOpaqueGuard guard(mod_proxy.val);
    ScopedJsValue ev(jctx, JS_NewObject(jctx));

    JS_SetPropertyStr(jctx, ev.val, "targetUid", JS_NewUint32(jctx, target_uid));
    JS_SetPropertyStr(jctx, ev.val, "targetId", JS_NewStringLen(jctx, target_id.data(), target_id.size()));
    JS_SetPropertyStr(jctx, ev.val, "mod", JS_DupValue(jctx, mod_proxy.val));
    if (include_applied) {
        JS_SetPropertyStr(jctx, ev.val, "applied", JS_NewBool(jctx, ctx.applied ? 1 : 0));
    }
    JS_SetPropertyStr(jctx, ev.val, "force", JS_NewBool(jctx, ctx.force ? 1 : 0));
    JS_SetPropertyStr(jctx, ev.val, "depth", JS_NewUint32(jctx, ctx.depth));
    JS_SetPropertyStr(jctx, ev.val, "hpBefore", JS_NewFloat64(jctx, ctx.target_hp_before));
    JS_SetPropertyStr(jctx, ev.val, "esBefore", JS_NewFloat64(jctx, ctx.target_es_before));
    {
        JSValue tags_arr = JS_NewArray(jctx);
        const auto& tags = BattleHookBus::Instance().ActiveContextTags();
        for (std::size_t i = 0; i < tags.size(); ++i) {
            JS_SetPropertyUint32(jctx, tags_arr, static_cast<std::uint32_t>(i),
                                 JS_NewStringLen(jctx, tags[i].data(), tags[i].size()));
        }
        JS_SetPropertyStr(jctx, ev.val, "tags", tags_arr);
    }

    impl.ForEachListener(ev_name, [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 1, &ev.val);
        if (JS_IsException(ret)) impl.CaptureJsException(ev_name);
        JS_FreeValue(jctx, ret);
        return true;
    });
}

void DispatchEntityBornEvent(ScriptEngine::Impl& impl, std::string_view ev_name, Object* entity) {
    if (!impl.active || !impl.runtime || !entity) return;
    impl.RememberLiveEntity(*impl.runtime, entity);
    if (!impl.HasListeners(ev_name)) return;
    JSContext* jctx = impl.ctx;
    ScopedJsValue snap(jctx, MakeEntitySnapshotJs(jctx, impl, *impl.runtime, entity));
    impl.ForEachListener(ev_name, [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 1, &snap.val);
        if (JS_IsException(ret)) impl.CaptureJsException(ev_name);
        JS_FreeValue(jctx, ret);
        return true;
    });
}

void DispatchElementBreakEvent(ScriptEngine::Impl& impl, std::string_view ev_name,
                               Object* ep_controller, std::int32_t element_type) {
    if (!impl.active || !impl.runtime || !ep_controller || !impl.HasListeners(ev_name)) return;
    auto& rt = *impl.runtime;
    if (!rt.HasField(rt.GetObjectClass(ep_controller), "m_owner")) return;
    Object* owner = rt.GetField<Object*>(ep_controller, "m_owner");
    if (!owner) return;

    JSContext* jctx = impl.ctx;
    const std::string elem_name = CustomEpSystem::Instance().ElementName(element_type);
    ScopedJsValue a0(jctx, MakeEntitySnapshotJs(jctx, impl, rt, owner));
    ScopedJsValue a1(jctx, JS_NewInt32(jctx, element_type));
    ScopedJsValue a2(jctx, JS_NewStringLen(jctx, elem_name.data(), elem_name.size()));
    JSValue args[3] = {a0.val, a1.val, a2.val};
    impl.ForEachListener(ev_name, [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 3, args);
        if (JS_IsException(ret)) impl.CaptureJsException(ev_name);
        JS_FreeValue(jctx, ret);
        return true;
    });
}

void DispatchSkillEvent(ScriptEngine::Impl& impl, std::string_view ev_name, Object* skill) {
    if (!impl.active || !impl.runtime || !skill || !impl.HasListeners(ev_name)) return;
    auto& rt = *impl.runtime;
    const auto* get_owner = rt.TryFindMethod(skill, "get_owner", 0);
    Object* owner = get_owner ? rt.Call(skill, get_owner) : nullptr;
    if (!owner) return;
    std::string sid;
    if (const auto* get_sd = rt.TryFindMethod(owner, "get_skillData", 0)) {
        if (Object* sd = rt.Call(owner, get_sd)) {
            if (rt.HasField(rt.GetObjectClass(sd), "skillId")) {
                sid = ReadStrOr(rt, rt.GetField<Object*>(sd, "skillId"));
            }
        }
    }
    JSContext* jctx = impl.ctx;
    ScopedJsValue a0(jctx, MakeEntitySnapshotJs(jctx, impl, rt, owner));
    ScopedJsValue a1(jctx, JS_NewStringLen(jctx, sid.data(), sid.size()));
    JSValue args[2] = {a0.val, a1.val};
    impl.ForEachListener(ev_name, [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 2, args);
        if (JS_IsException(ret)) impl.CaptureJsException(ev_name);
        JS_FreeValue(jctx, ret);
        return true;
    });
}

void DispatchProjectileAuraEvent(ScriptEngine::Impl& impl, std::string_view ev_name,
                                 Object* ability, Object* projectile, bool track_live) {
    if (!impl.active || !impl.runtime || !ability || !projectile || !impl.HasListeners(ev_name)) return;
    auto& rt = *impl.runtime;
    if (track_live) {
        const auto puid = ReadUid(rt, projectile);
        if (puid != 0) impl.live_projectiles[puid] = projectile;
    }
    const auto* get_owner = rt.TryFindMethod(ability, "get_owner", 0);
    Object* owner = get_owner ? rt.Call(ability, get_owner) : nullptr;
    const std::string aura_id = ReadAuraId(rt, ability);

    JSContext* jctx = impl.ctx;
    ScopedJsValue a0(jctx, MakeProjectileSnapshotJs(jctx, rt, projectile));
    ScopedJsValue a1(jctx, MakeEntitySnapshotJs(jctx, impl, rt, owner));
    ScopedJsValue a2(jctx, JS_NewStringLen(jctx, aura_id.data(), aura_id.size()));
    JSValue args[3] = {a0.val, a1.val, a2.val};
    impl.ForEachListener(ev_name, [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 3, args);
        if (JS_IsException(ret)) impl.CaptureJsException(ev_name);
        JS_FreeValue(jctx, ret);
        return true;
    });
}

}  // namespace

// ============================================================================
// Core ScriptApi Entrypoints (VM, RNG & Telemetry)
// ============================================================================

JSValue ScriptApi::On(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    auto* impl = ImplOf(ctx);
    if (!impl || argc < 2 || !JS_IsFunction(ctx, argv[1])) {
        return JS_ThrowTypeError(ctx, "ark.on(eventName, fn) requires (string, function)");
    }
    const std::string ev = JsToString(ctx, argv[0]);
    if (ev == "tick" && impl->logs.size() < 256) {
        impl->logs.push_back(
            "[WARN][QuickJS-NG] Per-frame 30Hz 'tick' listener registered — use per-frame JS with extreme caution; "
            "prefer native Buff trigger_interval / TargetTrigger / UnitMode or pure-C++ hot-path APIs "
            "(setProjectileTrajectory, setUnitPursuit, watchAttributes, watchBlock) and discrete event hooks.");
    }
    impl->listeners[ev].push_back(JS_DupValue(ctx, argv[1]));
    return JS_UNDEFINED;
}

JSValue ScriptApi::Frame(JSContext* ctx, JSValueConst /*this_val*/, int /*argc*/, JSValueConst* /*argv*/) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl) return JS_NewInt32(ctx, 0);
        if (impl->runtime) {
            return JS_NewInt32(ctx, static_cast<std::int32_t>(GetBattleCurFrame(*impl->runtime)));
        }
        return JS_NewInt32(ctx, impl->cur_frame);
    });
}

JSValue ScriptApi::Random(JSContext* ctx, JSValueConst /*this_val*/, int /*argc*/, JSValueConst* /*argv*/) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime) return JS_NewFloat64(ctx, 0.0);
        auto& rt = *impl->runtime;
        auto* bc_cls = rt.FindClass("Torappu.Battle", "BattleController");
        Object* rng = rt.CallStatic(bc_cls, "get_randomImp");
        if (!rng) return JS_NewFloat64(ctx, 0.0);
        const double v = UnboxOr<double>(rt, rt.Call(rng, "NextDouble"), 0.0);
        return JS_NewFloat64(ctx, std::isfinite(v) ? v : 0.0);
    });
}

JSValue ScriptApi::Dice(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_FALSE;
        const double prob = JsToDouble(ctx, argv[0], 0.0);
        if (prob <= 0.0) return JS_FALSE;
        if (prob >= 1.0) return JS_TRUE;
        auto& rt = *impl->runtime;
        auto* bc_cls = rt.FindClass("Torappu.Battle", "BattleController");
        Object* rng = rt.CallStatic(bc_cls, "get_randomImp");
        if (!rng) return JS_FALSE;
        const double v = UnboxOr<double>(rt, rt.Call(rng, "NextDouble"), 1.0);
        return JS_NewBool(ctx, (std::isfinite(v) && v < prob) ? 1 : 0);
    });
}

JSValue ScriptApi::IncMetric(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    auto* impl = ImplOf(ctx);
    if (!impl || argc < 1) return JS_UNDEFINED;
    const std::string k = JsToString(ctx, argv[0]);
    const double d = (argc >= 2) ? JsToDouble(ctx, argv[1], 1.0) : 1.0;
    impl->metrics[k] += d;
    return JS_NewFloat64(ctx, impl->metrics[k]);
}

JSValue ScriptApi::SetMetric(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    auto* impl = ImplOf(ctx);
    if (!impl || argc < 2) return JS_UNDEFINED;
    const std::string k = JsToString(ctx, argv[0]);
    impl->metrics[k] = JsToDouble(ctx, argv[1], 0.0);
    return JS_UNDEFINED;
}

JSValue ScriptApi::PushEvent(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    auto* impl = ImplOf(ctx);
    if (!impl || argc < 1) return JS_UNDEFINED;
    if (impl->events.size() < 512) {
        impl->events.push_back(JsValueToJson(ctx, argv[0]));
    }
    return JS_UNDEFINED;
}

JSValue ScriptApi::Log(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    auto* impl = ImplOf(ctx);
    if (!impl || argc < 1) return JS_UNDEFINED;
    if (impl->logs.size() < 256) {
        impl->logs.push_back(JsToString(ctx, argv[0]));
    }
    return JS_UNDEFINED;
}

// ============================================================================
// ScriptEngine::Impl Cache, Error & Subsystem Methods
// ============================================================================

void ScriptEngine::Impl::RecordError(std::string_view tag, std::string_view message) {
    if (errors.size() < 256) {
        errors.push_back("[ARK_QJS:" + std::string(tag) + "] " + std::string(message));
    }
}

void ScriptEngine::Impl::CaptureJsException(std::string_view tag) {
    if (!ctx) return;
    JSValue exc = JS_GetException(ctx);
    std::string msg = JsToString(ctx, exc);
    JSValue stack = JS_GetPropertyStr(ctx, exc, "stack");
    if (!JS_IsUndefined(stack) && !JS_IsNull(stack)) {
        const std::string st = JsToString(ctx, stack);
        if (!st.empty()) msg += " | " + st;
    }
    JS_FreeValue(ctx, stack);
    JS_FreeValue(ctx, exc);
    RecordError(tag, msg);
}

void ScriptEngine::Impl::RememberLiveEntity(Runtime& rt, Object* ent) {
    if (!ent) return;
    const std::uint32_t uid = ReadUid(rt, ent);
    if (uid == 0 || live_entity_roots.contains(uid)) return;
    il2cpp::ScopedRoot root(rt, ent);
    if (root) {
        live_entity_roots.emplace(uid, std::move(root));
    }
}

Object* ScriptEngine::Impl::LookupCachedLiveEntity(Runtime& rt, std::uint32_t uid) {
    const auto it = live_entity_roots.find(uid);
    if (it == live_entity_roots.end()) return nullptr;
    Object* obj = it->second.Get();
    if (obj && ReadUid(rt, obj) == uid && IsEntityAlive(rt, obj)) {
        return obj;
    }
    live_entity_roots.erase(it);
    return nullptr;
}

const EntityStaticMeta& ScriptEngine::Impl::GetOrCacheEntityMeta(
    Runtime& rt, Object* ent, std::uint32_t uid) {
    if (uid != 0) {
        if (const auto it = entity_meta_cache.find(uid); it != entity_meta_cache.end()) {
            return it->second;
        }
    }
    EntityStaticMeta meta{};
    if (ent) {
        if (const auto* get_id = rt.TryFindMethod(ent, "get_id", 0)) {
            meta.id = ReadStrOr(rt, rt.Call(ent, get_id));
        }
        meta.is_enemy = IsClassOrSub(rt, ent, "Torappu.Battle", "Enemy");
        meta.is_char = !meta.is_enemy && IsClassOrSub(rt, ent, "Torappu.Battle", "Character");
        if (const auto* get_cat = rt.TryFindMethod(ent, "get_category", 0)) {
            meta.category = UnboxOr<std::int32_t>(rt, rt.Call(ent, get_cat), 1);
        }
        bool is_token_prop = false;
        if (meta.is_char) {
            if (const auto* get_data = rt.TryFindMethod(ent, "get_data", 0)) {
                if (Object* cdata = rt.Call(ent, get_data)) {
                    if (rt.HasField(rt.GetObjectClass(cdata), "profession")) {
                        meta.profession = rt.GetField<std::int32_t>(cdata, "profession");
                    }
                }
            }
            if (const auto* get_tok = rt.TryFindMethod(ent, "get_isToken", 0)) {
                is_token_prop = UnboxOr<bool>(rt, rt.Call(ent, get_tok), false);
            }
        }
        meta.is_token =
            meta.is_char && (IsClassOrSub(rt, ent, "Torappu.Battle", "Token") || is_token_prop ||
                             meta.profession == 128 || meta.profession == 256);
        meta.is_trap_class = meta.is_char && IsClassOrSub(rt, ent, "Torappu.Battle", "Trap");
        meta.is_trap = meta.is_trap_class || (meta.is_token && (meta.category == 2 || meta.profession == 256));
    }
    if (uid != 0) {
        return entity_meta_cache.emplace(uid, std::move(meta)).first->second;
    }
    static EntityStaticMeta fallback_meta{};
    fallback_meta = std::move(meta);
    return fallback_meta;
}

void ScriptEngine::Impl::SyncHotHookFlags() const noexcept {
    if (!bus) return;
    bus->SetAttrOverrideActive(active && !watched_attrs.empty());
    bus->SetBlockOverrideActive(active && !watched_blockers.empty());
    bus->SetProjTickOverrideActive(active && !custom_trajectories.empty());
    bus->SetEnemyMoveOverrideActive(active && !pursuits.empty());
}

void ScriptEngine::Impl::FlushExpiredLineEffects() {
    if (pending_line_effects.empty() || !runtime) return;
    auto& rt = *runtime;
    std::vector<PendingLineEffect> remaining;
    remaining.reserve(pending_line_effects.size());
    for (auto& entry : pending_line_effects) {
        if (entry.due_frame > cur_frame) {
            remaining.push_back(std::move(entry));
            continue;
        }
        try {
            Object* eff = entry.root.Get();
            if (eff && ReadUid(rt, eff) == entry.instance_uid) {
                if (!UnboxOr<bool>(rt, rt.Call(eff, rt.FindBoundMethod(native::MethodId::EffectGetIsFinished)),
                                   true)) {
                    bool imm = false;
                    std::array<void*, 1> fargs{&imm};
                    rt.Call(eff, rt.FindBoundMethod(native::MethodId::EffectFinishMe), fargs);
                }
            }
        } catch (const std::exception& e) {
            RecordError("FlushExpiredLineEffects", e.what());
        }
        entry.root.Reset();
    }
    pending_line_effects.swap(remaining);
}

void ScriptEngine::Impl::RegisterStageCallbacks() {
    CustomStageSystem::EventCallbacks cbs{};
    cbs.on_timer = [this](const CustomStageSystem::ScheduledEvent& sev) {
        if (!active || !ctx || !HasListeners("stageTimer")) return;
        JSContext* jctx = ctx;
        ScopedJsValue ev(jctx, JS_NewObject(jctx));
        JS_SetPropertyStr(jctx, ev.val, "seq", JS_NewFloat64(jctx, static_cast<double>(sev.seq)));
        JS_SetPropertyStr(jctx, ev.val, "tag", JS_NewStringLen(jctx, sev.tag.data(), sev.tag.size()));
        JS_SetPropertyStr(jctx, ev.val, "groupKey", JS_NewStringLen(jctx, sev.group_key.data(), sev.group_key.size()));
        JS_SetPropertyStr(jctx, ev.val, "createdFrame", JS_NewInt32(jctx, sev.created_frame));
        JS_SetPropertyStr(jctx, ev.val, "dueFrame", JS_NewInt32(jctx, sev.due_frame));
        JS_SetPropertyStr(jctx, ev.val, "fromZone",
                          JS_NewStringLen(jctx, sev.visual.from_zone.data(), sev.visual.from_zone.size()));
        JS_SetPropertyStr(jctx, ev.val, "toZone",
                          JS_NewStringLen(jctx, sev.visual.to_zone.data(), sev.visual.to_zone.size()));
        const std::string pstr = sev.payload.dump();
        JSValue payload_js = JS_ParseJSON(jctx, pstr.data(), pstr.size(), "<stageTimer.payload>");
        if (JS_IsException(payload_js)) {
            CaptureJsException("stageTimer:payload");
            payload_js = JS_NULL;
        }
        JS_SetPropertyStr(jctx, ev.val, "payload", payload_js);
        ForEachListener("stageTimer", [&](JSValue fn) {
            JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 1, &ev.val);
            if (JS_IsException(ret)) CaptureJsException("stageTimer");
            JS_FreeValue(jctx, ret);
            return true;
        });
    };
    cbs.on_zone_enter = [this](std::string_view zone_id, std::uint32_t uid) {
        if (!active || !ctx || !runtime || !HasListeners("stageZoneEnter")) return;
        Object* ent = FindLiveEntityByUid(*this, *runtime, uid);
        if (!ent) return;
        JSContext* jctx = ctx;
        ScopedJsValue a0(jctx, JS_NewStringLen(jctx, zone_id.data(), zone_id.size()));
        ScopedJsValue a1(jctx, MakeEntitySnapshotJs(jctx, *this, *runtime, ent));
        JSValue args[2] = {a0.val, a1.val};
        ForEachListener("stageZoneEnter", [&](JSValue fn) {
            JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 2, args);
            if (JS_IsException(ret)) CaptureJsException("stageZoneEnter");
            JS_FreeValue(jctx, ret);
            return true;
        });
    };
    cbs.on_zone_exit = [this](std::string_view zone_id, std::uint32_t uid) {
        if (!active || !ctx || !HasListeners("stageZoneExit")) return;
        JSContext* jctx = ctx;
        ScopedJsValue a0(jctx, JS_NewStringLen(jctx, zone_id.data(), zone_id.size()));
        ScopedJsValue a1(jctx, JS_NewUint32(jctx, uid));
        JSValue args[2] = {a0.val, a1.val};
        ForEachListener("stageZoneExit", [&](JSValue fn) {
            JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 2, args);
            if (JS_IsException(ret)) CaptureJsException("stageZoneExit");
            JS_FreeValue(jctx, ret);
            return true;
        });
    };
    cbs.on_link_broken = [this](std::string_view lid, std::string_view fz,
                                std::string_view tz, std::string_view reason) {
        if (!active || !ctx || !HasListeners("stageLinkBroken")) return;
        JSContext* jctx = ctx;
        ScopedJsValue obj(jctx, JS_NewObject(jctx));
        JS_SetPropertyStr(jctx, obj.val, "linkId", JS_NewStringLen(jctx, lid.data(), lid.size()));
        JS_SetPropertyStr(jctx, obj.val, "fromZone", JS_NewStringLen(jctx, fz.data(), fz.size()));
        JS_SetPropertyStr(jctx, obj.val, "toZone", JS_NewStringLen(jctx, tz.data(), tz.size()));
        JS_SetPropertyStr(jctx, obj.val, "reason", JS_NewStringLen(jctx, reason.data(), reason.size()));
        ForEachListener("stageLinkBroken", [&](JSValue fn) {
            JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 1, &obj.val);
            if (JS_IsException(ret)) CaptureJsException("stageLinkBroken");
            JS_FreeValue(jctx, ret);
            return true;
        });
    };
    cbs.on_meter_change = [this](const CustomStageSystem::MeterChangeInfo& info) {
        if (!active || !ctx || !HasListeners("stageMeterChange")) return;
        JSContext* jctx = ctx;
        ScopedJsValue obj(jctx, JS_NewObject(jctx));
        JS_SetPropertyStr(jctx, obj.val, "meterId", JS_NewStringLen(jctx, info.meter_id.data(), info.meter_id.size()));
        JS_SetPropertyStr(jctx, obj.val, "reason", JS_NewStringLen(jctx, info.reason.data(), info.reason.size()));
        JS_SetPropertyStr(jctx, obj.val, "direction", JS_NewStringLen(jctx, info.direction.data(), info.direction.size()));
        JS_SetPropertyStr(jctx, obj.val, "oldValue", JS_NewFloat64(jctx, info.old_value));
        JS_SetPropertyStr(jctx, obj.val, "newValue", JS_NewFloat64(jctx, info.new_value));
        JS_SetPropertyStr(jctx, obj.val, "threshold", JS_NewFloat64(jctx, info.threshold));
        JS_SetPropertyStr(jctx, obj.val, "active", JS_NewBool(jctx, info.active ? 1 : 0));
        JS_SetPropertyStr(jctx, obj.val, "remainingFrames", JS_NewInt32(jctx, info.remaining_frames));
        ForEachListener("stageMeterChange", [&](JSValue fn) {
            JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 1, &obj.val);
            if (JS_IsException(ret)) CaptureJsException("stageMeterChange");
            JS_FreeValue(jctx, ret);
            return true;
        });
    };
    CustomStageSystem::Instance().SetCallbacks(std::move(cbs));
}

void ScriptEngine::Impl::DispatchCheckBuildable(Object* tile, Object* char_data,
                                                bool spawn_manually, std::string_view phase,
                                                std::optional<bool>& out_allow, bool& out_overlap) {
    if (!active || !ctx || !runtime || !tile || !char_data || !HasListeners("checkBuildable")) {
        return;
    }
    auto& rt = *runtime;
    JSContext* jctx = ctx;
    if (!rt.HasField(rt.GetObjectClass(char_data), "id")) return;
    const std::string unit_id = ReadStrOr(rt, rt.GetField<Object*>(char_data, "id"));
    if (unit_id.empty()) return;
    const std::int32_t deploy_pos = GetEnumField(rt, char_data, "deployPositionFromData", 3);
    const auto gp = UnboxOr<native::GridPosition>(rt, rt.Call(tile, "get_gridPosition"), {});
    const std::int32_t tile_bt = UnboxOr<std::int32_t>(rt, rt.Call(tile, "get_buildableType"), 0);
    const std::int32_t slot_cnt = UnboxOr<std::int32_t>(
        rt, rt.Call(tile, rt.FindBoundMethod(native::MethodId::TileGetBuildSlotsCount)), 0);

    Object* existing = nullptr;
    Object* top_tok = nullptr;
    if (slot_cnt > 0) {
        if (const auto* m_char = rt.TryFindMethod(tile, "GetCharacter", 0)) {
            existing = rt.Call(tile, m_char);
        }
        if (const auto* m_tok = rt.TryFindMethod(tile, "GetTopToken", 0)) {
            top_tok = rt.Call(tile, m_tok);
        }
    }

    auto make_ref_obj = [&](Object* ent) -> JSValue {
        if (!ent) return JS_NULL;
        ScopedJsValue o(jctx, JS_NewObject(jctx));
        JS_SetPropertyStr(jctx, o.val, "uid", JS_NewUint32(jctx, ReadUid(rt, ent)));
        std::string eid;
        if (const auto* get_data = rt.TryFindMethod(ent, "get_data", 0)) {
            if (Object* edata = rt.Call(ent, get_data)) {
                if (rt.HasField(rt.GetObjectClass(edata), "id")) {
                    eid = ReadStrOr(rt, rt.GetField<Object*>(edata, "id"));
                }
            }
        }
        JS_SetPropertyStr(jctx, o.val, "id", JS_NewStringLen(jctx, eid.data(), eid.size()));
        return o.Release();
    };

    ScopedJsValue ev(jctx, JS_NewObject(jctx));
    JS_SetPropertyStr(jctx, ev.val, "unitId", JS_NewStringLen(jctx, unit_id.data(), unit_id.size()));
    JS_SetPropertyStr(jctx, ev.val, "deployPosition", JS_NewInt32(jctx, deploy_pos));
    JS_SetPropertyStr(jctx, ev.val, "row", JS_NewInt32(jctx, gp.row));
    JS_SetPropertyStr(jctx, ev.val, "col", JS_NewInt32(jctx, gp.col));
    JS_SetPropertyStr(jctx, ev.val, "tileBuildableType", JS_NewInt32(jctx, tile_bt));
    JS_SetPropertyStr(jctx, ev.val, "slotCount", JS_NewInt32(jctx, slot_cnt));
    JS_SetPropertyStr(jctx, ev.val, "existingUnit", make_ref_obj(existing));
    JS_SetPropertyStr(jctx, ev.val, "topToken", make_ref_obj(top_tok));
    JS_SetPropertyStr(jctx, ev.val, "spawnManually", JS_NewBool(jctx, spawn_manually ? 1 : 0));
    JS_SetPropertyStr(jctx, ev.val, "phase", JS_NewStringLen(jctx, phase.data(), phase.size()));

    ForEachListener("checkBuildable", [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 1, &ev.val);
        if (JS_IsException(ret)) CaptureJsException("checkBuildable");
        JS_FreeValue(jctx, ret);
        return true;
    });

    JSValue allow_v = JS_GetPropertyStr(jctx, ev.val, "allow");
    if (JS_IsBool(allow_v)) {
        out_allow = (JS_ToBool(jctx, allow_v) != 0);
    }
    JS_FreeValue(jctx, allow_v);

    JSValue overlap_v = JS_GetPropertyStr(jctx, ev.val, "overlap");
    if (JS_IsBool(overlap_v)) {
        out_overlap = (JS_ToBool(jctx, overlap_v) != 0);
    }
    JS_FreeValue(jctx, overlap_v);
}

// ============================================================================
// ScriptEngine Lifecycle
// ============================================================================

ScriptEngine& ScriptEngine::Instance() noexcept {
    static ScriptEngine instance;
    return instance;
}

ScriptEngine::ScriptEngine() : impl_(std::make_unique<Impl>()) {}

ScriptEngine::~ScriptEngine() {
    if (impl_ && impl_->bus) impl_->bus->RemoveListener(this);
    Reset();
}

void ScriptEngine::Attach(BattleHookBus& bus) {
    impl_->bus = &bus;
    bus.AddListener(this, kPriorityScript);
}

bool ScriptEngine::Active() const noexcept {
    return impl_ && impl_->active;
}

void ScriptEngine::Reset() noexcept {
    if (!impl_) return;
    CustomStageSystem::Instance().SetCallbacks(CustomStageSystem::EventCallbacks{});
    impl_->active = false;
    impl_->in_attr_override = false;
    impl_->in_query_max_es = false;
    impl_->cur_frame = 0;
    impl_->watched_attrs.clear();
    impl_->watched_blockers.clear();
    impl_->live_entity_roots.clear();
    impl_->entity_meta_cache.clear();
    impl_->ability_meta_cache.clear();
    impl_->live_projectiles.clear();
    impl_->custom_trajectories.clear();
    impl_->scaled_projectiles.clear();
    impl_->pursuits.clear();
    impl_->SyncHotHookFlags();
    impl_->height_anims.clear();
    impl_->current_height_offset.clear();
    impl_->pending_line_effects.clear();
    impl_->loaded_scripts.clear();
    impl_->metrics.clear();
    impl_->events.clear();
    impl_->logs.clear();
    impl_->errors.clear();

    if (impl_->ctx) {
        for (auto& [_, fns] : impl_->listeners) {
            for (JSValue fn : fns) JS_FreeValue(impl_->ctx, fn);
        }
        impl_->listeners.clear();
        JS_FreeContext(impl_->ctx);
        impl_->ctx = nullptr;
    }
    if (impl_->js_rt) {
        JS_FreeRuntime(impl_->js_rt);
        impl_->js_rt = nullptr;
    }
    impl_->mod_class_id = 0;
    impl_->atk_class_id = 0;
    impl_->ability_cast_class_id = 0;
}

void ScriptEngine::PrepareForBattle(Runtime& runtime, const std::vector<CustomScriptDef>& scripts) {
    impl_->runtime = &runtime;
    Reset();
    if (scripts.empty()) return;

    impl_->js_rt = JS_NewRuntime();
    if (!impl_->js_rt) {
        impl_->RecordError("init", "JS_NewRuntime failed");
        Reset();
        return;
    }
    JS_SetMemoryLimit(impl_->js_rt, 64 * 1024 * 1024);
    JS_SetMaxStackSize(impl_->js_rt, 4 * 1024 * 1024);

    impl_->ctx = JS_NewContext(impl_->js_rt);
    if (!impl_->ctx) {
        impl_->RecordError("init", "JS_NewContext failed");
        Reset();
        return;
    }
    JSContext* ctx = impl_->ctx;
    JS_SetContextOpaque(ctx, this);

    // Register ModifierProxy class
    JS_NewClassID(impl_->js_rt, &impl_->mod_class_id);
    JSClassDef mod_def{};
    mod_def.class_name = "ArkModifierProxy";
    JS_NewClass(impl_->js_rt, impl_->mod_class_id, &mod_def);
    JSValue mod_proto = JS_NewObject(ctx);
    DefineAccessor(ctx, mod_proto, "value", ModGetProp, ModSetProp, 0);
    DefineAccessor(ctx, mod_proto, "originValue", ModGetProp, ModSetProp, 1);
    DefineAccessor(ctx, mod_proto, "originAtk", ModGetProp, ModSetProp, 2);
    DefineAccessor(ctx, mod_proto, "damageType", ModGetProp, ModSetProp, 3);
    DefineAccessor(ctx, mod_proto, "deltaType", ModGetProp, ModSetProp, 4);
    DefineAccessor(ctx, mod_proto, "targetType", ModGetProp, ModSetProp, 5);
    DefineAccessor(ctx, mod_proto, "elementType", ModGetProp, ModSetProp, 6);
    DefineAccessor(ctx, mod_proto, "attackType", ModGetProp, ModSetProp, 7);
    DefineAccessor(ctx, mod_proto, "applyWay", ModGetProp, ModSetProp, 8);
    DefineAccessor(ctx, mod_proto, "cancelReason", ModGetProp, ModSetProp, 9);
    DefineAccessor(ctx, mod_proto, "sharedFlagMask", ModGetProp, ModSetProp, 10);
    DefineAccessor(ctx, mod_proto, "isCancelled", ModGetProp, nullptr, 11);
    DefineAccessor(ctx, mod_proto, "isDamage", ModGetProp, nullptr, 12);
    DefineAccessor(ctx, mod_proto, "isHeal", ModGetProp, nullptr, 13);
    DefineAccessor(ctx, mod_proto, "sourceUid", ModGetProp, nullptr, 14);
    DefineAccessor(ctx, mod_proto, "targetUid", ModGetProp, nullptr, 15);
    DefineAccessor(ctx, mod_proto, "sourceId", ModGetProp, nullptr, 16);
    DefineAccessor(ctx, mod_proto, "realDelta", ModGetProp, nullptr, 17);
    DefineAccessor(ctx, mod_proto, "isElementDamage", ModGetProp, nullptr, 18);
    DefineAccessor(ctx, mod_proto, "isElementHeal", ModGetProp, nullptr, 19);
    DefineAccessor(ctx, mod_proto, "isSkippedEvent", ModGetProp, nullptr, 20);
    JS_SetPropertyStr(ctx, mod_proto, "cancel", JS_NewCFunction(ctx, ModCancelFn, "cancel", 1));
    JS_SetClassProto(ctx, impl_->mod_class_id, mod_proto);

    // Register AttackInfoProxy class
    JS_NewClassID(impl_->js_rt, &impl_->atk_class_id);
    JSClassDef atk_def{};
    atk_def.class_name = "ArkAttackInfoProxy";
    JS_NewClass(impl_->js_rt, impl_->atk_class_id, &atk_def);
    JSValue atk_proto = JS_NewObject(ctx);
    DefineAccessor(ctx, atk_proto, "damageType", AtkGetProp, AtkSetProp, 0);
    DefineAccessor(ctx, atk_proto, "originAtk", AtkGetProp, AtkSetProp, 1);
    DefineAccessor(ctx, atk_proto, "atk", AtkGetProp, AtkSetProp, 2);
    DefineAccessor(ctx, atk_proto, "atkScale", AtkGetProp, AtkSetProp, 3);
    DefineAccessor(ctx, atk_proto, "atkAddition", AtkGetProp, AtkSetProp, 4);
    JS_SetClassProto(ctx, impl_->atk_class_id, atk_proto);

    // Register AbilityCastEvent class (opaque pointer invalidated via ScopedOpaqueGuard on hook exit)
    JS_NewClassID(impl_->js_rt, &impl_->ability_cast_class_id);
    JSClassDef ability_cast_def{};
    ability_cast_def.class_name = "ArkAbilityCastEvent";
    JS_NewClass(impl_->js_rt, impl_->ability_cast_class_id, &ability_cast_def);
    JSValue ability_cast_proto = JS_NewObject(ctx);
    DefineAccessor(ctx, ability_cast_proto, "isCancelled", AbilityCastGetProp, nullptr, 0);
    DefineAccessor(ctx, ability_cast_proto, "finishReason", AbilityCastGetProp, nullptr, 1);
    DefineAccessor(ctx, ability_cast_proto, "resetCd", AbilityCastGetProp, nullptr, 2);
    JS_SetPropertyStr(ctx, ability_cast_proto, "cancel",
                      JS_NewCFunction(ctx, AbilityCastCancelFn, "cancel", 2));
    JS_SetClassProto(ctx, impl_->ability_cast_class_id, ability_cast_proto);

    // Build global `ark` API object
    JSValue global = JS_GetGlobalObject(ctx);
    JSValue ark = JS_NewObject(ctx);

    const auto reg_fn = [&](const char* name, JSCFunction* fn, int n) {
        JS_SetPropertyStr(ctx, ark, name, JS_NewCFunction(ctx, fn, name, n));
    };
    const auto reg_magic = [&](const char* name, JSCFunctionMagic* fn, int n, int magic) {
        JS_SetPropertyStr(ctx, ark, name, JS_NewCFunctionMagic(ctx, fn, name, n, JS_CFUNC_generic_magic, magic));
    };

    // Single Source of Truth (`ark_script_api.inl`) shared with `ark-engine.d.ts` via `gen_ark_dts.py`
#define ARK_JS_FN(name, fn, argc, ts_sig) reg_fn(name, fn, argc);
#define ARK_JS_MAGIC_FN(name, fn, argc, magic, ts_sig) reg_magic(name, fn, argc, magic);
#define ARK_JS_ENUM_BEGIN(name) \
    { \
        JSValue _ark_e = JS_NewObject(ctx); \
        const char* _ark_en = name;
#define ARK_JS_ENUM_VAL(k, v) JS_SetPropertyStr(ctx, _ark_e, k, JS_NewInt32(ctx, v));
#define ARK_JS_ENUM_END() \
        JS_SetPropertyStr(ctx, ark, _ark_en, _ark_e); \
    }
#include "ark_script_api.inl"
#undef ARK_JS_FN
#undef ARK_JS_MAGIC_FN
#undef ARK_JS_ENUM_BEGIN
#undef ARK_JS_ENUM_VAL
#undef ARK_JS_ENUM_END

    JS_SetPropertyStr(ctx, global, "ark", ark);
    JS_FreeValue(ctx, global);

    // Evaluate all scripts in manifest order
    impl_->active = true;
    impl_->RegisterStageCallbacks();
    if (impl_->bus) impl_->bus->SetCustomActive(true);

    for (const auto& sd : scripts) {
        const std::string fname = sd.id.empty() ? "custom.js" : (sd.id + ".js");
        JSValue r = JS_Eval(ctx, sd.source.data(), sd.source.size(), fname.c_str(), JS_EVAL_TYPE_GLOBAL);
        if (JS_IsException(r)) {
            impl_->CaptureJsException("eval:" + fname);
        } else {
            impl_->loaded_scripts.push_back(sd.id);
        }
        JS_FreeValue(ctx, r);
    }
}

Json ScriptEngine::SerializeTelemetryJson() const {
    return Json{
        {"active", impl_->active},
        {"scripts_loaded", impl_->loaded_scripts},
        {"live_projectiles", impl_->live_projectiles.size()},
        {"active_trajectories", impl_->custom_trajectories.size()},
        {"active_pursuits", impl_->pursuits.size()},
        {"active_height_anims", impl_->height_anims.size()},
        {"metrics", impl_->metrics},
        {"events", impl_->events},
        {"logs", impl_->logs},
        {"errors", impl_->errors},
    };
}

// ============================================================================
// BattleHookBus Event Dispatchers
// ============================================================================

void ScriptEngine::OnBeforeAbilitySpellStart(AbilitySpellStartContext& ctx) {
    if (!impl_->active || !impl_->runtime || !ctx.ability || !impl_->HasListeners("abilityCastStart")) {
        return;
    }

    auto& rt = *impl_->runtime;
    Object* ability = ctx.ability;

    // 1. Pre-check live casting state & alive owner so dead/already-interrupted casters fall through
    //    to vanilla AbilityStandard.OnSpellStart (which finishes cleanly with OWNER_DEAD).
    const bool is_casting =
        UnboxOr<bool>(rt, rt.Call(ability, rt.FindBoundMethod(native::MethodId::AbilityGetIsCasting)), false);
    if (!is_casting) return;

    Object* owner = rt.Call(ability, rt.FindBoundMethod(native::MethodId::AbilityGetOwner));
    if (!owner) return;

    const bool ignore_dead = rt.HasField(rt.GetObjectClass(ability), "_ignoreIfOwnerDead") &&
                             rt.GetField<bool>(ability, "_ignoreIfOwnerDead");
    if (!ignore_dead && !IsEntityAlive(rt, owner)) return;

    // 2. Read immutable ability & owner metadata via cached EntityStaticMeta + O(1) bound ARK_METHODs.
    const std::uint32_t owner_uid = ReadUid(rt, owner);
    const auto& owner_meta = impl_->GetOrCacheEntityMeta(rt, owner, owner_uid);
    const std::string& owner_id = owner_meta.id;
    const bool owner_is_enemy = owner_meta.is_enemy;
    const bool owner_is_char = owner_meta.is_char;
    const std::int32_t owner_side = TryReadSide(rt, owner, owner_is_enemy ? 2 : 1);

    const std::uint32_t ability_uid = UnboxOr<std::uint32_t>(
        rt, rt.Call(ability, rt.FindBoundMethod(native::MethodId::AbilityGetAbilityUniqueId)), 0);
    const double cooldown = UnboxOr<FP>(
        rt, rt.Call(ability, rt.FindBoundMethod(native::MethodId::AbilityGetCooldown)), FP::Zero()).AsDouble();
    const std::int32_t spell_cnt = UnboxOr<std::int32_t>(
        rt, rt.Call(ability, rt.FindBoundMethod(native::MethodId::AbilityStandardGetSpellCnt)), 0);

    const AbilityStaticMeta* ab_meta = nullptr;
    AbilityStaticMeta ab_meta_fallback{};
    if (ability_uid != 0) {
        if (const auto ait = impl_->ability_meta_cache.find(ability_uid); ait != impl_->ability_meta_cache.end()) {
            ab_meta = &ait->second;
        }
    }
    if (!ab_meta) {
        AbilityStaticMeta m{};
        m.signal_id = ReadStrOr(
            rt, rt.Call(ability, rt.FindBoundMethod(native::MethodId::AbilityGetSignalId)));
        m.category = UnboxOr<std::int32_t>(
            rt, rt.Call(ability, rt.FindBoundMethod(native::MethodId::AbilityGetCategory)), 0);
        m.family_group = UnboxOr<std::int32_t>(
            rt, rt.Call(ability, rt.FindBoundMethod(native::MethodId::AbilityGetFamilyGroup)), 0);
        m.purpose_mask = UnboxOr<std::int32_t>(
            rt, rt.Call(ability, rt.FindBoundMethod(native::MethodId::AbilityGetPurposeMask)), 0);
        m.apply_way = UnboxOr<std::int32_t>(
            rt, rt.Call(ability, rt.FindBoundMethod(native::MethodId::AbilityGetApplyWay)), 0);
        m.ignore_palsy = UnboxOr<bool>(
            rt, rt.Call(ability, rt.FindBoundMethod(native::MethodId::AbilityGetIgnorePalsyInterrupt)), false);

        // Fix vanilla Heal.DoSetData ordering quirk: Heal caches m_purposeMask before constructing
        // m_elementHealNode, so Wandering Medics with _applyEPHeal=true miss EP_HEAL (8) in get_purposeMask().
        if ((m.purpose_mask & 8) == 0 && IsClassOrSub(rt, ability, "Torappu.Battle.Abilities", "Heal")) {
            if (rt.HasField(rt.GetObjectClass(ability), "_applyEPHeal") &&
                rt.GetField<bool>(ability, "_applyEPHeal")) {
                m.purpose_mask |= 8;  // ActionPurposeMask.EP_HEAL
            }
        }
        if (ability_uid != 0) {
            ab_meta = &impl_->ability_meta_cache.emplace(ability_uid, std::move(m)).first->second;
        } else {
            ab_meta_fallback = std::move(m);
            ab_meta = &ab_meta_fallback;
        }
    }

    // 3. Build ArkAbilityCastEvent JS object and dispatch listeners.
    //    Declaration order guarantees ScopedOpaqueGuard clears opaque BEFORE ScopedJsValue frees `ev`.
    JSContext* jctx = impl_->ctx;
    ScopedJsValue ev(jctx, impl_->WrapAbilityCast(&ctx));
    ScopedOpaqueGuard guard(ev.val);

    JS_SetPropertyStr(jctx, ev.val, "ownerUid", JS_NewUint32(jctx, owner_uid));
    JS_SetPropertyStr(jctx, ev.val, "ownerId", JS_NewStringLen(jctx, owner_id.data(), owner_id.size()));
    JS_SetPropertyStr(jctx, ev.val, "ownerSide", JS_NewInt32(jctx, owner_side));
    JS_SetPropertyStr(jctx, ev.val, "ownerIsEnemy", JS_NewBool(jctx, owner_is_enemy ? 1 : 0));
    JS_SetPropertyStr(jctx, ev.val, "ownerIsChar", JS_NewBool(jctx, owner_is_char ? 1 : 0));
    JS_SetPropertyStr(jctx, ev.val, "abilityUid", JS_NewUint32(jctx, ability_uid));
    JS_SetPropertyStr(jctx, ev.val, "signalId",
                      JS_NewStringLen(jctx, ab_meta->signal_id.data(), ab_meta->signal_id.size()));
    JS_SetPropertyStr(jctx, ev.val, "category", JS_NewInt32(jctx, ab_meta->category));
    JS_SetPropertyStr(jctx, ev.val, "familyGroup", JS_NewInt32(jctx, ab_meta->family_group));
    JS_SetPropertyStr(jctx, ev.val, "purposeMask", JS_NewInt32(jctx, ab_meta->purpose_mask));
    JS_SetPropertyStr(jctx, ev.val, "isDamage", JS_NewBool(jctx, (ab_meta->purpose_mask & 1) != 0 ? 1 : 0));
    JS_SetPropertyStr(jctx, ev.val, "isHeal", JS_NewBool(jctx, (ab_meta->purpose_mask & 2) != 0 ? 1 : 0));
    JS_SetPropertyStr(jctx, ev.val, "isEpDamage", JS_NewBool(jctx, (ab_meta->purpose_mask & 4) != 0 ? 1 : 0));
    JS_SetPropertyStr(jctx, ev.val, "isEpHeal", JS_NewBool(jctx, (ab_meta->purpose_mask & 8) != 0 ? 1 : 0));
    JS_SetPropertyStr(jctx, ev.val, "applyWay", JS_NewInt32(jctx, ab_meta->apply_way));
    JS_SetPropertyStr(jctx, ev.val, "cooldown", JS_NewFloat64(jctx, cooldown));
    JS_SetPropertyStr(jctx, ev.val, "spellCnt", JS_NewInt32(jctx, spell_cnt));
    JS_SetPropertyStr(jctx, ev.val, "ignorePalsyInterrupt", JS_NewBool(jctx, ab_meta->ignore_palsy ? 1 : 0));
    JS_SetPropertyStr(jctx, ev.val, "depth", JS_NewUint32(jctx, ctx.depth));

    impl_->ForEachListener("abilityCastStart", [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 1, &ev.val);
        if (JS_IsException(ret)) {
            impl_->CaptureJsException("abilityCastStart");
        } else if (JS_IsBool(ret) && JS_ToBool(jctx, ret) == 0 && !ctx.cancelled) {
            ctx.cancelled = true;
            ctx.finish_reason = 4;  // Ability.FinishReason.PALSY
            ctx.reset_cd = false;
        }
        JS_FreeValue(jctx, ret);
        return true;
    });
}

void ScriptEngine::OnBeforeApplyModifier(ApplyModifierContext& ctx) {
    DispatchApplyModifierEvent(*impl_, "beforeApplyModifier", ctx, false);
}

void ScriptEngine::OnAfterApplyModifier(const ApplyModifierContext& ctx) {
    DispatchApplyModifierEvent(*impl_, "afterApplyModifier", ctx, true);
}

void ScriptEngine::OnAfterCalculateDamage(Object* source, Object* target, AttackInfo* info) {
    if (!impl_->active || !impl_->runtime || !info || !impl_->HasListeners("calculateDamage")) return;
    JSContext* jctx = impl_->ctx;
    ScopedJsValue atk_proxy(jctx, impl_->WrapAttackInfo(info));
    ScopedOpaqueGuard guard(atk_proxy.val);

    ScopedJsValue a0(jctx, JS_NewUint32(jctx, ReadUid(*impl_->runtime, source)));
    ScopedJsValue a1(jctx, JS_NewUint32(jctx, ReadUid(*impl_->runtime, target)));
    ScopedJsValue a2(jctx, JS_DupValue(jctx, atk_proxy.val));
    JSValue args[3] = {a0.val, a1.val, a2.val};
    impl_->ForEachListener("calculateDamage", [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 3, args);
        if (JS_IsException(ret)) impl_->CaptureJsException("calculateDamage");
        JS_FreeValue(jctx, ret);
        return true;
    });
}

void ScriptEngine::OnBeforeSetHp(Object* entity, FP& value, bool force, bool no_source,
                                 bool skip_reborn, std::uint32_t depth) {
    if (!impl_->active || !impl_->runtime || !entity || !impl_->HasListeners("beforeSetHp")) return;
    JSContext* jctx = impl_->ctx;
    ScopedJsValue ev(jctx, JS_NewObject(jctx));
    JS_SetPropertyStr(jctx, ev.val, "uid", JS_NewUint32(jctx, ReadUid(*impl_->runtime, entity)));
    JS_SetPropertyStr(jctx, ev.val, "value", JS_NewFloat64(jctx, value.AsDouble()));
    JS_SetPropertyStr(jctx, ev.val, "force", JS_NewBool(jctx, force ? 1 : 0));
    JS_SetPropertyStr(jctx, ev.val, "noSource", JS_NewBool(jctx, no_source ? 1 : 0));
    JS_SetPropertyStr(jctx, ev.val, "skipReborn", JS_NewBool(jctx, skip_reborn ? 1 : 0));
    JS_SetPropertyStr(jctx, ev.val, "depth", JS_NewUint32(jctx, depth));

    impl_->ForEachListener("beforeSetHp", [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 1, &ev.val);
        if (JS_IsException(ret)) {
            impl_->CaptureJsException("beforeSetHp");
        } else if (JS_IsNumber(ret)) {
            value = FP::FromDouble(JsToDouble(jctx, ret, value.AsDouble()));
        }
        JS_FreeValue(jctx, ret);
        return true;
    });
}

void ScriptEngine::OnQueryMaxEs(Object* entity, std::optional<FP>& override_value) {
    if (!impl_->active || !impl_->runtime || !entity || impl_->in_query_max_es ||
        !impl_->HasListeners("queryMaxEs")) {
        return;
    }
    struct Guard {
        bool& f;
        explicit Guard(bool& v) noexcept : f(v) { f = true; }
        ~Guard() noexcept { f = false; }
    } guard(impl_->in_query_max_es);
    JSContext* jctx = impl_->ctx;
    ScopedJsValue arg(jctx, JS_NewUint32(jctx, ReadUid(*impl_->runtime, entity)));
    impl_->ForEachListener("queryMaxEs", [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 1, &arg.val);
        bool cont = true;
        if (JS_IsException(ret)) {
            impl_->CaptureJsException("queryMaxEs");
        } else if (JS_IsNumber(ret)) {
            override_value = FP::FromDouble(JsToDouble(jctx, ret));
            cont = false;
        }
        JS_FreeValue(jctx, ret);
        return cont;
    });
}

void ScriptEngine::OnCharacterBorn(Object* character) {
    DispatchEntityBornEvent(*impl_, "characterBorn", character);
}

void ScriptEngine::OnEnemyBorn(Object* enemy) {
    DispatchEntityBornEvent(*impl_, "enemyBorn", enemy);
}

void ScriptEngine::OnEntityFinish(Object* entity, std::int32_t reason) {
    if (!impl_->active || !impl_->runtime || !entity) return;
    auto& rt = *impl_->runtime;
    if (rt.HasField(rt.GetObjectClass(entity), "m_attributes")) {
        if (Object* attrs = rt.GetField<Object*>(entity, "m_attributes")) {
            impl_->watched_attrs.erase(attrs);
        }
    }
    const std::uint32_t fuid = ReadUid(rt, entity);
    impl_->live_entity_roots.erase(fuid);
    impl_->watched_blockers.erase(fuid);
    impl_->pursuits.erase(fuid);
    impl_->SyncHotHookFlags();
    impl_->height_anims.erase(fuid);
    impl_->current_height_offset.erase(fuid);

    if (impl_->HasListeners("entityFinish")) {
        JSContext* jctx = impl_->ctx;
        ScopedJsValue a0(jctx, MakeEntitySnapshotJs(jctx, *impl_, rt, entity));
        ScopedJsValue a1(jctx, JS_NewInt32(jctx, reason));
        JSValue args[2] = {a0.val, a1.val};
        impl_->ForEachListener("entityFinish", [&](JSValue fn) {
            JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 2, args);
            if (JS_IsException(ret)) impl_->CaptureJsException("entityFinish");
            JS_FreeValue(jctx, ret);
            return true;
        });
    }
    impl_->entity_meta_cache.erase(fuid);
}

void ScriptEngine::OnElementBreak(Object* ep_controller, std::int32_t element_type,
                                  bool was_in_break_recovery) {
    if (was_in_break_recovery) return;
    DispatchElementBreakEvent(*impl_, "elementBreak", ep_controller, element_type);
}

void ScriptEngine::OnElementBreakEnd(Object* ep_controller, std::int32_t element_type) {
    DispatchElementBreakEvent(*impl_, "elementBreakEnd", ep_controller, element_type);
}

void ScriptEngine::OnSkillStart(Object* skill) {
    DispatchSkillEvent(*impl_, "skillStart", skill);
}

void ScriptEngine::OnSkillEnd(Object* skill) {
    DispatchSkillEvent(*impl_, "skillEnd", skill);
}

void ScriptEngine::OnBuffStart(Object* buff) {
    if (!impl_->active || !impl_->runtime || !buff || !impl_->HasListeners("buffStart")) return;
    auto& rt = *impl_->runtime;
    auto* cls = rt.GetObjectClass(buff);
    const std::string key = rt.HasField(cls, "<key>k__BackingField")
                                ? ReadStrOr(rt, rt.GetField<Object*>(buff, "<key>k__BackingField"))
                                : std::string{};
    const auto* get_owner = rt.TryFindMethod(buff, "get_owner", 0);
    Object* owner = get_owner ? rt.Call(buff, get_owner) : nullptr;
    const auto src_ptr = rt.HasField(cls, "m_source") ? rt.GetField<ObjectPtr>(buff, "m_source") : ObjectPtr{};
    const std::int32_t stack = rt.HasField(cls, "m_stackCnt") ? rt.GetField<std::int32_t>(buff, "m_stackCnt") : 0;

    JSContext* jctx = impl_->ctx;
    ScopedJsValue a0(jctx, JS_NewStringLen(jctx, key.data(), key.size()));
    ScopedJsValue a1(jctx, JS_NewUint32(jctx, ReadUid(rt, owner)));
    ScopedJsValue a2(jctx, JS_NewUint32(jctx, ReadUid(rt, src_ptr.obj)));
    ScopedJsValue a3(jctx, JS_NewInt32(jctx, stack));
    JSValue args[4] = {a0.val, a1.val, a2.val, a3.val};
    impl_->ForEachListener("buffStart", [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 4, args);
        if (JS_IsException(ret)) impl_->CaptureJsException("buffStart");
        JS_FreeValue(jctx, ret);
        return true;
    });
}

void ScriptEngine::OnBuffFinish(Object* buff, bool /*immediately*/) {
    if (!impl_->active || !impl_->runtime || !buff || !impl_->HasListeners("buffFinish")) return;
    auto& rt = *impl_->runtime;
    auto* cls = rt.GetObjectClass(buff);
    const std::string key = rt.HasField(cls, "<key>k__BackingField")
                                ? ReadStrOr(rt, rt.GetField<Object*>(buff, "<key>k__BackingField"))
                                : std::string{};
    const auto* get_owner = rt.TryFindMethod(buff, "get_owner", 0);
    Object* owner = get_owner ? rt.Call(buff, get_owner) : nullptr;

    JSContext* jctx = impl_->ctx;
    ScopedJsValue a0(jctx, JS_NewStringLen(jctx, key.data(), key.size()));
    ScopedJsValue a1(jctx, JS_NewUint32(jctx, ReadUid(rt, owner)));
    JSValue args[2] = {a0.val, a1.val};
    impl_->ForEachListener("buffFinish", [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 2, args);
        if (JS_IsException(ret)) impl_->CaptureJsException("buffFinish");
        JS_FreeValue(jctx, ret);
        return true;
    });
}

void ScriptEngine::OnBattleTick(Object* /*controller*/) {
    if (!impl_->active) return;
    impl_->cur_frame = impl_->runtime
                           ? static_cast<std::int32_t>(GetBattleCurFrame(*impl_->runtime))
                           : (impl_->cur_frame + 1);
    impl_->FlushExpiredLineEffects();
    impl_->StepHeightAnims();
    if (!impl_->HasListeners("tick")) return;
    JSContext* jctx = impl_->ctx;
    ScopedJsValue arg(jctx, JS_NewInt32(jctx, impl_->cur_frame));
    impl_->ForEachListener("tick", [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 1, &arg.val);
        if (JS_IsException(ret)) impl_->CaptureJsException("tick");
        JS_FreeValue(jctx, ret);
        return true;
    });
}

bool ScriptEngine::OnLuaNodeExecute(std::string_view action_name, Object* /*blackboard*/,
                                    std::int32_t source_type, ContextSnapshot* snapshot,
                                    bool& handled) {
    if (!impl_->active || !impl_->runtime || !action_name.starts_with("ark.js.") ||
        !impl_->HasListeners("actionNode")) {
        return true;
    }
    handled = true;
    auto& rt = *impl_->runtime;
    JSContext* jctx = impl_->ctx;

    std::uint32_t buff_owner_uid = 0;
    if (snapshot && snapshot->buff) {
        if (const auto* get_owner = rt.TryFindMethod(snapshot->buff, "get_owner", 0)) {
            buff_owner_uid = ReadUid(rt, rt.Call(snapshot->buff, get_owner));
        }
    }

    ScopedJsValue mod_proxy(jctx, snapshot ? impl_->WrapModifier(&snapshot->modifier) : JS_NULL);
    ScopedJsValue atk_proxy(jctx, snapshot ? impl_->WrapAttackInfo(&snapshot->atk_info) : JS_NULL);
    ScopedOpaqueGuard g1(mod_proxy.val);
    ScopedOpaqueGuard g2(atk_proxy.val);

    ScopedJsValue snap_obj(jctx, JS_NewObject(jctx));
    if (snapshot) {
        JS_SetPropertyStr(jctx, snap_obj.val, "sourceUid", JS_NewUint32(jctx, ReadUid(rt, snapshot->source)));
        JS_SetPropertyStr(jctx, snap_obj.val, "targetUid", JS_NewUint32(jctx, ReadUid(rt, snapshot->target)));
        JS_SetPropertyStr(jctx, snap_obj.val, "mainTargetUid", JS_NewUint32(jctx, ReadUid(rt, snapshot->main_target)));
        JS_SetPropertyStr(jctx, snap_obj.val, "projectileUid", JS_NewUint32(jctx, ReadUid(rt, snapshot->projectile)));
        JS_SetPropertyStr(jctx, snap_obj.val, "buffOwnerUid", JS_NewUint32(jctx, buff_owner_uid));
        JS_SetPropertyStr(jctx, snap_obj.val, "modifier", JS_DupValue(jctx, mod_proxy.val));
        JS_SetPropertyStr(jctx, snap_obj.val, "atkInfo", JS_DupValue(jctx, atk_proxy.val));
    }
    JS_SetPropertyStr(jctx, snap_obj.val, "sourceType", JS_NewInt32(jctx, source_type));
    JS_SetPropertyStr(jctx, snap_obj.val, "depth", JS_NewUint32(jctx, impl_->bus ? impl_->bus->ApplyModifierDepth() : 0));

    ScopedJsValue a0(jctx, JS_NewStringLen(jctx, action_name.data(), action_name.size()));
    JSValue args[2] = {a0.val, snap_obj.val};
    bool result = true;
    impl_->ForEachListener("actionNode", [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 2, args);
        if (JS_IsException(ret)) {
            impl_->CaptureJsException("actionNode");
        } else if (JS_IsBool(ret)) {
            result = (JS_ToBool(jctx, ret) != 0);
        }
        JS_FreeValue(jctx, ret);
        return true;
    });
    return result;
}

void ScriptEngine::OnOverrideAttributeValue(Object* attributes, std::int32_t attr_type,
                                            FP base_value, std::optional<FP>& out_value) {
    if (!impl_->active || !impl_->runtime || impl_->in_attr_override || impl_->watched_attrs.empty() ||
        !impl_->HasListeners("overrideAttr")) {
        return;
    }
    const auto it = impl_->watched_attrs.find(attributes);
    if (it == impl_->watched_attrs.end()) return;

    struct Guard {
        bool& f;
        explicit Guard(bool& v) noexcept : f(v) { f = true; }
        ~Guard() noexcept { f = false; }
    } guard(impl_->in_attr_override);

    JSContext* jctx = impl_->ctx;
    ScopedJsValue a0(jctx, JS_NewUint32(jctx, it->second));
    ScopedJsValue a1(jctx, JS_NewInt32(jctx, attr_type));
    ScopedJsValue a2(jctx, JS_NewFloat64(jctx, base_value.AsDouble()));
    JSValue args[3] = {a0.val, a1.val, a2.val};
    impl_->ForEachListener("overrideAttr", [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 3, args);
        bool cont = true;
        if (JS_IsException(ret)) {
            impl_->CaptureJsException("overrideAttr");
        } else if (JS_IsNumber(ret)) {
            out_value = FP::FromDouble(JsToDouble(jctx, ret, base_value.AsDouble()));
            cont = false;
        }
        JS_FreeValue(jctx, ret);
        return cont;
    });
}

void ScriptEngine::OnOverrideBlockRadius(Object* /*block_mgr*/, Object* blocker,
                                         float base_radius, std::optional<float>& out_radius) {
    if (!impl_->active || !impl_->runtime || impl_->watched_blockers.empty() ||
        !impl_->HasListeners("overrideBlockRadius")) {
        return;
    }
    const std::uint32_t uid = ReadUid(*impl_->runtime, blocker);
    if (!impl_->watched_blockers.contains(uid)) return;

    JSContext* jctx = impl_->ctx;
    ScopedJsValue a0(jctx, JS_NewUint32(jctx, uid));
    ScopedJsValue a1(jctx, JS_NewFloat64(jctx, static_cast<double>(base_radius)));
    JSValue args[2] = {a0.val, a1.val};
    impl_->ForEachListener("overrideBlockRadius", [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 2, args);
        bool cont = true;
        if (JS_IsException(ret)) {
            impl_->CaptureJsException("overrideBlockRadius");
        } else if (JS_IsNumber(ret)) {
            out_radius = static_cast<float>(JsToDouble(jctx, ret, static_cast<double>(base_radius)));
            cont = false;
        }
        JS_FreeValue(jctx, ret);
        return cont;
    });
}

void ScriptEngine::OnOverrideMotionModeBlockable(Object* enemy, Object* blocker,
                                                 std::optional<bool>& out_blockable) {
    if (!impl_->active || !impl_->runtime || impl_->watched_blockers.empty() ||
        !impl_->HasListeners("overrideMotionBlock")) {
        return;
    }
    const std::uint32_t buid = ReadUid(*impl_->runtime, blocker);
    if (!impl_->watched_blockers.contains(buid)) return;

    JSContext* jctx = impl_->ctx;
    ScopedJsValue a0(jctx, MakeEntitySnapshotJs(jctx, *impl_, *impl_->runtime, enemy));
    ScopedJsValue a1(jctx, JS_NewUint32(jctx, buid));
    JSValue args[2] = {a0.val, a1.val};
    impl_->ForEachListener("overrideMotionBlock", [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 2, args);
        bool cont = true;
        if (JS_IsException(ret)) {
            impl_->CaptureJsException("overrideMotionBlock");
        } else if (JS_IsBool(ret)) {
            out_blockable = (JS_ToBool(jctx, ret) != 0);
            cont = false;
        }
        JS_FreeValue(jctx, ret);
        return cont;
    });
}

void ScriptEngine::OnProjectileBorn(Object* projectile) {
    if (!impl_->active || !impl_->runtime || !projectile) return;
    const auto puid = ReadUid(*impl_->runtime, projectile);
    if (puid != 0) impl_->live_projectiles[puid] = projectile;
    if (!impl_->HasListeners("projectileBorn")) return;

    JSContext* jctx = impl_->ctx;
    ScopedJsValue snap(jctx, MakeProjectileSnapshotJs(jctx, *impl_->runtime, projectile));
    impl_->ForEachListener("projectileBorn", [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 1, &snap.val);
        if (JS_IsException(ret)) impl_->CaptureJsException("projectileBorn");
        JS_FreeValue(jctx, ret);
        return true;
    });
}

bool ScriptEngine::OnBeforeProjectileDealHitTarget(Object* projectile, Object* /*target*/) {
    // Once a projectile is actively steered by `ark.setProjectileTrajectory`, suppress its original
    // vanilla collider/reach detonation (`DealHitTarget`) so hijacked projectiles never self-destruct
    // on their old hostile side (e.g. a hijacked friendly fireball exploding on the Boss who threw it).
    if (!impl_->active || !impl_->runtime || !projectile || impl_->custom_trajectories.empty()) return false;
    const std::uint32_t puid = ReadUid(*impl_->runtime, projectile);
    return impl_->custom_trajectories.contains(puid);
}

void ScriptEngine::OnProjectileHitTarget(Object* projectile, Object* target) {
    if (!impl_->active || !impl_->runtime || !projectile || !impl_->HasListeners("projectileHit")) return;
    JSContext* jctx = impl_->ctx;
    ScopedJsValue a0(jctx, MakeProjectileSnapshotJs(jctx, *impl_->runtime, projectile));
    ScopedJsValue a1(jctx, MakeEntitySnapshotJs(jctx, *impl_, *impl_->runtime, target));
    JSValue args[2] = {a0.val, a1.val};
    impl_->ForEachListener("projectileHit", [&](JSValue fn) {
        JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 2, args);
        if (JS_IsException(ret)) impl_->CaptureJsException("projectileHit");
        JS_FreeValue(jctx, ret);
        return true;
    });
}

void ScriptEngine::OnProjectileStop(Object* projectile) {
    if (!impl_->active || !impl_->runtime || !projectile) return;
    auto& rt = *impl_->runtime;
    const auto puid = ReadUid(rt, projectile);
    if (impl_->HasListeners("projectileStop")) {
        JSContext* jctx = impl_->ctx;
        ScopedJsValue snap(jctx, MakeProjectileSnapshotJs(jctx, rt, projectile));
        impl_->ForEachListener("projectileStop", [&](JSValue fn) {
            JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 1, &snap.val);
            if (JS_IsException(ret)) impl_->CaptureJsException("projectileStop");
            JS_FreeValue(jctx, ret);
            return true;
        });
    }
    if (puid != 0) {
        if (const auto sit = impl_->scaled_projectiles.find(puid); sit != impl_->scaled_projectiles.end()) {
            const ScaledProjectileRecord rec = sit->second;
            impl_->scaled_projectiles.erase(sit);
            if (const auto* get_tf = rt.TryFindMethod(projectile, "get_transform", 0)) {
                if (Object* ptf = rt.Call(projectile, get_tf)) {
                    native::Vector3 os{rec.orig_scale[0], rec.orig_scale[1], rec.orig_scale[2]};
                    std::array<void*, 1> sa{&os};
                    rt.Call(ptf, "set_localScale", sa);
                }
            }
            if (rec.has_gproj && rt.HasField(rt.GetObjectClass(projectile), "m_graphicProjectile")) {
                if (Object* gp = rt.GetField<Object*>(projectile, "m_graphicProjectile")) {
                    if (const auto* get_gtf = rt.TryFindMethod(gp, "get_transform", 0)) {
                        if (Object* gtf = rt.Call(gp, get_gtf)) {
                            native::Vector3 gos{rec.gproj_orig_scale[0], rec.gproj_orig_scale[1],
                                                rec.gproj_orig_scale[2]};
                            std::array<void*, 1> gsa{&gos};
                            rt.Call(gtf, "set_localScale", gsa);
                        }
                    }
                }
            }
        }
        impl_->live_projectiles.erase(puid);
        impl_->custom_trajectories.erase(puid);
        impl_->SyncHotHookFlags();
    }
}

void ScriptEngine::OnProjectileAuraEnter(Object* ability, Object* projectile) {
    DispatchProjectileAuraEvent(*impl_, "projectileAuraEnter", ability, projectile, true);
}

void ScriptEngine::OnProjectileAuraExit(Object* ability, Object* projectile) {
    DispatchProjectileAuraEvent(*impl_, "projectileAuraExit", ability, projectile, false);
}

void ScriptEngine::OnOverrideTileBuildable(Object* tile, Object* char_data,
                                           bool spawn_manually, std::optional<bool>& out_buildable) {
    if (!impl_->active || !impl_->runtime || !tile || !char_data ||
        !impl_->HasListeners("checkBuildable")) {
        return;
    }
    std::optional<bool> allow;
    bool overlap = false;
    impl_->DispatchCheckBuildable(tile, char_data, spawn_manually, "tile", allow, overlap);
    if (allow.has_value()) {
        out_buildable = *allow;
    }
}

void ScriptEngine::OnOverrideBuildConditionCanBuildOrOverlap(Object* tile, Object* source_data,
                                                             bool spawn_manually,
                                                             std::optional<bool>& out_buildable) {
    if (!impl_->active || !impl_->runtime || !tile || !source_data ||
        !impl_->HasListeners("checkBuildable")) {
        return;
    }
    std::optional<bool> allow;
    bool overlap = false;
    impl_->DispatchCheckBuildable(tile, source_data, spawn_manually, "build_condition", allow, overlap);
    if (allow.has_value()) {
        out_buildable = *allow;
    }
}

void ScriptEngine::OnOverrideCardBuildable(Object* /*card*/, Object* /*tile*/,
                                           bool /*strict*/, bool /*ignore_adv*/, bool /*ignore_cost*/,
                                           std::optional<bool>& /*out_buildable*/) {
    // Deck.Card.CheckBuildable already delegates through BuildCondition.CheckBuildable ->
    // BuildCondition._CheckBuildable -> BuildCondition.CanBuildOrOverlap (hooked above), preserving
    // all vanilla checkHost / RemainingAvailableCharacterCnt / buildableType / advancedBuildableMask rules
    // in parity with UI drag highlighting (Map.EnableBuildableHighlight) & manual drop (UIDragAndPutDownState).
}

void ScriptEngine::OnOverrideTileVerifyOverlap(Object* tile, bool /*spawn_manually*/,
                                               std::optional<bool>& out_overlap) {
    if (!impl_->active || !impl_->runtime || !tile || !impl_->HasListeners("checkBuildable")) return;
    if (impl_->runtime->HasField(impl_->runtime->GetObjectClass(tile), "m_enableOverlap") &&
        impl_->runtime->GetField<bool>(tile, "m_enableOverlap")) {
        out_overlap = true;
    }
}

void ScriptEngine::OnBeforeTileLocateCharacter(Object* tile, Object* character,
                                               bool& force_enable_overlap) {
    if (!impl_->active || !impl_->runtime || !tile || !character ||
        !impl_->HasListeners("checkBuildable")) {
        return;
    }
    const auto* get_data = impl_->runtime->TryFindMethod(character, "get_data", 0);
    Object* cdata = get_data ? impl_->runtime->Call(character, get_data) : nullptr;
    if (!cdata) return;
    std::optional<bool> allow;
    bool overlap = false;
    impl_->DispatchCheckBuildable(tile, cdata, true, "locate", allow, overlap);
    if (overlap) {
        force_enable_overlap = true;
    }
}

}  // namespace ark::engine
