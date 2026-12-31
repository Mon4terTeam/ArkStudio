#include "custom_injector.h"
#include "custom_injector_internal.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace ark::engine {
namespace {

using il2cpp::Class;
using il2cpp::Object;
using il2cpp::Runtime;
using namespace injector_detail;

bool LooksLikeJsonSkeleton(const std::string& path, const std::vector<std::uint8_t>& bytes) {
    const std::string low = util::NormalizeAssetPath(path);
    if (low.ends_with(".json") || low.ends_with(".json.txt")) return true;
    std::size_t i = 0;
    if (bytes.size() >= 3 && bytes[0] == 0xEF && bytes[1] == 0xBB && bytes[2] == 0xBF) i = 3;
    while (i < bytes.size() && (bytes[i] == ' ' || bytes[i] == '\t' || bytes[i] == '\r' || bytes[i] == '\n')) {
        ++i;
    }
    return i < bytes.size() && bytes[i] == '{';
}

class ScopedTempRenderTexture final {
public:
    ScopedTempRenderTexture(Runtime& rt, std::int32_t w, std::int32_t h, std::int32_t depth = 0)
        : rt_(rt) {
        std::array<void*, 3> args{&w, &h, &depth};
        rt_obj_ = rt_.Call(
            nullptr, rt_.FindBoundMethod(native::MethodId::RenderTextureGetTemporary), args);
    }

    ~ScopedTempRenderTexture() noexcept {
        if (!rt_obj_) return;
        try {
            std::array<void*, 1> args{rt_obj_};
            rt_.Call(nullptr,
                     rt_.FindBoundMethod(native::MethodId::RenderTextureReleaseTemporary), args);
        } catch (...) {}
    }

    Object* Get() const noexcept { return rt_obj_; }
    explicit operator bool() const noexcept { return rt_obj_ != nullptr; }

    ScopedTempRenderTexture(const ScopedTempRenderTexture&) = delete;
    ScopedTempRenderTexture& operator=(const ScopedTempRenderTexture&) = delete;

private:
    Runtime& rt_;
    Object* rt_obj_ = nullptr;
};

}  // namespace

namespace injector_detail {

void ApplySkinAnimationsToSpineAnimator(Runtime& rt, Object* spine_anim,
                                        const std::vector<SkinAnimationDef>& anims,
                                        const std::vector<SkinMixSettingDef>& mixes) {
    if (!spine_anim || (anims.empty() && mixes.empty())) return;
    auto* sa_cls = rt.TryFindClass("Torappu.Battle", "SpineAnimator");
    if (!sa_cls || !rt.IsInstance(spine_anim, sa_cls)) return;

    if (!anims.empty()) {
        if (auto* ad_cls = rt.TryFindClass("Torappu.Battle", "SpineAnimator+AnimationData")) {
            std::unordered_set<std::string> override_keys;
            for (const auto& a : anims) {
                if (!a.anim_key.empty() && !a.anim_name.empty()) {
                    override_keys.insert(a.anim_key);
                }
            }
            if (!override_keys.empty()) {
                std::vector<Object*> merged;
                if (Object* orig_arr = rt.GetField<Object*>(spine_anim, "_animations")) {
                    const std::size_t n = rt.ArrayLength(orig_arr);
                    merged.reserve(n + anims.size());
                    for (std::size_t i = 0; i < n; ++i) {
                        Object* elem = rt.ArrayGetValue(orig_arr, i);
                        if (!elem) continue;
                        const std::string k = ReadStrOr(rt, rt.GetField<Object*>(elem, "animKey"));
                        if (!override_keys.contains(k)) {
                            merged.push_back(elem);
                        }
                    }
                }
                for (const auto& a : anims) {
                    if (a.anim_key.empty() || a.anim_name.empty()) continue;
                    Object* ad = rt.New(ad_cls, true);
                    SetStr(rt, ad, "animKey", a.anim_key);
                    SetStr(rt, ad, "animName", a.anim_name);
                    rt.SetField<bool>(ad, "loop", a.loop);
                    rt.SetField<float>(ad, "speed", (a.speed > 0.0f) ? a.speed : 1.0f);
                    rt.SetField<bool>(ad, "ignoreMissing", a.ignore_missing);
                    merged.push_back(ad);
                }

                Object* new_arr = rt.NewArray(ad_cls, merged.size());
                for (std::size_t i = 0; i < merged.size(); ++i) {
                    rt.ArraySetValue(new_arr, i, merged[i]);
                }
                rt.SetField<Object*>(spine_anim, "_animations", new_arr);
                SafeSetField(rt, spine_anim, "m_initDataFlag", false);
                SafeSetRef(rt, spine_anim, "m_animationDict", nullptr);
            }
        }
    }

    if (!mixes.empty()) {
        if (auto* mix_cls = rt.TryFindClass("Torappu.Battle", "SpineAnimator+CustomMixAnimSetting")) {
            std::vector<Object*> merged_mix;
            if (Object* orig_mix = rt.GetField<Object*>(spine_anim, "_mixSettings")) {
                const std::size_t n = rt.ArrayLength(orig_mix);
                merged_mix.reserve(n + mixes.size());
                for (std::size_t i = 0; i < n; ++i) {
                    if (Object* elem = rt.ArrayGetValue(orig_mix, i)) {
                        merged_mix.push_back(elem);
                    }
                }
            }
            for (const auto& m : mixes) {
                Object* box = rt.New(mix_cls, false);
                SetStr(rt, box, "sourceAnimName", m.source_anim_name);
                SetStr(rt, box, "targetAnimName", m.target_anim_name);
                SetStr(rt, box, "mixAnimName", m.mix_anim_name);
                SetStr(rt, box, "illegalSourceAnimName", m.illegal_source_anim_name);
                SetStr(rt, box, "illegalTargetAnimName", m.illegal_target_anim_name);
                rt.SetField<bool>(box, "acceptAllSource", m.accept_all_source);
                merged_mix.push_back(box);
            }
            Object* new_mix = rt.NewArray(mix_cls, merged_mix.size());
            for (std::size_t i = 0; i < merged_mix.size(); ++i) {
                rt.ArraySetValue(new_mix, i, merged_mix[i]);
            }
            rt.SetField<Object*>(spine_anim, "_mixSettings", new_mix);
        }
    }
}

}  // namespace injector_detail

void CustomInjector::ResolveVisualSkin(Runtime& rt, std::string_view skin_id,
                                       std::string_view fallback_id, std::int32_t phase,
                                       std::string& out_skin_id, std::string& out_char_id,
                                       std::string_view unit_id) {
    out_skin_id.clear();
    out_char_id.clear();
    Object* skin_db = TrySingletonInstance(rt, "Torappu", "SkinDB");
    const auto* try_get_skin = skin_db ? rt.TryFindMethod(skin_db, "TryGetCharSkin", 2) : nullptr;

    const auto try_candidate = [&](std::string_view cand) -> bool {
        if (cand.empty()) return false;
        if (skin_db && try_get_skin) {
            Object* sdata = nullptr;
            Object* ks = rt.NewString(cand);
            std::array<void*, 2> args{ks, &sdata};
            if (UnboxOr<bool>(rt, rt.Call(skin_db, try_get_skin, args), false) && sdata) {
                out_skin_id = std::string(cand);
                out_char_id = ReadStrOr(rt, rt.GetField<Object*>(sdata, "charId"));
                if (out_char_id.empty()) out_char_id = std::string(cand);
                return true;
            }
        }
        Object* ks = rt.NewString(cand);
        std::array<void*, 1> qargs{ks};
        Object* query = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::QueryCharacter), qargs);
        if (query) {
            for (std::int32_t try_phase : {phase, std::int32_t{0}}) {
                std::int32_t ph = try_phase;
                Object* picked = nullptr;
                std::array<void*, 3> pargs{rt.Unbox(query), &ph, &picked};
                if (UnboxOr<bool>(
                        rt, rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::PickBuiltinSkin), pargs),
                        false) &&
                    picked) {
                    out_skin_id = ReadStrOr(rt, picked);
                    out_char_id = std::string(cand);
                    if (!out_skin_id.empty()) return true;
                }
                if (try_phase == 0) break;
            }
        }
        return false;
    };

    if (!unit_id.empty()) {
        const std::string ext_key = std::string(unit_id) + "@ext_spine";
        if (try_candidate(ext_key)) return;
    }
    if (try_candidate(skin_id)) return;
    if (try_candidate(fallback_id)) return;
    out_skin_id = std::string(skin_id);
    out_char_id = !skin_id.empty() ? std::string(skin_id) : std::string(fallback_id);
}

void CustomInjector::RegisterExternalSpineSkin(Runtime& rt, std::string_view unit_id,
                                               const ExternalSpineDef& spine_def,
                                               std::string_view fallback_char_id,
                                               std::int32_t skin_type, std::int32_t phase,
                                               std::int32_t layer,
                                               const SkinAnimOverrides& extra_overrides,
                                               std::string& out_skin_id, std::string& out_char_id) {
    out_skin_id.clear();
    out_char_id.clear();
    if (unit_id.empty() || spine_def.Empty()) return;

    Object* skin_db = SingletonInstance(rt, "Torappu", "SkinDB");
    if (!skin_db) {
        throw std::runtime_error("SkinDB.instance is null");
    }
    Object* skin_table = rt.Call(skin_db, "get_instData");
    Object* char_skins = skin_table ? rt.GetField<Object*>(skin_table, "charSkins") : nullptr;
    if (!char_skins) {
        throw std::runtime_error("SkinTable.charSkins is null");
    }

    // Clone a valid base CharSkinData so UI avatar/portrait/illust fields remain intact.
    std::string base_skin_id;
    std::string base_char_id;
    ResolveVisualSkin(rt, fallback_char_id, "char_002_amiya", phase, base_skin_id, base_char_id);
    Object* base_sdata = nullptr;
    if (!base_skin_id.empty()) {
        Object* ks = rt.NewString(base_skin_id);
        std::array<void*, 2> sargs{ks, &base_sdata};
        if (!UnboxOr<bool>(rt, rt.Call(skin_db, "TryGetCharSkin", sargs), false)) {
            base_sdata = nullptr;
        }
    }
    Object* cloned = nullptr;
    if (base_sdata) {
        cloned = rt.Call(base_sdata, rt.FindBoundMethod(native::MethodId::ObjectMemberwiseClone));
    } else {
        auto* csd_cls = rt.FindClass("Torappu", "CharSkinData");
        cloned = rt.New(csd_cls, true);
    }

    const std::string synth_skin_id = std::string(unit_id) + "@ext_spine";
    SetStr(rt, cloned, "skinId", synth_skin_id);
    SetStr(rt, cloned, "charId", unit_id);
    if (Object* bs_box = rt.GetFieldValue(cloned, "m_battleSkin")) {
        auto* bs_cls = rt.GetObjectClass(bs_box);
        rt.SetField<bool>(bs_box, "overwritePrefab", false);
        SetStr(rt, bs_box, "skinOrPrefabId", synth_skin_id);
        rt.SetField(cloned, "m_battleSkin", rt.Unbox(bs_box), rt.ValueSize(bs_cls));
    }

    owned_roots_.emplace_back(rt, cloned);
    TrackedDictPut(rt, SingletonDbSlot::SkinDbCharSkins, char_skins, synth_skin_id, cloned);

    std::int32_t st = skin_type;
    std::array<void*, 3> rargs{&st, rt.NewString(synth_skin_id), rt.NewString(unit_id)};
    Object* routed = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::ResourceRouterGetSkinPath), rargs);
    const std::string logical_skin_path = util::NormalizeAssetPath(ReadStrOr(rt, routed));
    if (logical_skin_path.empty()) {
        throw std::runtime_error("ResourceRouter.GetSkinPath returned empty path for " + synth_skin_id);
    }
    external_spine_routes_[logical_skin_path] =
        ExternalSpineRoute{std::string(unit_id), spine_def, extra_overrides, layer};

    out_skin_id = synth_skin_id;
    out_char_id = std::string(unit_id);
}

