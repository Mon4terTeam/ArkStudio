#!/usr/bin/env python3
"""自动准备标准 Unity 2021.3.39f1 (fb3b7b32f191) Windows x64 IL2CPP 运行时 DLL（UnityPlayer.dll + baselib.dll）。

说明：
  官方 PC 客户端目录下的 `UnityPlayer.dll` 含反作弊/加壳保护（`.tvmp`），无法直接作为
  `ArkStudioPlayer.exe` 的无加壳宿主引擎加载。因此 ArkStudio 使用同版本标准 Unity 2021.3.39f1
  官方 Windows IL2CPP PlaybackEngine 中的 `UnityPlayer.dll` 与 `baselib.dll`，并通过严格 SHA-256 校验。

查找与获取顺序（纯 Python 标准库实现，零 7-Zip 依赖、零 .exe 执行、零注册表写入）：
  1. 已存在于 `ark-battle/dependencies/unity-runtime/` 且通过 SHA-256 校验 -> 直接复用；
  2. 本机已安装的 Unity Hub / Unity Editor `2021.3.39f1`（或用户指定的 `--unity-dir`）-> 自动复制；
  3. 从 Unity 官方 CDN 下载 `UnitySetup-Windows-IL2CPP-Support-for-Editor-2021.3.39f1.exe`（MD5 校验），
     使用 Python 标准库 `lzma` 直接解析其非固实 NSIS-BI 块流，仅提取通过 SHA-256 校验的
     `UnityPlayer.dll` 与 `baselib.dll` 后清理临时安装包。

用法：
    python ark-battle/tools/fetch_unity_runtime.py
    python ark-battle/tools/fetch_unity_runtime.py --unity-dir "C:\\Program Files\\Unity\\Hub\\Editor\\2021.3.39f1"
"""
from __future__ import annotations

import argparse
import hashlib
import lzma
import os
from pathlib import Path
import shutil
import struct
import sys
import time
import urllib.request

ARK_BATTLE_ROOT = Path(__file__).resolve().parents[1]
if str(ARK_BATTLE_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))

from arkstudio.assets.deploy.unity_runtime import UNITY_RUNTIME_PROFILE  # noqa: E402
from arkstudio.core.runtime_paths import DEPENDENCIES, state_root  # noqa: E402

UNITY_VERSION = UNITY_RUNTIME_PROFILE["unity_version"]  # "2021.3.39f1"
UNITY_CHANGESET = "fb3b7b32f191"
UNITY_IL2CPP_INSTALLER_URL = (
    f"https://download.unity3d.com/download_unity/{UNITY_CHANGESET}/"
    f"TargetSupportInstaller/UnitySetup-Windows-IL2CPP-Support-for-Editor-{UNITY_VERSION}.exe"
)
UNITY_IL2CPP_INSTALLER_MD5 = "b1b27638be78bae6afcab791e4f88fe0"
EXPECTED_FILES: dict[str, str] = dict(UNITY_RUNTIME_PROFILE["unity_runtime_archive"]["files"])
EXPECTED_BY_SHA: dict[str, str] = {sha: name for name, sha in EXPECTED_FILES.items()}
VARIATION_REL = Path("PlaybackEngines/windowsstandalonesupport/Variations/win64_player_nondevelopment_il2cpp")


def _log(msg: str) -> None:
    print(msg, flush=True)


def _file_hash(path: Path, algo: str = "sha256") -> str:
    h = hashlib.new(algo)
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def is_valid_runtime_dir(directory: Path) -> bool:
    if not directory.is_dir():
        return False
    for name, expected_sha in EXPECTED_FILES.items():
        p = directory / name
        if not p.is_file() or _file_hash(p, "sha256") != expected_sha:
            return False
    return True


