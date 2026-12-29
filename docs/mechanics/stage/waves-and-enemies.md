# 波次调度、敌人组与胜负

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [代理指挥与操作录制](./auto-replay.md) · [关卡脚本、演出控制与全局事件总线](./level-script-and-opera.md) · [费用、待部署区与再部署](./cost-and-deck.md) · [全局 Buff、环境系统与符文](./global-buff-and-runes.md) · [集成战略（肉鸽）战前管线](./roguelike-pipeline.md) · [地图地块、SPFA 寻路与多层地图](../map/map-and-pathfinding.md) · [帧循环与单帧执行顺序](../engine/frame-loop.md) · [实体与状态机](../unit/entity-and-states.md)

关卡出怪与胜负终局由 `SchedulerDriver` / `Scheduler` 四层波次调度框架（`Waves → Fragments → Actions → Triggers/Checkpoints`）、战前随机敌人组预处理器（`SchedulerPreprocessor`）、隐藏敌人组（`hiddenGroup`）注入与仲裁机制、动态分支波次（`Branches`）以及目标生命与胜负终局判定链共同构成。

![关卡随机敌人组预处理、隐藏组过滤时序与波次分支调度概览](../diagrams/stage-enemy-groups-and-maps.svg)

---

## 1. 波次调度框架、时间轴与路径检查点

### 1.1 `LevelData` 四层刷怪结构与调度器体系

`LevelData` 将整局刷怪与脚本触发组织为四层结构（Waves → Fragments → Actions → Triggers/Checkpoints），由 `Torappu.Battle.SchedulerDriver`（持有主调度器 `m_mainScheduler` `+0x18`、`MAIN_SCHEDULER_IDX = -1`，以及多子调度器容器 `m_subSchedulers` `+0x20` `ListDict<int, SchedulerWrapper>`）基于 `CoroutineSimulator` 驱动各个 `Torappu.Battle.Scheduler`。存在多子场景或多层地图独立调度器时（如生息演算 V3 的 `LevelData.SubLevelInfo`），`SchedulerDriver.GetSchedulerWrapper(MapLayer)` 支持按 `MapLayer` 检索独立调度器；当 `subIndex > 0` 时，`Scheduler.Init` 将 `m_spawnedEnemiesCnt` 按 `SUBSCHEDULER_SPAWN_COUNT_FACTOR = 65536` 因子编码初始化为 `(uint)subIndex << 16`，避免多调度器间的敌方编号冲突。

在启停调度方面，`SchedulerDriver.OnGameStart`（`0x9BA940`）校验 `gameMode.doDefaultSchedule == true` 时，仅自动启动主调度器 `m_mainScheduler`（置 `state = Running (1)`、记录 `startFrameCnt = fixedFrameCnt` 并调用 `Scheduler.DoSchedule(mapLayer)`），不会自动启动 `m_subSchedulers` 中的子调度器；各子调度器须由玩法模式或脚本显式调用 `DoScheduleSub`（`0x9B9B70`）或 `DoScheduleSubAll`（`0x9B9A00`）启动。停止协程时，`StopMainSchedulerCoroutines`（`0x9BB330`）在终止主调度器战斗协程后会显式将 `m_mainScheduler.state` 复位为 `NotStarted (0)`；而 `StopSubSchedulerCoroutines`（`0x9BB3B0`）与 `StopAllSubSchedulerCoroutines`（`0x9BB180`）仅停止子调度器协程，**不将 `wrapper.state` 复位为 `NotStarted (0)`**，使已停止的子调度器继续保留此前的 `Running (1)` 或 `Finished (2)` 状态（进而影响 `GetSchedulerStartFrame`、`FinishAllSchedulerCurrentWave`、`_IsAllFinished()` 及 `OnGameOver` 后的状态读取）。

在多层地图（`m_gameMode.isMultiLayerMap == true`）下，`BattleController.scheduler` 属性经 `_GetScheduler`（`0x66F470`）按执行上下文动态路由子调度器：首先窥视上下文栈 `m_context.entityStack.Peek()`，栈顶实体非空时取 `entity.mapLayer`，栈空时取当前视角层 `BattleController.currentLayer`，再通过 `SchedulerDriver.GetSchedulerWrapper(layer)` 返回对应层的子调度器；若非多层地图或对应层无子调度器包装器，则回退返回 `mainScheduler`。由此，在实体动作或 Buff 回调栈内读取 `BattleController.scheduler` 会指向该实体所属层的子调度器，而在无实体上下文中则随当前视角层切换。

```text
LevelData
 ├── waves: WaveData[]                (preDelay, postDelay, maxTimeWaitingForNextWave, advancedWaveTag)
 │    └── fragments: FragmentData[]   (preDelay)
 │         └── actions: ActionData[]  (actionType, key, count, preDelay, interval, routeIndex,
 │                                     blockFragment, dontBlockWave, forceBlockWaveInBranch,
 │                                     hiddenGroup, randomSpawnGroupKey/PackKey, notCountInTotal)
 │              └── triggers/events   (脚本事件 BATTLE_EVENTS / 预置单位触发 / 路点 Checkpoint)
 └── branches: ListDict<string, BranchData>
      └── phases: PhaseData[]         (preDelay, actions[])
```

#### `ActionData.ActionType` 全部 14 类动作（`L177215`）

| 枚举值 | 数值 | 语义说明 |
|---|---:|---|
| `SPAWN` | `0` | 按 `count` 与 `interval` 生成敌军 |
| `PREVIEW_CURSOR` | `1` | 生成路径预览指示光标（`PREVIEW_CURSOR_COUNT = 2`, `PRE_DELAY = 3`, `INTERVAL = 0.3`） |
| `STORY` | `2` | 触发剧情演出 |
| `TUTORIAL` | `3` | 触发教学引导 |
| `PLAY_BGM` | `4` | 切换战斗背景音乐 |
| `DISPLAY_ENEMY_INFO` | `5` | 弹出新敌人介绍面板 |
| `ACTIVATE_PREDEFINED` | `6` | 激活预置干员或装置 |
| `PLAY_OPERA` | `7` | 播放关卡演出 |
| `TRIGGER_PREDEFINED` | `8` | 触发预置单位技能 |
| `BATTLE_EVENTS` | `9` | 派发关卡战斗脚本事件 |
| `WITHDRAW_PREDEFINED` | `10` | 撤回预置干员或装置 |
| `DIALOG` | `11` | 触发对话气泡 |
| `SHOW_ALL_HIDDEN_CARDS` | `12` | 揭示全部隐藏手牌 |
| `EMPTY` | `13` | 空占位动作（`E_NUM = 14`） |

- **预置单位波次撤回（`WITHDRAW_PREDEFINED = 10`）**：通过 `BattleController.WithdrawPredefinedInstByAlias`（`0x66BE20`）依次扫描 `m_predefines` 中的 `characterInsts` 与 `tokenInsts`（`characterInsts` 优先），按 `GetAliasId()` 命中首个匹配项即截断循环，转调 `_WithdrawPredefinedCharacter`（`0x676480`）并**恒返回 `true`**。`_WithdrawPredefinedCharacter` 仅按初始配置静态格 `map[slot.position (+0x80)]` 检索当前格上单位，并要求同时满足 `char != null && char.id == slot.inst.characterKey && char.isBuiltPredefined == true`（若预置单位已因位移、重部署或未回写坐标的随机落点离开初始格，撤回静默失效）；命中后直接调用 `Entity.FinishWithNoReason`（原因码 `FinishReason.NONE = 0`），不走 `Character.Withdraw`，无部署费用返还亦无撤退音效。

#### `ActionData` 内联分组与控制字段布局

`LevelData` 中不存在独立的顶层 `RandomSpawnGroup` 或 `RandomSpawnGroupPack` 配置结构，全部随机分组、打包联动、隐藏组与波次阻塞控制字段均内联定义在 `LevelData.WaveData.FragmentData.ActionData`（[dump.cs](../assets/il2cpp/dump.cs) `L177262`–`L177310`）中：

| 偏移 | 类型与字段名 | 语义说明 |
|---:|---|---|
| `+0x10` / `+0x18` | `ActionType actionType` / `string key` | 动作类型（`SPAWN=0`、`ACTIVATE_PREDEFINED=6`、`EMPTY=13` 等）与敌人/装置/事件键名 |
| `+0x38` | `string hiddenGroup` | 所属隐藏敌人组名；为 `null` 时表示常规无条件动作 |
| `+0x40` | `string randomSpawnGroupKey` | 随机出怪组键名；同波次同片段内同键动作构成一个互斥抽签池 |
| `+0x48` | `string randomSpawnGroupPackKey` | 随机出怪打包键名；用于将同片段内多个关联动作绑定为整体进退 |
| `+0x50` / `+0x54` | `RandomType randomType` / `RefreshType refreshType` | 随机与刷新频率（`ALWAYS=0`、`PER_DAY=1`、`NEVER=2`、`PER_SETTLE_DAY=3`、`PER_SEASON=4`） |
| `+0x58` | `int weight` | 随机抽签权重（实现 `IItemWithWeight.get_weightValue()`） |
| `+0x5C` / `+0x5D` | `bool dontBlockWave` / `bool forceBlockWaveInBranch` | 不阻塞当前主波次推进 / 在分支阶段中强制阻塞波次完成 |
| `+0x5E` / `+0x5F` | `bool isValid` / `bool notCountInTotal` | 动作有效标志 / 不计入关卡预期敌方总数 `totalEnemiesCnt` |
| `+0x68` | `LevelData.ActionID actionId` | 唯一动作坐标结构（`subSchedulerI +0x0`、`waveI +0x4`、`fragI +0x8`、`actionI +0xC`） |

