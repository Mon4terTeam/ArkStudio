#!/usr/bin/env python3
"""Generate the 100% FULL, identical `ark-battle/state/theme_packs/` suite locally.

Executes a complete 4-stage pipeline from the user's official Arknights PC client + verified
historical scene `.ab` archive (ZERO Unity launch required, resumable & multiprocess):
  - Stage 1 (Historical Scene ABs): invokes `fetch_historical_ab.py` (unless `--skip-historical`)
    to fetch & SHA-256 verify all 27 archived historical scene `.ab` bundles into
    `state/historical_ab/` (needed for 14 historical themes + 7 historical functional tiles +
    historical skin variants).
  - Stage 2 (ALL 121 Official Theme Packs): extracts & exports all 121 official standalone
    coordinate-free Theme Packs v2 in parallel (`ProcessPoolExecutor`, `--workers`), and writes
    `index.json`, `_mechanics_catalog.json`, and `_water_catalog.json`.
  - Stage 3 (FULL `_common_functional`): exports the complete authentic functional tiles,
    floor-rune overlays, 3D meshes, and verified traps catalog (`_common_functional/`).
  - Stage 4 (FULL `skin_variants`): runs `scan_functional_skins_p1.py` + `scan_functional_skins_p2.py`,
    merges `shard1_results.json` + `shard2_results.json` into `skins_catalog.json`, and seeds
    `user_decisions.json` from `ark-battle/data/skin_user_decisions.json` if not yet present.

Modes:
  - `--all` (default when no mode flag is passed): complete 4-stage full build (121/121 themes
    + `_common_functional` + `skin_variants`).
  - `--themes <id...>`: build specific official theme(s) on demand and merge master catalogs.
  - `--functional-only`: ensure the 7 donor themes (and historical ABs) exist and build
    `_common_functional`.
  - `--skins-only`: run Stage 4 (`scan_functional_skins_p1/p2` + `merge_skin_shards` +
    seed `user_decisions.json`).
  - `--list`: display all 121 official themes with client/historical availability, local install
    status, `_common_functional`, and `skin_variants` readiness.

Usage:
    python ark-battle/tools/build_theme_packs.py --all --client "E:\\Games\\Arknights"
    python ark-battle/tools/build_theme_packs.py --themes act35side act21side
    python ark-battle/tools/build_theme_packs.py --functional-only
    python ark-battle/tools/build_theme_packs.py --skins-only
    python ark-battle/tools/build_theme_packs.py --list
"""
from __future__ import annotations

import argparse
import atexit
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
import gc
import inspect
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
ARK_BATTLE_ROOT = TOOLS_DIR.parent
SRC_DIR = ARK_BATTLE_ROOT / "src"

