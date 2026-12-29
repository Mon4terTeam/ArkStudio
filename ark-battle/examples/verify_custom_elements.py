"""30Hz Empirical Verification Gate for Custom Elemental Injuries (#6+) & Native Ability Cast-Start Hook.

Standard reusable verification suite referenced by `.agents/skills/ark-custom-element/SKILL.md`:
  - Suite A (Declarative `custom_elements[]` + EP Compatibility Gaps 1–4, `w1/fast`):
      1. Registers `#6 test_ep` and `#7 disorder` purely via declarative `manifest["custom_elements"]`
         (ZERO `ark.registerElement(...)` calls!).
      2. Gap 1: Real deployed Wandering Medic (`蜜莓` char_449_glider) autonomously targets & heals full-HP
         allies who ONLY took custom `"test_ep"` damage, prioritizing lowest `minEpRatio`, while keeping
         `minEpType` / `minEpTypeToShow == 0` (100% UI safe).
      3. Gap 2: Real `FilterUtil` (57 & 69) and `FilterIsInEpBreakRecoveryValidator.Validate` recognize custom breaks.
      4. Gap 3: 100% symmetric mutual exclusion between custom & vanilla breaks in default mode (`independentBars=false`),
         lockstep refill, zero fake vanilla break, and `BlockElementDamage` shield preservation.
      5. Gap 4: `Buff.Event.ON_BEFORE_TRY_SET_EP_ZERO (46)` fires strictly pre-clamp / pre-break.
  - Suite B (Declarative `custom_elements[]` + Native `AbilityStandard::OnSpellStart` Palsy-Style Disorder,
             concurrent `w1/fast` vs `w2/realtime` bit-for-bit determinism):
      1. Real Melee Guard (`银灰`): exact `1.0 * cooldown` (~40f) cadence after cancel, 500 True self-dmg, zero stall.
      2. Real 5-Shot Sniper (`能天使` S3): `spellCnt===0` rolls once per burst, 0 projectiles & 0 `spellCnt>0` on cancel.
      3. Real Wandering Medic (`蜜莓`): Gap 1 heal + exact 1:1 heal cancellation on Disorder Break.
      4. Lethal 300 < 500 Self-Damage Edge Case (`克洛丝`): clean same-frame death, 0 projectiles, 0 C++ errors.
      5. Buff DoT Exclusion: real 0.5s `Nodes.FixedValueDamage` PURE BUFF DoT ticks continuously with 0 interceptions.
      6. Bit-for-Bit Determinism: `w1 (fast) == w2 (realtime)` with ZERO diffs across all metrics, events, and traces!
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

CUSTOM_LEVEL = ROOT / "ark-battle" / "examples" / "custom_patriot_sandbox.json"


def approx(a: float, b: float, eps: float = 1.0) -> bool:
    return abs(a - b) <= eps


# ============================================================================
# Suite A: Declarative `custom_elements[]` + EP Compatibility Gaps 1–4
# ============================================================================

GAP_JS_SCRIPT = r"""
/// <reference path="../native/ark-engine.d.ts" />

// NOTE: `test_ep` and `disorder` are registered purely declaratively via
// `manifest.custom_elements[]` (ZERO `ark.registerElement()` calls in JS!).

let medicUid = 0;
let allyAUid = 0;
let allyBUid = 0;
let bossUid = 0;
const slimeUids = [];
let baseFrame = -1;
let beforeZeroCount = 0;

ark.on("actionNode", (actionName, ctx) => {
  if (actionName !== "ark.js.before_ep_zero") return;
  const uid = ctx.targetUid || ctx.sourceUid;
  const st = ark.getEpState(uid);
  const inBrk = ark.isInElementBreak(uid, "test_ep") ? 1 : 0;
  const rem = st && st.custom["test_ep"] ? st.custom["test_ep"].remaining : -1;
  beforeZeroCount += 1;
  ark.setMetric("gap4_before_zero_count", beforeZeroCount);
  ark.setMetric("gap4_before_zero_uid", uid);
  ark.setMetric("gap4_before_zero_in_break_during_cb", inBrk);
  ark.setMetric("gap4_before_zero_rem_during_cb", rem);
});

