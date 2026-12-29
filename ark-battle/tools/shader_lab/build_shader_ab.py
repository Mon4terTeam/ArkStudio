#!/usr/bin/env python3
"""
Compile `ark_scene_realtime_lights.hlsl` via Microsoft `d3dcompiler_47.dll` (`fxc_mini.exe`)
and pack a 100% spec-compliant Unity 2021.3.39f1 DX11 Shader AssetBundle (`ark_scene_realtime_lights.ab`)
with shader name `"ArkCustom/SceneRealtimeLights"`.

Every ConstantBuffer, variable offset, array size, texture slot, sampler slot, and vertex
input channel is automatically reflected directly from the compiled DXBC `RDEF` & `ISGN` chunks.
"""
from __future__ import annotations

import concurrent.futures
import copy
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys
from typing import Any

import lz4.block
import UnityPy

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
ARK_BATTLE = REPO_ROOT / "ark-battle"
LAB_DIR = pathlib.Path(__file__).resolve().parent
HLSL_PATH = LAB_DIR / "ark_scene_realtime_lights.hlsl"
FXC_MINI = LAB_DIR / "fxc_mini.exe"
OUT_AB = ARK_BATTLE / "assets/shaders/ark_scene_realtime_lights.ab"
TMP_DIR = ARK_BATTLE / "state/tmp_qa/shader_build"

sys.path.insert(0, str(ARK_BATTLE / "src"))
sys.path.insert(0, str(ARK_BATTLE / "tools/theme_adapters"))
from arkbattle.wine_runner import discover_wine_runtime  # noqa: E402
import scene_importer as si
si.ema._install_lz4ak_decoder()
import verify_gallery_pipeline as vgp

UNITY_SUBPROG_VER = 202012090  # Unity 2021.3


# ---------------------------------------------------------------------------
# Minimal DXBC RDEF + ISGN Reflection Parser
# ---------------------------------------------------------------------------
def _cstr(buf: bytes, off: int) -> str:
    end = buf.find(b"\x00", off)
    return buf[off:end].decode("ascii", errors="replace") if end >= 0 else ""


def parse_dxbc(dxbc: bytes) -> dict[str, Any]:
    assert dxbc[:4] == b"DXBC", "Not a DXBC blob"
    chunk_cnt = struct.unpack_from("<I", dxbc, 28)[0]
    chunks: dict[bytes, bytes] = {}
    for i in range(chunk_cnt):
        coff = struct.unpack_from("<I", dxbc, 32 + i * 4)[0]
        magic = dxbc[coff : coff + 4]
        clen = struct.unpack_from("<I", dxbc, coff + 4)[0]
        chunks[magic] = dxbc[coff + 8 : coff + 8 + clen]

    # Parse RDEF
    cbuffers: list[dict[str, Any]] = []
    bindings: list[dict[str, Any]] = []
    if b"RDEF" in chunks:
        rdef = chunks[b"RDEF"]
        cb_cnt, cb_off, rb_cnt, rb_off = struct.unpack_from("<4I", rdef, 0)
        for i in range(cb_cnt):
            bo = cb_off + i * 24
            name_off, var_cnt, var_off, cb_size, cb_flags, cb_type = struct.unpack_from("<6I", rdef, bo)
            cb_name = _cstr(rdef, name_off)
            vars_list = []
            for j in range(var_cnt):
                vo = var_off + j * 24  # SM 4.0 RDEF variable struct is 24 bytes
                v_name_off, v_start, v_size, v_flags, v_type_off, v_def_off = struct.unpack_from("<6I", rdef, vo)
                v_name = _cstr(rdef, v_name_off)
                t_class, t_type, t_rows, t_cols, t_elems, t_members, t_moff = struct.unpack_from("<7H", rdef, v_type_off)
                # Only include variables actually used (or all vars in $Globals)
                vars_list.append({
                    "name": v_name,
                    "offset": v_start,
                    "size": v_size,
                    "flags": v_flags,
                    "class": t_class,  # 0=scalar, 1=vector, 2=mat_rows, 3=mat_cols
                    "type": t_type,    # 3=float, 2=int
                    "rows": t_rows,
                    "cols": t_cols,
                    "elements": t_elems,
                })
            cbuffers.append({"name": cb_name, "size": cb_size, "vars": vars_list})

        for i in range(rb_cnt):
            bo = rb_off + i * 32
            (
                r_name_off,
                r_type,       # 0=CBuffer, 2=Texture, 3=Sampler
                r_ret_type,
                r_dim,        # 4=2D, 8=Cube
                r_num_samples,
                r_bind_point,
                r_bind_count,
                r_flags,
            ) = struct.unpack_from("<8I", rdef, bo)
            bindings.append({
                "name": _cstr(rdef, r_name_off),
                "type": r_type,
                "dim": r_dim,
                "slot": r_bind_point,
                "count": r_bind_count,
            })

    # Parse ISGN (for Vertex Shader input channels)
    inputs: list[dict[str, Any]] = []
    if b"ISGN" in chunks:
        isgn = chunks[b"ISGN"]
        el_cnt = struct.unpack_from("<I", isgn, 0)[0]
        for i in range(el_cnt):
            eo = 8 + i * 24
            s_name_off, s_idx, sys_val, comp_type, reg, mask_rw = struct.unpack_from("<5IH", isgn, eo)
            inputs.append({
                "semantic": _cstr(isgn, s_name_off).upper(),
                "index": s_idx,
                "register": reg,
            })

    return {"cbuffers": cbuffers, "bindings": bindings, "inputs": inputs}


