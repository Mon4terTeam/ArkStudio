#include "unity_graphics.h"

#include "custom_map_util.h"
#include "../il2cpp_helpers.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstring>
#include <string>

namespace ark::engine::custom_map {
namespace {

using il2cpp::Object;
using il2cpp::Runtime;
using native::Color;
using native::Color32;
using native::MethodId;
using native::Rect;
using native::Vector3;

constexpr std::int32_t kShadowOff = 0;
constexpr std::int32_t kShadowOn = 1;
constexpr std::int32_t kRtFormatArgb32 = 0;
constexpr std::int32_t kRtReadWriteSrgb = 2;

std::int32_t g_last_mesh_index_format = -1;

Object* AddUnityComponent(Runtime& rt, Object* go, il2cpp::Class* comp_cls) {
    if (!go || !comp_cls) return nullptr;
    Object* sys_type = rt.ClassTypeObject(comp_cls);
    std::array<void*, 1> args{sys_type};
    return rt.Call(go, rt.FindBoundMethod(MethodId::AddComponent), args);
}

template <typename T>
std::vector<T> ReadPinnedArray(Runtime& rt, Object* arr) {
    if (!arr) return {};
    const std::size_t len = rt.ArrayLength(arr);
    if (len == 0) return {};
    std::vector<T> out(len);
    unity::ScopedPinnedArray pinned(rt, arr);
    std::memcpy(out.data(), pinned.Data(), len * sizeof(T));
    return out;
}

struct ScopedTempRenderTexture final {
    Runtime& rt;
    Object* obj = nullptr;
    ScopedTempRenderTexture(Runtime& r, Object* rt_obj) noexcept : rt(r), obj(rt_obj) {}
    ~ScopedTempRenderTexture() noexcept {
        if (!obj) return;
        try {
            std::array<void*, 1> rel_args{obj};
            rt.Call(nullptr, rt.FindBoundMethod(MethodId::RenderTextureReleaseTemporary), rel_args);
        } catch (...) {}
    }
    ScopedTempRenderTexture(const ScopedTempRenderTexture&) = delete;
    ScopedTempRenderTexture& operator=(const ScopedTempRenderTexture&) = delete;
};

}  // namespace

Object* CreatePinnedValueArray(Runtime& rt,
                               il2cpp::Class* element_cls,
                               const void* src_bytes,
                               std::size_t element_count,
                               std::size_t element_size) {
    Object* arr = rt.NewArray(element_cls, element_count);
    if (element_count == 0 || !src_bytes) return arr;
    unity::ScopedPinnedArray pinned(rt, arr);
    std::memcpy(pinned.Data(), src_bytes, element_count * element_size);
    return arr;
}

Object* CreateGameObject(Runtime& rt, std::string_view name, Object* parent_transform) {
    auto* go_cls = rt.FindClass("UnityEngine", "GameObject", "UnityEngine.CoreModule");
    Object* go = rt.New(go_cls, false);
    Object* managed_name = rt.NewString(name);
    std::array<void*, 1> ctor_args{managed_name};
    rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectCtorName), ctor_args);

    if (parent_transform) {
        Object* tf = rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
        bool world_stays = false;
        std::array<void*, 2> p_args{parent_transform, &world_stays};
        rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetParent), p_args);
    }
    return go;
}

std::string UnityObjectName(Runtime& rt, Object* obj) {
    if (!obj) return {};
    if (const auto* getter = rt.TryFindMethod(obj, "get_name", 0)) {
        return ReadStrOr(rt, rt.Call(obj, getter));
    }
    return {};
}

Object* GetRootTransform(Runtime& rt, Object* transform) {
    if (!transform) return nullptr;
    Object* cur = transform;
    const auto* get_parent = rt.FindBoundMethod(MethodId::TransformGetParent);
    for (int depth = 0; depth < 32; ++depth) {
        Object* p = rt.Call(cur, get_parent);
        if (!p) break;
        cur = p;
    }
    return cur;
}

bool IsDescendantOfTransform(Runtime& rt, Object* tf, Object* ancestor, int max_depth) {
    if (!tf || !ancestor) return false;
    const auto* get_parent = rt.FindBoundMethod(MethodId::TransformGetParent);
    Object* cur = tf;
    for (int depth = 0; depth < max_depth && cur; ++depth) {
        if (cur == ancestor) return true;
        cur = rt.Call(cur, get_parent);
    }
    return false;
}

