# 弹道系统

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [攻击范围与盲区视野](./range-and-vision.md) · [索敌、可选性与目标选择](./target-selection.md) · [伤害计算与防护管线](../combat/damage.md) · [异常状态与抵抗免疫](../status/abnormal-states.md)

本文说明《明日方舟》核心战斗中弹道对象的生命周期、壳体与 `Projectiles.*` `124` 类行为组件装配体系、确定性碰撞入队、攻击力缓存与 `damageMissFlag` 传递、弹射/链式/散射/周期多段/激光盒与浮游炮命中机制、单段轨迹数学与 `GroupedMovement` 多段变轨，以及连线拉扯与弹道拦截光环机制。

![弹道生命周期、多段变轨与命中拦截架构](../diagrams/targeting-projectiles.svg)

---

## 1. 弹道生命周期与组件全景

### 1.1 `Projectile` 分配、延迟出生与每帧更新

`Torappu.Battle.Projectile`（继承自 `BObject`）与 `ObjectManager` 共同驱动弹道完整生命周期：

1. **分配与初始化**：从对象池执行 `OnAllocate` → `Init(...)`（三个重载）→ `_InitInline`，记录 `m_source`（发起者）、`m_sourceMapPos`、`sourceMapLayer`、`m_startMapPos`、`m_traceTarget`（追踪目标实体）与 `m_traceTargetMapPos`（目标坐标快照）、`m_ability` 及 `m_sharedActionBlackboard`。
2. **随机出生延迟**：若配置了 `_randomDelayToBorn` 或 `_randomDelayToBornKey`（经 `_ResolveRandomDelayToBornMax` 解析），进入 `_DelayToBorn` 协程延迟触发 `OnProjectileBorn` 与主特效创建 `_CreateMainEffect`。
3. **逻辑与表现分离（`Projectile.Type`）与皮肤逻辑枪口（`BattleController._ShouldUseSkinLogicalMuzzle`）**：
   - 支持 `NORMAL (0)`、`ONLY_LOGIC (1)` 与 `ONLY_GRAPHIC (2)`；可通过 `AttachGraphicProjectile` 将纯表现弹道绑定至逻辑弹道。
   - 当 `source.TryHookProjectile` 命中皮肤假弹道时，`BattleController.CreateProjectile`（`0x658580`）分别创建 `ONLY_LOGIC (1)` 与 `ONLY_GRAPHIC (2)` 双弹道，并通过 `BattleController._ShouldUseSkinLogicalMuzzle(source, start, projectileKey, hasFakeProjectile)`（`0x6751B0`）决定逻辑弹道起飞点：
     - **未启用 `SkinBattleLogicConfig` 时**：若 `source` 非 `Unit`、`animator` 非 `SpineAnimator`、无 `skinHooker` 或 `skinHooker.battleLogicConfig.enabled (+0x10) == false`，直接返回 `hasFakeProjectile`——即对未启用该配置但配置了 `FakeProjectile` 的皮肤，无论原 `start` 是何挂点或地块，逻辑弹道一律改写至 `source.GetMountPoint(muzzlePoint)` 起飞。
     - **启用 `SkinBattleLogicConfig` 后**：仅当 `start` 为 `MountPoint`、`mp.entity == source`、`mp.transform (+0x10) != null`，且 `mp.transform` 等于 `source.GetMountPoint(MUZZLE = 2).transform` 或 `animator.GetMountPoint(MUZZLE = 2)` 时才放行；非自身 `MUZZLE` 挂点（如 `HIT`、`FOOT`、`SPECIAL_*` 或其他实体/地块）一律返回 `false`（保留原 `start`）。满足枪口条件但 `hasFakeProjectile == false` 时记录错误日志并返回 `false`，仅 `hasFakeProjectile == true` 时返回 `true`。
4. **每帧推进（`Projectile.OnTick`）与重复命中冷却时钟**：
   - 将逻辑帧步长 `deltaTime` 乘以 `_GetProjectileTimeScale()`（受运动时间缩放与减速光环影响），累加 `currentTime` 并依次驱动全部 `Projectile.Behaviour.OnTick`；
   - **单目标重复命中冷却表（`m_targetsAlreadyHit`）不随缩放后的 `deltaTime` 递减**：`Projectile.UpdateAlreadyHit`（`0x970940`）直接读取未缩放的全局逻辑时钟 `BattleController.fixedPlayTime` 与 `m_keepAlreadyHitTime (+0xB8)`，当 `m_keepAlreadyHitTime < 0` 时写入永久哨兵 `FP(-1)`，否则写入绝对过期时间戳 `BattleController.fixedPlayTime + m_keepAlreadyHitTime`；`Projectile.CheckTargetAlreadyHit`（`0x96B890`）在未命中键时返回 `false`，`expireTime < 0` 时恒返回 `true`，其余情况以严格大于 **`expireTime > BattleController.fixedPlayTime`** 判定。因此弹道减速光环（`RegisterMoveScale`）不会延长单目标重复命中冷却（减速后的持续穿透弹道在目标碰撞盒内停留更久，可对同一目标命中更多次），且当 `m_keepAlreadyHitTime == 0` 时同帧内即可重复命中同一目标；
   - 到达判定基准距离常量为 `Consts.PROJECTILE_REACHED_DISTANCE = 0.1f`；当满足 `currentTime >= m_lifeTime`、`(stopWhenTraceTargetDied && !ValidAndAlive(m_traceTarget))` 或 `ExtraCheckToFinish()` 时，执行 `StopMe()` → `OnProjectileStop` → `OnRecycle`。

### 1.2 概念映射、10 类壳体与 `Projectiles.*` 124 类组件

客户端并未为穿透、回旋镖或常见曲线单独派生大量顶层 `Projectile` 子类，而是以少量弹道壳体装配 `Torappu.Battle.Projectiles` 下的 `BasicMovement`、`HitBehaviour` 与通用 `Projectile.Behaviour` 组合实现：

| 机制概念 | 实际类型 | 实现方式简述 |
|---|---|---|
| 运动抽象基类 | `Torappu.Battle.BasicMovement` | 继承自 `Projectile.Behaviour`，统一管理位置、方向、抵达与转向插值 |
| 追踪 / 直线 / 函数曲线运动 | `Projectiles.AdvancedMovement` + 5 类 `MovementCalculator` | 通过 `MoveType (0~9)` 驱动追踪、定距、两点插值、波浪与参数曲线 |
| 抛物线 / 环绕 / 碰壁反弹 | `ParacurveMovement` / `RotateAroundMovement` / `ReboundMovement` | 分别处理动态重力抛物线、定角速度轨道环绕与越界/高台折返 |
| 穿透 / 周期多段 / 折返回旋 | `SimpleProjectile` + `HitBehaviour` / `MultiHitBehaviour` / `CoolDownAfterHitBehaviour`；`_comeBack` | 穿透由最大命中次数与碰撞体控制，折返由运动组件 `_comeBack` 驱动 |
| 连线牵引 / 捕网 / 激光 / 锚点 | `LinkProjectile` 家族（4 子类）与 `Thorn2ExtraProjectile` / `Thorn2PolygonProjectile` | 分别实现协程拉扯、激光维持、地面限定套索与多边形区域锚点 |

**弹道壳体继承树（`Torappu.Battle.Projectile`，共 `10` 类）**：
- **`SimpleProjectile`**：标准弹道，配置 `_stopAfterMaxHit`、`_stopAfterFirstHit`、`_stopWhenSourceInvalid`、`_alwaysHitTraceTargetInTheEnd`、`_alwaysHitTraceTargetWhenReached`、`_alwaysReachInTheEnd`、`_limitedMaxHitNumToSourceBlockedCnt` 等核心控制开关；派生 `Thorn2ExtraProjectile`（维护连接登记与额外区域更新）与 `Thorn2PolygonProjectile`（动态维护多边形范围格集合 `m_polygonRangeTiles` 与锚点 `m_extraAnchor`）。
- **`BounceProjectile`**：配合 `BounceHitBehaviour` / `BouncedAdvancedMovement` 实现弹跳弹道，覆写 `CheckTargetAlreadyHitAndUpdate` 管理弹射已命中冷却表。
- **`LinkProjectile`**（抽象基类，含 `_linkDuration`、`_isSilenceable`、`_keepHitTarget`、`_splitDamage`、`_dontHitInvincibleTarget` 与 `MeleeModifierSplitter`）：派生 `HarpoonProjectile`（钩爪拉扯）、`LaserProjectile`（持续激光）、`LassoProjectile`（套索牵引）与 `NetCatcherProjectile`（两段式捕网），基于协程 `DoLink(Entity target)` 维持与目标的持续链接。
- **嵌套控制器与根命名空间通用行为**：`Projectile.Behaviour`（所有运动与命中行为的虚钩子基类；`Torappu.Battle` 根命名空间另含 `CacheAtkToBBBehaviour`、`ProjectileTileMarkBehaviour`、`ScaleAtkScaleViaTimeRatioBehaviour` 3 个通用行为）与 `Projectile.ActionController`（集中处理命中/离开/结束时的 Buff 挂卸载与 `ActionNode` 结算）。

**`Torappu.Battle.Projectiles` 命名空间组件全景（共 `124` 个类型定义，剔除编译器生成状态机/闭包与嵌套类型后共 `109` 个核心业务类）**：

| 分类 | 基类 / 归属 | 数量（全量 / 核心） | 代表子类与职责分布 |
|---|---|---:|---|
| 弹道运动轨迹组件 | `BasicMovement` / `AdvancedMovement` / `ParacurveMovement` / `FarthestPointMovement` | 33 / 31 | `BasicMovement` 直系 12 类（`AdvancedMovement`、`AmiyaDefaultMovement`、`AmiyaS2Movement`、`ArchookMovement`、`AttachToTarget`、`GroupedMovement`、`HarpoonMovement`、`HoveringInPlaceMovement`、`NarantS3Movement`、`NetCatcherMovement`、`ParacurveMovement`、`RotateAroundMovement`）；`AdvancedMovement` 派生 17 类（`BouncedAdvancedMovement` → `BouncedWithParacurveMovement`、`FarthestPointMovement` → `ReboundMovement` / `SectorFarthestPointMovement`、`ConditionalGridStopMovement`、`ScanMovement`、`TokenRelayAdvancedMovement`、`VerticleMovement` 等）；`HarpoonMovement` 派生 1 类（`KeepSourceRelativePosDelayed`）；`ParacurveMovement` 派生 3 类（`BrigidS2ParacurveMovement`、`NearestHighlandWallBottomMovement`、`ParacurveMovementWithRandomLocation`） |
| 轨迹计算器、切换器与数据 | `AdvancedMovement.MovementCalculator` / `MovementSwitchController` | 12 / 8 | 5 类 `MovementCalculator`（`FuncCurveAndXLengthMovementCalculator`、`FuncInitSpeedAndAccCalculator`、`FuncTurnAndWaveToTargetMovementCalculator`、`FuncTimeBasedMovementCalculator` → `FuncTimeToStepedAngleAndTimeCalculator`）；`MovementSwitchController` 及 4 个特化切换器（配合 `GroupedMovement` 实现单弹道分段变轨）；2 个曲线参数数据类 |
| 碰撞、范围、光环与浮游命中 | `HitBehaviour` / `SelectorHitBehaviour` / `AuraHitBehaviour` / `MultiFunnelHitBehaviour` | 32 / 28 | `HitBehaviour` 族 5 类（`HitBehaviour`、`MultiHitBehaviour`、`ScaleableHitBehaviour` 等）；`SelectorHitBehaviour` 族 15 类（`BoomerHitBehaviour`、`BounceHitBehaviour`、`ChainLightningHitBehaviour`、`ScatteredProjectileHitBehaviour`、`VortexMultiHitBehaviour`、`TileSelectorHitBehaviour` 等）；`AuraHitBehaviour` 族 4 类（`AuraHitBehaviour`、`ScalableAuraHitBehaviour`、`RespawnProjectileAuraBehaviour` 等）；`MultiFunnelHitBehaviour` 族 3 类（含 `GdglowHitBehaviour` 等）；5 个独立命中行为（`FunnelHitbehaviour`、`LaserHitBehaviour`、`SelectorForScanHitBehaviour`、`SfsuiSkill3HitBehaviour`、`SmdeerAttackHitBehaviour`） |
| 通用 `Projectile.Behaviour` 与辅助类型 | `Projectile.Behaviour` / 辅助结构 | 47 / 42 | 涵盖渲染器与特效/音效控制（`EffectBehaviour`、`FaceProjectileRotationToTargetDirection`、`ProjectileActionBehaviour`、`ProjectileReachConditionBehaviour`）、按格数/时间递增黑板值、条件截停（`StopInMagicCircuitBehavior`、`StopOnMaxDistanceBehaviour`、`StopOnSourceSkillInactiveBehaviour`、`StopOnTileConditionBehaviour`）、通用拉扯（`PullHitTargetBehaviour`）、碰撞冷却（`CoolDownAfterHitBehaviour`）以及 4 个辅助类型（含 `ProjectileSourceTracker` 与 `TokenRelay` 通知结构体 `TokenRelayReachedInfo`） |

