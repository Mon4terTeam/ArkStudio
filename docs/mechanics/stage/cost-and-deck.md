# 费用、待部署区与再部署

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [波次调度、敌人组与胜负](./waves-and-enemies.md) · [代理指挥与操作录制](./auto-replay.md) · [全局 Buff、环境系统与符文](./global-buff-and-runes.md) · [帧循环与攻击节拍](../engine/frame-loop.md) · [属性系统](../combat/attributes.md) · [实体与状态机](../unit/entity-and-states.md) · [天赋体系与模组装配](../unit/talents-and-equips.md)

战斗中的部署资源体系由全局费用管理器（`BattleCostManager`）、部署位上限、待部署手牌区（`Deck` / `Deck.Card`）、手牌双容器修饰管线（`DeckBuffContainer` / `CardBuff`）、原始费用覆写与连携托管机制、再部署冷却与加费公式以及主动撤退返费机制共同构成。在 `BattleController.OnTick` 逻辑帧循环中（参见 [帧循环与攻击节拍](../engine/frame-loop.md)），自然回费阶段与待部署区更新阶段均严格先于在场单位更新阶段执行，玩家操作指令则于帧末的输入消费与代理回放阶段出队结算。

![待部署区、费用回复、波次调度与代理重放管线](../diagrams/core-09-deck-wave-replay.svg)

---

## 1. 全局费用回复与部署位上限

### 1.1 `BattleCostManager` 自然回费与定时精度

`Torappu.Battle.BattleCostManager` 按玩家阵营（`PlayerSide`）独立维护 `CostStatus`、高精度回费定时器 `PrecisePeriodicTimer` 以及回费速率修饰器优先级队列 `PriorityQueue<CostTimerModifier>`：

- **高精度定时器**：自然回费使用保留负余数的 `PrecisePeriodicTimer`，避免 `30 FPS` 离散逻辑帧下因周期余数丢弃造成的长期回费漂移。
- **多修饰器合成（`_RefreshCostTimerModifier`）**：遍历 `m_costTimerModifiers` 中所有 `CostTimerModifier`，对回费周期连乘全部修饰器倍率，并对全部 `lockCost` 标志按位 OR 写入 `m_costAddLocked`：
  $$\text{interval} = \text{m\_originCostIncreaseTime} \times \prod_i \text{mod}_i.\text{scale}$$
  更新 `BattleOptions.costIncreaseTime` 后调用 `PeriodicTimer.ResetButKeepProgress(costTimer, FP(interval))`，在回费速率变更时按原比例保留当前读条进度。
- **每帧回费（`UpdateCost`）**：
  1. 校验 `m_costLockReason == 0 && !m_costAddLocked && cost < maxCost && timer.isValid`；
  2. 若当前 `cost < 0`，将本帧步长 `dt` 乘以 `FP(m_negativeRecoveryMultiplier)`（默认 `0.5`）；
  3. 推进 `PrecisePeriodicTimer`，对每个达成的周期在循环内执行 `SetCost(++cost)` 与 `timer.Next()`。
- **直接覆写周期与修饰器注销边界**：
  - **`SetCostIncreaseTime`**：仅在 `m_controller.isPlaying` 为真时执行，直接覆写全局静态字段 `BattleOptions.COST_INCREASE_TIME` 并对指定阵营调用 `ResetButKeepProgress`，既未同步更新实例基准 `m_originCostIncreaseTime`，也未对 `value <= 0` 做下限钳制。因此后续一旦发生 `AddCostTimerModifier` 或 `RemoveCostTimerModifier` 触发 `_RefreshCostTimerModifier`，回费间隔将按原基准重算并冲掉本次修改；在双阵营模式下，单阵营调用还会经全局静态字段跨阵营影响 `get_costTimerPeriodTime()`；
  - **`RemoveCostTimerModifier`**：倒序遍历 `m_costTimerModifiers[side]` 时先校验 `mod.source.isValid`，仅当来源 `ObjectPtr<Entity>` 仍有效时才比对并移除；若来源实体在销毁失效后才延迟注销，失效条目会被跳过而既不匹配也不清理，从而遗留孤儿修饰器持续生效。
- **外部费用修改（`BattleController.ModifyCost`）**：构造 `Modifier.NewCost` 并经 `_ApplyGlobalModifier` 结算，可被全局 Buff 或事件监听拦截改写。

### 1.2 费用上下限与负费用机制

- **上下限状态与全局修饰器入口**：`CostStatus` 同时维护 `cost`、`minCost` 与 `maxCost`。初始 `maxCost` 由 `LevelData.Options.maxCost` 加载，局内可经 `BattleOptions.ModifyMaxCost` / `ModifyMinCost` 及 `BattleCostManager.SetMaxCost` / `SetMinCost` 调整，并受 `BattleOptions.MAX_COST_CEIL` 约束。通过战斗主控入口 `BattleController.ModifyMaxCost` / `ModifyMinCost`（`0x660D00`）修改时，须满足 `isPlaying == true`（非运行态静默返回 `false`），并分别构造 `Modifier.TargetType.MAX_COST (6)` / `MIN_COST (7)`（`Modifier.NewMinCost`）经 `_ApplyGlobalModifier` → `_DoApplyGlobalModifier`（`0x66D5A0`）结算，受模式钩子与全局 Buff 拦截。
- **负费用回复减速**：`minCost` 支持负值，配合 [gamedata_const.json](../assets/client_data/gamedata_const.json) 词条 `ba.costlowerbound`（`"部署费用可降低至部署费用下限；部署费用小于0时部署费用自然回复速度-50%"`），当 `cost < 0` 时自然回费步长减半（`m_negativeRecoveryMultiplier = 0.5`）。
- **负费用条件节点（`Nodes.CheckCost.Execute`）**：当节点标志 `_considerNegativeCost` 为 `false` 时，直接比较 `FP(cost)` 与 `Abs(req)`；开启时改为比较 `FP(cost) - Abs(req)` 与 `FP(BattleController.GetMinCost(side))`，以判断预支费用后是否仍不低于费用下限。
- **锁费原因栈（`CostLockReason`）**：`NONE (0)`、`DIALOG_SHOW (1)`、`AUTOCHESS_REST (2)`、`SANDBOX_V3_WAIT_BASE (3)`、`VASE_MODE (4)`；任意非零原因均会暂停自然回费。

### 1.3 部署位上限（`characterLimit`）

- 干员部署位上限在 `BattleController.LoadGameWithRune` 中初始化，并钳制于区间 **`[0, 99]`**，由 `BattleController.m_characterLimitDict` 按阵营保存，局内可通过 `BattleController.ModifyCharacterLimit` 与 `UnitManager`（`GetPlayerCharacterCnt` / `SetPlayerCharacterCnt` / `Register` / `Unregister`）维护。局内修改经 `_DoApplyGlobalModifier`（`CHARCTER_LIMIT = 3`）与 `_SetNumCharacterLimit`（`0x674FE0`）写入：非运行态（`!isPlaying`）时静默放弃写入并返回旧值，运行态下将 `side == 0` 映射至 `get_playerSide()` 后同样**硬钳制于 `[0, 99]`**。
- **剩余可用部署位查询（`GetRemainingAvailableCharacterCnt` `0x65C0C0`）**：计算 `m_characterLimitDict[playerSide] - unitManager.GetPlayerCharacterCnt(playerSide)` 并对结果执行 `>= 0` 下限钳制（避免部署位上限动态下调后出现负数）。
  - 与 `GetNumCharacterLimit` 等同类查询接口不同，`GetRemainingAvailableCharacterCnt` **未对 `playerSide == 0` 执行 `get_playerSide()` 阵营映射**，而是直接以原始 `playerSide` 查询 `m_characterLimitDict`，在非默认阵营的多阵营场景下传入 `0` 会查询错误阵营或触发字典越界。
- **干员卡部署位前置拦截（`Deck.CharacterCard.CheckBuildable` `0x718C10`）**：干员卡在转调基类 `Deck.Card.CheckBuildable` 前，先校验 `!BattleController.instance.isLegionMode && this.occupiedRemainingCharacterCnt`；条件满足且 `BattleController.instance.GetRemainingAvailableCharacterCnt(this.playerSide) <= 0` 时直接返回 `false`。在保全派驻模式（`BattleController.isLegionMode == true`）下直接旁路该剩余部署位拦截，放行进入基类校验以支持满部署位时的叠放与替换。
- 单张卡牌可通过 `m_dontOccupyDeployCnt` 与 `m_dontOccupyMaxDeployCnt` 标记不占用常规部署位或不受最大部署位上限约束。

---

## 2. 待部署手牌区（`Deck`）与排序规则

### 2.1 卡牌容器、策略状态与界面联动

`Torappu.Battle.Deck` 管理单方玩家的全部可部署卡牌，内部维护三套核心容器：
- `m_cardMap`（`Dictionary<uint, Deck.Card>`）：按 `uniqueId` 索引全部卡牌（含干员与召唤物）；
- `m_tokenMap`（`Dictionary<uint, Deck.TokenCard>`）：单独索引召唤物与装置卡；
- `m_cards`（`Deck.Card[]`）：有序手牌数组，供 UI 卡槽列表展示与 `CardUtil` 按位置（左/中/右/相邻）筛选目标。

`Deck` 同时持有手牌事件回调（`onCardListChanged`、`onCardCostChanged`、`onCardEffectChanged`、`onCardAppearanceChangedE`、`onCardSpawn`、`onPlayCardAnim`）、战前修饰器列表（`m_deckModifiers`、`m_deckLikeRuntimeCostModifiers`、`m_deckMiscModifier`）、动态卡组光环列表（`m_deckAuras` 及重入锁 `m_isInDeckAuraLock`）、部署操作详情追踪器（`m_spawnDetailsTracker`）、原始费用覆写管理器（`m_rawCostOverrideManager`）与托管卡牌 Buff 控制器（`m_managedCardBuffController`）。`Deck.Card` 本身不持有 `RefreshCost` 方法，而是通过 `get_cost` / `get_rawCost` 实时求值，并在 `_UpdateCardBuff` 等变动点派发 `Deck.OnCardCostChanged` 驱动 `Torappu.Battle.UI.UICard.RefreshCost`（以及配套的 `RefreshRespawnTime`、`RefreshEffect`、`RefreshCardAppearanceE`）刷新界面显示。

`Deck.Card` 派生出两类具体卡片：
1. **`Deck.CharacterCard`**：常规干员卡，`cardPolicy` 固定返回 `DEFAULT (0)`（在干员单卡流程中受唯一部署与再部署计时器控制）；
2. **`Deck.TokenCard`**：召唤物/装置卡，额外维护 `m_cardPolicy`、`m_hostIsAlive`（宿主存活状态）、`m_spawnedCnt`、`m_rechargeOnlyOnce`、`m_rechargeCnt`、`m_isInfinity`、`m_ignoreExcludeFromBattle`、`m_notShowInDeck`、`m_asRewardCardInLegionMode`、`m_isRallyPoint`、`maxDeployCnt`（同时在场数量上限）与 `maxDeckStackCnt`（待部署区堆叠上限 `MAX_DECK_STACK_CNT`）。

`Deck.Card.CardPolicy` 与 `Deck.Card.State` 共同决定卡牌在手牌中的调度行为：
- **`CardPolicy`**：`DEFAULT = 0`、`UNIQUE = 1`（场上唯一）、`QUEUED = 2`（多张堆叠/排队充能，对应 `maxDeckStackCnt > 0` 的装置与陷阱卡，可同时持有多个充能计数与场上并发上限）；
- **`State`**：`NONE = 0`、`READY = 1`、`USING = 2`（已在场且不可重复部署）、`RESPAWNING = 3`（再部署冷却中）、`QUEUING = 4`。

- **`Deck.TokenCard` 充能、预览与在场计数边界**：
  - **常规充能与强制扩容充能（`Recharge` `0x72BE40` / `ForceRecharge` `0x72AE80`）**：两者均在 `isInfinity == true` 时早退，准入门控为 `timing != NORMAL (0) || !m_rechargeOnlyOnce (+0x1F4) || m_rechargeCnt (+0x1F8) <= 0`。`m_rechargeOnlyOnce` 仅阻断 `NORMAL (0)` 充能，而 `ON_FINISH (1)` 可绕过单次限制，但随后仍会在 `m_rechargeOnlyOnce == true` 时递增 `m_rechargeCnt` 消耗唯一配额（从而封锁后续 `NORMAL` 充能）。剩余持有数 `m_remainingCnt` 按 `refreshRemainingCnt` 置为 `Min(maxDeckStackCnt, cnt)` 或累加为 `Min(maxDeckStackCnt, m_remainingCnt + cnt)`（无 `>= 0` 下限钳制）；当 `cardPolicy == CardPolicy.QUEUED (2)` 且 `timing == ON_FINISH (1)` 时，同步更新 `m_queuedRespawnCnt (+0x170) = Clamp(m_queuedRespawnCnt + cnt, 0, m_remainingCnt)` 使返卡进入排队冷却。与 `Recharge` 不同，`ForceRecharge` 还会永久扩容 `maxDeckStackCnt += cnt`，并在 `extendMaxDeployCnt == true` 时同步永久扩容 `maxDeployCnt += cnt`（均无下限钳制）。
  - **预览 Dummy 职业掩码分流（`CreateDummy` `0x72AD00`）**：当 `m_dataToShow (+0x28) != null` 且命中 8 常规职业掩码 `BattleUtil.CheckProfessionMask(639 /* CHARACTER */, m_dataToShow.profession, false)`（如经 `MockAppearance` 将召唤物卡外观替换为常规干员）时，分流调用 `BattleController.CreateCharacterDummy`；否则调用 `BattleController.CreateTokenDummy`。
  - **在场计数实时读取与无下限钳制（`OnSpawned` `0x72BD80` / `OnRecycle` `0x72BC70`）**：两者在调用基类方法后均实时读取可变属性 `dontOccupyMaxDeployCnt`（实体实例本身不保存部署时刻快照），仅当为 `false` 时分别执行 `++m_spawnedCnt (+0x1F0)` 与 `--m_spawnedCnt (+0x1F0)`，且 `OnRecycle` 无 `>= 0` 下限钳制。因 `SpawnPrefab → OnSpawned` 执行于 `FinishCardBuffsOnSpawned` 之前，当卡牌携带一次性（`UNTIL_NEXT_SPAWN`）或限时（`LIMITED`）`CardBuff` 临时赋予 `dontOccupyMaxDeployCnt = true` 时，部署阶段跳过递增而退场进入 `OnRecycle` 时该标志已恢复为 `false`，会执行不对称递减（使 `m_spawnedCnt` 错扣甚至变为负数）；反之若部署时为 `false`、回收时被临时附加 `dontOccupyMaxDeployCnt = true`，则会跳过递减造成计数残留。

- **跨手牌遍历多模式分流（`BattleController.ForeachCard` `0x65ACA0`）**：全卡组操作入口按当前玩法模式决定目标阵营——当处于协作或自走棋模式（`isCooperateMode || isAutoChessMode (15)`）时，**忽略入参 `selectSide`**，经 `ForeachActiveDecks` 遍历 `m_sortedActivePlayers` 中的全部活跃卡组；其余模式下，仅当 `isPvpOrSeperateMode == true` 时按入参 `selectSide` 查询 `GetDeck(selectSide)`，否则（含常规单人局）同样忽略 `selectSide`，硬编码操作 `GetDeck(PlayerSide.DEFAULT /* 0 */)`。

### 2.2 开局排序与局内动态排序

手牌在开局预处理阶段与局内费用变化阶段采用两套排序比较器：

1. **开局手牌全排序链（`DefaultGameMode.<SortDeck>b__74_0`）**：严格按 5 级主键排序：
   1. `isPredefined` 升序（自有卡排在关卡预置卡之前）；
   2. `BattleCharacterData.isAssistChar`（`data + 0x93` / `147` 字节字段）升序（自有干员排在助战干员之前）；
   3. `card.cost` 升序；
   4. `ProfessionCategory` 枚举升序；
   5. `card.key`（`charId`）字典序。
