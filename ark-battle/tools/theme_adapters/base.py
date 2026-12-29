"""Base contracts, offline multi-mesh fusion, backface auditor, and asset helpers
for Arknights 2.8.01 Theme Adapters.

Design principle:
  - Offline ThemeAdapters are ALLOWED to perform theme-specific asset fusion,
    shader-family classification, variant switching, and architectural grammar authoring.
  - The C++20 `custom_map/` engine stays 100% theme-agnostic, consuming only the
    portable `map_config.json` + exported PNG/.arkm files inside `theme_pack/`.
"""
from __future__ import annotations

import json
import math
import re
import sys
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image
import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler

TOOLS_DIR = Path(__file__).resolve().parents[1]
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import export_map_assets as ema  # noqa: E402

ARK_BATTLE_ROOT = TOOLS_DIR.parent
REPO_ROOT = ARK_BATTLE_ROOT.parent
if str(ARK_BATTLE_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))

from arkstudio.core.runtime_paths import (  # noqa: E402
    default_client_ab_root,
    default_client_data_dir,
    resolve_client_data_file,
)

DEFAULT_AB_ROOT = default_client_ab_root("Windows")
DEFAULT_STAGE_TABLE = (
    resolve_client_data_file("stage_table.json") or (default_client_data_dir() / "stage_table.json")
)
CATALOG_PATH = Path(__file__).resolve().parent / "theme_catalog.json"


def sanitize_hex_color(val: Any) -> str:
    """Normalize vanilla stage_table.json MapThemes hex strings (trims whitespace & adds `#`)."""
    if not isinstance(val, str):
        return ""
    s = val.strip()
    if not s:
        return ""
    if re.fullmatch(r"[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", s):
        return "#" + s.lower()
    if re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", s):
        return s.lower()
    return s


def hex_to_rgb01(hex_str: str, default: tuple[float, float, float] = (1.0, 1.0, 1.0)) -> list[float]:
    s = sanitize_hex_color(hex_str).lstrip("#")
    if len(s) < 6:
        return list(default)
    try:
        r = int(s[0:2], 16) / 255.0
        g = int(s[2:4], 16) / 255.0
        b = int(s[4:6], 16) / 255.0
        return [round(r, 4), round(g, 4), round(b, 4)]
    except ValueError:
        return list(default)


# ---------------------------------------------------------------------------
# Six Orthogonal Theme Adapter Data Contracts
# ---------------------------------------------------------------------------

@dataclass
class AssetDiscoverySpec:
    theme_id: str
    scene_rel_path: str
    ab_layout: list[str] = field(default_factory=list)
    primary_material: str = ""
    atlas_textures: dict[str, str] = field(default_factory=dict)  # role -> exported relative filename
    exported_meshes: dict[str, dict[str, Any]] = field(default_factory=dict)
    audit_warnings: list[str] = field(default_factory=list)


@dataclass
class VariantAndPaletteSpec:
    variant: str = "default"
    available_variants: list[str] = field(default_factory=lambda: ["default"])
    map_theme_id: str = ""
    unit_color: str = "#ffffff"
    buildable_color: str = ""
    emission_color: str = ""
    highland_emission_color: str = ""
    trap_tint_color: str = ""
    theme_type: str = ""


@dataclass
class SurfaceCatalogSpec:
    surfaces: dict[str, dict[str, Any]] = field(default_factory=dict)
    tile_meshes: dict[str, dict[str, Any]] = field(default_factory=dict)
    tile_key_styles: dict[str, dict[str, Any]] = field(default_factory=dict)
    decals: list[dict[str, Any]] = field(default_factory=list)
    top_uv_scale: float = 0.5
    cliff_uv_scale: float = 0.5
    merge_highlands: bool = True
    bevel_width: float = 0.085
    bevel_drop: float = 0.055
    skirt_depth: float = 0.65
    contact_ao_enabled: bool = True
    contact_ao_strength: float = 0.46
    grid_lines_enabled: bool = True
    grid_line_alpha: float = 0.14


@dataclass
class LiquidAndMirrorSpec:
    enable_water_system: bool = True
    water_surface_z: float = 0.12
    water_basin_depth: float = 0.55
    water_surface: dict[str, Any] = field(default_factory=dict)
    water_basin: dict[str, Any] = field(default_factory=dict)
    water_layers: list[dict[str, Any]] = field(default_factory=list)
    water_profile_hint: str = ""


