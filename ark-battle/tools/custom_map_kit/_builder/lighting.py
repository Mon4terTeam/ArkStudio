"""Canonical v2 lighting schema helpers and `LightingMixin` for `CustomMapBuilder`."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import copy
import inspect
from pathlib import Path
from typing import Any

from custom_map_kit.functional_catalog import (
    FALLBACK_SHADOW_PROFILES,
    _LIGHTING_META_KEYS,
    _import_theme_adapters_module,
    _try_import_official_registry,
)
from custom_map_kit.schema import (
    LEGACY_LIGHTING_KEYS,
    LIGHT_TYPE_AREA,
    LIGHT_TYPE_POINT,
    LIGHT_TYPE_SPOT,
    VALID_RENDERERS,
    _LEGACY_ATMOSPHERE_LIGHTING_KEYS,
    _clean_float,
)
from custom_map_kit._builder.math3d import (
    Vec2Like,
    Vec3Like,
    _vec2,
    _vec3,
    build_light_basis,
    normalize3,
    tile_to_world,
)


def default_lighting() -> dict[str, Any]:
    """Return a fresh copy of the canonical v2 ``"lighting"`` block."""
    return {
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.0,
        "ambient": {
            "sky": [0.45, 0.50, 0.58],
            "equator": [0.36, 0.39, 0.44],
            "ground": [0.24, 0.26, 0.30],
        },
        "sun": {
            "euler_deg": [24.0, -28.0, 0.0],
            "color": [1.0, 0.96, 0.90],
            "intensity": 1.0,
            "cast_shadows": True,
            "shadow_strength": 0.55,
        },
        "fill_light": {
            "euler_deg": [-32.0, 28.0, 0.0],
            "color": [0.7, 0.85, 1.0],
            "intensity": 0.0,
            "cast_shadows": False,
            "shadow_strength": 0.0,
        },
        "rim_light": {
            "euler_deg": [-18.0, -15.0, 0.0],
            "color": [0.8, 0.9, 1.0],
            "intensity": 0.0,
            "cast_shadows": False,
            "shadow_strength": 0.0,
        },
        "fog": {
            "enabled": False,
            "color": [0.5, 0.55, 0.6],
            "density": 0.01,
        },
        "area_scale": 1.0,
        "point_scale": 1.0,
        "dir_scale": 1.0,
        "spec_scale": 0.30,
        "tonemap_knee": 1.15,
        "local_lights": [],
    }


def _normalize_dir_light(src: Mapping[str, Any], fallback: Mapping[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(dict(fallback))
    if "euler_deg" in src:
        out["euler_deg"] = _vec3(src["euler_deg"], "euler_deg")
    if "color" in src:
        out["color"] = _vec3(src["color"], "color")
    if "intensity" in src:
        out["intensity"] = _clean_float(src["intensity"])
    if "cast_shadows" in src:
        out["cast_shadows"] = bool(src["cast_shadows"])
    if "shadow_strength" in src:
        out["shadow_strength"] = _clean_float(src["shadow_strength"])
    return out


def _parse_light_type(raw: Any) -> int:
    if isinstance(raw, str):
        t = raw.strip().lower()
        if t == "spot":
            return LIGHT_TYPE_SPOT
        if t == "point":
            return LIGHT_TYPE_POINT
        if t == "area":
            return LIGHT_TYPE_AREA
    return int(raw)


def _normalize_local_light(item: Mapping[str, Any]) -> dict[str, Any]:
    ltype = _parse_light_type(item.get("type", LIGHT_TYPE_AREA))
    out: dict[str, Any] = {
        "type": ltype,
        "pos": _vec3(item.get("pos", [0.0, 0.0, 0.0]), "pos"),
        "color": _vec3(item.get("color", [1.0, 1.0, 1.0]), "color"),
        "intensity": _clean_float(item.get("intensity", 1.0)),
        "range": _clean_float(item.get("range", 10.0)),
        "right": _vec3(item.get("right", [1.0, 0.0, 0.0]), "right"),
        "up": _vec3(item.get("up", [0.0, 1.0, 0.0]), "up"),
        "forward": _vec3(item.get("forward", [0.0, 0.0, 1.0]), "forward"),
        "area_size": _vec2(item.get("area_size", [1.0, 1.0]), "area_size"),
        "spot_angle": _clean_float(item.get("spot_angle", 45.0)),
    }
    if "name" in item and item["name"]:
        out["name"] = str(item["name"])
    return out


def _normalize_v2_lighting(lighting_dict: Mapping[str, Any]) -> dict[str, Any]:
    """Deep-copy and merge a lighting dictionary onto canonical v2 defaults."""
    base = default_lighting()
    src = copy.deepcopy(dict(lighting_dict))

    use_host = bool(src.get("use_host_sun", False))
    has_explicit_sun = isinstance(src.get("sun"), Mapping)

    if "renderer" in src:
        base["renderer"] = str(src["renderer"])
    if "shader_bundle" in src and src["shader_bundle"] is not None:
        base["shader_bundle"] = str(src["shader_bundle"])
    if "exposure" in src:
        base["exposure"] = _clean_float(src["exposure"])

    if isinstance(src.get("ambient"), Mapping):
        amb = src["ambient"]
        if "sky" in amb:
            base["ambient"]["sky"] = _vec3(amb["sky"], "ambient.sky")
        if "equator" in amb:
            base["ambient"]["equator"] = _vec3(amb["equator"], "ambient.equator")
        if "ground" in amb:
            base["ambient"]["ground"] = _vec3(amb["ground"], "ambient.ground")

    if "use_host_sun" in src:
        base["use_host_sun"] = use_host
    if has_explicit_sun:
        base["sun"] = _normalize_dir_light(src["sun"], base["sun"])
    elif use_host:
        base.pop("sun", None)

    if isinstance(src.get("fill_light"), Mapping):
        base["fill_light"] = _normalize_dir_light(src["fill_light"], base["fill_light"])
    if isinstance(src.get("rim_light"), Mapping):
        base["rim_light"] = _normalize_dir_light(src["rim_light"], base["rim_light"])

    if isinstance(src.get("fog"), Mapping):
        fog = src["fog"]
        if "enabled" in fog:
            base["fog"]["enabled"] = bool(fog["enabled"])
        if "color" in fog:
            base["fog"]["color"] = _vec3(fog["color"], "fog.color")
        if "density" in fog:
            base["fog"]["density"] = _clean_float(fog["density"])

    for scale_key in ("area_scale", "point_scale", "dir_scale", "spec_scale", "tonemap_knee"):
        if scale_key in src:
            base[scale_key] = _clean_float(src[scale_key])

    if "local_lights" in src and isinstance(src["local_lights"], list):
        base["local_lights"] = [
            _normalize_local_light(item) if isinstance(item, Mapping) else item
            for item in src["local_lights"]
        ]

    for k, v in src.items():
        if k not in base and k != "sun":
            base[k] = v
    return base


def _extract_lighting_payload(
    raw_doc: Mapping[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Extract canonical v2 lighting dict and optional donor_local_lights_sample from lighting_preset.json."""
    donor_sample: list[dict[str, Any]] = []
    if isinstance(raw_doc.get("donor_local_lights_sample"), list):
        donor_sample = [
            _normalize_local_light(item)
            for item in raw_doc["donor_local_lights_sample"]
            if isinstance(item, Mapping)
        ]

    src = copy.deepcopy(dict(raw_doc["lighting"])) if isinstance(raw_doc.get("lighting"), Mapping) else copy.deepcopy(dict(raw_doc))
    for mk in _LIGHTING_META_KEYS:
        src.pop(mk, None)
    return src, donor_sample


