#!/usr/bin/env python3
"""Standalone offline helper to export real terrain textures, normal maps, sculpted 3D tile pads,
and 3D landmark/prop meshes (.arkm v1) from a local Arknights client into a portable external
custom-map asset directory.

NOTE: Purely an offline creator/testing utility — NOT part of the runtime custom_map C++ API.
At runtime, ArkStudioPlayer.exe loads only the exported external .png / .arkm / .ab files declared
in the map's custom_map JSON config.

Examples:
    .venv/bin/python tools/export_map_assets.py --preset latelan --out /tmp/latelan_pack
    .venv/bin/python tools/export_map_assets.py --preset ch14    --out /tmp/ch14_pack
    .venv/bin/python tools/export_map_assets.py \
        --scene scenes/activities/act16side/level_act16side_02/level_act16side_02.ab \
        --res arts/maps/map_latelan --out /tmp/my_map_pack
"""
from __future__ import annotations

import argparse
import ctypes
import json
import math
import re
import struct
import sys
from pathlib import Path
from typing import Any

import lz4.block
from PIL import Image
import UnityPy
from UnityPy.enums.BundleFile import CompressionFlags
from UnityPy.helpers import CompressionHelper
from UnityPy.helpers.MeshHelper import MeshHandler

ARK_BATTLE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ARK_BATTLE_ROOT.parent
if str(ARK_BATTLE_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))

from arkstudio.core.runtime_paths import resolve_client_ab_root as _ssot_resolve_ab_root  # noqa: E402
from arkstudio.materials.formats.unity_reader import locate_native_lz4ak as _locate_native_lz4ak  # noqa: E402

_LZ4AK_DIR = ARK_BATTLE_ROOT / "dependencies/lz4ak-native"
LZ4AK_SO = _locate_native_lz4ak() or (
    _LZ4AK_DIR / ("lz4ak_native.dll" if sys.platform == "win32" else ("liblz4ak_native.dylib" if sys.platform == "darwin" else "liblz4ak_native.so"))
)

ARKM_MAGIC = b"ARKM"
ARKM_VERSION = 1
ARKM_FLAG_NORMALS = 1 << 0
ARKM_FLAG_UVS = 1 << 1
ARKM_FLAG_COLORS32 = 1 << 2

PRESETS: dict[str, dict[str, Any]] = {
    "latelan": {
        "scene": "scenes/activities/act16side/level_act16side_02/level_act16side_02.ab",
        "res": "arts/maps/map_latelan",
        "material": "MT_Latelan",
        "highland_prefix": "S_playground_high",
        "lowland_prefix": "S_playground_lowg",
        "uv_overrides": {
            "highland_top": (0.004, 0.878, 0.122, 0.996),
            "lowland_road": (0.504, 0.878, 0.619, 0.992),
            "cliff": (0.506, 0.008, 0.768, 0.268),
        },
        "extra_crops": {
            "road_var_0": (0.504, 0.878, 0.620, 0.994),
            "road_var_1": (0.629, 0.878, 0.745, 0.994),
            "road_var_2": (0.754, 0.878, 0.870, 0.994),
            "road_var_3": (0.254, 0.878, 0.370, 0.994),
            "road_var_4": (0.129, 0.878, 0.245, 0.994),
            "gold_tile": (0.129, 0.754, 0.246, 0.871),
            "glass_tile": (0.254, 0.754, 0.371, 0.871),
        },
        "common_decals": {
            "decal_crack_opaque": (0.004, 0.754, 0.246, 0.996),
            "decal_crack_cutout": (0.254, 0.754, 0.496, 0.996),
            "decal_defup": (0.504, 0.754, 0.746, 0.996),
            "decal_heal": (0.254, 0.254, 0.496, 0.496),
        },
        "extra_meshes": [
            ("low_glass", "S_playground_lowglass77"),
            ("low_gold_grille", "S_playground_lowg206"),
            ("prop_pyramid", "S_outworld_items3"),
            ("balustrade_1x", "S_outworld_langan431"),
            ("balustrade_post", "S_outworld_langan229"),
            ("glass_rail_1x", "S_outworld_langang38"),
            ("bridge_brace", "S_outworld_brace28"),
            ("glass_frame", "S_outworld_Glan11"),
            ("low_curb", "S_outworld_LowW9"),
            ("under_pillar_a", "S_outworld_bbig18"),
            ("under_pillar_b", "S_outworld_bbig20"),
            ("under_pier", "S_outworld_building65"),
            ("bldg_west", "S_outworld_building70"),
            ("bldg_east_tower", "S_outworld_building69"),
            ("bldg_north", "S_outworld_building59"),
            ("bldg_flank", "S_outworld_building67"),
            ("tree_canopy", "S_outworld_tree16"),
            ("stained_window", "S_outworld_windows11"),
        ],
        "props": [
            ("plants", "S_outworld_plants"),
            ("items", "S_outworld_items19"),
            ("balustrade", "S_outworld_langan"),
            ("stairs", "S_outworld_louti"),
            ("chapel", "S_outworld_building"),
        ],
    },
    "ch14": {
        "scene": "scenes/obt/main/level_main_14-17/level_main_14-17.ab",
        "res": "arts/maps/map_insideoriginium",
        "material": "MT_InsideOriginium",
        "highland_prefix": "S_playground_high",
        "lowland_prefix": "S_playground_low",
        "uv_overrides": {
            "highland_top": (0.391, 0.909, 0.459, 0.977),
            "lowland_road": (0.299, 0.910, 0.380, 0.991),
            "cliff": (0.205, 0.912, 0.278, 0.985),
        },
        "props": [
            ("cube", "S_outworld_cube"),
            ("spire", "S_outworld_pillarsmall"),
            ("monolith", "S_outworld_pillarlarge"),
            ("branch", "S_outworld_branch"),
        ],
    },
    "cropland": {
        "scene": "scenes/activities/act31side/level_act31side_08/level_act31side_08.ab",
        "res": "arts/maps/map_cropland",
        "material": "",
        "highland_prefix": "S_playground_high",
        "lowland_prefix": "S_playground_low",
        "uv_overrides": {},
        "props": [],
    },
}