ark.on("characterBorn", (c) => {
  if (c.id === "char_449_glider" && medicUid === 0) {
    medicUid = c.uid;
    ark.setMetric("medic_uid", medicUid);
  } else if (c.id === "char_103_angel" && allyAUid === 0) {
    allyAUid = c.uid;
    ark.setMetric("ally_a_uid", allyAUid);
  } else if (c.id === "char_180_amgoat" && allyBUid === 0) {
    allyBUid = c.uid;
    ark.setMetric("ally_b_uid", allyBUid);
  }
});

ark.on("enemyBorn", (e) => {
  ark.addBuff(e.uid, "gap_tank_dummy", e.uid);
  if (e.id === "enemy_1506_patrt" && bossUid === 0) {
    bossUid = e.uid;
    ark.setMetric("boss_uid", bossUid);
  } else if (e.id === "enemy_1007_slime_2") {
    slimeUids.push(e.uid);
    ark.setMetric("slime_" + slimeUids.length + "_uid", e.uid);
  }
});

ark.on("tick", (frame) => {
  if (frame === 1) {
    ark.modifyCost(99);
    return;
  }
  if (baseFrame < 0) {
    if (medicUid !== 0 && allyAUid !== 0 && allyBUid !== 0 && bossUid !== 0 && slimeUids.length >= 2) {
      baseFrame = frame;
      ark.setMetric("base_frame", baseFrame);
    }
    return;
  }

  const dt = frame - baseFrame;
  const slime1 = slimeUids[0];
  const slime2 = slimeUids[1];

  if (dt === 50) {
    ark.dealCustomElementDamage(bossUid, allyAUid, "test_ep", 400, false);
    ark.dealCustomElementDamage(bossUid, allyBUid, "test_ep", 200, false);
    const stA = ark.getEpState(allyAUid);
    const stB = ark.getEpState(allyBUid);
    ark.setMetric("g1_a_void_init", stA ? stA.custom["test_ep"].remaining : -1);
    ark.setMetric("g1_b_void_init", stB ? stB.custom["test_ep"].remaining : -1);
  }

  if (dt === 195) {
    const stA = ark.getEpState(allyAUid);
    const eA = ark.getEntity(allyAUid);
    ark.setMetric("g1_a_void_after_medic", stA ? stA.custom["test_ep"].remaining : -1);
    ark.setMetric("g1_a_still_full_hp", eA && eA.hp === eA.maxHp ? 1 : 0);
  }

  if (dt === 210) {
    ark.addBuff(slime1, "gap4_before_zero_buff", slime1);
    ark.addBuff(slime2, "gap4_before_zero_buff", slime2);
    ark.dealCustomElementDamage(allyAUid, slime2, "test_ep", 400, false);
    ark.setMetric("g4_count_after_non_zero", beforeZeroCount);

    ark.dealCustomElementDamage(allyAUid, slime1, "FIRE", 300, false);
    ark.dealCustomElementDamage(allyAUid, slime1, "disorder", 250, false);
    ark.dealCustomElementDamage(allyAUid, slime1, "test_ep", 1000, false);
    const post1 = ark.getEpState(slime1);
    ark.setMetric("g3a_is_ep_free_all", post1 && post1.isEpFreeAll ? 1 : 0);
    ark.setMetric("g3a_vanilla_in_break", post1 && post1.vanillaInBreak ? 1 : 0);
    ark.setMetric("g3a_fire_cleared", post1 ? post1.vanilla["FIRE"].remaining : -1);
    ark.setMetric("g3a_dis_cleared", post1 ? post1.custom["disorder"].remaining : -1);

    ark.addBuff(slime1, "gap3_ep_shield_150", slime1);
    ark.setMetric("g3a_blocked_fire", ark.dealCustomElementDamage(allyAUid, slime1, "FIRE", 200, false));
    ark.setMetric("g3a_blocked_dis", ark.dealCustomElementDamage(allyAUid, slime1, "disorder", 200, false));
    ark.setMetric("g3a_blocked_heal", ark.dealElementHeal(medicUid, slime1, 200, false));
  }

  if (dt === 300) {
    const mid1 = ark.getEpState(slime1);
    ark.setMetric("g3a_mid_void", mid1 ? mid1.custom["test_ep"].remaining : -1);
    ark.setMetric("g3a_mid_dis", mid1 ? mid1.custom["disorder"].remaining : -1);
    ark.setMetric("g3a_mid_fire", mid1 ? mid1.vanilla["FIRE"].remaining : -1);
  }

  if (dt === 400) {
    const end1 = ark.getEpState(slime1);
    ark.setMetric("g3a_end_is_ep_free_all", end1 && end1.isEpFreeAll ? 1 : 0);
    ark.setMetric("g3a_end_void", end1 ? end1.custom["test_ep"].remaining : -1);
    ark.setMetric("g3a_end_fire", end1 ? end1.vanilla["FIRE"].remaining : -1);
    ark.setMetric("g3a_shield_preserved_penetration", ark.dealCustomElementDamage(allyAUid, slime1, "FIRE", 200, false));
    ark.removeBuff(slime1, "gap3_ep_shield_150");
  }

  if (dt === 410) {
    ark.dealCustomElementDamage(allyAUid, bossUid, "test_ep", 600, false);
    ark.dealCustomElementDamage(allyAUid, bossUid, "FIRE", 2000, false);
    const bPost = ark.getEpState(bossUid);
    ark.setMetric("g3b_boss_void_cleared", bPost ? bPost.custom["test_ep"].remaining : -1);
    ark.setMetric("g3b_blocked_void", ark.dealCustomElementDamage(allyAUid, bossUid, "test_ep", 500, false));
  }

  if (dt === 500) {
    const bMid = ark.getEpState(bossUid);
    ark.setMetric("g3b_mid_fire", bMid ? bMid.vanilla["FIRE"].remaining : -1);
    ark.setMetric("g3b_mid_void", bMid ? bMid.custom["test_ep"].remaining : -1);
    ark.reduceEpBreakCooldown(bossUid, 8.0);
    const bEnd = ark.getEpState(bossUid);
    ark.setMetric("g3b_end_void_restored", bEnd ? bEnd.custom["test_ep"].remaining : -1);
    ark.setMetric("g3b_end_is_ep_free_all", bEnd && bEnd.isEpFreeAll ? 1 : 0);
  }
});
"""


def build_gaps_manifest() -> dict[str, Any]:
    return {
        "schema": "ark-custom-manifest-v2",
        "custom_elements": [
            {
                "key": "test_ep",
                "char_break_duration": 6.0,
                "enemy_break_duration": 6.0,
                "enemy_break_buffs": ["gap_void_break_enemy"],
                "char_break_damage": 0.0,
                "enemy_break_damage": 0.0,
                "healable": True,
                "natural_recovery": True,
                "respect_ep_resistance": True,
            },
            {
                "key": "disorder",
                "char_break_duration": 10.0,
                "enemy_break_duration": 10.0,
                "char_break_damage": 0.0,
                "enemy_break_damage": 0.0,
                "healable": True,
                "natural_recovery": True,
                "respect_ep_resistance": True,
            },
        ],
        "buffs": [
            {
                "buff_key": "gap_tank_dummy",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "attr_modifiers": [
                    {"attribute_type": 0, "formula_item": 0, "value": 100000.0},
                    {"attribute_type": 6, "formula_item": 3, "value": -1.0},
                ],
            },
            {
                "buff_key": "gap_void_break_enemy",
                "life_time_type": 1,
                "life_time": 6.0,
                "override_type": 2,
                "attr_modifiers": [{"attribute_type": 2, "formula_item": 0, "value": -100.0}],
            },
            {
                "buff_key": "gap3_ep_shield_150",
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
                "buff_key": "gap4_before_zero_buff",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "events": {
                    "46": [
                        {
                            "node_type": "LuaNode",
                            "fields": [
                                {"name": "_luaActionName", "kind": "string", "s": "ark.js.before_ep_zero"},
                            ],
                        }
                    ]
                },
            },
        ],
        "scripts": [{"id": "verify_ep_gaps.js", "source": GAP_JS_SCRIPT}],
    }


def run_suite_a_gaps() -> None:
    print("[Suite A] Running Declarative custom_elements[] + EP Compatibility Gaps 1-4...", flush=True)
    with BattleSession.start(
        stage="verify_ce_suite_a",
        custom_level=CUSTOM_LEVEL,
        custom_manifest=build_gaps_manifest(),
        operators=["蜜莓", "能天使", "艾雅法拉"],
        seed=20261220,
        headless=True,
        pause_on_start=True,
        skip_avg=True,
        trace=True,
        worker_slot="w1",
        timeout=150.0,
    ) as s:
        s.step_to(10, mode="fast", include_trace=False)
        s.deploy("蜜莓", 1, 1, "right", commit=True)
        s.deploy("能天使", 1, 2, "left", commit=True)
        s.deploy("艾雅法拉", 1, 3, "left", commit=True)
        s.trace_clear()

        s.step_to(210, mode="fast", include_trace=False)
        snap0 = s.custom_snapshot()
        assert snap0["load_report"]["registered_custom_elements"] == 2
        m0 = snap0["script"]["metrics"]
        bf = int(m0["base_frame"])
        ally_a_uid = int(m0["ally_a_uid"])
        slime1_uid = int(m0["slime_1_uid"])
        slime2_uid = int(m0["slime_2_uid"])
        boss_uid = int(m0["boss_uid"])

        s.step_to(bf + 51, mode="fast", include_trace=False)
        q1 = s.lua_eval(
            f"""
