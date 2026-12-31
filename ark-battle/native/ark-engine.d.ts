/**
 * Ark-Battle Pure-C++20 Embedded QuickJS-NG Engine API Type Definitions (`ark-custom-manifest-v2`).
 *
 * Scripts run inside a deterministic, sandboxed ES2023 QuickJS-NG VM hosted directly by
 * ArkStudioPlayer.exe on top of BattleHookBus (MinHook + IL2CPP reflection, ZERO Unity XLua).
 *
 * Validate TypeScript scripts before running 30Hz combat via:
 *   tsc --noEmit --strict --target ES2022 ark-engine.d.ts your_operator.ts
 */

interface ArkEntitySnapshot {
  readonly uid: number;
  readonly id: string;
  readonly alive: boolean;
  readonly isEnemy: boolean;
  readonly isChar: boolean;
  readonly isToken: boolean;
  /** True for BOTH C# `Torappu.Battle.Trap` subclasses AND `Token` traps (`category === EntityCategory.TRAP_OR_ITEM` like Ela's mines / Robin's traps). */
  readonly isTrap: boolean;
  /** True strictly for C# `Torappu.Battle.Trap` subclasses (`trap_*`, `token_10044_wulfen_mine`, etc.). */
  readonly isTrapClass: boolean;
  /** `EntityCategory` bitmask: `1=DEFAULT`, `2=TRAP_OR_ITEM`, `4=OBSTACLE`. */
  readonly category: number;
  readonly profession: number;
  readonly isAllyMover: boolean;
  readonly side: number;
  readonly hp: number;
  readonly es: number;
  readonly maxEs: number;
  readonly maxHp: number;
  readonly atk: number;
  readonly def: number;
  readonly mr: number;
  readonly epRes: number;
  readonly epDmgRes: number;
  readonly aspd: number;
  readonly sp: number;
  readonly blockCnt: number;
  readonly blockedCount: number;
  readonly x: number;
  readonly y: number;
  readonly row: number;
  readonly col: number;
  readonly motionMode: number;
  readonly isTargetFree: boolean;
  readonly isHealFree: boolean;
  readonly isInvincible: boolean;
  readonly inSkill?: boolean;
  readonly occupyDeployCnt?: boolean;
  readonly hostUid?: number;
}

interface ArkCardInfo {
  readonly key: string;
  readonly uid: number;
  readonly state: number;
  readonly remainingCnt: number;
  readonly cost: number;
  readonly rawCost: number;
  readonly readyToSpawn: boolean;
  readonly isPredefined: boolean;
  readonly isHidden: boolean;
  readonly profession: number;
  readonly occupyDeployCnt: boolean;
  readonly isTokenCard: boolean;
  readonly hostIsAlive?: boolean;
  readonly spawnedCnt?: number;
  readonly maxDeployCnt?: number;
  readonly maxDeckStackCnt?: number;
}

interface ArkTileInfo {
  readonly row: number;
  readonly col: number;
  readonly tileKey: string;
  readonly passableMask: number;
  readonly buildableType: number;
  readonly heightType: number;
  readonly slotCount: number;
}

interface ArkTilePolluteInfo {
  readonly isWater: boolean;
  readonly isPollutedArea: boolean;
  readonly tilePollute: number;
  readonly areaPollute: number;
  readonly areaRatio: number;
  /** Connected native Cropland water-pool index (`0, 1, ...`), or `-1` if not part of a water pool. */
  readonly areaIndex: number;
}

interface ArkRewriteTileOptions {
  passableMask?: number;
  buildableType?: number;
  heightType?: number;
  advancedBuildMask?: number;
  updateRoutes?: boolean;
}

interface ArkProjectileBounceInfo {
  readonly bounceCount: number;
  readonly reason: "bounds" | "highland" | "unpassable" | "enemy" | "source" | "obstacle" | "turnaround";
  readonly x: number;
  readonly y: number;
  readonly vx: number;
  readonly vy: number;
  /** Live entity UID struck when `reason` is `"source"`, `"obstacle"`, or `"enemy"`. */
  readonly entityUid?: number;
}

interface ArkProjectileCustomHitInfo {
  readonly preVx: number;
  readonly preVy: number;
  readonly vx: number;
  readonly vy: number;
  /** Unit normal pointing from the hit target toward the projectile (push enemy along `(-normalX, -normalY)`). */
  readonly normalX: number;
  readonly normalY: number;
  readonly bounced: boolean;
}

interface ArkProjectileTrajectoryBaseSpec {
  hitRadius?: number;
  hitInterval?: number;
  hitCooldown?: number;
  /** Default `false` (pure motion + proximity hit fires `projectileCustomHit(proj, target, 0)`). Set `true` for C++ `DealDamageNative`. */
  dealDamage?: boolean;
  damageType?: number;
  atkScale?: number;
  rawDamage?: number;
  /** `ApplyWay` bitmask used when `dealDamage: true` (default `ApplyWay.ALL = 3`). */
  applyWay?: number;
  /** `AttackType` bitmask used when `dealDamage: true` (default `AttackType.ADDITION = 8`). */
  attackType?: number;
  sourceUid?: number;
  /** `SideType` bitmask (`1=ALLY, 2=ENEMY, 3=BOTH, 4=NEUTRAL, 7=ALL`). Defaults to opposite of source side when omitted. */
  targetSide?: number;
  /** `MotionMask` bitmask (`1=WALK_ONLY, 2=FLY_ONLY, 3=ALL`, default `3`). */
  motionMask?: number;
  /** Skip units with `isTargetFree === true` (default `true`). */
  respectTargetFree?: boolean;
  /** Skip units with `isInvincible === true` (default `false`). */
  respectInvincible?: boolean;
}

interface ArkOrbitTrajectorySpec extends ArkProjectileTrajectoryBaseSpec {
  kind: "orbit";
  centerUid?: number;
  /** Optional parent projectile UID for hierarchical orbits (e.g., Star -> Planet -> Moon). */
  centerProjUid?: number;
  /** Automatically stop this projectile when its center entity/projectile dies or stops (default `false`). */
  stopWithCenter?: boolean;
  centerX?: number;
  centerY?: number;
  radius: number;
  /** Angular velocity in radians per second. */
  angularSpeed: number;
  radialSpeed?: number;
  startAngle?: number;
}

