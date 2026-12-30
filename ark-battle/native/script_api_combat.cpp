#include "script_engine_internal.h"

#include "custom_ep_system.h"
#include "custom_runtime.h"
#include "json_helpers.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <string>
#include <vector>

namespace ark::engine {

using il2cpp::Object;
using il2cpp::Runtime;
using Json = nlohmann::json;
using namespace script_internal;

namespace script_internal {

double DealDamageNative(Runtime& rt, BattleHookBus& bus, Object* src, Object* tgt,
                        std::int32_t dmg_type, double atk_scale, double raw_damage,
                        std::int32_t apply_way, std::int32_t attack_type) {
    if (!tgt) return 0.0;
    if (raw_damage > 0.0) {
        FP val_fp = FP::FromDouble(raw_damage);
        std::int32_t dt = dmg_type;
        std::int32_t aw = apply_way;
        std::int32_t sat = attack_type;
        FP orig_atk = val_fp;
        std::array<void*, 7> margs{&val_fp, &dt, &aw, src, tgt, &sat, &orig_atk};
        Object* mod_box = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::NewDamageModifierAfterCalc), margs);
        Modifier mod = UnboxOr<Modifier>(rt, mod_box, Modifier{});
        ScopedBattleContextSource ctx_guard(rt, src);
        const bool applied = bus.InvokeApplyModifier(tgt, mod, false);
        return (applied && !mod.IsCancelled()) ? mod.m_value.AsDouble() : 0.0;
    }
    if (src && atk_scale > 0.0) {
        const FP atk_fp = UnboxOr<FP>(rt, rt.Call(src, "get_atk"), FP::Zero());
        AttackInfo info{};
        info.damage_type = dmg_type;
        info.origin_atk = atk_fp;
        info.atk = atk_fp;
        info.atk_scale = FP::FromDouble(atk_scale);
        info.atk_addition = FP::Zero();

        bool trig_t = true;
        bool trig_s = true;
        std::array<void*, 5> cargs{tgt, src, &trig_t, &trig_s, &info};
        Object* calc_box = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::CalculateDamageWithEvent), cargs);
        FP calc_fp = UnboxOr<FP>(rt, calc_box, FP::Zero());

        std::int32_t dt = dmg_type;
        std::int32_t aw = apply_way;
        std::int32_t sat = attack_type;
        FP orig_atk = atk_fp;
        std::array<void*, 7> margs{&calc_fp, &dt, &aw, src, tgt, &sat, &orig_atk};
        Object* mod_box = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::NewDamageModifierAfterCalc), margs);
        Modifier mod = UnboxOr<Modifier>(rt, mod_box, Modifier{});
        ScopedBattleContextSource ctx_guard(rt, src);
        const bool applied = bus.InvokeApplyModifier(tgt, mod, false);
        return (applied && !mod.IsCancelled()) ? mod.m_value.AsDouble() : 0.0;
    }
    return 0.0;
}

}  // namespace script_internal

namespace {

std::int32_t ResolveElementArg(JSContext* ctx, JSValueConst arg) {
    if (JS_IsNumber(arg)) return JsToInt32(ctx, arg, 0);
    if (JS_IsString(arg)) {
        return CustomEpSystem::Instance().ResolveElementId(JsToString(ctx, arg));
    }
    return 0;
}

}  // namespace

// ============================================================================
// Entity Queries & Fast-Path Hook Watchers
// ============================================================================

JSValue ScriptApi::GetEntity(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_NULL;
        Object* ent = JsResolveEntity(ctx, *impl, *impl->runtime, argv[0]);
        return MakeEntitySnapshotJs(ctx, *impl, *impl->runtime, ent);
    });
}

// magic: 0=operators (non-token chars), 1=tokens (all tokens incl traps), 2=traps only,
//        3=hostile enemies, 4=all ally units, 5=ally movers (Enemy on SideType.ALLY)
JSValue ScriptApi::ListUnits(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv, int magic) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        ScopedJsValue arr(ctx, JS_NewArray(ctx));
        if (!impl || !impl->runtime) return arr.Release();
        auto& rt = *impl->runtime;
        Object* bc = GetBattleController(rt);
        if (!bc) return arr.Release();

        const std::uint32_t filter_host =
            ((magic == 1 || magic == 2) && argc >= 1 && !JS_IsNull(argv[0]) && !JS_IsUndefined(argv[0]))
                ? JsExtractUid(ctx, argv[0])
                : 0;

        const auto* get_um = rt.TryFindMethod(bc, "get_unitManager", 0);
        Object* um = get_um ? rt.Call(bc, get_um) : nullptr;
        const auto* get_list = um ? rt.TryFindMethod(um, (magic == 3) ? "get_enemies" : "get_characters", 0) : nullptr;
        Object* list = get_list ? rt.Call(um, get_list) : nullptr;
        if (!list) return arr.Release();

        std::vector<Object*> found;
        const auto n = UnboxOr<std::int32_t>(rt, rt.Call(list, "get_count"), 0);
        for (std::int32_t i = 0; i < n; ++i) {
            std::int32_t idx = i;
            std::array<void*, 1> a{&idx};
            Object* item = rt.Call(list, "get_Item", a);
            if (!item || !IsEntityAlive(rt, item)) continue;
            if (magic == 3) {
                found.push_back(item);
                continue;
            }
            const std::uint32_t uid = ReadUid(rt, item);
            const auto& meta = impl->GetOrCacheEntityMeta(rt, item, uid);
            if (magic == 0 && !meta.is_token && !meta.is_enemy) {
                found.push_back(item);
            } else if (magic == 1 && meta.is_token) {
                if (filter_host != 0) {
                    const auto* m_host = rt.TryFindMethod(item, "FetchHost", 0);
                    Object* host = m_host ? rt.Call(item, m_host) : nullptr;
                    if (!host || ReadUid(rt, host) != filter_host) continue;
                }
                found.push_back(item);
            } else if (magic == 2 && meta.is_trap) {
                if (filter_host != 0) {
                    const auto* m_host = rt.TryFindMethod(item, "FetchHost", 0);
                    Object* host = m_host ? rt.Call(item, m_host) : nullptr;
                    if (!host || ReadUid(rt, host) != filter_host) continue;
                }
                found.push_back(item);
            } else if (magic == 4) {
                found.push_back(item);
            } else if (magic == 5 && meta.is_enemy) {
                found.push_back(item);
            }
        }
        std::sort(found.begin(), found.end(), [&rt](Object* a, Object* b) {
            return ReadUid(rt, a) < ReadUid(rt, b);
        });

        for (std::size_t i = 0; i < found.size(); ++i) {
            JS_SetPropertyUint32(ctx, arr.val, static_cast<std::uint32_t>(i),
                                 MakeEntitySnapshotJs(ctx, *impl, rt, found[i]));
        }
        return arr.Release();
    });
}

