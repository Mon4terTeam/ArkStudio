# 关卡脚本、战中演出与剧情控制

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[帧循环与单帧执行顺序](../engine/frame-loop.md) · [全局事件总线与全局黑板](../engine/event-bus-and-blackboard.md) · [波次调度、敌人组与胜负判定](./waves-and-enemies.md) · [代理指挥与操作录制](./auto-replay.md) · [费用、待部署区与再部署](./cost-and-deck.md) · [全局 Buff、环境系统与符文](./global-buff-and-runes.md) · [全量 ID 与名称速查表](../ID_LOOKUP.md)

在明日方舟的战斗运行时中，波次时间轴（`Scheduler`）负责按既定节奏刷怪与派发动作，而战局内超越常规出怪的复杂交互——例如活动关卡的动态计分图、Boss 转场的镜头切换与清场改图、主线与生息演算的战中对话和动画过场，以及教学关卡的操作引导拦截——则分别由三套协同系统承担：**关卡节点图脚本引擎（`LevelScript`）**、**战中演出系统（`Opera`）**，以及**战中对话、过场与教学拦截控制（`Dialog`、`Timeline` 与 `BattleTutorialCommandPostChecker`）**。引擎级的 65 项标准战斗事件总线（`BattleEventCenter`）与 7 频道全局黑板（`BattleGlobalBlackboard`）详见 [全局事件总线与全局黑板](../engine/event-bus-and-blackboard.md)。

![关卡脚本、战中演出与剧情控制概览](../diagrams/stage-level-script-opera.svg)

---

## 1. 关卡节点图脚本引擎（`Torappu.Battle.LevelScript`）

在需要动态追踪战局状态、响应特定事件并做多步运算的关卡中（例如特殊活动玩法中根据碰撞连击、敌方落坑、干员阻挡数实时计算分数，或在特定干员落地/敌方击倒时动态改写地块与判定胜利），引擎通过一套基于事件驱动的**节点图脚本系统（`LevelScript`）**将触发条件、取值计算与战局动作串联起来。

与负责强视觉演出和区域清场的 `Opera` 系统不同，`LevelScript` 聚焦于事件监听、图内变量读写、条件分支与轻量级战局原语，整体由挂载在 `BattleController` 上的三大管理器协作驱动：`m_levelScriptManager`（`+0x1E0`，收集与实例化）、`m_actionExecutorManager`（`+0x1E8`，子执行器帧步进）与 `m_levelScriptEventManager`（`+0x1F0`，事件路由与挂起推进）。

### 1.1 五路脚本收集、同步加载与实例化

开战初始化阶段，`LevelScriptManager.LoadAndInitLevelScript` 按固定顺序从静态配置表 `LevelScriptDB`（`LevelScriptDataMap`）收集本局所需加载的所有脚本键，写入 `gatheredLevelScriptKeys`（`+0x48`）：

1. **干员路**：遍历 `playerDataList` 中所有玩家的 `BattlePlayerData.characters` 数组，按干员配置 `id` 查表收集（不遍历 `tokens` 召唤物数组）；
2. **敌人路**：遍历 `levelData.enemies` 数组，按 `EnemyData.key` 查表收集（未直接遍历 `enemyDbRefs`）；
3. **关卡路**：按当前 `levelData.levelId`（空时回退 `string.Empty`）查表收集；
4. **游戏模式路**：通过 `IGameMode` 获取 `GameModeMeta.GameModeType` 枚举值查表收集；
5. **符文路**：遍历 `runeExtraData.levelScriptRuneDatas`，按 `LevelScriptRuneData.key` 查表收集（此处仅收集脚本键，不直接注入 `paramList`）。

收集完成后，管理器以 `levelScriptDataMap`（`+0x50`）去重，对每个尚未缓存的脚本键依次执行加载与图实例化：

- **同步加载与立即卸载**：`LevelScriptUtils.LoadLevelScript` 经 `ResourceRouter.GetLevelScriptDataPath` 定位路径，同步调用 `ResourceManager.Load<TextAsset>` 读取明文 JSON 节点图文本（Newtonsoft 多态格式，含 `"$type"` 类型声明），调用 `ParseLevelScriptData`（内置转换器 `LEVEL_SCRIPT_CONVERTER_TYPE = 7`）反序列化为 `LevelScriptData`；**无论解析成功还是抛出异常，都在退出前无条件调用 `ResourceManager.UnloadAsset(textAsset)`**，不在内存中长期驻留原始文本资产。
- **对象池化实例化**：`LevelScriptManager.Setup` 从预热容量为 `INITIAL_PRELOAD_CNT = 16` 的对象池分配 `LevelScriptRuntime` 与 `ActionContext`，填充 `nodeMap` / `headerMap` / `actionMap` / `getterMap`，执行参数预绑定并向 `LevelScriptEventManager` 注册本图全部 `EventActionTrigger`。

### 1.2 双路事件注册、同步首帧派发与挂起推进

每份脚本图通过 `LevelScriptEventManager.RegisterTriggerFromLevelScript` 注册事件监听。注册前引擎会先将所属图的 `ActionContext` 压入 `ParamBlackboard.s_scopeStack`（确保注册期可访问本图黑板变量），随后依据触发器的入口节点 `ActionHeader`（`+0xA8`）走两条注册通道：

- **`LevelEventHeader` 通道（关卡内置事件与自定义事件）**：按 `GameLevelEvent` 枚举（`CUSTOM = 0`、`ON_ANY_CHARACTER_BORN = 1`、`ON_ANY_CHARACTER_WITHDRAW = 2`、`ON_ANY_ENEMY_DIE = 3`、`ON_TEMP_VALUE_CHANGED = 4`）登记至 `m_levelEventTriggerDict`（`+0x18`）。当事件类型为 `CUSTOM (0)` 时，先经 `GameLevelEventUtils.GetEnum(keyFilter)` 将自定义事件字符串映射为动态递增的枚举值，再统一纳入该字典。
- **`ScriptEventHeader` 通道（脚本间定向事件）**：依据 `_triggerTarget` 区分监听本图自身（`SELF = 0`）还是监听指定脚本（`SPECIFY_SCRIPT = 1`，读取 `_targetScript`），以监听方 `scriptPtr` 为键登记至目标脚本的 `LevelScriptTriggerRefSet.scriptEventTriggerDict`（`m_levelScriptEventTriggerDict` `+0x10`）。注册结束后通过 `_OnAfterLevelScriptTriggerRegistered` 回调为 `OnTempValueChanged` 等节点挂接变量变更钩子。

在运行时，**关卡脚本的事件触发并非先写入队列等待下一帧再处理，而是同步立即触发并当场推进首帧**：

```text
RaiseLevelEvent / RaiseScriptEvent
  └─ 按事件枚举或 "receiver" 定位目标触发器列表
       └─ 逆序遍历 (i = Count - 1 downto 0)
            ├─ 1. 同步调用 EventActionTrigger.TryInvoke(key, eventParams)
            ├─ 2. 命中后同步立即调用 ActionExecutor.ManualTick(trigger)（dt = 0，直接跑完首帧无延时链）
            └─ 3. 若触发器仍有效：
                   ├─ isFinished == true  ──▶ 立即调用 ActionExecutor.Dispose 回收
                   └─ isFinished == false ──▶ 加入 m_eventActionExecutingList (+0x20)
                                               交由后续帧 BattleController.OnTick 阶段 3 续推
```

仅当节点链在首帧内遇到延时挂起（如 `WaitForSeconds`）或达到单帧步数上限而未结束时，触发器才会进入 `m_eventActionExecutingList`，在后续每一逻辑帧的 `BattleController.OnTick` **阶段 3** 中，先由 `ActionExecutorManager.Tick(dt)` 逆序推进派生的并行子执行器（`m_subExecutorList`，首轮回收已完成执行器、第二轮统一清零 `ticked` 标记），再由 `LevelScriptEventManager.OnTick(dt)` → `_EventActionSequenceThreadLogicTick(dt)` 续推挂起中的事件触发器。

