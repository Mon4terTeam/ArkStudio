#include "map_lighting.h"

#include "custom_map_util.h"
#include "unity_graphics.h"
#include "../il2cpp_helpers.h"
#include "../native_bindings.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <filesystem>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace ark::engine::custom_map {
namespace {

using il2cpp::Object;
using il2cpp::Runtime;
using native::Color;
using native::MethodId;
using native::Vector3;
using native::Vector4;

constexpr std::int32_t kLightTypeDirectional = 1;
constexpr std::int32_t kLightShadowsNone = 0;
constexpr std::int32_t kLightShadowsSoft = 2;
constexpr std::size_t kMaxShaderLights = 128;
constexpr std::size_t kMetaSlotIndex = 127;
constexpr const char* kRealtimeShaderAssetName = "arkcustom/scenerealtimelights";

struct HeightfieldMeta {
    float min_x = -12.0f;
    float min_y = -8.0f;
    float inv_span_x = 1.0f / 24.0f;
    float inv_span_y = 1.0f / 16.0f;
    float base_lowland_z = 0.0f;
    float max_height = 4.0f;
    bool enabled = false;
    bool highlight_map_enabled = false;
};

struct UnityBoundsVal {
    Vector3 center;
    Vector3 extents;
};

struct LightBakingOutputVal {
    std::int32_t probe_occlusion_light_index;
    std::int32_t occlusion_mask_channel;
    std::int32_t lightmap_bake_type;
    std::int32_t mixed_lighting_mode;
    bool is_baked;
};

bool IsRegularFileNoThrow(const std::filesystem::path& p) noexcept {
    std::error_code ec;
    return std::filesystem::exists(p, ec) && !ec &&
           std::filesystem::is_regular_file(p, ec) && !ec;
}

std::optional<std::filesystem::path> SearchUpForRealtimeShader(const std::filesystem::path& start_dir,
                                                               int max_parent_hops) noexcept {
    if (start_dir.empty()) return std::nullopt;
    std::error_code ec;
    std::filesystem::path cur = std::filesystem::absolute(start_dir, ec);
    if (ec) cur = start_dir;

    for (int hop = 0; hop <= max_parent_hops; ++hop) {
        for (const char* rel : {
                 "assets/shaders/ark_scene_realtime_lights.ab",
                 "ark-battle/assets/shaders/ark_scene_realtime_lights.ab",
             }) {
            const auto cand = cur / rel;
            if (IsRegularFileNoThrow(cand)) return cand;
        }
        const auto parent = cur.parent_path();
        if (parent.empty() || parent == cur) break;
        cur = parent;
    }
    return std::nullopt;
}

std::optional<std::filesystem::path> GetExecutableDirectory() noexcept {
#ifdef _WIN32
    std::array<wchar_t, 32768> buf{};
    const DWORD len = GetModuleFileNameW(nullptr, buf.data(), static_cast<DWORD>(buf.size()));
    if (len == 0 || len >= buf.size()) return std::nullopt;
    return std::filesystem::path(std::wstring_view(buf.data(), len)).parent_path();
#else
    return std::nullopt;
#endif
}

std::vector<Object*> CollectLightSearchRoots(Runtime& rt, Object* map) {
    std::vector<Object*> search_roots;
    auto add_unique = [&](Object* go) {
        if (go && std::find(search_roots.begin(), search_roots.end(), go) == search_roots.end()) {
            search_roots.push_back(go);
        }
    };
    if (Object* bc = GetBattleController(rt)) {
        add_unique(rt.Call(bc, "get_gameObject"));
    }
    if (map) {
        if (rt.HasField(rt.GetObjectClass(map), "_graphicContainer")) {
            if (Object* gc = rt.GetFieldValue(map, "_graphicContainer")) {
                add_unique(rt.Call(gc, "get_gameObject"));
            }
        }
        if (Object* map_tf = rt.Call(map, "get_transform")) {
            if (Object* root_tf = GetRootTransform(rt, map_tf)) {
                add_unique(rt.Call(root_tf, "get_gameObject"));
            }
        }
    }
    return search_roots;
}

Object* SpawnDirectionalLight(Runtime& rt, std::string_view name, Object* parent,
                              const CustomLightSpec& spec) {
    Object* go = CreateGameObject(rt, name, parent);
    Object* tf = rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    Vector3 rot{spec.euler_deg[0], spec.euler_deg[1], spec.euler_deg[2]};
    std::array<void*, 1> r_args{&rot};
    rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetEulerAngles), r_args);

    auto* light_cls = rt.FindClass("UnityEngine", "Light", "UnityEngine.CoreModule");
    Object* sys_type = rt.ClassTypeObject(light_cls);
    std::array<void*, 1> add_args{sys_type};
    Object* light = rt.Call(go, rt.FindBoundMethod(MethodId::AddComponent), add_args);
    if (!light) return nullptr;

    std::int32_t ltype = kLightTypeDirectional;
    std::array<void*, 1> t_args{&ltype};
    rt.Call(light, "set_type", t_args);

    Color col{spec.color[0], spec.color[1], spec.color[2], 1.0f};
    std::array<void*, 1> c_args{&col};
    rt.Call(light, "set_color", c_args);

    float intensity = spec.intensity;
    std::array<void*, 1> i_args{&intensity};
    rt.Call(light, "set_intensity", i_args);

    std::int32_t shadows = spec.cast_shadows ? kLightShadowsSoft : kLightShadowsNone;
    std::array<void*, 1> s_args{&shadows};
    rt.Call(light, "set_shadows", s_args);
    if (spec.cast_shadows) {
        auto call_light_i32 = [&](std::string_view icall, std::int32_t val) {
            if (void* fn = rt.TryResolveICall(icall)) {
                reinterpret_cast<void (*)(Object*, std::int32_t)>(fn)(light, val);
            }
        };
        auto call_light_f32 = [&](std::string_view icall, float val) {
            if (void* fn = rt.TryResolveICall(icall)) {
                reinterpret_cast<void (*)(Object*, float)>(fn)(light, val);
            }
        };

        float strength = spec.shadow_strength;
        float bias = 0.03f;
        float normal_bias = 0.25f;
        std::array<void*, 1> st_args{&strength};
        std::array<void*, 1> b_args{&bias};
        std::array<void*, 1> nb_args{&normal_bias};
        rt.Call(light, "set_shadowStrength", st_args);
        rt.Call(light, "set_shadowBias", b_args);
        rt.Call(light, "set_shadowNormalBias", nb_args);
        call_light_i32("UnityEngine.Light::set_shadows", shadows);
        call_light_i32("UnityEngine.Light::set_shadowResolution", 3);  // VeryHigh
        call_light_i32("UnityEngine.Light::set_renderMode", 1);        // ForcePixel
        call_light_f32("UnityEngine.Light::set_shadowStrength", strength);
        call_light_f32("UnityEngine.Light::set_shadowBias", bias);
        call_light_f32("UnityEngine.Light::set_shadowNormalBias", normal_bias);
    }
    return light;
}

