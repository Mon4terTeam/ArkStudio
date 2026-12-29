#include "env_lighting_bridge.h"

#include "custom_map_util.h"
#include "map_geometry.h"
#include "unity_graphics.h"
#include "../il2cpp_helpers.h"
#include "../native_bindings.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <string>

namespace ark::engine::custom_map {
namespace {

using il2cpp::Object;
using il2cpp::Runtime;
using native::Color;
using native::Color32;
using native::MethodId;
using native::Vector3;

constexpr std::int32_t kDynamicHighlightLayer = 30;
constexpr float kDynamicCameraWorldZ = -24.0f;
constexpr float kDynamicQuadWorldZ = -18.0f;
constexpr std::array<Color, 3> kFogLevelColors = {
    Color{0.0f, 0.0f, 0.0f, 1.0f},
    Color{0.0f, 1.0f, 0.0f, 1.0f},
    Color{1.0f, 0.0f, 0.0f, 1.0f},
};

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

void ExcludeLayerFromOtherCameras(Runtime& rt, std::int32_t layer, Object* keep_cam = nullptr) {
    if (layer < 0 || layer > 31) return;
    const std::int32_t bit = static_cast<std::int32_t>(1u << static_cast<unsigned>(layer));
    auto* cam_cls = rt.TryFindClass("UnityEngine", "Camera", "UnityEngine.CoreModule");
    if (!cam_cls) return;
    const auto* get_mask = rt.TryFindMethod(cam_cls, "get_cullingMask", 0);
    const auto* set_mask = rt.TryFindMethod(cam_cls, "set_cullingMask", 1);
    const auto* get_go = rt.TryFindMethod(cam_cls, "get_gameObject", 0);
    if (!get_mask || !set_mask) return;

    auto strip_cam = [&](Object* cam) {
        if (!cam || cam == keep_cam) return;
        if (get_go) {
            if (Object* go = rt.Call(cam, get_go)) {
                const std::string nm = UnityObjectName(rt, go);
                if (nm == "__DynHighlightCamera" || nm == "__DynFogCamera") return;
            }
        }
        const std::int32_t mask = UnboxOr<std::int32_t>(rt, rt.Call(cam, get_mask), -1);
        if ((mask & bit) != 0) {
            std::int32_t new_mask = mask & ~bit;
            std::array<void*, 1> ma{&new_mask};
            rt.Call(cam, set_mask, ma);
        }
    };

    if (const auto* get_main = rt.TryFindMethod(cam_cls, "get_main", 0, true)) {
        strip_cam(rt.Call(nullptr, get_main));
    }
    if (auto* res_cls = rt.TryFindClass("UnityEngine", "Resources", "UnityEngine.CoreModule")) {
        if (const auto* find_all = rt.TryFindMethod(res_cls, "FindObjectsOfTypeAll", 1, true)) {
            Object* cam_t = rt.ClassTypeObject(cam_cls);
            std::array<void*, 1> a{cam_t};
            if (Object* arr = rt.Call(nullptr, find_all, a)) {
                const std::size_t n = rt.ArrayLength(arr);
                for (std::size_t i = 0; i < n; ++i) {
                    strip_cam(rt.ArrayGetValue(arr, i));
                }
            }
        }
    }
}

Object* LoadOfficialMapsAsset(Runtime& rt,
                              MapAssetLibrary& assets,
                              std::string_view ab_prefix,
                              std::string_view asset_path,
                              il2cpp::Class* expected_cls = nullptr) {
    const auto ab = assets.FindStreamingAbFile(rt, "arts/maps", ab_prefix, ".ab");
    if (!ab.empty()) {
        if (Object* obj = assets.LoadBundleAsset(rt, PathToUtf8(ab), asset_path)) {
            if (!expected_cls || rt.IsInstance(obj, expected_cls)) {
                return obj;
            }
        }
    }
    try {
        std::string logical(asset_path);
        if (logical.rfind("dyn/", 0) == 0) logical.erase(0, 4);
        const auto dot = logical.rfind('.');
        if (dot != std::string::npos) logical.resize(dot);
        Object* lp = rt.NewString(logical);
        std::array<void*, 1> ra{lp};
        if (Object* obj = rt.Call(nullptr, rt.FindBoundMethod(MethodId::LoadResource), ra)) {
            if (!expected_cls || rt.IsInstance(obj, expected_cls)) {
                return obj;
            }
        }
    } catch (const std::exception&) {}
    return nullptr;
}

Object* LoadHighlightTileShader(Runtime& rt, MapAssetLibrary& assets) {
    constexpr std::string_view kTargetShader = "Torappu/Scene/Special/HighlightTile";
    auto* sh_cls = rt.TryFindClass("UnityEngine", "Shader", "UnityEngine.CoreModule");
    auto* res_cls = rt.TryFindClass("UnityEngine", "Resources", "UnityEngine.CoreModule");
    const auto* find_sh = rt.FindBoundMethod(MethodId::ShaderFind);
    const auto* find_all = res_cls ? rt.TryFindMethod(res_cls, "FindObjectsOfTypeAll", 1, true) : nullptr;

    // 1. Direct Shader.Find.
    {
        Object* sname = rt.NewString(kTargetShader);
        std::array<void*, 1> sa{sname};
        if (Object* sh = rt.Call(nullptr, find_sh, sa)) return sh;
    }

    // 2. Scan already-loaded UnityEngine.Shader objects.
    if (sh_cls && find_all) {
        Object* sh_t = rt.ClassTypeObject(sh_cls);
        std::array<void*, 1> a{sh_t};
        if (Object* arr = rt.Call(nullptr, find_all, a)) {
            const std::size_t n = rt.ArrayLength(arr);
            for (std::size_t i = 0; i < n; ++i) {
                Object* cand = rt.ArrayGetValue(arr, i);
                if (cand && UnityObjectName(rt, cand) == kTargetShader) return cand;
            }
        }
    }

    auto extract_from_bundle = [&](Object* ab) -> Object* {
        if (!ab) return nullptr;
        {
            Object* an = rt.NewString("Assets/Torappu/Shaders/SceneStandard/Special/HighlightTile.shader");
            std::array<void*, 1> aa{an};
            if (Object* cand = rt.Call(ab, rt.FindBoundMethod(MethodId::AssetBundleLoadAsset), aa)) {
                if (!sh_cls || rt.IsInstance(cand, sh_cls)) return cand;
            }
        }
        if (Object* arr = rt.Call(ab, rt.FindBoundMethod(MethodId::AssetBundleLoadAllAssets))) {
            const std::size_t n = rt.ArrayLength(arr);
            for (std::size_t i = 0; i < n; ++i) {
                Object* cand = rt.ArrayGetValue(arr, i);
                if (!cand || (sh_cls && !rt.IsInstance(cand, sh_cls))) continue;
                if (UnityObjectName(rt, cand) == kTargetShader) return cand;
            }
        }
        return nullptr;
    };

    // 3. Check already-loaded AssetBundles matching `shaders/special*`.
    if (find_all) {
        if (auto* ab_cls = rt.TryFindClass("UnityEngine", "AssetBundle", "UnityEngine.AssetBundleModule")) {
            Object* ab_t = rt.ClassTypeObject(ab_cls);
            std::array<void*, 1> a{ab_t};
            if (Object* arr = rt.Call(nullptr, find_all, a)) {
                const std::size_t n = rt.ArrayLength(arr);
                for (std::size_t i = 0; i < n; ++i) {
                    Object* ab = rt.ArrayGetValue(arr, i);
                    if (!ab) continue;
                    const std::string nm = ToLowerAscii(UnityObjectName(rt, ab));
                    if (nm.find("shaders/special") != std::string::npos || nm == "special.ab") {
                        if (Object* sh = extract_from_bundle(ab)) return sh;
                    }
                }
            }
        }
    }

    // 4. Load shaders/special.*.ab from StreamingAssets/AB/Windows.
    const auto special_ab = assets.FindStreamingAbFile(rt, "shaders", "special.", ".ab");
    if (!special_ab.empty()) {
        if (Object* ab = assets.LoadBundle(rt, PathToUtf8(special_ab), false)) {
            if (Object* sh = extract_from_bundle(ab)) return sh;
        }
    }

    // 5. Fallback: ResourceManager logical path.
    const auto* load_res = rt.FindBoundMethod(MethodId::LoadResource);
    for (const char* logical : {
             "shaders/scenestandard/special/highlighttile",
             "torappu/shaders/scenestandard/special/highlighttile",
             "assets/torappu/shaders/scenestandard/special/highlighttile.shader"}) {
        try {
            Object* lp = rt.NewString(logical);
            std::array<void*, 1> ra{lp};
            if (Object* obj = rt.Call(nullptr, load_res, ra)) {
                if (!sh_cls || rt.IsInstance(obj, sh_cls)) return obj;
            }
        } catch (const std::exception&) {}
    }

    Object* sname = rt.NewString(kTargetShader);
    std::array<void*, 1> sa{sname};
    return rt.Call(nullptr, find_sh, sa);
}

Object* CreateLinearAnimationCurve(Runtime& rt) {
    float t0 = 0.0f, v0 = 0.0f, t1 = 1.0f, v1 = 1.0f;
    std::array<void*, 4> a{&t0, &v0, &t1, &v1};
    return rt.Call(nullptr, rt.FindBoundMethod(MethodId::AnimationCurveLinear), a);
}

Object* BuildHighlightQuadMaterial(Runtime& rt, Object* hl_shader, Color tint_color) {
    if (!hl_shader) return nullptr;
    auto* mat_cls = rt.TryFindClass("UnityEngine", "Material", "UnityEngine.CoreModule");
    if (!mat_cls) return nullptr;
    Object* mat = rt.New(mat_cls, false);
    std::array<void*, 1> ca{hl_shader};
    rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialCtorShader), ca);