| 对比维度 | `RaiseLevelEvent(GameLevelEvent, EventParams)` | `RaiseScriptEvent(string, EventParams)` |
|---|---|---|
| **路由容器与范围** | 按 `GameLevelEvent` 枚举查 `m_levelEventTriggerDict`，向所有监听该事件的脚本广播 | 从 `eventParams` 读取键 **`"receiver"`**，按目标脚本键查 `m_levelScriptEventTriggerDict` 定向派发 |
| **空参数校验** | 先经 `HasLevelEventTrigger` 快速剪枝；允许 `eventParams == null` | **强制要求 `eventParams != null`**（为空直接触发空引用异常）；若 `"receiver"` 为空字符串则直接返回 |
| **触发器校验入口** | `EventActionTrigger.TryInvoke(uint, EventParams)`（`0xD67D60`） | `EventActionTrigger.TryInvoke(string, EventParams)`（`0xD67E00`） |

### 1.3 图执行栈、防重入保护与步数上限

节点图的推进状态机集中在 `ActionExecutor` 中。每张图每个 `ActionHeader` 只实例化一个 `EventActionTrigger`（继承自 `ActionExecutor`），运行时并无并发执行器总数上限，但具备三层严谨的防重入与防死循环保护：

1. **单触发器防重入（`isStarted`）**：`ActionExecutor.TryToInvoke` 入口首先判定 `!m_isActive || isStarted`，满足则直接返回 `false`。因为 `isStarted` 在调用 `ManualTick` 前即已置为 `true`，无论是节点动作执行期间递归派发事件再次命中自身，还是前一次触发尚在 `WaitForSeconds` 挂起状态，同一触发器的重复触发都会被静默拦截，不会产生重叠执行。
2. **同帧防重复步进（`ticked`）**：`ActionExecutor._DoLogicTick` 入口检查 `ticked` 并立即置为 `true`，确保同一执行器在单个逻辑帧内至多步进一次；帧尾由 `ActionExecutorManager.Tick` 的第二遍遍历统一清零。
3. **单帧步数上限保护（`SAFER_MAX_COUNT = 1024`）**：每帧进入 `_DoLogicTick` 时将 `m_executionSafer` 清零，每次读取游标栈顶节点递增 1。一旦 `m_executionSafer > 1024`，循环立即安全退出本帧并释放作用域，**不会调用 `FinishExecution` 强制终止，也不会销毁执行器**，而是将剩余游标留待下一逻辑帧清零计数器后继续推进。

在单帧主循环内，执行器借助游标栈 `m_cursorStack`（`+0x38`）与前置结果栈 `m_previousExecuteResultStack`（`+0x40`，启动时初始压入 `true`）驱动以下四类控制流：

- **执行策略过滤（`ExecutePolicy`）**：动作节点支持 `PREVIOUS_SUCCESS (0)`、`ALWAYS_EXECUTE (1)`、`PREVIOUS_FAILED (2)` 三种策略；若当前前置结果栈顶不满足策略则剥离当前无效栈层。
- **顺序与条件单向跳转（`reservedID < 0`）**：如普通链路与 `IfElse` 分支，直接原地覆写栈顶 `m_cursorStack[depth] = nextId`。
- **压栈串行子分支（`reservedID >= 0`）**：如 `Split2Action`，将原栈顶改为 `reservedID`、在其上压入新栈顶 `nextId` 并同步追加前置结果栈，同时将 `iteratedNodeSet` 中更深层记录重置为 `-1`；待上层支路执行完退栈后自动接续 `reservedID` 支路。
- **并行子执行器与定点数延时挂起**：若节点填入了 `m_extraSubNodeIdList`，执行器会经 `_RunSubActionExecutor` 派生新的并行子执行器交由 `ActionExecutorManager` 托管；若节点（如 `WaitForSeconds`）设定了大于 `0` 的延迟，循环计算 `executeTimeStamp = timer + FP(delay)` 后立即中断本帧推进，后续帧在 `timer < executeTimeStamp` 期间仅累加 `timer += deltaTime`，到期后自动从原游标继续。

### 1.4 参数绑定、双作用域栈与 33 个 `LevelScriptNodes` 分类

节点图在初始化阶段由 `ActionContext._DoParamBind` 一次性完成全图参数静态绑定：依次扫描 `headerMap`、`actionMap`、`getterMap` 收集所有实现 `IParamBindable` 的参数对象并注入节点上下文；凡 `bindingPath` 非空的参数均通过 `ParamBlackboard.GetParamVariableOrNewOne` 绑定至图级 `ActionContext` 的 `ParamVariable`，并统一赋值 `param.context`。图级黑板变量归属整份 `LevelScriptRuntime`，**跨多次事件触发持续保留**，直至脚本管理器销毁回收。

| 参数类型与模式 | 常量值 | 静态绑定与运行时读写规则 |
|---|---|---|
| `Param<T>` 常量（`PARAM_SOURCE_CONST`） | `0` | 仅注入 `context`，运行时直接返回序列化常量 `constValue` |
| `Param<T>` 取值器（`PARAM_SOURCE_GETTER`） | `1` | 仅注入 `context`，运行时按 `idRef` 查找图内 `PureGetter<T>` 并实时调用 `GetResult()` |
| `Param<T>` 临时变量（`PARAM_SOURCE_TEMP`） | `100` | 按 `bindingPath` 预绑定图级 `ActionContext` 的 `ParamVariable` 读写委托 |
| `ParamOutput<T>`（`NONE` / `TEMP`） | `0` / `100` | `100` 时按最多 4 级 `PropertyPath`（`key0`–`key3`）写回黑板；若该变量挂接了 `OnTempValueChanged`，变更时触发 `RaiseScriptEvent("ON_BB_VARIABLE_CHANGE", ...)` |

配合参数求值，引擎维护了两套静态作用域栈：

- **`ParamBlackboard.s_scopeStack`**：在 `RegisterTriggerFromLevelScript` 注册期间压入图级 `ActionContext`，在 `ActionExecutor.TryToInvoke` 校验事件头 `DoProcess` 期间压入本次事件的 `EventParams`（`DoProcess` 结束即弹出，不在 `_DoLogicTick` 主循环中重复压栈）。
- **`ActionExecutor.s_scopeStack`**：在 `TryToInvoke` 与 `_DoLogicTick` 期间全程压入当前执行器，供节点动作与 `PureGetter` 读取当前 `eventParams` 和 `context`。

`2.8.01` 引擎中 `Torappu.Battle.LevelScript` 定义了 7 个节点基类（`LevelScriptNodeBase`、`GetterNodeBase`、`PureGetter<T>`、`ActionHeader`、`LevelEventHeader`、`ScriptEventHeader`、`LevelScriptActionBase`），以及**全部 33 个具体节点类（`LevelScriptNodes.*`）**；诸如全屏特效、清场、改写暂停或区域施加 Buff 等强战局干预均不在此层，而是由第 2 章的 `OperaNode` 或技能动作树承担：