def locate_local_unity_runtime(explicit_dir: Path | None = None) -> Path | None:
    """Search common local Unity Hub / Editor paths for verified Unity 2021.3.39f1 IL2CPP player DLLs."""
    candidates: list[Path] = []
    if explicit_dir is not None:
        base = explicit_dir.expanduser().resolve()
        candidates.extend([
            base,
            base / VARIATION_REL,
            base / "Editor" / "Data" / VARIATION_REL,
            base / "Data" / VARIATION_REL,
        ])
    env_dir = os.environ.get("ARKSTUDIO_UNITY_RUNTIME_DIR", "").strip()
    if env_dir:
        p = Path(env_dir).expanduser().resolve()
        candidates.extend([p, p / VARIATION_REL, p / "Editor" / "Data" / VARIATION_REL])

    if sys.platform == "win32":
        for drive in ("C:", "D:", "E:"):
            for root in (
                Path(f"{drive}\\Program Files\\Unity\\Hub\\Editor\\{UNITY_VERSION}"),
                Path(f"{drive}\\Unity\\Hub\\Editor\\{UNITY_VERSION}"),
                Path(f"{drive}\\Unity\\{UNITY_VERSION}"),
            ):
                candidates.append(root / "Editor" / "Data" / VARIATION_REL)
    elif sys.platform == "darwin":
        candidates.append(
            Path(f"/Applications/Unity/Hub/Editor/{UNITY_VERSION}/Unity.app/Contents") / VARIATION_REL
        )
    else:
        candidates.append(
            Path.home() / f"Unity/Hub/Editor/{UNITY_VERSION}/Editor/Data" / VARIATION_REL
        )

    for cand in candidates:
        if is_valid_runtime_dir(cand):
            return cand
    return None


