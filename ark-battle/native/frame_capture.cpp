#include "frame_capture.h"

#include "il2cpp_helpers.h"
#include "native_bindings.h"
#include "native_util.h"
#include "unity_helpers.h"

#include <algorithm>
#include <array>
#include <cstdint>
#include <fstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace ark {
namespace {

using il2cpp::Class;
using il2cpp::Method;
using il2cpp::Object;
using il2cpp::Runtime;
using native::Color;
using native::MethodId;
using native::Rect;
using native::Vector2;

constexpr std::int32_t kGraphicsDeviceNull = 4;
constexpr std::int32_t kRtFormatArgb32 = 0;
constexpr std::int32_t kClearFlagsDepth = 3;
constexpr int kMinCaptureDim = 16;
constexpr int kMaxCaptureDim = 4096;

class ScopedCameraTarget final {
public:
    ScopedCameraTarget(Runtime& rt, Object* camera, const Method* set_target_method,
                       Object* prev_target) noexcept
        : rt_(rt), camera_(camera), set_target_(set_target_method), prev_(prev_target) {}

    ~ScopedCameraTarget() noexcept {
        if (!camera_ || !set_target_) return;
        try {
            std::array<void*, 1> args{prev_};
            rt_.Call(camera_, set_target_, args);
        } catch (...) {}
    }

    ScopedCameraTarget(const ScopedCameraTarget&) = delete;
    ScopedCameraTarget& operator=(const ScopedCameraTarget&) = delete;

private:
    Runtime& rt_;
    Object* camera_;
    const Method* set_target_;
    Object* prev_;
};

struct CaptureSurfaceCache {
    il2cpp::ScopedUnityObject render_rt;
    int render_rt_w = 0;
    int render_rt_h = 0;

    il2cpp::ScopedUnityObject flip_rt;
    int flip_rt_w = 0;
    int flip_rt_h = 0;

    il2cpp::ScopedUnityObject read_tex;
    int read_tex_w = 0;
    int read_tex_h = 0;

    void Shutdown(Runtime* rt) noexcept {
        if (rt) {
            render_rt.Reset(rt);
            flip_rt.Reset(rt);
            read_tex.Reset(rt);
        } else {
            render_rt.Detach();
            flip_rt.Detach();
            read_tex.Detach();
        }
        render_rt_w = 0;
        render_rt_h = 0;
        flip_rt_w = 0;
        flip_rt_h = 0;
        read_tex_w = 0;
        read_tex_h = 0;
    }

    Object* EnsureRenderTexture(Runtime& rt, il2cpp::ScopedUnityObject& slot,
                                int& slot_w, int& slot_h,
                                int width, int height, std::int32_t depth_bits,
                                std::string_view debug_name) {
        if (slot && slot_w == width && slot_h == height) {
            Object* cached = slot.Get();
            if (unity::IsAlive(rt, cached)) {
                if (!engine::UnboxOr<bool>(rt, rt.Call(cached, "IsCreated"), false)) {
                    rt.Call(cached, "Create");
                }
                return cached;
            }
        }

        slot.Reset(&rt);
        slot_w = 0;
        slot_h = 0;

        Class* rt_cls = rt.FindClass("UnityEngine", "RenderTexture", "UnityEngine.CoreModule");
        Object* rtex = rt.New(rt_cls, false);
        std::int32_t w = width;
        std::int32_t h = height;
        std::int32_t depth = depth_bits;
        std::int32_t fmt = kRtFormatArgb32;
        std::array<void*, 4> ctor_args{&w, &h, &depth, &fmt};
        rt.Call(rtex, rt.FindBoundMethod(MethodId::RenderTextureCtorWHDF), ctor_args);

        if (const Method* set_name = rt.TryFindMethod(rtex, "set_name", 1)) {
            Object* nm = rt.NewString(debug_name);
            std::array<void*, 1> na{nm};
            rt.Call(rtex, set_name, na);
        }

        unity::SetHideFlags(rt, rtex, unity::kHideFlagsDontUnloadUnusedAsset);
        const bool ok = engine::UnboxOr<bool>(rt, rt.Call(rtex, "Create"), false);
        if (!ok) {
            unity::SetHideFlags(rt, rtex, 0);
            unity::DestroyImmediate(rt, rtex);
            throw std::runtime_error("RenderTexture.Create() failed for " +
                                     std::to_string(width) + "x" + std::to_string(height));
        }

        slot.Reset(rt, rtex);
        slot_w = width;
        slot_h = height;
        return rtex;
    }

