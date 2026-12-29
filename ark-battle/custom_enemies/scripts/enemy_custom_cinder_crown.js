// @ts-check
/// <reference path="../../native/ark-engine.d.ts" />

/**
 * enemy_custom_cinder_crown — 「熔炉遗嗣，灰烬之冠」
 *
 * Pure-Native 2.8.01 Event-Driven 3-Phase Boss Script:
 *   - STRICTLY ZERO `ark.on("tick", ...)` per-frame polling!
 *   - Native C#/C++ Buffs & ActionNodes handle:
 *       * On-hit DEF/MR shred (`cinder_on_hit_shred` -> `FilterDamageModifer` -> `CreateBuffById(cinder_shred_debuff)`)
 *       * Barrier 30% physical/magical DR (`cinder_barrier_dr` -> `ON_TAKE_DAMAGE` -> `Nodes.DamageScale`)
 *       * Phase 2 & Phase 3 stat scaling (`cinder_phase2_attrs`, `cinder_phase3_attrs`)
 *       * Off-field transition invulnerability (`cinder_transition_invuln`)
 *       * Native airborne takeoff & landing (`cinder_flight_timer` -> recursive `Nodes.IfConditions` -> `cinder_flight_disarm` -> `Nodes.ChangeMotionMode` FLY / resetToDefault)
 *       * Native minion summoning (`cinder_summon_timer` -> recursive `Nodes.IfConditions` -> `cinder_summon_cast` -> `Nodes.SummonEnemyWithRuntimeRoute` x2 `enemy_1007_slime`)
 *       * Periodic cleave / meteor / burn / recast timers (`trigger_interval` buffs)
 *   - Event-driven QuickJS-NG (`beforeSetHp`, `afterApplyModifier`, `buffStart/Finish`, `actionNode`, `stageTimer`, `entityFinish`)
 *     orchestrates the 3-phase Bolivar-style rebirths, 25% HP-loss barrier + instant DR removal on break,
 *     dual-zone mutually-exclusive calamity with core-leave extensions, trap purge & 45s deck-card lock,
 *     ground cleave, smart meteor targeting, and Phase 3 non-healing calamity recast.
 */

const BOSS_ID = "enemy_custom_cinder_crown";
const SUMMON_ENEMY_ID = "enemy_1007_slime";

const BUFF_SHRED = "cinder_shred_debuff";
const BUFF_BARRIER_DR = "cinder_barrier_dr";
const BUFF_PHASE2 = "cinder_phase2_attrs";
const BUFF_PHASE3 = "cinder_phase3_attrs";
const BUFF_INVULN = "cinder_transition_invuln";
const BUFF_CALAMITY_CORE_MARK = "cinder_calamity_core_mark";
const BUFF_CAST_LOCK = "cinder_cast_lock";
const BUFF_FLIGHT_DISARM = "cinder_flight_disarm";
const BUFF_METEOR_BURN = "cinder_meteor_burn";
const BUFF_SUMMON_CAST = "cinder_summon_cast";
const BUFF_METEOR_TIMER = "cinder_meteor_timer";
const BUFF_METEOR_AIR_TIMER = "cinder_meteor_air_timer";
const BUFF_SUMMON_TIMER = "cinder_summon_timer";
const BUFF_FLIGHT_TIMER = "cinder_flight_timer";
const BUFF_RECAST_TIMER = "cinder_recast_timer";

const SKILL3_BEGIN_LOCK_SEC = 0.6;
const CLEAVE_LOCK_SEC = 1.35;
const METEOR_LOCK_SEC = 1.45;
const METEOR_AIR_RESUME_FRAMES = 45; // 1.50s @ 30Hz

const MAX_ES_RATIO = 0.5;
const HP_LOSS_THRESHOLD_RATIO = 0.25;
const BARRIER_GRANT_RATIO = 0.12;

const CALAMITY_BASE_FRAMES = 300; // 10.0s @ 30Hz
const CALAMITY_WINDUP_FRAMES = 45; // 1.5s @ 30Hz
const CALAMITY_PULSE_FRAMES = 15; // 0.5s @ 30Hz
const CALAMITY_EXTEND_FRAMES = 150; // 5.0s @ 30Hz
const CALAMITY_MAX_EXTENSIONS = 2;
const CALAMITY_CORE_RADIUS = 1.3;
const CARD_LOCK_FRAMES = 1350; // 45.0s @ 30Hz
const CARD_LOCK_REASON = "cinder_calamity_lock";

