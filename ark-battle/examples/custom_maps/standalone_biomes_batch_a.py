#!/usr/bin/env python3
"""Standalone 12-Biome Zero-Donor Visual Presentation Audit — Batch A (6 Official Themes).

Renders 6 diverse standalone official Theme Packs v2 directly on the shared 11x7 zero-donor
standard arena (`preserve_backdrop=False`, using Zero-Shell `empty_scene`) with zero manual per-theme
tuning, proving out-of-the-box visual quality across biomes:
  1. `act16side`   (Laterano sunlit marble)
  2. `act14side`   (Kjerag snow/ice)
  3. `act12side`   (Dossoles beach + real `act12side:MT_Dosshore_water_01`)
  4. `act15side_04` (Yan lantern terrace)
  5. `act35side`   (Sargon desert + real `act35side:MT_Sargon_Pool`)
  6. `act25side`   (Rhine Lab sci-fi interior)

Uses strictly 1 warm slot (`--slot sw_orig3`), writes zero files to `/tmp`, and cleans up
`sw_orig3` & `state/tmp_qa/sw_orig3` in `finally:`.
"""
from __future__ import annotations

import argparse
import json
import shutil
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
from custom_map_kit.render_custom_map import render_custom_map  # noqa: E402
from theme_adapters.official_theme_registry import OFFICIAL_THEMES  # noqa: E402