2. **局内动态重排（`Deck.Compare(Card lhs, Card rhs)`）与 `IDeckAura` 驱动边界**：
   - **排序比较器（`Deck.Compare`）**：重排 `m_cards` 时（特定模式可经 `DefaultGameMode.SortDeck` 覆写）采用两级主键：
     1. **第一主键**：`cost` 升序（费用越低排越前）；
     2. **第二主键**（费用相等时）：校验 `(profession & 0x27F /* ProfessionCategory.CHARACTER = 639 */) == profession`，常规干员卡排在召唤物/装置卡（`TOKEN | TRAP`）之前；
     3. 两键皆相等时返回 `0`（保持相对次序）。
   - **触发条件与 `SortDeckRuntime` / `OnCardListChanged` 边界**：
     - `Deck.OnCardListChanged(Card newCard)` 仅在 `newCard != null` 时派发 `gameMode.OnCardListChanged(newCard)`，并无条件触发 UI 回调 `onCardListChanged`；该函数**既不检查 `m_shouldSortDeckAfterCostChange`，也不置位 `m_shouldSortThisFrame` 或触发重排**。费用变动自动重排仅由 `Deck.OnCardCostChanged` 与 `Deck.OnCardRecycle` 在 `m_shouldSortDeckAfterCostChange == true` 时置位 `m_shouldSortThisFrame` 驱动，需要即时重排的路径（如换费节点）必须显式调用 `SortDeckRuntime`。
     - **`BattleController.SortDeckRuntime(PlayerSide side, IComparer<Deck.Card> sorter)`**（`0x668AF0`）：`BattleController` 类内唯一重载，第 2 参数为比较器接口 `IComparer<Deck.Card>`（传 `null` 时回退为 `deck` 自身，即 `Deck.Compare`）。执行时先对 `deck.cards` 就地调用 `CollectionExtensions.StableBubbleSort<Deck.Card>` 维持等值键的相对次序，再调用 `gameMode.SortDeckRuntime(deck.cards)` 允许模式层二次覆写，最后触发 `deck.OnDeckSorted()`。
   - **活跃光环对自动重排开关的驱动（`AddDeckAura` / `RemoveDeckAura` / `Compare(DeckAruaWrapper, DeckAruaWrapper)`）**：
     - `m_shouldSortDeckAfterCostChange`（`+0xB1`）默认关闭，完全由 `m_deckAuras` 中的活跃 `IDeckAura` 动态驱动。`AddDeckAura` 与 `RemoveDeckAura` 入口均会先置重入锁 `m_isInDeckAuraLock (+0xB0) = true` 并清零 `m_shouldSortDeckAfterCostChange = false`，末尾再遍历 `m_deckAuras`——只要存在至少一个 `wrapper.isActive == true` 的光环即置为 `true`，全部活跃光环注销后回落为 `false`；
     - `AddDeckAura` 先通过 `Compare(DeckAruaWrapper, DeckAruaWrapper)` 按 `overrideId`（`StringComparison.Ordinal`）升序、再按 **`priority` 升序**（数值越小越靠前）排序，随后顺序遍历并维护 `usedIds`：命中 `usedIds` 且已激活者执行 `OnDisable`，否则未激活者执行 `OnEnable` 并写入 `usedIds`。当同 `overrideId` 已有高优先级（`priority` 更小）且已激活的光环 A、后加入低优先级光环 B 时，遍历到 A 因 `A.isActive == true` 跳过未激活分支而不向 `usedIds` 写入该 `overrideId`，导致后入低优先级光环 B 同样被激活并与 A 共存；仅当新光环优先级严格高于旧光环（排在旧光环之前）时，才会写入 `usedIds` 并压制旧光环；
     - `RemoveDeckAura` 倒序定位匹配引用执行 `OnDisable` 与 `RemoveAt` 后仅重算 `m_shouldSortDeckAfterCostChange`，**不会重新竞选 `overrideId`，也不会唤醒此前被压制的同 `overrideId` 低优先级光环**（其保持 `isActive == false` 直至下次发生 `AddDeckAura`）；
     - 重入锁处于激活态（`m_isInDeckAuraLock == true`）时，任何嵌套调用的 `AddDeckAura` 与 `RemoveDeckAura` 均直接空返回并静默丢弃，不会排队重试。

### 2.3 原生配置表手牌与召唤物参数样本

以下数据摘自 [character_table.json](../assets/client_data/character_table.json)（满级精二基准）：

| 类型 | 实体 ID（名称） | `Cost` / `RespawnTime` | `MaxDeployCount` / `MaxDeckStackCnt` |
|---|---|---:|---:|
| 干员 | `char_237_gravel`（砾） | `8` / `18` | `1` / `0` |
| 干员 | `char_1028_texas2`（缄默德克萨斯） | `10` / `18` | `1` / `0` |
| 干员 | `char_151_myrtle`（桃金娘） | `10` / `70` | `1` / `0` |
| 干员 | `char_2023_ling`（令） | `12` / `70` | `1` / `0` |
| 召唤物 | `token_10013_robin_mine`（“夹子”） | `3` / `5` | `10` / `9` |
| 召唤物 | `token_10020_ling_soul3`（“弦惊”） | `23` / `20` | `1` / `0` |
| 召唤物 | `token_10051_radian_tower1`（戴乌） | `18` / `20` | `3` / `5` |

---

## 3. 部署费用计算、再部署冷却与撤退返费

### 3.1 原始费用覆写与再部署加费公式（`Deck.Card.get_rawCost`）

权威常量定义于 `Torappu.Battle.Consts`：`CHARACTER_RESPAWN_COST_MULTIPLIER = 0.5f`、`CHARACTER_RESPAWN_COST_MAX_MULTIPLIER = 2.0f`。其中 `2.0f` **为总倍率上限而非增量**，常规对应第 1/2/3 次部署 `1.0x → 1.5x → 2.0x` 封顶。

`Deck.Card.get_rawCost` 的完整求值顺序严格分为三步——先取基础属性费用，再执行单槽位原始费用覆写，最后施加再部署加费倍率并向下取整：

```csharp
// 1. 读取卡牌属性快照的基础费用（已包含战前 DeckModifier 与在手 DeckBuff 的属性修正）
int rawCostData = this.attributes.cost;

// 2. 原始费用覆写（先于再部署加费倍率）：命中则整值替换基础费，仅 minCost > 0 时钳制下限
if (m_deck.TryGetOverrideRawCostData(this.uniqueId, out int overrideCostData))
    rawCostData = overrideCostData;

// 3. 计算再部署加费倍率上限与当前倍率，先乘再向下取整
FP maxMult = TSMath.Max(FP(1), m_respawnCostMaxMultiplier + m_respawnCostMaxMultiplierOffset); // 默认 2.0
FP curMult = FP(1) + m_respawnCostMultiplier * FP(m_respawnCostMultCnt);                       // 每次回收 +0.5
int rawCost = MathUtil.FloorToInt(FP(rawCostData) * TSMath.Min(maxMult, curMult));
```

由此顺序可知：被 `DeckRawCostOverrideManager` 替换后的基础费用仍会随卡牌自身的 `m_respawnCostMultCnt` 按倍率递增；而 `CardBuff` 的绝对偏移与缩放倍率则在 `get_rawCost` 之后于 `get_cost` 中结算。

### 3.2 运行时费用公式（`Deck.Card.get_cost` & `CalculateRuntimeCardCost`）

`Deck.Card.get_cost()` 读取 `m_costDelta`、`this.rawCost` 与 `m_rawCostScale`，调用 `BattleFormula.CalculateRuntimeCardCost(costDelta, rawCost, rawCostScale)`，严格先进行乘法缩放并向下取整，再叠加绝对费用偏移并钳制至 `[0, BattleOptions.MAX_COST_CEIL]`：

```csharp
int scaled = MathUtil.FloorToInt(FP(rawCost) * rawCostScale); // 先乘法再向下取整
return Clamp(scaled + costDelta, 0, BattleOptions.MAX_COST_CEIL);
```

单位部署完成后，`Deck.ApplyDeployCostPostDelta` 会依据 `BattleCostManager.deployCostPostDelta` 与 `deployCostPostDeltaMinCost` 对费用进行部署后追加偏移修正。

### 3.3 再部署倒计时（`Deck.Card.OnTick`）与冷却修正

每逻辑帧的待部署区更新阶段由 `Deck.OnFixedUpdate` 驱动 `Deck.Card.OnTick(FP dt)`，严格按四阶段执行：
1. **再部署/排队计时器推进**（仅当 `state == RESPAWNING (3) || state == QUEUING (4)`）：
   - 若 `m_respawnDisabled` 为真，调用 `m_respawnTimer.MarkInvalid()` 终止计时；
   - 否则若 `!m_respawnTimerStopped`，推进触发即归零的 `PeriodicTimer`；
   - 计时到期时：若 `cardPolicy == QUEUED (2)` 且 `m_queuedRespawnCnt > 0`，先递减 `m_queuedRespawnCnt`，若递减后仍 `> 0` 则以 `m_newRespawnTimePeriod` 重置计时器并保持 `QUEUING (4)`，否则切回 `READY (1)`；
2. **限时 `CardBuff` 清理**：倒序遍历 `m_timeLimitedCardBuffs`，调用 `CardBuff.OnTick(dt)` 并移除到期条目；只要本帧移除了至少一条限时 Buff，循环结束后统一触发一次 `_UpdateCardBuff()`；
3. **卡牌持续修饰器更新**：正序遍历 `m_cardModifiers`（`ICardModifier`，如 `CardHoldTalent` 派生的 `Thorn2CardModifier`、`SharedDataBbModifier`、`ConditionBuildableModifier` 等），调用 `OnTick(this, dt)`；
4. **特效插件更新与显隐同步**：正序推进 `m_cardEffectPlugins` 的 `OnTick(dt)`，并按 `!this.isHidden` 同步 `m_runTimeCardEffectPlugins` 对应对象的激活状态。

再部署冷却的重置与运行时修改由以下接口分工负责：
- **`Deck.Card.ResetRespawnTime`**：直接读取 `this.attributes.respawnTime`（而非 `m_newRespawnTimePeriod`），钳制 `>= 0` 后重置 `m_respawnTimer`；需要沿用 `CardBuff` 修正周期时则调用 `ResetRespawnTimeUseItsNewRespawnTimePeriod` 或 `RefreshRespawnTimerUsingCurrentPeriod`；
- **`RuntimeRespawnTimeModifier`**：在 `CardBuff` 三趟求值中，第一趟（`ApplyFirstPass`）支持固定覆写（`+0x20` / `+32`）、绝对累加偏移、禁用再部署（`+0x39` / `+57`）、冻结计时器（`+0x3A`）及是否累计再部署加费次数标志（`+0x3B`）；第二趟（`ApplySecondPass`）执行比例缩放；终趟（`ApplyModifierFinalPass`）执行 `[m_minValue, m_maxValue]` 区间钳制；
- **`RemainingRespawnTimeModifier`**：第一趟与第二趟直接修改冷却中的 `remainingRespawnTime` 与 `respawnTimeMaxMult`；

### 3.4 撤退返费（`Character.Withdraw` / `FinishWithReplace` / `WithdrawByLevel`）与退场边界

权威常量定义于 `Torappu.Battle.Defaults`：`WITHDRAW_COST_RECOVER_RATIO = 0.5f`、`MAX_WITHDRAW_COST_RATIO_OF_RAW_COST = 1.0f`。

1. **召唤物特例**：`Token.get_allowWithdrawGainCost()` 固定返回 `false`，召唤物默认撤退不返还费用。
2. **干员撤退返费（`Character.Withdraw(switchToDeadState, force, manual, logAutoWithdraw)`）**：
   - 派发关卡脚本撤退事件（`GameLevelEvent.ON_ANY_CHARACTER_WITHDRAW = 2`）；
   - 若 `allowWithdrawGainCost == true`，执行：
     ```csharp
     int baseRefund = (int)Math.Floor(entity.cost * m_withdrawCostRecoverRatio);        // 向下取整
     int maxRefund  = (int)Math.Ceiling(rawCost * _maxWithdrawCostRatioOfRawCost);      // 向上取整
     if (m_limitMaxWithdrawCostByDeployUse && m_deployCostThisTime > maxRefund)
         maxRefund = m_deployCostThisTime;
     int refund = Math.Min(baseRefund, maxRefund);
     BattleController.ModifyCost(refund, this, playerSide, ...);
     ```
     需注意基础返费 `baseRefund` 采用**向下取整（`Math.Floor`）**，而返费上限 `maxRefund` 采用**向上取整（`Math.Ceiling`）**——当 `_maxWithdrawCostRatioOfRawCost` 非整数且 `rawCost * ratio` 带小数时，上限按向上取整结算；
   - 按参数映射退场原因并调用 `Character.FinishMe`：`switchToDeadState ? DEADLIKE_WITHDRAW(5) : (manual ? WITHDRAW(4) : SILENT_WITHDRAW(6))`；手动撤退同时记录 `BattleLogger.LogManualWithdraw`。
3. **替换退场（`Character.FinishWithReplace`）与关卡强制撤退（`Character.WithdrawByLevel`）**：
   - **`Character.FinishWithReplace(Character character)`**：替换退场同样校验虚属性 `allowWithdrawGainCost`，为 `true` 时执行与 `Withdraw` 完全一致的返费算式（含 `Math.Ceiling` 上限与 `m_deployCostThisTime` 联动保护）并调用 `BattleController.ModifyCost`；随后将替换者 `character` 压入 `Entity.context` 指针栈（`ContextPtrStack<Entity>.Push`），调用 `FinishMe(Entity.FinishReason.REPLACED = 9)`，最后执行 `Pop`；
   - **`Character.WithdrawByLevel()`**：关卡脚本强制撤退入口。仅在 `Entity.unfinished` 为真时先派发关卡脚本事件 `GameLevelEvent.ON_ANY_CHARACTER_WITHDRAW (2)`，随后直接调用 `FinishMe(Entity.FinishReason.MOVE_LIKE_RESPAWN_EXTERNAL = 12)`，**不调用 `ModifyCost`（零返费）**；由于原因码为 `12` 而非 `WITHDRAW (4)` / `SILENT_WITHDRAW (6)`，严格按常规撤退原因码判定的效果不会被触发。
4. **阵亡与假死边界**：
   - 击杀退场（`HP_ZERO` / `FALLDOWN`）走 `Unit.OnHpZero` → `Character.FinishMe`，不经过撤退返费分支，不返还部署费用；
   - 真假死亡与替身机制走 `Character.DoFakeDeath`（参见 [实体与状态机](../unit/entity-and-states.md)），不触发退场与卡牌回收。

---

## 4. 手牌区运行时修饰管线

![手牌区双容器、费用覆写与干员透传管线](../diagrams/stage-deck-modifiers.svg)

### 4.1 双容器架构：`m_deckBuffContainer` 与 `m_cardBuffs`

`Deck.Card` 不存在单一通用 Buff 容器，而是按作用层级与是否透传给实体，将手牌增益拆分为两条正交管线：`m_deckBuffContainer`（`+0x138`）与 `m_cardBuffs` / `m_timeLimitedCardBuffs`（`+0x140` / `+0x148`）。

#### （1）`m_deckBuffContainer`（属性快照修饰与实体透传）

`Deck.Card.DeckBuffContainer` 通过对象池管理 `DeckBuffWrapper`（封装 48 字节 `DeckBuff`、`Blackboard`、`stackCnt`、`overrideBuffKey` 与 `m_instanceUid`，实现 `IAttributesModifier`、`IAttributesDataProvider<AttributeType>` 与 `IComparable<DeckBuffWrapper>`）。其修饰一方面可在卡组/在手阶段写入 `ObscuredAttributesSnapshot`（修改 `maxHp`、`atk`、`def`、`magicResistance`、`cost`、`blockCnt`、`respawnTime`、`maxDeployCount`、`maxDeckStackCnt`）并维护卡面 `CardEffectType` 引用计数，另一方面会在干员部署时随 `BuildParam` 透传落地为实体 `Buff`。

