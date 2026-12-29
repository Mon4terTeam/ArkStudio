# 代理指挥与操作录制

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [波次调度、敌人组与胜负](./waves-and-enemies.md) · [费用、待部署区与再部署](./cost-and-deck.md) · [全局 Buff、环境系统与符文](./global-buff-and-runes.md) · [帧循环与单帧执行顺序](../engine/frame-loop.md) · [定点数与随机数](../engine/fixed-point-and-rng.md)

代理指挥与确定性操作回放依赖开局随机种子 `randomSeed` 注入与 30 Hz 确定性逻辑帧推进，由手操输入指令队列（`PlayerOperationQueue`）、操作日志录制与归档器（`BattleLogger` / `AutoBattleConvertUtil`）、代理回放控制器（`ReplayController`）以及界面失步监控面板（`UIAutoBattlePanel`）协同完成。

![开局初始化、手操录制与代理回放主干流程](../diagrams/core-09-deck-wave-replay.svg)

---

## 1. 开局确定性初始化与随机种子注入

- **常规与带符文加载（`BattleController._LoadGameInternal` / `LoadGameWithRune`）**：初始化战斗核心状态机、加载 `LevelData` 与全局系统（详见 [全局 Buff、环境系统与符文](./global-buff-and-runes.md)），初始化确定性随机数流 `s_randomImp`（参见 [帧循环与单帧执行顺序](../engine/frame-loop.md) 与 [定点数与随机数](../engine/fixed-point-and-rng.md)），并调用 `BattleLogger.LogSquadAndRandomSeed(BattlePlayerData, int randomSeed, PlayerSide)` 持久化记录本局编队与随机种子。
- **代理回放加载（`BattleController.LoadAutoReplayGame`）**：将 `m_isAutoReplayOn` 置为 `true`，提取录制存档中的 `journal.randomSeed` 传入 `_LoadGameInternal` 恢复同一确定性 RNG 序列 `s_randomImp`，并默认调用 `set_speedLevel(2)` 开启 2 倍速。

---

## 2. 输入指令队列（`PlayerOperationQueue` & `FrameData`）

`BattleController.PlayerOperationQueue` 统一承接常规手操模式下的全部玩家指令，防止渲染帧（`Update`、拖拽松手或 UI 按钮回调）直接改写确定性战斗状态：

- **四类原子操作（`PlayerOperationType`）**：`SPAWN = 0`（部署干员/召唤物）、`WITHDRAW = 1`（撤退单位）、`SKILL = 2`（手动开启技能）、`CHEAT = 3`（开发/测试指令）。
- **队列元素（`OperationEntry`）**：包含 `opType`、`TargetUnion`（16 字节联合结构：部署时使用 `uint uniqueId` 指向手牌，撤退或开技能时使用 `ObjectPtr<Character>`）、`direction`、`Tile`、`side` 与 `extraInfo`。
- **帧内消费时点**：
  - 非代理模式下，`UIController` 等界面在渲染帧调用 `BattleController.PlayerOp_Spawn` / `PlayerOp_Withdraw` / `PlayerOp_TrigSkill` 将操作压入 `m_playerOpQueue`；步进测试或无头模式可通过 `ManualFrameTick(FrameData, additionalFrame)` 调用 `FrameData.DumpToPlayerOpQueue` 批量转储；
  - 在 `BattleController.OnTick` 的输入消费与代理回放阶段（晚于本帧的自然回费阶段、待部署区更新阶段与在场对象帧更新 `ObjectManager.OnFixedUpdate`）调用 `_UpdatePlayerOrReplayInput()`：当 `!isAutoReplayOn` 时执行 `m_playerOpQueue.Drain()` → `_DoExecuteOperation`，按 FIFO 顺序依次执行部署/撤退/技能，并同步回调 `BattleLogger.LogManualSpawn` / `LogManualWithdraw` / `LogManualSkill` 写入操作日志。

---

## 3. 录像录制（`BattleLogger` & `AchieveJournal`）与可代理校验