void ConfigureShadowQualitySettings(Runtime& rt, const MapShadowsSpec& sh, LightingApplyResult& io_res) {
    if (!sh.high_quality) return;
    auto call_icall_i32 = [&](std::string_view name, std::int32_t val) {
        if (void* fn = rt.TryResolveICall(name)) reinterpret_cast<void (*)(std::int32_t)>(fn)(val);
    };
    auto call_icall_f32 = [&](std::string_view name, float val) {
        if (void* fn = rt.TryResolveICall(name)) reinterpret_cast<void (*)(float)>(fn)(val);
    };
    auto read_icall_i32 = [&](std::string_view name) -> std::int32_t {
        if (void* fn = rt.TryResolveICall(name)) return reinterpret_cast<std::int32_t (*)()>(fn)();
        return -1;
    };
    auto read_icall_f32 = [&](std::string_view name) -> float {
        if (void* fn = rt.TryResolveICall(name)) return reinterpret_cast<float (*)()>(fn)();
        return -1.0f;
    };

    call_icall_i32("UnityEngine.QualitySettings::set_shadows", 2);            // ShadowQuality.All
    call_icall_i32("UnityEngine.QualitySettings::set_shadowResolution", 3);   // ShadowResolution.VeryHigh
    call_icall_f32("UnityEngine.QualitySettings::set_shadowDistance", sh.shadow_distance);
    call_icall_i32("UnityEngine.QualitySettings::set_shadowCascades", 4);     // 4 cascades
    call_icall_i32("UnityEngine.QualitySettings::set_shadowProjection", 1);   // StableFit
    call_icall_f32("UnityEngine.QualitySettings::set_shadowNearPlaneOffset", 2.0f);

    io_res.qs_shadows = read_icall_i32("UnityEngine.QualitySettings::get_shadows");
    io_res.qs_shadow_res = read_icall_i32("UnityEngine.QualitySettings::get_shadowResolution");
    io_res.qs_shadow_casc = read_icall_i32("UnityEngine.QualitySettings::get_shadowCascades");
    io_res.qs_shadow_dist = read_icall_f32("UnityEngine.QualitySettings::get_shadowDistance");

    auto* cam_cls = rt.TryFindClass("UnityEngine", "Camera", "UnityEngine.CoreModule");
    if (Object* cam = cam_cls ? rt.CallStatic(cam_cls, "get_main") : nullptr) {
        void* get_dtm = rt.TryResolveICall("UnityEngine.Camera::get_depthTextureMode");
        void* set_dtm = rt.TryResolveICall("UnityEngine.Camera::set_depthTextureMode");
        if (get_dtm && set_dtm) {
            const std::int32_t dtm = reinterpret_cast<std::int32_t (*)(Object*)>(get_dtm)(cam);
            if ((dtm & 1) == 0) {
                reinterpret_cast<void (*)(Object*, std::int32_t)>(set_dtm)(cam, dtm | 1);
            }
            io_res.cam_depth_mode = reinterpret_cast<std::int32_t (*)(Object*)>(get_dtm)(cam);
        }
    }
}

void ApplyFallbackCameraBackground(Runtime& rt, const CustomMapConfig& cfg) {
    auto* cam_cls = rt.TryFindClass("UnityEngine", "Camera", "UnityEngine.CoreModule");
    Object* cam = cam_cls ? rt.CallStatic(cam_cls, "get_main") : nullptr;
    if (!cam) return;
    if (const auto* set_cf = rt.TryFindMethod(cam, "set_clearFlags", 1)) {
        std::int32_t solid_color = 2;  // CameraClearFlags.SolidColor
        std::array<void*, 1> cf_args{&solid_color};
        rt.Call(cam, set_cf, cf_args);
    }
    if (const auto* set_bg = rt.TryFindMethod(cam, "set_backgroundColor", 1)) {
        Color bg{cfg.fallback_bg_color[0], cfg.fallback_bg_color[1], cfg.fallback_bg_color[2], 1.0f};
        std::array<void*, 1> bg_args{&bg};
        rt.Call(cam, set_bg, bg_args);
    }
}

