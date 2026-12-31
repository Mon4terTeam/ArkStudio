// @ts-check
/// <reference path="../../native/ark-engine.d.ts" />

/**
 * char_krst — 「克里斯滕」
 *
 * Gold-Standard Event-Driven QuickJS-NG Best Practice:
 *   - STRICTLY ZERO `ark.on("tick", ...)` per-frame polling!
 *   - Native-first: base stats, Caster normal attack, pure native `CastSkill` + `astral_s1_atk_up` (30s) /
 *     `astral_s2_atk_up` (12s), official `BuffTemplateDB["slow_down"]` (`astral_orbit_slow_down`: 30% 迟钝 +
 *     official `common_slow_01` VFX), `astral_fragile` (-15 MR), `astral_escort_stance`, skill-bound Beacon
 *     deck injection (`skill_slots: [1]`), and host-death token withdrawal (`astral_host_finish_tokens`)
 *     ALL run natively in C#/C++.
 *   - QuickJS-NG implements strictly Kristen's custom mechanics:
 *     1. PvZ-style Overlay Armor Damage Redirection (`token_custom_astral_aegis` stacked on host operator)
 *     2. Beacon-linked S1 Mecha Deployment (`trap_custom_astral_beacon` -> `enemy_custom_astral_mecha` spawns
 *        at each deployed Beacon tile and immediately reclaims that Beacon; on S1 end Mechas withdraw, orbit
 *        projectiles vanish, and 2 Beacons recharge back into hand)
 *     3. Pure-C++ Hierarchical Star-Planet-Moon Orbiting Projectiles (`planet` orbits Kristen, `moon` orbits
 *        `planet` via `centerProjUid`), both applying official 30% `slow_down` + `astral_fragile` + Talent 2
 *        within 0.7 tiles and cleanly disappearing on `skillEnd` (30s)
 *     4. Synchronous 3-Tier Re-entrant Causal Cascade (`afterApplyModifier` depth 0 -> 1 -> 2), using
 *        Kristen's live `hero.atk * 0.10` PURE damage + 120 SANITY EP + Aegis/Mecha/Hero heal & ES grant
 *     5. S2 Cardinal 4-Way Rebound Prism Orbs with official Box2D Medium Force (`forceLevel = 1`) push
 */

const S1_DURATION_SEC = 30.0;
const BEACON_MAX_STACK = 2;
const TALENT2_PURE_ATK_RATIO = 0.1;
const ORBIT_AURA_RADIUS = 0.7;
const PLANET_ANGULAR_SPEED = Math.PI / 5.0; // 36 deg/s (10.0s per full revolution)
const MOON_ANGULAR_SPEED = (3.0 * Math.PI) / 5.0; // 108 deg/s (3.33s per full revolution around Planet)
const PLANET_VISUAL_SCALE = 1.85;
const MOON_VISUAL_SCALE = 1.55;
const PRISM_ORB_SPEED = 2.0; // Slower readable pinball speed (tiles/sec)
const PRISM_ORB_SCALE = 1.4;
const PRISM_ORB_LIFETIME = 10.0;
const PRISM_ORB_MAX_BOUNCES = 6;
const PRISM_ORB_HIT_RADIUS = 0.55;
const PRISM_ORB_HIT_COOLDOWN = 0.35;
const PRISM_PUSH_FORCE_LEVEL = 1; // Official Arknights Medium Force (中等力度)
const CARDINAL_DIRS = [
  [0, 1],  // UP
  [0, -1], // DOWN
  [-1, 0], // LEFT
  [1, 0],  // RIGHT
];

/** @type {number} */
let heroUid = 0;
/** @type {Set<number>} */
const escortUids = new Set();
/** @type {Set<number>} */
const liveBeaconUids = new Set();
/** @type {Map<number, number>} */
const aegisByHost = new Map();
/** @type {Map<number, number>} */
const hostByAegis = new Map();
/** @type {number} */
let planetProjUid = 0;
/** @type {number} */
let moonProjUid = 0;
/** @type {Set<number>} */
const s1OrbitProjUids = new Set();
/** @type {Set<number>} */
const prismProjUids = new Set();
/** @type {number} */
let maxDepthObserved = 0;
/** @type {boolean} */
let inTier1Pure = false;

