// @ts-check
/// <reference path="../../native/ark-engine.d.ts" />

/**
 * enemy_custom_arsenal_arbiter — 「女妖之主」
 *
 * Pure-Native 2.8.01 Event-Driven Boss Best Practice:
 *   - STRICTLY ZERO `ark.on("tick", ...)` per-frame polling!
 *   - Native-first:
 *       * 10s volley timer (`arbiter_volley_timer`), 18s Phase 2 hand-call timer (`arbiter_call_timer`),
 *         1s stacking magical DoT (`arbiter_punish_dot`), 2s rebirth invuln (`arbiter_transition_invuln`),
 *         and Phase 2 permanent stat buffs (`arbiter_phase2_attrs`: +25% MAX_HP, +20% ATK) ALL run natively!
 *       * Answered hand-card call inflicts OFFICIAL `BuffDB` `"stun"` (`{ stun: 3.0 }`, carrying official
 *         `OverrideEffectKey="buff_stun"` dizzy-stars VFX and native `StatusResistable`)!
 *   - Event-driven QuickJS-NG (`beforeSetHp`, `stageTimer`, `projectileAuraEnter`, `characterBorn`, `actionNode`, `buffFinish`)
 *     implements strictly the custom mechanics:
 *       1. Passive spatial projectile hijacking via native `ProjectileAuraAbility` (`CircleRange(0.7)`):
 *          captures up to 3 friendly projectiles entering 0.7 tiles of Boss and seamlessly curves them into orbit
 *          from their exact entry angle, snapshotting shooter ATK & damage type.
 *       2. 10s rebound volley launching 1 captured projectile back at its shooter / nearest operator
 *       3. Phase 1->2 `beforeSetHp` rebirth interception (2s invuln, HP refill, Phase 2 attrs & call timer)
 *       4. Phase 2 periodic hand-card calling (`SPECIAL > SUPPORT > OTHER`, raw cost -> 0, moved to index 0);
 *          deploying the called card clears all captured projectiles and inflicts official 3s `"stun"`,
 *          while deploying any other operator card before answering stacks field-wide magical DoT until the next call.
 */

const BOSS_ID = "enemy_custom_arsenal_arbiter";
const BUFF_INVULN = "arbiter_transition_invuln";
const BUFF_CAST_LOCK = "arbiter_cast_lock";
const BUFF_PHASE2 = "arbiter_phase2_attrs";
const BUFF_CALL_TIMER = "arbiter_call_timer";
const BUFF_PUNISH_DOT = "arbiter_punish_dot";

const MAX_CAPTURED_PROJECTILES = 3;
const CAPTURE_AURA_ID = "banshee_capture_aura";
const CAPTURE_ORBIT_RADIUS = 0.7;
const VOLLEY_RANGE = 4.0;
const VOLLEY_SPEED = 3.6;
const VOLLEY_HIT_RADIUS = 0.5;
const VOLLEY_CAST_LOCK_SEC = 1.55;
const EDICT_CAST_LOCK_SEC = 1.8;
const PUNISH_DOT_ATK_SCALE_PER_STACK = 0.1;
const REBIRTH_FRAMES = 60; // 2.0s @ 30Hz

/** @typedef {{ uid: number; shooterUid: number; shooterId: string; key: string; capturedAtk: number; damageType: number }} CapturedProj */

/** @type {number} */
let bossUid = 0;
/** @type {boolean} */
let inPhase2 = false;
/** @type {boolean} */
let bossInvuln = false;
/** @type {boolean} */
let transitioning = false;
/** @type {boolean} */
let callTimerStarted = false;
/** @type {string} */
let calledCardKey = "";
/** @type {number} */
let punishStacks = 0;
/** @type {CapturedProj[]} */
let captured = [];
/** @type {Set<number>} */
const capturedSet = new Set();
/** @type {Set<number>} */
const firedSet = new Set();

function syncCapturedMetric() {
  ark.setMetric("captured_count", captured.length);
}

/**
 * Remove a projectile UID from the captured queue if present.
 * @param {number} puid
 */
function removeCapturedUid(puid) {
  if (!capturedSet.has(puid)) return;
  capturedSet.delete(puid);
  /** @type {CapturedProj[]} */
  const next = [];
  for (let i = 0; i < captured.length; i++) {
    if (captured[i].uid !== puid) next.push(captured[i]);
  }
  captured = next;
  syncCapturedMetric();
}

