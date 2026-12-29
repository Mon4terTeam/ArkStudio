"""Flagship Tier B Family Adapter: Multi-Water & Coastal / Sargon Oasis Biomes
(`map_doss_shore`, `map_sargon`, `map_survivaloasis_city`, `map_survivaloasis3`,
 `map_klms`, `map_minosgarden`, `map_rabbithole`, `map_relicsettlement`,
 `map_pool`, `map_seashore`, `map_lakegarden`, `map_ageaegir`, `map_deepsea`, `map_ltny2`).

Full-visual adapters (real atlas PBR crops + real 3D sculpted pads/tiles +
real edge trims + fused composite outer palaces/statues/palms/reefs):
  - `map_doss_shore` (DH-1): Real `TX_Doss_shore_A/N` sunlit resort sandstone & timber +
    `TX_Doss_shore_sandground_A/N/M` sandy ocean seabed (`water_basin`), sculpted 3D
    `S_playground_gird349` highland pads, 4 sculpted `S_playground_gird*` resort deck
    tiles, `s_wood_ground_95` boardwalks, `S_outworld_out147`/`140` pier rails & red
    barriers, opaque 3D tropical palm trees (`S_Outworld_plant_157/161`), beach boulders,
    and shoreline coral reefs.
  - `map_sargon` / `map_survivaloasis_city` (AS-4): Real `arts/maps/map_sargon/`
    `TX_Sargon_D/N/M` (forcing `A=255` on opaque sandstone/buildings while preserving
    real cutout alpha inside palm fronds!), sculpted `S_playground_high46` ivory lotus
    plinths, 4 sculpted `S_playground_low*` sandstone slabs, `S_outworld_PoolEdgeB2`
    turquoise canal coping, `S_outworld_fenceB_74` balustrades, fused multi-object
    Sargon palaces (`PlatformV1`, `PlatformB_18`, `PlatformD_10`, `PlatformE_11`),
    hawk/cat statues (`StatueHawk36`, `StatueCat36`), and oasis palm trees (`plant171`).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image

from .base import (
    ArchitectureGrammar,
    AssetDiscoverySpec,
    AtmosphereAndLightingSpec,
    BaseThemeAdapter,
    LiquidAndMirrorSpec,
    SceneMeshIndex,
    SurfaceCatalogSpec,
    VariantAndPaletteSpec,
    extract_named_texture,
    extract_theme_pbr_bundle,
    force_opaque_rgba,
    patch_alpha_keep_rect,
)
import export_map_assets as ema


# Verified DH-1 UV crops on TX_Doss_shore_A (2048x2048)
DOSS_UV_CROPS: dict[str, tuple[float, float, float, float]] = {
    "highland_top": (0.0202, 0.7763, 0.1177, 0.8649),
    "highland_forbidden": (0.0202, 0.7763, 0.1177, 0.8649),
    "cliff": (0.1029, 0.6838, 0.1941, 0.7563),
    "lowland_road": (0.0081, 0.8781, 0.1220, 0.9941),
    "lowland_floor": (0.2596, 0.8791, 0.3757, 0.9931),
    "resort_var_0": (0.0081, 0.8781, 0.1220, 0.9941),
    "resort_var_1": (0.1352, 0.8781, 0.2491, 0.9941),
    "resort_var_2": (0.2596, 0.8791, 0.3757, 0.9931),
    "resort_var_3": (0.3821, 0.8795, 0.4981, 0.9935),
}

DOSS_FUSED_MESHES: dict[str, list[str]] = {
    "highland_pad": ["S_playground_gird349"],
    "low_resort_0": ["S_playground_gird351"],
    "low_resort_1": ["S_playground_gird353"],
    "low_resort_2": ["S_playground_gird350"],
    "low_resort_3": ["S_playground_gird355"],
    "wood_deck": ["s_wood_ground_95"],
    "rail_1x": ["S_outworld_out147"],
    "red_barrier": ["S_outworld_out140"],
    "palm_a": ["S_Outworld_plant_157"],
    "palm_b": ["S_Outworld_plant_161"],
    "boulder_a": ["S_outworld_stone72"],
    "boulder_b": ["S_outworld_stone75"],
    "reef_a": ["S_outworld_seastone88"],
    "reef_b": ["S_outworld_seastone91"],
}

# Verified AS-4 UV crops on TX_Sargon_D (2048x2048; MUST force A=255 for opaque slots!)
SARGON_UV_CROPS: dict[str, tuple[float, float, float, float]] = {
    "highland_top": (0.2339, 0.8234, 0.3998, 0.8981),
    "highland_forbidden": (0.1563, 0.8126, 0.2312, 0.8981),
    "cliff": (0.2445, 0.0057, 0.3609, 0.1662),
    "lowland_road": (0.0062, 0.9064, 0.0938, 0.9940),
    "lowland_floor": (0.3062, 0.9064, 0.3938, 0.9940),
    "outer_skirt": (0.5087, 0.7781, 0.7242, 0.9590),
    "sand_var_0": (0.0062, 0.9064, 0.0938, 0.9940),
    "sand_var_1": (0.1062, 0.9064, 0.1938, 0.9940),
    "sand_var_2": (0.2062, 0.9064, 0.2938, 0.9940),
    "sand_var_3": (0.3062, 0.9064, 0.3938, 0.9940),
}

SARGON_FUSED_MESHES: dict[str, list[str]] = {
    "highland_pad": ["S_playground_high46"],
    "low_sand_0": ["S_playground_low236"],
    "low_sand_1": ["S_playground_low235"],
    "low_sand_2": ["S_playground_low245"],
    "low_sand_3": ["S_playground_low246"],
    "pool_edge": ["S_outworld_PoolEdgeB2"],
    "fence_balustrade": ["S_outworld_fenceB_80"],
    "palace_north_fused": [
        "S_outworld_PlatformV1",
        "S_outworld_BuildingA_17",
        "S_outworld_BuildingD_62",
        "S_outworld_BuildingD_63",
        "S_outworld_BuildingSmallA_26",
        "S_outworld_BuildingSmallC_27",
        "S_outworld_StatueCat34",
        "S_outworld_StatueHawk35",
    ],
    "palace_west_fused": [
        "S_outworld_PlatformB_18",
        "S_outworld_BuildingB_45",
        "S_outworld_BuildingB_46",
        "S_outworld_BuildingC_47",
        "S_outworld_BuildingC_48",
        "S_outworld_FrameA_13",
        "S_outworld_FrameB_106",
        "S_outworld_FrameB_107",
        "S_outworld_FrameB_108",
        "S_outworld_StatueCat35",
        "S_outworld_StatueHawk37",
        "S_outworld_ribbon_20",
    ],
    "palace_east_fused": [
        "S_outworld_PlatformD_10",
        "S_outworld_BuildingA_18",
        "S_outworld_BuildingB_42",
        "S_outworld_BuildingB_43",
        "S_outworld_BuildingC_44",
        "S_outworld_BuildingF_22",
        "S_outworld_BuildingH_19",
        "S_outworld_BuildingSmallA_27",
        "S_outworld_FrameB_101",
        "S_outworld_FrameB_102",
        "S_outworld_FrameB_103",
    ],
    "palace_ne_fused": [
        "S_outworld_PlatformE_11",
        "S_outworld_BuildingB_44",
        "S_outworld_BuildingC_45",
        "S_outworld_BuildingC_46",
        "S_outworld_FrameB_104",
        "S_outworld_FrameB_105",
    ],
    "statue_hawk": ["S_outworld_StatueHawk36"],
    "statue_cat": ["S_outworld_StatueCat36"],
    "oasis_palm": ["S_outworld_plant171"],
}


class WaterBiomeAdapter(BaseThemeAdapter):
    adapter_name = "water_biome"
    tier = "Tier B"
    supported_themes = (
        "map_doss_shore",
        "map_sargon",
        "map_survivaloasis_city",
        "map_survivaloasis3",
        "map_klms",
        "map_minosgarden",
        "map_rabbithole",
        "map_relicsettlement",
        "map_pool",
        "map_seashore",
        "map_lakegarden",
        "map_ageaegir",
        "map_deepsea",
        "map_ltny2",
    )

    def __init__(self, theme_id: str = "map_doss_shore", **kwargs: Any) -> None:
        super().__init__(theme_id, **kwargs)
        if theme_id in ("map_sargon", "map_survivaloasis_city"):
            self.scene_rel = "scenes/activities/act35side/level_act35side_04/level_act35side_04.ab"
        elif theme_id == "map_doss_shore":
            self.scene_rel = "scenes/activities/act12side/level_act12side_01/level_act12side_01.ab"
        else:
            self.scene_rel = ""

    def _is_sargon_oasis(self) -> bool:
        return self.theme_id in ("map_sargon", "map_survivaloasis_city")

    def resolve_variant_and_palette(self, variant: str) -> VariantAndPaletteSpec:
        if self._is_sargon_oasis():
            mt = self.map_themes.get("SARGON", {})
            avail = ["oasis", "cave", "volcano"]
            v = variant if variant in avail else "oasis"
            return VariantAndPaletteSpec(
                variant=v,
                available_variants=avail,
                map_theme_id=mt.get("themeId", "SARGON"),
                unit_color=mt.get("unitColor", "#fff4e1"),
                buildable_color=mt.get("buildableColor", "#ae4400"),
                emission_color=mt.get("emissionColor", ""),
                trap_tint_color=mt.get("trapTintColor", ""),
                theme_type=mt.get("themeType", ""),
            )

        if self.theme_id == "map_doss_shore":
            mt = self.map_themes.get("SEASHORE", {})
            avail = ["shore", "dosscity", "boating"]
            v = variant if variant in avail else "shore"
            return VariantAndPaletteSpec(
                variant=v,
                available_variants=avail,
                map_theme_id=mt.get("themeId", "SEASHORE"),
                unit_color=mt.get("unitColor", "#ffffff"),
                buildable_color=mt.get("buildableColor", ""),
                emission_color=mt.get("emissionColor", ""),
                trap_tint_color=mt.get("trapTintColor", ""),
                theme_type=mt.get("themeType", "WATER"),
            )

        prof = self.catalog_entry.get("profiles", {})
        mts = prof.get("map_themes", [])
        mt = mts[0] if mts else {}
        return VariantAndPaletteSpec(
            variant=variant or "default",
            available_variants=["default"],
            map_theme_id=mt.get("themeId", ""),
            unit_color=mt.get("unitColor", "#ffffff"),
            buildable_color=mt.get("buildableColor", ""),
            emission_color=mt.get("emissionColor", ""),
            trap_tint_color=mt.get("trapTintColor", ""),
            theme_type=mt.get("themeType", ""),
        )

    def discover_assets(self, out_dir: Path, variant: str) -> AssetDiscoverySpec:
        if self._is_sargon_oasis():
            # Verified: level_act35side_04.ab binds 100% to arts/maps/map_sargon/res.*.ab (TX_Sargon_D/N/M)!
            # CRITICAL: TX_Sargon_D stores A=0 on 98.8% of opaque pixels — force A=255 for opaque exports,
            # and keep real cutout alpha ONLY inside the palm frond UV box for 2-submesh palm trees!
            sargon_dir = self.ab_root / "arts/maps/map_sargon"
            tex = extract_theme_pbr_bundle(
                sargon_dir, out_dir, material_filter="sargon", prefix="atlas", force_opaque_albedo=True
            )
            # Also extract raw TX_Sargon_D with alpha preserved to build palm_cutout_albedo.png
            raw_d = extract_named_texture(sargon_dir, "TX_Sargon_D", out_dir / "_raw_sargon_d.png", force_opaque=False)
            if raw_d:
                raw_img = Image.open(out_dir / raw_d)
                palm_img = patch_alpha_keep_rect(raw_img, (0.50, 0.60, 0.64, 0.78))
                palm_img.save(out_dir / "atlas_palm_cutout.png")
                tex["palm_cutout_albedo"] = "atlas_palm_cutout.png"
                (out_dir / raw_d).unlink(missing_ok=True)

            crops: dict[str, str] = dict(tex)
            for role in ("albedo", "normal", "metallic"):
                if role not in tex:
                    continue
                img = Image.open(out_dir / tex[role])
                for cname, uv_box in SARGON_UV_CROPS.items():
                    out_name = f"{cname}_{role}.png"
                    cropped = ema._crop_uv_rect(img, uv_box, inset_px=2, out_size=256)
                    if role == "albedo":
                        cropped = force_opaque_rgba(cropped)
                    cropped.save(out_dir / out_name)
                    crops[f"{cname}_{role}"] = out_name

            exported_meshes: dict[str, dict[str, Any]] = {}
            warnings: list[str] = []
            scene_ab = self.ab_root / self.scene_rel
            if scene_ab.is_file():
                idx = SceneMeshIndex(scene_ab)
                for out_stem, src_names in SARGON_FUSED_MESHES.items():
                    info, ws = idx.export_fused_arkm(
                        src_names,
                        out_dir / f"{out_stem}.arkm",
                        center_xy=True,
                        keep_z_origin=False,
                        audit_name=out_stem,
                    )
                    warnings.extend(ws)
                    if info:
                        exported_meshes[out_stem] = info

            return AssetDiscoverySpec(
                theme_id=self.theme_id,
                scene_rel_path=self.scene_rel,
                ab_layout=self.catalog_entry.get("layout", []),
                primary_material="MT_Sargon",
                atlas_textures=crops,
                exported_meshes=exported_meshes,
                audit_warnings=warnings,
            )

        if self.theme_id == "map_doss_shore":
            tex = extract_theme_pbr_bundle(
                self.theme_dir, out_dir, material_filter="doss_shore", prefix="atlas", force_opaque_albedo=True
            )
            # Extract sandy seabed atlas (TX_Doss_shore_sandground_A/N/M) for water_basin!
            sand_a = extract_named_texture(self.theme_dir, "TX_Doss_shore_sandground_A", out_dir / "sandground_albedo.png", force_opaque=True)
            sand_n = extract_named_texture(self.theme_dir, "TX_Doss_shore_sandground_N", out_dir / "sandground_normal.png", decode_normal=True)
            if sand_a:
                tex["sand_albedo"] = sand_a
                sand_img = Image.open(out_dir / sand_a)
                ema._crop_uv_rect(sand_img, (0.25, 0.25, 0.75, 0.75), inset_px=2, out_size=256).save(out_dir / "water_basin_albedo.png")
                tex["water_basin_albedo"] = "water_basin_albedo.png"
            if sand_n:
                tex["sand_normal"] = sand_n
                sand_n_img = Image.open(out_dir / sand_n)
                ema._crop_uv_rect(sand_n_img, (0.25, 0.25, 0.75, 0.75), inset_px=2, out_size=256).save(out_dir / "water_basin_normal.png")
                tex["water_basin_normal"] = "water_basin_normal.png"

            crops = dict(tex)
            for role in ("albedo", "normal"):
                if role not in tex:
                    continue
                img = Image.open(out_dir / tex[role])
                for cname, uv_box in DOSS_UV_CROPS.items():
                    out_name = f"{cname}_{role}.png"
                    ema._crop_uv_rect(img, uv_box, inset_px=2, out_size=256).save(out_dir / out_name)
                    crops[f"{cname}_{role}"] = out_name

            exported_meshes = {}
            warnings = []
            scene_ab = self.ab_root / self.scene_rel
            if scene_ab.is_file():
                idx = SceneMeshIndex(scene_ab)
                for out_stem, src_names in DOSS_FUSED_MESHES.items():
                    info, ws = idx.export_fused_arkm(
                        src_names,
                        out_dir / f"{out_stem}.arkm",
                        center_xy=True,
                        keep_z_origin=False,
                        audit_name=out_stem,
                    )
                    warnings.extend(ws)
                    if info:
                        exported_meshes[out_stem] = info

            return AssetDiscoverySpec(
                theme_id=self.theme_id,
                scene_rel_path=self.scene_rel,
                ab_layout=self.catalog_entry.get("layout", []),
                primary_material="MT_Doss_shore",
                atlas_textures=crops,
                exported_meshes=exported_meshes,
                audit_warnings=warnings,
            )

        tex = extract_theme_pbr_bundle(self.theme_dir, out_dir, material_filter="", prefix="atlas")
        return AssetDiscoverySpec(
            theme_id=self.theme_id,
            scene_rel_path=self.scene_rel,
            ab_layout=self.catalog_entry.get("layout", []),
            primary_material=self.theme_id,
            atlas_textures=tex,
        )

    def _atlas_mat(self, assets: AssetDiscoverySpec, blend_mode: str = "opaque",
                   alpha: float = 1.0, glossiness: float = 0.25, metallic: float = 0.04,
                   bump_scale: float = 0.85, tint: list[float] | None = None,
                   albedo_key: str = "albedo") -> dict[str, Any]:
        t = assets.atlas_textures
        m: dict[str, Any] = {
            "texture_path": t.get(albedo_key, t.get("albedo", "atlas_albedo.png")),
            "blend_mode": blend_mode,
            "alpha": alpha,
            "glossiness": glossiness,
            "metallic": metallic,
            "bump_scale": bump_scale,
        }
        if "normal" in t:
            m["normal_path"] = t["normal"]
        if "metallic" in t and albedo_key == "albedo":
            m["metallic_path"] = t["metallic"]
        if tint:
            m["tint"] = tint
        return m

    def _crop_mat(self, assets: AssetDiscoverySpec, crop_key: str,
                  tint: list[float] | None = None, glossiness: float = 0.24,
                  metallic: float = 0.04, bump_scale: float = 0.85) -> dict[str, Any]:
        t = assets.atlas_textures
        m: dict[str, Any] = {
            "texture_path": t.get(f"{crop_key}_albedo", t.get("albedo", "atlas_albedo.png")),
            "glossiness": glossiness,
            "metallic": metallic,
            "bump_scale": bump_scale,
        }
        if f"{crop_key}_normal" in t:
            m["normal_path"] = t[f"{crop_key}_normal"]
        if f"{crop_key}_metallic" in t:
            m["metallic_path"] = t[f"{crop_key}_metallic"]
        if tint:
            m["tint"] = tint
        return m

    def build_surfaces(self, assets: AssetDiscoverySpec, pal: VariantAndPaletteSpec, out_dir: Path) -> SurfaceCatalogSpec:
        if self._is_sargon_oasis():
            surfaces = {
                "highland_top": self._crop_mat(assets, "highland_top", tint=[1.08, 1.06, 1.02], glossiness=0.26),
                "highland_forbidden": self._crop_mat(assets, "highland_forbidden", tint=[1.04, 1.02, 0.98], glossiness=0.22),
                "highland_cliff": self._crop_mat(assets, "cliff", tint=[1.06, 1.04, 1.00], glossiness=0.20, bump_scale=0.95),
                "lowland_road": self._crop_mat(assets, "lowland_road", tint=[1.08, 1.04, 0.98], glossiness=0.22),
                "lowland_floor": self._crop_mat(assets, "lowland_floor", tint=[1.06, 1.02, 0.96], glossiness=0.20),
                "outer_skirt": self._crop_mat(assets, "cliff", tint=[0.96, 0.94, 0.90], glossiness=0.18),
                "pit": self._crop_mat(assets, "outer_skirt", tint=[0.88, 1.02, 1.00], glossiness=0.18),
            }
            atlas_mat = self._atlas_mat(assets, glossiness=0.28, metallic=0.04, tint=[1.08, 1.06, 1.02])
            tile_meshes: dict[str, Any] = {}
            if "highland_pad" in assets.exported_meshes:
                tile_meshes["highland_deployable"] = {
                    "mesh_path": "highland_pad.arkm",
                    "material": atlas_mat,
                    "xy_fit": 1.0,
                    "z_scale": 1.0,
                    "z_offset": -0.002,
                    "fit_to_tile_height": True,
                    "keep_base_plateau": True,
                    "cast_shadows": True,
                }
            sand_mesh_variants = [
                {
                    "mesh_path": f"low_sand_{i}.arkm",
                    "material": atlas_mat,
                    "xy_fit": 1.0,
                    "z_scale": 1.0,
                    "z_offset": 0.0,
                    "cast_shadows": False,
                }
                for i in range(4)
                if f"low_sand_{i}" in assets.exported_meshes
            ]
            tile_key_styles: dict[str, Any] = {
                "tile_road": (
                    {"mesh_variants": sand_mesh_variants}
                    if sand_mesh_variants
                    else {"surface_variants": [self._crop_mat(assets, f"sand_var_{i}") for i in range(4)]}
                ),
                "tile_floor": (
                    {"mesh_variants": sand_mesh_variants}
                    if sand_mesh_variants
                    else {"surface": self._crop_mat(assets, "lowland_floor")}
                ),
            }
            return SurfaceCatalogSpec(
                surfaces=surfaces,
                tile_meshes=tile_meshes,
                tile_key_styles=tile_key_styles,
                top_uv_scale=1.0,
                cliff_uv_scale=0.65,
                merge_highlands=True,
                bevel_width=0.075,
                bevel_drop=0.045,
                skirt_depth=0.58,
                contact_ao_enabled=True,
                contact_ao_strength=0.38,
                grid_lines_enabled=False,
                grid_line_alpha=0.0,
            )

        if self.theme_id == "map_doss_shore":
            surfaces = {
                "highland_top": self._crop_mat(assets, "highland_top", tint=[1.16, 1.14, 1.08], glossiness=0.26),
                "highland_forbidden": self._crop_mat(assets, "highland_forbidden", tint=[1.12, 1.06, 0.96], glossiness=0.22),
                "highland_cliff": self._crop_mat(assets, "cliff", tint=[1.14, 1.10, 1.04], glossiness=0.22, bump_scale=0.90),
                "lowland_road": self._crop_mat(assets, "lowland_road", tint=[1.18, 1.16, 1.10], glossiness=0.24),
                "lowland_floor": self._crop_mat(assets, "lowland_floor", tint=[1.14, 1.12, 1.06], glossiness=0.22),
                "outer_skirt": self._crop_mat(assets, "cliff", tint=[1.04, 1.00, 0.94], glossiness=0.18),
                "pit": self._crop_mat(assets, "cliff", tint=[0.55, 0.52, 0.48], glossiness=0.12),
            }
            atlas_mat = self._atlas_mat(assets, glossiness=0.28, metallic=0.04, tint=[1.16, 1.14, 1.08])
            tile_meshes = {}
            if "highland_pad" in assets.exported_meshes:
                tile_meshes["highland_deployable"] = {
                    "mesh_path": "highland_pad.arkm",
                    "material": atlas_mat,
                    "xy_fit": 1.0,
                    "z_scale": 1.0,
                    "z_offset": -0.002,
                    "fit_to_tile_height": True,
                    "keep_base_plateau": True,
                    "cast_shadows": True,
                }
            resort_variants = [
                {
                    "mesh_path": f"low_resort_{i}.arkm",
                    "material": atlas_mat,
                    "xy_fit": 1.0,
                    "z_scale": 1.0,
                    "z_offset": 0.0,
                    "cast_shadows": False,
                }
                for i in range(4)
                if f"low_resort_{i}" in assets.exported_meshes
            ]
            tile_key_styles = {
                "tile_road": (
                    {"mesh_variants": resort_variants}
                    if resort_variants
                    else {"surface_variants": [self._crop_mat(assets, f"resort_var_{i}") for i in range(4)]}
                ),
            }
            if "wood_deck" in assets.exported_meshes:
                tile_key_styles["tile_woodrd"] = {
                    "mesh": {
                        "mesh_path": "wood_deck.arkm",
                        "material": atlas_mat,
                        "xy_fit": 1.0,
                        "z_scale": 1.0,
                        "cast_shadows": False,
                    },
                }
            return SurfaceCatalogSpec(
                surfaces=surfaces,
                tile_meshes=tile_meshes,
                tile_key_styles=tile_key_styles,
                top_uv_scale=1.0,
                cliff_uv_scale=0.65,
                merge_highlands=True,
                bevel_width=0.075,
                bevel_drop=0.045,
                skirt_depth=0.62,
                contact_ao_enabled=True,
                contact_ao_strength=0.36,
                grid_lines_enabled=False,
                grid_line_alpha=0.0,
            )

        return SurfaceCatalogSpec(top_uv_scale=0.5, cliff_uv_scale=0.5)

    def build_liquids_and_mirrors(self, assets: AssetDiscoverySpec, pal: VariantAndPaletteSpec) -> LiquidAndMirrorSpec:
        if self._is_sargon_oasis():
            return LiquidAndMirrorSpec(
                enable_water_system=True,
                water_surface_z=0.35,
                water_basin_depth=0.72,
                water_basin=self._crop_mat(assets, "outer_skirt", tint=[0.95, 1.05, 1.02], glossiness=0.18),
                water_profile_hint="WE_Static",
            )
        if self.theme_id == "map_doss_shore":
            wbasin: dict[str, Any] = {}
            if "water_basin_albedo" in assets.atlas_textures:
                wbasin = {
                    "texture_path": assets.atlas_textures["water_basin_albedo"],
                    "tint": [1.15, 1.12, 1.06],
                    "glossiness": 0.18,
                }
                if "water_basin_normal" in assets.atlas_textures:
                    wbasin["normal_path"] = assets.atlas_textures["water_basin_normal"]
            return LiquidAndMirrorSpec(
                enable_water_system=True,
                water_surface_z=0.12,
                water_basin_depth=0.55,
                water_basin=wbasin,
                water_profile_hint="WE_Dynamic",
            )
        return LiquidAndMirrorSpec(enable_water_system=True)

    def build_atmosphere_and_lighting(self, pal: VariantAndPaletteSpec) -> AtmosphereAndLightingSpec:
        if self._is_sargon_oasis():
            return AtmosphereAndLightingSpec(
                lighting_mode="scene_native",
                shadow_strength=0.45,
                albedo_gain=1.08,
                cliff_bottom_shade=0.70,
                forbidden_shade=0.94,
                floor_shade=0.96,
                ambient_sky=[0.78, 0.76, 0.70],
                ambient_equator=[0.66, 0.62, 0.56],
                ambient_ground=[0.44, 0.40, 0.34],
                ae_profile_hint="AE_Sargon",
            )
        return AtmosphereAndLightingSpec(
            lighting_mode="scene_native",
            shadow_strength=0.46,
            albedo_gain=1.12,
            cliff_bottom_shade=0.72,
            forbidden_shade=0.92,
            floor_shade=0.96,
            ambient_sky=[0.80, 0.84, 0.90],
            ambient_equator=[0.66, 0.64, 0.60],
            ambient_ground=[0.44, 0.46, 0.48],
            ae_profile_hint="AE_DossShore",
            pp_profile_hint="PP_DossShore",
        )

    def build_architecture_grammar(self, assets: AssetDiscoverySpec, pal: VariantAndPaletteSpec) -> ArchitectureGrammar:
        if self._is_sargon_oasis():
            atlas_mat = self._atlas_mat(assets, glossiness=0.26, metallic=0.04, bump_scale=0.85, tint=[1.08, 1.06, 1.02])
            edge_trims: list[dict[str, Any]] = []
            if "pool_edge" in assets.exported_meshes:
                edge_trims.append({
                    "name": "sargon_canal_coping",
                    "match": "lowland_pit",
                    "align": "base_at_lowland",
                    "mesh_path": "pool_edge.arkm",
                    "material": atlas_mat,
                    "length_fit": 1.0,
                    "thickness_scale": 0.30,
                    "z_scale": 0.38,
                    "outward_offset": 0.46,
                    "z_offset": 0.08,
                    "cast_shadows": False,
                    "receive_shadows": True,
                })
            if "fence_balustrade" in assets.exported_meshes:
                edge_trims.append({
                    "name": "sargon_perimeter_balustrade",
                    "match": "arena_outer",
                    "align": "base_at_lowland",
                    "mesh_path": "fence_balustrade.arkm",
                    "material": atlas_mat,
                    "sides": ["N", "W", "E"],
                    "length_fit": 1.0,
                    "thickness_scale": 1.0,
                    "z_scale": 0.85,
                    "outward_offset": 0.50,
                    "z_offset": 0.0,
                    "cast_shadows": True,
                    "receive_shadows": True,
                })

            backdrop_ring: list[dict[str, Any]] = []
            if "palace_north_fused" in assets.exported_meshes:
                backdrop_ring.append({
                    "name": "sargon_north_palace",
                    "mesh_path": "palace_north_fused.arkm",
                    "material": atlas_mat,
                    "align": "base_on_surface",
                    "sides": ["N"],
                    "distance": 2.0,
                    "spacing": 8.0,
                    "z_level": 1.4,
                    "z_jitter": 0.0,
                    "face_inward": False,
                    "yaw_offset_deg": 0.0,
                    "scale": [0.90, 0.90, 0.90],
                    "cast_shadows": False,
                    "receive_shadows": True,
                })
            if "palace_west_fused" in assets.exported_meshes:
                backdrop_ring.append({
                    "name": "sargon_west_colonnade",
                    "mesh_path": "palace_west_fused.arkm",
                    "material": atlas_mat,
                    "align": "base_on_surface",
                    "sides": ["W"],
                    "distance": 1.8,
                    "spacing": 5.8,
                    "z_level": 1.3,
                    "z_jitter": 0.1,
                    "face_inward": False,
                    "yaw_offset_deg": 0.0,
                    "scale": [0.88, 0.88, 0.88],
                    "cast_shadows": False,
                    "receive_shadows": True,
                })
            if "palace_east_fused" in assets.exported_meshes:
                east_vars = ["palace_east_fused.arkm"]
                if "palace_ne_fused" in assets.exported_meshes:
                    east_vars.append("palace_ne_fused.arkm")
                backdrop_ring.append({
                    "name": "sargon_east_palaces",
                    "mesh_variants": east_vars,
                    "material": atlas_mat,
                    "align": "base_on_surface",
                    "sides": ["E"],
                    "distance": 1.9,
                    "spacing": 5.8,
                    "z_level": 1.4,
                    "z_jitter": 0.1,
                    "face_inward": False,
                    "yaw_offset_deg": 0.0,
                    "scale": [0.86, 0.86, 0.86],
                    "cast_shadows": False,
                    "receive_shadows": True,
                })
            if "statue_hawk" in assets.exported_meshes:
                statues = [f"{k}.arkm" for k in ("statue_hawk", "statue_cat") if k in assets.exported_meshes]
                backdrop_ring.append({
                    "name": "sargon_statues",
                    "mesh_variants": statues,
                    "material": atlas_mat,
                    "align": "base_on_surface",
                    "sides": ["S"],
                    "distance": 0.85,
                    "spacing": 3.6,
                    "z_level": 0.0,
                    "z_jitter": 0.0,
                    "face_inward": True,
                    "scale": [1.05, 1.05, 1.05],
                    "cast_shadows": True,
                    "receive_shadows": True,
                })
            if "oasis_palm" in assets.exported_meshes and "palm_cutout_albedo" in assets.atlas_textures:
                backdrop_ring.append({
                    "name": "sargon_oasis_palms",
                    "mesh_path": "oasis_palm.arkm",
                    "material": self._atlas_mat(
                        assets, blend_mode="cutout", alpha=1.0, glossiness=0.16,
                        tint=[1.12, 1.15, 1.04], albedo_key="palm_cutout_albedo",
                    ),
                    "align": "base_on_surface",
                    "sides": ["S", "N", "W", "E"],
                    "distance": 1.1,
                    "spacing": 4.0,
                    "z_level": 0.10,
                    "z_jitter": 0.12,
                    "face_inward": True,
                    "scale": [1.18, 1.18, 1.18],
                    "cast_shadows": True,
                    "receive_shadows": True,
                })

            return ArchitectureGrammar(
                void_policy="auto_outer_forbidden",
                edge_trims=edge_trims,
                backdrop_ring=backdrop_ring,
                preserve_backdrop=True,
                preserve_animated_props=True,
                enable_special_surfaces=True,
                enable_env_lighting_bridge=True,
                host_requirements=[
                    "HGSceneWaterEffect (StylizedWater sub-plaza canals at z=+0.35)",
                    "TX_Sargon_D opaque alpha=255 patch + palm frond cutout mask",
                ],
                fallback_strategy="uses built-in ripple water overlay when host HGSceneWaterEffect is absent",
            )

        if self.theme_id == "map_doss_shore":
            atlas_mat = self._atlas_mat(assets, glossiness=0.26, metallic=0.04, bump_scale=0.85, tint=[1.16, 1.14, 1.08])
            edge_trims = []
            if "rail_1x" in assets.exported_meshes:
                edge_trims.append({
                    "name": "doss_pier_rail",
                    "match": "arena_outer",
                    "align": "base_at_lowland",
                    "mesh_path": "rail_1x.arkm",
                    "material": atlas_mat,
                    "sides": ["S"],
                    "length_fit": 1.0,
                    "thickness_scale": 1.0,
                    "z_scale": 1.0,
                    "outward_offset": 0.48,
                    "z_offset": 0.0,
                    "cast_shadows": True,
                    "receive_shadows": True,
                })
            if "red_barrier" in assets.exported_meshes:
                edge_trims.append({
                    "name": "doss_resort_barrier",
                    "match": "highland_void",
                    "align": "base_on_surface",
                    "mesh_path": "red_barrier.arkm",
                    "material": atlas_mat,
                    "sides": ["W"],
                    "length_fit": 0.95,
                    "thickness_scale": 0.75,
                    "z_scale": 0.78,
                    "outward_offset": 0.44,
                    "z_offset": 0.0,
                    "cast_shadows": True,
                    "receive_shadows": True,
                })

            backdrop_ring = []
            palms = [f"{k}.arkm" for k in ("palm_a", "palm_b") if k in assets.exported_meshes]
            if palms:
                backdrop_ring.append({
                    "name": "doss_tropical_palms",
                    "mesh_variants": palms,
                    "material": atlas_mat,  # Verified: DH-1 palms are OPAQUE modeled 3D geometry!
                    "align": "base_on_surface",
                    "sides": ["W", "N"],
                    "distance": 1.0,
                    "spacing": 3.4,
                    "z_level": 0.0,
                    "z_jitter": 0.10,
                    "face_inward": True,
                    "scale": [1.15, 1.15, 1.15],
                    "cast_shadows": True,
                    "receive_shadows": True,
                })
            boulders = [f"{k}.arkm" for k in ("boulder_a", "boulder_b") if k in assets.exported_meshes]
            if boulders:
                backdrop_ring.append({
                    "name": "doss_beach_boulders",
                    "mesh_variants": boulders,
                    "material": atlas_mat,
                    "align": "base_on_surface",
                    "sides": ["W", "N"],
                    "distance": 1.7,
                    "spacing": 3.8,
                    "z_level": 0.08,
                    "z_jitter": 0.08,
                    "face_inward": True,
                    "scale": [1.05, 1.05, 1.05],
                    "cast_shadows": True,
                    "receive_shadows": True,
                })
            reefs = [f"{k}.arkm" for k in ("reef_a", "reef_b") if k in assets.exported_meshes]
            if reefs:
                backdrop_ring.append({
                    "name": "doss_coral_reefs",
                    "mesh_variants": reefs,
                    "material": atlas_mat,
                    "align": "base_on_surface",
                    "sides": ["E", "S"],
                    "distance": 1.8,
                    "spacing": 4.0,
                    "z_level": 0.95,
                    "z_jitter": 0.12,
                    "face_inward": True,
                    "scale": [0.92, 0.92, 0.92],
                    "cast_shadows": False,
                    "receive_shadows": True,
                })

            return ArchitectureGrammar(
                void_policy="auto_outer_forbidden",
                edge_trims=edge_trims,
                backdrop_ring=backdrop_ring,
                preserve_backdrop=True,
                preserve_animated_props=True,
                enable_special_surfaces=True,
                enable_env_lighting_bridge=True,
                host_requirements=[
                    "HGSceneWaterEffect (StylizedWater + sortingLayerID=-327233145, sortingOrder=-1)",
                ],
                fallback_strategy="uses built-in ripple water overlay when host HGSceneWaterEffect is absent",
            )

        return ArchitectureGrammar(
            void_policy="auto_outer_forbidden",
            preserve_backdrop=True,
            preserve_animated_props=True,
        )