---

## 2. 命中结算、攻击力缓存与特殊命中组件

### 2.1 碰撞检测、`HitBehaviour` 确定性入队与 `DealHitTarget`

弹道命中由各类 `Projectile.Behaviour` 驱动，最终均汇总至 `Projectile.DealHitTarget(Entity target, bool force)`：

1. **物理碰撞单目标（`HitBehaviour`）**：`OnTriggerEnter2D` 通过 Unity 2D 触发器捕获碰撞后，**不会在物理回调中直接修改战斗状态**，而是调用 `BattleController.TrigOrQueueFixedPtrEvent(..., priority = 1000)` 排入确定性事件队列，延迟至逻辑帧内统一结算，避免物理回调顺序破坏录像确定性；同时支持于 `OnProjectileReached` / `OnProjectileStop` 结算。
2. **选择器范围/链式命中（`SelectorHitBehaviour`）**：内部挂载独立的 `TargetSelector _selector`，在到达（`OnProjectileReached`）、停止（`OnProjectileStop`）或周期计时器 `PeriodicTimer` 触发（`OnTick`）时以弹道当前位置调用 `_selector.FindTargets_DISPOSE` 对范围内实体执行溅射/链式命中（代表子类含 `BoomerHitBehaviour`、`ChainLightningHitBehaviour`、`VortexMultiHitBehaviour`、`ScatteredProjectileHitBehaviour`、`TileSelectorHitBehaviour`）。
3. **常驻光环命中（`AuraHitBehaviour`）**：维护进入光环的 `m_targetMap` 与 `validTargets`，支持 `_checkVerifyTargetOnTick` 每帧或按 `_tickInterval` 重新校验已入圈目标合法性，并在入圈时附加 `_buffs` 列表、离圈时清理。
4. **最终命中触发链（`Projectile.DealHitTarget` 与 `Projectile.OnHitTarget`）**：
   - `DealHitTarget` 依次执行：`CheckTargetAlreadyHitAndUpdate` 查重 → 校验 `m_currentHitNum < m_maxHitNum` → 递增 `m_currentHitNum` → `OnHitTarget(target)` → 若满足 `stopAfterFirstHit` 或 `(stopAfterMaxHit && m_currentHitNum >= m_maxHitNum)` 则调用 `StopMe()`。
   - `Projectile.OnHitTarget`（`0x96E5B0`）的精确执行顺序为：`UpdateAlreadyHit(target)` → `m_behaviours[i].OnHitTarget(target)` → **`source.OnProjectileHitTarget(this, target)`**（当 `m_type != ONLY_GRAPHIC (2)` 且 `source != null`）→ **`_actionController.OnHitTarget(target)`**（执行 `ON_HIT_OBJECT` 动作节点与附加 `BuffData`）→ 命中音效（非 `ONLY_GRAPHIC`）→ `ProjectileEffect.OnProjectileHit()` → 清理 `clearOnProjectileHit (+0x19)` 跟随特效。发起者的 `OnProjectileHitTarget` 回调早于伤害与 Buff 结算触发。
5. **抵达回调（`Projectile.OnProjectileReached`）与停止拦截边界（`Projectile.OnProjectileStop`）**：
   - `Projectile.OnProjectileReached`（`0x96ECB0`）在 `_fireProjectileReachedEvent (+0x80) == true` 且 `source != null` 时向 `source.eventPool` 派发 `Entity.Event.ON_PROJECTILE_REACHED (41)`，随后经 `if (!m_hasReached (+0xAE))` 置位 `m_hasReached = true` 并调用 `DealProjectileReached()` 与主特效清理。
   - `Projectile.OnProjectileStop`（`0x96EDD0`）仅在 `!m_isEliminated (+0xAD)`（未被拦截销毁）时检查 `alwaysHitTraceTargetInTheEnd`（触发 `_DealHitTraceTarget()`）与 `alwaysReachInTheEnd`（触发 `OnProjectileReached()`）。当弹道经 `TryEliminate()` 被拦截消除（`m_isEliminated == true`）时，上述保底命中与保底抵达均被跳过，但 `_actionController.OnProjectileStop()`（`ON_PROJECTILE_STOP` 动作节点与停止清 Buff）、全部 `m_behaviours[i].OnProjectileStop()`、`clearOnProjectileStop (+0x18)` 跟随特效清理、`ClearMainEffectIfNot()` 及停止音效（非 `ONLY_GRAPHIC`）仍会无条件执行。此外，挂载 `BasicMovement` 的弹道在 `BasicMovement.OnProjectileStop`（`0x946E00`）中还存在第二条独立的停机保底抵达路径（同样受 `!projectile.isEliminated` 门控，详见 §3.1）。

> **`Projectile.OnProjectileReached`（`0x96ECB0`）事件派发顺序**：该方法将 `Entity.Event.ON_PROJECTILE_REACHED (41)` 的派发代码置于 `if (!m_hasReached)` 去重守卫之前；配合 `OnProjectileStop` 在 `!m_isEliminated && alwaysReachInTheEnd` 时未查 `!m_hasReached` 即再次调用 `OnProjectileReached()`，同时启用 `_fireProjectileReachedEvent` 与 `alwaysReachInTheEnd` 的弹道在正常抵达并停止时会向发起者派发两次 `ON_PROJECTILE_REACHED (41)` 事件。

### 2.2 攻击力缓存、`damageMissFlag` 与 Buff 附加管线

- **`damageMissFlag` 命中率标志传递与常规 Buff 附加（`Projectile.ActionController._AttachBuffs`，`0x9630E0`）**：
  - 物理与法术命中率（`damageHitratePhysical` / `damageHitrateMagical`）在 `AbstractBasicAttack.OnCastStart` 时一次性掷骰并写入 `Ability.damageMissFlag`；发射远程弹道时经 `RangedAttack.CreateProjectile` → `BattleController.CreateProjectile` 复制至 `Projectile.damageMissFlag`（偏移 `0x198`）。
  - 命中伤害结算时，由 `Entity._VerifyAbilityDamageMiss` 读取该标志并按 `CancelReason.HIT_FAILED (6)` 取消本次伤害（详见 [伤害计算与防护管线](../combat/damage.md)）。
  - 弹道自身的常规 Buff 附加由 `Projectile.ActionController._AttachBuffs(IList<BuffData> buffs, Entity target)`（`0x9630E0`）执行：
    1. **停机早退门控**：入口检查 `if ((projectile == null || projectile.isStopped) && _detachAllBuffsWhenStopped) return;`。配置 `_detachAllBuffsWhenStopped (+0x11)` 的弹道在进入 `isStopped == true` 后（如 `OnProjectileStop` 触发 `alwaysHitTraceTargetInTheEnd` 保底命中时）直接跳过常规 `m_buffsToAttach` 附加；
    2. **弹道侧 `damageMissFlag` 过滤**：遍历 `buffs` 查表后校验 `if (!projectile.damageMissFlag || !config.data.isDamageMissable)`（`BuffData +0x22`），当 `projectile.damageMissFlag == true` 时跳过所有 `isDamageMissable == true` 的常规 Buff；
    3. **附加与登记**：调用 `target.AddBuff(..., sourceProjectile: this.projectile, ...)` 传入来源弹道引用，并将 `buff.instanceUid` 记入 `m_attachedBuffsForTargetMap (+0x40)`（受 `OnHitTargetLeft` 按 `_detachBuffsWhenTargetLeave (+0x10)` 清理）。
- **末尾额外 Buff（`_extraBuffsInTheEnd`）的三条附加路径**：
  - `_AttachExtraBuffWhenStopHit(Entity target)`（`0x9638E0`）：当 `target != null && !_extraBuffsInTheEnd.IsNullOrEmpty() && _useExtraBuffsWhenStopHit (+0x20) && projectile.isStopped` 时触发；
  - `_AttachExtraBuffWhenReached(Entity target)`（`0x963660`）：当 `target != null && !_extraBuffsInTheEnd.IsNullOrEmpty() && _addExtraBuffsWhenReached (+0x21) && projectile.hasReached` 时由 `OnProjectileReached` 传入 `projectile.traceTarget` 触发；
  - `_AttachExtraBuffWhenStop()`（`0x963B60`）：作为默认兜底路径，仅当 `!_addExtraBuffsWhenReached && !_useExtraBuffsWhenStopHit`、`traceTarget != null`、`traceTarget.alive`、`projectile.type != Projectile.Type.ONLY_GRAPHIC (2)` 且 `_extraBuffsInTheEnd` 非空时触发。
  - **路径共性与守卫差异**：三条路径均忽略 `projectile.damageMissFlag` 与 `BuffData.isDamageMissable`（命中率未命中时仍附加），调用 `target.AddBuff` 时 `sourceProjectile` 均传入 `null`，并将生成的 `buff.instanceUid` 记入独立的 `m_attachedExtraBuffsForTargetMap (+0x48)`（不受 `OnHitTargetLeft` 卸载）。三者中仅 `_AttachExtraBuffWhenStop` 校验了 `projectile.type != ONLY_GRAPHIC (2)` 与 `traceTarget.alive`，`_AttachExtraBuffWhenStopHit` 与 `_AttachExtraBuffWhenReached` 未在方法内校验上述两项条件。

> <span class="client-bug-badge">客户端 Bug</span> `Projectile.ActionController.InitFromProjectile(Projectile sourceProjectile, Projectile projectile)`（`0x962050`）在从母弹道初始化派生弹道时，对 `m_actionsToAttach (+0x28)` 的 7 个事件槽逐槽清空并调用 `RegisterActions(..., additive: true)` 逐项拷贝，但对 `m_buffsToAttach (+0x30)` 直接执行浅引用赋值（`this.m_buffsToAttach = sourceProjectile._actionController.m_buffsToAttach`）。由于 `RegisterBuffs(buffDataList, additive: false)`（`0x962C60`，由 `Init` 调用）在列表已存在时会就地 `Clear()` 再 `AddRange()`，母弹道回池复用或母/子弹道任一方以 `additive: false` 调用 `RegisterBuffs` 时，会直接清空或覆盖仍在飞行中的关联弹道 Buff 列表。

- **发射时刻攻击力快照与实时读取语义**：
  - 发射瞬间，`Nodes.ApplyDamage.PreprocessForProjectile` 将 `source.atk` 快照存入 `m_cachedAtk`（若 `source == null` 则存 `-1`）。
  - **标准 `Nodes.ApplyDamage`**：`CreateDamageModifier` 在命中瞬间先检查 `source != null`——只要发射者仍存活在场，始终调用 `BattleUtil.CalculateDamageBySource` 实时读取当前面板 `source.atk`；仅当发射者在弹道飞行途中退场或阵亡（`source == null`）时，才回退调用 `CalculateDamageByAtkNoSource(Max(0, m_cachedAtk), ...)` 使用缓存快照值。
  - **无条件锁定发射面板**：仅发生在显式配置 `Nodes.ApplyCacheAtkDamageFromProjectile`（对应 `RangedAttack._useCachedAtkOnly`）或 `CacheAtkToBBBehaviour` 的特定技能/弹道中。