/**
 * Destroy all currently orbiting captured projectiles.
 * @returns {number}
 */
function clearAllCapturedProjectiles() {
  const toStop = captured.slice();
  captured = [];
  capturedSet.clear();
  for (let i = 0; i < toStop.length; i++) {
    ark.stopProjectile(toStop[i].uid);
  }
  syncCapturedMetric();
  return toStop.length;
}

/**
 * Clear punishment DoT buff from all live operators.
 */
function clearAllPunishDots() {
  const ops = ark.listOperators();
  for (let i = 0; i < ops.length; i++) {
    ark.removeBuff(ops[i].uid, BUFF_PUNISH_DOT);
  }
  punishStacks = 0;
  ark.setMetric("punish_stacks", 0);
}

/**
 * Select the nearest live operator within `maxRange` tiles of `(x, y)`.
 * @param {number} x
 * @param {number} y
 * @param {number} maxRange
 * @returns {ArkEntitySnapshot | null}
 */
function findNearestOperator(x, y, maxRange) {
  const ops = ark.listOperators();
  /** @type {ArkEntitySnapshot | null} */
  let best = null;
  let bestDist = maxRange + 1e-6;
  for (let i = 0; i < ops.length; i++) {
    const op = ops[i];
    if (!op.alive || op.side !== ark.SideType.ALLY) continue;
    const d = ark.dist(x, y, op.x, op.y);
    if (d <= bestDist) {
      bestDist = d;
      best = op;
    }
  }
  return best;
}

/**
 * Restore the Boss's phase-appropriate animation overrides and resume looping locomotion cleanly.
 */
function restorePhaseAnimsAndMove() {
  if (bossUid === 0 || bossInvuln || transitioning) return;
  const boss = ark.getEntity(bossUid);
  if (!boss || !boss.alive) return;
  if (ark.hasBuff(bossUid, "stun")) return;
  if (inPhase2) {
    ark.replaceAnim(bossUid, { Move: "Move_2", Idle: "Skill_3_Idle", Attack: "Skill_3_Attack" }, true);
    ark.playAnim(bossUid, "Move_2");
  } else {
    ark.replaceAnim(bossUid, {}, true);
    ark.playAnim(bossUid, "Move");
  }
}

/**
 * Stop Boss in place via native `arbiter_cast_lock` and map `Idle -> castAnimKey` so Enemy's
 * native IDLE transition never cuts off the non-looping cast animation early.
 * @param {string} castAnimKey
 * @param {number} durationSec
 */
function playStopCastAnim(castAnimKey, durationSec) {
  if (bossUid === 0) return;
  if (inPhase2) {
    ark.replaceAnim(
      bossUid,
      { Move: "Move_2", Idle: castAnimKey, Attack: "Skill_3_Attack" },
      true
    );
  } else {
    ark.replaceAnim(bossUid, { Idle: castAnimKey }, true);
  }
  ark.addBuff(bossUid, BUFF_CAST_LOCK, bossUid, { duration: durationSec });
  ark.playAnim(bossUid, castAnimKey);
}

/**
 * Compute Phase 2 card-call priority rank: SPECIAL (0) > SUPPORT (1) > OTHER (2).
 * @param {number} prof
 * @returns {number}
 */
function cardPriorityRank(prof) {
  if (prof === ark.ProfessionCategory.SPECIAL) return 0;
  if (prof === ark.ProfessionCategory.SUPPORT) return 1;
  return 2;
}

/**
 * Execute one Phase 2 hand-card call: clear previous round's DoT, pick highest-priority
 * ready operator card (`SPECIAL > SUPPORT > OTHER`), override raw cost to 0, and move to leftmost (`index 0`).
 */
