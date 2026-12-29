# 战斗加载与战前装配

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[帧循环与单帧执行顺序](./frame-loop.md) · [全局事件总线与全局黑板](./event-bus-and-blackboard.md) · [本地反作弊与战斗快照](./anticheat-and-snapshots.md) · [天赋与模组装配](../unit/talents-and-equips.md) · [全局 Buff 与符文](../stage/global-buff-and-runes.md) · [波次调度、敌人组与胜负判定](../stage/waves-and-enemies.md) · [代理指挥与操作录制](../stage/auto-replay.md) · [肉鸽藏品与随机管线](../stage/roguelike-pipeline.md) · [关卡脚本、战中演出与剧情控制](../stage/level-script-and-opera.md)

《明日方舟》一场战斗从点击进入关卡到首个逻辑帧开始运转，依次经过编队与 `uniqueId` 转换、场景过渡预载与资源采集、`BattleController` 主控装配与首帧切入三条连续管线；单局运行期间，所有局内专用模块通过 `BattleController.SingletonHost` 统一惰性托管，并在退战时集中释放，阻断跨局状态泄漏。

![战斗加载与战前装配流程](../diagrams/engine-battle-loading.svg)

---

## 1. 编队与 `uniqueId` 位掩码转换

### 1.1 进战参数组装与 `DataConvertUtil` 编队分支

进入战斗场景前，外围流程经 `BattleStartController`（`StartBattle` `0x2890DA0`、`StartLocalBattle` `0x2891310` 或 `StartFastBattle` `0x2891050`）发起请求，并在 `_ProcessStartBattleSucceed`（`0x47478C0`）构造 `BattleInOut.InParams` 写入全局入口 `BattleInOut.instance`。

| 字段名（偏移） | 类型 | 核心用途 |
|---|---|---|
| `battleId` (`0x00`) / `levelData` (`0x08`) | `string` / `LevelData` | 战斗局唯一标识与关卡静态配置 |
| `playerDataList` (`0x10`) / `stageInfo` (`0x18`) | `List<BattlePlayerData>` / `BattleStageInfo` | 己方与协作方战前编队、关卡难度与 Loading 展示信息 |
| `isAutoBattle` (`0x91`) / `autoBattleJournal` (`0x98`) | `bool` / `BattleLogger.Journal` | 代理作战标记与回放录制日志 |
| `squadLocalData` (`0xF0`) / `friendData` (`0xF8`) | `SquadItemStruct[]` / `SquadFriendData` | 本地编队槽位与助战好友信息 |
| `difficulty` (`0x134`) / `runeInput` (`0x168`) | `LevelData.Difficulty` / `IRuneDataHolder` | 难度（普通/突袭/磨难等）与外部符文持有器 |
| `runtimeLoadConfig` (`0x1B8`) / `roguelikeMeta` (`0x1E0`) | `List<ObjectConfig>` / `BattleRoguelikeMeta` | 战中分帧预热配置与集成战略元数据 |
| `gameModeMeta` (`0x290`) / `multiSceneHolder` (`0x2F0`) | `Nullable<GameModeMeta>` / `IMultiSceneHolder` | 游戏模式元信息与多子场景持有器 |

帐号/UI 层编队由 `DataConvertUtil.CreateBattlePlayerData(BattleStartOption)`（`0x2794BF0`）组装为 `List<AdvancedCharacterInst>` 并转发至 `BattleDataConverter.ConvertToBattlePlayerData`（`0xB36310`）。其核心分流逻辑为：

1. **纯预置与可选技能预置分支**：当 `!option.isMemory && (option.isPredefine || DataConvertUtil.CheckStagePredefine(option.difficulty, option.levelData))` 成立时进入预置路径：
   - 若 `!option.isSkillSelectablePredefined`，传入空的 `List<AdvancedCharacterInst>`，完全交由后续关卡预置注入；
   - 若 `option.isSkillSelectablePredefined == true`，经 `_GenBattleSlotsWithLevelData`（`0x27A35A0`）→ `_GenCharInstWithSlotData`（`0x27A4130`）生成允许自选技能的槽位列表。
   - 两条预置分支传入的 `assistChar` 均为 `null`，且 `resetIdCounterFlag = true`。
2. **常规编队与回忆分支**：当上述预置条件不满足（即 `isMemory == true` 或常规非预置关卡）时：
   - **空编队保护**：若 `option.squadSlots` 为空，直接抛出 `GameDataException`。
   - **助战干员转换**：当 `option.assistCharData` 非空且 `charId` 非空时，构造独立 `AdvancedCharacterInst`：同步等级、精英阶段、潜能、皮肤、`tmplId`，将 `favorPoint` 经 `FavorDB` 转为 `favorBattlePhase`，技能等级合算为 `mainSkillLvl + selectSkill.specializeLevel`，选装模组写入单个 `UniqueEquipPair`，强制 `showSpIllust = false`，并调用 `PlayerData.GenerateFakeValidCharInstId(squadSlots.Length, FakeInstType.ASSIST /* 1 */)` 赋予伪实例 ID。
   - **常规槽位组装**：经 `_GenBattleSlotsWithPlayerData`（`0x27A3850`）→ `_GenCharInstWithPlayerData`（`0x27A3A80`），结合 `PlayerData.instance.data` 与代理校验用的 `BattleLogger.CharInfo` 生成 `slots`，连同助战实例一并送入 `ConvertToBattlePlayerData`。