    Object* EnsureReadbackTexture(Runtime& rt, int width, int height) {
        if (read_tex && read_tex_w == width && read_tex_h == height) {
            Object* cached = read_tex.Get();
            if (unity::IsAlive(rt, cached)) {
                return cached;
            }
        }

        read_tex.Reset(&rt);
        read_tex_w = 0;
        read_tex_h = 0;

        Class* tex_cls = rt.FindClass("UnityEngine", "Texture2D", "UnityEngine.CoreModule");
        const auto* ctor = rt.FindBoundMethod(MethodId::Texture2DCtorFormat);
        std::int32_t w = width;
        std::int32_t h = height;
        bool mip_chain = false;
        bool linear = false;

        // RGB24 drops premultiplied alpha so Spine alpha=0 pixels never turn transparent/white.
        std::int32_t fmt = unity::kTextureFormatRgb24;
        if (Class* si_cls = rt.TryFindClass("UnityEngine", "SystemInfo", "UnityEngine.CoreModule")) {
            if (const Method* sup = rt.TryFindMethod(si_cls, "SupportsTextureFormat", 1, true)) {
                std::array<void*, 1> sargs{&fmt};
                if (!engine::UnboxOr<bool>(rt, rt.Call(nullptr, sup, sargs), true)) {
                    fmt = unity::kTextureFormatRgba32;
                }
            }
        }
        Object* tex = rt.New(tex_cls, false);
        std::array<void*, 5> args{&w, &h, &fmt, &mip_chain, &linear};
        rt.Call(tex, ctor, args);

        if (const Method* set_name = rt.TryFindMethod(tex, "set_name", 1)) {
            Object* nm = rt.NewString("__ArkFrameCaptureReadbackTex");
            std::array<void*, 1> na{nm};
            rt.Call(tex, set_name, na);
        }

        unity::SetHideFlags(rt, tex, unity::kHideFlagsDontUnloadUnusedAsset);
        read_tex.Reset(rt, tex);
        read_tex_w = width;
        read_tex_h = height;
        return tex;
    }
};

CaptureSurfaceCache& SurfaceCache() noexcept {
    static CaptureSurfaceCache cache;
    return cache;
}

Object* FindBattleUiCamera(Runtime& rt) {
    Class* ui_cls = rt.TryFindClass("Torappu.Battle.UI", "UIController");
    if (!ui_cls || !rt.HasField(ui_cls, "s_instance")) return nullptr;
    Object* inst = rt.GetStaticField<Object*>(ui_cls, "s_instance");
    if (!inst || !rt.HasField(rt.GetObjectClass(inst), "_uiCamera")) return nullptr;
    return rt.GetFieldValue(inst, "_uiCamera");
}

struct CameraCandidate {
    Object* cam = nullptr;
    float depth = 0.0f;
    std::size_t order = 0;
};

std::vector<Object*> CollectRenderCameras(Runtime& rt, Class* cam_cls, bool include_ui) {
    Object* main_cam = nullptr;
    if (const Method* get_main = rt.TryFindMethod(cam_cls, "get_main", 0, true)) {
        main_cam = rt.Call(nullptr, get_main);
    }
    Object* ui_cam = include_ui ? nullptr : FindBattleUiCamera(rt);

    const auto* get_enabled = rt.FindMethod(cam_cls, "get_isActiveAndEnabled", 0, false);
    const auto* get_target_disp = rt.FindMethod(cam_cls, "get_targetDisplay", 0, false);
    const auto* get_target_tex = rt.FindMethod(cam_cls, "get_targetTexture", 0, false);
    const auto* get_depth = rt.FindMethod(cam_cls, "get_depth", 0, false);

    std::vector<CameraCandidate> candidates;
    if (const Method* get_cnt = rt.TryFindMethod(cam_cls, "get_allCamerasCount", 0, true)) {
        const auto total = engine::UnboxOr<std::int32_t>(rt, rt.Call(nullptr, get_cnt), 0);
        if (total > 0) {
            if (const Method* get_all = rt.TryFindMethod(cam_cls, "GetAllCameras", 1, true)) {
                Object* arr = rt.NewArray(cam_cls, static_cast<std::size_t>(total));
                std::array<void*, 1> args{arr};
                const auto filled = engine::UnboxOr<std::int32_t>(
                    rt, rt.Call(nullptr, get_all, args), 0);
                const std::size_t n = (std::min)(
                    static_cast<std::size_t>((std::max)(0, filled)),
                    rt.ArrayLength(arr));
                candidates.reserve(n);
                for (std::size_t i = 0; i < n; ++i) {
                    Object* cam = rt.ArrayGetValue(arr, i);
                    if (!cam || !unity::IsAlive(rt, cam)) continue;
                    if (!engine::UnboxOr<bool>(rt, rt.Call(cam, get_enabled), false)) continue;
                    if (engine::UnboxOr<std::int32_t>(rt, rt.Call(cam, get_target_disp), 0) != 0) continue;
                    // Never hijack offscreen cameras (HGSceneWaterEffect.m_reflCamera, HighlightCamera, FogCamera).
                    if (rt.Call(cam, get_target_tex) != nullptr) continue;
                    const float depth = engine::UnboxOr<float>(rt, rt.Call(cam, get_depth), 0.0f);
                    candidates.push_back({cam, depth, i});
                }
            }
        }
    }

    std::sort(candidates.begin(), candidates.end(), [](const CameraCandidate& a, const CameraCandidate& b) {
        if (a.depth != b.depth) return a.depth < b.depth;
        return a.order < b.order;
    });

    std::vector<Object*> selected;
    if (include_ui) {
        selected.reserve(candidates.size());
        for (const auto& c : candidates) {
            selected.push_back(c.cam);
        }
    } else if (main_cam && unity::IsAlive(rt, main_cam)) {
        const float main_depth = engine::UnboxOr<float>(rt, rt.Call(main_cam, get_depth), 0.0f);
        for (const auto& c : candidates) {
            if (ui_cam && c.cam == ui_cam) continue;
            if (c.cam == main_cam || c.depth < main_depth) {
                selected.push_back(c.cam);
            }
        }
        if (std::find(selected.begin(), selected.end(), main_cam) == selected.end() &&
            rt.Call(main_cam, get_target_tex) == nullptr) {
            selected.push_back(main_cam);
        }
    } else {
        for (const auto& c : candidates) {
            if (ui_cam && c.cam == ui_cam) continue;
            selected.push_back(c.cam);
        }
        if (selected.empty() && !candidates.empty()) {
            selected.push_back(candidates.front().cam);
        }
    }

    if (selected.empty() && main_cam && unity::IsAlive(rt, main_cam) &&
        rt.Call(main_cam, get_target_tex) == nullptr) {
        selected.push_back(main_cam);
    }
    return selected;
}

void ResolveCaptureDimensions(Runtime& rt, Class* cam_cls, int& io_width, int& io_height) {
    if (io_width <= 0 || io_height <= 0) {
        if (const Method* get_main = rt.TryFindMethod(cam_cls, "get_main", 0, true)) {
            if (Object* main_cam = rt.Call(nullptr, get_main)) {
                if (io_width <= 0) {
                    io_width = engine::UnboxOr<std::int32_t>(rt, rt.Call(main_cam, "get_pixelWidth"), 0);
                }
                if (io_height <= 0) {
                    io_height = engine::UnboxOr<std::int32_t>(rt, rt.Call(main_cam, "get_pixelHeight"), 0);
                }
            }
        }
    }
    if (io_width <= 0 || io_height <= 0) {
        if (Class* scr_cls = rt.TryFindClass("UnityEngine", "Screen", "UnityEngine.CoreModule")) {
            if (io_width <= 0) {
                io_width = engine::UnboxOr<std::int32_t>(rt, rt.CallStatic(scr_cls, "get_width"), 0);
            }
            if (io_height <= 0) {
                io_height = engine::UnboxOr<std::int32_t>(rt, rt.CallStatic(scr_cls, "get_height"), 0);
            }
        }
    }
    if (io_width <= 0) io_width = 1280;
    if (io_height <= 0) io_height = 720;
    io_width = std::clamp(io_width, kMinCaptureDim, kMaxCaptureDim);
    io_height = std::clamp(io_height, kMinCaptureDim, kMaxCaptureDim);
}

void ClearActiveRtIfNeeded(Runtime& rt, Object* first_cam, Object* render_rt) {
    const auto cf = engine::UnboxOr<std::int32_t>(rt, rt.Call(first_cam, "get_clearFlags"), 2);
    if (cf < kClearFlagsDepth) return;
    unity::ScopedActiveRenderTexture active_guard(rt);
    active_guard.Set(render_rt);
    if (Class* gl_cls = rt.TryFindClass("UnityEngine", "GL", "UnityEngine.CoreModule")) {
        if (const Method* gl_clear = rt.TryFindMethod(gl_cls, "Clear", 3, true)) {
            bool clear_depth = true;
            bool clear_color = true;
            Color black{0.0f, 0.0f, 0.0f, 1.0f};
            std::array<void*, 3> args{&clear_depth, &clear_color, &black};
            rt.Call(nullptr, gl_clear, args);
        }
    }
}

void WriteBytesAtomically(const std::filesystem::path& dst, const char* data, std::size_t size) {
    std::error_code ec;
    const auto parent = dst.parent_path();
    if (!parent.empty()) {
        std::filesystem::create_directories(parent, ec);
    }

    const auto tmp = dst.parent_path() / (dst.filename().wstring() + L".tmp_cap");
    {
        std::ofstream out(tmp, std::ios::binary | std::ios::trunc);
        if (!out) {
            throw std::runtime_error("Cannot open temporary capture file for writing");
        }
        out.write(data, static_cast<std::streamsize>(size));
        out.flush();
        if (!out.good()) {
            out.close();
            std::filesystem::remove(tmp, ec);
            throw std::runtime_error("Failed writing encoded frame bytes");
        }
    }

#ifdef _WIN32
    if (!MoveFileExW(tmp.c_str(), dst.c_str(), MOVEFILE_REPLACE_EXISTING)) {
        const DWORD err = GetLastError();
        std::filesystem::remove(tmp, ec);
        throw std::runtime_error("MoveFileExW failed with error " + std::to_string(err));
    }
#else
    std::filesystem::rename(tmp, dst, ec);
    if (ec) {
        std::filesystem::remove(tmp, ec);
        throw std::runtime_error("Failed renaming temporary capture file: " + ec.message());
    }
#endif
}

}  // namespace