### 1.2 波次时间轴推进、跳波与插件钩子

- **主调度循环**：`Scheduler._DoSchedule`（`<_DoSchedule>d__119.MoveNext`）依次遍历 `m_waves`，每个波次由 `_DealWave` 协同 `Scheduler.DefaultWaveHandler` 执行：
  1. `WaitForPredelay`：等待 `wave.preDelay`，记录 `m_waveStartTime`；
  2. `_DealFragment`：依次等待 `fragment.preDelay`、记录 `m_fragmentStartTime`，通过 `_DealAction` 将有效动作展开为按 `timeOffset` 排序的 `m_actionQueue`，由 `ExecuteActionQueue` 按相对时间依次启动动作协程（`m_actionExecutors`）；
  3. **自动预览派生（`Scheduler._DealAction`）**：`PREVIEW_CURSOR(1)` 硬编码 `count = 2, interval = 0.3f`；对 `SPAWN(0)` 扣除敌人 `advanceSpawnTime`（钳制 `>= 0`），若开启 `autoPreviewRoute` 则在 `t - 3.0f` 自动派生红线预览，若开启 `autoDisplayEnemyInfo` 则在 `t` 派生 `DISPLAY_ENEMY_INFO(5)`；
  4. `WaitForPostDelay`：波次后等待，受 `wave.postDelay`、`maxTimeWaitingForNextWave` 与阻塞敌人存活状态控制。
- **波次跳波判定（`_DealWave` & `_CheckWaveNotFinish`）**：
  - `_DealWave` 依次执行全部 `Fragment`（或在 `m_skipCurrentWave` 置位时提前跳出）；
  - 若 `wave.maxTimeWaitingForNextWave >= 0`，协程执行 `AsyncUtil.WaitWhileForFixedSeconds(_CheckWaveNotFinish, maxTimeWaitingForNextWave)`——**波次阻塞敌人清空或超时任一先达成即立即进入下一波**；
  - 若 `< 0`，执行 `AsyncUtil.WaitWhileFixed(_CheckWaveNotFinish)` 无限等待清场；
  - `_CheckWaveNotFinish` 核心判定 `m_managedWaveEnemies.Count > 0`（并允许 `gameMode.TryHookCheckWaveNotFinish` 覆写）；完成后清空 `m_managedWaveEnemies`、触发 `OnWaveWillFinish` 并等待 `postDelay`。
- **波次插件钩子（`Scheduler.IWavePlugin`）**：允许外部系统（如 `DialogController`、`Act1VaseManager`）在开战前（`WaveBeforeBattle`）与所有波次结束后（`WaveAfterBattle`）插入额外波次协程。

### 1.3 路径检查点（`CheckpointType`）与调度快照

- **检查点类型（`CheckpointType`，`L177763`）**：
  - `MOVE (0)`、`PATROL_MOVE (8)`、`MAP_OFFSET_MOVE (10)`：路径移动与巡逻；
  - `WAIT_FOR_SECONDS (1)`：局部等待固定秒数（`BasicCursor.Checkpoint`）；
  - `WAIT_FOR_PLAY_TIME (2)`：等待全局逻辑时间 `BattleController.fixedPlayTime` 达到 `time`（`WaitForPlayTimeCheckpoint`）；
  - `WAIT_CURRENT_FRAGMENT_TIME (3)`：等待当前 Fragment 经过时间达到 `time`（`WaitCurrentFragmentTimeCheckpoint`）；
  - `WAIT_CURRENT_WAVE_TIME (4)`：等待当前 Wave 经过时间达到 `time`（`WaitCurrentWaveTimeCheckpoint`）；
  - `DISAPPEAR (5)` / `APPEAR_AT_POS (6)`：钻地/瞬移消失与现身；
  - `ALERT (7)`：进点红门预警；
  - `WAIT_BOSSRUSH_WAVE (9)`：BossRush 模式等待指定波次（`WaitBossrushWaveCheckPoint`）；
  - `INVALID (11)`：无效占位。
- **调度快照（`Scheduler.TakeSnapshot`）**：敌人在创建时调用 `Scheduler.TakeSnapshot()` 记录 `SchedulerSnapshot`（`waveStartTime`、`fragmentStartTime`、`actionStartTime`、`mapLayer`），供 `WAIT_CURRENT_WAVE_TIME` 与 `WAIT_CURRENT_FRAGMENT_TIME` 精确比对时间轴。
- **对话期逻辑帧时间剔除（`DefaultGameMode.IgnoreFixedPlayTimeStatistics`）**：常规模式下该方法（`0xCE7250`）直接返回 `BattleController.instance.dialogController.isPlaying`；战中对话播放期间推进的逻辑帧时间会计入 `s_fixedPlayTimeIgnored`（从 `userFixedPlayTime` 中扣除，而 `s_fixedPlayTime` 仍照常累加）。

---

## 2. 随机敌人组（`randomSpawnGroupKey` / `PackKey`）预处理体系

### 2.1 `SchedulerPreprocessor` 派生体系

主波次中的随机出怪组在开战初始化阶段由 `Scheduler.SchedulerPreprocessor` 子类完成抽签与删减。不同游戏模式通过 `IGameMode.GetSchedulerPreprocessor()` 与 `GetSubLevelSchedulerPreprocessor(int subIndex)` 选择对应的预处理器（`DefaultGameMode.GetSchedulerPreprocessor` `0xCE6B60` 与 `DefaultGameMode.GetSubLevelSchedulerPreprocessor` `0xCE6BF0` 默认均返回空的 `Scheduler.DefaultSchedulerPreprocessor`，后者忽略 `subIndex`；随机组等预处理器由具体玩法模式覆写提供）：

```text
Scheduler.SchedulerPreprocessor (abstract, DoPreprocess)
├── Scheduler.DefaultSchedulerPreprocessor          // 空实现（仅保留热更委托检查）
│   ├── RandomGroupSchedulerPreprocessor            // 常规随机组抽签 + PackKey 联动删减 + 空键清理
│   │   └── RacingSchedulerPreprocessor             // 竞速模式特化
│   └── DataDrivenRandomSchedulerPreprocessor       // 应用服务端/外部持久化随机结果与击杀扣减
├── RoguelikeSchedulerPreprocessor                  // 集成战略初版：宝箱怪/金币陷阱配额 + 随机组抽签
│   └── Roguelike2SchedulerPreprocessor             // 集成战略二代及后续：增加 PackKey 联动删减与残局击杀扣减
│       └── RoguelikeDuelSchedulerPreprocessor      // 集成战略对决模式特化
├── CooperatePreProcessor                           // 联机/协作模式替身波次随机替换
├── FootballCupPreProcessor                         // 踢球模式波次与点球阶段预处理
└── BossRushSchedulerPreprocessor                   // 引航者试炼多场波次合成
```

### 2.2 随机组抽签、物理删减与 `PackKey` 联动机制

1. **通用随机抽签与删减（`RandomGroupSchedulerPreprocessor.DoPreprocess`）**：
   - **候选收集**：三重循环遍历 `waves[w].fragments[f].actions[a]`，仅收集同时满足 `actionType ∈ {SPAWN(0), ACTIVATE_PREDEFINED(6), EMPTY(13)}` 且 `!string.IsNullOrEmpty(randomSpawnGroupKey)` 的动作。以 `RandomGroupKey(waveIndex, fragIndex, randomKey)` 为键，构造 `RandomActionPtr`（记录 `packKey`、`actionIndex`、`weight`、`isEmpty = string.IsNullOrEmpty(action.key)` 与 `order`）存入 `m_randomActionGroups`。
   - **加权抽签**：遍历 `m_randomActionGroups` 的每一组列表，通过 `BattleController.get_randomImp()` 调用 `IBattleRandom.UniformWithWeight<RandomActionPtr>` 抽取中签项。仅当 `picked != null && !picked.isEmpty` 时将中签项移出待删列表；若抽中 `isEmpty == true`（如 `ActionType.EMPTY` 或空 `key` 占位），则中签项保留在待删列表中与落选项一并删除。全部待删项压入 `PriorityQueue<RandomActionPtr> m_actionsToDelete`。
   - **倒序物理删减与 `PackKey` 整包连坐**：倒序遍历 `wave` 与 `fragment`，按 `actionIndex` 从大到小弹出 `m_actionsToDelete` 并对动作列表执行 `RemoveAt`。每删除一个 `packKey` 非空的动作，即将其 `packKey` 记录至 `HashSet<string> m_actionPacksToDelete`。当前 Fragment 的待删队列弹出完毕后，只要 `m_actionPacksToDelete` 非空，便倒序扫描同 Fragment 剩余的全部动作，凡 `randomSpawnGroupPackKey` 命中 `m_actionPacksToDelete` 的条目一律 `RemoveAt` 物理删除（即使该条目本身未设置 `randomSpawnGroupKey` 也会随所属包一并删除），最后写回 `fragment.actions`。
   - **末尾空键清理**：再次遍历所有 `Wave` 与 `Fragment`，将 `string.IsNullOrEmpty(action.key)` 的动作全部删除。
