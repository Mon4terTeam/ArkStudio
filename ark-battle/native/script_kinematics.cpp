#include "script_engine_internal.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <limits>
#include <unordered_set>
#include <vector>

namespace ark::engine {

using il2cpp::Object;
using il2cpp::Runtime;
using namespace script_internal;

// ============================================================================
// Pure-C++ Deterministic Easing Curves & Graphic Height Offset Helpers
// ============================================================================

namespace script_internal {

bool ParseEasingType(std::string_view name, ScriptEasingType& out) noexcept {
    using E = ScriptEasingType;
    if (name.empty() || name == "linear") {
        out = E::Linear;
        return true;
    }
    if (name == "ease_in" || name == "ease_in_quad") {
        out = E::EaseInQuad;
        return true;
    }
    if (name == "ease_out" || name == "ease_out_quad") {
        out = E::EaseOutQuad;
        return true;
    }
    if (name == "ease_in_out" || name == "ease_in_out_quad") {
        out = E::EaseInOutQuad;
        return true;
    }
    if (name == "ease_in_cubic") {
        out = E::EaseInCubic;
        return true;
    }
    if (name == "ease_out_cubic") {
        out = E::EaseOutCubic;
        return true;
    }
    if (name == "ease_in_out_cubic") {
        out = E::EaseInOutCubic;
        return true;
    }
    if (name == "ease_in_quart") {
        out = E::EaseInQuart;
        return true;
    }
    if (name == "ease_out_quart") {
        out = E::EaseOutQuart;
        return true;
    }
    return false;
}

double EvalEasing(ScriptEasingType easing, double t_raw) noexcept {
    using E = ScriptEasingType;
    const double t = std::clamp(t_raw, 0.0, 1.0);
    const double inv = 1.0 - t;
    switch (easing) {
    case E::Linear:
        return t;
    case E::EaseInQuad:
        return t * t;
    case E::EaseOutQuad:
        return 1.0 - inv * inv;
    case E::EaseInOutQuad:
        return (t < 0.5) ? (2.0 * t * t) : (1.0 - 2.0 * inv * inv);
    case E::EaseInCubic:
        return t * t * t;
    case E::EaseOutCubic:
        return 1.0 - inv * inv * inv;
    case E::EaseInOutCubic:
        return (t < 0.5) ? (4.0 * t * t * t) : (1.0 - 4.0 * inv * inv * inv);
    case E::EaseInQuart:
        return t * t * t * t;
    case E::EaseOutQuart:
        return 1.0 - inv * inv * inv * inv;
    }
    return t;
}

double EvalSpeedCurve(ScriptEasingType easing, double u_raw) noexcept {
    using E = ScriptEasingType;
    const double u = std::clamp(u_raw, 0.0, 1.0);
    const double inv = 1.0 - u;
    switch (easing) {
    case E::Linear:
        return 1.0;
    case E::EaseInQuad:
        return u;
    case E::EaseOutQuad:
        return inv;
    case E::EaseInOutQuad:
    case E::EaseInOutCubic:
        return 4.0 * u * inv;
    case E::EaseInCubic:
        return u * u;
    case E::EaseOutCubic:
        return inv * inv;
    case E::EaseInQuart:
        return u * u * u;
    case E::EaseOutQuart:
        return inv * inv * inv;
    }
    return 1.0;
}

bool ApplyUnitGraphicHeightOffset(Runtime& rt, Object* unit, double height_offset,
                                  bool use_global_pos) {
    if (!unit) return false;
    FP h_fp = FP::FromDouble(height_offset);
    FP zero_fp = FP::Zero();
    bool use_global = use_global_pos;
    std::array<void*, 4> args{&h_fp, &zero_fp, nullptr, &use_global};
    rt.Call(unit, rt.FindBoundMethod(native::MethodId::UnitSetGraphicHolderHeightOffset), args);
    return true;
}

std::optional<double> ReadLiveUnitGraphicHeightOffset(Runtime& rt, Object* unit) {
    if (!unit) return std::nullopt;
    if (!rt.HasField(rt.GetObjectClass(unit), "m_originGraphicHolderPos")) return std::nullopt;
    Object* tf = rt.Call(unit, rt.FindBoundMethod(native::MethodId::UnitGetGraphicHolderTransform));
    if (!tf) return std::nullopt;
    const auto local_pos = UnboxOr<native::Vector3>(
        rt, rt.Call(tf, rt.FindBoundMethod(native::MethodId::TransformGetLocalPosition)), {});
    const auto origin_pos = rt.GetField<native::Vector3>(unit, "m_originGraphicHolderPos");
    return static_cast<double>(origin_pos.z - local_pos.z);
}

}  // namespace script_internal

// ============================================================================
// Pure-C++ 30Hz Eased Graphic Height Animation Controller
// ============================================================================

void ScriptEngine::Impl::StepHeightAnims() {
    if (!active || !runtime || height_anims.empty()) return;
    auto& rt = *runtime;
    std::vector<std::uint32_t> done_uids;
    done_uids.reserve(height_anims.size());
    // Ordered iteration over `std::map<std::uint32_t, HeightAnimSpec>` guarantees 30Hz determinism.
    for (auto& [uid, anim] : height_anims) {
        Object* ent = FindLiveEntityByUid(*this, rt, uid);
        if (!ent || !IsEntityAlive(rt, ent)) {
            done_uids.push_back(uid);
            continue;
        }
        ++anim.elapsed_ticks;
        const double t = std::clamp(
            static_cast<double>(anim.elapsed_ticks) / static_cast<double>(std::max<std::int32_t>(1, anim.total_ticks)),
            0.0, 1.0);
        const double h = anim.start_height + (anim.target_height - anim.start_height) * EvalEasing(anim.easing, t);
        ApplyUnitGraphicHeightOffset(rt, ent, h, anim.use_global_pos);
        current_height_offset[uid] = h;
        if (anim.elapsed_ticks >= anim.total_ticks) {
            done_uids.push_back(uid);
        }
    }
    for (std::uint32_t uid : done_uids) {
        height_anims.erase(uid);
    }
}

// ============================================================================
// Pure-C++ 30Hz Parametric Projectile Trajectory Controller
// (`orbit`, `rebound`, `boomerang` + proximity hit damage & discrete events)
// ============================================================================

bool ScriptEngine::OnProjectileTick(Object* projectile, FP delta_time) {
    if (!impl_->active || !impl_->runtime || !projectile || impl_->custom_trajectories.empty()) return false;
    auto& rt = *impl_->runtime;
    const std::uint32_t puid = ReadUid(rt, projectile);
    const auto it = impl_->custom_trajectories.find(puid);
    if (it == impl_->custom_trajectories.end()) return false;

    if (rt.GetField<bool>(projectile, "m_isStopped")) {
        impl_->custom_trajectories.erase(it);
        impl_->SyncHotHookFlags();
        return false;
    }

    // Advance deterministic FP lifetime cleanly without invoking vanilla BasicMovement.
    const FP cur_time = rt.GetField<FP>(projectile, "<currentTime>k__BackingField");
    FP next_time{cur_time.raw + delta_time.raw};
    rt.SetField(projectile, "<currentTime>k__BackingField", &next_time, sizeof(next_time));
    const FP life_time = rt.GetField<FP>(projectile, "m_lifeTime");
    if (life_time.raw > 0 && next_time.raw >= life_time.raw) {
        rt.Call(projectile, "StopMe");
        return true;
    }

    const double dt = delta_time.AsDouble();
    auto& traj = it->second;
    ++traj.tick_count;

    bool did_bounce = false;
    const char* bounce_reason = "bounds";
    std::uint32_t bounce_entity_uid = 0;
    bool should_stop = false;
    double bounce_vx = traj.vx;
    double bounce_vy = traj.vy;

    Object* bc = GetBattleController(rt);
    Object* map = bc ? rt.Call(bc, "get_map") : nullptr;
    std::int32_t map_w = 0;
    std::int32_t map_h = 0;
    const bool has_map = ReadMapSize(rt, map, map_w, map_h);

    double vel_x = 0.0;
    double vel_y = 0.0;

    const auto is_rebound_wall = [&](std::int32_t r, std::int32_t c, const char*& reason_out) -> bool {
        if (!has_map) return false;
        if (r < 0 || r >= map_h || c < 0 || c >= map_w) {
            if (traj.bounce_on_bounds) {
                reason_out = "bounds";
                return true;
            }
            return false;
        }
        if (!traj.left_start_tile && r == traj.start_row && c == traj.start_col) {
            return false;
        }
        if (traj.bounce_on_highland && IsHighlandTile(rt, map, map_w, map_h, r, c)) {
            reason_out = "highland";
            return true;
        }
        if (traj.bounce_on_unpassable && IsUnpassableTile(rt, map, map_w, map_h, r, c)) {
            reason_out = "unpassable";
            return true;
        }
        return false;
    };

    if (traj.kind == CustomTrajectory::Kind::Orbit) {
        if (traj.center_proj_uid != 0) {
            bool parent_alive = false;
            if (const auto cpit = impl_->live_projectiles.find(traj.center_proj_uid);
                cpit != impl_->live_projectiles.end() && cpit->second &&
                !rt.GetField<bool>(cpit->second, "m_isStopped")) {
                parent_alive = true;
                if (const auto ctit = impl_->custom_trajectories.find(traj.center_proj_uid);
                    ctit != impl_->custom_trajectories.end()) {
                    traj.center_x = ctit->second.x;
                    traj.center_y = ctit->second.y;
                } else {
                    const auto cpos = UnboxOr<native::Vector2>(rt, rt.Call(cpit->second, "get_mapPosition"), {});
                    traj.center_x = static_cast<double>(cpos.x);
                    traj.center_y = static_cast<double>(cpos.y);
                }
            }
            if (!parent_alive && traj.stop_with_center) {
                should_stop = true;
            }
        } else if (traj.center_uid != 0) {
            bool center_alive = false;
            if (Object* c_ent = FindLiveEntityByUid(*impl_, rt, traj.center_uid)) {
                if (IsEntityAlive(rt, c_ent)) {
                    center_alive = true;
                    const auto cpos = UnboxOr<native::Vector2>(rt, rt.Call(c_ent, "get_mapPosition"), {});
                    traj.center_x = static_cast<double>(cpos.x);
                    traj.center_y = static_cast<double>(cpos.y);
                }
            }
            if (!center_alive && traj.stop_with_center) {
                should_stop = true;
            }
        }
        traj.angle += traj.angular_speed * dt;
        traj.radius = std::max(0.0, traj.radius + traj.radial_speed * dt);
        traj.x = traj.center_x + std::cos(traj.angle) * traj.radius;
        traj.y = traj.center_y + std::sin(traj.angle) * traj.radius;
        const double eff_r = (traj.radius > 1e-4) ? traj.radius : 1.0;
        vel_x = -std::sin(traj.angle) * traj.angular_speed * eff_r + std::cos(traj.angle) * traj.radial_speed;
        vel_y =  std::cos(traj.angle) * traj.angular_speed * eff_r + std::sin(traj.angle) * traj.radial_speed;
    } else if (traj.kind == CustomTrajectory::Kind::Rebound) {
        const double prev_x = traj.x;
        const double prev_y = traj.y;
        double nx = prev_x + traj.vx * dt;
        double ny = prev_y + traj.vy * dt;

        if (has_map) {
            const double pad = traj.wall_radius;
            const double perp = pad * 0.7;

            // Mark left_start_tile once the orb's entire footprint has cleanly exited its spawn tile
            // onto a non-obstacle tile (so returning orbs also bounce off the spawn pedestal!).
            if (!traj.left_start_tile) {
                const std::int32_t cur_r = TileCoordFromPos(prev_y);
                const std::int32_t cur_c = TileCoordFromPos(prev_x);
                if (cur_r != traj.start_row || cur_c != traj.start_col) {
                    const double dx_st = std::abs(prev_x - static_cast<double>(traj.start_col));
                    const double dy_st = std::abs(prev_y - static_cast<double>(traj.start_row));
                    if (dx_st >= 0.5 + pad || dy_st >= 0.5 + pad) {
                        traj.left_start_tile = true;
                    }
                }
            }

            if (traj.bounce_on_bounds) {
                const double min_x = -0.5 + std::max(0.05, pad);
                const double max_x = static_cast<double>(map_w) - 0.5 - std::max(0.05, pad);
                const double min_y = -0.5 + std::max(0.05, pad);
                const double max_y = static_cast<double>(map_h) - 0.5 - std::max(0.05, pad);
                if (nx < min_x) {
                    nx = min_x;
                    traj.vx = std::abs(traj.vx);
                    did_bounce = true;
                    bounce_reason = "bounds";
                } else if (nx > max_x) {
                    nx = max_x;
                    traj.vx = -std::abs(traj.vx);
                    did_bounce = true;
                    bounce_reason = "bounds";
                }
                if (ny < min_y) {
                    ny = min_y;
                    traj.vy = std::abs(traj.vy);
                    did_bounce = true;
                    bounce_reason = "bounds";
                } else if (ny > max_y) {
                    ny = max_y;
                    traj.vy = -std::abs(traj.vy);
                    did_bounce = true;
                    bounce_reason = "bounds";
                }
            }

            if (traj.bounce_on_highland || traj.bounce_on_unpassable) {
                // Swept axis-separated collision against wall tile faces (zero wall tunneling / zero visual clip).
                if (std::abs(nx - prev_x) > 1e-9) {
                    const bool going_pos = (nx > prev_x);
                    const double edge_x = going_pos ? (nx + pad) : (nx - pad);
                    const std::int32_t c_edge = TileCoordFromPos(edge_x);
                    const std::int32_t r_lo = TileCoordFromPos(prev_y - perp);
                    const std::int32_t r_hi = TileCoordFromPos(prev_y + perp);
                    const char* hit_reason = "highland";
                    bool blocked_x = false;
                    for (std::int32_t tr = r_lo; tr <= r_hi; ++tr) {
                        if (is_rebound_wall(tr, c_edge, hit_reason)) {
                            blocked_x = true;
                            break;
                        }
                    }
                    if (blocked_x) {
                        const double face = going_pos ? (static_cast<double>(c_edge) - 0.5 - pad)
                                                      : (static_cast<double>(c_edge) + 0.5 + pad);
                        nx = going_pos ? std::min(prev_x, face) : std::max(prev_x, face);
                        traj.vx = -traj.vx;
                        did_bounce = true;
                        bounce_reason = hit_reason;
                    }
                }

                if (std::abs(ny - prev_y) > 1e-9) {
                    const bool going_pos = (ny > prev_y);
                    const double edge_y = going_pos ? (ny + pad) : (ny - pad);
                    const std::int32_t r_edge = TileCoordFromPos(edge_y);
                    const std::int32_t c_lo = TileCoordFromPos(nx - perp);
                    const std::int32_t c_hi = TileCoordFromPos(nx + perp);
                    const char* hit_reason = "highland";
                    bool blocked_y = false;
                    for (std::int32_t tc = c_lo; tc <= c_hi; ++tc) {
                        if (is_rebound_wall(r_edge, tc, hit_reason)) {
                            blocked_y = true;
                            break;
                        }
                    }
                    if (blocked_y) {
                        const double face = going_pos ? (static_cast<double>(r_edge) - 0.5 - pad)
                                                      : (static_cast<double>(r_edge) + 0.5 + pad);
                        ny = going_pos ? std::min(prev_y, face) : std::max(prev_y, face);
                        traj.vy = -traj.vy;
                        did_bounce = true;
                        bounce_reason = hit_reason;
                    }
                }
            }
        }

        if (did_bounce) {
            ++traj.bounce_count;
            traj.vx *= traj.speed_scale_per_bounce;
            traj.vy *= traj.speed_scale_per_bounce;
            bounce_vx = traj.vx;
            bounce_vy = traj.vy;
            if (traj.max_bounces >= 0 && traj.bounce_count >= traj.max_bounces && traj.stop_on_max_bounces) {
                should_stop = true;
            }
        }
        traj.x = nx;
        traj.y = ny;
        vel_x = traj.vx;
        vel_y = traj.vy;
    } else {
        // Boomerang
        const double step = traj.speed * dt;
        if (!traj.returning) {
            traj.x += traj.dir_x * step;
            traj.y += traj.dir_y * step;
            vel_x = traj.dir_x;
            vel_y = traj.dir_y;
            traj.traveled += step;
            if (traj.traveled >= traj.max_dist) {
                traj.returning = true;
                ++traj.bounce_count;
                did_bounce = true;
                bounce_reason = "turnaround";
                bounce_vx = -traj.dir_x * traj.speed;
                bounce_vy = -traj.dir_y * traj.speed;
                vel_x = -traj.dir_x;
                vel_y = -traj.dir_y;
            }
        } else {
            double rx = traj.origin_x;
            double ry = traj.origin_y;
            if (traj.return_to_source && traj.source_uid != 0) {
                if (Object* src_ent = FindLiveEntityByUid(*impl_, rt, traj.source_uid)) {
                    if (IsEntityAlive(rt, src_ent)) {
                        const auto spos = UnboxOr<native::Vector2>(rt, rt.Call(src_ent, "get_mapPosition"), {});
                        rx = static_cast<double>(spos.x);
                        ry = static_cast<double>(spos.y);
                    }
                }
            }
            const double dx = rx - traj.x;
            const double dy = ry - traj.y;
            const double dist = std::sqrt(dx * dx + dy * dy);
            if (dist <= std::max(0.15, step)) {
                traj.x = rx;
                traj.y = ry;
                should_stop = true;
            } else {
                traj.x += (dx / dist) * step;
                traj.y += (dy / dist) * step;
                vel_x = dx / dist;
                vel_y = dy / dist;
            }
        }
    }

    // Generic Rebound elastic bounce off `sourceUid`, live `OBSTACLE`/`TRAP_OR_ITEM`/`Trap` entities,
    // or explicit `bounceOnUids` — completely independent of `targetSide`, `motionMask`, and `isTargetFree`!
    if (traj.kind == CustomTrajectory::Kind::Rebound && !should_stop && bc &&
        (traj.bounce_on_source || traj.bounce_on_obstacle || !traj.bounce_on_uids.empty())) {
        if (Object* um = rt.Call(bc, "get_unitManager")) {
            const double br = traj.bounce_entity_radius;
            const double br2 = br * br;
            const double clr = br + 0.12;
            const double clr2 = clr * clr;
            struct EntityBounceCand {
                std::uint32_t uid = 0;
                double cx = 0.0;
                double cy = 0.0;
                double dist2 = 0.0;
                const char* reason = "obstacle";
            };
            bool has_best = false;
            EntityBounceCand best{};
            std::unordered_set<std::uint32_t> seen_bounce_uids;

            const auto consider_bounce_cand = [&](Object* cand, std::uint32_t cuid) {
                if (!cand || cuid == 0 || !IsEntityAlive(rt, cand)) return;
                if (!seen_bounce_uids.insert(cuid).second) return;

                const bool is_source = (traj.bounce_on_source && traj.source_uid != 0 && cuid == traj.source_uid);
                const bool is_explicit =
                    (!traj.bounce_on_uids.empty() &&
                     std::binary_search(traj.bounce_on_uids.begin(), traj.bounce_on_uids.end(), cuid));
                bool is_obstacle = false;
                if (traj.bounce_on_obstacle && !is_source && !is_explicit) {
                    const auto& cmeta = impl_->GetOrCacheEntityMeta(rt, cand, cuid);
                    if ((cmeta.category & (2 | 4)) != 0 || cmeta.is_trap_class) {
                        is_obstacle = true;
                    }
                }
                if (!is_source && !is_explicit && !is_obstacle) return;

                const auto cpos = UnboxOr<native::Vector2>(rt, rt.Call(cand, "get_mapPosition"), {});
                const double cx = static_cast<double>(cpos.x);
                const double cy = static_cast<double>(cpos.y);
                const double dx = traj.x - cx;
                const double dy = traj.y - cy;
                const double d2 = dx * dx + dy * dy;

                if (is_source && !traj.left_source_clearance) {
                    if (d2 >= clr2) {
                        traj.left_source_clearance = true;
                    }
                    return;
                }
                if (did_bounce || d2 > br2) return;

                const auto cd_it = traj.last_bounce_tick.find(cuid);
                if (cd_it != traj.last_bounce_tick.end() && (traj.tick_count - cd_it->second) < 3) {
                    return;
                }

                const double dist = std::sqrt(d2);
                const double spd = std::sqrt(traj.vx * traj.vx + traj.vy * traj.vy);
                double nx = 1.0;
                double ny = 0.0;
                if (dist > 1e-5) {
                    nx = dx / dist;
                    ny = dy / dist;
                } else if (spd > 1e-5) {
                    nx = -traj.vx / spd;
                    ny = -traj.vy / spd;
                }
                if ((traj.vx * nx + traj.vy * ny) >= 0.0) return;

                const char* rsn = is_source ? "source" : "obstacle";
                if (!has_best || d2 < best.dist2 - 1e-9 ||
                    (std::abs(d2 - best.dist2) <= 1e-9 && cuid < best.uid)) {
                    has_best = true;
                    best = EntityBounceCand{cuid, cx, cy, d2, rsn};
                }
            };

            if (!traj.bounce_on_obstacle) {
                // O(1) direct lookup via live_entity_roots when only bouncing off sourceUid / explicit UIDs.
                if (traj.bounce_on_source && traj.source_uid != 0) {
                    if (Object* src_ent = FindLiveEntityByUid(*impl_, rt, traj.source_uid)) {
                        consider_bounce_cand(src_ent, traj.source_uid);
                    }
                }
                for (const std::uint32_t buid : traj.bounce_on_uids) {
                    if (Object* bent = FindLiveEntityByUid(*impl_, rt, buid)) {
                        consider_bounce_cand(bent, buid);
                    }
                }
            } else {
                const auto scan_bounce_bucket = [&](std::string_view getter) {
                    const auto* gm = rt.TryFindMethod(um, getter, 0);
                    Object* list = gm ? rt.Call(um, gm) : nullptr;
                    if (!list) return;
                    const auto cnt = UnboxOr<std::int32_t>(rt, rt.Call(list, "get_count"), 0);
                    for (std::int32_t i = 0; i < cnt; ++i) {
                        std::int32_t idx = i;
                        std::array<void*, 1> ia{&idx};
                        Object* cand = rt.Call(list, "get_Item", ia);
                        if (!cand) continue;
                        consider_bounce_cand(cand, ReadUid(rt, cand));
                    }
                };
                scan_bounce_bucket("get_characters");
                scan_bounce_bucket("get_enemies");
                scan_bounce_bucket("get_neutralUnits");
            }

            if (has_best && !did_bounce) {
                const double dx = traj.x - best.cx;
                const double dy = traj.y - best.cy;
                const double dist = std::sqrt(dx * dx + dy * dy);
                const double spd = std::sqrt(traj.vx * traj.vx + traj.vy * traj.vy);
                double nx = 1.0;
                double ny = 0.0;
                if (dist > 1e-5) {
                    nx = dx / dist;
                    ny = dy / dist;
                } else if (spd > 1e-5) {
                    nx = -traj.vx / spd;
                    ny = -traj.vy / spd;
                }
                const double vn = traj.vx * nx + traj.vy * ny;
                if (vn < 0.0) {
                    traj.vx -= 2.0 * vn * nx;
                    traj.vy -= 2.0 * vn * ny;
                }
                ++traj.bounce_count;
                traj.last_bounce_tick[best.uid] = traj.tick_count;
                traj.vx *= traj.speed_scale_per_bounce;
                traj.vy *= traj.speed_scale_per_bounce;

                const double sep = std::max(0.0, br - dist + 0.02);
                if (sep > 0.0) {
                    double cand_x = traj.x + nx * sep;
                    double cand_y = traj.y + ny * sep;
                    const double pad = traj.wall_radius;
                    if (has_map && traj.bounce_on_bounds) {
                        const double bpad = std::max(0.05, pad);
                        cand_x = std::clamp(cand_x, -0.5 + bpad, static_cast<double>(map_w) - 0.5 - bpad);
                        cand_y = std::clamp(cand_y, -0.5 + bpad, static_cast<double>(map_h) - 0.5 - bpad);
                    }
                    bool cand_blocked = false;
                    if (has_map && (traj.bounce_on_highland || traj.bounce_on_unpassable)) {
                        const char* dummy_r = "";
                        const double fp = pad * 0.85;
                        const std::int32_t r0 = TileCoordFromPos(cand_y - fp);
                        const std::int32_t r1 = TileCoordFromPos(cand_y + fp);
                        const std::int32_t c0 = TileCoordFromPos(cand_x - fp);
                        const std::int32_t c1 = TileCoordFromPos(cand_x + fp);
                        for (std::int32_t tr = r0; tr <= r1 && !cand_blocked; ++tr) {
                            for (std::int32_t tc = c0; tc <= c1; ++tc) {
                                if (is_rebound_wall(tr, tc, dummy_r)) {
                                    cand_blocked = true;
                                    break;
                                }
                            }
                        }
                    }
                    if (!cand_blocked) {
                        traj.x = cand_x;
                        traj.y = cand_y;
                    }
                }
                vel_x = traj.vx;
                vel_y = traj.vy;
                did_bounce = true;
                bounce_reason = best.reason;
                bounce_entity_uid = best.uid;
                bounce_vx = traj.vx;
                bounce_vy = traj.vy;
                if (traj.max_bounces >= 0 && traj.bounce_count >= traj.max_bounces && traj.stop_on_max_bounces) {
                    should_stop = true;
                }
            }
        }
    }

    const double pre_hit_vx = vel_x;
    const double pre_hit_vy = vel_y;
    const double scan_x = traj.x;
    const double scan_y = traj.y;
    const double hit_radius = traj.hit_radius;
    const bool deal_damage = traj.deal_damage;
    const std::int32_t dmg_type = traj.damage_type;
    const double atk_scale = traj.atk_scale;
    const double raw_damage = traj.raw_damage;
    const std::int32_t apply_way = traj.apply_way;
    const std::int32_t attack_type = traj.attack_type;
    const std::uint32_t source_uid = traj.source_uid;
    const std::int32_t target_side = traj.target_side;
    const std::int32_t motion_mask = traj.motion_mask;
    const bool respect_target_free = traj.respect_target_free;
    const bool respect_invincible = traj.respect_invincible;

    // Pure-C++ proximity hit scan (deterministic UID-sorted, zero JS crossings unless listeners exist!).
    struct ProximityHit {
        std::uint32_t uid = 0;
        Object* obj = nullptr;
        double tx = 0.0;
        double ty = 0.0;
        double dist2 = 0.0;
    };
    std::vector<ProximityHit> hits;
    if (hit_radius > 0.0 && target_side != 0 && motion_mask != 0 && bc) {
        if (Object* um = rt.Call(bc, "get_unitManager")) {
            const double r2 = hit_radius * hit_radius;
            std::unordered_set<std::uint32_t> seen_uids;
            const auto scan_targets = [&](std::string_view getter, std::int32_t default_side) {
                const auto* gm = rt.TryFindMethod(um, getter, 0);
                Object* list = gm ? rt.Call(um, gm) : nullptr;
                if (!list) return;
                const auto cnt = UnboxOr<std::int32_t>(rt, rt.Call(list, "get_count"), 0);
                for (std::int32_t i = 0; i < cnt; ++i) {
                    std::int32_t idx = i;
                    std::array<void*, 1> ia{&idx};
                    Object* cand = rt.Call(list, "get_Item", ia);
                    if (!cand || !IsEntityAlive(rt, cand)) continue;

                    const std::int32_t cside = TryReadSide(rt, cand, default_side);
                    if ((cside & target_side) == 0) continue;

                    const std::int32_t mm = TryReadMotionMode(rt, cand, 0);
                    const std::int32_t mbit = (mm == 1) ? 2 : 1;
                    if ((motion_mask & mbit) == 0) continue;

                    const auto tpos = UnboxOr<native::Vector2>(rt, rt.Call(cand, "get_mapPosition"), {});
                    const double dx = static_cast<double>(tpos.x) - scan_x;
                    const double dy = static_cast<double>(tpos.y) - scan_y;
                    const double d2 = dx * dx + dy * dy;
                    if (d2 > r2) continue;

                    const std::uint32_t tuid = ReadUid(rt, cand);
                    if (tuid == 0) continue;
                    const auto hit_it = traj.last_hit_tick.find(tuid);
                    if (hit_it != traj.last_hit_tick.end() &&
                        (traj.tick_count - hit_it->second) < traj.hit_cooldown_ticks) {
                        continue;
                    }

                    if (respect_target_free &&
                        UnboxOr<bool>(rt, rt.Call(cand, "get_isTargetFree"), false)) {
                        continue;
                    }
                    if (respect_invincible &&
                        UnboxOr<bool>(rt, rt.Call(cand, "get_isInvincible"), false)) {
                        continue;
                    }
                    if (!seen_uids.insert(tuid).second) continue;
                    hits.push_back(ProximityHit{
                        tuid,
                        cand,
                        static_cast<double>(tpos.x),
                        static_cast<double>(tpos.y),
                        d2,
                    });
                }
            };
            if ((target_side & 1) != 0) scan_targets("get_characters", 1);
            if ((target_side & (2 | 4)) != 0) scan_targets("get_enemies", 2);
            if ((target_side & 4) != 0) scan_targets("get_neutralUnits", 4);

            std::sort(hits.begin(), hits.end(),
                      [](const ProximityHit& a, const ProximityHit& b) { return a.uid < b.uid; });
            for (const auto& h : hits) {
                traj.last_hit_tick[h.uid] = traj.tick_count;
            }
        }
    }

    // Elastic 2D circle reflection on target impact for Rebound trajectories with `bounceOnEnemy`.
    bool enemy_bounced = false;
    if (traj.kind == CustomTrajectory::Kind::Rebound && traj.bounce_on_enemy && !hits.empty() && !did_bounce &&
        !should_stop) {
        const ProximityHit* closest = &hits[0];
        for (std::size_t i = 1; i < hits.size(); ++i) {
            if (hits[i].dist2 < closest->dist2 - 1e-9) {
                closest = &hits[i];
            }
        }
        const double dx = traj.x - closest->tx;
        const double dy = traj.y - closest->ty;
        const double dist = std::sqrt(dx * dx + dy * dy);
        const double speed = std::sqrt(traj.vx * traj.vx + traj.vy * traj.vy);
        double nx = 1.0;
        double ny = 0.0;
        if (dist > 1e-5) {
            nx = dx / dist;
            ny = dy / dist;
        } else if (speed > 1e-5) {
            nx = -traj.vx / speed;
            ny = -traj.vy / speed;
        }
        const double vn = traj.vx * nx + traj.vy * ny;
        if (vn < 0.0) {
            traj.vx -= 2.0 * vn * nx;
            traj.vy -= 2.0 * vn * ny;
        } else if (speed > 1e-5) {
            traj.vx = nx * speed;
            traj.vy = ny * speed;
        }
        ++traj.bounce_count;
        traj.vx *= traj.speed_scale_per_bounce;
        traj.vy *= traj.speed_scale_per_bounce;
        const double sep = std::max(0.0, hit_radius * 0.65 - dist);
        if (sep > 0.0) {
            double cand_x = traj.x + nx * sep;
            double cand_y = traj.y + ny * sep;
            const double pad = traj.wall_radius;
            if (has_map && traj.bounce_on_bounds) {
                const double bpad = std::max(0.05, pad);
                cand_x = std::clamp(cand_x, -0.5 + bpad, static_cast<double>(map_w) - 0.5 - bpad);
                cand_y = std::clamp(cand_y, -0.5 + bpad, static_cast<double>(map_h) - 0.5 - bpad);
            }
            bool cand_blocked = false;
            if (has_map && (traj.bounce_on_highland || traj.bounce_on_unpassable)) {
                const char* dummy_r = "";
                const double fp = pad * 0.85;
                const std::int32_t r0 = TileCoordFromPos(cand_y - fp);
                const std::int32_t r1 = TileCoordFromPos(cand_y + fp);
                const std::int32_t c0 = TileCoordFromPos(cand_x - fp);
                const std::int32_t c1 = TileCoordFromPos(cand_x + fp);
                for (std::int32_t tr = r0; tr <= r1 && !cand_blocked; ++tr) {
                    for (std::int32_t tc = c0; tc <= c1; ++tc) {
                        if (is_rebound_wall(tr, tc, dummy_r)) {
                            cand_blocked = true;
                            break;
                        }
                    }
                }
            }
            if (!cand_blocked) {
                traj.x = cand_x;
                traj.y = cand_y;
            }
        }
        vel_x = traj.vx;
        vel_y = traj.vy;
        did_bounce = true;
        enemy_bounced = true;
        bounce_reason = "enemy";
        bounce_entity_uid = closest->uid;
        bounce_vx = traj.vx;
        bounce_vy = traj.vy;
        if (traj.max_bounces >= 0 && traj.bounce_count >= traj.max_bounces && traj.stop_on_max_bounces) {
            should_stop = true;
        }
    }

    const double cur_x = traj.x;
    const double cur_y = traj.y;
    const double cur_vx = vel_x;
    const double cur_vy = vel_y;
    const std::int32_t cur_bounces = traj.bounce_count;

    // Commit real position & tangent facing direction via vanilla VisualObject + BasicMovement.
    native::Vector2 pos_v{static_cast<float>(cur_x), static_cast<float>(cur_y)};
    std::array<void*, 1> pargs{&pos_v};
    rt.Call(projectile, rt.FindBoundMethod(native::MethodId::VisualObjectSetPositionVec2), pargs);
    Object* gproj = rt.HasField(rt.GetObjectClass(projectile), "m_graphicProjectile")
                        ? rt.GetField<Object*>(projectile, "m_graphicProjectile")
                        : nullptr;
    bool gproj_active = false;
    if (gproj && rt.HasField(rt.GetObjectClass(gproj), "m_isStopped") &&
        !rt.GetField<bool>(gproj, "m_isStopped")) {
        rt.Call(gproj, rt.FindBoundMethod(native::MethodId::VisualObjectSetPositionVec2), pargs);
        gproj_active = true;
    }
    const double vel_len = std::sqrt(vel_x * vel_x + vel_y * vel_y);
    if (vel_len > 1e-6) {
        native::Vector3 dir_v{static_cast<float>(vel_x / vel_len), static_cast<float>(vel_y / vel_len), 0.0f};
        const auto rotate_proj = [&](Object* p) {
            if (!p || !rt.HasField(rt.GetObjectClass(p), "m_movement")) return;
            if (Object* mov = rt.GetField<Object*>(p, "m_movement")) {
                std::array<void*, 1> dargs{&dir_v};
                rt.Call(mov, rt.FindBoundMethod(native::MethodId::BasicMovementSetMoveDirection), dargs);
                rt.Call(mov, rt.FindBoundMethod(native::MethodId::BasicMovementRotateToCertainDirection), dargs);
            }
        };
        rotate_proj(projectile);
        if (gproj_active) rotate_proj(gproj);
    }

    // NOTE: Do NOT touch `traj` reference below here — external calls may mutate `custom_trajectories`!
    if (did_bounce && impl_->HasListeners("projectileBounce")) {
        JSContext* jctx = impl_->ctx;
        ScopedJsValue info_o(jctx, JS_NewObject(jctx));
        JS_SetPropertyStr(jctx, info_o.val, "bounceCount", JS_NewInt32(jctx, cur_bounces));
        JS_SetPropertyStr(jctx, info_o.val, "reason", JS_NewString(jctx, bounce_reason));
        JS_SetPropertyStr(jctx, info_o.val, "x", JS_NewFloat64(jctx, cur_x));
        JS_SetPropertyStr(jctx, info_o.val, "y", JS_NewFloat64(jctx, cur_y));
        JS_SetPropertyStr(jctx, info_o.val, "vx", JS_NewFloat64(jctx, bounce_vx));
        JS_SetPropertyStr(jctx, info_o.val, "vy", JS_NewFloat64(jctx, bounce_vy));
        if (bounce_entity_uid != 0) {
            JS_SetPropertyStr(jctx, info_o.val, "entityUid", JS_NewUint32(jctx, bounce_entity_uid));
        }
        ScopedJsValue a0(jctx, MakeProjectileSnapshotJs(jctx, rt, projectile));
        JSValue args[2] = {a0.val, info_o.val};
        impl_->ForEachListener("projectileBounce", [&](JSValue fn) {
            JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 2, args);
            if (JS_IsException(ret)) impl_->CaptureJsException("projectileBounce");
            JS_FreeValue(jctx, ret);
            return true;
        });
    }

