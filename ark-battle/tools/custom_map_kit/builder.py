"""Fluent Custom Map Authoring SDK (`CustomMapBuilder`) for Arknights 4-layer custom maps.

Clean modular facade delegating math, lighting, water, terrain/brushing, and
validation/export to ``custom_map_kit._builder.*`` while keeping 100% public import
and fluent API compatibility.
"""
from __future__ import annotations

import copy
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ._builder import (  # noqa: F401
    CoordLike,
    LightingMixin,
    TerrainMixin,
    Vec2Like,
    Vec3Like,
    WaterMixin,
    _extract_lighting_payload,
    _normalize_coord,
    _normalize_dir_light,
    _normalize_local_light,
    _normalize_v2_lighting,
    _parse_light_type,
    _rgba4,
    _vec2,
    _vec3,
    build_light_basis,
    cross3,
    default_lighting,
    dot3,
    euler_deg_to_basis,
    export_bundle_files,
    normalize3,
    tile_to_world,
    validate_config,
)
from .functional_catalog import (  # noqa: F401
    A_CLASS_NATIVE_EFFECT_TILES,
    COMMON_FUNCTIONAL_PACK_NAME,
    DEFAULT_REALTIME_SHADER_BUNDLE,
    DEFAULT_SCENE_PACKS_ROOT,
    DEFAULT_THEME_PACKS_ROOT,
    FALLBACK_SHADOW_PROFILES,
    MASTER_MECHANICS_CATALOG_NAME,
    MASTER_WATER_CATALOG_NAME,
    MECHANICS_PRESET_FILENAME,
    WATER_PRESETS,
    _HIGHLAND_A_CLASS_TILES,
    _LIGHTING_META_KEYS,
    _SURFACE_FILE_KEYS,
    _clamp_rule_flush_z,
    _import_theme_adapters_module,
    _is_client_game_bundle,
    _iter_asset_refs,
    _load_catalog_list,
    _resolve_asset_path_str,
    _resolve_canonical_theme_id,
    _resolve_legacy_tag_for_theme,
    _rewrite_surface_paths,
    _rewrite_tile_rule_paths,
    _surface_is_transparent,
    _try_import_official_registry,
    get_theme_mechanics,
    list_theme_mechanics,
    list_water_presets,
    list_waters,
    rewrite_surface_paths,
    rewrite_tile_rule_paths,
)
from .schema import (  # noqa: F401
    LEGACY_LIGHTING_KEYS,
    LIGHT_TYPE_AREA,
    LIGHT_TYPE_POINT,
    LIGHT_TYPE_SPOT,
    MAX_LOCAL_LIGHTS,
    VALID_BUILDABLE_STRS,
    VALID_CAMERA_COMPONENT_TYPES,
    VALID_DIRECTOR_ACTIONS,
    VALID_DIRECTOR_EVENTS,
    VALID_DIRECTOR_OPS,
    VALID_FUNCTIONAL_STYLE_MODES,
    VALID_HEIGHT_STRS,
    VALID_HIGHLIGHT_CAMERA_MODES,
    VALID_LIGHT_TYPES,
    VALID_OCCUPANT_MODES,
    VALID_PROP_ALIGNS,
    VALID_RENDERERS,
    VALID_SPINE_INTERSECT_MODES,
    VALID_SPINE_INTERSECT_SCOPES,
    VALID_SURFACE_SLOTS,
    VALID_TRANSITION_TYPES,
    VALID_VISION_MODES,
    VALID_VOID_POLICIES,
    _LEGACY_ATMOSPHERE_LIGHTING_KEYS,
    _clean_float,
    _is_num,
    default_components,
    extract_custom_map_planner_deps,
    merge_explicit_vision_modes,
    normalize_camera_component,
    normalize_director_rule,
    normalize_region_spec,
    normalize_vision_component,
    normalize_visual_layer_spec,
    validate_components,
    validate_director,
    validate_regions,
    validate_vars,
    validate_visual_layers,
)


