# 帧循环与单帧执行顺序

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [定点数与随机数](fixed-point-and-rng.md) · [战斗加载与战前装配](battle-loading.md) · [全局事件总线与全局黑板](event-bus-and-blackboard.md) · [本地反作弊与战斗快照](anticheat-and-snapshots.md) · [攻击节拍与 Spine 推进](../unit/attack-rhythm.md) · [属性系统](../combat/attributes.md) · [Buff 系统](../status/buff-system.md) · [波次调度、敌人组与胜负判定](../stage/waves-and-enemies.md) · [代理指挥与操作录制](../stage/auto-replay.md)

《明日方舟》核心战斗引擎运行于固定 **30 Hz** 的确定性定点数帧循环中，单逻辑帧固定步长取自 Unity 工程 `Time.fixedDeltaTime = 0.0333333015f`（`BattleController.deltaPlayTimeFP` 实机十六进制原始值为 **`0x08888800`**，即 `143,165,440 / 2^32 ≈ 0.0333333015` 秒，略小于数学真值 `1/30`）。本词条说明 Unity 双循环驱动入口、`BattleController` 主控状态机、单逻辑帧六阶段与 `Entity.OnTick` 7 步执行顺序、对象排序与同帧生灭规则、周期计时器、玩家操作队列、跨对象确定性事件队列（`FixedEventHandler`）以及相关枚举、字段偏移与 RVA 索引。

---

## 1. Unity 双循环与主控状态机

### 1.1 驱动入口与渲染帧分工

战斗引擎在 Unity 侧由 `BattleController` 协调物理固定步长回调与渲染帧回调：

- **`BattleController.FixedUpdate`**：逻辑帧主入口。当 `isPlaying && (DynamicConfig.alwaysMoveNextWhenPause || !isPaused)` 成立时，通过 `m_gameMode` 触发 `OnTick` 委托推进 1 个逻辑帧。
- **`BattleController.Update`**：**不驱动战斗逻辑帧**，仅承担两项渲染帧职责：
  1. 对象池异步预热：`INITED_BUT_NOT_START` 状态每帧出队 2 个，`PLAYING` 状态每帧出队 1 个；
  2. 非暂停状态下累加真实游玩时间 `m_realPlayTime += Time.unscaledDeltaTime`。
- **`BattleController.LateUpdate`**：Unity `LateUpdate` 回调入口。
- **`BattleController.ManualFrameTick`**：当 `m_gameMode.allowManualTick` 为真时，记录 `m_additionalFrame`，将 `frameData` 转储至 `m_playerOpQueue` 后直接调用 `OnTick()`，用于步进式帧推进。

![引擎帧驱动与 BattleController.OnTick 主链路](../diagrams/core-01-frame-loop.svg)

### 1.2 逻辑帧率、倍速与暂停状态机

- **逻辑帧率与半帧常量**：
  - `GlobalConsts.TIME_ROUGH_LOGIC_RATE = 30`、`TIME_MIN_FRAME_RATE = 15`（`TypeDefIndex 39284`）。
  - `Time.fixedDeltaTime = 0.0333333015f`（`deltaPlayTimeFP = 0x08888800`）、`Time.maximumDeltaTime = 0.333333343f`（`1/3 s`，实测渲染卡顿超过 `0.333s` 时 Unity `TimeManager` 将单渲染帧补帧数硬截断为精确 **`10` 个逻辑 tick**）。
  - `GlobalConsts.HALF_FIXED_DELTA_TIME_FP`（偏移 `+0x48`）由 `0.5f * Time.fixedDeltaTime` 初始化（实机值 **`0x04444400`**，约 `0.0166666508s`），`MathUtil.IsInHalfFrame(FP)` 直接比较 `LT(v, HALF_FIXED_DELTA_TIME_FP)`；代理回放控制器 `ReplayController.m_playTimeCheckCorrection` 同样取此半帧值，实测覆盖 `1..3000` 帧（100 秒）可完全吸收 `float32` 时间戳舍入实现 **0 帧漂移**。
- **倍速、慢动作与 `isAdditionalFrame`**：
  - `Consts.TIMESCALE_PER_SPEED_LEVELS`（`global-metadata.dat` 偏移 `0x15AFFC0`）固定为 **`[0.2f, 1.0f, 2.0f, 4.0f]`**，精确对应 `SpeedLevel`：`SLOW_MOTION(0) = 0.2x`、`STANDARD(1) = 1.0x`、`FAST(2) = 2.0x`、`SUPER_FAST(3) = 4.0x`。
  - `SetSlowMotion` 置位 `m_slowMotionMask |= (1 << reason)`（对应 `m_slowMotionReason`）并强制将 `speedLevel` 切换为 `0`（`0.2x`）；`RevertSlowMotion` 解除对应原因位并按 `m_speedLevel` 恢复原倍率（即使慢动作期间叠加暂停使 `m_originTimeScale` 被改写为 `0.2f`，解除慢动作仍正确恢复原 `2.0x`）。
  - 实测在常规 `BattleController.FixedUpdate` 下即使 `2x` 单渲染帧连续跑 2 次 `FixedUpdate`，`m_additionalFrame` 仍保持 `false`；仅 `ManualFrameTick` 显式置位 `m_additionalFrame`。
- **多源键控暂停**：
  - `SetPaused` 按 `Consts.BattlePauseKey` 维护多源开关 `EnableStateWithKey`（多键叠加须全部释放才解除暂停）；进入暂停时保存 `m_originTimeScale = Time.timeScale` 并将 `Time.timeScale` 置为 `0`（冻结 `fixedFrameCnt`、`Time.fixedTime` 与 `m_realPlayTime`，而 `Time.unscaledTime` 与 `Time.frameCount` 继续推进），触发 `BattleEvent(17)`。
