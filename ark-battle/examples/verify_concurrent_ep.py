"""30Hz Empirical Verification Suite for Concurrent Elemental Bursts (Scheme 2A + Feature #1).

Verifies all upgraded `CustomEpSystem` & `ark-pack-v1` concurrent-EP invariants in real 30Hz combat:
  - Suite 1 (Pure-Vanilla Coexistence with ZERO custom elements, `pack_ids=["mech.concurrent_ep"]`,
             concurrent `w1/fast` vs `w2/realtime` 0-diff determinism):
      1. Pure declarative `ep_rules` (`mech.concurrent_ep`, 0 JS in pack) activates `independent_bars`
         with `registered_elements == []` (proving `defs_by_id_.empty()` short-circuits are gone!).
      2. Non-competing accumulation & simultaneous vanilla breaks (`FIRE` 10s + `DARK` 15s on Boss):
         neither wipes the other's bar; both report `inBreak == true` simultaneously.
      3. Feature #1 (cross-element resonance): `烛煌` Talent 1 (`blaze2_t_1`) triggers on `FIRE` break
         AND retriggers when `DARK` breaks while `FIRE` is already active.
      4. Scheme 2A Finish Order 1 (`FIRE` ends BEFORE `DARK`):
         - When `FIRE` finishes, `FIRE` refills to 2000 & emits `elementBreakEnd("FIRE")`,
         - `塑心` RIT-X `weak[ep][inf]` AND `妮芙` `nymph_t_1[ep_damage]` BOTH survive (`before_finish_skipped_unfiltered >= 1`),
         - When `DARK` finishes (last break), BOTH `weak[ep][inf]` AND `nymph_t_1[ep_damage]` cleanly disappear (0 leak) & `elementBreakEnd("DARK")` fires.
      5. Scheme 2A Finish Order 2 (`DARK` ends BEFORE `FIRE`):
         - When `DARK` finishes while `FIRE` is still active, type-filtered `cello_e_002_weak[element]`
           immediately removes `weak[ep][inf]` (0 leak) & emits `elementBreakEnd("DARK")`.
      6. Pure-vanilla Healer & `minEpRatio` fix (`defs_by_id_.empty()`):
         - Full-HP `能天使` with `FIRE` breaking + `500 DARK` reports `minEpRatio ~= 0.50`
           and is autonomously healed by `蜜莓` (healing `DARK` while leaving breaking `FIRE` untouched).
      7. Giant Boss `UIEnemyGiantBossInfoPanel` & 30Hz Determinism: `w1 (fast) == w2 (realtime)` 0-diff.
  - Suite 2 (Triple Coexistence `FIRE` + `DARK` + Custom `disorder` via `pack_ids=["mech.concurrent_ep", "mech.disorder_ep"]`
             + External `ELEMENT_FREE_ALL` immunity preservation + `ac.mod.yan_concurrent_ep` 3-Yan vs 6-Yan pack check).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ark-battle" / "src"))

from arkbattle import BattleSession
from arkbattle.packs import AssemblyRequest, LaunchAssembler, PackRegistry

CUSTOM_LEVEL = ROOT / "ark-battle" / "examples" / "custom_patriot_sandbox.json"


def approx(a: float, b: float, eps: float = 1.5) -> bool:
    return abs(a - b) <= eps


# ============================================================================
# Suite 1: Pure-Vanilla Coexistence (0 custom elements) + Scheme 2A + Feature #1
# ============================================================================

SUITE1_PROBE_JS = r"""
/// <reference path="../native/ark-engine.d.ts" />

let bossUid = 0;
let angelUid = 0;
let medicUid = 0;
let blaze2Uid = 0;
let celloUid = 0;
let nymphUid = 0;
let baseFrame = -1;
let bossPinned = false;

const breakStarts = [];
const breakEnds = [];

ark.on("characterBorn", (c) => {
  if (c.id === "char_103_angel") angelUid = c.uid;
  else if (c.id === "char_449_glider") medicUid = c.uid;
  else if (c.id === "char_1040_blaze2") blaze2Uid = c.uid;
  else if (c.id === "char_245_cello") celloUid = c.uid;
  else if (c.id === "char_4146_nymph") nymphUid = c.uid;
});

ark.on("enemyBorn", (e) => {
  if (e.id === "enemy_1506_patrt" && bossUid === 0) {
    bossUid = e.uid;
    ark.addBuff(e.uid, "cep_boss_tank", e.uid);
    ark.setMetric("boss_uid", bossUid);
  } else {
    // Keep non-boss fodder away from Virtuosa/Nymph so every test hit lands cleanly on Patriot
    ark.addBuff(e.uid, "cep_fodder_root", e.uid);
  }
});

ark.on("elementBreak", (ent, elemId, elemName) => {
  if (!ent || ent.uid !== bossUid) return;
  breakStarts.push({ frame: ark.frame(), elemId, elemName });
  ark.setMetric("boss_break_start_count", breakStarts.length);
  ark.pushEvent({ ev: "boss_break_start", frame: ark.frame(), elemId, elemName });
});

ark.on("elementBreakEnd", (ent, elemId, elemName) => {
  if (!ent || ent.uid !== bossUid) return;
  const st = ark.getEpState(bossUid);
  const rem = st && st.vanilla[elemName] ? st.vanilla[elemName].remaining : -1;
  breakEnds.push({ frame: ark.frame(), elemId, elemName, rem: Math.round(rem) });
  ark.setMetric("boss_break_end_count", breakEnds.length);
  ark.pushEvent({ ev: "boss_break_end", frame: ark.frame(), elemId, elemName, rem: Math.round(rem) });
});

ark.on("afterApplyModifier", (ctx) => {
  if (!ctx.applied || ctx.mod.isCancelled || !ctx.mod.isDamage) return;
  if (ctx.targetUid === bossUid && ctx.mod.sourceUid === blaze2Uid && ctx.mod.damageType === ark.DamageType.ELEMENT) {
    ark.incMetric("blaze2_t1_elem_hits", 1);
    ark.pushEvent({ ev: "blaze2_t1_hit", frame: ark.frame(), value: Math.round(ctx.mod.value) });
  }
});

