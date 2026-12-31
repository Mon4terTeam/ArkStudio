#include "script_engine_internal.h"

#include "custom_stage_system.h"
#include "json_helpers.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <string>
#include <utility>
#include <vector>

namespace ark::engine {

using il2cpp::Object;
using il2cpp::Runtime;
using Json = nlohmann::json;
using namespace script_internal;

// ============================================================================
// Kinematics Registration (Trajectories, Pursuit & Eased Graphic Height)
// ============================================================================

JSValue ScriptApi::SetProjectileTrajectory(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2 || !JS_IsObject(argv[1]) || JS_IsNull(argv[1])) return JS_FALSE;
        auto& rt = *impl->runtime;
        const std::uint32_t puid = JsExtractUid(ctx, argv[0]);
        const auto pit = impl->live_projectiles.find(puid);
        if (pit == impl->live_projectiles.end() || !pit->second) return JS_FALSE;
        Object* proj = pit->second;
        if (rt.GetField<bool>(proj, "m_isStopped")) return JS_FALSE;

        JSValueConst spec = argv[1];
        ScopedJsValue kind_v(ctx, JS_GetPropertyStr(ctx, spec, "kind"));
        const std::string kind_s = JsToString(ctx, kind_v.val);

        CustomTrajectory traj{};
        if (kind_s == "orbit") {
            traj.kind = CustomTrajectory::Kind::Orbit;
        } else if (kind_s == "rebound") {
            traj.kind = CustomTrajectory::Kind::Rebound;
        } else if (kind_s == "boomerang") {
            traj.kind = CustomTrajectory::Kind::Boomerang;
        } else {
            impl->RecordError("ark.setProjectileTrajectory", "Unknown trajectory kind: " + kind_s);
            return JS_FALSE;
        }

        const auto pos = UnboxOr<native::Vector2>(rt, rt.Call(proj, "get_mapPosition"), {});
        traj.x = static_cast<double>(pos.x);
        traj.y = static_cast<double>(pos.y);

        const auto src_ptr = rt.GetField<ObjectPtr>(proj, "m_source");
        const std::uint32_t default_src_uid = src_ptr.obj ? ReadUid(rt, src_ptr.obj) : 0;
        traj.source_uid = JsReadUidProp(ctx, spec, "sourceUid", default_src_uid);

        {
            ScopedJsValue ts_v(ctx, JS_GetPropertyStr(ctx, spec, "targetSide"));
            if (JS_IsNumber(ts_v.val)) {
                traj.target_side = JsToInt32(ctx, ts_v.val, 2);
            } else {
                traj.target_side = 2;  // fallback ENEMY
                if (Object* src_ent = FindLiveEntityByUid(*impl, rt, traj.source_uid)) {
                    const std::int32_t src_side = TryReadSide(rt, src_ent, 1);
                    traj.target_side = (src_side == 2) ? 1 : 2;
                }
            }
        }

        traj.hit_radius = std::max(0.0, JsReadNumProp(ctx, spec, "hitRadius", 0.0));
        const double cd_s = JsReadNumProp(ctx, spec, "hitCooldown", JsReadNumProp(ctx, spec, "hitInterval", 0.25));
        traj.hit_cooldown_ticks = std::max(1, static_cast<std::int32_t>(std::llround(std::max(0.033, cd_s) * 30.0)));
        traj.deal_damage = JsReadBoolProp(ctx, spec, "dealDamage", false);
        traj.damage_type = static_cast<std::int32_t>(JsReadNumProp(ctx, spec, "damageType", 1.0));
        traj.atk_scale = JsReadNumProp(ctx, spec, "atkScale", 1.0);
        traj.raw_damage = JsReadNumProp(ctx, spec, "rawDamage", 0.0);
        traj.apply_way = static_cast<std::int32_t>(JsReadNumProp(ctx, spec, "applyWay", 3.0));
        traj.attack_type = static_cast<std::int32_t>(JsReadNumProp(ctx, spec, "attackType", 8.0));
        traj.motion_mask = static_cast<std::int32_t>(JsReadNumProp(ctx, spec, "motionMask", 3.0));
        traj.respect_target_free = JsReadBoolProp(ctx, spec, "respectTargetFree", true);
        traj.respect_invincible = JsReadBoolProp(ctx, spec, "respectInvincible", false);