### 1.2 `BattleDataConverter.ConvertToBattlePlayerData` 转换顺序

`BattleDataConverter.ConvertToBattlePlayerData`（`0xB36310`）将 `slots`、`assistChar`、`levelData` 与 `difficulty` 合并产出 `BattlePlayerData`（包含 `playerSide`、`characters[]`、`tokens[]`），其严格步骤如下：

1. **计数重置**：若 `resetIdCounterFlag` 为真，将静态递增计数器 `s_uniqueId` 归零。
2. **助战干员转换**：若 `assistChar != null`，经 `_ConvertInternal`（`0xB37FF0`，`isToken = false, isAssistChar = true`）生成 `BattleCharacterData`，显式置位 `isAssistChar = true`（偏移 `0x93`）后加入角色列表。助战干员不写入预置卡去重集合。
3. **玩家编队转换**：当 `isSkillSelectablePredefined || isMemory || !CheckStagePredefine(difficulty, levelData)` 且 `slots` 非空时，逐项经 `_ConvertInternal`（`isToken = false, isAssistChar = false`）转换并加入角色列表；在 `isSkillSelectablePredefined || isMemory` 场景下，将 `charId` 记录入去重集合。
4. **关卡预置卡注入**：调用 `DataConvertUtil.GenPredefinedCardsToInject(levelData, difficulty)` 获取预置卡数组；仅对 `charId` 不在去重集合内的条目分配伪实例 ID（`FakeInstType.PREDEFINED /* 2 */`）并调用 `ConvertToCharacterData`（`0xB36D40`）追加至 `characters`。
5. **召唤物与关卡预置体组装**：根据难度确定数据源——突袭/四星难度（`Difficulty.FOUR_STAR == 2`）调用 `LoadComposeHardPredefine(levelData)`，否则读取 `levelData.predefines`。随后依次填充 `tokens` 列表：
   - **干员绑定召唤物**：同步遍历已生成的角色列表及其输入槽位，凡 `charData.tokenOrHostKey`（`0x98`）非空即调用 `_ConvertToTokenData`（`0xB39BB0`），并将产物 `tokenData.uniqueId` 回写到宿主的 `charData.tokenOrHostUniqueId`（`0xA0`）。本函数不对多个干员携带同键召唤物做合并或去重。
   - **预置召唤物卡**：遍历 `tokenCards`（`0x28`），以 `isToken = true` 转换并写入 `tokenInitialCnt`（`0xA4`）。
   - **预置场上角色/装置**：遍历 `characterInsts`（`0x10`），经 `_ConvertToTokenData`（`0xB39EB0`）转换后将 `pChar.GetAliasId()` 写入 `tokenOrHostKey`。

干员属性、模组 `UniEquipUtil.CheckFilter` 过滤及天赋替换细部参见 [天赋与模组装配](../unit/talents-and-equips.md)；此外转换器还提供 `OverrideMainSkillBlackboardIfExist`（`0xB37A20`）与 `OverrideTalentBlackboardIfExist`（`0xB37B00`），分别将输入中的 `overrideSkillBlackboard` 与 `overrideTalents` 覆写至产物。

### 1.3 `_GetUniqueIdByPlayerId` 位掩码编码规则

`BattleDataConverter.GetUniqueIdByPlayerId`（`0xB37400`）经热更分发后调用 `_GetUniqueIdByPlayerId(int playerInstId, bool isCharacter, bool isAssistChar, PlayerSide playerSide)`（`0xB3A130`），利用高位类型掩码与阵营移位（`PLAYER_SIDE_SHIFT = 1 << 20 = 0x0010_0000`）编码出无符号 32 位 `BattleCharacterData.uniqueId`：

| 判定条件 | 编码公式（`side = (uint)playerSide`） | 类型高位掩码 |
|---|---|---|
| `playerInstId <= 0` | `(++s_uniqueId) + (side << 20)` | 无高位类型掩码（递增分配） |
| `playerInstId > 0 && isCharacter && isAssistChar` | `(playerInstId + (side << 20)) \| 0x20000000` | `MASK_PLAYER_ASSIST_CHAR` (`0x2000_0000`) |
| `playerInstId > 0 && isCharacter && !isAssistChar` | `(playerInstId + (side << 20)) \| 0x80000000` | `MASK_PLAYER_CHARACTER` (`0x8000_0000`) |
| `playerInstId > 0 && !isCharacter` | `(playerInstId + (side << 20)) \| 0x40000000` | `MASK_PLAYER_TRAP_OR_TOKEN` (`0x4000_0000`) |