JSValue ScriptApi::GetBlockedEnemies(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        ScopedJsValue arr(ctx, JS_NewArray(ctx));
        if (!impl || !impl->runtime || argc < 1) return arr.Release();
        auto& rt = *impl->runtime;
        Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!ent) return arr.Release();
        const auto* get_bl = rt.TryFindMethod(ent, "get_blockedEnemies", 0);
        Object* list = get_bl ? rt.Call(ent, get_bl) : nullptr;
        if (!list) return arr.Release();

        const auto n = UnboxOr<std::int32_t>(rt, rt.Call(list, "get_Count"), 0);
        for (std::int32_t i = 0; i < n; ++i) {
            std::int32_t idx = i;
            std::array<void*, 1> a{&idx};
            Object* en = rt.Call(list, "get_Item", a);
            JS_SetPropertyUint32(ctx, arr.val, static_cast<std::uint32_t>(i),
                                 MakeEntitySnapshotJs(ctx, *impl, rt, en));
        }
        return arr.Release();
    });
}

JSValue ScriptApi::GetBlocker(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_NULL;
        auto& rt = *impl->runtime;
        Object* en = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!en) return JS_NULL;
        const auto* get_bl = rt.TryFindMethod(en, "get_blocker", 0);
        Object* bl = get_bl ? rt.Call(en, get_bl) : nullptr;
        if (!bl) return JS_NULL;
        const auto* get_ent = rt.TryFindMethod(bl, "get_asEntity", 0);
        Object* as_ent = get_ent ? rt.Call(bl, get_ent) : nullptr;
        return MakeEntitySnapshotJs(ctx, *impl, rt, as_ent);
    });
}

JSValue ScriptApi::WatchAttributes(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_FALSE;
        auto& rt = *impl->runtime;
        Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!ent || !rt.HasField(rt.GetObjectClass(ent), "m_attributes")) return JS_FALSE;
        if (Object* attrs = rt.GetField<Object*>(ent, "m_attributes")) {
            impl->watched_attrs[attrs] = ReadUid(rt, ent);
            impl->SyncHotHookFlags();
            return JS_TRUE;
        }
        return JS_FALSE;
    });
}

JSValue ScriptApi::WatchBlock(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    auto* impl = ImplOf(ctx);
    if (!impl || !impl->runtime || argc < 1) return JS_FALSE;
    const std::uint32_t uid = JsExtractUid(ctx, argv[0]);
    if (uid == 0) return JS_FALSE;
    impl->watched_blockers.insert(uid);
    impl->SyncHotHookFlags();
    return JS_TRUE;
}

// ============================================================================
// Buffs & Entity State Manipulation
// ============================================================================

JSValue ScriptApi::HasBuff(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_FALSE;
        auto& rt = *impl->runtime;
        Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!ent) return JS_FALSE;
        const std::string key = JsToString(ctx, argv[1]);
        const auto* get_bc = rt.TryFindMethod(ent, "get_buffContainer", 0);
        Object* bc = get_bc ? rt.Call(ent, get_bc) : nullptr;
        if (!bc) return JS_FALSE;
        Object* ks = rt.NewString(key);
        std::array<void*, 1> a{ks};
        const bool has = UnboxOr<bool>(
            rt, rt.Call(bc, rt.FindBoundMethod(native::MethodId::BuffContainerContainsBuff), a), false);
        return JS_NewBool(ctx, has ? 1 : 0);
    });
}

