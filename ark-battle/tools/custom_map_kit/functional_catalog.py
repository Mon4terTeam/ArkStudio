"""Cohesive Theme Pack v2, Functional Catalog, Water Preset, and Asset-Reference Helpers.

Extracted from ``builder.py`` (re-exported 100% by ``builder.py`` for full import compatibility)
so ``CustomMapBuilder`` stays lean and modular.
"""
from __future__ import annotations

import copy
import importlib
import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

_TOOLS_DIR = Path(__file__).resolve().parent.parent
_ARK_BATTLE_DIR = _TOOLS_DIR.parent

DEFAULT_REALTIME_SHADER_BUNDLE = str(
    _ARK_BATTLE_DIR / "assets" / "shaders" / "ark_scene_realtime_lights.ab"
)
DEFAULT_THEME_PACKS_ROOT = _ARK_BATTLE_DIR / "state" / "theme_packs"
DEFAULT_SCENE_PACKS_ROOT = _ARK_BATTLE_DIR / "state" / "scene_packs"
COMMON_FUNCTIONAL_PACK_NAME = "_common_functional"
MASTER_WATER_CATALOG_NAME = "_water_catalog.json"
MECHANICS_PRESET_FILENAME = "mechanics_preset.json"
MASTER_MECHANICS_CATALOG_NAME = "_mechanics_catalog.json"

# Surface material keys that reference external asset files (relative to asset_root or absolute)
_SURFACE_FILE_KEYS = (
    "texture_path",
    "normal_path",
    "metallic_path",
    "emission_path",
    "dissolve_path",
    "bundle_path",
)

# A-class official Arknights tiles whose visuals come from native Torappu.Battle.Map Tile._effect
# or flat floor-rune decals layered onto the active theme's base tiles
A_CLASS_NATIVE_EFFECT_TILES = frozenset((
    "tile_healing",
    "tile_volcano",
    "tile_infection",
    "tile_corrosion",
    "tile_corrosion_2",
    "tile_defup",
    "tile_defbreak",
    "tile_bigforce",
    "tile_gazebo",
    "tile_speedup",
    "tile_grvtybtn",
    "tile_smog",
    "tile_rcm_crate",
    "tile_rcm_operator",
    "tile_yinyang_road",
    "tile_yinyang_wall",
    "tile_yinyang_switch",
    "tile_creep",
    "tile_creepf",
    "tile_act56side_dream_road",
    "tile_act56side_dream_wall",
    "tile_ftstart",
    "tile_act27side",
    "tile_sleep_road",
    "tile_sleep_wall",
    "tile_bnspck_road",
    "tile_toxic",
    "tile_toxicroad",
    "tile_toxicwall",
    "tile_toxichill",
    "tile_mpprts_enemy_born",
    "tile_steam",
    "tile_pollution_road",
    "tile_pollution_roadf",
    "tile_pollution_wall",
    "tile_pollution_wallf",
    "tile_replace_road",
    "tile_replace_wall",
    "tile_dygmny_1",
    "tile_dygmny_2",
    "tile_dygmny_3",
    "tile_character",
    "tile_cnvfuse",
    "tile_cnvfuse_fbd",
    "tile_deepsea",
    "tile_deepwater",
    "tile_duel_grassland",
    "tile_flower",
    "tile_flowerf",
    "tile_mire",
    "tile_passable_wall_forbidden",
    "tile_richfd",
    "tile_ristar_road",
    "tile_ristar_road_forbidden",
    "tile_sandrope",
    "tile_sandrope_2",
    "tile_xbdpsea",
))

_HIGHLAND_A_CLASS_TILES = frozenset((
    "tile_defup",
    "tile_gazebo",
    "tile_smog",
    "tile_rcm_operator",
    "tile_yinyang_wall",
    "tile_act56side_dream_wall",
    "tile_sleep_wall",
    "tile_toxicwall",
    "tile_toxichill",
    "tile_mpprts_enemy_born",
    "tile_pollution_wall",
    "tile_pollution_wallf",
    "tile_replace_wall",
    "tile_dygmny_3",
))

# Non-C++ metadata keys stripped from lighting_preset.json when installing into cfg["lighting"]
_LIGHTING_META_KEYS = frozenset((
    "donor_local_lights_sample",
    "canonical_id",
    "series_id",
    "stage_id",
    "legacy_tag",
    "theme_key",
    "schema_version",
    "mood",
    "title",
    "rationale",
    "sun_policy",
    "source_module",
))