ark.on("tick", (frame) => {
  if (frame === 1) {
    ark.modifyCost(99);
    return;
  }
  if (bossUid && !bossPinned) {
    const b = ark.getEntity(bossUid);
    if (b && b.alive && b.x <= 8.5) {
      ark.addBuff(bossUid, "cep_boss_root", bossUid);
      bossPinned = true;
      ark.setMetric("boss_pinned_frame", frame);
    }
  }
  if (baseFrame < 0) {
    if (bossPinned && angelUid && medicUid && blaze2Uid && celloUid && nymphUid) {
      baseFrame = frame;
      ark.setMetric("base_frame", baseFrame);
      ark.setMetric("angel_uid", angelUid);
    }
    return;
  }

  const dt = frame - baseFrame;

  // --- Phase A (Order 1: FIRE ends BEFORE DARK) + Pure-vanilla Medic heal ---
  if (dt === 10) {
    // Pre-accumulate 250 DARK on Boss BEFORE triggering FIRE break (Virtuosa RIT-X amplifies ~1.6x -> ~1598 rem; must NOT be wiped by FIRE!)
    ark.dealElementDamage(celloUid, bossUid, ark.ElementType.DARK, 250, false);
    const st = ark.getEpState(bossUid);
    ark.setMetric("p1_dark_before_fire", st ? st.vanilla.DARK.remaining : -1);
  }
  if (dt === 30) {
    // Trigger FIRE break (10s = 300f -> ends around dt=330)
    ark.dealElementDamage(blaze2Uid, bossUid, ark.ElementType.FIRE, 2000, false);
    const st = ark.getEpState(bossUid);
    ark.setMetric("p1_fire_in_break_t30", st && st.vanilla.FIRE.inBreak ? 1 : 0);
    ark.setMetric("p1_dark_rem_after_fire_break", st ? st.vanilla.DARK.remaining : -1);
  }
  if (dt === 40) {
    // Under default `mech.concurrent_ep` (`scope="enemies"`), Ally MUST stay vanilla competing!
    const preAlly = ark.getEpState(angelUid);
    ark.setMetric("ally_default_indep", preAlly && preAlly.independentBars ? 1 : 0);

    // Now explicitly opt Angel into independent bars (switch check) to verify pure-vanilla
    // `minEpRatio` & Honeyberry autonomous DARK healing while FIRE is breaking!
    ark.setIndependentEpBars(true, angelUid);
    ark.dealElementDamage(bossUid, angelUid, ark.ElementType.FIRE, 1000, false);
    ark.dealElementDamage(bossUid, angelUid, ark.ElementType.DARK, 500, false);
    ark.heal(angelUid, angelUid, 5000);
    const st = ark.getEpState(angelUid);
    ark.setMetric("ally_fire_in_break_t40", st && st.vanilla.FIRE.inBreak ? 1 : 0);
    ark.setMetric("ally_dark_rem_t40", st ? st.vanilla.DARK.remaining : -1);
  }
  if (dt === 60) {
    // While FIRE is STILL breaking, trigger DARK break (15s = 450f -> ends around dt=510)
    ark.dealElementDamage(celloUid, bossUid, ark.ElementType.DARK, 2000, false);
    const st = ark.getEpState(bossUid);
    ark.setMetric("p1_both_breaking_t60",
      st && st.vanilla.FIRE.inBreak && st.vanilla.DARK.inBreak ? 1 : 0);
    ark.setMetric("p1_has_cello_weak_t60", ark.hasBuff(bossUid, "weak[ep]") ? 1 : 0);
  }
  if (dt === 200) {
    // Verify Honeyberry autonomously healed Angel's DARK bar while FIRE stayed in break recovery
    const st = ark.getEpState(angelUid);
    const eA = ark.getEntity(angelUid);
    ark.setMetric("ally_dark_rem_after_medic", st ? st.vanilla.DARK.remaining : -1);
    ark.setMetric("ally_still_full_hp", eA && eA.hp === eA.maxHp ? 1 : 0);
    ark.setMetric("p1_has_nymph_t1_t200", ark.hasBuff(bossUid, "nymph_t_1[ep_damage]") ? 1 : 0);
    ark.setMetric("p1_has_cello_weak_t200", ark.hasBuff(bossUid, "weak[ep]") ? 1 : 0);
  }
  if (dt === 350) {
    // FIRE (30+300=330) has JUST finished while DARK (60+450=510) is STILL active!
    const st = ark.getEpState(bossUid);
    ark.setMetric("p1_fire_in_break_t350", st && st.vanilla.FIRE.inBreak ? 1 : 0);
    ark.setMetric("p1_fire_rem_t350", st ? st.vanilla.FIRE.remaining : -1);
    ark.setMetric("p1_dark_in_break_t350", st && st.vanilla.DARK.inBreak ? 1 : 0);
    ark.setMetric("p1_has_cello_weak_after_fire_end", ark.hasBuff(bossUid, "weak[ep]") ? 1 : 0);
    ark.setMetric("p1_has_nymph_t1_after_fire_end", ark.hasBuff(bossUid, "nymph_t_1[ep_damage]") ? 1 : 0);
  }
  if (dt === 525) {
    // DARK (60+450=510) finished 15f ago -> LAST concurrent break ended! Zero leaks allowed!
    const st = ark.getEpState(bossUid);
    ark.setMetric("p1_dark_in_break_t525", st && st.vanilla.DARK.inBreak ? 1 : 0);
    ark.setMetric("p1_dark_rem_t525", st ? st.vanilla.DARK.remaining : -1);
    ark.setMetric("p1_has_cello_weak_after_all_end", ark.hasBuff(bossUid, "weak[ep]") ? 1 : 0);
    ark.setMetric("p1_has_nymph_t1_after_all_end", ark.hasBuff(bossUid, "nymph_t_1[ep_damage]") ? 1 : 0);
  }

  // --- Phase B (Order 2: DARK ends BEFORE FIRE!) ---
  if (dt === 540) {
    // Trigger DARK (15s = 450f -> ends around dt=990)
    ark.dealElementDamage(celloUid, bossUid, ark.ElementType.DARK, 2000, false);
    ark.setMetric("p2_has_cello_weak_t540", ark.hasBuff(bossUid, "weak[ep]") ? 1 : 0);
  }
  if (dt === 780) {
    // 8s later trigger FIRE (10s = 300f -> ends around dt=1080, AFTER DARK!)
    ark.dealElementDamage(blaze2Uid, bossUid, ark.ElementType.FIRE, 2000, false);
    const st = ark.getEpState(bossUid);
    ark.setMetric("p2_both_breaking_t780",
      st && st.vanilla.FIRE.inBreak && st.vanilla.DARK.inBreak ? 1 : 0);
  }
  if (dt === 1010) {
    // DARK (540+450=990) ended FIRST while FIRE (780+300=1080) is STILL active!
    // Type-filtered cello_e_002_weak[element] MUST have already removed weak[ep]!
    const st = ark.getEpState(bossUid);
    ark.setMetric("p2_dark_in_break_t1010", st && st.vanilla.DARK.inBreak ? 1 : 0);
    ark.setMetric("p2_fire_in_break_t1010", st && st.vanilla.FIRE.inBreak ? 1 : 0);
    ark.setMetric("p2_has_cello_weak_after_dark_end", ark.hasBuff(bossUid, "weak[ep]") ? 1 : 0);
  }
  if (dt === 1100) {
    // FIRE (780+300=1080) ended -> ALL clean!
    const st = ark.getEpState(bossUid);
    ark.setMetric("p2_fire_in_break_t1100", st && st.vanilla.FIRE.inBreak ? 1 : 0);
    ark.setMetric("p2_has_cello_weak_t1100", ark.hasBuff(bossUid, "weak[ep]") ? 1 : 0);
    ark.setMetric("p2_has_nymph_t1_t1100", ark.hasBuff(bossUid, "nymph_t_1[ep_damage]") ? 1 : 0);
  }
});
"""


def build_suite1_probe_manifest() -> dict[str, Any]:
    return {
        "schema": "ark-custom-manifest-v2",
        "buffs": [
            {
                "buff_key": "cep_boss_tank",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "status_resistable": 0,
                "is_durable_buff": True,
                "attr_modifiers": [
                    {"attribute_type": 0, "formula_item": 0, "value": 5000000.0},
                    {"attribute_type": 15, "formula_item": 0, "value": 50000.0},
                ],
            },
            {
                "buff_key": "cep_boss_root",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "status_resistable": 0,
                "is_durable_buff": True,
                "abnormal_flags": [13],  # UNMOVABLE
            },
            {
                "buff_key": "cep_fodder_root",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "status_resistable": 0,
                "abnormal_flags": [13, 2, 5],  # UNMOVABLE + TARGET_FREE + INVINCIBLE
            },
        ],
        "scripts": [{"id": "verify_concurrent_ep_s1", "source": SUITE1_PROBE_JS}],
    }


def _run_suite1_once(slot: str, mode: str) -> dict[str, Any]:
    ops = [
        {"id": "char_449_glider", "phase": 2, "level": 80, "skill_index": 0},
        {"id": "char_103_angel", "phase": 2, "level": 90, "skill_index": 0},
        {"id": "char_1040_blaze2", "phase": 2, "level": 90, "skill_index": 0},
        {
            "id": "char_245_cello",
            "phase": 2,
            "level": 90,
            "skill_index": 1,  # S2 (manual) so S1's 3 auto-trigger charges don't re-break DARK right after it finishes
            "module": {"id": "uniequip_002_cello", "level": 3},
        },
        {
            "id": "char_4146_nymph",
            "phase": 2,
            "level": 90,
            "skill_index": 0,
            "module": {"id": "uniequip_002_nymph", "level": 3},
        },
    ]
    with BattleSession.start(
        stage="verify_concurrent_ep_s1",
        custom_level=CUSTOM_LEVEL,
        custom_manifest=build_suite1_probe_manifest(),
        pack_ids=["mech.concurrent_ep"],
        operators=ops,
        seed=20261230,
        headless=True,
        pause_on_start=True,
        skip_avg=True,
        trace=False,
        worker_slot=slot,
        timeout=240.0,
    ) as s:
        s.step_to(10, mode=mode, include_trace=False)
        s.set_cost(99)
        s.deploy("char_449_glider", 1, 1, "right", commit=True)
        s.deploy("char_103_angel", 1, 2, "left", commit=True)
        s.deploy("char_1040_blaze2", 5, 1, "left", commit=True)

        # Let Patriot walk to x <= 8.5 and get pinned BEFORE deploying Virtuosa/Nymph
        # so Virtuosa's passive DARK aura never triggers an early break before dt=30!
        for _ in range(30):
            s.step(frames=20, mode=mode, include_trace=False)
            snap_pin = s.custom_snapshot()
            if (snap_pin.get("script") or {}).get("metrics", {}).get("boss_pinned_frame"):
                break
        s.set_cost(99)
        s.deploy("char_245_cello", 2, 8, "up", commit=True)
        s.deploy("char_4146_nymph", 4, 8, "down", commit=True)
        s.step(frames=5, mode=mode, include_trace=False)
        snap0 = s.custom_snapshot()
        bf = int((snap0.get("script") or {}).get("metrics", {}).get("base_frame", -1))
        assert bf > 0, f"base_frame did not initialize: {snap0}"
        angel_uid = int(snap0["script"]["metrics"]["angel_uid"])

        # Step right after dt=40 to check Angel's pure-vanilla minEpRatio while FIRE breaking + 500 DARK!
        s.step_to(bf + 42, mode=mode, include_trace=False)
        ally_q = s.lua_eval(
            f"""
