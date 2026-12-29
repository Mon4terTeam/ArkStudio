# 本地反作弊与战斗快照

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[帧循环与单帧执行顺序](./frame-loop.md) · [定点数与随机数](./fixed-point-and-rng.md) · [战斗加载与战前装配](./battle-loading.md) · [代理指挥与操作录制](../stage/auto-replay.md)

《明日方舟》客户端托管层（`GameAssembly.dll`）围绕战斗数据完整性与本地资产防篡改，构建了四条相互衔接的机制链路：局内周期抽检与内存混淆存储、战中快照采样与结算报文封装、开战响应与本地配置表/脚本验签，以及面向对决、联机与街机模式的确定性状态哈希和独立计分追踪。本文仅客观记录客户端托管层的架构与实现逻辑，不涉及外围非托管反作弊模块及服务端风控策略。

![托管层本地校验、战斗快照与数据验签概览](../diagrams/engine-anticheat-and-snapshots.svg)

---

## 1. 局内本地抽检（`ClientAntiCheatChecker`）与 ACTk 内存混淆

### 1.1 初始化与周期调度流转

`BattleController.m_antiCheatChecker`（`+0x198`）持有 `ClientAntiCheatChecker`，承担局内轻量级抽检职责。在 `BattleOptions.LoadOptions` 完成后，主控调用 `Init(BattleOptions.MOVE_MULTIPLIER, BattleOptions.COST_INCREASE_TIME)`（`0x68F8E0`）将移速倍率与回费周期基准值写入混淆字段 `m_moveMultiplier`（`ObscuredFloat`，`+0x10`）和 `m_costIncreaseTime`（`ObscuredFP`，`+0x28`），同时重置随机间隔计时器 `m_checkTimer`（`+0x50`）、清零已查次数 `m_checkTimes`（`ObscuredInt`，`+0x58`）并将 `m_isValidBattle`（`ObscuredBool`，`+0x6C`）置为 `true`。退战清理阶段由 `Clear()`（`0x68F770`）重置内部状态。

在 `BattleController.OnTick` **阶段 3 末尾**（晚于所有在场实体、地图及关卡脚本 Tick），引擎每帧调用 `ClientAntiCheatChecker.OnFixedUpdate(FP deltaTime)`（`0x68FA80`）：

1. **前置守卫**：仅当 `(bool)m_isValidBattle == true` 时进入推进流程。
2. **随机周期触发**：当 `m_checkTimer.isValid && m_checkTimer.Tick(deltaTime)` 到期时，先递增 `++m_checkTimes`，再调用 `_DoCheck()`（`0x690920`），随后调用 `_ResetTimer()`（`0x690D90`）按静态区间 `RANDOM_TIME_RANGE` 重设下一次触发间隔。
3. **上限与失败停表**：每次推进末尾检测 `(int)m_checkTimes >= (int)MAX_CHECK_TIMES || !(bool)m_isValidBattle`；一旦满足，立即调用 `m_checkTimer.MarkInvalid()` 使计时器永久失效，本局剩余时间不再执行本地抽检。

### 1.2 `_DoCheck` 执行序与三项校验细则

`_DoCheck()`（`0x690920`）内部采用两阶段串行结构：

- **第一阶段**：遍历 `unitManager.enemies` 中全部非空敌人，逐一计算 `m_isValidBattle = _CheckEnemyMoveSpeed(enemy) & m_isValidBattle`。该循环**不因单次失败提前中断**，会完整检查当帧所有在场敌人。
- **第二阶段**：仅当第一阶段完成后 `m_isValidBattle` 仍为 `true`，才遍历 `unitManager.characters` 中全部非空干员，逐一计算 `m_isValidBattle = _CheckCharacterAttackTime(character) & m_isValidBattle`。
- **回费周期检查状态**：`_CheckCostIncreaseTime()`（`0x690220`）在类内实现了完整的校验逻辑与豁免分支，但**未在当前 `_DoCheck()` 中被调用**。

| 检查方法与枚举键 | 豁免与跳过条件 | 比对逻辑 | 异常写入 `m_errorLog[type]` 的记录项 |
|---|---|---|---|
| `_CheckEnemyMoveSpeed` (`0x6905A0`)<br>`ENEMY_MOVE_SPEED = 0` | 无跳过条件 | 取 `enemy.moveSpeed`、`enemy.attributes.GetValue(MOVE_SPEED).AsFloat()` 与 `(float)m_moveMultiplier`，经 `MathUtil.Equals(float, float)` 比对在场移速与属性移速倍率乘积的一致性 | 写入 4 项：`enemy.moveSpeed`、属性 `MOVE_SPEED`、`m_moveMultiplier`、`BattleOptions.MOVE_MULTIPLIER` |
| `_CheckCostIncreaseTime` (`0x690220`)<br>`LEVEL_OPTIONS_COST_INCREASE = 1` | `gameMode is RoguelikeDuelGameMode` 时直接返回 `true` 豁免 | 校验 `MathUtil.GE((FP)costTimerPeriodTime, m_costIncreaseTime)`（实际回费周期小于基准值即判异常） | 写入 3 项：`costTimerPeriodTime`、`m_costIncreaseTime`、`BattleOptions.COST_INCREASE_TIME` |
| `_CheckCharacterAttackTime` (`0x68FD10`)<br>`CHARACTER_ATTACK_TIME = 2` | 分别检查 `character.attack` 与 `character.combat` 槽位；非 `AbstractAnimatedAbility` 或 `timeMode != FROM_ATTACK_SPEED (0)`（即 `FROM_ANIMATION`/`SPECIFIED`/`LOAD_FROM_BLACKBOARD`）时跳过 | 对符合条件的 `attack` 与 `combat` 独立校验 `MathUtil.Equals(ability.cooldown, ability.periodTime)`（两者均为 `FP`，不因 `attack` 失败跳过 `combat`） | 写入 2 项：`ability.cooldown`、`ability.periodTime`（每次失败覆盖写 key `2`） |

### 1.3 本地校验边界与日志读取路径