const CLEAVE_RADIUS = 1.8;

/** @type {number} */
let bossUid = 0;
/** @type {number} */
let phase = 1;
/** @type {boolean} */
let inCalamity = false;
/** @type {boolean} */
let isAirborne = false;
/** @type {boolean} */
let pendingRecast = false;
/** @type {number} */
let hpLossAccum = 0;
/** @type {number} */
let calamityGen = 0;
/** @type {number} */
let calamityTargetUid = 0;
/** @type {number} */
let calamityEndFrame = 0;
/** @type {number} */
let calamityExtensions = 0;
/** @type {number} */
let calamityPulseIdx = 0;
/** @type {boolean} */
let calamityRefillHp = false;
/** @type {number} */
let calamityNextPhase = 1;
/** @type {string[]} */
let lockedCardKeys = [];

/**
 * List live allied operators (excluding tokens, traps, and ally movers).
 * @returns {ArkEntitySnapshot[]}
 */
function listLiveOperators() {
  const ops = ark.listOperators();
  /** @type {ArkEntitySnapshot[]} */
  const out = [];
  for (let i = 0; i < ops.length; i++) {
    const op = ops[i];
    if (!op.alive || op.side !== ark.SideType.ALLY) continue;
    if (op.isToken || op.isTrap || op.isAllyMover) continue;
    if (op.isTargetFree || op.isInvincible) continue;
    out.push(op);
  }
  return out;
}

/**
 * Select the live allied operator with highest current HP (tie-break lowest UID).
 * @param {ArkEntitySnapshot[]} ops
 * @returns {ArkEntitySnapshot | null}
 */
function pickHighestHpOperator(ops) {
  /** @type {ArkEntitySnapshot | null} */
  let best = null;
  for (let i = 0; i < ops.length; i++) {
    const op = ops[i];
    if (!best || op.hp > best.hp || (op.hp === best.hp && op.uid < best.uid)) {
      best = op;
    }
  }
  return best;
}

/**
 * Unlock all waiting deck cards previously hidden by calamity card lock.
 */
function unlockDeckCards() {
  if (lockedCardKeys.length === 0) return;
  for (let i = 0; i < lockedCardKeys.length; i++) {
    ark.hideCard(lockedCardKeys[i], false, CARD_LOCK_REASON);
  }
  const unlocked = lockedCardKeys.length;
  lockedCardKeys = [];
  ark.pushEvent({ kind: "cards_unlocked", count: unlocked });
}

/**
 * Lock ready waiting operator cards in deck for 45 seconds (`CARD_LOCK_FRAMES`).
 * @param {number} gen
 */
function lockWaitingDeckCards(gen) {
  const cards = ark.listDeckCards();
  const nonOpMask = ark.ProfessionCategory.TOKEN | ark.ProfessionCategory.TRAP;
  let newlyLocked = 0;
  for (let i = 0; i < cards.length; i++) {
    const c = cards[i];
    if (c.isTokenCard || c.isHidden) continue;
    if (!c.readyToSpawn || c.remainingCnt <= 0 || c.state !== 1) continue;
    if ((c.profession & nonOpMask) !== 0) continue;
    if (ark.hideCard(c.key, true, CARD_LOCK_REASON)) {
      if (lockedCardKeys.indexOf(c.key) === -1) {
        lockedCardKeys.push(c.key);
      }
      newlyLocked += 1;
    }
  }
  if (newlyLocked > 0) {
    ark.incMetric("cards_locked", newlyLocked);
    ark.pushEvent({ kind: "cards_locked", count: newlyLocked, durationSec: 45 });
  }
  if (lockedCardKeys.length > 0) {
    ark.stageCancelScheduled("cinder_card_unlock");
    ark.stageSchedule(CARD_LOCK_FRAMES, "cinder_card_unlock", { gen }, { groupKey: "cinder_card_unlock" });
  }
}

/**
 * Destroy all active traps on the battlefield.
 */
function destroyFieldTraps() {
  const traps = ark.listTraps();
  let destroyed = 0;
  for (let i = 0; i < traps.length; i++) {
    if (traps[i].alive) {
      ark.finishEntity(traps[i].uid, 0);
      destroyed += 1;
    }
  }
  if (destroyed > 0) {
    ark.incMetric("traps_destroyed", destroyed);
    ark.pushEvent({ kind: "traps_destroyed", count: destroyed });
  }
}

