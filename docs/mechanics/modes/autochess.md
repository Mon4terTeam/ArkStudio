# 卫戍协议（自走棋模式）

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[特殊玩法模式总览](./README.md) · [帧循环与步进](../engine/frame-loop.md) · [战斗加载管线](../engine/battle-loading.md) · [波次与敌方生成](../stage/waves-and-enemies.md) · [全局 Buff、环境系统与符文](../stage/global-buff-and-runes.md) · [地图与寻路](../map/map-and-pathfinding.md) · [ActionNode 节点目录](../status/action-nodes-catalog.md)

卫戍协议（模式标识 `GameModeType.AUTOCHESS = 15`，业务类型 `BusinessType.AUTOCHESS = 17`）在《明日方舟》核心战斗引擎之上构建了一套「服务端主导经济与局势、客户端执行实时战斗仿真、关键节点双向同步」的混合架构。该模式由 `GameModeFactory.AutoChessGameMode` 接管战斗主循环、建造校验、倍速与实体销毁事件，由 `AutoChessMultiSceneHolder` 在单场战斗内并发承载三套独立子场景（个人战 / 协防战 / Boss 协同战），并通过 `AutoChessGameManager`、`AutoChessDataCenter` 与 `AutoChessDataBridge` 驱动从备战布阵、自动部署施法、盟约叠层到多人 Boss 帧步进的完整闭环。

![卫戍协议（AutoChess）架构与客户端 / 服务端权威边界](../diagrams/modes-autochess.svg)

---

## 1. 客户端仿真与服务端权威总边界

与单机主线关卡不同，卫戍协议联机对局中的经济、合成、阶段推进与玩家生命值结算均以服务端为唯一权威；客户端负责实时推演战斗过程、执行自动部署与自动施法、计算符文与盟约增量，并将关键战果异步上报或按帧步进汇聚。

| 子系统域 | 权威归属 | 核心类与通信协议 | 职责与同步边界 |
| :--- | :--- | :--- | :--- |
| **回合切态与倒计时** | **服务端权威** | `ID 300 AllStateSyncDn`、`ID 302 ChangeStatusDn`、`ID 310 PlayerStatusDn`、`ID 307 PreparationReadyUp` | 服务端统一维护当前回合、`AutoChessGameStateType`、阶段强切时间戳 `forceEndTime` 及各玩家准备态，客户端按推送切态。 |
| **商店刷新 / 升本 / 冻店 / 买棋** | **服务端权威** | `ID 315` / `317` / `319` / `321` 上行 → `ID 354 Resp`、`ID 306 PreparationStatusDn` | 牌库抽取概率、金币扣减、刷新/升级费用、冻结标志及槽位库存变更全部由服务端计算并下发新商店状态。 |
| **三连金卡合成** | **服务端权威**（客户端仅播表现） | `CharChess`、`AutoChessEffectManager` | 联机模式下客户端不自行判定三连合成；服务端在买棋或效果触发后直接下发进阶后的金卡 `CharChess`，客户端比对差量后播放飞星合成特效。 |
| **准备期摆阵 / 装备 / 法术 / 出售** | **客户端预演 + 服务端权威校验** | `AutoChessPlayerOpManager`、`ID 327/328`、`ID 323`、`ID 325`、`ID 351`、`ID 331/333/376` | 客户端先执行合法性校验与本地棋盘预览，再提交站位、装备挂载、法术施放或出售请求，由服务端确认并下发权威 `boardStatus` 或 `PreparationStatus`。 |
| **波次随机换怪** | **服务端下发种子 + 客户端确定性演算** | `SceneGameData.stageSeed`、`RandomEnemyGenerater`、`ID 303 LoadingReadyUp` | 服务端开局下发 `stageSeed` 与 `enemyTypes`；客户端本地按种子替换波次中的模板怪，并在加载就绪时经 `ID 303` 上报 `roundEnemies`。 |
| **自动部署与自动施法** | **客户端本地实时仿真** | `AutoChessBattleTrigger`、`IAutoChessSkillTrigger` | 战斗期的 `0.2s` 周期自动下人、预置展开与 15 类自动开技/关技判定完全在客户端战斗引擎内本地执行，无即时上行协议。 |
| **羁绊 / 装备 / 培养符文装配** | **客户端本地实时仿真** | `AutoChessBattleRuneManager`、`AdvancedRuneHolder` | 客户端依据当前棋盘棋子、激活羁绊、穿戴装备与培养数据，按固定注入顺序写入本地符文与地图数据。 |
| **战中手牌轮换** | **客户端本地实时仿真** | `AutoChessBattleEntityManager._TrySwitchWithHand` | 场上棋子与手牌棋子轮换、棋盘虚影重建及后置 Buff 施加均在客户端运行时列表内直接完成。 |
| **驻扎盟约叠层** | **客户端触发演算 + 服务端记账持久化** | `AutoChessGarrisonManager` → `ID 339 SelfBattleAddBondUp` | 客户端执行条件断言、叠层算式、单战上限钳制与临时/永久层转换，计算完成后携带 `reqSeq` 上报服务端记账。 |
| **战斗漏怪与血量扣减** | **客户端拦截上报 + 服务端裁决血量** | `AutoChessGameManager.OnEnemyReachExit`、`ID 335/337/311`、`ID 367/369/313`、`ID 371` | 客户端旁路引擎默认扣血逻辑，仅上报击杀、漏怪与棋子残余状态；玩家 HP 扣减、连胜判定及协防战漏怪池生成均由服务端裁决。 |
| **Boss 协同锁步与血量校准** | **客户端本地步进 + 服务端帧包汇聚** | `AutoChessStepModeManager`、`ID 341 ActionUp`、`ID 348 StepDn`、`ID 343/344 History` | 各客户端以步进帧推演本地战斗，经 `ID 341` 上报扣血/漏怪/击杀动作；服务端汇总后通过 `ID 348` 下发跨端动作，客户端同步修正 Boss 血量与伤害榜。 |
| **战斗超时制裁** | **服务端时间基准 + 客户端本地触发** | `AutoChessTimeOutGlobalBuff` | 客户端以服务端下发的阶段截止时间或常规结束时间为基准，超时后在本地为全场单位统一挂接惩罚 Buff 并播放警报与镜头特效。 |