- **主控状态机（`BattleController.State`）**：
  - 状态迁移依次经过 `NONE (0)` → `INITED_BUT_NOT_START (1)` → `PLAYING (2)`（`StartGame`）→ `FINISHED (3)`（`FinishGame` / `_DoFinishGame`），由 `_SwitchState` 统一处理状态切换，胜负结果记录于 `BattleController.GameResult`（`NOT_YET = 0`、`WIN = 1`、`LOSE = 2`）。

---

## 2. 单逻辑帧六阶段完整顺序

每次逻辑帧推进触发 `BattleController.OnTick`，严格按以下六个连续逻辑阶段与内部子步骤依次执行：

![BattleController.OnTick 单帧执行顺序](../diagrams/guide-frame-pipeline.svg)

### 阶段 1：逻辑时钟与帧计数推进

1. `++s_fixedFrameCnt`（递增逻辑帧计数器）；
2. 读取 `dt = deltaPlayTimeFP`、`dtFloat = dt.AsFloat()`；
3. 清零单帧部署计数 `s_buildCountInOneFrame = 0`；
4. 累加 `s_fixedPlayTime += dt` 与 `s_fixedPlayTimeFloat += dtFloat`；若 `gameMode.IgnoreFixedPlayTimeStatistics()` 为真，同步累加 `s_fixedPlayTimeIgnored += dt`。

### 阶段 2：Tween 补间、自然回费与手牌冷却

1. 若 `m_battleTweenMgr` 非空，执行 `m_battleTweenMgr.Tick(dt)`（`Tween 补间`）；
2. 遍历 `m_sortedActivePlayers` 调用 `costManager.UpdateCost(dt, side)`（费用回复早于在场实体更新）；
3. 更新无敌人累计时间 `m_timeDeltaNoEnemy`（`enemyCnt > 0` 时归零，否则 `+= dt`）；
4. 遍历 `m_sortedActivePlayers` 调用 `m_deckDict[side].OnFixedUpdate(dt)`（手牌排序与再部署冷却更新）。

### 阶段 3：在场实体更新、地图与脚本事件

1. `m_objectManger.OnFixedUpdate(dt, m_inactivePlayers)`：对当前帧快照 `m_cachedList` 按 `instanceUid` 升序逐一调用 `BObject.OnTick(dt)`；
2. 若 `UIController.instance` 存在，调用 `UIController.instance.OnFixedUpdate(dt)`；
3. `_map.OnFixedUpdate(dt)`（地图与地块状态更新）；
4. 依次执行 `ActionExecutorManager.Tick(dt)` → `LevelScriptEventManager.OnTick(dt)` → `ClientAntiCheatChecker.OnFixedUpdate(dt)`。

### 阶段 4：玩家输入与代理回放消费

- 执行 `_UpdatePlayerOrReplayInput()`：当 `isAutoReplayOn` 为真时调用 `m_replayController.Tick(fixedPlayTime)`，否则调用 `m_playerOpQueue.Drain()`。
- 玩家操作与代理回放在阶段 3 在场实体更新之后消费，而费用与手牌冷却（阶段 2）早于实体更新。代理回放的时间对齐与失步判定详见 [代理指挥与操作录制](../stage/auto-replay.md)。

### 阶段 5：Buff 延迟回收与 2D 物理模拟

1. `_UpdateDelayToRecycleBuffContainer()`：以当前 `fixedFrameCnt` 查询 `m_delayToRecycleBuffContainer`，遍历其中仍有效的 `ObjectPtr<Buff>` 归还 `m_buffPool.Recycle(buff)`，随后移除该帧桶并归还列表池（Buff 容器与延迟回收机制详见 [Buff 系统](../status/buff-system.md)）；
2. 2D 物理模拟：若 `!Physics2DAutoSimulation`，执行 `Physics2D.Simulate()`，随后遍历 `m_physicObjects` 调用 `OnAfterPhysicSimulate()`（含 `UnbalanceState` 推拉失衡位移步进）。

### 阶段 6：战斗协程、全局效果与 Spine 姿态结算

先调用 `DialogController.OnTick(dt)`，随后按以下四个子阶段推进：

1. **6.1 战斗协程推进**：若 `isDeterministic` 为真，执行 `m_coroutineSimulator.SimulateTick()`（同步消费第 5.3 节 `FixedEventHandler` 挂接的跨对象确定性延迟事件）；
2. **6.2 全局效果更新**：遍历 `m_globalBuffs` 调用 `Tick(dt)`，再执行 `m_globalEnvSystemController.Tick(dt)`；
3. **6.3 对象延迟更新**：调用 `m_objectManger.OnLateFixedUpdate(dt, m_inactivePlayers)`，按 `instanceUid` 升序对快照对象执行 `OnLateTick(dt)`（包括 `Unit.OnLateTick` 与 `SpineAnimator.OnTick`）；
4. **6.4 骨骼姿态刷新与事件派发**：执行 `SpineAnimatorBatchUpdater.FlushPose()`（攻击节拍与 Spine 逻辑帧推进详见 [攻击节拍与 Spine 推进](../unit/attack-rhythm.md)）。

---

## 3. 单实体 `Entity.OnTick` 7 步执行顺序

在阶段 3（`ObjectManager.OnFixedUpdate`）中，单个 `Entity` 执行 `OnTick(dt)` 时严格按以下 7 个子步骤串行推进：

![Entity.OnTick 帧内 7 步执行顺序](../diagrams/guide-entity-ontick.svg)