> **`BattleCharacterData.uniqueId` 与 `BObject.instanceUid` 的职责边界**：
> - `BattleCharacterData.uniqueId`（`0x6C`）属于战前数据转换标识，用于待部署手牌索引、宿主与召唤物互查，以及经 `TryGetPlayerIdByUniqueId`（`0xB37F20`）和 `ShiftBackPlayerSide`（`0xB37D70`）反解回帐号侧 `playerInstId`；
> - 局内逻辑对象的 `BObject.instanceUid`（`0x18`）由全局单调递增计数器 `++s_battleUidCounter` 实时分配，专门决定每帧实体遍历与结算先后顺序（详见 [帧循环与单帧执行顺序](./frame-loop.md)）。

### 1.4 肉鸽临时招募与 `BattleCharacterData` 核心结构

在集成战略模式中，`BattleRoguelikeMeta` 携带临时招募干员列表 `tmpCharList`（`0x20`）、扩展玩家数据 `exBattlePlayerData`（`0x28`）、干员专项 Buff `charBuffs`（`0x30`）与雇佣表 `employCharDict`（`0x90`）。预采集期由 `RoguelikeGameMode.GatherPreloadAssets()`（`0xD25070`）调用 `_TryGatherTempCharacters`（`0xD27520`）和 `_TryGatherTempTokens`（`0xD27740`）提前生成临时单位数据供资源收集；装配期由 `RoguelikeGameMode.PreprocessPlayerData`（`0xD264E0`）完成与 `playerDataList` 的合并及干员 Buff 注入（外围藏品与 `unKeepBuff` 链路详见 [肉鸽藏品与随机管线](../stage/roguelike-pipeline.md)）。

转换后的 `BattleCharacterData` 继承自 `BattleEntityData`（含 `id`、`alias`、`tmplId`、`attributes` 等基础信息），其核心分层结构如下：

| 数据区段（偏移） | 关键字段 | 职责与生命周期 |
|---|---|---|
| **基础与身份** (`0x40`–`0xA4`) | `level`、`evolvePhase`、`potentialRank`、`favorBattlePhase`、`skinData`、`uniqueId`、`isToken`/`isPredefined`/`isHidden`/`isAssistChar`、`tokenOrHostKey`/`tokenOrHostUniqueId`/`tokenInitialCnt` | 承载静态配置、皮肤预制体、部署位类型与宿主/召唤物绑定关系 |
| **部署与能力** (`0xA8`–`0x138`) | `buildCondition`、`mainSkillIndex`/`mainSkill`、`talents`、`trait`、`uniEquipQueries`/`uniEquips`/`uniEquipSettings` | 确定部署条件、所选技能、天赋与特性以及模组覆盖配置 |
| **跨再部署共享** (`shared` `0x160`) | `originCost`、`buildCnt`、`deathCnt`、`externalBlackboardDict` | 属于 `SharedData`，干员撤退/击倒后再部署仍持续保留累计部署次数、死亡次数与外部黑板状态 |
| **动态运行时扩展** (`runtimeData` `0x180`) | `dynamicAbilities`、`overrideAvatarID`、`extraGroupTags`、`mapLayer` | 属于 `RuntimeData`，承载局内由符文/藏品/关卡机制动态注入的能力、覆写头像、额外分组标签与地图层信息 |

---

## 2. 场景加载与资源预采集

### 2.1 `BattleLoader` 11 态（`0..10`）协程装配顺序

切换至过渡场景后，`BattleLoader.Start()`（`0x6BD8E0`）经 `_BeforeDoLoad()`（`0x6BD9E0`）启动协程 `_DoLoad()`（`0x6BDD90`），其编译器状态机 `BattleLoader.<_DoLoad>d__7.MoveNext`（`0x6D3E50`）严格按 11 个状态推进：