def _install_lz4ak_decoder() -> None:
    lib_path = _locate_native_lz4ak() or LZ4AK_SO
    if not lib_path or not lib_path.is_file():
        raise FileNotFoundError(
            f"Missing native LZ4AK codec library under {_LZ4AK_DIR}. "
            "Build lz4ak_native first (or run Web Setup)."
        )
    lib = ctypes.CDLL(str(lib_path))
    lz4ak_fix = lib.lz4ak_fix_inplace
    lz4ak_fix.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t]
    lz4ak_fix.restype = ctypes.c_int

    def _decomp_lz4ak(compressed_data: bytes, uncompressed_size: int) -> bytes:
        buf = bytearray(compressed_data)
        raw = (ctypes.c_uint8 * len(buf)).from_buffer(buf)
        lz4ak_fix(ctypes.addressof(raw), len(buf), uncompressed_size)
        return lz4.block.decompress(buf, uncompressed_size)

    CompressionHelper.DECOMPRESSION_MAP[CompressionFlags.LZHAM] = _decomp_lz4ak


def _resolve_ab_root(explicit: str | None) -> Path:
    resolved = _ssot_resolve_ab_root(explicit, platform="Windows")
    if resolved is not None and resolved.is_dir():
        return resolved
    raise FileNotFoundError(
        "Could not locate Arknights StreamingAssets/AB/Windows; pass --ab-root or set "
        "ARKSTUDIO_AB_ROOT / ARKSTUDIO_CLIENT_DIR."
    )


def _decode_normal_map_to_canonical_rgb(img: Image.Image) -> Image.Image:
    """Convert Unity BC5 (R=nx, G=ny, B=0, A=255) or DXT5nm (R=255, G=ny, B=*, A=nx)
    into canonical tangent-space RGB normal map (R=nx, G=ny, B=nz, A=255).

    Vectorized via NumPy (~70x faster than Python pixel loop, identical canonical math).
    """
    import numpy as np

    arr = np.asarray(img.convert("RGBA"), dtype=np.uint8)
    flat = arr.reshape(-1, 4)
    stride = max(1, len(flat) // 4096)
    sample = flat[::stride]
    is_dxt5nm = (len(sample) > 0) and (float(sample[:, 0].mean()) > 245.0) and (float(sample[:, 3].mean()) < 245.0)

    nx_u8 = arr[:, :, 3] if is_dxt5nm else arr[:, :, 0]
    ny_u8 = arr[:, :, 1]
    nx = nx_u8.astype(np.float32) * (2.0 / 255.0) - 1.0
    ny = ny_u8.astype(np.float32) * (2.0 / 255.0) - 1.0
    nz = np.sqrt(np.maximum(0.0, 1.0 - nx * nx - ny * ny))
    nz_u8 = np.clip(np.rint((nz * 0.5 + 0.5) * 255.0), 0.0, 255.0).astype(np.uint8)

    out = np.empty_like(arr)
    out[:, :, 0] = nx_u8
    out[:, :, 1] = ny_u8
    out[:, :, 2] = nz_u8
    out[:, :, 3] = 255
    return Image.fromarray(out, mode="RGBA")


def _crop_uv_rect(img: Image.Image, uv_box: tuple[float, float, float, float],
                  inset_px: int = 2, out_size: int = 256) -> Image.Image:
    """Crop Unity bottom-left UV rect (u0, v0, u1, v1) cleanly to a square tileable texture."""
    w, h = img.size
    u0, v0, u1, v1 = uv_box
    x0 = max(0, min(w - 1, int(round(u0 * w)) + inset_px))
    x1 = max(x0 + 4, min(w, int(round(u1 * w)) - inset_px))
    # Unity UV v=0 is bottom, PIL y=0 is top
    y0 = max(0, min(h - 1, int(round((1.0 - v1) * h)) + inset_px))
    y1 = max(y0 + 4, min(h, int(round((1.0 - v0) * h)) - inset_px))
    cropped = img.crop((x0, y0, x1, y1))
    if out_size > 0 and cropped.size != (out_size, out_size):
        cropped = cropped.resize((out_size, out_size), Image.Resampling.LANCZOS)
    return cropped


def _write_arkm(path: Path,
                positions: list[tuple[float, float, float]],
                normals: list[tuple[float, float, float]],
                uvs: list[tuple[float, float]],
                triangles: list[tuple[int, int, int]]) -> dict[str, Any]:
    """Write compact little-endian .arkm v1 binary mesh matching map_assets.h."""
    vcount = len(positions)
    icount = len(triangles) * 3
    if vcount == 0 or icount == 0:
        raise ValueError(f"Empty mesh cannot be written to {path}")

    xs = [p[0] for p in positions]
    ys = [p[1] for p in positions]
    zs = [p[2] for p in positions]
    bmin = (min(xs), min(ys), min(zs))
    bmax = (max(xs), max(ys), max(zs))

    flags = 0
    has_normals = len(normals) == vcount
    has_uvs = len(uvs) == vcount
    if has_normals:
        flags |= ARKM_FLAG_NORMALS
    if has_uvs:
        flags |= ARKM_FLAG_UVS

    header = struct.pack(
        "<4sIIII6f",
        ARKM_MAGIC,
        ARKM_VERSION,
        flags,
        vcount,
        icount,
        bmin[0], bmin[1], bmin[2],
        bmax[0], bmax[1], bmax[2],
    )
    assert len(header) == 44

    chunks = [header]
    chunks.append(struct.pack(f"<{vcount * 3}f", *(c for p in positions for c in p)))
    if has_normals:
        chunks.append(struct.pack(f"<{vcount * 3}f", *(c for n in normals for c in n)))
    if has_uvs:
        chunks.append(struct.pack(f"<{vcount * 2}f", *(c for u in uvs for c in u)))
    chunks.append(struct.pack(f"<{icount}i", *(idx for tri in triangles for idx in tri)))

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"".join(chunks))
    return {
        "file": path.name,
        "vertices": vcount,
        "triangles": len(triangles),
        "bounds_min": [round(x, 4) for x in bmin],
        "bounds_max": [round(x, 4) for x in bmax],
        "size": [round(bmax[i] - bmin[i], 4) for i in range(3)],
    }


