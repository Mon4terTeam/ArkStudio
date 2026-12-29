// @ts-check
/// <reference path="../../native/ark-engine.d.ts" />

/**
 * char_custom_ember_cantor — 「歌者」
 *
 * Strictly zero-`tick` event-driven helper scoped ONLY to:
 *   1. Talent 2 「哀歌」 (`elementBreak` global listener):
 *      - Any ally (including Tokens/summons) elemental injury burst -> permanent +5% ATK stack (max 4).
 *      - Any enemy elemental injury burst -> permanent +5 ASPD stack (max 4).
 *   2. S3 「悼亡」 attack-paced random healing (`abilityCastStart` on native `mode_1` Heal ability):
 *      - Fires on Singer's real attack cadence (`base_attack_time / (attack_speed / 100)`, scaling with T2 ASPD!)
 *        even when all allies in range are at full HP, while preserving `Idle_2_loop` wings animation.
 *      - Randomly selects 3 allied operators inside S3 `y-8` aura range (preferring distinct targets; repeats
 *        allowed when fewer than 3 operators are in range), healing each for 100% ATK with official
 *        Eyjafjalla the Hvit Aska S3 VFX (`agoat2_skill_03_hit_01`).
 *   3. S3 「悼亡」 damage/heal -> elemental injury refraction (`afterApplyModifier`):
 *      - Enemy bearing native aura buff `ember_cantor_s3_enemy_echo`:
 *          MAGICAL -> +25% FIRE EP (capped at 500 per hit)
 *          PHYSICAL -> +25% WATER EP (capped at 500 per hit)
 *          PURE -> +25% SANITY EP (capped at 500 per hit)
 *      - Ally bearing native aura buff `ember_cantor_s3_ally_frenzy`:
 *          HEAL -> +60% ANGER EP
 *
 * All auras, T1 regeneration (80/s), T2 ATK/ASPD stack buffs, S1「礼赞」AOEDamage + 15% ANGER EP,
 * S2「颂词」ToggleSkill + splash, and S3「悼亡」y-8 range + ash-white border VFX + native attack cadence
 * run natively in C#/C++.
 */

const ENEMY_ECHO_RATIO = 0.25;
const ENEMY_ECHO_MAX_EP = 500.0;
const ALLY_FRENZY_RATIO = 0.6;
const S3_RANDOM_HEAL_COUNT = 3;
const S3_RANDOM_HEAL_ATK_SCALE = 1.0;
const S3_RANDOM_HEAL_VFX = "agoat2_skill_03_hit_01";
const FAMILY_GROUP_ATTACK = 0; // Torappu.Battle.Ability.FamilyGroup.ATTACK

/** @type {number} */
let cantorUid = 0;

ark.on("characterBorn", (ent) => {
  if (!ent.isToken && ent.id === "char_custom_ember_cantor") {
    cantorUid = ent.uid;
  }
});

ark.on("entityFinish", (ent) => {
  if (ent.uid === cantorUid) {
    cantorUid = 0;
  }
});

// Talent 2 「哀歌」: permanent stacking buff on global ally (incl. summons/tokens) & enemy EP breaks
ark.on("elementBreak", (target, elementType, elementName) => {
  if (!cantorUid) return;
  const cantor = ark.getEntity(cantorUid);
  if (!cantor || !cantor.alive) return;

  if (target.side === ark.SideType.ALLY) {
    ark.addBuff(cantorUid, "ember_cantor_t2_atk_stack", cantorUid, null);
    ark.incMetric("t2_ally_ep_break_stacks");
    ark.pushEvent({
      ev: "cantor_t2_ally_break",
      targetUid: target.uid,
      targetId: target.id,
      isToken: target.isToken,
      elementType,
      elementName,
      frame: ark.frame(),
    });
  } else if (target.side === ark.SideType.ENEMY) {
    ark.addBuff(cantorUid, "ember_cantor_t2_aspd_stack", cantorUid, null);
    ark.incMetric("t2_enemy_ep_break_stacks");
    ark.pushEvent({
      ev: "cantor_t2_enemy_break",
      targetUid: target.uid,
      targetId: target.id,
      elementType,
      elementName,
      frame: ark.frame(),
    });
  }
});