1. **`StateMachine.Tick`**：状态机切换与当前状态更新，先于所有能力与 Buff 结算；
2. **`BuffContainer.Tick`**：推进 Buff 剩余时间与异常抵抗加速，执行周期触发与到期清理；
3. **`isAlive` 门控**：检查当前实体是否存活；若为非存活状态则提前返回（跳过后续缓回、技力与能力，敌方转入 `OnTickAfterDead`）；
4. **缓回与元素自回**：依次执行 `_UpdateHpRecovery`（绕过治疗管线）与 `_UpdateEpRecovery`（五种元素损伤自然恢复 +1）；
5. **SP 与 EP 控制器**：`SpController` 推进自动回复技力，`EPController` 推进元素爆发冷却恢复；
6. **`Abilities` 冷却推进**：逐能力推进 `PeriodicTimer`，跳过满足 `IsOnFirstCastFrame` 的能力；
7. **子类专属更新**：干员执行 `BlockManager` → `BasicSkill`；敌人执行阻挡 → 移动 → `EnemySkill`。

---

## 4. 对象排序、快照隔离与同帧生灭

### 4.1 对象排序与全局 UID 分配

- **`PriorityQueue<BObject>` 底层结构**：`ObjectManager` 使用 `PriorityQueue<BObject>` 存储战斗对象。该容器底层为按插入排序维护的 `List<BObject>`（`Add` 时查找首个 `CompareTo <= 0` 的位置插入，`Remove` 时直接调用 `List.Remove`），并非二叉堆。
- **`BObject.CompareTo` 不看 `priority`**：尽管 `BObject` 定义了虚属性 `get_priority()`（`Torappu.Battle` 内未见子类重写），`CompareTo(BObject)` 实际仅比较 `this.instanceUid`（`+0x18`）与 `other.instanceUid` 的无符号整数升序（`UInt32.CompareTo`，`null` 排在非空之后）。因此所有对象在阶段 3 与阶段 6.3 始终严格按 `instanceUid` 从小到大（即创建/部署先后顺序）遍历，不受中途移除影响。
- **`GenNextUniqueId`**：直接执行 `++s_battleUidCounter`（无锁、无回绕特殊处理，从 1 开始单调递增）。

### 4.2 快照隔离与同帧生成

`ObjectManager.OnFixedUpdate` 与 `ObjectManager.OnLateFixedUpdate` 在循环开始前先清空 `m_cachedList`，遍历 `m_objects` 将满足 `validAndBorned && !inactivePlayers.Contains(playerSide)` 的对象写入 `m_cachedList` 生成本帧快照，再依次调用 `OnTick(dt)` 或 `OnLateTick(dt)`。

因此，在阶段 3 内新生成的弹道或召唤物、阶段 4 部署的干员、阶段 6.1 战斗协程生成的敌人均不在本帧阶段 3 的快照中，不会在本帧执行 `OnTick`；它们会在本帧阶段 6.3 执行 `OnLateTick`，并从**下一逻辑帧的阶段 3** 开始首次完整更新。

### 4.3 同帧击杀

若低 `instanceUid` 的单位 A 在阶段 3 击杀高 `instanceUid` 的单位 B，B 的 `FinishMe` 会立即调用 `StateMachine.Stop()` 并将 `isAlive` 置为 `false`。由于 B 已在本帧快照中，阶段 3 遍历到 B 时仍会调用 `Entity.OnTick`：

- `StateMachine.Tick` 因状态机已停止而不执行任何动作；
- `BuffContainer.Tick` 仍会执行一次；
- 随后在 `isAlive` 门控处提前返回，跳过缓回、技力、能力、阻挡与技能（敌方转入 `OnTickAfterDead`）。

### 4.4 对象池复用与延迟回收

`BObject` 及其子类（`Entity` / `Unit` / `Character` / `Enemy` / `Projectile` / `PreviewCursor`）与 `Buff` 通过 `IReusableObject` / `ObjectPool<T>` 实现对象池复用。`Buff` 结束时通过 `RecycleBuffNextFrame` 登记至 `m_delayToRecycleBuffContainer`，在阶段 5 按 `fixedFrameCnt` 统一回收（关卡清理或重置时也可由 `_RecycleBuffContainerImmediatelly` 立即清空）。

---

## 5. 计时器类型、玩家操作队列与确定性事件队列

### 5.1 周期计时器对比

战斗内周期性计时由两类计时器实现：

| 计时器类 | 典型用途 | 到期与重置行为 | 精度特征 |
|---|---|---|---|
| `PeriodicTimer` | 攻击与能力冷却（`Ability.m_cooldownTimer`）、再部署倒计时（`Deck.Card.m_respawnTimer`） | `rem -= dt`；当 `rem <= 0`（`MathUtil.IsZero`）时将 `rem` 钳制为 `0`；重置时设为 `period` | 每次触发丢弃小于 1 帧的溢出余数，周期对齐至整帧 |
| `PrecisePeriodicTimer` | 自然回费（`BattleCostManager`）、自然回技力（`SpController`）、Buff 周期触发、生命/元素自然回复 | `rem -= dt`（保留负值）；当 `rem <= 0 + FP_LARGE_EPS`（`MathUtil.LE`）时就绪；重置时执行 `rem += period` | 负溢出自动结转至下一周期，长期平均速率与理论值一致 |

两类计时器的定点数零值与容差判定均依赖 `MathUtil`（`FP_LARGE_EPS = 1E-05`），具体算术与比较规则见 [定点数与随机数](fixed-point-and-rng.md)。

### 5.2 玩家操作队列与暂停同步执行

- **队列模式（`shouldQueueOps == true`，默认且在常规 `SetPaused(true)` 下仍保持 `true`）**：部署（`PlayerOp_Spawn`）、撤退（`PlayerOp_Withdraw`）、开启技能（`PlayerOp_TrigSkill`）统一进入 `PlayerOperationQueue`（FIFO 队列），在**下一逻辑帧（`F + 1`）的阶段 4** 由 `Drain()` 按入队顺序一次性全部出队执行（实测暂停、`1x`、`2x`、`0.2x` 四种状态下均稳定落入 `F + 1` 阶段 4，且 `1x ↔ 2x ↔ 0.2x ↔ Pause` 切换对同帧逻辑序列产生 **0 帧漂移**）。若同帧排队两项部署操作但费用仅够第一项，第一项扣费成功，第二项因费用不足被拒绝。因阶段 4 晚于阶段 3，部署的干员于 `F + 2` 逻辑帧的阶段 3 首次执行 `OnTick`。
- **同步旁路模式（`shouldQueueOps == false`）**：仅当外部显式关闭 `shouldQueueOps` 时，`AppendSpawn` / `AppendTrigSkill` 直接在调用当帧同步执行 `_DoExecuteOperation`（绕过队列立即扣费/开技，记录当帧 `F` 时间戳）；由于手操在帧 `F` 阶段 6 之后同步生效、而代理回放将在帧 `F` 阶段 4 执行，这是产生手操与代理 1 帧漂移的主要代码路径之一。