Object* CustomInjector::BuildExternalSpineGraphic(Runtime& rt, std::string_view unit_id,
                                                  std::string_view go_name, const ExternalSpineDef& def,
                                                  const SkinAnimOverrides& extra_overrides,
                                                  std::int32_t layer, bool apply_offset_on_root,
                                                  Object** out_spine_animator) {
    const std::string uid(unit_id);
    auto keep_unity_obj = [&](Object* obj) {
        if (!obj) return;
        unity::SetHideFlags(rt, obj, unity::kHideFlagsDontUnloadUnusedAsset);
        DontDestroyOnLoad(rt, obj);
        owned_unity_objects_.emplace_back(rt, obj);
    };

    // 1. Read raw external atlas text & skeleton file from disk
    const std::string atlas_text = util::ReadFileTextUtf8(util::NormalizeNativeFilePath(def.atlas_file));
    const std::vector<std::uint8_t> skel_bytes =
        util::ReadFileBytesUtf8(util::NormalizeNativeFilePath(def.skeleton_file));
    if (atlas_text.empty() || skel_bytes.empty()) {
        throw std::runtime_error("External Spine atlas or skeleton file is empty for " + uid);
    }

    // 2. Resolve canonical Arknights battle Spine shader (single RGBA PMA texture, Z-Distorted).
    // Prefer "Torappu/Spine/Skeleton-AlphaSplit (Z-Distorted)" FIRST (matching 100% of vanilla
    // Arknights PC Spine materials): every scene shader replacement (`Skeleton-AlphaSplit-Water`,
    // `WaterClip`, `Lit`, `Common`, `Filter`, `Outline-Battle`) uses `[ToggleOff] _UseAlphaTex`
    // (default 1.0 => samples unbound white `_AlphaTex` => opaque black boxes around transparent
    // PMA pixels unless `_UseAlphaTex=0` AND `_USEALPHATEX_OFF` are set!). Starting directly on
    // `Skeleton-AlphaSplit (Z-Distorted)` ensures both `_UseAlphaTex=0` and `_USEALPHATEX_OFF`
    // persist cleanly across `SpineShaderManager` shader swaps and resets.
    Object* shader = nullptr;
    for (const char* sname : {
             "Torappu/Spine/Skeleton-AlphaSplit (Z-Distorted)",
             "Torappu/Spine/Skeleton (Z-Distorted)",
             "Spine/Skeleton",
             "Sprites/Default",
         }) {
        Object* sstr = rt.NewString(sname);
        std::array<void*, 1> sargs{sstr};
        shader = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::ShaderFind), sargs);
        if (unity::IsAlive(rt, shader)) {
            break;
        }
        shader = nullptr;
    }
    if (!shader) {
        throw std::runtime_error("No usable Unity Spine shader found for external_spine(" + uid + ")");
    }

    // 3. Load each external PNG texture page and construct a matching Material
    auto* mat_cls = rt.FindClass("UnityEngine", "Material", "UnityEngine.CoreModule");
    auto* color_cls = rt.FindClass("UnityEngine", "Color", "UnityEngine.CoreModule");
    Object* white_color = rt.New(color_cls, false);
    rt.SetField<float>(white_color, "r", 1.0f);
    rt.SetField<float>(white_color, "g", 1.0f);
    rt.SetField<float>(white_color, "b", 1.0f);
    rt.SetField<float>(white_color, "a", 1.0f);

    Object* mat_arr = rt.NewArray(mat_cls, def.textures.size());
    for (std::size_t ti = 0; ti < def.textures.size(); ++ti) {
        Object* tex = unity::LoadPngTextureFromFile(
            rt, def.textures[ti], /*clamp_wrap=*/false, /*linear=*/false);
        if (!unity::IsAlive(rt, tex)) {
            throw std::runtime_error("ImageConversion.LoadImage failed for: " + def.textures[ti]);
        }

        if (def.straight_alpha) {
            if (Object* pixels = rt.Call(tex, rt.FindBoundMethod(native::MethodId::Texture2DGetPixels32))) {
                {
                    unity::ScopedPinnedArray pinned(rt, pixels);
                    if (auto* raw = static_cast<std::uint8_t*>(pinned.Data())) {
                        const std::size_t px_count = pinned.Length();
                        for (std::size_t pi = 0; pi < px_count; ++pi) {
                            const std::uint32_t a = raw[pi * 4 + 3];
                            raw[pi * 4 + 0] = static_cast<std::uint8_t>(
                                (static_cast<std::uint32_t>(raw[pi * 4 + 0]) * a + 127u) / 255u);
                            raw[pi * 4 + 1] = static_cast<std::uint8_t>(
                                (static_cast<std::uint32_t>(raw[pi * 4 + 1]) * a + 127u) / 255u);
                            raw[pi * 4 + 2] = static_cast<std::uint8_t>(
                                (static_cast<std::uint32_t>(raw[pi * 4 + 2]) * a + 127u) / 255u);
                        }
                    }
                }
                std::array<void*, 1> spargs{pixels};
                rt.Call(tex, rt.FindBoundMethod(native::MethodId::Texture2DSetPixels32), spargs);
                // Rebuild ALL mip levels from the premultiplied Mip 0 pixels; leaving update_mip=false
                // keeps stale un-premultiplied straight-alpha data in Mip 1+, causing white outlines/boxes
                // around eyes, bangs, and glow sprites at normal battle camera zoom.
                bool update_mip = true;
                bool non_readable = false;
                std::array<void*, 2> apargs{&update_mip, &non_readable};
                rt.Call(tex, rt.FindBoundMethod(native::MethodId::Texture2DApply), apargs);
            }
        }

        const std::string page_stem = util::PathToUtf8(util::PathFromUtf8(def.textures[ti]).stem());
        SetUnityObjectName(rt, tex, page_stem);
        keep_unity_obj(tex);

        Object* mat = rt.New(mat_cls, false);
        std::array<void*, 1> mcargs{shader};
        rt.Call(mat, rt.FindBoundMethod(native::MethodId::MaterialCtorShader), mcargs);
        SetUnityObjectName(rt, mat, page_stem);
        {
            std::array<void*, 2> stargs{rt.NewString("_MainTex"), tex};
            rt.Call(mat, rt.FindBoundMethod(native::MethodId::MaterialSetTextureByName), stargs);
        }
        {
            std::array<void*, 2> cargs{rt.NewString("_Color"), rt.Unbox(white_color)};
            rt.Call(mat, rt.FindBoundMethod(native::MethodId::MaterialSetColorByName), cargs);
        }
        const auto set_mat_float_if_present = [&](const char* prop, float val) {
            Object* ps = rt.NewString(prop);
            std::array<void*, 1> hargs{ps};
            if (!UnboxOr<bool>(
                    rt, rt.Call(mat, rt.FindBoundMethod(native::MethodId::MaterialHasPropertyByName), hargs),
                    false)) {
                return;
            }
            std::array<void*, 2> fargs{ps, &val};
            rt.Call(mat, rt.FindBoundMethod(native::MethodId::MaterialSetFloatByName), fargs);
        };
        set_mat_float_if_present("_Cutoff", 0.1f);
        set_mat_float_if_present("_BaselineZ", 0.0f);
        set_mat_float_if_present("_UseAlphaTex", 0.0f);
        set_mat_float_if_present("_UseBleed", 0.0f);
        set_mat_float_if_present("_UseDither", 0.0f);
        set_mat_float_if_present("_UseTintBlack", 0.0f);
        // Unconditionally enable `_USEALPHATEX_OFF` (even on fallback shaders) so that if
        // `SpineShaderManager` later swaps to `Skeleton-AlphaSplit-Water` / `WaterClip` / `Lit`,
        // Unity preserves the keyword and samples `_MainTex.a` instead of unbound `_AlphaTex`.
        {
            std::array<void*, 1> kwargs{rt.NewString("_USEALPHATEX_OFF")};
            rt.Call(mat, rt.FindBoundMethod(native::MethodId::MaterialEnableKeyword), kwargs);
        }
        keep_unity_obj(mat);
        rt.ArraySetValue(mat_arr, ti, mat);
    }

    // 4. Create SpineAtlasAsset from external atlas text + Material[]
    auto* ta_cls = rt.FindClass("UnityEngine", "TextAsset", "UnityEngine.CoreModule");
    Object* atlas_ta = rt.New(ta_cls, false);
    {
        Object* astr = rt.NewString(atlas_text);
        std::array<void*, 1> aargs{astr};
        rt.Call(atlas_ta, rt.FindBoundMethod(native::MethodId::TextAssetCtorString), aargs);
    }
    keep_unity_obj(atlas_ta);

    bool init_atlas = true;
    std::array<void*, 3> atlas_args{atlas_ta, mat_arr, &init_atlas};
    Object* atlas_asset =
        rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::SpineAtlasAssetCreateFromMaterials), atlas_args);
    if (!unity::IsAlive(rt, atlas_asset)) {
        throw std::runtime_error("SpineAtlasAsset.CreateRuntimeInstance failed for " + uid);
    }
    SetUnityObjectName(rt, atlas_asset, uid + "_Atlas");
    keep_unity_obj(atlas_asset);

    // 5. Create SkeletonDataAsset (supports both .skel binary and .json text!)
    Object* sda = nullptr;
    const float spine_scale = (def.scale > 0.0f) ? def.scale : 0.01f;
    if (LooksLikeJsonSkeleton(def.skeleton_file, skel_bytes)) {
        std::size_t off = 0;
        if (skel_bytes.size() >= 3 && skel_bytes[0] == 0xEF && skel_bytes[1] == 0xBB && skel_bytes[2] == 0xBF) {
            off = 3;
        }
        std::string json_text(reinterpret_cast<const char*>(skel_bytes.data() + off), skel_bytes.size() - off);
        Object* json_ta = rt.New(ta_cls, false);
        {
            Object* jstr = rt.NewString(json_text);
            std::array<void*, 1> jargs{jstr};
            rt.Call(json_ta, rt.FindBoundMethod(native::MethodId::TextAssetCtorString), jargs);
        }
        keep_unity_obj(json_ta);
        bool init_sda = true;
        float sc = spine_scale;
        std::array<void*, 4> sda_args{json_ta, atlas_asset, &init_sda, &sc};
        sda = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::SkeletonDataAssetCreateRuntimeInstance), sda_args);
    } else {
        auto* sda_cls = rt.FindClass("Spine.Unity", "SkeletonDataAsset", "spine-unity");
        Object* sda_type = rt.ClassTypeObject(sda_cls);
        std::array<void*, 1> cr_args{sda_type};
        sda = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::ScriptableObjectCreateInstanceType), cr_args);
        if (!unity::IsAlive(rt, sda)) {
            throw std::runtime_error("ScriptableObject.CreateInstance(SkeletonDataAsset) failed");
        }
        // Spine-Unity 3.8 GetSkeletonData() checks `if (skeletonJSON == null)` BEFORE checking
        // `if (skeletonData != null)`, so assign a non-null marker TextAsset so preloaded binary
        // SkeletonData is always returned cleanly without GetSkeletonData calling Clear().
        Object* skel_marker = rt.New(ta_cls, false);
        {
            Object* mstr = rt.NewString("skel");
            std::array<void*, 1> margs{mstr};
            rt.Call(skel_marker, rt.FindBoundMethod(native::MethodId::TextAssetCtorString), margs);
        }
        SetUnityObjectName(rt, skel_marker, util::PathToUtf8(util::PathFromUtf8(def.skeleton_file).filename()));
        keep_unity_obj(skel_marker);
        SetRef(rt, sda, "skeletonJSON", skel_marker);

        auto* aab_cls = rt.FindClass("Spine.Unity", "AtlasAssetBase", "spine-unity");
        Object* aab_arr = rt.NewArray(aab_cls, 1);
        rt.ArraySetValue(aab_arr, 0, atlas_asset);
        SetRef(rt, sda, "atlasAssets", aab_arr);
        rt.SetField<float>(sda, "scale", spine_scale);
        rt.SetField<float>(sda, "defaultMix", 0.0f);

        Object* atlases = rt.Call(sda, rt.FindBoundMethod(native::MethodId::SkeletonDataAssetGetAtlasArray));
        auto* loader_cls = rt.FindClass("Spine", "AtlasAttachmentLoader", "spine-unity");
        Object* loader = rt.New(loader_cls, false);
        {
            std::array<void*, 1> largs{atlases};
            rt.Call(loader, rt.FindBoundMethod(native::MethodId::AtlasAttachmentLoaderCtor), largs);
        }
        Object* managed_skel = unity::CreatePinnedByteArray(rt, skel_bytes);
        float sc = spine_scale;
        std::array<void*, 3> rb_args{managed_skel, loader, &sc};
        Object* sd = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::SkeletonDataAssetReadBinary), rb_args);
        if (!sd) {
            throw std::runtime_error("SkeletonDataAsset.ReadSkeletonData(byte[]) returned null for " +
                                     def.skeleton_file);
        }
        std::array<void*, 1> iargs{sd};
        rt.Call(sda, rt.FindBoundMethod(native::MethodId::SkeletonDataAssetInitializeWithData), iargs);
    }
    if (!unity::IsAlive(rt, sda)) {
        throw std::runtime_error("SkeletonDataAsset creation failed for " + uid);
    }
    SetUnityObjectName(rt, sda, uid + "_SkeletonData");
    keep_unity_obj(sda);

    // 6. Construct vanilla Arknights Graphic -> FaceSwitcher -> Spine -> {HitPoint, HeadPoint, Muzzle}
    Object* graphic_go = NewGameObjectInactive(rt, go_name);
    SetGameObjectLayer(rt, graphic_go, layer);
    Object* graphic_tf = GetTransform(rt, graphic_go);
    const float gs = (std::abs(def.graphic_scale) > 1e-5f) ? def.graphic_scale : 0.27f;
    SetTransformVec3(rt, graphic_tf, "set_localScale", gs, gs, gs);
    if (apply_offset_on_root) {
        SetTransformVec3(rt, graphic_tf, "set_localPosition",
                         def.graphic_offset[0], def.graphic_offset[1], def.graphic_offset[2]);
    }

    Object* spine_anim = AddComponentByName(rt, graphic_go, "Torappu.Battle.SingleSpineAnimator, Assembly-CSharp");

    // When loaded as a standalone pooled skin prefab, GameObjectPool.Allocate resets root localPosition
    // to (0,0,0) while preserving localScale, so apply graphic_offset on FaceSwitcher in Graphic's local space.
    Object* face_go = NewChildGameObjectActive(rt, "FaceSwitcher", graphic_tf, layer);
    Object* face_tf = GetTransform(rt, face_go);
    if (!apply_offset_on_root) {
        SetTransformVec3(rt, face_tf, "set_localPosition",
                         def.graphic_offset[0] / gs, def.graphic_offset[1] / gs, def.graphic_offset[2] / gs);
    }
    Object* face_switcher = AddComponentByName(rt, face_go, "Torappu.Battle.FaceSwitcher, Assembly-CSharp");
    SafeSetField(rt, face_switcher, "_switchTime", 0.15f);
    SafeSetEnum(rt, face_switcher, "_defaultLOrR", def.default_face);

    Object* spine_go = NewChildGameObjectActive(rt, "Spine", face_tf, layer);
    Object* spine_tf = GetTransform(rt, spine_go);
    bool quiet = false;
    std::array<void*, 3> sa_args{spine_go, sda, &quiet};
    Object* skel_anim =
        rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::SkeletonAnimationAddToGameObject), sa_args);
    if (!unity::IsAlive(rt, skel_anim)) {
        throw std::runtime_error("SkeletonAnimation.AddToGameObject failed for " + uid);
    }
    SafeSetField(rt, skel_anim, "pmaVertexColors", true);
    SafeSetField(rt, skel_anim, "timeScale", 1.0f);
    if (!def.initial_skin.empty()) {
        SetStr(rt, skel_anim, "initialSkinName", def.initial_skin);
        bool overwrite = true;
        bool init_quiet = false;
        std::array<void*, 2> in_args{&overwrite, &init_quiet};
        rt.Call(skel_anim, "Initialize", in_args);
    }
    {
        Object* mr_type = ResolveSystemType(rt, "UnityEngine.MeshRenderer, UnityEngine.CoreModule");
        std::array<void*, 1> gargs{mr_type};
        if (Object* mr = rt.Call(spine_go, rt.FindBoundMethod(native::MethodId::GetComponent), gargs)) {
            if (const auto* sc_m = rt.TryFindMethod(mr, "set_shadowCastingMode", 1)) {
                std::int32_t off = 0;  // ShadowCastingMode.Off
                std::array<void*, 1> scargs{&off};
                rt.Call(mr, sc_m, scargs);
            }
            if (const auto* rs_m = rt.TryFindMethod(mr, "set_receiveShadows", 1)) {
                bool recv = false;
                std::array<void*, 1> rargs{&recv};
                rt.Call(mr, rs_m, rargs);
            }
        }
    }

    Object* hit_go = NewChildGameObjectActive(rt, "HitPoint", spine_tf, layer);
    Object* hit_tf = GetTransform(rt, hit_go);
    SetTransformVec3(rt, hit_tf, "set_localPosition", def.hit_pos[0], def.hit_pos[1], def.hit_pos[2]);

    Object* head_go = NewChildGameObjectActive(rt, "HeadPoint", spine_tf, layer);
    Object* head_tf = GetTransform(rt, head_go);
    SetTransformVec3(rt, head_tf, "set_localPosition", def.head_pos[0], def.head_pos[1], def.head_pos[2]);

    Object* muzzle_go = NewChildGameObjectActive(rt, "Muzzle", spine_tf, layer);
    Object* muzzle_tf = GetTransform(rt, muzzle_go);
    SetTransformVec3(rt, muzzle_tf, "set_localPosition", def.muzzle_pos[0], def.muzzle_pos[1], def.muzzle_pos[2]);

    Object* shadow_go = NewChildGameObjectActive(rt, "ShadowPoint", spine_tf, layer);
    Object* shadow_tf = GetTransform(rt, shadow_go);
    SetTransformVec3(rt, shadow_tf, "set_localPosition", 0.0f, 0.0f, 0.0f);

    // 7. Wire SingleSpineAnimator fields + _animations + _mixSettings
    SafeSetRef(rt, spine_anim, "_skeleton", skel_anim);
    SafeSetRef(rt, spine_anim, "_faceSwitcher", face_switcher);
    SafeSetField(rt, spine_anim, "_neverImmediatelyFaceSwitcher", false);
    SafeSetRef(rt, spine_anim, "_muzzleTransform", muzzle_tf);
    SafeSetRef(rt, spine_anim, "_hitTransform", hit_tf);
    SafeSetRef(rt, spine_anim, "_headTransform", head_tf);
    SafeSetRef(rt, spine_anim, "_shadowTransform", shadow_tf);
    for (int sp_idx = 0; sp_idx < 16; ++sp_idx) {
        SafeSetRef(rt, spine_anim, "_specialPoint" + std::to_string(sp_idx), hit_tf);
    }
    SafeSetField(rt, spine_anim, "_spineScale", 1.0f);
    SafeSetField(rt, spine_anim, "_enableShowDamageFlash", true);

    if (auto* ad_cls = rt.TryFindClass("Torappu.Battle", "SpineAnimator+AnimationData")) {
        SafeSetRef(rt, spine_anim, "_animations", rt.NewArray(ad_cls, 0));
    }
    if (auto* mix_cls = rt.TryFindClass("Torappu.Battle", "SpineAnimator+CustomMixAnimSetting")) {
        SafeSetRef(rt, spine_anim, "_mixSettings", rt.NewArray(mix_cls, 0));
    }

    std::vector<SkinAnimationDef> merged_anims = def.animations;
    for (const auto& ov : extra_overrides.animations) {
        merged_anims.push_back(ov);
    }
    std::vector<SkinMixSettingDef> merged_mixes = def.mix_settings;
    for (const auto& ov : extra_overrides.mix_settings) {
        merged_mixes.push_back(ov);
    }
    ApplySkinAnimationsToSpineAnimator(rt, spine_anim, merged_anims, merged_mixes);

    if (out_spine_animator) {
        *out_spine_animator = spine_anim;
    }
    return graphic_go;
}