- **无条件入表（`AddDeckBuffWithKey`）**：从对象池分配 `DeckBuffWrapper`，拷贝 `DeckBuff` 并写入 `overrideBuffKey` 后**无条件追加到 `m_deckBuffs`**，不在此处执行去重、合并或 `OverrideType` 裁决；紧接着调用 `_DoUpdateAttributeModifier(wrapper, isAdd: true)` 与 `m_card._OnDeckBuffAdded(wrapper)`。
- **移除与回池（`_RemoveDeckBuff`）**：若 `wrapper.data.buff != null` 先递减卡面 `CardEffectType` 计数；在 `wrapper` **仍位于 `m_deckBuffs` 中时**调用 `_DoUpdateAttributeModifier(wrapper, isAdd: false)`（保证容器内的 `Contains` 检查与同 key 扫描可见该项）；最后执行 `m_deckBuffs.RemoveAt(index)` 并回池。
- **属性修饰四分支裁决（`_DoUpdateAttributeModifier`）**：前置校验 `m_card != null && wrapper != null && wrapper.buff != null && wrapper.checkAffectInDeckAndDummy` 且 `m_deckBuffs.Contains(wrapper)`（不满足则报错返回）；随后依据 `BuffData.OverrideType` 执行四分支仲裁：
  1. **`UNIQUE (2)`**：不与其他条目竞争，直接调用 `m_card._ApplyAttributeModifier(wrapper, isAdd)`；
  2. **`DEFAULT (0)` / `EXTEND (3)` / `EXTEND_TIME (4)`**：扫描 `m_deckBuffs` 中同 `buffKey` 且 `instanceUid` 不同的其他条目（若发现 `overrideType` 不一致，抛出 `InvalidOperationException`），全部压入静态优先队列 `s_deckBuffsByPriority`（优先级由 `DeckBuffUtil.CalculateDeckBuffPriority` 计算）。无竞争者时直接应用/卸载；存在竞争者时分别比对加入 `wrapper` 前后的队首元素 `v40` 与 `v43`，仅当 `v40.instanceUid != v43.instanceUid`（冠军归属变化）时执行切换——添加态先卸旧冠军 `v40` 再挂新冠军 `v43`，移除态先卸当前冠军 `v43` 再恢复次高优先级条目 `v40`，末了清空 `s_deckBuffsByPriority`；
  3. **`STACK (1)`**：遍历 `m_deckBuffs` 统计同 `buffKey` 总条目数 `v23`，并将全部层数与属性修饰**集中挂载于列表首个匹配项 `v22`**。因添加时已入表、移除时尚未出表，变动前旧层数在 `isAdd == true` 时为 `v23 - 1`（目标 `v23`），在 `isAdd == false` 时为 `v23`（目标 `v23 - 1`）。层数上限从 `v22.blackboard` 读取（`blackboard == null` 时上限保持 `0`，且实测 `DeckBuffWrapper.GetValue` 仅读取黑板数值）并 `Clamp`；若旧层数 `> 0` 先卸载 `v22`，写回新 `v22.stackCnt` 后若新层数 `> 0` 再重新挂载；
     - <span class="client-bug-badge">客户端 Bug</span> **移除 `STACK` 首项引发手牌失效与跨卡对象池污染（实机已证）**：当移除的恰为首个匹配项 `v22`（`index = 0`）且剩余层数仍 `> 0` 时，`_DoUpdateAttributeModifier` 先把即将出表的 `v22` 重新挂回 `card.attributes.m_attributeModifiers`，紧接着 `RemoveAt(0)` 将 `v22` 回收到全卡组共享的 `ObjectPool<DeckBuffWrapper>`（清空 `uid/buffKey/data.buff`），而剩余的 `w1` 从未注册：结果**手牌中剩余层数的属性与减费修饰彻底丢失**（部署时按原价扣费，但落地后 `Character._SpawnDeckBuffs` 仍从 `m_deckBuffs` 生成实体 Buff）；更严重的是，即使随后把该卡全部层数清零，僵尸 `v22` 仍永久滞留在原卡 `m_attributeModifiers` 内——当**其他干员手牌**调用 `AddDeckBuff` 从共享池复用同一 `DeckBuffWrapper` 实例时，会原地覆写原卡泄漏槽位的属性修饰，触发跨卡污染。对比移除次项（`index = 1`）则完全正常。
  4. **其余枚举值（`> 4`）**：直接返回。
- **进手与离手触发（`OnCardPutInHand` / `OnCardGetOffHand` & `_AffectDeckBuff`）**：两者均**倒序遍历** `m_deckBuffs`（`Count - 1 .. 0`），分别检查 `DeckBuff.CheckAffectInHand` 与 `DeckBuff.CheckAffectGetOffHand`，命中时调用 `Deck.Card._AffectDeckBuff(wrapper)`（`0x7014F0`），通过 `TouchPrefab` 借用临时 Dummy 实体执行对应 `DeckBuff` 效果（`TouchPrefab` 失败时抛出 `ResourceException`），不仅限于静态属性快照修饰。
- **部署清理与特化部署豁免（`FinishDeckBuffsOnSpawned`）**：接收当前 `AdvancedCardBuildState`，倒序遍历 `m_deckBuffs`。对 `DeckBuffLifeType.UNTIL_NEXT_SPAWN (1)` 条目，当且仅当 **`wrapper.data.ignoreSpecialBuild == true && (state & AdvancedCardBuildState.IN_SPECIAL_BUILD) != 0`** 时豁免保留，否则调用 `_RemoveDeckBuff` 消耗；`DeckBuffLifeType.ALL_THE_TIME (0)` 永不由此函数清理。

#### （2）`m_cardBuffs` / `m_timeLimitedCardBuffs`（卡牌运行时状态三趟求值）

`Deck.Card.CardBuff` 负责修改卡牌自身的动态费用、再部署周期、剩余再部署时间、部署位占用、额外可部署地块、禁部署与特化部署标记，不直接转化为实体 `Buff`。其生命周期由 7 种 `CardBuff.LifeType` 定义：

| `LifeType` 枚举值 | 数值 | 生命周期与清理时机 |
|---|---:|---|
| `UNTIL_NEXT_SPAWN` | `0` | 下次部署时由 `FinishCardBuffsOnSpawned` 直接移除 |
| `HOLD_BY_BUFF` | `1` | 跟随来源实体 `Buff`（`m_owner`）存活，来源失效后在 `_UpdateCardBuff` Pre-pass 清理 |
| `ALL_THE_TIME` | `2` | 整场常驻，仅由显式 `FinishCardBuff*` 或 `RemoveCardBuff*` 移除 |
| `UNTIL_NEXT_SPAWN_SYNC_WITH_BUFF` | `3` | 下次部署与来源 `Buff` 结束取先到者；部署时向来源 `Buff` 扣层/标记结束 |
| `IMMEDIATELY` | `4` | 当次 `_UpdateCardBuff` 结算生效后即在 Post-pass 移除（常用于即时缩减剩余 CD） |
| `UNTIL_NEXT_SPAWN_DECK_TRIGGER_ONCE` | `5` | 任意持有同 key 的卡牌触发部署后，由全卡组统一移除同 key 条目 |
| `LIMITED` | `6` | 同步登记入 `m_timeLimitedCardBuffs`，每帧在 `OnTick` 递减 `m_remainingTime` 到期移除 |

- **添加入口（`AddCardBuff`）**：无条件追加到 `m_cardBuffs`（不做 `key` / `stackKey` 去重）；若 `lifeType == LIMITED (6)` 则同步加入 `m_timeLimitedCardBuffs`；若 `cardAnimOnPlay` 非空则触发 `m_deck.OnPlayCardAnim`；最后立即调用 `_UpdateCardBuff()`。
- **三趟聚合管线（`_UpdateCardBuff`）**：严格按以下 9 步顺序执行：
  1. **快照旧状态**：记录更新前 `oldCost = this.cost` 及是否正在冷却 `inCooldown = m_respawnTimer.isValid && !m_respawnTimer.isReady`；
  2. **初始化 `CardBuffOptions`**：构造临时结构体 `options`（`respawnTime = (FP)attributes.respawnTime`、`respawnDisabled = false`、`respawnTimeMaxMult = 0`、`costDelta = 0`、`rawCostScale = 1`、`respawnCostMaxMultiplierOffset = 0`、`addRespawnCostMultCnt = true`、`dontOccupyDeployCnt = false`、`notValidToBuildByCardBuff = false`、`dontOccupyMaxDeployCnt = false`、`additionalBuildCondition = NONE`、`remainingRespawnTime = inCooldown ? m_respawnTimer.remainingTime : 0`、`appearanceData = null`、`ignoreRespawningState = false`、`respawnTimerStopped = false`、`advancedCardBuildState = DEFAULT`），并将卡牌 `m_notValidToBuildByCardBuff` / `m_respawnDisabled` / `m_respawnTimerStopped` 先复位为 `false`；
  3. **Pre-pass（失效同步项清理）**：倒序遍历 `m_cardBuffs`，移除所有 `owner == null` 的 `HOLD_BY_BUFF (1)` 与 `UNTIL_NEXT_SPAWN_SYNC_WITH_BUFF (3)` 条目；
  4. **FirstPass**：正序遍历 `m_cardBuffs` 调用 `ApplyModifiersFirstPass(this, ref options)`（涵盖 `RuntimeCostModifier`、`RuntimeRespawnTimeModifier` 覆写/偏移/开关、`RemainingRespawnTimeModifier` 绝对偏移与 `MiscSettingModifier`）；
  5. **SecondPass**：正序遍历 `m_cardBuffs` 调用 `ApplyModifiersSecondPass(this, ref options)`（涵盖 `RuntimeRespawnTimeModifier` 与 `RemainingRespawnTimeModifier` 比例修正）；
  6. **FinalPass**：正序遍历 `m_cardBuffs` 调用 `ApplyModifierFinalPass(this, ref options)`（涵盖 `RuntimeRespawnTimeModifier` 的 `[m_minValue, m_maxValue]` 区间钳制）；
  7. **写回基础状态与派发费用事件**：将 `addRespawnCostMultCnt`、`respawnDisabled`、`respawnTimerStopped`、`costDelta`、`notValidToBuildByCardBuff`、`rawCostScale`、`respawnCostMaxMultiplierOffset` 与 `ignoreRespawningState` 写回卡牌；重新求值 `this.cost`，若与 `oldCost` 不等则调用 `m_deck.OnCardCostChanged(this)`（刷新 UI 并在 `m_shouldSortDeckAfterCostChange` 开启时置 `m_shouldSortThisFrame = true`）；
  8. **写回再部署周期、剩余冷却与部署条件**：将 `m_newRespawnTimePeriod` 写回为 `Max(0, options.respawnTime)`；若 `inCooldown` 且 `!Equals(m_respawnTimer.remainingTime, options.remainingRespawnTime) || options.respawnTimeMaxMult != 0`，按 `Clamp(Max(0, options.remainingRespawnTime - m_newRespawnTimePeriod * options.respawnTimeMaxMult), 0, m_respawnTimer.periodTime)` 更新 `m_respawnTimer.SetRemainingTime`（实机已证：反编译伪代码中的 `FP.op_Implicit(0x100000000LL)` 仅为 64 位寄存器高位残留，32 位 `int` 入参严格为 `0 -> FP.Zero`，因此 `respawnTimeMaxMult == 0` 时按最大周期扣减量严格为 `0`）；随后写回 `m_dontOccupyDeployCnt`、`m_dontOccupyMaxDeployCnt`、`m_additionalBuildCondition` 与 `advancedBuildState`；
  9. **Post-pass（清理 `IMMEDIATELY`）**：倒序遍历 `m_cardBuffs`，移除所有 `LifeType.IMMEDIATELY (4)` 条目。**此步骤结束后不再递归调用 `_UpdateCardBuff()`**，使得 `IMMEDIATELY` 对 `m_respawnTimer.SetRemainingTime` 造成的剩余冷却变更得以保留，而其写入的其余 `CardBuffOptions` 字段会在下次 `_UpdateCardBuff` 时重算。
- **`appearanceData` 与 `MockAppearance` 边界**：尽管 `ModifierType.APPEARANCE (5)` 与 `CardBuffOptions.appearanceData (+0x58)` 存在于类型定义中，但 `2.8.01` 中无独立的 `AppearanceModifier` 子类，且 `_UpdateCardBuff` 未消费或写回 `options.appearanceData`；手牌外观覆盖实际由 `Deck.Card.MockAppearance`、`DeckBuff.skinId` 与 `onCardAppearanceChangedE` 实现。
  - **`Deck.Card.MockAppearance`（`0x6FE5E0`）委托调用**：写入 `m_dataToShow (+0x28)` 后直接调用 `m_deck.onCardAppearanceChangedE(this)`（未做空校验，依赖战斗界面已订阅该委托）。
- **移除接口分流（`FinishCardBuff*` 与 `RemoveCardBuff` / `RemoveCardBuffByKey`）**：
  - `FinishCardBuffByKey`（`0x6FD9C0`）、`FinishCardBuffByOwner`（`0x6FDB20`）与 `FinishCardBuffByCard`（`0x6FD800`）在倒序移除匹配项后均会调用 `_UpdateCardBuff()` 刷新缓存状态；
  - `RemoveCardBuff`（`0x7000F0`）与 `RemoveCardBuffByKey`（`0x6FFEB0`）**均不调用 `_UpdateCardBuff()`**，直接调用后卡牌的 `m_costDelta`、`m_rawCostScale`、`m_newRespawnTimePeriod`、`m_notValidToBuildByCardBuff` 等缓存状态会保留旧值直至下一次外部触发 `_UpdateCardBuff()`；同时 `m_runTimeCardEffectPlugins` 不维护引用计数，当多条 `CardBuff` 经 `BindCardBuffWithEffectPlugin` 绑定同一 `pluginName` 时，移除任一条目即调用 `RemoveCardBuffEffectPlugin` 直接回收该共享插件对象。
- **部署清理分流（`FinishCardBuffsOnSpawned`）**：当 `m_cardBuffs` 非空时倒序遍历：
  - `UNTIL_NEXT_SPAWN (0)`：直接调用 `RemoveCardBuff(item)`；
  - `UNTIL_NEXT_SPAWN_SYNC_WITH_BUFF (3)`：若 `item.owner != null`，调用 `Buff.DecStackCntOrMarkFinish(item.owner, 1)`（不直接删条目，交由来源 `Buff` 结束回调或下次 Pre-pass 清理）；若 `item.owner == null`，直接移除并输出错误日志；
  - `UNTIL_NEXT_SPAWN_DECK_TRIGGER_ONCE (5)`：捕获 `item.key` 并经 `BattleController.instance.ForeachCard` 在全卡组统一移除同 key 条目；
  - 其余类型（`HOLD_BY_BUFF`、`ALL_THE_TIME`、`IMMEDIATELY`、`LIMITED`）不处理；循环结束后统一调用一次 `_UpdateCardBuff()`。

### 4.2 隐藏原因栈 `m_hiddenBy` 与可用性分层

手牌显隐不通过 `CardBuffModifier` 实现，而是由 `Deck.Card.m_hiddenBy`（`+0x40`，类型 `EnableStateWithKey`，内部维护 `HashSet<string> m_keys`）以多原因键堆叠管理：调用 `Deck.HideCard` / `Deck.Card.SetHidden(true, hiddenKey)` 会压入对应键，只要 `m_keys` 非空即判定隐藏，仅当全部已压入原因键均被解除（如 `Deck.ActivateHiddenCard` 或 `SetHidden(false, key)`）后才恢复可见。

`Torappu.Battle.Consts` 定义了 10 个标准隐藏原因键：

| 常量名 | 键值字符串 | 适用场景 |
|---|---|---|
| `DECK_DEFAULT_HIDDEN_KEY` | `"deck_default_hidden"` | 通用默认手牌隐藏 |
| `DECK_FALLBACK_HIDDEN_KEY` | `"deck_fallback_hidden"` | 回退/内部保护性隐藏 |
| `SANDBOX_HIDDEN_IN_HAND` | `"sandbox_hidden_in_hand"` | 生息演算手牌隐藏 |
| `LEGION_HIDDEN_IN_HAND` | `"legion_hidden_in_hand"` | 卫戍协议/牌库模式不在手牌区的卡牌隐藏 |
| `HALFIDLE_HIDDEN_IN_HAND` | `"halfidle_hidden_in_hand"` | 半挂机模式手牌隐藏 |
| `ROGUELIKE_DUEL_HIDDEN_IN_HAND` | `"roguelike_duel_hidden_in_hand"` | 集成战略对决模式手牌隐藏 |
| `ACT47SIDE_HIDE_HAND_REBUILD` | `"act47side_hide_hand_rebuild"` | 特定活动重建手牌时的隐藏 |
| `VASE_HIDDEN` | `"vase_hidden"` | 特定活动/模式隐藏 |
| `HIDDEN_BY_LEVEL_SCRIPT_DEFAULT` | `"hidden_by_level_script_default"` | 关卡蓝图脚本 `LevelScriptNodes.HideCard` 默认隐藏键 |
| `HIDDEN_BY_LEVEL_SCRIPT_REASON` | `"hidden_by_level_script_reason_{0}"` | 关卡脚本按指定原因格式化的隐藏键 |

在可用性判定上，手牌隐藏（`m_hiddenBy` 与内部标志 `m_fallbackHiddenInternal +0x38`）、移出战斗（`m_isExcludedFromBattle +0x131`）与禁止部署（`m_notValidToBuildByCardBuff +0x1D8`，由 `MiscSettingModifier` 写入）彼此分层隔离；波次动作 `ActionType.SHOW_ALL_HIDDEN_CARDS (12)` 通过 `Scheduler._DoShowAllHiddenCards` 与 `BattleController.ActivateInternalHiddenCard` 批量解锁内部隐藏手牌。

### 4.3 战前 `DeckModifier`、`DealDummyTalent` 桥接与 `Deck.PreprocessDeck`

开局构建手牌区时，`BattleController._GenerateDeckDict`（`0x66EBC0`）与 `_MergeDeckModifiers` 汇总各干员 Dummy 实例化阶段收集的卡组级修饰器，随后由 `Deck.PreprocessDeck` 统一装配并清理临时列表。

- **`BattleController._GenerateDeckDict` 非活跃阵营中断行为**：在 `_MergeDeckModifiers`（按 `playerSide` 排序 `playerDataList`）之后，遍历各阵营执行 `Deck.PreprocessDeck()` 时，若检测到 `!m_sortedActivePlayers.Contains(playerSide)`，代码执行 **`break` 而非 `continue`**——当排序后的 `playerDataList` 中存在位于活跃玩家之前的非活跃阵营时，循环直接中断并跳过后续活跃玩家的 `Deck.PreprocessDeck()`。此外，整个 `_GenerateDeckDict` 被外层 `try / catch (Exception)` 包裹且仅记录错误日志不重抛，异常发生时会跳过 `gameMode.PreprocessPlayerDeckList` 与 `BattleEvent.ON_DECK_CREATED (50)`。

#### （1）`Deck.Card.DealDummyTalent` 四路独立桥接

