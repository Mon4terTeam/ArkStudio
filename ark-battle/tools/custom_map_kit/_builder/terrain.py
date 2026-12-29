"""Terrain, functional tile fallbacks, cell brushing, props, and framing `TerrainMixin`."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
import copy
import json
from pathlib import Path
from typing import Any

from custom_map_kit.functional_catalog import (
    A_CLASS_NATIVE_EFFECT_TILES,
    COMMON_FUNCTIONAL_PACK_NAME,
    _HIGHLAND_A_CLASS_TILES,
    _clamp_rule_flush_z,
    _resolve_asset_path_str,
    _surface_is_transparent,
    rewrite_surface_paths,
    rewrite_tile_rule_paths,
)
from custom_map_kit.schema import (
    VALID_FUNCTIONAL_STYLE_MODES,
    _clean_float,
    extract_custom_map_planner_deps,
    normalize_visual_layer_spec,
)
from custom_map_kit._builder.math3d import (
    CoordLike,
    Vec2Like,
    Vec3Like,
    _normalize_coord,
    _vec2,
    _vec3,
)


class TerrainMixin:
    """Terrain surfaces, functional tile fallbacks, brushing, props, decals, and framing."""

    _cfg: dict[str, Any]
    _theme_packs_root: Path

    # -----------------------------------------------------------------------
    # Common Functional Tile Catalog & Fallbacks
    # -----------------------------------------------------------------------
    def _load_functional_catalog(self) -> tuple[Path, dict[str, Any]]:
        func_dir = self._theme_packs_root / COMMON_FUNCTIONAL_PACK_NAME
        cat_path = func_dir / "functional_catalog.json"
        if not cat_path.is_file():
            raise FileNotFoundError(
                f"Common functional tile pack catalog not found: {cat_path} "
                f"(run scripts/export_functional_pack.py)"
            )
        doc = json.loads(cat_path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise ValueError(f"Expected JSON object in {cat_path}")
        return func_dir.resolve(), doc

    def list_functional_tiles(self) -> dict[str, Any]:
        """List ``flat_decal``, ``mesh_3d`` (B-class), and ``native_effect`` (A-class) functional tiles."""
        _func_dir, cat = self._load_functional_catalog()
        flat_decals, mesh_3d, native_eff = self._partition_functional_catalog(cat)
        return {
            "b_class_3d_fallbacks": sorted(mesh_3d.keys()),
            "flat_decal_fallbacks": sorted(flat_decals.keys()),
            "a_class_native_effects": copy.deepcopy(cat.get("a_class_native_effects") or {}),
            "by_visual_kind": {
                "flat_decal": sorted(flat_decals.keys()),
                "mesh_3d": sorted(mesh_3d.keys()),
                "native_effect": sorted(native_eff.keys()),
            },
        }

    @staticmethod
    def _partition_functional_catalog(
        cat: Mapping[str, Any],
    ) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
        flat_decals: dict[str, dict[str, Any]] = {}
        mesh_3d: dict[str, dict[str, Any]] = {}
        native_eff: dict[str, dict[str, Any]] = {}

        def _register(tk: str, raw_entry: Any, default_kind: str) -> None:
            key = str(tk).strip()
            if not key:
                return
            entry = copy.deepcopy(dict(raw_entry)) if isinstance(raw_entry, Mapping) else {}
            vkind = str(entry.get("visual_kind") or default_kind).strip().lower()
            if vkind == "flat_decal":
                flat_decals[key] = entry
            elif vkind == "mesh_3d":
                mesh_3d[key] = entry
            else:
                native_eff[key] = entry

        for sec in ("flat_decal_fallbacks", "flat_decals", "decal_fallbacks"):
            sec_val = cat.get(sec)
            if isinstance(sec_val, Mapping):
                for tk, ent in sec_val.items():
                    _register(tk, ent, "flat_decal")

        for sec in ("b_class_3d_fallbacks", "mesh_3d_fallbacks"):
            sec_val = cat.get(sec)
            if isinstance(sec_val, Mapping):
                for tk, ent in sec_val.items():
                    _register(tk, ent, "mesh_3d")

        for sec in ("a_class_native_effects", "native_effect_tiles"):
            sec_val = cat.get(sec)
            if isinstance(sec_val, Mapping):
                for tk, ent in sec_val.items():
                    if tk not in flat_decals and tk not in mesh_3d:
                        _register(tk, ent, "native_effect")
                    elif isinstance(ent, Mapping) and str(ent.get("visual_kind") or "").lower() == "flat_decal":
                        _register(tk, ent, "flat_decal")
            elif isinstance(sec_val, list):
                for item in sec_val:
                    if isinstance(item, Mapping):
                        tk = str(item.get("tile_key") or "")
                        if tk:
                            _register(tk, item, "native_effect")
                    elif isinstance(item, str):
                        _register(item, {}, "native_effect")

        tiles_sec = cat.get("tiles")
        if isinstance(tiles_sec, Mapping):
            for tk, ent in tiles_sec.items():
                if isinstance(ent, Mapping):
                    _register(tk, ent, "native_effect")

        return flat_decals, mesh_3d, native_eff

    @staticmethod
    def _extract_decal_spec(entry: Mapping[str, Any], func_dir: Path) -> dict[str, Any] | None:
        raw_dec: Mapping[str, Any] | None = None
        if isinstance(entry.get("decal"), Mapping):
            raw_dec = entry["decal"]
        elif isinstance(entry.get("rule"), Mapping) and isinstance(entry["rule"].get("decal"), Mapping):
            raw_dec = entry["rule"]["decal"]
        elif isinstance(entry.get("material"), Mapping) and not entry.get("mesh_path"):
            raw_dec = entry
        if raw_dec is None:
            return None
        dec = copy.deepcopy(dict(raw_dec))
        if isinstance(dec.get("material"), Mapping):
            dec["material"] = rewrite_surface_paths(dec["material"], func_dir, keep_relative=False)
        return dec

    @staticmethod
    def _extract_overlay_mesh_spec(entry: Mapping[str, Any], func_dir: Path) -> dict[str, Any] | None:
        raw_ov: Mapping[str, Any] | None = None
        if isinstance(entry.get("overlay_mesh"), Mapping):
            raw_ov = entry["overlay_mesh"]
        elif isinstance(entry.get("rule"), Mapping) and isinstance(entry["rule"].get("overlay_mesh"), Mapping):
            raw_ov = entry["rule"]["overlay_mesh"]
        if raw_ov is None:
            return None
        rewritten = rewrite_tile_rule_paths({"overlay_mesh": raw_ov}, func_dir, keep_relative=False)
        return rewritten.get("overlay_mesh")

    @staticmethod
    def _extract_overlay_mesh_variants(entry: Mapping[str, Any], func_dir: Path) -> list[dict[str, Any]] | None:
        raw_vs: list[Any] | None = None
        if isinstance(entry.get("overlay_mesh_variants"), list) and entry["overlay_mesh_variants"]:
            raw_vs = entry["overlay_mesh_variants"]
        elif (
            isinstance(entry.get("rule"), Mapping)
            and isinstance(entry["rule"].get("overlay_mesh_variants"), list)
            and entry["rule"]["overlay_mesh_variants"]
        ):
            raw_vs = entry["rule"]["overlay_mesh_variants"]
        if not raw_vs:
            return None
        rewritten = rewrite_tile_rule_paths({"overlay_mesh_variants": raw_vs}, func_dir, keep_relative=False)
        out = rewritten.get("overlay_mesh_variants")
        return out if isinstance(out, list) and out else None

    def list_traps(self) -> list[dict[str, Any]]:
        """List verified official Arknights ``predefines.tokenInsts`` trap templates."""
        _func_dir, cat = self._load_functional_catalog()
        raw = cat.get("d_class_traps")
        if isinstance(raw, list):
            return copy.deepcopy(raw)
        if isinstance(raw, Mapping):
            out: list[dict[str, Any]] = []
            for k, v in raw.items():
                if isinstance(v, Mapping):
                    rec = copy.deepcopy(dict(v))
                    rec.setdefault("trap_id", str(k))
                    out.append(rec)
            return out
        return []

    def enable_functional_tile_fallbacks(
        self,
        level_dict: Mapping[str, Any] | Any | None = None,
        *,
        style_mode: str = "auto",
        tile_keys: Iterable[str] | None = None,
        overrides: Mapping[str, Mapping[str, Any]] | None = None,
    ):
        """Apply physical-form functional tile fallbacks from ``_common_functional``."""
        eff_mode = str(style_mode).strip().lower()
        if eff_mode not in VALID_FUNCTIONAL_STYLE_MODES:
            raise ValueError(
                f"Invalid style_mode {style_mode!r}; expected one of {VALID_FUNCTIONAL_STYLE_MODES}"
            )

        func_dir, cat = self._load_functional_catalog()
        flat_decals, mesh_3d, native_eff = self._partition_functional_catalog(cat)
        a_keys = set(native_eff.keys()) | set(flat_decals.keys()) | set(A_CLASS_NATIVE_EFFECT_TILES)

        lvl_resolved: Mapping[str, Any] | None = None
        if level_dict is not None:
            if hasattr(level_dict, "to_level_dict") and callable(level_dict.to_level_dict):
                lvl_resolved = level_dict.to_level_dict(ensure_playable=False)
            elif isinstance(level_dict, Mapping):
                lvl_resolved = level_dict
            else:
                raise TypeError("level_dict must be a LevelData dict, CustomLevelBuilder, or None")

        if tile_keys is not None:
            wanted = {str(k).strip() for k in tile_keys if str(k).strip()}
        elif lvl_resolved is not None:
            tiles = (lvl_resolved.get("mapData") or {}).get("tiles") or []
            wanted = {str(t.get("tileKey") or "").strip() for t in tiles if isinstance(t, Mapping)}
            for dtk in extract_custom_map_planner_deps(self._cfg)["director_tiles"]:
                wanted.add(dtk)
            wanted.discard("")
        else:
            wanted = set(flat_decals.keys()) | set(mesh_3d.keys()) | a_keys

        cells_by_key: dict[str, list[tuple[int, int]]] = {}
        if lvl_resolved is not None:
            md_c = lvl_resolved.get("mapData") or {}
            mat_c = md_c.get("map") or []
            tiles_c = md_c.get("tiles") or []
            if mat_c and mat_c[0]:
                h_c, w_c = len(mat_c), len(mat_c[0])
                for vis_r in range(h_c):
                    gr = h_c - 1 - vis_r
                    for gc in range(w_c):
                        tidx = int(mat_c[vis_r][gc])
                        if 0 <= tidx < len(tiles_c):
                            tk_c = str(tiles_c[tidx].get("tileKey") or "")
                            if tk_c:
                                cells_by_key.setdefault(tk_c, []).append((gr, gc))

        styles = self._cfg.setdefault("tile_key_styles", {})
        ov_map = overrides or {}
        existing_prop_keys = {
            (str(p.get("name") or ""), int(p.get("row", -999)), int(p.get("col", -999)))
            for p in (self._cfg.get("props") or [])
            if isinstance(p, Mapping) and not p.get("use_world_pos")
        }

        def _ensure_theme_base_rule(tk_name: str, *, flush: bool = True) -> dict[str, Any]:
            if tk_name in styles and isinstance(styles[tk_name], dict):
                rule_obj = styles[tk_name]
            else:
                base_donor = "tile_wall" if tk_name in _HIGHLAND_A_CLASS_TILES else "tile_road"
                if base_donor in styles and isinstance(styles[base_donor], Mapping):
                    rule_obj = copy.deepcopy(dict(styles[base_donor]))
                else:
                    rule_obj = {}
                styles[tk_name] = rule_obj
            if flush:
                _clamp_rule_flush_z(rule_obj, 0.004)
            return rule_obj

        def _attach_overlay_prop(fb_entry: Mapping[str, Any], tk_name: str) -> None:
            ov_prop = fb_entry.get("overlay_prop")
            if not (isinstance(ov_prop, Mapping) and ov_prop.get("mesh_path") and tk_name in cells_by_key):
                return
            p_mesh = _resolve_asset_path_str(str(ov_prop["mesh_path"]), func_dir, keep_relative=False)
            p_mat = rewrite_surface_paths(ov_prop.get("material"), func_dir, keep_relative=False)
            p_name = str(ov_prop.get("prop_id") or f"func_{tk_name}_overlay")
            p_align = str(ov_prop.get("align") or "base_on_surface")
            p_offset = ov_prop.get("offset", (0.0, 0.0, 0.0))
            p_rot = ov_prop.get("rotation_deg", (0.0, 0.0, 0.0))
            p_scale = ov_prop.get("scale", (1.0, 1.0, 1.0))
            p_fit = float(ov_prop["fit_xy"]) if ov_prop.get("fit_xy") else None
            p_cast = bool(ov_prop.get("cast_shadows", True))
            for gr, gc in cells_by_key[tk_name]:
                if (p_name, gr, gc) not in existing_prop_keys:
                    self.add_prop(
                        name=p_name,
                        mesh_path=p_mesh,
                        row=gr,
                        col=gc,
                        offset=p_offset,
                        rotation_deg=p_rot,
                        scale=p_scale,
                        material=p_mat,
                        align=p_align,
                        fit_xy=p_fit,
                        cast_shadows=p_cast,
                    )
                    existing_prop_keys.add((p_name, gr, gc))

        for tk in sorted(wanted):
            if tk in ov_map:
                styles[tk] = copy.deepcopy(dict(ov_map[tk]))
                if tk in a_keys:
                    _clamp_rule_flush_z(styles[tk], 0.004)
                continue

            if eff_mode in ("auto", "decal") and tk in flat_decals:
                fb_entry = flat_decals[tk]
                ov_mesh_spec = self._extract_overlay_mesh_spec(fb_entry, func_dir)
                ov_mesh_vars = self._extract_overlay_mesh_variants(fb_entry, func_dir)
                decal_spec = self._extract_decal_spec(fb_entry, func_dir)
                rule_obj = _ensure_theme_base_rule(tk, flush=True)
                if ov_mesh_vars is not None and not rule_obj.get("overlay_mesh_variants"):
                    rule_obj["overlay_mesh_variants"] = ov_mesh_vars
                elif ov_mesh_spec is not None and not isinstance(rule_obj.get("overlay_mesh"), Mapping):
                    rule_obj["overlay_mesh"] = ov_mesh_spec
                if decal_spec is not None and not isinstance(rule_obj.get("decal"), Mapping):
                    rule_obj["decal"] = decal_spec
                _attach_overlay_prop(fb_entry, tk)
                continue

            if tk in styles:
                existing_rule = styles[tk]
                existing_surf = existing_rule.get("surface") if isinstance(existing_rule, Mapping) else None
                has_3d_style = isinstance(existing_rule, Mapping) and (
                    any(
                        existing_rule.get(k)
                        for k in ("mesh", "mesh_variants", "overlay_mesh", "overlay_mesh_variants", "hide_base_cell")
                    )
                    or abs(float(existing_rule.get("surface_z_offset") or 0.0)) > 1e-6
                    or (isinstance(existing_surf, Mapping) and bool(existing_surf.get("bundle_path")))
                )
                if not (tk in mesh_3d and not has_3d_style):
                    if tk in a_keys and isinstance(existing_rule, dict):
                        _clamp_rule_flush_z(existing_rule, 0.004)
                    continue

            if tk in mesh_3d and isinstance(mesh_3d[tk], Mapping):
                fb_entry = mesh_3d[tk]
                raw_rule = fb_entry["rule"] if isinstance(fb_entry.get("rule"), Mapping) else fb_entry
                ov_mesh_spec = self._extract_overlay_mesh_spec(fb_entry, func_dir)
                ov_mesh_vars = self._extract_overlay_mesh_variants(fb_entry, func_dir)
                has_base_geom = (
                    any(raw_rule.get(k) for k in ("mesh", "mesh_variants", "surface", "surface_variants"))
                    or bool(raw_rule.get("hide_base_cell", False))
                )
                keep_base = bool(fb_entry.get("keep_theme_base_tile", False)) or (
                    not has_base_geom and (ov_mesh_spec is not None or ov_mesh_vars is not None)
                )
                if keep_base:
                    rule_obj = _ensure_theme_base_rule(tk, flush=True)
                    decal_spec = self._extract_decal_spec(fb_entry, func_dir)
                    if ov_mesh_vars is not None and not rule_obj.get("overlay_mesh_variants"):
                        rule_obj["overlay_mesh_variants"] = ov_mesh_vars
                    elif ov_mesh_spec is not None and not isinstance(rule_obj.get("overlay_mesh"), Mapping):
                        rule_obj["overlay_mesh"] = ov_mesh_spec
                    if decal_spec is not None and not isinstance(rule_obj.get("decal"), Mapping):
                        rule_obj["decal"] = decal_spec
                    if "world_uv" in raw_rule and raw_rule["world_uv"] is not None:
                        rule_obj["world_uv"] = bool(raw_rule["world_uv"])
                    if "surface_z_offset" in raw_rule and raw_rule["surface_z_offset"] is not None:
                        rule_obj["surface_z_offset"] = _clean_float(raw_rule["surface_z_offset"], 4)
                else:
                    styles[tk] = rewrite_tile_rule_paths(raw_rule, func_dir, keep_relative=False)
                _attach_overlay_prop(fb_entry, tk)
                continue

            if tk in a_keys:
                base_donor = "tile_wall" if tk in _HIGHLAND_A_CLASS_TILES else "tile_road"
                if base_donor in styles and isinstance(styles[base_donor], Mapping):
                    cloned_rule = copy.deepcopy(dict(styles[base_donor]))
                    _clamp_rule_flush_z(cloned_rule, 0.004)
                    styles[tk] = cloned_rule

        return self

    # -----------------------------------------------------------------------
    # Terrain / Void / Surface / Tile Style / Cell Override Authoring
    # -----------------------------------------------------------------------
    def set_asset_root(self, path: str | Path):
        self._cfg["asset_root"] = str(path)
        return self

    def set_void_policy(self, policy: str):
        self._cfg["void_policy"] = str(policy)
        return self

    def _append_unique_coords(self, field: str, coords: Iterable[CoordLike]):
        dst = self._cfg.setdefault(field, [])
        seen = {tuple(_normalize_coord(c)) for c in dst}
        for coord in coords:
            pair = _normalize_coord(coord)
            key = (pair[0], pair[1])
            if key not in seen:
                dst.append(pair)
                seen.add(key)
        return self

    def set_void_tiles(self, coords: Iterable[CoordLike]):
        """Replace explicit ``void_tiles`` list cleanly."""
        self._cfg["void_tiles"] = []
        return self._append_unique_coords("void_tiles", coords)

    def add_void_tiles(self, coords: Iterable[CoordLike]):
        return self._append_unique_coords("void_tiles", coords)

    def add_solid_tiles(self, coords: Iterable[CoordLike]):
        return self._append_unique_coords("solid_tiles", coords)

    def set_surface(self, slot: str, surface: Mapping[str, Any]):
        self._cfg.setdefault("surfaces", {})[str(slot)] = copy.deepcopy(dict(surface))
        return self

    def has_tile_key_style(self, tile_key: str) -> bool:
        tks = self._cfg.get("tile_key_styles")
        return isinstance(tks, Mapping) and str(tile_key) in tks

    def get_tile_key_style(self, tile_key: str) -> dict[str, Any] | None:
        tks = self._cfg.get("tile_key_styles")
        if isinstance(tks, Mapping) and str(tile_key) in tks:
            return copy.deepcopy(dict(tks[str(tile_key)]))
        return None

    def pop_tile_key_style(self, tile_key: str) -> dict[str, Any] | None:
        tks = self._cfg.get("tile_key_styles")
        if isinstance(tks, dict) and str(tile_key) in tks:
            val = tks.pop(str(tile_key))
            return copy.deepcopy(dict(val)) if isinstance(val, Mapping) else None
        return None

    def clear_tile_key_base_geometry(self, tile_key: str):
        """Remove shadowed base mesh/surface from ``tile_key_styles[tile_key]`` (keeping overlays/decals)."""
        tks = self._cfg.get("tile_key_styles")
        if not isinstance(tks, dict):
            return self
        rule = tks.get(str(tile_key))
        if not isinstance(rule, dict):
            return self
        for drop_k in ("mesh", "mesh_variants", "surface", "surface_variants"):
            rule.pop(drop_k, None)
        rule["hide_base_surface"] = False
        if not any(rule.get(keep_k) for keep_k in ("overlay_mesh", "overlay_mesh_variants", "decal")):
            tks.pop(str(tile_key), None)
        return self

    def split_tile_key_style_to_cells(
        self,
        tile_key: str,
        cells: Iterable[CoordLike],
        *,
        skip_cells: Iterable[CoordLike] = (),
        pop_entire_rule: bool = False,
    ) -> dict[str, Any]:
        """Move overlay/mesh rules off ``tile_key_styles[tile_key]`` onto per-cell overrides for ``cells``."""
        tks = self._cfg.get("tile_key_styles")
        if not isinstance(tks, dict) or str(tile_key) not in tks:
            return {}
        rule = tks.get(str(tile_key))
        if not isinstance(rule, dict):
            return {}

        popped: dict[str, Any] = {}
        if pop_entire_rule:
            popped = copy.deepcopy(tks.pop(str(tile_key)))
        else:
            for k_ov in ("overlay_mesh", "overlay_mesh_variants", "decal"):
                if k_ov in rule:
                    popped[k_ov] = copy.deepcopy(rule.pop(k_ov))
            if not popped:
                for k_m in ("mesh", "mesh_variants", "hide_base_cell", "hide_base_surface"):
                    if k_m in rule:
                        popped[k_m] = copy.deepcopy(rule.pop(k_m))
            if not rule:
                tks.pop(str(tile_key), None)

        if not popped:
            return {}

        skip_set = {tuple(_normalize_coord(c)) for c in skip_cells}
        for coord in cells:
            r, c = _normalize_coord(coord)
            if (r, c) in skip_set:
                continue
            self.merge_cell_override(r, c, popped, overwrite=False)
        return popped

    def merge_cell_override(
        self,
        row: int,
        col: int,
        patch: Mapping[str, Any],
        *,
        overwrite: bool = True,
    ):
        """Merge ``patch`` fields into existing ``cell_overrides`` entry at ``(row, col)``, or append one."""
        r, c = int(row), int(col)
        overrides = self._cfg.setdefault("cell_overrides", [])
        existing = next(
            (ov for ov in overrides if isinstance(ov, dict) and ov.get("row") == r and ov.get("col") == c),
            None,
        )
        if existing is None:
            entry = {"row": r, "col": c, **copy.deepcopy(dict(patch))}
            entry["row"] = r
            entry["col"] = c
            overrides.append(entry)
        else:
            for k, v in patch.items():
                if k in ("row", "col"):
                    continue
                if overwrite:
                    existing[k] = copy.deepcopy(v)
                else:
                    existing.setdefault(k, copy.deepcopy(v))
        return self

    def _brush_to_tile_mesh_spec(
        self,
        brush: Mapping[str, Any],
        *,
        z_offset: float | None = None,
        xy_fit: float | None = None,
        z_scale: float | None = None,
        cast_shadows: bool | None = None,
    ) -> tuple[dict[str, Any], bool]:
        mat = copy.deepcopy(dict(brush.get("material") or {}))
        is_transparent = _surface_is_transparent(mat) or (
            str(brush.get("blend_mode", "")).strip().lower() in ("transparent", "fade")
        )
        eff_cast = (not is_transparent) if cast_shadows is None else bool(cast_shadows)
        eff_z = float(brush.get("typical_z_offset", 0.0)) if z_offset is None else float(z_offset)
        eff_xy = 0.0 if xy_fit is None else float(xy_fit)
        eff_zs = 1.0 if z_scale is None else float(z_scale)
        spec: dict[str, Any] = {
            "mesh_path": str(brush["mesh_path"]),
            "material": mat,
            "xy_fit": _clean_float(eff_xy, 4),
            "z_scale": _clean_float(eff_zs, 4),
            "z_offset": _clean_float(eff_z, 4),
            "fit_to_tile_height": False,
            "cast_shadows": eff_cast,
        }
        return spec, is_transparent

    def brush_cell(
        self,
        row: int,
        col: int,
        *,
        brush_id: str | None = None,
        theme: str | None = None,
        surface: Mapping[str, Any] | None = None,
        mesh: Mapping[str, Any] | None = None,
        overlay_mesh: Mapping[str, Any] | None = None,
        overlay_mesh_variants: Sequence[Mapping[str, Any]] | None = None,
        decal: Mapping[str, Any] | None = None,
        hide_base_surface: bool | None = None,
        hide_base_cell: bool | None = None,
        skip_outer_skirt: bool | None = None,
        world_uv: bool | None = None,
        surface_z_offset: float | None = None,
        rotation_deg: float = 0.0,
        z_offset: float | None = None,
        xy_fit: float | None = None,
        z_scale: float | None = None,
        cast_shadows: bool | None = None,
    ):
        r, c = int(row), int(col)
        eff_mesh = copy.deepcopy(dict(mesh)) if mesh is not None else None
        eff_hide_surface = bool(hide_base_surface) if hide_base_surface is not None else False
        eff_hide_cell = bool(hide_base_cell) if hide_base_cell is not None else False
        eff_skip_skirt = skip_outer_skirt

        if brush_id is not None:
            brush = self.get_brush(brush_id, theme=theme)  # type: ignore[attr-defined]
            eff_mesh, is_transparent = self._brush_to_tile_mesh_spec(
                brush, z_offset=z_offset, xy_fit=xy_fit, z_scale=z_scale, cast_shadows=cast_shadows
            )
            if hide_base_surface is None:
                eff_hide_surface = True
            if is_transparent:
                if eff_skip_skirt is None:
                    eff_skip_skirt = True
                if hide_base_cell is None:
                    eff_hide_cell = True

        entry: dict[str, Any] = {"row": r, "col": c}
        if surface is not None:
            entry["surface"] = copy.deepcopy(dict(surface))
        if eff_mesh is not None:
            entry["mesh"] = eff_mesh
        if overlay_mesh is not None:
            entry["overlay_mesh"] = copy.deepcopy(dict(overlay_mesh))
        if overlay_mesh_variants is not None:
            entry["overlay_mesh_variants"] = [copy.deepcopy(dict(mv)) for mv in overlay_mesh_variants]
        if decal is not None:
            entry["decal"] = copy.deepcopy(dict(decal))
        if eff_hide_surface:
            entry["hide_base_surface"] = True
        if eff_hide_cell:
            entry["hide_base_cell"] = True
        if eff_skip_skirt is not None:
            entry["skip_outer_skirt"] = bool(eff_skip_skirt)
        if world_uv is not None:
            entry["world_uv"] = bool(world_uv)
        if surface_z_offset is not None:
            entry["surface_z_offset"] = _clean_float(surface_z_offset, 4)
        if rotation_deg:
            entry["rotation_deg"] = _clean_float(rotation_deg)

        overrides = self._cfg.setdefault("cell_overrides", [])
        for idx, existing in enumerate(overrides):
            if isinstance(existing, Mapping) and existing.get("row") == r and existing.get("col") == c:
                overrides[idx] = entry
                return self
        overrides.append(entry)
        return self

    def paint_rect(
        self,
        r0: int,
        c0: int,
        r1: int,
        c1: int,
        *,
        brush_id: str | None = None,
        theme: str | None = None,
        **kwargs: Any,
    ):
        min_r, max_r = min(int(r0), int(r1)), max(int(r0), int(r1))
        min_c, max_c = min(int(c0), int(c1)), max(int(c0), int(c1))
        for r in range(min_r, max_r + 1):
            for c in range(min_c, max_c + 1):
                self.brush_cell(r, c, brush_id=brush_id, theme=theme, **kwargs)
        return self

    def paint_cells(
        self,
        coords: Iterable[CoordLike],
        *,
        brush_id: str | None = None,
        theme: str | None = None,
        **kwargs: Any,
    ):
        for coord in coords:
            r, c = _normalize_coord(coord)
            self.brush_cell(r, c, brush_id=brush_id, theme=theme, **kwargs)
        return self

    def fill_tile_key(
        self,
        tile_key: str,
        *,
        brush_ids: str | Sequence[str],
        theme: str | None = None,
        hide_base_surface: bool = True,
        hide_base_cell: bool = False,
        skip_outer_skirt: bool | None = None,
        world_uv: bool | None = None,
        surface_z_offset: float | None = None,
        rotation_deg: float = 0.0,
        z_offset: float | None = None,
        xy_fit: float | None = None,
        z_scale: float | None = None,
        cast_shadows: bool | None = None,
    ):
        ids = [brush_ids] if isinstance(brush_ids, str) else list(brush_ids)
        if not ids:
            raise ValueError("fill_tile_key requires at least one brush_id")

        mesh_specs: list[dict[str, Any]] = []
        any_transparent = False
        for item in ids:
            if isinstance(item, tuple) and len(item) == 2:
                b_theme, bid = str(item[0]), str(item[1])
            else:
                b_theme, bid = theme, str(item)
            brush = self.get_brush(bid, theme=b_theme)  # type: ignore[attr-defined]
            spec, is_tr = self._brush_to_tile_mesh_spec(
                brush, z_offset=z_offset, xy_fit=xy_fit, z_scale=z_scale, cast_shadows=cast_shadows
            )
            mesh_specs.append(spec)
            if is_tr:
                any_transparent = True

        rule: dict[str, Any] = {"hide_base_surface": bool(hide_base_surface)}
        if hide_base_cell:
            rule["hide_base_cell"] = True
        eff_skip = True if (skip_outer_skirt is None and any_transparent) else skip_outer_skirt
        if eff_skip is not None:
            rule["skip_outer_skirt"] = bool(eff_skip)
        if world_uv is not None:
            rule["world_uv"] = bool(world_uv)
        if surface_z_offset is not None:
            rule["surface_z_offset"] = _clean_float(surface_z_offset, 4)
        if rotation_deg:
            rule["rotation_deg"] = _clean_float(rotation_deg)

        if len(mesh_specs) == 1:
            rule["mesh"] = mesh_specs[0]
        else:
            rule["mesh_variants"] = mesh_specs
        return self.set_tile_key_style(tile_key, rule)

    def set_tile_key_style(self, tile_key: str, rule: Mapping[str, Any]):
        self._cfg.setdefault("tile_key_styles", {})[str(tile_key)] = copy.deepcopy(dict(rule))
        return self

    def place_prop(
        self,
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
    ):
        prop = self.get_prop(prop_id, theme=theme)  # type: ignore[attr-defined]
        eff_align = str(align or prop.get("default_align") or "base_on_surface")
        eff_fit = float(fit_xy) if fit_xy and float(fit_xy) > 0.0 else None
        return self.add_prop(
            name=name or str(prop.get("prop_id") or prop_id),
            mesh_path=str(prop["mesh_path"]),
            row=int(row),
            col=int(col),
            offset=offset,
            rotation_deg=rotation_deg,
            scale=scale,
            material=prop.get("material"),
            align=eff_align,
            cast_shadows=cast_shadows,
            receive_shadows=receive_shadows,
            fit_xy=eff_fit,
            bundle_path=prop.get("bundle_path"),
            asset_name=prop.get("asset_name"),
        )

    @staticmethod
    def _build_prop_entry(
        *,
        name: str,
        mesh_path: str,
        row: int = 0,
        col: int = 0,
        use_world_pos: bool = False,
        offset: Vec3Like = (0.0, 0.0, 0.0),
        rotation_deg: Vec3Like = (0.0, 0.0, 0.0),
        scale: Vec3Like | float = (1.0, 1.0, 1.0),
        material: Mapping[str, Any] | None = None,
        align: str = "base_on_surface",
        cast_shadows: bool = True,
        receive_shadows: bool = True,
        fit_xy: float | None = None,
        bundle_path: str | None = None,
        asset_name: str | None = None,
    ) -> dict[str, Any]:
        scale_vec = [_clean_float(scale)] * 3 if isinstance(scale, (int, float)) else _vec3(scale, "scale")
        entry: dict[str, Any] = {
            "name": str(name),
            "mesh_path": str(mesh_path),
            "align": str(align),
            "use_world_pos": bool(use_world_pos),
            "offset": _vec3(offset, "offset"),
            "rotation_deg": _vec3(rotation_deg, "rotation_deg"),
            "scale": scale_vec,
            "cast_shadows": bool(cast_shadows),
            "receive_shadows": bool(receive_shadows),
        }
        if not use_world_pos:
            entry["row"] = int(row)
            entry["col"] = int(col)
        if material is not None:
            entry["material"] = copy.deepcopy(dict(material))
        if fit_xy is not None:
            entry["fit_xy"] = _clean_float(fit_xy)
        if bundle_path:
            entry["bundle_path"] = str(bundle_path)
        if asset_name:
            entry["asset_name"] = str(asset_name)
        return entry

    def add_prop(
        self,
        name: str,
        mesh_path: str,
        *,
        row: int = 0,
        col: int = 0,
        use_world_pos: bool = False,
        offset: Vec3Like = (0.0, 0.0, 0.0),
        rotation_deg: Vec3Like = (0.0, 0.0, 0.0),
        scale: Vec3Like | float = (1.0, 1.0, 1.0),
        material: Mapping[str, Any] | None = None,
        align: str = "base_on_surface",
        cast_shadows: bool = True,
        receive_shadows: bool = True,
        fit_xy: float | None = None,
        bundle_path: str | None = None,
        asset_name: str | None = None,
    ):
        entry = self._build_prop_entry(
            name=name,
            mesh_path=mesh_path,
            row=row,
            col=col,
            use_world_pos=use_world_pos,
            offset=offset,
            rotation_deg=rotation_deg,
            scale=scale,
            material=material,
            align=align,
            cast_shadows=cast_shadows,
            receive_shadows=receive_shadows,
            fit_xy=fit_xy,
            bundle_path=bundle_path,
            asset_name=asset_name,
        )
        self._cfg.setdefault("props", []).append(entry)
        return self

    def add_raw_prop(
        self,
        entry: Mapping[str, Any],
        *,
        layer_name: str | None = None,
        initial_visible: bool = True,
    ):
        """Append a raw prop entry either to top-level ``props[]`` or to ``visual_layers[layer_name].props``."""
        prop_copy = copy.deepcopy(dict(entry))
        lname = str(layer_name or "").strip()
        if not lname:
            self._cfg.setdefault("props", []).append(prop_copy)
            return self
        vls = self._cfg.setdefault("visual_layers", [])
        target_layer = next((ly for ly in vls if isinstance(ly, dict) and ly.get("name") == lname), None)
        if target_layer is None:
            target_layer = normalize_visual_layer_spec(lname, initial_visible=initial_visible)
            vls.append(target_layer)
        target_layer.setdefault("props", []).append(prop_copy)
        return self

    def add_decal(
        self,
        material: Mapping[str, Any],
        *,
        row: int = 0,
        col: int = 0,
        size: Vec2Like | float = (0.84, 0.84),
        z_offset: float = -0.008,
        rotation_deg: float = 0.0,
        use_world_pos: bool = False,
        offset: Vec2Like = (0.0, 0.0),
    ):
        size_vec = [_clean_float(size)] * 2 if isinstance(size, (int, float)) else _vec2(size, "size")
        off_vec = _vec2(offset, "offset")
        entry: dict[str, Any] = {
            "material": copy.deepcopy(dict(material)),
            "row": int(row),
            "col": int(col),
            "size": size_vec,
            "z_offset": _clean_float(z_offset),
            "rotation_deg": _clean_float(rotation_deg),
        }
        if use_world_pos:
            entry["use_world_pos"] = True
        if use_world_pos or off_vec != [0.0, 0.0]:
            entry["offset"] = off_vec
        self._cfg.setdefault("decals", []).append(entry)
        return self

    def add_edge_trim(self, edge_trim: Mapping[str, Any]):
        self._cfg.setdefault("edge_trims", []).append(copy.deepcopy(dict(edge_trim)))
        return self

    def add_under_support(self, spec: Mapping[str, Any]):
        self._cfg.setdefault("under_supports", []).append(copy.deepcopy(dict(spec)))
        return self

    def add_backdrop_ring(self, spec: Mapping[str, Any]):
        self._cfg.setdefault("backdrop_ring", []).append(copy.deepcopy(dict(spec)))
        return self

    def clear_backdrop_ring(self):
        self._cfg["backdrop_ring"] = []
        return self


__all__ = ["TerrainMixin"]
