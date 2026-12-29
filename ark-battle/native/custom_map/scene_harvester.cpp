#include "scene_harvester.h"

#include "custom_map_util.h"
#include "map_geometry.h"
#include "unity_graphics.h"
#include "../il2cpp_helpers.h"
#include "../native_bindings.h"

#include <algorithm>
#include <array>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace ark::engine::custom_map {
namespace {

using il2cpp::Object;
using il2cpp::Runtime;
using native::Color;
using native::MethodId;

template <std::size_t N>
bool ContainsAnyKeyword(std::string_view hay, const std::array<std::string_view, N>& needles) noexcept {
    for (std::string_view n : needles) {
        if (hay.find(n) != std::string_view::npos) return true;
    }
    return false;
}

constexpr std::array<std::string_view, 2> kSurfaceIncludeShaders = {"Standard", "Toon"};
constexpr std::array<std::string_view, 4> kSurfaceExcludeShaders = {"Water", "Fog", "Particle", "Decal"};

template <typename MakeProceduralFn>
Object* ResolveSurfaceMaterial(Runtime& rt,
                               MapAssetLibrary& assets,
                               std::string_view label,
                               Object* host_mat,
                               const SurfaceSpec& spec,
                               MakeProceduralFn&& make_procedural_px,
                               int procedural_size,
                               float albedo_gain) {
    Object* fallback_tex = nullptr;
    if (!spec.HasExplicitSource()) {
        const auto procedural_px = make_procedural_px();
        if (!procedural_px.empty()) {
            fallback_tex = CreateRgba32Texture(rt, label, procedural_size, procedural_size,
                                               procedural_px, false, false);
        }
    }
    Object* mat = assets.BuildSurfaceMaterial(rt, label, host_mat, spec, fallback_tex, albedo_gain);
    if (!mat) {
        const auto procedural_px = make_procedural_px();
        if (!procedural_px.empty()) {
            fallback_tex = CreateRgba32Texture(rt, label, procedural_size, procedural_size,
                                               procedural_px, false, false);
            mat = CloneSceneShaderMaterial(rt, host_mat, fallback_tex,
                                           Color{albedo_gain, albedo_gain, albedo_gain, 1.0f},
                                           {}, assets.RealtimeLightsShader());
        }
    }
    return mat;
}

void DisableHostWaterEffect(Runtime& rt, Object* water_effect) {
    if (!water_effect) return;
    auto* we_cls = rt.GetObjectClass(water_effect);
    if (rt.HasField(we_cls, "_waterMeshList")) {
        if (Object* wlist = rt.GetFieldValue(water_effect, "_waterMeshList")) {
            const auto cnt = UnboxOr<std::int32_t>(rt, rt.Call(wlist, "get_Count"), 0);
            const auto* set_en = rt.FindBoundMethod(MethodId::RendererSetEnabled);
            for (std::int32_t i = 0; i < cnt; ++i) {
                std::int32_t idx = i;
                std::array<void*, 1> ia{&idx};
                if (Object* wmr = rt.Call(wlist, "get_Item", ia)) {
                    bool dis = false;
                    std::array<void*, 1> da{&dis};
                    rt.Call(wmr, set_en, da);
                }
            }
        }
    }
    if (const auto* on_finish = rt.TryFindMethod(water_effect, "OnFinish", 0)) {
        rt.Call(water_effect, on_finish);
    }
    bool dis = false;
    std::array<void*, 1> da{&dis};
    rt.Call(water_effect, rt.FindBoundMethod(MethodId::BehaviourSetEnabled), da);
}

}  // namespace