// S3 「悼亡」: attack-paced random 3-ally heal driven by native `mode_1` attack cadence (scales with ASPD!)
ark.on("abilityCastStart", (ev) => {
  if (!cantorUid || ev.ownerUid !== cantorUid || ev.familyGroup !== FAMILY_GROUP_ATTACK) return;
  if (!ark.hasBuff(cantorUid, "ember_cantor_s3_border")) return;

  const cantor = ark.getEntity(cantorUid);
  if (!cantor || !cantor.alive) return;

  // Collect injured (non-full-HP) allied operators inside Singer's native S3 range aura (`ember_cantor_s3_ally_frenzy`).
  const ops = ark.listOperators();
  /** @type {ArkEntitySnapshot[]} */
  const candidates = [];
  for (let i = 0; i < ops.length; i++) {
    const op = ops[i];
    if (!op.alive || op.side !== ark.SideType.ALLY) continue;
    if (op.isToken || op.isTrap || op.isAllyMover) continue;
    if (op.isHealFree || op.hp >= op.maxHp) continue;
    if (!ark.hasBuff(op.uid, "ember_cantor_s3_ally_frenzy")) continue;
    candidates.push(op);
  }
  if (candidates.length === 0) return;

  // Deterministic UID sort before Fisher-Yates shuffle via deterministic `ark.random()`.
  candidates.sort((a, b) => a.uid - b.uid);
  for (let i = candidates.length - 1; i > 0; i--) {
    const j = Math.floor(ark.random() * (i + 1));
    const tmp = candidates[i];
    candidates[i] = candidates[j];
    candidates[j] = tmp;
  }

  /** @type {ArkEntitySnapshot[]} */
  const picked = [];
  const uniqueTake = Math.min(S3_RANDOM_HEAL_COUNT, candidates.length);
  for (let i = 0; i < uniqueTake; i++) {
    picked.push(candidates[i]);
  }
  while (picked.length < S3_RANDOM_HEAL_COUNT) {
    const idx = Math.floor(ark.random() * candidates.length);
    picked.push(candidates[idx]);
  }

  const healAmount = cantor.atk * S3_RANDOM_HEAL_ATK_SCALE;
  for (let i = 0; i < picked.length; i++) {
    const tgt = picked[i];
    ark.heal(cantorUid, tgt.uid, healAmount);
    ark.spawnEffect(S3_RANDOM_HEAL_VFX, tgt.uid, { source: cantorUid });
  }

  ark.incMetric("s3_random_heal_pulses", 1);
  ark.incMetric("s3_random_heal_casts", picked.length);
  if (candidates.length >= S3_RANDOM_HEAL_COUNT) {
    ark.incMetric("s3_random_heal_unique_pulses", 1);
  } else {
    ark.incMetric("s3_random_heal_repeat_pulses", 1);
  }
  ark.pushEvent({
    ev: "s3_attack_heal_pulse",
    frame: ark.frame(),
    cooldown: Number(ev.cooldown.toFixed(3)),
    atk: Number(cantor.atk.toFixed(1)),
    aspd: Number(cantor.aspd.toFixed(1)),
    pickedUids: picked.map((p) => p.uid),
  });
});

ark.on("afterApplyModifier", (ctx) => {
  const mod = ctx.mod;
  if (!ctx.applied || mod.isCancelled || mod.value <= 0) return;

  if (mod.isDamage && ark.hasBuff(ctx.targetUid, "ember_cantor_s3_enemy_echo")) {
    /** @type {number} */
    let elem = ark.ElementType.NONE;
    if (mod.damageType === ark.DamageType.MAGICAL) {
      elem = ark.ElementType.FIRE;
    } else if (mod.damageType === ark.DamageType.PHYSICAL) {
      elem = ark.ElementType.WATER;
    } else if (mod.damageType === ark.DamageType.PURE) {
      elem = ark.ElementType.SANITY;
    }
    if (elem !== ark.ElementType.NONE) {
      const rawEp = Math.min(ENEMY_ECHO_MAX_EP, mod.value * ENEMY_ECHO_RATIO);
      const srcUid = cantorUid || mod.sourceUid || ctx.targetUid;
      ark.dealElementDamage(srcUid, ctx.targetUid, elem, rawEp, true);
      ark.incMetric("s3_enemy_echo_procs");
    }
    return;
  }

  if (mod.isHeal && ark.hasBuff(ctx.targetUid, "ember_cantor_s3_ally_frenzy")) {
    const rawEp = mod.value * ALLY_FRENZY_RATIO;
    const srcUid = cantorUid || mod.sourceUid || ctx.targetUid;
    ark.dealElementDamage(srcUid, ctx.targetUid, ark.ElementType.ANGER, rawEp, true);
    ark.incMetric("s3_ally_frenzy_procs");
  }
});