### 5.3 跨对象确定性事件队列（`FixedEventHandler<IPtrObject>`）

`BattleController.m_fixedEventHandler`（`0x128`）实例化为 `FixedEventHandler<IPtrObject>`，专门处理需要**跨对象确定性排序后再统一结算**的同帧延迟事件（如多目标同帧死亡或复合触发回调）。

- **入队与阶段 6.1 消费链路**：
  1. **入队（`QueueEvent` `0x4BEBDF0`）**：业务层调用 `BattleController.TrigOrQueueFixedEntityEvent`（`0x66AE80`）或 `TrigOrQueueFixedPtrEvent`（`0x66B050`），转入 `QueueEvent(target, secondaryCompareUid, thirdCompareWeight, callback)`。方法构造 `PendingEvent<T>`（包含 `callback`、`target: ObjectPtr<T>`、`secondaryCompUid`、`thirdCompareWeight` 与插入前列表长度 `seqNum = m_pendingActions.Count`）并追加至 `m_pendingActions`（`0x10`）。
  2. **协程挂接**：仅当追加后 `m_pendingActions.Count <= 1`（即队列刚由空变为非空）时，调用 `AsyncUtil.InvokeNextFixedFrameGlobal` 注册 `_DealPendingActions`（`0x4BEC1A0`），并将返回的 `CoroutineId` 存入 `m_coroutine`（`0x18`）。
  3. **帧内消费**：在 `BattleController.OnTick` **阶段 6.1**（`m_coroutineSimulator.SimulateTick()`）恢复协程并执行 `_DealPendingActions()`。

- **`_CompareEvent` 四级比较优先级**：当 `m_pendingActions.Count > 1` 时，`_DealPendingActions` 使用 `LegacySortUtil.LegacySort` 配合 `_CompareEvent`（`0x4BEC0D0`）进行确定性排序，四级比较键严格如下：

| 优先级 | 比较字段 | 排序方向 | 语义说明 |
|---:|---|---|---|
| **1** | `target` (`ObjectPtr<T>`) | **升序** | 按目标句柄比较结果排序 |
| **2** | `secondaryCompUid` (`uint`) | **升序** | 相同目标下按次级关联对象 UID 排序 |
| **3** | `thirdCompareWeight` (`uint`) | **降序** | 比较结果取反（`-lhs.CompareTo(rhs)`），权重越大越先执行 |
| **4** | `seqNum` (`int`) | **升序** | 按入队序号先入先出，消除剩余平局 |

- **原地清空与同帧嵌套入队边界**：`_DealPendingActions()`（`0x4BEC1A0`）在排序后读取一次快照长度 `int count = m_pendingActions.Count`，以 `for (i = 0; i < count; ++i)` 逐项尝试 `ObjectPtr<T>.Lock()`，仅对仍存活的目标执行 `callback(lockedTarget)`；循环结束后**原地全量清空 `m_pendingActions`（`_size = 0` 并 `Array.Clear`）**并调用 `m_coroutine.MarkInvalid()`。由于该方法未采用双缓冲交换或二次长度复查，若某条 `callback` 在执行期间再次调用 `QueueEvent`：
  - 新追加的事件位于 `>= count` 索引处，不会被本轮 `for (i < count)` 消费；
  - 追加时 `m_pendingActions.Count > 1`，因此不会重新向协程调度器挂接新协程；
  - 循环结束后的无条件 `Clear()` 会将这些同帧再入队的事件直接清空。

---

## 6. 引擎层边界与配置表时间常量

### 6.1 运行时与热更新边界

- C# 侧由 `SetPaused` 改写 `Time.timeScale`、`FixedUpdate` 驱动 `OnTick`、`_UpdatePlayerOrReplayInput` 在阶段 4 排空操作队列；`UnityPlayer` 原生 `TimeManager` 按 `fixedDeltaTime = 0.0333333015f`、`maximumDeltaTime = 0.333333343f`（单渲染帧最多追赶 `10` tick）维护固定步长累加器。另外过场 `TimelineController` 持有的 `PlayableDirector` 实测运行于 Unity **`DirectorUpdateMode.GameTime (1)`**（跟踪渲染帧 `Time.time`，暂停时冻结、与 `BattleController.OnTick` 逻辑步进解耦）。
- 核心方法入口保留 `XLua.DelegateBridge` 热更新委托槽，线上运行时可受热更新脚本动态覆写。

### 6.2 客户端配置表中的时间与帧率常量

