#pragma once

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

#include <cstddef>
#include <cstdint>
#include <memory>
#include <span>
#include <string>
#include <string_view>
#include <type_traits>
#include <utility>
#include <vector>

namespace ark::native {
enum class MethodId : std::size_t;
enum class HookId : std::size_t;
}

namespace ark::il2cpp {

struct Class;
struct Object;
struct Method;
struct Field;
using RootHandle = std::uint32_t;

bool IsExecutableImageAddress(HMODULE module, const void* address);

// 模块和 IL2CPP domain 必须比 Runtime 及其对象活得更久。
// 除 Bind 外，所有操作仅限调用者已从 Unity 回调进入的同一主线程。
class Runtime final {
public:
    Runtime();
    ~Runtime();
    Runtime(const Runtime&) = delete;
    Runtime& operator=(const Runtime&) = delete;

    void Bind(HMODULE module);
    // 只附加当前线程；该函数本身不能证明当前线程是 Unity 主线程。
    void AttachCurrentUnityThread();

    Class* FindClass(std::string_view namesp, std::string_view type,
                     std::string_view image = "Assembly-CSharp") const;
    // Non-throwing probe returning nullptr when the image or class is absent.
    Class* TryFindClass(std::string_view namesp, std::string_view type,
                        std::string_view image = "Assembly-CSharp") const;
    Class* GetObjectClass(Object* object) const;
    bool IsInstance(Object* object, Class* type) const;
    bool IsAssignable(Class* base, Class* type) const;
    std::string ClassName(Class* type) const;
    Class* ArrayElementClass(Class* type) const;
    std::size_t ArrayLength(Object* array) const;
    Class* FieldClass(Class* type, std::string_view field) const;
    Field* TryFindField(Class* type, std::string_view name) const;
    bool HasField(Class* type, std::string_view field) const;
    bool IsValueType(Class* type) const;
    std::size_t ValueSize(Class* type) const;
    Object* New(Class* type, bool construct = true) const;
    // Nullable 不能经 object_new 保留包装类型。由原版构造函数生成完整字段值。
    // boxed_value 及其引用在缓冲使用完之前必须由调用者持根。
    std::vector<std::byte> ConstructNullableValue(Class* nullable_type, Object* boxed_value) const;

    // 只查找已闭合的方法；同名同参数数量的多个重载会明确报错。
    const Method* FindMethod(Class* type, std::string_view name, std::size_t argc,
                             bool is_static = false) const;
    // Non-throwing method probes returning nullptr when absent or ambiguous.
    const Method* TryFindMethod(Class* type, std::string_view name, std::size_t argc,
                                bool is_static = false) const;
    const Method* TryFindMethod(Object* object, std::string_view name, std::size_t argc) const;
    const Method* FindBoundMethod(native::MethodId binding) const;
    std::uintptr_t BoundHookAddress(native::HookId binding) const;
    std::uintptr_t ResolveGenericHookAddress(std::string_view image, std::string_view owner,
                                             std::string_view name, std::size_t param_count,
                                             std::string_view type_arg_image,
                                             std::string_view type_arg_ns,
                                             std::string_view type_arg_name) const;
    Class* ReturnClass(const Method* method) const;
    Object* ClassTypeObject(Class* type) const;
    void ResolveNativeBindings() const;
    Class* ParameterClass(const Method* method, std::uint32_t index) const;
    // 返回方法参数的真实 System.Type，供原版反射入口绑定闭合委托。
    Object* ParameterType(const Method* method, std::uint32_t index) const;
    // args 中引用参数直接放 Object*，值类型参数放值的地址；by-ref 参数放变量地址。
    // 返回值为原版装箱对象。void 返回和合法 null 都返回 nullptr。
    Object* Call(Object* object, std::string_view method,
                 std::span<void*> args = {}) const;
    Object* Call(Object* object, const Method* method,
                 std::span<void*> args = {}) const;
    Object* CallStatic(Class* type, std::string_view method,
                       std::span<void*> args = {}) const;
    Object* CallStatic(std::string_view namesp, std::string_view type,
                       std::string_view method, std::span<void*> args = {},
                       std::string_view image = "Assembly-CSharp") const;