JSValue ScriptApi::AddBuff(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_FALSE;
        auto& rt = *impl->runtime;
        Object* tgt = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!tgt) return JS_FALSE;
        const std::string key = JsToString(ctx, argv[1]);
        Object* src = (argc >= 3 && !JS_IsNull(argv[2]) && !JS_IsUndefined(argv[2]))
                          ? JsResolveEntity(ctx, *impl, rt, argv[2])
                          : tgt;
        if (!src) src = tgt;
        Object* bb = (argc >= 4) ? BuildBlackboardFromJs(ctx, rt, argv[3]) : nullptr;

        auto& inj = CustomRuntime::Instance().Injector();
        inj.EnsureBuffDbSynced(rt);
        Object* b = nullptr;
        if (Object* bd = inj.FindCustomBuffData(rt, key)) {
            std::array<void*, 7> args{bd, src, nullptr, bb, nullptr, nullptr, nullptr};
            b = rt.Call(tgt, rt.FindBoundMethod(native::MethodId::EntityAddBuffData), args);
        } else {
            Object* ks = rt.NewString(key);
            std::array<void*, 4> args{ks, src, nullptr, bb};
            b = rt.Call(tgt, rt.FindBoundMethod(native::MethodId::EntityAddBuffById), args);
        }
        return JS_NewBool(ctx, b != nullptr ? 1 : 0);
    });
}

JSValue ScriptApi::RemoveBuff(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_UNDEFINED;
        auto& rt = *impl->runtime;
        Object* tgt = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!tgt) return JS_UNDEFINED;
        const std::string key = JsToString(ctx, argv[1]);
        bool dec_stack = (argc >= 3 && !JS_IsUndefined(argv[2]) && !JS_IsNull(argv[2]))
                             ? (JS_ToBool(ctx, argv[2]) > 0)
                             : false;
        std::int32_t dec_cnt = (argc >= 4 && JS_IsNumber(argv[3])) ? JsToInt32(ctx, argv[3], 1) : 1;
        Object* ks = rt.NewString(key);
        bool update_map = true;
        std::array<void*, 5> args{ks, &dec_stack, &update_map, &dec_cnt, nullptr};
        rt.Call(tgt, rt.FindBoundMethod(native::MethodId::EntityRemoveBuffsByKey), args);
        return JS_UNDEFINED;
    });
}

JSValue ScriptApi::SetHp(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_UNDEFINED;
        auto& rt = *impl->runtime;
        if (Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0])) {
            bool direct = true;
            bool force = false;
            bool no_source = false;
            bool skip_reborn = false;
            if (argc >= 3 && JS_IsObject(argv[2]) && !JS_IsNull(argv[2])) {
                direct = JsReadBoolProp(ctx, argv[2], "direct", true);
                force = JsReadBoolProp(ctx, argv[2], "force", false);
                no_source = JsReadBoolProp(ctx, argv[2], "noSource", false);
                skip_reborn = JsReadBoolProp(ctx, argv[2], "skipReborn", false);
            }
            FP fp = FP::FromDouble(JsToDouble(ctx, argv[1]));
            if (direct) {
                std::array<void*, 1> a{&fp};
                rt.Call(ent, rt.FindBoundMethod(native::MethodId::EntitySetHpDirectly), a);
            } else {
                std::array<void*, 4> a{&fp, &force, &no_source, &skip_reborn};
                rt.Call(ent, "SetHpInternal", a);
            }
        }
        return JS_UNDEFINED;
    });
}

JSValue ScriptApi::SetEs(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_UNDEFINED;
        auto& rt = *impl->runtime;
        if (Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0])) {
            if (rt.HasField(rt.GetObjectClass(ent), "m_es")) {
                FP fp = FP::FromDouble(std::max(0.0, JsToDouble(ctx, argv[1])));
                rt.SetField(ent, "m_es", &fp, sizeof(fp));
            }
        }
        return JS_UNDEFINED;
    });
}

JSValue ScriptApi::SetMaxEsRatio(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_UNDEFINED;
        auto& rt = *impl->runtime;
        if (Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0])) {
            if (rt.HasField(rt.GetObjectClass(ent), "m_maxEsRatio")) {
                FP fp = FP::FromDouble(std::max(0.0, JsToDouble(ctx, argv[1])));
                rt.SetField(ent, "m_maxEsRatio", &fp, sizeof(fp));
            }
        }
        return JS_UNDEFINED;
    });
}

JSValue ScriptApi::SetMotionMode(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_UNDEFINED;
        auto& rt = *impl->runtime;
        Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (ent && IsClassOrSub(rt, ent, "Torappu.Battle", "Enemy")) {
            std::int32_t m = JsToInt32(ctx, argv[1], 0);
            std::array<void*, 1> a{&m};
            rt.Call(ent, rt.FindBoundMethod(native::MethodId::EnemyChangeMotionMode), a);
        }
        return JS_UNDEFINED;
    });
}

JSValue ScriptApi::ResetMotionMode(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_UNDEFINED;
        auto& rt = *impl->runtime;
        Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (ent && IsClassOrSub(rt, ent, "Torappu.Battle", "Enemy")) {
            rt.Call(ent, rt.FindBoundMethod(native::MethodId::EnemyResetMotionMode));
        }
        return JS_UNDEFINED;
    });
}

JSValue ScriptApi::FinishEntity(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_UNDEFINED;
        auto& rt = *impl->runtime;
        if (Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0])) {
            std::int32_t reason = (argc >= 2) ? JsToInt32(ctx, argv[1], 0) : 0;
            std::array<void*, 1> a{&reason};
            rt.Call(ent, rt.FindBoundMethod(native::MethodId::EntityFinishMe), a);
        }
        return JS_UNDEFINED;
    });
}

