#include "water_renderer.h"

#include "custom_map_util.h"
#include "unity_graphics.h"
#include "../il2cpp_helpers.h"
#include "../native_bindings.h"
#include "../unity_helpers.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <initializer_list>
#include <string>
#include <vector>

namespace ark::engine::custom_map {
namespace {

using il2cpp::Object;
using il2cpp::Runtime;
using native::Color;
using native::Color32;
using native::MethodId;
using native::Vector3;

Object* FindShaderByNames(Runtime& rt, std::initializer_list<const char*> names) {
    const auto* find_sh = rt.FindBoundMethod(MethodId::ShaderFind);
    for (const char* nm : names) {
        Object* s = rt.NewString(nm);
        std::array<void*, 1> args{s};
        if (Object* sh = rt.Call(nullptr, find_sh, args)) return sh;
    }
    return nullptr;
}

template <typename T>
void SetFieldIfPresent(Runtime& rt, Object* obj, const char* fname, const T& val) {
    if (obj && rt.HasField(rt.GetObjectClass(obj), fname)) {
        rt.SetField<T>(obj, fname, val);
    }
}

void SetRefIfPresent(Runtime& rt, Object* obj, const char* fname, Object* val) {
    if (obj && rt.HasField(rt.GetObjectClass(obj), fname)) {
        SetRef(rt, obj, fname, val);
    }
}

// Seamless tileable fine high-frequency micro-ripple wavefield -> paired PBR ripple albedo + normal map.
void MakeStandaloneWaterTextures(int size, std::array<float, 3> base_rgb, float base_alpha,
                                 std::vector<Color32>& out_albedo,
                                 std::vector<Color32>& out_normal) {
    constexpr float kTwoPi = 6.28318530718f;
    const int s = (std::max)(32, size);
    out_albedo.resize(static_cast<std::size_t>(s * s));
    out_normal.resize(static_cast<std::size_t>(s * s));

    struct WaveOctave {
        float fu;
        float fv;
        float amp;
        float phase;
    };
    static constexpr WaveOctave kOctaves[] = {
        {3.0f,  2.0f, 0.24f, 0.40f},
        {2.0f, -5.0f, 0.20f, 1.70f},
        {-5.0f, 3.0f, 0.17f, 2.95f},
        {7.0f,  4.0f, 0.13f, 0.85f},
        {-8.0f, -3.0f, 0.10f, 4.10f},
        {11.0f, -6.0f, 0.08f, 2.15f},
    };

    for (int y = 0; y < s; ++y) {
        const float v = static_cast<float>(y) / static_cast<float>(s);
        for (int x = 0; x < s; ++x) {
            const float u = static_cast<float>(x) / static_cast<float>(s);
            float h = 0.0f;
            float dh_du = 0.0f;
            float dh_dv = 0.0f;
            for (const auto& w : kOctaves) {
                const float arg = kTwoPi * (w.fu * u + w.fv * v) + w.phase;
                const float sn = std::sin(arg);
                const float cs = std::cos(arg);
                h += w.amp * sn;
                dh_du += w.amp * w.fu * cs;
                dh_dv += w.amp * w.fv * cs;
            }

            const float h01 = (std::max)(0.0f, (std::min)(1.0f, h * 0.5f + 0.5f));
            const float shimmer = std::pow(h01, 2.6f);
            const float lum_mul = 0.94f + 0.10f * h01 + 0.05f * shimmer;
            const float r = (std::min)(1.0f, base_rgb[0] * lum_mul);
            const float g = (std::min)(1.0f, base_rgb[1] * lum_mul);
            const float b = (std::min)(1.0f, base_rgb[2] * lum_mul);
            const float a = (std::max)(0.12f, (std::min)(0.98f, base_alpha * (0.96f + 0.08f * h01)));
            out_albedo[static_cast<std::size_t>(y * s + x)] = MakeRgba(r, g, b, a);

            const float slope_scale = 0.055f;
            float nx = -dh_du * slope_scale;
            float ny = -dh_dv * slope_scale;
            float nz = 1.0f;
            const float inv_len = 1.0f / std::sqrt(nx * nx + ny * ny + nz * nz);
            nx *= inv_len;
            ny *= inv_len;
            nz *= inv_len;
            out_normal[static_cast<std::size_t>(y * s + x)] =
                MakeRgba(nx * 0.5f + 0.5f, ny * 0.5f + 0.5f, nz * 0.5f + 0.5f, 1.0f);
        }
    }
}

Object* FindReflectReplacementShader(Runtime& rt, MapAssetLibrary& assets) {
    if (Object* sh = FindShaderByNames(rt, {
            "Hidden/Torappu/Scene/Reflect/ReflectReplacement",
            "Hidden/Torappu/Scene/Reflect/ReflectReplacementDirectional"})) {
        return sh;
    }
    const auto* load_res = rt.FindBoundMethod(MethodId::LoadResource);
    for (const char* prof_res : {
             "arts/maps/watereffectprofile/we_mirrorlakered_weprofiles",
             "arts/maps/watereffectprofile/we_courtyard_test_weprofiles"}) {
        try {
            Object* lp = rt.NewString(prof_res);
            std::array<void*, 1> ra{lp};
            if (Object* prof = rt.Call(nullptr, load_res, ra)) {
                if (rt.HasField(rt.GetObjectClass(prof), "reflectionReplaceShader")) {
                    if (Object* rsh = rt.GetFieldValue(prof, "reflectionReplaceShader")) {
                        return rsh;
                    }
                }
            }
        } catch (const std::exception&) {}
    }
    if (Object* sh = FindShaderByNames(rt, {
            "Hidden/Torappu/Scene/Reflect/ReflectReplacement",
            "Hidden/Torappu/Scene/Reflect/ReflectReplacementDirectional"})) {
        return sh;
    }
    const auto prof_ab = assets.FindStreamingAbFile(rt, "arts/maps", "watereffectprofile", ".ab");
    if (!prof_ab.empty()) {
        if (Object* ab = assets.LoadBundle(rt, PathToUtf8(prof_ab), true)) {
            auto* sh_cls = rt.TryFindClass("UnityEngine", "Shader", "UnityEngine.CoreModule");
            if (Object* all_arr = rt.Call(ab, rt.FindBoundMethod(MethodId::AssetBundleLoadAllAssets))) {
                const std::size_t len = rt.ArrayLength(all_arr);
                Object* fallback_sh = nullptr;
                for (std::size_t i = 0; i < len; ++i) {
                    Object* obj = rt.ArrayGetValue(all_arr, i);
                    if (!obj || (sh_cls && !rt.IsInstance(obj, sh_cls))) continue;
                    const std::string nm = UnityObjectName(rt, obj);
                    if (nm == "Hidden/Torappu/Scene/Reflect/ReflectReplacement") return obj;
                    if (nm.find("ReflectReplacement") != std::string::npos) fallback_sh = obj;
                }
                if (fallback_sh) return fallback_sh;
            }
        }
    }
    return nullptr;
}

// Upgrades m_depthRT on dynamic standalone water effects from RenderTextureFormat.Shadowmap (3)
// to 24-bit RenderTextureFormat.Depth (1) so non-comparison Texture2D.Sample on `_HGWaterDepthTex`
// receives genuine per-pixel basin depth under WineD3D/DX11.
void UpgradeDynamicWaterDepthRt(Runtime& rt, Object* we) {
    if (!we) return;
    auto* we_cls = rt.GetObjectClass(we);
    if (!rt.HasField(we_cls, "m_depthRT") || !rt.HasField(we_cls, "m_depthCB") ||
        !rt.HasField(we_cls, "m_depthMat") || !rt.HasField(we_cls, "_underwaterOpaqueList")) {
        return;
    }
    Object* old_rt = rt.GetFieldValue(we, "m_depthRT");
    Object* cb = rt.GetFieldValue(we, "m_depthCB");
    Object* dmat = rt.GetFieldValue(we, "m_depthMat");
    Object* ulist = rt.GetFieldValue(we, "_underwaterOpaqueList");
    if (!old_rt || !cb || !dmat || !ulist) return;

    const auto* get_fmt = rt.TryFindMethod(old_rt, "get_format", 0);
    if (!get_fmt) return;
    const std::int32_t fmt = UnboxOr<std::int32_t>(rt, rt.Call(old_rt, get_fmt), -1);
    constexpr std::int32_t kFormatDepth = 1;
    constexpr std::int32_t kFormatShadowmap = 3;
    if (fmt != kFormatShadowmap) return;

    std::int32_t req_fmt = kFormatDepth;
    std::array<void*, 1> supp_args{&req_fmt};
    if (!UnboxOr<bool>(rt, rt.Call(nullptr, rt.FindBoundMethod(MethodId::SystemInfoSupportsRtFormat), supp_args), false)) {
        return;
    }

    const std::int32_t w = UnboxOr<std::int32_t>(rt, rt.Call(old_rt, rt.FindBoundMethod(MethodId::TextureGetWidth)), 0);
    const std::int32_t h = UnboxOr<std::int32_t>(rt, rt.Call(old_rt, rt.FindBoundMethod(MethodId::TextureGetHeight)), 0);
    if (w <= 0 || h <= 0) return;

    auto* rt_cls = rt.TryFindClass("UnityEngine", "RenderTexture", "UnityEngine.CoreModule");
    if (!rt_cls) return;
    Object* new_rt = rt.New(rt_cls, false);
    std::int32_t w_arg = w, h_arg = h, depth_bits = 24, fmt_arg = kFormatDepth;
    std::array<void*, 4> ctor_args{&w_arg, &h_arg, &depth_bits, &fmt_arg};
    rt.Call(new_rt, rt.FindBoundMethod(MethodId::RenderTextureCtorWHDF), ctor_args);
    if (const auto* set_name = rt.TryFindMethod(new_rt, "set_name", 1)) {
        Object* nm = rt.NewString("__ArkCustomDepthRT");
        std::array<void*, 1> na{nm};
        rt.Call(new_rt, set_name, na);
    }
    if (const auto* create_m = rt.TryFindMethod(new_rt, "Create", 0)) {
        rt.Call(new_rt, create_m);
    }

    std::array<void*, 1> rti_in{new_rt};
    Object* boxed_rti = rt.Call(nullptr, rt.FindBoundMethod(MethodId::RenderTargetIdFromTexture), rti_in);
    if (!boxed_rti) {
        if (const auto* rel_m = rt.TryFindMethod(new_rt, "Release", 0)) {
            rt.Call(new_rt, rel_m);
        }
        return;
    }
    void* rti_ptr = rt.Unbox(boxed_rti);

    rt.Call(cb, "Clear");
    {
        std::array<void*, 1> a{rti_ptr};
        rt.Call(cb, rt.FindBoundMethod(MethodId::CommandBufferSetRenderTarget), a);
    }
    {
        bool clear_depth = true;
        bool clear_color = false;
        Color black{0.0f, 0.0f, 0.0f, 1.0f};
        std::array<void*, 3> a{&clear_depth, &clear_color, &black};
        rt.Call(cb, rt.FindBoundMethod(MethodId::CommandBufferClearRenderTarget), a);
    }
    const auto cnt = UnboxOr<std::int32_t>(rt, rt.Call(ulist, "get_Count"), 0);
    const auto* draw_mr = rt.FindBoundMethod(MethodId::CommandBufferDrawRenderer);
    for (std::int32_t i = 0; i < cnt; ++i) {
        std::int32_t idx = i;
        std::array<void*, 1> ia{&idx};
        Object* mr = rt.Call(ulist, "get_Item", ia);
        if (!mr) continue;
        std::int32_t submesh = 0, pass = 0;
        std::array<void*, 4> da{mr, dmat, &submesh, &pass};
        rt.Call(cb, draw_mr, da);
    }
    {
        Object* prop = rt.NewString("_HGWaterDepthTex");
        std::array<void*, 2> a{prop, rti_ptr};
        rt.Call(cb, rt.FindBoundMethod(MethodId::CommandBufferSetGlobalTexture), a);
    }

    SetRef(rt, we, "m_depthRT", new_rt);
    if (const auto* rel_m = rt.TryFindMethod(old_rt, "Release", 0)) {
        rt.Call(old_rt, rel_m);
    }
    ark::unity::SetHideFlags(rt, old_rt, 0);
    ark::unity::DestroyImmediate(rt, old_rt);
}

// Resolves Arknights' official Spine water/sand intersection replacement shader:
//   - mode == "clip"  -> "Torappu/Spine/Skeleton-AlphaSplit-WaterClip (Z-Distorted)"
//   - mode == "water" -> "Torappu/Spine/Skeleton-AlphaSplit-Water (Z-Distorted)"
Object* FindSpineIntersectShader(Runtime& rt, MapAssetLibrary& assets, const std::string& mode) {
    const bool want_clip = (mode == "clip");
    const char* exact_name = want_clip
        ? "Torappu/Spine/Skeleton-AlphaSplit-WaterClip (Z-Distorted)"
        : "Torappu/Spine/Skeleton-AlphaSplit-Water (Z-Distorted)";
    if (Object* sh = FindShaderByNames(rt, {exact_name})) {
        return sh;
    }

    const auto* load_res = rt.FindBoundMethod(MethodId::LoadResource);
    const char* prof_res = want_clip
        ? "arts/maps/watereffectprofile/se_static_sand"
        : "arts/maps/watereffectprofile/we_dynamic_weprofiles";
    try {
        Object* lp = rt.NewString(prof_res);
        std::array<void*, 1> ra{lp};
        if (Object* prof = rt.Call(nullptr, load_res, ra)) {
            if (rt.HasField(rt.GetObjectClass(prof), "spineReplaceShader")) {
                if (Object* sh = rt.GetFieldValue(prof, "spineReplaceShader")) {
                    return sh;
                }
            }
        }
    } catch (const std::exception&) {}

    if (Object* sh = FindShaderByNames(rt, {exact_name})) {
        return sh;
    }

    const auto prof_ab = assets.FindStreamingAbFile(rt, "arts/maps", "watereffectprofile", ".ab");
    if (!prof_ab.empty()) {
        if (Object* ab = assets.LoadBundle(rt, PathToUtf8(prof_ab), true)) {
            auto* sh_cls = rt.TryFindClass("UnityEngine", "Shader", "UnityEngine.CoreModule");
            if (Object* all_arr = rt.Call(ab, rt.FindBoundMethod(MethodId::AssetBundleLoadAllAssets))) {
                const std::size_t len = rt.ArrayLength(all_arr);
                for (std::size_t i = 0; i < len; ++i) {
                    Object* obj = rt.ArrayGetValue(all_arr, i);
                    if (!obj || (sh_cls && !rt.IsInstance(obj, sh_cls))) continue;
                    if (UnityObjectName(rt, obj) == exact_name) return obj;
                }
            }
        }
    }
    return nullptr;
}

bool RegisterDynamicSceneEffect(Runtime& rt, Object* map, Object* effect) {
    if (!map || !effect) return false;
    auto* base_se_cls = rt.TryFindClass("Torappu.Rendering", "BaseSceneEffect");
    if (!base_se_cls || !rt.HasField(rt.GetObjectClass(map), "m_sceneEffects")) return false;
    Object* old_arr = rt.GetFieldValue(map, "m_sceneEffects");
    std::vector<Object*> items;
    items.push_back(effect);
    if (old_arr) {
        const std::size_t old_len = rt.ArrayLength(old_arr);
        for (std::size_t i = 0; i < old_len; ++i) {
            Object* elem = rt.ArrayGetValue(old_arr, i);
            if (elem && elem != effect) {
                items.push_back(elem);
            }
        }
    }
    Object* new_arr = rt.NewArray(base_se_cls, items.size());
    if (!new_arr) return false;
    for (std::size_t i = 0; i < items.size(); ++i) {
        rt.ArraySetValue(new_arr, i, items[i]);
    }
    SetRef(rt, map, "m_sceneEffects", new_arr);
    return true;
}

std::int32_t SyncSpineShaderReplacement(Runtime& rt, Object* map, Object* effect,
                                        bool* out_spine_shader_replaced) {
    if (!map || !effect) return 0;
    std::array<void*, 1> p_args{effect};
    rt.Call(map, rt.FindBoundMethod(MethodId::MapProcessSpineShaderReplace), p_args);
    if (out_spine_shader_replaced) {
        *out_spine_shader_replaced = true;
    }

    std::int32_t refreshed = 0;
    auto* sa_cls = rt.TryFindClass("Torappu.Battle", "SpineAnimator");
    if (!sa_cls) return 0;
    const auto* replace_m = rt.TryFindMethod(sa_cls, "ReplaceShader", 0);
    if (!replace_m) return 0;
    Object* sa_type = rt.ClassTypeObject(sa_cls);
    std::array<void*, 1> fa{sa_type};
    if (Object* arr = rt.Call(nullptr, rt.FindBoundMethod(MethodId::UnityObjectFindObjectsOfType), fa)) {
        const std::size_t len = rt.ArrayLength(arr);
        for (std::size_t i = 0; i < len; ++i) {
            if (Object* sa = rt.ArrayGetValue(arr, i)) {
                rt.Call(sa, replace_m);
                ++refreshed;
            }
        }
    }
    return refreshed;
}

}  // namespace

std::vector<Color32> MakeRiverbedTexture(int size, std::array<float, 3> water_rgb) {
    constexpr float kTwoPi = 6.28318530718f;
    const int s = (std::max)(32, size);
    std::vector<Color32> px(static_cast<std::size_t>(s * s));
    const float br = 0.44f * 0.65f + water_rgb[0] * 0.35f;
    const float bg = 0.42f * 0.65f + water_rgb[1] * 0.35f;
    const float bb = 0.38f * 0.65f + water_rgb[2] * 0.35f;
    for (int y = 0; y < s; ++y) {
        const float v = static_cast<float>(y) / static_cast<float>(s);
        for (int x = 0; x < s; ++x) {
            const float u = static_cast<float>(x) / static_cast<float>(s);
            const float c1 = 0.5f + 0.5f * std::sin(kTwoPi * (2.0f * u + 3.0f * v)) *
                             std::cos(kTwoPi * (3.0f * u - 2.0f * v));
            const float grain = 0.5f + 0.5f * std::sin(kTwoPi * (7.0f * u - 5.0f * v)) *
                                std::sin(kTwoPi * (6.0f * u + 8.0f * v));
            const float mul = 0.80f + 0.22f * c1 * c1 + 0.10f * grain;
            px[static_cast<std::size_t>(y * s + x)] = MakeRgba(br * mul, bg * mul, bb * mul, 1.0f);
        }
    }
    return px;
}

Object* BuildStandaloneWaterMaterial(Runtime& rt,
                                     MapAssetLibrary& assets,
                                     const SurfaceSpec& spec,
                                     bool is_planar_mirror,
                                     const std::string& label) {
    const std::array<float, 3> base_rgb = spec.tint.value_or(
        is_planar_mirror ? std::array<float, 3>{0.58f, 0.72f, 0.84f}
                         : std::array<float, 3>{0.18f, 0.56f, 0.68f});
    const float eff_alpha = (spec.alpha < 0.99f)
        ? (std::max)(0.12f, spec.alpha)
        : (is_planar_mirror ? 0.82f : 0.72f);

    std::vector<Color32> albedo_px;
    std::vector<Color32> normal_px;
    MakeStandaloneWaterTextures(128, base_rgb, eff_alpha, albedo_px, normal_px);
    Object* albedo_tex = CreateRgba32Texture(rt, "__StandaloneWaterAlb_" + label, 128, 128, albedo_px, false, false);
    Object* normal_tex = CreateRgba32Texture(rt, "__StandaloneWaterNrm_" + label, 128, 128, normal_px, false, true);

    Object* rt_sh = assets.RealtimeLightsShader();
    if (!rt_sh) {
        return CreateTransparentOverlayMaterial(rt, albedo_tex, Color{1.0f, 1.0f, 1.0f, eff_alpha}, 2960);
    }

    auto* mat_cls = rt.FindClass("UnityEngine", "Material", "UnityEngine.CoreModule");
    Object* mat = rt.New(mat_cls, false);
    std::array<void*, 1> ctor_args{rt_sh};
    rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialCtorShader), ctor_args);

    const auto* has_prop = rt.FindBoundMethod(MethodId::MaterialHasPropertyByName);
    const auto* set_tex = rt.FindBoundMethod(MethodId::MaterialSetTextureByName);
    const auto* set_flt = rt.FindBoundMethod(MethodId::MaterialSetFloatByName);
    const auto* enable_kw = rt.FindBoundMethod(MethodId::MaterialEnableKeyword);
    const auto* disable_kw = rt.FindBoundMethod(MethodId::MaterialDisableKeyword);
    const auto* set_rq = rt.FindBoundMethod(MethodId::MaterialSetRenderQueue);

    auto set_float_if = [&](const char* name, float val) {
        Object* p = rt.NewString(name);
        std::array<void*, 1> ha{p};
        if (UnboxOr<bool>(rt, rt.Call(mat, has_prop, ha), false)) {
            float v = val;
            std::array<void*, 2> sa{p, &v};
            rt.Call(mat, set_flt, sa);
        }
    };
    auto set_kw = [&](const char* kw_name, bool on) {
        Object* kw = rt.NewString(kw_name);
        std::array<void*, 1> ka{kw};
        rt.Call(mat, on ? enable_kw : disable_kw, ka);
    };

    if (albedo_tex) {
        std::array<void*, 1> ta{albedo_tex};
        rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialSetMainTexture), ta);
    }
    Color col{1.0f, 1.0f, 1.0f, 1.0f};
    std::array<void*, 1> ca{&col};
    rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialSetColor), ca);

    set_float_if("_Mode", 2.0f);
    set_float_if("_SrcBlend", 5.0f);
    set_float_if("_DstBlend", 10.0f);
    set_float_if("_ZWrite", 0.0f);
    set_float_if("_Cull", 2.0f);
    set_kw("_ALPHATEST_ON", false);
    set_kw("_ALPHABLEND_ON", true);
    set_kw("_ALPHAPREMULTIPLY_ON", false);

    const float eff_gloss = (spec.glossiness > 0.25f) ? spec.glossiness : (is_planar_mirror ? 0.94f : 0.86f);
    const float eff_metal = (spec.metallic > 0.01f) ? spec.metallic : (is_planar_mirror ? 0.28f : 0.06f);
    set_float_if("_Glossiness", eff_gloss);
    set_float_if("_Metallic", eff_metal);
    set_float_if("_GlossMapScale", eff_gloss);

    if (normal_tex) {
        Object* bp = rt.NewString("_BumpMap");
        std::array<void*, 1> ha{bp};
        if (UnboxOr<bool>(rt, rt.Call(mat, has_prop, ha), false)) {
            std::array<void*, 2> st{bp, normal_tex};
            rt.Call(mat, set_tex, st);
            const float eff_bump = is_planar_mirror
                ? 0.12f
                : (spec.bump_scale > 0.01f ? spec.bump_scale * 0.72f : 0.72f);
            set_float_if("_BumpScale", eff_bump);
            set_kw("_NORMALMAP", true);
        }
    }

    std::int32_t rq = (spec.render_queue >= 0) ? spec.render_queue : 2960;
    std::array<void*, 1> rqa{&rq};
    rt.Call(mat, set_rq, rqa);
    if (void* fn = rt.TryResolveICall("UnityEngine.Material::SetOverrideTag")) {
        Object* k = rt.NewString("RenderType");
        Object* v = rt.NewString("Transparent");
        reinterpret_cast<void (*)(Object*, Object*, Object*)>(fn)(mat, k, v);
    }

    return mat;
}