@dataclass
class AtmosphereAndLightingSpec:
    lighting_mode: str = "scene_native"
    key_light: dict[str, Any] | None = None
    shadow_strength: float = 0.54
    albedo_gain: float = 1.0
    cliff_bottom_shade: float = 0.58
    forbidden_shade: float = 0.84
    floor_shade: float = 0.90
    ambient_sky: list[float] | None = None
    ambient_equator: list[float] | None = None
    ambient_ground: list[float] | None = None
    fog_enabled: bool | None = None
    fog_color: list[float] | None = None
    fog_density: float | None = None
    ae_profile_hint: str = ""
    pp_profile_hint: str = ""
    highland_height: float | None = None
    camera_effect: str = ""
    map_effects: list[str] = field(default_factory=list)
    camera_background_color: list[float] | None = None


@dataclass
class ArchitectureGrammar:
    void_policy: str = "auto_outer_forbidden"
    edge_trims: list[dict[str, Any]] = field(default_factory=list)
    under_supports: list[dict[str, Any]] = field(default_factory=list)
    backdrop_ring: list[dict[str, Any]] = field(default_factory=list)
    props: list[dict[str, Any]] = field(default_factory=list)
    preserve_backdrop: bool = True
    preserve_animated_props: bool = True
    enable_special_surfaces: bool = True
    enable_env_lighting_bridge: bool = True
    host_requirements: list[str] = field(default_factory=list)
    fallback_strategy: str = "graceful_degrade_to_pbr"


@dataclass
class ThemePackResult:
    theme_id: str
    adapter_name: str
    tier: str
    variant: str
    out_dir: Path
    manifest_path: Path
    config_path: Path
    map_config: dict[str, Any]
    manifest: dict[str, Any]


# ---------------------------------------------------------------------------
# Scene & Bundle Binary Inspection + Multi-Mesh Fusion Utilities
# ---------------------------------------------------------------------------

def load_catalog() -> dict[str, Any]:
    if CATALOG_PATH.exists():
        return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    return {"themes": {}, "map_themes": {}, "global_profiles": {}}


def load_sanitized_map_themes(stage_table: Path = DEFAULT_STAGE_TABLE) -> dict[str, dict[str, str]]:
    if not stage_table.exists():
        return {}
    raw = json.loads(stage_table.read_text(encoding="utf-8"))
    mt = raw.get("MapThemes") or raw.get("mapThemes") or {}
    out: dict[str, dict[str, str]] = {}
    for tid, e in mt.items():
        if not isinstance(e, dict):
            continue
        def _g(p: str, c: str) -> Any:
            return e.get(p) if e.get(p) is not None else e.get(c)
        out[tid] = {
            "themeId": str(_g("ThemeId", "themeId") or tid).strip(),
            "unitColor": sanitize_hex_color(_g("UnitColor", "unitColor")),
            "buildableColor": sanitize_hex_color(_g("BuildableColor", "buildableColor")),
            "emissionColor": sanitize_hex_color(_g("EmissionColor", "emissionColor")),
            "highlandBuildableColor": sanitize_hex_color(_g("HighlandBuildableColor", "highlandBuildableColor")),
            "highlandEmissionColor": sanitize_hex_color(_g("HighlandEmissionColor", "highlandEmissionColor")),
            "trapTintColor": sanitize_hex_color(_g("TrapTintColor", "trapTintColor")),
            "themeType": str(_g("ThemeType", "themeType") or "").strip(),
        }
    return out