# Optional L4 Shadow Profiles (fallback matching official_theme_registry.SHADOW_PROFILES)
FALLBACK_SHADOW_PROFILES: dict[str, dict[str, Any]] = {
    "outdoor_crisp": {
        "high_quality": True,
        "heightfield_enabled": True,
        "cast_from_backdrop": True,
        "shadow_distance": 65.0,
        "pcf_radius": 1.35,
        "shadow_strength": 0.58,
        "shadow_ambient": 0.40,
        "shadow_tint": [0.76, 0.82, 0.96],
        "contact_ao": 0.38,
        "macro_ao": 0.24,
        "local_occlusion": 0.55,
    },
    "enclosed_interior": {
        "high_quality": True,
        "heightfield_enabled": True,
        "cast_from_backdrop": False,
        "shadow_distance": 55.0,
        "pcf_radius": 1.45,
        "shadow_strength": 0.36,
        "shadow_ambient": 0.26,
        "shadow_tint": [0.78, 0.83, 0.95],
        "contact_ao": 0.28,
        "macro_ao": 0.16,
        "local_occlusion": 0.38,
    },
    "night_lantern": {
        "high_quality": True,
        "heightfield_enabled": True,
        "cast_from_backdrop": True,
        "shadow_distance": 60.0,
        "pcf_radius": 1.50,
        "shadow_strength": 0.34,
        "shadow_ambient": 0.34,
        "shadow_tint": [0.70, 0.78, 0.96],
        "contact_ao": 0.30,
        "macro_ao": 0.18,
        "local_occlusion": 0.34,
    },
    "arctic_glacial": {
        "high_quality": True,
        "heightfield_enabled": True,
        "cast_from_backdrop": True,
        "shadow_distance": 65.0,
        "pcf_radius": 1.35,
        "shadow_strength": 0.48,
        "shadow_ambient": 0.34,
        "shadow_tint": [0.70, 0.82, 1.00],
        "contact_ao": 0.34,
        "macro_ao": 0.22,
        "local_occlusion": 0.50,
    },
}

# Built-in zero-donor portable water presets (rebind_host_water_effect=False).
WATER_PRESETS: dict[str, dict[str, Any]] = {
    "clear_turquoise": {
        "surface": {
            "tint": [0.18, 0.74, 0.80],
            "blend_mode": "transparent",
            "render_queue": 2960,
            "alpha": 0.70,
            "glossiness": 0.88,
            "metallic": 0.08,
        },
        "basin": {
            "tint": [0.15, 0.30, 0.33],
            "blend_mode": "opaque",
            "glossiness": 0.16,
            "metallic": 0.0,
        },
    },
    "deep_ocean": {
        "surface": {
            "tint": [0.08, 0.32, 0.56],
            "blend_mode": "transparent",
            "render_queue": 2960,
            "alpha": 0.82,
            "glossiness": 0.90,
            "metallic": 0.12,
        },
        "basin": {
            "tint": [0.06, 0.14, 0.24],
            "blend_mode": "opaque",
            "glossiness": 0.12,
            "metallic": 0.0,
        },
    },
    "crimson_mirror": {
        "surface": {
            "tint": [0.54, 0.14, 0.18],
            "blend_mode": "transparent",
            "render_queue": 2960,
            "alpha": 0.78,
            "glossiness": 0.94,
            "metallic": 0.22,
        },
        "basin": {
            "tint": [0.20, 0.07, 0.09],
            "blend_mode": "opaque",
            "glossiness": 0.18,
            "metallic": 0.05,
        },
    },
    "paddy_canal": {
        "surface": {
            "tint": [0.24, 0.56, 0.44],
            "blend_mode": "transparent",
            "render_queue": 2960,
            "alpha": 0.72,
            "glossiness": 0.84,
            "metallic": 0.06,
        },
        "basin": {
            "tint": [0.22, 0.27, 0.18],
            "blend_mode": "opaque",
            "glossiness": 0.14,
            "metallic": 0.0,
        },
    },
    "icy_glacial": {
        "surface": {
            "tint": [0.46, 0.78, 0.92],
            "blend_mode": "transparent",
            "render_queue": 2960,
            "alpha": 0.68,
            "glossiness": 0.92,
            "metallic": 0.10,
        },
        "basin": {
            "tint": [0.26, 0.38, 0.48],
            "blend_mode": "opaque",
            "glossiness": 0.20,
            "metallic": 0.02,
        },
    },
}