> **数据边界与本地训练场特例说明**：
> - 商店各等级抽取概率、棋子图鉴属性、羁绊激活人数阈值、Boss 基础血量表与模式系数（对应反序列化结构 `ActAutoChessData` / `AutoChessData`）属于服务端权威配置，客户端本地数值归档中不包含 `activity_table.json`；客户端本地可检视的资产仅包含全局通用 Buff（`buff_table.json`）、系统杂项特效配置（`battle_misc_table.json`）、部分装备技能定义（`skill_table.json`）及 400 余条 `autochess`/`acarm` 战斗模板 Buff（`buff_template_data`）。
> - 单人训练场（`isTrainingMode == true`）使用 `AutoChessDataBridgeLocalPlayer` 替代联机通信桥 `AutoChessDataBridgeMultiPlayer`，在客户端本地模拟商店刷新、发牌、三连、Boss 漏怪及伪盟约记账，仅作单机体验参照，不改变联机模式的服务端权威归属。

---

## 2. 模式接管、三子场景与常规战斗差异

本节所述**模式钩子接管、多子场景与随机隔离、建造校验、退场转虚影**均属于**客户端本地战斗引擎控制**；**准备期布阵操作**属于**客户端本地预演 + 服务端权威确认**；**敌方进点漏怪**属于**客户端拦截上报 + 服务端裁决扣血**。

### 2.1 `AutoChessGameMode` 对常规战斗模式的覆写

`GameModeFactory.AutoChessGameMode` 继承自 `DefaultGameMode`，在初始化、主循环、交互与波次层面大幅改写了常规战斗行为（详见 [帧循环与步进](../engine/frame-loop.md) 与 [战斗加载管线](../engine/battle-loading.md)）：

| 机制维度 | 常规核心战斗（`DefaultGameMode`） | 卫戍协议（`AutoChessGameMode`） | 实现入口 |
| :--- | :--- | :--- | :--- |
| **波次调度** | 开启默认单一 `Scheduler` 按序刷怪 | 关闭 `doDefaultSchedule`，改由 `AutoChessSchedulerManager` 按玩家索引与子场景按需调度 | `AutoChessSchedulerManager` |
| **地图与视角** | 单图单 `MapLayer`，全图共享随机流 | 开启 `isLargeMap` 与 `isMultiLayerMap`，并发挂载 3 套子场景并隔离各层随机数 | `AutoChessMultiSceneHolder`、`AutoChessRandomWrapper` |
| **慢动作与手动开技** | 支持拖拽子弹时间，支持战斗中手点技能 | 禁用 `isSupportSlowMotion`，`IsSkillClickable()` 返回禁用以屏蔽战斗期手动开技，转由自动触发引擎接管 | `AutoChessGameMode`、`AutoChessBattleTrigger` |
| **倍速控制** | 玩家自由切换 1x / 2x | `HookSpeedLevel` 忽略原始倍速入参，直接转发至 `AutoChessGameManager.get_hookSpeedLevel` 强制锁定 | `get_hookSpeedLevel` |
| **帧循环驱动** | 固定走 `BattleController` 默认帧更新 | 开启 `allowManualTick`，由 `AutoChessGameManager.OnTick` 分流常规帧与 Boss 步进帧 | `AutoChessGameManager.OnTick` |

**倍速锁定规则（`AutoChessGameManager.get_hookSpeedLevel`）**：
1. 若当前处于多人 Boss 战锁步模式（`inStepMode == true`），强制返回 **`1`**（`SpeedLevel.NORMAL`，即 1 倍速），保证步进帧推进节拍稳定；
2. 非步进模式下，读取 `gameStatus.inBattleMainState`：进入战斗主阶段时强制返回 **`2`**（`AutoChessBattleConst.SPEED_LEVEL_IN_BATTLE = 2`，即锁定 2 倍速），处于备战/结算等非战斗主阶段时返回 **`1`**。

### 2.2 三子场景并发架构与 61 桶随机隔离

单场卫戍协议对局通过 `AutoChessMultiSceneHolder` 并发加载三套独立地图子场景，并由 `AutoChessMapAreaManager` 划分为 41 种 `MapAreaType` 矩形功能区（涵盖敌方预览区 `ENEMY_PREVIEW_*`、干员手牌区 `CHAR_HAND_*`、装备手牌区 `EQUIP_HAND_*` 及三类战场区）：

| 场景类型（`AutoChessSceneType`） | 子场景地图后缀 | 承载阶段与核心职责 |
| :--- | :--- | :--- |
| **`SELF`（`0`）** | `_sub_01` | 个人备战与个人防守战场地，承载单名玩家的常规波次防守与棋盘摆阵。 |
| **`HELP`（`1`）** | `_sub_02` | 协防战场地，用于拦截同局玩家在个人战中漏掉并经服务端汇总下发的逃逸敌方。 |
| **`BOSS`（`2`）** | `_sub_03` | Boss 协同战场地，支持双人分区站位（`BOSS_PLAYER_GROUP_1/2`）与 `AutoChessAdvancedSelector` 按左右分区过滤索敌。 |

由于多图层内可能同时存在多名玩家的本地仿真，卫戍协议用 `AutoChessRandomWrapper`（实现 `IBattleRandom`）替代默认全局随机流：内部以常量 `HASH_BUCKET_COUNT = 61` 为桶数，结合 `RandomType` 与目标单位所在的 `MapLayer` 计算哈希偏移（`m_hashOffset`），将不同图层、不同子场景的随机数消费彼此隔离，避免观战或多场地并行演算引起随机序列互相污染。

### 2.3 建造校验、退场虚影拦截与进点漏怪分流

1. **分阶段建造校验（`CheckBuildable`）**：
   - 若目标地块 `tile == null` 或 `tile.isHidden == true`，直接拒绝；否则按 `gameStatus` 分流至准备期或战斗期校验，两者均通过后再回退 `DefaultGameMode.CheckBuildable`：
   - **准备期（`_CheckBuildableInPrepare`）**：先执行标准 `BuildCondition.CanBuildOrOverlap`。若未通过，开启**装备棋子特判放行通道**——读取当前拖拽虚影 `draggingDummy` 的 `chessId`，当且仅当其棋子类型为 `AutoChessItemType.EQUIP (1)` 时，若目标格位于装备手牌区（`equipHandGrids`），或棋盘实例字典 `chessMapInfo.chessInstMap` 在目标格编码位置已存在棋子实例，则放行（允许装备拖回装备手牌区或叠放穿戴到已有干员格上）。
   - **战斗期（`_CheckBuildableInBattle`）**：
     - 若处于战前预生成阶段且非手动生成（`battleEntityManager.inBattlePrespawn && !spawnManually`），或目标格不在战场区（`!IsBattleField(gridPos)`），直接拒绝；
     - 查询 `dummyManager.GetCharacter(tile)`：若目标格已有干员占位，仅当目标干员的 `data.uniqueId` 与待部署 `sourceData.uniqueId` 完全一致时才继续交由 `BuildCondition.CanBuildOrOverlap` 判定，否则直接拒绝，防止战斗期不同干员覆写已有站位。