class CustomMapBuilder(LightingMixin, WaterMixin, TerrainMixin):
    """Chainable fluent builder for Arknights v2 custom map configurations."""

    def __init__(self, base_config: dict[str, Any] | None = None) -> None:
        if base_config is None:
            self._cfg: dict[str, Any] = {
                "enabled": True,
                "components": default_components(),
                "lighting": default_lighting(),
            }
        else:
            if not isinstance(base_config, Mapping):
                raise TypeError("base_config must be a mapping or None")
            self._cfg = copy.deepcopy(dict(base_config))
            self._cfg.setdefault("enabled", True)
        self._stashed_sun: dict[str, Any] | None = None
        self._mounted_packs: dict[str, dict[str, Any]] = {}
        self._theme_aliases: dict[str, str] = {}
        self._primary_theme: str | None = None
        self._theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT
        self._map_size: tuple[int, int] | None = None
        self._donor_local_lights_sample: list[dict[str, Any]] = []
        self._applied_mechanics_themes: list[str] = []

    # -----------------------------------------------------------------------
    # Constructors / Theme Pack Loaders
    # -----------------------------------------------------------------------
    @classmethod
    def from_config_file(
        cls,
        path: str | Path,
        *,
        upgrade_lighting: bool = False,
    ) -> CustomMapBuilder:
        cfg_path = Path(path)
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"Expected JSON object in {cfg_path}, got {type(data).__name__}")
        builder = cls(data)
        if upgrade_lighting:
            builder.upgrade_to_v2_lighting()
        return builder

    @classmethod
    def _find_standalone_pack_dir(
        cls,
        theme_id: str | Path,
        theme_packs_root: str | Path | None = None,
    ) -> tuple[str, Path]:
        root = Path(theme_packs_root) if theme_packs_root is not None else DEFAULT_THEME_PACKS_ROOT
        cand_path = Path(theme_id)
        if cand_path.is_dir() and (cand_path / "pack_manifest.json").is_file():
            mf = json.loads((cand_path / "pack_manifest.json").read_text(encoding="utf-8"))
            return str(mf.get("canonical_id") or cand_path.name), cand_path.resolve()

        raw_str = str(theme_id).strip()
        cid = _resolve_canonical_theme_id(raw_str)
        pack_dir = root / cid
        if pack_dir.is_dir() and (pack_dir / "pack_manifest.json").is_file():
            return cid, pack_dir.resolve()

        direct_dir = root / raw_str
        if direct_dir.is_dir() and (direct_dir / "pack_manifest.json").is_file():
            mf = json.loads((direct_dir / "pack_manifest.json").read_text(encoding="utf-8"))
            return str(mf.get("canonical_id") or raw_str), direct_dir.resolve()

        raise FileNotFoundError(
            f"Standalone Theme Pack v2 not found for {theme_id!r} (resolved={cid!r}) under {root}"
        )

    @classmethod
    def from_theme_pack(
        cls,
        theme_id: str | Path,
        theme_key: str | None = None,
        *,
        mode: str | None = None,
        theme_packs_root: str | Path | None = None,
        scene_packs_root: str | Path | None = None,
        scene_ab: str | Path | None = None,
        stage_id: str | None = None,
        map_size: tuple[int, int] | None = None,
        include_donor_lights: bool = False,
        include_mechanics: bool = False,
    ) -> CustomMapBuilder:
        if mode is not None and mode not in ("standalone", "snapshot"):
            raise ValueError(f"Unsupported mode {mode!r}; expected 'standalone' or 'snapshot'")

        p_in = Path(theme_id)
        is_explicit_snapshot_path = (
            p_in.is_file()
            or (
                p_in.is_dir()
                and (p_in / "map_config.json").is_file()
                and not (p_in / "pack_manifest.json").is_file()
            )
        )
        use_snapshot = mode == "snapshot" or (mode is None and (theme_key is not None or is_explicit_snapshot_path))

        if use_snapshot:
            if p_in.is_file():
                base_cfg_path = p_in
                eff_key = theme_key or p_in.parent.name
            elif p_in.is_dir() and (p_in / "map_config.json").is_file():
                base_cfg_path = p_in / "map_config.json"
                eff_key = theme_key or p_in.name
            else:
                sroot = Path(scene_packs_root) if scene_packs_root is not None else DEFAULT_SCENE_PACKS_ROOT
                ltag = _resolve_legacy_tag_for_theme(str(theme_id))
                base_cfg_path = sroot / ltag / "map_config.json"
                if not base_cfg_path.is_file():
                    raise FileNotFoundError(
                        f"Snapshot scene pack map_config.json not found for {theme_id!r}: {base_cfg_path}"
                    )
                eff_key = theme_key or ltag

            builder = cls.from_config_file(base_cfg_path)
            if theme_packs_root is not None:
                builder._theme_packs_root = Path(theme_packs_root)

            resolved_ab: Path | None = Path(scene_ab) if scene_ab is not None else None
            if resolved_ab is None and stage_id is not None:
                light_extractor = _import_theme_adapters_module("light_extractor")
                found = light_extractor.find_stage_scene_ab(stage_id)
                if found is None:
                    raise FileNotFoundError(f"Could not locate scene AssetBundle for stage_id={stage_id!r}")
                resolved_ab = Path(found)

            raw_lights: dict[str, Any] | None = None
            if resolved_ab is not None:
                light_extractor = _import_theme_adapters_module("light_extractor")
                raw_lights = light_extractor.extract_raw_scene_lights(resolved_ab)

            builder.apply_theme_lighting(eff_key, raw_lights=raw_lights)
            if map_size is not None:
                builder.set_map_size(map_size[0], map_size[1])
            return builder

        root = Path(theme_packs_root) if theme_packs_root is not None else DEFAULT_THEME_PACKS_ROOT
        cid, pack_dir = cls._find_standalone_pack_dir(theme_id, theme_packs_root=root)

        defaults_path = pack_dir / "defaults.json"
        if not defaults_path.is_file():
            raise FileNotFoundError(f"Missing defaults.json in theme pack {pack_dir}")
        defaults = json.loads(defaults_path.read_text(encoding="utf-8"))
        if not isinstance(defaults, dict):
            raise ValueError(f"Expected JSON object in {defaults_path}")

        cfg: dict[str, Any] = {
            "enabled": True,
            "asset_root": str(pack_dir),
            "components": default_components(),
            "void_policy": str(defaults.get("void_policy", "auto_outer_forbidden")),
            "preserve_backdrop": bool(defaults.get("preserve_backdrop", False)),
            "preserve_animated_props": bool(defaults.get("preserve_animated_props", False)),
            "hide_baked_scene": bool(defaults.get("hide_baked_scene", True)),
            "enable_native_tile_highlights": bool(defaults.get("enable_native_tile_highlights", True)),
            "enable_water_system": bool(defaults.get("enable_water_system", True)),
            "enable_special_surfaces": bool(defaults.get("enable_special_surfaces", True)),
            "enable_env_lighting_bridge": bool(defaults.get("enable_env_lighting_bridge", False)),
        }
        if "fallback_bg_color" in defaults and isinstance(defaults["fallback_bg_color"], Sequence):
            cfg["fallback_bg_color"] = _vec3(defaults["fallback_bg_color"], "fallback_bg_color")
        else:
            cfg["fallback_bg_color"] = [0.09, 0.105, 0.135]

        # Zero-Shell theme-driven scene parameters (extracted from official source scenes).
        if defaults.get("highland_height") is not None:
            cfg["highland_height"] = _clean_float(float(defaults["highland_height"]), 4)
        for ck in ("emission_color", "highland_emission_color"):
            if defaults.get(ck) is not None:
                cval = defaults[ck]
                cfg[ck] = str(cval).strip() if isinstance(cval, str) else _vec3(cval, ck)
        if "camera_effect" in defaults and defaults["camera_effect"] is not None:
            cfg["camera_effect"] = str(defaults["camera_effect"]).strip()
        if isinstance(defaults.get("map_effects"), list):
            cfg["map_effects"] = [str(x).strip() for x in defaults["map_effects"] if str(x or "").strip()]
        if defaults.get("camera_background_color") is not None:
            cbg = defaults["camera_background_color"]
            cfg["camera_background_color"] = (
                str(cbg).strip() if isinstance(cbg, str) else _vec3(cbg, "camera_background_color")
            )

        for scalar_k in (
            "albedo_gain", "merge_highlands", "bevel_width", "bevel_drop", "skirt_depth",
            "pit_depth", "top_uv_scale", "cliff_uv_scale", "contact_ao_enabled",
            "contact_ao_strength", "contact_ao_width", "grid_lines_enabled", "grid_line_alpha",
            "cliff_bottom_shade", "forbidden_shade", "floor_shade",
        ):
            if scalar_k in defaults and defaults[scalar_k] is not None:
                cfg[scalar_k] = copy.deepcopy(defaults[scalar_k])

        for map_k in ("surfaces", "tile_meshes", "tile_key_styles"):
            if isinstance(defaults.get(map_k), Mapping) and defaults[map_k]:
                cfg[map_k] = copy.deepcopy(dict(defaults[map_k]))
        for arr_k in ("edge_trims", "under_supports", "backdrop_ring"):
            if isinstance(defaults.get(arr_k), list) and defaults[arr_k]:
                cfg[arr_k] = copy.deepcopy(defaults[arr_k])

        wp = defaults.get("water_preset")
        if isinstance(wp, Mapping) and wp:
            if wp.get("surface_z") is not None:
                cfg["water_surface_z"] = _clean_float(float(wp["surface_z"]), 4)
            if wp.get("basin_depth") is not None:
                cfg["water_basin_depth"] = _clean_float(float(wp["basin_depth"]), 4)
            if wp.get("bundle_path") and wp.get("asset_name"):
                ws: dict[str, Any] = {
                    "bundle_path": str(wp["bundle_path"]),
                    "asset_name": str(wp["asset_name"]),
                    "render_queue": 2960,
                }
                if isinstance(wp.get("dep_bundles"), list) and wp["dep_bundles"]:
                    ws["dep_bundles"] = [str(d) for d in wp["dep_bundles"] if str(d or "").strip()]
                if isinstance(wp.get("color_overrides"), Mapping) and wp["color_overrides"]:
                    ws["color_overrides"] = {
                        str(k): _rgba4(v, f"water_preset.color_overrides.{k}")
                        for k, v in wp["color_overrides"].items()
                    }
                if isinstance(wp.get("float_overrides"), Mapping) and wp["float_overrides"]:
                    ws["float_overrides"] = {
                        str(k): _clean_float(float(v), 4)
                        for k, v in wp["float_overrides"].items()
                    }
                cfg["water_surface"] = ws
            elif isinstance(wp.get("surface"), Mapping) and wp["surface"]:
                ws = copy.deepcopy(dict(wp["surface"]))
                if not any(ws.get(k) for k in ("texture_path", "bundle_path", "atlas_rect", "shader_name")):
                    ws.pop("allow_null_main_tex", None)
                if ws.get("render_queue") == 3000 and str(ws.get("blend_mode", "")).lower() in ("transparent", "fade"):
                    ws["render_queue"] = 2960
                cfg["water_surface"] = ws
            if isinstance(wp.get("basin"), Mapping) and wp["basin"]:
                wb = copy.deepcopy(dict(wp["basin"]))
                if not any(wb.get(k) for k in ("texture_path", "bundle_path", "atlas_rect", "shader_name")):
                    wb.pop("allow_null_main_tex", None)
                cfg["water_basin"] = wb

        builder = cls(cfg)
        builder._theme_packs_root = root
        builder._primary_theme = cid
        builder.mount_theme_pack(pack_dir, alias=cid, theme_packs_root=root)

        lp_path = pack_dir / "lighting_preset.json"
        if lp_path.is_file():
            raw_lp = json.loads(lp_path.read_text(encoding="utf-8"))
            if isinstance(raw_lp, Mapping):
                lighting_dict, donor_sample = _extract_lighting_payload(raw_lp)
                builder._donor_local_lights_sample = donor_sample
                if include_donor_lights and donor_sample and not lighting_dict.get("local_lights"):
                    lighting_dict["local_lights"] = copy.deepcopy(donor_sample)
                builder.set_lighting(lighting_dict)
        else:
            builder.apply_theme_lighting(cid)

        if not include_donor_lights and not (builder._cfg.get("lighting") or {}).get("local_lights"):
            builder.ensure_standalone_visibility()
        if include_mechanics and (pack_dir / MECHANICS_PRESET_FILENAME).is_file():
            builder.apply_theme_mechanics(cid, theme_packs_root=root)
        if map_size is not None:
            builder.set_map_size(map_size[0], map_size[1])
        return builder

    def apply_theme_defaults(
        self,
        theme_id: str | Path,
        *,
        apply_lighting: bool = True,
        theme_packs_root: str | Path | None = None,
    ) -> CustomMapBuilder:
        root = Path(theme_packs_root) if theme_packs_root is not None else self._theme_packs_root
        tmp = CustomMapBuilder.from_theme_pack(theme_id, mode="standalone", theme_packs_root=root)
        tmp_cfg = tmp.to_config()
        for k in (
            "asset_root", "void_policy", "preserve_backdrop", "preserve_animated_props",
            "fallback_bg_color", "albedo_gain", "highland_height", "emission_color",
            "highland_emission_color", "camera_effect", "map_effects", "camera_background_color",
            "surfaces", "tile_meshes", "tile_key_styles",
            "edge_trims", "under_supports", "backdrop_ring", "water_surface", "water_basin",
            "water_surface_z", "water_basin_depth",
        ):
            if k in tmp_cfg:
                self._cfg[k] = copy.deepcopy(tmp_cfg[k])
        self._primary_theme = tmp._primary_theme
        self._theme_packs_root = root
        self._mounted_packs.update(copy.deepcopy(tmp._mounted_packs))
        self._theme_aliases.update(tmp._theme_aliases)
        if apply_lighting and isinstance(tmp_cfg.get("lighting"), Mapping):
            self.set_lighting(tmp_cfg["lighting"])
        return self

    def clone(self) -> CustomMapBuilder:
        cloned = CustomMapBuilder(self._cfg)
        cloned._stashed_sun = copy.deepcopy(self._stashed_sun)
        cloned._mounted_packs = copy.deepcopy(self._mounted_packs)
        cloned._theme_aliases = dict(self._theme_aliases)
        cloned._primary_theme = self._primary_theme
        cloned._theme_packs_root = self._theme_packs_root
        cloned._map_size = self._map_size
        cloned._donor_local_lights_sample = copy.deepcopy(self._donor_local_lights_sample)
        cloned._applied_mechanics_themes = list(self._applied_mechanics_themes)
        return cloned

    # -----------------------------------------------------------------------
    # Theme Pack Mounting & Brush / Prop Catalog Queries
    # -----------------------------------------------------------------------
    def mount_theme_pack(
        self,
        theme_id: str | Path,
        alias: str | None = None,
        *,
        theme_packs_root: str | Path | None = None,
    ) -> CustomMapBuilder:
        root = Path(theme_packs_root) if theme_packs_root is not None else self._theme_packs_root
        cid, pack_dir = self._find_standalone_pack_dir(theme_id, theme_packs_root=root)

        mf_path = pack_dir / "pack_manifest.json"
        manifest = json.loads(mf_path.read_text(encoding="utf-8")) if mf_path.is_file() else {}
        def_path = pack_dir / "defaults.json"
        defaults = json.loads(def_path.read_text(encoding="utf-8")) if def_path.is_file() else {}

        brushes = _load_catalog_list(pack_dir / "catalogs" / "brushes.json", ("brushes", "tile_brushes"))
        props = _load_catalog_list(pack_dir / "catalogs" / "props.json", ("props", "prop_assets"))
        decals = _load_catalog_list(pack_dir / "catalogs" / "decals.json", ("decals",))

        if not self._cfg.get("asset_root"):
            self._cfg["asset_root"] = str(pack_dir)
            if self._primary_theme is None:
                self._primary_theme = cid

        brush_by_id: dict[str, dict[str, Any]] = {}
        brush_by_id_ci: dict[str, str] = {}
        for b in brushes:
            bid = str(b.get("brush_id") or "").strip()
            if bid:
                brush_by_id[bid] = b
                brush_by_id_ci.setdefault(bid.lower(), bid)

        prop_by_id: dict[str, dict[str, Any]] = {}
        prop_by_id_ci: dict[str, str] = {}
        for p in props:
            pid = str(p.get("prop_id") or "").strip()
            if pid:
                prop_by_id[pid] = p
                prop_by_id_ci.setdefault(pid.lower(), pid)

        self._mounted_packs[cid] = {
            "canonical_id": cid,
            "pack_dir": pack_dir,
            "manifest": manifest,
            "defaults": defaults,
            "brushes": brushes,
            "props": props,
            "decals": decals,
            "brush_by_id": brush_by_id,
            "brush_by_id_ci": brush_by_id_ci,
            "prop_by_id": prop_by_id,
            "prop_by_id_ci": prop_by_id_ci,
            "water_preset": copy.deepcopy(defaults.get("water_preset"))
            if isinstance(defaults.get("water_preset"), Mapping)
            else None,
        }

        self._theme_aliases[cid.lower()] = cid
        if alias:
            self._theme_aliases[str(alias).strip().lower()] = cid
        for mk in ("legacy_tag", "stage_id", "official_code", "series_id"):
            mv = str(manifest.get(mk) or "").strip().lower()
            if mv:
                self._theme_aliases.setdefault(mv, cid)
        if isinstance(theme_id, str):
            self._theme_aliases.setdefault(theme_id.strip().lower(), cid)
        return self

    def _is_primary_pack(self, pack: Mapping[str, Any]) -> bool:
        ar = self._cfg.get("asset_root")
        if not ar:
            return False
        try:
            return Path(ar).resolve() == Path(pack["pack_dir"]).resolve()
        except OSError:
            return str(ar) == str(pack["pack_dir"])

    def _resolve_mounted_pack(self, theme: str | None) -> dict[str, Any]:
        if theme is None:
            if self._primary_theme and self._primary_theme in self._mounted_packs:
                return self._mounted_packs[self._primary_theme]
            if self._mounted_packs:
                return next(iter(self._mounted_packs.values()))
            raise ValueError(
                "No Theme Pack mounted; construct with from_theme_pack(...) or call mount_theme_pack(...)"
            )
        norm = str(theme).strip().lower()
        if norm in self._theme_aliases and self._theme_aliases[norm] in self._mounted_packs:
            return self._mounted_packs[self._theme_aliases[norm]]
        cid = _resolve_canonical_theme_id(str(theme))
        if cid in self._mounted_packs:
            self._theme_aliases[norm] = cid
            return self._mounted_packs[cid]
        self.mount_theme_pack(theme)
        resolved_cid = self._theme_aliases.get(norm) or _resolve_canonical_theme_id(str(theme))
        return self._mounted_packs[resolved_cid]

    def _iter_search_packs(self, theme: str | None) -> list[dict[str, Any]]:
        if theme is not None:
            return [self._resolve_mounted_pack(theme)]
        ordered: list[dict[str, Any]] = []
        if self._primary_theme and self._primary_theme in self._mounted_packs:
            ordered.append(self._mounted_packs[self._primary_theme])
        for cid, pack in self._mounted_packs.items():
            if cid != self._primary_theme:
                ordered.append(pack)
        return ordered

    def _decorate_catalog_entry(self, entry: Mapping[str, Any], pack: Mapping[str, Any]) -> dict[str, Any]:
        out = copy.deepcopy(dict(entry))
        keep_rel = self._is_primary_pack(pack)
        pack_dir = Path(pack["pack_dir"])
        if out.get("mesh_path"):
            out["mesh_path"] = _resolve_asset_path_str(str(out["mesh_path"]), pack_dir, keep_relative=keep_rel)
        if out.get("bundle_path"):
            out["bundle_path"] = _resolve_asset_path_str(str(out["bundle_path"]), pack_dir, keep_relative=keep_rel)
        if isinstance(out.get("material"), Mapping):
            out["material"] = rewrite_surface_paths(out["material"], pack_dir, keep_relative=keep_rel)
        out["theme"] = str(pack["canonical_id"])
        return out

    @staticmethod
    def _matches_role(entry: Mapping[str, Any], role: str | None) -> bool:
        if role is None:
            return True
        want = str(role).strip().lower()
        if str(entry.get("role") or "").strip().lower() == want:
            return True
        roles = entry.get("roles")
        if isinstance(roles, Sequence) and not isinstance(roles, (str, bytes)):
            return any(str(r).strip().lower() == want for r in roles)
        return False

    def _list_catalog(self, catalog_key: str, theme: str | None = None, role: str | None = None) -> list[dict[str, Any]]:
        return [
            self._decorate_catalog_entry(entry, pack)
            for pack in self._iter_search_packs(theme)
            for entry in pack[catalog_key]
            if self._matches_role(entry, role)
        ]

    def _get_catalog_item(
        self,
        id_map_key: str,
        ci_map_key: str,
        item_id: str,
        label: str,
        theme: str | None = None,
    ) -> dict[str, Any]:
        key = str(item_id).strip()
        key_ci = key.lower()
        for pack in self._iter_search_packs(theme):
            if key in pack[id_map_key]:
                return self._decorate_catalog_entry(pack[id_map_key][key], pack)
            ci_hit = pack[ci_map_key].get(key_ci)
            if ci_hit is not None:
                return self._decorate_catalog_entry(pack[id_map_key][ci_hit], pack)
        searched = [p["canonical_id"] for p in self._iter_search_packs(theme)]
        raise KeyError(f"{label} {item_id!r} not found in mounted theme pack(s): {searched}")

    def list_brushes(self, theme: str | None = None, role: str | None = None) -> list[dict[str, Any]]:
        return self._list_catalog("brushes", theme=theme, role=role)

    def list_props(self, theme: str | None = None, role: str | None = None) -> list[dict[str, Any]]:
        return self._list_catalog("props", theme=theme, role=role)

    def get_brush(self, brush_id: str, theme: str | None = None) -> dict[str, Any]:
        return self._get_catalog_item("brush_by_id", "brush_by_id_ci", brush_id, "Brush", theme=theme)

    def get_prop(self, prop_id: str, theme: str | None = None) -> dict[str, Any]:
        return self._get_catalog_item("prop_by_id", "prop_by_id_ci", prop_id, "Prop", theme=theme)

    # -----------------------------------------------------------------------
    # Explicit Components, Regions, Visual Layers, Vars, Director & Mechanics
    # -----------------------------------------------------------------------
    def _ensure_components(self) -> dict[str, Any]:
        comps = self._cfg.get("components")
        if not isinstance(comps, dict):
            comps = default_components()
            self._cfg["components"] = comps
        comps.setdefault("camera", {"type": "none"})
        comps.setdefault("vision", {"mode": "none"})
        return comps

    def mount_camera(
        self,
        type: str = "none",
        *,
        view_level: int = 2,
        start_grid: CoordLike | None = None,
        origin_offset: Vec3Like = (0.0, 0.0, 0.0),
        move_time: float = 2.5,
        view_mode: str | None = None,
        view_pos: Vec3Like | None = None,
        fov: float | None = None,
    ) -> CustomMapBuilder:
        self._ensure_components()["camera"] = normalize_camera_component(
            type,
            view_level=view_level,
            start_grid=start_grid,
            origin_offset=origin_offset,
            move_time=move_time,
            view_mode=view_mode,
            view_pos=view_pos,
            fov=fov,
        )
        return self

    def enable_large_map_camera(self, start_grid: CoordLike | None = None, view_level: int = 2) -> CustomMapBuilder:
        return self.mount_camera("draggable", view_level=view_level, start_grid=start_grid)

    def mount_vision(self, mode: str = "none") -> CustomMapBuilder:
        vis = normalize_vision_component(mode)
        norm = vis["mode"]
        self._ensure_components()["vision"] = vis
        self._cfg["dynamic_highlight_camera_mode"] = norm
        if norm != "none":
            self._cfg["enable_env_lighting_bridge"] = True
        return self

    def set_per_cell_ground_graphics(self, enabled: bool) -> CustomMapBuilder:
        self._cfg["per_cell_ground_graphics"] = bool(enabled)
        return self

    def set_dynamic_highlight_camera(self, mode: str) -> CustomMapBuilder:
        return self.mount_vision(mode)

    def set_preserve_backdrop(
        self,
        enabled: bool,
        *,
        preserve_animated_props: bool | None = None,
    ) -> CustomMapBuilder:
        self._cfg["preserve_backdrop"] = bool(enabled)
        if preserve_animated_props is not None:
            self._cfg["preserve_animated_props"] = bool(preserve_animated_props)
        return self

    def set_map_size(self, width: int, height: int) -> CustomMapBuilder:
        w, h = int(width), int(height)
        if w <= 0 or h <= 0:
            raise ValueError(f"Map dimensions must be positive, got ({w}, {h})")
        self._map_size = (w, h)
        return self

    def _require_map_size(self, map_size: tuple[int, int] | Sequence[int] | None) -> tuple[int, int]:
        if map_size is not None:
            seq = list(map_size)
            if len(seq) != 2:
                raise ValueError(f"map_size must be (width, height), got {map_size!r}")
            w, h = int(seq[0]), int(seq[1])
            if w <= 0 or h <= 0:
                raise ValueError(f"map_size dimensions must be positive, got ({w}, {h})")
            return w, h
        if self._map_size is not None:
            return self._map_size
        raise ValueError(
            "map_size=(width, height) is required; call builder.set_map_size(width, height) "
            "or pass map_size=(width, height) explicitly"
        )

    def define_region(
        self,
        name: str,
        *,
        rects: Sequence[Sequence[int]] | None = None,
        tiles: Sequence[CoordLike] | None = None,
        tags: Sequence[str] | None = None,
        exclude_rects: Sequence[Sequence[int]] | None = None,
        exclude_tiles: Sequence[CoordLike] | None = None,
    ) -> CustomMapBuilder:
        rname = str(name or "").strip()
        if not rname:
            raise ValueError("region name cannot be empty")
        self._cfg.setdefault("regions", {})[rname] = normalize_region_spec(
            rects=rects, tiles=tiles, tags=tags, exclude_rects=exclude_rects, exclude_tiles=exclude_tiles
        )
        return self

    def add_visual_layer(
        self,
        name: str,
        *,
        initial_visible: bool = True,
        props: Sequence[Mapping[str, Any]] | None = None,
        tile_overrides: Sequence[Mapping[str, Any]] | None = None,
    ) -> CustomMapBuilder:
        spec = normalize_visual_layer_spec(
            name, initial_visible=initial_visible, props=props, tile_overrides=tile_overrides
        )
        layers = self._cfg.setdefault("visual_layers", [])
        for idx, existing in enumerate(layers):
            if isinstance(existing, Mapping) and existing.get("name") == spec["name"]:
                layers[idx] = spec
                return self
        layers.append(spec)
        return self

    def add_prop_to_layer(
        self,
        layer_name: str,
        prop_id: str,
        row: int,
        col: int,
        *,
        theme: str | None = None,
        align: str | None = None,
        offset: Vec3Like = (0.0, 0.0, 0.0),
        rotation_deg: Vec3Like = (0.0, 0.0, 0.0),
        scale: Vec3Like | float = (1.0, 1.0, 1.0),
        fit_xy: float = 0.0,
        cast_shadows: bool = True,
        receive_shadows: bool = True,
        name: str | None = None,
        initial_visible: bool = True,
    ) -> CustomMapBuilder:
        lname = str(layer_name or "").strip()
        if not lname:
            raise ValueError("layer_name cannot be empty")
        prop = self.get_prop(prop_id, theme=theme)
        entry = self._build_prop_entry(
            name=str(name or prop.get("prop_id") or prop_id),
            mesh_path=str(prop["mesh_path"]),
            row=int(row),
            col=int(col),
            offset=offset,
            rotation_deg=rotation_deg,
            scale=scale,
            material=prop.get("material"),
            align=str(align or prop.get("default_align") or "base_on_surface"),
            cast_shadows=cast_shadows,
            receive_shadows=receive_shadows,
            fit_xy=float(fit_xy) if fit_xy and float(fit_xy) > 0.0 else None,
            bundle_path=prop.get("bundle_path"),
            asset_name=prop.get("asset_name"),
        )
        return self.add_raw_prop(entry, layer_name=lname, initial_visible=initial_visible)

    def set_var(self, key: str, value: Any) -> CustomMapBuilder:
        k = str(key or "").strip()
        if not k:
            raise ValueError("var key cannot be empty")
        if value is not None and not isinstance(value, (bool, int, float, str)):
            raise TypeError(f"var {k!r} must be int/float/bool/str, got {type(value).__name__}")
        self._cfg.setdefault("vars", {})[k] = value
        return self

    def add_director_rule(
        self,
        id: str,
        *,
        on: Mapping[str, Any],
        do: Sequence[Mapping[str, Any]],
        conditions: Sequence[Mapping[str, Any]] | None = None,
        once: bool = True,
    ) -> CustomMapBuilder:
        rule = normalize_director_rule(id, on=on, do=do, conditions=conditions, once=once)
        self._cfg.setdefault("director", []).append(rule)
        return self

    def get_theme_mechanics(
        self,
        theme_id: str | Path | None = None,
        *,
        theme_packs_root: str | Path | None = None,
    ) -> dict[str, Any]:
        root = Path(theme_packs_root) if theme_packs_root is not None else self._theme_packs_root
        target = theme_id
        if target is None:
            if not self._primary_theme:
                raise ValueError("theme_id is required when no primary theme pack is loaded")
            target = self._primary_theme
        elif isinstance(target, str):
            norm = target.strip().lower()
            if norm in self._theme_aliases:
                target = self._theme_aliases[norm]
        return get_theme_mechanics(target, theme_packs_root=root)

    def list_theme_mechanics(
        self,
        *,
        tier: int | None = None,
        theme_packs_root: str | Path | None = None,
    ) -> list[dict[str, Any]]:
        root = Path(theme_packs_root) if theme_packs_root is not None else self._theme_packs_root
        return list_theme_mechanics(tier=tier, theme_packs_root=root)

    def apply_theme_mechanics(
        self,
        theme_id: str | Path,
        level_builder: Any | None = None,
        *,
        include_recommended_traps: bool = False,
        mount_vision: bool = False,
        theme_packs_root: str | Path | None = None,
    ) -> CustomMapBuilder:
        root = Path(theme_packs_root) if theme_packs_root is not None else self._theme_packs_root
        preset = self.get_theme_mechanics(theme_id, theme_packs_root=root)
        cid = str(preset.get("canonical_id") or _resolve_canonical_theme_id(str(theme_id)))

        pack_dir: Path | None = None
        cand_p = Path(theme_id)
        if cand_p.is_dir() and (cand_p / MECHANICS_PRESET_FILENAME).is_file():
            pack_dir = cand_p.resolve()
        elif cand_p.is_file() and cand_p.name == MECHANICS_PRESET_FILENAME:
            pack_dir = cand_p.parent.resolve()
        elif (root / cid).is_dir():
            pack_dir = (root / cid).resolve()

        if preset.get("requires_per_cell_ground_graphics"):
            self.set_per_cell_ground_graphics(True)

        if mount_vision:
            hl_mode = str(preset.get("highlight_camera_mode") or "none").strip().lower()
            if hl_mode in VALID_VISION_MODES and hl_mode != "none":
                comps = self._ensure_components()
                cur_mode = str(
                    (comps.get("vision") or {}).get("mode")
                    or self._cfg.get("dynamic_highlight_camera_mode")
                    or "none"
                ).strip().lower()
                if cur_mode not in VALID_VISION_MODES:
                    cur_mode = "none"
                self.mount_vision(merge_explicit_vision_modes(cur_mode, hl_mode))

        tvo = preset.get("tile_visual_overrides")
        if isinstance(tvo, Mapping) and tvo:
            styles = self._cfg.setdefault("tile_key_styles", {})
            keep_rel = False
            if pack_dir is not None and self._cfg.get("asset_root"):
                try:
                    keep_rel = Path(str(self._cfg["asset_root"])).resolve() == pack_dir
                except OSError:
                    keep_rel = False
            for tk, rule in tvo.items():
                if not isinstance(rule, Mapping):
                    continue
                styles[str(tk)] = (
                    rewrite_tile_rule_paths(rule, pack_dir, keep_relative=keep_rel)
                    if pack_dir is not None
                    else copy.deepcopy(dict(rule))
                )

        if cid not in self._applied_mechanics_themes:
            self._applied_mechanics_themes.append(cid)

        if level_builder is not None:
            for es in preset.get("env_systems") or []:
                if isinstance(es, str) and es.strip():
                    level_builder.add_env_system(es.strip())
                elif isinstance(es, Mapping) and (es.get("prefab_key") or es.get("prefabKey")):
                    level_builder.add_env_system(
                        str(es.get("prefab_key") or es.get("prefabKey")),
                        blackboard=es.get("blackboard"),
                        profession_mask=es.get("profession_mask", es.get("professionMask", "ALL")),
                        buildable_mask=es.get("buildable_mask", es.get("buildableMask", "ALL")),
                        difficulty_mask=es.get("difficulty_mask", es.get("difficultyMask", "ALL")),
                    )
            for gb in preset.get("global_buffs") or []:
                if isinstance(gb, str) and gb.strip():
                    level_builder.add_global_buff(gb.strip())
                elif isinstance(gb, Mapping) and (gb.get("prefab_key") or gb.get("prefabKey")):
                    level_builder.add_global_buff(
                        str(gb.get("prefab_key") or gb.get("prefabKey")),
                        blackboard=gb.get("blackboard"),
                        via_rune=bool(gb.get("via_rune", False)),
                        rune_key=str(gb.get("rune_key", "env_gbuff_new")),
                    )
            for er in preset.get("extra_runes") or []:
                if isinstance(er, Mapping) and er.get("key"):
                    level_builder.add_rune(
                        str(er["key"]),
                        blackboard=er.get("blackboard"),
                        difficulty_mask=er.get("difficulty_mask", er.get("difficultyMask", "ALL")),
                        profession_mask=er.get("profession_mask", er.get("professionMask", "ALL")),
                        buildable_mask=er.get("buildable_mask", er.get("buildableMask", "ALL")),
                    )
            for tag in preset.get("map_tags") or []:
                if str(tag or "").strip():
                    level_builder.add_map_tag(str(tag))
            cbb = preset.get("config_blackboard")
            if isinstance(cbb, Mapping):
                for bk, bv in cbb.items():
                    level_builder.set_config_blackboard(str(bk), bv)
            elif isinstance(cbb, list):
                for item in cbb:
                    if isinstance(item, Mapping) and item.get("key"):
                        vs = item.get("valueStr")
                        level_builder.set_config_blackboard(
                            str(item["key"]),
                            item.get("value", 0.0),
                            value_str=str(vs) if vs is not None else None,
                        )
            if include_recommended_traps:
                for tr in preset.get("recommended_traps") or []:
                    if isinstance(tr, str) and tr.strip():
                        level_builder.add_token_card(tr.strip(), initial_cnt=2)
                    elif isinstance(tr, Mapping):
                        tid = str(tr.get("trap_id") or tr.get("id") or "").strip()
                        if not tid:
                            continue
                        if "row" in tr and "col" in tr:
                            level_builder.add_trap(
                                tid,
                                int(tr["row"]),
                                int(tr["col"]),
                                direction=tr.get("direction", "RIGHT"),
                                extra_bb=tr.get("extra_bb") or tr.get("blackboard"),
                            )
                        else:
                            level_builder.add_token_card(
                                tid,
                                initial_cnt=int(tr.get("initial_cnt", 2)),
                                extra_bb=tr.get("extra_bb") or tr.get("blackboard"),
                            )
        return self

    def set_highland_height(self, height: float) -> CustomMapBuilder:
        self._cfg["highland_height"] = _clean_float(max(0.05, min(1.50, float(height))), 4)
        return self

    def set_highlight_emission(
        self,
        emission_color: str | Sequence[float],
        highland_emission_color: str | Sequence[float] | None = None,
    ) -> CustomMapBuilder:
        self._cfg["emission_color"] = (
            str(emission_color).strip() if isinstance(emission_color, str) else _vec3(emission_color, "emission_color")
        )
        if highland_emission_color is not None:
            self._cfg["highland_emission_color"] = (
                str(highland_emission_color).strip()
                if isinstance(highland_emission_color, str)
                else _vec3(highland_emission_color, "highland_emission_color")
            )
        return self

    def set_camera_effect(self, camera_effect: str) -> CustomMapBuilder:
        """Set or explicitly suppress (with ``""``) the official camera VFX overlay."""
        self._cfg["camera_effect"] = str(camera_effect or "").strip()
        return self

    def set_map_effects(self, map_effects: Sequence[str]) -> CustomMapBuilder:
        self._cfg["map_effects"] = [str(x).strip() for x in map_effects if str(x or "").strip()]
        return self

    def set_camera_background_color(self, color: str | Sequence[float]) -> CustomMapBuilder:
        self._cfg["camera_background_color"] = (
            str(color).strip() if isinstance(color, str) else _vec3(color, "camera_background_color")
        )
        return self

    # -----------------------------------------------------------------------
    # Validation, Serialization & Portable Bundle Export
    # -----------------------------------------------------------------------
    def validate(self, check_files: bool = False) -> list[str]:
        return validate_config(self._cfg, check_files=check_files)

    def export_bundle(
        self,
        out_dir: str | Path,
        *,
        custom_level: Mapping[str, Any] | Path | Any | None = None,
    ) -> Path:
        return export_bundle_files(
            self._cfg,
            out_dir,
            custom_level=custom_level,
            primary_theme=self._primary_theme,
            mounted_themes=list(self._mounted_packs.keys()),
        )

    def to_config(self) -> dict[str, Any]:
        return copy.deepcopy(self._cfg)

    def save(self, path: str | Path, indent: int = 2) -> Path:
        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.to_config(), indent=indent, ensure_ascii=False, allow_nan=False)
        out_path.write_text(payload + "\n", encoding="utf-8")
        return out_path
