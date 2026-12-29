#pragma once

#include "il2cpp.h"
#include "il2cpp_helpers.h"
#include "native_bindings.h"
#include "native_util.h"

#include <array>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <span>
#include <stdexcept>
#include <string_view>
#include <vector>

namespace ark::unity {

inline constexpr std::int32_t kGcHandlePinned = 3;
inline constexpr std::int32_t kTextureFormatRgb24 = 3;
inline constexpr std::int32_t kTextureFormatRgba32 = 4;
inline constexpr std::int32_t kFilterModeBilinear = 1;
inline constexpr std::int32_t kWrapModeRepeat = 0;
inline constexpr std::int32_t kWrapModeClamp = 1;
inline constexpr std::int32_t kHideFlagsDontUnloadUnusedAsset = 32;

inline bool IsAlive(il2cpp::Runtime& rt, il2cpp::Object* obj) noexcept {
    if (!obj) return false;
    auto* cls = rt.GetObjectClass(obj);
    auto* uobj_cls = rt.TryFindClass("UnityEngine", "Object", "UnityEngine.CoreModule");
    if (!uobj_cls || !rt.IsAssignable(uobj_cls, cls)) return false;
    if (!rt.HasField(cls, "m_CachedPtr")) return false;
    return rt.GetField<std::uintptr_t>(obj, "m_CachedPtr") != 0;
}

inline void SetHideFlags(il2cpp::Runtime& rt, il2cpp::Object* obj, std::int32_t flags) {
    if (!obj) return;
    if (const auto* m = rt.TryFindMethod(obj, "set_hideFlags", 1)) {
        std::array<void*, 1> args{&flags};
        rt.Call(obj, m, args);
    }
}

inline void DestroyImmediate(il2cpp::Runtime& rt, il2cpp::Object* obj) noexcept {
    if (!obj) return;
    try {
        if (!IsAlive(rt, obj)) return;
        std::array<void*, 1> args{obj};
        rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::UnityObjectDestroyImmediate), args);
    } catch (...) {}
}

class ScopedActiveRenderTexture final {
public:
    explicit ScopedActiveRenderTexture(il2cpp::Runtime& rt)
        : rt_(rt),
          set_active_(rt_.FindBoundMethod(native::MethodId::RenderTextureSetActive)),
          prev_(rt_.Call(nullptr, rt_.FindBoundMethod(native::MethodId::RenderTextureGetActive))) {}

    ~ScopedActiveRenderTexture() noexcept { Restore(); }

    void Set(il2cpp::Object* target) {
        std::array<void*, 1> args{target};
        rt_.Call(nullptr, set_active_, args);
    }

    void Restore() noexcept {
        if (restored_ || !set_active_) return;
        restored_ = true;
        try {
            std::array<void*, 1> args{prev_};
            rt_.Call(nullptr, set_active_, args);
        } catch (...) {}
    }

    ScopedActiveRenderTexture(const ScopedActiveRenderTexture&) = delete;
    ScopedActiveRenderTexture& operator=(const ScopedActiveRenderTexture&) = delete;

private:
    il2cpp::Runtime& rt_;
    const il2cpp::Method* set_active_ = nullptr;
    il2cpp::Object* prev_ = nullptr;
    bool restored_ = false;
};

class ScopedPinnedArray final {
public:
    ScopedPinnedArray(il2cpp::Runtime& rt, il2cpp::Object* managed_array) : rt_(rt) {
        if (!managed_array) return;
        length_ = rt_.ArrayLength(managed_array);
        if (length_ == 0) return;

        std::int32_t handle_type = kGcHandlePinned;
        std::array<void*, 2> alloc_args{managed_array, &handle_type};
        boxed_handle_ = rt_.Call(
            nullptr, rt_.FindBoundMethod(native::MethodId::GCHandleAllocPinned), alloc_args);
        if (!boxed_handle_) {
            throw std::runtime_error("GCHandle.Alloc(Pinned) returned null");
        }
        il2cpp::Object* addr_box = rt_.Call(
            boxed_handle_, rt_.FindBoundMethod(native::MethodId::GCHandleAddrOfPinnedObject));
        data_ = addr_box ? *static_cast<void* const*>(rt_.Unbox(addr_box)) : nullptr;
        if (!data_) {
            Free();
            throw std::runtime_error("GCHandle.AddrOfPinnedObject returned null");
        }
    }