| 功能族（数量） | 节点类名（继承基类） | 核心参数与语义说明 |
|---|---|---|
| **单位生灭事件头（3）** | `OnCharacterBorn`（`LevelEventHeader`） | 监听 `ON_ANY_CHARACTER_BORN (1)`；输出 `_character`、`_tile`，支持 `_filterTiles` / `_tiles` 地块过滤 |
| | `OnCharacterWithDraw`（`LevelEventHeader`） | 监听 `ON_ANY_CHARACTER_WITHDRAW (2)`；干员撤退时触发，参数同上 |
| | `OnEnemyDie`（`LevelEventHeader`） | 监听 `ON_ANY_ENEMY_DIE (3)`；按 `_enemy` 过滤指定敌人死亡 |
| **自定义与变量事件头（5）** | `OnCustomLevelEvent`（`LevelEventHeader`） | 监听 `CUSTOM (0)` 自定义事件字符串键 `_eventKey` |
| | `OnCustomLevelEventCharacterPtr`（`LevelEventHeader`） | 监听携带干员指针 `_characterPtr` 的自定义事件 |
| | `OnCustomLevelEventEnemyPtr`（`LevelEventHeader`） | 监听携带敌方实体指针 `enemyPtr` 的自定义事件 |
| | `OnCustomLevelEventEnemyPtrWithInteger`（`OnCustomLevelEventEnemyPtr`） | 额外输出键 `"integer"` 对应的整型参数 `integer` |
| | `OnTempValueChanged`（`ScriptEventHeader`） | 监听 `ON_BB_VARIABLE_CHANGE`；脚本变量 `_tempKey` 变化时输出 `_value` 与 `_oldValue` |
| **战局干预动作（5）** | `SummonEnemyWithRuntimeRoute`（`LevelScriptActionBase`） | 按 `_enemyKey`、`_motionMode` 与动态起终点坐标 `_startTile` / `_endTile` 直接召唤敌人 |
| | `ReWriteTileBuildableType`（`LevelScriptActionBase`） | 按 `_tiles` 批量改写地块的 `_buildableType` 或依据 `_restoreTileOptions` 还原 |
| | `WithDrawCharacter`（`LevelScriptActionBase`） | 强制撤退指定 ID（`_character`）的干员 |
| | `HideCard`（`LevelScriptActionBase`） | 隐藏指定 `_cardId` 以外的其他待部署手牌 |
| | `WinGame`（`LevelScriptActionBase`） | 无参数；直接触发关卡胜利判定 |
| **流程控制与变量（6）** | `IfElse`（`LevelScriptActionBase`） | 依 `_condition` 跳转至 `_onTrueID` 或 `_onFalseID` |
| | `Split2Action`（`LevelScriptActionBase`） | 通过游标压栈拆分 `_first` 与 `_second` 两路执行流 |
| | `WaitForSeconds`（`LevelScriptActionBase`） | 以定点数延迟 `_seconds` 秒挂起当前执行器 |
| | `ModifyTempValueFloat`（`LevelScriptActionBase`） | 修改 `_targetKey` 对应的浮点临时变量 |
| | `ModifyTempValueString`（`LevelScriptActionBase`） | 写入 `targetKey` 对应的字符串临时变量 `newValue` |
| | `LevelScriptTestNode`（`LevelScriptActionBase`） | 含 `testString` / `testFloat` / `testVector2` 的开发测试节点 |
| **算术与数据转换（6）** | `GetResultAdditionFloatWithFloat`（`LevelScriptActionBase`） | 浮点加法，结果写入 `_outputFloat` |
| | `GetResultMultiplyFloatWithFloat`（`LevelScriptActionBase`） | 浮点乘法，结果写入输出参数 |
| | `GetResultMultiplyIntWithInt`（`LevelScriptActionBase`） | 整型乘法，结果写入 `_outputInteger` |
| | `GetResultFloatLimitWithRange`（`LevelScriptActionBase`） | 将 `_inputFloat` 钳制于 `[_inputFloatLimitMin, _inputFloatLimitMax]` 范围 |
| | `SplitVector2`（`LevelScriptActionBase`） | 将 `inputVector2` 拆分为 `outputX` 与 `outputY` |
| | `TransformIntToFloat`（`LevelScriptActionBase`） | 将 `_inputInteger` 转为浮点 `_outputFloat` |
| **纯取值器 `PureGetter`（8）** | `GetEventParamInt`（`PureGetter<int>`） | 按 `key` 从当前 `EventParams` 读取整型事件参数 |
| | `GetCharacterBlockCnt`（`PureGetter<int>`） | 读取 `_characterPtr` 对应干员的当前阻挡数 |
| | `GetCurrentLevelId`（`PureGetter<string>`） | 读取当前关卡 ID |
| | `GetEnemyId`（`PureGetter<string>`） | 读取 `enemyPtr` 对应的敌人配置 ID |
| | `GetIndexFromStringListViaKey`（`PureGetter<int>`） | 在配置字符串列表 `_stringListName` 中查找 `_key` 下标 |
| | `GetIntegerFromListViaIndex`（`PureGetter<int>`） | 按 `_index` 从整型列表 `_integerListName` 取值 |
| | `GetTempValueFloat`（`PureGetter<float>`） | 读取临时变量浮点值 |
| | `GetTempValueInt`（`PureGetter<int>`） | 读取临时变量整型值 |

### 1.5 真实关卡实例：AT-P-1 与 AT-P-3 计分节点图

活动特殊关卡 **AT-P-1 起点（`level_act44side_sp01`）** 与 **AT-P-3 满弧闭环（`level_act44side_sp03`）** 展示了明文 JSON 节点图在真实玩法中的复用范式：两关各自通过 `LevelData` 区分场地配置（AT-P-1 上限 3 人、5 点目标生命、预置 2 个 `trap_252_pckstp` 与 15 个 `trap_253_boxnma`；AT-P-3 放宽为 6 人、3 点生命并改为左侧整排 4 个 `trap_252_pckstp`），而节点图资产仅更换顶层 `"key"`，完整复用同一套 **3 个事件头、15 个动作节点、14 个纯取值器** 的计分逻辑：

- **碰撞连击计分链（`eventKey = "collide_enemy"`，`OnCustomLevelEventEnemyPtrWithInteger`）**：
  1. `GetEnemyId` 从事件输出 `"0_enemyPtr"` 取敌人 ID，经 `GetIndexFromStringListViaKey`（查 `"enemy_key"`）与 `GetIntegerFromListViaIndex`（查 `"enemy_push_ymgpck_grade"`）得到基础分（`10`–`80`）；
  2. 将基础分与连击次数 `"0_integer"`（`GetEventParamInt`）经 `TransformIntToFloat` 转为浮点；
  3. 计算倍率 `Clamp(连击数 × push_ymgpck_add_grade_rate(0.1) + 1.0, min, push_ymgpck_add_max_grade_rate(2.0))`（经乘法、加法与 `GetResultFloatLimitWithRange` 封顶 2 倍）；
  4. 将 `基础分 × 限幅倍率` 累加至黑板变量 `"total_score"`，由 `ModifyTempValueFloat` 写回结束。
- **落坑计分链（`eventKey = "enemy_falldown"`，`OnCustomLevelEventEnemyPtr`）**：由 Buff 模板 `act44side_extra_mode_enemy_falldown` 触发，查 `"enemy_falldown_grade"` 表取高额落坑分（`100`–`800`）后转为浮点并直接累加至 `"total_score"`。
- **干员接触计分链（`eventKey = "touch_character"`，`OnCustomLevelEventCharacterPtr`）**：由 `GetCharacterBlockCnt` 读取目标干员当前阻挡数，与黑板常量 `character_grade (100)` 相乘后转为浮点累加至 `"total_score"`。

由于整条链路不含 `WaitForSeconds`，每次自定义事件触发都会在 `RaiseLevelEvent` 的当前调用栈内一次性同步算出并写回最新总分，随即便完成回收。

---

## 2. 战中演出与强战局干预（`Torappu.Battle.Opera`）

在大型主线 Boss 战与机制活动关中，经常会出现极具戏剧性的战局突变：屏幕暗转、镜头横移切换至全新半场、场上杂兵与装置被瞬间清扫而 Boss 得以保留、玩家干员自动撤退并大幅缩短再部署时间、原本封闭的地块随即解锁可部署，或者全场突发区域暴雪、震屏与色调变化。这类同时统筹镜头特效与强力战局规则改写的机制，由 **战中演出系统（`Torappu.Battle.Opera`）** 承载。

### 2.1 调度架构、互斥锁与非阻塞并发模型

演出配置以 Unity `ScriptableObject`（`OperaConfig`）形式绑定在 `LevelData.operaConfig` 上，内部包含若干按 `key` 索引的 `OperaCommand`（每个命令由 `OperaNode[]` 节点数组与总时长 `float duration` 组成）。运行时由挂载在 `BattleController.m_operaController`（`+0x1A0`）的 `OperaController` 负责驱动：

