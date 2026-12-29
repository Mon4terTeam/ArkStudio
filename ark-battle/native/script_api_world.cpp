#include "script_engine_internal.h"

#include "custom_runtime.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <string>
#include <unordered_set>
#include <utility>
#include <vector>

namespace ark::engine {

using il2cpp::Object;
using il2cpp::Runtime;
using namespace script_internal;

namespace {

Object* GetSide0Deck(Runtime& rt) {
    Object* bc = GetBattleController(rt);
    if (!bc) return nullptr;
    std::int32_t side0 = 0;
    std::array<void*, 1> dargs{&side0};
    return rt.Call(bc, rt.FindBoundMethod(native::MethodId::GetSideDeck), dargs);
}

std::int32_t QuerySide0Int(Runtime& rt, native::MethodId method_id) {
    Object* bc = GetBattleController(rt);
    if (!bc) return 0;
    std::int32_t side0 = 0;
    std::array<void*, 1> a{&side0};
    return UnboxOr<std::int32_t>(rt, rt.Call(bc, rt.FindBoundMethod(method_id), a), 0);
}

Object* ResolveMapTile(Runtime& rt, std::int32_t row, std::int32_t col, Object** out_map = nullptr) {
    if (out_map) *out_map = nullptr;
    Object* bc = GetBattleController(rt);
    Object* map = bc ? rt.Call(bc, "get_map") : nullptr;
    if (!map) return nullptr;
    if (out_map) *out_map = map;
    std::int32_t mw = 0;
    std::int32_t mh = 0;
    if (!ReadMapSize(rt, map, mw, mh) || row < 0 || row >= mh || col < 0 || col >= mw) return nullptr;
    std::array<void*, 2> targs{&row, &col};
    return rt.Call(map, rt.FindBoundMethod(native::MethodId::MapGetTile), targs);
}

void UpdateBothMapRoutes(Runtime& rt, Object* map) {
    std::int32_t walk = 0;
    std::int32_t fly = 1;
    std::array<void*, 1> wargs{&walk};
    std::array<void*, 1> fargs{&fly};
    const auto* update_fn = rt.FindBoundMethod(native::MethodId::MapUpdateRoutes);
    rt.Call(map, update_fn, wargs);
    rt.Call(map, update_fn, fargs);
}

Object* FindEntityAbility(Runtime& rt, Object* ent) {
    if (!ent) return nullptr;
    auto* cls = rt.GetObjectClass(ent);
    auto* basic_atk_cls = rt.TryFindClass("Torappu.Battle.Abilities", "AbstractBasicAttack");
    const auto is_basic_attack = [&](Object* ab) -> bool {
        return ab && basic_atk_cls && rt.IsInstance(ab, basic_atk_cls);
    };
    Object* fallback_basic = nullptr;

    // 1. Primary: Entity.m_abilities (ListSet<Ability>) — prefer a non-AbstractBasicAttack
    //    ability so script-spawned projectiles (e.g. ChainLightningHitBehaviour) never
    //    mutate Combat/Attack's shared ApplyDamage node via Projectile.ApplyAtkScaleToDamageNode!
    if (rt.HasField(cls, "m_abilities")) {
        if (Object* ls = rt.GetField<Object*>(ent, "m_abilities")) {
            const auto cnt = UnboxOr<std::int32_t>(rt, rt.Call(ls, "get_count"), 0);
            for (std::int32_t i = 0; i < cnt; ++i) {
                std::int32_t idx = i;
                std::array<void*, 1> a{&idx};
                if (Object* ab = rt.Call(ls, "get_Item", a)) {
                    if (!is_basic_attack(ab)) return ab;
                    if (!fallback_basic) fallback_basic = ab;
                }
            }
        }
    }
    // 2. Character.get_traitAbility()
    if (IsClassOrSub(rt, ent, "Torappu.Battle", "Character")) {
        if (const auto* get_trait = rt.TryFindMethod(ent, "get_traitAbility", 0)) {
            if (Object* tr = rt.Call(ent, get_trait)) return tr;
        }
    }
    // 3. Entity.m_cachedAbilities (List<Ability>)
    if (rt.HasField(cls, "m_cachedAbilities")) {
        if (Object* list = rt.GetField<Object*>(ent, "m_cachedAbilities")) {
            const auto cnt = UnboxOr<std::int32_t>(rt, rt.Call(list, "get_Count"), 0);
            for (std::int32_t i = 0; i < cnt; ++i) {
                std::int32_t idx = i;
                std::array<void*, 1> a{&idx};
                if (Object* ab = rt.Call(list, "get_Item", a)) {
                    if (!is_basic_attack(ab)) return ab;
                    if (!fallback_basic) fallback_basic = ab;
                }
            }
        }
    }
    return fallback_basic;
}

float SampleTileLocateHeight(Runtime& rt, Object* map, double x, double y) {
    if (!map) return 0.0f;
    std::int32_t mw = 0;
    std::int32_t mh = 0;
    if (!ReadMapSize(rt, map, mw, mh)) return 0.0f;
    std::int32_t r = TileCoordFromPos(y);
    std::int32_t c = TileCoordFromPos(x);
    if (r < 0 || r >= mh || c < 0 || c >= mw) return 0.0f;
    std::array<void*, 2> targs{&r, &c};
    if (Object* tile = rt.Call(map, rt.FindBoundMethod(native::MethodId::MapGetTile), targs)) {
        return UnboxOr<float>(rt, rt.Call(tile, "get_locateHeight"), 0.0f);
    }
    return 0.0f;
}

bool ParseJsPosObject(JSContext* ctx, JSValueConst val,
                      double& out_x, double& out_y,
                      bool& out_is_grid,
                      bool& out_has_height, double& out_height,
                      bool& out_has_z, double& out_z) noexcept {
    if (!JS_IsObject(val) || JS_IsNull(val)) return false;
    JSValue rv = JS_GetPropertyStr(ctx, val, "row");
    JSValue cv = JS_GetPropertyStr(ctx, val, "col");
    JSValue xv = JS_GetPropertyStr(ctx, val, "x");
    JSValue yv = JS_GetPropertyStr(ctx, val, "y");
    JSValue hv = JS_GetPropertyStr(ctx, val, "height");
    JSValue zv = JS_GetPropertyStr(ctx, val, "z");

    const bool has_rc = JS_IsNumber(rv) && JS_IsNumber(cv);
    const bool has_xy = JS_IsNumber(xv) && JS_IsNumber(yv);
    out_has_height = JS_IsNumber(hv);
    out_has_z = JS_IsNumber(zv);
    out_height = out_has_height ? JsToDouble(ctx, hv, 0.0) : 0.0;
    out_z = out_has_z ? JsToDouble(ctx, zv, 0.0) : 0.0;

    bool ok = false;
    if (has_rc) {
        out_y = JsToDouble(ctx, rv, 0.0);
        out_x = JsToDouble(ctx, cv, 0.0);
        out_is_grid = true;
        ok = true;
    } else if (has_xy) {
        out_x = JsToDouble(ctx, xv, 0.0);
        out_y = JsToDouble(ctx, yv, 0.0);
        out_is_grid = false;
        ok = true;
    }

    JS_FreeValue(ctx, rv);
    JS_FreeValue(ctx, cv);
    JS_FreeValue(ctx, xv);
    JS_FreeValue(ctx, yv);
    JS_FreeValue(ctx, hv);
    JS_FreeValue(ctx, zv);
    return ok;
}

bool ResolveJsWorldPos(JSContext* ctx, ScriptEngine::Impl& impl, Runtime& rt, Object* map,
                       JSValueConst val, std::int32_t mount_point, double height_offset,
                       native::Vector3& out_world, Object*& out_entity) {
    out_entity = nullptr;
    if (Object* ent = JsResolveEntity(ctx, impl, rt, val)) {
        out_entity = ent;
        bool got_world = false;
        native::Vector3 wp{};
        if (mount_point >= 0 && IsClassOrSub(rt, ent, "Torappu.Battle", "Entity")) {
            std::int32_t mp_type = mount_point;
            std::array<void*, 1> margs{&mp_type};
            if (Object* mp = rt.Call(
                    ent, rt.FindBoundMethod(native::MethodId::EntityGetMountPointForEffect), margs)) {
                if (UnboxOr<bool>(rt, rt.Call(mp, "get_isValid"), false)) {
                    wp = UnboxOr<native::Vector3>(rt, rt.Call(mp, "get_worldPosition"), {});
                    got_world = true;
                }
            }
        }
        if (!got_world) {
            wp = UnboxOr<native::Vector3>(rt, rt.Call(ent, "get_worldPosition"), {});
        }
        if (std::abs(height_offset) > 1e-5 && map) {
            native::Vector3 m0{0.0f, 0.0f, 0.0f};
            native::Vector3 m1{0.0f, 0.0f, static_cast<float>(-height_offset)};
            std::array<void*, 1> a0{&m0};
            std::array<void*, 1> a1{&m1};
            const auto* map_v3_fn = rt.FindBoundMethod(native::MethodId::MapMapToWorldPositionV3);
            const auto w0 = UnboxOr<native::Vector3>(rt, rt.Call(map, map_v3_fn, a0), {});
            const auto w1 = UnboxOr<native::Vector3>(rt, rt.Call(map, map_v3_fn, a1), {});
            wp.x += (w1.x - w0.x);
            wp.y += (w1.y - w0.y);
            wp.z += (w1.z - w0.z);
        }
        out_world = wp;
        return true;
    }
    double mx = 0.0;
    double my = 0.0;
    bool is_grid = false;
    bool has_h = false;
    double h_val = 0.0;
    bool has_z = false;
    double z_val = 0.0;
    if (!ParseJsPosObject(ctx, val, mx, my, is_grid, has_h, h_val, has_z, z_val) || !map) {
        return false;
    }
    float mz = 0.0f;
    if (has_z) {
        mz = static_cast<float>(z_val - height_offset);
    } else if (has_h) {
        mz = static_cast<float>(-(h_val + height_offset));
    } else {
        const float tile_h = SampleTileLocateHeight(rt, map, mx, my);
        mz = -(tile_h + static_cast<float>(height_offset));
    }
    native::Vector3 map_v3{static_cast<float>(mx), static_cast<float>(my), mz};
    std::array<void*, 1> margs{&map_v3};
    out_world = UnboxOr<native::Vector3>(
        rt, rt.Call(map, rt.FindBoundMethod(native::MethodId::MapMapToWorldPositionV3), margs), {});
    return true;
}

bool ExtractJsMapXY(JSContext* ctx, ScriptEngine::Impl& impl, Runtime& rt, JSValueConst val,
                    double& out_x, double& out_y) {
    if (Object* ent = JsResolveEntity(ctx, impl, rt, val)) {
        const auto p = UnboxOr<native::Vector2>(rt, rt.Call(ent, "get_mapPosition"), {});
        out_x = static_cast<double>(p.x);
        out_y = static_cast<double>(p.y);
        return true;
    }
    bool is_grid = false;
    bool has_h = false;
    double h_val = 0.0;
    bool has_z = false;
    double z_val = 0.0;
    return ParseJsPosObject(ctx, val, out_x, out_y, is_grid, has_h, h_val, has_z, z_val);
}

Object* ResolveJsLocatable(JSContext* ctx, ScriptEngine::Impl& impl, Runtime& rt, Object* map,
                           JSValueConst val, native::Vector2 face_hint) {
    if (Object* ent = JsResolveEntity(ctx, impl, rt, val)) {
        return ent;
    }
    double mx = 0.0;
    double my = 0.0;
    bool is_grid = false;
    bool has_h = false;
    double h_val = 0.0;
    bool has_z = false;
    double z_val = 0.0;
    if (!ParseJsPosObject(ctx, val, mx, my, is_grid, has_h, h_val, has_z, z_val)) {
        return nullptr;
    }
    if (is_grid && !has_h && !has_z && map &&
        std::abs(mx - std::round(mx)) < 1e-4 && std::abs(my - std::round(my)) < 1e-4) {
        std::int32_t mw = 0;
        std::int32_t mh = 0;
        std::int32_t r = static_cast<std::int32_t>(std::llround(my));
        std::int32_t c = static_cast<std::int32_t>(std::llround(mx));
        if (ReadMapSize(rt, map, mw, mh) && r >= 0 && r < mh && c >= 0 && c < mw) {
            std::array<void*, 2> targs{&r, &c};
            if (Object* tile = rt.Call(map, rt.FindBoundMethod(native::MethodId::MapGetTile), targs)) {
                return tile;
            }
        }
    }
    auto* fp_cls = rt.TryFindClass("Torappu.Battle", "FixedPosition");
    if (!fp_cls) return nullptr;
    Object* fp = rt.New(fp_cls, false);
    native::Vector2 mp{static_cast<float>(mx), static_cast<float>(my)};
    float h = has_h ? static_cast<float>(h_val)
                    : (has_z ? static_cast<float>(-z_val) : SampleTileLocateHeight(rt, map, mx, my));
    std::array<void*, 3> fargs{&mp, &face_hint, &h};
    rt.Call(fp, rt.FindBoundMethod(native::MethodId::FixedPositionCtorMapFaceHeight), fargs);
    return fp;
}

JSValue SpawnProjectileInternal(JSContext* ctx, ScriptEngine::Impl& impl, Runtime& rt, Object* bc,
                                const std::string& key, Object* src, Object* start_loc, Object* target_loc,
                                JSValueConst opts_val, const char* tag) {
    Object* ability = FindEntityAbility(rt, src);
    if (!ability) {
        impl.RecordError(tag, "Source entity has no live Ability for Projectile.Init");
        return JS_NULL;
    }
    Object* bb = nullptr;
    double override_life = -1.0;
    double override_scale = 1.0;
    if (JS_IsObject(opts_val) && !JS_IsNull(opts_val)) {
        override_life = JsReadNumProp(ctx, opts_val, "lifeTime", -1.0);
        override_scale = JsReadNumProp(ctx, opts_val, "scale", 1.0);
        ScopedJsValue bb_v(ctx, JS_GetPropertyStr(ctx, opts_val, "blackboard"));
        if (JS_IsObject(bb_v.val) && !JS_IsNull(bb_v.val)) {
            bb = BuildBlackboardFromJs(ctx, rt, bb_v.val);
        }
    }
    Object* graphic_proj = nullptr;
    Object* ks = rt.NewString(key);
    Object* orig_ab_bb = nullptr;
    bool swapped_ab_bb = false;
    Object* pass_bb = bb;
    if (bb && rt.HasField(rt.GetObjectClass(ability), "<blackboard>k__BackingField")) {
        if (auto* bb_cls = rt.TryFindClass("Torappu", "Blackboard")) {
            Object* merged_bb = rt.New(bb_cls, true);
            const auto* assign_list = rt.FindBoundMethod(native::MethodId::AssignBlackboardList);
            orig_ab_bb = rt.GetField<Object*>(ability, "<blackboard>k__BackingField");
            if (orig_ab_bb) {
                std::array<void*, 1> oargs{orig_ab_bb};
                rt.Call(merged_bb, assign_list, oargs);
            }
            std::array<void*, 1> nargs{bb};
            rt.Call(merged_bb, assign_list, nargs);
            SetRef(rt, ability, "<blackboard>k__BackingField", merged_bb);
            swapped_ab_bb = true;
            pass_bb = merged_bb;
        }
    }
    struct RestoreAbilityBbGuard {
        Runtime& rt;
        Object* ab;
        Object* orig;
        bool active;
        ~RestoreAbilityBbGuard() noexcept {
            if (active && ab) {
                try {
                    SetRef(rt, ab, "<blackboard>k__BackingField", orig);
                } catch (...) {}
            }
        }
    } bb_guard{rt, ability, orig_ab_bb, swapped_ab_bb};

    std::array<void*, 7> args{ks, src, start_loc, target_loc, ability, pass_bb, &graphic_proj};
    Object* proj = rt.Call(bc, rt.FindBoundMethod(native::MethodId::CreateProjectileWithBB), args);
    if (!proj) return JS_NULL;
    if (override_life > 0.0) {
        FP lt_fp = FP::FromDouble(override_life);
        rt.SetField(proj, "m_lifeTime", &lt_fp, sizeof(lt_fp));
    }
    const auto puid = ReadUid(rt, proj);
    if (puid != 0) impl.live_projectiles[puid] = proj;
    if (override_scale > 0.0 && std::abs(override_scale - 1.0) > 1e-4) {
        ScaledProjectileRecord rec{};
        const float sf = static_cast<float>(override_scale);
        if (const auto* get_tf = rt.TryFindMethod(proj, "get_transform", 0)) {
            if (Object* ptf = rt.Call(proj, get_tf)) {
                const auto os = UnboxOr<native::Vector3>(rt, rt.Call(ptf, "get_localScale"), {1.0f, 1.0f, 1.0f});
                rec.orig_scale[0] = os.x;
                rec.orig_scale[1] = os.y;
                rec.orig_scale[2] = os.z;
                native::Vector3 ns{os.x * sf, os.y * sf, os.z * sf};
                std::array<void*, 1> sa{&ns};
                rt.Call(ptf, "set_localScale", sa);
            }
        }
        Object* gp = graphic_proj;
        if (!gp && rt.HasField(rt.GetObjectClass(proj), "m_graphicProjectile")) {
            gp = rt.GetField<Object*>(proj, "m_graphicProjectile");
        }
        if (gp && gp != proj) {
            if (const auto* get_gtf = rt.TryFindMethod(gp, "get_transform", 0)) {
                if (Object* gtf = rt.Call(gp, get_gtf)) {
                    const auto gos = UnboxOr<native::Vector3>(rt, rt.Call(gtf, "get_localScale"), {1.0f, 1.0f, 1.0f});
                    rec.has_gproj = true;
                    rec.gproj_orig_scale[0] = gos.x;
                    rec.gproj_orig_scale[1] = gos.y;
                    rec.gproj_orig_scale[2] = gos.z;
                    native::Vector3 gns{gos.x * sf, gos.y * sf, gos.z * sf};
                    std::array<void*, 1> gsa{&gns};
                    rt.Call(gtf, "set_localScale", gsa);
                }
            }
        }
        if (puid != 0) impl.scaled_projectiles[puid] = rec;
    }
    return MakeProjectileSnapshotJs(ctx, rt, proj);
}

Object* FindPollutedAreaManager(Runtime& rt, Object* bc) {
    if (!bc) return nullptr;
    auto* pam_cls = rt.TryFindClass("Torappu.Battle", "PollutedAreaManager");
    if (!pam_cls || !rt.HasField(rt.GetObjectClass(bc), "m_globalEnvSystemController")) return nullptr;
    Object* gesc = rt.GetFieldValue(bc, "m_globalEnvSystemController");
    if (!gesc) return nullptr;

    // Fast path: official key "env_010_act31side_pollute" via TryGetEnvSystemByKey (read-only, no runtime load).
    Object* env_sys = nullptr;
    Object* key_s = rt.NewString("env_010_act31side_pollute");
    std::array<void*, 2> targs{key_s, &env_sys};
    const bool found = UnboxOr<bool>(
        rt, rt.Call(gesc, rt.FindBoundMethod(native::MethodId::GlobalEnvSystemTryGetByKey), targs), false);
    if (found && env_sys) {
        if (Object* go = rt.Call(env_sys, "get_gameObject")) {
            Object* pam_type = rt.ClassTypeObject(pam_cls);
            std::array<void*, 1> gargs{pam_type};
            if (Object* mgr = rt.Call(go, rt.FindBoundMethod(native::MethodId::GetComponent), gargs)) {
                return mgr;
            }
        }
    }

    // Fallback: scan live GlobalEnvSystem tick list for any PollutedAreaManager instance.
    if (rt.HasField(rt.GetObjectClass(gesc), "m_globalEnvSystemsTickList")) {
        if (Object* list = rt.GetFieldValue(gesc, "m_globalEnvSystemsTickList")) {
            const auto cnt = UnboxOr<std::int32_t>(rt, rt.Call(list, "get_Count"), 0);
            for (std::int32_t i = 0; i < cnt; ++i) {
                std::int32_t idx = i;
                std::array<void*, 1> ia{&idx};
                Object* env = rt.Call(list, "get_Item", ia);
                if (!env || !rt.HasField(rt.GetObjectClass(env), "m_envManagers")) continue;
                if (Object* mgrs = rt.GetFieldValue(env, "m_envManagers")) {
                    const std::size_t mn = rt.ArrayLength(mgrs);
                    for (std::size_t m = 0; m < mn; ++m) {
                        Object* mgr = rt.ArrayGetValue(mgrs, m);
                        if (mgr && rt.IsInstance(mgr, pam_cls)) {
                            return mgr;
                        }
                    }
                }
            }
        }
    }
    return nullptr;
}

JSValue MakeCardInfoJs(JSContext* ctx, Runtime& rt, Object* card) {
    if (!card) return JS_NULL;
    ScopedJsValue o(ctx, JS_NewObject(ctx));
    auto* cls = rt.GetObjectClass(card);
    const std::string key = ReadStrOr(rt, rt.Call(card, "get_key"));
    JS_SetPropertyStr(ctx, o.val, "key", JS_NewStringLen(ctx, key.data(), key.size()));
    JS_SetPropertyStr(ctx, o.val, "uid", JS_NewUint32(ctx, UnboxOr<std::uint32_t>(rt, rt.Call(card, "get_uniqueId"), 0)));
    JS_SetPropertyStr(ctx, o.val, "state", JS_NewInt32(ctx, UnboxOr<std::int32_t>(rt, rt.Call(card, "get_state"), 0)));
    JS_SetPropertyStr(ctx, o.val, "remainingCnt", JS_NewInt32(ctx, UnboxOr<std::int32_t>(rt, rt.Call(card, "get_remainingCnt"), 0)));
    JS_SetPropertyStr(ctx, o.val, "cost", JS_NewInt32(ctx, UnboxOr<std::int32_t>(rt, rt.Call(card, "get_cost"), 0)));
    JS_SetPropertyStr(ctx, o.val, "rawCost", JS_NewInt32(ctx, UnboxOr<std::int32_t>(rt, rt.Call(card, "get_rawCost"), 0)));
    JS_SetPropertyStr(ctx, o.val, "readyToSpawn", JS_NewBool(ctx, UnboxOr<bool>(rt, rt.Call(card, "get_readyToSpawn"), false) ? 1 : 0));
    JS_SetPropertyStr(ctx, o.val, "isPredefined", JS_NewBool(ctx, UnboxOr<bool>(rt, rt.Call(card, "get_isPredefined"), false) ? 1 : 0));
    JS_SetPropertyStr(ctx, o.val, "isHidden", JS_NewBool(ctx, UnboxOr<bool>(rt, rt.Call(card, "get_isHidden"), false) ? 1 : 0));

    std::int32_t prof = 0;
    if (rt.HasField(cls, "m_data")) {
        if (Object* cdata = rt.GetField<Object*>(card, "m_data")) {
            if (rt.HasField(rt.GetObjectClass(cdata), "profession")) {
                prof = rt.GetField<std::int32_t>(cdata, "profession");
            }
        }
    }
    JS_SetPropertyStr(ctx, o.val, "profession", JS_NewInt32(ctx, prof));

    bool occ = true;
    if (const auto* get_occ = rt.TryFindMethod(card, "get_occupiedRemainingCharacterCnt", 0)) {
        occ = UnboxOr<bool>(rt, rt.Call(card, get_occ), true);
    }
    JS_SetPropertyStr(ctx, o.val, "occupyDeployCnt", JS_NewBool(ctx, occ ? 1 : 0));

    const bool is_tc = IsClassOrSub(rt, card, "Torappu.Battle", "Deck+TokenCard");
    JS_SetPropertyStr(ctx, o.val, "isTokenCard", JS_NewBool(ctx, is_tc ? 1 : 0));
    if (is_tc) {
        JS_SetPropertyStr(ctx, o.val, "hostIsAlive", JS_NewBool(ctx, UnboxOr<bool>(rt, rt.Call(card, "get_hostIsAlive"), false) ? 1 : 0));
        JS_SetPropertyStr(ctx, o.val, "spawnedCnt", JS_NewInt32(ctx, rt.GetField<std::int32_t>(card, "m_spawnedCnt")));
        std::int32_t mdc = 0;
        std::int32_t mdsc = 0;
        if (rt.HasField(cls, "<maxDeployCnt>k__BackingField")) {
            if (Object* b1 = rt.GetFieldValue(card, "<maxDeployCnt>k__BackingField")) {
                mdc = UnboxOr<std::int32_t>(rt, rt.Call(b1, "GetDecrypted"), 0);
            }
        }
        if (rt.HasField(cls, "<maxDeckStackCnt>k__BackingField")) {
            if (Object* b2 = rt.GetFieldValue(card, "<maxDeckStackCnt>k__BackingField")) {
                mdsc = UnboxOr<std::int32_t>(rt, rt.Call(b2, "GetDecrypted"), 0);
            }
        }
        JS_SetPropertyStr(ctx, o.val, "maxDeployCnt", JS_NewInt32(ctx, mdc));
        JS_SetPropertyStr(ctx, o.val, "maxDeckStackCnt", JS_NewInt32(ctx, mdsc));
    }
    return o.Release();
}

void NotifyAllDeckCardsCostChanged(Runtime& rt, Object* deck) {
    if (!deck) return;
    if (Object* cards_arr = rt.Call(deck, "get_cards")) {
        const std::size_t len = rt.ArrayLength(cards_arr);
        const auto* on_cost = rt.FindBoundMethod(native::MethodId::DeckOnCardCostChanged);
        for (std::size_t i = 0; i < len; ++i) {
            if (Object* c = rt.ArrayGetValue(cards_arr, i)) {
                std::array<void*, 1> a{c};
                rt.Call(deck, on_cost, a);
            }
        }
    }
    std::array<void*, 1> null_arg{nullptr};
    rt.Call(deck, rt.FindBoundMethod(native::MethodId::DeckOnCardListChanged), null_arg);
}

}  // namespace

// ============================================================================
// Projectile Queries & Control
// ============================================================================

JSValue ScriptApi::ListProjectiles(JSContext* ctx, JSValueConst /*this_val*/, int /*argc*/, JSValueConst* /*argv*/) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        ScopedJsValue arr(ctx, JS_NewArray(ctx));
        if (!impl || !impl->runtime) return arr.Release();
        auto& rt = *impl->runtime;
        std::uint32_t out_i = 0;
        for (const auto& [uid, proj] : impl->live_projectiles) {
            (void)uid;
            if (!proj) continue;
            if (rt.HasField(rt.GetObjectClass(proj), "m_isStopped") &&
                rt.GetField<bool>(proj, "m_isStopped")) {
                continue;
            }
            JS_SetPropertyUint32(ctx, arr.val, out_i++, MakeProjectileSnapshotJs(ctx, rt, proj));
        }
        return arr.Release();
    });
}