function performCardCall() {
  if (bossUid === 0 || !inPhase2 || bossInvuln) return;
  const boss = ark.getEntity(bossUid);
  if (!boss || !boss.alive) return;

  clearAllPunishDots();
  calledCardKey = "";
  ark.stageCancelScheduled("arbiter_cost_clear");
  ark.clearRawCostOverride();

  const cards = ark.listDeckCards();
  const nonOpMask = ark.ProfessionCategory.TOKEN | ark.ProfessionCategory.TRAP;
  /** @type {ArkCardInfo | null} */
  let picked = null;
  let bestRank = 99;

  for (let i = 0; i < cards.length; i++) {
    const c = cards[i];
    if (c.isTokenCard || c.isHidden) continue;
    if (!c.readyToSpawn || c.remainingCnt <= 0 || c.state !== 1) continue;
    if ((c.profession & nonOpMask) !== 0) continue;
    const rank = cardPriorityRank(c.profession);
    if (rank < bestRank) {
      bestRank = rank;
      picked = c;
      if (rank === 0) break;
    }
  }

  if (!picked) {
    ark.pushEvent({ kind: "card_call_skipped", reason: "no_ready_operator_card" });
    return;
  }

  calledCardKey = picked.key;
  /** @type {Record<string, number>} */
  const costMap = {};
  costMap[picked.key] = 0;
  ark.overrideRawCosts("arbiter_call_card", costMap, -1);
  ark.sortDeck();
  ark.moveCardToIndex(picked.key, 0);
  playStopCastAnim("Edict", EDICT_CAST_LOCK_SEC);
  ark.spawnEffect("logos_skill2_start_01", bossUid, { source: bossUid });
  ark.spawnEffect("logos_skill2_buff_01", bossUid, { source: bossUid });

  ark.incMetric("card_calls", 1);
  ark.pushEvent({
    kind: "card_called",
    cardKey: picked.key,
    profession: picked.profession,
    rank: bestRank,
  });
}

/**
 * Fire 1 captured projectile at its original shooter (or nearest live operator).
 */
function fireCapturedVolley() {
  if (bossUid === 0 || bossInvuln) return;
  const boss = ark.getEntity(bossUid);
  if (!boss || !boss.alive) return;
  if (ark.hasBuff(bossUid, "stun")) return;

  /** @type {CapturedProj | null} */
  let item = null;
  /** @type {ArkProjectileSnapshot | null} */
  let pSnap = null;
  while (captured.length > 0) {
    const cand = captured.shift();
    if (!cand) break;
    capturedSet.delete(cand.uid);
    const snap = ark.getProjectile(cand.uid);
    if (snap && !snap.isStopped) {
      item = cand;
      pSnap = snap;
      break;
    }
  }
  syncCapturedMetric();
  if (!item || !pSnap) return;

  /** @type {ArkEntitySnapshot | null} */
  let target = ark.getEntity(item.shooterUid);
  if (
    !target ||
    !target.alive ||
    target.side !== ark.SideType.ALLY ||
    ark.dist(boss.x, boss.y, target.x, target.y) > VOLLEY_RANGE
  ) {
    target = findNearestOperator(boss.x, boss.y, VOLLEY_RANGE);
  }
  if (!target) {
    captured.unshift(item);
    capturedSet.add(item.uid);
    syncCapturedMetric();
    return;
  }

  const dx = target.x - pSnap.x;
  const dy = target.y - pSnap.y;
  const dist = Math.sqrt(dx * dx + dy * dy);
  const ux = dist > 0.01 ? dx / dist : -1.0;
  const uy = dist > 0.01 ? dy / dist : 0.0;

  // Preserve the original shooter's snapshotted ATK via `atkScale = capturedAtk / boss.atk`
  // so BattleFormula computes full DEF/MR mitigation directly from the hijacked shot's real ATK!
  const effectiveAtkScale =
    item.capturedAtk > 0 && boss.atk > 0 ? item.capturedAtk / boss.atk : 1.0;

  // Stop in place cleanly while flinging the captured projectile back at a clearly readable speed.
  playStopCastAnim("Volley", VOLLEY_CAST_LOCK_SEC);
  ark.setProjectileLifeTime(item.uid, pSnap.currentTime + 6.0);
  ark.setProjectileTrajectory(item.uid, {
    kind: "rebound",
    vx: ux * VOLLEY_SPEED,
    vy: uy * VOLLEY_SPEED,
    maxBounces: 0,
    bounceOnHighland: false,
    bounceOnBounds: true,
    dealDamage: true,
    targetSide: ark.SideType.ALLY,
    hitRadius: VOLLEY_HIT_RADIUS,
    hitCooldown: 0.5,
    damageType: item.damageType,
    atkScale: effectiveAtkScale,
    sourceUid: bossUid,
  });
  firedSet.add(item.uid);
  ark.spawnEffect("logos_skill3_start_02", bossUid, { source: bossUid });

  ark.incMetric("volley_fired", 1);
  ark.pushEvent({
    kind: "volley_fired",
    projUid: item.uid,
    shooterId: item.shooterId,
    capturedAtk: item.capturedAtk,
    damageType: item.damageType,
    targetId: target.id,
    targetUid: target.uid,
    remaining: captured.length,
  });
}

