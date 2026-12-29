#include "map_assets.h"

#include "custom_map_util.h"
#include "unity_graphics.h"
#include "../il2cpp_helpers.h"
#include "../native_bindings.h"
#include "../unity_helpers.h"

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <string>
#include <utility>

namespace ark::engine::custom_map {
namespace {

using il2cpp::Object;
using il2cpp::Runtime;
using native::Color;
using native::MethodId;
using native::Vector2;
using native::Vector3;

struct DiskFileStamp {
    std::uint64_t file_size = 0;
    std::int64_t mtime_ns = 0;
    bool valid = false;
};

DiskFileStamp ReadDiskFileStamp(const std::filesystem::path& path) noexcept {
    std::error_code ec;
    const auto sz = std::filesystem::file_size(path, ec);
    if (ec) return {};
    const auto mt = std::filesystem::last_write_time(path, ec);
    if (ec) return {};
    const auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(mt.time_since_epoch()).count();
    return {static_cast<std::uint64_t>(sz), static_cast<std::int64_t>(ns), true};
}

std::string DeriveLogicalResourcePath(std::string_view asset_name) {
    std::string s = ToLowerSlash(asset_name);
    if (s.rfind("dyn/", 0) == 0) s.erase(0, 4);
    const auto dot = s.rfind('.');
    const auto slash = s.rfind('/');
    if (dot != std::string::npos && (slash == std::string::npos || dot > slash)) {
        s.erase(dot);
    }
    return s;
}

std::string AssetStemLower(std::string_view name) {
    std::string s = ToLowerSlash(name);
    if (const auto slash = s.rfind('/'); slash != std::string::npos) s.erase(0, slash + 1);
    if (const auto dot = s.rfind('.'); dot != std::string::npos) s.erase(dot);
    return s;
}

void ReleaseUnitySlot(Runtime* rt, il2cpp::ScopedUnityObject& obj) noexcept {
    if (rt) obj.Reset(rt);
    else obj.Detach();
}

void ReleaseRootSlot(Runtime* rt, il2cpp::ScopedRoot& root) noexcept {
    if (rt) root.Reset();
    else root.Detach();
}

void ApplyPbrSidecars(Runtime& rt, Object* mat, Object* normal_tex, Object* metallic_tex,
                      Object* emission_tex, Object* dissolve_tex, const SurfaceSpec& spec) {
    if (!mat) return;
    const auto* has_prop = rt.FindBoundMethod(MethodId::MaterialHasPropertyByName);
    const auto* set_tex = rt.FindBoundMethod(MethodId::MaterialSetTextureByName);
    const auto* set_flt = rt.FindBoundMethod(MethodId::MaterialSetFloatByName);
    const auto* set_col = rt.FindBoundMethod(MethodId::MaterialSetColorByName);
    const auto* enable_kw = rt.FindBoundMethod(MethodId::MaterialEnableKeyword);
    const auto* disable_kw = rt.FindBoundMethod(MethodId::MaterialDisableKeyword);
    const auto* set_rq = rt.FindBoundMethod(MethodId::MaterialSetRenderQueue);
    const auto* set_scale = rt.FindBoundMethod(MethodId::MaterialSetTextureScaleByName);
    const auto* set_offset = rt.FindBoundMethod(MethodId::MaterialSetTextureOffsetByName);

    auto has_p = [&](std::string_view name) -> bool {
        Object* p = rt.NewString(name);
        std::array<void*, 1> ha{p};
        return UnboxOr<bool>(rt, rt.Call(mat, has_prop, ha), false);
    };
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

    if (spec.blend_mode == BlendMode::Cutout) {
        set_float_if("_Mode", 1.0f);
        set_float_if("_SrcBlend", 1.0f);
        set_float_if("_DstBlend", 0.0f);
        set_float_if("_ZWrite", 1.0f);
        set_float_if("_Cutoff", spec.alpha_cutoff);
        set_kw("_ALPHATEST_ON", true);
        set_kw("_ALPHABLEND_ON", false);
        set_kw("_ALPHAPREMULTIPLY_ON", false);
        std::int32_t rq = 2450;
        std::array<void*, 1> ra{&rq};
        rt.Call(mat, set_rq, ra);
    } else if (spec.blend_mode == BlendMode::Transparent) {
        set_float_if("_Mode", 2.0f);
        set_float_if("_SrcBlend", 5.0f);
        set_float_if("_DstBlend", 10.0f);
        set_float_if("_ZWrite", 0.0f);
        set_kw("_ALPHATEST_ON", false);
        set_kw("_ALPHABLEND_ON", true);
        set_kw("_ALPHAPREMULTIPLY_ON", false);
        std::int32_t rq = 3000;
        std::array<void*, 1> ra{&rq};
        rt.Call(mat, set_rq, ra);
        if (void* fn = rt.TryResolveICall("UnityEngine.Material::SetOverrideTag")) {
            Object* k = rt.NewString("RenderType");
            Object* v = rt.NewString("Transparent");
            reinterpret_cast<void (*)(Object*, Object*, Object*)>(fn)(mat, k, v);
        }
    } else {
        set_float_if("_Mode", 0.0f);
        set_float_if("_SrcBlend", 1.0f);
        set_float_if("_DstBlend", 0.0f);
        set_float_if("_ZWrite", 1.0f);
        set_kw("_ALPHATEST_ON", false);
        set_kw("_ALPHABLEND_ON", false);
        set_kw("_ALPHAPREMULTIPLY_ON", false);
    }

    if (spec.render_queue >= 0) {
        std::int32_t rq = spec.render_queue;
        std::array<void*, 1> ra{&rq};
        rt.Call(mat, set_rq, ra);
    }

    if ((std::fabs(spec.uv_scale[0] - 1.0f) > 1e-4f || std::fabs(spec.uv_scale[1] - 1.0f) > 1e-4f) &&
        has_p("_MainTex")) {
        Object* p = rt.NewString("_MainTex");
        Vector2 sc{spec.uv_scale[0], spec.uv_scale[1]};
        std::array<void*, 2> sa{p, &sc};
        rt.Call(mat, set_scale, sa);
    }
    if ((std::fabs(spec.uv_offset[0]) > 1e-4f || std::fabs(spec.uv_offset[1]) > 1e-4f) &&
        has_p("_MainTex")) {
        Object* p = rt.NewString("_MainTex");
        Vector2 off{spec.uv_offset[0], spec.uv_offset[1]};
        std::array<void*, 2> oa{p, &off};
        rt.Call(mat, set_offset, oa);
    }

    const std::string resolved_sh_name =
        UnityObjectName(rt, rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialGetShader)));

    float eff_gloss = spec.glossiness;
    if (resolved_sh_name == "Standard") {
        eff_gloss = (std::min)(eff_gloss, 0.22f);
    }
    set_float_if("_Glossiness", eff_gloss);
    set_float_if("_Metallic", spec.metallic);
    set_float_if("_GlossMapScale", eff_gloss);
    if (spec.wave_scale > 0.0f) set_float_if("_WaveScale", spec.wave_scale);
    if (spec.dissolve > 0.0f || dissolve_tex) set_float_if("_Dissolve", spec.dissolve);

    if (dissolve_tex && has_p("_DissolveTex")) {
        Object* p = rt.NewString("_DissolveTex");
        std::array<void*, 2> st{p, dissolve_tex};
        rt.Call(mat, set_tex, st);
    }

    if (metallic_tex && has_p("_MetallicGlossMap")) {
        Object* p = rt.NewString("_MetallicGlossMap");
        std::array<void*, 2> st{p, metallic_tex};
        rt.Call(mat, set_tex, st);
        set_kw("_METALLICGLOSSMAP", true);
    }

    const bool is_std_dir_cutout =
        ((spec.blend_mode == BlendMode::Cutout &&
          resolved_sh_name.rfind("Torappu/Scene/StandardDirectional", 0) == 0) ||
         (spec.blend_mode == BlendMode::Transparent &&
          resolved_sh_name == "Torappu/Scene/StandardDirectionalDissolve"));

    if (normal_tex && !is_std_dir_cutout && has_p("_BumpMap")) {
        Object* p = rt.NewString("_BumpMap");
        std::array<void*, 2> st{p, normal_tex};
        rt.Call(mat, set_tex, st);
        set_float_if("_BumpScale", spec.bump_scale);
        set_kw("_NORMALMAP", true);
    }

    bool enabled_emission = false;
    if (emission_tex || spec.emission_color.has_value()) {
        const bool skip_stripped_opaque_em =
            (spec.blend_mode == BlendMode::Opaque && resolved_sh_name == "Torappu/Scene/Standard");
        if (!skip_stripped_opaque_em) {
            if (emission_tex && has_p("_EmissionMap")) {
                Object* p = rt.NewString("_EmissionMap");
                std::array<void*, 2> st{p, emission_tex};
                rt.Call(mat, set_tex, st);
            }
            if (has_p("_EmissionColor")) {
                Object* cp = rt.NewString("_EmissionColor");
                const auto ec = spec.emission_color.value_or(std::array<float, 3>{0.5f, 0.5f, 0.5f});
                Color c{ec[0], ec[1], ec[2], 1.0f};
                std::array<void*, 2> sc{cp, &c};
                rt.Call(mat, set_col, sc);
            }
            set_kw("_EMISSION", true);
            enabled_emission = true;
        }
    }