JSValue ScriptApi::GetProjectile(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_NULL;
        const std::uint32_t uid = JsExtractUid(ctx, argv[0]);
        const auto it = impl->live_projectiles.find(uid);
        if (it == impl->live_projectiles.end() || !it->second) return JS_NULL;
        return MakeProjectileSnapshotJs(ctx, *impl->runtime, it->second);
    });
}

JSValue ScriptApi::SetProjectileLifeTime(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_FALSE;
        const std::uint32_t uid = JsExtractUid(ctx, argv[0]);
        const auto it = impl->live_projectiles.find(uid);
        if (it == impl->live_projectiles.end() || !it->second) return JS_FALSE;
        FP lt_fp = FP::FromDouble(std::max(0.0, JsToDouble(ctx, argv[1], 1.0)));
        impl->runtime->SetField(it->second, "m_lifeTime", &lt_fp, sizeof(lt_fp));
        return JS_TRUE;
    });
}

JSValue ScriptApi::StopProjectile(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_FALSE;
        const std::uint32_t uid = JsExtractUid(ctx, argv[0]);
        const auto it = impl->live_projectiles.find(uid);
        if (it == impl->live_projectiles.end() || !it->second) return JS_FALSE;
        impl->runtime->Call(it->second, "StopMe");
        return JS_TRUE;
    });
}