std::int32_t LastProceduralMeshIndexFormat() noexcept {
    return g_last_mesh_index_format;
}

Object* CreateUnityMesh(Runtime& rt, std::string_view name, const MeshData& data) {
    auto* mesh_cls = rt.FindClass("UnityEngine", "Mesh", "UnityEngine.CoreModule");
    Object* mesh = rt.New(mesh_cls, false);
    rt.Call(mesh, rt.FindBoundMethod(MethodId::MeshCtor));

    if (!name.empty()) {
        Object* mname = rt.NewString(name);
        std::array<void*, 1> nargs{mname};
        rt.Call(mesh, "set_name", nargs);
    }

    // Upgrade procedural meshes to 32-bit indices (UnityEngine.Rendering.IndexFormat.UInt32 = 1)
    // via UnityPlayer's native icall (the managed wrapper is IL2CPP-stripped in PC 2.8.01),
    // preventing 16-bit index wrap-around on giant merged 32x20 / 48x32 custom maps.
    using SetIndexFormatFn = void (*)(Object*, std::int32_t);
    using GetIndexFormatFn = std::int32_t (*)(Object*);
    static SetIndexFormatFn s_set_index_format = nullptr;
    static GetIndexFormatFn s_get_index_format = nullptr;
    static bool s_resolved_index_format = false;
    if (!s_resolved_index_format) {
        s_resolved_index_format = true;
        s_set_index_format = reinterpret_cast<SetIndexFormatFn>(
            rt.TryResolveICall("UnityEngine.Mesh::set_indexFormat"));
        s_get_index_format = reinterpret_cast<GetIndexFormatFn>(
            rt.TryResolveICall("UnityEngine.Mesh::get_indexFormat"));
    }
    if (s_set_index_format) {
        s_set_index_format(mesh, 1);  // IndexFormat.UInt32
    }
    if (s_get_index_format) {
        g_last_mesh_index_format = s_get_index_format(mesh);
    }

    auto* vec3_cls = rt.FindClass("UnityEngine", "Vector3", "UnityEngine.CoreModule");
    auto* vec2_cls = rt.FindClass("UnityEngine", "Vector2", "UnityEngine.CoreModule");
    auto* col32_cls = rt.FindClass("UnityEngine", "Color32", "UnityEngine.CoreModule");
    auto* int32_cls = rt.FindClass("System", "Int32", "mscorlib");

    Object* verts = CreatePinnedArray<Vector3>(rt, vec3_cls, data.positions);
    std::array<void*, 1> v_args{verts};
    rt.Call(mesh, rt.FindBoundMethod(MethodId::MeshSetVertices), v_args);

    if (data.normals.size() == data.positions.size()) {
        Object* norms = CreatePinnedArray<Vector3>(rt, vec3_cls, data.normals);
        std::array<void*, 1> n_args{norms};
        rt.Call(mesh, rt.FindBoundMethod(MethodId::MeshSetNormals), n_args);
    }
    if (data.uvs.size() == data.positions.size()) {
        Object* uvs = CreatePinnedArray<native::Vector2>(rt, vec2_cls, data.uvs);
        std::array<void*, 1> u_args{uvs};
        rt.Call(mesh, rt.FindBoundMethod(MethodId::MeshSetUv), u_args);
    }
    if (data.colors.size() == data.positions.size()) {
        Object* cols = CreatePinnedArray<Color32>(rt, col32_cls, data.colors);
        std::array<void*, 1> c_args{cols};
        rt.Call(mesh, rt.FindBoundMethod(MethodId::MeshSetColors32), c_args);
    }

    Object* tris = CreatePinnedArray<std::int32_t>(rt, int32_cls, data.triangles);
    std::array<void*, 1> t_args{tris};
    rt.Call(mesh, rt.FindBoundMethod(MethodId::MeshSetTriangles), t_args);

    if (data.normals.size() != data.positions.size()) {
        rt.Call(mesh, rt.FindBoundMethod(MethodId::MeshRecalculateNormals));
    }
    if (data.uvs.size() == data.positions.size()) {
        rt.Call(mesh, rt.FindBoundMethod(MethodId::MeshRecalculateTangents));
    }
    rt.Call(mesh, rt.FindBoundMethod(MethodId::MeshRecalculateBounds));
    bool mark_non_readable = false;
    std::array<void*, 1> up_args{&mark_non_readable};
    rt.Call(mesh, rt.FindBoundMethod(MethodId::MeshUploadMeshData), up_args);
    return mesh;
}