    if (is_std_dir_cutout && !enabled_emission) {
        if (has_p("_EmissionColor")) {
            Object* cp = rt.NewString("_EmissionColor");
            Color zero{0.0f, 0.0f, 0.0f, 0.0f};
            std::array<void*, 2> sc{cp, &zero};
            rt.Call(mat, set_col, sc);
        }
        set_kw("_EMISSION", true);
    }

    for (const auto& [prop_name, rgba] : spec.color_overrides) {
        if (!has_p(prop_name)) continue;
        Object* cp = rt.NewString(prop_name);
        Color c{rgba[0], rgba[1], rgba[2], rgba[3]};
        std::array<void*, 2> sc{cp, &c};
        rt.Call(mat, set_col, sc);
    }
    for (const auto& [prop_name, val] : spec.float_overrides) {
        set_float_if(prop_name.c_str(), val);
    }
}

}  // namespace

void MapAssetLibrary::SetAssetRoot(std::string_view root) {
    asset_root_ = root.empty() ? std::filesystem::path{} : PathFromUtf8(root).lexically_normal();
}

std::filesystem::path MapAssetLibrary::ResolvePath(std::string_view p) const {
    auto path = PathFromUtf8(p);
    // Treat POSIX leading-'/' paths as absolute even under _WIN32 (Wine maps /home/... -> Z:\home\...)
    if (!p.empty() && p[0] == '/') return path;
    if (path.is_relative() && !asset_root_.empty()) return asset_root_ / path;
    return path;
}

const std::filesystem::path& MapAssetLibrary::StreamingAbRoot(Runtime& rt) {
    if (streaming_ab_root_checked_) return streaming_ab_root_;
    streaming_ab_root_checked_ = true;
    auto try_root = [&](const std::string& sa) -> bool {
        if (sa.empty()) return false;
        std::error_code ec;
        const auto cand = PathFromUtf8(sa) / "AB" / "Windows";
        if (std::filesystem::is_directory(cand, ec)) {
            streaming_ab_root_ = cand;
            return true;
        }
        return false;
    };
    if (auto* rp_cls = rt.TryFindClass("Torappu", "RuntimePaths", "Torappu.Common")) {
        if (rt.HasField(rp_cls, "s_streamingAssetsPath")) {
            if (Object* sa_obj = rt.GetStaticField<Object*>(rp_cls, "s_streamingAssetsPath")) {
                if (try_root(ReadStrOr(rt, sa_obj))) return streaming_ab_root_;
            }
        }
    }
    if (auto* app_cls = rt.TryFindClass("UnityEngine", "Application", "UnityEngine.CoreModule")) {
        if (const auto* getter = rt.TryFindMethod(app_cls, "get_streamingAssetsPath", 0, true)) {
            try_root(ReadStrOr(rt, rt.Call(nullptr, getter)));
        }
    }
    return streaming_ab_root_;
}

std::filesystem::path MapAssetLibrary::ResolveBundlePath(Runtime& rt, std::string_view p) {
    std::error_code ec;
    const std::string p_lower = ToLowerSlash(p);
    static constexpr std::string_view kMarker = "streamingassets/ab/windows/";
    if (const auto mpos = p_lower.find(kMarker); mpos != std::string::npos) {
        const std::string rel = p_lower.substr(mpos + kMarker.size());
        const auto& ab_root = StreamingAbRoot(rt);
        if (!rel.empty() && !ab_root.empty()) {
            const auto cached = ab_root / PathFromUtf8(rel);
            if (std::filesystem::is_regular_file(cached, ec)) return cached;
        }
    }
    auto primary = ResolvePath(p);
    if (std::filesystem::is_regular_file(primary, ec)) return primary;
    if (!p.empty() && p[0] != '/') {
        const auto rel = PathFromUtf8(p);
        if (rel.is_relative()) {
            const auto& ab_root = StreamingAbRoot(rt);
            if (!ab_root.empty()) {
                const auto fallback = ab_root / rel;
                if (std::filesystem::is_regular_file(fallback, ec)) return fallback;
            }
        }
    }
    return primary;
}

bool MapAssetLibrary::EnsureTranscodedInStreamingAb(Runtime& rt, std::string_view bundle_path) {
    if (bundle_path.empty()) return false;
    const auto& ab_root = StreamingAbRoot(rt);
    if (ab_root.empty()) return false;

    const std::string bp_lower = ToLowerSlash(bundle_path);
    static constexpr std::string_view kMarker = "streamingassets/ab/windows/";
    const auto mpos = bp_lower.find(kMarker);
    if (mpos == std::string::npos) return false;
    const std::string rel = bp_lower.substr(mpos + kMarker.size());
    if (rel.empty()) return false;

    std::error_code ec;
    const auto dst = ab_root / PathFromUtf8(rel);
    if (std::filesystem::is_regular_file(dst, ec)) return true;

    const auto src = ResolvePath(bundle_path);
    if (!std::filesystem::is_regular_file(src, ec)) return false;
    return unityfs_lz4ak::TranscodeFile(src, dst);
}

std::filesystem::path MapAssetLibrary::FindStreamingAbFile(Runtime& rt,
                                                           std::string_view rel_dir,
                                                           std::string_view prefix,
                                                           std::string_view suffix) {
    const std::string pref_l = ToLowerSlash(prefix);
    const std::string suff_l = ToLowerSlash(suffix);
    auto scan_dir = [&](const std::filesystem::path& dir) -> std::filesystem::path {
        std::error_code ec;
        if (!std::filesystem::is_directory(dir, ec)) return {};
        for (const auto& ent : std::filesystem::directory_iterator(dir, ec)) {
            if (!ent.is_regular_file(ec)) continue;
            const std::string fn = ToLowerSlash(PathToUtf8(ent.path().filename()));
            if (fn.size() >= pref_l.size() + suff_l.size() &&
                fn.rfind(pref_l, 0) == 0 &&
                fn.compare(fn.size() - suff_l.size(), suff_l.size(), suff_l) == 0) {
                return ent.path();
            }
        }
        return {};
    };
    if (!asset_root_.empty()) {
        if (auto hit = scan_dir(asset_root_ / PathFromUtf8(rel_dir)); !hit.empty()) return hit;
    }
    const auto& ab_root = StreamingAbRoot(rt);
    if (!ab_root.empty()) {
        if (auto hit = scan_dir(ab_root / PathFromUtf8(rel_dir)); !hit.empty()) return hit;
    }
    return {};
}