class SceneMeshIndex:
    """Indexes all GameObject -> (Transform world TRS, MeshFilter, MeshRenderer submesh) in a scene AB.

    Supports both single-object extraction AND composite multi-object fusion sharing
    exact baked scene coordinates (critical for Laterano's split outer building facades!).
    """

    def __init__(self, scene_ab_path: Path) -> None:
        ema._install_lz4ak_decoder()
        self.path = scene_ab_path
        self.env = UnityPy.load(str(scene_ab_path))
        self.by_pid: dict[int, Any] = {o.path_id: o for o in self.env.objects}
        self._mesh_cache: dict[int, tuple[MeshHandler, list[list[tuple[int, int, int]]]]] = {}
        self.go_records: dict[str, list[dict[str, Any]]] = {}
        self._index_scene()

    def _get_mesh_decoded(self, mesh_pid: int) -> tuple[MeshHandler, list[list[tuple[int, int, int]]]] | None:
        if mesh_pid in self._mesh_cache:
            return self._mesh_cache[mesh_pid]
        obj = self.by_pid.get(mesh_pid)
        if not obj or obj.type.name != "Mesh":
            return None
        mesh_obj = obj.read()
        mh = MeshHandler(mesh_obj)
        mh.process()
        sub_tris = mh.get_triangles()
        self._mesh_cache[mesh_pid] = (mh, sub_tris)
        return self._mesh_cache[mesh_pid]

    def _index_scene(self) -> None:
        for obj in self.env.objects:
            if obj.type.name != "GameObject":
                continue
            raw = obj.read_typetree()
            name = raw.get("m_Name", "")
            if not name:
                continue
            mf_raw = mr_raw = tf_raw = None
            for c in raw.get("m_Component", []):
                co = self.by_pid.get(c["component"]["m_PathID"])
                if not co:
                    continue
                if co.type.name == "MeshFilter":
                    mf_raw = co.read_typetree()
                elif co.type.name == "MeshRenderer":
                    mr_raw = co.read_typetree()
                elif co.type.name == "Transform":
                    tf_raw = co.read_typetree()
            if mf_raw and mr_raw:
                mpid = int(mf_raw.get("m_Mesh", {}).get("m_PathID", 0))
                if mpid == 0:
                    continue
                sbatch = mr_raw.get("m_StaticBatchInfo", {})
                first_sub = int(sbatch.get("firstSubMesh", 0))
                sub_cnt = int(sbatch.get("subMeshCount", 0))
                self.go_records.setdefault(name, []).append({
                    "name": name,
                    "mesh_pid": mpid,
                    "first_sub": first_sub,
                    "sub_cnt": sub_cnt,
                    "tf": tf_raw,
                    "is_static_batched": sub_cnt > 0,
                })

    def extract_object_raw(self, name: str) -> tuple[
        list[tuple[float, float, float]],
        list[tuple[float, float, float]],
        list[tuple[float, float]],
        list[tuple[int, int, int]],
    ] | None:
        """Extract geometry in baked scene coordinates (WITHOUT centering XY yet) for accurate fusion."""
        recs = self.go_records.get(name)
        if not recs:
            # prefix fallback
            for k, v in self.go_records.items():
                if k.startswith(name):
                    recs = v
                    break
        if not recs:
            return None
        rec = recs[0]
        dec = self._get_mesh_decoded(rec["mesh_pid"])
        if not dec:
            return None
        mh, sub_tris = dec
        sub0 = rec["first_sub"]
        subc = rec["sub_cnt"] if rec["sub_cnt"] > 0 else len(sub_tris)
        raw_tris: list[tuple[int, int, int]] = []
        for s in range(sub0, min(sub0 + subc, len(sub_tris))):
            raw_tris.extend(sub_tris[s])
        if not raw_tris:
            return None

        # Static-batched Combined Mesh vertices are ALREADY in world space!
        # Non-batched meshes need local->world transform if positioned.
        remap: dict[int, int] = {}
        pos: list[tuple[float, float, float]] = []
        nrm: list[tuple[float, float, float]] = []
        uvs: list[tuple[float, float]] = []
        tris: list[tuple[int, int, int]] = []
        has_n = bool(mh.m_Normals)
        has_u = bool(mh.m_UV0)

        for i0, i1, i2 in raw_tris:
            tri = []
            for idx in (i0, i1, i2):
                ni = remap.get(idx)
                if ni is None:
                    ni = len(pos)
                    remap[idx] = ni
                    v = mh.m_Vertices[idx]
                    pos.append((float(v[0]), float(v[1]), float(v[2])))
                    if has_n:
                        n = mh.m_Normals[idx]
                        nrm.append((float(n[0]), float(n[1]), float(n[2])))
                    if has_u:
                        u = mh.m_UV0[idx]
                        uvs.append((float(u[0]), float(u[1])))
                tri.append(ni)
            tris.append((tri[0], tri[1], tri[2]))
        return pos, nrm, uvs, tris

    def export_fused_arkm(
        self,
        object_names: list[str],
        out_path: Path,
        center_xy: bool = True,
        keep_z_origin: bool = False,
        audit_name: str = "",
    ) -> tuple[dict[str, Any] | None, list[str]]:
        """Merge 1 or more baked scene GameObjects sharing their authentic scene-space alignment
        into a single watertight `.arkm` mesh, and run a directional face-coverage audit."""
        merged_pos: list[tuple[float, float, float]] = []
        merged_nrm: list[tuple[float, float, float]] = []
        merged_uvs: list[tuple[float, float]] = []
        merged_tris: list[tuple[int, int, int]] = []
        warnings: list[str] = []
        found_any = False

        for nm in object_names:
            part = self.extract_object_raw(nm)
            if part is None:
                warnings.append(f"fusion[{audit_name or out_path.stem}]: missing object '{nm}'")
                continue
            found_any = True
            p, n, u, t = part
            base = len(merged_pos)
            merged_pos.extend(p)
            if len(n) == len(p):
                merged_nrm.extend(n)
            else:
                merged_nrm.extend([(0.0, 0.0, -1.0)] * len(p))
            if len(u) == len(p):
                merged_uvs.extend(u)
            else:
                merged_uvs.extend([(0.0, 0.0)] * len(p))
            for i0, i1, i2 in t:
                merged_tris.append((base + i0, base + i1, base + i2))

        if not found_any or not merged_pos or not merged_tris:
            return None, warnings

        xs = [v[0] for v in merged_pos]
        ys = [v[1] for v in merged_pos]
        zs = [v[2] for v in merged_pos]
        cx = 0.5 * (min(xs) + max(xs)) if center_xy else 0.0
        cy = 0.5 * (min(ys) + max(ys)) if center_xy else 0.0
        cz = 0.0 if keep_z_origin else min(zs)  # -Z is UP, so min(zs) = top!
        if not keep_z_origin:
            cz = 0.5 * (min(zs) + max(zs))

        final_pos = [(x - cx, y - cy, z - cz) for (x, y, z) in merged_pos]

        # Directional face-area audit (flags one-sided artist-culled backs so adapters know!)
        face_area = {"+X": 0.0, "-X": 0.0, "+Y": 0.0, "-Y": 0.0, "-Z": 0.0, "+Z": 0.0}
        for i0, i1, i2 in merged_tris:
            a, b, c = final_pos[i0], final_pos[i1], final_pos[i2]
            e1 = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
            e2 = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
            nx = e1[1] * e2[2] - e1[2] * e2[1]
            ny = e1[2] * e2[0] - e1[0] * e2[2]
            nz = e1[0] * e2[1] - e1[1] * e2[0]
            area = 0.5 * math.sqrt(nx * nx + ny * ny + nz * nz)
            if area <= 1e-7:
                continue
            ax, ay, az = abs(nx), abs(ny), abs(nz)
            if ax >= ay and ax >= az:
                face_area["+X" if nx > 0 else "-X"] += area
            elif ay >= ax and ay >= az:
                face_area["+Y" if ny > 0 else "-Y"] += area
            else:
                face_area["+Z" if nz > 0 else "-Z"] += area

        max_wall = max(face_area["+X"], face_area["-X"], face_area["+Y"], face_area["-Y"], 1e-6)
        culled_sides = [s for s in ("+X", "-X", "+Y", "-Y") if face_area[s] < max_wall * 0.12]
        if culled_sides:
            warnings.append(
                f"audit[{out_path.stem}]: sparse/culled sides {culled_sides} "
                f"(areas: +X={face_area['+X']:.1f}, -X={face_area['-X']:.1f}, +Y={face_area['+Y']:.1f}, -Y={face_area['-Y']:.1f})"
            )

        info = ema._write_arkm(out_path, final_pos, merged_nrm, merged_uvs, merged_tris)
        info["merged_sources"] = object_names
        info["face_areas"] = {k: round(v, 2) for k, v in face_area.items()}
        info["culled_sides"] = culled_sides
        return info, warnings

    def auto_discover_playground_tiles(
        self,
        out_dir: Path,
        max_lowland_variants: int = 4,
    ) -> dict[str, Any]:
        """Automatically discover 1x1 sculpted playground highland & lowland tile meshes
        directly from a scene AB, export them as `.arkm`, and measure their top/cliff UV
        bounding boxes (explicitly flagging multi-island UVs that need AI/manual fine-tuning).
        """
        highland_cands: list[tuple[int, str, tuple[float, float, float], dict[str, Any]]] = []
        lowland_cands: list[tuple[int, str, tuple[float, float, float], dict[str, Any]]] = []

        def _uv_stats(pos, tris, uvs, top_mode: bool) -> dict[str, Any]:
            us: list[float] = []
            vs: list[float] = []
            for i0, i1, i2 in tris:
                a, b, c = pos[i0], pos[i1], pos[i2]
                e1 = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
                e2 = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
                nx = e1[1] * e2[2] - e1[2] * e2[1]
                ny = e1[2] * e2[0] - e1[0] * e2[2]
                nz = e1[0] * e2[1] - e1[1] * e2[0]
                ln = math.sqrt(nx * nx + ny * ny + nz * nz)
                if ln <= 1e-7:
                    continue
                nz_n = nz / ln
                # -Z is UP in Arknights battle space
                hit = (nz_n < -0.75) if top_mode else (abs(nz_n) < 0.35)
                if not hit:
                    continue
                for idx in (i0, i1, i2):
                    if idx < len(uvs):
                        u, v = uvs[idx]
                        if 0.0 <= u <= 1.0 and 0.0 <= v <= 1.0:
                            us.append(u)
                            vs.append(v)
            if len(us) < 3:
                return {"valid": False}
            u0, u1 = min(us), max(us)
            v0, v1 = min(vs), max(vs)
            du, dv = u1 - u0, v1 - v0
            clean_single_swatch = (0.04 <= du <= 0.42) and (0.04 <= dv <= 0.42)
            return {
                "valid": True,
                "uv_box": [round(u0, 4), round(v0, 4), round(u1, 4), round(v1, 4)],
                "span": [round(du, 4), round(dv, 4)],
                "clean_single_swatch": clean_single_swatch,
            }

        for name in sorted(self.go_records.keys()):
            nl = name.lower()
            if not (nl.startswith("s_playground_") or nl.startswith("s_wood_ground")):
                continue
            if any(skip in nl for skip in ("glass", "patch", "pier", "water", "shadow", "highlight")):
                continue
            part = self.extract_object_raw(name)
            if part is None:
                continue
            pos, nrm, uvs, tris = part
            if len(tris) < 2:
                continue
            xs = [p[0] for p in pos]
            ys = [p[1] for p in pos]
            zs = [p[2] for p in pos]
            sx, sy, sz = max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)
            if not (0.72 <= sx <= 1.28 and 0.72 <= sy <= 1.28):
                continue

            top_uv = _uv_stats(pos, tris, uvs, top_mode=True)
            side_uv = _uv_stats(pos, tris, uvs, top_mode=False)
            meta = {
                "size": [round(sx, 3), round(sy, 3), round(sz, 3)],
                "tris": len(tris),
                "top_uv": top_uv,
                "side_uv": side_uv,
            }
            is_high_name = ("high" in nl)
            is_low_name = any(k in nl for k in ("low", "type", "gird", "grid", "wood", "road"))
            if sz >= 0.24 or (is_high_name and sz >= 0.14):
                highland_cands.append((len(tris), name, (sx, sy, sz), meta))
            elif sz < 0.24 or is_low_name:
                lowland_cands.append((len(tris), name, (sx, sy, sz), meta))

        # Deduplicate variants by rounded top UV box so we pick genuinely distinct floor patterns
        def _pick_distinct(cands: list[tuple[int, str, tuple[float, float, float], dict[str, Any]]], limit: int):
            seen_uv: set[tuple[int, int]] = set()
            picked = []
            # Prefer clean, medium-rich sculpted tiles (not ultra-sparse 2-tri planes when sculpted exists)
            for tris_cnt, nm, dims, meta in sorted(cands, key=lambda x: (-1 if x[3]["top_uv"].get("clean_single_swatch") else 0, -x[0])):
                uv_b = meta["top_uv"].get("uv_box", [0, 0, 0, 0])
                key = (int(round(uv_b[0] * 16)), int(round(uv_b[1] * 16)))
                if key in seen_uv and len(picked) > 0:
                    continue
                seen_uv.add(key)
                picked.append((nm, meta))
                if len(picked) >= limit:
                    break
            return picked

        picked_high = _pick_distinct(highland_cands, 2)
        picked_low = _pick_distinct(lowland_cands, max_lowland_variants)

        exported: dict[str, Any] = {
            "highland_candidates_total": len(highland_cands),
            "lowland_candidates_total": len(lowland_cands),
            "highland_picked": [],
            "lowland_picked": [],
        }
        out_dir.mkdir(parents=True, exist_ok=True)
        for i, (nm, meta) in enumerate(picked_high):
            stem = "auto_highland_pad" if i == 0 else f"auto_highland_pad_{i}"
            info, _ = self.export_fused_arkm([nm], out_dir / f"{stem}.arkm", center_xy=True)
            if info:
                exported["highland_picked"].append({"stem": stem, "source": nm, **meta})
        for i, (nm, meta) in enumerate(picked_low):
            stem = f"auto_lowland_tile_{i}"
            info, _ = self.export_fused_arkm([nm], out_dir / f"{stem}.arkm", center_xy=True)
            if info:
                exported["lowland_picked"].append({"stem": stem, "source": nm, **meta})
        return exported