JSValue ScriptApi::TriggerEnemySkill(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_FALSE;
        auto& rt = *impl->runtime;
        Object* enemy = JsResolveEntity(ctx, *impl, rt, argv[0]);
        const std::string skill_key = JsToString(ctx, argv[1]);
        if (!enemy || skill_key.empty() || !IsClassOrSub(rt, enemy, "Torappu.Battle", "Enemy")) {
            return JS_FALSE;
        }

        Object* target = enemy;
        bool interrupt_current = true;
        bool assign_combat_ability = true;
        bool check_available = false;
        bool check_activate = false;
        if (argc >= 3 && JS_IsObject(argv[2]) && !JS_IsNull(argv[2])) {
            ScopedJsValue v_tgt(ctx, JS_GetPropertyStr(ctx, argv[2], "target"));
            if (!JS_IsUndefined(v_tgt.val) && !JS_IsNull(v_tgt.val)) {
                if (Object* resolved = JsResolveEntity(ctx, *impl, rt, v_tgt.val)) target = resolved;
            }
            auto read_opt_bool = [&](const char* key, bool def_val) -> bool {
                JSValue v = JS_GetPropertyStr(ctx, argv[2], key);
                bool out = def_val;
                if (!JS_IsUndefined(v) && !JS_IsNull(v)) out = (JS_ToBool(ctx, v) != 0);
                JS_FreeValue(ctx, v);
                return out;
            };
            interrupt_current = read_opt_bool("interruptCurrent", true);
            assign_combat_ability = read_opt_bool("assignCombatAbility", true);
            check_available = read_opt_bool("checkAvailable", false);
            check_activate = read_opt_bool("checkActivate", false);
        }

        Object* skill_found = nullptr;
        std::array<void*, 3> fargs{rt.NewString(skill_key), &skill_found, &check_activate};
        const bool found = UnboxOr<bool>(
            rt, rt.Call(enemy, rt.FindBoundMethod(native::MethodId::EnemyTryFindFirstEnabledEnemySkill), fargs),
            false);
        if (!found || !skill_found) return JS_FALSE;

        if (check_available) {
            const bool avail = UnboxOr<bool>(
                rt, rt.Call(skill_found, rt.FindBoundMethod(native::MethodId::EnemySkillCheckAvailable)),
                false);
            if (!avail) return JS_FALSE;
        }

        Object* ab = rt.Call(skill_found, rt.FindBoundMethod(native::MethodId::EnemySkillGetAbility));
        if (!ab) return JS_FALSE;

        if (interrupt_current) {
            Object* last_ab = rt.Call(
                enemy, rt.FindBoundMethod(native::MethodId::EnemyGetLastAttackOrCombatAbility));
            if (last_ab && last_ab != ab) {
                const bool casting = UnboxOr<bool>(rt, rt.Call(last_ab, "get_isCasting"), false);
                if (casting) {
                    std::int32_t reason = 1;  // Ability.FinishReason.INTERRUPTED
                    bool reset_cd = false;
                    std::array<void*, 2> dargs{&reason, &reset_cd};
                    rt.Call(last_ab, rt.FindBoundMethod(native::MethodId::AbilityDoFinish), dargs);
                }
            }
        }

        std::array<void*, 4> targs{ab, target, skill_found, &assign_combat_ability};
        const bool ok = UnboxOr<bool>(
            rt, rt.Call(enemy, rt.FindBoundMethod(native::MethodId::EnemyTriggerEnemySkill), targs), false);
        return JS_NewBool(ctx, ok ? 1 : 0);
    });
}

// ============================================================================
// Combat Actions (Damage, Heal, SP, KnockBack, EP)
// ============================================================================

JSValue ScriptApi::DealDamage(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || !impl->bus || argc < 4) return JS_NewFloat64(ctx, 0.0);
        auto& rt = *impl->runtime;
        Object* src = JsResolveEntity(ctx, *impl, rt, argv[0]);
        Object* tgt = JsResolveEntity(ctx, *impl, rt, argv[1]);
        if (!src || !tgt) return JS_NewFloat64(ctx, 0.0);

        const std::int32_t dmg_type = JsToInt32(ctx, argv[2], 1);
        const double atk_scale = JsToDouble(ctx, argv[3], 1.0);
        const std::int32_t apply_way = (argc >= 5) ? JsToInt32(ctx, argv[4], 3) : 3;
        const std::int32_t atk_type = (argc >= 6) ? JsToInt32(ctx, argv[5], 8) : 8;

        const double dealt =
            DealDamageNative(rt, *impl->bus, src, tgt, dmg_type, atk_scale, 0.0, apply_way, atk_type);
        return JS_NewFloat64(ctx, dealt);
    });
}