Object* MapAssetLibrary::FindAlreadyLoadedBundle(Runtime& rt,
                                                 const std::filesystem::path& resolved) const {
    auto* ab_cls = rt.TryFindClass("UnityEngine", "AssetBundle", "UnityEngine.AssetBundleModule");
    auto* res_cls = rt.TryFindClass("UnityEngine", "Resources", "UnityEngine.CoreModule");
    if (!ab_cls || !res_cls) return nullptr;
    const auto* find_all = rt.TryFindMethod(res_cls, "FindObjectsOfTypeAll", 1, true);
    if (!find_all) return nullptr;

    Object* ab_type = rt.ClassTypeObject(ab_cls);
    std::array<void*, 1> args{ab_type};
    Object* arr = rt.Call(nullptr, find_all, args);
    if (!arr) return nullptr;

    const std::string norm_path = ToLowerSlash(PathToUtf8(resolved));
    const std::string norm_file = ToLowerSlash(PathToUtf8(resolved.filename()));
    const std::string norm_parent = ToLowerSlash(PathToUtf8(resolved.parent_path().filename()));
    const std::string parent_and_file = norm_parent.empty()
        ? norm_file
        : (norm_parent + "/" + norm_file);

    auto strip_hash_ab = [](const std::string& s) -> std::string {
        if (s.size() > 10 && s.compare(s.size() - 3, 3, ".ab") == 0) {
            const std::size_t dot_ab = s.size() - 3;
            const std::size_t prev_dot = s.rfind('.', dot_ab - 1);
            if (prev_dot != std::string::npos && dot_ab - prev_dot - 1 >= 6 && dot_ab - prev_dot - 1 <= 10) {
                bool all_hex = true;
                for (std::size_t k = prev_dot + 1; k < dot_ab; ++k) {
                    const char ch = s[k];
                    if (!((ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f'))) {
                        all_hex = false;
                        break;
                    }
                }
                if (all_hex) return s.substr(0, prev_dot) + ".ab";
            }
        }
        return s;
    };
    const std::string norm_file_unhashed = strip_hash_ab(norm_file);
    const std::string parent_and_file_unhashed = strip_hash_ab(parent_and_file);

    const std::size_t len = rt.ArrayLength(arr);
    for (std::size_t i = 0; i < len; ++i) {
        Object* ab = rt.ArrayGetValue(arr, i);
        if (!ab) continue;
        const std::string ab_name = ToLowerSlash(UnityObjectName(rt, ab));
        if (ab_name.empty()) continue;
        if (ab_name == norm_path || ab_name == norm_file ||
            ab_name == norm_file_unhashed || ab_name == parent_and_file_unhashed) {
            return ab;
        }
        if (norm_path.size() > ab_name.size() &&
            norm_path[norm_path.size() - ab_name.size() - 1] == '/' &&
            norm_path.compare(norm_path.size() - ab_name.size(), ab_name.size(), ab_name) == 0) {
            return ab;
        }
        if (ab_name.size() >= parent_and_file.size() &&
            ab_name.compare(ab_name.size() - parent_and_file.size(), parent_and_file.size(), parent_and_file) == 0) {
            return ab;
        }
        if (ab_name.size() >= parent_and_file_unhashed.size() &&
            ab_name.compare(ab_name.size() - parent_and_file_unhashed.size(), parent_and_file_unhashed.size(), parent_and_file_unhashed) == 0) {
            return ab;
        }
    }
    return nullptr;
}

void MapAssetLibrary::Warn(std::string_view msg) {
    if (stats_.warnings.size() < 64) {
        stats_.warnings.emplace_back(msg);
    }
}

void MapAssetLibrary::EvictOldestPersistentTexture(Runtime& rt) noexcept {
    if (persistent_textures_.empty()) return;
    auto oldest = persistent_textures_.begin();
    for (auto it = persistent_textures_.begin(); it != persistent_textures_.end(); ++it) {
        if (it->second.last_use_seq < oldest->second.last_use_seq) oldest = it;
    }
    oldest->second.obj.Reset(&rt);
    persistent_textures_.erase(oldest);
}

void MapAssetLibrary::EvictOldestPersistentMesh(Runtime& rt) noexcept {
    if (persistent_meshes_.empty()) return;
    auto oldest = persistent_meshes_.begin();
    for (auto it = persistent_meshes_.begin(); it != persistent_meshes_.end(); ++it) {
        if (it->second.last_use_seq < oldest->second.last_use_seq) oldest = it;
    }
    oldest->second.obj.Reset(&rt);
    persistent_meshes_.erase(oldest);
}

void MapAssetLibrary::UnloadBundleEntry(Runtime* rt, LoadedBundle& entry) noexcept {
    if (rt && entry.owned && entry.root) {
        try {
            if (Object* ab = entry.root.Get(); ab && unity::IsAlive(*rt, ab)) {
                bool unload_all = true;
                std::array<void*, 1> args{&unload_all};
                rt->Call(ab, rt->FindBoundMethod(MethodId::AssetBundleUnload), args);
            }
        } catch (...) {}
    }
    ReleaseRootSlot(rt, entry.root);
    entry.owned = false;
}

void MapAssetLibrary::ReleasePersistentShaderBundle(Runtime* rt, PersistentShaderBundleEntry& entry) noexcept {
    if (rt) {
        if (entry.shader_root) {
            try {
                if (Object* sh = entry.shader_root.Get(); sh && unity::IsAlive(*rt, sh)) {
                    unity::SetHideFlags(*rt, sh, 0);
                }
            } catch (...) {}
        }
        if (entry.ab_root) {
            try {
                if (Object* ab = entry.ab_root.Get(); ab && unity::IsAlive(*rt, ab)) {
                    bool unload_all = true;
                    std::array<void*, 1> args{&unload_all};
                    rt->Call(ab, rt->FindBoundMethod(MethodId::AssetBundleUnload), args);
                }
            } catch (...) {}
        }
    }
    ReleaseRootSlot(rt, entry.shader_root);
    ReleaseRootSlot(rt, entry.ab_root);
}

bool MapAssetLibrary::IsExternalMesh(Object* mesh) const noexcept {
    if (!mesh) return false;
    for (const auto& [k, v] : meshes_) {
        (void)k;
        if (v.unity_mesh == mesh) return true;
    }
    for (const auto& [k, v] : persistent_meshes_) {
        (void)k;
        if (v.meta.unity_mesh == mesh) return true;
    }
    for (const auto& [k, v] : ab_meshes_) {
        (void)k;
        if (v.meta.unity_mesh == mesh) return true;
    }
    return false;
}

bool MapAssetLibrary::IsCachedMaterial(Object* mat) const noexcept {
    if (!mat) return false;
    for (const auto& [k, entry] : materials_) {
        (void)k;
        if (entry.obj && entry.reusable_across_rebuilds && entry.raw_ptr == mat) return true;
    }
    return false;
}

bool MapAssetLibrary::IsCachedTexture(Object* tex) const noexcept {
    if (!tex) return false;
    for (const auto& [k, entry] : persistent_textures_) {
        (void)k;
        if (entry.obj && entry.raw_ptr == tex) return true;
    }
    for (const auto& [k, entry] : live_derived_textures_) {
        (void)k;
        if (entry.obj && entry.raw_ptr == tex) return true;
    }
    return false;
}

void MapAssetLibrary::InvalidateBundleDependents(Runtime* rt, const std::string& bundle_key) noexcept {
    for (auto it = ab_meshes_.begin(); it != ab_meshes_.end();) {
        if (it->second.bundle_key == bundle_key) {
            ReleaseRootSlot(rt, it->second.root);
            it = ab_meshes_.erase(it);
        } else {
            ++it;
        }
    }
    for (auto it = materials_.begin(); it != materials_.end();) {
        bool depends = false;
        for (const auto& [bkey, bgen] : it->second.bundle_deps) {
            (void)bgen;
            if (bkey == bundle_key) { depends = true; break; }
        }
        if (depends) {
            ReleaseUnitySlot(rt, it->second.obj);
            it->second.raw_ptr = nullptr;
            it = materials_.erase(it);
        } else {
            ++it;
        }
    }
}

void MapAssetLibrary::BeginLiveRebuild(Runtime* rt, std::string_view new_asset_root) noexcept {
    const std::filesystem::path next_root =
        new_asset_root.empty() ? std::filesystem::path{} : PathFromUtf8(new_asset_root).lexically_normal();
    if (next_root != asset_root_) {
        Clear(rt);
        asset_root_ = next_root;
        return;
    }

    for (auto& m : owned_materials_) ReleaseUnitySlot(rt, m);
    owned_materials_.clear();

    for (auto it = materials_.begin(); it != materials_.end();) {
        if (!it->second.reusable_across_rebuilds || !it->second.obj) {
            ReleaseUnitySlot(rt, it->second.obj);
            it->second.raw_ptr = nullptr;
            it = materials_.erase(it);
        } else {
            it->second.verified_this_build = false;
            ++it;
        }
    }

    for (auto& [k, entry] : bundles_) {
        (void)k;
        entry.verified_this_build = false;
    }

    textures_.clear();
    meshes_.clear();
    realtime_lights_shader_ = nullptr;
    stats_ = {};
    stats_.persistent_texture_count = static_cast<std::int32_t>(persistent_textures_.size());
    stats_.persistent_mesh_count = static_cast<std::int32_t>(persistent_meshes_.size());
    stats_.cached_bundle_count = static_cast<std::int32_t>(bundles_.size());
    stats_.cached_material_count = static_cast<std::int32_t>(materials_.size());
}

void MapAssetLibrary::Shutdown(Runtime* rt) noexcept {
    Clear(rt);
    for (auto& [key, entry] : persistent_shader_bundles_) {
        (void)key;
        ReleasePersistentShaderBundle(rt, entry);
    }
    persistent_shader_bundles_.clear();
    for (auto& [key, entry] : persistent_textures_) {
        (void)key;
        ReleaseUnitySlot(rt, entry.obj);
    }
    persistent_textures_.clear();
    for (auto& [key, entry] : persistent_meshes_) {
        (void)key;
        ReleaseUnitySlot(rt, entry.obj);
    }
    persistent_meshes_.clear();
    cache_use_seq_ = 0;
    stats_.persistent_texture_count = 0;
    stats_.persistent_mesh_count = 0;
    stats_.cached_bundle_count = 0;
    stats_.cached_material_count = 0;
}

void MapAssetLibrary::Clear(Runtime* rt) noexcept {
    for (auto& m : owned_materials_) ReleaseUnitySlot(rt, m);
    owned_materials_.clear();

    for (auto& [k, entry] : materials_) {
        (void)k;
        ReleaseUnitySlot(rt, entry.obj);
        entry.raw_ptr = nullptr;
    }
    materials_.clear();

    for (auto& [k, entry] : live_derived_textures_) {
        (void)k;
        ReleaseUnitySlot(rt, entry.obj);
        entry.raw_ptr = nullptr;
    }
    live_derived_textures_.clear();

    for (auto& [k, entry] : ab_meshes_) {
        (void)k;
        ReleaseRootSlot(rt, entry.root);
    }
    ab_meshes_.clear();

    for (auto it = bundle_load_order_.rbegin(); it != bundle_load_order_.rend(); ++it) {
        if (const auto bit = bundles_.find(*it); bit != bundles_.end()) {
            UnloadBundleEntry(rt, bit->second);
        }
    }
    for (auto& [key, entry] : bundles_) {
        (void)key;
        UnloadBundleEntry(rt, entry);
    }
    bundles_.clear();
    bundle_load_order_.clear();

    textures_.clear();
    meshes_.clear();
    realtime_lights_shader_ = nullptr;
    stats_ = {};
    stats_.persistent_texture_count = static_cast<std::int32_t>(persistent_textures_.size());
    stats_.persistent_mesh_count = static_cast<std::int32_t>(persistent_meshes_.size());
}

Object* MapAssetLibrary::LoadTexture(Runtime& rt, std::string_view rel_or_abs_path,
                                     bool clamp_wrap, bool linear) {
    if (rel_or_abs_path.empty()) return nullptr;
    const auto resolved = ResolvePath(rel_or_abs_path).lexically_normal();
    const std::string resolved_str = PathToUtf8(resolved);
    const std::string key = ToLowerSlash(resolved_str) + (clamp_wrap ? "|C" : "|R") + (linear ? "|L" : "|S");

    if (const auto it = textures_.find(key); it != textures_.end()) return it->second;

    const DiskFileStamp stamp = ReadDiskFileStamp(resolved);
    if (const auto pit = persistent_textures_.find(key); pit != persistent_textures_.end()) {
        Object* cached = pit->second.obj.Get();
        const bool stamp_ok = stamp.valid &&
                              stamp.file_size == pit->second.file_size &&
                              stamp.mtime_ns == pit->second.mtime_ns;
        if (stamp_ok && unity::IsAlive(rt, cached)) {
            pit->second.last_use_seq = ++cache_use_seq_;
            textures_.emplace(key, cached);
            ++stats_.texture_cache_hits;
            return cached;
        }
        pit->second.obj.Reset(&rt);
        persistent_textures_.erase(pit);
        stats_.persistent_texture_count = static_cast<std::int32_t>(persistent_textures_.size());
    }

    Object* tex = nullptr;
    if (stamp.valid) {
        try {
            tex = unity::LoadPngTextureFromFile(rt, resolved_str, clamp_wrap, linear);
        } catch (const std::exception& e) {
            Warn(std::string("Failed to load texture: ") + e.what());
        }
    }
    if (!tex) {
        if (!stamp.valid) Warn("Texture file not found: " + resolved_str);
        textures_.emplace(key, nullptr);
        return nullptr;
    }

    ++stats_.textures_loaded;
    if (persistent_textures_.size() >= kMaxPersistentTextures) {
        EvictOldestPersistentTexture(rt);
    }
    unity::SetHideFlags(rt, tex, unity::kHideFlagsDontUnloadUnusedAsset);
    PersistentTextureEntry entry;
    entry.obj.Reset(rt, tex);
    entry.raw_ptr = tex;
    entry.file_size = stamp.file_size;
    entry.mtime_ns = stamp.mtime_ns;
    entry.last_use_seq = ++cache_use_seq_;
    persistent_textures_.emplace(key, std::move(entry));
    stats_.persistent_texture_count = static_cast<std::int32_t>(persistent_textures_.size());
    textures_.emplace(key, tex);
    return tex;
}

Object* MapAssetLibrary::LoadBundle(Runtime& rt, std::string_view rel_or_abs_path, bool is_dep) {
    if (rel_or_abs_path.empty()) return nullptr;
    const auto resolved = ResolveBundlePath(rt, rel_or_abs_path);
    const std::string resolved_str = PathToUtf8(resolved);

    if (const auto it = bundles_.find(resolved_str); it != bundles_.end()) {
        auto& entry = it->second;
        if (entry.verified_this_build) return entry.root.Get();
        Object* cached_ab = entry.root.Get();
        const DiskFileStamp cur_stamp = ReadDiskFileStamp(resolved);
        const bool stamp_ok = !entry.stamp.valid ||
                              (cur_stamp.valid &&
                               cur_stamp.file_size == entry.stamp.file_size &&
                               cur_stamp.mtime_ns == entry.stamp.mtime_ns);
        if (cached_ab && stamp_ok && unity::IsAlive(rt, cached_ab)) {
            entry.verified_this_build = true;
            ++stats_.bundle_cache_hits;
            return cached_ab;
        }
        InvalidateBundleDependents(&rt, resolved_str);
        UnloadBundleEntry(&rt, entry);
        bundles_.erase(it);
        bundle_load_order_.erase(
            std::remove(bundle_load_order_.begin(), bundle_load_order_.end(), resolved_str),
            bundle_load_order_.end());
        stats_.cached_bundle_count = static_cast<std::int32_t>(bundles_.size());
    }

    const DiskFileStamp stamp = ReadDiskFileStamp(resolved);
    DiskStamp dstamp{stamp.file_size, stamp.mtime_ns, stamp.valid};

    if (Object* existing = FindAlreadyLoadedBundle(rt, resolved)) {
        LoadedBundle lb;
        lb.root.Reset(rt, existing);
        lb.owned = false;
        lb.generation = ++bundle_gen_seq_;
        lb.stamp = dstamp;
        lb.verified_this_build = true;
        bundles_.emplace(resolved_str, std::move(lb));
        stats_.cached_bundle_count = static_cast<std::int32_t>(bundles_.size());
        return existing;
    }

    Object* ab = nullptr;
    if (stamp.valid) {
        Object* managed_path = rt.NewString(resolved_str);
        std::array<void*, 1> args{managed_path};
        try {
            ab = rt.Call(nullptr, rt.FindBoundMethod(MethodId::AssetBundleLoadFromFile), args);
        } catch (const std::exception& e) {
            if (!is_dep) Warn(std::string("AssetBundle.LoadFromFile failed: ") + e.what());
        }
    }
    if (!ab) {
        if (!is_dep && !stamp.valid) Warn("AssetBundle not found: " + resolved_str);
        LoadedBundle empty_lb;
        empty_lb.generation = ++bundle_gen_seq_;
        empty_lb.stamp = dstamp;
        empty_lb.verified_this_build = true;
        bundles_.emplace(resolved_str, std::move(empty_lb));
        return nullptr;
    }

    LoadedBundle lb;
    lb.root.Reset(rt, ab);
    lb.owned = true;
    lb.generation = ++bundle_gen_seq_;
    lb.stamp = dstamp;
    lb.verified_this_build = true;
    bundles_.emplace(resolved_str, std::move(lb));
    bundle_load_order_.push_back(resolved_str);
    stats_.cached_bundle_count = static_cast<std::int32_t>(bundles_.size());
    ++stats_.bundles_loaded;
    return ab;
}

Object* MapAssetLibrary::LoadBundleAsset(Runtime& rt, std::string_view bundle_path,
                                         std::string_view asset_name,
                                         const std::vector<std::string>& dep_bundles) {
    if (asset_name.empty()) return nullptr;

    const std::string bp_lower = ToLowerSlash(bundle_path);
    const std::string an_lower = ToLowerSlash(asset_name);
    const bool is_game_res_path = (an_lower.rfind("dyn/", 0) == 0) ||
                                  (bp_lower.find("streamingassets/ab/") != std::string::npos);

    auto try_resource_manager = [&]() -> Object* {
        if (asset_name.find('/') == std::string_view::npos) return nullptr;
        const std::string logical = DeriveLogicalResourcePath(asset_name);
        if (logical.empty()) return nullptr;
        try {
            Object* lp = rt.NewString(logical);
            std::array<void*, 1> ra{lp};
            return rt.Call(nullptr, rt.FindBoundMethod(MethodId::LoadResource), ra);
        } catch (const std::exception&) {
            return nullptr;
        }
    };

    Object* asset = nullptr;
    std::string shader_cache_key;
    DiskFileStamp shader_stamp{};
    if (!is_game_res_path && !bundle_path.empty() && dep_bundles.empty()) {
        const auto resolved_ab = ResolveBundlePath(rt, bundle_path).lexically_normal();
        shader_stamp = ReadDiskFileStamp(resolved_ab);
        shader_cache_key = ToLowerSlash(PathToUtf8(resolved_ab)) + "#" + an_lower;
        if (const auto pit = persistent_shader_bundles_.find(shader_cache_key);
            pit != persistent_shader_bundles_.end()) {
            Object* cached_sh = pit->second.shader_root.Get();
            const bool stamp_ok = shader_stamp.valid &&
                                  shader_stamp.file_size == pit->second.file_size &&
                                  shader_stamp.mtime_ns == pit->second.mtime_ns;
            if (stamp_ok && unity::IsAlive(rt, cached_sh)) {
                return cached_sh;
            }
            ReleasePersistentShaderBundle(&rt, pit->second);
            persistent_shader_bundles_.erase(pit);
        }
    }

    if (is_game_res_path) {
        for (const auto& dep : dep_bundles) EnsureTranscodedInStreamingAb(rt, dep);
        EnsureTranscodedInStreamingAb(rt, bundle_path);
        asset = try_resource_manager();
        if (asset) return asset;
    }

    for (const auto& dep : dep_bundles) {
        if (!dep.empty()) LoadBundle(rt, dep, true);
    }

    Object* ab = LoadBundle(rt, bundle_path, false);
    if (ab) {
        const auto* load_asset = rt.FindBoundMethod(MethodId::AssetBundleLoadAsset);
        {
            Object* name_str = rt.NewString(asset_name);
            std::array<void*, 1> args{name_str};
            asset = rt.Call(ab, load_asset, args);
        }
        if (!asset && an_lower != asset_name) {
            Object* name_str = rt.NewString(an_lower);
            std::array<void*, 1> args{name_str};
            asset = rt.Call(ab, load_asset, args);
        }
        if (!asset) {
            const std::string target_stem = AssetStemLower(asset_name);
            if (Object* all_arr = rt.Call(ab, rt.FindBoundMethod(MethodId::AssetBundleLoadAllAssets))) {
                const std::size_t len = rt.ArrayLength(all_arr);
                for (std::size_t i = 0; i < len; ++i) {
                    Object* cand = rt.ArrayGetValue(all_arr, i);
                    if (!cand) continue;
                    const std::string nm = ToLowerSlash(UnityObjectName(rt, cand));
                    if (nm == target_stem || AssetStemLower(nm) == target_stem) {
                        asset = cand;
                        break;
                    }
                }
            }
        }
    }

    if (!asset && !is_game_res_path) {
        asset = try_resource_manager();
    }

    if (asset && !shader_cache_key.empty() && shader_stamp.valid && ab) {
        auto* shader_cls = rt.TryFindClass("UnityEngine", "Shader", "UnityEngine.CoreModule");
        if (shader_cls && rt.IsInstance(asset, shader_cls)) {
            const std::string resolved_str = PathToUtf8(ResolveBundlePath(rt, bundle_path));
            if (auto bit = bundles_.find(resolved_str); bit != bundles_.end() && bit->second.owned) {
                bit->second.owned = false;
                unity::SetHideFlags(rt, asset, unity::kHideFlagsDontUnloadUnusedAsset);
                PersistentShaderBundleEntry entry;
                entry.ab_root.Reset(rt, ab);
                entry.shader_root.Reset(rt, asset);
                entry.file_size = shader_stamp.file_size;
                entry.mtime_ns = shader_stamp.mtime_ns;
                persistent_shader_bundles_.emplace(shader_cache_key, std::move(entry));
            }
        }
    }

    if (!asset) {
        Warn("Asset '" + std::string(asset_name) + "' not found in bundle: " + std::string(bundle_path));
    }
    return asset;
}

Object* MapAssetLibrary::LoadMaterialFromBundle(Runtime& rt, const SurfaceSpec& spec) {
    return LoadMaterialFromBundleImpl(rt, spec, true);
}

Object* MapAssetLibrary::LoadMaterialFromBundleImpl(Runtime& rt, const SurfaceSpec& spec,
                                                    bool track_in_owned) {
    if (spec.bundle_path.empty() || spec.asset_name.empty()) return nullptr;
    Object* asset = LoadBundleAsset(rt, spec.bundle_path, spec.asset_name, spec.dep_bundles);
    auto* mat_cls = rt.TryFindClass("UnityEngine", "Material", "UnityEngine.CoreModule");
    if (!asset || !mat_cls || !rt.IsInstance(asset, mat_cls)) return nullptr;

    Object* mat = rt.New(mat_cls, false);
    std::array<void*, 1> ctor_args{asset};
    rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialCtorMaterial), ctor_args);

    Object* sh = rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialGetShader));
    const std::string sh_name = UnityObjectName(rt, sh);
    if (!sh || sh_name.empty() || sh_name == "Hidden/InternalErrorShader") {
        unity::DestroyImmediate(rt, mat);
        Warn("Bundle material '" + spec.asset_name + "' resolved invalid/error shader: " + sh_name);
        return nullptr;
    }

    const auto* has_prop = rt.FindBoundMethod(MethodId::MaterialHasPropertyByName);
    const auto* set_col = rt.FindBoundMethod(MethodId::MaterialSetColorByName);
    const auto* get_col = rt.FindBoundMethod(MethodId::MaterialGetColorByName);
    const auto* set_flt = rt.FindBoundMethod(MethodId::MaterialSetFloatByName);
    const auto* set_rq = rt.FindBoundMethod(MethodId::MaterialSetRenderQueue);
    const auto* set_scale = rt.FindBoundMethod(MethodId::MaterialSetTextureScaleByName);
    const auto* set_offset = rt.FindBoundMethod(MethodId::MaterialSetTextureOffsetByName);

    auto has_mat_prop = [&](std::string_view prop_name) -> bool {
        Object* p = rt.NewString(prop_name);
        std::array<void*, 1> ha{p};
        return UnboxOr<bool>(rt, rt.Call(mat, has_prop, ha), false);
    };

    for (const auto& [prop_name, rgba] : spec.color_overrides) {
        if (!has_mat_prop(prop_name)) continue;
        Object* p = rt.NewString(prop_name);
        Color c{rgba[0], rgba[1], rgba[2], rgba[3]};
        std::array<void*, 2> sa{p, &c};
        rt.Call(mat, set_col, sa);
    }

    for (const auto& [prop_name, val] : spec.float_overrides) {
        if (!has_mat_prop(prop_name)) continue;
        Object* p = rt.NewString(prop_name);
        float v = val;
        std::array<void*, 2> sa{p, &v};
        rt.Call(mat, set_flt, sa);
    }

    if (spec.tint.has_value() && !spec.color_overrides.contains("_Color") && has_mat_prop("_Color")) {
        Object* p = rt.NewString("_Color");
        std::array<void*, 1> ga{p};
        Color cur = UnboxOr<Color>(rt, rt.Call(mat, get_col, ga), Color{1.0f, 1.0f, 1.0f, 1.0f});
        cur.r *= (*spec.tint)[0];
        cur.g *= (*spec.tint)[1];
        cur.b *= (*spec.tint)[2];
        if (spec.alpha < 0.999f) cur.a = spec.alpha;
        std::array<void*, 2> sa{p, &cur};
        rt.Call(mat, set_col, sa);
    }

    if (std::fabs(spec.uv_scale[0] - 1.0f) > 1e-4f || std::fabs(spec.uv_scale[1] - 1.0f) > 1e-4f) {
        for (const char* tprop : {"_MainTex", "_FlowNoise"}) {
            if (has_mat_prop(tprop)) {
                Object* p = rt.NewString(tprop);
                Vector2 sc{spec.uv_scale[0], spec.uv_scale[1]};
                std::array<void*, 2> sa{p, &sc};
                rt.Call(mat, set_scale, sa);
            }
        }
    }
    if ((std::fabs(spec.uv_offset[0]) > 1e-4f || std::fabs(spec.uv_offset[1]) > 1e-4f) &&
        has_mat_prop("_MainTex")) {
        Object* p = rt.NewString("_MainTex");
        Vector2 off{spec.uv_offset[0], spec.uv_offset[1]};
        std::array<void*, 2> oa{p, &off};
        rt.Call(mat, set_offset, oa);
    }

    if (spec.render_queue >= 0) {
        std::int32_t rq = spec.render_queue;
        std::array<void*, 1> ra{&rq};
        rt.Call(mat, set_rq, ra);
    }
    if (mat && track_in_owned) {
        owned_materials_.emplace_back(rt, mat);
    }
    return mat;
}