/**
 * Cleanly remove bidirectional bindings for an overlay aegis.
 * @param {number} aegisUid
 */
function unbindAegis(aegisUid) {
  const hUid = hostByAegis.get(aegisUid);
  if (hUid !== undefined) {
    if (aegisByHost.get(hUid) === aegisUid) {
      aegisByHost.delete(hUid);
    }
    hostByAegis.delete(aegisUid);
  }
}

/**
 * Return the first live bound overlay aegis, if any.
 * @returns {ArkEntitySnapshot | null}
 */
function findLiveAegis() {
  for (const aUid of hostByAegis.keys()) {
    const ent = ark.getEntity(aUid);
    if (ent && ent.alive) return ent;
  }
  return null;
}

/**
 * Return the first live S1 escort mecha, if any.
 * @returns {ArkEntitySnapshot | null}
 */
function findFirstLiveEscort() {
  for (const uid of escortUids) {
    const ent = ark.getEntity(uid);
    if (ent && ent.alive) return ent;
  }
  return null;
}

/**
 * Build a valid 2-waypoint lowland route anchored right on a Beacon's `(row, col)` tile.
 * @param {number} row
 * @param {number} col
 * @returns {Array<{ row: number; col: number }>}
 */
function buildBeaconSpawnWaypoints(row, col) {
  const sz = ark.getMapSize();
  const offsets = [
    [0, 1],
    [0, -1],
    [1, 0],
    [-1, 0],
  ];
  for (let i = 0; i < offsets.length; i++) {
    const nr = row + offsets[i][0];
    const nc = col + offsets[i][1];
    if (nr < 0 || nr >= sz.height || nc < 0 || nc >= sz.width) continue;
    const tile = ark.getTileInfo(nr, nc);
    if (!tile) continue;
    if ((tile.passableMask & 1) === 0 || tile.heightType !== ark.HeightType.LOWLAND) continue;
    if (tile.tileKey === "tile_hole" || tile.tileKey === "tile_forbidden") continue;
    return [
      { row, col },
      { row: nr, col: nc },
    ];
  }
  return [
    { row, col },
    { row, col },
  ];
}

/**
 * Stop both S1 Star-Planet-Moon projectiles and withdraw all S1-summoned Mechas cleanly.
 * @param {string} reason
 */
function cleanupS1SummonsAndOrbits(reason) {
  let stoppedProjs = 0;
  const toStop = Array.from(s1OrbitProjUids);
  s1OrbitProjUids.clear();
  planetProjUid = 0;
  moonProjUid = 0;
  for (let i = 0; i < toStop.length; i++) {
    if (ark.stopProjectile(toStop[i])) {
      stoppedProjs += 1;
    }
  }

  let finishedEscorts = 0;
  const escorts = Array.from(escortUids);
  escortUids.clear();
  for (let i = 0; i < escorts.length; i++) {
    const esc = ark.getEntity(escorts[i]);
    if (esc && esc.alive) {
      ark.finishEntity(escorts[i]);
      finishedEscorts += 1;
    }
  }

  if (stoppedProjs > 0 || finishedEscorts > 0) {
    ark.incMetric("s1_cleanups");
    ark.pushEvent({
      ev: "s1_cleanup",
      reason,
      stoppedProjs,
      finishedEscorts,
      frame: ark.frame(),
    });
  }
}

/**
 * Recharge up to 2 Beacons back into the player's Deck (capped at BEACON_MAX_STACK = 2).
 */
function rechargeBeaconsOnS1End() {
  const card = ark.getCardInfo("trap_custom_astral_beacon");
  if (!card) return;
  const before = card.remainingCnt;
  const addCnt = Math.max(0, Math.min(BEACON_MAX_STACK, BEACON_MAX_STACK - before));
  if (addCnt > 0) {
    ark.forceRechargeCard("trap_custom_astral_beacon", addCnt, false, 0, false);
  }
  const afterCard = ark.getCardInfo("trap_custom_astral_beacon");
  const after = afterCard ? afterCard.remainingCnt : before;
  ark.incMetric("s1_beacon_recharges");
  ark.setMetric("beacon_remaining_after_s1", after);
  ark.pushEvent({
    ev: "s1_beacon_recharge",
    before,
    added: addCnt,
    after,
    frame: ark.frame(),
  });
}