- **弹道动态倍率修改（`Projectile.ApplyAtkScaleToDamageNode`，`0x96B0A0`）**：
  - 仅识别 `AbstractBasicAttack`、`ProjectileToTileAbility` 与 `Heal` 三类 `this.ability`，其他能力发射的弹道静默跳过；其中 `Heal` 分支忽略 `alsoApplyToElementDamage`。
  - 当 `oneShot == false`（如 `BounceHitBehaviour._ApplyAtkScale`）时，直接就地修改父 `Ability` 实例的 `atkScale` 与伤害节点，形成永久状态污染；并发飞行中的同能力弹道若以 `overwrite == false` 叠乘会受跨弹道串扰。

> **`Projectile.ApplyAtkScaleToDamageNode`（`0x96B0A0`）三项实现边界**（常规弹射 `BounceHitBehaviour` 与浮游 `FunnelHitbehaviour`/`MultiFunnelHitBehaviour` 传 `createNewNode: false`，仅 `NarantS2HitBehaviour`、`GdglowHitBehaviour`、`AuraHitBehaviour`、`ChainLightningHitBehaviour` 等路径传入 `createNewNode: true` 或动态参数）：
> 1. **`oneShot && !overwrite` 还原叠乘**：先记录 `oldScale` 并调用 `ability.ApplyAtkScale(atkScale, overwrite, createNewNode: true)` 修改父能力；当 `oneShot == true` 试图还原父能力时，误将入参 `overwrite` 原样回传（而非传 `true`），导致 `AbstractBasicAttack`、`ProjectileToTileAbility`、`Heal` 三个分支在 `oneShot == true && overwrite == false` 时将父能力倍率叠乘为 `oldScale * atkScale * oldScale`，而非恢复为 `oldScale`。
> 2. **`alsoApplyToElementDamage && oneShot` 误覆元素倍率**：未保存父能力原有元素损伤倍率，还原时直接以原攻击倍率 `oldScale` 调用 `ApplyElementDamageScale(oldScale, createNewNode: true)`，覆盖原有元素损伤系数。
> 3. **`createNewNode: true` 丢失 `m_cachedAtk` 快照与 `_deliveryParaWhenReplaceActionNode` 继承边界**：分配新 `Nodes.ApplyDamage` / `Nodes.ApplyElementDamage` 实例后直接调用 `_actionController.RegisterActions(ON_HIT_OBJECT, actions, additive: false)`，绕过 `Projectile.RegisterActions(..., cacheAtk: true)`（`0x96F740`）与 `PreprocessForProjectile`，默认导致新节点未写入发射时刻攻击力快照 `m_cachedAtk`；发起者退场后，退场回退伤害读取默认值 `0` 而非发射时刻攻击力。`AbstractBasicAttack` 具备序列化开关 `_deliveryParaWhenReplaceActionNode`（`+0x22D`），开启时 `ApplyAtkScale`（`0xF6DD10`）与 `ApplyElementDamageScale`（`0xF6DE60`）在 `createNewNode: true` 重建节点时会调用 `DeliverPreprocessPara(oldNode)`（`Nodes.ApplyDamage` `0x1154520` / `Nodes.ApplyElementDamage` `0x116B660`）继承旧节点的 `m_cachedAtk` 快照；而 `AbstractBasicAttack.ReplaceDamageNode`（`0xF6EBE0`）与 `ProjectileToTileAbility`（`ApplyAtkScale` `0xFA9AA0` / `ApplyElementDamageScale` `0xFA9BE0`）均不执行该继承。

### 2.3 弹射体系：`BounceHitBehaviour` 与 `BouncedAdvancedMovement`

弹射机制由命中侧的 `BounceHitBehaviour` 与运动侧的 `BouncedAdvancedMovement` 协同完成：每次抵达目标时由运动组件触发 `TouchReached`，再由 `BounceHitBehaviour.DoSelectTargetToHit` 完成本次伤害结算、倍率衰减与下一跳重定向。

#### 2.3.1 弹射选敌、去重与结束判定（`BounceHitBehaviour.DoSelectTargetToHit`）

每次弹道抵达触发时，按以下严格顺序执行：

1. **确定搜索锚点 `pos`**：
   - 若当前 `traceTarget != null`，直接取 `traceTarget.mapPosition`；
   - 否则若开启 `_useMapPosIfTargetInvalid (0xC7)` 且 `projectile.traceTargetMapPos.HasValue`，改用 `traceTargetMapPos.Value`；其余情况沿用入参位置。
2. **执行当前跳命中结算**（前提 `traceTarget != null`）：
   - **异选择器溅射分支（`_dealHitWithOtherSelector && _hitSelector != null`）**：先调用 `_ApplyAtkScale()`，再用 `_hitSelector.FindTargets_DISPOSE(pos)` 搜敌并遍历调用 `DealHitTarget(target, false)`；
   - **标准直击 / 残余跳数转多段分支**：若开启 `_bounceTimesAsDamageTimes (0xA8)` 且剩余跳数 `m_bounceTimes > 0`，则将 `1..m_bounceTimes` 逐一通过 `AsyncUtil.InvokeAsyncFixedSeconds` 调度延迟协程（句柄记入 `m_coroutineIdList`）对当前 `traceTarget` 补发后续伤害；随后调用 `_ApplyAtkScale()` 并立即对当前 `traceTarget` 调用 `DealHitTarget(traceTarget, false)`。
3. **更新已命中记录**：
   - 若开启 `_canSelectAllExceptTracetarget (0xC4)`，先清空 `m_targetsList`（每跳仅禁止立即原地弹回刚命中的目标，允许弹回更早命中过的目标）；
   - 若开启 `_sortTargetsByHitCountAsc (0xE0)`，递增 `m_targetCountDict[traceTarget]`（首次记为 `1`）；否则将 `ObjectPtr.Wrap(traceTarget)` 追加至 `m_targetsList`。
4. **继续弹射条件校验**：
   - 若配置了 `_bounceConditionValidator (0xD8)`，校验 `traceTarget != null && _bounceConditionValidator.Validate(traceTarget)`；不通过则立即调用 `_DoEndBounce()` 并提前返回，不再寻找下一跳。
5. **首次弹射替换主特效**：
   - 若 `!m_hasStartBounce` 且 `_overwritedMainEffectAfterFirstHit` 非空，调用 `projectile.ReplaceMainEffect(...)`。
6. **检索下一跳目标**（前提 `m_bounceTimes > 0`）：
   - 调用主选择器 `selector.FindTargets_DISPOSE(pos)` 获得候选列表 `candidates`，按配置走两条路径：
   - **路径 A：按命中次数升序（`_sortTargetsByHitCountAsc == true`）**：若 `candidates.Count > 0`，按 `m_targetCountDict` 升序排序（`<DoSelectTargetToHit>b__44_1`）；仅当 `candidates.Count > 1` 时移除当前 `traceTarget`（保证存在其他目标时不连打同一人，场上仅剩 1 个目标时仍可继续对其重弹）；取 `candidates[0]` 调用 `m_movement.ChangeTraceTarget(next)` 并标记 `needEnd = false`。
   - **路径 B：默认列表去重（`_sortTargetsByHitCountAsc == false`）**：
     1. 顺序遍历 `candidates`，选中第一个不在 `m_targetsList` 中的目标调用 `m_movement.ChangeTraceTarget(next)`；
     2. 若全部候选均已命中且开启 `_allowRepetitionIfNoTarget (0xB0)`，检查数量门槛：**开启 `_fixAllowRepetitionIfNoTarget (0xD0)` 时要求 `candidates.Count > 0`，未开启时要求 `candidates.Count > 1`**；满足门槛后顺序选中第一个 `!= traceTarget` 的目标执行 `ChangeTraceTarget`；
     3. 若仍未找到下一跳，且开启 `_hitTraceTargetIfNoOtherTarget (0xC6)` 并且 `traceTarget != null`，对当前 `traceTarget` 额外补发一次 `DealHitTarget(traceTarget, false)`。
7. **结束与计数收尾**：
   - 若 `needEnd || m_bounceTimes <= 0`，调用 `_DoEndBounce()`；
   - 随后统一执行 `m_bounceTimes--`、`m_hasStartBounce = true`；若开启 `_assignHasStartBounceToBB (0x108)`，将已起跳标记写入弹道黑板。

#### 2.3.2 逐跳倍率衰减与覆写（`BounceHitBehaviour._ApplyAtkScale`）

若 `_notApplyBounceAtkScale (0xE1)` 为真，直接跳过不修改伤害倍率；否则：

1. 初始取基础倍率 `scale = m_atkScale (0x148)`；
2. 当 `m_hasStartBounce == true` 时，计算已发生的弹跳序号 `k = m_allBounceTime (0x138) - m_bounceTimes (0x10C)`：
   - 若开启 `_onlyApplyAppendAtkScaleAfterStartBounceOnce (0xE2)` 且 `k >= 1`，直接令 `scale = m_atkScaleRatePerBounce (0x140)`（首次弹跳后改为固定倍率，不再逐跳累乘）；
   - 否则调用 `BattleUtil.MergeScaleMultipleTimes(m_atkScale, m_atkScaleRatePerBounce, k)` 执行累乘衰减/递增；
3. 若 `_bounceAtkScaleBlackboard (0xE8)` 非空，先将 `scale` 写回弹道黑板；
4. 调用 `projectile.ApplyAtkScaleToDamageNode(scale, false, _overWriteAtkScale /* 0xF0 */, false)` 将倍率生效至伤害节点（`_overWriteAtkScale` 控制覆写或叠乘原有倍率）。

#### 2.3.3 弹跳抵达与逻辑/表现弹道同步（`BouncedAdvancedMovement`）

`BouncedAdvancedMovement` 支持逻辑弹道与表现弹道分离（`m_followsLogicProjectile` / `m_pendingLogicFollow`）：

- **`OnTick`**：
  - 若处于待跟随状态 `m_pendingLogicFollow (0x1D0)`：行为尚未初始化完成时仅调用 `BasicMovement.DoUpdateRotation()`；初始化完成后调用 `_DisablePendingFollow`。
  - 若当前为跟随表现弹道：初始化完成后每帧检查 `m_logicProjectile (0x1A8)` 是否有效且 `!isStopped`，逻辑弹道一失效或停止即调用 `Stop()` 同步销毁表现弹道。
  - 若当前为逻辑弹道或独立弹道：调用 `AdvancedMovement.OnTick(dt)` 推进，复位 `m_checkReachInNextTick (0x17A) = false`，再调用 `_SyncGraphicProjectile(false)` 同步表现端位置。
- **`DealReached`**：
  - 跟随表现弹道直接忽略逻辑抵达；
  - 若处于折返段（`isComeBack == true`），调用基类 `BasicMovement.DealReached()` 终结弹道并同步表现端；
  - 正常一跳抵达时：若 `traceTarget != null || _resetToTargetPosWhenReached`，将位置吸附至目标位置，调用 `_SyncGraphicProjectile(true)`，最后调用 `TouchReached()` 而非直接终结——从而通知 `BounceHitBehaviour` 在原弹道实例上切换下一跳目标。

### 2.4 链式闪电、拦截爆破与散射子弹道

| 命中组件 | 核心入口（RVA） | 目标选取与生命周期规则 |
|---|---|---|
| `ChainLightningHitBehaviour` | `DoSelectTargetToHit`（`0xDF2A00`） | 若 `_selectTargetOnce && m_hasSelectedTargets`，不重新搜敌，仅从已缓存的 `m_targetsList` 锁出仍存活的目标装入 `m_cachedTargetsBuffer` 后调用 `_HitTargets`；否则调用 `_FindTargets_DISPOSE`（配合链式选择器处理 `freeJumpValidator` 与增伤校验 `_atkScaleUpValidator`）并置 `m_hasSelectedTargets = true`。结尾若 `_playChainEffectAndAudioAfterSelectTarget` 为真，播放连线特效 `PlayLineEffect` 与链式音效。 |
| `BoomerHitBehaviour` | `DoSelectTargetToHit`（`0xDEC2E0`） | 搜敌列表非空时顺序检查每个目标是否持有 `_adsBuffKey (0xA8)`（主动拦截/反制类 Buff）：一旦命中持有者，仅对该目标调用 `DealHitTarget(target, false)` 并立即 `Stop()` 中止弹道；若全部候选均无该 Buff，则调用 `Reached()` 与 `Stop()` 交由抵达/结束阶段结算。 |
| `ScatteredProjectileHitBehaviour` | `DoSelectTargetToHit`（`0xE1D210`） | 每次调用清零计数 `m_targetHit = 0`；遍历 `_FindTargets_DISPOSE` 候选列表，显式排除原追踪目标（`target != traceTarget`）；在 `m_targetHit < m_maxTargetNum` 限额内递增计数并逐一调用 `EmitScatteredProjectile(target)` 发射子弹道（其子类字段 `m_subAtkScale` 控制子弹道倍率继承）。 |