- **静默记录、不上浮阻断**：本地检测发现异常时，仅将 `m_isValidBattle` 置为 `false`（触发停表）并将异常现场写入 `m_errorLog`（`ListDict<int, List<object>>`，`+0x78`），**不会在局内弹出提示框、中断战斗、强制断线或触发即时网络上报**。
- **不涵盖的维度**：`ClientAntiCheatChecker` 不在本地校验干员/敌人血量、单次伤害、治疗量或逻辑流逝时间；这些数值连同战中采样快照一并在战后上传，交由服务端进行一致性复核。
- **托管层访问路径**：`ClientAntiCheatChecker.get_errorLog()`（`0x6911B0`）在托管代码层**仅由 `BattleLogger.BattleStats.TakeSnapShot`（`0x7541F0`）单点读取**，无其他旁路上报路径；`BattleController.get_antiCheatChecker()`（`0x677EE0`）除供 `BattleStats.TakeSnapShot` 读取外，亦经由 `XLua.CSObjectWrap.TorappuBattleBattleControllerWrap._g_get_antiCheatChecker` 暴露给 Lua 脚本层。

### 1.4 `Obscured*` 内存混淆与 ACTk 检测器边界

核心战斗属性（`AttributesData`、`Attributes`、`BattleOptions`、随机种子、生命与费用、`ClientAntiCheatChecker` 基准字段及开战签名公钥字段）广泛采用 `CodeStage.AntiCheat.ObscuredTypes`（`ObscuredInt` / `ObscuredFloat` / `ObscuredBool` / `ObscuredString` / `ObscuredVector2`）以及封装了 `ObscuredLong` 的定点数混淆类型 `Torappu.ObscuredFP`（定点数底层表示见 [定点数与随机数](./fixed-point-and-rng.md)）。核心运行时另维护 `RuntimeAttributesSnapshot` 与 `Deck.Card.ObscuredAttributesSnapshot`，借助 `ObscuredFP` / `ObscuredInt` 对面板属性及手牌数值进行内存隔离。

客户端程序集内置了 5 个 `CodeStage.AntiCheat.Detectors` 检测器类（`ObscuredCheatingDetector`、`SpeedHackDetector`、`InjectionDetector`、`TimeCheatingDetector`、`WallHackDetector`），其托管层集成状态分为两个层面：

- **检测器启动入口零直接调用**：5 个检测器的 `StartDetection` 重载在托管代码层均无直接调用引用，未由主控或战斗初始化代码显式启动（其是否通过场景预制体 `autoStart` 或热更脚本按需挂载属于外部运行时配置范畴）。
- **混淆类型内部钩子保持活跃**：`Obscured*` 类型的读写与校验路径内部广泛保留了对 `ObscuredCheatingDetector.get_ExistsAndIsRunning`（`0x6962D30`）与 `ActDetectorBase.OnCheatingDetected`（`0x6961B10`）的检查与回调挂接；当检测器实例处于运行状态时，混淆值校验异常即可触发基类回调。

---

## 2. 战中混淆快照与结算报文封装链路

### 2.1 `Torappu.Battle.AntiCheat` 六类快照与采样上限

`Torappu.Battle.AntiCheat` 命名空间定义 6 个顶层快照类型（含 3 个嵌套 `AttributesSnapshot` 结构体），均使用 `ObscuredFloat` / `ObscuredInt` 对关键数值实施内存混淆存储，并经 `ToList()` 序列化为紧凑数组上报：

| 快照类型 | 核心与混淆存储字段 | 构造 / 序列化 RVA | 采样时机与单局上限 |
|---|---|---|---|
| `BlackboardSnapshot` (`class`) | `ObscuredFloat[] values`（黑板浮点值扁平数组） | `CreateFrom` `0xF71A80` | 嵌入干员、敌人运行时与藏品快照 |
| `CharacterSnapshot` (`struct`) | `ts`、`AttributesSnapshot`（`maxHp`/`atk`/`def`/`magicResistance`/`attackSpeed`/`baseAttackTime` 为 `ObscuredFloat`，`cost`/`blockCnt`/`respawnTime` 为 `ObscuredInt`）、`talents[]`、`skill`、`trait` | `TryCreateFrom` `0xF72F70`<br>`ToList` `0xF72BD0` | `Character.m_snapshotTimer` 随机周期经 `LogCharacterSnapshot`（`0x74F8F0`）触发，战终由 `_PostProcessCharacters`（`0x6740C0`）对在场存活干员补采；单干员上限 `MAX_SNAPSHOTS_FOR_SINGLE_CHARACTER = 1` |
| `EnemySnapshot` (`struct`) | `ts`、`AttributesSnapshot`（7 个 `ObscuredFloat`：`maxHp`/`atk`/`def`/`magicResistance`/`attackSpeed`/`baseAttackTime`/`moveSpeed`） | `TryCreateFrom` `0xF77B40`<br>`ToList` `0xF77840` | 敌人静态配置采样（`LogEnemySnapshot` `0x750180`）；同敌种上限 `MAX_SNAPSHOTS_FOR_SAME_ENEMY = 1` |
| `EnemyRuntimeSnapshot` (`struct`) | `ts`、`AttributesSnapshot`（8 个 `ObscuredFloat`，在静态版基础上增加实时 `hp`）、`skills[]`、`talents[]` | `TryCreateFrom` `0xF77180`<br>`ToList` `0xF76E40` | `Enemy.m_runtimeSnapshotTimer` 经 `LogEnemyRuntimeSnapshot`（`0x74FD50`）触发（受 `IGameMode.enableEnemyRuntimeSnapshot` 控制）；同敌种上限 `MAX_RUNTIME_SNAPSHOTS_FOR_SAME_ENEMY = 1` |
| `RuneSnapShot` (`struct`) | `ts`、`key`、`ObscuredInt professionMask`、`ObscuredInt buildableMask`、`List<DataPair> blackboard` | `TryCreateFrom` `0xF841A0`<br>`ToList` `0xF84080` | `_LoadGameInternal` 阶段 15 由 `LogRuneSnapshot`（`0x752350`）全量采集 |
| `RelicSnapshot` (`struct`) | `key`、`layer`、`BlackboardSnapshot blackboard` | `TryCreateFrom` `0xF83F70`<br>`ToList` `0xF83E90` | 集成战略藏品初始化时由 `LogRoguelikeRelicSnapshot`（`0x752060`）采集 |

- **战终干员快照兜底补采（`BattleController._PostProcessCharacters` `0x6740C0`）**：战斗结束时，主控遍历 `unitManager.allUnits`，仅对其中 `Character.alive == true` 的在场干员调用 `Character.LogSnapshotIfNot()` 执行兜底快照补采。若干员在场时间短于 `m_snapshotTimer` 随机周期且在战终前已撤退、阵亡或进入濒死态（`alive == false`），则不会由此路径补采 `CharacterSnapshot`。