/**
 * Clear the native calamity core mark buff from the previous core operator if set.
 */
function clearCalamityCoreMark() {
  if (calamityTargetUid !== 0) {
    ark.removeBuff(calamityTargetUid, BUFF_CALAMITY_CORE_MARK);
  }
}

/**
 * Attach the native limited calamity core mark buff to the active core operator for the remaining duration.
 * @param {number} targetUid
 * @param {number} remSec
 */
function applyCalamityCoreMark(targetUid, remSec) {
  if (targetUid === 0 || bossUid === 0) return;
  ark.addBuff(targetUid, BUFF_CALAMITY_CORE_MARK, bossUid, { duration: Math.max(0.5, remSec) });
}

/**
 * Restore the Boss's phase-appropriate animation overrides and active looping locomotion
 * (`Move`, `Move_2`, or `Move_Fly`) so Spine never freezes on a non-looping cast pose while walking.
 */
function resumeBossLocomotionAnim() {
  if (bossUid === 0 || inCalamity) return;
  const boss = ark.getEntity(bossUid);
  if (!boss || !boss.alive) return;
  if (isAirborne) {
    ark.replaceAnim(bossUid, { Move: "Move_Fly", Idle: "Move_Fly" }, true);
    ark.playAnim(bossUid, "Move_Fly");
  } else if (phase >= 2) {
    ark.replaceAnim(
      bossUid,
      { Move: "Move_2", Idle: "Skill_3_Idle", Attack: "Skill_3_Loop", Cleave: "Skill_3_Loop" },
      true
    );
    ark.playAnim(bossUid, "Move_2");
  } else {
    ark.replaceAnim(bossUid, {}, true);
    ark.playAnim(bossUid, "Move");
  }
}

/**
 * Map `Idle -> castAnimKey` while Boss is immobilized during a cast so Enemy's native IDLE state
 * plays the full cast animation instead of cutting it off with `Skill_3_Idle` / `Idle`.
 * @param {string} castAnimKey
 * @param {number} durationSec  Pass >0 to apply `cinder_cast_lock`; pass 0 when caller already holds `cinder_summon_cast`.
 */
function playStopCastAnim(castAnimKey, durationSec) {
  if (bossUid === 0) return;
  if (phase >= 2) {
    ark.replaceAnim(
      bossUid,
      { Move: "Move_2", Idle: castAnimKey, Attack: "Skill_3_Loop", Cleave: "Skill_3_Loop" },
      true
    );
  } else {
    ark.replaceAnim(bossUid, { Idle: castAnimKey }, true);
  }
  if (durationSec > 0) {
    ark.addBuff(bossUid, BUFF_CAST_LOCK, bossUid, { duration: durationSec });
  }
  ark.playAnim(bossUid, castAnimKey);
}

/**
 * Extend active calamity by +5s (max 2 times) and re-lock highest-HP remaining operator.
 */
function handleCoreTargetLeft() {
  if (!inCalamity || bossUid === 0) return;
  clearCalamityCoreMark();
  const ops = listLiveOperators();
  const nextTarget = pickHighestHpOperator(ops);
  calamityTargetUid = nextTarget ? nextTarget.uid : 0;

  if (calamityExtensions < CALAMITY_MAX_EXTENSIONS) {
    calamityExtensions += 1;
    calamityEndFrame += CALAMITY_EXTEND_FRAMES;
    const remSec = Math.max(0.5, (calamityEndFrame - ark.frame()) / 30.0);
    ark.addBuff(bossUid, BUFF_INVULN, bossUid, { duration: remSec });
    applyCalamityCoreMark(calamityTargetUid, remSec);
    ark.incMetric("calamity_extensions", 1);
    ark.pushEvent({
      kind: "calamity_extended",
      extensions: calamityExtensions,
      newTargetUid: calamityTargetUid,
      remainingSec: remSec,
    });
  } else if (calamityTargetUid !== 0) {
    const remSec = Math.max(0.5, (calamityEndFrame - ark.frame()) / 30.0);
    applyCalamityCoreMark(calamityTargetUid, remSec);
  }
}