local um = CS.Torappu.Battle.BattleController.instance.unitManager
local a = nil
for i = 0, um.characters.count - 1 do
    if um.characters[i].instanceUid == {angel_uid} then a = um.characters[i] end
end
return '{{"ratio":' .. tostring(a.minEpRatio:AsFloat()) .. ',"epIsFull":' .. tostring(a.epIsFull) .. '}}'
""",
            raw_json=True,
        )

        # Step to end of Phase B (dt = 1120)
        s.step_to(bf + 1120, mode=mode, include_trace=False)
        snap = s.custom_snapshot()
        return {
            "ally_q": ally_q,
            "ep_system": snap.get("ep_system") or {},
            "metrics": (snap.get("script") or {}).get("metrics") or {},
            "events": (snap.get("script") or {}).get("events") or [],
            "errors": (snap.get("errors") or [])
            + ((snap.get("script") or {}).get("errors") or [])
            + ((snap.get("ep_system") or {}).get("errors") or []),
        }


def run_suite1_pure_vanilla_and_determinism() -> None:
    print("[Suite 1] Running Pure-Vanilla Coexistence (mech.concurrent_ep) + Scheme 2A + Feature #1 (w1 fast vs w2 realtime)...", flush=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_fast = pool.submit(_run_suite1_once, "w1", "fast")
        f_real = pool.submit(_run_suite1_once, "w2", "realtime")
        r_fast = f_fast.result()
        r_real = f_real.result()

    assert r_fast["errors"] == [], f"fast errors: {r_fast['errors']}"
    assert r_real["errors"] == [], f"realtime errors: {r_real['errors']}"

    ep = r_fast["ep_system"]
    m = r_fast["metrics"]
    ev = r_fast["events"]

    # 1. Pure-vanilla (ZERO custom elements!) activated declaratively via `mech.concurrent_ep` (default scope="enemies")
    assert ep.get("active") is True
    assert ep.get("registered_elements") == [], f"Expected 0 custom elements, got {ep.get('registered_elements')}"
    assert (ep.get("ep_rules") or {}).get("independent_bars") is True
    assert (ep.get("ep_rules") or {}).get("scope") == "enemies", f"Expected default scope='enemies', got {ep.get('ep_rules')}"
    assert m["ally_default_indep"] == 0, "Default mech.concurrent_ep must NOT enable coexistence on allies!"

    # 2. Non-competing accumulation + concurrent FIRE & DARK break
    assert m["p1_fire_in_break_t30"] == 1
    assert 500 < m["p1_dark_rem_after_fire_break"] < 1800, (
        f"DARK bar was wiped or untouched by FIRE break: before={m['p1_dark_before_fire']} after={m['p1_dark_rem_after_fire_break']}"
    )
    assert m["p1_both_breaking_t60"] == 1, f"FIRE & DARK did not break concurrently: {m}"
    assert ep.get("total_concurrent_vanilla_breaks", 0) >= 2

    # 3. Feature #1: Blaze2 Talent 1 triggered on FIRE AND retriggered on concurrent DARK!
    blaze_hits = [e for e in ev if e.get("ev") == "blaze2_t1_hit"]
    assert m.get("blaze2_t1_elem_hits", 0) >= 3, (
        f"Expected Blaze2 T1 resonance retrigger (>=3 hits across P1+P2), got {m.get('blaze2_t1_elem_hits')} events={blaze_hits}"
    )

    # 4. Scheme 2A Order 1 (FIRE ends FIRST while DARK active)
    assert m["p1_has_cello_weak_t60"] == 1 and m["p1_has_cello_weak_t200"] == 1
    assert m["p1_has_nymph_t1_t200"] == 1, f"Nymph T1 did not attach during DARK break: {m}"
    assert m["p1_fire_in_break_t350"] == 0 and approx(m["p1_fire_rem_t350"], 2000.0)
    assert m["p1_dark_in_break_t350"] == 1
    assert m["p1_has_cello_weak_after_fire_end"] == 1, "FIRE ending prematurely wiped Virtuosa weak[ep][inf]!"
    assert m["p1_has_nymph_t1_after_fire_end"] == 1, "FIRE ending prematurely wiped Nymph T1!"
    assert ep.get("before_finish_skipped_unfiltered", 0) >= 1
    # After DARK (last break) ends: zero leaks! (Virtuosa is basic-attacking so rem may be slightly <2000 by t525)
    assert m["p1_dark_in_break_t525"] == 0 and m["p1_dark_rem_t525"] > 1000.0, (
        f"DARK did not finish cleanly by t525: in_break={m['p1_dark_in_break_t525']} rem={m['p1_dark_rem_t525']} ev={ev}"
    )
    assert m["p1_has_cello_weak_after_all_end"] == 0, "Virtuosa weak[ep] leaked after all breaks ended!"
    assert m["p1_has_nymph_t1_after_all_end"] == 0, "Nymph T1 leaked after all breaks ended!"

    # 5. Scheme 2A Order 2 (DARK ends FIRST while FIRE active)
    assert m["p2_has_cello_weak_t540"] == 1
    assert m["p2_both_breaking_t780"] == 1
    assert m["p2_dark_in_break_t1010"] == 0 and m["p2_fire_in_break_t1010"] == 1
    assert m["p2_has_cello_weak_after_dark_end"] == 0, (
        "Virtuosa weak[ep][inf] NOT removed when DARK ended before FIRE!"
    )
    assert m["p2_fire_in_break_t1100"] == 0 and m["p2_has_cello_weak_t1100"] == 0 and m["p2_has_nymph_t1_t1100"] == 0

    # 6. Vanilla elementBreakEnd fired for all 4 breaks (FIRE, DARK, DARK, FIRE) and each refilled to 2000!
    end_evs = [e for e in ev if e.get("ev") == "boss_break_end"]
    end_names = [e["elemName"] for e in end_evs]
    assert end_names == ["FIRE", "DARK", "DARK", "FIRE"], f"Unexpected boss_break_end sequence: {end_names}"
    assert all(e["rem"] == 2000 for e in end_evs), f"Break end refill not 2000: {end_evs}"

    # 7. Pure-vanilla Medic & minEpRatio fix (defs_by_id_.empty() removed!)
    assert approx(r_fast["ally_q"]["ratio"], 0.5, 0.05) and r_fast["ally_q"]["epIsFull"] is False, (
        f"Pure-vanilla minEpRatio/epIsFull wrong while FIRE breaking + 500 DARK: {r_fast['ally_q']}"
    )
    assert m["ally_still_full_hp"] == 1 and m["ally_dark_rem_after_medic"] > 600.0, (
        f"Honeyberry failed to heal pure-vanilla DARK bar while FIRE breaking: {m}"
    )

    # 8. Strict 30Hz Determinism: w1 (fast) == w2 (realtime) 0-diff!
    assert r_fast["metrics"] == r_real["metrics"], (
        f"Determinism metric diff!\nfast={r_fast['metrics']}\nreal={r_real['metrics']}"
    )
    assert r_fast["events"] == r_real["events"], (
        f"Determinism event diff!\nfast={r_fast['events']}\nreal={r_real['events']}"
    )
    assert r_fast["ally_q"] == r_real["ally_q"], (
        f"Determinism ally_q diff!\nfast={r_fast['ally_q']}\nreal={r_real['ally_q']}"
    )

    print(
        f"[PASS] Suite 1 (Pure-Vanilla Coexistence + Scheme 2A + Feature #1 + 0-diff Determinism): "
        f"Blaze2 T1 hits={m['blaze2_t1_elem_hits']}, ends={end_names}, "
        f"skippedUnfiltered={ep['before_finish_skipped_unfiltered']}, "
        f"ally_minEpRatio={r_fast['ally_q']['ratio']:.2f}->healed={m['ally_dark_rem_after_medic']:.1f}",
        flush=True,
    )


# ============================================================================
# Suite 2: Triple Coexistence (FIRE + DARK + disorder) + External ELEMENT_FREE_ALL
#          + Pack Assembly Checks for `mech.concurrent_ep` & `ac.mod.yan_concurrent_ep`
# ============================================================================

SUITE2_PROBE_JS = r"""
/// <reference path="../native/ark-engine.d.ts" />