interface ArkReboundTrajectorySpec extends ArkProjectileTrajectoryBaseSpec {
  kind: "rebound";
  vx: number;
  vy: number;
  maxBounces?: number;
  bounceOnHighland?: boolean;
  bounceOnBounds?: boolean;
  /** Bounce on tiles where `(passableMask & 1) === 0` (walls/holes, default `false`). */
  bounceOnUnpassable?: boolean;
  /** Elastically reflect velocity upon hitting a target within `hitRadius` (default `false`). */
  bounceOnEnemy?: boolean;
  /** Elastically reflect off `sourceUid` circle once the projectile leaves spawn clearance (`reason: "source"`, default `false`). Independent of `targetSide`. */
  bounceOnSource?: boolean;
  /** Elastically reflect off live `EntityCategory.OBSTACLE` / `TRAP_OR_ITEM` / `Trap` entities (`reason: "obstacle"`, default `false`). Independent of `targetSide`. */
  bounceOnObstacle?: boolean;
  /** Explicit list of entity UIDs to elastically bounce off (`reason: "obstacle"`). Independent of `targetSide`. */
  bounceOnUids?: ReadonlyArray<number>;
  /** Circle collision radius (tiles) used for `bounceOnSource` / `bounceOnObstacle` / `bounceOnUids` (default `0.45` or clamped `hitRadius`). */
  bounceRadius?: number;
  /** Physical collision half-extent (tiles) used to bounce cleanly off wall faces without clipping (default `0.20`). */
  wallRadius?: number;
  /** Stop projectile after firing final `projectileBounce` when reaching `maxBounces` (default `true`). */
  stopOnMaxBounces?: boolean;
  speedScalePerBounce?: number;
}

interface ArkBoomerangTrajectorySpec extends ArkProjectileTrajectoryBaseSpec {
  kind: "boomerang";
  dirX: number;
  dirY: number;
  speed: number;
  maxDist: number;
  returnToSource?: boolean;
}

type ArkProjectileTrajectorySpec =
  | ArkOrbitTrajectorySpec
  | ArkReboundTrajectorySpec
  | ArkBoomerangTrajectorySpec;

type ArkEasingType =
  | "linear"
  | "ease_in"
  | "ease_out"
  | "ease_in_out"
  | "ease_in_quad"
  | "ease_out_quad"
  | "ease_in_out_quad"
  | "ease_in_cubic"
  | "ease_out_cubic"
  | "ease_in_out_cubic"
  | "ease_in_quart"
  | "ease_out_quart";

interface ArkPursuitSpec {
  mode:
    | "target_uid"
    | "lowest_hp_ally"
    | "lowest_hp_ratio_ally"
    | "highest_atk_ally"
    | "nearest_enemy"
    | "nearest_ally"
    | "point";
  targetUid?: number;
  x?: number;
  y?: number;
  speedScale?: number;
  stopDist?: number;
  /** Defaults to `true` for ground units (`WALK`) and `false` for flying units (`FLY`) when omitted. */
  respectPassable?: boolean;
  /** Policy when no valid target exists: `"hold"` (default, stay put) or `"route"` (fall back to vanilla route). */
  onTargetLost?: "hold" | "route";
  /** Skip targets with `isTargetFree === true` during ally/enemy target selection (default `true`). */
  respectTargetFree?: boolean;
  /** Prefer targets with higher `tauntLevel` first during ally/enemy target selection (default `false`). */
  respectTaunt?: boolean;
  /** Prefer unblocked hostile enemies over enemies already blocked by another unit in `"nearest_enemy"` mode (default `false`). */
  preferUnblocked?: boolean;
  /** Optional 30Hz deterministic easing curve (default `"linear"`). */
  easing?: ArkEasingType;
  /** Optional duration in seconds (`> 0`) for exact step-indexed eased glide from start position to target. */
  durationSec?: number;
  /** Optional minimum speed scale floor for distance-based easing when `durationSec` is omitted. */
  minSpeedScale?: number;
  /** Optional peak speed scale ceiling for distance-based easing when `durationSec` is omitted. */
  maxSpeedScale?: number;
}

interface ArkSpawnEnemyOptions {
  /** `SideType`: default `SideType.ENEMY = 2` (`1=ALLY`, `4=NEUTRAL`). */
  side?: number;
  /** `SideType` bitmask for `_specificBlockMask` (default `0`). */
  blockSide?: number;
  /** Default `false`. */
  canNotExit?: boolean;
  /** Default `true`. Calls `DontCountAsFinished()` only when `false`. */
  countInTotal?: boolean;
  /** Default `true`. Calls `MarkUnharmful()` only when `false`. */
  harmful?: boolean;
  /** Default `true`. Calls `DontLogInEnemyStatsWhenFinished()` only when `false`. */
  logInStats?: boolean;
  /** Default `true`. */
  visitEveryCheckPoint?: boolean;
  /** Default `0.0`. */
  reachDistance?: number;
  /** Optional `MotionMode` override (`0=WALK`, `1=FLY`). */
  motionMode?: number;
  /** Optional enemy level (default `0`). */
  level?: number;
  /** Optional buff keys applied on spawn. */
  buffs?: ReadonlyArray<string>;
}

interface ArkSpawnTokenOptions {
  /** Enforce tile buildability & advanced buildable mask checks (default `false`). */
  checkBuildable?: boolean;
  /** Deduct remaining card count when spawning via deck card (default `false`). */
  consumeCard?: boolean;
  /** Enforce/consume remaining deploy count (default `false`). */
  consumeDeployCnt?: boolean;
  /** Pass `force` / `forceSpawn` flag (default `true`). */
  force?: boolean;
  /** Allow spawning even if host operator is not alive (default `true`). */
  ignoreHostAlive?: boolean;
  /** `SideType` for spawned token (default `SideType.ALLY = 1`). */
  sideType?: number;
  /** Skill index passed to `CreateNpc` fallback (default `0`). */
  skillIndex?: number;
  /** Allow fallback creation (`CreateRuntimeInstance` / `CreateNpc`) if deck spawn fails (default `true`). */
  allowFallbackCreate?: boolean;
}