JSValue ScriptApi::DealRawDamage(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || !impl->bus || argc < 4) return JS_NewFloat64(ctx, 0.0);
        auto& rt = *impl->runtime;
        Object* src = JsResolveEntity(ctx, *impl, rt, argv[0]);
        Object* tgt = JsResolveEntity(ctx, *impl, rt, argv[1]);
        if (!tgt) return JS_NewFloat64(ctx, 0.0);

        std::int32_t dt = JsToInt32(ctx, argv[2], 3);
        FP val_fp = FP::FromDouble(JsToDouble(ctx, argv[3], 0.0));
        std::int32_t aw = (argc >= 5) ? JsToInt32(ctx, argv[4], 3) : 3;
        std::int32_t sat = (argc >= 6) ? JsToInt32(ctx, argv[5], 8) : 8;
        const bool skip_ev = (argc >= 7) && (JS_ToBool(ctx, argv[6]) != 0);

        FP orig_atk = val_fp;
        std::array<void*, 7> margs{&val_fp, &dt, &aw, src, tgt, &sat, &orig_atk};
        Object* mod_box = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::NewDamageModifierAfterCalc), margs);
        Modifier mod = UnboxOr<Modifier>(rt, mod_box, Modifier{});
        if (skip_ev) mod.shared_flag_mask |= Modifier::kSkipModifierEventFlag;
        ScopedBattleContextSource ctx_guard(rt, src);
        const bool applied = impl->bus->InvokeApplyModifier(tgt, mod, false);
        return JS_NewFloat64(ctx, (applied && !mod.IsCancelled()) ? mod.m_value.AsDouble() : 0.0);
    });
}

JSValue ScriptApi::DealElementDamage(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || !impl->bus || argc < 4) return JS_NewFloat64(ctx, 0.0);
        auto& rt = *impl->runtime;
        Object* src = JsResolveEntity(ctx, *impl, rt, argv[0]);
        Object* tgt = JsResolveEntity(ctx, *impl, rt, argv[1]);
        std::int32_t el = JsToInt32(ctx, argv[2], 0);
        const double val = JsToDouble(ctx, argv[3], 0.0);
        const bool apply_res = (argc >= 5 && !JS_IsUndefined(argv[4]) && !JS_IsNull(argv[4]))
                                   ? (JS_ToBool(ctx, argv[4]) != 0)
                                   : true;
        if (!src || !tgt || el == 0 || val <= 0.0) return JS_NewFloat64(ctx, 0.0);

        std::array<void*, 1> valid_args{tgt};
        const bool valid = UnboxOr<bool>(
            rt, rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::CheckElementModifierValid), valid_args),
            false);
        if (!valid) return JS_NewFloat64(ctx, 0.0);

        FP ep_fp = FP::FromDouble(val);
        if (apply_res) {
            std::array<void*, 2> cargs{&ep_fp, tgt};
            Object* calc_box =
                rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::CalculateElementDamageValue), cargs);
            ep_fp = UnboxOr<FP>(rt, calc_box, ep_fp);
        }
        if (ep_fp.raw <= 0) return JS_NewFloat64(ctx, 0.0);

        std::array<void*, 4> args{&ep_fp, src, tgt, &el};
        Object* mod_box =
            rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::NewElementDamageModifierAfterCalc), args);
        Modifier mod = UnboxOr<Modifier>(rt, mod_box, Modifier{});
        ScopedBattleContextSource ctx_guard(rt, src);
        const bool applied = impl->bus->InvokeApplyModifier(tgt, mod, false);
        if (!applied || mod.IsCancelled()) return JS_NewFloat64(ctx, 0.0);
        const double real_abs = std::abs(mod.real_delta.AsDouble());
        return JS_NewFloat64(ctx, (real_abs > 0.0) ? real_abs : mod.m_value.AsDouble());
    });
}

JSValue ScriptApi::RegisterElement(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || argc < 1 || !JS_IsObject(argv[0]) || JS_IsNull(argv[0])) {
            return JS_NewInt32(ctx, 0);
        }
        const Json spec = JsValueToJson(ctx, argv[0]);
        if (!spec.is_object() || !spec.contains("key") || !spec["key"].is_string()) {
            return JS_NewInt32(ctx, 0);
        }
        CustomElementDef def{};
        def.key = json::StrField(spec, "key");
        if (spec.contains("charBreakDuration") && spec["charBreakDuration"].is_number()) {
            def.char_break_duration = std::max(0.0f, json::FloatField(spec, "charBreakDuration", 10.0f));
        }
        if (spec.contains("enemyBreakDuration") && spec["enemyBreakDuration"].is_number()) {
            def.enemy_break_duration = std::max(0.0f, json::FloatField(spec, "enemyBreakDuration", 10.0f));
        }
        if (spec.contains("maxEpOverride") && spec["maxEpOverride"].is_number()) {
            def.max_ep_override = json::DoubleField(spec, "maxEpOverride");
        }
        if (spec.contains("breakDamage") && spec["breakDamage"].is_number()) {
            const double d = json::DoubleField(spec, "breakDamage");
            def.char_break_damage = d;
            def.enemy_break_damage = d;
        }
        if (spec.contains("charBreakDamage") && spec["charBreakDamage"].is_number()) {
            def.char_break_damage = json::DoubleField(spec, "charBreakDamage");
        }
        if (spec.contains("enemyBreakDamage") && spec["enemyBreakDamage"].is_number()) {
            def.enemy_break_damage = json::DoubleField(spec, "enemyBreakDamage");
        }
        if (spec.contains("breakDamageType") && spec["breakDamageType"].is_number()) {
            def.break_damage_type = json::IntField(spec, "breakDamageType", 5);
        }
        def.healable = json::BoolField(spec, "healable", def.healable);
        def.natural_recovery = json::BoolField(spec, "naturalRecovery", def.natural_recovery);
        def.respect_ep_resistance = json::BoolField(spec, "respectEpResistance", def.respect_ep_resistance);
        def.has_ui_color = json::TryColorField(spec, "uiColor", def.ui_color);
        def.has_ui_break_color = json::TryColorField(spec, "uiBreakColor", def.ui_break_color);
        if (!def.has_ui_break_color && def.has_ui_color) {
            def.ui_break_color = def.ui_color;
            def.has_ui_break_color = true;
        }
        def.ui_icon_path = json::StrField(spec, "uiIconPath");
        def.char_break_buffs = json::StrArrayField(spec, "charBreakBuffs");
        def.enemy_break_buffs = json::StrArrayField(spec, "enemyBreakBuffs");
        return JS_NewInt32(ctx, CustomEpSystem::Instance().RegisterElement(std::move(def)));
    });
}