let bossUid = 0;
let baseFrame = -1;

ark.on("enemyBorn", (e) => {
  if (e.id === "enemy_1506_patrt" && bossUid === 0) {
    bossUid = e.uid;
    ark.addBuff(e.uid, "cep2_boss_tank", e.uid);
  }
});

ark.on("elementBreakEnd", (ent, elemId, elemName) => {
  if (!ent || ent.uid !== bossUid) return;
  ark.pushEvent({ ev: "s2_break_end", frame: ark.frame(), elemId, elemName });
});

ark.on("tick", (frame) => {
  if (baseFrame < 0) {
    if (bossUid) baseFrame = frame;
    return;
  }
  const dt = frame - baseFrame;
  if (dt === 10) {
    // Trigger FIRE (10s=300f), DARK (15s=450f), and custom disorder (10s=300f) concurrently!
    ark.dealElementDamage(bossUid, bossUid, ark.ElementType.FIRE, 2000, false);
    ark.dealCustomElementDamage(bossUid, bossUid, "disorder", 2000, false);
    ark.dealElementDamage(bossUid, bossUid, ark.ElementType.DARK, 2000, false);
    const st = ark.getEpState(bossUid);
    ark.setMetric("s2_triple_count", st ? st.activeBreaks.length : 0);
    ark.setMetric("s2_fire_brk", st && st.vanilla.FIRE.inBreak ? 1 : 0);
    ark.setMetric("s2_dark_brk", st && st.vanilla.DARK.inBreak ? 1 : 0);
    ark.setMetric("s2_disorder_brk", st && st.custom.disorder && st.custom.disorder.inBreak ? 1 : 0);
  }
  if (dt === 340) {
    // FIRE (310) & disorder (310) ended, DARK (460) STILL active!
    const st = ark.getEpState(bossUid);
    ark.setMetric("s2_t340_active_count", st ? st.activeBreaks.length : -1);
    ark.setMetric("s2_t340_dark_brk", st && st.vanilla.DARK.inBreak ? 1 : 0);
  }
  if (dt === 480) {
    // All 3 ended! Now apply external ELEMENT_FREE_ALL (flag 21) and verify BOTH vanilla & custom are blocked!
    const st = ark.getEpState(bossUid);
    ark.setMetric("s2_t480_active_count", st ? st.activeBreaks.length : -1);
    ark.addBuff(bossUid, "cep2_ext_ep_free", bossUid);
    const dealtFire = ark.dealElementDamage(bossUid, bossUid, ark.ElementType.FIRE, 800, false);
    const dealtDis = ark.dealCustomElementDamage(bossUid, bossUid, "disorder", 800, false);
    ark.setMetric("s2_ext_free_fire_dealt", dealtFire);
    ark.setMetric("s2_ext_free_disorder_dealt", dealtDis);
    const st2 = ark.getEpState(bossUid);
    ark.setMetric("s2_ext_free_fire_rem", st2 ? st2.vanilla.FIRE.remaining : -1);
    ark.setMetric("s2_ext_free_disorder_rem", st2 && st2.custom.disorder ? st2.custom.disorder.remaining : -1);
  }
});
"""


def run_suite2_triple_and_packs() -> None:
    print("[Suite 2] Running Triple Coexistence (FIRE + DARK + disorder) + External ELEMENT_FREE_ALL + Pack checks...", flush=True)

    # 1. Verify PackRegistry + LaunchAssembler for both new packs
    reg = PackRegistry.default()
    asm = LaunchAssembler(reg)
    plan_std = asm.assemble(AssemblyRequest(mode="standard", pack_refs=["mech.concurrent_ep", "mech.disorder_ep"]))
    assert plan_std.ok, f"Pack assembly failed: {plan_std.errors}"
    assert plan_std.merged_manifest_doc is not None
    assert plan_std.merged_manifest_doc.get("ep_rules", {}).get("independent_bars") is True
    assert [c["key"] for c in plan_std.merged_manifest_doc.get("custom_elements", [])] == ["disorder"]

    plan_ac = asm.assemble(AssemblyRequest(mode="autochess", pack_refs=["ac.mod.yan_concurrent_ep"]))
    assert plan_ac.ok, f"AutoChess 6-Yan pack assembly failed: {plan_ac.errors}"
    assert plan_ac.merged_manifest_doc is not None
    assert "ep_rules" not in plan_ac.merged_manifest_doc  # Does not turn on global independent_bars (3-Yan stays vanilla!)
    assert any(sc.get("id") == "ac_yan_concurrent_ep" for sc in plan_ac.merged_manifest_doc.get("scripts", []))

    # Also verify `ac.mod.yan_concurrent_ep` + `mech.disorder_ep` compose with 0 conflicts
    plan_ac_combo = asm.assemble(
        AssemblyRequest(mode="autochess", pack_refs=["ac.mod.yan_concurrent_ep", "mech.disorder_ep"])
    )
    assert plan_ac_combo.ok, f"6-Yan + disorder pack combo failed: {plan_ac_combo.errors}"

    # 2. Live 30Hz triple burst + external ELEMENT_FREE_ALL check
    probe_mf = {
        "schema": "ark-custom-manifest-v2",
        "buffs": [
            {
                "buff_key": "cep2_boss_tank",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "status_resistable": 0,
                "is_durable_buff": True,
                "abnormal_flags": [13],
                "attr_modifiers": [{"attribute_type": 0, "formula_item": 0, "value": 5000000.0}],
            },
            {
                "buff_key": "cep2_ext_ep_free",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "status_resistable": 0,
                "abnormal_flags": [21],  # ELEMENT_FREE_ALL
            },
        ],
        "scripts": [{"id": "verify_concurrent_ep_s2", "source": SUITE2_PROBE_JS}],
    }
    with BattleSession.start(
        stage="verify_concurrent_ep_s2",
        custom_level=CUSTOM_LEVEL,
        custom_manifest=probe_mf,
        pack_ids=["mech.concurrent_ep", "mech.disorder_ep"],
        operators=["能天使"],
        seed=20261231,
        headless=True,
        pause_on_start=True,
        skip_avg=True,
        trace=False,
        worker_slot="w1",
        timeout=180.0,
    ) as s:
        s.step_to(650, mode="fast", include_trace=False)
        snap = s.custom_snapshot()
        errors = (
            (snap.get("errors") or [])
            + ((snap.get("script") or {}).get("errors") or [])
            + ((snap.get("ep_system") or {}).get("errors") or [])
        )
        assert errors == [], f"Suite 2 errors: {errors}"
        m = (snap.get("script") or {}).get("metrics") or {}
        ev = (snap.get("script") or {}).get("events") or []

        assert m["s2_triple_count"] == 3 and m["s2_fire_brk"] == 1 and m["s2_dark_brk"] == 1 and m["s2_disorder_brk"] == 1, (
            f"Triple break failed: {m}"
        )
        assert m["s2_t340_active_count"] == 1 and m["s2_t340_dark_brk"] == 1, (
            f"FIRE+disorder should end before DARK: {m}"
        )
        assert m["s2_t480_active_count"] == 0, f"All 3 should be finished by t480: {m}"
        assert m["s2_ext_free_fire_dealt"] == 0 and m["s2_ext_free_disorder_dealt"] == 0, (
            f"External ELEMENT_FREE_ALL was bypassed! {m}"
        )
        assert approx(m["s2_ext_free_fire_rem"], 2000.0) and approx(m["s2_ext_free_disorder_rem"], 2000.0)
        end_names = [e["elemName"] for e in ev if e.get("ev") == "s2_break_end"]
        assert sorted(end_names) == ["DARK", "FIRE", "disorder"] and end_names[-1] == "DARK", (
            f"Unexpected triple break end order: {end_names}"
        )
        print(
            f"[PASS] Suite 2 (Triple FIRE+DARK+disorder + External ELEMENT_FREE_ALL + Packs): "
            f"end_order={end_names}",
            flush=True,
        )


# ============================================================================
# Suite 3: Deep Mechanics & Edge Cases
#   - `scope="enemies"` (enemies concurrent, allies stay vanilla competing!)
#   - `BlockElementDamage` shield preservation during concurrent break
#   - Natural EP recovery (`EP_RECOVERY_PER_SEC`) decoupling during active break
#   - `ReduceEpBreakCooldownDuration` across concurrent vanilla + custom breaks
#   - Lumen (`char_4042_lumen`) S3 SANITY stun cleanse without breaking recovery timers
#   - Patriot P1 -> Fake Death -> P2 Reborn clean state transition
# ============================================================================

SUITE3_PROBE_JS = r"""
/// <reference path="../native/ark-engine.d.ts" />

