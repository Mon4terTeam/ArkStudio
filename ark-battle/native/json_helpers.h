#pragma once

#include <nlohmann/json.hpp>

#include <algorithm>
#include <array>
#include <charconv>
#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

namespace ark::json {

inline std::string StrField(const nlohmann::json& obj, std::string_view key,
                            std::string_view def = {}) {
    const auto it = obj.find(key);
    if (it != obj.end() && it->is_string()) return it->get<std::string>();
    return std::string(def);
}

inline bool BoolField(const nlohmann::json& obj, std::string_view key, bool def = false) {
    const auto it = obj.find(key);
    if (it != obj.end() && it->is_boolean()) return it->get<bool>();
    return def;
}

inline std::int32_t IntField(const nlohmann::json& obj, std::string_view key,
                             std::int32_t def = 0) {
    const auto it = obj.find(key);
    if (it != obj.end() && it->is_number()) return static_cast<std::int32_t>(it->get<std::int64_t>());
    return def;
}

inline std::int64_t Int64Field(const nlohmann::json& obj, std::string_view key,
                               std::int64_t def = 0) {
    const auto it = obj.find(key);
    if (it != obj.end() && it->is_number()) return it->get<std::int64_t>();
    return def;
}

inline double DoubleField(const nlohmann::json& obj, std::string_view key, double def = 0.0) {
    const auto it = obj.find(key);
    if (it != obj.end() && it->is_number()) return it->get<double>();
    return def;
}

inline float FloatField(const nlohmann::json& obj, std::string_view key, float def = 0.0f) {
    return static_cast<float>(DoubleField(obj, key, static_cast<double>(def)));
}

inline std::vector<std::string> StrArrayField(const nlohmann::json& obj, std::string_view key) {
    std::vector<std::string> out;
    if (const auto it = obj.find(key); it != obj.end() && it->is_array()) {
        for (const auto& v : *it) {
            if (v.is_string() && !v.get_ref<const std::string&>().empty()) {
                out.push_back(v.get<std::string>());
            }
        }
    }
    return out;
}

inline std::vector<std::int32_t> Int32ArrayField(const nlohmann::json& obj, std::string_view key) {
    std::vector<std::int32_t> out;
    if (const auto it = obj.find(key); it != obj.end() && it->is_array()) {
        for (const auto& v : *it) {
            if (v.is_number()) out.push_back(static_cast<std::int32_t>(v.get<std::int64_t>()));
        }
    }
    return out;
}

inline std::array<float, 3> Vec3Field(const nlohmann::json& obj, std::string_view key,
                                      std::array<float, 3> def = {0.0f, 0.0f, 0.0f}) {
    const auto it = obj.find(key);
    if (it == obj.end()) return def;
    if (it->is_array() && it->size() >= 3 && (*it)[0].is_number() && (*it)[1].is_number() &&
        (*it)[2].is_number()) {
        return {static_cast<float>((*it)[0].get<double>()),
                static_cast<float>((*it)[1].get<double>()),
                static_cast<float>((*it)[2].get<double>())};
    }
    if (it->is_object()) {
        return {FloatField(*it, "x", def[0]), FloatField(*it, "y", def[1]),
                FloatField(*it, "z", def[2])};
    }
    return def;
}

inline bool TryColorField(const nlohmann::json& obj, std::string_view key,
                          std::array<float, 4>& out) {
    const auto it = obj.find(key);
    if (it == obj.end() || it->is_null()) return false;
    if (it->is_string()) {
        std::string_view s = it->get_ref<const std::string&>();
        if (!s.empty() && s.front() == '#') s.remove_prefix(1);
        if (s.size() != 6 && s.size() != 8) return false;
        const auto hex_byte = [&](std::size_t off, float& dst) -> bool {
            unsigned int val = 0;
            const auto res = std::from_chars(s.data() + off, s.data() + off + 2, val, 16);
            if (res.ec != std::errc{} || res.ptr != s.data() + off + 2) return false;
            dst = static_cast<float>(val) / 255.0f;
            return true;
        };
        float r = 0.0f, g = 0.0f, b = 0.0f, a = 1.0f;
        if (!hex_byte(0, r) || !hex_byte(2, g) || !hex_byte(4, b)) return false;
        if (s.size() == 8 && !hex_byte(6, a)) return false;
        out = {r, g, b, a};
        return true;
    }
    if (it->is_array() && (it->size() == 3 || it->size() == 4)) {
        for (std::size_t i = 0; i < it->size(); ++i) {
            if (!(*it)[i].is_number()) return false;
        }
        out[0] = std::clamp(static_cast<float>((*it)[0].get<double>()), 0.0f, 1.0f);
        out[1] = std::clamp(static_cast<float>((*it)[1].get<double>()), 0.0f, 1.0f);
        out[2] = std::clamp(static_cast<float>((*it)[2].get<double>()), 0.0f, 1.0f);
        out[3] = (it->size() == 4)
                     ? std::clamp(static_cast<float>((*it)[3].get<double>()), 0.0f, 1.0f)
                     : 1.0f;
        return true;
    }
    return false;
}

inline std::array<float, 4> ColorField(const nlohmann::json& obj, std::string_view key,
                                       std::array<float, 4> def = {1.0f, 1.0f, 1.0f, 1.0f}) {
    std::array<float, 4> out = def;
    TryColorField(obj, key, out);
    return out;
}

}  // namespace ark::json