在 `Deck.Card.DealDummyTalent`（`0x6FCFF0`）中，遍历 Dummy 携带的每个 `BasicTalent` 时执行 **4 条独立的顺次 `if` 分支（而非互斥的 `else if`）**；因此单个同时满足多个基类/接口的天赋（例如同时实现 `ICardMiscModifierTalent` 的 `DecklikeRuntimeCostTalent`）会依次进入多条分支：
1. **`talent is DeckTalent`**：调用 `talent.CreateDeckModifier(this)` 追加至 `deckModifiers`；
2. **`talent is ICardMiscModifierTalent`**：调用 `CreateDeckRuntimeMiscModifier(this, out modifier)`（如 `DeckMiscTalent` 与 `DecklikeRuntimeCostTalent`），成功则追加至 `miscModifier`；
3. **`talent is DecklikeRuntimeCostTalent`**：调用 `CreateDecklikeRuntimeCostModifier(this)` 追加至 `runtimeCostModifiers`；
4. **`talent is DeckManagedCardBuffTalent`**：调用 `RegisterDeckManagedCardBuff(m_deck, this)` 直接注册到 `Deck.m_managedCardBuffController`。

技能侧则通过 `Torappu.Battle.Skills.CardBuffWithSkill`（继承 `BasicSkill.Behaviour`）覆写 `DealAttachInDummy(Deck deck, Deck.Card card)`（`0xD8B880`），在所选技能装配时直接向自身卡牌注入携带 `_cardBuffKey`、`_lifeType`、`_dontOccupyDeployCnt`、`_additionBuildableType` 与 `_additionalBuildableMask` 的 `CardBuff`（相关天赋装配与模组加载流程参见 [天赋体系与模组装配](../unit/talents-and-equips.md)）。

#### （2）`Deck.PreprocessDeck` 精确 11 步管线

1. 检查 Hotfix 委托；
2. 对 `m_deckModifiers` 与 `m_deckLikeRuntimeCostModifiers` 分别调用 `_PreprocessOverrideableModifiers<T>`，依据 `IOverrideableDeckModifier` 接口提供的 `overrideValid`、`overrideKey` 与 `overridePriority` 契约完成同键优先级裁决（**不对 `m_deckMiscModifier` 调用该泛型方法**）。实机全分支验证其精确规则为：① `string.IsNullOrEmpty(overrideKey)`（`""` 或 `null`）跳过去重并恒置 `overrideValid = true`；② 非空同键按 **`overridePriority` 严格更大者胜出**（`DeckModifierToAddCardCost` 与 `DecklikeRuntimeCostModifier` 均以费用变动的绝对值 `Abs(cost)` 作为优先级）；③ **同键同优先级时先入者胜出**（严格 `>` 替换）；④ 胜出者置 `overrideValid = true` 保留，**败者置 `overrideValid = false` 并被原地从 `List<T>` 中移除**（原有 `overrideValid` 初值一律被覆写）；
3. 正序遍历 `m_deckModifiers`，逐一调用 `modifier.Preprocess(this)`；
4. 正序遍历 `m_deckMiscModifier`，逐一调用 `modifier.Preprocess(this)`；
5. 正序遍历 `m_deckLikeRuntimeCostModifiers`，逐一调用 `modifier.Preprocess(this)`；
6. 正序遍历 `m_cards`，逐一调用 `card.Init(m_deckModifiers)`（内部经 `TouchPrefab` 驱动 `_PreprocessCharCost` 与 `_PreprocessDeckBuffs`，随后以 `attributes.respawnTime` 初始化 `m_newRespawnTimePeriod` 与 `m_respawnTimer`，复位 `m_costDelta = 0`、`m_rawCostScale = 1` 并切至 `State.READY`）：
   - **`_PreprocessDeckBuffs`（`0x701E00`）全局 Buff 注入通道**：先遍历 `deckModifiers` 调用 `TryGetDeckBuff` 收集 `(allBuffs, allBlackboards)`，随后调用 `BattleController.TryGetDeckBuffFromGlobalBuff(character, ref allBuffs, ref allBlackboards)` 追加全局 Buff 注入的 `DeckBuff`，经 `_PostCheckCntBalanced`（仅记录错误日志不做修复）后写入 `m_deckBuffContainer.AddRange` 并调用 `PreprocessDeckBuffsCardEffectType`；
   - **`_PreprocessDeckBuffs` 空黑板补位边界**：当 `TryGetDeckBuff` 返回 `buffs != null && blackboards == null` 时，补齐 `null` 黑板占位的循环初值为 `for (int i = buffs.SafeCount(); i < buffs.Count; ++i)`（循环执行 `0` 次），且 `blackboards != null && blackboards.Count > buffs.Count` 时不做截断，要求上游 `TryGetDeckBuff` 自行保证两者等长；
7. 调用 `_PostProcessDeckModifiers(m_deckModifiers)` 并**清空** `m_deckModifiers`（`Count = 0` 并 `Array.Clear`）：先将 `initCostUp` 与 `initMinCostUp` 复位为 `0`（不动 `initCharacterLimitUp`）；外层遍历每个 `modifier` 时，无条件累加 `TryGetInitCostDelta` 至 `initCostUp`；对 `TryGetMinCostDelta` 校验 `minCostExtremeSetting.isActive`（`!string.IsNullOrEmpty(key)`）——无极值键则直接累加至 `initMinCostUp`，有极值键则按 `key` 分组归并（同 `key` 按当前项 `takeMax` 取 `Math.Max` 或 `Math.Min`，循环结束后将各不同 `key` 胜出的极值累加回 `initMinCostUp`）；并在同一轮外层循环内对全部 `m_cards` 逐一执行 **`Deck.Card.ProcessDeckModifier`**（`0x6FF900`），由其调用 `modifier.TryHookMaxMultiplier(this, out val)`：
   - <span class="client-bug-badge">客户端 Bug</span> **`Deck.Card.ProcessDeckModifier` 未命中分支无条件复位 `2.0x`**：当 `modifier.TryHookMaxMultiplier` 返回 `false` 时，`else` 分支无条件将 `m_respawnCostMaxMultiplier (+0x160)` 重置回默认常量 `2.0x`（`Consts.CHARACTER_RESPAWN_COST_MAX_MULTIPLIER`）。在 `_PostProcessDeckModifiers` 全表遍历中，只要列表中位于 `DeckModifierToModifyRespawnMaxMultiplier` 之后存在任意其他 `DeckModifier`（其余 7 类子类均恒返回 `false`），先前生效的再部署加费倍率上限即被覆写回 `2.0x`；
8. 调用 `_PostProcessDeckRuntimeMiscModifiers(m_deckMiscModifier)` 并**清空** `m_deckMiscModifier`：对每张卡遍历全部 `MiscSettingModifier`，调用 `IsTriggered(card, out LifeType lifeType)`，命中时按修饰器自身返回的 `lifeType` 创建 `CardBuff`；
9. 调用 `_PostProcessDeckLikeRuntimeCostModifiers(m_deckLikeRuntimeCostModifiers)` 并**清空** `m_deckLikeRuntimeCostModifiers`：对每张卡遍历全部 `RuntimeCostModifier`，仅消费 `TryGetCostDelta(card, out int costDelta)` 的布尔返回值作筛选（丢弃 `out costDelta`），命中时硬编码以 **`LifeType.UNTIL_NEXT_SPAWN (0)`** 创建一次性 `CardBuff`（仅首次部署生效，落地即销毁）；
10. 调用 `m_managedCardBuffController.Init()` 激活 `ALL_THE_TIME` 托管 `CardBuff`；
11. 依次执行 `RuneManager.PreprocessCardBuff(m_cards)`、`RuneManager.PreprocessDeckData(this)`、`gameMode.PreProcessDeckCards(m_cards)` 与 `gameMode.SortDeck(m_cards)`。

#### （3）8 类 `DeckModifier` 子类与运行时修饰器总览

| 修饰器类型 | 所属天赋 / 基类 | 核心钩子与作用阶段 |
|---|---|---|
| `DeckTakeExtraEnemyData` | `DeckTakeExtraEnemyTalent` : `DeckModifier` | `Preprocess` 阶段向关卡注入额外敌人数据 |
| `DeckBuffModifier` | `DeckBuffTalent` : `DeckModifier` | `Preprocess` 校验 `selector` 命中数 `>= minCntToTrig`；`Card.Init` 经 `TryGetDeckBuff` 注入 `DeckBuff` |
| `DeckModifierToAddCardCost` | `DeckTalentToAddCardCost` : `DeckModifier` | 支持 `overrideKey` / `overridePriority` 覆写裁决；`Card.Init` 经 `_PreprocessCharCost` 修改初始费用 |
| `DeckModifierToAddMaxCost` | `DeckTalentToAddMaxCost` : `DeckModifier` | `PreprocessDeck` 经 `TryGetInitCostDelta` 累加开局初始费用 `initCostUp` |
| `DeckModifierToAddMinCostWithBuff` | `DeckTalentToAddMinCostWithBuff` : `DeckModifier` | 调整开局费用下限 `initMinCostUp`（支持 `MinCostExtremeSetting` 极值裁决）并按条件分发 `DeckBuff` |
| `DeckModifierModifyCardData` | `DeckTalentToModifyCardData` : `DeckModifier` | 辅助修正卡牌基础展示数据（如按条件覆写 `avatarId`） |
| `DeckModifierToModifyHealScaleByCost` | `DeckTalentToModifyHealScaleByCost` : `DeckModifier` | 按卡牌费用与 `_maxCost` 比较，经 `TryGetDeckBuff` 注入治疗倍率 `DeckBuff` |
| `DeckModifierToModifyRespawnMaxMultiplier` | `DeckTalentToModifyRespawnMaxMultiplier` : `DeckModifier` | `PreprocessDeck` 第 7 步经 `Deck.Card.ProcessDeckModifier` 调用 `TryHookMaxMultiplier` 修改 `m_respawnCostMaxMultiplier` |
| `RuntimeCostModifier` / `DecklikeRuntimeCostModifier` | `CardBuffModifier` / `DecklikeRuntimeCostTalent` | FirstPass 汇总 `costDelta`、`rawCostScale` 与 `respawnCostMaxMultiplierOffset` |
| `MiscSettingModifier` / `DeckMiscModifier` | `CardBuffModifier` / `DeckMiscTalent`、`DecklikeRuntimeCostTalent` | FirstPass 汇总 `dontOccupyDeployCnt`、`dontOccupyMaxDeployCnt`、`notValidToBuild`、`additionalBuildCondition`、`ignoreRespawningState` 与 `advancedCardBuildState` |

#### （4）战中属性快照重载（`Deck.Card.UpdateDeckAttributeData`）

当战中触发 `Deck.Card.UpdateDeckAttributeData`（`0x701220`）刷新单卡属性时，该方法先通过 `CharacterUtil.TryGetCharData` 与 `AttributesCalculator.TryGetFinalData` 重算 `m_data.attributes`，再经 `TouchPrefab`（失败抛出 `ResourceException`）执行闭包 `<UpdateDeckAttributeData>b__166_0`（`0x700A30`）：依次调用 `OnFetchDataFromPrefab` → `character.MakeDummy` → `_PreprocessRunes` → `gameMode.PreprocessCharacterCard` → 重建 `this.attributes = new ObscuredAttributesSnapshot(character.attributes)` → `_PreprocessCharCost(m_deck.deckModifiers)` → `this.attributes.CopyFrom(character.attributes, exceptCost: true)` → 将 `m_newRespawnTimePeriod` 直接设为 `FP(Max(0, attributes.respawnTime))` 并调用 `m_respawnTimer.ResetButKeepPastTime(m_newRespawnTimePeriod)` → 回写 `data.shared.originCost`。

该重载路径具有以下状态重置特征：新建 `ObscuredAttributesSnapshot` 后不重新挂载 `m_deckBuffContainer` 中已有的活跃 `DeckBuff` 属性修饰；由于 `m_deck.deckModifiers` 在 `Deck.PreprocessDeck` 第 7 步已被清空，传入 `_PreprocessCharCost` 不会重算战前 `DeckModifierToAddCardCost` 费用修正；同时直接覆写 `m_newRespawnTimePeriod` 且不重新执行 `_UpdateCardBuff()`，也不派发 `m_deck.OnCardCostChanged`。

### 4.4 `DeckRawCostOverrideManager` 单槽位覆写与 `COMBO_DRAW` 托管机制

#### （1）`DeckRawCostOverrideManager` 单槽位覆写

`Deck.DeckRawCostOverrideManager`（位于 `Deck +0xB8`）仅持有**单一活跃覆写槽位**：`data`（`DeckRawCostOverrideData`，内含 `ListDict<uint, int> overrideCardUidSourceCost` 与 `int minCost`）、`m_deckRawCostOverriderKey`（`string`）与 `m_attachedFrame`（`uint`）。

- **公开入口门控（`Deck.AddRawCostOverrider`）与底层写入（`Apply`）**：公开入口 `Deck.AddRawCostOverrider(buffKey, overriders)` 在调用底层 `m_rawCostOverrideManager.Apply` 之前**内置 `AllowOverrideRawCost()` 占槽守卫**（校验 `m_rawCostOverrideManager == null || string.IsNullOrEmpty(m_rawCostOverrideManager.deckRawCostOverriderKey)`）：只要当前已有非空 `deckRawCostOverriderKey` 占槽，调用会直接空返回并拒绝覆盖（例如槽位已被占时，凛御银灰 S3 的 `Svash2LRCardPositionSwap` 会静默跳过换费），遵循**先到先占、锁定至 `Deck.ClearRawCost` 显式清空**的互斥规则（但若传入空串 `""` 作为 key，虽写入费用却仍使 `AllowOverrideRawCost() == true`）。仅底层 `DeckRawCostOverrideManager.Apply(key, deckRawCostOverrider)` 本身在参数非空时无条件覆写 `data`、`m_deckRawCostOverriderKey` 与生效帧号 `m_attachedFrame`（同帧保护另可经 `Deck.IsAttachedFrame` 校验）。
- **`TryGetOverrideRawCostData(cardUid, out overrideCostData)`**：依次校验 `this.data != null`、`m_deck.FindCard(cardUid) != null` 以及 `overrideCardUidSourceCost.TryGetValue(cardUid, out val)`；命中后仅当 **`data.minCost > 0`** 时将返回值钳制为 `MathUtil.Max(data.minCost, val)`，若 `data.minCost <= 0` 则原样返回 `val`。
- **注销与永久占槽边界（实机已证）**：支持按单卡注销 `RemoveRawCostOverriderDataByCardUid(cardUid)`（仅移出该卡条目，不影响同槽位中其余配对卡）或调用 `Reset` / `Deck.ClearRawCost` 清空整槽位。实测发现两处边界行为：① `RemoveRawCostOverriderDataByCardUid` **不校验当前槽位归属 key**，若底层槽位已被其他来源覆写，原跟踪 Buff 落地注销时会误删新来源下同 `cardUid` 的条目；② 即使配对的两张换费卡全部部署完毕、字典 `overrideCardUidSourceCost` 彻底清空，**`m_deckRawCostOverriderKey` 仍不会自动清零，`AllowOverrideRawCost()` 将在剩余战局中永久保持 `false`**（直至显式调用 `Deck.ClearRawCost()` / `Reset()`）。

#### （2）`DeckManagedCardBuffController` 与 `COMBO_DRAW` 连携抽卡

`Deck.DeckManagedCardBuffController`（位于 `Deck +0xC0`）按 `ManageType` 分管 `m_allTimeCardBuffs`（`ALL_THE_TIME = 0`）与 `m_comboDrawCardBuffs`（`COMBO_DRAW = 1`，元素为 `ManagedComboDrawCardBuff`）。当卡组中任意卡牌进入手牌触发 `Deck.OnCardDrawn(card)` 时，经 `DeckManagedCardBuffController.OnCardDrawn` 逐一驱动 `ManagedComboDrawCardBuff.OnCardDrawn(card)`：

1. **排除召唤物与装置**：若 `excludeTokenAndTrap == true`，以 `BattleUtil.CheckProfessionMask(384, card.data.profession, true)` 校验掩码 `384`（`128 (TOKEN) | 256 (TRAP)`）；命中则直接返回，保持原 `m_isActive` 与 `comboState` 不变；
2. **选择器校验**：执行 `v8 = DeckSelector.Verify(ref selector, candidateCard: card, sourceCard: owner)`；
3. **状态切换与 Buff 挂载**：
   - 若 `m_isActive == v8`：仅置 `owner.comboStateNotChanged = true`；
   - 若 `m_isActive != v8`：更新 `m_isActive = v8`，先记录 `owner.comboStateNotChanged = (owner.comboState == (m_isActive != 0))`，再将 `owner.comboState` 置为 `ComboState.READY (1)` 或 `NONE (0)`，并对应调用 `AddCardBuffToOwner()` 或 `owner.RemoveCardBuff(cardBuff)`；
4. **抽到自身复位**：若本次抽到的 `card == owner`，强制执行 `owner.set_comboStateNotChanged(false)`。

### 4.5 部署透传、在场落地与回收边界

#### （1）`Deck.SpawnCharacterOrToken` 两分支流转