class LightingMixin:
    """Lighting, mood, shadow profile, and local light methods for ``CustomMapBuilder``."""

    _cfg: dict[str, Any]
    _stashed_sun: dict[str, Any] | None

    def _build_lighting_from_legacy(self) -> dict[str, Any]:
        existing = self._cfg.get("lighting")
        has_existing = isinstance(existing, Mapping)
        lighting = _normalize_v2_lighting(existing) if has_existing else default_lighting()

        has_rt_bundle = bool(self._cfg.get("realtime_lights_shader_bundle"))
        legacy_lights = self._cfg.get("local_lights")
        has_legacy_lights = isinstance(legacy_lights, list) and len(legacy_lights) > 0

        if not has_existing or "renderer" not in existing:
            lighting["renderer"] = "realtime_pbr"
        if has_rt_bundle and not lighting.get("shader_bundle"):
            lighting["shader_bundle"] = str(self._cfg["realtime_lights_shader_bundle"])

        for old_k, new_k in (
            ("realtime_area_scale", "area_scale"),
            ("realtime_point_scale", "point_scale"),
            ("realtime_dir_scale", "dir_scale"),
            ("realtime_spec_scale", "spec_scale"),
            ("realtime_tonemap_knee", "tonemap_knee"),
        ):
            if old_k in self._cfg and (not has_existing or new_k not in existing):
                lighting[new_k] = _clean_float(self._cfg[old_k])

        atm = self._cfg.get("atmosphere")
        if isinstance(atm, Mapping):
            amb = lighting.setdefault("ambient", default_lighting()["ambient"])
            if "ambient_sky" in atm and (
                not has_existing or not isinstance(existing.get("ambient"), Mapping) or "sky" not in existing["ambient"]
            ):
                amb["sky"] = _vec3(atm["ambient_sky"], "atmosphere.ambient_sky")
            if "ambient_equator" in atm and (
                not has_existing or not isinstance(existing.get("ambient"), Mapping) or "equator" not in existing["ambient"]
            ):
                amb["equator"] = _vec3(atm["ambient_equator"], "atmosphere.ambient_equator")
            if "ambient_ground" in atm and (
                not has_existing or not isinstance(existing.get("ambient"), Mapping) or "ground" not in existing["ambient"]
            ):
                amb["ground"] = _vec3(atm["ambient_ground"], "atmosphere.ambient_ground")

            fog = lighting.setdefault("fog", default_lighting()["fog"])
            has_existing_fog = has_existing and isinstance(existing.get("fog"), Mapping)
            if "fog_enabled" in atm and (not has_existing_fog or "enabled" not in existing["fog"]):
                fog["enabled"] = bool(atm["fog_enabled"])
            if "fog_color" in atm and (not has_existing_fog or "color" not in existing["fog"]):
                fog["color"] = _vec3(atm["fog_color"], "atmosphere.fog_color")
            if "fog_density" in atm and (not has_existing_fog or "density" not in existing["fog"]):
                fog["density"] = _clean_float(atm["fog_density"])

        legacy_key = self._cfg.get("key_light")
        if isinstance(legacy_key, Mapping) and (not has_existing or "sun" not in existing):
            lighting["sun"] = _normalize_dir_light(legacy_key, default_lighting()["sun"])
            lighting["use_host_sun"] = False

        if isinstance(self._cfg.get("fill_light"), Mapping) and (not has_existing or "fill_light" not in existing):
            lighting["fill_light"] = _normalize_dir_light(self._cfg["fill_light"], default_lighting()["fill_light"])
        if isinstance(self._cfg.get("rim_light"), Mapping) and (not has_existing or "rim_light" not in existing):
            lighting["rim_light"] = _normalize_dir_light(self._cfg["rim_light"], default_lighting()["rim_light"])

        if has_legacy_lights and not lighting.get("local_lights"):
            lighting["local_lights"] = [_normalize_local_light(l) for l in legacy_lights if isinstance(l, Mapping)]
        return lighting

    def _ensure_lighting(self) -> dict[str, Any]:
        if "lighting" not in self._cfg or not isinstance(self._cfg["lighting"], dict):
            has_any_legacy = any(k in self._cfg for k in LEGACY_LIGHTING_KEYS) or isinstance(
                self._cfg.get("atmosphere"), Mapping
            )
            self._cfg["lighting"] = self._build_lighting_from_legacy() if has_any_legacy else default_lighting()
        return self._cfg["lighting"]

    def upgrade_to_v2_lighting(self):
        self._cfg["lighting"] = self._build_lighting_from_legacy()
        return self.strip_legacy_lighting_fields()

    def strip_legacy_lighting_fields(self, *, strip_atmosphere: bool = True):
        for key in LEGACY_LIGHTING_KEYS:
            self._cfg.pop(key, None)
        if strip_atmosphere and isinstance(self._cfg.get("atmosphere"), dict):
            atm = self._cfg["atmosphere"]
            for key in _LEGACY_ATMOSPHERE_LIGHTING_KEYS:
                atm.pop(key, None)
            if not atm:
                self._cfg.pop("atmosphere", None)
        return self

    def set_renderer(self, renderer: str, shader_bundle: str | Path = ""):
        norm = str(renderer).strip()
        if norm not in VALID_RENDERERS:
            raise ValueError(
                f"Unsupported lighting renderer {renderer!r}; expected one of {VALID_RENDERERS}"
            )
        lighting = self._ensure_lighting()
        lighting["renderer"] = norm
        bundle_str = str(shader_bundle) if shader_bundle else ""
        if bundle_str:
            lighting["shader_bundle"] = bundle_str
        elif "shader_bundle" not in lighting:
            lighting["shader_bundle"] = ""
        return self

    def set_exposure(self, exposure: float):
        self._ensure_lighting()["exposure"] = _clean_float(exposure)
        return self

    def set_ambient(self, sky: Vec3Like, equator: Vec3Like | None = None, ground: Vec3Like | None = None):
        lighting = self._ensure_lighting()
        sky_rgb = _vec3(sky, "sky")
        eq_rgb = _vec3(equator, "equator") if equator is not None else [_clean_float(c * 0.80, 4) for c in sky_rgb]
        grd_rgb = _vec3(ground, "ground") if ground is not None else [_clean_float(c * 0.53, 4) for c in sky_rgb]
        lighting["ambient"] = {"sky": sky_rgb, "equator": eq_rgb, "ground": grd_rgb}
        return self

    def set_fog(self, enabled: bool, color: Vec3Like | None = None, density: float | None = None):
        fog = self._ensure_lighting().setdefault("fog", default_lighting()["fog"])
        fog["enabled"] = bool(enabled)
        if color is not None:
            fog["color"] = _vec3(color, "fog.color")
        if density is not None:
            fog["density"] = _clean_float(density)
        return self

    def set_sun(
        self,
        euler_deg: Vec3Like,
        color: Vec3Like,
        intensity: float = 1.0,
        cast_shadows: bool = True,
        shadow_strength: float = 0.55,
    ):
        lighting = self._ensure_lighting()
        sun = {
            "euler_deg": _vec3(euler_deg, "sun.euler_deg"),
            "color": _vec3(color, "sun.color"),
            "intensity": _clean_float(intensity),
            "cast_shadows": bool(cast_shadows),
            "shadow_strength": _clean_float(shadow_strength),
        }
        lighting["sun"] = sun
        lighting["use_host_sun"] = False
        self._stashed_sun = copy.deepcopy(sun)
        return self

    def use_host_sun(self, enabled: bool = True):
        lighting = self._ensure_lighting()
        if enabled:
            if isinstance(lighting.get("sun"), dict):
                self._stashed_sun = copy.deepcopy(lighting["sun"])
            lighting.pop("sun", None)
            lighting["use_host_sun"] = True
        else:
            lighting["use_host_sun"] = False
            if "sun" not in lighting:
                lighting["sun"] = (
                    copy.deepcopy(self._stashed_sun)
                    if self._stashed_sun is not None
                    else default_lighting()["sun"]
                )
        return self

    def _set_directional_light(
        self,
        slot: str,
        euler_deg: Vec3Like,
        color: Vec3Like,
        intensity: float,
        *,
        cast_shadows: bool = False,
        shadow_strength: float = 0.0,
    ):
        self._ensure_lighting()[slot] = {
            "euler_deg": _vec3(euler_deg, f"{slot}.euler_deg"),
            "color": _vec3(color, f"{slot}.color"),
            "intensity": _clean_float(intensity),
            "cast_shadows": bool(cast_shadows),
            "shadow_strength": _clean_float(shadow_strength),
        }
        return self

    def set_fill_light(
        self,
        euler_deg: Vec3Like,
        color: Vec3Like,
        intensity: float,
        *,
        cast_shadows: bool = False,
        shadow_strength: float = 0.0,
    ):
        return self._set_directional_light(
            "fill_light", euler_deg, color, intensity, cast_shadows=cast_shadows, shadow_strength=shadow_strength
        )

    def set_rim_light(
        self,
        euler_deg: Vec3Like,
        color: Vec3Like,
        intensity: float,
        *,
        cast_shadows: bool = False,
        shadow_strength: float = 0.0,
    ):
        return self._set_directional_light(
            "rim_light", euler_deg, color, intensity, cast_shadows=cast_shadows, shadow_strength=shadow_strength
        )

    def set_lighting_scales(
        self,
        area_scale: float | None = None,
        point_scale: float | None = None,
        dir_scale: float | None = None,
        spec_scale: float | None = None,
        tonemap_knee: float | None = None,
    ):
        lighting = self._ensure_lighting()
        if area_scale is not None:
            lighting["area_scale"] = _clean_float(area_scale)
        if point_scale is not None:
            lighting["point_scale"] = _clean_float(point_scale)
        if dir_scale is not None:
            lighting["dir_scale"] = _clean_float(dir_scale)
        if spec_scale is not None:
            lighting["spec_scale"] = _clean_float(spec_scale)
        if tonemap_knee is not None:
            lighting["tonemap_knee"] = _clean_float(tonemap_knee)
        return self

    def set_shadows(
        self,
        *,
        high_quality: bool | None = None,
        shadow_distance: float | None = None,
        cast_from_backdrop: bool | None = None,
        pcf_radius: float | None = None,
        shadow_ambient: float | None = None,
        shadow_tint: Vec3Like | None = None,
        contact_ao: float | None = None,
        macro_ao: float | None = None,
        local_occlusion: float | None = None,
        heightfield_enabled: bool | None = None,
    ):
        sh = self._ensure_lighting().setdefault("shadows", {})
        if high_quality is not None:
            sh["high_quality"] = bool(high_quality)
        if shadow_distance is not None:
            sh["shadow_distance"] = _clean_float(shadow_distance)
        if cast_from_backdrop is not None:
            sh["cast_from_backdrop"] = bool(cast_from_backdrop)
        if pcf_radius is not None:
            sh["pcf_radius"] = _clean_float(pcf_radius)
        if shadow_ambient is not None:
            sh["shadow_ambient"] = _clean_float(shadow_ambient)
        if shadow_tint is not None:
            sh["shadow_tint"] = _vec3(shadow_tint, "shadows.shadow_tint")
        if contact_ao is not None:
            sh["contact_ao"] = _clean_float(contact_ao)
        if macro_ao is not None:
            sh["macro_ao"] = _clean_float(macro_ao)
        if local_occlusion is not None:
            sh["local_occlusion"] = _clean_float(local_occlusion)
        if heightfield_enabled is not None:
            sh["heightfield_enabled"] = bool(heightfield_enabled)
        return self

    def apply_shadow_profile(self, profile_name: str):
        key = str(profile_name).strip().lower()
        profile: dict[str, Any] | None = None

        reg = _try_import_official_registry()
        if reg is not None and hasattr(reg, "get_shadow_profile"):
            profile = copy.deepcopy(reg.get_shadow_profile(key))
        else:
            try:
                presets = _import_theme_adapters_module("theme_lighting_presets")
                if hasattr(presets, "get_shadow_profile"):
                    profile = copy.deepcopy(presets.get_shadow_profile(key))
            except ModuleNotFoundError:
                pass

        if profile is None:
            if key not in FALLBACK_SHADOW_PROFILES:
                raise KeyError(
                    f"Unknown shadow profile {profile_name!r}. Available: {', '.join(FALLBACK_SHADOW_PROFILES)}"
                )
            profile = copy.deepcopy(FALLBACK_SHADOW_PROFILES[key])

        lighting = self._ensure_lighting()
        sun_sh_strength = profile.pop("shadow_strength", None)
        if "sun_shadow_strength" in profile and sun_sh_strength is None:
            sun_sh_strength = profile.pop("sun_shadow_strength")
        sh_src = profile.get("shadows") if isinstance(profile.get("shadows"), Mapping) else profile
        if isinstance(sh_src, Mapping) and "shadow_strength" in sh_src and sun_sh_strength is None:
            sun_sh_strength = sh_src["shadow_strength"]

        shadow_kwargs: dict[str, Any] = {}
        for sk in (
            "high_quality",
            "shadow_distance",
            "cast_from_backdrop",
            "pcf_radius",
            "shadow_ambient",
            "shadow_tint",
            "contact_ao",
            "macro_ao",
            "local_occlusion",
            "heightfield_enabled",
        ):
            if isinstance(sh_src, Mapping) and sk in sh_src and sh_src[sk] is not None:
                shadow_kwargs[sk] = sh_src[sk]
        if shadow_kwargs:
            self.set_shadows(**shadow_kwargs)
        if sun_sh_strength is not None and isinstance(lighting.get("sun"), dict):
            lighting["sun"]["shadow_strength"] = _clean_float(float(sun_sh_strength), 4)
        return self

    def set_albedo_gain(self, gain: float):
        self._cfg["albedo_gain"] = _clean_float(gain, 4)
        return self

    def set_backdrop_color(self, rgb: Vec3Like):
        self._cfg["fallback_bg_color"] = _vec3(rgb, "fallback_bg_color")
        return self

    def ensure_standalone_visibility(
        self,
        *,
        min_linear_luminance: float = 0.48,
        min_bg_luminance: float = 0.05,
    ):
        lighting = self._ensure_lighting()
        amb = lighting.get("ambient") if isinstance(lighting.get("ambient"), Mapping) else {}
        sky = amb.get("sky") if isinstance(amb.get("sky"), Sequence) and len(amb["sky"]) == 3 else [0.45, 0.50, 0.58]

        def _srgb_lum(rgb: Sequence[float]) -> float:
            return 0.2126 * float(rgb[0]) + 0.7152 * float(rgb[1]) + 0.0722 * float(rgb[2])

        def _lin_lum(rgb: Sequence[float]) -> float:
            return (
                0.2126 * (max(0.0, float(rgb[0])) ** 2.2)
                + 0.7152 * (max(0.0, float(rgb[1])) ** 2.2)
                + 0.0722 * (max(0.0, float(rgb[2])) ** 2.2)
            )

        bg = self._cfg.get("fallback_bg_color")
        if not (isinstance(bg, Sequence) and len(bg) == 3) or _srgb_lum(bg) < float(min_bg_luminance):
            self._cfg["fallback_bg_color"] = [
                _clean_float(max(0.06, min(0.55, float(c) * 0.38)), 4) for c in sky
            ]

        exp = float(lighting.get("exposure", 1.0))
        ag = float(self._cfg.get("albedo_gain", 1.0))
        dir_scale = float(lighting.get("dir_scale", 1.0))
        sun = lighting.get("sun") if isinstance(lighting.get("sun"), dict) else None
        lin_amb = _lin_lum(sky)
        lin_sun = 0.0
        if sun is not None:
            s_col = sun.get("color") if isinstance(sun.get("color"), Sequence) and len(sun["color"]) == 3 else [1.0, 1.0, 1.0]
            lin_sun = float(sun.get("intensity", 0.0)) * dir_scale * _lin_lum(s_col)

        eff_lin = exp * ag * (lin_amb + 0.45 * lin_sun)
        if eff_lin < float(min_linear_luminance):
            boost = min(1.85, (float(min_linear_luminance) / max(0.08, eff_lin)) ** 0.65)
            lighting["exposure"] = _clean_float(min(1.65, exp * boost), 4)
            if sun is not None and lin_sun < 0.08:
                s_col = list(sun.get("color", [0.85, 0.88, 0.96]))
                peak = max(float(s_col[0]), float(s_col[1]), float(s_col[2]), 1e-4)
                if peak < 0.35:
                    scale_c = 0.35 / peak
                    sun["color"] = [_clean_float(min(1.0, float(c) * scale_c), 4) for c in s_col]
                if float(sun.get("intensity", 0.0)) < 0.40:
                    sun["intensity"] = 0.40
        return self

    def set_lighting(self, lighting_dict: Mapping[str, Any]):
        if not isinstance(lighting_dict, Mapping):
            raise TypeError("lighting_dict must be a mapping")
        self._cfg["lighting"] = _normalize_v2_lighting(lighting_dict)
        if isinstance(self._cfg["lighting"].get("sun"), dict):
            self._stashed_sun = copy.deepcopy(self._cfg["lighting"]["sun"])
        return self.strip_legacy_lighting_fields()

    def apply_mood_preset(self, name: str, *, keep_local_lights: bool = False):
        existing_lights: list[dict[str, Any]] = []
        existing_bundle = ""
        if isinstance(self._cfg.get("lighting"), Mapping):
            existing_lights = copy.deepcopy(list(self._cfg["lighting"].get("local_lights") or []))
            existing_bundle = str(self._cfg["lighting"].get("shader_bundle") or "")
        else:
            if isinstance(self._cfg.get("local_lights"), list):
                existing_lights = copy.deepcopy(self._cfg["local_lights"])
            existing_bundle = str(self._cfg.get("realtime_lights_shader_bundle") or "")

        presets = _import_theme_adapters_module("theme_lighting_presets")
        raw = presets.get_mood_preset(name)
        lighting = (
            copy.deepcopy(raw["lighting"])
            if isinstance(raw, Mapping) and isinstance(raw.get("lighting"), Mapping)
            else copy.deepcopy(dict(raw))
        )
        if keep_local_lights:
            lighting["local_lights"] = existing_lights
        if not lighting.get("shader_bundle") and existing_bundle:
            lighting["shader_bundle"] = existing_bundle
        return self.set_lighting(lighting)

    def apply_theme_lighting(self, theme_key: str, raw_lights: dict[str, Any] | None = None):
        presets = _import_theme_adapters_module("theme_lighting_presets")
        fn = presets.build_theme_lighting
        params = inspect.signature(fn).parameters
        kwargs: dict[str, Any] = {}
        if "base_map_config" in params and raw_lights is None:
            kwargs["base_map_config"] = self._cfg
        if "raw_lights" in params:
            raw = fn(theme_key, raw_lights=raw_lights, **kwargs)
        elif len(params) >= 2:
            raw = fn(theme_key, raw_lights, **kwargs)
        else:
            raw = fn(theme_key, **kwargs)
        lighting = (
            copy.deepcopy(raw["lighting"])
            if isinstance(raw, Mapping) and isinstance(raw.get("lighting"), Mapping)
            else copy.deepcopy(dict(raw))
        )
        return self.set_lighting(lighting)

    def clear_lights(self):
        self._ensure_lighting()["local_lights"] = []
        return self

    def add_area_light(
        self,
        pos: Vec3Like,
        color: Vec3Like,
        intensity: float = 2.0,
        range_: float = 10.0,
        size: Vec2Like = (2.0, 2.0),
        forward: Vec3Like = (0.0, 0.0, 1.0),
        right: Vec3Like | None = None,
        up: Vec3Like | None = None,
        *,
        aim_dir: Vec3Like | None = None,
        euler_deg: Vec3Like | None = None,
        name: str | None = None,
    ):
        lights = self._ensure_lighting().setdefault("local_lights", [])
        eff_fwd = aim_dir if aim_dir is not None else forward
        r, u, f = build_light_basis(eff_fwd, right=right, up=up, euler_deg=euler_deg)
        entry: dict[str, Any] = {
            "type": LIGHT_TYPE_AREA,
            "pos": _vec3(pos, "pos"),
            "color": _vec3(color, "color"),
            "intensity": _clean_float(intensity),
            "range": _clean_float(range_),
            "right": r,
            "up": u,
            "forward": f,
            "area_size": _vec2(size, "size"),
            "spot_angle": 45.0,
        }
        if name:
            entry["name"] = str(name)
        lights.append(entry)
        return self

    def add_point_light(
        self,
        pos: Vec3Like,
        color: Vec3Like,
        intensity: float = 2.0,
        range_: float = 8.0,
        *,
        name: str | None = None,
    ):
        lights = self._ensure_lighting().setdefault("local_lights", [])
        entry: dict[str, Any] = {
            "type": LIGHT_TYPE_POINT,
            "pos": _vec3(pos, "pos"),
            "color": _vec3(color, "color"),
            "intensity": _clean_float(intensity),
            "range": _clean_float(range_),
            "right": [1.0, 0.0, 0.0],
            "up": [0.0, 1.0, 0.0],
            "forward": [0.0, 0.0, 1.0],
            "area_size": [1.0, 1.0],
            "spot_angle": 45.0,
        }
        if name:
            entry["name"] = str(name)
        lights.append(entry)
        return self

    def add_spot_light(
        self,
        pos: Vec3Like,
        forward: Vec3Like,
        color: Vec3Like,
        intensity: float = 3.0,
        range_: float = 12.0,
        spot_angle: float = 45.0,
        *,
        euler_deg: Vec3Like | None = None,
        name: str | None = None,
    ):
        lights = self._ensure_lighting().setdefault("local_lights", [])
        r, u, f = build_light_basis(forward, euler_deg=euler_deg)
        entry: dict[str, Any] = {
            "type": LIGHT_TYPE_SPOT,
            "pos": _vec3(pos, "pos"),
            "color": _vec3(color, "color"),
            "intensity": _clean_float(intensity),
            "range": _clean_float(range_),
            "right": r,
            "up": u,
            "forward": f,
            "area_size": [1.0, 1.0],
            "spot_angle": _clean_float(spot_angle),
        }
        if name:
            entry["name"] = str(name)
        lights.append(entry)
        return self

    def scale_local_lights(self, intensity_mult: float = 1.0, range_mult: float = 1.0):
        im = float(intensity_mult)
        rm = float(range_mult)
        for light in self._ensure_lighting().get("local_lights") or []:
            if isinstance(light, dict):
                if "intensity" in light:
                    light["intensity"] = _clean_float(float(light["intensity"]) * im, 4)
                if "range" in light:
                    light["range"] = _clean_float(float(light["range"]) * rm, 4)
        return self

    def add_lamp_at_tile(
        self,
        row: float,
        col: float,
        *,
        color: Vec3Like,
        intensity: float = 1.8,
        range_: float = 6.5,
        height: float = 2.2,
        kind: str = "point",
        target_tile: tuple[float, float] | Sequence[float] | None = None,
        spot_angle: float = 55.0,
        map_size: tuple[int, int] | None = None,
        name: str | None = None,
    ):
        w, h = self._require_map_size(map_size)  # type: ignore[attr-defined]
        pos = tile_to_world(float(row), float(col), h, w, z=-float(height))
        k = str(kind).strip().lower()
        if k == "point":
            return self.add_point_light(pos, color, intensity=intensity, range_=range_, name=name)
        if k == "spot":
            if target_tile is not None:
                tr, tc = float(target_tile[0]), float(target_tile[1])
                tpos = tile_to_world(tr, tc, h, w, z=0.0)
                fwd = normalize3([tpos[0] - pos[0], tpos[1] - pos[1], tpos[2] - pos[2]], fallback=(0.0, 0.0, 1.0))
            else:
                fwd = (0.0, 0.0, 1.0)
            return self.add_spot_light(pos, fwd, color, intensity=intensity, range_=range_, spot_angle=spot_angle, name=name)
        raise ValueError(f"Unsupported lamp kind {kind!r}; expected 'point' or 'spot'")

    def add_overhead_panel(
        self,
        r0: float,
        c0: float,
        r1: float,
        c1: float,
        *,
        color: Vec3Like,
        intensity: float = 1.4,
        range_: float = 8.5,
        height: float = 2.8,
        pad: float = 0.0,
        map_size: tuple[int, int] | None = None,
        name: str | None = None,
    ):
        w, h = self._require_map_size(map_size)  # type: ignore[attr-defined]
        min_r, max_r = min(float(r0), float(r1)), max(float(r0), float(r1))
        min_c, max_c = min(float(c0), float(c1)), max(float(c0), float(c1))
        pos = tile_to_world(0.5 * (min_r + max_r), 0.5 * (min_c + max_c), h, w, z=-float(height))
        area_w = max(0.2, (max_c - min_c + 1.0) + 2.0 * float(pad))
        area_h = max(0.2, (max_r - min_r + 1.0) + 2.0 * float(pad))
        return self.add_area_light(
            pos,
            color,
            intensity=intensity,
            range_=range_,
            size=(area_w, area_h),
            forward=(0.0, 0.0, 1.0),
            name=name,
        )


__all__ = [
    "LightingMixin",
    "_extract_lighting_payload",
    "_normalize_dir_light",
    "_normalize_local_light",
    "_normalize_v2_lighting",
    "_parse_light_type",
    "default_lighting",
]