// ============================================================================
// Event Hooks (100% Discrete Event-Driven — ZERO `tick`!)
// ============================================================================

ark.on("enemyBorn", (e) => {
  if (e.id !== BOSS_ID) return;
  bossUid = e.uid;
  inPhase2 = false;
  bossInvuln = false;
  transitioning = false;
  callTimerStarted = false;
  calledCardKey = "";
  punishStacks = 0;
  captured = [];
  capturedSet.clear();
  firedSet.clear();
  ark.setMetric("phase", 1);
  ark.setMetric("rebirths", 0);
  ark.setMetric("captured_count", 0);
  ark.setMetric("punish_stacks", 0);
});

ark.on("beforeSetHp", (ctx) => {
  if (bossUid === 0 || ctx.uid !== bossUid) return;
  if (ctx.value > 0) return;

  if (bossInvuln) {
    return 1;
  }
  if (!inPhase2 && !transitioning) {
    transitioning = true;
    bossInvuln = true;
    ark.addBuff(bossUid, BUFF_INVULN, bossUid, null);
    ark.replaceAnim(bossUid, { Move: "Phase_Shift", Idle: "Phase_Shift" }, true);
    ark.playAnim(bossUid, "Phase_Shift");
    ark.spawnEffect("logos_skill3_start_01_l", bossUid, { source: bossUid });
    ark.incMetric("rebirths", 1);
    ark.pushEvent({ kind: "phase_transition_start", fromPhase: 1, toPhase: 2 });
    ark.stageCancelScheduled("arbiter_rebirth");
    ark.stageSchedule(1, "arbiter_refill_hp", { uid: bossUid }, { groupKey: "arbiter_rebirth" });
    ark.stageSchedule(REBIRTH_FRAMES, "arbiter_enter_p2", { uid: bossUid }, { groupKey: "arbiter_rebirth" });
    return 1;
  }
});

ark.on("stageTimer", (ev) => {
  const payload = /** @type {{ uid?: number }} */ (ev.payload || {});
  if (ev.tag === "arbiter_clear_cost_override") {
    if (calledCardKey === "") {
      ark.clearRawCostOverride();
    }
    return;
  }
  if (bossUid === 0 || payload.uid !== bossUid) return;
  const boss = ark.getEntity(bossUid);
  if (!boss || !boss.alive) return;

  if (ev.tag === "arbiter_refill_hp") {
    if (boss.maxHp > 0) {
      ark.setHp(bossUid, boss.maxHp);
    }
    return;
  }
  if (ev.tag === "arbiter_enter_p2") {
    transitioning = false;
    bossInvuln = false;
    inPhase2 = true;
    ark.removeBuff(bossUid, BUFF_INVULN);
    ark.addBuff(bossUid, BUFF_PHASE2, bossUid, null);
    ark.replaceAnim(bossUid, { Move: "Move_2", Idle: "Skill_3_Idle", Attack: "Skill_3_Attack" }, true);
    ark.playAnim(bossUid, "Move_2");
    const refreshed = ark.getEntity(bossUid);
    if (refreshed && refreshed.alive && refreshed.maxHp > 0) {
      ark.setHp(bossUid, refreshed.maxHp);
    }
    ark.setMetric("phase", 2);
    if (!callTimerStarted) {
      callTimerStarted = true;
      ark.addBuff(bossUid, BUFF_CALL_TIMER, bossUid, null);
    }
    ark.pushEvent({
      kind: "phase_entered",
      phase: 2,
      maxHp: refreshed ? refreshed.maxHp : boss.maxHp,
      atk: refreshed ? refreshed.atk : boss.atk,
    });
  }
});