// ============================================================================
// Entity, Token, Projectile, VFX & Animation Spawners
// ============================================================================

JSValue ScriptApi::SpawnToken(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 4) return JS_NULL;
        auto& rt = *impl->runtime;
        const std::string key = JsToString(ctx, argv[0]);
        Object* host = JsResolveEntity(ctx, *impl, rt, argv[1]);
        std::int32_t row = JsToInt32(ctx, argv[2], 0);
        std::int32_t col = JsToInt32(ctx, argv[3], 0);
        std::int32_t dir = (argc >= 5 && JS_IsNumber(argv[4])) ? JsToInt32(ctx, argv[4], 1) : 1;

        bool check_buildable = false;
        bool consume_card = false;
        bool consume_deploy_cnt = false;
        bool force_opt = true;
        bool ignore_host_alive = true;
        std::int32_t side_type = 1;  // SideType.ALLY
        std::int32_t skill_index = 0;
        bool allow_fallback_create = true;

        if (argc >= 6 && JS_IsObject(argv[5]) && !JS_IsNull(argv[5])) {
            JSValueConst opts = argv[5];
            check_buildable = JsReadBoolProp(ctx, opts, "checkBuildable", false);
            consume_card = JsReadBoolProp(ctx, opts, "consumeCard", false);
            consume_deploy_cnt = JsReadBoolProp(ctx, opts, "consumeDeployCnt", false);
            force_opt = JsReadBoolProp(ctx, opts, "force", true);
            ignore_host_alive = JsReadBoolProp(ctx, opts, "ignoreHostAlive", true);
            side_type = JsReadIntProp(ctx, opts, "sideType", 1);
            skill_index = JsReadIntProp(ctx, opts, "skillIndex", 0);
            allow_fallback_create = JsReadBoolProp(ctx, opts, "allowFallbackCreate", true);
        }

        Object* bc = GetBattleController(rt);
        if (!bc || key.empty()) return JS_NULL;
        const auto apply_side_if_needed = [&](Object* tok) {
            if (!tok || side_type == 1) return;
            std::int32_t target_side = side_type;
            std::array<void*, 1> sargs{&target_side};
            rt.Call(tok, rt.FindBoundMethod(native::MethodId::UnitSwitchSide), sargs);
            if (Object* um = rt.Call(bc, "get_unitManager")) {
                std::array<void*, 1> uargs{tok};
                rt.Call(um, rt.FindBoundMethod(native::MethodId::UnitManagerUnregister), uargs);
                rt.Call(um, rt.FindBoundMethod(native::MethodId::UnitManagerRegister), uargs);
            }
        };

        Object* map = rt.Call(bc, "get_map");
        std::array<void*, 2> targs{&row, &col};
        Object* tile = map ? rt.Call(map, rt.FindBoundMethod(native::MethodId::MapGetTile), targs) : nullptr;
        if (!tile) {
            impl->RecordError("ark.spawnToken", "Tile out of bounds");
            return JS_NULL;
        }
        Object* ks = rt.NewString(key);
        Object* out_token = nullptr;
        std::int32_t side = rt.GetField<std::int32_t>(bc, "<playerSide>k__BackingField");
        const bool eff_force_spawn = force_opt && !check_buildable;

        // Path 1: Deck.FindCardById -> Deck.SpawnCharacterOrToken
        std::array<void*, 1> dargs{&side};
        if (Object* deck = rt.Call(bc, rt.FindBoundMethod(native::MethodId::GetSideDeck), dargs)) {
            std::array<void*, 1> fargs{ks};
            if (Object* card = rt.Call(deck, rt.FindBoundMethod(native::MethodId::DeckFindCardById), fargs)) {
                bool strict = check_buildable;
                bool spawn_manually = false;
                bool freely = !consume_deploy_cnt;
                bool ignore_adv = !check_buildable;
                bool force_spawn = eff_force_spawn;
                bool ignore_host = ignore_host_alive;
                bool force_reduce_cnt = consume_card;
                bool dont_update = false;
                std::array<void*, 12> sargs{
                    card, &dir, tile, &strict, &spawn_manually, &freely, &out_token,
                    &ignore_adv, &force_spawn, &ignore_host, &force_reduce_cnt, &dont_update,
                };
                const bool ok = UnboxOr<bool>(
                    rt, rt.Call(deck, rt.FindBoundMethod(native::MethodId::DeckSpawnCharacterOrToken), sargs), false);
                if (ok && out_token) {
                    apply_side_if_needed(out_token);
                    return MakeEntitySnapshotJs(ctx, *impl, rt, out_token);
                }
                if (!allow_fallback_create) {
                    return JS_NULL;
                }
                if (Object* bdata = rt.Call(card, "get_data")) {
                    bool is_tok = true;
                    std::int32_t st = side_type;
                    bool check_build = check_buildable;
                    bool force_flag = force_opt;
                    bool do_pre = false;
                    std::array<void*, 9> rargs{
                        bdata, &dir, tile, &is_tok, &st, &side, &check_build, &force_flag, &do_pre,
                    };
                    out_token = rt.Call(bc, rt.FindBoundMethod(native::MethodId::BattleCreateRuntimeInstanceByData), rargs);
                    if (out_token) {
                        return MakeEntitySnapshotJs(ctx, *impl, rt, out_token);
                    }
                }
            }
        }

        // Path 2: Host-bound SpawnTokenBySkillFreely
        if (host) {
            bool refresh_cd = false;
            bool ignore_adv = !check_buildable;
            bool force_spawn = eff_force_spawn;
            bool dont_update = false;
            std::array<void*, 10> args{
                ks, host, &dir, tile, &out_token, &side,
                &refresh_cd, &ignore_adv, &force_spawn, &dont_update,
            };
            const bool ok = UnboxOr<bool>(
                rt, rt.Call(bc, rt.FindBoundMethod(native::MethodId::SpawnTokenBySkillFreely), args), false);
            if (ok && out_token) {
                apply_side_if_needed(out_token);
                return MakeEntitySnapshotJs(ctx, *impl, rt, out_token);
            }
        }

        if (!allow_fallback_create) {
            return JS_NULL;
        }

        // Path 3: Direct CreateNpc fallback
        native::GridPosition gp{row, col};
        bool is_token = true;
        std::int32_t skill_idx = skill_index;
        std::array<void*, 6> nargs{ks, &dir, &gp, &is_token, &skill_idx, nullptr};
        out_token = rt.Call(bc, rt.FindBoundMethod(native::MethodId::BattleCreateNpc), nargs);
        if (!out_token) return JS_NULL;
        apply_side_if_needed(out_token);
        return MakeEntitySnapshotJs(ctx, *impl, rt, out_token);
    });
}

JSValue ScriptApi::SpawnStaticProjectile(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 4) return JS_NULL;
        auto& rt = *impl->runtime;
        const std::string key = JsToString(ctx, argv[0]);
        Object* src = JsResolveEntity(ctx, *impl, rt, argv[1]);
        std::int32_t row = JsToInt32(ctx, argv[2], 0);
        std::int32_t col = JsToInt32(ctx, argv[3], 0);

        Object* bc = GetBattleController(rt);
        if (!bc || !src || key.empty()) return JS_NULL;
        Object* map = rt.Call(bc, "get_map");
        std::array<void*, 2> targs{&row, &col};
        Object* tile = map ? rt.Call(map, rt.FindBoundMethod(native::MethodId::MapGetTile), targs) : nullptr;
        if (!tile) {
            impl->RecordError("ark.spawnStaticProjectile", "Tile out of bounds");
            return JS_NULL;
        }
        JSValueConst opts = (argc >= 5) ? argv[4] : JS_UNDEFINED;
        return SpawnProjectileInternal(ctx, *impl, rt, bc, key, src, tile, tile, opts, "ark.spawnStaticProjectile");
    });
}

JSValue ScriptApi::SpawnProjectile(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 4) return JS_NULL;
        auto& rt = *impl->runtime;
        const std::string key = JsToString(ctx, argv[0]);
        Object* src = JsResolveEntity(ctx, *impl, rt, argv[1]);
        Object* bc = GetBattleController(rt);
        if (!bc || !src || key.empty()) return JS_NULL;
        Object* map = rt.Call(bc, "get_map");
        native::Vector2 face_hint{1.0f, 0.0f};
        double sx = 0.0;
        double sy = 0.0;
        double tx = 0.0;
        double ty = 0.0;
        if (ExtractJsMapXY(ctx, *impl, rt, argv[2], sx, sy) &&
            ExtractJsMapXY(ctx, *impl, rt, argv[3], tx, ty)) {
            const double dx = tx - sx;
            const double dy = ty - sy;
            const double d = std::sqrt(dx * dx + dy * dy);
            if (d > 1e-4) {
                face_hint = native::Vector2{static_cast<float>(dx / d), static_cast<float>(dy / d)};
            }
        }
        Object* start_loc = ResolveJsLocatable(ctx, *impl, rt, map, argv[2], face_hint);
        Object* target_loc = ResolveJsLocatable(ctx, *impl, rt, map, argv[3], face_hint);
        if (!start_loc || !target_loc) {
            impl->RecordError("ark.spawnProjectile", "Could not resolve start or target ILocatable");
            return JS_NULL;
        }
        JSValueConst opts = (argc >= 5) ? argv[4] : JS_UNDEFINED;
        return SpawnProjectileInternal(ctx, *impl, rt, bc, key, src, start_loc, target_loc, opts, "ark.spawnProjectile");
    });
}