/**
 * Trigger Talent 2 「星图」Tier 1 -> Tier 2 cascade on `targetUid`:
 *   +10% Kristen live ATK PURE dmg (whose depth-1 `afterApplyModifier` synchronously heals Aegis/Mecha/Hero +120 & grants +100 ES)
 *   +120 SANITY (Neural) EP.
 * @param {number} targetUid
 */
function triggerCausalCascade(targetUid) {
  if (!heroUid) return;
  const hero = ark.getEntity(heroUid);
  const tgt = ark.getEntity(targetUid);
  if (!hero || !hero.alive || !tgt || !tgt.alive || !tgt.isEnemy) return;
  const pureDmg = hero.atk * TALENT2_PURE_ATK_RATIO;
  ark.incMetric("cascade_tier1_triggers");
  ark.setMetric("cascade_last_pure_dmg", pureDmg);
  inTier1Pure = true;
  try {
    ark.dealRawDamage(heroUid, targetUid, ark.DamageType.PURE, pureDmg);
  } finally {
    inTier1Pure = false;
  }
  const tgtAfter = ark.getEntity(targetUid);
  if (tgtAfter && tgtAfter.alive) {
    ark.dealCustomElementDamage(heroUid, targetUid, "disorder", 300.0);
  }
}

// Mechanism 1a: Pure QuickJS-NG PvZ-style overlay deployment policy for `token_custom_astral_aegis`
ark.on("checkBuildable", (ev) => {
  if (ev.unitId !== "token_custom_astral_aegis") return;
  if (ev.slotCount <= 0) {
    ev.allow = false;
    return;
  }
  if (!ev.existingUnit || ev.existingUnit.id === ev.unitId) {
    ev.allow = false;
    return;
  }
  if (ev.topToken && ev.topToken.id === ev.unitId) {
    ev.allow = false;
    return;
  }
  if ((ev.tileBuildableType & ev.deployPosition) === 0) {
    ev.allow = false;
    return;
  }
  ev.allow = true;
  ev.overlap = true;
});

// Mechanism 1b: Track hero, deployed Beacons, and bind PvZ-style overlay Aegis
ark.on("characterBorn", (ent) => {
  if (!ent.isToken && ent.id === "char_krst") {
    heroUid = ent.uid;
    ark.incMetric("hero_born");
    return;
  }
  if (ent.isTrap && ent.id === "trap_custom_astral_beacon") {
    liveBeaconUids.add(ent.uid);
    ark.setMetric("live_beacon_count", liveBeaconUids.size);
    return;
  }
  if (ent.id === "token_custom_astral_aegis") {
    ark.setMaxEsRatio(ent.uid, 1.0);
    const tileUnits = ark.getTileUnits(ent.row, ent.col);
    const host = tileUnits.find((u) => !u.isToken && !u.isEnemy && u.uid !== ent.uid);
    if (host) {
      const prevAegis = aegisByHost.get(host.uid);
      if (prevAegis !== undefined) {
        hostByAegis.delete(prevAegis);
      }
      aegisByHost.set(host.uid, ent.uid);
      hostByAegis.set(ent.uid, host.uid);
      const slots = ark.getTileSlotCount(ent.row, ent.col);
      ark.setMetric("aegis_overlap_slots", slots);
      ark.incMetric("aegis_bound_count");
      ark.pushEvent({
        ev: "aegis_bound",
        aegisUid: ent.uid,
        hostUid: host.uid,
        hostId: host.id,
        row: ent.row,
        col: ent.col,
        slots,
        frame: ark.frame(),
      });
    }
  }
});