const LoadedMeshAsset* MapAssetLibrary::LoadMesh(Runtime& rt, std::string_view mesh_path,
                                                 std::string_view bundle_path,
                                                 std::string_view asset_name) {
    if (!bundle_path.empty() && !asset_name.empty()) {
        const std::string resolved_bundle = PathToUtf8(ResolveBundlePath(rt, bundle_path));
        const std::string key = "ab:" + resolved_bundle + "#" + std::string(asset_name);
        if (const auto it = meshes_.find(key); it != meshes_.end()) {
            return it->second.unity_mesh ? &it->second : nullptr;
        }
        if (const auto ait = ab_meshes_.find(key); ait != ab_meshes_.end()) {
            const auto bit = bundles_.find(ait->second.bundle_key);
            if (bit != bundles_.end() && !bit->second.verified_this_build) {
                (void)LoadBundle(rt, bundle_path, false);
            }
            const auto ait2 = ab_meshes_.find(key);
            if (ait2 != ab_meshes_.end() && ait2->second.root) {
                const auto bit2 = bundles_.find(ait2->second.bundle_key);
                const bool gen_ok = (bit2 == bundles_.end()) ||
                                    (bit2->second.generation == ait2->second.bundle_generation);
                Object* cached = ait2->second.root.Get();
                if (gen_ok && unity::IsAlive(rt, cached)) {
                    ait2->second.meta.unity_mesh = cached;
                    auto [it, _] = meshes_.emplace(key, ait2->second.meta);
                    ++stats_.mesh_cache_hits;
                    return &it->second;
                }
                ait2->second.root.Reset();
                ab_meshes_.erase(ait2);
            }
        }
        Object* asset = LoadBundleAsset(rt, bundle_path, asset_name);
        auto* mesh_cls = rt.TryFindClass("UnityEngine", "Mesh", "UnityEngine.CoreModule");
        if (asset && mesh_cls && rt.IsInstance(asset, mesh_cls)) {
            LoadedMeshAsset rec;
            rec.unity_mesh = asset;
            rec.size = {1.0f, 1.0f, 1.0f};
            std::uint64_t bgen = 0;
            if (const auto bit = bundles_.find(resolved_bundle); bit != bundles_.end()) {
                bgen = bit->second.generation;
            }
            RootedAbMesh rooted;
            rooted.root.Reset(rt, asset);
            rooted.meta = rec;
            rooted.bundle_key = resolved_bundle;
            rooted.bundle_generation = bgen;
            ab_meshes_.emplace(key, std::move(rooted));
            auto [it, _] = meshes_.emplace(key, rec);
            ++stats_.meshes_loaded;
            return &it->second;
        }
        meshes_.emplace(key, LoadedMeshAsset{});
        return nullptr;
    }

    if (mesh_path.empty()) return nullptr;
    const auto resolved = ResolvePath(mesh_path).lexically_normal();
    const std::string key = ToLowerSlash(PathToUtf8(resolved));
    if (const auto it = meshes_.find(key); it != meshes_.end()) {
        return it->second.unity_mesh ? &it->second : nullptr;
    }

    const DiskFileStamp stamp = ReadDiskFileStamp(resolved);
    if (const auto pit = persistent_meshes_.find(key); pit != persistent_meshes_.end()) {
        Object* cached = pit->second.obj.Get();
        const bool stamp_ok = stamp.valid &&
                              stamp.file_size == pit->second.file_size &&
                              stamp.mtime_ns == pit->second.mtime_ns;
        if (stamp_ok && unity::IsAlive(rt, cached)) {
            pit->second.last_use_seq = ++cache_use_seq_;
            pit->second.meta.unity_mesh = cached;
            auto [it, _] = meshes_.emplace(key, pit->second.meta);
            ++stats_.mesh_cache_hits;
            return &it->second;
        }
        pit->second.obj.Reset(&rt);
        persistent_meshes_.erase(pit);
        stats_.persistent_mesh_count = static_cast<std::int32_t>(persistent_meshes_.size());
    }

    MeshData md;
    std::array<float, 3> bmin{}, bmax{};
    std::string err;
    if (!ReadArkmFile(resolved, md, bmin, bmax, err)) {
        Warn(err);
        meshes_.emplace(key, LoadedMeshAsset{});
        return nullptr;
    }

    LoadedMeshAsset rec;
    rec.unity_mesh = CreateUnityMesh(rt, resolved.stem().string(), md);
    rec.bounds_min = bmin;
    rec.bounds_max = bmax;
    rec.size = {
        (std::max)(1e-4f, bmax[0] - bmin[0]),
        (std::max)(1e-4f, bmax[1] - bmin[1]),
        (std::max)(1e-4f, bmax[2] - bmin[2]),
    };
    rec.vertex_count = static_cast<std::int32_t>(md.positions.size());
    rec.triangle_count = static_cast<std::int32_t>(md.triangles.size() / 3);

    if (rec.unity_mesh && stamp.valid) {
        if (persistent_meshes_.size() >= kMaxPersistentMeshes) {
            EvictOldestPersistentMesh(rt);
        }
        unity::SetHideFlags(rt, rec.unity_mesh, unity::kHideFlagsDontUnloadUnusedAsset);
        PersistentMeshEntry entry;
        entry.obj.Reset(rt, rec.unity_mesh);
        entry.meta = rec;
        entry.file_size = stamp.file_size;
        entry.mtime_ns = stamp.mtime_ns;
        entry.last_use_seq = ++cache_use_seq_;
        persistent_meshes_.emplace(key, std::move(entry));
        stats_.persistent_mesh_count = static_cast<std::int32_t>(persistent_meshes_.size());
    }

    auto [it, _] = meshes_.emplace(key, rec);
    ++stats_.meshes_loaded;
    return &it->second;
}

