#include "level_director.h"

#include "../battle_types.h"
#include "../il2cpp_helpers.h"
#include "../native_bindings.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <optional>
#include <set>

namespace ark::engine::custom_map {
namespace {

using il2cpp::Object;
using il2cpp::Runtime;
using native::GridPosition;
using native::MethodId;

constexpr double kEps = 1e-6;

std::string ReadEntityKey(Runtime& rt, Object* entity) {
    if (!entity) return {};
    if (const auto* get_id = rt.TryFindMethod(entity, "get_id", 0)) {
        const std::string id = ReadStrOr(rt, rt.Call(entity, get_id));
        if (!id.empty()) return id;
    }
    if (const auto* get_data = rt.TryFindMethod(entity, "get_data", 0)) {
        if (Object* d = rt.Call(entity, get_data)) {
            if (rt.HasField(rt.GetObjectClass(d), "key")) {
                const std::string k = ReadStrOr(rt, rt.GetFieldValue(d, "key"));
                if (!k.empty()) return k;
            }
        }
    }
    return {};
}

bool UnitMatchesSelector(Runtime& rt, Object* entity, const std::string& selector) {
    if (!entity) return false;
    if (selector.empty()) return true;
    const std::string id = ReadEntityKey(rt, entity);
    if (id == selector) return true;
    return !id.empty() && id.find(selector) != std::string::npos;
}

bool UnitMatchesExcludeList(Runtime& rt, Object* entity, const std::vector<std::string>& excludes) {
    if (excludes.empty()) return false;
    const std::string id = ReadEntityKey(rt, entity);
    for (const auto& ex : excludes) {
        if (!ex.empty() && (id == ex || id.find(ex) != std::string::npos)) {
            return true;
        }
    }
    return false;
}

bool ReadUnitGridPos(Runtime& rt, Object* unit, std::int32_t& out_r, std::int32_t& out_c) {
    if (!unit) return false;
    const auto* get_gp = rt.TryFindMethod(unit, "get_gridPosition", 0);
    if (!get_gp) return false;
    const GridPosition gp = UnboxOr<GridPosition>(rt, rt.Call(unit, get_gp), GridPosition{-1, -1});
    if (gp.row >= 0 && gp.col >= 0) {
        out_r = gp.row;
        out_c = gp.col;
        return true;
    }
    return false;
}

std::vector<Object*> SnapshotUnorderedUnits(Runtime& rt, Object* unordered_arr) {
    std::vector<Object*> out;
    if (!unordered_arr) return out;
    const auto* get_cnt = rt.TryFindMethod(unordered_arr, "get_count", 0);
    const auto* get_item = rt.TryFindMethod(unordered_arr, "get_Item", 1);
    if (!get_cnt || !get_item) return out;
    const auto cnt = UnboxOr<std::int32_t>(rt, rt.Call(unordered_arr, get_cnt), 0);
    if (cnt <= 0) return out;
    out.reserve(static_cast<std::size_t>(cnt));
    for (std::int32_t i = 0; i < cnt; ++i) {
        std::int32_t idx = i;
        std::array<void*, 1> ia{&idx};
        if (Object* u = rt.Call(unordered_arr, get_item, ia)) {
            out.push_back(u);
        }
    }
    return out;
}

std::optional<std::int32_t> ReadEnemyLevelType(Runtime& rt, Object* unit, il2cpp::Class* enemy_cls) {
    if (!unit) return std::nullopt;
    if (enemy_cls && !rt.IsInstance(unit, enemy_cls)) return std::nullopt;
    const auto* get_data = rt.TryFindMethod(unit, "get_data", 0);
    if (!get_data) return std::nullopt;
    Object* data = rt.Call(unit, get_data);
    if (!data || !rt.HasField(rt.GetObjectClass(data), "levelType")) return std::nullopt;
    return GetEnumField(rt, data, "levelType", -1);
}

Object* FindUnitInTypCharacters(Runtime& rt, Object* um, const std::string& alias, bool match_alias_field) {
    if (!um || alias.empty()) return nullptr;
    const auto* get_tc = rt.TryFindMethod(um, "get_typCharacters", 0);
    if (!get_tc) return nullptr;
    const auto units = SnapshotUnorderedUnits(rt, rt.Call(um, get_tc));
    for (Object* u : units) {
        if (!u || !IsEntityAlive(rt, u)) continue;
        if (match_alias_field) {
            if (const auto* get_data = rt.TryFindMethod(u, "get_data", 0)) {
                if (Object* d = rt.Call(u, get_data)) {
                    if (rt.HasField(rt.GetObjectClass(d), "alias")) {
                        if (ReadStrOr(rt, rt.GetFieldValue(d, "alias")) == alias) {
                            return u;
                        }
                    }
                }
            }
        } else {
            if (ReadEntityKey(rt, u) == alias) {
                return u;
            }
        }
    }
    return nullptr;
}

bool CheckConditionOp(double lhs, CondOp op, double rhs) noexcept {
    switch (op) {
        case CondOp::Eq:  return std::fabs(lhs - rhs) <= kEps;
        case CondOp::Ne:  return std::fabs(lhs - rhs) > kEps;
        case CondOp::Gt:  return lhs > rhs + kEps;
        case CondOp::Gte: return lhs >= rhs - kEps;
        case CondOp::Lt:  return lhs < rhs - kEps;
        case CondOp::Lte: return lhs <= rhs + kEps;
    }
    return false;
}

std::uint64_t ReadFixedFrame(Runtime& rt, std::uint64_t fallback) {
    if (auto* bc_cls = rt.TryFindClass("Torappu.Battle", "BattleController")) {
        if (const auto* getter = rt.TryFindMethod(bc_cls, "get_fixedFrameCnt", 0, true)) {
            return static_cast<std::uint64_t>(
                UnboxOr<std::uint32_t>(rt, rt.Call(nullptr, getter),
                                       static_cast<std::uint32_t>(fallback)));
        }
    }
    return fallback;
}

}  // namespace

void LevelDirector::Reset(Runtime* rt) noexcept {
    if (!watched_units_.empty()) {
        if (rt == nullptr) {
            for (auto& [_, wu] : watched_units_) {
                wu.root.Detach();
            }
        }
        watched_units_.clear();
    }
    active_ = false;
    battle_started_ = false;
    watched_units_seeded_ = false;
    tick_frame_ = 0;
    next_seq_ = 1;
    last_spawned_waves_ = 0;
    last_wave_enemy_count_ = 0;
    wave_had_enemies_ = false;
    cfg_ = nullptr;
    mutator_ = nullptr;
    root_go_ = nullptr;
    heightmap_ = nullptr;
    lighting_res_ = nullptr;
    camera_stats_ = nullptr;
    vars_.clear();
    rule_states_.clear();
    pending_actions_.clear();
    lighting_lerp_ = {};
    telemetry_ = {};
}

bool LevelDirector::MatchesAnyUnitWatchRule(std::string_view unit_id) const noexcept {
    if (!cfg_) return false;
    for (const auto& rule : cfg_->director) {
        if (rule.on.kind != TriggerKind::UnitHpBelow && rule.on.kind != TriggerKind::UnitPhaseChange) {
            continue;
        }
        if (rule.on.unit.empty()) return true;
        if (unit_id == rule.on.unit) return true;
        if (!unit_id.empty() && unit_id.find(rule.on.unit) != std::string_view::npos) return true;
    }
    return false;
}

void LevelDirector::TrackUnitIfWatched(Runtime& rt, Object* unit) {
    if (!active_ || !cfg_ || !unit) return;
    const std::uint32_t uid = ReadUid(rt, unit);
    if (uid == 0 || watched_units_.contains(uid)) return;
    const std::string id = ReadEntityKey(rt, unit);
    if (!MatchesAnyUnitWatchRule(id)) return;
    std::int32_t mode_idx = 0;
    if (const auto* get_mode = rt.TryFindMethod(unit, "get_currentModeIndex", 0)) {
        mode_idx = UnboxOr<std::int32_t>(rt, rt.Call(unit, get_mode), 0);
    }
    WatchedUnit wu;
    wu.root.Reset(rt, unit);
    wu.id = id;
    wu.last_mode = mode_idx;
    if (wu.root) {
        watched_units_.emplace(uid, std::move(wu));
    }
}

void LevelDirector::Initialize(const CustomMapConfig& cfg,
                               TileMutator* mutator,
                               il2cpp::ScopedUnityObject* root_go,
                               il2cpp::ScopedUnityObject* heightmap,
                               LightingApplyResult* lighting_res,
                               CameraComponentStats* camera_stats) {
    Reset();
    cfg_ = &cfg;
    mutator_ = mutator;
    root_go_ = root_go;
    heightmap_ = heightmap;
    lighting_res_ = lighting_res;
    camera_stats_ = camera_stats;

    vars_ = cfg.vars;
    cur_exposure_ = cfg.lighting.exposure;
    cur_dir_color_ = cfg.lighting.has_explicit_sun ? cfg.lighting.sun.color : std::array<float, 3>{1.0f, 1.0f, 1.0f};
    cur_dir_intensity_ = cfg.lighting.has_explicit_sun ? cfg.lighting.sun.intensity : 1.2f;
    cur_ambient_scale_ = 1.0f;

    rule_states_.resize(cfg.director.size());
    for (std::size_t i = 0; i < cfg.director.size(); ++i) {
        if (cfg.director[i].on.kind == TriggerKind::Periodic) {
            rule_states_[i].next_periodic_time =
                cfg.director[i].on.start_delay > 0.0 ? cfg.director[i].on.start_delay
                                                     : (std::max)(kFixedDt, cfg.director[i].on.interval);
        }
    }
    telemetry_.rules_total = static_cast<std::int32_t>(cfg.director.size());
    active_ = !cfg.director.empty();
}

bool LevelDirector::EvaluateConditions(const DirectorRuleSpec& rule) const noexcept {
    for (const auto& cond : rule.conditions) {
        double lhs = 0.0;
        if (const auto it = vars_.find(cond.var); it != vars_.end()) {
            lhs = it->second;
        }
        if (!CheckConditionOp(lhs, cond.op, cond.value)) {
            return false;
        }
    }
    return true;
}

void LevelDirector::TriggerRule(Runtime& rt, Object* bc, std::size_t rule_idx, int recursion_depth) {
    if (!cfg_ || rule_idx >= cfg_->director.size() || rule_idx >= rule_states_.size()) return;
    const auto& rule = cfg_->director[rule_idx];
    auto& st = rule_states_[rule_idx];
    if (rule.once && st.fired) return;
    if (!EvaluateConditions(rule)) return;

    st.fired = true;
    ++st.fire_count;
    ++telemetry_.rules_fired;
    if (!rule.id.empty() && telemetry_.fired_rule_ids.size() < 256) {
        telemetry_.fired_rule_ids.push_back(rule.id);
    }

    for (std::size_t ai = 0; ai < rule.actions.size(); ++ai) {
        const auto& act = rule.actions[ai];
        if (act.delay > 1e-4) {
            const auto delay_frames = static_cast<std::uint64_t>(
                (std::max)(1LL, std::llround(act.delay * 30.0)));
            pending_actions_.push_back(PendingAction{
                tick_frame_ + delay_frames,
                next_seq_++,
                rule_idx,
                ai,
            });
        } else {
            ExecuteAction(rt, bc, act, recursion_depth);
        }
    }
}

void LevelDirector::EmitCustomEvent(Runtime& rt,
                                    Object* bc,
                                    const std::string& event_name,
                                    int recursion_depth) {
    if (!cfg_ || event_name.empty() || recursion_depth > 16) return;
    ++telemetry_.events_emitted;
    for (std::size_t i = 0; i < cfg_->director.size(); ++i) {
        const auto& rule = cfg_->director[i];
        if (rule.on.kind == TriggerKind::CustomEvent && rule.on.name == event_name) {
            TriggerRule(rt, bc, i, recursion_depth + 1);
        }
    }
}

void LevelDirector::OnVarChanged(Runtime& rt,
                                 Object* bc,
                                 const std::string& key,
                                 double new_val,
                                 int recursion_depth) {
    if (!cfg_ || key.empty() || recursion_depth > 16) return;
    for (std::size_t i = 0; i < cfg_->director.size(); ++i) {
        const auto& rule = cfg_->director[i];
        if (rule.on.kind != TriggerKind::VarChanged || rule.on.key != key) continue;
        if (rule.on.has_equals && std::fabs(new_val - rule.on.equals_val) > kEps) continue;
        TriggerRule(rt, bc, i, recursion_depth + 1);
    }
}

void LevelDirector::TickLightingLerp(Runtime& rt, float dt) {
    if (!lighting_lerp_.active || !cfg_) return;
    lighting_lerp_.elapsed += dt;
    const float t = (std::min)(1.0f, lighting_lerp_.elapsed / (std::max)(0.01f, lighting_lerp_.duration));
    const float s = t * t * (3.0f - 2.0f * t);

    const float exp_v = lighting_lerp_.start_exposure + (lighting_lerp_.target_exposure - lighting_lerp_.start_exposure) * s;
    const std::array<float, 3> col_v{
        lighting_lerp_.start_dir_color[0] + (lighting_lerp_.target_dir_color[0] - lighting_lerp_.start_dir_color[0]) * s,
        lighting_lerp_.start_dir_color[1] + (lighting_lerp_.target_dir_color[1] - lighting_lerp_.start_dir_color[1]) * s,
        lighting_lerp_.start_dir_color[2] + (lighting_lerp_.target_dir_color[2] - lighting_lerp_.start_dir_color[2]) * s,
    };
    const float int_v = lighting_lerp_.start_dir_intensity + (lighting_lerp_.target_dir_intensity - lighting_lerp_.start_dir_intensity) * s;
    const float amb_v = lighting_lerp_.start_ambient_scale + (lighting_lerp_.target_ambient_scale - lighting_lerp_.start_ambient_scale) * s;

    ApplyRuntimeLightingOverride(
        rt, cfg_->lighting,
        lighting_lerp_.has_exposure, exp_v,
        lighting_lerp_.has_dir_color, col_v,
        lighting_lerp_.has_dir_intensity, int_v,
        lighting_lerp_.has_ambient_scale, amb_v);

    if (lighting_lerp_.has_exposure) cur_exposure_ = exp_v;
    if (lighting_lerp_.has_dir_color) cur_dir_color_ = col_v;
    if (lighting_lerp_.has_dir_intensity) cur_dir_intensity_ = int_v;
    if (lighting_lerp_.has_ambient_scale) cur_ambient_scale_ = amb_v;

    if (t >= 1.0f) {
        lighting_lerp_.active = false;
    }
}

void LevelDirector::ExecuteAction(Runtime& rt,
                                  Object* bc,
                                  const DirectorActionSpec& act,
                                  int recursion_depth) {
    if (!cfg_) return;
    ++telemetry_.actions_executed;

    Object* map = nullptr;
    if (bc) {
        if (const auto* get_map = rt.TryFindMethod(bc, "get_map", 0)) {
            map = rt.Call(bc, get_map);
        }
    }
    Object* root_go = root_go_ ? root_go_->Get() : nullptr;

    switch (act.kind) {
        case ActionKind::TileSetState: {
            if (mutator_ && map && heightmap_ && lighting_res_) {
                mutator_->ApplyTileSetState(rt, map, act, *cfg_, root_go, *heightmap_, *lighting_res_);
            }
            break;
        }
        case ActionKind::TileSetTileType: {
            if (mutator_ && map && heightmap_ && lighting_res_) {
                mutator_->ApplyTileSetTileType(rt, map, act, *cfg_, root_go, *heightmap_, *lighting_res_);
            }
            break;
        }
        case ActionKind::VisualLayerSetActive: {
            if (mutator_ && !act.layer_name.empty()) {
                mutator_->ApplyVisualLayerActive(
                    rt, act.layer_name, act.visible, act.transition_kind, act.transition_duration);
            }
            break;
        }
        case ActionKind::CameraMove: {
            const std::int32_t mw = mutator_ ? mutator_->LiveGrid().width : 0;
            const std::int32_t mh = mutator_ ? mutator_->LiveGrid().height : 0;
            if (ExecuteCameraMove(rt, cfg_->components.camera, mw, mh,
                                  act.has_offset, act.offset,
                                  act.has_target_grid, act.target_grid,
                                  act.duration, act.tween)) {
                ++telemetry_.camera_moves;
                if (camera_stats_) ++camera_stats_->moves_executed;
            }
            break;
        }
        case ActionKind::CameraShake: {
            if (ExecuteCameraShake(rt, act.duration, act.intensity)) {
                ++telemetry_.camera_shakes;
                if (camera_stats_) ++camera_stats_->shakes_executed;
            }
            break;
        }
        case ActionKind::UnitsClear: {
            if (!bc) break;
            const auto* get_um = rt.TryFindMethod(bc, "get_unitManager", 0);
            Object* um = get_um ? rt.Call(bc, get_um) : nullptr;
            if (!um) break;

            std::set<std::pair<std::int32_t, std::int32_t>> region_set;
            const bool filter_region = act.has_inline_region || !act.region_name.empty();
            if (filter_region && mutator_) {
                for (const auto& rc : mutator_->ResolveActionRegion(act, *cfg_)) {
                    region_set.insert(rc);
                }
            }
            auto in_region = [&](Object* u) -> bool {
                if (!filter_region) return true;
                std::int32_t r = -1, c = -1;
                if (!ReadUnitGridPos(rt, u, r, c)) return false;
                return region_set.contains({r, c});
            };

            if (act.characters_mode == OccupantMode::ForceWithdraw || act.characters_mode == OccupantMode::Kill) {
                if (const auto* get_chars = rt.TryFindMethod(um, "get_characters", 0)) {
                    const auto chars = SnapshotUnorderedUnits(rt, rt.Call(um, get_chars));
                    for (Object* ch : chars) {
                        if (!ch || !in_region(ch)) continue;
                        if (UnitMatchesExcludeList(rt, ch, act.exclude_units)) continue;
                        WithdrawOrKillCharacter(rt, bc, ch, act.characters_mode, act.respawn_ratio);
                        ++telemetry_.units_cleared;
                    }
                }
            }
            if (act.enemies_mode == OccupantMode::Kill) {
                if (const auto* get_en = rt.TryFindMethod(um, "get_enemies", 0)) {
                    auto* enemy_cls = (act.enemy_level_mask != 0)
                                          ? rt.TryFindClass("Torappu.Battle", "Enemy")
                                          : nullptr;
                    const auto enemies = SnapshotUnorderedUnits(rt, rt.Call(um, get_en));
                    for (Object* en : enemies) {
                        if (!en || !in_region(en)) continue;
                        if (UnitMatchesExcludeList(rt, en, act.exclude_units)) continue;
                        if (act.enemy_level_mask != 0) {
                            const auto lvl = ReadEnemyLevelType(rt, en, enemy_cls);
                            if (!lvl.has_value() || *lvl < 0 || *lvl >= 31 ||
                                (act.enemy_level_mask & (1u << static_cast<std::uint32_t>(*lvl))) == 0) {
                                continue;
                            }
                        }
                        KillEnemyUnit(rt, en, 2);
                        ++telemetry_.units_cleared;
                    }
                }
            }
            break;
        }
        case ActionKind::WavesTriggerBranch: {
            if (!bc || act.branch.empty()) break;
            if (const auto* get_sched = rt.TryFindMethod(bc, "get_scheduler", 0)) {
                if (Object* sched = rt.Call(bc, get_sched)) {
                    if (const auto* move_br = rt.TryFindMethod(sched, "TryMoveNextBranch", 2)) {
                        Object* bstr = rt.NewString(act.branch);
                        bool lp = act.loop;
                        std::array<void*, 2> sa{bstr, &lp};
                        rt.Call(sched, move_br, sa);
                        ++telemetry_.branch_triggers;
                    }
                }
            }
            break;
        }
        case ActionKind::WavesSkipWave: {
            if (!bc) break;
            if (const auto* get_sched = rt.TryFindMethod(bc, "get_scheduler", 0)) {
                if (Object* sched = rt.Call(bc, get_sched)) {
                    if (const auto* skip_m = rt.TryFindMethod(sched, "SkipCurrentWave", 0)) {
                        rt.Call(sched, skip_m);
                        ++telemetry_.waves_skipped;
                    }
                }
            }
            break;
        }
        case ActionKind::RoutesRedirect: {
            if (!bc) break;
            Object* target_route = nullptr;
            if (!act.branch.empty()) {
                if (const auto* get_sched = rt.TryFindMethod(bc, "get_scheduler", 0)) {
                    if (Object* sched = rt.Call(bc, get_sched)) {
                        Object* bstr = rt.NewString(act.branch);
                        std::int32_t aidx = act.action_index;
                        Object* out_route = nullptr;
                        Object* out_ekey = nullptr;
                        std::array<void*, 4> sa{bstr, &aidx, &out_route, &out_ekey};
                        const bool ok = UnboxOr<bool>(
                            rt, rt.Call(sched, rt.FindBoundMethod(MethodId::SchedulerTryGetEnemyRouteFromBranch), sa),
                            false);
                        if (ok && out_route) target_route = out_route;
                    }
                }
            }
            if (!target_route && act.route_index >= 0 && map && rt.HasField(rt.GetObjectClass(map), "m_routes")) {
                if (Object* routes_arr = rt.GetFieldValue(map, "m_routes")) {
                    const std::size_t rlen = rt.ArrayLength(routes_arr);
                    if (static_cast<std::size_t>(act.route_index) < rlen) {
                        target_route = rt.ArrayGetValue(routes_arr, static_cast<std::size_t>(act.route_index));
                    }
                }
            }
            if (target_route) {
                if (const auto* get_um = rt.TryFindMethod(bc, "get_unitManager", 0)) {
                    if (Object* um = rt.Call(bc, get_um)) {
                        std::set<std::pair<std::int32_t, std::int32_t>> region_set;
                        const bool filter_region = act.has_inline_region || !act.region_name.empty();
                        if (filter_region && mutator_) {
                            for (const auto& rc : mutator_->ResolveActionRegion(act, *cfg_)) {
                                region_set.insert(rc);
                            }
                        }
                        if (const auto* get_en = rt.TryFindMethod(um, "get_enemies", 0)) {
                            const auto enemies = SnapshotUnorderedUnits(rt, rt.Call(um, get_en));
                            for (Object* en : enemies) {
                                if (!en) continue;
                                if (!act.enemy_filter.empty() && !UnitMatchesSelector(rt, en, act.enemy_filter)) continue;
                                if (filter_region) {
                                    std::int32_t r = -1, c = -1;
                                    if (!ReadUnitGridPos(rt, en, r, c) || !region_set.contains({r, c})) continue;
                                }
                                if (const auto* reass = rt.TryFindMethod(en, "ReassignRoute", 2)) {
                                    std::int32_t cur_idx = 0;
                                    std::array<void*, 2> ra{target_route, &cur_idx};
                                    rt.Call(en, reass, ra);
                                    ++telemetry_.route_redirects;
                                }
                            }
                        }
                    }
                }
            }
            break;
        }
        case ActionKind::PredefinedActivate: {
            if (!bc || act.alias.empty()) break;
            il2cpp::RootScope roots(rt);
            Object* astr = roots.Hold(rt.NewString(act.alias));
            Object* default_hkey = roots.Hold(rt.NewString("deck_default_hidden"));

            // Match Wave ActionType.ACTIVATE_PREDEFINED (6) -> Scheduler.TryActivePredefined:
            //   1. Spawn hidden on-map predefined characterInsts / tokenInsts by alias.
            //   2. Activate hidden predefined deck cards (characterCards / tokenCards) via
            //      Consts.DECK_DEFAULT_HIDDEN_KEY ("deck_default_hidden") with legacy alias key fallback.
            bool spawned_inst = false;
            if (const auto* spawn_m = rt.TryFindMethod(bc, "SpawnPredefinedInstanceByAlias", 1)) {
                std::array<void*, 1> sa{astr};
                spawned_inst = UnboxOr<bool>(rt, rt.Call(bc, spawn_m, sa), false);
            }
            bool card_ok = false;
            if (const auto* act_m = rt.TryFindMethod(bc, "ActivateInternalHiddenCard", 2)) {
                std::array<void*, 2> aa{astr, default_hkey};
                card_ok = UnboxOr<bool>(rt, rt.Call(bc, act_m, aa), false);
                if (!card_ok) {
                    std::array<void*, 2> aa_legacy{astr, astr};
                    card_ok = UnboxOr<bool>(rt, rt.Call(bc, act_m, aa_legacy), false);
                }
            }
            if (!spawned_inst && !card_ok) {
                std::int32_t pside = 0;
                std::array<void*, 1> da{&pside};
                if (Object* deck = rt.Call(bc, rt.FindBoundMethod(MethodId::GetSideDeck), da)) {
                    if (const auto* find_alias = rt.TryFindMethod(deck, "FindCardByAlias", 1)) {
                        std::array<void*, 1> fa{astr};
                        if (Object* card = rt.Call(deck, find_alias, fa)) {
                            std::array<void*, 2> ca{card, default_hkey};
                            card_ok = UnboxOr<bool>(
                                rt, rt.Call(deck, rt.FindBoundMethod(MethodId::DeckActivateHiddenCard), ca), false);
                            if (!card_ok) {
                                std::array<void*, 2> ca_legacy{card, astr};
                                card_ok = UnboxOr<bool>(
                                    rt, rt.Call(deck, rt.FindBoundMethod(MethodId::DeckActivateHiddenCard), ca_legacy),
                                    false);
                            }
                        }
                    }
                }
            }
            if (spawned_inst || card_ok) ++telemetry_.predefined_actions;
            break;
        }
        case ActionKind::PredefinedWithdraw: {
            if (!bc || act.alias.empty()) break;
            if (const auto* get_um = rt.TryFindMethod(bc, "get_unitManager", 0)) {
                if (Object* um = rt.Call(bc, get_um)) {
                    Object* astr = rt.NewString(act.alias);
                    std::array<void*, 1> aa{astr};
                    Object* ch = nullptr;
                    if (const auto* by_alias = rt.TryFindMethod(um, "GetCharacterByAlias", 1)) {
                        ch = rt.Call(um, by_alias, aa);
                    }
                    if (!ch) {
                        // UnitManager.GetCharacterByAlias only searches SideType.ALLY (characters);
                        // typCharacters includes ALLY/NEUTRAL/ENEMY Character/Token/Trap predefined insts.
                        ch = FindUnitInTypCharacters(rt, um, act.alias, true);
                    }
                    if (!ch) {
                        if (const auto* by_id = rt.TryFindMethod(um, "GetCharacterById", 1)) {
                            ch = rt.Call(um, by_id, aa);
                        }
                    }
                    if (!ch) {
                        ch = FindUnitInTypCharacters(rt, um, act.alias, false);
                    }
                    if (ch) {
                        WithdrawOrKillCharacter(rt, bc, ch, OccupantMode::ForceWithdraw, act.respawn_ratio);
                        ++telemetry_.predefined_actions;
                    }
                }
            }
            break;
        }
        case ActionKind::AudioPlayBgm: {
            if (!bc || act.bgm.empty()) break;
            if (const auto* get_bgm = rt.TryFindMethod(bc, "get_bgmManager", 0)) {
                if (Object* bgm = rt.Call(bc, get_bgm)) {
                    if (const auto* play_m = rt.TryFindMethod(bgm, "Play", 3)) {
                        Object* s1 = rt.NewString(act.bgm);
                        Object* s2 = rt.NewString("");
                        Object* null_mod = nullptr;
                        std::array<void*, 3> pa{s1, s2, null_mod};
                        rt.Call(bgm, play_m, pa);
                        ++telemetry_.audio_switches;
                    }
                }
            }
            break;
        }
        case ActionKind::AudioPlaySe: {
            if (!bc || act.signal.empty()) break;
            if (const auto* play_se = rt.TryFindMethod(bc, "PlayAudioSignal", 3)) {
                Object* sig = rt.NewString(act.signal);
                Object* null_u = nullptr;
                bool ignore_pre = false;
                std::array<void*, 3> pa{sig, null_u, &ignore_pre};
                rt.Call(bc, play_se, pa);
                ++telemetry_.audio_switches;
            }
            break;
        }
        case ActionKind::LightingSet: {
            if (act.duration > 0.02f) {
                lighting_lerp_.active = true;
                lighting_lerp_.elapsed = 0.0f;
                lighting_lerp_.duration = act.duration;
                lighting_lerp_.has_exposure = act.has_exposure;
                lighting_lerp_.start_exposure = cur_exposure_;
                lighting_lerp_.target_exposure = act.exposure;
                lighting_lerp_.has_dir_color = act.has_dir_color;
                lighting_lerp_.start_dir_color = cur_dir_color_;
                lighting_lerp_.target_dir_color = act.dir_color;
                lighting_lerp_.has_dir_intensity = act.has_dir_intensity;
                lighting_lerp_.start_dir_intensity = cur_dir_intensity_;
                lighting_lerp_.target_dir_intensity = act.dir_intensity;
                lighting_lerp_.has_ambient_scale = act.has_ambient_scale;
                lighting_lerp_.start_ambient_scale = cur_ambient_scale_;
                lighting_lerp_.target_ambient_scale = act.ambient_scale;
            } else {
                lighting_lerp_.active = false;
                ApplyRuntimeLightingOverride(
                    rt, cfg_->lighting,
                    act.has_exposure, act.exposure,
                    act.has_dir_color, act.dir_color,
                    act.has_dir_intensity, act.dir_intensity,
                    act.has_ambient_scale, act.ambient_scale);
                if (act.has_exposure) cur_exposure_ = act.exposure;
                if (act.has_dir_color) cur_dir_color_ = act.dir_color;
                if (act.has_dir_intensity) cur_dir_intensity_ = act.dir_intensity;
                if (act.has_ambient_scale) cur_ambient_scale_ = act.ambient_scale;
            }
            ++telemetry_.lighting_updates;
            break;
        }
        case ActionKind::VarSet: {
            if (act.var_key.empty()) break;
            double next_v = act.var_value;
            if (act.has_delta) {
                next_v = vars_[act.var_key] + act.var_delta;
            }
            const bool changed = (!vars_.contains(act.var_key)) || (std::fabs(vars_[act.var_key] - next_v) > kEps);
            vars_[act.var_key] = next_v;
            if (changed) {
                OnVarChanged(rt, bc, act.var_key, next_v, recursion_depth + 1);
            }
            break;
        }
        case ActionKind::EventEmit: {
            EmitCustomEvent(rt, bc, act.event_name, recursion_depth + 1);
            break;
        }
    }
}

void LevelDirector::OnBattleTick(Runtime& rt, Object* bc) {
    if (!active_ || !cfg_ || !bc) return;

    tick_frame_ = ReadFixedFrame(rt, tick_frame_ + 1);
    const double elapsed_s = static_cast<double>(tick_frame_) * kFixedDt;

    if (lighting_lerp_.active) {
        TickLightingLerp(rt, static_cast<float>(kFixedDt));
    }

    if (!battle_started_) {
        battle_started_ = true;
        for (std::size_t i = 0; i < cfg_->director.size(); ++i) {
            if (cfg_->director[i].on.kind == TriggerKind::BattleStart) {
                TriggerRule(rt, bc, i, 0);
            }
        }
    }

    if (!pending_actions_.empty()) {
        std::vector<PendingAction> ready;
        std::vector<PendingAction> remaining;
        for (const auto& pa : pending_actions_) {
            if (pa.due_frame <= tick_frame_) ready.push_back(pa);
            else remaining.push_back(pa);
        }
        pending_actions_.swap(remaining);
        std::sort(ready.begin(), ready.end(), [](const PendingAction& a, const PendingAction& b) {
            return (a.due_frame != b.due_frame) ? (a.due_frame < b.due_frame) : (a.seq < b.seq);
        });
        for (const auto& pa : ready) {
            if (pa.rule_index < cfg_->director.size() &&
                pa.action_index < cfg_->director[pa.rule_index].actions.size()) {
                ExecuteAction(rt, bc, cfg_->director[pa.rule_index].actions[pa.action_index], 0);
            }
        }
    }

    for (std::size_t i = 0; i < cfg_->director.size(); ++i) {
        const auto& rule = cfg_->director[i];
        auto& st = rule_states_[i];
        if (rule.on.kind == TriggerKind::Time) {
            if (!st.fired && elapsed_s + 1e-6 >= rule.on.at) {
                TriggerRule(rt, bc, i, 0);
            }
        } else if (rule.on.kind == TriggerKind::Periodic) {
            if (rule.on.max_count > 0 && st.fire_count >= rule.on.max_count) continue;
            if (elapsed_s + 1e-6 >= st.next_periodic_time) {
                st.next_periodic_time += (std::max)(kFixedDt, rule.on.interval);
                TriggerRule(rt, bc, i, 0);
            }
        }
    }

    bool has_wave_rules = false;
    bool has_unit_hp_rules = false;
    bool has_unit_phase_rules = false;
    for (std::size_t i = 0; i < cfg_->director.size(); ++i) {
        const auto& rule = cfg_->director[i];
        const auto& st = rule_states_[i];
        if (rule.once && st.fired) continue;
        if (rule.on.kind == TriggerKind::WaveStart || rule.on.kind == TriggerKind::WaveClear) {
            has_wave_rules = true;
        }
        if (rule.on.kind == TriggerKind::UnitHpBelow && !st.hp_below_triggered) {
            has_unit_hp_rules = true;
        }
        if (rule.on.kind == TriggerKind::UnitPhaseChange) {
            has_unit_phase_rules = true;
        }
    }

    if (has_wave_rules) {
        if (const auto* get_sched = rt.TryFindMethod(bc, "get_scheduler", 0)) {
            if (Object* sched = rt.Call(bc, get_sched)) {
                std::int32_t cur_waves = last_spawned_waves_;
                if (const auto* get_wc = rt.TryFindMethod(sched, "get_spawnedWavesCnt", 0)) {
                    cur_waves = UnboxOr<std::int32_t>(rt, rt.Call(sched, get_wc), last_spawned_waves_);
                }
                std::int32_t cur_wave_enemies = 0;
                if (const auto* get_we = rt.TryFindMethod(sched, "get_managedWaveEnemies", 0)) {
                    if (Object* mlist = rt.Call(sched, get_we)) {
                        cur_wave_enemies = UnboxOr<std::int32_t>(rt, rt.Call(mlist, "get_Count"), 0);
                    }
                }
                if (cur_waves > last_spawned_waves_) {
                    for (std::int32_t w = last_spawned_waves_ + 1; w <= cur_waves; ++w) {
                        for (std::size_t i = 0; i < cfg_->director.size(); ++i) {
                            const auto& rule = cfg_->director[i];
                            if (rule.on.kind == TriggerKind::WaveStart &&
                                (rule.on.wave == 0 || rule.on.wave == w)) {
                                TriggerRule(rt, bc, i, 0);
                            }
                        }
                    }
                    last_spawned_waves_ = cur_waves;
                    wave_had_enemies_ = (cur_wave_enemies > 0);
                }
                if (cur_wave_enemies > 0) wave_had_enemies_ = true;
                if (wave_had_enemies_ && last_wave_enemy_count_ > 0 && cur_wave_enemies == 0) {
                    wave_had_enemies_ = false;
                    for (std::size_t i = 0; i < cfg_->director.size(); ++i) {
                        const auto& rule = cfg_->director[i];
                        if (rule.on.kind == TriggerKind::WaveClear &&
                            (rule.on.wave == 0 || rule.on.wave == last_spawned_waves_)) {
                            TriggerRule(rt, bc, i, 0);
                        }
                    }
                }
                last_wave_enemy_count_ = cur_wave_enemies;
            }
        }
    }

    if (has_unit_hp_rules || has_unit_phase_rules) {
        if (!watched_units_seeded_) {
            watched_units_seeded_ = true;
            if (const auto* get_um = rt.TryFindMethod(bc, "get_unitManager", 0)) {
                if (Object* um = rt.Call(bc, get_um)) {
                    if (const auto* get_en = rt.TryFindMethod(um, "get_enemies", 0)) {
                        for (Object* e : SnapshotUnorderedUnits(rt, rt.Call(um, get_en))) {
                            TrackUnitIfWatched(rt, e);
                        }
                    }
                    if (const auto* get_ch = rt.TryFindMethod(um, "get_characters", 0)) {
                        for (Object* c : SnapshotUnorderedUnits(rt, rt.Call(um, get_ch))) {
                            TrackUnitIfWatched(rt, c);
                        }
                    }
                }
            }
        }
        if (!watched_units_.empty()) {
            std::vector<std::uint32_t> uids;
            uids.reserve(watched_units_.size());
            for (const auto& [uid, _] : watched_units_) uids.push_back(uid);
            std::sort(uids.begin(), uids.end());

            std::vector<std::uint32_t> dead_uids;
            for (const std::uint32_t uid : uids) {
                auto wit = watched_units_.find(uid);
                if (wit == watched_units_.end()) continue;
                Object* u = wit->second.root.Get();
                if (!u || !IsEntityAlive(rt, u)) {
                    dead_uids.push_back(uid);
                    continue;
                }
                const std::string unit_id = wit->second.id;
                std::optional<double> hp_ratio;
                std::optional<std::int32_t> mode_idx;
                std::int32_t prev_mode = wit->second.last_mode;
                if (has_unit_phase_rules) {
                    if (const auto* get_mode = rt.TryFindMethod(u, "get_currentModeIndex", 0)) {
                        const std::int32_t cur_mode = UnboxOr<std::int32_t>(rt, rt.Call(u, get_mode), 0);
                        wit->second.last_mode = cur_mode;
                        mode_idx = cur_mode;
                    }
                }

                const auto matches_cached = [&](const std::string& selector) noexcept -> bool {
                    if (selector.empty()) return true;
                    if (unit_id == selector) return true;
                    return !unit_id.empty() && unit_id.find(selector) != std::string::npos;
                };

                for (std::size_t i = 0; i < cfg_->director.size(); ++i) {
                    const auto& rule = cfg_->director[i];
                    auto& st = rule_states_[i];
                    if (rule.once && st.fired) continue;
                    if (rule.on.kind == TriggerKind::UnitHpBelow) {
                        if (st.hp_below_triggered) continue;
                        if (!matches_cached(rule.on.unit)) continue;
                        if (!hp_ratio.has_value()) {
                            if (const auto* get_hpr = rt.TryFindMethod(u, "get_hpRatio", 0)) {
                                hp_ratio = UnboxOr<FP>(rt, rt.Call(u, get_hpr), FP{FP::kOne}).AsDouble();
                            } else {
                                hp_ratio = 1.0;
                            }
                        }
                        if (*hp_ratio <= rule.on.ratio + 1e-6) {
                            st.hp_below_triggered = true;
                            TriggerRule(rt, bc, i, 0);
                        }
                    } else if (rule.on.kind == TriggerKind::UnitPhaseChange && mode_idx.has_value()) {
                        if (!matches_cached(rule.on.unit)) continue;
                        const std::int32_t target_mode = (std::max)(1, rule.on.phase - 1);
                        if (*mode_idx != prev_mode && *mode_idx >= target_mode) {
                            TriggerRule(rt, bc, i, 0);
                        }
                    }
                }
            }
            for (const std::uint32_t duid : dead_uids) {
                watched_units_.erase(duid);
            }
        }
    }
}

void LevelDirector::OnEntityFinish(Runtime& rt, Object* entity, std::int32_t /*finish_reason*/) {
    if (!active_ || !cfg_ || !entity) return;
    const std::uint32_t uid = ReadUid(rt, entity);
    if (uid != 0) {
        watched_units_.erase(uid);
    }
    Object* bc = GetBattleController(rt);
    if (!bc) return;

    for (std::size_t i = 0; i < cfg_->director.size(); ++i) {
        const auto& rule = cfg_->director[i];
        auto& st = rule_states_[i];
        if (rule.on.kind != TriggerKind::UnitDead) continue;
        if (rule.once && st.fired) continue;
        if (!UnitMatchesSelector(rt, entity, rule.on.unit)) continue;
        ++st.observed_deaths;
        if (st.observed_deaths >= (std::max)(1, rule.on.count)) {
            TriggerRule(rt, bc, i, 0);
        }
    }
}

void LevelDirector::OnEnemyBorn(Runtime& rt, Object* enemy) {
    if (!active_ || !enemy) return;
    TrackUnitIfWatched(rt, enemy);
}

void LevelDirector::OnCharacterBorn(Runtime& rt, Object* character) {
    if (!active_ || !character) return;
    TrackUnitIfWatched(rt, character);
}

nlohmann::json LevelDirector::SerializeTelemetryJson() const {
    nlohmann::json vars_j = nlohmann::json::object();
    for (const auto& [k, v] : vars_) {
        vars_j[k] = v;
    }
    return nlohmann::json{
        {"active", active_},
        {"tick_frame", tick_frame_},
        {"rules_total", telemetry_.rules_total},
        {"rules_fired", telemetry_.rules_fired},
        {"actions_executed", telemetry_.actions_executed},
        {"camera_moves", telemetry_.camera_moves},
        {"camera_shakes", telemetry_.camera_shakes},
        {"units_cleared", telemetry_.units_cleared},
        {"branch_triggers", telemetry_.branch_triggers},
        {"waves_skipped", telemetry_.waves_skipped},
        {"route_redirects", telemetry_.route_redirects},
        {"predefined_actions", telemetry_.predefined_actions},
        {"audio_switches", telemetry_.audio_switches},
        {"lighting_updates", telemetry_.lighting_updates},
        {"events_emitted", telemetry_.events_emitted},
        {"fired_rule_ids", telemetry_.fired_rule_ids},
        {"vars", vars_j},
    };
}

}  // namespace ark::engine::custom_map
