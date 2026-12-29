#include "map_config.h"

#include "custom_map_util.h"
#include "../json_helpers.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <stdexcept>
#include <string_view>

namespace ark::engine::custom_map {
namespace {

using ark::json::BoolField;
using ark::json::DoubleField;
using ark::json::FloatField;
using ark::json::IntField;
using ark::json::StrArrayField;
using ark::json::StrField;
using ark::json::Vec3Field;

float ClampedFloat(const nlohmann::json& j, std::string_view key, float def, float lo, float hi) {
    return Clamp(FloatField(j, key, def), lo, hi);
}

bool TryReadVec3(const nlohmann::json& j, std::string_view key, std::array<float, 3>& out) {
    const auto it = j.find(key);
    if (it == j.end() || !it->is_array() || it->size() != 3) return false;
    out = Vec3Field(j, key, out);
    return true;
}

bool TryReadClampedVec3(const nlohmann::json& j, std::string_view key, float lo, float hi,
                        std::array<float, 3>& out) {
    if (!TryReadVec3(j, key, out)) return false;
    for (float& c : out) c = Clamp(c, lo, hi);
    return true;
}

int HexNibble(char ch) noexcept {
    if (ch >= '0' && ch <= '9') return ch - '0';
    if (ch >= 'a' && ch <= 'f') return 10 + (ch - 'a');
    if (ch >= 'A' && ch <= 'F') return 10 + (ch - 'A');
    return -1;
}

std::string FormatRgbHex(const std::array<float, 3>& rgb) {
    auto to_u8 = [](float v) -> unsigned int {
        const long n = std::lround(Clamp(v, 0.0f, 1.0f) * 255.0f);
        return static_cast<unsigned int>(Clamp(static_cast<int>(n), 0, 255));
    };
    char buf[16]{};
    std::snprintf(buf, sizeof(buf), "#%02X%02X%02X", to_u8(rgb[0]), to_u8(rgb[1]), to_u8(rgb[2]));
    return std::string(buf);
}

bool TryReadColorHexOrVec3(const nlohmann::json& j, std::string_view key,
                           std::array<float, 3>& out_rgb, std::string& out_hex) {
    const auto it = j.find(key);
    if (it == j.end() || it->is_null()) return false;
    if (it->is_string()) {
        std::string s = it->get<std::string>();
        while (!s.empty() && (s.front() == ' ' || s.front() == '\t')) s.erase(s.begin());
        while (!s.empty() && (s.back() == ' ' || s.back() == '\t')) s.pop_back();
        if (!s.empty() && s.front() == '#') s.erase(s.begin());
        if (s.size() != 6 && s.size() != 8) return false;
        std::array<int, 6> nib{};
        for (std::size_t i = 0; i < 6; ++i) {
            nib[i] = HexNibble(s[i]);
            if (nib[i] < 0) return false;
        }
        const int r = (nib[0] << 4) | nib[1];
        const int g = (nib[2] << 4) | nib[3];
        const int b = (nib[4] << 4) | nib[5];
        out_rgb = {
            static_cast<float>(r) / 255.0f,
            static_cast<float>(g) / 255.0f,
            static_cast<float>(b) / 255.0f,
        };
        out_hex = FormatRgbHex(out_rgb);
        return true;
    }
    if (it->is_array() && (it->size() == 3 || it->size() == 4)) {
        if (!(*it)[0].is_number() || !(*it)[1].is_number() || !(*it)[2].is_number()) return false;
        out_rgb = {
            Clamp((*it)[0].get<float>(), 0.0f, 1.0f),
            Clamp((*it)[1].get<float>(), 0.0f, 1.0f),
            Clamp((*it)[2].get<float>(), 0.0f, 1.0f),
        };
        out_hex = FormatRgbHex(out_rgb);
        return true;
    }
    return false;
}

bool TryReadVec2(const nlohmann::json& j, std::string_view key, float lo, float hi,
                 std::array<float, 2>& out) {
    const auto it = j.find(key);
    if (it == j.end() || !it->is_array() || it->size() != 2) return false;
    if ((*it)[0].is_number()) out[0] = Clamp((*it)[0].get<float>(), lo, hi);
    if ((*it)[1].is_number()) out[1] = Clamp((*it)[1].get<float>(), lo, hi);
    return true;
}

bool TryReadInt2(const nlohmann::json& j, std::string_view key, std::array<std::int32_t, 2>& out) {
    const auto it = j.find(key);
    if (it == j.end() || !it->is_array() || it->size() < 2) return false;
    if (!(*it)[0].is_number_integer() || !(*it)[1].is_number_integer()) return false;
    out = {(*it)[0].get<std::int32_t>(), (*it)[1].get<std::int32_t>()};
    return true;
}

bool TryReadNumberOrBool(const nlohmann::json& j, std::string_view key, double& out) {
    const auto it = j.find(key);
    if (it == j.end()) return false;
    if (it->is_number()) {
        out = it->get<double>();
        return true;
    }
    if (it->is_boolean()) {
        out = it->get<bool>() ? 1.0 : 0.0;
        return true;
    }
    return false;
}

void ReadTileCoords(const nlohmann::json& j, std::string_view key,
                    std::set<std::pair<std::int32_t, std::int32_t>>& out) {
    const auto it = j.find(key);
    if (it == j.end() || !it->is_array()) return;
    for (const auto& item : *it) {
        if (item.is_array() && item.size() == 2 && item[0].is_number_integer() && item[1].is_number_integer()) {
            out.emplace(item[0].get<std::int32_t>(), item[1].get<std::int32_t>());
        } else if (item.is_object() && item.contains("row") && item.contains("col")) {
            out.emplace(IntField(item, "row"), IntField(item, "col"));
        }
    }
}

void ReadLightSpec(const nlohmann::json& j, CustomLightSpec& spec) {
    if (!j.is_object()) return;
    TryReadVec3(j, "euler_deg", spec.euler_deg);
    TryReadVec3(j, "color", spec.color);
    spec.intensity = ClampedFloat(j, "intensity", spec.intensity, 0.0f, 10.0f);
    spec.cast_shadows = BoolField(j, "cast_shadows", spec.cast_shadows);
    spec.shadow_strength = ClampedFloat(j, "shadow_strength", spec.shadow_strength, 0.0f, 1.0f);
}

void ParseLightingAmbient(const nlohmann::json& j, AtmosphereSpec& a) {
    if (!j.is_object()) return;
    std::array<float, 3> v{};
    if (TryReadClampedVec3(j, "sky", 0.0f, 2.5f, v)) a.ambient_sky = v;
    if (TryReadClampedVec3(j, "equator", 0.0f, 2.5f, v)) a.ambient_equator = v;
    if (TryReadClampedVec3(j, "ground", 0.0f, 2.5f, v)) a.ambient_ground = v;
}

void ParseLightingFog(const nlohmann::json& j, AtmosphereSpec& a) {
    if (!j.is_object()) return;
    if (const auto it = j.find("enabled"); it != j.end() && it->is_boolean()) {
        a.fog_enabled = it->get<bool>();
    }
    std::array<float, 3> v{};
    if (TryReadClampedVec3(j, "color", 0.0f, 2.5f, v)) a.fog_color = v;
    if (const auto it = j.find("density"); it != j.end() && it->is_number()) {
        a.fog_density = Clamp(it->get<float>(), 0.0f, 1.0f);
    }
}

void ParseLocalLightsArray(const nlohmann::json& arr, std::vector<LocalLightSpec>& out) {
    if (!arr.is_array()) return;
    for (const auto& item : arr) {
        if (!item.is_object()) continue;
        LocalLightSpec l;
        if (const auto it = item.find("type"); it != item.end()) {
            if (it->is_number_integer()) {
                l.type = it->get<std::int32_t>();
            } else if (it->is_string()) {
                const std::string t = ToLowerAscii(it->get_ref<const std::string&>());
                if (t == "spot") l.type = 0;
                else if (t == "point") l.type = 2;
                else if (t == "area") l.type = 3;
            }
        }
        TryReadVec3(item, "pos", l.pos);
        TryReadVec3(item, "color", l.color);
        TryReadVec3(item, "right", l.right);
        TryReadVec3(item, "up", l.up);
        TryReadVec3(item, "forward", l.forward);
        l.intensity = ClampedFloat(item, "intensity", l.intensity, 0.0f, 50.0f);
        l.range = ClampedFloat(item, "range", l.range, 0.1f, 500.0f);
        TryReadVec2(item, "area_size", 0.02f, 100.0f, l.area_size);
        l.spot_angle = ClampedFloat(item, "spot_angle", l.spot_angle, 1.0f, 179.0f);
        out.push_back(l);
    }
}

void ParseSurfaceObj(const nlohmann::json& j, SurfaceSpec& spec) {
    if (!j.is_object()) return;
    spec.texture_path = StrField(j, "texture_path", spec.texture_path);
    spec.normal_path = StrField(j, "normal_path", spec.normal_path);
    spec.metallic_path = StrField(j, "metallic_path", spec.metallic_path);
    spec.emission_path = StrField(j, "emission_path", spec.emission_path);
    spec.dissolve_path = StrField(j, "dissolve_path", spec.dissolve_path);
    spec.bundle_path = StrField(j, "bundle_path", spec.bundle_path);
    spec.asset_name = StrField(j, "asset_name", spec.asset_name);
    if (j.contains("dep_bundles")) {
        auto deps = StrArrayField(j, "dep_bundles");
        spec.dep_bundles.insert(spec.dep_bundles.end(), deps.begin(), deps.end());
    }
    spec.shader_name = StrField(j, "shader_name", spec.shader_name);

    std::array<float, 3> rgb{1.0f, 1.0f, 1.0f};
    if (TryReadClampedVec3(j, "tint", 0.0f, 2.0f, rgb)) {
        spec.tint = rgb;
    }
    if (const auto it = j.find("color_overrides"); it != j.end() && it->is_object()) {
        for (const auto& [k, v] : it->items()) {
            if (k.empty() || !v.is_array() || (v.size() != 3 && v.size() != 4)) continue;
            std::array<float, 4> col{1.0f, 1.0f, 1.0f, 1.0f};
            bool ok = true;
            for (std::size_t i = 0; i < v.size(); ++i) {
                if (!v[i].is_number()) { ok = false; break; }
                col[i] = Clamp(v[i].get<float>(), 0.0f, 8.0f);
            }
            if (ok) spec.color_overrides[k] = col;
        }
    }
    if (const auto it = j.find("float_overrides"); it != j.end() && it->is_object()) {
        for (const auto& [k, v] : it->items()) {
            if (!k.empty() && v.is_number()) {
                spec.float_overrides[k] = Clamp(v.get<float>(), -1000.0f, 1000.0f);
            }
        }
    }
    if (const auto it = j.find("blend_mode"); it != j.end() && it->is_string()) {
        const auto& bm = it->get_ref<const std::string&>();
        if (bm == "cutout" || bm == "alpha_test") spec.blend_mode = BlendMode::Cutout;
        else if (bm == "transparent" || bm == "fade") spec.blend_mode = BlendMode::Transparent;
        else spec.blend_mode = BlendMode::Opaque;
    }
    if (const auto it = j.find("render_queue"); it != j.end() && it->is_number_integer()) {
        const auto rq = it->get<std::int32_t>();
        if (rq >= 0 && rq <= 5000) spec.render_queue = rq;
    }
    TryReadVec2(j, "uv_scale", -100.0f, 100.0f, spec.uv_scale);
    TryReadVec2(j, "uv_offset", -100.0f, 100.0f, spec.uv_offset);
    spec.alpha = ClampedFloat(j, "alpha", spec.alpha, 0.0f, 1.0f);
    spec.alpha_cutoff = ClampedFloat(j, "alpha_cutoff", spec.alpha_cutoff, 0.01f, 0.99f);
    spec.bump_scale = ClampedFloat(j, "bump_scale", spec.bump_scale, 0.0f, 3.0f);
    spec.glossiness = ClampedFloat(j, "glossiness", spec.glossiness, 0.0f, 1.0f);
    spec.metallic = ClampedFloat(j, "metallic", spec.metallic, 0.0f, 1.0f);
    spec.wave_scale = ClampedFloat(j, "wave_scale", spec.wave_scale, 0.0f, 2.0f);
    spec.dissolve = ClampedFloat(j, "dissolve", spec.dissolve, 0.0f, 1.0f);
    spec.allow_null_main_tex = BoolField(j, "allow_null_main_tex", spec.allow_null_main_tex);
    std::array<float, 3> ec{0.0f, 0.0f, 0.0f};
    if (TryReadClampedVec3(j, "emission_color", 0.0f, 4.0f, ec)) {
        spec.emission_color = ec;
    }
}

void ReadSurfaceSpec(const nlohmann::json& parent, std::string_view key, SurfaceSpec& spec) {
    const auto it = parent.find(key);
    if (it != parent.end() && it->is_object()) {
        ParseSurfaceObj(*it, spec);
    }
}

WaterLayerSpec ParseWaterLayerSpec(const nlohmann::json& j) {
    WaterLayerSpec w;
    if (!j.is_object()) return w;
    w.name = StrField(j, "name");
    w.mode = StrField(j, "mode", w.mode);
    for (const auto& k : StrArrayField(j, "tile_keys")) {
        w.tile_keys.insert(k);
    }
    if (const auto it = j.find("surface_z"); it != j.end() && it->is_number()) {
        w.surface_z = Clamp(it->get<float>(), -2.0f, 4.0f);
    }
    if (const auto it = j.find("basin_depth"); it != j.end() && it->is_number()) {
        w.basin_depth = Clamp(it->get<float>(), 0.1f, 4.0f);
    }
    if (const auto it = j.find("region_xy"); it != j.end() && it->is_array() && it->size() == 4) {
        std::array<float, 4> r{-8.0f, -6.0f, 8.0f, 6.0f};
        for (std::size_t i = 0; i < 4; ++i) {
            if ((*it)[i].is_number()) r[i] = (*it)[i].get<float>();
        }
        w.region_xy = r;
    }
    ReadSurfaceSpec(j, "surface", w.surface);
    ReadSurfaceSpec(j, "basin", w.basin);
    w.attach_water_effect = BoolField(j, "attach_water_effect", w.attach_water_effect);
    w.is_planar_mirror = BoolField(j, "is_planar_mirror", w.is_planar_mirror);
    w.spine_intersect = BoolField(j, "spine_intersect", w.spine_intersect);
    if (const auto m = StrField(j, "spine_intersect_mode"); m == "water" || m == "clip") {
        w.spine_intersect_mode = m;
    }
    if (const auto s = StrField(j, "spine_intersect_scope"); s == "global" || s == "tiles") {
        w.spine_intersect_scope = s;
    }
    if (const auto it = j.find("spine_tint_color"); it != j.end() && it->is_array() && it->size() == 4) {
        for (std::size_t i = 0; i < 4; ++i) {
            if ((*it)[i].is_number()) w.spine_tint_color[i] = Clamp((*it)[i].get<float>(), 0.0f, 2.0f);
        }
    }
    w.spine_height_tweak = ClampedFloat(j, "spine_height_tweak", w.spine_height_tweak, 0.05f, 16.0f);
    w.spine_height_offset = ClampedFloat(j, "spine_height_offset", w.spine_height_offset, -2.0f, 2.0f);
    w.distort_enable = BoolField(j, "distort_enable", w.distort_enable);
    w.dynamic_tide = BoolField(j, "dynamic_tide", w.dynamic_tide);
    w.invisible_surface = BoolField(j, "invisible_surface", w.invisible_surface);
    return w;
}

std::optional<TileMeshSpec> ParseTileMeshObj(const nlohmann::json& j) {
    if (!j.is_object()) return std::nullopt;
    TileMeshSpec spec;
    spec.mesh_path = StrField(j, "mesh_path");
    spec.bundle_path = StrField(j, "bundle_path");
    spec.asset_name = StrField(j, "asset_name");
    if (spec.mesh_path.empty() && spec.bundle_path.empty()) return std::nullopt;

    ParseSurfaceObj(j, spec.material);
    ReadSurfaceSpec(j, "material", spec.material);
    spec.xy_fit = ClampedFloat(j, "xy_fit", spec.xy_fit, 0.0f, 2.0f);
    spec.z_scale = ClampedFloat(j, "z_scale", spec.z_scale, 0.05f, 4.0f);
    spec.z_offset = ClampedFloat(j, "z_offset", spec.z_offset, -2.0f, 2.0f);
    spec.fit_to_tile_height = BoolField(j, "fit_to_tile_height", spec.fit_to_tile_height);
    spec.cast_shadows = BoolField(j, "cast_shadows", spec.cast_shadows);
    spec.keep_base_plateau = BoolField(j, "keep_base_plateau", spec.keep_base_plateau);
    return spec;
}

std::optional<TileMeshSpec> ParseTileMeshSpec(const nlohmann::json& parent, std::string_view key) {
    const auto it = parent.find(key);
    if (it == parent.end() || !it->is_object()) return std::nullopt;
    return ParseTileMeshObj(*it);
}

std::optional<DecalSpec> ParseDecalObj(const nlohmann::json& j) {
    if (!j.is_object()) return std::nullopt;
    DecalSpec d;
    d.material.blend_mode = BlendMode::Cutout;
    ParseSurfaceObj(j, d.material);
    ReadSurfaceSpec(j, "material", d.material);
    if (!d.material.HasSource()) return std::nullopt;
    if (const auto it = j.find("size"); it != j.end()) {
        if (it->is_number()) {
            const float s = Clamp(it->get<float>(), 0.05f, 4.0f);
            d.size = {s, s};
        } else {
            TryReadVec2(j, "size", 0.05f, 4.0f, d.size);
        }
    }
    d.z_offset = ClampedFloat(j, "z_offset", d.z_offset, -1.0f, 1.0f);
    d.rotation_deg = FloatField(j, "rotation_deg", d.rotation_deg);
    d.use_world_pos = BoolField(j, "use_world_pos", d.use_world_pos);
    d.row = IntField(j, "row", d.row);
    d.col = IntField(j, "col", d.col);
    if (const auto it = j.find("offset"); it != j.end() && it->is_array() && it->size() >= 2) {
        if ((*it)[0].is_number()) d.offset[0] = (*it)[0].get<float>();
        if ((*it)[1].is_number()) d.offset[1] = (*it)[1].get<float>();
    }
    return d;
}

TileStyleRule ParseTileStyleRule(const nlohmann::json& j) {
    TileStyleRule r;
    if (!j.is_object()) return r;
    if (const auto it = j.find("surface"); it != j.end() && it->is_object()) {
        SurfaceSpec s;
        ParseSurfaceObj(*it, s);
        if (s.HasSource() || s.tint.has_value() || s.blend_mode != BlendMode::Opaque) {
            r.surface = std::move(s);
        }
    }
    if (const auto it = j.find("surface_variants"); it != j.end() && it->is_array()) {
        for (const auto& item : *it) {
            if (!item.is_object()) continue;
            SurfaceSpec s;
            ParseSurfaceObj(item, s);
            if (s.HasSource()) r.surface_variants.push_back(std::move(s));
        }
    }
    r.mesh = ParseTileMeshSpec(j, "mesh");
    if (const auto it = j.find("mesh_variants"); it != j.end() && it->is_array()) {
        for (const auto& item : *it) {
            if (auto m = ParseTileMeshObj(item)) r.mesh_variants.push_back(std::move(*m));
        }
    }
    r.overlay_mesh = ParseTileMeshSpec(j, "overlay_mesh");
    if (const auto it = j.find("overlay_mesh_variants"); it != j.end() && it->is_array()) {
        for (const auto& item : *it) {
            if (auto m = ParseTileMeshObj(item)) r.overlay_mesh_variants.push_back(std::move(*m));
        }
    }
    if (const auto it = j.find("decal"); it != j.end() && it->is_object()) {
        r.decal = ParseDecalObj(*it);
    }
    r.hide_base_surface = BoolField(j, "hide_base_surface", r.hide_base_surface);
    r.hide_base_cell = BoolField(j, "hide_base_cell", r.hide_base_cell);
    r.skip_outer_skirt = BoolField(j, "skip_outer_skirt", r.skip_outer_skirt);
    r.world_uv = BoolField(j, "world_uv", r.world_uv);
    r.surface_z_offset = ClampedFloat(j, "surface_z_offset", r.surface_z_offset, -2.0f, 3.0f);
    r.rotation_deg = FloatField(j, "rotation_deg", r.rotation_deg);
    return r;
}

std::uint8_t ParseSideString(std::string_view s) noexcept {
    if (s == "N" || s == "n" || s == "north") return 1u << 0;
    if (s == "E" || s == "e" || s == "east") return 1u << 1;
    if (s == "S" || s == "s" || s == "south") return 1u << 2;
    if (s == "W" || s == "w" || s == "west") return 1u << 3;
    return 0u;
}

std::uint8_t ParseSidesMask(const nlohmann::json& j, std::string_view key, std::uint8_t def_mask) {
    const auto it = j.find(key);
    if (it == j.end() || !it->is_array()) return def_mask;
    std::uint8_t mask = 0;
    for (const auto& s : *it) {
        if (s.is_string()) mask |= ParseSideString(s.get_ref<const std::string&>());
    }
    return mask;
}

void ReadScaleField(const nlohmann::json& j, float lo, float hi, std::array<float, 3>& out) {
    const auto it = j.find("scale");
    if (it == j.end()) return;
    if (it->is_number()) {
        const float s = Clamp(it->get<float>(), lo, hi);
        out = {s, s, s};
    } else {
        TryReadVec3(j, "scale", out);
    }
}

EdgeTrimSpec ParseEdgeTrimSpec(const nlohmann::json& j) {
    EdgeTrimSpec e;
    e.name = StrField(j, "name");
    e.mesh_path = StrField(j, "mesh_path");
    e.bundle_path = StrField(j, "bundle_path");
    e.asset_name = StrField(j, "asset_name");
    e.corner_mesh_path = StrField(j, "corner_mesh_path");
    e.corner_scale = ClampedFloat(j, "corner_scale", e.corner_scale, 0.1f, 4.0f);

    ParseSurfaceObj(j, e.material);
    ReadSurfaceSpec(j, "material", e.material);

    const std::string m = StrField(j, "match");
    if (m == "explicit") e.match = EdgeMatchRule::ExplicitOnly;
    else if (m == "highland_void") e.match = EdgeMatchRule::HighlandVoid;
    else if (m == "highland_drop") e.match = EdgeMatchRule::HighlandDrop;
    else if (m == "highland_outer") e.match = EdgeMatchRule::HighlandOuter;
    else if (m == "lowland_void") e.match = EdgeMatchRule::LowlandVoid;
    else if (m == "lowland_pit") e.match = EdgeMatchRule::LowlandPit;
    else if (m == "arena_outer") e.match = EdgeMatchRule::ArenaOuter;
    else if (m == "transparent_outer") e.match = EdgeMatchRule::TransparentOuter;
    else if (m == "playable_outer") e.match = EdgeMatchRule::PlayableOuter;

    const std::string a = StrField(j, "align");
    if (a == "base_at_lowland") e.align = EdgeAlignMode::BaseAtLowland;
    else if (a == "top_below_surface") e.align = EdgeAlignMode::TopBelowSurface;

    const std::string ax = StrField(j, "length_axis");
    if (ax == "x" || ax == "X") e.length_axis = 1;
    else if (ax == "y" || ax == "Y") e.length_axis = 2;

    e.length_fit = ClampedFloat(j, "length_fit", e.length_fit, 0.0f, 4.0f);
    e.thickness_scale = ClampedFloat(j, "thickness_scale", e.thickness_scale, 0.1f, 4.0f);
    e.z_scale = ClampedFloat(j, "z_scale", e.z_scale, 0.1f, 4.0f);
    e.outward_offset = ClampedFloat(j, "outward_offset", e.outward_offset, -0.5f, 1.5f);
    e.z_offset = ClampedFloat(j, "z_offset", e.z_offset, -2.0f, 2.0f);
    e.yaw_offset_deg = FloatField(j, "yaw_offset_deg", e.yaw_offset_deg);
    e.cast_shadows = BoolField(j, "cast_shadows", e.cast_shadows);
    e.receive_shadows = BoolField(j, "receive_shadows", e.receive_shadows);
    e.allowed_sides = ParseSidesMask(j, "sides", e.allowed_sides);

    for (const auto& k : StrArrayField(j, "only_tile_keys")) e.only_tile_keys.insert(k);
    for (const auto& k : StrArrayField(j, "exclude_tile_keys")) e.exclude_tile_keys.insert(k);
    ReadTileCoords(j, "exclude_cells", e.exclude_cells);

    if (const auto it = j.find("segments"); it != j.end() && it->is_array()) {
        for (const auto& seg : *it) {
            if (!seg.is_object() || !seg.contains("row") || !seg.contains("col")) continue;
            if (!seg["row"].is_number_integer() || !seg["col"].is_number_integer()) continue;
            EdgeSegmentRef ref;
            ref.row = seg["row"].get<std::int32_t>();
            ref.col = seg["col"].get<std::int32_t>();
            if (const auto sit = seg.find("side"); sit != seg.end() && sit->is_string()) {
                ref.side_mask = ParseSideString(sit->get_ref<const std::string&>());
            } else {
                ref.side_mask = ParseSidesMask(seg, "sides", 0u);
            }
            if (ref.side_mask != 0) e.segments.push_back(ref);
        }
    }
    return e;
}

PropAlignMode ParsePropAlignMode(const nlohmann::json& j, PropAlignMode def_val) {
    const std::string a = StrField(j, "align");
    if (a == "top_below_surface") return PropAlignMode::TopBelowSurface;
    if (a == "raw_origin") return PropAlignMode::RawOrigin;
    if (a == "base_on_surface") return PropAlignMode::BaseOnSurface;
    return def_val;
}

UnderSupportSpec ParseUnderSupportSpec(const nlohmann::json& j) {
    UnderSupportSpec u;
    u.name = StrField(j, "name");
    u.mesh_path = StrField(j, "mesh_path");
    u.mesh_variants = StrArrayField(j, "mesh_variants");
    ParseSurfaceObj(j, u.material);
    ReadSurfaceSpec(j, "material", u.material);
    u.stride_x = (std::max)(1, IntField(j, "stride_x", u.stride_x));
    u.stride_y = (std::max)(1, IntField(j, "stride_y", u.stride_y));
    u.z_offset = ClampedFloat(j, "z_offset", u.z_offset, -4.0f, 8.0f);
    ReadScaleField(j, 0.05f, 10.0f, u.scale);
    u.only_highland = BoolField(j, "only_highland", u.only_highland);
    u.random_yaw = BoolField(j, "random_yaw", u.random_yaw);
    u.yaw_deg = FloatField(j, "yaw_deg", u.yaw_deg);
    u.cast_shadows = BoolField(j, "cast_shadows", u.cast_shadows);
    u.receive_shadows = BoolField(j, "receive_shadows", u.receive_shadows);
    return u;
}

BackdropRingSpec ParseBackdropRingSpec(const nlohmann::json& j) {
    BackdropRingSpec b;
    b.name = StrField(j, "name");
    b.mesh_path = StrField(j, "mesh_path");
    b.mesh_variants = StrArrayField(j, "mesh_variants");
    ParseSurfaceObj(j, b.material);
    ReadSurfaceSpec(j, "material", b.material);
    b.align = ParsePropAlignMode(j, PropAlignMode::TopBelowSurface);
    b.sides = ParseSidesMask(j, "sides", b.sides);
    b.distance = ClampedFloat(j, "distance", b.distance, 0.2f, 20.0f);
    b.spacing = ClampedFloat(j, "spacing", b.spacing, 0.8f, 20.0f);
    b.z_level = ClampedFloat(j, "z_level", b.z_level, -10.0f, 15.0f);
    b.z_jitter = ClampedFloat(j, "z_jitter", b.z_jitter, 0.0f, 4.0f);
    b.yaw_offset_deg = FloatField(j, "yaw_offset_deg", b.yaw_offset_deg);
    b.face_inward = BoolField(j, "face_inward", b.face_inward);
    ReadScaleField(j, 0.05f, 10.0f, b.scale);
    b.cast_shadows = BoolField(j, "cast_shadows", b.cast_shadows);
    b.receive_shadows = BoolField(j, "receive_shadows", b.receive_shadows);
    return b;
}

PropPlacementSpec ParsePropSpec(const nlohmann::json& j) {
    PropPlacementSpec p;
    p.name = StrField(j, "name");
    p.mesh_path = StrField(j, "mesh_path");
    p.bundle_path = StrField(j, "bundle_path");
    p.asset_name = StrField(j, "asset_name");
    p.align = ParsePropAlignMode(j, PropAlignMode::BaseOnSurface);

    ParseSurfaceObj(j, p.material);
    ReadSurfaceSpec(j, "material", p.material);
    p.row = IntField(j, "row", p.row);
    p.col = IntField(j, "col", p.col);
    p.use_world_pos = BoolField(j, "use_world_pos", p.use_world_pos);
    TryReadVec3(j, "offset", p.offset);
    TryReadVec3(j, "rotation_deg", p.rotation_deg);
    ReadScaleField(j, 0.01f, 20.0f, p.scale);
    p.fit_xy = ClampedFloat(j, "fit_xy", p.fit_xy, 0.0f, 10.0f);
    p.cast_shadows = BoolField(j, "cast_shadows", p.cast_shadows);
    p.receive_shadows = BoolField(j, "receive_shadows", p.receive_shadows);
    return p;
}

CameraComponentType ParseCameraType(std::string_view raw) noexcept {
    const std::string s = ToLowerAscii(raw);
    if (s == "draggable") return CameraComponentType::Draggable;
    if (s == "scripted_move") return CameraComponentType::ScriptedMove;
    return CameraComponentType::None;
}

CameraViewMode ParseCameraViewMode(std::string_view raw) noexcept {
    const std::string s = ToLowerAscii(raw);
    if (s == "default") return CameraViewMode::Default;
    if (s == "medium") return CameraViewMode::Medium;
    if (s == "max") return CameraViewMode::Max;
    if (s == "ultimate") return CameraViewMode::Ultimate;
    if (s == "up") return CameraViewMode::Up;
    if (s == "custom") return CameraViewMode::Custom;
    return CameraViewMode::Auto;
}

VisionMode ParseVisionMode(std::string_view raw) noexcept {
    const std::string s = ToLowerAscii(raw);
    if (s == "night") return VisionMode::Night;
    if (s == "pollute") return VisionMode::Pollute;
    if (s == "fog") return VisionMode::Fog;
    if (s == "sight") return VisionMode::Sight;
    if (s == "night+pollute") return VisionMode::NightAndPollute;
    return VisionMode::None;
}

std::int32_t ParseBuildableStr(const nlohmann::json& v, std::int32_t fallback = 0) noexcept {
    if (v.is_number_integer()) return v.get<std::int32_t>();
    if (!v.is_string()) return fallback;
    const std::string s = ToLowerAscii(v.get_ref<const std::string&>());
    if (s == "none") return 0;
    if (s == "melee") return 1;
    if (s == "ranged") return 2;
    if (s == "all") return 3;
    return fallback;
}

std::int32_t ParseHeightTypeStr(const nlohmann::json& v, std::int32_t fallback = 0) noexcept {
    if (v.is_number_integer()) return v.get<std::int32_t>();
    if (!v.is_string()) return fallback;
    return (ToLowerAscii(v.get_ref<const std::string&>()) == "highland") ? 1 : 0;
}

OccupantMode ParseOccupantMode(std::string_view raw, OccupantMode fallback) noexcept {
    const std::string s = ToLowerAscii(raw);
    if (s == "keep") return OccupantMode::Keep;
    if (s == "force_withdraw") return OccupantMode::ForceWithdraw;
    if (s == "kill") return OccupantMode::Kill;
    if (s == "none") return OccupantMode::None;
    return fallback;
}

std::uint32_t ParseEnemyLevelToken(std::string_view raw) {
    while (!raw.empty() &&
           (raw.front() == ' ' || raw.front() == '\t' || raw.front() == '\r' || raw.front() == '\n')) {
        raw.remove_prefix(1);
    }
    while (!raw.empty() &&
           (raw.back() == ' ' || raw.back() == '\t' || raw.back() == '\r' || raw.back() == '\n')) {
        raw.remove_suffix(1);
    }
    if (raw.empty()) return 0u;
    const std::string s = ToLowerAscii(raw);
    if (s == "normal") return 1u << 0;
    if (s == "elite") return 1u << 1;
    if (s == "boss") return 1u << 2;
    if (s == "elite_and_normal" || s == "normal_and_elite") return (1u << 0) | (1u << 1);
    if (s == "elite_and_boss" || s == "boss_and_elite") return (1u << 1) | (1u << 2);
    if (s == "all") return (1u << 0) | (1u << 1) | (1u << 2);
    return 0u;
}

std::uint32_t ParseEnemyLevelMaskString(std::string_view raw) {
    std::uint32_t mask = 0u;
    std::size_t pos = 0;
    while (pos < raw.size()) {
        const std::size_t sep = raw.find_first_of("|,+", pos);
        const std::size_t end = (sep == std::string_view::npos) ? raw.size() : sep;
        mask |= ParseEnemyLevelToken(raw.substr(pos, end - pos));
        if (sep == std::string_view::npos) break;
        pos = sep + 1;
    }
    return mask;
}

std::uint32_t ParseEnemyLevelMask(const nlohmann::json& v) {
    if (v.is_number_integer()) {
        const auto iv = v.get<std::int64_t>();
        if (iv <= 0) return 0u;
        return static_cast<std::uint32_t>(iv) & 0x7u;
    }
    if (v.is_string()) {
        return ParseEnemyLevelMaskString(v.get_ref<const std::string&>());
    }
    if (v.is_array()) {
        std::uint32_t mask = 0u;
        for (const auto& item : v) {
            if (item.is_string()) {
                mask |= ParseEnemyLevelMaskString(item.get_ref<const std::string&>());
            } else if (item.is_number_integer()) {
                const auto iv = item.get<std::int64_t>();
                if (iv > 0) mask |= static_cast<std::uint32_t>(iv) & 0x7u;
            }
        }
        return mask;
    }
    return 0u;
}

RegionSpec ParseRegionSpec(const nlohmann::json& j) {
    RegionSpec reg;
    if (!j.is_object()) return reg;
    auto read_rects = [](const nlohmann::json& src, std::string_view key,
                         std::vector<std::array<std::int32_t, 4>>& out) {
        const auto it = src.find(key);
        if (it == src.end() || !it->is_array()) return;
        for (const auto& item : *it) {
            if (item.is_array() && item.size() == 4 &&
                item[0].is_number_integer() && item[1].is_number_integer() &&
                item[2].is_number_integer() && item[3].is_number_integer()) {
                out.push_back({item[0].get<std::int32_t>(), item[1].get<std::int32_t>(),
                               item[2].get<std::int32_t>(), item[3].get<std::int32_t>()});
            }
        }
    };
    auto read_tiles = [](const nlohmann::json& src, std::string_view key,
                         std::vector<std::pair<std::int32_t, std::int32_t>>& out) {
        const auto it = src.find(key);
        if (it == src.end() || !it->is_array()) return;
        for (const auto& item : *it) {
            if (item.is_array() && item.size() >= 2 &&
                item[0].is_number_integer() && item[1].is_number_integer()) {
                out.emplace_back(item[0].get<std::int32_t>(), item[1].get<std::int32_t>());
            }
        }
    };
    read_rects(j, "rects", reg.rects);
    read_tiles(j, "tiles", reg.tiles);
    read_rects(j, "exclude_rects", reg.exclude_rects);
    read_tiles(j, "exclude_tiles", reg.exclude_tiles);
    reg.tags = StrArrayField(j, "tags");
    return reg;
}

VisualLayerSpec ParseVisualLayerSpec(const nlohmann::json& j) {
    VisualLayerSpec vl;
    if (!j.is_object()) return vl;
    vl.name = StrField(j, "name");
    vl.initial_visible = BoolField(j, "initial_visible", vl.initial_visible);
    if (const auto it = j.find("props"); it != j.end() && it->is_array()) {
        for (const auto& item : *it) {
            if (!item.is_object()) continue;
            auto p = ParsePropSpec(item);
            if (!p.mesh_path.empty() || !p.bundle_path.empty()) {
                vl.props.push_back(std::move(p));
            }
        }
    }
    if (const auto it = j.find("tile_overrides"); it != j.end() && it->is_array()) {
        for (const auto& item : *it) {
            if (!item.is_object() || !item.contains("row") || !item.contains("col")) continue;
            if (!item["row"].is_number_integer() || !item["col"].is_number_integer()) continue;
            CellStyleOverride ov;
            ov.row = item["row"].get<std::int32_t>();
            ov.col = item["col"].get<std::int32_t>();
            ov.style = ParseTileStyleRule(item);
            vl.tile_overrides.push_back(std::move(ov));
        }
    }
    return vl;
}

TriggerKind ParseTriggerKind(std::string_view raw) noexcept {
    const std::string s = ToLowerAscii(raw);
    if (s == "battle_start") return TriggerKind::BattleStart;
    if (s == "time") return TriggerKind::Time;
    if (s == "periodic") return TriggerKind::Periodic;
    if (s == "wave_start") return TriggerKind::WaveStart;
    if (s == "wave_clear") return TriggerKind::WaveClear;
    if (s == "unit_hp_below") return TriggerKind::UnitHpBelow;
    if (s == "unit_phase_change") return TriggerKind::UnitPhaseChange;
    if (s == "unit_dead") return TriggerKind::UnitDead;
    if (s == "var_changed") return TriggerKind::VarChanged;
    if (s == "custom_event") return TriggerKind::CustomEvent;
    return TriggerKind::BattleStart;
}

CondOp ParseCondOp(std::string_view raw) noexcept {
    const std::string s = ToLowerAscii(raw);
    if (s == "ne") return CondOp::Ne;
    if (s == "gt") return CondOp::Gt;
    if (s == "gte") return CondOp::Gte;
    if (s == "lt") return CondOp::Lt;
    if (s == "lte") return CondOp::Lte;
    return CondOp::Eq;
}

bool ParseActionKind(std::string_view raw, ActionKind& out) noexcept {
    const std::string s = ToLowerAscii(raw);
    if (s == "tile.set_state") { out = ActionKind::TileSetState; return true; }
    if (s == "tile.set_tile_type") { out = ActionKind::TileSetTileType; return true; }
    if (s == "visual_layer.set_active") { out = ActionKind::VisualLayerSetActive; return true; }
    if (s == "camera.move") { out = ActionKind::CameraMove; return true; }
    if (s == "camera.shake") { out = ActionKind::CameraShake; return true; }
    if (s == "units.clear") { out = ActionKind::UnitsClear; return true; }
    if (s == "waves.trigger_branch") { out = ActionKind::WavesTriggerBranch; return true; }
    if (s == "waves.skip_wave") { out = ActionKind::WavesSkipWave; return true; }
    if (s == "routes.redirect") { out = ActionKind::RoutesRedirect; return true; }
    if (s == "predefined.activate") { out = ActionKind::PredefinedActivate; return true; }
    if (s == "predefined.withdraw") { out = ActionKind::PredefinedWithdraw; return true; }
    if (s == "audio.play_bgm") { out = ActionKind::AudioPlayBgm; return true; }
    if (s == "audio.play_se") { out = ActionKind::AudioPlaySe; return true; }
    if (s == "lighting.set") { out = ActionKind::LightingSet; return true; }
    if (s == "var.set") { out = ActionKind::VarSet; return true; }
    if (s == "event.emit") { out = ActionKind::EventEmit; return true; }
    return false;
}

DirectorRuleSpec ParseDirectorRule(const nlohmann::json& j, std::size_t idx) {
    DirectorRuleSpec rule;
    rule.id = StrField(j, "id");
    if (rule.id.empty()) rule.id = "rule_" + std::to_string(idx);
    rule.once = BoolField(j, "once", rule.once);

    if (const auto oit = j.find("on"); oit != j.end() && oit->is_object()) {
        const auto& oj = *oit;
        rule.on.kind = ParseTriggerKind(StrField(oj, "event"));
        rule.on.at = DoubleField(oj, "at", rule.on.at);
        rule.on.interval = (std::max)(0.033, DoubleField(oj, "interval", rule.on.interval));
        rule.on.start_delay = (std::max)(0.0, DoubleField(oj, "start_delay", rule.on.start_delay));
        rule.on.max_count = IntField(oj, "max_count", rule.on.max_count);
        rule.on.wave = IntField(oj, "wave", rule.on.wave);
        rule.on.unit = StrField(oj, "unit");
        rule.on.ratio = DoubleField(oj, "ratio", rule.on.ratio);
        rule.on.phase = IntField(oj, "phase", rule.on.phase);
        rule.on.count = (std::max)(1, IntField(oj, "count", rule.on.count));
        rule.on.key = StrField(oj, "key");
        if (TryReadNumberOrBool(oj, "equals", rule.on.equals_val)) {
            rule.on.has_equals = true;
        }
        rule.on.name = StrField(oj, "name");
    }

    if (const auto iit = j.find("if"); iit != j.end() && iit->is_array()) {
        for (const auto& cj : *iit) {
            if (!cj.is_object()) continue;
            const std::string var = StrField(cj, "var");
            if (var.empty()) continue;
            DirectorConditionSpec cond;
            cond.var = var;
            cond.op = ParseCondOp(StrField(cj, "op"));
            TryReadNumberOrBool(cj, "value", cond.value);
            rule.conditions.push_back(std::move(cond));
        }
    }

    if (const auto dit = j.find("do"); dit != j.end() && dit->is_array()) {
        for (const auto& aj : *dit) {
            if (!aj.is_object()) continue;
            DirectorActionSpec act;
            if (!ParseActionKind(StrField(aj, "action"), act.kind)) continue;
            act.delay = (std::max)(0.0, DoubleField(aj, "delay", 0.0));

            if (const auto rit = aj.find("region"); rit != aj.end()) {
                if (rit->is_string()) {
                    act.region_name = rit->get<std::string>();
                } else if (rit->is_object()) {
                    act.has_inline_region = true;
                    act.inline_region = ParseRegionSpec(*rit);
                }
            }
            if (const auto it = aj.find("buildable"); it != aj.end() && !it->is_null()) {
                act.has_buildable = true;
                act.buildable_type = ParseBuildableStr(*it, 0);
            }
            if (const auto it = aj.find("passable"); it != aj.end() && it->is_boolean()) {
                act.has_passable = true;
                act.passable = it->get<bool>();
            }
            act.restore_initial = BoolField(aj, "restore_initial", false);
            if (const auto it = aj.find("visible"); it != aj.end() && it->is_boolean()) {
                act.has_visible = true;
                act.visible = it->get<bool>();
            } else if (const auto ait = aj.find("active"); ait != aj.end() && ait->is_boolean()) {
                act.has_visible = true;
                act.visible = ait->get<bool>();
            }
            if (const auto it = aj.find("transition"); it != aj.end() && it->is_object()) {
                if (ToLowerAscii(StrField(*it, "type")) == "dissolve") {
                    act.transition_kind = TransitionKind::Dissolve;
                }
                act.transition_duration = ClampedFloat(*it, "duration", 0.0f, 0.0f, 30.0f);
            }
            if (const auto it = aj.find("block_input"); it != aj.end() && it->is_boolean()) {
                act.has_block_input = true;
                act.block_input = it->get<bool>();
            }
            if (const auto it = aj.find("occupants"); it != aj.end() && it->is_object()) {
                act.occupants_mode = ParseOccupantMode(StrField(*it, "mode"), OccupantMode::Keep);
                act.respawn_ratio = ClampedFloat(*it, "respawn_ratio", act.respawn_ratio, 0.0f, 1.0f);
            }
            act.exclude_unit_path = StrField(aj, "exclude_unit_path");
            act.exclude_traps = StrArrayField(aj, "exclude_traps");
            act.tile_key = StrField(aj, "tile_key");
            if (const auto it = aj.find("height_type"); it != aj.end() && !it->is_null()) {
                act.has_height_type = true;
                act.height_type = ParseHeightTypeStr(*it, 0);
            }
            if (const auto it = aj.find("blackboard"); it != aj.end()) {
                if (it->is_array()) {
                    for (const auto& bp : *it) {
                        if (!bp.is_object()) continue;
                        const std::string k = StrField(bp, "key");
                        if (k.empty()) continue;
                        if (const auto vs = bp.find("valueStr"); vs != bp.end() && vs->is_string()) {
                            act.tile_blackboard_strings.emplace_back(k, vs->get<std::string>());
                        }
                        if (const auto vf = bp.find("value"); vf != bp.end() && vf->is_number()) {
                            act.tile_blackboard_floats.emplace_back(k, vf->get<float>());
                        }
                    }
                } else if (it->is_object()) {
                    for (const auto& [k, v] : it->items()) {
                        if (k.empty()) continue;
                        if (v.is_number()) act.tile_blackboard_floats.emplace_back(k, v.get<float>());
                        else if (v.is_string()) act.tile_blackboard_strings.emplace_back(k, v.get<std::string>());
                    }
                }
            }
            act.layer_name = StrField(aj, "layer");
            if (TryReadVec3(aj, "offset", act.offset)) act.has_offset = true;
            if (TryReadInt2(aj, "target_grid", act.target_grid)) act.has_target_grid = true;
            act.duration = ClampedFloat(aj, "duration", act.duration, 0.0f, 30.0f);
            act.tween = BoolField(aj, "tween", act.tween);
            act.intensity = ClampedFloat(aj, "intensity", act.intensity, 0.0f, 5.0f);

            auto append_excludes = [&](const nlohmann::json& src) {
                for (const auto& u : StrArrayField(src, "exclude_units")) {
                    act.exclude_units.push_back(u);
                }
            };
            if (const auto it = aj.find("characters"); it != aj.end() && it->is_object()) {
                act.characters_mode = ParseOccupantMode(StrField(*it, "mode"), OccupantMode::None);
                act.respawn_ratio = ClampedFloat(*it, "respawn_ratio", act.respawn_ratio, 0.0f, 1.0f);
                append_excludes(*it);
            }
            append_excludes(aj);
            if (const auto it = aj.find("enemies"); it != aj.end() && it->is_object()) {
                act.enemies_mode = ParseOccupantMode(StrField(*it, "mode"), OccupantMode::None);
                append_excludes(*it);
                if (const auto lm = it->find("level_mask"); lm != it->end() && !lm->is_null()) {
                    act.enemy_level_mask = ParseEnemyLevelMask(*lm);
                }
                if (const auto lm = it->find("enemy_level_mask"); lm != it->end() && !lm->is_null()) {
                    act.enemy_level_mask = ParseEnemyLevelMask(*lm);
                }
            }
            if (const auto lm = aj.find("enemy_level_mask"); lm != aj.end() && !lm->is_null()) {
                act.enemy_level_mask = ParseEnemyLevelMask(*lm);
            }
            act.branch = StrField(aj, "branch");
            act.loop = BoolField(aj, "loop", false);
            act.enemy_filter = StrField(aj, "enemy");
            act.action_index = IntField(aj, "action_index", act.action_index);
            act.route_index = IntField(aj, "route_index", act.route_index);
            act.alias = StrField(aj, "alias");
            act.bgm = StrField(aj, "bgm");
            act.signal = StrField(aj, "signal");
            if (const auto it = aj.find("exposure"); it != aj.end() && it->is_number()) {
                act.has_exposure = true;
                act.exposure = Clamp(it->get<float>(), 0.1f, 4.0f);
            }
            if (TryReadVec3(aj, "dir_color", act.dir_color)) act.has_dir_color = true;
            if (const auto it = aj.find("dir_intensity"); it != aj.end() && it->is_number()) {
                act.has_dir_intensity = true;
                act.dir_intensity = Clamp(it->get<float>(), 0.0f, 6.0f);
            }
            if (const auto it = aj.find("ambient_scale"); it != aj.end() && it->is_number()) {
                act.has_ambient_scale = true;
                act.ambient_scale = Clamp(it->get<float>(), 0.0f, 4.0f);
            }
            act.var_key = StrField(aj, "key");
            TryReadNumberOrBool(aj, "value", act.var_value);
            if (const auto it = aj.find("delta"); it != aj.end() && it->is_number()) {
                act.has_delta = true;
                act.var_delta = it->get<double>();
            }
            act.event_name = StrField(aj, "name");
            rule.actions.push_back(std::move(act));
        }
    }
    return rule;
}

}  // namespace

const char* CameraComponentTypeName(CameraComponentType t) noexcept {
    switch (t) {
        case CameraComponentType::Draggable: return "draggable";
        case CameraComponentType::ScriptedMove: return "scripted_move";
        case CameraComponentType::None:
        default: return "none";
    }
}

const char* CameraViewModeName(CameraViewMode m) noexcept {
    switch (m) {
        case CameraViewMode::Default: return "default";
        case CameraViewMode::Medium: return "medium";
        case CameraViewMode::Max: return "max";
        case CameraViewMode::Ultimate: return "ultimate";
        case CameraViewMode::Up: return "up";
        case CameraViewMode::Custom: return "custom";
        case CameraViewMode::Auto:
        default: return "auto";
    }
}

const char* VisionModeName(VisionMode m) noexcept {
    switch (m) {
        case VisionMode::Night: return "night";
        case VisionMode::Pollute: return "pollute";
        case VisionMode::Fog: return "fog";
        case VisionMode::Sight: return "sight";
        case VisionMode::NightAndPollute: return "night+pollute";
        case VisionMode::None:
        default: return "none";
    }
}

CustomMapConfig ParseCustomMapConfig(const nlohmann::json& j) {
    CustomMapConfig cfg;
    if (!j.is_object()) return cfg;

    if (const auto it = j.find("enabled"); it != j.end() && it->is_boolean()) {
        cfg.enabled = it->get<bool>();
    } else if (!j.empty()) {
        cfg.enabled = true;
    }
    cfg.asset_root = StrField(j, "asset_root");

    if (const auto it = j.find("void_policy"); it != j.end() && it->is_string()) {
        const auto& s = it->get_ref<const std::string&>();
        if (s == "explicit") cfg.void_policy = VoidPolicy::Explicit;
        else if (s == "auto_outer_forbidden") cfg.void_policy = VoidPolicy::AutoOuterForbidden;
        else if (s == "all_forbidden") cfg.void_policy = VoidPolicy::AllForbidden;
        else throw std::runtime_error("Unsupported custom_map.void_policy: " + s);
    }
    ReadTileCoords(j, "void_tiles", cfg.void_tiles);
    ReadTileCoords(j, "solid_tiles", cfg.solid_tiles);

    cfg.merge_highlands = BoolField(j, "merge_highlands", cfg.merge_highlands);
    cfg.bevel_width = ClampedFloat(j, "bevel_width", cfg.bevel_width, 0.01f, 0.28f);
    cfg.bevel_drop = ClampedFloat(j, "bevel_drop", cfg.bevel_drop, 0.0f, 0.25f);
    cfg.skirt_depth = ClampedFloat(j, "skirt_depth", cfg.skirt_depth, 0.1f, 10.0f);
    cfg.pit_depth = ClampedFloat(j, "pit_depth", cfg.pit_depth, 0.15f, 3.0f);
    cfg.top_uv_scale = ClampedFloat(j, "top_uv_scale", cfg.top_uv_scale, 0.05f, 4.0f);
    cfg.cliff_uv_scale = ClampedFloat(j, "cliff_uv_scale", cfg.cliff_uv_scale, 0.05f, 4.0f);

    cfg.contact_ao_enabled = BoolField(j, "contact_ao_enabled", cfg.contact_ao_enabled);
    cfg.contact_ao_strength = ClampedFloat(j, "contact_ao_strength", cfg.contact_ao_strength, 0.0f, 0.95f);
    cfg.contact_ao_width = ClampedFloat(j, "contact_ao_width", cfg.contact_ao_width, 0.08f, 0.95f);
    cfg.grid_lines_enabled = BoolField(j, "grid_lines_enabled", cfg.grid_lines_enabled);
    cfg.grid_line_alpha = ClampedFloat(j, "grid_line_alpha", cfg.grid_line_alpha, 0.0f, 0.8f);

    cfg.hide_baked_scene = BoolField(j, "hide_baked_scene", cfg.hide_baked_scene);
    cfg.enable_native_tile_highlights = BoolField(j, "enable_native_tile_highlights", cfg.enable_native_tile_highlights);
    cfg.auto_detect_dynamic_tiles = BoolField(j, "auto_detect_dynamic_tiles", cfg.auto_detect_dynamic_tiles);
    ReadTileCoords(j, "dynamic_tiles", cfg.dynamic_tiles);
    cfg.enable_water_system = BoolField(j, "enable_water_system", cfg.enable_water_system);
    cfg.water_surface_z = ClampedFloat(j, "water_surface_z", cfg.water_surface_z, -0.5f, 1.5f);
    cfg.water_basin_depth = ClampedFloat(j, "water_basin_depth", cfg.water_basin_depth, 0.15f, 2.5f);
    ReadSurfaceSpec(j, "water_surface", cfg.water_surface);
    ReadSurfaceSpec(j, "water_basin", cfg.water_basin);
    if (const auto it = j.find("water_layers"); it != j.end() && it->is_array()) {
        for (const auto& item : *it) {
            if (item.is_object()) cfg.water_layers.push_back(ParseWaterLayerSpec(item));
        }
    }
    cfg.enable_special_surfaces = BoolField(j, "enable_special_surfaces", cfg.enable_special_surfaces);
    cfg.enable_env_lighting_bridge = BoolField(j, "enable_env_lighting_bridge", cfg.enable_env_lighting_bridge);
    cfg.per_cell_ground_graphics = BoolField(j, "per_cell_ground_graphics", cfg.per_cell_ground_graphics);

    if (const auto it = j.find("dynamic_highlight_camera_mode"); it != j.end() && it->is_string()) {
        const std::string s = ToLowerAscii(it->get_ref<const std::string&>());
        if (s == "night" || s == "pollute" || s == "fog" || s == "sight" || s == "night+pollute") {
            cfg.dynamic_highlight_camera_mode = s;
            cfg.components.vision.mode = ParseVisionMode(s);
        } else if (s == "none" || s == "auto") {
            cfg.dynamic_highlight_camera_mode = "none";
        } else {
            throw std::runtime_error("Unsupported custom_map.dynamic_highlight_camera_mode: " + s);
        }
    }

    // Explicit mounted components take precedence over dynamic_highlight_camera_mode alias.
    if (const auto cit = j.find("components"); cit != j.end() && cit->is_object()) {
        if (const auto camit = cit->find("camera"); camit != cit->end() && camit->is_object()) {
            const auto& camj = *camit;
            cfg.components.camera.type = ParseCameraType(StrField(camj, "type"));
            if (const auto vmit = camj.find("view_mode"); vmit != camj.end() && vmit->is_string()) {
                cfg.components.camera.view_mode = ParseCameraViewMode(vmit->get_ref<const std::string&>());
            }
            if (TryReadVec3(camj, "view_pos", cfg.components.camera.view_pos)) {
                cfg.components.camera.has_view_pos = true;
            }
            if (const auto fit = camj.find("fov"); fit != camj.end() && fit->is_number()) {
                cfg.components.camera.fov = Clamp(fit->get<float>(), 20.0f, 65.0f);
                cfg.components.camera.has_fov = true;
            }
            cfg.components.camera.view_level = Clamp(IntField(camj, "view_level", cfg.components.camera.view_level), 0, 4);
            if (TryReadInt2(camj, "start_grid", cfg.components.camera.start_grid)) {
                cfg.components.camera.has_start_grid = true;
            }
            TryReadVec3(camj, "origin_offset", cfg.components.camera.origin_offset);
            cfg.components.camera.move_time = ClampedFloat(camj, "move_time", cfg.components.camera.move_time, 0.05f, 30.0f);
        }
        if (const auto vit = cit->find("vision"); vit != cit->end() && vit->is_object()) {
            if (const auto mit = vit->find("mode"); mit != vit->end() && mit->is_string()) {
                cfg.components.vision.mode = ParseVisionMode(mit->get_ref<const std::string&>());
                cfg.dynamic_highlight_camera_mode = VisionModeName(cfg.components.vision.mode);
            }
        }
    }

    if (const auto it = j.find("regions"); it != j.end() && it->is_object()) {
        for (const auto& [rname, rval] : it->items()) {
            if (!rname.empty() && rval.is_object()) {
                cfg.regions.emplace(rname, ParseRegionSpec(rval));
            }
        }
    }
    if (const auto it = j.find("visual_layers"); it != j.end() && it->is_array()) {
        for (const auto& item : *it) {
            if (!item.is_object()) continue;
            auto vl = ParseVisualLayerSpec(item);
            if (!vl.name.empty()) cfg.visual_layers.push_back(std::move(vl));
        }
    }
    if (const auto it = j.find("vars"); it != j.end() && it->is_object()) {
        for (const auto& [k, v] : it->items()) {
            if (k.empty()) continue;
            if (v.is_number()) cfg.vars[k] = v.get<double>();
            else if (v.is_boolean()) cfg.vars[k] = v.get<bool>() ? 1.0 : 0.0;
        }
    }
    if (const auto it = j.find("director"); it != j.end() && it->is_array()) {
        std::size_t idx = 0;
        for (const auto& item : *it) {
            if (item.is_object()) cfg.director.push_back(ParseDirectorRule(item, idx));
            ++idx;
        }
    }

    cfg.shadow_strength = ClampedFloat(j, "shadow_strength", cfg.shadow_strength, 0.0f, 1.0f);
    cfg.albedo_gain = ClampedFloat(j, "albedo_gain", cfg.albedo_gain, 0.25f, 2.5f);
    cfg.cliff_bottom_shade = ClampedFloat(j, "cliff_bottom_shade", cfg.cliff_bottom_shade, 0.1f, 1.0f);
    cfg.forbidden_shade = ClampedFloat(j, "forbidden_shade", cfg.forbidden_shade, 0.2f, 1.0f);
    cfg.floor_shade = ClampedFloat(j, "floor_shade", cfg.floor_shade, 0.2f, 1.0f);
    TryReadVec3(j, "fallback_bg_color", cfg.fallback_bg_color);

    if (const auto it = j.find("highland_height"); it != j.end() && it->is_number()) {
        cfg.has_highland_height = true;
        cfg.highland_height = Clamp(it->get<float>(), 0.05f, 1.50f);
    }
    if (TryReadColorHexOrVec3(j, "emission_color", cfg.emission_color, cfg.emission_color_hex)) {
        cfg.has_emission_color = true;
    }
    if (TryReadColorHexOrVec3(j, "highland_emission_color",
                              cfg.highland_emission_color, cfg.highland_emission_color_hex)) {
        cfg.has_highland_emission_color = true;
    }
    cfg.camera_effect = StrField(j, "camera_effect");
    for (const auto& ef : StrArrayField(j, "map_effects")) {
        if (!ef.empty()) cfg.map_effects.push_back(ef);
    }
    {
        std::string bg_hex;
        if (TryReadColorHexOrVec3(j, "camera_background_color", cfg.camera_background_color, bg_hex)) {
            cfg.has_camera_background_color = true;
        }
    }

    if (const auto it = j.find("surfaces"); it != j.end() && it->is_object()) {
        ReadSurfaceSpec(*it, "highland_top", cfg.surfaces.highland_top);
        ReadSurfaceSpec(*it, "highland_forbidden", cfg.surfaces.highland_forbidden);
        ReadSurfaceSpec(*it, "highland_cliff", cfg.surfaces.highland_cliff);
        ReadSurfaceSpec(*it, "lowland_road", cfg.surfaces.lowland_road);
        ReadSurfaceSpec(*it, "lowland_floor", cfg.surfaces.lowland_floor);
        ReadSurfaceSpec(*it, "outer_skirt", cfg.surfaces.outer_skirt);
        ReadSurfaceSpec(*it, "pit", cfg.surfaces.pit);
    }

    if (const auto it = j.find("tile_meshes"); it != j.end() && it->is_object()) {
        cfg.tile_meshes.highland_deployable = ParseTileMeshSpec(*it, "highland_deployable");
        cfg.tile_meshes.highland_forbidden = ParseTileMeshSpec(*it, "highland_forbidden");
        cfg.tile_meshes.lowland_deployable = ParseTileMeshSpec(*it, "lowland_deployable");
    }

    if (const auto it = j.find("tile_key_styles"); it != j.end() && it->is_object()) {
        for (const auto& [tkey, val] : it->items()) {
            if (!tkey.empty() && val.is_object()) {
                cfg.tile_key_styles.emplace(tkey, ParseTileStyleRule(val));
            }
        }
    }

    if (const auto it = j.find("cell_overrides"); it != j.end() && it->is_array()) {
        for (const auto& item : *it) {
            if (!item.is_object() || !item.contains("row") || !item.contains("col")) continue;
            if (!item["row"].is_number_integer() || !item["col"].is_number_integer()) continue;
            CellStyleOverride ov;
            ov.row = item["row"].get<std::int32_t>();
            ov.col = item["col"].get<std::int32_t>();
            ov.style = ParseTileStyleRule(item);
            cfg.cell_overrides.push_back(std::move(ov));
        }
    }

    if (const auto it = j.find("decals"); it != j.end() && it->is_array()) {
        for (const auto& item : *it) {
            if (auto d = ParseDecalObj(item)) cfg.decals.push_back(std::move(*d));
        }
    }

    if (const auto it = j.find("edge_trims"); it != j.end() && it->is_array()) {
        for (const auto& item : *it) {
            if (!item.is_object()) continue;
            auto et = ParseEdgeTrimSpec(item);
            if (!et.mesh_path.empty() || !et.bundle_path.empty()) cfg.edge_trims.push_back(std::move(et));
        }
    }

    if (const auto it = j.find("under_supports"); it != j.end() && it->is_array()) {
        for (const auto& item : *it) {
            if (!item.is_object()) continue;
            auto u = ParseUnderSupportSpec(item);
            if (!u.mesh_path.empty() || !u.mesh_variants.empty()) cfg.under_supports.push_back(std::move(u));
        }
    }

    if (const auto it = j.find("backdrop_ring"); it != j.end() && it->is_array()) {
        for (const auto& item : *it) {
            if (!item.is_object()) continue;
            auto b = ParseBackdropRingSpec(item);
            if (!b.mesh_path.empty() || !b.mesh_variants.empty()) cfg.backdrop_ring.push_back(std::move(b));
        }
    }

    if (const auto it = j.find("props"); it != j.end() && it->is_array()) {
        for (const auto& item : *it) {
            if (!item.is_object()) continue;
            auto p = ParsePropSpec(item);
            if (!p.mesh_path.empty() || !p.bundle_path.empty()) cfg.props.push_back(std::move(p));
        }
    }

    // Canonical v2 declarative "lighting" block (RealtimePbr only).
    bool explicit_use_host_sun = false;
    if (const auto lit = j.find("lighting"); lit != j.end() && lit->is_object()) {
        const auto& lj = *lit;
        if (const auto rit = lj.find("renderer"); rit != lj.end() && rit->is_string()) {
            const auto& r = rit->get_ref<const std::string&>();
            if (r != "realtime_pbr") {
                throw std::runtime_error("Unsupported custom_map.lighting.renderer (only realtime_pbr supported): " + r);
            }
        }
        cfg.lighting.shader_bundle = StrField(lj, "shader_bundle");
        cfg.lighting.exposure = ClampedFloat(lj, "exposure", cfg.lighting.exposure, 0.1f, 4.0f);
        if (const auto it = lj.find("albedo_gain"); it != lj.end() && it->is_number()) {
            cfg.albedo_gain = Clamp(it->get<float>(), 0.25f, 3.0f);
        }
        cfg.lighting.area_scale = ClampedFloat(lj, "area_scale", cfg.lighting.area_scale, 0.0f, 10.0f);
        cfg.lighting.point_scale = ClampedFloat(lj, "point_scale", cfg.lighting.point_scale, 0.0f, 10.0f);
        cfg.lighting.dir_scale = ClampedFloat(lj, "dir_scale", cfg.lighting.dir_scale, 0.0f, 10.0f);
        cfg.lighting.spec_scale = ClampedFloat(lj, "spec_scale", cfg.lighting.spec_scale, 0.0f, 5.0f);
        cfg.lighting.tonemap_knee = ClampedFloat(lj, "tonemap_knee", cfg.lighting.tonemap_knee, 0.2f, 5.0f);

        if (const auto it = lj.find("sun"); it != lj.end() && it->is_object()) {
            ReadLightSpec(*it, cfg.lighting.sun);
            cfg.lighting.has_explicit_sun = true;
        }
        if (const auto it = lj.find("fill_light"); it != lj.end() && it->is_object()) {
            ReadLightSpec(*it, cfg.lighting.fill_light);
            cfg.lighting.has_fill_light = true;
        }
        if (const auto it = lj.find("rim_light"); it != lj.end() && it->is_object()) {
            ReadLightSpec(*it, cfg.lighting.rim_light);
            cfg.lighting.has_rim_light = true;
        }
        if (const auto it = lj.find("use_host_sun"); it != lj.end() && it->is_boolean()) {
            cfg.lighting.use_host_sun = it->get<bool>();
            explicit_use_host_sun = true;
        }
        if (const auto it = lj.find("ambient"); it != lj.end() && it->is_object()) {
            ParseLightingAmbient(*it, cfg.lighting.ambient);
        }
        if (const auto it = lj.find("fog"); it != lj.end() && it->is_object()) {
            ParseLightingFog(*it, cfg.lighting.ambient);
        }
        if (const auto it = lj.find("shadows"); it != lj.end() && it->is_object()) {
            const auto& sj = *it;
            auto& sh = cfg.lighting.shadows;
            sh.high_quality = BoolField(sj, "high_quality", sh.high_quality);
            sh.shadow_distance = ClampedFloat(sj, "shadow_distance", sh.shadow_distance, 15.0f, 150.0f);
            sh.cast_from_backdrop = BoolField(sj, "cast_from_backdrop", sh.cast_from_backdrop);
            sh.pcf_radius = ClampedFloat(sj, "pcf_radius", sh.pcf_radius, 0.0f, 4.0f);
            sh.shadow_ambient = ClampedFloat(sj, "shadow_ambient", sh.shadow_ambient, 0.0f, 1.0f);
            TryReadClampedVec3(sj, "shadow_tint", 0.0f, 1.5f, sh.shadow_tint);
            sh.contact_ao = ClampedFloat(sj, "contact_ao", sh.contact_ao, 0.0f, 1.0f);
            sh.macro_ao = ClampedFloat(sj, "macro_ao", sh.macro_ao, 0.0f, 1.0f);
            sh.local_occlusion = ClampedFloat(sj, "local_occlusion", sh.local_occlusion, 0.0f, 1.0f);
            sh.heightfield_enabled = BoolField(sj, "heightfield_enabled", sh.heightfield_enabled);
        }
        if (const auto it = lj.find("local_lights"); it != lj.end() && it->is_array()) {
            ParseLocalLightsArray(*it, cfg.lighting.local_lights);
        }
    }

    if (!explicit_use_host_sun) {
        cfg.lighting.use_host_sun = !cfg.lighting.has_explicit_sun;
    }
    return cfg;
}

nlohmann::json SerializeCustomMapConfig(const CustomMapConfig& cfg) {
    return nlohmann::json{
        {"enabled", cfg.enabled},
        {"asset_root", cfg.asset_root},
        {"void_policy", cfg.void_policy == VoidPolicy::Explicit ? "explicit"
                      : (cfg.void_policy == VoidPolicy::AllForbidden ? "all_forbidden" : "auto_outer_forbidden")},
        {"merge_highlands", cfg.merge_highlands},
        {"bevel_width", cfg.bevel_width},
        {"bevel_drop", cfg.bevel_drop},
        {"skirt_depth", cfg.skirt_depth},
        {"contact_ao_enabled", cfg.contact_ao_enabled},
        {"contact_ao_strength", cfg.contact_ao_strength},
        {"contact_ao_width", cfg.contact_ao_width},
        {"grid_lines_enabled", cfg.grid_lines_enabled},
        {"grid_line_alpha", cfg.grid_line_alpha},
        {"hide_baked_scene", cfg.hide_baked_scene},
        {"enable_native_tile_highlights", cfg.enable_native_tile_highlights},
        {"auto_detect_dynamic_tiles", cfg.auto_detect_dynamic_tiles},
        {"dynamic_tiles_count", cfg.dynamic_tiles.size()},
        {"enable_water_system", cfg.enable_water_system},
        {"water_surface_z", cfg.water_surface_z},
        {"water_basin_depth", cfg.water_basin_depth},
        {"water_layers_count", cfg.water_layers.size()},
        {"enable_special_surfaces", cfg.enable_special_surfaces},
        {"enable_env_lighting_bridge", cfg.enable_env_lighting_bridge},
        {"per_cell_ground_graphics", cfg.per_cell_ground_graphics},
        {"dynamic_highlight_camera_mode", cfg.dynamic_highlight_camera_mode},
        {"components", {
            {"camera", {
                {"type", CameraComponentTypeName(cfg.components.camera.type)},
                {"view_mode", CameraViewModeName(cfg.components.camera.view_mode)},
                {"has_view_pos", cfg.components.camera.has_view_pos},
                {"view_pos", cfg.components.camera.view_pos},
                {"has_fov", cfg.components.camera.has_fov},
                {"fov", cfg.components.camera.fov},
                {"view_level", cfg.components.camera.view_level},
                {"has_start_grid", cfg.components.camera.has_start_grid},
                {"start_grid", cfg.components.camera.start_grid},
                {"origin_offset", cfg.components.camera.origin_offset},
                {"move_time", cfg.components.camera.move_time},
            }},
            {"vision", {
                {"mode", VisionModeName(cfg.components.vision.mode)},
            }},
        }},
        {"regions_count", cfg.regions.size()},
        {"visual_layers_count", cfg.visual_layers.size()},
        {"vars_count", cfg.vars.size()},
        {"director_rules_count", cfg.director.size()},
        {"lighting_renderer", "realtime_pbr"},
        {"lighting_exposure", cfg.lighting.exposure},
        {"local_lights_count", cfg.lighting.local_lights.size()},
        {"has_explicit_sun", cfg.lighting.has_explicit_sun},
        {"shadow_strength", cfg.shadow_strength},
        {"albedo_gain", cfg.albedo_gain},
        {"cliff_bottom_shade", cfg.cliff_bottom_shade},
        {"has_highland_height", cfg.has_highland_height},
        {"highland_height", cfg.highland_height},
        {"has_emission_color", cfg.has_emission_color},
        {"emission_color", cfg.emission_color},
        {"emission_color_hex", cfg.emission_color_hex},
        {"has_highland_emission_color", cfg.has_highland_emission_color},
        {"highland_emission_color", cfg.highland_emission_color},
        {"highland_emission_color_hex", cfg.highland_emission_color_hex},
        {"camera_effect", cfg.camera_effect},
        {"map_effects", cfg.map_effects},
        {"has_camera_background_color", cfg.has_camera_background_color},
        {"camera_background_color", cfg.camera_background_color},
        {"tile_key_styles_count", cfg.tile_key_styles.size()},
        {"cell_overrides_count", cfg.cell_overrides.size()},
        {"decals_count", cfg.decals.size()},
        {"edge_trims_count", cfg.edge_trims.size()},
        {"under_supports_count", cfg.under_supports.size()},
        {"backdrop_ring_count", cfg.backdrop_ring.size()},
        {"props_count", cfg.props.size()},
    };
}

}  // namespace ark::engine::custom_map