V2_DIR = (ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview/custom_map_v2").resolve()
IMG_DIR = V2_DIR / "images"
TMP_QA_ROOT = (ARK_BATTLE_ROOT / "state/tmp_qa").resolve()

BATCH_A_SPECS: list[dict[str, Any]] = [
    {"cid": "act16side", "water": None, "summary": "Laterano sunlit marble plaza & balustrades"},
    {"cid": "act14side", "water": None, "summary": "Kjerag glacial snow & translucent ice walkways"},
    {"cid": "act12side", "water": "act12side:MT_Dosshore_water_01", "summary": "Dossoles sunny beach plaza + real stylized water"},
    {"cid": "act15side_04", "water": None, "summary": "Yan evening terrace architecture"},
    {"cid": "act35side", "water": "act35side:MT_Sargon_Pool", "summary": "Sargon sandstone courtyard + real oasis pool"},
    {"cid": "act25side", "water": None, "summary": "Rhine Lab enclosed metallic/glass interior"},
]


def build_standard_biome_level(*, has_water: bool) -> CustomLevelBuilder:
    """Exact shared 11x7 zero-donor standalone arena layout agreed with @shard-2 (#105)."""
    lvl = CustomLevelBuilder(
        11,
        7,
        default_tile="tile_road",
        level_id="Custom/standalone_biome_11x7",
        initial_cost=30,
        life_points=10,
        character_limit=8,
    )
    # Outer corners & E/W flanks: tile_forbidden (also visually verifies non-scrambled tile_forbidden!)
    for r in (0, 1, 2, 4, 5, 6):
        lvl.set_tile(r, 0, "tile_forbidden")
        lvl.set_tile(r, 10, "tile_forbidden")
    lvl.set_tile(3, 0, "tile_end")
    lvl.set_tile(3, 10, "tile_start")

    # Highground galleries & inner sniper bastions (tile_wall)
    lvl.fill_rect(6, 1, 6, 3, "tile_wall")
    lvl.fill_rect(6, 7, 6, 9, "tile_wall")
    lvl.fill_rect(0, 1, 0, 3, "tile_wall")
    lvl.fill_rect(0, 7, 0, 9, "tile_wall")
    lvl.fill_rect(4, 2, 4, 3, "tile_wall")
    lvl.fill_rect(2, 2, 2, 3, "tile_wall")
    lvl.fill_rect(4, 7, 4, 8, "tile_wall")
    lvl.fill_rect(2, 7, 2, 8, "tile_wall")

    # Center columns 4..6: twin recessed canals + central bridge (water) OR plaza (dry)
    if has_water:
        lvl.fill_rect(4, 4, 6, 6, "tile_deepwater")
        lvl.fill_rect(0, 4, 2, 6, "tile_deepwater")
        lvl.fill_rect(3, 4, 3, 6, "tile_road")
    else:
        lvl.fill_rect(6, 4, 6, 6, "tile_wall")
        lvl.fill_rect(0, 4, 0, 6, "tile_wall")
        lvl.fill_rect(2, 4, 4, 6, "tile_floor")
        lvl.fill_rect(5, 4, 5, 6, "tile_road")
        lvl.fill_rect(1, 4, 1, 6, "tile_road")

    lvl.auto_routes()
    lvl.add_default_wave(enemy_id="enemy_1007_slime", count_per_route=3, pre_delay=1.5, interval=2.5)
    return lvl


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render Standalone Biomes Batch A (6 themes)")
    parser.add_argument("--slot", default="sw_orig3", help="Warm-player slot (default: sw_orig3)")
    parser.add_argument("--cids", nargs="+", default=None, help="Optional subset of canonical IDs to render")
    args = parser.parse_args(argv)

    specs = BATCH_A_SPECS
    if args.cids:
        want = set(args.cids)
        specs = [s for s in specs if s["cid"] in want]

    safe_slot = str(args.slot).strip().replace("/", "_") or "sw_orig3"
    work_dir = TMP_QA_ROOT / f"{safe_slot}_biomes_a"
    work_dir.mkdir(parents=True, exist_ok=True)
    IMG_DIR.mkdir(parents=True, exist_ok=True)

    meta_out = V2_DIR / "standalone_biomes_a.json"
    existing_by_cid: dict[str, dict[str, Any]] = {}
    if meta_out.is_file():
        try:
            raw_existing = json.loads(meta_out.read_text(encoding="utf-8"))
            items = raw_existing if isinstance(raw_existing, list) else (raw_existing.get("biomes") or [])
            for item in items:
                if isinstance(item, dict) and item.get("canonical_id"):
                    existing_by_cid[item["canonical_id"]] = item
        except Exception:
            pass

    t0 = time.monotonic()
    try:
        for idx, spec in enumerate(specs, 1):
            cid = spec["cid"]
            water_sel = spec["water"]
            has_water = water_sel is not None

            lvl = build_standard_biome_level(has_water=has_water)
            b = (
                CustomMapBuilder.from_theme_pack(cid, mode="standalone", map_size=lvl.size)
                .set_void_policy("explicit")
            )
            water_id = None
            water_family = None
            if has_water:
                b.add_water_region(0, 4, 6, 6, water=water_sel, surface_z=0.14, basin_depth=0.55)
                wl = b.list_waters(theme=cid)
                water_id = water_sel.split(":", 1)[-1]
                for we in wl:
                    if we.get("water_id") == water_id:
                        water_family = we.get("water_family")
                        break

            warns = b.validate(check_files=True)
            assert warns == [], f"{cid}: validate(check_files=True) failed: {warns}"

            cfg_p = work_dir / f"{cid}_map_config.json"
            lvl_p = work_dir / f"{cid}_custom_level.json"
            b.save(cfg_p)
            lvl.save(lvl_p)

            out_png = IMG_DIR / f"biome_{cid}.png"
            rep = render_custom_map(
                config_path=cfg_p,
                level_path=lvl_p,
                out_path=out_png,
                slot=safe_slot,
                step_frames=12,
                keep_warm=(idx < len(specs)),
            )

            info = OFFICIAL_THEMES.get(cid, {})
            existing_by_cid[cid] = {
                "canonical_id": cid,
                "official_code": info.get("official_code", ""),
                "official_name": info.get("official_name", ""),
                "activity_name": info.get("activity_name", ""),
                "theme_label": info.get("theme_label", ""),
                "summary": spec["summary"],
                "has_water": has_water,
                "water_id": water_id,
                "water_family": water_family,
                "image": f"images/biome_{cid}.png",
                "rgb_mean": rep["rgb_mean"],
                "runtime": rep["runtime"],
            }
            print(
                f"  [{idx}/{len(specs)}] biome_{cid}.png OK | RGB={rep['rgb_mean']} | "
                f"verts={rep['runtime']['total_vertices']} errs={rep['runtime']['errors']}",
                flush=True,
            )
    finally:
        stop_warm_players(key=safe_slot)
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)

    ordered = [existing_by_cid[s["cid"]] for s in BATCH_A_SPECS if s["cid"] in existing_by_cid]
    meta_out.write_text(
        json.dumps(ordered, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Batch A complete ({len(ordered)}/6) in {time.monotonic() - t0:.1f}s -> {meta_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