        if (traj.kind == CustomTrajectory::Kind::Orbit) {
            traj.center_uid = JsReadUidProp(ctx, spec, "centerUid", 0);
            traj.center_proj_uid = JsReadUidProp(ctx, spec, "centerProjUid", 0);
            traj.stop_with_center = JsReadBoolProp(ctx, spec, "stopWithCenter", false);
            traj.center_x = JsReadNumProp(ctx, spec, "centerX", traj.x);
            traj.center_y = JsReadNumProp(ctx, spec, "centerY", traj.y);
            if (traj.center_proj_uid != 0) {
                if (const auto ctit = impl->custom_trajectories.find(traj.center_proj_uid);
                    ctit != impl->custom_trajectories.end()) {
                    traj.center_x = ctit->second.x;
                    traj.center_y = ctit->second.y;
                } else if (const auto cpit = impl->live_projectiles.find(traj.center_proj_uid);
                           cpit != impl->live_projectiles.end() && cpit->second) {
                    const auto cpos = UnboxOr<native::Vector2>(rt, rt.Call(cpit->second, "get_mapPosition"), {});
                    traj.center_x = static_cast<double>(cpos.x);
                    traj.center_y = static_cast<double>(cpos.y);
                }
            } else if (traj.center_uid != 0) {
                if (Object* c_ent = FindLiveEntityByUid(*impl, rt, traj.center_uid)) {
                    const auto cpos = UnboxOr<native::Vector2>(rt, rt.Call(c_ent, "get_mapPosition"), {});
                    traj.center_x = static_cast<double>(cpos.x);
                    traj.center_y = static_cast<double>(cpos.y);
                } else if (const auto ctit = impl->custom_trajectories.find(traj.center_uid);
                           ctit != impl->custom_trajectories.end()) {
                    traj.center_proj_uid = traj.center_uid;
                    traj.center_uid = 0;
                    traj.center_x = ctit->second.x;
                    traj.center_y = ctit->second.y;
                } else if (const auto cpit = impl->live_projectiles.find(traj.center_uid);
                           cpit != impl->live_projectiles.end() && cpit->second) {
                    traj.center_proj_uid = traj.center_uid;
                    traj.center_uid = 0;
                    const auto cpos = UnboxOr<native::Vector2>(rt, rt.Call(cpit->second, "get_mapPosition"), {});
                    traj.center_x = static_cast<double>(cpos.x);
                    traj.center_y = static_cast<double>(cpos.y);
                }
            }
            traj.radius = std::max(0.0, JsReadNumProp(ctx, spec, "radius", 1.5));
            traj.angular_speed = JsReadNumProp(ctx, spec, "angularSpeed", 3.141592653589793);
            traj.radial_speed = JsReadNumProp(ctx, spec, "radialSpeed", 0.0);
            traj.angle = JsReadNumProp(ctx, spec, "startAngle", 0.0);
            traj.x = traj.center_x + std::cos(traj.angle) * traj.radius;
            traj.y = traj.center_y + std::sin(traj.angle) * traj.radius;
            native::Vector2 init_v{static_cast<float>(traj.x), static_cast<float>(traj.y)};
            std::array<void*, 1> pa{&init_v};
            rt.Call(proj, rt.FindBoundMethod(native::MethodId::VisualObjectSetPositionVec2), pa);
            Object* gproj = rt.HasField(rt.GetObjectClass(proj), "m_graphicProjectile")
                                ? rt.GetField<Object*>(proj, "m_graphicProjectile")
                                : nullptr;
            if (gproj) {
                rt.Call(gproj, rt.FindBoundMethod(native::MethodId::VisualObjectSetPositionVec2), pa);
            }
            const double tan_x = -std::sin(traj.angle) * traj.angular_speed * std::max(traj.radius, 1.0) +
                                 std::cos(traj.angle) * traj.radial_speed;
            const double tan_y =  std::cos(traj.angle) * traj.angular_speed * std::max(traj.radius, 1.0) +
                                 std::sin(traj.angle) * traj.radial_speed;
            const double tan_len = std::sqrt(tan_x * tan_x + tan_y * tan_y);
            if (tan_len > 1e-6) {
                native::Vector3 dir_v{static_cast<float>(tan_x / tan_len), static_cast<float>(tan_y / tan_len), 0.0f};
                const auto rotate_proj = [&](Object* p) {
                    if (!p || !rt.HasField(rt.GetObjectClass(p), "m_movement")) return;
                    if (Object* mov = rt.GetField<Object*>(p, "m_movement")) {
                        std::array<void*, 1> dargs{&dir_v};
                        rt.Call(mov, rt.FindBoundMethod(native::MethodId::BasicMovementSetMoveDirection), dargs);
                        rt.Call(mov, rt.FindBoundMethod(native::MethodId::BasicMovementRotateToCertainDirection), dargs);
                    }
                };
                rotate_proj(proj);
                if (gproj && rt.HasField(rt.GetObjectClass(gproj), "m_isStopped") &&
                    !rt.GetField<bool>(gproj, "m_isStopped")) {
                    rotate_proj(gproj);
                }
            }
        } else if (traj.kind == CustomTrajectory::Kind::Rebound) {
            traj.vx = JsReadNumProp(ctx, spec, "vx", 3.0);
            traj.vy = JsReadNumProp(ctx, spec, "vy", 0.0);
            traj.max_bounces = static_cast<std::int32_t>(JsReadNumProp(ctx, spec, "maxBounces", 5.0));
            traj.bounce_on_highland = JsReadBoolProp(ctx, spec, "bounceOnHighland", true);
            traj.bounce_on_bounds = JsReadBoolProp(ctx, spec, "bounceOnBounds", true);
            traj.bounce_on_unpassable = JsReadBoolProp(ctx, spec, "bounceOnUnpassable", false);
            traj.bounce_on_enemy = JsReadBoolProp(ctx, spec, "bounceOnEnemy", false);
            traj.bounce_on_source = JsReadBoolProp(ctx, spec, "bounceOnSource", false);
            traj.bounce_on_obstacle = JsReadBoolProp(ctx, spec, "bounceOnObstacle", false);
            const double def_br = (traj.hit_radius > 0.0) ? std::clamp(traj.hit_radius, 0.35, 0.65) : 0.45;
            traj.bounce_entity_radius = std::max(0.05, JsReadNumProp(ctx, spec, "bounceRadius", def_br));
            {
                ScopedJsValue bu_v(ctx, JS_GetPropertyStr(ctx, spec, "bounceOnUids"));
                if (JS_IsArray(bu_v.val)) {
                    JSValue len_v = JS_GetPropertyStr(ctx, bu_v.val, "length");
                    std::uint32_t len = 0;
                    JS_ToUint32(ctx, &len, len_v);
                    JS_FreeValue(ctx, len_v);
                    for (std::uint32_t i = 0; i < len && i < 256; ++i) {
                        ScopedJsValue item(ctx, JS_GetPropertyUint32(ctx, bu_v.val, i));
                        const std::uint32_t u = JsExtractUid(ctx, item.val);
                        if (u != 0) traj.bounce_on_uids.push_back(u);
                    }
                    std::sort(traj.bounce_on_uids.begin(), traj.bounce_on_uids.end());
                    traj.bounce_on_uids.erase(std::unique(traj.bounce_on_uids.begin(), traj.bounce_on_uids.end()),
                                              traj.bounce_on_uids.end());
                }
            }
            traj.left_source_clearance = true;
            if (traj.bounce_on_source && traj.source_uid != 0) {
                if (Object* src_ent = FindLiveEntityByUid(*impl, rt, traj.source_uid)) {
                    if (IsEntityAlive(rt, src_ent)) {
                        const auto spos = UnboxOr<native::Vector2>(rt, rt.Call(src_ent, "get_mapPosition"), {});
                        const double dx_s = traj.x - static_cast<double>(spos.x);
                        const double dy_s = traj.y - static_cast<double>(spos.y);
                        const double clr = traj.bounce_entity_radius + 0.15;
                        if ((dx_s * dx_s + dy_s * dy_s) < (clr * clr)) {
                            traj.left_source_clearance = false;
                        }
                    }
                }
            }
            traj.stop_on_max_bounces = JsReadBoolProp(ctx, spec, "stopOnMaxBounces", true);
            traj.wall_radius = std::clamp(JsReadNumProp(ctx, spec, "wallRadius", 0.20), 0.0, 0.45);
            traj.speed_scale_per_bounce = JsReadNumProp(ctx, spec, "speedScalePerBounce", 1.0);
            traj.start_row = TileCoordFromPos(traj.y);
            traj.start_col = TileCoordFromPos(traj.x);
            traj.left_start_tile = true;
            if (Object* bc = GetBattleController(rt)) {
                if (Object* map = rt.Call(bc, "get_map")) {
                    std::int32_t mw = 0;
                    std::int32_t mh = 0;
                    if (ReadMapSize(rt, map, mw, mh)) {
                        const bool on_hi = traj.bounce_on_highland &&
                                           IsHighlandTile(rt, map, mw, mh, traj.start_row, traj.start_col);
                        const bool on_unp = traj.bounce_on_unpassable &&
                                            IsUnpassableTile(rt, map, mw, mh, traj.start_row, traj.start_col);
                        traj.left_start_tile = !(on_hi || on_unp);
                    }
                }
            }
        } else {
            traj.origin_x = traj.x;
            traj.origin_y = traj.y;
            double dx = JsReadNumProp(ctx, spec, "dirX", 1.0);
            double dy = JsReadNumProp(ctx, spec, "dirY", 0.0);
            const double norm = std::sqrt(dx * dx + dy * dy);
            if (norm > 1e-6) {
                dx /= norm;
                dy /= norm;
            } else {
                dx = 1.0;
                dy = 0.0;
            }
            traj.dir_x = dx;
            traj.dir_y = dy;
            traj.speed = std::max(0.1, JsReadNumProp(ctx, spec, "speed", 4.0));
            traj.max_dist = std::max(0.1, JsReadNumProp(ctx, spec, "maxDist", 3.0));
            traj.return_to_source = JsReadBoolProp(ctx, spec, "returnToSource", true);
            traj.traveled = 0.0;
            traj.returning = false;
        }