JSValue ScriptApi::SpawnEffect(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_FALSE;
        auto& rt = *impl->runtime;
        const std::string key = JsToString(ctx, argv[0]);
        Object* bc = GetBattleController(rt);
        if (!bc || key.empty()) return JS_FALSE;

        Object* src = nullptr;
        float speed = 1.0f;
        if (argc >= 3 && JS_IsObject(argv[2]) && !JS_IsNull(argv[2])) {
            ScopedJsValue sv(ctx, JS_GetPropertyStr(ctx, argv[2], "source"));
            if (!JS_IsUndefined(sv.val) && !JS_IsNull(sv.val)) {
                src = JsResolveEntity(ctx, *impl, rt, sv.val);
            }
            const double d = JsReadNumProp(ctx, argv[2], "speed", 1.0);
            if (d > 0.0) speed = static_cast<float>(d);
        }

        if (Object* target = JsResolveEntity(ctx, *impl, rt, argv[1])) {
            Object* ks = rt.NewString(key);
            std::array<void*, 4> args{ks, target, src, &speed};
            Object* eff = rt.Call(
                bc, rt.FindBoundMethod(native::MethodId::BattleControllerCreateEffectOnEntity), args);
            return eff ? JS_TRUE : JS_FALSE;
        }
        if (JS_IsObject(argv[1]) && !JS_IsNull(argv[1])) {
            ScopedJsValue xv(ctx, JS_GetPropertyStr(ctx, argv[1], "x"));
            ScopedJsValue yv(ctx, JS_GetPropertyStr(ctx, argv[1], "y"));
            ScopedJsValue zv(ctx, JS_GetPropertyStr(ctx, argv[1], "z"));
            if (!JS_IsNumber(xv.val) || !JS_IsNumber(yv.val)) return JS_FALSE;
            native::Vector3 map_pos{
                static_cast<float>(JsToDouble(ctx, xv.val, 0.0)),
                static_cast<float>(JsToDouble(ctx, yv.val, 0.0)),
                static_cast<float>(JsToDouble(ctx, zv.val, 0.0)),
            };
            Object* ks = rt.NewString(key);
            std::array<void*, 4> args{ks, &map_pos, src, &speed};
            Object* eff = rt.Call(
                bc, rt.FindBoundMethod(native::MethodId::BattleControllerCreateEffectAtMapPos), args);
            return eff ? JS_TRUE : JS_FALSE;
        }
        return JS_FALSE;
    });
}

JSValue ScriptApi::SpawnLineEffect(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 3) return JS_FALSE;
        auto& rt = *impl->runtime;
        const std::string key = JsToString(ctx, argv[0]);
        Object* bc = GetBattleController(rt);
        if (!bc || key.empty()) return JS_FALSE;

        Object* opt_src = nullptr;
        float speed = 1.0f;
        bool has_duration = false;
        double opt_duration = 0.35;
        std::int32_t default_mp = 1;  // Entity.MountPointType.HIT
        std::int32_t from_mp = 1;
        std::int32_t to_mp = 1;
        double default_h = 0.0;
        double from_h = 0.0;
        double to_h = 0.0;
        ScopedJsValue points_v(ctx, JS_UNDEFINED);

        if (argc >= 4 && JS_IsObject(argv[3]) && !JS_IsNull(argv[3])) {
            JSValueConst opts = argv[3];
            ScopedJsValue sv(ctx, JS_GetPropertyStr(ctx, opts, "source"));
            if (!JS_IsUndefined(sv.val) && !JS_IsNull(sv.val)) {
                opt_src = JsResolveEntity(ctx, *impl, rt, sv.val);
            }
            const double spd = JsReadNumProp(ctx, opts, "speed", 1.0);
            if (spd > 0.0) speed = static_cast<float>(spd);

            ScopedJsValue dv(ctx, JS_GetPropertyStr(ctx, opts, "duration"));
            if (JS_IsNumber(dv.val)) {
                has_duration = true;
                opt_duration = JsToDouble(ctx, dv.val, 0.35);
            }

            default_mp = JsReadIntProp(ctx, opts, "mountPoint", 1);
            from_mp = JsReadIntProp(ctx, opts, "fromMountPoint", default_mp);
            to_mp = JsReadIntProp(ctx, opts, "toMountPoint", default_mp);
            default_h = JsReadNumProp(ctx, opts, "heightOffset", 0.0);
            from_h = JsReadNumProp(ctx, opts, "fromHeightOffset", default_h);
            to_h = JsReadNumProp(ctx, opts, "toHeightOffset", default_h);
            points_v.val = JS_GetPropertyStr(ctx, opts, "points");
        }

        Object* map = rt.Call(bc, "get_map");
        std::vector<native::Vector3> world_points;
        Object* from_ent = nullptr;
        Object* to_ent = nullptr;
        bool multi_point_override = false;

        if (JS_IsArray(points_v.val)) {
            JSValue len_v = JS_GetPropertyStr(ctx, points_v.val, "length");
            std::uint32_t len = 0;
            JS_ToUint32(ctx, &len, len_v);
            JS_FreeValue(ctx, len_v);
            if (len >= 2) {
                world_points.reserve(std::min<std::uint32_t>(len, 64));
                for (std::uint32_t i = 0; i < len && i < 64; ++i) {
                    ScopedJsValue item(ctx, JS_GetPropertyUint32(ctx, points_v.val, i));
                    native::Vector3 wp{};
                    Object* ent = nullptr;
                    const std::int32_t mp = (i == 0) ? from_mp : ((i + 1 == len) ? to_mp : default_mp);
                    const double hoff = (i == 0) ? from_h : ((i + 1 == len) ? to_h : default_h);
                    if (ResolveJsWorldPos(ctx, *impl, rt, map, item.val, mp, hoff, wp, ent)) {
                        if (i == 0) from_ent = ent;
                        if (i + 1 == len) to_ent = ent;
                        world_points.push_back(wp);
                    }
                }
                multi_point_override = (world_points.size() > 2);
            }
        }

        if (world_points.size() < 2) {
            world_points.clear();
            native::Vector3 w_from{};
            native::Vector3 w_to{};
            if (!ResolveJsWorldPos(ctx, *impl, rt, map, argv[1], from_mp, from_h, w_from, from_ent) ||
                !ResolveJsWorldPos(ctx, *impl, rt, map, argv[2], to_mp, to_h, w_to, to_ent)) {
                return JS_FALSE;
            }
            world_points.push_back(w_from);
            world_points.push_back(w_to);
        }

        Object* src = opt_src ? opt_src : (from_ent ? from_ent : to_ent);
        Object* ks = rt.NewString(key);
        native::Vector3 start_pos = world_points[0];
        std::int32_t player_side = 0;
        std::array<void*, 5> cargs{ks, &start_pos, src, &speed, &player_side};
        Object* eff = rt.Call(
            bc, rt.FindBoundMethod(native::MethodId::BattleControllerCreateEffectAtWorldPos), cargs);
        if (!eff) return JS_FALSE;

        Object* eff_go = rt.Call(eff, "get_gameObject");
        bool handled_by_dynamic = false;
        if (eff_go && !multi_point_override) {
            bool include_inactive = true;
            if (auto* dyn_tile_cls = rt.TryFindClass("Torappu.Battle.Effects", "LineEffectEmitterDynamicToTile")) {
                Object* t_obj = rt.ClassTypeObject(dyn_tile_cls);
                std::array<void*, 2> gargs{t_obj, &include_inactive};
                if (Object* em = rt.Call(eff_go, rt.FindBoundMethod(native::MethodId::GetChildComponent), gargs)) {
                    if (from_ent) {
                        std::array<void*, 1> sargs{from_ent};
                        rt.Call(em, rt.FindBoundMethod(native::MethodId::LineEffectEmitterDynamicSetStart), sargs);
                        native::Vector3 end_w = world_points.back();
                        std::array<void*, 1> eargs{&end_w};
                        rt.Call(em, rt.FindBoundMethod(native::MethodId::LineEffectEmitterDynamicToTileSetEndWorldPos),
                                eargs);
                        handled_by_dynamic = true;
                    }
                }
            }
            if (!handled_by_dynamic) {
                if (auto* dyn_cls = rt.TryFindClass("Torappu.Battle.Effects", "LineEffectEmitterDynamic")) {
                    Object* t_obj = rt.ClassTypeObject(dyn_cls);
                    std::array<void*, 2> gargs{t_obj, &include_inactive};
                    if (Object* em =
                            rt.Call(eff_go, rt.FindBoundMethod(native::MethodId::GetChildComponent), gargs)) {
                        if (from_ent && to_ent) {
                            std::array<void*, 1> sargs{from_ent};
                            std::array<void*, 1> eargs{to_ent};
                            rt.Call(em, rt.FindBoundMethod(native::MethodId::LineEffectEmitterDynamicSetStart), sargs);
                            rt.Call(em, rt.FindBoundMethod(native::MethodId::LineEffectEmitterDynamicSetEnd), eargs);
                            handled_by_dynamic = true;
                        }
                    }
                }
            }
        }

        if (eff_go && !handled_by_dynamic) {
            if (auto* lr_cls = rt.TryFindClass("UnityEngine", "LineRenderer", "UnityEngine.CoreModule")) {
                Object* lr_type = rt.ClassTypeObject(lr_cls);
                bool include_inactive = true;
                std::array<void*, 2> gargs{lr_type, &include_inactive};
                if (Object* arr = rt.Call(
                        eff_go, rt.FindBoundMethod(native::MethodId::GameObjectGetComponentsInChildren), gargs)) {
                    const auto* get_ws_m = rt.FindBoundMethod(native::MethodId::LineRendererGetUseWorldSpace);
                    const auto* set_cnt_m = rt.FindBoundMethod(native::MethodId::LineRendererSetPositionCount);
                    const auto* set_pos_m = rt.FindBoundMethod(native::MethodId::LineRendererSetPosition);
                    const auto* inv_tf_m = rt.FindBoundMethod(native::MethodId::TransformInverseTransformPoint);
                    const std::size_t n_lr = rt.ArrayLength(arr);
                    std::int32_t pt_cnt = static_cast<std::int32_t>(world_points.size());
                    for (std::size_t li = 0; li < n_lr; ++li) {
                        Object* lr = rt.ArrayGetValue(arr, li);
                        if (!lr) continue;
                        const bool use_world = UnboxOr<bool>(rt, rt.Call(lr, get_ws_m), true);
                        Object* lr_tf = (!use_world) ? rt.Call(lr, "get_transform") : nullptr;
                        std::array<void*, 1> c_args{&pt_cnt};
                        rt.Call(lr, set_cnt_m, c_args);
                        for (std::int32_t pi = 0; pi < pt_cnt; ++pi) {
                            native::Vector3 pt = world_points[static_cast<std::size_t>(pi)];
                            if (!use_world && lr_tf) {
                                std::array<void*, 1> t_args{&pt};
                                pt = UnboxOr<native::Vector3>(rt, rt.Call(lr_tf, inv_tf_m, t_args), pt);
                            }
                            std::int32_t idx = pi;
                            std::array<void*, 2> p_args{&idx, &pt};
                            rt.Call(lr, set_pos_m, p_args);
                        }
                    }
                }
            }
        }

        const double eff_dur = has_duration ? opt_duration : (handled_by_dynamic ? -1.0 : 0.35);
        if (std::isfinite(eff_dur)) {
            if (eff_dur == 0.0) {
                bool imm = false;
                std::array<void*, 1> fargs{&imm};
                rt.Call(eff, rt.FindBoundMethod(native::MethodId::EffectFinishMe), fargs);
            } else if (eff_dur > 0.0) {
                const std::int32_t cur_frame = static_cast<std::int32_t>(GetBattleCurFrame(rt));
                const std::int32_t ticks = std::max(1, static_cast<std::int32_t>(std::llround(eff_dur * 30.0)));
                PendingLineEffect pending{};
                pending.root = il2cpp::ScopedRoot(rt, eff);
                pending.instance_uid = ReadUid(rt, eff);
                pending.due_frame = cur_frame + ticks;
                impl->pending_line_effects.push_back(std::move(pending));
            }
        }
        return JS_TRUE;
    });
}