interface ArkGetTileUnitsOptions {
  /** Include units from `UnitManager.characters` (default `true`). */
  includeChars?: boolean;
  /** Include units from `UnitManager.enemies` (default `true`). */
  includeEnemies?: boolean;
  /** `SideType` bitmask filter (default `SideType.ALL = 7`). */
  sideMask?: number;
}

interface ArkSetHpOptions {
  /** When `true` (default), calls `Entity.SetHpDirectly`; when `false`, calls `Entity.SetHpInternal`. */
  direct?: boolean;
  /** Passed to `Entity.SetHpInternal` when `direct === false` (default `false`). */
  force?: boolean;
  /** Passed to `Entity.SetHpInternal` when `direct === false` (default `false`). */
  noSource?: boolean;
  /** Passed to `Entity.SetHpInternal` when `direct === false` (default `false`). */
  skipReborn?: boolean;
}

interface ArkProjectileSnapshot {
  readonly uid: number;
  readonly key: string;
  readonly sourceUid: number;
  readonly x: number;
  readonly y: number;
  readonly currentTime: number;
  readonly lifeTime: number;
  readonly isStopped: boolean;
}

interface ArkCustomElementDef {
  key: string;
  charBreakDuration?: number;
  enemyBreakDuration?: number;
  charBreakBuffs?: ReadonlyArray<string>;
  enemyBreakBuffs?: ReadonlyArray<string>;
  /** `<= 0` or omitted follows `entity.get_maxEp()` (1000 normal/elite, 2000 boss + dynamic MAX_EP buffs). */
  maxEpOverride?: number;
  /** Optional fallback instant burst damage dealt on break (both sides; routed through `BattleFormula.CalculateDamage` with `breakDamageType`). */
  breakDamage?: number;
  /** Optional instant burst damage dealt on ally operator break (overrides `breakDamage`). */
  charBreakDamage?: number;
  /** Optional instant burst damage dealt on enemy break (overrides `breakDamage`). */
  enemyBreakDamage?: number;
  /** `DamageType` for instant break burst damage (default `DamageType.ELEMENT = 5`). */
  breakDamageType?: number;
  /** Whether vanilla `TargetType.EP + ADD` Element Healers heal this bar (default `true`). */
  healable?: boolean;
  /** Whether `EP_RECOVERY_PER_SEC` naturally recovers this bar (default `true`). */
  naturalRecovery?: boolean;
  /** Whether `BattleFormula.CalculateElementDamage` (EP_RESISTANCE + 5% floor) applies by default (default `true`). */
  respectEpResistance?: boolean;
  /** Optional overhead EP ring primary color (`"#FFE135"` hex or `[r, g, b, a?]` in 0..1). */
  uiColor?: string | readonly [number, number, number] | readonly [number, number, number, number];
  /** Optional overhead EP break flash/recovery color (defaults to `uiColor`). */
  uiBreakColor?: string | readonly [number, number, number] | readonly [number, number, number, number];
  /** Optional PNG icon path displayed inside the overhead EP ring (`UIFollowEpSlider._epIconImage`). */
  uiIconPath?: string;
}

interface ArkEpBarState {
  readonly elementId: number;
  readonly remaining: number;
  readonly maxEp: number;
  readonly inBreak: boolean;
  readonly recoverTotal: number;
  readonly recoverElapsed: number;
  readonly breakCount: number;
  readonly totalDamageTaken?: number;
  readonly totalHealed?: number;
}

interface ArkEntityEpState {
  readonly uid: number;
  readonly id: string;
  readonly independentBars: boolean;
  readonly maxEp: number;
  readonly isEpFreeAll: boolean;
  readonly vanillaInBreak: boolean;
  readonly vanillaRecoveryType: string;
  readonly activeBreaks: ReadonlyArray<string>;
  readonly vanilla: Readonly<Record<string, ArkEpBarState>>;
  readonly custom: Readonly<Record<string, ArkEpBarState>>;
}

/**
 * Live zero-copy C++ `Torappu.Battle.Modifier*` proxy.
 * Valid ONLY synchronously inside the hook callback (`beforeApplyModifier` / `afterApplyModifier` / `actionNode`).
 * Mutating fields inside `beforeApplyModifier` writes directly into the live C++ struct before `Entity.DoApplyModifier` runs!
 */
interface ArkModifierProxy {
  value: number;
  originValue: number;
  originAtk: number;
  damageType: number;
  deltaType: number;
  targetType: number;
  elementType: number;
  attackType: number;
  applyWay: number;
  cancelReason: number;
  sharedFlagMask: number;
  readonly isCancelled: boolean;
  readonly isDamage: boolean;
  readonly isHeal: boolean;
  readonly isElementDamage: boolean;
  readonly isElementHeal: boolean;
  readonly isSkippedEvent: boolean;
  readonly realDelta: number;
  readonly sourceUid: number;
  readonly targetUid: number;
  readonly sourceId: string;
  cancel(reason?: number): void;
}

/** Live zero-copy C++ `BattleFormula.AttackInfo*` proxy valid inside `calculateDamage` / `actionNode`. */
interface ArkAttackInfoProxy {
  damageType: number;
  originAtk: number;
  atk: number;
  atkScale: number;
  atkAddition: number;
}

interface ArkBeforeApplyModifierEvent {
  readonly targetUid: number;
  readonly targetId: string;
  readonly mod: ArkModifierProxy;
  readonly force: boolean;
  readonly depth: number;
  readonly hpBefore: number;
  readonly esBefore: number;
  /** Active synchronous context tags pushed via `ark.stageRunTagged(tag, fn)`. */
  readonly tags: ReadonlyArray<string>;
}

interface ArkAfterApplyModifierEvent extends ArkBeforeApplyModifierEvent {
  readonly applied: boolean;
}

interface ArkStageTileCoord {
  readonly row: number;
  readonly col: number;
}

interface ArkStageZoneSpec {
  id: string;
  kind?: string;
  style?: string;
  active?: boolean;
  tiles?: ReadonlyArray<readonly [number, number] | ArkStageTileCoord>;
  hostUid?: number;
  center?: readonly [number, number] | ArkStageTileCoord;
  radius?: number;
  rangeId?: string;
  offsets?: ReadonlyArray<readonly [number, number]>;
  tags?: ReadonlyArray<string>;
  params?: Record<string, unknown>;
  zoneBuffs?: ReadonlyArray<{
    buffKeys: ReadonlyArray<string>;
    targetSide?: number;
    targetMotion?: number;
    includeTokens?: boolean;
    includeTraps?: boolean;
    /** Optional explicit live buff source entity UID (0 = target self). */
    sourceUid?: number;
  }>;
  tileRewrite?: {
    enabled?: boolean;
    passableMask?: number;
    buildableType?: number;
    heightType?: number;
    advancedBuildMask?: number;
    updateRoutes?: boolean;
  };
}