    // 字段沿基类查找。size 必须等于实际字段存储大小；引用字段传 Object* 的地址。
    void GetField(Object* object, std::string_view name, void* value,
                  std::size_t size) const;
    // 原版 API 返回引用或装箱字段，避免调用者复制含托管引用的结构体。
    Object* GetFieldValue(Object* object, std::string_view name) const;
    struct InstanceField {
        std::string_view name;
        Class* type;
        Field* field;
    };
    std::vector<InstanceField> InstanceFields(Class* type) const;
    Object* GetFieldValue(Object* object, const InstanceField& field) const;
    void SetField(Object* object, std::string_view name, const void* value,
                  std::size_t size) const;
    void GetStaticField(Class* type, std::string_view name, void* value,
                        std::size_t size) const;
    void SetStaticField(Class* type, std::string_view name, const void* value,
                        std::size_t size) const;

    template <typename T>
    T GetField(Object* object, std::string_view name) const {
        static_assert(std::is_trivially_copyable_v<T>);
        T value{};
        GetField(object, name, &value, sizeof(value));
        return value;
    }
    template <typename T>
    void SetField(Object* object, std::string_view name, const T& value) const {
        static_assert(std::is_trivially_copyable_v<T>);
        SetField(object, name, &value, sizeof(value));
    }
    template <typename T>
    T GetStaticField(Class* type, std::string_view name) const {
        static_assert(std::is_trivially_copyable_v<T>);
        T value{};
        GetStaticField(type, name, &value, sizeof(value));
        return value;
    }
    template <typename T>
    void SetStaticField(Class* type, std::string_view name, const T& value) const {
        static_assert(std::is_trivially_copyable_v<T>);
        SetStaticField(type, name, &value, sizeof(value));
    }

    Object* NewString(std::string_view utf8) const;
    std::string ReadString(Object* value) const;
    // 仅供诊断回调在任意 Unity 线程安全读取托管字符串，不访问托管类型系统，不抛异常。
    std::string ReadStringThreadSafe(Object* value, std::size_t max_chars = 512) const noexcept;
    Object* NewArray(Class* element, std::size_t length) const;
    // 通过 System.Array.SetValue 写入引用或装箱值，由原版检查类型并处理写屏障。
    void ArraySetValue(Object* array, std::size_t index, Object* value) const;
    Object* ArrayGetValue(Object* array, std::size_t index) const;
    void* Unbox(Object* object) const;
    void* ResolveICall(std::string_view name) const;
    void* TryResolveICall(std::string_view name) const;

    // 跨 Unity 回调保存对象时显式持有根；调用者在 domain 关闭前配对释放。
    RootHandle Root(Object* object) const;
    Object* GetRoot(RootHandle handle) const;
    void Unroot(RootHandle handle) const;

private:
    struct Api;
    std::unique_ptr<Api> api_;
    DWORD owner_thread_ = 0;

    Api& GetApi() const;
    Field* FindField(Class* type, std::string_view name) const;
    void CheckField(Field* field, bool is_static, std::size_t size) const;
    void* FieldWriteArgument(Field* field, const void* buffer) const;
    void Initialize(Class* type) const;
    [[noreturn]] void ThrowManaged(std::string_view operation, Object* exception) const;
};

// Move-only RAII owner for a single IL2CPP GC root handle.
class ScopedRoot final {
public:
    ScopedRoot() noexcept = default;
    ScopedRoot(const Runtime& runtime, Object* object)
        : runtime_(object ? &runtime : nullptr),
          handle_(object ? runtime.Root(object) : 0) {}
    ScopedRoot(const Runtime* runtime, Object* object)
        : runtime_(runtime && object ? runtime : nullptr),
          handle_(runtime && object ? runtime->Root(object) : 0) {}
    ~ScopedRoot() noexcept { Reset(); }

    ScopedRoot(const ScopedRoot&) = delete;
    ScopedRoot& operator=(const ScopedRoot&) = delete;

    ScopedRoot(ScopedRoot&& other) noexcept
        : runtime_(std::exchange(other.runtime_, nullptr)),
          handle_(std::exchange(other.handle_, 0)) {}
    ScopedRoot& operator=(ScopedRoot&& other) noexcept {
        if (this != &other) {
            Reset();
            runtime_ = std::exchange(other.runtime_, nullptr);
            handle_ = std::exchange(other.handle_, 0);
        }
        return *this;
    }

    Object* Get() const {
        return (runtime_ && handle_ != 0) ? runtime_->GetRoot(handle_) : nullptr;
    }
    RootHandle Handle() const noexcept { return handle_; }
    explicit operator bool() const noexcept { return handle_ != 0; }