Object* CreateWaterPlaneAnchor(Runtime& rt, Object* water_tf, float x, float y, float z) {
    Object* anchor_go = CreateGameObject(rt, "__Water_SurfacePlaneAnchor", water_tf);
    Object* atf = rt.Call(anchor_go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    Vector3 pos{x, y, z};
    Vector3 rot{-90.0f, 0.0f, 0.0f};
    std::array<void*, 1> pa{&pos}, ra{&rot};
    rt.Call(atf, rt.FindBoundMethod(MethodId::TransformSetPosition), pa);
    rt.Call(atf, rt.FindBoundMethod(MethodId::TransformSetEulerAngles), ra);
    return atf;
}

bool MaterialUsesSkyStrengthMap(Runtime& rt, Object* mat) {
    if (!mat) return false;
    Object* prop = rt.NewString("_SkyStrengthMap");
    std::array<void*, 1> a{prop};
    return UnboxOr<bool>(rt, rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialHasPropertyByName), a), false);
}

void CalibrateStandaloneWaterMaterial(Runtime& rt, Object* mat, const SurfaceSpec& spec,
                                      float water_depth) {
    if (!mat) return;
    const auto* has_prop = rt.FindBoundMethod(MethodId::MaterialHasPropertyByName);
    const auto* get_flt = rt.FindBoundMethod(MethodId::MaterialGetFloatByName);
    const auto* set_flt = rt.FindBoundMethod(MethodId::MaterialSetFloatByName);
    const auto* get_tex = rt.FindBoundMethod(MethodId::MaterialGetTextureByName);

    auto has_p = [&](const char* nm) -> bool {
        Object* s = rt.NewString(nm);
        std::array<void*, 1> a{s};
        return UnboxOr<bool>(rt, rt.Call(mat, has_prop, a), false);
    };
    auto get_f = [&](const char* nm, float def_v) -> float {
        Object* s = rt.NewString(nm);
        std::array<void*, 1> a{s};
        return UnboxOr<float>(rt, rt.Call(mat, get_flt, a), def_v);
    };
    auto set_f = [&](const char* nm, float v) {
        Object* s = rt.NewString(nm);
        float fv = v;
        std::array<void*, 2> a{s, &fv};
        rt.Call(mat, set_flt, a);
    };

    const float eff_depth = (std::max)(0.15f, water_depth);
    if (!spec.float_overrides.contains("_FoamWidth") && has_p("_FoamWidth")) {
        const float cur_fw = get_f("_FoamWidth", 0.0f);
        if (cur_fw > eff_depth * 2.0f) {
            set_f("_FoamWidth", eff_depth * 0.65f);
        }
    }

    if (!spec.float_overrides.contains("_SkyStrength") && has_p("_SkyStrength")) {
        const float cur_sky_s = get_f("_SkyStrength", 0.0f);
        if (cur_sky_s > 1.5f) {
            auto* tex2d_cls = rt.TryFindClass("UnityEngine", "Texture2D", "UnityEngine.CoreModule");
            bool is_spotlight_mask = false;
            float smap_peak = 1.0f;
            if (has_p("_SkyStrengthMap")) {
                Object* sp = rt.NewString("_SkyStrengthMap");
                std::array<void*, 1> ta{sp};
                Object* smap_tex = rt.Call(mat, get_tex, ta);
                if (smap_tex && tex2d_cls && rt.IsInstance(smap_tex, tex2d_cls)) {
                    const auto px = SampleTextureViaGpu(rt, smap_tex, 16);
                    if (px.size() == 256u) {
                        float mn = 1.0f, mx = 0.0f;
                        for (const auto& c : px) {
                            const float l = static_cast<float>((std::max)({c.r, c.g, c.b})) / 255.0f;
                            mn = (std::min)(mn, l);
                            mx = (std::max)(mx, l);
                        }
                        const auto& ctr = px[8u * 16u + 8u];
                        const float ctr_l = static_cast<float>((std::max)({ctr.r, ctr.g, ctr.b})) / 255.0f;
                        smap_peak = mx;
                        is_spotlight_mask = (ctr_l >= 0.88f && mn <= 0.22f);
                    }
                }
            }

            float sky_peak = -1.0f;
            if (has_p("_Skybox")) {
                Object* bp = rt.NewString("_Skybox");
                std::array<void*, 1> ta{bp};
                Object* sky_tex = rt.Call(mat, get_tex, ta);
                if (sky_tex && tex2d_cls && rt.IsInstance(sky_tex, tex2d_cls)) {
                    const auto px = SampleTextureViaGpu(rt, sky_tex, 16);
                    if (!px.empty()) {
                        double sum_max_rgb = 0.0, sum_a = 0.0;
                        for (const auto& c : px) {
                            sum_max_rgb += static_cast<double>((std::max)({c.r, c.g, c.b})) / 255.0;
                            sum_a += static_cast<double>(c.a) / 255.0;
                        }
                        const float mean_rgb = static_cast<float>(sum_max_rgb / static_cast<double>(px.size()));
                        const float mean_a = static_cast<float>(sum_a / static_cast<double>(px.size()));
                        sky_peak = cur_sky_s * (std::max)(0.25f, mean_a) * mean_rgb * smap_peak;
                    }
                }
            }

            constexpr float kTargetPeakSky = 0.56f;
            if (sky_peak > kTargetPeakSky) {
                const float new_sky_s = (std::max)(0.45f, cur_sky_s * (kTargetPeakSky / sky_peak));
                set_f("_SkyStrength", new_sky_s);
            } else if (is_spotlight_mask && cur_sky_s > 1.8f) {
                set_f("_SkyStrength", 1.45f);
            }
        }
    }
}