interface ArkStageZoneSnapshot {
  readonly id: string;
  readonly kind: string;
  readonly style: string;
  readonly active: boolean;
  readonly hostUid: number;
  readonly center?: ArkStageTileCoord;
  readonly tiles: ReadonlyArray<ArkStageTileCoord>;
  readonly members: ReadonlyArray<number>;
  readonly tags: ReadonlyArray<string>;
  readonly params: Record<string, unknown>;
}

interface ArkStageLinkSpec {
  id?: string;
  fromZone: string;
  toZone: string;
  bidirectional?: boolean;
  kind?: string;
  style?: string;
  delayFrames?: number;
  active?: boolean;
  tags?: ReadonlyArray<string>;
  params?: Record<string, unknown>;
}

interface ArkStageLinkSnapshot {
  readonly id: string;
  readonly fromZone: string;
  readonly toZone: string;
  readonly bidirectional: boolean;
  readonly reversed?: boolean;
  readonly kind: string;
  readonly style: string;
  readonly delayFrames: number;
  readonly active: boolean;
  readonly tags: ReadonlyArray<string>;
  readonly params: Record<string, unknown>;
}

interface ArkStageScheduleOptions {
  groupKey?: string;
  fromZone?: string;
  toZone?: string;
  kind?: string;
  side?: string;
  meta?: Record<string, unknown>;
}

interface ArkStageTimerEvent {
  readonly seq: number;
  readonly tag: string;
  readonly groupKey: string;
  readonly createdFrame: number;
  readonly dueFrame: number;
  readonly payload: any;
  readonly fromZone: string;
  readonly toZone: string;
}

interface ArkStageMeterSpec {
  id: string;
  value?: number;
  min?: number;
  max?: number;
  activeDurationSec?: number;
  autoResetOnMax?: boolean;
  /** Whether to reset `value` back to `min` when `activeDurationSec` finishes (default `false`). */
  resetOnActiveEnd?: boolean;
  thresholds?: ReadonlyArray<number>;
  style?: string;
}

interface ArkStageMeterSnapshot {
  readonly id: string;
  readonly value: number;
  readonly min: number;
  readonly max: number;
  readonly active: boolean;
  readonly remainingFrames: number;
  readonly thresholds: ReadonlyArray<number>;
  readonly style: string;
}

interface ArkStageMeterChangeEvent {
  readonly meterId: string;
  readonly reason: "threshold" | "max_reached" | "active_end" | "changed";
  /** Crossing direction for `"threshold"` (`"up"` | `"down"`) or `"up"` for `"max_reached"` (`""` otherwise). */
  readonly direction: "up" | "down" | "";
  readonly oldValue: number;
  readonly newValue: number;
  readonly threshold: number;
  readonly active: boolean;
  readonly remainingFrames: number;
}

interface ArkBeforeSetHpEvent {
  readonly uid: number;
  readonly value: number;
  readonly force: boolean;
  readonly noSource: boolean;
  readonly skipReborn: boolean;
  readonly depth: number;
}

/**
 * Synchronous event passed to `ark.on("abilityCastStart", (ctx) => ...)`.
 * Fires at `Torappu.Battle.AbilityStandard.OnSpellStart` right after windup pre-delay and immediately
 * BEFORE `ExecuteSpell` (before projectiles spawn, ammo decrements, or on-attack SP is granted).
 *
 * Calling `ctx.cancel(...)` or returning `false` cleanly cancels the cast via `Ability.DoFinish(reason, resetCd)`.
 * The proxy accessors (`isCancelled`, `finishReason`, `resetCd`, `cancel`) expire once the callback returns.
 */
interface ArkAbilityCastEvent {
  readonly ownerUid: number;
  readonly ownerId: string;
  /** `SideType`: `1=ALLY`, `2=ENEMY`, `4=NEUTRAL`. */
  readonly ownerSide: number;
  readonly ownerIsEnemy: boolean;
  readonly ownerIsChar: boolean;
  /** Ability's own unique ID (`Ability.get_abilityUniqueId()`), distinct from `ownerUid`. */
  readonly abilityUid: number;
  readonly signalId: string;
  /** `AbilityCategory`: `0=NONE`, `2=PASSIVE`, `4=ACTIVE`. */
  readonly category: number;
  /** `AbilityFamilyGroup`: `0=ATTACK`, `1=COMBAT`, `2=SKILL`, `3=TALENT`, `4=GENERAL`. */
  readonly familyGroup: number;
  /** `ActionPurposeMask` bitmask (`1=DAMAGE`, `2=HEAL`, `4=EP_DAMAGE`, `8=EP_HEAL`; includes `Heal._applyEPHeal` fix). */
  readonly purposeMask: number;
  readonly isDamage: boolean;
  readonly isHeal: boolean;
  readonly isEpDamage: boolean;
  readonly isEpHeal: boolean;
  /** `ApplyWay`: `0=NONE`, `1=MELEE`, `2=RANGED`, `3=ALL`. */
  readonly applyWay: number;
  /** Base ability cooldown in seconds (`Ability.get_cooldown()`). */
  readonly cooldown: number;
  /** 0-based hit index inside a multi-hit burst (`MultiRangedAttack` / `MultiMeleeAttack`). Check `ctx.spellCnt === 0` to roll once per cast! */
  readonly spellCnt: number;
  readonly ignorePalsyInterrupt: boolean;
  readonly depth: number;
  /** Live cancellation state (readable by subsequent listeners on the same cast). */
  readonly isCancelled: boolean;
  readonly finishReason: number;
  readonly resetCd: boolean;
  /**
   * Cancel this ability cast before `ExecuteSpell` executes.
   * @param reason `AbilityFinishReason` (default `AbilityFinishReason.PALSY = 4`).
   * @param resetCd Default `false` (vanilla Palsy parity: keeps remaining `cooldown - preDelay` so total interval = `1.0 * cooldown`).
   *                Pass `true` to restart a full `cooldown` from the strike frame (`preDelay + cooldown`).
   */
  cancel(reason?: number, resetCd?: boolean): void;
}

