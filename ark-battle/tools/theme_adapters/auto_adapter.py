"""Tier A AutoThemeAdapter — generic declarative fallback for standard PBR themes (~68 themes).

Automatically discovers any of the 4 AB layouts (`res.ab`, `materials/*.ab`, etc.),
extracts primary D/N/M/E atlas textures, extracts Zero-Shell scene parameters
(`highland_height`, `emission_color`, `highland_emission_color`, `camera_effect`,
`map_effects`, `camera_background_color`) from the official source `.ab` scene bundle
and sanitized `stage_table.json` `mapThemes`, and emits a clean portable `theme_pack/`
+ `map_config.json`.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .base import (
    ArchitectureGrammar,
    AssetDiscoverySpec,
    AtmosphereAndLightingSpec,
    BaseThemeAdapter,
    LiquidAndMirrorSpec,
    SurfaceCatalogSpec,
    VariantAndPaletteSpec,
    extract_theme_pbr_bundle,
)
from .scene_metadata import (
    DEFAULT_EMISSION_COLOR_HEX,
    classify_edge_trim_only_tile_keys,
    extract_scene_metadata,
    read_scene_tile_grid,
)


class AutoThemeAdapter(BaseThemeAdapter):
    adapter_name = "auto_declarative"
    tier = "Tier A"

    def __init__(self, theme_id: str, scene_rel_path: str = "", **kwargs: Any) -> None:
        super().__init__(theme_id, **kwargs)
        self.scene_rel_path = scene_rel_path
        self._scene_meta_cache: dict[str, Any] | None = None

    def _resolve_scene_ab(self) -> Path | None:
        if not self.scene_rel_path:
            return None
        cand = Path(self.scene_rel_path)
        if cand.is_file():
            return cand
        rel = self.ab_root / self.scene_rel_path.lstrip("/")
        if rel.is_file():
            return rel
        return None

    def _get_scene_metadata(self) -> dict[str, Any]:
        if self._scene_meta_cache is not None:
            return self._scene_meta_cache
        scene_ab = self._resolve_scene_ab()
        if scene_ab is not None:
            try:
                self._scene_meta_cache = extract_scene_metadata(
                    scene_ab, stage_table=self.stage_table
                )
                return self._scene_meta_cache
            except Exception:
                pass
        self._scene_meta_cache = {}
        return self._scene_meta_cache

    def resolve_variant_and_palette(self, variant: str) -> VariantAndPaletteSpec:
        prof = self.catalog_entry.get("profiles", {})
        mts = prof.get("map_themes", [])
        mt = mts[0] if mts else {}
        smeta = self._get_scene_metadata()
        avail = ["default"] + [v for v in self.catalog_entry.get("variants", []) if v != "default"]
        em = smeta.get("emission_color") or mt.get("emissionColor", "") or DEFAULT_EMISSION_COLOR_HEX
        hi_em = smeta.get("highland_emission_color") or mt.get("highlandEmissionColor", "") or ""
        if hi_em.upper() == em.upper():
            hi_em = ""
        return VariantAndPaletteSpec(
            variant=variant if variant in avail else "default",
            available_variants=avail,
            map_theme_id=smeta.get("map_theme_key") or mt.get("themeId", ""),
            unit_color=mt.get("unitColor", "#ffffff") or "#ffffff",
            buildable_color=mt.get("buildableColor", ""),
            emission_color=em.upper(),
            highland_emission_color=hi_em.upper() if hi_em else "",
            trap_tint_color=mt.get("trapTintColor", ""),
            theme_type=mt.get("themeType", ""),
        )

    def discover_assets(self, out_dir: Path, variant: str) -> AssetDiscoverySpec:
        mat_filter = variant if variant not in ("", "default") else ""
        tex = extract_theme_pbr_bundle(self.theme_dir, out_dir, material_filter=mat_filter, prefix="atlas")
        if not tex and mat_filter:
            tex = extract_theme_pbr_bundle(self.theme_dir, out_dir, material_filter="", prefix="atlas")
        return AssetDiscoverySpec(
            theme_id=self.theme_id,
            scene_rel_path=self.scene_rel_path,
            ab_layout=self.catalog_entry.get("layout", []),
            atlas_textures=tex,
        )

    def build_surfaces(self, assets: AssetDiscoverySpec, pal: VariantAndPaletteSpec, out_dir: Path) -> SurfaceCatalogSpec:
        # AutoThemeAdapter lets the C++20 engine's GPU scene palette & procedural masonry handle
        # clean seamless surfaces unless explicit tile crops are authored by a family adapter.
        return SurfaceCatalogSpec(
            top_uv_scale=0.5,
            cliff_uv_scale=0.5,
            contact_ao_enabled=True,
            contact_ao_strength=0.44,
            grid_lines_enabled=True,
            grid_line_alpha=0.14,
        )

    def build_liquids_and_mirrors(self, assets: AssetDiscoverySpec, pal: VariantAndPaletteSpec) -> LiquidAndMirrorSpec:
        prof = self.catalog_entry.get("profiles", {})
        w_hints = prof.get("water", [])
        return LiquidAndMirrorSpec(
            enable_water_system=True,
            water_profile_hint=w_hints[0] if w_hints else "",
        )

    def build_atmosphere_and_lighting(self, pal: VariantAndPaletteSpec) -> AtmosphereAndLightingSpec:
        prof = self.catalog_entry.get("profiles", {})
        ae = prof.get("ae", [])
        pp = prof.get("pp", [])
        smeta = self._get_scene_metadata()
        return AtmosphereAndLightingSpec(
            lighting_mode="scene_native",
            ae_profile_hint=ae[0] if ae else "",
            pp_profile_hint=pp[0] if pp else "",
            highland_height=smeta.get("highland_height"),
            camera_effect=str(smeta.get("camera_effect") or ""),
            map_effects=list(smeta.get("map_effects") or []),
            camera_background_color=smeta.get("camera_background_color"),
        )

    def classify_edge_trims(
        self,
        edge_trims: list[dict[str, Any]],
        placed_props: list[dict[str, Any]],
        prop_sizes: dict[str, list[float]] | None = None,
    ) -> list[dict[str, Any]]:
        """Auto-populate `only_tile_keys` on edge trims by auditing source scene placements."""
        scene_ab = self._resolve_scene_ab()
        if scene_ab is None or not edge_trims or not placed_props:
            return edge_trims
        map_w, map_h, cells = read_scene_tile_grid(scene_ab)
        if not cells:
            return edge_trims
        out: list[dict[str, Any]] = []
        for trim in edge_trims:
            t_copy = dict(trim)
            if not t_copy.get("only_tile_keys"):
                sz = (prop_sizes or {}).get(str(t_copy.get("mesh_path") or ""))
                only_keys, _audit = classify_edge_trim_only_tile_keys(
                    t_copy, placed_props, map_w, map_h, cells, prop_size=sz
                )
                if only_keys:
                    t_copy["only_tile_keys"] = only_keys
            out.append(t_copy)
        return out

    def build_architecture_grammar(self, assets: AssetDiscoverySpec, pal: VariantAndPaletteSpec) -> ArchitectureGrammar:
        return ArchitectureGrammar(
            void_policy="auto_outer_forbidden",
            preserve_backdrop=True,
            preserve_animated_props=True,
            host_requirements=[],
            fallback_strategy="auto_scene_palette_pbr",
        )
