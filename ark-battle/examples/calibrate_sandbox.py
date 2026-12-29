"""Comprehensive Ground-Truth Calibration Suite for ark-battle.

Validates EVERY upgraded subsystem of ark-battle strictly against 100% statically proven
Arknights 2.8.01 mechanics from our decompilation Wiki (ZERO unverified assumptions):
  A. Deck.Card.CheckBuildable per-card tile legality (melee vs ranged vs occupied vs summon token)
  B. Attributes.m_attributeModifiers 4-bucket formula (A/Dp/Dt/Fp/Ft/Clamp), MOVE_SPEED * 0.5, attackTime
  C. BattleFormula damage math: Physical 5% floor, Magical MR formula, True Damage (PURE), FetchHost summon attribution
  D. Defense & recovery pipelines: Mudrock shield BLOCKED (3) cancelled event + extra_data + HEAL_FREE,
     Penance m_es barrier absorption before HP, Perfumer passive HP regen (_UpdateHpRecovery bypassing HEAL_FREE)
  E. Elemental injury (TargetType.EP): Boss maxEp=2000 vs normal maxEp=1000, m_epArray countdown, EPController.OnElementBreak
  F. BasicSkill & CastSkillWithLimitTimes lifecycle + ammo counters + Buff metadata (5 abnormal masks, 4 FP[] arrays, effective_stack_cnt)
  G. Lab shortcuts: live spawn_enemy (SchedulerSnapshot struct), SetHpDirectly(0) non-lethal semantics vs kill() OnHpZero, god_mode tanking lethal Patriot hit
  H. High-risk realtime vs fast bit-for-bit determinism (Box2D push/pull + hole falldown + high-ASPD Spine + ammo skill + EP + passive regen)
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys
import time
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from arkbattle.session import BattleSession, summarize_enemy_timeline

CUSTOM_LEVEL = ROOT / "examples/custom_patriot_sandbox.json"


class CalibrationResult:
    def __init__(self) -> None:
        self.checks: list[tuple[str, bool, str]] = []

    def check(self, name: str, cond: bool, detail: str = "") -> None:
        self.checks.append((name, bool(cond), detail))
        tag = "PASS" if cond else "FAIL"
        print(f"  [{tag}] {name}" + (f" :: {detail}" if detail else ""))

    @property
    def failed(self) -> list[tuple[str, bool, str]]:
        return [c for c in self.checks if not c[1]]


def approx(a: float | None, b: float | None, tol: float = 1e-2) -> bool:
    if a is None or b is None:
        return False
    return abs(float(a) - float(b)) <= tol


def run_suite_1_ground_truth(cal: CalibrationResult) -> None:
    print("\n" + "=" * 76)
    print("SUITE 1: Static Ground-Truth Mechanics Calibration (Fast Headless Mode)")
    print("=" * 76)

    ops = [
        {"id": "能天使", "skill_index": 2},       # S3 过载模式 (low ATK vs Patriot 2100 DEF -> 5% floor)
        {"id": "凯尔希", "skill_index": 2},       # S3 指令：熔毁 (Mon3tr summon + True damage PURE)
        {"id": "假日威龙陈", "skill_index": 2},   # S3 假日风暴 (ammo CastSkillWithLimitTimes + BasicSkill attrs)
        {"id": "泥岩", "skill_index": 1},         # Times-block shield BLOCKED (3) + HEAL_FREE
        {"id": "斥罪", "skill_index": 2},         # Numerical BlockDamage shield (has_shield=True, shield_to_show=0.5*maxHp)
        {"id": "医生", "skill_index": 1},         # R6S Doc: Stim Pistol HEAL_CAN_GENERAL_SHIELD_FLAG (1024) -> real Entity.m_es barrier!
        {"id": "调香师", "skill_index": 1},       # Global passive HP regen (_UpdateHpRecovery)
        {"id": "塑心", "skill_index": 2},         # Necrosis DARK elemental injury + EP break
        {"id": "艾雅法拉", "skill_index": 1},     # Magical damage formula check
    ]

    with BattleSession.start(
        custom_level=CUSTOM_LEVEL,
        operators=ops,
        seed=20260401,
        headless=True,
        pause_on_start=True,
        trace=True,
        display=":95",
    ) as s:
        st0 = s.state()
        f0 = int(st0["frame"])
        print(f"Session ready at frame={f0}, cost={st0['cost']}")

        # --- A. Per-card Deck.Card.CheckBuildable ---
        print("\n--- [A] Per-Card Buildable Tiles (Deck.Card.CheckBuildable) ---")
        melee_tiles = s.buildable_tiles("泥岩")
        ranged_tiles = s.buildable_tiles("能天使")
        cal.check(
            "A1. Melee card buildable_tiles only MELEE/ALL",
            melee_tiles["count"] > 0 and all(t["buildable_type"] in ("MELEE", "ALL") for t in melee_tiles["tiles"]),
            f"count={melee_tiles['count']}, types={sorted({t['buildable_type'] for t in melee_tiles['tiles']})}",
        )
        cal.check(
            "A2. Ranged card buildable_tiles only RANGED/ALL",
            ranged_tiles["count"] > 0 and all(t["buildable_type"] in ("RANGED", "ALL") for t in ranged_tiles["tiles"]),
            f"count={ranged_tiles['count']}, types={sorted({t['buildable_type'] for t in ranged_tiles['tiles']})}",
        )
        melee_rc = {(t["row"], t["col"]) for t in melee_tiles["tiles"]}
        ranged_rc = {(t["row"], t["col"]) for t in ranged_tiles["tiles"]}
        cal.check(
            "A3. Melee & Ranged buildable sets disjoint on 1-7",
            len(melee_rc & ranged_rc) == 0 and (3, 6) in melee_rc and (4, 6) in ranged_rc,
            f"overlap={len(melee_rc & ranged_rc)}",
        )

        # Deploy Kal'tsit at (4, 6) facing down -> check occupied tile removed AND Mon3tr token card appears
        s.deploy("凯尔希", 4, 6, "down", commit=True)
        s.step(frames=5, mode="fast", include_trace=False)
        ranged_after = s.buildable_tiles("能天使")
        ranged_after_rc = {(t["row"], t["col"]) for t in ranged_after["tiles"]}
        cal.check(
            "A4. Occupied tile (4,6) excluded by CheckBuildable",
            (4, 6) not in ranged_after_rc and ranged_after["count"] == ranged_tiles["count"] - 1,
            f"before={ranged_tiles['count']}, after={ranged_after['count']}",
        )
        st_k = s.state()
        mon3tr_cards = [c for c in st_k["hand"] if "mon3tr" in c["char_id"].lower() or "kalts" in c["char_id"].lower()]
        mon_card = next((c for c in st_k["hand"] if "token" in c["char_id"].lower()), None)
        cal.check(
            "A5. Kal'tsit spawns Mon3tr summon token card & CheckBuildable works on token",
            mon_card is not None,
            f"token_card={mon_card}",
        )
        if mon_card is not None:
            mon_tiles = s.buildable_tiles(mon_card["unique_id"])
            cal.check(
                "A6. Mon3tr token card CheckBuildable returns MELEE tiles",
                mon_tiles["count"] > 0 and all(t["buildable_type"] in ("MELEE", "ALL") for t in mon_tiles["tiles"]),
                f"token={mon_card['char_id']}, count={mon_tiles['count']}",
            )

        # --- G1. Lab spawn_enemy + SetHpDirectly(0) vs kill() ---
        print("\n--- [G1] Lab spawn_enemy, SetHpDirectly(0) non-lethal vs kill() ---")
        spawned = s.spawn_enemy("enemy_1007_slime_2", route_index=3, level=0)
        suid = int(spawned["uid"])
        s.step(frames=3, mode="fast", include_trace=False)
        s_det = s.unit_detail(suid, side="enemy")
        cal.check(
            "G1. spawn_enemy (SchedulerSnapshot struct) creates live enemy",
            suid > 0 and s_det["extra"]["is_alive"] is True and s_det["hp"] > 0,
            f"uid={suid}, id={s_det['id']}, hp={s_det['hp']}",
        )
        # Check normal enemy maxEp == 1000 and MOVE_SPEED * 0.5
        cal.check(
            "E1. Normal enemy max_ep == 1000",
            approx(s_det["ep"]["max_ep"], 1000.0, 0.01),
            f"max_ep={s_det['ep']['max_ep']}",
        )
        cal.check(
            "B1. Enemy Entity.moveSpeed == Attributes.MOVE_SPEED * 0.5",
            approx(s_det["attributes"]["entity_move_speed"], s_det["attributes"]["move_speed"] * 0.5, 1e-4),
            f"attr_move_speed={s_det['attributes']['move_speed']}, entity_move_speed={s_det['attributes']['entity_move_speed']}",
        )
        # SetHpDirectly(0) static Wiki behavior: sets m_hp = 0 WITHOUT triggering OnHpZero/FinishMe!
        # (Entity.alive becomes false because m_hp==0, while unfinished=True, state=1 MOVE, finish_reason=NONE!)
        res_hp0 = s.set_hp(suid, 0, side="enemy")
        s.step(frames=2, mode="fast", include_trace=False)
        s_after_hp0 = s.unit_detail(suid, side="enemy")
        cal.check(
            "G2. SetHpDirectly(0) sets hp=0 WITHOUT triggering OnHpZero (unfinished=True, state=MOVE, reason=NONE)",
            approx(res_hp0["hp_after"], 0.0, 1e-4)
            and s_after_hp0["extra"]["unfinished"] is True
            and s_after_hp0["extra"]["current_state_id"] == 1
            and s_after_hp0["extra"]["finish_reason"] == "NONE",
            f"hp_after={res_hp0['hp_after']}, unfinished={s_after_hp0['extra']['unfinished']}, state={s_after_hp0['extra']['current_state_id']}, reason={s_after_hp0['extra']['finish_reason']}",
        )
        # kill() triggers real OnHpZero -> alive=False, unfinished=False, state=-1, removed after ENEMY_DEAD_TIME (30f)!
        res_kill = s.kill(suid, side="enemy", mode="hp_zero")
        s.step(frames=35, mode="fast", include_trace=False)
        alive_uids = {e["instance_uid"] for e in s.state()["enemies"]}
        cal.check(
            "G3. lab.kill(mode='hp_zero') triggers real OnHpZero (alive=False, HP_ZERO_WITH_NO_SOURCE, removed after 30f death anim)",
            res_kill["alive"] is False
            and res_kill["unfinished"] is False
            and res_kill["current_state_id"] == -1
            and res_kill["finish_reason"] == "HP_ZERO_WITH_NO_SOURCE"
            and suid not in alive_uids,
            f"alive={res_kill['alive']}, state={res_kill['current_state_id']}, reason={res_kill['finish_reason']}, gone_after_35f={suid not in alive_uids}",
        )

        # --- Deploy test squad for B, C, D, E, F ---
        # Route 3: (3,10) -> (3,8) -> (3,7 !M) -> (3,6) -> (3,5 +M) -> (3,4) -> (4,4)
        # Deploy:
        #   - Penance at (3, 6) facing right (tanks slimes first with m_es barrier)
        #   - Mudrock at (3, 8) facing right (tanks Patriot & slimes with shield BLOCKED + HEAL_FREE)
        #   - Exusiai at (4, 7) facing down (hits Patriot -> 5% physical floor)
        #   - Virtuosa at (2, 7) facing up (hits Patriot + slimes -> DARK EP buildup & break)
        #   - Eyja at (2, 8) facing up (hits Patriot -> Magical MR formula)
        #   - Ch'en Alter at (4, 6) facing down (ammo skill CastSkillWithLimitTimes + 4-bucket skill attrs)
        #   - Perfumer at (2, 6) facing up (global passive HP regen -> _UpdateHpRecovery)
        #   - Mon3tr at (3, 7) facing right (True damage S3 + FetchHost == Kal'tsit)
        s.set_cost(99)
        s.deploy("泥岩", 5, 8, "right", commit=True)       # Route 1 (top): takes slimes -> guaranteed shield BLOCKED + HEAL_FREE
        s.deploy("斥罪", 3, 4, "right", commit=True)       # Col 4: numerical BlockDamage shield
        s.set_cost(99)
        s.deploy("医生", 3, 5, "right", commit=True)       # Col 5: m_es barrier & god_mode target
        s.deploy("能天使", 4, 7, "right", commit=True)     # Col 7 right -> covers (3,8) Patriot 5% floor!
        s.deploy("塑心", 2, 7, "up", commit=True)          # Col 7 up -> covers (3,8) Patriot DARK EP + break!
        s.set_cost(99)
        s.deploy("艾雅法拉", 2, 8, "up", commit=True)      # Col 8 up -> covers (3,8) Patriot MR formula!
        s.deploy("假日威龙陈", 4, 8, "down", commit=True)  # Col 8 down -> (3,8) is 1 tile straight ahead in Spreadshooter cone!
        s.set_cost(99)
        s.deploy("调香师", 2, 6, "up", commit=True)        # Global passive regen (_UpdateHpRecovery)
        if mon_card is not None:
            s.deploy(mon_card["unique_id"], 3, 8, "right", commit=True)  # Col 8 -> blocks Patriot directly -> Mon3tr S3 PURE damage!
        s.step(frames=5, mode="fast", include_trace=False)

        # --- D1. Inspect Mudrock (HEAL_FREE + times-block shield) & Penance (numerical BlockDamage shield) ---
        print("\n--- [D] Survival State: Mudrock (HEAL_FREE/Shield), Penance (Shield), Doc (m_es), Perfumer (Regen) ---")
        mud = s.unit_detail("泥岩")
        pen = s.unit_detail("斥罪")
        cal.check(
            "D1. Mudrock has AbnormalFlag.HEAL_FREE & times-block shield buff (mudrok_t_1[shield_c])",
            "HEAL_FREE" in mud["abnormal"]["flags"]
            and any(b["key"] == "mudrok_t_1[shield_c]" for b in mud["buffs"]),
            f"flags={mud['abnormal']['flags']}, keys={[b['key'] for b in mud['buffs']]}",
        )
        cal.check(
            "D2. Penance deploys with numerical BlockDamage shield (has_shield=True, shield_to_show == 0.5 * max_hp)",
            any(b["has_shield"] for b in pen["buffs"])
            and approx(pen["shield_to_show"], pen["max_hp"] * 0.5, 1.0),
            f"shield_to_show={pen['shield_to_show']}, expected={pen['max_hp'] * 0.5:.1f}, max_hp={pen['max_hp']}",
        )
        # Damage Mudrock HP slightly via set_hp so Perfumer's passive _UpdateHpRecovery ticks!
        s.set_hp("泥岩", mud["max_hp"] - 200)

        # --- F1. Inspect Ch'en Alter S3 BEFORE skill activation ---
        print("\n--- [F] Skill Phases, Ammo (CastSkillWithLimitTimes), & Buff Metadata ---")
        chen_pre = s.unit_detail("假日威龙陈")
        s.set_sp("假日威龙陈")
        s.set_sp("凯尔希")
        s.set_sp("塑心")
        s.step(frames=2, mode="fast", include_trace=False)
        chen_ready = s.unit_detail("假日威龙陈")
        cal.check(
            "F1. Ch'en Alter S3 pre-cast state (is_affecting=False, trigger_cnt=0, op_triggerable=True)",
            chen_pre["skill"]["is_affecting"] is False
            and chen_pre["skill"]["trigger_cnt"] == 0
            and chen_ready["skill"]["sp_enough"] is True
            and chen_ready["skill"]["op_triggerable"] is True,
            f"pre_trig={chen_pre['skill']['trigger_cnt']}, ready_sp_enough={chen_ready['skill']['sp_enough']}, op_trig={chen_ready['skill']['op_triggerable']}",
        )

        # Activate Ch'en Alter S3 & Kal'tsit S3 & Virtuosa S3
        s.trace_clear()
        s.skill("假日威龙陈", commit=True)
        s.skill("凯尔希", commit=True)
        s.skill("塑心", commit=True)
        s.step(frames=6, mode="fast", include_trace=False)

        chen_on = s.unit_detail("假日威龙陈")
        cal.check(
            "F2. Ch'en Alter S3 active state + CastSkillWithLimitTimes ammo counters",
            chen_on["skill"]["is_affecting"] is True
            and chen_on["skill"]["trigger_cnt"] == 1
            and (chen_on["skill"]["max_count"] or 0) > 0
            and (chen_on["skill"]["remaining_count"] or 0) > 0,
            f"is_affecting={chen_on['skill']['is_affecting']}, trig={chen_on['skill']['trigger_cnt']}, ammo={chen_on['skill']['remaining_count']}/{chen_on['skill']['max_count']}",
        )
        # Live unit_range check (SelectorTrigger unwrap + TargetSelector.FindTiles + ASCII overlay):
        # Ch'en Alter S3 at (4,8) down: 9-tile Spreadshooter S3 fan (self + r=3 c=7..9 + r=2 c=6..10)
        chen_rng = s.unit_range("假日威龙陈", with_ascii=True)
        chen_rc = {(t["row"], t["col"]) for t in chen_rng["tiles"]}
        cal.check(
            "A7. unit_range reads Ch'en Alter S3 real 9-tile fan at (4,8) down + ASCII overlay",
            chen_rng["count"] == 9 and (3, 7) in chen_rc and (3, 8) in chen_rc and (2, 6) in chen_rc and (2, 10) in chen_rc and "**" in chen_rng["ascii"],
            f"count={chen_rng['count']}, base_count={chen_rng['base_count']}, skill_count={chen_rng['skill_count']}",
        )
        # Virtuosa S3 active at (2,7) up: 23-tile expanded AoE aura range; Exusiai non-skill base attack range (>0 tiles!)
        virt_rng = s.unit_range("塑心", with_ascii=False)
        exu_rng = s.unit_range("能天使", with_ascii=False)
        cal.check(
            "A8. unit_range reads Virtuosa S3 expanded aura range (23 tiles) & Exusiai non-skill base range (>0)",
            virt_rng["count"] == 23 and exu_rng["count"] >= 8,
            f"virtuosa_s3={virt_rng['count']}, exusiai_base={exu_rng['count']}",
        )

        # --- B2. 4-Bucket Attributes.m_attributeModifiers Verification ---
        print("\n--- [B] 4-Bucket Attributes Breakdown & Attack Interval Formula ---")
        for label, target in [("Ch'en Alter (S3 active)", "假日威龙陈"), ("Mon3tr (S3 active)", mon_card["char_id"] if mon_card else "凯尔希"), ("Mudrock (with Perfumer regen)", "泥岩")]:
            bd = s.attr_breakdown(target)
            mismatches = []
            for aname, info in bd["attributes"].items():
                if not approx(info["formula_clamped"], info["final"], 1e-2):
                    mismatches.append((aname, info["formula_clamped"], info["final"]))
            cal.check(
                f"B2. 4-bucket formula == Attributes.GetValue across all 34 attrs ({label})",
                len(mismatches) == 0,
                f"checked={len(bd['attributes'])}, mismatches={mismatches[:3]}",
            )
        chen_atk_bd = s.attr_breakdown("假日威龙陈", attrs=["atk", "attack_speed", "base_attack_time"])
        atk_info = chen_atk_bd["attributes"]["atk"]
        source_kinds = {src["kind"] for src in atk_info["sources"]}
        cal.check(
            "B3. Ch'en Alter ATK m_attributeModifiers exposes Buff/BasicSkill sources",
            len(atk_info["sources"]) >= 1 and atk_info["buckets"]["Dt"] > 1.0,
            f"raw={atk_info['raw']}, final={atk_info['final']}, buckets={atk_info['buckets']}, kinds={sorted(source_kinds)}",
        )
        # Attack interval formula: base_attack_time / (Clamp(attack_speed, 10, 600) / 100)
        exu = s.unit_detail("能天使")
        expected_atk_t = exu["attributes"]["base_attack_time"] / (
            max(10.0, min(600.0, exu["attributes"]["attack_speed"])) / 100.0
        )
        cal.check(
            "B4. Entity.attackTime == base_attack_time / (Clamp(aspd, 10, 600) / 100)",
            approx(exu["attributes"]["attack_time"], expected_atk_t, 1e-3),
            f"actual={exu['attributes']['attack_time']:.6f}, expected={expected_atk_t:.6f}",
        )
        # Global buffs call works cleanly
        gb = s.global_buffs()
        cal.check("F3. global_buffs() readable cleanly", isinstance(gb.get("global_buffs"), list), f"count={len(gb.get('global_buffs', []))}")

        # --- Run combat until Patriot + slimes engage (350 frames = 11.7s) ---
        # Spawn a slime on route 1 (Mudrock at (5,8) shield BLOCKED) and route 3 (Mon3tr/Ch'en/Patriot)
        s.spawn_enemy("enemy_1007_slime_2", route_index=1, level=0)
        s.spawn_enemy("enemy_1007_slime_2", route_index=3, level=0)
        # Enable god_mode on Mudrock AFTER 1st shield hit? Better: put god_mode on Kal'tsit or test god_mode on a dedicated target!
        # Let's step 210 frames so Patriot + slimes walk in and clash with Mudrock / Mon3tr / Exusiai / Eyja / Virtuosa / Ch'en!
        step_res = s.step(frames=210, mode="fast", include_trace=False)
        tr_all = s.trace_read(after_seq=0, limit=5000)["events"]
        st_mid = s.state()

        # Find Patriot
        patriot_entry = next((e for e in st_mid["enemies"] if e["id"] == "enemy_1506_patrt"), None)
        if patriot_entry is None:
            # Step further until Patriot arrives (route 3 Patriot may spawn slightly later)
            s.step(frames=180, mode="fast", include_trace=False)
            tr_all = s.trace_read(after_seq=0, limit=5000)["events"]
            st_mid = s.state()
            patriot_entry = next((e for e in st_mid["enemies"] if e["id"] == "enemy_1506_patrt"), None)

        print(f"Mid-combat frame={st_mid['frame']}, trace_events={len(tr_all)}, enemies={[e['id'] for e in st_mid['enemies']]}")
        kind_counts: dict[str, int] = {}
        for ev in tr_all:
            kind_counts[ev["kind"]] = kind_counts.get(ev["kind"], 0) + 1
        print(f"Trace event counts: {kind_counts}")

        # --- E2. Check Boss Patriot max_ep == 2000 & DARK EP buildup ---
        print("\n--- [E] Elemental Injury (TargetType.EP, m_epArray, EPController) ---")
        if patriot_entry is not None:
            p_det = s.unit_detail(patriot_entry["instance_uid"], side="enemy")
            cal.check(
                "E2. Boss Patriot max_ep == 2000 (1000 + EXTRA_MAX_EP_BY_LEVEL_TYPE[BOSS])",
                approx(p_det["ep"]["max_ep"], 2000.0, 0.01),
                f"max_ep={p_det['ep']['max_ep']}, DARK={p_det['ep']['values'].get('DARK')}",
            )
            p_def = p_det["attributes"]["def"]
            p_mr = p_det["attributes"]["magic_resistance"]
        else:
            p_det = None
            p_def, p_mr = 2100.0, 45.0
            cal.check("E2. Boss Patriot present on field", False, "Patriot not found")

        ep_dmgs = [e for e in tr_all if e["kind"] == "ep_damage" and e["element_type"] == "DARK"]
        cal.check(
            "E3. Tracer captures TargetType.EP as kind='ep_damage' (DARK)",
            len(ep_dmgs) > 0,
            f"ep_damage_count={len(ep_dmgs)}, sample={ep_dmgs[0] if ep_dmgs else None}",
        )
        # Keep stepping if no ep_break yet (Virtuosa S3 lasts 30s = 900f, so just step while active!)
        ep_breaks = [e for e in tr_all if e["kind"] == "ep_break"]
        if not ep_breaks:
            s.step(frames=360, mode="fast", include_trace=False)
            tr_all = s.trace_read(after_seq=0, limit=6000)["events"]
            ep_breaks = [e for e in tr_all if e["kind"] == "ep_break"]
        cal.check(
            "E4. EPController.OnElementBreak emits kind='ep_break' when m_epArray hits 0",
            len(ep_breaks) > 0,
            f"ep_break_count={len(ep_breaks)}, sample={ep_breaks[0] if ep_breaks else None}",
        )

        # --- C. Exact Damage Formulas + Summon Attribution ---
        print("\n--- [C] BattleFormula Damage Math & FetchHost Summon Attribution ---")
        exu_pat = [
            e for e in tr_all
            if e["kind"] == "damage"
            and e.get("source") and e["source"]["id"] == "char_103_angel"
            and e.get("target") and e["target"]["id"] == "enemy_1506_patrt"
            and e["damage_type"] == "PHYSICAL"
        ]
        if exu_pat:
            ev = exu_pat[0]
            # Static formula: Max(finalAtk * 0.05, finalAtk - effDef); since Exusiai ATK (~630) << Patriot DEF (2100),
            # 5% floor MUST apply!
            expected_floor = ev["origin_atk"] * 0.05
            cal.check(
                "C1. Physical 5% floor: Exusiai vs Patriot (DEF=2100) == finalAtk * 0.05",
                approx(ev["value"], expected_floor, 1.0),
                f"origin_atk={ev['origin_atk']:.2f}, actual_dmg={ev['value']:.2f}, expected_5pct={expected_floor:.2f}",
            )
        else:
            cal.check("C1. Exusiai physical hit on Patriot captured", False, "no matching event")

        eyja_pat = [
            e for e in tr_all
            if e["kind"] == "damage"
            and e.get("source") and e["source"]["id"] == "char_180_amgoat"
            and e.get("target") and e["target"]["id"] == "enemy_1506_patrt"
            and e["damage_type"] == "MAGICAL"
        ]
        if eyja_pat:
            ev = eyja_pat[0]
            # Static formula: (finalAtk * Max(0, 100 - effMR)) * 0.01 (Patriot Phase 1 has MR=90!)
            expected_base_mag = ev["origin_atk"] * max(0.0, 100.0 - p_mr) * 0.01
            expected_shred_mag = ev["origin_atk"] * max(0.0, 100.0 - p_mr * 0.75) * 0.01
            matched = approx(ev["value"], expected_base_mag, 1.0) or approx(ev["value"], expected_shred_mag, 1.0)
            cal.check(
                f"C2. Magical MR formula: Eyja vs Patriot (MR={p_mr:g})",
                matched,
                f"origin_atk={ev['origin_atk']:.2f}, value={ev['value']:.2f}, exp_MR{p_mr:g}={expected_base_mag:.2f}, exp_shred={expected_shred_mag:.2f}",
            )
        else:
            cal.check("C2. Eyja magical hit on Patriot captured", False, "no matching event")

        mon_pure = [
            e for e in tr_all
            if e["kind"] == "damage"
            and e.get("source") and "mon3tr" in e["source"]["id"].lower()
            and e["damage_type"] == "PURE"
        ]
        if mon_pure:
            ev = mon_pure[0]
            cal.check(
                "C3. True damage (PURE): Mon3tr S3 ignores Patriot DEF/MR (value == origin_atk)",
                approx(ev["value"], ev["origin_atk"], 1.5),
                f"origin_atk={ev['origin_atk']:.2f}, value={ev['value']:.2f}, target={ev['target']['id']}",
            )
            cal.check(
                "C4. FetchHost() summon attribution: Mon3tr source_owner == char_003_kalts",
                ev.get("source_owner") is not None and ev["source_owner"]["id"] == "char_003_kalts",
                f"source={ev['source']}, source_owner={ev.get('source_owner')}",
            )
        else:
            cal.check("C3. Mon3tr PURE damage captured", False, f"mon3tr events={len([e for e in tr_all if e.get('source') and 'mon3tr' in e['source']['id'].lower()])}")

        # --- D3. Shield BLOCKED cancelled event, Penance m_es absorption, Perfumer _UpdateHpRecovery ---
        blocked_evs = [
            e for e in tr_all
            if e["kind"] == "cancelled" and e["cancel_reason"] == "BLOCKED"
        ]
        cal.check(
            "D3. Shield BLOCKED (3) cancelled event captured with extra_data > 0 (not dropped!)",
            len(blocked_evs) > 0 and all(ev["is_cancelled"] and (ev["extra_data"] or 0) > 0 for ev in blocked_evs),
            f"blocked_count={len(blocked_evs)}, sample_extra={blocked_evs[0]['extra_data'] if blocked_evs else None}, target={blocked_evs[0]['target'] if blocked_evs else None}",
        )
        hp_rec_evs = [e for e in tr_all if e["kind"] == "hp_recovery"]
        mud_rec = [e for e in hp_rec_evs if e["target"] and e["target"]["id"] == "char_311_mudrok"]
        cal.check(
            "D4. Passive regen (_UpdateHpRecovery) captured & heals HEAL_FREE Mudrock",
            len(mud_rec) > 0,
            f"total_hp_recovery={len(hp_rec_evs)}, mudrock_hp_recovery={len(mud_rec)}",
        )

        # --- F4. Check Ch'en Alter ammo decremented (before withdrawing DPS for Doc m_es & god_mode tests) ---
        chen_post = s.unit_detail("假日威龙陈")
        cal.check(
            "F4. Ch'en Alter ammo decremented or skill finished after attacks",
            (chen_post["skill"]["remaining_count"] or 0) < (chen_on["skill"]["max_count"] or 999)
            or chen_post["skill"]["is_affecting"] is False,
            f"before={chen_on['skill']['remaining_count']}/{chen_on['skill']['max_count']}, after={chen_post['skill']['remaining_count']}, affecting={chen_post['skill']['is_affecting']}",
        )

        # --- D5. Real Entity.m_es barrier absorption (DoApplyModifier HP branch: es absorbs before HP!) ---
        # Withdraw frontliners & DPS so a freshly spawned slime reaches Doc at (3,5) and hits his m_es barrier!
        for name_w in ("泥岩", "斥罪", "能天使", "艾雅法拉", "塑心", "假日威龙陈", "凯尔希"):
            cid_w = s.resolve_char_id(name_w)
            if any(c["id"] == cid_w for c in s.state()["characters"]):
                s.withdraw(name_w, commit=True)
        if mon_card and any(c["id"] == mon_card["char_id"] for c in s.state()["characters"]):
            s.withdraw(mon_card["char_id"], commit=True)
        if any(c["id"] == s.resolve_char_id("调香师") for c in s.state()["characters"]):
            s.withdraw("调香师", commit=True)
        # Grant Doc a direct Entity.m_es barrier (m_maxEsRatio=2.0, es=4000) to verify DoApplyModifier's m_es branch
        # AND realDelta = (newHp - oldHp) + (newEs - oldEs) per damage.md §4.4!
        # Spawn Patriot (45,000 HP, 2100 DEF) so Doc's ranged attack doesn't kill the attacker before melee!
        doc_d = s.unit_detail("医生")
        s.lua_eval(
            f"local u = __ark_lab.find_unit({doc_d['uid']}, nil, 'character'); "
            f"u.m_maxEsRatio = __ark_lab.to_fp(5.0); "
            f"u.es = __ark_lab.to_fp(10000.0)"
        )
        doc_es_ready = s.unit_detail("医生")
        s.spawn_enemy("enemy_1506_patrt", route_index=3, level=0)
        seq_es = s.trace_read(after_seq=0, limit=0)["latest_seq"]
        # Patriot Phase 1 walks at 0.25 tiles/sec -> 5 tiles + attack windup takes ~700f; step 730f (~0.7s in fast mode)
        s.step(frames=730, mode="fast", include_trace=False)
        tr_es = s.trace_read(after_seq=seq_es, limit=3000)["events"]
        doc_es_hits = [
            e for e in tr_es
            if e["kind"] == "damage"
            and e.get("target") and e["target"]["id"] == "char_4125_rdoc"
            and (e.get("target_es_before") or 0) > (e.get("target_es_after") or 0)
        ]
        es_ok = False
        es_detail = f"doc_es_ready={doc_es_ready['es']}/{doc_es_ready['max_es']}, no hit on Doc"
        if doc_es_hits:
            ev0 = doc_es_hits[0]
            es_delta = (ev0["target_es_after"] or 0.0) - (ev0["target_es_before"] or 0.0)
            hp_delta = (ev0["target_hp_after"] or 0.0) - (ev0["target_hp_before"] or 0.0)
            es_ok = (
                approx(doc_es_ready["es"], 10000.0, 0.5)
                and approx(hp_delta, 0.0, 1e-3)
                and approx(ev0["real_delta"], hp_delta + es_delta, 0.5)
            )
            es_detail = (
                f"es={ev0['target_es_before']}->{ev0['target_es_after']}, "
                f"hp={ev0['target_hp_before']}->{ev0['target_hp_after']}, "
                f"real_delta={ev0['real_delta']} (expected {hp_delta + es_delta:.2f})"
            )
        cal.check(
            "D5. Real Entity.m_es barrier absorbs damage BEFORE HP drops & realDelta = dHP + dES",
            es_ok,
            es_detail,
        )

        # --- G4. God mode survives lethal hit (SetHpInternal guard) ---
        print("\n--- [G4] God Mode vs Lethal One-Shot Damage ---")
        doc_now = s.unit_detail("医生")
        s.lua_eval(f"local u = __ark_lab.find_unit({doc_now['uid']}, nil, 'character'); u.es = __ark_lab.to_fp(0)")
        s.set_hp(doc_now["uid"], 10, side="character")
        s.set_god_mode(doc_now["uid"], True)
        # Patriot is ALREADY standing right in front of Doc! Step 180 frames for multiple lethal 2360-dmg hits!
        seq_before_god = s.trace_read(after_seq=0, limit=0)["latest_seq"]
        s.step(frames=180, mode="fast", include_trace=False)
        tr_god = s.trace_read(after_seq=seq_before_god, limit=1500)["events"]
        doc_god_hits = [
            e for e in tr_god
            if e["kind"] == "damage" and e.get("target") and e["target"]["uid"] == doc_now["uid"] and (e["value"] or 0) > 10
        ]
        doc_after_god = s.unit_detail(doc_now["uid"], side="character")
        cal.check(
            "G4. god_mode survives lethal hits (>10 dmg at 10 HP) & tops HP back to max while tracing damage",
            len(doc_god_hits) > 0
            and doc_after_god["extra"]["alive"] is True
            and approx(doc_after_god["hp"], doc_after_god["max_hp"], 1.0),
            f"lethal_hits={len(doc_god_hits)}, max_hit={max((e['value'] for e in doc_god_hits), default=0):.1f}, hp_after={doc_after_god['hp']}/{doc_after_god['max_hp']}",
        )


def _normalize_trace_for_compare(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    norm = []
    for ev in events:
        row = dict(ev)
        # seq is deterministic too, keep it! Remove nothing except maybe floating noise? No, keep exact!
        norm.append(row)
    return norm


def _normalize_state_for_compare(st: dict[str, Any]) -> dict[str, Any]:
    return {
        "frame": st["frame"],
        "cost": st["cost"],
        "life_point": st["life_point"],
        "remaining_enemies": st["remaining_enemies"],
        "is_playing": st.get("is_playing"),
        "result": st.get("result"),
        "characters": [
            (
                c["instance_uid"],
                c["id"],
                c["hp"],
                c["max_hp"],
                c["sp"],
                c["grid_pos"]["row"],
                c["grid_pos"]["col"],
                c["in_skill"],
            )
            for c in st["characters"]
        ],
        "enemies": [
            (
                e["instance_uid"],
                e["id"],
                e["hp"],
                e["max_hp"],
                e["grid_pos"]["row"],
                e["grid_pos"]["col"],
                round(e["map_pos"]["x"], 6),
                round(e["map_pos"]["y"], 6),
            )
            for e in st["enemies"]
        ],
    }


def run_suite_2_determinism(cal: CalibrationResult) -> None:
    print("\n" + "=" * 76)
    print("SUITE 2: High-Risk realtime vs fast Bit-for-Bit Determinism Calibration")
    print("  Subsystems: Box2D push/pull + Hole falldown + High-ASPD Spine + Ammo + EP + Regen")
    print("=" * 76)

    ops = [
        {"id": "温蒂", "phase": 0, "level": 1, "skill_index": 0},      # Low-ATK S1 auto-push -> repeated Box2D UnbalanceState without one-shotting!
        {"id": "歌蕾蒂娅", "phase": 0, "level": 1, "skill_index": 0},  # Low-ATK S1 pull -> pulls alive slimes into (2,4) tile_hole (FALLDOWN=3)!
        {"id": "能天使", "skill_index": 2},                            # S3 high-ASPD 5-hit burst Spine EventTimeline
        {"id": "假日威龙陈", "skill_index": 2},                        # S3 ammo skill + AoE slow
        {"id": "塑心", "skill_index": 0},                              # S1 targeted Necrosis EP (doesn't wipe row-1 route-2 slime!)
        {"id": "调香师", "skill_index": 1},                            # Global passive regen (_UpdateHpRecovery)
    ]

    # Exact same integer-frame plan executed twice: once in realtime, once in fast!
    # Geometry keeps all 3 lanes clean so ALL high-risk subsystems fire heavily and concurrently:
    #   - Route 1 (row 5): Weedy S1 at (5,8) right -> repeatedly pushes slimes backward via Box2D UnbalanceState (state 9)!
    #   - Route 2 (row 1->2): completely clear of DPS; Gladiia S1 at (3,4) down pulls slimes straight into (2,4) tile_hole (FALLDOWN)!
    #   - Route 3 (row 3): Exusiai S3 at (4,7) right + Ch'en Alter S3 at (2,8) up + Virtuosa S1 at (4,8) down + Perfumer!
    plan = {
        15: [
            ("deploy", "温蒂", 5, 8, "right"),          # Repeated Box2D push/UnbalanceState on row 5!
            ("deploy", "歌蕾蒂娅", 3, 4, "down"),        # Pulls route-2 slimes straight into (2,4) tile_hole!
            ("deploy", "能天使", 4, 7, "right"),         # High-ASPD Spine rapid hits on row 3
            ("cost", 99),
        ],
        21: [
            ("deploy", "塑心", 4, 8, "down"),           # Targeted Necrosis EP on row 3 (zero touch on row 1!)
            ("deploy", "假日威龙陈", 2, 8, "up"),        # Ammo skill aimed up onto row 3 (zero touch on row 1!)
            ("deploy", "调香师", 2, 6, "up"),            # Global passive regen
        ],
        28: [
            ("sp", "假日威龙陈", None),
            ("sp", "能天使", None),
            ("sp", "塑心", None),
            ("sp", "温蒂", None),
            ("sp", "歌蕾蒂娅", None),
            ("spawn", "enemy_1007_slime_2", 1, 0),      # Route 1 -> walks into Weedy at (5,8) -> Box2D push!
            ("spawn", "enemy_1007_slime_2", 2, 0),      # Route 2 -> walks cleanly to (1,4) -> Gladiia pulls into (2,4) hole!
        ],
        30: [
            ("skill", "假日威龙陈"),
        ],
        150: [
            ("spawn", "enemy_1007_slime_2", 1, 0),      # Second wave for Weedy Box2D push
            ("spawn", "enemy_1007_slime_2", 3, 0),      # Middle wave for Exusiai/Ch'en/Virtuosa
            ("snapshot", "mid_150"),
        ],
        480: [
            ("snapshot", "end_480"),
        ],
    }

    results: dict[str, dict[str, Any]] = {}
    for mode in ("realtime", "fast"):
        print(f"\nRunning plan in mode={mode} (stop_frame=480, per-frame OnTick recorder ON)...")
        with BattleSession.start(
            custom_level=CUSTOM_LEVEL,
            operators=ops,
            seed=777888,
            headless=True,
            pause_on_start=True,
            trace=True,
            display=":95",
        ) as s:
            s.set_cost(99)
            s.frame_recorder(True, clear=True)
            res = s.run_plan(plan, stop_frame=480, mode=mode, trace_limit=6000)
            res["frame_log"] = s.read_all_frame_log(page_size=100)
            # Also collect detailed snapshots of all surviving units at frame 480
            details = {}
            for c in res["state"]["characters"]:
                details[f"c:{c['instance_uid']}"] = s.unit_detail(c["instance_uid"], side="character")
            for e in res["state"]["enemies"]:
                details[f"e:{e['instance_uid']}"] = s.unit_detail(e["instance_uid"], side="enemy")
            res["unit_details"] = details
            results[mode] = res
            print(
                f"  mode={mode}: {res['start_frame']}->{res['end_frame']} "
                f"({res['advanced_frames']}f) in {res['wall_seconds']}s "
                f"({res['effective_fps']} fps), recorded_frames={len(res['frame_log'])}, "
                f"events={len(res['trace_events'])}, rem_enemies={res['state']['remaining_enemies']}"
            )

    rt = results["realtime"]
    fs = results["fast"]

    cal.check(
        "H1. Exact stop_frame=480 reached with 0 overshoot in both realtime and fast",
        rt["end_frame"] == 480 and fs["end_frame"] == 480,
        f"realtime={rt['end_frame']}, fast={fs['end_frame']}",
    )
    cal.check(
        "H2. Mid-combat frame-150 & final frame-480 snapshots 100% identical",
        _normalize_state_for_compare(rt["snapshots"]["mid_150"])
        == _normalize_state_for_compare(fs["snapshots"]["mid_150"])
        and _normalize_state_for_compare(rt["state"]) == _normalize_state_for_compare(fs["state"]),
        f"rt_rem={rt['state']['remaining_enemies']}, fs_rem={fs['state']['remaining_enemies']}, rt_enemies={len(rt['state']['enemies'])}, fs_enemies={len(fs['state']['enemies'])}",
    )

    # EVERY SINGLE FRAME (frames 2..480) bit-for-bit check!
    # Note: Per static dump.cs L461147, Enemy.States.FallDownState.m_tween is a render-frame DG.Tweening.Tween
    # visually interpolating transform.position of an ALREADY-DEAD (alive=0, state=-1, finishReason=FALLDOWN) corpse
    # during its ~28f dissolve animation. All alive units (alive=1) and all logical fields of dead corpses are compared
    # 100% strictly bit-for-bit with ZERO tolerance.
    def _logical_frame_row(row: dict[str, Any] | None) -> dict[str, Any] | None:
        if row is None:
            return None
        enemies_norm = []
        for er in row.get("enemies", []):
            # [uid, hp, x, y, vx, vy, state_id, alive, finish_reason, ep_dark, buff_cnt, sum_buff_rem]
            if er[7] == 0 and er[8] == "FALLDOWN":
                enemies_norm.append([er[0], er[1], None, None, er[4], er[5], er[6], er[7], er[8], er[9], er[10], er[11]])
            else:
                enemies_norm.append(er)
        return {
            "f": row["f"],
            "t": row["t"],
            "dp": row["dp"],
            "lp": row["lp"],
            "chars": row["chars"],
            "enemies": enemies_norm,
        }

    rt_fl = rt["frame_log"]
    fs_fl = fs["frame_log"]
    frame_diffs = 0
    raw_corpse_tween_frames = 0
    first_frame_diff = None
    unbalance_enemy_frames = 0
    falldown_uids: set[int] = set()
    falldown_first_frame: int | None = None
    max_box2d_speed = 0.0
    for idx in range(max(len(rt_fl), len(fs_fl))):
        a_raw = rt_fl[idx] if idx < len(rt_fl) else None
        b_raw = fs_fl[idx] if idx < len(fs_fl) else None
        a = _logical_frame_row(a_raw)
        b = _logical_frame_row(b_raw)
        if a != b:
            frame_diffs += 1
            if first_frame_diff is None:
                first_frame_diff = (idx, a, b)
        elif a_raw != b_raw:
            raw_corpse_tween_frames += 1
        if b_raw is not None:
            for erow in b_raw.get("enemies", []):
                # [uid, hp, x, y, vx, vy, state_id, alive, finish_reason, ep_dark, buff_cnt, sum_buff_rem]
                euid, ehp, vx, vy, st_id, freason = erow[0], erow[1], erow[4], erow[5], erow[6], erow[8]
                spd = math.hypot(vx, vy)
                if spd > max_box2d_speed:
                    max_box2d_speed = spd
                if st_id == 9:
                    unbalance_enemy_frames += 1
                if freason == "FALLDOWN" or st_id == 10:  # Entity.FinishReason.FALLDOWN = 3
                    if euid not in falldown_uids:
                        falldown_uids.add(euid)
                        if falldown_first_frame is None:
                            falldown_first_frame = b_raw["f"]

    cal.check(
        "H3. EVERY SINGLE FRAME (all 479 ticks) bit-for-bit identical on all logical state (HP/ES/SP/alive x,y/Box2D vx,vy/state/reason/ammo/EP/buffs)",
        len(rt_fl) == len(fs_fl) and len(rt_fl) == 479 and frame_diffs == 0,
        f"frames_compared={len(rt_fl)} vs {len(fs_fl)}, logical_frame_diffs={frame_diffs}, dead_falldown_dotween_frames={raw_corpse_tween_frames}"
        + (f", first_diff_frame={first_frame_diff[1]['f'] if first_frame_diff[1] else None}" if first_frame_diff else ""),
    )
    if first_frame_diff is not None:
        print("  FIRST PER-FRAME DIFF:")
        print("    RT:", json.dumps(first_frame_diff[1], ensure_ascii=False))
        print("    FS:", json.dumps(first_frame_diff[2], ensure_ascii=False))

    # Compare full deep unit_details (attributes, EP, ES, buffs, skill, map_pos)
    detail_diffs = []
    all_keys = sorted(set(rt["unit_details"].keys()) | set(fs["unit_details"].keys()))
    for k in all_keys:
        if rt["unit_details"].get(k) != fs["unit_details"].get(k):
            detail_diffs.append(k)
    cal.check(
        "H4. Deep unit_detail (attrs/EP/ES/buffs/skills/map_pos) 100% identical for all units at frame 480",
        len(detail_diffs) == 0,
        f"units_compared={len(all_keys)}, diffs={detail_diffs}",
    )

    # Compare every single trace event bit-for-bit!
    rt_evs = _normalize_trace_for_compare(rt["trace_events"])
    fs_evs = _normalize_trace_for_compare(fs["trace_events"])
    ev_diffs = 0
    first_diff = None
    for idx in range(max(len(rt_evs), len(fs_evs))):
        a = rt_evs[idx] if idx < len(rt_evs) else None
        b = fs_evs[idx] if idx < len(fs_evs) else None
        if a != b:
            ev_diffs += 1
            if first_diff is None:
                first_diff = (idx, a, b)
    cal.check(
        "H5. Full event trace (damage/EP/regen/buff/skill/cancelled) 100% bit-for-bit identical",
        len(rt_evs) == len(fs_evs) and ev_diffs == 0 and len(rt_evs) > 50,
        f"rt_events={len(rt_evs)}, fs_events={len(fs_evs)}, diffs={ev_diffs}"
        + (f", first_diff_idx={first_diff[0]}" if first_diff else ""),
    )
    if first_diff is not None:
        print("  FIRST EVENT DIFF:")
        print("    RT:", json.dumps(first_diff[1], ensure_ascii=False))
        print("    FS:", json.dumps(first_diff[2], ensure_ascii=False))

    glad_or_weedy_hits = [
        e for e in fs_evs
        if e["kind"] == "damage" and e.get("source") and e["source"]["id"] in ("char_400_weedy", "char_474_glady")
    ]
    speedup = (rt["wall_seconds"] / fs["wall_seconds"]) if fs["wall_seconds"] > 0 else 0.0
    cal.check(
        "H6. Real Box2D UnbalanceState physics & hole FallDown actively exercised during 480f determinism run",
        unbalance_enemy_frames > 20 and len(falldown_uids) >= 1 and max_box2d_speed > 0.5 and len(glad_or_weedy_hits) > 0,
        f"unbalance_enemy_frames={unbalance_enemy_frames}, falldown_kills={len(falldown_uids)} (first_frame={falldown_first_frame}), max_box2d_speed={max_box2d_speed:.3f}, weedy_gladiia_hits={len(glad_or_weedy_hits)}, speedup={speedup:.1f}x ({fs['wall_seconds']}s vs {rt['wall_seconds']}s)",
    )
    tl_rt = summarize_enemy_timeline(rt["trace_events"], rt["frame_log"])
    tl_fs = summarize_enemy_timeline(fs["trace_events"], fs["frame_log"])
    fd_tl = [r for r in tl_fs if r.get("death") and r["death"].get("reason") == "FALLDOWN"]
    cal.check(
        "H7. summarize_enemy_timeline identifies FALLDOWN kill & matches identically between realtime and fast",
        len(fd_tl) >= 1 and tl_rt == tl_fs,
        f"total_enemies={len(tl_fs)}, falldown_entries={fd_tl}",
    )


def main() -> int:
    cal = CalibrationResult()
    t0 = time.monotonic()
    run_suite_1_ground_truth(cal)
    run_suite_2_determinism(cal)
    total_wall = time.monotonic() - t0
    print("\n" + "=" * 76)
    passed = len(cal.checks) - len(cal.failed)
    print(f"CALIBRATION SUMMARY: {passed}/{len(cal.checks)} PASSED in {total_wall:.1f}s")
    if cal.failed:
        print("FAILED CHECKS:")
        for name, _, detail in cal.failed:
            print(f"  - {name}: {detail}")
        return 1
    print("ALL STATIC GROUND-TRUTH CALIBRATION CHECKS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