void UploadRealtimePbrGlobals(Runtime& rt, const MapLightingSpec& lighting,
                              const HeightfieldMeta& hm,
                              std::int32_t& out_lights_uploaded) {
    const auto* set_flt = rt.FindBoundMethod(MethodId::ShaderSetGlobalFloat);
    const auto* set_vec = rt.FindBoundMethod(MethodId::ShaderSetGlobalVector);
    const auto* set_arr = rt.FindBoundMethod(MethodId::ShaderSetGlobalVectorArray);

    auto upload_f = [&](const char* name, float val) {
        Object* s = rt.NewString(name);
        float v = val;
        std::array<void*, 2> a{s, &v};
        rt.Call(nullptr, set_flt, a);
    };
    auto upload_v = [&](const char* name, Vector4 val) {
        Object* s = rt.NewString(name);
        Vector4 v = val;
        std::array<void*, 2> a{s, &v};
        rt.Call(nullptr, set_vec, a);
    };

    const auto sky = lighting.ambient.ambient_sky.value_or(std::array<float, 3>{0.35f, 0.38f, 0.44f});
    const auto eq = lighting.ambient.ambient_equator.value_or(std::array<float, 3>{0.28f, 0.30f, 0.36f});
    const auto grd = lighting.ambient.ambient_ground.value_or(std::array<float, 3>{0.20f, 0.22f, 0.26f});
    const auto& sh = lighting.shadows;

    upload_v("_ArkAmbientSky", {sky[0], sky[1], sky[2], sh.shadow_ambient});
    upload_v("_ArkAmbientEquator", {eq[0], eq[1], eq[2], sh.heightfield_enabled ? sh.contact_ao : 0.0f});
    upload_v("_ArkAmbientGround", {grd[0], grd[1], grd[2], sh.heightfield_enabled ? sh.local_occlusion : 0.0f});
    upload_v("_ArkDirLightScale", {lighting.dir_scale, lighting.spec_scale, lighting.tonemap_knee, lighting.exposure});
    upload_f("_ArkAreaScale", lighting.area_scale);
    upload_f("_ArkPointScale", lighting.point_scale);

    const std::size_t count = (std::min)(lighting.local_lights.size(), kMetaSlotIndex);
    upload_f("_ArkLightCount", static_cast<float>(count));
    out_lights_uploaded = static_cast<std::int32_t>(count);

    std::vector<Vector4> pos_rng(kMaxShaderLights, Vector4{0.0f, 0.0f, 0.0f, 1.0f});
    std::vector<Vector4> col_type(kMaxShaderLights, Vector4{0.0f, 0.0f, 0.0f, 2.0f});
    std::vector<Vector4> dir_w(kMaxShaderLights, Vector4{1.0f, 0.0f, 0.0f, 0.5f});
    std::vector<Vector4> up_h(kMaxShaderLights, Vector4{0.0f, 1.0f, 0.0f, 0.5f});

    auto srgb_to_lin = [](float c) noexcept -> float {
        return std::pow((std::max)(0.0f, c), 2.2f);
    };

    for (std::size_t i = 0; i < count; ++i) {
        const auto& l = lighting.local_lights[i];
        pos_rng[i] = {l.pos[0], l.pos[1], l.pos[2], (std::max)(0.1f, l.range)};
        col_type[i] = {
            srgb_to_lin(l.color[0]) * l.intensity,
            srgb_to_lin(l.color[1]) * l.intensity,
            srgb_to_lin(l.color[2]) * l.intensity,
            static_cast<float>(l.type),
        };
        if (l.type == 3) {
            dir_w[i] = {l.right[0], l.right[1], l.right[2], 0.5f * l.area_size[0]};
            up_h[i] = {l.up[0], l.up[1], l.up[2], 0.5f * l.area_size[1]};
        } else if (l.type == 0) {
            constexpr float kDeg2Rad = 0.017453292519943295f;
            const float cos_out = std::cos(l.spot_angle * 0.5f * kDeg2Rad);
            const float cos_in = std::cos(l.spot_angle * 0.35f * kDeg2Rad);
            dir_w[i] = {l.forward[0], l.forward[1], l.forward[2], cos_out};
            up_h[i] = {0.0f, 0.0f, 0.0f, cos_in};
        }
    }

    pos_rng[kMetaSlotIndex] = {hm.min_x, hm.min_y, hm.inv_span_x, hm.inv_span_y};
    col_type[kMetaSlotIndex] = {hm.base_lowland_z, hm.max_height, sh.shadow_tint[0], sh.shadow_tint[1]};
    dir_w[kMetaSlotIndex] = {
        sh.shadow_tint[2],
        sh.heightfield_enabled ? sh.macro_ao : 0.0f,
        sh.pcf_radius,
        (hm.enabled && sh.heightfield_enabled) ? 1.0f : 0.0f,
    };
    up_h[kMetaSlotIndex] = {hm.highlight_map_enabled ? 1.0f : 0.0f, 0.0f, 0.0f, 0.0f};

    const auto* prop_to_id = rt.FindBoundMethod(MethodId::ShaderPropertyToID);
    auto* vec4_cls = rt.FindClass("UnityEngine", "Vector4", "UnityEngine.CoreModule");
    auto upload_arr = [&](const char* name, const std::vector<Vector4>& data) {
        Object* s = rt.NewString(name);
        std::array<void*, 1> pa{s};
        std::int32_t id = UnboxOr<std::int32_t>(rt, rt.Call(nullptr, prop_to_id, pa), 0);
        Object* managed = CreatePinnedArray<Vector4>(rt, vec4_cls, data);
        std::array<void*, 2> a{&id, managed};
        rt.Call(nullptr, set_arr, a);
    };
    upload_arr("_ArkLightPosRange", pos_rng);
    upload_arr("_ArkLightColorType", col_type);
    upload_arr("_ArkLightDirW", dir_w);
    upload_arr("_ArkLightUpH", up_h);
}