### 2.5 周期多段、碰撞冷却、动态倍率、激光盒与浮游炮

- **`MultiHitBehaviour.OnTick`（`0xE0CD40`）**：每帧推进 `m_triggerTicker.Tick()`；每到周期调用 `m_triggerTicker.Next()`，随后调用 `Box2dPhysicsUtil.WakeUpRigidBody(m_colliders, _targetOptions, false)` 主动唤醒 Box2D 刚体，强制已停留在碰撞盒内的目标重新触发 `OnTriggerStay2D` 完成周期多段命中。
- **`CoolDownAfterHitBehaviour.OnTriggerStay2D`（`0xE01510`）**：当 `BattleController.hasInstance && m_canHit == true` 时，校验碰撞对象是否匹配 `m_layerMask`（`Layers.BelongToLayerMask`）并提取 `Entity`，随后不直接结算伤害，而是通过 `BattleController.TrigOrQueueFixedPtrEvent(entity, behaviourUniqueId, false, _DoTargetStay)` 排入固定逻辑帧事件队列，配合全局单次冷却 `_coolDown` 控制穿透重复触发间隔。
- **`ScaleableHitBehaviour.OnBeforeHitTarget`（`0xE1CC00`）**：每次命中前以 `FP(1.0)` 为起点，按固定顺序经 `BattleUtil.MergeScale` 累乘四项条件倍率，并写入 `projectile.ApplyAtkScaleToDamageNode`：
  1. `_applyAtkScaleTraceTgt` 开启且 `target == traceTarget` → 合并 `m_atkScaleToTraceTgt`；
  2. `_applyAtkScaleExcludeTraceTgt` 开启且 `target != traceTarget` → 合并 `m_atkScaleExcludeTraceTgt`；
  3. `_applyExtraAtkScale` 开启 → 若 `_updateAppendAtkScaleEachHit` 为真且黑板存在，先实时读取 `_atkScaleKey` 刷新 `m_extraAtkScale`，再合并；
  4. `_applyAtkScaleCheckTargetNum` 开启 → 以 `MathUtil.CompareFP(currentFoundTargetNum, m_checkTargetNum, _compareTargetNumType)` 比对当前检索目标数，满足则合并 `m_atkScaleCheckTargetNum`。
- **`LaserHitBehaviour._UpdateBoxCollider`（`0xE0B2C0`）**：在 `source != null` 前提下刷新激光碰撞盒：
  - 若 `_alsoUpdateStartPosition (0xB0)` 为真，先调用 `projectile.UpdateStartMapPosition(source)`；
  - 启用 `m_collider`，保持宽度 `size.x`（由 `_laserWidth` 设定）不变，重算长度 `size.y`：开启 `_useStartMapPosAsSource (0xA9)` 时取二维地图坐标距离 `|projectile.mapPosition - projectile.startMapPos|`，否则取三维世界坐标距离 `|projectile.bodyTransform.position - source.worldPosition|`；
  - 将碰撞盒偏移设为 `offset = (0, -size.y * 0.5f)`，使盒体沿本地负 Y 轴精确覆盖从弹道前端到发射源的整段光束。
- **`MultiFunnelHitBehaviour.DealHitTarget`（`0xE0BE90`）**：若挂载 `MultiFunnelTrait`（`m_trait`），先调用 `m_trait.SetFunnelAtkScale(traceTarget, projectile)` 根据浮游单元连续锁定递增规则更新倍率并调用 `ApplyAtkScaleToDamageNode`，随后对 `traceTarget` 执行强制命中 `projectile.DealHitTarget(traceTarget, force: true)`。

---

## 3. 弹道轨迹数学与多段变轨

### 3.1 `BasicMovement` 与 `AdvancedMovement`（10 种 `MoveType` 与抵达判定）

**`BasicMovement`** 作为所有弹道运动组件的抽象基类，统一处理起点/终点坐标与挂载点（`MountPoint`）、初始方向解析、抵达坐标吸附、停机保底抵达以及运动时间缩放叠加：

- **7 级互斥初始方向链（`BasicMovement._InitDirectionByStart`，`0x947FF0`）**：按严格 `if / else if` 优先级决定初始飞行方向：
  1. `_useSourceDirection (+0x2A)`：取 `Vector3(SharedConsts.FOUR_WAYS[source.direction], 0)`；若开启 `_useSourceDirectionRandomArcAngleStart (+0x2F)`，读弹道黑板角度键在 `[-angle, +angle]` 内经 `BattleController.randomImp.Range` 随机取角并绕 `(0, 0, -1)` 旋转；否则若开启 `_useSourceDirectionArcAngleWithRatio (+0x31)`，读同一黑板角度键按 `angle * 2 * FP(_sourceDirectionArcAngleRatio) - angle` 映射至 `[-angle, +angle]` 后绕 `(0, 0, -1)` 旋转；
  2. `_awayFromSourceAsDirection (+0x2D)`：取原始三维差向量 `m_originPos - source.mapPositionV3`（不作归一化）；
  3. `_useSourceToTargetRandomArcAngleStart (+0x30)`：以 `Normalize(target.mapPositionV3 - source.mapPositionV3)`（以 `source` 而非 `start` 为起点）为基准，在 `[-angle, +angle]` 内随机取角绕 `(0, 0, -1)` 旋转；
  4. `_useSourceToTargetArcAngleWithRatio (+0x32)`：读取黑板角度（缺省回退 `_sourceToTargetArcAngle (+0x38)`），按 `angle * 2 * FP(_sourceDirectionArcAngleRatio) - angle` 算得 `rotAngle`；若开启 `_adjustSourceToTargetArcAngleBySourceFace (+0x3C)`，在 `(source.faceDirection == UP(0) && source.faceLOrR == LEFT(3)) || (source.faceDirection == DOWN(2) && source.faceLOrR == RIGHT(1))` 时取反 `rotAngle = -rotAngle` 镜像翻转，再绕 `(0, 0, -1)` 旋转 `Normalize(target.mapPositionV3 - source.mapPositionV3)`；
  5. `_useTargetDirection (+0x2B)`：若 `target` 为 `MountPoint` 且 `mp.entity != null` 取 `Vector3(mp.entity.faceVector, 0)`，否则回退 `Vector3(target.faceTo, 0)`；
  6. `_useStartToTarget (+0x2C)`：取 `Normalize(target.mapPositionV3 - start.mapPositionV3)`；
  7. 默认兜底：取 `Vector3(start.faceTo, 0)`。
- **初始化覆写与 Z 轴清零（`BasicMovement.OnInit`，`0x9466C0`）**：先写 `m_originPos = start.mapPositionV3`、执行 `_InitDirectionByStart(start, target)` 并复位 `m_reachedTarget = false`。当 `target != null` 时写 `m_targetPos = target.mapPositionV3`；若同时开启 `_flyToTargetLocationOnly (+0x2E)`，先以三维归一化向量 `dir = Normalize(m_targetPos - m_originPos)` 覆盖初始方向，随后立即写入 `new Vector3(dir.x, dir.y, 0f)` 将 `z` 分量清零且**不对 XY 重新归一化**——起终点存在高低台高度差（`Δz != 0`）时，$|direction| = \sqrt{1 - dir_z^2} < 1$，以 `direction * speed` 推进的水平速率随之缩减。此外，`m_targetMountPoint (+0x70)` 对 `Entity` 自动封装 `MountPoint`，而 `m_startMountPoint (+0x78)` 仅识别 `MountPoint`（直接传入 `Entity` 时记为 `MountPoint.EMPTY`）。
- **抵达坐标吸附优先级链（`BasicMovement.DealReached`，`0x945CB0`）**：受 `!m_reachedTarget (+0x6C)` 幂等守卫，先置 `m_reachedTarget = true` 并尝试清理主特效，再在调用 `Behaviour.Reached()`（触发抵达命中结算）前按以下优先级吸附 `this.position`：
  1. `_forceResetToTargetPosWhenReached (+0x4A) == true`：无条件吸附至 `GetTraceTargetMapPosition()`；
  2. `traceTarget == null`（目标已失效/退场）：开启 `_resetToTargetPosWhenReached (+0x47)` 时吸附至 `GetTraceTargetMapPosition()`；否则若 `m_doHandleWithIBuildableTarget (+0x80)` 为真，吸附至 `OnInit` 快照的 `m_cachedTargetMapPos (+0x84)`；否则维持当前位置；
  3. `traceTarget != null`：开启 `_resetToTracetargetMapPosV3 (+0x48)` 时吸附至三维 `traceTarget.mapPositionV3`；否则 XY 吸附至 `traceTarget.mapPosition`，Z 轴按 `_fixProjectileZWhenReached (+0x4B)` 取 `projectile.mapPositionV3.z`（开启）或 `transform.localPosition.z`（关闭）。
- **停机保底抵达路径（`BasicMovement.OnProjectileStop`，`0x946E00`）**：`BasicMovement..ctor`（`0x948AF0`）默认将 `_rotateToTarget` 与 `_forceReachedWhenTimeup` 均置为 `true`。弹道停机时执行 `if (!projectile.isEliminated && _forceReachedWhenTimeup) DealReached();`，构成独立于 `Projectile._alwaysReachInTheEnd` 的第二条停机保底抵达路径（弹道被拦截消除 `isEliminated == true` 时同样跳过），随后清空 `m_movementModifiers`。
- **运动变速无下限累乘（`BasicMovement.RegisterMoveScale` `0x947040` 与 `_CalculateFinalMoveScale` `0x947D60`）**：`RegisterMoveScale` 先校验 `movementAdjustable`（为 `false` 直接返回 `false`），通过后追加系数至 `m_movementModifiers (+0x90)`（`UnregisterMoveScale` `0x947C80` 按值移除首个匹配项）；`_CalculateFinalMoveScale` 从 `FP.One` 起对全部已注册 `FP` 系数顺序纯累乘（$\text{moveScale} = \prod_i s_i$，无上下限钳制，传入 `0` 或负值会直接使弹道停滞或倒退），经 `GetTimeScale()`（`0x946290`）供 `Projectile._GetProjectileTimeScale()` 消费。

此外，`BasicMovement` 还提供 `GetTraceTargetMapPosition`、`SwitchTraceTarget`（支持中途改道吸引）、`SmoothLerpDirection`、`DoCheckReached` / `DoCheckReachedInternal` 等通用接口。

#### 3.1.1 门控与 10 种运动模式（`AdvancedMovement.OnTick`）

每逻辑帧先执行准入检查：若 `m_reachedTarget == true`，或 `projectile.hasReached && _fixProjectileHasReached`，或启动延迟 `m_delayToStart > 0`（每帧减去 `dt`），则跳过位移推进（仅在 `_rotateToTargetOnDelayToStart` 为真时执行 `DoUpdateRotation` 维持朝向）。通过门控后按 `_moveType (0xB0)` 分流：