Object* CreateRgba32Texture(Runtime& rt, std::string_view name,
                            int width, int height,
                            std::span<const Color32> pixels,
                            bool clamp_wrap, bool linear) {
    auto* tex_cls = rt.FindClass("UnityEngine", "Texture2D", "UnityEngine.CoreModule");
    Object* tex = rt.New(tex_cls, false);
    std::int32_t w = width;
    std::int32_t h = height;
    std::int32_t fmt = unity::kTextureFormatRgba32;
    bool mip_chain = !clamp_wrap;
    bool is_linear = linear;
    std::array<void*, 5> ctor_args{&w, &h, &fmt, &mip_chain, &is_linear};
    rt.Call(tex, rt.FindBoundMethod(MethodId::Texture2DCtorFormat), ctor_args);

    if (!name.empty()) {
        Object* tname = rt.NewString(name);
        std::array<void*, 1> nargs{tname};
        rt.Call(tex, "set_name", nargs);
    }

    auto* col32_cls = rt.FindClass("UnityEngine", "Color32", "UnityEngine.CoreModule");
    Object* px_arr = CreatePinnedArray<Color32>(rt, col32_cls, pixels);
    std::array<void*, 1> px_args{px_arr};
    rt.Call(tex, rt.FindBoundMethod(MethodId::Texture2DSetPixels32), px_args);

    std::int32_t filter = unity::kFilterModeBilinear;
    std::array<void*, 1> f_args{&filter};
    rt.Call(tex, rt.FindBoundMethod(MethodId::TextureSetFilterMode), f_args);

    std::int32_t wrap = clamp_wrap ? unity::kWrapModeClamp : unity::kWrapModeRepeat;
    std::array<void*, 1> w_args{&wrap};
    rt.Call(tex, rt.FindBoundMethod(MethodId::TextureSetWrapMode), w_args);

    bool update_mips = mip_chain;
    bool make_non_readable = false;
    std::array<void*, 2> apply_args{&update_mips, &make_non_readable};
    rt.Call(tex, rt.FindBoundMethod(MethodId::Texture2DApply), apply_args);
    return tex;
}

std::vector<Color32> SampleTextureViaGpu(Runtime& rt, Object* src_tex, int sample_size) {
    if (!src_tex) return {};
    const int s = (std::max)(8, (std::min)(sample_size, 128));
    std::int32_t w = s, h = s, depth = 0, rt_fmt = kRtFormatArgb32, rt_rw = kRtReadWriteSrgb;
    std::array<void*, 5> rt_args{&w, &h, &depth, &rt_fmt, &rt_rw};
    Object* tmp_rt_obj = rt.Call(nullptr, rt.FindBoundMethod(MethodId::RenderTextureGetTemporaryFormat), rt_args);
    if (!tmp_rt_obj) return {};
    ScopedTempRenderTexture tmp_rt(rt, tmp_rt_obj);
    unity::ScopedActiveRenderTexture active_rt(rt);

    std::array<void*, 2> blit_args{src_tex, tmp_rt.obj};
    rt.Call(nullptr, rt.FindBoundMethod(MethodId::GraphicsBlit), blit_args);
    active_rt.Set(tmp_rt.obj);

    auto* tex_cls = rt.FindClass("UnityEngine", "Texture2D", "UnityEngine.CoreModule");
    Object* tmp_tex_obj = rt.New(tex_cls, false);
    std::int32_t fmt = unity::kTextureFormatRgba32;
    bool mip = false, lin = false;
    std::array<void*, 5> ctor_args{&w, &h, &fmt, &mip, &lin};
    rt.Call(tmp_tex_obj, rt.FindBoundMethod(MethodId::Texture2DCtorFormat), ctor_args);
    il2cpp::ScopedUnityObject tmp_tex(rt, tmp_tex_obj);

    Rect rc{0.0f, 0.0f, static_cast<float>(s), static_cast<float>(s)};
    std::int32_t dx = 0, dy = 0;
    std::array<void*, 3> rp_args{&rc, &dx, &dy};
    rt.Call(tmp_tex_obj, rt.FindBoundMethod(MethodId::Texture2DReadPixels), rp_args);

    bool um = false, nr = false;
    std::array<void*, 2> ap_args{&um, &nr};
    rt.Call(tmp_tex_obj, rt.FindBoundMethod(MethodId::Texture2DApply), ap_args);

    Object* px_arr = rt.Call(tmp_tex_obj, rt.FindBoundMethod(MethodId::Texture2DGetPixels32));
    return ReadPinnedArray<Color32>(rt, px_arr);
}