void SeparableGaussianBlur2D(const std::vector<float>& src, std::vector<float>& dst,
                             int w, int h, int radius, float sigma) {
    dst.assign(static_cast<std::size_t>(w * h), 0.0f);
    if (radius <= 0 || sigma <= 0.001f) {
        dst = src;
        return;
    }
    std::vector<float> kernel(static_cast<std::size_t>(2 * radius + 1), 0.0f);
    float wsum = 0.0f;
    const float inv2s2 = 1.0f / (2.0f * sigma * sigma);
    for (int i = -radius; i <= radius; ++i) {
        const float kw = std::exp(-static_cast<float>(i * i) * inv2s2);
        kernel[static_cast<std::size_t>(i + radius)] = kw;
        wsum += kw;
    }
    for (float& kw : kernel) kw /= wsum;

    std::vector<float> tmp(static_cast<std::size_t>(w * h), 0.0f);
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            float acc = 0.0f;
            for (int k = -radius; k <= radius; ++k) {
                const int sx = (std::max)(0, (std::min)(w - 1, x + k));
                acc += src[static_cast<std::size_t>(y * w + sx)] * kernel[static_cast<std::size_t>(k + radius)];
            }
            tmp[static_cast<std::size_t>(y * w + x)] = acc;
        }
    }
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            float acc = 0.0f;
            for (int k = -radius; k <= radius; ++k) {
                const int sy = (std::max)(0, (std::min)(h - 1, y + k));
                acc += tmp[static_cast<std::size_t>(sy * w + x)] * kernel[static_cast<std::size_t>(k + radius)];
            }
            dst[static_cast<std::size_t>(y * w + x)] = acc;
        }
    }
}

}  // namespace

Object* LoadRealtimePbrShader(Runtime& rt, const CustomMapConfig& cfg,
                              MapAssetLibrary& assets, std::string* out_resolved_path) {
    if (!cfg.lighting.shader_bundle.empty()) {
        std::string load_path = cfg.lighting.shader_bundle;
        const auto raw_p = PathFromUtf8(cfg.lighting.shader_bundle);
        if (raw_p.is_relative()) {
            bool found_in_root = false;
            if (!cfg.asset_root.empty()) {
                found_in_root = IsRegularFileNoThrow(PathFromUtf8(cfg.asset_root) / raw_p);
            }
            if (!found_in_root && IsRegularFileNoThrow(raw_p)) {
                std::error_code ec;
                const auto abs_p = std::filesystem::absolute(raw_p, ec);
                if (!ec) load_path = PathToUtf8(abs_p);
            }
        }
        Object* sh = assets.LoadBundleAsset(rt, load_path, kRealtimeShaderAssetName);
        if (sh && out_resolved_path) *out_resolved_path = load_path;
        return sh;
    }

    std::optional<std::filesystem::path> found;
    for (const char* cwd_rel : {
             "assets/shaders/ark_scene_realtime_lights.ab",
             "ark-battle/assets/shaders/ark_scene_realtime_lights.ab",
         }) {
        const std::filesystem::path cand(cwd_rel);
        if (IsRegularFileNoThrow(cand)) {
            std::error_code ec;
            const auto abs_p = std::filesystem::absolute(cand, ec);
            found = ec ? cand : abs_p;
            break;
        }
    }
    if (!found && !cfg.asset_root.empty()) {
        found = SearchUpForRealtimeShader(PathFromUtf8(cfg.asset_root), 6);
    }
    if (!found) {
        if (const auto exe_dir = GetExecutableDirectory()) {
            found = SearchUpForRealtimeShader(*exe_dir, 6);
        }
    }
    if (!found) {
        std::error_code ec;
        const auto cwd = std::filesystem::current_path(ec);
        if (!ec && !cwd.empty()) found = SearchUpForRealtimeShader(cwd, 6);
    }
    if (!found) return nullptr;

    const std::string resolved_str = PathToUtf8(*found);
    Object* sh = assets.LoadBundleAsset(rt, resolved_str, kRealtimeShaderAssetName);
    if (sh && out_resolved_path) *out_resolved_path = resolved_str;
    return sh;
}

