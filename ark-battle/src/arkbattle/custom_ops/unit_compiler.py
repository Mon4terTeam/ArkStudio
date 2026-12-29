"""Custom operator, skill, aura, token/trap, and external spine compiler."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from arkbattle.custom_ops.buff_compiler import (
    compile_custom_buffs,
    detect_official_buff_dependencies,
)
from arkbattle.custom_ops.chassis_catalog import (
    load_action_schemas,
    load_enum_schemas,
    load_ops_catalog,
)
from arkbattle.custom_ops.enums import (
    get_enum_table,
    normalize_target_options,
    resolve_enum_value,
)
from arkbattle.custom_ops.script_ast import (
    ARK_BATTLE_ROOT,
    extract_script_ast,
    lint_custom_element_issues,
    lint_quickjs_warnings,
    resolve_script_source,
    typecheck_script,
)
from arkbattle.custom_ops.spec import (
    AttackProfileSpec,
    AuraSpec,
    CustomBuffSpec,
    SkillSpec,
    TokenSpec,
    UnitSpec,
)

_ADVANCED_SCRIPT_EVENTS = {
    "overrideAttr",
    "overrideBlockRadius",
    "overrideMotionBlock",
    "checkBuildable",
    "beforeSetHp",
    "queryMaxEs",
    "abilityCastStart",
    "elementBreak",
    "elementBreakEnd",
    "beforeApplyModifier",
    "afterApplyModifier",
    "calculateDamage",
    "projectileBorn",
    "projectileHit",
    "projectileStop",
    "projectileBounce",
    "projectileCustomHit",
    "actionNode",
}

_BASIC_NATIVE_EXPRESSIBLE_APIS = frozenset({
    "on",
    "frame",
    "getEntity",
    "listOperators",
    "listTokens",
    "listTraps",
    "listEnemies",
    "listAllChars",
    "listAllyMovers",
    "listProjectiles",
    "getProjectile",
    "getBlockedEnemies",
    "getBlocker",
    "hasBuff",
    "addBuff",
    "removeBuff",
    "setHp",
    "dealDamage",
    "dealRawDamage",
    "dealElementDamage",
    "heal",
    "modifySp",
    "getMapSize",
    "getTileInfo",
    "getCost",
    "getMaxCost",
    "getMinCost",
    "getCostTimerPeriod",
    "listDeckCards",
    "getCardInfo",
    "getRemainingDeployCnt",
    "getTileSlotCount",
    "getTileUnits",
    "incMetric",
    "setMetric",
    "pushEvent",
    "log",
    "getFieldNumber",
    "getFieldString",
})

_SCRIPT_SPAWN_ENEMY_RE = re.compile(
    r"""\b(?:spawnEnemy|createEnemy)\s*\(\s*['"](enemy_[a-zA-Z0-9_]+)['"]"""
)


def _ops_by_id() -> dict[str, dict[str, Any]]:
    return {r["id"]: r for r in load_ops_catalog()}


def compile_attack_profile(
    ap: AttackProfileSpec | None,
    owner_id: str,
    label: str,
    custom_ranges: list[dict[str, Any]],
    enum_schemas: dict[str, Any],
    ab_extra_projectiles: list[str],
    errors: list[str],
    default_range_id: str | None = None,
) -> dict[str, Any] | None:
    if ap is None:
        return None
    rid = default_range_id
    if ap.range is not None:
        if ap.range.mode == "grid":
            if not ap.range.grids:
                errors.append(f"{label}.range.mode=='grid' requires non-empty grids")
            rid = f"range_{owner_id}_{label}"
            custom_ranges.append({"id": rid, "grids": ap.range.grids})
        else:
            rid = ap.range.range_id
    if ap.ability_class in ("RangedAttack", "RangedHeal") and not (ap.projectile_key or "").strip():
        errors.append(
            f"{label}: ability_class='{ap.ability_class}' requires a non-empty projectile_key "
            "(no silent downgrade to MeleeAttack/Heal)"
        )
    if ap.max_targets_by_block and ap.max_targets is not None:
        errors.append(
            f"{label}: cannot set both max_targets_by_block=True and max_targets={ap.max_targets}"
        )
    filter_vals = get_enum_table(enum_schemas, "FilterUtil.FilterType")
    if ap.target_priority is not None and filter_vals and ap.target_priority not in filter_vals:
        errors.append(f"{label}.target_priority: invalid FilterUtil.FilterType '{ap.target_priority}'")
    if ap.projectile_key:
        ab_extra_projectiles.append(ap.projectile_key)
    by_block = bool(ap.max_targets_by_block)
    max_t = 0 if by_block else (int(ap.max_targets) if ap.max_targets is not None else 0)
    compiled_to: dict[str, Any] | None = None
    if ap.target_options is not None:
        compiled_to = normalize_target_options(ap.target_options, enum_schemas, errors, f"{label}.target_options")
    compiled_combat_atk = (
        compile_attack_profile(
            ap.combat_attack,
            owner_id,
            f"{label}_combat",
            custom_ranges,
            enum_schemas,
            ab_extra_projectiles,
            errors,
        )
        if ap.combat_attack is not None
        else None
    )
    out: dict[str, Any] = {
        "enabled": True,
        "ability_class": ap.ability_class or "",
        "range_id": rid or "",
        "max_targets": max_t,
        "max_targets_by_block": by_block,
        "limit_target_num": ap.limit_target_num,
        "use_blocked_selector": ap.use_blocked_selector,
        "keep_target": ap.keep_target,
        "target_motion": ap.target_motion or "",
        "target_side": ap.target_side or "",
        "target_priority": ap.target_priority or "",
        "ignore_camouflage": ap.ignore_camouflage,
        "damage_type": ap.damage_type or "",
        "atk_scale": float(ap.atk_scale) if ap.atk_scale is not None else 0.0,
        "atk_scale_key": ap.atk_scale_key or "",
        "projectile_key": ap.projectile_key or "",
        "reset_attack_cd": bool(ap.reset_attack_cd),
        "disable_combat_attack": bool(ap.disable_combat_attack),
    }
    if ap.anim_key is not None:
        out["anim_key"] = str(ap.anim_key)
    if ap.wait_for_attack_event is not None:
        out["wait_for_attack_event"] = bool(ap.wait_for_attack_event)
    if ap.has_no_action_node is not None:
        out["has_no_action_node"] = bool(ap.has_no_action_node)
    if compiled_to is not None:
        out["target_options"] = compiled_to
    if compiled_combat_atk is not None:
        out["combat_attack"] = compiled_combat_atk
    return out


def compile_aura(
    aura: AuraSpec,
    owner_id: str,
    ctx: str,
    custom_ranges: list[dict[str, Any]],
    enum_schemas: dict[str, Any],
    errors: list[str],
    *,
    talent_id: str | None = None,
    force_active_when: str | None = None,
) -> dict[str, Any]:
    a_rid = aura.range_id or ""
    if aura.range is not None:
        if aura.range.mode == "grid":
            if not aura.range.grids:
                errors.append(f"{ctx}.range.mode=='grid' requires non-empty grids")
            a_rid = f"range_{owner_id}_{ctx.replace('.', '_').replace('[', '_').replace(']', '')}"
            custom_ranges.append({"id": a_rid, "grids": aura.range.grids})
        else:
            a_rid = aura.range.range_id or a_rid

    if not aura.buff_keys and not aura.passive_buff_keys and not aura.effects:
        errors.append(f"{ctx} ({aura.id}): buff_keys, passive_buff_keys, and effects cannot all be empty")

    try:
        side_name, _ = resolve_enum_value(enum_schemas, "SideType", aura.target_side)
    except ValueError as exc:
        errors.append(f"{ctx}.target_side: {exc}")
        side_name = "ALLY"
    try:
        motion_name, _ = resolve_enum_value(enum_schemas, "MotionMask", aura.target_motion)
    except ValueError as exc:
        errors.append(f"{ctx}.target_motion: {exc}")
        motion_name = "ALL"
    try:
        cat_name, _ = resolve_enum_value(enum_schemas, "EntityCategory", aura.target_category)
    except ValueError as exc:
        errors.append(f"{ctx}.target_category: {exc}")
        cat_name = "DEFAULT"
    try:
        self_opt_name, _ = resolve_enum_value(enum_schemas, "AuraAbility.SelfOption", aura.self_option)
    except ValueError as exc:
        errors.append(f"{ctx}.self_option: {exc}")
        self_opt_name = "INCLUDE"

    compiled_to: dict[str, Any] | None = None
    if aura.target_options is not None:
        compiled_to = normalize_target_options(aura.target_options, enum_schemas, errors, f"{ctx}.target_options")

    out: dict[str, Any] = {
        "id": aura.id,
        "ability_class": aura.ability_class or "",
        "talent_id": talent_id,
        "active_when": force_active_when or aura.active_when,
        "range_mode": aura.range_mode,
        "use_owner_attack_range": aura.use_owner_attack_range,
        "range_id": a_rid,
        "target_side": side_name,
        "target_motion": motion_name,
        "target_category": cat_name,
        "self_option": self_opt_name,
        "remove_when_target_leave": bool(aura.remove_when_target_leave),
        "remove_when_detached": bool(aura.remove_when_detached),
        "listen_unit_reborn_event": bool(aura.listen_unit_reborn_event),
        "force_tick": aura.force_tick,
        "interval": float(aura.interval),
        "buff_keys": list(aura.buff_keys),
        "passive_buff_keys": list(aura.passive_buff_keys),
        "effects": list(aura.effects),
    }
    if compiled_to is not None:
        out["target_options"] = compiled_to
    return out


def compile_skill(
    sk: SkillSpec,
    owner_id: str,
    custom_ranges: list[dict[str, Any]],
    enum_schemas: dict[str, Any],
    ab_extra_projectiles: list[str],
    errors: list[str],
    warnings: list[str],
) -> dict[str, Any]:
    """Validate and compile a pure native ``SkillSpec``."""
    sk_range_id = None
    if sk.range is not None:
        if sk.range.mode == "grid":
            if not sk.range.grids:
                errors.append(f"skill {sk.id}: range.mode=='grid' requires non-empty grids")
            sk_range_id = f"range_{owner_id}_sk{sk.slot}"
            custom_ranges.append({"id": sk_range_id, "grids": sk.range.grids})
        else:
            sk_range_id = sk.range.range_id

    if sk.skill_class == "CastSkillWithLimitTimes" and sk.ammo_count <= 0:
        errors.append(f"skill {sk.id}: CastSkillWithLimitTimes requires ammo_count > 0")
    if sk.ammo_count > 0 and sk.skill_class != "CastSkillWithLimitTimes":
        errors.append(f"skill {sk.id}: ammo_count > 0 requires skill_class='CastSkillWithLimitTimes'")
    if sk.duration_type == "AMMO" and sk.skill_class != "CastSkillWithLimitTimes":
        errors.append(f"skill {sk.id}: duration_type='AMMO' requires skill_class='CastSkillWithLimitTimes'")
    if sk.duration_type == "AMMO" and sk.ammo_count <= 0:
        errors.append(f"skill {sk.id}: duration_type='AMMO' requires ammo_count > 0")

    is_ammo = (sk.ammo_count > 0) or (sk.skill_class == "CastSkillWithLimitTimes") or (sk.duration_type == "AMMO")
    eff_duration_type = "AMMO" if is_ammo else sk.duration_type
    eff_duration = (-1.0 if is_ammo else 20.0) if sk.duration is None else float(sk.duration)

    is_passive = sk.skill_type == "PASSIVE" or sk.skill_class == "PassiveSkill"
    if sk.skill_class == "PassiveSkill" and sk.skill_type != "PASSIVE":
        warnings.append(f"skill {sk.id}: PassiveSkill should use skill_type='PASSIVE'")
    if sk.sp.cost <= 0 and not is_passive:
        errors.append(f"skill {sk.id}: sp.cost must be > 0 for non-PASSIVE skill")

    compiled_ra: dict[str, Any] | None = None
    if sk.replacement_attack is not None:
        ra = sk.replacement_attack
        try:
            dt_name, _ = resolve_enum_value(enum_schemas, "DamageType", ra.damage_type)
        except ValueError as exc:
            errors.append(f"skill {sk.id}.replacement_attack.damage_type: {exc}")
            dt_name = "PHYSICAL"
        try:
            el_name, _ = resolve_enum_value(enum_schemas, "ElementType", ra.element_damage_type)
        except ValueError as exc:
            errors.append(f"skill {sk.id}.replacement_attack.element_damage_type: {exc}")
            el_name = "NONE"
        if ra.projectile_key:
            ab_extra_projectiles.append(ra.projectile_key)
        compiled_ra = {
            "ability_class": ra.ability_class,
            "damage_type": dt_name,
            "atk_scale": float(ra.atk_scale),
            "element_damage_type": el_name,
            "ep_damage_ratio": float(ra.ep_damage_ratio),
            "additional_times": int(ra.additional_times),
            "trigger_delta": float(ra.trigger_delta),
            "split_damage": bool(ra.split_damage),
            "projectile_key": ra.projectile_key,
            "anim_key": ra.anim_key,
            "active_buff_keys": list(ra.active_buff_keys),
        }

    compiled_sk_attack = compile_attack_profile(
        sk.attack_override,
        owner_id,
        f"sk{sk.slot}_attack",
        custom_ranges,
        enum_schemas,
        ab_extra_projectiles,
        errors,
    )

    compiled_sk_auras = [
        compile_aura(
            aura,
            owner_id,
            f"sk{sk.slot}_aura_{aura.id or aidx}",
            custom_ranges,
            enum_schemas,
            errors,
            force_active_when="skill_active",
        )
        for aidx, aura in enumerate(sk.auras or [])
    ]

    compiled_sk_out: dict[str, Any] = {
        "slot": sk.slot,
        "id": sk.id,
        "name": sk.name,
        "description": sk.description,
        "icon_id": sk.icon_id,
        "icon_file": sk.icon_file,
        "override_token_key": sk.override_token_key,
        "skill_class": sk.skill_class,
        "skill_type": sk.skill_type,
        "sp_type": sk.sp.type,
        "init_sp": sk.sp.init,
        "sp_cost": sk.sp.cost,
        "max_charge": sk.sp.max_charge,
        "sp_increment": float(sk.sp.increment),
        "duration_type": eff_duration_type,
        "duration": eff_duration,
        "ammo_count": int(sk.ammo_count),
        "can_discard_remaining": bool(sk.can_discard_remaining),
        "check_buff_early_finish": bool(sk.check_buff_early_finish),
        "allow_no_target": bool(sk.allow_no_target),
        "is_overload_skill": bool(sk.is_overload_skill),
        "play_skill_begin_anim": bool(sk.play_skill_begin_anim),
        "switch_to_state": bool(sk.switch_to_state),
        "check_finished_buff_when_stop_affect": bool(sk.check_finished_buff_when_stop_affect),
        "recover_sp_if_target_dead": bool(sk.recover_sp_if_target_dead),
        "cancel_if_search_target_failed": bool(sk.cancel_if_search_target_failed),
        "restart_fsm_on_end": bool(sk.restart_fsm_on_end),
        "skill_level": int(sk.skill_level) if sk.skill_level is not None else None,
        "range_id": sk_range_id,
        "buff_keys": list(sk.buff_keys),
        "passive_buff_keys": list(sk.passive_buff_keys),
        "during_buff_keys": list(sk.during_buff_keys),
        "after_buff_keys": list(sk.after_buff_keys),
        "discard_buff_keys": list(sk.discard_buff_keys),
        "begin_effects": list(sk.begin_effects),
        "blackboard": dict(sk.blackboard),
        "auras": compiled_sk_auras,
        "projectile_auras": [pa.model_dump() for pa in (sk.projectile_auras or [])],
        "replacement_attack": compiled_ra,
        "attack_override": compiled_sk_attack,
    }
    if sk.channeling_anim is not None:
        compiled_sk_out["channeling_anim"] = {
            "begin_anim": sk.channeling_anim.begin_anim,
            "loop_anim": sk.channeling_anim.loop_anim,
            "end_anim": sk.channeling_anim.end_anim,
            "play_idle_anim_in_the_end": bool(sk.channeling_anim.play_idle_anim_in_the_end),
        }
    if sk.animator_hooker is not None:
        compiled_sk_out["animator_hooker"] = {
            "exclude_anim_keys": list(sk.animator_hooker.exclude_anim_keys),
            "replace_anim_pairs": [
                {"from_anim_key": p.from_anim_key, "to_anim_key": p.to_anim_key}
                for p in sk.animator_hooker.replace_anim_pairs
            ],
        }
    return compiled_sk_out


def serialize_external_spine(
    es: Any,
    label: str,
    errors: list[str],
    base_dir: Path,
) -> dict[str, Any] | None:
    if es is None:
        return None
    skel = str(es.skeleton_file or "").strip()
    atlas = str(es.atlas_file or "").strip()
    textures = [str(t).strip() for t in (es.textures or []) if str(t).strip()]
    if not skel or not atlas or not textures:
        errors.append(f"{label}.external_spine requires non-empty skeleton_file, atlas_file, and textures[]")
        return None
    for field_lbl, rel_p in [("skeleton_file", skel), ("atlas_file", atlas)] + [
        (f"textures[{i}]", tp) for i, tp in enumerate(textures)
    ]:
        p = Path(rel_p)
        resolved = p if p.is_absolute() else (base_dir / p)
        if not resolved.is_file():
            errors.append(f"{label}.external_spine.{field_lbl} file not found: {rel_p} (checked {resolved})")
    if not any(a.anim_key == "Default" for a in (es.animations or [])):
        errors.append(
            f"{label}.external_spine.animations must include an entry with anim_key='Default' "
            "(required by Torappu.Battle.SpineAnimator.ResetSkeletonToDefaultPose)"
        )
    return {
        "skeleton_file": skel,
        "atlas_file": atlas,
        "textures": textures,
        "scale": float(es.scale),
        "graphic_scale": float(es.graphic_scale),
        "graphic_offset": [float(v) for v in es.graphic_offset[:3]],
        "default_face": es.default_face,
        "muzzle_pos": [float(v) for v in es.muzzle_pos[:3]],
        "hit_pos": [float(v) for v in es.hit_pos[:3]],
        "head_pos": [float(v) for v in es.head_pos[:3]],
        "straight_alpha": bool(es.straight_alpha),
        "initial_skin": str(es.initial_skin or ""),
        "animations": [
            {
                "anim_key": a.anim_key,
                "anim_name": a.anim_name,
                "loop": bool(a.loop),
                "speed": float(a.speed),
                "ignore_missing": bool(a.ignore_missing),
            }
            for a in (es.animations or [])
        ],
        "mix_settings": [
            {
                "source_anim_name": m.source_anim_name,
                "target_anim_name": m.target_anim_name,
                "mix_anim_name": m.mix_anim_name,
                "illegal_source_anim_name": m.illegal_source_anim_name,
                "illegal_target_anim_name": m.illegal_target_anim_name,
                "accept_all_source": bool(m.accept_all_source),
            }
            for m in (es.mix_settings or [])
        ],
    }


def compile_token_or_trap(
    tok: TokenSpec,
    *,
    default_host_key: str,
    default_is_trap: bool,
    action_schemas: dict[str, Any],
    enum_schemas: dict[str, Any],
    ab_extra_projectiles: list[str],
    errors: list[str],
    warnings: list[str],
) -> dict[str, Any]:
    """Compile a custom TokenSpec / TrapSpec cleanly with full talents, auras, buffs, and native SkillSpec."""
    tid = tok.id
    tok_ranges: list[dict[str, Any]] = [dict(r) for r in (tok.custom_ranges or [])]
    base_range_id = tok.base_range_id or ""
    if tok.base_range is not None:
        if tok.base_range.mode == "grid":
            if not tok.base_range.grids:
                errors.append(f"token {tid}: base_range.mode=='grid' requires non-empty grids")
            base_range_id = f"range_{tid}_base"
            tok_ranges.append({"id": base_range_id, "grids": tok.base_range.grids})
        elif tok.base_range.range_id:
            base_range_id = tok.base_range.range_id

    abn_vals = get_enum_table(enum_schemas, "AbnormalFlag")
    tok_buff_specs: list[CustomBuffSpec] = list(tok.custom_buffs or [])
    on_born_buff_keys: list[str] = []
    for bk in tok.on_born_buff_keys or []:
        if bk and bk not in on_born_buff_keys:
            on_born_buff_keys.append(bk)
    if tok.stats.immunes:
        for imm in tok.stats.immunes:
            if imm not in abn_vals:
                errors.append(f"token {tid}.stats.immunes: invalid AbnormalFlag '{imm}'")
        imm_key = f"{tid}_base_immunes"
        tok_buff_specs.append(CustomBuffSpec(
            buff_key=imm_key,
            is_durable_buff=True,
            status_resistable="NO",
            life_time_type="INFINITY",
            override_type="UNIQUE",
            abnormal_immunes=list(tok.stats.immunes),
        ))
        if imm_key not in on_born_buff_keys:
            on_born_buff_keys.append(imm_key)

    tok_buffs = compile_custom_buffs(tok_buff_specs, action_schemas, enum_schemas, errors, warnings)

    tok_talents: list[dict[str, Any]] = []
    tok_auras: list[dict[str, Any]] = [
        compile_aura(a, tid, f"aura_{a.id or i}", tok_ranges, enum_schemas, errors)
        for i, a in enumerate(tok.auras or [])
    ]
    for t in tok.talents or []:
        t_rid = t.range_id or ""
        if t.range is not None:
            if t.range.mode == "grid":
                if not t.range.grids:
                    errors.append(f"token {tid}.talent {t.id}: range.mode=='grid' requires non-empty grids")
                t_rid = f"range_{tid}_t_{t.id}"
                tok_ranges.append({"id": t_rid, "grids": t.range.grids})
            elif t.range.range_id:
                t_rid = t.range.range_id
        tok_talents.append({
            "id": t.id,
            "name": t.name,
            "description": t.description,
            "range_id": t_rid,
            "buff_keys": list(t.buff_keys),
        })
        for bk in t.buff_keys:
            if bk not in on_born_buff_keys:
                on_born_buff_keys.append(bk)
        for aidx, a in enumerate(t.auras or []):
            tok_auras.append(
                compile_aura(a, tid, f"t_{t.id}_aura_{a.id or aidx}", tok_ranges, enum_schemas, errors, talent_id=t.id)
            )

    tok_base_attack = compile_attack_profile(
        tok.base_attack, tid, "base_attack", tok_ranges, enum_schemas, ab_extra_projectiles, errors
    )
    tok_skill = (
        compile_skill(tok.skill, tid, tok_ranges, enum_schemas, ab_extra_projectiles, errors, warnings)
        if tok.skill is not None
        else None
    )

    try:
        side_name, _ = resolve_enum_value(enum_schemas, "SideType", tok.side_type)
    except ValueError as exc:
        errors.append(f"token {tid}.side_type: {exc}")
        side_name = "ALLY"
    try:
        prof_name, _ = resolve_enum_value(enum_schemas, "ProfessionCategory", tok.profession)
    except ValueError as exc:
        errors.append(f"token {tid}.profession: {exc}")
        prof_name = "TOKEN"
    try:
        pos_name, _ = resolve_enum_value(enum_schemas, "BuildableType", tok.position)
    except ValueError as exc:
        errors.append(f"token {tid}.position: {exc}")
        pos_name = "ALL"
    try:
        cat_name, _ = resolve_enum_value(enum_schemas, "EntityCategory", tok.entity_category)
    except ValueError as exc:
        errors.append(f"token {tid}.entity_category: {exc}")
        cat_name = "DEFAULT"

    tok_ext_spine = serialize_external_spine(
        tok.external_spine, f"token {tid}", errors, ARK_BATTLE_ROOT / "custom_units"
    )
    out: dict[str, Any] = {
        "id": tid,
        "name": tok.name or tid,
        "description": tok.description,
        "trait_description": tok.trait_description,
        "base_token": tok.base_token,
        "skin_id": tok.skin_id,
        "avatar_file": tok.avatar_file,
        "portrait_file": tok.portrait_file,
        "external_spine": tok_ext_spine,
        "skin_animations": [
            {
                "anim_key": a.anim_key,
                "anim_name": a.anim_name,
                "loop": bool(a.loop),
                "speed": float(a.speed),
                "ignore_missing": bool(a.ignore_missing),
            }
            for a in (tok.skin_animations or [])
        ],
        "skin_mix_settings": [
            {
                "source_anim_name": m.source_anim_name,
                "target_anim_name": m.target_anim_name,
                "mix_anim_name": m.mix_anim_name,
                "illegal_source_anim_name": m.illegal_source_anim_name,
                "illegal_target_anim_name": m.illegal_target_anim_name,
                "accept_all_source": bool(m.accept_all_source),
            }
            for m in (tok.skin_mix_settings or [])
        ],
        "root_class": tok.root_class,
        "is_trap": bool(tok.is_trap or default_is_trap),
        "hidden": bool(tok.hidden),
        "token_or_host_key": tok.token_or_host_key or default_host_key,
        "recharge_only_once": bool(tok.recharge_only_once),
        "is_infinity": bool(tok.is_infinity),
        "withdrawable": bool(tok.withdrawable),
        "side_type": side_name,
        "hit_range_id": tok.hit_range_id,
        "initial_cnt": int(tok.initial_cnt),
        "profession": prof_name,
        "position": pos_name,
        "entity_category": cat_name,
        "occupy_deploy_cnt": bool(tok.occupy_deploy_cnt),
        "exclude_occupied_by_walk_enemy": bool(tok.exclude_occupied_by_walk_enemy),
        "need_specify_direction": bool(tok.need_specify_direction),
        "max_deploy_cnt": int(tok.max_deploy_cnt),
        "max_deck_stack_cnt": int(tok.max_deck_stack_cnt),
        "base_range_id": base_range_id,
        "stats": tok.stats.model_dump(by_alias=True),
        "talents": tok_talents,
        "on_born_buff_keys": on_born_buff_keys,
        "auras": tok_auras,
        "projectile_auras": [pa.model_dump() for pa in (tok.projectile_auras or [])],
        "custom_ranges": tok_ranges,
        "custom_buffs": tok_buffs,
        "base_attack": tok_base_attack,
        "skill": tok_skill,
        "script": tok.script,
    }
    if tok.limit_by_host_attack_range is not None:
        out["limit_by_host_attack_range"] = bool(tok.limit_by_host_attack_range)
    if tok.card_policy is not None:
        try:
            cp_name, _ = resolve_enum_value(enum_schemas, "Deck.Card.Policy", tok.card_policy)
            out["card_policy"] = cp_name
        except ValueError as exc:
            errors.append(f"token {tid}.card_policy: {exc}")
    return out


def validate_and_compile_unit(spec_dict: dict[str, Any]) -> dict[str, Any]:
    """Validate CustomOperatorSpec / UnitSpec against 2.8.01 schemas and compile to portable runtime bundle."""
    errors: list[str] = []
    warnings: list[str] = []

    try:
        spec = UnitSpec.model_validate(spec_dict)
    except Exception as exc:
        return {"ok": False, "errors": [f"UnitSpec schema validation error: {exc}"], "warnings": []}

    ops_map = _ops_by_id()
    action_schemas = load_action_schemas()
    enum_schemas = load_enum_schemas()

    base_op = (spec.chassis.base_operator or "").strip()
    if base_op and base_op not in ops_map:
        errors.append(f"chassis.base_operator '{base_op}' not found in official operator catalog")

    abn_vals = get_enum_table(enum_schemas, "AbnormalFlag")
    for imm in spec.stats.immunes:
        if imm not in abn_vals:
            errors.append(f"stats.immunes: invalid AbnormalFlag '{imm}'")
    if spec.stats.attack_speed < 10 or spec.stats.attack_speed > 600:
        warnings.append(f"stats.attack_speed={spec.stats.attack_speed} will be clamped to [10, 600] by BattleFormula")
    if spec.stats.base_attack_time <= 0:
        errors.append("stats.base_attack_time must be > 0")

    custom_ranges: list[dict[str, Any]] = []
    if spec.base_range.mode == "grid":
        if not spec.base_range.grids:
            errors.append("base_range.mode=='grid' requires non-empty grids list")
        base_range_id = f"range_{spec.id}_base"
        custom_ranges.append({"id": base_range_id, "grids": spec.base_range.grids})
    else:
        base_range_id = spec.base_range.range_id or "1-1"

    all_buff_specs: list[CustomBuffSpec] = list(spec.custom_buffs)
    ab_extra_projectiles: list[str] = list(spec.extra_projectiles)

    compiled_base_attack = compile_attack_profile(
        spec.base_attack, spec.id, "base_attack", custom_ranges, enum_schemas, ab_extra_projectiles, errors
    )

    if spec.chassis.position == "RANGED" and spec.chassis.profession != "MEDIC":
        atk_cls = (compiled_base_attack or {}).get("ability_class") or ""
        proj_k = (compiled_base_attack or {}).get("projectile_key") or ""
        if atk_cls in ("", "RangedAttack") and not proj_k:
            warnings.append(
                f"{spec.id}: RANGED operator has no base_attack.projectile_key; "
                "specify a real vanilla projectile_key (e.g. 'projectile_amgoat', 'projectile_chr_cello') "
                "or explicit ability_class so RangedAttack does not fail silently"
            )

    auto_on_born_buff_keys: list[str] = []
    if spec.stats.immunes:
        imm_key = f"{spec.id}_base_immunes"
        all_buff_specs.append(CustomBuffSpec(
            buff_key=imm_key,
            is_durable_buff=True,
            status_resistable="NO",
            life_time_type="INFINITY",
            override_type="UNIQUE",
            abnormal_immunes=list(spec.stats.immunes),
        ))
        auto_on_born_buff_keys.append(imm_key)

    compiled_talents: list[dict[str, Any]] = []
    compiled_auras: list[dict[str, Any]] = [
        compile_aura(aura, spec.id, f"aura_{aura.id or aidx}", custom_ranges, enum_schemas, errors)
        for aidx, aura in enumerate(spec.auras or [])
    ]
    for t in spec.talents:
        t_rid = t.range_id or ""
        if t.range is not None:
            if t.range.mode == "grid":
                if not t.range.grids:
                    errors.append(f"talent {t.id}.range.mode=='grid' requires non-empty grids")
                t_rid = f"range_{spec.id}_t_{t.id}"
                custom_ranges.append({"id": t_rid, "grids": t.range.grids})
            elif t.range.range_id:
                t_rid = t.range.range_id
        compiled_talents.append({
            "id": t.id,
            "name": t.name,
            "description": t.description,
            "range_id": t_rid,
            "token_key": t.token_key,
            "buff_keys": list(t.buff_keys),
        })
        for aidx, aura in enumerate(t.auras or []):
            compiled_auras.append(
                compile_aura(
                    aura,
                    spec.id,
                    f"t_{t.id}_aura_{aura.id or aidx}",
                    custom_ranges,
                    enum_schemas,
                    errors,
                    talent_id=t.id,
                )
            )

    compiled_skills = [
        compile_skill(sk, spec.id, custom_ranges, enum_schemas, ab_extra_projectiles, errors, warnings)
        for sk in spec.skills
    ]

    seen_buff_keys: set[str] = set()
    compiled_buffs = compile_custom_buffs(
        all_buff_specs,
        action_schemas,
        enum_schemas,
        errors,
        warnings,
        seen_buff_keys=seen_buff_keys,
    )

    compiled_traps = [
        compile_token_or_trap(
            tr,
            default_host_key=spec.id,
            default_is_trap=True,
            action_schemas=action_schemas,
            enum_schemas=enum_schemas,
            ab_extra_projectiles=ab_extra_projectiles,
            errors=errors,
            warnings=warnings,
        )
        for tr in (spec.traps or [])
    ]
    compiled_tokens = [
        compile_token_or_trap(
            tk,
            default_host_key=spec.id,
            default_is_trap=False,
            action_schemas=action_schemas,
            enum_schemas=enum_schemas,
            ab_extra_projectiles=ab_extra_projectiles,
            errors=errors,
            warnings=warnings,
        )
        for tk in (spec.tokens or [])
    ]

    compiled_enemies: list[dict[str, Any]] = []
    if spec.enemies:
        from arkbattle.custom_ops.enemy_compiler import validate_and_compile_enemy

        for eidx, raw_en in enumerate(spec.enemies):
            if not isinstance(raw_en, dict):
                errors.append(f"enemies[{eidx}]: must be an object")
                continue
            eres = validate_and_compile_enemy(raw_en, asset_base_dir=ARK_BATTLE_ROOT / "custom_units")
            for ee in eres.get("errors") or []:
                errors.append(f"enemies[{eidx}]: {ee}")
            for ew in eres.get("warnings") or []:
                warnings.append(f"enemies[{eidx}]: {ew}")
            if eres.get("runtime_bundle"):
                compiled_enemies.append(eres["runtime_bundle"])

    visual_label = base_op or spec.chassis.skin_id or "ZeroChassis"
    dag_nodes: list[dict[str, Any]] = [
        {
            "id": "root",
            "kind": "unit",
            "label": f"{spec.name} ({spec.id})",
            "subtitle": f"{spec.chassis.profession}/{spec.chassis.sub_profession_id} · 外观 {visual_label}",
        }
    ]
    dag_edges: list[dict[str, str]] = []
    for t in compiled_talents:
        tid = f"talent_{t['id']}"
        dag_nodes.append({"id": tid, "kind": "talent", "label": t["name"], "subtitle": t["description"][:60]})
        dag_edges.append({"from": "root", "to": tid})
        for bk in t["buff_keys"]:
            dag_edges.append({"from": tid, "to": f"buff_{bk}"})
    for sk in compiled_skills:
        sid = f"skill_{sk['slot']}"
        dur_lbl = f"{sk['ammo_count']}发弹药" if sk["duration_type"] == "AMMO" else f"{sk['duration']:g}s"
        dag_nodes.append({
            "id": sid,
            "kind": "skill",
            "label": f"S{sk['slot']} {sk['name']} ({sk['skill_class']})",
            "subtitle": f"SP {sk['init_sp']}/{sk['sp_cost']} · {sk['skill_type']} · {dur_lbl}",
        })
        dag_edges.append({"from": "root", "to": sid})
        for bk in (
            list(sk.get("buff_keys") or [])
            + list(sk.get("passive_buff_keys") or [])
            + list(sk.get("during_buff_keys") or [])
            + list(sk.get("after_buff_keys") or [])
            + list(sk.get("discard_buff_keys") or [])
        ):
            dag_edges.append({"from": sid, "to": f"buff_{bk}"})
    for cb in compiled_buffs:
        bid = f"buff_{cb['buff_key']}"
        ev_sum = ", ".join(f"{e}({len(ns)})" for e, ns in cb["events"].items())
        attr_sum = ", ".join(f"{a['attribute_type']}:{a['formula_item']}={a['value']}" for a in cb["attr_modifiers"])
        abn_sum = ", ".join(a["name"] for a in cb["abnormal_flags"])
        sub = " | ".join(x for x in (attr_sum, abn_sum, ev_sum) if x)
        dag_nodes.append({"id": bid, "kind": "buff", "label": cb["buff_key"], "subtitle": sub[:100]})

    script_ast: dict[str, Any] | None = None
    script_typecheck: dict[str, Any] | None = None
    script_source, _script_path, script_err = resolve_script_source(
        spec.script, spec.script_file, ARK_BATTLE_ROOT / "custom_units"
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
        if not script_ast.get("ok"):
            warnings.append(f"script AST extraction failed: {script_ast.get('error', 'unknown error')}")
        else:
            xrefs = script_ast.get("xrefs") or {}
            declared_tokens = set(spec.extra_tokens)
            for _tr in compiled_traps:
                declared_tokens.add(str(_tr["id"]))
                if _tr.get("base_token"):
                    declared_tokens.add(str(_tr["base_token"]))
            for _tk in compiled_tokens:
                declared_tokens.add(str(_tk["id"]))
                if _tk.get("base_token"):
                    declared_tokens.add(str(_tk["base_token"]))
            declared_projs = set(ab_extra_projectiles)

            for tk in xrefs.get("tokenKeys") or []:
                if tk not in declared_tokens:
                    warnings.append(
                        f"script calls ark.spawnToken('{tk}') which is missing from spec.extra_tokens (required for AB preload)"
                    )
            for pk in xrefs.get("projectileKeys") or []:
                if pk not in declared_projs:
                    warnings.append(
                        f"script calls ark.spawnStaticProjectile('{pk}') which is missing from spec.extra_projectiles (required for AB preload)"
                    )

            for nd_call in script_ast.get("nonDeterministicCalls") or []:
                warnings.append(
                    f"script uses non-deterministic API '{nd_call.get('call')}' at L{nd_call.get('line')} "
                    "(breaks 30Hz determinism; use ark.dice(prob) / ark.random() instead)"
                )

            warnings.extend(lint_quickjs_warnings(script_ast, script_source))

            handlers = script_ast.get("handlers") or []
            if handlers:
                uses_advanced = False
                for h in handlers:
                    if h.get("event") in _ADVANCED_SCRIPT_EVENTS:
                        uses_advanced = True
                        break
                    for n in h.get("nodes") or []:
                        api_name = n.get("apiName")
                        if n.get("kind") in ("mutate", "return") or (api_name and api_name not in _BASIC_NATIVE_EXPRESSIBLE_APIS):
                            uses_advanced = True
                            break
                    if uses_advanced:
                        break
                if not uses_advanced:
                    warnings.append(
                        "script only uses basic triggers/actions that native BuffTemplate & ActionNode can express; "
                        "prefer native declarative specs over QuickJS"
                    )

                dag_nodes.append({
                    "id": "script_root",
                    "kind": "script",
                    "label": f"QuickJS-NG 引擎脚本 ({len(handlers)} Hooks)",
                    "subtitle": ", ".join(h["event"] for h in handlers)[:100],
                })
                dag_edges.append({"from": "root", "to": "script_root"})
                skill_anchor = f"skill_{compiled_skills[0]['slot']}" if compiled_skills else "script_root"
                for h in handlers:
                    h_nodes = h.get("nodes") or []
                    if not h_nodes:
                        continue
                    h_root_id = f"qjs_{h_nodes[0]['id']}"
                    parent_id = skill_anchor if h.get("event") in ("skillStart", "skillEnd") else "script_root"
                    dag_edges.append({"from": parent_id, "to": h_root_id})
                    for n in h_nodes:
                        dnid = f"qjs_{n['id']}"
                        dag_nodes.append({
                            "id": dnid,
                            "kind": f"script_{n['kind']}",
                            "label": str(n.get("label") or n["id"])[:80],
                            "subtitle": f"{h['event']} L{n.get('line', h.get('startLine', 0))}",
                        })
                        bkey = n.get("buffKey")
                        if bkey and bkey in seen_buff_keys:
                            dag_edges.append({"from": dnid, "to": f"buff_{bkey}"})
                    for e in h.get("edges") or []:
                        dag_edges.append({"from": f"qjs_{e['source']}", "to": f"qjs_{e['target']}"})

    compiled_custom_elements = [ce.model_dump() for ce in (spec.custom_elements or [])]
    ce_errs, ce_warns = lint_custom_element_issues(
        compiled_custom_elements,
        seen_buff_keys,
        script_ast,
        script_source or "",
    )
    errors.extend(ce_errs)
    warnings.extend(ce_warns)

    all_referenced_buffs: list[str] = list(auto_on_born_buff_keys)
    for t in compiled_talents:
        all_referenced_buffs.extend(t["buff_keys"])
    for a in compiled_auras:
        all_referenced_buffs.extend(a["buff_keys"])
        all_referenced_buffs.extend(a["passive_buff_keys"])
    for sk in compiled_skills:
        all_referenced_buffs.extend(sk["buff_keys"])
        all_referenced_buffs.extend(sk["passive_buff_keys"])
        all_referenced_buffs.extend(sk["during_buff_keys"])
        all_referenced_buffs.extend(sk["after_buff_keys"])
        all_referenced_buffs.extend(sk["discard_buff_keys"])
        if sk.get("replacement_attack"):
            all_referenced_buffs.extend(sk["replacement_attack"].get("active_buff_keys") or [])
        for a in sk.get("auras") or []:
            all_referenced_buffs.extend(a["buff_keys"])
            all_referenced_buffs.extend(a["passive_buff_keys"])
    for ce in compiled_custom_elements:
        all_referenced_buffs.extend(ce.get("char_break_buffs") or [])
        all_referenced_buffs.extend(ce.get("enemy_break_buffs") or [])
    all_sub_buffs: list[dict[str, Any]] = list(compiled_buffs)
    all_custom_buff_key_set = set(seen_buff_keys)
    sub_scripts = [script_source or ""]
    for tok_or_tr in compiled_traps + compiled_tokens:
        all_referenced_buffs.extend(tok_or_tr.get("on_born_buff_keys") or [])
        for a in tok_or_tr.get("auras") or []:
            all_referenced_buffs.extend(a.get("buff_keys") or [])
            all_referenced_buffs.extend(a.get("passive_buff_keys") or [])
        if tok_or_tr.get("skill"):
            tsk = tok_or_tr["skill"]
            for k in ("buff_keys", "passive_buff_keys", "during_buff_keys", "after_buff_keys", "discard_buff_keys"):
                all_referenced_buffs.extend(tsk.get(k) or [])
            if tsk.get("replacement_attack"):
                all_referenced_buffs.extend(tsk["replacement_attack"].get("active_buff_keys") or [])
            for a in tsk.get("auras") or []:
                all_referenced_buffs.extend(a.get("buff_keys") or [])
                all_referenced_buffs.extend(a.get("passive_buff_keys") or [])
        for tb in tok_or_tr.get("custom_buffs") or []:
            all_sub_buffs.append(tb)
            all_custom_buff_key_set.add(str(tb["buff_key"]))
        if tok_or_tr.get("script"):
            sub_scripts.append(str(tok_or_tr["script"]))

    joined_scripts = "\n".join(sub_scripts)
    ab_extra_buffs = detect_official_buff_dependencies(
        compiled_buffs=all_sub_buffs,
        referenced_buff_keys=all_referenced_buffs,
        script_source=joined_scripts,
        script_ast=script_ast,
        declared_custom_buff_keys=all_custom_buff_key_set,
    )

    has_any_custom_skill = bool(compiled_skills) or any(
        bool(tok_or_tr.get("skill")) for tok_or_tr in compiled_traps + compiled_tokens
    )
    ab_extra_skills: list[str] = ["sktok_empty"] if has_any_custom_skill else []

    skill_icons_set: set[str] = {
        str(sk["icon_id"]).strip()
        for sk in compiled_skills
        if str(sk.get("icon_id") or "").strip()
    }
    for tok_or_tr in compiled_traps + compiled_tokens:
        tsk = tok_or_tr.get("skill")
        if isinstance(tsk, dict) and str(tsk.get("icon_id") or "").strip():
            skill_icons_set.add(str(tsk["icon_id"]).strip())

    bundled_enemy_ids = {str(en["id"]) for en in compiled_enemies if en.get("id")}
    extra_enemies_set: set[str] = {
        str(e).strip()
        for e in (spec.extra_enemies or [])
        if str(e).strip() and str(e).strip() not in bundled_enemy_ids
    }
    for m in _SCRIPT_SPAWN_ENEMY_RE.finditer(joined_scripts):
        if m.group(1) not in bundled_enemy_ids:
            extra_enemies_set.add(m.group(1))
    for en in compiled_enemies:
        ed = en.get("ab_dependencies") or {}
        if ed.get("base_enemy"):
            extra_enemies_set.add(str(ed["base_enemy"]))
        for se in ed.get("summon_enemies") or []:
            if str(se).strip() and str(se).strip() not in bundled_enemy_ids:
                extra_enemies_set.add(str(se).strip())
        for pk in ed.get("extra_projectiles") or []:
            if str(pk).strip():
                ab_extra_projectiles.append(str(pk).strip())
        for bfk in ed.get("extra_buffs") or []:
            if str(bfk).strip() and str(bfk).strip() not in ab_extra_buffs:
                ab_extra_buffs.append(str(bfk).strip())

    ab_extra_skins_set: set[str] = set()
    if spec.chassis.skin_id:
        sk_id = str(spec.chassis.skin_id).strip()
        if sk_id.startswith("enemy_"):
            errors.append(
                f"chassis.skin_id='{sk_id}' is not allowed: runtime enemy-skin borrowing is not supported. "
                "Use chassis.external_spine with packaged raw Spine 3.8 files (or run tools/export_vanilla_assets.py for test assets)."
            )
        elif sk_id:
            ab_extra_skins_set.add(sk_id)
    for tok_or_tr in compiled_traps + compiled_tokens:
        if tok_or_tr.get("skin_id"):
            tsk_id = str(tok_or_tr["skin_id"]).strip()
            if tsk_id.startswith("enemy_"):
                errors.append(
                    f"token '{tok_or_tr['id']}' skin_id='{tsk_id}' is not allowed: runtime enemy-skin borrowing is not supported. "
                    "Use external_spine with packaged raw Spine 3.8 files."
                )
            elif tsk_id:
                ab_extra_skins_set.add(tsk_id)
    op_ext_spine = serialize_external_spine(
        spec.chassis.external_spine, "chassis", errors, ARK_BATTLE_ROOT / "custom_units"
    )

    compiled_custom_effects = [ce.model_dump() for ce in (spec.custom_effects or [])]
    synthetic_effect_keys = {str(ce["effect_key"]).strip() for ce in compiled_custom_effects if ce.get("effect_key")}

    extra_effects_set: set[str] = {str(ef).strip() for ef in (spec.extra_effects or []) if str(ef).strip()}
    for ce in compiled_custom_effects:
        src_ef = str(ce.get("source_effect_key") or "").strip()
        if src_ef:
            extra_effects_set.add(src_ef)
    for en in compiled_enemies:
        for ef in (en.get("ab_dependencies") or {}).get("extra_effects") or []:
            if str(ef).strip():
                extra_effects_set.add(str(ef).strip())
    for cb in all_sub_buffs:
        for ek_field in ("effect_key", "override_effect_key"):
            ev_s = str(cb.get(ek_field) or "").strip()
            if ev_s:
                extra_effects_set.add(ev_s)
    for au in compiled_auras:
        for ef in au.get("effects") or []:
            if str(ef).strip():
                extra_effects_set.add(str(ef).strip())
    for sk in compiled_skills:
        for ef in sk.get("begin_effects") or []:
            if str(ef).strip():
                extra_effects_set.add(str(ef).strip())
        for au in sk.get("auras") or []:
            for ef in au.get("effects") or []:
                if str(ef).strip():
                    extra_effects_set.add(str(ef).strip())
    for tok_or_tr in compiled_traps + compiled_tokens:
        for au in tok_or_tr.get("auras") or []:
            for ef in au.get("effects") or []:
                if str(ef).strip():
                    extra_effects_set.add(str(ef).strip())
        tsk = tok_or_tr.get("skill")
        if isinstance(tsk, dict):
            for ef in tsk.get("begin_effects") or []:
                if str(ef).strip():
                    extra_effects_set.add(str(ef).strip())
            for au in tsk.get("auras") or []:
                for ef in au.get("effects") or []:
                    if str(ef).strip():
                        extra_effects_set.add(str(ef).strip())

    extra_effects_set -= synthetic_effect_keys

    extra_tokens_set: set[str] = set(spec.extra_tokens)
    for tok_or_tr in compiled_traps + compiled_tokens:
        bt = str(tok_or_tr.get("base_token") or "").strip()
        if bt:
            extra_tokens_set.add(bt)
        tskin = str(tok_or_tr.get("skin_id") or "").strip()
        if tskin.startswith(("token_", "trap_")):
            extra_tokens_set.add(tskin)

    op_on_born_buff_keys: list[str] = []
    for bk in auto_on_born_buff_keys + [bk for t in compiled_talents for bk in t["buff_keys"]]:
        if bk and bk not in op_on_born_buff_keys:
            op_on_born_buff_keys.append(bk)

    runtime_bundle = {
        "schema": "ark-custom-operator-runtime-v2",
        "id": spec.id,
        "name": spec.name,
        "description": spec.description,
        "trait_description": spec.trait_description,
        "rarity": spec.rarity,
        "chassis": {
            "base_operator": base_op,
            "skin_id": spec.chassis.skin_id,
            "avatar_file": spec.chassis.avatar_file,
            "portrait_file": spec.chassis.portrait_file,
            "external_spine": op_ext_spine,
            "skin_animations": [
                {
                    "anim_key": a.anim_key,
                    "anim_name": a.anim_name,
                    "loop": bool(a.loop),
                    "speed": float(a.speed),
                    "ignore_missing": bool(a.ignore_missing),
                }
                for a in (spec.chassis.skin_animations or [])
            ],
            "skin_mix_settings": [
                {
                    "source_anim_name": m.source_anim_name,
                    "target_anim_name": m.target_anim_name,
                    "mix_anim_name": m.mix_anim_name,
                    "illegal_source_anim_name": m.illegal_source_anim_name,
                    "illegal_target_anim_name": m.illegal_target_anim_name,
                    "accept_all_source": bool(m.accept_all_source),
                }
                for m in (spec.chassis.skin_mix_settings or [])
            ],
            "profession": spec.chassis.profession,
            "sub_profession_id": spec.chassis.sub_profession_id,
            "position": spec.chassis.position,
            "occupy_deploy_cnt": bool(spec.chassis.occupy_deploy_cnt),
            "need_specify_direction": bool(spec.chassis.need_specify_direction),
            "exclude_occupied_by_walk_enemy": bool(spec.chassis.exclude_occupied_by_walk_enemy),
            "withdraw_cost_recover_ratio": float(spec.chassis.withdraw_cost_recover_ratio),
            "max_withdraw_cost_ratio_of_raw_cost": float(spec.chassis.max_withdraw_cost_ratio_of_raw_cost),
            "motion_mode": spec.chassis.motion_mode,
            "block_mode": spec.chassis.block_mode,
        },
        "stats": {
            "max_hp": spec.stats.max_hp,
            "atk": spec.stats.atk,
            "def": spec.stats.def_,
            "magic_resistance": spec.stats.magic_resistance,
            "cost": spec.stats.cost,
            "block_cnt": spec.stats.block_cnt,
            "base_attack_time": spec.stats.base_attack_time,
            "attack_speed": spec.stats.attack_speed,
            "respawn_time": spec.stats.respawn_time,
            "taunt_level": spec.stats.taunt_level,
            "hp_recovery_per_sec": spec.stats.hp_recovery_per_sec,
            "sp_recovery_per_sec": spec.stats.sp_recovery_per_sec,
            "max_deploy_count": spec.stats.max_deploy_count,
            "stun_immune": bool(spec.stats.stun_immune),
            "silence_immune": bool(spec.stats.silence_immune),
            "sleep_immune": bool(spec.stats.sleep_immune),
            "frozen_immune": bool(spec.stats.frozen_immune),
            "levitate_immune": bool(spec.stats.levitate_immune),
            "immunes": spec.stats.immunes,
        },
        "base_range_id": base_range_id,
        "token_key": spec.token_key,
        "base_attack": compiled_base_attack,
        "custom_ranges": custom_ranges,
        "custom_elements": compiled_custom_elements,
        "custom_effects": compiled_custom_effects,
        "custom_buffs": compiled_buffs,
        "auras": compiled_auras,
        "projectile_auras": [pa.model_dump() for pa in (spec.projectile_auras or [])],
        "talents": compiled_talents,
        "on_born_buff_keys": op_on_born_buff_keys,
        "skills": compiled_skills,
        "traps": compiled_traps,
        "tokens": compiled_tokens,
        "enemies": compiled_enemies,
        "script": script_source or None,
        "script_file": spec.script_file,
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
            "base_operator": base_op,
            "extra_skills": ab_extra_skills,
            "extra_enemies": sorted(extra_enemies_set),
            "extra_skill_icons": sorted(skill_icons_set),
            "extra_skins": sorted(ab_extra_skins_set),
            "extra_buffs": ab_extra_buffs,
            "extra_tokens": sorted(extra_tokens_set),
            "extra_projectiles": sorted(set(ab_extra_projectiles)),
            "extra_effects": sorted(extra_effects_set),
        },
        "acceptance_criteria": [c.model_dump() for c in spec.acceptance_criteria],
    }

    result: dict[str, Any] = {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "runtime_bundle": runtime_bundle,
        "compiled_dag": {"nodes": dag_nodes, "edges": dag_edges},
    }
    if script_ast is not None:
        result["script_ast"] = script_ast
    if script_typecheck is not None:
        result["script_typecheck"] = script_typecheck
    return result


_compile_attack_profile = compile_attack_profile
_compile_aura = compile_aura
_serialize_external_spine = serialize_external_spine

__all__ = [
    "_compile_attack_profile",
    "_compile_aura",
    "_serialize_external_spine",
    "compile_attack_profile",
    "compile_aura",
    "compile_skill",
    "compile_token_or_trap",
    "serialize_external_spine",
    "validate_and_compile_unit",
]