    if (!hits.empty()) {
        Object* src_ent = (deal_damage && source_uid != 0) ? FindLiveEntityByUid(*impl_, rt, source_uid) : nullptr;
        const bool has_hit_js = impl_->HasListeners("projectileCustomHit");
        for (const auto& h : hits) {
            Object* tgt = h.obj;
            if (!tgt || !IsEntityAlive(rt, tgt)) continue;
            const double dealt = (deal_damage && impl_->bus)
                                     ? DealDamageNative(rt, *impl_->bus, src_ent, tgt, dmg_type, atk_scale,
                                                        raw_damage, apply_way, attack_type)
                                     : 0.0;
            if (has_hit_js) {
                JSContext* jctx = impl_->ctx;
                const double hdx = scan_x - h.tx;
                const double hdy = scan_y - h.ty;
                const double hdist = std::sqrt(hdx * hdx + hdy * hdy);
                const double pvlen = std::sqrt(pre_hit_vx * pre_hit_vx + pre_hit_vy * pre_hit_vy);
                double hnx = 1.0;
                double hny = 0.0;
                if (hdist > 1e-5) {
                    hnx = hdx / hdist;
                    hny = hdy / hdist;
                } else if (pvlen > 1e-5) {
                    hnx = -pre_hit_vx / pvlen;
                    hny = -pre_hit_vy / pvlen;
                }
                ScopedJsValue hit_info(jctx, JS_NewObject(jctx));
                JS_SetPropertyStr(jctx, hit_info.val, "preVx", JS_NewFloat64(jctx, pre_hit_vx));
                JS_SetPropertyStr(jctx, hit_info.val, "preVy", JS_NewFloat64(jctx, pre_hit_vy));
                JS_SetPropertyStr(jctx, hit_info.val, "vx", JS_NewFloat64(jctx, cur_vx));
                JS_SetPropertyStr(jctx, hit_info.val, "vy", JS_NewFloat64(jctx, cur_vy));
                JS_SetPropertyStr(jctx, hit_info.val, "normalX", JS_NewFloat64(jctx, hnx));
                JS_SetPropertyStr(jctx, hit_info.val, "normalY", JS_NewFloat64(jctx, hny));
                JS_SetPropertyStr(jctx, hit_info.val, "bounced", JS_NewBool(jctx, enemy_bounced ? 1 : 0));
                ScopedJsValue a0(jctx, MakeProjectileSnapshotJs(jctx, rt, projectile));
                ScopedJsValue a1(jctx, MakeEntitySnapshotJs(jctx, *impl_, rt, tgt));
                ScopedJsValue a2(jctx, JS_NewFloat64(jctx, dealt));
                JSValue args[4] = {a0.val, a1.val, a2.val, hit_info.val};
                impl_->ForEachListener("projectileCustomHit", [&](JSValue fn) {
                    JSValue ret = JS_Call(jctx, fn, JS_UNDEFINED, 4, args);
                    if (JS_IsException(ret)) impl_->CaptureJsException("projectileCustomHit");
                    JS_FreeValue(jctx, ret);
                    return true;
                });
            }
        }
    }