| State | 执行内容与分支逻辑 | 挂起等待 (`yield return`) | 下一 State |
|---:|---|---|---|
| **`0`** | 校验 `BattleInOut.instance.hasInput`（无输入则调 `_OnFailed` `0x6BF5A0` 终止）；同步 Spine 动画懒加载开关并 `HGString.Reset()`；**并行启动协程** `CommonFinishBattleRequest.BattleData.TouchForCacheType()` | `ForceUnloadAllEvenUsedAndReloadRuntimeModules()` | **`1`** |
| **`1`** | 拷贝输入至 `<input>`；处理代理连战与重开的 `BattleInfoCache` 缓存，恢复或保存 `BattleDataConverter.s_uniqueId`；若 `BattleAdditiveLoader.currParam == null`，构建叠加模块任务 `<loadAdditiveModules>`；初始化 `_loadingUI` 数据与动态字体重绑 | `WaitForSeconds` | **`2`** |
| **`2`** | 若远程配置 `disableBuffTemplateDB` 为真则按需加载 `BuffDB` 模板；若模式为 `MULTIPLAYER (2)` 或 `COOPERATE (13)` 则执行 `_DoMultiplayerLoad`（`0x6BDE40`）；按是否存在 `multiSceneHolder` 分支启动资源采集 | 多场景：`_collector.GatherMultiLevelData(...)`<br>常规：`_collector.Gather(...)` | 多场景 → **`3`**<br>常规 → **`4`** |
| **`3` / `4`** | 将 `_collector.GetRuntimeLoadConfigs()` 写回 `input.runtimeLoadConfig` 并更新 `BattleInOut`；同步调用 `PoolManager.LoadPools(_collector.GetPreloadConfigs())`；若有叠加模块任务则等待之，否则直接衔接清理 | 有叠加任务：`<loadAdditiveModules>`<br>无叠加任务：`ResourceManager.UnloadUnusedAssets()` | 有叠加 → **`5`**<br>无叠加 → **`6`** |
| **`5`** | 等待叠加 UI 模块加载完成，衔接未使用资源卸载 | `ResourceManager.UnloadUnusedAssets()` | **`6`** |
| **`6`** | 解析主场景名 `LevelUtils.GetSceneName(input.levelData)`（空则 `_OnFailed` 退出）；计算最小 Loading 剩余时长 `remain = _minLoadingTime - (Time.time - m_startLoadingTime)` | `remain > 0`：`WaitForSeconds(remain)`<br>`remain <= 0`：调用 `_loadingUI.StartSwitchScene()` 并等待转场动画 | `remain > 0` → **`7`**<br>`remain <= 0` → **`8`** |
| **`7`** | 最小 Loading 时长补足结束，调用 `_loadingUI.StartSwitchScene()` 播放切场动画 | `WaitForSeconds`（切场动画） | **`8`** |
| **`8`** | 执行 `System.GC.Collect()`；若存在 `multiSceneHolder`，调用 `ProcessMainLevelData(ref input.levelData)` 改写主关卡数据并启动子场景加载；否则直落 State `9` | `multiSceneHolder.DoSubSceneLoad()` | **`9`**（或直落） |
| **`9`** | 再次 `SetInParams` 写回 `ProcessMainLevelData` 的修改；经 `ResourceRouter.GetMapScenePath` 异步加载主地图场景 `LoadSceneAsync`；若存在 `multiSceneHolder`，向 `op.completed` 挂接 `OnMainSceneLoaded` | `<op>`（`AsyncOperation`） | **`10`** |
| **`10`** | 校验 `op != null && op.isDone`：成功则清空状态引用结束协程（控制权交由主场景 `BattleController`）；否则调 `_OnFailed` 退回外围界面 | — | 结束 |

### 2.2 `_CreateAdditiveLoadTasks` 叠加模块边界

`BattleLoader.LoadAdditiveModuleInstruction._CreateAdditiveLoadTasks`（`0x6D20E0`）遍历 `BattleAdditiveModuleType` 枚举值（`UI_SYSTEM = 0`、`ENUM = 1`），**仅对 `UI_SYSTEM (0)` 创建 `_CreateLoadUISystem`（`0x6D2200`）异步加载任务**；若无有效任务直接返回 `null`。大地图或特殊玩法的附加子场景不经由叠加模块任务表，而是由上述 State `8` 中的 `IMultiSceneHolder.DoSubSceneLoad()` 承担。

### 2.3 `ResourceCollector` 预采集顺序与对象池默认预热容量

`ResourceCollector.ResourceCollectHandler` 内部基于 `TaskWrapper` 异步队列（`DoGatherTaskAsync` `0x981AB0`）递归收集 **8 类 `PreloadType`**，所有资产路径统一由 `ResourceRouter` 解析：

`CHARACTER (0)` · `TOKEN (1)` · `ENEMY (2)` · `PROJECTILE (3)` · `EFFECT (4)` · `DYNAMIC_ABILITY (5)` · `ENV_SYSTEM (6)` · `GLOBAL_BUFF (7)`

三路采集入口职责清晰：

1. **玩家侧（`GatherFromPlayerDataList` `0x984490`）**：顺序遍历每个 `BattlePlayerData`，先对 `characters` 逐项投递 `CHARACTER (0)` 任务，再对 `tokens` 逐项投递 `TOKEN (1)` 任务。任务执行时（`GatherCharacter` `0x982C00` / `GatherToken` `0x985250`）递归展开皮肤替换资源与枪口（`GatherSkin` `0x985160`）、模组预制体（`GatherUniEquip` `0x985370`）、天赋关联额外敌人（`GatherExtraEnemyFromTalent` `0x983430`）、技能依赖（`GatherSkill` `0x985070`）及技能特效黑名单屏蔽（`GatherSkillRelatedEffectBlacklist` `0x984F80`）。
2. **关卡侧（`GatherFromLevelData` `0x983A70`）**：按严格 6 步顺序采集：
   1. **波次动作扫描**：遍历 `waves → fragments → actions`，`ActionType.SPAWN (0)` 将敌人键记入出场集合 `spawnEnemyKeys`；`PLAY_BGM (4)` 调 `BattleAudioLoader.PreloadCustomTrigger`；`PLAY_OPERA (7)` 调 `_GetOperaPreloadRes`（`0x987EA0`）提取演出音频与特效键；
   2. **演出音/效入队**：调用 `BattleAudioLoader.PreloadOperaRes`，并逐项投递演出特效 `EFFECT (4)`；
   3. **敌人库引用采集**：遍历 `levelData.enemyDbRefs` 与 `levelData.runtimeData.extraEnemyDbRefs`，经 `EnemyDB.TryGet` 成功后投递 `ENEMY (2)`；
   4. **波次出场过滤**：遍历关卡覆写表 `levelData.enemies`，**仅当 `spawnEnemyKeys.Contains(enemyData.keyInLevel)` 为真**时才投递 `ENEMY (2)`，避免预载实际未出场的冗余敌人配置；
   5. **预置体采集**：按难度选取 `LoadComposeHardPredefine` 或 `levelData.predefines`，对 `characterInsts` 与 `tokenInsts` 调用 `BattleDataConverter.TouchCharacterData`（`0xB37E50`）后投递 `CHARACTER (0)` 与 `TOKEN (1)`；
   6. **符文与通用音频**：调用 `GatherInputAndLevelRunes`（`0x984910`）预采符文关联的动态 `GlobalBuff` / `EnvSystem` / 召唤物卡牌，最后调用 `BattleAudioLoader.PreloadOthers` 完成其余通用音效预热。