/**
 * Begin a full dual-zone calamity (either Phase 1->2 / 2->3 rebirth or Phase 3 timed non-healing recast).
 * @param {boolean} refillHp
 * @param {number} nextPhase
 */
function beginCalamity(refillHp, nextPhase) {
  if (bossUid === 0 || inCalamity) return;

  if (isAirborne) {
    ark.removeBuff(bossUid, BUFF_FLIGHT_DISARM);
  }
  ark.stageCancelScheduled("cinder_anim_resume");
  ark.removeBuff(bossUid, BUFF_CAST_LOCK);

  inCalamity = true;
  calamityGen += 1;
  const gen = calamityGen;
  calamityRefillHp = refillHp;
  calamityNextPhase = nextPhase;
  calamityExtensions = 0;
  calamityPulseIdx = 0;
  calamityTargetUid = 0;
  calamityEndFrame = ark.frame() + CALAMITY_BASE_FRAMES;

  ark.addBuff(bossUid, BUFF_INVULN, bossUid, { duration: CALAMITY_BASE_FRAMES / 30.0 });
  ark.replaceAnim(bossUid, { Move: "Calamity", Idle: "Calamity" }, true);
  ark.playAnim(bossUid, "Calamity");
  ark.spawnEffect("surtr_skill_03_start", bossUid, { source: bossUid });
  destroyFieldTraps();
  lockWaitingDeckCards(gen);

  if (nextPhase > phase) {
    ark.incMetric("rebirths", 1);
  }
  ark.incMetric("calamity_casts", 1);
  ark.pushEvent({
    kind: "calamity_start",
    gen,
    fromPhase: phase,
    nextPhase,
    refillHp,
  });

  ark.stageCancelScheduled("cinder_calamity");
  if (refillHp) {
    // Refill HP on the very next frame (safely outside synchronous `beforeSetHp` clamp).
    ark.stageSchedule(1, "cinder_refill_hp", { gen }, { groupKey: "cinder_calamity" });
  }
  ark.stageSchedule(CALAMITY_WINDUP_FRAMES, "cinder_calamity_windup", { gen }, { groupKey: "cinder_calamity" });
}

/**
 * Complete the active calamity, remove off-field invulnerability, and enter `calamityNextPhase` if transitioning.
 * @param {number} gen
 */
function finishCalamity(gen) {
  if (!inCalamity || gen !== calamityGen || bossUid === 0) return;

  inCalamity = false;
  clearCalamityCoreMark();
  calamityTargetUid = 0;
  ark.stageCancelScheduled("cinder_calamity");
  ark.removeBuff(bossUid, BUFF_INVULN);

  const enteringNewPhase = calamityNextPhase > phase;
  if (enteringNewPhase) {
    phase = calamityNextPhase;
    hpLossAccum = 0;
    ark.setMetric("phase", phase);
    if (phase === 2) {
      ark.addBuff(bossUid, BUFF_PHASE2, bossUid, null);
      ark.addBuff(bossUid, BUFF_METEOR_TIMER, bossUid, null);
      ark.addBuff(bossUid, BUFF_SUMMON_TIMER, bossUid, null);
    } else if (phase === 3) {
      ark.addBuff(bossUid, BUFF_PHASE3, bossUid, null);
      ark.addBuff(bossUid, BUFF_FLIGHT_TIMER, bossUid, null);
      ark.addBuff(bossUid, BUFF_RECAST_TIMER, bossUid, null);
    }
    if (calamityRefillHp) {
      const refreshed = ark.getEntity(bossUid);
      if (refreshed && refreshed.alive && refreshed.maxHp > 0) {
        ark.setHp(bossUid, refreshed.maxHp);
      }
    }
  }

  if (phase >= 2) {
    if (enteringNewPhase && phase === 2) {
      ark.spawnEffect("surtr_skill_03_start", bossUid, { source: bossUid });
      playStopCastAnim("Skill_3_Begin", SKILL3_BEGIN_LOCK_SEC);
    } else {
      resumeBossLocomotionAnim();
    }
  } else {
    resumeBossLocomotionAnim();
  }

  const b = ark.getEntity(bossUid);
  ark.pushEvent({
    kind: "calamity_finish",
    gen,
    phase,
    maxHp: b ? b.maxHp : 0,
    atk: b ? b.atk : 0,
    def: b ? b.def : 0,
  });
}