LightingApplyResult ApplyCustomMapLighting(Runtime& rt, Object* map, Object* custom_root,
                                           const CustomMapConfig& cfg) {
    LightingApplyResult res;
    res.exposure = cfg.lighting.exposure;
    ConfigureShadowQualitySettings(rt, cfg.lighting.shadows, res);

    const std::vector<Object*> search_roots = CollectLightSearchRoots(rt, map);
    std::vector<Object*> host_dir_lights;
    std::vector<Object*> active_host_dir_lights;
    Object* primary_dir = nullptr;
    float max_eff_direct = 0.0f;

    const auto* set_beh_enabled = rt.FindBoundMethod(MethodId::BehaviourSetEnabled);
    if (auto* light_cls = rt.TryFindClass("UnityEngine", "Light", "UnityEngine.CoreModule")) {
        Object* ltype_obj = rt.ClassTypeObject(light_cls);
        bool include_inactive = true;
        std::array<void*, 2> args{ltype_obj, &include_inactive};
        std::vector<Object*> seen_lights;

        for (Object* root_go : search_roots) {
            Object* lights_arr = rt.Call(root_go, rt.FindBoundMethod(MethodId::GameObjectGetComponentsInChildren), args);
            if (!lights_arr) continue;
            const std::size_t n = rt.ArrayLength(lights_arr);
            for (std::size_t i = 0; i < n; ++i) {
                Object* l = rt.ArrayGetValue(lights_arr, i);
                if (!l || std::find(seen_lights.begin(), seen_lights.end(), l) != seen_lights.end()) continue;
                seen_lights.push_back(l);

                const std::int32_t ltype = UnboxOr<std::int32_t>(rt, rt.Call(l, "get_type"), -1);
                if (ltype != kLightTypeDirectional) continue;

                Object* ltf = rt.Call(l, "get_transform");
                if (custom_root && IsDescendantOfTransform(rt, ltf, custom_root)) continue;

                host_dir_lights.push_back(l);

                Object* lgo = rt.Call(l, "get_gameObject");
                if (!lgo || !UnboxOr<bool>(rt, rt.Call(lgo, "get_activeInHierarchy"), false)) continue;

                const Color col = UnboxOr<Color>(rt, rt.Call(l, "get_color"), Color{1.0f, 1.0f, 1.0f, 1.0f});
                const float inten = UnboxOr<float>(rt, rt.Call(l, "get_intensity"), 1.0f);
                const float col_peak = (std::max)({col.r, col.g, col.b});
                if (col_peak < 0.01f || inten <= 0.001f) {
                    bool dis = false;
                    std::array<void*, 1> e_args{&dis};
                    rt.Call(l, set_beh_enabled, e_args);
                    continue;
                }

                active_host_dir_lights.push_back(l);
                const Vector3 fwd = ltf
                    ? UnboxOr<Vector3>(rt, rt.Call(ltf, rt.FindBoundMethod(MethodId::TransformGetForward)), Vector3{0, 0, 1})
                    : Vector3{0, 0, 1};
                const float eff = col_peak * inten * std::fabs(fwd.z);
                if (eff >= max_eff_direct) {
                    max_eff_direct = eff;
                    primary_dir = l;
                }
            }
        }
    }

    const bool replace_host_sun = cfg.lighting.has_explicit_sun && !cfg.lighting.use_host_sun;
    if (replace_host_sun) {
        for (Object* l : host_dir_lights) {
            bool dis = false;
            std::array<void*, 1> e_args{&dis};
            rt.Call(l, set_beh_enabled, e_args);
        }
        if (cfg.lighting.sun.intensity > 0.001f) {
            if (SpawnDirectionalLight(rt, "__CustomMapSunLight", custom_root, cfg.lighting.sun)) {
                ++res.spawned_lights;
            }
        }
        res.active_directional_lights = res.spawned_lights;
    } else {
        if (cfg.hide_baked_scene) {
            for (Object* l : active_host_dir_lights) {
                if (const auto* set_bo = rt.TryFindMethod(l, "set_bakingOutput", 1)) {
                    LightBakingOutputVal rt_out{-1, -1, 4, 0, false};
                    std::array<void*, 1> bo_args{&rt_out};
                    rt.Call(l, set_bo, bo_args);
                }
            }
        }
        if (primary_dir) {
            const std::int32_t cur_sh = UnboxOr<std::int32_t>(rt, rt.Call(primary_dir, "get_shadows"), 0);
            if (cur_sh == kLightShadowsNone) {
                std::int32_t soft = kLightShadowsSoft;
                std::array<void*, 1> s_args{&soft};
                rt.Call(primary_dir, "set_shadows", s_args);
            }
            float strength = cfg.shadow_strength;
            float bias = 0.025f;
            float normal_bias = 0.12f;
            std::array<void*, 1> st_args{&strength};
            std::array<void*, 1> b_args{&bias};
            std::array<void*, 1> nb_args{&normal_bias};
            rt.Call(primary_dir, "set_shadowStrength", st_args);
            rt.Call(primary_dir, "set_shadowBias", b_args);
            rt.Call(primary_dir, "set_shadowNormalBias", nb_args);
        }
        res.active_directional_lights = static_cast<std::int32_t>(active_host_dir_lights.size());
    }

    if (cfg.lighting.has_fill_light && cfg.lighting.fill_light.intensity > 0.001f) {
        if (SpawnDirectionalLight(rt, "__CustomMapFillLight", custom_root, cfg.lighting.fill_light)) {
            ++res.spawned_lights;
            ++res.active_directional_lights;
        }
    }
    if (cfg.lighting.has_rim_light && cfg.lighting.rim_light.intensity > 0.001f) {
        if (SpawnDirectionalLight(rt, "__CustomMapRimLight", custom_root, cfg.lighting.rim_light)) {
            ++res.spawned_lights;
            ++res.active_directional_lights;
        }
    }

    // Sync Unity RenderSettings Trilight ambient & optional fog so Spine operators & water match RealtimePbr.
    if (auto* rs_cls = rt.TryFindClass("UnityEngine", "RenderSettings", "UnityEngine.CoreModule")) {
        if (const auto* set_am = rt.TryFindMethod(rs_cls, "set_ambientMode", 1, true)) {
            std::int32_t trilight = 1;  // AmbientMode.Trilight
            std::array<void*, 1> ma{&trilight};
            rt.Call(nullptr, set_am, ma);
        }
        if (const auto* set_ai = rt.TryFindMethod(rs_cls, "set_ambientIntensity", 1, true)) {
            float one = 1.0f;
            std::array<void*, 1> ia{&one};
            rt.Call(nullptr, set_ai, ia);
        }

        const auto sky_v = cfg.lighting.ambient.ambient_sky.value_or(std::array<float, 3>{0.35f, 0.38f, 0.44f});
        const auto eq_v = cfg.lighting.ambient.ambient_equator.value_or(std::array<float, 3>{0.28f, 0.30f, 0.36f});
        const auto gr_v = cfg.lighting.ambient.ambient_ground.value_or(std::array<float, 3>{0.20f, 0.22f, 0.26f});
        Color sky{sky_v[0], sky_v[1], sky_v[2], 1.0f};
        Color eq{eq_v[0], eq_v[1], eq_v[2], 1.0f};
        Color gr{gr_v[0], gr_v[1], gr_v[2], 1.0f};
        if (const auto* m = rt.TryFindMethod(rs_cls, "set_ambientSkyColor", 1, true)) {
            std::array<void*, 1> a{&sky}; rt.Call(nullptr, m, a);
        }
        if (const auto* m = rt.TryFindMethod(rs_cls, "set_ambientEquatorColor", 1, true)) {
            std::array<void*, 1> a{&eq}; rt.Call(nullptr, m, a);
        }
        if (const auto* m = rt.TryFindMethod(rs_cls, "set_ambientGroundColor", 1, true)) {
            std::array<void*, 1> a{&gr}; rt.Call(nullptr, m, a);
        }

        if (cfg.lighting.ambient.fog_enabled.has_value()) {
            if (const auto* m = rt.TryFindMethod(rs_cls, "set_fog", 1, true)) {
                bool fe = *cfg.lighting.ambient.fog_enabled;
                std::array<void*, 1> a{&fe}; rt.Call(nullptr, m, a);
            }
            if (cfg.lighting.ambient.fog_color.has_value()) {
                if (const auto* m = rt.TryFindMethod(rs_cls, "set_fogColor", 1, true)) {
                    const auto fc_v = *cfg.lighting.ambient.fog_color;
                    Color fc{fc_v[0], fc_v[1], fc_v[2], 1.0f};
                    std::array<void*, 1> a{&fc}; rt.Call(nullptr, m, a);
                }
            }
            if (cfg.lighting.ambient.fog_density.has_value()) {
                if (const auto* m = rt.TryFindMethod(rs_cls, "set_fogDensity", 1, true)) {
                    float fd = *cfg.lighting.ambient.fog_density;
                    std::array<void*, 1> a{&fd}; rt.Call(nullptr, m, a);
                }
            }
        }
    }

    HeightfieldMeta initial_hm;
    UploadRealtimePbrGlobals(rt, cfg.lighting, initial_hm, res.local_lights_uploaded);
    ApplyFallbackCameraBackground(rt, cfg);
    return res;
}