- [gamedata_const.json](../assets/client_data/gamedata_const.json) 全部 137 个键中不包含战斗逻辑帧率（`30` FPS）或单帧时长（`1/30` 秒）配置字段；`TIME_ROUGH_LOGIC_RATE = 30`、倍速倍率 `Consts.TIMESCALE_PER_SPEED_LEVELS` 与 `HALF_FIXED_DELTA_TIME_FP` 等均硬编码于客户端代码中（`BattleController..cctor` / `Consts..cctor` / `GlobalConsts..cctor`）。其中名称含 `Time` 的键均为局外/系统或特定玩法机制常量（如 `ManufactPromptTime: 3`、`RequestSameFriendCd: 14400`、`MonthlySubWarningTime: 345600`、`FeverGameData.FeverDuration: 20.0`），与核心战斗帧循环无直接关系。
- [battle_misc_table.json](../assets/client_data/battle_misc_table.json) `miscConfig` 含 `defaultDozeAnimPlaybackSpeed: 0.65`、`emotionalChessSpIdleWaitTime: {x: 10.0, y: 15.0}` 等表现或自走棋参数，同样不包含全局逻辑帧率常量。
- 客户端引擎层 `FpsController`（`L93676`）与 `VSyncLogic`（`L93753`）控制渲染目标帧率（`MAX_FPS_STRATEGY_MAP`，`TARGET_FPS_45 = 45`、`TARGET_FPS_60 = 60`、`GradingController.FpsStrategyType` 含 `30/60/120`），属于渲染帧率而非战斗逻辑步长。

---

## 7. 枚举与字段偏移

> [dump.cs](../assets/il2cpp/dump.cs) 中 `BattleController` 不存在名为 `_FixedUpdate`、`_Tick` 或 `OnFixedUpdate` 的方法；其主循环与帧推进方法为 `FixedUpdate`、`Update`、`LateUpdate`、`OnTick` 与 `ManualFrameTick`。

### 7.1 `BattleController` 常量、静态字段与实例字段（`L386837-L386973`）

- **编译期常量**：`INITIAL_OBJECT_CAPACITY = 1024`、`INITIAL_BUFF_PRELOAD_CNT = 100`。
- **静态核心字段**：

| 字段名 | 类型 | 静态偏移 | 语义说明 |
|---|---|---:|---|
| `s_cachedModeMeta` | `GameModeMeta` | `0x0` | 缓存的游戏模式元数据 |
| `<isDeterministic>k__BackingField` | `bool` | `0x10` | 确定性战斗标记 |
| `s_fixedFrameCnt` | `uint` | `0x14` | 逻辑帧计数器 |
| `s_fixedPlayTime` | `FP` | `0x18` | 逻辑累计时间（定点数） |
| `s_fixedPlayTimeIgnored` | `FP` | `0x20` | 忽略/跳过的逻辑时间（定点数） |
| `s_fixedPlayTimeFloat` | `float` | `0x28` | 逻辑累计时间（浮点） |
| `s_randomImp` | `IBattleRandom` | `0x30` | 关键逻辑随机流 |
| `s_randomTrivial` | `IBattleRandom` | `0x38` | 非关键/表现随机流 |
| `s_battleUidCounter` | `uint` | `0x40` | 战斗全局唯一 ID 递增计数器（`GenNextUniqueId` 使用） |
| `s_deltaPlayTimeFP` | `FP` | `0x48` | 当前单步逻辑帧时间增量（定点数） |
| `s_buildCountInOneFrame` | `int` | `0x50` | 单帧部署计数 |
| `s_entityListPool` / `s_projectileListPool` / `s_tileListPool` / `s_gridListPool` | `ListPool<T>` | `0x58`..`0x70` | 临时集合池 |
| `s_searchGridSetPool`..`s_tileWeightQueuePool` | `TargetingCollectionPool<T>` | `0x78`..`0x98` | 索敌集合池 |

- **实例核心字段**：

| 字段名 | 类型 | 实例偏移 | 语义说明 |
|---|---|---:|---|
| `<playerSide>k__BackingField` | `PlayerSide` | `0x18` | 当前玩家方 |
| `m_delayToRecycleBuffContainer` | `ListDict<uint, List<ObjectPtr<Buff>>>` | `0x20` | 按目标帧/UID 延迟回收的 Buff 容器 |
| `_map` / `_scheduler` / `_factory` | `Map` / `Scheduler` / `BattleFactory` | `0x28` / `0x30` / `0x38` | 地图、波次调度器、对象工厂 |
| `m_modules` | `List<IBattleModule>` | `0x58` | 注册的战斗模块列表 |
| `m_eventPool` | `EventPool<BattleEvent>` | `0x60` | 战斗事件总线 |
| `m_objectManger` | `ObjectManager` | `0x78` | `BObject` 优先级调度管理器（原名拼写如此） |
| `m_buffPool` / `m_deckBuffPool` / `m_cachePointPool` | `ObjectPool<T>` | `0x90` / `0x98` / `0xA0` | Buff / 卡牌 Buff / 缓存点对象池 |
| `m_inactivePlayers` / `m_sortedActivePlayers` | `HashSet<PlayerSide>` / `List<PlayerSide>` | `0xA8` / `0xB0` | 非活跃/活跃玩家集 |
| `m_physicObjects` | `List<IPhysicObject>` | `0xD0` | 物理位移对象列表 |
| `m_logger` / `m_replayController` | `BattleLogger` / `ReplayController` | `0xE0` / `0xE8` | 操作日志与代理回放控制器 |
| `m_playerOpQueue` | `BattleController.PlayerOperationQueue` | `0x118` | 玩家操作队列 |
| `m_additionalFrame` | `bool` | `0x120` | 附加帧标记 |
| `m_fixedEventHandler` | `FixedEventHandler<IPtrObject>` | `0x128` | 帧内确定性排序事件处理器 |
| `m_coroutineSimulator` | `CoroutineSimulator` | `0x138` | 确定性逻辑协程模拟器 |
| `m_battleTweenMgr` | `BattleTweenMgr` | `0x158` | 战斗逻辑补间管理器 |
| `m_randomSeed` | `ObscuredInt` | `0x180` | 加密随机种子 |
| `m_tick` | `Action` | `0x1B8` | Tick 回调委托 |
| `m_physicManager` | `TPhysicManager` | `0x1D8` | 物理管理器 |
| `m_slowMotionReason` | `int` | `0x1F8` | 慢动作原因位/枚举计数 |
| `m_state` | `BattleController.State` | `0x228` | 当前战斗主状态 |
| `m_result` | `BattleController.GameResult` | `0x22C` | 战斗胜负结果 |
| `m_speedLevel` | `SpeedLevel` | `0x230` | 当前倍速等级 |
| `m_speedLevelSlowFlag` | `bool` | `0x234` | 倍速减速标记 |
| `m_pauseState` | `EnableStateWithKey<Consts.BattlePauseKey>` | `0x280` | 多源键控暂停状态 |
| `m_originTimeScale` | `float` | `0x288` | 原始 TimeScale |
| `m_realPlayTime` | `float` | `0x28C` | 真实游玩时间 |
| `m_timeDeltaNoEnemy` | `FP` | `0x290` | 无敌人累计时间 |
| `m_isAutoReplayOn` | `bool` | `0x2A8` | 代理作战开启状态 |