def force_opaque_rgba(img: Image.Image) -> Image.Image:
    """Force A=255 across all pixels (critical for BC7 atlases like TX_Sargon_D where opaque
    stone/buildings store A=0 and only 0.9% of pixels hold cutout foliage alpha!)."""
    rgba = img.convert("RGBA")
    r, g, b, _ = rgba.split()
    a = Image.new("L", rgba.size, 255)
    return Image.merge("RGBA", (r, g, b, a))


def patch_alpha_keep_rect(img: Image.Image, keep_uv_box: tuple[float, float, float, float]) -> Image.Image:
    """Keep original alpha ONLY inside Unity bottom-left UV box (u0, v0, u1, v1) and set A=255
    everywhere else — lets multi-submesh cutout+opaque assets (e.g. Sargon palms) render both
    cutout fronds and solid opaque trunks from a single texture!"""
    rgba = img.convert("RGBA")
    w, h = rgba.size
    u0, v0, u1, v1 = keep_uv_box
    x0 = max(0, min(w, int(round(u0 * w))))
    x1 = max(x0, min(w, int(round(u1 * w))))
    y0 = max(0, min(h, int(round((1.0 - v1) * h))))
    y1 = max(y0, min(h, int(round((1.0 - v0) * h))))
    r, g, b, orig_a = rgba.split()
    new_a = Image.new("L", (w, h), 255)
    if x1 > x0 and y1 > y0:
        new_a.paste(orig_a.crop((x0, y0, x1, y1)), (x0, y0))
    return Image.merge("RGBA", (r, g, b, new_a))