Object* MapAssetLibrary::BuildSurfaceMaterial(Runtime& rt,
                                              std::string_view label,
                                              Object* host_mat,
                                              const SurfaceSpec& spec,
                                              Object* fallback_tex,
                                              float albedo_gain) {
    return BuildSurfaceMaterialImpl(rt, label, host_mat, spec, fallback_tex, albedo_gain, true);
}

Object* MapAssetLibrary::BuildSurfaceMaterialImpl(Runtime& rt,
                                                  std::string_view /*label*/,
                                                  Object* host_mat,
                                                  const SurfaceSpec& spec,
                                                  Object* fallback_tex,
                                                  float albedo_gain,
                                                  bool track_in_owned) {
    Object* albedo_tex = nullptr;
    if (!spec.bundle_path.empty() && !spec.asset_name.empty()) {
        if (Object* cloned_mat = LoadMaterialFromBundleImpl(rt, spec, track_in_owned)) {
            return cloned_mat;
        }
        Object* asset = LoadBundleAsset(rt, spec.bundle_path, spec.asset_name, spec.dep_bundles);
        auto* tex_cls = rt.TryFindClass("UnityEngine", "Texture", "UnityEngine.CoreModule");
        if (asset && tex_cls && rt.IsInstance(asset, tex_cls)) {
            albedo_tex = asset;
        } else if (spec.texture_path.empty() && !spec.allow_null_main_tex) {
            return nullptr;
        }
    }
    if (!albedo_tex && !spec.texture_path.empty()) {
        albedo_tex = LoadTexture(rt, spec.texture_path, false, false);
    }
    if (!albedo_tex && !spec.allow_null_main_tex) {
        albedo_tex = fallback_tex;
    }

    Color tint{albedo_gain, albedo_gain, albedo_gain, spec.alpha};
    if (spec.tint.has_value()) {
        tint.r *= (*spec.tint)[0];
        tint.g *= (*spec.tint)[1];
        tint.b *= (*spec.tint)[2];
    }
    tint.r = (std::min)(2.0f, tint.r);
    tint.g = (std::min)(2.0f, tint.g);
    tint.b = (std::min)(2.0f, tint.b);

    Object* normal_tex = LoadTexture(rt, spec.normal_path, false, true);
    Object* metallic_tex = LoadTexture(rt, spec.metallic_path, false, true);
    Object* emission_tex = LoadTexture(rt, spec.emission_path, false, false);
    Object* dissolve_tex = LoadTexture(rt, spec.dissolve_path, false, true);

    Object* mat = nullptr;
    const bool is_static_pbr_shader =
        spec.shader_name.empty() ||
        spec.shader_name == "Standard" ||
        spec.shader_name == "Torappu/Scene/Standard" ||
        spec.shader_name == "Torappu/Scene/StandardDirectional" ||
        spec.shader_name == "Torappu/Scene/StandardBloom" ||
        spec.shader_name == "Torappu/Scene/StandardRealtimeShadow";
    const bool use_rt_lights_shader =
        (realtime_lights_shader_ != nullptr) &&
        is_static_pbr_shader &&
        spec.wave_scale <= 0.0f &&
        spec.dissolve <= 0.0f;
    if (use_rt_lights_shader) {
        auto* mat_cls = rt.FindClass("UnityEngine", "Material", "UnityEngine.CoreModule");
        mat = rt.New(mat_cls, false);
        std::array<void*, 1> ctor_args{realtime_lights_shader_};
        rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialCtorShader), ctor_args);
        if (albedo_tex) {
            std::array<void*, 1> ta{albedo_tex};
            rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialSetMainTexture), ta);
        }
        Color c = tint;
        std::array<void*, 1> ca{&c};
        rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialSetColor), ca);
        Object* cull_p = rt.NewString("_Cull");
        std::array<void*, 1> ha{cull_p};
        if (UnboxOr<bool>(rt, rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialHasPropertyByName), ha), false)) {
            float cull_back = 2.0f;
            std::array<void*, 2> sa{cull_p, &cull_back};
            rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialSetFloatByName), sa);
        }
    } else {
        mat = CloneSceneShaderMaterial(rt, host_mat, albedo_tex, tint, spec.shader_name);
    }

    if (mat && spec.blend_mode == BlendMode::Opaque && emission_tex && albedo_tex) {
        const std::string sh_name =
            UnityObjectName(rt, rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialGetShader)));
        if (sh_name == "Torappu/Scene/Standard") {
            const auto ec = spec.emission_color.value_or(std::array<float, 3>{1.0f, 1.0f, 1.0f});
            const std::string ckey =
                "comp:" + std::to_string(reinterpret_cast<std::uintptr_t>(albedo_tex)) + "+" +
                std::to_string(reinterpret_cast<std::uintptr_t>(emission_tex)) + "|" +
                std::to_string(static_cast<int>(ec[0] * 100.0f)) + "," +
                std::to_string(static_cast<int>(ec[1] * 100.0f)) + "," +
                std::to_string(static_cast<int>(ec[2] * 100.0f));
            Object* comp_tex = nullptr;
            if (const auto it = textures_.find(ckey); it != textures_.end()) {
                comp_tex = it->second;
            } else if (const auto dit = live_derived_textures_.find(ckey); dit != live_derived_textures_.end()) {
                Object* cached = dit->second.obj.Get();
                if (unity::IsAlive(rt, cached)) {
                    comp_tex = cached;
                    textures_.emplace(ckey, comp_tex);
                    ++stats_.texture_cache_hits;
                } else {
                    dit->second.obj.Reset(&rt);
                    live_derived_textures_.erase(dit);
                }
            }
            if (!comp_tex) {
                comp_tex = CompositeEmissionOntoAlbedo(rt, albedo_tex, emission_tex, ec);
                textures_.emplace(ckey, comp_tex);
                if (comp_tex && comp_tex != albedo_tex) {
                    unity::SetHideFlags(rt, comp_tex, unity::kHideFlagsDontUnloadUnusedAsset);
                    CachedDerivedTexture dt;
                    dt.obj.Reset(rt, comp_tex);
                    dt.raw_ptr = comp_tex;
                    live_derived_textures_.emplace(ckey, std::move(dt));
                }
            }
            if (comp_tex && comp_tex != albedo_tex) {
                std::array<void*, 1> ta{comp_tex};
                rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialSetMainTexture), ta);
            }
        }
    }

    ApplyPbrSidecars(rt, mat, normal_tex, metallic_tex, emission_tex, dissolve_tex, spec);
    if (mat && track_in_owned) {
        owned_materials_.emplace_back(rt, mat);
    }
    return mat;
}