### 7.2 状态、倍速与暂停相关枚举

- **`BattleController.State`（`L386389`）**：`NONE = 0`、`INITED_BUT_NOT_START = 1`、`PLAYING = 2`、`FINISHED = 3`。
- **`BattleController.GameResult`（`L386400`）**：`NOT_YET = 0`、`WIN = 1`、`LOSE = 2`。
- **`SpeedLevel`（`L376969`）**：`SLOW_MOTION = 0`、`STANDARD = 1`、`FAST = 2`、`SUPER_FAST = 3`、`E_NUM = 4`；对应静态数组 `Consts.TIMESCALE_PER_SPEED_LEVELS`（`float[]`，`Consts` 静态偏移 `0x30`，`L376726`）。
- **`SlowMotionReason`（`L386363`）**：`NONE = 0`、`MENU_STATE = 1`、`DRAG_AND_PUT_DOWN_STATE = 2`、`DRAG_CAMERA = 3`、`SHOW_CARD = 4`、`CUSTOM_1 = 5`、`ENUM = 6`。
- **`Consts.BattlePauseKey`（`L376635`）**：`UI_CONTROLLER = 0`、`CANCEL_AUTO_BATTLE = 1`、`INTERNAL = 2`、`GAMEMODE_UI_CONTROLLER = 3`、`BOSSRUSH_MOVE_CAMERA = 4`、`UI_BRIDGE = 5`、`DIALOG_STATE = 6`、`AUTOCHESS_ROUND_BATTLE_SERVICE_INTERNAL = 7`、`SANDBOX_V3_UI = 8`、`ARK_DEX_SERVER_LOST = 9`、`ARK_DEX_CAPTURE_PAGE_DIALOG = 10`、`VASE_SELECT_CARD = 11`。

### 7.3 `ObjectManager` 与 `BObject` 字段布局（`L428272`, `L389536`）

- **`ObjectManager`**：
  - `private PriorityQueue<BObject> m_objects; // 0x10`
  - `private List<BObject> m_cachedList; // 0x18`
  - `private UnorderedArray<Projectile> <projectiles>k__BackingField; // 0x20`
- **`BObject`（继承自 `VisualObject`）**：
  - `private static uint s_globalCounter; // 0x0`
  - `private uint <instanceUid>k__BackingField; // 0x18`
  - `private SideType <side>k__BackingField; // 0x1C`
  - `private PlayerSide <playerSide>k__BackingField; // 0x20`
  - `private bool <inited>k__BackingField; // 0x24`
  - `private bool <borned>k__BackingField; // 0x25`
  - `private bool <isDisappeared>k__BackingField; // 0x26`
  - `private int m_prdCounter; // 0x28`
  - `private readonly List<RandomExtensions.IPRDRandomEntity> m_prdSubEntities; // 0x30`

---

## 8. 参考源码索引

