# 阻挡机制与重平衡

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [地图地块、SPFA 寻路与移动](./map-and-pathfinding.md) · [推拉位移、失衡物理与落穴](./shift-physics.md) · [可选性与索敌仇恨](../targeting/target-selection.md) · [异常状态与抵抗免疫](../status/abnormal-states.md)

本文说明《明日方舟》核心战斗中阻挡空间查询体系、`IBlocker` 判定半径与容量管理、`BlockManager.SearchBlockee` 搜索优先级与敌人侧完整准入链、`BlockBalancer.CalculateBlockOffset` 多目标偏移分配，以及交战状态切换、超限 LIFO 驱逐和特殊状态脱离阻挡的交互规则。

![阻挡搜索（TPhysic2D）、容量裁决、偏移分散与脱离阻挡管线](../diagrams/map-blocking-rebalance.svg)

---

## 1. 空间查询体系、`IBlocker` 与阻挡容量

### 1.1 双物理体系分工与组件协同

战斗内同时存在两套相互独立的二维空间/物理体系，职责严格分离：

- **`Torappu.Battle.TPhysic2D`（自研固定逻辑查询层）**：`TPhysicManager` 维护敌方动态包围盒树 `m_enemyTree`（`+0x10`）与友方动态包围盒树 `m_characterTree`（`+0x18`），底层均为 `TDynamicTree<BObject>`（扩展容差 `TAABB_EXTENSION = 0.1`、`TAABB_MULTIPLIER = 4`）。`BlockManager` 的阻挡圈初筛与常规技能范围检索均运行在该逻辑查询层，与刚体物理模拟相互独立。
- **Unity `Physics2D`（刚体物理层）**：仅用于失衡位移（`UnbalanceState`）、地图边界碰撞与部分弹射单位的动量结算（详见 [推拉位移、失衡物理与落穴](./shift-physics.md)）。

代码结构中不存在名为 `Rebalance` 的战斗类；阻挡搜索、容量统计、超限驱逐与多目标站位重平衡由 `BlockManager`、`BlockedEnemyManager`、`BlockBalancer` 与 `Character.RevalidateBlockees` 四个组件协同完成。

### 1.2 `IBlocker` 实现体与阻挡判定半径

`Character`（含 `Token`、`PropLikeStaticBlockToken`、`Trap`、`GiantTrap` 等子类）与 `Enemy` 均实现 `IBlocker` 接口，各自持有独立的 `BlockManager` 实例及其内部组件 `BlockRadiusManager`、`BlockedEnemyManager`。当 `Enemy` 作为阻挡者时，其可阻挡目标阵营由 `blockSideMask` 控制。

- **基准阻挡半径与缩放**：
  - 标准阻挡圈半径：`Consts.BLOCK_RADIUS = 0.7071f`（约 $\sqrt{2}/2$，即单位格的外接圆半径，`BLOCK_RADIUS_SQUARE = 0.49999037f`），而非格子内切圆半径 `0.5`；
  - 大型阻挡半径：`Consts.BLOCK_RADIUS_LARGE = 0.8944f`（约 $\sqrt{0.8}$，`BLOCK_RADIUS_LARGE_SQUARE = 0.7999514f`）；
  - 动态缩放：实际阻挡半径受属性槽 `AttributeType.BLOCK_RADIUS_SCALE (37)`（`AttributesData.blockRadiusScale`，`+0x30C`）缩放，由 `BlockRadiusManager` / `BlockManager.GetBlockRadius` 与 `GetBlockCircle` 输出阻挡判定圆 `TCircle`（预设模板为 `TCircle.BLOCK_CIRCLE` 与 `TCircle.BLOCK_LARGE_CIRCLE`）。
- **范围判定与收缩容差（`BattleUtil.CheckTargetWithinBlockRange`）**：
  - `BattleUtil.CheckTargetWithinBlockRange(target, sourceChr, isRangeShrink = true)` 在 `isRangeShrink == true` 时向 `sourceChr.CheckInBlockRange(target, shrink)` 传入 `BLOCK_RANGE_RADIUS_SHRINK = 0.05f`（否则传 `0.0f`）；
  - `Character.CheckInBlockRange` 与 `Enemy.CheckInBlockRange` 将 `shrink` **直接从平方半径中扣减**，而非先开方再扣减半径：
    $$(\text{blockRadiusSquare} - \text{shrink}) \ge \|\text{target.mapPosition} - \text{this.mapPosition}\|^2$$