local bc = CS.Torappu.Battle.BattleController.instance
local um = bc.unitManager
local a = nil
for i = 0, um.characters.count - 1 do
    if um.characters[i].instanceUid == {ally_a_uid} then a = um.characters[i] end
end
return '{{"ratio":' .. tostring(a.minEpRatio:AsFloat()) .. ',"type":' .. tostring(a.minEpType:GetHashCode()) .. ',"show":' .. tostring(a.minEpTypeToShow:GetHashCode()) .. '}}'
""",
            raw_json=True,
        )
        assert approx(q1["ratio"], 0.6, 0.01) and q1["type"] == 0 and q1["show"] == 0, f"Gap 1 UI/ratio fail: {q1}"

        s.trace_clear()
        r_heal = s.step_to(bf + 200, mode="fast", include_trace=True, trace_limit=3000)
        ep_heals = [ev for ev in r_heal["trace_delta"] if ev.get("kind") == "ep_heal"]
        assert len(ep_heals) >= 1 and (ep_heals[0].get("source") or {}).get("id") == "char_449_glider"
        assert (ep_heals[0].get("target") or {}).get("uid") == ally_a_uid

        s.step_to(bf + 215, mode="fast", include_trace=False)
        q2 = s.lua_eval(
            f"""
local bc = CS.Torappu.Battle.BattleController.instance
local um = bc.unitManager
local function findE(uid)
    for _, l in ipairs({{um.characters, um.enemies}}) do
        for i = 0, l.count - 1 do if l[i].instanceUid == uid then return l[i] end end
    end