def list_water_presets() -> list[str]:
    """Return all built-in standalone portable water preset names."""
    return list(WATER_PRESETS.keys())


def _import_theme_adapters_module(submodule: str) -> Any:
    """Lazily import ``theme_adapters.<submodule>`` regardless of caller ``sys.path``."""
    mod_name = f"theme_adapters.{submodule}"
    try:
        return importlib.import_module(mod_name)
    except ModuleNotFoundError as exc:
        if exc.name not in ("theme_adapters", mod_name):
            raise
    tools_str = str(_TOOLS_DIR)
    if tools_str not in sys.path:
        sys.path.insert(0, tools_str)
    return importlib.import_module(mod_name)


def _try_import_official_registry() -> Any | None:
    try:
        return _import_theme_adapters_module("official_theme_registry")
    except ModuleNotFoundError:
        return None


def _resolve_canonical_theme_id(theme_id: str) -> str:
    """Resolve canonical ID, legacy tag, stage_id, or official code via official_theme_registry."""
    raw = str(theme_id).strip()
    reg = _try_import_official_registry()
    if reg is not None and hasattr(reg, "resolve_canonical_id"):
        try:
            return str(reg.resolve_canonical_id(raw))
        except KeyError:
            pass
    try:
        presets = _import_theme_adapters_module("theme_lighting_presets")
        if hasattr(presets, "resolve_canonical_id"):
            try:
                return str(presets.resolve_canonical_id(raw))
            except KeyError:
                pass
    except ModuleNotFoundError:
        pass
    return raw


def _resolve_legacy_tag_for_theme(theme_id: str) -> str:
    """Resolve legacy scene_packs tag for a canonical ID, stage_id, or legacy tag."""
    raw = str(theme_id).strip()
    reg = _try_import_official_registry()
    if reg is not None and hasattr(reg, "OFFICIAL_THEMES") and hasattr(reg, "resolve_canonical_id"):
        try:
            cid = str(reg.resolve_canonical_id(raw))
            info = reg.OFFICIAL_THEMES.get(cid)
            if isinstance(info, Mapping) and info.get("legacy_tag"):
                return str(info["legacy_tag"])
        except KeyError:
            pass
    try:
        presets = _import_theme_adapters_module("theme_lighting_presets")
        if hasattr(presets, "resolve_theme_key"):
            return str(presets.resolve_theme_key(raw))
    except (ModuleNotFoundError, KeyError):
        pass
    return raw


def _resolve_asset_path_str(raw: str, pack_dir: Path, *, keep_relative: bool) -> str:
    """Resolve a pack-relative asset path; non-primary packs become absolute paths for C++."""
    s = str(raw or "").strip()
    if not s:
        return ""
    p = Path(s)
    if p.is_absolute():
        return str(p)
    if keep_relative:
        return s.replace("\\", "/")
    return str((pack_dir / p).resolve())


def rewrite_surface_paths(
    surface: Mapping[str, Any] | None,
    pack_dir: Path,
    *,
    keep_relative: bool,
) -> dict[str, Any]:
    if not isinstance(surface, Mapping):
        return {}
    out = copy.deepcopy(dict(surface))
    for k in _SURFACE_FILE_KEYS:
        if k in out and out[k]:
            out[k] = _resolve_asset_path_str(str(out[k]), pack_dir, keep_relative=keep_relative)
    if isinstance(out.get("dep_bundles"), list):
        out["dep_bundles"] = [
            _resolve_asset_path_str(str(db), pack_dir, keep_relative=keep_relative)
            for db in out["dep_bundles"]
            if str(db or "").strip()
        ]
    return out