JSValue ScriptApi::SetIndependentEpBars(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || argc < 1) return JS_UNDEFINED;
        const bool enabled = JS_ToBool(ctx, argv[0]) != 0;
        if (argc >= 2 && !JS_IsNull(argv[1]) && !JS_IsUndefined(argv[1])) {
            std::uint32_t uid = JsExtractUid(ctx, argv[1]);
            if (uid == 0 && impl->runtime) {
                if (Object* ent = JsResolveEntity(ctx, *impl, *impl->runtime, argv[1])) {
                    uid = ReadUid(*impl->runtime, ent);
                }
            }
            if (uid != 0) {
                CustomEpSystem::Instance().SetIndependentBarsForEntity(uid, enabled);
            }
        } else {
            CustomEpSystem::Instance().SetIndependentBarsGlobal(enabled);
        }
        return JS_UNDEFINED;
    });
}

JSValue ScriptApi::DealCustomElementDamage(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || !impl->bus || argc < 4) return JS_NewFloat64(ctx, 0.0);
        auto& rt = *impl->runtime;
        Object* src = JsResolveEntity(ctx, *impl, rt, argv[0]);
        Object* tgt = JsResolveEntity(ctx, *impl, rt, argv[1]);
        const std::int32_t elem_id = ResolveElementArg(ctx, argv[2]);
        const double raw_val = JsToDouble(ctx, argv[3], 0.0);
        if (!tgt || elem_id <= 0 || raw_val <= 0.0) return JS_NewFloat64(ctx, 0.0);
        std::optional<bool> apply_res;
        if (argc >= 5 && !JS_IsUndefined(argv[4]) && !JS_IsNull(argv[4])) {
            apply_res = (JS_ToBool(ctx, argv[4]) != 0);
        }
        const double dealt = CustomEpSystem::Instance().DealElementDamage(
            rt, src ? src : tgt, tgt, elem_id, raw_val, apply_res);
        return JS_NewFloat64(ctx, dealt);
    });
}

JSValue ScriptApi::DealElementHeal(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || !impl->bus || argc < 3) return JS_NewFloat64(ctx, 0.0);
        auto& rt = *impl->runtime;
        Object* src = JsResolveEntity(ctx, *impl, rt, argv[0]);
        Object* tgt = JsResolveEntity(ctx, *impl, rt, argv[1]);
        const double val = JsToDouble(ctx, argv[2], 0.0);
        const bool is_cont = (argc >= 4) ? (JS_ToBool(ctx, argv[3]) != 0) : false;
        if (!tgt || val <= 0.0) return JS_NewFloat64(ctx, 0.0);
        const double healed = CustomEpSystem::Instance().DealElementHeal(
            rt, src ? src : tgt, tgt, val, is_cont);
        return JS_NewFloat64(ctx, healed);
    });
}

JSValue ScriptApi::ReduceEpBreakCooldown(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_FALSE;
        auto& rt = *impl->runtime;
        Object* tgt = JsResolveEntity(ctx, *impl, rt, argv[0]);
        const double delta = JsToDouble(ctx, argv[1], 0.0);
        if (!tgt || delta <= 0.0) return JS_FALSE;
        return JS_NewBool(ctx, CustomEpSystem::Instance().ReduceBreakCooldown(rt, tgt, delta) ? 1 : 0);
    });
}

JSValue ScriptApi::GetEpState(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_NULL;
        auto& rt = *impl->runtime;
        Object* tgt = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!tgt) return JS_NULL;
        const std::string dump = CustomEpSystem::Instance().BuildEntityEpStateJson(rt, tgt).dump();
        return JS_ParseJSON(ctx, dump.data(), dump.size(), "<ark.getEpState>");
    });
}

JSValue ScriptApi::IsInElementBreak(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_FALSE;
        auto& rt = *impl->runtime;
        Object* tgt = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!tgt) return JS_FALSE;
        const std::uint32_t uid = ReadUid(rt, tgt);
        auto& ep_sys = CustomEpSystem::Instance();
        if (argc < 2 || JS_IsNull(argv[1]) || JS_IsUndefined(argv[1])) {
            const bool vanilla_flag = UnboxOr<bool>(rt, rt.Call(tgt, "get_isInEpBreakRecovery"), false);
            return JS_NewBool(ctx, (vanilla_flag || ep_sys.IsAnyElementBreaking(uid)) ? 1 : 0);
        }
        const std::int32_t elem_id = ResolveElementArg(ctx, argv[1]);
        if (elem_id <= 0) return JS_FALSE;
        if (elem_id >= 1 && elem_id <= 5 && !ep_sys.IsIndependentBars(rt, tgt, uid)) {
            const bool vanilla_flag = UnboxOr<bool>(rt, rt.Call(tgt, "get_isInEpBreakRecovery"), false);
            const std::int32_t rec = UnboxOr<std::int32_t>(rt, rt.Call(tgt, "get_epRecoveryType"), 0);
            return JS_NewBool(ctx, (vanilla_flag && rec == elem_id) ? 1 : 0);
        }
        return JS_NewBool(ctx, ep_sys.IsElementBreaking(uid, elem_id) ? 1 : 0);
    });
}

