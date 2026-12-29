"""Headless 30Hz Combat Trial Bench & Acceptance Verifier for Custom Operators."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from arkbattle.custom_ops.compiler import validate_and_compile_unit
from arkbattle.custom_ops.store import load_unit_spec
from arkbattle.session import BattleSession

ROOT = Path(__file__).resolve().parents[3]
TEST_ARENA_LEVEL = ROOT / "data/test_arena_level.json"

UNIT_TRIAL_SCENARIOS = (
    "basic_combat",
    "skill_cycle",
    "multi_target",
    "elemental_test",
    "determinism",
    "custom",
)


def _eval_criterion(crit: dict[str, Any], metrics: dict[str, Any]) -> dict[str, Any]:
    """Evaluate a single declarative AcceptanceCriterion against flat/dotted metrics."""
    metric = crit.get("metric")
    op = crit.get("op")
    expected = crit.get("expected")
    desc = crit.get("description", "")
    if not metric or not op:
        return {"description": desc, "passed": None, "note": "informational (no metric/op)"}

    cur: Any = metrics
    for part in str(metric).split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return {
                "description": desc,
                "metric": metric,
                "op": op,
                "expected": expected,
                "actual": None,
                "passed": False,
                "note": f"metric '{metric}' not found",
            }
    actual = cur
    passed = False
    try:
        if op == "==":
            passed = actual == expected or (
                isinstance(actual, (int, float))
                and isinstance(expected, (int, float))
                and math.isclose(actual, expected, rel_tol=1e-3, abs_tol=1e-2)
            )
        elif op == "!=":
            passed = actual != expected
        elif op == ">":
            passed = actual > expected
        elif op == ">=":
            passed = actual >= expected
        elif op == "<":
            passed = actual < expected
        elif op == "<=":
            passed = actual <= expected
        elif op == "contains":
            passed = expected in actual
    except Exception as exc:
        return {"description": desc, "metric": metric, "actual": actual, "expected": expected, "passed": False, "note": str(exc)}
    return {
        "description": desc,
        "metric": metric,
        "op": op,
        "expected": expected,
        "actual": actual,
        "passed": bool(passed),
    }


def _extract_attr_summary(detail: dict[str, Any], breakdown: dict[str, Any] | None = None) -> dict[str, Any]:
    a = detail.get("attributes") or {}
    sk = detail.get("skill") or {}
    out = {
        "max_hp": a.get("max_hp"),
        "hp": detail.get("hp"),
        "es": detail.get("es"),
        "max_es": detail.get("max_es"),
        "atk": a.get("atk"),
        "def": a.get("def"),
        "magic_resistance": a.get("magic_resistance"),
        "cost": a.get("cost"),
        "block_cnt": a.get("block_cnt"),
        "base_attack_time": a.get("base_attack_time"),
        "attack_speed": a.get("attack_speed"),
        "sp": sk.get("sp"),
        "max_sp": sk.get("sp_cost"),
        "skill_affecting": sk.get("is_affecting"),
        "buffs": [
            {"key": b.get("key"), "stack_cnt": b.get("stack_cnt"), "remaining_time": b.get("remaining_time")}
            for b in (detail.get("buffs") or [])
        ],
    }
    if breakdown:
        attrs_b = breakdown.get("attributes") or {}
        out["atk_breakdown"] = attrs_b.get("atk") or attrs_b.get("ATK")
    return out


def _render_range_ascii(tiles: list[dict[str, int]], origin: tuple[int, int]) -> str:
    if not tiles:
        return "(empty)"
    coords = {(t["row"], t["col"]) for t in tiles}
    coords.add(origin)
    r_min = min(r for r, _ in coords)
    r_max = max(r for r, _ in coords)
    c_min = min(c for _, c in coords)
    c_max = max(c for _, c in coords)
    lines = []
    for r in range(r_min, r_max + 1):
        row_s = []
        for c in range(c_min, c_max + 1):
            if (r, c) == origin:
                row_s.append("O" if (r, c) in {(t["row"], t["col"]) for t in tiles} else "@")
            elif (r, c) in coords:
                row_s.append("#")
            else:
                row_s.append(".")
        lines.append(" ".join(row_s))
    return "\n".join(lines)


def _summarize_trace_events(events: list[dict[str, Any]], unit_id: str) -> dict[str, Any]:
    dmg_dealt_by_type: dict[str, float] = {}
    dmg_dealt_hits_by_type: dict[str, int] = {}
    dmg_taken_hits = 0
    dodges_by_type: dict[str, int] = {}
    heals_received = 0.0
    heals_dealt = 0.0
    ep_dealt_by_elem: dict[str, float] = {}
    ep_breaks: list[dict[str, Any]] = []
    buffs_applied_to_enemies: dict[str, int] = {}
    skill_events: list[dict[str, Any]] = []
    sample_events: list[dict[str, Any]] = []

    for ev in events:
        k = ev.get("kind")
        src = ev.get("source") or {}
        tgt = ev.get("target") or {}
        own = ev.get("owner") or {}
        src_is_op = src.get("id") == unit_id
        tgt_is_op = tgt.get("id") == unit_id
        own_is_op = own.get("id") == unit_id

        if k == "damage" or (k == "skipped" and ev.get("pre_delta_type") == "MINUS"):
            dt = ev.get("damage_type") or "UNKNOWN"
            cancelled = bool(ev.get("is_cancelled"))
            val = float(ev.get("value") or 0.0)
            if src_is_op and not tgt_is_op and not cancelled:
                dmg_dealt_by_type[dt] = round(dmg_dealt_by_type.get(dt, 0.0) + val, 2)
                dmg_dealt_hits_by_type[dt] = dmg_dealt_hits_by_type.get(dt, 0) + 1
                if len(sample_events) < 35:
                    sample_events.append({
                        "f": ev.get("frame"),
                        "kind": "op_dmg",
                        "dt": dt,
                        "val": round(val, 1),
                        "atk_type": ev.get("attack_type"),
                        "tgt": tgt.get("id"),
                    })
            elif tgt_is_op and not cancelled:
                dmg_taken_hits += 1
        elif k == "cancelled" and tgt_is_op:
            cr = ev.get("cancel_reason")
            dt = ev.get("damage_type") or "UNKNOWN"
            if cr == "MISS":
                dodges_by_type[dt] = dodges_by_type.get(dt, 0) + 1
                if len(sample_events) < 35:
                    sample_events.append({"f": ev.get("frame"), "kind": "op_dodge", "dt": dt, "src": src.get("id")})
        elif k == "heal" and not ev.get("is_cancelled"):
            val = float(ev.get("value") or 0.0)
            if tgt_is_op:
                heals_received += val
            if src_is_op:
                heals_dealt += val
        elif k in ("ep_damage", "element_damage") and src_is_op and not tgt_is_op and not ev.get("is_cancelled"):
            el = ev.get("element_type") or "UNKNOWN"
            ep_dealt_by_elem[el] = round(ep_dealt_by_elem.get(el, 0.0) + float(ev.get("value") or 0.0), 2)
        elif k == "ep_break":
            ep_breaks.append({"f": ev.get("frame"), "target": tgt.get("id"), "element": ev.get("element_type")})
        elif k == "buff_start" and src_is_op and not own_is_op:
            bk = ev.get("key") or ""
            buffs_applied_to_enemies[bk] = buffs_applied_to_enemies.get(bk, 0) + 1
        elif k in ("skill_start", "skill_end") and own_is_op:
            skill_events.append({"f": ev.get("frame"), "kind": k, "skill_id": ev.get("skill_id"), "sp": ev.get("sp")})

    return {
        "damage_dealt_by_type": dmg_dealt_by_type,
        "damage_dealt_hits_by_type": dmg_dealt_hits_by_type,
        "damage_dealt_total": round(sum(dmg_dealt_by_type.values()), 2),
        "damage_taken_hits": dmg_taken_hits,
        "dodges_by_type": dodges_by_type,
        "heals_received_total": round(heals_received, 2),
        "heals_dealt_total": round(heals_dealt, 2),
        "ep_dealt_by_element": ep_dealt_by_elem,
        "ep_breaks": ep_breaks,
        "buffs_applied_to_enemies": buffs_applied_to_enemies,
        "skill_events": skill_events,
        "sample_events": sample_events,
    }


def _selected_skill(rb: dict[str, Any]) -> dict[str, Any] | None:
    skills = rb.get("skills") or []
    if not skills:
        return None
    chosen_slot = rb.get("_skill_slot")
    if chosen_slot is not None:
        for cand in skills:
            if cand.get("slot") == chosen_slot:
                return cand
    return skills[0]


def _run_single_unit_trial(
    rb: dict[str, Any],
    *,
    scenario: str,
    worker_slot: str,
    seed: int,
    mode: str,
    custom_enemies: list[dict[str, Any]] | None,
    duration_frames: int,
) -> dict[str, Any]:
    unit_id = rb["id"]
    pos_type = (rb.get("chassis") or {}).get("position") or "MELEE"
    deploy_rc = (2, 7) if pos_type == "RANGED" else (3, 8)
    deploy_dir = "right"
    ab_deps = rb.get("ab_dependencies") or {}

    if scenario == "multi_target":
        extra_enemies = ["enemy_1006_shield", "enemy_1007_slime", "enemy_1011_wizard", "enemy_1005_yokai"]
    elif scenario == "elemental_test":
        extra_enemies = ["enemy_1006_shield", "enemy_1011_wizard"]
    elif scenario == "custom" and custom_enemies:
        extra_enemies = sorted({str(e["enemy_id"]) for e in custom_enemies if e.get("enemy_id")})
    else:
        extra_enemies = ["enemy_1006_shield", "enemy_1007_slime"]
    for eid in ab_deps.get("extra_enemies") or []:
        if eid and eid not in extra_enemies:
            extra_enemies.append(eid)
    extra_skills = list(ab_deps.get("extra_skills") or []) or None

    with BattleSession.start(
        custom_level=TEST_ARENA_LEVEL,
        operators=[],
        custom_operators=[rb],
        extra_enemies=extra_enemies,
        extra_skills=extra_skills,
        seed=seed,
        headless=True,
        pause_on_start=True,
        trace=True,
        worker_slot=worker_slot,
    ) as s:
        s.set_cost(99)
        s.deploy(unit_id, deploy_rc[0], deploy_rc[1], deploy_dir, commit=True)
        s.step(frames=5, mode=mode, include_trace=False)

        det_idle = s.unit_detail(unit_id)
        bd_idle = s.attr_breakdown(unit_id)
        stats_idle = _extract_attr_summary(det_idle, bd_idle)
        rng = s.unit_range(unit_id)
        range_ascii = _render_range_ascii(rng.get("tiles") or [], deploy_rc)

        s.trace_clear()
        stats_skill: dict[str, Any] | None = None
        range_ascii_skill: str | None = None
        extra_observations: dict[str, Any] = {}

        if scenario == "basic_combat":
            dummy = s.spawn_enemy("enemy_1006_shield", route_index=3, level=0)
            s.step(frames=3, mode=mode, include_trace=False)
            s.set_god_mode(dummy["uid"], True)
            s.set_god_mode(unit_id, True)
            s.step(frames=150, mode=mode, include_trace=False)
            sk = _selected_skill(rb)
            if sk is not None:
                if sk.get("skill_type") != "PASSIVE" and sk.get("skill_class") != "PassiveSkill":
                    s.set_sp(unit_id, 999)
                    s.step(frames=2, mode=mode, include_trace=False)
                    if sk.get("skill_type") == "MANUAL":
                        s.skill(unit_id, commit=True)
                    s.step(frames=15, mode=mode, include_trace=False)
                stats_skill = _extract_attr_summary(s.unit_detail(unit_id), s.attr_breakdown(unit_id))
                rng_sk = s.unit_range(unit_id, with_ascii=False)
                range_ascii_skill = _render_range_ascii(rng_sk.get("tiles") or [], deploy_rc)
            s.step(frames=max(60, duration_frames - 170), mode=mode, include_trace=False)

        elif scenario == "skill_cycle":
            dummy = s.spawn_enemy("enemy_1006_shield", route_index=3, level=0)
            s.step(frames=3, mode=mode, include_trace=False)
            s.set_god_mode(dummy["uid"], True)
            s.set_god_mode(unit_id, True)
            s.step(frames=90, mode=mode, include_trace=False)
            samples: list[dict[str, Any]] = []
            sk = _selected_skill(rb)
            if sk is not None:
                if sk.get("skill_type") != "PASSIVE" and sk.get("skill_class") != "PassiveSkill":
                    s.set_sp(unit_id, 999)
                    s.step(frames=2, mode=mode, include_trace=False)
                    if sk.get("skill_type") == "MANUAL":
                        s.skill(unit_id, commit=True)
                    s.step(frames=10, mode=mode, include_trace=False)
                stats_skill = _extract_attr_summary(s.unit_detail(unit_id), s.attr_breakdown(unit_id))
                rng_sk = s.unit_range(unit_id, with_ascii=False)
                range_ascii_skill = _render_range_ascii(rng_sk.get("tiles") or [], deploy_rc)
            step_chunk = 30
            steps = max(1, (duration_frames - 105) // step_chunk)
            for _ in range(steps):
                s.step(frames=step_chunk, mode=mode, include_trace=False)
                det = s.unit_detail(unit_id)
                sk_st = det.get("skill") or {}
                samples.append({
                    "frame": int(s.state().get("frame") or 0),
                    "sp": sk_st.get("sp"),
                    "affecting": sk_st.get("is_affecting"),
                    "buff_keys": [b.get("key") for b in (det.get("buffs") or [])],
                })
            extra_observations["skill_cycle_samples"] = samples

        elif scenario == "multi_target":
            s.set_god_mode(unit_id, True)
            spawned_uids = []
            for eid in ("enemy_1006_shield", "enemy_1007_slime", "enemy_1011_wizard", "enemy_1005_yokai"):
                en = s.spawn_enemy(eid, route_index=3, level=0)
                spawned_uids.append(en["uid"])
                s.step(frames=8, mode=mode, include_trace=False)
                s.set_god_mode(en["uid"], True)
            s.step(frames=120, mode=mode, include_trace=False)
            sk = _selected_skill(rb)
            if sk is not None:
                if sk.get("skill_type") != "PASSIVE" and sk.get("skill_class") != "PassiveSkill":
                    s.set_sp(unit_id, 999)
                    s.step(frames=2, mode=mode, include_trace=False)
                    if sk.get("skill_type") == "MANUAL":
                        s.skill(unit_id, commit=True)
                    s.step(frames=10, mode=mode, include_trace=False)
                stats_skill = _extract_attr_summary(s.unit_detail(unit_id), s.attr_breakdown(unit_id))
                rng_sk = s.unit_range(unit_id, with_ascii=False)
                range_ascii_skill = _render_range_ascii(rng_sk.get("tiles") or [], deploy_rc)
            s.step(frames=max(90, duration_frames - 165), mode=mode, include_trace=False)
            extra_observations["spawned_enemy_count"] = len(spawned_uids)

        elif scenario == "elemental_test":
            s.set_god_mode(unit_id, True)
            dummy = s.spawn_enemy("enemy_1006_shield", route_index=3, level=0)
            s.step(frames=3, mode=mode, include_trace=False)
            s.set_god_mode(dummy["uid"], True)
            s.step(frames=90, mode=mode, include_trace=False)
            sk = _selected_skill(rb)
            if sk is not None:
                if sk.get("skill_type") != "PASSIVE" and sk.get("skill_class") != "PassiveSkill":
                    s.set_sp(unit_id, 999)
                    s.step(frames=2, mode=mode, include_trace=False)
                    if sk.get("skill_type") == "MANUAL":
                        s.skill(unit_id, commit=True)
                    s.step(frames=10, mode=mode, include_trace=False)
                stats_skill = _extract_attr_summary(s.unit_detail(unit_id), s.attr_breakdown(unit_id))
            s.step(frames=max(180, duration_frames - 105), mode=mode, include_trace=False)
            extra_observations["dummy_detail_end"] = s.unit_detail(dummy["uid"])

        elif scenario == "custom":
            s.set_god_mode(unit_id, True)
            cur_f = 0
            for item in sorted(custom_enemies or [], key=lambda x: int(x.get("frame", 0))):
                target_f = int(item.get("frame", 0))
                if target_f > cur_f:
                    s.step(frames=target_f - cur_f, mode=mode, include_trace=False)
                    cur_f = target_f
                en = s.spawn_enemy(
                    item["enemy_id"],
                    route_index=int(item.get("route_index", 3)),
                    level=int(item.get("level", 0)),
                )
                if item.get("god_mode"):
                    s.step(frames=2, mode=mode, include_trace=False)
                    cur_f += 2
                    s.set_god_mode(en["uid"], True)
            if duration_frames > cur_f:
                s.step(frames=duration_frames - cur_f, mode=mode, include_trace=False)
            stats_skill = _extract_attr_summary(s.unit_detail(unit_id), s.attr_breakdown(unit_id))

        else:
            raise ValueError(f"Unknown unit trial scenario '{scenario}'; allowed: {list(UNIT_TRIAL_SCENARIOS)}")

        snap = s.custom_ops_snapshot()
        trace_ev = s.trace_read(after_seq=0, limit=4000).get("events") or []
        trace_sum = _summarize_trace_events(trace_ev, unit_id)

    ent_snap = next(iter((snap.get("entities") or {}).values()), {})
    cov = ent_snap.get("coverage") or {}
    runtime_errors = snap.get("errors") or []

    flat_metrics = {
        "stats_idle": stats_idle,
        "stats_skill": stats_skill or {},
        "coverage": cov,
        "blueprint_coverage": cov,
        "combat": trace_sum,
        "combat_metrics": trace_sum,
        "extra": extra_observations,
        "runtime_errors_count": len(runtime_errors),
    }
    acceptance = [_eval_criterion(c, flat_metrics) for c in (rb.get("acceptance_criteria") or [])]

    lr = snap.get("load_report") or {}
    loaded_ops = (lr.get("patched_operators") or []) or (lr.get("injected_operators") or [])
    return {
        "ok": len(runtime_errors) == 0,
        "load_ok": len(loaded_ops) > 0 and len(runtime_errors) == 0,
        "unit_id": unit_id,
        "scenario": scenario,
        "seed": seed,
        "mode": mode,
        "runtime_errors": runtime_errors,
        "load_report": snap.get("load_report"),
        "stats_idle": stats_idle,
        "stats_skill": stats_skill,
        "range_ascii_base": range_ascii,
        "range_ascii_skill": range_ascii_skill,
        "blueprint_coverage": cov,
        "combat_metrics": trace_sum,
        "extra_observations": extra_observations,
        "acceptance_results": acceptance,
    }


def run_unit_trial(
    unit_id_or_spec: str | dict[str, Any],
    *,
    scenario: str = "basic_combat",
    worker_slot: str = "w1",
    seed: int = 20261219,
    skill_slot: int | None = None,
    mode: str = "fast",
    custom_enemies: list[dict[str, Any]] | None = None,
    duration_frames: int = 600,
) -> dict[str, Any]:
    """Run a deterministic 30Hz headless combat trial for a custom operator.

    Generic reusable scenarios:
      - 'basic_combat': verify load, idle stats, base/skill range ASCII, normal attack & skill combat against dummy
      - 'skill_cycle': sample SP gain, skill activation, active buffs, and skill end over duration_frames
      - 'multi_target': spawn melee, ranged, and flying enemies to verify targeting, block, AoE, and auras
      - 'elemental_test': verify vanilla or custom elemental injury buildup and break recovery
      - 'determinism': run basic_combat twice with identical seed and assert bit-identical combat metrics
      - 'custom': spawn user-provided `custom_enemies` list `[{frame, enemy_id, route_index, god_mode, level}]`
    """
    if isinstance(unit_id_or_spec, str):
        spec = load_unit_spec(unit_id_or_spec)
    else:
        spec = dict(unit_id_or_spec)

    compiled = validate_and_compile_unit(spec)
    if not compiled["ok"]:
        return {"ok": False, "load_ok": False, "errors": compiled["errors"], "warnings": compiled["warnings"]}

    rb = dict(compiled["runtime_bundle"])
    if skill_slot is not None:
        rb["_skill_slot"] = int(skill_slot)

    if scenario == "determinism":
        run_a = _run_single_unit_trial(
            rb,
            scenario="basic_combat",
            worker_slot=worker_slot,
            seed=seed,
            mode=mode,
            custom_enemies=custom_enemies,
            duration_frames=duration_frames,
        )
        run_b = _run_single_unit_trial(
            rb,
            scenario="basic_combat",
            worker_slot=worker_slot,
            seed=seed,
            mode=mode,
            custom_enemies=custom_enemies,
            duration_frames=duration_frames,
        )
        m_a = run_a.get("combat_metrics") or {}
        m_b = run_b.get("combat_metrics") or {}
        deterministic = (
            m_a.get("damage_dealt_by_type") == m_b.get("damage_dealt_by_type")
            and m_a.get("damage_dealt_hits_by_type") == m_b.get("damage_dealt_hits_by_type")
            and m_a.get("ep_dealt_by_element") == m_b.get("ep_dealt_by_element")
            and m_a.get("heals_dealt_total") == m_b.get("heals_dealt_total")
            and m_a.get("skill_events") == m_b.get("skill_events")
        )
        run_a["scenario"] = "determinism"
        run_a["deterministic"] = deterministic
        run_a["ok"] = bool(run_a["ok"] and run_b["ok"] and deterministic)
        run_a["extra_observations"]["determinism_check"] = {
            "passed": deterministic,
            "run_a_damage": m_a.get("damage_dealt_total"),
            "run_b_damage": m_b.get("damage_dealt_total"),
        }
        return run_a

    return _run_single_unit_trial(
        rb,
        scenario=scenario,
        worker_slot=worker_slot,
        seed=seed,
        mode=mode,
        custom_enemies=custom_enemies,
        duration_frames=duration_frames,
    )