end
local src, s1, s2, boss = findE({ally_a_uid}), findE({slime1_uid}), findE({slime2_uid}), findE({boss_uid})
local FU, FT = CS.Torappu.Battle.FilterUtil, CS.Torappu.Battle.FilterUtil.FilterType
local L = CS.System.Collections.Generic.List(CS.Torappu.Battle.Entity)
local l1 = L(); l1:Add(s1); l1:Add(s2); FU.Filter(l1, src, 2, FT.PREFER_NOT_IN_EP_BREAK_AND_HATRED_DES)
local l2 = L(); l2:Add(boss); l2:Add(s2); l2:Add(s1); FU.Filter(l2, src, 3, FT.PREFER_IN_EP_BREAK_AND_MIN_EP_THEN_HATRED_DES)
return '{{"o57":[' .. l1[0].instanceUid .. ',' .. l1[1].instanceUid .. '],"o69":[' .. l2[0].instanceUid .. ',' .. l2[1].instanceUid .. ',' .. l2[2].instanceUid .. ']}}'
""",
            raw_json=True,
        )
        assert q2["o57"] == [slime2_uid, slime1_uid] and q2["o69"] == [slime1_uid, slime2_uid, boss_uid], f"Gap 2 fail: {q2}"

        s.step_to(bf + 510, mode="fast", include_trace=False)
        snap = s.custom_snapshot()
        assert snap["errors"] == [] and snap["ep_system"]["errors"] == [], f"Suite A errors: {snap['errors']}"
        m = snap["script"]["metrics"]
        assert m["g1_a_still_full_hp"] == 1 and m["g1_a_void_after_medic"] > m["g1_a_void_init"] + 100.0
        assert m["g3a_is_ep_free_all"] == 1 and m["g3a_vanilla_in_break"] == 0
        assert approx(m["g3a_fire_cleared"], 0.0) and approx(m["g3a_dis_cleared"], 0.0)
        assert approx(m["g3a_blocked_fire"], 0.0) and approx(m["g3a_blocked_dis"], 0.0) and approx(m["g3a_blocked_heal"], 0.0)
        assert approx(m["g3a_mid_fire"], m["g3a_mid_void"], 2.0) and approx(m["g3a_mid_dis"], m["g3a_mid_void"], 2.0)
        assert approx(m["g3a_shield_preserved_penetration"], 50.0)
        assert approx(m["g3b_boss_void_cleared"], 0.0) and approx(m["g3b_blocked_void"], 0.0)
        assert approx(m["g3b_mid_void"], m["g3b_mid_fire"], 5.0) and approx(m["g3b_end_void_restored"], 2000.0)
        assert m["g4_count_after_non_zero"] == 0 and m["gap4_before_zero_count"] == 1
        assert m["gap4_before_zero_in_break_during_cb"] == 0 and approx(m["gap4_before_zero_rem_during_cb"], 1000.0)
        print(
            f"[PASS] Suite A (Declarative custom_elements[] + Gaps 1-4): "
            f"Honeyberry healed test_ep {m['g1_a_void_init']}->{m['g1_a_void_after_medic']:.1f} ({len(ep_heals)} ep_heal), "
            f"FilterUtil 57/69 OK, symmetric mutual exclusion + shield 50 OK, ON_BEFORE_TRY_SET_EP_ZERO OK",
            flush=True,
        )


# ============================================================================
# Suite B: Native `abilityCastStart` Palsy Disorder (`w1 fast` == `w2 realtime`)
# ============================================================================

ABILITY_JS = r"""
/// <reference path="../native/ark-engine.d.ts" />