Object* CompositeEmissionOntoAlbedo(Runtime& rt,
                                    Object* albedo_tex,
                                    Object* emission_tex,
                                    std::array<float, 3> emission_color) {
    if (!albedo_tex || !emission_tex) return albedo_tex;
    const auto aw = UnboxOr<std::int32_t>(rt, rt.Call(albedo_tex, rt.FindBoundMethod(MethodId::TextureGetWidth)), 0);
    const auto ah = UnboxOr<std::int32_t>(rt, rt.Call(albedo_tex, rt.FindBoundMethod(MethodId::TextureGetHeight)), 0);
    const auto ew = UnboxOr<std::int32_t>(rt, rt.Call(emission_tex, rt.FindBoundMethod(MethodId::TextureGetWidth)), 0);
    const auto eh = UnboxOr<std::int32_t>(rt, rt.Call(emission_tex, rt.FindBoundMethod(MethodId::TextureGetHeight)), 0);
    if (aw <= 0 || ah <= 0 || ew <= 0 || eh <= 0) return albedo_tex;

    auto apx = ReadPinnedArray<Color32>(rt, rt.Call(albedo_tex, rt.FindBoundMethod(MethodId::Texture2DGetPixels32)));
    auto epx = ReadPinnedArray<Color32>(rt, rt.Call(emission_tex, rt.FindBoundMethod(MethodId::Texture2DGetPixels32)));
    if (apx.size() != static_cast<std::size_t>(aw * ah) ||
        epx.size() != static_cast<std::size_t>(ew * eh)) {
        return albedo_tex;
    }

    const float er = emission_color[0];
    const float eg = emission_color[1];
    const float eb = emission_color[2];
    for (int y = 0; y < ah; ++y) {
        const int ey = (eh == ah) ? y : (y * eh / ah);
        for (int x = 0; x < aw; ++x) {
            const int ex = (ew == aw) ? x : (x * ew / aw);
            const Color32 e = epx[static_cast<std::size_t>(ey * ew + ex)];
            if (e.r <= 2 && e.g <= 2 && e.b <= 2) continue;
            Color32& a = apx[static_cast<std::size_t>(y * aw + x)];
            const int nr = static_cast<int>(a.r) + static_cast<int>(static_cast<float>(e.r) * er * 1.15f);
            const int ng = static_cast<int>(a.g) + static_cast<int>(static_cast<float>(e.g) * eg * 1.15f);
            const int nb = static_cast<int>(a.b) + static_cast<int>(static_cast<float>(e.b) * eb * 1.15f);
            a.r = static_cast<std::uint8_t>((std::min)(255, nr));
            a.g = static_cast<std::uint8_t>((std::min)(255, ng));
            a.b = static_cast<std::uint8_t>((std::min)(255, nb));
        }
    }
    return CreateRgba32Texture(rt, "__CompositedAlbedoEm", aw, ah, apx, false, false);
}

