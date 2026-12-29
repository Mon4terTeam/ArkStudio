"""Headless 30Hz Combat Trial Bench for Custom Enemies."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from arkbattle.custom_ops.enemy_compiler import validate_and_compile_enemy
from arkbattle.custom_ops.enemy_store import load_enemy_spec
from arkbattle.custom_ops.trial import TEST_ARENA_LEVEL, _eval_criterion
from arkbattle.session import BattleSession

ENEMY_TRIAL_SCENARIOS = (
    "boss_combat",
    "custom_level",
    "determinism",
)


def _summarize_enemy_trace(events: list[dict[str, Any]], enemy_id: str) -> dict[str, Any]:
    dmg_dealt: dict[str, float] = {}
    dmg_taken: dict[str, float] = {}
    ep_dealt: dict[str, float] = {}
    buffs_gained: dict[str, int] = {}
    for ev in events:
        k = ev.get("kind")
        src = ev.get("source") or {}
        tgt = ev.get("target") or {}
        own = ev.get("owner") or {}
        if k == "damage" and not ev.get("is_cancelled"):
            dt = str(ev.get("damage_type") or "UNKNOWN")
            val = float(ev.get("value") or 0.0)
            if src.get("id") == enemy_id:
                dmg_dealt[dt] = round(dmg_dealt.get(dt, 0.0) + val, 2)
            if tgt.get("id") == enemy_id:
                dmg_taken[dt] = round(dmg_taken.get(dt, 0.0) + val, 2)
        elif k in ("ep_damage", "element_damage") and src.get("id") == enemy_id and not ev.get("is_cancelled"):
            el = str(ev.get("element_type") or "UNKNOWN")
            ep_dealt[el] = round(ep_dealt.get(el, 0.0) + float(ev.get("value") or 0.0), 2)
        elif k == "buff_start" and own.get("id") == enemy_id:
            bk = str(ev.get("key") or "")
            buffs_gained[bk] = buffs_gained.get(bk, 0) + 1
    return {
        "damage_dealt_by_type": dmg_dealt,
        "damage_dealt_total": round(sum(dmg_dealt.values()), 2),
        "damage_taken_by_type": dmg_taken,
        "damage_taken_total": round(sum(dmg_taken.values()), 2),
        "ep_dealt_by_element": ep_dealt,
        "buffs_gained": buffs_gained,
    }


def _run_single_enemy_trial(
    rb: dict[str, Any],
    *,
    scenario: str,
    worker_slot: str,
    seed: int,
    mode: str,
    level_path: str | Path | dict[str, Any] | None,
    operators: list[str] | None,
    duration_frames: int,
    route_index: int,
) -> dict[str, Any]:
    eid = rb["id"]
    lvl = level_path if (scenario == "custom_level" and level_path is not None) else TEST_ARENA_LEVEL
    squad = list(operators) if operators is not None else ["char_4187_graceb", "char_103_angel", "char_136_hsguma"]

    with BattleSession.start(
        custom_level=lvl,
        operators=squad,
        custom_enemies=[rb],
        seed=seed,
        headless=True,
        pause_on_start=True,
        trace=True,
        worker_slot=worker_slot,
    ) as s:
        s.set_cost(99)
        if scenario == "boss_combat":
            if "char_4187_graceb" in squad:
                s.deploy("char_4187_graceb", 3, 8, "right", commit=True)
            if "char_103_angel" in squad:
                s.deploy("char_103_angel", 2, 7, "right", commit=True)
            s.step(frames=5, mode=mode, include_trace=False)
            if "char_4187_graceb" in squad:
                s.set_god_mode("char_4187_graceb", True)
            if "char_103_angel" in squad:
                s.set_god_mode("char_103_angel", True)

        boss = s.spawn_enemy(eid, route_index=route_index, level=0)
        buid = boss["uid"]
        s.step(frames=5, mode=mode, include_trace=False)

        det_init = s.unit_detail(buid)
        attrs_init = det_init.get("attributes") or {}
        obs: dict[str, Any] = {
            "initial_stats": {
                "id": det_init.get("id"),
                "hp": det_init.get("hp"),
                "max_hp": attrs_init.get("max_hp"),
                "atk": attrs_init.get("atk"),
                "def": attrs_init.get("def"),
                "magic_resistance": attrs_init.get("magic_resistance"),
                "move_speed": attrs_init.get("move_speed"),
                "base_attack_time": attrs_init.get("base_attack_time"),
                "buffs": [b.get("key") for b in (det_init.get("buffs") or [])],
            }
        }
        s.trace_clear()

        s.step(frames=max(30, int(duration_frames)), mode=mode, include_trace=False)
        try:
            det_end = s.unit_detail(buid)
            obs["end_state"] = {
                "alive": True,
                "hp": det_end.get("hp"),
                "es": det_end.get("es"),
                "buffs": [b.get("key") for b in (det_end.get("buffs") or [])],
            }
        except Exception:
            obs["end_state"] = {"alive": False}

        snap = s.custom_enemies_snapshot()
        trace_ev = s.trace_read(after_seq=0, limit=4000).get("events") or []
        combat_metrics = _summarize_enemy_trace(trace_ev, eid)

    ent_snap = next(iter((snap.get("instances") or {}).values()), {})
    cov = ent_snap.get("coverage") or {}
    errs = snap.get("errors") or []

    flat = {
        "obs": obs,
        "combat_metrics": combat_metrics,
        "coverage": cov,
        "blueprint_coverage": cov,
        "runtime_errors_count": len(errs),
    }
    acc = [_eval_criterion(c, flat) for c in (rb.get("acceptance_criteria") or [])]
    return {
        "ok": len(errs) == 0,
        "load_ok": len((snap.get("load_report") or {}).get("injected_enemies") or []) > 0 and len(errs) == 0,
        "enemy_id": eid,
        "scenario": scenario,
        "seed": seed,
        "mode": mode,
        "runtime_errors": errs,
        "load_report": snap.get("load_report"),
        "observations": obs,
        "combat_metrics": combat_metrics,
        "blueprint_coverage": cov,
        "acceptance_results": acc,
    }


def run_enemy_trial(
    enemy_id_or_spec: str | dict[str, Any],
    *,
    scenario: str = "boss_combat",
    worker_slot: str = "w1",
    seed: int = 20261219,
    mode: str = "fast",
    level_path: str | Path | dict[str, Any] | None = None,
    operators: list[str] | None = None,
    duration_frames: int = 450,
    route_index: int = 3,
) -> dict[str, Any]:
    """Run a deterministic 30Hz headless combat trial on a custom enemy.

    Generic reusable scenarios:
      - 'boss_combat': spawn enemy on TEST_ARENA_LEVEL vs melee blocker + ranged DPS, inspect stats, buffs, damage & lifecycle
      - 'custom_level': run enemy inside a user-supplied custom level (or TEST_ARENA_LEVEL fallback)
      - 'determinism': run boss_combat twice with identical seed and verify bit-identical combat metrics
    """
    if scenario not in ENEMY_TRIAL_SCENARIOS:
        raise ValueError(f"Unknown enemy trial scenario '{scenario}'; allowed: {list(ENEMY_TRIAL_SCENARIOS)}")

    spec = load_enemy_spec(enemy_id_or_spec) if isinstance(enemy_id_or_spec, str) else dict(enemy_id_or_spec)
    compiled = validate_and_compile_enemy(spec)
    if not compiled["ok"]:
        return {"ok": False, "load_ok": False, "errors": compiled["errors"], "warnings": compiled["warnings"]}

    rb = dict(compiled["runtime_bundle"])

    if scenario == "determinism":
        run_a = _run_single_enemy_trial(
            rb,
            scenario="boss_combat",
            worker_slot=worker_slot,
            seed=seed,
            mode=mode,
            level_path=level_path,
            operators=operators,
            duration_frames=duration_frames,
            route_index=route_index,
        )
        run_b = _run_single_enemy_trial(
            rb,
            scenario="boss_combat",
            worker_slot=worker_slot,
            seed=seed,
            mode=mode,
            level_path=level_path,
            operators=operators,
            duration_frames=duration_frames,
            route_index=route_index,
        )
        m_a = run_a.get("combat_metrics") or {}
        m_b = run_b.get("combat_metrics") or {}
        deterministic = (
            m_a.get("damage_dealt_by_type") == m_b.get("damage_dealt_by_type")
            and m_a.get("damage_taken_by_type") == m_b.get("damage_taken_by_type")
            and m_a.get("ep_dealt_by_element") == m_b.get("ep_dealt_by_element")
            and run_a.get("observations", {}).get("end_state") == run_b.get("observations", {}).get("end_state")
        )
        run_a["scenario"] = "determinism"
        run_a["deterministic"] = deterministic
        run_a["ok"] = bool(run_a["ok"] and run_b["ok"] and deterministic)
        run_a["observations"]["determinism_check"] = {
            "passed": deterministic,
            "run_a_damage_dealt": m_a.get("damage_dealt_total"),
            "run_b_damage_dealt": m_b.get("damage_dealt_total"),
        }
        return run_a

    return _run_single_enemy_trial(
        rb,
        scenario=scenario,
        worker_slot=worker_slot,
        seed=seed,
        mode=mode,
        level_path=level_path,
        operators=operators,
        duration_frames=duration_frames,
        route_index=route_index,
    )