void FinalizeRealtimeShadowsAndOcclusion(Runtime& rt,
                                         Object* custom_root_go,
                                         const MapGridSnapshot& grid,
                                         const MapTopology& topo,
                                         const CustomMapConfig& cfg,
                                         il2cpp::ScopedUnityObject& io_heightmap,
                                         LightingApplyResult& io_res) {
    if (grid.width <= 0 || grid.height <= 0 || grid.cells.empty()) return;

    const auto& sh = cfg.lighting.shadows;
    const int hm_size = ((std::max)(grid.width, grid.height) > 20) ? 256 : 128;
    constexpr float kPadTiles = 4.0f;
    constexpr float kMaxHeight = 4.0f;

    float min_x = 1e9f, max_x = -1e9f;
    float min_y = 1e9f, max_y = -1e9f;
    for (const auto& cell : grid.cells) {
        min_x = (std::min)(min_x, cell.world_x);
        max_x = (std::max)(max_x, cell.world_x);
        min_y = (std::min)(min_y, cell.world_y);
        max_y = (std::max)(max_y, cell.world_y);
    }
    min_x -= (0.5f + kPadTiles);
    max_x += (0.5f + kPadTiles);
    min_y -= (0.5f + kPadTiles);
    max_y += (0.5f + kPadTiles);
    const float span_x = (std::max)(1.0f, max_x - min_x);
    const float span_y = (std::max)(1.0f, max_y - min_y);
    const float inv_span_x = 1.0f / span_x;
    const float inv_span_y = 1.0f / span_y;

    std::vector<float> hgrid(static_cast<std::size_t>(hm_size * hm_size), 0.0f);
    auto raster_rect_max = [&](float x0, float y0, float x1, float y1, float val) {
        if (val <= 0.001f || x1 <= x0 || y1 <= y0) return;
        const int ix0 = (std::max)(0, static_cast<int>(std::floor((x0 - min_x) * inv_span_x * hm_size)));
        const int ix1 = (std::min)(hm_size - 1, static_cast<int>(std::ceil((x1 - min_x) * inv_span_x * hm_size) - 1));
        const int iy0 = (std::max)(0, static_cast<int>(std::floor((y0 - min_y) * inv_span_y * hm_size)));
        const int iy1 = (std::min)(hm_size - 1, static_cast<int>(std::ceil((y1 - min_y) * inv_span_y * hm_size) - 1));
        for (int y = iy0; y <= iy1; ++y) {
            for (int x = ix0; x <= ix1; ++x) {
                float& dst = hgrid[static_cast<std::size_t>(y * hm_size + x)];
                if (val > dst) dst = val;
            }
        }
    };

    // Pass 1: Authoritative live grid topology.
    for (std::size_t i = 0; i < grid.cells.size() && i < topo.cells.size(); ++i) {
        const auto& cell = topo.cells[i];
        if (cell.kind == CellKind::Void || cell.kind == CellKind::Pit) continue;
        const float elev = (std::max)(0.0f, topo.base_lowland_z - cell.top_z);
        if (elev <= 0.05f) continue;
        const float hnorm = (std::min)(1.0f, elev / kMaxHeight);
        const auto& in = grid.cells[i];
        raster_rect_max(in.world_x - 0.48f, in.world_y - 0.48f, in.world_x + 0.48f, in.world_y + 0.48f, hnorm);
    }

    // Pass 2: Inspect live enabled opaque/cutout MeshRenderers under __CustomMapRoot.
    auto* mr_cls = rt.TryFindClass("UnityEngine", "MeshRenderer", "UnityEngine.CoreModule");
    if (mr_cls && custom_root_go) {
        Object* mr_type = rt.ClassTypeObject(mr_cls);
        bool inc_inactive = false;
        std::array<void*, 2> gc_args{mr_type, &inc_inactive};
        const auto* get_comps = rt.FindBoundMethod(MethodId::GameObjectGetComponentsInChildren);
        const auto* get_en = rt.FindBoundMethod(MethodId::RendererGetEnabled);
        const auto* get_mat = rt.FindBoundMethod(MethodId::RendererGetSharedMaterial);
        const auto* get_rq = rt.FindBoundMethod(MethodId::MaterialGetRenderQueue);
        const auto* set_cast = rt.FindBoundMethod(MethodId::RendererSetShadowCastingMode);
        const auto* get_bounds = rt.TryFindMethod(mr_cls, "get_bounds", 0, false);
        const auto* get_scm = rt.TryFindMethod(mr_cls, "get_shadowCastingMode", 0, false);

        if (Object* arr = rt.Call(custom_root_go, get_comps, gc_args)) {
            const std::size_t n = rt.ArrayLength(arr);
            for (std::size_t i = 0; i < n; ++i) {
                Object* mr = rt.ArrayGetValue(arr, i);
                if (!mr || !UnboxOr<bool>(rt, rt.Call(mr, get_en), false)) continue;

                std::int32_t rq = 2000;
                if (Object* mat = rt.Call(mr, get_mat)) {
                    rq = UnboxOr<std::int32_t>(rt, rt.Call(mat, get_rq), 2000);
                }
                if (rq > 2500 || !get_bounds) continue;

                const UnityBoundsVal b = UnboxOr<UnityBoundsVal>(rt, rt.Call(mr, get_bounds), UnityBoundsVal{});
                const float size_x = b.extents.x * 2.0f;
                const float size_y = b.extents.y * 2.0f;
                const float size_z = b.extents.z * 2.0f;
                if (size_x <= 0.05f || size_y <= 0.05f) continue;
                if (size_x > 14.0f && size_y > 14.0f && size_z < 0.35f) continue;

                const float top_z = b.center.z - b.extents.z;
                const float bot_z = b.center.z + b.extents.z;
                const float height_above = topo.base_lowland_z - top_z;
                if (height_above < 0.22f) continue;

                if (sh.cast_from_backdrop && get_scm) {
                    const std::int32_t cur_mode = UnboxOr<std::int32_t>(rt, rt.Call(mr, get_scm), 0);
                    if (cur_mode == 0) {
                        std::int32_t on_mode = 1;  // ShadowCastingMode.On
                        std::array<void*, 1> sc{&on_mode};
                        rt.Call(mr, set_cast, sc);
                        ++io_res.shadow_casters_upgraded;
                    }
                }

                if (bot_z >= topo.base_lowland_z - 0.45f && !(size_x > 10.5f && size_y > 10.5f)) {
                    const float eff_h = (std::min)(kMaxHeight, height_above);
                    const float hnorm = (std::min)(1.0f, eff_h / kMaxHeight);
                    const float inset = (std::min)(0.08f, (std::min)(b.extents.x, b.extents.y) * 0.25f);
                    raster_rect_max(b.center.x - b.extents.x + inset,
                                    b.center.y - b.extents.y + inset,
                                    b.center.x + b.extents.x - inset,
                                    b.center.y + b.extents.y - inset,
                                    hnorm);
                }
            }
        }
    }

    // Pass 3: Keep open flat playable roads crisp.
    for (std::size_t i = 0; i < grid.cells.size() && i < topo.cells.size(); ++i) {
        const auto& cell = topo.cells[i];
        if (cell.kind != CellKind::Lowland) continue;
        if (!cell.is_deployable && !cell.is_floor) continue;
        const float elev = (std::max)(0.0f, topo.base_lowland_z - cell.top_z);
        if (elev > 0.12f) continue;
        const auto& in = grid.cells[i];
        const int ix0 = (std::max)(0, static_cast<int>(std::floor((in.world_x - 0.34f - min_x) * inv_span_x * hm_size)));
        const int ix1 = (std::min)(hm_size - 1, static_cast<int>(std::ceil((in.world_x + 0.34f - min_x) * inv_span_x * hm_size) - 1));
        const int iy0 = (std::max)(0, static_cast<int>(std::floor((in.world_y - 0.34f - min_y) * inv_span_y * hm_size)));
        const int iy1 = (std::min)(hm_size - 1, static_cast<int>(std::ceil((in.world_y + 0.34f - min_y) * inv_span_y * hm_size) - 1));
        for (int y = iy0; y <= iy1; ++y) {
            for (int x = ix0; x <= ix1; ++x) {
                hgrid[static_cast<std::size_t>(y * hm_size + x)] = 0.0f;
            }
        }
    }

    // Pass 4: Dual-scale separable Gaussian blurs -> G (Contact AO) & B (Macro AO).
    std::vector<float> tight_blur;
    std::vector<float> wide_blur;
    SeparableGaussianBlur2D(hgrid, tight_blur, hm_size, hm_size, 4, 2.0f);
    SeparableGaussianBlur2D(hgrid, wide_blur, hm_size, hm_size, 12, 6.0f);

    std::vector<native::Color32> px(static_cast<std::size_t>(hm_size * hm_size));
    for (std::size_t i = 0; i < px.size(); ++i) {
        px[i] = native::Color32{
            ToByte(hgrid[i]),
            ToByte(tight_blur[i]),
            ToByte(wide_blur[i]),
            static_cast<std::uint8_t>(hgrid[i] > 0.04f ? 255 : 0),
        };
    }

    io_heightmap.Reset(&rt);

    Object* hm_tex = CreateRgba32Texture(rt, "__ArkHeightMapTex", hm_size, hm_size, px, true, true);
    HeightfieldMeta meta;
    meta.min_x = min_x;
    meta.min_y = min_y;
    meta.inv_span_x = inv_span_x;
    meta.inv_span_y = inv_span_y;
    meta.base_lowland_z = topo.base_lowland_z;
    meta.max_height = kMaxHeight;
    meta.enabled = false;
    meta.highlight_map_enabled = io_res.highlight_map_enabled;

    if (hm_tex) {
        io_heightmap.Reset(rt, hm_tex);
        Object* pn = rt.NewString("_ArkHeightMap");
        std::array<void*, 1> pa{pn};
        std::int32_t prop_id = UnboxOr<std::int32_t>(
            rt, rt.Call(nullptr, rt.FindBoundMethod(MethodId::ShaderPropertyToID), pa), 0);
        std::array<void*, 2> sa{&prop_id, hm_tex};
        rt.Call(nullptr, rt.FindBoundMethod(MethodId::ShaderSetGlobalTextureById), sa);
        meta.enabled = sh.heightfield_enabled;
        io_res.heightfield_uploaded = meta.enabled;
        io_res.heightfield_size = meta.enabled ? hm_size : 0;
    }

    std::int32_t lights_cnt = io_res.local_lights_uploaded;
    UploadRealtimePbrGlobals(rt, cfg.lighting, meta, lights_cnt);
    io_res.local_lights_uploaded = lights_cnt;
}