2. **退场虚影拦截（`DestroyEntity` → `OnDestroyEntity`）**：
   - `AutoChessGameMode.DestroyEntity` 首先调用 `AutoChessGameManager.OnDestroyEntity(entity, reason)`。
   - 当且仅当 `gameStatus.inBattleState == true` **且** `gameStatus.inEndSubState == false`（战斗进行中且未进入结束子态）时，转交 `battleEntityManager.DestroyEntityToDummy(entity, reason)` 尝试将退场单位转为棋盘上的半透明灰色虚影（`DEAD_ENTITY_COLOR = 0.5`）。
   - 仅当 `OnDestroyEntity` 返回 `false`（非战斗中、已进入收尾阶段或实体不符合虚影条件）时，才回退 `DefaultGameMode.DestroyEntity` 执行引擎常规销毁。
3. **三场景进点漏怪分流（`OnEnemyReachExit`）**：
   - `AutoChessGameMode.OnEnemyReachExit` 直接转发至 `AutoChessGameManager.OnEnemyReachExit(enemy)`，**完全旁路**常规战斗扣除 `LifePoint` 的基类逻辑。
   - 入口先检查 `gameStatus.inBattleState` 与 `enemy != null`，并对召唤类敌方做无害过滤：若 `enemy.options.isSummon == true`，且满足 `enemy.options.unharmful == true` 或 `enemy.lifePointReduce <= 0`，则直接忽略不计漏怪。
   - 随后按当前战斗阶段分流：
     - **个人战（`inSelfBattleState`）**：交由 `battleStatus.OnSelfBattleEnemyReachExit(enemy)` 记录漏怪并经 `ID 337 SelfBattleEnemyEscapeUp` 上报服务端；
     - **协防战（`inHelpBattleState`）**：交由 `battleStatus.OnHelpBattleEnemyReachExit(enemy)` 记录漏怪并经 `ID 369 HelpBattleEnemyEscapeUp` 上报服务端；
     - **Boss 战（`inBossBattleState`）**：联机步进模式（`inStepMode == true`）下转交 `stepModeManager.OnEnemyReachExit(enemy)` 生成 `ENEMY_ESCAPED` / `SUMMONED_ENEMY_ESCAPED` 步动作经 `ID 341` 上报；非步进且为本地训练场（`isTrainingMode == true`）时转交 `AutoChessDataBridgeLocalPlayer.OnBossBattleEnemyReachExit(enemy)` 本地结算。

### 2.4 准备期本地预演与操作上报

准备期的棋盘编辑遵循固定资源上限常量（`AutoChessBattleConst`）：战场人口硬上限 `MAX_BATTLE_DEPLOY_CNT = 10`（实际受玩家当前 `maxDeploymentCnt` 约束）、干员手牌区上限 `MAX_HAND_CHAR_CNT = 10`、装备手牌区上限 `MAX_HAND_EQUIP_CNT = 5`、单干员常规装备槽 `NORMAL_EQUIP_SLOT_NUM = 2`（经效果可扩展至上限 `MAX_EQUIP_SLOT_NUM = 6`）。

玩家在准备期完成拖拽后，`AutoChessPlayerOpManager.DoOperation()` 按以下顺序执行本地预演与服务端同步：
1. 调用 `_ApplyOperation()` 执行本地约束校验并应用棋盘变更；若校验失败，清除激活态 `m_actived = false` 并直接中止，不发送任何网络包；
2. 校验成功后标记 `chessMapInfo.MarkDirty()` 刷新本地视图，并按操作快照 `m_snapshot.operationType` 向 `AutoChessGameManager` 分发上行请求：
   - **`MOVE_ONLY (0)` / `WITHDRAW (1)`**：调用 `ReqMoveChess()`，经 `ID 327 ChangePositionUp` 上报 `deployCount` 与 `unitPositionInfo`，等待服务端 `ID 328` 权威确认；
   - **`EQUIP_ITEM (2)`**：调用 `ReqEquipItem(startInstId, endInstId, -1)`（默认不指定替换槽位），经 `ID 323 UseEquipUp` 上报服务端结算；
   - **`REPLACE_EQUIP (3)`**：调用 `ReqReplaceEquip(startInstId, endInstId)` 触发装备替换确认流程；
   - **`USE_MAGIC (4)`**：调用 `ReqUseMagic(startInstId)`，经 `ID 351 UseMagicUp` 上报服务端生效；
3. **出售 / 销毁独立路径**：棋子出售与销毁不走 `DoOperation()`，而是经由独立入口 `AutoChessPlayerOpManager.CanSellOrDestroy` / `DoSellOrDestroy` 调用 `ReqSellOrDestroy`，发送 `ID 325 DestroyChessUp` 由服务端权威返还金币并同步状态。

---

## 3. 自动部署与 15 类自动施法引擎

本节所述全部逻辑由 `AutoChessBattleTrigger` 在**客户端本地实时仿真**执行，不触发开技或部署类网络同步协议。

### 3.1 `0.2s` 轮询主循环与部署/开技优先级

战斗阶段启动后，`AutoChessBattleTrigger.StartBattle(playerIndex)` 为对应玩家开启 `_AutoTrigger` 协程。其状态机主循环按固定时间步 `AUTO_TRIGGER_INTERVAL = 0.2` 秒（调用 `AsyncUtil.WaitForFixedSeconds`）周期轮询：

1. **启动守卫**：协程初始化时检查 `m_deck != null`，若牌库为空则直接退出，否则先等待一个 `0.2s` 间隔进入循环态；
2. **第一阶段：自动部署（独立异常捕获块）**：
   - 先调用 `_TryDeployAvailableChessInst()`，遍历玩家待部署棋子实例列表 `m_chessInsts`，将满足部署条件与格位条件的棋子自动下场；
   - 再调用 `_TryDeployAvailablePredefines()`，部署 `m_predefinedCharacters` 中的预置单位；
3. **第二阶段：自动施法（独立异常捕获块）**：
   - 调用 `_TryTriggerAvailableSkills()`，扫描当前场上受管干员并逐一判定技能触发或关闭条件；
   - 两个阶段各自包有独立的 `try/catch`，单个干员在部署阶段抛错不会阻断当轮自动施法判定；
4. **技能触发阻塞窗口（`BLOCK_SKILL_TICK = 10`）**：`AutoChessBattleTrigger` 为每个单位 UID 维护 `m_blockSkillTicker` 计数字典，用于在刚部署或状态切换后提供 10 个轮询节拍（对应约 2.0 秒）的技能触发阻塞窗口。

### 3.2 15 类 `AutoChessSkillTriggerType` 判定与特化触发器

`_TryTriggerSkill(Character character, AutoChessSkillTriggerType type, bool defaultCheckPassed)` 按**三层优先级**判定是否调用 `skill.UseSkill(character.playerSide)`：

