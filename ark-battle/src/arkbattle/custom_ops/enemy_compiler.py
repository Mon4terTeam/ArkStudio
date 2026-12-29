"""Pure-Native CustomEnemySpec Static Semantic Linter & Portable Runtime Bundle Compiler."""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from arkbattle.custom_ops.chassis_catalog import load_action_schemas, load_enum_schemas
from arkbattle.custom_ops.compiler import (
    _compile_attack_profile,
    _serialize_external_spine,
    compile_custom_buffs,
    compile_token_or_trap,
    detect_official_buff_dependencies,
    get_enum_table,
    resolve_enum_value,
)
from arkbattle.custom_ops.enemy_spec import CustomEnemySpec
from arkbattle.custom_ops.script_ast import (
    extract_script_ast,
    lint_custom_element_issues,
    lint_quickjs_warnings,
    resolve_script_source,
    typecheck_script,
)
from arkbattle.custom_ops.spec import CustomBuffSpec

ROOT = Path(__file__).resolve().parents[3]
ENEMIES_CATALOG_JSONL = ROOT / "data/enemies_catalog.jsonl"
_ENEMIES_SET: set[str] | None = None
_ENEMY_ID_RE = re.compile(r"""['"](enemy_[0-9]+_[a-zA-Z0-9_]+)['"]""")


def _enemy_ids() -> set[str]:
    global _ENEMIES_SET
    if _ENEMIES_SET is None:
        s: set[str] = set()
        if ENEMIES_CATALOG_JSONL.is_file():
            for ln in ENEMIES_CATALOG_JSONL.read_text("utf-8").splitlines():
                if ln.strip():
                    s.add(json.loads(ln)["id"])
        _ENEMIES_SET = s
    return _ENEMIES_SET