interface ArkTriggerEnemySkillOptions {
  target?: EntityRef | null;
  interruptCurrent?: boolean;
  assignCombatAbility?: boolean;
  checkAvailable?: boolean;
  checkActivate?: boolean;
}

interface ArkActionNodeSnapshot {
  readonly sourceUid: number;
  readonly targetUid: number;
  readonly mainTargetUid: number;
  readonly projectileUid: number;
  readonly buffOwnerUid: number;
  readonly modifier: ArkModifierProxy | null;
  readonly atkInfo: ArkAttackInfoProxy | null;
  readonly sourceType: number;
  readonly depth: number;
}

interface ArkTileUnitRef {
  readonly uid: number;
  readonly id: string;
}

interface ArkCheckBuildableEvent {
  readonly unitId: string;
  readonly deployPosition: number;
  readonly row: number;
  readonly col: number;
  readonly tileBuildableType: number;
  readonly slotCount: number;
  readonly existingUnit: ArkTileUnitRef | null;
  readonly topToken: ArkTileUnitRef | null;
  readonly spawnManually: boolean;
  readonly phase: "tile" | "card" | "build_condition" | "locate";
  /** Set `true` or `false` to override vanilla tile/card buildable check (leave `undefined` to keep vanilla). */
  allow?: boolean;
  /** Set `true` to unlock `Tile.m_enableOverlap` during placement so `Tile.m_buildSlots` stacks the unit cleanly. */
  overlap?: boolean;
}

type EntityRef = number | string | { readonly uid: number };
type ProjRef = number | { readonly uid: number };

type ArkPosRef =
  | { readonly row: number; readonly col: number; readonly height?: number; readonly z?: number }
  | { readonly x: number; readonly y: number; readonly height?: number; readonly z?: number };

interface ArkSpawnProjectileOptions {
  lifeTime?: number;
  scale?: number;
  blackboard?: Record<string, number | string | boolean>;
}

interface ArkSpawnLineEffectOptions {
  /** Optional source entity for `BattleController.CreateEffectAtWorldPos` (defaults to `from` entity if present). */
  source?: EntityRef | null;
  /** Playback speed multiplier (default `1.0`). */
  speed?: number;
  /**
   * Deterministic 30Hz duration (seconds) before calling official `Effect.FinishMe(false)`.
   * - Omitted on static `LineRenderer` effects (e.g. `leizi_skill_02_line`, `leizi_attack_02_line`, `enemy_dkmage_attack_line_01`): defaults to `0.35`.
   * - Omitted on `LineEffectEmitterDynamic` / `LineEffectEmitterDynamicToTile`: persistent (managed natively by owners).
   * - `0`: calls `FinishMe(false)` immediately (uses prefab's `_delayToFinish`).
   * - `< 0` or `Infinity`: persistent (never auto-finished).
   */
  duration?: number;
  /** `MountPointType` (`0=FOOT, 1=HIT, 2=MUZZLE, 3=HEAD`, default `1=HIT`) for Entity endpoints. */
  mountPoint?: number;
  /** Override mount point for `from` entity endpoint. */
  fromMountPoint?: number;
  /** Override mount point for `to` entity endpoint. */
  toMountPoint?: number;
  /** Vertical lift in map height units (positive = upward) applied to both endpoints (default `0`). */
  heightOffset?: number;
  /** Vertical lift applied to `from` endpoint (overrides `heightOffset`). */
  fromHeightOffset?: number;
  /** Vertical lift applied to `to` endpoint (overrides `heightOffset`). */
  toHeightOffset?: number;
  /** Optional multi-point polyline chain (when provided with >= 2 waypoints, writes all vertices to each `LineRenderer`). */
  points?: ReadonlyArray<EntityRef | ArkPosRef>;
}