def _extract_submesh(mh: MeshHandler, sub_tris: list[list[tuple[int, int, int]]],
                     sub0: int, subc: int, center_xy: bool = True,
                     keep_z_origin: bool = False) -> tuple[
                         list[tuple[float, float, float]],
                         list[tuple[float, float, float]],
                         list[tuple[float, float]],
                         list[tuple[int, int, int]],
                     ]:
    """Extract & compact vertices/normals/UVs/triangles for a MeshRenderer's static batch range."""
    raw_tris: list[tuple[int, int, int]] = []
    for s in range(sub0, min(sub0 + subc, len(sub_tris))):
        raw_tris.extend(sub_tris[s])
    if not raw_tris:
        return [], [], [], []

    remap: dict[int, int] = {}
    pos: list[tuple[float, float, float]] = []
    nrm: list[tuple[float, float, float]] = []
    uvs: list[tuple[float, float]] = []
    out_tris: list[tuple[int, int, int]] = []

    has_n = bool(mh.m_Normals)
    has_u = bool(mh.m_UV0)

    for i0, i1, i2 in raw_tris:
        remapped = []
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
            remapped.append(ni)
        out_tris.append((remapped[0], remapped[1], remapped[2]))

    if center_xy and pos:
        xs = [p[0] for p in pos]
        ys = [p[1] for p in pos]
        cx = 0.5 * (min(xs) + max(xs))
        cy = 0.5 * (min(ys) + max(ys))
        cz = 0.0 if keep_z_origin else max(p[2] for p in pos)
        pos = [(p[0] - cx, p[1] - cy, p[2] - cz) for p in pos]

    return pos, nrm, uvs, out_tris


def _find_best_face_uv(objects_info: list[dict[str, Any]], name_prefix: str,
                       normal_mode: str, preferred_mat: str,
                       albedo_img: Image.Image | None = None,
                       z_mode: str = "any") -> tuple[float, float, float, float] | None:
    """Find the cleanest OPAQUE rectangular UV patch by summing world area across UV clusters."""
    clusters: dict[tuple[int, int, int, int], list[Any]] = {}

    def _is_opaque_uv(box: tuple[float, float, float, float]) -> bool:
        if albedo_img is None:
            return True
        w, h = albedo_img.size
        x0 = max(0, min(w - 1, int(round(box[0] * w))))
        x1 = max(x0 + 2, min(w, int(round(box[2] * w))))
        y0 = max(0, min(h - 1, int(round((1.0 - box[3]) * h))))
        y1 = max(y0 + 2, min(h, int(round((1.0 - box[1]) * h))))
        crop = albedo_img.crop((x0, y0, x1, y1)).convert("RGBA")
        px = list(crop.getdata())[::max(1, (crop.width * crop.height) // 128)]
        if not px:
            return True
        mean_a = sum(c[3] for c in px) / len(px)
        return mean_a >= 230.0

    for rec in objects_info:
        nm_low = rec["name"].lower()
        if "glass" in nm_low or "patch" in nm_low or "shadow" in nm_low or "water" in nm_low:
            continue
        if name_prefix and not rec["name"].startswith(name_prefix):
            continue
        if z_mode == "highland" and not (rec["world_z_min"] < -0.15 and rec["world_z_max"] <= 0.45):
            continue
        if z_mode == "lowland" and not (-0.10 <= rec["world_z_min"] <= 0.12 and rec["size"][2] <= 0.50):
            continue
        if preferred_mat and rec["material"] and not rec["material"].startswith(preferred_mat):
            if rec.get("albedo_tex") != preferred_mat:
                continue

        pos = rec["positions"]
        nrm = rec["normals"]
        uvs = rec["uvs"]
        if not uvs:
            continue
        # Aggregate per-object top/side face UV bounds first (captures full quad tile box, not half-triangle!)
        sel_uvs: list[tuple[float, float]] = []
        tot_area = 0.0
        for i0, i1, i2 in rec["triangles"]:
            p0, p1, p2 = pos[i0], pos[i1], pos[i2]
            e1 = (p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2])
            e2 = (p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2])
            cx = e1[1] * e2[2] - e1[2] * e2[1]
            cy = e1[2] * e2[0] - e1[0] * e2[2]
            cz = e1[0] * e2[1] - e1[1] * e2[0]
            area = 0.5 * math.sqrt(cx * cx + cy * cy + cz * cz)
            if area < 0.008:
                continue
            nz = nrm[i0][2] if nrm else (cz / (2.0 * area))
            if normal_mode == "top" and nz > -0.82:
                continue
            if normal_mode == "side" and abs(nz) > 0.35:
                continue
            tot_area += area
            sel_uvs.extend((uvs[i0], uvs[i1], uvs[i2]))
        if not sel_uvs or tot_area < 0.04:
            continue
        us = [q[0] for q in sel_uvs]
        vs = [q[1] for q in sel_uvs]
        u0, u1 = max(0.0, min(us)), min(1.0, max(us))
        v0, v1 = max(0.0, min(vs)), min(1.0, max(vs))
        du, dv = u1 - u0, v1 - v0
        if du < 0.04 or dv < 0.03 or du > 0.45 or dv > 0.45:
            continue
        box = (u0, v0, u1, v1)
        if not _is_opaque_uv(box):
            continue
        aspect = min(du, dv) / max(du, dv)
        key = (int(round(u0 * 32)), int(round(v0 * 32)), int(round(u1 * 32)), int(round(v1 * 32)))
        score = tot_area * (0.35 + 0.65 * aspect)
        if key not in clusters:
            clusters[key] = [score, box]
        else:
            clusters[key][0] += score

    if not clusters:
        return None
    best = max(clusters.values(), key=lambda x: x[0])
    return best[1]