2. **集成战略预处理器差异（`RoguelikeSchedulerPreprocessor` vs `Roguelike2SchedulerPreprocessor`）**：
   - **`RoguelikeSchedulerPreprocessor`**：使用独立随机流 `RoguelikeGameMode.get_randomRogueScheduler()`。收集阶段额外识别 `CheckIsMimicEnemy(action.key)` 与 `CheckIsGoldTrap(GetPredefinedTokenKey(...))`，按组累加 `totalWeight` 至 `m_mimicEnemyGroups` 与 `m_mimicTrapGroups`。配额阶段按 `m_retainData.mimicEnemyCnt` 与 `goldTrapCnt` 以组总权重不放回抽取保留组，再按 `retainFlag` 过滤同组内的冲突条目（`EMPTY(13)` 保持初始 `retainFlag = 1` 不被提前踢除）。该类**不执行 `m_actionPacksToDelete` 整包连坐删除**，也无末尾空键全图扫除循环。
   - **`Roguelike2SchedulerPreprocessor`**：在父类基础上新增 `m_rogue2TrapGroups`（`CheckIsRogue2GoldTrap`）按特定装置键配额筛选；在物理删减阶段补齐了 **`m_actionPacksToDelete`（`+0x60`）同 Fragment 整包联动删除**；并在抽签删减结束后依次调用 `_InitValidation`（为有效动作赋予 `actionId = (0, waveIdx, fragIdx, actionIdx)`）与 `_ProcessActionSingleCountViaInputResults`（读取 `battleManager.battleSnapshot` 中的 `[wave, frag, action, killedCount]` 四元组，对 `SPAWN(0)` 与 `ACTIVATE_PREDEFINED(6)` 执行 `action.count -= killedCount; action.isValid = (action.count > 0)`，实现残局继承扣减）。
3. **数据驱动持久化预处理器（`DataDrivenRandomSchedulerPreprocessor`）**：
   - 不自行执行随机抽签，而是按外部或服务端保存的快照依次执行：`_InitValidation`（全量置 `isValid = true` 并赋 `actionId`）→ `_ProcessValidActionsViaInputResults`（核对 `m_validActionResults`，通过 `m_validActionPackKeys` 执行 Pack 正向保留）→ `_ProcessActionSingleCountViaInputResults`（按 `ActionID` 扣减已击杀数）→ `_ProcessActionCountViaInputResults`（按同名 `key` 限额 `m_actionRemainCount` 扣减）→ `_ProcessEmptyActionKeys`（空键置无效）→ `_DeleteInvalidActions`（倒序物理 `RemoveAt`）。
4. **分支阶段内随机出怪（`LevelData.BranchData.PhaseData.FetchActionsWithRandomSpawn`）**：
   - 分支波次不在开战预处理器中静态删减，而是在 `_DealBranchPhase` 每次触发时传入 `refreshResult = true` 运行时抽签：先将含 `randomSpawnGroupKey` 或仅含 `randomSpawnGroupPackKey` 的动作置 `isValid = false`，经 `get_randomActionGroups` 按 `randomSpawnGroupKey` 聚合（不筛选 `actionType`），对每组调用 `RandomUtil.UniformWithWeight<ActionData>` 抽中 1 项置 `isValid = true` 并将其非空 `packKey` 记入 `m_validActionPackKeys`，最后收集所有有效动作及命中 `m_validActionPackKeys` 的关联动作。由于不物理删除 `phase.actions`，循环触发分支（`isLoop = true`）时每次都会基于完整权重池重新抽签。

| 预处理器 / 抽签入口 | 随机来源与删除方式 | `PackKey` 联动 | 特殊扩展能力 |
|---|---|---|---|
| `RandomGroupSchedulerPreprocessor` | `BattleController.randomImp`，倒序 `RemoveAt` | 反向连坐删除（`m_actionPacksToDelete`） | 末尾全图清理空 `key` 动作 |
| `RoguelikeSchedulerPreprocessor` | `RoguelikeGameMode.randomRogueScheduler`，倒序 `RemoveAt` | 无 | `m_mimicEnemyGroups` / `m_mimicTrapGroups` 配额抽取 |
| `Roguelike2SchedulerPreprocessor` | `RoguelikeGameMode.randomRogueScheduler`，倒序 `RemoveAt` | 反向连坐删除（`m_actionPacksToDelete`） | `m_rogue2TrapGroups` 配额 + `battleSnapshot` 单动作击杀扣减 |
| `DataDrivenRandomSchedulerPreprocessor` | 外部结果 `m_validActionResults`，倒序 `RemoveAt` | 正向保留（`m_validActionPackKeys`） | 单动作击杀扣减 + 同名动作总限额扣减 |
| `PhaseData.FetchActionsWithRandomSpawn` | `RandomUtil.UniformWithWeight`，仅改 `isValid` 不删数组 | 正向保留（`m_validActionPackKeys`） | 支持分支 `isLoop` 每次重新按全池抽签 |

---

## 3. 隐藏敌人组（`hiddenGroup`）注入、仲裁与权重占位效应

### 3.1 `hiddenGroup` 注入链路与集合仲裁

`Scheduler` 使用字符串集合 `ListSet<string> m_enabledHiddenGroups`（`+0xD8`）维护当前启用的隐藏敌人组（该结构与演出系统的位掩码字段 `Torappu.Arkvent.UnitSystem.PresentationModification.m_hiddenGroups` 无关）。启用与禁用列表由常规符文管线与集成战略藏品管线共同汇入：

1. **关卡词条 / 突袭 / 合约注入（`Torappu.Battle.Runes.Internal`）**：
   - `LHiddenGroupEnable.PreprocessLevelData`（键名 `level_hidden_group_enable`）：读取黑板 `"key"`，写入 `Rune.RuneLevelExtraOutput.enabledHiddenGroups`（`+0x30`）；
   - `LHiddenGroupDisable.PreprocessLevelData`（键名 `level_hidden_group_disable`）：读取黑板 `"key"`，写入 `Rune.RuneLevelExtraOutput.disabledHiddenGroups`（`+0x38`）。
2. **集成战略注入（`Torappu.Battle.Roguelike`）**：
   - `RoguelikeBattleManager.Init` 遍历 `outerBuffs`、`extraBuffs` 与 `relicBuffs` 三路输入，先经 `RoguelikeRelicValidator.Verify` 与 `_ValidateEventType` 校验节点条件：
     - 若黑板存在 `"validator.roguelike_event_type"`，要求 `input.meta.spZoneNodeType == 0` 且配置值等于 `input.meta.nodeTypeString`；
     - 否则若存在 `"validator.roguelike_sky_zone_event_type"`，要求 `input.meta.spZoneNodeType == 1` 且配置值等于 `input.meta.nodeTypeString`；
     - 两者均未配置时默认放行。
   - 校验通过后经 `_CreateInternal` 实例化对应的 `BasicLevelRelic` 子类：
     - `Roguelike.Internal.LHiddenGroupEnable.Preprocess`：读取 `"key"` 加入 `m_enabledHiddenGroups`（`+0x38`）；
     - `Roguelike.Internal.LHiddenGroupEnableByLayer.Preprocess`：按前缀 `"group."` 生成子黑板，执行循环 `for (int i = 1; i <= stackLayer; i++)`，**累加启用** `"group.1"` 至 `"group.<stackLayer>"` 对应的全部隐藏组；
     - `Roguelike.Internal.LHiddenGroupDisable.Preprocess`：读取 `"key"` 加入 `m_disabledHiddenGroups`（`+0x40`）。
   - 随后由 `RoguelikeGameMode.PostprocessRuneExtraData` 将肉鸽管理器的启用与禁用列表并入 `RuneLevelExtraOutput`。
3. **集合优先级仲裁（`Scheduler.Init`）**：
   `Scheduler.Init` 对 `m_enabledHiddenGroups` 严格按三步顺序执行：

   ```text
   1. m_enabledHiddenGroups.Clear()
   2. if (enabledHiddenGroups != null) m_enabledHiddenGroups.AddRange(enabledHiddenGroups)
   3. m_enabledHiddenGroups.RemoveRange(disabledHiddenGroups)
   ```

   由于禁用集合在最后执行移除，**`disabledHiddenGroups` 的优先级严格高于 `enabledHiddenGroups`**。当关卡原生符文与外部藏品或词条同时对同一隐藏组声明启用与禁用时，禁用生效。

### 3.2 运行时过滤与定向敌方符文筛选

- **动作放行判定（`Scheduler.CheckActionEnabled`）**：在开局计算预期敌人数 `Scheduler.CalculateStates`、主波次执行 `_DealFragment` 以及分支执行 `_DealBranchPhase` 时，均会逐条调用 `CheckActionEnabled(actionData)`。该函数首先执行指针判空 `actionData.hiddenGroup == null`（`+0x38 == 0`），为 `null` 时直接返回 `true`；非 `null` 时返回 `m_enabledHiddenGroups.Contains(actionData.hiddenGroup)`。由于采用引用判空而非 `string.IsNullOrEmpty`，若配置中显式写入空字符串 `""` 且未加入启用集合，将走 `Contains("")` 判定并返回 `false`。
- **敌方隐藏组定向强化（`Rune.Verify(Enemy, EnemyData)`）**：`RuneData.Selector.enemyActionHiddenGroupFilter`（`+0x48`）允许符文仅对特定隐藏组刷出的敌人施加属性或能力修改。校验时函数读取 `enemy.options.actionData.hiddenGroup`（即 `Enemy.Options + 0x20 -> ActionData + 0x38`，而非 `Enemy.Options.hiddenGroupKey + 0x10`）；当 `actionData == null` 或 `string.IsNullOrEmpty(actionData.hiddenGroup)` 时返回 `false`，否则检查 `enemyActionHiddenGroupFilter.Contains(actionData.hiddenGroup)`。

### 3.3 执行时序：随机组抽签早于隐藏组过滤（未激活隐藏组的权重占位效应）

在 `SchedulerDriver._InitScheduler` 的初始化管线中，随机组预处理与隐藏组初始化存在严格的先后次序：