Object* CloneSceneShaderMaterial(Runtime& rt, Object* source_mat, Object* albedo_tex,
                                 Color color_tint, std::string_view shader_override,
                                 Object* fallback_shader) {
    Object* shader = nullptr;
    const auto* find_sh = rt.FindBoundMethod(MethodId::ShaderFind);
    if (!shader_override.empty()) {
        Object* s = rt.NewString(shader_override);
        std::array<void*, 1> args{s};
        shader = rt.Call(nullptr, find_sh, args);
    }
    if (!shader && source_mat) {
        shader = rt.Call(source_mat, rt.FindBoundMethod(MethodId::MaterialGetShader));
    }
    if (!shader && fallback_shader) {
        shader = fallback_shader;
    }
    if (!shader) {
        for (const char* sh_name : {
                 "Torappu/Scene/Standard",
                 "Torappu/Scene/StandardBloom",
                 "Torappu/Scene/StandardBloomAndWaving",
                 "Torappu/Scene/StandardRealtimeShadow",
                 "Torappu/Scene/StandardHighlight",
                 "Standard",
                 "Sprites/Default"}) {
            Object* s = rt.NewString(sh_name);
            std::array<void*, 1> args{s};
            shader = rt.Call(nullptr, find_sh, args);
            if (shader) break;
        }
    }
    if (!shader) return nullptr;

    auto* mat_cls = rt.FindClass("UnityEngine", "Material", "UnityEngine.CoreModule");
    Object* mat = rt.New(mat_cls, false);
    std::array<void*, 1> ctor_args{shader};
    rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialCtorShader), ctor_args);
    if (const auto* set_name = rt.TryFindMethod(mat, "set_name", 1)) {
        Object* mname = rt.NewString("__ArkCustomMat");
        std::array<void*, 1> mn_args{mname};
        rt.Call(mat, set_name, mn_args);
    }

    const auto* disable_kw = rt.FindBoundMethod(MethodId::MaterialDisableKeyword);
    for (const char* kw : {"HG_LIGHTMAP", "LIGHTMAP_ON", "DIRLIGHTMAP_COMBINED",
                           "SHADOWS_SHADOWMASK", "LIGHTMAP_SHADOW_MIXING", "_EMISSION",
                           "_NORMALMAP", "_METALLICGLOSSMAP", "_PARALLAXMAP", "_ALPHATEST_ON"}) {
        Object* s = rt.NewString(kw);
        std::array<void*, 1> kw_args{s};
        rt.Call(mat, disable_kw, kw_args);
    }

    const auto* has_prop = rt.FindBoundMethod(MethodId::MaterialHasPropertyByName);
    const auto* set_col = rt.FindBoundMethod(MethodId::MaterialSetColorByName);
    const auto* get_flt = rt.FindBoundMethod(MethodId::MaterialGetFloatByName);
    const auto* set_flt = rt.FindBoundMethod(MethodId::MaterialSetFloatByName);

    auto set_float_if = [&](const char* name, float val) {
        Object* p = rt.NewString(name);
        std::array<void*, 1> ha{p};
        if (UnboxOr<bool>(rt, rt.Call(mat, has_prop, ha), false)) {
            float v = val;
            std::array<void*, 2> sa{p, &v};
            rt.Call(mat, set_flt, sa);
        }
    };
    set_float_if("HG_LIGHTMAP", 0.0f);
    set_float_if("_Glossiness", 0.16f);
    set_float_if("_Metallic", 0.0f);
    set_float_if("_GlossMapScale", 0.16f);
    set_float_if("_ShadowStrength", 0.72f);
    set_float_if("_RealtimeShadowIntensity", 0.65f);
    set_float_if("_WaveScale", 0.0f);
    set_float_if("_Dissolve", 0.0f);
    set_float_if("_DissolveClip", 0.0f);

    if (source_mat) {
        const auto* get_col = rt.FindBoundMethod(MethodId::MaterialGetColorByName);
        for (const char* cp : {"_DarkColor", "_ShadowColor", "_HighlightColor", "_UnlitColor", "_AmbientColor",
                               "_FillColor", "_FresnelColor", "_SnowColor",
                               "_OutlineColor", "_OutlineColorOuter", "_SnowCtrl", "_SnowScaleOffset"}) {
            Object* p = rt.NewString(cp);
            std::array<void*, 1> ha{p};
            if (UnboxOr<bool>(rt, rt.Call(source_mat, has_prop, ha), false) &&
                UnboxOr<bool>(rt, rt.Call(mat, has_prop, ha), false)) {
                Color c = UnboxOr<Color>(rt, rt.Call(source_mat, get_col, ha), Color{0, 0, 0, 1});
                std::array<void*, 2> sa{p, &c};
                rt.Call(mat, set_col, sa);
            }
        }
        for (const char* fp : {"_DarkIntensity", "_DarkStrength", "_HighlightIntensity", "_ShadowIntensity",
                               "_NightIntensity", "_ShadowCtrl1", "_ShadowCtrl2", "_DirShadowCtrl",
                               "_DirShadowPow", "_ShadowPow", "_MainLightCtrl", "_LightMapIntensity",
                               "_OutlineWidth", "_OutlineWidthPow", "_LineWidth", "_SmoothThreshold",
                               "_SnowStrength", "_SnowSkew", "_DebugAlbedo", "_DebugFresnel",
                               "_DebugLitMapShadow", "_DebugPbr", "_DebugShadow"}) {
            Object* p = rt.NewString(fp);
            std::array<void*, 1> ha{p};
            if (UnboxOr<bool>(rt, rt.Call(source_mat, has_prop, ha), false) &&
                UnboxOr<bool>(rt, rt.Call(mat, has_prop, ha), false)) {
                float v = UnboxOr<float>(rt, rt.Call(source_mat, get_flt, ha), 0.0f);
                std::array<void*, 2> sa{p, &v};
                rt.Call(mat, set_flt, sa);
            }
        }
        const std::string sh_nm = UnityObjectName(rt, rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialGetShader)));
        if (sh_nm.find("Dissolve") != std::string::npos) {
            for (const char* cp : {"_DissolveCol", "_DissolveEmission"}) {
                Object* p = rt.NewString(cp);
                std::array<void*, 1> ha{p};
                if (UnboxOr<bool>(rt, rt.Call(source_mat, has_prop, ha), false) &&
                    UnboxOr<bool>(rt, rt.Call(mat, has_prop, ha), false)) {
                    Color c = UnboxOr<Color>(rt, rt.Call(source_mat, get_col, ha), Color{0, 0, 0, 1});
                    std::array<void*, 2> sa{p, &c};
                    rt.Call(mat, set_col, sa);
                }
            }
            for (const char* fp : {"_Dissolve", "_DissolveClip", "_DissolveEmiIntensity",
                                   "_DissolveFresnel", "_DissolveSmoothness"}) {
                Object* p = rt.NewString(fp);
                std::array<void*, 1> ha{p};
                if (UnboxOr<bool>(rt, rt.Call(source_mat, has_prop, ha), false) &&
                    UnboxOr<bool>(rt, rt.Call(mat, has_prop, ha), false)) {
                    float v = UnboxOr<float>(rt, rt.Call(source_mat, get_flt, ha), 0.0f);
                    std::array<void*, 2> sa{p, &v};
                    rt.Call(mat, set_flt, sa);
                }
            }
            Object* tp = rt.NewString("_DissolveTex");
            std::array<void*, 1> ha{tp};
            if (UnboxOr<bool>(rt, rt.Call(source_mat, has_prop, ha), false) &&
                UnboxOr<bool>(rt, rt.Call(mat, has_prop, ha), false)) {
                if (Object* dtex = rt.Call(source_mat, rt.FindBoundMethod(MethodId::MaterialGetTextureByName), ha)) {
                    std::array<void*, 2> st{tp, dtex};
                    rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialSetTextureByName), st);
                }
            }
        }
    }

    {
        Object* em_prop = rt.NewString("_EmissionColor");
        std::array<void*, 1> h_args{em_prop};
        if (UnboxOr<bool>(rt, rt.Call(mat, has_prop, h_args), false)) {
            Color zero{0.0f, 0.0f, 0.0f, 0.0f};
            std::array<void*, 2> sc_args{em_prop, &zero};
            rt.Call(mat, set_col, sc_args);
        }
    }

    if (albedo_tex) {
        std::array<void*, 1> t_args{albedo_tex};
        rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialSetMainTexture), t_args);
    }

    Object* col_prop = rt.NewString("_Color");
    std::array<void*, 1> hc_args{col_prop};
    if (UnboxOr<bool>(rt, rt.Call(mat, has_prop, hc_args), false)) {
        std::array<void*, 2> sc_args{col_prop, &color_tint};
        rt.Call(mat, set_col, sc_args);
    } else {
        std::array<void*, 1> sc_args{&color_tint};
        rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialSetColor), sc_args);
    }
    return mat;
}