Object* CustomInjector::SynthesizeExternalSpineSkin(Runtime& rt, std::string_view logical_path,
                                                    const ExternalSpineRoute& route) {
    const std::string norm_key = util::NormalizeAssetPath(logical_path);
    if (const auto vit = virtual_assets_.find(norm_key); vit != virtual_assets_.end() && vit->second) {
        return vit->second.Get();
    }

    Object* graphic_go = BuildExternalSpineGraphic(
        rt, route.unit_id, route.unit_id + "_ext_skin", route.def, route.extra_overrides,
        route.layer, /*apply_offset_on_root=*/false, nullptr);
    DontDestroyOnLoad(rt, graphic_go);
    virtual_assets_[norm_key].Reset(rt, graphic_go);
    report_.synthesized_prototypes.push_back("external_spine:" + route.unit_id);
    return graphic_go;
}

Object* CustomInjector::SynthesizeExternalEnemyPrototype(Runtime& rt, std::string_view logical_path,
                                                         const CustomEnemyDef& def) {
    const std::string norm_key = util::NormalizeAssetPath(logical_path);
    if (const auto vit = virtual_assets_.find(norm_key); vit != virtual_assets_.end() && vit->second) {
        return vit->second.Get();
    }
    if (!def.external_spine.has_value() || def.external_spine->Empty()) {
        throw std::runtime_error("SynthesizeExternalEnemyPrototype(" + def.id + ") missing external_spine");
    }

    const std::int32_t enemy_layer = ResolveUnitLayer(rt, 2);  // Layers.ENEMY_INDEX = 9
    const std::int32_t collider_layer = ResolveEnemyColliderLayer(rt);

    Object* root_go = NewGameObjectInactive(rt, def.id);
    SetGameObjectLayer(rt, root_go, enemy_layer);
    Object* root_tf = GetTransform(rt, root_go);

    // 1. Official MoveController + Rigidbody2D + CircleCollider2D (1:1 with vanilla enemy prefabs)
    Object* move_ctrl = AddComponentByName(rt, root_go, "Torappu.Battle.MoveController, Assembly-CSharp");
    SafeSetField(rt, move_ctrl, "_steeringFactor", 8.0f);
    SafeSetField(rt, move_ctrl, "_maxSteeringForce", 10.0f);
    SafeSetField(rt, move_ctrl, "_halfBodyWidth", 0.2f);

    AddRigidbody2D(rt, root_go, /*body_type=Dynamic*/ 0, /*sleep_mode=NeverSleep*/ 0);
    AddCircleCollider2D(rt, root_go, /*is_trigger=*/true, 0.1f);

    // 2. Child Graphic (SingleSpineAnimator + FaceSwitcher + Spine + Hit/Head/Muzzle)
    Object* spine_anim = nullptr;
    Object* graphic_go = BuildExternalSpineGraphic(
        rt, def.id, "Graphic", *def.external_spine, {}, enemy_layer,
        /*apply_offset_on_root=*/true, &spine_anim);
    SetTransformParent(rt, graphic_go, root_tf, false);
    SetGameObjectActive(rt, graphic_go, true);

    // 3. Child Default (UnitMode 0) -> Body -> Combat (MeleeAttack) [+ optional RangedAttack]
    Object* mode_go = NewGameObjectInactive(rt, "Default");
    SetGameObjectLayer(rt, mode_go, enemy_layer);
    SetTransformParent(rt, mode_go, root_tf, false);
    Object* mode_tf = GetTransform(rt, mode_go);
    Object* body_tf = CreateActiveChildTransformUnderInactiveRoot(rt, "Body", mode_tf, enemy_layer);

    const auto resolve_enemy_atk_scale_key = [](const AttackProfileDef& prof) -> std::string {
        if (!prof.atk_scale_key.empty()) return prof.atk_scale_key;
        return (prof.atk_scale > 0.0f) ? std::string{} : std::string("atk_scale");
    };

    const std::int32_t eff_dmg_type =
        (def.base_attack.damage_type > 0) ? def.base_attack.damage_type : 1;  // PHYSICAL default
    const float eff_scale = (def.base_attack.atk_scale > 0.0f) ? def.base_attack.atk_scale : 1.0f;
    const std::string eff_anim =
        def.base_attack.anim_key.has_value() ? *def.base_attack.anim_key : std::string("Attack");

    Object* combat_ab = nullptr;
    if (!def.base_attack.disable_combat_attack) {
        const AttackProfileDef& cprof =
            (def.base_attack.combat_attack && def.base_attack.combat_attack->enabled)
                ? *def.base_attack.combat_attack
                : def.base_attack;
        const std::int32_t c_dmg_type = (cprof.damage_type > 0) ? cprof.damage_type : eff_dmg_type;
        const float c_scale = (cprof.atk_scale > 0.0f) ? cprof.atk_scale : eff_scale;
        const std::string c_anim =
            cprof.anim_key.has_value() ? *cprof.anim_key : eff_anim;
        Object* combat_go = NewGameObjectInactive(rt, "Combat");
        SetGameObjectLayer(rt, combat_go, enemy_layer);
        SetTransformParent(rt, combat_go, body_tf, false);
        combat_ab = AddComponentByName(rt, combat_go, "Torappu.Battle.Abilities.MeleeAttack, Assembly-CSharp");
        SafeSetRef(rt, combat_ab, "_selector", nullptr);
        SafeSetField(rt, combat_ab, "_waitForAttackEvent", cprof.wait_for_attack_event.value_or(true));
        SafeSetEnum(rt, combat_ab, "_resetCdStrategy", 1);
        SafeSetEnum(rt, combat_ab, "_selectTargetSource", 2);  // FROM_INPUT (blocked target)
        SafeSetEnum(rt, combat_ab, "_selectTargetTiming", 0);
        SafeSetField(rt, combat_ab, "_alwaysIncludeTarget", true);
        SafeSetField(rt, combat_ab, "_allowNoTarget", false);
        SafeSetStr(rt, combat_ab, "_animKey", c_anim);
        SafeSetStr(rt, combat_ab, "_endAnimKey", "Idle");
        SafeSetField(rt, combat_ab, "_faceToTarget", true);
        SafeSetField(rt, combat_ab, "_maxAnimScale", 1.1f);
        SafeSetField(rt, combat_ab, "_affectedBySlowDown", true);
        SafeSetField(rt, combat_ab, "_atkScale", c_scale);
        SafeSetStr(rt, combat_ab, "_atkScaleKey", resolve_enemy_atk_scale_key(cprof));
        SafeSetEnum(rt, combat_ab, "_attackType", 1);  // NORMAL
        SafeSetEnum(rt, combat_ab, "_damageType", c_dmg_type);
        SetGameObjectActive(rt, combat_go, true);
    }

    Object* attack_ab = nullptr;
    Object* attack_trig = nullptr;
    const bool want_ranged =
        ((def.apply_way == 2 || def.base_attack.ability_class == "RangedAttack") &&
         !def.base_attack.projectile_key.empty());
    const bool want_melee_attack =
        !want_ranged &&
        (def.base_attack.ability_class == "MeleeAttack" ||
         def.base_attack.range_radius > 0.0f ||
         def.range_radius > 0.0f ||
         !def.base_attack.range_id.empty());
    if (want_ranged || want_melee_attack) {
        Object* atk_go = NewGameObjectInactive(rt, "Attack");
        SetGameObjectLayer(rt, atk_go, enemy_layer);
        SetTransformParent(rt, atk_go, body_tf, false);
        if (!def.base_attack.range_id.empty()) {
            Object* crng = AddComponentByName(rt, atk_go, "Torappu.Battle.ConstBoxRange, Assembly-CSharp");
            SafeSetStr(rt, crng, "_rangeId", def.base_attack.range_id);
        } else {
            const float r = (def.base_attack.range_radius > 0.0f)
                                ? def.base_attack.range_radius
                                : (def.range_radius > 0.0f ? def.range_radius : (want_ranged ? 2.0f : 1.0f));
            AddCircleCollider2D(rt, atk_go, /*is_trigger=*/true, r);
            AddComponentByName(rt, atk_go, "Torappu.Battle.CircleRange, Assembly-CSharp");
        }
        Object* sel = AddComponentByName(rt, atk_go, "Torappu.Battle.AdvancedSelector, Assembly-CSharp");
        SafeSetEnum(rt, sel, "_targetSide", def.base_attack.target_side > 0 ? def.base_attack.target_side : 2);
        SafeSetEnum(rt, sel, "_targetMotion", def.base_attack.target_motion > 0 ? def.base_attack.target_motion : 3);
        SafeSetEnum(rt, sel, "_targetCategory", 1);
        SafeSetEnum(rt, sel, "_postFilter", def.base_attack.target_priority >= 0 ? def.base_attack.target_priority : 4);
        SafeSetField(rt, sel, "_limitTargetNum", def.base_attack.limit_target_num.value_or(true));
        SafeSetField(rt, sel, "_maxNum", def.base_attack.max_targets > 0 ? def.base_attack.max_targets : 1);
        if (def.base_attack.max_targets > 0) {
            SafeSetStr(rt, sel, "_maxTargetKey", "");
        }
        attack_trig = AddComponentByName(rt, atk_go, "Torappu.Battle.SelectorTrigger, Assembly-CSharp");
        SafeSetField(rt, attack_trig, "_minTargetNum", 1);
        attack_ab = AddComponentByName(
            rt, atk_go,
            want_ranged
                ? "Torappu.Battle.Abilities.RangedAttack, Assembly-CSharp"
                : "Torappu.Battle.Abilities.MeleeAttack, Assembly-CSharp");
        SafeSetRef(rt, attack_ab, "_selector", sel);
        SafeSetField(rt, attack_ab, "_waitForAttackEvent", def.base_attack.wait_for_attack_event.value_or(true));
        SafeSetEnum(rt, attack_ab, "_resetCdStrategy", 1);
        SafeSetEnum(rt, attack_ab, "_selectTargetSource", 1);
        SafeSetEnum(rt, attack_ab, "_selectTargetTiming", 1);
        SafeSetStr(rt, attack_ab, "_animKey", eff_anim);
        SafeSetStr(rt, attack_ab, "_endAnimKey", "Idle");
        SafeSetField(rt, attack_ab, "_faceToTarget", true);
        SafeSetField(rt, attack_ab, "_maxAnimScale", 1.1f);
        SafeSetField(rt, attack_ab, "_affectedBySlowDown", true);
        SafeSetField(rt, attack_ab, "_atkScale", eff_scale);
        SafeSetStr(rt, attack_ab, "_atkScaleKey", resolve_enemy_atk_scale_key(def.base_attack));
        SafeSetEnum(rt, attack_ab, "_attackType", 1);
        SafeSetEnum(rt, attack_ab, "_damageType", eff_dmg_type);
        if (want_ranged) {
            SafeSetStr(rt, attack_ab, "_projectileKey", def.base_attack.projectile_key);
            SafeSetRef(rt, attack_ab, "_extraProjectileKeys", BuildStringArray(rt, {}));
        }
        SetGameObjectActive(rt, atk_go, true);
    }

    if (!def.skills.empty()) {
        // Native Torappu.Battle.EnemySkill hierarchy under Default/Body/Skills/<skill.key>
        // (1:1 with vanilla enemy_2140_shsgzd DownAnim / enemy_6034_vampir Dive / enemy_1565_mpprme Land).
        Object* skills_tf = CreateActiveChildTransformUnderInactiveRoot(rt, "Skills", body_tf, enemy_layer);
        auto* action_node_cls = rt.FindClass("Torappu.Battle.Action", "ActionNode");
        auto* action_arr_cls = rt.FindClass("", "ActionArray");
        for (const auto& sk_def : def.skills) {
            if (sk_def.key.empty()) continue;
            Object* sk_go = NewGameObjectInactive(rt, sk_def.key);
            SetGameObjectLayer(rt, sk_go, enemy_layer);
            SetTransformParent(rt, sk_go, skills_tf, false);

            const bool use_active_buff_ab = (sk_def.ability_class == "ActiveBuffAbility");
            Object* sk_ab = AddComponentByName(
                rt, sk_go,
                use_active_buff_ab
                    ? "Torappu.Battle.Abilities.ActiveBuffAbility, Assembly-CSharp"
                    : "Torappu.Battle.Abilities.EmptyAnimatedAbility, Assembly-CSharp");
            SafeSetRef(rt, sk_ab, "_selector", nullptr);
            SafeSetField(rt, sk_ab, "_ignoreIfOwnerDead", true);
            SafeSetField(rt, sk_ab, "_waitForAttackEvent", sk_def.wait_for_attack_event);
            SafeSetEnum(rt, sk_ab, "_resetCdStrategy", 1);
            if (use_active_buff_ab) {
                SafeSetField(rt, sk_ab, "_preDelay", sk_def.pre_delay);
                SafeSetField(rt, sk_ab, "_escapeTime", sk_def.escape_time);
                if (!sk_def.active_buff_keys.empty()) {
                    SafeSetRef(rt, sk_ab, "_buffs", BuildBuffDataArray(rt, sk_def.active_buff_keys));
                }
            } else {
                SafeSetEnum(rt, sk_ab, "_selectTargetSource", sk_def.select_target_source);
                SafeSetEnum(rt, sk_ab, "_selectTargetTiming", sk_def.select_target_timing);
                SafeSetEnum(rt, sk_ab, "_timeMode", sk_def.time_mode);
                SafeSetField(rt, sk_ab, "_alwaysIncludeTarget", sk_def.always_include_target);
                SafeSetField(rt, sk_ab, "_allowNoTarget", sk_def.allow_no_target);
                SafeSetStr(rt, sk_ab, "_animKey", sk_def.anim_key);
                SafeSetStr(rt, sk_ab, "_endAnimKey", sk_def.end_anim_key);
                SafeSetField(rt, sk_ab, "_cooldown", sk_def.cooldown);
                SafeSetStr(rt, sk_ab, "_cooldownKey", "duration");
                SafeSetField(rt, sk_ab, "_preDelay", sk_def.pre_delay);
                SafeSetField(rt, sk_ab, "_escapeTime", sk_def.escape_time);
                SafeSetField(rt, sk_ab, "_faceToTarget", sk_def.face_to_target);
                SafeSetField(rt, sk_ab, "_maxAnimScale", sk_def.max_anim_scale);
                SafeSetField(rt, sk_ab, "_ignorePalsyInterrupt", sk_def.ignore_palsy_interrupt);
                SafeSetField(rt, sk_ab, "_affectedBySlowDown", sk_def.affected_by_slow_down);
                if (!sk_def.active_buff_keys.empty()) {
                    SafeSetRef(rt, sk_ab, "_activeBuffs", BuildBuffDataArray(rt, sk_def.active_buff_keys));
                }
            }

            for (const auto& ea : sk_def.event_actions) {
                if (ea.actions.empty()) continue;
                std::vector<Object*> built;
                built.reserve(ea.actions.size());
                for (const auto& nd : ea.actions) {
                    if (Object* inst = BuildActionNode(rt, nd)) built.push_back(inst);
                }
                if (built.empty()) continue;
                Object* arr = rt.NewArray(action_node_cls, built.size());
                for (std::size_t i = 0; i < built.size(); ++i) {
                    rt.ArraySetValue(arr, i, built[i]);
                }
                Object* aa = rt.New(action_arr_cls, true);
                SetRef(rt, aa, "Value", arr);

                Object* ato = AddComponentByName(
                    rt, sk_go, "Torappu.Battle.Abilities.ActionToOwner, Assembly-CSharp");
                SafeSetEnum(rt, ato, "_runActionOnEvent", ea.event);
                SafeSetField(rt, ato, "_onlyRunOnce", ea.only_run_once);
                SafeSetRef(rt, ato, "_actions", aa);
            }

            Object* trig_comp = AddComponentByName(
                rt, sk_go,
                (sk_def.trigger_mode == "always")
                    ? "Torappu.Battle.AlwaysTrigger, Assembly-CSharp"
                    : "Torappu.Battle.NeverTrigger, Assembly-CSharp");

            Object* esk_comp = AddComponentByName(rt, sk_go, "Torappu.Battle.EnemySkill, Assembly-CSharp");
            SafeSetEnum(rt, esk_comp, "_familyMask", sk_def.family_mask);
            SafeSetRef(rt, esk_comp, "_trigger", trig_comp);
            SafeSetField(rt, esk_comp, "_checkParentActive", sk_def.check_parent_active);
            SafeSetField(rt, esk_comp, "_maxTriggerTime", sk_def.max_trigger_time);
            SafeSetField(rt, esk_comp, "_resetMainAbilityCdWhenCastEnd",
                         sk_def.reset_main_ability_cd_when_cast_end);
            SafeSetField(rt, esk_comp, "_resetCdWaitFirstPeriod", sk_def.reset_cd_wait_first_period);
            SafeSetField(rt, esk_comp, "_overwriteInitCooldown", std::int32_t{-1});
            SafeSetField(rt, esk_comp, "_ignoreSilence", sk_def.ignore_silence);
            SafeSetField(rt, esk_comp, "_immuneStunWhenAffecting", sk_def.immune_stun_when_affecting);
            SafeSetField(rt, esk_comp, "_addEnemyIdToSignalId", sk_def.add_enemy_id_to_signal_id);
            SetGameObjectActive(rt, sk_go, true);
        }
    }

    auto* ts_cls = rt.FindClass("Torappu.Battle", "TargetSelector");
    auto* ab_cls = rt.FindClass("Torappu.Battle", "Ability");
    Object* hooker_comp = AddComponentByName(rt, mode_go, "Torappu.Battle.SimpleUnitAnimatorHooker, Assembly-CSharp");
    SafeSetRef(rt, hooker_comp, "_excludeAnimKeys", BuildStringArray(rt, {}));
    if (auto* pair_cls = rt.TryFindClass("Torappu.Battle", "SimpleUnitAnimatorHooker+ReplacePair")) {
        SafeSetRef(rt, hooker_comp, "_replaceAnimPairs", rt.NewArray(pair_cls, 0));
    }
    Object* mode_comp = AddComponentByName(rt, mode_go, "Torappu.Battle.UnitMode, Assembly-CSharp");
    SafeSetRef(rt, mode_comp, "_bodyTransform", body_tf);
    SafeSetRef(rt, mode_comp, "_animatorHooker", hooker_comp);
    SafeSetRef(rt, mode_comp, "_combat", combat_ab);
    SafeSetRef(rt, mode_comp, "_attack", attack_ab);
    SafeSetRef(rt, mode_comp, "_attackTrigger", attack_trig);
    SafeSetRef(rt, mode_comp, "_rangeToShow", nullptr);
    SafeSetRef(rt, mode_comp, "_extraRangesToShow", rt.NewArray(ts_cls, 0));
    SafeSetRef(rt, mode_comp, "_generalAbilities", rt.NewArray(ab_cls, 0));
    SetGameObjectActive(rt, mode_go, true);

    auto* mode_cls = rt.FindClass("Torappu.Battle", "UnitMode");
    Object* modes_arr = rt.NewArray(mode_cls, 1);
    rt.ArraySetValue(modes_arr, 0, mode_comp);

    // 4. Child Others -> Effects + ColliderHolder (layer 19 ENEMY_COLLIDER_INDEX, non-trigger CapsuleCollider2D)
    Object* others_tf = CreateActiveChildTransformUnderInactiveRoot(rt, "Others", root_tf, enemy_layer);
    Object* effects_tf = CreateActiveChildTransformUnderInactiveRoot(rt, "Effects", others_tf, enemy_layer);
    Object* ui_mount_tf = CreateActiveChildTransformUnderInactiveRoot(rt, "UIMount", root_tf, enemy_layer);
    Object* col_holder = NewChildGameObjectActive(rt, "ColliderHolder", others_tf, collider_layer);
    {
        Object* cap = AddComponentByName(
            rt, col_holder, "UnityEngine.CapsuleCollider2D, UnityEngine.Physics2DModule");
        if (const auto* trig_m = rt.TryFindMethod(cap, "set_isTrigger", 1)) {
            bool is_trig = false;
            std::array<void*, 1> a{&is_trig};
            rt.Call(cap, trig_m, a);
        }
    }

    // 5. Attach root Torappu.Battle.Enemy & wire all verified serialized fields
    if (!def.talent_blackboard.empty()) {
        // Attach a vanilla Torappu.Battle.Talent (_attackBlackboardModeIndex = 0) with empty
        // GO name & _overwriteTalentKey so Enemy._AssignTalent() takes the unfiltered
        // Blackboard.Assign(talentBlackboard) path (no prefix stripping) and feeds all
        // talent_blackboard keys natively into UnitMode[0]'s Attack/Combat abilities.
        Object* tal_go = NewGameObjectInactive(rt, "");
        SetGameObjectLayer(rt, tal_go, enemy_layer);
        SetTransformParent(rt, tal_go, root_tf, false);
        // Torappu.Battle.Talent has [RequireComponent(typeof(Ability))]; attach concrete EmptyAbility FIRST!
        AddComponentByName(rt, tal_go, "Torappu.Battle.EmptyAbility, Assembly-CSharp");
        Object* tal = AddComponentByName(rt, tal_go, "Torappu.Battle.Talent, Assembly-CSharp");
        SafeSetStr(rt, tal, "_overwriteTalentKey", "");
        SafeSetField(rt, tal, "_defaultModeIndex", std::int32_t{-1});
        SafeSetField(rt, tal, "_attackBlackboardModeIndex", std::int32_t{0});
        SafeSetField(rt, tal, "_attachInDummy", true);
        SetGameObjectActive(rt, tal_go, true);
    }
    std::vector<Object*> enemy_common_abs;
    for (std::size_t i = 0; i < def.projectile_auras.size(); ++i) {
        const auto& pa = def.projectile_auras[i];
        const std::string cname = !pa.id.empty() ? pa.id : ("ProjectileAura_" + std::to_string(i));
        Object* pa_go = NewGameObjectInactive(rt, cname);
        SetTransformParent(rt, pa_go, root_tf, false);
        Object* pab = BuildProjectileAuraAbilityOnGo(rt, pa_go, pa);
        SetGameObjectActive(rt, pa_go, true);
        enemy_common_abs.push_back(pab);
    }
    Object* enemy_common_arr = rt.NewArray(ab_cls, enemy_common_abs.size());
    for (std::size_t i = 0; i < enemy_common_abs.size(); ++i) {
        rt.ArraySetValue(enemy_common_arr, i, enemy_common_abs[i]);
    }

    Object* enemy_comp = AddComponentByName(rt, root_go, "Torappu.Battle.Enemy, Assembly-CSharp");
    auto* enemy_cls = rt.GetObjectClass(enemy_comp);
    SafeSetRef(rt, enemy_comp, "_animator", spine_anim);
    SafeSetRef(rt, enemy_comp, "_modes", modes_arr);
    SafeSetRef(rt, enemy_comp, "_commonAbilities", enemy_common_arr);
    SafeSetRef(rt, enemy_comp, "_uiMountPoint", ui_mount_tf);
    SafeSetRef(rt, enemy_comp, "_effectTransform", effects_tf);
    SafeSetRef(rt, enemy_comp, "_shadow", nullptr);
    if (rt.HasField(enemy_cls, "_defaultBodyColor")) {
        auto* color_cls = rt.FieldClass(enemy_cls, "_defaultBodyColor");
        Object* col_box = rt.New(color_cls, false);
        rt.SetField<float>(col_box, "r", 1.0f);
        rt.SetField<float>(col_box, "g", 1.0f);
        rt.SetField<float>(col_box, "b", 1.0f);
        rt.SetField<float>(col_box, "a", 1.0f);
        rt.SetField(enemy_comp, "_defaultBodyColor", rt.Unbox(col_box), rt.ValueSize(color_cls));
    }
    SafeSetField(rt, enemy_comp, "_overrideGraphicBound", -1.0f);
    SafeSetEnum(rt, enemy_comp, "_sideTypeIndex", def.side_type_index);
    SafeSetEnum(rt, enemy_comp, "_specificBlockMask", def.specific_block_mask);
    SafeSetField(rt, enemy_comp, "_canNotExit", def.can_not_exit);
    SafeSetField(rt, enemy_comp, "_blockVolume", static_cast<std::int32_t>(1));
    SafeSetField(rt, enemy_comp, "_groundBoundHeightZOffset", 0.1f);
    SafeSetField(rt, enemy_comp, "_spineLikeHeightUpdateRatio", 0.25f);
    SafeSetField(rt, enemy_comp, "_idleWhenBorn", false);

    // 6. Keep prototype inactive, mark DontDestroyOnLoad, GC-root & register under ResourceRouter enemy path
    SetGameObjectActive(rt, root_go, false);
    DontDestroyOnLoad(rt, root_go);
    virtual_assets_[norm_key].Reset(rt, root_go);
    report_.synthesized_prototypes.push_back("external_enemy:" + def.id);
    return root_go;
}