1. **特化触发器字典优先分发（`m_specialSkillTriggers`）**：优先以 `type` 查表匹配 `IAutoChessSkillTrigger` 实现——命中 `MarcilS2SkillTrigger`（玛露西尔二技能专精逻辑）或 `MlyssWtrmanSkillTrigger`（缪尔赛思水形召唤物复制与变形逻辑）时，直接转交特化类全权接管，不再进入通用分支；
2. **独立关技通道（`AUTO_STOP = 10`）**：**不受 `defaultCheckPassed` 常规开技前置校验门控**。当 `skill.isAffecting == true` 且 `skill.remainingProgress < FP(0)` 时，主动调用 `UseSkill(playerSide)` 关闭可手动停止的切换型/持续型技能；
3. **常规开技分支（`defaultCheckPassed == true` 且 `type` 在 `0..9` 区间内）**：若未通过前置检查或枚举值超出 `0..9`（且非 `10`），则直接跳过返回 `false`。

下表汇总全部 15 种 `AutoChessSkillTriggerType` 的判定细则：

| 枚举值与名称 | `defaultCheckPassed` 门控 | 精确触发或关闭条件 | 补充说明 |
| :--- | :--- | :--- | :--- |
| **`0` `ALWAYS`** | 需要 | 无额外索敌条件，直接调用 `UseSkill(playerSide)` | 技力回满即刻释放 |
| **`1` `ON_TAKE_DAMAGE`** | 需要 | 在轮询函数内**固定跳过返回 `false`** | 改由外部通用 Buff `autochess_trigger_skill[on_take_damage]` 在受击事件中驱动 |
| **`2` `ATTACK_RANGE_ENEMY`** | 需要 | `_HasTargetInAttackRange(character, ENEMY)` 为真时开技 | 检查干员普攻范围内存在敌方 |
| **`3` `SKILL_RANGE_ENEMY`** | 需要 | `_HasTargetInSkillRange(character, ENEMY)` 为真时开技 | 检查干员技能范围内存在敌方 |
| **`4` `CUSTOM_RANGE_ENEMY`** | 需要 | `_HasTargetInCustomRange(character, ENEMY)` 为真时开技 | 检查自定义范围 ID 内存在敌方 |
| **`5` `ATTACK_RANGE_ALLY`** | 需要 | `_HasTargetInAttackRange(character, ALLY)` 为真时开技 | 检查普攻范围内存在友方目标 |
| **`6` `SKILL_RANGE_ALLY`** | 需要 | `_HasTargetInSkillRange(character, ALLY)` 为真时开技 | 检查技能范围内存在友方目标 |
| **`7` `CUSTOM_RANGE_ALLY`** | 需要 | `_HasTargetInCustomRange(character, ALLY)` 为真时开技 | 检查自定义范围内存在友方目标 |
| **`8` `COMBAT_OR_ATTACK`** | 需要 | `isInAttackState`、`isInCombat`、`isInCombatState` 三者任一为真时开技 | 涵盖接敌阻挡或处于攻击动作态 |
| **`9` `GLOBAL_RANGE_ENEMY`** | 需要 | 遍历 `unitManager.enemies`，存在任一非空敌方满足 `enemy.mapLayer == character.mapLayer` 时开技 | 严格限定同地图图层，避免跨子场景误触 |
| **`10` `AUTO_STOP`** | **不需要** | `skill.isAffecting == true` 且 `skill.remainingProgress < FP(0)` 时调 `UseSkill` 关技 | 独立于常规开技门控，用于自动结束切换技能 |
| **`11` `MLYSS_S`** | 由特化触发器自管 | 路由至 `MlyssWtrmanSkillTrigger.TryTrigger` | 配合 `mlyssWtrmanTransformBuff` 处理水形体变形 |
| **`12` `MARCIL_S2`** | 由特化触发器自管 | 路由至 `MarcilS2SkillTrigger.TryTrigger` | 玛露西尔二技能专属触发判定 |
| **`13` `APHRIS_S3`** | 无内置特化类 | 若无外部热更向 `m_specialSkillTriggers` 注册，因值 `> 9` 且 `!= 10` 直接跳过 | 预留枚举槽位 |
| **`14` `INVALID_IN_SKILL`** | — | **固定跳过返回 `false`** | 禁止自动触发的占位枚举 |

---

## 4. 符文装配、盟约叠层与战中手牌轮换

本节权威边界划分明确：**战斗符文装配（4.1）**与**战中手牌轮换（4.3）**均为**客户端本地实时演算**；**驻扎盟约叠层（4.2）**为**客户端触发并计算叠层增量，随后经协议 `ID 339` 上报服务端做持久化记账**。

### 4.1 `ProcessBattleRunes` 六步符文注入序

战斗初始化阶段，`AutoChessBattleRuneManager.ProcessBattleRunes(ListDict<int, ChessInst> chessInsts)` 汇总来自羁绊、盟约、装备与培养系统的全部增益并注入 `AdvancedRuneHolder`（符文管线通用机制参见 [全局 Buff、环境系统与符文](../stage/global-buff-and-runes.md)）。其执行严格遵循以下 6 步次序：

1. **收集羁绊符文**：调用 `_GatherBattleBondRunes()`，汇总当前战斗已激活羁绊产生的全局或阵营符文选项；
2. **遍历棋盘干员并追加驻扎盟约符文**：依次遍历 `chessInsts`，跳过非角色实例（仅处理 `chessInst.isCharacter == true`），对每个角色先调用 `_AppendGarrisonRunes(chessInst)`；
3. **追加装备符文**：紧接着对同一角色调用 `_AppendEquipRunes(chessInst)`；
4. **追加培养/修整符文**：随后调用 `_AppendCharCultivateRunes(chessInst)`；
5. **先应用地图修改类符文**：调用 `_ProcessRunes(RuneTarget.CHANGE_MAP_DATA)`（枚举值 `8`），确保地形与地块属性的改写先于单位属性生效；
6. **再应用战斗符文并清空缓存**：调用 `_ProcessRunes(RuneTarget.BATTLE_RUNE)`（枚举值 `16`）落地战斗属性与 Buff 符文，最后重置并清空临时列表 `m_runeOptions`。

### 4.2 驻扎盟约叠层算式、上下限与服务端记账

战中驻扎盟约（Garrison Bond）叠层由 `AutoChessGarrisonManager` 驱动，入口为 `_ExecuteGarrisonForAddBond(Character target, Blackboard blackboard)`，完整链路分为**触发与算层**、**校验与本地入账**、**服务端记账上报**三段：

