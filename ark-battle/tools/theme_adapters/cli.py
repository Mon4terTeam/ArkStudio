#!/usr/bin/env python3
"""Unified CLI for Arknights 2.8.01 Offline Theme Adapters.

Examples:
    ark-battle/.venv/bin/python -m theme_adapters.cli list
    ark-battle/.venv/bin/python -m theme_adapters.cli export --theme map_latelan --out /tmp/pack_latelan
    ark-battle/.venv/bin/python -m theme_adapters.cli export --theme map_cropland --variant day --out /tmp/pack_hs8
    ark-battle/.venv/bin/python -m theme_adapters.cli export --theme map_reedfield --out /tmp/pack_fc1
    ark-battle/.venv/bin/python -m theme_adapters.cli export --theme map_doss_shore --variant shore --out /tmp/pack_dh1
    ark-battle/.venv/bin/python -m theme_adapters.cli export --theme map_survivaloasis_city --variant oasis --out /tmp/pack_as4
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Type

from .auto_adapter import AutoThemeAdapter
from .base import BaseThemeAdapter, DEFAULT_AB_ROOT, load_catalog
from .cropland_reedfield import CroplandReedfieldAdapter
from .laterano import LateranoAdapter
from .scene_importer import import_vanilla_scene
from .water_biome import WaterBiomeAdapter

ADAPTER_CLASSES: list[Type[BaseThemeAdapter]] = [
    LateranoAdapter,
    CroplandReedfieldAdapter,
    WaterBiomeAdapter,
]


def resolve_adapter(theme_id: str) -> BaseThemeAdapter:
    for cls in ADAPTER_CLASSES:
        if theme_id in cls.supported_themes:
            return cls(theme_id=theme_id)
    return AutoThemeAdapter(theme_id=theme_id)


def cmd_list() -> None:
    cat = load_catalog()
    themes = cat.get("themes", {})
    by_tier: dict[str, int] = {}
    for e in themes.values():
        by_tier[e["tier"]] = by_tier.get(e["tier"], 0) + 1
    print(f"Total cataloged themes: {len(themes)} | {by_tier}")
    print("Registered specialized family adapters:")
    for cls in ADAPTER_CLASSES:
        print(f"  - {cls.adapter_name} ({cls.tier}): {', '.join(cls.supported_themes)}")


def cmd_export(theme_id: str, out_dir: Path, variant: str) -> None:
    adapter = resolve_adapter(theme_id)
    res = adapter.export_theme_pack(out_dir=out_dir, variant=variant)
    print(json.dumps({
        "theme_id": res.theme_id,
        "adapter": res.adapter_name,
        "tier": res.tier,
        "variant": res.variant,
        "out_dir": str(res.out_dir),
        "config_path": str(res.config_path),
        "exported_meshes": len(res.manifest["asset_discovery"]["exported_meshes"]),
        "atlas_textures": len(res.manifest["asset_discovery"]["atlas_textures"]),
        "audit_warnings": res.manifest["asset_discovery"]["audit_warnings"],
    }, ensure_ascii=False, indent=2))


def cmd_import_scene(scene_ab: Path, out_dir: Path, theme_dirs: list[Path] | None) -> None:
    res = import_vanilla_scene(scene_ab=scene_ab, out_dir=out_dir, theme_dirs=theme_dirs)
    print(json.dumps({
        "source_scene": res["source_scene"],
        "theme_dirs": res["theme_dirs"],
        "grid": res["grid"],
        "stats": res["stats"],
        "config_path": str(out_dir / "map_config.json"),
        "palette_path": str(out_dir / "palette_index.json"),
    }, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Arknights 2.8.01 Theme Adapter CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="List registered ThemeAdapters and catalog summary")
    p_exp = sub.add_parser("export", help="Export a portable theme_pack/ + map_config.json")
    p_exp.add_argument("--theme", required=True, help="Theme ID (e.g. map_latelan, map_cropland, map_doss_shore)")
    p_exp.add_argument("--variant", default="default", help="Theme variant (e.g. day, night, sunlit, dusk, oasis, shore)")
    p_exp.add_argument("--out", type=Path, required=True, help="Output theme_pack directory")

    p_imp = sub.add_parser("import-scene", help="Import any vanilla level_*.ab into an editable Asset Palette + map_config.json")
    p_imp.add_argument("--scene", type=Path, required=True, help="Path to level_*.ab (absolute or relative to AB root)")
    p_imp.add_argument("--theme-dir", type=Path, action="append", default=None, help="Optional arts/maps/map_* directory (auto-detected if omitted)")
    p_imp.add_argument("--out", type=Path, required=True, help="Output scene pack directory")

    args = parser.parse_args(argv)
    if args.cmd == "list":
        cmd_list()
    elif args.cmd == "export":
        cmd_export(args.theme, args.out, args.variant)
    elif args.cmd == "import-scene":
        sc = args.scene if args.scene.is_absolute() else (DEFAULT_AB_ROOT / args.scene)
        tdirs = None
        if args.theme_dir:
            tdirs = [p if p.is_absolute() else (DEFAULT_AB_ROOT / p) for p in args.theme_dir]
        cmd_import_scene(sc, args.out, tdirs)


if __name__ == "__main__":
    main()