HarvestedScene HarvestAndPrepareScene(Runtime& rt,
                                      Object* map,
                                      const CustomMapConfig& cfg,
                                      MapAssetLibrary& assets) {
    HarvestedScene out;
    if (!map) return out;

    Object* graphic_container = nullptr;
    if (rt.HasField(rt.GetObjectClass(map), "_graphicContainer")) {
        graphic_container = rt.GetFieldValue(map, "_graphicContainer");
    }

    // Pass 0: Shut down any host stage HGSceneWaterEffect (so neutral host ocean/canal CommandBuffers
    // never bleed into standalone custom maps) and locate any host ShadowCamera.
    {
        std::vector<Object*> env_roots;
        auto add_root = [&](Object* go) {
            if (go && std::find(env_roots.begin(), env_roots.end(), go) == env_roots.end()) {
                env_roots.push_back(go);
            }
        };
        if (graphic_container) add_root(rt.Call(graphic_container, "get_gameObject"));
        if (Object* map_tf = rt.Call(map, "get_transform")) {
            if (Object* rtf = GetRootTransform(rt, map_tf)) add_root(rt.Call(rtf, "get_gameObject"));
        }
        if (Object* bc = GetBattleController(rt)) add_root(rt.Call(bc, "get_gameObject"));

        const auto* get_comps = rt.FindBoundMethod(MethodId::GameObjectGetComponentsInChildren);
        auto find_first_comp = [&](const char* ns, const char* cls_name) -> Object* {
            auto* cls = rt.TryFindClass(ns, cls_name);
            if (!cls) return nullptr;
            Object* sys_t = rt.ClassTypeObject(cls);
            bool inc = true;
            std::array<void*, 2> ca{sys_t, &inc};
            for (Object* rgo : env_roots) {
                Object* arr = rt.Call(rgo, get_comps, ca);
                if (arr && rt.ArrayLength(arr) > 0) {
                    if (Object* c = rt.ArrayGetValue(arr, 0)) return c;
                }
            }
            return nullptr;
        };

        out.shadow_camera = find_first_comp("Torappu.Rendering", "ShadowCamera");
        if (cfg.hide_baked_scene) {
            if (Object* host_we = find_first_comp("Torappu.Rendering", "HGSceneWaterEffect")) {
                DisableHostWaterEffect(rt, host_we);
            }
        }
    }

    Object* primary_src = nullptr;
    Object* primary_atlas_tex = nullptr;
    int primary_count = 0;
    std::unordered_map<std::string, int> tex_counts;
    std::unordered_map<std::string, Object*> tex_mats;

    const auto* get_comps = rt.FindBoundMethod(MethodId::GameObjectGetComponentsInChildren);
    const auto* get_enabled = rt.FindBoundMethod(MethodId::RendererGetEnabled);
    const auto* set_enabled = rt.FindBoundMethod(MethodId::RendererSetEnabled);

    if (graphic_container) {
        Object* gc_go = rt.Call(graphic_container, "get_gameObject");
        auto* mr_cls = rt.TryFindClass("UnityEngine", "MeshRenderer", "UnityEngine.CoreModule");
        if (gc_go && mr_cls) {
            Object* mr_type = rt.ClassTypeObject(mr_cls);
            bool include_inactive = true;
            std::array<void*, 2> args{mr_type, &include_inactive};
            if (Object* mrs = rt.Call(gc_go, get_comps, args)) {
                const std::size_t n = rt.ArrayLength(mrs);
                out.scanned_renderers = static_cast<std::int32_t>(n);
                const auto* get_mat = rt.FindBoundMethod(MethodId::RendererGetSharedMaterial);
                const auto* get_sh = rt.FindBoundMethod(MethodId::MaterialGetShader);
                const auto* get_tex = rt.FindBoundMethod(MethodId::MaterialGetMainTexture);
                const auto* get_rq = rt.FindBoundMethod(MethodId::MaterialGetRenderQueue);
                const auto* has_prop = rt.FindBoundMethod(MethodId::MaterialHasPropertyByName);
                const auto* get_flt = rt.FindBoundMethod(MethodId::MaterialGetFloatByName);

                auto get_mat_float = [&](Object* m, const char* prop_name, float def_val) -> float {
                    Object* p = rt.NewString(prop_name);
                    std::array<void*, 1> ha{p};
                    if (UnboxOr<bool>(rt, rt.Call(m, has_prop, ha), false)) {
                        return UnboxOr<float>(rt, rt.Call(m, get_flt, ha), def_val);
                    }
                    return def_val;
                };

                // Pass A: Identify host primary opaque shader & atlas texture (fallback for unstyled maps).
                for (std::size_t i = 0; i < n; ++i) {
                    Object* mr = rt.ArrayGetValue(mrs, i);
                    if (!mr) continue;
                    Object* mat = rt.Call(mr, get_mat);
                    if (!mat) continue;

                    const std::string sh_name = UnityObjectName(rt, rt.Call(mat, get_sh));
                    const std::int32_t rq = UnboxOr<std::int32_t>(rt, rt.Call(mat, get_rq), 3000);
                    const bool is_surface =
                        ContainsAnyKeyword(sh_name, kSurfaceIncludeShaders) &&
                        !ContainsAnyKeyword(sh_name, kSurfaceExcludeShaders);
                    if (!is_surface || rq > 2450) continue;

                    const float mode_val = get_mat_float(mat, "_Mode", 0.0f);
                    const float zwrite_val = get_mat_float(mat, "_ZWrite", 1.0f);
                    const float dst_blend = get_mat_float(mat, "_DstBlend", 0.0f);
                    if (mode_val >= 1.5f || zwrite_val < 0.5f || dst_blend > 0.5f) continue;

                    Object* main_tex = rt.Call(mat, get_tex);
                    if (!main_tex) continue;
                    const std::string tname = ToLowerAscii(UnityObjectName(rt, main_tex));
                    if (tname.empty()) continue;

                    if (tex_mats.find(tname) == tex_mats.end()) {
                        ++out.harvested_opaque_mats;
                        tex_mats[tname] = mat;
                    }
                    Object* mr_go = rt.Call(mr, "get_gameObject");
                    const std::string go_name = ToLowerAscii(UnityObjectName(rt, mr_go));
                    const bool is_pure_opaque = (rq <= 2100 && mode_val < 0.5f);
                    const bool is_waving = (sh_name.find("Waving") != std::string::npos);
                    const bool in_playground = (go_name.find("playground") != std::string::npos);
                    const int weight = (is_pure_opaque ? 4 : 1) * (is_waving ? 1 : 10) * (in_playground ? 3 : 1);
                    tex_counts[tname] += weight;
                    if (tex_counts[tname] > primary_count) {
                        primary_count = tex_counts[tname];
                        primary_src = mat;
                        primary_atlas_tex = main_tex;
                        out.primary_shader_name = sh_name;
                    }
                }

                // Pass B: Hide all baked MeshRenderers on the neutral donor stage.
                if (cfg.hide_baked_scene) {
                    for (std::size_t i = 0; i < n; ++i) {
                        Object* mr = rt.ArrayGetValue(mrs, i);
                        if (!mr || !UnboxOr<bool>(rt, rt.Call(mr, get_enabled), false)) continue;
                        bool dis = false;
                        std::array<void*, 1> d_args{&dis};
                        rt.Call(mr, set_enabled, d_args);
                        ++out.hidden_baked_renderers;
                    }
                }
            }
        }

        // Hide baked ParticleSystemRenderers under _graphicContainer.
        if (cfg.hide_baked_scene && gc_go) {
            if (auto* psr_cls = rt.TryFindClass("UnityEngine", "ParticleSystemRenderer", "UnityEngine.ParticleSystemModule")) {
                Object* psr_type = rt.ClassTypeObject(psr_cls);
                bool include_inactive = true;
                std::array<void*, 2> args{psr_type, &include_inactive};
                if (Object* psrs = rt.Call(gc_go, get_comps, args)) {
                    const std::size_t pn = rt.ArrayLength(psrs);
                    for (std::size_t i = 0; i < pn; ++i) {
                        Object* psr = rt.ArrayGetValue(psrs, i);
                        if (!psr || !UnboxOr<bool>(rt, rt.Call(psr, get_enabled), false)) continue;
                        bool dis = false;
                        std::array<void*, 1> d_args{&dis};
                        rt.Call(psr, set_enabled, d_args);
                    }
                }
            }
        }

        // Clear donor stage MapGraphic._effectSettings (cameraEffect & mapEffects) BEFORE
        // BattleController._InitCameraAndMapEffects runs (post-Map.Init), so donor host
        // screen-space overlays (e.g. 1-7's screen_com_fire_01) and baked map VFX never
        // spawn onto standalone custom maps.
        if (cfg.hide_baked_scene) {
            auto* map_cls = rt.GetObjectClass(map);
            Object* map_graphic = nullptr;
            if (rt.HasField(map_cls, "_graphic")) {
                map_graphic = rt.GetFieldValue(map, "_graphic");
            }
            if (map_graphic) {
                auto* mg_cls = rt.GetObjectClass(map_graphic);
                Object* effect_settings = nullptr;
                if (rt.HasField(mg_cls, "_effectSettings")) {
                    effect_settings = rt.GetFieldValue(map_graphic, "_effectSettings");
                }
                if (effect_settings) {
                    auto* es_cls = rt.GetObjectClass(effect_settings);
                    if (rt.HasField(es_cls, "cameraEffect")) {
                        SetStr(rt, effect_settings, "cameraEffect", "");
                    }
                    if (rt.HasField(es_cls, "mapEffects")) {
                        SetRef(rt, effect_settings, "mapEffects", nullptr);
                    }
                }
            }
        }

        // Belt-and-suspenders guard for live hot-rebuilds after _InitCameraAndMapEffects has run:
        // hide any host stage screen-space weather/fire overlays already attached under Camera.main.
        if (cfg.hide_baked_scene) {
            auto* cam_cls = rt.TryFindClass("UnityEngine", "Camera", "UnityEngine.CoreModule");
            auto* r_cls = rt.TryFindClass("UnityEngine", "Renderer", "UnityEngine.CoreModule");
            if (cam_cls && r_cls) {
                if (Object* cam = rt.CallStatic(cam_cls, "get_main")) {
                    if (Object* cam_go = rt.Call(cam, "get_gameObject")) {
                        Object* r_type = rt.ClassTypeObject(r_cls);
                        bool inc_inact = false;
                        std::array<void*, 2> ra{r_type, &inc_inact};
                        if (Object* rarr = rt.Call(cam_go, get_comps, ra)) {
                            const auto* get_par = rt.FindBoundMethod(MethodId::TransformGetParent);
                            const std::size_t rn = rt.ArrayLength(rarr);
                            for (std::size_t i = 0; i < rn; ++i) {
                                Object* r = rt.ArrayGetValue(rarr, i);
                                if (!r || !UnboxOr<bool>(rt, rt.Call(r, get_enabled), false)) continue;
                                Object* cur = rt.Call(r, "get_transform");
                                bool is_screen_fx = false;
                                for (int d = 0; d < 8 && cur; ++d) {
                                    Object* cgo = rt.Call(cur, "get_gameObject");
                                    if (ToLowerAscii(UnityObjectName(rt, cgo)).rfind("screen_", 0) == 0) {
                                        is_screen_fx = true;
                                        break;
                                    }
                                    cur = rt.Call(cur, get_par);
                                }
                                if (is_screen_fx) {
                                    bool dis = false;
                                    std::array<void*, 1> da{&dis};
                                    rt.Call(r, set_enabled, da);
                                    ++out.hidden_baked_renderers;
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // Pass C: Lazily extract palette ONLY when at least one base surface lacks an explicit texture/material.
    const SurfaceSpec& eff_pit_spec = cfg.surfaces.pit.HasExplicitSource()
        ? cfg.surfaces.pit
        : (cfg.surfaces.highland_cliff.HasExplicitSource() ? cfg.surfaces.highland_cliff : cfg.surfaces.pit);
    const bool need_procedural_palette =
        !cfg.surfaces.highland_top.HasExplicitSource() ||
        !cfg.surfaces.highland_forbidden.HasExplicitSource() ||
        !cfg.surfaces.highland_cliff.HasExplicitSource() ||
        !cfg.surfaces.lowland_road.HasExplicitSource() ||
        !cfg.surfaces.lowland_floor.HasExplicitSource() ||
        !cfg.surfaces.outer_skirt.HasExplicitSource() ||
        !eff_pit_spec.HasExplicitSource();

    ScenePalette pal;
    if (need_procedural_palette && primary_atlas_tex) {
        static std::unordered_map<std::string, ScenePalette> s_palette_cache;
        const std::string atlas_key = ToLowerAscii(UnityObjectName(rt, primary_atlas_tex));
        if (!atlas_key.empty()) {
            if (const auto pit = s_palette_cache.find(atlas_key); pit != s_palette_cache.end()) {
                pal = pit->second;
                out.palette_sampled_from_scene = true;
            } else {
                const auto sampled = SampleTextureViaGpu(rt, primary_atlas_tex, 32);
                if (!sampled.empty()) {
                    pal = ExtractScenePalette(sampled);
                    s_palette_cache.emplace(atlas_key, pal);
                    out.palette_sampled_from_scene = true;
                }
            }
        } else {
            const auto sampled = SampleTextureViaGpu(rt, primary_atlas_tex, 32);
            if (!sampled.empty()) {
                pal = ExtractScenePalette(sampled);
                out.palette_sampled_from_scene = true;
            }
        }
    }
    out.host_primary_mat = primary_src;
    out.host_atlas_tex = primary_atlas_tex;
    out.palette_highland_rgb = pal.highland_top;
    out.palette_road_rgb = pal.lowland_road;

    constexpr int kTexSize = 256;
    const std::array<float, 3> pit_base{
        (std::max)(0.34f, pal.highland_cliff[0] * 0.78f),
        (std::max)(0.35f, pal.highland_cliff[1] * 0.78f),
        (std::max)(0.38f, pal.highland_cliff[2] * 0.80f),
    };
    const std::array<float, 3> pit_accent{
        (std::max)(0.26f, pal.highland_cliff[0] * 0.58f),
        (std::max)(0.27f, pal.highland_cliff[1] * 0.58f),
        (std::max)(0.30f, pal.highland_cliff[2] * 0.60f),
    };

    out.highland_top_mat = ResolveSurfaceMaterial(
        rt, assets, "__Surf_HighlandTop", primary_src, cfg.surfaces.highland_top,
        [&]() { return GenerateHighlandStoneTexture(kTexSize, pal.highland_top, pal.accent, true); },
        kTexSize, cfg.albedo_gain);
    out.highland_forbidden_mat = ResolveSurfaceMaterial(
        rt, assets, "__Surf_HighlandForbidden", primary_src, cfg.surfaces.highland_forbidden,
        [&]() { return GenerateHighlandStoneTexture(kTexSize, pal.highland_forbidden, pal.accent, false); },
        kTexSize, cfg.albedo_gain);
    out.highland_cliff_mat = ResolveSurfaceMaterial(
        rt, assets, "__Surf_HighlandCliff", primary_src, cfg.surfaces.highland_cliff,
        [&]() { return GenerateCliffMasonryTexture(kTexSize, pal.highland_cliff, pal.accent); },
        kTexSize, cfg.albedo_gain);
    out.lowland_road_mat = ResolveSurfaceMaterial(
        rt, assets, "__Surf_LowlandRoad", primary_src, cfg.surfaces.lowland_road,
        [&]() { return GenerateLowlandPavementTexture(kTexSize, pal.lowland_road, true); },
        kTexSize, cfg.albedo_gain);
    out.lowland_floor_mat = ResolveSurfaceMaterial(
        rt, assets, "__Surf_LowlandFloor", primary_src, cfg.surfaces.lowland_floor,
        [&]() { return GenerateLowlandPavementTexture(kTexSize, pal.lowland_floor, false); },
        kTexSize, cfg.albedo_gain);
    out.outer_skirt_mat = ResolveSurfaceMaterial(
        rt, assets, "__Surf_OuterSkirt", primary_src, cfg.surfaces.outer_skirt,
        [&]() { return GenerateCliffMasonryTexture(kTexSize, pal.outer_skirt, pal.highland_cliff); },
        kTexSize, cfg.albedo_gain);
    out.pit_mat = ResolveSurfaceMaterial(
        rt, assets, "__Surf_Pit", primary_src, eff_pit_spec,
        [&]() { return GenerateCliffMasonryTexture(kTexSize, pit_base, pit_accent); },
        kTexSize, cfg.albedo_gain);

    // Zero-Shell empty_scene has zero baked scene renderers (`primary_src == nullptr`):
    // bind `host_primary_mat` to the already-tracked RealtimePbr surface material so
    // downstream procedural/special surfaces (ice, flowsand, fallback pads) inherit PBR cleanly.
    if (!out.host_primary_mat && out.highland_top_mat) {
        out.host_primary_mat = out.highland_top_mat;
        if (out.primary_shader_name.empty()) {
            out.primary_shader_name = UnityObjectName(
                rt, rt.Call(out.highland_top_mat, rt.FindBoundMethod(MethodId::MaterialGetShader)));
        }
    }

    return out;
}

}  // namespace ark::engine::custom_map