玩家或脚本部署卡牌时统一进入 `Deck.SpawnCharacterOrToken`：先重置 `m_spawnDetailsTracker`，依次通过 `CheckBuildable`（`!forceSpawn` 时）、费用/就绪检查（`!freely` 时 `strict ? card.readyToSpawn : IsCostEnough`）、`CheckDrawable` 与召唤物 `hostIsAlive` 校验后，调用 `card.SpawnPrefab` 生成实例 `inst`，随后按是否产出新实体走两条分支：

- **分支 A（`inst != null`，正常生成实体）**：
  1. 若 `!freely`，调用 `BattleController.ModifyCost(-card.cost, inst, playerSide, ...)` 扣费；
  2. 若 `inst.aliveOrDying`，调用 `card.Draw(freely, forceReduceRemainingCnt, dontUpdateState, forceDraw: true)`；若 `card` 为 `CharacterCard` 且存在关联 `TokenCard`，回调 `token.OnHostSpawned()`；
  3. 读取 `card.advancedBuildState`，严格按序执行 `card.FinishCardBuffsOnSpawned()` → `card.FinishDeckBuffsOnSpawned(advancedBuildState)` → `this.OnCardListChanged(card)`。
- **分支 B（`inst == null`，叠放/替换类无新实体成功操作）**：
  1. 校验 `m_spawnDetailsTracker.isSpawnOperationSucceed`，为 `false` 则返回失败；
  2. 调用 `_DealWithOverlapLike(card, freely)`：若 `overlapLikeOperationDetail.isOverlapLikeOperation` 置位，则在 `!ignoreRespawn` 时调用 `card.Draw`，并同样执行 `FinishCardBuffsOnSpawned` → `FinishDeckBuffsOnSpawned` → `OnCardListChanged`；
  3. 调用 `Deck.ApplyDeployCostPostDelta`，并在 `needSetCardStateAfterOverlapLikeOperation` 为真时将 `card.state` 覆写为 `overlapLikeOperationDetail.newState`。
- **`CreateCharacter`（`0x6539C0`）与 `CreateToken`（`0x659560`）成功标志置位与回滚边界**：上述两方法在 `Tile.CheckBuildable` 通过后、调用 `Tile.OnEntityWillBuild` → `Character.BuildAt` → `Tile.LocateCharacter` **之前**，即提前写入 `spawnDetailsTracker.isSpawnOperationSucceed (+0x10) = true`；若后续 `OnEntityWillBuild` 或 `LocateCharacter` 返回 `false`，方法直接调用 `PoolManager.Recycle` 回池并返回 `null`，且**未将 `isSpawnOperationSucceed` 复位为 `false`**。由此 `Deck.Card.SpawnPrefab` 在 `inst == null && isSpawnOperationSucceed == true` 时会触发 `OnSpawnOperationSucceed`（手操时写入 `BattleLogger.LogManualSpawn(..., isOverlapLike: true)`）与 `m_deck.OnCardSpawn`，上游 `Deck.SpawnCharacterOrToken` 也会据此进入分支 B 执行 `_DealWithOverlapLike` 与 `Deck.ApplyDeployCostPostDelta`。

#### （2）`SpawnPrefab` 调度、`SpawnInternal` 组装与 `Character._BuildAtInternal` 透传

`Deck.Card.SpawnPrefab`（`0x700730`）本身不构造 `BuildParam`，而是调用虚方法 `SpawnInternal`（由 `CharacterCard` / `TokenCard` 覆写），再依据返回值执行事件分流：若返回 `inst != null`，依次调用 `OnSpawned` 与 `m_deck.OnCardSpawn`；若返回 `inst == null`，校验 `spawnDetailsTracker.isSpawnOperationSucceed`，为 `false` 直接返回 `null`，为 `true` 则依次调用 `OnSpawnOperationSucceed`（`0x6FED80`）与 `m_deck.OnCardSpawn`。

`Character.BuildParam` 实际由子类 `SpawnInternal` 汇总卡牌当前费用、`get_deckBuffOnBorn()`（来自 `DeckBuffContainer.GetDeckBuffDatasOnBorn`）、`m_dontOccupyDeployCnt`、`m_additionalBuildCondition` 与 `advancedBuildState` 构造并移交 `Character._BuildAtInternal`：

- 将 `param.data.uniqueId` 写入 `cardUid`，将 `param.deckBuffs` 写入 `m_deckBuffDatas (+0x470)`、`param.deckBlackboards` 写入 `m_deckBuffBlackboard (+0x478)`、`param.dontOccupyDeployCnt` 写入 `m_dontOccupyDeployCnt (+0x39A)`、`param.additionalBuildCondition` 写入 `m_additionalBuildCondition (+0x4F0)`、`param.cost` 写入 `m_deployCostThisTime (+0x51C)`、`param.advancedBuildState` 写入 `m_advancedBuildState (+0x518)`；
- 在调用 `Entity.Init` 之前，先备份 `param.data.attributes.cost` 原值，并在 **`try / finally`** 块中临时将其覆写为 `ObscuredInt(param.cost)` 喂入 `Entity.Init`，随后在 `finally` 中恢复原值。该设计使实体的运行时 `Attributes` 精确继承本次实际部署费用（含换费、再部署加费与 `CardBuff` 修正），同时不污染共享的 `BattleCharacterData` 原型数据。

#### （3）`Character._SpawnDeckBuffs` 三重门控

单位 `OnBorn` 阶段执行 `Character._SpawnDeckBuffs(bool isRallyPointLikeSwitch)`，遍历 `m_deckBuffDatas` 与 `m_deckBuffBlackboard`，仅当全部满足以下三项条件时才调用 `Entity.AddBuff` 落地为实体 `Buff`：
1. `!(isRallyPointLikeSwitch && deckBuff.wontSpawnWhenRallyPointSwitch)`；
2. `!(deckBuff.ignoreSpecialBuild && (m_advancedBuildState & AdvancedCardBuildState.IN_SPECIAL_BUILD) != 0)`；
3. `!isDummy || deckBuff.CheckAffectInDeckAndDummy()`。

#### （4）`BattleController.OnCharacterFinished` 与 `Deck.Card.OnRecycle` 回收边界

干员或召唤物退场时先进入 `BattleController.OnCharacterFinished(Character character, Entity.FinishReason reason)`（`0x661130`）：
- 首先回调 `gameMode.OnCharacterFinished(character, reason)`；
- 随后按 `(uint)(reason - 10) > 1` 判定是否触发卡牌回收：**仅对 `RESPAWN_SELF (10)` 与 `MOVE_LIKE_RESPAWN_SELF (11)` 跳过回收**，而 **`MOVE_LIKE_RESPAWN_EXTERNAL (12)`、`REPLACED (9)` 及全部常规退场原因均会调用 `deck.RecycleCard(character.cardUid)`**；
- 回收主卡后，**仅当 `data.isPredefined (+0x91) && !data.isToken (+0x90) && data.tokenOrHostUniqueId (+0xA0) != 0` 同时满足时**，才会额外联动调用 `deck.RecycleTokenCard(data.tokenOrHostUniqueId)`（常规非预置干员不在此处触发 `RecycleTokenCard`）。

卡牌回收进入 `Deck.Card.OnRecycle`（`0x6FE900`）：
- **仅 `CardPolicy.UNIQUE (1) && state == State.USING (2)`**：切换至 `State.RESPAWNING (3)`，以 **`m_newRespawnTimePeriod`**（而非 `ResetRespawnTime` 所读取的 `attributes.respawnTime`）重置 `m_respawnTimer`（`waitFirstPeriod = true`）；且仅当 `m_addRespawnCostMultCnt != 0` 时递增 `m_respawnCostMultCnt += 1`；
- **`CardPolicy.QUEUED (2)`**：当 `state != QUEUING && m_queuedRespawnCnt < m_remainingCnt` 时以 `m_newRespawnTimePeriod` 重置计时器并进入 `QUEUING (4)`；当 `state != RESPAWNING && m_queuedRespawnCnt >= m_remainingCnt` 时进入 `RESPAWNING (3)`；此分支**不递增** `m_respawnCostMultCnt`；
- **`CardPolicy.DEFAULT (0)` 或状态不满足**：跳过状态与计时器重置；
- 随后通知 `m_deck.OnCardRecycle(this)`（置 `m_needUpdateDeckAura = true`，并在 `m_shouldSortDeckAfterCostChange` 开启时置 `m_shouldSortThisFrame = true`）与 `gameMode.OnCardRecycle(this)`。`OnRecycle` 本身不直接调用 `OnCardPutInHand`。

#### （5）干员部署校验、出生与自身重部署边界

- **常规部署校验 vs 自身重部署豁免（`Character.CheckBuildable` / `CheckRespawnSelfBuildable`）**：两者在校验前均会实时从 `Deck.FindCard(cardUid)` 拉取并覆写实体的 `m_additionalBuildCondition`。常规 `CheckBuildable` 检查 `occupiedRemainingCharacterCnt && BattleController.GetRemainingAvailableCharacterCnt(playerSide) <= 0` 作为 `overflowOccupiedCnt` 并固定传入 `BuildConditionCheckParams.DEFAULT`；而 `CheckRespawnSelfBuildable` **硬编码 `overflowOccupiedCnt = false`**（完全跳过剩余部署位上限检查）并透传调用方自定义 `BuildConditionCheckParams`，使干员在场上部署人数已满时仍可通过自身重部署落位。
- **隐藏地块阻断出生与 `OnBorn` 清零（`Character.Born` / `OnBorn`）**：`Character.Born` 在 `originTile.gridPosition != GridPosition.INVALID && originTile.isHidden == true` 时直接早退，不执行 `BObject.Born()` 亦不完成落位注册（区别于 `Enemy.Born` 在隐藏格仍注册地块列表）。常规出生进入 `Character.OnBorn` 后，在 `Unit.OnBorn()` 结算完部署位扣除之后**强制清零 `m_dontOccupyDeployCnt (+0x39A) = false`**，避免该标记残留至后续退场或状态查询；对非固定旋转且部署朝向为上/下的干员，同步混入 `0.5 * DIRECTION_VECTORS[Map.TryGetInitialLOrR]` 的水平渲染分量决定正脸左右朝向。
- **“先退场后重生成”重部署族与失败兜底分流**：`Character.RespawnSelf`、`RespawnSelfAsPredefined`、`MoveLikeRespawnSelf`、`MoveLikeRespawnExternal` 与 `_MoveLikeRespawn` 均严格先执行 `FinishMe(reason)` 使旧实体彻底退场，再在同一帧尝试生成新实体（原因码依次对应 `RESPAWN_SELF = 10`、`MOVE_LIKE_RESPAWN_SELF = 11`、`MOVE_LIKE_RESPAWN_EXTERNAL = 12`）。当重新生成失败返回 `false` 时，仅 `MoveLikeRespawnSelf` 与 `_MoveLikeRespawn` 会回调 **`IGameMode.OnCharacterRespawnFailed`** 进行模式级补救，而 `RespawnSelf` 无任何失败兜底；常规模式下 `DefaultGameMode.OnCharacterRespawnFailed`（`0xCE7720`）先将 `card.data.shared.lastFinishReason (+0x30)` 清零为 `Entity.FinishReason.NONE (0)`（抹除原记录的 `MOVE_LIKE_RESPAWN_SELF = 11`），随后忽略第 3 参数 `playerSide` 直接调用 `BattleController.instance.RecycleCard(character)` 将卡牌按常规退场流程回手（触发正常再部署冷却与再部署加费计数）；此外 `MOVE_LIKE_RESPAWN_SELF (11)` 还会跳过模组部署特效与受控出生语音。
- **集结点/替身复活（`Character.OnRallyPointLikeReborn`）**：依次调用 `m_rootTile.OnRallyPointLikeReborn`、`BattleController.OnRallyPointLikeReborn`、派发 `BattleEvent.ON_RALLYPOINT_REBORN (28)`，随后执行 `_ReactivateMainTriggerCollider()`（禁用再启用主触发碰撞体以强制 2D 物理重触发重叠区域事件），最后调用 **`_SpawnDeckBuffs(true)`** 重新落地手牌区透传的 `DeckBuff`。

### 4.6 手牌与卡组动作节点（`Nodes.*`）功能分类摘要

客户端 `2.8.01` 包含 110 余个操作手牌、卡组与再部署管线的能力动作节点与专用载体，按职责归纳为 7 大功能族：

| 功能族 | 核心节点与载体 | 典型机制用途 |
|---|---|---|
| **`CardBuff` 施加** | `Nodes.BaseCreateCardBuff` 族（`CreateCardBuff`、`CreateCardBuffBySourceCard`/`ByCardUid`、`CreateCardBuffWithDeckSelector`、`CreateCardBuffFilterBy*`、`CreateCardBuffWithSelectOrder`、`CreateCardBuffToMaxCost`/`ToAllCard`/`ToMyToken`/`ToMyHost`）；`CardBuffWithSkill.DealAttachInDummy` | 按职业、星级、标签、位置序、费用极值或宿主/召唤物关系注入费用、再部署、部署位与额外地块修饰 |
| **`CardBuff` 移除与查询** | `FinishCardBuff`、`FinishTokenCardBuffByKey`、`FinishHostCardBuffByKey`、`FinishCardBuffByCard`、`FinishCardBuffsByKey`、`CheckContainsCardBuff` | 按目标卡、key 或能力黑板定向终止卡牌运行时修饰并校验持有态 |
| **`DeckBuff` 施加与管理** | `CreateDeckBuff`、`CreateDeckBuffWithDeckSelector`、`CreateDeckBuffWithSelectOrder`、`CreateDeckBuffByCardUID`/`ByCnt`、`FinishDeckBuffByKey`/`ByCardUIDAndKey`、`CheckContainsDeckBuff` | 向手牌附加可修改属性快照并在部署时透传为实体 `Buff` 的 `DeckBuff` |
| **显隐、排序与黑板计数** | `HideCard`、`HideCardById`、`HideCardByTokenOrHostUid`、`ShowOrHideCardViaConstReason`、`SortDeck`、`ExcludeDeckCardFromBattle`、`SetAdditonalBuildCondition`、`AssignCardRemainingCntToBlackboard`、`AssignCardUIDToBlackBoard`、`CardUtil` | 写入 `m_hiddenBy` 隐藏键、触发手牌重排、按左/右/位置序筛牌及统计手牌剩余持有数 |
| **再部署、充能与强制生成** | `ResetCardRespawnTime`、`ResetTokenRespawnTime`、`RefreshTokenRespawnTimerUsingCurrentPeriod`、`RespawnCharacter*`、`RechargeToken*`、`ForceRechargeToken`、`GainToken`、`BuildCharacterInRange` | 重置冷却、立刻再部署、向手牌区补充/新增召唤物或装置卡及范围内直接生成单位 |
| **干员专有手牌载体** | `Svash2LRCardPositionSwap`、`Svash2RemoveCardOverrideByCardUid`、`Svash2DeckAuraBehaviour`（`DeckBuffCardBuffDeckArua`）；`Kalts2S3*` 与 `Kalts2StatesRecorder`；`CardHoldTalent` 家族 | 左右换费与单卡覆写注销、在场双容器动态光环、自定义额外部署校验回调及持手牌帧更新修饰 |
| **玩法模式与全局入口** | `LegionModeOnly*`（20 余个抽/选/弃/回手节点）、`AutoChess*`（手牌交换）、`Act55SideSetHandPermanentlyIgnited`、`Rogue*GlobalCardBuff*`、`BasicDeckCardRune`、`BasicDeckCardRelic`、`SandboxV3RelicCardBuff` | 卫戍协议牌库循环、自走棋手牌联动、集成战略藏品/全局 Buff、符文及生息演算手牌增益 |

---

## 5. 典型手牌交互分析示例

### 5.1 示例一：凛御银灰（`char_1045_svash2`）的光环、定向 `DeckBuff` 与 S3 左右换费

凛御银灰的机制串联了动态卡组光环、`DeckBuff`/`CardBuff` 双容器、按位置序选牌与 `DeckRawCostOverrideManager` 单槽位换费管线：

1. **在场双容器光环（`Svash2DeckAuraBehaviour` 与 `DeckBuffCardBuffDeckArua`）**：
   - `Svash2DeckAuraBehaviour.OnEvent` 仅在非 Dummy `Character` 上响应 `AbilityStandard.Event.ON_START (0)` 调用 `Deck.AddDeckAura` 注册 `DeckBuffCardBuffDeckArua`，并于 `ON_FINISH (1)` 调用 `Deck.RemoveDeckAura` 注销；
   - 光环刷新执行 `_ApplyByFilter` 时，遍历 `deck.cards` 并校验筛选委托，对每张命中卡牌**同时维护两套容器**：若 `!card.ContainsDeckBuff(key)` 则调用 `card.AddDeckBuffWithKey` 写入 `m_deckBuffContainer`；若启用了卡牌 Buff 标志且 `!card.ContainsCardBuff(key)`，则通过 `BattleController.CreateCardBuffWithBlackboardByCardBuffKey` 构造并调用 `card.AddCardBuff` 写入 `m_cardBuffs`。