- **战前预收集后处理通道（`OperaController.Init`）**：开局初始化时加载全部 `OperaCommand`，遍历每个 `OperaNode.postProcessType` 做按位或聚合，提前告知 `CameraController` 开启所需的后处理掩码（如色彩分级、全屏滤镜）。
- **无 `OnTick` 与互斥忽略模型（`OperaController.PlayOpera`）**：`OperaController` **自身没有任何 `OnTick` 帧循环**，而是由波次动作 `ActionType.PLAY_OPERA (7)` 经 `Scheduler._DoPlayOpera` 主动触发。入口检查互斥锁 `m_isLocked`（`+0x18`）：**若上一段演出尚未到达 `duration` 完成解锁，新发起的 `PlayOpera` 调用会被直接静默忽略（不排队、不报错）**；若未找到匹配的 `key` 则直接返回且不加锁。
- **同步执行 + 阶段 6.1 协程解锁**：命中命令后，控制器记录透传参数 `m_param`（`+0x38`），**当帧同步遍历调用全部 `OperaNode.Execute()`** 并把各节点的 `OnCompleted` 回调收进列表，随即置位 `m_isLocked = true`，并通过 `AsyncUtil.InvokeFixedDelayGlobal` 启动延迟时间为 `cmd.duration` 的战斗协程（保存句柄于 `m_coroutine` `+0x20`）。该协程在 `BattleController.OnTick` **阶段 6.1 `CoroutineSimulator.SimulateTick()`** 推进，严格受逻辑暂停和倍速影响；计时到期后执行 `_Complete()`，依次回调各节点 `OnCompleted` 并复位 `m_isLocked = false`。
- **波次不阻塞（火后即忘并发）**：`Scheduler.<_DoPlayOpera>d__157.MoveNext` 在触发帧调用 `PlayOpera` 后，**当场同步执行动作完成回调 `cb(data)` 解除当前动作计数**，仅让出 1 个逻辑帧（`Yields.WaitForOneFixedFrame`）即结束协程，**不会阻塞波次去等待 `OperaCommand.duration` 结束**。`OperaController` 自身既不自动暂停战斗也不锁定自然回费，演出期间是否暂停或暂停刷怪完全取决于命令内部是否编排了对应节点。

### 2.2 核心战局干预 `OperaNode` 精确规则

演出系统中最直接影响实战决策与时间轴的 6 个战局干预节点，其底层规则如下：

1. **`KillAllEnemy`（按敌方等级掩码精准清场与跳过重生）**：
   - 遍历 `UnitManager.enemies`（`+0x20`），筛选有效且存活的 `Enemy`；
   - 若 `_checkEnemyLevelMask` 为真，读取 `enemy.data.levelType`（`NORMAL = 0`, `ELITE = 1`, `BOSS = 2`），校验 `((1 << levelType) & _enemyLevelMask) > 0`（`EnemyLevelMask`：`NORMAL = 1`, `ELITE = 2`, `BOSS = 4`, `ALL = 7`），因此可精确做到“清杂留 Boss”；
   - 对命中敌人直接调用 **`Entity.Suicide(enemy, noSource: true, skipReborn: true)`**：无击杀来源归因、**绕过常规伤害管线（不受减伤或无敌等伤害修饰拦截），且强制跳过重生与多阶段复活转换**；
   - 清场循环结束后，若 `_finishCurrentWave == true`，调用 `Scheduler.FinishCurrentWave(alsoFinishFinalEnemies: false)`，仅清空当前波次阻塞敌表 `m_managedWaveEnemies`（保留终局追踪列表 `m_managedFinalEnemies`）以放行下一波次。
2. **`KillAllCharacter`（三类分流静默强撤、缩减再部署与返费规则）**：
   - **倒序遍历** `UnitManager.allUnits`（`+0x10`），筛选 `Character` 后按职业 `ProfessionCategory` 分流处理：装置（`TRAP = 256`，受 `_killTrap` 控制）、召唤物（`TOKEN = 128`，受 `_killToken` 控制）与常规干员（受 `_killCharacter` 控制）；
   - 当命中常规干员且 `_respawnTimeDecByRatio == true` 时，从 `BattleController.GetDeck(0)` 查找对应手牌，写入键 `"respawn_time"` 与比例系数 `_respawnTimeDecRatio`（如 `-0.8`），经 `RuntimeRespawnTimeModifier.CreateRuntimeModifier(bb, isRatio: true)` 包装为 `CardBuff` 挂至手牌，实时按比例缩减该干员的本次再部署时间；
   - 所有命中单位统一调用 **`Character.Withdraw(switchToDeadState: false, force: _forceWithdraw, manual: false, logAutoWithdraw: false)`**：
     - 仅 `_forceWithdraw == true` 时绕过不可撤退标记（`withdrawable`）；
     - 退场原因为静默撤退（`Entity.FinishReason.SILENT_WITHDRAW = 6`），不进入死亡态、不记录手操/自动撤退日志；
     - **不绕过撤退返费与事件派发（实机 `16-16` 已证）**：照常派发脚本事件 `ON_ANY_CHARACTER_WITHDRAW (2)`，并对 `allowWithdrawGainCost == true` 的常规干员严格按 `Floor(cost * withdrawGainCostRatio)` 返还部署费用（实机在主线 `16-16` `move_camera` 触发 `KillAllCharacter` 录得：常规干员 50% 向下取整，如砾 `7 → +3`、玫兰莎 `15 → +7`、能天使 `14 → +7`、凯尔希 `20 → +10`；冲锋手风笛 100% 返还 `13 → +13`；召唤物 Mon3tr 与 11 个关卡装置均为 `+0` DP；且 `_respawnTimeDecRatio = -0.8` 仅缩减干员再部署时间 `18s → 3.6s` / `70s → 14.0s`，不作用于召唤物 Mon3tr 的 `25.0s`）。
3. **`RewriteTileOptionsInArea`（跳过路径校验的即时区域改图）**：
   - 遍历全图筛出落入 `[_min, _max]` 矩形网格内的地块；`_restoreOptions == true` 时调用 `Tile.RestoreOptions` 还原初始属性，否则仅覆写 `buildableType` 并调用 `Tile.TryUpdateOptions(tile, ref newOptions, keepCurrentPassableMask: true, ignoreBlockAnyRoutes: true, keepCurrentBuildableType: false)`；
   - **跳过路线连通校验**：显式传入 `ignoreBlockAnyRoutes = true` 使 `TryUpdateOptions` 完全跳过 `Map.CheckAllRoutesReachable` 校验且不触发失败回滚；
   - **逐格即时刷新且不驱逐既有单位**：节点循环外未启用批量地块更新事务，逐格改写并刷新寻路流场；同时既不扫描也不主动撤退/驱逐地块上已经站立的干员或正在通行的敌人（因此封锁半场时通常需搭配 `KillAllCharacter` 或区域清场 Buff 使用）。
4. **`PauseGame`**：以 `_pauseKey`（`Consts.BattlePauseKey`）与 `_isPause` 调用 `BattleController.SetPaused`，接入多源暂停开关并派发 `BattleEvent.ON_PAUSE_TOGGLED (17)`。
5. **`SetSpawnEnemyAllowance`**：直接改写 `Scheduler.allowSummonSpawnEnemy`（`+0x110`），用于清场前后临时拦截或恢复波次与召唤刷怪。
6. **`CreateBuffInArea`**：遍历 `UnitManager.allUnits`（**不做敌我阵营或职业过滤**），凡 `aliveOrDying` 且坐标落入矩形区域 `[_min, _max]` 的单位均被调用 `Entity.AddBuff(..., source: null)` 挂上指定 `BuffData`。

### 2.3 全量 21 个 `OperaNode` 分类编目

`Torappu.Battle.Opera` 共定义 21 个具体演出节点类（均继承自含 `_preDelay` 与 `postProcessType` 的抽象基类 `OperaNode`）：