        // Suppress vanilla BasicMovement so it never fights our custom trajectory or triggers premature DealReached.
        if (rt.HasField(rt.GetObjectClass(proj), "m_movement")) {
            if (Object* mov = rt.GetField<Object*>(proj, "m_movement")) {
                if (rt.HasField(rt.GetObjectClass(mov), "m_reachedTarget")) {
                    bool reached_true = true;
                    rt.SetField(mov, "m_reachedTarget", &reached_true, sizeof(reached_true));
                }
            }
        }

        impl->custom_trajectories[puid] = std::move(traj);
        impl->SyncHotHookFlags();
        return JS_TRUE;
    });
}

JSValue ScriptApi::ClearProjectileTrajectory(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    auto* impl = ImplOf(ctx);
    if (!impl || argc < 1) return JS_FALSE;
    const std::uint32_t puid = JsExtractUid(ctx, argv[0]);
    const bool removed = impl->custom_trajectories.erase(puid) > 0;
    impl->SyncHotHookFlags();
    return JS_NewBool(ctx, removed ? 1 : 0);
}

JSValue ScriptApi::SetUnitPursuit(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2 || !JS_IsObject(argv[1]) || JS_IsNull(argv[1])) return JS_FALSE;
        auto& rt = *impl->runtime;
        Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!ent || !IsClassOrSub(rt, ent, "Torappu.Battle", "Enemy")) return JS_FALSE;
        const std::uint32_t uid = ReadUid(rt, ent);
        if (uid == 0) return JS_FALSE;

        JSValueConst spec_v = argv[1];
        ScopedJsValue mode_v(ctx, JS_GetPropertyStr(ctx, spec_v, "mode"));
        const std::string mode_s = JsToString(ctx, mode_v.val);

        PursuitSpec spec{};
        if (mode_s == "target_uid") {
            spec.mode = PursuitSpec::Mode::TargetUid;
        } else if (mode_s == "lowest_hp_ally") {
            spec.mode = PursuitSpec::Mode::LowestHpAlly;
        } else if (mode_s == "lowest_hp_ratio_ally") {
            spec.mode = PursuitSpec::Mode::LowestHpRatioAlly;
        } else if (mode_s == "highest_atk_ally") {
            spec.mode = PursuitSpec::Mode::HighestAtkAlly;
        } else if (mode_s == "nearest_enemy") {
            spec.mode = PursuitSpec::Mode::NearestEnemy;
        } else if (mode_s == "nearest_ally") {
            spec.mode = PursuitSpec::Mode::NearestAlly;
        } else if (mode_s == "point") {
            spec.mode = PursuitSpec::Mode::Point;
        } else {
            impl->RecordError("ark.setUnitPursuit", "Unknown pursuit mode: " + mode_s);
            return JS_FALSE;
        }

        spec.target_uid = JsReadUidProp(ctx, spec_v, "targetUid", 0);
        spec.target_x = JsReadNumProp(ctx, spec_v, "x", 0.0);
        spec.target_y = JsReadNumProp(ctx, spec_v, "y", 0.0);
        spec.speed_scale = std::max(0.0, JsReadNumProp(ctx, spec_v, "speedScale", 1.0));
        spec.stop_dist = std::max(0.0, JsReadNumProp(ctx, spec_v, "stopDist", 0.25));
        {
            ScopedJsValue rpv(ctx, JS_GetPropertyStr(ctx, spec_v, "respectPassable"));
            if (JS_IsBool(rpv.val)) {
                spec.respect_passable = (JS_ToBool(ctx, rpv.val) > 0);
            } else {
                spec.respect_passable = (TryReadMotionMode(rt, ent, 0) == 0);
            }
        }
        {
            ScopedJsValue otl_v(ctx, JS_GetPropertyStr(ctx, spec_v, "onTargetLost"));
            if (JS_IsString(otl_v.val)) {
                const std::string otl_s = JsToString(ctx, otl_v.val);
                if (otl_s == "route") {
                    spec.fallback_to_route_on_lost = true;
                } else if (otl_s == "hold") {
                    spec.fallback_to_route_on_lost = false;
                } else {
                    impl->RecordError("ark.setUnitPursuit", "Unknown onTargetLost policy: " + otl_s);
                    return JS_FALSE;
                }
            }
        }
        spec.respect_target_free = JsReadBoolProp(ctx, spec_v, "respectTargetFree", true);
        spec.respect_taunt = JsReadBoolProp(ctx, spec_v, "respectTaunt", false);
        spec.prefer_unblocked = JsReadBoolProp(ctx, spec_v, "preferUnblocked", false);
        {
            ScopedJsValue ease_v(ctx, JS_GetPropertyStr(ctx, spec_v, "easing"));
            if (JS_IsString(ease_v.val)) {
                const std::string ease_s = JsToString(ctx, ease_v.val);
                if (!ParseEasingType(ease_s, spec.easing)) {
                    impl->RecordError("ark.setUnitPursuit", "Unknown easing curve: " + ease_s);
                    return JS_FALSE;
                }
            }
        }
        spec.duration_sec = std::max(
            0.0, JsReadNumProp(ctx, spec_v, "durationSec", JsReadNumProp(ctx, spec_v, "duration", 0.0)));
        spec.min_speed_scale = std::max(0.0, JsReadNumProp(ctx, spec_v, "minSpeedScale", 0.0));
        spec.max_speed_scale = std::max(0.0, JsReadNumProp(ctx, spec_v, "maxSpeedScale", 0.0));

        impl->pursuits[uid] = spec;
        impl->SyncHotHookFlags();
        return JS_TRUE;
    });
}

