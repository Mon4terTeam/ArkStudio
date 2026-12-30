// @ts-check
/// <reference path="../../../native/ark-engine.d.ts" />
/**
 * Shared Mechanic Pack: 紊乱损伤 (`mech.disorder_ep`, custom element `disorder`).
 *
 * Mounted automatically whenever ANY unit, boss, stage, or mode mod declares
 * `"requires": ["mech.disorder_ep"]` (or `"provide:element:disorder"`).
 * Normal stages that do not depend on `disorder` never mount this script.
 *
 * Rules:
 *   - Enemy Disorder Break (`ep_break_disorder_enemy`, 10s, 6000 instant Elemental dmg):
 *       On active ATTACK/COMBAT casts, 60% chance to PALSY-cancel and discharge a
 *       400% ATK Elemental lightning backlash onto self + up to 2 nearest hostile
 *       enemies within 2.0 tiles, applying +30% non-stacking Fragile (`weak[limit]`, 10s)
 *       and 250 secondary `disorder` EP.
 *   - Ally Disorder Break (`ep_break_disorder_char`, 10s):
 *       On active ATTACK/COMBAT/SKILL casts, 40% chance to PALSY-cancel and take
 *       500 Pure self-damage.
 */

const DISORDER_BACKLASH_RADIUS = 2.0;
const DISORDER_BACKLASH_MAX_TARGETS = 3;
const DISORDER_BACKLASH_ATK_SCALE = 4.0;
const DISORDER_BACKLASH_EP = 250.0;
const DISORDER_WEAK_SCALE = 1.3;
const DISORDER_WEAK_DURATION = 10.0;
const ALLY_DISORDER_SELF_DAMAGE = 500.0;

let inDisorderBacklash = false;
let inBacklashEpInflict = false;