Object* CustomInjector::SynthesizeCustomEffectPrototype(Runtime& rt, const CustomEffectDef& def) {
    if (def.effect_key.empty() || def.source_effect_key.empty()) return nullptr;

    Object* dst_path_obj = nullptr;
    {
        Object* ks = rt.NewString(def.effect_key);
        std::array<void*, 1> a{ks};
        dst_path_obj = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::ResourceRouterGetEffectPath), a);
    }
    const std::string dst_norm = util::NormalizeAssetPath(ReadStrOr(rt, dst_path_obj));
    if (dst_norm.empty()) {
        throw std::runtime_error("ResourceRouter.GetEffectPath returned empty path for " + def.effect_key);
    }
    if (const auto vit = virtual_assets_.find(dst_norm); vit != virtual_assets_.end() && vit->second) {
        return vit->second.Get();
    }

    Object* src_path_obj = nullptr;
    {
        Object* ks = rt.NewString(def.source_effect_key);
        std::array<void*, 1> a{ks};
        src_path_obj = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::ResourceRouterGetEffectPath), a);
    }
    const std::string src_path = ReadStrOr(rt, src_path_obj);
    if (src_path.empty()) {
        throw std::runtime_error("ResourceRouter.GetEffectPath returned empty source path for " +
                                 def.source_effect_key);
    }

    Object* src_prefab = nullptr;
    {
        Object* ps = rt.NewString(src_path);
        std::array<void*, 1> a{ps};
        src_prefab = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::LoadResource), a);
    }
    if (!src_prefab) {
        throw std::runtime_error("ResourceManager.Load returned null for source effect: " + src_path);
    }

    Object* clone_go = nullptr;
    {
        std::array<void*, 1> iargs{src_prefab};
        clone_go = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::Instantiate), iargs);
    }
    if (!clone_go) {
        throw std::runtime_error("Object.Instantiate returned null for custom effect: " + def.effect_key);
    }
    SetGameObjectActive(rt, clone_go, false);
    DontDestroyOnLoad(rt, clone_go);

    const float desat = std::clamp(def.desaturate, 0.0f, 1.0f);
    const float bright = std::max(0.0f, def.brightness);
    const auto grade_color = [&](const native::Color& c) -> native::Color {
        const float luma = 0.299f * c.r + 0.587f * c.g + 0.114f * c.b;
        const float r = (c.r + (luma - c.r) * desat) * bright * def.tint[0];
        const float g = (c.g + (luma - c.g) * desat) * bright * def.tint[1];
        const float b = (c.b + (luma - c.b) * desat) * bright * def.tint[2];
        const float a = std::clamp(c.a * def.tint[3], 0.0f, 1.0f);
        return native::Color{std::max(0.0f, r), std::max(0.0f, g), std::max(0.0f, b), a};
    };

    const bool has_color_grade =
        (desat > 1e-4f) || (std::abs(bright - 1.0f) > 1e-4f) ||
        (std::abs(def.tint[0] - 1.0f) > 1e-4f) || (std::abs(def.tint[1] - 1.0f) > 1e-4f) ||
        (std::abs(def.tint[2] - 1.0f) > 1e-4f) || (std::abs(def.tint[3] - 1.0f) > 1e-4f);

    const std::int32_t gdev = UnboxOr<std::int32_t>(
        rt, rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::SystemInfoGetGraphicsDeviceType)), 4);
    const bool has_gpu = (gdev != 4);  // GraphicsDeviceType.Null == 4

    // Cache GPU-graded ramp textures per source Texture* within this effect prototype
    std::unordered_map<Object*, Object*> graded_tex_cache;
    Class* tex2d_cls = rt.TryFindClass("UnityEngine", "Texture2D", "UnityEngine.CoreModule");
    const auto grade_ramp_texture = [&](Object* src_tex) -> Object* {
        if (!src_tex || !has_gpu || !def.grade_textures || !tex2d_cls) return nullptr;
        if (const auto it = graded_tex_cache.find(src_tex); it != graded_tex_cache.end()) {
            return it->second;
        }
        try {
            const std::int32_t w = UnboxOr<std::int32_t>(
                rt, rt.Call(src_tex, rt.FindBoundMethod(native::MethodId::TextureGetWidth)), 0);
            const std::int32_t h = UnboxOr<std::int32_t>(
                rt, rt.Call(src_tex, rt.FindBoundMethod(native::MethodId::TextureGetHeight)), 0);
            if (w <= 0 || h <= 0 || w > 1024 || h > 1024) {
                graded_tex_cache[src_tex] = nullptr;
                return nullptr;
            }
            // Destroy order: active_rt restores RenderTexture.active BEFORE tmp_rt releases temporary RT.
            ScopedTempRenderTexture tmp_rt(rt, w, h, 0);
            if (!tmp_rt) {
                graded_tex_cache[src_tex] = nullptr;
                return nullptr;
            }
            unity::ScopedActiveRenderTexture active_rt(rt);
            {
                std::array<void*, 2> blargs{src_tex, tmp_rt.Get()};
                rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::GraphicsBlit), blargs);
            }
            active_rt.Set(tmp_rt.Get());

            std::int32_t rw = w;
            std::int32_t rh = h;
            Object* tex = rt.New(tex2d_cls, false);
            std::array<void*, 2> ctargs{&rw, &rh};
            rt.Call(tex, rt.FindBoundMethod(native::MethodId::Texture2DCtorWH), ctargs);

            native::Rect rect{0.0f, 0.0f, static_cast<float>(w), static_cast<float>(h)};
            std::int32_t dx = 0;
            std::int32_t dy = 0;
            std::array<void*, 3> rpargs{&rect, &dx, &dy};
            rt.Call(tex, rt.FindBoundMethod(native::MethodId::Texture2DReadPixels), rpargs);

            Object* out_tex = nullptr;
            if (Object* pixels = rt.Call(tex, rt.FindBoundMethod(native::MethodId::Texture2DGetPixels32))) {
                bool any_nonzero = false;
                {
                    unity::ScopedPinnedArray pinned(rt, pixels);
                    if (auto* raw = static_cast<std::uint8_t*>(pinned.Data())) {
                        const std::size_t px_count = pinned.Length();
                        for (std::size_t pi = 0; pi < px_count; ++pi) {
                            const std::uint8_t r8 = raw[pi * 4 + 0];
                            const std::uint8_t g8 = raw[pi * 4 + 1];
                            const std::uint8_t b8 = raw[pi * 4 + 2];
                            const std::uint8_t a8 = raw[pi * 4 + 3];
                            if (r8 != 0 || g8 != 0 || b8 != 0) any_nonzero = true;
                            const native::Color c = grade_color(native::Color{
                                static_cast<float>(r8) / 255.0f,
                                static_cast<float>(g8) / 255.0f,
                                static_cast<float>(b8) / 255.0f,
                                static_cast<float>(a8) / 255.0f,
                            });
                            raw[pi * 4 + 0] = static_cast<std::uint8_t>(std::clamp(c.r * 255.0f + 0.5f, 0.0f, 255.0f));
                            raw[pi * 4 + 1] = static_cast<std::uint8_t>(std::clamp(c.g * 255.0f + 0.5f, 0.0f, 255.0f));
                            raw[pi * 4 + 2] = static_cast<std::uint8_t>(std::clamp(c.b * 255.0f + 0.5f, 0.0f, 255.0f));
                            raw[pi * 4 + 3] = a8;
                        }
                    }
                }
                if (any_nonzero) {
                    std::array<void*, 1> spargs{pixels};
                    rt.Call(tex, rt.FindBoundMethod(native::MethodId::Texture2DSetPixels32), spargs);
                    bool update_mips = true;
                    bool make_no_longer_readable = false;
                    std::array<void*, 2> apargs{&update_mips, &make_no_longer_readable};
                    rt.Call(tex, rt.FindBoundMethod(native::MethodId::Texture2DApply), apargs);
                    owned_unity_objects_.emplace_back(rt, tex);
                    out_tex = tex;
                } else {
                    unity::DestroyImmediate(rt, tex);
                }
            } else {
                unity::DestroyImmediate(rt, tex);
            }
            graded_tex_cache[src_tex] = out_tex;
            return out_tex;
        } catch (const std::exception& e) {
            report_.errors.push_back("CustomEffectGradeRamp(" + def.effect_key + "): " + e.what());
            graded_tex_cache[src_tex] = nullptr;
            return nullptr;
        }
    };

    // 1. Color-grade all Renderer materials (cloned via Renderer.materials so source prefab is untouched)
    if (has_color_grade) {
        try {
            Class* rend_cls = rt.TryFindClass("UnityEngine", "Renderer", "UnityEngine.CoreModule");
            Object* rend_type = rend_cls ? rt.ClassTypeObject(rend_cls) : nullptr;
            bool include_inactive = true;
            std::array<void*, 2> gcargs{rend_type, &include_inactive};
            Object* rends = rend_type
                                ? rt.Call(clone_go,
                                          rt.FindBoundMethod(native::MethodId::GameObjectGetComponentsInChildren),
                                          gcargs)
                                : nullptr;
            static constexpr std::array<const char*, 5> kColorProps = {
                "_Color", "_MainColor", "_TintColor", "_GlowColor", "_EmissionColor",
            };
            if (rends) {
                const std::size_t rcnt = rt.ArrayLength(rends);
                for (std::size_t ri = 0; ri < rcnt; ++ri) {
                    Object* r = rt.ArrayGetValue(rends, ri);
                    if (!r) continue;
                    Object* mats = rt.Call(r, rt.FindBoundMethod(native::MethodId::RendererGetMaterials));
                    if (!mats) continue;
                    const std::size_t mcnt = rt.ArrayLength(mats);
                    for (std::size_t mi = 0; mi < mcnt; ++mi) {
                        Object* mat = rt.ArrayGetValue(mats, mi);
                        if (!mat) continue;
                        owned_unity_objects_.emplace_back(rt, mat);
                        for (const char* prop : kColorProps) {
                            Object* ps = rt.NewString(prop);
                            std::array<void*, 1> hargs{ps};
                            if (!UnboxOr<bool>(
                                    rt, rt.Call(mat, rt.FindBoundMethod(native::MethodId::MaterialHasPropertyByName), hargs),
                                    false)) {
                                continue;
                            }
                            native::Color col = UnboxOr<native::Color>(
                                rt, rt.Call(mat, rt.FindBoundMethod(native::MethodId::MaterialGetColorByName), hargs),
                                native::Color{1.0f, 1.0f, 1.0f, 1.0f});
                            native::Color graded = grade_color(col);
                            std::array<void*, 2> sargs{ps, &graded};
                            rt.Call(mat, rt.FindBoundMethod(native::MethodId::MaterialSetColorByName), sargs);
                        }
                        if (def.grade_textures && has_gpu) {
                            Object* rps = rt.NewString("_RamTex");
                            std::array<void*, 1> hargs{rps};
                            if (UnboxOr<bool>(
                                    rt, rt.Call(mat, rt.FindBoundMethod(native::MethodId::MaterialHasPropertyByName), hargs),
                                    false)) {
                                Object* src_tex =
                                    rt.Call(mat, rt.FindBoundMethod(native::MethodId::MaterialGetTextureByName), hargs);
                                if (Object* gtex = grade_ramp_texture(src_tex)) {
                                    std::array<void*, 2> targs{rps, gtex};
                                    rt.Call(mat, rt.FindBoundMethod(native::MethodId::MaterialSetTextureByName), targs);
                                }
                            }
                        }
                    }
                    std::array<void*, 1> smargs{mats};
                    rt.Call(r, rt.FindBoundMethod(native::MethodId::RendererSetMaterials), smargs);
                }
            }
        } catch (const std::exception& e) {
            report_.errors.push_back("CustomEffectGradeMaterials(" + def.effect_key + "): " + e.what());
        }

        // 2. Color-grade all ParticleSystem startColor (Color / TwoColors / Gradient / TwoGradients)
        try {
            Class* ps_cls = rt.TryFindClass("UnityEngine", "ParticleSystem", "UnityEngine.ParticleSystemModule");
            Object* ps_type = ps_cls ? rt.ClassTypeObject(ps_cls) : nullptr;
            bool include_inactive = true;
            std::array<void*, 2> gcargs{ps_type, &include_inactive};
            Object* pss = ps_type
                              ? rt.Call(clone_go,
                                        rt.FindBoundMethod(native::MethodId::GameObjectGetComponentsInChildren),
                                        gcargs)
                              : nullptr;
            const auto grade_gradient = [&](Object* grad) {
                if (!grad) return;
                Object* keys = rt.Call(grad, rt.FindBoundMethod(native::MethodId::GradientGetColorKeys));
                if (!keys) return;
                const std::size_t kcnt = rt.ArrayLength(keys);
                if (kcnt == 0) return;
                {
                    unity::ScopedPinnedArray pinned(rt, keys);
                    if (auto* raw = static_cast<native::GradientColorKey*>(pinned.Data())) {
                        for (std::size_t ki = 0; ki < kcnt; ++ki) {
                            raw[ki].color = grade_color(raw[ki].color);
                        }
                    }
                }
                std::array<void*, 1> skargs{keys};
                rt.Call(grad, rt.FindBoundMethod(native::MethodId::GradientSetColorKeys), skargs);
            };
            if (pss) {
                const std::size_t pcnt = rt.ArrayLength(pss);
                for (std::size_t pi = 0; pi < pcnt; ++pi) {
                    Object* ps = rt.ArrayGetValue(pss, pi);
                    if (!ps) continue;
                    Object* main_mod = rt.Call(ps, rt.FindBoundMethod(native::MethodId::ParticleSystemGetMain));
                    if (!main_mod) continue;
                    Object* mmg =
                        rt.Call(main_mod, rt.FindBoundMethod(native::MethodId::ParticleSystemMainGetStartColor));
                    if (!mmg) continue;
                    const native::Color cmin = grade_color(rt.GetField<native::Color>(mmg, "m_ColorMin"));
                    const native::Color cmax = grade_color(rt.GetField<native::Color>(mmg, "m_ColorMax"));
                    rt.SetField(mmg, "m_ColorMin", cmin);
                    rt.SetField(mmg, "m_ColorMax", cmax);
                    if (Object* gmin = rt.GetField<Object*>(mmg, "m_GradientMin")) grade_gradient(gmin);
                    if (Object* gmax = rt.GetField<Object*>(mmg, "m_GradientMax")) grade_gradient(gmax);
                    void* mmg_ptr = rt.Unbox(mmg);
                    std::array<void*, 1> scargs{mmg_ptr};
                    rt.Call(main_mod, rt.FindBoundMethod(native::MethodId::ParticleSystemMainSetStartColor), scargs);
                }
            }
        } catch (const std::exception& e) {
            report_.errors.push_back("CustomEffectGradeParticles(" + def.effect_key + "): " + e.what());
        }
    }

    // 3. Apply generic sub_effect_overrides on child MonoBehaviours (_effect / _effects emitter fields)
    if (!def.sub_effect_overrides.empty()) {
        try {
            Class* mb_cls = rt.TryFindClass("UnityEngine", "MonoBehaviour", "UnityEngine.CoreModule");
            Class* str_cls = rt.TryFindClass("System", "String", "mscorlib");
            Object* mb_type = mb_cls ? rt.ClassTypeObject(mb_cls) : nullptr;
            bool include_inactive = true;
            std::array<void*, 2> gcargs{mb_type, &include_inactive};
            Object* mbs = mb_type
                              ? rt.Call(clone_go,
                                        rt.FindBoundMethod(native::MethodId::GameObjectGetComponentsInChildren),
                                        gcargs)
                              : nullptr;
            if (mbs) {
                const std::size_t mcnt = rt.ArrayLength(mbs);
                for (std::size_t mi = 0; mi < mcnt; ++mi) {
                    Object* mb = rt.ArrayGetValue(mbs, mi);
                    if (!mb) continue;
                    Class* cls = rt.GetObjectClass(mb);
                    if (!cls) continue;
                    const auto fields = rt.InstanceFields(cls);
                    for (const auto& f : fields) {
                        if (f.name == "_effect") {
                            Object* fv = rt.GetFieldValue(mb, f);
                            const std::string cur = ReadStrOr(rt, fv);
                            if (const auto ov = def.sub_effect_overrides.find(cur);
                                ov != def.sub_effect_overrides.end()) {
                                SetStr(rt, mb, "_effect", ov->second);
                                if (ov->second.empty()) {
                                    bool en = false;
                                    std::array<void*, 1> eargs{&en};
                                    rt.Call(mb, rt.FindBoundMethod(native::MethodId::BehaviourSetEnabled), eargs);
                                }
                            }
                        } else if (f.name == "_effects" && str_cls) {
                            Object* arr = rt.GetFieldValue(mb, f);
                            if (!arr) continue;
                            const std::size_t len = rt.ArrayLength(arr);
                            bool changed = false;
                            std::vector<std::string> next_vals;
                            next_vals.reserve(len);
                            for (std::size_t ei = 0; ei < len; ++ei) {
                                const std::string cur = ReadStrOr(rt, rt.ArrayGetValue(arr, ei));
                                if (const auto ov = def.sub_effect_overrides.find(cur);
                                    ov != def.sub_effect_overrides.end()) {
                                    changed = true;
                                    if (!ov->second.empty()) next_vals.push_back(ov->second);
                                } else if (!cur.empty()) {
                                    next_vals.push_back(cur);
                                }
                            }
                            if (changed) {
                                Object* next_arr = rt.NewArray(str_cls, next_vals.size());
                                for (std::size_t ni = 0; ni < next_vals.size(); ++ni) {
                                    rt.ArraySetValue(next_arr, ni, rt.NewString(next_vals[ni]));
                                }
                                rt.SetField(mb, "_effects", next_arr);
                                if (next_vals.empty()) {
                                    bool en = false;
                                    std::array<void*, 1> eargs{&en};
                                    rt.Call(mb, rt.FindBoundMethod(native::MethodId::BehaviourSetEnabled), eargs);
                                }
                            }
                        }
                    }
                }
            }
        } catch (const std::exception& e) {
            report_.errors.push_back("CustomEffectSubOverrides(" + def.effect_key + "): " + e.what());
        }
    }

    virtual_assets_[dst_norm].Reset(rt, clone_go);
    report_.synthesized_prototypes.push_back("custom_effect:" + def.effect_key);
    return clone_go;
}