JSValue ScriptApi::ClearUnitPursuit(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_FALSE;
        std::uint32_t uid = JsExtractUid(ctx, argv[0]);
        if (uid == 0) {
            if (Object* ent = JsResolveEntity(ctx, *impl, *impl->runtime, argv[0])) {
                uid = ReadUid(*impl->runtime, ent);
            }
        }
        const bool removed = impl->pursuits.erase(uid) > 0;
        impl->SyncHotHookFlags();
        return JS_NewBool(ctx, removed ? 1 : 0);
    });
}

JSValue ScriptApi::AnimateHeight(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 2) return JS_FALSE;
        auto& rt = *impl->runtime;
        Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!ent || !IsClassOrSub(rt, ent, "Torappu.Battle", "Unit")) return JS_FALSE;
        const std::uint32_t uid = ReadUid(rt, ent);
        if (uid == 0) return JS_FALSE;

        const double target_h = JsToDouble(ctx, argv[1], 0.0);
        const double duration_sec =
            (argc >= 3 && JS_IsNumber(argv[2])) ? std::max(0.0, JsToDouble(ctx, argv[2], 0.0)) : 0.0;

        ScriptEasingType easing = ScriptEasingType::Linear;
        if (argc >= 4 && JS_IsString(argv[3])) {
            const std::string ease_s = JsToString(ctx, argv[3]);
            if (!ParseEasingType(ease_s, easing)) {
                impl->RecordError("ark.animateHeight", "Unknown easing curve: " + ease_s);
                return JS_FALSE;
            }
        }
        const bool use_global_pos =
            (argc >= 5 && JS_IsBool(argv[4])) ? (JS_ToBool(ctx, argv[4]) > 0) : false;

        if (duration_sec <= 1e-6) {
            impl->height_anims.erase(uid);
            const bool ok = ApplyUnitGraphicHeightOffset(rt, ent, target_h, use_global_pos);
            if (ok) impl->current_height_offset[uid] = target_h;
            return JS_NewBool(ctx, ok ? 1 : 0);
        }

        double start_h = 0.0;
        const bool has_active_anim = impl->height_anims.contains(uid);
        const auto cur_it = impl->current_height_offset.find(uid);
        if (has_active_anim && cur_it != impl->current_height_offset.end()) {
            start_h = cur_it->second;
        } else if (!use_global_pos) {
            if (const auto live_h = ReadLiveUnitGraphicHeightOffset(rt, ent); live_h.has_value()) {
                start_h = *live_h;
            } else if (cur_it != impl->current_height_offset.end()) {
                start_h = cur_it->second;
            }
        } else if (cur_it != impl->current_height_offset.end()) {
            start_h = cur_it->second;
        }

        HeightAnimSpec anim{};
        anim.start_height = start_h;
        anim.target_height = target_h;
        anim.elapsed_ticks = 0;
        anim.total_ticks =
            std::max<std::int32_t>(1, static_cast<std::int32_t>(std::llround(duration_sec * 30.0)));
        anim.easing = easing;
        anim.use_global_pos = use_global_pos;
        impl->height_anims[uid] = anim;
        impl->current_height_offset[uid] = start_h;
        return JS_TRUE;
    });
}