# ---------------------------------------------------------------------------
# Unity 2021.3 ParameterBlob + SubProgram Binary Encoders
# ---------------------------------------------------------------------------
def _aligned_str(s: str) -> bytes:
    b = s.encode("utf-8")
    pad = (4 - (len(b) % 4)) % 4
    return struct.pack("<I", len(b)) + b + (b"\x00" * pad)


_BUILTIN_CBS = {"UnityPerCamera", "UnityPerDraw", "UnityPerFrame", "UnityLighting"}
_BUILTIN_CB_SIZES = {
    "UnityPerCamera": 144,
    "UnityPerDraw": 512,
    "UnityPerFrame": 368,
    "UnityLighting": 640,
}


def encode_param_blob(refl: dict[str, Any]) -> bytes:
    """Encode Unity 2021.3 ShaderSubProgram ParameterBlob (version 202012090)."""
    out = bytearray()
    out += struct.pack("<I", UNITY_SUBPROG_VER)

    # ConstantBuffers list: entry[0] is always the empty/default CB ("", size=0, vars=0, structs=0)
    cbs = refl["cbuffers"]
    out += struct.pack("<I", len(cbs) + 1)
    # Entry 0 (empty)
    out += struct.pack("<4I", 0, 0, 0, 0)

    for cb in cbs:
        cname = cb["name"]
        csize = _BUILTIN_CB_SIZES.get(cname, cb["size"])
        out += _aligned_str(cname)
        out += struct.pack("<I", csize)
        # Skip padding variables `_Pad*`; emit ONLY actually used/real shader variables!
        vlist = [v for v in cb["vars"] if not v["name"].startswith("_Pad")]
        out += struct.pack("<I", len(vlist))
        for v in vlist:
            # Unity ParameterType: 0=float, 1=int, 2=half
            u_type = 1 if v["type"] == 2 else 0
            # Matrix vs Vector/Scalar
            is_mat = v["class"] in (2, 3)
            rows = v["rows"] if is_mat else 1
            cols = v["cols"] if is_mat else max(v["rows"], v["cols"])
            # Unity 2021.3 ParameterBlob var entry (verified on StandardDirectional):
            #   aligned_str(name)
            #   uint32 datatype (0=float, 1=int)
            #   uint32 rows (1 for vec/scalar, 4 for mat4x4)
            #   uint32 cols (1..4)
            #   uint32 is_matrix (0=scalar/vec, 1=matrix)
            #   uint32 array_size (0 for non-array, N for array[N])
            #   uint32 byte_offset
            out += _aligned_str(v["name"])
            out += struct.pack(
                "<6I",
                u_type,
                rows,
                cols,
                1 if is_mat else 0,
                v["elements"],
                v["offset"],
            )
        # struct_count = 0
        out += struct.pack("<I", 0)

    # Resource bindings: textures (res_type=0) + constant buffer bindings (res_type=1)
    tex_bindings = [b for b in refl["bindings"] if b["type"] == 2]
    samp_by_name = {b["name"]: b["slot"] for b in refl["bindings"] if b["type"] == 3}
    cb_bindings = [b for b in refl["bindings"] if b["type"] == 0]

    total_res = len(tex_bindings) + len(cb_bindings)
    out += struct.pack("<I", total_res)

    for tb in tex_bindings:
        # Match sampler_<TexName> if present, else same slot
        s_slot = samp_by_name.get("sampler" + tb["name"], samp_by_name.get(tb["name"], tb["slot"]))
        # Unity TextureDimension in paramBlob: 4=2D, 8=Cube (matches D3D_SRV_DIMENSION!)
        dim = 8 if tb["dim"] == 9 else 4
        out += _aligned_str(tb["name"])
        out += struct.pack("<4I", 0, tb["slot"], s_slot, dim)

    for cb_b in cb_bindings:
        out += _aligned_str(cb_b["name"])
        out += struct.pack("<3I", 1, cb_b["slot"], 0)

    return bytes(out)