let bossUid = 0;
let angelUid = 0;
let lumenUid = 0;
let baseFrame = -1;

ark.on("characterBorn", (c) => {
  if (c.id === "char_103_angel") {
    angelUid = c.uid;
    ark.addBuff(c.uid, "cep3_ally_tank", c.uid);
  } else if (c.id === "char_4042_lumen") {
    lumenUid = c.uid;
  }
});

ark.on("enemyBorn", (e) => {
  if (e.id === "enemy_1506_patrt" && bossUid === 0) {
    bossUid = e.uid;
    ark.addBuff(e.uid, "cep3_boss_tank", e.uid);
    ark.setMetric("s3_boss_uid", bossUid);
  }
});

ark.on("elementBreakEnd", (ent, elemId, elemName) => {
  if (!ent || ent.uid !== bossUid) return;
  ark.pushEvent({ ev: "s3_boss_break_end", frame: ark.frame(), elemId, elemName });
});

ark.on("tick", (frame) => {
  if (frame === 1) {
    ark.modifyCost(99);
    return;
  }
  if (baseFrame < 0) {
    if (bossUid && angelUid && lumenUid) {
      baseFrame = frame;
      ark.setMetric("s3_base_frame", baseFrame);
      ark.setMetric("s3_angel_uid", angelUid);
    }
    return;
  }
  const dt = frame - baseFrame;

  // 3A. Scope="enemies": Ally stays vanilla competing (DARK wiped by FIRE break)!
  if (dt === 10) {
    ark.dealElementDamage(bossUid, angelUid, ark.ElementType.DARK, 500, false);
    const pre = ark.getEpState(angelUid);
    ark.setMetric("s3_ally_indep", pre && pre.independentBars ? 1 : 0);
    ark.setMetric("s3_ally_dark_pre_fire", pre ? pre.vanilla.DARK.remaining : -1);
    ark.dealElementDamage(bossUid, angelUid, ark.ElementType.FIRE, 1000, false);
    const post = ark.getEpState(angelUid);
    ark.setMetric("s3_ally_fire_brk", post && post.vanilla.FIRE.inBreak ? 1 : 0);
    ark.setMetric("s3_ally_dark_wiped_to_zero", post ? post.vanilla.DARK.remaining : -1);
  }

  // 3B. Enemy has independentBars=true: BlockElementDamage shield + natural EP recovery decoupling!
  if (dt === 20) {
    // Break FIRE on Boss, damage DARK & disorder to 1500/2000, attach 150-pt EP shield & +30/s EP recovery
    ark.dealElementDamage(angelUid, bossUid, ark.ElementType.FIRE, 2000, false);
    ark.dealElementDamage(angelUid, bossUid, ark.ElementType.DARK, 500, false);
    ark.dealCustomElementDamage(angelUid, bossUid, "disorder", 500, false);
    ark.addBuff(bossUid, "cep3_ep_shield_150", bossUid);
    ark.addBuff(bossUid, "cep3_ep_regen_30", bossUid);

    // Hit breaking FIRE with 100 dmg -> cancelled BEFORE shield loses charge (shield stays 150!)
    ark.dealElementDamage(angelUid, bossUid, ark.ElementType.FIRE, 100, false);
    // Hit non-breaking DARK with 100 dmg -> absorbed by shield (DARK stays ~1500, shield -> 50!)
    ark.dealElementDamage(angelUid, bossUid, ark.ElementType.DARK, 100, false);
    // Hit non-breaking DARK with 100 dmg -> 50 absorbed by remaining shield, 50 leaks through (DARK -> ~1450!)
    ark.dealElementDamage(angelUid, bossUid, ark.ElementType.DARK, 100, false);

    const st = ark.getEpState(bossUid);
    ark.setMetric("s3_boss_indep", st && st.independentBars ? 1 : 0);
    ark.setMetric("s3_boss_dark_after_shield", st ? st.vanilla.DARK.remaining : -1);
    ark.setMetric("s3_boss_disorder_t20", st && st.custom.disorder ? st.custom.disorder.remaining : -1);
  }

  // 3C. 150f (5.0s) later while FIRE is STILL breaking: DARK & disorder BOTH naturally recovered by ~150!
  if (dt === 170) {
    const st = ark.getEpState(bossUid);
    ark.setMetric("s3_boss_fire_still_brk_t170", st && st.vanilla.FIRE.inBreak ? 1 : 0);
    ark.setMetric("s3_boss_dark_after_regen", st ? st.vanilla.DARK.remaining : -1);
    ark.setMetric("s3_boss_disorder_after_regen", st && st.custom.disorder ? st.custom.disorder.remaining : -1);
    ark.removeBuff(bossUid, "cep3_ep_regen_30");
  }

  // 3D. ReduceEpBreakCooldownDuration across concurrent FIRE(10s) + disorder(10s) + DARK(15s)
  if (dt === 350) {
    // FIRE from t20 finished around t320 -> start fresh triple break
    ark.dealElementDamage(angelUid, bossUid, ark.ElementType.FIRE, 2000, false);
    ark.dealCustomElementDamage(angelUid, bossUid, "disorder", 2000, false);
    ark.dealElementDamage(angelUid, bossUid, ark.ElementType.DARK, 2000, false);
  }
  if (dt === 360) {
    // Reduce cooldown by 6.5s -> FIRE & disorder (total 10->3.5s = 105f -> end ~455), DARK (15->8.5s = 255f -> end ~605)
    ark.reduceEpBreakCooldown(bossUid, 6.5);
  }
  if (dt === 470) {
    const st = ark.getEpState(bossUid);
    ark.setMetric("s3_rcd_t470_fire_brk", st && st.vanilla.FIRE.inBreak ? 1 : 0);
    ark.setMetric("s3_rcd_t470_disorder_brk", st && st.custom.disorder && st.custom.disorder.inBreak ? 1 : 0);
    ark.setMetric("s3_rcd_t470_dark_brk", st && st.vanilla.DARK.inBreak ? 1 : 0);
  }
  if (dt === 625) {
    const st = ark.getEpState(bossUid);
    ark.setMetric("s3_rcd_t625_dark_brk", st && st.vanilla.DARK.inBreak ? 1 : 0);
  }

  // 3E. Lumen stun cleanse on Angel with explicit per-entity independentBars=true + concurrent SANITY + FIRE break!
  if (dt === 365) {
    ark.setIndependentEpBars(true, angelUid);
    ark.dealElementDamage(bossUid, angelUid, ark.ElementType.SANITY, 1000, false);
    ark.dealElementDamage(bossUid, angelUid, ark.ElementType.FIRE, 1000, false);
    const st = ark.getEpState(angelUid);
    ark.setMetric("s3_lumen_both_brk_t365",
      st && st.vanilla.SANITY.inBreak && st.vanilla.FIRE.inBreak ? 1 : 0);
  }
  if (dt === 410) {
    // After Lumen S3 cleanses SANITY's stun, BOTH SANITY & FIRE break timers MUST still be inBreak!
    const st = ark.getEpState(angelUid);
    ark.setMetric("s3_lumen_post_cleanse_both_brk",
      st && st.vanilla.SANITY.inBreak && st.vanilla.FIRE.inBreak ? 1 : 0);
  }
  if (dt === 632) {
    // Start fresh concurrent FIRE + DARK break on Patriot P1 right before fake-death kill at dt=640!
    ark.dealElementDamage(bossUid, bossUid, ark.ElementType.FIRE, 2000, false);
    ark.dealElementDamage(bossUid, bossUid, ark.ElementType.DARK, 2000, false);
    const st = ark.getEpState(bossUid);
    ark.setMetric("s3_pre_reborn_both_brk",
      st && st.vanilla.FIRE.inBreak && st.vanilla.DARK.inBreak ? 1 : 0);
  }
});
"""


def run_suite3_edge_cases() -> None:
    print("[Suite 3] Running Scope='enemies' + Shield + Natural Recovery + ReduceCD + Lumen Cleanse + Patriot P1->P2 Reborn...", flush=True)
    probe_mf = {
        "schema": "ark-custom-manifest-v2",
        "ep_rules": {
            "independent_bars": True,
            "concurrent_breaks": True,
            "scope": "enemies",
            "retrigger_active_break_listeners": True,
            "ui_mode": "carousel",
            "carousel_interval_frames": 45,
        },
        "buffs": [
            {
                "buff_key": "cep3_boss_tank",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "status_resistable": 0,
                "is_durable_buff": True,
                "abnormal_flags": [13],
                "attr_modifiers": [{"attribute_type": 0, "formula_item": 0, "value": 5000000.0}],
            },
            {
                "buff_key": "cep3_ally_tank",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "status_resistable": 0,
                "is_durable_buff": True,
                "attr_modifiers": [{"attribute_type": 0, "formula_item": 0, "value": 50000.0}],
            },
            {
                "buff_key": "cep3_ep_shield_150",
                "life_time_type": 1,
                "life_time": 30.0,
                "override_type": 2,
                "blackboard": [{"key": "ep_shield", "value": 150.0}],
                "events": {
                    "68": [
                        {
                            "node_type": "BlockElementDamage",
                            "fields": [
                                {"name": "_shieldByAnotherSource", "kind": "bool", "b": False},
                                {"name": "_shieldBlackboardKey", "kind": "string", "s": "ep_shield"},
                            ],
                        }
                    ]
                },
            },
            {
                "buff_key": "cep3_ep_regen_30",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "status_resistable": 0,
                "attr_modifiers": [{"attribute_type": 29, "formula_item": 0, "value": 30.0}],
            },
        ],
        "scripts": [{"id": "verify_concurrent_ep_s3", "source": SUITE3_PROBE_JS}],
    }

    with BattleSession.start(
        stage="verify_concurrent_ep_s3",
        custom_level=CUSTOM_LEVEL,
        custom_manifest=probe_mf,
        pack_ids=["mech.disorder_ep"],
        operators=[
            {"id": "char_103_angel", "phase": 2, "level": 90, "skill_index": 0},
            {"id": "char_4042_lumen", "phase": 2, "level": 90, "skill_index": 2},
        ],
        seed=20261232,
        headless=True,
        pause_on_start=True,
        skip_avg=True,
        trace=False,
        worker_slot="w1",
        timeout=180.0,
    ) as s:
        s.step_to(10, mode="fast", include_trace=False)
        s.set_cost(99)
        s.deploy("char_4042_lumen", 1, 1, "right", commit=True)
        s.deploy("char_103_angel", 1, 2, "left", commit=True)
        s.set_sp("char_4042_lumen", None)
        s.skill("char_4042_lumen")

        s.step_to(250, mode="fast", include_trace=False)
        snap0 = s.custom_snapshot()
        bf = int((snap0.get("script") or {}).get("metrics", {}).get("s3_base_frame", -1))
        boss_uid = int((snap0.get("script") or {}).get("metrics", {}).get("s3_boss_uid", 0))
        assert bf > 0 and boss_uid > 0, f"Suite 3 init failed: {snap0}"

        # Step through 3A..3E (and dt=632 concurrent break setup)
        s.step_to(bf + 640, mode="fast", include_trace=False)

        # 3F. Patriot P1 -> Real Fake Death -> P2 Reborn while FIRE + DARK are concurrently breaking!
        s.lua_eval(
            f"""
