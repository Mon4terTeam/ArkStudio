#include "custom_map_system.h"

#include "map_geometry.h"
#include "map_lighting.h"
#include "scene_harvester.h"
#include "unity_graphics.h"
#include "../il2cpp_helpers.h"
#include "../native_bindings.h"
#include "../unity_helpers.h"

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <stdexcept>
#include <unordered_set>

namespace ark::engine::custom_map {
namespace {

using il2cpp::Object;
using il2cpp::Runtime;
using native::Color;
using native::MethodId;
using native::Vector3;

MapGridSnapshot ReadMapGrid(Runtime& rt, Object* map) {
    MapGridSnapshot snap;
    if (!map) return snap;
    snap.width = UnboxOr<std::int32_t>(rt, rt.Call(map, "get_width"), 0);
    snap.height = UnboxOr<std::int32_t>(rt, rt.Call(map, "get_height"), 0);
    if (snap.width <= 0 || snap.height <= 0) return snap;

    snap.cells.resize(static_cast<std::size_t>(snap.width * snap.height));
    const auto* get_tile = rt.FindBoundMethod(MethodId::MapGetTile);
    const auto* get_pos = rt.FindBoundMethod(MethodId::TransformGetPosition);

    for (std::int32_t r = 0; r < snap.height; ++r) {
        for (std::int32_t c = 0; c < snap.width; ++c) {
            auto& cell = snap.cells[static_cast<std::size_t>(r * snap.width + c)];
            cell.row = r;
            cell.col = c;
            std::int32_t rr = r;
            std::int32_t cc = c;
            std::array<void*, 2> t_args{&rr, &cc};
            Object* tile = rt.Call(map, get_tile, t_args);
            if (!tile) {
                cell.tile_key = "tile_empty";
                continue;
            }
            auto* tile_cls = rt.GetObjectClass(tile);
            cell.tile_key = ReadStrOr(rt, rt.Call(tile, "get_tileKey"));
            cell.height_type = UnboxOr<std::int32_t>(rt, rt.Call(tile, "get_heightType"), 0);
            cell.buildable_type = UnboxOr<std::int32_t>(rt, rt.Call(tile, "get_buildableType"), 0);
            cell.passable_mask = UnboxOr<std::int32_t>(rt, rt.Call(tile, "get_passableMask"), 0);
            if (Object* tf = rt.Call(tile, "get_transform")) {
                const Vector3 pos = UnboxOr<Vector3>(rt, rt.Call(tf, get_pos), Vector3{});
                cell.world_x = pos.x;
                cell.world_y = pos.y;
                cell.world_z = pos.z;
            }
            // GAP-4: UpdateTileHeight mutates Tile.m_baseHeight without shifting transform.position.z.
            if (rt.HasField(tile_cls, "m_baseHeight") && rt.HasField(tile_cls, "_height")) {
                const float base_h = rt.GetField<float>(tile, "m_baseHeight");
                const float prefab_h = rt.GetField<float>(tile, "_height");
                const float delta_h = base_h - prefab_h;
                if (std::fabs(delta_h) > 1e-3f &&
                    std::fabs(cell.world_z - (-base_h)) > 0.02f &&
                    std::fabs(cell.world_z - (-prefab_h)) < 0.08f) {
                    cell.world_z -= delta_h;
                }
            }
            if (rt.HasField(tile_cls, "m_dynamicPositionController")) {
                cell.has_dynamic_controller = (rt.GetFieldValue(tile, "m_dynamicPositionController") != nullptr);
            }
            if (rt.HasField(tile_cls, "_effect")) {
                const std::string eff = ReadStrOr(rt, rt.GetFieldValue(tile, "_effect"));
                if (!eff.empty()) {
                    cell.has_vanilla_effect = true;
                }
            }
            if (!cell.has_vanilla_effect) {
                if (const auto* get_eh = rt.TryFindMethod(tile_cls, "get_effectHolder", 0)) {
                    if (Object* eh = rt.Call(tile, get_eh)) {
                        if (const auto* get_cc = rt.TryFindMethod(eh, "get_childCount", 0)) {
                            cell.has_vanilla_effect = (UnboxOr<std::int32_t>(rt, rt.Call(eh, get_cc), 0) > 0);
                        }
                    }
                }
            }
            if (!cell.has_vanilla_effect && rt.HasField(tile_cls, "m_tileEffectSpecs")) {
                if (Object* specs = rt.GetFieldValue(tile, "m_tileEffectSpecs")) {
                    cell.has_vanilla_effect = (UnboxOr<std::int32_t>(rt, rt.Call(specs, "get_Count"), 0) > 0);
                }
            }
            if (!cell.has_vanilla_effect && rt.HasField(tile_cls, "_dynamicBuffs")) {
                if (Object* dyn_arr = rt.GetFieldValue(tile, "_dynamicBuffs")) {
                    const std::size_t mcnt = rt.ArrayLength(dyn_arr);
                    for (std::size_t mi = 0; mi < mcnt && !cell.has_vanilla_effect; ++mi) {
                        Object* pair = rt.ArrayGetValue(dyn_arr, mi);
                        if (!pair || !rt.HasField(rt.GetObjectClass(pair), "effects")) continue;
                        if (Object* effs = rt.GetFieldValue(pair, "effects")) {
                            const std::size_t ecnt = rt.ArrayLength(effs);
                            for (std::size_t ei = 0; ei < ecnt; ++ei) {
                                if (!ReadStrOr(rt, rt.ArrayGetValue(effs, ei)).empty()) {
                                    cell.has_vanilla_effect = true;
                                    break;
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    return snap;
}

Object* FindLiveMap(Runtime& rt) {
    if (Object* bc = GetBattleController(rt)) {
        if (const auto* get_map = rt.TryFindMethod(bc, "get_map", 0)) {
            if (Object* m = rt.Call(bc, get_map)) return m;
        }
    }
    if (auto* map_cls = rt.TryFindClass("Torappu.Battle", "Map")) {
        if (const auto* get_inst = rt.TryFindMethod(map_cls, "get_instance", 0, true)) {
            return rt.Call(nullptr, get_inst);
        }
    }
    return nullptr;
}

template <typename Vec>
void ClearRaiiVector(Runtime* rt, Vec& vec) noexcept {
    if (!rt) {
        for (auto& item : vec) {
            item.Detach();
        }
    }
    vec.clear();
}

void ReleaseAndDestroyRt(Runtime& rt, Object* rtex) {
    if (!rtex) return;
    if (const auto* rel_m = rt.TryFindMethod(rtex, "Release", 0)) {
        rt.Call(rtex, rel_m);
    }
    ark::unity::SetHideFlags(rt, rtex, 0);
    ark::unity::DestroyImmediate(rt, rtex);
}

void SyncRaycastCollidersAndPlanes(Runtime& rt, Object* map,
                                   std::int32_t w, std::int32_t h,
                                   float highland_h) {
    const float span_x = (std::max)(50.0f, static_cast<float>(w) + 20.0f);
    const float span_y = (std::max)(50.0f, static_cast<float>(h) + 20.0f);
    if (auto* bc_cls = rt.TryFindClass("UnityEngine", "BoxCollider", "UnityEngine.PhysicsModule")) {
        Object* bc_type = rt.ClassTypeObject(bc_cls);
        std::array<void*, 1> fa{bc_type};
        if (Object* arr = rt.Call(nullptr, rt.FindBoundMethod(MethodId::UnityObjectFindObjectsOfType), fa)) {
            const auto* get_tf = rt.FindBoundMethod(MethodId::GameObjectGetTransform);
            const auto* set_pos = rt.FindBoundMethod(MethodId::TransformSetPosition);
            const auto* set_center = rt.FindBoundMethod(MethodId::BoxColliderSetCenter);
            const auto* set_size = rt.FindBoundMethod(MethodId::BoxColliderSetSize);
            const std::size_t len = rt.ArrayLength(arr);
            for (std::size_t i = 0; i < len; ++i) {
                Object* col = rt.ArrayGetValue(arr, i);
                if (!col) continue;
                Object* go = rt.Call(col, "get_gameObject");
                if (!go) continue;
                const std::string nm = UnityObjectName(rt, go);
                const bool is_high = (nm == "HighlandCollider");
                const bool is_low = (nm == "LowlandCollider");
                if (!is_high && !is_low) continue;
                if (Object* tf = rt.Call(go, get_tf)) {
                    Vector3 pos{0.0f, 0.0f, is_high ? -highland_h : 0.0f};
                    std::array<void*, 1> pa{&pos};
                    rt.Call(tf, set_pos, pa);
                }
                Vector3 center{0.0f, 0.0f, 0.0f};
                Vector3 size{span_x, span_y, 0.01f};
                std::array<void*, 1> ca{&center};
                std::array<void*, 1> sa{&size};
                rt.Call(col, set_center, ca);
                rt.Call(col, set_size, sa);
            }
        }
    }

    if (map) {
        auto* map_cls = rt.GetObjectClass(map);
        if (rt.HasField(map_cls, "s_highlandPlane")) {
            struct UnityPlane {
                Vector3 normal;
                float distance;
            };
            static_assert(sizeof(UnityPlane) == 16);
            auto plane = rt.GetStaticField<UnityPlane>(map_cls, "s_highlandPlane");
            if (std::fabs(plane.normal.z) < 0.5f) {
                plane.normal = Vector3{0.0f, 0.0f, -1.0f};
            }
            // UnityEngine.Plane: dot(normal, P) + distance = 0 for P = (0, 0, -highland_h - 0.005f).
            plane.distance = -plane.normal.z * (-highland_h - 0.005f);
            rt.SetStaticField<UnityPlane>(map_cls, "s_highlandPlane", plane);
        }

        // Sync DragPlane (BATTLE/GAME/Map/Anchor/DynamicObjects/DragPlane) Z to -highland_h.
        Object* drag_tf = nullptr;
        if (rt.HasField(map_cls, "_anchorTransform")) {
            if (Object* anchor_tf = rt.GetFieldValue(map, "_anchorTransform")) {
                if (const auto* find_m = rt.TryFindMethod(anchor_tf, "Find", 1)) {
                    Object* rel = rt.NewString("DynamicObjects/DragPlane");
                    std::array<void*, 1> fa{rel};
                    drag_tf = rt.Call(anchor_tf, find_m, fa);
                }
            }
        }
        if (!drag_tf) {
            if (auto* go_cls = rt.TryFindClass("UnityEngine", "GameObject", "UnityEngine.CoreModule")) {
                if (const auto* find_go = rt.TryFindMethod(go_cls, "Find", 1, true)) {
                    Object* nm = rt.NewString("BATTLE/GAME/Map/Anchor/DynamicObjects/DragPlane");
                    std::array<void*, 1> fa{nm};
                    if (Object* dgo = rt.Call(nullptr, find_go, fa)) {
                        drag_tf = rt.Call(dgo, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
                    }
                }
            }
        }
        if (drag_tf && ark::unity::IsAlive(rt, drag_tf)) {
            Vector3 dpos = UnboxOr<Vector3>(
                rt, rt.Call(drag_tf, rt.FindBoundMethod(MethodId::TransformGetPosition)), Vector3{});
            dpos.z = -highland_h;
            std::array<void*, 1> pa{&dpos};
            rt.Call(drag_tf, rt.FindBoundMethod(MethodId::TransformSetPosition), pa);
        }
    }
}

void NormalizeCustomMapHighlightColors(Runtime& rt, Object* map, const CustomMapConfig& cfg) {
    const Color em_col{cfg.emission_color[0], cfg.emission_color[1], cfg.emission_color[2], 1.0f};
    const std::string em_hex = cfg.emission_color_hex.empty() ? std::string("#0A5000") : cfg.emission_color_hex;
    const Color hi_em_col = cfg.has_highland_emission_color
        ? Color{cfg.highland_emission_color[0], cfg.highland_emission_color[1], cfg.highland_emission_color[2], 1.0f}
        : em_col;
    const std::string hi_em_hex = (cfg.has_highland_emission_color && !cfg.highland_emission_color_hex.empty())
        ? cfg.highland_emission_color_hex
        : em_hex;

    if (auto* opts_cls = rt.TryFindClass("Torappu.Battle", "BattleOptions")) {
        if (rt.HasField(opts_cls, "GLOBAL_EMISSION_COLOR")) {
            const Color cur = rt.GetStaticField<Color>(opts_cls, "GLOBAL_EMISSION_COLOR");
            if (cfg.has_emission_color || cur.g < 0.25f) {
                rt.SetStaticField<Color>(opts_cls, "GLOBAL_EMISSION_COLOR", em_col);
            }
        }
        if (rt.HasField(opts_cls, "GLOBAL_HIGHLAND_EMISSION_COLOR")) {
            const Color cur = rt.GetStaticField<Color>(opts_cls, "GLOBAL_HIGHLAND_EMISSION_COLOR");
            if (cfg.has_highland_emission_color || cfg.has_emission_color || cur.g < 0.25f) {
                rt.SetStaticField<Color>(opts_cls, "GLOBAL_HIGHLAND_EMISSION_COLOR", hi_em_col);
            }
        }
    }

    // BattleController calls BattleOptions.LoadOptions(options, map.themeController) AFTER Map.Init().
    // Ensure map.m_themeController holds a per-battle MapThemeData (never mutating shared StageDB
    // records!) so LoadOptions applies our theme emission colors on both donor scenes and empty_scene.
    if (!map) return;
    auto* map_cls = rt.GetObjectClass(map);
    const auto* get_tc = rt.TryFindMethod(map, "get_themeController", 0);
    Object* tc = get_tc ? rt.Call(map, get_tc) : nullptr;
    if (tc) {
        auto* tc_cls = rt.GetObjectClass(tc);
        if (!rt.HasField(tc_cls, "<data>k__BackingField")) return;
        Object* orig_data = rt.GetFieldValue(tc, "<data>k__BackingField");
        if (!orig_data) return;
        auto* data_cls = rt.GetObjectClass(orig_data);
        const std::string cur_em = rt.HasField(data_cls, "emissionColor")
            ? ReadStrOr(rt, rt.GetFieldValue(orig_data, "emissionColor"))
            : std::string{};
        const std::string cur_hi_em = rt.HasField(data_cls, "highlandEmissionColor")
            ? ReadStrOr(rt, rt.GetFieldValue(orig_data, "highlandEmissionColor"))
            : std::string{};
        const bool need_em = cfg.has_emission_color || cur_em.empty();
        const bool need_hi = cfg.has_highland_emission_color || cfg.has_emission_color || cur_hi_em.empty();
        if (!need_em && !need_hi) return;

        Object* cloned = rt.New(data_cls, true);
        if (!cloned) return;
        for (const char* f : {"themeId", "unitColor", "buildableColor", "themeType",
                              "trapTintColor", "emissionColor",
                              "highlandBuildableColor", "highlandEmissionColor"}) {
            if (rt.HasField(data_cls, f)) {
                SetRef(rt, cloned, f, rt.GetFieldValue(orig_data, f));
            }
        }
        if (need_em && rt.HasField(data_cls, "emissionColor")) {
            SetStr(rt, cloned, "emissionColor", em_hex);
        }
        if (need_hi && rt.HasField(data_cls, "highlandEmissionColor")) {
            SetStr(rt, cloned, "highlandEmissionColor", hi_em_hex);
        }
        SetRef(rt, tc, "<data>k__BackingField", cloned);
        return;
    }

    // Zero-Shell empty_scene path: BlankMapGraphic leaves theme empty, so m_themeController is null.
    // Attach a clean DefaultThemeController so LoadOptions does not reset emission to Consts (0.13).
    if (!rt.HasField(map_cls, "m_themeController")) return;
    auto* data_cls = rt.TryFindClass("Torappu", "MapThemeData");
    auto* dtc_cls = rt.TryFindClass("Torappu.Battle", "MapThemeFactory+DefaultThemeController");
    if (!data_cls || !dtc_cls) return;
    Object* mtd = rt.New(data_cls, true);
    if (!mtd) return;
    if (rt.HasField(data_cls, "themeId")) SetStr(rt, mtd, "themeId", "__ArkCustomTheme");
    if (rt.HasField(data_cls, "unitColor")) SetStr(rt, mtd, "unitColor", "#ffffff");
    if (rt.HasField(data_cls, "emissionColor")) SetStr(rt, mtd, "emissionColor", em_hex);
    if (rt.HasField(data_cls, "highlandEmissionColor")) SetStr(rt, mtd, "highlandEmissionColor", hi_em_hex);
    Object* new_tc = rt.New(dtc_cls, false);
    if (!new_tc) return;
    if (const auto* ctor = rt.TryFindMethod(dtc_cls, ".ctor", 2)) {
        std::array<void*, 2> ca{mtd, map};
        rt.Call(new_tc, ctor, ca);
    } else {
        if (rt.HasField(dtc_cls, "<data>k__BackingField")) SetRef(rt, new_tc, "<data>k__BackingField", mtd);
        if (rt.HasField(dtc_cls, "<map>k__BackingField")) SetRef(rt, new_tc, "<map>k__BackingField", map);
    }
    SetRef(rt, map, "m_themeController", new_tc);
}

void ApplyCustomMapThemeEffects(Runtime& rt, Object* map, const CustomMapConfig& cfg) {
    if (!map || (cfg.camera_effect.empty() && cfg.map_effects.empty())) return;
    auto* map_cls = rt.GetObjectClass(map);
    if (!rt.HasField(map_cls, "_graphic")) return;
    Object* graphic = rt.GetFieldValue(map, "_graphic");
    if (!graphic || !ark::unity::IsAlive(rt, graphic)) return;
    auto* g_cls = rt.GetObjectClass(graphic);
    if (!rt.HasField(g_cls, "_effectSettings")) return;
    Object* es = rt.GetFieldValue(graphic, "_effectSettings");
    if (!es) {
        if (auto* es_cls = rt.FieldClass(g_cls, "_effectSettings")) {
            es = rt.New(es_cls, true);
            if (es) SetRef(rt, graphic, "_effectSettings", es);
        }
    }
    if (!es) return;
    auto* es_cls = rt.GetObjectClass(es);
    if (!cfg.camera_effect.empty() && rt.HasField(es_cls, "cameraEffect")) {
        SetStr(rt, es, "cameraEffect", cfg.camera_effect);
    }
    if (!cfg.map_effects.empty() && rt.HasField(es_cls, "mapEffects")) {
        if (auto* med_cls = rt.TryFindClass("Torappu", "MapEffectData")) {
            Object* arr = rt.NewArray(med_cls, cfg.map_effects.size());
            if (arr) {
                for (std::size_t i = 0; i < cfg.map_effects.size(); ++i) {
                    Object* elem = rt.New(med_cls, true);
                    if (!elem) continue;
                    if (rt.HasField(med_cls, "key")) SetStr(rt, elem, "key", cfg.map_effects[i]);
                    rt.ArraySetValue(arr, i, elem);
                }
                SetRef(rt, es, "mapEffects", arr);
            }
        }
    }
}

void ApplyCustomCameraBackground(Runtime& rt, const CustomMapConfig& cfg) {
    if (!cfg.enabled || !cfg.hide_baked_scene) return;
    const auto& rgb = cfg.has_camera_background_color ? cfg.camera_background_color : cfg.fallback_bg_color;
    Color bg{rgb[0], rgb[1], rgb[2], 1.0f};
    std::int32_t solid_color = 2;  // CameraClearFlags.SolidColor

    auto apply_cam = [&](Object* cam) {
        if (!cam || !ark::unity::IsAlive(rt, cam)) return;
        if (const auto* set_cf = rt.TryFindMethod(cam, "set_clearFlags", 1)) {
            std::array<void*, 1> cf_args{&solid_color};
            rt.Call(cam, set_cf, cf_args);
        }
        if (const auto* set_bg = rt.TryFindMethod(cam, "set_backgroundColor", 1)) {
            std::array<void*, 1> bg_args{&bg};
            rt.Call(cam, set_bg, bg_args);
        }
    };

    Object* main_cam = nullptr;
    if (auto* cam_cls = rt.TryFindClass("UnityEngine", "Camera", "UnityEngine.CoreModule")) {
        main_cam = rt.CallStatic(cam_cls, "get_main");
        apply_cam(main_cam);
    }
    if (auto* cc_cls = rt.TryFindClass("Torappu.Battle", "CameraController")) {
        if (const auto* get_inst = rt.TryFindMethod(cc_cls, "get_instance", 0, true)) {
            if (Object* cc = rt.Call(nullptr, get_inst); cc && ark::unity::IsAlive(rt, cc)) {
                auto* inst_cls = rt.GetObjectClass(cc);
                if (rt.HasField(inst_cls, "_camera")) {
                    if (Object* c = rt.GetFieldValue(cc, "_camera"); c && c != main_cam) {
                        apply_cam(c);
                    }
                }
                if (rt.HasField(inst_cls, "_fakeCamera")) {
                    apply_cam(rt.GetFieldValue(cc, "_fakeCamera"));
                }
            }
        }
    }
}

}  // namespace

CustomMapSystem& CustomMapSystem::Instance() noexcept {
    static CustomMapSystem instance;
    return instance;
}

void CustomMapSystem::Attach(BattleHookBus& bus) {
    bus_ = &bus;
    bus.AddListener(this, kPriorityMap);
}

void CustomMapSystem::ConfigureForBattle(const CustomMapConfig& config, bool force_reimport) {
    config_ = config;
    force_reimport_ = force_reimport;
    last_report_ = {};
    errors_.clear();
}

void CustomMapSystem::DestroyCurrentRoot(Runtime* rt) noexcept {
    if (!rt) {
        ClearRaiiVector(nullptr, dynamic_water_effects_);
        dynamic_spine_shader_replaced_ = false;
        ClearRaiiVector(nullptr, dynamic_anim_clips_);
        ClearRaiiVector(nullptr, dynamic_water_profiles_);
        ClearRaiiVector(nullptr, dynamic_highlight_cameras_);
        ClearRaiiVector(nullptr, dynamic_fog_cameras_);
        ClearRaiiVector(nullptr, dynamic_env_profiles_);
        heightmap_tex_.Detach();
        root_go_.Detach();
        return;
    }

    // 1. Tear down dynamically attached HGSceneWaterEffect / SceneSpineIntersect instances
    //    BEFORE destroying __CustomMapRoot so zero RTs, reflection cameras, Map.m_sceneEffects,
    //    shader keywords, or SpineShaderManager state leak.
    if (!dynamic_water_effects_.empty()) {
        try {
            std::vector<Object*> dyn_ptrs;
            dyn_ptrs.reserve(dynamic_water_effects_.size());
            const auto* set_beh_en = rt->FindBoundMethod(MethodId::BehaviourSetEnabled);
            for (const auto& h : dynamic_water_effects_) {
                Object* we = h.Get();
                if (!we || !ark::unity::IsAlive(*rt, we)) continue;
                dyn_ptrs.push_back(we);
                auto* we_cls = rt->GetObjectClass(we);

                Object* custom_depth_rt = nullptr;
                if (rt->HasField(we_cls, "m_depthRT")) {
                    if (Object* drt = rt->GetFieldValue(we, "m_depthRT")) {
                        if (UnityObjectName(*rt, drt) == "__ArkCustomDepthRT") {
                            custom_depth_rt = drt;
                            SetRef(*rt, we, "m_depthRT", nullptr);
                        }
                    }
                }
                if (const auto* on_fin = rt->TryFindMethod(we_cls, "OnFinish", 0)) {
                    rt->Call(we, on_fin);
                } else if (const auto* rem_cb = rt->TryFindMethod(we_cls, "_RemoveWaterCommandBuffer", 0)) {
                    rt->Call(we, rem_cb);
                }
                ReleaseAndDestroyRt(*rt, custom_depth_rt);

                if (rt->HasField(we_cls, "m_reflCamera")) {
                    if (Object* rcam = rt->GetFieldValue(we, "m_reflCamera")) {
                        if (const auto* set_tt = rt->TryFindMethod(rcam, "set_targetTexture", 1)) {
                            Object* null_rt = nullptr;
                            std::array<void*, 1> ta{null_rt};
                            rt->Call(rcam, set_tt, ta);
                        }
                    }
                }
                for (const char* rt_field : {"m_depthRT", "m_reflRT"}) {
                    if (!rt->HasField(we_cls, rt_field)) continue;
                    if (Object* rtex = rt->GetFieldValue(we, rt_field)) {
                        SetRef(*rt, we, rt_field, nullptr);
                        ReleaseAndDestroyRt(*rt, rtex);
                    }
                }
                if (rt->HasField(we_cls, "m_depthMat")) {
                    if (Object* dmat = rt->GetFieldValue(we, "m_depthMat")) {
                        SetRef(*rt, we, "m_depthMat", nullptr);
                        ark::unity::DestroyImmediate(*rt, dmat);
                    }
                }
                bool dis = false;
                std::array<void*, 1> da{&dis};
                rt->Call(we, set_beh_en, da);
            }

            if (!dyn_ptrs.empty()) {
                if (Object* map = FindLiveMap(*rt)) {
                    auto* base_se_cls = rt->TryFindClass("Torappu.Rendering", "BaseSceneEffect");
                    if (base_se_cls && rt->HasField(rt->GetObjectClass(map), "m_sceneEffects")) {
                        if (Object* old_arr = rt->GetFieldValue(map, "m_sceneEffects")) {
                            const std::size_t old_len = rt->ArrayLength(old_arr);
                            std::vector<Object*> kept;
                            kept.reserve(old_len);
                            for (std::size_t i = 0; i < old_len; ++i) {
                                Object* elem = rt->ArrayGetValue(old_arr, i);
                                if (!elem) continue;
                                bool is_dyn = false;
                                for (Object* dp : dyn_ptrs) {
                                    if (elem == dp) {
                                        is_dyn = true;
                                        break;
                                    }
                                }
                                if (!is_dyn) kept.push_back(elem);
                            }
                            if (kept.size() != old_len) {
                                if (Object* new_arr = rt->NewArray(base_se_cls, kept.size())) {
                                    for (std::size_t i = 0; i < kept.size(); ++i) {
                                        rt->ArraySetValue(new_arr, i, kept[i]);
                                    }
                                    SetRef(*rt, map, "m_sceneEffects", new_arr);
                                }
                            }
                        }
                    }
                }
            }

            const auto* dis_kw = rt->FindBoundMethod(MethodId::ShaderDisableKeyword);
            for (const char* kw_name : {
                     "HG_WATER_REFL", "HG_WATER_DEPTH", "HG_WATER_DISTORT",
                     "HG_WATER_INTERSECT", "_HGCOPYDEPTH"}) {
                Object* kw = rt->NewString(kw_name);
                std::array<void*, 1> ka{kw};
                rt->Call(nullptr, dis_kw, ka);
            }
            Object* cf_name = rt->NewString("_HGSpineClipFlag");
            float cf_val = 1.0f;
            std::array<void*, 2> ca{cf_name, &cf_val};
            rt->Call(nullptr, rt->FindBoundMethod(MethodId::ShaderSetGlobalFloat), ca);
        } catch (...) {}
        dynamic_water_effects_.clear();
    }

    if (dynamic_spine_shader_replaced_) {
        try {
            if (Object* bc = GetBattleController(*rt)) {
                if (const auto* get_ssm = rt->TryFindMethod(bc, "get_spineShaderManager", 0)) {
                    if (Object* ssm = rt->Call(bc, get_ssm)) {
                        if (const auto* reset_m = rt->TryFindMethod(ssm, "ResetAllSpineShaders", 0)) {
                            rt->Call(ssm, reset_m);
                        }
                        if (rt->HasField(rt->GetObjectClass(ssm), "m_replaceOptions")) {
                            struct ZeroReplaceOptions {
                                std::int32_t type = 0;
                                std::int32_t pad = 0;
                                void* shader = nullptr;
                                void* flag_name = nullptr;
                                void* tile_list = nullptr;
                            };
                            ZeroReplaceOptions z{};
                            rt->SetField<ZeroReplaceOptions>(ssm, "m_replaceOptions", z);
                        }
                    }
                }
            }
        } catch (...) {}
        dynamic_spine_shader_replaced_ = false;
    }

    dynamic_anim_clips_.clear();
    dynamic_water_profiles_.clear();

    // 2. Tear down dynamically created HighlightCamera / FogCamera instances & managed RTs.
    if (!dynamic_highlight_cameras_.empty()) {
        try {
            const auto* set_beh_en = rt->FindBoundMethod(MethodId::BehaviourSetEnabled);
            const auto* rel_rt = rt->FindBoundMethod(MethodId::RenderTextureReleaseTemporary);
            for (const auto& h : dynamic_highlight_cameras_) {
                Object* hc = h.Get();
                if (!hc || !ark::unity::IsAlive(*rt, hc)) continue;
                auto* hc_cls = rt->GetObjectClass(hc);
                if (rt->HasField(hc_cls, "_highlightCamera")) {
                    if (Object* cam = rt->GetFieldValue(hc, "_highlightCamera")) {
                        if (const auto* set_tt = rt->TryFindMethod(cam, "set_targetTexture", 1)) {
                            Object* null_rt = nullptr;
                            std::array<void*, 1> ta{null_rt};
                            rt->Call(cam, set_tt, ta);
                        }
                        bool dis = false;
                        std::array<void*, 1> da{&dis};
                        rt->Call(cam, set_beh_en, da);
                    }
                }
                if (rt->HasField(hc_cls, "_renderTarget")) {
                    if (Object* hrt = rt->GetFieldValue(hc, "_renderTarget")) {
                        SetRef(*rt, hc, "_renderTarget", nullptr);
                        std::array<void*, 1> ra{hrt};
                        rt->Call(nullptr, rel_rt, ra);
                    }
                }
            }
            Object* pn = rt->NewString("_HGHighlightMap");
            std::array<void*, 1> pa{pn};
            std::int32_t pid = UnboxOr<std::int32_t>(
                *rt, rt->Call(nullptr, rt->FindBoundMethod(MethodId::ShaderPropertyToID), pa), 0);
            Object* null_tex = nullptr;
            std::array<void*, 2> sa{&pid, null_tex};
            rt->Call(nullptr, rt->FindBoundMethod(MethodId::ShaderSetGlobalTextureById), sa);

            Object* kw = rt->NewString("HG_SHADOW_ON");
            std::array<void*, 1> ka{kw};
            rt->Call(nullptr, rt->FindBoundMethod(MethodId::ShaderDisableKeyword), ka);
        } catch (...) {}
        dynamic_highlight_cameras_.clear();
    }

    if (!dynamic_fog_cameras_.empty()) {
        try {
            const auto* set_beh_en = rt->FindBoundMethod(MethodId::BehaviourSetEnabled);
            for (const auto& h : dynamic_fog_cameras_) {
                Object* fc = h.Get();
                if (!fc || !ark::unity::IsAlive(*rt, fc)) continue;
                if (const auto* on_fin = rt->TryFindMethod(fc, "OnFinish", 0)) {
                    rt->Call(fc, on_fin);
                }
                bool dis = false;
                std::array<void*, 1> da{&dis};
                rt->Call(fc, set_beh_en, da);
            }
        } catch (...) {}
        dynamic_fog_cameras_.clear();
    }

    dynamic_env_profiles_.clear();
    heightmap_tex_.Reset(rt);

    if (!root_go_) return;
    std::vector<Object*> meshes_to_destroy;
    std::vector<Object*> mats_to_destroy;
    std::vector<Object*> texs_to_destroy;
    try {
        if (Object* go = root_go_.Get(); go && ark::unity::IsAlive(*rt, go)) {
            if (Object* map = FindLiveMap(*rt)) {
                Object* root_tf = rt->Call(go, rt->FindBoundMethod(MethodId::GameObjectGetTransform));
                ClearTileGraphicBindings(*rt, map, root_tf);
            }
            std::unordered_set<Object*> seen_meshes;
            std::unordered_set<Object*> seen_mats;
            std::unordered_set<Object*> seen_texs;
            if (auto* mf_cls = rt->TryFindClass("UnityEngine", "MeshFilter", "UnityEngine.CoreModule")) {
                Object* mf_type = rt->ClassTypeObject(mf_cls);
                bool include_inactive = true;
                std::array<void*, 2> ga{mf_type, &include_inactive};
                if (Object* mfs = rt->Call(go, rt->FindBoundMethod(MethodId::GameObjectGetComponentsInChildren), ga)) {
                    const std::size_t n = rt->ArrayLength(mfs);
                    for (std::size_t i = 0; i < n; ++i) {
                        Object* mf = rt->ArrayGetValue(mfs, i);
                        if (!mf) continue;
                        Object* sm = rt->Call(mf, "get_sharedMesh");
                        if (!sm || !seen_meshes.insert(sm).second) continue;
                        if (asset_lib_.IsExternalMesh(sm)) continue;
                        const std::int32_t hf = UnboxOr<std::int32_t>(*rt, rt->Call(sm, "get_hideFlags"), 0);
                        if ((hf & ark::unity::kHideFlagsDontUnloadUnusedAsset) != 0) continue;
                        meshes_to_destroy.push_back(sm);
                    }
                }
            }
            if (auto* mr_cls = rt->TryFindClass("UnityEngine", "MeshRenderer", "UnityEngine.CoreModule")) {
                Object* mr_type = rt->ClassTypeObject(mr_cls);
                bool include_inactive = true;
                std::array<void*, 2> ga{mr_type, &include_inactive};
                const auto* get_sm = rt->FindBoundMethod(MethodId::RendererGetSharedMaterial);
                const auto* has_prop = rt->FindBoundMethod(MethodId::MaterialHasPropertyByName);
                const auto* get_tex = rt->FindBoundMethod(MethodId::MaterialGetTextureByName);
                if (Object* mrs = rt->Call(go, rt->FindBoundMethod(MethodId::GameObjectGetComponentsInChildren), ga)) {
                    const std::size_t n = rt->ArrayLength(mrs);
                    for (std::size_t i = 0; i < n; ++i) {
                        Object* mr = rt->ArrayGetValue(mrs, i);
                        if (!mr) continue;
                        Object* mat = rt->Call(mr, get_sm);
                        if (!mat || !seen_mats.insert(mat).second) continue;
                        if (asset_lib_.IsCachedMaterial(mat)) continue;
                        const std::int32_t mhf = UnboxOr<std::int32_t>(*rt, rt->Call(mat, "get_hideFlags"), 0);
                        if ((mhf & ark::unity::kHideFlagsDontUnloadUnusedAsset) != 0) continue;
                        const std::string mnm = UnityObjectName(*rt, mat);
                        if (mnm.rfind("__ArkCustomMat", 0) != 0) continue;
                        for (const char* prop_name : {"_MainTex", "_BumpMap", "_MetallicGlossMap", "_EmissionMap"}) {
                            Object* pn = rt->NewString(prop_name);
                            std::array<void*, 1> pa{pn};
                            if (!UnboxOr<bool>(*rt, rt->Call(mat, has_prop, pa), false)) continue;
                            Object* tx = rt->Call(mat, get_tex, pa);
                            if (!tx || !seen_texs.insert(tx).second) continue;
                            if (asset_lib_.IsCachedTexture(tx)) continue;
                            const std::int32_t thf = UnboxOr<std::int32_t>(*rt, rt->Call(tx, "get_hideFlags"), 0);
                            if ((thf & ark::unity::kHideFlagsDontUnloadUnusedAsset) != 0) continue;
                            if (UnityObjectName(*rt, tx).rfind("__", 0) == 0) {
                                texs_to_destroy.push_back(tx);
                            }
                        }
                        mats_to_destroy.push_back(mat);
                    }
                }
            }
        }
    } catch (...) {}

    // Destroy the GameObject hierarchy BEFORE freeing its procedural meshes/materials/textures.
    root_go_.Reset(rt);
    for (Object* sm : meshes_to_destroy) ark::unity::DestroyImmediate(*rt, sm);
    for (Object* mat : mats_to_destroy) ark::unity::DestroyImmediate(*rt, mat);
    for (Object* tx : texs_to_destroy) ark::unity::DestroyImmediate(*rt, tx);
}

void CustomMapSystem::Reset(Runtime* runtime) noexcept {
    if (bus_) {
        bus_->SetMapDirectorActive(false);
    }
    director_.Reset(runtime);
    tile_mutator_.Clear(runtime);
    DestroyCurrentRoot(runtime);
    DetachCameraComponent(runtime, dynamic_camera_plugin_go_);
    ResetCameraBaseline();
    asset_lib_.Clear(runtime);
    live_lighting_res_ = {};
    config_ = {};
    force_reimport_ = false;
    last_report_ = {};
    errors_.clear();
}

void CustomMapSystem::Shutdown(Runtime* runtime) noexcept {
    Reset(runtime);
    asset_lib_.Shutdown(runtime);
}

void CustomMapSystem::RecordError(std::string_view tag, std::string_view msg) {
    if (errors_.size() < 64) {
        errors_.push_back("[CUSTOM_MAP:" + std::string(tag) + "] " + std::string(msg));
    }
}

void CustomMapSystem::OnBeforeMapInit(Object* map, Object* map_data,
                                      Object* /*level_data*/, Object* /*disallow_list*/,
                                      Object* /*theme_id*/) {
    if (!bus_ || !bus_->Runtime() || !map || !map_data) return;
    if (!force_reimport_) return;

    Runtime& rt = *bus_->Runtime();
    try {
        Object* bc = GetBattleController(rt);
        Object* factory = nullptr;
        if (bc) {
            if (const auto* get_fac = rt.TryFindMethod(bc, "get_factory", 0)) {
                factory = rt.Call(bc, get_fac);
            }
        }
        if (!factory) return;

        const std::int32_t existing_w = UnboxOr<std::int32_t>(rt, rt.Call(map, "get_width"), 0);
        const std::int32_t existing_h = UnboxOr<std::int32_t>(rt, rt.Call(map, "get_height"), 0);
        std::int32_t data_w = 0;
        std::int32_t data_h = 0;
        if (const auto* gw = rt.TryFindMethod(map_data, "get_width", 0)) {
            data_w = UnboxOr<std::int32_t>(rt, rt.Call(map_data, gw), 0);
        }
        if (const auto* gh = rt.TryFindMethod(map_data, "get_height", 0)) {
            data_h = UnboxOr<std::int32_t>(rt, rt.Call(map_data, gh), 0);
        }

        // Native-visual official stage (custom_map disabled & matching scene dimensions):
        // preserve untouched native Tile/MapGraphic/Anchor/Camera/Lighting while applying data edits.
        if (!config_.enabled && existing_w > 0 && existing_h > 0 &&
            existing_w == data_w && existing_h == data_h) {
            bool force = false;
            bool include_graphic = false;
            bool update_anchor = false;
            bool attach_graphic = true;
            std::array<void*, 6> args{map_data, factory, &force, &include_graphic, &update_anchor, &attach_graphic};
            rt.Call(map, rt.FindBoundMethod(MethodId::MapImportData), args);
            ++last_report_.pre_imports_performed;
            return;
        }

        float target_highland_h = config_.highland_height;
        if (config_.enabled && rt.HasField(rt.GetObjectClass(map), "_graphic")) {
            if (Object* graphic = rt.GetFieldValue(map, "_graphic")) {
                if (rt.HasField(rt.GetObjectClass(graphic), "_mapSettings")) {
                    if (Object* ms = rt.GetFieldValue(graphic, "_mapSettings")) {
                        if (rt.HasField(rt.GetObjectClass(ms), "highlandHeight")) {
                            if (config_.hide_baked_scene || config_.has_highland_height) {
                                // Apply theme/config highland_height BEFORE ImportData (default 0.40).
                                rt.SetField<float>(ms, "highlandHeight", config_.highland_height);
                                target_highland_h = config_.highland_height;
                            } else {
                                const float native_h = rt.GetField<float>(ms, "highlandHeight");
                                if (native_h > 0.01f) target_highland_h = native_h;
                            }
                        }
                    }
                }
            }
        }

        bool force = true;
        bool include_graphic = config_.enabled;
        bool update_anchor = true;
        bool attach_graphic = config_.enabled;
        std::array<void*, 6> args{map_data, factory, &force, &include_graphic, &update_anchor, &attach_graphic};
        rt.Call(map, rt.FindBoundMethod(MethodId::MapImportData), args);

        std::int32_t w = UnboxOr<std::int32_t>(rt, rt.Call(map, "get_width"), 0);
        std::int32_t h = UnboxOr<std::int32_t>(rt, rt.Call(map, "get_height"), 0);
        if (w <= 0 || h <= 0) {
            w = data_w;
            h = data_h;
        }
        if (w > 0 && h > 0 && rt.HasField(rt.GetObjectClass(map), "_anchorTransform")) {
            if (Object* anchor_tf = rt.GetFieldValue(map, "_anchorTransform")) {
                Vector3 centered{-static_cast<float>(w - 1) * 0.5f,
                                 -static_cast<float>(h - 1) * 0.5f,
                                 0.0f};
                std::array<void*, 1> pa{&centered};
                rt.Call(anchor_tf, rt.FindBoundMethod(MethodId::TransformSetPosition), pa);
            }
        }
        if (config_.enabled && w > 0 && h > 0) {
            SyncRaycastCollidersAndPlanes(rt, map, w, h, target_highland_h);
        }
        ++last_report_.pre_imports_performed;
    } catch (const std::exception& e) {
        RecordError("pre_import", e.what());
    }
}

void CustomMapSystem::OnAfterMapInit(Object* map, Object* /*map_data*/,
                                     Object* /*level_data*/, Object* /*disallow_list*/,
                                     Object* /*theme_id*/) {
    if (!bus_ || !bus_->Runtime() || !map) return;
    Runtime& rt = *bus_->Runtime();
    if (!config_.enabled) {
        if (config_.components.camera.view_mode != CameraViewMode::Auto ||
            config_.components.camera.has_fov) {
            try {
                const std::int32_t w = UnboxOr<std::int32_t>(rt, rt.Call(map, "get_width"), 0);
                const std::int32_t h = UnboxOr<std::int32_t>(rt, rt.Call(map, "get_height"), 0);
                ApplyCustomGridCameraFraming(rt, config_, w, h);
            } catch (const std::exception& e) {
                RecordError("native_camera_override", e.what());
            }
        }
        return;
    }
    try {
        BuildForMap(rt, map, false);
    } catch (const std::exception& e) {
        RecordError("after_map_init", e.what());
    }
}

void CustomMapSystem::OnBattleTick(Object* controller) {
    if (!bus_ || !bus_->Runtime() || !controller || !config_.enabled) return;
    Runtime& rt = *bus_->Runtime();
    try {
        tile_mutator_.TickDissolves(rt, 1.0f / 30.0f);
    } catch (const std::exception& e) {
        RecordError("dissolve_tick", e.what());
    }
    if (!director_.Active()) return;
    try {
        director_.OnBattleTick(rt, controller);
    } catch (const std::exception& e) {
        RecordError("director_tick", e.what());
    }
}

void CustomMapSystem::OnEntityFinish(Object* entity, std::int32_t reason) {
    if (!bus_ || !bus_->Runtime() || !entity || !director_.Active()) return;
    try {
        director_.OnEntityFinish(*bus_->Runtime(), entity, reason);
    } catch (const std::exception& e) {
        RecordError("director_finish", e.what());
    }
}

void CustomMapSystem::OnEnemyBorn(Object* enemy) {
    if (!bus_ || !bus_->Runtime() || !enemy || !director_.Active()) return;
    try {
        director_.OnEnemyBorn(*bus_->Runtime(), enemy);
    } catch (const std::exception& e) {
        RecordError("director_enemy_born", e.what());
    }
}

void CustomMapSystem::OnCharacterBorn(Object* character) {
    if (!bus_ || !bus_->Runtime() || !character || !director_.Active()) return;
    try {
        director_.OnCharacterBorn(*bus_->Runtime(), character);
    } catch (const std::exception& e) {
        RecordError("director_char_born", e.what());
    }
}

void CustomMapSystem::BuildForMap(Runtime& rt, Object* map, bool is_live_rebuild) {
    const auto t0 = std::chrono::steady_clock::now();
    const auto ms_since = [](std::chrono::steady_clock::time_point a,
                             std::chrono::steady_clock::time_point b) noexcept {
        return std::chrono::duration<double, std::milli>(b - a).count();
    };

    // Step 1: Read authoritative tile grid & snapshot any live highlight/pollution states.
    const MapGridSnapshot grid = ReadMapGrid(rt, map);
    std::vector<SavedTileLitState> saved_lit_states;
    if (config_.enable_env_lighting_bridge && grid.width > 0 && grid.height > 0) {
        saved_lit_states = SnapshotTileHighlightStates(rt, map, grid);
    }
    const auto t_grid = std::chrono::steady_clock::now();

    director_.Reset(&rt);
    tile_mutator_.Clear(&rt);
    DestroyCurrentRoot(&rt);
    DetachCameraComponent(&rt, dynamic_camera_plugin_go_);
    if (is_live_rebuild) {
        asset_lib_.BeginLiveRebuild(&rt, config_.asset_root);
    } else {
        asset_lib_.Clear(&rt);
        asset_lib_.SetAssetRoot(config_.asset_root);
    }
    const auto t_teardown = std::chrono::steady_clock::now();

    const std::int32_t pre_imports = last_report_.pre_imports_performed;
    last_report_ = {};
    last_report_.pre_imports_performed = pre_imports;

    Object* root_go = CreateGameObject(rt, "__CustomMapRoot", nullptr);
    root_go_.Reset(rt, root_go);
    Object* root_tf = rt.Call(root_go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));

    if (grid.width <= 0 || grid.height <= 0) {
        RecordError("read_grid", "Map returned empty dimensions");
        return;
    }

    // Step 2: Pure-C++ topology & procedural mesh generation.
    const MapTopology topo = AnalyzeMapTopology(grid, config_);
    std::vector<bool> skip_top_surface;
    std::vector<bool> skip_outer_skirt;
    std::vector<bool> skip_whole_cell;
    ComputeStyledCellMasks(grid, topo, config_, skip_top_surface, skip_outer_skirt, &skip_whole_cell);

    if (skip_whole_cell.size() < topo.cells.size()) {
        skip_whole_cell.resize(topo.cells.size(), false);
    }
    for (std::size_t i = 0; i < topo.cells.size(); ++i) {
        if (topo.cells[i].is_dynamic_block || (config_.enable_water_system && topo.cells[i].is_water)) {
            skip_whole_cell[i] = true;
            continue;
        }
        if (topo.cells[i].kind == CellKind::Pit && i < grid.cells.size()) {
            const auto& gcell = grid.cells[i];
            if (config_.solid_tiles.contains({gcell.row, gcell.col})) continue;
            bool framed_by_prop = false;
            for (const auto& pr : config_.props) {
                if (pr.use_world_pos) {
                    if (std::fabs(pr.offset[0] - gcell.world_x) <= 0.45f &&
                        std::fabs(pr.offset[1] - gcell.world_y) <= 0.45f &&
                        std::fabs(pr.offset[2] - topo.cells[i].top_z) <= 2.5f) {
                        framed_by_prop = true;
                        break;
                    }
                } else if (pr.row == gcell.row && pr.col == gcell.col &&
                           std::fabs(pr.offset[0]) <= 0.45f && std::fabs(pr.offset[1]) <= 0.45f) {
                    framed_by_prop = true;
                    break;
                }
            }
            if (!framed_by_prop && config_.enable_water_system) {
                for (const auto& wl : config_.water_layers) {
                    if (wl.is_planar_mirror || !wl.region_xy.has_value()) continue;
                    const auto& rxy = *wl.region_xy;
                    if (gcell.world_x >= rxy[0] - 0.05f && gcell.world_x <= rxy[2] + 0.05f &&
                        gcell.world_y >= rxy[1] - 0.05f && gcell.world_y <= rxy[3] + 0.05f) {
                        framed_by_prop = true;
                        break;
                    }
                }
            }
            if (framed_by_prop) {
                skip_whole_cell[i] = true;
            }
        }
    }
    const std::vector<bool> styled_skip_top = skip_top_surface;
    const std::vector<bool> styled_skip_whole = skip_whole_cell;

    const auto mutable_cells = CollectMutableCells(config_, grid);
    for (const auto& [mr, mc] : mutable_cells) {
        if (mr >= 0 && mr < topo.height && mc >= 0 && mc < topo.width) {
            skip_whole_cell[static_cast<std::size_t>(mr * topo.width + mc)] = true;
        }
    }

    const TerrainMeshBundle meshes = BuildTerrainMeshes(
        grid, topo, config_, &skip_top_surface, &skip_outer_skirt, &skip_whole_cell);
    const auto t_mesh = std::chrono::steady_clock::now();

    // Step 2b: Load RealtimePbr shader (ArkCustom/SceneRealtimeLights).
    std::string resolved_shader_bundle;
    bool realtime_shader_loaded = false;
    if (Object* sh = LoadRealtimePbrShader(rt, config_, asset_lib_, &resolved_shader_bundle)) {
        asset_lib_.SetRealtimeLightsShader(sh);
        realtime_shader_loaded = true;
    } else {
        RecordError("rt_lights_shader",
                    "Failed to load ArkCustom/SceneRealtimeLights" +
                    (config_.lighting.shader_bundle.empty()
                         ? std::string(" (auto-discovery)")
                         : (" from " + config_.lighting.shader_bundle)));
    }

    // Step 3: Hide neutral host terrain & resolve 7 base surface materials.
    const HarvestedScene scene = HarvestAndPrepareScene(rt, map, config_, asset_lib_);
    if (config_.hide_baked_scene || config_.has_emission_color || config_.has_highland_emission_color) {
        NormalizeCustomMapHighlightColors(rt, map, config_);
    }
    if (!config_.camera_effect.empty() || !config_.map_effects.empty()) {
        ApplyCustomMapThemeEffects(rt, map, config_);
    }
    const auto t_harvest = std::chrono::steady_clock::now();

    // Step 3b: Apply deterministic physical RealtimePbr scene lighting + GPU uniforms.
    LightingApplyResult lighting_res = ApplyCustomMapLighting(rt, map, root_tf, config_);
    const auto t_lighting = std::chrono::steady_clock::now();

    std::int32_t verts = 0;
    std::int32_t tris = 0;
    const bool has_water_consumers = config_.enable_water_system &&
                                     (!config_.water_layers.empty() || topo.stats.water_cells > 0);

    std::vector<Object*> flooded_underwater_mrs;
    auto spawn_layer = [&](const char* name, const MeshData& md, Object* mat,
                           bool cast_shadows, bool receive_shadows,
                           bool add_to_underwater = false,
                           bool map_tile_sorting = false) {
        if (md.Empty() || !mat) return;
        Object* umesh = CreateUnityMesh(rt, name, md);
        Object* mr = nullptr;
        SpawnMeshObject(rt, name, root_tf, umesh, mat, cast_shadows, receive_shadows, &mr);
        if (map_tile_sorting && mr) ApplyRendererSortingLayer(rt, mr, "Map_Tile", -1);
        if (add_to_underwater && mr) flooded_underwater_mrs.push_back(mr);
        AccumulateMeshStats(md, verts, tris);
    };

    // Step 4: Upload batched static terrain layers.
    spawn_layer("__Terrain_HighlandForbidden", meshes.highland_top_static,
                config_.enable_native_tile_highlights ? scene.highland_forbidden_mat : scene.highland_top_mat,
                true, true);
    spawn_layer("__Terrain_HighlandCliff", meshes.highland_cliff, scene.highland_cliff_mat, true, true, true);
    spawn_layer("__Terrain_LowlandRoad", meshes.lowland_road_static, scene.lowland_road_mat, false, true, true);
    spawn_layer("__Terrain_LowlandFloor", meshes.lowland_floor_static, scene.lowland_floor_mat, false, true, true);
    spawn_layer("__Terrain_OuterSkirt", meshes.outer_skirt, scene.outer_skirt_mat, false, true, true);
    spawn_layer("__Terrain_PitWalls", meshes.pit_walls, scene.pit_mat, false, true, true);
    const auto t_terrain = std::chrono::steady_clock::now();

    // Step 5: Deployable tile surfaces.
    std::int32_t hl_count = 0;
    if (!meshes.deployable_tiles.empty()) {
        Object* tiles_root = CreateGameObject(rt, "__DeployableTiles", root_tf);
        Object* tiles_tf = rt.Call(tiles_root, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
        const auto* get_tile = rt.FindBoundMethod(MethodId::MapGetTile);

        for (const auto& surf : meshes.deployable_tiles) {
            std::int32_t rr = surf.row, cc = surf.col;
            std::array<void*, 2> t_args{&rr, &cc};
            Object* tile = rt.Call(map, get_tile, t_args);
            if (!tile) continue;

            const bool allow_hl = config_.enable_native_tile_highlights && surf.is_deployable;
            const std::optional<TileMeshSpec>& custom_pad = surf.is_highland
                ? (surf.is_deployable ? config_.tile_meshes.highland_deployable
                                      : config_.tile_meshes.highland_forbidden)
                : (surf.is_deployable ? config_.tile_meshes.lowland_deployable
                                      : std::optional<TileMeshSpec>{});

            bool pad_spawned = false;
            if (custom_pad.has_value()) {
                const bool needs_base_cap = custom_pad->keep_base_plateau &&
                    (!custom_pad->fit_to_tile_height || custom_pad->xy_fit < 0.96f);
                if (needs_base_cap) {
                    Object* base_mat = surf.is_highland ? scene.highland_forbidden_mat : scene.lowland_road_mat;
                    Object* base_mesh = CreateUnityMesh(rt, "base_" + std::to_string(surf.row) + "_" + std::to_string(surf.col), surf.mesh);
                    Object* base_go = SpawnMeshObject(rt, "base_tile", tiles_tf, base_mesh, base_mat, surf.is_highland, true);
                    if (base_go) {
                        Object* btf = rt.Call(base_go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
                        Vector3 pos{surf.world_x, surf.world_y, surf.top_z + 0.015f};
                        std::array<void*, 1> pa{&pos};
                        rt.Call(btf, rt.FindBoundMethod(MethodId::TransformSetPosition), pa);
                    }
                    AccumulateMeshStats(surf.mesh, verts, tris);
                }
                const std::size_t cell_idx = static_cast<std::size_t>(surf.row * topo.width + surf.col);
                const bool protect_eff = (cell_idx < topo.cells.size()) && topo.cells[cell_idx].has_vanilla_effect;
                Object* pad_mr = nullptr;
                pad_spawned = asset_lib_.SpawnTilePad(
                    rt, tile, tiles_tf, *custom_pad,
                    scene.host_primary_mat, scene.host_atlas_tex, config_.albedo_gain,
                    surf.row, surf.col, surf.world_x, surf.world_y,
                    surf.top_z, topo.base_lowland_z, true, 0.0f, &pad_mr, protect_eff, !allow_hl);
                if (pad_spawned && allow_hl) ++hl_count;
                if (pad_spawned && pad_mr && !surf.is_highland &&
                    custom_pad->material.blend_mode == BlendMode::Opaque && has_water_consumers) {
                    flooded_underwater_mrs.push_back(pad_mr);
                }
            }

            if (!pad_spawned) {
                Object* mat = surf.is_highland
                    ? (surf.is_deployable ? scene.highland_top_mat : scene.highland_forbidden_mat)
                    : ((surf.is_floor || surf.is_forbidden) ? scene.lowland_floor_mat : scene.lowland_road_mat);
                if (SpawnNativeHighlightableTile(rt, tile, tiles_tf, surf, mat, surf.is_highland, allow_hl)) {
                    if (allow_hl) ++hl_count;
                    AccumulateMeshStats(surf.mesh, verts, tris);
                    if (!surf.is_highland && has_water_consumers &&
                        rt.HasField(rt.GetObjectClass(tile), "_graphic")) {
                        if (Object* g = rt.GetFieldValue(tile, "_graphic")) {
                            if (rt.HasField(rt.GetObjectClass(g), "m_renderer")) {
                                if (Object* mr = rt.GetFieldValue(g, "m_renderer")) {
                                    flooded_underwater_mrs.push_back(mr);
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    if (config_.tile_meshes.highland_forbidden.has_value() && !config_.per_cell_ground_graphics) {
        Object* forb_root = CreateGameObject(rt, "__ForbiddenPads", root_tf);
        Object* forb_tf = rt.Call(forb_root, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
        for (std::int32_t r = 0; r < grid.height; ++r) {
            for (std::int32_t c = 0; c < grid.width; ++c) {
                const std::size_t idx = static_cast<std::size_t>(r * grid.width + c);
                if (idx < skip_top_surface.size() && skip_top_surface[idx]) continue;
                if (idx < skip_whole_cell.size() && skip_whole_cell[idx]) continue;
                const auto& cell = topo.cells[idx];
                if (cell.kind == CellKind::Highland && !cell.is_deployable) {
                    const auto& in = grid.cells[idx];
                    asset_lib_.SpawnTilePad(
                        rt, nullptr, forb_tf, *config_.tile_meshes.highland_forbidden,
                        scene.host_primary_mat, scene.host_atlas_tex, config_.albedo_gain,
                        r, c, in.world_x, in.world_y, cell.top_z, topo.base_lowland_z, false,
                        0.0f, nullptr, cell.has_vanilla_effect);
                }
            }
        }
    }

    // Step 5a-2: Initialize per-cell mutable containers & declarative named visual_layers.
    const auto t_tiles = std::chrono::steady_clock::now();
    std::map<std::pair<std::int32_t, std::int32_t>, Object*> mutable_cell_parents;
    if (!mutable_cells.empty() || !config_.visual_layers.empty()) {
        MutableCellMaterials mut_mats{};
        mut_mats.highland_top = scene.highland_top_mat;
        mut_mats.highland_forbidden = config_.enable_native_tile_highlights
            ? scene.highland_forbidden_mat
            : scene.highland_top_mat;
        mut_mats.lowland_road = scene.lowland_road_mat;
        mut_mats.lowland_floor = scene.lowland_floor_mat;
        mut_mats.pit = scene.pit_mat;
        tile_mutator_.Initialize(
            rt, map, root_tf, grid, topo, config_, scene, mut_mats, asset_lib_,
            mutable_cells, verts, tris, &styled_skip_top, &styled_skip_whole);
        mutable_cell_parents = tile_mutator_.CellTransformMap(rt);
    }

    // Step 5b: Generic per-tileKey / per-cell styles, multi-variant surfaces, transparent tiles & decals.
    const TileStylingStats styling_stats = SpawnStyledTilesAndDecals(
        rt, map, root_tf, grid, topo, config_, scene, asset_lib_, verts, tris,
        &flooded_underwater_mrs, mutable_cell_parents.empty() ? nullptr : &mutable_cell_parents);
    hl_count += styling_stats.native_highlights_attached;

    // Step 5c/5d: Topology-driven edge trims & outer world framing (map_decor).
    const EdgeTrimStats edge_stats = SpawnEdgeTrims(
        rt, root_tf, grid, topo, config_, scene, asset_lib_, skip_outer_skirt);
    const WorldFramingStats framing_stats = SpawnWorldFraming(
        rt, root_tf, grid, topo, config_, scene, asset_lib_, skip_outer_skirt);

    // Step 5e: Single-cell dynamic / dissolvable island blocks.
    DynamicTileStats dyn_stats = SpawnDynamicTiles(
        rt, map, root_tf, grid, topo, config_, scene, asset_lib_, verts, tris);
    hl_count += dyn_stats.deployable_blocks;

    // Step 5f-pre: Declarative 3D props & landmarks (before water attachment so opaque props enter underwater depth).
    if (!config_.props.empty()) {
        Object* props_root = CreateGameObject(rt, "__CustomProps", root_tf);
        Object* props_tf = rt.Call(props_root, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
        for (const auto& prop : config_.props) {
            Object* prop_mr = nullptr;
            asset_lib_.SpawnProp(rt, props_tf, prop, scene.host_primary_mat, scene.host_atlas_tex,
                                 config_.albedo_gain, grid, topo, &prop_mr);
            if (prop_mr && prop.material.blend_mode == BlendMode::Opaque) {
                flooded_underwater_mrs.push_back(prop_mr);
            }
        }
    }

    // Step 5f: Special terrain primitives (standalone water system, FlowSand, Ice, empty-effect Portals).
    const SpecialSurfaceStats special_stats = SpawnSpecialSurfaces(
        rt, map, root_tf, grid, topo, config_, scene, asset_lib_, verts, tris,
        &flooded_underwater_mrs, &skip_top_surface,
        &dynamic_water_effects_, &dynamic_water_profiles_,
        &dynamic_anim_clips_, &dynamic_spine_shader_replaced_);
    hl_count += special_stats.deployable_water_tiles;

    // Step 5g: Standalone environment lighting / fog / pollution / sight bridge.
    EnvLightingBridgeStats env_stats = AttachEnvLightingBridge(
        rt, map, root_tf, grid, topo, config_, scene, asset_lib_, &saved_lit_states,
        &dynamic_highlight_cameras_, &dynamic_fog_cameras_, &dynamic_env_profiles_);

    // Step 5g-2: Explicit camera component mounting & camera background color sync.
    CameraComponentStats cam_stats{};
    AttachCameraComponent(rt, config_, asset_lib_, dynamic_camera_plugin_go_, cam_stats);
    ApplyCustomCameraBackground(rt, config_);

    if (env_stats.dynamic_highlight_camera_spawned && env_stats.mode != VisionMode::Pollute) {
        lighting_res.highlight_map_enabled = true;
    }

    // Step 5h: Refresh Tile.m_defaultTransformStatus for any live dynamic-position controllers.
    dyn_stats.transform_anchors_refreshed = RefreshDynamicTransformAnchors(rt, map, grid);
    const auto t_extras = std::chrono::steady_clock::now();

    // Step 6: Tier 1 + Tier 2 Real-Time Shadows & GPU Heightfield Occlusion.
    FinalizeRealtimeShadowsAndOcclusion(
        rt, root_go, grid, topo, config_, heightmap_tex_, lighting_res);
    live_lighting_res_ = lighting_res;
    const auto t_shadows = std::chrono::steady_clock::now();

    // Step 7: Contact AO shadow creases & subtle deployable grid hairlines.
    if (!meshes.contact_ao.Empty()) {
        const auto ao_px = GenerateContactAoEdgeTexture(64);
        Object* ao_tex = CreateRgba32Texture(rt, "__ContactAoTex", 64, 64, ao_px, true, true);
        Object* ao_mat = CreateTransparentOverlayMaterial(rt, ao_tex, Color{1.0f, 1.0f, 1.0f, 1.0f}, 2920);
        spawn_layer("__Terrain_ContactAO", meshes.contact_ao, ao_mat, false, false, false, true);
    }

    if (!meshes.grid_lines.Empty()) {
        const auto grid_px = GenerateGridFrameTexture(64);
        Object* grid_tex = CreateRgba32Texture(rt, "__GridFrameTex", 64, 64, grid_px, true, true);
        Object* grid_mat = CreateTransparentOverlayMaterial(rt, grid_tex, Color{1.0f, 1.0f, 1.0f, 1.0f}, 2930);
        spawn_layer("__Terrain_GridLines", meshes.grid_lines, grid_mat, false, false, false, true);
    }

    const auto t_end = std::chrono::steady_clock::now();
    last_report_.built = true;
    last_report_.build_ms = ms_since(t0, t_end);
    last_report_.stage_grid_ms = ms_since(t0, t_grid);
    last_report_.stage_teardown_ms = ms_since(t_grid, t_teardown);
    last_report_.stage_mesh_ms = ms_since(t_teardown, t_mesh);
    last_report_.stage_harvest_ms = ms_since(t_mesh, t_harvest);
    last_report_.stage_lighting_ms = ms_since(t_harvest, t_lighting);
    last_report_.stage_terrain_ms = ms_since(t_lighting, t_terrain);
    last_report_.stage_tiles_ms = ms_since(t_terrain, t_tiles);
    last_report_.stage_extras_ms = ms_since(t_tiles, t_extras);
    last_report_.stage_shadows_ms = ms_since(t_extras, t_shadows);
    last_report_.width = grid.width;
    last_report_.height = grid.height;
    const auto& asset_stats = asset_lib_.Stats();
    last_report_.total_vertices = verts + asset_stats.spawned_vertices;
    last_report_.total_triangles = tris + asset_stats.spawned_triangles;
    last_report_.mesh_index_format =
        (LastProceduralMeshIndexFormat() == 1) ? "UInt32"
        : ((LastProceduralMeshIndexFormat() == 0) ? "UInt16" : "unknown");
    last_report_.native_highlights_attached = hl_count;
    last_report_.primary_shader = scene.primary_shader_name;
    last_report_.hidden_baked_renderers = scene.hidden_baked_renderers;
    last_report_.realtime_shader_loaded = realtime_shader_loaded;
    last_report_.resolved_shader_bundle = resolved_shader_bundle;
    last_report_.local_lights_uploaded = lighting_res.local_lights_uploaded;
    last_report_.lighting_exposure = lighting_res.exposure;
    last_report_.heightfield_uploaded = lighting_res.heightfield_uploaded;
    last_report_.heightfield_size = lighting_res.heightfield_size;
    last_report_.shadow_casters_upgraded = lighting_res.shadow_casters_upgraded;
    last_report_.qs_shadows = lighting_res.qs_shadows;
    last_report_.qs_shadow_res = lighting_res.qs_shadow_res;
    last_report_.qs_shadow_casc = lighting_res.qs_shadow_casc;
    last_report_.qs_shadow_dist = lighting_res.qs_shadow_dist;
    last_report_.cam_depth_mode = lighting_res.cam_depth_mode;
    last_report_.active_directional_lights = lighting_res.active_directional_lights;
    last_report_.spawned_lights = lighting_res.spawned_lights;
    last_report_.palette_highland_rgb = scene.palette_highland_rgb;
    last_report_.palette_road_rgb = scene.palette_road_rgb;
    last_report_.assets = asset_stats;
    last_report_.styling = styling_stats;
    last_report_.edge_trims = edge_stats;
    last_report_.world_framing = framing_stats;
    last_report_.dynamic_tiles = dyn_stats;
    last_report_.special_surfaces = special_stats;
    last_report_.env_lighting = env_stats;
    last_report_.camera_component = cam_stats;
    last_report_.topology = topo.stats;

    // Step 8: Initialize deterministic 30Hz declarative LevelDirector & arm BattleHookBus gate.
    director_.Initialize(
        config_, &tile_mutator_, &root_go_, &heightmap_tex_,
        &live_lighting_res_, &last_report_.camera_component);
    if (bus_) {
        bus_->SetMapDirectorActive(
            !config_.director.empty() || !config_.visual_layers.empty() || !mutable_cells.empty());
    }
}

nlohmann::json CustomMapSystem::RebuildLive(Runtime& runtime, const nlohmann::json* config_override) {
    if (config_override && config_override->is_object()) {
        config_ = ParseCustomMapConfig(*config_override);
        if (!config_override->contains("enabled")) {
            config_.enabled = true;
        }
    } else {
        config_.enabled = true;
    }
    if (!config_.enabled) {
        DestroyCurrentRoot(&runtime);
        return SerializeStatusJson();
    }
    Object* map = FindLiveMap(runtime);
    if (!map) {
        throw std::runtime_error("Live Map instance not found (battle not running)");
    }
    errors_.clear();
    BuildForMap(runtime, map, true);
    return SerializeStatusJson();
}

nlohmann::json CustomMapSystem::MoveCameraLive(Runtime& runtime,
                                               bool has_offset,
                                               const std::array<float, 3>& offset,
                                               bool has_target_grid,
                                               const std::array<std::int32_t, 2>& target_grid,
                                               float duration,
                                               bool tween) {
    if (auto* cc_cls = runtime.TryFindClass("Torappu.Battle", "CameraController")) {
        if (const auto* get_inst = runtime.TryFindMethod(cc_cls, "get_instance", 0, true)) {
            if (Object* cam_ctrl = runtime.Call(nullptr, get_inst)) {
                bool en = true;
                std::array<void*, 1> ea{&en};
                runtime.Call(cam_ctrl, runtime.FindBoundMethod(MethodId::BehaviourSetEnabled), ea);
            }
        }
    }

    const bool moved = ExecuteCameraMove(
        runtime,
        config_.components.camera,
        last_report_.width,
        last_report_.height,
        has_offset,
        offset,
        has_target_grid,
        target_grid,
        duration,
        tween);

    std::array<float, 3> cam_pos{0.0f, 0.0f, 0.0f};
    if (auto* cam_cls = runtime.TryFindClass("UnityEngine", "Camera", "UnityEngine.CoreModule")) {
        if (const auto* get_main = runtime.TryFindMethod(cam_cls, "get_main", 0, true)) {
            if (Object* main_cam = runtime.Call(nullptr, get_main)) {
                if (Object* tf = runtime.Call(main_cam, "get_transform")) {
                    const Vector3 p = UnboxOr<Vector3>(
                        runtime, runtime.Call(tf, runtime.FindBoundMethod(MethodId::TransformGetPosition)), Vector3{});
                    cam_pos = {p.x, p.y, p.z};
                }
            }
        }
    }

    return nlohmann::json{
        {"moved", moved},
        {"cam_pos", cam_pos},
    };
}

nlohmann::json CustomMapSystem::SerializeStatusJson() const {
    return nlohmann::json{
        {"built", last_report_.built},
        {"build_ms", last_report_.build_ms},
        {"width", last_report_.width},
        {"height", last_report_.height},
        {"total_vertices", last_report_.total_vertices},
        {"total_triangles", last_report_.total_triangles},
        {"mesh_index_format", last_report_.mesh_index_format},
        {"native_highlights_attached", last_report_.native_highlights_attached},
        {"pre_imports_performed", last_report_.pre_imports_performed},
        {"primary_shader", last_report_.primary_shader},
        {"hidden_baked_renderers", last_report_.hidden_baked_renderers},
        {"preserved_bg_renderers", 0},
        {"lighting_renderer", "realtime_pbr"},
        {"realtime_shader_loaded", last_report_.realtime_shader_loaded},
        {"resolved_shader_bundle", last_report_.resolved_shader_bundle},
        {"local_lights_uploaded", last_report_.local_lights_uploaded},
        {"lighting_exposure", last_report_.lighting_exposure},
        {"heightfield_uploaded", last_report_.heightfield_uploaded},
        {"heightfield_size", last_report_.heightfield_size},
        {"shadow_casters_upgraded", last_report_.shadow_casters_upgraded},
        {"qs_shadows", last_report_.qs_shadows},
        {"qs_shadow_res", last_report_.qs_shadow_res},
        {"qs_shadow_casc", last_report_.qs_shadow_casc},
        {"qs_shadow_dist", last_report_.qs_shadow_dist},
        {"cam_depth_mode", last_report_.cam_depth_mode},
        {"active_directional_lights", last_report_.active_directional_lights},
        {"spawned_lights", last_report_.spawned_lights},
        {"palette_highland_rgb", last_report_.palette_highland_rgb},
        {"palette_road_rgb", last_report_.palette_road_rgb},
        {"assets", {
            {"textures_loaded", last_report_.assets.textures_loaded},
            {"texture_cache_hits", last_report_.assets.texture_cache_hits},
            {"meshes_loaded", last_report_.assets.meshes_loaded},
            {"mesh_cache_hits", last_report_.assets.mesh_cache_hits},
            {"bundle_cache_hits", last_report_.assets.bundle_cache_hits},
            {"material_cache_hits", last_report_.assets.material_cache_hits},
            {"cache_hits", last_report_.assets.TotalCacheHits()},
            {"persistent_texture_count", last_report_.assets.persistent_texture_count},
            {"persistent_mesh_count", last_report_.assets.persistent_mesh_count},
            {"cached_bundle_count", last_report_.assets.cached_bundle_count},
            {"cached_material_count", last_report_.assets.cached_material_count},
            {"bundles_loaded", last_report_.assets.bundles_loaded},
            {"tile_pads_spawned", last_report_.assets.tile_pads_spawned},
            {"props_spawned", last_report_.assets.props_spawned},
            {"warnings", last_report_.assets.warnings},
        }},
        {"styling", {
            {"styled_surface_cells", last_report_.styling.styled_surface_cells},
            {"styled_mesh_cells", last_report_.styling.styled_mesh_cells},
            {"decals_spawned", last_report_.styling.decals_spawned},
            {"native_highlights_attached", last_report_.styling.native_highlights_attached},
        }},
        {"edge_trims", {
            {"trim_segments_spawned", last_report_.edge_trims.trim_segments_spawned},
            {"corner_posts_spawned", last_report_.edge_trims.corner_posts_spawned},
        }},
        {"world_framing", {
            {"under_supports_spawned", last_report_.world_framing.under_supports_spawned},
            {"backdrop_pieces_spawned", last_report_.world_framing.backdrop_pieces_spawned},
        }},
        {"dynamic_tiles", {
            {"blocks_spawned", last_report_.dynamic_tiles.blocks_spawned},
            {"deployable_blocks", last_report_.dynamic_tiles.deployable_blocks},
            {"non_deployable_blocks", last_report_.dynamic_tiles.non_deployable_blocks},
            {"styled_blocks", last_report_.dynamic_tiles.styled_blocks},
            {"transform_anchors_refreshed", last_report_.dynamic_tiles.transform_anchors_refreshed},
        }},
        {"special_surfaces", {
            {"water_cells", last_report_.special_surfaces.water_cells},
            {"deployable_water_tiles", last_report_.special_surfaces.deployable_water_tiles},
            {"water_effect_rebound", last_report_.special_surfaces.water_effect_rebound},
            {"used_host_water_mat", false},
            {"water_sorting_applied", last_report_.special_surfaces.water_sorting_applied},
            {"dynamic_water_effects_attached", last_report_.special_surfaces.dynamic_water_effects_attached},
            {"spine_intersect_effects_attached", last_report_.special_surfaces.spine_intersect_effects_attached},
            {"dynamic_tide_rigs_attached", last_report_.special_surfaces.dynamic_tide_rigs_attached},
            {"live_spine_animators_refreshed", last_report_.special_surfaces.live_spine_animators_refreshed},
            {"native_water_materials_loaded", last_report_.special_surfaces.native_water_materials_loaded},
            {"extra_water_layers", last_report_.special_surfaces.extra_water_layers},
            {"mirror_planes_spawned", last_report_.special_surfaces.mirror_planes_spawned},
            {"companion_effects_rebound", 0},
            {"flow_sand_cells", last_report_.special_surfaces.flow_sand_cells},
            {"ice_cells", last_report_.special_surfaces.ice_cells},
            {"grass_cells", last_report_.special_surfaces.grass_cells},
            {"reed_cells", last_report_.special_surfaces.reed_cells},
            {"portal_markers", last_report_.special_surfaces.portal_markers},
            {"skipped_vanilla_effect_cells", last_report_.special_surfaces.skipped_vanilla_effect_cells},
        }},
        {"env_lighting", {
            {"active", last_report_.env_lighting.active},
            {"mode", VisionModeName(last_report_.env_lighting.mode)},
            {"carrier_graphics_created", last_report_.env_lighting.carrier_graphics_created},
            {"highlight_children_attached", last_report_.env_lighting.highlight_children_attached},
            {"states_restored", last_report_.env_lighting.states_restored},
            {"cloned_from_host_template", false},
            {"shadow_camera_disabled", last_report_.env_lighting.shadow_camera_disabled},
            {"dynamic_highlight_camera_spawned", last_report_.env_lighting.dynamic_highlight_camera_spawned},
            {"dynamic_fog_camera_spawned", last_report_.env_lighting.dynamic_fog_camera_spawned},
            {"draggable_camera_attached",
             last_report_.camera_component.attached &&
             last_report_.camera_component.type == CameraComponentType::Draggable},
            {"draggable_camera_spawned",
             last_report_.camera_component.spawned &&
             last_report_.camera_component.type == CameraComponentType::Draggable},
            {"target_layer", last_report_.env_lighting.target_layer},
            {"preserved_fog_renderers", 0},
            {"preserved_foliage_renderers", 0},
            {"preserved_animated_renderers", 0},
        }},
        {"components", {
            {"camera", {
                {"type", CameraComponentTypeName(last_report_.camera_component.type)},
                {"attached", last_report_.camera_component.attached},
                {"spawned", last_report_.camera_component.spawned},
                {"moves_executed", last_report_.camera_component.moves_executed},
                {"shakes_executed", last_report_.camera_component.shakes_executed},
            }},
            {"vision", {
                {"mode", VisionModeName(last_report_.env_lighting.mode)},
                {"active", last_report_.env_lighting.active},
                {"dynamic_highlight_camera_spawned", last_report_.env_lighting.dynamic_highlight_camera_spawned},
                {"dynamic_fog_camera_spawned", last_report_.env_lighting.dynamic_fog_camera_spawned},
            }},
        }},
        {"tile_mutator", {
            {"mutable_cells_initialized", tile_mutator_.Stats().mutable_cells_initialized},
            {"visual_layers_initialized", tile_mutator_.Stats().visual_layers_initialized},
            {"tile_state_changes", tile_mutator_.Stats().tile_state_changes},
            {"tile_type_mutations", tile_mutator_.Stats().tile_type_mutations},
            {"visual_layer_toggles", tile_mutator_.Stats().visual_layer_toggles},
            {"heightfield_refreshes", tile_mutator_.Stats().heightfield_refreshes},
        }},
        {"director", director_.SerializeTelemetryJson()},
        {"topology", {
            {"total_cells", last_report_.topology.total_cells},
            {"void_cells", last_report_.topology.void_cells},
            {"carved_outer_forbidden", last_report_.topology.carved_outer_forbidden},
            {"lowland_cells", last_report_.topology.lowland_cells},
            {"highland_cells", last_report_.topology.highland_cells},
            {"pit_cells", last_report_.topology.pit_cells},
            {"dynamic_block_cells", last_report_.topology.dynamic_block_cells},
            {"water_cells", last_report_.topology.water_cells},
            {"special_surface_cells", last_report_.topology.special_surface_cells},
            {"exposed_highland_edges", last_report_.topology.exposed_highland_edges},
            {"outer_skirt_edges", last_report_.topology.outer_skirt_edges},
            {"ao_edges", last_report_.topology.ao_edges},
            {"ao_corners", last_report_.topology.ao_corners},
        }},
        {"config", SerializeCustomMapConfig(config_)},
        {"stage_timings_ms", {
            {"grid", last_report_.stage_grid_ms},
            {"teardown", last_report_.stage_teardown_ms},
            {"mesh", last_report_.stage_mesh_ms},
            {"harvest", last_report_.stage_harvest_ms},
            {"lighting", last_report_.stage_lighting_ms},
            {"terrain", last_report_.stage_terrain_ms},
            {"tiles", last_report_.stage_tiles_ms},
            {"extras", last_report_.stage_extras_ms},
            {"shadows", last_report_.stage_shadows_ms},
        }},
        {"errors", errors_},
    };
}

}  // namespace ark::engine::custom_map