| `MoveType` 枚举值 | 位置与方向推进公式 | 动态速度 / 惯性特性 |
|---|---|---|
| `NONE (0)` | 维持当前位置进入提交 | — |
| `TRACE_TARGET_WITH_SPEED (1)` | 实时更新 `m_targetPos` 与指向目标的 `direction`；若 `v * dt >= dist` 直接吸附 `m_targetPos`，否则 `pos + dir * v * dt` | 支持 `_addInertia`（经 `SmoothLerpDirection(..., m_turnSpeed * dt, true)` 限制角速度）、`_useDynamicSpeed` 与 `_onlyReachedInTime`（时间窗内覆写 `m_speed = dist / (T - currentTime)`） |
| `TRACE_TARGET_WITHIN_TIME (2)` | 实时更新 `m_targetPos` 与 `direction`，取实时速率 `v = dist / projectile.remainingTime` 步进 | 不走固定速度上限，随剩余寿命收敛至目标 |
| `TWO_POINTS (3)` / `FIXED_DISTANCE (5)` | 取 `t = Clamp01(projectile.timeRatio)`，在 `m_originPos` 与 `m_targetPos` 间执行三维线性插值 | 由总寿命直接控制进度，支持 `_comeBack` 折返 |
| `FIXED_DIRECTION (4)` | 沿恒定 `direction` 以 `pos + dir * v * dt` 直线飞行 | 支持 `_useDynamicSpeed`（`_UpdateDynamicSpeed`）与 `_comeBack` 折返 |
| `FUNC_ANGLE_AND_TIME (6)` / `FUNC_INIT_SPEED_AND_ACC (7)` / `FUNC_CURVE_AND_X_LENGTH (8)` / `FUNC_TURN_AND_WAVE_TO_TARGET (9)` | 委托给对应 `MovementCalculator.OnTick(dt)` 获取切线方向与新坐标，并以 `‖newPos - oldPos‖ / dt` 反算记录 `m_speed` | 由各参数化计算器控制波浪、加速与分段折线 |

计算完 `nextPos` 后调用虚方法 `_TryCommitPosition(nextPos)`；返回 `true` 时若 `!_skipSmoothLerpDirection (0xEA)` 对方向插值平滑，再执行 `BasicMovement.OnTick` 与 `DoCheckReached`。

#### 3.1.2 抵达判定边界（`AdvancedMovement.DoCheckReachedInternal`）

- 若 `m_hasTarget (0x10C) == false`（如无固定终点的定方向弹道），直接返回 `false`；
- **`FUNC_TURN_AND_WAVE_TO_TARGET (9)` 特例**：先以二维 XY 平面距离 `MathUtil.CheckDistance(m_targetPos.xy, pos.xy, ...)` 判定抵达，命中即触发 `DealReached()` 并返回 `true`；
- **通用分支**：以三维坐标距离 `MathUtil.CheckDistance(m_targetPos, pos, ...)` 判定抵达，命中调用虚方法 `DealReached()`（由内部处理 `_delayAfterReached` 驻留与 `_comeBack` 折返切换）并返回 `true`。

### 3.2 抛物线、环绕、碰壁反弹与地形扫掠截停