- **特殊阻挡体覆写**：
  - `GiantTrap` 按多格占位列表 `m_locatePositions`（`+0x660`）重写 `get_blockRadiusSquare`、`get_blockCircle`、`get_minBlockDistToTarget` 与 `CheckInBlockRange`，以多格占位范围替代常规单圆判定；
  - `PropLikeStaticBlockToken` 重写 `get_blockCnt`、`_SearchBlockee`、`_CheckBlockable` 与 `BlockeeOffsetPosSet`；
  - 地形动态高度变化超过 `Tile.TileDynamicPositionController.HEIGHT_CHANGED_TO_FLY_BLOCK_MOTION_MODE = 0.1f` 时，可触发对空阻挡模式切换。

### 1.3 阻挡上限与消耗体积

- **阻挡上限**：阻挡者的总容量由 `AttributeType.BLOCK_CNT (5)`（`AttributesData.blockCnt`，`+0x78`）决定；
- **消耗体积**：每名敌人实际消耗的阻挡位为 `Enemy.blockVolume = m_originBlockVolume + m_blockVolumeAddition`（`+0x4E8` 与 `+0x4EC`，对应 `AttributesData.blockVolume` `+0x1DC`；常规敌人为 `1`，特殊多阻挡位敌人更高，并可通过 `Nodes.AddEnemyBlockVolume` 动态增减及触发 `Enemy.OnBlockVolumeChanged`）；
- **剩余容量**：当前可用容量为 `remainingVolume = Max(0, asEntity.blockCnt - m_blockedEnemyMgr.m_totalVolume)`。

---

## 2. `BlockManager.SearchBlockee` 搜索与敌人准入链

### 2.1 搜索周期与前置早退条件

`BlockManager.Tick` 驱动周期计时器 `m_findBlockeeTicker` 按 **`FIND_BLOCKEE_TICK = 3` 逻辑帧** 为常规间隔执行 `BlockManager.SearchBlockee(blocker, force = false)`。干员部署或特定状态触发时，可通过 `Character.SearchBlockeeImmediate()` 传入 `force = true` 跳过节流立即扫描一次。

执行扫描时，先推进 `m_findBlockeeTicker.Next()`，计算 `remainingVolume` 与地块近战阻挡条件 `isMeleeBlockable`：
- 若 `blocker.ignoreBlockMode == true`，则 `isMeleeBlockable` 直接为 `true`（跳过所在地块近战属性检查）；
- 否则要求 `asEntity.rootTile != null && rootTile.isMeleeBlockable`。

当阻挡者满足以下任一条件时，`SearchBlockee` 直接早退返回：
1. `asEntity.isBlockFree == true`（携带 `AbnormalFlag.BLOCK_FREE (3)`，如沉睡、失衡等）；
2. `asEntity.isStunned == true`（处于晕眩状态）；
3. `remainingVolume <= 0`（已无可用阻挡容量）；
4. `isMeleeBlockable == false`（所在地块不支持常规近战阻挡且未设置 `ignoreBlockMode`）。

### 2.2 空间候选查询、`_CheckBlockable` 权重排序与容量截断

1. **空间候选收集**：
   - 当 `RemoteConfig.instance.enableDynamicTree == true` 时，从对象池分配临时列表，读取 `blocker.blockCircle`，将查询圆心替换为 `asEntity.worldPosition.xy`（保留 `blockCircle.radius`），调用 `TPhysicManager.QueryEnemy(circle, list)` 在动态树中初筛候选敌人；
   - 若动态树分支抛出异常，释放池引用后回退至全量遍历路径；当 `enableDynamicTree == false` 时亦直接遍历 `BattleController.instance.unitManager` 中的全局敌人列表。
2. **`_CheckBlockable` 筛选与排序权重**：
   将候选列表送入 `FilterUtil.FilterWithVolume_DISPOSE(..., asEntity, remainingVolume, _CheckBlockable)`，其中 `_CheckBlockable` 依次校验：
   - 非自身（`entity != source`），`entity` 为 `Enemy` 且 `source` 可转换为 `IBlocker`；
   - 阵营掩码校验（`_CheckBlockMask`）：要求 `entity.side != 0` 且 `(blocker.blockSideMask & entity.side) == entity.side`；
   - 敌人侧准入校验：`Enemy.CheckBlockable(blocker) == true`；
   - 单体容量校验：`m_blockedEnemyMgr.m_totalVolume + enemy.blockVolume <= source.blockCnt`；
   - **排序权重与消耗体积**：输出排序权重为阻挡者与敌人中心间的**欧氏距离平方**：
     $$\text{weight} = \text{FP}\Big((\text{entity.mapPosition.x} - \text{source.mapPosition.x})^2 + (\text{entity.mapPosition.y} - \text{source.mapPosition.y})^2\Big)$$
     $$\text{volume} = \text{enemy.blockVolume}$$
     列表按 `weight` 升序排列（仅依据欧氏距离平方，不附加仇恨或终点距离权重），随后按 `remainingVolume` 累加截断，逐一调用 `BlockManager.AddBlockee` → `Enemy.RegisterBlocker` 建立双向阻挡关系。