### 2.2 `BattleStats.TakeSnapShot` 全量审计字段

战斗结束进入结算时，`BattleLogger.AchieveStats(BattleController)`（`0x74F6F0`）调用 `BattleLogger.BattleStats.TakeSnapShot(BattleController, BattleLogger)`（`0x7541F0`）汇总全场统计、混淆快照、环境信息与本地反作弊日志：

| 字段组 | 字段偏移与名称 | 类型 | 采集来源与审计用途 |
|---|---|---|---|
| 战果与费用统计 | `+0x10` `killedEnemiesCnt`<br>`+0x14` `unnatrualRecoveredCost`<br>`+0xB0` `checkKilledCnt`<br>`+0xB4` `leftHp` | `int` / `bool` | 击杀数、非自然回费总量（技能/天赋/撤退等）、击杀数校验标记与剩余目标生命 |
| 伤害与逻辑时长 | `+0xB8` `totalHeal`<br>`+0xBC` `totalDamage`<br>`+0xC0` `fixedPlayTime`<br>`+0xC8` `restartCompleteTimeList`<br>`+0x100` `autoReplayCancelled` | `float` / `long`<br>`List<int>` / `bool` | 总治疗量、总伤害量、确定性毫秒逻辑时长 `(int)(userFixedPlayTime * 1000)`、局内重开分段耗时及代理取消标志 |
| 单位事件计数 | `+0x18` `charStats`<br>`+0x20` `enemyStats`<br>`+0x28` `skillTrigStats` | `ListCounterPool<*>` | 干员部署/阵亡/撤退计数、敌人击倒/坠崖/进门/遭遇计数（含 `isInvalidKilled`）及 `(charId, skillId)` 触发次数 |
| 战中快照汇总 | `+0x30`/`+0x68` `charAdvancedStats` → `charList`<br>`+0x38`/`+0x70` `enemyAdvancedStats` → `enemyList`<br>`+0x40`/`+0x78` `runeAdvancedStats` → `runeList`<br>`+0x48`/`+0x80` `rlBuffAdvancedStats` → `rlBuffList` | `ListDict` / `List` | 由 `_GenerateCharList`（`0x755010`）整合 `m_squad` 与干员伤害/元素伤/损伤爆发及快照；展开敌人静态与运行时快照、符文快照与肉鸽藏品快照 |
| 环境防伪与时间 | `+0x88` `beginTs` / `+0x90` `endTs`<br>`+0x98` `access` / `+0xA0` `hash`<br>`+0xA8` `packageName` | `long` / `string` | 战斗起止时间戳、登录令牌、应用签名（`NativeUtil.LoadApplicationSign`）与客户端包名 |
| 异常与扩展审计 | `+0xD0` `extraInfo`<br>`+0xD8` `extraBattleInfo`<br>`+0xE0` `clientAntiCheatLog`<br>`+0xE8`..`+0xF8` `idList` / `packedRuneDataList` / `sixStarRuneList` | `Dictionary` / `ListDict`<br>`List<string>` | SDK 附加信息、玩法扩展统计（关联 `extraBattleInfoStats` `+0x50` / `extraBattleInfoSubStats` `+0x58`）、由 `AddRange(antiCheatChecker.errorLog)` 写入的本地异常日志，以及由 `AchievePackedRuneDataList`（`0x74F0A0`）和 `AchieveSixStarRuneDataList`（`0x74F3B0`）收集的词条包 |

### 2.3 结算报文封包、`isCheat` 字段语义与插件钩子

结算请求统一继承自 `CommonFinishBattleRequest`，包含密文/编码载荷 `data`（`+0x10`）与外层摘要对象 `battleData`（`CommonFinishBattleRequest.BattleDataInRequest`，`+0x18`）。封包工作由 `UIBattleFinishServiceState.ParseCommonFinishBattleRequest<TRequest>`（`0x48B5E40`）转发至 `_ParseCommonFinishBattleRequest<T>`（`0x48B6AB0`，带 XLua 热更入口）完成：

1. **星级修正**：读取 `controller.battleRank`；若当前目标生命低于上限且 `battleRank == 3`，降为 `1`；若退出状态参数 `isGiveUp` 为真且 `battleRank >= 2`，同样降为 `1`。
2. **构造内部 `BattleData` 与写入 `isCheat`**：实例化 `CommonFinishBattleRequest.BattleData`（继承自 `BattleDataInternal`），依次写入：
   - `completeTime`（`+0x18`）← `BattleController.get_realPlayTime()`；
   - `stats`（`+0x20`）← `BattleLogger.AchieveStats(logger, controller)`；
   - `isCheat`（`BattleDataInternal.isCheat`，`+0x10`）← **`BattleUtil.EncryptFinishBattleSignature(inParams.battleId)`（`0xB6ECE0`）的返回值**。
   `EncryptFinishBattleSignature`（带 XLua 热更入口）在 `battleId` 非空时获取其 UTF-8 字节数组，对每个字节执行模 256 偏移 `+7` 后交由 `FormatUtil.BinaryToBase64` 转为 Base64 字符串返回。因此，原生封包路径下 `isCheat` 字段承载的是与 `battleId` 绑定的编码标识串，而非 `"0"` / `"1"` 布尔作弊标记。
3. **玩法插件钩子 `HookBattleData`**：若 `UIController.instance.plugin` 非空，调用虚方法 `UIController.Plugin.HookBattleData(BattleData)`（`0x1376C40`），允许具体活动或模式插件（如 `Act12SideUIPlugin` `0x142EC60`、`Act3funPlugin` `0x39E1B60`、`Act20SideUIPlugin` `0x3BDCD00`）在最终打包前对 `BattleData`（含 `isCheat`、`completeTime` 与 `stats`）进行自定义改写。
4. **装填 `CommonFinishBattleRequest`**：实例化 `CommonFinishBattleRequest.BattleDataInRequest`（`.ctor` `0x214C460`），仅将 `BattleData.completeTime` 与 `BattleData.isCheat` 拷贝至其 `+0x18` 与 `+0x10`（`BattleDataInRequest.stats` `+0x20` 保持未赋值），赋给 `request.battleData`；随后调用 `BattleUtil.ComposeBattleRoundFinishData(isGiveUp, battleRank, battleData)`（`0xB6E1E0`）生成编码字符串赋给 `request.data`。
5. **可选操作日志附加**：当 `BattleInOut.InParams.uploadBattleLog`（`+0x1A0`）为真且请求实现 `IFinishBattleWithLog`（包括 `CrisisV2BattleFinishRequest`、`RecalRuneBattleFinishRequest`、`RoguelikeFinishBattleRequest`、`RuneFinishBattleRequest`）时，调用 `_AchieveBattleLog()`（`0x135FB90`）生成压缩战报并写入 `battleLog`（`+0x20`）。