// Clean up entity bindings on retreat/death
ark.on("entityFinish", (ent) => {
  if (ent.uid === heroUid) {
    heroUid = 0;
    cleanupS1SummonsAndOrbits("hero_finish");
  }
  if (liveBeaconUids.has(ent.uid)) {
    liveBeaconUids.delete(ent.uid);
    ark.setMetric("live_beacon_count", liveBeaconUids.size);
  }
  if (escortUids.has(ent.uid)) {
    escortUids.delete(ent.uid);
    ark.incMetric("escort_finished");
  }
  if (hostByAegis.has(ent.uid)) {
    unbindAegis(ent.uid);
    ark.incMetric("aegis_finished");
  }
  const boundAegis = aegisByHost.get(ent.uid);
  if (boundAegis !== undefined) {
    unbindAegis(boundAegis);
  }
});

// Pre-settlement zero-copy ref Modifier mutations:
//   (a) S2 prism mark consumption on hero's normal magical attack (+25%)
//   (b) Overlay Aegis 50% damage redirection for bound host operator
ark.on("beforeApplyModifier", (ctx) => {
  const mod = ctx.mod;
  if (ctx.depth !== 0 || !mod.isDamage || mod.isCancelled || mod.value <= 0) return;

  if (
    heroUid &&
    mod.sourceUid === heroUid &&
    mod.damageType === ark.DamageType.MAGICAL &&
    mod.attackType === ark.AttackType.NORMAL &&
    ark.hasBuff(ctx.targetUid, "astral_prism_mark")
  ) {
    mod.value = mod.value * 1.25;
    ark.removeBuff(ctx.targetUid, "astral_prism_mark");
    ark.incMetric("prism_mark_consumes");
  }

  const aegisUid = aegisByHost.get(ctx.targetUid);
  if (aegisUid === undefined) return;
  const aegis = ark.getEntity(aegisUid);
  if (!aegis || !aegis.alive) {
    unbindAegis(aegisUid);
    return;
  }

  const absorbed = mod.value * 0.5;
  mod.value = mod.value - absorbed;
  ark.incMetric("aegis_redirects");
  ark.incMetric("aegis_damage_absorbed", absorbed);
  ark.dealRawDamage(
    mod.sourceUid || heroUid,
    aegisUid,
    ark.DamageType.PURE,
    absorbed,
    ark.ApplyWay.ALL,
    ark.AttackType.ADDITION,
    true
  );
});