1. **快照构建与条件断言（`_ExecuteGarrisonForAddBond`）**：
   - 将 `target`、`blackboard` 与 `GetScenePlayerData(target)` 填充进可复用的 `m_triggerSnapShot`（由 `try/finally` 确保释放）；若玩家数据为空则报错退出。
   - 若黑板包含 `"conditionkey"`，在 `m_bondTriggerConditionExecuters` 查找对应条件委托并执行：返回 `false` 时中止；若键名缺失在字典中仅记错日志并继续流转。
   - 调用 `_CollectBondId(blackboard)` 收集目标盟约 ID 列表至 `m_tmpBondIdSharedList`（空则中止）。
2. **单盟约增量计算与单战上限钳制（`_CalBondAddCountPerBond`）**：
   - 读取 `"bond_add_as_tmp"` 判定本次增量写入**临时层数（`stackTmpCnt`）**还是**永久层数（`stackPersistCnt`）**。
   - **基础增量**：若 `"bond_add_type"` 命中全局增量委托 `m_bondAddCountExecuters`，计算基础值 `baseCnt`；进入逐盟约循环后，若该键同时命中带盟约参数的 `m_bondAddCountWithBondIdExecuters`，再累加单盟约增量。
   - **倍率与校正**：读取干员共享黑板 `target.sharedData.blackboard` 中的 `"bond_add_count_multi"`（默认 `1`），当 `multi > 1` 时执行 `cnt = cnt * multi`；若存在 `"bond_add_count_check"`，调用 `m_bondAddCountCheckExecuters` 做后置数值修正。
   - **单战叠加次数上限钳制**：若黑板同时配置了 `"max_add_count_per_battle"` 与 `"garrison_key"`，结合干员共享黑板的 `"max_add_count_per_battle_modify_factor"`、`"max_add_count_per_battle_modify_add"` 以及棋子自身的 `CharChess.bondMaxAdd`（经 `AutoChessBattleUtil.GetBondMaxAdd` 读取）得到本场有效上限 `effectiveMax`；再以 `"BondAddCountCache_{garrison_key}_{bondId}"` 从干员共享黑板读取本战已累计层数 `alreadyAdded`，将本次增量钳制为 `min(cnt, max(0, effectiveMax - alreadyAdded))`，并写回累计缓存。
   - **后处理委托**：增量列表 `m_tmpBondAddInfoList` 汇总完毕后，若黑板含 `"bond_add_post_type"`，执行 `m_bondAddPostExecuters`（例如将临时层转为永久层的 `_BondAddPostTransformTmp2Normal`）。
3. **阶段守卫、额外加层与服务端上报（`AddBondStackCount`）**：
   - **允许叠层阶段**：必须在 `inSelfBattleState` 或 `inBossBattleState` 且处于非结束子态（`!inEndSubState`）；**协防战（`HELP_BATTLE`）与准备期不接受盟约叠层提交**。
   - **额外层数加成**：从 `target.sharedData.blackboard` 读取 `"extra_bond_add"`（默认 `0`）。仅当单条 `BondAddInfo.addCount > 0` 时，才叠加为 `finalAdd = addCount + extraAdd`；零值或负增量扣层不叠加 `extraAdd`。
   - **本地写入与上下限**：逐条调用 `ScenePlayerData.AddBondCount(bondId, finalAdd, isTemp, out totalCount)` 更新本地 `GarrisonBond`（受 `MIN_GARRISON_STACK = 0` 与 `MAX_GARRISON_STACK = 999` 边界约束）。
   - **服务端记账与 UI 事件**：若有效提交列表 `m_tmpBondIdAddedList` 非空，调用 `AutoChessGameManager.ReqAddBondStackCount`——联机模式下通过 **`ID 339 AutoChessBattleSceneSelfBattleAddBondUp`**（携带 `sourceInstId`、`reqSeq` 与增量列表）异步上报服务端持久化记账；同时向 `BattleEventCenter` 派发插件事件 `ON_ADD_BOND_COUNT (1204)` 通知界面表现。

### 4.3 战中手牌轮换与 `Nodes.AutoChess*` 节点联动

当装备、羁绊或技能触发战中换人（如调遣/替补词条）时，`AutoChessBattleEntityManager._TrySwitchWithHand(ChessInst sourceInst, SwitchOption switchOption)` 在客户端本地执行替换：

1. **手牌目标筛选**：按 `sourceInst.playerIndex` 取得 `handChessInsts` 与 `battleChessInsts`，并解析 `sourceInst.pos` 对应地块 `sourceTile`。按 `switchOption.selectType` 遍历手牌：
   - **`SwitchSelectType.LEFT (0)`**：从索引 `0` 正向遍历至末尾；
   - **`SwitchSelectType.RIGHT (1)`**：从末尾索引反向遍历至 `0`；
   - 依次执行 `switchOption.VerifyTarget(handInst, sourceTile)`（校验羁绊、职业与原格可部署性）与 `_TrySwitchWithHandChess(sourceInst, handInst)`，命中首个同时通过的候选手牌即停止遍历。
2. **列表置换与插回规则**：
   - `battleChessInsts` 移除 `sourceInst` 并加入 `handInst`；
   - `handChessInsts` 按 `switchOption.putType` 决定被换下的 `sourceInst` 位置：**`ORIGINAL (0)`** 放回被换出牌的原索引位置、**`LEFT (1)`** 插至手牌最左（索引 `0`）、**`RIGHT (2)`** 追加至手牌最右末尾。
3. **棋盘重建与后置 Buff**：依次重算手牌坐标（`_RecalculateChessPosition`）、重建空间索引（`chessMapInfo.Reconstruct()`）与虚影状态（`dummyManager.Reconstruct()`），最后通过 `_ApplySwitchAfterBuff(handInst, switchOption)` 将 `switchOption.buffPayload` 施加至新上场干员。

此外，`Torappu.Battle.Action.Nodes` 下内置了 40 余个 `AutoChess*` 专用战斗行为节点（通用节点体系参见 [ActionNode 节点目录](../status/action-nodes-catalog.md)），用于在战斗事件中直接反哺模式特有状态，典型类别包括：
- **商店操控类**：`AutoChessFreezeStore`、`AutoChessUpgradeStore`、`AutoChessRefreshStore`；
- **棋子与手牌操作类**：`AutoChessRebuildCharacterOnTile`、`AutoChessSwitchCharacter`、`AutoChessMarkSwitchWithHand`、`AutoChessCreateCardBuffToHand`、`AutoChessCreateCardBuffInRange`；
- **装备与伤害交互类**：`AutoChessShareEquipEffect`、`AutoChessDamageSplit`；
- **盟约与地图查询类**：`AutoChessTriggerGarrisonAbility`、`AutoChessAddBondStackCount`、`AutoChessFindMapLayerMidRowEdgeTiles`、`AutoChessCheckMapLR`。

---