- **开局与单条日志**：`BattleLogger` 在开局通过 `LogSquadAndRandomSeed` 记录出战编队 `List<BattleLogger.CharInfo>`（含 `charInstId`、`skinId`、`tmplId`、`skillId`、`skillIndex`、`skillLvl`、`level`、`phase`、`potentialRank`、`favorBattlePhase`、`isAssistChar`、`uniequipId`、`uniequipLevel`）与 `m_randomSeed`；操作条目 `BattleLogger.LogItem` 记录 `timestamp`（浮点逻辑秒数）、`signiture`（`BattleCharacterData.Signiture`，即 `uniqueId + charId`）、`op`、`direction`、`pos`（`GridPosition`）与 `extraInfo`。
- **结算归档（`BattleLogger.AchieveJournal`）**：生成 `BattleLogger.Journal`，包含 `Metadata`（`standardPlayTime`、`gameResult`、`saveTime`、`remainingCost`、`remainingLifePoint`、`killedEnemiesCnt`、`missedEnemiesCnt`、`levelId`、`stageId`、`validKilledEnemiesCnt`）、`squad`、`logs`、`randomSeed` 与 `runeList`。随后由 `AutoBattleConvertUtil.CreateBattleLog` 封装为 `AutoBattleConvertUtil.BattleLog`（附带 `BattleLogMeta`：秘宝/装置/助战等），经 `CompressBattleLog` 压缩后通过 `/quest/saveBattleReplay`（`SaveBattleReplayRequest`）上传服务端。
- **可代理条件与校验**：
  - 关卡需配置 `StageData.CanBattleReplay == true`。在 [stage_table.json](../assets/client_data/stage_table.json) 全量 `3,720` 条关卡数据中，`1,766` 条允许代理作战（如 `main_01-07`、`main_14-01`、`camp_01`），`1,954` 条禁止（如 `main_00-01#f#`、`tr_01`~`tr_04` 等引导/强制关卡及不可重播玩法）；
  - 加载代理前 `AutoBattleConvertUtil.VerifyBattleLog` 校对当前编队干员信息、助战与附加装备是否与录制时一致。
- **NPC 刷出强清占格写入手操撤退录像（`BattleController.CreateNpc` `0x657740`）**：当关卡脚本调用 `CreateNpc` 在已有干员的地块上刷出 NPC 时，代码对占地干员调用 `existingChar.Withdraw(switchToDeadState: false, force: true, manual: true, logAutoWithdraw: false)`——由于传入 `manual: true`，该次脚本强制清格不仅按 `FinishReason.WITHDRAW (4)` 返还部署费用，还会触发 `Character.Withdraw` 写入一条 `BattleLogger.LogManualWithdraw` 手动撤退录像日志，进入代理指挥录制记录。

---

## 4. 代理回放（`ReplayController.Tick`）、帧对齐与自愈逻辑

`ReplayController.Tick(FP playTime)` 按三阶段推进录制日志：

1. **阶段 1（重试滞留操作）**：先遍历 `m_readyLogs`，逐条调用 `_TryExecuteOperation`，成功则从 `m_readyLogs` 移除；
2. **阶段 2（新到点日志入场）**：循环 `Peek` 队首 `m_pendingLogs`，按 `MathUtil.GT(FP(log.timestamp), playTime + m_playTimeCheckCorrection)` 判定——在首个满足 `playTime + m_playTimeCheckCorrection >= FP(log.timestamp)` 的逻辑帧出队执行 `_TryExecuteOperation`；若执行失败且 `m_options.retryFailedLogs == true`，压入 `m_readyLogs` 等待后续帧重试；
3. **阶段 3（代理结束检测）**：当 `playTime > FP(journal.metadata.standardPlayTime)` 且 `gameResult != WIN` 时，置 `m_isEarlyFinished = true` 并派发 `BattleEvent.ON_AUTO_REPLAY_FINISHED (19)`。

**代理部署冲突自愈（`ReplayController._TryExecuteOperation`）**：

- 执行 `SPAWN (0)` 时，若目标格已有可撤退干员且 `!BuildCondition.CanBuildOrOverlap`，代理控制器先强制撤退占地干员，再执行新部署。
- 部署成功后（除非 `DynamicConfig.disableAutoReplayCleanup == true`），倒序清理 `m_readyLogs` 中该干员此前滞留的旧 `WITHDRAW (1)` 日志，避免刚部署即被滞留撤退日志立刻撤走。

**代理单位定位回退与撤退校验（`_FindCharacterBySignitureAndPos` / `_WithdrawInternal`）**：