JSValue ScriptApi::Heal(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || !impl->bus || argc < 3) return JS_UNDEFINED;
        auto& rt = *impl->runtime;
        Object* src = JsResolveEntity(ctx, *impl, rt, argv[0]);
        Object* tgt = JsResolveEntity(ctx, *impl, rt, argv[1]);
        const double val = JsToDouble(ctx, argv[2], 0.0);
        if (!tgt || val <= 0.0) return JS_UNDEFINED;
        if (!src) src = tgt;
        FP fp = FP::FromDouble(val);
        bool is_cont = false;
        std::array<void*, 4> a{&fp, src, tgt, &is_cont};
        Object* box = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::NewHealModifier), a);
        Modifier mod = UnboxOr<Modifier>(rt, box, Modifier{});
        impl->bus->InvokeApplyModifier(tgt, mod, false);
        return JS_UNDEFINED;
    });
}

JSValue ScriptApi::ModifySp(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || !impl->bus || argc < 3) return JS_UNDEFINED;
        auto& rt = *impl->runtime;
        Object* src = JsResolveEntity(ctx, *impl, rt, argv[0]);
        Object* tgt = JsResolveEntity(ctx, *impl, rt, argv[1]);
        const double val = JsToDouble(ctx, argv[2], 0.0);
        if (!tgt) return JS_UNDEFINED;
        if (!src) src = tgt;
        FP fp = FP::FromDouble(val);
        std::array<void*, 3> a{&fp, src, tgt};
        Object* box = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::NewSpModifier), a);
        Modifier mod = UnboxOr<Modifier>(rt, box, Modifier{});
        impl->bus->InvokeApplyModifier(tgt, mod, false);
        return JS_UNDEFINED;
    });
}

JSValue ScriptApi::KnockBack(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 4) return JS_NewFloat64(ctx, 0.0);
        auto& rt = *impl->runtime;
        Object* tgt = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!tgt || !IsEntityAlive(rt, tgt) || !IsClassOrSub(rt, tgt, "Torappu.Battle", "Enemy")) {
            return JS_NewFloat64(ctx, 0.0);
        }

        const double dx = JsToDouble(ctx, argv[1], 0.0);
        const double dy = JsToDouble(ctx, argv[2], 0.0);
        const double len = std::sqrt(dx * dx + dy * dy);
        if (len <= 1e-6) return JS_NewFloat64(ctx, 0.0);

        std::int32_t force_level = JsToInt32(ctx, argv[3], 1);
        bool change_face = false;
        bool has_raw_force = false;
        float raw_force = 0.0f;
        if (argc >= 5 && JS_IsObject(argv[4]) && !JS_IsNull(argv[4])) {
            change_face = JsReadBoolProp(ctx, argv[4], "changeFace", false);
            JSValue rf = JS_GetPropertyStr(ctx, argv[4], "rawForce");
            if (JS_IsNumber(rf)) {
                has_raw_force = true;
                raw_force = static_cast<float>(JsToDouble(ctx, rf, 0.0));
            }
            JS_FreeValue(ctx, rf);
        }

        float force = raw_force;
        if (!has_raw_force) {
            std::int32_t mass = UnboxOr<std::int32_t>(
                rt, rt.Call(tgt, rt.FindBoundMethod(native::MethodId::EnemyGetMassLevel)), 0);
            std::array<void*, 2> fargs{&force_level, &mass};
            force = UnboxOr<float>(
                rt, rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::BattleFormulaCalculatePushForce), fargs),
                0.0f);
        }
        if (force <= 0.0f) return JS_NewFloat64(ctx, 0.0);
        native::Vector2 dir{static_cast<float>(dx / len), static_cast<float>(dy / len)};
        std::array<void*, 3> kargs{&dir, &force, &change_face};
        rt.Call(tgt, rt.FindBoundMethod(native::MethodId::EnemyKnockBack), kargs);
        return JS_NewFloat64(ctx, static_cast<double>(force));
    });
}

// ============================================================================
// Allegiance / Category Switching & Reflection Escape Hatch
// ============================================================================

JSValue ScriptApi::SwitchSide(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_FALSE;
        auto& rt = *impl->runtime;
        Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!ent) return JS_FALSE;
        std::int32_t side = JsToInt32(ctx, argv[1], 1);
        std::array<void*, 1> sargs{&side};
        rt.Call(ent, rt.FindBoundMethod(native::MethodId::UnitSwitchSide), sargs);
        if (Object* bc = GetBattleController(rt)) {
            if (Object* um = rt.Call(bc, "get_unitManager")) {
                std::array<void*, 1> uargs{ent};
                rt.Call(um, rt.FindBoundMethod(native::MethodId::UnitManagerUnregister), uargs);
                rt.Call(um, rt.FindBoundMethod(native::MethodId::UnitManagerRegister), uargs);
            }
        }
        return JS_TRUE;
    });
}