local um = CS.Torappu.Battle.BattleController.instance.unitManager
local b = nil
for i = 0, um.enemies.count - 1 do if um.enemies[i].instanceUid == {boss_uid} then b = um.enemies[i] end end
b:RemoveBuffs('cep3_boss_tank', true, true, -1, nil)
"""
        )
        s.kill(boss_uid, mode="hp_zero", skip_reborn=False)
        # Step through Patriot's ~30s fake-death kneel/reborn cleanly
        s.step(frames=950, mode="fast", include_trace=False)

        snap = s.custom_snapshot()
        errors = (
            (snap.get("errors") or [])
            + ((snap.get("script") or {}).get("errors") or [])
            + ((snap.get("ep_system") or {}).get("errors") or [])
        )
        assert errors == [], f"Suite 3 errors: {errors}"
        m = (snap.get("script") or {}).get("metrics") or {}
        ev = (snap.get("script") or {}).get("events") or []

        # 3A assertions
        assert m["s3_ally_indep"] == 0 and m["s3_boss_indep"] == 1, f"scope='enemies' failed: {m}"
        assert approx(m["s3_ally_dark_pre_fire"], 500.0) and m["s3_ally_fire_brk"] == 1
        assert approx(m["s3_ally_dark_wiped_to_zero"], 0.0, 10.0), (
            f"Ally should follow vanilla competing bars under scope='enemies': {m['s3_ally_dark_wiped_to_zero']}"
        )

        # 3B assertions (150 shield preserved on breaking FIRE hit, then absorbs 150 of 200 DARK -> 1450!)
        assert approx(m["s3_boss_dark_after_shield"], 1450.0, 5.0), (
            f"BlockElementDamage shield preservation failed (expected ~1450): {m['s3_boss_dark_after_shield']}"
        )

        # 3C assertions (both DARK & disorder recovered ~+150 over 5s while FIRE was breaking!)
        assert m["s3_boss_fire_still_brk_t170"] == 1
        assert m["s3_boss_dark_after_regen"] > m["s3_boss_dark_after_shield"] + 120.0, (
            f"DARK natural EP recovery blocked during FIRE break: {m['s3_boss_dark_after_shield']} -> {m['s3_boss_dark_after_regen']}"
        )
        assert m["s3_boss_disorder_after_regen"] > m["s3_boss_disorder_t20"] + 120.0, (
            f"disorder natural EP recovery blocked during FIRE break: {m['s3_boss_disorder_t20']} -> {m['s3_boss_disorder_after_regen']}"
        )

        # 3D assertions (ReduceEpBreakCooldownDuration shortened FIRE & disorder to <120f, DARK to ~255f)
        assert m["s3_rcd_t470_fire_brk"] == 0 and m["s3_rcd_t470_disorder_brk"] == 0 and m["s3_rcd_t470_dark_brk"] == 1, (
            f"ReduceEpBreakCooldown timing mismatch at t470: {m}"
        )
        assert m["s3_rcd_t625_dark_brk"] == 0, f"DARK did not finish after ReduceEpBreakCooldown by t625: {m}"

        # 3E & 3F assertions (Lumen cleanse + Patriot P1->P2 fake-death reborn)
        assert m["s3_lumen_both_brk_t365"] == 1 and m["s3_lumen_post_cleanse_both_brk"] == 1, (
            f"Lumen cleanse disrupted concurrent SANITY+FIRE break timers: {m}"
        )
        assert m["s3_pre_reborn_both_brk"] == 1, f"Pre-reborn concurrent break setup failed: {m}"

        end_names = [e["elemName"] for e in ev if e.get("ev") == "s3_boss_break_end"]
        assert "FIRE" in end_names and "DARK" in end_names and "disorder" in end_names, (
            f"Missing s3_boss_break_end entries: {end_names}"
        )
        print(
            f"[PASS] Suite 3 (Scope='enemies' + Shield 1450 + Regen DARK={m['s3_boss_dark_after_regen']:.0f}/"
            f"disorder={m['s3_boss_disorder_after_regen']:.0f} + ReduceCD + Lumen + Patriot FakeDeath Reborn 0 errors)",
            flush=True,
        )


# ============================================================================
# Suite 4: Real GUI Giant Boss HUD (`UIEnemyGiantBossInfoPanel._UpdateEp`) + Carousel
# ============================================================================

def run_suite4_gui_giant_boss_carousel() -> None:
    print("[Suite 4] Running Real GUI Giant Boss HUD (`UIEnemyGiantBossInfoPanel._UpdateEp` on SV-9 Quintus) + Carousel...", flush=True)
    probe_js = r"""