3. **模式侧（`GatherAssetsFromGameMode` `0x981F20`）**：回调 `GameModeFactory.GatherPreloadAssets()`（`0xC900F0`），按具体模式补充动态资源（如肉鸽临时招募单位与环境系统）。

在递归展开技能、Buff、ActionNode 与元素爆发特效的同时，`BattleAudioLoader` 同步预载角色语音、敌人音效、技能/Buff/特效/环境与演出音频。各对象池预热容量常量固定如下：

| 预热类别 | 容量常量名 | 默认预热容量 |
|---|---|---:|
| 敌人 / 投射物 / 动态能力 | `ENEMY_PRELOAD_CNT` / `PROJECTILE_PRELOAD_CNT` / `DYNAMIC_ABILITY_CNT` | `10` |
| 特效与自动复用池 | `EFFECT_PRELOAD_DEFAULT_CNT` / `EFFECT_AUTO_REUSE_CAPACITY` | `10` |
| 全局 Buff / 环境系统 | `GLOBAL_BUFF_CNT` / `ENV_SYSTEM_CNT` | `1` |

---

## 3. `BattleController` 主控装配与首帧切入

主地图场景激活后，`BattleInitializer.DoPreProcess()`（`0x6BC1A0`）先调用 `BattleController.BattleInitializerOnly_EarlyInit(GameModeMeta)`（`0x6515A0`）缓存静态 `s_cachedModeMeta`。随后常规局经 `LoadGame`（`0x65F110`）→ `_PreLoadGameInternal`（`0x674280`，内部执行 `_RegisterModules` `0x674CF0` 注册全部 `IBattleModule`）进入 `_LoadGameInternal`（`0x6702F0`）；代理回放局则经 `LoadAutoReplayGame`（`0x65D1E0`）提取 `journal.randomSeed` 传入 `_LoadGameInternal` 并置位 `m_isAutoReplayOn = true`、`speedLevel = 2`（回放细节见 [代理指挥与操作录制](../stage/auto-replay.md)）。

### 3.1 `_LoadGameInternal` 装配阶段总序

| 阶段 | 核心执行步骤 | 关键落点与衔接 |
|---:|---|---|
| **1–2** | 绑定 `playerDataList` / `levelData` / `mapData` / `levelId` / `playerSide`；通过 `GameModeFactory.Create` 创建 `m_gameMode` 并执行 `m_gameMode.Init` | 模式层可在 `IGameMode.Init` 中改写 `ref randomSeed` |
| **3–4** | 依次 `OnInit()` 物理管理器、关卡脚本管理器、动作执行管理器；按模式与远程配置决定 `SpineAnimatorBatchUpdater` 与 `ParticleEffectManager` 开关 | 完成底层辅助管理器初始化 |
| **5–8** | 将种子写入 `m_randomSeed`（`ObscuredInt`）并 `ResetSeed()`；执行 `m_gameMode.PreprocessLevelData`；按难度选取 `m_predefines`；调用 `m_logger.LogSquadAndRandomSeed` | 固化确定性 RNG 流并记录战前编队与种子日志 |
| **9** | 调用 `LoadGameWithRune`（`0x65D610`）执行 10 步符文、关卡选项、地图、全局 Buff/环境系统、卡组、`BattleOptions.LoadOptions`、`ClientAntiCheatChecker.Init` 及对象池装配 | 符文 10 步细部见 [全局 Buff 与符文](../stage/global-buff-and-runes.md)，本地校验见 [本地反作弊与战斗快照](./anticheat-and-snapshots.md) |
| **10–12** | 创建 `UnitManager`；初始化 `SchedulerDriver`（注入主调度器、隐藏组开关与模式子调度器）；若 `isMultiLayerMap` 为真，刷新多层地图相机原点 | 衔接刷怪调度与单位容器 |
| **13–14** | 依次初始化演出控制器、相机与地图特效（`_InitCameraAndMapEffects` `0x66F700`）、对话控制器、Spine 描边管理器；开启 `map.BeginBatchTileUpdate(false)` 并初始化主题控制器；遍历 `m_modules` 调用 `IBattleModule.OnGameInit(levelOptions)` | 演出与脚本机制见 [关卡脚本、战中演出与剧情控制](../stage/level-script-and-opera.md) |
| **15** | 置 `state = BattleController.State.INITED_BUT_NOT_START (1)`；执行 `_LoadPredefinedData(m_predefines)`（`0x671F30`）加载预置实体；调用 `m_logger.LogRuneSnapshot()`；执行 `m_gameMode.OnPostInit()` 与 `m_globalEnvSystemController.PostInit()` | 主控正式进入就绪待开打状态，并采样符文快照 |
| **16–17** | 派发 `BattleEventCenter.EmitCommonEvent(1)` 与 `BattleEvent.ON_GAME_READY (0)`；按需播放关卡 BGM（`"ON_GAME_READY"`）与环境音（`"ON_ENV_SHOW"`）；遍历 `m_modules` 调用 `OnGameReady()` 并触发清空 `m_pendingGameReadyCallbacks` | 广播就绪事件并完成模块就绪通知（事件总线见 [全局事件总线与全局黑板](./event-bus-and-blackboard.md)） |
| **18** | 将 `input.runtimeLoadConfig` 逐条入队 `m_paddingPools`（`0x298`）；配置 `PoolManager` 卸载与释放策略；置 `m_haveGameLoaded = true` | `m_paddingPools` 随后在 `Update()` 渲染帧分帧预热（就绪态每帧出队 2 个，运行态每帧 1 个，见 [帧循环与单帧执行顺序](./frame-loop.md)） |