- **抛物线轨迹（`ParacurveMovement._CalculateNextPosition`，`0xE515F0`）**：
  - 水平面（XY）按 `m_speed (0xF4)` 匀速直飞目标点，当 `dt * m_speed >= distXY` 时直接吸附至目标 XY 避免水平过冲；
  - 竖直轴（Z）分上升段与下降段（`m_reachedTop`，`0xE8`）：正常抛物线在 `m_velocityN <= 0` 时过顶，反抛物线（`m_inverseParacurve`，`0xF1`）在 `m_velocityN >= 0` 时过顶；高度按 `z' = z - dt * m_velocityN` 步进（下降段单步距离超过 `|m_targetPos.z - z|` 时直接吸附 `m_targetPos.z`）；
  - **动态重力重算**：进入下降段（`m_reachedTop == true`）后每帧由剩余水平距离估算剩余飞行时间 `t_rem = Max(distXY' / m_speed, eps)`，并实时重算重力加速度：
    $$g = \frac{2 \cdot \big((z_{\text{target}} - z') + t_{\text{rem}} \cdot v_n\big)}{t_{\text{rem}}^2}$$
    从而保证在目标移动或存在高台/地面落差时弹道仍准确落点。
- **轨道环绕（`RotateAroundMovement._CalculateProjectileRadiusAndRotate`，`0xE54AE0`）**：
  - 角度每帧累加 `m_progress += aroundSpeed * dt`，达到 `360.0f` 时回绕减 `360.0f`；
  - 当前半径 `m_curRadius (0xD8)` 每逻辑帧以固定步长 **`±0.01f`** 线性逼近目标半径 `m_finalRadius (0xD0)` 并钳制在目标值；
  - 读取 `traceTarget` 所在地块的世界坐标 `worldPos`，按 `(worldPos.x + cos * r, worldPos.y + sin * r, 0)` 直接写入 `transform.position`。
- **边界与实体反弹（`ReboundMovement.OnTick`，`0xE533B0`）**：
  - 继承自 `FarthestPointMovement`；每帧先执行 `AdvancedMovement.OnTick`，仅当弹道跨入新网格（`gridPosition != m_lastPos`）时按以下顺序判定是否触发 `_ChangeDirection()` 折返：
    1. 新格越出地图有效边界（`!Map.CheckGridValid`）；
    2. 新格为高台地形（`Tile.heightType == HIGHLAND (1)`）；
    3. 开启 `_reboundWithCharSourceRoot (0x188)` 且 `source` 为 `Character`：弹道进入发射者所在格且 `source.blockMode == 0`；
    4. 开启 `_reboundWithCharSourceClone (0x189)` 且 `source` 为 `Character`：新格上存在同 `Entity.id` 干员/分身且其 `blockMode == 0`。
  - 未触发折返时更新 `m_lastPos = gridPosition`。
- **条件地形扫掠截停（`ConditionalGridStopMovement._TryCommitPosition`，`0xE385B0`）**：
  - 当 `m_valid (0x19D)` 为真时，将当前位置与候选位置 `nextPos` 投影至飞行基准轴 `m_flightDirection`（原点 `m_anchor`），得到一维进度区间 `[p0, p1]`；
  - 若 `p1 > p0`，从 `p0 + 0.5f` 起以固定步长 **`0.5` 格** 连续调用 `_CheckStopAtProgress`（结合 `_highlandCheckOffset` 与 `_holeCheckOffset` 检查高台或坑洞条件），并补检终点 `p1`；
  - 一旦在进度 `p_stop` 触发截停，保留横向残差将坐标回退至 `p_stop`，经基类 `_TryCommitPosition` 提交截停点后立即调用 `Stop()` 并返回 `false` 阻断后续更新。

### 3.3 `GroupedMovement` 与 `MovementSwitchController` 多段变轨

当单颗弹道需要在飞行途中切换完全不同的运动模式（例如“直线发射 → 曲线追踪 → 附着目标 → 原地盘旋”或“穿刺搜敌 → 滑行擦身”），客户端通过 **`GroupedMovement` + `MovementSwitchController`** 的主从组合框架实现多段异构运动编排。

#### 3.3.1 `GroupedMovement` 帧步进与切段方向继承

`GroupedMovement`（`TypeDefIndex: 12984`，继承 `BasicMovement`）在内部持有顺序排列的子运动列表 `_movements: List<BasicMovement>`（`0xB0`）与唯一外置控制器 `_controller: MovementSwitchController`（`0xB8`）。单颗弹道仅需挂载一个 `GroupedMovement` 作为主运动组件，每帧的调度与切段遵循精确的时序约定：

1. **控制器优先的帧步进（`GroupedMovement.OnTick`，`0xE3E330`）**：
   - 覆写入口**跳过 `base.OnTick`**，避免基类重复更新位置。
   - 第一步先调用 `_controller.OnTick(deltaTime)`（Slot 6）完成切段状态判定与索引切换；
   - 第二步再读取 `curMovement`（即 `_movements[m_curMovementIndex]`）并调用 `curMovement.OnTick(deltaTime)`（Slot 5）。
   - 该顺序确保控制器在任意逻辑帧触发的变轨**当帧立即生效**，新段 `BasicMovement` 会从同一帧开始接管位移步进。
2. **统一索引切换与方向向量继承（`MovementSwitchController.SwitchMovementIndex`，`0xE45B70`）**：
   - 方法签名为 `protected void SwitchMovementIndex(int targetIndex, bool inheritDirection = false)`：
     - 当 `inheritDirection == true` 时：先读取旧段 `m_groupedMovement.curBasicMovement.direction` 并缓存至 `m_cacheDirection`（`0x34..0x3C`），再更新 `m_curMovementIndex = targetIndex`（`0x30`），随后对新段调用 `newMov.SetMovementDirectionByMovementController(m_cacheDirection)`（`0x947700`）注入飞行方向。
     - 当 `inheritDirection == false` 时：仅改写 `m_curMovementIndex = targetIndex`，不读写 `m_cacheDirection`。
   - **统一切换收尾**：无论是否继承方向，最后均读取新段 `curBasicMovement` 并调用虚方法 `OnMovementSwitched()`（`BasicMovement` Slot 27，`0x946D00`）。`AdvancedMovement` 重写该方法（`0xE187F0`），在新段切入时重新初始化轨迹状态并应用已注入的方向向量。

#### 3.3.2 四类 `MovementSwitchController` 状态机详解

客户端在 `Torappu.Battle.Projectiles` 中实现了 4 类具体控制器子类，分别覆盖定时/近距抢切、四态追踪附着悬停、抵达短路多态切换以及地块选择器主备回切四类场景：

| 控制器子类 | 状态枚举与核心字段 | 切段触发机制 | 方向继承与收尾特征 |
|---|---|---|---|
| `MovementSwitchControllerBasedOnTime` | `m_timeSlots`、`m_timer`、`m_hasSwitchToFinalMovement` | 近目标距离抢切末段，或按时间片顺序递进 | 依 `_inheritDirectionWhenSwitch` 配置；近距抢切当帧跳过计时器 |
| `MovementSwitchControllerForWhitw2` | `MovementType` 4 态（`0..3`）、`_traceTargetBuff`、`_randomOffsetMin/Max` | 定时切追踪 → 抵达附着 → 失靶瞬移重选或悬停 | 附着期隐藏 `mainEffect`；悬停切回追踪时重置悬停与运动速度 |
| `MovementSwitchControllerOblvns` | `MoveState` 4 态（`0..3`）、`m_tickTimer`、`moveStateActions` | `NONE` 冻结；`hasReached` 短路或定时分派回调 | OR 短路优先响应抵达；由状态委托字典分派追踪、直行与滑行 |
| `MovementSwitchControllerAglna2` | `MoveState` 4 态（`0..3`）、`m_currentMovementTargetTile` | 周期刷新选择器地块，失格切备用/回退，复格回切主态 | 目标更新全量传入 `inheritDirection = true`；切态可联动动画 |

1. **`MovementSwitchControllerBasedOnTime`（`0xE437E0`）**：按“近距离抢切优先、时间片顺序递进在后”的两阶段管线执行：
   - **阶段一：近目标距离抢切末段**：仅当 `_switchWhenNearTarget == true`（`0x50`）且 `!m_hasSwitchToFinalMovement`（`0x70`）时检查。读取当前段 `curMov = m_groupedMovement.curBasicMovement`（非空时）并通过 `curMov.GetTraceTargetMapPosition()`（Slot 24）取得目标位置，调用 `MathUtil.CheckDistance(targetPos, projectile.mapPositionV3, _nearTargetDistance)`。若距离满足阈值，立刻置 `m_hasSwitchToFinalMovement = true`，调用 `_UpdateMovementInternal(m_groupedMovement.maxMovementIndex, _inheritDirectionWhenSwitch)` 直接跳切至末段索引，并**立即返回（跳过本帧阶段二计时器更新）**。
   - **阶段二：时间片递进推进**：当未触发抢切且 `m_timer.isValid`（`0x68`）时，推进 `m_timer.Update(deltaTime)`；一旦 `m_timer.isReady` 为真，调用 `_UpdateMovementInternal(m_curMovementIndex + 1, _inheritDirectionWhenSwitch)` 顺次切换至下一段，由内部 `_UpdateMovementTimer`（`0xE43F10`）装填后续时间片或在末段使计时器失效。
2. **`MovementSwitchControllerForWhitw2`（`0xE44890`）**：同时实现 `IBuffSource`，驱动 `MovementType` 四态闭环（`INIT_STRAIGHT_LINE = 0`、`TRACE_TARGET_CURVE = 1`、`ATTACH_TARGET = 2`、`HOVERING_IN_PLACE = 3`）：
   - **`INIT_STRAIGHT_LINE (0)`**：推进 `m_timer` 至 `isReady` 后调用 `UpdateTarget()`（`0xE44E10`）。选敌成功则切至 `TRACE_TARGET_CURVE (1)`，调用 `m_groupedMovement.SwitchTraceTarget(m_curTargetLocation)` 并通过 `_AddTraceTargetBuff()`（`0xE45290`）向目标附加追踪 Buff；选敌失败则直接切至 `HOVERING_IN_PLACE (3)`。
   - **`TRACE_TARGET_CURVE (1)`**：若 `m_projectile.hasReached` 为真，切至 `ATTACH_TARGET (2)`；否则执行 `_CheckProjectileMissTarget()` 检测目标有效性。一旦丢失目标，若 `m_curTarget != null && m_curTarget.alive`，移除目标身上的 `_traceTargetBuff.buffKey`（读取的是 `_traceTargetBuff` `0xC0` 的 `buffKey` `0x18`，而非 `_traceTargetBuffManagerBuffKey`），随后切至 `HOVERING_IN_PLACE (3)`。
   - **`ATTACH_TARGET (2)`**：每帧计算 `missed = _CheckProjectileMissTarget()`，并立即执行 `SetGameObjectActive(m_projectile.mainEffect, missed)`——**附着期间隐藏弹道主特效 `mainEffect`，仅在目标失效（`missed == true`）瞬间重新激活**。目标未失效时直接返回维持附着；目标失效瞬间依次执行：（a）在 `projectile.worldPosition` 播放音效与触发事件 `PlayAudioAtPos("ON_CUSTOM_TRIGGER", "wolf_appear", worldPos, null)`；（b）通过 `BattleController.randomImp.Range` 在 `[_randomOffsetMin, _randomOffsetMax]`（`0xD0` / `0xDC`）内生成 XY 随机偏移（Z 轴为 `0`）写入 `m_randomOffsetAfterAttach`（`0x110`），将弹道瞬移至 `projectile.mapPositionV3 + m_randomOffsetAfterAttach`；（c）调用 `UpdateTarget()`，重选到新目标则切回 `TRACE_TARGET_CURVE (1)` 并重置运动状态，否则切入 `HOVERING_IN_PLACE (3)`。
   - **`HOVERING_IN_PLACE (3)`**：每帧尝试 `UpdateTarget()`，失败则维持盘旋。重选到新目标时执行完整的跨段复位流程：（a）若当前运动段为 `HoveringInPlaceMovement`，调用其 `SetInitState()`（内联将 `m_inited` `0x10C` 置 `false`），确保下次重新进入盘旋时能完整重跑半圆切入阶段；（b）切至 `TRACE_TARGET_CURVE (1)`，执行 `SwitchTraceTarget(m_curTargetLocation)` 与 `_AddTraceTargetBuff()`；（c）若切入的新段为 `AdvancedMovement`，依次调用 `SetUnReached()` 与 `ResetMoveSpeed()`，清除上一轮追踪遗留的抵达标记与残余速度。
3. **`MovementSwitchControllerOblvns`（`0xE49560`）**：维护 `MoveState` 四态（`NONE = 0`、`TRACING = 1`、`STRAIGHT_MOVE_AND_SELECT = 2`、`SLIDE_AND_HIT_PASSBY = 3`）与状态动作分派表 `moveStateActions`（`EnumIntDictionary<MoveState, Action>`）：
   - **`MoveState.NONE` 冻结守卫**：`OnTick` 入口检查 `if (m_moveState == MoveState.NONE) return;`。处于 `NONE` 时既不累加耗时，也不推进定时器。
   - **抵达抢先短路与周期触发**：非冻结状态下先累加 `m_passedTime += deltaTime`（`0x98`），随后以 **OR 短路逻辑** 判定是否执行当前状态动作：若 `projectile != null && projectile.hasReached`，**立即抢先短路并绕过 `m_tickTimer`**；否则推进 `m_tickTimer.Update(deltaTime)`（`PrecisePeriodicTimer`），仅在返回 `true` 时调用 `m_tickTimer.Next()` 并触发动作。
   - **委托查表分派**：满足任一条件后，按 `m_moveState` 从 `moveStateActions` 取出对应委托执行，分别路由至追踪切轨（`_TryTraceAndSwitchToMove`）、直行搜敌维持（`_KeepMoveIfTargetValid`）及滑行擦身延迟停机（`_HitPassByByTimerAndStopAfterDelay`）。
4. **`MovementSwitchControllerAglna2`（`0xE42F90`）**：面向基于地块选择器的多目标弹道，定义 `MoveState` 四态（`PRIMARY_SELECTOR_TILE = 0`、`FALLBACK_OWNER_ROOT_TILE = 1`、`ALTERNATE_SELECTOR_TILE = 2`、`STOP = 3`），在 `_UpdateMovementTarget(Entity owner)` 中维护三个运动态间的动态切换，且**全部分支均传入 `inheritDirection = true`**：
   - 调用 `_TryFindSelectorTiles(owner, out selectorTiles)` 查询选择器目标格；若返回 `false`（无合法地块），立即调用 `_SwitchToFallback(owner, true)` 回退至宿主根地块（`FALLBACK_OWNER_ROOT_TILE`）或进入停止态。
   - 若返回 `true`，检查当前目标格 `m_currentMovementTargetTile`（`0x88`）是否仍位于 `selectorTiles` 内：
     - **原目标格失效（不在集合内）**：取 `firstTile = _GetFirstTile(selectorTiles)`；非空则切至 `ALTERNATE_SELECTOR_TILE (2)` 并锁定 `firstTile`，为空则回退至 `_SwitchToFallback(owner, true)`。
     - **原目标格重新有效或持续有效（仍在集合内）**：若当前处于 `FALLBACK_OWNER_ROOT_TILE (1)` 或 `ALTERNATE_SELECTOR_TILE (2)`，立即切回 `PRIMARY_SELECTOR_TILE (0)` 并沿用 `m_currentMovementTargetTile`；若已处于 `PRIMARY_SELECTOR_TILE (0)` 或 `STOP (3)`，则保持原态不变。
   - 切态流程（`_SwitchToState` `0xE423E0`）同时支持联动 `_TryPlaySwitchAnimation`（`0xE42920`）播放切换动画并向黑板写入目标坐标键。

#### 3.3.3 自切换类 `Movement` 与 `GroupedMovement` 的架构边界

客户端中将“单组件自切换”与“组合控制器变轨”划分如下：

- **自切换类 `BasicMovement` / `AdvancedMovement` 子类**：当各阶段共享同一套轨迹数学与状态变量时，运动组件本身内置小型状态机即可完成切换，无需外置控制器。典型实现包括半圆切入转原地盘旋的 `HoveringInPlaceMovement`（`SEMICIRCLE` → `CIRCLE`）、三段前冲折返的 `NarantS2Movement`（`NORMAL` → `AHEAD` → `COMEBACK`）、俯仰弧线折返的 `NarantS3Movement`、抛物线落地滞留再跳转的 `BrigidS2ParacurveMovement`、召唤物中继接力的 `TokenRelayAdvancedMovement`，以及 `AdvancedMovement` 通过 `MoveType (6..9)` 内嵌调用的 5 类参数化轨迹计算器（`FuncTimeBasedMovementCalculator` 家族、`FuncInitSpeedAndAccCalculator`、`FuncCurveAndXLengthMovementCalculator`、`FuncTurnAndWaveToTargetMovementCalculator`）。
- **`GroupedMovement` + `MovementSwitchController`**：当单颗弹道需要组合多种异构 `BasicMovement`（例如把直线运动、追踪曲线、附着与 `HoveringInPlaceMovement` 拼装为独立子段），或需要引入外部 Buff 生命周期、选择器周期重选、近距抢切与跨段方向继承时，使用 `GroupedMovement` 进行统一编排。

---

## 4. 连线拉扯与弹道拦截光环

### 4.1 连线家族（`LinkProjectile`）与通用拉扯（`PullHitTargetBehaviour`）

`HarpoonProjectile.DoLink`（`0x94DE00`）、`NetCatcherProjectile.DoLink`（`0x9598D0`）、`LaserProjectile.DoLink`（`0x94E7E0`）、`LassoProjectile.DoLink`（`0x94EBB0`）与 `PullHitTargetBehaviour._DoLink`（`0xE13510`）均作为协程工厂方法，分别实例化状态机 `<DoLink>d__19`、`<DoLink>d__29`、`<DoLink>d__3` 与 `<_DoLink>d__8`，绑定发起弹道/行为与命中目标后逐帧驱动连线效果。各类关键机制区别如下：

| 类型 | 归属继承树 | 关键配置字段与机制特征 |
|---|---|---|
| `HarpoonProjectile` | `LinkProjectile` | 单段鱼叉拉扯；支持 `_pullForceLevel`、`_pullSourceOffset`、`_stopAfterPulledBack`、`_ignoreTargetMess`（无视质量）、`_notInfluencedByBlock`（不受阻挡影响）、`_pullToPosInBB`（拉向黑板坐标）与 `_stopWhenCollideWithHighLand`（经 `_StopCollideHighLand` 在撞击高台时停拉） |
| `NetCatcherProjectile` | `LinkProjectile` | 两段式捕网拉扯；持有独立的一段/二段时长与终点（`_firstPartTime` / `_secondPartTime`、`m_firstPullBackDestination` / `m_secondPullBackDestination`）、二段随机偏移 `_maxRandomOffset` 与允许输入目标死亡开关 `_allowInputTargetDead`，经 `DoLink` → `StartSecondPartProjectile` → `DoLink_SecondPart` 接力完成两段 `_DoPull` |
| `LaserProjectile` | `LinkProjectile` | 持续光束连线；支持 `_unlimitedAlreadyHit`（覆写 `CheckTargetAlreadyHitAndUpdate` 突破单次已命中限制）、`_ignoreTargetDead`（目标阵亡后仍可维持连线）与 `_hitIgnoreAttached` |
| `LassoProjectile` | `LinkProjectile` | 地面限定套索；`_ValidForLassoProjectile`（`0x94F040`）在 `DoLink` 牵引前显式校验目标未持有 `AbnormalFlag.OUT_OF_GROUND (28)`（即 `!GetAbnormalFlag(28)`；该标志位专用于套索判定无效，而非表示“不占据地面格”，详见 [异常状态与抵抗免疫](../status/abnormal-states.md)）；支持 `_keepWhenRallyPointLikeSwitch` 在集结点式切换时维持链接 |
| `PullHitTargetBehaviour` | `Projectile.Behaviour` | 可挂载于任意 `Projectile` 的轻量拉扯组件；通过 `_pullSourceOffset`、`_pullDuration` 与 `m_pullForceLevel` 在 `OnHitTarget` 时启动 `_DoLink` 协程 |

### 4.2 弹道消除开关与拦截光环（`ProjectileAuraAbility`）

- **可消除与可变速状态解析（`Projectile._InitOuterAdjustableSettings`，`0x9719F0`）**：
  - **`movementAdjustable (+0x17C)` 计算**：存在前置硬门槛 **`m_movement (+0xF8) != null && m_movement.movementAdjustable == true`**；不满足该条件时直接强置 `movementAdjustable = false`（即使 `_movementAdjustableStatus (+0x88) == YES (1)` 亦无效）。满足前置门槛后按 `_movementAdjustableStatus` 分流：`AUTOMATIC (0)` 检查 **`!string.IsNullOrEmpty(_mainEffect /* +0x58 */)`**（无主特效的纯逻辑弹道自动不可被外部变速），`YES (1)` 恒真，`NO (2)` 恒假。
  - **`eliminatable (+0x17D)` 计算**：按 `_eliminatableStatus (+0x84)` 分流：`AUTOMATIC (0)` 继承上述 `movementAdjustable` 结果；`YES (1)` 独立置为 `true`（不受 `m_movement.movementAdjustable` 前置门槛限制）；`NO (2)` 恒假。
- **销毁执行（`Projectile.TryEliminate`）**：校验 `eliminatable && !m_isStopped && !m_isEliminated`，置真 `m_isEliminated`、触发 `Projectile.Event.ON_PROJECTILE_ELIMINATE (4)` 并立即停止弹道。
- **光环拦截驱动（`ProjectileAuraAbility`）**：挂载于单位身上，通过 `_CheckProjectilesInAura` / `_DoProjectileEnter` 检测进入光环范围的敌方/特定弹道，下辖 `5` 类行为组件：
  - `AddBuffViaProjectileAuraBehaviour`（通过弹道光环附加 Buff）；
  - `ProjectileMoveScaleBehaviour`（弹道运动时间缩放/减速）；
  - `ElimateProjectileByExitRangeTime`（离开范围延时销毁）；
  - **持续吸附篡改（`AttractProjectileTraceTargetToOwner.OnTick`，`0x1081220`）**：
    - 仅在开启 `_keepAttract (0x20)` 时每帧运行；遍历 `m_attractedProjectiles (0x28)` 集合，将 `ObjectPtr<Projectile>` 失效、引用为空或已非活跃的弹道收集至对象池临时列表待清理；
    - 对每个活跃且挂载 `BasicMovement` 的弹道，持续调用 `projectile.SetTraceTarget(owner)` 与 `movement.SwitchTraceTarget(owner)` 将其追踪目标强行改写为光环持有者；若同时开启 `_changePosDirectly (0x21)`，则直接调用 `projectile.SetPositionV3(owner.mapPositionV3)` 将弹道瞬移至光环持有者坐标；
    - 循环结束后批量从 `m_attractedProjectiles` 剔除失效弹道并归还临时列表。
  - **概率消除与拦截反馈（`ProjectileProbElimateBehaviour._DoElimateProjectile`，`0x109F5C0`）**：
    - 概率 `m_prob` 掷骰通过后调用此方法：先读取弹道当前世界坐标 `transform.position`，再调用 `projectile.TryEliminate()`；
    - **仅当 `TryEliminate()` 返回 `true`**（部分免疫消除的特殊弹道会拒绝销毁）时，才在原弹道世界坐标处播放 `_audioSignalWhenEliminate (0x30)` 音效（`BattleController.PlayAudioAtPos`）并生成缩放为 `1.0f` 的 `_effectOnEliminatePos (0x28)` 消除特效（`BattleController.CreateEffectAtWorldPos`）。

---

## 5. 数据结构、枚举与参考源码索引

### 5.1 `Torappu.Battle.Projectile` 字段偏移（`L430004`）

| 偏移 | 类型 | 字段名 | 语义说明 |
|---|---|---|---|
| `0x38` | `float` | `_randomDelayToBorn` | 出生随机延迟上限 |
| `0x50` | `float` | `_keepAlreadyHitTime` | 重复命中冷却基准 |
| `0x58` | `string` | `_mainEffect` | 弹道主特效资源键（`AUTOMATIC` 可变速判定依据） |
| `0x68` | `Projectile.ActionController` | `_actionController` | 事件动作与 Buff 控制器 |
| `0x80` | `bool` | `_fireProjectileReachedEvent` | 抵达时向发起者派发 `ON_PROJECTILE_REACHED (41)` |
| `0x84` | `Projectile.OuterAdjustable` | `_eliminatableStatus` | 是否可被外部拦截销毁 |
| `0x88` | `Projectile.OuterAdjustable` | `_movementAdjustableStatus` | 是否可被外部改速/吸引 |
| `0x94` | `bool` | `_containsChildrenBehaviours` | 是否收集子节点 Behaviour |
| `0x95` | `bool` | `_canHitSameTargetMultipleTimes` | 是否允许重复命中同一目标 |
| `0xA0` | `FP` | `m_lifeTime` | 弹道最大生存时间 |
| `0xA8` | `int` | `m_maxHitNum` | 最大命中目标数 |
| `0xAC` | `bool` | `m_isStopped` | 是否已停止 |
| `0xAD` | `bool` | `m_isEliminated` | 是否已被拦截销毁 |
| `0xAE` | `bool` | `m_hasReached` | 是否已抵达目标 |
| `0xAF` | `bool` | `m_hasHitTraceTarget` | 是否已命中追踪目标 |
| `0xB0` | `int` | `m_currentHitNum` | 当前已命中次数 |
| `0xB8` | `FP` | `m_keepAlreadyHitTime` | 运行时单目标重复命中冷却时长（`< 0` 为永久） |
| `0xF8` | `BasicMovement` | `m_movement` | 运动组件 |
| `0x100` | `ObjectPtr<Entity>` | `m_source` | 发起实体 |
| `0x120` | `ObjectPtr<Entity>` | `m_traceTarget` | 追踪目标实体 |
| `0x130` | `Nullable<Vector2>` | `m_traceTargetMapPos` | 追踪目标地图坐标快照 |
| `0x140` | `ObjectPtr<Ability>` | `m_ability` | 所属能力 |
| `0x160` | `Dictionary<ObjectPtr<Entity>, FP>` | `m_targetsAlreadyHit` | 已命中目标冷却表 |
| `0x170` | `FP` | `<currentTime>k__BackingField` | 已存活时间 |
| `0x17C` | `bool` | `<movementAdjustable>k__BackingField` | 运动是否可被外部调节 |
| `0x17D` | `bool` | `<eliminatable>k__BackingField` | 是否可被拦截消除 |
| `0x198` | `bool` | `<damageMissFlag>k__BackingField` | 本次弹道命中率 Miss 标记 |

### 5.2 核心枚举定义

- **`Projectile.Event`（`L429599`）**：`ON_HIT_OBJECT = 0, ON_REACHED_TARGET = 1, ON_HIT_TILE = 2, ON_PROJECTILE_STOP = 3, ON_PROJECTILE_ELIMINATE = 4, ON_PROJECTILE_BORN = 5, ON_PROJECTILE_TRIGGER = 6`
- **`Projectile.Type` / `ProjectileType` / `OuterAdjustable`（`L429614` / `L429624` / `L429633`）**：
  - `Type`: `NORMAL = 0, ONLY_LOGIC = 1, ONLY_GRAPHIC = 2`
  - `ProjectileType`: `DEFAULT = 0, ALCHEMY_UNIT = 1`
  - `OuterAdjustable`: `AUTOMATIC = 0, YES = 1, NO = 2`

### 5.3 参考源码索引

> 所有行号与 RVA 均取自 Client `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1.1 | `Projectile::OnAllocate` (`0x96E030`)<br>`Projectile::Init` (`0x96D7F0` / `0x96C9F0` / `0x96CFD0`)<br>`Projectile::_InitInline` (`0x971420`)<br>`Projectile::_ResolveRandomDelayToBornMax` (`0x971C50`)<br>`Projectile::_DelayToBorn` (`0x971080`)<br>`Projectile::OnProjectileBorn` (`0x96E9A0`)<br>`Projectile::_CreateMainEffect` (`0x970E10`)<br>`Projectile::AttachGraphicProjectile` (`0x96B650`)<br>`BattleController::CreateProjectile` (`0x658580`)<br>`BattleController::_ShouldUseSkinLogicalMuzzle` (`0x6751B0`)<br>`Projectile::OnTick` (`0x96F170`)<br>`Projectile::UpdateAlreadyHit` (`0x970940`)<br>`Projectile::CheckTargetAlreadyHit` (`0x96B890`) | 对象池分配<br>三套初始化重载<br>字段与黑板内联初始化<br>解析随机出生延迟上限<br>延迟出生协程<br>出生回调触发事件<br>创建弹道主特效<br>逻辑弹道绑定表现弹道<br>皮肤假弹道双分流创建<br>皮肤逻辑枪口起飞点判定（`SkinBattleLogicConfig` 与 `MUZZLE` 校验）<br>时间缩放推进、Behaviour 驱动与结束判定<br>基于未缩放 `fixedPlayTime` 写入重复命中过期时间戳或 `-1` 哨兵<br>以 `expireTime > fixedPlayTime` 严格大于判定重复命中冷却 |
| §2.1 | `HitBehaviour::OnProjectileReached` (`0xE08C20`)<br>`HitBehaviour::OnTriggerEnter2D` (`0xE09560`)<br>`SelectorHitBehaviour::OnTick` (`0xE1F950`)<br>`SelectorHitBehaviour::OnProjectileReached` (`0xE1F7C0`)<br>`SelectorHitBehaviour::DoSelectTargetToHit` (`0xE1ED90`)<br>`AuraHitBehaviour::OnTick` (`0xDE99F0`)<br>`AuraHitBehaviour::OnTriggerEnter2D` (`0xDE9BF0`)<br>`AuraHitBehaviour::_DoTargetEnter` (`0xDEA820`)<br>`Projectile::DealHitTarget` (`0x96BF80`)<br>`Projectile::OnHitTarget` (`0x96E5B0`)<br>`Projectile::OnProjectileReached` (`0x96ECB0`)<br>`Projectile::OnProjectileStop` (`0x96EDD0`)<br>`Projectile.ActionController::OnHitTarget` (`0x9624B0`)<br>`Projectile.ActionController::OnProjectileStop` (`0x9626A0`)<br>`Projectile.ActionController::_RunActions` (`0x963D70`) | 到达时单目标结算<br>物理触发器入队优先级 `1000` 固定帧事件<br>周期定时器溅射更新<br>到达时选择器结算<br>调用内置 `TargetSelector` 批量命中<br>光环目标重校验<br>光环碰撞进入<br>进入光环附加 `_buffs`<br>命中查重、计数与停止判断<br>精确命中顺序：`UpdateAlreadyHit` → `Behaviour` → `source.OnProjectileHitTarget` → `_actionController.OnHitTarget`<br>抵达回调（`ON_PROJECTILE_REACHED (41)` 派发早于 `!m_hasReached` 守卫）<br>停止回调（`m_isEliminated` 跳过保底命中/抵达但仍执行动作与行为停止）<br>命中动作与 Buff 节点触发<br>弹道停止动作触发<br>执行动作树节点 |
| §2.2 | `AbstractBasicAttack::OnCastStart` (`0xF6E900`)<br>`Entity::_VerifyAbilityDamageMiss` (`0x744800`)<br>`Projectile.ActionController::_AttachBuffs` (`0x9630E0`)<br>`Projectile.ActionController::_AttachExtraBuffWhenStopHit` (`0x9638E0`)<br>`Projectile.ActionController::_AttachExtraBuffWhenReached` (`0x963660`)<br>`Projectile.ActionController::_AttachExtraBuffWhenStop` (`0x963B60`)<br>`Projectile.ActionController::OnHitTargetLeft` (`0x9623C0`)<br>`Projectile.ActionController::InitFromProjectile` (`0x962050`)<br>`Projectile.ActionController::RegisterBuffs` (`0x962C60`)<br>`Nodes.ApplyDamage::PreprocessForProjectile` (`0x11548A0`)<br>`Nodes.ApplyDamage::CreateDamageModifier` (`0x1154220`)<br>`Nodes.ApplyCacheAtkDamageFromProjectile` (`0x1153C80`)<br>`Projectile::RegisterActions` (`0x96F740`)<br>`Projectile::ApplyAtkScaleToDamageNode` (`0x96B0A0`)<br>`AbstractBasicAttack::ApplyAtkScale` (`0xF6DD10`)<br>`AbstractBasicAttack::ApplyElementDamageScale` (`0xF6DE60`)<br>`AbstractBasicAttack::ReplaceDamageNode` (`0xF6EBE0`)<br>`Nodes.ApplyDamage::DeliverPreprocessPara` (`0x1154520`)<br>`Nodes.ApplyElementDamage::DeliverPreprocessPara` (`0x116B660`)<br>`ProjectileToTileAbility::ApplyAtkScale` (`0xFA9AA0`)<br>`ProjectileToTileAbility::ApplyElementDamageScale` (`0xFA9BE0`) | 起手掷骰写入 `damageMissFlag`<br>消费 `Projectile.damageMissFlag` 并按 `CancelReason.HIT_FAILED (6)` 取消伤害<br>停机早退门控、读取 `damageMissFlag` 过滤 `isDamageMissable` 常规 Buff 并传 `sourceProjectile` 记入 `m_attachedBuffsForTargetMap`<br>停机命中附加 `_extraBuffsInTheEnd`（忽略 `damageMissFlag`、`sourceProjectile = null`、未校验 `ONLY_GRAPHIC` 与 `alive`）<br>抵达附加 `_extraBuffsInTheEnd`（忽略 `damageMissFlag`、`sourceProjectile = null`、未校验 `ONLY_GRAPHIC` 与 `alive`）<br>停机兜底附加 `_extraBuffsInTheEnd`（校验 `ONLY_GRAPHIC` 与 `traceTarget.alive`，忽略 `damageMissFlag` 且 `sourceProjectile = null`）<br>目标离开时按 `_detachBuffsWhenTargetLeave` 清理 `m_attachedBuffsForTargetMap`（不清理额外 Buff 表）<br>派生弹道浅拷贝母弹道 `m_buffsToAttach` 引用（别名共享缺陷）<br>`additive: false` 时就地 `Clear()` 现有 `m_buffsToAttach` 后再追加<br>发射时刻快照 `m_cachedAtk`<br>发射者在场读实时 `source.atk`，退场才读快照<br>显式使用缓存攻击力结算伤害<br>动作节点注册与可选 `PreprocessForProjectile` 攻击力快照<br>动态修改伤害节点倍率（含三处还原/元素倍率/快照丢失缺陷）<br>重设攻击倍率，`createNewNode: true` 且 `_deliveryParaWhenReplaceActionNode` 开启时调用 `DeliverPreprocessPara` 继承快照<br>重设元素损伤倍率，`createNewNode: true` 且 `_deliveryParaWhenReplaceActionNode` 开启时调用 `DeliverPreprocessPara` 继承快照<br>切换主伤害类型重建节点，不检查 `_deliveryParaWhenReplaceActionNode`<br>将旧 `ApplyDamage` 节点的 `m_cachedAtk` 等预处理参数继承至新节点<br>将旧 `ApplyElementDamage` 节点的预处理参数继承至新节点<br>地块弹道重设攻击倍率，`createNewNode: true` 时不执行 `DeliverPreprocessPara` 继承<br>地块弹道重设元素损伤倍率，`createNewNode: true` 时不执行 `DeliverPreprocessPara` 继承 |
| §2.3 | `BounceProjectile::CheckTargetAlreadyHitAndUpdate` (`0x94BF40`)<br>`BounceHitBehaviour::DoSelectTargetToHit` (`0xDEC6D0`)<br>`BounceHitBehaviour::_ApplyAtkScale` (`0xDEDF70`)<br>`BouncedAdvancedMovement::DealReached` (`0xE34E00`)<br>`BouncedAdvancedMovement::OnTick` (`0xE35A40`) | 弹跳弹道覆写重复命中冷却<br>弹射锚点、去重与 `_fixAllowRepetitionIfNoTarget` 门槛、按命中次数升序与结束判定<br>逐跳倍率累乘 `MergeScaleMultipleTimes`、仅生效一次与黑板写回/覆写<br>折返终结与普通跳 `TouchReached` 续跳切换<br>逻辑/表现弹道分离同步与逻辑失效联动销毁 |
| §2.4–2.5 | `ChainLightningHitBehaviour::DoSelectTargetToHit` (`0xDF2A00`)<br>`BoomerHitBehaviour::DoSelectTargetToHit` (`0xDEC2E0`)<br>`ScatteredProjectileHitBehaviour::DoSelectTargetToHit` (`0xE1D210`)<br>`MultiHitBehaviour::OnTick` (`0xE0CD40`)<br>`CoolDownAfterHitBehaviour::OnTriggerStay2D` (`0xE01510`)<br>`ScaleableHitBehaviour::OnBeforeHitTarget` (`0xE1CC00`)<br>`LaserHitBehaviour::_UpdateBoxCollider` (`0xE0B2C0`)<br>`MultiFunnelHitBehaviour::DealHitTarget` (`0xE0BE90`) | `_selectTargetOnce` 缓存重锁存活目标、链式特效与音效触发<br>命中 `_adsBuffKey` 持有者立即单点结算并中止，否则转 `Reached+Stop`<br>排除 `traceTarget` 后在 `m_maxTargetNum` 限额内扇出子弹道<br>`PeriodicTicker` 到期调用 `WakeUpRigidBody` 重触 `OnTriggerStay2D`<br>单次冷却门控与 `TrigOrQueueFixedPtrEvent` 固定帧事件入队<br>追踪目标、非追踪目标、实时黑板与目标数四项倍率按序合并<br>激光盒长度动态重算与 `(0, -length * 0.5f)` 中心回溯偏移<br>浮游特性 `SetFunnelAtkScale` 刷新倍率与强制命中结算 |
| §3.1–3.2 | `BasicMovement::.ctor` (`0x948AF0`)<br>`BasicMovement::Init` (`0x946460`)<br>`BasicMovement::OnInit` (`0x9466C0`)<br>`BasicMovement::_InitDirectionByStart` (`0x947FF0`)<br>`BasicMovement::OnTick` (`0x946F00`)<br>`BasicMovement::DealReached` (`0x945CB0`)<br>`BasicMovement::OnProjectileStop` (`0x946E00`)<br>`BasicMovement::RegisterMoveScale` (`0x947040`)<br>`BasicMovement::UnregisterMoveScale` (`0x947C80`)<br>`BasicMovement::_CalculateFinalMoveScale` (`0x947D60`)<br>`BasicMovement::GetTimeScale` (`0x946290`)<br>`BasicMovement::GetTraceTargetMapPosition` (`0x946320`)<br>`BasicMovement::SwitchTraceTarget` (`0x947A10`)<br>`BasicMovement::SmoothLerpDirection` (`0x9477D0`)<br>`BasicMovement::DoCheckReached` (`0x946160`)<br>`BasicMovement::DoCheckReachedInternal` (`0x945EE0`)<br>`AdvancedMovement::OnTick` (`0xE188F0`)<br>`AdvancedMovement::DoCheckReachedInternal` (`0xE17770`)<br>`ParacurveMovement::_CalculateNextPosition` (`0xE515F0`)<br>`RotateAroundMovement::_CalculateProjectileRadiusAndRotate` (`0xE54AE0`)<br>`ReboundMovement::OnTick` (`0xE533B0`)<br>`ConditionalGridStopMovement::_TryCommitPosition` (`0xE385B0`) | 默认初始化 `_rotateToTarget = true` 与 `_forceReachedWhenTimeup = true`<br>运动组件初始化<br>`_flyToTargetLocationOnly` 覆盖初始方向后清零 `z` 且不重归一化 XY，起止 `MountPoint` 封装不对称<br>7 级互斥初始方向优先级链与弧角旋转/朝向镜像规则<br>运动每帧推进<br>抵达结算前多分支坐标吸附优先级链（含 `m_cachedTargetMapPos` 与 Z 轴选项）<br>第二条停机保底抵达路径（`!isEliminated && _forceReachedWhenTimeup` → `DealReached()`）并清空变速列表<br>校验 `movementAdjustable` 后注册运动变速系数并触发重算<br>按值移除首个匹配变速系数并重算<br>从 `FP.One` 起无上下限纯累乘全部变速系数<br>返回 `moveScale` 供 `Projectile._GetProjectileTimeScale()` 消费<br>获取追踪目标坐标<br>中途切换/吸引追踪目标<br>平滑转向插值<br>抵达检测入口<br>抵达判定核心实现<br>10 种 `MoveType` 主推进、惯性转向、动态速度与 `_onlyReachedInTime` 速率覆写<br>`MoveType=9` 二维距离特判与通用三维抵达判定<br>水平匀速与下降段实时重力重算公式<br>360° 角速度回绕、每帧 `±0.01f` 半径收敛与世界坐标写入<br>跨格越界、高台与本尊/分身格折返检测<br>沿飞行轴 `0.5` 格步长地形扫掠与保留横向残差截停 |
| §3.3 | `GroupedMovement::OnTick` (`0xE3E330`)<br>`MovementSwitchController::SwitchMovementIndex` (`0xE45B70`)<br>`BasicMovement::SetMovementDirectionByMovementController` (`0x947700`)<br>`BasicMovement::OnMovementSwitched` (`0x946D00`)<br>`AdvancedMovement::OnMovementSwitched` (`0xE187F0`)<br>`MovementSwitchControllerBasedOnTime::OnTick` (`0xE437E0`)<br>`MovementSwitchControllerBasedOnTime::_UpdateMovementTimer` (`0xE43F10`)<br>`MovementSwitchControllerForWhitw2::OnTick` (`0xE44890`)<br>`MovementSwitchControllerForWhitw2::UpdateTarget` (`0xE44E10`)<br>`MovementSwitchControllerForWhitw2::_AddTraceTargetBuff` (`0xE45290`)<br>`MovementSwitchControllerOblvns::OnTick` (`0xE49560`)<br>`MovementSwitchControllerAglna2::_UpdateMovementTarget` (`0xE42F90`)<br>`MovementSwitchControllerAglna2::_SwitchToState` (`0xE423E0`)<br>`MovementSwitchControllerAglna2::_TryPlaySwitchAnimation` (`0xE42920`) | 跳过 `base.OnTick`，先推进 `_controller.OnTick` 再推进 `curMovement.OnTick`<br>切段索引更新、可选旧段方向向量缓存注入与统一收尾回调<br>接收控制器传入的缓存飞行方向向量<br>`BasicMovement` 虚方法切段回调基类入口（Slot 27）<br>响应切段回调，重新初始化新段轨迹并应用已注入方向<br>优先近距抢切末段（命中跳过计时器），否则按时间片顺次推进<br>装填后续时间片或在末段使计时器失效<br>驱动直线/曲线追踪/附着/盘旋四态闭环，管理 `mainEffect` 显隐、失靶瞬移与悬停复位<br>四态切换选敌更新<br>向当前追踪目标附加追踪 Buff<br>`NONE` 态冻结；非冻结态以 `hasReached` OR 短路或定时到期分派 `moveStateActions`<br>全 `inheritDirection = true` 维护主选格、备选格与宿主根地块回退及原格复效回切<br>切态更新与目标坐标写入黑板<br>切态联动播放切换动画 |
| §4.1 | `HarpoonProjectile::DoLink` (`0x94DE00`)<br>`NetCatcherProjectile::DoLink` (`0x9598D0`)<br>`LaserProjectile::DoLink` (`0x94E7E0`)<br>`LassoProjectile::DoLink` (`0x94EBB0`)<br>`LassoProjectile::_ValidForLassoProjectile` (`0x94F040`)<br>`PullHitTargetBehaviour::_DoLink` (`0xE13510`) | 鱼叉持续拉扯协程状态机实例化<br>两段捕网拉扯首段协程与二段衔接入口<br>持续激光连线协程实例化<br>套索持续链接协程<br>校验 `!GetAbnormalFlag(OUT_OF_GROUND=28)`<br>通用组件化命中拉扯协程实例化 |
| §4.2 | `Projectile::_InitOuterAdjustableSettings` (`0x9719F0`)<br>`Projectile::_CalculateEliminatable` (`0x970D00`)<br>`Projectile::_CalculateMovementAdjustable` (`0x970D80`)<br>`Projectile::TryEliminate` (`0x970790`)<br>`ProjectileAuraAbility::_CheckProjectilesInAura` (`0xFE1E10`)<br>`ProjectileAuraAbility::_DoProjectileEnter` (`0xFE2300`)<br>`AttractProjectileTraceTargetToOwner::OnTick` (`0x1081220`)<br>`ProjectileProbElimateBehaviour::_DoElimateProjectile` (`0x109F5C0`) | 解析外部可变速（`m_movement.movementAdjustable` 硬门槛与 `!string.IsNullOrEmpty(_mainEffect)`）与可消除状态<br>可拦截消除状态计算辅助<br>可外部变速状态计算辅助<br>执行拦截消除并触发事件 `(4)`<br>光环内弹道扫描<br>弹道进入拦截/减速光环回调<br>每帧覆写追踪目标、可选瞬移至持有者与失效弹道回收<br>校验 `TryEliminate` 返回值后于原坐标播放音效与特效 |