// ============================================================================
// External UI Sprite / Illust Loader & ArtCollection Overrides
// ============================================================================

Object* CustomInjector::LoadExternalUiSprite(Runtime& rt, const std::string& png_path) {
    if (png_path.empty()) return nullptr;
    if (const auto it = ui_sprite_cache_.find(png_path); it != ui_sprite_cache_.end() && it->second) {
        if (Object* cached = it->second.Get(); unity::IsAlive(rt, cached)) {
            return cached;
        }
    }
    try {
        Object* tex = unity::LoadPngTextureFromFile(
            rt, png_path, /*clamp_wrap=*/true, /*linear=*/false);
        if (!unity::IsAlive(rt, tex)) return nullptr;

        const auto w = UnboxOr<std::int32_t>(
            rt, rt.Call(tex, rt.FindBoundMethod(native::MethodId::TextureGetWidth)), 0);
        const auto h = UnboxOr<std::int32_t>(
            rt, rt.Call(tex, rt.FindBoundMethod(native::MethodId::TextureGetHeight)), 0);
        if (w <= 0 || h <= 0) {
            unity::DestroyImmediate(rt, tex);
            return nullptr;
        }

        DontDestroyOnLoad(rt, tex);
        owned_unity_objects_.emplace_back(rt, tex);

        native::Rect rect{0.0f, 0.0f, static_cast<float>(w), static_cast<float>(h)};
        native::Vector2 pivot{0.5f, 0.5f};
        float ppu = 100.0f;
        std::array<void*, 4> sargs{tex, &rect, &pivot, &ppu};
        Object* sprite = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::SpriteCreate), sargs);
        if (!unity::IsAlive(rt, sprite)) return nullptr;

        DontDestroyOnLoad(rt, sprite);
        ui_sprite_cache_[png_path].Reset(rt, sprite);
        return sprite;
    } catch (const std::exception& e) {
        report_.errors.push_back("LoadExternalUiSprite(" + png_path + "): " + e.what());
        return nullptr;
    }
}