void ShutdownFrameCapture(il2cpp::Runtime* runtime) noexcept {
    SurfaceCache().Shutdown(runtime);
}

FrameCaptureResult CaptureLiveFrameToFile(
    il2cpp::Runtime& runtime,
    const std::filesystem::path& output_path,
    int width,
    int height,
    std::string_view format,
    int jpg_quality,
    bool include_ui,
    std::string_view preferred_method) {
    FrameCaptureResult result;

    if (output_path.empty()) {
        result.error = "output_path is empty";
        return result;
    }

    std::string norm_fmt = format.empty() ? std::string("jpg") : util::ToLowerAscii(format);
    if (norm_fmt == "jpeg") norm_fmt = "jpg";
    if (norm_fmt != "jpg" && norm_fmt != "png") {
        result.error = "Unsupported capture format '" + std::string(format) + "' (expected 'jpg' or 'png')";
        return result;
    }
    const int clamped_quality = std::clamp(jpg_quality > 0 ? jpg_quality : 85, 1, 100);
    const std::string norm_method = preferred_method.empty()
        ? std::string("auto")
        : util::ToLowerAscii(preferred_method);

    try {
        // Guard against -nographics (GraphicsDeviceType.Null = 4).
        const auto gfx_dev = engine::UnboxOr<std::int32_t>(
            runtime,
            runtime.Call(nullptr, runtime.FindBoundMethod(MethodId::SystemInfoGetGraphicsDeviceType)),
            kGraphicsDeviceNull);
        if (gfx_dev == kGraphicsDeviceNull) {
            result.error = "GraphicsDeviceType is Null (-nographics enabled); launch without -nographics for GPU capture";
            return result;
        }

        Class* cam_cls = runtime.FindClass("UnityEngine", "Camera", "UnityEngine.CoreModule");
        ResolveCaptureDimensions(runtime, cam_cls, width, height);

        auto& cache = SurfaceCache();
        Object* render_rt = cache.EnsureRenderTexture(
            runtime, cache.render_rt, cache.render_rt_w, cache.render_rt_h,
            width, height, 24, "__ArkFrameCaptureRT");
        Object* read_tex = cache.EnsureReadbackTexture(runtime, width, height);

        Object* readback_source_rt = render_rt;
        const bool force_screen = (norm_method == "screen" || norm_method == "screen_capture_rt");
        const bool allow_screen = force_screen || (norm_method == "auto");
        bool rendered = false;

        if (!force_screen) {
            const std::vector<Object*> cameras = CollectRenderCameras(runtime, cam_cls, include_ui);
            if (!cameras.empty()) {
                const auto* get_target_tex = runtime.FindMethod(cam_cls, "get_targetTexture", 0, false);
                const auto* set_target_tex = runtime.FindMethod(cam_cls, "set_targetTexture", 1, false);
                const auto* cam_render = runtime.FindMethod(cam_cls, "Render", 0, false);

                ClearActiveRtIfNeeded(runtime, cameras.front(), render_rt);

                for (Object* cam : cameras) {
                    Object* prev_target = runtime.Call(cam, get_target_tex);
                    ScopedCameraTarget guard(runtime, cam, set_target_tex, prev_target);
                    std::array<void*, 1> targs{render_rt};
                    runtime.Call(cam, set_target_tex, targs);
                    runtime.Call(cam, cam_render);
                }
                result.method = "camera_render_rt";
                rendered = true;
            }
        }

        if (!rendered) {
            if (!allow_screen) {
                result.error = "No active display-0 screen Camera found for camera_render_rt capture";
                return result;
            }
            Class* sc_cls = runtime.FindClass("UnityEngine", "ScreenCapture", "UnityEngine.ScreenCaptureModule");
            const auto* cap_fn = runtime.FindMethod(sc_cls, "CaptureScreenshotIntoRenderTexture", 1, true);
            std::array<void*, 1> sc_args{render_rt};
            runtime.Call(nullptr, cap_fn, sc_args);

            bool uv_starts_at_top = false;
            if (Class* si_cls = runtime.TryFindClass("UnityEngine", "SystemInfo", "UnityEngine.CoreModule")) {
                if (const Method* m = runtime.TryFindMethod(si_cls, "get_graphicsUVStartsAtTop", 0, true)) {
                    uv_starts_at_top = engine::UnboxOr<bool>(runtime, runtime.Call(nullptr, m), false);
                }
            }

            if (uv_starts_at_top) {
                Object* flip_rt = cache.EnsureRenderTexture(
                    runtime, cache.flip_rt, cache.flip_rt_w, cache.flip_rt_h,
                    width, height, 0, "__ArkFrameCaptureFlipRT");
                Class* gfx_cls = runtime.FindClass("UnityEngine", "Graphics", "UnityEngine.CoreModule");
                const auto* blit4 = runtime.FindMethod(gfx_cls, "Blit4", 4, true);
                Vector2 scale{1.0f, -1.0f};
                Vector2 offset{0.0f, 1.0f};
                std::array<void*, 4> bargs{render_rt, flip_rt, &scale, &offset};
                runtime.Call(nullptr, blit4, bargs);
                readback_source_rt = flip_rt;
            }
            result.method = "screen_capture_rt";
        }

        // Read back rendered pixels synchronously from GPU RenderTexture into CPU Texture2D.
        {
            unity::ScopedActiveRenderTexture active_guard(runtime);
            active_guard.Set(readback_source_rt);
            Rect src_rect{0.0f, 0.0f, static_cast<float>(width), static_cast<float>(height)};
            std::int32_t dst_x = 0;
            std::int32_t dst_y = 0;
            std::array<void*, 3> rp_args{&src_rect, &dst_x, &dst_y};
            runtime.Call(read_tex, runtime.FindBoundMethod(MethodId::Texture2DReadPixels), rp_args);
            active_guard.Restore();
        }

        // Encode directly from Texture2D CPU buffer into managed byte[] via ImageConversion.
        Class* ic_cls = runtime.FindClass(
            "UnityEngine", "ImageConversion", "UnityEngine.ImageConversionModule");
        Object* encoded_bytes = nullptr;
        if (norm_fmt == "png") {
            const auto* enc_png = runtime.FindMethod(ic_cls, "EncodeToPNG", 1, true);
            std::array<void*, 1> eargs{read_tex};
            encoded_bytes = runtime.Call(nullptr, enc_png, eargs);
        } else {
            const auto* enc_jpg = runtime.FindMethod(ic_cls, "EncodeToJPG", 2, true);
            std::int32_t q = clamped_quality;
            std::array<void*, 2> eargs{read_tex, &q};
            encoded_bytes = runtime.Call(nullptr, enc_jpg, eargs);
        }

        if (!encoded_bytes) {
            result.error = "ImageConversion.EncodeTo" +
                           std::string(norm_fmt == "png" ? "PNG" : "JPG") + " returned null";
            return result;
        }

        unity::ScopedPinnedArray pinned(runtime, encoded_bytes);
        if (pinned.Length() == 0 || !pinned.Bytes()) {
            result.error = "Encoded image byte[] is empty";
            return result;
        }

        WriteBytesAtomically(output_path, pinned.Bytes(), pinned.Length());

        result.ok = true;
        result.width = width;
        result.height = height;
        result.bytes_written = pinned.Length();
        result.format = norm_fmt;
        return result;
    } catch (const std::exception& exc) {
        result.ok = false;
        result.error = exc.what();
        return result;
    } catch (...) {
        result.ok = false;
        result.error = "Unknown exception during Unity GPU frame capture";
        return result;
    }
}

}  // namespace ark