| 类别（数量） | 节点类名 | 关键序列化参数与作用 |
|---|---|---|
| **Common 战局干预（6）** | `PauseGame` | `_pauseKey`、`_isPause`；按暂停键开关全局逻辑暂停 |
| | `SetSpawnEnemyAllowance` | `_isEnableSpawnEnemy`；开关 `Scheduler` 刷怪/召唤放行标志 |
| | `TriggerEnvSystemOpera` | `_envKey`；向全局环境系统（`GlobalEnvSystem`）触发演出事件 |
| | `KillAllEnemy` | `_finishCurrentWave`、`_checkEnemyLevelMask`、`_enemyLevelMask`；按敌级掩码清场并跳过重生 |
| | `KillAllNeutral` | 无额外字段；清除场上全部中立单位 |
| | `KillAllCharacter` | `_killCharacter`、`_respawnTimeDecByRatio`、`_respawnTimeDecRatio`、`_killTrap`、`_killToken`、`_forceWithdraw`；分流静默撤退与缩减再部署 |
| **Tile 改图（1）** | `RewriteTileOptionsInArea` | `_min`、`_max`、`_buildableType`、`_restoreOptions`；区域改写或还原地块可部署性（跳过连通校验） |
| **Buff 施加（2）** | `CreateBuffInArea` | `_min`、`_max`、`_buff`；对矩形区内全部存活/濒死单位施加 `BuffData`（不分敌我） |
| | `CreateBuffToCertainId` | `_id`、`_buff`；对指定配置 ID 的单位施加 `BuffData` |
| **Camera 运镜（2）** | `MoveCamera` | `_offset`；驱动镜头按三维偏移量平移至目标战区 |
| | `CameraShake` | `_duration`、`_strength`、`_vibrato`、`_randomness`；按方向强度与震频触发屏幕震动 |
| **Screen 后处理（1）** | `ColorGrading` | `_fadeInTime`、`_keepTime`、`_fadeOutTime`；控制相机色彩分级淡入、保持、淡出与结束还原 |
| **Audio 音效（2）** | `GlobalAudio` | `_signal`、`_position`；在指定世界坐标播放全局音频信号 |
| | `PlayAudio` | `_signal`；播放指定音频信号 |
| **Effect 特效控制（6）** | `PlayEffect` | `_effectKey`、`_holdByTile`、`_postProcessType`；播放通用特效（可选挂由地块持有） |
| | `PlayScreenEffect` | `_effectKey`、`_holdEffect`、`_needDelaySetBoolForEffect`、`_time`、`_key`、`_flag`；全屏特效，支持持久持有与延时改写 Animator 布尔值 |
| | `PlayCameraEffect` | `_effectKey`；播放挂载在相机空间的特效 |
| | `PlayMapEffect` | `_effectKey`、`_holdByTile`；播放地图空间特效 |
| | `FinishHoldEffectIfExist` | 无额外字段；结束 `BattleController.m_operaHoldEffect` 持久特效 |
| | `FinishTileHoldEffect` | `_effectKey`；结束地块上持有的指定演出特效 |
| **Act46Side 活动特化（1）** | `Act46SideCreateOrCleanMapEffect` | `_effectKey`、`_pos`、`_isClean`；在指定坐标创建或清除活动专属地图遮罩特效 |

### 2.4 典型真实关卡演出实例

- **16-16 示我以真（`level_main_16-15`，`OperaConfig = "main_16_boss2"`，绝境关 `level_hard_16-04` 同构复用）**：
  - 开局 `Wave[0]` 播放 `init`（`duration = 0.0`），通过 `RewriteTileOptionsInArea` 将右半场 `(0,15)..(7,29)` 全部锁定为 `NONE` 不可部署；
  - 进入转场 `Wave[1]` 播放 `move_camera`（`duration = 8.0`），10 个节点精准编排了完整的半场切换流程：
    1. `PlayScreenEffect("enemy_folchr_invincible_02")` 持久遮罩并在 `1.0s` 后触发 Animator 参数 `"End" = true`，配合 `0.0s` / `1.2s` 两段 `PlayAudio`；
    2. `0.25s` 同步触发 `MoveCamera(x = 22.0)` 横移镜头、`KillAllEnemy(ELITE_AND_NORMAL)` **保留 Boss 仅清杂兵**、`KillAllNeutral` 清中立单位，以及 `KillAllCharacter(_respawnTimeDecRatio = -0.8, _forceWithdraw = true)` 将全场干员、召唤物与装置静默强撤并**缩减 80% 再部署时间**（常规干员同步返费）；
    3. `0.25s` 封锁左半场 `(0,0)..(7,14)`，`0.85s` 恢复右半场 `(0,15)..(7,29)` 原始可部署性，`5.0s` 调用 `FinishHoldEffectIfExist` 结束持久遮罩，随后 `Wave[2]` 经 `ACTIVATE_PREDEFINED` 激活右半场预置刷怪点。
- **OS-10 耶拉冈德在上（`level_act46side_10`）**：开局 `init`（`duration = 3.0`）封锁右侧并生成 `map_V067_mask_01` 遮罩；`Wave[3]` 的 `move_camera_1`（`duration = 5.0`）右移镜头至 `x = 12.5`，恢复右侧地块并清遮罩，同时用 `CreateBuffInArea` 对旧左区 `(0,0)..(8,7)` 施加携带 `respawn_time = -1.0` 的清场 Buff `env_act46side[clean]` 再封锁地块与挂上 `map_V067_mask_02`；`Wave[5]` 的 `move_camera_2` 镜头回移 `x = 10.5` 恢复中场并封锁左右双侧。
- **BP-9 文明的壁垒（`level_act34side_09`）**：`kill_all`（`duration = 0.1`）展示了防刷怪插队的标准安全清场模板：`SetSpawnEnemyAllowance(false)` → 城防炮特效与音效 → `KillAllEnemy(ALL)` → `SetSpawnEnemyAllowance(true)`。
- **JT8-3 昂首，足践烈焰（`level_main_08-17`）**：在波次中多次穿插 `blast_effect_x` / `blast_effect_y`（`duration = 3.0`），组合方向性 `CameraShake`（水平强震 `(0.09, 0.025, 0)` / 垂直强震 `(0.025, 0.075, 0)`，`vibrato = 50`）、`ColorGrading`（淡入 `0.6s` / 保持 `0.3s` / 淡出 `2.0s`）与 `GlobalAudio`，在不暂停战斗逻辑的前提下完成高强度全屏反馈。

---

## 3. 战中对话、剧情阻断与教学拦截（`Dialog`、`Timeline` 与教学桥）

在主线关键战役、教学关卡与生息演算中，战斗过程常会穿插气泡提示、聚焦干员的战中对话、选项分支、全镜头接管的动画过场以及强制引导部署与技能释放的教学步骤。这套体系由 **`Torappu.Battle.Dialog`**（管理战中 AVG 指令树、波次前/中/后阻断与锁费暂停）、**`Torappu.Battle.Timeline`**（管理 Unity `PlayableDirector` 过场与 `AVGPlugin` 战场单位隐显）以及 **`BattleTutorialCommandPostChecker`**（桥接教学 AVG 指令与战斗地块/输入约束）协同实现。

### 3.1 波次钩子、对话触发与代理回放跳过

`DialogController` 挂载于 `BattleController.m_dialogController`（`+0x1C0`），在 `BattleController.OnTick` **阶段 6 开始前**执行 `DialogController.OnTick(FP)`，同时作为波次插件（实现 `Scheduler.IWavePlugin`）挂入波次调度器，覆盖三类触发入口：

- **战前与战后波次阻塞**：`WaveBeforeBattle` 与 `WaveAfterBattle` 协程在主波次开打前与全波次结束后执行，按 `subIndex` 查找 `m_beforeBattleSignals` / `m_afterBattleSignals` 中的剧本信号并等待对话完成才放行后续流程；
- **波次中实时触发**：由波次动作 `ActionType.DIALOG (11)`（`Scheduler._DoDialog`）或技能动作节点 `Nodes.RaiseDialogue` 调用进入（与之相对，轻量气泡或剧院式全屏 AVG 演出由 `ActionType.STORY (2)` 触发）。

**代理指挥跳过机制**精确落在 `DialogController.<WaveBeforeBattle>d__96.MoveNext` 的状态 `0` 入口：