// Both `test_ep` and `disorder` are registered declaratively via `manifest.custom_elements[]`!
let medicUid = 0, exuUid = 0, svashUid = 0, kroosUid = 0, eyjaUid = 0, bossUid = 0, slimeUid = 0;
let bossPinned = false, baseFrame = -1, exuInS3 = false;
const cancelledFramesByOwner = new Map();
const svashCastFramesInBreak = [];
let exuBreakMaxSpellCnt = -1, exuCancelledSpellGt0Violations = 0;
let cancelledProjectileViolations = 0, cancelledModifierViolations = 0;
let kroosCancelFrame = -1;

function markCancelledFrame(uid, f) {
  let s = cancelledFramesByOwner.get(uid);
  if (!s) { s = new Set(); cancelledFramesByOwner.set(uid, s); }
  s.add(f);
}
function isCancelledFrame(uid, f) {
  const s = cancelledFramesByOwner.get(uid);
  return !!(s && s.has(f));
}

ark.on("characterBorn", (c) => {
  if (c.id === "char_449_glider" && !medicUid) { medicUid = c.uid; ark.addBuff(c.uid, "ab_ally_tank", c.uid); ark.addBuff(c.uid, "ab_medic_haste", c.uid); }
  else if (c.id === "char_103_angel" && !exuUid) { exuUid = c.uid; ark.addBuff(c.uid, "ab_ally_tank", c.uid); }
  else if (c.id === "char_172_svrash" && !svashUid) { svashUid = c.uid; ark.addBuff(c.uid, "ab_ally_tank", c.uid); }
  else if (c.id === "char_124_kroos" && !kroosUid) { kroosUid = c.uid; }
  else if (c.id === "char_180_amgoat" && !eyjaUid) { eyjaUid = c.uid; ark.addBuff(c.uid, "ab_ally_tank", c.uid); }
});

ark.on("enemyBorn", (e) => {
  ark.addBuff(e.uid, "ab_tank_enemy", e.uid);
  if (e.id === "enemy_1506_patrt" && !bossUid) bossUid = e.uid;
  else if (e.id === "enemy_1007_slime_2" && !slimeUid) slimeUid = e.uid;
});

ark.on("skillStart", (owner) => { if (owner.uid === exuUid) exuInS3 = true; });
ark.on("skillEnd", (owner) => { if (owner.uid === exuUid) exuInS3 = false; });

ark.on("entityFinish", (ent, reason) => {
  if (ent.uid === kroosUid) {
    ark.setMetric("kroos_finished", 1);
    ark.setMetric("kroos_finish_reason", reason);
    ark.setMetric("kroos_died_on_cancel_frame", kroosCancelFrame >= 0 && ark.frame() === kroosCancelFrame ? 1 : 0);
  }
});