ark.on("projectileAuraEnter", (proj, owner, auraId) => {
  if (bossUid === 0 || bossInvuln) return;
  if (!owner || owner.uid !== bossUid || auraId !== CAPTURE_AURA_ID) return;
  if (captured.length >= MAX_CAPTURED_PROJECTILES) return;
  if (capturedSet.has(proj.uid) || firedSet.has(proj.uid)) return;

  const boss = ark.getEntity(bossUid);
  if (!boss || !boss.alive) return;
  if (ark.hasBuff(bossUid, "stun")) return;

  const src = ark.getEntity(proj.sourceUid);
  if (!src || src.side !== ark.SideType.ALLY) return;
  if (src.profession === ark.ProfessionCategory.MEDIC) return;

  // Seamlessly curve the incoming projectile into orbit from its exact entry angle on the 0.7-tile perimeter!
  const dx = proj.x - boss.x;
  const dy = proj.y - boss.y;
  const captureDist = Math.hypot(dx, dy);
  const startAngle =
    captureDist > 1e-4
      ? Math.atan2(dy, dx)
      : captured.length * ((Math.PI * 2) / MAX_CAPTURED_PROJECTILES);
  ark.setProjectileLifeTime(proj.uid, proj.currentTime + 60.0);
  const ok = ark.setProjectileTrajectory(proj.uid, {
    kind: "orbit",
    centerUid: bossUid,
    radius: CAPTURE_ORBIT_RADIUS,
    angularSpeed: 3.2,
    startAngle,
    dealDamage: false,
    hitRadius: 0.0,
    sourceUid: bossUid,
  });
  if (!ok) return;

  ark.spawnEffect("logos_talent_hit_01", bossUid, { source: bossUid });
  const capturedAtk = src.atk > 0 ? src.atk : boss.atk;
  const isArtsShooter =
    src.profession === ark.ProfessionCategory.CASTER ||
    src.profession === ark.ProfessionCategory.SUPPORT;
  const damageType = isArtsShooter ? ark.DamageType.MAGICAL : ark.DamageType.PHYSICAL;

  captured.push({
    uid: proj.uid,
    shooterUid: proj.sourceUid,
    shooterId: src.id,
    key: proj.key,
    capturedAtk,
    damageType,
  });
  capturedSet.add(proj.uid);
  ark.incMetric("captured_total", 1);
  syncCapturedMetric();
  ark.pushEvent({
    kind: "projectile_captured",
    projUid: proj.uid,
    key: proj.key,
    shooterUid: proj.sourceUid,
    shooterId: src.id,
    capturedAtk,
    damageType,
    captureDist: Math.round(captureDist * 1000) / 1000,
    count: captured.length,
  });
});

ark.on("projectileCustomHit", (proj, target, damage) => {
  if (!firedSet.has(proj.uid)) return;
  firedSet.delete(proj.uid);
  ark.stopProjectile(proj.uid);
  ark.spawnEffect("logos_skill3_hit_01", target.uid, { source: bossUid });
  ark.incMetric("volley_hits", 1);
  ark.pushEvent({
    kind: "volley_hit",
    projUid: proj.uid,
    targetId: target.id,
    targetUid: target.uid,
    damage,
  });
});

ark.on("projectileStop", (proj) => {
  removeCapturedUid(proj.uid);
  firedSet.delete(proj.uid);
});

ark.on("buffStart", (buffKey, ownerUid) => {
  if (ownerUid !== bossUid) return;
  if (buffKey === "stun") {
    ark.replaceAnim(bossUid, { Move: "Stun", Idle: "Stun" }, true);
    ark.playAnim(bossUid, "Stun");
  }
});

ark.on("buffFinish", (buffKey, ownerUid) => {
  if (ownerUid !== bossUid) return;
  if (buffKey === BUFF_CAST_LOCK) {
    restorePhaseAnimsAndMove();
    return;
  }
  if (buffKey === "stun") {
    if (inPhase2) {
      ark.replaceAnim(bossUid, { Move: "Move_2", Idle: "Skill_3_Idle", Attack: "Skill_3_Attack" }, true);
      ark.playAnim(bossUid, "Move_2");
    } else {
      ark.replaceAnim(bossUid, {}, true);
      ark.playAnim(bossUid, "Move");
    }
    // Clear the 0-cost override cleanly after the official stun window (safely after deploy DP deduction)
    // as long as a new call hasn't started.
    if (calledCardKey === "") {
      ark.clearRawCostOverride();
    }
  }
});