- 当检测到 `BattleController.instance.get_isAutoReplayOn() != 0`（代理指挥开启）时，协程**直接返回 `false` 立即结束**，既不加载剧本文本，也不阻塞 `Scheduler`；
- 非代理模式下，若查到对应 `subIndex` 的战前信号，则置位 `m_currentSignal` 并调用 `_DoStartSignal(BattleDialogType.BEFORE /* 1 */)`，随后以 `WaitUntil` 挂起波次直至对话彻底关闭，再回调当前模式插件的 `OnBeforeBattleWaveEnd(subIndex)`。

**剧本加载与收尾时序**：

1. **启动（`_DoStartSignal`）**：先查 `m_signalHook`（`+0x90`）检查信号重定向 → 经 `ResourceRouter.GetStoryPath` 与 `DirectAssetLoader.Load<TextAsset>` 同步加载类 AVG 方括号指令明文脚本 → 由 `AVGParser.TryParse` 解析并随即卸载文本资产 → 回调模式插件 `OnSignalStart` → 重置 `BattleStoryTree` 并经 `_ConstructJumpToDic` 预构建选项跳转表（`_DoCheckCond` 支持 `!`、`||`、`&&` 谓词表达式）→ 触发 `onSignalStart(BattleDialogParam)` 交由 `UIController.SwitchToDialogState` 切入对话态。
2. **结束（`<EndDialog>d__63.MoveNext`）**：等待收尾条件满足后，依次回调模式插件 `OnDialogEnd`、释放 `m_assetLoader`、若当前 `!BattleController.isPaused` 则调用 `SetTimeScale_DialogControllerOnly` 恢复时间缩放、触发 `onSignalEnd` 退出对话 UI 态，最后遍历 `UnitManager.allUnits` 将所有单位的 `isDialogTarget` 标记复位为 `false`。

### 3.2 暂停、锁费与倍速控制的精确挂载点

战中对话对 HUD、战斗倍速、自然回费与逻辑暂停的控制**全部集中在 `UIDialogueState.OnEnter`（`0xB693C0`）与 `UIDialogueState.OnExit`（`0xB69670`）中成对完成**，不同对话类型（`BattleDialogType`：`BEFORE = 1`、`REACT = 2`、`AFTER = 3`）的生效规则差异明确：

| 控制项 | 进入对话态（`UIDialogueState.OnEnter`） | 退出对话态（`UIDialogueState.OnExit`） |
|---|---|---|
| **常规战斗 HUD** | 调用 `UIController.PrepareHideForDialog()` 隐藏常规战斗界面 | 调用 `UIController.RestoreHideForDialog()` 恢复常规界面 |
| **战斗倍速** | 缓存当前倍速至 `m_cachedSpeedLevel (+0x34)`，强行切至 **`SpeedLevel.STANDARD (1)`（1x）** | 从 `m_cachedSpeedLevel (+0x34)` 精确还原对话前倍速 |
| **自然回费锁定** | **全类型无条件锁定**：调用 `BattleController.LockCostIncreasement(true, CostLockReason.DIALOG_SHOW /* 1 */)` | 配对解锁：`LockCostIncreasement(false, CostLockReason.DIALOG_SHOW /* 1 */)` |
| **全局逻辑暂停** | **仅当 `type == BattleDialogType.REACT (2)`** 时调用 `SetPaused(true, BattlePauseKey.DIALOG_STATE /* 6 */)`；`BEFORE` 与 `AFTER` 不挂起暂停 | 仅当 `type == REACT (2)` 时配对解除 `BattlePauseKey.DIALOG_STATE (6)` |

此外，剧本中的 `[timescale]` 指令与 `EndDialog` 均通过专用入口 **`BattleController.SetTimeScale_DialogControllerOnly`** 修改时间流速：该函数内部先判断 **`!BattleController.isPaused`**，仅在未暂停时才写入 `timeScale`；若当前处于 `REACT` 对话暂停态（`DIALOG_STATE` 生效中），该调用会被直接忽略，避免破坏暂停态的零时间流。

在指令层，`DialogConsts` 提供通用指令（如 `dialog`、`character`、`camerafocusto`、`camerascale`、`resetcamera`、`summonenemy`、`summontrap`、`move`、`playanim`、`withdraw`、`executeactionarray`、`decision`、`predicate`、`uioperation`、`timescale`、`camerashake`、`entertouristmode` 等），并由模式插件（`DialogSandboxPlugin` / `DialogSandboxV3Plugin` / `DialogSandboxV3BuildPlugin`）扩展生息演算专属指令（如 `foginview`、`save`、`additem`、`orderrift`、`sandboxv3summontrap`、`sandboxv3openshop` 等）。

### 3.3 `Timeline` 与 `AVGPlugin` 过场单位隐显机制

当关卡需要脱离常规斜视角、由精细的关键帧轨道接管镜头与演员演出时，引擎由 `BattleController._TryCreateTimelineController` 创建 `TimelineController`（挂载 Unity `PlayableDirector` 与轨道资源 `TransformTrack`、`CameraTrack`、`AVGMarker` / `MarkerReceiver`），并通过插件 **`AVGPlugin`** 在时间轴节点上直接复用战中 AVG 执行器。

为了避免过场演出期间战场上的既有干员、敌人、血条或朝向箭头穿帮，`AVGPlugin` 设计了基于 24 字节快照结构体 **`AvgUnitVisualSnapshot`** 的无损隐藏与精确恢复机制：

1. **捕获与隐藏（`_CaptureAndHideAllBattleUnits`）**：入口首先幂等调用 `_RestoreAvgHiddenUnits()`（防止连续触发两段过场导致原始视觉快照被“已隐藏”状态覆盖丢失），随后正序遍历 `UnitManager.allUnits`，调用 `_CaptureAndHideSingleUnit` 记录每个单位的原始状态至 `m_avgUnitSnapshots`（`+0x60`），并经 `_ApplyAvgTimelineUnitHide(unit, true)` 隐藏模型、常驻特效、阴影、迷雾 UI 与朝向指示器。
2. **精确还原（`_RestoreAvgHiddenUnits`）**：过场停止或销毁时，遍历 `m_avgUnitSnapshots` 锁定有效 `ObjectPtr<Unit>`，按以下快照字段逐项还原并清空快照表：

| 快照偏移 | 字段名与类型 | 恢复逻辑 |
|---:|---|---|
| `+0x00`..`+0x0F` | `ObjectPtr<Unit> unit` | `Lock()` 取出有效 `Unit` 引用并校验非空 |
| `+0x10` | `bool shouldRenderFlag` | 还原 `Entity.shouldRenderFlag`、`Unit.EnableVisualPart`、`EnableHoldEffect`、`EnableShadow` |
| `+0x11` | `bool enemyFogHideUIFlag` | 当 `unit is Enemy` 时还原 `Enemy.fogHideUIFlag` |
| `+0x12` / `+0x13` | `bool dirIndicatorWired` / `dirIndicatorActive` | `dirIndicatorWired` 为真且为 `Character` 时，按 `dirIndicatorActive` 恢复 `directionIndicator` 显隐 |

### 3.4 教学命令拦截桥（`BattlePluginExternalHost` 与 `BattleTutorialCommandPostChecker`）

`BattleController.m_externalPluginHost`（`0x210`）持有实现 `IBattleModule` 的 `BattlePluginExternalHost`，负责在战局生命周期内将教学剧情驱动（`Torappu.AVG`）与战斗操作约束桥接起来：

- **注册与注销**：`OnGameInit`（`0x753980`）初始化内部的 `BattleTutorialCommandPostChecker`（实现 `ICommandPostChecker`），并调用 `AVGController.RegisterCommandPostChecker`（`0x4230970`）写入 `m_commandPostCheckerMap`；战斗结束或重置时在 `OnGameOver`（`0x753B30`）与 `OnGameReset`（`0x753C40`）中自动注销清理。
- **6 个教学命令拦截键**：`GenPostCheckers`（`0x756DC0`）在 `m_postSignalCheckers` 中注册 6 个固定信号键：