```text
SchedulerDriver._InitScheduler
  1. preprocessor.DoPreprocess(levelData, subIndex)   // 随机组加权抽签 + 物理 RemoveAt（无 hiddenGroup 参数）
  2. gameMode.PreprocessLevelWithScheduler(levelData, subIndex)
  3. gameMode.CreateWaveHandler(scheduler)
  4. scheduler.Init(..., enabledHiddenGroups, disabledHiddenGroups)
       ├── 写入 m_enabledHiddenGroups（先 AddRange 后 RemoveRange）
       └── CalculateStates(levelData) → CheckActionEnabled(action)
  5. 运行时 _DealFragment / _DealBranchPhase → CheckActionEnabled(action)
```

全部主波次随机预处理器（`RandomGroupSchedulerPreprocessor`、`RoguelikeSchedulerPreprocessor`、`Roguelike2SchedulerPreprocessor`、`DataDrivenRandomSchedulerPreprocessor`）以及分支随机入口 `PhaseData.FetchActionsWithRandomSpawn` 均**不接收** `enabledHiddenGroups` / `disabledHiddenGroups` 参数，且在遍历 `ActionData` 收集随机候选池时**零访问 `actionData.hiddenGroup`（`+0x38`）**。

由此产生如下确定的数学与行为结果：当某条属于**未激活 `hiddenGroup`** 的动作（权重 $w_h$）与普通动作（权重之和 $W_n$）共用同一个 `randomSpawnGroupKey` 时：

1. **抽签阶段**：未激活的隐藏动作仍以完整权重 $w_h$ 进入 `UniformWithWeight` 候选池，组总权重为 $W_n + w_h$；
2. **中签删减阶段**：该未激活隐藏动作有 $\frac{w_h}{W_n + w_h}$ 的概率中签。一旦中签，同组其余普通动作（及同 Fragment 内关联的 `randomSpawnGroupPackKey` 动作）即被 `RemoveAt` 物理删除（分支中则保持 `isValid = false`）；
3. **运行过滤阶段**：随后 `CalculateStates` 与 `_DealFragment` / `_DealBranchPhase` 调用 `CheckActionEnabled`，将该中签的未激活隐藏动作拦截跳过。

因此，未激活隐藏组在共用随机组中的数学效应与一个同权重的 `ActionType.EMPTY` 占位动作完全等价：普通候选动作的出怪概率维持在 $\frac{w_i}{W_n + w_h}$，余下 $\frac{w_h}{W_n + w_h}$ 的概率表现为**概率性不出怪**；当对应 `hiddenGroup` 被外部词条或藏品启用后，这一部分空出怪概率即直接转化为刷出该隐藏敌人，且不改变同组其余普通候选动作的原始出现概率。

---

## 4. 关卡敌人组与隐藏组实例分析

### 4.1 「峥嵘战功」（`ro5_n_4_5` / `ro5_e_4_5`）完整结构解析

以第五期集成战略《岁的界园志异》（`rogue_5`）关卡「峥嵘战功」（`level_rogue5_4-5`、`_dlc1`、`_dlc2`）为例，该关卡同时包含固定刷怪、随机出怪组、整包联动、互斥隐藏组替换以及未激活隐藏组权重占位五类机制。

- **地图与基础拓扑**：尺寸 `8 行 × 12 列`（`96` 格，`LayerRects` 为空，`Tags = ["rogue_yan"]`），含 `tile_telin` 2 格、`tile_telout` 2 格与 `tile_hole` 2 格；路线总数在基础版、`dlc1` 与 `dlc2` 分别为 `51`、`52`、`69` 条（`ExtraRoutes = 0`，`Branches = null`）。全关共 `4` 个 `Wave`（总 Action 数对应为 `51` / `52` / `69` 条）。
- **预置单位（13 个 `TokenInsts`）与固定刷怪（9 条）**：
  - 预置装置包括初始隐藏的宝葫芦 `trap_223_dynbox#1/#2`、铁葫芦 `trap_224_dyrbox#1/#2`、怪葫芦 `trap_225_dysbox#1/#2`（开局通过随机组 `t1`/`t2` 激活，并经 `level_predefine_tokens_random_spawn_on_tile` 符文在限定地块上随机布点）；仅在隐藏组 `raid` 激活的雕伥 `trap_222_rgdysm#1/#2`（每 15s 召唤无害单位便符）；初始显形的 4 个城防路障 `trap_097_hstone#1..#4`（`char_attribute_mul` 施加 `max_hp = 4.0`）；以及遗物中枢 `trap_251_buftrp`。
  - 9 条固定 `SPAWN`（无 `hiddenGroup` 且无随机组键）为：`Wave 0 Frag 0` 的明鉴（×1）、清明（×1）；`Wave 2 Frag 0` 的双路言省（各 ×2）；`Wave 2 Frag 1` 的双路新硎（各 ×2）、双路靳天师（各 ×1）与堂皇（×1，紧急作战额外叠加 `max_hp = 2.0` 与全局 `1.3` 倍生命加成）。

#### 随机组结构清单（`RandomType = 0`, `RefreshType = 0`）

| 所属波次 / 片段 | 随机组 / 打包组 | 候选条目与权重（`weight`） | 机制说明 |
|---|---|---|---|
| `Wave 0 / Frag 0` | `t1`、`t2` | `EMPTY`(850) / 宝葫芦(105) / 铁葫芦(35) / 怪葫芦(15) | 两个独立随机葫芦点位（总权 1005，约 84.6% 留空） |
| `Wave 0 / Frag 0` | `t3`..`t6` | `t3/t6`：沉沙(60) vs 身观(40)；`t4/t5`：沉沙(20) vs 身观(80) | 4 路抽样；其中 `t4` 额外并入 `copper_b` 隐藏组岁躯（权重 80） |
| `Wave 2 / Frag 0` | `t1`..`t4` | `t1/t2`：堂皇(30) vs 清明(70)；`t3/t4`：言省×2(70) vs 新硎×2(30) | 前两路抽灯笼精英，后两路抽双人小组 |
| `Wave 2 / Frag 1` | `t1`、`t2` | 单只慢出新硎(`Pre=50s`, 50) vs 双只早出新硎(`Pre=15s`, 50) | `_dlc2` 版在两组中各新增 1 条 `extra_enemy` 新硎（权重 50） |
| `Wave 2 / Frag 1` | `g1` + `a1/a2/a3` | `a1`：`EMPTY`(60)；`a2`：新硎(20)联动新硎(50)；`a3`：明鉴(20)联动新硎(50) | `g1` 抽取整套 `PackKey`：60% 无追加，40% 整包成组出怪 |
| `Wave 3 / Frag 0` | `x1`（绑 `copper_d`） | `EMPTY`(85) vs 圆仔/流泪小子/鸭爵/高普尼克（各 5；DLC 新增小八界 5） | 奖励敌抽奖池：基础版总权 105（约 19.0% 出怪），DLC 总权 110（约 22.7%） |

#### 隐藏组结构清单

| `hiddenGroup` | 包含动作与 `dontBlockWave` | 触发来源与生效机制 |
|---|---|---|
| `raid` | `Wave 0 Frag 0`：激活 2 个雕伥（`false`） | 关卡原生符文 `level_hidden_group_enable(key="raid", DifficultyMask=2)`，仅紧急作战 `ro5_e_4_5` 启用 |
| `copper_d` | `Wave 3 Frag 0`：`x1` 奖励敌随机池（`false`） | 关卡原生符文全难度（`DifficultyMask=15`）默认启用；可被特定通宝的禁用指令覆盖 |
| `copper_r` | `Wave 1 Frag 0`：定向刷出 1 名高普尼克（`false`） | 特定通宝注入 `LHiddenGroupDisable("copper_d")` + `LHiddenGroupEnable("copper_r")` 替换默认奖励池 |
| `copper_b` | `Wave 0 Frag 0`：`t4` 组岁躯（飞行等待 999s，`true`） | 特定通宝/局外机制动态启用；`dontBlockWave = true` 不阻塞波次推进 |
| `extra_enemy` | `_dlc2` 专属 17 条 Action：5 辆竞赛级沙滩车、`t7..t10` 沉沙/身观及 `Wave 2 Frag 1` 的 `t1`/`t2` 新硎（`true`） | 由 DLC2“出现额外敌人”特性符文启用 |

#### 三处典型权重与仲裁推导

1. **`Wave 0 Frag 0` 随机组 `t4`（未激活 `copper_b` 的权重占位）**：
   组内共 3 个候选动作：沉沙（`weight = 20, hiddenGroup = null`）、身观（`weight = 80, hiddenGroup = null`）与岁躯（`weight = 80, hiddenGroup = "copper_b", dontBlockWave = true`），预处理器计算的总权重为：
   $$W_{t4} = 20 + 80 + 80 = 180$$
   - 沉沙实际出现概率为 $\frac{20}{180} = \frac{1}{9} \approx 11.11\%$；
   - 身观实际出现概率为 $\frac{80}{180} = \frac{4}{9} \approx 44.44\%$；
   - 岁躯抽中概率为 $\frac{80}{180} = \frac{4}{9} \approx 44.44\%$。在**未激活 `copper_b`** 的常规对局中，抽中岁躯后沉沙与身观被 `RemoveAt` 删除，随后岁躯在 `CheckActionEnabled` 阶段被过滤跳过，最终表现为 `t4` 路径有 $4/9$ 的概率不出怪（实机 `RoguelikeGameMode` 多随机种子对局及 200 种子引擎原生蒙特卡洛已证实：`RandomGroup` 空抽率 `44.5%`、`Roguelike2` `44.0%`，命中时 `t4` 实际刷出 `0` 怪）；**激活 `copper_b`** 后，这 $4/9$ 的概率直接转化为刷出岁躯。