JSValue ScriptApi::GetHeightOffset(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        if (!impl || !impl->runtime || argc < 1) return JS_NewFloat64(ctx, 0.0);
        auto& rt = *impl->runtime;
        Object* ent = JsResolveEntity(ctx, *impl, rt, argv[0]);
        if (!ent || !IsClassOrSub(rt, ent, "Torappu.Battle", "Unit")) return JS_NewFloat64(ctx, 0.0);
        const std::uint32_t uid = ReadUid(rt, ent);
        if (uid != 0 && impl->height_anims.contains(uid)) {
            const auto it = impl->current_height_offset.find(uid);
            if (it != impl->current_height_offset.end()) return JS_NewFloat64(ctx, it->second);
        }
        if (const auto live_h = ReadLiveUnitGraphicHeightOffset(rt, ent); live_h.has_value()) {
            return JS_NewFloat64(ctx, *live_h);
        }
        if (uid != 0) {
            const auto it = impl->current_height_offset.find(uid);
            if (it != impl->current_height_offset.end()) return JS_NewFloat64(ctx, it->second);
        }
        return JS_NewFloat64(ctx, 0.0);
    });
}

// ============================================================================
// Generic Custom Stage Mechanics APIs (CustomStageSystem)
// ============================================================================

JSValue ScriptApi::StageCreateZone(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        if (argc < 1 || !JS_IsObject(argv[0]) || JS_IsNull(argv[0])) return JS_FALSE;
        const Json spec = JsValueToJson(ctx, argv[0]);
        if (!spec.is_object() || !spec.contains("id") || !spec["id"].is_string()) return JS_FALSE;

        StageZoneDef def{};
        def.id = json::StrField(spec, "id");
        def.kind = json::StrField(spec, "kind", def.kind);
        def.style = json::StrField(spec, "style", def.style);
        def.active = json::BoolField(spec, "active", def.active);
        if (spec.contains("hostUid") && spec["hostUid"].is_number()) {
            def.host_uid = static_cast<std::uint32_t>(spec["hostUid"].get<double>());
        }
        if (spec.contains("radius") && spec["radius"].is_number()) {
            def.radius = json::IntField(spec, "radius");
        }
        def.range_id = json::StrField(spec, "rangeId");
        if (spec.contains("center")) {
            const auto& ct = spec["center"];
            if (ct.is_array() && ct.size() >= 2 && ct[0].is_number() && ct[1].is_number()) {
                def.center = std::make_pair(static_cast<std::int32_t>(ct[0].get<double>()),
                                            static_cast<std::int32_t>(ct[1].get<double>()));
            } else if (ct.is_object() && ct.contains("row") && ct.contains("col")) {
                def.center = std::make_pair(json::IntField(ct, "row"), json::IntField(ct, "col"));
            }
        }
        if (spec.contains("tiles") && spec["tiles"].is_array()) {
            for (const auto& g : spec["tiles"]) {
                if (g.is_array() && g.size() >= 2 && g[0].is_number() && g[1].is_number()) {
                    def.tiles.emplace_back(static_cast<std::int32_t>(g[0].get<double>()),
                                           static_cast<std::int32_t>(g[1].get<double>()));
                } else if (g.is_object() && g.contains("row") && g.contains("col")) {
                    def.tiles.emplace_back(json::IntField(g, "row"), json::IntField(g, "col"));
                }
            }
        }
        if (spec.contains("offsets") && spec["offsets"].is_array()) {
            for (const auto& g : spec["offsets"]) {
                if (g.is_array() && g.size() >= 2 && g[0].is_number() && g[1].is_number()) {
                    def.offsets.emplace_back(static_cast<std::int32_t>(g[0].get<double>()),
                                             static_cast<std::int32_t>(g[1].get<double>()));
                }
            }
        }
        def.tags = json::StrArrayField(spec, "tags");
        if (spec.contains("params") && spec["params"].is_object()) def.params = spec["params"];
        if (spec.contains("zoneBuffs") && spec["zoneBuffs"].is_array()) {
            for (const auto& zb : spec["zoneBuffs"]) {
                if (!zb.is_object()) continue;
                StageZoneBuffDef bdef{};
                bdef.buff_keys = json::StrArrayField(zb, "buffKeys");
                bdef.target_side = json::IntField(zb, "targetSide", bdef.target_side);
                bdef.target_motion = json::IntField(zb, "targetMotion", bdef.target_motion);
                bdef.include_tokens = json::BoolField(zb, "includeTokens", bdef.include_tokens);
                bdef.include_traps = json::BoolField(zb, "includeTraps", bdef.include_traps);
                if (zb.contains("sourceUid") && zb["sourceUid"].is_number()) {
                    const auto suid = static_cast<std::int64_t>(zb["sourceUid"].get<double>());
                    if (suid > 0) bdef.source_uid = static_cast<std::uint32_t>(suid);
                }
                if (!bdef.buff_keys.empty()) def.zone_buffs.push_back(std::move(bdef));
            }
        }
        if (spec.contains("tileRewrite") && spec["tileRewrite"].is_object()) {
            const auto& tr = spec["tileRewrite"];
            StageTileRewriteDef trd{};
            trd.enabled = json::BoolField(tr, "enabled", true);
            if (tr.contains("passableMask") && tr["passableMask"].is_number()) {
                trd.passable_mask = json::IntField(tr, "passableMask");
            }
            if (tr.contains("buildableType") && tr["buildableType"].is_number()) {
                trd.buildable_type = json::IntField(tr, "buildableType");
            }
            if (tr.contains("heightType") && tr["heightType"].is_number()) {
                trd.height_type = json::IntField(tr, "heightType");
            }
            if (tr.contains("advancedBuildMask") && tr["advancedBuildMask"].is_number()) {
                trd.advanced_build_mask = json::IntField(tr, "advancedBuildMask");
            }
            trd.update_routes = json::BoolField(tr, "updateRoutes", trd.update_routes);
            def.tile_rewrite = trd;
        }
        return JS_NewBool(ctx, CustomStageSystem::Instance().CreateOrUpdateZone(std::move(def)) ? 1 : 0);
    });
}