| 命令 / 信号键 | 绑定校验回调（RVA） | 约束目标 |
|---|---|---|
| `"char_info"` | `_PostCharacterInfo` (`0x757660`) | 锁定干员详情面板与选中状态 |
| `"put_down"` | `_PostPutDown` (`0x7580B0`) | 常规部署干员与目标地块约束 |
| `"signal_auto_chess_battle_place_on_battlefield"` | `_PostPutDown` (`0x7580B0`) | 自走棋玩法布阵放置约束 |
| `"signal_auto_chess_battle_equip_on_character"` | `_PostPutDown` (`0x7580B0`) | 自走棋玩法向干员装配约束 |
| `"use_skill"` | `_PostUseSkill` (`0x7581C0`) | 引导与等待干员开启技能 |
| `"exit_char_menu"` | `_PostExitCharacterMenu` (`0x757960`) | 引导与等待退出干员操作菜单 |

- **`_PostPutDown` 逻辑/UI 联动与 3 秒超时兜底**：
  1. `_PostPutDown`（`0x7580B0`）校验 `AVGTutorialPanel` 非空后，依次执行 `_PostPutDownCharIdCheck`（`0x757C30`）与 `_PostPutDownPosCheck`（`0x757E60`）。
  2. 当指令限定目标地块时，经 `AppendTileBuildableChecker`（`0x756C30`）向地图注入 `PutDownTutorialTileBuildableChecker`（实现 `ITileBuildableChecker`），仅放行 `(m_tileX, m_tileY)` 坐标的部署判定；指令完成（`OnCommandFinished` `0x7570B0`）或跳过剧情（`OnStorySkipped` `0x7572C0`）时经 `RemoveTileBuildableChecker`（`0x757480`）卸载。
  3. UI 层由 `UIController` 将 `AVGBattleTutorialPlugin` 注册给 `AVGTutorialPanel`，对齐手牌槽位（`cardIndex`）与地图格坐标（`tileX`/`tileY`）并开启 `_inputBlocker` / `_inputPartialBlockers` 阻断非目标区域输入。
  4. 为防止极端情况导致教学步骤卡死，校验器内置 3 秒超时兜底 `OnPostCheckDelayFallback`（`0x757140`，`DEFAULT_DELAY = 3`）。
- **与 `IGameMode.HookPlayerOp_*` 的分工**：模式层拦截（`HookPlayerOp_Spawn` / `HookPlayerOp_Withdraw` / `HookPlayerOp_TrigSkill`）位于 `PlayerOperationQueue._DoExecuteOperation` 逻辑执行管线内，用于实施玩法规则限制；而 `BattleTutorialCommandPostChecker` 面向教学 AVG 脚本状态机，联合地块可部署检查器、UI 遮罩与 `BattleController.OnTutorialCommand` / `UIController.RaiseTutorialSignal` 完成“引导指定操作 + 等待信号推进脚本”的交互闭环。

### 3.5 典型真实关卡剧情与过场实例

- **14-10 自光辉中奔涌（`level_main_14-09`）**：单波次内密集串联全部战中剧情原语——先以 `DIALOG (11)` 聚焦 `(3,4)` 预置干员 `char_157_dagda#1` 对话并 `[resetCamera]`，随后穿插 `STORY (2)` 顶部轻量气泡 `[PopupDialog]`、激活预置机关 `trap_158_lrsteam#1` 与 `PLAY_OPERA` 震屏（`main_14_shake`），再由 `DIALOG` 聚焦 `(10,5)` 推进之王与 `(10,4)` 号角、通过 `WITHDRAW_PREDEFINED` 与 `ACTIVATE_PREDEFINED` 切换推进之王站位，最后以含 `[theater(mode=true)]` 的 `STORY` 切入全屏剧院式 AVG 演出。
- **15-19 直至，此刻（`level_main_15-17`）**：`Wave[0].Frag[0]` 按时间轴编排 4 次 `DIALOG`、9 次 `STORY` 与 6 次 `ACTIVATE_PREDEFINED` 精英干员小队增援，并在 `PreDelay = 120.0` 处通过 `ActionType.BATTLE_EVENTS (9)` 派发事件 `"battle_event_prts_error"`——由环境系统预制体 `env_v060_mainline15_prtsctrl` 的 `_prtsErrorBattleEvent` 字段承接，拉起异常界面演出；同时复用全局 `dialogue_command_holder.asset` 提供的 `stop_sp_recovery` / `recover_sp_recovery` 动作指令，在对话演出中精确启停场上单位的技力自然回复。
- **生息演算过场（`sandbox_2` / `sandbox_1`）与 0-1 对照**：`dialog_sandbox_2_main2_7_op` 在剧本文本中直接写入 `[entertouristmode(timelineName="sandbox_v3_camera_03")]`，拉起 `PlayableDirector` + `TimelineController` + `AVGPlugin` 播放 60fps 三段式相机轨道过场；`dialog_sandbox_1_tr03_op` 与 `dialog_xb2smy_end` 则展示了在战中脚本内通过 `[summontrap]`、`[summonenemy]`、`[foginview]`、`[uioperation]` 与 `[executeactionarray]` 直接驱动单位技能与战场视野的完整能力（对照教学关 0-1 `level_main_00-01` 仅使用 `ActionType.STORY` 弹出可跳过气泡 `[PopupDialog]`）。

> **跨模块事件总线与全局黑板衔接**：战中演出、对话与脚本触发往往依赖全局事件广播与频道键值同步；完整的 65 项 `BattleEvent`（`0`–`64`）、`BattleEventCenter` 双池 `+10000` 偏移隔离以及 7 频道 `BattleGlobalBlackboard` 读写机制已独立归档至 [全局事件总线与全局黑板](../engine/event-bus-and-blackboard.md)。

---

## 4. 核心字段偏移与参考源码索引

### 4.1 核心类与结构体字段偏移（`2.8.01` `dump.cs`）

| 类 / 结构体 | 偏移 | 类型、字段名与语义 |
|---|---:|---|
| `BattleController` | `+0x1A0` / `+0x1A8` | `OperaController m_operaController` / `ObjectPtr<Effect> m_operaHoldEffect` |
| `BattleController` | `+0x1C0` | `DialogController m_dialogController`（战中对话与波次插件控制器） |
| `BattleController` | `+0x1E0` / `+0x1E8` / `+0x1F0` | `m_levelScriptManager` / `m_actionExecutorManager` / `m_levelScriptEventManager` |
| `BattleController` | `+0x210` / `+0x2A8` | `BattlePluginExternalHost m_externalPluginHost` / `bool m_isAutoReplayOn` |
| `LevelScriptManager` | `+0x10`..`+0x38` | 6 个核心对象池（`ActionContext` / `ActionExecutor` / `EventActionTrigger` / `LevelScriptRuntime` / `EventParams` / `Tracer`） |
| `LevelScriptManager` | `+0x40` / `+0x48` / `+0x50` | `levelScriptRuntimeMap` / `gatheredLevelScriptKeys` / `levelScriptDataMap` |
| `LevelScriptRuntime` | `+0x18`..`+0x40` | `nodeMap` / `headerMap` / `actionMap` / `getterMap` / `triggerList` / `actionContext` |
| `LevelScriptEventManager` | `+0x10` / `+0x18` / `+0x20` | `m_levelScriptEventTriggerDict` / `m_levelEventTriggerDict` / `m_eventActionExecutingList` |
| `ActionExecutor` | `+0x38` / `+0x40` | `List<int> m_cursorStack` / `List<bool> m_previousExecuteResultStack` |
| `ActionExecutor` | `+0x60` / `+0x61` / `+0x68` / `+0x78` | `isStarted` / `isFinished` / `FP timer` / `FP executeTimeStamp` |
| `ActionExecutor` | `+0x88` / `+0x89` / `+0x8C` / `+0x98` | `ticking` / `ticked` / `int m_executionSafer`（上限 `1024`） / `m_isActive` |
| `EventActionTrigger` | `+0xA8` | `ActionHeader header`（继承 `ActionExecutor`，绑定入口事件头） |
| `OperaController` | `+0x10` / `+0x18` / `+0x20` / `+0x30` / `+0x38` | `m_commands` / `bool m_isLocked` / `CoroutineId m_coroutine` / `m_nodesOnCompletedCallback` / `m_param` |
| `KillAllEnemy` | `+0x18` / `+0x19` / `+0x1C` | `bool _finishCurrentWave` / `bool _checkEnemyLevelMask` / `EnemyLevelMask _enemyLevelMask` |
| `KillAllCharacter` | `+0x18`..`+0x22` | `_killCharacter` / `_respawnTimeDecByRatio` / `float _respawnTimeDecRatio` / `_killTrap` / `_killToken` / `_forceWithdraw` |
| `RewriteTileOptionsInArea` | `+0x18`..`+0x2C` | `GridPosition _min` / `_max` / `BuildableType _buildableType` / `bool _restoreOptions` |
| `DialogController` | `+0x30` / `+0x38` / `+0x40` / `+0x48` | `onSignalStart` / `onSignalEnd` / `m_beforeBattleSignals` / `m_afterBattleSignals` |
| `DialogController` | `+0x70` / `+0x90` / `+0xA8` | `BattleStoryTree m_storyTree` / `m_signalHook` / `Plugin m_modePlugin` |
| `UIDialogueState` | `+0x34` / `+0x38` | `SpeedLevel m_cachedSpeedLevel` / `m_cachedMaxCostOffset` |
| `TimelineController` | `+0x20` / `+0x28` / `+0x30` / `+0x38` | `_playableDirector` / `_timelineRoot` / `_offsetObj` / `TimelinePlugin plugin` |
| `AVGPlugin.AvgUnitVisualSnapshot` | `+0x00`..`+0x13` | `ObjectPtr<Unit> unit` / `shouldRenderFlag` / `enemyFogHideUIFlag` / `dirIndicatorWired` / `dirIndicatorActive` |

