"""Persistent Custom Operator Spec Store, Official Cloner, and Windows-Portable Bundle Exporter."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from arkbattle.custom_ops.chassis_catalog import load_ops_catalog
from arkbattle.custom_ops.compiler import validate_and_compile_unit
from arkbattle.custom_ops.manifest_io import package_manifest_assets
from arkbattle.custom_ops.native_manifest import build_native_manifest_v2
from arkbattle.custom_ops.script_ast import resolve_script_source

ROOT = Path(__file__).resolve().parents[3]  # ark-battle/
UNITS_DIR = ROOT / "custom_units"
EXPORTS_DIR = UNITS_DIR / "exports"
CHAR_TABLE_PATH = ROOT.parent / "docs/mechanics/assets/client_data/character_table.json"


def _ensure_dirs() -> None:
    UNITS_DIR.mkdir(parents=True, exist_ok=True)
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)


def list_custom_units() -> list[dict[str, Any]]:
    """List all saved custom operator specs in ark-battle/custom_units/."""
    _ensure_dirs()
    rows = []
    for p in sorted(UNITS_DIR.glob("*.spec.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            rows.append({
                "id": d.get("id"),
                "name": d.get("name"),
                "profession": (d.get("chassis") or {}).get("profession"),
                "sub_profession_id": (d.get("chassis") or {}).get("sub_profession_id"),
                "base_operator": (d.get("chassis") or {}).get("base_operator"),
                "talents": len(d.get("talents") or []),
                "skills": len(d.get("skills") or []),
                "path": str(p),
            })
        except Exception as exc:
            rows.append({"path": str(p), "error": str(exc)})
    return rows


def load_unit_spec(unit_id: str) -> dict[str, Any]:
    """Load saved UnitSpec JSON by unit_id."""
    p = UNITS_DIR / f"{unit_id}.spec.json"
    if not p.is_file():
        raise FileNotFoundError(f"Custom unit spec not found: {unit_id} (expected {p})")
    return json.loads(p.read_text(encoding="utf-8"))


def load_compiled_bundle(unit_id: str) -> dict[str, Any]:
    """Load or re-compile the portable runtime_bundle for unit_id (auto-recompiles if spec or script_file is newer)."""
    cp = UNITS_DIR / f"{unit_id}.compiled.json"
    sp = UNITS_DIR / f"{unit_id}.spec.json"
    if cp.is_file() and sp.is_file():
        cp_mtime = cp.stat().st_mtime
        stale = sp.stat().st_mtime > cp_mtime
        if not stale:
            spec = load_unit_spec(unit_id)
            _, sf_path, _ = resolve_script_source(spec.get("script"), spec.get("script_file"), UNITS_DIR)
            if sf_path is not None and sf_path.stat().st_mtime > cp_mtime:
                stale = True
        if not stale:
            return json.loads(cp.read_text(encoding="utf-8"))
    spec = load_unit_spec(unit_id)
    res = validate_and_compile_unit(spec)
    if not res["ok"]:
        raise ValueError(f"Unit {unit_id} failed compilation: {res['errors']}")
    return res["runtime_bundle"]


def upsert_unit_spec(spec_dict: dict[str, Any]) -> dict[str, Any]:
    """Validate, compile, and persist a custom operator UnitSpec."""
    _ensure_dirs()
    res = validate_and_compile_unit(spec_dict)
    unit_id = str(spec_dict.get("id") or "")
    if not res["ok"]:
        return {
            "saved": False,
            "ok": False,
            "id": unit_id,
            "errors": res["errors"],
            "warnings": res["warnings"],
        }

    rb = res["runtime_bundle"]
    spec_path = UNITS_DIR / f"{unit_id}.spec.json"
    compiled_path = UNITS_DIR / f"{unit_id}.compiled.json"
    spec_path.write_text(json.dumps(spec_dict, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    compiled_path.write_text(
        json.dumps(rb, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "saved": True,
        "ok": True,
        "id": unit_id,
        "spec_path": str(spec_path),
        "compiled_path": str(compiled_path),
        "errors": [],
        "warnings": res["warnings"],
        "summary": {
            "custom_ranges": len(rb["custom_ranges"]),
            "custom_buffs": len(rb["custom_buffs"]),
            "talents": [t["name"] for t in (rb.get("talents") or [])],
            "auras": len(rb.get("auras") or []),
            "skills": [
                {
                    "slot": s["slot"],
                    "id": s["id"],
                    "skill_class": s["skill_class"],
                    "duration_type": s["duration_type"],
                    "ammo_count": s["ammo_count"],
                }
                for s in rb["skills"]
            ],
            "tokens": len(rb.get("tokens") or []),
            "traps": len(rb.get("traps") or []),
            "ab_dependencies": rb["ab_dependencies"],
        },
        "compiled_dag": res["compiled_dag"],
    }


_POS_FROM_INT: dict[int, str] = {1: "MELEE", 2: "RANGED", 3: "ALL"}
_POS_FROM_CN: dict[str, str] = {"近战位": "MELEE", "远程位": "RANGED", "近战/远程": "ALL"}
_PROF_FROM_INT: dict[int, str] = {
    1: "WARRIOR",
    2: "SNIPER",
    4: "TANK",
    8: "MEDIC",
    16: "SUPPORT",
    32: "CASTER",
    64: "SPECIAL",
    512: "PIONEER",
}
_PROF_FROM_CN: dict[str, str] = {
    "近卫": "WARRIOR",
    "狙击": "SNIPER",
    "重装": "TANK",
    "医疗": "MEDIC",
    "辅助": "SUPPORT",
    "术师": "CASTER",
    "特种": "SPECIAL",
    "先锋": "PIONEER",
}


def _normalize_position(raw: Any, fallback: str = "MELEE") -> str:
    if isinstance(raw, int):
        return _POS_FROM_INT.get(raw, fallback)
    if isinstance(raw, str):
        s = raw.strip()
        if s.upper() in ("MELEE", "RANGED", "ALL"):
            return s.upper()
        if s in _POS_FROM_CN:
            return _POS_FROM_CN[s]
    return fallback


def _normalize_profession(raw: Any, fallback: str = "WARRIOR") -> str:
    if isinstance(raw, int):
        return _PROF_FROM_INT.get(raw, fallback)
    if isinstance(raw, str):
        s = raw.strip()
        if s.upper() in _PROF_FROM_INT.values():
            return s.upper()
        if s in _PROF_FROM_CN:
            return _PROF_FROM_CN[s]
    return fallback


def _normalize_rarity(raw: Any, fallback: int = 6) -> int:
    if isinstance(raw, int):
        return max(1, min(6, raw + 1 if 0 <= raw <= 5 else raw))
    s = str(raw or "").strip()
    if s.startswith("TIER_"):
        tail = s.replace("TIER_", "")
        if tail.isdigit():
            return max(1, min(6, int(tail)))
    if s.isdigit():
        val = int(s)
        return max(1, min(6, val + 1 if 0 <= val <= 5 else val))
    return fallback


def clone_official_unit(
    base_operator: str,
    new_unit_id: str,
    new_name: str | None = None,
) -> dict[str, Any]:
    """Create a starter UnitSpec cloned from an official operator's E2-max stats & chassis."""
    ops = {r["id"]: r for r in load_ops_catalog()}
    row = ops.get(base_operator)
    if row is None:
        matches = [r for r in ops.values() if r.get("name") == base_operator]
        if not matches:
            raise ValueError(f"Official operator not found: {base_operator}")
        row = matches[0]
        base_operator = row["id"]

    stats: dict[str, Any] = {
        "max_hp": 2000,
        "atk": 500,
        "def": 400,
        "magic_resistance": 0.0,
        "cost": 18,
        "block_cnt": 2,
        "base_attack_time": 1.2,
        "attack_speed": 100.0,
        "respawn_time": 70,
        "sp_recovery_per_sec": 1.0,
    }
    range_id = str(row.get("range_id") or "1-1")
    position = _normalize_position(row.get("position"), "MELEE")
    profession = _normalize_profession(row.get("profession"), "WARRIOR")
    sub_prof = str(row.get("sub_profession") or "")
    trait_desc = str(row.get("trait") or "")
    op_name = str(row.get("name") or base_operator)
    raw_rar: Any = row.get("rarity", 5)

    if CHAR_TABLE_PATH.is_file():
        ct = json.loads(CHAR_TABLE_PATH.read_text(encoding="utf-8"))
        chars = ct.get("Characters") if isinstance(ct.get("Characters"), dict) else ct
        c = chars.get(base_operator) if isinstance(chars, dict) else None
        if isinstance(c, dict):
            position = _normalize_position(c.get("Position") if "Position" in c else c.get("position"), position)
            profession = _normalize_profession(c.get("Profession") if "Profession" in c else c.get("profession"), profession)
            sub_prof = str(c.get("SubProfessionId") or c.get("subProfessionId") or sub_prof)
            desc_val = c.get("Description") or c.get("description")
            if desc_val:
                trait_desc = str(desc_val)
            name_val = c.get("Name") or c.get("name")
            if name_val:
                op_name = str(name_val)
            if "Rarity" in c:
                raw_rar = c["Rarity"]
            elif "rarity" in c:
                raw_rar = c["rarity"]
            phases = c.get("Phases") or c.get("phases") or []
            if phases:
                last_p = phases[-1]
                range_id = str(last_p.get("RangeId") or last_p.get("rangeId") or range_id)
                kfs = last_p.get("AttributesKeyFrames") or last_p.get("attributesKeyFrames") or []
                if kfs:
                    d = kfs[-1].get("Data") or kfs[-1].get("data") or {}
                    stats = {
                        "max_hp": int(d["MaxHp"] if "MaxHp" in d else d.get("maxHp", 2000)),
                        "atk": int(d["Atk"] if "Atk" in d else d.get("atk", 500)),
                        "def": int(d["Def"] if "Def" in d else d.get("def", 400)),
                        "magic_resistance": float(d["MagicResistance"] if "MagicResistance" in d else d.get("magicResistance", 0.0)),
                        "cost": int(d["Cost"] if "Cost" in d else d.get("cost", 18)),
                        "block_cnt": int(d["BlockCnt"] if "BlockCnt" in d else d.get("blockCnt", 2)),
                        "base_attack_time": float(d["BaseAttackTime"] if "BaseAttackTime" in d else d.get("baseAttackTime", 1.2)),
                        "attack_speed": float(d["AttackSpeed"] if "AttackSpeed" in d else d.get("attackSpeed", 100.0)),
                        "respawn_time": int(d["RespawnTime"] if "RespawnTime" in d else d.get("respawnTime", 70)),
                        "taunt_level": int(d["TauntLevel"] if "TauntLevel" in d else d.get("tauntLevel", 0)),
                        "hp_recovery_per_sec": float(d["HpRecoveryPerSec"] if "HpRecoveryPerSec" in d else d.get("hpRecoveryPerSec", 0.0)),
                        "sp_recovery_per_sec": float(d["SpRecoveryPerSec"] if "SpRecoveryPerSec" in d else d.get("spRecoveryPerSec", 1.0)),
                        "max_deploy_count": int(d["MaxDeployCount"] if "MaxDeployCount" in d else d.get("maxDeployCount", 1)),
                    }

    rarity_int = _normalize_rarity(raw_rar, 6)
    starter = {
        "schema": "ark-custom-operator-v1",
        "id": new_unit_id,
        "name": new_name or f"{op_name}(自定义)",
        "description": f"Cloned starter from official operator {op_name} ({base_operator})",
        "trait_description": trait_desc,
        "rarity": rarity_int,
        "chassis": {
            "base_operator": base_operator,
            "profession": profession,
            "sub_profession_id": sub_prof,
            "position": position,
        },
        "stats": stats,
        "base_range": {"mode": "preset", "range_id": range_id},
        "custom_buffs": [],
        "talents": [],
        "skills": [],
        "acceptance_criteria": [],
    }
    return upsert_unit_spec(starter)