ark.on("abilityCastStart", (ctx) => {
  if (ctx.isCancelled || ctx.spellCnt !== 0) return;

  // 1. Global Enemy Disorder Break — Scheme B (60% cancel ONLY on actual ATTACK/COMBAT casts)
  if (
    !inDisorderBacklash &&
    ctx.depth === 0 &&
    ctx.ownerSide === ark.SideType.ENEMY &&
    ctx.ownerIsEnemy &&
    ctx.category === ark.AbilityCategory.ACTIVE &&
    !ctx.ignorePalsyInterrupt &&
    (ctx.familyGroup === ark.AbilityFamilyGroup.ATTACK ||
      ctx.familyGroup === ark.AbilityFamilyGroup.COMBAT) &&
    (ctx.isDamage || ctx.isEpDamage) &&
    ark.hasBuff(ctx.ownerUid, "ep_break_disorder_enemy")
  ) {
    const src = ark.getEntity(ctx.ownerUid);
    if (src && src.alive && src.side === ark.SideType.ENEMY && !src.isAllyMover) {
      ark.incMetric("enemy_disorder_atk_rolls", 1);
      if (ark.dice(0.6)) {
        ctx.cancel(ark.AbilityFinishReason.PALSY, false);

        /** @type {Array<{ ent: ArkEntitySnapshot; dist: number }>} */
        const neighbors = [];
        const allEnemies = ark.listEnemies();
        for (let i = 0; i < allEnemies.length; i++) {
          const e = allEnemies[i];
          if (!e || !e.alive || e.uid === ctx.ownerUid) continue;
          if (e.side !== ark.SideType.ENEMY || e.isAllyMover || e.isTargetFree) continue;
          const d = ark.dist(src.x, src.y, e.x, e.y);
          if (d <= DISORDER_BACKLASH_RADIUS + 1e-6) {
            neighbors.push({ ent: e, dist: d });
          }
        }
        neighbors.sort((a, b) => (a.dist !== b.dist ? a.dist - b.dist : a.ent.uid - b.ent.uid));
        const chosenNeighbors = neighbors.slice(0, DISORDER_BACKLASH_MAX_TARGETS - 1);

        // Strike neighbors first while `src` is alive for line VFX + attribution, then `src`
        const strikeTargets = chosenNeighbors.map((n) => n.ent);
        strikeTargets.push(src);

        const strikeElemDmg = src.atk * DISORDER_BACKLASH_ATK_SCALE;
        let volleyDmgTotal = 0;
        let volleyEpTotal = 0;
        let volleyArcs = 0;
        /** @type {Array<{ uid: number; id: string; self: boolean; dealt: number; weakScale: number; epDealt: number }>} */
        const struckSummary = [];

        inDisorderBacklash = true;
        try {
          for (let i = 0; i < strikeTargets.length; i++) {
            const liveTarget = ark.getEntity(strikeTargets[i].uid);
            if (!liveTarget || !liveTarget.alive) continue;

            if (liveTarget.uid !== ctx.ownerUid) {
              if (
                ark.spawnLineEffect("leizi_skill_02_line", ctx.ownerUid, liveTarget.uid, {
                  source: ctx.ownerUid,
                  duration: 0.45,
                })
              ) {
                volleyArcs += 1;
                ark.incMetric("enemy_disorder_line_vfx", 1);
              }
              ark.spawnEffect("leizi_skill_02_hit", liveTarget.uid, { source: ctx.ownerUid });
              ark.spawnEffect("common_061_numb_hit_01", liveTarget.uid, { source: ctx.ownerUid });
            } else {
              ark.spawnEffect("leizi2_talent_02_hit_02", ctx.ownerUid, { source: ctx.ownerUid });
              ark.spawnEffect("leizi_skill_02_hit", ctx.ownerUid, { source: ctx.ownerUid });
            }

            const dealt = ark.dealRawDamage(
              ctx.ownerUid,
              liveTarget.uid,
              ark.DamageType.ELEMENT,
              strikeElemDmg,
              ark.ApplyWay.NONE,
              ark.AttackType.BUFF,
              false
            );
            volleyDmgTotal += dealt;
            ark.incMetric("enemy_disorder_strike_hits", 1);
            ark.incMetric("enemy_disorder_elem_total", dealt);

            let epDealt = 0;
            const postDmg = ark.getEntity(liveTarget.uid);
            if (postDmg && postDmg.alive) {
              ark.addBuff(liveTarget.uid, "weak[limit]", ctx.ownerUid, {
                damage_scale: DISORDER_WEAK_SCALE,
                "weak[limit]": DISORDER_WEAK_DURATION,
              });
              ark.incMetric("enemy_disorder_fragile_applied", 1);

              inBacklashEpInflict = true;
              try {
                epDealt = ark.dealCustomElementDamage(
                  ctx.ownerUid,
                  liveTarget.uid,
                  "disorder",
                  DISORDER_BACKLASH_EP
                );
              } finally {
                inBacklashEpInflict = false;
              }
              if (epDealt > 0) {
                volleyEpTotal += epDealt;
                ark.incMetric("enemy_disorder_backlash_ep_hits", 1);
                ark.incMetric("enemy_disorder_backlash_ep_total", epDealt);
              }
            }

            struckSummary.push({
              uid: liveTarget.uid,
              id: liveTarget.id,
              self: liveTarget.uid === ctx.ownerUid,
              dealt: Number(dealt.toFixed(1)),
              weakScale: DISORDER_WEAK_SCALE,
              epDealt: Number(epDealt.toFixed(1)),
            });
          }
        } finally {
          inDisorderBacklash = false;
        }

        ark.incMetric("enemy_disorder_procs", 1);
        if (struckSummary.length >= 2) ark.incMetric("enemy_disorder_multi_target_procs", 1);
        if (struckSummary.length >= 3) ark.incMetric("enemy_disorder_triple_target_procs", 1);
        ark.pushEvent({
          ev: "enemy_disorder_backlash",
          attackerUid: ctx.ownerUid,
          attackerId: src.id,
          familyGroup: ctx.familyGroup,
          applyWay: ctx.applyWay,
          targetCount: struckSummary.length,
          arcsSpawned: volleyArcs,
          volleyDmgTotal: Number(volleyDmgTotal.toFixed(1)),
          volleyEpTotal: Number(volleyEpTotal.toFixed(1)),
          targets: struckSummary,
          frame: ark.frame(),
        });
        return;
      }
    }
  }

  if (ctx.isCancelled) return;

  // 2. Global Ally Disorder Break: 40% Palsy cancel + 500 True self-damage
  if (
    ctx.ownerSide !== ark.SideType.ALLY ||
    ctx.category !== ark.AbilityCategory.ACTIVE ||
    ctx.ignorePalsyInterrupt
  ) {
    return;
  }
  if (
    ctx.familyGroup !== ark.AbilityFamilyGroup.ATTACK &&
    ctx.familyGroup !== ark.AbilityFamilyGroup.COMBAT &&
    ctx.familyGroup !== ark.AbilityFamilyGroup.SKILL
  ) {
    return;
  }
  if (!ctx.isDamage && !ctx.isHeal && !ctx.isEpDamage && !ctx.isEpHeal) return;
  if (!ark.isInElementBreak(ctx.ownerUid, "disorder")) return;

  ark.incMetric("ally_disorder_palsy_rolls", 1);
  if (ark.dice(0.4)) {
    ctx.cancel(ark.AbilityFinishReason.PALSY, false);
    const dmg = ark.dealRawDamage(
      ctx.ownerUid,
      ctx.ownerUid,
      ark.DamageType.PURE,
      ALLY_DISORDER_SELF_DAMAGE,
      ark.ApplyWay.NONE,
      ark.AttackType.BUFF,
      false
    );
    ark.spawnEffect("common_061_palsy_overflow_numb_01", ctx.ownerUid, { source: ctx.ownerUid });
    ark.incMetric("ally_disorder_palsy_cancels", 1);
    ark.incMetric("ally_disorder_self_dmg_total", dmg);
  }
});

ark.on("elementBreak", (ent, _elemId, elementName) => {
  if (!ent || elementName !== "disorder") return;
  const isHostileEnemy = ent.side === ark.SideType.ENEMY && !ent.isAllyMover;
  if (isHostileEnemy) {
    ark.incMetric("enemy_disorder_breaks", 1);
    if (inBacklashEpInflict) {
      ark.incMetric("enemy_disorder_secondary_breaks", 1);
    }
  } else if (ent.side === ark.SideType.ALLY) {
    ark.incMetric("ally_disorder_breaks", 1);
  }
  ark.pushEvent({
    ev: inBacklashEpInflict && isHostileEnemy ? "enemy_disorder_secondary_break" : "disorder_break",
    targetUid: ent.uid,
    targetId: ent.id,
    isEnemy: isHostileEnemy,
    secondary: !!(inBacklashEpInflict && isHostileEnemy),
    frame: ark.frame(),
  });
});

ark.on("elementBreakEnd", (_ent, _elemId, _elementName) => {
  // Handled natively by CustomEpSystem; listener retained to satisfy custom element lifecycle contract.
});