### 2.4 `ComposeBattleRoundFinishData` 10 键字典与战报压缩链路

`BattleUtil.ComposeBattleRoundFinishData`（`0xB6E1E0`，带 XLua 热更入口）在 `BattleController.instanceOrNull` 非空时构造包含 10 个固定键的字典，并交由 `Torappu.FormatUtil.FormatCommonLogTraceForInvestigation`（`0x1E41DA0`）编码为字符串写入 `CommonFinishBattleRequest.data`：

| 字典键 | 写入类型 | 数值来源 |
|---|---|---|
| `"battleId"` | `string` | `BattleInOut.instance.input.battleId` |
| `"interrupt"` | `int` | `controller.gameResult == 0 ? 1 : 0` |
| `"giveUp"` | `int` | `(int)isGiveUp` |
| `"percent"` | `int` | `(int)Math.Round(controller.completeProgress * 100.0f)`（银行家舍入） |
| `"completeState"` | `PlayerBattleRank` | 经修正后的 `battleRank` |
| `"killCnt"` | `int` | `controller.scheduler.killedEnemiesCnt` |
| `"validKillCnt"` | `int` | `controller.scheduler.validKilledEnemiesCnt` |
| `"stageId"` | `string` | `BattleInOut.instance.input.stageInfo.stageId` |
| `"battleData"` | `BattleData` | 包含 `isCheat`、`completeTime` 与完整 `BattleStats` 的结算数据对象 |
| `"platform"` | `int` | 常量 `2` |

当玩法需要附带操作回放日志（`IFinishBattleWithLog`）时，`UIBattleFinishServiceState._AchieveBattleLog()` 先通过 `BattleLogger.AchieveJournal`（`0x74EC00`）导出操作日志，经 `AutoBattleConvertUtil.CreateBattleLog`（`0x153B940`）封装为 `AutoBattleConvertUtil.BattleLog`（包含 `campaignOnlyVersion`、`timestamp`、`journal`、`battleMeta`），再由 `AutoBattleConvertUtil.CompressBattleLog`（`0x153B120`，带 XLua 热更入口）执行 `JsonConvert.SerializeObject` 序列化并调用 `AutoBattleConvertUtil.CompressString`（`0x153B2E0`）输出压缩字符串；解压与回放校验侧对应提供 `TryDecompressBattleLog`（`0x153C490`）与 `VerifyBattleLog`（`0x153CD70`）。通用对象的 Base64 压缩/解压则由 `BattleUtil.CompressToBase64`（`0x47499A0`）与 `DecompressBase64`（`0x4749F50`）承担。

### 2.5 `BattleLogCollector` 与 `ExtraBattleLogDB` 职责边界

- **`Torappu.BattleLogCollector`**：虽然命名包含日志采集语义，但该单例实现 `IRuneDataHolder`，**不参与 `isCheat`、`BattleStats` 或 `clientAntiCheatLog` 的采集**。其入口 `Collect(string levelId)`（`0x19C5D90`，带 XLua 热更入口）专用于收集危机合约 V2 环境词条：当 `levelId` 非空时清空 `m_crisisV2Runes`（`+0x10`），从 `CrisisV2SharedData.battleCommentRuneData` 提取对应关卡的 `List<RuneData>`，并额外追加一条 `key = "env_system_new"`、黑板含 `("key", "env_009_crisisV2")` 的环境词条。
- **`ExtraBattleLogDB`**：关卡自定义审计埋点由 `ExtraBattleLogData` 配置驱动，枚举 `ExtraLogType` 覆盖 `SELECTOR`、`DEATHDETAIL`、`PROJECTILEBORN`、`OUTPUT_DAMAGE_TOTAL`、`OUTOUT_ELEMENT_DAMAGE_TOTAL` 与 `OUTOUT_EP_BREAK_CNT` 六类指标，运行时结果统一汇总进 `BattleStats.extraBattleInfo`。

---

## 3. 开战响应验签与传输层边界

### 3.1 开战响应 `RSA-SHA256` 验签机制

`Torappu.BattleStartController` 定义了带签名开战接口 `IStartBattleReqWithSign`（`SetSeed(string)`）与 `IStartBattleRespWithSign`（`GetSign()`），并配备种子生成 `_GenStartBattleSeed`（`0x2892AC0`）、请求构造 `_ParseCommonStartBattleRequest<T>`（`0x4746D90`）及响应验签 `_ProcessStartBattleSigned<TResponse>`（`0x4746F80`，带 XLua 热更入口）。当前版本中常规开战协议类（如 `DefaultStartBattleRequest`、`CampaignStartBattleRequest`）未显式实现上述接口，但主控中仍保留完整的动态分支与验签逻辑，对实现 `IStartBattleRespWithSign` 的响应执行如下校验：

1. **空响应拦截**：`rawResp == null` 时直接调用 `_OnFailed` 中止进战。
2. **拼接待验签明文**：遍历编队缓存 `m_cache.param.squadLocal`，按干员实例 ID 在 `PlayerData.instance.data.troop.chars` 中查找对应 `PlayerCharacter`，计算当前携带技能总等级 `mainSkillLvl + curSkills[skillIndex].specializeLevel`，以 `&` 拼接每名干员的 `{charId}&{evolvePhase}&{level}&{skillLvl}` 元数据，末尾追加 `&` 与开战随机种子 `m_cache.seed`，转为 UTF-8 字节数组。
3. **公钥一致性自检**：静态混淆字段 `START_BATTLE_SIGN_KEY`（`ObscuredString`）解混淆后，必须与内置的 2048-bit RSA XML 公钥完全一致，方可传入 `RSACryptoServiceProvider.FromXmlString`；若不一致则传入 `null` 触发异常进入失败流程。
4. **签名验证与流转**：调用 `IStartBattleRespWithSign.GetSign()` 取得十六进制签名串，经 `FormatUtil.HexStringToBinary` 解码后执行 `RSACryptoServiceProvider.VerifyData(payload, SHA256.Create(), signBytes)`。验签通过则调用 `_ProcessStartBattleSucceed` 进入加载流程；验签失败或捕获异常时输出错误日志、调度失败回调并执行 `_OnFailed`。