2. **天赋手牌重排与离场一次性 `CardBuff`（`svash2_t_1` / `svash2_t_1[resp]` / `svash2_t_1[sp]`）**：
   - `svash2_t_1` 在非 Dummy 的 `ON_OWNER_BORN` 播放入场特效后，通过 `AlwaysNext` 衔接执行 `Nodes.SortDeck`，刷新待部署区排序；
   - `svash2_t_1[resp]` 与 `svash2_t_1[sp]` 在 `ON_BUFF_START` 执行 `ModifySp`，并于 `ON_OWNER_FINISH`（单位离场时）执行 `Nodes.CreateCardBuff`（`lifeType = UNTIL_NEXT_SPAWN`、`_isRatio = true`），为自身卡牌挂上持续至下次部署的比例型手牌修正。
3. **二技能按位置序附加 `DeckBuff`（`svash2_s_2[build_set]`）**：
   - `ON_BUFF_START` 先经 `EnsureBlackboardDefaultValue` 补齐黑板参数（`first = 1.0`、`next = 0.4`、`interval = 0.1`）并写入 `skin_id`，随后调用 `Nodes.CreateDeckBuffWithSelectOrder`（内部以 `CardUtil.CollectBySelectOrder` 按位置序收集手牌，再逐张调用 `BattleController.AddDeckBuff`）挂载 `svash2_s_2[build]`；
   - 该 `DeckBuff` 配置为 `lifeType = UNTIL_NEXT_SPAWN`、`overrideType = STACK`（`maxStackCnt = 1`）、`wontSpawnWhenRallyPointSwitch = true`、`ignoreSpecialBuild = true`，并在入表时触发卡面动效 `svash2_card_skill_02_buff_once`。
4. **三技能两阶段双指针左右换费与单卡部署注销（`svash2_s_3[sort_once]` & `svash2_s_3[deck_build]`）**：
   - `svash2_s_3[sort_once]` 在 `ON_BUFF_START` 调用 `Nodes.Svash2LRCardPositionSwap.Execute`，读取黑板交换对数 `cnt`，以 `buffKey + cardUid` 格式化唯一覆写键后进入 `_SwapCardByCount`：
     - 先校验 `deck.AllowOverrideRawCost()`，再调用 `GenerateCostDic` 执行**两阶段双指针配对算法**：
       - **候选筛选**：按 `_selector`（8 常规干员职业且 `excludeNotShowInCardList = true`）从 `deck.cards` 过滤出有序手牌列表 `list`（数量 `< 2` 直接返回）；
       - **阶段一（右端优先职业配对）**：左指针 `L = 0` 自左向右（`L < cnt`），右指针 `R = N - 1` 自右向左（`R > L`）；当 `list[R]` 命中 `_rightSelector`（`WARRIOR | SNIPER | CASTER`，即近卫、狙击、术师）时写入对称映射 `ret[list[L].uniqueId] = list[R].rawCostData` 与 `ret[list[R].uniqueId] = list[L].rawCostData`；配满 `2 * cnt` 张卡即提前结束；
       - **阶段二（兜底补齐配对）**：若阶段一未凑满 `cnt` 对，重置 `L = 0`、`R = N - 1`，跳过已在 `ret` 中的 `uniqueId`，对其余未配对的两端卡牌继续两两互换 `rawCostData`，直至 `ret.Count == 2 * cnt` 或 `R <= L`。
     - 将生成的字典与黑板 `minCost`（默认 `-1`）写入 `DeckRawCostOverrideData`，调用 `deck.AddRawCostOverrider` 覆写 `DeckRawCostOverrideManager` 单槽位（由此按 §3.1 管线在再部署加费倍率之前替换基础费）；
     - 对 `ret` 中全部被换费卡牌调用 `card.AddDeckBuffWithKey` 挂载跟踪用 `svash2_s_3[deck_build]`（`lifeType = UNTIL_NEXT_SPAWN`、`wontSpawnWhenRallyPointSwitch = true`、`ignoreSpecialBuild = true`）；
     - 立即调用 `BattleController.SortDeckRuntime(side, null)` 与 `deck.OnCardListChanged(null)`，依据换费后的新费用重排手牌。
   - **单卡落地注销**：当某张被换费的干员实际部署时，`Character._SpawnDeckBuffs` 实例化 `svash2_s_3[deck_build]`，在 `ON_BUFF_START` 执行 `Nodes.Svash2RemoveCardOverrideByCardUid`（调用 `deck.RemoveRawCostOverriderDataByCardUid(character.cardUid)`），仅移除该单卡的覆写条目并在黑板置 `svash2_cost_override_cleared = 1`（`ON_OWNER_FINISH` 若检测到该标志仍为 `0` 则做兜底注销）。配对的另一张未部署干员在落地前仍保留换费结果。

### 5.2 示例二：岁躯（`enemy_2119_dyshhj_2`）、朔壳（`enemy_2126_dycyue`）与妄躯（`enemy_2127_dysuih`）的敌方手牌干预

敌方单位同样通过 `Nodes.*` 动作图直接操作玩家 `Deck` 的 `m_cardBuffs`、`m_hiddenBy` 与 `TokenCard` 持有数：

1. **岁躯先挂卡面减益再强制撤退（`enemy_dyshhj_s_withdraw[buff]`）**：
   - `ON_BUFF_START` 通过 `Nodes.CheckTargetProfession` 判断目标是否属于 8 个常规干员职业（`WARRIOR` 至 `PIONEER`）：
     - **常规干员分支**：先执行 `Nodes.CreateCardBuff`（`lifeType = UNTIL_NEXT_SPAWN`、`_isRatio = false`）向目标对应卡牌写入持续至下次部署的卡面减益，随即执行 `Nodes.Withdraw(force = true, switchToDeadState = false, needLog = false)` 将在场干员强制撤回手牌区，使其直接带着新增 `CardBuff` 进入 `OnRecycle` 再部署周期；
     - **召唤物/装置分支**：经 `Nodes.FilterCharacterKey("trap_251_buftrp")` + `IfNot` 排除特定豁免装置 `trap_251_buftrp`，再对其余单位执行 `Nodes.Withdraw(force = true)` 强撤。
2. **妄躯隐藏旧卡并替换注入（`enemy_dysuih_replace_card`）**：
   - `ON_BUFF_START` 按三步顺序改写玩家手牌：
     1. `Nodes.AssignCardRemainingCntToBlackboard` 读取 `trap_790_dytswd` 的剩余持有数 `m_remainingCnt` 写入黑板键 `cnt`；
     2. `Nodes.HideCard(_cardKey = "trap_790_dytswd", _filterIsInHand = true)` 遍历手牌匹配 `card.key` 与在手状态，向对应 `Deck.Card.m_hiddenBy` 压入隐藏原因键以隐藏旧装置卡；
     3. `Nodes.GainToken(_rechargeTiming = NORMAL)` 向玩家待部署区注入替换后的新装置卡。
3. **妄躯持有上限校验与手牌注入（`enemy_dysuih_send_punch_card`）**：
   - 先调用 `Nodes.AssignCardRemainingCntToBlackboard` 统计玩家手牌中 `trap_791_dytfre` 的当前持有数并写入 `card_value`；
   - 再由 `Nodes.FilterByBlackboardValue` 判定 `card_value < 13`（对比黑板键 `max_cards`），仅当未达上限时执行 `Nodes.GainToken(_rechargeTiming = NORMAL)` 向手牌区注入新卡（朔壳等关联阶段亦复用同一套隐藏、计数与注入原语）。

---

## 6. 算例

### 6.1 算例一：再部署加费与缩放偏移计算

以满级精二干员砾（`char_237_gravel`，基础费用 `rawCostData = 8`）为例，假设处于以下修饰环境：
- **第 1 次部署（`m_respawnCostMultCnt = 0`）**：
  - `curMult = 1.0 + 0.5 * 0 = 1.0`，`rawCost = FloorToInt(8 * 1.0) = 8`。
- **首次撤退后再部署（`m_respawnCostMultCnt = 1`）**：
  - `curMult = 1.0 + 0.5 * 1 = 1.5`，`rawCost = FloorToInt(8 * 1.5) = 12`。
- **第 2 次撤退后再部署（`m_respawnCostMultCnt = 2`）**：
  - `curMult = 1.0 + 0.5 * 2 = 2.0`，`Min(maxMult=2.0, curMult=2.0) = 2.0`，`rawCost = FloorToInt(8 * 2.0) = 16`。
- **第 3 次及以后再部署（`m_respawnCostMultCnt = 3`）**：
  - `curMult = 2.5`，受 `maxMult = 2.0` 钳制，`rawCost` 仍为 `16`（总倍率封顶 `2.0x`）。
- **叠加手牌缩放与绝对偏移**：若在第 2 次部署（`rawCost = 12`）时同时受 `rawCostScale = 0.75`（例如特定词条或减费倍率）与 `costDelta = -2`（如先锋减费）影响，且 `MAX_COST_CEIL = 99`：
  - `scaled = FloorToInt(12 * 0.75) = 9`；
  - `cost = Clamp(9 + (-2), 0, 99) = 7`。

### 6.2 算例二：再部署后的主动撤退返费上限计算

接续算例一，若该干员基础 `rawCostData = 8`、第 2 次部署时 `rawCost = 12`：
- **情形 A（常规撤退，未改写费用上限）**：
  - 干员在场当前面板费用 `entity.cost = 12`，`m_withdrawCostRecoverRatio = 0.5`，`_maxWithdrawCostRatioOfRawCost = 1.0`；
  - `baseRefund = Floor(12 * 0.5) = 6`，`maxRefund = Ceiling(12 * 1.0) = 12`；
  - `refund = Min(6, 12) = 6`。
- **情形 B（受高倍率加费且场内减费）**：
  - 若某干员原始 `rawCostData = 10`，首次部署花费 `m_deployCostThisTime = 10`，部署后因全局光环令在场 `entity.cost` 升至 `24`，而 `m_withdrawCostRecoverRatio = 0.5`、`rawCost = 10`：
  - `baseRefund = Floor(24 * 0.5) = 12`，常规 `maxRefund = Ceiling(10 * 1.0) = 10`；
  - 无论 `m_limitMaxWithdrawCostByDeployUse` 是否开启（`m_deployCostThisTime = 10` 均不高于 `10`），最终 `refund = Min(12, 10) = 10`；
  - 若部署时实际花费 `m_deployCostThisTime = 14` 且 `m_limitMaxWithdrawCostByDeployUse == true`，则 `maxRefund` 提升至 `14`，最终 `refund = Min(12, 14) = 12`。
- **情形 C（召唤物撤退）**：如 `token_10013_robin_mine`，因 `Token.get_allowWithdrawGainCost()` 恒为 `false`，主动撤退返费为 `0`。

### 6.3 算例三：原始费用覆写叠加再部署加费与 `CardBuff` 修正

假设某近卫干员 `attributes.cost = 33`，此前已回收 1 次（`m_respawnCostMultCnt = 1`、`m_respawnCostMultiplier = 0.5`、`maxMult = 2.0`），本轮经 `DeckRawCostOverrideManager` 与一张基础费为 `10` 的低费干员换费（`overrideCardUidSourceCost[uid] = 10`，`minCost = -1`），同时该卡携带 `CardBuff`（`m_rawCostScale = 0.8`、`m_costDelta = -1`）：
1. **原始费用覆写（`get_rawCost` 步骤 2）**：因 `minCost = -1 <= 0` 不触发下限钳制，基础费由 `33` 替换为 `10`（若配置 `minCost = 12`，则会钳制为 `Max(12, 10) = 12`）；
2. **再部署加费（`get_rawCost` 步骤 3）**：`appliedMult = Min(2.0, 1.0 + 0.5 * 1) = 1.5`，`rawCost = FloorToInt(10 * 1.5) = 15`；
3. **运行时费用（`get_cost`）**：`scaled = FloorToInt(15 * 0.8) = 12`，最终 `cost = Clamp(12 + (-1), 0, 99) = 11`；
4. **落地后状态**：部署落地时 `m_deployCostThisTime` 记为 `11` 并临时经 `try / finally` 注入 `Entity.Init`；随后 `svash2_s_3[deck_build]` 执行 `RemoveRawCostOverriderDataByCardUid`，仅注销该卡的覆写映射，该卡下次回收后按 `attributes.cost = 33` 参与再部署计算。

---

## 7. 数据布局、枚举与运行时依赖

### 7.1 核心类与结构体字段偏移（`2.8.01` [dump.cs](../assets/il2cpp/dump.cs)）

#### `Torappu.Battle.Deck`（`L395450`）

| 类与字段 | 偏移 | 类型 | 语义说明 |
|---|---:|---|---|
| `Deck.onCardListChanged` | `0x10` | `Action<Deck.Card[]>` | 手牌数组变动事件 |
| `Deck.onCardCostChanged` | `0x18` | `Action<Deck.Card>` | 单卡费用变动事件（驱动 `UICard.RefreshCost`） |
| `Deck.onCardEffectChanged` | `0x20` | `Action<Deck.Card>` | 卡牌特效变更事件 |
| `Deck.onCardAppearanceChangedE` | `0x28` | `Action<Deck.Card>` | 卡面外观变更事件 |
| `Deck.m_cardMap` | `0x40` | `Dictionary<uint, Deck.Card>` | 全卡牌按 `uniqueId` 索引 |
| `Deck.m_tokenMap` | `0x48` | `Dictionary<uint, Deck.TokenCard>` | 召唤物/装置卡索引 |
| `Deck.m_cards` | `0x50` | `Deck.Card[]` | 当前手牌有序数组 |
| `Deck.m_spawnDetailsTracker` | `0x58` | `Deck.SpawnDetailsTracker` | 部署与叠放操作详情追踪器 |
| `Deck.m_needUpdateDeckAura` | `0x60` | `bool` | 卡组光环脏标记 |
| `Deck.m_deckModifiers` | `0x68` | `List<DeckModifier>` | 卡组级修饰器列表（预处理后清空） |
| `Deck.m_deckLikeRuntimeCostModifiers` | `0x70` | `List<RuntimeCostModifier>` | 卡组级运行时费用修饰器列表（预处理后清空） |
| `Deck.m_deckMiscModifier` | `0x78` | `List<MiscSettingModifier>` | 卡组级杂项设定修饰器列表（预处理后清空） |
| `Deck.m_shouldSortThisFrame` | `0x88` | `bool` | 本帧手牌重排脏标记 |
| `Deck.m_deckAuras` | `0xA8` | `List<Deck.DeckAruaWrapper>` | 动态卡组光环列表（按 `overrideId`、`priority` 升序） |
| `Deck.m_isInDeckAuraLock` | `0xB0` | `bool` | 光环增删重入锁（激活期丢弃嵌套调用） |
| `Deck.m_shouldSortDeckAfterCostChange` | `0xB1` | `bool` | 费用变更后自动排序开关（由活跃光环动态启闭） |
| `Deck.m_rawCostOverrideManager` | `0xB8` | `Deck.DeckRawCostOverrideManager` | 单槽位原始费用覆写管理器 |
| `Deck.m_managedCardBuffController` | `0xC0` | `Deck.DeckManagedCardBuffController` | 托管卡牌 Buff 与 `COMBO_DRAW` 控制器 |

#### `Torappu.Battle.Deck.Card`（`L394392`）与 `TokenCard`（`L395054`）