### 2.3 敌人侧完整准入链与登记（`Enemy.CheckBlockable` / `RegisterBlocker`）

`Enemy.CheckBlockable(blocker)` 依次执行三步校验：
1. **已阻挡排他检查**：首检 `m_blocker.isValid`（`+0x3D8`）；已被其他有效阻挡者阻挡的敌人直接返回 `false`，不可被其他阻挡者抢夺；
2. **阻挡范围检查**：调用 `blocker.CheckInBlockRange(this, 0)`（不带 `0.05f` 收缩容差）；
3. 调用 `Enemy.CheckBlockableWithoutCheckRange(blocker)`。

`Enemy.CheckBlockableWithoutCheckRange(blocker)` 按顺序检查五项门限：

| 序号 | 校验项 | 判定条件与相关逻辑 |
|---:|---|---|
| 1 | 存活状态 | `this.alive == true` |
| 2 | 近战交战能力 | `this.hasCombat == true`（要求 `Unit.hasCombat && !GetAbnormalFlag(AbnormalFlag.DISABLE_COMBAT /* 20 */)`） |
| 3 | 不可阻挡标记 | `this.isBlockFree == false`（未携带 `AbnormalFlag.BLOCK_FREE (3)`） |
| 4 | 运动模式匹配 | `_CheckMotionModeBlockable(blocker)`：`blocker.ignoreBlockMode` 为真直接通过；否则要求 `this.changeableMotionMode == blocker.blockMode`（`WALK = 0` / `FLY = 1`） |
| 5 | 特殊阻挡条件 | `_CheckSpecialBlockCondition(blocker)`：若配置了 `specialBlockCondition`（含可变更条件 `m_changealeSpecialBlockCondition`），调用 `Enemy.SpecialBlockCondition.CheckBlockable`，支持 `NONE (0)`、`BUFF_KEY_PAIR_OR (1)`、`BUFF_KEY_MATCH_AND (2)`、`FILTER_TAGS (3)` |

关于异常状态与准入链的衔接：
- **隐匿与迷彩**：`CheckBlockableWithoutCheckRange` 不单独检测 `INVISIBLE (9)` 或 `CAMOUFLAGE (17)`，隐匿/迷彩敌人进入阻挡范围后可正常建立阻挡，随后由 `Unit.get_isHidden` 在被阻挡时返回 `false` 使其显形；
- **失衡**：`UnbalanceState` 通过 `get_abnormalFlagMask` 注入 `AbnormalFlag.BLOCK_FREE (3)`，因此在第 3 步被拦截；
- **浮空**：`LevitateState` 将敌人 `changeableMotionMode` 切换为 `FLY (1)`，因此在第 4 步无法被地面阻挡者（`blockMode == WALK`）阻挡。

建立阻挡时，`Enemy.RegisterBlocker(blocker, offset)` 会再次复验上述准入链，写入 `m_blocker = blocker.asEntity`，派发 `Entity.Event.ON_BLOCKEE_CHANGED (24)`，回调 `buffContainer.OnOwnerBlockeeChanged()`，并以目标站位 `blocker.mapPosition + offset` 调用 `_MoveToBlockPosition` 启动位移插值。

---

## 3. `BlockBalancer.CalculateBlockOffset` 多阻挡偏移分配与站位插值

### 3.1 偏移分散算法

当阻挡者新增被阻挡敌人时，`BlockManager.AddBlockee` 调用 `BlockBalancer.CalculateBlockOffset(IList<Enemy> blockees, Enemy target, IBlocker source)` 计算目标相对阻挡者的偏移向量，并经 `IBlocker.BlockeeOffsetPosSet` 应用：

