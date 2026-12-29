"""Flagship Tier B Family Adapter: Laterano (`map_latelan`, `map_latelanstreet`, `map_latelanfuneral`).

Demonstrates theme-specific offline operations that belong strictly in a ThemeAdapter
(never hardcoded in C++):
  1. Multi-object scene-space mesh fusion (`export_fused_arkm`) solving all 5 split
     Laterano outer facade assemblies (`bbig18+bbig17+bbuilding13+button22`,
     `bbig20+button24+bbuilding12`, `building65+bbig19`, `building70+plat41`,
     `building59+plat36`).
  2. Orientation-safe placement of artist-culled outer buildings (`building69` east
     cathedral at `yaw=0°`, `z_level=-6.2`; `building70` west at `yaw=0°`; `building59`
     north at `yaw=0°`; `under_supports` with `random_yaw=False`).
  3. Bright sunlit-marble Trilight `RenderSettings` ambient compensating for
     `FORWARDBASE`-only `Torappu/Scene/StandardBloom` shaders on vertical facades.
  4. Full multi-variant stone roads, sculpted 3D highland pads, transparent glass
     bridges, stone balustrades + corner posts, glass railings, under-bridge braces,
     and decals.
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
    extract_theme_pbr_bundle,
)
import export_map_assets as ema


LATERANO_UV_CROPS: dict[str, tuple[float, float, float, float]] = {
    "highland_top": (0.004, 0.878, 0.122, 0.996),
    "lowland_road": (0.504, 0.878, 0.619, 0.992),
    "cliff": (0.506, 0.008, 0.768, 0.268),
    "road_var_0": (0.504, 0.878, 0.620, 0.994),
    "road_var_1": (0.629, 0.878, 0.745, 0.994),
    "road_var_2": (0.754, 0.878, 0.870, 0.994),
    "road_var_3": (0.254, 0.878, 0.370, 0.994),
    "road_var_4": (0.129, 0.878, 0.245, 0.994),
    "gold_tile": (0.129, 0.754, 0.246, 0.871),
    "glass_tile": (0.254, 0.754, 0.371, 0.871),
}

# Exact GA-2 composite outer facade & under-arena pier assemblies verified from level_act16side_02.ab
LATERANO_FUSED_MESHES: dict[str, list[str]] = {
    # Sculpted tile pads & trims (single meshes)
    "highland_pad": ["S_playground_highG74"],
    "low_road_0": ["S_playground_lowg194"],
    "low_road_1": ["S_playground_lowg195"],
    "low_road_2": ["S_playground_lowg196"],
    "low_road_3": ["S_playground_lowg197"],
    "low_glass": ["S_playground_lowglass77"],
    "low_gold_grille": ["S_playground_lowg206"],
    "balustrade_1x": ["S_outworld_langan431"],
    "balustrade_post": ["S_outworld_langan229"],
    "glass_rail_1x": ["S_outworld_langang38"],
    "bridge_brace": ["S_outworld_brace28"],
    "low_curb": ["S_outworld_LowW9"],
    "tree_canopy": ["S_outworld_tree16"],
    # FUSED solid under-arena colonnade piers (fixes naked 3-rib hollow silhouettes!)
    "under_pillar_b_fused": [
        "S_outworld_bbig20",
        "S_outworld_button24",
        "S_outworld_bbuilding12",
    ],
    "under_pier_fused": [
        "S_outworld_building65",
        "S_outworld_bbig19",
    ],
    "under_pillar_a_fused": [
        "S_outworld_bbig18",
        "S_outworld_bbig17",
        "S_outworld_bbuilding13",
        "S_outworld_button22",
    ],
    # FUSED outer cathedral facades + foundation plinths!
    "bldg_west_fused": [
        "S_outworld_building70",
        "S_outworld_plat41",
    ],
    "bldg_west_lower": [
        "S_outworld_building66",
    ],
    "bldg_north_fused": [
        "S_outworld_building59",
        "S_outworld_plat36",
    ],
    "bldg_east_tower": [
        "S_outworld_building69",
    ],
}


class LateranoAdapter(BaseThemeAdapter):
    adapter_name = "laterano"
    tier = "Tier B"
    supported_themes = ("map_latelan", "map_latelanstreet", "map_latelanfuneral")

    def __init__(self, theme_id: str = "map_latelan", **kwargs: Any) -> None:
        super().__init__(theme_id, **kwargs)
        self.scene_rel = "scenes/activities/act16side/level_act16side_02/level_act16side_02.ab"

    def resolve_variant_and_palette(self, variant: str) -> VariantAndPaletteSpec:
        mt_key = "LATELANFUNERAL" if "funeral" in self.theme_id else "LATELANSTREET"
        mt = self.map_themes.get(mt_key, {})
        avail = ["sunlit", "dusk"]
        v = variant if variant in avail else "sunlit"
        return VariantAndPaletteSpec(
            variant=v,
            available_variants=avail,
            map_theme_id=mt.get("themeId", mt_key),
            unit_color=mt.get("unitColor", "#ffffff"),
            buildable_color=mt.get("buildableColor", "#ffff37"),
            emission_color=mt.get("emissionColor", ""),
            trap_tint_color=mt.get("trapTintColor", ""),
            theme_type=mt.get("themeType", ""),
        )

    def discover_assets(self, out_dir: Path, variant: str) -> AssetDiscoverySpec:
        # Always pull the rich marble atlas from map_latelan (or self.theme_dir if present)
        src_dir = self.theme_dir if self.theme_dir.is_dir() else (self.ab_root / "arts/maps/map_latelan")
        tex = extract_theme_pbr_bundle(src_dir, out_dir, material_filter="latelan", prefix="atlas")
        if not tex:
            tex = extract_theme_pbr_bundle(self.ab_root / "arts/maps/map_latelan", out_dir, material_filter="latelan", prefix="atlas")

        # Crop seamless tileable PBR swatches from atlas_albedo / normal / metallic / emission
        crops: dict[str, str] = dict(tex)
        for role in ("albedo", "normal", "metallic", "emission"):
            if role not in tex:
                continue
            img = Image.open(out_dir / tex[role])
            for cname, uv_box in LATERANO_UV_CROPS.items():
                out_name = f"{cname}_{role}.png"
                ema._crop_uv_rect(img, uv_box, inset_px=2, out_size=256).save(out_dir / out_name)
                crops[f"{cname}_{role}"] = out_name

        # Fuse all split scene objects into watertight .arkm meshes!
        scene_ab = self.ab_root / self.scene_rel
        exported_meshes: dict[str, dict[str, Any]] = {}
        warnings: list[str] = []
        if scene_ab.is_file():
            idx = SceneMeshIndex(scene_ab)
            for out_stem, src_names in LATERANO_FUSED_MESHES.items():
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
            ab_layout=self.catalog_entry.get("layout", ["background_mesh", "mesh", "res"]),
            primary_material="MT_Latelan",
            atlas_textures=crops,
            exported_meshes=exported_meshes,
            audit_warnings=warnings,
        )

    def _atlas_mat(self, assets: AssetDiscoverySpec, blend_mode: str = "opaque",
                   alpha: float = 1.0, glossiness: float = 0.65, metallic: float = 0.02,
                   bump_scale: float = 0.95, tint: list[float] | None = None,
                   emission_color: list[float] | None = None) -> dict[str, Any]:
        t = assets.atlas_textures
        m: dict[str, Any] = {
            "texture_path": t.get("albedo", "atlas_albedo.png"),
            "blend_mode": blend_mode,
            "alpha": alpha,
            "glossiness": glossiness,
            "metallic": metallic,
            "bump_scale": bump_scale,
        }
        if "normal" in t:
            m["normal_path"] = t["normal"]
        if "metallic" in t:
            m["metallic_path"] = t["metallic"]
        if "emission" in t:
            m["emission_path"] = t["emission"]
            m["emission_color"] = emission_color if emission_color is not None else [0.30, 0.30, 0.30]
        if tint:
            m["tint"] = tint
        return m

    def _crop_mat(self, assets: AssetDiscoverySpec, crop_key: str,
                  tint: list[float] | None = None, glossiness: float = 0.60,
                  metallic: float = 0.02, bump_scale: float = 0.90) -> dict[str, Any]:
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
        surfaces = {
            "highland_top": self._crop_mat(assets, "highland_top", tint=[1.04, 1.04, 1.06], glossiness=0.65),
            "highland_forbidden": self._crop_mat(assets, "highland_top", tint=[0.96, 0.97, 1.00], glossiness=0.55),
            "highland_cliff": self._crop_mat(assets, "cliff", tint=[1.16, 1.18, 1.24], glossiness=0.22, bump_scale=0.95),
            "lowland_road": self._crop_mat(assets, "lowland_road", tint=[1.04, 1.05, 1.08], glossiness=0.65),
            "lowland_floor": self._crop_mat(assets, "road_var_4", tint=[0.96, 0.97, 1.00], glossiness=0.55),
            "outer_skirt": self._crop_mat(assets, "cliff", tint=[1.10, 1.13, 1.20], glossiness=0.18),
            "pit": self._crop_mat(assets, "cliff", tint=[0.46, 0.50, 0.58], glossiness=0.12),
        }

        atlas_pad_mat = self._atlas_mat(assets, glossiness=0.70, metallic=0.02, tint=[1.05, 1.05, 1.06])
        tile_meshes: dict[str, Any] = {}
        if "highland_pad" in assets.exported_meshes:
            tile_meshes["highland_deployable"] = {
                "mesh_path": "highland_pad.arkm",
                "material": atlas_pad_mat,
                "xy_fit": 1.0,
                "z_scale": 1.0,
                "z_offset": -0.002,
                "fit_to_tile_height": True,
                "keep_base_plateau": True,
                "cast_shadows": True,
            }

        road_mesh_variants = [
            {
                "mesh_path": f"low_road_{i}.arkm",
                "material": atlas_pad_mat,
                "xy_fit": 1.0,
                "z_scale": 1.0,
                "z_offset": 0.0,
                "cast_shadows": False,
            }
            for i in range(4)
            if f"low_road_{i}" in assets.exported_meshes
        ]
        road_surface_variants = [
            self._crop_mat(assets, f"road_var_{i}", tint=[1.03, 1.04, 1.07], glossiness=0.62)
            for i in range(5)
        ]
        tile_key_styles: dict[str, Any] = {
            "tile_road": (
                {"mesh_variants": road_mesh_variants}
                if road_mesh_variants
                else {"surface_variants": road_surface_variants}
            ),
            "tile_floor": {
                "surface": self._crop_mat(assets, "road_var_4", tint=[0.96, 0.97, 1.00], glossiness=0.55),
            },
            "tile_grass": {
                "surface": self._crop_mat(assets, "gold_tile", tint=[1.08, 1.04, 0.94], glossiness=0.45, metallic=0.25),
            },
        }
        if "low_glass" in assets.exported_meshes:
            tile_key_styles["tile_passable_wall"] = {
                "mesh": {
                    "mesh_path": "low_glass.arkm",
                    "material": self._atlas_mat(assets, blend_mode="transparent", alpha=0.62, glossiness=0.65, metallic=0.15),
                    "xy_fit": 0.98,
                    "z_scale": 1.0,
                    "cast_shadows": False,
                },
                "hide_base_surface": True,
                "skip_outer_skirt": True,
            }

        return SurfaceCatalogSpec(
            surfaces=surfaces,
            tile_meshes=tile_meshes,
            tile_key_styles=tile_key_styles,
            top_uv_scale=1.0,
            cliff_uv_scale=1.0,
            merge_highlands=True,
            bevel_width=0.075,
            bevel_drop=0.045,
            skirt_depth=0.68,
            contact_ao_enabled=True,
            contact_ao_strength=0.40,
            grid_lines_enabled=False,
            grid_line_alpha=0.0,
        )

    def build_liquids_and_mirrors(self, assets: AssetDiscoverySpec, pal: VariantAndPaletteSpec) -> LiquidAndMirrorSpec:
        return LiquidAndMirrorSpec(enable_water_system=True)

    def build_atmosphere_and_lighting(self, pal: VariantAndPaletteSpec) -> AtmosphereAndLightingSpec:
        # Sunlit Laterano ivory marble: crisp ivory key light + bright sky-cool Trilight ambient
        # compensating for FORWARDBASE-only Torappu/Scene/StandardBloom vertical facades!
        if pal.variant == "dusk":
            return AtmosphereAndLightingSpec(
                lighting_mode="custom",
                key_light={
                    "euler_deg": [20.0, -32.0, 0.0],
                    "color": [1.00, 0.84, 0.72],
                    "intensity": 1.24,
                    "cast_shadows": True,
                    "shadow_strength": 0.56,
                },
                shadow_strength=0.56,
                albedo_gain=1.02,
                cliff_bottom_shade=0.65,
                ambient_sky=[0.74, 0.62, 0.56],
                ambient_equator=[0.56, 0.48, 0.46],
                ambient_ground=[0.32, 0.28, 0.30],
                ae_profile_hint="AE_Latelan_Dusk",
            )
        return AtmosphereAndLightingSpec(
            lighting_mode="custom",
            key_light={
                "euler_deg": [22.0, -30.0, 0.0],
                "color": [1.00, 0.97, 0.92],
                "intensity": 1.32,
                "cast_shadows": True,
                "shadow_strength": 0.50,
            },
            shadow_strength=0.50,
            albedo_gain=1.08,
            cliff_bottom_shade=0.78,
            forbidden_shade=0.94,
            floor_shade=0.96,
            ambient_sky=[0.74, 0.80, 0.90],
            ambient_equator=[0.62, 0.65, 0.70],
            ambient_ground=[0.44, 0.46, 0.52],
            ae_profile_hint="AE_Latelan",
            pp_profile_hint="PP_Latelan",
        )

    def build_architecture_grammar(self, assets: AssetDiscoverySpec, pal: VariantAndPaletteSpec) -> ArchitectureGrammar:
        atlas_mat = self._atlas_mat(assets, glossiness=0.65, metallic=0.02, bump_scale=0.90, tint=[1.04, 1.05, 1.07])
        edge_trims: list[dict[str, Any]] = []
        if "balustrade_1x" in assets.exported_meshes:
            et: dict[str, Any] = {
                "name": "laterano_balustrade",
                "match": "arena_outer",
                "align": "base_at_lowland",
                "mesh_path": "balustrade_1x.arkm",
                "material": atlas_mat,
                "length_fit": 1.0,
                "thickness_scale": 1.0,
                "z_scale": 1.0,
                "outward_offset": 0.48,
                "z_offset": 0.0,
                "cast_shadows": True,
                "receive_shadows": True,
            }
            if "balustrade_post" in assets.exported_meshes:
                et["corner_mesh_path"] = "balustrade_post.arkm"
                et["corner_scale"] = 1.0
            edge_trims.append(et)

        if "glass_rail_1x" in assets.exported_meshes:
            edge_trims.append({
                "name": "laterano_glass_rail",
                "match": "transparent_outer",
                "align": "base_on_surface",
                "mesh_path": "glass_rail_1x.arkm",
                "material": atlas_mat,
                "length_fit": 1.0,
                "outward_offset": 0.48,
                "z_offset": 0.0,
                "cast_shadows": False,
                "receive_shadows": True,
            })

        if "bridge_brace" in assets.exported_meshes:
            edge_trims.append({
                "name": "laterano_under_brace",
                "match": "transparent_outer",  # Only under transparent glass bridges (NEVER whole marble cliff!)
                "align": "top_below_surface",
                "mesh_path": "bridge_brace.arkm",
                "material": atlas_mat,
                "length_fit": 1.0,
                "outward_offset": 0.48,
                "z_offset": 0.02,
                "cast_shadows": False,
                "receive_shadows": True,
            })

        # Fused watertight 4-sided solid piers anchored under highland deck (never protruding past south cliff!)
        under_supports: list[dict[str, Any]] = []
        fused_piers = [
            f"{k}.arkm"
            for k in ("under_pillar_b_fused", "under_pier_fused")
            if k in assets.exported_meshes
        ]
        if fused_piers:
            under_supports.append({
                "name": "laterano_fused_piers",
                "mesh_variants": fused_piers,
                "material": atlas_mat,
                "stride_x": 3,
                "stride_y": 3,
                "z_offset": 0.08,
                "scale": [0.88, 0.88, 0.95],
                "only_highland": True,
                "random_yaw": False,
                "yaw_deg": 0.0,
                "cast_shadows": False,
                "receive_shadows": True,
            })

        # Orientation-safe fused outer cathedral skyline (ZERO exposed artist-culled backs!)
        backdrop_ring: list[dict[str, Any]] = []
        if "bldg_west_fused" in assets.exported_meshes:
            west_variants = ["bldg_west_fused.arkm"]
            if "bldg_west_lower" in assets.exported_meshes:
                west_variants.append("bldg_west_lower.arkm")
            backdrop_ring.append({
                "name": "laterano_west_facades",
                "mesh_variants": west_variants,
                "material": atlas_mat,
                "align": "top_below_surface",
                "sides": ["W"],
                "distance": 3.0,
                "spacing": 4.2,
                "z_level": -1.4,
                "z_jitter": 0.25,
                "face_inward": False,  # building70 & building66 are ALREADY authored facing +X at yaw=0°!
                "yaw_offset_deg": 0.0,
                "scale": [0.95, 0.95, 0.95],
                "cast_shadows": False,
                "receive_shadows": True,
            })
        if "bldg_north_fused" in assets.exported_meshes:
            backdrop_ring.append({
                "name": "laterano_north_facades",
                "mesh_path": "bldg_north_fused.arkm",
                "material": atlas_mat,
                "align": "top_below_surface",
                "sides": ["N"],
                "distance": 2.9,
                "spacing": 4.6,
                "z_level": -1.6,
                "z_jitter": 0.25,
                "face_inward": False,  # building59 is ALREADY authored facing -Y at yaw=0°!
                "yaw_offset_deg": 0.0,
                "scale": [0.95, 0.95, 0.95],
                "cast_shadows": False,
                "receive_shadows": True,
            })
        if "bldg_east_tower" in assets.exported_meshes:
            backdrop_ring.append({
                "name": "laterano_east_cathedral",
                "mesh_path": "bldg_east_tower.arkm",
                "material": atlas_mat,
                "align": "top_below_surface",
                "sides": ["E"],
                "distance": 3.2,
                "spacing": 5.0,
                "z_level": -6.2,  # Keeps full cathedral facade framing the arena, not a sunken spire tip!
                "z_jitter": 0.20,
                "face_inward": False,  # Keeps closed -X / -Y sides toward camera; hides culled +X/+Y backs!
                "yaw_offset_deg": 0.0,
                "scale": [0.95, 0.95, 0.95],
                "cast_shadows": False,
                "receive_shadows": True,
            })
        if "tree_canopy" in assets.exported_meshes:
            backdrop_ring.append({
                "name": "laterano_garden_trees",
                "mesh_path": "tree_canopy.arkm",
                "material": self._atlas_mat(
                    assets, blend_mode="cutout", alpha=1.0, glossiness=0.14,
                    tint=[1.06, 1.08, 1.02], emission_color=[0.0, 0.0, 0.0],
                ),
                "align": "top_below_surface",
                "sides": ["S", "N"],
                "distance": 3.8,
                "spacing": 5.2,
                "z_level": 1.6,
                "z_jitter": 0.35,
                "face_inward": True,
                "scale": [1.0, 1.0, 1.0],
                "cast_shadows": False,
                "receive_shadows": True,
            })

        return ArchitectureGrammar(
            void_policy="auto_outer_forbidden",
            edge_trims=edge_trims,
            under_supports=under_supports,
            backdrop_ring=backdrop_ring,
            preserve_backdrop=True,
            preserve_animated_props=True,
            host_requirements=["Torappu/Scene/StandardBloom (or Standard fallback)"],
            fallback_strategy="falls back to Standard shader with explicit Trilight ambient",
        )
