#!/usr/bin/env python3
"""Standalone Zero-Donor Biome Visual Matrix — Batch B (6 Official Theme Packs).

Renders 6 diverse official Arknights Theme Packs directly via
``CustomMapBuilder.from_theme_pack(cid, mode="standalone", map_size=(11, 7))``
on the shared zero-donor 11x7 standard arena (coordinated with Batch A so all 12
standalone biomes compare 100% apples-to-apples on ``original_maps.html``):

  1. ``act26side``  (HE-8 空想花庭 · Gothic Church)
  2. ``act27side``  (SL-6 火山旅梦 · Volcanic Resort + ``MT_pool_water``)
  3. ``act13side``  (NL-1 长夜临光 · Kazimierz Neon Night)
  4. ``act40side``  (OR-9 相见欢   · Courtyard + ``MT_Courtyard_water``)
  5. ``act31side``  (HS-8 怀黍离   · Cropland + ``MT_Cropland_water``)
  6. ``rogue5_4-3`` (ISW-NO 岁的界园志异 · Mirror Lake + ``MT_MirrorLakeRed_water01``)

Design invariants:
  - Pure structured ``CustomLevelBuilder`` (zero ``from_ascii``), zero donor backdrop
    (``preserve_backdrop=False``), using Zero-Shell ``empty_scene``.
  - Strictly 1 persistent warm player on ``--slot sw_orig1``, reused across all 6 biomes
    and cleanly torn down in ``finally:`` alongside ``ark-battle/state/tmp_qa/<slot>``.
  - Outputs:
      * ``custom_map_v2/images/biome_<cid>.png`` (6 PNGs)
      * ``custom_map_v2/standalone_biomes_b.json`` (manifest consumed by ``original_maps.html``)

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/standalone_biome_gallery_b.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/standalone_biome_gallery_b.py --slot sw_orig1
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
ARK_BATTLE_ROOT = REPO_ROOT / "ark-battle"
sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))
sys.path.insert(0, str(ARK_BATTLE_ROOT / "tools"))

from arkbattle.session import stop_warm_players  # noqa: E402
from custom_map_kit.builder import CustomMapBuilder  # noqa: E402
from custom_map_kit.level_builder import CustomLevelBuilder  # noqa: E402

THEME_PACKS_ROOT = (ARK_BATTLE_ROOT / "state/theme_packs").resolve()
V2_DIR = (ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview/custom_map_v2").resolve()
V2_IMG_DIR = V2_DIR / "images"
MANIFEST_OUT = V2_DIR / "standalone_biomes_b.json"
RENDER_CLI = (ARK_BATTLE_ROOT / "tools/custom_map_kit/render_custom_map.py").resolve()

BATCH_B_BIOMES: list[dict[str, Any]] = [
    {"canonical_id": "act26side", "has_water": False},
    {"canonical_id": "act27side", "has_water": True},
    {"canonical_id": "act13side", "has_water": False},
    {"canonical_id": "act40side", "has_water": True},
    {"canonical_id": "act31side", "has_water": True},
    {"canonical_id": "rogue5_4-3", "has_water": True},
]

STANDARD_BASIN_SPEC: dict[str, Any] = {
    "tint": [0.18, 0.24, 0.28],
    "blend_mode": "opaque",
    "glossiness": 0.16,
    "metallic": 0.0,
}


def build_standard_biome_level(canonical_id: str, *, has_water: bool) -> CustomLevelBuilder:
    """Build the shared 11x7 standard standalone biome arena via structured SDK calls."""
    lvl = CustomLevelBuilder(
        11,
        7,
        default_tile="tile_road",
        level_id=f"Custom/biome_{canonical_id}",
        initial_cost=24,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=110700,
    )

    # Outer edge framing & corners (`tile_forbidden` tests clean non-scrambled forbidden tiles!)
    for r in range(7):
        lvl.set_tile(r, 0, "tile_forbidden")
        lvl.set_tile(r, 10, "tile_forbidden")

    # Highground galleries along North & South rims + 4 symmetrical inner sniper bastions
    for r0, c0, r1, c1 in (
        (6, 1, 6, 3),
        (6, 7, 6, 9),
        (0, 1, 0, 3),
        (0, 7, 0, 9),
        (4, 2, 4, 3),
        (2, 2, 2, 3),
        (4, 7, 4, 8),
        (2, 7, 2, 8),
    ):
        lvl.fill_rect(r0, c0, r1, c1, "tile_wall")

    # Center zone (cols 4..6): either stone plaza + highland rim OR twin recessed water canals + bridge
    if has_water:
        for r in (4, 5, 6, 0, 1, 2):
            for c in (4, 5, 6):
                lvl.set_functional_tile(r, c, "tile_deepwater")
        # Row 3 stays `tile_road` as the central stone bridge across the twin water canals
    else:
        lvl.fill_rect(6, 4, 6, 6, "tile_wall")
        lvl.fill_rect(0, 4, 0, 6, "tile_wall")
        lvl.fill_rect(2, 4, 4, 6, "tile_floor")

    # West defense gate & East spawn portal
    lvl.set_tile(3, 0, "tile_end")
    lvl.set_tile(3, 10, "tile_start")

    # Validated center route (plus flanking upper/lower loops for non-water arenas)
    r_mid = lvl.add_route((3, 10), (3, 0))
    lvl.add_spawn("enemy_1007_slime", count=4, pre_delay=1.5, interval=2.5, route_index=r_mid)
    if not has_water:
        r_top = lvl.add_route((3, 10), (3, 0), checkpoints=[(5, 9), (5, 1)])
        r_bot = lvl.add_route((3, 10), (3, 0), checkpoints=[(1, 9), (1, 1)])
        lvl.add_spawn("enemy_1007_slime", count=3, pre_delay=2.5, interval=3.0, route_index=r_top)
        lvl.add_spawn("enemy_1007_slime", count=3, pre_delay=3.0, interval=3.0, route_index=r_bot)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"Level validation failed for {canonical_id}: {warns}")
    return lvl


def build_standalone_biome(
    canonical_id: str,
    *,
    has_water: bool,
) -> tuple[CustomLevelBuilder, CustomMapBuilder, dict[str, Any]]:
    """Build a pure standalone zero-donor map directly from an official Theme Pack."""
    pack_dir = THEME_PACKS_ROOT / canonical_id
    manifest = json.loads((pack_dir / "pack_manifest.json").read_text(encoding="utf-8"))
    waters = json.loads((pack_dir / "catalogs/waters.json").read_text(encoding="utf-8"))

    lvl = build_standard_biome_level(canonical_id, has_water=has_water)
    b = (
        CustomMapBuilder.from_theme_pack(canonical_id, mode="standalone", map_size=lvl.size)
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
    )

    water_id = None
    water_family = None
    if has_water:
        if not waters:
            raise AssertionError(f"Theme pack {canonical_id} expected water but waters.json is empty")
        primary_w = waters[0]
        water_id = primary_w.get("water_id")
        water_family = primary_w.get("water_family")
        b._cfg["water_layers"] = []
        b.add_water_region(
            0,
            4,
            6,
            6,
            water=f"{canonical_id}:{water_id}",
            surface_z=0.14,
            basin_depth=0.55,
            basin=STANDARD_BASIN_SPEC,
            name=f"biome_{canonical_id}_{water_id}",
        )

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Standalone biome {canonical_id} validation warnings: {warns}")

    info = {
        "canonical_id": canonical_id,
        "official_code": manifest.get("official_code") or "",
        "official_name": manifest.get("official_name") or "",
        "activity_name": manifest.get("activity_name") or "",
        "theme_label": manifest.get("theme_label") or "",
        "image": f"images/biome_{canonical_id}.png",
        "has_water": bool(has_water),
        "water_id": water_id,
        "water_family": water_family,
    }
    return lvl, b, info


def _run_render_cli(
    *,
    config_path: Path,
    level_path: Path,
    out_path: Path,
    meta_path: Path,
    slot: str,
    keep_warm: bool,
) -> dict[str, Any]:
    cmd = [
        sys.executable,
        str(RENDER_CLI),
        "--config",
        str(config_path),
        "--level",
        str(level_path),
        "--out",
        str(out_path),
        "--meta-out",
        str(meta_path),
        "--slot",
        slot,
        "--step-frames",
        "14",
    ]
    if keep_warm:
        cmd.append("--keep-warm")
    proc = subprocess.run(cmd, check=True, text=True, capture_output=True)
    if proc.stdout.strip():
        print(proc.stdout.strip(), flush=True)
    if proc.stderr.strip():
        print(proc.stderr.strip(), file=sys.stderr, flush=True)
    return json.loads(meta_path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render Standalone Zero-Donor Biomes Batch B (6 Official Theme Packs)"
    )
    parser.add_argument("--slot", default="sw_orig1", help="Warm-player worker slot (default: sw_orig1)")
    parser.add_argument("--dry-run", action="store_true", help="Validate all 6 biomes without rendering")
    parser.add_argument("--only", nargs="*", help="Optional subset of canonical_ids to re-render")
    args = parser.parse_args(argv)

    selected = BATCH_B_BIOMES
    if args.only:
        wanted = set(args.only)
        selected = [item for item in BATCH_B_BIOMES if item["canonical_id"] in wanted]
        if not selected:
            raise SystemExit(f"No Batch B biomes matched --only={args.only}")

    prepared: list[tuple[CustomLevelBuilder, CustomMapBuilder, dict[str, Any]]] = []
    for spec in selected:
        lvl, b, info = build_standalone_biome(spec["canonical_id"], has_water=spec["has_water"])
        print(
            f"[OK] {info['canonical_id']:12s} ({info['official_code']} {info['activity_name']}) "
            f"water={info['water_id']} ({info['water_family']}) warns=0",
            flush=True,
        )
        prepared.append((lvl, b, info))

    if args.dry_run:
        print(f"Dry-run PASS ({len(prepared)}/{len(selected)} Batch B standalone biomes validated).")
        return 0

    t0 = time.monotonic()
    V2_IMG_DIR.mkdir(parents=True, exist_ok=True)
    tmp_qa = ARK_BATTLE_ROOT / "state/tmp_qa" / args.slot
    work_dir = tmp_qa / "biomes_b"
    work_dir.mkdir(parents=True, exist_ok=True)

    # Preserve existing entries if running --only subset
    existing_by_id: dict[str, dict[str, Any]] = {}
    if MANIFEST_OUT.exists():
        try:
            prev = json.loads(MANIFEST_OUT.read_text(encoding="utf-8"))
            if isinstance(prev, list):
                existing_by_id = {str(x["canonical_id"]): x for x in prev if isinstance(x, dict) and "canonical_id" in x}
        except Exception:
            existing_by_id = {}

    try:
        for idx, (lvl, b, info) in enumerate(prepared):
            cid = info["canonical_id"]
            cfg_path = work_dir / f"{cid}_map_config.json"
            lvl_path = work_dir / f"{cid}_custom_level.json"
            meta_tmp = work_dir / f"{cid}_meta.json"
            out_png = V2_IMG_DIR / f"biome_{cid}.png"

            b.save(cfg_path)
            lvl.save(lvl_path)

            rep = _run_render_cli(
                config_path=cfg_path,
                level_path=lvl_path,
                out_path=out_png,
                meta_path=meta_tmp,
                slot=args.slot,
                keep_warm=(idx < len(prepared) - 1),
            )
            entry = {
                **info,
                "rgb_mean": rep["rgb_mean"],
                "runtime": rep["runtime"],
                "validation_warnings": rep["validation_warnings"],
                "elapsed_seconds": rep["elapsed_seconds"],
            }
            existing_by_id[cid] = entry
            print(
                f"RENDERED [{idx + 1}/{len(prepared)}] {cid}: RGB={rep['rgb_mean']} "
                f"errs={rep['runtime']['errors']} -> {out_png.name}",
                flush=True,
            )
    finally:
        stop_warm_players(key=args.slot)
        if tmp_qa.exists():
            shutil.rmtree(tmp_qa, ignore_errors=True)

    ordered = [
        existing_by_id[item["canonical_id"]]
        for item in BATCH_B_BIOMES
        if item["canonical_id"] in existing_by_id
    ]
    MANIFEST_OUT.write_text(json.dumps(ordered, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"DONE Batch B ({len(ordered)}/6 entries, {round(time.monotonic() - t0, 2)}s) -> {MANIFEST_OUT}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