    const auto* has_prop = rt.FindBoundMethod(MethodId::MaterialHasPropertyByName);
    {
        Object* cp = rt.NewString("_TintColor");
        std::array<void*, 1> ha{cp};
        if (UnboxOr<bool>(rt, rt.Call(mat, has_prop, ha), false)) {
            Color c = tint_color;
            std::array<void*, 2> c_args{cp, &c};
            rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialSetColorByName), c_args);
        }
    }
    {
        Object* sp = rt.NewString("_Strength");
        std::array<void*, 1> ha{sp};
        if (UnboxOr<bool>(rt, rt.Call(mat, has_prop, ha), false)) {
            float zero = 0.0f;
            std::array<void*, 2> s_args{sp, &zero};
            rt.Call(mat, rt.FindBoundMethod(MethodId::MaterialSetFloatByName), s_args);
        }
    }
    return mat;
}

void ComputeArenaCameraBounds(const MapGridSnapshot& grid, float& out_cx, float& out_cy, float& out_ortho) noexcept {
    float min_x = 1e9f, max_x = -1e9f;
    float min_y = 1e9f, max_y = -1e9f;
    for (const auto& cell : grid.cells) {
        min_x = (std::min)(min_x, cell.world_x);
        max_x = (std::max)(max_x, cell.world_x);
        min_y = (std::min)(min_y, cell.world_y);
        max_y = (std::max)(max_y, cell.world_y);
    }
    if (min_x > max_x || min_y > max_y) {
        out_cx = 0.0f;
        out_cy = 0.0f;
        out_ortho = 8.0f;
        return;
    }
    out_cx = 0.5f * (min_x + max_x);
    out_cy = 0.5f * (min_y + max_y);
    const float half_w = 0.5f * (max_x - min_x) + 1.5f;
    const float half_h = 0.5f * (max_y - min_y) + 1.5f;
    out_ortho = (std::max)(4.0f, (std::max)(half_w, half_h));
}

Object* FindLiveAct45SideManager(Runtime& rt) {
    Object* bc = GetBattleController(rt);
    if (!bc) return nullptr;
    auto* act45_cls = rt.TryFindClass("Torappu.Battle", "Act45SideManager");
    if (!act45_cls || !rt.HasField(rt.GetObjectClass(bc), "m_globalEnvSystemController")) return nullptr;
    Object* gesc = rt.GetFieldValue(bc, "m_globalEnvSystemController");
    if (!gesc || !rt.HasField(rt.GetObjectClass(gesc), "m_globalEnvSystemsTickList")) return nullptr;
    Object* list = rt.GetFieldValue(gesc, "m_globalEnvSystemsTickList");
    if (!list) return nullptr;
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
                if (mgr && rt.IsInstance(mgr, act45_cls)) return mgr;
            }
        }
    }
    return nullptr;
}