# Unity ShaderChannel -> VertexComponent mapping (verified from StandardRealtimeShadow)
_SEMANTIC_TO_CHANNEL = {
    ("POSITION", 0): (0, 0),
    ("NORMAL", 0): (1, 1),
    ("TANGENT", 0): (2, 2),
    ("COLOR", 0): (3, 3),
    ("TEXCOORD", 0): (4, 5),
    ("TEXCOORD", 1): (5, 6),
}


def encode_subprogram_blob(
    dxbc: bytes,
    refl: dict[str, Any],
    is_vertex: bool,
    keywords: list[str],
) -> bytes:
    """Encode Unity 2021.3 DX11 ShaderSubProgram blob (version 202012090)."""
    out = bytearray()
    gpu_prog_type = 15 if is_vertex else 17  # 15=DX11VertexSM40, 17=DX11PixelSM40

    # Stats (informational)
    tex_slots = [b["slot"] for b in refl["bindings"] if b["type"] == 2]
    cb_slots = [b["slot"] for b in refl["bindings"] if b["type"] == 0]
    samp_slots = [b["slot"] for b in refl["bindings"] if b["type"] == 3]

    max_tex = (max(tex_slots) + 1) if tex_slots else 0
    max_cb = (max(cb_slots) + 1) if cb_slots else 0
    max_samp = (max(samp_slots) + 1) if samp_slots else 0

    # Header: version, gpuProgramType, statsALU, statsTEX, statsFlow, statsTempReg
    out += struct.pack("<6I", UNITY_SUBPROG_VER, gpu_prog_type, 64, max_tex, 1, 8)
    # Keywords array
    out += struct.pack("<I", len(keywords))
    for kw in keywords:
        out += _aligned_str(kw)

    # 38-byte Unity DX11 prefix + raw DXBC
    prefix38 = struct.pack("<4B", 2, max_tex, max_cb, max_samp) + (b"\x00" * 34)
    prog_code = prefix38 + dxbc
    out += struct.pack("<I", len(prog_code))
    out += prog_code
    # 4-byte align after prog_code
    pad = (4 - (len(prog_code) % 4)) % 4
    out += b"\x00" * pad

    # Trailing channel bindings (for VS) or 2 zero uint32s (for PS)
    if is_vertex:
        pairs = []
        src_map = 0
        for inp in sorted(refl["inputs"], key=lambda x: x["register"]):
            key = (inp["semantic"], inp["index"])
            if key in _SEMANTIC_TO_CHANNEL:
                ch, dst = _SEMANTIC_TO_CHANNEL[key]
                src_map |= (1 << ch)
                pairs.append((ch, dst))
        out += struct.pack("<II", src_map, len(pairs))
        for ch, dst in pairs:
            out += struct.pack("<II", ch, dst)
    else:
        out += struct.pack("<II", 0, 0)

    return bytes(out)


_MIN_MS_D3DCOMPILER_BYTES = 2_000_000
_RE_DCL_TEMPS = re.compile(r"^\s*dcl_temps\s+(\d+)\b", re.IGNORECASE | re.MULTILINE)
_RE_DCL_CB0_DYN = re.compile(
    r"^\s*dcl_constantbuffer\s+cb0\[\d+\]\s*,\s*dynamicindexed\b",
    re.IGNORECASE | re.MULTILINE,
)


def _find_ms_d3dcompiler_dll() -> pathlib.Path:
    """Locate genuine Microsoft 64-bit d3dcompiler_47.dll (refuses Wine builtin stubs)."""
    candidates: list[pathlib.Path] = []
    env_override = os.environ.get("ARK_D3DCOMPILER_DLL", "").strip()
    if env_override:
        candidates.append(pathlib.Path(env_override).expanduser())
    if str(ARK_BATTLE / "src") not in sys.path:
        sys.path.insert(0, str(ARK_BATTLE / "src"))
    try:
        from arkstudio.core.runtime_paths import resolve_client_dir

        client_dir = resolve_client_dir()
        if client_dir is not None:
            candidates.extend([
                client_dir / "d3dcompiler_47.dll",
                client_dir / "CefView/d3dcompiler_47.dll",
            ])
    except Exception:
        pass
    for path in candidates:
        if path.is_file() and path.stat().st_size >= _MIN_MS_D3DCOMPILER_BYTES:
            return path.resolve()
    raise FileNotFoundError(
        "Genuine Microsoft x64 d3dcompiler_47.dll (>= 2 MB) not found. "
        "Wine's builtin vkd3d-shader is strictly forbidden because it lowers dynamic cbuffer "
        "arrays into 1300+ register spills. Set ARK_D3DCOMPILER_DLL or ARKSTUDIO_CLIENT_DIR "
        "pointing to your official Arknights PC client."
    )