JSValue ScriptApi::PlayAnim(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_NewFloat64(ctx, 0.0);
        auto& rt = *impl->runtime;
        Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0]);
        const std::string anim_key = JsToString(ctx, argv[1]);
        if (!ent || anim_key.empty()) return JS_NewFloat64(ctx, 0.0);

        bool force_from_start = true;
        float speed = 1.0f;
        if (argc >= 3 && JS_IsObject(argv[2]) && !JS_IsNull(argv[2])) {
            force_from_start = JsReadBoolProp(ctx, argv[2], "forceFromStart", true);
            const double d = JsReadNumProp(ctx, argv[2], "speed", 1.0);
            if (d > 0.0) speed = static_cast<float>(d);
        }

        const auto* get_anim = rt.TryFindMethod(ent, "get_animator", 0);
        Object* animator = get_anim ? rt.Call(ent, get_anim) : nullptr;
        if (!animator) return JS_NewFloat64(ctx, 0.0);
        Object* ks = rt.NewString(anim_key);
        std::array<void*, 3> args{ks, &force_from_start, &speed};
        const float dur = UnboxOr<float>(
            rt, rt.Call(animator, rt.FindBoundMethod(native::MethodId::UnitAnimatorPlayAnimation), args), 0.0f);
        return JS_NewFloat64(ctx, static_cast<double>(dur));
    });
}

JSValue ScriptApi::ReplaceAnim(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_FALSE;
        if (!JS_IsObject(argv[1]) || JS_IsNull(argv[1])) return JS_FALSE;
        auto& rt = *impl->runtime;
        Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!ent) return JS_FALSE;
        bool overwrite = (argc >= 3 && JS_ToBool(ctx, argv[2]) > 0);

        std::vector<std::pair<std::string, std::string>> pairs;
        ScopedJsProps props;
        if (!props.Acquire(ctx, argv[1])) return JS_FALSE;
        for (std::uint32_t i = 0; i < props.count; ++i) {
            const char* kstr = JS_AtomToCString(ctx, props.props[i].atom);
            ScopedJsValue v(ctx, JS_GetProperty(ctx, argv[1], props.props[i].atom));
            if (kstr && kstr[0] != '\0' && JS_IsString(v.val)) {
                const std::string vstr = JsToString(ctx, v.val);
                if (!vstr.empty()) {
                    pairs.emplace_back(kstr, vstr);
                }
            }
            if (kstr) JS_FreeCString(ctx, kstr);
        }

        auto* simple_cls = rt.TryFindClass("Torappu.Battle", "SimpleUnitAnimatorHooker");
        auto* pair_cls = rt.TryFindClass("Torappu.Battle", "SimpleUnitAnimatorHooker+ReplacePair");
        if (!simple_cls || !pair_cls) return JS_FALSE;

        Object* hooker = nullptr;
        if (const auto* get_hooker = rt.TryFindMethod(ent, "get_animatorHooker", 0)) {
            hooker = rt.Call(ent, get_hooker);
        }

        if (!hooker || !rt.IsInstance(hooker, simple_cls)) {
            const auto* get_mode = rt.TryFindMethod(ent, "get_currentMode", 0);
            Object* cur_mode = get_mode ? rt.Call(ent, get_mode) : nullptr;
            if (!cur_mode) return JS_FALSE;
            Object* mode_go = rt.Call(cur_mode, "get_gameObject");
            if (!mode_go) return JS_FALSE;
            Object* hook_type = rt.ClassTypeObject(simple_cls);
            std::array<void*, 1> aargs{hook_type};
            hooker = rt.Call(mode_go, rt.FindBoundMethod(native::MethodId::AddComponent), aargs);
            if (!hooker) return JS_FALSE;
            SetRef(rt, cur_mode, "_animatorHooker", hooker);
        }

        Object* arr = rt.NewArray(pair_cls, pairs.size());
        for (std::size_t i = 0; i < pairs.size(); ++i) {
            Object* pbox = rt.New(pair_cls, false);
            SetStr(rt, pbox, "fromAnimKey", pairs[i].first);
            SetStr(rt, pbox, "toAnimKey", pairs[i].second);
            rt.ArraySetValue(arr, i, pbox);
        }
        std::array<void*, 2> cargs{arr, &overwrite};
        rt.Call(hooker, rt.FindBoundMethod(native::MethodId::SimpleUnitAnimatorHookerChangeReplaceAnimPairs), cargs);
        return JS_TRUE;
    });
}

JSValue ScriptApi::SpawnEnemy(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2 || !JS_IsArray(argv[1])) return JS_NULL;
        auto& rt = *impl->runtime;
        const std::string enemy_key = JsToString(ctx, argv[0]);
        if (enemy_key.empty()) return JS_NULL;

        JSValue len_v = JS_GetPropertyStr(ctx, argv[1], "length");
        std::uint32_t wp_cnt = 0;
        JS_ToUint32(ctx, &wp_cnt, len_v);
        JS_FreeValue(ctx, len_v);
        if (wp_cnt < 1) {
            impl->RecordError("ark.spawnEnemy", "waypoints array must have at least 1 point");
            return JS_NULL;
        }

        struct Waypoint {
            std::int32_t row;
            std::int32_t col;
            float wait;
            std::optional<float> reach_distance;
        };
        std::vector<Waypoint> wps;
        wps.reserve(wp_cnt == 1 ? 2 : wp_cnt);
        for (std::uint32_t i = 0; i < wp_cnt; ++i) {
            ScopedJsValue item(ctx, JS_GetPropertyUint32(ctx, argv[1], i));
            std::optional<float> wp_rd;
            ScopedJsValue rdv(ctx, JS_GetPropertyStr(ctx, item.val, "reachDistance"));
            if (JS_IsNumber(rdv.val)) {
                wp_rd = static_cast<float>(std::max(0.0, JsToDouble(ctx, rdv.val, 0.0)));
            }
            wps.push_back(Waypoint{
                JsReadIntProp(ctx, item.val, "row", 0),
                JsReadIntProp(ctx, item.val, "col", 0),
                static_cast<float>(JsReadNumProp(ctx, item.val, "wait", 0.0)),
                wp_rd,
            });
        }
        if (wps.size() == 1) {
            wps.push_back(wps.front());
        }

        std::int32_t side = 2;  // SideType.ENEMY
        bool side_explicit = false;
        std::int32_t block_side = 0;
        bool block_side_explicit = false;
        bool can_not_exit = false;
        bool can_not_exit_explicit = false;
        bool count_in_total = true;
        bool harmful = true;
        bool log_in_stats = true;
        bool visit_every_cp = true;
        float reach_distance = 0.0f;
        std::optional<std::int32_t> motion_mode_opt;
        std::int32_t level = 0;
        std::vector<std::string> buffs;

        if (argc >= 3 && JS_IsObject(argv[2]) && !JS_IsNull(argv[2])) {
            JSValueConst opts = argv[2];
            {
                ScopedJsValue sv(ctx, JS_GetPropertyStr(ctx, opts, "side"));
                if (JS_IsNumber(sv.val)) {
                    side = JsToInt32(ctx, sv.val, 2);
                    side_explicit = true;
                }
            }
            {
                ScopedJsValue bsv(ctx, JS_GetPropertyStr(ctx, opts, "blockSide"));
                if (JS_IsNumber(bsv.val)) {
                    block_side = JsToInt32(ctx, bsv.val, 0);
                    block_side_explicit = true;
                }
            }
            {
                ScopedJsValue cev(ctx, JS_GetPropertyStr(ctx, opts, "canNotExit"));
                if (JS_IsBool(cev.val)) {
                    can_not_exit = (JS_ToBool(ctx, cev.val) > 0);
                    can_not_exit_explicit = true;
                }
            }
            count_in_total = JsReadBoolProp(ctx, opts, "countInTotal", true);
            harmful = JsReadBoolProp(ctx, opts, "harmful", true);
            log_in_stats = JsReadBoolProp(ctx, opts, "logInStats", true);
            visit_every_cp = JsReadBoolProp(ctx, opts, "visitEveryCheckPoint", true);
            reach_distance = static_cast<float>(std::max(0.0, JsReadNumProp(ctx, opts, "reachDistance", 0.0)));
            {
                ScopedJsValue mv(ctx, JS_GetPropertyStr(ctx, opts, "motionMode"));
                if (JS_IsNumber(mv.val)) motion_mode_opt = JsToInt32(ctx, mv.val, 0);
            }
            level = JsReadIntProp(ctx, opts, "level", 0);
            {
                ScopedJsValue bv(ctx, JS_GetPropertyStr(ctx, opts, "buffs"));
                if (JS_IsArray(bv.val)) {
                    JSValue blen_v = JS_GetPropertyStr(ctx, bv.val, "length");
                    std::uint32_t blen = 0;
                    JS_ToUint32(ctx, &blen, blen_v);
                    JS_FreeValue(ctx, blen_v);
                    buffs.reserve(blen);
                    for (std::uint32_t i = 0; i < blen && i < 64; ++i) {
                        ScopedJsValue bitem(ctx, JS_GetPropertyUint32(ctx, bv.val, i));
                        if (JS_IsString(bitem.val)) {
                            const std::string bk = JsToString(ctx, bitem.val);
                            if (!bk.empty()) buffs.push_back(bk);
                        }
                    }
                }
            }
        }

        Object* bc = GetBattleController(rt);
        if (!bc) return JS_NULL;

        // 1. Lookup EnemyData via EnemyDB.TryGet (hits CustomInjector hook for custom enemies!)
        Object* edb = rt.CallStatic(rt.FindClass("Torappu", "EnemyDB"), "get_instance");
        if (!edb) return JS_NULL;
        Object* edata = nullptr;
        Object* ks = rt.NewString(enemy_key);
        std::array<void*, 3> eargs{ks, &level, &edata};
        const bool found = UnboxOr<bool>(
            rt, rt.Call(edb, rt.FindBoundMethod(native::MethodId::EnemyDbTryGetByIdCall), eargs), false);
        if (!found || !edata) {
            impl->RecordError("ark.spawnEnemy", "EnemyData not found for " + enemy_key);
            return JS_NULL;
        }

        Object* hb = nullptr;
        if (auto* hb_cls = rt.TryFindClass("Torappu", "EnemyHandBookDB")) {
            if (rt.TryFindField(hb_cls, "data")) {
                if (Object* hb_data = rt.GetStaticField<Object*>(hb_cls, "data")) {
                    if (rt.HasField(rt.GetObjectClass(hb_data), "enemyData")) {
                        if (Object* hb_dict = rt.GetField<Object*>(hb_data, "enemyData")) {
                            std::array<void*, 1> ka{ks};
                            if (UnboxOr<bool>(rt, rt.Call(hb_dict, "ContainsKey", ka), false)) {
                                hb = rt.Call(hb_dict, "get_Item", ka);
                            }
                        }
                    }
                }
            }
        }

        // 2. Build dynamic RouteData + Torappu.Battle.Route via Map.GenerateRuntimeRoute!
        Object* map = rt.Call(bc, "get_map");
        if (!map) return JS_NULL;
        Object* path_finding = rt.GetField<Object*>(map, "m_pathFinding");
        auto* rd_cls = rt.FindClass("Torappu", "RouteData");
        auto* cp_cls = rt.FindClass("Torappu", "RouteData+CheckpointData");
        Object* rd = rt.New(rd_cls, true);
        std::int32_t route_motion = motion_mode_opt.has_value()
                                        ? *motion_mode_opt
                                        : GetEnumField(rt, edata, "motion", 0);
        rt.SetField(rd, "motionMode", &route_motion, sizeof(route_motion));
        native::GridPosition start_gp{wps.front().row, wps.front().col};
        native::GridPosition end_gp{wps.back().row, wps.back().col};
        rt.SetField(rd, "startPosition", &start_gp, sizeof(start_gp));
        rt.SetField(rd, "endPosition", &end_gp, sizeof(end_gp));
        rt.SetField(rd, "visitEveryCheckPoint", &visit_every_cp, sizeof(visit_every_cp));

        std::vector<Object*> cp_list;
        if (wps.front().wait > 0.0f) {
            Object* wcp = rt.New(cp_cls, true);
            std::int32_t wtype = 1;  // WAIT_FOR_SECONDS
            float wsec = wps.front().wait;
            rt.SetField(wcp, "type", &wtype, sizeof(wtype));
            rt.SetField(wcp, "time", &wsec, sizeof(wsec));
            rt.SetField(wcp, "position", &start_gp, sizeof(start_gp));
            cp_list.push_back(wcp);
        }
        for (std::size_t i = 1; i + 1 < wps.size(); ++i) {
            Object* cp = rt.New(cp_cls, true);
            std::int32_t cp_type = 0;  // MOVE
            native::GridPosition gp{wps[i].row, wps[i].col};
            float rdist = wps[i].reach_distance.value_or(reach_distance);
            rt.SetField(cp, "type", &cp_type, sizeof(cp_type));
            rt.SetField(cp, "position", &gp, sizeof(gp));
            rt.SetField(cp, "reachDistance", &rdist, sizeof(rdist));
            cp_list.push_back(cp);
            if (wps[i].wait > 0.0f) {
                Object* wcp = rt.New(cp_cls, true);
                std::int32_t wtype = 1;  // WAIT_FOR_SECONDS
                float wsec = wps[i].wait;
                rt.SetField(wcp, "type", &wtype, sizeof(wtype));
                rt.SetField(wcp, "time", &wsec, sizeof(wsec));
                rt.SetField(wcp, "position", &gp, sizeof(gp));
                cp_list.push_back(wcp);
            }
        }
        Object* cp_arr = rt.NewArray(cp_cls, cp_list.size());
        for (std::size_t i = 0; i < cp_list.size(); ++i) {
            rt.ArraySetValue(cp_arr, i, cp_list[i]);
        }
        SetRef(rt, rd, "checkpoints", cp_arr);

        std::array<void*, 2> rargs{rd, path_finding};
        Object* route = rt.Call(map, rt.FindBoundMethod(native::MethodId::MapGenerateRuntimeRoute), rargs);
        if (!route) {
            impl->RecordError("ark.spawnEnemy", "Map.GenerateRuntimeRoute returned null");
            return JS_NULL;
        }

        // 3. CreateEnemyByRoute with explicit, independent post-spawn configuration
        auto* snap_cls = rt.FindClass("Torappu.Battle", "Scheduler+SchedulerSnapshot");
        auto* opts_cls = rt.FindClass("Torappu.Battle", "Enemy+Options");
        Object* snap_box = rt.New(snap_cls, false);
        Object* opts_box = rt.New(opts_cls, false);
        void* snap_ptr = rt.IsValueType(snap_cls) ? rt.Unbox(snap_box) : static_cast<void*>(snap_box);
        void* opts_ptr = rt.IsValueType(opts_cls) ? rt.Unbox(opts_box) : static_cast<void*>(opts_box);

        std::array<void*, 5> cargs{edata, hb, snap_ptr, route, opts_ptr};
        Object* enemy = rt.Call(bc, rt.FindBoundMethod(native::MethodId::CreateEnemyByRoute), cargs);
        if (!enemy) return JS_NULL;

        if (motion_mode_opt.has_value()) {
            std::int32_t mm = *motion_mode_opt;
            std::array<void*, 1> margs{&mm};
            rt.Call(enemy, rt.FindBoundMethod(native::MethodId::EnemyChangeMotionMode), margs);
        }
        if (block_side_explicit || block_side != 0) {
            rt.SetField(enemy, "_specificBlockMask", &block_side, sizeof(block_side));
        }
        if (can_not_exit_explicit) {
            rt.SetField(enemy, "m_canNotExit", &can_not_exit, sizeof(can_not_exit));
        }
        if (!count_in_total) {
            rt.Call(enemy, rt.FindBoundMethod(native::MethodId::EnemyDontCountAsFinished));
        }
        if (!harmful) {
            rt.Call(enemy, rt.FindBoundMethod(native::MethodId::EnemyMarkUnharmful));
        }
        if (!log_in_stats) {
            rt.Call(enemy, rt.FindBoundMethod(native::MethodId::EnemyDontLogInEnemyStatsWhenFinished));
        }

        const std::int32_t cur_side = TryReadSide(rt, enemy, 2);
        if (side != 2 || (side_explicit && cur_side != side)) {
            std::int32_t side_idx = (side == 1) ? 0 : ((side == 4) ? 2 : 1);
            rt.SetField(enemy, "_sideTypeIndex", &side_idx, sizeof(side_idx));
            std::array<void*, 1> sargs{&side};
            rt.Call(enemy, rt.FindBoundMethod(native::MethodId::UnitSwitchSide), sargs);
            if (Object* um = rt.Call(bc, "get_unitManager")) {
                std::array<void*, 1> uargs{enemy};
                rt.Call(um, rt.FindBoundMethod(native::MethodId::UnitManagerUnregister), uargs);
                rt.Call(um, rt.FindBoundMethod(native::MethodId::UnitManagerRegister), uargs);
            }
        }

        if (!buffs.empty()) {
            auto& inj = CustomRuntime::Instance().Injector();
            inj.EnsureBuffDbSynced(rt);
            for (const auto& bkey : buffs) {
                try {
                    if (Object* bd = inj.FindCustomBuffData(rt, bkey)) {
                        std::array<void*, 7> bargs{bd, enemy, nullptr, nullptr, nullptr, nullptr, nullptr};
                        rt.Call(enemy, rt.FindBoundMethod(native::MethodId::EntityAddBuffData), bargs);
                    } else {
                        Object* bks = rt.NewString(bkey);
                        std::array<void*, 4> bargs{bks, enemy, nullptr, nullptr};
                        rt.Call(enemy, rt.FindBoundMethod(native::MethodId::EntityAddBuffById), bargs);
                    }
                } catch (const std::exception& e) {
                    impl->RecordError("ark.spawnEnemy.buff", bkey + ": " + e.what());
                }
            }
        }
        return MakeEntitySnapshotJs(ctx, *impl, rt, enemy);
    });
}