Object* SpawnDynamicHighlightCamera(Runtime& rt,
                                    Object* root_tf,
                                    const MapGridSnapshot& grid,
                                    MapAssetLibrary& assets,
                                    Object* hl_shader,
                                    bool want_night,
                                    std::int32_t target_layer,
                                    std::vector<il2cpp::ScopedRoot>* out_cameras,
                                    std::vector<il2cpp::ScopedUnityObject>* out_profiles) {
    if (!root_tf || !hl_shader) return nullptr;
    auto* cam_cls = rt.TryFindClass("UnityEngine", "Camera", "UnityEngine.CoreModule");
    auto* hc_cls = rt.TryFindClass("Torappu.Rendering", "HighlightCamera");
    auto* prof_cls = rt.TryFindClass("Torappu.Rendering", "HGSceneHighlightProfile");
    if (!cam_cls || !hc_cls || !prof_cls) return nullptr;

    const bool wide_arena = ((std::max)(grid.width, grid.height) > 20);
    Object* profile = nullptr;
    Object* official_shader = hl_shader;
    if (!want_night) {
        Object* official_profile = LoadOfficialMapsAsset(
            rt, assets, "playmodeprofile.",
            "dyn/arts/maps/playmodeprofile/scenehighlightprofile/hl_pollute_hlprofiles.asset",
            prof_cls);
        if (official_profile && rt.HasField(rt.GetObjectClass(official_profile), "highlightShader")) {
            if (Object* psh = rt.GetFieldValue(official_profile, "highlightShader")) {
                official_shader = psh;
                if (!wide_arena) {
                    profile = official_profile;
                }
            }
        }
    }
    if (!profile) {
        Object* pt = rt.ClassTypeObject(prof_cls);
        std::array<void*, 1> pa{pt};
        profile = rt.Call(nullptr, rt.FindBoundMethod(MethodId::ScriptableObjectCreateInstanceType), pa);
        if (!profile) return nullptr;
        const std::int32_t hl_size = wide_arena ? 1024 : (want_night ? 512 : 256);
        rt.SetField<std::int32_t>(profile, "highlightMapSize", hl_size);
        rt.SetField<std::int32_t>(profile, "depthSize", 0);
        SetRef(rt, profile, "highlightShader", official_shader);
        if (out_profiles) {
            out_profiles->emplace_back(rt, profile);
        }
    }

    float cx = 0.0f, cy = 0.0f, ortho_size = 8.0f;
    ComputeArenaCameraBounds(grid, cx, cy, ortho_size);

    Object* cam_go = CreateGameObject(rt, "__DynHighlightCamera", root_tf);
    bool inactive = false;
    std::array<void*, 1> off_a{&inactive};
    rt.Call(cam_go, rt.FindBoundMethod(MethodId::GameObjectSetActive), off_a);

    Object* cam_tf = rt.Call(cam_go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    Vector3 cpos{cx, cy, kDynamicCameraWorldZ};
    Vector3 crot{0.0f, 0.0f, 0.0f};
    std::array<void*, 1> pos_a{&cpos}, rot_a{&crot};
    rt.Call(cam_tf, rt.FindBoundMethod(MethodId::TransformSetPosition), pos_a);
    rt.Call(cam_tf, rt.FindBoundMethod(MethodId::TransformSetEulerAngles), rot_a);

    Object* cam_t = rt.ClassTypeObject(cam_cls);
    std::array<void*, 1> add_cam{cam_t};
    Object* cam = rt.Call(cam_go, rt.FindBoundMethod(MethodId::AddComponent), add_cam);
    if (!cam) return nullptr;

    bool ortho = true;
    float aspect = 1.0f;
    float near_p = 0.3f;
    float far_p = 12.0f;
    float depth = -10.0f;
    std::int32_t clear_solid = 2;  // CameraClearFlags.SolidColor
    Color bg = want_night ? Color{0.18f, 0.21f, 0.30f, 0.0f}
                          : Color{0.2426f, 0.2426f, 0.2426f, 0.0f};
    std::int32_t cmask = static_cast<std::int32_t>(1u << static_cast<unsigned>(target_layer));

    std::array<void*, 1> a_ortho{&ortho}, a_osize{&ortho_size}, a_asp{&aspect},
        a_near{&near_p}, a_far{&far_p}, a_dep{&depth}, a_cf{&clear_solid}, a_bg{&bg}, a_cm{&cmask};
    rt.Call(cam, "set_orthographic", a_ortho);
    rt.Call(cam, "set_orthographicSize", a_osize);
    rt.Call(cam, "set_aspect", a_asp);
    rt.Call(cam, "set_nearClipPlane", a_near);
    rt.Call(cam, "set_farClipPlane", a_far);
    rt.Call(cam, "set_depth", a_dep);
    rt.Call(cam, "set_clearFlags", a_cf);
    rt.Call(cam, "set_backgroundColor", a_bg);
    rt.Call(cam, "set_cullingMask", a_cm);

    ExcludeLayerFromOtherCameras(rt, target_layer, cam);

    Object* hc_t = rt.ClassTypeObject(hc_cls);
    std::array<void*, 1> add_hc{hc_t};
    Object* hc = rt.Call(cam_go, rt.FindBoundMethod(MethodId::AddComponent), add_hc);
    if (!hc) return nullptr;
    SetRef(rt, hc, "_profile", profile);

    bool active = true;
    std::array<void*, 1> on_a{&active};
    rt.Call(cam_go, rt.FindBoundMethod(MethodId::GameObjectSetActive), on_a);

    if (out_cameras) {
        out_cameras->emplace_back(rt, hc);
    }
    return hc;
}

Object* SpawnDynamicFogCamera(Runtime& rt,
                              Object* root_tf,
                              const MapGridSnapshot& grid,
                              const MapTopology& topo,
                              MapAssetLibrary& assets,
                              Object*& io_tile_profile,
                              std::int32_t target_layer,
                              std::vector<il2cpp::ScopedRoot>* out_fog_cameras,
                              std::vector<il2cpp::ScopedUnityObject>* out_profiles) {
    if (!root_tf) return nullptr;
    auto* go_cls = rt.TryFindClass("UnityEngine", "GameObject", "UnityEngine.CoreModule");
    auto* cam_cls = rt.TryFindClass("UnityEngine", "Camera", "UnityEngine.CoreModule");
    auto* fc_cls = rt.TryFindClass("Torappu.Rendering", "FogCamera");
    auto* fp_cls = rt.TryFindClass("Torappu.Rendering", "FogProfile");
    auto* htp_cls = rt.TryFindClass("Torappu.Rendering", "HighlightTileProfile");
    auto* mr_cls = rt.TryFindClass("UnityEngine", "MeshRenderer", "UnityEngine.CoreModule");
    if (!go_cls || !cam_cls || !fc_cls || !fp_cls || !mr_cls) return nullptr;

    Object* off_fog_prof = LoadOfficialMapsAsset(
        rt, assets, "playmodeprofile.",
        "dyn/arts/maps/playmodeprofile/fogprofile/samplefogprofile.asset", fp_cls);
    Object* off_tile_prof = htp_cls
        ? LoadOfficialMapsAsset(
              rt, assets, "playmodeprofile.",
              "dyn/arts/maps/playmodeprofile/fogprofile/sampletileprofile.asset", htp_cls)
        : nullptr;
    if (off_tile_prof) {
        io_tile_profile = off_tile_prof;
    }

    float cx = 0.0f, cy = 0.0f, ortho_size = 8.0f;
    ComputeArenaCameraBounds(grid, cx, cy, ortho_size);
    ortho_size = (std::max)(ortho_size, 6.0f) + 1.5f;
    const float fog_sheet_z = topo.base_lowland_z - 0.02f;

    Object* cam_go = nullptr;
    Object* cam = nullptr;
    Object* fc = nullptr;
    if (Object* cam_prefab = LoadOfficialMapsAsset(
            rt, assets, "effect.", "dyn/arts/maps/effect/sandbox/fog_cam.prefab", go_cls)) {
        bool world_stays = false;
        std::array<void*, 3> ia{cam_prefab, root_tf, &world_stays};
        cam_go = rt.Call(nullptr, rt.FindBoundMethod(MethodId::InstantiateUnderParent), ia);
        if (cam_go) {
            if (const auto* set_name = rt.TryFindMethod(cam_go, "set_name", 1)) {
                Object* nm = rt.NewString("__DynFogCamera");
                std::array<void*, 1> na{nm};
                rt.Call(cam_go, set_name, na);
            }
            Object* cam_t = rt.ClassTypeObject(cam_cls);
            Object* fc_t = rt.ClassTypeObject(fc_cls);
            std::array<void*, 1> a_cam{cam_t}, a_fc{fc_t};
            cam = rt.Call(cam_go, rt.FindBoundMethod(MethodId::GetComponent), a_cam);
            fc = rt.Call(cam_go, rt.FindBoundMethod(MethodId::GetComponent), a_fc);
        }
    }

    if (!cam_go || !cam || !fc) {
        cam_go = CreateGameObject(rt, "__DynFogCamera", root_tf);
        Object* cam_t = rt.ClassTypeObject(cam_cls);
        Object* fc_t = rt.ClassTypeObject(fc_cls);
        std::array<void*, 1> add_cam{cam_t}, add_fc{fc_t};
        cam = rt.Call(cam_go, rt.FindBoundMethod(MethodId::AddComponent), add_cam);
        fc = rt.Call(cam_go, rt.FindBoundMethod(MethodId::AddComponent), add_fc);
        if (!cam || !fc) return nullptr;
        Object* empty_mrs = rt.NewArray(mr_cls, 0);
        SetRefIfPresent(rt, fc, "_fogRenderers", empty_mrs);
    }

    Object* cam_tf = rt.Call(cam_go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    Vector3 cpos{cx, cy, -50.0f};
    Vector3 crot{0.0f, 0.0f, 0.0f};
    Vector3 cone{1.0f, 1.0f, 1.0f};
    std::array<void*, 1> pos_a{&cpos}, rot_a{&crot}, scl_a{&cone};
    rt.Call(cam_tf, rt.FindBoundMethod(MethodId::TransformSetPosition), pos_a);
    rt.Call(cam_tf, rt.FindBoundMethod(MethodId::TransformSetEulerAngles), rot_a);
    rt.Call(cam_tf, rt.FindBoundMethod(MethodId::TransformSetLocalScale), scl_a);

    bool ortho = true;
    float aspect = 1.0f;
    float near_p = 0.0f;
    float far_p = 15.0f;
    float depth = -10.0f;
    std::int32_t clear_solid = 2;
    Color bg{0.0f, 0.0f, 0.0f, 0.0f};
    std::int32_t cmask = static_cast<std::int32_t>(1u << static_cast<unsigned>(target_layer));

    std::array<void*, 1> a_ortho{&ortho}, a_osize{&ortho_size}, a_asp{&aspect},
        a_near{&near_p}, a_far{&far_p}, a_dep{&depth}, a_cf{&clear_solid}, a_bg{&bg}, a_cm{&cmask};
    rt.Call(cam, "set_orthographic", a_ortho);
    rt.Call(cam, "set_orthographicSize", a_osize);
    rt.Call(cam, "set_aspect", a_asp);
    rt.Call(cam, "set_nearClipPlane", a_near);
    rt.Call(cam, "set_farClipPlane", a_far);
    rt.Call(cam, "set_depth", a_dep);
    rt.Call(cam, "set_clearFlags", a_cf);
    rt.Call(cam, "set_backgroundColor", a_bg);
    rt.Call(cam, "set_cullingMask", a_cm);

    ExcludeLayerFromOtherCameras(rt, target_layer, cam);

    Object* cur_fp = rt.HasField(fc_cls, "_fogProfile") ? rt.GetFieldValue(fc, "_fogProfile") : nullptr;
    if (!cur_fp) {
        if (off_fog_prof) {
            SetRefIfPresent(rt, fc, "_fogProfile", off_fog_prof);
        } else {
            Object* fpt = rt.ClassTypeObject(fp_cls);
            std::array<void*, 1> fpa{fpt};
            Object* fp = rt.Call(nullptr, rt.FindBoundMethod(MethodId::ScriptableObjectCreateInstanceType), fpa);
            if (!fp) return nullptr;
            rt.SetField<std::int32_t>(fp, "rtSize", 16);
            if (out_profiles) out_profiles->emplace_back(rt, fp);
            SetRefIfPresent(rt, fc, "_fogProfile", fp);
        }
    }
    Object* cur_tp = rt.HasField(fc_cls, "_tileProfile") ? rt.GetFieldValue(fc, "_tileProfile") : nullptr;
    if (!cur_tp && io_tile_profile) {
        SetRefIfPresent(rt, fc, "_tileProfile", io_tile_profile);
    }

    const auto* get_parent = rt.FindBoundMethod(MethodId::TransformGetParent);
    const auto* set_layer = rt.FindBoundMethod(MethodId::GameObjectSetLayer);
    auto* mat_cls = rt.TryFindClass("UnityEngine", "Material", "UnityEngine.CoreModule");
    if (rt.HasField(fc_cls, "_fogRenderers")) {
        if (Object* farr = rt.GetFieldValue(fc, "_fogRenderers")) {
            const std::size_t fn = rt.ArrayLength(farr);
            Object* configured_holder = nullptr;
            for (std::size_t i = 0; i < fn; ++i) {
                Object* mr = rt.ArrayGetValue(farr, i);
                if (!mr) continue;
                Object* mgo = rt.Call(mr, "get_gameObject");
                Object* mtf = rt.Call(mr, "get_transform");
                if (mgo) {
                    std::int32_t def_lyr = 0;
                    std::array<void*, 1> la{&def_lyr};
                    rt.Call(mgo, set_layer, la);
                }
                if (mtf) {
                    if (Object* ptf = rt.Call(mtf, get_parent)) {
                        if (ptf != configured_holder && ptf != cam_tf) {
                            configured_holder = ptf;
                            Vector3 fpos{cx, cy, fog_sheet_z};
                            Vector3 frot{0.0f, 0.0f, 0.0f};
                            Vector3 fscl{2.0f, 2.0f, 1.0f};
                            std::array<void*, 1> fp_a{&fpos}, fr_a{&frot}, fs_a{&fscl};
                            rt.Call(ptf, rt.FindBoundMethod(MethodId::TransformSetPosition), fp_a);
                            rt.Call(ptf, rt.FindBoundMethod(MethodId::TransformSetEulerAngles), fr_a);
                            rt.Call(ptf, rt.FindBoundMethod(MethodId::TransformSetLocalScale), fs_a);
                            if (Object* pgo = rt.Call(ptf, "get_gameObject")) {
                                std::int32_t def_lyr = 0;
                                std::array<void*, 1> la{&def_lyr};
                                rt.Call(pgo, set_layer, la);
                            }
                        }
                    }
                    Vector3 lpos{0.0f, 0.0f, 0.0f};
                    Vector3 lrot{0.0f, 0.0f, 0.0f};
                    Vector3 lscl{ortho_size, ortho_size, 1.0f};
                    std::array<void*, 1> lp_a{&lpos}, lr_a{&lrot}, ls_a{&lscl};
                    rt.Call(mtf, rt.FindBoundMethod(MethodId::TransformSetLocalPosition), lp_a);
                    rt.Call(mtf, rt.FindBoundMethod(MethodId::TransformSetEulerAngles), lr_a);
                    rt.Call(mtf, rt.FindBoundMethod(MethodId::TransformSetLocalScale), ls_a);
                }
                if (mat_cls) {
                    if (Object* smat = rt.Call(mr, rt.FindBoundMethod(MethodId::RendererGetSharedMaterial))) {
                        Object* inst_mat = rt.New(mat_cls, false);
                        std::array<void*, 1> mc{smat};
                        rt.Call(inst_mat, rt.FindBoundMethod(MethodId::MaterialCtorMaterial), mc);
                        Object* zname = rt.NewString("_ZTest");
                        float zalways = 8.0f;
                        std::array<void*, 2> za{zname, &zalways};
                        rt.Call(inst_mat, rt.FindBoundMethod(MethodId::MaterialSetFloatByName), za);
                        std::array<void*, 1> sm{inst_mat};
                        rt.Call(mr, rt.FindBoundMethod(MethodId::RendererSetSharedMaterial), sm);
                    }
                }
            }
        }
    }

    if (const auto* init_m = rt.TryFindMethod(fc, "Init", 0)) {
        rt.Call(fc, init_m);
    } else if (const auto* on_init_m = rt.TryFindMethod(fc, "OnInit", 0)) {
        rt.Call(fc, on_init_m);
    }
    if (out_fog_cameras) {
        out_fog_cameras->emplace_back(rt, fc);
    }
    return fc;
}

void SnapNightHighlightTileOn(Runtime& rt, Object* hl_child, float strength) {
    if (!hl_child) return;
    auto* hte_cls = rt.TryFindClass("Torappu.Rendering", "HighlightTile");
    if (!hte_cls) return;
    Object* hte_t = rt.ClassTypeObject(hte_cls);
    bool inc = true;
    std::array<void*, 2> ca{hte_t, &inc};
    Object* ht = rt.Call(hl_child, rt.FindBoundMethod(MethodId::GetChildComponent), ca);
    if (!ht) return;
    SetFieldIfPresent(rt, ht, "crtStrength", strength);
    SetFieldIfPresent(rt, ht, "crtAnmTime", 1.0f);
    if (rt.HasField(rt.GetObjectClass(ht), "hlMesh")) {
        if (Object* mr = rt.GetFieldValue(ht, "hlMesh")) {
            bool en = true;
            std::array<void*, 1> ea{&en};
            rt.Call(mr, rt.FindBoundMethod(MethodId::RendererSetEnabled), ea);
        }
    }
    if (const auto* set_s = rt.TryFindMethod(ht, "SetStrength", 0)) {
        rt.Call(ht, set_s);
    }
}

MeshData BuildCenteredUnitQuad(float size) {
    MeshData md;
    const float h = 0.5f * size;
    const Color32 white{255, 255, 255, 255};
    md.positions = {{-h, -h, 0.0f}, {-h, h, 0.0f}, {h, h, 0.0f}, {h, -h, 0.0f}};
    md.normals = {{0, 0, -1}, {0, 0, -1}, {0, 0, -1}, {0, 0, -1}};
    md.uvs = {{0, 0}, {0, 1}, {1, 1}, {1, 0}};
    md.colors = {white, white, white, white};
    md.triangles = {0, 1, 2, 0, 2, 3};
    return md;
}

Object* CreateLightweightTileGraphicCarrier(Runtime& rt,
                                            Object* tile,
                                            Object* carriers_tf,
                                            std::int32_t row, std::int32_t col,
                                            float wx, float wy, float tz) {
    const std::string name = "tile_lit_carrier_" + std::to_string(row) + "_" + std::to_string(col);
    Object* go = CreateGameObject(rt, name, carriers_tf);
    Object* tf = rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    Vector3 pos{wx, wy, tz};
    std::array<void*, 1> pa{&pos};
    rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetPosition), pa);

    auto* tg_cls = rt.TryFindClass("Torappu.Battle", "TileGraphic");
    if (!tg_cls) return nullptr;
    Object* sys_t = rt.ClassTypeObject(tg_cls);
    std::array<void*, 1> add_args{sys_t};
    Object* tg = rt.Call(go, rt.FindBoundMethod(MethodId::AddComponent), add_args);
    if (!tg) return nullptr;

    std::array<void*, 1> ta{tile};
    rt.Call(tg, "SetTile", ta);
    bool prohibit = true;
    std::array<void*, 1> pha{&prohibit};
    rt.Call(tg, rt.FindBoundMethod(MethodId::TileGraphicSetProhibitHighlight), pha);

    Object* prev_g = rt.GetFieldValue(tile, "_graphic");
    SetRef(rt, tile, "_graphic", tg);
    if (Object* list = rt.GetFieldValue(tile, "_allGraphicList")) {
        if (prev_g && prev_g != tg) {
            std::array<void*, 1> ra{prev_g};
            rt.Call(list, "Remove", ra);
        }
        std::array<void*, 1> aa{tg};
        if (!UnboxOr<bool>(rt, rt.Call(list, "Contains", aa), false)) {
            rt.Call(list, "Add", aa);
        }
    }
    return tg;
}

