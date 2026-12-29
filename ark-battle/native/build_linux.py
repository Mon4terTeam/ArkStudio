#!/usr/bin/env python3
"""Cross-compile our custom ArkStudioPlayer.exe on Linux/macOS using clang-cl + lld-link + xwin."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time


NATIVE_DIR = Path(__file__).resolve().parent
ROOT = NATIVE_DIR.parent
TOOLCHAIN = ROOT / "toolchain"
XWIN = TOOLCHAIN / "xwin"
MINHOOK = TOOLCHAIN / "minhook-1.3.4"
QUICKJS = TOOLCHAIN / "quickjs-ng"
BUILD_DIR = NATIVE_DIR / "build-linux"
OUTPUT_EXE = ROOT / "dependencies/player/ArkStudioPlayer.exe"

_SOURCES_MANIFEST = json.loads((NATIVE_DIR / "sources.json").read_text("utf-8"))
CPP_SOURCES: list[str] = list(_SOURCES_MANIFEST["cpp_sources"])
MINHOOK_SOURCES: list[str] = list(_SOURCES_MANIFEST["minhook_sources"])
QUICKJS_SOURCES: list[str] = list(_SOURCES_MANIFEST["quickjs_sources"])


def _find_tool(names: tuple[str, ...]) -> str:
    extra_dirs = []
    if sys.platform == "darwin":
        extra_dirs.extend([
            Path("/opt/homebrew/opt/llvm/bin"),
            Path("/opt/homebrew/opt/lld/bin"),
            Path("/usr/local/opt/llvm/bin"),
            Path("/usr/local/opt/lld/bin"),
        ])
    for name in names:
        path = shutil.which(name)
        if path:
            return path
        for d in extra_dirs:
            cand = d / name
            if cand.is_file() and os.access(cand, os.X_OK):
                return str(cand)
    raise RuntimeError(f"Required tool not found: {names}")


def build() -> Path:
    t0 = time.monotonic()
    # Keep `ark-engine.d.ts` automatically synced from the single source `ark_script_api.inl`
    sys.path.insert(0, str(NATIVE_DIR))
    import gen_ark_dts
    if gen_ark_dts.sync_dts():
        print("[build] Synced ark-engine.d.ts from ark_script_api.inl")

    clang_cl = _find_tool(("clang-cl-19", "clang-cl-22", "clang-cl"))
    lld_link = _find_tool(("lld-link", "lld-link-19", "lld-link-22"))

    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_EXE.parent.mkdir(parents=True, exist_ok=True)

    includes = [
        f"/imsvc{XWIN / 'crt/include'}",
        f"/imsvc{XWIN / 'sdk/include/ucrt'}",
        f"/imsvc{XWIN / 'sdk/include/um'}",
        f"/imsvc{XWIN / 'sdk/include/shared'}",
        f"/I{MINHOOK / 'include'}",
        f"/imsvc{TOOLCHAIN}",
        f"/imsvc{QUICKJS}",
        f"/I{NATIVE_DIR}",
    ]

    jobs: list[tuple[str, list[str], Path]] = []
    for src in CPP_SOURCES:
        src_path = NATIVE_DIR / src
        obj_path = BUILD_DIR / f"ark_{src_path.stem}.obj"
        cmd = [
            clang_cl,
            "--target=x86_64-pc-windows-msvc",
            "/nologo",
            "/utf-8",
            "/std:c++20",
            "/O2",
            "/EHsc",
            "/MD",
            "/W4",
            "/WX",
            "-Wno-nonportable-include-path",
            "-Wno-microsoft-include",
            "-Wno-ignored-attributes",
            "-Wno-missing-field-initializers",
            "/c",
            *includes,
            f"/Fo{obj_path}",
            "--",
            str(src_path),
        ]
        jobs.append((src, cmd, obj_path))

    for src in MINHOOK_SOURCES:
        src_path = MINHOOK / src
        obj_path = BUILD_DIR / f"minhook_{src_path.stem}.obj"
        cmd = [
            clang_cl,
            "--target=x86_64-pc-windows-msvc",
            "/nologo",
            "/utf-8",
            "/TC",
            "/O2",
            "/MD",
            "/W1",
            "-Wno-nonportable-include-path",
            "/c",
            *includes,
            f"/Fo{obj_path}",
            "--",
            str(src_path),
        ]
        jobs.append((src, cmd, obj_path))

    for src in QUICKJS_SOURCES:
        src_path = QUICKJS / src
        obj_path = BUILD_DIR / f"qjs_{src_path.stem}.obj"
        cmd = [
            clang_cl,
            "--target=x86_64-pc-windows-msvc",
            "/nologo",
            "/utf-8",
            "/TC",
            "/std:c11",
            "/O2",
            "/MD",
            "/W1",
            "/DWIN32_LEAN_AND_MEAN",
            "/D_WIN32_WINNT=0x0601",
            "/D_CRT_SECURE_NO_WARNINGS",
            "-Wno-nonportable-include-path",
            "-Wno-sign-compare",
            "-Wno-unused-parameter",
            "-Wno-implicit-fallthrough",
            "-Wno-missing-field-initializers",
            "-Wno-deprecated-declarations",
            "/c",
            *includes,
            f"/Fo{obj_path}",
            "--",
            str(src_path),
        ]
        jobs.append((f"quickjs/{src}", cmd, obj_path))

    def _run(job: tuple[str, list[str], Path]) -> Path:
        label, cmd, obj = job
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            sys.stderr.write(f"=== FAILED compiling {label} ===\n{res.stdout}\n{res.stderr}\n")
            raise RuntimeError(f"Compilation failed for {label}")
        if res.stderr.strip():
            sys.stderr.write(f"[{label}] {res.stderr.strip()}\n")
        return obj

    print(f"[build] Compiling {len(jobs)} units with {clang_cl}...", flush=True)
    with ThreadPoolExecutor(max_workers=min(len(jobs), os.cpu_count() or 8)) as pool:
        objects = list(pool.map(_run, jobs))

    link_cmd = [
        lld_link,
        "/NOLOGO",
        "/MACHINE:X64",
        "/SUBSYSTEM:WINDOWS",
        "/STACK:8388608",
        "/INCREMENTAL:NO",
        "/DYNAMICBASE",
        "/NXCOMPAT",
        f"/MANIFEST:EMBED",
        f"/MANIFESTINPUT:{NATIVE_DIR / 'ArkStudioPlayer.manifest'}",
        f"/OUT:{OUTPUT_EXE}",
        f"/LIBPATH:{XWIN / 'crt/lib/x86_64'}",
        f"/LIBPATH:{XWIN / 'sdk/lib/ucrt/x86_64'}",
        f"/LIBPATH:{XWIN / 'sdk/lib/um/x86_64'}",
        *[str(o) for o in objects],
        "kernel32.lib",
        "user32.lib",
        "bcrypt.lib",
        "shell32.lib",
        "advapi32.lib",
        "ws2_32.lib",
    ]
    print(f"[build] Linking {OUTPUT_EXE} with {lld_link}...", flush=True)
    res = subprocess.run(link_cmd, capture_output=True, text=True)
    if res.returncode != 0:
        sys.stderr.write(f"=== LINK FAILED ===\n{res.stdout}\n{res.stderr}\n")
        raise RuntimeError("Linking failed")
    if res.stderr.strip():
        sys.stderr.write(res.stderr)

    print(
        f"[build] SUCCESS: {OUTPUT_EXE} ({OUTPUT_EXE.stat().st_size:,} bytes) in {time.monotonic() - t0:.2f}s",
        flush=True,
    )
    # Sync rebuilt executable into all prepared runtime directories (unlinking read-only copies first)
    synced = 0
    for dst in (ROOT / "state").glob("**/ArkStudioPlayer.exe"):
        try:
            dst.unlink()
            shutil.copy2(OUTPUT_EXE, dst)
            synced += 1
        except OSError as exc:
            sys.stderr.write(f"[build] WARN: failed to sync {dst}: {exc}\n")
    if synced:
        print(f"[build] Synced {OUTPUT_EXE.name} to {synced} runtime directories.", flush=True)
    return OUTPUT_EXE


if __name__ == "__main__":
    build()