interface ArkEventMap {
  /**
   * Per-frame 30Hz battle tick hook.
   *
   * @remarks WARNING: Any per-frame JS operation must be used with extreme caution!
   * Executing JS at 30Hz carries performance overhead and risks bypassing native Arknights combat
   * semantics (stun, freeze, silence, ASPD, skill lockouts, native triggers).
   * NEVER rewrite native combat pipelines (normal attacks, trap detonation, buff/barrier timers,
   * card respawn cooldowns) or poll `listEnemies()`/`listTraps()` inside `tick`.
   * Prefer native Layer 1/2a `Buff` (`trigger_interval` / `TargetTrigger`) and native `UnitMode`,
   * pure-C++ hot-path APIs (`setProjectileTrajectory`, `setUnitPursuit`, `watchAttributes`, `watchBlock`),
   * and discrete event hooks (`characterBorn`, `skillStart`, `beforeApplyModifier`, `projectileHit`, etc.).
   */
  tick: (frame: number) => void;
  characterBorn: (entity: ArkEntitySnapshot) => void;
  enemyBorn: (enemy: ArkEntitySnapshot) => void;
  entityFinish: (entity: ArkEntitySnapshot, reason: number) => void;
  beforeApplyModifier: (ctx: ArkBeforeApplyModifierEvent) => void;
  afterApplyModifier: (ctx: ArkAfterApplyModifierEvent) => void;
  calculateDamage: (sourceUid: number, targetUid: number, atkInfo: ArkAttackInfoProxy) => void;
  beforeSetHp: (ctx: ArkBeforeSetHpEvent) => number | void;
  /**
   * Fired right before an active `AbilityStandard` executes its spell (`AbilityStandard.OnSpellStart`).
   * Works identically on operators, tokens, traps, and enemies; never fires on Buff DoTs or passive abilities.
   * Return `false` or call `ctx.cancel(reason?, resetCd?)` to cleanly abort the cast with Palsy semantics.
   */
  abilityCastStart: (ctx: ArkAbilityCastEvent) => boolean | void;
  queryMaxEs: (uid: number) => number | void;
  /** Fired discretely on EVERY element break (vanilla 1..5, concurrent non-competing breaks, and custom 100+ elements). */
  elementBreak: (target: ArkEntitySnapshot, elementId: number, elementName: string) => void;
  /** Fired discretely when a custom 100+ element break recovery ends (naturally or via ReduceEpBreakCooldownDuration). */
  elementBreakEnd: (target: ArkEntitySnapshot, elementId: number, elementName: string) => void;
  skillStart: (owner: ArkEntitySnapshot, skillId: string) => void;
  skillEnd: (owner: ArkEntitySnapshot, skillId: string) => void;
  buffStart: (buffKey: string, ownerUid: number, sourceUid: number, stackCnt: number) => void;
  buffFinish: (buffKey: string, ownerUid: number) => void;
  actionNode: (actionName: string, snapshot: ArkActionNodeSnapshot) => boolean | void;
  /** Invoked ONLY for entities registered via `ark.watchAttributes(uid)` (C++ O(1) fast-path filter on zero-[Hotfix] Attributes.GetValue!). */
  overrideAttr: (uid: number, attrType: number, baseVal: number) => number | void;
  /** Invoked ONLY for entities registered via `ark.watchBlock(uid)` (zero-[Hotfix] BlockManager.GetBlockRadius!). */
  overrideBlockRadius: (blockerUid: number, baseRadius: number) => number | void;
  /** Invoked ONLY for entities registered via `ark.watchBlock(uid)` (`Enemy._CheckMotionModeBlockable`). */
  overrideMotionBlock: (enemy: ArkEntitySnapshot, blockerUid: number) => boolean | void;
  /**
   * Generic pure-policy deployment / overlap check hook (`Tile.CheckBuildable`, `Deck.Card.CheckBuildable`,
   * `Tile.LocateCharacter`). Zero overhead when no listener is registered.
   */
  checkBuildable: (ev: ArkCheckBuildableEvent) => void;
  projectileBorn: (proj: ArkProjectileSnapshot) => void;
  projectileHit: (proj: ArkProjectileSnapshot, target: ArkEntitySnapshot) => void;
  projectileStop: (proj: ArkProjectileSnapshot) => void;
  /** Fired transparently from native `Torappu.Battle.Abilities.ProjectileAuraAbility._DoProjectileEnter`. */
  projectileAuraEnter: (proj: ArkProjectileSnapshot, owner: ArkEntitySnapshot | null, auraId: string) => void;
  /** Fired transparently from native `Torappu.Battle.Abilities.ProjectileAuraAbility._DoProjectileExit`. */
  projectileAuraExit: (proj: ArkProjectileSnapshot, owner: ArkEntitySnapshot | null, auraId: string) => void;
  /** Fired discretely by pure-C++ custom projectile trajectories ONLY on bounce or boomerang turnaround. */
  projectileBounce: (proj: ArkProjectileSnapshot, info: ArkProjectileBounceInfo) => void;
  /** Fired discretely by pure-C++ custom projectile trajectories on proximity hit (`damage === 0` when `dealDamage` is false). */
  projectileCustomHit: (proj: ArkProjectileSnapshot, target: ArkEntitySnapshot, damage: number, hitInfo: ArkProjectileCustomHitInfo) => void;
  /** Fired deterministically at exact 30Hz `dueFrame` by `CustomStageSystem` scheduler (`ark.stageSchedule`). */
  stageTimer: (ev: ArkStageTimerEvent) => void;
  /** Fired discretely when a live unit enters an active `StageZone`. */
  stageZoneEnter: (zoneId: string, unit: ArkEntitySnapshot) => void;
  /** Fired discretely when a unit exits an active `StageZone` (or zone deactivates/removes). */
  stageZoneExit: (zoneId: string, unitUid: number) => void;
  /** Fired discretely when a `StageLink` is removed or broken due to endpoint removal. */
  stageLinkBroken: (info: { readonly linkId: string; readonly fromZone: string; readonly toZone: string; readonly reason: string }) => void;
  /** Fired discretely when a `StageMeter` crosses a threshold, hits max, or ends its active window. */
  stageMeterChange: (info: ArkStageMeterChangeEvent) => void;
}

interface ArkGlobalApi {
  // <BEGIN GENERATED FROM ark_script_api.inl>
  on<K extends keyof ArkEventMap>(event: K, listener: ArkEventMap[K]): void;
  frame(): number;
  random(): number;
  dice(prob: number): boolean;

  // Entity & Projectile queries (deterministic UID-sorted)
  getEntity(ref: EntityRef): ArkEntitySnapshot | null;
  listOperators(): ArkEntitySnapshot[];
  listTokens(hostUid?: number | null): ArkEntitySnapshot[];
  listTraps(hostUid?: number | null): ArkEntitySnapshot[];
  listEnemies(): ArkEntitySnapshot[];
  listAllChars(): ArkEntitySnapshot[];
  listAllyMovers(): ArkEntitySnapshot[];
  listProjectiles(): ArkProjectileSnapshot[];
  getProjectile(ref: ProjRef): ArkProjectileSnapshot | null;
  getBlockedEnemies(blocker: EntityRef): ArkEntitySnapshot[];
  getBlocker(enemy: EntityRef): ArkEntitySnapshot | null;

  // Fast-path C++ hook filters (zero-[Hotfix] Attributes & BlockManager)
  watchAttributes(entity: EntityRef): boolean;
  watchBlock(blocker: EntityRef): boolean;

  // Buff & State manipulation
  hasBuff(entity: EntityRef, buffKey: string): boolean;
  addBuff(target: EntityRef, buffKey: string, source?: EntityRef | null, blackboard?: Record<string, number | string | boolean> | null): boolean;
  removeBuff(entity: EntityRef, buffKey: string, decStack?: boolean, decCnt?: number): void;
  setHp(entity: EntityRef, hp: number, opts?: ArkSetHpOptions): void;
  setEs(entity: EntityRef, es: number): void;
  setMaxEsRatio(entity: EntityRef, ratio: number): void;
  setMotionMode(enemy: EntityRef, motionMode: number): void;
  resetMotionMode(enemy: EntityRef): void;
  finishEntity(entity: EntityRef, reason?: number): void;
  triggerEnemySkill(enemy: EntityRef, skillKey: string, opts?: ArkTriggerEnemySkillOptions): boolean;

