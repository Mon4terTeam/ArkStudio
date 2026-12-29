#!/usr/bin/env python3
"""Download and MD5-verify historical Arknights AssetBundles from Hypergryph's official CDN.

Reads `ark-battle/data/historical_ab_manifest.json` and fetches missing or checksum-mismatched
`.ab` bundles from `ak.hycdn.cn` into `state_root() / "historical_ab"` so users can generate
100% of all 121 official map themes, all 39 `_common_functional` 3D tiles, and all functional
`skin_variants` locally alongside the official PC 2.8.01 client.

Pure Python standard library implementation (ZERO external dependencies, atomic sibling temp
writes, identical behavior on Windows, macOS, and Linux).

Usage:
    python ark-battle/tools/fetch_historical_ab.py
    python ark-battle/tools/fetch_historical_ab.py --themes-only
    python ark-battle/tools/fetch_historical_ab.py --verify-only
    python ark-battle/tools/fetch_historical_ab.py --out-root path/to/historical_ab --workers 6
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time
from typing import Any, Callable
import urllib.error
import urllib.request
import zipfile

ARK_BATTLE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST_PATH = ARK_BATTLE_ROOT / "data" / "historical_ab_manifest.json"
USER_AGENT = "ArkStudio/0.1"
CHUNK_SIZE = 256 * 1024

if str(ARK_BATTLE_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))


def _resolve_default_out_root() -> Path:
    try:
        from arkstudio.core.runtime_paths import state_root  # type: ignore

        return (state_root() / "historical_ab").resolve()
    except Exception:
        return (ARK_BATTLE_ROOT / "state" / "historical_ab").resolve()


def _log(msg: str) -> None:
    print(msg, flush=True)


def _file_md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK_SIZE), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _safe_target_path(out_root: Path, rel_path: str) -> Path:
    parts = [p for p in rel_path.replace("\\", "/").split("/") if p]
    if not parts or any(p in (".", "..") for p in parts) or rel_path.startswith(("/", "\\")):
        raise ValueError(f"Unsafe rel_path in manifest: {rel_path!r}")
    root_resolved = out_root.resolve()
    target = root_resolved.joinpath(*parts).resolve()
    try:
        target.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError(f"Manifest rel_path escapes out_root: {rel_path!r}") from exc
    return target


def _is_theme_or_functional_entry(entry: dict[str, Any]) -> bool:
    used_by = entry.get("used_by") or []
    return any(
        isinstance(tag, str) and (tag.startswith("theme:") or tag.startswith("functional:"))
        for tag in used_by
    )


def load_manifest(
    manifest_path: Path | None = None,
    *,
    themes_only: bool = False,
) -> list[dict[str, Any]]:
    path = (manifest_path or DEFAULT_MANIFEST_PATH).resolve()
    raw = json.loads(path.read_text(encoding="utf-8"))
    if int(raw.get("schema_version") or 0) != 1:
        raise ValueError(f"Unsupported historical_ab manifest schema_version in {path}")
    entries = list(raw.get("entries") or [])
    if themes_only:
        entries = [e for e in entries if _is_theme_or_functional_entry(e)]
    return entries


def _verify_local_file(target: Path, expected_size: int, expected_md5: str) -> tuple[bool, str]:
    if not target.is_file():
        return False, "missing"
    actual_size = target.stat().st_size
    if actual_size != expected_size:
        return False, f"size mismatch ({actual_size} != {expected_size})"
    actual_md5 = _file_md5(target)
    if actual_md5 != expected_md5.lower():
        return False, f"md5 mismatch ({actual_md5} != {expected_md5.lower()})"
    return True, "ok"


@dataclass
class FetchResult:
    rel_path: str
    status: str  # "cached" | "downloaded" | "verified" | "missing" | "failed"
    downloaded_bytes: int = 0
    extracted_bytes: int = 0
    error: str = ""


def _download_to_file(url: str, dst: Path, *, timeout: int) -> int:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    downloaded = 0
    with urllib.request.urlopen(req, timeout=timeout) as resp, dst.open("wb") as out:
        if getattr(resp, "status", 200) != 200:
            raise RuntimeError(f"HTTP {resp.status} for {url}")
        while True:
            buf = resp.read(CHUNK_SIZE)
            if not buf:
                break
            out.write(buf)
            downloaded += len(buf)
    return downloaded


def _extract_zip_and_verify(
    zip_path: Path,
    tmp_ab: Path,
    *,
    rel_path: str,
    expected_size: int,
    expected_md5: str,
) -> int:
    expected_inner = rel_path.split("/", 1)[1] if "/" in rel_path else rel_path
    with zipfile.ZipFile(zip_path, "r") as zf:
        members = [m for m in zf.namelist() if not m.endswith("/")]
        if not members:
            raise ValueError("ZIP archive is empty")
        if len(members) == 1:
            chosen = members[0]
        elif expected_inner in members:
            chosen = expected_inner
        else:
            raise ValueError(f"Ambiguous ZIP archive entries {members!r} (expected {expected_inner!r})")

        hasher = hashlib.md5()
        written = 0
        with zf.open(chosen, "r") as src, tmp_ab.open("wb") as dst:
            while True:
                buf = src.read(CHUNK_SIZE)
                if not buf:
                    break
                dst.write(buf)
                hasher.update(buf)
                written += len(buf)

    if written != expected_size:
        raise ValueError(f"Extracted size mismatch: {written} != {expected_size}")
    actual_md5 = hasher.hexdigest().lower()
    if actual_md5 != expected_md5.lower():
        raise ValueError(f"Extracted MD5 mismatch: {actual_md5} != {expected_md5.lower()}")
    return written


def _process_entry(
    entry: dict[str, Any],
    *,
    out_root: Path,
    verify_only: bool,
    force: bool,
    retries: int,
    timeout: int,
) -> FetchResult:
    rel_path = str(entry["rel_path"])
    url = str(entry["url"])
    archive_format = str(entry.get("archive_format") or "zip_dat")
    expected_md5 = str(entry["md5"]).lower()
    expected_size = int(entry["size"])

    try:
        target = _safe_target_path(out_root, rel_path)
    except Exception as exc:
        return FetchResult(rel_path=rel_path, status="failed", error=str(exc))

    valid, reason = _verify_local_file(target, expected_size, expected_md5)
    if verify_only:
        if valid:
            return FetchResult(rel_path=rel_path, status="verified", extracted_bytes=expected_size)
        return FetchResult(rel_path=rel_path, status="missing", error=reason)

    if valid and not force:
        return FetchResult(rel_path=rel_path, status="cached", extracted_bytes=expected_size)

    target.parent.mkdir(parents=True, exist_ok=True)
    tid = threading.get_ident()
    pid = os.getpid()
    tmp_dat = target.parent / f".{target.name}.{pid}.{tid}.dat.tmp"
    tmp_ab = target.parent / f".{target.name}.{pid}.{tid}.ab.tmp"

    last_err = ""
    for attempt in range(1, max(1, retries) + 1):
        try:
            if archive_format == "zip_dat":
                dl_bytes = _download_to_file(url, tmp_dat, timeout=timeout)
                extracted = _extract_zip_and_verify(
                    tmp_dat,
                    tmp_ab,
                    rel_path=rel_path,
                    expected_size=expected_size,
                    expected_md5=expected_md5,
                )
                os.replace(tmp_ab, target)
                return FetchResult(
                    rel_path=rel_path,
                    status="downloaded",
                    downloaded_bytes=dl_bytes,
                    extracted_bytes=extracted,
                )
            elif archive_format == "raw_ab":
                dl_bytes = _download_to_file(url, tmp_ab, timeout=timeout)
                if dl_bytes != expected_size:
                    raise ValueError(f"Downloaded size mismatch: {dl_bytes} != {expected_size}")
                actual_md5 = _file_md5(tmp_ab)
                if actual_md5 != expected_md5:
                    raise ValueError(f"Downloaded MD5 mismatch: {actual_md5} != {expected_md5}")
                os.replace(tmp_ab, target)
                return FetchResult(
                    rel_path=rel_path,
                    status="downloaded",
                    downloaded_bytes=dl_bytes,
                    extracted_bytes=dl_bytes,
                )
            else:
                raise ValueError(f"Unsupported archive_format: {archive_format!r}")
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            if attempt < max(1, retries):
                time.sleep(min(8.0, 1.5 * attempt))
        finally:
            tmp_dat.unlink(missing_ok=True)
            tmp_ab.unlink(missing_ok=True)

    return FetchResult(rel_path=rel_path, status="failed", error=last_err)


def ensure_historical_ab(
    *,
    manifest_path: Path | None = None,
    out_root: Path | None = None,
    workers: int = 4,
    verify_only: bool = False,
    themes_only: bool = False,
    force: bool = False,
    retries: int = 3,
    timeout: int = 60,
    progress: Callable[[str], None] = _log,
) -> dict[str, Any]:
    t0 = time.monotonic()
    resolved_manifest = (manifest_path or DEFAULT_MANIFEST_PATH).resolve()
    resolved_out = (out_root or _resolve_default_out_root()).resolve()
    entries = load_manifest(resolved_manifest, themes_only=themes_only)

    scope_label = "themes+functional only" if themes_only else "all historical bundles"
    mode_label = "VERIFY" if verify_only else "FETCH"
    est_mb = sum(int(e.get("archive_size") or e.get("size") or 0) for e in entries) / (1024 * 1024)
    progress(
        f"[historical-ab] {mode_label} {len(entries)} bundle(s) ({scope_label}, ~{est_mb:.1f} MB archive) "
        f"-> {resolved_out}"
    )

    if not verify_only:
        resolved_out.mkdir(parents=True, exist_ok=True)

    results: list[FetchResult] = []
    lock = threading.Lock()
    done = 0
    total = len(entries)
    max_workers = max(1, int(workers))

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_map = {
            pool.submit(
                _process_entry,
                entry,
                out_root=resolved_out,
                verify_only=verify_only,
                force=force,
                retries=retries,
                timeout=timeout,
            ): entry
            for entry in entries
        }
        for fut in as_completed(future_map):
            res = fut.result()
            results.append(res)
            with lock:
                done += 1
                if res.status == "downloaded":
                    mb = res.downloaded_bytes / (1024 * 1024)
                    progress(f"  [{done:2d}/{total:2d}] DOWNLOADED {res.rel_path} ({mb:.2f} MB, MD5 OK)")
                elif res.status == "cached":
                    progress(f"  [{done:2d}/{total:2d}] CACHED     {res.rel_path} (MD5 OK)")
                elif res.status == "verified":
                    progress(f"  [{done:2d}/{total:2d}] VERIFIED   {res.rel_path} (MD5 OK)")
                else:
                    progress(f"  [{done:2d}/{total:2d}] {res.status.upper():10s} {res.rel_path} -- {res.error}")

    downloaded_cnt = sum(1 for r in results if r.status == "downloaded")
    cached_cnt = sum(1 for r in results if r.status == "cached")
    verified_cnt = sum(1 for r in results if r.status == "verified")
    failed = [r for r in results if r.status in ("failed", "missing")]
    total_dl_bytes = sum(r.downloaded_bytes for r in results)
    elapsed = time.monotonic() - t0

    progress(
        f"[historical-ab] Done in {elapsed:.1f}s | "
        f"downloaded={downloaded_cnt}, cached={cached_cnt}, verified={verified_cnt}, "
        f"failed={len(failed)} | downloaded={total_dl_bytes / (1024 * 1024):.2f} MB"
    )
    return {
        "manifest": str(resolved_manifest),
        "out_root": str(resolved_out),
        "total": total,
        "downloaded": downloaded_cnt,
        "cached": cached_cnt,
        "verified": verified_cnt,
        "failed": len(failed),
        "downloaded_bytes": total_dl_bytes,
        "elapsed_seconds": round(elapsed, 2),
        "failures": [{"rel_path": r.rel_path, "status": r.status, "error": r.error} for r in failed],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fetch and MD5-verify historical Arknights AssetBundles from Hypergryph official CDN."
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST_PATH,
        help="Path to historical_ab_manifest.json (default: ark-battle/data/historical_ab_manifest.json).",
    )
    parser.add_argument(
        "--out-root",
        type=Path,
        default=None,
        help="Destination root directory (default: state_root() / 'historical_ab').",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=4,
        help="Concurrent download worker threads (default: 4).",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Verify local files against manifest sizes & MD5s without downloading.",
    )
    parser.add_argument(
        "--themes-only",
        action="store_true",
        help="Only select bundles required for official map themes and _common_functional tiles.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download files even if local files already match manifest MD5.",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=3,
        help="Retry attempts per file on transient network errors (default: 3).",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=60,
        help="HTTP request timeout in seconds (default: 60).",
    )
    args = parser.parse_args(argv)

    summary = ensure_historical_ab(
        manifest_path=args.manifest,
        out_root=args.out_root,
        workers=args.workers,
        verify_only=args.verify_only,
        themes_only=args.themes_only,
        force=args.force,
        retries=args.retries,
        timeout=args.timeout,
    )
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