void EnsureMainCameraDepthMode(Runtime& rt) {
    auto* cam_cls = rt.TryFindClass("UnityEngine", "Camera", "UnityEngine.CoreModule");
    if (!cam_cls) return;
    const auto* get_main = rt.TryFindMethod(cam_cls, "get_main", 0, true);
    Object* main_cam = get_main ? rt.Call(nullptr, get_main) : nullptr;
    if (!main_cam) return;
    const auto* get_dtm = rt.TryFindMethod(main_cam, "get_depthTextureMode", 0);
    const auto* set_dtm = rt.TryFindMethod(main_cam, "set_depthTextureMode", 1);
    if (!get_dtm || !set_dtm) return;
    std::int32_t dtm = UnboxOr<std::int32_t>(rt, rt.Call(main_cam, get_dtm), 0);
    if ((dtm & 1) == 0) {
        dtm |= 1;  // DepthTextureMode.Depth
        std::array<void*, 1> da{&dtm};
        rt.Call(main_cam, set_dtm, da);
    }
}

bool MaterialNeedsDynamicWaterEffect(Runtime& rt, Object* mat, bool& out_needs_refl) {
    out_needs_refl = false;
    if (!mat) return false;
    const auto* has_prop = rt.FindBoundMethod(MethodId::MaterialHasPropertyByName);
    auto has_p = [&](const char* nm) -> bool {
        Object* s = rt.NewString(nm);
        std::array<void*, 1> a{s};
        return UnboxOr<bool>(rt, rt.Call(mat, has_prop, a), false);
    };
    std::string sh_name;
    if (Object* sh = rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialGetShader))) {
        sh_name = UnityObjectName(rt, sh);
    }
    const bool has_sky = has_p("_SkyStrengthMap");
    const bool has_refl = has_p("_ReflIntensity") || has_p("_ReflectionTex") || has_p("_HGWaterReflTex");
    const bool is_refl_water = (sh_name.find("ReflectHighlightWater") != std::string::npos) ||
                               (sh_name.find("MirrorWater") != std::string::npos);
    const bool is_hg_depth_water = (sh_name.find("StylizedWater") != std::string::npos) ||
                                   (sh_name.find("StandardWater") != std::string::npos);
    out_needs_refl = has_sky || has_refl || is_refl_water;
    return out_needs_refl || is_hg_depth_water;
}