def _download_installer(dst: Path, *, progress=_log) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_file() and _file_hash(dst, "md5") == UNITY_IL2CPP_INSTALLER_MD5:
        progress(f"[unity-runtime] 复用已下载安装包：{dst}")
        return dst
    tmp = dst.with_suffix(dst.suffix + ".part")
    url = os.environ.get("ARKSTUDIO_UNITY_RUNTIME_URL", "").strip() or UNITY_IL2CPP_INSTALLER_URL
    progress(f"[unity-runtime] 正在从 Unity 官方 CDN 下载 {UNITY_VERSION} Windows IL2CPP 运行包 (~311 MB)...")
    req = urllib.request.Request(url, headers={"User-Agent": "ArkStudio/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            got = 0
            last_pct = -1
            while True:
                buf = resp.read(1 << 20)
                if not buf:
                    break
                out.write(buf)
                got += len(buf)
                if total > 0:
                    pct = int(got * 100 / total)
                    if pct >= last_pct + 10:
                        progress(
                            f"[unity-runtime] 下载进度：{pct}% ({got // (1024 * 1024)}/{total // (1024 * 1024)} MB)"
                        )
                        last_pct = pct
        actual_md5 = _file_hash(tmp, "md5")
        if actual_md5 != UNITY_IL2CPP_INSTALLER_MD5:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(
                f"Unity 安装包 MD5 校验失败：实际 {actual_md5} != 预期 {UNITY_IL2CPP_INSTALLER_MD5}"
            )
        os.replace(tmp, dst)
        return dst
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _decompress_nsis_lzma(block: bytes) -> bytes:
    """Decompress a single non-solid NSIS LZMA block using Python's stdlib `lzma`."""
    for off in (0, 1):
        if len(block) < off + 6:
            continue
        props = block[off : off + 5]
        b0 = props[0]
        if b0 >= 225:
            continue
        pb = b0 // 45
        rem = b0 % 45
        lp = rem // 9
        lc = rem % 9
        dict_sz = struct.unpack_from("<I", props, 1)[0]
        if dict_sz == 0 or dict_sz > 256 * 1024 * 1024:
            continue
        filters: list[dict[str, int]] = []
        if off == 1 and block[0] == 1:
            filters.append({"id": lzma.FILTER_X86})
        filters.append({"id": lzma.FILTER_LZMA1, "lc": lc, "lp": lp, "pb": pb, "dict_size": dict_sz})
        try:
            dec = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filters)
            return dec.decompress(block[off + 5 :])
        except Exception:
            continue
    raise ValueError("invalid NSIS LZMA block")


def _extract_dlls_from_nsis(installer: Path, dst_dir: Path, *, progress=_log) -> None:
    """Pure-Python, zero-execution NSIS-BI per-block extractor for UnityPlayer.dll & baselib.dll."""
    t0 = time.monotonic()
    progress("[unity-runtime] 正在使用内置纯 Python LZMA 解析器无执行提取目标 DLL...")
    dst_dir.mkdir(parents=True, exist_ok=True)
    found: set[str] = set()
    blocks = 0

    with installer.open("rb") as f:
        head = f.read(128 * 1024)
        pos = head.find(b"NullsoftInst")
        if pos < 8:
            raise RuntimeError("安装包中未找到 NSIS 文件头（NullsoftInst）")
        arch_start = pos - 8
        arch_sz = struct.unpack_from("<Q", head, pos + 16)[0]
        arch_end = arch_start + arch_sz - 4  # trailing 4-byte CRC32
        cur = pos + 28  # after header_size(4) + archive_size(8) + reserved(4)

        while cur + 4 <= arch_end and len(found) < len(EXPECTED_FILES):
            f.seek(cur)
            raw_len = struct.unpack("<I", f.read(4))[0]
            is_comp = bool(raw_len & 0x80000000)
            sz = raw_len & 0x7FFFFFFF
            if cur + 4 + sz > arch_end:
                break
            blocks += 1
            # Filter by compressed size window of baselib.dll (~171 KB) and UnityPlayer.dll (~9.7 MB)
            if (80_000 <= sz <= 350_000) or (7_000_000 <= sz <= 22_000_000):
                blob = f.read(sz)
                try:
                    data = _decompress_nsis_lzma(blob) if is_comp else blob
                except Exception:
                    data = b""
                if data[:2] == b"MZ":
                    digest = hashlib.sha256(data).hexdigest()
                    name = EXPECTED_BY_SHA.get(digest)
                    if name and name not in found:
                        out_path = dst_dir / name
                        tmp_out = out_path.with_suffix(".dll.tmp")
                        tmp_out.write_bytes(data)
                        os.replace(tmp_out, out_path)
                        found.add(name)
                        progress(
                            f"[unity-runtime] 已提取并校验：{name} ({len(data):,} bytes, SHA-256 匹配)"
                        )
            cur += 4 + sz

    missing = [n for n in EXPECTED_FILES if n not in found]
    if missing:
        raise RuntimeError(f"未能从安装包中提取通过 SHA-256 校验的运行文件：{missing}")
    progress(f"[unity-runtime] 提取完成（扫描 {blocks} 块，耗时 {time.monotonic() - t0:.2f}s）")


def ensure_unity_runtime(
    *,
    target_dir: Path | None = None,
    unity_dir: Path | None = None,
    allow_download: bool = True,
    keep_installer: bool = False,
    progress=_log,
) -> Path:
    dst = (target_dir or (DEPENDENCIES / "unity-runtime")).resolve()
    if is_valid_runtime_dir(dst):
        progress(f"[unity-runtime] 已就绪：{dst}")
        return dst

    local = locate_local_unity_runtime(unity_dir)
    if local is not None:
        dst.mkdir(parents=True, exist_ok=True)
        for name in EXPECTED_FILES:
            shutil.copy2(local / name, dst / name)
        if is_valid_runtime_dir(dst):
            progress(f"[unity-runtime] 已从本机 Unity 目录复制并校验：{local} -> {dst}")
            return dst

    if not allow_download:
        raise FileNotFoundError(
            f"缺少标准 Unity {UNITY_VERSION} 运行时（{dst}）。"
            "请运行 `python ark-battle/tools/fetch_unity_runtime.py` 自动获取。"
        )

    work_dir = state_root() / "tmp_qa" / "unity_runtime_fetch"
    work_dir.mkdir(parents=True, exist_ok=True)
    installer = work_dir / f"UnitySetup-Windows-IL2CPP-Support-for-Editor-{UNITY_VERSION}.exe"
    try:
        _download_installer(installer, progress=progress)
        _extract_dlls_from_nsis(installer, dst, progress=progress)
    finally:
        if not keep_installer and installer.exists():
            installer.unlink(missing_ok=True)
    return dst


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=f"自动准备并校验标准 Unity {UNITY_VERSION} Windows IL2CPP 运行时 DLL（纯 Python 零依赖）。"
    )
    parser.add_argument("--out", default="", help="输出目录（默认 ark-battle/dependencies/unity-runtime）")
    parser.add_argument("--unity-dir", default="", help="可选：本机已有 Unity 2021.3.39f1 安装目录")
    parser.add_argument("--no-download", action="store_true", help="仅检查本地已有文件，不联网下载")
    parser.add_argument("--keep-installer", action="store_true", help="保留下载的安装包缓存")
    args = parser.parse_args(argv)

    ensure_unity_runtime(
        target_dir=Path(args.out) if args.out else None,
        unity_dir=Path(args.unity_dir) if args.unity_dir else None,
        allow_download=not args.no_download,
        keep_installer=args.keep_installer,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