| 类与字段 | 偏移 | 类型 | 语义说明 |
|---|---:|---|---|
| `Deck.Card.m_deck` | `0x10` | `Deck` | 所属手牌管理器 |
| `Deck.Card.m_remainingCnt` | `0x18` | `int` | 剩余可部署持有数 |
| `Deck.Card.m_data` | `0x20` | `BattleCharacterData` | 卡牌基础数据（`uniqueId`、`attributes` 等） |
| `Deck.Card.m_dataToShow` | `0x28` | `BattleCharacterData` | 模拟展示用外观数据（`MockAppearance`） |
| `Deck.Card.m_respawnTimer` | `0x30` | `PeriodicTimer` | 再部署冷却计时器 |
| `Deck.Card.m_fallbackHiddenInternal` | `0x38` | `bool` | 内部回退隐藏标志 |
| `Deck.Card.m_hiddenBy` | `0x40` | `EnableStateWithKey` | 多原因隐藏键集合（任一键生效即隐藏） |
| `Deck.Card.m_dontOccupyDeployCnt` | `0xB0` | `bool` | 是否不占用常规部署位 |
| `Deck.Card.m_dontOccupyMaxDeployCnt` | `0xB1` | `bool` | 是否不受最大部署位上限约束 |
| `Deck.Card.m_additionalBuildCondition` | `0xB4` | `AdditionalBuildCondition` | 额外可部署地块与动态部署条件（24 字节） |
| `Deck.Card.m_isExcludedFromBattle` | `0x131` | `bool` | 是否被移出当前战斗手牌 |
| `Deck.Card.m_deckBuffContainer` | `0x138` | `Deck.Card.DeckBuffContainer` | `DeckBuff` 属性修饰与部署透传容器 |
| `Deck.Card.m_cardBuffs` | `0x140` | `List<Deck.Card.CardBuff>` | 卡牌运行时状态 `CardBuff` 列表 |
| `Deck.Card.m_timeLimitedCardBuffs` | `0x148` | `List<Deck.Card.CardBuff>` | `LifeType.LIMITED` 限时 `CardBuff` 列表 |
| `Deck.Card.m_cardEffectTypeCounter` | `0x150` | `short[15]` | 卡面 `CardEffectType` 引用计数表 |
| `Deck.Card.m_respawnCostMultCnt` | `0x158` | `int` | 已累计再部署加费次数 |
| `Deck.Card.m_addRespawnCostMultCnt` | `0x15C` | `bool` | 回收时是否递增再部署计次 |
| `Deck.Card.m_respawnCostMaxMultiplier` | `0x160` | `FP` | 再部署最大附加费用倍率 |
| `Deck.Card.m_respawnCostMultiplier` | `0x168` | `FP` | 单次再部署附加费用倍率 |
| `Deck.Card.m_queuedRespawnCnt` | `0x170` | `int` | 排队等待充能的再部署次数 |
| `Deck.Card.m_cardModifiers` | `0x188` | `List<ICardModifier>` | 每帧 `OnTick` 推进的持手牌修饰器列表 |
| `Deck.Card.<comboState>k__BackingField` | `0x1A8` | `Deck.Card.ComboState` | 连携抽卡就绪态（`NONE=0, READY=1`） |
| `Deck.Card.<comboStateNotChanged>k__BackingField` | `0x1AC` | `bool` | 上次抽卡是否未改变连携状态 |
| `Deck.Card.<advancedBuildState>k__BackingField` | `0x1B0` | `AdvancedCardBuildState` | 特化部署状态标记（`IN_SPECIAL_BUILD=1`） |
| `Deck.Card.m_respawnCostMaxMultiplierOffset` | `0x1B8` | `FP` | 最大附加倍率天赋/卡面偏移 |
| `Deck.Card.<state>k__BackingField` | `0x1C0` | `Deck.Card.State` | 当前卡牌状态 |
| `Deck.Card.m_costDelta` | `0x1C4` | `int` | 卡面绝对费用修正 |
| `Deck.Card.m_rawCostScale` | `0x1C8` | `FP` | 卡面费用缩放系数 |
| `Deck.Card.m_newRespawnTimePeriod` | `0x1D0` | `FP` | 修正后新的再部署周期 |
| `Deck.Card.m_notValidToBuildByCardBuff` | `0x1D8` | `bool` | `MiscSettingModifier` 写入的禁部署标志 |
| `Deck.Card.m_respawnDisabled` | `0x1D9` | `bool` | 禁止再部署标志 |
| `Deck.Card.m_respawnTimerStopped` | `0x1DA` | `bool` | 暂停再部署冷却标志 |
| `Deck.Card.ignoreRespawningState` | `0x1DB` | `bool` | 是否无视 `RESPAWNING` 状态直接部署 |
| `Deck.Card.<attributes>k__BackingField` | `0x1E0` | `ObscuredAttributesSnapshot` | 反作弊加密属性快照 |
| `Deck.TokenCard.m_cardPolicy` | `0x1E8` | `Deck.Card.CardPolicy` | 召唤物卡牌策略（默认/唯一/排队） |
| `Deck.TokenCard.m_hostIsAlive` | `0x1EC` | `bool` | 宿主干员存活标志 |
| `Deck.TokenCard.m_spawnedCnt` | `0x1F0` | `int` | 已生成数量 |
| `Deck.TokenCard.m_rechargeOnlyOnce` | `0x1F4` | `bool` | 是否限制 `NORMAL` 充能仅触发一次 |
| `Deck.TokenCard.m_rechargeCnt` | `0x1F8` | `int` | 单次充能配额已消耗次数 |
| `Deck.TokenCard.<maxDeployCnt>k__BackingField` | `0x204` | `ObscuredInt` | 同时在场数量上限 |
| `Deck.TokenCard.<maxDeckStackCnt>k__BackingField` | `0x218` | `ObscuredInt` | 手牌堆叠上限 |

#### `DeckBuff`、`DeckRawCostOverrideManager`、`CardBuffOptions` 与 `Character` 透传字段

| 类与字段 | 偏移 | 类型 | 语义说明 |
|---|---:|---|---|
| `DeckBuff.cardEffectType` / `lifeType` | `0x00` / `0x04` | `CardEffectType` / `DeckBuffLifeType` | 卡面特效类型与手牌生命周期 |
| `DeckBuff.affectInHand` / `affectOutOfHand` | `0x08` / `0x09` | `bool` | 进手/离手触发开关（命中经 `_AffectDeckBuff` 借用 Dummy 实体执行效果） |
| `DeckBuff.wontSpawnWhenRallyPointSwitch` / `ignoreSpecialBuild` | `0x0A` / `0x18` | `bool` | 集结点切换屏蔽与特化部署豁免标志 |
| `DeckBuff.buff` / `skinId` | `0x20` / `0x28` | `BuffData` / `string` | 透传实体 Buff 配置与皮肤外观 ID |
| `DeckRawCostOverrideManager.data` | `0x18` | `DeckRawCostOverrideData` | 当前单槽位覆写字典与 `minCost` |
| `DeckRawCostOverrideManager.m_deckRawCostOverriderKey` / `m_attachedFrame` | `0x20` / `0x28` | `string` / `uint` | 覆写源标识键与生效逻辑帧号 |
| `CardBuffOptions.respawnTime` / `costDelta` / `rawCostScale` | `0x00` / `0x18` / `0x20` | `FP` / `int` / `FP` | 三趟求值中间态周期与费用字段 |
| `CardBuffOptions.remainingRespawnTime` / `appearanceData` | `0x50` / `0x58` | `FP` / `BattleCharacterData` | 剩余冷却中间态与未消费外观槽位 |
| `Character.m_dontOccupyDeployCnt` | `0x39A` | `bool` | 由 `BuildParam` 透传的不占部署位标记 |
| `Character.m_deckBuffDatas` / `m_deckBuffBlackboard` | `0x470` / `0x478` | `List<DeckBuff>` / `List<Blackboard>` | 待 `_SpawnDeckBuffs` 落地的 `DeckBuff` 与黑板 |
| `Character.m_additionalBuildCondition` | `0x4F0` | `AdditionalBuildCondition` | 透传的额外可部署条件快照 |
| `Character.m_advancedBuildState` / `m_deployCostThisTime` | `0x518` / `0x51C` | `AdvancedCardBuildState` / `int` | 特化部署状态与本次实际扣费额 |

#### `Torappu.Battle.BattleCostManager`（`L388806`）、`CostStatus`（`L386346`）与 `BattleController`

| 类与字段 | 偏移 | 类型 | 语义说明 |
|---|---:|---|---|
| `CostStatus.cost` | `0x10` | `ObscuredInt` | 当前费用 |
| `CostStatus.minCost` | `0x24` | `ObscuredInt` | 当前费用下限（支持负数） |
| `CostStatus.maxCost` | `0x38` | `ObscuredInt` | 当前费用上限 |
| `BattleCostManager.m_controller` | `0x10` | `BattleController` | 所属战斗主控 |
| `BattleCostManager.m_originCostIncreaseTime` | `0x18` | `float` | 原始每点回费秒数 |
| `BattleCostManager.m_costStatusDict` | `0x20` | `ListDict<PlayerSide, CostStatus>` | 按玩家阵营维护的费用状态 |
| `BattleCostManager.m_costTimerDict` | `0x28` | `ListDict<PlayerSide, PrecisePeriodicTimer>` | 按玩家阵营维护的高精度回费定时器 |
| `BattleCostManager.m_costTimerModifiers` | `0x30` | `ListDict<PlayerSide, PriorityQueue<CostTimerModifier>>` | 回费计时修饰器优先级队列 |
| `BattleCostManager.m_costAddLocked` | `0x38` | `bool` | 自然回费锁定状态 |
| `BattleCostManager.m_costLockReason` | `0x3C` | `int` | 锁费原因掩码/计数 |
| `BattleCostManager.m_negativeRecoveryMultiplier` | `0x40` | `float` | 负费用时自然回复倍率 |
| `BattleCostManager.m_deployCostPostDelta` | `0x44` | `int` | 部署后费用后置变化量 |
| `BattleCostManager.m_deployCostPostDeltaMinCost` | `0x48` | `int` | 部署后费用后置变化下限 |
| `BattleController.m_deckDict` | `0xB8` | `ListDict<PlayerSide, Deck>` | 各阵营待部署手牌区 |
| `BattleController.m_characterLimitDict` | `0xC8` | `ListDict<PlayerSide, ObscuredInt>` | 各阵营部署位上限 |

### 7.2 核心枚举与常量定义

- **`Deck.Card.CardPolicy`**（`L393764`）：`DEFAULT = 0`, `UNIQUE = 1`, `QUEUED = 2`
- **`Deck.Card.State`**（`L393774`）：`NONE = 0`, `READY = 1`, `USING = 2`, `RESPAWNING = 3`, `QUEUING = 4`
- **`Deck.Card.DeckBuffLifeType`**（`L393795`）：`ALL_THE_TIME = 0`, `UNTIL_NEXT_SPAWN = 1`
- **`Deck.Card.CardBuff.LifeType`**（`L394174`）：`UNTIL_NEXT_SPAWN = 0`, `HOLD_BY_BUFF = 1`, `ALL_THE_TIME = 2`, `UNTIL_NEXT_SPAWN_SYNC_WITH_BUFF = 3`, `IMMEDIATELY = 4`, `UNTIL_NEXT_SPAWN_DECK_TRIGGER_ONCE = 5`, `LIMITED = 6`
- **`Deck.Card.CardBuff.ModifierType`**（`L394188`）：`NONE = 0`, `RUNTIME_COST = 1`, `RUNTIME_RESPAWN_TIME = 2`, `REMAINING_RESPAWN_TIME = 3`, `MISC = 4`, `APPEARANCE = 5`, `E_NUM = 6`
- **`Deck.Card.CardEffectType`**（`L393804`）：`NONE = 0`, `DURANCE = 1`, `UNDEPLOYABLE = 2`, `TAUNT = 3`, `DEVOURED = 4`, `MUTATION = 5`, `MHWRBG = 6`, `WTRMAN_DISTURB = 7`, `CHOSEN_ONE = 8`, `ASCENSION = 9`, `ANGEL2 = 10`, `RL5_RELIC_CARDG = 11`, `RL5_CANDLE = 12`, `KALTS2_S3 = 13`, `IGNITE = 14`, `E_NUM = 15`
- **`Deck.Card.ComboState`** / **`AdvancedCardBuildState`** / **`DeckManagedCardBuffController.ManageType`**：`ComboState (NONE = 0, READY = 1)`；`AdvancedCardBuildState (DEFAULT = 0, IN_SPECIAL_BUILD = 1)`；`ManageType (ALL_THE_TIME = 0, COMBO_DRAW = 1)`
- **`CostLockReason`**（`L386377`）：`NONE = 0`, `DIALOG_SHOW = 1`, `AUTOCHESS_REST = 2`, `SANDBOX_V3_WAIT_BASE = 3`, `VASE_MODE = 4`
- **`Torappu.Battle.Consts`**（`L376693`–`L376694`）：`CHARACTER_RESPAWN_COST_MULTIPLIER = 0.5`、`CHARACTER_RESPAWN_COST_MAX_MULTIPLIER = 2`
- **`Torappu.Battle.Defaults`**（`L376769`–`L376770`）：`WITHDRAW_COST_RECOVER_RATIO = 0.5`、`MAX_WITHDRAW_COST_RATIO_OF_RAW_COST = 1`

### 7.3 跨模块边界与运行时依赖

- 关卡符文预处理（`CCostMul` / `CCostAdd` / `CRespawnTimeMul` / `LInitCostAdd` / `LCostIncreaseTimeMul` / `LCharacterLimitAdd` 等）与肉鸽预处理（`LCharacterLimitAdd` / `LInitCostAdd` / `MShuffleDeckCost` 等）对费用、手牌和部署上限的战前改写分别见 [全局 Buff、环境系统与符文](./global-buff-and-runes.md) 与 [集成战略（肉鸽）战前管线](./roguelike-pipeline.md)；
- 干员/召唤物开局属性面板构建与天赋/模组 Dummy 装配分别见 [属性系统](../combat/attributes.md) 与 [天赋体系与模组装配](../unit/talents-and-equips.md)；
- 关键类保留 xLua `__Hotfix*` 委托槽位以支持热更新逻辑覆写；暂停（`timeScale = 0`）与拖卡子弹时间（`0.2x`）边界下的 1 帧漂移受 Unity 原生 `TimeManager` 累加器行为影响。

---

## 8. 参考源码索引