1. **最小径向距离保底**：
   读取 `r_min = source.minBlockDistToTarget`（默认为 `Consts.MIN_BLOCK_DIST_TO_TAREGT = 0.5f`），令 $\vec{d} = \text{target.mapPosition} - \text{source.mapPosition}$：
   $$\vec{b} = \begin{cases} \hat{d} \cdot r_{\min}, & \|\vec{d}\|^2 < r_{\min}^2 \\ \vec{d}, & \|\vec{d}\|^2 \ge r_{\min}^2 \end{cases}$$
   得到候选绝对站位 $\vec{p} = \text{source.mapPosition} + \vec{b}$。
2. **冲突触发早退门限**：
   遍历 `blockees` 中所有已阻挡敌人 $e$，检查是否存在任一目标满足 $\|\vec{p} - e.\text{stableBlockPosition}\|^2 < 0.010000001\text{f}$（`MIN_DIST_BTW_BLOCKEES_SQR`，即 $0.1^2$）。**仅当候选点与至少一名已阻挡敌人的 `stableBlockPosition` 平方距离小于 `0.01f` 时，才触发后续分离计算**；若全部大于等于 `0.01f`，直接返回保底偏移向量 $\vec{b}$。
3. **分段分离向量累加**：
   初始化分离向量 $\vec{s} = (0, 0)$，再次遍历 `blockees` 中的每个 $e$，记 $\vec{\delta} = \vec{p} - e.\text{stableBlockPosition}$、$\text{sqr} = \|\vec{\delta}\|^2$：
   - **极近重合（$\text{sqr} < 0.010000001\text{f}$，即距离 $< 0.1$）**：取 $\vec{r} = e.\text{stableBlockPosition} - \text{source.mapPosition}$，叠加其**顺时针旋转 $90^\circ$ 的切向单位向量**：
     $$\vec{s} \mathrel{+}= \text{normalize}\big((r_y,\; -r_x)\big)$$
   - **较近邻域（$0.010000001\text{f} \le \text{sqr} < 0.16000001\text{f}$，即距离位于 $[0.1, 0.4)$，`CLOSE_DIST_BTW_BLOCKEERS = 0.4f`）**：叠加径向排斥向量：
     $$\vec{s} \mathrel{+}= \text{normalize}(\vec{\delta}) \cdot (0.4 - \sqrt{\text{sqr}}) \cdot 50.0$$
4. **归一化、方向混合与模长重投影**：
   若 $\|\vec{s}\| > 10^{-5}$，取单位向量 $\hat{s} = \vec{s} / \|\vec{s}\|$（否则 $\hat{s} = (0, 0)$），按混合系数 `MERGE_FACTOR_OF_SEPARATION = 0.2f` 与原偏移向量融合，并重新投影至 $\|\vec{b}\|$ 的原径向模长：
   $$\text{result} = \text{normalize}\big(\vec{b} + 0.2 \cdot \hat{s}\big) \cdot \|\vec{b}\|$$

### 3.2 阻挡站位平滑插值（`Enemy._MoveToBlockPosition`）

`Enemy._MoveToBlockPosition(Vector2 mapPos)` 将计算后的绝对坐标写入稳定站位字段 `m_blockPosition`（`+0x440`），并在 **`Enemy.BLOCKING_TWEEN_DURATION = 0.2f` 秒** 内平滑插值移动至该站位（句柄存入 `m_blockTween`，`+0x430`）：
- 在确定性战斗模式（`BattleController.isDeterministic == true`）下，调用 `BattleController.StartBattleTween` 以定点数步进驱动；
- 在非确定性模式下，通过 `DOTween.To` 与 `DOTweenWrapper.Wrap` 驱动。

---

## 4. 交战状态、每帧维护、超限驱逐与脱离阻挡

### 4.1 交战态（`CombatState`）切入、显形与切出