JSValue ScriptApi::StageRemoveZone(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        if (argc < 1) return JS_FALSE;
        const std::string zid = JsToString(ctx, argv[0]);
        const std::string reason = (argc >= 2 && !JS_IsUndefined(argv[1]) && !JS_IsNull(argv[1]))
                                       ? JsToString(ctx, argv[1])
                                       : std::string("removed");
        return JS_NewBool(ctx, CustomStageSystem::Instance().RemoveZone(zid, reason) ? 1 : 0);
    });
}

JSValue ScriptApi::StageSetZoneActive(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        if (argc < 2) return JS_FALSE;
        const std::string zid = JsToString(ctx, argv[0]);
        const bool active = JS_ToBool(ctx, argv[1]) > 0;
        return JS_NewBool(ctx, CustomStageSystem::Instance().SetZoneActive(zid, active) ? 1 : 0);
    });
}

JSValue ScriptApi::StageGetZone(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        if (argc < 1) return JS_NULL;
        const Json z = CustomStageSystem::Instance().BuildZoneJson(JsToString(ctx, argv[0]));
        if (z.is_null()) return JS_NULL;
        const std::string s = z.dump();
        return JS_ParseJSON(ctx, s.data(), s.size(), "<ark.stageGetZone>");
    });
}

JSValue ScriptApi::StageGetZonesAt(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        ScopedJsValue arr(ctx, JS_NewArray(ctx));
        if (argc < 2) return arr.Release();
        const std::int32_t row = JsToInt32(ctx, argv[0], -1);
        const std::int32_t col = JsToInt32(ctx, argv[1], -1);
        const bool active_only = (argc < 3 || JS_IsUndefined(argv[2])) ? true : (JS_ToBool(ctx, argv[2]) > 0);
        const auto ids = CustomStageSystem::Instance().GetZonesAt(row, col, active_only);
        for (std::size_t i = 0; i < ids.size(); ++i) {
            JS_SetPropertyUint32(ctx, arr.val, static_cast<std::uint32_t>(i),
                                 JS_NewStringLen(ctx, ids[i].data(), ids[i].size()));
        }
        return arr.Release();
    });
}

JSValue ScriptApi::StageUnitsInZone(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        auto* impl = ImplOf(ctx);
        ScopedJsValue arr(ctx, JS_NewArray(ctx));
        if (!impl || !impl->runtime || argc < 1) return arr.Release();
        const std::string zid = JsToString(ctx, argv[0]);
        const std::int32_t side_mask = (argc >= 2 && JS_IsNumber(argv[1])) ? JsToInt32(ctx, argv[1], 7) : 7;
        const std::int32_t motion_mask = (argc >= 3 && JS_IsNumber(argv[2])) ? JsToInt32(ctx, argv[2], 3) : 3;
        const auto units = CustomStageSystem::Instance().CollectUnitsInZone(zid, side_mask, motion_mask);
        for (std::size_t i = 0; i < units.size(); ++i) {
            JS_SetPropertyUint32(ctx, arr.val, static_cast<std::uint32_t>(i),
                                 MakeEntitySnapshotJs(ctx, *impl, *impl->runtime, units[i]));
        }
        return arr.Release();
    });
}