Object* CreateTransparentOverlayMaterial(Runtime& rt, Object* texture,
                                         Color tint, std::int32_t render_queue) {
    Object* shader = nullptr;
    const auto* find_sh = rt.FindBoundMethod(MethodId::ShaderFind);
    for (const char* sh_name : {"Sprites/Default", "Torappu/Unlit/Transparent Color", "Unlit/Transparent"}) {
        Object* s = rt.NewString(sh_name);
        std::array<void*, 1> args{s};
        shader = rt.Call(nullptr, find_sh, args);
        if (shader) break;
    }
    if (!shader) return nullptr;

    auto* mat_cls = rt.FindClass("UnityEngine", "Material", "UnityEngine.CoreModule");
    Object* mat = rt.New(mat_cls, false);
    std::array<void*, 1> ctor_args{shader};
    rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialCtorShader), ctor_args);
    if (const auto* set_name = rt.TryFindMethod(mat, "set_name", 1)) {
        Object* mname = rt.NewString("__ArkCustomMat_Overlay");
        std::array<void*, 1> mn_args{mname};
        rt.Call(mat, set_name, mn_args);
    }

    if (texture) {
        std::array<void*, 1> t_args{texture};
        rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialSetMainTexture), t_args);
    }
    std::array<void*, 1> c_args{&tint};
    rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialSetColor), c_args);

    std::array<void*, 1> q_args{&render_queue};
    rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialSetRenderQueue), q_args);
    return mat;
}