def extract_named_texture(
    theme_dir: Path,
    tex_name_substr: str,
    out_path: Path,
    decode_normal: bool = False,
    force_opaque: bool = False,
) -> str | None:
    """Extract a specific named Texture2D from a theme's ABs (supports multi-atlas themes)."""
    ema._install_lz4ak_decoder()
    target = tex_name_substr.lower()
    ab_files = sorted(theme_dir.rglob("*.ab"))
    ab_files.sort(key=lambda p: (0 if p.name.startswith("res") else 1, len(p.parts), p.name))
    for ab in ab_files:
        env = UnityPy.load(str(ab))
        for obj in env.objects:
            if obj.type.name != "Texture2D":
                continue
            try:
                t = obj.read()
                nm = t.m_Name or ""
                if nm.lower() == target or target in nm.lower():
                    img = t.image
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    if decode_normal:
                        ema._decode_normal_map_to_canonical_rgb(img).save(out_path)
                    elif force_opaque:
                        force_opaque_rgba(img).save(out_path)
                    else:
                        img.convert("RGBA").save(out_path)
                    return out_path.name
            except Exception:
                pass
    return None


def extract_theme_pbr_bundle(
    theme_dir: Path,
    out_dir: Path,
    material_filter: str = "",
    prefix: str = "atlas",
    force_opaque_albedo: bool = False,
) -> dict[str, str]:
    """Discover & extract primary PBR textures (D/A/N/M/E) across ALL AB layouts
    (handles `res.ab`, split `materials/*.ab`, and multi-atlas themes cleanly!)."""
    ema._install_lz4ak_decoder()
    ab_files = sorted(theme_dir.rglob("*.ab"))
    if not ab_files:
        return {}

    # Prefer res*.ab first, then materials/*.ab
    ab_files.sort(key=lambda p: (0 if p.name.startswith("res") else 1, len(p.parts), p.name))

    found_imgs: dict[str, tuple[int, str, Image.Image]] = {}
    mf_low = material_filter.lower().strip()

    for ab in ab_files:
        env = UnityPy.load(str(ab))
        for obj in env.objects:
            if obj.type.name != "Texture2D":
                continue
            try:
                t = obj.read()
                nm = t.m_Name or ""
                nl = nm.lower()
                if mf_low and mf_low not in nl:
                    continue
                if any(bad in nl for bad in ("_bg", "background", "sky", "cloud", "light", "shadow", "water", "foam", "caustic", "noise", "fog")):
                    continue
                role = None
                if nl.endswith(("_d", "_a", "_albedo")) or "_d_" in nl or "_a_" in nl:
                    role = "albedo"
                elif nl.endswith(("_n", "_normal")) or "_n_" in nl:
                    role = "normal"
                elif nl.endswith("_m") or "_m_" in nl or "metallic" in nl:
                    role = "metallic"
                elif nl.endswith("_e") or "_e_" in nl or "emiss" in nl:
                    role = "emission"
                if role is None:
                    continue
                img = t.image
                score = img.size[0] * img.size[1]
                # Prefer non-transparent / non-common / non-grass main terrain atlas
                if any(sub in nl for sub in ("transparent", "common", "plant", "tree", "grass", "sandground")):
                    score = score // 4
                prev = found_imgs.get(role)
                if prev is None or score > prev[0]:
                    found_imgs[role] = (score, nm, img)
            except Exception:
                pass

    out_dir.mkdir(parents=True, exist_ok=True)
    exported: dict[str, str] = {}
    for role, (_, orig_name, img) in found_imgs.items():
        fname = f"{prefix}_{role}.png"
        dst = out_dir / fname
        if role == "normal":
            ema._decode_normal_map_to_canonical_rgb(img).save(dst)
        elif role == "albedo" and force_opaque_albedo:
            force_opaque_rgba(img).save(dst)
        else:
            img.convert("RGBA").save(dst)
        exported[role] = fname
        exported[f"{role}_source"] = orig_name
    return exported