- **切入 `CombatState`**：在 `Enemy.States.MoveState.OnTick` 中，一旦 `blocker != null || TryGetCombatTargetBlockee`，立即以第 6 抢占优先级切入 `Enemy.States.CombatState (3)`，停止寻路移动并转为近战接敌。
- **隐匿显形与阻挡选择器**：`Unit.get_isHidden` 在单位被阻挡或显形时直接返回 `false`；阻挡类目标选择器 `Blocked*Selector` 对已被阻挡的目标赋予优先或交集选取权（详见 [可选性与索敌仇恨](../targeting/target-selection.md)）。
- **切出规则（`Enemy.States.CombatState.OnTick`）**：
  1. **强控优先切出**：按固定顺序检查 **`isActuallyLevitate` → `LEVITATE (14)` > `isStunned` → `STUN (4)` > `isFrozen` → `FROZEN (13)` > `isPalsying` → `PALSY (16)`**；
  2. **技能施放保护**：若 `combatAbilityCasted != null && combatAbilityCasted.isCasting`，直接返回，保持当前近战技能施放完成而不提前脱战；
  3. **目标丢失脱战**：取 `target = combatWrapper.GetTarget()`；若 `target == null`（例如阻挡者撤退、死亡或被释放脱离阻挡）且 `BattleController.fixedPlayTime >= m_combatNextEscapeTime`（`+0x550`），切回 `Enemy.States.State.MOVE (1)`；否则继续调用 `PickCombatAbility` 与 `NextCombatOrExit(false)` 推进近战攻击。

### 4.2 每帧维护、超限 LIFO 驱逐与 `RevalidateBlockees`

- **`BlockManager.UpdateBlockees`**：
  该方法在每帧维护时**不**逐帧复检 `CheckBlockable` 或距离越界，而是专门执行容量上限核对：在 `while (m_blockedEnemyMgr.m_totalVolume > blocker.asEntity.blockCnt)` 循环中，严格按 **LIFO（后进先出）** 从 `m_blockedEnemies` 列表尾部（`Count - 1`）弹出敌人，扣减 `m_totalVolume`，调用 `Enemy.UnregisterBlocker`（置空 `m_blocker`、派发 `ON_BLOCKEE_CHANGED (24)`、回调 `buffContainer.OnOwnerBlockeeChanged()`）与 `blocker.OnBlockeeChanged()`，保留更早被阻挡的目标。
- **`BlockedEnemyManager.TryPickOneToRemoveIfVolumeExceeded`**：
  当干员 `blockCnt` 下降或敌人 `blockVolume` 上升（`Enemy.OnBlockVolumeChanged`）导致 `m_totalVolume > newMaxVolume` 时，同样严格返回尾部元素 `m_blockedEnemies[Count - 1]`（LIFO），不按体积或距离重新排序挑选。
- **`Character.RevalidateBlockees`**：
  方法入口检查 `this.get_blockMode() == MotionMode.FLY (1)`——**仅在对空阻挡模式（`FLY`）下执行**，`WALK (0)` 模式下直接返回。执行时先浅拷贝 `blockedEnemies` 列表，遍历检验每个 `enemy == null || !enemy.CheckBlockable(this)`，对不再满足阻挡条件的对象调用 `m_blockManager.RemoveBlockee(this, enemy)`。

### 4.3 脱离阻挡（`ReleaseFromBlocker`）与特殊状态交互路径

`Enemy.ReleaseFromBlocker()` 负责敌人侧主动脱离阻挡的统一清理：
1. 若 `m_blocker.isValid`，锁定阻挡者实体并经 `AsValidIBlocker` 调用 `iBlocker.blockManager.RemoveBlockee(iBlocker, this)`（触发 `UnregisterBlocker` 与 `OnBlockeeChanged`）；
2. 无论当前是否处于被阻挡状态，只要 `m_blockTween != null`（`+0x430`），均立即终止该站位插值 Tween（`complete = false`，不瞬移补齐终点）。

各类状态切换与位移机制引发脱离阻挡的触发路径如下：

