#pragma once

#include "../native_bindings.h"
#include "../native_util.h"

#include <algorithm>
#include <cmath>
#include <cstdint>

namespace ark::engine::custom_map {

using ark::util::PathFromUtf8;
using ark::util::PathToUtf8;
using ark::util::ToLowerAscii;
using ark::util::ToLowerSlash;

template <typename T>
inline constexpr T Clamp(T v, T lo, T hi) noexcept {
    return (std::max)(lo, (std::min)(v, hi));
}

inline constexpr float Clamp01(float v) noexcept {
    return Clamp(v, 0.0f, 1.0f);
}

inline std::uint8_t ToByte(float v) noexcept {
    return static_cast<std::uint8_t>(std::lround(Clamp01(v) * 255.0f));
}

inline native::Color32 MakeGray(float shade, float alpha = 1.0f) noexcept {
    const auto g = ToByte(shade);
    return native::Color32{g, g, g, ToByte(alpha)};
}

inline native::Color32 MakeRgba(float r, float g, float b, float a = 1.0f) noexcept {
    return native::Color32{ToByte(r), ToByte(g), ToByte(b), ToByte(a)};
}

inline std::int64_t PackGridCoord(std::int32_t row, std::int32_t col) noexcept {
    return (static_cast<std::int64_t>(row) << 32) | static_cast<std::uint32_t>(col);
}

inline constexpr native::Vector3 VecSub(native::Vector3 a, native::Vector3 b) noexcept {
    return {a.x - b.x, a.y - b.y, a.z - b.z};
}

inline constexpr native::Vector3 VecCross(native::Vector3 a, native::Vector3 b) noexcept {
    return {
        a.y * b.z - a.z * b.y,
        a.z * b.x - a.x * b.z,
        a.x * b.y - a.y * b.x,
    };
}

inline constexpr float VecDot(native::Vector3 a, native::Vector3 b) noexcept {
    return a.x * b.x + a.y * b.y + a.z * b.z;
}

inline native::Vector3 VecNormalize(native::Vector3 v) noexcept {
    const float len = std::sqrt(v.x * v.x + v.y * v.y + v.z * v.z);
    if (len <= 1e-6f) return {0.0f, 0.0f, -1.0f};
    return {v.x / len, v.y / len, v.z / len};
}

}  // namespace ark::engine::custom_map