JSValue ScriptApi::StageLinkZones(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        if (argc < 1 || !JS_IsObject(argv[0]) || JS_IsNull(argv[0])) return JS_FALSE;
        const Json spec = JsValueToJson(ctx, argv[0]);
        if (!spec.is_object() || !spec.contains("fromZone") || !spec.contains("toZone")) return JS_FALSE;
        StageLinkDef def{};
        def.id = json::StrField(spec, "id");
        def.from_zone = json::StrField(spec, "fromZone");
        def.to_zone = json::StrField(spec, "toZone");
        def.bidirectional = json::BoolField(spec, "bidirectional", def.bidirectional);
        def.kind = json::StrField(spec, "kind", def.kind);
        def.style = json::StrField(spec, "style", def.style);
        def.delay_frames = json::IntField(spec, "delayFrames", def.delay_frames);
        def.active = json::BoolField(spec, "active", def.active);
        def.tags = json::StrArrayField(spec, "tags");
        if (spec.contains("params") && spec["params"].is_object()) def.params = spec["params"];
        return JS_NewBool(ctx, CustomStageSystem::Instance().CreateOrUpdateLink(std::move(def)) ? 1 : 0);
    });
}

JSValue ScriptApi::StageUnlinkZones(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        if (argc < 1) return JS_FALSE;
        const std::string lid = JsToString(ctx, argv[0]);
        const std::string reason = (argc >= 2 && !JS_IsUndefined(argv[1]) && !JS_IsNull(argv[1]))
                                       ? JsToString(ctx, argv[1])
                                       : std::string("unlinked");
        return JS_NewBool(ctx, CustomStageSystem::Instance().RemoveLink(lid, reason) ? 1 : 0);
    });
}

JSValue ScriptApi::StageGetLinks(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        const std::string from_filter =
            (argc >= 1 && JS_IsString(argv[0])) ? JsToString(ctx, argv[0]) : std::string{};
        const bool active_only = (argc < 2 || JS_IsUndefined(argv[1])) ? true : (JS_ToBool(ctx, argv[1]) > 0);
        const std::string s = CustomStageSystem::Instance().BuildLinksJson(from_filter, active_only).dump();
        return JS_ParseJSON(ctx, s.data(), s.size(), "<ark.stageGetLinks>");
    });
}

JSValue ScriptApi::StageSchedule(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        if (argc < 2) return JS_NewInt32(ctx, 0);
        const std::int32_t delay = JsToInt32(ctx, argv[0], 1);
        const std::string tag = JsToString(ctx, argv[1]);
        Json payload = (argc >= 3 && !JS_IsUndefined(argv[2])) ? JsValueToJson(ctx, argv[2]) : Json::object();
        std::string group_key;
        CustomStageSystem::ScheduledVisualHint vis{};
        if (argc >= 4 && JS_IsObject(argv[3]) && !JS_IsNull(argv[3])) {
            const Json opts = JsValueToJson(ctx, argv[3]);
            group_key = json::StrField(opts, "groupKey");
            vis.from_zone = json::StrField(opts, "fromZone");
            vis.to_zone = json::StrField(opts, "toZone");
            vis.kind = json::StrField(opts, "kind");
            vis.side = json::StrField(opts, "side");
            if (opts.contains("meta") && opts["meta"].is_object()) {
                vis.meta = opts["meta"];
            }
        }
        const auto seq = CustomStageSystem::Instance().Schedule(
            delay, std::move(tag), std::move(payload), std::move(group_key), std::move(vis));
        return JS_NewFloat64(ctx, static_cast<double>(seq));
    });
}

JSValue ScriptApi::StageCancelScheduled(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        if (argc < 1) return JS_NewInt32(ctx, 0);
        if (JS_IsNumber(argv[0])) {
            const double d = JsToDouble(ctx, argv[0], 0.0);
            if (d <= 0.0) return JS_NewInt32(ctx, 0);
            return JS_NewInt32(
                ctx, CustomStageSystem::Instance().CancelScheduledBySeq(static_cast<std::uint64_t>(d)));
        }
        if (JS_IsString(argv[0])) {
            return JS_NewInt32(
                ctx, CustomStageSystem::Instance().CancelScheduledByGroup(JsToString(ctx, argv[0])));
        }
        return JS_NewInt32(ctx, 0);
    });
}

JSValue ScriptApi::StageCreateMeter(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        if (argc < 1 || !JS_IsObject(argv[0]) || JS_IsNull(argv[0])) return JS_FALSE;
        const Json spec = JsValueToJson(ctx, argv[0]);
        if (!spec.is_object() || !spec.contains("id") || !spec["id"].is_string()) return JS_FALSE;
        StageMeterDef def{};
        def.id = json::StrField(spec, "id");
        def.value = json::DoubleField(spec, "value", def.value);
        def.min_value = json::DoubleField(spec, "min", def.min_value);
        def.max_value = json::DoubleField(spec, "max", def.max_value);
        def.active_duration_sec = json::DoubleField(spec, "activeDurationSec", def.active_duration_sec);
        def.auto_reset_on_max = json::BoolField(spec, "autoResetOnMax", def.auto_reset_on_max);
        def.reset_on_active_end = json::BoolField(spec, "resetOnActiveEnd", def.reset_on_active_end);
        def.style = json::StrField(spec, "style", def.style);
        if (spec.contains("thresholds") && spec["thresholds"].is_array()) {
            for (const auto& v : spec["thresholds"]) {
                if (v.is_number()) def.thresholds.push_back(v.get<double>());
            }
        }
        return JS_NewBool(ctx, CustomStageSystem::Instance().CreateOrUpdateMeter(std::move(def)) ? 1 : 0);
    });
}