void ApplyRuntimeLightingOverride(Runtime& rt,
                                  const MapLightingSpec& base_lighting,
                                  bool has_exposure,
                                  float exposure,
                                  bool has_dir_color,
                                  const std::array<float, 3>& dir_color,
                                  bool has_dir_intensity,
                                  float dir_intensity,
                                  bool has_ambient_scale,
                                  float ambient_scale) {
    if (has_dir_color || has_dir_intensity) {
        auto* light_cls = rt.TryFindClass("UnityEngine", "Light", "UnityEngine.CoreModule");
        auto* res_cls = rt.TryFindClass("UnityEngine", "Resources", "UnityEngine.CoreModule");
        if (light_cls && res_cls) {
            if (const auto* find_all = rt.TryFindMethod(res_cls, "FindObjectsOfTypeAll", 1, true)) {
                Object* lt = rt.ClassTypeObject(light_cls);
                std::array<void*, 1> a{lt};
                if (Object* arr = rt.Call(nullptr, find_all, a)) {
                    const std::size_t n = rt.ArrayLength(arr);
                    for (std::size_t i = 0; i < n; ++i) {
                        Object* l = rt.ArrayGetValue(arr, i);
                        if (!l) continue;
                        if (UnboxOr<std::int32_t>(rt, rt.Call(l, "get_type"), -1) != kLightTypeDirectional) continue;
                        if (!UnboxOr<bool>(rt, rt.Call(l, "get_enabled"), false)) continue;
                        Object* lgo = rt.Call(l, "get_gameObject");
                        if (!lgo || !UnboxOr<bool>(rt, rt.Call(lgo, "get_activeInHierarchy"), false)) continue;
                        if (has_dir_color) {
                            Color c{dir_color[0], dir_color[1], dir_color[2], 1.0f};
                            std::array<void*, 1> ca{&c};
                            rt.Call(l, "set_color", ca);
                        }
                        if (has_dir_intensity) {
                            float inten = dir_intensity;
                            std::array<void*, 1> ia{&inten};
                            rt.Call(l, "set_intensity", ia);
                        }
                    }
                }
            }
        }
    }

    const auto* set_vec = rt.FindBoundMethod(MethodId::ShaderSetGlobalVector);
    auto upload_v4 = [&](const char* prop, std::array<float, 4> v) {
        Object* pn = rt.NewString(prop);
        Vector4 v4{v[0], v[1], v[2], v[3]};
        std::array<void*, 2> sa{pn, &v4};
        rt.Call(nullptr, set_vec, sa);
    };

    if (has_exposure) {
        upload_v4("_ArkDirLightScale", {
            base_lighting.dir_scale,
            base_lighting.spec_scale,
            base_lighting.tonemap_knee,
            exposure,
        });
    }
    if (has_ambient_scale) {
        const auto& sh = base_lighting.shadows;
        const auto sky = base_lighting.ambient.ambient_sky.value_or(std::array<float, 3>{0.48f, 0.54f, 0.64f});
        const auto eq = base_lighting.ambient.ambient_equator.value_or(std::array<float, 3>{0.36f, 0.39f, 0.44f});
        const auto grd = base_lighting.ambient.ambient_ground.value_or(std::array<float, 3>{0.22f, 0.23f, 0.26f});
        upload_v4("_ArkAmbientSky", {sky[0] * ambient_scale, sky[1] * ambient_scale, sky[2] * ambient_scale, sh.shadow_ambient});
        upload_v4("_ArkAmbientEquator", {eq[0] * ambient_scale, eq[1] * ambient_scale, eq[2] * ambient_scale, sh.heightfield_enabled ? sh.contact_ao : 0.0f});
        upload_v4("_ArkAmbientGround", {grd[0] * ambient_scale, grd[1] * ambient_scale, grd[2] * ambient_scale, sh.heightfield_enabled ? sh.local_occlusion : 0.0f});
    }
}

}  // namespace ark::engine::custom_map