def _stage_fxc_toolchain() -> tuple[str, pathlib.Path, dict[str, str]]:
    """Stage fxc_mini.exe + genuine Microsoft d3dcompiler_47.dll side-by-side so Windows DLL search loads native first."""
    wine_bin, _wineserver, _dxmt = discover_wine_runtime()
    ms_dll = _find_ms_d3dcompiler_dll()
    stage_dir = TMP_DIR / "fxc_bin"
    stage_dir.mkdir(parents=True, exist_ok=True)
    staged_exe = stage_dir / "fxc_mini.exe"
    staged_dll = stage_dir / "d3dcompiler_47.dll"
    shutil.copy2(FXC_MINI, staged_exe)
    shutil.copy2(ms_dll, staged_dll)
    env_w = os.environ.copy()
    env_w["WINEDEBUG"] = "-all"
    env_w["WINEPREFIX"] = str(ARK_BATTLE / "wineprefix")
    # Force native d3dcompiler_47.dll (fail loudly instead of falling back to Wine's buggy vkd3d-shader)
    # and disable GUI/audio drivers so build runs 100% silently and headlessly.
    env_w["WINEDLLOVERRIDES"] = "d3dcompiler_47=n;winemac.drv=;winecoreaudio.drv="
    print(f"[shader_lab] Toolchain: wine={wine_bin}, d3dcompiler_47={ms_dll} ({ms_dll.stat().st_size:,} bytes)")
    return wine_bin, staged_exe, env_w


def _verify_dxbc_invariants(label: str, dxbc: bytes, disasm: str, *, is_pixel: bool) -> dict[str, Any]:
    """Hard build-time invariants preventing vkd3d-shader spill regressions."""
    if "Microsoft (R) HLSL Shader Compiler" not in disasm:
        raise RuntimeError(
            f"HARD INVARIANT VIOLATED ({label}): shader was NOT compiled by Microsoft HLSL Shader Compiler!"
        )
    if "dcl_indexabletemp" in disasm.lower():
        raise RuntimeError(
            f"HARD INVARIANT VIOLATED ({label}): shader contains dcl_indexableTemp (per-pixel DRAM spill)!"
        )
    m_temps = _RE_DCL_TEMPS.search(disasm)
    temps = int(m_temps.group(1)) if m_temps else 0
    if temps > 64:
        raise RuntimeError(
            f"HARD INVARIANT VIOLATED ({label}): dcl_temps={temps} (> 64); excessive register pressure!"
        )
    if is_pixel and not _RE_DCL_CB0_DYN.search(disasm):
        raise RuntimeError(
            f"HARD INVARIANT VIOLATED ({label}): pixel shader missing 'dcl_constantbuffer CB0[...], dynamicIndexed'!"
        )
    return {"bytes": len(dxbc), "temps": temps, "asm_lines": disasm.count("\n")}


def compile_hlsl(
    wine_bin: str,
    staged_exe: pathlib.Path,
    env_w: dict[str, str],
    entry: str,
    target: str,
    defines: list[str],
    out_path: pathlib.Path,
) -> tuple[bytes, dict[str, Any]]:
    cmd = [wine_bin, str(staged_exe), "compile", str(HLSL_PATH), entry, target, str(out_path), *defines]
    res = subprocess.run(cmd, env=env_w, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"HLSL compile failed ({entry} {target} {defines}):\n{res.stdout}\n{res.stderr}")
    dxbc = out_path.read_bytes()
    dis_res = subprocess.run(
        [wine_bin, str(staged_exe), "disasm", str(out_path)],
        env=env_w,
        capture_output=True,
        text=True,
    )
    if dis_res.returncode != 0:
        raise RuntimeError(f"DXBC disasm failed ({entry} {target} {defines}):\n{dis_res.stdout}\n{dis_res.stderr}")
    stats = _verify_dxbc_invariants(
        f"{entry}:{target}:{','.join(defines) or 'base'}",
        dxbc,
        dis_res.stdout,
        is_pixel=target.startswith("ps_"),
    )
    return dxbc, stats


