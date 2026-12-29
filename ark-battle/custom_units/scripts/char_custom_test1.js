// @ts-check
/// <reference path="../../native/ark-engine.d.ts" />

/**
 * char_custom_test1 — 「测试干员1」
 *
 * Strictly zero-`tick` event-driven helper scoped ONLY to the beyond-vanilla
 * S1 Phase 2 overheal-to-decaying-barrier tranche math:
 *   - All talents (T1 stacking dodge/reset/ATK, T2 post-dodge empower),
 *     S1 ammo (`CastSkillWithLimitTimes`), Phase 1 counter + official `c2e_freeze[double_cold][freeze_key]`,
 *     Phase 2 ATK/200%/official `c2e_cold`/ANGER EP/ELEMENT conversion/20% `HealViaDamage`,
 *     and S2 (`ReplacementSkill` + `MultiMeleeAttack`) run 100% natively in C#/C++!
 *   - Vanilla `SharedFlag.HEAL_CAN_GENERAL_SHIELD` converts 100% (not 33%) of overheal
 *     and does not support independent 10-second linear-decaying barrier tranches on `Entity.m_es`.
 *   - This script intercepts ONLY `test1_s1_phase2` self-lifesteal overheal via `afterApplyModifier`
 *     and drives deterministic 1s (30-frame) linear decay steps via `ark.stageSchedule` (ZERO `tick`).
 */

/** @typedef {{ rem: number; ratePerSec: number; stepsLeft: number }} BarrierTranche */
/** @typedef {{ tranches: BarrierTranche[]; scheduled: boolean }} UnitBarrierState */

const OVERHEAL_BARRIER_RATIO = 0.33;
const MAX_ES_RATIO = 3.0;
const DECAY_SECONDS = 10;
const FRAMES_PER_SEC = 30;
const DECAY_TIMER_TAG = "test1_barrier_decay";

/** @type {Map<number, UnitBarrierState>} */
const barrierStates = new Map();

/**
 * Reconcile tracked tranches against live `Entity.m_es` (FIFO absorption when enemy damage reduced `es`).
 * @param {UnitBarrierState} st
 * @param {number} liveEs
 */
function reconcileWithLiveEs(st, liveEs) {
  let tracked = 0.0;
  for (let i = 0; i < st.tranches.length; i++) {
    tracked += st.tranches[i].rem;
  }
  let absorbed = tracked - liveEs;
  if (absorbed <= 1e-4) return;
  for (let i = 0; i < st.tranches.length && absorbed > 1e-4; i++) {
    const t = st.tranches[i];
    const take = Math.min(t.rem, absorbed);
    t.rem -= take;
    absorbed -= take;
  }
  st.tranches = st.tranches.filter((t) => t.rem > 1e-4 && t.stepsLeft > 0);
}

/**
 * Ensure one deterministic 30-frame decay timer is pending for `uid`.
 * @param {number} uid
 * @param {UnitBarrierState} st
 */
function ensureDecayScheduled(uid, st) {
  if (st.scheduled || st.tranches.length === 0) return;
  st.scheduled = true;
  ark.stageSchedule(
    FRAMES_PER_SEC,
    DECAY_TIMER_TAG,
    { uid },
    { groupKey: "test1_barrier_" + uid }
  );
}

ark.on("afterApplyModifier", (ctx) => {
  const mod = ctx.mod;
  if (!ctx.applied || mod.isCancelled || !mod.isHeal || mod.value <= 0) return;
  if (mod.sourceUid !== ctx.targetUid) return;
  if (!ark.hasBuff(ctx.targetUid, "test1_s1_phase2")) return;

  const ent = ark.getEntity(ctx.targetUid);
  if (!ent || !ent.alive) return;

  const missingHp = Math.max(0.0, ent.maxHp - ctx.hpBefore);
  const overheal = Math.max(0.0, mod.value - missingHp);
  if (overheal <= 1e-4) return;

  let st = barrierStates.get(ent.uid);
  if (!st) {
    st = { tranches: [], scheduled: false };
    barrierStates.set(ent.uid, st);
  }
  reconcileWithLiveEs(st, ent.es);

  const maxEs = ent.maxHp * MAX_ES_RATIO;
  const rawGrant = overheal * OVERHEAL_BARRIER_RATIO;
  const actualGrant = Math.min(rawGrant, Math.max(0.0, maxEs - ent.es));
  if (actualGrant <= 1e-4) return;

  st.tranches.push({
    rem: actualGrant,
    ratePerSec: actualGrant / DECAY_SECONDS,
    stepsLeft: DECAY_SECONDS,
  });
  ark.setEs(ent.uid, Math.min(maxEs, ent.es + actualGrant));
  ark.incMetric("test1_overheal_barrier_grants");
  ark.incMetric("test1_overheal_barrier_total", actualGrant);
  ensureDecayScheduled(ent.uid, st);
});

ark.on("stageTimer", (ev) => {
  if (ev.tag !== DECAY_TIMER_TAG || !ev.payload) return;
  const uid = Number(ev.payload.uid || 0);
  const st = barrierStates.get(uid);
  if (!st) return;
  st.scheduled = false;

  const ent = ark.getEntity(uid);
  if (!ent || !ent.alive) {
    barrierStates.delete(uid);
    return;
  }

  reconcileWithLiveEs(st, ent.es);
  let expiredSum = 0.0;
  for (let i = 0; i < st.tranches.length; i++) {
    const t = st.tranches[i];
    const prevRem = t.rem;
    t.stepsLeft -= 1;
    t.rem = t.stepsLeft <= 0 ? 0.0 : Math.max(0.0, t.rem - t.ratePerSec);
    expiredSum += prevRem - t.rem;
  }
  st.tranches = st.tranches.filter((t) => t.rem > 1e-4 && t.stepsLeft > 0);

  ark.setEs(uid, Math.max(0.0, ent.es - expiredSum));
  ark.incMetric("test1_barrier_decay_steps");

  if (st.tranches.length > 0) {
    ensureDecayScheduled(uid, st);
  } else {
    barrierStates.delete(uid);
  }
});

ark.on("entityFinish", (ent) => {
  if (barrierStates.has(ent.uid)) {
    barrierStates.delete(ent.uid);
    ark.stageCancelScheduled("test1_barrier_" + ent.uid);
  }
});