Object* SpawnSyntheticHighlightChild(Runtime& rt,
                                     Object* parent_tf,
                                     VisionMode mode,
                                     Object* shared_quad_mesh,
                                     Object* shared_hl_mat,
                                     Object* shared_profile,
                                     std::int32_t target_layer) {
    Object* go = CreateGameObject(rt, "__HL_Quad", parent_tf);
    bool inactive = false;
    std::array<void*, 1> off_a{&inactive};
    rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectSetActive), off_a);

    if (target_layer >= 0) {
        std::int32_t lyr = target_layer;
        std::array<void*, 1> la{&lyr};
        rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectSetLayer), la);
    }

    Object* tf = rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    Vector3 zero{0.0f, 0.0f, 0.0f};
    std::array<void*, 1> lp{&zero};
    rt.Call(tf, rt.FindBoundMethod(MethodId::TransformSetLocalPosition), lp);

    auto* mf_cls = rt.FindClass("UnityEngine", "MeshFilter", "UnityEngine.CoreModule");
    auto* mr_cls = rt.FindClass("UnityEngine", "MeshRenderer", "UnityEngine.CoreModule");
    Object* mf_t = rt.ClassTypeObject(mf_cls);
    Object* mr_t = rt.ClassTypeObject(mr_cls);
    std::array<void*, 1> a_mf{mf_t}, a_mr{mr_t};
    Object* mf = rt.Call(go, rt.FindBoundMethod(MethodId::AddComponent), a_mf);
    Object* mr = rt.Call(go, rt.FindBoundMethod(MethodId::AddComponent), a_mr);
    if (mf && shared_quad_mesh) {
        std::array<void*, 1> ma{shared_quad_mesh};
        rt.Call(mf, rt.FindBoundMethod(MethodId::MeshFilterSetSharedMesh), ma);
    }
    if (mr && shared_hl_mat) {
        std::array<void*, 1> ma{shared_hl_mat};
        rt.Call(mr, rt.FindBoundMethod(MethodId::RendererSetSharedMaterial), ma);
    }

    const char* comp_name = "HighlightTile";
    switch (mode) {
        case VisionMode::Pollute: comp_name = "HighlightPolluteTile"; break;
        case VisionMode::Sight: comp_name = "HighlightLevelTile"; break;
        case VisionMode::Fog: comp_name = "FogTile"; break;
        case VisionMode::Night:
        case VisionMode::NightAndPollute:
        case VisionMode::None:
        default: comp_name = "HighlightTile"; break;
    }

    if (auto* comp_cls = rt.TryFindClass("Torappu.Rendering", comp_name)) {
        Object* ct = rt.ClassTypeObject(comp_cls);
        std::array<void*, 1> ca{ct};
        if (Object* comp = rt.Call(go, rt.FindBoundMethod(MethodId::AddComponent), ca)) {
            if (shared_profile) {
                SetRefIfPresent(rt, comp, "_profile", shared_profile);
            }
        }
    }

    bool active = true;
    std::array<void*, 1> on_a{&active};
    rt.Call(go, rt.FindBoundMethod(MethodId::GameObjectSetActive), on_a);
    return go;
}

}  // namespace

