#include "unityfs_transcoder.h"

#include "custom_map_util.h"

#include <algorithm>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <vector>

namespace ark::engine::custom_map {
namespace {

using native::Color32;
using native::Vector2;
using native::Vector3;

constexpr std::uint32_t kMaxArkmVerts = 250000u;
constexpr std::uint32_t kMaxArkmIndices = 750000u;

constexpr std::size_t Align16(std::size_t pos) noexcept {
    return (pos + 15u) & ~std::size_t{15u};
}

std::uint16_t ReadBe16(const std::uint8_t* p) noexcept {
    return static_cast<std::uint16_t>((static_cast<std::uint16_t>(p[0]) << 8) | p[1]);
}

std::uint32_t ReadBe32(const std::uint8_t* p) noexcept {
    return (static_cast<std::uint32_t>(p[0]) << 24) |
           (static_cast<std::uint32_t>(p[1]) << 16) |
           (static_cast<std::uint32_t>(p[2]) << 8) |
           static_cast<std::uint32_t>(p[3]);
}

std::uint64_t ReadBe64(const std::uint8_t* p) noexcept {
    return (static_cast<std::uint64_t>(ReadBe32(p)) << 32) | ReadBe32(p + 4);
}

void WriteBe16(std::uint8_t* p, std::uint16_t v) noexcept {
    p[0] = static_cast<std::uint8_t>((v >> 8) & 0xFFu);
    p[1] = static_cast<std::uint8_t>(v & 0xFFu);
}

void WriteBe32(std::uint8_t* p, std::uint32_t v) noexcept {
    p[0] = static_cast<std::uint8_t>((v >> 24) & 0xFFu);
    p[1] = static_cast<std::uint8_t>((v >> 16) & 0xFFu);
    p[2] = static_cast<std::uint8_t>((v >> 8) & 0xFFu);
    p[3] = static_cast<std::uint8_t>(v & 0xFFu);
}

void WriteBe64(std::uint8_t* p, std::uint64_t v) noexcept {
    WriteBe32(p, static_cast<std::uint32_t>(v >> 32));
    WriteBe32(p + 4, static_cast<std::uint32_t>(v & 0xFFFFFFFFu));
}

bool ReadExtraLen(const std::uint8_t* data, std::size_t len, std::size_t& ip, std::size_t& out) noexcept {
    while (ip < len) {
        const std::uint8_t b = data[ip++];
        out += b;
        if (b != 0xFFu) return true;
    }
    return false;
}

bool TranslateLz4AkBlockInPlace(std::uint8_t* buf, std::size_t comp_size, std::size_t uncomp_size) noexcept {
    std::size_t ip = 0;
    std::size_t op = 0;
    while (ip < comp_size) {
        const std::uint8_t tok = buf[ip];
        std::size_t lit_len = tok & 0x0Fu;
        std::size_t match_len = (tok >> 4) & 0x0Fu;
        buf[ip] = static_cast<std::uint8_t>((lit_len << 4) | match_len);
        ++ip;

        if (lit_len == 0x0Fu && !ReadExtraLen(buf, comp_size, ip, lit_len)) return false;
        if (lit_len > comp_size - ip || lit_len > uncomp_size - op) return false;
        ip += lit_len;
        op += lit_len;
        if (ip == comp_size) break;
        if (ip + 2 > comp_size) return false;

        const std::uint8_t hi = buf[ip];
        const std::uint8_t lo = buf[ip + 1];
        const std::size_t offset = (static_cast<std::size_t>(hi) << 8) | lo;
        if (offset == 0 || offset > op) return false;
        buf[ip] = lo;
        buf[ip + 1] = hi;
        ip += 2;

        if (match_len == 0x0Fu && !ReadExtraLen(buf, comp_size, ip, match_len)) return false;
        match_len += 4u;
        if (match_len >= uncomp_size - op) return false;
        op += match_len;
    }
    return op == uncomp_size;
}

bool DecompressLz4OrLz4Ak(const std::uint8_t* src, std::size_t comp_size,
                          std::size_t uncomp_size, std::uint16_t algo,
                          std::vector<std::uint8_t>& out) {
    if (algo == 0) {
        if (comp_size != uncomp_size) return false;
        out.assign(src, src + comp_size);
        return true;
    }
    if (algo < 2 || algo > 4) return false;
    out.clear();
    out.reserve(uncomp_size);
    std::size_t ip = 0;
    while (ip < comp_size) {
        std::uint8_t tok = src[ip++];
        if (algo == 4) {
            tok = static_cast<std::uint8_t>((tok << 4) | (tok >> 4));
        }
        std::size_t lit_len = (tok >> 4) & 0x0Fu;
        if (lit_len == 0x0Fu && !ReadExtraLen(src, comp_size, ip, lit_len)) return false;
        if (lit_len > comp_size - ip || lit_len > uncomp_size - out.size()) return false;
        out.insert(out.end(), src + ip, src + ip + lit_len);
        ip += lit_len;
        if (ip == comp_size) break;
        if (ip + 2 > comp_size) return false;

        const std::size_t offset = (algo == 4)
            ? ((static_cast<std::size_t>(src[ip]) << 8) | src[ip + 1])
            : (static_cast<std::size_t>(src[ip]) | (static_cast<std::size_t>(src[ip + 1]) << 8));
        ip += 2;
        std::size_t match_len = tok & 0x0Fu;
        if (match_len == 0x0Fu && !ReadExtraLen(src, comp_size, ip, match_len)) return false;
        match_len += 4u;
        if (offset == 0 || offset > out.size() || match_len > uncomp_size - out.size()) return false;
        for (std::size_t i = 0; i < match_len; ++i) {
            out.push_back(out[out.size() - offset]);
        }
    }
    return out.size() == uncomp_size;
}

}  // namespace

bool ReadArkmFile(const std::filesystem::path& path, MeshData& out_mesh,
                  std::array<float, 3>& out_min, std::array<float, 3>& out_max,
                  std::string& out_error) {
    out_mesh.Clear();
    std::ifstream in(path, std::ios::binary);
    if (!in) {
        out_error = "Cannot open .arkm file: " + PathToUtf8(path);
        return false;
    }

    ArkmHeader hdr{};
    if (!in.read(reinterpret_cast<char*>(&hdr), sizeof(hdr))) {
        out_error = "Truncated .arkm header: " + PathToUtf8(path);
        return false;
    }
    if (std::memcmp(hdr.magic, "ARKM", 4) != 0 || hdr.version != kArkmVersion) {
        out_error = "Invalid .arkm magic/version: " + PathToUtf8(path);
        return false;
    }
    if (hdr.vertex_count == 0 || hdr.vertex_count > kMaxArkmVerts ||
        hdr.index_count == 0 || (hdr.index_count % 3) != 0 || hdr.index_count > kMaxArkmIndices) {
        out_error = "Invalid .arkm vertex/index counts: " + PathToUtf8(path);
        return false;
    }

    out_mesh.positions.resize(hdr.vertex_count);
    if (!in.read(reinterpret_cast<char*>(out_mesh.positions.data()),
                 static_cast<std::streamsize>(hdr.vertex_count * sizeof(Vector3)))) {
        out_error = "Truncated .arkm positions";
        return false;
    }
    if (hdr.flags & kArkmFlagNormals) {
        out_mesh.normals.resize(hdr.vertex_count);
        if (!in.read(reinterpret_cast<char*>(out_mesh.normals.data()),
                     static_cast<std::streamsize>(hdr.vertex_count * sizeof(Vector3)))) {
            out_error = "Truncated .arkm normals";
            return false;
        }
    }
    if (hdr.flags & kArkmFlagUvs) {
        out_mesh.uvs.resize(hdr.vertex_count);
        if (!in.read(reinterpret_cast<char*>(out_mesh.uvs.data()),
                     static_cast<std::streamsize>(hdr.vertex_count * sizeof(Vector2)))) {
            out_error = "Truncated .arkm uvs";
            return false;
        }
    }
    if (hdr.flags & kArkmFlagColors32) {
        out_mesh.colors.resize(hdr.vertex_count);
        if (!in.read(reinterpret_cast<char*>(out_mesh.colors.data()),
                     static_cast<std::streamsize>(hdr.vertex_count * sizeof(Color32)))) {
            out_error = "Truncated .arkm colors32";
            return false;
        }
    }

    out_mesh.triangles.resize(hdr.index_count);
    if (!in.read(reinterpret_cast<char*>(out_mesh.triangles.data()),
                 static_cast<std::streamsize>(hdr.index_count * sizeof(std::int32_t)))) {
        out_error = "Truncated .arkm triangles";
        return false;
    }

    for (int i = 0; i < 3; ++i) {
        out_min[static_cast<std::size_t>(i)] = hdr.bounds_min[i];
        out_max[static_cast<std::size_t>(i)] = hdr.bounds_max[i];
    }
    return true;
}

namespace unityfs_lz4ak {

bool TranscodeFile(const std::filesystem::path& src_path, const std::filesystem::path& dst_path) {
    std::error_code ec;
    const auto fsize_u64 = std::filesystem::file_size(src_path, ec);
    if (ec || fsize_u64 < 64u || fsize_u64 > 256u * 1024u * 1024u) return false;
    const std::size_t file_size = static_cast<std::size_t>(fsize_u64);

    std::ifstream in(src_path, std::ios::binary);
    if (!in) return false;

    std::vector<std::uint8_t> hdr((std::min)(file_size, std::size_t{256u}));
    if (!in.read(reinterpret_cast<char*>(hdr.data()), static_cast<std::streamsize>(hdr.size()))) return false;
    if (hdr.size() < 32u || std::memcmp(hdr.data(), "UnityFS\0", 8) != 0) return false;

    std::size_t pos = 8;
    if (ReadBe32(hdr.data() + pos) != 8u) return false;
    pos += 4;
    for (int s = 0; s < 2; ++s) {
        while (pos < hdr.size() && hdr[pos] != 0) ++pos;
        if (pos >= hdr.size()) return false;
        ++pos;
    }
    if (pos + 20u > hdr.size()) return false;
    const std::size_t fields_pos = pos;
    if (ReadBe64(hdr.data() + pos) != fsize_u64) return false;
    const std::size_t comp_info_sz = ReadBe32(hdr.data() + pos + 8);
    const std::size_t exp_info_sz = ReadBe32(hdr.data() + pos + 12);
    const std::uint32_t flags = ReadBe32(hdr.data() + pos + 16);
    pos += 20;

    if ((flags & 0x40u) == 0u || exp_info_sz > 16u * 1024u * 1024u) return false;
    const std::size_t header_end = Align16(pos);
    if (header_end > hdr.size() || header_end + comp_info_sz > file_size) return false;

    std::vector<std::uint8_t> comp_info(comp_info_sz);
    in.seekg(static_cast<std::streamoff>(header_end), std::ios::beg);
    if (!in.read(reinterpret_cast<char*>(comp_info.data()), static_cast<std::streamsize>(comp_info_sz))) return false;

    std::vector<std::uint8_t> info;
    if (!DecompressLz4OrLz4Ak(comp_info.data(), comp_info_sz, exp_info_sz,
                              static_cast<std::uint16_t>(flags & 63u), info)) {
        return false;
    }
    if (info.size() < 20u) return false;

    std::size_t ipos = 16;
    const std::size_t block_count = ReadBe32(info.data() + ipos);
    ipos += 4;
    if (ipos + block_count * 10u > info.size()) return false;

    struct BlockMeta {
        std::size_t expanded = 0;
        std::size_t compressed = 0;
        std::uint16_t bflags = 0;
        std::size_t flag_off = 0;
    };
    std::vector<BlockMeta> blocks;
    blocks.reserve(block_count);
    bool has_lz4ak_block = false;
    const std::size_t info_end = header_end + comp_info_sz;
    const std::size_t old_blocks_start = (flags & 0x200u) ? Align16(info_end) : info_end;
    std::size_t cur_enc = old_blocks_start;
    for (std::size_t i = 0; i < block_count; ++i) {
        BlockMeta b;
        b.expanded = ReadBe32(info.data() + ipos);
        b.compressed = ReadBe32(info.data() + ipos + 4);
        b.flag_off = ipos + 8;
        b.bflags = ReadBe16(info.data() + ipos + 8);
        ipos += 10;
        if ((b.bflags & 63u) == 4u) {
            has_lz4ak_block = true;
            WriteBe16(info.data() + b.flag_off, static_cast<std::uint16_t>((b.bflags & ~63u) | 2u));
        }
        cur_enc += b.compressed;
        blocks.push_back(b);
    }
    if (cur_enc != file_size) return false;

    std::filesystem::create_directories(dst_path.parent_path(), ec);
    const auto tmp_path = dst_path.parent_path() / (dst_path.filename().string() + ".tmp_transcode");
    {
        std::ofstream out(tmp_path, std::ios::binary | std::ios::trunc);
        if (!out) return false;

        if (!has_lz4ak_block && (flags & 63u) != 4u) {
            in.seekg(0, std::ios::beg);
            std::vector<char> chunk(256u * 1024u);
            while (in) {
                in.read(chunk.data(), static_cast<std::streamsize>(chunk.size()));
                const auto got = in.gcount();
                if (got > 0) out.write(chunk.data(), got);
            }
        } else {
            const std::size_t new_info_end = header_end + info.size();
            const std::size_t new_blocks_start = (flags & 0x200u) ? Align16(new_info_end) : new_info_end;
            const std::uint64_t new_size = static_cast<std::uint64_t>(new_blocks_start + (file_size - old_blocks_start));

            WriteBe64(hdr.data() + fields_pos, new_size);
            WriteBe32(hdr.data() + fields_pos + 8, static_cast<std::uint32_t>(info.size()));
            WriteBe32(hdr.data() + fields_pos + 16, flags & ~63u);

            out.write(reinterpret_cast<const char*>(hdr.data()), static_cast<std::streamsize>(header_end));
            out.write(reinterpret_cast<const char*>(info.data()), static_cast<std::streamsize>(info.size()));
            static constexpr char kZeroPad[16]{};
            if (new_blocks_start > new_info_end) {
                out.write(kZeroPad, static_cast<std::streamsize>(new_blocks_start - new_info_end));
            }

            in.seekg(static_cast<std::streamoff>(old_blocks_start), std::ios::beg);
            std::vector<std::uint8_t> blk;
            for (const auto& b : blocks) {
                blk.resize(b.compressed);
                if (!in.read(reinterpret_cast<char*>(blk.data()), static_cast<std::streamsize>(b.compressed))) {
                    out.close();
                    std::filesystem::remove(tmp_path, ec);
                    return false;
                }
                if ((b.bflags & 63u) == 4u) {
                    if (!TranslateLz4AkBlockInPlace(blk.data(), b.compressed, b.expanded)) {
                        out.close();
                        std::filesystem::remove(tmp_path, ec);
                        return false;
                    }
                }
                out.write(reinterpret_cast<const char*>(blk.data()), static_cast<std::streamsize>(b.compressed));
            }
        }
        if (!out.good()) {
            out.close();
            std::filesystem::remove(tmp_path, ec);
            return false;
        }
    }

    std::filesystem::rename(tmp_path, dst_path, ec);
    if (ec) {
        std::filesystem::remove(tmp_path, ec);
        return std::filesystem::is_regular_file(dst_path, ec);
    }
    return true;
}

}  // namespace unityfs_lz4ak

}  // namespace ark::engine::custom_map