> 所有行号与 RVA 均取自 Client `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1.1 | `BattleCostManager::InitCostForSide` (`0x6B7530`)<br>`BattleCostManager::UpdateCost` (`0x6B8C30`)<br>`BattleCostManager::SetCost` (`0x6B84E0`)<br>`BattleCostManager::_RefreshCostTimerModifier` (`0x6B8E40`)<br>`BattleCostManager::ModifyCostIncreaseTime` (`0x6B7B70`)<br>`BattleCostManager::SetCostIncreaseTime` (`0x6B8310`)<br>`BattleCostManager::RemoveCostTimerModifier` (`0x6B7D70`) | 阵营费用初始化<br>`PrecisePeriodicTimer` 自然回费与负费用 `-50%` 步长<br>设置当前费用并派发事件<br>修饰器周期连乘与 `ResetButKeepProgress`<br>调整自然回费周期<br>直写静态 `BattleOptions.COST_INCREASE_TIME` 且不改实例基准<br>按 `source.isValid` 注销回费修饰器（失效来源跳过清理） |
| §1.2 | `CostStatus::.ctor` (`0x691B70`)<br>`BattleCostManager::SetMaxCost` (`0x6B87C0`)<br>`BattleCostManager::SetMinCost` (`0x6B89D0`)<br>`BattleOptions::LoadOptions` (`0x60FD20`)<br>`BattleOptions::ModifyMaxCost` (`0x610130`)<br>`BattleOptions::ModifyMinCost` (`0x610250`)<br>`Nodes.CheckCost::Execute` (`0x11F6340`) | 费用上下限状态构造<br>修改阵营费用上限<br>修改阵营费用下限<br>从关卡选项加载费用配置<br>局内修改费用上限与 `MAX_COST_CEIL` 约束<br>局内修改费用下限<br>`_considerNegativeCost` 负费用条件判定 |
| §1.1–§1.3 | `BattleController::ModifyCost` (`0x660230`)<br>`BattleController::ModifyMaxCost` (`0x660A70`)<br>`BattleController::ModifyMinCost` (`0x660D00`)<br>`BattleController::ModifyCharacterLimit` (`0x65FF60`)<br>`BattleController::_DoApplyGlobalModifier` (`0x66D5A0`)<br>`BattleController::_SetNumCharacterLimit` (`0x674FE0`)<br>`BattleController::GetRemainingAvailableCharacterCnt` (`0x65C0C0`)<br>`UnitManager::GetPlayerCharacterCnt` (`0xB3DC90`)<br>`UnitManager::SetPlayerCharacterCnt` (`0xB3E370`)<br>`UnitManager::Register` (`0xB3E130`)<br>`UnitManager::Unregister` (`0xB3E7C0`) | 全局费用修改事件派发<br>全局最大费用调整<br>全局最小费用调整（`isPlaying` 门控与全局修饰器结算）<br>部署位上限 `[0, 99]` 修改<br>全局修饰器分发（费用/部署位/费用上下限）<br>局内部署位上限写入（`isPlaying` 门控与 `[0, 99]` 钳制）<br>剩余部署位查询（`>= 0` 钳制，未对 `side == 0` 映射）<br>查询在场玩家单位计数<br>更新在场玩家单位计数<br>单位入场登记<br>单位退场注销 |
| §2.1–§2.2 | `BattleController::SortDeckRuntime` (`0x668AF0`)<br>`BattleController::ForeachCard` (`0x65ACA0`)<br>`Deck::PreprocessDeck` (`0x70CF40`)<br>`Deck::OnFixedUpdate` (`0x70C8D0`)<br>`Deck::Compare` (`0x70AFE0`)<br>`Deck::Compare(DeckAruaWrapper, DeckAruaWrapper)` (`0x70AEA0`)<br>`Deck::AddDeckAura` (`0x70A480`)<br>`Deck::RemoveDeckAura` (`0x70E550`)<br>`Deck::SpawnCharacterOrToken` (`0x70EE40`)<br>`Deck::RecycleCard` (`0x70DBD0`)<br>`Deck::OnCardListChanged` (`0x70C420`)<br>`Deck::OnCardCostChanged` (`0x70C190`)<br>`DefaultGameMode::<SortDeck>b__74_0` (`0xD1A5D0`)<br>`UICard::RefreshCost` (`0x1307B80`) | 手牌运行时稳定冒泡排序（`IComparer<Deck.Card>`）、模式覆写与 `OnDeckSorted`<br>跨手牌遍历按协作/自走棋/PVP/单人模式分流 `selectSide`<br>手牌战前 11 步预处理<br>待部署区每帧更新驱动<br>局内 2 级动态排序（费用 + 干员优先）<br>卡组光环按 `overrideId` + `priority` 升序比较器<br>注册光环、重入锁与驱动 `m_shouldSortDeckAfterCostChange`<br>注销光环、重算自动排序开关且不唤醒被压制光环<br>卡牌部署校验、扣费、抽卡与双分支清理<br>卡牌回收调度入口<br>派发模式/UI 列表变更回调（不置排序脏标）<br>单卡费用变动事件与排序脏标记<br>开局 5 级手牌排序比较器<br>UI 卡槽费用显示刷新入口 |
| §1.3 / §2.1 | `Deck.CharacterCard::CheckBuildable` (`0x718C10`)<br>`Deck.TokenCard::Init` (`0x72B320`)<br>`Deck.TokenCard::CheckBuildable` (`0x72A6D0`)<br>`Deck.TokenCard::SpawnInternal` (`0x72C390`)<br>`Deck.TokenCard::get_isMaxDeployed` (`0x72CB50`)<br>`Deck.TokenCard::ForceRecharge` (`0x72AE80`)<br>`Deck.TokenCard::Recharge` (`0x72BE40`)<br>`Deck.TokenCard::CreateDummy` (`0x72AD00`)<br>`Deck.TokenCard::OnSpawned` (`0x72BD80`)<br>`Deck.TokenCard::OnRecycle` (`0x72BC70`) | 干员卡剩余部署位前置校验与保全派驻 `isLegionMode` 旁路<br>`TokenCard` 策略与堆叠上限初始化<br>召唤物可部署性与宿主/场上限校验<br>召唤物预制体实例化<br>同时在场数量上限判定<br>召唤物扩容充能、`m_rechargeOnlyOnce` 与 `QUEUED + ON_FINISH` 联动<br>召唤物常规充能（不修改上限）与排队计数联动<br>预览 Dummy 按 8 常规职业掩码 `639` 分流 `CreateCharacterDummy`<br>部署实时读取 `dontOccupyMaxDeployCnt` 递增 `m_spawnedCnt`<br>回收实时读取 `dontOccupyMaxDeployCnt` 递减 `m_spawnedCnt`（无 `>= 0` 下限钳制） |
| §3.1–§3.3 | `BattleFormula::CalculateRuntimeCardCost` (`0x6BB1A0`)<br>`Deck::ApplyDeployCostPostDelta` (`0x70AAE0`)<br>`Deck.Card::get_cost` (`0x704010`)<br>`Deck.Card::get_rawCost` (`0x705120`)<br>`Deck.Card::get_respawnCostMaxMultiplier` (`0x7057A0`)<br>`Deck.Card::get_respawnRemainingTime` (`0x7059B0`)<br>`Deck.Card::Draw` (`0x6FD610`)<br>`Deck.Card::ResetRespawnTime` (`0x700490`)<br>`Deck.Card::OnTick` (`0x6FF1C0`)<br>`Deck.Card::OnRecycle` (`0x6FE900`)<br>`RuntimeRespawnTimeModifier::ApplyFirstPass` (`0x726F60`)<br>`RuntimeRespawnTimeModifier::ApplySecondPass` (`0x727130`)<br>`RuntimeRespawnTimeModifier::ApplyModifierFinalPass` (`0x727010`) | 先乘取整再偏移钳制的运行时费用公式<br>部署后追加费用偏移修正<br>卡面最终运行时费用求值<br>属性费 → 原始费用覆写 → `2.0x` 再部署加费<br>再部署加费总倍率上限求值<br>读取再部署计时器剩余时间<br>抽取手牌扣减持有数与状态变更<br>按 `attributes.respawnTime` 重置再部署冷却<br>再部署计时、`LIMITED` Buff、修饰器与插件四阶段更新<br>仅 `UNIQUE && USING` 递增计次并以新周期重启冷却<br>再部署周期覆写、绝对偏移与禁用/停表开关<br>再部署周期比例缩放<br>再部署周期 `[m_minValue, m_maxValue]` 钳制 |
| §3.4 | `Character::Withdraw` (`0xAC4750`)<br>`Character::FinishWithReplace` (`0xABA4C0`)<br>`Character::WithdrawByLevel` (`0xAC4560`)<br>`Character::get_allowWithdrawGainCost` (`0xAC9C60`)<br>`Character::FinishMe` (`0xABA1C0`)<br>`Character::OnFinish` (`0xABE4C0`)<br>`Character::SetWithdrawCostRecoverRatio` (`0xAC2650`)<br>`Token::Withdraw` (`0xB2C640`)<br>`Token::get_allowWithdrawGainCost` (`0xB318D0`) | 干员主动撤退 `0.5x` 返费、`Math.Ceiling` 上限与退场原因映射<br>替换退场同走撤退返费并压栈替换者（原因码 `9`）<br>关卡强制撤退零返费（原因码 `12`）<br>干员撤退返费允许标志<br>干员退场结算主流程<br>干员退场回调与卡牌回收触发<br>修改干员撤退返费倍率<br>召唤物撤退处理<br>召唤物固定零返费覆写 |
| §4.1 | `Deck.Card.DeckBuffContainer::AddDeckBuffWithKey` (`0x719ED0`)<br>`Deck.Card.DeckBuffContainer::_RemoveDeckBuff` (`0x71C1B0`)<br>`Deck.Card.DeckBuffContainer::_DoUpdateAttributeModifier` (`0x71B7E0`)<br>`Deck.Card.DeckBuffContainer::FinishDeckBuffsOnSpawned` (`0x71AA10`)<br>`Deck.Card.DeckBuffContainer::OnCardPutInHand` (`0x71B400`)<br>`Deck.Card.DeckBuffContainer::OnCardGetOffHand` (`0x71B260`)<br>`Deck.Card::_AffectDeckBuff` (`0x7014F0`)<br>`Deck.Card::AddCardBuff` (`0x6FBD70`)<br>`Deck.Card::_UpdateCardBuff` (`0x702930`)<br>`Deck.Card::MockAppearance` (`0x6FE5E0`)<br>`Deck.Card::FinishCardBuffByKey` (`0x6FD9C0`)<br>`Deck.Card::FinishCardBuffByOwner` (`0x6FDB20`)<br>`Deck.Card::FinishCardBuffByCard` (`0x6FD800`)<br>`Deck.Card::RemoveCardBuff` (`0x7000F0`)<br>`Deck.Card::RemoveCardBuffByKey` (`0x6FFEB0`)<br>`Deck.Card::FinishCardBuffsOnSpawned` (`0x6FDC70`) | 无条件分配 `DeckBuffWrapper` 入表并同步属性<br>递减特效计数、卸载属性修饰后移除并回池<br>按 `OverrideType` 四分支（`UNIQUE`/优先队列/`STACK`）裁决<br>部署清理 `UNTIL_NEXT_SPAWN` 与 `ignoreSpecialBuild` 豁免<br>倒序检查 `CheckAffectInHand` 并经 `_AffectDeckBuff` 执行效果<br>倒序检查 `CheckAffectGetOffHand` 并经 `_AffectDeckBuff` 执行效果<br>通过 `TouchPrefab` 借用 Dummy 实体执行进手/离手 `DeckBuff`<br>无条件追加 `CardBuff`、登记限时队列并触发重算<br>Pre-pass → 三趟求值 → 写回/冷却 → Post-pass 清理 `IMMEDIATELY`<br>写入 `m_dataToShow` 并直调 `m_deck.onCardAppearanceChangedE`（未判空）<br>按 `key` 倒序移除 `CardBuff` 并调用 `_UpdateCardBuff`<br>按 `owner` 倒序移除 `CardBuff` 并调用 `_UpdateCardBuff`<br>按 `sourceCardUid` 倒序移除 `CardBuff` 并调用 `_UpdateCardBuff`<br>移除单条 `CardBuff` 并回收共享特效插件（不调 `_UpdateCardBuff`）<br>按 `key` 批量移除 `CardBuff`（不调 `_UpdateCardBuff`）<br>按 `LifeType` 分流处理部署消耗与全卡组同 key 清理 |
| §4.2–§4.3 | `BattleController::_GenerateDeckDict` (`0x66EBC0`)<br>`Deck::HideCard` (`0x70BF70`)<br>`Deck::ActivateHiddenCard` (`0x70A1D0`)<br>`Deck.Card::SetHidden` (`0x700680`)<br>`EnableStateWithKey::SetState` (`0x6A73950`)<br>`Deck::_PreprocessOverrideableModifiers<object>` (`0x4771FD0`)<br>`Deck::_PostProcessDeckModifiers` (`0x70FE20`)<br>`Deck::_PostProcessDeckRuntimeMiscModifiers` (`0x710430`)<br>`Deck::_PostProcessDeckLikeRuntimeCostModifiers` (`0x70FB90`)<br>`Deck.Card::Init` (`0x6FE300`)<br>`Deck.Card::_PreprocessDeckBuffs` (`0x701E00`)<br>`Deck.Card::ProcessDeckModifier` (`0x6FF900`)<br>`Deck.Card::UpdateDeckAttributeData` (`0x701220`)<br>`Deck.Card::<UpdateDeckAttributeData>b__166_0` (`0x700A30`)<br>`Deck.Card::DealDummyTalent` (`0x6FCFF0`)<br>`CardBuffWithSkill::DealAttachInDummy` (`0xD8B880`)<br>`LevelScriptNodes.HideCard::Execute` (`0xD6F430`)<br>`Scheduler::_DoShowAllHiddenCards` (`0x9AC920`) | 构建阵营卡组字典并调度 `PreprocessDeck`（非活跃阵营误用 `break`）<br>向手牌压入隐藏原因键<br>解除指定隐藏原因键<br>更新卡牌 `m_hiddenBy` 状态<br>多原因键集合写入与移除<br>`IOverrideableDeckModifier` 同 key 优先级预处理入口<br>`MinCostExtremeSetting` 同键极值/跨键累加并驱动 `Card.ProcessDeckModifier`<br>按 `IsTriggered` 返回 `lifeType` 创建杂项 `CardBuff`<br>硬编码 `LifeType.UNTIL_NEXT_SPAWN (0)` 创建一次性费用 `CardBuff`<br>单卡触摸预制体、驱动费用/DeckBuff 预处理与初始化计时器<br>收集 `DeckModifier` 与 `GlobalBuff` 注入 `DeckBuff`（空黑板补位循环初值错误）<br>调用 `TryHookMaxMultiplier` 并在返回 `false` 时无条件复位 `m_respawnCostMaxMultiplier` 为 `2.0x`<br>战中重算卡牌属性并经 `TouchPrefab` 重建快照<br>重建 `ObscuredAttributesSnapshot`（不重挂 `DeckBuff` 且不触发 `_UpdateCardBuff`）<br>4 条独立顺次分支分发 Dummy 阶段卡组天赋<br>技能行为在 Dummy 阶段向自身卡牌注入 `CardBuff`<br>关卡脚本隐藏指定手牌节点<br>波次动作 `SHOW_ALL_HIDDEN_CARDS` 批量解锁 |
| §4.4–§4.5 | `BattleController::CreateCharacter` (`0x6539C0`)<br>`BattleController::CreateToken` (`0x659560`)<br>`BattleController::OnCharacterFinished` (`0x661130`)<br>`Deck::AddRawCostOverrider` (`0x70A950`)<br>`Deck.DeckRawCostOverrideManager::Apply` (`0x71E870`)<br>`Deck.DeckRawCostOverrideManager::TryGetOverrideRawCostData` (`0x71EB50`)<br>`Deck.DeckRawCostOverrideManager::RemoveRawCostOverriderDataByCardUid` (`0x71E9D0`)<br>`Deck.DeckManagedCardBuffController::Init` (`0x71DE20`)<br>`Deck.DeckManagedCardBuffController::OnCardDrawn` (`0x71DFC0`)<br>`Deck.DeckManagedCardBuffController.ManagedComboDrawCardBuff::OnCardDrawn` (`0x71F580`)<br>`Deck.Card::SpawnPrefab` (`0x700730`)<br>`Deck.Card::OnSpawned` (`0x6FEEC0`)<br>`Deck.Card::OnSpawnOperationSucceed` (`0x6FED80`)<br>`Character::_BuildAtInternal` (`0xAC5DA0`)<br>`Character::_SpawnDeckBuffs` (`0xAC9060`)<br>`Character::CheckBuildable` (`0xAB8920`)<br>`Character::CheckRespawnSelfBuildable` (`0xAB8FE0`)<br>`Character::Born` (`0xAB7F30`)<br>`Character::OnBorn` (`0xABDD30`)<br>`Character::RespawnSelf` (`0xAC1AF0`)<br>`Character::RespawnSelfAsPredefined` (`0xAC19E0`)<br>`Character::MoveLikeRespawnSelf` (`0xABCB70` / `0xABCD80`)<br>`Character::MoveLikeRespawnExternal` (`0xABCA20`)<br>`Character::_MoveLikeRespawn` (`0xAC75E0`)<br>`DefaultGameMode::OnCharacterRespawnFailed` (`0xCE7720`)<br>`Character::OnRallyPointLikeReborn` (`0xABECF0`) | 干员实例化落位（提前置位 `isSpawnOperationSucceed` 且失败未回滚）<br>召唤物实例化落位（提前置位 `isSpawnOperationSucceed` 且失败未回滚）<br>干员退场回收分流（仅跳过 `10/11`，预置宿主联动 `RecycleTokenCard`）<br>公开覆写入口，内置 `AllowOverrideRawCost()` 占槽门控<br>底层单槽位无条件覆写并记录 `m_attachedFrame`<br>校验字典并在 `minCost > 0` 时钳制下限<br>按单卡 UID 注销原始费用覆写项<br>激活常驻托管 `CardBuff`<br>分发抽卡事件至全部 `COMBO_DRAW` 条目<br>掩码 `384` 排除召唤物/装置、切换 `comboState` 与抽己复位<br>调度子类 `SpawnInternal` 并分流 `OnSpawned` / `OnSpawnOperationSucceed` / `m_deck.OnCardSpawn`<br>部署日志记录与游戏模式回调<br>无新实体叠放成功时记录手操部署日志（`isOverlapLike: true`）<br>`BuildParam` 透传与 `try/finally` 临时注入 `param.cost`<br>三重门控校验后将 `DeckBuff` 落地为实体 `Buff`<br>常规部署校验（实时同步 `m_additionalBuildCondition` 并检部署位上限）<br>自身重部署校验（硬编码跳过剩余部署位上限检查）<br>隐藏地块阻断干员出生<br>出生完成清零 `m_dontOccupyDeployCnt` 与上下朝向渲染偏移<br>先退场后重生成（原因码 `10`，无失败兜底）<br>以预置方式先退场后重生成（原因码 `10`）<br>位移式自身重部署（原因码 `11`，失败调模式兜底）<br>外部位移式重部署（原因码 `12`）<br>位移重部署底层实现与 `OnCharacterRespawnFailed` 兜底<br>常规模式重部署失败清零 `lastFinishReason` 并 `RecycleCard` 回手<br>集结点/替身复活重激活触发碰撞体并重新落地 `DeckBuff` |
| §5.1–§5.2 | `Svash2DeckAuraBehaviour::OnEvent` (`0x1078FC0`)<br>`DeckBuffCardBuffDeckArua::_ApplyByFilter` (`0x106D9D0`)<br>`Nodes.CreateDeckBuffWithSelectOrder::Execute` (`0x1171590`)<br>`Nodes.Svash2LRCardPositionSwap::Execute` (`0x11196E0`)<br>`Nodes.Svash2LRCardPositionSwap::GenerateCostDic` (`0x11199E0`)<br>`Nodes.Svash2LRCardPositionSwap::_SwapCardByCount` (`0x111A0B0`)<br>`Nodes.Svash2RemoveCardOverrideByCardUid::Execute` (`0x111A6B0`)<br>`Nodes.CreateCardBuff::Execute` (`0x110F490`)<br>`Nodes.AssignCardRemainingCntToBlackboard::Execute` (`0x10DFDE0`)<br>`Nodes.HideCard::Execute` (`0x1178190`)<br>`Nodes.HideCard::<Execute>b__0` (`0x117DFF0`)<br>`Nodes.GainToken::Execute` (`0x11FFC20`) | 监听 `ON_START`/`ON_FINISH` 注册与注销卡组光环<br>按筛选委托同步维护手牌 `DeckBuff` 与 `CardBuff`<br>按 `CardUtil` 位置序向目标手牌附加 `DeckBuff`<br>凛御银灰 S3 左右换费入口与唯一键格式化<br>两阶段双指针换费配对算法（阶段一右优先近/狙/术）<br>写入单槽位覆写、挂跟踪 `DeckBuff` 并立即重排手牌<br>落地按单卡 UID 注销原始费用覆写<br>通用 `CardBuff` 施加节点（岁躯强撤前挂减益）<br>统计指定装置卡剩余持有数至黑板<br>按卡名与在手状态隐藏手牌主入口<br>`HideCard` 手牌过滤闭包写入 `m_hiddenBy`<br>向玩家手牌区注入/补充召唤物与装置卡 |
