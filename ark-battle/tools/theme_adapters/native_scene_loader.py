"""Native External Unity Scene AssetBundle Preparer (Windows + Android -> Win64).

Allows ArkStudioPlayer.exe (`external_scene_bundle` + `external_dep_bundles`) to boot
historical/latest Arknights `.unity` scene AssetBundles directly as first-class native
battles with ZERO donor scene:
  1. Indexes local Windows `StreamingAssets/AB/Windows` CABs (cached on disk).
  2. Computes full transitive BFS dependency closure in topological load order
     (shaders -> shared/theme materials -> lightingdata -> scene).
  3. Transcodes LZ4AK -> standard Unity LZ4 (via native Rust `liblz4ak_native.so`).
  4. For historical Android bundles (`_m_target_platform == 13`), patches every
     SerializedFile `_m_target_platform -> 19 (StandaloneWindows64)` and decodes
     mobile ASTC textures (`m_TextureFormat >= 48`) in `lightingdata.ab` to RGBA32.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import UnityPy
from PIL import Image
from UnityPy.enums import BuildTarget, TextureFormat
from UnityPy.export import Texture2DConverter

TOOLS_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
if str(REPO_ROOT / "ark-battle/src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "ark-battle/src"))

import export_map_assets as ema  # noqa: E402
from theme_adapters.base import DEFAULT_AB_ROOT  # noqa: E402
from arkstudio.materials.formats.unity_reader import transcode_unityfs_batch  # noqa: E402
from arkbattle.sandbox import CODEC_SOURCE  # noqa: E402

CACHE_ROOT = (REPO_ROOT / "ark-battle/state/historical_ab/_win64_cache").resolve()
CAB_INDEX_PATH = CACHE_ROOT / "cab_index_v1.json"

_MEM_CAB_INDEX: dict[str, Any] | None = None


def _load_or_build_cab_index(ab_root: Path = DEFAULT_AB_ROOT) -> dict[str, Any]:
    global _MEM_CAB_INDEX
    if _MEM_CAB_INDEX is not None:
        return _MEM_CAB_INDEX
    ema._install_lz4ak_decoder()
    CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    if CAB_INDEX_PATH.is_file():
        try:
            doc = json.loads(CAB_INDEX_PATH.read_text(encoding="utf-8"))
            if doc.get("ab_root") == str(ab_root) and doc.get("cabs"):
                _MEM_CAB_INDEX = doc
                return doc
        except Exception:
            pass

    files_to_scan: list[Path] = []
    for base, recursive in (
        (ab_root, False),
        (ab_root / "shaders", True),
        (ab_root / "arts/maps", True),
        (ab_root / "effects", True),
        (ab_root / "arts", False),
        (ab_root / "battle", False),
    ):
        if not base.exists():
            continue
        files_to_scan.extend(sorted(base.rglob("*.ab") if recursive else base.glob("*.ab")))

    seen: set[Path] = set()
    cabs: dict[str, dict[str, Any]] = {}
    for p in files_to_scan:
        rp = p.resolve()
        if rp in seen:
            continue
        seen.add(rp)
        rel = p.relative_to(ab_root).as_posix()
        try:
            ev = UnityPy.load(str(p))
            for a in ev.assets:
                cn = a.name.lower()
                exts = [
                    Path(e.path).name.lower()
                    for e in a.externals
                    if Path(e.path).name.lower().startswith("cab-")
                ]
                cabs[cn] = {"rel": rel, "exts": exts}
        except Exception:
            continue

    doc = {"ab_root": str(ab_root), "cabs": cabs}
    CAB_INDEX_PATH.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    _MEM_CAB_INDEX = doc
    return doc


def _transcode_cached(src: Path, cache_rel: str, patch_win64: bool) -> Path:
    ema._install_lz4ak_decoder()
    st = src.stat()
    tag = hashlib.sha1(f"v2|{src.resolve()}|{st.st_size}|{st.st_mtime_ns}|{patch_win64}".encode()).hexdigest()[:10]
    dst = CACHE_ROOT / f"{cache_rel}.{tag}.ab"
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_file() and dst.stat().st_size > 0:
        return dst

    tmp = dst.with_suffix(".tmp")
    if tmp.exists():
        tmp.unlink()

    if not patch_win64:
        try:
            res = transcode_unityfs_batch([(src, tmp, None, None)], CODEC_SOURCE)
            if res and res[0] is not None and tmp.is_file() and tmp.stat().st_size > 0:
                tmp.replace(dst)
                return dst
        except Exception:
            if tmp.exists():
                tmp.unlink()

    env = UnityPy.load(str(src))
    if patch_win64:
        for f in env.file.files.values():
            if hasattr(f, "_m_target_platform"):
                f._m_target_platform = int(BuildTarget.StandaloneWindows64)
                f.target_platform = BuildTarget.StandaloneWindows64
                if hasattr(f, "mark_changed"):
                    f.mark_changed()
                else:
                    f.is_changed = True
        for o in env.objects:
            if o.type.name == "Texture2D":
                t = o.read()
                if int(t.m_TextureFormat) >= 34:  # Mobile ETC2/ASTC -> RGBA32 for DX11 Windows
                    img = t.image
                    if img is not None:
                        t.set_image(img.convert("RGBA"), target_format=TextureFormat.RGBA32)
                        t.save()
            elif o.type.name == "Cubemap":
                c = o.read()
                if int(c.m_TextureFormat) >= 34 and int(c.m_ImageCount) == 6:
                    raw = c.get_image_data()
                    if raw and len(raw) >= 6:
                        stride = len(raw) // 6
                        w0, h0 = int(c.m_Width), int(c.m_Height)
                        out_buf = bytearray()
                        mip_cnt = 1
                        for fi in range(6):
                            im = Texture2DConverter.parse_image_data(
                                raw[fi * stride : (fi + 1) * stride],
                                w0, h0, c.m_TextureFormat, o.version, 0, o.platform,
                                getattr(c, "m_PlatformBlob", None),
                            ).convert("RGBA")
                            cur_w, cur_h = w0, h0
                            mips = 0
                            while True:
                                mip_im = im if (cur_w == w0 and cur_h == h0) else im.resize((cur_w, cur_h), Image.Resampling.BILINEAR)
                                out_buf.extend(mip_im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes())
                                mips += 1
                                if cur_w == 1 and cur_h == 1:
                                    break
                                cur_w = max(1, cur_w // 2)
                                cur_h = max(1, cur_h // 2)
                            mip_cnt = mips
                        c.m_TextureFormat = TextureFormat.RGBA32
                        c.m_MipCount = mip_cnt
                        c.m_CompleteImageSize = len(out_buf)
                        c.image_data = bytes(out_buf)
                        if getattr(c, "m_StreamData", None) is not None:
                            c.m_StreamData.offset = 0
                            c.m_StreamData.size = 0
                            c.m_StreamData.path = ""
                        c.save()
    tmp.write_bytes(env.file.save(packer="lz4"))
    tmp.replace(dst)
    return dst


def prepare_native_historical_scene(
    scene_src: Path,
    ab_root: Path = DEFAULT_AB_ROOT,
) -> tuple[Path, list[Path]] | None:
    """Prepare a transcoded, Win64-ready native scene bundle + topologically ordered dep bundles.
    Returns `(scene_bundle_path, dep_bundle_paths)` if compatible with local Windows ABs, or
    `None` if the scene has zero resolvable local material CABs (e.g. legacy 2024 CAB epoch)."""
    ema._install_lz4ak_decoder()
    scene_src = Path(scene_src).resolve()
    idx = _load_or_build_cab_index(ab_root)
    cabs = idx["cabs"]

    env = UnityPy.load(str(scene_src))
    is_android = any(
        getattr(f, "_m_target_platform", int(BuildTarget.StandaloneWindows64)) != int(BuildTarget.StandaloneWindows64)
        for f in env.file.files.values()
        if hasattr(f, "_m_target_platform")
    )

    ld_src = scene_src.parent / scene_src.stem / "lightingdata.ab"
    self_cabs = {a.name.lower() for a in env.assets}
    if ld_src.is_file():
        self_cabs |= {a.name.lower() for a in UnityPy.load(str(ld_src)).assets}

    root_exts: list[str] = []
    for a in env.assets:
        for e in a.externals:
            bn = Path(e.path).name.lower()
            if bn.startswith("cab-") and bn not in self_cabs:
                root_exts.append(bn)

    # Depth-first post-order topological traversal so every bundle's dependencies load BEFORE it!
    visited: set[str] = set()
    ordered_rels: list[str] = []
    seen_rels: set[str] = set()

    def _visit(cab: str) -> None:
        if cab in visited or cab in self_cabs:
            return
        visited.add(cab)
        rec = cabs.get(cab)
        if not rec:
            return
        for child in rec.get("exts") or []:
            _visit(child)
        rel = rec["rel"]
        if rel not in seen_rels:
            seen_rels.add(rel)
            ordered_rels.append(rel)

    for c in root_exts:
        _visit(c)

    # Require at least one resolved `arts/maps/` material bundle for clean native shading
    if not any(r.startswith("arts/maps/") for r in ordered_rels):
        return None

    # Always prioritize shaders first (in case of circular or indirect refs), keep topo order within tiers
    shader_rels = [r for r in ordered_rels if r.startswith("shaders/") or "shader" in r.lower()]
    other_rels = [r for r in ordered_rels if r not in shader_rels]

    dep_paths: list[Path] = []
    for rel in shader_rels + other_rels:
        src_p = ab_root / rel
        if src_p.is_file():
            dep_paths.append(_transcode_cached(src_p, f"deps/{rel.replace('/', '__')}", patch_win64=False))

    if ld_src.is_file():
        dep_paths.append(
            _transcode_cached(ld_src, f"scenes/{scene_src.stem}_lightingdata", patch_win64=is_android)
        )

    scene_dst = _transcode_cached(scene_src, f"scenes/{scene_src.stem}", patch_win64=is_android)
    return scene_dst, dep_paths