2. **`_dlc2` 版 `Wave 2 Frag 1` 随机组 `t1` / `t2`（未激活 `extra_enemy` 的权重占位）**：
   每组包含 3 个等权动作：1 名慢出新硎（`weight = 50, hiddenGroup = null`）、2 名早出新硎（`weight = 50, hiddenGroup = null`）与 1 名 `extra_enemy` 新硎（`weight = 50, hiddenGroup = "extra_enemy", dontBlockWave = true`），总权重为 $50 + 50 + 50 = 150$：
   - 三者各自占比均为 $\frac{50}{150} = \frac{1}{3} \approx 33.33\%$；
   - 未激活 `extra_enemy` 时，两组分别有 $1/3$ 的概率落空不出怪（实机 400 样本统计：`RandomGroup` 空抽率 `34.50%`、`Roguelike2` `33.25%`，与理论 `33.33%` 吻合）；激活 `extra_enemy` 后，该 $1/3$ 概率转化为额外刷出 1 名新硎。
3. **`copper_d` 与 `copper_r` 的互斥替换（禁用高于启用仲裁）**：
   关卡内置符文在全难度下默认将 `"copper_d"` 写入 `enabledHiddenGroups`。当玩家携带特定通宝（如 `rogue_5_copper_B_01_a`、`rogue_5_copper_buff_S_1_l` 等）进入战斗时，通宝同时注入 `LHiddenGroupDisable("copper_d")` 与 `LHiddenGroupEnable("copper_r")`。`Scheduler.Init` 先执行 `AddRange(enabled)`（同时包含 `copper_d` 与 `copper_r`），再执行 `RemoveRange(disabled)` 将 `copper_d` 移出集合，从而在保留关底结构不变的前提下，精准关闭 `Wave 3` 默认随机奖励池并开启 `Wave 1` 定向强化高普尼克。

### 4.2 多隐藏组与整包分叉关卡横向对比

| 关卡 ID（主题 / 尺寸） | 隐藏组与随机结构 | 机制特点 |
|---|---|---|
| `level_rogue5_6-2_dlc2`<br>（`ro5` / `8×11`） | 6 隐藏组（`copper_b`, `normal`, `raid`, `extra_enemy`, `copper_r`, `copper_d`）<br>4 随机组 + 2 打包组（`s1`, `s2`） | 结合 `level_enemy_replace` 替换敌方单位；并在 `normal` 隐藏组内部嵌套 `g3 + s1/s2` 随机打包，构成仅普通难度执行的整包随机出怪 |
| `level_rogue4_5-8_r1`<br>（`ro4` / `8×12`） | 9 隐藏组（含 `normal`, `hidden`, `calamity`, `cargo` 等）<br>4 随机组 + 4 打包组（`s`, `j`, `d`, `f`） | 紧急难度使用 `LHiddenGroupDisable("normal")` + `LHiddenGroupEnable("hidden")` 互斥切换；随机组 `g1` 以 `50 / 50 / 10 / 1` 权重抽取 4 套独立敌方组合包 |
| `level_rogue6_5-3_dlc1`<br>（`ro6` / `7×11`） | 7 隐藏组（`raid`, `shadvr*`, `shsdgo*`）<br>6 随机组 + 2 打包组（`a` 12 条、`b` 26 条） | 随机组 `g1` 以 `50 / 50` 权重在 `PackKey='a'`（沸血骑士团+腐败骑士）与 `PackKey='b'`（呼啸骑士团+凋零骑士+多组隐藏增援）间完成 38 条动作的整包分叉 |

---

## 5. 动态分支波次（`Branches`）与波次强制切段

### 5.1 分支取相模式、路由切换与强制切波

关卡中不随主时间轴自动播放的动态波次存放于 `LevelData.branches`（`ListDict<string, BranchData>`），运行时由 `Scheduler.m_brancheMap`（`+0xD0`）映射为 `Scheduler.BranchRuntime`（持有顺序游标 `cursor +0x18` 与随机列表 `playList +0x20`）：

- **三种取相模式**：`BranchRuntime` 提供顺序取相 `TryPickNextPhase`（`isLoop = true` 时游标归零循环）、不放回随机取相 `TryPickRandomPhaseNotRepeat`（`playList` 抽空后重建）与纯均匀随机 `TryPickRandomPhase`。技能、装置、关卡脚本或模式逻辑通过 `Nodes.MoveNextLevelBranch` 或 `Nodes.PickRandomBranchPhase` 经 `Scheduler.TryMoveNextBranch` / `TryPickRandomBranch` / `TryPickRandomBranchNotRepeat` 调度至 `TryDealDynamicPhase` 并启动协程 `_DealBranchPhase`。
- **分支动作路由与阻塞控制**：`_DealBranchPhase` 可选通过 `blockGameFinish` 标志调用 `AddBlockGameKey(branchId)` 阻塞全局胜利结算，经 `phase.FetchActionsWithRandomSpawn(true)` 与 `CheckActionEnabled` 过滤后调用 `Scheduler._DealAction(..., fromBranch: true)`。对于 `SPAWN(0)` 与 `PREVIEW_CURSOR(1)` 动作，`_DealAction` 直接写入 **`action.useExtraRoute = fromBranch`**，因此分支波次默认索引 `LevelData.extraRoutes` 而非主路径 `routes`。局部队列排序执行期间支持 `forceBlockWaveInBranch`（`+0x5D`）与 `DefaultWaveHandler.skipBranchWave`（由 `Nodes.SkipCurrentBranchWave` 控制）。
- **分支直召 API 族（绕过随机/隐藏过滤与命名行为差异）**：技能或Boss召唤逻辑除走 `_DealBranchPhase` 外，还可直接调用分支取路径直召接口 `Scheduler.SpawnSummonedEnemyWithBranchPhase` 与 `SpawnSummonedEnemyWithRandomBranchRoute`：
  - 两者（连同关联的分支取路径族）均直接读取 `phase.actions` 并索引 `extraRoutes`，**完全绕过 `FetchActionsWithRandomSpawn` 随机抽签与 `CheckActionEnabled(hiddenGroup)` 隐藏组过滤**，且同时放行 `ActionType.SPAWN (0)` 与 **`ActionType.EMPTY (13)`**（允许关卡通过 `EMPTY` 动作携带纯路径信息）；
  - `SpawnSummonedEnemyWithBranchPhase` 在生成循环外仅递增一次 `m_spawnedEnemiesCnt`，使同相全部召唤敌共用同一个 `options.spawnedCnt`；若途中某条生成失败返回 `null`，将立刻中止循环并返回 `null`（已刷出的前序敌人残留在场）；
  - `SpawnSummonedEnemyWithRandomBranchRoute` 虽以 `Random` 命名，实际内部调用 `TryGetEnemyRouteFromBranch`（转调 `BranchRuntime.TryPickNextPhase(isLoop: true)` **按顺序循环推进游标**，并非随机选相；真正调用 `TryPickRandomPhase` 的随机分支路径刷怪入口为 `SpawmEnemyRouteFromRandomBranchPhase`），且未在顶层校验 `m_allowSummonSpawnEnemy`（`isSummon == false` 时可绕过禁召开关），分支缺失时会直接触发强退警报。
- **波次结束判定与强制切波**：`Scheduler._CheckWaveNotFinish` 首先判定 `m_managedWaveEnemies.Count > 0`，再交由 `gameMode.TryHookCheckWaveNotFinish` 覆写裁定。多阶段 Boss 转场时，能力节点 `Nodes.FinishCurrentWave` 调用 `Scheduler.FinishCurrentWave(bool alsoFinishFinalEnemies)` 直接清空 `m_managedWaveEnemies`（`+0xC0`；若 `alsoFinishFinalEnemies == true` 则同时清空终局追踪列表 `m_managedFinalEnemies` `+0xC8`）以立即推进下一波；配合 `ReleaseEnemyFromCurrentWave`、`TrackEnemyAtNextWave` 与 `TrackEnemyAtSpecificWave` 可将未击杀的转阶段 Boss 移交至后续波次继续受管。
- **高密度分支关卡样本**：
  - `level_rogue5_b-9-d`（第五期集成战略最终 Boss，9×13，77 `Routes`、**163 `ExtraRoutes`**、**14 `Branches` / 21 `Phases`**）：主波次仅 2 个 `Wave`，核心形态与血线转换全部挂载在 `dycyue_body`、`dysuih_hp_body_1/2/3` 及包含 `P0..P7` 共 8 个阶段的 `dysuib_relic_branch` 中；
  - `level_act41side_ex04`（EA-EX-4 窗边玩偶）：包含 **25 个 `Branches`** 与 `33` 条 `ExtraRoutes`，并在突袭模式通过 `level_predefines_enable` 批量开关 37 个树墙装置。

### 5.2 BossRush 横向交战区切换与演出脚本衔接

- **BossRush 横向交战区切换**：`BossRushSchedulerPreprocessor.DoPreprocess` 在开战前将多场次波次合成为单一 `m_waveDatas`；战中由 `Nodes.ModifyBossRushBattleAreaData` 调用 `BossRushGameMode.ModifyBattleAreaData` 更新当前交战列区间 `m_battleAreaBegin`（`+0x38`）、`m_battleAreaEnd`（`+0x3C`）与 `m_dangerAreaEnd`（`+0x40`），并配合 `Nodes.BossRushMoveCamera` 平推镜头、`CheckBuildable` 校验部署列范围以及 `OnWaveWillStart` / `TryHookCheckWaveNotFinish` 完成多场换图。
- **演出、关卡脚本与动态地形衔接**：波次动作 `PLAY_OPERA (7)` 驱动的战中演出、清场与镜头控制以及 `LevelScript` 关卡节点图引擎详见 [关卡脚本、演出控制与全局事件总线](./level-script-and-opera.md)；战中动态改写地块属性与大地图/多层地图切换详见 [地图地块、SPFA 寻路与多层地图](../map/map-and-pathfinding.md)。