| 章节 | 类与方法（2.8.01 RVA） | 机制要点 |
|---|---|---|
| §1 | `BattleController::FixedUpdate` (`0x65A9D0`)<br>`BattleController::Update` (`0x66BB50`)<br>`BattleController::LateUpdate` (`0x65CEE0`)<br>`BattleController::ManualFrameTick` (`0x65F710`)<br>`BattleController::.cctor` (`0x6765C0`) | Unity 物理固定步长入口，驱动 `OnTick`（类范围 `0x6502B0` ~ `0x67D170`，417 个非代理方法）<br>渲染帧入口，负责对象池预热与真实计时<br>Unity LateUpdate 入口<br>手动/步进式单帧推进入口<br>静态构造，初始化 `s_deltaPlayTimeFP` |
| §1 | `GlobalConsts::.cctor` (`0x6A40240`)<br>`Consts::.cctor` (`0x611F20`) | 初始化 `HALF_FIXED_DELTA_TIME_FP` (`+0x48`)<br>加载 `TIMESCALE_PER_SPEED_LEVELS` (`[0.2, 1, 2, 4]`) |
| §1 | `BattleController::StartGame` (`0x66A120`)<br>`BattleController::FinishGame` (`0x65A620`)<br>`BattleController::_DoFinishGame` (`0x66E250`)<br>`BattleController::_SwitchState` (`0x675970`)<br>`BattleController::ResetAll` (`0x6663D0`)<br>`BattleController::ClearRunTimeData` (`0x651B10`)<br>`BattleController::_ClearStaticVariables` (`0x66C8C0`) | 切换至 `PLAYING` 并启动战斗<br>结束战斗请求<br>执行战斗结算与状态切换<br>`BattleController.State` 状态迁移处理<br>战斗状态与对象重置<br>清理运行时数据<br>清理静态变量 |
| §1 | `BattleController::get_fixedFrameCnt` (`0x6791A0`)<br>`BattleController::get_fixedPlayTime` (`0x679230`)<br>`BattleController::get_userFixedPlayTime` (`0x67BFD0`)<br>`BattleController::get_deltaPlayTimeFP` (`0x678990`)<br>`BattleController::get_deltaPlayTime` (`0x678A20`)<br>`BattleController::ReqChangeDeltaTimeFPInStepMode` (`0x666340`)<br>`BattleController::RestoreDeltaTimeScale` (`0x667730`) | 读取逻辑帧计数 `s_fixedFrameCnt`<br>读取逻辑游玩时间<br>读取用户侧逻辑游玩时间<br>读取定点数步长 `s_deltaPlayTimeFP`<br>读取浮点步长<br>步进模式修改 `s_deltaPlayTimeFP`<br>恢复时间步长与倍率 |
| §1 | `BattleController::SetPaused` (`0x668310`)<br>`BattleController::_OnPauseToggled` (`0x6732F0`)<br>`BattleController::get_isPaused` (`0x67A3B0`)<br>`BattleController::get_isPausedOrNotPlaying` (`0x67A320`)<br>`BattleController::get_speedLevel` (`0x67BC30`)<br>`BattleController::set_speedLevel` (`0x67C9F0`)<br>`BattleController::_OnSpeedLevelChanged` (`0x6733D0`)<br>`BattleController::SetSlowMotion` (`0x668720`)<br>`BattleController::RevertSlowMotion` (`0x667800`)<br>`BattleController::get_inSlowMotion` (`0x679600`)<br>`BattleController::get_isDisableSlowMotion` (`0x679B90`)<br>`BattleController::get_timeScale` (`0x67BEC0`)<br>`BattleController::set_timeScale` (`0x67D0C0`)<br>`BattleController::SetTimeScale_DialogControllerOnly` (`0x668910`) | 按 `BattlePauseKey` 设置/解除暂停<br>暂停切换回调<br>查询当前是否暂停<br>查询是否暂停或非进行中<br>读取当前倍速等级<br>设置当前倍速等级<br>倍速变更处理（涉及 `Time.timeScale`）<br>置位慢动作原因并切至 `0.2x`<br>解除慢动作原因并恢复倍速<br>查询慢动作状态<br>查询是否禁用慢动作<br>读取内部 `timeScale`<br>设置内部 `timeScale`<br>剧情对话专用 `timeScale` 接口 |
| §2 / §5.3 | `BattleController::OnTick` (`0x662D60`)<br>`BattleController::_UpdateGameInfo` (`0x675FE0`)<br>`BattleController::_UpdatePlayerOrReplayInput` (`0x676100`)<br>`BattleController::TrigOrQueueFixedEntityEvent` (`0x66AE80`)<br>`BattleController::TrigOrQueueFixedPtrEvent` (`0x66B050`)<br>`FixedEventHandler<T>::QueueEvent` (`0x4BEBDF0`)<br>`FixedEventHandler<T>::_CompareEvent` (`0x4BEC0D0`)<br>`FixedEventHandler<T>::_DealPendingActions` (`0x4BEC1A0`) | 核心逻辑 Tick，严格按六阶段顺序推进<br>更新游戏累计时间与结算/倒计时检查<br>消费 `m_playerOpQueue` 或 `m_replayController`<br>帧内确定性排序实体事件入队/触发<br>帧内确定性排序指针事件入队/触发<br>跨对象延迟事件入队与协程挂接<br>四级确定性比较（`target`↑ / `secondaryCompUid`↑ / `thirdCompareWeight`↓ / `seqNum`↑）<br>阶段 6.1 排序消费并在末尾原地无条件清空队列 |
| §2 | `CoroutineSimulator::SimulateTick` (`0x691460`)<br>`CoroutineSimulator::StartCoroutine` (`0x6915E0`)<br>`BattleController::StartBattleCoroutine` (`0x669CA0`)<br>`BattleController::StopBattleCoroutine` (`0x66A580`)<br>`BattleController::StopAllBattleCoroutines` (`0x66A400`)<br>`BattleController::ResetCoroutineSimulator` (`0x666E80`) | 阶段 6.1 确定性逻辑协程步进（范围 `0x6913E0` ~ `0x691A60`）<br>启动战斗逻辑协程<br>托管启动战斗协程<br>停止指定战斗协程<br>停止全部战斗协程<br>重置协程模拟器 |
| §3 | `Entity::OnTick` (`0x73E3F0`)<br>`Entity::OnRecycle` (`0x73D4B0`)<br>`Entity::FinishMe` (`0x736BA0`) | 单实体 7 步帧更新与 `isAlive` 提前返回<br>实体对象池回收钩子<br>击杀/终止时调用 `StateMachine.Stop()` 并置 `isAlive = false` |
| §3 | `Unit::OnAllocate` (`0xB450D0`)<br>`Unit::OnRecycle` (`0xB466F0`)<br>`Unit::OnTick` (`0xB47380`)<br>`Unit::OnLateTick` (`0xB46280`)<br>`Character::OnRecycle` (`0xABEFC0`)<br>`Character::OnTick` (`0xABF770`)<br>`Enemy::OnRecycle` (`0xAEB790`)<br>`Enemy::OnTick` (`0xAEC3E0`)<br>`Projectile::OnAllocate` (`0x96E030`)<br>`Projectile::OnRecycle` (`0x96F0F0`)<br>`Projectile::OnTick` (`0x96F170`)<br>`PreviewCursor::OnRecycle` (`0xB7D860`)<br>`PreviewCursor::OnTick` (`0xB7D8F0`) | `Unit` 分配钩子<br>`Unit` 回收钩子<br>`Unit` 逻辑更新<br>`Unit` 阶段 6.3 延迟更新<br>`Character` 回收钩子<br>`Character` 逻辑更新<br>`Enemy` 回收钩子<br>`Enemy` 逻辑更新<br>`Projectile` 分配钩子<br>`Projectile` 回收钩子<br>`Projectile` 逻辑更新<br>`PreviewCursor` 回收钩子<br>`PreviewCursor` 逻辑更新 |
| §4 | `ObjectManager::.ctor` (`0x95BC50`)<br>`ObjectManager::Register` (`0x95BA10`)<br>`ObjectManager::Unregister` (`0x95BB30`)<br>`ObjectManager::Clear` (`0x95B4C0`)<br>`ObjectManager::OnFixedUpdate` (`0x95B5B0`)<br>`ObjectManager::OnLateFixedUpdate` (`0x95B7E0`)<br>`BattleController::RegisterBObject` (`0x665840`)<br>`BattleController::UnregisterBObject` (`0x66B880`) | 初始化 `m_objects`、`m_cachedList`、`projectiles`<br>向优先级队列注册对象<br>从优先级队列移除对象<br>清空管理容器<br>生成 `m_cachedList` 快照并驱动 `OnTick`<br>生成快照并驱动 `OnLateTick`<br>委托 `ObjectManager` 注册对象<br>委托 `ObjectManager` 注销对象 |
| §4 | `PriorityQueue<object>::Add` (`0x54E3110`)<br>`PriorityQueue<object>::Remove` (`0x54E4A30`)<br>`BObject::CompareTo(BObject)` (`0x6B5ED0`)<br>`BObject::CompareTo(object)` (`0x6B5F60`)<br>`BObject::get_priority` (`0x6B69E0`)<br>`BattleController::GenNextUniqueId` (`0x65AED0`) | 有序 `List` 插入排序实现<br>直接 `List.Remove` 移除<br>仅按 `instanceUid` (`+0x18`) 无符号升序比较（Slot 17）<br>对象比较重载（Slot 18）<br>虚优先级属性（Slot 23，未见子类重写）<br>自增 `s_battleUidCounter` 生成全局 UID |
| §4 | `BObject::Born` (`0x6B5E90`)<br>`BObject::SetDisappeared` (`0x6B6550`)<br>`BObject::PreInit` (`0x6B63A0`)<br>`BObject::Init` (`0x6B61D0`)<br>`BObject::Reset` (`0x6B6500`)<br>`BObject::DestroyMe()` (`0x6B6130`)<br>`BObject::DestroyMe(float)` (`0x6B6080`)<br>`BObject::OnAllocate` (`0x6B6260`)<br>`BObject::OnRecycle` (`0x6B6340`)<br>`BObject::OnTick` / `OnLateTick` (`0x527F60`)<br>`BObject::OnDisappearChanged` (`0x6B6310`) | 标记出生并回调 `OnBorn`（Slot 24；类范围 `0x6B5E30` ~ `0x6B6A10`）<br>切换消失状态<br>预初始化阵营信息<br>初始化位置与朝向<br>重置对象状态<br>立即触发销毁/回收<br>延迟触发销毁/回收<br>`IReusable` 对象池分配钩子（Slot 25）<br>`IReusable` 对象池回收钩子（Slot 26）<br>空虚方法（Slot 27/28；`OnReset`..`OnBeforeDisappearChanged` 同）<br>消失状态变更回调（Slot 34） |
| §4 | `Buff::OnAllocate` (`0x6C2340`)<br>`Buff::OnRecycle` (`0x6C6A80`)<br>`Buff::OnTick` (`0x6C75A0`)<br>`Buff::OnLateTick` (`0x6C4E40`)<br>`BattleController::RecycleBuffNextFrame` (`0x665470`)<br>`BattleController::_UpdateDelayToRecycleBuffContainer` (`0x675CC0`)<br>`BattleController::_RecycleBuffContainerImmediatelly` (`0x674990`)<br>`ObjectPool<T>::Allocate` / `Recycle` / `Reset` (`0x5488070` ~ `0x5489CD0`) | Buff 分配钩子（Slot 15）<br>Buff 回收钩子（Slot 16）<br>Buff 逻辑更新（`protected`）<br>Buff 延迟更新（`protected`）<br>登记 Buff 至延迟回收容器<br>阶段 5 按 `fixedFrameCnt` 清理延迟回收 Buff<br>立即清空回收 Buff 容器<br>通用对象池泛型实例 |
| §5 | `PeriodicTimer::Update` (`0x1E4AD70`)<br>`PeriodicTimer::Next` (`0x1E4A6F0`)<br>`PeriodicTimer::get_isReady` (`0x1E4AF50`)<br>`PeriodicTimer::ResetButKeepProgress` (`0x1E4A810`) | `PeriodicTimer` 扣减并归零钳制<br>重置为满周期<br>`MathUtil.IsZero` 就绪判定<br>按比例保留进度重置 |
| §5 | `PrecisePeriodicTimer::Update` (`0x1E4BA40`)<br>`PrecisePeriodicTimer::Next` (`0x1E4B870`)<br>`PrecisePeriodicTimer::get_isReady` (`0x1E4BB90`) | `PrecisePeriodicTimer` 保留负溢出扣减<br>执行 `rem += period` 结转余数<br>`MathUtil.LE` 容差就绪判定 |
| §5 | `BattleController::PlayerOp_Spawn` (`0x664D60`)<br>`BattleController::PlayerOp_Withdraw` (`0x6651D0`)<br>`BattleController::PlayerOp_TrigSkill` (`0x664E80`)<br>`PlayerOperationQueue::AppendSpawn` (`0x6D27B0`)<br>`PlayerOperationQueue::Drain` (`0x6D2C00`)<br>`PlayerOperationQueue::_DoExecuteOperation` (`0x6D2E70`)<br>`ReplayController::Tick` (`0x692530`)<br>`ReplayController::Cancel` (`0x6924A0`) | 玩家部署操作入口<br>玩家撤退操作入口<br>玩家开启技能操作入口<br>暂停时绕过队列直接同步执行或入队（队列类范围 `0x6D27B0` ~ `0x6D3040`）<br>阶段 4 FIFO 全量出队执行<br>实际扣费与生成执行体<br>阶段 4 代理作战日志回放<br>取消代理作战回放（范围 `0x6924A0` ~ `0x693180`） |