    ~ScopedPinnedArray() noexcept { Free(); }

    void* Data() const noexcept { return data_; }
    const char* Bytes() const noexcept { return static_cast<const char*>(data_); }
    std::size_t Length() const noexcept { return length_; }

    ScopedPinnedArray(const ScopedPinnedArray&) = delete;
    ScopedPinnedArray& operator=(const ScopedPinnedArray&) = delete;

private:
    void Free() noexcept {
        if (!boxed_handle_) return;
        try {
            rt_.Call(boxed_handle_, rt_.FindBoundMethod(native::MethodId::GCHandleFree));
        } catch (...) {}
        boxed_handle_ = nullptr;
        data_ = nullptr;
    }

    il2cpp::Runtime& rt_;
    il2cpp::Object* boxed_handle_ = nullptr;
    void* data_ = nullptr;
    std::size_t length_ = 0;
};

inline il2cpp::Object* CreatePinnedByteArray(il2cpp::Runtime& rt,
                                             std::span<const std::uint8_t> data) {
    auto* byte_cls = rt.FindClass("System", "Byte", "mscorlib");
    il2cpp::Object* arr = rt.NewArray(byte_cls, data.size());
    if (!data.empty()) {
        ScopedPinnedArray pinned(rt, arr);
        std::memcpy(pinned.Data(), data.data(), data.size());
    }
    return arr;
}

inline il2cpp::Object* LoadPngTextureFromFile(il2cpp::Runtime& rt,
                                              std::string_view file_path,
                                              bool clamp_wrap = false,
                                              bool linear = false) {
    if (file_path.empty()) return nullptr;
    const std::string resolved = util::NormalizeNativeFilePath(file_path);
    const auto bytes = util::ReadFileBytesUtf8(resolved, 32u * 1024u * 1024u);
    if (bytes.empty()) return nullptr;

    il2cpp::Object* managed_bytes = CreatePinnedByteArray(rt, bytes);
    auto* tex_cls = rt.FindClass("UnityEngine", "Texture2D", "UnityEngine.CoreModule");
    il2cpp::Object* tex = rt.New(tex_cls, false);
    std::int32_t w = 2, h = 2, fmt = kTextureFormatRgba32;
    bool mip_chain = !clamp_wrap;
    bool is_linear = linear;
    std::array<void*, 5> ctor_args{&w, &h, &fmt, &mip_chain, &is_linear};
    rt.Call(tex, rt.FindBoundMethod(native::MethodId::Texture2DCtorFormat), ctor_args);

    bool non_readable = false;
    std::array<void*, 3> load_args{tex, managed_bytes, &non_readable};
    const bool ok = engine::UnboxOr<bool>(
        rt, rt.Call(nullptr, rt.FindBoundMethod(native::MethodId::ImageConversionLoadImage), load_args),
        false);
    if (!ok) {
        DestroyImmediate(rt, tex);
        return nullptr;
    }

    std::int32_t filter = kFilterModeBilinear;
    std::int32_t wrap = clamp_wrap ? kWrapModeClamp : kWrapModeRepeat;
    std::array<void*, 1> f_args{&filter};
    std::array<void*, 1> w_args{&wrap};
    rt.Call(tex, rt.FindBoundMethod(native::MethodId::TextureSetFilterMode), f_args);
    rt.Call(tex, rt.FindBoundMethod(native::MethodId::TextureSetWrapMode), w_args);

    bool update_mips = mip_chain;
    bool make_non_readable = false;
    std::array<void*, 2> apply_args{&update_mips, &make_non_readable};
    rt.Call(tex, rt.FindBoundMethod(native::MethodId::Texture2DApply), apply_args);
    return tex;
}

}  // namespace ark::unity