for _p in (str(SRC_DIR), str(TOOLS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# 7 official themes whose brushes/props are directly referenced by `_common_functional`
FUNCTIONAL_DONOR_THEMES: tuple[str, ...] = (
    "act14side",   # 谢拉格 · 风雪过境 (BI-1 冰面)
    "act16side",   # 拉特兰 · 吾导先路 (GA-2 栏杆 / 默认编辑器模板)
    "act23side",   # 炎国玉门 · 旷古边关 (WB-8 阶梯 / 可通行高台)
    "act25side",   # 哥伦比亚 · 孤星实验室 (CW-8 重力按钮)
    "act31side",   # 炎国稻田 · 怀黍离 (HS-8 深坑 / 污染水田模板)
    "act3d0_08",   # 汐斯塔 · 火山 (OF-8 火山喷口)
    "act40side",   # 叙拉古 · 水岸庭院 (OR-9 边界围栏 / 水岸模板)
)

DEFAULT_WORKERS = min(8, max(2, os.cpu_count() or 4))

# Process-local worker state (initialized once per ProcessPoolExecutor worker for Windows `spawn` parity)
_WORKER_MECH_CTX: Any = None


def _dir_size_mb(path: Path) -> float:
    if not path.is_dir():
        return 0.0
    total = sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    return total / (1024 * 1024)


def _is_theme_installed(out_root: Path, cid: str) -> bool:
    p = out_root / cid
    return (p / "pack_manifest.json").is_file() and (p / "catalogs" / "brushes.json").is_file()


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _subproc_env() -> dict[str, str]:
    env = os.environ.copy()
    parts = [str(SRC_DIR), str(TOOLS_DIR)]
    if env.get("PYTHONPATH"):
        parts.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(parts)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _cleanup_worker_mech_ctx() -> None:
    global _WORKER_MECH_CTX
    if _WORKER_MECH_CTX is not None:
        try:
            _WORKER_MECH_CTX.close()
        except Exception:
            pass
        _WORKER_MECH_CTX = None


def _init_theme_worker(client_dir_str: str) -> None:
    """Initializer executed once per spawned worker process (Windows/macOS/Linux safe)."""
    global _WORKER_MECH_CTX
    if client_dir_str:
        os.environ["ARKSTUDIO_CLIENT_DIR"] = client_dir_str
    for _p in (str(SRC_DIR), str(TOOLS_DIR)):
        if _p not in sys.path:
            sys.path.insert(0, _p)

    from custom_map_kit.scripts.export_theme_packs_v2 import _MechanicsAuditContext
    from theme_adapters.light_extractor import _ensure_lz4ak_decoder

    _ensure_lz4ak_decoder()
    _WORKER_MECH_CTX = _MechanicsAuditContext()
    atexit.register(_cleanup_worker_mech_ctx)


def _build_one_theme_worker(
    cid: str,
    scene_ab_str: str,
    out_root_str: str,
    staging_root_str: str,
    waters_for_cid: list[dict[str, Any]],
    dossier_entry: dict[str, Any] | None,
    client_dir_str: str,
    keep_scene_packs: bool,
) -> tuple[str, dict[str, Any], dict[str, Any], float, float]:
    """Top-level picklable worker that imports one scene AB and exports its standalone Theme Pack v2."""
    global _WORKER_MECH_CTX
    if client_dir_str and os.environ.get("ARKSTUDIO_CLIENT_DIR") != client_dir_str:
        os.environ["ARKSTUDIO_CLIENT_DIR"] = client_dir_str
    for _p in (str(SRC_DIR), str(TOOLS_DIR)):
        if _p not in sys.path:
            sys.path.insert(0, _p)

    from custom_map_kit.scripts.export_theme_packs_v2 import (
        _MechanicsAuditContext,
        export_single_theme_pack,
    )
    from theme_adapters import scene_importer as _si_mod
    from theme_adapters.light_extractor import _ensure_lz4ak_decoder
    from theme_adapters.official_theme_registry import OFFICIAL_THEMES
    from theme_adapters.scene_importer import import_vanilla_scene

    _ensure_lz4ak_decoder()
    if _WORKER_MECH_CTX is None:
        _WORKER_MECH_CTX = _MechanicsAuditContext()
        atexit.register(_cleanup_worker_mech_ctx)

    meta = OFFICIAL_THEMES[cid]
    legacy_tag = meta["legacy_tag"]
    staging_root = Path(staging_root_str)
    out_root = Path(out_root_str)
    scene_ab = Path(scene_ab_str)

    stage_dir = staging_root / legacy_tag
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True, exist_ok=True)

    t_item = time.time()
    is_standalone = meta.get("source_mode") == "standalone"
    import_vanilla_scene(scene_ab=scene_ab, out_dir=stage_dir, standalone=is_standalone)
    dossier_by_tag = {legacy_tag: dossier_entry} if dossier_entry else {}
    waters_by_cid = {cid: waters_for_cid} if waters_for_cid else {}
    from theme_adapters.backfill_zero_shell_packs import _backfill_one_pack

    entry, mech_preset = export_single_theme_pack(
        cid,
        scene_packs_root=staging_root,
        theme_packs_root=out_root,
        dossier_by_tag=dossier_by_tag,
        waters_by_cid=waters_by_cid,
        mech_ctx=_WORKER_MECH_CTX,
        use_ab_grid=True,
    )
    _backfill_one_pack(out_root / cid, scene_pack_dir=stage_dir, scene_ab=scene_ab)
    if not keep_scene_packs and stage_dir.exists():
        shutil.rmtree(stage_dir, ignore_errors=True)

    # Keep UnityPy AB cache memory bounded across long-lived workers
    ab_cache = getattr(_si_mod, "_AB_ASSET_CACHE", None)
    if isinstance(ab_cache, dict) and len(ab_cache) > 128:
        ab_cache.clear()
        gc.collect()

    elapsed_s = time.time() - t_item
    size_mb = _dir_size_mb(out_root / cid)
    return cid, entry, mech_preset, elapsed_s, size_mb


def _merge_catalog_files(
    *,
    out_root: Path,
    new_index_entries: list[dict[str, Any]],
    new_mechanics_entries: list[dict[str, Any]],
    new_water_entries: list[dict[str, Any]],
    ab_win_root: Path,
    official_themes: dict[str, dict[str, Any]],
    ordered_ids: list[str],
) -> None:
    """Merge & backfill `index.json`, `_mechanics_catalog.json`, and `_water_catalog.json`."""
    order = {cid: idx for idx, cid in enumerate(ordered_ids)}

    # 1. index.json (preserve existing + backfill any installed pack + overlay newly built)
    index_path = out_root / "index.json"
    existing_idx: dict[str, dict[str, Any]] = {}
    if index_path.is_file():
        try:
            for item in json.loads(index_path.read_text(encoding="utf-8")).get("themes") or []:
                cid = str(item.get("canonical_id") or "")
                if cid in official_themes and _is_theme_installed(out_root, cid):
                    existing_idx[cid] = item
        except Exception:
            existing_idx = {}
    for cid in ordered_ids:
        if cid in existing_idx or not _is_theme_installed(out_root, cid):
            continue
        mf_path = out_root / cid / "pack_manifest.json"
        try:
            mf = json.loads(mf_path.read_text(encoding="utf-8"))
            if isinstance(mf, dict) and mf.get("canonical_id") == cid:
                existing_idx[cid] = {
                    "canonical_id": mf["canonical_id"],
                    "series_id": mf["series_id"],
                    "stage_id": mf["stage_id"],
                    "official_code": mf["official_code"],
                    "official_name": mf["official_name"],
                    "activity_name": mf["activity_name"],
                    "legacy_tag": mf["legacy_tag"],
                    "theme_label": mf["theme_label"],
                    "source_mode": mf["source_mode"],
                    "pack_dir": cid,
                    "capabilities": mf.get("capabilities") or {},
                    "stats": mf.get("stats") or {},
                }
        except Exception:
            pass
    for item in new_index_entries:
        cid = str(item.get("canonical_id") or "")
        if cid and not cid.startswith("_") and cid in official_themes:
            existing_idx[cid] = item
    final_themes = sorted(existing_idx.values(), key=lambda x: order.get(str(x["canonical_id"]), 999))
    index_payload = {
        "schema_version": 2,
        "count": len(final_themes),
        "one_to_one_count": sum(1 for t in final_themes if official_themes[t["canonical_id"]]["is_one_to_one"]),
        "one_to_many_count": sum(1 for t in final_themes if not official_themes[t["canonical_id"]]["is_one_to_one"]),
        "themes": final_themes,
    }
    _write_json_atomic(index_path, index_payload)

    # 2. _mechanics_catalog.json
    mech_path = out_root / "_mechanics_catalog.json"
    existing_mechs: dict[str, dict[str, Any]] = {}
    if mech_path.is_file():
        try:
            for item in json.loads(mech_path.read_text(encoding="utf-8")).get("presets") or []:
                cid = str(item.get("canonical_id") or "")
                if cid in official_themes and _is_theme_installed(out_root, cid):
                    existing_mechs[cid] = item
        except Exception:
            existing_mechs = {}
    for cid in ordered_ids:
        if cid in existing_mechs or not _is_theme_installed(out_root, cid):
            continue
        mp_path = out_root / cid / "mechanics_preset.json"
        if mp_path.is_file():
            try:
                mp = json.loads(mp_path.read_text(encoding="utf-8"))
                if isinstance(mp, dict) and mp.get("canonical_id") == cid:
                    existing_mechs[cid] = mp
            except Exception:
                pass
    for item in new_mechanics_entries:
        cid = str(item.get("canonical_id") or "")
        if cid in official_themes:
            existing_mechs[cid] = item
    final_mechs = sorted(existing_mechs.values(), key=lambda x: order.get(str(x["canonical_id"]), 999))
    tier_counts = {str(t): sum(1 for m in final_mechs if int(m.get("tier", 0)) == t) for t in (0, 1, 2, 3)}
    mech_payload = {
        "schema_version": 2,
        "count": len(final_mechs),
        "tier_counts": tier_counts,
        "highlight_camera_themes": [
            m["canonical_id"] for m in final_mechs if m.get("requires_dynamic_highlight_camera")
        ],
        "per_cell_ground_themes": [
            m["canonical_id"] for m in final_mechs if m.get("requires_per_cell_ground_graphics")
        ],
        "presets": final_mechs,
    }
    _write_json_atomic(mech_path, mech_payload)

    # 3. _water_catalog.json
    water_path = out_root / "_water_catalog.json"
    existing_w: dict[tuple[str, str], dict[str, Any]] = {}
    if water_path.is_file():
        try:
            for w in json.loads(water_path.read_text(encoding="utf-8")).get("waters") or []:
                if isinstance(w, dict) and w.get("canonical_theme_id") and w.get("water_id"):
                    existing_w[(str(w["canonical_theme_id"]), str(w["water_id"]))] = w
        except Exception:
            existing_w = {}
    for cid in ordered_ids:
        if not _is_theme_installed(out_root, cid):
            continue
        wp_path = out_root / cid / "catalogs" / "waters.json"
        if wp_path.is_file():
            try:
                raw_w = json.loads(wp_path.read_text(encoding="utf-8"))
                if isinstance(raw_w, list):
                    for w in raw_w:
                        if isinstance(w, dict) and w.get("canonical_theme_id") and w.get("water_id"):
                            existing_w.setdefault((str(w["canonical_theme_id"]), str(w["water_id"])), w)
            except Exception:
                pass
    for w in new_water_entries:
        existing_w[(str(w["canonical_theme_id"]), str(w["water_id"]))] = w
    final_waters = sorted(
        existing_w.values(),
        key=lambda x: (order.get(str(x["canonical_theme_id"]), 999), str(x["water_id"])),
    )
    merged_by_theme: dict[str, list[str]] = defaultdict(list)
    for w in final_waters:
        cid_w = str(w["canonical_theme_id"])
        wid_w = str(w["water_id"])
        if wid_w not in merged_by_theme[cid_w]:
            merged_by_theme[cid_w].append(wid_w)
    water_payload = {
        "schema_version": 2,
        "ab_win_root": str(ab_win_root.resolve()),
        "theme_count": len(merged_by_theme),
        "material_count": len(final_waters),
        "families": dict(Counter(w["water_family"] for w in final_waters)),
        "by_theme": dict(sorted(merged_by_theme.items())),
        "waters": final_waters,
    }
    _write_json_atomic(water_path, water_payload)


def _seed_user_decisions(skin_variants_root: Path, seed_decisions_path: Path | None) -> bool:
    """Seed `user_decisions.json` from bundled pure-JSON defaults only if not already present."""
    if seed_decisions_path is None or not seed_decisions_path.is_file():
        return False
    dst = skin_variants_root / "user_decisions.json"
    if dst.is_file():
        return False
    skin_variants_root.mkdir(parents=True, exist_ok=True)
    shutil.copy2(seed_decisions_path, dst)
    return True


def _merge_skin_shards_fallback(
    skin_variants_root: Path,
    *,
    seed_decisions_path: Path | None = None,
) -> dict[str, Any]:
    """Fallback shard merger matching `skins_catalog.json` schema v1 when `tile_skins.merge_skin_shards` is absent."""
    root = Path(skin_variants_root).resolve()
    root.mkdir(parents=True, exist_ok=True)

    confirmed: list[dict[str, Any]] = []
    ambiguous: list[dict[str, Any]] = []
    seen_conf: set[str] = set()
    seen_amb: set[str] = set()
    tile_keys_scanned = 0
    runtime_vfx_only: set[str] = set()

    for shard_name in ("shard1_results.json", "shard2_results.json"):
        sp = root / shard_name
        if not sp.is_file():
            continue
        doc = json.loads(sp.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            continue
        for item in doc.get("confirmed") or []:
            if not isinstance(item, dict):
                continue
            vid = str(item.get("variant_id") or "").strip()
            if vid and vid not in seen_conf:
                seen_conf.add(vid)
                confirmed.append(item)
        for item in doc.get("ambiguous") or []:
            if not isinstance(item, dict):
                continue
            cid = str(item.get("candidate_id") or "").strip()
            if cid and cid not in seen_amb:
                seen_amb.add(cid)
                ambiguous.append(item)
        st = doc.get("stats") if isinstance(doc.get("stats"), dict) else {}
        tile_keys_scanned += int(st.get("tile_keys_scanned") or 0)
        for rk in st.get("runtime_vfx_only_keys") or []:
            if str(rk or "").strip():
                runtime_vfx_only.add(str(rk).strip())

    confirmed.sort(key=lambda x: (str(x.get("tile_key") or ""), str(x.get("variant_id") or "")))
    ambiguous.sort(key=lambda x: (str(x.get("tile_key") or ""), str(x.get("candidate_id") or "")))

    payload: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "confirmed": confirmed,
        "ambiguous": ambiguous,
        "stats": {
            "tile_keys_scanned": tile_keys_scanned,
            "confirmed_count": len(confirmed),
            "ambiguous_count": len(ambiguous),
            "runtime_vfx_only_keys": sorted(runtime_vfx_only),
        },
    }
    _write_json_atomic(root / "skins_catalog.json", payload)
    _seed_user_decisions(root, seed_decisions_path)
    return payload


def _run_stage1_historical(env: dict[str, str]) -> tuple[bool, bool]:
    """Stage 1: ensure all 27 historical scene `.ab` bundles exist via `fetch_historical_ab.py`."""
    fetch_script = TOOLS_DIR / "fetch_historical_ab.py"
    if not fetch_script.is_file():
        print(
            "[themes] Stage 1 skipped: `ark-battle/tools/fetch_historical_ab.py` not found.",
            flush=True,
        )
        return False, True

    t_hist = time.time()
    print("[themes] Stage 1/4: Ensuring archived historical scene .ab bundles (fetch_historical_ab.py)...", flush=True)
    proc = subprocess.run(
        [sys.executable, str(fetch_script)],
        cwd=str(ARK_BATTLE_ROOT.parent),
        env=env,
        check=False,
    )
    if proc.returncode != 0:
        print(
            f"[WARN] Stage 1 (fetch_historical_ab.py) exited with code {proc.returncode} "
            f"after {time.time() - t_hist:.1f}s; continuing with locally available ABs.",
            file=sys.stderr,
            flush=True,
        )
        return True, False
    print(f"[themes] Stage 1/4 OK ({time.time() - t_hist:.1f}s).", flush=True)
    return True, True


def _run_stage4_skins(
    out_root: Path,
    *,
    force: bool,
    force_scan: bool,
    rescan_skins: bool = False,
    verify: bool = False,
    workers: int = DEFAULT_WORKERS,
    env: dict[str, str],
) -> int:
    """Stage 4: build full `skin_variants/` via fast recipe hydration (default) or `--rescan-skins` discovery."""
    skin_root = out_root / "_common_functional" / "skin_variants"
    catalog_path = skin_root / "skins_catalog.json"
    seed_decisions = ARK_BATTLE_ROOT / "data" / "skin_user_decisions.json"
    seed_arg = seed_decisions if seed_decisions.is_file() else None
    eff_workers = max(1, int(workers or 1))

    if not force and not force_scan and not rescan_skins and catalog_path.is_file():
        seeded = _seed_user_decisions(skin_root, seed_arg)
        seed_note = " (seeded user_decisions.json)" if seeded else ""
        print(
            f"[themes] Stage 4/4: skin_variants/skins_catalog.json already installed{seed_note} "
            f"(use --force to rebuild or --rescan-skins to rediscover).",
            flush=True,
        )
        return 0

    t_skins = time.time()
    recipe_catalog = ARK_BATTLE_ROOT / "data" / "theme_build_meta" / "skins_catalog.json"
    hydrate_script = TOOLS_DIR / "custom_map_kit" / "scripts" / "hydrate_skins_from_catalog.py"
    if not rescan_skins and recipe_catalog.is_file() and hydrate_script.is_file():
        print(
            f"[themes] Stage 4/4: Fast recipe-based skin hydration (829 skins, workers={eff_workers})...",
            flush=True,
        )
        cmd = [
            sys.executable,
            str(hydrate_script),
            "--theme-packs-root",
            str(out_root),
            "--workers",
            str(eff_workers),
        ]
        if force or force_scan:
            cmd.append("--force")
        if verify:
            cmd.append("--verify")
        rc_h = subprocess.run(cmd, cwd=str(ARK_BATTLE_ROOT.parent), env=env, check=False).returncode
        if rc_h != 0:
            print(f"[ERROR] hydrate_skins_from_catalog.py failed with exit={rc_h}", file=sys.stderr, flush=True)
            return rc_h
        _seed_user_decisions(skin_root, seed_arg)
        return 0

    p1_script = TOOLS_DIR / "custom_map_kit" / "scripts" / "scan_functional_skins_p1.py"
    p2_script = TOOLS_DIR / "custom_map_kit" / "scripts" / "scan_functional_skins_p2.py"
    for sc in (p1_script, p2_script):
        if not sc.is_file():
            print(f"[ERROR] Missing skin scanner script: {sc}", file=sys.stderr, flush=True)
            return 1

    skin_root.mkdir(parents=True, exist_ok=True)
    shard1_path = skin_root / "shard1_results.json"
    shard2_path = skin_root / "shard2_results.json"

    if force or force_scan or not shard1_path.is_file():
        print(
            f"[themes] Stage 4/4 [1/3]: Scanning functional tile skins Part 1 "
            f"(portals/stairs/hazards, workers={eff_workers})...",
            flush=True,
        )
        rc1 = subprocess.run(
            [
                sys.executable,
                str(p1_script),
                "--theme-packs-root",
                str(out_root),
                "--workers",
                str(eff_workers),
            ],
            cwd=str(ARK_BATTLE_ROOT.parent),
            env=env,
            check=False,
        ).returncode
        if rc1 != 0:
            print(f"[ERROR] scan_functional_skins_p1.py failed with exit={rc1}", file=sys.stderr, flush=True)
            return rc1
    else:
        print("[themes] Stage 4/4 [1/3]: Reusing existing shard1_results.json (use --force to rescan).", flush=True)

    if force or force_scan or not shard2_path.is_file():
        print(
            f"[themes] Stage 4/4 [2/3]: Scanning functional tile skins Part 2 "
            f"(runes/foliage/fences/themes, workers={eff_workers})...",
            flush=True,
        )
        rc2 = subprocess.run(
            [
                sys.executable,
                str(p2_script),
                "--theme-packs-root",
                str(out_root),
                "--workers",
                str(eff_workers),
            ],
            cwd=str(ARK_BATTLE_ROOT.parent),
            env=env,
            check=False,
        ).returncode
        if rc2 != 0:
            print(f"[ERROR] scan_functional_skins_p2.py failed with exit={rc2}", file=sys.stderr, flush=True)
            return rc2
    else:
        print("[themes] Stage 4/4 [2/3]: Reusing existing shard2_results.json (use --force to rescan).", flush=True)

    print("[themes] Stage 4/4 [3/3]: Merging shard1 + shard2 into skins_catalog.json & seeding user_decisions.json...", flush=True)
    try:
        from map_editor.catalogs.tile_skins import merge_skin_shards as _merge_fn
    except ImportError:
        _merge_fn = _merge_skin_shards_fallback

    merged = _merge_fn(skin_root, seed_decisions_path=seed_arg)
    _seed_user_decisions(skin_root, seed_arg)

    stats = merged.get("stats") if isinstance(merged, dict) and isinstance(merged.get("stats"), dict) else {}
    n_conf = int(stats.get("confirmed_count", len(merged.get("confirmed") or []) if isinstance(merged, dict) else 0))
    n_amb = int(stats.get("ambiguous_count", len(merged.get("ambiguous") or []) if isinstance(merged, dict) else 0))
    print(
        f"[themes] Stage 4/4 OK ({time.time() - t_skins:.1f}s | "
        f"confirmed={n_conf}, ambiguous={n_amb}, {_dir_size_mb(skin_root):.1f} MB)",
        flush=True,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Build the complete ArkStudio custom-map theme pack suite locally from the user's "
            "Arknights PC client + verified historical scene AB archive (121/121 themes + "
            "_common_functional + full skin_variants)."
        )
    )
    mode = parser.add_mutually_exclusive_group(required=False)
    mode.add_argument(
        "--all",
        action="store_true",
        help="Run the complete 4-stage full build: historical ABs + all 121 themes + _common_functional + skin_variants (default).",
    )
    mode.add_argument(
        "--themes",
        nargs="+",
        metavar="THEME",
        help="Build specific official theme(s) by canonical ID or legacy tag (e.g. act16side act31side).",
    )
    mode.add_argument(
        "--functional-only",
        action="store_true",
        help="Ensure historical ABs + the 7 donor themes exist and build _common_functional.",
    )
    mode.add_argument(
        "--skins-only",
        action="store_true",
        help="Run Stage 4 only (scan_functional_skins_p1 + p2 + merge skins_catalog.json + seed user_decisions.json).",
    )
    mode.add_argument(
        "--list",
        action="store_true",
        help="List all 121 official themes with availability, local install status, _common_functional, and skin_variants.",
    )
    parser.add_argument("--client", default="", help="Optional Arknights PC client root directory.")
    parser.add_argument("--out-root", type=Path, default=None, help="Output theme_packs root (default: state/theme_packs).")
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        help=f"Parallel worker processes for Stage 2-4 export & skin scanning (default: {DEFAULT_WORKERS}; use 1 for sequential).",
    )
    parser.add_argument("--force", action="store_true", help="Rebuild already-installed theme packs and skin variants.")
    parser.add_argument(
        "--rescan-skins",
        action="store_true",
        help="Force full discovery-based skin rescan (p1+p2 across 3,100+ levels) instead of fast recipe hydration.",
    )
    parser.add_argument("--skip-historical", action="store_true", help="Skip Stage 1 (fetch_historical_ab.py).")
    parser.add_argument("--skip-functional", action="store_true", help="Skip Stage 3 (_common_functional).")
    parser.add_argument("--skip-skins", action="store_true", help="Skip Stage 4 (skin_variants).")
    parser.add_argument("--with-functional", action="store_true", help="Also build _common_functional when using --themes.")
    parser.add_argument("--with-skins", action="store_true", help="Also build skin_variants when using --themes or --functional-only.")
    parser.add_argument("--keep-scene-packs", action="store_true", help="Keep temporary intermediate _scene_staging dir.")
    parser.add_argument("--verify", action="store_true", help="Run full verification checks after generation.")
    args = parser.parse_args(argv)

    # Default to --all when no explicit mode flag is passed
    full_mode = bool(args.all) or not any((args.themes, args.functional_only, args.skins_only, args.list))
    workers = max(1, int(args.workers or 1))

    # Set ARKSTUDIO_CLIENT_DIR before importing modules that resolve default paths
    client_dir_override = ""
    if args.client:
        client_path = Path(args.client).expanduser().resolve()
        if not client_path.is_dir():
            print(f"[ERROR] Client directory does not exist: {client_path}", file=sys.stderr)
            return 1
        client_dir_override = str(client_path)
        os.environ["ARKSTUDIO_CLIENT_DIR"] = client_dir_override

    from arkstudio.core.runtime_paths import default_client_ab_root, resolve_client_dir, state_root
    from custom_map_kit.scripts.export_functional_pack import (
        export_common_functional_pack,
        verify_common_functional_pack,
    )
    from custom_map_kit.scripts.export_theme_packs_v2 import (
        DEFAULT_DOSSIER_PATH,
        _MechanicsAuditContext,
        scan_official_water_materials,
        verify_exported_packs,
    )
    from theme_adapters.light_extractor import _ensure_lz4ak_decoder, find_stage_scene_ab
    from theme_adapters.official_theme_registry import (
        OFFICIAL_THEMES,
        list_official_themes,
        resolve_canonical_id,
    )

    client_dir = resolve_client_dir()
    client_dir_str = client_dir_override or (str(client_dir.resolve()) if client_dir else "")
    ab_win_root = default_client_ab_root("Windows")
    out_root = (args.out_root or (state_root() / "theme_packs")).resolve()

    if not ab_win_root.is_dir():
        print(
            f"[ERROR] Cannot locate Arknights StreamingAssets/AB/Windows at: {ab_win_root}\n"
            "Please pass --client <ArknightsDir> or configure ARKSTUDIO_CLIENT_DIR first.",
            file=sys.stderr,
        )
        return 1

    ordered_ids = list_official_themes()

    if args.list:
        avail = 0
        installed = 0
        for cid in ordered_ids:
            meta = OFFICIAL_THEMES[cid]
            ab = find_stage_scene_ab(meta["stage_id"])
            has_ab = ab is not None and ab.is_file()
            has_pack = _is_theme_installed(out_root, cid)
            if has_ab:
                avail += 1
            if has_pack:
                installed += 1
            tag = "INSTALLED" if has_pack else ("READY    " if has_ab else "HIST_ONLY")
            act = meta.get("activity_name") or meta.get("official_name") or ""
            print(f"  [{tag}] {cid:18s} ({meta['stage_id']:20s}) {act}")
        cf_ok = (out_root / "_common_functional" / "functional_catalog.json").is_file()
        skins_ok = (out_root / "_common_functional" / "skin_variants" / "skins_catalog.json").is_file()
        print(
            f"\nSummary: {installed}/{len(ordered_ids)} installed locally, "
            f"{avail}/{len(ordered_ids)} available locally (client + historical_ab), "
            f"_common_functional={'READY' if cf_ok else 'MISSING'}, "
            f"skin_variants={'READY' if skins_ok else 'MISSING'}."
        )
        return 0

    t0 = time.time()
    sub_env = _subproc_env()
    print(f"[themes] Client: {client_dir or ab_win_root}", flush=True)
    print(f"[themes] Output: {out_root}", flush=True)

    # Determine mode stages
    build_themes = not args.skins_only
    build_functional = False
    build_skins = False
    target_ids: list[str] = []

    if full_mode:
        target_ids = list(ordered_ids)
        build_functional = not args.skip_functional
        build_skins = not args.skip_skins
    elif args.functional_only:
        target_ids = list(FUNCTIONAL_DONOR_THEMES)
        build_functional = not args.skip_functional
        build_skins = bool(args.with_skins) and not args.skip_skins
    elif args.skins_only:
        build_themes = False
        build_functional = False
        build_skins = True
    else:
        seen: set[str] = set()
        for raw_key in args.themes:
            cid = resolve_canonical_id(raw_key)
            if cid not in seen:
                seen.add(cid)
                target_ids.append(cid)
        build_functional = bool(args.with_functional) and not args.skip_functional
        build_skins = bool(args.with_skins) and not args.skip_skins
        if build_functional:
            for dcid in FUNCTIONAL_DONOR_THEMES:
                if dcid not in seen and not _is_theme_installed(out_root, dcid):
                    seen.add(dcid)
                    target_ids.append(dcid)

    print(
        f"[themes] Plan: themes={len(target_ids)}, workers={workers}, "
        f"historical={not args.skip_historical}, functional={build_functional}, skins={build_skins}",
        flush=True,
    )

    # ------------------------------------------------------------------
    # Stage 1: Historical Scene ABs (`fetch_historical_ab.py`)
    # ------------------------------------------------------------------
    stage1_failed = False
    if not args.skip_historical:
        need_historical = full_mode or args.functional_only or args.skins_only
        if not need_historical and target_ids:
            # Also fetch if any explicitly requested `--themes` target is currently absent from local client
            need_historical = any(
                (args.force or not _is_theme_installed(out_root, cid))
                and find_stage_scene_ab(OFFICIAL_THEMES[cid]["stage_id"]) is None
                for cid in target_ids
            )
        if need_historical:
            _ran, ok = _run_stage1_historical(sub_env)
            if not ok:
                stage1_failed = True

    out_root.mkdir(parents=True, exist_ok=True)
    staging_root = out_root / "_scene_staging"
    skipped_missing_ab: list[tuple[str, str]] = []
    failed_themes: list[tuple[str, str]] = []
    built_cids: list[str] = []

    try:
        # ------------------------------------------------------------------
        # Stage 2: Official Theme Packs (Multiprocess Parallel)
        # ------------------------------------------------------------------
        if build_themes and target_ids:
            _ensure_lz4ak_decoder()
            staging_root.mkdir(parents=True, exist_ok=True)

            dossier_by_tag: dict[str, dict[str, Any]] = {}
            if DEFAULT_DOSSIER_PATH.is_file():
                try:
                    dossier_raw = json.loads(DEFAULT_DOSSIER_PATH.read_text(encoding="utf-8"))
                    dossier_by_tag = {t["tag"]: t for t in dossier_raw.get("themes") or []}
                except Exception:
                    dossier_by_tag = {}

            to_build: list[tuple[str, Path]] = []
            skipped_installed: list[str] = []
            for cid in target_ids:
                if not args.force and _is_theme_installed(out_root, cid):
                    skipped_installed.append(cid)
                    continue
                meta = OFFICIAL_THEMES[cid]
                ab = find_stage_scene_ab(meta["stage_id"])
                if ab is None or not ab.is_file():
                    skipped_missing_ab.append((cid, meta["stage_id"]))
                    continue
                to_build.append((cid, ab))

            if skipped_installed:
                print(
                    f"[themes] Stage 2/4: Skipping {len(skipped_installed)} already-installed theme(s) "
                    f"(use --force to rebuild).",
                    flush=True,
                )
            if skipped_missing_ab:
                miss_names = ", ".join(cid for cid, _ in skipped_missing_ab)
                print(
                    f"[WARN] {len(skipped_missing_ab)} historical theme(s) have no local scene .ab "
                    f"and will be skipped: {miss_names}",
                    file=sys.stderr,
                    flush=True,
                )

            new_index_entries: list[dict[str, Any]] = []
            new_mechanics_entries: list[dict[str, Any]] = []
            waters_by_cid: dict[str, list[dict[str, Any]]] = {}
            all_water_entries: list[dict[str, Any]] = []

            if to_build:
                t_water = time.time()
                target_labels = (
                    None
                    if full_mode
                    else {OFFICIAL_THEMES[cid]["theme_label"].lower() for cid, _ in to_build}
                    | ({"map_deepsea"} if any(cid == "act34side_06" for cid, _ in to_build) else set())
                    | ({"map_doss_shore"} if any(cid == "rogue6_b-6" for cid, _ in to_build) else set())
                )
                print("[themes] Stage 2/4: Scanning official water shader materials in client AB...", flush=True)
                waters_by_cid, all_water_entries = scan_official_water_materials(
                    ab_win_root=ab_win_root,
                    target_theme_labels=target_labels,
                )
                print(
                    f"[themes] Found {len(all_water_entries)} official water material(s) across "
                    f"{len(waters_by_cid)} theme(s) in {time.time() - t_water:.1f}s.",
                    flush=True,
                )

                eff_workers = min(workers, len(to_build))
                t_s2 = time.time()
                print(
                    f"[themes] Stage 2/4: Building {len(to_build)} official theme pack(s) "
                    f"with {eff_workers} worker(s)...",
                    flush=True,
                )

                if eff_workers <= 1:
                    _init_theme_worker(client_dir_str)
                    try:
                        for done_idx, (cid, scene_ab) in enumerate(to_build, 1):
                            legacy_tag = OFFICIAL_THEMES[cid]["legacy_tag"]
                            try:
                                _cid, entry, mech_preset, elapsed_s, size_mb = _build_one_theme_worker(
                                    cid,
                                    str(scene_ab),
                                    str(out_root),
                                    str(staging_root),
                                    list(waters_by_cid.get(cid) or []),
                                    dossier_by_tag.get(legacy_tag),
                                    client_dir_str,
                                    bool(args.keep_scene_packs),
                                )
                                new_index_entries.append(entry)
                                new_mechanics_entries.append(mech_preset)
                                built_cids.append(cid)
                                print(
                                    f"[{done_idx:3d}/{len(to_build)}] {cid:16s} OK ({elapsed_s:.1f}s | "
                                    f"brushes={entry['stats']['brushes']:2d}, props={entry['stats']['props']:3d}, "
                                    f"waters={entry['stats']['waters']}, {size_mb:.1f} MB)",
                                    flush=True,
                                )
                            except Exception as exc:
                                failed_themes.append((cid, str(exc)))
                                print(
                                    f"[{done_idx:3d}/{len(to_build)}] {cid:16s} FAILED: {exc}",
                                    file=sys.stderr,
                                    flush=True,
                                )
                    finally:
                        _cleanup_worker_mech_ctx()
                else:
                    with ProcessPoolExecutor(
                        max_workers=eff_workers,
                        initializer=_init_theme_worker,
                        initargs=(client_dir_str,),
                    ) as pool:
                        fut_to_cid = {}
                        for cid, scene_ab in to_build:
                            legacy_tag = OFFICIAL_THEMES[cid]["legacy_tag"]
                            fut = pool.submit(
                                _build_one_theme_worker,
                                cid,
                                str(scene_ab),
                                str(out_root),
                                str(staging_root),
                                list(waters_by_cid.get(cid) or []),
                                dossier_by_tag.get(legacy_tag),
                                client_dir_str,
                                bool(args.keep_scene_packs),
                            )
                            fut_to_cid[fut] = cid

                        for done_idx, fut in enumerate(as_completed(fut_to_cid), 1):
                            cid = fut_to_cid[fut]
                            try:
                                _cid, entry, mech_preset, elapsed_s, size_mb = fut.result()
                                new_index_entries.append(entry)
                                new_mechanics_entries.append(mech_preset)
                                built_cids.append(cid)
                                print(
                                    f"[{done_idx:3d}/{len(to_build)}] {cid:16s} OK ({elapsed_s:.1f}s | "
                                    f"brushes={entry['stats']['brushes']:2d}, props={entry['stats']['props']:3d}, "
                                    f"waters={entry['stats']['waters']}, {size_mb:.1f} MB)",
                                    flush=True,
                                )
                            except Exception as exc:
                                failed_themes.append((cid, str(exc)))
                                print(
                                    f"[{done_idx:3d}/{len(to_build)}] {cid:16s} FAILED: {exc}",
                                    file=sys.stderr,
                                    flush=True,
                                )
                print(
                    f"[themes] Stage 2/4 finished in {time.time() - t_s2:.1f}s "
                    f"(built={len(built_cids)}, failed={len(failed_themes)}).",
                    flush=True,
                )

            # Always ensure master catalogs are synced & complete with all installed themes
            need_catalog_sync = (
                bool(new_index_entries)
                or not (out_root / "index.json").is_file()
                or not (out_root / "_mechanics_catalog.json").is_file()
                or not (out_root / "_water_catalog.json").is_file()
            )
            if not need_catalog_sync:
                try:
                    idx_count = int(json.loads((out_root / "index.json").read_text(encoding="utf-8")).get("count") or 0)
                    installed_now = sum(1 for cid in ordered_ids if _is_theme_installed(out_root, cid))
                    if idx_count != installed_now:
                        need_catalog_sync = True
                except Exception:
                    need_catalog_sync = True

            if need_catalog_sync:
                _merge_catalog_files(
                    out_root=out_root,
                    new_index_entries=new_index_entries,
                    new_mechanics_entries=new_mechanics_entries,
                    new_water_entries=all_water_entries,
                    ab_win_root=ab_win_root,
                    official_themes=OFFICIAL_THEMES,
                    ordered_ids=ordered_ids,
                )

            if failed_themes:
                print(
                    f"[ERROR] {len(failed_themes)} theme pack(s) failed to build: "
                    + ", ".join(cid for cid, _ in failed_themes),
                    file=sys.stderr,
                    flush=True,
                )
                return 1

        # ------------------------------------------------------------------
        # Stage 3: FULL `_common_functional`
        # ------------------------------------------------------------------
        if build_functional:
            missing_donors = [d for d in FUNCTIONAL_DONOR_THEMES if not _is_theme_installed(out_root, d)]
            if missing_donors:
                print(
                    f"[ERROR] Cannot build _common_functional: missing donor theme pack(s): {', '.join(missing_donors)}",
                    file=sys.stderr,
                    flush=True,
                )
                return 1
            t_fn = time.time()
            print(
                f"[themes] Stage 3/4: Building FULL _common_functional pack "
                f"(3D functional tiles, decals & verified traps, workers={workers})...",
                flush=True,
            )
            fn_kwargs: dict[str, Any] = {
                "theme_packs_root": out_root,
                "out_dir": out_root / "_common_functional",
            }
            if "workers" in inspect.signature(export_common_functional_pack).parameters:
                fn_kwargs["workers"] = workers
            cat = export_common_functional_pack(**fn_kwargs)
            skipped_hist = cat.get("skipped_historical_tiles") or []
            print(
                f"[themes] Stage 3/4 OK ({time.time() - t_fn:.1f}s | "
                f"flat_decal={len(cat['flat_decal_fallbacks'])}, "
                f"mesh_3d={len(cat['b_class_3d_fallbacks'])}, "
                f"traps={len(cat['d_class_traps'])}, "
                f"{_dir_size_mb(out_root / '_common_functional'):.1f} MB)",
                flush=True,
            )
            if skipped_hist:
                print(
                    f"[WARN] {len(skipped_hist)} historical functional tile(s) were skipped due to missing ABs: "
                    f"{', '.join(skipped_hist)}",
                    file=sys.stderr,
                    flush=True,
                )

        # ------------------------------------------------------------------
        # Stage 4: FULL `skin_variants/` (`p1` + `p2` + `skins_catalog.json` + `user_decisions.json`)
        # ------------------------------------------------------------------
        if build_skins:
            rc_skins = _run_stage4_skins(
                out_root,
                force=bool(args.force),
                force_scan=bool(args.skins_only),
                rescan_skins=bool(args.rescan_skins),
                verify=bool(args.verify),
                workers=workers,
                env=sub_env,
            )
            if rc_skins != 0:
                return rc_skins

        # ------------------------------------------------------------------
        # Optional Verification
        # ------------------------------------------------------------------
        if args.verify:
            verify_ids = built_cids or [cid for cid in target_ids if _is_theme_installed(out_root, cid)]
            if verify_ids:
                v_ctx = _MechanicsAuditContext()
                try:
                    errs = verify_exported_packs(out_root, verify_ids, mech_ctx=v_ctx)
                finally:
                    v_ctx.close()
                if errs:
                    print(f"[ERROR] Theme pack verification failed ({len(errs)} error(s)):", file=sys.stderr)
                    for e in errs[:30]:
                        print("  -", e, file=sys.stderr)
                    return 1
                from theme_adapters.backfill_zero_shell_packs import validate_all_packs

                zs_errs = validate_all_packs(out_root)
                if zs_errs:
                    print(f"[ERROR] Zero-Shell defaults verification failed ({len(zs_errs)} error(s)):", file=sys.stderr)
                    for e in zs_errs[:30]:
                        print("  -", e, file=sys.stderr)
                    return 1
                print(f"[themes] VERIFY PASSED: {len(verify_ids)}/{len(verify_ids)} theme packs + Zero-Shell metadata valid.")
            if build_functional:
                ferrs = verify_common_functional_pack(out_root / "_common_functional")
                if ferrs:
                    print(f"[ERROR] _common_functional verification failed ({len(ferrs)} error(s)):", file=sys.stderr)
                    for e in ferrs[:30]:
                        print("  -", e, file=sys.stderr)
                    return 1
                print("[themes] VERIFY PASSED: _common_functional valid.")
            if build_skins:
                from custom_map_kit.scripts.hydrate_skins_from_catalog import verify_hydrated_skins

                s_errs = verify_hydrated_skins(out_root / "_common_functional" / "skin_variants")
                if s_errs:
                    print(f"[ERROR] skin_variants verification failed ({len(s_errs)} error(s)):", file=sys.stderr)
                    for e in s_errs[:30]:
                        print("  -", e, file=sys.stderr)
                    return 1
                print("[themes] VERIFY PASSED: skin_variants (829 skins + all .arkm/.png/thumbs) valid.")
    finally:
        if not args.keep_scene_packs and staging_root.exists():
            shutil.rmtree(staging_root, ignore_errors=True)

    installed_count = sum(1 for cid in ordered_ids if _is_theme_installed(out_root, cid))
    cf_ok = (out_root / "_common_functional" / "functional_catalog.json").is_file()
    skins_ok = (out_root / "_common_functional" / "skin_variants" / "skins_catalog.json").is_file()
    print(
        f"[DONE] Theme pack build finished in {time.time() - t0:.1f}s | "
        f"installed={installed_count}/{len(ordered_ids)} themes, "
        f"_common_functional={'OK' if cf_ok else 'MISSING'}, "
        f"skin_variants={'OK' if skins_ok else 'MISSING'}, "
        f"total size={_dir_size_mb(out_root):.1f} MB ({out_root})",
        flush=True,
    )
    if stage1_failed and skipped_missing_ab:
        print(
            "[ERROR] Stage 1 historical AB download failed and left missing historical theme(s). "
            "Check network access and re-run `python ark-battle/tools/build_theme_packs.py --all` to resume.",
            file=sys.stderr,
            flush=True,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