### 3.2 传输层安全边界（`NetworkSecurity` 与 `Networker`）

在 PC 国服 `2.8.01` 托管层中，通用 HTTP 请求层不执行独立的 URL 改写或客户端请求签名，请求合法性主要依赖会话凭证与递增序号控制：

| 组件与方法 | 托管层行为 | 附加字段或路由边界 |
|---|---|---|
| `NetworkSecurity.SecureUrl` (`0x6B0C410`)<br>`NetworkSecurity.SecureHeader` (`0x527F60`) | `SecureUrl` 为纯透传空桩（原样输出 `rawUrl`、`errorCode = 0`、恒返 `true`）；`SecureHeader` 为空实现 | 不对 URL 或 HTTP 头施加额外托管层加密/签名变换（初始化入口 `Init` `0x6B0C400`） |
| `Networker._GenerateRequestHeader` (`0x6AEA780`) | 拷贝请求已有自定义头并写入基础业务协议头（带 XLua 热更入口） | 固定写入 `Content-Type: application/json`；登录态有效时附加 `uid` 与 `secret`；游戏服务请求按 `isRetry` 与 `m_lastSeqNumFailed` 维护并附加递增 `seqnum` |
| `ServiceCode.ANTI_DATA_SERVICES` (`0x2CC1F80` `.cctor`) | 静态维护需要纳入反作弊数据校验的业务接口路由集合 | 仅做路由标记与业务侧分发依据，不改变通用 Header 构造结构 |

---

## 4. 本地配置表与 Lua 脚本防篡改验签（`Torappu.DB` 与 `XLua`）

### 4.1 配置表转换器体系与解密算法

本地配置表（`Torappu.DB`）的序列化格式与加解密策略由 `DBOptions`（`defaultEncryptType` / `excelEncryptType`）统一配置，经 `ConverterFactory.Create(ConverterType)`（`0x3ED7D10`）实例化具体转换器：

| 转换器类型 | 继承关系与解码入口 | 解密 / 反序列化机制 | 验签支持 |
|---|---|---|---|
| `CrypticConverter_A` | `CrypticConverter`<br>`DecodeInternal` `0x3ED83B0` | 基于 `m_token` 的 AES-128-CBC（`RijndaelManaged`，PKCS7）：`m_token[0..16)` 为 `Key`，`m_token[16..32)` 为掩码并与载荷前 16 字节逐字节异或还原 `IV`，对其余字节 `payload[16..]` 解密 | 无独立签名头 |
| `CrypticConverter_B` | `CrypticConverter`<br>`DecodeInternal` `0x3ED8F20` | 基于 `FastRandom`（常量 `MOD = 2147483647`、`SEED_HASH_STR = "0.577215"`）的 4 字节大端滚动流解码：首 4 字节为 `seed`，次 4 字节 `w1` 经 `seed ^ w1 ^ random.Next(0, 0x7FFFFFFF)` 还原明文长度 `plainLen` 与初值 `prev`，后续每 4 字节按 `prev ^= cipherWord ^ random.Next(0, 0x7FFFFFFF)` 解码并按 `plainLen` 截断 | 无独立签名头 |
| `CrypticConverter_WithSign` | `CrypticConverter_A`<br>`DecodeInternal` `0x3EDA2E0` | 通过 `CodeOpt`（`NONE=0` / `CRYPTO=1` / `SIGN=2` / `ALL=3`）与虚方法 `EnableCodeOpts`（`0x8418B0`）组合控制验签与 AES 解密；`ReadContentBytes`（`0x3EDA4E0`）跳过前 128 字节签名头后进入父类解密 | 128B 头 `MD5-RSA` 验签 |
| `Bson_CrypticConverter_WithSign`<br>`FlatBufferSignedConverter` | `CrypticConverter_WithSign`<br>`0x474F1F0` / `0x3EDC370` | 复用父类 128B 验签与解密流程；前者转交 BSON 解析（同类另有纯验签 `BsonNetConverter_WithSign` `0x474EFC0`），后者覆写 `EnableCodeOpts`（`0x691CF0`），将明文流包装为 `FlatBuffers.ByteBuffer` 并调用 `FlatStoreUtil.UnpackDirectly` 解包 | 128B 头 `MD5-RSA` 验签 |

### 4.2 128 字节签名头 `MD5-RSA` 验签流程

`CrypticConverter_WithSign._CheckIfSignMatchOrThrow(Stream src)`（`0x3EDA700`）承担本地数据表防篡改验签：

1. **开关检查**：调用 `EnableCodeOpts()`，仅当返回值包含 `CodeOpt.SIGN`（`2`）时执行验签。
2. **读取签名头**：从流首读取固定长度 `SIGN_HEADER_LENGTH = 128` 字节（1024-bit RSA 签名头）；若实际读取不足 128 字节，抛出 `Torappu.SecurityException`。
3. **正文验签**：读取偏移 `128` 之后的全部负载字节 `src[128..]`，调用 `Torappu.CryptUtils.VerifySignMD5RSA(payloadBytes, signHeader128, m_signPubKey)`（`0x269C120`）执行 MD5-RSA 验签。
4. **异常处理**：验签失败时抛出 `Torappu.SecurityException("Invalid sign for encrypted gamedata.")`；校验过程中抛出的其他异常亦统一重新包装为 `Torappu.SecurityException`。

### 4.3 运行时配置表巡检（`DBResChecker`）与 Lua 脚本验签（`XLua.SignatureLoader`）

- **`DBResChecker` 运行时巡检**：初始化入口 `OnInit()`（`0x3F0CCF0`）触发 `_CheckAllDBs()`（`0x3F0CD70`，带 XLua 热更入口）。该函数首先检查远程开关 `RemoteConfig.instance.enableDBCheck`，仅在开启时遍历 `DBOptions.instance.tableAssets` 中所有非空 `AbstractTable`。对未设置 `requireConfig.bypass` 且 `table.Validate()` 返回 `false` 的配置表，调用 `_MarkDBInvalid(table)`（`0x3F0D020`），经 `AbstractTable._GenerateRuntimeResPath` 获取运行时资源路径并调用 `ResourceManager.MarkAssetInvalid` 将其标为无效资产；一旦存在任意失效表，随即调用 `UIPopupWindow.Alert(StringRes.ERROR_HAS_INVALID_DB, ...)` 弹窗告警。
- **`XLua.SignatureLoader` 脚本验签**：Lua 字节码加载器 `XLua.SignatureLoader`（`.ctor` `0x41CFF30`、`load_and_verify` `0x41D0050`）封装底层 `LuaEnv.CustomLoader userLoader`（`+0x10`）、`RSACryptoServiceProvider rsa`（`+0x18`）与 `SHA1 sha`（`+0x20`），在向 `LuaEnv` 交付脚本前校验字节码文件头部附加的 128 字节 `RSA-SHA1` 签名头，保障热更与扩展脚本完整性。