- **坐标失配静默回退（`BattleController._FindCharacterBySignitureAndPos` `0x66EA70`）**：代理回放按 `(Signiture, GridPos)` 定位目标干员或召唤物时，先调用 `map.TryGetCharacterByPos(gridPos, out ch)` 并校验 `ch.data.uniqueId == signiture.uniqueId`；若该格为空或 `uniqueId` 不匹配，则**静默回退调用 `unitManager.GetFirstCharacterByUid(signiture.uniqueId)`**（`0xB3DA40`），完全丢弃 `gridPos` 坐标约束。`UnitManager.GetFirstCharacterByUid` **仅线性扫描 `characters`（`SideType.ALLY` 阵营桶）**（对中立或转敌的 `Character` 不可见），且由于底层 `UnorderedArray` 删除采用尾元素交换，其返回的首个命中项按**无序桶序**而非部署序或 `instanceUid` 序决定（参见 [战斗加载与战前装配](../engine/battle-loading.md)）；对于共享同一 `BattleCharacterData.uniqueId` 的多体同类召唤物或装置，若预定坐标处的实例已提前离场，该回退会抓取 `ALLY` 桶中首个匹配的其他位置同名实例执行撤退或技能。
- **濒死态撤退与跳过受控校验（`BattleController._WithdrawInternal(Signiture, GridPos)` `0x676320`）**：代理撤退重载经 `_FindCharacterBySignitureAndPos` 定位单位后，仅校验 `Character.aliveOrDying`（允许处于濒死过渡态的单位执行撤退）即调用 `Character.Withdraw(switchToDeadState: false, force: false, manual: true, logAutoWithdraw: false)`；与手操撤退重载 `_WithdrawInternal(Character, PlayerSide)`（`0x6761D0`）相比，该路径**跳过 `Character.IsControllable(opSide)` 校验**。

---

## 5. 失步检测与人工接管

1. **四态检测（`UIAutoBattlePanel.AutoState`）与 [main_text.json](../assets/client_data/main_text.json) 提示文本**：
   - `NORMAL (0)`：回放正常推进；
   - `WARNING (1)`（失误风险）：`ReplayController.hasUnsyncLogs`（`m_readyLogs` 非空，滞留未能同步的操作）或 `BattleController.IsAutoBattleUnsync()` 触发，提示 `"检测到当前代理指挥作战存在失误风险"`（`&&5s54uznxtauxrq4z`）。练度变化导致清怪提前触发 `maxTimeWaitingForNextWave` 跳波（参见 [波次调度、敌人组与胜负](./waves-and-enemies.md)）或技能轴偏移也会造成 `m_readyLogs` 滞留；
   - `ERROR (2)`（代理失误，`UIAutoBattlePanel._CheckErrorOccurred`）：
     - 剿灭模式（`IsCampaign() == true`）：`currentLifePoint < replayController.savedRemainingLifePoint`（漏怪多于录制存档）；
     - 常规关卡（`IsCampaign() == false`）：`currentLifePoint < maxLifePoint`（任意漏怪扣血即触发）；
     - 提示 `"代理指挥作战出现失误 请求人工接管作战"`（`&&erah5fw5f94cxoqh`）；
   - `FINISHED (3)`：收到 `BattleEvent(19)`，提示 `"代理指挥已完成，准备接管作战"`（`&&duewxq6tbb2tp5q8`）。
2. **人工接管**：调用 `BattleController.CancelAutoReplayIfOn()` → `ReplayController.Cancel()`（同步回调 `BattleLogger.OnAutoReplayCancelled`），将 `isAutoReplayOn` 置 `false` 并将控制权转交 `PlayerOperationQueue`。

---

## 6. 数据布局、枚举与运行时依赖

### 6.1 核心类与结构体字段偏移（`2.8.01` [dump.cs](../assets/il2cpp/dump.cs)）

| 类 / 结构体 | 偏移 | 类型与字段名 | 语义说明 |
|---|---:|---|---|
| `BattleController`（`L386837`） | `0xE0` / `0xE8` / `0x118` | `m_logger` / `m_replayController` / `m_playerOpQueue` | 日志器、代理控制器、手操输入队列引用 |
| `BattleController`（`L386837`） | `0x2A8` | `bool m_isAutoReplayOn` | 代理作战激活标志 |
| `ReplayController`（`L386424`） | `0x10` / `0x11` | `bool m_isEarlyFinished` / `Options m_options` | 提前结束标记 / 回放选项（`retryFailedLogs`, `manualTrigSkill`） |
| `ReplayController`（`L386424`） | `0x18` | `BattleLogger.Journal m_journal` | 代理回放原始记录 |
| `ReplayController`（`L386424`） | `0x70` / `0x78` | `Queue m_pendingLogs` / `List m_readyLogs` | 未到点队列 / 已就绪待执行队列 |
| `ReplayController`（`L386424`） | `0x80` | `FP m_playTimeCheckCorrection` | 时间轴对齐修正偏移 |
| `BattleLogger.LogItem`（`L400796`） | `0x00`..`0x28` | `float timestamp`, `Signiture signiture`, `OpType op`, `Dir direction`, `GridPos pos`, `string extraInfo` | 单条玩家操作日志结构 |
| `BattleLogger.Journal`（`L400843`） | `0x00`..`0x50` | `Metadata metadata`, `List squad`, `List logs`, `int randomSeed`, `List runeList` | 完整对局录像结构体 |

### 6.2 核心枚举定义