---

## 6. 目标生命扣减与胜负终局判定

### 6.1 敌人数统计口径与回收终局分流

- **`totalEnemiesCnt` 与双层排除判定（`Scheduler._NotCountInTotal`）**：开局由 `Scheduler.CalculateStates(LevelData)` 预计算，逐条经 `CheckActionEnabled` 过滤未激活隐藏组，并调用 `_NotCountInTotal(actionData)` 排除不计总数的条目（动态分支仅在 `includeInTotalEnemy == true` 时追加计数）。`_NotCountInTotal` 严格执行以下逻辑：
  - 若 `string.IsNullOrEmpty(actionData.key)`，**直接返回 `false`**（无论 `actionData.notCountInTotal` 是否为 `true`）；
  - 否则返回动作级与敌人模板级的双层逻辑或：`actionData.notCountInTotal || (m_enemyMap.TryGetValue(actionData.key, out item) && item.data.notCountInTotal)`，两者任一为真即剔除出 `totalEnemiesCnt`。
- **双轨实时计数与 `validFinished` 不恒等边界（`Scheduler._OnUnitDestroyed`）**：敌方退场触发 `BattleEvent.ON_UNIT_FINISH (6)` 进入 `_OnUnitDestroyed`，常规计数（`finished` / `killed`）与有效计数（`validFinished` / `validKilled` / `validMissed`）遵循分离口径，**`validFinishedEnemiesCnt = validKilledEnemiesCnt + validMissedEnemiesCnt` 并非严格恒等式**：
  1. **常规非召唤敌（`!options.dontCountAsFinished && !options.isSummon`）**：
     - `m_finishedEnemiesCnt++`；当 `options.alwaysCountAsKilled || Entity.IfReasonIsDeath(finishReason)` 时 `m_killedEnemiesCnt++`；
     - **`alwaysCountAsKilled` 仅保底 `killed`**：后续全部 `valid*` 分支仅校验 `Entity.IfReasonIsDeath(finishReason)` 而**不检查 `options.alwaysCountAsKilled`**，因此 `isUnharmfulAndAlwaysCountAsKilled` 单位进蓝门时 `m_killedEnemiesCnt +1`，但有效计数侧计入 `m_validMissedEnemiesCnt +1` 而非 `m_validKilledEnemiesCnt`；
     - **覆写击杀数分支（`enemy.isOverrideKillCnt`）**：若 `overrideKillCnt > 0` 则 `m_validFinishedEnemiesCnt` 固定 **`+1`**（而非加 `overrideKillCnt`）；死亡时 `m_validKilledEnemiesCnt = Max(0, m_validKilledEnemiesCnt + overrideKillCnt)`（支持负数扣减且下限钳制 `0`）；非死亡且 `overrideKillCnt > 0` 时 `m_validMissedEnemiesCnt++`；
     - **无效击杀分支（`!isOverrideKillCnt && enemy.isInvalidKilled`）**：`m_finishedEnemiesCnt` 与 `m_killedEnemiesCnt` 仍照常 `+1`，但**跳过全部三个 `valid*` 计数器**。
  2. **有害召唤物漏怪独立惩罚**：函数末尾独立校验 `if (options.isSummon && !options.unharmful && !Entity.IfReasonIsDeath(finishReason))`，命中时递增 `m_validMissedEnemiesCnt++` 而不增加 `m_validFinishedEnemiesCnt`。
  3. **提前标杀接口（`Scheduler.MarkEnemyKilled`）**：经 `_VerifyEnemy` 校验且 `!options.dontCountAsFinished` 时，仅递增 `m_finishedEnemiesCnt` 与 `m_killedEnemiesCnt`，随即调用 `enemy.DontCountAsFinished()`，**不递增任何 `valid*` 计数器**（后续真实销毁也会被 `_OnUnitDestroyed` 跳过，永久不计入 `validFinished` / `validKilled`）；同时立即移出波次追踪表，并仅在 `markAsNotManaged || !DynamicConfig.useRecycleToFinishScheduler` 时移出 `m_managedFinalEnemies`。
- **回收终局延迟分流（`DynamicConfig.useRecycleToFinishScheduler` & `DefaultGameMode.DestroyEntity`）**：`Scheduler.InitOrNot` 始终订阅 `BattleEvent.ON_UNIT_FINISH (6)` → `_OnUnitDestroyed`；当 `DynamicConfig.useRecycleToFinishScheduler == true` 时额外订阅 `BattleEvent.ON_ENEMY_RECYCLED (8)` → `_OnEnemyRecycled`。在常规模式下，`DefaultGameMode.DestroyEntity`（`0xCE6200`）仅对非死亡且非进蓝门退场（`!Entity.IfReasonIsDeath(reason) && reason != Entity.FinishReason.REACH_EXIT (1)`，如撤退 `4/6`、替换 `9`、重部署 `10/11/12` 与 `NONE (0)`/`OTHER (7)`）调用 `entity.RecycleSelfImmediately()` 立即回池；凡死亡类退场（`HP_ZERO = 2`、`FALLDOWN = 3`、`DEADLIKE_WITHDRAW = 5`、`HP_ZERO_WITH_NO_SOURCE = 8`）与敌方进蓝门 `REACH_EXIT (1)` 均走延迟回池 `entity.RecycleSelfWithDelay()`。`_OnUnitDestroyed` 始终立即将敌人移出 `m_managedWaveEnemies`、`m_cachedEnemies` 与 `m_waveCachedEnemies`（波次清场照常推进），但开启该开关时**不会立即移出终局追踪表 `m_managedFinalEnemies`**，而是推迟至死亡类与进蓝门单位完成 `RecycleSelfWithDelay()` 回池并触发 `_OnEnemyRecycled` 后再移出，从而将波次推进与关卡终局胜利解耦。

### 6.2 目标生命与临时生命（`LifePoint` / `tempLifePoint`）

- **字典读写存储与上下限边界**：运行期各阵营当前目标生命与临时生命**仅通过 `m_lifePointDict (+0xC0)` 与 `m_tempLifePointDict (+0xD8)` 读写**（`GetLifePoint` `0x65BA40`、`SetLifePoint` `0x667DE0`、`GetTempLifePoint` `0x65C2B0`、`SetTempLifePoint` `0x6687D0` 均将 `side == 0` 映射至 `get_playerSide()`，全程不读写 `m_lifePoint (+0x254)` 与 `m_tempLifePoint (+0x268)`），扣血分账另由 `m_lifePointLossByEnemy (+0x2D8)`（漏怪扣血）与 `m_lifePointLossByOthers (+0x2E0)`（非漏怪扣血）按阵营记录。
  - **`SetLifePoint(int value, PlayerSide side, bool force = false)`**（`0x667DE0`）：仅当 `isPlaying || force` 时执行，直接写入 `m_lifePointDict[side]`；**不按 `m_maxLeftPoint (+0x240)` 做上限截断**，仅在回读值 `<= 0` 时钳制下限为 `0` 并触发 `gameMode.OnPlayerLifeToZero(side)`。直接调用本方法会旁路临时生命护盾、扣血分账与 `BattleEvent.ON_LIFE_POINT_CHANGED (34)`。
  - **`SetTempLifePoint(int value, PlayerSide side)`**（`0x6687D0`）：仅在 `isPlaying == true` 时执行，直接将 `ObscuredInt(value)` 写入 `m_tempLifePointDict[side]`，**无上下限钳制**（允许写入负值），且不经过 `_ApplyGlobalModifier`、不回调 `gameMode.OnModifyLifePoint`、不派发 `BattleEvent.ON_LIFE_POINT_CHANGED (34)`。
- **`ModifyLifePoint` 与 `_DoApplyGlobalModifier`（`0x66D5A0`）结算规则**：`BattleController.ModifyLifePoint` 构造 `Modifier.NewLifePointDelta`（若 `isReachExit` 则置位 `SharedFlag = 512`）→ 经 `_ApplyGlobalModifier`（`0x66C090`，先执行模式级 `_OnApplyingGlobalModifier` 拦截，再进入 `_DoApplyGlobalModifier` `0x66D5A0`）结算 → 通知 `gameMode.OnModifyLifePoint(ref mod)` → 派发 `BattleEvent(34)`（传入 `finalDelta`）并触发音效。相关接口还包括 `AddTempLifePoint`、`LifePointToShow` 与 `OnEnemyReachedExit`。其中 `_DoApplyGlobalModifier` 对 `Modifier.TargetType.LIFE_POINT (4)` 执行如下规则：
  1. **运行态与前置取消门控**：非 `PLAYING (2)` 态（`!isPlaying`）直接返回 `false`；若 `modifier.source != null` 先调 `modifier.source.OnOutputModifier(ref modifier)`，若 `modifier.isCancelled == true` 返回 `false`；随后按 `MathUtil.RoundToInt(modifier.finalDelta)` 取得整型增量 `delta`。
  2. **正增量转临时生命**：当 `delta > 0` 且 `modifier.CheckSharedFlag(4096)`（`Modifier.ALLOW_ADD_TEMP_LIFE_POINT_FLAG = 4096`）成立时，累加至 `SetTempLifePoint(temp + delta, side)` 并将 `delta` 清零；不带该标志的正增量则直接写入真实目标生命（因 `SetLifePoint` 无上限截断，可高于初始 `m_maxLeftPoint`）。
  3. **负增量优先由临时生命吸收**：当 `GetTempLifePoint(side) > 0 && delta < 0` 时，若 `temp >= -delta` 则仅扣减临时生命并将 `delta` 清零（完全吸收）；否则将 `delta += temp` 并将临时生命归零，溢出部分转扣真实目标生命。
  4. **`realDelta` 口径与扣血分账**：随后调用 `SetLifePoint(oldLife + delta, side, force: false)` 并令 `modifier.realDelta = FP(GetLifePoint(side) - oldLife)`——**`realDelta` 仅计真实目标生命差值**，增加临时生命或完全被临时生命吸收的扣血其 `realDelta` 均为 `0`。仅当 `realDelta < 0` 时才写入扣血分账（含 `LIFE_POINT_LOSS_BY_REACH_EXIT (512)` 计入 `m_lifePointLossByEnemy (+0x2D8)`，否则计入 `m_lifePointLossByOthers (+0x2E0)`），因此完全被临时生命吸收的漏怪伤害不计入上述两项分账。
  5. **后置回调与事件分流**：修改完成后，若 `modifier.source == null`，直接向事件池派发 `BattleEvent.ON_APPLIED_MODIFIER (14)`；若 `modifier.source != null`，改为调用 `modifier.source.OnAppliedModifier(ref modifier)` 而不由 `BattleController` 直接派发。

