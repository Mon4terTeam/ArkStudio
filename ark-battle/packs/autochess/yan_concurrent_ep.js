// @ts-check
/// <reference path="../../native/ark-engine.d.ts" />
/**
 * AutoChess Mode Mod: 6-Yan Conditional Concurrent Elemental Bursts (`ac.mod.yan_concurrent_ep`).
 *
 * Behavior (0-tick, 100% discrete event-driven):
 *   - Official 2.8.01 AutoChess applies `act3autochess_bond_eff_yan[enemy]` via `GlobalBuff`
 *     (`env_gbuff_new`). Inside `ON_BUFF_START`, the buff immediately self-finishes whenever
 *     the player's `yanShip` count < 6, while 6-Yan keeps the buff alive on the enemy.
 *   - On first spawn, `PreprocessEnemy` attaches the buff before `Enemy.OnBorn` completes, so
 *     `enemyBorn` enables concurrent / non-competing EP bars immediately for active 6-Yan waves
 *     while leaving 3-Yan and non-Yan waves 100% vanilla.
 *   - On Reborn enemies and multi-phase Bosses, `GlobalBuff` performs a two-pass refresh
 *     (`buffFinish` -> `buffStart`) without firing `enemyBorn`; `buffStart` schedules a
 *     deterministic 1-frame `stageTimer` (`yan6_resync`) so concurrent EP bars are reliably
 *     re-enabled once `BuffContainer.AddBuff` and `ON_BUFF_START` settle.
 *   - `ownedUids` tracks only enemy UIDs enabled by this script so `buffFinish` never disables
 *     externally managed units, and `entityFinish` cleans up finished UIDs.
 */

(() => {
  const YAN_6_ENEMY_BUFF = "act3autochess_bond_eff_yan[enemy]";
  const RESYNC_TIMER_TAG = "yan6_resync";
  /** @type {Set<number>} */
  const ownedUids = new Set();

  /** @param {number} uid */
  function syncEnemyYan6(uid) {
    if (!uid) return;
    const ent = ark.getEntity(uid);
    if (!ent || !ent.alive || ent.side !== ark.SideType.ENEMY || ent.isAllyMover) return;
    if (!ark.hasBuff(uid, YAN_6_ENEMY_BUFF)) return;
    const st = ark.getEpState(uid);
    if (st && st.independentBars) return;
    ark.setIndependentEpBars(true, uid);
    ownedUids.add(uid);
    ark.incMetric("yan6_concurrent_ep_enabled_enemies", 1);
  }

  // Immediate first-spawn activation after `PreprocessEnemy` + `ON_BUFF_START` self-check.
  ark.on("enemyBorn", (e) => {
    if (e && e.uid) syncEnemyYan6(e.uid);
  });

  // Cover post-spawn attachments & Reborn / multi-phase Boss `GlobalBuff` two-pass refresh
  // (`buffFinish` -> `buffStart` without `enemyBorn`) via a deterministic 1-frame `stageTimer`.
  ark.on("buffStart", (buffKey, ownerUid) => {
    if (buffKey !== YAN_6_ENEMY_BUFF || !ownerUid) return;
    syncEnemyYan6(ownerUid);
    ark.stageSchedule(1, RESYNC_TIMER_TAG, { uid: ownerUid });
  });

  ark.on("stageTimer", (ev) => {
    if (ev && ev.tag === RESYNC_TIMER_TAG && ev.payload && ev.payload.uid) {
      syncEnemyYan6(ev.payload.uid);
    }
  });

  ark.on("buffFinish", (buffKey, ownerUid) => {
    if (buffKey !== YAN_6_ENEMY_BUFF || !ownerUid) return;
    if (!ownedUids.has(ownerUid) || ark.hasBuff(ownerUid, YAN_6_ENEMY_BUFF)) return;
    const st = ark.getEpState(ownerUid);
    if (st && st.independentBars) {
      ark.setIndependentEpBars(false, ownerUid);
      ark.incMetric("yan6_concurrent_ep_disabled_enemies", 1);
    }
    ownedUids.delete(ownerUid);
  });

  ark.on("entityFinish", (entity) => {
    if (entity && entity.uid) ownedUids.delete(entity.uid);
  });
})();