def export_portable_bundle(
    unit_id: str,
    out_dir: str | Path | None = None,
    *,
    skill_slot: int | None = None,
) -> dict[str, Any]:
    """Export a pure-data `ark-custom-manifest-v2` bundle for native C++ ArkStudioPlayer.exe (zero Lua!)."""
    _ensure_dirs()
    spec = load_unit_spec(unit_id)
    compiled = validate_and_compile_unit(spec)
    if not compiled["ok"]:
        raise ValueError(f"Cannot export invalid unit {unit_id}: {compiled['errors']}")
    rb = compiled["runtime_bundle"]

    dest = Path(out_dir).resolve() if out_dir else (EXPORTS_DIR / unit_id)
    dest.mkdir(parents=True, exist_ok=True)

    spec_out = dest / "spec.json"
    dag_out = dest / "compiled_dag.json"
    native_manifest_out = dest / f"{unit_id}.manifest.json"
    readme_out = dest / "README.md"

    raw_deps = rb.get("ab_dependencies") or {}
    ab_deps = {
        "base_operator": raw_deps.get("base_operator") or "",
        "extra_skills": list(raw_deps.get("extra_skills") or []),
        "extra_enemies": list(raw_deps.get("extra_enemies") or []),
        "extra_skill_icons": list(raw_deps.get("extra_skill_icons") or []),
        "extra_skins": list(raw_deps.get("extra_skins") or []),
        "extra_buffs": list(raw_deps.get("extra_buffs") or []),
        "extra_tokens": list(raw_deps.get("extra_tokens") or []),
        "extra_projectiles": list(raw_deps.get("extra_projectiles") or []),
        "extra_effects": list(raw_deps.get("extra_effects") or []),
    }

    skills = rb.get("skills") or []
    primary_rb = dict(rb)
    if skill_slot is not None:
        valid_slots = [int(s["slot"]) for s in skills]
        if skills and int(skill_slot) not in valid_slots:
            raise ValueError(f"Skill slot {skill_slot} not found on {unit_id}; available slots: {valid_slots}")
        primary_rb["_skill_slot"] = int(skill_slot)
    elif skills:
        primary_rb["_skill_slot"] = int(skills[0].get("slot") or 1)

    manifest_v2 = build_native_manifest_v2(operator_bundles=[primary_rb])
    packaged_files = package_manifest_assets(
        manifest_v2,
        src_base_dirs=(UNITS_DIR,),
        dest_dir=dest,
        primary_section="operators",
    )

    spec_out.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    dag_out.write_text(json.dumps(compiled["compiled_dag"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    native_manifest_out.write_text(json.dumps(manifest_v2, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Clean up legacy split per-skill manifests and legacy Lua bundles
    for stale_manifest in dest.glob("manifest_s*.json"):
        stale_manifest.unlink(missing_ok=True)
    legacy_lua = dest / f"{unit_id}.bundle.lua"
    if legacy_lua.exists():
        legacy_lua.unlink()

    selected_slot = int((manifest_v2["operators"][0] if manifest_v2.get("operators") else {}).get("selected_skill_slot") or 0)
    skill_lines = [
        f"  - S{int(sk['slot'])} `{sk['id']}` ({sk['name']}, `{sk['skill_class']}`)"
        + (" [default selected]" if int(sk["slot"]) == selected_slot else "")
        for sk in skills
    ]
    skills_md = ("\n- **Skills** (unified inside `" + f"{unit_id}.manifest.json` -> `operators[0].skills[]`, `selected_skill_slot={selected_slot}`):\n" + "\n".join(skill_lines)) if skill_lines else "\n- **Skills**: None (`skills: []`, `selected_skill_slot: 0`)"

    visual_ref = (
        f"external_spine({rb['chassis']['external_spine']['skeleton_file']})"
        if isinstance(rb["chassis"].get("external_spine"), dict)
        else (rb["chassis"].get("skin_id") or rb["chassis"].get("base_operator") or "ZeroChassis")
    )
    readme = (
        f"# {rb['name']} (`{rb['id']}` — Pure-C++ Native Manifest v2)\n\n"
        f"- **Chassis / Visual**: `{visual_ref}` (`{rb['chassis']['profession']}` / `{rb['chassis']['sub_profession_id']}`)\n"
        f"- **Stats**: HP `{rb['stats']['max_hp']}`, ATK `{rb['stats']['atk']}`, DEF `{rb['stats']['def']}`, "
        f"MR `{rb['stats']['magic_resistance']}`, Block `{rb['stats']['block_cnt']}`, Cost `{rb['stats']['cost']}`, "
        f"BAT `{rb['stats']['base_attack_time']}s`, ASPD `{rb['stats']['attack_speed']}`{skills_md}\n"
        f"- **AB Dependencies**: `base_operator={ab_deps['base_operator']}`, "
        f"`extra_skills={ab_deps['extra_skills']}`, `extra_enemies={ab_deps['extra_enemies']}`, "
        f"`extra_skill_icons={ab_deps['extra_skill_icons']}`, `extra_skins={ab_deps['extra_skins']}`, "
        f"`extra_buffs={ab_deps['extra_buffs']}`, `extra_tokens={ab_deps['extra_tokens']}`, "
        f"`extra_projectiles={ab_deps['extra_projectiles']}`, `extra_effects={ab_deps['extra_effects']}`\n\n"
        f"## Native `ArkStudioPlayer.exe` Integration (Linux & Windows — Zero Lua!)\n\n"
        f"1. Ensure all AB dependencies (`preload`) are present in the prepared bundle closure.\n"
        f"2. Set `\"custom_manifest_path\": \"{unit_id}.manifest.json\"` in `battle_config.json`.\n"
        f"3. Switch skills by editing `operators[0].selected_skill_slot` (all skills are bundled inside `operators[0].skills[]`).\n"
    )
    readme_out.write_text(readme, encoding="utf-8")

    return {
        "ok": True,
        "id": rb["id"],
        "schema": "ark-custom-manifest-v2",
        "export_dir": str(dest),
        "native_manifest": str(native_manifest_out),
        "native_manifest_bytes": native_manifest_out.stat().st_size,
        "selected_skill_slot": selected_slot,
        "skill_count": len(skills),
        "extra_skill_manifests": {},
        "packaged_files": sorted(set(packaged_files)),
        "ab_dependencies": ab_deps,
    }


export_unit_bundle = export_portable_bundle