let bossUid = 0;
let triggered = false;
ark.on("enemyBorn", (e) => {
  if (e.id === "enemy_1521_dslily" && bossUid === 0) {
    bossUid = e.uid;
    ark.addBuff(e.uid, "cep4_boss_tank", e.uid);
    ark.setMetric("s4_boss_uid", bossUid);
  }
});
ark.on("tick", () => {
  if (bossUid && !triggered) {
    triggered = true;
    ark.dealElementDamage(bossUid, bossUid, ark.ElementType.FIRE, 2000, false);
    ark.dealCustomElementDamage(bossUid, bossUid, "disorder", 2000, false);
    ark.dealElementDamage(bossUid, bossUid, ark.ElementType.DARK, 2000, false);
  }
});
"""
    probe_mf = {
        "schema": "ark-custom-manifest-v2",
        "buffs": [
            {
                "buff_key": "cep4_boss_tank",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "status_resistable": 0,
                "attr_modifiers": [{"attribute_type": 0, "formula_item": 0, "value": 5000000.0}],
            }
        ],
        "scripts": [{"id": "verify_concurrent_ep_s4", "source": probe_js}],
    }
    with BattleSession.start(
        stage="SV-9",
        custom_manifest=probe_mf,
        pack_ids=["mech.concurrent_ep", "mech.disorder_ep"],
        operators=["能天使"],
        seed=20261233,
        headless=False,
        window_size=(1280, 720),
        pause_on_start=True,
        skip_avg=True,
        trace=False,
        worker_slot="w1",
        timeout=180.0,
    ) as s:
        # Advance until Giant Boss Quintus spawns + attaches UIEnemyGiantBossInfoPanel
        for _ in range(15):
            s.step(frames=20, mode="fast", include_trace=False)
            snap0 = s.custom_snapshot()
            if (snap0.get("script") or {}).get("metrics", {}).get("s4_boss_uid"):
                break

        # Sample UIEnemyGiantBossInfoPanel._epSlider.m_elementType across 4+ carousel intervals (45f each)
        observed_types: list[int] = []
        for _ in range(14):
            s.step(frames=18, mode="fast", include_trace=False)
            res = s.lua_eval(
                r"""
