"""Unified Vanilla Scene Importer & Reusable 3D Asset Palette Exporter.

Core unified model (one declarative format serves BOTH exact vanilla reproduction
AND user manual cell-by-cell tile brushing / prop placement):

  1. Asset Palette (`theme_pack/tiles/*.arkm`, `props/*.arkm`, `textures/*.png`,
     `palette_index.json`):
     Deduplicated, reusable 1x1 3D tile brushes (origin at tile center, top at Z=0)
     and modular 3D scenery props/decals, with full PBR materials (auto-handling
     opaque-alpha vs cutout/transparent alpha, decoded DXT5nm normal maps,
     metallic/gloss maps, and verified non-black emission maps).

  2. Per-Cell 3D Tile Brush Grid (`cell_overrides[]` in `map_config.json`):
     Each playable/deployable cell `(row, col)` selects a 3D tile `.arkm` brush
     with `hide_base_cell: true, xy_fit: 0.0, z_offset` so zero procedural grey
     boxes emit underneath and official `MeshTileGraphic` mounts directly on top
     for authentic green deployment highlights.

  3. Free-Placed 3D Scenery Objects (`props[]` in `map_config.json`):
     Outer buildings, palaces, beaches, rocks, railings, stairs, palms, crates,
     and ground decals placed at exact `(offset, rotation_deg, scale)` with
     `use_world_pos: true, align: "raw_origin"`.

Zero stage hardcoding, zero procedural wall extrusion (`void_policy: "all_forbidden"`).
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import statistics
import sys
from pathlib import Path
from typing import Any

from PIL import Image
import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler

TOOLS_DIR = Path(__file__).resolve().parents[1]
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import export_map_assets as ema  # noqa: E402
from theme_adapters.base import DEFAULT_AB_ROOT, force_opaque_rgba  # noqa: E402
from theme_adapters.scene_metadata import (  # noqa: E402
    calibrate_tile_z_offset,
    classify_edge_trim_only_tile_keys,
    extract_scene_metadata,
)


# ---------------------------------------------------------------------------
# Pure-Python 4x4 Transform Matrix Helpers (for non-batched scene GameObjects)
# ---------------------------------------------------------------------------

def _quat_to_mat3(qx: float, qy: float, qz: float, qw: float) -> list[list[float]]:
    xx, yy, zz = qx * qx, qy * qy, qz * qz
    xy, xz, yz = qx * qy, qx * qz, qy * qz
    wx, wy, wz = qw * qx, qw * qy, qw * qz
    return [
        [1.0 - 2.0 * (yy + zz), 2.0 * (xy - wz),       2.0 * (xz + wy)],
        [2.0 * (xy + wz),       1.0 - 2.0 * (xx + zz), 2.0 * (yz - wx)],
        [2.0 * (xz - wy),       2.0 * (yz + wx),       1.0 - 2.0 * (xx + yy)],
    ]


def _trs_mat4(tf_raw: dict[str, Any]) -> list[list[float]]:
    p = tf_raw.get("m_LocalPosition") or {}
    r = tf_raw.get("m_LocalRotation") or {}
    s = tf_raw.get("m_LocalScale") or {}
    px, py, pz = float(p.get("x", 0.0)), float(p.get("y", 0.0)), float(p.get("z", 0.0))
    qx, qy, qz, qw = float(r.get("x", 0.0)), float(r.get("y", 0.0)), float(r.get("z", 0.0)), float(r.get("w", 1.0))
    sx, sy, sz = float(s.get("x", 1.0)), float(s.get("y", 1.0)), float(s.get("z", 1.0))
    rot = _quat_to_mat3(qx, qy, qz, qw)
    return [
        [rot[0][0] * sx, rot[0][1] * sy, rot[0][2] * sz, px],
        [rot[1][0] * sx, rot[1][1] * sy, rot[1][2] * sz, py],
        [rot[2][0] * sx, rot[2][1] * sy, rot[2][2] * sz, pz],
        [0.0,            0.0,            0.0,            1.0],
    ]


def _mat4_mul(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    out = [[0.0] * 4 for _ in range(4)]
    for i in range(4):
        for j in range(4):
            out[i][j] = (
                a[i][0] * b[0][j]
                + a[i][1] * b[1][j]
                + a[i][2] * b[2][j]
                + a[i][3] * b[3][j]
            )
    return out


def _mat4_point(m: list[list[float]], v: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = v
    return (
        m[0][0] * x + m[0][1] * y + m[0][2] * z + m[0][3],
        m[1][0] * x + m[1][1] * y + m[1][2] * z + m[1][3],
        m[2][0] * x + m[2][1] * y + m[2][2] * z + m[2][3],
    )


def _mat3_inv_transpose(m: list[list[float]]) -> list[list[float]]:
    a, b, c = m[0][0], m[0][1], m[0][2]
    d, e, f = m[1][0], m[1][1], m[1][2]
    g, h, i = m[2][0], m[2][1], m[2][2]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < 1e-12:
        return [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    inv_det = 1.0 / det
    # Cofactor matrix / det = (M^-1)^T directly!
    return [
        [(e * i - f * h) * inv_det, -(d * i - f * g) * inv_det,  (d * h - e * g) * inv_det],
        [-(b * i - c * h) * inv_det, (a * i - c * g) * inv_det, -(a * h - b * g) * inv_det],
        [(b * f - c * e) * inv_det, -(a * f - c * d) * inv_det,  (a * e - b * d) * inv_det],
    ]


def _mat3_vec_norm(m: list[list[float]], n: tuple[float, float, float]) -> tuple[float, float, float]:
    x = m[0][0] * n[0] + m[0][1] * n[1] + m[0][2] * n[2]
    y = m[1][0] * n[0] + m[1][1] * n[1] + m[1][2] * n[2]
    z = m[2][0] * n[0] + m[2][1] * n[1] + m[2][2] * n[2]
    ln = math.sqrt(x * x + y * y + z * z)
    if ln <= 1e-8:
        return (0.0, 0.0, -1.0)
    return (x / ln, y / ln, z / ln)


def _mat4_det3(m: list[list[float]]) -> float:
    return (
        m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
        - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
        + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])
    )


def _mat4_to_unity_euler_deg(m: list[list[float]]) -> list[float]:
    """Extract Unity Z-X-Y Euler angles (degrees) from a 4x4 world transform matrix."""
    def _col_norm(j: int) -> tuple[float, float, float]:
        x, y, z = m[0][j], m[1][j], m[2][j]
        ln = math.sqrt(x * x + y * y + z * z)
        if ln <= 1e-8:
            return (1.0 if j == 0 else 0.0, 1.0 if j == 1 else 0.0, 1.0 if j == 2 else 0.0)
        return (x / ln, y / ln, z / ln)

    c0, c1, c2 = _col_norm(0), _col_norm(1), _col_norm(2)
    s_x = max(-1.0, min(1.0, -c2[1]))
    rx = math.asin(s_x)
    if abs(math.cos(rx)) > 1e-5:
        ry = math.atan2(c2[0], c2[2])
        rz = math.atan2(c0[1], c1[1])
    else:
        rz = 0.0
        ry = math.atan2(-c0[2], c0[0])
    return [round(math.degrees(rx), 2), round(math.degrees(ry), 2), round(math.degrees(rz), 2)]


def _sanitize_stem(name: str, max_len: int = 28) -> str:
    s = re.sub(r"[^a-zA-Z0-9_]+", "_", name).strip("_").lower()
    s = re.sub(r"_\d+$", "", s)
    s = re.sub(r"\d+$", "", s).strip("_")
    return (s or "mesh")[:max_len]


def _mesh_content_hash(
    pos: list[tuple[float, float, float]],
    uvs: list[tuple[float, float]],
    tris: list[tuple[int, int, int]],
    mat_key: str,
) -> str:
    h = hashlib.sha1()
    h.update(mat_key.encode("utf-8"))
    h.update(f"|v={len(pos)}|t={len(tris)}|".encode("utf-8"))
    for x, y, z in pos:
        h.update(f"{round(x, 3)},{round(y, 3)},{round(z, 3)};".encode("ascii"))
    for u, v in uvs:
        h.update(f"{round(u, 3)},{round(v, 3)};".encode("ascii"))
    for a, b, c in tris:
        h.update(f"{a},{b},{c};".encode("ascii"))
    return h.hexdigest()[:10]


# ---------------------------------------------------------------------------
# Material & Texture Library Resolver
# ---------------------------------------------------------------------------

_GLOBAL_SHADER_NAMES_CACHE: dict[int, str] | None = None
_AB_ASSET_CACHE: dict[Path, tuple[dict[int, tuple[str, dict[str, Any]]], dict[int, tuple[str, Any]], dict[int, Any], dict[int, str]]] = {}


def _load_ab_assets_cached(abp: Path) -> tuple[dict[int, tuple[str, dict[str, Any]]], dict[int, tuple[str, Any]], dict[int, Any], dict[int, str]]:
    """Process-cached AssetBundle asset index (eliminates re-parsing 200+ `arts/maps/common` ABs per stage)."""
    rp = abp.resolve()
    cached = _AB_ASSET_CACHE.get(rp)
    if cached is not None:
        return cached
    mats: dict[int, tuple[str, dict[str, Any]]] = {}
    texs: dict[int, tuple[str, Any]] = {}
    meshes: dict[int, Any] = {}
    shaders: dict[int, str] = {}
    try:
        env = UnityPy.load(str(rp))
        src_name = rp.name
        for obj in env.objects:
            t = obj.type.name
            if t == "Material":
                try:
                    mats[obj.path_id] = (src_name, obj.read_typetree())
                except Exception:
                    pass
            elif t == "Texture2D":
                texs[obj.path_id] = (src_name, obj)
            elif t == "Mesh":
                meshes[obj.path_id] = obj
            elif t == "Shader":
                try:
                    st = obj.read_typetree()
                    sn = (st.get("m_ParsedForm") or {}).get("m_Name") or st.get("m_Name") or ""
                    if sn:
                        shaders[obj.path_id] = str(sn)
                except Exception:
                    pass
    except Exception:
        pass
    res = (mats, texs, meshes, shaders)
    _AB_ASSET_CACHE[rp] = res
    return res


def _get_global_shader_names() -> dict[int, str]:
    """Lazily load global Shader PathID -> name map from `[uc]shaders*.ab` and `shaders/*.ab`
    so external shaders (`Torappu/Scene/Trap/*`, `StylizedWater`, `TropicalWater`, `UnlitFlow`)
    always resolve reliably even when not embedded in the theme bundle."""
    global _GLOBAL_SHADER_NAMES_CACHE
    if _GLOBAL_SHADER_NAMES_CACHE is not None:
        return _GLOBAL_SHADER_NAMES_CACHE
    out: dict[int, str] = {}
    cand_abs: list[Path] = []
    if DEFAULT_AB_ROOT.exists():
        cand_abs.extend(sorted(DEFAULT_AB_ROOT.glob("*shader*.ab")))
        sh_dir = DEFAULT_AB_ROOT / "shaders"
        if sh_dir.is_dir():
            cand_abs.extend(sorted(sh_dir.rglob("*.ab")))
    for abp in cand_abs:
        try:
            env = UnityPy.load(str(abp))
            for obj in env.objects:
                if obj.type.name == "Shader":
                    st = obj.read_typetree()
                    sn = (st.get("m_ParsedForm") or {}).get("m_Name") or st.get("m_Name") or ""
                    if sn:
                        out[obj.path_id] = str(sn)
        except Exception:
            pass
    _GLOBAL_SHADER_NAMES_CACHE = out
    return out


class _SceneMaterialLibrary:
    """Resolves Material & Texture2D PathIDs across theme ABs + common ABs + scene AB,
    and exports portable PNGs + C++ `SurfaceSpec` dicts."""

    def __init__(self, scene_env: Any, theme_dirs: list[Path], out_tex_dir: Path) -> None:
        self.out_tex_dir = out_tex_dir
        self.out_tex_dir.mkdir(parents=True, exist_ok=True)
        self.mat_by_pid: dict[int, tuple[str, dict[str, Any]]] = {}
        self.tex_obj_by_pid: dict[int, tuple[str, Any]] = {}
        self.mesh_obj_by_pid: dict[int, Any] = {}
        self.shader_name_by_pid: dict[int, str] = dict(_get_global_shader_names())
        self.tex_alpha_min_cache: dict[int, int] = {}
        self.exported_tex_cache: dict[str, str | None] = {}
        self.surface_cache: dict[tuple[int, bool, bool, bool], tuple[str, dict[str, Any]]] = {}

        # Load theme dirs + common via process cache, then scene inline objects override/augment
        seen_paths: set[Path] = set()
        for tdir in theme_dirs:
            if not tdir.exists():
                continue
            ab_files = [tdir] if tdir.is_file() else sorted(tdir.rglob("*.ab"))
            for abp in ab_files:
                rp = abp.resolve()
                if rp in seen_paths:
                    continue
                seen_paths.add(rp)
                mats, texs, meshes, shaders = _load_ab_assets_cached(rp)
                self.mat_by_pid.update(mats)
                self.tex_obj_by_pid.update(texs)
                self.mesh_obj_by_pid.update(meshes)
                self.shader_name_by_pid.update(shaders)

        for obj in scene_env.objects:
            t = obj.type.name
            if t == "Material":
                try:
                    self.mat_by_pid[obj.path_id] = ("SCENE", obj.read_typetree())
                except Exception:
                    pass
            elif t == "Texture2D":
                self.tex_obj_by_pid[obj.path_id] = ("SCENE", obj)
            elif t == "Shader":
                try:
                    st = obj.read_typetree()
                    sn = (st.get("m_ParsedForm") or {}).get("m_Name") or st.get("m_Name") or ""
                    if sn:
                        self.shader_name_by_pid[obj.path_id] = str(sn)
                except Exception:
                    pass

    def get_shader_name(self, mat_pid: int) -> str:
        if mat_pid not in self.mat_by_pid:
            return ""
        _, md = self.mat_by_pid[mat_pid]
        spid = int((md.get("m_Shader") or {}).get("m_PathID", 0))
        return self.shader_name_by_pid.get(spid, "")

    def is_additive_particle_mat(self, mat_pid: int) -> bool:
        if mat_pid not in self.mat_by_pid:
            return False
        _, md = self.mat_by_pid[mat_pid]
        mname = str(md.get("m_Name") or "").lower()
        sh_name = self.get_shader_name(mat_pid).lower()
        if "additive" in sh_name or "particles/" in sh_name:
            return True
        sp = md.get("m_SavedProperties") or {}
        cols = dict(sp.get("m_Colors") or [])
        tex_keys = {k for k, _ in (sp.get("m_TexEnvs") or [])}
        # Heuristic fallback when shader lives in unity default resources (not in theme AB):
        # Particle Additive materials use _TintColor (no _Color, no _BumpMap), e.g. MT_KXML_02_Fog / MT_Kjerag_fake.
        if "_TintColor" in cols and "_Color" not in cols and "_BumpMap" not in tex_keys:
            return True
        flts = dict(sp.get("m_Floats") or [])
        if (
            "_TintColor" in cols
            and float(flts.get("_SrcBlend", 0.0)) == 1.0
            and float(flts.get("_DstBlend", 0.0)) == 10.0
            and float(flts.get("_ZWrite", 1.0)) < 0.5
        ):
            return True
        if "_TintColor" in cols and "_MainTexChannel" in flts:
            return True
        if mname.endswith("_fake") or mname.endswith("_fog") or "lightfog" in mname:
            if "_BumpMap" not in tex_keys:
                return True
        return False

    def is_host_special_shader_mat(self, mat_pid: int) -> bool:
        """Pure shader/property check for materials preserved natively by scene_harvester.cpp
        (StandardFlowSand, StylizedIce, StandardShellGrass, UnlitFlow, StandardRockMix, Scene/Trap)."""
        sh_name = self.get_shader_name(mat_pid).lower()
        if any(k in sh_name for k in ("flowsand", "stylizedice", "shellgrass", "unlitflow", "standardrockmix", "scene/trap/")):
            return True
        if sh_name:
            # Trust resolved shader name strictly: regular shaders often retain stale serialized
            # floats from template edits (e.g. StandardBloomAndWaving MT_MirrorLake with _FlowSpeed=0,
            # StandardDirectionalDissolve MT_Mountaintop_ice with _IceCol/_FresnelCol)!
            return False
        if mat_pid in self.mat_by_pid:
            _, md = self.mat_by_pid[mat_pid]
            sp = md.get("m_SavedProperties") or {}
            flts = dict(sp.get("m_Floats") or [])
            cols = dict(sp.get("m_Colors") or [])
            if float(flts.get("_FlowSand", 0.0)) > 0.5:
                return True
            if abs(float(flts.get("_FlowSpeed", 0.0))) > 1e-4 and float(flts.get("_FlowDistance", 0.0)) > 1e-4:
                return True
            if "_IceCol" in cols and "_FresnelCol" in cols:
                return True
            if float(flts.get("_ShellTotalHeight", 0.0)) > 0.001:
                return True
            if float(flts.get("_WindStrength", 0.0)) > 0.001 and "_BendStrength" in flts:
                return True
        return False

    def is_water_shader_mat(self, mat_pid: int) -> bool:
        sh_name = self.get_shader_name(mat_pid).lower()
        if "water" in sh_name:
            return True
        if mat_pid in self.mat_by_pid:
            _, md = self.mat_by_pid[mat_pid]
            sp = md.get("m_SavedProperties") or {}
            tex_keys = {k for k, _ in (sp.get("m_TexEnvs") or [])}
            flts = dict(sp.get("m_Floats") or [])
            if any(k in tex_keys for k in ("_FlowMap", "_FoamMask", "_Caustics_Tex")):
                return True
            if float(flts.get("_Mode", 0.0)) >= 1.5 or int(md.get("m_CustomRenderQueue", -1)) >= 2900:
                mname = str(md.get("m_Name") or "").lower()
                if "water" in mname:
                    return True
        return False

    def is_waving_mat(self, mat_pid: int) -> bool:
        sh_name = self.get_shader_name(mat_pid).lower()
        if sh_name:
            # Trust resolved shader name strictly: non-waving shaders (e.g. IS4 StandardRealtimeShadow
            # on MT_Blackforest_transparent_grassflap) sometimes retain stale serialized _WaveScale!
            return ("waving" in sh_name) or ("shellgrass" in sh_name)
        if mat_pid in self.mat_by_pid:
            _, md = self.mat_by_pid[mat_pid]
            sp = md.get("m_SavedProperties") or {}
            flts = dict(sp.get("m_Floats") or [])
            if "_WaveScale" in flts and float(flts.get("_WaveScale", 0.0)) > 0.001:
                return True
            if "_WindStrength" in flts and float(flts.get("_WindStrength", 0.0)) > 0.001:
                return True
        return False

    def _get_texture_alpha_min(self, pid: int) -> int:
        if pid in self.tex_alpha_min_cache:
            return self.tex_alpha_min_cache[pid]
        if pid == 0 or pid not in self.tex_obj_by_pid:
            return 255
        _, obj = self.tex_obj_by_pid[pid]
        try:
            img = obj.read().image
            if img is None:
                return 255
            rgba = img.convert("RGBA")
            a_min, _ = rgba.getchannel("A").getextrema()
            self.tex_alpha_min_cache[pid] = int(a_min)
            return int(a_min)
        except Exception:
            return 255

    def _export_texture(self, pid: int, mode: str) -> str | None:
        """mode: 'opaque' | 'alpha' | 'normal' | 'metallic' | 'emission'"""
        if pid == 0 or pid not in self.tex_obj_by_pid:
            return None
        cache_key = f"{pid}:{mode}"
        if cache_key in self.exported_tex_cache:
            return self.exported_tex_cache[cache_key]

        _, obj = self.tex_obj_by_pid[pid]
        try:
            tex = obj.read()
            tname = getattr(tex, "m_Name", "") or f"tex_{abs(pid)}"
            img = tex.image
            if img is None:
                self.exported_tex_cache[cache_key] = None
                return None
        except Exception:
            self.exported_tex_cache[cache_key] = None
            return None

        safe_name = re.sub(r"[^a-zA-Z0-9_]+", "_", tname).strip("_") or f"tex_{abs(pid)}"
        if mode == "normal":
            out_img = ema._decode_normal_map_to_canonical_rgb(img)
            rel = f"textures/{safe_name}_N.png"
        elif mode == "opaque":
            out_img = force_opaque_rgba(img)
            rel = f"textures/{safe_name}_opaque.png"
        elif mode == "alpha":
            out_img = img.convert("RGBA")
            rel = f"textures/{safe_name}_alpha.png"
        elif mode == "metallic":
            out_img = img.convert("RGBA")
            rel = f"textures/{safe_name}_M.png"
        elif mode == "emission":
            rgb = img.convert("RGB")
            extrema = rgb.getextrema()
            if max(hi for (_, hi) in extrema) <= 4:
                # Pure-black emission map: skip so we don't pay wasted shader work.
                self.exported_tex_cache[cache_key] = None
                return None
            out_img = rgb
            rel = f"textures/{safe_name}_E.png"
        else:
            out_img = img.convert("RGBA")
            rel = f"textures/{safe_name}.png"

        dst = self.out_tex_dir.parent / rel
        if not dst.exists():
            out_img.save(dst, format="PNG", compress_level=1)
        self.exported_tex_cache[cache_key] = rel
        return rel

    def _synthesize_water_texture(self, mname: str, cols: dict[str, Any]) -> tuple[str, float]:
        """Synthesize a portable tinted translucent water PNG directly from a water material's
        serialized Unity color properties (for standalone cross-stage rendering without host water)."""
        def _c(k: str) -> tuple[float, float, float, float] | None:
            v = cols.get(k)
            if not isinstance(v, dict):
                return None
            return (
                float(v.get("r", 0.0)),
                float(v.get("g", 0.0)),
                float(v.get("b", 0.0)),
                float(v.get("a", 1.0)),
            )

        deep = _c("_DeepWaterColor")
        shallow = _c("_ShallowWaterColor")
        base_c = _c("_Color")
        emis_c = _c("_EmissionColor")
        w_col = _c("_WaterColor")

        if deep and shallow:
            r = deep[0] * 0.62 + shallow[0] * 0.38
            g = deep[1] * 0.62 + shallow[1] * 0.38
            b = deep[2] * 0.62 + shallow[2] * 0.38
            a = max(0.62, min(0.86, max(deep[3], shallow[3]) * 0.85))
        elif deep:
            r, g, b = deep[0], deep[1], deep[2]
            a = max(0.62, min(0.86, deep[3] * 0.85))
        elif base_c and max(base_c[:3]) > 0.06:
            r, g, b = base_c[0], base_c[1], base_c[2]
            if emis_c and max(emis_c[:3]) > 0.05:
                r = min(1.0, r + emis_c[0] * 0.55)
                g = min(1.0, g + emis_c[1] * 0.55)
                b = min(1.0, b + emis_c[2] * 0.55)
            a = max(0.62, min(0.86, base_c[3] * 0.86))
        elif emis_c and max(emis_c[:3]) > 0.05:
            r, g, b = emis_c[0], emis_c[1], emis_c[2]
            a = max(0.66, min(0.86, emis_c[3] * 0.86))
        elif w_col and max(w_col[:3]) > 0.05:
            pk = max(1.0, max(w_col[:3]))
            r, g, b = w_col[0] / pk, w_col[1] / pk, w_col[2] / pk
            a = 0.78
        else:
            r, g, b, a = 0.14, 0.42, 0.52, 0.78

        r = max(0.0, min(1.0, r))
        g = max(0.0, min(1.0, g))
        b = max(0.0, min(1.0, b))
        safe = re.sub(r"[^a-zA-Z0-9_]+", "_", mname).strip("_") or "water"
        rel = f"textures/water_{safe}.png"
        dst = self.out_tex_dir.parent / rel
        if not dst.exists():
            sz = 64
            img = Image.new("RGBA", (sz, sz))
            px = []
            for yy in range(sz):
                for xx in range(sz):
                    # Gentle organic water ripple sheen (zero hard tiling seams)
                    w1 = math.sin(2.0 * math.pi * (xx / sz) * 2.0 + math.sin(2.0 * math.pi * (yy / sz)))
                    w2 = math.cos(2.0 * math.pi * (yy / sz) * 2.0 - math.cos(2.0 * math.pi * (xx / sz)))
                    rip = 1.0 + 0.06 * (w1 + w2)
                    px.append((
                        max(0, min(255, int(round(r * rip * 255.0)))),
                        max(0, min(255, int(round(g * rip * 255.0)))),
                        max(0, min(255, int(round(b * rip * 255.0)))),
                        max(96, min(235, int(round(a * 255.0)))),
                    ))
            img.putdata(px)
            img.save(dst, format="PNG", compress_level=1)
        return rel, round(a, 4)

    def get_material_info(
        self,
        pid: int,
        prefer_leaf_cutout: bool = False,
        standalone: bool = False,
        is_backdrop: bool = False,
    ) -> tuple[str, dict[str, Any]] | None:
        """Returns (material_name, SurfaceSpec dict) or None if unresolved / skipped."""
        if pid == 0 or pid not in self.mat_by_pid:
            return None
        cache_k = (pid, prefer_leaf_cutout, standalone, is_backdrop)
        if cache_k in self.surface_cache:
            return self.surface_cache[cache_k]

        _, md = self.mat_by_pid[pid]
        mname = str(md.get("m_Name") or f"mat_{abs(pid)}")
        sp = md.get("m_SavedProperties") or {}
        flts = dict(sp.get("m_Floats") or [])
        cols = dict(sp.get("m_Colors") or [])
        tex_pids: dict[str, int] = {}
        tex_scales: dict[str, tuple[float, float]] = {}
        tex_offsets: dict[str, tuple[float, float]] = {}
        for k, v in sp.get("m_TexEnvs") or []:
            tpid = int((v.get("m_Texture") or {}).get("m_PathID", 0))
            if tpid:
                tex_pids[k] = tpid
            sc = v.get("m_Scale") or {}
            of = v.get("m_Offset") or {}
            tex_scales[k] = (float(sc.get("x", 1.0)), float(sc.get("y", 1.0)))
            tex_offsets[k] = (float(of.get("x", 0.0)), float(of.get("y", 0.0)))

        sh_name = self.get_shader_name(pid)
        sh_low = sh_name.lower()

        # Standalone portable handlers for backdrop Unlit sky planes & water surfaces
        if standalone and (is_backdrop or "unlit" in sh_low):
            main_pid_bg = tex_pids.get("_MainTex", 0)
            if main_pid_bg and ("unlit" in sh_low or sh_low == ""):
                bg_rel = self._export_texture(main_pid_bg, "opaque")
                if bg_rel:
                    spec_bg: dict[str, Any] = {
                        "texture_path": bg_rel,
                        "blend_mode": "opaque",
                        "shader_name": "Torappu/Unlit/Texture",
                        "glossiness": 0.0,
                        "metallic": 0.0,
                        "render_queue": 1998,
                    }
                    sc_u, sc_v = tex_scales.get("_MainTex", (1.0, 1.0))
                    of_u, of_v = tex_offsets.get("_MainTex", (0.0, 0.0))
                    if abs(sc_u - 1.0) > 1e-3 or abs(sc_v - 1.0) > 1e-3:
                        spec_bg["uv_scale"] = [round(sc_u, 4), round(sc_v, 4)]
                    if abs(of_u) > 1e-3 or abs(of_v) > 1e-3:
                        spec_bg["uv_offset"] = [round(of_u, 4), round(of_v, 4)]
                    self.surface_cache[cache_k] = (mname, spec_bg)
                    return self.surface_cache[cache_k]

        if standalone and self.is_water_shader_mat(pid):
            sky_pid = tex_pids.get("_SkyPlaneTex", 0)
            norm_pid_w = tex_pids.get("_NormalMap", 0) or tex_pids.get("_BumpMap", 0)
            norm_rel_w = self._export_texture(norm_pid_w, "normal") if norm_pid_w else None
            if sky_pid:
                w_rel = self._export_texture(sky_pid, "opaque")
                if w_rel:
                    wc = cols.get("_WaterColor") or cols.get("_DeepWaterColor") or {}
                    tr = 0.52 + 0.48 * min(1.0, float(wc.get("r", 0.6)))
                    tg = 0.52 + 0.48 * min(1.0, float(wc.get("g", 0.7)))
                    tb = 0.52 + 0.48 * min(1.0, float(wc.get("b", 0.9)))
                    spec_w: dict[str, Any] = {
                        "texture_path": w_rel,
                        "blend_mode": "transparent",
                        "shader_name": "Sprites/Default",
                        "alpha": 0.34,
                        "tint": [round(tr, 4), round(tg, 4), round(tb, 4)],
                        "glossiness": 0.0,
                        "metallic": 0.0,
                        "render_queue": 2990,
                    }
                    if norm_rel_w:
                        spec_w["normal_path"] = norm_rel_w
                        spec_w["bump_scale"] = 0.28
                    self.surface_cache[cache_k] = (mname, spec_w)
                    return self.surface_cache[cache_k]
            w_rel, w_alpha = self._synthesize_water_texture(mname, cols)
            spec_w = {
                "texture_path": w_rel,
                "blend_mode": "transparent",
                "alpha": w_alpha,
                "glossiness": 0.68,
                "metallic": 0.05,
                "render_queue": 2990,
            }
            if norm_rel_w:
                spec_w["normal_path"] = norm_rel_w
                spec_w["bump_scale"] = 0.35
            self.surface_cache[cache_k] = (mname, spec_w)
            return self.surface_cache[cache_k]

        rq = int(md.get("m_CustomRenderQueue", -1))
        mode_val = float(flts.get("_Mode", 0.0))
        kws = str(md.get("m_ShaderKeywords") or "")

        if mode_val >= 1.5 or rq >= 2900 or "_ALPHABLEND_ON" in kws or "fade" in mname.lower():
            blend = "transparent"
        elif mode_val >= 0.5 or rq == 2450 or "_ALPHATEST_ON" in kws or "transparent" in mname.lower() or "common" in mname.lower():
            blend = "cutout"
        else:
            blend = "opaque"

        # StylizedIce in standalone mode: keep solid opaque crystalline look using _MainTex + _Normal
        is_stylized_ice = standalone and ("stylizedice" in sh_low)
        if is_stylized_ice:
            blend = "opaque"

        main_pid = tex_pids.get("_MainTex", 0)
        # Fallback when a material references a stale external _MainTex CAB (e.g. IS2
        # MT_RLcemetery_transparent) while its matching TX_<stem>_A/D texture sits right inside
        # the same theme bundle!
        if main_pid == 0 or main_pid not in self.tex_obj_by_pid:
            stem = re.sub(r"^(mt_|mat_)", "", mname.lower())
            if stem:
                best_fb = 0
                best_rank = 99
                for tpid_c, (_, tobj_c) in self.tex_obj_by_pid.items():
                    try:
                        tn = (getattr(tobj_c.read(), "m_Name", "") or "").lower()
                    except Exception:
                        continue
                    if stem in tn:
                        rank = 0 if (tn == f"tx_{stem}_a" or tn == f"tx_{stem}_d") else (
                            1 if (tn.endswith("_a") or tn.endswith("_d")) else 2
                        )
                        if rank < best_rank:
                            best_rank = rank
                            best_fb = tpid_c
                if best_fb:
                    main_pid = best_fb
        a_min = self._get_texture_alpha_min(main_pid)

        # If a material is flagged cutout (e.g. FC-1 MT_Reedfield _Mode=1, rq=2450) but its texture
        # has 0% transparent pixels (alpha_min >= 250), downgrade cleanly to opaque!
        if blend == "cutout" and a_min >= 250:
            blend = "opaque"

        # Tree/willow leaf canopies authored on transparent fade mats (e.g. HS-8 MT_Cropland_fade)
        # suffer Z-sorting dropout without cutout depth writes; convert leaf canopies with real alpha
        # cutouts to cutout (0.37) so lush foliage stays solid and crisp!
        if prefer_leaf_cutout and blend == "transparent" and a_min < 128:
            blend = "cutout"

        main_rel = self._export_texture(main_pid, "opaque" if blend == "opaque" else "alpha")
        if not main_rel:
            return None

        spec: dict[str, Any] = {
            "texture_path": main_rel,
            "blend_mode": blend,
        }
        # Preserve Torappu/Scene/StandardRealtimeShadow on cutout foliage/decals (e.g. IS5/IS6
        # MT_Temple*_transparent) because StandardRealtimeShadow ships 64 non-lightmapped
        # `_ALPHATEST_ON + _NORMALMAP` variants whereas StandardDirectional has 0!
        if blend == "cutout" and self.get_shader_name(pid) == "Torappu/Scene/StandardRealtimeShadow":
            spec["shader_name"] = "Torappu/Scene/StandardRealtimeShadow"

        normal_pid = tex_pids.get("_BumpMap", 0) or (tex_pids.get("_Normal", 0) if is_stylized_ice else 0)
        normal_rel = self._export_texture(normal_pid, "normal")
        if normal_rel:
            spec["normal_path"] = normal_rel
            spec["bump_scale"] = round(float(flts.get("_BumpScale", 1.0)), 4)

        metal_rel = self._export_texture(tex_pids.get("_MetallicGlossMap", 0), "metallic")
        if metal_rel:
            spec["metallic_path"] = metal_rel

        # Only bind emission when Unity actually enables `_EMISSION` on this material (respecting
        # `m_ValidKeywords` so daytime variants like WD-7 MT_desert with stale saved _EmissionMap
        # never falsely glow!), _EmissionMap is non-black, or cutout botanical props use constant glow.
        emiss_pid = tex_pids.get("_EmissionMap", 0)
        emiss_rel = self._export_texture(emiss_pid, "emission") if emiss_pid else None
        ec = cols.get("_EmissionColor") or {"r": 1.0, "g": 1.0, "b": 1.0}
        ec_rgb = [float(ec.get("r", 1.0)), float(ec.get("g", 1.0)), float(ec.get("b", 1.0))]
        valid_kws = md.get("m_ValidKeywords")
        emiss_kw_ok = True if not valid_kws else ("_EMISSION" in valid_kws)
        allow_emiss = emiss_kw_ok and bool(emiss_rel) and max(ec_rgb) > 0.02 and (not prefer_leaf_cutout)
        allow_const_emiss = (
            emiss_kw_ok
            and (not emiss_rel)
            and (not prefer_leaf_cutout)
            and 0.05 < max(ec_rgb) <= 0.60
            and (blend == "cutout" or (valid_kws and "_EMISSION" in valid_kws))
        )
        if allow_emiss and blend == "transparent":
            # Prevent extreme HDR bloom blowout on transparent surfaces while preserving genuine
            # subsurface emission (e.g. BI-1 sapphire-blue TX_Kjerag_E on translucent ice tiles!).
            cap = 1.25
            scale = min(1.0, cap / max(ec_rgb))
            ec_rgb = [v * scale for v in ec_rgb]
        if allow_emiss:
            spec["emission_path"] = emiss_rel
            spec["emission_color"] = [round(ec_rgb[0], 4), round(ec_rgb[1], 4), round(ec_rgb[2], 4)]
        elif allow_const_emiss:
            scale_ce = 0.55 if blend == "cutout" else 1.0
            spec["emission_color"] = [round(v * scale_ce, 4) for v in ec_rgb]

        c = cols.get("_Color")
        if isinstance(c, dict):
            r, g, b, a = (
                float(c.get("r", 1.0)),
                float(c.get("g", 1.0)),
                float(c.get("b", 1.0)),
                float(c.get("a", 1.0)),
            )
            if abs(r - 1.0) > 0.01 or abs(g - 1.0) > 0.01 or abs(b - 1.0) > 0.01:
                spec["tint"] = [round(r, 4), round(g, 4), round(b, 4)]
            if blend == "transparent" and a < 0.995:
                spec["alpha"] = round(a, 4)

        if blend == "cutout":
            cutoff = 0.37 if prefer_leaf_cutout else float(flts.get("_Cutoff", 0.5))
            spec["alpha_cutoff"] = round(cutoff, 4)
        if rq >= 2000 and not (blend == "opaque" and rq == 2450) and not (prefer_leaf_cutout and rq >= 2900):
            spec["render_queue"] = rq

        # Glossiness & metallic: preserve authored _Glossiness directly whenever non-zero (> 0.001,
        # preventing pinpoint specular dots on matte snow like R8-10 MT_icewild _Glossiness=0.021!),
        # only falling back to _GlossMapScale when _Glossiness == 0 and alpha supplies smoothness.
        gloss = float(flts.get("_Glossiness", 0.0))
        gloss_map_scale = float(flts.get("_GlossMapScale", 0.0))
        metal = float(flts.get("_Metallic", 0.0))
        if is_stylized_ice:
            bc = cols.get("_Basecolor") or cols.get("_IceCol")
            if isinstance(bc, dict):
                spec["tint"] = [
                    round(0.45 + 0.55 * min(1.0, float(bc.get("r", 0.8))), 4),
                    round(0.45 + 0.55 * min(1.0, float(bc.get("g", 0.85))), 4),
                    round(0.45 + 0.55 * min(1.0, float(bc.get("b", 0.95))), 4),
                ]
            spec["glossiness"] = 0.58
            spec["metallic"] = 0.15
        elif metal_rel:
            if gloss > 0.001:
                eff_gloss = gloss
            elif gloss_map_scale > 0.01:
                eff_gloss = gloss_map_scale * 0.45
            else:
                eff_gloss = gloss
            spec["glossiness"] = round(min(max(eff_gloss, 0.02), 0.72), 4)
        else:
            spec["glossiness"] = round(min(max(gloss, 0.0), 0.28), 4)
        if not is_stylized_ice:
            spec["metallic"] = round(min(max(metal, 0.0), 1.0), 4)

        sc_u, sc_v = tex_scales.get("_MainTex", (1.0, 1.0))
        of_u, of_v = tex_offsets.get("_MainTex", (0.0, 0.0))
        if abs(sc_u - 1.0) > 1e-3 or abs(sc_v - 1.0) > 1e-3:
            spec["uv_scale"] = [round(sc_u, 4), round(sc_v, 4)]
        if abs(of_u) > 1e-3 or abs(of_v) > 1e-3:
            spec["uv_offset"] = [round(of_u, 4), round(of_v, 4)]

        self.surface_cache[cache_k] = (mname, spec)
        return self.surface_cache[cache_k]


# ---------------------------------------------------------------------------
# Main Unified Scene Importer
# ---------------------------------------------------------------------------

_NON_PLAYABLE_TILE_KEYS = {
    "tile_forbidden",
    "tile_empty",
    "tile_acempty",
    "tile_hole",
    "tile_woodrd",
    "tile_deepwater",
    "tile_shallowwater",
    "tile_water",
}

_WATER_TILE_KEYS = {"tile_deepwater", "tile_shallowwater", "tile_water", "tile_xbdpsea"}


def _is_backdrop_object(go_name: str, mat_name: str) -> bool:
    gn = go_name.lower()
    mn = mat_name.lower()
    return gn.startswith("bg_") or "background" in gn or "background" in mn


def _should_skip_object(
    go_name: str,
    mat_name: str,
    mat_is_transparent: bool = False,
    is_water_shader: bool = False,
    standalone: bool = False,
) -> str | None:
    gn = go_name.lower()
    mn = mat_name.lower()
    if gn == "gridrangedrawer" or gn.startswith("highlighttile") or gn.startswith("fogtile"):
        return "system"
    if (not standalone) and _is_backdrop_object(go_name, mat_name):
        return "backdrop"
    # Only skip genuine transparent/dynamic water surfaces — NEVER drop opaque stylized ink-wash
    # water meshes (e.g. WR-10 StandardToon MT_water) or opaque architecture named MT_pool!
    if (not standalone) and (
        is_water_shader
        or "pool43" in gn
        or "watereffect" in mn
        or (mat_is_transparent and ("water" in gn or "water" in mn))
    ):
        return "water"
    if gn == "shadow" or gn.startswith("shadow ") or gn.startswith("shadow_") or gn.endswith("_shadow"):
        return "shadow"
    if "lightfog" in gn:
        return "additive_fx"
    if (gn.startswith("pplane") and ("ui" in mn or "ui" in gn)) or mn.endswith("_ui") or "_ui_" in mn:
        return "ui_overlay"
    return None


_MAPS_CAB_INDEX_CACHE: dict[Path, dict[str, Path]] = {}
_CAB_BYTES_RE = re.compile(rb"cab-[0-9a-f]{32}")


def _get_maps_cab_index(maps_root: Path) -> dict[str, Path]:
    """Build & cache `cab-<hex32> -> theme_dir` once per `<ab_root>/arts/maps` for O(1) 1-hop & 2-hop lookup."""
    key = maps_root.resolve()
    cached = _MAPS_CAB_INDEX_CACHE.get(key)
    if cached is not None:
        return cached
    idx: dict[str, Path] = {}
    if key.is_dir():
        for tdir in sorted(key.iterdir()):
            if not tdir.is_dir():
                continue
            for abp in tdir.rglob("*.ab"):
                try:
                    raw_head = abp.read_bytes()[:4096].lower()
                except Exception:
                    continue
                for m in _CAB_BYTES_RE.finditer(raw_head):
                    idx.setdefault(m.group(0).decode("ascii"), tdir)
    _MAPS_CAB_INDEX_CACHE[key] = idx
    return idx


def _auto_detect_theme_dirs(scene_ab: Path, ab_root: Path) -> list[Path]:
    """Auto-detect `arts/maps/map_*` theme directories referenced by `scene_ab` via
    Unity AssetBundle CAB externals (1-hop + 2-hop cross-theme deps) & Material PathIDs."""
    senv = UnityPy.load(str(scene_ab))
    needed_pids: set[int] = set()
    for obj in senv.objects:
        if obj.type.name == "MeshRenderer":
            d = obj.read_typetree()
            for mref in d.get("m_Materials") or []:
                pid = int(mref.get("m_PathID", 0))
                if pid != 0:
                    needed_pids.add(pid)
    if not needed_pids:
        return [ab_root / "arts/maps/common"]

    # Collect 1-hop external CABs from scene_ab
    ext_cabs: set[str] = set()
    for asset in senv.assets:
        for ext in getattr(asset, "externals", []):
            p = getattr(ext, "path", "") or ""
            bn = Path(p).name.lower()
            if bn.startswith("cab-"):
                ext_cabs.add(bn)

    matched_dirs: list[Path] = []
    maps_roots: list[Path] = []
    try:
        from arkstudio.core.runtime_paths import state_root as _ssot_state_root

        hist_root = _ssot_state_root() / "historical_ab"
        for plat in ("Android", "Windows"):
            h_maps = hist_root / plat / "arts" / "maps"
            if h_maps.is_dir():
                if scene_ab.resolve().is_relative_to((hist_root / plat).resolve()):
                    maps_roots.insert(0, h_maps)
                else:
                    maps_roots.append(h_maps)
    except Exception:
        pass
    maps_roots.append(ab_root / "arts/maps")
    if ab_root.resolve() != DEFAULT_AB_ROOT.resolve():
        maps_roots.append(DEFAULT_AB_ROOT / "arts/maps")

    def _lookup_cabs(cabs: set[str]) -> None:
        if not cabs:
            return
        for maps_root in maps_roots:
            if not maps_root.exists():
                continue
            cab_idx = _get_maps_cab_index(maps_root)
            for cab in sorted(cabs):
                tdir = cab_idx.get(cab)
                if tdir is not None and tdir not in matched_dirs:
                    matched_dirs.append(tdir)

    _lookup_cabs(ext_cabs)

    # 2-hop cross-theme dependency expansion (e.g. map_tundra mat -> map_icewild2 metallic tex,
    # map_chernobog_ice mat -> map_chernobog_a normal/metallic tex) so this works even without resources.sqlite!
    if matched_dirs:
        hop2_cabs: set[str] = set()
        for tdir in list(matched_dirs):
            if tdir.name.lower() == "common":
                continue
            for abp in sorted(tdir.rglob("*.ab")):
                try:
                    tenv = UnityPy.load(str(abp))
                    for asset in tenv.assets:
                        for ext in getattr(asset, "externals", []):
                            p = getattr(ext, "path", "") or ""
                            bn = Path(p).name.lower()
                            if bn.startswith("cab-") and bn not in ext_cabs:
                                hop2_cabs.add(bn)
                except Exception:
                    continue
        _lookup_cabs(hop2_cabs)

    # Fallback: scan catalog or all arts/maps if CAB header match missed compressed bundles
    if not matched_dirs:
        for maps_root in maps_roots:
            if not maps_root.exists():
                continue
            for tdir in sorted(maps_root.iterdir()):
                if not tdir.is_dir():
                    continue
                hit = False
                for abp in tdir.rglob("*.ab"):
                    try:
                        tenv = UnityPy.load(str(abp))
                        for o in tenv.objects:
                            if o.type.name == "Material" and o.path_id in needed_pids:
                                hit = True
                                break
                    except Exception:
                        continue
                    if hit:
                        break
                if hit and tdir not in matched_dirs:
                    matched_dirs.append(tdir)

    common_dir = ab_root / "arts/maps/common"
    if not common_dir.exists():
        common_dir = DEFAULT_AB_ROOT / "arts/maps/common"
    # Always place `arts/maps/common` LAST so theme-specific bundles always take priority!
    matched_dirs = [d for d in matched_dirs if d.name != "common"]
    if common_dir.exists():
        matched_dirs.append(common_dir)
    return matched_dirs


def import_vanilla_scene(
    scene_ab: Path,
    out_dir: Path,
    theme_dirs: list[Path] | None = None,
    ab_root: Path = DEFAULT_AB_ROOT,
    atmosphere_override: dict[str, Any] | None = None,
    standalone: bool = False,
    emit_custom_level: bool = False,
) -> dict[str, Any]:
    """Import ANY Arknights `level_*.ab` into a complete, editable, portable `theme_pack/`:

      out_dir/
        textures/*.png         # Resolved PBR albedo (opaque/alpha), normal, metallic, emission
        tiles/*.arkm           # Deduplicated 1x1 reusable 3D tile brushes (origin=cell center, top Z=0)
        props/*.arkm           # Deduplicated 3D scenery buildings, palms, beaches, rocks, decals
        palette_index.json     # Human-friendly brush & scenery catalog for manual map editing
        map_config.json        # Ready-to-run pure-C++20 custom_map config ("抄原版作业" + brushable!)
    """
    ema._install_lz4ak_decoder()
    scene_ab = Path(scene_ab).resolve()
    out_dir = Path(out_dir).resolve()
    tiles_dir = out_dir / "tiles"
    props_dir = out_dir / "props"
    tex_dir = out_dir / "textures"
    for d in (out_dir, tiles_dir, props_dir, tex_dir):
        d.mkdir(parents=True, exist_ok=True)

    resolved_theme_dirs = list(theme_dirs) if theme_dirs else _auto_detect_theme_dirs(scene_ab, ab_root)
    if (ab_root / "arts/maps/common") not in resolved_theme_dirs and (ab_root / "arts/maps/common").exists():
        resolved_theme_dirs.append(ab_root / "arts/maps/common")

    senv = UnityPy.load(str(scene_ab))
    # Separate primary scene asset (.unity) meshes from sibling .sharedAssets meshes so m_FileID=0
    # vs m_FileID!=0 NEVER collide on identical integer PathIDs (e.g. FC-1 S_Outworld_boat2 pid=4 vs
    # Combined Mesh 5 pid=4, or DH-1 S_patch56 pid=5 vs GameObject pid=5!).
    scene_asset = max(senv.assets, key=lambda a: sum(1 for o in a.objects.values() if o.type.name == "GameObject"))
    by_pid: dict[int, Any] = {o.path_id: o for o in scene_asset.objects.values()}
    scene_local_meshes: dict[int, Any] = {
        o.path_id: o for o in scene_asset.objects.values() if o.type.name == "Mesh"
    }
    shared_bundle_meshes: dict[int, Any] = {}
    for asset in senv.assets:
        if asset is scene_asset:
            continue
        for o in asset.objects.values():
            if o.type.name == "Mesh":
                shared_bundle_meshes[o.path_id] = o
    mat_lib = _SceneMaterialLibrary(senv, resolved_theme_dirs, tex_dir)

    # ------------------------------------------------------------------
    # Step 1: Build full GameObject & Transform hierarchy (activeInHierarchy + world matrices)
    # ------------------------------------------------------------------
    go_by_pid: dict[int, dict[str, Any]] = {}
    tf_by_pid: dict[int, dict[str, Any]] = {}
    go_to_tf: dict[int, int] = {}
    tf_to_go: dict[int, int] = {}

    for o in senv.objects:
        if o.type.name == "GameObject":
            d = o.read_typetree()
            go_by_pid[o.path_id] = d
            for c in d.get("m_Component") or []:
                cp = int(c["component"]["m_PathID"])
                co = by_pid.get(cp)
                if co and co.type.name == "Transform":
                    go_to_tf[o.path_id] = cp
                    tf_to_go[cp] = o.path_id
        elif o.type.name == "Transform":
            tf_by_pid[o.path_id] = o.read_typetree()

    world_mat_cache: dict[int, list[list[float]]] = {}
    active_cache: dict[int, bool] = {}
    force_active_go_pids: set[int] = set()

    def is_go_active_in_hierarchy(go_pid: int) -> bool:
        if go_pid in active_cache:
            return active_cache[go_pid]
        go = go_by_pid.get(go_pid)
        if not go or (not go.get("m_IsActive", 1) and go_pid not in force_active_go_pids):
            active_cache[go_pid] = False
            return False
        tf_pid = go_to_tf.get(go_pid, 0)
        tf = tf_by_pid.get(tf_pid)
        father_pid = int((tf.get("m_Father") or {}).get("m_PathID", 0)) if tf else 0
        if father_pid and father_pid in tf_to_go:
            res = is_go_active_in_hierarchy(tf_to_go[father_pid])
        else:
            res = True
        active_cache[go_pid] = res
        return res

    def get_world_matrix(tf_pid: int) -> list[list[float]]:
        if tf_pid in world_mat_cache:
            return world_mat_cache[tf_pid]
        tf = tf_by_pid.get(tf_pid)
        if not tf:
            return [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
        local_m = _trs_mat4(tf)
        father_pid = int((tf.get("m_Father") or {}).get("m_PathID", 0))
        if father_pid and father_pid in tf_by_pid:
            wm = _mat4_mul(get_world_matrix(father_pid), local_m)
        else:
            wm = local_m
        world_mat_cache[tf_pid] = wm
        return wm

    # ------------------------------------------------------------------
    # Step 2: Read authoritative Map grid (`Map._tiles._tiles`) & Lights
    # ------------------------------------------------------------------
    map_w = map_h = 0
    cells: dict[tuple[int, int], dict[str, Any]] = {}
    has_water_tiles = False

    for go_pid, go in go_by_pid.items():
        if go.get("m_Name") != "Map":
            continue
        for c in go.get("m_Component") or []:
            co = by_pid.get(int(c["component"]["m_PathID"]))
            if not co or co.type.name != "MonoBehaviour":
                continue
            try:
                mb = co.read_typetree()
            except Exception:
                continue
            ts = mb.get("_tiles")
            if isinstance(ts, dict) and "_tiles" in ts:
                map_w = int(ts.get("_width", 0))
                map_h = int(ts.get("_height", 0))
                arr = ts.get("_tiles") or []
                for idx, ref in enumerate(arr):
                    r, col = divmod(idx, map_w)
                    tpid = int(ref.get("m_PathID", 0)) if isinstance(ref, dict) else 0
                    if tpid not in by_pid:
                        continue
                    tmb = by_pid[tpid].read_typetree()
                    tgo_pid = int((tmb.get("m_GameObject") or {}).get("m_PathID", 0))
                    ttf_pid = go_to_tf.get(tgo_pid, 0)
                    ttf = tf_by_pid.get(ttf_pid) or {}
                    lp = ttf.get("m_LocalPosition") or {}
                    tk = str(tmb.get("_tileKey") or "tile_empty")
                    if tk in _WATER_TILE_KEYS:
                        has_water_tiles = True
                    wx = col - (map_w - 1) * 0.5
                    wy = r - (map_h - 1) * 0.5
                    wz = float(lp.get("z", 0.0))
                    tdata = tmb.get("_data") or {}
                    ht = int(tdata.get("heightType", tmb.get("_heightType", 0)))
                    bt = int(tdata.get("buildableType", tmb.get("_buildableType", 0)))
                    pm = int(tdata.get("passableMask", tmb.get("_passableMask", 3 if ht == 0 else 2)))
                    cells[(r, col)] = {
                        "row": r,
                        "col": col,
                        "tile_key": tk,
                        "height_type": ht,
                        "buildable_type": bt,
                        "passable_mask": pm,
                        "world_x": wx,
                        "world_y": wy,
                        "world_z": wz,
                        "is_playable": tk not in _NON_PLAYABLE_TILE_KEYS,
                    }
                break

    # Detect Torappu.Battle.MapSubGraphicHolder (`_hideBakeOffset` + `_settings`) sub-graphics
    # (e.g. IS7-B7 `HIDDEN@1` with 51 `playgroundItems` + `Hide01` props serialized inactive in AB
    # but covering playable cells with zero active MeshTileGraphic at battle start!).
    mtg_coord_by_go: dict[int, tuple[int, int]] = {}
    if cells:
        active_mtg_coords: set[tuple[int, int]] = set()
        for gpid, gd in go_by_pid.items():
            for c in gd.get("m_Component") or []:
                co = by_pid.get(int(c["component"]["m_PathID"]))
                if not co or co.type.name != "MonoBehaviour":
                    continue
                try:
                    mb = co.read_typetree()
                except Exception:
                    continue
                gp = mb.get("_gridPos")
                if isinstance(gp, dict) and "row" in gp and "col" in gp:
                    coord = (int(gp["row"]), int(gp["col"]))
                    mtg_coord_by_go[gpid] = coord
                    if is_go_active_in_hierarchy(gpid):
                        active_mtg_coords.add(coord)
                    break

        for o in scene_asset.objects.values():
            if o.type.name != "MonoBehaviour":
                continue
            try:
                mb = o.read_typetree()
            except Exception:
                continue
            if "_hideBakeOffset" not in mb or not isinstance(mb.get("_settings"), list):
                continue
            for st in mb.get("_settings") or []:
                if not isinstance(st, dict):
                    continue
                pg_pids = [
                    int(x.get("m_PathID", 0))
                    for x in (st.get("playgroundItems") or [])
                    if isinstance(x, dict) and int(x.get("m_PathID", 0)) in go_by_pid
                ]
                if not pg_pids:
                    continue
                uncovered = sum(
                    1
                    for pid in pg_pids
                    if (coord := mtg_coord_by_go.get(pid)) is not None
                    and cells.get(coord, {}).get("is_playable", False)
                    and coord not in active_mtg_coords
                )
                if uncovered >= max(1, int(len(pg_pids) * 0.40)):
                    for pid in pg_pids:
                        force_active_go_pids.add(pid)
                    for x in st.get("items") or []:
                        if isinstance(x, dict):
                            ipid = int(x.get("m_PathID", 0))
                            if ipid in go_by_pid:
                                force_active_go_pids.add(ipid)
        if force_active_go_pids:
            active_cache.clear()

    # Read REAL serialized Unity scene lighting data: RenderSettings, active Lights,
    # and sibling `<scene_stem>/lightingdata.ab` (`Lightmap-0_comp_light`).
    # Zero hardcoded "is_night" / "is_snow" / "is_autumn" heuristics!
    rs_ambient_int = 1.0
    for o in scene_asset.objects.values():
        if o.type.name == "RenderSettings":
            try:
                rsd = o.read_typetree()
                rs_ambient_int = max(0.20, min(1.50, float(rsd.get("m_AmbientIntensity", 1.0))))
            except Exception:
                pass
            break

    main_light_int = 1.35
    main_light_sh = 0.5
    main_light_rgb = (1.0, 0.96, 0.90)
    main_light_euler = [-52.0, 22.0, 0.0]
    has_active_main_light = False
    baked_gi_r = baked_gi_g = baked_gi_b = baked_gi_w = 0.0
    baked_cool_w = 0.0

    for o in scene_asset.objects.values():
        if o.type.name != "Light":
            continue
        ld = o.read_typetree()
        if not ld.get("m_Enabled", 1):
            continue
        gpid = int((ld.get("m_GameObject") or {}).get("m_PathID", 0))
        if not is_go_active_in_hierarchy(gpid):
            continue
        ltype = int(ld.get("m_Type", -1))
        lc = ld.get("m_Color") or {}
        inten = max(0.0, float(ld.get("m_Intensity", 0.0)))
        if ltype == 1:  # Directional MainLight
            cr, cg, cb = float(lc.get("r", 1.0)), float(lc.get("g", 0.96)), float(lc.get("b", 0.90))
            if max(cr, cg, cb) >= 0.01 and inten > 0.001:
                main_light_int = max(0.10, inten)
                main_light_rgb = (cr, cg, cb)
                sh_obj = ld.get("m_Shadows") or {}
                main_light_sh = float(sh_obj.get("m_Strength", 0.5))
                ltf_pid = go_to_tf.get(gpid, 0)
                if ltf_pid:
                    main_light_euler = _mat4_to_unity_euler_deg(get_world_matrix(ltf_pid))
                has_active_main_light = True
        elif ltype in (0, 2, 3):  # Spot / Point / Area baked bounce lights
            # Exclude tiny localized Point lights (range < 8m) and clamp localized Spotlights
            # so global hemisphere ambient reflects true wide-area bounce!
            lrange = float(ld.get("m_Range", 10.0))
            if ltype == 2 and lrange < 8.0:
                continue
            cr, cg, cb = float(lc.get("r", 1.0)), float(lc.get("g", 1.0)), float(lc.get("b", 1.0))
            eff_w = min(inten, 6.0) if ltype == 0 else inten
            baked_gi_r += cr * eff_w
            baked_gi_g += cg * eff_w
            baked_gi_b += cb * eff_w
            baked_gi_w += eff_w
            if cb >= cr * 0.80 or ltype == 0:
                baked_cool_w += eff_w * max(cr, cg, cb)

    # Sample sibling `<scene_stem>/lightingdata.ab` -> `Lightmap-0_comp_light` & `comp_shadowmask`
    # to read the scene's TRUE baked sky/GI irradiance RGB & shadow occlusion fraction!
    lm_rgb: tuple[float, float, float] | None = None
    sm_mean: float | None = None
    ld_ab = scene_ab.parent / scene_ab.stem / "lightingdata.ab"
    if ld_ab.exists():
        try:
            ld_env = UnityPy.load(str(ld_ab))
            for lo in ld_env.objects:
                if lo.type.name == "Texture2D":
                    lt = lo.read()
                    ltn = (getattr(lt, "m_Name", "") or "").lower()
                    if "comp_light" in ltn and lm_rgb is None:
                        lim = lt.image
                        if lim is not None:
                            small = lim.convert("RGB").resize((64, 64))
                            pxs = list(small.getdata())
                            lit = [p for p in pxs if max(p) > 8]
                            if lit:
                                lr = sum(p[0] for p in lit) / (255.0 * len(lit))
                                lg = sum(p[1] for p in lit) / (255.0 * len(lit))
                                lb = sum(p[2] for p in lit) / (255.0 * len(lit))
                                lm_rgb = (lr, lg, lb)
                    elif "shadowmask" in ltn and sm_mean is None:
                        sim = lt.image
                        if sim is not None:
                            ssmall = sim.convert("RGB").resize((64, 64))
                            spxs = list(ssmall.getdata())
                            sm_mean = sum(max(p[0], p[1]) for p in spxs) / (255.0 * len(spxs))
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Step 3: Walk every active, enabled MeshRenderer & extract per-submesh geometry
    # ------------------------------------------------------------------
    mesh_cache: dict[tuple[int, int], tuple[str, MeshHandler, list[list[tuple[int, int, int]]]]] = {}

    def decode_mesh(mfile_id: int, mpid: int) -> tuple[str, MeshHandler, list[list[tuple[int, int, int]]]] | None:
        ck = (0 if mfile_id == 0 else 1, mpid)
        if ck in mesh_cache:
            return mesh_cache[ck]
        if mfile_id == 0:
            mo = scene_local_meshes.get(mpid)
        else:
            mo = shared_bundle_meshes.get(mpid) or mat_lib.mesh_obj_by_pid.get(mpid)
        if not mo or mo.type.name != "Mesh":
            return None
        mobj = mo.read()
        mname = str(getattr(mobj, "m_Name", "") or "")
        mh = MeshHandler(mobj)
        mh.process()
        sub_tris = mh.get_triangles()
        mesh_cache[ck] = (mname, mh, sub_tris)
        return mesh_cache[ck]

    cell_overrides: list[dict[str, Any]] = []
    assigned_cells: dict[tuple[int, int], int] = {}  # (ri, ci) -> index in cell_overrides
    host_preserved_cells: set[tuple[int, int]] = set()
    props: list[dict[str, Any]] = []
    tile_palette: dict[str, dict[str, Any]] = {}
    prop_palette: dict[str, dict[str, Any]] = {}
    skipped_counts: dict[str, int] = {}
    has_water_mesh = False
    scene_water_bounds: list[float] | None = None
    water_meshes: list[dict[str, Any]] = []
    emiss_rgb_cache: dict[str, Any] = {}

    def _mesh_needs_emission(
        em_rel: str,
        mesh_uvs: list[tuple[float, float]],
        mesh_tris: list[tuple[int, int, int]],
        blend_mode: str,
    ) -> bool:
        """Vectorized check whether THIS specific mesh's UVs sample luminous pixels in `_EmissionMap`."""
        if not mesh_uvs:
            return False
        import numpy as np

        cached = emiss_rgb_cache.get(em_rel)
        if cached is None:
            p = out_dir / em_rel
            if not p.exists():
                return False
            im = Image.open(p).convert("RGB")
            arr = np.asarray(im, dtype=np.uint8)
            max_ch = arr.max(axis=2)  # (H, W) uint8
            cached = (im.width, im.height, max_ch)
            emiss_rgb_cache[em_rel] = cached
        w, h, max_ch = cached

        uv_arr = np.asarray(mesh_uvs, dtype=np.float32)
        u_list = [uv_arr[:, 0]]
        v_list = [uv_arr[:, 1]]
        if mesh_tris:
            tri = np.asarray(mesh_tris, dtype=np.int32)
            t_uv = uv_arr[tri]  # (T, 3, 2)
            # Sample 12 interior barycentric points per triangle (matches dense grid coverage in ~0.2ms)
            bary = np.array(
                [
                    [0.5, 0.5, 0.0],
                    [0.5, 0.0, 0.5],
                    [0.0, 0.5, 0.5],
                    [0.3333, 0.3333, 0.3334],
                    [0.6, 0.2, 0.2],
                    [0.2, 0.6, 0.2],
                    [0.2, 0.2, 0.6],
                    [0.75, 0.125, 0.125],
                    [0.125, 0.75, 0.125],
                    [0.125, 0.125, 0.75],
                    [0.45, 0.45, 0.1],
                    [0.1, 0.45, 0.45],
                ],
                dtype=np.float32,
            )  # (12, 3)
            # (T, 12, 2)
            pts = np.einsum("tkc,bk->tbc", t_uv, bary).reshape(-1, 2)
            u_list.append(pts[:, 0])
            v_list.append(pts[:, 1])

        all_u = np.concatenate(u_list) % 1.0
        all_v = np.concatenate(v_list) % 1.0
        xs = np.clip((all_u * (w - 1)).astype(np.int32), 0, w - 1)
        ys = np.clip(((1.0 - all_v) * (h - 1)).astype(np.int32), 0, h - 1)
        vals = max_ch[ys, xs]
        if vals.size == 0:
            return False
        mx = int(vals.max())
        if mx < 24:
            return False
        if blend_mode == "transparent":
            return True
        bright_cnt = int((vals >= 36).sum())
        if bright_cnt >= 4 or (mx >= 64 and bright_cnt >= 2):
            return True
        p90 = int(np.percentile(vals, 90))
        mean_v = float(vals.mean())
        return (p90 >= 24) or (mean_v >= 8.0)

    for o in scene_asset.objects.values():
        if o.type.name != "MeshRenderer":
            continue
        mr = o.read_typetree()
        if not mr.get("m_Enabled", 1):
            continue
        # Skip invisible ShadowCastingMode.ShadowsOnly (3) proxy casters (e.g. FC-1 Shadow2)
        if int(mr.get("m_CastShadows", 1)) == 3:
            skipped_counts["shadows_only"] = skipped_counts.get("shadows_only", 0) + 1
            continue
        go_pid = int((mr.get("m_GameObject") or {}).get("m_PathID", 0))
        if not is_go_active_in_hierarchy(go_pid):
            continue
        go = go_by_pid.get(go_pid) or {}
        go_name = str(go.get("m_Name") or "")

        mat_refs = mr.get("m_Materials") or []
        if not mat_refs:
            continue

        # Early skip check (detects host water/backdrop/shadow/additive_fx/waving foliage/special shaders!)
        first_mat_pid = int(mat_refs[0].get("m_PathID", 0))
        first_mat_name = ""
        first_mat_trans = False
        if first_mat_pid in mat_lib.mat_by_pid:
            fmd = mat_lib.mat_by_pid[first_mat_pid][1]
            first_mat_name = str(fmd.get("m_Name") or "")
            fflts = dict((fmd.get("m_SavedProperties") or {}).get("m_Floats") or [])
            frq = int(fmd.get("m_CustomRenderQueue", -1))
            first_mat_trans = (float(fflts.get("_Mode", 0.0)) >= 1.5 or frq >= 2900)
        early_skip = _should_skip_object(
            go_name,
            first_mat_name,
            first_mat_trans,
            mat_lib.is_water_shader_mat(first_mat_pid),
            standalone=standalone,
        )
        if early_skip:
            if early_skip == "water":
                has_water_mesh = True
                if go_pid in mtg_coord_by_go:
                    host_preserved_cells.add(mtg_coord_by_go[go_pid])
                # Fall through to MeshFilter decoding so exact world-space XY/Z bounds & material_name are captured!
            else:
                skipped_counts[early_skip] = skipped_counts.get(early_skip, 0) + 1
                continue
        if (not standalone) and len(mat_refs) == 1 and mat_lib.is_host_special_shader_mat(first_mat_pid):
            skipped_counts["host_special_shader"] = skipped_counts.get("host_special_shader", 0) + 1
            if go_pid in mtg_coord_by_go:
                host_preserved_cells.add(mtg_coord_by_go[go_pid])
            continue
        if len(mat_refs) == 1 and mat_lib.is_additive_particle_mat(first_mat_pid):
            skipped_counts["additive_fx"] = skipped_counts.get("additive_fx", 0) + 1
            continue
        if (not standalone) and ("reed" in go_name.lower() or "grass" in go_name.lower()) and mat_lib.is_waving_mat(first_mat_pid):
            # Host scene_harvester preserves authentic 3D wind-swaying foliage natively;
            # skip exporting a duplicate static prop so zero double-ghosting occurs!
            skipped_counts["host_waving_foliage"] = skipped_counts.get("host_waving_foliage", 0) + 1
            continue

        # Locate companion MeshFilter
        mf_raw = None
        for c in go.get("m_Component") or []:
            co = by_pid.get(int(c["component"]["m_PathID"]))
            if co and co.type.name == "MeshFilter":
                mf_raw = co.read_typetree()
                break
        if not mf_raw:
            continue
        mref_mesh = mf_raw.get("m_Mesh") or {}
        mfile_id = int(mref_mesh.get("m_FileID", 0))
        mpid = int(mref_mesh.get("m_PathID", 0))
        if mpid == 0:
            continue
        dec = decode_mesh(mfile_id, mpid)
        if not dec:
            skipped_counts["external_mesh_missing"] = skipped_counts.get("external_mesh_missing", 0) + 1
            continue
        mesh_name, mh, sub_tris = dec

        sbi = mr.get("m_StaticBatchInfo") or {}
        first_sub = int(sbi.get("firstSubMesh", 0))
        sub_cnt = int(sbi.get("subMeshCount", 0))
        is_batched = sub_cnt > 0
        if (not is_batched) and mesh_name.startswith("Combined Mesh"):
            skipped_counts["combined_mesh_unbatched"] = skipped_counts.get("combined_mesh_unbatched", 0) + 1
            continue
        actual_sub_cnt = sub_cnt if is_batched else len(sub_tris)
        if actual_sub_cnt <= 0:
            continue

        tf_pid = go_to_tf.get(go_pid, 0)
        world_m = None if is_batched else get_world_matrix(tf_pid)
        norm_m = None if is_batched else _mat3_inv_transpose(world_m)
        flip_winding = (not is_batched) and (_mat4_det3(world_m) < 0.0)

        for k in range(actual_sub_cnt):
            s_idx = first_sub + k
            if s_idx >= len(sub_tris):
                break
            raw_tris = sub_tris[s_idx]
            if not raw_tris:
                continue

            mref = mat_refs[min(k, len(mat_refs) - 1)]
            mat_pid = int(mref.get("m_PathID", 0))
            mat_name_raw = ""
            mat_is_trans = False
            if mat_pid in mat_lib.mat_by_pid:
                md_raw = mat_lib.mat_by_pid[mat_pid][1]
                mat_name_raw = str(md_raw.get("m_Name") or "")
                flts_raw = dict((md_raw.get("m_SavedProperties") or {}).get("m_Floats") or [])
                rq_raw = int(md_raw.get("m_CustomRenderQueue", -1))
                mat_is_trans = (float(flts_raw.get("_Mode", 0.0)) >= 1.5 or rq_raw >= 2900)

            is_bg_sub = _is_backdrop_object(go_name, mat_name_raw)
            is_water_sub = mat_lib.is_water_shader_mat(mat_pid)
            is_any_water = (
                is_water_sub
                or "pool43" in go_name.lower()
                or "watereffect" in mat_name_raw.lower()
                or (mat_is_trans and ("water" in go_name.lower() or "water" in mat_name_raw.lower()))
            )
            if is_any_water:
                has_water_mesh = True
                wxs, wys, wzs = [], [], []
                for i0, i1, i2 in raw_tris:
                    for idx in (i0, i1, i2):
                        v = mh.m_Vertices[idx]
                        p = (float(v[0]), float(v[1]), float(v[2]))
                        if world_m is not None:
                            p = _mat4_point(world_m, p)
                        wxs.append(p[0])
                        wys.append(p[1])
                        wzs.append(p[2])
                if wxs:
                    if scene_water_bounds is None:
                        scene_water_bounds = [min(wxs), min(wys), max(wxs), max(wys)]
                    else:
                        scene_water_bounds[0] = min(scene_water_bounds[0], min(wxs))
                        scene_water_bounds[1] = min(scene_water_bounds[1], min(wys))
                        scene_water_bounds[2] = max(scene_water_bounds[2], max(wxs))
                        scene_water_bounds[3] = max(scene_water_bounds[3], max(wys))
                    wzs_sorted = sorted(wzs)
                    med_z = wzs_sorted[len(wzs_sorted) // 2]
                    water_meshes.append(
                        {
                            "name": go_name,
                            "material_name": mat_name_raw,
                            "bounds_xy": [
                                round(min(wxs), 4),
                                round(min(wys), 4),
                                round(max(wxs), 4),
                                round(max(wys), 4),
                            ],
                            "surface_z": round(med_z, 4),
                            "min_z": round(min(wzs), 4),
                            "max_z": round(max(wzs), 4),
                        }
                    )
            skip_reason = _should_skip_object(
                go_name, mat_name_raw, mat_is_trans, is_water_sub, standalone=standalone
            )
            if skip_reason:
                skipped_counts[skip_reason] = skipped_counts.get(skip_reason, 0) + 1
                continue

            if (not standalone) and mat_lib.is_host_special_shader_mat(mat_pid):
                skipped_counts["host_special_shader"] = skipped_counts.get("host_special_shader", 0) + 1
                continue
            if mat_lib.is_additive_particle_mat(mat_pid):
                skipped_counts["additive_fx"] = skipped_counts.get("additive_fx", 0) + 1
                continue
            prefer_leaf_cutout = ("leaf" in go_name.lower() or "foliage" in go_name.lower())
            mat_info = mat_lib.get_material_info(
                mat_pid,
                prefer_leaf_cutout=prefer_leaf_cutout,
                standalone=standalone,
                is_backdrop=is_bg_sub,
            )
            if not mat_info:
                skipped_counts["unresolved_mat"] = skipped_counts.get("unresolved_mat", 0) + 1
                continue
            mat_name, mat_spec = mat_info
            mat_key = json.dumps(mat_spec, sort_keys=True)

            # Extract compact vertex buffers in battle world space
            remap: dict[int, int] = {}
            pos: list[tuple[float, float, float]] = []
            nrm: list[tuple[float, float, float]] = []
            uvs: list[tuple[float, float]] = []
            tris: list[tuple[int, int, int]] = []
            has_n = bool(mh.m_Normals)
            has_u = bool(mh.m_UV0)

            for i0, i1, i2 in raw_tris:
                tri_idx = []
                for idx in (i0, i1, i2):
                    ni = remap.get(idx)
                    if ni is None:
                        ni = len(pos)
                        remap[idx] = ni
                        v = mh.m_Vertices[idx]
                        vp = (float(v[0]), float(v[1]), float(v[2]))
                        if world_m is not None:
                            vp = _mat4_point(world_m, vp)
                        pos.append(vp)
                        if has_n:
                            nv = mh.m_Normals[idx]
                            np_v = (float(nv[0]), float(nv[1]), float(nv[2]))
                            if norm_m is not None:
                                np_v = _mat3_vec_norm(norm_m, np_v)
                            nrm.append(np_v)
                        else:
                            nrm.append((0.0, 0.0, -1.0))
                        if has_u:
                            uv = mh.m_UV0[idx]
                            uvs.append((float(uv[0]), float(uv[1])))
                        else:
                            uvs.append((0.0, 0.0))
                    tri_idx.append(ni)
                if flip_winding:
                    tris.append((tri_idx[0], tri_idx[2], tri_idx[1]))
                else:
                    tris.append((tri_idx[0], tri_idx[1], tri_idx[2]))

            if not pos or not tris:
                continue

            # Per-mesh UV emission audit: drop unused `_EmissionMap` on meshes whose UVs only sample
            # black (0,0,0) so non-glowing architecture stays on clean dynamic realtime shader variants!
            eff_mat_spec = mat_spec
            if mat_spec.get("emission_path") and not _mesh_needs_emission(
                mat_spec["emission_path"], uvs, tris, mat_spec.get("blend_mode", "opaque")
            ):
                eff_mat_spec = {k: v for k, v in mat_spec.items() if k not in ("emission_path", "emission_color")}
            eff_mat_key = json.dumps(eff_mat_spec, sort_keys=True)

            xs = [p[0] for p in pos]
            ys = [p[1] for p in pos]
            zs = [p[2] for p in pos]
            min_x, max_x = min(xs), max(xs)
            min_y, max_y = min(ys), max(ys)
            min_z, max_z = min(zs), max(zs)
            sx, sy, sz = max_x - min_x, max_y - min_y, max_z - min_z
            cx, cy, cz = 0.5 * (min_x + max_x), 0.5 * (min_y + max_y), 0.5 * (min_z + max_z)

            # Classify: Is this a 1x1 playable/deployable tile brush?
            # Allow 3D `S_playground_patch_*` tiles (e.g. HS-8 & ZT-1 tile_floor) as long as they
            # have real 3D thickness (sz >= 0.015), while keeping flat `S_patch*` decals in props[]!
            gn_low = go_name.lower()
            parent_go_low = ""
            tf_self = tf_by_pid.get(tf_pid)
            if tf_self:
                f_pid = int((tf_self.get("m_Father") or {}).get("m_PathID", 0))
                if f_pid and f_pid in tf_to_go:
                    parent_go_low = str((go_by_pid.get(tf_to_go[f_pid]) or {}).get("m_Name") or "").lower()
            is_flat_patch_decal = ("patch" in gn_low) and ("playground" not in gn_low or sz < 0.015)
            has_tile_name = (
                "playground" in gn_low
                or "playground" in parent_go_low
                or "wood_ground" in gn_low
                or "ground_tiles" in gn_low
                or "ground_type" in gn_low
            )
            is_unit_solid = (
                map_w > 0
                and map_h > 0
                and 0.65 <= sx <= 1.25
                and 0.65 <= sy <= 1.25
                and (not is_flat_patch_decal)
                and "window" not in gn_low
            )
            is_tile_candidate = (
                is_unit_solid
                and (not is_bg_sub)
                and (not is_water_sub)
                and (has_tile_name or (sz >= 0.015 and eff_mat_spec.get("blend_mode") in ("opaque", "cutout")))
            )

            matched_cell = None
            replacing_transparent_cell = False
            if is_tile_candidate:
                ci = round(cx + (map_w - 1) * 0.5)
                ri = round(cy + (map_h - 1) * 0.5)
                cand = cells.get((ri, ci))
                tol = 0.25 if has_tile_name else 0.16
                if (
                    cand
                    and cand["is_playable"]
                    and (has_tile_name or cand.get("buildable_type", 0) != 0)
                    and abs(cx - cand["world_x"]) <= tol
                    and abs(cy - cand["world_y"]) <= tol
                ):
                    if (ri, ci) not in assigned_cells:
                        matched_cell = cand
                    else:
                        # Prefer solid opaque/cutout base tiles over layered transparent glass/reflection
                        # overlays (CW-8), prefer surfaces whose top Z closely matches tile.world_z
                        # (e.g. RI-9 treebase stump at z=-0.366 beats buried playground ground at z=+0.02!),
                        # and when heights match, prefer explicit playground-named tiles over generic props!
                        prev_idx = assigned_cells[(ri, ci)]
                        prev_ov = cell_overrides[prev_idx]
                        prev_mesh = prev_ov.get("mesh") or {}
                        prev_blend = prev_mesh.get("material", {}).get("blend_mode", "opaque")
                        prev_is_pg = any(k in prev_mesh.get("mesh_path", "") for k in ("playground", "wood_ground", "ground_tiles", "ground_type"))
                        prev_z_err = abs(float(prev_mesh.get("z_offset", 0.0)))
                        cur_z_err = abs(min_z - cand["world_z"])
                        cur_solid = (eff_mat_spec.get("blend_mode") != "transparent")
                        # Explicit playground/ground tiles ALWAYS beat decorative outworld collars
                        # (e.g. IS5 s_outworld_baijian_* spikes must NEVER hijack S_playground_highgorund_*
                        # and bury MeshTileGraphic underneath the opaque highground top!).
                        pg_beats_prop = cur_solid and has_tile_name and (not prev_is_pg)
                        can_height_beat = cur_solid and (has_tile_name or not prev_is_pg) and (cur_z_err + 0.12 < prev_z_err)
                        if (
                            (prev_blend == "transparent" and cur_solid)
                            or pg_beats_prop
                            or can_height_beat
                        ):
                            matched_cell = cand
                            replacing_transparent_cell = True

            if matched_cell is not None:
                ri, ci = matched_cell["row"], matched_cell["col"]
                # If replacing a transparent overlay that previously grabbed (ri, ci), demote it cleanly
                # into props[] at its exact world position so both layers render without Z-fighting!
                if replacing_transparent_cell:
                    prev_idx = assigned_cells[(ri, ci)]
                    prev_ov = cell_overrides[prev_idx]
                    pm = prev_ov["mesh"]
                    props.append({
                        "name": f"demoted_overlay_{ri}_{ci}",
                        "mesh_path": pm["mesh_path"],
                        "material": pm["material"],
                        "use_world_pos": True,
                        "align": "raw_origin",
                        "offset": [
                            round(matched_cell["world_x"], 4),
                            round(matched_cell["world_y"], 4),
                            round(matched_cell["world_z"] + float(pm.get("z_offset", 0.0)), 4),
                        ],
                        "rotation_deg": [0.0, 0.0, 0.0],
                        "scale": [1.0, 1.0, 1.0],
                        "cast_shadows": False,
                        "receive_shadows": True,
                    })
                # Shift vertices into exact cell-local coordinates: origin=(cell.world_x, cell.world_y), top=0
                wx, wy, wz = matched_cell["world_x"], matched_cell["world_y"], matched_cell["world_z"]
                local_pos = [(x - wx, y - wy, z - min_z) for (x, y, z) in pos]
                hcode = _mesh_content_hash(local_pos, uvs, tris, eff_mat_key)
                stem = _sanitize_stem(go_name)
                rel_mesh = f"tiles/{stem}_{hcode}.arkm"
                if hcode not in tile_palette:
                    ema._write_arkm(out_dir / rel_mesh, local_pos, nrm, uvs, tris)
                    tile_palette[hcode] = {
                        "brush_id": f"{stem}_{hcode}",
                        "mesh_path": rel_mesh,
                        "material_name": mat_name,
                        "material": eff_mat_spec,
                        "sample_go": go_name,
                        "size": [round(sx, 3), round(sy, 3), round(sz, 3)],
                        "typical_z_offset": round(min_z - wz, 4),
                        "_z_samples_by_height": {},
                        "uses": 0,
                    }
                tile_palette[hcode]["uses"] += 1
                _ht_key = str(int(matched_cell.get("height_type", 0)))
                tile_palette[hcode]["_z_samples_by_height"].setdefault(_ht_key, []).append(
                    round(min_z - wz, 4)
                )
                rel_mesh = tile_palette[hcode]["mesh_path"]

                cast_sh = (eff_mat_spec["blend_mode"] != "transparent") and (sz > 0.12 or wz < -0.1)
                new_ov = {
                    "row": ri,
                    "col": ci,
                    "hide_base_cell": True,
                    "skip_outer_skirt": True,
                    "mesh": {
                        "mesh_path": rel_mesh,
                        "material": eff_mat_spec,
                        "xy_fit": 0.0,
                        "z_scale": 1.0,
                        "z_offset": round(min_z - wz, 4),
                        "fit_to_tile_height": False,
                        "cast_shadows": cast_sh,
                    },
                }
                if replacing_transparent_cell:
                    cell_overrides[assigned_cells[(ri, ci)]] = new_ov
                else:
                    assigned_cells[(ri, ci)] = len(cell_overrides)
                    cell_overrides.append(new_ov)
            else:
                # Free-placed 3D scenery asset / decal / outer building / palm / beach
                local_pos = [(x - cx, y - cy, z - cz) for (x, y, z) in pos]
                hcode = _mesh_content_hash(local_pos, uvs, tris, eff_mat_key)
                stem = _sanitize_stem(go_name)
                rel_mesh = f"props/{stem}_{hcode}.arkm"
                if hcode not in prop_palette:
                    ema._write_arkm(out_dir / rel_mesh, local_pos, nrm, uvs, tris)
                    prop_palette[hcode] = {
                        "prop_id": f"{stem}_{hcode}",
                        "mesh_path": rel_mesh,
                        "material_name": mat_name,
                        "material": eff_mat_spec,
                        "sample_go": go_name,
                        "size": [round(sx, 3), round(sy, 3), round(sz, 3)],
                        "uses": 0,
                    }
                prop_palette[hcode]["uses"] += 1
                rel_mesh = prop_palette[hcode]["mesh_path"]

                is_flat_decal = (
                    "patch" in gn_low
                    or "decal" in gn_low
                    or (eff_mat_spec["blend_mode"] == "cutout" and sz < 0.06)
                )
                # Depress giant flat backdrop floor sheets (e.g. GO-7 S_Outworld_floor103, 11-9
                # S_Outworld_floor261: 23x12x0m at exact z=0.0199) by +1.2cm downward (+Z is down)
                # so huge single-quad floor planes never diagonally Z-fight through 1x1 road tiles!
                prop_x, prop_y, prop_z = cx, cy, cz
                if sz <= 0.012 and max(sx, sy) >= 5.0 and abs(cz) <= 0.06 and ("floor" in gn_low or "ground" in gn_low):
                    prop_z += 0.012
                # Nudge decorative outer highland facade trim (e.g. 11-9/GO-7 S_outworld_highpart*)
                # 5mm camera-ward (-Y) so coplanar decorative chevrons never Z-fight the inner steel block!
                if "highpart" in gn_low:
                    prop_y -= 0.006
                cast_sh = (
                    (not is_bg_sub)
                    and (not is_water_sub)
                    and int(mr.get("m_CastShadows", 1)) != 0
                    and eff_mat_spec["blend_mode"] != "transparent"
                    and (not is_flat_decal)
                )
                recv_sh = not (is_bg_sub and eff_mat_spec.get("shader_name") in ("Unlit/Texture", "Torappu/Unlit/Texture"))
                props.append({
                    "name": f"{go_name}_s{k}" if actual_sub_cnt > 1 else go_name,
                    "mesh_path": rel_mesh,
                    "material": eff_mat_spec,
                    "use_world_pos": True,
                    "align": "raw_origin",
                    "offset": [round(prop_x, 4), round(prop_y, 4), round(prop_z, 4)],
                    "rotation_deg": [0.0, 0.0, 0.0],
                    "scale": [1.0, 1.0, 1.0],
                    "cast_shadows": cast_sh,
                    "receive_shadows": recv_sh,
                })

    # For ANY playable non-deployable cell (buildable_type == 0: tile_start, tile_end, tile_telin,
    # tile_telout, tile_quicksand, tile_toxichill, etc.), submerged water cell (tile_xbdpsea),
    # or playable cell whose tile mesh is preserved natively by scene_harvester (e.g. moving
    # `Torappu/Scene/Trap/Shadow-Standard` platforms in MEM-JCINTA), suppress the procedural grey
    # box underneath so authentic 3D props/water/moving platforms shine cleanly!
    for (ri, ci), cinfo in cells.items():
        if cinfo["is_playable"] and (ri, ci) not in assigned_cells:
            if (
                cinfo.get("buildable_type", 0) == 0
                or (ri, ci) in host_preserved_cells
                or cinfo["tile_key"] in (
                    "tile_start", "tile_end", "tile_flystart", "tile_telin", "tile_telout",
                    "tile_quicksand", "tile_xbdpsea", "tile_deepwater", "tile_shallowwater", "tile_water",
                )
            ):
                cell_overrides.append({
                    "row": ri,
                    "col": ci,
                    "hide_base_cell": True,
                    "skip_outer_skirt": True,
                })

    # Carve visual pit cells (`tile_hole` / `tile_woodrd`) via `void_tiles` so C++ procedural
    # grey pit boxes (`BuildPitCell`) never plug open skylights (e.g. UR-8) or glowing/carved
    # 3D pit shafts (e.g. ACT49-5, ACT36-8) whose authentic 3D frames & shafts are already
    # exported in `props[]` (gameplay `Tile.tileKey` remains untouched!).
    void_tiles: list[list[int]] = sorted(
        [ri, ci]
        for (ri, ci), cinfo in cells.items()
        if cinfo["tile_key"] in ("tile_hole", "tile_woodrd")
    )

    cell_overrides.sort(key=lambda x: (x["row"], x["col"]))
    props.sort(key=lambda x: x["name"])

    # ------------------------------------------------------------------
    # Step 4: Pure data-driven lighting & atmosphere calibration directly from
    # Unity RenderSettings.m_AmbientIntensity + Lightmap-0_comp_light + MainLight
    # (ZERO hardcoded "is_night" / "is_snow" / "is_autumn" switches!).
    # ------------------------------------------------------------------
    shadow_strength = round(max(0.14, min(0.36, main_light_sh * 0.36)), 3)
    # Continuous energy conservation: strong directional sun (e.g. MT-9 int=1.92) needs minimal
    # albedo boost; dim RenderSettings ambient (e.g. NL-1 rs=0.4) naturally stays near 1.0.
    eff_rs = max(0.30, min(1.15, rs_ambient_int))
    lm_lum = (0.299 * lm_rgb[0] + 0.587 * lm_rgb[1] + 0.114 * lm_rgb[2]) if lm_rgb is not None else 0.80
    main_light_peak = max(main_light_rgb)
    main_light_eff = main_light_int * main_light_peak
    main_light_lum = main_light_int * (
        0.299 * main_light_rgb[0] + 0.587 * main_light_rgb[1] + 0.114 * main_light_rgb[2]
    )
    is_cool_moon_dusk = (
        main_light_eff <= 0.32
        and main_light_rgb[2] > main_light_rgb[0] * 1.12
        and eff_rs >= 0.80
    )
    # Bright dim-sun baked-GI scenes (e.g. IS2 ro1_1_5 garden rs=0.60, MainLight=0.50; IS5-B6 ro4_b6
    # rs=0.70, MainLight=0.80, lm_lum=0.879, baked_gi_w=21.5; AT-8 festival rs=0.57, deep-amber
    # MainLight lum=0.60, baked_gi_w=18.5, lm_lum=0.731): use perceptual luminance (`main_light_lum`)
    # so deeply saturated sunset/lantern suns don't fool the gate while strong-sun scenes
    # (ro3_b4b 1.25, ro4_t1 0.90, ro4_b3c 1.20) never blow out snow/stone!
    atmo_rs = eff_rs
    if (not is_cool_moon_dusk) and eff_rs < 0.80 and (
        main_light_lum <= 0.65 or (main_light_eff <= 0.88 and lm_lum >= 0.85 and baked_gi_w >= 12.0)
    ):
        if baked_gi_w >= 12.0 and lm_lum >= 0.62:
            atmo_rs = min(0.92, eff_rs + min(0.32, baked_gi_w * 0.016))
        elif lm_lum >= 0.75:
            atmo_rs = min(0.88, eff_rs + 0.24)
    # Heavily baked-shadowed underground caves (e.g. PM-6 shadowmask mean=0.048, lm_lum=0.688) and
    # cool-twilight heavily shadowed forests (e.g. IS7-4-5 ro6_4_5 sm_mean=0.125, cool dim MainLight):
    # avoid blowing out moody dark scenes with max albedo_gain!
    is_deep_shadowed_cave = (sm_mean is not None and sm_mean < 0.07 and lm_lum < 0.72 and eff_rs >= 0.85)
    is_cool_shadowed_twilight = (
        (not is_cool_moon_dusk)
        and (not is_deep_shadowed_cave)
        and sm_mean is not None
        and sm_mean < 0.14
        and main_light_eff <= 0.75
        and main_light_rgb[2] > main_light_rgb[0] * 1.12
        and eff_rs >= 0.85
    )

    sun_norm = (1.0 / main_light_int) if main_light_int > 1.35 else (1.35 / max(1.0, main_light_int))
    albedo_gain = round(
        max(1.0, min(1.38, 1.0 + max(0.0, atmo_rs - 0.45) * 0.55 * sun_norm)),
        3,
    )
    if is_cool_moon_dusk:
        albedo_gain = min(albedo_gain, 1.08)
    elif is_deep_shadowed_cave:
        albedo_gain = min(albedo_gain, 1.12)
    elif is_cool_shadowed_twilight:
        albedo_gain = min(albedo_gain, 1.06)

    if atmosphere_override:
        atmosphere = dict(atmosphere_override)
    else:
        # Base sky irradiance chromaticity: trust actual baked Lightmap-0_comp_light RGB directly
        # when present (it already integrates area/spot GI weighted by true surface area; blending
        # unweighted localized orange streetlights over an arctic lightmap pollutes WD-8 snow!).
        if lm_rgb is not None:
            tr, tg, tb = lm_rgb
            # On golden sunlit deserts with wide-area warm GI (e.g. DM-8, H14-4), prevent cool purple
            # shadow texels from pulling B above G when both sun and wide Area lights are golden.
            if (
                main_light_rgb[0] > main_light_rgb[2] + 0.22
                and baked_gi_w >= 2.0
                and baked_gi_r > baked_gi_b * 1.15
                and tb > tg
            ):
                wr = min(1.0, baked_gi_r / baked_gi_w)
                wg = min(1.0, baked_gi_g / baked_gi_w)
                wb = min(1.0, baked_gi_b / baked_gi_w)
                tr = tr * 0.72 + wr * 0.28
                tg = tg * 0.72 + wg * 0.28
                tb = tb * 0.72 + wb * 0.28
        elif baked_gi_w > 1.0:
            tr = min(1.0, baked_gi_r / baked_gi_w)
            tg = min(1.0, baked_gi_g / baked_gi_w)
            tb = min(1.0, baked_gi_b / baked_gi_w)
        else:
            tr, tg, tb = (0.85, 0.88, 0.94)

        # On deep-navy twilight scenes with localized warm lamps (e.g. TL-9 Mainlight=(0.065,0.083,0.132)),
        # keep a subtle blue-hour twilight bias so warm lamp hotspots in the lightmap don't wash out stone to beige.
        if is_cool_moon_dusk and main_light_peak < 0.25:
            tr = tr * 0.78 + 0.72 * 0.22
            tg = tg * 0.78 + 0.82 * 0.22
            tb = tb * 0.78 + 1.00 * 0.22

        # Normalize chromaticity cleanly without clipping saturated arctic blue / golden desert hues
        t_peak = max(0.25, max(tr, tg, tb))
        nr, ng, nb = tr / t_peak, tg / t_peak, tb / t_peak

        # Continuous intensity strictly from RenderSettings.m_AmbientIntensity + lightmap luminance:
        low_sun_gi = 0.0 if (is_cool_moon_dusk or is_deep_shadowed_cave) else (
            max(0.0, 0.90 - main_light_int) * 0.18 * max(0.0, (atmo_rs - 0.65) / 0.35)
        )
        sky_gain = min(1.18, max(0.22, (atmo_rs ** 1.35) * (0.68 + 0.44 * lm_lum) + low_sun_gi))
        if is_cool_moon_dusk:
            sky_gain *= 0.72
        elif is_deep_shadowed_cave:
            sky_gain *= 0.78
        elif is_cool_shadowed_twilight:
            sky_gain *= 0.80

        atmosphere = {
            "ambient_sky": [round(min(1.18, sky_gain * nr), 3), round(min(1.18, sky_gain * ng), 3), round(min(1.18, sky_gain * nb), 3)],
            "ambient_equator": [round(min(1.02, sky_gain * 0.84 * nr), 3), round(min(1.02, sky_gain * 0.84 * ng), 3), round(min(1.02, sky_gain * 0.84 * nb), 3)],
            "ambient_ground": [round(min(0.76, sky_gain * 0.60 * nr), 3), round(min(0.76, sky_gain * 0.60 * ng), 3), round(min(0.76, sky_gain * 0.60 * nb), 3)],
        }

    # For shoreline/ocean stages that have BOTH explicit `tile_*water` cells AND a large host ocean mesh
    # (e.g., DH-1 Dossoles Shore), emit a single `region_bounds` water layer covering the full ocean so
    # HGSceneWaterEffect renders smooth depth refraction over the sculpted 3D sandy beach!
    water_layers: list[dict[str, Any]] = []
    if has_water_tiles and has_water_mesh:
        wl: dict[str, Any] = {
            "name": "host_ocean_sheet",
            "mode": "region_bounds",
            "rebind_host_water_effect": True,
        }
        if scene_water_bounds is not None:
            wl["region_xy"] = [round(v, 3) for v in scene_water_bounds]
        water_layers.append(wl)

    playable_total = sum(1 for c in cells.values() if c["is_playable"])

    map_config: dict[str, Any] = {
        "enabled": True,
        "asset_root": str(out_dir),
        "void_policy": "all_forbidden",
        "merge_highlands": False,
        "contact_ao_enabled": False,
        "grid_lines_enabled": False,
        "hide_baked_scene": True,
        "preserve_backdrop": not standalone,
        "preserve_animated_props": not standalone,
        "enable_native_tile_highlights": True,
        "enable_water_system": not standalone,
        "enable_special_surfaces": not standalone,
        "enable_env_lighting_bridge": not standalone,
        "lighting_mode": "custom" if standalone else "scene_native",
        "shadow_strength": shadow_strength,
        "albedo_gain": albedo_gain,
        "atmosphere": atmosphere,
        "water_layers": [] if standalone else water_layers,
        "cell_overrides": cell_overrides,
        "props": props,
    }
    if void_tiles:
        map_config["void_tiles"] = void_tiles

    if standalone:
        # Reconstruct portable custom directional key_light strictly from this scene's serialized
        # MainLight + RenderSettings + Lightmap/baked GI (zero leakage from donor stage lighting!).
        eff_r = main_light_rgb[0] * main_light_int
        eff_g = main_light_rgb[1] * main_light_int
        eff_b = main_light_rgb[2] * main_light_int
        eff_pk = max(eff_r, eff_g, eff_b, 0.05)
        kl_col = [eff_r / eff_pk, eff_g / eff_pk, eff_b / eff_pk]
        kl_int = eff_pk
        # Cap unshadowed directional sun energy cleanly on high-ambient/shadowmask scenes
        if eff_rs >= 0.90 and kl_int > 1.35:
            kl_int = 1.25
        elif kl_int > 1.55:
            kl_int = 1.55
        # Mirror scene_harvester's cool-sky warm-sun balance for bright cool-lightmap scenes
        sky_ref = atmosphere.get("ambient_sky") or [0.8, 0.8, 0.8]
        if (
            eff_rs >= 0.90
            and sky_ref[2] > sky_ref[0] * 1.12
            and not (baked_gi_r > baked_gi_b * 1.20)
            and (kl_col[0] > kl_col[2] + 0.20 or (kl_col[0] > kl_col[2] * 1.35 and (kl_col[0] - kl_col[2]) > 0.25))
        ):
            kl_col = [
                kl_col[0] * 0.52 + 0.96 * 0.48,
                kl_col[1] * 0.52 + 0.97 * 0.48,
                kl_col[2] * 0.52 + 1.00 * 0.48,
            ]
        # Lift dim-sun bright-baked-GI indoor/cave scenes cleanly
        if baked_cool_w >= 8.0 and eff_rs >= 0.85 and kl_int < 0.90:
            kl_int = min(1.15, max(kl_int, 0.90 * eff_rs))
        map_config["key_light"] = {
            "euler_deg": main_light_euler if has_active_main_light else [-52.0, 22.0, 0.0],
            "color": [round(min(1.0, max(0.0, c)), 3) for c in kl_col],
            "intensity": round(max(0.20, min(2.20, kl_int)), 3),
            "cast_shadows": True,
            "shadow_strength": shadow_strength,
        }
        map_config["fill_light"] = {
            "euler_deg": [-30.0, -25.0, 0.0],
            "color": [1.0, 1.0, 1.0],
            "intensity": 0.0,
            "cast_shadows": False,
        }
        map_config["rim_light"] = {
            "euler_deg": [-20.0, 15.0, 0.0],
            "color": [1.0, 1.0, 1.0],
            "intensity": 0.0,
            "cast_shadows": False,
        }
        # Derive camera fallback_bg_color directly from the scene's own backdrop texture so wide
        # panoramic grids (e.g. 21x19) never show jarring dark-charcoal void bars beyond backdrop edges!
        for pr in props:
            pn_low = str(pr.get("name") or "").lower()
            if pn_low.startswith("bg_") or "background" in pn_low:
                trel = (pr.get("material") or {}).get("texture_path")
                if trel and (out_dir / trel).exists():
                    try:
                        bim = Image.open(out_dir / trel).convert("RGB").resize((16, 16))
                        bpx = list(bim.getdata())
                        br = sum(p[0] for p in bpx) / (255.0 * len(bpx))
                        bg = sum(p[1] for p in bpx) / (255.0 * len(bpx))
                        bb = sum(p[2] for p in bpx) / (255.0 * len(bpx))
                        map_config["fallback_bg_color"] = [round(br, 3), round(bg, 3), round(bb, 3)]
                    except Exception:
                        pass
                break

    if (standalone or emit_custom_level) and map_w > 0 and map_h > 0:
        # Emit portable `custom_level.json` (universal core tile keys, exact WxH grid &
        # heightType/buildableType, zero event-specific missing prefabs!).
        tiles_json: list[dict[str, Any]] = []
        start_pos = None
        end_pos = None
        for r in range(map_h):
            for c in range(map_w):
                ci_d = cells.get((r, c)) or {
                    "tile_key": "tile_forbidden",
                    "height_type": 1,
                    "buildable_type": 0,
                    "passable_mask": 2,
                    "is_playable": False,
                }
                tk = ci_d["tile_key"]
                ht = int(ci_d.get("height_type", 0))
                bt = int(ci_d.get("buildable_type", 0))
                pm = int(ci_d.get("passable_mask", 3 if ht == 0 else 2))
                if tk == "tile_start":
                    ntk, nht, nbt, npm = "tile_start", 0, 0, 3
                    if start_pos is None:
                        start_pos = {"row": r, "col": c}
                elif tk == "tile_end":
                    ntk, nht, nbt, npm = "tile_end", 0, 0, 3
                    if end_pos is None:
                        end_pos = {"row": r, "col": c}
                elif tk == "tile_hole":
                    ntk, nht, nbt, npm = "tile_hole", 0, 0, 2
                elif not ci_d.get("is_playable", False):
                    ntk, nht, nbt, npm = "tile_forbidden", ht, 0, 2
                elif bt == 2:
                    ntk, nht, nbt, npm = "tile_wall", 1, 2, 2
                elif bt == 1:
                    ntk, nht, nbt, npm = "tile_road", 0, 1, 3
                elif bt == 3:
                    ntk = "tile_wall" if ht == 1 else "tile_road"
                    nht, nbt, npm = ht, 3, (2 if ht == 1 else 3)
                else:
                    ntk = "tile_forbidden" if ht == 1 else "tile_floor"
                    nht, nbt, npm = ht, 0, (2 if ht == 1 else 3)
                tiles_json.append({
                    "tileKey": ntk,
                    "heightType": nht,
                    "buildableType": nbt,
                    "passableMask": npm,
                    "playerSideMask": 0,
                    "blackboard": None,
                    "effects": None,
                })
        if start_pos is None:
            start_pos = {"row": 0, "col": 0}
        if end_pos is None:
            end_pos = {"row": map_h - 1, "col": map_w - 1}
        map_matrix = [
            [r * map_w + c for c in range(map_w)]
            for r in range(map_h - 1, -1, -1)
        ]
        custom_level_doc: dict[str, Any] = {
            "options": {
                "characterLimit": 10,
                "maxLifePoint": 99,
                "initialCost": 99,
                "maxCost": 99,
                "costIncreaseTime": 1.0,
                "moveMultiplier": 0.5,
                "steeringEnabled": True,
                "reachableCheckIgnoreStartTile": True,
                "isTrainingLevel": False,
                "isHardTrainingLevel": False,
                "isPredefinedCardsSelectable": False,
                "displayRestTime": False,
                "maxPlayTime": -1.0,
                "functionDisableMask": 0,
                "configBlackBoard": None,
            },
            "levelId": f"Standalone/{scene_ab.stem}",
            "mapId": None,
            "bgmEvent": "calamity",
            "environmentSe": None,
            "mapData": {
                "map": map_matrix,
                "tiles": tiles_json,
            },
            "tilesDisallowToLocate": [],
            "runes": None,
            "optionalRunes": None,
            "globalBuffs": None,
            "routes": [
                {
                    "motionMode": 1,
                    "startPosition": start_pos,
                    "endPosition": end_pos,
                    "spawnRandomRange": {"x": 0.0, "y": 0.0},
                    "spawnOffset": {"x": 0.0, "y": 0.0},
                    "checkpoints": [],
                    "allowDiagonalMove": True,
                    "visitEveryTileCenter": False,
                    "visitEveryNodeCenter": False,
                    "visitEveryCheckPoint": False,
                }
            ],
            "extraRoutes": [],
            "enemies": [],
            "enemyDbRefs": [
                {
                    "useDb": True,
                    "id": "enemy_1007_slime",
                    "level": 0,
                    "overwrittenData": None,
                }
            ],
            "waves": [
                {
                    "preDelay": 9999.0,
                    "postDelay": 0.0,
                    "maxTimeWaitingForNextWave": -1.0,
                    "fragments": [
                        {
                            "preDelay": 0.0,
                            "actions": [
                                {
                                    "actionType": "SPAWN",
                                    "managedByScheduler": True,
                                    "key": "enemy_1007_slime",
                                    "count": 1,
                                    "preDelay": 9999.0,
                                    "interval": 1.0,
                                    "routeIndex": 0,
                                    "blockFragment": False,
                                    "autoPreviewRoute": False,
                                    "autoDisplayEnemyInfo": False,
                                    "isUnharmfulAndAlwaysCountAsKilled": False,
                                    "hiddenGroup": None,
                                    "randomSpawnGroupKey": None,
                                    "randomSpawnGroupPackKey": None,
                                    "randomType": "ALWAYS",
                                    "refreshType": "ALWAYS",
                                    "weight": 0,
                                    "dontBlockWave": False,
                                    "forceBlockWaveInBranch": False,
                                }
                            ],
                        }
                    ],
                    "advancedWaveTag": None,
                }
            ],
            "branches": None,
            "predefines": {
                "characterInsts": [],
                "tokenInsts": [],
                "characterCards": [],
                "tokenCards": [],
            },
            "hardPredefines": None,
            "excludeCharIdList": None,
            "randomSeed": 123456,
            "operaConfig": None,
            "cameraPlugin": None,
        }
        (out_dir / "custom_level.json").write_text(
            json.dumps(custom_level_doc, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    # Finalize per-height median typical_z_offset on every tile brush (eliminating first-hit outliers)
    for b_entry in tile_palette.values():
        z_by_h = b_entry.pop("_z_samples_by_height", {})
        all_z: list[float] = []
        med_by_h: dict[str, float] = {}
        for hk, zlist in z_by_h.items():
            if not zlist:
                continue
            sane = [z for z in zlist if -0.16 <= z <= 0.05]
            med = round(statistics.median(sane if sane else zlist), 4)
            med_by_h[hk] = med
            all_z.extend(sane if sane else zlist)
        if all_z:
            b_entry["typical_z_offset"] = round(statistics.median(all_z), 4)
        if med_by_h:
            b_entry["typical_z_offset_by_height"] = med_by_h

    # Extract canonical Zero-Shell scene metadata directly from this scene AB + stage_table MapThemes
    scene_meta = extract_scene_metadata(
        scene_ab,
        fallback_bg_color=map_config.get("fallback_bg_color"),
        lighting_preset={"ambient": {
            "sky": atmosphere.get("ambient_sky"),
            "equator": atmosphere.get("ambient_equator"),
            "ground": atmosphere.get("ambient_ground"),
        }},
        senv=senv,
    )
    map_config["highland_height"] = scene_meta["highland_height"]
    map_config["emission_color"] = scene_meta["emission_color"]
    if scene_meta.get("highland_emission_color"):
        map_config["highland_emission_color"] = scene_meta["highland_emission_color"]
    map_config["camera_effect"] = scene_meta["camera_effect"]
    map_config["map_effects"] = scene_meta["map_effects"]
    map_config["camera_background_color"] = scene_meta["camera_background_color"]

    palette_index = {
        "source_scene": str(scene_ab),
        "standalone": standalone,
        "theme_dirs": [str(p) for p in resolved_theme_dirs],
        "scene_metadata": scene_meta,
        "grid": {"width": map_w, "height": map_h, "playable_cells": playable_total, "brushed_cells": len(cell_overrides)},
        "stats": {
            "unique_tile_brushes": len(tile_palette),
            "unique_prop_assets": len(prop_palette),
            "placed_tiles": len(cell_overrides),
            "placed_props": len(props),
            "skipped": skipped_counts,
            "has_water_tiles": has_water_tiles,
            "has_water_mesh": has_water_mesh,
            "water_layers": len(water_layers),
        },
        "tile_brushes": sorted(tile_palette.values(), key=lambda x: -x["uses"]),
        "prop_assets": sorted(prop_palette.values(), key=lambda x: -x["uses"]),
        "water_meshes": water_meshes,
    }
    if standalone and map_w > 0 and map_h > 0:
        palette_index["cell_z"] = [
            round(float((cells.get((r, c)) or {}).get("world_z", 0.0)), 4)
            for r in range(map_h)
            for c in range(map_w)
        ]

    (out_dir / "map_config.json").write_text(json.dumps(map_config, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "palette_index.json").write_text(json.dumps(palette_index, indent=2, ensure_ascii=False), encoding="utf-8")
    return palette_index