Object* CustomInjector::LoadExternalUiIllust(Runtime& rt, Object* art_collection,
                                             const std::string& unit_id, const std::string& png_path) {
    if (unit_id.empty() || png_path.empty()) return nullptr;
    if (const auto it = ui_illust_cache_.find(unit_id); it != ui_illust_cache_.end() && it->second) {
        if (Object* cached = it->second.Get(); unity::IsAlive(rt, cached)) {
            return cached;
        }
    }
    Object* sprite = LoadExternalUiSprite(rt, png_path);
    if (!sprite) return nullptr;
    try {
        Object* img = nullptr;
        Object* go = nullptr;
        if (art_collection && rt.HasField(rt.GetObjectClass(art_collection), "_defaultIllust")) {
            Object* def_img = rt.GetField<Object*>(art_collection, "_defaultIllust");
            if (unity::IsAlive(rt, def_img)) {
                std::array<void*, 1> iargs{def_img};
                img = rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::Instantiate), iargs);
                if (unity::IsAlive(rt, img)) {
                    go = rt.Call(img, "get_gameObject");
                }
            }
        }
        if (!unity::IsAlive(rt, img)) {
            go = NewGameObjectInactive(rt, "illust_" + unit_id);
            AddComponentByName(rt, go, "UnityEngine.RectTransform, UnityEngine.CoreModule");
            AddComponentByName(rt, go, "UnityEngine.CanvasRenderer, UnityEngine.UIModule");
            img = AddComponentByName(rt, go, "UnityEngine.UI.Image, UnityEngine.UI");
        }
        if (!unity::IsAlive(rt, img) || !unity::IsAlive(rt, go)) return nullptr;
        SetGameObjectActive(rt, go, true);
        {
            bool en = true;
            std::array<void*, 1> eargs{&en};
            rt.Call(img, rt.FindBoundMethod(native::MethodId::BehaviourSetEnabled), eargs);
        }

        SetUnityObjectName(rt, go, "illust_" + unit_id);
        SafeSetField(rt, img, "m_PackIntoRuntimeAtlas", false);
        {
            Object* null_mat = nullptr;
            std::array<void*, 1> margs{null_mat};
            rt.Call(img, rt.FindBoundMethod(native::MethodId::GraphicSetMaterial), margs);
        }
        {
            std::array<void*, 1> spargs{sprite};
            rt.Call(img, rt.FindBoundMethod(native::MethodId::ImageSetSprite), spargs);
        }
        {
            bool pa = true;
            std::array<void*, 1> paargs{&pa};
            rt.Call(img, rt.FindBoundMethod(native::MethodId::ImageSetPreserveAspect), paargs);
        }
        {
            bool rc = false;
            std::array<void*, 1> rcargs{&rc};
            rt.Call(img, rt.FindBoundMethod(native::MethodId::GraphicSetRaycastTarget), rcargs);
        }
        if (const auto* set_col = rt.TryFindMethod(img, "set_color", 1)) {
            auto* color_cls = rt.FindClass("UnityEngine", "Color", "UnityEngine.CoreModule");
            Object* white_c = rt.New(color_cls, false);
            rt.SetField<float>(white_c, "r", 1.0f);
            rt.SetField<float>(white_c, "g", 1.0f);
            rt.SetField<float>(white_c, "b", 1.0f);
            rt.SetField<float>(white_c, "a", 1.0f);
            std::array<void*, 1> cargs{rt.Unbox(white_c)};
            rt.Call(img, set_col, cargs);
        }

        if (Object* rtf = rt.Call(img, rt.FindBoundMethod(native::MethodId::GraphicGetRectTransform))) {
            int tex_w = 1024;
            if (const auto* get_tex = rt.TryFindMethod(sprite, "get_texture", 0)) {
                if (Object* tex = rt.Call(sprite, get_tex)) {
                    tex_w = UnboxOr<std::int32_t>(
                        rt, rt.Call(tex, rt.FindBoundMethod(native::MethodId::TextureGetWidth)), 1024);
                }
            }
            const bool is_small_icon = (tex_w < 512);
            native::Vector2 half{0.5f, 0.5f};
            native::Vector2 sz = is_small_icon ? native::Vector2{420.0f, 420.0f}
                                               : native::Vector2{780.0f, 780.0f};
            native::Vector2 pos = is_small_icon ? native::Vector2{-20.0f, 120.0f}
                                                : native::Vector2{10.0f, -85.0f};
            std::array<void*, 1> a_half{&half};
            std::array<void*, 1> a_sz{&sz};
            std::array<void*, 1> a_pos{&pos};
            rt.Call(rtf, rt.FindBoundMethod(native::MethodId::RectTransformSetAnchorMin), a_half);
            rt.Call(rtf, rt.FindBoundMethod(native::MethodId::RectTransformSetAnchorMax), a_half);
            rt.Call(rtf, rt.FindBoundMethod(native::MethodId::RectTransformSetPivot), a_half);
            rt.Call(rtf, rt.FindBoundMethod(native::MethodId::RectTransformSetSizeDelta), a_sz);
            rt.Call(rtf, rt.FindBoundMethod(native::MethodId::RectTransformSetAnchoredPosition), a_pos);
        }

        DontDestroyOnLoad(rt, go);
        owned_unity_objects_.emplace_back(rt, go);
        ui_illust_cache_[unit_id].Reset(rt, img);
        return img;
    } catch (const std::exception& e) {
        report_.errors.push_back("LoadExternalUiIllust(" + unit_id + "): " + e.what());
        return nullptr;
    }
}