bool ApplyWaterSortingOrder(Runtime& rt, Object* water_mr) {
    return ApplyRendererSortingLayer(rt, water_mr, "Map_Tile", -2);
}

std::vector<std::array<float, 2>> CollectTileIntersectPositions(const MapGridSnapshot& grid,
                                                                const MapTopology& topo,
                                                                const WaterLayerSpec& layer) {
    std::vector<std::array<float, 2>> out;
    const std::size_t n = (std::min)(grid.cells.size(), topo.cells.size());
    for (std::size_t i = 0; i < n; ++i) {
        const auto& in = grid.cells[i];
        const auto& cell = topo.cells[i];
        bool hit = false;
        if (!layer.tile_keys.empty()) {
            hit = layer.tile_keys.contains(in.tile_key);
        } else if (layer.region_xy.has_value()) {
            const auto& rxy = *layer.region_xy;
            hit = (in.world_x >= rxy[0] && in.world_x <= rxy[2] &&
                   in.world_y >= rxy[1] && in.world_y <= rxy[3]);
        } else {
            hit = cell.is_water;
        }
        if (hit) {
            out.push_back({in.world_x, in.world_y});
        }
    }
    return out;
}

Object* AttachDynamicTideAnimationRig(Runtime& rt,
                                      Object* parent_tf,
                                      const std::string& lname,
                                      float ax,
                                      float ay,
                                      float wz,
                                      float basin_z,
                                      float base_lowland_z,
                                      Object* water_go,
                                      Object* anchor_tf,
                                      std::vector<il2cpp::ScopedUnityObject>* out_anim_clips) {
    if (!parent_tf || !water_go || !anchor_tf) return nullptr;
    auto* anim_cls = rt.TryFindClass("UnityEngine", "Animation", "UnityEngine.AnimationModule");
    auto* clip_cls = rt.TryFindClass("UnityEngine", "AnimationClip", "UnityEngine.AnimationModule");
    auto* tf_cls = rt.TryFindClass("UnityEngine", "Transform", "UnityEngine.CoreModule");
    if (!anim_cls || !clip_cls || !tf_cls) return nullptr;

    const float z_low = wz;
    const float z_ebb = (basin_z > wz + 0.10f)
        ? (std::min)(wz + 0.12f, basin_z - 0.06f)
        : (wz + 0.12f);
    const float z_high = (std::max)(base_lowland_z + 0.06f, wz - 0.10f);

    Object* tide_root = CreateGameObject(rt, "__ExtraWaterTideRoot_" + lname, parent_tf);
    Object* tide_root_tf = rt.Call(tide_root, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    {
        Vector3 rp{ax, ay, 0.0f};
        std::array<void*, 1> pa{&rp};
        rt.Call(tide_root_tf, rt.FindBoundMethod(MethodId::TransformSetPosition), pa);
    }

    Object* anim_type = rt.ClassTypeObject(anim_cls);
    std::array<void*, 1> add_args{anim_type};
    Object* anim = rt.Call(tide_root, rt.FindBoundMethod(MethodId::AddComponent), add_args);
    if (!anim) return nullptr;
    {
        bool auto_play = false;
        std::array<void*, 1> ap{&auto_play};
        rt.Call(anim, rt.FindBoundMethod(MethodId::AnimationSetPlayAutomatically), ap);
    }

    Object* surface_pivot = CreateGameObject(rt, "__TideSurface", tide_root_tf);
    Object* pivot_tf = rt.Call(surface_pivot, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    {
        Vector3 lp{0.0f, 0.0f, z_low};
        std::array<void*, 1> pa{&lp};
        rt.Call(pivot_tf, rt.FindBoundMethod(MethodId::TransformSetLocalPosition), pa);
    }

    const auto* set_parent = rt.FindBoundMethod(MethodId::TransformSetParent);
    const auto* set_lpos = rt.FindBoundMethod(MethodId::TransformSetLocalPosition);
    if (Object* wtf = rt.Call(water_go, rt.FindBoundMethod(MethodId::GameObjectGetTransform))) {
        bool keep_world = false;
        std::array<void*, 2> pa{pivot_tf, &keep_world};
        rt.Call(wtf, set_parent, pa);
        Vector3 zero{0.0f, 0.0f, 0.0f};
        std::array<void*, 1> lpa{&zero};
        rt.Call(wtf, set_lpos, lpa);
    }
    {
        bool keep_world = false;
        std::array<void*, 2> pa{pivot_tf, &keep_world};
        rt.Call(anchor_tf, set_parent, pa);
        Vector3 zero{0.0f, 0.0f, 0.0f};
        std::array<void*, 1> lpa{&zero};
        rt.Call(anchor_tf, set_lpos, lpa);
    }

    Object* tf_type = rt.ClassTypeObject(tf_cls);
    const auto* clip_ctor = rt.FindBoundMethod(MethodId::AnimationClipCtor);
    const auto* clip_legacy = rt.FindBoundMethod(MethodId::AnimationClipSetLegacy);
    const auto* clip_fps = rt.FindBoundMethod(MethodId::AnimationClipSetFrameRate);
    const auto* clip_wrap = rt.FindBoundMethod(MethodId::AnimationClipSetWrapMode);
    const auto* clip_curve = rt.FindBoundMethod(MethodId::AnimationClipSetCurve);
    const auto* curve_lin = rt.FindBoundMethod(MethodId::AnimationCurveLinear);
    const auto* anim_add = rt.FindBoundMethod(MethodId::AnimationAddClip);
    const auto* clip_set_name = rt.TryFindMethod(clip_cls, "set_name", 1);

    struct TideClipDef {
        const char* name;
        float z0;
        float z1;
        float duration;
        std::int32_t wrap_mode;  // 1 = Once, 2 = Loop
    };
    const TideClipDef defs[] = {
        {"static0", z_ebb,  z_ebb,  0.067f, 2},
        {"static1", z_low,  z_low,  0.067f, 2},
        {"static2", z_high, z_high, 0.067f, 2},
        {"up0-1",   z_ebb,  z_low,  2.333f, 1},
        {"up1-2",   z_low,  z_high, 1.167f, 1},
        {"up0-2",   z_ebb,  z_high, 2.300f, 1},
        {"down1-0", z_low,  z_ebb,  2.333f, 1},
        {"down2-1", z_high, z_low,  1.167f, 1},
        {"down2-0", z_high, z_ebb,  2.333f, 1},
    };

    Object* rel_path = rt.NewString("__TideSurface");
    Object* prop_z = rt.NewString("localPosition.z");
    for (const auto& def : defs) {
        Object* clip = rt.New(clip_cls, false);
        rt.Call(clip, clip_ctor);
        bool is_leg = true;
        std::array<void*, 1> la{&is_leg};
        rt.Call(clip, clip_legacy, la);
        float fps = 30.0f;
        std::array<void*, 1> fa{&fps};
        rt.Call(clip, clip_fps, fa);
        std::int32_t wm = def.wrap_mode;
        std::array<void*, 1> wa{&wm};
        rt.Call(clip, clip_wrap, wa);

        float t0 = 0.0f, v0 = def.z0, t1 = def.duration, v1 = def.z1;
        std::array<void*, 4> ca{&t0, &v0, &t1, &v1};
        Object* curve = rt.Call(nullptr, curve_lin, ca);
        if (curve) {
            std::array<void*, 4> sca{rel_path, tf_type, prop_z, curve};
            rt.Call(clip, clip_curve, sca);
        }
        Object* cname = rt.NewString(def.name);
        if (clip_set_name) {
            std::array<void*, 1> na{cname};
            rt.Call(clip, clip_set_name, na);
        }
        std::array<void*, 2> aa{clip, cname};
        rt.Call(anim, anim_add, aa);
        if (out_anim_clips) {
            out_anim_clips->emplace_back(rt, clip);
        }
    }

    if (auto* tca_cls = rt.TryFindClass("Torappu.Battle", "Act12SideTideCtrlAnimator")) {
        Object* tca_type = rt.ClassTypeObject(tca_cls);
        std::array<void*, 1> fa{tca_type};
        if (Object* arr = rt.Call(nullptr, rt.FindBoundMethod(MethodId::UnityObjectFindObjectsOfType), fa)) {
            const std::size_t len = rt.ArrayLength(arr);
            for (std::size_t i = 0; i < len; ++i) {
                Object* tca = rt.ArrayGetValue(arr, i);
                if (!tca) continue;
                SetRefIfPresent(rt, tca, "m_sceneAnimation", anim);
                SetFieldIfPresent(rt, tca, "m_hasAnimation", true);
                SetFieldIfPresent(rt, tca, "m_animationInit", true);
            }
        }
    }

    return anim;
}

bool AttachDynamicSpineIntersect(Runtime& rt,
                                 Object* map,
                                 Object* parent_tf,
                                 const std::string& label,
                                 float wz,
                                 const WaterLayerSpec& layer,
                                 MapAssetLibrary& assets,
                                 std::vector<il2cpp::ScopedRoot>* out_effects,
                                 std::vector<il2cpp::ScopedUnityObject>* out_profiles,
                                 std::int32_t& io_refreshed,
                                 bool* out_spine_shader_replaced) {
    if (!parent_tf) return false;
    try {
        auto* ssi_cls = rt.TryFindClass("Torappu.Rendering", "SceneSpineIntersect");
        auto* prof_cls = rt.TryFindClass("Torappu.Rendering", "SceneSpineIntersectProfile");
        if (!ssi_cls || !prof_cls) return false;

        Object* replace_sh = FindSpineIntersectShader(rt, assets, layer.spine_intersect_mode);
        if (!replace_sh) {
            assets.RecordWarning("AttachDynamicSpineIntersect: failed to resolve Spine shader for mode=" +
                                 layer.spine_intersect_mode);
            return false;
        }

        Object* go = CreateGameObject(rt, "__DynSpineIntersect_" + label, parent_tf);
        Object* ssi_type = rt.ClassTypeObject(ssi_cls);
        std::array<void*, 1> add_args{ssi_type};
        Object* ssi = rt.Call(go, rt.FindBoundMethod(MethodId::AddComponent), add_args);
        if (!ssi) return false;

        Object* prof_type = rt.ClassTypeObject(prof_cls);
        std::array<void*, 1> pa{prof_type};
        Object* profile = rt.Call(nullptr, rt.FindBoundMethod(MethodId::ScriptableObjectCreateInstanceType), pa);
        if (!profile) return false;

        const bool is_clip = (layer.spine_intersect_mode == "clip");
        SetFieldIfPresent(rt, profile, "spineClip", is_clip);
        SetRefIfPresent(rt, profile, "spineReplaceShader", replace_sh);
        SetFieldIfPresent(rt, profile, "spineHeightTeak", layer.spine_height_tweak);
        Color tc{layer.spine_tint_color[0], layer.spine_tint_color[1],
                 layer.spine_tint_color[2], layer.spine_tint_color[3]};
        SetFieldIfPresent(rt, profile, "spineTintColor", tc);
        SetFieldIfPresent(rt, profile, "spineHeightOffset", layer.spine_height_offset);

        SetRefIfPresent(rt, ssi, "_profile", profile);
        SetFieldIfPresent(rt, ssi, "_intersectHeight", wz);
        SetRefIfPresent(rt, ssi, "_waterSurfaceTransform", nullptr);

        if (const auto* init_m = rt.TryFindMethod(ssi, "Init", 0)) {
            rt.Call(ssi, init_m);
        } else if (const auto* on_init_m = rt.TryFindMethod(ssi, "OnInit", 0)) {
            rt.Call(ssi, on_init_m);
        }

        {
            Object* kw = rt.NewString("HG_WATER_INTERSECT");
            std::array<void*, 1> ka{kw};
            rt.Call(nullptr, rt.FindBoundMethod(MethodId::ShaderEnableKeyword), ka);
        }
        {
            const auto* set_gf = rt.FindBoundMethod(MethodId::ShaderSetGlobalFloat);
            auto set_f = [&](const char* nm, float val) {
                Object* s = rt.NewString(nm);
                float fv = val;
                std::array<void*, 2> a{s, &fv};
                rt.Call(nullptr, set_gf, a);
            };
            set_f("_HGWaterSurfaceZ", wz);
            set_f("_HGSpineClipFlag", is_clip ? -1.0f : 1.0f);
            set_f("_HGSpineHeightTweak", layer.spine_height_tweak);
            set_f("_HGSpineHeightOffset", layer.spine_height_offset);
            Object* cn = rt.NewString("_HGWaterTintColor");
            std::array<void*, 2> ca{cn, &tc};
            rt.Call(nullptr, rt.FindBoundMethod(MethodId::ShaderSetGlobalColor), ca);
        }

        RegisterDynamicSceneEffect(rt, map, ssi);
        io_refreshed += SyncSpineShaderReplacement(rt, map, ssi, out_spine_shader_replaced);

        if (out_profiles) {
            out_profiles->emplace_back(rt, profile);
        }
        if (out_effects) {
            out_effects->emplace_back(rt, ssi);
        }
        return true;
    } catch (const std::exception& e) {
        assets.RecordWarning(std::string("AttachDynamicSpineIntersect failed: ") + e.what());
        return false;
    }
}

bool AttachDynamicWaterEffect(Runtime& rt,
                              Object* map,
                              Object* parent_tf,
                              const std::string& label,
                              float wz,
                              Object* plane_anchor_tf,
                              Object* water_mr,
                              const std::vector<Object*>& underwater_mrs,
                              bool needs_reflection,
                              const WaterLayerSpec& layer,
                              const std::vector<std::array<float, 2>>& tile_intersect_xy,
                              Object* water_animation_trap,
                              MapAssetLibrary& assets,
                              std::vector<il2cpp::ScopedRoot>* out_effects,
                              std::vector<il2cpp::ScopedUnityObject>* out_profiles,
                              std::int32_t& io_refreshed,
                              bool* out_spine_shader_replaced) {
    if (!parent_tf || !plane_anchor_tf || !water_mr) return false;
    EnsureMainCameraDepthMode(rt);
    try {
        const bool use_tile_scope = layer.spine_intersect &&
                                    layer.spine_intersect_mode != "clip" &&
                                    layer.spine_intersect_scope == "tiles" &&
                                    !tile_intersect_xy.empty();
        auto* we_cls = use_tile_scope
            ? rt.TryFindClass("Torappu.Rendering", "HGSceneTileWaterEffect")
            : rt.TryFindClass("Torappu.Rendering", "HGSceneWaterEffect");
        if (!we_cls) {
            we_cls = rt.TryFindClass("Torappu.Rendering", "HGSceneWaterEffect");
        }
        auto* prof_cls = rt.TryFindClass("Torappu.Rendering", "WaterEffectProfile");
        if (!we_cls) return false;

        Object* we_go = CreateGameObject(rt, "__DynWaterEffect_" + label, parent_tf);
        Object* we_type = rt.ClassTypeObject(we_cls);
        std::array<void*, 1> add_args{we_type};
        Object* we = rt.Call(we_go, rt.FindBoundMethod(MethodId::AddComponent), add_args);
        if (!we) return false;

        auto ensure_list = [&](const char* fname) -> Object* {
            if (!rt.HasField(we_cls, fname)) return nullptr;
            Object* list = rt.GetFieldValue(we, fname);
            if (!list) {
                if (auto* lcls = rt.FieldClass(we_cls, fname)) {
                    list = rt.New(lcls, true);
                    SetRef(rt, we, fname, list);
                }
            }
            return list;
        };
        if (Object* wlist = ensure_list("_waterMeshList")) {
            rt.Call(wlist, "Clear");
            std::array<void*, 1> wa{water_mr};
            rt.Call(wlist, "Add", wa);
        }
        if (Object* ulist = ensure_list("_underwaterOpaqueList")) {
            rt.Call(ulist, "Clear");
            for (Object* umr : underwater_mrs) {
                if (!umr) continue;
                std::array<void*, 1> ua{umr};
                rt.Call(ulist, "Add", ua);
            }
        }

        if (use_tile_scope) {
            if (Object* tlist = ensure_list("_waterIntersectTiles")) {
                rt.Call(tlist, "Clear");
                Object* markers_root = CreateGameObject(rt, "__TileIntersectMarkers_" + label, parent_tf);
                Object* markers_tf = rt.Call(markers_root, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
                const auto* set_pos = rt.FindBoundMethod(MethodId::TransformSetPosition);
                for (std::size_t ti = 0; ti < tile_intersect_xy.size(); ++ti) {
                    Object* mgo = CreateGameObject(rt, "t_" + std::to_string(ti), markers_tf);
                    Object* mtf = rt.Call(mgo, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
                    Vector3 mp{tile_intersect_xy[ti][0], tile_intersect_xy[ti][1], wz};
                    std::array<void*, 1> pa{&mp};
                    rt.Call(mtf, set_pos, pa);
                    std::array<void*, 1> ta{mtf};
                    rt.Call(tlist, "Add", ta);
                }
            }
        }

        Object* depth_sh = FindShaderByNames(rt, {"Hidden/Torappu/UnderwaterDepth"});
        if (!depth_sh) {
            depth_sh = assets.RealtimeLightsShader();
        }
        if (!depth_sh) {
            depth_sh = FindShaderByNames(rt, {
                "Torappu/Spine/Skeleton (DepthOnly)",
                "Torappu/Unlit/Texture",
                "Unlit/Color",
            });
        }
        if (depth_sh) {
            SetRefIfPresent(rt, we, "_depthShader", depth_sh);
        }

        Object* refl_sh = needs_reflection ? FindReflectReplacementShader(rt, assets) : nullptr;
        Object* spine_sh = layer.spine_intersect
            ? FindSpineIntersectShader(rt, assets, layer.spine_intersect_mode)
            : nullptr;
        const bool eff_spine_intersect = layer.spine_intersect && (spine_sh != nullptr);
        if (layer.spine_intersect && !spine_sh) {
            assets.RecordWarning("AttachDynamicWaterEffect: failed to resolve Spine shader for mode=" +
                                 layer.spine_intersect_mode);
        }

        if (prof_cls) {
            Object* prof_type = rt.ClassTypeObject(prof_cls);
            std::array<void*, 1> pa{prof_type};
            if (Object* profile = rt.Call(nullptr, rt.FindBoundMethod(MethodId::ScriptableObjectCreateInstanceType), pa)) {
                SetFieldIfPresent(rt, profile, "depthFullRes", true);
                SetFieldIfPresent(rt, profile, "distortEnable", layer.distort_enable);
                SetFieldIfPresent(rt, profile, "reflectionEnable", needs_reflection && refl_sh != nullptr);
                SetFieldIfPresent(rt, profile, "reflectionClipPlaneOffset", 0.08f);
                SetFieldIfPresent(rt, profile, "reflectionEulerOffset", 0.55f);
                if (refl_sh) {
                    SetRefIfPresent(rt, profile, "reflectionReplaceShader", refl_sh);
                }
                SetFieldIfPresent(rt, profile, "dynamicEnable", water_animation_trap != nullptr);
                SetFieldIfPresent(rt, profile, "copyDepth", depth_sh == nullptr);
                SetFieldIfPresent(rt, profile, "spineIntersect", eff_spine_intersect);
                if (eff_spine_intersect) {
                    Color tc{layer.spine_tint_color[0], layer.spine_tint_color[1],
                             layer.spine_tint_color[2], layer.spine_tint_color[3]};
                    SetFieldIfPresent(rt, profile, "spineTintColor", tc);
                    SetRefIfPresent(rt, profile, "spineReplaceShader", spine_sh);
                    SetFieldIfPresent(rt, profile, "spineHeightTeak", layer.spine_height_tweak);
                    SetFieldIfPresent(rt, profile, "spineHeightOffset", layer.spine_height_offset);
                }
                SetRefIfPresent(rt, we, "_waterProfile", profile);
                if (out_profiles) {
                    out_profiles->emplace_back(rt, profile);
                }
            }
        }

        if (water_animation_trap) {
            SetRefIfPresent(rt, we, "_waterAnimationTrap", water_animation_trap);
        }
        SetFieldIfPresent(rt, we, "_gradingEffectStrict", false);
        SetRefIfPresent(rt, we, "_waterSurfaceTransform", plane_anchor_tf);
        SetFieldIfPresent(rt, we, "m_initializeSuccess", false);

        Object* main_cam = nullptr;
        if (auto* cam_cls = rt.TryFindClass("UnityEngine", "Camera", "UnityEngine.CoreModule")) {
            if (const auto* get_main = rt.TryFindMethod(cam_cls, "get_main", 0, true)) {
                main_cam = rt.Call(nullptr, get_main);
            }
        }
        if (main_cam) {
            SetRefIfPresent(rt, we, "m_camera", main_cam);
        }

        if (const auto* init_m = rt.TryFindMethod(we, "Init", 0)) {
            rt.Call(we, init_m);
        } else if (const auto* on_init_m = rt.TryFindMethod(we, "OnInit", 0)) {
            rt.Call(we, on_init_m);
        }
        if (main_cam) {
            if (const auto* on_cam_m = rt.TryFindMethod(we, "OnCameraChanged", 2)) {
                std::array<void*, 2> c_args{nullptr, main_cam};
                rt.Call(we, on_cam_m, c_args);
            }
        }

        if (depth_sh) {
            UpgradeDynamicWaterDepthRt(rt, we);
        } else {
            Object* kw = rt.NewString("_HGCOPYDEPTH");
            std::array<void*, 1> ka{kw};
            rt.Call(nullptr, rt.FindBoundMethod(MethodId::ShaderEnableKeyword), ka);
        }

        if (water_animation_trap || eff_spine_intersect) {
            RegisterDynamicSceneEffect(rt, map, we);
        }
        if (eff_spine_intersect) {
            const auto* set_gf = rt.FindBoundMethod(MethodId::ShaderSetGlobalFloat);
            Object* sz_name = rt.NewString("_HGWaterSurfaceZ");
            float sz_val = wz;
            std::array<void*, 2> sa{sz_name, &sz_val};
            rt.Call(nullptr, set_gf, sa);

            Object* cf_name = rt.NewString("_HGSpineClipFlag");
            float cf_val = (layer.spine_intersect_mode == "clip") ? -1.0f : 1.0f;
            std::array<void*, 2> ca{cf_name, &cf_val};
            rt.Call(nullptr, set_gf, ca);

            io_refreshed += SyncSpineShaderReplacement(rt, map, we, out_spine_shader_replaced);
        }

        if (out_effects) {
            out_effects->emplace_back(rt, we);
        }
        return true;
    } catch (const std::exception& e) {
        assets.RecordWarning(std::string("AttachDynamicWaterEffect failed: ") + e.what());
        return false;
    }
}

}  // namespace ark::engine::custom_map