void MapAssetLibrary::CollectSurfaceDeps(Runtime& rt,
                                         const SurfaceSpec& spec,
                                         std::vector<std::pair<std::filesystem::path, DiskStamp>>& out_files,
                                         std::vector<std::pair<std::string, std::uint64_t>>& out_bundles) {
    auto add_file = [&](std::string_view p) {
        if (p.empty()) return;
        const auto resolved = ResolvePath(p).lexically_normal();
        const DiskFileStamp st = ReadDiskFileStamp(resolved);
        if (st.valid) out_files.emplace_back(resolved, DiskStamp{st.file_size, st.mtime_ns, true});
    };
    add_file(spec.texture_path);
    add_file(spec.normal_path);
    add_file(spec.metallic_path);
    add_file(spec.emission_path);
    add_file(spec.dissolve_path);

    auto add_bundle = [&](std::string_view bp) {
        if (bp.empty()) return;
        const auto resolved = ResolveBundlePath(rt, bp);
        const std::string resolved_str = PathToUtf8(resolved);
        const DiskFileStamp st = ReadDiskFileStamp(resolved);
        if (st.valid) out_files.emplace_back(resolved, DiskStamp{st.file_size, st.mtime_ns, true});
        if (const auto bit = bundles_.find(resolved_str); bit != bundles_.end()) {
            out_bundles.emplace_back(resolved_str, bit->second.generation);
        }
    };
    add_bundle(spec.bundle_path);
    for (const auto& dep : spec.dep_bundles) add_bundle(dep);
}