Object* SpawnMeshObject(Runtime& rt, std::string_view name,
                        Object* parent_transform,
                        Object* mesh, Object* material,
                        bool cast_shadows, bool receive_shadows,
                        Object** out_renderer) {
    Object* go = CreateGameObject(rt, name, parent_transform);
    auto* mf_cls = rt.FindClass("UnityEngine", "MeshFilter", "UnityEngine.CoreModule");
    auto* mr_cls = rt.FindClass("UnityEngine", "MeshRenderer", "UnityEngine.CoreModule");

    Object* mf = AddUnityComponent(rt, go, mf_cls);
    Object* mr = AddUnityComponent(rt, go, mr_cls);

    if (mf && mesh) {
        std::array<void*, 1> m_args{mesh};
        rt.Call(mf, rt.FindBoundMethod(MethodId::MeshFilterSetSharedMesh), m_args);
    }
    if (mr) {
        if (material) {
            std::array<void*, 1> mat_args{material};
            rt.Call(mr, rt.FindBoundMethod(MethodId::RendererSetSharedMaterial), mat_args);
        }
        std::int32_t cast_mode = cast_shadows ? kShadowOn : kShadowOff;
        std::array<void*, 1> cast_args{&cast_mode};
        rt.Call(mr, rt.FindBoundMethod(MethodId::RendererSetShadowCastingMode), cast_args);

        bool recv = receive_shadows;
        std::array<void*, 1> recv_args{&recv};
        rt.Call(mr, rt.FindBoundMethod(MethodId::RendererSetReceiveShadows), recv_args);

        std::int32_t no_lm = -1;
        std::array<void*, 1> lm_args{&no_lm};
        rt.Call(mr, rt.FindBoundMethod(MethodId::RendererSetLightmapIndex), lm_args);
    }
    if (out_renderer) *out_renderer = mr;
    return go;
}

bool ApplyRendererSortingLayer(Runtime& rt,
                               Object* renderer,
                               std::string_view layer_name,
                               std::int32_t sorting_order) {
    if (!renderer) return false;
    if (!layer_name.empty()) {
        Object* lname = rt.NewString(layer_name);
        std::array<void*, 1> na{lname};
        std::int32_t layer_id = UnboxOr<std::int32_t>(
            rt, rt.Call(nullptr, rt.FindBoundMethod(MethodId::SortingLayerNameToId), na), 0);
        if (layer_id != 0 || layer_name == "Default") {
            std::array<void*, 1> la{&layer_id};
            rt.Call(renderer, rt.FindBoundMethod(MethodId::RendererSetSortingLayerId), la);
        }
    }
    std::int32_t sord = sorting_order;
    std::array<void*, 1> soa{&sord};
    rt.Call(renderer, rt.FindBoundMethod(MethodId::RendererSetSortingOrder), soa);
    return true;
}