def build() -> pathlib.Path:
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    OUT_AB.parent.mkdir(parents=True, exist_ok=True)
    wine_bin, staged_exe, env_w = _stage_fxc_toolchain()

    # Compile 1 Vertex Shader + 32 Fragment variants in parallel:
    # (SHADOWS_SCREEN [global] x _ALPHATEST_ON x _NORMALMAP x _METALLICGLOSSMAP x _EMISSION [local])
    print("[shader_lab] Compiling Vertex Shader (vs_4_0)...")
    vs_dxbc, vs_stats = compile_hlsl(
        wine_bin, staged_exe, env_w, "VSMain", "vs_4_0", ["ARK_VS_ONLY"], TMP_DIR / "ark_rt_vs.dxbc"
    )
    vs_refl = parse_dxbc(vs_dxbc)
    vs_globals_vars = sum(
        len([v for v in cb["vars"] if not v["name"].startswith("_Pad")])
        for cb in vs_refl["cbuffers"] if cb["name"] == "$Globals"
    )
    if vs_globals_vars > 21:
        raise RuntimeError(f"HARD INVARIANT VIOLATED: VS $Globals has {vs_globals_vars} vars (> 21)!")
    print(
        f"  VS: {len(vs_dxbc)} bytes, dcl_temps={vs_stats['temps']}, $Globals vars={vs_globals_vars}/21, "
        f"inputs={[(x['semantic'], x['index']) for x in vs_refl['inputs']]}, cbs={[c['name'] for c in vs_refl['cbuffers']]}"
    )

    kw_bits = ["SHADOWS_SCREEN", "_ALPHATEST_ON", "_NORMALMAP", "_METALLICGLOSSMAP", "_EMISSION"]
    kw_flags = [0, 1, 1, 1, 1]  # 0=global (SHADOWS_SCREEN), 1=local material keywords
    total_ps = 1 << len(kw_bits)
    print(f"[shader_lab] Compiling & verifying {total_ps} Pixel Shader variants (ps_4_0) in parallel (6 workers)...")

    def _compile_ps(mask: int) -> tuple[list[str], bytes, dict[str, Any], dict[str, Any]]:
        kws = [kw_bits[b] for b in range(len(kw_bits)) if (mask & (1 << b))]
        dxbc, stats = compile_hlsl(
            wine_bin, staged_exe, env_w, "PSMain", "ps_4_0", kws, TMP_DIR / f"ark_rt_ps_{mask}.dxbc"
        )
        refl = parse_dxbc(dxbc)
        return (kws, dxbc, refl, stats)

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        ps_variants = list(ex.map(_compile_ps, range(total_ps)))
    max_globals_vars = 0
    max_temps = 0
    for kws, _dxbc, refl, stats in ps_variants:
        max_temps = max(max_temps, stats["temps"])
        for cb in refl["cbuffers"]:
            if cb["name"] == "$Globals":
                n_vars = len([v for v in cb["vars"] if not v["name"].startswith("_Pad")])
                max_globals_vars = max(max_globals_vars, n_vars)
                if n_vars > 21:
                    raise RuntimeError(
                        f"HARD INVARIANT VIOLATED: $Globals has {n_vars} vars (> 21) for variant {kws}; "
                        f"WineD3D DX11 breaks opaque ambient above 21 $Globals variables!"
                    )
    print(
        f"  PS base variant: {len(ps_variants[0][1])} bytes (dcl_temps={ps_variants[0][3]['temps']}), "
        f"full variant: {len(ps_variants[-1][1])} bytes (dcl_temps={ps_variants[-1][3]['temps']}), "
        f"max dcl_temps={max_temps}/64, max $Globals vars={max_globals_vars}/21, dynamicIndexed=OK, indexableTemp=0"
    )

    # Load `standarddirectional.*.ab` as our clean Unity 2021.3 Shader AB template
    # so we inherit valid Pass 0 (SHADOWCASTER), valid Blend/ZWrite/Cull MaterialProperty state,
    # and exact Unity 2021.3.39f1 SerializedFile/AssetBundle headers!
    ab_root = pathlib.Path(vgp.DEFAULT_AB_ROOT)
    tmpl_ab = list((ab_root / "shaders").rglob("other.*.ab"))[0]
    std_ab = list((ab_root / "shaders").rglob("*standarddirectional.*.ab"))[0]
    print(f"[shader_lab] Cloning clean Unity 2021.3 Shader template from {std_ab.name}...")

    env = UnityPy.load(str(std_ab))
    shader_obj = None
    shader_tt = None
    for o in env.objects:
        if o.type.name == "Shader":
            tt = o.read_typetree()
            if tt["m_ParsedForm"].get("m_Name") == "Torappu/Scene/StandardDirectional":
                shader_obj = o
                shader_tt = tt
                break
    assert shader_obj is not None and shader_tt is not None

    # Extract original Pass 0 (SHADOWCASTER) subprograms & parameter blobs from StandardDirectional
    orig_blob = bytes(shader_tt["compressedBlob"])
    orig_offs = shader_tt["offsets"][0]
    orig_clens = shader_tt["compressedLengths"][0]
    orig_dlens = shader_tt["decompressedLengths"][0]
    orig_dec0 = lz4.block.decompress(orig_blob[orig_offs[0]:orig_offs[0]+orig_clens[0]], uncompressed_size=orig_dlens[0])

    def read_orig_entry(idx: int) -> bytes:
        eo, el, es = struct.unpack_from("<III", orig_dec0, 4 + idx * 12)
        ch = lz4.block.decompress(orig_blob[orig_offs[es]:orig_offs[es]+orig_clens[es]], uncompressed_size=orig_dlens[es])
        return ch[eo:eo+el]

    # Build a single clean flat entry list for our new Shader:
    #   entries[0] = VS ParameterBlob
    #   entries[1] = VS SubProgram
    #   entries[2 + 2*k]     = PS ParameterBlob for variant k
    #   entries[2 + 2*k + 1] = PS SubProgram for variant k
    #   plus ShadowCaster Pass 0 entries copied cleanly from StandardDirectional!
    entries: list[bytes] = []

    def add_entry(data: bytes) -> int:
        idx = len(entries)
        entries.append(data)
        return idx

    vs_pbi = add_entry(encode_param_blob(vs_refl))
    vs_bi = add_entry(encode_subprogram_blob(vs_dxbc, vs_refl, True, []))

    ps_pbi_list: list[int] = []
    ps_bi_list: list[int] = []
    for kws, dxbc, refl, _stats in ps_variants:
        ps_pbi_list.append(add_entry(encode_param_blob(refl)))
        ps_bi_list.append(add_entry(encode_subprogram_blob(dxbc, refl, False, kws)))

    # Remap Pass 0 (SHADOWCASTER) and Pass 3 (DepthOnly) entries from StandardDirectional
    # so our custom shader casts crisp shadows and supports native depth-only pre-passes!
    pf = shader_tt["m_ParsedForm"]
    orig_pass0 = copy.deepcopy(pf["m_SubShaders"][0]["m_Passes"][0])
    orig_pass1 = copy.deepcopy(pf["m_SubShaders"][0]["m_Passes"][1])
    orig_pass3 = copy.deepcopy(pf["m_SubShaders"][0]["m_Passes"][3])
    orig_pass0["m_SerializedKeywordStateMask"] = []
    orig_pass3["m_SerializedKeywordStateMask"] = []

    # Keep only non-instancing base variants to stay tiny & clean
    orig_kws = list(pf["m_KeywordNames"])
    new_kws = list(kw_bits)
    new_kw_idx = {k: i for i, k in enumerate(new_kws)}

    def _remap_template_pass(tmpl_pass: dict[str, Any]) -> None:
        for pk in ("progVertex", "progFragment"):
            pr = tmpl_pass[pk]
            old_sps = pr["m_PlayerSubPrograms"][3]
            old_pbis = pr["m_ParameterBlobIndices"][3]
            kept_sps = []
            kept_pbis = []
            blob_remap: dict[int, int] = {}
            for sp, pbi in zip(old_sps, old_pbis):
                sp_kws = [orig_kws[k] for k in sp["m_KeywordIndices"]]
                if all(k in new_kw_idx for k in sp_kws):
                    if sp["m_BlobIndex"] not in blob_remap:
                        blob_remap[sp["m_BlobIndex"]] = add_entry(read_orig_entry(sp["m_BlobIndex"]))
                    if pbi not in blob_remap:
                        blob_remap[pbi] = add_entry(read_orig_entry(pbi))
                    nsp = copy.deepcopy(sp)
                    nsp["m_BlobIndex"] = blob_remap[sp["m_BlobIndex"]]
                    nsp["m_KeywordIndices"] = [new_kw_idx[k] for k in sp_kws]
                    kept_sps.append(nsp)
                    kept_pbis.append(blob_remap[pbi])
            # Populate ALL 4 hardware tiers (0..3) identically so any tier selects our subprograms!
            pr["m_PlayerSubPrograms"] = [copy.deepcopy(kept_sps) for _ in range(4)]
            pr["m_ParameterBlobIndices"] = [list(kept_pbis) for _ in range(4)]

    _remap_template_pass(orig_pass0)
    _remap_template_pass(orig_pass3)
    orig_pass3["m_SerializedKeywordStateMask"] = list(range(len(new_kws)))
    orig_pass3["m_State"]["m_Tags"]["tags"] = [
        ("LIGHTMODE", "DepthOnly"),
        ("RenderType", "Opaque"),
    ]

    # Inject safe non-zero Gerstner wave defaults into m_PropInfo (ZERO $Globals cost in HLSL!):
    # Arknights' `Hidden/Torappu/Scene/Reflect/ReflectReplacement` (used by HGSceneWaterEffect's
    # reflection camera for RenderType="Opaque") computes `rsq(dot(_WaveA.xy, _WaveA.xy)) * _WaveA.xy`
    # in VS before multiplying by `_WaveScale`. If a shader omits `_WaveA.._WaveD`, Unity binds
    # (0,0,0,0) -> `+INF * 0 = NaN` clip positions -> blank REFL_RT -> white skybox blowout on water!
    existing_prop_names = {pr["m_Name"] for pr in pf["m_PropInfo"]["m_Props"]}
    safe_wave_props = [
        {"m_Name": "_WaveScale", "m_Description": "Wave Scale", "m_Attributes": [], "m_Type": 2, "m_Flags": 0,
         "m_DefValue[0]": 0.0, "m_DefValue[1]": 0.0, "m_DefValue[2]": 0.0, "m_DefValue[3]": 0.0,
         "m_DefTexture": {"m_DefaultName": "", "m_TexDim": 1}},
        {"m_Name": "_WaveA", "m_Description": "Wave A", "m_Attributes": [], "m_Type": 1, "m_Flags": 0,
         "m_DefValue[0]": 1.0, "m_DefValue[1]": 0.0, "m_DefValue[2]": 1.0, "m_DefValue[3]": 10.0,
         "m_DefTexture": {"m_DefaultName": "", "m_TexDim": 1}},
        {"m_Name": "_WaveB", "m_Description": "Wave B", "m_Attributes": [], "m_Type": 1, "m_Flags": 0,
         "m_DefValue[0]": 0.0, "m_DefValue[1]": 1.0, "m_DefValue[2]": 0.25, "m_DefValue[3]": 7.0,
         "m_DefTexture": {"m_DefaultName": "", "m_TexDim": 1}},
        {"m_Name": "_WaveC", "m_Description": "Wave C", "m_Attributes": [], "m_Type": 1, "m_Flags": 0,
         "m_DefValue[0]": 1.0, "m_DefValue[1]": 1.0, "m_DefValue[2]": 1.8, "m_DefValue[3]": 3.0,
         "m_DefTexture": {"m_DefaultName": "", "m_TexDim": 1}},
        {"m_Name": "_WaveD", "m_Description": "Wave D", "m_Attributes": [], "m_Type": 1, "m_Flags": 0,
         "m_DefValue[0]": 1.0, "m_DefValue[1]": 1.0, "m_DefValue[2]": 1.0, "m_DefValue[3]": 0.5,
         "m_DefTexture": {"m_DefaultName": "", "m_TexDim": 1}},
    ]
    for wp in safe_wave_props:
        if wp["m_Name"] not in existing_prop_names:
            pf["m_PropInfo"]["m_Props"].append(wp)

    # Build Pass 1 (FORWARDBASE) using our compiled LTC Real-Time Lights VS + PS!
    pass1 = orig_pass1
    pass1["m_NameIndices"] = []
    pass1["m_HasInstancingVariant"] = False
    pass1["m_HasProceduralInstancingVariant"] = False
    # CRITICAL: Unity 2021.3 masks active global/local keywords against m_SerializedKeywordStateMask!
    # Leaving this empty caused Unity to mask out SHADOWS_SCREEN (index 0) on every draw call!
    pass1["m_SerializedKeywordStateMask"] = list(range(len(new_kws)))
    # Keep StandardDirectional's exact m_State (dynamic Blend [_SrcBlend] [_DstBlend], ZWrite [_ZWrite], Cull [_Cull]!)
    pass1["m_State"]["m_Tags"]["tags"] = [
        ("LIGHTMODE", "FORWARDBASE"),
        ("RenderType", "Opaque"),
    ]

    empty_common = {
        "m_VectorParams": [],
        "m_MatrixParams": [],
        "m_TextureParams": [],
        "m_BufferParams": [],
        "m_ConstantBuffers": [],
        "m_ConstantBufferBindings": [],
        "m_UAVParams": [],
        "m_Samplers": [],
    }

    vs_sp_entry = {
        "m_BlobIndex": vs_bi,
        "m_KeywordIndices": [],
        "m_ShaderRequirements": 1,
        "m_GpuProgramType": 15,
    }
    pass1["progVertex"]["m_SubPrograms"] = []
    pass1["progVertex"]["m_CommonParameters"] = copy.deepcopy(empty_common)
    pass1["progVertex"]["m_PlayerSubPrograms"] = [[copy.deepcopy(vs_sp_entry)] for _ in range(4)]
    pass1["progVertex"]["m_ParameterBlobIndices"] = [[vs_pbi] for _ in range(4)]

    ps_sp_entries = []
    for k_idx, (kws, _, _, _) in enumerate(ps_variants):
        ps_sp_entries.append({
            "m_BlobIndex": ps_bi_list[k_idx],
            "m_KeywordIndices": [new_kw_idx[k] for k in kws],
            "m_ShaderRequirements": 1,
            "m_GpuProgramType": 17,
        })
    pass1["progFragment"]["m_SubPrograms"] = []
    pass1["progFragment"]["m_CommonParameters"] = copy.deepcopy(empty_common)
    pass1["progFragment"]["m_PlayerSubPrograms"] = [copy.deepcopy(ps_sp_entries) for _ in range(4)]
    pass1["progFragment"]["m_ParameterBlobIndices"] = [list(ps_pbi_list) for _ in range(4)]

    # Assemble single clean uncompressed blob (header table + concatenated entries) -> single LZ4 chunk!
    n_entries = len(entries)
    table_size = 4 + n_entries * 12
    data_buf = bytearray()
    table_buf = bytearray(struct.pack("<I", n_entries))
    for ent in entries:
        eo = table_size + len(data_buf)
        table_buf += struct.pack("<III", eo, len(ent), 0)
        data_buf += ent
        # 4-byte align each entry
        pad = (4 - (len(ent) % 4)) % 4
        if pad:
            data_buf += b"\x00" * pad

    uncompressed = bytes(table_buf) + bytes(data_buf)
    compressed = lz4.block.compress(uncompressed, store_size=False)

    # Update Shader parsed form & metadata
    pf["m_Name"] = "ArkCustom/SceneRealtimeLights"
    pf["m_KeywordNames"] = new_kws
    pf["m_KeywordFlags"] = list(kw_flags)  # 0=global (SHADOWS_SCREEN), 1=local/material keywords
    pf["m_FallbackName"] = ""
    pf["m_CustomEditorName"] = ""
    # CRITICAL: Unity Built-in Hidden/Internal-DepthNormalsTexture ONLY renders SubShaders tagged
    # RenderType=Opaque (or TransparentCutout) into _CameraDepthTexture for Hidden/Internal-ScreenSpaceShadows!
    # StandardDirectional used "OpaqueReflect", which silently skipped ALL custom tiles from screen-space shadows!
    pf["m_SubShaders"][0]["m_Tags"] = {"tags": [("RenderType", "Opaque")]}
    pf["m_SubShaders"][0]["m_Passes"] = [orig_pass0, pass1, orig_pass3]

    shader_tt["m_Name"] = "ArkCustom/SceneRealtimeLights"
    shader_tt["platforms"] = [4]  # D3D11
    shader_tt["offsets"] = [[0]]
    shader_tt["compressedLengths"] = [[len(compressed)]]
    shader_tt["decompressedLengths"] = [[len(uncompressed)]]
    shader_tt["compressedBlob"] = compressed
    shader_tt["stageCounts"] = [3]  # 3 passes: SHADOWCASTER, FORWARDBASE, DepthOnly!
    shader_tt["m_Dependencies"] = []

    shader_obj.save_typetree(shader_tt)

    # Also update AssetBundle m_Container so AssetBundle.LoadAsset("ArkCustom/SceneRealtimeLights") finds it!
    for o in env.objects:
        if o.type.name == "AssetBundle":
            ab_tt = o.read_typetree()
            ab_tt["m_Name"] = "ark_scene_realtime_lights"
            ab_tt["m_AssetBundleName"] = "ark_scene_realtime_lights.ab"
            ab_tt["m_Container"] = [
                (
                    "arkcustom/scenerealtimelights",
                    {
                        "preloadIndex": 0,
                        "preloadSize": 1,
                        "asset": {"m_FileID": 0, "m_PathID": shader_obj.path_id},
                    },
                )
            ]
            ab_tt["m_PreloadTable"] = [{"m_FileID": 0, "m_PathID": shader_obj.path_id}]
            o.save_typetree(ab_tt)
            break

    # Rename internal CAB file so it NEVER collides with the game's already-loaded
    # `standarddirectional.927498.ab` (e.g. on AT-7 which uses StandardDirectional)!
    new_cab = "CAB-arkcustomrealtimelights0001"
    old_keys = list(env.file.files.keys())
    for k in old_keys:
        if k.startswith("CAB-") and not k.endswith(".resS"):
            sf = env.file.files.pop(k)
            sf.name = new_cab
            env.file.files[new_cab] = sf
            break

    # Save bundle with standard LZ4 compression (readable natively by Windows Unity!)
    out_bytes = env.file.save(packer="lz4")
    OUT_AB.write_bytes(out_bytes)
    print(f"[shader_lab] SUCCESS: wrote {OUT_AB} ({len(out_bytes):,} bytes, {n_entries} subprogram/param entries, uncompressed={len(uncompressed):,} bytes)")

    # Roundtrip sanity check with UnityPy!
    env2 = UnityPy.load(str(OUT_AB))
    for o in env2.objects:
        if o.type.name == "Shader":
            t2 = o.read_typetree()
            print(f"[shader_lab] Roundtrip verified: Shader='{t2['m_ParsedForm']['m_Name']}', passes={len(t2['m_ParsedForm']['m_SubShaders'][0]['m_Passes'])}, kws={t2['m_ParsedForm']['m_KeywordNames']}")
    return OUT_AB


if __name__ == "__main__":
    build()
