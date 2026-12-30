// @ts-check
/// <reference path="../../native/ark-engine.d.ts" />
/**
 * AutoChess Mode Mod: 6-Yan Conditional Concurrent Elemental Bursts (`ac.mod.yan_concurrent_ep`).
 *
 * Behavior (0-tick, 100% discrete event-driven):
 *   - Official 2.8.01 6-Yan enemy buff `act3autochess_bond_eff_yan[enemy]` automatically
 *     self-finishes inside `ON_BUFF_START` whenever the player's `yanShip` count < 6.
 *   - Therefore, checking `ark.hasBuff(ownerUid, YAN_6_ENEMY_BUFF)` inside `buffStart`
 *     enables concurrent / non-competing EP bars ONLY on enemies in an active 6-Yan area,
 *     leaving 3-Yan and non-Yan waves 100% vanilla.
 */

(() => {
  const YAN_6_ENEMY_BUFF = "act3autochess_bond_eff_yan[enemy]";

  /** @param {number} uid */
  function syncEnemyYan6(uid) {
    if (!uid) return;
    const ent = ark.getEntity(uid);
    if (!ent || !ent.alive || ent.side !== ark.SideType.ENEMY || ent.isAllyMover) return;
    if (!ark.hasBuff(uid, YAN_6_ENEMY_BUFF)) return;
    const st = ark.getEpState(uid);
    if (st && st.independentBars) return;
    ark.setIndependentEpBars(true, uid);
    ark.incMetric("yan6_concurrent_ep_enabled_enemies", 1);
  }

  ark.on("battleStart", () => {
    const enemies = ark.listEnemies();
    for (let i = 0; i < enemies.length; i++) {
      const e = enemies[i];
      if (e && e.alive) syncEnemyYan6(e.uid);
    }
  });

  // AutoChess attaches `act3autochess_bond_eff_yan[enemy]` inside `PreprocessEnemy`
  // before `Enemy.OnBorn` completes: by `enemyBorn`, 3-Yan has already self-finished
  // the buff while 6-Yan keeps it alive on the registered entity.
  ark.on("enemyBorn", (e) => {
    if (e && e.uid) syncEnemyYan6(e.uid);
  });

  // Also cover buffs applied after `enemyBorn` (check immediately + next frame after
  // `BuffContainer.AddBuff` finishes insertion & `ON_BUFF_START` self-check).
  ark.on("buffStart", (buffKey, ownerUid) => {
    if (buffKey !== YAN_6_ENEMY_BUFF || !ownerUid) return;
    syncEnemyYan6(ownerUid);
    ark.stageSchedule(1, () => syncEnemyYan6(ownerUid));
  });

  ark.on("buffFinish", (buffKey, ownerUid) => {
    if (buffKey !== YAN_6_ENEMY_BUFF || !ownerUid) return;
    const st = ark.getEpState(ownerUid);
    if (st && st.independentBars && !ark.hasBuff(ownerUid, YAN_6_ENEMY_BUFF)) {
      ark.setIndependentEpBars(false, ownerUid);
      ark.incMetric("yan6_concurrent_ep_disabled_enemies", 1);
    }
  });
})();