def rewrite_tile_rule_paths(
    rule: Mapping[str, Any],
    pack_dir: Path,
    *,
    keep_relative: bool,
) -> dict[str, Any]:
    """Deep-copy a ``TileStyleRule`` and rewrite all asset paths relative to ``pack_dir``."""
    out = copy.deepcopy(dict(rule))

    def _rw_mesh(m: Any) -> Any:
        if not isinstance(m, Mapping):
            return m
        mo = copy.deepcopy(dict(m))
        if mo.get("mesh_path"):
            mo["mesh_path"] = _resolve_asset_path_str(str(mo["mesh_path"]), pack_dir, keep_relative=keep_relative)
        if mo.get("bundle_path"):
            mo["bundle_path"] = _resolve_asset_path_str(str(mo["bundle_path"]), pack_dir, keep_relative=keep_relative)
        if isinstance(mo.get("material"), Mapping):
            mo["material"] = rewrite_surface_paths(mo["material"], pack_dir, keep_relative=keep_relative)
        return mo

    if isinstance(out.get("surface"), Mapping):
        out["surface"] = rewrite_surface_paths(out["surface"], pack_dir, keep_relative=keep_relative)
    if isinstance(out.get("surface_variants"), list):
        out["surface_variants"] = [
            rewrite_surface_paths(sv, pack_dir, keep_relative=keep_relative)
            for sv in out["surface_variants"]
        ]
    if isinstance(out.get("mesh"), Mapping):
        out["mesh"] = _rw_mesh(out["mesh"])
    if isinstance(out.get("mesh_variants"), list):
        out["mesh_variants"] = [_rw_mesh(mv) for mv in out["mesh_variants"]]
    if isinstance(out.get("overlay_mesh"), Mapping):
        out["overlay_mesh"] = _rw_mesh(out["overlay_mesh"])
    if isinstance(out.get("overlay_mesh_variants"), list):
        out["overlay_mesh_variants"] = [_rw_mesh(mv) for mv in out["overlay_mesh_variants"]]
    if isinstance(out.get("decal"), Mapping):
        dec = copy.deepcopy(dict(out["decal"]))
        if isinstance(dec.get("material"), Mapping):
            dec["material"] = rewrite_surface_paths(dec["material"], pack_dir, keep_relative=keep_relative)
        out["decal"] = dec
    return out


# Compatibility aliases
_rewrite_surface_paths = rewrite_surface_paths
_rewrite_tile_rule_paths = rewrite_tile_rule_paths


def _is_client_game_bundle(path: Path) -> bool:
    s = str(path).replace("\\", "/")
    return "StreamingAssets/AB/" in s or (s.endswith(".ab") and "/game/" in s)


def _load_catalog_list(path: Path, wrapper_keys: tuple[str, ...]) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return [dict(item) for item in raw if isinstance(item, Mapping)]
    if isinstance(raw, Mapping):
        for wk in wrapper_keys:
            val = raw.get(wk)
            if isinstance(val, list):
                return [dict(item) for item in val if isinstance(item, Mapping)]
    return []