bool MapAssetLibrary::ValidateCachedMaterial(Runtime& rt, CachedMaterialEntry& entry) {
    if (!entry.obj) return false;
    Object* cached = entry.obj.Get();
    if (!cached || !unity::IsAlive(rt, cached)) return false;
    if (entry.verified_this_build) return true;

    for (const auto& [path, expected] : entry.file_deps) {
        if (!expected.valid) continue;
        const DiskFileStamp cur = ReadDiskFileStamp(path);
        if (!cur.valid || cur.file_size != expected.file_size || cur.mtime_ns != expected.mtime_ns) {
            return false;
        }
    }
    for (const auto& [bkey, expected_gen] : entry.bundle_deps) {
        const auto bit = bundles_.find(bkey);
        if (bit == bundles_.end() || bit->second.generation != expected_gen) return false;
    }
    entry.verified_this_build = true;
    ++stats_.material_cache_hits;
    return true;
}

Object* MapAssetLibrary::GetOrBuildMaterial(Runtime& rt,
                                            std::string_view cache_tag,
                                            Object* host_mat,
                                            const SurfaceSpec& spec,
                                            Object* fallback_tex,
                                            float albedo_gain) {
    std::string key(cache_tag);
    key += "|t=" + spec.texture_path + "|n=" + spec.normal_path + "|mg=" + spec.metallic_path +
           "|e=" + spec.emission_path + "|ds=" + spec.dissolve_path;
    key += "|b=" + spec.bundle_path + "#" + spec.asset_name + "|sh=" + spec.shader_name;
    if (!spec.dep_bundles.empty()) {
        key += "|deps=";
        for (const auto& d : spec.dep_bundles) { key += d; key += ';'; }
    }
    if (!spec.color_overrides.empty()) {
        std::vector<std::string> ck;
        ck.reserve(spec.color_overrides.size());
        for (const auto& [k, _] : spec.color_overrides) ck.push_back(k);
        std::sort(ck.begin(), ck.end());
        key += "|co=";
        for (const auto& k : ck) {
            const auto& v = spec.color_overrides.at(k);
            key += k + ":" + std::to_string(static_cast<int>(std::lround(v[0] * 1000.0f))) + "," +
                   std::to_string(static_cast<int>(std::lround(v[1] * 1000.0f))) + "," +
                   std::to_string(static_cast<int>(std::lround(v[2] * 1000.0f))) + "," +
                   std::to_string(static_cast<int>(std::lround(v[3] * 1000.0f))) + ";";
        }
    }
    if (!spec.float_overrides.empty()) {
        std::vector<std::string> fk;
        fk.reserve(spec.float_overrides.size());
        for (const auto& [k, _] : spec.float_overrides) fk.push_back(k);
        std::sort(fk.begin(), fk.end());
        key += "|fo=";
        for (const auto& k : fk) {
            key += k + ":" + std::to_string(static_cast<int>(std::lround(spec.float_overrides.at(k) * 1000.0f))) + ";";
        }
    }
    key += "|m=" + std::to_string(static_cast<int>(spec.blend_mode)) +
           "|rq=" + std::to_string(spec.render_queue);
    key += "|uv=" + std::to_string(static_cast<int>(spec.uv_scale[0] * 100.0f)) + "," +
           std::to_string(static_cast<int>(spec.uv_scale[1] * 100.0f)) + "," +
           std::to_string(static_cast<int>(spec.uv_offset[0] * 100.0f)) + "," +
           std::to_string(static_cast<int>(spec.uv_offset[1] * 100.0f));
    key += "|a=" + std::to_string(static_cast<int>(spec.alpha * 100.0f)) +
           "|c=" + std::to_string(static_cast<int>(spec.alpha_cutoff * 100.0f)) +
           "|g=" + std::to_string(static_cast<int>(spec.glossiness * 100.0f)) +
           "|mt=" + std::to_string(static_cast<int>(spec.metallic * 100.0f)) +
           "|bs=" + std::to_string(static_cast<int>(spec.bump_scale * 100.0f)) +
           "|w=" + std::to_string(static_cast<int>(spec.wave_scale * 1000.0f)) +
           "|dv=" + std::to_string(static_cast<int>(spec.dissolve * 100.0f)) +
           "|nm=" + std::to_string(spec.allow_null_main_tex ? 1 : 0);
    key += "|ag=" + std::to_string(static_cast<int>(std::lround(albedo_gain * 1000.0f))) +
           "|rts=" + std::to_string(reinterpret_cast<std::uintptr_t>(realtime_lights_shader_)) +
           "|hm=" + std::to_string(reinterpret_cast<std::uintptr_t>(host_mat)) +
           "|fb=" + std::to_string(reinterpret_cast<std::uintptr_t>(fallback_tex));
    if (spec.tint.has_value()) {
        key += "|rgb=" + std::to_string(static_cast<int>((*spec.tint)[0] * 100.0f)) + "," +
               std::to_string(static_cast<int>((*spec.tint)[1] * 100.0f)) + "," +
               std::to_string(static_cast<int>((*spec.tint)[2] * 100.0f));
    }
    if (spec.emission_color.has_value()) {
        key += "|em=" + std::to_string(static_cast<int>((*spec.emission_color)[0] * 100.0f)) + "," +
               std::to_string(static_cast<int>((*spec.emission_color)[1] * 100.0f)) + "," +
               std::to_string(static_cast<int>((*spec.emission_color)[2] * 100.0f));
    }
    if (const auto it = materials_.find(key); it != materials_.end()) {
        if (!it->second.obj) return nullptr;
        if (ValidateCachedMaterial(rt, it->second)) return it->second.obj.Get();
        it->second.obj.Reset(&rt);
        materials_.erase(it);
        stats_.cached_material_count = static_cast<std::int32_t>(materials_.size());
    }

    const bool is_mutated_water_layer =
        (cache_tag.rfind("wlayer:", 0) == 0) && !spec.bundle_path.empty() && !spec.asset_name.empty();
    const bool has_transient_fallback =
        (fallback_tex != nullptr && !IsCachedTexture(fallback_tex) &&
         UnityObjectName(rt, fallback_tex).rfind("__", 0) == 0);
    const bool reusable = !is_mutated_water_layer && !has_transient_fallback;

    Object* mat = BuildSurfaceMaterialImpl(rt, cache_tag, host_mat, spec, fallback_tex, albedo_gain, false);
    CachedMaterialEntry entry;
    if (mat) entry.obj.Reset(rt, mat);
    entry.raw_ptr = mat;
    entry.verified_this_build = true;
    entry.reusable_across_rebuilds = reusable;
    if (mat && reusable) {
        CollectSurfaceDeps(rt, spec, entry.file_deps, entry.bundle_deps);
    }
    materials_.emplace(std::move(key), std::move(entry));
    stats_.cached_material_count = static_cast<std::int32_t>(materials_.size());
    return mat;
}