### 6.3 胜负终局判定与 `_DoFinishGame`

1. **失败（`LOSE = 2`）**：目标生命归零触发 `DefaultGameMode.OnPlayerLifeToZero` → `BattleController.FinishGame(LOSE)`；主动放弃关卡走 `BattleController.GiveUpGame()`。
2. **胜利（`WIN = 1`）**：每个调度器完成全部 `waves` 与终局追踪（`_CheckFinalNotFinish`）后回调 `SchedulerDriver.OnSchedulerFinish`（标记状态 `Finished = 2`）；存在 `LevelData.SubLevelInfo` 子地图时，仅 `necessary == true` 的调度器参与 `SchedulerDriver._IsAllFinished()` 胜利判定，全部完成后触发 `FinishGame(WIN)`。
3. **终局反转钩子（`_DoFinishGame`）**：先经过 `DefaultGameMode.OnGameOver(ref result)`（可由剧情杀等特殊关卡改判胜负结果），随后切至 `FINISHED (3)` 并派发 `BattleEvent.ON_GAME_OVER (3)`；模式层同时提供 `OnEnemyReachExit` 与 `GetBattleCompleteRank` 评级计算接口。

---

## 7. 数据结构、枚举与参考源码索引

### 7.1 核心类字段偏移（`2.8.01` [dump.cs](../assets/il2cpp/dump.cs)）

#### `Torappu.Battle.Scheduler`（`L435774`）

| 偏移 | 类型 | 字段名 | 语义说明 |
|---:|---|---|---|
| `0x18` | `Dictionary<string, int>` | `m_dictGameFinishBlocker` | 阻塞全局胜负结算的键集合（含动态分支阻塞） |
| `0x24` | `uint` | `m_spawnedEnemiesCnt` | 已刷出敌人数（子调度器按 `65536` 因子编码） |
| `0x28` | `int` | `m_spawnedWavesCnt` | 已开始波次数 |
| `0x2C` | `ObscuredInt` | `m_finishedEnemiesCnt` | 全部已退场敌人数 |
| `0x40` | `ObscuredInt` | `m_killedEnemiesCnt` | 全部已击杀敌人数 |
| `0x54` | `ObscuredInt` | `m_validFinishedEnemiesCnt` | 计入总数的已退场敌人数 |
| `0x68` | `ObscuredInt` | `m_validKilledEnemiesCnt` | 计入总数的已击杀敌人数 |
| `0x7C` | `ObscuredInt` | `m_validMissedEnemiesCnt` | 计入总数的已漏怪数 |
| `0x90` / `0x98` | `FP` | `m_waveStartTime` / `m_fragmentStartTime` | 当前波次 / 片段开始逻辑时间 |
| `0xC0` / `0xC8` | `List<Enemy>` | `m_managedWaveEnemies` / `m_managedFinalEnemies` | 当前波次阻塞敌人 / 终局存活追踪敌人 |
| `0xD0` / `0xD8` | `ListDict` / `ListSet` | `m_brancheMap` / `m_enabledHiddenGroups` | 分支运行时映射 / 已激活隐藏组 |
| `0xF8` / `0xF9` | `bool` | `m_inWavePostDelay` / `m_skipCurrentWave` | 波次后等待标志 / 跳波标志 |
| `0x12C` | `int` | `<totalEnemiesCnt>k__BackingField` | 计入总数的预期敌方总数 |

#### `BattleController`（`L386837`）胜负与目标生命字段

| 偏移 | 类型 | 字段名 | 语义说明 |
|---:|---|---|---|
| `0xC0` / `0xD8` | `ListDict<PlayerSide, ObscuredInt>` | `m_lifePointDict` / `m_tempLifePointDict` | 各阵营当前目标生命与临时生命（`GetLifePoint`/`SetLifePoint`/`GetTempLifePoint`/`SetTempLifePoint` 唯一读写源） |
| `0x22C` | `BattleController.GameResult` | `m_result` | 局内胜负状态 |
| `0x240` / `0x254` / `0x268` | `ObscuredInt` | `m_maxLeftPoint` / `m_lifePoint` / `m_tempLifePoint` | 目标生命上限（`m_maxLeftPoint`）；`m_lifePoint` / `m_tempLifePoint` 未被上述目标生命读写接口访问 |
| `0x2D8` / `0x2E0` | `ListDict<PlayerSide, ObscuredInt>` | `m_lifePointLossByEnemy` / `m_lifePointLossByOthers` | 各阵营漏怪扣血分账与非漏怪扣血分账（仅 `realDelta < 0` 时累加） |

### 7.2 核心枚举与常量定义

1. **`BattleController.GameResult`**（`L386400`）：`NOT_YET = 0`, `WIN = 1`, `LOSE = 2`
2. **`SchedulerState`**（`L436312`）：`NotStarted = 0`, `Running = 1`, `Finished = 2`
3. **`LevelData.WaveData.FragmentData.ActionData.ActionType`**（`L177215`）：`SPAWN = 0`, `PREVIEW_CURSOR = 1`, `STORY = 2`, `TUTORIAL = 3`, `PLAY_BGM = 4`, `DISPLAY_ENEMY_INFO = 5`, `ACTIVATE_PREDEFINED = 6`, `PLAY_OPERA = 7`, `TRIGGER_PREDEFINED = 8`, `BATTLE_EVENTS = 9`, `WITHDRAW_PREDEFINED = 10`, `DIALOG = 11`, `SHOW_ALL_HIDDEN_CARDS = 12`, `EMPTY = 13`, `E_NUM = 14`
4. **`CheckpointType`**（`L177763`）：`MOVE = 0`, `WAIT_FOR_SECONDS = 1`, `WAIT_FOR_PLAY_TIME = 2`, `WAIT_CURRENT_FRAGMENT_TIME = 3`, `WAIT_CURRENT_WAVE_TIME = 4`, `DISAPPEAR = 5`, `APPEAR_AT_POS = 6`, `ALERT = 7`, `PATROL_MOVE = 8`, `WAIT_BOSSRUSH_WAVE = 9`, `MAP_OFFSET_MOVE = 10`, `INVALID = 11`
5. **`Scheduler` 常量**（`L435777`–`L435780`）：`PREVIEW_CURSOR_COUNT = 2`、`PREVIEW_CURSOR_PRE_DELAY = 3`、`PREVIEW_CURSOR_INTERVAL = 0.3`、`SUBSCHEDULER_SPAWN_COUNT_FACTOR = 65536`

关卡符文与集成战略对隐藏组开关、预置单位、敌人数及目标生命修饰器的战前改写详见 [全局 Buff、环境系统与符文](./global-buff-and-runes.md) 与 [集成战略（肉鸽）战前管线](./roguelike-pipeline.md)；核心调度类均保留 xLua `__Hotfix*` 委托槽位以支持热更新逻辑覆写。

### 7.3 参考源码索引