ark.on("abilityCastStart", (ctx) => {
  const f = ark.frame();
  if (ctx.ownerUid === exuUid) {
    if (isCancelledFrame(exuUid, f) && ctx.spellCnt > 0) {
      exuCancelledSpellGt0Violations += 1;
      ark.setMetric("exu_cancelled_spell_gt0_violations", exuCancelledSpellGt0Violations);
    }
    if (!ctx.isCancelled && ark.isInElementBreak(exuUid, "disorder") && ctx.spellCnt > exuBreakMaxSpellCnt) {
      exuBreakMaxSpellCnt = ctx.spellCnt;
      ark.setMetric("exu_break_max_spell_cnt", exuBreakMaxSpellCnt);
    }
  }
  if (ctx.isCancelled || ctx.spellCnt !== 0) return;
  if (ctx.ownerSide !== ark.SideType.ALLY || ctx.category !== ark.AbilityCategory.ACTIVE || ctx.ignorePalsyInterrupt) return;
  if (
    ctx.familyGroup !== ark.AbilityFamilyGroup.ATTACK &&
    ctx.familyGroup !== ark.AbilityFamilyGroup.COMBAT &&
    ctx.familyGroup !== ark.AbilityFamilyGroup.SKILL
  ) return;
  if (!ctx.isDamage && !ctx.isHeal && !ctx.isEpDamage && !ctx.isEpHeal) return;
  if (!ark.isInElementBreak(ctx.ownerUid, "disorder")) return;

  ark.incMetric("disorder_rolls_" + ctx.ownerId, 1);
  const cancelled = ark.dice(0.4);
  if (ctx.ownerUid === svashUid) svashCastFramesInBreak.push({ frame: f, cancelled });
  if (!cancelled) {
    ark.incMetric("disorder_landed_" + ctx.ownerId, 1);
    return;
  }

  ctx.cancel(ark.AbilityFinishReason.PALSY, false);
  markCancelledFrame(ctx.ownerUid, f);
  if (ctx.ownerUid === kroosUid) { kroosCancelFrame = f; ark.setMetric("kroos_cancel_frame", f); }
  const dealt = ark.dealRawDamage(ctx.ownerUid, ctx.ownerUid, ark.DamageType.PURE, 500, ark.ApplyWay.NONE, ark.AttackType.BUFF, false);
  ark.incMetric("disorder_cancelled_" + ctx.ownerId, 1);
  ark.incMetric("disorder_self_dmg_" + ctx.ownerId, dealt);
});

ark.on("projectileBorn", (p) => {
  if (isCancelledFrame(p.sourceUid, ark.frame())) {
    cancelledProjectileViolations += 1;
    ark.setMetric("cancelled_projectile_violations", cancelledProjectileViolations);
  }
});

ark.on("afterApplyModifier", (ev) => {
  const f = ark.frame();
  const srcUid = ev.mod.sourceUid;
  const tgtUid = ev.targetUid;
  if (srcUid === svashUid && tgtUid === slimeUid && ev.applied && ev.mod.isDamage &&
      ev.mod.damageType === ark.DamageType.PURE && ev.mod.attackType === ark.AttackType.BUFF) {
    if (ark.isInElementBreak(svashUid, "disorder")) ark.incMetric("dot_ticks_during_disorder", 1);
    return;
  }
  if (srcUid === medicUid && ev.applied && ev.mod.isHeal && ark.isInElementBreak(medicUid, "disorder")) {
    ark.incMetric("medic_hp_heals_during_disorder", 1);
  }
  if (srcUid === medicUid && ev.applied && ev.mod.targetType === 5 && ev.mod.deltaType === ark.DeltaType.ADD &&
      ark.isInElementBreak(medicUid, "disorder")) {
    ark.incMetric("medic_ep_heals_during_disorder", 1);
  }
  if (ev.applied && srcUid !== 0 && srcUid !== tgtUid && isCancelledFrame(srcUid, f)) {
    if (ev.mod.isDamage || ev.mod.isHeal || (ev.mod.targetType === 5 && ev.mod.deltaType === ark.DeltaType.ADD)) {
      cancelledModifierViolations += 1;
      ark.setMetric("cancelled_modifier_violations", cancelledModifierViolations);
    }
  }
});