/**
 * Execute one 0.5s dual-zone mutually-exclusive calamity pulse and schedule the next pulse or completion.
 * @param {number} gen
 */
function executeCalamityPulse(gen) {
  if (!inCalamity || gen !== calamityGen || bossUid === 0) return;
  const boss = ark.getEntity(bossUid);
  if (!boss || !boss.alive) return;

  const now = ark.frame();
  if (now >= calamityEndFrame) {
    finishCalamity(gen);
    return;
  }

  const ops = listLiveOperators();
  /** @type {ArkEntitySnapshot | null} */
  let coreTarget = calamityTargetUid !== 0 ? ark.getEntity(calamityTargetUid) : null;
  if (calamityTargetUid !== 0 && (!coreTarget || !coreTarget.alive)) {
    handleCoreTargetLeft();
    coreTarget = calamityTargetUid !== 0 ? ark.getEntity(calamityTargetUid) : null;
  } else if (!coreTarget && ops.length > 0) {
    coreTarget = pickHighestHpOperator(ops);
    calamityTargetUid = coreTarget ? coreTarget.uid : 0;
  }

  const pulseIdx = calamityPulseIdx;
  calamityPulseIdx += 1;
  if (pulseIdx % 2 === 0) {
    ark.spawnEffect("surtr_skill_02_start", bossUid, { source: bossUid });
  }

  let coreHits = 0;
  let outerHits = 0;
  for (let i = 0; i < ops.length; i++) {
    const op = ops[i];
    const inCore =
      coreTarget !== null &&
      ark.dist(op.x, op.y, coreTarget.x, coreTarget.y) <= CALAMITY_CORE_RADIUS;
    if (inCore) {
      ark.dealDamage(
        bossUid,
        op.uid,
        ark.DamageType.PURE,
        0.35,
        ark.ApplyWay.RANGED,
        ark.AttackType.BUFF
      );
      ark.dealElementDamage(bossUid, op.uid, ark.ElementType.FIRE, boss.atk * 0.12, true);
      ark.spawnEffect(
        pulseIdx % 2 === 0 ? "surtr_skill_03_start_02" : "surtr_skill_01_hit",
        op.uid,
        { source: bossUid }
      );
      coreHits += 1;
    } else {
      ark.dealDamage(
        bossUid,
        op.uid,
        ark.DamageType.MAGICAL,
        0.15,
        ark.ApplyWay.RANGED,
        ark.AttackType.BUFF
      );
      ark.spawnEffect("lava2_skill02_hit", op.uid, { source: bossUid });
      outerHits += 1;
    }
  }

  ark.incMetric("calamity_pulses", 1);
  if (coreHits > 0) ark.incMetric("calamity_core_hits", coreHits);
  if (outerHits > 0) ark.incMetric("calamity_outer_hits", outerHits);

  const remainingFrames = calamityEndFrame - now;
  if (remainingFrames <= CALAMITY_PULSE_FRAMES) {
    ark.stageSchedule(
      Math.max(1, remainingFrames),
      "cinder_calamity_end",
      { gen },
      { groupKey: "cinder_calamity" }
    );
  } else {
    ark.stageSchedule(
      CALAMITY_PULSE_FRAMES,
      "cinder_calamity_pulse",
      { gen },
      { groupKey: "cinder_calamity" }
    );
  }
}

/**
 * Ground Cleave: 1.8 radius around Boss, 150% PHYSICAL + 25% FIRE EP to all operators in range.
 */
function castGroundCleave() {
  if (bossUid === 0 || inCalamity || isAirborne) return;
  const boss = ark.getEntity(bossUid);
  if (!boss || !boss.alive) return;

  const ops = listLiveOperators();
  let hits = 0;
  for (let i = 0; i < ops.length; i++) {
    const op = ops[i];
    if (ark.dist(boss.x, boss.y, op.x, op.y) <= CLEAVE_RADIUS) {
      ark.dealDamage(
        bossUid,
        op.uid,
        ark.DamageType.PHYSICAL,
        1.5,
        ark.ApplyWay.MELEE,
        ark.AttackType.ADDITION
      );
      ark.dealElementDamage(bossUid, op.uid, ark.ElementType.FIRE, boss.atk * 0.25, true);
      ark.spawnEffect("surtr_skill_01_hit", op.uid, { source: bossUid });
      hits += 1;
    }
  }
  if (hits > 0) {
    playStopCastAnim(phase >= 2 ? "Skill_3_Loop" : "Cleave", CLEAVE_LOCK_SEC);
    ark.spawnEffect("surtr_skill_02_start", bossUid, { source: bossUid });
    ark.incMetric("cleave_hits", hits);
    ark.pushEvent({ kind: "ground_cleave", hits });
  }
}