ark.on("actionNode", (actionName, snapshot) => {
  if (actionName === "ark.js.arbiter.fire_volley") {
    fireCapturedVolley();
    return true;
  }
  if (actionName === "ark.js.arbiter.call_card") {
    performCardCall();
    return true;
  }
  if (actionName === "ark.js.arbiter.punish_dot_tick") {
    if (bossUid === 0 || punishStacks <= 0) return true;
    const boss = ark.getEntity(bossUid);
    if (!boss || !boss.alive) return true;
    const tgtUid =
      snapshot.targetUid !== 0 && snapshot.targetUid !== bossUid
        ? snapshot.targetUid
        : snapshot.sourceUid;
    if (tgtUid === 0 || tgtUid === bossUid) return true;
    const dmg = ark.dealDamage(
      bossUid,
      tgtUid,
      ark.DamageType.MAGICAL,
      PUNISH_DOT_ATK_SCALE_PER_STACK * punishStacks,
      ark.ApplyWay.RANGED,
      ark.AttackType.BUFF
    );
    ark.spawnEffect("logos_talent_hit_01", tgtUid, { source: bossUid });
    ark.incMetric("punish_dot_ticks", 1);
    ark.incMetric("punish_dot_damage", dmg);
    return true;
  }
  return true;
});

ark.on("characterBorn", (ent) => {
  if (bossUid === 0 || !inPhase2 || bossInvuln) return;
  if (ent.side !== ark.SideType.ALLY || ent.isToken || ent.isTrap || ent.isAllyMover) return;

  if (calledCardKey !== "") {
    if (ent.id === calledCardKey) {
      // Answered the call: clear captured projectiles & inflict official 3s BuffDB `"stun"`!
      // Note: Do NOT clearRawCostOverride() synchronously inside characterBorn,
      // because BattleController deducts card.cost immediately after OnBorn;
      // schedule a 1-frame clear so 0-cost override clears immediately after DP deduction
      // even if `"stun"` is resisted or prevented (also guarded in `buffFinish("stun")`).
      const answeredKey = calledCardKey;
      calledCardKey = "";
      const cleared = clearAllCapturedProjectiles();
      ark.spawnEffect("logos_skill3_range_end_01", bossUid, { source: bossUid });
      ark.addBuff(bossUid, "stun", ent.uid, { stun: 3.0 });
      ark.stageCancelScheduled("arbiter_cost_clear");
      ark.stageSchedule(1, "arbiter_clear_cost_override", { uid: bossUid }, { groupKey: "arbiter_cost_clear" });
      ark.incMetric("call_answered", 1);
      ark.pushEvent({
        kind: "call_answered",
        cardKey: answeredKey,
        clearedProjectiles: cleared,
      });
      return;
    }

    // Wrong card played while a call is active: stack field-wide magical DoT until next call!
    punishStacks += 1;
    ark.setMetric("punish_stacks", punishStacks);
    ark.incMetric("wrong_card_deploys", 1);
    const ops = ark.listOperators();
    for (let i = 0; i < ops.length; i++) {
      const op = ops[i];
      if (!op.alive) continue;
      if (op.uid === ent.uid) {
        for (let k = 0; k < punishStacks; k++) {
          ark.addBuff(op.uid, BUFF_PUNISH_DOT, bossUid, null);
        }
      } else {
        ark.addBuff(op.uid, BUFF_PUNISH_DOT, bossUid, null);
      }
    }
    ark.pushEvent({
      kind: "wrong_card_punish",
      cardKey: ent.id,
      expectedKey: calledCardKey,
      punishStacks,
    });
    return;
  }

  if (punishStacks > 0) {
    for (let k = 0; k < punishStacks; k++) {
      ark.addBuff(ent.uid, BUFF_PUNISH_DOT, bossUid, null);
    }
  }
});

ark.on("entityFinish", (ent, _reason) => {
  if (ent.uid !== bossUid) return;
  ark.stageCancelScheduled("arbiter_rebirth");
  ark.stageCancelScheduled("arbiter_cost_clear");
  calledCardKey = "";
  ark.clearRawCostOverride();
  clearAllPunishDots();
  clearAllCapturedProjectiles();
  bossUid = 0;
  inPhase2 = false;
  bossInvuln = false;
  transitioning = false;
  callTimerStarted = false;
});
