#!/usr/bin/env python3
"""Build a ZERO-PREREQUISITE Windows x64 Portable ZIP for ArkStudio.

Self-contained zero-prerequisite portable package architecture:
  - Bundles official Python 3.12.7 Windows Embeddable (`python-3.12.7-embed-amd64.zip`,
    strict SHA-256 verified) under `python/` with a dedicated `python312._pth`.
  - Pre-installs pure Windows x64 binary wheels into `ark-battle/dependencies/python-tools/`
    (no pip, no Python install, no compiler needed on the user's Windows PC!), strips
    `.pdb`/`.iobj`/`.ipdb`, and patches UnityPy's optional `fmod_toolkit` import to be lazy
    so zero proprietary FMOD DLLs are distributed.
  - Bundles pre-compiled `ArkStudioPlayer.exe`, `lz4ak_native.dll`, and built Map Editor
    frontend `ark-battle/tools/map_editor/web/dist/` (zero MSVC, Rust, or Node.js needed!).
  - Includes double-click launchers `arkstudio-ui.cmd` and `arkstudio.cmd` at package root.
  - Enforces a strict forbidden-files gate (blocks UnityPlayer.dll, baselib.dll,
    GameAssembly.dll, Arknights.exe, global-metadata.dat, fmod*.dll, state/, .pdb).
  - Runs an optional real smoke test using the bundled `python\\python.exe` on Windows.

Usage:
    # From macOS / Linux / Windows (given prebuilt Windows binaries & built web/dist):
    python ark-battle/tools/build_portable_windows.py \\
        --version 0.1.0 \\
        --release-dir release \\
        --player ark-battle/dependencies/player/ArkStudioPlayer.exe \\
        --codec ark-battle/dependencies/lz4ak-native/lz4ak_native.dll \\
        --web-dist ark-battle/tools/map_editor/web/dist \\
        --output ark-battle/state/dist
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from zipfile import ZIP_DEFLATED, ZipFile

TOOLS_DIR = Path(__file__).resolve().parent
ARK_BATTLE_ROOT = TOOLS_DIR.parent
REPO_ROOT = ARK_BATTLE_ROOT.parent

PYTHON_EMBED_VERSION = "3.12.7"
PYTHON_EMBED_FILENAME = f"python-{PYTHON_EMBED_VERSION}-embed-amd64.zip"
PYTHON_EMBED_URL = f"https://www.python.org/ftp/python/{PYTHON_EMBED_VERSION}/{PYTHON_EMBED_FILENAME}"
PYTHON_EMBED_SHA256 = "0d57bb6cb078b74d23dbfe91f77d6780d45bed328911609f1f7ee2ba1606bf44"

# Pinned runtime packages for Windows x64 cp312 (exact match to tested venv; excludes fmod_toolkit/pyfmodex)
# `tpk_ar` only publishes a pure-Python sdist on PyPI, so it is built separately via `pip wheel --no-deps`.
PORTABLE_PURE_SDISTS: tuple[str, ...] = (
    "tpk_ar==0.2.4",
)

PORTABLE_WHEEL_REQUIREMENTS: tuple[str, ...] = (
    "UnityPy==1.25.4",
    "Pillow==13.0.0",
    "numpy==2.5.5",
    "lz4==4.4.5",
    "pydantic==2.14.4",
    "pydantic-core==2.50.5",
    "annotated-types==0.9.0",
    "typing-extensions==4.16.0",
    "typing-inspection==0.4.5",
    "pymongo==4.20.3",
    "dnspython==2.9.2",
    "jsonschema==4.26.0",
    "jsonschema-specifications==2025.9.1",
    "referencing==0.37.0",
    "rpds-py==2026.12.2",
    "attrs==26.1.0",
    "cryptography==51.0.1",
    "cffi==2.1.1",
    "pycparser==3.0",
    "texture2ddecoder==1.0.6",
    "etcpak==0.9.15",
    "astc-encoder-py==0.1.12",
    "Brotli==1.2.1",
    "fsspec==2026.9.0",
    "archspec==0.2.9",
)

FORBIDDEN_NAMES = {
    "unityplayer.dll",
    "baselib.dll",
    "unitycrashhandler64.exe",
    "gameassembly.dll",
    "arknights.exe",
    "global-metadata.dat",
    "fmod.dll",
    "fmodl.dll",
    "resources.sqlite",
}
DISALLOWED_SUFFIXES = {".iobj", ".ipdb", ".pdb"}
DISALLOWED_PARTS = {"fmod_toolkit", "pyfmodex", "StreamingAssets", ".venv", "__pycache__"}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _download_verified(url: str, dst: Path, expected_sha256: str) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_file() and _sha256(dst) == expected_sha256:
        return dst
    tmp = dst.with_suffix(dst.suffix + f".tmp.{os.getpid()}")
    print(f"[portable] Downloading {url} ...", flush=True)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ArkStudio-PortableBuilder/1.0"})
        with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as out:
            shutil.copyfileobj(resp, out)
        got = _sha256(tmp)
        if got != expected_sha256:
            raise ValueError(f"SHA-256 mismatch for {dst.name}: got {got}, expected {expected_sha256}")
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)
    return dst


def _install_embedded_python_and_wheels(package: Path, cache_dir: Path) -> None:
    embed_zip = _download_verified(
        PYTHON_EMBED_URL,
        cache_dir / PYTHON_EMBED_FILENAME,
        PYTHON_EMBED_SHA256,
    )
    py_dir = package / "python"
    with ZipFile(embed_zip) as zf:
        zf.extractall(py_dir)

    # Configure python312._pth so both main process and Windows `spawn` workers find ArkStudio & wheels
    (py_dir / "python312._pth").write_text(
        "python312.zip\n"
        ".\n"
        "../ark-battle/src\n"
        "../ark-battle/tools\n"
        "../ark-battle/dependencies/python-tools\n"
        "import site\n",
        encoding="ascii",
    )

    wheels_dir = cache_dir / "wheels_win_amd64_cp312"
    req_sig = hashlib.sha256(
        "\n".join((*PORTABLE_PURE_SDISTS, *PORTABLE_WHEEL_REQUIREMENTS)).encode("utf-8")
    ).hexdigest()
    sentinel = wheels_dir / ".complete.json"
    cache_valid = False
    if sentinel.is_file():
        try:
            cache_valid = json.loads(sentinel.read_text(encoding="utf-8")).get("req_sig") == req_sig
        except Exception:
            cache_valid = False

    if not cache_valid:
        if wheels_dir.exists():
            shutil.rmtree(wheels_dir)
        wheels_dir.mkdir(parents=True, exist_ok=True)
        print("[portable] Building pure-Python sdist wheel(s) (tpk_ar)...", flush=True)
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "wheel",
                "--no-deps",
                "--wheel-dir",
                str(wheels_dir),
                *PORTABLE_PURE_SDISTS,
            ],
            check=True,
        )
        print("[portable] Downloading pinned Windows x64 cp312 binary wheels...", flush=True)
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "download",
                "--dest",
                str(wheels_dir),
                "--no-deps",
                "--only-binary=:all:",
                "--platform",
                "win_amd64",
                "--python-version",
                "3.12",
                "--implementation",
                "cp",
                *PORTABLE_WHEEL_REQUIREMENTS,
            ],
            check=True,
        )
        sentinel.write_text(json.dumps({"req_sig": req_sig}, indent=2) + "\n", encoding="utf-8")

    # Filter out any unwanted optional fmod wheels if pulled indirectly
    wheel_files = sorted(
        w
        for w in wheels_dir.glob("*.whl")
        if not any(bad in w.name.lower() for bad in ("fmod_toolkit", "fmod-toolkit", "pyfmodex"))
    )
    if not wheel_files:
        raise RuntimeError(f"No wheel files found in {wheels_dir}")

    deps_dir = package / "ark-battle" / "dependencies" / "python-tools"
    deps_dir.mkdir(parents=True, exist_ok=True)
    print(f"[portable] Unpacking {len(wheel_files)} win_amd64 wheel(s) into python-tools/...", flush=True)
    for whl in wheel_files:
        with ZipFile(whl) as zf:
            for member in zf.infolist():
                # Skip wheel metadata/scripts that aren't needed at runtime and skip disallowed files
                if member.is_dir():
                    continue
                rel = member.filename.replace("\\", "/")
                if ".data/" in rel or rel.startswith("/"):
                    continue
                if Path(rel).suffix.lower() in DISALLOWED_SUFFIXES:
                    continue
                dst = deps_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member) as src, dst.open("wb") as out:
                    shutil.copyfileobj(src, out)

    # Patch UnityPy AudioClipConverter to lazy-import optional `fmod_toolkit` (avoids bundling FMOD DLLs)
    conv = deps_dir / "UnityPy" / "export" / "AudioClipConverter.py"
    if conv.is_file():
        src_txt = conv.read_text(encoding="utf-8")
        if "\nimport fmod_toolkit\n" in src_txt and "    return fmod_toolkit.raw_to_wav(" in src_txt:
            src_txt = src_txt.replace("\nimport fmod_toolkit\n", "\n", 1).replace(
                "    return fmod_toolkit.raw_to_wav(",
                "    import fmod_toolkit\n\n    return fmod_toolkit.raw_to_wav(",
                1,
            )
            conv.write_text(src_txt, encoding="utf-8")


def _gate_package(package: Path, *, allow_unity_runtime: bool = False) -> list[Path]:
    files = sorted(p for p in package.rglob("*") if p.is_file())
    bad: list[str] = []
    allowed_unity = {
        "ark-battle/dependencies/unity-runtime/UnityPlayer.dll",
        "ark-battle/dependencies/unity-runtime/baselib.dll",
    }
    for f in files:
        rel = f.relative_to(package)
        rel_posix = rel.as_posix()
        if allow_unity_runtime and rel_posix in allowed_unity:
            continue
        if f.name.lower() in FORBIDDEN_NAMES:
            bad.append(f"forbidden-file:{rel_posix}")
        elif f.suffix.lower() in DISALLOWED_SUFFIXES:
            bad.append(f"disallowed-suffix:{rel_posix}")
        elif any(part in DISALLOWED_PARTS or part.endswith("_Data") for part in rel.parts):
            bad.append(f"disallowed-dir:{rel_posix}")
        elif rel_posix.startswith("ark-battle/state/"):
            bad.append(f"state-leak:{rel_posix}")
    if bad:
        raise ValueError("Portable package failed hygiene gate:\n  " + "\n  ".join(bad[:30]))

    req_files = [
        "python/python.exe",
        "python/python312._pth",
        "arkstudio.cmd",
        "arkstudio-ui.cmd",
        "ark-battle/dependencies/player/ArkStudioPlayer.exe",
        "ark-battle/dependencies/lz4ak-native/lz4ak_native.dll",
        "ark-battle/tools/map_editor/web/dist/index.html",
        "ark-battle/packs/README.md",
        "ark-battle/data/theme_build_meta/skins_catalog.json",
        "ark-battle/data/historical_ab_manifest.json",
        "ark-battle/data/skin_user_decisions.json",
        "ark-battle/data/demo_projects/leizi2_mirrorlake_arena.json",
    ]
    if allow_unity_runtime:
        req_files.extend(sorted(allowed_unity))
    for req in req_files:
        if not (package / req).is_file():
            raise ValueError(f"Portable package missing required file: {req}")
    return files


def build_portable(
    *,
    version: str,
    release_dir: Path,
    player_exe: Path,
    codec_dll: Path,
    web_dist: Path,
    output_dir: Path,
    cache_dir: Path,
    include_unity_runtime: bool = False,
    unity_runtime_dir: Path | None = None,
    smoke: bool = False,
) -> Path:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?", version):
        raise ValueError(f"Invalid semantic version: {version}")
    for label, p in (
        ("release_dir", release_dir),
        ("player_exe", player_exe),
        ("codec_dll", codec_dll),
        ("web_dist/index.html", web_dist / "index.html"),
    ):
        if not p.exists():
            raise FileNotFoundError(f"Missing required input {label}: {p}")

    output_dir.mkdir(parents=True, exist_ok=True)
    suffix = "-with-unity" if include_unity_runtime else ""
    target_zip = output_dir / f"arkstudio-{version}-windows-x86_64{suffix}.zip"

    with tempfile.TemporaryDirectory(prefix=".arkstudio-portable-", dir=str(output_dir)) as td:
        work = Path(td)
        pkg = work / "ArkStudio"

        print(f"[portable] Copying clean release tree from {release_dir}...", flush=True)
        shutil.copytree(
            release_dir,
            pkg,
            ignore=shutil.ignore_patterns(".git", ".gitleaks.toml", "__pycache__", ".DS_Store", "*.pyc", "Thumbs.db", "._*"),
        )

        # Ensure root launchers are present with strict Windows CRLF line endings
        for launcher in ("arkstudio.cmd", "arkstudio-ui.cmd"):
            src_l = REPO_ROOT / launcher
            if src_l.is_file():
                raw = src_l.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n").replace(b"\n", b"\r\n")
                (pkg / launcher).write_bytes(raw)
        for bat in pkg.rglob("*.bat"):
            raw = bat.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n").replace(b"\n", b"\r\n")
            bat.write_bytes(raw)

        # Stage precompiled native binaries & Map Editor frontend
        dst_player = pkg / "ark-battle" / "dependencies" / "player" / "ArkStudioPlayer.exe"
        dst_player.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(player_exe, dst_player)

        dst_codec = pkg / "ark-battle" / "dependencies" / "lz4ak-native" / "lz4ak_native.dll"
        dst_codec.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(codec_dll, dst_codec)

        if include_unity_runtime:
            rt_src = (unity_runtime_dir or (ARK_BATTLE_ROOT / "dependencies" / "unity-runtime")).resolve()
            dst_rt = pkg / "ark-battle" / "dependencies" / "unity-runtime"
            dst_rt.mkdir(parents=True, exist_ok=True)
            for dll in ("UnityPlayer.dll", "baselib.dll"):
                src_dll = rt_src / dll
                if not src_dll.is_file():
                    raise FileNotFoundError(
                        f"--include-unity-runtime specified, but missing {src_dll} (run fetch_unity_runtime.py first)"
                    )
                shutil.copy2(src_dll, dst_rt / dll)

        dst_web = pkg / "ark-battle" / "tools" / "map_editor" / "web" / "dist"
        if dst_web.exists():
            shutil.rmtree(dst_web)
        shutil.copytree(web_dist, dst_web)

        # Install embedded Python 3.12.7 + win_amd64 wheels
        _install_embedded_python_and_wheels(pkg, cache_dir)

        # Write portable release metadata
        (pkg / "release.json").write_text(
            json.dumps(
                {
                    "product": "ArkStudio",
                    "version": version,
                    "target": "windows-x86_64",
                    "python_embed": PYTHON_EMBED_VERSION,
                    "zero_prerequisites": True,
                    "unity_runtime_bundled": bool(include_unity_runtime),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

        files = _gate_package(pkg, allow_unity_runtime=include_unity_runtime)

        if smoke:
            if sys.platform != "win32":
                print("[portable] Skipping Windows python.exe smoke test on non-Windows host.", flush=True)
            else:
                print("[portable] Running bundled python\\python.exe smoke test...", flush=True)
                subprocess.run(
                    [
                        str(pkg / "python" / "python.exe"),
                        "-X",
                        "utf8",
                        "-B",
                        "-c",
                        "import ctypes, UnityPy, PIL, numpy, pydantic, bson, jsonschema; "
                        "assert UnityPy.__version__ == '1.25.4', UnityPy.__version__; "
                        "from UnityPy.helpers.Tpk import get_typetree, get_typetree_node; "
                        "assert get_typetree() is not None; "
                        "from arkstudio.core.runtime_paths import DEPENDENCIES; "
                        "ctypes.CDLL(str(DEPENDENCIES / 'lz4ak-native' / 'lz4ak_native.dll')); "
                        "from map_editor.routes.setup_routes import collect_setup_status; "
                        "st = collect_setup_status(); "
                        "assert st['ok'] and any(c['id']=='lz4ak' and c['ok'] for c in st['checks']); "
                        "assert any(c['id']=='player' and c['ok'] for c in st['checks']); "
                        "print('PORTABLE SMOKE OK:', UnityPy.__version__, st['tools']['python'])",
                    ],
                    cwd=str(pkg),
                    check=True,
                )

        print(f"[portable] Packing {len(files)} files into {target_zip.name}...", flush=True)
        staged_zip = work / target_zip.name
        with ZipFile(staged_zip, "w", compression=ZIP_DEFLATED, compresslevel=6) as zf:
            for f in files:
                zf.write(f, f.relative_to(work).as_posix())
        sha = _sha256(staged_zip)
        sha_file = target_zip.with_suffix(".zip.sha256")
        os.replace(staged_zip, target_zip)
        sha_file.write_text(f"{sha}  {target_zip.name}\n", encoding="ascii")

    size_mb = target_zip.stat().st_size / (1024 * 1024)
    print(f"[DONE] Built {target_zip} ({size_mb:.1f} MB, sha256={sha[:16]}...)", flush=True)
    return target_zip


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", default="0.1.0")
    ap.add_argument("--release-dir", type=Path, default=REPO_ROOT / "release")
    ap.add_argument("--player", type=Path, default=ARK_BATTLE_ROOT / "dependencies" / "player" / "ArkStudioPlayer.exe")
    ap.add_argument("--codec", type=Path, default=ARK_BATTLE_ROOT / "dependencies" / "lz4ak-native" / "lz4ak_native.dll")
    ap.add_argument("--web-dist", type=Path, default=TOOLS_DIR / "map_editor" / "web" / "dist")
    ap.add_argument("--output", type=Path, default=ARK_BATTLE_ROOT / "state" / "dist")
    ap.add_argument("--cache-dir", type=Path, default=ARK_BATTLE_ROOT / "state" / "portable_cache")
    ap.add_argument(
        "--include-unity-runtime",
        action="store_true",
        help="Also bundle UnityPlayer.dll and baselib.dll from --unity-runtime so users need zero Unity download.",
    )
    ap.add_argument(
        "--unity-runtime",
        type=Path,
        default=ARK_BATTLE_ROOT / "dependencies" / "unity-runtime",
        help="Directory containing standard Unity 2021.3.39f1 UnityPlayer.dll and baselib.dll.",
    )
    ap.add_argument("--smoke", action="store_true", help="Run bundled python.exe smoke test (Windows only).")
    args = ap.parse_args(argv)
    build_portable(
        version=args.version,
        release_dir=args.release_dir.resolve(),
        player_exe=args.player.resolve(),
        codec_dll=args.codec.resolve(),
        web_dist=args.web_dist.resolve(),
        output_dir=args.output.resolve(),
        cache_dir=args.cache_dir.resolve(),
        include_unity_runtime=bool(args.include_unity_runtime),
        unity_runtime_dir=args.unity_runtime.resolve(),
        smoke=bool(args.smoke),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
