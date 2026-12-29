"""Water material catalog resolution and `WaterMixin` for `CustomMapBuilder`."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
import copy
import json
from pathlib import Path
from typing import Any

from custom_map_kit.functional_catalog import (
    WATER_PRESETS,
    _SURFACE_FILE_KEYS,
    _resolve_canonical_theme_id,
    list_waters,
    rewrite_surface_paths,
)
from custom_map_kit.schema import (
    VALID_SPINE_INTERSECT_MODES,
    VALID_SPINE_INTERSECT_SCOPES,
    _clean_float,
)
from custom_map_kit._builder.math3d import _rgba4


class WaterMixin:
    """Water material browsing, water region sheets, and quicksand Spine clipping."""

    _cfg: dict[str, Any]
    _theme_aliases: dict[str, str]
    _primary_theme: str | None
    _theme_packs_root: Path

    def list_waters(
        self,
        theme: str | None = None,
        family: str | None = None,
    ) -> list[dict[str, Any]]:
        """Browse authentic official Arknights water materials across exported Theme Packs."""
        eff_theme = theme
        if eff_theme is not None:
            norm = str(eff_theme).strip().lower()
            if norm in self._theme_aliases:
                eff_theme = self._theme_aliases[norm]
        return list_waters(
            theme=eff_theme,
            family=family,
            theme_packs_root=self._theme_packs_root,
        )

    def _enrich_official_water_entry(self, entry: Mapping[str, Any], hint_theme: str | None = None) -> dict[str, Any]:
        """Attach source pack dir & inherit real defaults.json water_preset.basin."""
        out = copy.deepcopy(dict(entry))
        cid_raw = str(out.get("canonical_theme_id") or out.get("theme") or hint_theme or "").strip()
        if not cid_raw:
            return out
        cid = self._theme_aliases.get(cid_raw.lower()) or _resolve_canonical_theme_id(cid_raw)
        pack_dir = self._theme_packs_root / cid
        if not pack_dir.is_dir():
            return out
        out.setdefault("_source_pack_dir", str(pack_dir.resolve()))
        def_path = pack_dir / "defaults.json"
        if def_path.is_file():
            try:
                d = json.loads(def_path.read_text(encoding="utf-8"))
                wp = d.get("water_preset")
                if isinstance(wp, Mapping):
                    if not isinstance(out.get("basin"), Mapping) or not out["basin"]:
                        if isinstance(wp.get("basin"), Mapping) and wp["basin"]:
                            out["basin"] = copy.deepcopy(dict(wp["basin"]))
                    for opt_k in (
                        "spine_intersect",
                        "spine_intersect_mode",
                        "spine_intersect_scope",
                        "spine_tint_color",
                        "spine_height_tweak",
                        "spine_height_offset",
                        "distort_enable",
                        "dynamic_tide",
                        "invisible_surface",
                    ):
                        if opt_k not in out and opt_k in wp and wp[opt_k] is not None:
                            out[opt_k] = copy.deepcopy(wp[opt_k])
            except (OSError, ValueError):
                pass
        return out

    def _resolve_official_water_entry(self, water: str) -> dict[str, Any]:
        raw = str(water).strip()
        if not raw:
            raise ValueError("water selector cannot be empty")

        if ":" in raw:
            theme_part, water_id = raw.split(":", 1)
            theme_part = theme_part.strip()
            water_id = water_id.strip()
            candidates = self.list_waters(theme=theme_part)
            for e in candidates:
                if str(e.get("water_id") or "") == water_id:
                    return self._enrich_official_water_entry(e, hint_theme=theme_part)
            for e in candidates:
                if str(e.get("water_id") or "").lower() == water_id.lower():
                    return self._enrich_official_water_entry(e, hint_theme=theme_part)
            for e in self.list_waters():
                if str(e.get("water_id") or "").lower() == water_id.lower():
                    return self._enrich_official_water_entry(e)
            avail = [e.get("water_id") for e in candidates]
            raise KeyError(
                f"Water material {water_id!r} not found in theme {theme_part!r}. Available: {avail}"
            )

        norm = raw.lower()
        cid = self._theme_aliases.get(norm) or _resolve_canonical_theme_id(raw)
        pack_dir = self._theme_packs_root / cid
        if pack_dir.is_dir():
            def_path = pack_dir / "defaults.json"
            if def_path.is_file():
                d = json.loads(def_path.read_text(encoding="utf-8"))
                wp = d.get("water_preset")
                if isinstance(wp, Mapping) and wp.get("bundle_path") and wp.get("asset_name"):
                    out_wp = copy.deepcopy(dict(wp))
                    out_wp["_source_pack_dir"] = str(pack_dir.resolve())
                    pack_waters = self.list_waters(theme=cid)
                    want_wid = str(out_wp.get("water_id") or "")
                    match_cat = next(
                        (pw for pw in pack_waters if want_wid and str(pw.get("water_id") or "").lower() == want_wid.lower()),
                        pack_waters[0] if pack_waters else None,
                    )
                    if isinstance(match_cat, Mapping):
                        for opt_k in (
                            "attach_water_effect",
                            "spine_intersect",
                            "spine_intersect_mode",
                            "spine_intersect_scope",
                            "spine_tint_color",
                            "spine_height_tweak",
                            "spine_height_offset",
                            "distort_enable",
                            "dynamic_tide",
                            "invisible_surface",
                        ):
                            if opt_k not in out_wp and opt_k in match_cat and match_cat[opt_k] is not None:
                                out_wp[opt_k] = copy.deepcopy(match_cat[opt_k])
                    return out_wp
            pack_waters = self.list_waters(theme=cid)
            if pack_waters:
                return self._enrich_official_water_entry(pack_waters[0], hint_theme=cid)

        all_waters = self.list_waters()
        for e in all_waters:
            if str(e.get("water_id") or "") == raw:
                return self._enrich_official_water_entry(e)
        for e in all_waters:
            if str(e.get("water_id") or "").lower() == norm:
                return self._enrich_official_water_entry(e)

        raise KeyError(
            f"Unknown official water {water!r}. Pass '<theme>:<water_id>' (e.g. "
            f"'act40side:MT_Courtyard_water') or inspect builder.list_waters()."
        )

    def add_water_region(
        self,
        r0: float,
        c0: float,
        r1: float,
        c1: float,
        *,
        water: str | None = None,
        preset: str | None = None,
        theme: str | None = None,
        shallow_color: Sequence[float] | None = None,
        deep_color: Sequence[float] | None = None,
        foam_color: Sequence[float] | None = None,
        bump_scale: float | None = None,
        flow_strength: float | None = None,
        caustics: float | None = None,
        color_overrides: Mapping[str, Sequence[float]] | None = None,
        float_overrides: Mapping[str, float] | None = None,
        attach_water_effect: bool | None = None,
        spine_intersect: bool | None = None,
        spine_intersect_mode: str | None = None,
        spine_intersect_scope: str | None = None,
        spine_tint_color: Sequence[float] | None = None,
        spine_height_tweak: float | None = None,
        spine_height_offset: float | None = None,
        distort_enable: bool | None = None,
        dynamic_tide: bool | None = None,
        invisible_surface: bool | None = None,
        tile_keys: Iterable[str] | None = None,
        surface_z: float = 0.14,
        basin_depth: float = 0.55,
        is_planar_mirror: bool = False,
        map_size: tuple[int, int] | None = None,
        name: str | None = None,
        surface: Mapping[str, Any] | None = None,
        basin: Mapping[str, Any] | None = None,
        basin_surface: Mapping[str, Any] | None = None,
    ):
        """Add a standalone portable ``water_layers`` sheet covering tile rect ``(r0,c0)..(r1,c1)``."""
        w, h = self._require_map_size(map_size)  # type: ignore[attr-defined]

        official_entry: dict[str, Any] | None = None
        if water is not None:
            official_entry = self._resolve_official_water_entry(water)
        elif preset is None and not bool(invisible_surface):
            probe_theme = theme if theme is not None else self._primary_theme
            if probe_theme is not None:
                try:
                    cand = self._resolve_official_water_entry(str(probe_theme))
                    if cand.get("bundle_path") and cand.get("asset_name"):
                        official_entry = cand
                except (KeyError, FileNotFoundError):
                    official_entry = None

        eff_attach = False
        layer_tag = "water"
        src_basin_pack_dir: Path | None = None

        if official_entry is not None:
            surf_spec: dict[str, Any] = {
                "bundle_path": str(official_entry["bundle_path"]),
                "asset_name": str(official_entry["asset_name"]),
                "render_queue": 2960,
            }
            deps = [str(d) for d in (official_entry.get("dep_bundles") or []) if str(d or "").strip()]
            if deps:
                surf_spec["dep_bundles"] = deps
            if isinstance(official_entry.get("color_overrides"), Mapping) and official_entry["color_overrides"]:
                surf_spec["color_overrides"] = {
                    str(k): _rgba4(v, f"color_overrides.{k}")
                    for k, v in official_entry["color_overrides"].items()
                }
            if isinstance(official_entry.get("float_overrides"), Mapping) and official_entry["float_overrides"]:
                surf_spec["float_overrides"] = {
                    str(k): _clean_float(float(v), 4)
                    for k, v in official_entry["float_overrides"].items()
                }
            eff_attach = (
                bool(attach_water_effect)
                if attach_water_effect is not None
                else bool(official_entry.get("attach_water_effect", False))
            )
            layer_tag = str(official_entry.get("water_id") or official_entry.get("preset_name") or "official")
            basin_spec: dict[str, Any] = {}
            src_pdir = official_entry.get("_source_pack_dir")
            if src_pdir:
                src_basin_pack_dir = Path(src_pdir)
            if isinstance(official_entry.get("basin"), Mapping) and official_entry["basin"]:
                if src_basin_pack_dir is not None:
                    ar_cur = str(self._cfg.get("asset_root") or "")
                    keep_rel_b = bool(ar_cur) and Path(ar_cur).resolve() == src_basin_pack_dir.resolve()
                    basin_spec = rewrite_surface_paths(
                        official_entry["basin"], src_basin_pack_dir, keep_relative=keep_rel_b
                    )
                else:
                    basin_spec = copy.deepcopy(dict(official_entry["basin"]))
            else:
                basin_spec = {
                    "tint": [0.22, 0.28, 0.30],
                    "blend_mode": "opaque",
                    "glossiness": 0.16,
                    "metallic": 0.0,
                }
        else:
            pkey = str(preset or "clear_turquoise").strip().lower()
            if pkey not in WATER_PRESETS:
                raise KeyError(
                    f"Unknown water preset {preset!r}. Available: {', '.join(WATER_PRESETS)}"
                )
            layer_tag = pkey
            surf_spec = copy.deepcopy(WATER_PRESETS[pkey]["surface"])
            basin_spec = copy.deepcopy(WATER_PRESETS[pkey]["basin"])

            if theme is not None:
                pack = self._resolve_mounted_pack(theme)  # type: ignore[attr-defined]
                src_basin_pack_dir = Path(pack["pack_dir"])
                wp = pack.get("water_preset")
                if isinstance(wp, Mapping):
                    keep_rel = self._is_primary_pack(pack)  # type: ignore[attr-defined]
                    if isinstance(wp.get("surface"), Mapping) and wp["surface"]:
                        surf_spec.update(
                            rewrite_surface_paths(wp["surface"], src_basin_pack_dir, keep_relative=keep_rel)
                        )
                    if isinstance(wp.get("basin"), Mapping) and wp["basin"]:
                        basin_spec.update(
                            rewrite_surface_paths(wp["basin"], src_basin_pack_dir, keep_relative=keep_rel)
                        )

            if attach_water_effect is not None:
                eff_attach = bool(attach_water_effect)

        if not any(surf_spec.get(k) for k in ("texture_path", "bundle_path", "atlas_rect", "shader_name")):
            surf_spec.pop("allow_null_main_tex", None)
        if not any(basin_spec.get(k) for k in ("texture_path", "bundle_path", "atlas_rect", "shader_name")):
            basin_spec.pop("allow_null_main_tex", None)
        if surf_spec.get("render_queue") == 3000 and str(surf_spec.get("blend_mode", "")).lower() in (
            "transparent",
            "fade",
        ):
            surf_spec["render_queue"] = 2960

        merged_colors: dict[str, list[float]] = dict(surf_spec.get("color_overrides") or {})
        if shallow_color is not None:
            merged_colors["_ShallowWaterColor"] = _rgba4(shallow_color, "shallow_color")
        if deep_color is not None:
            merged_colors["_DeepWaterColor"] = _rgba4(deep_color, "deep_color")
        if foam_color is not None:
            merged_colors["_FoamColor"] = _rgba4(foam_color, "foam_color")
        if isinstance(color_overrides, Mapping):
            for ck, cv in color_overrides.items():
                merged_colors[str(ck)] = _rgba4(cv, f"color_overrides.{ck}")
        if merged_colors:
            surf_spec["color_overrides"] = merged_colors

        merged_floats: dict[str, float] = dict(surf_spec.get("float_overrides") or {})
        if bump_scale is not None:
            merged_floats["_BumpScale"] = _clean_float(float(bump_scale), 4)
        if flow_strength is not None:
            merged_floats["_FlowStrength"] = _clean_float(float(flow_strength), 4)
        if caustics is not None:
            merged_floats["_CausticsBrightness"] = _clean_float(float(caustics), 4)
        if isinstance(float_overrides, Mapping):
            for fk, fv in float_overrides.items():
                merged_floats[str(fk)] = _clean_float(float(fv), 4)
        if merged_floats:
            surf_spec["float_overrides"] = merged_floats

        if isinstance(surface, Mapping):
            surf_spec.update(copy.deepcopy(dict(surface)))

        def _merge_basin_override(ov_map: Mapping[str, Any]) -> None:
            ov_dict = copy.deepcopy(dict(ov_map))
            if src_basin_pack_dir is not None:
                ar_cur = str(self._cfg.get("asset_root") or "")
                ar_path = Path(ar_cur).resolve() if ar_cur else None
                for fk in _SURFACE_FILE_KEYS:
                    raw_p = str(ov_dict.get(fk) or "").strip()
                    if raw_p and not Path(raw_p).is_absolute():
                        in_ar = ar_path is not None and (ar_path / raw_p).is_file()
                        in_src = (src_basin_pack_dir / raw_p).is_file()
                        if not in_ar and in_src:
                            ov_dict[fk] = str((src_basin_pack_dir / raw_p).resolve())
            basin_spec.update(ov_dict)

        if isinstance(basin, Mapping):
            _merge_basin_override(basin)
        if isinstance(basin_surface, Mapping):
            _merge_basin_override(basin_surface)

        def _cat_opt(key: str) -> Any:
            if official_entry is not None and key in official_entry and official_entry[key] is not None:
                return official_entry[key]
            return None

        eff_spine_intersect: bool | None = (
            bool(spine_intersect)
            if spine_intersect is not None
            else (bool(_cat_opt("spine_intersect")) if _cat_opt("spine_intersect") is not None else None)
        )
        raw_mode = spine_intersect_mode if spine_intersect_mode is not None else _cat_opt("spine_intersect_mode")
        eff_spine_mode: str | None = None
        if raw_mode is not None:
            eff_spine_mode = str(raw_mode).strip().lower()
            if eff_spine_mode not in VALID_SPINE_INTERSECT_MODES:
                raise ValueError(
                    f"Invalid spine_intersect_mode {raw_mode!r}; expected one of {VALID_SPINE_INTERSECT_MODES}"
                )
        raw_scope = spine_intersect_scope if spine_intersect_scope is not None else _cat_opt("spine_intersect_scope")
        eff_spine_scope: str | None = None
        if raw_scope is not None:
            eff_spine_scope = str(raw_scope).strip().lower()
            if eff_spine_scope not in VALID_SPINE_INTERSECT_SCOPES:
                raise ValueError(
                    f"Invalid spine_intersect_scope {raw_scope!r}; expected one of {VALID_SPINE_INTERSECT_SCOPES}"
                )
        raw_tint = spine_tint_color if spine_tint_color is not None else _cat_opt("spine_tint_color")
        eff_spine_tint: list[float] | None = (
            _rgba4(raw_tint, "spine_tint_color") if raw_tint is not None else None
        )
        raw_tweak = spine_height_tweak if spine_height_tweak is not None else _cat_opt("spine_height_tweak")
        eff_spine_tweak: float | None = (
            _clean_float(float(raw_tweak), 4) if raw_tweak is not None else None
        )
        raw_offset = spine_height_offset if spine_height_offset is not None else _cat_opt("spine_height_offset")
        eff_spine_offset: float | None = (
            _clean_float(float(raw_offset), 4) if raw_offset is not None else None
        )
        eff_distort: bool | None = (
            bool(distort_enable)
            if distort_enable is not None
            else (bool(_cat_opt("distort_enable")) if _cat_opt("distort_enable") is not None else None)
        )
        eff_dynamic_tide: bool | None = (
            bool(dynamic_tide)
            if dynamic_tide is not None
            else (bool(_cat_opt("dynamic_tide")) if _cat_opt("dynamic_tide") is not None else None)
        )
        eff_invisible: bool | None = (
            bool(invisible_surface)
            if invisible_surface is not None
            else (bool(_cat_opt("invisible_surface")) if _cat_opt("invisible_surface") is not None else None)
        )
        eff_tile_keys: list[str] | None = None
        if tile_keys is not None:
            eff_tile_keys = [str(tk).strip() for tk in tile_keys if str(tk or "").strip()]

        if attach_water_effect is None and (
            eff_spine_intersect is True or eff_distort is True or eff_dynamic_tide is True
        ):
            eff_attach = True

        min_r, max_r = min(float(r0), float(r1)), max(float(r0), float(r1))
        min_c, max_c = min(float(c0), float(c1)), max(float(c0), float(c1))
        region_xy = [
            _clean_float(min_c - w * 0.5, 4),
            _clean_float(min_r - h * 0.5, 4),
            _clean_float((max_c + 1.0) - w * 0.5, 4),
            _clean_float((max_r + 1.0) - h * 0.5, 4),
        ]

        layers = self._cfg.setdefault("water_layers", [])
        layer: dict[str, Any] = {
            "name": str(name) if name else f"water_{layer_tag}_{len(layers)}",
            "mode": "region_bounds",
            "region_xy": region_xy,
            "surface_z": _clean_float(surface_z, 4),
            "basin_depth": _clean_float(basin_depth, 4),
            "surface": surf_spec,
            "basin": basin_spec,
            "rebind_host_water_effect": False,
            "is_planar_mirror": bool(is_planar_mirror),
        }
        if eff_attach or attach_water_effect is not None:
            layer["attach_water_effect"] = bool(eff_attach)
        if eff_spine_intersect is not None:
            layer["spine_intersect"] = eff_spine_intersect
        if eff_spine_mode is not None:
            layer["spine_intersect_mode"] = eff_spine_mode
        if eff_spine_scope is not None:
            layer["spine_intersect_scope"] = eff_spine_scope
        if eff_spine_tint is not None:
            layer["spine_tint_color"] = eff_spine_tint
        if eff_spine_tweak is not None:
            layer["spine_height_tweak"] = eff_spine_tweak
        if eff_spine_offset is not None:
            layer["spine_height_offset"] = eff_spine_offset
        if eff_distort is not None:
            layer["distort_enable"] = eff_distort
        if eff_dynamic_tide is not None:
            layer["dynamic_tide"] = eff_dynamic_tide
        if eff_invisible is not None:
            layer["invisible_surface"] = eff_invisible
        if eff_tile_keys is not None:
            layer["tile_keys"] = eff_tile_keys
        layers.append(layer)
        self._cfg["enable_water_system"] = True
        return self

    def add_quicksand_clip_region(
        self,
        r0: float,
        c0: float,
        r1: float,
        c1: float,
        *,
        surface_z: float = 0.40,
        height_tweak: float = 1.0,
        height_offset: float = 0.02,
        tile_keys: Sequence[str] = ("tile_quicksand",),
        scope: str = "tiles",
        map_size: tuple[int, int] | None = None,
        name: str | None = None,
    ):
        """Add an invisible Spine hard-clipping plane over quicksand / opaque sinking tiles."""
        layers = self._cfg.get("water_layers") or []
        eff_name = str(name) if name else f"quicksand_clip_{len(layers)}"
        return self.add_water_region(
            r0,
            c0,
            r1,
            c1,
            preset="clear_turquoise",
            attach_water_effect=True,
            spine_intersect=True,
            spine_intersect_mode="clip",
            spine_intersect_scope=scope,
            spine_tint_color=(0.0, 0.0, 1.0, 1.0),
            spine_height_tweak=height_tweak,
            spine_height_offset=height_offset,
            distort_enable=False,
            dynamic_tide=False,
            invisible_surface=True,
            tile_keys=tile_keys,
            surface_z=surface_z,
            basin_depth=0.0,
            map_size=map_size,
            name=eff_name,
        )


__all__ = ["WaterMixin"]