/**
 * Targeted Meteor DoT: prefer operators without `cinder_meteor_burn`, pick highest HP,
 * deal 130% MAGICAL and attach 8s `cinder_meteor_burn`.
 */
function castTargetedMeteor() {
  if (bossUid === 0 || inCalamity || phase < 2) return;
  const boss = ark.getEntity(bossUid);
  if (!boss || !boss.alive) return;

  const ops = listLiveOperators();
  if (ops.length === 0) return;

  /** @type {ArkEntitySnapshot[]} */
  const unburned = [];
  for (let i = 0; i < ops.length; i++) {
    if (!ark.hasBuff(ops[i].uid, BUFF_METEOR_BURN)) {
      unburned.push(ops[i]);
    }
  }
  const target = pickHighestHpOperator(unburned.length > 0 ? unburned : ops);
  if (!target) return;

  if (!isAirborne) {
    playStopCastAnim("Meteor", METEOR_LOCK_SEC);
  } else {
    ark.stageCancelScheduled("cinder_anim_resume");
    ark.stageSchedule(
      METEOR_AIR_RESUME_FRAMES,
      "cinder_resume_anim",
      { uid: bossUid },
      { groupKey: "cinder_anim_resume" }
    );
    ark.playAnim(bossUid, "Meteor");
  }
  ark.spawnEffect("surtr_skill_03_start", bossUid, { source: bossUid });
  ark.spawnEffect("surtr_skill_03_start_02", target.uid, { source: bossUid });
  ark.dealDamage(
    bossUid,
    target.uid,
    ark.DamageType.MAGICAL,
    1.3,
    ark.ApplyWay.RANGED,
    ark.AttackType.ADDITION
  );
  ark.addBuff(target.uid, BUFF_METEOR_BURN, bossUid, null);
  ark.incMetric("meteor_hits", 1);
  ark.pushEvent({
    kind: "meteor_cast",
    targetUid: target.uid,
    targetId: target.id,
    airborne: isAirborne,
  });
}

// ============================================================================
// Event Hooks (100% Discrete Event-Driven — ZERO `tick`!)
// ============================================================================

ark.on("enemyBorn", (e) => {
  if (e.id === BOSS_ID) {
    bossUid = e.uid;
    phase = 1;
    inCalamity = false;
    isAirborne = false;
    pendingRecast = false;
    hpLossAccum = 0;
    calamityGen = 0;
    calamityTargetUid = 0;
    calamityEndFrame = 0;
    calamityExtensions = 0;
    calamityRefillHp = false;
    calamityNextPhase = 1;
    lockedCardKeys = [];

    ark.setMaxEsRatio(bossUid, MAX_ES_RATIO);
    ark.setMetric("phase", 1);
    ark.setMetric("rebirths", 0);
    ark.setMetric("clean_death", 0);
    ark.setMetric("barrier_grants", 0);
    ark.setMetric("calamity_casts", 0);
    ark.setMetric("calamity_pulses", 0);
    ark.setMetric("cleave_hits", 0);
    ark.setMetric("meteor_hits", 0);
    ark.setMetric("burn_ticks", 0);
    ark.setMetric("flight_takeoffs", 0);
    ark.setMetric("minions_summoned", 0);
    ark.setMetric("traps_destroyed", 0);
    return;
  }

  if (bossUid !== 0 && e.id === SUMMON_ENEMY_ID) {
    ark.incMetric("minions_summoned", 1);
  }
});

ark.on("beforeSetHp", (ctx) => {
  if (bossUid === 0 || ctx.uid !== bossUid) return;
  if (ctx.value > 0) return;

  if (inCalamity) {
    return 1;
  }
  if (phase < 3) {
    beginCalamity(true, phase + 1);
    return 1;
  }
  // Phase 3: do NOT intercept lethal HP -> clean native death!
});