# ---------------------------------------------------------------------------
# BaseThemeAdapter Abstract Contract
# ---------------------------------------------------------------------------

class BaseThemeAdapter(ABC):
    adapter_name: str = "base"
    tier: str = "Tier A"
    supported_themes: tuple[str, ...] = ()

    def __init__(
        self,
        theme_id: str,
        ab_root: Path = DEFAULT_AB_ROOT,
        stage_table: Path = DEFAULT_STAGE_TABLE,
    ) -> None:
        self.theme_id = theme_id
        self.ab_root = ab_root
        self.stage_table = stage_table
        self.theme_dir = ab_root / "arts" / "maps" / theme_id
        self.catalog = load_catalog()
        self.catalog_entry: dict[str, Any] = self.catalog.get("themes", {}).get(theme_id, {})
        self.map_themes = load_sanitized_map_themes(stage_table)

    @abstractmethod
    def discover_assets(self, out_dir: Path, variant: str) -> AssetDiscoverySpec:
        ...

    @abstractmethod
    def resolve_variant_and_palette(self, variant: str) -> VariantAndPaletteSpec:
        ...

    @abstractmethod
    def build_surfaces(self, assets: AssetDiscoverySpec, pal: VariantAndPaletteSpec, out_dir: Path) -> SurfaceCatalogSpec:
        ...

    def build_liquids_and_mirrors(self, assets: AssetDiscoverySpec, pal: VariantAndPaletteSpec) -> LiquidAndMirrorSpec:
        return LiquidAndMirrorSpec()

    def build_atmosphere_and_lighting(self, pal: VariantAndPaletteSpec) -> AtmosphereAndLightingSpec:
        return AtmosphereAndLightingSpec()

    def build_architecture_grammar(self, assets: AssetDiscoverySpec, pal: VariantAndPaletteSpec) -> ArchitectureGrammar:
        return ArchitectureGrammar()

    def assemble_map_config(
        self,
        out_dir: Path,
        assets: AssetDiscoverySpec,
        pal: VariantAndPaletteSpec,
        surf: SurfaceCatalogSpec,
        liq: LiquidAndMirrorSpec,
        atmo: AtmosphereAndLightingSpec,
        arch: ArchitectureGrammar,
    ) -> dict[str, Any]:
        cfg: dict[str, Any] = {
            "enabled": True,
            "asset_root": str(out_dir.resolve()),
            "void_policy": arch.void_policy,
            "merge_highlands": surf.merge_highlands,
            "bevel_width": surf.bevel_width,
            "bevel_drop": surf.bevel_drop,
            "skirt_depth": surf.skirt_depth,
            "top_uv_scale": surf.top_uv_scale,
            "cliff_uv_scale": surf.cliff_uv_scale,
            "contact_ao_enabled": surf.contact_ao_enabled,
            "contact_ao_strength": surf.contact_ao_strength,
            "grid_lines_enabled": surf.grid_lines_enabled,
            "grid_line_alpha": surf.grid_line_alpha,
            "hide_baked_scene": True,
            "preserve_backdrop": arch.preserve_backdrop,
            "preserve_animated_props": arch.preserve_animated_props,
            "enable_native_tile_highlights": True,
            "auto_detect_dynamic_tiles": True,
            "enable_water_system": liq.enable_water_system,
            "water_surface_z": liq.water_surface_z,
            "water_basin_depth": liq.water_basin_depth,
            "enable_special_surfaces": arch.enable_special_surfaces,
            "enable_env_lighting_bridge": arch.enable_env_lighting_bridge,
            "lighting_mode": atmo.lighting_mode,
            "shadow_strength": atmo.shadow_strength,
            "albedo_gain": atmo.albedo_gain,
            "cliff_bottom_shade": atmo.cliff_bottom_shade,
            "forbidden_shade": atmo.forbidden_shade,
            "floor_shade": atmo.floor_shade,
        }

        if atmo.key_light:
            cfg["key_light"] = atmo.key_light

        if atmo.highland_height is not None:
            cfg["highland_height"] = round(float(atmo.highland_height), 4)
        if pal.emission_color:
            cfg["emission_color"] = pal.emission_color.upper()
        if pal.highland_emission_color and pal.highland_emission_color.upper() != (pal.emission_color or "").upper():
            cfg["highland_emission_color"] = pal.highland_emission_color.upper()
        if atmo.camera_effect:
            cfg["camera_effect"] = atmo.camera_effect
        if atmo.map_effects:
            cfg["map_effects"] = list(atmo.map_effects)
        if atmo.camera_background_color is not None:
            cfg["camera_background_color"] = list(atmo.camera_background_color)

        atmo_block: dict[str, Any] = {}
        if atmo.ambient_sky is not None:
            atmo_block["ambient_sky"] = atmo.ambient_sky
        if atmo.ambient_equator is not None:
            atmo_block["ambient_equator"] = atmo.ambient_equator
        if atmo.ambient_ground is not None:
            atmo_block["ambient_ground"] = atmo.ambient_ground
        if atmo.fog_enabled is not None:
            atmo_block["fog_enabled"] = atmo.fog_enabled
        if atmo.fog_color is not None:
            atmo_block["fog_color"] = atmo.fog_color
        if atmo.fog_density is not None:
            atmo_block["fog_density"] = atmo.fog_density
        if pal.map_theme_id:
            atmo_block["map_theme_id"] = pal.map_theme_id
        if atmo_block:
            cfg["atmosphere"] = atmo_block

        if surf.surfaces:
            cfg["surfaces"] = surf.surfaces
        if surf.tile_meshes:
            cfg["tile_meshes"] = surf.tile_meshes
        if surf.tile_key_styles:
            cfg["tile_key_styles"] = surf.tile_key_styles
        if surf.decals:
            cfg["decals"] = surf.decals
        if liq.water_surface:
            cfg["water_surface"] = liq.water_surface
        if liq.water_basin:
            cfg["water_basin"] = liq.water_basin
        if liq.water_layers:
            cfg["water_layers"] = liq.water_layers
        if arch.edge_trims:
            cfg["edge_trims"] = arch.edge_trims
        if arch.under_supports:
            cfg["under_supports"] = arch.under_supports
        if arch.backdrop_ring:
            cfg["backdrop_ring"] = arch.backdrop_ring
        if arch.props:
            cfg["props"] = arch.props

        return cfg

    def export_theme_pack(self, out_dir: Path, variant: str = "default") -> ThemePackResult:
        out_dir = Path(out_dir).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)

        pal = self.resolve_variant_and_palette(variant)
        assets = self.discover_assets(out_dir, pal.variant)
        surf = self.build_surfaces(assets, pal, out_dir)
        liq = self.build_liquids_and_mirrors(assets, pal)
        atmo = self.build_atmosphere_and_lighting(pal)
        arch = self.build_architecture_grammar(assets, pal)

        map_config = self.assemble_map_config(out_dir, assets, pal, surf, liq, atmo, arch)
        manifest = {
            "schema_version": 2,
            "theme_id": self.theme_id,
            "adapter": self.adapter_name,
            "tier": self.tier,
            "asset_discovery": asdict(assets),
            "variant_and_palette": asdict(pal),
            "liquid_and_mirror": asdict(liq),
            "atmosphere_and_lighting": asdict(atmo),
            "architecture_grammar_summary": {
                "edge_trims": len(arch.edge_trims),
                "under_supports": len(arch.under_supports),
                "backdrop_ring": len(arch.backdrop_ring),
                "props": len(arch.props),
                "host_requirements": arch.host_requirements,
                "fallback_strategy": arch.fallback_strategy,
            },
        }

        manifest_path = out_dir / "theme_manifest.json"
        config_path = out_dir / "map_config.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        config_path.write_text(json.dumps(map_config, ensure_ascii=False, indent=2), encoding="utf-8")

        return ThemePackResult(
            theme_id=self.theme_id,
            adapter_name=self.adapter_name,
            tier=self.tier,
            variant=pal.variant,
            out_dir=out_dir,
            manifest_path=manifest_path,
            config_path=config_path,
            map_config=map_config,
            manifest=manifest,
        )