JSValue ScriptApi::SetEnemyBlockMask(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_FALSE;
        auto& rt = *impl->runtime;
        Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!ent || !IsClassOrSub(rt, ent, "Torappu.Battle", "Enemy")) return JS_FALSE;
        std::int32_t mask = JsToInt32(ctx, argv[1], 2);
        rt.SetField(ent, "_specificBlockMask", &mask, sizeof(mask));
        return JS_TRUE;
    });
}

JSValue ScriptApi::SwitchCategory(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_FALSE;
        auto& rt = *impl->runtime;
        Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0]);
        std::int32_t cat = JsToInt32(ctx, argv[1], 1);
        if (!ent || !IsClassOrSub(rt, ent, "Torappu.Battle", "Token")) return JS_FALSE;
        std::array<void*, 1> args{&cat};
        rt.Call(ent, rt.FindBoundMethod(native::MethodId::TokenSwitchCategory), args);
        impl->entity_meta_cache.erase(ReadUid(rt, ent));
        return JS_TRUE;
    });
}

JSValue ScriptApi::GetFieldNumber(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_NULL;
        auto& rt = *impl->runtime;
        Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!ent) return JS_NULL;
        const std::string fname = JsToString(ctx, argv[1]);
        auto* cls = rt.GetObjectClass(ent);
        if (!rt.HasField(cls, fname)) return JS_NULL;
        auto* fcls = rt.FieldClass(cls, fname);
        if (!rt.IsValueType(fcls)) return JS_NULL;
        const std::string tname = rt.ClassName(fcls);
        if (tname == "Torappu.FP") return JS_NewFloat64(ctx, rt.GetField<FP>(ent, fname).AsDouble());
        if (tname == "System.Single") return JS_NewFloat64(ctx, static_cast<double>(rt.GetField<float>(ent, fname)));
        if (tname == "System.Double") return JS_NewFloat64(ctx, rt.GetField<double>(ent, fname));
        if (tname == "System.Boolean") return JS_NewInt32(ctx, rt.GetField<bool>(ent, fname) ? 1 : 0);
        const std::size_t sz = rt.ValueSize(fcls);
        if (sz == 1) return JS_NewInt32(ctx, static_cast<std::int32_t>(rt.GetField<std::uint8_t>(ent, fname)));
        if (sz == 2) return JS_NewInt32(ctx, static_cast<std::int32_t>(rt.GetField<std::int16_t>(ent, fname)));
        if (sz == 4) return JS_NewInt32(ctx, rt.GetField<std::int32_t>(ent, fname));
        if (sz == 8) return JS_NewFloat64(ctx, static_cast<double>(rt.GetField<std::int64_t>(ent, fname)));
        return JS_NULL;
    });
}

JSValue ScriptApi::SetFieldNumber(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 3) return JS_FALSE;
        auto& rt = *impl->runtime;
        Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!ent) return JS_FALSE;
        const std::string fname = JsToString(ctx, argv[1]);
        const double val = JsToDouble(ctx, argv[2], 0.0);
        auto* cls = rt.GetObjectClass(ent);
        if (!rt.HasField(cls, fname)) return JS_FALSE;
        auto* fcls = rt.FieldClass(cls, fname);
        if (!rt.IsValueType(fcls)) return JS_FALSE;
        const std::string tname = rt.ClassName(fcls);
        if (tname == "Torappu.FP") {
            FP fp = FP::FromDouble(val);
            rt.SetField(ent, fname, &fp, sizeof(fp));
            return JS_TRUE;
        }
        if (tname == "System.Single") {
            float f = static_cast<float>(val);
            rt.SetField(ent, fname, &f, sizeof(f));
            return JS_TRUE;
        }
        if (tname == "System.Double") {
            rt.SetField(ent, fname, &val, sizeof(val));
            return JS_TRUE;
        }
        if (tname == "System.Boolean") {
            bool b = (val != 0.0);
            rt.SetField(ent, fname, &b, sizeof(b));
            return JS_TRUE;
        }
        const std::size_t sz = rt.ValueSize(fcls);
        if (sz == 1) {
            auto v = static_cast<std::uint8_t>(val);
            rt.SetField(ent, fname, &v, sizeof(v));
            return JS_TRUE;
        }
        if (sz == 4) {
            auto v = static_cast<std::int32_t>(val);
            rt.SetField(ent, fname, &v, sizeof(v));
            return JS_TRUE;
        }
        return JS_FALSE;
    });
}

JSValue ScriptApi::GetFieldString(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_NULL;
        auto& rt = *impl->runtime;
        Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!ent) return JS_NULL;
        const std::string fname = JsToString(ctx, argv[1]);
        auto* cls = rt.GetObjectClass(ent);
        if (!rt.HasField(cls, fname)) return JS_NULL;
        auto* fcls = rt.FieldClass(cls, fname);
        if (rt.IsValueType(fcls)) return JS_NULL;
        Object* s = rt.GetField<Object*>(ent, fname);
        const std::string out = ReadStrOr(rt, s);
        return JS_NewStringLen(ctx, out.data(), out.size());
    });
}

}  // namespace ark::engine