def export_pack(ab_root: Path, scene_rel: str, res_rel: str, out_dir: Path,
                preferred_mat: str = "", highland_prefix: str = "S_playground_high",
                lowland_prefix: str = "S_playground_low",
                prop_specs: list[tuple[str, str]] | None = None,
                uv_overrides: dict[str, tuple[float, float, float, float]] | None = None,
                extra_crops: dict[str, tuple[float, float, float, float]] | None = None,
                common_decals: dict[str, tuple[float, float, float, float]] | None = None,
                extra_meshes: list[tuple[str, str]] | None = None) -> dict[str, Any]:
    scene_ab = ab_root / scene_rel
    if not scene_ab.is_file():
        raise FileNotFoundError(f"Scene AB not found: {scene_ab}")

    res_path = ab_root / res_rel
    res_abs: list[Path] = []
    if res_path.is_dir():
        res_abs = sorted(res_path.glob("*.ab"))
    elif res_path.is_file():
        res_abs = [res_path]
    else:
        raise FileNotFoundError(f"Resource AB path not found: {res_path}")

    env = UnityPy.Environment()
    env.load_file(str(scene_ab))
    for rab in res_abs:
        env.load_file(str(rab))

    tex_dir = out_dir / "textures"
    mesh_dir = out_dir / "meshes"
    tex_dir.mkdir(parents=True, exist_ok=True)
    mesh_dir.mkdir(parents=True, exist_ok=True)

    # 1. Inspect Materials & parse scene MeshRenderers first so primary_mat is chosen by real terrain usage!
    materials: dict[str, dict[str, Any]] = {}
    textures_by_name: dict[str, Any] = {}
    for obj in env.objects:
        if obj.type.name == "Texture2D":
            t = obj.read()
            textures_by_name[t.m_Name] = t
        elif obj.type.name == "Material":
            m = obj.read()
            tex_map: dict[str, str] = {}
            for k, v in m.m_SavedProperties.m_TexEnvs:
                if v.m_Texture.path_id:
                    try:
                        tex_map[k] = v.m_Texture.read().m_Name
                    except Exception:
                        pass
            materials[m.m_Name] = tex_map

    # 2. Parse all scene MeshRenderers + static batch submeshes (recording raw world Z bounds!)
    mfs = {
        o.read().m_GameObject.path_id: o.read().m_Mesh.path_id
        for o in env.objects
        if o.type.name == "MeshFilter"
    }
    handlers: dict[int, tuple[MeshHandler, list[list[tuple[int, int, int]]]]] = {}
    for o in env.objects:
        if o.type.name == "Mesh":
            m = o.read()
            mh = MeshHandler(m)
            mh.process()
            handlers[o.path_id] = (mh, mh.get_triangles())

    scene_objects: list[dict[str, Any]] = []
    mat_1x1_counts: dict[str, int] = {}
    for o in env.objects:
        if o.type.name != "MeshRenderer":
            continue
        r = o.read()
        go_id = r.m_GameObject.path_id
        if not go_id:
            continue
        go = r.m_GameObject.read()
        mid = mfs.get(go_id)
        if not mid or mid not in handlers:
            continue
        mh, sub_tris = handlers[mid]
        sbi = getattr(r, "m_StaticBatchInfo", None)
        sub0 = sbi.firstSubMesh if sbi else 0
        subc = sbi.subMeshCount if sbi else len(sub_tris)
        if subc <= 0:
            continue
        mat_name = ""
        if r.m_Materials:
            try:
                mat_name = r.m_Materials[0].read().m_Name
            except Exception:
                pass
        raw_pos, nrm, uvs, tris = _extract_submesh(mh, sub_tris, sub0, subc, center_xy=False, keep_z_origin=True)
        if not raw_pos or not tris:
            continue
        rxs = [p[0] for p in raw_pos]
        rys = [p[1] for p in raw_pos]
        rzs = [p[2] for p in raw_pos]
        sx, sy, sz = max(rxs) - min(rxs), max(rys) - min(rys), max(rzs) - min(rzs)
        cx, cy, cz = 0.5 * (min(rxs) + max(rxs)), 0.5 * (min(rys) + max(rys)), max(rzs)
        pos = [(p[0] - cx, p[1] - cy, p[2] - cz) for p in raw_pos]
        albedo_of_mat = materials.get(mat_name, {}).get("_MainTex", "")
        scene_objects.append({
            "name": go.m_Name,
            "material": mat_name,
            "albedo_tex": albedo_of_mat,
            "positions": pos,
            "normals": nrm,
            "uvs": uvs,
            "triangles": tris,
            "size": (sx, sy, sz),
            "world_z_min": min(rzs),
            "world_z_max": max(rzs),
        })
        nl = mat_name.lower()
        if (0.85 <= sx <= 1.20 and 0.85 <= sy <= 1.20 and mat_name and
                "common" not in nl and "fade" not in nl and "bg" not in nl and "water" not in nl):
            weight = 3 if "playground" in go.m_Name.lower() else 1
            mat_1x1_counts[mat_name] = mat_1x1_counts.get(mat_name, 0) + weight

    primary_mat = preferred_mat
    if not primary_mat or primary_mat not in materials:
        if mat_1x1_counts:
            primary_mat = max(mat_1x1_counts.items(), key=lambda kv: kv[1])[0]
        else:
            for name, tmap in sorted(materials.items()):
                nl = name.lower()
                if "_MainTex" in tmap and "_BumpMap" in tmap and "common" not in nl and "fade" not in nl:
                    primary_mat = name
                    break
            if not primary_mat and materials:
                primary_mat = next(iter(materials))

    primary_tmap = materials.get(primary_mat, {})
    albedo_name = primary_tmap.get("_MainTex", "")
    normal_name = primary_tmap.get("_BumpMap", "")
    metallic_name = primary_tmap.get("_MetallicGlossMap", "")
    emission_name = primary_tmap.get("_EmissionMap", "")

    albedo_img: Image.Image | None = None
    normal_img: Image.Image | None = None
    metallic_img: Image.Image | None = None
    has_emission = False

    if albedo_name and albedo_name in textures_by_name:
        albedo_img = textures_by_name[albedo_name].image.convert("RGBA")
        albedo_img.save(tex_dir / "atlas_D.png")
    if normal_name and normal_name in textures_by_name:
        normal_img = _decode_normal_map_to_canonical_rgb(textures_by_name[normal_name].image)
        normal_img.save(tex_dir / "atlas_N.png")
    if metallic_name and metallic_name in textures_by_name:
        metallic_img = textures_by_name[metallic_name].image.convert("RGBA")
        metallic_img.save(tex_dir / "atlas_M.png")
    if emission_name and emission_name in textures_by_name:
        em_img = textures_by_name[emission_name].image.convert("RGBA")
        extrema = em_img.getextrema()
        if any(e[1] > 16 for e in extrema[:3]):
            em_img.save(tex_dir / "atlas_E.png")
            has_emission = True

    def _same_atlas(obj: dict[str, Any]) -> bool:
        if not primary_mat:
            return True
        if obj["material"] == primary_mat:
            return True
        return bool(albedo_name and obj.get("albedo_tex") == albedo_name)

    # 3. Auto-crop intact-border tileable surface textures (albedo + normal + metallic!)
    ov = uv_overrides or {}
    uv_boxes: dict[str, tuple[float, float, float, float] | None] = {
        "highland_top": ov.get("highland_top") or _find_best_face_uv(scene_objects, "", "top", albedo_name or primary_mat, albedo_img, z_mode="highland"),
        "lowland_road": ov.get("lowland_road") or _find_best_face_uv(scene_objects, "", "top", albedo_name or primary_mat, albedo_img, z_mode="lowland"),
        "cliff": ov.get("cliff") or _find_best_face_uv(scene_objects, "", "side", albedo_name or primary_mat, albedo_img, z_mode="highland"),
    }
    if uv_boxes["cliff"] is None:
        uv_boxes["cliff"] = _find_best_face_uv(scene_objects, "", "side", albedo_name or primary_mat, albedo_img, z_mode="any")
    if uv_boxes["highland_top"] is None:
        uv_boxes["highland_top"] = uv_boxes["lowland_road"]
    if uv_boxes["cliff"] is None:
        uv_boxes["cliff"] = uv_boxes["highland_top"]

    exported_textures: dict[str, dict[str, str]] = {}
    for slot, box in uv_boxes.items():
        if box is None or albedo_img is None:
            continue
        # Keep intact tile grout borders (inset_px=0) so stone tile seams stay crisp!
        crop_d = _crop_uv_rect(albedo_img, box, inset_px=0, out_size=256)
        crop_d.save(tex_dir / f"{slot}.png")
        rec: dict[str, str] = {"texture_path": f"textures/{slot}.png"}
        if normal_img is not None:
            crop_n = _crop_uv_rect(normal_img, box, inset_px=0, out_size=256)
            crop_n.save(tex_dir / f"{slot}_N.png")
            rec["normal_path"] = f"textures/{slot}_N.png"
        if metallic_img is not None:
            crop_m = _crop_uv_rect(metallic_img, box, inset_px=0, out_size=256)
            crop_m.save(tex_dir / f"{slot}_M.png")
            rec["metallic_path"] = f"textures/{slot}_M.png"
        exported_textures[slot] = rec

    # 3b. Optional extra tile variants (intact borders inset_px=0!) & auto common crack decal
    if extra_crops and albedo_img is not None:
        for slot, box in extra_crops.items():
            crop_d = _crop_uv_rect(albedo_img, box, inset_px=0, out_size=256)
            crop_d.save(tex_dir / f"{slot}.png")
            rec = {"texture_path": f"textures/{slot}.png"}
            if normal_img is not None:
                crop_n = _crop_uv_rect(normal_img, box, inset_px=0, out_size=256)
                crop_n.save(tex_dir / f"{slot}_N.png")
                rec["normal_path"] = f"textures/{slot}_N.png"
            if metallic_img is not None:
                crop_m = _crop_uv_rect(metallic_img, box, inset_px=0, out_size=256)
                crop_m.save(tex_dir / f"{slot}_M.png")
                rec["metallic_path"] = f"textures/{slot}_M.png"
            exported_textures[slot] = rec

    common_img = None
    for tname, tobj in textures_by_name.items():
        if "common_d" in tname.lower():
            common_img = tobj.image.convert("RGBA")
            common_img.save(tex_dir / "common_D.png")
            break
    if common_img is not None:
        if common_decals:
            for dslot, box in common_decals.items():
                crop_d = _crop_uv_rect(common_img, box, inset_px=1, out_size=256)
                crop_d.save(tex_dir / f"{dslot}.png")
                exported_textures[dslot] = {"texture_path": f"textures/{dslot}.png"}
        else:
            # Auto-extract S_patch cracked floor decal UV directly from the scene's patch mesh!
            patch_objs = [o for o in scene_objects if "patch" in o["name"].lower() and o["uvs"]]
            pbox = None
            if patch_objs:
                uvs = patch_objs[0]["uvs"]
                us = [q[0] for q in uvs]; vs = [q[1] for q in uvs]
                u0, u1 = max(0.0, min(us)), min(1.0, max(us))
                v0, v1 = max(0.0, min(vs)), min(1.0, max(vs))
                if (u1 - u0) > 0.10 and (v1 - v0) > 0.10:
                    pbox = (u0, v0, u1, v1)
            if pbox is not None:
                crop_d = _crop_uv_rect(common_img, pbox, inset_px=1, out_size=256)
                crop_d.save(tex_dir / "decal_crack_cutout.png")
                exported_textures["decal_crack_cutout"] = {"texture_path": "textures/decal_crack_cutout.png"}

    # 4. Geometry-driven 1x1 3D tile discovery (highland_pad + up to 4 distinct lowland_tile_* + edge_rail!)
    exported_meshes: dict[str, dict[str, Any]] = {}

    def _obj_uv_sig(obj: dict[str, Any]) -> tuple[int, int, int, int]:
        if not obj["uvs"]:
            return (0, 0, 0, 0)
        us = [q[0] for q in obj["uvs"]]; vs = [q[1] for q in obj["uvs"]]
        return (int(round(min(us) * 16)), int(round(min(vs) * 16)),
                int(round(max(us) * 16)), int(round(max(vs) * 16)))

    def _is_valid_1x1(obj: dict[str, Any]) -> bool:
        nl = obj["name"].lower()
        return (
            _same_atlas(obj)
            and "glass" not in nl and "patch" not in nl and "shadow" not in nl
            and 0.85 <= obj["size"][0] <= 1.20
            and 0.85 <= obj["size"][1] <= 1.20
        )

    high_cands = [
        o for o in scene_objects
        if _is_valid_1x1(o)
        and -0.95 <= o["world_z_min"] <= -0.18
        and o["world_z_max"] <= 0.40
        and o["size"][2] <= 1.10
    ]
    if high_cands:
        # Prefer playground highground blocks with clean 1x1 footprint and rich sculpted bevel detail
        high_cands.sort(key=lambda o: (
            "outworld" in o["name"].lower(),
            abs(o["size"][0] - 1.0) + abs(o["size"][1] - 1.0) > 0.10,
            -len(o["triangles"]),
        ))
        chosen = high_cands[0]
        meta = _write_arkm(
            mesh_dir / "highland_pad.arkm",
            chosen["positions"], chosen["normals"], chosen["uvs"], chosen["triangles"],
        )
        meta["source_object"] = chosen["name"]
        exported_meshes["highland_pad"] = meta

    low_cands = [
        o for o in scene_objects
        if _is_valid_1x1(o)
        and "outworld" not in o["name"].lower()
        and -0.08 <= o["world_z_min"] <= 0.12
        and o["size"][2] <= 0.45
    ]
    # Deduplicate sculpted 1x1 road slabs by UV signature (skip hyper-complex unique hero grilles > 120 tris)
    low_cands.sort(key=lambda o: (len(o["triangles"]) > 120, abs(o["size"][0] - 1.0) + abs(o["size"][1] - 1.0), -len(o["triangles"])))
    lowland_tile_keys: list[str] = []
    seen_low_sigs: set[tuple[int, int, int, int]] = set()
    for obj in low_cands:
        sig = _obj_uv_sig(obj)
        if sig in seen_low_sigs:
            continue
        seen_low_sigs.add(sig)
        idx = len(lowland_tile_keys)
        kname = f"lowland_tile_{idx}"
        meta = _write_arkm(
            mesh_dir / f"{kname}.arkm",
            obj["positions"], obj["normals"], obj["uvs"], obj["triangles"],
        )
        meta["source_object"] = obj["name"]
        exported_meshes[kname] = meta
        lowland_tile_keys.append(kname)
        if len(lowland_tile_keys) >= 4:
            break
    if lowland_tile_keys:
        # Also keep ground_tile.arkm alias pointing to variant 0
        (mesh_dir / "ground_tile.arkm").write_bytes((mesh_dir / f"{lowland_tile_keys[0]}.arkm").read_bytes())

    # Auto-discover a 1-tile modular edge rail / parapet (zero naming hardcoding!)
    rail_cands = [
        o for o in scene_objects
        if _same_atlas(o)
        and "shadow" not in o["name"].lower()
        and min(o["size"][0], o["size"][1]) <= 0.35
        and 0.80 <= max(o["size"][0], o["size"][1]) <= 1.50
        and 0.18 <= o["size"][2] <= 0.65
        and o["world_z_min"] >= -0.60
    ]
    if rail_cands:
        rail_cands.sort(key=lambda o: (abs(max(o["size"][0], o["size"][1]) - 1.0), -len(o["triangles"])))
        chosen = rail_cands[0]
        meta = _write_arkm(
            mesh_dir / "edge_rail.arkm",
            chosen["positions"], chosen["normals"], chosen["uvs"], chosen["triangles"],
        )
        meta["source_object"] = chosen["name"]
        exported_meshes["edge_rail"] = meta

    # 4b. Optional exact named extra 3D meshes (e.g. glass bridge tile, ornate floor grille, ornaments)
    if extra_meshes:
        for slug, exact_name in extra_meshes:
            match = next((o for o in scene_objects if o["name"] == exact_name), None)
            if not match:
                match = next((o for o in scene_objects if o["name"].startswith(exact_name)), None)
            if match:
                meta = _write_arkm(
                    mesh_dir / f"{slug}.arkm",
                    match["positions"], match["normals"], match["uvs"], match["triangles"],
                )
                meta["source_object"] = match["name"]
                exported_meshes[slug] = meta

    # 5. Export representative 3D outworld props/landmarks as .arkm v1
    specs = prop_specs
    if not specs:
        # Auto-discover up to 6 distinct S_outworld_* prefixes using the primary material
        seen_p: list[str] = []
        for obj in scene_objects:
            if not obj["name"].startswith("S_outworld_"):
                continue
            if primary_mat and obj["material"] and not obj["material"].startswith(primary_mat):
                continue
            base = re.sub(r"\d+$", "", obj["name"])
            if base not in seen_p:
                seen_p.append(base)
        specs = [(p.replace("S_outworld_", "").lower(), p) for p in seen_p[:6]]

    for slug, pref in specs:
        cands = [
            obj for obj in scene_objects
            if obj["name"].startswith(pref)
            and (not primary_mat or not obj["material"] or obj["material"].startswith(primary_mat))
        ]
        if not cands:
            continue
        # Pick compact landmark (not giant 10-tile background sprawl if smaller variant exists)
        cands.sort(key=lambda o: (max(o["size"][0], o["size"][1]) > 4.0, -len(o["triangles"])))
        chosen = cands[0]
        meta = _write_arkm(
            mesh_dir / f"prop_{slug}.arkm",
            chosen["positions"], chosen["normals"], chosen["uvs"], chosen["triangles"],
        )
        meta["source_object"] = chosen["name"]
        exported_meshes[f"prop_{slug}"] = meta

    # 6. Write 100% coordinate-free reusable theme.json (manifest_snippet.json)
    atlas_mat: dict[str, Any] = {
        "texture_path": "textures/atlas_D.png",
        "bump_scale": 1.0,
        "glossiness": 0.28,
        "metallic": 0.02,
    }
    if normal_img is not None:
        atlas_mat["normal_path"] = "textures/atlas_N.png"
    if metallic_img is not None:
        atlas_mat["metallic_path"] = "textures/atlas_M.png"
        atlas_mat["glossiness"] = 0.72
    if has_emission:
        atlas_mat["emission_path"] = "textures/atlas_E.png"
        atlas_mat["emission_color"] = [0.55, 0.55, 0.55]

    surfaces_cfg: dict[str, Any] = {}
    if "highland_top" in exported_textures:
        surfaces_cfg["highland_top"] = {**exported_textures["highland_top"], "bump_scale": 0.9, "glossiness": 0.24}
        surfaces_cfg["highland_forbidden"] = {
            **exported_textures["highland_top"],
            "bump_scale": 0.9,
            "glossiness": 0.20,
            "tint": [0.92, 0.92, 0.94],
        }
    if "lowland_road" in exported_textures:
        surfaces_cfg["lowland_road"] = {**exported_textures["lowland_road"], "bump_scale": 0.9, "glossiness": 0.24}
        surfaces_cfg["lowland_floor"] = {**exported_textures["lowland_road"], "bump_scale": 0.9, "glossiness": 0.20, "tint": [0.92, 0.92, 0.94]}
    if "cliff" in exported_textures:
        surfaces_cfg["highland_cliff"] = {**exported_textures["cliff"], "bump_scale": 1.0, "glossiness": 0.16}
        surfaces_cfg["outer_skirt"] = {**exported_textures["cliff"], "bump_scale": 0.9, "glossiness": 0.14}

    tile_meshes_cfg: dict[str, Any] = {"keep_base_plateau": True}
    if "highland_pad" in exported_meshes:
        tile_meshes_cfg["highland_deployable"] = {
            "mesh_path": "meshes/highland_pad.arkm",
            "material": atlas_mat,
            "xy_fit": 1.0,
            "fit_to_tile_height": True,
            "z_offset": -0.002,
            "cast_shadows": True,
        }

    tile_key_styles_cfg: dict[str, Any] = {}
    if lowland_tile_keys:
        tile_key_styles_cfg["tile_road"] = {
            "mesh_variants": [
                {
                    "mesh_path": f"meshes/{k}.arkm",
                    "material": atlas_mat,
                    "xy_fit": 1.0,
                    "z_scale": 1.0,
                    "z_offset": 0.0,
                    "cast_shadows": False,
                }
                for k in lowland_tile_keys
            ]
        }
    if "decal_crack_cutout" in exported_textures:
        tile_key_styles_cfg["tile_floor"] = {
            "decal": {
                "texture_path": "textures/decal_crack_cutout.png",
                "blend_mode": "cutout",
                "alpha_cutoff": 0.45,
                "size": 0.86,
                "z_offset": -0.008,
                "glossiness": 0.15,
            }
        }

    edge_trims_cfg: list[dict[str, Any]] = []
    if "edge_rail" in exported_meshes:
        edge_trims_cfg.append({
            "name": "auto_perimeter_rail",
            "match": "arena_outer",
            "align": "base_on_surface",
            "mesh_path": "meshes/edge_rail.arkm",
            "material": atlas_mat,
            "length_fit": 1.02,
            "thickness_scale": 1.0,
            "z_scale": 1.0,
            "outward_offset": 0.48,
            "z_offset": 0.0,
            "exclude_tile_keys": ["tile_start", "tile_end", "tile_flystart"],
        })

    manifest_snippet = {
        "enabled": True,
        "asset_root": str(out_dir.resolve()),
        "void_policy": "auto_outer_forbidden",
        "lighting_mode": "scene_native",
        "top_uv_scale": 1.0,
        "cliff_uv_scale": 1.0,
        "grid_lines_enabled": False,
        "albedo_gain": 1.02,
        "surfaces": surfaces_cfg,
        "tile_meshes": tile_meshes_cfg,
        "tile_key_styles": tile_key_styles_cfg,
        "edge_trims": edge_trims_cfg,
        "props": [],
    }
    (out_dir / "manifest_snippet.json").write_text(
        json.dumps(manifest_snippet, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    summary = {
        "out_dir": str(out_dir.resolve()),
        "primary_material": primary_mat,
        "albedo_atlas": albedo_name,
        "normal_atlas": normal_name,
        "metallic_atlas": metallic_name or None,
        "emission_atlas": emission_name if has_emission else None,
        "uv_boxes": {k: ([round(x, 4) for x in v] if v else None) for k, v in uv_boxes.items()},
        "exported_textures": exported_textures,
        "exported_meshes": exported_meshes,
    }
    (out_dir / "export_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Export Arknights map textures & .arkm 3D meshes")
    parser.add_argument("--preset", choices=sorted(PRESETS.keys()), help="Built-in scene preset")
    parser.add_argument("--scene", help="Relative scene AB path under AB/Windows")
    parser.add_argument("--res", help="Relative map resource AB file or directory under AB/Windows")
    parser.add_argument("--material", default="", help="Preferred material name (e.g. MT_Latelan)")
    parser.add_argument("--ab-root", default=None, help="Explicit StreamingAssets/AB/Windows directory")
    parser.add_argument("--out", required=True, help="Output directory for portable asset pack")
    args = parser.parse_args()

    _install_lz4ak_decoder()
    ab_root = _resolve_ab_root(args.ab_root)

    if args.preset:
        p = PRESETS[args.preset]
        scene_rel = args.scene or p["scene"]
        res_rel = args.res or p["res"]
        mat = args.material or p["material"]
        h_pref = p["highland_prefix"]
        l_pref = p["lowland_prefix"]
        props = p["props"]
        uv_ov = p.get("uv_overrides") or {}
        extra_crops = p.get("extra_crops") or {}
        common_decals = p.get("common_decals") or {}
        extra_meshes = p.get("extra_meshes") or []
    else:
        if not args.scene or not args.res:
            parser.error("Provide --preset or both --scene and --res")
        scene_rel = args.scene
        res_rel = args.res
        mat = args.material
        h_pref = "S_playground_high"
        l_pref = "S_playground_low"
        props = None
        uv_ov = {}
        extra_crops = {}
        common_decals = {}
        extra_meshes = []

    summary = export_pack(
        ab_root=ab_root,
        scene_rel=scene_rel,
        res_rel=res_rel,
        out_dir=Path(args.out),
        preferred_mat=mat,
        highland_prefix=h_pref,
        lowland_prefix=l_pref,
        prop_specs=props,
        uv_overrides=uv_ov,
        extra_crops=extra_crops,
        common_decals=common_decals,
        extra_meshes=extra_meshes,
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