### 3.2 `StartGame` 与首帧 6 步启动序

调用 `BattleController.StartGame()`（`0x66A120`）时，主控并不直接切入运行态，而是将默认启动委托 `<StartGame>b__400_0`（`0x66B490`）交由 `m_gameMode.StartGame(doDefaultStart)` 控制——常规模式（`DefaultGameMode` `0xCE89E0`）直接放行，活动、教学或联机模式则可在此插入开场演出、准备倒计时或等待同步。委托触发后严格执行 6 步首帧切入：

```text
1. eventPool.Emit(BattleEvent.ON_GAME_PRE_START /* 1 */, null)
2. 行优先遍历地图全部地块 (y: 0..height-1, x: 0..width-1) → map[y, x].OnGameStart()
3. 按注册顺序遍历 m_modules → IBattleModule.OnGameStart()
4. 若 map.isBatchingTileUpdate 为真 → map.EndBatchTileUpdate(true)
5. state = BattleController.State.PLAYING (2)
6. BattleEventCenter.oriEventPool.Emit(BattleEvent.ON_GAME_START /* 2 */, null)
```

自下一次 Unity `FixedUpdate` 起，`BattleController.OnTick` 即以 30 Hz 固定步长推进首个逻辑帧。

### 3.3 单位注册、分桶查询、全局 Buff 重挂与预置 / NPC 落地边界

1. **单位注册严格三步序（`BattleController.RegisterUnit` `0x665AF0`）**：
   - 当 `state == BattleController.State.NONE (0)` 时直接静默返回；在 `INITED_BUT_NOT_START (1)`、`PLAYING (2)` 与 `FINISHED (3)` 均放行；
   - 放行后严格依次执行三步：（1）`unitManager.Register(unit)`；（2）`gameMode.OnUnitRegistered(unit)`（含协作、自走棋、生息、敌方对决、肉鸽对决等模式特化分支）；（3）正序遍历 `m_globalBuffs (+0x68)`，对每条 `GlobalBuff` 调用 `TryAddBuff(unit, isInit: true)`。循环每轮动态读取 `m_globalBuffs.Count`——若某条全局 Buff 的 `TryAddBuff` 回调期间向 `m_globalBuffs` 追加了新全局 Buff，该新条目会在同一次 `RegisterUnit` 中立即对当前单位生效。
2. **单位容器分桶查询边界（`UnitManager`）**：
   - `UnitManager` 内部以 `UnorderedArray<Unit>` 分桶维护 `characters`（`+0x18`，`SideType.ALLY` 桶）、`enemies`（`+0x20`，`SideType.ENEMY` 桶）与 `neutralUnits`（`+0x28`，`SideType.NEUTRAL` 桶）；
   - **`GetFirstCharacterByUid`（`0xB3DA40`）与 `GetCharacterById`（`0xB3D190`）**：两者均**仅扫描 `characters`（`SideType.ALLY` 桶）**，不扫描 `enemies` 与 `neutralUnits` 桶（中立或切换至敌方阵营的 `Character`/装置/召唤物对其不可见；跨阵营按 ID 查询须使用支持 `SideType` 掩码的 `GetCharactersById_DISPOSE` `0xB3D4C0`）。同时，由于底层 `UnorderedArray` 删除采用尾元素交换，线性扫描返回的首个命中项为**无序桶首项**，不对应部署序或 `instanceUid` 序；
   - **`GetUnitsBySingleSide`（`0xB3DD30`）**：当入参为单一位掩码 `ALLY (1)` / `ENEMY (2)` / `NEUTRAL (4)` 时，直接返回对应内部实时 `UnorderedArray<Unit>` 引用（零拷贝）；传入 `NONE (0)` 或任意复合掩码（如 `BOTH_ALLY_AND_ENEMY (3)`、`ALL (7)`）时，先输出 `DLog.LogError`，随后仍分配容量硬编码为 `512` 的新 `UnorderedArray<Unit>` 并依次拷贝合并对应阵营桶返回。