> 所有行号与 RVA 均取自 Client `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1.1–§1.3 | `SchedulerDriver::Init` (`0x9BA110`)<br>`SchedulerDriver::OnGameStart` (`0x9BA940`)<br>`SchedulerDriver::DoScheduleMain` (`0x9B9990`)<br>`SchedulerDriver::DoScheduleSub` (`0x9B9B70`)<br>`SchedulerDriver::DoScheduleSubAll` (`0x9B9A00`)<br>`SchedulerDriver::StopMainSchedulerCoroutines` (`0x9BB330`)<br>`SchedulerDriver::StopSubSchedulerCoroutines` (`0x9BB3B0`)<br>`SchedulerDriver::StopAllSubSchedulerCoroutines` (`0x9BB180`)<br>`SchedulerDriver::GetSchedulerWrapper(MapLayer)` (`0x9B9F80`)<br>`DefaultGameMode::IgnoreFixedPlayTimeStatistics` (`0xCE7250`)<br>`BattleController::_GetScheduler` (`0x66F470`)<br>`BattleController::WithdrawPredefinedInstByAlias` (`0x66BE20`)<br>`BattleController::_WithdrawPredefinedCharacter` (`0x676480`)<br>`Scheduler::Init` (`0x9A52D0`)<br>`Scheduler::TakeSnapshot` (`0x9A9960`)<br>`Scheduler::<_DoSchedule>d__119.MoveNext` (`0x9C13D0`)<br>`Scheduler::<_DealWave>d__123.MoveNext` (`0x9BFB80`)<br>`Scheduler::<_DealFragment>d__124.MoveNext` (`0x9BF720`)<br>`Scheduler::_DealAction` (`0x9AB920`)<br>`Scheduler::_DoPlayOpera` (`0x9AC690`)<br>`Scheduler::_DoActivatePredefined` (`0x9AC1D0`)<br>`Scheduler::_CheckWaveNotFinish` (`0x9AB270`)<br>`Scheduler::_CheckFinalNotFinish` (`0x9AB060`)<br>`Scheduler.DefaultWaveHandler::<WaitForPredelay>d__24.MoveNext` (`0x9BEC00`)<br>`Scheduler.DefaultWaveHandler::<WaitForPostDelay>d__25.MoveNext` (`0x9BE860`)<br>`Scheduler.DefaultWaveHandler::<ExecuteActionQueue>d__26.MoveNext` (`0x9BC300`)<br>`BasicCursor.WaitForPlayTimeCheckpoint` (`0x8FF760`)<br>`BasicCursor.WaitCurrentWaveTimeCheckpoint` (`0x8FF620`)<br>`BasicCursor.WaitCurrentFragmentTimeCheckpoint` (`0x8FF4E0`)<br>`BasicCursor.WaitBossrushWaveCheckPoint` (`0x8FF0A0`) | 主/子调度器初始化、开战仅自动启动主调度器、子调度器显式启动与停协程不复位 `wrapper.state`、按 `MapLayer` 检索与 `entityStack.Peek()` 上下文动态路由<br>常规模式对话期间逻辑帧时间计入 `s_fixedPlayTimeIgnored`<br>预置单位别名首匹配撤回、静态格硬查与 `FinishWithNoReason`<br>四层时间轴协程、自动预览派生、波次前后摇等待与跳波判定<br>演出与预置单位激活、全局/波次/片段/BossRush 相对时间检查点 |
| §2.1–§2.2 | `DefaultGameMode::GetSchedulerPreprocessor` (`0xCE6B60`)<br>`DefaultGameMode::GetSubLevelSchedulerPreprocessor` (`0xCE6BF0`)<br>`Scheduler.DefaultSchedulerPreprocessor::DoPreprocess` (`0x9B39A0`)<br>`RandomGroupSchedulerPreprocessor::DoPreprocess` (`0x9B8690`)<br>`RoguelikeSchedulerPreprocessor::DoPreprocess` (`0x98E840`)<br>`Roguelike2SchedulerPreprocessor::DoPreprocess` (`0x98A3D0`)<br>`Roguelike2SchedulerPreprocessor::_InitValidation` (`0x98C5A0`)<br>`Roguelike2SchedulerPreprocessor::_ProcessActionSingleCountViaInputResults` (`0x98C810`)<br>`DataDrivenRandomSchedulerPreprocessor::DoPreprocess` (`0x9B34B0`)<br>`DataDrivenRandomSchedulerPreprocessor::_InitValidation` (`0x9B3F80`)<br>`DataDrivenRandomSchedulerPreprocessor::_ProcessValidActionsViaInputResults` (`0x9B4B70`)<br>`DataDrivenRandomSchedulerPreprocessor::_ProcessActionSingleCountViaInputResults` (`0x9B4580`)<br>`DataDrivenRandomSchedulerPreprocessor::_ProcessActionCountViaInputResults` (`0x9B4200`)<br>`DataDrivenRandomSchedulerPreprocessor::_ProcessEmptyActionKeys` (`0x9B4900`)<br>`DataDrivenRandomSchedulerPreprocessor::_DeleteInvalidActions` (`0x9B3CC0`)<br>`LevelData.BranchData.PhaseData::FetchActionsWithRandomSpawn` (`0x2472940`)<br>`LevelData.BranchData.PhaseData::get_randomActionGroups` (`0x2472E70`) | 主/子调度器预处理器工厂入口与默认空实现、通用随机组抽签、倒序物理删减、`PackKey` 连坐与空键清理<br>集成战略初版/二代配额抽取、`PackKey` 联动与残局快照扣减<br>数据驱动持久化随机筛选与分支运行时加权抽签 |
| §3.1–§3.3 | `SchedulerDriver::_InitScheduler` (`0x9BB560`)<br>`Scheduler::CheckActionEnabled` (`0x9A4580`)<br>`Runes.Internal.LHiddenGroupEnable::PreprocessLevelData` (`0xDA70A0`)<br>`Runes.Internal.LHiddenGroupDisable::PreprocessLevelData` (`0xDA6E20`)<br>`RoguelikeBattleManager::Init` (`0xDBE8C0`)<br>`RoguelikeBattleManager::_CreateRelic` (`0xDC1240`)<br>`RoguelikeBattleManager::_CreateInternal` (`0xDC1030`)<br>`RoguelikeRelicValidator::Verify` (`0xDCC790`)<br>`RoguelikeRelicValidator::_ValidateEventType` (`0xDCC900`)<br>`Roguelike.Internal.LHiddenGroupEnable::Preprocess` (`0xDB8FE0`)<br>`Roguelike.Internal.LHiddenGroupEnableByLayer::Preprocess` (`0xDB8DE0`)<br>`Roguelike.Internal.LHiddenGroupDisable::Preprocess` (`0xDB8BA0`)<br>`RoguelikeGameMode::PostprocessRuneExtraData` (`0xD25CF0`)<br>`Rune::Verify(Enemy, EnemyData)` (`0xDB2220`) | 先 `DoPreprocess` 后 `Scheduler.Init` 时序、先加后删仲裁与指针判空过滤<br>关卡符文与集成战略隐藏组注入、节点事件校验及定向敌方筛选 |
| §5.1–§5.2 | `Scheduler::FinishCurrentWave` (`0x9A4BF0`)<br>`Scheduler::ReleaseEnemyFromCurrentWave` (`0x9A61B0`)<br>`Scheduler::TryMoveNextBranch` (`0x9AA860`)<br>`Scheduler::TryPickRandomBranch` (`0x9AAC80`)<br>`Scheduler::TryPickRandomBranchNotRepeat` (`0x9AAA80`)<br>`Scheduler::TryDealDynamicPhase` (`0x9AA080`)<br>`Scheduler::<_DealBranchPhase>d__125.MoveNext` (`0x9BF100`)<br>`Scheduler::SpawnSummonedEnemyWithBranchPhase` (`0x9A7DB0`)<br>`Scheduler::SpawnSummonedEnemyWithRandomBranchRoute` (`0x9A8BB0`)<br>`Scheduler::SpawmEnemyRouteFromRandomBranchPhase` (`0x9A6770`)<br>`Scheduler.BranchRuntime::TryPickNextPhase` (`0x9B05A0`)<br>`Scheduler.BranchRuntime::TryPickRandomPhaseNotRepeat` (`0x9B06C0`)<br>`BossRushSchedulerPreprocessor::DoPreprocess` (`0x6BF820`)<br>`BossRushGameMode::ModifyBattleAreaData` (`0xC989C0`) | 强制切波与受管敌表移交、分支波次顺序/随机取相与 `useExtraRoute` 路由<br>分支直召绕过随机组/隐藏组过滤与共享 `spawnedCnt`、`RandomBranchRoute` 顺序循环与顶层绕过禁召<br>BossRush 多场波次合成与交战列区间切换 |
| §6.1–§6.3 | `Scheduler::CalculateStates` (`0x9A4320`)<br>`Scheduler::_NotCountInTotal` (`0x9AD330`)<br>`Scheduler::InitOrNot` (`0x9A5040`)<br>`Scheduler::_OnUnitDestroyed` (`0x9AD5D0`)<br>`Scheduler::_OnEnemyRecycled` (`0x9AD4B0`)<br>`Scheduler::MarkEnemyKilled` (`0x9A5D90`)<br>`SchedulerDriver::OnSchedulerFinish` (`0x9BAA90`)<br>`SchedulerDriver::_IsAllFinished` (`0x9BB950`)<br>`BattleController::ModifyLifePoint` (`0x660720`)<br>`BattleController::_ApplyGlobalModifier` (`0x66C090`)<br>`BattleController::_DoApplyGlobalModifier` (`0x66D5A0`)<br>`BattleController::GetLifePoint` (`0x65BA40`)<br>`BattleController::SetLifePoint` (`0x667DE0`)<br>`BattleController::GetTempLifePoint` (`0x65C2B0`)<br>`BattleController::SetTempLifePoint` (`0x6687D0`)<br>`BattleController::AddTempLifePoint` (`0x6508A0`)<br>`BattleController::LifePointToShow` (`0x65D000`)<br>`BattleController::OnEnemyReachedExit` (`0x661F90`)<br>`BattleController::FinishGame` (`0x65A620`)<br>`BattleController::_DoFinishGame` (`0x66E250`)<br>`BattleController::GiveUpGame` (`0x65C3E0`)<br>`DefaultGameMode::DestroyEntity` (`0xCE6200`)<br>`DefaultGameMode::OnGameOver` (`0xCE7BF0`)<br>`DefaultGameMode::OnPlayerLifeToZero` (`0xCE7DB0`)<br>`DefaultGameMode::OnEnemyReachExit` (`0xCE7A00`)<br>`DefaultGameMode::GetBattleCompleteRank` (`0xCE6740`) | 敌人数预统计与双层 `notCountInTotal` 排除（空键返 `false`）<br>双轨实时计数、`valid*` 特殊分支、回收终局延迟分流（`DestroyEntity` 仅非死亡且非 `REACH_EXIT` 立即回池）与提前标杀分离<br>目标/临时生命字典读写、无上限截断、`ALLOW_ADD_TEMP_LIFE_POINT_FLAG` 吸伤与扣血分账、多调度器胜利判定、终局反转钩子与评级计算 |