// Skill activation dispatcher:
//   - S1 (`sk_astral_1`, 30s):
//       1. Summon R-31 Escort Mecha(s) directly from each live deployed `信标` (`trap_custom_astral_beacon`)
//          and immediately reclaim those Beacons from the field!
//       2. Launch Star-Planet-Moon dual hierarchical orbiting projectiles (`planet` orbits Kristen; `moon` orbits
//          `planet`), both applying official 30% `slow_down` (迟钝) + `astral_fragile` + Talent 2 within 0.7 tiles
//   - S2 (`sk_astral_2`, 12s): 4 cardinal Rebound Prism orbs with Medium Force knockback & `astral_prism_mark`
ark.on("skillStart", (owner, skillId) => {
  if (owner.uid !== heroUid) return;

  if (skillId === "sk_astral_2") {
    for (let i = 0; i < CARDINAL_DIRS.length; i++) {
      const dir = CARDINAL_DIRS[i];
      const prism = ark.spawnStaticProjectile(
        "projectile_enemy_cstlrs_2",
        heroUid,
        owner.row,
        owner.col,
        { lifeTime: PRISM_ORB_LIFETIME, scale: PRISM_ORB_SCALE }
      );
      if (prism) {
        prismProjUids.add(prism.uid);
        ark.setProjectileTrajectory(prism.uid, {
          kind: "rebound",
          vx: dir[0] * PRISM_ORB_SPEED,
          vy: dir[1] * PRISM_ORB_SPEED,
          maxBounces: PRISM_ORB_MAX_BOUNCES,
          bounceOnEnemy: true,
          bounceOnHighland: false,
          bounceOnUnpassable: false,
          bounceOnBounds: true,
          speedScalePerBounce: 1.0,
          dealDamage: true,
          targetSide: ark.SideType.ENEMY,
          hitRadius: PRISM_ORB_HIT_RADIUS,
          hitCooldown: PRISM_ORB_HIT_COOLDOWN,
          damageType: ark.DamageType.MAGICAL,
          atkScale: 0.9,
          sourceUid: heroUid,
        });
        ark.incMetric("prism_projectiles_launched");
      }
    }
    return;
  }

  // S1 (`sk_astral_1`): Reset any leftover S1 summons/orbits before launching fresh 30s cycle
  cleanupS1SummonsAndOrbits("s1_restart");

  // 1. Beacon-linked Mecha deployment: summon 1 R-31 Escort Mecha from each live `信标` AND reclaim that Beacon!
  const sortedBeacons = Array.from(liveBeaconUids).sort((a, b) => a - b);
  for (let i = 0; i < sortedBeacons.length; i++) {
    const bUid = sortedBeacons[i];
    const beacon = ark.getEntity(bUid);
    if (!beacon || !beacon.alive) {
      liveBeaconUids.delete(bUid);
      continue;
    }
    const bRow = beacon.row;
    const bCol = beacon.col;
    ark.spawnEffect("enemy_cstlrs_skill_01_start_01", bUid, { source: heroUid });
    const waypoints = buildBeaconSpawnWaypoints(bRow, bCol);
    const escort = ark.spawnEnemy("enemy_custom_astral_mecha", waypoints, {
      side: ark.SideType.ALLY,
      blockSide: ark.SideType.ENEMY,
      canNotExit: true,
      countInTotal: false,
      harmful: false,
      logInStats: false,
    });
    // Reclaim the consumed Beacon immediately as the Mecha materializes on its tile
    liveBeaconUids.delete(bUid);
    ark.finishEntity(bUid);
    ark.incMetric("beacons_reclaimed_on_s1");

    if (escort) {
      escortUids.add(escort.uid);
      ark.addBuff(escort.uid, "astral_escort_stance", heroUid, null);
      const buffed = ark.getEntity(escort.uid);
      if (buffed && buffed.alive) {
        ark.setHp(escort.uid, buffed.maxHp);
      }
      ark.setUnitPursuit(escort.uid, {
        mode: "nearest_enemy",
        speedScale: 1.15,
        stopDist: 0.65,
        onTargetLost: "hold",
        respectPassable: true,
        preferUnblocked: true,
      });
      ark.watchBlock(escort.uid);
      ark.incMetric("escort_spawned");
      ark.pushEvent({
        ev: "escort_spawned_from_beacon",
        uid: escort.uid,
        beaconUid: bUid,
        row: bRow,
        col: bCol,
        blockCnt: buffed ? buffed.blockCnt : escort.blockCnt,
        frame: ark.frame(),
      });
    }
  }
  ark.setMetric("live_beacon_count", liveBeaconUids.size);

  // 2. Hierarchical Star-Planet-Moon Orbiting Projectiles (30s):
  //    - Planet (`projectile_enemy_cstlrs_2`, scale 1.85x, 36 deg/s) orbits Kristen (Star)
  //    - Moon (`projectile_enemy_cstlrs`, scale 1.55x, 108 deg/s) orbits Planet via `centerProjUid`
  const planet = ark.spawnStaticProjectile(
    "projectile_enemy_cstlrs_2",
    heroUid,
    owner.row,
    owner.col,
    { lifeTime: S1_DURATION_SEC, scale: PLANET_VISUAL_SCALE }
  );
  if (planet) {
    planetProjUid = planet.uid;
    s1OrbitProjUids.add(planet.uid);
    ark.setProjectileTrajectory(planet.uid, {
      kind: "orbit",
      centerUid: heroUid,
      stopWithCenter: true,
      radius: 1.55,
      angularSpeed: PLANET_ANGULAR_SPEED,
      startAngle: 0.0,
      dealDamage: true,
      targetSide: ark.SideType.ENEMY,
      hitRadius: ORBIT_AURA_RADIUS,
      hitCooldown: 0.4,
      damageType: ark.DamageType.MAGICAL,
      atkScale: 0.7,
      sourceUid: heroUid,
    });
    ark.incMetric("planet_projectiles_spawned");

    const moon = ark.spawnStaticProjectile(
      "projectile_enemy_cstlrs",
      heroUid,
      owner.row,
      owner.col,
      { lifeTime: S1_DURATION_SEC, scale: MOON_VISUAL_SCALE }
    );
    if (moon) {
      moonProjUid = moon.uid;
      s1OrbitProjUids.add(moon.uid);
      ark.setProjectileTrajectory(moon.uid, {
        kind: "orbit",
        centerProjUid: planet.uid,
        stopWithCenter: true,
        radius: 0.75,
        angularSpeed: MOON_ANGULAR_SPEED,
        startAngle: 0.0,
        dealDamage: true,
        targetSide: ark.SideType.ENEMY,
        hitRadius: ORBIT_AURA_RADIUS,
        hitCooldown: 0.4,
        damageType: ark.DamageType.MAGICAL,
        atkScale: 0.5,
        sourceUid: heroUid,
      });
      ark.incMetric("moon_projectiles_spawned");
    }
  }
});