std::vector<SavedTileLitState> SnapshotTileHighlightStates(Runtime& rt,
                                                           Object* map,
                                                           const MapGridSnapshot& grid) {
    std::vector<SavedTileLitState> out;
    if (!map || grid.width <= 0 || grid.height <= 0) return out;

    const std::size_t n = static_cast<std::size_t>(grid.width * grid.height);
    out.resize(n);

    auto* hte_cls = rt.TryFindClass("Torappu.Rendering", "HighlightTileEffect");
    if (!hte_cls) return out;
    Object* hte_t = rt.ClassTypeObject(hte_cls);
    const auto* get_tile = rt.FindBoundMethod(MethodId::MapGetTile);
    const auto* get_child = rt.FindBoundMethod(MethodId::GetChildComponent);

    for (std::int32_t r = 0; r < grid.height; ++r) {
        for (std::int32_t c = 0; c < grid.width; ++c) {
            const std::size_t idx = static_cast<std::size_t>(r * grid.width + c);
            std::int32_t rr = r, cc = c;
            std::array<void*, 2> ta{&rr, &cc};
            Object* tile = rt.Call(map, get_tile, ta);
            if (!tile || !rt.HasField(rt.GetObjectClass(tile), "_graphic")) continue;

            Object* g = rt.GetFieldValue(tile, "_graphic");
            if (!g) continue;

            Object* ggo = rt.Call(g, "get_gameObject");
            if (!ggo) continue;
            bool inc = true;
            std::array<void*, 2> ca{hte_t, &inc};
            Object* hte = rt.Call(ggo, get_child, ca);
            if (!hte) continue;
            out[idx].has_host_hl_effect = true;

            auto* obj_cls = rt.GetObjectClass(hte);
            const std::string cname = rt.ClassName(obj_cls);
            if (cname.find("HighlightPolluteTile") != std::string::npos) {
                if (rt.HasField(obj_cls, "m_crtStrength")) {
                    const float s = rt.GetField<float>(hte, "m_crtStrength");
                    if (s > 1e-3f) {
                        out[idx].has_strength = true;
                        out[idx].strength = s;
                    }
                }
            } else if (cname.find("HighlightTile") != std::string::npos &&
                       cname.find("HighlightTileBase") == std::string::npos &&
                       cname.find("HighlightLevelTile") == std::string::npos) {
                if (rt.HasField(obj_cls, "crtStrength")) {
                    const float s = rt.GetField<float>(hte, "crtStrength");
                    if (s > 1e-3f) {
                        out[idx].has_lit_bool = true;
                        out[idx].lit_on = true;
                        out[idx].strength = s;
                        out[idx].anm_time = rt.HasField(obj_cls, "crtAnmTime")
                            ? rt.GetField<float>(hte, "crtAnmTime")
                            : 1.0f;
                    }
                }
            }
        }
    }
    return out;
}