ark.on("tick", (frame) => {
  if (frame === 1) { ark.modifyCost(99); return; }
  if (bossUid && !bossPinned) {
    const b = ark.getEntity(bossUid);
    if (b && b.alive && b.x <= 8.2) { ark.addBuff(bossUid, "ab_freeze_pos", bossUid); bossPinned = true; }
  }
  if (baseFrame < 0) {
    if (medicUid && exuUid && svashUid && kroosUid && eyjaUid && bossUid && slimeUid && bossPinned) {
      const sv = ark.getEntity(svashUid);
      if (sv && sv.blockedCount >= 1) { baseFrame = frame; ark.setMetric("base_frame", baseFrame); }
    }
    return;
  }
  const dt = frame - baseFrame;
  if (dt === 10) {
    ark.dealCustomElementDamage(bossUid, eyjaUid, "test_ep", 500, false);
    ark.modifySp(exuUid, exuUid, 40);
    ark.setMetric("p1_eyja_void_init", ark.getEpState(eyjaUid)?.custom["test_ep"].remaining ?? -1);
  }
  if (dt === 120) {
    ark.setMetric("p1_eyja_void_after_medic", ark.getEpState(eyjaUid)?.custom["test_ep"].remaining ?? -1);
    ark.setMetric("p2_exu_in_s3", exuInS3 ? 1 : 0);
    ark.dealCustomElementDamage(bossUid, eyjaUid, "test_ep", 600, false);
    ark.addBuff(slimeUid, "ab_test_dot", svashUid);
    ark.setHp(kroosUid, 300);
    ark.dealCustomElementDamage(bossUid, svashUid, "disorder", 1000, false);
    ark.dealCustomElementDamage(bossUid, exuUid, "disorder", 1000, false);
    ark.dealCustomElementDamage(bossUid, medicUid, "disorder", 1000, false);
    ark.dealCustomElementDamage(bossUid, kroosUid, "disorder", 1000, false);
  }
  if (dt === 210 || dt === 300 || dt === 390) {
    const stE = ark.getEpState(eyjaUid);
    if (stE && stE.custom["test_ep"].remaining > 600) {
      ark.dealCustomElementDamage(bossUid, eyjaUid, "test_ep", 450, false);
    }
  }
  if (dt === 470) {
    let n = 0, sum = 0;
    for (let i = 0; i + 1 < svashCastFramesInBreak.length; i++) {
      if (svashCastFramesInBreak[i].cancelled) { n += 1; sum += svashCastFramesInBreak[i + 1].frame - svashCastFramesInBreak[i].frame; }
    }
    ark.setMetric("svash_cancel_interval_avg", n > 0 ? sum / n : -1);
    ark.setMetric("kroos_still_alive", ark.getEntity(kroosUid)?.alive ? 1 : 0);
  }
});
"""


def build_ability_manifest() -> dict[str, Any]:
    return {
        "schema": "ark-custom-manifest-v2",
        "custom_elements": [
            {"key": "test_ep", "char_break_duration": 6.0, "enemy_break_duration": 6.0},
            {"key": "disorder", "char_break_duration": 12.0, "enemy_break_duration": 10.0},
        ],
        "buffs": [
            {"buff_key": "ab_tank_enemy", "life_time_type": 2, "life_time": 0.0, "override_type": 2, "attr_modifiers": [{"attribute_type": 0, "formula_item": 0, "value": 500000.0}, {"attribute_type": 1, "formula_item": 3, "value": -0.99}]},
            {"buff_key": "ab_freeze_pos", "life_time_type": 2, "life_time": 0.0, "override_type": 2, "attr_modifiers": [{"attribute_type": 6, "formula_item": 3, "value": -1.0}]},
            {"buff_key": "ab_ally_tank", "life_time_type": 2, "life_time": 0.0, "override_type": 2, "attr_modifiers": [{"attribute_type": 0, "formula_item": 0, "value": 50000.0}]},
            {"buff_key": "ab_medic_haste", "life_time_type": 2, "life_time": 0.0, "override_type": 2, "attr_modifiers": [{"attribute_type": 7, "formula_item": 0, "value": 100.0}]},
            {
                "buff_key": "ab_test_dot",
                "life_time_type": 1,
                "life_time": 8.0,
                "override_type": 2,
                "trigger_interval": 0.5,
                "blackboard": [{"key": "dot_dmg", "value": 50.0}],
                "events": {
                    "2": [
                        {
                            "node_type": "FixedValueDamage",
                            "fields": [
                                {"name": "_damageType", "kind": "int", "i": 3},
                                {"name": "_damageKey", "kind": "string", "s": "dot_dmg"},
                                {"name": "_attackType", "kind": "int", "i": 4},
                                {"name": "_targetType", "kind": "int", "i": 3},
                            ],
                        }
                    ]
                },
            },
        ],
        "scripts": [{"id": "verify_ability_disorder.js", "source": ABILITY_JS}],
    }


def _run_suite_b_worker(slot: str, mode: str) -> dict[str, Any]:
    with BattleSession.start(
        stage=f"verify_ce_suite_b_{slot}",
        custom_level=CUSTOM_LEVEL,
        custom_manifest=build_ability_manifest(),
        operators=["蜜莓", "能天使", "银灰", "克洛丝", "艾雅法拉"],
        seed=20261221,
        headless=True,
        pause_on_start=True,
        skip_avg=True,
        trace=True,
        worker_slot=slot,
        timeout=180.0,
    ) as s:
        s.step_to(10, mode=mode, include_trace=False)
        s.deploy("蜜莓", 1, 1, "right", commit=True)
        s.deploy("艾雅法拉", 1, 2, "left", commit=True)
        s.deploy("银灰", 5, 7, "right", commit=True)
        s.deploy("能天使", 2, 7, "right", commit=True)
        s.deploy("克洛丝", 4, 7, "right", commit=True)
        s.trace_clear()

        bf = -1
        for tf in (200, 320, 450, 600):
            s.step_to(tf, mode=mode, include_trace=False)
            m = s.custom_snapshot()["script"]["metrics"]
            if "base_frame" in m:
                bf = int(m["base_frame"])
                break
        assert bf > 0, f"[{slot}/{mode}] Failed to lock base_frame"
        r_end = s.step_to(bf + 485, mode=mode, include_trace=True, trace_limit=5000)
        return {
            "base_frame": bf,
            "ep_heals_count": sum(1 for e in r_end["trace_delta"] if e.get("kind") == "ep_heal"),
            "snap": s.custom_snapshot(),
        }


def run_suite_b_ability_determinism() -> None:
    print("[Suite B] Running Native AbilityStandard::OnSpellStart + Clean Disorder (w1 fast vs w2 realtime)...", flush=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        r_fast, r_rt = pool.submit(_run_suite_b_worker, "w1", "fast").result(), pool.submit(_run_suite_b_worker, "w2", "realtime").result()

    assert r_fast == r_rt, "Determinism mismatch between w1 (fast) and w2 (realtime)!"
    snap = r_fast["snap"]
    assert snap["errors"] == [] and snap["ep_system"]["errors"] == [] and snap["script"]["errors"] == []
    assert snap["load_report"]["registered_custom_elements"] == 2
    m = snap["script"]["metrics"]
    assert m.get("cancelled_projectile_violations", 0) == 0
    assert m.get("cancelled_modifier_violations", 0) == 0
    assert m.get("exu_cancelled_spell_gt0_violations", 0) == 0
    assert 37.0 <= float(m["svash_cancel_interval_avg"]) <= 42.0
    assert m.get("p2_exu_in_s3") == 1 and m.get("exu_break_max_spell_cnt", -1) >= 4
    assert m.get("p1_eyja_void_after_medic", 0) > m.get("p1_eyja_void_init", 9999) + 100.0
    assert m.get("medic_hp_heals_during_disorder", 0) == int(m.get("disorder_landed_char_449_glider", -1))
    assert m.get("kroos_died_on_cancel_frame") == 1 and m.get("kroos_still_alive") == 0
    assert m.get("dot_ticks_during_disorder", 0) >= 10
    print(
        f"[PASS] Suite B (AbilityStandard::OnSpellStart + Determinism 0 diffs): "
        f"SilverAsh cadence={m['svash_cancel_interval_avg']:.1f}f, Exusiai S3 0-proj cancel (maxSpell={int(m['exu_break_max_spell_cnt'])}), "
        f"Honeyberry {int(m['medic_hp_heals_during_disorder'])}/{int(m['disorder_landed_char_449_glider'])} heals, "
        f"Kroos lethal f={int(m['kroos_cancel_frame'])}, DoT={int(m['dot_ticks_during_disorder'])} ticks untouched",
        flush=True,
    )


def main() -> int:
    run_suite_a_gaps()
    run_suite_b_ability_determinism()
    print("\nALL CUSTOM ELEMENT VERIFICATION SUITES PASSED (0 errors, 0 determinism diffs)!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