// Skill end: cleanly retreat S1 Mecha(s), extinguish both Star-Planet-Moon projectiles, and recharge 2 Beacons!
ark.on("skillEnd", (owner, skillId) => {
  if (owner.uid !== heroUid) return;
  if (skillId === "sk_astral_1") {
    cleanupS1SummonsAndOrbits("skill_end");
    const hero = ark.getEntity(heroUid);
    if (hero && hero.alive) {
      rechargeBeaconsOnS1End();
    }
  }
});

// Zero-[Hotfix] BlockManager overrides for ALL S1 Ally Escorts (1.5x radius + anti-air intercept)
ark.on("overrideBlockRadius", (blockerUid, baseRadius) => {
  if (escortUids.has(blockerUid)) {
    ark.incMetric("escort_block_radius_overrides");
    return baseRadius * 1.5;
  }
  return undefined;
});

ark.on("overrideMotionBlock", (enemy, blockerUid) => {
  if (escortUids.has(blockerUid)) {
    ark.incMetric("escort_motion_block_checks");
    if (enemy.motionMode === ark.MotionMode.FLY) {
      ark.incMetric("escort_antiair_intercepts");
    }
    return true;
  }
  return undefined;
});

// Track enemy/wall ricochets for S2 cardinal orbs
ark.on("projectileBounce", (proj, info) => {
  if (!prismProjUids.has(proj.uid)) return;
  ark.incMetric("prism_bounces");
  if (info.reason === "enemy") {
    ark.incMetric("prism_enemy_bounces");
  }
  ark.pushEvent({
    ev: "prism_bounce",
    projUid: proj.uid,
    reason: info.reason,
    bounceCount: info.bounceCount,
    x: Number(info.x.toFixed(2)),
    y: Number(info.y.toFixed(2)),
    vx: Number(info.vx.toFixed(2)),
    vy: Number(info.vy.toFixed(2)),
    frame: ark.frame(),
  });
});

// Discrete callbacks from pure-C++ projectile trajectories
ark.on("projectileCustomHit", (proj, target, _damage, hitInfo) => {
  ark.incMetric("projectile_custom_hits");
  if (prismProjUids.has(proj.uid)) {
    ark.incMetric("prism_hits");
    if (heroUid && target.isEnemy && target.alive) {
      ark.addBuff(target.uid, "astral_prism_mark", heroUid, null);
      // Push enemy away along the elastic contact vector with official Arknights Medium Force (forceLevel = 1)
      let pushX = hitInfo ? -hitInfo.normalX : 0;
      let pushY = hitInfo ? -hitInfo.normalY : 0;
      if (Math.hypot(pushX, pushY) < 1e-4 && hitInfo) {
        pushX = hitInfo.preVx;
        pushY = hitInfo.preVy;
      }
      const force = ark.knockBack(target.uid, pushX, pushY, PRISM_PUSH_FORCE_LEVEL);
      if (force > 0) {
        ark.incMetric("prism_knockbacks");
        ark.incMetric("prism_knockback_force_sum", force);
      }
      ark.pushEvent({
        ev: "prism_hit_push",
        projUid: proj.uid,
        targetUid: target.uid,
        targetId: target.id,
        pushX: Number(pushX.toFixed(2)),
        pushY: Number(pushY.toFixed(2)),
        force: Number(force.toFixed(2)),
        bounced: !!(hitInfo && hitInfo.bounced),
        frame: ark.frame(),
      });
    }
    return;
  }

  if (s1OrbitProjUids.has(proj.uid)) {
    if (proj.uid === planetProjUid) {
      ark.incMetric("planet_hits");
    } else if (proj.uid === moonProjUid) {
      ark.incMetric("moon_hits");
    }
    if (heroUid && target.isEnemy && target.alive) {
      // 1. Official 30% slow_down (迟钝) via BuffTemplateDB["slow_down"] + official common_slow_01 VFX
      ark.addBuff(target.uid, "astral_orbit_slow_down", heroUid, null);
      ark.incMetric("orbit_slow_down_applied");

      // 2. Apply `astral_fragile` + immediately trigger Talent 2 on first touch so even hit #1 procs full talent!
      const hadFragile = ark.hasBuff(target.uid, "astral_fragile");
      ark.addBuff(target.uid, "astral_fragile", heroUid, null);
      ark.incMetric("astral_fragile_applied");
      if (!hadFragile) {
        triggerCausalCascade(target.uid);
      }
    }
  }
});