def validate_and_compile_enemy(
    spec_dict: dict[str, Any],
    *,
    asset_base_dir: Path | None = None,
) -> dict[str, Any]:
    """Validate CustomEnemySpec against 2.8.01 schemas & compile to portable runtime bundle."""
    errors: list[str] = []
    warnings: list[str] = []

    try:
        spec = CustomEnemySpec.model_validate(spec_dict)
    except Exception as exc:
        return {"ok": False, "errors": [f"CustomEnemySpec schema validation error: {exc}"], "warnings": []}

    known_enemies = _enemy_ids()
    action_schemas = load_action_schemas()
    enum_schemas = load_enum_schemas()
    abn_vals = get_enum_table(enum_schemas, "AbnormalFlag")

    ext_base = asset_base_dir or (ROOT / "custom_enemies")
    ext_spine = _serialize_external_spine(spec.chassis.external_spine, "chassis", errors, ext_base)
    base_enemy = "" if ext_spine else (spec.chassis.base_enemy or "")
    if not ext_spine and known_enemies and base_enemy not in known_enemies:
        errors.append(f"chassis.base_enemy '{base_enemy}' not found in enemies catalog")

    try:
        side_type_idx_name, _ = resolve_enum_value(enum_schemas, "SideTypeIndex", spec.chassis.side_type_index)
    except ValueError as exc:
        errors.append(f"chassis.side_type_index: {exc}")
        side_type_idx_name = "ENEMY"
    try:
        specific_block_mask_name, _ = resolve_enum_value(enum_schemas, "SideType", spec.chassis.specific_block_mask)
    except ValueError as exc:
        errors.append(f"chassis.specific_block_mask: {exc}")
        specific_block_mask_name = "NONE"

    if spec.stats.max_hp <= 0:
        errors.append("stats.max_hp must be > 0")
    if spec.stats.base_attack_time <= 0:
        errors.append("stats.base_attack_time must be > 0")

    all_buff_specs: list[CustomBuffSpec] = list(spec.custom_buffs)
    on_born_buffs: list[str] = []
    for bk in (spec.on_born_buff_keys or []):
        if bk and bk not in on_born_buffs:
            on_born_buffs.append(bk)
    ab_extra_projectiles: list[str] = list(spec.extra_projectiles)
    enemy_custom_ranges: list[dict[str, Any]] = []
    compiled_base_attack = _compile_attack_profile(
        spec.base_attack,
        spec.id,
        "base_attack",
        enemy_custom_ranges,
        enum_schemas,
        ab_extra_projectiles,
        errors,
    )

    if spec.stats.immunes:
        for imm in spec.stats.immunes:
            if imm not in abn_vals:
                errors.append(f"stats.immunes: invalid AbnormalFlag '{imm}'")
        imm_key = f"{spec.id}_extra_immunes"
        all_buff_specs.append(CustomBuffSpec(
            buff_key=imm_key,
            is_durable_buff=True,
            status_resistable="NO",
            life_time_type="INFINITY",
            override_type="UNIQUE",
            abnormal_immunes=list(spec.stats.immunes),
        ))
        if imm_key not in on_born_buffs:
            on_born_buffs.append(imm_key)

    # Full 39-field BuffData compilation
    seen_buff_keys: set[str] = set()
    compiled_buffs = compile_custom_buffs(
        all_buff_specs,
        action_schemas,
        enum_schemas,
        errors,
        warnings,
        seen_buff_keys=seen_buff_keys,
    )

    # Compile custom tokens
    compiled_tokens = [
        compile_token_or_trap(
            tk,
            default_host_key="",
            default_is_trap=bool(tk.is_trap),
            action_schemas=action_schemas,
            enum_schemas=enum_schemas,
            ab_extra_projectiles=ab_extra_projectiles,
            errors=errors,
            warnings=warnings,
        )
        for tk in (spec.tokens or [])
    ]

    # Merge explicit ab_dependencies hints (if provided in spec)
    hint_deps = spec.ab_dependencies or {}
    extra_tokens_set: set[str] = (
        set(spec.extra_tokens)
        | {str(x) for x in (hint_deps.get("extra_tokens") or []) if x}
        | {str(t["base_token"]) for t in compiled_tokens if t.get("base_token")}
        | {str(t["skin_id"]) for t in compiled_tokens if str(t.get("skin_id") or "").startswith(("token_", "trap_"))}
    )
    extra_projs_set: set[str] = (
        set(ab_extra_projectiles)
        | {str(x) for x in (hint_deps.get("extra_projectiles") or []) if x}
    )
    summon_enemies_set: set[str] = (
        set(spec.extra_enemies)
        | {str(x) for x in (hint_deps.get("summon_enemies") or []) if x}
        | {str(x) for x in (hint_deps.get("extra_enemies") or []) if x}
    )
    extra_effects_set: set[str] = (
        {str(ef).strip() for ef in (spec.extra_effects or []) if str(ef).strip()}
        | {str(ef).strip() for ef in (hint_deps.get("extra_effects") or []) if str(ef).strip()}
    )

    script_ast: dict[str, Any] | None = None
    script_typecheck: dict[str, Any] | None = None
    script_source, _script_path, script_err = resolve_script_source(
        spec.script, spec.script_file, ROOT / "custom_enemies"
    )
    if script_err:
        errors.append(script_err)

    if script_source and script_source.strip():
        script_typecheck = typecheck_script(script_source)
        if not script_typecheck.get("available", True):
            for diag in script_typecheck.get("diagnostics") or []:
                warnings.append(f"script typecheck skipped: {diag.get('message', '')}")
        elif not script_typecheck.get("ok"):
            for diag in script_typecheck.get("diagnostics") or []:
                loc = f"L{diag.get('line', 0)}:{diag.get('col', 0)}" if diag.get("line") else ""
                errors.append(f"script tsc {diag.get('code', 'ERR')} ({loc}): {diag.get('message', diag.get('raw', ''))}")

        script_ast = extract_script_ast(script_source)
        if script_ast.get("ok"):
            xrefs = script_ast.get("xrefs") or {}
            declared_tokens = set(extra_tokens_set) | {str(t["id"]) for t in compiled_tokens}
            for tk in xrefs.get("tokenKeys") or []:
                if tk not in declared_tokens:
                    warnings.append(f"script calls ark.spawnToken('{tk}') missing from spec.extra_tokens")
            for pk in xrefs.get("projectileKeys") or []:
                if pk not in extra_projs_set:
                    warnings.append(f"script calls ark.spawnStaticProjectile('{pk}') missing from spec.extra_projectiles")
            for nd_call in script_ast.get("nonDeterministicCalls") or []:
                warnings.append(
                    f"script uses non-deterministic API '{nd_call.get('call')}' at L{nd_call.get('line')} "
                    "(use ark.dice(prob) / ark.random())"
                )
            warnings.extend(lint_quickjs_warnings(script_ast, script_source))

        # Auto-detect official summoned enemy IDs referenced in script
        for m in _ENEMY_ID_RE.finditer(script_source):
            cand_eid = m.group(1)
            if cand_eid != base_enemy and (not known_enemies or cand_eid in known_enemies):
                summon_enemies_set.add(cand_eid)

    for se in sorted(summon_enemies_set):
        if known_enemies and se not in known_enemies:
            errors.append(f"summon enemy '{se}' not found in enemies catalog")

    compiled_custom_elements = [ce.model_dump() for ce in (spec.custom_elements or [])]
    ce_errs, ce_warns = lint_custom_element_issues(
        compiled_custom_elements,
        seen_buff_keys,
        script_ast,
        script_source or "",
    )
    errors.extend(ce_errs)
    warnings.extend(ce_warns)

    # Generic official BuffDB auto-detection (zero hardcoded buff keys!)
    all_referenced_buffs: list[str] = list(on_born_buffs)
    for ce in compiled_custom_elements:
        all_referenced_buffs.extend(ce.get("char_break_buffs") or [])
        all_referenced_buffs.extend(ce.get("enemy_break_buffs") or [])
    for hb in hint_deps.get("extra_buffs") or []:
        all_referenced_buffs.append(str(hb))
    all_sub_buffs = list(compiled_buffs)
    all_custom_buff_keys = set(seen_buff_keys)
    sub_scripts = [script_source or ""]
    for tok in compiled_tokens:
        all_referenced_buffs.extend(tok.get("on_born_buff_keys") or [])
        for a in tok.get("auras") or []:
            all_referenced_buffs.extend(a.get("buff_keys") or [])
            all_referenced_buffs.extend(a.get("passive_buff_keys") or [])
        if tok.get("skill"):
            tsk = tok["skill"]
            for k in ("buff_keys", "passive_buff_keys", "during_buff_keys", "after_buff_keys", "discard_buff_keys"):
                all_referenced_buffs.extend(tsk.get(k) or [])
            if tsk.get("replacement_attack"):
                all_referenced_buffs.extend(tsk["replacement_attack"].get("active_buff_keys") or [])
            for a in tsk.get("auras") or []:
                all_referenced_buffs.extend(a.get("buff_keys") or [])
                all_referenced_buffs.extend(a.get("passive_buff_keys") or [])
        for tb in tok.get("custom_buffs") or []:
            all_sub_buffs.append(tb)
            all_custom_buff_keys.add(str(tb["buff_key"]))
        if tok.get("script"):
            sub_scripts.append(str(tok["script"]))

    extra_buffs = detect_official_buff_dependencies(
        compiled_buffs=all_sub_buffs,
        referenced_buff_keys=all_referenced_buffs,
        script_source="\n".join(sub_scripts),
        script_ast=script_ast,
        declared_custom_buff_keys=all_custom_buff_keys,
    )

    for cb in all_sub_buffs:
        for ek_field in ("effect_key", "override_effect_key"):
            ev_s = str(cb.get(ek_field) or "").strip()
            if ev_s:
                extra_effects_set.add(ev_s)
    for pa in spec.projectile_auras or []:
        for ef in pa.effects or []:
            if str(ef).strip():
                extra_effects_set.add(str(ef).strip())
        if str(pa.effect_on_eliminate_pos or "").strip():
            extra_effects_set.add(str(pa.effect_on_eliminate_pos).strip())
    for tok in compiled_tokens:
        for au in tok.get("auras") or []:
            for ef in au.get("effects") or []:
                if str(ef).strip():
                    extra_effects_set.add(str(ef).strip())
        tsk = tok.get("skill")
        if isinstance(tsk, dict):
            for ef in tsk.get("begin_effects") or []:
                if str(ef).strip():
                    extra_effects_set.add(str(ef).strip())
            for au in tsk.get("auras") or []:
                for ef in au.get("effects") or []:
                    if str(ef).strip():
                        extra_effects_set.add(str(ef).strip())

    chassis_dump = spec.chassis.model_dump()
    chassis_dump["base_enemy"] = base_enemy
    chassis_dump["external_spine"] = ext_spine
    chassis_dump["side_type_index"] = side_type_idx_name
    chassis_dump["specific_block_mask"] = specific_block_mask_name

    runtime_bundle = {
        "schema": "ark-custom-enemy-runtime-v2",
        "id": spec.id,
        "name": spec.name,
        "appellation": spec.appellation,
        "description": spec.description,
        "chassis": chassis_dump,
        "base_attack": compiled_base_attack,
        "custom_ranges": enemy_custom_ranges,
        "stats": {
            "max_hp": spec.stats.max_hp,
            "atk": spec.stats.atk,
            "def": spec.stats.def_,
            "magic_resistance": spec.stats.magic_resistance,
            "move_speed": spec.stats.move_speed,
            "attack_speed": spec.stats.attack_speed,
            "base_attack_time": spec.stats.base_attack_time,
            "block_cnt": spec.stats.block_cnt,
            "mass_level": spec.stats.mass_level,
            "hp_recovery_per_sec": spec.stats.hp_recovery_per_sec,
            "ep_damage_resistance": spec.stats.ep_damage_resistance,
            "ep_resistance": spec.stats.ep_resistance,
            "stun_immune": spec.stats.stun_immune,
            "silence_immune": spec.stats.silence_immune,
            "sleep_immune": spec.stats.sleep_immune,
            "frozen_immune": spec.stats.frozen_immune,
            "levitate_immune": spec.stats.levitate_immune,
            "immunes": spec.stats.immunes,
        },
        "on_born_buff_keys": on_born_buffs,
        "projectile_auras": [pa.model_dump() for pa in (spec.projectile_auras or [])],
        "custom_elements": compiled_custom_elements,
        "custom_buffs": compiled_buffs,
        "tokens": compiled_tokens,
        "script": script_source,
        "script_file": spec.script_file,
        "script_ast": script_ast,
        "script_typecheck": script_typecheck,
        "extra_effects": sorted(extra_effects_set),
        "external_assets": {
            str(lp): (
                {"bundle_path": str(val), "asset_name": ""}
                if isinstance(val, str)
                else {"bundle_path": str((val or {}).get("bundle_path") or ""), "asset_name": str((val or {}).get("asset_name") or "")}
            )
            for lp, val in (spec.external_assets or {}).items()
            if lp and val
        },
        "ab_dependencies": {
            "base_enemy": base_enemy,
            "summon_enemies": sorted(summon_enemies_set),
            "extra_buffs": extra_buffs,
            "extra_tokens": sorted(extra_tokens_set),
            "extra_projectiles": sorted(extra_projs_set),
            "extra_effects": sorted(extra_effects_set),
        },
        "design_notes": spec.design_notes,
        "acceptance_criteria": [c.model_dump() for c in spec.acceptance_criteria],
    }

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "runtime_bundle": runtime_bundle,
    }