1. **`PlayerOperationType`**（`L377040`）：`SPAWN = 0`, `WITHDRAW = 1`, `SKILL = 2`, `CHEAT = 3`
2. **`UIAutoBattlePanel.AutoState`**（`L656963`）：`NORMAL = 0`, `WARNING = 1`, `ERROR = 2`, `FINISHED = 3`

### 6.3 运行时依赖与边界

- 关键类保留 xLua `__Hotfix*` 委托槽位以支持热更新逻辑覆写；
- 暂停（`timeScale = 0`）、拖卡子弹时间（`0.2x`）与手操/代理重放边界下的 1 帧漂移受 Unity 原生 `TimeManager` 累加器行为影响。

---

## 7. 参考源码索引

> 所有行号与 RVA 均取自 Client `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1 | `BattleController::_LoadGameInternal` (`0x6702F0`)<br>`BattleController::LoadGameWithRune` (`0x65D610`)<br>`BattleController::LoadAutoReplayGame` (`0x65D1E0`) | 确定性初始化、种子恢复与 2 倍速加载 |
| §2 | `BattleController.PlayerOperationQueue::AppendSpawn` (`0x6D27B0`)<br>`BattleController.PlayerOperationQueue::AppendWithdraw` (`0x6D2A70`)<br>`BattleController.PlayerOperationQueue::AppendTrigSkill` (`0x6D2910`)<br>`BattleController.PlayerOperationQueue::Drain` (`0x6D2C00`)<br>`BattleController.PlayerOperationQueue::_DoExecuteOperation` (`0x6D2E70`)<br>`BattleController.FrameData::DumpToPlayerOpQueue` (`0x6D1C90`)<br>`BattleController::OnTick` (`0x662D60`)<br>`BattleController::ManualFrameTick` (`0x65F710`)<br>`BattleController::PlayerOp_Spawn` (`0x664D60`)<br>`BattleController::PlayerOp_Withdraw` (`0x6651D0`)<br>`BattleController::PlayerOp_TrigSkill` (`0x664E80`)<br>`BattleController::_UpdatePlayerOrReplayInput` (`0x676100`) | 渲染帧操作缓冲、无头步进转储与帧尾输入消费阶段 |
| §3–§5 | `BattleController::CreateNpc` (`0x657740`)<br>`BattleLogger::LogSquadAndRandomSeed` (`0x752750`)<br>`BattleLogger::LogManualSpawn` (`0x7517B0`)<br>`BattleLogger::LogManualWithdraw` (`0x751930`)<br>`BattleLogger::LogManualSkill` (`0x751660`)<br>`BattleLogger::AchieveJournal` (`0x74EC00`)<br>`BattleLogger::OnAutoReplayCancelled` (`0x752B10`)<br>`AutoBattleConvertUtil::CreateBattleLog` (`0x153B540`)<br>`AutoBattleConvertUtil::CompressBattleLog` (`0x153B120`)<br>`AutoBattleConvertUtil::VerifyBattleLog` (`0x153CD70`) | NPC 强清占格传入 `manual: true` 触发返费与写撤退录像<br>操作日志录制、录像压缩校验与取消回放通知 |
| §4–§5 | `BattleController::_FindCharacterBySignitureAndPos` (`0x66EA70`)<br>`UnitManager::GetFirstCharacterByUid` (`0xB3DA40`)<br>`BattleController::_WithdrawInternal(Signiture, GridPos)` (`0x676320`)<br>`BattleController::_WithdrawInternal(Character, PlayerSide)` (`0x6761D0`)<br>`BattleController.ReplayController::.ctor` (`0x692EF0`)<br>`BattleController.ReplayController::Tick` (`0x692530`)<br>`BattleController.ReplayController::Cancel` (`0x6924A0`)<br>`BattleController.ReplayController::get_hasUnsyncLogs` (`0x693120`)<br>`BattleController.ReplayController::_TryExecuteOperation` (`0x692910`)<br>`BattleController::CancelAutoReplayIfOn` (`0x651700`)<br>`BattleController::IsAutoBattleUnsync` (`0x65C5E0`)<br>`UIAutoBattlePanel::UpdateData` (`0x13A3C80`)<br>`UIAutoBattlePanel::_CheckErrorOccurred` (`0x13A3F30`)<br>`UIAutoBattlePanel::TryHookGameOver` (`0x13A33F0`)<br>`UIAutoBattlePanel::EventOnExitAutoBattle` (`0x13A2EE0`) | 代理定位坐标失配回退 `GetFirstCharacterByUid`（仅扫 `ALLY` 桶且无序）、濒死态撤退与跳过 `IsControllable` 校验<br>`m_readyLogs` 对齐回放、占地冲突强撤自愈与 `WARNING`/`ERROR`/`FINISHED` 状态判定 |