---

## 5. 特殊玩法独立校验（对决、联机与街机模式）

### 5.1 确定性战场状态哈希（`TakeSnapshotAsHashCode`）

面向帧同步一致性核验的特殊玩法，战斗主控提供 `BattleController.TakeSnapshotAsHashCode()`（`0x66A6F0`，带 XLua 热更入口），依托 `m_hashCodeBuilder`（`+0x140`，`Torappu.HashCodeBuilder`，浮点缩放常量 `FLOAT_MULTIPLIER = 10000`，内部提供 `_CombineHash` `0x1E4A110` 与 `_ComputeELFHash` `0x1E4A130`）按严格固定顺序累积整局状态的 `uint` 校验和，并在末尾调用 `_LogSnapshot(hash)` 记录：

1. **阵营全局状态**：连续三次遍历 `m_sortedActivePlayers`（`+0xB0`），依次写入各阵营 `GetLifePoint(side)`、`GetCost(side)` 与 `GetNumCharacterLimit(side)`。
2. **波次进度**：依次写入 `scheduler.finishedEnemiesCnt` 与 `scheduler.killedEnemiesCnt`。
3. **全单位状态展开**：遍历 `unitManager.allUnits`（`+0x2C0`），对每个非空 `Unit` 调用虚方法 `Unit.PopulateSnapshotToHashBuilder(HashCodeBuilder)`（`0xB47AA0`，带 XLua 热更入口；`Character` 与 `Enemy` 子类另设覆写扩展）。

基类 `Unit.PopulateSnapshotToHashBuilder` 按顺序向哈希构造器写入 **10 类确定性字段**：

1. `entity.id`（`string`）
2. `entity.hp`（`FP`）
3. `entity.maxHp`（`FP`）
4. `entity.atk`（`FP`）
5. `entity.def`（`FP`）
6. `entity.magicResistance`（`FP`）
7. `entity.attackSpeed`（`FP`）
8. `entity.buffContainer.buffCnt`（`int`）
9. `unit.GetModeRangeId(m_currentMode, RangeIdUsage.ATTACK_OR_COMBAT)`（`string`）
10. 遍历 `entity.epArray` 写入全部元素损伤 `FP` 值

### 5.2 敌方对决、联机协作与战报归档

| 玩法模式 | 校验和采集与上报协议 | 服务端分歧回执与异常处理 | 结算与日志归档 |
|---|---|---|---|
| 敌方对决<br>（`EnemyDuelGameMode`） | `NextFrame`（`0xCDFFF0`）推进帧并采集 `TakeSnapshotAsHashCode`，经 `EnemyDuelServiceBattleCheckSumRequest`（`seq` + `checkSum`，`Write` `0x216E2D0`）上报 | 服务端下发 `EnemyDuelCheckSumDn`（`ID = 226`，携带 `failSeq`，`OnRead` `0x216D880`），由 `EnemyDuelBattleServer._HandleCheckSumRev`（`0x216C5C0`）处理 | 回合结算由 `_SendRoundSettleRequest`（`0xCE3670`）发送 |
| 联机与协作<br>（`CooperateGameMode`<br>`MultiplayerGameMode`） | `NextFrame`（`0xC9F2B0` / `0xD1B960`）与 `GetHpForGameCheck`（`0xC9D230`）配合 `MultiplayerRealMode._ReportSnapshot`（`0x2DC2220`，封装 `GameCheckParam{seq, hash, hp}`）发送 `BattleProtocol.GameCheck`（`ID = 115`，`OnWrite` `0x2DBB180`） | 回执 `BattleProtocol.GameCheckRet`（`ID = 116`，含 `failSeq`）由 `BattleServer._HandleCheckRet`（`0x2DB8AA0`）处理；事件派发钩子 `CooperateUIPlugin.CheatHandle`（`0x1430580`，带 XLua 热更入口）将参数直接转发至 `_HandleMultiplayerBattleStatusChanged`（`0x1432810`）统一响应 | 终局经 `BattleProtocol.GameSettle`（`ID = 107`，含 `checkSum`、`hp`、`killCnt`、`resultInfo`、`battleStats`，`OnWrite` `0x2DBBA40`）提交 |
| 联机战报归档<br>（`MultiplayerBattleLogMgr`） | 经 `StartNewBattle`（`0x2DBD540`）、`UpdateCurrentLogPath`（`0x2DBD650`）维护当前日志项 `m_cur` | 当需要上报留存时由 `SetCurrentLogNeedToUpload`（`0x2DBD310`）加入 `m_waitForUpload` 队列（记录 `activityID`、`remotePath`、`localPath`、`toPrivate`） | 由 `CheckNeedUpload`（`0x2DBD0F0`）调度 `MultiplayerLogUploader` 经 `_CompressContent`（`0x2DBE950`）压缩，通过 `_SendToServer`（`0x2DBED00`）或 `_PostToPrivateServer`（`0x2DBEA80`）上传后调用 `SetLogUploaded`（`0x2DBD420`）标记完成 |

### 5.3 街机模式（`GameCityGameMode`）独立记分与防线统计

`GameModeFactory.GameCityGameMode` 在通用检查器之外维护了多组独立计分与防线追踪字典：

- `m_antiCheatScore`（`Dictionary<string, int>`，`+0xC8`）：模式独立的防作弊校验分值字典；
- `m_enemyTriggerLineCount`（`Dictionary<uint, int>`，`+0xD0`）：按实体运行时唯一 ID 记录敌人触发防线的次数；
- `m_enemyScoreCount`（`Dictionary<string, int>`，`+0xD8`）与 `m_enemyTotalScore`（`Dictionary<string, int>`，`+0xE0`）：按敌人 ID 分别记录得分触发次数与累计得分。

