"""Persistent Custom Enemy Spec Store & Windows-Portable Bundle Exporter."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from arkbattle.custom_ops.enemy_compiler import validate_and_compile_enemy
from arkbattle.custom_ops.manifest_io import package_manifest_assets
from arkbattle.custom_ops.native_manifest import build_native_manifest_v2
from arkbattle.custom_ops.script_ast import resolve_script_source

ROOT = Path(__file__).resolve().parents[3]  # ark-battle/
ENEMIES_DIR = ROOT / "custom_enemies"
ENEMY_EXPORTS_DIR = ENEMIES_DIR / "exports"


def _ensure_dirs() -> None:
    ENEMIES_DIR.mkdir(parents=True, exist_ok=True)
    ENEMY_EXPORTS_DIR.mkdir(parents=True, exist_ok=True)


def list_custom_enemies() -> list[dict[str, Any]]:
    _ensure_dirs()
    rows = []
    for p in sorted(ENEMIES_DIR.glob("*.spec.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            rows.append({
                "id": d.get("id"),
                "name": d.get("name"),
                "level_type": (d.get("chassis") or {}).get("level_type"),
                "base_enemy": (d.get("chassis") or {}).get("base_enemy"),
                "on_born_buffs": len(d.get("on_born_buff_keys") or []),
                "custom_buffs": len(d.get("custom_buffs") or []),
                "has_script": bool(d.get("script") or d.get("script_file")),
                "path": str(p),
            })
        except Exception as exc:
            rows.append({"path": str(p), "error": str(exc)})
    return rows


def load_enemy_spec(enemy_id: str) -> dict[str, Any]:
    p = ENEMIES_DIR / f"{enemy_id}.spec.json"
    if not p.is_file():
        raise FileNotFoundError(f"Custom enemy spec not found: {enemy_id} (expected {p})")
    return json.loads(p.read_text(encoding="utf-8"))


def load_compiled_enemy_bundle(enemy_id: str) -> dict[str, Any]:
    cp = ENEMIES_DIR / f"{enemy_id}.compiled.json"
    sp = ENEMIES_DIR / f"{enemy_id}.spec.json"
    if cp.is_file() and sp.is_file():
        cp_mtime = cp.stat().st_mtime
        stale = sp.stat().st_mtime > cp_mtime
        if not stale:
            spec = load_enemy_spec(enemy_id)
            _, sf_path, _ = resolve_script_source(spec.get("script"), spec.get("script_file"), ENEMIES_DIR)
            if sf_path is not None and sf_path.stat().st_mtime > cp_mtime:
                stale = True
        if not stale:
            return json.loads(cp.read_text(encoding="utf-8"))
    res = validate_and_compile_enemy(load_enemy_spec(enemy_id))
    if not res["ok"]:
        raise ValueError(f"Enemy {enemy_id} failed compilation: {res['errors']}")
    return res["runtime_bundle"]


def upsert_enemy_spec(spec_dict: dict[str, Any]) -> dict[str, Any]:
    _ensure_dirs()
    res = validate_and_compile_enemy(spec_dict)
    eid = str(spec_dict.get("id") or "")
    if not res["ok"]:
        return {"saved": False, "ok": False, "id": eid, "errors": res["errors"], "warnings": res["warnings"]}

    spec_path = ENEMIES_DIR / f"{eid}.spec.json"
    compiled_path = ENEMIES_DIR / f"{eid}.compiled.json"
    spec_path.write_text(json.dumps(spec_dict, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    compiled_path.write_text(json.dumps(res["runtime_bundle"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    rb = res["runtime_bundle"]
    return {
        "saved": True,
        "ok": True,
        "id": eid,
        "spec_path": str(spec_path),
        "compiled_path": str(compiled_path),
        "errors": [],
        "warnings": res["warnings"],
        "summary": {
            "base_enemy": rb["chassis"]["base_enemy"],
            "level_type": rb["chassis"]["level_type"],
            "on_born_buff_keys": rb["on_born_buff_keys"],
            "custom_buffs": len(rb["custom_buffs"]),
            "custom_elements": len(rb["custom_elements"]),
            "tokens": len(rb["tokens"]),
            "has_script": bool(rb.get("script")),
            "ab_dependencies": rb["ab_dependencies"],
        },
    }


def export_portable_enemy_bundle(enemy_id: str, out_dir: str | Path | None = None) -> dict[str, Any]:
    _ensure_dirs()
    spec = load_enemy_spec(enemy_id)
    compiled = validate_and_compile_enemy(spec)
    if not compiled["ok"]:
        raise ValueError(f"Cannot export invalid enemy {enemy_id}: {compiled['errors']}")
    rb = compiled["runtime_bundle"]

    dest = Path(out_dir).resolve() if out_dir else (ENEMY_EXPORTS_DIR / enemy_id)
    dest.mkdir(parents=True, exist_ok=True)

    spec_out = dest / "spec.json"
    native_manifest_out = dest / f"{enemy_id}.manifest.json"
    readme_out = dest / "README.md"

    manifest_v2 = build_native_manifest_v2(enemy_bundles=[rb])
    package_manifest_assets(
        manifest_v2,
        src_base_dirs=(ENEMIES_DIR,),
        dest_dir=dest,
        primary_section="enemies",
    )

    ab_deps = {
        "base_enemy": rb["ab_dependencies"]["base_enemy"],
        "summon_enemies": list(rb["ab_dependencies"].get("summon_enemies") or []),
        "extra_buffs": list(rb["ab_dependencies"].get("extra_buffs") or []),
        "extra_tokens": list(rb["ab_dependencies"].get("extra_tokens") or []),
        "extra_projectiles": list(rb["ab_dependencies"].get("extra_projectiles") or []),
        "extra_effects": list(rb["ab_dependencies"].get("extra_effects") or []),
    }
    spec_out.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    native_manifest_out.write_text(json.dumps(manifest_v2, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    legacy_lua = dest / f"{enemy_id}.bundle.lua"
    if legacy_lua.exists():
        legacy_lua.unlink()

    chassis_label = (
        f"zero-chassis external_spine (`{Path(rb['chassis']['external_spine']['skeleton_file']).name}`)"
        if rb["chassis"].get("external_spine")
        else f"`{rb['chassis']['base_enemy']}`"
    )
    readme = (
        f"# {rb['name']} (`{rb['id']}` · `{rb['chassis']['level_type']}` — Pure-C++ Native Manifest v2)\n\n"
        f"- **Chassis**: {chassis_label} (`{rb['chassis']['apply_way']}` / `{rb['chassis']['motion']}`)\n"
        f"- **Stats**: HP `{rb['stats']['max_hp']}`, ATK `{rb['stats']['atk']}`, DEF `{rb['stats']['def']}`, "
        f"MR `{rb['stats']['magic_resistance']}`, MoveSpeed `{rb['stats']['move_speed']}`, BAT `{rb['stats']['base_attack_time']}s`, "
        f"Mass `{rb['stats']['mass_level']}`, LP `{rb['chassis']['life_point_reduce']}`\n"
        f"- **OnBorn Buffs**: `{rb['on_born_buff_keys']}` | **Custom Buffs**: {len(rb['custom_buffs'])}\n"
        f"- **AB Dependencies**: `base_enemy={ab_deps['base_enemy']}`, `summon_enemies={ab_deps['summon_enemies']}`, "
        f"`extra_buffs={ab_deps['extra_buffs']}`, `extra_tokens={ab_deps['extra_tokens']}`, "
        f"`extra_projectiles={ab_deps['extra_projectiles']}`, `extra_effects={ab_deps['extra_effects']}`\n\n"
        f"## Native `ArkStudioPlayer.exe` Integration (Linux & Windows — Zero Lua!)\n\n"
        f"1. Copy this export folder (including `assets/spine/`) alongside your battle workspace; any `extra_effects` / `summon_enemies` / `extra_buffs` are preloaded automatically by `CustomInjector`.\n"
        f"2. Set `\"custom_manifest_path\": \"{enemy_id}.manifest.json\"` (or embed inline under `\"custom_manifest\"`) in `battle_config.json`.\n"
        f"3. Reference `\"{rb['id']}\"` directly in your custom map's `LevelData.waves` (`enemyDbRefs` + `SPAWN` action)!\n"
    )
    readme_out.write_text(readme, encoding="utf-8")

    return {
        "ok": True,
        "id": rb["id"],
        "schema": "ark-custom-manifest-v2",
        "export_dir": str(dest),
        "native_manifest": str(native_manifest_out),
        "native_manifest_bytes": native_manifest_out.stat().st_size,
        "ab_dependencies": ab_deps,
    }