// ============================================================================
// Tile, Map & Pollute Queries / Rewrites
// ============================================================================

JSValue ScriptApi::GetMapSize(JSContext* ctx, JSValueConst /*this_val*/, int /*argc*/, JSValueConst* /*argv*/) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        ScopedJsValue o(ctx, JS_NewObject(ctx));
        std::int32_t w = 0;
        std::int32_t h = 0;
        if (impl && impl->runtime) {
            auto& rt = *impl->runtime;
            if (Object* bc = GetBattleController(rt)) {
                if (Object* map = rt.Call(bc, "get_map")) {
                    ReadMapSize(rt, map, w, h);
                }
            }
        }
        JS_SetPropertyStr(ctx, o.val, "width", JS_NewInt32(ctx, w));
        JS_SetPropertyStr(ctx, o.val, "height", JS_NewInt32(ctx, h));
        return o.Release();
    });
}

JSValue ScriptApi::GetTileInfo(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_NULL;
        auto& rt = *impl->runtime;
        const std::int32_t row = JsToInt32(ctx, argv[0], -1);
        const std::int32_t col = JsToInt32(ctx, argv[1], -1);
        Object* tile = ResolveMapTile(rt, row, col);
        if (!tile) return JS_NULL;

        ScopedJsValue o(ctx, JS_NewObject(ctx));
        const std::string tile_key = ReadStrOr(rt, rt.Call(tile, "get_tileKey"));
        JS_SetPropertyStr(ctx, o.val, "row", JS_NewInt32(ctx, row));
        JS_SetPropertyStr(ctx, o.val, "col", JS_NewInt32(ctx, col));
        JS_SetPropertyStr(ctx, o.val, "tileKey", JS_NewStringLen(ctx, tile_key.data(), tile_key.size()));
        JS_SetPropertyStr(ctx, o.val, "passableMask", JS_NewInt32(ctx, UnboxOr<std::int32_t>(rt, rt.Call(tile, "get_passableMask"), 0)));
        JS_SetPropertyStr(ctx, o.val, "buildableType", JS_NewInt32(ctx, UnboxOr<std::int32_t>(rt, rt.Call(tile, "get_buildableType"), 0)));
        JS_SetPropertyStr(ctx, o.val, "heightType", JS_NewInt32(ctx, UnboxOr<std::int32_t>(rt, rt.Call(tile, "get_heightType"), 0)));
        const auto slots = UnboxOr<std::int32_t>(
            rt, rt.Call(tile, rt.FindBoundMethod(native::MethodId::TileGetBuildSlotsCount)), 0);
        JS_SetPropertyStr(ctx, o.val, "slotCount", JS_NewInt32(ctx, slots));
        return o.Release();
    });
}

JSValue ScriptApi::GetTilePolluteInfo(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_NULL;
        auto& rt = *impl->runtime;
        const std::int32_t row = JsToInt32(ctx, argv[0], -1);
        const std::int32_t col = JsToInt32(ctx, argv[1], -1);
        Object* bc = GetBattleController(rt);
        Object* mgr = FindPollutedAreaManager(rt, bc);
        if (!mgr) return JS_NULL;
        Object* tile = ResolveMapTile(rt, row, col);
        if (!tile) return JS_NULL;

        std::array<void*, 1> ta{tile};
        const bool is_water = UnboxOr<bool>(
            rt, rt.Call(mgr, rt.FindBoundMethod(native::MethodId::PollutedAreaCheckTileIsWaterField), ta), false);
        const bool is_polluted = UnboxOr<bool>(
            rt, rt.Call(mgr, rt.FindBoundMethod(native::MethodId::PollutedAreaCheckTileIsInPolluteArea), ta), false);
        const std::int32_t tile_pollute = UnboxOr<std::int32_t>(
            rt, rt.Call(mgr, rt.FindBoundMethod(native::MethodId::PollutedAreaGetTilePolluteValue), ta), 0);
        const std::int32_t area_pollute = UnboxOr<std::int32_t>(
            rt, rt.Call(mgr, rt.FindBoundMethod(native::MethodId::PollutedAreaGetAreaPolluteValueByTile), ta), 0);
        const float area_ratio = UnboxOr<float>(
            rt, rt.Call(mgr, rt.FindBoundMethod(native::MethodId::PollutedAreaGetAreaPolluteVRatioByTile), ta), 0.0f);

        std::int32_t area_index = -1;
        if (Object* td = rt.Call(mgr, rt.FindBoundMethod(native::MethodId::PollutedAreaGetTilePolluteData), ta)) {
            if (Object* area = rt.Call(td, rt.FindBoundMethod(native::MethodId::PolluteTileDataGetArea))) {
                std::array<void*, 1> aa{area};
                area_index = UnboxOr<std::int32_t>(
                    rt, rt.Call(mgr, rt.FindBoundMethod(native::MethodId::PollutedAreaGetAreaIndex), aa), -1);
            }
        }

        ScopedJsValue o(ctx, JS_NewObject(ctx));
        JS_SetPropertyStr(ctx, o.val, "isWater", JS_NewBool(ctx, is_water ? 1 : 0));
        JS_SetPropertyStr(ctx, o.val, "isPollutedArea", JS_NewBool(ctx, is_polluted ? 1 : 0));
        JS_SetPropertyStr(ctx, o.val, "tilePollute", JS_NewInt32(ctx, tile_pollute));
        JS_SetPropertyStr(ctx, o.val, "areaPollute", JS_NewInt32(ctx, area_pollute));
        JS_SetPropertyStr(ctx, o.val, "areaRatio", JS_NewFloat64(ctx, static_cast<double>(area_ratio)));
        JS_SetPropertyStr(ctx, o.val, "areaIndex", JS_NewInt32(ctx, area_index));
        return o.Release();
    });
}