当得分入口 `AddScore(FP value, Entity target)`（`0xCF80D0`）调用 `_TrackEnemyScoreTriggerIfNeeded(FP value, Entity target)`（`0xCFC4F0`，带 XLua 热更入口）时：

1. 若 `target` 非空且静态白名单 `ARCBANK_SCORE_SOURCE_IDS` 包含 `target.id`，则递增 `m_enemyScoreCount[target.id]` 并将 `value.AsInt()` 累加至 `m_enemyTotalScore[target.id]`；
2. 若当前子模式为 `ActArcadeData.SubModeType.LINE`（`2`），按 `target.instanceUid` 递增 `m_enemyTriggerLineCount[target.instanceUid]`；
3. 该追踪函数不读写 `m_antiCheatScore`。

战斗结束调用 `FinishGame`（`0xCF8DB0`）时，玩法分别通过 `_LogEnemyScoreBattleInfo`（`0xCFC000`）、`_LogArcbankBattleInfo`（`0xCFBDC0`）与 `_LogLinePassMaxBattleInfo`（`0xCFC0C0`）将上述统计写入 `BattleLogger`，经 `BattleStats.extraBattleInfo` 与 `ArcadeBattleFinishConfig.OnParseRequest`（`0x30C2330`）随结算报文提交服务端复核。

---

## 6. 关键客户端函数与符号索引