## 5. 确定性换怪、Boss 协同锁步、战斗超时与阶段收尾

本节涵盖的四项核心子系统均处于客户端与服务端的交界处，每一项都需严格区分「服务端下发/裁决」与「客户端本地演算/上报」。

### 5.1 服务端种子驱动的确定性换怪

- **权威边界**：**服务端下发随机种子 + 客户端本地确定性演算并回传结果**。
- **执行流程**：开局同步 `ID 300 AllStateSyncDn` 下发 `SceneGameData.stageSeed` 与 `enemyTypes`。客户端在关卡预处理期调用 `AutoChessLevelEnemyManager.RandomEnemyGenerater._DoReplaceLevelDataClient(LevelData levelData, int round)`：
  1. 校验 `levelData.waves` 与 `waves[0].fragments` 非空；
  2. 将 `waves[0].fragments[0].actions` 转为可变列表并**倒序遍历**每一条刷怪动作；
  3. 对每条 `ActionData` 调用 `_DoReplaceActionDataClient(levelData, action, round)` 按种子与战力权重尝试替换；
  4. 若返回 `false`（未发生替换）且 `_IsTemplateEnemy(action.key)` 判定该条目为模板占位怪，则将其 `action.isValid` 置为 `false`（屏蔽该空模板刷怪）；
  5. 写回 `actions` 数组，并在加载就绪后通过 `ID 303 LoadingReadyUp` 将生成的 `roundEnemies` 上报服务端记录（常规波次数据结构参见 [波次与敌方生成](../stage/waves-and-enemies.md)）。

### 5.2 Boss 协同战锁步步进与跨端血量校准

- **权威边界**：**客户端本地步进仿真 + 服务端帧包汇聚分发**。
- **帧步进推进（`AutoChessStepModeManager.NextFrame`）**：
  1. 仅当 `BattleController.hasInstance && isPlaying` 时允许推进；
  2. **开局 40 步静默预热窗**：当 `m_seq < 40`（`m_ignoredSeqNum = 40`）时，直接返回 `true` 消耗步进序号而不调用 `ManualFrameTick`，确保跨端开局对齐；
  3. **战况刷新节流**：当 `m_seq >= 40` 且 `m_battleStatusDirty == true`、同时满足 `m_seq % 10 == 0`（`m_updateBattleStatusInterval = 10`）时，清除脏标记并调用 `battleStatus.MarkDirty()`，将 UI 战况刷新节流至每 10 步一次；
  4. 依次调用 `BattleController.instance.ManualFrameTick(null, additional)` 与 `AutoChessGameManager.ManualFrameTick()` 推进一个步进逻辑帧（步长由 `DELTA_TIME_FP_IN_STEPMODE` 定义）。
- **Boss 承伤拦截与步动作上报（`AutoChessGameMode.OnEntityApplyModifier` → `AutoChessGameManager.OnEntityApplyModifier` → `AutoChessStepModeManager.OnEntityApplyModifier` → `_OnBossEnemyTakeDamage`）**：
  1. 仅在 `inStepMode == true`（Boss 协同战）时由 `AutoChessGameManager.OnEntityApplyModifier`（`0xC038B0`）转入 `AutoChessStepModeManager.OnEntityApplyModifier`（`0xC37970`），后者先校验目标 `entity.instanceUid` 是否在 Boss 注册表 `m_bossEnemyDict`（`+0x40`）中，命中且为 `Enemy` 时才调用 `_OnBossEnemyTakeDamage`（`0xC399F0`）；个人战、协防战及非注册小怪不经过此拦截；
  2. 将 `modifier.value` **向上取整（`Math.Ceiling`）**转为整数伤害 `dmg`（如 `299999.1` 向上取整至 `300000` 同样会被取消）；
  3. **单次异常伤害直接取消（非截断钳制）**：若 `dmg >= 300000`（`AutoChessBattleConst.MAX_BOSS_BATTLE_DAMAGE = 300000`），立即调用 `modifier.Cancel()` 将该次伤害整段取消为 `0`（不钳制为 `299,999` 或 `300,000`），`OnEntityApplyModifier` 随之返回 `false` 并跳过本地扣血缓存与 `COST_BOSS_HP` 上报（`buff_template_data` 中另残留一条同名空壳模板 `autochess_boss_buff`，仅含 `>= 300000` 条件节点而无后续动作，实际拦截完全由上述 C# 链路执行）；
  4. 当伤害有效（`!isCancelled && isDamage && dmg > 0`）且 Boss 位于本端负责图层（`boss.mapLayer == m_selfMapLayer`）时：
     - 按当前步进号 `m_seq` 累加扣血量至本地缓存 `m_cachedCostHpInfo`（配合 90 步窗口 `m_bosshp_cost_seq_range = 90` 与血差阈值 `MAX_BOSS_BATTLE_HP_DIFF = 0.2` 用于跨端血量差值校准）；
     - 从对象池分配 `AutoChessBattleStepActionData`，写入操作码 `AutoChessBattleStepActionOperate.COST_BOSS_HP (3)` 及 4 项载荷 `[dmg, attackerInstId, damageSrc, killedByPlayer]`，加入 `m_cachedActions` 队列，随 `ID 341 ActionUp` 上报服务端。
- **跨端血量修正（`_RecoverBossHp`）**：
  - 服务端汇聚全体参战玩家的步动作后，通过 `ID 348 StepDn`（或断线重连时的 `ID 343/344 History`）广播 `AutoChessBattleStepData`。
  - 当本端需要依据服务端聚合状态对齐 Boss 剩余血量时，`_RecoverBossHp(Enemy boss, int hpDelta)` 直接读取当前 `boss.hp`，叠加上 `FP(hpDelta)` 后调用 `Entity.SetHpDirectly(boss, newHp)` 直接写回血量（绕过常规受击/治疗修饰管线）；同时 Boss 单位常驻 `autochess_common_boss_buff`（`AbnormalFlags = [6]` 锁血），防止单端在服务端最终裁决前提前击杀脱节。

### 5.3 战斗超时制裁（`AutoChessTimeOutGlobalBuff`）

- **权威边界**：**服务端下发时间基准 + 客户端本地超时判定与惩罚施加**。
- **定时器基准设置（`_SetLevelTimer`）**：
  - 读取配置开关 `_useStateEndTime`：为 `false` 时，直接采用 `dataCenter.battleStatus.battleNormalEndTime` 写入 `m_timeOut`；为 `true` 时，读取服务端同步的阶段强切时间戳 `dataCenter.forceEndTime` 并经 `DateTimeUtil.TimeStampToDateTime` 转为 `DateTime` 写入 `m_timeOut`。