3. **状态切换与复活的两趟全量 `GlobalBuff` 重刷**：
   - `BattleController.OnTokenCategoryChanged`（`0x6639D0`）、`OnRallyPointLikeReborn`（`0x662B10`）与 `OnEnemyRebornAfterFakeDeath`（`0x662320`）均采用**两趟分离的全表遍历**处理 `m_globalBuffs (+0x68)`：第一趟正序对全部 `GlobalBuff` 执行 `TryRemoveBuff(unit, true)` 整体剥离，第二趟再正序对全部 `GlobalBuff` 执行 `TryAddBuff(unit, true)` 整体重挂。即使部分全局 Buff 对该单位的匹配条件未发生变化，其关联 Buff 也会完整经历剥离与重挂生命周期。
4. **预置单位落地清格与别名回绑（`_CreatePredefinedCharacter` `0x66CFE0`）**：
   - 先经 `ConvertToCharacterData` → `OverrideMainSkillBlackboardIfExist` → `OverrideTalentBlackboardIfExist` → `_PreprocessPredefinedCharacter(..., out isExcluded)`；若 `isExcluded == true`（被符文剔除）直接返回 `null`；
   - 若 `data.tokenOrHostKey (+0x98)` 非空，则线性扫描 `GetDeck(PlayerSide.DEFAULT /* 0 */).cards`，首匹配 `isPredefined == true && card.data.tokenOrHostKey == slot.GetAliasId()` 的预置 `TokenCard` 并双向回写 `tokenOrHostUniqueId`；
   - 在 `Character.BuildAsPredefined` 之前**无条件调用 `tile.ClearCharacterIfExists()`** 清除目标格既有干员，该清格早于随后的 `tile.LocateCharacter(inst, false, false)` 校验——若 `LocateCharacter` 返回 `false`，新单位回池并返回 `null`，而原占据该格的干员已被永久清除且无法回滚。
5. **关卡 NPC 刷出（`BattleController.CreateNpc` `0x657740`）**：
   - 构造临时 `AdvancedCharacterInst` 硬编码属性 `level = 1`、`phase = 0`、`favorBattlePhase = 0`、`potentialRank = 0`、`playerInstId = -1`，随后以 `isDialogTarget = true`、`sideType = SideType.ALLY (1)`、`playerSide = 0`、`doPreprocess = false` 转调 `CreateRuntimeInst`（不占部署位、跳过 `CheckBuildable` 并绕过 `RuneTarget.CHARACTER` 符文预处理；内部抛出异常时调用 `CriticalAlertAndForceExit` 强退整局战斗）；
   - 若目标格已有干员（`tile.GetCharacter() != null`），`CreateNpc` 调用 `existingChar.Withdraw(switchToDeadState: false, force: true, manual: true, logAutoWithdraw: false)` 强清占格；由于传入 `manual: true`，该强撤会按 `FinishReason.WITHDRAW (4)` 结算返还部署费用，并写入一条 `BattleLogger.LogManualWithdraw` 手操撤退录像记录。

---

## 4. 局内单例容器与战后释放（`BattleController.SingletonHost`）

`BattleController` 实现 `ISingletonMonoHost`，并持有 `m_singletonHost: BattleController.SingletonHost`（`0x2E8`），为生命周期严格限定在**单场战斗内**的模块提供统一的宿主容器：

- **惰性创建与绑定模型**：容器内部以 `m_instStore: Dictionary<Type, object>`（`0x10`）存储实例。外部通过 `BattleController.GetOrCreateSingleton<TSingleton, THost>`（`0x4744DD0`）转发至 `SingletonHost.GetOrCreate<T>(creator)`（`0x48EFA20`），按 `typeof(T)` 惰性构造并缓存；各业务单例通过继承 `SingletonWithMonoHost<TSingleton, BattleController>` 或经 `SingletonWithMonoHostInitializer<BattleController>.BindSingletonWithMonoHost<T>()` 绑定至主控。
- **绑定至 `BattleController` 的 14 个局内单例**：

| 功能分类 | 绑定单例类名 | 主要职责 |
|---|---|---|
| **事件、UI 与引用桥** | `BattleUIBridge`、`BattleEventCenter`、`PtrObjRef` | 战内 UI 通信、[全局事件总线](./event-bus-and-blackboard.md)与对象句柄引用管理 |
| **资源释放与渲染辅助** | `KeepInBattleResDisposer`、`MultiSceneAssetDisposer`、`BakeMuzzleDataHolder`、`SpineAnimatorRenderHelper` | 局内/多场景资产托管释放、烘焙枪口与 Spine 渲染辅助 |
| **参数对象池** | `ParamVariablePool`、`ParamVariablePool<T>`、`ParamListVariablePool<T>` | 动作与事件参数的局内类型化复用池 |
| **模式管理器与数据中心** | `AutoChessGameManager`、`ArkDexGameManager`、`ArkDexDataCenter`、`EnemyDuelDataCenter` | 特定模式局内管理与状态数据中心 |