  // Re-entrant Combat Actions (routed cleanly through BattleHookBus with exact depth tracking)
  dealDamage(source: EntityRef, target: EntityRef, damageType: number, atkScale: number, applyWay?: number, attackType?: number): number;
  dealRawDamage(source: EntityRef, target: EntityRef, damageType: number, rawValue: number, applyWay?: number, attackType?: number, skipEvent?: boolean): number;
  dealElementDamage(source: EntityRef, target: EntityRef, elementType: number, epValue: number, applyResistance?: boolean): number;
  registerElement(def: ArkCustomElementDef): number;
  setIndependentEpBars(enabled: boolean, entity?: EntityRef | null): void;
  dealCustomElementDamage(source: EntityRef, target: EntityRef, element: number | string, rawValue: number, applyResistance?: boolean): number;
  dealElementHeal(source: EntityRef, target: EntityRef, value: number, isCont?: boolean): number;
  reduceEpBreakCooldown(target: EntityRef, deltaSeconds: number): boolean;
  getEpState(entity: EntityRef): ArkEntityEpState | null;
  isInElementBreak(entity: EntityRef, element?: number | string | null): boolean;
  heal(source: EntityRef, target: EntityRef, value: number): void;
  modifySp(source: EntityRef, target: EntityRef, delta: number): void;
  knockBack(target: EntityRef, dirX: number, dirY: number, forceLevel: number, opts?: { changeFace?: boolean; rawForce?: number }): number;

  // Real Engine Entity Spawners, VFX, Spine Animations & Pure-C++ 30Hz Parametric Projectile Trajectories
  spawnToken(tokenKey: string, host: EntityRef | null, row: number, col: number, direction?: number, opts?: ArkSpawnTokenOptions): ArkEntitySnapshot | null;
  spawnStaticProjectile(projectileKey: string, source: EntityRef, row: number, col: number, opts?: ArkSpawnProjectileOptions): ArkProjectileSnapshot | null;
  spawnProjectile(projectileKey: string, source: EntityRef, start: EntityRef | ArkPosRef, target: EntityRef | ArkPosRef, opts?: ArkSpawnProjectileOptions): ArkProjectileSnapshot | null;
  spawnEffect(effectKey: string, targetOrPos: EntityRef | { x: number; y: number; z?: number }, opts?: { source?: EntityRef | null; speed?: number }): boolean;
  spawnLineEffect(effectKey: string, fromRefOrPos: EntityRef | ArkPosRef, toRefOrPos: EntityRef | ArkPosRef, opts?: ArkSpawnLineEffectOptions): boolean;
  playAnim(entity: EntityRef, animKey: string, opts?: { forceFromStart?: boolean; speed?: number }): number;
  replaceAnim(entity: EntityRef, pairs: Record<string, string>, overwrite?: boolean): boolean;
  setProjectileLifeTime(proj: ProjRef, seconds: number): boolean;
  stopProjectile(proj: ProjRef): boolean;
  setProjectileTrajectory(proj: ProjRef, spec: ArkProjectileTrajectorySpec): boolean;
  clearProjectileTrajectory(proj: ProjRef): boolean;

  // Pure-C++ 30Hz Autonomous Pursuit / Steering on Enemy._MoveByRoute & Eased Graphic Height
  setUnitPursuit(entity: EntityRef, spec: ArkPursuitSpec): boolean;
  clearUnitPursuit(entity: EntityRef): boolean;
  animateHeight(entity: EntityRef, targetHeight: number, durationSec?: number, easing?: ArkEasingType, useGlobalPos?: boolean): boolean;
  getHeightOffset(entity: EntityRef): number;

  // Dynamic Tile Rewriting & SPFA Route Recalculation
  getMapSize(): { readonly width: number; readonly height: number };
  getTileInfo(row: number, col: number): ArkTileInfo | null;
  getTilePolluteInfo(row: number, col: number): ArkTilePolluteInfo | null;
  rewriteTile(row: number, col: number, opts: ArkRewriteTileOptions): boolean;
  restoreTile(row: number, col: number, updateRoutes?: boolean): boolean;
  updateMapRoutes(): boolean;

  // Generic Custom Stage Mechanics (CustomStageSystem: Zones, Links, 30Hz Scheduler, Meters, Context Tags)
  stageCreateZone(spec: ArkStageZoneSpec): boolean;
  stageRemoveZone(zoneId: string, reason?: string): boolean;
  stageSetZoneActive(zoneId: string, active: boolean): boolean;
  stageGetZone(zoneId: string): ArkStageZoneSnapshot | null;
  stageGetZonesAt(row: number, col: number, activeOnly?: boolean): string[];
  stageUnitsInZone(zoneId: string, sideMask?: number, motionMask?: number): ArkEntitySnapshot[];
  stageLinkZones(spec: ArkStageLinkSpec): boolean;
  stageUnlinkZones(linkId: string, reason?: string): boolean;
  stageGetLinks(fromZone?: string | null, activeOnly?: boolean): ArkStageLinkSnapshot[];
  stageSchedule(delayFrames: number, tag: string, payload?: unknown, opts?: ArkStageScheduleOptions): number;
  stageCancelScheduled(seqOrGroupKey: number | string): number;
  stageCreateMeter(spec: ArkStageMeterSpec): boolean;
  stageSetMeter(meterId: string, value: number): number | null;
  stageAddMeter(meterId: string, delta: number): number | null;
  stageGetMeter(meterId: string): ArkStageMeterSnapshot | null;
  stageRunTagged<T>(tag: string, fn: () => T): T;
  stageEmitEvent(event: Record<string, unknown>): void;

  // Deck & Cost Meta-Rules (BattleCostManager + DeckRawCostOverrideManager + SortDeckRuntime)
  getCost(): number;
  getMaxCost(): number;
  getMinCost(): number;
  getCostTimerPeriod(): number;
  modifyCost(delta: number, source?: EntityRef | null): boolean;
  setMinCost(val: number): number;
  setMaxCost(val: number): number;
  addCostTimerModifier(mulValue: number, source: EntityRef, priority?: number, lockCost?: boolean): boolean;
  removeCostTimerModifier(source: EntityRef): boolean;
  overrideRawCosts(key: string, costMapByKeyOrUid: Record<string, number>, minCost?: number): boolean;
  clearRawCostOverride(): boolean;
  sortDeck(): boolean;
  moveCardToIndex(cardKey: string | number, index: number): boolean;
  listDeckCards(): ArkCardInfo[];
  hideCard(cardKey: string, hidden: boolean, reason?: string, force?: boolean): boolean;
  setCardHidden(cardKey: string, hidden: boolean, reason?: string, force?: boolean): boolean;
  forceRechargeCard(cardKey: string, count?: number, extendMaxDeploy?: boolean, timing?: number, refreshRemainingCnt?: boolean): boolean;