Object* CustomInjector::OnOverrideArtCollectionAvatar(Object* /*art*/, Object* char_data,
                                                      std::string_view avatar_id) {
    if (!bound_runtime_ || ui_avatar_files_.empty()) return nullptr;
    auto& rt = *bound_runtime_;
    const auto try_lookup = [&](std::string_view key) -> Object* {
        if (key.empty()) return nullptr;
        if (const auto it = ui_avatar_files_.find(std::string(key)); it != ui_avatar_files_.end()) {
            return LoadExternalUiSprite(rt, it->second);
        }
        // Strip common Arknights avatar suffixes like "_2" / "#1" / "@..." if caller appended them.
        const auto pos = key.find_first_of("#@");
        if (pos != std::string_view::npos && pos > 0) {
            if (const auto it = ui_avatar_files_.find(std::string(key.substr(0, pos)));
                it != ui_avatar_files_.end()) {
                return LoadExternalUiSprite(rt, it->second);
            }
        }
        return nullptr;
    };
    if (char_data && rt.HasField(rt.GetObjectClass(char_data), "id")) {
        const std::string cid = ReadStrOr(rt, rt.GetField<Object*>(char_data, "id"));
        if (Object* sp = try_lookup(cid)) return sp;
    }
    return try_lookup(avatar_id);
}

