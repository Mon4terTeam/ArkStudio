"""Flagship Tier B Family Adapter: Cropland / Reedfield / Bamboo / Courtyard
(`map_cropland`, `map_reedfield`, `map_bambooforest`, `map_courtyard`).

Full-visual adapters (real atlas PBR crops + real 3D sculpted highland/lowland tiles +
real edge trims + offline fused composite outer buildings/foliage):
  - `map_cropland` (HS-8): Real `TX_Cropland_D/N/M/E` concrete walkways & muddy paddy
    beds, sculpted `S_playground_High_60` pads, `S_outworld_lowwall_48` + `pillar1_169`
    embankment trims, fused Yanese farmhouses & alpha-blended overhanging tree canopy,
    native `ReflectHighlightWater` (`layer=4, sortingLayerID=-327233145, sortingOrder=-1`),
    and live `HighlightPolluteTile` blight projection.
  - `map_reedfield` (FC-1): Real `TX_Reedfield_A/N/M` weathered Tara stone & mossy
    earth, sculpted 400-tri Celtic-knot `S_playground_high56` pedestals, 4 sculpted
    `S_playground_type*` mud/moss tiles, north stone ruin wall (`S_Outworld_bricks20`),
    south weathered wooden pier (`S_playground_pier2`), fused East/West village ruin
    complexes + 3D ruined boat (`S_Outworld_boat3`), and bright silver-white 3D waving
    reeds (`StandardRealtimeShadowAndWaving`, lightmap-reset & bounce-restored).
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
)
import export_map_assets as ema


# Verified UV crops from level_act31side_08.ab -> TX_Cropland_D (1024x1024)
CROPLAND_UV_CROPS: dict[str, tuple[float, float, float, float]] = {
    "highland_top": (0.0017, 0.7925, 0.1074, 0.8982),
    "highland_forbidden": (0.8020, 0.7920, 0.8980, 0.8980),
    "cliff": (0.1118, 0.7916, 0.1936, 0.8982),
    "lowland_road": (0.8009, 0.9009, 0.8991, 0.9991),
    "lowland_floor": (0.1009, 0.9009, 0.1991, 0.9991),
    "paddy_var_0": (0.0009, 0.9009, 0.0991, 0.9991),
    "paddy_var_1": (0.1009, 0.9009, 0.1991, 0.9991),
    "paddy_var_2": (0.2009, 0.9009, 0.2991, 0.9991),
    "paddy_var_3": (0.3009, 0.9009, 0.3991, 0.9991),
}

CROPLAND_FUSED_MESHES: dict[str, list[str]] = {
    "highland_pad": ["S_playground_High_60"],
    "lowwall_1x": ["S_outworld_lowwall_48"],
    "pillar_post": ["S_outworld_pillar1_169"],
    "sluice_frame": ["S_outworld_prop3_20"],
    "bldg_north_fused": ["S_outworld_Building_102", "S_outworld_Building_103"],
    "bldg_nw_trunk": ["S_outworld_Building_101", "S_outworld_tree01_14"],
    "tree_canopy_fade": [
        "S_outworld_transparent_leaf_298",
        "S_outworld_transparent_leaf_299",
        "S_outworld_transparent_leaf_300",
        "S_outworld_transparent_leaf_301",
        "S_outworld_transparent_leaf_302",
    ],
    "bldg_east_village": [f"S_outworld_Building_{i}" for i in range(104, 115)],
    "prop_machine": ["S_outworld_prop_machine1_09"],
}

# Verified UV crops from level_act22side_01.ab -> TX_Reedfield_A (1024x1024)
REEDFIELD_UV_CROPS: dict[str, tuple[float, float, float, float]] = {
    "highland_top": (0.7007, 0.9010, 0.7992, 0.9995),
    "highland_forbidden": (0.4178, 0.7708, 0.5077, 0.8658),
    "cliff": (0.5695, 0.7707, 0.6946, 0.8982),
    "lowland_road": (0.0037, 0.9040, 0.0964, 0.9968),
    "lowland_floor": (0.8034, 0.9040, 0.8961, 0.9968),
    "mud_var_0": (0.0037, 0.9040, 0.0964, 0.9968),
    "mud_var_1": (0.1037, 0.9040, 0.1965, 0.9968),
    "mud_var_2": (0.2038, 0.9040, 0.2966, 0.9968),
    "mud_var_3": (0.8034, 0.9040, 0.8961, 0.9968),
}

REEDFIELD_FUSED_MESHES: dict[str, list[str]] = {
    "highland_pad": ["S_playground_high56"],
    "low_tile_0": ["S_playground_type231"],
    "low_tile_1": ["S_playground_type218"],
    "low_tile_2": ["S_playground_type217"],
    "low_tile_3": ["S_playground_type210"],
    "brick_wall_n": ["S_Outworld_bricks20"],
    "brick_curb": ["S_Outworld_bricks48"],
    "pier_1x": ["S_playground_pier2"],
    "bridge_1x": ["S_Outworld_bridges40"],
    "ruin_east_fused": [
        "S_Outworld_building129",
        "S_Outworld_building107",
        "S_Outworld_building90",
        "S_Outworld_building91",
        "S_Outworld_building92",
        "S_Outworld_building115",
        "S_Outworld_building116",
        "S_Outworld_building117",
        "S_Outworld_brokenroof4",
        "S_Outworld_bricks44",
        "S_Outworld_bricks45",
        "S_Outworld_bricks47",
        "S_Outworld_bricks50",
        "S_Outworld_bricks51",
    ],
    "ruin_west_fused": [
        "S_Outworld_building93",
        "S_Outworld_building96",
        "S_Outworld_building98",
        "S_Outworld_building99",
        "S_Outworld_building122",
        "S_Outworld_roof4",
        "S_Outworld_brokenroof9",
        "S_Outworld_bricks40",
        "S_Outworld_bricks41",
        "S_Outworld_bricks42",
        "S_Outworld_bricks43",
    ],
    "ruin_prop_a": ["S_Outworld_ruin32"],
    "ruin_prop_b": ["S_Outworld_ruin35"],
    "boat_3d": ["S_Outworld_boat3"],
    "lantern": ["S_Outworld_light7"],
    "reed_clump_3d": ["S_Outworld_reeds164"],
}


class CroplandReedfieldAdapter(BaseThemeAdapter):
    adapter_name = "cropland_reedfield"
    tier = "Tier B"
    supported_themes = ("map_cropland", "map_reedfield", "map_bambooforest", "map_courtyard")

    def __init__(self, theme_id: str = "map_cropland", **kwargs: Any) -> None:
        super().__init__(theme_id, **kwargs)
        if theme_id == "map_reedfield":
            self.scene_rel = "scenes/activities/act22side/level_act22side_01/level_act22side_01.ab"
        else:
            self.scene_rel = "scenes/activities/act31side/level_act31side_08/level_act31side_08.ab"

    def resolve_variant_and_palette(self, variant: str) -> VariantAndPaletteSpec:
        if self.theme_id == "map_reedfield":
            mt = self.map_themes.get("REEDFIELD", {})
            avail = ["day", "overcast"]
            v = variant if variant in avail else "day"
            return VariantAndPaletteSpec(
                variant=v,
                available_variants=avail,
                map_theme_id=mt.get("themeId", "REEDFIELD"),
                unit_color=mt.get("unitColor", "#dfd5c8"),
                buildable_color=mt.get("buildableColor", ""),
                emission_color=mt.get("emissionColor", ""),
                trap_tint_color=mt.get("trapTintColor", ""),
                theme_type=mt.get("themeType", ""),
            )

        mt_key = "CROPLAND" if "CROPLAND" in self.map_themes else "COURTYARD"
        mt = self.map_themes.get(mt_key, {})
        avail = ["day", "night"]
        v = variant if variant in avail else "day"
        return VariantAndPaletteSpec(
            variant=v,
            available_variants=avail,
            map_theme_id=mt.get("themeId", ""),
            unit_color=mt.get("unitColor", "#ffffff"),
            buildable_color=mt.get("buildableColor", ""),
            emission_color=mt.get("emissionColor", ""),
            trap_tint_color=mt.get("trapTintColor", ""),
            theme_type=mt.get("themeType", ""),
        )

    def discover_assets(self, out_dir: Path, variant: str) -> AssetDiscoverySpec:
        is_reed = (self.theme_id == "map_reedfield")
        src_dir = self.theme_dir if self.theme_dir.is_dir() else (
            self.ab_root / ("arts/maps/map_reedfield" if is_reed else "arts/maps/map_cropland")
        )
        tex = extract_theme_pbr_bundle(src_dir, out_dir, material_filter="", prefix="atlas")

        # Extract secondary foliage/transparent atlas textures
        if is_reed:
            ga = extract_named_texture(src_dir, "TX_Reedfield_grass_A", out_dir / "grass_albedo.png")
            if ga:
                tex["grass_albedo"] = ga
        else:
            td = extract_named_texture(src_dir, "TX_Cropland_transparent_D", out_dir / "transparent_albedo.png")
            if td:
                tex["transparent_albedo"] = td

        # Crop exact verified PBR tile swatches from main atlas
        uv_crops = REEDFIELD_UV_CROPS if is_reed else CROPLAND_UV_CROPS
        crops: dict[str, str] = dict(tex)
        for role in ("albedo", "normal", "metallic", "emission"):
            if role not in tex:
                continue
            img = Image.open(out_dir / tex[role])
            for cname, uv_box in uv_crops.items():
                out_name = f"{cname}_{role}.png"
                ema._crop_uv_rect(img, uv_box, inset_px=2, out_size=256).save(out_dir / out_name)
                crops[f"{cname}_{role}"] = out_name

        # Export sculpted 3D pads, trims, and fused outer buildings/ruins
        mesh_map = REEDFIELD_FUSED_MESHES if is_reed else CROPLAND_FUSED_MESHES
        scene_ab = self.ab_root / self.scene_rel
        exported_meshes: dict[str, dict[str, Any]] = {}
        warnings: list[str] = []
        if scene_ab.is_file():
            idx = SceneMeshIndex(scene_ab)
            for out_stem, src_names in mesh_map.items():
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
            primary_material="MT_Reedfield" if is_reed else "MT_Cropland",
            atlas_textures=crops,
            exported_meshes=exported_meshes,
            audit_warnings=warnings,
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
        if albedo_key == "albedo":
            if "normal" in t:
                m["normal_path"] = t["normal"]
            if "metallic" in t:
                m["metallic_path"] = t["metallic"]
            if "emission" in t:
                m["emission_path"] = t["emission"]
                m["emission_color"] = [0.14, 0.14, 0.14]
        if tint:
            m["tint"] = tint
        return m

    def _crop_mat(self, assets: AssetDiscoverySpec, crop_key: str,
                  tint: list[float] | None = None, glossiness: float = 0.22,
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
        if self.theme_id == "map_reedfield":
            surfaces = {
                "highland_top": self._crop_mat(assets, "highland_top", tint=[1.12, 1.12, 1.10], glossiness=0.22),
                "highland_forbidden": self._crop_mat(assets, "highland_forbidden", tint=[1.04, 1.04, 1.02], glossiness=0.18),
                "highland_cliff": self._crop_mat(assets, "cliff", tint=[1.10, 1.08, 1.05], glossiness=0.18, bump_scale=0.95),
                "lowland_road": self._crop_mat(assets, "lowland_road", tint=[1.08, 1.06, 1.02], glossiness=0.20),
                "lowland_floor": self._crop_mat(assets, "lowland_floor", tint=[1.02, 1.04, 1.00], glossiness=0.18),
                "outer_skirt": self._crop_mat(assets, "cliff", tint=[0.96, 0.96, 0.94], glossiness=0.16),
                "pit": self._crop_mat(assets, "cliff", tint=[0.42, 0.42, 0.40], glossiness=0.10),
            }
            atlas_mat = self._atlas_mat(assets, glossiness=0.28, metallic=0.04, tint=[1.14, 1.13, 1.10])
            tile_meshes: dict[str, Any] = {}
            if "highland_pad" in assets.exported_meshes:
                tile_meshes["highland_deployable"] = {
                    "mesh_path": "highland_pad.arkm",
                    "material": atlas_mat,
                    "xy_fit": 1.02,
                    "z_scale": 1.0,
                    "z_offset": -0.004,
                    "fit_to_tile_height": True,
                    "keep_base_plateau": True,
                    "cast_shadows": True,
                }
            mud_variants = [
                self._crop_mat(assets, f"mud_var_{i}", tint=[1.08, 1.08, 1.04], glossiness=0.20)
                for i in range(4)
            ]
            tile_key_styles: dict[str, Any] = {
                "tile_road": {"surface_variants": mud_variants},
                "tile_reed": {"surface": self._crop_mat(assets, "mud_var_3", tint=[1.04, 1.06, 1.00], glossiness=0.18)},
                "tile_reedf": {"surface": self._crop_mat(assets, "mud_var_3", tint=[1.04, 1.06, 1.00], glossiness=0.18)},
                "tile_reedw": {"surface": self._crop_mat(assets, "mud_var_3", tint=[1.04, 1.06, 1.00], glossiness=0.18)},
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
                skirt_depth=0.68,
                contact_ao_enabled=True,
                contact_ao_strength=0.40,
                grid_lines_enabled=False,
                grid_line_alpha=0.0,
            )

        # Cropland (HS-8): bright concrete walkways + weathered bunds + dark muddy paddy beds under water
        surfaces = {
            "highland_top": self._crop_mat(assets, "highland_top", tint=[1.16, 1.15, 1.12], glossiness=0.28),
            "highland_forbidden": self._crop_mat(assets, "highland_forbidden", tint=[1.12, 1.12, 1.10], glossiness=0.22),
            "highland_cliff": self._crop_mat(assets, "cliff", tint=[1.10, 1.08, 1.04], glossiness=0.22, bump_scale=0.95),
            "lowland_road": self._crop_mat(assets, "lowland_road", tint=[1.04, 1.02, 0.98], glossiness=0.20),
            "lowland_floor": self._crop_mat(assets, "lowland_floor", tint=[1.02, 1.00, 0.96], glossiness=0.18),
            "outer_skirt": self._crop_mat(assets, "cliff", tint=[0.98, 0.98, 0.96], glossiness=0.18),
            "pit": self._crop_mat(assets, "highland_forbidden", tint=[0.50, 0.50, 0.48], glossiness=0.12),
        }
        atlas_mat = self._atlas_mat(assets, glossiness=0.30, metallic=0.05, tint=[1.15, 1.14, 1.10])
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
        paddy_variants = [
            self._crop_mat(assets, f"paddy_var_{i}", tint=[1.04, 1.02, 0.96], glossiness=0.20)
            for i in range(4)
        ]
        tile_key_styles = {
            "tile_road": {"surface_variants": paddy_variants},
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
            skirt_depth=0.65,
            contact_ao_enabled=True,
            contact_ao_strength=0.36,
            grid_lines_enabled=False,
            grid_line_alpha=0.0,
        )

    def build_liquids_and_mirrors(self, assets: AssetDiscoverySpec, pal: VariantAndPaletteSpec) -> LiquidAndMirrorSpec:
        if self.theme_id == "map_reedfield":
            return LiquidAndMirrorSpec(
                enable_water_system=True,
                water_surface_z=0.12,
                water_basin_depth=0.50,
                water_profile_hint="WE_Static",
            )
        return LiquidAndMirrorSpec(
            enable_water_system=True,
            water_surface_z=-0.025,
            water_basin_depth=0.45,
            water_profile_hint="WE_cropland",
        )

    def build_atmosphere_and_lighting(self, pal: VariantAndPaletteSpec) -> AtmosphereAndLightingSpec:
        if pal.variant == "night":
            return AtmosphereAndLightingSpec(
                lighting_mode="scene_native",
                shadow_strength=0.56,
                albedo_gain=0.94,
                cliff_bottom_shade=0.56,
                ambient_sky=[0.30, 0.38, 0.54],
                ambient_equator=[0.24, 0.30, 0.42],
                ambient_ground=[0.16, 0.20, 0.28],
                ae_profile_hint="AE_Cropland_Night",
            )
        if self.theme_id == "map_reedfield":
            # Bright silver-overcast Trilight ambient (strong equator lights -Y reed normals & Tara stone!)
            return AtmosphereAndLightingSpec(
                lighting_mode="scene_native",
                shadow_strength=0.46,
                albedo_gain=1.12,
                cliff_bottom_shade=0.68,
                forbidden_shade=0.90,
                floor_shade=0.92,
                ambient_sky=[0.74, 0.76, 0.74],
                ambient_equator=[0.64, 0.65, 0.62],
                ambient_ground=[0.42, 0.43, 0.40],
                ae_profile_hint="AE_ReedField",
            )
        return AtmosphereAndLightingSpec(
            lighting_mode="scene_native",
            shadow_strength=0.48,
            albedo_gain=1.10,
            cliff_bottom_shade=0.72,
            forbidden_shade=0.92,
            floor_shade=0.94,
            ambient_sky=[0.72, 0.75, 0.78],
            ambient_equator=[0.58, 0.60, 0.62],
            ambient_ground=[0.38, 0.40, 0.42],
            ae_profile_hint="AE_Cropland",
        )

    def build_architecture_grammar(self, assets: AssetDiscoverySpec, pal: VariantAndPaletteSpec) -> ArchitectureGrammar:
        atlas_mat = self._atlas_mat(assets, glossiness=0.28, metallic=0.04, bump_scale=0.85, tint=[1.14, 1.13, 1.10])

        if self.theme_id == "map_reedfield":
            edge_trims: list[dict[str, Any]] = []
            if "brick_wall_n" in assets.exported_meshes:
                edge_trims.append({
                    "name": "reedfield_north_ruin_wall",
                    "match": "arena_outer",
                    "align": "base_at_lowland",
                    "mesh_path": "brick_wall_n.arkm",
                    "material": atlas_mat,
                    "sides": ["N"],
                    "length_fit": 1.02,
                    "thickness_scale": 1.1,
                    "z_scale": 0.85,
                    "outward_offset": 0.52,
                    "z_offset": 0.0,
                    "cast_shadows": True,
                    "receive_shadows": True,
                })
            if "pier_1x" in assets.exported_meshes:
                edge_trims.append({
                    "name": "reedfield_south_wooden_pier",
                    "match": "arena_outer",
                    "align": "top_below_surface",
                    "mesh_path": "pier_1x.arkm",
                    "material": atlas_mat,
                    "sides": ["S"],
                    "length_fit": 1.0,
                    "thickness_scale": 0.95,
                    "z_scale": 0.95,
                    "outward_offset": 0.88,
                    "z_offset": -0.02,
                    "cast_shadows": True,
                    "receive_shadows": True,
                })

            backdrop_ring: list[dict[str, Any]] = []
            if "ruin_east_fused" in assets.exported_meshes:
                backdrop_ring.append({
                    "name": "reedfield_east_ruins",
                    "mesh_path": "ruin_east_fused.arkm",
                    "material": atlas_mat,
                    "align": "base_on_surface",
                    "sides": ["E"],
                    "distance": 2.1,
                    "spacing": 8.0,
                    "z_level": 0.15,
                    "z_jitter": 0.0,
                    "face_inward": False,
                    "yaw_offset_deg": 0.0,
                    "scale": [0.90, 0.90, 0.90],
                    "cast_shadows": False,
                    "receive_shadows": True,
                })
            if "ruin_west_fused" in assets.exported_meshes:
                backdrop_ring.append({
                    "name": "reedfield_west_ruins",
                    "mesh_path": "ruin_west_fused.arkm",
                    "material": atlas_mat,
                    "align": "base_on_surface",
                    "sides": ["W"],
                    "distance": 2.1,
                    "spacing": 8.0,
                    "z_level": 0.20,
                    "z_jitter": 0.0,
                    "face_inward": False,
                    "yaw_offset_deg": 0.0,
                    "scale": [0.90, 0.90, 0.90],
                    "cast_shadows": False,
                    "receive_shadows": True,
                })
            if "boat_3d" in assets.exported_meshes:
                backdrop_ring.append({
                    "name": "reedfield_boats_and_ruins",
                    "mesh_variants": [
                        f"{k}.arkm"
                        for k in ("boat_3d", "ruin_prop_a", "ruin_prop_b")
                        if k in assets.exported_meshes
                    ],
                    "material": atlas_mat,
                    "align": "base_on_surface",
                    "sides": ["S", "N"],
                    "distance": 2.6,
                    "spacing": 4.2,
                    "z_level": 0.45,
                    "z_jitter": 0.15,
                    "face_inward": True,
                    "scale": [0.95, 0.95, 0.95],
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
                    "StandardRealtimeShadowAndWaving (3D wind-swaying reeds with lightmap-reset & bounce lift)",
                ],
                fallback_strategy="preserves host 3D waving reeds on unchanged grids; uses exported reed_clump_3d.arkm on custom grids",
            )

        # HS-8 Cropland edge trims + fused Yanese agricultural buildings & overhanging trees
        edge_trims = []
        if "pillar_post" in assets.exported_meshes:
            edge_trims.append({
                "name": "cropland_embankment_curbs",
                "match": "highland_drop",
                "align": "base_at_lowland",
                "mesh_path": "pillar_post.arkm",
                "material": atlas_mat,
                "length_fit": 0.0,
                "thickness_scale": 0.85,
                "z_scale": 0.85,
                "outward_offset": 0.50,
                "z_offset": 0.0,
                "cast_shadows": True,
                "receive_shadows": True,
            })

        backdrop_ring = []
        if "bldg_north_fused" in assets.exported_meshes:
            north_variants = ["bldg_north_fused.arkm"]
            if "bldg_nw_trunk" in assets.exported_meshes:
                north_variants.append("bldg_nw_trunk.arkm")
            backdrop_ring.append({
                "name": "cropland_north_farmhouses",
                "mesh_variants": north_variants,
                "material": atlas_mat,
                "align": "base_on_surface",
                "sides": ["N"],
                "distance": 1.6,
                "spacing": 4.8,
                "z_level": 0.12,
                "z_jitter": 0.05,
                "face_inward": False,
                "yaw_offset_deg": 0.0,
                "scale": [0.92, 0.92, 0.92],
                "cast_shadows": False,
                "receive_shadows": True,
            })
        if "tree_canopy_fade" in assets.exported_meshes and "transparent_albedo" in assets.atlas_textures:
            backdrop_ring.append({
                "name": "cropland_north_tree_canopy",
                "mesh_path": "tree_canopy_fade.arkm",
                "material": self._atlas_mat(
                    assets, blend_mode="transparent", alpha=0.95, glossiness=0.14,
                    tint=[1.12, 1.14, 1.08], albedo_key="transparent_albedo",
                ),
                "align": "base_on_surface",
                "sides": ["N"],
                "distance": 1.1,
                "spacing": 6.5,
                "z_level": -0.55,
                "z_jitter": 0.10,
                "face_inward": False,
                "yaw_offset_deg": 0.0,
                "scale": [0.95, 0.95, 0.95],
                "cast_shadows": False,
                "receive_shadows": True,
            })
        if "bldg_east_village" in assets.exported_meshes:
            backdrop_ring.append({
                "name": "cropland_east_agricultural_buildings",
                "mesh_variants": [
                    f"{k}.arkm"
                    for k in ("prop_machine", "bldg_north_fused")
                    if k in assets.exported_meshes
                ],
                "material": atlas_mat,
                "align": "base_on_surface",
                "sides": ["E"],
                "distance": 1.6,
                "spacing": 4.5,
                "z_level": 0.12,
                "z_jitter": 0.10,
                "face_inward": False,
                "yaw_offset_deg": 0.0,
                "scale": [0.85, 0.85, 0.85],
                "cast_shadows": False,
                "receive_shadows": True,
            })

        return ArchitectureGrammar(
            void_policy="explicit",
            edge_trims=edge_trims,
            backdrop_ring=backdrop_ring,
            preserve_backdrop=True,
            preserve_animated_props=True,
            enable_special_surfaces=True,
            enable_env_lighting_bridge=True,
            host_requirements=[
                "HGSceneWaterEffect + ReflectHighlightWater (layer=4, sortingLayerID=-327233145, sortingOrder=-1)",
                "HighlightCamera + HighlightPolluteTile (blight tile staining)",
            ],
            fallback_strategy="degrades cleanly to StylizedWater when ReflectHighlightWater/HighlightPolluteTile absent",
        )