bool MapAssetLibrary::SpawnTilePad(Runtime& rt,
                                   Object* tile,
                                   Object* parent_tf,
                                   const TileMeshSpec& spec,
                                   Object* host_mat,
                                   Object* fallback_tex,
                                   float albedo_gain,
                                   std::int32_t row, std::int32_t col,
                                   float world_x, float world_y,
                                   float top_z, float base_lowland_z,
                                   bool attach_native_highlight,
                                   float rotation_deg,
                                   Object** out_mr,
                                   bool protect_vanilla_effect,
                                   bool prohibit_highlight,
                                   bool align_base_on_surface) {
    if (out_mr) *out_mr = nullptr;
    const LoadedMeshAsset* asset = LoadMesh(rt, spec.mesh_path, spec.bundle_path, spec.asset_name);
    if (!asset || !asset->unity_mesh) return false;

    Object* mat = GetOrBuildMaterial(rt, "pad:" + spec.mesh_path, host_mat,
                                     spec.material, fallback_tex, albedo_gain);
    if (!mat) return false;

    const bool cast_sh = spec.cast_shadows && (spec.material.blend_mode != BlendMode::Transparent);
    const std::string name = (align_base_on_surface ? "tile_overlay_" : "tile_pad_") +
                             std::to_string(row) + "_" + std::to_string(col);
    Object* spawned_mr = nullptr;
    Object* go = SpawnMeshObject(rt, name, parent_tf, asset->unity_mesh, mat,
                                 cast_sh, true, &spawned_mr);
    if (!go) return false;
    ApplyRendererSortingLayer(rt, spawned_mr, "Map_Tile", -1);
    if (out_mr && spec.material.blend_mode != BlendMode::Transparent) {
        *out_mr = spawned_mr;
    }

    Object* tf = rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    float sx = (spec.xy_fit > 0.0f) ? (spec.xy_fit / (std::max)(0.2f, asset->size[0])) : 1.0f;
    float sy = (spec.xy_fit > 0.0f) ? (spec.xy_fit / (std::max)(0.2f, asset->size[1])) : 1.0f;
    float sz = spec.z_scale;
    const float eff_z_offset = protect_vanilla_effect ? (std::max)(spec.z_offset, 0.004f) : spec.z_offset;
    if (!align_base_on_surface && spec.fit_to_tile_height) {
        const float target_h = (std::max)(0.12f, base_lowland_z - (top_z + eff_z_offset));
        sz = (target_h / (std::max)(0.05f, asset->size[2])) * spec.z_scale;
    }
    const float pos_z = (top_z + eff_z_offset) -
        (align_base_on_surface ? asset->bounds_max[2] : asset->bounds_min[2]) * sz;

    if (align_base_on_surface && parent_tf) {
        if (const auto* get_ls = rt.TryFindMethod(parent_tf, "get_lossyScale", 0)) {
            const Vector3 pls = UnboxOr<Vector3>(rt, rt.Call(parent_tf, get_ls), Vector3{1.0f, 1.0f, 1.0f});
            if (std::fabs(pls.x - 1.0f) > 1e-3f || std::fabs(pls.y - 1.0f) > 1e-3f || std::fabs(pls.z - 1.0f) > 1e-3f) {
                if (std::fabs(pls.x) > 0.05f) sx /= pls.x;
                if (std::fabs(pls.y) > 0.05f) sy /= pls.y;
                if (std::fabs(pls.z) > 0.05f) sz /= pls.z;
            }
        }
    }

    Vector3 pos{world_x, world_y, pos_z};
    Vector3 scl{sx, sy, sz};
    std::array<void*, 1> p_args{&pos};
    std::array<void*, 1> s_args{&scl};
    rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetPosition), p_args);
    if (std::fabs(rotation_deg) > 1e-3f) {
        Vector3 rot{0.0f, 0.0f, rotation_deg};
        std::array<void*, 1> r_args{&rot};
        rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetEulerAngles), r_args);
    }
    rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetLocalScale), s_args);

    if (attach_native_highlight && tile) {
        AttachMeshTileGraphic(rt, tile, go, !prohibit_highlight);
    }
    ++stats_.tile_pads_spawned;
    stats_.spawned_vertices += asset->vertex_count;
    stats_.spawned_triangles += asset->triangle_count;
    return true;
}

bool MapAssetLibrary::SpawnProp(Runtime& rt,
                                Object* parent_tf,
                                const PropPlacementSpec& spec,
                                Object* host_mat,
                                Object* fallback_tex,
                                float albedo_gain,
                                const MapGridSnapshot& grid,
                                const MapTopology& topo,
                                Object** out_mr) {
    if (out_mr) *out_mr = nullptr;
    float anchor_x = spec.offset[0];
    float anchor_y = spec.offset[1];
    float anchor_z = spec.offset[2];

    if (!spec.use_world_pos && grid.width > 0 && grid.height > 0 &&
        spec.row >= 0 && spec.row < grid.height && spec.col >= 0 && spec.col < grid.width) {
        const std::size_t idx = static_cast<std::size_t>(spec.row * grid.width + spec.col);
        anchor_x = grid.cells[idx].world_x + spec.offset[0];
        anchor_y = grid.cells[idx].world_y + spec.offset[1];
        const float base_z = (topo.cells[idx].kind == CellKind::Void)
            ? topo.base_highland_z
            : topo.cells[idx].top_z;
        anchor_z = base_z + spec.offset[2];
    }

    if (!spec.bundle_path.empty() && !spec.asset_name.empty()) {
        Object* asset = LoadBundleAsset(rt, spec.bundle_path, spec.asset_name);
        auto* go_cls = rt.TryFindClass("UnityEngine", "GameObject", "UnityEngine.CoreModule");
        if (asset && go_cls && rt.IsInstance(asset, go_cls)) {
            bool world_stays = false;
            std::array<void*, 3> i_args{asset, parent_tf, &world_stays};
            Object* inst = rt.Call(nullptr, rt.FindBoundMethod(MethodId::InstantiateUnderParent), i_args);
            if (!inst) return false;
            Object* tf = rt.Call(inst, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
            Vector3 pos{anchor_x, anchor_y, anchor_z};
            Vector3 rot{spec.rotation_deg[0], spec.rotation_deg[1], spec.rotation_deg[2]};
            Vector3 scl{spec.scale[0], spec.scale[1], spec.scale[2]};
            std::array<void*, 1> pa{&pos}, ra{&rot}, sa{&scl};
            rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetPosition), pa);
            rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetEulerAngles), ra);
            rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetLocalScale), sa);
            ++stats_.props_spawned;
            return true;
        }
    }

    const LoadedMeshAsset* asset = LoadMesh(rt, spec.mesh_path, spec.bundle_path, spec.asset_name);
    if (!asset || !asset->unity_mesh) return false;

    Object* mat = GetOrBuildMaterial(rt, "prop", host_mat, spec.material, fallback_tex, albedo_gain);
    if (!mat) return false;

    const bool cast_sh = spec.cast_shadows && (spec.material.blend_mode != BlendMode::Transparent);
    const std::string go_name = spec.name.empty()
        ? ("prop_" + std::to_string(spec.row) + "_" + std::to_string(spec.col))
        : spec.name;
    Object* spawned_mr = nullptr;
    Object* go = SpawnMeshObject(rt, go_name, parent_tf, asset->unity_mesh, mat,
                                 cast_sh, spec.receive_shadows, &spawned_mr);
    if (!go) return false;
    if (out_mr && spec.material.blend_mode != BlendMode::Transparent) {
        *out_mr = spawned_mr;
    }

    float sx = spec.scale[0], sy = spec.scale[1], sz = spec.scale[2];
    if (spec.fit_xy > 0.0f) {
        const float max_xy = (std::max)(0.05f, (std::max)(asset->size[0], asset->size[1]));
        const float fit = spec.fit_xy / max_xy;
        sx *= fit;
        sy *= fit;
        sz *= fit;
    }

    float pos_z = anchor_z;
    if (spec.align == PropAlignMode::BaseOnSurface) {
        pos_z = anchor_z - asset->bounds_max[2] * sz;
    } else if (spec.align == PropAlignMode::TopBelowSurface) {
        pos_z = anchor_z - asset->bounds_min[2] * sz;
    }

    Object* tf = rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    Vector3 pos{anchor_x, anchor_y, pos_z};
    Vector3 rot{spec.rotation_deg[0], spec.rotation_deg[1], spec.rotation_deg[2]};
    Vector3 scl{sx, sy, sz};
    std::array<void*, 1> pa{&pos}, ra{&rot}, sa{&scl};
    rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetPosition), pa);
    rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetEulerAngles), ra);
    rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetLocalScale), sa);

    ++stats_.props_spawned;
    stats_.spawned_vertices += asset->vertex_count;
    stats_.spawned_triangles += asset->triangle_count;
    return true;
}

}  // namespace ark::engine::custom_map