    void Reset() noexcept {
        if (handle_ != 0 && runtime_) {
            try {
                runtime_->Unroot(handle_);
            } catch (...) {}
        }
        runtime_ = nullptr;
        handle_ = 0;
    }

    void Reset(const Runtime& runtime, Object* object) {
        Reset();
        if (object) {
            handle_ = runtime.Root(object);
            runtime_ = &runtime;
        }
    }

    RootHandle Release() noexcept {
        runtime_ = nullptr;
        return std::exchange(handle_, 0);
    }

    void Detach() noexcept {
        runtime_ = nullptr;
        handle_ = 0;
    }

private:
    const Runtime* runtime_ = nullptr;
    RootHandle handle_ = 0;
};

// Move-only RAII owner for a UnityEngine.Object: roots the managed reference and
// calls Release (if RenderTexture) + set_hideFlags(0) + DestroyImmediate + Unroot on Reset/destruction.
class ScopedUnityObject final {
public:
    ScopedUnityObject() noexcept = default;
    ScopedUnityObject(const Runtime& runtime, Object* object)
        : runtime_(object ? &runtime : nullptr),
          handle_(object ? runtime.Root(object) : 0) {}
    ScopedUnityObject(const Runtime* runtime, Object* object)
        : runtime_(runtime && object ? runtime : nullptr),
          handle_(runtime && object ? runtime->Root(object) : 0) {}
    ~ScopedUnityObject() noexcept { Reset(); }

    ScopedUnityObject(const ScopedUnityObject&) = delete;
    ScopedUnityObject& operator=(const ScopedUnityObject&) = delete;

    ScopedUnityObject(ScopedUnityObject&& other) noexcept
        : runtime_(std::exchange(other.runtime_, nullptr)),
          handle_(std::exchange(other.handle_, 0)) {}
    ScopedUnityObject& operator=(ScopedUnityObject&& other) noexcept {
        if (this != &other) {
            Reset();
            runtime_ = std::exchange(other.runtime_, nullptr);
            handle_ = std::exchange(other.handle_, 0);
        }
        return *this;
    }

    Object* Get() const {
        return (runtime_ && handle_ != 0) ? runtime_->GetRoot(handle_) : nullptr;
    }
    RootHandle Handle() const noexcept { return handle_; }
    explicit operator bool() const noexcept { return handle_ != 0; }

    void Reset() noexcept;
    void Reset(const Runtime* runtime_override) noexcept;
    void Reset(const Runtime& runtime, Object* object);

    RootHandle Release() noexcept {
        runtime_ = nullptr;
        return std::exchange(handle_, 0);
    }

    void Detach() noexcept {
        runtime_ = nullptr;
        handle_ = 0;
    }

private:
    const Runtime* runtime_ = nullptr;
    RootHandle handle_ = 0;
};

// Move-only RAII batch of temporary IL2CPP GC roots released in LIFO order.
class RootScope final {
public:
    explicit RootScope(const Runtime& runtime) noexcept : runtime_(&runtime) {}
    ~RootScope() noexcept { Clear(); }

    RootScope(const RootScope&) = delete;
    RootScope& operator=(const RootScope&) = delete;

    RootScope(RootScope&& other) noexcept
        : runtime_(std::exchange(other.runtime_, nullptr)),
          roots_(std::move(other.roots_)) {}
    RootScope& operator=(RootScope&& other) noexcept {
        if (this != &other) {
            Clear();
            runtime_ = std::exchange(other.runtime_, nullptr);
            roots_ = std::move(other.roots_);
        }
        return *this;
    }

    Object* Hold(Object* object) {
        if (object && runtime_) {
            roots_.push_back(runtime_->Root(object));
        }
        return object;
    }

    void Clear() noexcept {
        if (runtime_) {
            for (auto it = roots_.rbegin(); it != roots_.rend(); ++it) {
                try {
                    runtime_->Unroot(*it);
                } catch (...) {}
            }
        }
        roots_.clear();
    }

    std::size_t Size() const noexcept { return roots_.size(); }
    bool Empty() const noexcept { return roots_.empty(); }

private:
    const Runtime* runtime_ = nullptr;
    std::vector<RootHandle> roots_;
};

}  // namespace ark::il2cpp