def _load_master_water_catalog(theme_packs_root: Path) -> list[dict[str, Any]]:
    master_path = theme_packs_root / MASTER_WATER_CATALOG_NAME
    if master_path.is_file():
        raw = json.loads(master_path.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return [dict(x) for x in raw if isinstance(x, Mapping)]
        if isinstance(raw, Mapping):
            for k in ("waters", "materials", "entries", "items"):
                if isinstance(raw.get(k), list):
                    return [dict(x) for x in raw[k] if isinstance(x, Mapping)]
            out: list[dict[str, Any]] = []
            for v in raw.values():
                if isinstance(v, Mapping) and ("water_id" in v or "bundle_path" in v):
                    out.append(dict(v))
                elif isinstance(v, list):
                    out.extend(dict(x) for x in v if isinstance(x, Mapping))
            return out
    collected: list[dict[str, Any]] = []
    if theme_packs_root.is_dir():
        for p in sorted(theme_packs_root.iterdir()):
            if not p.is_dir() or p.name.startswith("_"):
                continue
            wp = p / "catalogs" / "waters.json"
            if wp.is_file():
                collected.extend(_load_catalog_list(wp, ("waters", "materials", "entries")))
    return collected


def list_waters(
    theme: str | None = None,
    family: str | None = None,
    *,
    theme_packs_root: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Browse authentic official Arknights water materials across exported Theme Packs v2."""
    root = Path(theme_packs_root) if theme_packs_root is not None else DEFAULT_THEME_PACKS_ROOT
    entries: list[dict[str, Any]]
    if theme is not None:
        cid = _resolve_canonical_theme_id(str(theme))
        per_pack = root / cid / "catalogs" / "waters.json"
        if per_pack.is_file():
            entries = _load_catalog_list(per_pack, ("waters", "materials", "entries"))
        else:
            entries = [
                e
                for e in _load_master_water_catalog(root)
                if str(e.get("canonical_theme_id") or e.get("theme") or "").lower() == cid.lower()
            ]
    else:
        entries = _load_master_water_catalog(root)

    if family is not None:
        want_fam = str(family).strip().lower()
        entries = [
            e
            for e in entries
            if str(e.get("water_family") or e.get("family") or "").strip().lower() == want_fam
        ]
    return copy.deepcopy(entries)


def get_theme_mechanics(
    theme_id: str | Path,
    *,
    theme_packs_root: str | Path | None = None,
) -> dict[str, Any]:
    """Load ``mechanics_preset.json`` for any official Theme Pack v2 (by canonical ID, legacy tag, or path)."""
    root = Path(theme_packs_root) if theme_packs_root is not None else DEFAULT_THEME_PACKS_ROOT
    cand = Path(theme_id)
    if cand.is_file() and cand.name == MECHANICS_PRESET_FILENAME:
        data = json.loads(cand.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"Expected JSON object in {cand}")
        return copy.deepcopy(data)
    if cand.is_dir() and (cand / MECHANICS_PRESET_FILENAME).is_file():
        data = json.loads((cand / MECHANICS_PRESET_FILENAME).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"Expected JSON object in {cand / MECHANICS_PRESET_FILENAME}")
        return copy.deepcopy(data)

    raw_str = str(theme_id).strip()
    cid = _resolve_canonical_theme_id(raw_str)
    for folder_name in (cid, raw_str):
        mp = root / folder_name / MECHANICS_PRESET_FILENAME
        if mp.is_file():
            data = json.loads(mp.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError(f"Expected JSON object in {mp}")
            return copy.deepcopy(data)
    raise FileNotFoundError(
        f"Theme mechanics preset not found for {theme_id!r} (resolved={cid!r}) under {root}"
    )


def list_theme_mechanics(
    *,
    tier: int | None = None,
    theme_packs_root: str | Path | None = None,
) -> list[dict[str, Any]]:
    """List ``mechanics_preset.json`` entries across all exported Theme Packs v2 (optionally filtered by tier)."""
    root = Path(theme_packs_root) if theme_packs_root is not None else DEFAULT_THEME_PACKS_ROOT
    entries: list[dict[str, Any]] = []
    master_path = root / MASTER_MECHANICS_CATALOG_NAME
    if master_path.is_file():
        raw = json.loads(master_path.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            entries = [dict(x) for x in raw if isinstance(x, Mapping)]
        elif isinstance(raw, Mapping):
            loaded = False
            for wk in ("themes", "mechanics", "presets", "entries", "items"):
                val = raw.get(wk)
                if isinstance(val, list):
                    entries = [dict(x) for x in val if isinstance(x, Mapping)]
                    loaded = True
                    break
                if isinstance(val, Mapping):
                    entries = [dict(x) for x in val.values() if isinstance(x, Mapping)]
                    loaded = True
                    break
            if not loaded:
                entries = [
                    dict(v)
                    for v in raw.values()
                    if isinstance(v, Mapping) and "canonical_id" in v
                ]
    if not entries and root.is_dir():
        for p in sorted(root.iterdir()):
            if not p.is_dir() or p.name.startswith("_"):
                continue
            mp = p / MECHANICS_PRESET_FILENAME
            if mp.is_file():
                doc = json.loads(mp.read_text(encoding="utf-8"))
                if isinstance(doc, Mapping):
                    entries.append(dict(doc))

    if tier is not None:
        want_tier = int(tier)
        entries = [e for e in entries if e.get("tier") is not None and int(e["tier"]) == want_tier]
    entries.sort(key=lambda e: str(e.get("canonical_id") or ""))
    return copy.deepcopy(entries)


def _clamp_rule_flush_z(rule: dict[str, Any], min_z_offset: float = 0.004) -> None:
    """Ensure 3D tile meshes do not protrude above Tile.world_z (-Z up) and bury native Tile._effect."""
    z_clean = round(float(min_z_offset), 4)
    m = rule.get("mesh")
    if isinstance(m, dict):
        cur = float(m.get("z_offset", 0.0))
        if cur < min_z_offset:
            m["z_offset"] = z_clean
    mvs = rule.get("mesh_variants")
    if isinstance(mvs, list):
        for mv in mvs:
            if isinstance(mv, dict):
                cur = float(mv.get("z_offset", 0.0))
                if cur < min_z_offset:
                    mv["z_offset"] = z_clean


def _surface_is_transparent(surface: Mapping[str, Any] | None) -> bool:
    if not isinstance(surface, Mapping):
        return False
    bm = str(surface.get("blend_mode", "opaque")).strip().lower()
    return bm in ("transparent", "fade")


def _iter_asset_refs(cfg: dict[str, Any]):
    """Yield ``(field_path, owner_dict, key_or_index, kind_hint)`` for all asset file references.

    Includes ``visual_layers[*].props`` and ``visual_layers[*].tile_overrides`` so
    ``validate(check_files=True)`` and ``export_bundle()`` handle dynamic layers seamlessly.
    """
    def _walk_surface(obj: Any, prefix: str, tex_kind: str = "textures"):
        if not isinstance(obj, dict):
            return
        for k in _SURFACE_FILE_KEYS:
            val = obj.get(k)
            if isinstance(val, str) and val.strip():
                hint = "bundles" if k == "bundle_path" else tex_kind
                yield (f"{prefix}.{k}", obj, k, hint)
        deps = obj.get("dep_bundles")
        if isinstance(deps, list):
            for di, dval in enumerate(deps):
                if isinstance(dval, str) and dval.strip():
                    yield (f"{prefix}.dep_bundles[{di}]", deps, di, "bundles")

    def _walk_mesh(obj: Any, prefix: str, default_mesh_kind: str = "tiles"):
        if not isinstance(obj, dict):
            return
        for mk in ("mesh_path", "corner_mesh_path"):
            val = obj.get(mk)
            if isinstance(val, str) and val.strip():
                yield (f"{prefix}.{mk}", obj, mk, default_mesh_kind)
        if isinstance(obj.get("mesh_variants"), list):
            mvs = obj["mesh_variants"]
            for vi, mv in enumerate(mvs):
                if isinstance(mv, str) and mv.strip():
                    yield (f"{prefix}.mesh_variants[{vi}]", mvs, vi, default_mesh_kind)
                elif isinstance(mv, dict):
                    yield from _walk_mesh(mv, f"{prefix}.mesh_variants[{vi}]", default_mesh_kind)
        yield from _walk_surface(obj, prefix)
        if isinstance(obj.get("material"), dict):
            yield from _walk_surface(obj["material"], f"{prefix}.material")

    def _walk_tile_rule(rule: Any, prefix: str):
        if not isinstance(rule, dict):
            return
        if isinstance(rule.get("surface"), dict):
            yield from _walk_surface(rule["surface"], f"{prefix}.surface")
        if isinstance(rule.get("surface_variants"), list):
            for vi, sv in enumerate(rule["surface_variants"]):
                yield from _walk_surface(sv, f"{prefix}.surface_variants[{vi}]")
        if isinstance(rule.get("mesh"), dict):
            yield from _walk_mesh(rule["mesh"], f"{prefix}.mesh", "tiles")
        if isinstance(rule.get("mesh_variants"), list):
            for vi, mv in enumerate(rule["mesh_variants"]):
                yield from _walk_mesh(mv, f"{prefix}.mesh_variants[{vi}]", "tiles")
        if isinstance(rule.get("overlay_mesh"), dict):
            yield from _walk_mesh(rule["overlay_mesh"], f"{prefix}.overlay_mesh", "tiles")
        if isinstance(rule.get("overlay_mesh_variants"), list):
            for vi, mv in enumerate(rule["overlay_mesh_variants"]):
                yield from _walk_mesh(mv, f"{prefix}.overlay_mesh_variants[{vi}]", "tiles")
        if isinstance(rule.get("decal"), dict):
            dec = rule["decal"]
            yield from _walk_surface(dec, f"{prefix}.decal", tex_kind="decals")
            if isinstance(dec.get("material"), dict):
                yield from _walk_surface(dec["material"], f"{prefix}.decal.material", tex_kind="decals")

    surfaces = cfg.get("surfaces")
    if isinstance(surfaces, dict):
        for slot, s_obj in surfaces.items():
            yield from _walk_surface(s_obj, f"surfaces.{slot}")

    for wk in ("water_surface", "water_basin"):
        if isinstance(cfg.get(wk), dict):
            yield from _walk_surface(cfg[wk], wk)

    if isinstance(cfg.get("water_layers"), list):
        for i, wl in enumerate(cfg["water_layers"]):
            if isinstance(wl, dict):
                if isinstance(wl.get("surface"), dict):
                    yield from _walk_surface(wl["surface"], f"water_layers[{i}].surface")
                if isinstance(wl.get("basin"), dict):
                    yield from _walk_surface(wl["basin"], f"water_layers[{i}].basin")

    if isinstance(cfg.get("tile_meshes"), dict):
        for slot, tm in cfg["tile_meshes"].items():
            yield from _walk_mesh(tm, f"tile_meshes.{slot}", "tiles")

    if isinstance(cfg.get("tile_key_styles"), dict):
        for tkey, rule in cfg["tile_key_styles"].items():
            yield from _walk_tile_rule(rule, f"tile_key_styles.{tkey}")

    if isinstance(cfg.get("cell_overrides"), list):
        for i, ov in enumerate(cfg["cell_overrides"]):
            yield from _walk_tile_rule(ov, f"cell_overrides[{i}]")

    if isinstance(cfg.get("props"), list):
        for i, prop in enumerate(cfg["props"]):
            yield from _walk_mesh(prop, f"props[{i}]", "props")

    if isinstance(cfg.get("visual_layers"), list):
        for li, layer in enumerate(cfg["visual_layers"]):
            if not isinstance(layer, dict):
                continue
            if isinstance(layer.get("props"), list):
                for pi, prop in enumerate(layer["props"]):
                    yield from _walk_mesh(prop, f"visual_layers[{li}].props[{pi}]", "props")
            if isinstance(layer.get("tile_overrides"), list):
                for oi, ov in enumerate(layer["tile_overrides"]):
                    yield from _walk_tile_rule(ov, f"visual_layers[{li}].tile_overrides[{oi}]")

    if isinstance(cfg.get("decals"), list):
        for i, dec in enumerate(cfg["decals"]):
            if isinstance(dec, dict):
                yield from _walk_surface(dec, f"decals[{i}]", tex_kind="decals")
                if isinstance(dec.get("material"), dict):
                    yield from _walk_surface(dec["material"], f"decals[{i}].material", tex_kind="decals")

    if isinstance(cfg.get("edge_trims"), list):
        for i, et in enumerate(cfg["edge_trims"]):
            yield from _walk_mesh(et, f"edge_trims[{i}]", "props")

    if isinstance(cfg.get("under_supports"), list):
        for i, us in enumerate(cfg["under_supports"]):
            yield from _walk_mesh(us, f"under_supports[{i}]", "props")

    if isinstance(cfg.get("backdrop_ring"), list):
        for i, br in enumerate(cfg["backdrop_ring"]):
            yield from _walk_mesh(br, f"backdrop_ring[{i}]", "props")

    lighting = cfg.get("lighting")
    if isinstance(lighting, dict):
        sb = lighting.get("shader_bundle")
        if isinstance(sb, str) and sb.strip():
            yield ("lighting.shader_bundle", lighting, "shader_bundle", "bundles")


__all__ = [
    "A_CLASS_NATIVE_EFFECT_TILES",
    "COMMON_FUNCTIONAL_PACK_NAME",
    "DEFAULT_REALTIME_SHADER_BUNDLE",
    "DEFAULT_SCENE_PACKS_ROOT",
    "DEFAULT_THEME_PACKS_ROOT",
    "FALLBACK_SHADOW_PROFILES",
    "MASTER_MECHANICS_CATALOG_NAME",
    "MASTER_WATER_CATALOG_NAME",
    "MECHANICS_PRESET_FILENAME",
    "WATER_PRESETS",
    "_HIGHLAND_A_CLASS_TILES",
    "_LIGHTING_META_KEYS",
    "_SURFACE_FILE_KEYS",
    "_clamp_rule_flush_z",
    "_import_theme_adapters_module",
    "_is_client_game_bundle",
    "_iter_asset_refs",
    "_load_catalog_list",
    "_load_master_water_catalog",
    "_resolve_asset_path_str",
    "_resolve_canonical_theme_id",
    "_resolve_legacy_tag_for_theme",
    "_rewrite_surface_paths",
    "_rewrite_tile_rule_paths",
    "_surface_is_transparent",
    "_try_import_official_registry",
    "get_theme_mechanics",
    "list_theme_mechanics",
    "list_water_presets",
    "list_waters",
    "rewrite_surface_paths",
    "rewrite_tile_rule_paths",
]