| 类与方法 | RVA | 核心职责 |
|---|---|---|
| `ClientAntiCheatChecker.Init` / `OnFixedUpdate` / `Clear` | `0x68F8E0` / `0x68FA80` / `0x68F770` | 初始化混淆基准值、阶段 3 推进随机周期抽检与退战重置 |
| `ClientAntiCheatChecker._DoCheck` / `_ResetTimer` | `0x690920` / `0x690D90` | 串行执行敌人移速与干员攻速校验，并按区间重设随机计时器 |
| `ClientAntiCheatChecker._CheckEnemyMoveSpeed` / `_CheckCostIncreaseTime` / `_CheckCharacterAttackTime` | `0x6905A0` / `0x690220` / `0x68FD10` | 分别校验敌人移速、自然回费周期下界（当前未调度）与干员攻击间隔 |
| `ClientAntiCheatChecker.get_errorLog` / `BattleController.get_antiCheatChecker` | `0x6911B0` / `0x677EE0` | 获取本地异常日志字典与局内检查器实例 |
| `ActDetectorBase.OnCheatingDetected` / `ObscuredCheatingDetector.get_ExistsAndIsRunning` | `0x6961B10` / `0x6962D30` | `Obscured*` 内部保留的篡改检测回调与运行态查询钩子 |
| `ObscuredCheatingDetector` / `SpeedHackDetector` / `InjectionDetector` / `TimeCheatingDetector` / `WallHackDetector` `StartDetection` | `0x6962B00` / `0x6980AA0` / `0x6962340` / `0x69828E0` / `0x699F570` | 5 类 ACTk 检测器启动入口（托管层无直接调用） |
| `BlackboardSnapshot.CreateFrom` | `0xF71A80` | 生成黑板浮点扁平混淆快照 |
| `CharacterSnapshot.TryCreateFrom` / `ToList` | `0xF72F70` / `0xF72BD0` | 干员混淆属性与能力快照构造及序列化 |
| `EnemySnapshot.TryCreateFrom` / `ToList` | `0xF77B40` / `0xF77840` | 敌人静态混淆快照构造及序列化 |
| `EnemyRuntimeSnapshot.TryCreateFrom` / `ToList` | `0xF77180` / `0xF76E40` | 敌人运行时混淆快照构造及序列化 |
| `RuneSnapShot.TryCreateFrom` / `ToList` | `0xF841A0` / `0xF84080` | 符文混淆快照构造及序列化 |
| `RelicSnapshot.TryCreateFrom` / `ToList` | `0xF83F70` / `0xF83E90` | 集成战略藏品混淆快照构造及序列化 |
| `BattleLogger.LogCharacterSnapshot` / `LogEnemySnapshot` / `LogEnemyRuntimeSnapshot` | `0x74F8F0` / `0x750180` / `0x74FD50` | 干员与敌人静态/运行时快照采样入口 |
| `BattleController._PostProcessCharacters` | `0x6740C0` | 战斗结束时仅对 `unitManager.allUnits` 中 `Character.alive == true` 的在场干员执行 `LogSnapshotIfNot` 兜底补采 |
| `BattleLogger.LogRuneSnapshot` / `LogRoguelikeRelicSnapshot` | `0x752350` / `0x752060` | 符文与肉鸽藏品快照采样入口 |
| `BattleLogger.AchieveStats` / `AchieveJournal` | `0x74F6F0` / `0x74EC00` | 导出战后统计对象与操作回放日志 |
| `BattleLogger.AchievePackedRuneDataList` / `AchieveSixStarRuneDataList` | `0x74F0A0` / `0x74F3B0` | 收集打包词条与六星/特殊词条列表 |
| `BattleLogger.BattleStats.TakeSnapShot` / `_GenerateCharList` | `0x7541F0` / `0x755010` | 汇总全量战报、六类快照、环境签名与 `clientAntiCheatLog` |
| `UIBattleFinishServiceState.ParseCommonFinishBattleRequest` / `_ParseCommonFinishBattleRequest` / `_AchieveBattleLog` | `0x48B5E40` / `0x48B6AB0` / `0x135FB90` | 结算请求封包、`isCheat` 写入、`HookBattleData` 调用与日志附装 |
| `UIController.Plugin.HookBattleData` / `BattleDataInRequest..ctor` | `0x1376C40` / `0x214C460` | 玩法插件结算数据覆写虚入口与请求摘要对象构造 |
| `Act12SideUIPlugin` / `Act3funPlugin` / `Act20SideUIPlugin` `HookBattleData` | `0x142EC60` / `0x39E1B60` / `0x3BDCD00` | 典型活动玩法插件对 `BattleData` 的结算前覆写实现 |
| `BattleUtil.EncryptFinishBattleSignature` / `ComposeBattleRoundFinishData` | `0xB6ECE0` / `0xB6E1E0` | `battleId` 字节偏移 Base64 编码与 10 键结算字典组装 |
| `FormatUtil.FormatCommonLogTraceForInvestigation` | `0x1E41DA0` | 将 10 键结算字典编码为 `CommonFinishBattleRequest.data` 字符串 |
| `AutoBattleConvertUtil.CreateBattleLog` / `CompressBattleLog` / `CompressString` | `0x153B940` / `0x153B120` / `0x153B2E0` | 战报结构体封装、JSON 序列化与字符串压缩 |
| `AutoBattleConvertUtil.TryDecompressBattleLog` / `VerifyBattleLog` | `0x153C490` / `0x153CD70` | 战报解压与回放日志一致性校验 |
| `BattleUtil.CompressToBase64` / `DecompressBase64` | `0x47499A0` / `0x4749F50` | 通用对象 Base64 压缩与解压工具 |
| `BattleLogCollector.Collect` | `0x19C5D90` | 收集危机合约 V2（`env_009_crisisV2`）环境符文词条 |
| `BattleStartController._GenStartBattleSeed` / `_ParseCommonStartBattleRequest` / `_ProcessStartBattleSigned` | `0x2892AC0` / `0x4746D90` / `0x4746F80` | 开战随机种子生成、请求组装与 `RSA-SHA256` 响应验签 |
| `NetworkSecurity.Init` / `SecureUrl` / `SecureHeader` | `0x6B0C400` / `0x6B0C410` / `0x527F60` | 传输层安全初始化、透传 URL 桩与空 Header 桩 |
| `Networker._GenerateRequestHeader` / `ServiceCode..cctor` | `0x6AEA780` / `0x2CC1F80` | 构造 `uid`/`secret`/`seqnum` 请求头与初始化 `ANTI_DATA_SERVICES` |
| `ConverterFactory.Create` / `CryptUtils.VerifySignMD5RSA` | `0x3ED7D10` / `0x269C120` | 配置表转换器工厂与底层 MD5-RSA 验签 |
| `CrypticConverter_A.DecodeInternal` / `CrypticConverter_B.DecodeInternal` | `0x3ED83B0` / `0x3ED8F20` | 配置表 AES-128-CBC 解密与 `FastRandom` 滚动异或流解码 |
| `CrypticConverter_WithSign.EnableCodeOpts` / `DecodeInternal` / `_CheckIfSignMatchOrThrow` / `ReadContentBytes` | `0x8418B0` / `0x3EDA2E0` / `0x3EDA700` / `0x3EDA4E0` | 验签解密开关、128 字节签名头 MD5-RSA 校验与跳过签名头解密 |
| `Bson_CrypticConverter_WithSign.DeserializeInternal` / `BsonNetConverter_WithSign.DeserializeInternal` | `0x474F1F0` / `0x474EFC0` | 带 128 字节签名头的 BSON 配置表反序列化 |
| `FlatBufferSignedConverter.EnableCodeOpts` / `_DeserializeInternal` | `0x691CF0` / `0x3EDC370` | FlatBuffers 验签配置开关与根表直接解包 |
| `DBResChecker.OnInit` / `_CheckAllDBs` / `_MarkDBInvalid` | `0x3F0CCF0` / `0x3F0CD70` / `0x3F0D020` | 远程开关驱动的配置表完整性巡检、资产失效标记与告警弹窗 |
| `XLua.SignatureLoader..ctor` / `load_and_verify` | `0x41CFF30` / `0x41D0050` | Lua 字节码 128 字节 `RSA-SHA1` 签名头验签加载器 |
| `BattleController.TakeSnapshotAsHashCode` / `Unit.PopulateSnapshotToHashBuilder` | `0x66A6F0` / `0xB47AA0` | 确定性战场状态哈希汇总与单单位 10 类字段写入 |
| `HashCodeBuilder._CombineHash` / `_ComputeELFHash` | `0x1E4A110` / `0x1E4A130` | 状态哈希混合运算与字符串 ELF 哈希 |
| `EnemyDuelGameMode.NextFrame` / `_SendRoundSettleRequest` | `0xCDFFF0` / `0xCE3670` | 敌方对决帧推进快照上报与回合结算 |
| `EnemyDuelServiceBattleCheckSumRequest.Write` / `EnemyDuelCheckSumDn.OnRead` / `EnemyDuelBattleServer._HandleCheckSumRev` | `0x216E2D0` / `0x216D880` / `0x216C5C0` | 对决帧校验和报文写入、回执解码与服务端分歧处理 |
| `CooperateGameMode.NextFrame` / `GetHpForGameCheck` / `MultiplayerGameMode.NextFrame` | `0xC9F2B0` / `0xC9D230` / `0xD1B960` | 联机/协作帧推进与校验用目标生命读取 |
| `MultiplayerRealMode._ReportSnapshot` / `BattleServer._HandleCheckRet` | `0x2DC2220` / `0x2DB8AA0` | 联机帧哈希与 HP 上报及校验回执处理 |
| `BattleProtocol.GameCheck.OnWrite` / `BattleProtocol.GameSettle.OnWrite` | `0x2DBB180` / `0x2DBBA40` | 联机帧检查报文与终局结算报文序列化 |
| `CooperateUIPlugin.CheatHandle` / `_HandleMultiplayerBattleStatusChanged` | `0x1430580` / `0x1432810` | 联机作弊/异常回调入口与状态变更转发处理 |
| `MultiplayerBattleLogMgr.StartNewBattle` / `UpdateCurrentLogPath` / `SetCurrentLogNeedToUpload` / `CheckNeedUpload` / `SetLogUploaded` | `0x2DBD540` / `0x2DBD650` / `0x2DBD310` / `0x2DBD0F0` / `0x2DBD420` | 联机战报会话初始化、路径更新、上传队列维护与完成状态标记 |
| `MultiplayerLogUploader._CompressContent` / `_SendToServer` / `_PostToPrivateServer` | `0x2DBE950` / `0x2DBED00` / `0x2DBEA80` | 联机战报流压缩与公有/私有服务端上传 |
| `GameCityGameMode.AddScore` / `_TrackEnemyScoreTriggerIfNeeded` / `FinishGame` | `0xCF80D0` / `0xCFC4F0` / `0xCF8DB0` | 街机模式加分、来源计数/防线追踪与结算汇总 |
| `GameCityGameMode._LogEnemyScoreBattleInfo` / `_LogArcbankBattleInfo` / `_LogLinePassMaxBattleInfo` | `0xCFC000` / `0xCFBDC0` / `0xCFC0C0` | 将街机得分与防线审计数据写入 `BattleLogger` |
| `ArcadeBattleFinishConfig.OnParseRequest` | `0x30C2330` | 街机模式结算请求装配入口 |