ark.on("afterApplyModifier", (ctx) => {
  if (bossUid === 0 || ctx.targetUid !== bossUid) return;
  if (!ctx.mod.isDamage || ctx.mod.isCancelled) return;

  const boss = ark.getEntity(bossUid);
  if (!boss || !boss.alive) return;

  // Immediately strip barrier DR buff when barrier breaks.
  if (boss.es <= 0.001 && ark.hasBuff(bossUid, BUFF_BARRIER_DR)) {
    ark.removeBuff(bossUid, BUFF_BARRIER_DR);
    ark.incMetric("barrier_breaks", 1);
    ark.pushEvent({ kind: "barrier_broken", phase });
  }

  // Every 25% maxHp lost -> grant +12% maxHp barrier (cap 50% maxHp) + native 30% DR buff.
  if (!inCalamity && boss.maxHp > 0) {
    const hpLost = Math.max(0, ctx.hpBefore - boss.hp);
    if (hpLost > 0) {
      hpLossAccum += hpLost;
      const threshold = boss.maxHp * HP_LOSS_THRESHOLD_RATIO;
      let grants = 0;
      while (hpLossAccum >= threshold && grants < 4) {
        hpLossAccum -= threshold;
        grants += 1;
      }
      if (grants > 0) {
        ark.setMaxEsRatio(bossUid, MAX_ES_RATIO);
        const maxEs = boss.maxHp * MAX_ES_RATIO;
        const nextEs = Math.min(maxEs, boss.es + grants * boss.maxHp * BARRIER_GRANT_RATIO);
        ark.setEs(bossUid, nextEs);
        ark.addBuff(bossUid, BUFF_BARRIER_DR, bossUid, null);
        ark.incMetric("barrier_grants", grants);
        ark.pushEvent({ kind: "barrier_granted", grants, es: nextEs, maxEs });
      }
    }
  }
});

ark.on("buffStart", (buffKey, ownerUid, _sourceUid, _stackCnt) => {
  if (buffKey === BUFF_SHRED && bossUid !== 0) {
    ark.incMetric("shred_stacks_applied", 1);
    return;
  }
  if (ownerUid !== bossUid) return;
  if (buffKey === BUFF_SUMMON_CAST) {
    playStopCastAnim("Summon", 0);
    ark.incMetric("summon_casts", 1);
    return;
  }
  if (buffKey === BUFF_FLIGHT_DISARM) {
    if (isAirborne) return;
    isAirborne = true;
    ark.replaceAnim(bossUid, { Move: "Move_Fly", Idle: "Move_Fly" }, true);
    ark.playAnim(bossUid, "Move_Fly");
    ark.incMetric("flight_takeoffs", 1);
    ark.pushEvent({ kind: "flight_takeoff", phase });
    ark.stageCancelScheduled("cinder_flight");
    ark.stageSchedule(1, "cinder_flight_started", { uid: bossUid }, { groupKey: "cinder_flight" });
  }
});

ark.on("buffFinish", (buffKey, ownerUid) => {
  if (ownerUid !== bossUid) return;
  if (buffKey === BUFF_CAST_LOCK || buffKey === BUFF_SUMMON_CAST) {
    if (!ark.hasBuff(bossUid, BUFF_CAST_LOCK) && !ark.hasBuff(bossUid, BUFF_SUMMON_CAST)) {
      resumeBossLocomotionAnim();
    }
    return;
  }
  if (buffKey === BUFF_FLIGHT_DISARM) {
    if (!isAirborne) return;
    isAirborne = false;
    if (!inCalamity) {
      ark.replaceAnim(
        bossUid,
        { Move: "Move_2", Idle: "Skill_3_Idle", Attack: "Skill_3_Loop", Cleave: "Skill_3_Loop" },
        true
      );
      ark.playAnim(bossUid, "Move_2");
    }
    ark.incMetric("flight_landings", 1);
    ark.pushEvent({ kind: "flight_landing", phase });
    ark.stageCancelScheduled("cinder_flight");
    ark.stageSchedule(1, "cinder_flight_landed", { uid: bossUid }, { groupKey: "cinder_flight" });
  }
});