### 4.2 参考源码索引

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1.1 | `LevelScriptManager::LoadAndInitLevelScript` (`0xD74460`)<br>`LevelScriptManager::OnInit` (`0xD74830`) / `OnRelease` (`0xD74EC0`)<br>`LevelScriptManager::Setup` (`0xD75090`) / `TryGetLevelScript` (`0xD75240`)<br>`LevelScriptUtils::LoadLevelScript` (`0xB78090`) / `ParseLevelScriptData` (`0xB78330`) | 五路收集脚本键、同步加载明文 JSON 解析后立即卸载与对象池实例化 |
| §1.2 | `LevelScriptEventManager::RegisterTriggerFromLevelScript` (`0xD72840`)<br>`LevelScriptEventManager::RaiseLevelEvent` (`0xD720C0`)<br>`LevelScriptEventManager::RaiseScriptEvent` (`0xD72480`)<br>`LevelScriptEventManager::OnTick` (`0xD71F80`)<br>`LevelScriptEventManager::_EventActionSequenceThreadLogicTick` (`0xD73B80`)<br>`EventActionTrigger::TryInvoke` (`0xD67D60` / `0xD67E00`) | 双路事件注册、广播/定向（`"receiver"`）同步首帧派发与挂起续推 |
| §1.3–§1.4 | `ActionExecutorManager::Tick` (`0xD54C60`) / `Run` (`0xD54950` / `0xD546B0`)<br>`ActionExecutor::TryToInvoke` (`0xD55D30`)<br>`ActionExecutor::_DoLogicTick` (`0xD56900`)<br>`ActionExecutor::Dispose` (`0xD54F20`) / `FinishExecution` (`0xD54F70`)<br>`ActionContext::_DoParamBind` (`0xD53D50`) | 重入与同帧去重、`SAFER_MAX_COUNT = 1024` 退让、游标栈分支、定点数延时与参数静态绑定 |
| §2.1 | `OperaController::Init` (`0xB63620`)<br>`OperaController::PlayOpera` (`0xB639E0`) / `_Complete` (`0xB63D30`)<br>`AsyncUtil::InvokeFixedDelayGlobal` (`0x682220`)<br>`Scheduler::_DoPlayOpera` (`0x9AC690`)<br>`Scheduler::<_DoPlayOpera>d__157::MoveNext` (`0x9C0E80`) | 后处理掩码预聚合、`m_isLocked` 静默互斥、阶段 6.1 协程解锁与 1 逻辑帧非阻塞放行 |
| §2.2 | `KillAllEnemy::DoExecute` (`0xBBE1C0`) / `Entity::Suicide` (`0x741B30`)<br>`Scheduler::FinishCurrentWave` (`0x9A4BF0`)<br>`KillAllCharacter::DoExecute` (`0xBBDC10`) / `Character::Withdraw` (`0xAC4750`)<br>`RewriteTileOptionsInArea::DoExecute` (`0xBC0450`) / `Tile::TryUpdateOptions` (`0x91D650`)<br>`PauseGame::DoExecute` (`0xBBED50`) / `BattleController::SetPaused` (`0x668310`)<br>`SetSpawnEnemyAllowance::DoExecute` (`0xBC08A0`)<br>`CreateBuffInArea::DoExecute` (`0xBB6900`) / `Entity::AddBuff` (`0x732CB0`) | 留 Boss 清杂跳过重生、静默强撤缩减再部署并保留返费、跳过连通校验改图、暂停/禁刷怪与区域全员 Buff |
| §3.1–§3.2 | `DialogController::OnTick` (`0xD498B0`) / `Scheduler::_DoDialog` (`0x9AC2D0`)<br>`DialogController::_DoStartSignal` (`0xD4B130`)<br>`DialogController::<EndDialog>d__63::MoveNext` (`0xD6A240`)<br>`DialogController::<WaveBeforeBattle>d__96::MoveNext` (`0xD6AE00`)<br>`DialogController::WaveAfterBattle` (`0xD6AB10`)<br>`BattleStoryTree::_ConstructJumpToDic` (`0xD470A0`) / `_DoCheckCond` (`0xD475B0`)<br>`UIController::SwitchToDialogState` (`0x137FE80`)<br>`UIDialogueState::OnEnter` (`0xB693C0`) / `OnExit` (`0xB69670`)<br>`BattleController::LockCostIncreasement` (`0x65F2B0`) / `BattleCostManager::LockCostIncreasement` (`0x6B7AC0`)<br>`BattleController::SetTimeScale_DialogControllerOnly` (`0x668910`) | 代理跳过战前对话、故事树谓词解析、`DIALOG_SHOW` 无条件锁费、`REACT` 条件暂停与倍速/时间缩放保护 |
| §3.3 | `BattleController::_TryCreateTimelineController` (`0x675AF0`)<br>`AVGPlugin::Play` (`0xD85540`)<br>`AVGPlugin::_CaptureAndHideAllBattleUnits` (`0xD85EB0`)<br>`AVGPlugin::_CaptureAndHideSingleUnit` (`0xD85FC0`) / `_ApplyAvgTimelineUnitHide` (`0xD85C90`)<br>`AVGPlugin::_RestoreAvgHiddenUnits` (`0xD895E0`) | `TimelineController` 创建、24 字节单位视觉快照幂等捕获隐藏与精确还原 |
| §3.4 | `BattlePluginExternalHost::OnGameInit` (`0x753980`) / `OnGameOver` (`0x753B30`) / `OnGameReset` (`0x753C40`)<br>`AVGController::RegisterCommandPostChecker` (`0x4230970`)<br>`BattleTutorialCommandPostChecker::GenPostCheckers` (`0x756DC0`)<br>`BattleTutorialCommandPostChecker::_PostCharacterInfo` (`0x757660`) / `_PostPutDown` (`0x7580B0`) / `_PostUseSkill` (`0x7581C0`) / `_PostExitCharacterMenu` (`0x757960`)<br>`BattleTutorialCommandPostChecker::_PostPutDownCharIdCheck` (`0x757C30`) / `_PostPutDownPosCheck` (`0x757E60`)<br>`BattleTutorialCommandPostChecker::AppendTileBuildableChecker` (`0x756C30`) / `RemoveTileBuildableChecker` (`0x757480`)<br>`BattleTutorialCommandPostChecker::OnCommandFinished` (`0x7570B0`) / `OnStorySkipped` (`0x7572C0`) / `OnPostCheckDelayFallback` (`0x757140`) | 教学命令拦截桥生命周期、6 个教学信号键注册、地块可部署锁装卸与 3 秒超时兜底 |