| 机制 / 触发源 | 作用侧 | 脱离与交互规则 |
|---|---|---|
| **浮空（`LEVITATE = 25` / `FORCE_LEVITATE = 36`）** | 敌人侧 | `MoveState` / `CombatState` 检测到 `isActuallyLevitate` 时切入 `LevitateState (14)`，`changeableMotionMode` 转为 `FLY (1)` 并脱离地面阻挡（`massLevel > 3` 时时长减半，见 [异常状态与抵抗免疫](../status/abnormal-states.md)） |
| **缚地（`GROUND_BOUND = 45`）** | 敌人侧 | `GroundBoundController._OnAbnormalFlagDirty` 在 `isActuallyGroundBound` 状态切换瞬间**立即调用 `Enemy.ReleaseFromBlocker`** 解除现有阻挡（`massLevel > 3` 时时长减半） |
| **失衡（`UNBALANCE = 9`）** | 敌人侧 | `UnbalanceState.OnEnter` 入口立即调用 `enemy.ReleaseBlock()`（含 `ReleaseFromBlocker()` 脱离阻挡者与自身可阻挡时的 `ClearAllBlockees()`），并附加 `AbnormalFlag.BLOCK_FREE (3)` |
| **近地悬浮（`ba.float`）** | 敌人侧 | 逻辑行动模式 `motionMode` 为 `FLY (1)`（不受地面阻挡，也不触发地面坑洞），但寻路模式 `pathfindingMotionMode` 保持 `WALK (0)`（沿地面 SPFA 流场移动） |
| **起飞（`ba.liftoff`）** | 阻挡者侧 | 干员通过 `ChangeBlockMode` 切换为 `blockMode == FLY (1)`，不再阻挡地面行动模式敌人，转为可阻挡飞行单位，并在对空模式下激活 `Character.RevalidateBlockees` 校验 |
| **强制位移与传送** | 敌人侧 | `BlinkState` / `Blink` / `TransportInternal` / `ForceSetPositionByWorldCoords` 等强制移位或传送路径脱离原阻挡关系 |
| **干员撤退 / 控场 / 超限** | 阻挡者侧 | `Character.Withdraw`（撤退）、`OnFinish`（死亡/退场）、`OnDisappearChanged`（消失）、进入晕眩/沉睡（`DOZE = 43` / `AbnormalCombo.SLEEPING = 0`）/冻结等携带 `BLOCK_FREE (3)` 状态，或 `blockCnt` 降低触发 `UpdateBlockees` LIFO 驱逐 |

---

## 5. 数据结构、常量与参考源码索引

### 5.1 字段偏移与核心常量

- **`Torappu.Battle.BlockManager`（`L465105`）与辅助管理器**：
  - `BlockManager`：`m_blockRadiusMgr` (`+0x10`)、`m_blockedEnemyMgr` (`+0x18`)、`m_findBlockeeTicker` (`+0x20`)、`m_cachedCheckBlockable` (`+0x28`)、`FIND_BLOCKEE_TICK = 3`
  - `BlockedEnemyManager`（`L465047`）：`m_totalVolume` (`+0x10`)、`m_blockedEnemies` (`+0x18`)
  - `TPhysicManager`（`L474580`）：`m_enemyTree` (`+0x10`)、`m_characterTree` (`+0x18`)；`TDynamicTree<T>`：`TAABB_EXTENSION = 0.1`、`TAABB_MULTIPLIER = 4`
- **`Torappu.AttributesData` 阻挡相关字段（`L167090`）**：
  - `blockCnt` (`+0x78`)、`blockVolume` (`+0x1DC`)、`blockRadiusScale` (`+0x30C`)
- **`Torappu.Battle.Character` / `Enemy` 阻挡相关字段**：
  - `Character`（`L458776`）：`_motionMode` (`+0x2E8`)、`_blockMode` (`+0x2EC`)、`_ignoreBlockMode` (`+0x2F0`)、`m_rootTile` (`+0x3D0`)、`m_blockManager` (`+0x540`)、`m_changableBlockMode` (`+0x54C`)、`m_oldBlockMode` (`+0x550`)
  - `Enemy`（`L462099`）：`_blockVolume` (`+0x350`)、`_specialBlockCondition` (`+0x358`)、`_ignoreBlockMode` (`+0x366`)、`_specificBlockMask` (`+0x368`)、`m_blocker` (`+0x3D8`)、`m_changealeSpecialBlockCondition` (`+0x400`)、`m_blockTween` (`+0x430`)、`m_blockPosition` (`+0x440`)、`m_originBlockVolume` (`+0x4E8`)、`m_blockVolumeAddition` (`+0x4EC`)、`m_blockManager` (`+0x5C8`)、`BLOCKING_TWEEN_DURATION = 0.2f`
- **阻挡半径与偏移常量**：
  - `Consts`：`BLOCK_RADIUS = 0.7071f`、`BLOCK_RADIUS_SQUARE = 0.49999037f`、`BLOCK_RADIUS_LARGE = 0.8944f`、`BLOCK_RADIUS_LARGE_SQUARE = 0.7999514f`、`MIN_BLOCK_DIST_TO_TAREGT = 0.5f`
  - `BattleUtil`：`BLOCK_RANGE_RADIUS_SHRINK = 0.05f`
  - `BlockBalancer`：`MIN_DIST_BTW_BLOCKEES_SQR = 0.010000001f`、`CLOSE_DIST_BTW_BLOCKEERS = 0.4f`、`CLOSE_DIST_BTW_BLOCKEES_SQR = 0.16000001f`、`MERGE_FACTOR_OF_SEPARATION = 0.2f`
  - `Tile.TileDynamicPositionController`：`HEIGHT_CHANGED_TO_FLY_BLOCK_MOTION_MODE = 0.1f`