ark.on("actionNode", (actionName, snapshot) => {
  if (actionName === "ark.js.cinder.cleave") {
    castGroundCleave();
    return true;
  }
  if (actionName === "ark.js.cinder.meteor") {
    castTargetedMeteor();
    return true;
  }
  if (actionName === "ark.js.cinder.burn_tick") {
    if (bossUid === 0) return true;
    const boss = ark.getEntity(bossUid);
    if (!boss || !boss.alive) return true;
    const tgtUid =
      snapshot.targetUid !== 0 && snapshot.targetUid !== bossUid
        ? snapshot.targetUid
        : snapshot.sourceUid;
    if (tgtUid === 0 || tgtUid === bossUid) return true;
    ark.dealDamage(
      bossUid,
      tgtUid,
      ark.DamageType.MAGICAL,
      0.18,
      ark.ApplyWay.RANGED,
      ark.AttackType.BUFF
    );
    ark.dealElementDamage(bossUid, tgtUid, ark.ElementType.FIRE, boss.atk * 0.1, true);
    ark.incMetric("burn_ticks", 1);
    return true;
  }
  if (actionName === "ark.js.cinder.recast_calamity") {
    if (bossUid === 0 || phase < 3 || inCalamity) return true;
    const boss = ark.getEntity(bossUid);
    if (!boss || !boss.alive) return true;
    if (isAirborne) {
      pendingRecast = true;
      return true;
    }
    beginCalamity(false, 3);
    return true;
  }
  return true;
});

ark.on("stageTimer", (ev) => {
  const payload = /** @type {{ gen?: number; uid?: number }} */ (ev.payload || {});
  const gen = typeof payload.gen === "number" ? payload.gen : -1;

  if (ev.tag === "cinder_card_unlock") {
    unlockDeckCards();
    return;
  }
  if (bossUid === 0) return;

  if (ev.tag === "cinder_flight_started") {
    if (payload.uid !== bossUid || !isAirborne) return;
    ark.removeBuff(bossUid, BUFF_METEOR_TIMER);
    ark.addBuff(bossUid, BUFF_METEOR_AIR_TIMER, bossUid, null);
    return;
  }
  if (ev.tag === "cinder_flight_landed") {
    if (payload.uid !== bossUid || isAirborne) return;
    ark.removeBuff(bossUid, BUFF_METEOR_AIR_TIMER);
    if (phase >= 2) {
      ark.addBuff(bossUid, BUFF_METEOR_TIMER, bossUid, null);
    }
    if (pendingRecast && !inCalamity && phase === 3) {
      pendingRecast = false;
      beginCalamity(false, 3);
    }
    return;
  }

  if (ev.tag === "cinder_refill_hp") {
    if (!inCalamity || gen !== calamityGen) return;
    const boss = ark.getEntity(bossUid);
    if (boss && boss.alive && boss.maxHp > 0) {
      ark.setHp(bossUid, boss.maxHp);
    }
    return;
  }
  if (ev.tag === "cinder_resume_anim") {
    if (payload.uid === bossUid) {
      resumeBossLocomotionAnim();
    }
    return;
  }
  if (ev.tag === "cinder_calamity_windup") {
    if (!inCalamity || gen !== calamityGen) return;
    const ops = listLiveOperators();
    const core = pickHighestHpOperator(ops);
    calamityTargetUid = core ? core.uid : 0;
    const remSec = Math.max(0.5, (calamityEndFrame - ark.frame()) / 30.0);
    applyCalamityCoreMark(calamityTargetUid, remSec);
    executeCalamityPulse(gen);
    return;
  }
  if (ev.tag === "cinder_calamity_pulse") {
    executeCalamityPulse(gen);
    return;
  }
  if (ev.tag === "cinder_calamity_end") {
    finishCalamity(gen);
  }
});

ark.on("entityFinish", (ent, _reason) => {
  if (ent.uid === bossUid) {
    ark.stageCancelScheduled("cinder_calamity");
    ark.stageCancelScheduled("cinder_card_unlock");
    ark.stageCancelScheduled("cinder_flight");
    ark.stageCancelScheduled("cinder_anim_resume");
    clearCalamityCoreMark();
    unlockDeckCards();
    if (phase === 3) {
      ark.setMetric("clean_death", 1);
    }
    bossUid = 0;
    inCalamity = false;
    isAirborne = false;
    pendingRecast = false;
    calamityTargetUid = 0;
    return;
  }

  if (inCalamity && calamityTargetUid !== 0 && ent.uid === calamityTargetUid) {
    handleCoreTargetLeft();
  }
});