  // Tile Inspection, Side Switching & Atomic Enemy Spawner
  getTileSlotCount(row: number, col: number): number;
  getTileUnits(row: number, col: number, opts?: ArkGetTileUnitsOptions): ArkEntitySnapshot[];
  switchSide(entity: EntityRef, side: number): boolean;
  setEnemyBlockMask(entity: EntityRef, sideMask: number): boolean;
  spawnEnemy(enemyKey: string, waypoints: ReadonlyArray<{ row: number; col: number; wait?: number; reachDistance?: number }>, opts?: ArkSpawnEnemyOptions): ArkEntitySnapshot | null;

  // Deck / Trap Card & EntityCategory Helpers
  getCardInfo(cardKey: string): ArkCardInfo | null;
  rechargeCard(cardKey: string, count?: number, timing?: number, refreshRemainingCnt?: boolean): boolean;
  getRemainingDeployCnt(): number;
  switchCategory(entity: EntityRef, category: number): boolean;

  // Deterministic 2D Geometry Helpers
  dist(ax: number, ay: number, bx: number, by: number): number;
  pointToSegmentDist(px: number, py: number, ax: number, ay: number, bx: number, by: number): number;
  pointInPolygon(px: number, py: number, polygon: ReadonlyArray<{ x: number; y: number }>): boolean;

  // Structured Telemetry (merged into `custom_snapshot.script`)
  incMetric(key: string, delta?: number): number;
  setMetric(key: string, value: number): void;
  pushEvent(event: Record<string, unknown>): void;
  log(message: string): void;

  // Generic IL2CPP Field Reflection Escape Hatch
  getFieldNumber(entity: EntityRef, fieldName: string): number | null;
  setFieldNumber(entity: EntityRef, fieldName: string, value: number): boolean;
  getFieldString(entity: EntityRef, fieldName: string): string | null;

  // 2.8.01 Engine Enums
  readonly DamageType: { readonly NONE: 0; readonly PHYSICAL: 1; readonly MAGICAL: 2; readonly PURE: 3; readonly HEAL: 4; readonly ELEMENT: 5 };

  readonly ElementType: { readonly NONE: 0; readonly SANITY: 1; readonly WATER: 2; readonly FIRE: 3; readonly DARK: 4; readonly ANGER: 5 };

  readonly DeltaType: { readonly CANCELLED: 0; readonly ADD: 1; readonly MINUS: 2 };

  readonly ApplyWay: { readonly NONE: 0; readonly MELEE: 1; readonly RANGED: 2; readonly ALL: 3 };

  readonly AttackType: { readonly NONE: 0; readonly NORMAL: 1; readonly SPLASH: 2; readonly BUFF: 4; readonly ADDITION: 8 };

  readonly CancelReason: { readonly NONE: 0; readonly UNHURTABLE: 1; readonly MISS: 2; readonly BLOCKED: 3; readonly INTERRUPT: 5 };

  readonly MotionMode: { readonly WALK: 0; readonly FLY: 1 };

  readonly MotionMask: { readonly NONE: 0; readonly WALK_ONLY: 1; readonly FLY_ONLY: 2; readonly ALL: 3 };

  readonly BuildableType: { readonly NONE: 0; readonly MELEE: 1; readonly RANGED: 2; readonly ALL: 3 };

  readonly HeightType: { readonly LOWLAND: 0; readonly HIGHLAND: 1 };

  readonly Direction: { readonly UP: 0; readonly RIGHT: 1; readonly DOWN: 2; readonly LEFT: 3 };

  readonly SideType: { readonly NONE: 0; readonly ALLY: 1; readonly ENEMY: 2; readonly BOTH_ALLY_AND_ENEMY: 3; readonly NEUTRAL: 4; readonly ALL: 7 };

  readonly EntityCategory: { readonly NONE: 0; readonly DEFAULT: 1; readonly TRAP_OR_ITEM: 2; readonly OBSTACLE: 4 };

  readonly ProfessionCategory: { readonly NONE: 0; readonly WARRIOR: 1; readonly SNIPER: 2; readonly TANK: 4; readonly MEDIC: 8; readonly SUPPORT: 16; readonly CASTER: 32; readonly SPECIAL: 64; readonly TOKEN: 128; readonly TRAP: 256; readonly PIONEER: 512 };

  readonly AttributeType: { readonly MAX_HP: 0; readonly ATK: 1; readonly DEF: 2; readonly MAGIC_RESISTANCE: 3; readonly COST: 4; readonly BLOCK_CNT: 5; readonly MOVE_SPEED: 6; readonly ATTACK_SPEED: 7; readonly BASE_ATTACK_TIME: 8; readonly MAX_EP: 28; readonly EP_RECOVERY_PER_SEC: 29; readonly EP_DAMAGE_RESISTANCE: 31; readonly EP_RESISTANCE: 32; readonly EP_BREAK_RECOVER_SPEED: 35; readonly BLOCK_RADIUS_SCALE: 37 };

  readonly AbilityFinishReason: { readonly NORMAL_EXIT: 0; readonly INTERRUPTED: 1; readonly OWNER_DEAD: 2; readonly TARGET_DEAD: 3; readonly PALSY: 4 };

  readonly ActionPurposeMask: { readonly NONE: 0; readonly DAMAGE: 1; readonly HEAL: 2; readonly EP_DAMAGE: 4; readonly EP_HEAL: 8 };

  readonly AbilityCategory: { readonly NONE: 0; readonly PASSIVE: 2; readonly ACTIVE: 4 };

  readonly AbilityFamilyGroup: { readonly ATTACK: 0; readonly COMBAT: 1; readonly SKILL: 2; readonly TALENT: 3; readonly GENERAL: 4 };

  readonly MountPointType: { readonly FOOT: 0; readonly HIT: 1; readonly MUZZLE: 2; readonly HEAD: 3; readonly UI: 4; readonly GROUND: 7 };
  // <END GENERATED FROM ark_script_api.inl>
}

declare const ark: ArkGlobalApi;