ark.on("projectileStop", (proj) => {
  s1OrbitProjUids.delete(proj.uid);
  if (proj.uid === planetProjUid) planetProjUid = 0;
  if (proj.uid === moonProjUid) moonProjUid = 0;
  prismProjUids.delete(proj.uid);
});

// Synchronous 3-Tier Re-entrant Causal Cascade (depth 0 -> 1 -> 2)
ark.on("afterApplyModifier", (ctx) => {
  if (ctx.depth > maxDepthObserved) {
    maxDepthObserved = ctx.depth;
    ark.setMetric("max_depth_observed", maxDepthObserved);
  }
  if (!heroUid || !ctx.applied || ctx.mod.isCancelled) return;

  // Tier 0 -> Tier 1 (depth 0 -> 1): Hero or any S1 Escort damages an enemy bearing `astral_fragile`
  if (ctx.depth === 0 && ctx.mod.isDamage) {
    const src = ctx.mod.sourceUid;
    if (src === heroUid || escortUids.has(src)) {
      const tgt = ark.getEntity(ctx.targetUid);
      if (tgt && tgt.alive && tgt.isEnemy && ark.hasBuff(ctx.targetUid, "astral_fragile")) {
        triggerCausalCascade(ctx.targetUid);
      }
    }
    return;
  }

  // Tier 1 -> Tier 2 (depth 1 -> 2): Hero PURE detonation synchronously heals live Aegis (or Mecha/Hero) + grants ES
  if (
    ctx.depth === 1 &&
    inTier1Pure &&
    ctx.mod.sourceUid === heroUid &&
    ctx.mod.damageType === ark.DamageType.PURE
  ) {
    const aegis = findLiveAegis();
    let healTargetUid = 0;
    if (aegis) {
      healTargetUid = aegis.uid;
    } else {
      const esc = findFirstLiveEscort();
      if (esc) {
        healTargetUid = esc.uid;
      }
    }
    if (!healTargetUid) {
      const hero = ark.getEntity(heroUid);
      if (hero && hero.alive) {
        healTargetUid = hero.uid;
      }
    }
    if (healTargetUid) {
      ark.incMetric("cascade_tier2_triggers");
      ark.heal(heroUid, healTargetUid, 120.0);
    }
    if (aegis) {
      const curAegis = ark.getEntity(aegis.uid);
      if (curAegis && curAegis.alive) {
        const nextEs = Math.min(curAegis.maxHp, curAegis.es + 100.0);
        ark.setEs(curAegis.uid, nextEs);
        ark.incMetric("aegis_es_grants");
      }
    }
  }
});


ark.on("afterApplyModifier", (ctx) => {
  if (!heroUid || !ctx.applied || ctx.mod.isCancelled || ctx.depth !== 0 || !ctx.mod.isDamage) return;
  if (ctx.mod.sourceUid !== heroUid) return;
  const tgt = ark.getEntity(ctx.targetUid);
  if (!tgt || !tgt.alive || tgt.side !== ark.SideType.ENEMY || tgt.isAllyMover) return;
  if (!ark.hasBuff(tgt.uid, "astral_fragile")) {
    ark.addBuff(tgt.uid, "astral_fragile", heroUid, null);
    triggerCausalCascade(tgt.uid);
  }
});
