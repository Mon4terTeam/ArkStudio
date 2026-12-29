#pragma once

#include "il2cpp.h"
#include "native_bindings.h"

#include <array>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <string>
#include <string_view>
#include <type_traits>

namespace ark::engine {

template <typename T>
inline T Unbox(il2cpp::Runtime& rt, il2cpp::Object* boxed) {
    static_assert(std::is_trivially_copyable_v<T>);
    if (!boxed) {
        throw std::runtime_error("IL2CPP Unbox received null boxed object");
    }
    T value{};
    std::memcpy(&value, rt.Unbox(boxed), sizeof(value));
    return value;
}

// Returns `fallback` ONLY when `boxed == nullptr`; type/unbox mismatches throw loudly.
template <typename T>
inline T UnboxOr(il2cpp::Runtime& rt, il2cpp::Object* boxed, T fallback) {
    if (!boxed) return fallback;
    return Unbox<T>(rt, boxed);
}

// Returns `fallback` ONLY when `obj == nullptr`; non-String objects throw loudly.
inline std::string ReadStrOr(il2cpp::Runtime& rt, il2cpp::Object* obj,
                             std::string_view fallback = {}) {
    if (!obj) return std::string(fallback);
    return rt.ReadString(obj);
}

inline std::uint32_t ReadUid(il2cpp::Runtime& rt, il2cpp::Object* ent) {
    if (!ent) return 0;
    auto* cls = rt.GetObjectClass(ent);
    if (!rt.HasField(cls, "<instanceUid>k__BackingField")) return 0;
    return rt.GetField<std::uint32_t>(ent, "<instanceUid>k__BackingField");
}

inline void SetRef(il2cpp::Runtime& rt, il2cpp::Object* obj, std::string_view field,
                   il2cpp::Object* value) {
    rt.SetField(obj, field, &value, sizeof(value));
}

inline void SetStr(il2cpp::Runtime& rt, il2cpp::Object* obj, std::string_view field,
                   std::string_view text) {
    il2cpp::Object* s = rt.NewString(text);
    SetRef(rt, obj, field, s);
}

inline void SetEnumField(il2cpp::Runtime& rt, il2cpp::Object* obj, std::string_view field,
                         std::int64_t value) {
    auto* fcls = rt.FieldClass(rt.GetObjectClass(obj), field);
    const std::size_t sz = rt.ValueSize(fcls);
    if (sz == 1) {
        const auto v = static_cast<std::uint8_t>(value);
        rt.SetField(obj, field, &v, sizeof(v));
    } else if (sz == 2) {
        const auto v = static_cast<std::int16_t>(value);
        rt.SetField(obj, field, &v, sizeof(v));
    } else if (sz == 4) {
        const auto v = static_cast<std::int32_t>(value);
        rt.SetField(obj, field, &v, sizeof(v));
    } else if (sz == 8) {
        rt.SetField(obj, field, &value, sizeof(value));
    } else {
        throw std::runtime_error("Unsupported enum field size for " + std::string(field));
    }
}

inline std::int32_t GetEnumField(il2cpp::Runtime& rt, il2cpp::Object* obj, std::string_view field,
                                 std::int32_t fallback = 0) {
    if (!obj) return fallback;
    auto* cls = rt.GetObjectClass(obj);
    if (!rt.HasField(cls, field)) return fallback;
    auto* fcls = rt.FieldClass(cls, field);
    const std::size_t sz = rt.ValueSize(fcls);
    if (sz == 1) return static_cast<std::int32_t>(rt.GetField<std::uint8_t>(obj, field));
    if (sz == 2) return static_cast<std::int32_t>(rt.GetField<std::int16_t>(obj, field));
    if (sz == 4) return rt.GetField<std::int32_t>(obj, field);
    if (sz == 8) return static_cast<std::int32_t>(rt.GetField<std::int64_t>(obj, field));
    throw std::runtime_error("Unsupported enum field size for " + std::string(field));
}

inline il2cpp::Object* GetBattleController(il2cpp::Runtime& rt) {
    auto* bc_cls = rt.TryFindClass("Torappu.Battle", "BattleController");
    if (!bc_cls) return nullptr;
    const auto* getter = rt.TryFindMethod(bc_cls, "get_instance", 0, true);
    return getter ? rt.Call(nullptr, getter) : nullptr;
}

inline std::uint32_t GetBattleCurFrame(il2cpp::Runtime& rt) {
    auto* bc_cls = rt.TryFindClass("Torappu.Battle", "BattleController");
    if (!bc_cls) return 0;
    const auto* getter = rt.TryFindMethod(bc_cls, "get_fixedFrameCnt", 0, true);
    return getter ? UnboxOr<std::uint32_t>(rt, rt.Call(nullptr, getter), 0u) : 0u;
}

inline bool IsEntityAlive(il2cpp::Runtime& rt, il2cpp::Object* ent) {
    if (!ent) return false;
    if (const auto* m = rt.TryFindMethod(ent, "get_alive", 0)) {
        return UnboxOr<bool>(rt, rt.Call(ent, m), false);
    }
    if (const auto* m = rt.TryFindMethod(ent, "get_isAlive", 0)) {
        return UnboxOr<bool>(rt, rt.Call(ent, m), false);
    }
    return false;
}

// RAII guard pushing `src` onto `BattleController.instance.context.source` (m_source) before
// programmatic `ApplyModifier` calls so `Entity.OnFinish` attributes deaths to `src`
// and fires native `Buff.Event.ON_TARGET_KILLED (9)` identically to Ability/ActionNode damage.
struct ScopedBattleContextSource {
    il2cpp::Runtime& rt;
    il2cpp::Object* source_stack = nullptr;

    ScopedBattleContextSource(il2cpp::Runtime& r, il2cpp::Object* src) : rt(r) {
        if (!src) return;
        if (il2cpp::Object* bc = GetBattleController(rt)) {
            if (il2cpp::Object* bctx =
                    rt.Call(bc, rt.FindBoundMethod(native::MethodId::BattleControllerGetContext))) {
                if (const auto* get_src = rt.TryFindMethod(bctx, "get_source", 0)) {
                    if (il2cpp::Object* stk = rt.Call(bctx, get_src)) {
                        if (const auto* push_m = rt.TryFindMethod(stk, "Push", 1)) {
                            std::array<void*, 1> a{src};
                            rt.Call(stk, push_m, a);
                            source_stack = stk;
                        }
                    }
                }
            }
        }
    }

    ~ScopedBattleContextSource() noexcept {
        if (!source_stack) return;
        try {
            if (const auto* pop_m = rt.TryFindMethod(source_stack, "Pop", 0)) {
                rt.Call(source_stack, pop_m);
            }
        } catch (...) {}
    }

    ScopedBattleContextSource(const ScopedBattleContextSource&) = delete;
    ScopedBattleContextSource& operator=(const ScopedBattleContextSource&) = delete;
};

}  // namespace ark::engine