xlua.private_accessible(CS.Torappu.Battle.UI.UIEnemyGiantBossInfoPanel)
xlua.private_accessible(CS.Torappu.Battle.UI.UIFollowEpSlider)
local panels = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.UI.UIEnemyGiantBossInfoPanel))
local t = -1
if panels and panels.Length > 0 then
    for i = 0, panels.Length - 1 do
        local p = panels[i]
        if p.isAttached and p._epSlider then
            t = p._epSlider.m_elementType:GetHashCode()
            break
        end
    end
end
return '{"elemType":' .. tostring(t) .. ',"panelCnt":' .. tostring(panels and panels.Length or 0) .. '}'
""",
                raw_json=True,
            )
            et = int(res.get("elemType", -1))
            if et > 0 and (not observed_types or observed_types[-1] != et):
                observed_types.append(et)

        snap = s.custom_snapshot()
        ep = snap.get("ep_system") or {}
        errors = (
            (snap.get("errors") or [])
            + ((snap.get("script") or {}).get("errors") or [])
            + (ep.get("errors") or [])
        )
        assert errors == [], f"Suite 4 GUI errors: {errors}"
        assert ep.get("giant_boss_hud_updates", 0) > 0, (
            f"GiantBossInfoPanel._UpdateEp hook never fired! ep={ep}"
        )
        unique_types = sorted(set(observed_types))
        assert len(unique_types) >= 2 and 7 in unique_types, (
            f"Expected carousel rotation across vanilla (3/4) + custom disorder (7), got seq={observed_types}"
        )
        print(
            f"[PASS] Suite 4 (Real GUI Giant Boss HUD + Carousel on SV-9 Quintus): "
            f"giant_boss_hud_updates={ep['giant_boss_hud_updates']}, observed_carousel_seq={observed_types}",
            flush=True,
        )


def main() -> int:
    suites = set(sys.argv[1:]) or {"1", "2", "3", "4"}
    if "1" in suites:
        run_suite1_pure_vanilla_and_determinism()
    if "2" in suites:
        run_suite2_triple_and_packs()
    if "3" in suites:
        run_suite3_edge_cases()
    if "4" in suites:
        run_suite4_gui_giant_boss_carousel()
    print(f"\nALL SELECTED CONCURRENT EP VERIFICATION SUITES ({sorted(suites)}) PASSED!", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