- **超时触发（`OnTick`）**：每帧先执行基类 `GlobalBuff.OnTick(deltaTime)`；若尚未超时（`!isTimeReached`），比较 `AutoChessGameManager.currentTime > m_timeOut`，一旦越过阈值即置位 `isTimeReached = true`，并在 `_audioSignalWhenReached` 非空时调用 `TorappuAudio.PlayBattle` 播报超时警报音效。
- **全场 Buff 施加与移除（`_UpdateBuffsWhenValidChanged`）**：有效状态（结合 `m_isTimeReached` 与 `_assginOnTimeNotReach`）翻转时，遍历 `BattleController.instance.unitManager.units` 全部在场单位——有效时逐一调用 `TryAddBuff(unit, true)` 施加超时惩罚 Buff（并同步切换超时镜头特效），失效时逐一调用 `TryRemoveBuff(unit, true)` 移除。

### 5.4 主循环接管与战斗阶段收尾

- **主循环接管（`AutoChessGameManager.OnTick`）**：
  - `AutoChessGameMode.Tick(doDefaultTick)` 直接转发至此。仅当 `!inStepMode && !paused` 时，依次执行引擎默认 `doDefaultTick()` 与 `AutoChessGameManager.ManualFrameTick()`；一旦进入多人 Boss 步进模式（`inStepMode == true`）或暂停态，`OnTick` 直接空返，由 `AutoChessStepModeManager.NextFrame` 独占帧推进权。
- **阶段收尾协程（`FinishBattle`）与服务端裁决**：
  - 本地战斗结束后，`FinishBattle` 协程按严格顺序执行清理：
    1. `_FinishAllUnits()`：结束并清理全场战斗单位；
    2. `dataCenter.OnBattleFinish()`：刷新并归档局内数据中心状态；
    3. `dataBridge.OnBattleFinish()`：通知通信桥收尾（联机模式下配合结算上报）；
    4. `yield return dummyManager.FinishAllDummy(true)`：挂起等待棋盘与手牌区所有虚影清理完毕后退出协程。
  - **权威归属**：个人战结束时客户端通过 `ID 311 SelfBattleFinishUp` 与 `ID 371 SelfBattleInfoUp` 上报击杀、漏怪及干员残余状态 `charBattleStatusList`（含 `hpRatio`、`spRatio`、`respawnRatio`，供后续协防战继承），协防战结束时通过 `ID 313 HelpBattleFinishUp` 上报拦截结果；最终从个人战切入协防战、Boss 战或总结算（`SETTLE`）均由服务端下发 `ID 302 ChangeStatusDn` 权威驱动。

---

## 6. 核心字段偏移与参考源码索引

### 6.1 `Torappu.Battle.AutoChess` 97 类功能聚类总览

`Torappu.Battle.AutoChess` 命名空间下共包含 **97** 个类型，按职责归为 9 个功能聚类：

| 功能聚类 | 类型数 | 核心代表类型与职责 |
| :--- | :---: | :--- |
| **局内总控与辅助框架** | 6 | `AutoChessGameManager`、`AutoChessSchedulerManager`、`AutoChessTaskManager`、`AutoChessTutorialManager`、`AutoChessCameraPlugin`、`AutoChessOutput` |
| **回合状态机与交互状态** | 3 | `AutoChessGameStatus`、`AutoChessSceneType`、`AutoChessDragUIFunction` |
| **通信桥接与本地训练场** | 6 | `AutoChessDataBridge`、`AutoChessDataBridgeMultiPlayer`、`AutoChessDataBridgeLocalPlayer`、`LocalSave`、`DataConverter`、`SceneGameData` |
| **棋盘分区、棋子与编队** | 16 | `AutoChessMapAreaManager`、`MapAreaType`、`AutoChessDummyManager`、`AutoChessPlayerOpManager`、`ChessMapInfo`、`ChessInst`、`CharChess`、`EquipChess`、`AutoChessSquadModel` 等 |
| **商店、经济与选秀模型** | 13 | `ShopData`、`AutoChessShopDataModel`、`AutoChessBattleShopSlot`、`PrepareStateData`、`SpPrepareStateData`、`NChooseOneStateData`、`AutoChessBattleDataModel` 等 |
| **羁绊 / 盟约与符文增益** | 7 | `AutoChessGarrisonManager`、`GarrisonBond`、`BondAddInfo`、`AutoChessBattleRuneManager`、`BattleSpecialEffect`、`BattleEffectStatus`、`BattleEffectStatusType` |
| **自动战斗与实体切换** | 7 | `AutoChessBattleTrigger`、`IAutoChessSkillTrigger`、`MarcilS2SkillTrigger`、`MlyssWtrmanSkillTrigger`、`AutoChessBattleEntityManager`、`AutoChessBattleUtil` 等 |
| **波次、多阶段数据与锁步** | 15 | `AutoChessLevelEnemyManager`、`SceneRoundEnemyData`、`EnemyInfo`（含 `Self`/`Escaped`/`BossBattle` 子类）、`PlayerBattleData`（含 `Self`/`Help`/`Boss` 战斗数据）、`AutoChessStepModeManager` 等 |
| **玩家、预览、播报、观战与随机** | 24 | `SceneStateData`、`AutoChessPlayerDataModel`、`AutoChessBattleStatusDataModel`、`AutoChessEnemyPreviewManager`、`AutoChessBroadcastManager`、`AutoChessEmotionalManager`、`AutoChessObModel`、`AutoChessSettleDataModel`、`AutoChessEffectManager`、`AutoChessRandomWrapper` 等 |

### 6.2 核心字段偏移与常量速查