EnvLightingBridgeStats AttachEnvLightingBridge(
    Runtime& rt,
    Object* map,
    Object* root_tf,
    const MapGridSnapshot& grid,
    const MapTopology& topo,
    const CustomMapConfig& cfg,
    const HarvestedScene& scene,
    MapAssetLibrary& assets,
    const std::vector<SavedTileLitState>* saved_states,
    std::vector<il2cpp::ScopedRoot>* out_dynamic_highlight_cameras,
    std::vector<il2cpp::ScopedRoot>* out_dynamic_fog_cameras,
    std::vector<il2cpp::ScopedUnityObject>* out_dynamic_profiles) {
    EnvLightingBridgeStats stats;
    if (!cfg.enable_env_lighting_bridge || !map || !root_tf) return stats;

    // 1. Strictly honor explicit `components.vision.mode` (zero implicit auto-mounting!).
    bool dyn_want_night = false;
    bool dyn_want_pollute = false;
    bool dyn_want_fog = false;
    const VisionMode req = cfg.components.vision.mode;
    switch (req) {
        case VisionMode::Night:
        case VisionMode::Sight:
            dyn_want_night = true;
            break;
        case VisionMode::Pollute:
            dyn_want_pollute = true;
            break;
        case VisionMode::Fog:
            dyn_want_fog = true;
            break;
        case VisionMode::NightAndPollute:
            dyn_want_night = true;
            dyn_want_pollute = true;
            break;
        case VisionMode::None:
        default:
            return stats;
    }
    stats.mode = req;
    stats.active = true;

    // 2. Construct standalone HighlightCamera / FogCamera + official materials/profiles.
    const std::int32_t target_layer = kDynamicHighlightLayer;
    stats.target_layer = target_layer;

    Object* active_hl_cam = nullptr;
    Object* active_fog_cam = nullptr;
    Object* hl_shader = (dyn_want_night || dyn_want_pollute) ? LoadHighlightTileShader(rt, assets) : nullptr;
    Object* linear_curve = CreateLinearAnimationCurve(rt);
    Object* night_mat = nullptr;
    Object* pollute_mat = nullptr;
    std::array<Object*, 3> fog_mats{nullptr, nullptr, nullptr};
    Object* night_profile = nullptr;
    Object* pollute_profile = nullptr;
    Object* fog_profile = nullptr;
    Object* shared_fog_quad_mesh = nullptr;

    auto make_tile_profile = [&](const char* cls_name, bool init_state, bool is_pollute) -> Object* {
        auto* pcls = rt.TryFindClass("Torappu.Rendering", cls_name);
        if (!pcls) return nullptr;
        Object* pt = rt.ClassTypeObject(pcls);
        std::array<void*, 1> pa{pt};
        Object* prof = rt.Call(nullptr, rt.FindBoundMethod(MethodId::ScriptableObjectCreateInstanceType), pa);
        if (!prof) return nullptr;
        SetFieldIfPresent(rt, prof, "initState", init_state);
        SetFieldIfPresent(rt, prof, "anmDuration", is_pollute ? 0.5f : 0.25f);
        if (linear_curve) SetRefIfPresent(rt, prof, "anmCurve", linear_curve);
        if (is_pollute) SetFieldIfPresent(rt, prof, "gapForUseAnim", 0.01f);
        if (out_dynamic_profiles) {
            out_dynamic_profiles->emplace_back(rt, prof);
        }
        return prof;
    };

    if (dyn_want_night || dyn_want_pollute) {
        if (!hl_shader) {
            assets.RecordWarning("GAP-5: Failed to load Torappu/Scene/Special/HighlightTile shader");
            stats.active = false;
            stats.mode = VisionMode::None;
            return stats;
        }
        active_hl_cam = SpawnDynamicHighlightCamera(
            rt, root_tf, grid, assets, hl_shader, dyn_want_night, target_layer,
            out_dynamic_highlight_cameras, out_dynamic_profiles);
        if (!active_hl_cam) {
            assets.RecordWarning("GAP-5: Failed to spawn dynamic HighlightCamera");
            stats.active = false;
            stats.mode = VisionMode::None;
            return stats;
        }
        stats.dynamic_highlight_camera_spawned = true;
        if (dyn_want_night) {
            night_mat = BuildHighlightQuadMaterial(rt, hl_shader, Color{0.54f, 0.53f, 0.50f, 1.0f});
            night_profile = make_tile_profile("HighlightTileProfile", false, false);
        }
        if (dyn_want_pollute) {
            auto* mat_cls = rt.TryFindClass("UnityEngine", "Material", "UnityEngine.CoreModule");
            if (Object* off_mat = LoadOfficialMapsAsset(
                    rt, assets, "effect.",
                    "dyn/arts/maps/effect/highlight/material/highlighttile_pollute.mat", mat_cls)) {
                if (mat_cls) {
                    Object* cloned = rt.New(mat_cls, false);
                    std::array<void*, 1> ca{off_mat};
                    rt.Call(cloned, rt.FindBoundMethod(MethodId::MaterialCtorMaterial), ca);
                    pollute_mat = cloned;
                } else {
                    pollute_mat = off_mat;
                }
            }
            if (!pollute_mat) {
                pollute_mat = BuildHighlightQuadMaterial(rt, hl_shader, Color{0.2784f, 0.0f, 0.0f, 1.0f});
            }
            auto* hptp_cls = rt.TryFindClass("Torappu.Rendering", "HighlightPolluteTileProfile");
            pollute_profile = LoadOfficialMapsAsset(
                rt, assets, "playmodeprofile.",
                "dyn/arts/maps/playmodeprofile/scenehighlightprofile/hltile_pollute_profiles.asset",
                hptp_cls);
            if (!pollute_profile) {
                pollute_profile = make_tile_profile("HighlightPolluteTileProfile", true, true);
            }
        }
    }

    if (dyn_want_fog) {
        active_fog_cam = SpawnDynamicFogCamera(
            rt, root_tf, grid, topo, assets, fog_profile, target_layer,
            out_dynamic_fog_cameras, out_dynamic_profiles);
        if (!fog_profile) {
            fog_profile = make_tile_profile("HighlightTileProfile", false, false);
        }
        if (active_fog_cam) {
            stats.dynamic_fog_camera_spawned = true;
        }
        Object* fog_sh = nullptr;
        const auto* find_sh = rt.FindBoundMethod(MethodId::ShaderFind);
        for (const char* sname : {
                 "Torappu/Particles/Additive",
                 "Particles/Additive",
                 "Legacy Shaders/Particles/Additive"}) {
            Object* sn = rt.NewString(sname);
            std::array<void*, 1> sa{sn};
            fog_sh = rt.Call(nullptr, find_sh, sa);
            if (fog_sh) break;
        }
        if (!fog_sh) {
            auto* sh_cls = rt.TryFindClass("UnityEngine", "Shader", "UnityEngine.CoreModule");
            auto* res_cls = rt.TryFindClass("UnityEngine", "Resources", "UnityEngine.CoreModule");
            if (sh_cls && res_cls) {
                if (const auto* find_all = rt.TryFindMethod(res_cls, "FindObjectsOfTypeAll", 1, true)) {
                    Object* sh_t = rt.ClassTypeObject(sh_cls);
                    std::array<void*, 1> a{sh_t};
                    if (Object* arr = rt.Call(nullptr, find_all, a)) {
                        const std::size_t sn_cnt = rt.ArrayLength(arr);
                        for (std::size_t si = 0; si < sn_cnt; ++si) {
                            Object* cand = rt.ArrayGetValue(arr, si);
                            if (cand && UnityObjectName(rt, cand) == "Torappu/Particles/Additive") {
                                fog_sh = cand;
                                break;
                            }
                        }
                    }
                }
            }
        }
        if (!fog_sh) fog_sh = hl_shader;
        if (fog_sh) {
            for (std::size_t li = 0; li < 3; ++li) {
                fog_mats[li] = BuildHighlightQuadMaterial(rt, fog_sh, kFogLevelColors[li]);
            }
        }
        const MeshData fqmd = BuildCenteredUnitQuad(1.20f);
        shared_fog_quad_mesh = CreateUnityMesh(rt, "__EnvBridge_FogQuad", fqmd);
    }

    // 3. Disable host ShadowCamera if present so HighlightCamera owns _HGShadowMatrix cleanly.
    if (active_hl_cam && scene.shadow_camera) {
        bool dis = false;
        std::array<void*, 1> da{&dis};
        rt.Call(scene.shadow_camera, rt.FindBoundMethod(MethodId::BehaviourSetEnabled), da);
        stats.shadow_camera_disabled = true;
    }

    const MeshData qmd = BuildCenteredUnitQuad(1.04f);
    Object* shared_quad_mesh = CreateUnityMesh(rt, "__EnvBridge_UnitQuad", qmd);

    Object* act45_mgr = dyn_want_night ? FindLiveAct45SideManager(rt) : nullptr;
    const il2cpp::Method* act45_check_lit = nullptr;
    if (act45_mgr) {
        if (auto* act45_cls = rt.TryFindClass("Torappu.Battle", "Act45SideManager")) {
            act45_check_lit = rt.TryFindMethod(act45_cls, "CheckTileInLight", 1);
        }
    }

    Object* carriers_root = CreateGameObject(rt, "__EnvLightingCarriers", root_tf);
    Object* carriers_tf = rt.Call(carriers_root, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
    auto* hte_cls = rt.TryFindClass("Torappu.Rendering", "HighlightTileEffect");
    Object* hte_t = hte_cls ? rt.ClassTypeObject(hte_cls) : nullptr;
    auto* fog_tile_cls = dyn_want_fog ? rt.TryFindClass("Torappu.Rendering", "FogTile") : nullptr;
    Object* fog_tile_t = fog_tile_cls ? rt.ClassTypeObject(fog_tile_cls) : nullptr;

    const auto* get_tile = rt.FindBoundMethod(MethodId::MapGetTile);
    const auto* get_child = rt.FindBoundMethod(MethodId::GetChildComponent);
    const auto* set_pos = rt.FindBoundMethod(MethodId::TransformSetPosition);
    const auto* set_lscale = rt.FindBoundMethod(MethodId::TransformSetLocalScale);
    const auto* set_euler = rt.FindBoundMethod(MethodId::TransformSetEulerAngles);
    const auto* get_comp = rt.FindBoundMethod(MethodId::GetComponent);
    auto* r_cls_hl = rt.TryFindClass("UnityEngine", "Renderer", "UnityEngine.CoreModule");
    const auto* set_pb = r_cls_hl ? rt.TryFindMethod(r_cls_hl, "SetPropertyBlock", 1) : nullptr;
    auto* mr_cls_hl = rt.TryFindClass("UnityEngine", "MeshRenderer", "UnityEngine.CoreModule");
    auto* mat_cls_hl = rt.TryFindClass("UnityEngine", "Material", "UnityEngine.CoreModule");

    const std::size_t n = static_cast<std::size_t>(topo.width * topo.height);
    for (std::size_t i = 0; i < n && i < topo.cells.size() && i < grid.cells.size(); ++i) {
        const auto& cell = topo.cells[i];
        const bool has_saved_hl = saved_states && i < saved_states->size() &&
                                  ((*saved_states)[i].has_host_hl_effect ||
                                   (*saved_states)[i].has_lit_bool ||
                                   (*saved_states)[i].has_strength);
        if (cell.kind == CellKind::Void && !has_saved_hl && !dyn_want_fog) continue;
        const auto& in = grid.cells[i];

        std::int32_t rr = in.row, cc = in.col;
        std::array<void*, 2> ta{&rr, &cc};
        Object* tile = rt.Call(map, get_tile, ta);
        if (!tile) continue;

        Object* g = rt.HasField(rt.GetObjectClass(tile), "_graphic") ? rt.GetFieldValue(tile, "_graphic") : nullptr;
        bool is_ours = false;
        if (g) {
            if (Object* gtf = rt.Call(g, "get_transform")) {
                is_ours = IsDescendantOfTransform(rt, gtf, root_tf);
            }
        }
        if (!is_ours) {
            g = CreateLightweightTileGraphicCarrier(rt, tile, carriers_tf, in.row, in.col,
                                                    in.world_x, in.world_y, cell.top_z);
            if (!g) continue;
            ++stats.carrier_graphics_created;
        }

        Object* ggo = rt.Call(g, "get_gameObject");
        Object* gtf = rt.Call(g, "get_transform");
        if (!ggo || !gtf) continue;

        if (hte_t) {
            bool inc = true;
            std::array<void*, 2> ca{hte_t, &inc};
            if (rt.Call(ggo, get_child, ca)) continue;
        }

        auto place_dyn_quad = [&](VisionMode qmode, Object* qmesh, Object* qmat, Object* qprof, float qz) -> Object* {
            Object* qgo = SpawnSyntheticHighlightChild(rt, gtf, qmode, qmesh, qmat, qprof, target_layer);
            if (qgo) {
                Object* htf = rt.Call(qgo, rt.FindBoundMethod(MethodId::GameObjectGetTransform));
                Vector3 wpos{in.world_x, in.world_y, qz};
                std::array<void*, 1> wp{&wpos};
                rt.Call(htf, set_pos, wp);
                Vector3 zero{0.0f, 0.0f, 0.0f};
                std::array<void*, 1> lr{&zero};
                rt.Call(htf, set_euler, lr);
                if (const auto* get_ls = rt.TryFindMethod(gtf, "get_lossyScale", 0)) {
                    const Vector3 pls = UnboxOr<Vector3>(rt, rt.Call(gtf, get_ls), Vector3{1.0f, 1.0f, 1.0f});
                    Vector3 ls{
                        (std::fabs(pls.x) > 0.05f) ? (1.0f / pls.x) : 1.0f,
                        (std::fabs(pls.y) > 0.05f) ? (1.0f / pls.y) : 1.0f,
                        (std::fabs(pls.z) > 0.05f) ? (1.0f / pls.z) : 1.0f,
                    };
                    std::array<void*, 1> lsa{&ls};
                    rt.Call(htf, set_lscale, lsa);
                }
            }
            return qgo;
        };

        Object* hl_child = nullptr;
        if (dyn_want_night) {
            hl_child = place_dyn_quad(
                (stats.mode == VisionMode::Sight) ? VisionMode::Sight : VisionMode::Night,
                shared_quad_mesh, night_mat, night_profile, kDynamicQuadWorldZ);
        }
        if (dyn_want_pollute) {
            Object* pq = place_dyn_quad(VisionMode::Pollute, shared_quad_mesh, pollute_mat, pollute_profile,
                                        dyn_want_night ? (kDynamicQuadWorldZ - 0.2f) : kDynamicQuadWorldZ);
            if (!hl_child) hl_child = pq;
        }
        if (dyn_want_fog) {
            std::size_t fog_lvl = 0;
            if (const auto* get_ti = rt.TryFindMethod(tile, "get_tileInfo", 0)) {
                const std::int32_t tmask = UnboxOr<std::int32_t>(rt, rt.Call(tile, get_ti), 0);
                if ((tmask & 8) != 0) fog_lvl = 2;
                else if ((tmask & 4) != 0) fog_lvl = 1;
            }
            Object* fq = place_dyn_quad(
                VisionMode::Fog,
                shared_fog_quad_mesh ? shared_fog_quad_mesh : shared_quad_mesh,
                fog_mats[fog_lvl],
                fog_profile,
                -45.0f);
            if (fq && fog_tile_t) {
                std::array<void*, 1> ca{fog_tile_t};
                if (Object* ft = rt.Call(fq, get_comp, ca)) {
                    SetFieldIfPresent(rt, ft, "m_color", kFogLevelColors[fog_lvl]);
                    SetFieldIfPresent(rt, ft, "m_targetColor", kFogLevelColors[fog_lvl]);
                }
                if (fog_lvl > 0) ++stats.states_restored;
            }
            if (!hl_child) hl_child = fq;
        }

        if (hl_child) {
            ++stats.highlight_children_attached;

            // Sync initial bright tiles from NightMapController (bit 8 = NIGHT) & Act45SideManager.
            bool synced_live = false;
            if (dyn_want_night) {
                if (const auto* get_adv = rt.TryFindMethod(tile, "get_advancedBuildableMask", 0)) {
                    const std::int32_t adv_mask = UnboxOr<std::int32_t>(rt, rt.Call(tile, get_adv), 8);
                    bool is_lit = (adv_mask & 8) == 0;
                    if (is_lit && act45_mgr && act45_check_lit) {
                        native::GridPosition gp{in.row, in.col};
                        std::array<void*, 1> ga{&gp};
                        is_lit = UnboxOr<bool>(rt, rt.Call(act45_mgr, act45_check_lit, ga), true);
                    }
                    if (is_lit) {
                        bool val = true;
                        std::array<void*, 1> sa{&val};
                        rt.Call(g, rt.FindBoundMethod(MethodId::TileGraphicSetLitStateBool), sa);
                        SnapNightHighlightTileOn(rt, hl_child, 1.0f);
                        ++stats.states_restored;
                        synced_live = true;
                    }
                }
            }

            // Re-apply any saved mid-battle highlight/pollution state right after attach.
            if (!synced_live && saved_states && i < saved_states->size()) {
                const auto& st = (*saved_states)[i];
                if (st.has_strength) {
                    if (const auto* set_ls_f = rt.TryFindMethod(g, "SetLitStrength", 1)) {
                        float val = st.strength;
                        std::array<void*, 1> sa{&val};
                        rt.Call(g, set_ls_f, sa);
                        ++stats.states_restored;
                    }
                } else if (st.has_lit_bool) {
                    bool val = st.lit_on;
                    std::array<void*, 1> sa{&val};
                    rt.Call(g, rt.FindBoundMethod(MethodId::TileGraphicSetLitStateBool), sa);
                    if (st.lit_on && st.strength > 1e-3f && hte_t) {
                        bool inc = true;
                        std::array<void*, 2> ca{hte_t, &inc};
                        if (Object* hte = rt.Call(hl_child, get_child, ca)) {
                            SetFieldIfPresent(rt, hte, "crtStrength", st.strength);
                            SetFieldIfPresent(rt, hte, "crtAnmTime", st.anm_time > 1e-3f ? st.anm_time : 1.0f);
                        }
                        if (mr_cls_hl && mat_cls_hl) {
                            Object* mr_t = rt.ClassTypeObject(mr_cls_hl);
                            std::array<void*, 2> ma{mr_t, &inc};
                            if (Object* hmr = rt.Call(hl_child, get_child, ma)) {
                                bool en = true;
                                std::array<void*, 1> ea{&en};
                                rt.Call(hmr, rt.FindBoundMethod(MethodId::RendererSetEnabled), ea);
                                if (set_pb) {
                                    Object* null_pb = nullptr;
                                    std::array<void*, 1> pba{null_pb};
                                    rt.Call(hmr, set_pb, pba);
                                }
                                if (Object* smat = rt.Call(hmr, rt.FindBoundMethod(MethodId::RendererGetSharedMaterial))) {
                                    Object* inst_mat = rt.New(mat_cls_hl, false);
                                    std::array<void*, 1> mc{smat};
                                    rt.Call(inst_mat, rt.FindBoundMethod(MethodId::MaterialCtorMaterial), mc);
                                    Object* sname = rt.NewString("_Strength");
                                    float sval = st.strength;
                                    std::array<void*, 2> fa{sname, &sval};
                                    rt.Call(inst_mat, rt.FindBoundMethod(MethodId::MaterialSetFloatByName), fa);
                                    std::array<void*, 1> sm{inst_mat};
                                    rt.Call(hmr, rt.FindBoundMethod(MethodId::RendererSetSharedMaterial), sm);
                                }
                            }
                        }
                    }
                    ++stats.states_restored;
                }
            }
        }
    }

    // Immediately refresh HighlightCamera's _renderTarget (_HGHighlightMap) for frame 0.
    if (active_hl_cam) {
        auto* hc_obj_cls = rt.GetObjectClass(active_hl_cam);
        Object* hcam = rt.HasField(hc_obj_cls, "_highlightCamera")
            ? rt.GetFieldValue(active_hl_cam, "_highlightCamera") : nullptr;
        Object* hrt = rt.HasField(hc_obj_cls, "_renderTarget")
            ? rt.GetFieldValue(active_hl_cam, "_renderTarget") : nullptr;
        if (hcam) {
            if (hrt) {
                if (const auto* set_tt = rt.TryFindMethod(hcam, "set_targetTexture", 1)) {
                    std::array<void*, 1> ta{hrt};
                    rt.Call(hcam, set_tt, ta);
                }
            }
            if (const auto* render_m = rt.TryFindMethod(hcam, "Render", 0)) {
                rt.Call(hcam, render_m);
            }
            if (hrt) {
                Object* pn = rt.NewString("_HGHighlightMap");
                std::array<void*, 1> pa{pn};
                std::int32_t pid = UnboxOr<std::int32_t>(
                    rt, rt.Call(nullptr, rt.FindBoundMethod(MethodId::ShaderPropertyToID), pa), 0);
                std::array<void*, 2> sa{&pid, hrt};
                rt.Call(nullptr, rt.FindBoundMethod(MethodId::ShaderSetGlobalTextureById), sa);
            }
        }
    }

    // Immediately render FogCamera once for frame 0 War Fog mask.
    if (active_fog_cam && rt.HasField(rt.GetObjectClass(active_fog_cam), "m_camera")) {
        if (Object* fcam = rt.GetFieldValue(active_fog_cam, "m_camera")) {
            if (const auto* render_m = rt.TryFindMethod(fcam, "Render", 0)) {
                rt.Call(fcam, render_m);
            }
        }
    }

    return stats;
}

}  // namespace ark::engine::custom_map
