"""Schema/lighting/asset validation and portable bundle export for `CustomMapBuilder`."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import copy
import hashlib
import json
import math
from pathlib import Path
import shutil
import time
from typing import Any

from custom_map_kit.functional_catalog import (
    _is_client_game_bundle,
    _iter_asset_refs,
    _surface_is_transparent,
)
from custom_map_kit.schema import (
    LEGACY_LIGHTING_KEYS,
    LIGHT_TYPE_AREA,
    LIGHT_TYPE_SPOT,
    MAX_LOCAL_LIGHTS,
    VALID_HIGHLIGHT_CAMERA_MODES,
    VALID_LIGHT_TYPES,
    VALID_PROP_ALIGNS,
    VALID_RENDERERS,
    VALID_SPINE_INTERSECT_MODES,
    VALID_SPINE_INTERSECT_SCOPES,
    VALID_VOID_POLICIES,
    _is_num,
    validate_components,
    validate_director,
    validate_regions,
    validate_theme_scene_fields,
    validate_vars,
    validate_visual_layers,
)
from custom_map_kit._builder.math3d import cross3, dot3, euler_deg_to_basis


def validate_config(cfg: dict[str, Any], *, check_files: bool = False) -> list[str]:
    """Validate schema, numerical sanity, and lighting/asset invariants for a v2 map config."""
    warnings: list[str] = []

    def _check_finite_recursive(obj: Any, path: str) -> None:
        if _is_num(obj):
            if not math.isfinite(float(obj)):
                warnings.append(f"{path}: non-finite number ({obj!r})")
        elif isinstance(obj, Mapping):
            for k, v in obj.items():
                _check_finite_recursive(v, f"{path}.{k}" if path else str(k))
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                _check_finite_recursive(v, f"{path}[{i}]")

    _check_finite_recursive(cfg, "")

    def _check_vec(val: Any, length: int, label: str, *, non_negative: bool = False) -> bool:
        if not isinstance(val, list) or len(val) != length or not all(_is_num(x) for x in val):
            warnings.append(f"{label}: expected {length}-element numeric array")
            return False
        if non_negative and any(math.isfinite(float(x)) and float(x) < 0.0 for x in val):
            warnings.append(f"{label}: components must be >= 0")
        return True

    vp = cfg.get("void_policy")
    if vp is not None and vp not in VALID_VOID_POLICIES:
        warnings.append(f"void_policy: invalid value {vp!r} (expected one of {VALID_VOID_POLICIES})")
    pcg = cfg.get("per_cell_ground_graphics")
    if pcg is not None and not isinstance(pcg, bool):
        warnings.append(f"per_cell_ground_graphics: expected bool, got {type(pcg).__name__}")
    dhcm = cfg.get("dynamic_highlight_camera_mode")
    if dhcm is not None and str(dhcm) not in VALID_HIGHLIGHT_CAMERA_MODES:
        warnings.append(
            f"dynamic_highlight_camera_mode: invalid value {dhcm!r} "
            f"(expected one of {VALID_HIGHLIGHT_CAMERA_MODES}; implicit 'auto' is disallowed)"
        )

    validate_components(cfg, warnings)
    validate_theme_scene_fields(cfg, warnings)
    known_regions = validate_regions(cfg, warnings)
    known_layers = validate_visual_layers(cfg, warnings)
    validate_vars(cfg, warnings)
    validate_director(cfg, warnings, known_regions, known_layers)

    lighting = cfg.get("lighting")
    if lighting is not None:
        if not isinstance(lighting, Mapping):
            warnings.append("lighting: expected object")
        else:
            present_legacy = [k for k in LEGACY_LIGHTING_KEYS if k in cfg]
            if present_legacy:
                warnings.append(
                    f"legacy lighting keys present alongside v2 lighting block: "
                    f"{', '.join(present_legacy)} (call strip_legacy_lighting_fields())"
                )

            renderer = lighting.get("renderer")
            if renderer not in VALID_RENDERERS:
                warnings.append(
                    f"lighting.renderer: invalid value {renderer!r} (expected one of {VALID_RENDERERS})"
                )

            exposure = lighting.get("exposure", 1.0)
            if not _is_num(exposure):
                warnings.append("lighting.exposure: expected number")
            elif math.isfinite(float(exposure)) and (float(exposure) < 0.1 or float(exposure) > 4.0):
                warnings.append(f"lighting.exposure: value {exposure} outside C++ clamp range [0.1, 4.0]")

            amb = lighting.get("ambient")
            if amb is not None:
                if not isinstance(amb, Mapping):
                    warnings.append("lighting.ambient: expected object")
                else:
                    for ak in ("sky", "equator", "ground"):
                        if ak in amb:
                            _check_vec(amb[ak], 3, f"lighting.ambient.{ak}", non_negative=True)

            for dk in ("sun", "fill_light", "rim_light"):
                dl = lighting.get(dk)
                if dl is None:
                    continue
                if not isinstance(dl, Mapping):
                    warnings.append(f"lighting.{dk}: expected object")
                    continue
                if "euler_deg" in dl:
                    _check_vec(dl["euler_deg"], 3, f"lighting.{dk}.euler_deg")
                if "color" in dl:
                    _check_vec(dl["color"], 3, f"lighting.{dk}.color", non_negative=True)
                inten = dl.get("intensity", 0.0)
                if not _is_num(inten):
                    warnings.append(f"lighting.{dk}.intensity: expected number")
                elif math.isfinite(float(inten)) and (float(inten) < 0.0 or float(inten) > 10.0):
                    warnings.append(f"lighting.{dk}.intensity: {inten} outside C++ clamp range [0.0, 10.0]")
                sh = dl.get("shadow_strength", 0.0)
                if not _is_num(sh):
                    warnings.append(f"lighting.{dk}.shadow_strength: expected number")
                elif math.isfinite(float(sh)) and (float(sh) < 0.0 or float(sh) > 1.0):
                    warnings.append(f"lighting.{dk}.shadow_strength: {sh} outside [0.0, 1.0]")
                if (
                    dk == "sun"
                    and bool(dl.get("cast_shadows", True))
                    and isinstance(dl.get("euler_deg"), list)
                    and len(dl["euler_deg"]) == 3
                    and all(_is_num(x) and math.isfinite(float(x)) for x in dl["euler_deg"])
                ):
                    _, _, sun_fwd = euler_deg_to_basis(dl["euler_deg"])
                    if sun_fwd[2] < 0.15:
                        warnings.append(
                            f"lighting.sun: grazing shadow angle (forward.z={sun_fwd[2]:.3f} < 0.15) "
                            f"risks directional shadow frustum artifacts"
                        )

            fog = lighting.get("fog")
            if fog is not None:
                if not isinstance(fog, Mapping):
                    warnings.append("lighting.fog: expected object")
                else:
                    if "color" in fog:
                        _check_vec(fog["color"], 3, "lighting.fog.color", non_negative=True)
                    dens = fog.get("density", 0.0)
                    if not _is_num(dens):
                        warnings.append("lighting.fog.density: expected number")
                    elif math.isfinite(float(dens)) and (float(dens) < 0.0 or float(dens) > 1.0):
                        warnings.append(f"lighting.fog.density: {dens} outside [0.0, 1.0]")

            for sk, lo, hi in (
                ("area_scale", 0.0, 10.0),
                ("point_scale", 0.0, 10.0),
                ("dir_scale", 0.0, 10.0),
                ("spec_scale", 0.0, 5.0),
                ("tonemap_knee", 0.2, 5.0),
            ):
                if sk in lighting:
                    sv = lighting[sk]
                    if not _is_num(sv):
                        warnings.append(f"lighting.{sk}: expected number")
                    elif math.isfinite(float(sv)) and (float(sv) < lo or float(sv) > hi):
                        warnings.append(f"lighting.{sk}: {sv} outside C++ clamp range [{lo}, {hi}]")

            local_lights = lighting.get("local_lights")
            if local_lights is not None:
                if not isinstance(local_lights, list):
                    warnings.append("lighting.local_lights: expected list")
                else:
                    if len(local_lights) > MAX_LOCAL_LIGHTS:
                        warnings.append(
                            f"lighting.local_lights: {len(local_lights)} lights exceeds "
                            f"shader limit of {MAX_LOCAL_LIGHTS} (extra lights will be ignored)"
                        )
                    for idx, light in enumerate(local_lights):
                        pfx = f"lighting.local_lights[{idx}]"
                        if not isinstance(light, Mapping):
                            warnings.append(f"{pfx}: expected object")
                            continue
                        ltype = light.get("type")
                        if not isinstance(ltype, int) or isinstance(ltype, bool) or ltype not in VALID_LIGHT_TYPES:
                            warnings.append(
                                f"{pfx}.type: invalid value {ltype!r} (expected 0=Spot, 2=Point, or 3=Area)"
                            )
                        _check_vec(light.get("pos"), 3, f"{pfx}.pos")
                        _check_vec(light.get("color"), 3, f"{pfx}.color", non_negative=True)
                        inten = light.get("intensity")
                        if not _is_num(inten):
                            warnings.append(f"{pfx}.intensity: expected number")
                        elif math.isfinite(float(inten)) and (float(inten) < 0.0 or float(inten) > 50.0):
                            warnings.append(f"{pfx}.intensity: {inten} outside C++ clamp range [0.0, 50.0]")
                        rng = light.get("range")
                        if not _is_num(rng):
                            warnings.append(f"{pfx}.range: expected number")
                        elif math.isfinite(float(rng)) and (float(rng) < 0.1 or float(rng) > 500.0):
                            warnings.append(f"{pfx}.range: {rng} outside C++ clamp range [0.1, 500.0]")

                        if ltype == LIGHT_TYPE_AREA:
                            ok_sz = _check_vec(light.get("area_size"), 2, f"{pfx}.area_size")
                            if ok_sz and any(math.isfinite(float(x)) and float(x) <= 0.0 for x in light["area_size"]):
                                warnings.append(f"{pfx}.area_size: dimensions must be > 0")
                            ok_r = _check_vec(light.get("right"), 3, f"{pfx}.right")
                            ok_u = _check_vec(light.get("up"), 3, f"{pfx}.up")
                            ok_f = _check_vec(light.get("forward"), 3, f"{pfx}.forward")
                            if ok_r and ok_u and ok_f:
                                r_v, u_v, f_v = light["right"], light["up"], light["forward"]
                                if all(math.isfinite(float(x)) for x in (*r_v, *u_v, *f_v)):
                                    rn = math.sqrt(dot3(r_v, r_v))
                                    un = math.sqrt(dot3(u_v, u_v))
                                    fn = math.sqrt(dot3(f_v, f_v))
                                    if abs(rn - 1.0) > 0.05 or abs(un - 1.0) > 0.05 or abs(fn - 1.0) > 0.05:
                                        warnings.append(
                                            f"{pfx}: area light basis vectors (right/up/forward) should be unit-length"
                                        )
                                    elif abs(dot3(r_v, u_v)) > 0.05:
                                        warnings.append(
                                            f"{pfx}: area light right and up vectors are not orthogonal"
                                        )
                                    elif dot3(cross3(r_v, u_v), f_v) < 0.9:
                                        warnings.append(
                                            f"{pfx}: area light cross(right, up) does not align with forward"
                                        )
                        elif ltype == LIGHT_TYPE_SPOT:
                            ok_f = _check_vec(light.get("forward"), 3, f"{pfx}.forward")
                            if ok_f and all(math.isfinite(float(x)) for x in light["forward"]):
                                if math.sqrt(dot3(light["forward"], light["forward"])) < 1e-4:
                                    warnings.append(f"{pfx}.forward: zero-length direction vector")
                            sa = light.get("spot_angle")
                            if not _is_num(sa):
                                warnings.append(f"{pfx}.spot_angle: expected number")
                            elif math.isfinite(float(sa)) and not (1.0 <= float(sa) <= 179.0):
                                warnings.append(f"{pfx}.spot_angle: {sa} outside C++ clamp range [1.0, 179.0]")

                    area_lights = [
                        l for l in local_lights
                        if isinstance(l, Mapping)
                        and l.get("type") == LIGHT_TYPE_AREA
                        and isinstance(l.get("area_size"), list)
                        and len(l["area_size"]) == 2
                        and all(_is_num(x) and math.isfinite(float(x)) for x in l["area_size"])
                    ]
                    ascale = lighting.get("area_scale", 1.0)
                    if len(area_lights) >= 10 and _is_num(ascale) and math.isfinite(float(ascale)) and float(ascale) > 0.8:
                        large_count = sum(1 for l in area_lights if float(l["area_size"][0]) * float(l["area_size"][1]) >= 16.0)
                        total_area = sum(float(l["area_size"][0]) * float(l["area_size"][1]) for l in area_lights)
                        if large_count >= 5 or total_area >= 160.0:
                            warnings.append(
                                f"lighting.local_lights: {len(area_lights)} overlapping Area lights "
                                f"(total area={total_area:.1f}, large={large_count}) with "
                                f"area_scale={ascale} > 0.8 risks overexposure"
                            )

    def _check_tile_style_rule(rule: Mapping[str, Any], pfx: str) -> None:
        has_tr_surface = _surface_is_transparent(rule.get("surface")) or any(
            _surface_is_transparent(sv) for sv in (rule.get("surface_variants") or []) if isinstance(sv, Mapping)
        )
        tr_meshes: list[tuple[str, Mapping[str, Any]]] = []
        m = rule.get("mesh")
        if isinstance(m, Mapping) and _surface_is_transparent(m.get("material")):
            tr_meshes.append((f"{pfx}.mesh", m))
        for vi, mv in enumerate(rule.get("mesh_variants") or []):
            if isinstance(mv, Mapping) and _surface_is_transparent(mv.get("material")):
                tr_meshes.append((f"{pfx}.mesh_variants[{vi}]", mv))

        if has_tr_surface or tr_meshes:
            if not bool(rule.get("skip_outer_skirt", False)):
                warnings.append(f"{pfx}: transparent tile style should set skip_outer_skirt=True")
            for mpfx, m_obj in tr_meshes:
                if m_obj.get("cast_shadows", True) is not False:
                    warnings.append(f"{mpfx}: transparent tile mesh should set cast_shadows=False")

        if "world_uv" in rule and rule["world_uv"] is not None and not isinstance(rule["world_uv"], bool):
            warnings.append(f"{pfx}.world_uv: expected bool, got {type(rule['world_uv']).__name__}")
        if "surface_z_offset" in rule and rule["surface_z_offset"] is not None:
            szo = rule["surface_z_offset"]
            if not _is_num(szo):
                warnings.append(f"{pfx}.surface_z_offset: expected number")
            elif math.isfinite(float(szo)) and (float(szo) < -2.0 or float(szo) > 3.0):
                warnings.append(f"{pfx}.surface_z_offset: {szo} outside C++ clamp range [-2.0, 3.0]")
        if "overlay_mesh_variants" in rule and rule["overlay_mesh_variants"] is not None:
            omv = rule["overlay_mesh_variants"]
            if not isinstance(omv, list) or not all(isinstance(x, Mapping) for x in omv):
                warnings.append(f"{pfx}.overlay_mesh_variants: expected list of mesh objects")

    tks = cfg.get("tile_key_styles")
    if isinstance(tks, Mapping):
        for tk, rule in tks.items():
            if not isinstance(rule, Mapping):
                warnings.append(f"tile_key_styles.{tk}: expected object")
                continue
            _check_tile_style_rule(rule, f"tile_key_styles.{tk}")

    overrides = cfg.get("cell_overrides")
    if isinstance(overrides, list):
        seen_cells: set[tuple[int, int]] = set()
        for idx, ov in enumerate(overrides):
            if not isinstance(ov, Mapping):
                warnings.append(f"cell_overrides[{idx}]: expected object")
                continue
            r, c = ov.get("row"), ov.get("col")
            if not isinstance(r, int) or isinstance(r, bool) or not isinstance(c, int) or isinstance(c, bool):
                warnings.append(f"cell_overrides[{idx}]: row and col must be integers")
                continue
            if (r, c) in seen_cells:
                warnings.append(f"cell_overrides[{idx}]: duplicate override for cell ({r}, {c})")
            seen_cells.add((r, c))
            _check_tile_style_rule(ov, f"cell_overrides[{idx}]")

    props = cfg.get("props")
    if isinstance(props, list):
        for idx, prop in enumerate(props):
            pfx = f"props[{idx}]"
            if not isinstance(prop, Mapping):
                warnings.append(f"{pfx}: expected object")
                continue
            if not prop.get("mesh_path") and not prop.get("bundle_path"):
                warnings.append(f"{pfx}: missing both mesh_path and bundle_path")
            align = prop.get("align")
            if align is not None and align not in VALID_PROP_ALIGNS:
                warnings.append(f"{pfx}.align: invalid value {align!r} (expected one of {VALID_PROP_ALIGNS})")

    decals = cfg.get("decals")
    if isinstance(decals, list):
        for idx, dec in enumerate(decals):
            pfx = f"decals[{idx}]"
            if not isinstance(dec, Mapping):
                warnings.append(f"{pfx}: expected object")
                continue
            mat = dec.get("material")
            if not isinstance(mat, Mapping):
                warnings.append(f"{pfx}.material: expected object")
            else:
                has_src = bool(
                    mat.get("texture_path")
                    or mat.get("bundle_path")
                    or mat.get("atlas_rect")
                    or mat.get("shader_name")
                    or mat.get("allow_null_main_tex")
                )
                if not has_src:
                    warnings.append(f"{pfx}.material: no texture/bundle/shader source set")

    def _validate_surface_overrides(spec: Any, pfx: str) -> None:
        if not isinstance(spec, Mapping):
            return
        co = spec.get("color_overrides")
        if co is not None:
            if not isinstance(co, Mapping):
                warnings.append(f"{pfx}.color_overrides: expected object")
            else:
                for ck, cv in co.items():
                    _check_vec(cv, 4, f"{pfx}.color_overrides.{ck}", non_negative=True)
        fo = spec.get("float_overrides")
        if fo is not None:
            if not isinstance(fo, Mapping):
                warnings.append(f"{pfx}.float_overrides: expected object")
            else:
                for fk, fv in fo.items():
                    if not _is_num(fv) or not math.isfinite(float(fv)):
                        warnings.append(f"{pfx}.float_overrides.{fk}: expected finite number")
        db = spec.get("dep_bundles")
        if db is not None:
            if not isinstance(db, list) or not all(isinstance(x, str) and x.strip() for x in db):
                warnings.append(f"{pfx}.dep_bundles: expected list of non-empty path strings")

    for wk in ("water_surface", "water_basin"):
        if wk in cfg:
            _validate_surface_overrides(cfg.get(wk), wk)
    if isinstance(cfg.get("water_layers"), list):
        for wi, wl in enumerate(cfg["water_layers"]):
            wpfx = f"water_layers[{wi}]"
            if not isinstance(wl, Mapping):
                warnings.append(f"{wpfx}: expected object")
                continue
            _validate_surface_overrides(wl.get("surface"), f"{wpfx}.surface")
            _validate_surface_overrides(wl.get("basin"), f"{wpfx}.basin")
            for bk in ("attach_water_effect", "spine_intersect", "distort_enable", "dynamic_tide", "invisible_surface"):
                if bk in wl and wl[bk] is not None and not isinstance(wl[bk], bool):
                    warnings.append(f"{wpfx}.{bk}: expected bool, got {type(wl[bk]).__name__}")
            if "spine_intersect_mode" in wl and wl["spine_intersect_mode"] is not None:
                sim = str(wl["spine_intersect_mode"]).strip().lower()
                if sim not in VALID_SPINE_INTERSECT_MODES:
                    warnings.append(
                        f"{wpfx}.spine_intersect_mode: invalid value {wl['spine_intersect_mode']!r} "
                        f"(expected one of {VALID_SPINE_INTERSECT_MODES})"
                    )
            if "spine_intersect_scope" in wl and wl["spine_intersect_scope"] is not None:
                sis = str(wl["spine_intersect_scope"]).strip().lower()
                if sis not in VALID_SPINE_INTERSECT_SCOPES:
                    warnings.append(
                        f"{wpfx}.spine_intersect_scope: invalid value {wl['spine_intersect_scope']!r} "
                        f"(expected one of {VALID_SPINE_INTERSECT_SCOPES})"
                    )
            if "spine_tint_color" in wl and wl["spine_tint_color"] is not None:
                _check_vec(wl["spine_tint_color"], 4, f"{wpfx}.spine_tint_color", non_negative=True)
            if "spine_height_tweak" in wl and wl["spine_height_tweak"] is not None:
                sht = wl["spine_height_tweak"]
                if not _is_num(sht):
                    warnings.append(f"{wpfx}.spine_height_tweak: expected number")
                elif math.isfinite(float(sht)) and (float(sht) < 0.0 or float(sht) > 20.0):
                    warnings.append(f"{wpfx}.spine_height_tweak: {sht} outside [0.0, 20.0]")
            if "spine_height_offset" in wl and wl["spine_height_offset"] is not None:
                sho = wl["spine_height_offset"]
                if not _is_num(sho):
                    warnings.append(f"{wpfx}.spine_height_offset: expected number")
                elif math.isfinite(float(sho)) and (float(sho) < -5.0 or float(sho) > 5.0):
                    warnings.append(f"{wpfx}.spine_height_offset: {sho} outside [-5.0, 5.0]")
            if "tile_keys" in wl and wl["tile_keys"] is not None:
                tks_w = wl["tile_keys"]
                if not isinstance(tks_w, list) or not all(isinstance(x, str) and x.strip() for x in tks_w):
                    warnings.append(f"{wpfx}.tile_keys: expected list of non-empty strings")

    if isinstance(cfg.get("surfaces"), Mapping):
        for sk, sv in cfg["surfaces"].items():
            _validate_surface_overrides(sv, f"surfaces.{sk}")

    def _validate_rule_surfaces(rule: Any, pfx: str) -> None:
        if not isinstance(rule, Mapping):
            return
        _validate_surface_overrides(rule.get("surface"), f"{pfx}.surface")
        for vi, sv in enumerate(rule.get("surface_variants") or []):
            _validate_surface_overrides(sv, f"{pfx}.surface_variants[{vi}]")
        if isinstance(rule.get("mesh"), Mapping):
            _validate_surface_overrides(rule["mesh"].get("material"), f"{pfx}.mesh.material")
        for vi, mv in enumerate(rule.get("mesh_variants") or []):
            if isinstance(mv, Mapping):
                _validate_surface_overrides(mv.get("material"), f"{pfx}.mesh_variants[{vi}].material")
        if isinstance(rule.get("overlay_mesh"), Mapping):
            _validate_surface_overrides(rule["overlay_mesh"].get("material"), f"{pfx}.overlay_mesh.material")
        for vi, mv in enumerate(rule.get("overlay_mesh_variants") or []):
            if isinstance(mv, Mapping):
                _validate_surface_overrides(mv.get("material"), f"{pfx}.overlay_mesh_variants[{vi}].material")

    if isinstance(cfg.get("tile_key_styles"), Mapping):
        for tk, rule in cfg["tile_key_styles"].items():
            _validate_rule_surfaces(rule, f"tile_key_styles.{tk}")
    if isinstance(cfg.get("cell_overrides"), list):
        for idx, ov in enumerate(cfg["cell_overrides"]):
            _validate_rule_surfaces(ov, f"cell_overrides[{idx}]")

    if check_files:
        asset_root_raw = str(cfg.get("asset_root") or "").strip()
        asset_root = Path(asset_root_raw) if asset_root_raw else None
        seen_missing: set[tuple[str, str]] = set()
        for fpath, owner, key, _kind in _iter_asset_refs(cfg):
            raw_ref = str(owner[key]).strip()
            p = Path(raw_ref)
            if not p.is_absolute():
                if asset_root is None:
                    mk = (fpath, raw_ref)
                    if mk not in seen_missing:
                        seen_missing.add(mk)
                        warnings.append(f"{fpath}: relative asset path {raw_ref!r} has no asset_root set")
                    continue
                resolved = asset_root / p
            else:
                resolved = p
            if not resolved.is_file():
                mk = (fpath, str(resolved))
                if mk not in seen_missing:
                    seen_missing.add(mk)
                    warnings.append(f"{fpath}: referenced asset file not found: {resolved}")

    return warnings


def export_bundle_files(
    cfg: Mapping[str, Any],
    out_dir: str | Path,
    *,
    custom_level: Mapping[str, Any] | Path | Any | None = None,
    primary_theme: str | None = None,
    mounted_themes: Sequence[str] = (),
) -> Path:
    """Export a 100% portable self-contained bundle with relative paths & copied assets."""
    dst_dir = Path(out_dir).resolve()
    dst_dir.mkdir(parents=True, exist_ok=True)

    cfg_copy = copy.deepcopy(dict(cfg))
    orig_root_raw = str(cfg_copy.get("asset_root") or "").strip()
    orig_root = Path(orig_root_raw) if orig_root_raw else None

    src_to_rel: dict[Path, str] = {}
    used_rel_paths: set[str] = set()
    counts_by_kind: dict[str, int] = {"tiles": 0, "props": 0, "textures": 0, "decals": 0, "bundles": 0}
    external_bundles: list[str] = []
    seen_ext_bundles: set[str] = set()

    for fpath, owner, key, kind in _iter_asset_refs(cfg_copy):
        raw_ref = str(owner[key]).strip()
        p = Path(raw_ref)
        if p.is_absolute():
            src_path = p.resolve()
        elif orig_root is not None:
            src_path = (orig_root / p).resolve()
        else:
            src_path = p.resolve()

        if not src_path.is_file():
            raise FileNotFoundError(f"Cannot export bundle: missing asset for {fpath}: {src_path}")

        if kind == "bundles" and _is_client_game_bundle(src_path):
            src_str = str(src_path)
            owner[key] = src_str
            if src_str not in seen_ext_bundles:
                seen_ext_bundles.add(src_str)
                external_bundles.append(src_str)
            continue

        if src_path in src_to_rel:
            owner[key] = src_to_rel[src_path]
            continue

        sub_dir = kind if kind in counts_by_kind else "textures"
        base_name = src_path.name
        rel_cand = f"{sub_dir}/{base_name}"
        if rel_cand in used_rel_paths:
            parent_hint = src_path.parent.parent.name if src_path.parent.parent else "pack"
            digest = hashlib.sha1(str(src_path).encode("utf-8")).hexdigest()[:6]
            rel_cand = f"{sub_dir}/{parent_hint}_{digest}_{base_name}"

        dst_file = dst_dir / rel_cand
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_path, dst_file)

        src_to_rel[src_path] = rel_cand
        used_rel_paths.add(rel_cand)
        counts_by_kind[sub_dir] = counts_by_kind.get(sub_dir, 0) + 1
        owner[key] = rel_cand

    cfg_copy["asset_root"] = str(dst_dir)
    cfg_out = dst_dir / "map_config.json"
    cfg_out.write_text(
        json.dumps(cfg_copy, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )

    has_level = False
    if custom_level is not None:
        lvl_out = dst_dir / "custom_level.json"
        if isinstance(custom_level, (str, Path)):
            lvl_src = Path(custom_level)
            if not lvl_src.is_file():
                raise FileNotFoundError(f"custom_level file not found: {lvl_src}")
            shutil.copy2(lvl_src, lvl_out)
        elif hasattr(custom_level, "to_level_dict") and callable(custom_level.to_level_dict):
            lvl_doc = custom_level.to_level_dict()
            lvl_out.write_text(
                json.dumps(lvl_doc, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                encoding="utf-8",
            )
        elif isinstance(custom_level, Mapping):
            lvl_out.write_text(
                json.dumps(dict(custom_level), indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                encoding="utf-8",
            )
        else:
            raise TypeError(
                f"custom_level must be a mapping, CustomLevelBuilder, or Path; got {type(custom_level).__name__}"
            )
        has_level = True

    manifest_out = dst_dir / "bundle_manifest.json"
    bundle_meta = {
        "schema_version": 2,
        "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "primary_theme": primary_theme,
        "mounted_themes": list(mounted_themes),
        "has_custom_level": has_level,
        "assets": counts_by_kind,
        "total_assets": sum(counts_by_kind.values()),
        "external_water_bundles": external_bundles,
    }
    manifest_out.write_text(
        json.dumps(bundle_meta, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return dst_dir


__all__ = [
    "export_bundle_files",
    "validate_config",
]