JSValue ScriptApi::StageSetMeter(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        if (argc < 2) return JS_NULL;
        const auto res = CustomStageSystem::Instance().SetMeterValue(
            JsToString(ctx, argv[0]), JsToDouble(ctx, argv[1], 0.0));
        return res.has_value() ? JS_NewFloat64(ctx, *res) : JS_NULL;
    });
}

JSValue ScriptApi::StageAddMeter(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        if (argc < 2) return JS_NULL;
        const auto res = CustomStageSystem::Instance().AddMeterValue(
            JsToString(ctx, argv[0]), JsToDouble(ctx, argv[1], 0.0));
        return res.has_value() ? JS_NewFloat64(ctx, *res) : JS_NULL;
    });
}

JSValue ScriptApi::StageGetMeter(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        if (argc < 1) return JS_NULL;
        const Json m = CustomStageSystem::Instance().BuildMeterJson(JsToString(ctx, argv[0]));
        if (m.is_null()) return JS_NULL;
        const std::string s = m.dump();
        return JS_ParseJSON(ctx, s.data(), s.size(), "<ark.stageGetMeter>");
    });
}

JSValue ScriptApi::StageRunTagged(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    if (argc < 2 || !JS_IsFunction(ctx, argv[1])) return JS_UNDEFINED;
    const std::string tag = JsToString(ctx, argv[0]);
    BattleHookBus::ScopedContextTag guard(BattleHookBus::Instance(), tag);
    return JS_Call(ctx, argv[1], JS_UNDEFINED, 0, nullptr);
}

JSValue ScriptApi::StageEmitEvent(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    return CatchToJsException(ctx, [&]() -> JSValue {
        if (argc < 1 || !JS_IsObject(argv[0]) || JS_IsNull(argv[0])) return JS_UNDEFINED;
        CustomStageSystem::Instance().EmitEvent(JsValueToJson(ctx, argv[0]));
        return JS_UNDEFINED;
    });
}

// ============================================================================
// Deterministic 2D Geometry Helpers
// ============================================================================

JSValue ScriptApi::Dist(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    if (argc < 4) return JS_NewFloat64(ctx, 0.0);
    const double dx = JsToDouble(ctx, argv[0]) - JsToDouble(ctx, argv[2]);
    const double dy = JsToDouble(ctx, argv[1]) - JsToDouble(ctx, argv[3]);
    return JS_NewFloat64(ctx, std::sqrt(dx * dx + dy * dy));
}

JSValue ScriptApi::PointToSegmentDist(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    if (argc < 6) return JS_NewFloat64(ctx, 1e9);
    const double px = JsToDouble(ctx, argv[0]);
    const double py = JsToDouble(ctx, argv[1]);
    const double ax = JsToDouble(ctx, argv[2]);
    const double ay = JsToDouble(ctx, argv[3]);
    const double bx = JsToDouble(ctx, argv[4]);
    const double by = JsToDouble(ctx, argv[5]);
    const double vx = bx - ax;
    const double vy = by - ay;
    const double len2 = vx * vx + vy * vy;
    double t = 0.0;
    if (len2 > 1e-9) {
        t = std::clamp(((px - ax) * vx + (py - ay) * vy) / len2, 0.0, 1.0);
    }
    const double cx = ax + t * vx;
    const double cy = ay + t * vy;
    const double dx = px - cx;
    const double dy = py - cy;
    return JS_NewFloat64(ctx, std::sqrt(dx * dx + dy * dy));
}

JSValue ScriptApi::PointInPolygon(JSContext* ctx, JSValueConst /*this_val*/, int argc, JSValueConst* argv) {
    if (argc < 3 || !JS_IsArray(argv[2])) return JS_FALSE;
    const double px = JsToDouble(ctx, argv[0]);
    const double py = JsToDouble(ctx, argv[1]);
    JSValue len_v = JS_GetPropertyStr(ctx, argv[2], "length");
    std::uint32_t n = 0;
    JS_ToUint32(ctx, &n, len_v);
    JS_FreeValue(ctx, len_v);
    if (n < 3) return JS_FALSE;

    std::vector<std::pair<double, double>> pts;
    pts.reserve(n);
    for (std::uint32_t i = 0; i < n; ++i) {
        ScopedJsValue pt(ctx, JS_GetPropertyUint32(ctx, argv[2], i));
        pts.emplace_back(JsReadNumProp(ctx, pt.val, "x", 0.0), JsReadNumProp(ctx, pt.val, "y", 0.0));
    }
    bool inside = false;
    for (std::size_t i = 0, j = pts.size() - 1; i < pts.size(); j = i++) {
        const auto [xi, yi] = pts[i];
        const auto [xj, yj] = pts[j];
        const bool intersect = ((yi > py) != (yj > py)) &&
                               (px < (xj - xi) * (py - yi) / ((yj - yi) + 1e-12) + xi);
        if (intersect) inside = !inside;
    }
    return JS_NewBool(ctx, inside ? 1 : 0);
}

}  // namespace ark::engine