| 类名 | 字段 / 常量名 | 偏移 / 常量值 | 作用说明 |
| :--- | :--- | :---: | :--- |
| `AutoChessBattleConst` | `MAX_BATTLE_DEPLOY_CNT` / `MAX_HAND_CHAR_CNT` / `MAX_HAND_EQUIP_CNT` | `10` / `10` / `5` | 战场人口、干员手牌、装备手牌硬上限 |
| `AutoChessBattleConst` | `NORMAL_EQUIP_SLOT_NUM` / `MAX_EQUIP_SLOT_NUM` | `2` / `6` | 单干员常规装备槽位与扩展上限 |
| `AutoChessBattleConst` | `SPEED_LEVEL_IN_BATTLE` / `MAX_GARRISON_STACK` | `2` / `999` | 战斗主阶段锁定倍速 / 盟约叠层上限 |
| `AutoChessBattleConst` | `MAX_BOSS_BATTLE_DAMAGE` / `MAX_BOSS_BATTLE_HP_DIFF` | `300000` / `0.2` | Boss 战单次伤害拦截上限 / 跨端血差校准阈值 |
| `AutoChessGameManager` | `inStepMode` / `paused` / `gameStatus` / `dataCenter` / `dataBridge` | `+0x1C` / `+0x1D` / `+0x38` / `+0x40` / `+0x48` | 步进模式标记、暂停态、状态机、数据中枢与通信桥 |
| `AutoChessGameManager` | `stepModeManager` / `dummyManager` / `garrisonManager` / `battleEntityManager` | `+0x50` / `+0x58` / `+0x68` / `+0xB8` | Boss 步进、虚影管理、盟约叠层与战中实体管理 |
| `AutoChessBattleTrigger` | `AUTO_TRIGGER_INTERVAL` / `BLOCK_SKILL_TICK` / `m_deck` / `m_specialSkillTriggers` | `0.2f` / `10` / `+0x28` / `+0x50` | 自动轮询间隔、开技阻塞帧数、牌库与特化触发器表 |
| `AutoChessStepModeManager` | `m_ignoredSeqNum` / `m_updateBattleStatusInterval` / `m_bosshp_cost_seq_range` | `40` / `10` / `90` | 开局跳过步数、战况脏标刷新间隔、Boss 扣血窗口 |
| `AutoChessStepModeManager` | `m_battleStatusDirty` / `m_seq` / `m_selfMapLayer` / `m_cachedActions` / `m_cachedCostHpInfo` | `+0x10` / `+0x14` / `+0x20` / `+0x38` / `+0x68` | 战况脏标记、步进序号、本端图层、待发动作与扣血缓存 |
| `AutoChessTimeOutGlobalBuff` | `_assginOnTimeNotReach` / `_useStateEndTime` / `_audioSignalWhenReached` / `m_isTimeReached` / `m_timeOut` | `+0x170` / `+0x180` / `+0x188` / `+0x190` / `+0x1A0` | 未超时生效标记、强切时间开关、音效、超时态与截止时间 |
| `AutoChessGarrisonManager` | `m_bondTriggerConditionExecuters` / `m_bondAddCountExecuters` / `m_tmpBondIdSharedList` / `m_tmpBondAddInfoList` / `m_tmpBondIdAddedList` | `+0x10` / `+0x20` / `+0x40` / `+0x48` / `+0x50` | 条件执行器、增量算子与盟约临时缓存列表 |
| `AutoChessBattleRuneManager` | `runeHolder` / `m_runeOptions` | `+0x10` / `+0x20` | 进阶符文容器与待注入符文选项缓存 |

### 6.3 核心方法 RVA 索引

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
| :--- | :--- | :--- |
| §2.1 | `GameModeFactory.AutoChessGameMode::Tick` (`0xC95790`)<br>`GameModeFactory.AutoChessGameMode::HookSpeedLevel` (`0xC94BD0`)<br>`AutoChessGameManager::get_hookSpeedLevel` (`0xC0A030`) | 模式帧循环与倍速钩子转发；步进期锁 1x、战斗主阶段锁 2x |
| §2.3 | `GameModeFactory.AutoChessGameMode::CheckBuildable` (`0xC93CB0`)<br>`GameModeFactory.AutoChessGameMode::_CheckBuildableInPrepare` (`0xC95EB0`)<br>`GameModeFactory.AutoChessGameMode::_CheckBuildableInBattle` (`0xC95C00`)<br>`GameModeFactory.AutoChessGameMode::DestroyEntity` (`0xC940B0`)<br>`AutoChessGameManager::OnDestroyEntity` (`0xC02DB0`)<br>`GameModeFactory.AutoChessGameMode::OnEnemyReachExit` (`0xC94E10`)<br>`AutoChessGameManager::OnEnemyReachExit` (`0xC032C0`) | 准备期装备放行、战斗期预生成与同 `uniqueId` 校验、战中退场转虚影拦截、旁路基类扣血并按三场景分流漏怪上报 |
| §2.4 | `AutoChessPlayerOpManager::DoOperation` (`0xC27AD0`) | 准备期移动/撤回/穿卸装备/法术本地预演与四类请求发包 |
| §3.1–§3.2 | `AutoChessBattleTrigger::_AutoTrigger` (`0xBC2EE0`)<br>`AutoChessBattleTrigger.<_AutoTrigger>d__16::MoveNext` (`0xBDD490`)<br>`AutoChessBattleTrigger::_TryTriggerSkill` (`0xBC5C30`) | `0.2s` 周期先部署（手牌 → 预置）后开技；15 类 `AutoChessSkillTriggerType` 与 `AUTO_STOP` / 特化触发器分发 |
| §4.1–§4.3 | `AutoChessBattleRuneManager::ProcessBattleRunes` (`0xBE1230`)<br>`AutoChessGarrisonManager::_ExecuteGarrisonForAddBond` (`0xC16B40`)<br>`AutoChessGarrisonManager::_CalBondAddCountPerBond` (`0xC16030`)<br>`AutoChessGarrisonManager::AddBondStackCount` (`0xC14C10`)<br>`AutoChessBattleEntityManager::_TrySwitchWithHand` (`0xBE06A0`) | 六步符文注入序；盟约条件/倍率/单战上限/临时与永久层算式及 `ID 339` 上报；战中手牌正逆序轮换与重算重建 |
| §5.1–§5.4 | `RandomEnemyGenerater::_DoReplaceLevelDataClient` (`0xC2A7B0`)<br>`AutoChessGameMode::OnEntityApplyModifier` (`0xC94F00`)<br>`AutoChessGameManager::OnEntityApplyModifier` (`0xC038B0`)<br>`AutoChessStepModeManager::OnEntityApplyModifier` (`0xC37970`)<br>`AutoChessStepModeManager::NextFrame` (`0xC371B0`)<br>`AutoChessStepModeManager::_OnBossEnemyTakeDamage` (`0xC399F0`)<br>`AutoChessStepModeManager::_RecoverBossHp` (`0xC3AB40`)<br>`AutoChessTimeOutGlobalBuff::_SetLevelTimer` (`0x76AF50`)<br>`AutoChessTimeOutGlobalBuff::OnTick` (`0x76ACD0`)<br>`AutoChessTimeOutGlobalBuff::_UpdateBuffsWhenValidChanged` (`0x76B030`)<br>`AutoChessGameManager::OnTick` (`0xC03DE0`)<br>`AutoChessGameManager::FinishBattle` (`0xC02570`)<br>`AutoChessGameManager.<FinishBattle>d__115::MoveNext` (`0xC2CAF0`) | 按 `stageSeed` 倒序换怪与模板屏蔽；仅 `inStepMode` 且命中 `m_bossEnemyDict` 时触发的 Boss 承伤拦截（`>= 300000` 整段取消）与 40 帧预热、10 步刷新节流、跨端血量直写；超时阈值判定与全场惩罚 Buff 挂接；主循环分流与战斗收尾协程 |
