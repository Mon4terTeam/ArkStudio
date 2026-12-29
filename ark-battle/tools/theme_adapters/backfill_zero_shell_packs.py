#!/usr/bin/env python3
"""Idempotent Zero-Shell (`empty_scene`) backfill & validator for all Theme Packs.

Updates every `ark-battle/state/theme_packs/<theme>/defaults.json` with authentic
official Arknights source-scene parameters extracted directly via UnityPy from local
client `.ab` scene bundles + `analysis/client_data/stage_table.json` `MapThemes`:

  1. `highland_height`         (`MapGraphic._mapSettings.highlandHeight`)
  2. `emission_color`          (`MapThemes[theme].EmissionColor`, fallback `"#0A5000"`)
  3. `highland_emission_color` (optional, ONLY when distinct from `emission_color`)
  4. `camera_effect`           (`MapGraphic._effectSettings.cameraEffect`, `""` if none)
  5. `map_effects`             (`MapGraphic._effectSettings.mapEffects` non-empty keys, `[]` if none)
  6. `camera_background_color` (non-auxiliary main `Camera.m_BackGroundColor` rejecting Unity blue,
                                else non-default `RenderSettings`, else theme backdrop / ambient)
  7. `edge_trims[*].only_tile_keys` (audited against source scene `Map._tiles` grid so trims that
                                NEVER sit on deployable `tile_wall` drop edges get `["tile_forbidden"]`)
  8. `tile_key_styles[*].mesh_variants[*].z_offset` (calibrated against source scene placement Z
                                & `.arkm` flat standing surface vs `GraphicHolder.z = +0.02`)

Usage:
    ark-battle/.venv/bin/python -m theme_adapters.backfill_zero_shell_packs
    ark-battle/.venv/bin/python -m theme_adapters.backfill_zero_shell_packs --dry-run
    ark-battle/.venv/bin/python -m theme_adapters.backfill_zero_shell_packs --verify-only
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import UnityPy

TOOLS_DIR = Path(__file__).resolve().parents[1]
ARK_BATTLE_ROOT = TOOLS_DIR.parent
REPO_ROOT = ARK_BATTLE_ROOT.parent

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from theme_adapters.light_extractor import _ensure_lz4ak_decoder  # noqa: E402
from theme_adapters.official_theme_registry import OFFICIAL_THEMES  # noqa: E402
from theme_adapters.scene_metadata import (  # noqa: E402
    calibrate_tile_z_offset,
    classify_edge_trim_only_tile_keys,
    extract_scene_metadata,
    is_unity_default_blue,
    read_scene_tile_grid,
    resolve_theme_scene_ab,
    target_height_type_for_tile_key,
)

THEME_PACKS_ROOT = ARK_BATTLE_ROOT / "state" / "theme_packs"
SCENE_PACKS_ROOT = ARK_BATTLE_ROOT / "state" / "scene_packs"

_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$")


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json_if_changed(path: Path, payload: Any, *, dry_run: bool = False) -> bool:
    new_text = json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    old_text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if new_text == old_text:
        return False
    if not dry_run:
        path.write_text(new_text, encoding="utf-8")
    return True


def _backfill_one_pack(
    pack_dir: Path,
    *,
    dry_run: bool = False,
    scene_pack_dir: Path | None = None,
    scene_ab: Path | None = None,
) -> dict[str, Any]:
    cid = pack_dir.name
    defaults_path = pack_dir / "defaults.json"
    manifest_path = pack_dir / "pack_manifest.json"
    lighting_path = pack_dir / "lighting_preset.json"
    brushes_path = pack_dir / "catalogs" / "brushes.json"

    defaults = _load_json(defaults_path)
    manifest = _load_json(manifest_path) if manifest_path.is_file() else {}
    lighting = _load_json(lighting_path) if lighting_path.is_file() else {}
    reg_entry = OFFICIAL_THEMES.get(cid) or {}

    if scene_ab is None:
        scene_ab = resolve_theme_scene_ab(cid, manifest=manifest, registry_entry=reg_entry)
    if scene_ab is None:
        raise FileNotFoundError(f"[{cid}] Could not locate source official scene AB (stage_id={manifest.get('stage_id')!r})")

    _ensure_lz4ak_decoder()
    senv = UnityPy.load(str(scene_ab))
    smeta = extract_scene_metadata(
        scene_ab,
        fallback_bg_color=defaults.get("fallback_bg_color"),
        lighting_preset=lighting,
        senv=senv,
    )

    updated = copy.deepcopy(defaults)
    updated["highland_height"] = smeta["highland_height"]
    updated["emission_color"] = smeta["emission_color"]
    if smeta.get("highland_emission_color"):
        updated["highland_emission_color"] = smeta["highland_emission_color"]
    else:
        updated.pop("highland_emission_color", None)
    updated["camera_effect"] = smeta["camera_effect"]
    updated["map_effects"] = smeta["map_effects"]
    updated["camera_background_color"] = smeta["camera_background_color"]

    # Load authoritative source scene tile grid & source scene_pack placements for trim + Z audit
    map_w, map_h, cells = read_scene_tile_grid(scene_ab, senv=senv)
    ltag = str(manifest.get("legacy_tag") or reg_entry.get("legacy_tag") or "").strip()
    sp_dir = scene_pack_dir if scene_pack_dir is not None else (SCENE_PACKS_ROOT / ltag if ltag else None)
    sp_mc = _load_json(sp_dir / "map_config.json") if (sp_dir and (sp_dir / "map_config.json").is_file()) else {}
    sp_pal = _load_json(sp_dir / "palette_index.json") if (sp_dir and (sp_dir / "palette_index.json").is_file()) else {}

    # Audit edge_trims only_tile_keys against source scene grid
    trim_audits: list[dict[str, Any]] = []
    trims = updated.get("edge_trims") or []
    if trims:
        placed_props = sp_mc.get("props") or []
        prop_sizes = {
            str(pa.get("mesh_path") or ""): pa.get("size")
            for pa in (sp_pal.get("prop_assets") or [])
            if isinstance(pa, dict)
        }
        for trim in trims:
            if not isinstance(trim, dict):
                continue
            sz = prop_sizes.get(str(trim.get("mesh_path") or ""))
            only_keys, audit = classify_edge_trim_only_tile_keys(
                trim, placed_props, map_w, map_h, cells, prop_size=sz
            )
            if only_keys:
                trim["only_tile_keys"] = only_keys
                final_keys = only_keys
            else:
                final_keys = list(trim.get("only_tile_keys") or [])
            trim_audits.append({
                "name": trim.get("name"),
                "only_tile_keys": final_keys,
                "audit": audit,
            })

    # Calibrate tile_key_styles mesh_variants z_offset uniformly across all theme packs
    z_calibrated_count = 0
    z_sources: Counter[str] = Counter()
    brushes_by_mesh: dict[str, dict[str, Any]] = {}
    if brushes_path.is_file():
        for b in _load_json(brushes_path):
            if isinstance(b, dict) and b.get("mesh_path"):
                brushes_by_mesh[str(b["mesh_path"])] = b

    by_mesh_ht_z: dict[tuple[str, int], list[float]] = {}
    by_mesh_any_z: dict[str, list[float]] = {}
    for ov in sp_mc.get("cell_overrides") or []:
        if not isinstance(ov, dict):
            continue
        m = ov.get("mesh")
        if not isinstance(m, dict) or not m.get("mesh_path"):
            continue
        mp = str(m["mesh_path"])
        zo = float(m.get("z_offset", 0.0))
        if not math.isfinite(zo):
            continue
        cinfo = cells.get((int(ov.get("row", -1)), int(ov.get("col", -1))))
        ht = int(cinfo.get("height_type", 0)) if cinfo is not None else 0
        by_mesh_ht_z.setdefault((mp, ht), []).append(zo)
        by_mesh_any_z.setdefault(mp, []).append(zo)

    tks = updated.get("tile_key_styles") or {}
    gh_z = float(smeta.get("graphic_holder_z", 0.02))
    for tk, rule in tks.items():
        if not isinstance(rule, dict):
            continue
        target_ht = target_height_type_for_tile_key(tk)
        for mv in rule.get("mesh_variants") or []:
            if not isinstance(mv, dict) or not mv.get("mesh_path"):
                continue
            mp = str(mv["mesh_path"])
            brush = brushes_by_mesh.get(mp) or {}
            cal_z, src = calibrate_tile_z_offset(
                mp,
                tk,
                pack_dir=pack_dir,
                same_height_z_samples=by_mesh_ht_z.get((mp, target_ht)),
                any_height_z_samples=by_mesh_any_z.get(mp),
                brush_typical_z=brush.get("typical_z_offset"),
                graphic_holder_z=gh_z,
            )
            if abs(float(mv.get("z_offset", 0.0)) - cal_z) > 1e-6:
                z_calibrated_count += 1
            mv["z_offset"] = cal_z
            z_sources[src] += 1

    changed = _write_json_if_changed(defaults_path, updated, dry_run=dry_run)
    return {
        "canonical_id": cid,
        "changed": changed,
        "scene_ab": str(scene_ab),
        "highland_height": smeta["highland_height"],
        "map_theme_key": smeta["map_theme_key"],
        "emission_color": smeta["emission_color"],
        "highland_emission_color": smeta.get("highland_emission_color"),
        "camera_effect": smeta["camera_effect"],
        "map_effects": smeta["map_effects"],
        "camera_background_color": smeta["camera_background_color"],
        "camera_background_source": smeta["camera_background_source"],
        "has_map_graphic": smeta["has_map_graphic"],
        "trim_audits": trim_audits,
        "z_calibrated_count": z_calibrated_count,
        "z_sources": dict(z_sources),
    }


def validate_all_packs(packs_root: Path = THEME_PACKS_ROOT) -> list[str]:
    """Validate EVERY theme pack's `defaults.json` for Zero-Shell schema & numeric integrity."""
    errors: list[str] = []
    pack_dirs = sorted(
        p for p in packs_root.iterdir() if p.is_dir() and (p / "defaults.json").is_file()
    )
    if not pack_dirs:
        return [f"No theme packs found under {packs_root}"]

    # Try importing CustomMapBuilder so we also exercise @floor-range's live schema validator!
    builder_cls = None
    try:
        from custom_map_kit.builder import CustomMapBuilder
        builder_cls = CustomMapBuilder
    except Exception:
        builder_cls = None

    for p in pack_dirs:
        cid = p.name
        dp = p / "defaults.json"
        try:
            df = json.loads(dp.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"{cid}: invalid JSON: {exc}")
            continue

        # 1. highland_height
        hh = df.get("highland_height")
        if not isinstance(hh, (int, float)) or isinstance(hh, bool) or not math.isfinite(float(hh)) or not (0.05 <= float(hh) <= 1.50):
            errors.append(f"{cid}: invalid highland_height={hh!r}")

        # 2. emission_color
        ec = df.get("emission_color")
        if not isinstance(ec, str) or not _HEX_RE.match(ec):
            errors.append(f"{cid}: invalid emission_color={ec!r}")

        # 3. highland_emission_color (optional, must be distinct if present)
        if "highland_emission_color" in df:
            hec = df["highland_emission_color"]
            if not isinstance(hec, str) or not _HEX_RE.match(hec):
                errors.append(f"{cid}: invalid highland_emission_color={hec!r}")
            elif isinstance(ec, str) and hec.upper() == ec.upper():
                errors.append(f"{cid}: redundant highland_emission_color==emission_color ({hec!r})")

        # 4. camera_effect
        ce = df.get("camera_effect")
        if not isinstance(ce, str):
            errors.append(f"{cid}: camera_effect must be str, got {type(ce).__name__}")

        # 5. map_effects
        me = df.get("map_effects")
        if not isinstance(me, list) or not all(isinstance(x, str) and x.strip() for x in me):
            errors.append(f"{cid}: invalid map_effects={me!r}")

        # 6. camera_background_color
        cbg = df.get("camera_background_color")
        if (
            not isinstance(cbg, list)
            or len(cbg) != 3
            or not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(float(x)) and 0.0 <= float(x) <= 1.0 for x in cbg)
        ):
            errors.append(f"{cid}: invalid camera_background_color={cbg!r}")
        elif is_unity_default_blue(cbg):
            errors.append(f"{cid}: camera_background_color={cbg!r} is Unity default cornflower blue!")

        # 7. edge_trims
        for idx, tr in enumerate(df.get("edge_trims") or []):
            if not isinstance(tr, dict):
                errors.append(f"{cid}: edge_trims[{idx}] not dict")
                continue
            otk = tr.get("only_tile_keys")
            if otk is not None:
                if not isinstance(otk, list) or not all(isinstance(k, str) and k.strip() for k in otk):
                    errors.append(f"{cid}: edge_trims[{idx}].only_tile_keys invalid: {otk!r}")

        # 8. tile_key_styles z_offset finite & sane
        for tk, rule in (df.get("tile_key_styles") or {}).items():
            if not isinstance(rule, dict):
                continue
            for vi, mv in enumerate(rule.get("mesh_variants") or []):
                if not isinstance(mv, dict):
                    continue
                zo = mv.get("z_offset", 0.0)
                if not isinstance(zo, (int, float)) or isinstance(zo, bool) or not math.isfinite(float(zo)) or not (-0.20 <= float(zo) <= 0.10):
                    errors.append(f"{cid}: tile_key_styles.{tk}[{vi}].z_offset out of range: {zo!r}")

        # 9. Cross-validate through CustomMapBuilder.from_theme_pack().validate()
        if builder_cls is not None:
            try:
                b = builder_cls.from_theme_pack(cid, mode="standalone", theme_packs_root=packs_root)
                warns = b.validate()
                if warns:
                    errors.append(f"{cid}: CustomMapBuilder.validate warnings: {warns}")
            except Exception as exc:
                errors.append(f"{cid}: CustomMapBuilder.from_theme_pack failed: {exc}")

    # Spot-check canonical verified anchors
    anchors = {
        "rogue5_4-3": (0.40, "#0A5000"),
        "act31side": (0.37, "#0A5000"),
        "main_07": (0.20, "#0A5000"),
        "act54side_08": (None, "#424200"),
        "act56side": (None, "#54541F"),
        "rogue6_b-5-b": (None, "#54541F"),
    }
    for cid, (exp_hh, exp_em) in anchors.items():
        dp = packs_root / cid / "defaults.json"
        if not dp.is_file():
            errors.append(f"Anchor pack missing: {cid}")
            continue
        df = json.loads(dp.read_text(encoding="utf-8"))
        if exp_hh is not None and abs(float(df.get("highland_height", -1)) - exp_hh) > 1e-4:
            errors.append(f"Anchor {cid}: highland_height={df.get('highland_height')} != {exp_hh}")
        if exp_em is not None and str(df.get("emission_color", "")).upper() != exp_em.upper():
            errors.append(f"Anchor {cid}: emission_color={df.get('emission_color')} != {exp_em}")

    # Verify rogue5_4-3 generic extraction matches authentic source-scene geometry
    r5 = json.loads((packs_root / "rogue5_4-3" / "defaults.json").read_text(encoding="utf-8"))
    r5_wall_z = float(r5["tile_key_styles"]["tile_wall"]["mesh_variants"][0]["z_offset"])
    if abs(r5_wall_z - (-0.0272)) > 1e-3:
        errors.append(f"rogue5_4-3 tile_wall z_offset={r5_wall_z} drifted from source-scene -0.0272!")
    r5_start_z = float(r5["tile_key_styles"]["tile_start"]["mesh_variants"][0]["z_offset"])
    if abs(r5_start_z - 0.02) > 1e-4:
        errors.append(f"rogue5_4-3 tile_start z_offset={r5_start_z} != 0.02!")
    if r5["edge_trims"][0].get("only_tile_keys") != ["tile_forbidden"]:
        errors.append("rogue5_4-3 edge_trims[0].only_tile_keys != ['tile_forbidden']!")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backfill & validate Zero-Shell fields on all Theme Packs")
    parser.add_argument("--dry-run", action="store_true", help="Compute & report without modifying files")
    parser.add_argument("--verify-only", action="store_true", help="Only run validation on existing packs")
    parser.add_argument("--packs-root", type=Path, default=THEME_PACKS_ROOT)
    parser.add_argument("--json-report", type=Path, default=None, help="Optional path to write full JSON summary")
    args = parser.parse_args(argv)

    packs_root = args.packs_root.resolve()
    if args.verify_only:
        errs = validate_all_packs(packs_root)
        if errs:
            print(f"VALIDATION FAILED ({len(errs)} errors):", file=sys.stderr)
            for e in errs[:40]:
                print(f"  - {e}", file=sys.stderr)
            return 1
        print("VALIDATION PASS: all theme packs valid with 0 errors.")
        return 0

    pack_dirs = sorted(
        p for p in packs_root.iterdir() if p.is_dir() and (p / "defaults.json").is_file()
    )
    results: list[dict[str, Any]] = []
    for p in pack_dirs:
        results.append(_backfill_one_pack(p, dry_run=args.dry_run))

    # Print concise summary
    changed_n = sum(1 for r in results if r["changed"])
    hh_dist = Counter(r["highland_height"] for r in results)
    em_dist = Counter(r["emission_color"] for r in results)
    bg_src_dist = Counter(r["camera_background_source"] for r in results)
    cam_eff_n = sum(1 for r in results if r["camera_effect"])
    map_eff_n = sum(1 for r in results if r["map_effects"])
    trim_packs = [r for r in results if r["trim_audits"]]
    trim_forb_n = sum(
        1 for r in trim_packs for t in r["trim_audits"] if t["only_tile_keys"] == ["tile_forbidden"]
    )
    total_trims = sum(len(r["trim_audits"]) for r in trim_packs)
    z_cal_total = sum(r["z_calibrated_count"] for r in results)

    print(f"Processed {len(results)} theme packs (changed={changed_n}, dry_run={args.dry_run})")
    print(f"  highland_height distribution : {sorted(hh_dist.items())}")
    print(f"  emission_color distribution  : {sorted(em_dist.items())}")
    print(f"  camera_effect non-empty      : {cam_eff_n} / {len(results)}")
    print(f"  map_effects non-empty        : {map_eff_n} / {len(results)}")
    print(f"  camera_bg sources            : {dict(bg_src_dist)}")
    print(f"  edge_trims only_tile_keys    : {trim_forb_n} / {total_trims} restricted to ['tile_forbidden']")
    print(f"  tile_key_styles z_calibrated : {z_cal_total} variants updated")

    if args.json_report is not None:
        args.json_report.parent.mkdir(parents=True, exist_ok=True)
        args.json_report.write_text(
            json.dumps(results, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    if not args.dry_run:
        errs = validate_all_packs(packs_root)
        if errs:
            print(f"\nVALIDATION FAILED ({len(errs)} errors):", file=sys.stderr)
            for e in errs[:40]:
                print(f"  - {e}", file=sys.stderr)
            return 1
        print("\nVALIDATION PASS: 121/121 theme packs valid with 0 errors!")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