JSValue ScriptApi::RewriteTile(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 3 || !JS_IsObject(argv[2]) || JS_IsNull(argv[2])) return JS_FALSE;
        auto& rt = *impl->runtime;
        const std::int32_t row = JsToInt32(ctx, argv[0], -1);
        const std::int32_t col = JsToInt32(ctx, argv[1], -1);
        Object* map = nullptr;
        Object* tile = ResolveMapTile(rt, row, col, &map);
        if (!tile || !map) return JS_FALSE;

        TileOptions opts = rt.GetField<TileOptions>(tile, "m_cachedOptions");
        JSValueConst spec = argv[2];
        opts.passable_mask = JsReadIntProp(ctx, spec, "passableMask", opts.passable_mask);
        opts.buildable_type = JsReadIntProp(ctx, spec, "buildableType", opts.buildable_type);
        {
            ScopedJsValue ht_v(ctx, JS_GetPropertyStr(ctx, spec, "heightType"));
            if (JS_IsNumber(ht_v.val)) {
                opts.height_type = JsToInt32(ctx, ht_v.val, opts.height_type);
                opts.force_set_height_type = true;
            }
        }
        opts.advanced_build_mask = JsReadIntProp(ctx, spec, "advancedBuildMask", opts.advanced_build_mask);
        const bool update_routes = JsReadBoolProp(ctx, spec, "updateRoutes", true);

        std::array<void*, 1> rargs{&opts};
        rt.Call(tile, rt.FindBoundMethod(native::MethodId::TileRewriteOptions), rargs);

        std::array<void*, 1> pargs{tile};
        rt.Call(map, rt.FindBoundMethod(native::MethodId::MapUpdatePassableMap), pargs);

        if (update_routes) UpdateBothMapRoutes(rt, map);
        return JS_TRUE;
    });
}

JSValue ScriptApi::RestoreTile(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_FALSE;
        auto& rt = *impl->runtime;
        const std::int32_t row = JsToInt32(ctx, argv[0], -1);
        const std::int32_t col = JsToInt32(ctx, argv[1], -1);
        const bool update_routes = (argc < 3 || JS_IsUndefined(argv[2])) ? true : (JS_ToBool(ctx, argv[2]) > 0);
        Object* map = nullptr;
        Object* tile = ResolveMapTile(rt, row, col, &map);
        if (!tile || !map) return JS_FALSE;

        rt.Call(tile, rt.FindBoundMethod(native::MethodId::TileRestoreOptions));
        std::array<void*, 1> pargs{tile};
        rt.Call(map, rt.FindBoundMethod(native::MethodId::MapUpdatePassableMap), pargs);

        if (update_routes) UpdateBothMapRoutes(rt, map);
        return JS_TRUE;
    });
}

JSValue ScriptApi::UpdateMapRoutes(JSContext* ctx, JSValueConst /*this_val*/, int /*argc*/, JSValueConst* /*argv*/) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime) return JS_FALSE;
        auto& rt = *impl->runtime;
        Object* bc = GetBattleController(rt);
        Object* map = bc ? rt.Call(bc, "get_map") : nullptr;
        if (!map) return JS_FALSE;
        UpdateBothMapRoutes(rt, map);
        return JS_TRUE;
    });
}

JSValue ScriptApi::GetTileSlotCount(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_NewInt32(ctx, 0);
        auto& rt = *impl->runtime;
        const std::int32_t row = JsToInt32(ctx, argv[0], 0);
        const std::int32_t col = JsToInt32(ctx, argv[1], 0);
        Object* tile = ResolveMapTile(rt, row, col);
        if (!tile) return JS_NewInt32(ctx, 0);
        const auto cnt = UnboxOr<std::int32_t>(
            rt, rt.Call(tile, rt.FindBoundMethod(native::MethodId::TileGetBuildSlotsCount)), 0);
        return JS_NewInt32(ctx, cnt);
    });
}

JSValue ScriptApi::GetTileUnits(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        ScopedJsValue arr(ctx, JS_NewArray(ctx));
        if (!impl || !impl->runtime || argc < 2) return arr.Release();
        auto& rt = *impl->runtime;
        Object* bc = GetBattleController(rt);
        if (!bc) return arr.Release();
        const std::int32_t row = JsToInt32(ctx, argv[0], 0);
        const std::int32_t col = JsToInt32(ctx, argv[1], 0);

        bool include_chars = true;
        bool include_enemies = true;
        std::int32_t side_mask = 7;
        if (argc >= 3 && JS_IsObject(argv[2]) && !JS_IsNull(argv[2])) {
            include_chars = JsReadBoolProp(ctx, argv[2], "includeChars", true);
            include_enemies = JsReadBoolProp(ctx, argv[2], "includeEnemies", true);
            side_mask = JsReadIntProp(ctx, argv[2], "sideMask", 7);
        }

        Object* um = rt.Call(bc, "get_unitManager");
        if (!um) return arr.Release();

        std::vector<std::pair<std::uint32_t, Object*>> found;
        std::unordered_set<std::uint32_t> seen_uids;
        const auto scan_list = [&](std::string_view getter, std::int32_t default_side, bool check_cls) {
            const auto* gm = rt.TryFindMethod(um, getter, 0);
            Object* list = gm ? rt.Call(um, gm) : nullptr;
            if (!list) return;
            const auto n = UnboxOr<std::int32_t>(rt, rt.Call(list, "get_count"), 0);
            for (std::int32_t i = 0; i < n; ++i) {
                std::int32_t idx = i;
                std::array<void*, 1> a{&idx};
                Object* item = rt.Call(list, "get_Item", a);
                if (!item || !IsEntityAlive(rt, item)) continue;
                if (check_cls) {
                    const bool is_en = IsClassOrSub(rt, item, "Torappu.Battle", "Enemy");
                    if (is_en ? !include_enemies : !include_chars) continue;
                }
                const auto gp = UnboxOr<native::GridPosition>(rt, rt.Call(item, "get_gridPosition"), {});
                if (gp.row != row || gp.col != col) continue;
                const std::int32_t cside = TryReadSide(rt, item, default_side);
                if ((cside & side_mask) == 0) continue;
                const std::uint32_t uid = ReadUid(rt, item);
                if (uid == 0 || !seen_uids.insert(uid).second) continue;
                found.emplace_back(uid, item);
            }
        };
        if (include_chars) scan_list("get_characters", 1, false);
        if (include_enemies) scan_list("get_enemies", 2, false);
        if ((side_mask & 4) != 0 && (include_chars || include_enemies)) {
            scan_list("get_neutralUnits", 4, true);
        }
        std::sort(found.begin(), found.end(),
                  [](const auto& a, const auto& b) { return a.first < b.first; });

        for (std::size_t i = 0; i < found.size(); ++i) {
            JS_SetPropertyUint32(ctx, arr.val, static_cast<std::uint32_t>(i),
                                 MakeEntitySnapshotJs(ctx, *impl, rt, found[i].second));
        }
        return arr.Release();
    });
}

// ============================================================================
// Deck & Cost Meta-Rules
// ============================================================================

JSValue ScriptApi::GetCardInfo(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_NULL;
        auto& rt = *impl->runtime;
        const std::string key = JsToString(ctx, argv[0]);
        if (key.empty()) return JS_NULL;
        Object* deck = GetSide0Deck(rt);
        if (!deck) return JS_NULL;
        std::array<void*, 1> fargs{rt.NewString(key)};
        Object* card = rt.Call(deck, rt.FindBoundMethod(native::MethodId::DeckFindCardById), fargs);
        if (!card) return JS_NULL;
        return MakeCardInfoJs(ctx, rt, card);
    });
}

JSValue ScriptApi::ListDeckCards(JSContext* ctx, JSValueConst /*this_val*/, int /*argc*/, JSValueConst* /*argv*/) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        ScopedJsValue arr(ctx, JS_NewArray(ctx));
        if (!impl || !impl->runtime) return arr.Release();
        auto& rt = *impl->runtime;
        Object* deck = GetSide0Deck(rt);
        Object* cards_arr = deck ? rt.Call(deck, "get_cards") : nullptr;
        if (!cards_arr) return arr.Release();
        const std::size_t len = rt.ArrayLength(cards_arr);
        std::uint32_t out_i = 0;
        for (std::size_t i = 0; i < len; ++i) {
            if (Object* card = rt.ArrayGetValue(cards_arr, i)) {
                JS_SetPropertyUint32(ctx, arr.val, out_i++, MakeCardInfoJs(ctx, rt, card));
            }
        }
        return arr.Release();
    });
}

JSValue ScriptApi::GetCost(JSContext* ctx, JSValueConst /*this_val*/, int /*argc*/, JSValueConst* /*argv*/) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        return JS_NewInt32(ctx, (impl && impl->runtime) ? QuerySide0Int(*impl->runtime, native::MethodId::GetCost) : 0);
    });
}

JSValue ScriptApi::GetMaxCost(JSContext* ctx, JSValueConst /*this_val*/, int /*argc*/, JSValueConst* /*argv*/) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        return JS_NewInt32(ctx, (impl && impl->runtime) ? QuerySide0Int(*impl->runtime, native::MethodId::GetMaxCost) : 0);
    });
}

JSValue ScriptApi::GetMinCost(JSContext* ctx, JSValueConst /*this_val*/, int /*argc*/, JSValueConst* /*argv*/) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        return JS_NewInt32(ctx, (impl && impl->runtime) ? QuerySide0Int(*impl->runtime, native::MethodId::GetMinCost) : 0);
    });
}

JSValue ScriptApi::GetCostTimerPeriod(JSContext* ctx, JSValueConst /*this_val*/, int /*argc*/, JSValueConst* /*argv*/) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime) return JS_NewFloat64(ctx, 1.0);
        auto& rt = *impl->runtime;
        Object* bc = GetBattleController(rt);
        Object* cm = bc ? rt.Call(bc, "get_costManager") : nullptr;
        if (!cm) return JS_NewFloat64(ctx, 1.0);
        return JS_NewFloat64(ctx, static_cast<double>(UnboxOr<float>(rt, rt.Call(cm, "get_costTimerPeriodTime"), 1.0f)));
    });
}

JSValue ScriptApi::ModifyCost(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_FALSE;
        auto& rt = *impl->runtime;
        std::int32_t delta = JsToInt32(ctx, argv[0], 0);
        Object* src = (argc >= 2 && !JS_IsNull(argv[1]) && !JS_IsUndefined(argv[1]))
                          ? JsResolveEntity(ctx, *impl, rt, argv[1])
                          : nullptr;
        Object* bc = GetBattleController(rt);
        if (!bc) return JS_FALSE;
        std::int32_t side0 = 0;
        bool f1 = false;
        bool f2 = false;
        bool f3 = false;
        bool f4 = false;
        bool f5 = false;
        std::array<void*, 8> args{&delta, src, &side0, &f1, &f2, &f3, &f4, &f5};
        const bool ok = UnboxOr<bool>(rt, rt.Call(bc, rt.FindBoundMethod(native::MethodId::ModifyCost), args), false);
        return JS_NewBool(ctx, ok ? 1 : 0);
    });
}

JSValue ScriptApi::SetMinCost(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_NewInt32(ctx, 0);
        auto& rt = *impl->runtime;
        std::int32_t val = JsToInt32(ctx, argv[0], 0);
        Object* bc = GetBattleController(rt);
        if (!bc) return JS_NewInt32(ctx, 0);
        std::int32_t side0 = 0;
        bool force = true;
        std::array<void*, 3> args{&val, &side0, &force};
        const auto res = UnboxOr<std::int32_t>(rt, rt.Call(bc, rt.FindBoundMethod(native::MethodId::SetMinCost), args), 0);
        return JS_NewInt32(ctx, res);
    });
}

JSValue ScriptApi::SetMaxCost(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_NewInt32(ctx, 0);
        auto& rt = *impl->runtime;
        std::int32_t val = JsToInt32(ctx, argv[0], 99);
        Object* bc = GetBattleController(rt);
        if (!bc) return JS_NewInt32(ctx, 0);
        std::int32_t side0 = 0;
        std::array<void*, 2> args{&val, &side0};
        const auto res = UnboxOr<std::int32_t>(rt, rt.Call(bc, rt.FindBoundMethod(native::MethodId::SetMaxCost), args), 0);
        return JS_NewInt32(ctx, res);
    });
}

JSValue ScriptApi::AddCostTimerModifier(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_FALSE;
        auto& rt = *impl->runtime;
        float mul_value = static_cast<float>(JsToDouble(ctx, argv[0], 1.0));
        Object* src = JsResolveEntity(ctx, *impl, rt, argv[1]);
        if (!src) return JS_FALSE;
        std::int32_t priority = (argc >= 3 && JS_IsNumber(argv[2])) ? JsToInt32(ctx, argv[2], 0) : 0;
        bool lock_cost = (argc >= 4) && (JS_ToBool(ctx, argv[3]) > 0);
        Object* bc = GetBattleController(rt);
        if (!bc) return JS_FALSE;
        std::int32_t side0 = 0;
        std::array<void*, 5> args{&mul_value, src, &priority, &lock_cost, &side0};
        const bool ok = UnboxOr<bool>(rt, rt.Call(bc, rt.FindBoundMethod(native::MethodId::AddCostTimerModifier), args), false);
        return JS_NewBool(ctx, ok ? 1 : 0);
    });
}

