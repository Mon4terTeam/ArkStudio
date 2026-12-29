#pragma once

#include <cctype>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

namespace ark::util {

inline std::filesystem::path PathFromUtf8(std::string_view text) {
    std::u8string bytes(text.size(), u8'\0');
    if (!text.empty()) {
        std::memcpy(bytes.data(), text.data(), text.size());
    }
    return std::filesystem::path(std::move(bytes));
}

inline std::string PathToUtf8(const std::filesystem::path& path) {
    const auto u8 = path.u8string();
    return std::string(reinterpret_cast<const char*>(u8.data()), u8.size());
}

inline std::string PathToGenericUtf8(const std::filesystem::path& path) {
    const auto u8 = path.generic_u8string();
    return std::string(reinterpret_cast<const char*>(u8.data()), u8.size());
}

inline std::string ToLowerAscii(std::string_view text) {
    std::string out;
    out.reserve(text.size());
    for (const char ch : text) {
        out.push_back(static_cast<char>(std::tolower(static_cast<unsigned char>(ch))));
    }
    return out;
}

inline std::string ToLowerSlash(std::string_view text) {
    std::string out;
    out.reserve(text.size());
    for (const char ch : text) {
        if (ch == '\\') {
            out.push_back('/');
        } else {
            out.push_back(static_cast<char>(std::tolower(static_cast<unsigned char>(ch))));
        }
    }
    return out;
}

inline std::string NormalizeAssetPath(std::string_view path) {
    return ToLowerSlash(path);
}

inline std::string NormalizeNativeFilePath(std::string_view raw) {
    if (raw.empty()) return {};
    std::error_code ec;
    if (std::filesystem::exists(PathFromUtf8(raw), ec)) {
        return std::string(raw);
    }
    if (raw.size() >= 2 && raw[0] == '/' && raw[1] != '/') {
        std::string wine_path = "Z:";
        wine_path.append(raw);
        if (std::filesystem::exists(PathFromUtf8(wine_path), ec)) {
            return wine_path;
        }
    }
    return std::string(raw);
}

inline std::vector<std::uint8_t> ReadFileBytes(const std::filesystem::path& path,
                                               std::size_t max_bytes = 64u * 1024u * 1024u) {
    std::ifstream ifs(path, std::ios::binary | std::ios::ate);
    if (!ifs.is_open()) {
        throw std::runtime_error("Cannot open file: " + PathToUtf8(path));
    }
    const auto sz = ifs.tellg();
    if (sz < 0 || static_cast<std::size_t>(sz) > max_bytes) {
        throw std::runtime_error("File size out of bounds: " + PathToUtf8(path));
    }
    std::vector<std::uint8_t> buf(static_cast<std::size_t>(sz));
    ifs.seekg(0, std::ios::beg);
    if (!buf.empty() &&
        !ifs.read(reinterpret_cast<char*>(buf.data()), static_cast<std::streamsize>(buf.size()))) {
        throw std::runtime_error("Failed reading file: " + PathToUtf8(path));
    }
    return buf;
}

inline std::vector<std::uint8_t> ReadFileBytesUtf8(std::string_view utf8_path,
                                                   std::size_t max_bytes = 64u * 1024u * 1024u) {
    return ReadFileBytes(PathFromUtf8(utf8_path), max_bytes);
}

inline std::string ReadFileText(const std::filesystem::path& path,
                                std::size_t max_bytes = 64u * 1024u * 1024u) {
    auto bytes = ReadFileBytes(path, max_bytes);
    std::size_t offset = 0;
    if (bytes.size() >= 3 && bytes[0] == 0xEF && bytes[1] == 0xBB && bytes[2] == 0xBF) {
        offset = 3;
    }
    return std::string(reinterpret_cast<const char*>(bytes.data() + offset), bytes.size() - offset);
}

inline std::string ReadFileTextUtf8(std::string_view utf8_path,
                                    std::size_t max_bytes = 64u * 1024u * 1024u) {
    return ReadFileText(PathFromUtf8(utf8_path), max_bytes);
}

}  // namespace ark::util

namespace ark {
using util::PathFromUtf8;
using util::PathToUtf8;
}  // namespace ark