Object* CustomInjector::OnOverrideArtCollectionSkillIcon(Object* /*art*/, Object* skill_data) {
    if (!bound_runtime_ || !skill_data || ui_skill_icon_files_.empty()) return nullptr;
    auto& rt = *bound_runtime_;
    if (const auto* get_sid = rt.TryFindMethod(skill_data, "GetSkillId", 0)) {
        const std::string sid = ReadStrOr(rt, rt.Call(skill_data, get_sid));
        if (const auto it = ui_skill_icon_files_.find(sid); it != ui_skill_icon_files_.end()) {
            return LoadExternalUiSprite(rt, it->second);
        }
    }
    if (const auto* get_iid = rt.TryFindMethod(skill_data, "GetIconId", 0)) {
        const std::string iid = ReadStrOr(rt, rt.Call(skill_data, get_iid));
        if (const auto it = ui_skill_icon_files_.find(iid); it != ui_skill_icon_files_.end()) {
            return LoadExternalUiSprite(rt, it->second);
        }
    }
    return nullptr;
}

Object* CustomInjector::OnOverrideArtCollectionIllust(Object* art, Object* char_data) {
    if (!bound_runtime_ || !char_data || ui_portrait_files_.empty()) return nullptr;
    auto& rt = *bound_runtime_;
    if (rt.HasField(rt.GetObjectClass(char_data), "id")) {
        const std::string cid = ReadStrOr(rt, rt.GetField<Object*>(char_data, "id"));
        if (const auto it = ui_portrait_files_.find(cid); it != ui_portrait_files_.end()) {
            return LoadExternalUiIllust(rt, art, cid, it->second);
        }
    }
    return nullptr;
}

Object* CustomInjector::OnOverrideArtCollectionEnemyIcon(Object* /*art*/, std::string_view enemy_id,
                                                         bool /*is_boss_hp*/) {
    if (!bound_runtime_ || enemy_id.empty() || ui_enemy_icon_files_.empty()) return nullptr;
    const auto it = ui_enemy_icon_files_.find(std::string(enemy_id));
    if (it == ui_enemy_icon_files_.end()) return nullptr;
    return LoadExternalUiSprite(*bound_runtime_, it->second);
}

}  // namespace ark::engine