JSValue ScriptApi::RemoveCostTimerModifier(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_FALSE;
        auto& rt = *impl->runtime;
        Object* src = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!src) return JS_FALSE;
        Object* bc = GetBattleController(rt);
        if (!bc) return JS_FALSE;
        std::int32_t side0 = 0;
        std::array<void*, 2> args{src, &side0};
        const bool ok = UnboxOr<bool>(rt, rt.Call(bc, rt.FindBoundMethod(native::MethodId::RemoveCostTimerModifier), args), false);
        return JS_NewBool(ctx, ok ? 1 : 0);
    });
}

JSValue ScriptApi::OverrideRawCosts(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2 || !JS_IsObject(argv[1]) || JS_IsNull(argv[1])) return JS_FALSE;
        auto& rt = *impl->runtime;
        const std::string key = JsToString(ctx, argv[0]);
        if (key.empty()) return JS_FALSE;
        std::int32_t min_cost = (argc >= 3 && JS_IsNumber(argv[2])) ? JsToInt32(ctx, argv[2], -1) : -1;
        Object* deck = GetSide0Deck(rt);
        if (!deck) return JS_FALSE;
        if (!UnboxOr<bool>(rt, rt.Call(deck, rt.FindBoundMethod(native::MethodId::DeckAllowOverrideRawCost)), false)) {
            return JS_FALSE;
        }

        auto* data_cls = rt.FindClass("Torappu.Battle", "Deck+DeckRawCostOverrideData");
        Object* data = rt.New(data_cls, true);
        Object* dict = rt.GetField<Object*>(data, "overrideCardUidSourceCost");
        if (!dict) {
            auto* dict_cls = rt.FieldClass(data_cls, "overrideCardUidSourceCost");
            dict = rt.New(dict_cls, true);
            SetRef(rt, data, "overrideCardUidSourceCost", dict);
        }
        rt.SetField(data, "minCost", &min_cost, sizeof(min_cost));

        const auto* find_by_id = rt.FindBoundMethod(native::MethodId::DeckFindCardById);
        ScopedJsProps props;
        if (props.Acquire(ctx, argv[1])) {
            for (std::uint32_t i = 0; i < props.count; ++i) {
                const char* prop_k = JS_AtomToCString(ctx, props.props[i].atom);
                if (!prop_k) continue;
                std::string prop_str(prop_k);
                JS_FreeCString(ctx, prop_k);
                ScopedJsValue pv(ctx, JS_GetProperty(ctx, argv[1], props.props[i].atom));
                if (JS_IsNumber(pv.val)) {
                    std::uint32_t card_uid = 0;
                    std::array<void*, 1> fargs{rt.NewString(prop_str)};
                    if (Object* card = rt.Call(deck, find_by_id, fargs)) {
                        card_uid = UnboxOr<std::uint32_t>(rt, rt.Call(card, "get_uniqueId"), 0);
                    } else {
                        ParseUintStrict(prop_str, card_uid);
                    }
                    if (card_uid != 0) {
                        std::int32_t cost_val = JsToInt32(ctx, pv.val, 0);
                        std::array<void*, 2> sargs{&card_uid, &cost_val};
                        rt.Call(dict, "set_Item", sargs);
                    }
                }
            }
        }

        std::array<void*, 2> oargs{rt.NewString(key), data};
        rt.Call(deck, rt.FindBoundMethod(native::MethodId::DeckAddRawCostOverrider), oargs);
        NotifyAllDeckCardsCostChanged(rt, deck);
        return JS_TRUE;
    });
}

JSValue ScriptApi::ClearRawCostOverride(JSContext* ctx, JSValueConst /*this_val*/, int /*argc*/, JSValueConst* /*argv*/) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime) return JS_FALSE;
        auto& rt = *impl->runtime;
        Object* deck = GetSide0Deck(rt);
        if (!deck) return JS_FALSE;
        rt.Call(deck, rt.FindBoundMethod(native::MethodId::DeckClearRawCost));
        NotifyAllDeckCardsCostChanged(rt, deck);
        return JS_TRUE;
    });
}

JSValue ScriptApi::SortDeck(JSContext* ctx, JSValueConst /*this_val*/, int /*argc*/, JSValueConst* /*argv*/) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime) return JS_FALSE;
        auto& rt = *impl->runtime;
        Object* bc = GetBattleController(rt);
        if (!bc) return JS_FALSE;
        std::int32_t side0 = 0;
        std::array<void*, 2> sargs{&side0, nullptr};
        rt.Call(bc, rt.FindBoundMethod(native::MethodId::SortDeckRuntime), sargs);
        std::array<void*, 1> dargs{&side0};
        if (Object* deck = rt.Call(bc, rt.FindBoundMethod(native::MethodId::GetSideDeck), dargs)) {
            std::array<void*, 1> null_arg{nullptr};
            rt.Call(deck, rt.FindBoundMethod(native::MethodId::DeckOnCardListChanged), null_arg);
        }
        return JS_TRUE;
    });
}

JSValue ScriptApi::MoveCardToIndex(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_FALSE;
        auto& rt = *impl->runtime;
        const std::string key = JsToString(ctx, argv[0]);
        std::uint32_t target_uid = 0;
        if (JS_IsNumber(argv[0])) {
            target_uid = JsExtractUid(ctx, argv[0]);
        } else {
            ParseUintStrict(key, target_uid);
        }
        if (key.empty() && target_uid == 0) return JS_FALSE;
        const std::int32_t req_idx = JsToInt32(ctx, argv[1], 0);
        Object* deck = GetSide0Deck(rt);
        Object* cards_arr = deck ? rt.Call(deck, "get_cards") : nullptr;
        if (!cards_arr) return JS_FALSE;
        const std::size_t len = rt.ArrayLength(cards_arr);
        if (len == 0) return JS_FALSE;

        std::size_t cur_idx = len;
        Object* target_card = nullptr;
        for (std::size_t i = 0; i < len; ++i) {
            Object* c = rt.ArrayGetValue(cards_arr, i);
            if (!c) continue;
            const bool match_key = !key.empty() && (ReadStrOr(rt, rt.Call(c, "get_key")) == key);
            const bool match_uid = (target_uid != 0) &&
                                   (UnboxOr<std::uint32_t>(rt, rt.Call(c, "get_uniqueId"), 0) == target_uid);
            if (match_key || match_uid) {
                cur_idx = i;
                target_card = c;
                break;
            }
        }
        if (!target_card || cur_idx >= len) return JS_FALSE;
        const std::size_t dst_idx = (req_idx <= 0)
                                        ? static_cast<std::size_t>(0)
                                        : std::min(static_cast<std::size_t>(req_idx), len - 1);
        if (cur_idx != dst_idx) {
            if (dst_idx < cur_idx) {
                for (std::size_t i = cur_idx; i > dst_idx; --i) {
                    rt.ArraySetValue(cards_arr, i, rt.ArrayGetValue(cards_arr, i - 1));
                }
            } else {
                for (std::size_t i = cur_idx; i < dst_idx; ++i) {
                    rt.ArraySetValue(cards_arr, i, rt.ArrayGetValue(cards_arr, i + 1));
                }
            }
            rt.ArraySetValue(cards_arr, dst_idx, target_card);
        }
        std::array<void*, 1> null_arg{nullptr};
        rt.Call(deck, rt.FindBoundMethod(native::MethodId::DeckOnCardListChanged), null_arg);
        return JS_TRUE;
    });
}

JSValue ScriptApi::HideCard(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_FALSE;
        auto& rt = *impl->runtime;
        const std::string key = JsToString(ctx, argv[0]);
        if (key.empty()) return JS_FALSE;
        const bool hide = (JS_ToBool(ctx, argv[1]) > 0);
        const std::string reason = (argc >= 3 && JS_IsString(argv[2])) ? JsToString(ctx, argv[2]) : "deck_default_hidden";
        bool force = (argc >= 4 && !JS_IsUndefined(argv[3]) && !JS_IsNull(argv[3]))
                         ? (JS_ToBool(ctx, argv[3]) > 0)
                         : false;
        Object* deck = GetSide0Deck(rt);
        if (!deck) return JS_FALSE;
        std::array<void*, 1> fargs{rt.NewString(key)};
        Object* card = rt.Call(deck, rt.FindBoundMethod(native::MethodId::DeckFindCardById), fargs);
        if (!card) return JS_FALSE;
        Object* rs = rt.NewString(reason);
        if (hide) {
            std::array<void*, 3> hargs{card, rs, &force};
            const bool ok = UnboxOr<bool>(
                rt, rt.Call(deck, rt.FindBoundMethod(native::MethodId::DeckHideCard), hargs), false);
            return JS_NewBool(ctx, ok ? 1 : 0);
        }
        std::array<void*, 2> aargs{card, rs};
        bool ok = UnboxOr<bool>(
            rt, rt.Call(deck, rt.FindBoundMethod(native::MethodId::DeckActivateHiddenCard), aargs), false);
        if (force && UnboxOr<bool>(rt, rt.Call(card, "get_isHidden"), false)) {
            bool val_false = false;
            std::array<void*, 2> sargs{&val_false, rs};
            rt.Call(card, rt.FindBoundMethod(native::MethodId::DeckCardSetHidden), sargs);
            ok = !UnboxOr<bool>(rt, rt.Call(card, "get_isHidden"), false);
        }
        return JS_NewBool(ctx, ok ? 1 : 0);
    });
}

JSValue ScriptApi::ForceRechargeCard(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_FALSE;
        auto& rt = *impl->runtime;
        const std::string key = JsToString(ctx, argv[0]);
        if (key.empty()) return JS_FALSE;
        std::int32_t count = (argc >= 2 && JS_IsNumber(argv[1])) ? JsToInt32(ctx, argv[1], 1) : 1;
        bool extend_max_deploy = (argc >= 3 && !JS_IsUndefined(argv[2]) && !JS_IsNull(argv[2]))
                                     ? (JS_ToBool(ctx, argv[2]) > 0)
                                     : false;
        std::int32_t timing = (argc >= 4 && JS_IsNumber(argv[3])) ? JsToInt32(ctx, argv[3], 0) : 0;
        bool refresh = (argc >= 5 && !JS_IsUndefined(argv[4]) && !JS_IsNull(argv[4]))
                           ? (JS_ToBool(ctx, argv[4]) > 0)
                           : false;
        Object* deck = GetSide0Deck(rt);
        if (!deck) return JS_FALSE;
        std::array<void*, 1> fargs{rt.NewString(key)};
        Object* card = rt.Call(deck, rt.FindBoundMethod(native::MethodId::DeckFindCardById), fargs);
        if (!card || !IsClassOrSub(rt, card, "Torappu.Battle", "Deck+TokenCard")) return JS_FALSE;
        std::array<void*, 4> rargs{&count, &timing, &refresh, &extend_max_deploy};
        rt.Call(card, rt.FindBoundMethod(native::MethodId::TokenCardForceRecharge), rargs);
        std::array<void*, 1> cargs{card};
        rt.Call(deck, rt.FindBoundMethod(native::MethodId::DeckOnCardListChanged), cargs);
        return JS_TRUE;
    });
}

JSValue ScriptApi::RechargeCard(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_FALSE;
        auto& rt = *impl->runtime;
        const std::string key = JsToString(ctx, argv[0]);
        std::int32_t count = (argc >= 2) ? JsToInt32(ctx, argv[1], 1) : 1;
        std::int32_t timing = (argc >= 3) ? JsToInt32(ctx, argv[2], 0) : 0;  // 0=NORMAL, 1=ON_FINISH
        bool refresh = (argc >= 4) ? (JS_ToBool(ctx, argv[3]) > 0) : false;
        Object* deck = GetSide0Deck(rt);
        if (!deck) return JS_FALSE;
        std::array<void*, 4> rargs{rt.NewString(key), &count, &timing, &refresh};
        rt.Call(deck, rt.FindBoundMethod(native::MethodId::DeckRechargeTokenByKey), rargs);
        return JS_TRUE;
    });
}

JSValue ScriptApi::GetRemainingDeployCnt(JSContext* ctx, JSValueConst /*this_val*/, int /*argc*/, JSValueConst* /*argv*/) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        return JS_NewInt32(
            ctx, (impl && impl->runtime) ? QuerySide0Int(*impl->runtime, native::MethodId::GetRemainingCharacterCnt) : 0);
    });
}

}  // namespace ark::engine