### 5.2 参考源码索引

> 所有行号与 RVA 均取自 Client `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1.2–1.3 | `Character::CheckInBlockRange` (`0xAB8D00`)<br>`Enemy::CheckInBlockRange` (`0xAE5D60`)<br>`BattleUtil::CheckTargetWithinBlockRange` (`0xB6DCD0`)<br>`GiantTrap::CheckInBlockRange` (`0xB213E0`)<br>`GiantTrap::get_blockRadiusSquare` (`0xB22D10`)<br>`GiantTrap::get_blockCircle` (`0xB22C60`)<br>`GiantTrap::get_minBlockDistToTarget` (`0xB22E90`)<br>`BlockManager::GetBlockRadius` (`0xB1B190`)<br>`BlockManager::GetBlockCircle` (`0xB1B0F0`)<br>`BlockRadiusManager::HookBlockRadius` (`0xB1C500`)<br>`BlockRadiusManager::GetBlockRadius` (`0xB1C450`)<br>`BlockRadiusManager::GetBlockCircle` (`0xB1C370` / `0xB1C400`)<br>`PropLikeStaticBlockToken::get_blockCnt` (`0xB2AEF0`)<br>`PropLikeStaticBlockToken::_SearchBlockee` (`0xB2A910`)<br>`PropLikeStaticBlockToken::_CheckBlockable` (`0xB2A730`)<br>`Enemy::get_blockVolume` (`0xAF6150`) | 干员平方半径减 `shrink` 阻挡范围检查<br>敌人作为 `IBlocker` 时的平方半径范围检查<br>传入 `0.05f` 平方半径收缩容差的阻挡圈判定<br>巨型装置多格占位阻挡范围重写<br>巨型装置阻挡半径平方属性重写<br>巨型装置阻挡圆构造重写<br>巨型装置最小阻挡距离重写<br>计算受 `BLOCK_RADIUS_SCALE` 缩放后的阻挡半径<br>构造 `TPhysic2D` 阻挡判定圆 `TCircle`<br>挂载阻挡半径属性钩子<br>读取缩放后阻挡半径<br>生成阻挡判定圆（当前坐标 / 指定坐标）<br>静态阻挡衍生物阻挡上限覆写<br>静态阻挡衍生物搜索入口覆写<br>静态阻挡衍生物准入过滤覆写<br>计算 `m_originBlockVolume + m_blockVolumeAddition` |
| §2.1–2.3 | `BlockManager::Tick` (`0xB1BA10`)<br>`BlockManager::SearchBlockee` (`0xB1B330`)<br>`BlockManager::_CheckBlockable` (`0xB1BE30`)<br>`BlockManager::_CheckBlockMask` (`0xB1BD20`)<br>`BlockManager::AddBlockee` (`0xB1AD80`)<br>`BlockManager::RemoveBlockee` (`0xB1B1F0`)<br>`BlockManager::ClearAllBlockees` (`0xB1AFB0`)<br>`BlockManager::TryGetCombatTarget` (`0xB1BA30`)<br>`FilterUtil::FilterWithVolume_DISPOSE` (`0xA72C30`)<br>`Character::_SearchBlockee` (`0xAC8FB0`)<br>`Character::SearchBlockeeImmediate` (`0xAC1EB0`)<br>`Enemy::CheckBlockable` (`0xAE5AA0`)<br>`Enemy::CheckBlockableWithoutCheckRange` (`0xAE58B0`)<br>`Enemy::_CheckMotionModeBlockable` (`0xAF25A0`)<br>`Enemy::_CheckSpecialBlockCondition` (`0xAF27D0`)<br>`Enemy.SpecialBlockCondition::CheckBlockable` (`0xB15880`)<br>`Enemy::RegisterBlocker` (`0xAEDF40`)<br>`Entity::get_isBlockFree` (`0x748D80`) | `FIND_BLOCKEE_TICK = 3` 周期步进<br>前置早退、动态树查询（含异常全量回退）与容量截断<br>校验阵营/容量并输出欧氏距离平方权重与 `blockVolume`<br>阻挡阵营掩码匹配检查<br>建立双向阻挡登记与偏移分配<br>移除单个被阻挡敌人<br>清空阻挡者名下全部被阻挡敌人<br>获取近战交战目标<br>按权重升序排序并按剩余阻挡体积截断<br>干员常规阻挡扫描触发入口<br>跳过 `3` 帧节流的立即阻挡扫描入口<br>排他首检 `m_blocker.isValid` 与范围/状态准入<br>剥离范围后的存活/交战/`BLOCK_FREE`/模式/特殊条件链<br>校验 `ignoreBlockMode` 与 `changeableMotionMode == blockMode`<br>校验敌人特殊阻挡条件<br>执行 `BUFF_KEY_PAIR_OR` / `MATCH_AND` / `FILTER_TAGS` 判定<br>复检准入、绑定 `m_blocker`、派发事件 `(24)` 并启动站位插值<br>读取 `AbnormalFlag.BLOCK_FREE (3)` 标志 |
| §3.1–3.2 | `BlockBalancer::CalculateBlockOffset` (`0xB70EC0`)<br>`Character::BlockeeOffsetPosSet` (`0xAB7E80`)<br>`Enemy::BlockeeOffsetPosSet` (`0xAE5110`)<br>`PropLikeStaticBlockToken::BlockeeOffsetPosSet` (`0xB29C80`)<br>`Enemy::_MoveToBlockPosition` (`0xAF3DE0`) | 保底距 `0.5`、`< 0.01` 触发分离、切向/径向分散与 `0.2` 混合投影<br>干员侧应用多阻挡站位偏移<br>敌人作为阻挡者侧应用站位偏移<br>静态阻挡衍生物侧应用站位偏移<br>写入 `m_blockPosition` 并启动 `0.2s` 平滑站位插值 Tween |
| §4.1–4.3 | `Enemy.States.CombatState::OnEnter` (`0xB03C20`)<br>`Enemy.States.CombatState::OnTick` (`0xB03F50`)<br>`Enemy.States.CombatState::OnExit` (`0xB03E30`)<br>`Unit::get_isHidden` (`0xB4ED90`)<br>`BlockManager::UpdateBlockees` (`0xB1BB70`)<br>`BlockedEnemyManager::Add` (`0xB1C6F0`)<br>`BlockedEnemyManager::Remove` (`0xB1C9A0`)<br>`BlockedEnemyManager::CheckVolumeNotExceeded` (`0xB1C770`)<br>`BlockedEnemyManager::RecalculateVolume` (`0xB1C880`)<br>`BlockedEnemyManager::TryPickOneToRemoveIfVolumeExceeded` (`0xB1CA30`)<br>`Character::RevalidateBlockees` (`0xAC1C70`)<br>`Character::ChangeBlockMode` (`0xAB87E0`)<br>`Character::ResetBlockMode` (`0xAC14D0`)<br>`Character::OnBlockModeChanged` (`0xABDBB0`)<br>`Character::Withdraw` (`0xAC4750`)<br>`Enemy::OnBlockVolumeChanged` (`0xAE9EB0`)<br>`Enemy::UnregisterBlocker` (`0xAF0E10`)<br>`Enemy::ReleaseFromBlocker` (`0xAEE300`)<br>`Enemy::ReleaseBlock` (`0xAEE250`)<br>`GroundBoundController::_OnAbnormalFlagDirty` (`0xB24790`) | 进入近战交战状态<br>强控切出优先级、技能施放保护与脱战回 `MOVE` 判定<br>退出近战交战状态<br>被阻挡时直接返回 `false` 解除隐藏标记<br>循环核对 `m_totalVolume > blockCnt` 并从尾部 LIFO 弹出<br>向已阻挡列表登记记录并累加体积<br>从已阻挡列表移除记录并扣减体积<br>校验加入后总消耗体积不超限<br>重算当前被阻挡总消耗体积<br>超限时严格从尾部 `Count - 1` LIFO 选出驱逐目标<br>仅在 `blockMode == FLY` 时拷贝重检并移除失效被阻挡者<br>切换干员阻挡模式（如起飞切换至 `FLY`）<br>重置干员阻挡模式<br>阻挡模式变更回调<br>干员撤退并释放全部阻挡<br>敌人 `blockVolume` 变更后触发容量复核<br>清除 `m_blocker`、派发事件 `(24)` 与 Buff 回调<br>脱离当前阻挡者并中止 `m_blockTween`（`complete = false`）<br>先脱离阻挡者，若自身可阻挡则清空自身阻挡表<br>缚地状态切换瞬间立即调用 `ReleaseFromBlocker` 解除阻挡 |