void ClearTileGraphicBindings(Runtime& rt, Object* map, Object* custom_root_transform) noexcept {
    if (!map || !custom_root_transform) return;
    try {
        const auto w = UnboxOr<std::int32_t>(rt, rt.Call(map, "get_width"), 0);
        const auto h = UnboxOr<std::int32_t>(rt, rt.Call(map, "get_height"), 0);
        const auto* get_tile = rt.FindBoundMethod(MethodId::MapGetTile);
        for (std::int32_t r = 0; r < h; ++r) {
            for (std::int32_t c = 0; c < w; ++c) {
                std::int32_t rr = r, cc = c;
                std::array<void*, 2> t_args{&rr, &cc};
                Object* tile = rt.Call(map, get_tile, t_args);
                if (!tile) continue;

                Object* cur_g = rt.GetFieldValue(tile, "_graphic");
                if (cur_g) {
                    Object* gtf = rt.Call(cur_g, "get_transform");
                    if (IsDescendantOfTransform(rt, gtf, custom_root_transform)) {
                        SetRef(rt, tile, "_graphic", nullptr);
                        if (Object* list = rt.GetFieldValue(tile, "_allGraphicList")) {
                            std::array<void*, 1> rem_args{cur_g};
                            rt.Call(list, "Remove", rem_args);
                        }
                    }
                }
            }
        }
    } catch (...) {}
}

bool AttachMeshTileGraphic(Runtime& rt, Object* tile, Object* go, bool allow_highlight) {
    if (!tile || !go) return false;
    auto* mtg_cls = rt.TryFindClass("Torappu.Battle.Tiles", "MeshTileGraphic");
    if (!mtg_cls) return false;
    Object* mtg = AddUnityComponent(rt, go, mtg_cls);
    if (!mtg) return false;

    std::array<void*, 1> tile_args{tile};
    rt.Call(mtg, "SetTile", tile_args);
    rt.Call(mtg, "RefreshThemeConfig");
    if (!allow_highlight) {
        bool prohibit = true;
        std::array<void*, 1> p_args{&prohibit};
        rt.Call(mtg, rt.FindBoundMethod(MethodId::TileGraphicSetProhibitHighlight), p_args);
    }

    Object* prev_g = rt.GetFieldValue(tile, "_graphic");
    SetRef(rt, tile, "_graphic", mtg);
    if (Object* list = rt.GetFieldValue(tile, "_allGraphicList")) {
        if (prev_g && prev_g != mtg) {
            std::array<void*, 1> rem_args{prev_g};
            rt.Call(list, "Remove", rem_args);
        }
        std::array<void*, 1> add_args{mtg};
        const bool contains = UnboxOr<bool>(rt, rt.Call(list, "Contains", add_args), false);
        if (!contains) {
            rt.Call(list, "Add", add_args);
        }
    }
    return true;
}

bool SpawnNativeHighlightableTile(Runtime& rt,
                                  Object* tile,
                                  Object* parent_transform,
                                  const DeployableTileSurface& surf,
                                  Object* terrain_material,
                                  bool cast_shadows,
                                  bool allow_highlight) {
    if (!tile || surf.mesh.Empty() || !terrain_material) return false;

    const std::string name = "tile_surf_" + std::to_string(surf.row) + "_" + std::to_string(surf.col);
    Object* mesh = CreateUnityMesh(rt, name, surf.mesh);
    Object* mr = nullptr;
    Object* go = SpawnMeshObject(rt, name, parent_transform, mesh, terrain_material,
                                 cast_shadows, true, &mr);
    if (!go || !mr) return false;
    ApplyRendererSortingLayer(rt, mr, "Map_Tile", -1);

    Object* tf = rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    Vector3 pos{surf.world_x, surf.world_y, surf.top_z};
    std::array<void*, 1> pos_args{&pos};
    rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetPosition), pos_args);

    return AttachMeshTileGraphic(rt, tile, go, allow_highlight);
}

}  // namespace ark::engine::custom_map