- **销毁与异常语义**：战斗退出或释放时，`BattleController.OnDestroy`（`0x6613F0`）与 `DoNoDestroyRelease`（`0x659D10`）触发 `SingletonHost.Dispose()`（`0x6D3100`）。该方法遍历 `m_instStore` 对所有实现 `IDisposable` 的实例依次执行 `Dispose()`，最后将 `m_instStore` 置空以阻断跨局状态泄漏。遍历过程由 `try / catch` 包裹，若任一单例释放抛出异常，容器会在安全释放字典枚举器后**重新抛出该异常**，不会静默忽略。

---

## 5. 关键客户端函数与符号索引

| 类与方法 | RVA | 核心职责 |
|---|---|---|
| `BattleStartController._ProcessStartBattleSucceed` | `0x47478C0` | 构造 `BattleInOut.InParams` 并写入全局进战参数 |
| `DataConvertUtil.CreateBattlePlayerData` | `0x2794BF0` | 分流预置/回忆/常规编队并组装助战 `AdvancedCharacterInst` |
| `BattleDataConverter.ConvertToBattlePlayerData` | `0xB36310` | 转换助战、编队、预置卡与绑定/预置召唤物至 `BattlePlayerData` |
| `BattleDataConverter._GetUniqueIdByPlayerId` | `0xB3A130` | 执行 4 分支阵营移位与高位掩码编码生成 `uniqueId` |
| `BattleLoader.<_DoLoad>d__7.MoveNext` | `0x6D3E50` | 驱动 11 态（`0..10`）战前加载、缓存同步、预采集与切场状态机 |
| `LoadAdditiveModuleInstruction._CreateAdditiveLoadTasks` | `0x6D20E0` | 仅针对 `BattleAdditiveModuleType.UI_SYSTEM (0)` 创建叠加加载任务 |
| `ResourceCollectHandler.GatherFromPlayerDataList` | `0x984490` | 投递玩家角色与召唤物预采集任务 |
| `ResourceCollectHandler.GatherFromLevelData` | `0x983A70` | 按 6 步序采集波次、演出、敌人引用、出场过滤、预置体与符文 |
| `ResourceCollectHandler.GatherAssetsFromGameMode` | `0x981F20` | 回调模式层补充动态预采集资源 |
| `BattleController.LoadGame` / `LoadAutoReplayGame` | `0x65F110` / `0x65D1E0` | 常规局与代理回放局主控加载入口 |
| `BattleController._LoadGameInternal` | `0x6702F0` | 统筹模式初始化、种子、符文衔接、调度器、预置实体与分帧池预热 |
| `BattleController.LoadGameWithRune` | `0x65D610` | 衔接符文 10 步装配、选项、地图、卡组与本地校验初始化 |
| `BattleController.StartGame` / `<StartGame>b__400_0` | `0x66A120` / `0x66B490` | 经模式放行后按 6 步启动序切入 `State.PLAYING (2)` |
| `BattleController.RegisterUnit` | `0x665AF0` | 校验 `state != NONE`，按 `UnitManager.Register` → `gameMode.OnUnitRegistered` → 动态长度遍历 `m_globalBuffs` 三步注册 |
| `UnitManager.GetFirstCharacterByUid` / `GetCharacterById` | `0xB3DA40` / `0xB3D190` | 仅扫描 `ALLY` 桶 `characters`，返回 `UnorderedArray` 无序桶首个命中项 |
| `UnitManager.GetCharactersById_DISPOSE` | `0xB3D4C0` | 按 `SideType` 位掩码跨三阵营桶筛选 `Character` 并返回池化列表 |
| `UnitManager.GetUnitsBySingleSide` | `0xB3DD30` | 单阵营掩码零拷贝返内部引用；复合掩码/空掩码分配容量 `512` 新容器拷贝合并 |
| `BattleController.OnTokenCategoryChanged` / `OnRallyPointLikeReborn` / `OnEnemyRebornAfterFakeDeath` | `0x6639D0` / `0x662B10` / `0x662320` | 对 `m_globalBuffs` 执行先全量 `TryRemoveBuff`、再全量 `TryAddBuff` 的两趟重刷 |
| `BattleController._CreatePredefinedCharacter` | `0x66CFE0` | 预置单位符文剔除、预置召唤物别名回绑与早于 `LocateCharacter` 的无条件清占格 |
| `BattleController.CreateNpc` | `0x657740` | 硬编码 1 级属性刷出盟友 NPC；强清占格时传入 `manual: true` |
| `BattleController.GetOrCreateSingleton<TSingleton, THost>` | `0x4744DD0` | 转发至 `SingletonHost.GetOrCreate`（`0x48EFA20`）惰性获取局内单例 |
| `BattleController.SingletonHost.Dispose` | `0x6D3100` | 遍历释放局内 `IDisposable` 单例、清空字典并在异常时重抛 |