    if (should_stop && !rt.GetField<bool>(projectile, "m_isStopped")) {
        rt.Call(projectile, "StopMe");
    }
    return true;
}

// ============================================================================
// Pure-C++ 30Hz Autonomous Pursuit / Steering Controller (`Enemy._MoveByRoute`)
// ============================================================================

bool ScriptEngine::OnEnemyMoveByRoute(Object* enemy, float delta_time,
                                      bool& out_hanging, native::Vector2& out_delta) {
    if (!impl_->active || !impl_->runtime || !enemy || impl_->pursuits.empty()) return false;
    auto& rt = *impl_->runtime;
    const std::uint32_t euid = ReadUid(rt, enemy);
    const auto it = impl_->pursuits.find(euid);
    if (it == impl_->pursuits.end()) return false;

    PursuitSpec& spec = it->second;
    if (!UnboxOr<bool>(rt, rt.Call(enemy, "get_canMove"), true)) {
        out_hanging = true;
        out_delta = native::Vector2{0.0f, 0.0f};
        return true;
    }
    const float base_speed = UnboxOr<float>(rt, rt.Call(enemy, "get_moveSpeed"), 0.0f);
    const bool is_duration_glide = (spec.duration_sec > 0.0);
    const double nominal_speed = static_cast<double>(base_speed) * spec.speed_scale;
    if ((!is_duration_glide && nominal_speed <= 0.0) || delta_time <= 0.0f) {
        out_hanging = true;
        out_delta = native::Vector2{0.0f, 0.0f};
        return true;
    }

    const auto cur_pos = UnboxOr<native::Vector2>(rt, rt.Call(enemy, "get_mapPosition"), {});
    double tx = 0.0;
    double ty = 0.0;
    bool has_target = false;

    Object* bc = GetBattleController(rt);
    Object* um = bc ? rt.Call(bc, "get_unitManager") : nullptr;

    if (spec.mode == PursuitSpec::Mode::Point) {
        tx = spec.target_x;
        ty = spec.target_y;
        has_target = true;
    } else if (spec.mode == PursuitSpec::Mode::TargetUid) {
        if (Object* tgt = FindLiveEntityByUid(*impl_, rt, spec.target_uid)) {
            if (IsEntityAlive(rt, tgt)) {
                const auto p = UnboxOr<native::Vector2>(rt, rt.Call(tgt, "get_mapPosition"), {});
                tx = static_cast<double>(p.x);
                ty = static_cast<double>(p.y);
                has_target = true;
            }
        }
    } else if (um) {
        const bool want_enemy_list = (spec.mode == PursuitSpec::Mode::NearestEnemy);
        Object* list = rt.Call(um, want_enemy_list ? "get_enemies" : "get_characters");
        if (list) {
            const auto cnt = UnboxOr<std::int32_t>(rt, rt.Call(list, "get_count"), 0);
            Object* best = nullptr;
            std::int32_t best_taunt = std::numeric_limits<std::int32_t>::min();
            double best_score = (spec.mode == PursuitSpec::Mode::HighestAtkAlly)
                                    ? -std::numeric_limits<double>::infinity()
                                    : std::numeric_limits<double>::infinity();
            std::uint32_t best_uid = std::numeric_limits<std::uint32_t>::max();

            for (std::int32_t i = 0; i < cnt; ++i) {
                std::int32_t idx = i;
                std::array<void*, 1> ia{&idx};
                Object* cand = rt.Call(list, "get_Item", ia);
                if (!cand || !IsEntityAlive(rt, cand)) continue;
                const std::uint32_t cuid = ReadUid(rt, cand);
                if (cuid == 0 || cuid == euid) continue;
                if (!want_enemy_list) {
                    if (TryReadSide(rt, cand, 1) != 1) continue;
                    const auto& cmeta = impl_->GetOrCacheEntityMeta(rt, cand, cuid);
                    if (cmeta.category == 2) continue;  // ignore untargetable traps
                } else {
                    if (TryReadSide(rt, cand, 2) != 2) continue;
                }

                if (spec.respect_target_free &&
                    UnboxOr<bool>(rt, rt.Call(cand, "get_isTargetFree"), false)) {
                    continue;
                }

                std::int32_t taunt = 0;
                if (spec.respect_taunt) {
                    taunt = UnboxOr<std::int32_t>(rt, rt.Call(cand, "get_tauntLevel"), 0);
                }

                double score = 0.0;
                bool score_better = false;
                if (spec.mode == PursuitSpec::Mode::LowestHpAlly) {
                    score = rt.GetField<FP>(cand, "m_hp").AsDouble();
                    score_better = (score < best_score - 1e-6) || (std::abs(score - best_score) <= 1e-6 && cuid < best_uid);
                } else if (spec.mode == PursuitSpec::Mode::LowestHpRatioAlly) {
                    const double hp = rt.GetField<FP>(cand, "m_hp").AsDouble();
                    const double max_hp = std::max(1.0, UnboxOr<FP>(rt, rt.Call(cand, "get_maxHp"), FP::One()).AsDouble());
                    score = hp / max_hp;
                    score_better = (score < best_score - 1e-6) || (std::abs(score - best_score) <= 1e-6 && cuid < best_uid);
                } else if (spec.mode == PursuitSpec::Mode::HighestAtkAlly) {
                    score = UnboxOr<FP>(rt, rt.Call(cand, "get_atk"), FP::Zero()).AsDouble();
                    score_better = (score > best_score + 1e-6) || (std::abs(score - best_score) <= 1e-6 && cuid < best_uid);
                } else {
                    const auto p = UnboxOr<native::Vector2>(rt, rt.Call(cand, "get_mapPosition"), {});
                    const double ddx = static_cast<double>(p.x) - static_cast<double>(cur_pos.x);
                    const double ddy = static_cast<double>(p.y) - static_cast<double>(cur_pos.y);
                    score = ddx * ddx + ddy * ddy;
                    score_better = (score < best_score - 1e-6) || (std::abs(score - best_score) <= 1e-6 && cuid < best_uid);
                }

                bool better = false;
                if (!best) {
                    better = true;
                } else if (spec.respect_taunt && taunt != best_taunt) {
                    better = (taunt > best_taunt);
                } else {
                    better = score_better;
                }
                if (better) {
                    best = cand;
                    best_taunt = taunt;
                    best_score = score;
                    best_uid = cuid;
                }
            }
            if (best) {
                const auto p = UnboxOr<native::Vector2>(rt, rt.Call(best, "get_mapPosition"), {});
                tx = static_cast<double>(p.x);
                ty = static_cast<double>(p.y);
                has_target = true;
            }
        }
    }

    if (!has_target) {
        if (spec.fallback_to_route_on_lost) return false;
        out_hanging = false;
        out_delta = native::Vector2{0.0f, 0.0f};
        return true;
    }

    const double dx = tx - static_cast<double>(cur_pos.x);
    const double dy = ty - static_cast<double>(cur_pos.y);
    const double dist = std::sqrt(dx * dx + dy * dy);
    if (dist <= spec.stop_dist) {
        if (is_duration_glide) {
            const std::int32_t total_ticks = std::max<std::int32_t>(
                1, static_cast<std::int32_t>(std::llround(spec.duration_sec * 30.0)));
            spec.started = true;
            spec.elapsed_ticks = total_ticks;
        }
        if (dist > 1e-4) {
            native::Vector2 face_v{static_cast<float>(dx / dist), static_cast<float>(dy / dist)};
            std::array<void*, 1> fa{&face_v};
            rt.Call(enemy, rt.FindBoundMethod(native::MethodId::EnemyFaceToCalculateDirection), fa);
        }
        out_hanging = true;
        out_delta = native::Vector2{0.0f, 0.0f};
        return true;
    }

    double vx = 0.0;
    double vy = 0.0;
    double nx = static_cast<double>(cur_pos.x);
    double ny = static_cast<double>(cur_pos.y);

    if (is_duration_glide) {
        const std::int32_t total_ticks = std::max<std::int32_t>(
            1, static_cast<std::int32_t>(std::llround(spec.duration_sec * 30.0)));
        if (!spec.started) {
            spec.start_x = static_cast<double>(cur_pos.x);
            spec.start_y = static_cast<double>(cur_pos.y);
            spec.elapsed_ticks = 0;
            spec.started = true;
        }
        if (spec.elapsed_ticks < total_ticks) {
            ++spec.elapsed_ticks;
            const double tot_dx = tx - spec.start_x;
            const double tot_dy = ty - spec.start_y;
            const double tot_dist = std::sqrt(tot_dx * tot_dx + tot_dy * tot_dy);
            double dest_x = tx;
            double dest_y = ty;
            if (tot_dist > spec.stop_dist && tot_dist > 1e-6) {
                const double frac = (tot_dist - spec.stop_dist) / tot_dist;
                dest_x = spec.start_x + tot_dx * frac;
                dest_y = spec.start_y + tot_dy * frac;
            }
            const double t = std::clamp(
                static_cast<double>(spec.elapsed_ticks) / static_cast<double>(total_ticks),
                0.0, 1.0);
            const double e = EvalEasing(spec.easing, t);
            nx = spec.start_x + (dest_x - spec.start_x) * e;
            ny = spec.start_y + (dest_y - spec.start_y) * e;
            vx = nx - static_cast<double>(cur_pos.x);
            vy = ny - static_cast<double>(cur_pos.y);
        } else {
            if (nominal_speed <= 0.0) {
                out_hanging = true;
                out_delta = native::Vector2{0.0f, 0.0f};
                return true;
            }
            const double max_step = nominal_speed * static_cast<double>(delta_time);
            const double step = std::min(max_step, dist - spec.stop_dist);
            vx = (dx / dist) * step;
            vy = (dy / dist) * step;
            nx = static_cast<double>(cur_pos.x) + vx;
            ny = static_cast<double>(cur_pos.y) + vy;
        }
    } else {
        double eff_speed = nominal_speed;
        if (spec.easing != ScriptEasingType::Linear) {
            if (!spec.started) {
                spec.start_x = static_cast<double>(cur_pos.x);
                spec.start_y = static_cast<double>(cur_pos.y);
                spec.initial_dist = std::max(dist - spec.stop_dist, 1e-4);
                spec.started = true;
            }
            const double rem = std::max(0.0, dist - spec.stop_dist);
            const double u = std::clamp(1.0 - rem / spec.initial_dist, 0.0, 1.0);
            const double s = EvalSpeedCurve(spec.easing, u);
            double min_sc = (spec.min_speed_scale > 0.0)
                                ? spec.min_speed_scale
                                : std::max(0.05, spec.speed_scale * 0.25);
            double max_sc = (spec.max_speed_scale > 0.0)
                                ? spec.max_speed_scale
                                : std::max(min_sc, spec.speed_scale * 1.75);
            if (min_sc > max_sc) std::swap(min_sc, max_sc);
            eff_speed = static_cast<double>(base_speed) * (min_sc + (max_sc - min_sc) * s);
        }
        const double max_step = eff_speed * static_cast<double>(delta_time);
        const double step = std::min(max_step, dist - spec.stop_dist);
        vx = (dx / dist) * step;
        vy = (dy / dist) * step;
        nx = static_cast<double>(cur_pos.x) + vx;
        ny = static_cast<double>(cur_pos.y) + vy;
    }

    Object* map = bc ? rt.Call(bc, "get_map") : nullptr;
    std::int32_t mw = 0;
    std::int32_t mh = 0;
    if (ReadMapSize(rt, map, mw, mh)) {
        nx = std::clamp(nx, -0.45, static_cast<double>(mw) - 0.55);
        ny = std::clamp(ny, -0.45, static_cast<double>(mh) - 0.55);

        if (spec.respect_passable) {
            std::int32_t motion_mode = 0;
            if (rt.HasField(rt.GetObjectClass(enemy), "<pathMotionMode>k__BackingField")) {
                motion_mode = rt.GetField<std::int32_t>(enemy, "<pathMotionMode>k__BackingField");
            }
            const auto* check_pass = rt.FindBoundMethod(native::MethodId::MapCheckPassable);
            const auto is_passable_pos = [&](double px, double py) -> bool {
                native::GridPosition gp{TileCoordFromPos(py), TileCoordFromPos(px)};
                std::array<void*, 2> pa{&motion_mode, &gp};
                return UnboxOr<bool>(rt, rt.Call(map, check_pass, pa), false);
            };
            if (!is_passable_pos(nx, ny)) {
                const double cur_d2 = dx * dx + dy * dy;
                bool found_slide = false;
                double best_x = static_cast<double>(cur_pos.x);
                double best_y = static_cast<double>(cur_pos.y);
                double best_d2 = cur_d2 - 1e-6;

                if (std::abs(vx) > 1e-5 && is_passable_pos(nx, static_cast<double>(cur_pos.y))) {
                    const double ddx = tx - nx;
                    const double ddy = ty - static_cast<double>(cur_pos.y);
                    const double d2 = ddx * ddx + ddy * ddy;
                    if (d2 < best_d2) {
                        best_d2 = d2;
                        best_x = nx;
                        best_y = static_cast<double>(cur_pos.y);
                        found_slide = true;
                    }
                }
                if (std::abs(vy) > 1e-5 && is_passable_pos(static_cast<double>(cur_pos.x), ny)) {
                    const double ddx = tx - static_cast<double>(cur_pos.x);
                    const double ddy = ty - ny;
                    const double d2 = ddx * ddx + ddy * ddy;
                    if (d2 < best_d2) {
                        best_d2 = d2;
                        best_x = static_cast<double>(cur_pos.x);
                        best_y = ny;
                        found_slide = true;
                    }
                }
                if (!found_slide) {
                    out_hanging = true;
                    out_delta = native::Vector2{0.0f, 0.0f};
                    return true;
                }
                nx = best_x;
                ny = best_y;
            }
        }
    }

    native::Vector2 next_v{static_cast<float>(nx), static_cast<float>(ny)};
    std::array<void*, 1> pa{&next_v};
    rt.Call(enemy, rt.FindBoundMethod(native::MethodId::VisualObjectSetPositionVec2), pa);

    bool force_tile = false;
    std::array<void*, 1> ua{&force_tile};
    rt.Call(enemy, rt.FindBoundMethod(native::MethodId::EnemyUpdateCurrentTile), ua);

    const native::Vector2 delta{next_v.x - cur_pos.x, next_v.y - cur_pos.y};
    if (delta.x * delta.x + delta.y * delta.y > 1e-8f) {
        native::Vector2 fdir = delta;
        std::array<void*, 1> fa{&fdir};
        rt.Call(enemy, rt.FindBoundMethod(native::MethodId::EnemyFaceToCalculateDirection), fa);
    }

    out_hanging = false;
    out_delta = delta;
    return true;
}

}  // namespace ark::engine
