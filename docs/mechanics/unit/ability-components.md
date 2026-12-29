# 能力组件与条件触发器

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[实体体系与单位状态机](./entity-and-states.md) · [天赋体系与模组装配](./talents-and-equips.md) · [Ability 桥接与敌方技能](./skill/execution-and-enemy.md) · [Buff 生命周期与 ActionNode](../status/buff-system.md) · [攻击范围与盲区视野](../targeting/range-and-vision.md) · [全量 ID 与名称速查表](../ID_LOOKUP.md)

在《明日方舟》的战斗框架中，干员天赋（`BasicTalent`）、主动技能（`BasicSkill`）、敌方技能（`EnemySkill`）与地图装置的底层执行，均由一套可组合的通用 `Ability` 能力组件驱动。除 [Ability 桥接与敌方技能](./skill/execution-and-enemy.md) 已介绍的施放协程外，本文系统涵盖条件开关引擎、空间监听体系、属性窃取、多段拆分与承伤分摊、复合能力路由组与光环/受击触发、高频基础攻疗/Buff/动作宿主类，以及挂载于同节点的 `AbilityStandard.Behaviour` 逻辑行为组件。

![通用能力组件与条件触发器体系概览](../diagrams/unit-ability-components.svg)

---

## 1. 条件开关被动引擎（`ToggleablePassiveBuffAbility` 与 30 类 `Checker`）

游戏内大量干员与 Boss 的被动效果都会随战局状态实时开启或关闭：例如森蚺阻挡敌人时才能回复技力、刻俄柏周围四格无友方时提升攻击与攻速、塔露拉半血以下触发一次永久强化、锏（Boss）脱离阻挡 3 秒后重新进入隐匿。这类效果统一由**条件开关被动引擎**承载。

### 1.1 架构、状态流转与派生变体

条件开关的核心组件为 `ToggleablePassiveBuffAbility`（[dump.cs](../assets/il2cpp/dump.cs) `L563122`，继承自 `PassiveBuffAbility`）。它自身不直接编写具体的判定规则，而是挂载**单个**条件检查器 `_checker`（`ToggleablePassiveBuffAbility.Checker`），由检查器监测条件并在状态变化时统一调用 `Checker.SetToggledInternal(value, force)`，转发至能力的 `_SetToggledInternal` 完成开关翻转。

其底层状态流转严格遵循以下边界：

1. **挂载初始化顺序与恢复时间窗初值（`DoAttach` → `OnAttached`）**：
   - `ToggleablePassiveBuffAbility.DoAttach`（`0xFFBB20`）在挂载时**并不读取初始条件，也不应用取反标记**，而是先将运行时开关 `m_toggled`（`0x160`）强制复位为 `false`，再调用基类 `Ability.DoAttach(owner)`（此时开关为关，不会提前挂上开启态被动 Buff）。
   - 真正的初始状态检测与事件注册延后至随后的 `OnAttached`（`0xFFBEF0`）执行：`checker.OnAttached()` 后先采样原始初值 `v = checker.CheckInitialToggled()`，并在 **`_isInverseToggle` 取反之前**即依原始 `v` 初始化 `m_nextActiveTime`（`0x168`）——`v == true` 写 `BattleController.fixedPlayTime`，`v == false` 写 `fixedPlayTime + (FP)checker.restoreDelay`；随后才调用 `_SetToggledInternal(v, force: true)`。因此若初始条件返回 `false`、同时启用 `_isInverseToggle == true` 且 `checker.restoreDelay > 0`，紧随其后的开启态 Buff 挂载会因 `m_nextActiveTime` 位于未来而被时间门控拦截。
2. **核心翻转入口与三轨 Buff 账本（`_SetToggledInternal` `0xFFC6B0` → `OnToggleChanged` `0xFFC260` → `AddPassiveBuffs` `0xFFB910`）**：
   - **入口先取反再判重**：先依据 `_isInverseToggle`（`0x151`）计算目标状态 `targetState = _isInverseToggle ? !value : value`；随后若 `!force && m_toggled == targetState`，立即短路返回 `false`。
   - **三轨账本与 `AddPassiveBuffs` 直接时间门控**：写入 `m_toggled = targetState` 后，先回调 `OnToggleChanged(targetState)`，再将 `m_nextActiveTime` 更新为 `fixedPlayTime + (FP)checker.restoreDelay`（即校验使用旧时间戳、写回新时间戳）。三类 Buff 分别走独立账本：
     - **开启态托管 `_buffs`（`0x138`）**：在 `AddPassiveBuffs`（`0xFFB910`）通过 `owner != null && m_toggled && !(BattleController.fixedPlayTime < m_nextActiveTime)` 三重门控后，由基类 `Ability.AddPassiveBuffs()` 记入 `Ability.m_passiveBuffUids`（`0x78`），随开关关闭（`ClearPassiveBuffs`）与 `DoDetach` 自动移除；
     - **开启态非托管 `_unmanagedBuffsWhenToggleOn`（`0x148`）**：同样受 `AddPassiveBuffs` 时间窗门控，通过后直接对宿主调用 `owner.AddBuff`，**不记入追踪账本**，不随开关关闭或 `DoDetach` 自动销毁；
     - **关闭态托管 `_buffsWhenToggleOff`（`0x158`）**：由 `m_toggleOffBuffs`（`0x170`）单独追踪，`_AddToggleOffBuffs`（`0xFFC320`）以 `m_toggleOffBuffs.IsNullOrEmpty()` 做幂等防重，在开关切回开启或 `DoDetach`（`0xFFBBA0`）时通过 `_ClearToggleOffBuffs` 移除。
   - **卸载翻转**：`OnDetached`（`0xFFC0E0`）若开启 `_setToggleFalseOnDetached`（`0x150`），会先调用 `_SetToggledInternal(false, force: true)`（同样经过 `_isInverseToggle` 取反），再通知 `checker.OnDetached()`。
3. **帧推进委托（`OnTick`，`0xFFC1A0`）**：能力自身的 `OnTick` 不校验 `m_nextActiveTime`，仅在调用 `AbilityStandard.OnTick` 后直接透传至 `checker.OnTick(deltaTime)`；开启态 Buff 的时间窗拦截直接在 `AddPassiveBuffs`（`0xFFB910`）中生效，具体何时重新尝试开启则由各 `Checker` 决定。

针对“全局只触发一次”与“单个条件同步驱动多个能力”的常见设计需求，引擎在 `ToggleablePassiveBuffAbility` 之上派生出 3 类变体：

| 派生类（行号） | 核心机制与边界 | 代表游戏实例 |
|---|---|---|
| **`ToggleableOnlyOncePassiveBuffAbility`**（`L562980`） | 完全覆写 `OnToggleChanged`（不调用基类），维护 `m_isTriggered` 与 `m_isTriggerFinished` 双标志：仅当经历“未触发时首次开启（`false → true`）”挂上 `_buffs`，并在**后续首次落回关闭（`true → false`）时**才清除 Buff 并永久锁死 `m_isTriggerFinished = true`。若开局一直为 `false` 不会提前锁死，也不处理关闭态与非托管开启态 Buff。 | **塔露拉**（`enemy_1503_talula`）半血以下触发一次阶段强化；**煌**（`char_017_huang`）天赋 1「紧急除颤」低血触发一次性回血与 7 秒锁血。 |
| **`ToggleablePassiveAbilityGroup`**（`L563008`） | 由单个 `Checker` 开关同步启停数组 `_abilities` 中的多个任意 `Ability` 实例，弥补基类单 `_checker` 仅管 Buff 的局限。 | **黍**（`char_2025_shu`）天赋 2「天有四时」：分别挂载两组职业数量检测，满足 ≥ 3 名不同职业或 ≥ 3 名相同职业时同步激活对应全队增益能力。 |
| **`ToggleablePassiveWrapperAbility`**（`L563245`） | 由单个 `Checker` 开关同步装卸数组 `_passiveAbilities` 中的多个被动型能力。 | 需随单一条件统一挂载/卸载多个独立被动组件的干员或活动机制。 |

> `ToggleablePassiveBuffAbility` 仅持有单个 `_checker` 引用，客户端中也不存在嵌套多个检查器的原生 `AND`/`OR` 容器；需要同时监听多项战斗行为时，统一通过下文 `AdvancedCompoundToggleChecker` 的多布尔字段实现。

### 1.2 30 类 `Checker` 全景与驱动方式

客户端全部 **30 类** `ToggleablePassiveBuffAbility.Checker` 直接子类按底层驱动方式划分为四大类：**纯事件驱动（4 类）**、**事件与帧轮询混合驱动（2 类）**、**仅初始化静态判定（1 类）**以及**纯 `OnTick` 轮询驱动（23 类，部分带降频计时器）**。

#### 事件驱动、混合驱动与静态判定（7 类）

| 检查器与驱动类型 | 关键配置参数与触发机制 | 典型干员 / Boss 实例 |
|---|---|---|
| `AbnormalFlagsToggleChecker`<br>（纯事件） | `_abnormalFlags`、`_abnormalCombos`、`_disableWhenAbnormalFlag`；监听异常标志与异常组合脏事件即时刷新 | **空构** S2 监测自身眩晕态；**深溟猎食者**在被眩晕/冻结/沉默/浮空时关闭闪避 |
| `AdjacentAllyToggleChecker`<br>（纯事件） | `_distanceType`（曼哈顿/方阵/攻击范围）、`_minManhattan`、`_professionMask`、`_checkType`、`_tags`；监听单位部署与退场回调 | **刻俄柏**天赋 2「独行长路」与**缄默德克萨斯** 1 模：曼哈顿距离 `< 2`（四周 4 格）无友方时触发攻速/攻击加成 |
| `ExistCertainCharacterToggleChecker`<br>（纯事件） | `_charKey`、`_chooseMyToken`、`_inverse`、`_minCnt`；监听单位出生与集结点重生统计场上特定干员或召唤物数量 | 依赖特定召唤物或同阵营角色在场时开启增益的天赋与技能 |
| `ProfessionCntToggleChecker`<br>（纯事件） | `_professionMask`、`_minCount`、`_checkMaxSameProfessionCount`、`_checkMaxDifferentProfessionCount`；监听干员在场变动 | **黑**天赋 2「交叉火力」（≥ 2 狙击）；**黍**天赋 2「天有四时」（双组 ≥ 3 同职业 / ≥ 3 不同职业） |
| `AdvancedCompoundToggleChecker`<br>（混合驱动） | 9 项战斗行为禁用开关 + `_disableDuringReborn` + `_restoreDelay`；事件回调立即关闭，每帧轮询状态并顺延恢复窗口 | **锏**（Boss）未阻挡隐匿与 3 秒延迟恢复；**卢西恩，“猩红血钻”**未阻挡闪避；**号角** 2 模未阻挡加攻速 |
| `BlockedToggleChecker`<br>（混合驱动，兼 `IBuffSource`） | `_blockMinCnt`、`_blockMaxCnt`、`_useBlockAsMin`、`_buffsToBlockee`；监听阻挡/集结点阻挡变更并每帧校核，支持双向挂 Buff | **森蚺**特性（阻挡 ≥ 1 回技力）与 S2（给被阻挡目标挂眩晕）；**老鲤**天赋 1「和气生财」（双向攻速增减） |
| `GameTagToggleChecker`<br>（静态初始化） | `_checkRoguelikeMode`；仅在 `LoadData` 与初始检查阶段判定当前关卡是否属于集成战略等特定模式，局内不轮询 | 仅在集成战略等特定模式中生效的干员天赋或专属模组效果 |

#### 纯 `OnTick` 轮询驱动（23 类）

| 检查器类别与类名 | 核心判定目标与轮询特征 | 典型实例 / 应用场景 |
|---|---|---|
| **血量与技力**<br>`HpRatioToggleChecker`<br>`SpRatioToggleChecker`<br>`SpSkillAvailableCntChecker` | 每帧监测生命值比例区间（支持 `<`/`<=`、`restoreDelay` 与单次锁存）、技能 SP 比例区间（支持等待攻击结束 `_waitForAttackFinished`）或充能技力可用次数（支持等待技能结束） | **塔露拉**半血强化、**煌**低血除颤、**达格达** 1 模半血以上加攻速；**极光**天赋 1「低温休憩」、**锏** 1 技能满技力切形态 |
| **地形与范围**<br>`AdjacentTileToggleChecker`<br>`RangeTileToggleChecker`<br>`RootTileBuildableMaskToggleChecker` | 检查相对偏移格或范围格内的地形高度/可部署属性（`_useTick` 可选每帧或仅初始化）、范围选择器内目标数，或宿主脚下地块的高级可部署掩码 | **灰毫**天赋 1「炮术研习」（检查前后左右 4 格是否为低地可部署地块）；地形条件触发型模组与机关 |
| **属性与状态**<br>`AttributeChecker`<br>`AttributeOrderInAllCharsToggleChecker`<br>`CharacterBlockModeToggleChecker`<br>`EnemyOnTileCenterChecker`<br>`EnemyStatusToggleChecker`<br>`TargetValidatorToggleChecker` | 监测宿主实时属性阈值、全队按属性/生命排序的前 `_num` 位（按 `_tickInterval` 降频）、干员可阻挡运动模式、敌人距格中心距离、敌人是否自主移动（含 `restoreDelay`）或通用 `TargetValidator` 合法性 | 依赖全队最高/最低属性排序的联动天赋、敌方静止蓄力/移动切换被动与通用标签过滤条件 |
| **Buff 持有（10 帧降频）**<br>`FilterBuffToggleChecker`<br>`FilterBuffCountFitToggleChecker` | 内置 `PeriodicTicker` 按常量 `TOGGLE_CHECKER_TICK = 10` 帧间隔轮询，检查宿主是否持有（或排除）指定 `buffKey`，或持有 Buff 集合数量是否落在区间内 | 依据层数标记或特定状态存在与否动态启停的衍生被动 |
| **费用、生命点与标签**<br>`CostToggleChecker`<br>`GameCostToggleChecker`<br>`LifePointToggleChecker`<br>`RoguelikeModeLifePointToggleChecker`<br>`MapTagToggleChecker` | 每帧检查当前部署费用区间、全局费用上限、关卡目标生命值（蓝门血量）、集成战略目标生命值/满血状态，或关卡地图标签 `_oneOfTags` | **假日威龙陈（水陈）**天赋 2「假日余韵」与**锡兰**天赋 1（命中 `"water"` 标签）；**海沫**天赋 1（命中 `"rogue_mizuki"`） |
| **模式与活动专用**<br>`Act27SideChecker`<br>`SandboxV3BuildElectricChecker`<br>`SandboxV3WeatherToggleChecker`<br>`AirSupportReachExitChecker` | 每帧查询潮汐/阵营机制侧、生息演算供电网络与天气 ID（支持 `_toggleOnce` 锁存），或空降支援抵达撤离点状态 | 特定活动机制地块加成、生息演算电力/天气响应及空降支援单位 |

### 1.3 复合条件与阻挡双向联动

在 30 类检查器中，两类混合驱动检查器的底层边界最为关键：

- **`AdvancedCompoundToggleChecker` 的 OR 禁用与顺延恢复（`0xFEA720`）**：
  - 凡勾选的禁用条件之间均为**逻辑 OR**——任意一项成立即立即关闭开关，仅当所有勾选条件同时解除后才允许恢复。
  - 攻击造成伤害（`_OnOutputDamage`）、输出治疗（`_OnOutputHeal`）、受到伤害（`_OnTakeDamage`）与被施加修饰器（`_OnAppliedModifier`）由事件回调瞬时触发关闭；其余状态在 `OnTick` 中按固定顺序轮询：`isInRebornState`（`_disableDuringReborn`）→ `isInCombat`（`_disableWhenBlocked`）→ `isInAttackState` → `isInCombatState` → `isMovingBySelf`。
  - **顺延计时与重生短路**：除重生外，只要禁用条件持续成立且当前已处于关闭态（`SetToggledInternal(false, false)` 返回 `false`），每帧都会调用 `UpdateNextActiveTime()` 把 `m_nextActiveTime` 推后至“当前帧 + `restoreDelay`”。因此如**锏（Boss）**的 `_restoreDelay = 3.0` 是从**脱离阻挡的最后一个逻辑帧**起算 3 秒，而非首次被阻挡时起算。相对地，`_disableDuringReborn` 在宿主重生且开关已关闭时会直接短路返回，不再顺延 `m_nextActiveTime`。
- **`BlockedToggleChecker` 的双向 Buff 挂载（`0xFED800`）**：
  - 除根据阻挡人数控制宿主自身的 `_buffs`（如**森蚺**阻挡 ≥ 1 时开启 `sp_recovery`、**老鲤**阻挡时自身攻速 `+15`）外，该检查器还实现 `IBuffSource` 并持有 `_buffsToBlockee` 与 `m_blockeeBuffList`（`0x40`）。
  - 阻挡关系变化时，`_UpdateBlockeeBuffs` 按宿主实体类型分流（干员走 `_UpdateCharacterBlockeeBuffs`，敌方走 `_UpdateEnemyBlockeeBuffs`），动态为每个被阻挡者同步挂上或撤销减益 Buff（如**森蚺** 2 技能将 `_blockMinCnt = _blockMaxCnt = 0`，专靠 `_buffsToBlockee` 对被阻挡敌人施加眩晕；**老鲤**天赋 1 同步令被阻挡敌人攻速 `-15`）。

---

## 2. 空间监听体系（`AttachListenerToTileAbility` 与 `BattleAttackRangeController`）

当战斗机制需要在地图地块上挂载持续效果（如黍的良田、烛煌的炽热地表、圣聆初雪的多级积雪），或实时追踪干员攻击范围变化并实现跨干员范围共享（如司霆惊蛰落雷、予愿安洁莉娜起飞重构范围、蕾缪安 2 模共享队友射程）时，客户端分别由**地块附着监听**与**动态攻击范围监听**两套空间系统支撑。

### 2.1 地块附着监听（`AttachListenerToTileAbility` 与 `ITileListener`）

地图上的每一个 `Tile` 都持有监听列表 `m_listeners`（`0x108`），对外提供 `Tile.AddListener`（`0x915D30`）、`Tile.RemoveListener`（`0x91C180`）与 `Tile.ContainsListener`（`0x9170A0`）。任意实现 `ITileListener` 接口的对象都会在三种地块事件发生时收到回调：`OnLocatedCharacterUpdate(Character)`（干员/召唤物落位、退场或状态更新）、`OnEntityEnter(Entity)`（实体进入该格）与 `OnEntityLeave(Entity)`（实体离开该格）。

技能与天赋侧通过 `AttachListenerToTileAbility`（继承自 `CastOnTileAbility`）向目标地块批量附着监听器、管理持续时间并复用共享地块特效：

1. **附着与叠加去重（`AttachToTile`，`0xF88600`）**：
   - 先将输出参数 `newTile` 置为 `false`，若配置了 `selector` 则执行 `selector.ValidateTile(tile)` 过滤非法地块。
   - 随后查询计数表 `m_tileCastedStatus`（`0x288`）：
     - **重复施放于已监听地块**：仅将施放次数加 1 并钳制在上限 `m_maxCastedTimes`（默认常量 `100000`），**不重复调用 `Tile.AddListener`、`listener.AddTile` 或 `listener.OnRefresh`**；
     - **首次附着于新地块**：标记 `newTile = true` 并写入次数 `1`，遍历同节点收集的 `m_listeners` 严格按 **`Tile.AddListener(listener)` → `listener.AddTile(tile)` → `listener.OnRefresh(tile)`** 顺序完成注册与首帧状态同步，随后触发 `DoEmitAudioSignalForSpellOn()`。
   - 无论首次还是重复附着，都会以最新累计次数回调 `listener.OnCasted(tile, times)`；若存在限时（`m_attachDuration > 0`），则初始化或重置该格的独立定时器 `m_tileTimers[tile]`，最后经 `_HoldCastedEffectOnTile` 申请或升级共享地块特效（可按 `castedTimeThreshold` 切换不同等级特效）。
2. **到期批量回收与严格解绑顺序（`OnTick` `0xF89EC0` → `RemoveTileListener` `0xF8A410`）**：
   - `OnTick` 仅在 `m_attachDuration > 0` 且存在活跃定时器时推进每个 `PeriodicTimer`，将到期地块先收集进 `m_expiredTilesCache`（`0x2C8`），枚举结束后再统一逐格调用 `RemoveTileListener`，避免遍历字典期间修改容器。
   - `RemoveTileListener` 的清理顺序与注册严格相反：**先调用 `listener.RemoveTile(tile)`，再调用 `Tile.RemoveListener(listener)`**，确保监听器先在内部完成 Buff 清理再脱离地块回调；随后移除计数与定时器，播放退场特效并调用 `SharedEffectHandle.Release()` 释放共享特效句柄，若有结束音效则在 `tile.worldPosition` 处播放信号 `"ON_CUSTOM_TRIGGER"`。

挂载在 `AttachListenerToTileAbility` 下的抽象组件 `AttachableTileListener` 共有 4 个具体实现：`BuffToCharacterTileListener`（给地块干员挂 Buff）、`BuffToEnemyTileListener`（常规敌人进出格挂 Buff）、`ConveyorEnemyTileListener`（向格内实体叠加传送带矢量速度），以及专用于解决多格/大体型敌人问题的 **`BuffToOccupiedEnemyTileListener`**。

#### 多格占格计数防重与防误删（`BuffToOccupiedEnemyTileListener._ShiftOccupy`，`0x109A290`）

当大片相邻地块都挂有监听，或敌人拥有较大碰撞体同时横跨多个格子时，若单纯在 `OnEntityEnter` 挂 Buff、`OnEntityLeave` 清 Buff，就会导致敌人跨格移动时反复触发进格效果或踩着相邻格却提前丢失 Buff。`BuffToOccupiedEnemyTileListener` 通过按敌人 UID 建账的占格计数器 `m_occupyCnt`（`0x48`）彻底消除该问题：

- **下溢保护**：若 `enemy == null || delta == 0 || enemy.uid == 0`，或 `delta < 0 && prevCnt <= 0`，直接返回防止计数变负；更新后若 `newCnt <= 0` 则移除条目并归零。
- **边沿状态机（`0 ↔ +`）**：
  - `prevCnt == 0 && newCnt > 0`（首次踩入任意一格监听地块）：施加 `_buffsWhenEnemyEnter`；
  - `prevCnt > 0 && newCnt > 0`（跨格移动但仍占至少 1 格）：什么也不做，既不重复挂入，也不提前清除；
  - `prevCnt > 0 && newCnt == 0`（离开最后 1 格监听地块）：严格区分**敌人主动走离**与**地块监听被移除/超时销毁**两条路径：
    - `tileRemoved == false`（敌人自行离开）：若启用 `_clearEnterBuffWhenEnemyLeave` 则清除进格 Buff，并施加 `_buffsWhenEnemyLeave`；
    - **`tileRemoved == true`（地块监听移除或超时到期）**：若启用 `_clearBuffWhenTileListenerRemoved` 则清除包含离格 Buff 在内的全部追踪 Buff，否则按 `_clearEnterBuffWhenEnemyLeave` 仅清除进格 Buff，且**不会触发 `_buffsWhenEnemyLeave`**。

#### 派生能力与代表性游戏实例

- **黍（`char_2025_shu`）**：天赋 1「百谷长青」通过 `AttachListenerToTileAbility` + `BuffToCharacterTileListener` 向良田地块上的友方提供回血与庇护；3 技能「离离枯荣」挂接 `BuffToEnemyTileListener`，在敌人离开良田格时通过 `_buffsWhenEnemyLeave` 触发传送回溯。
- **烛煌（`char_1040_blaze2`）**：2 技能「沸血燎原」在同一个地块监听能力下同时挂载 `BuffToCharacterTileListener` 与 `BuffToEnemyTileListener`，向站于灼烧格上的友方与敌方同步施加地块状态。
- **圣聆初雪（`char_1046_sbell2`）**：使用专用派生类 **`Sbell2AttachListenerToTileAbility`**（`L554333`）管理 1–5 级积雪，`castedTimeThreshold = 1..5` 分级切换积雪特效（`_dontCreateNewEffectWhenCastedTimesSame = 1` 且特效升级时触发音频），并双挂敌我监听器同步管理入格与撤除清理。
- **真言（`char_4204_mantra`）与 Boss 女妖河谷的拂哀菈（`enemy_1579_nstmom`）**：分别利用地面地块选择器与目标脚下地块选择器附着 `BuffToEnemyTileListener`（施加神经麻痹相关状态）和 `BuffToCharacterTileListener`（周期触发附着效果）。
- **租约池与区域裁剪派生**：`TimedTileLeaseAbility`（`L555137`）在 `RefreshLease`（`0xFB3E80`）中校验地块与时长后，委托容量上限 `MAX_CAPACITY = 128` 的 `TimedTileLeaseRegistry<Tile>` 管理租约续期与满额策略（`_rejectNewWhenFull` 决定拒绝新格或淘汰旧格），并刷新共享特效；`KingdomZoneAbility`（`L553283`）则支持按批次限制最大区域数 `_maxZoneCount`，裁剪旧区域时对跨区共享地块执行引用去重。

*(注：除能力附着外，场景环境系统 `EnvEnableBuffToTargetsOnTile`、魔导电路、迷雾隐藏区 `HiddenAreaTileListener`、地图挂件与地图常驻特效 `MapEffect` 也直接实现了 `ITileListener` 接口。)*

### 2.2 动态攻击范围监听（`BattleAttackRangeController` 与 6 类 `IRangeListener`）

战斗中干员的攻击范围可能因开启技能、切换形态、位移起飞或召唤物变化而实时改变。`BattleController.m_attackRangeController` 持有的 `BattleAttackRangeController`（`L427031`）集中维护全图在场干员的两张范围缓存表：

- `m_attackRangeTiles`（`0x10`）：每名存活干员当前的实际攻击范围地块集合（包含技能与天赋拓展）；
- `m_originAttackRangeTiles`（`0x18`）：每名存活干员的原始攻击范围地块集合。

其刷新与广播链路具有三项关键实现特征：

1. **全图初始化（`_Init`，`0x949820`）**：清空两张缓存表，遍历 `unitManager` 单位数组，对所有合法存活的 `Character` 调用 `_RefreshCharacterRangeTiles` 建立初始快照（出生、重生、退场与范围更新等事件订阅则在控制器构造阶段完成）。
2. **非短路按位或双刷（`_RefreshCharacterRangeTiles`，`0x94A310`）**：依次用 `character.attackRangeTiles` 与 `character.originAttackRangeTiles` 调用 `_CheckAndUpdateTiles` 对比增量，并以**按位或（`v9 | v10`，非短路）**合并返回值——即使当前攻击范围已经发生变化，也会强制继续刷新原始攻击范围缓存，确保两张表始终同步。
3. **去虚化分发（`_OnCharacterAttackRangeUpdate`，`0x949A40`）**：当任意干员格点集合实际发生改变时，遍历全局监听器列表 `m_rangeListeners`（`0x20`），并按运行时类型编号通过**去虚化 `switch`** 直接派发至全库全部 **6 类 `IRangeListener`**（未命中时回落接口虚表调用），传入变更干员与 `m_attackRangeTiles` 全图字典：

| `IRangeListener` 实现类（所属基类） | 监听职责与底层实现 | 代表游戏实例 |
|---|---|---|
| `Leizi2Talent1Ability`<br>（`AbstractBasicAttack`） | 订阅自身攻击范围变更，动态重算范围内各地块到宿主的曼哈顿距离桶 `m_distanceMap` 并驱动落雷弹道 | **司霆惊蛰**（`char_1043_leizi2`）天赋 1 |
| `SharedBlackboardGridRangeBehaviour`<br>（`AbilityStandard.Behaviour`） | 联动共享黑板中的行列坐标、朝向与启用键，支持按攻击范围更新同步重构动态外挂网格范围 | **予愿安洁莉娜**（`char_1015_aglna2`）起飞/位移后动态重构自身与 3 技能共享网格攻击范围 |
| `SharedCharacterRangeBehaviour`<br>（`AbilityStandard.Behaviour`） | 汇总满足筛选条件的友方干员攻击范围格点，原地去重后换算为相对宿主坐标写入自身范围数据 | **蕾缪安** 2 模（将指定阵营队友射程同步为自身光环生效格）；**国度**（`char_4246_dminon`）共享范围光环 |
| `RangeLineEffectEmitter`<br>（`AbstractEffectEmitter`） | 追踪干员实时攻击范围的外轮廓边界，动态生成与更新范围描边线特效 | **国度**范围边界描线特效 `dminon_range_line_01` 等 |
| `TileEffectFollowRangeBehaviour`<br>（`AbstractEffectEmitter`） | 追踪当前攻击范围格点增删，按格增量生成或回收地块循环特效 | 随攻击范围变化实时铺展或收缩的地块循环视觉效果 |
| `RespawnProjectileAuraBehaviour`<br>（`AuraHitBehaviour`） | 按来源干员唯一标识追踪宿主范围变动，动态调整弹道附属光环碰撞体 | 依赖宿主实时攻击范围的持续弹道光环 |

其中，玩家最常接触的“共享队友攻击范围”机制由 **`SharedCharacterRangeBehaviour._UpdateRangeData`（`0x10A6920`）** 完成：先根据 `_updateOriginTile` 决定汇总各友方的“当前实际攻击范围”还是“存活单位的原始攻击范围”，筛选通过 `_NeedContainsCharacterAttackRange` 的干员并合并格点；随后原地去重，将 `m_rangeData.direction` 对齐为 `owner.direction`，逐格计算相对网格偏移 `tile.gridPosition - owner.gridPosition` 写入 `m_rangeData.grids` 并调用 `m_rangeData.OnInit()` 完成范围刷新。

---

## 3. 属性窃取（`StealAttributeAbility`）

在游戏内，伊内丝偷取敌人攻击力与攻速、娜仁图亚同时偷取攻击与防御、隐德来希偷取生命上限、敌方乌萨斯战争术师偷取我方攻击力，均复用同一个通用能力类 **`StealAttributeAbility`**（`L568614`，继承自 `EmptyAbility`）。

### 3.1 双账本架构与乘区落点

属性窃取的核心难点在于同时追踪“每个敌人被偷了多少”和“宿主总共获得了多少”。`StealAttributeAbility` 在内部维护一套**双账本结构**：

- **目标分账本 `m_stealStatus`（`0x190`，`Dictionary<uint, StealAttributeBuff>`）**：以目标实体的 `instanceUid` 为键，记录挂在该目标身上的减益 Buff 句柄 `buff` 以及当前从该目标窃取到的累计值 `value`；另维护缓存队列 `m_stealCacheStatus`（`0x198`）供每帧巡检目标是否失效。
- **宿主汇总增益 `m_ownerStealBuff`（`0x1A0`）**：每次窃取或目标清算后调用 `_RefreshOwnerStatus`（`0x1053170`），经 `ownerStealBuff.TryUpdateAttributeModifier(_attributeType, _formulaType, (FP)value)` 将宿主累计窃取量写入指定属性槽与指定乘区。`_formulaType`（`0x13C`）直接对应属性计算公式的四层乘区：`ADDITION (0)`、`MULTIPLIER (1)`、`FINAL_ADDITION (2)`、`FINAL_SCALER (3)`——在绝大多数干员与敌人配置中，属性窃取均落于 **`FINAL_ADDITION (2)`（最终加算层）**，因此不会被常规百分比攻击/防御 Buff 再次放大。

### 3.2 施放窃取、单目标上限与保底 ≥ 1 钳制（`CastToTarget`，`0x10521E0`）

每次对目标触发窃取时，`CastToTarget` 按严格顺序执行四步结算：

1. **前置校验与黑板刷新**：确认宿主与目标均存活且 `_targetBuffKey` 非空；若启用 `_refreshStealValuesBeforeCast`（`0x15B`），先从黑板刷新单次窃取量与上限并同步宿主状态。
2. **单目标上限检查与旧账重铸**：查询 `m_stealStatus[target.uniqueId]`；若该目标已达到单目标窃取上限 `m_stealMaxValuePerTarget`（`0x16C`），直接返回 `false`。否则先从 `m_stealedTotalValue` 中扣除该目标旧的 `entry.value`，计算新值 `newVal = min(m_stealMaxValuePerTarget, entry.value + m_stealOnceValue)`，并**先移除旧记录、卸载该目标身上的旧窃取减益 Buff**。
3. **保底保留 ≥ 1.0 保护（`_keepTargetAttributeAtLeastOneAfterSteal`，`0x15A`）**：因为前一步已经先卸除了旧减益 Buff，此时读取 `curVal = (float)target.attributes.GetValue(_attributeType)` 得到的是目标未扣本次窃取前的实时属性。若开启了保底开关且 `curVal - newVal < 1.0f`，则将本次实际窃取量钳制为：
   $$\text{newVal} = \max\bigl(0.0,\ \text{curVal} - 1.0\bigr)$$
   从而严格保证目标该项属性至少保留 `1.0`，不会被偷成 `0` 或负数。
4. **入账与可选衍生绑定**：将 `newVal` 累加至 `m_stealedTotalValue`，写入黑板并给目标施加新的 `_targetBuffKey` 减益 Buff，登记至 `m_stealStatus` 与 `m_stealCacheStatus`；若开启 `_finishTargetBuffWhenInvalid`（`0x158`），则把目标减益 Buff 注册为 `m_ownerStealBuff` 的衍生 Buff（宿主增益结束或退场时连带结束目标减益）；最后调用 `_RefreshOwnerStatus()` 更新宿主面板。

### 3.3 比例上限的防滚雪球公式（`_RefreshStealValuesFromBlackboard`，`0x1053280`）

当能力未指定固定总上限 `_stealMaxBBKey`，而是配置了按宿主自身属性比例计算上限的 `_stealMaxScaleBBKey`（`0x150`）时，客户端在读取宿主实时属性 `ownerAttr = owner.attributes.GetValue(_attributeType)` 后，会主动扣减当前已生效的窃取增益：

$$m\_stealMaxValue = \Bigl(\text{ownerAttr} - \min\bigl(m\_stealedTotalValue,\ m\_stealMaxValue\bigr)\Bigr) \times \text{scale}$$

这一扣减确保“刚偷到手的属性”不会反过来抬高自己的窃取上限，从数学上杜绝了反复触发导致的滚雪球式二次放大。

### 3.4 目标死亡或失效时的清算规则（`TriggerByTarget` 与 `_VerifyCachedStatus`）

游戏内玩家常注意到：**伊内丝天赋 1 偷来的攻击力在敌人死后会立刻消失，但 2 技能偷来的攻速在敌人死后却能一直保留**。这一差异正由开关 `_finishOwnerBuffWhenTargetInvalid`（`0x159`）精确控制：

- 每帧 `OnTick` 调用 `_VerifyCachedStatus`（`0x1053830`）巡检 `m_stealCacheStatus`，一旦发现被偷目标指针失效或不再存活，即触发 `TriggerByTarget(target, buff)`（`0x1052E00`）并清空缓存列表；目标身上的减益 Buff 自然结束或被净化时同样回调 `TriggerByTarget`。
- `TriggerByTarget` 先校验 `m_stealStatus[target.uid]` 中记录的 Buff 引用与触发回调的 `targetBuff` 完全相等（防止已刷新替换的新 Buff 被旧 Buff 的结束回调误清），随后依据 `_finishOwnerBuffWhenTargetInvalid` 分流：
  - **为 `true`**：执行 `m_stealedTotalValue -= entry.value`，立即从宿主总增益中收回该目标贡献的数值；
  - **为 `false`**：跳过扣减，宿主继续保留已从该目标偷取到的属性；
  - 最后从 `m_stealStatus` 移除该目标、清理目标减益 Buff，并调用 `_RefreshOwnerStatus()` 刷新宿主属性。

| 单位与能力 | 窃取属性与乘区 | 数值配置（单次 / 上限） | 目标失效与保底策略 |
|---|---|---|---|
| **伊内丝** 天赋 1「影织」 | `ATK`（`FINAL_ADDITION`） | `100` / 每名目标独立窃取（黑板限时 5 秒） | `_finishOwnerBuffWhenTargetInvalid = 1`（目标死后立即收回攻击力） |
| **伊内丝** 2 技能「暗夜无明」 | `ATTACK_SPEED`（`FINAL_ADDITION`） | `+7` / 上限 `+70` | `_finishOwnerBuffWhenTargetInvalid = 0`（目标死后保留已偷攻速） |
| **娜仁图亚** 天赋 1「“我见，我得”」 | 双组件并挂：`ATK` + `DEF`（`FINAL_ADDITION`） | 攻 `27 / 270`；防 `21 / 210` | `_finishOwnerBuffWhenTargetInvalid = 0`（死后保留） |
| **隐德来希** 天赋 1「萃血」 | `MAX_HP`（`FINAL_ADDITION`） | `75` / 上限 `1350` | `_finishOwnerBuffWhenTargetInvalid = 0`（死后保留） |
| **乌萨斯战争术师**（敌方） | `ATK`（`FINAL_ADDITION`） | `50` / 上限 `2050` | **`_keepTargetAttributeAtLeastOneAfterSteal = 1`**（强制保留干员至少 `1` 点攻击力） |

---

## 4. 多段伤害拆分（`ModifierSplitter`）与受击承伤分摊（`DamageSplit*`）

游戏中有两类字面上都带“分伤/拆分”的机制，但它们发生在战斗管线的两端，底层由两套完全独立的代码体系实现：

| 对比维度 | 输出端多段拆分（`ModifierSplitter`） | 受击端承伤分摊（`Nodes.DamageSplit*`） |
|---|---|---|
| **发生阶段与挂载位置** | 攻击方施放阶段，由多段攻击能力或连线弹道勾选 `_splitDamage = true` 时在内部动态实例化 | 受击方结算阶段，配置在 Buff 模板 `ON_TAKE_DAMAGE` 动作节点流中 |
| **核心作用** | 将单次攻击的总伤害修饰器均分为多段打出，并抑制后续各段的受击 SP / 受击被动触发 | 将受击方所受伤害按比例转发给 Buff 来源或特定标记目标，配合 `DamageScale` 减免原受击者承伤 |
| **代表实例** | **猎蜂** / **砾**普攻连击、**潘乔·萨拉斯**连射、**乌萨斯战争术师**连线（注：实测**死芒** 2 技能连线两段均为 `ignoreForSp = false`，未启用 `_splitDamage = 1`） | **浊心斯卡蒂** 1 技能「同归殊途之吟」、Boss **“唤醒”** 伤害分摊 |

### 4.1 输出端多段拆分（`ModifierSplitter` 体系）

`ModifierSplitter`（`L427988`）并非直接挂在预制体上的 `MonoBehaviour`，而是由 `MultiMeleeAttack`（如**猎蜂**、**砾**的 2 连击普攻，`_additionalTimes = 1, _splitDamage = 1`）、`MultiRangedAttack`（如**潘乔·萨拉斯** 3 连射、**破片** 2 连射）、`MultiProjectileToTileAbility` 及开启 `_splitDamage = 1` 的 `LinkProjectile` / `LassoProjectile`（如**乌萨斯战争术师**连线）在开启 `_splitDamage` 时按段数 `splitTimes` 内部创建的策略对象（实机对照验证：**猎蜂/砾**普攻严格为第 1 段 `ignoreForSp = false`、第 2 段 `ignoreForSp = true`；而**陈**普攻二连、**死芒** 2 技能每 0.5s 双段法伤及**爱国者**一阶段 4 连击均不走 `_splitDamage = 1`，每段均为 `ignoreForSp = false`）。

其核心结算流程位于 `ModifierSplitter.BeforeApply(source, target, firstTouch, mainTarget)`（`0x9508E0`）：

1. **首击计算并缓存拆分修饰器**：首次对某目标命中（缓存 `m_cachedSplittedModifiers` 未命中）时，先通过原伤害节点 `m_damageNode.CreateDamageModifierWithMainTarget` 生成完整总伤修饰器，调用 `Modifier.Split(options.splitTimes)`（`0x953D60`）均分为单段修饰器，再调用子类实现的 `CreateModifierPair` 打包为 `(Modifier, Nodes.ApplyModifier)` 存入缓存：
   - **`MeleeModifierSplitter`（`0x950690`）**：近战多段按帧序串行结算，全目标复用同一个共享字段 `m_sharedSplittedNode`（`0x28`）；
   - **`RangedModifierSplitter`（`0x95C5D0`）**：远程多段弹道可能异步命中不同目标，因此为每个目标单独 `new Nodes.ApplyModifier()`，并在 `OnBeforeApply` / `OnAfterApply`（`0x95C830` / `0x95C7D0`）中临时替换和还原弹道动作表里的原 `ApplyDamage` 节点。
2. **抑制后续各段触发受击 SP 与受击被动（`ignoreForSp`）**：每次命中均检查 `firstTouch` 参数——**只要 `firstTouch == false`（即第 2 段及后续各段），代码强制写入 `mod.ignoreForSp = true`（`Modifier` 偏移 `0x38`）**。这一设计保证了拆分成多段的攻击不会让受击方回复多倍受击技力，也不会反复触发监听受击事件的被动能力（与第 5.3 节 `TriggerWhenTakenDamageAbility` 形成闭环）。

### 4.2 受击端承伤分摊（`Nodes.DamageSplit` 与 `Nodes.DamageSplitToBuffKeySources`）

玩家熟悉的“代为承伤”或“Boss 将伤害分摊给被标记干员”在底层由 `BuffTemplate` 的 `ON_TAKE_DAMAGE` 动作节点实现（完整动作节点体系另见 [Buff 生命周期与 ActionNode](../status/buff-system.md)）：

- **单来源代伤（`Nodes.DamageSplit`）**：典型如**浊心斯卡蒂** 1 技能「同归殊途之吟」，光环向范围内友方施加保护 Buff，在 `ON_TAKE_DAMAGE` 中先执行 `Nodes.DamageSplit`（`_targetType = BUFF_SOURCE`）把 50% 伤害转移给浊心斯卡蒂本体，再由同图节点减免原友方承伤。
- **多标记均摊（`Nodes.DamageSplitToBuffKeySources.Execute`，`0x1173D70`）**：典型如 **Boss“唤醒”**（`enemy_1531_bbrain`），先以 `Nodes.CheckIfDamageHasSharedFlags` 排除即死类伤害，再执行两遍遍历：
  1. 调用 `target.buffContainer.CollectBuffSourceByBuffKey_DISPOSE(_buffKey)` 收集所有持有指定标记（如 `mark_bbrain[damage_split_target]`）的来源实体，第一遍统计有效人数 `validCnt`（为 0 则直接中止）；
  2. 从黑板读取 `"damage_resistance"` 作为分摊比例 `ratio`，计算每名分摊目标承伤：
     $$\text{splitDmg} = \frac{\text{mod.value} \times \max(0,\ \text{ratio})}{\text{validCnt}}$$
  3. 第二遍向每名存活有效的分摊者调用 `_CreateSplitModifier(splitDmg, splitTarget)` 生成新修饰器并执行 `ApplyModifier`。新修饰器在 `Modifier.sharedFlagMask`（`0x3C`）中强制置位 **`SKIP_MODIFIER_EVENT (7)`**（位掩码值 `128`），跳过后续修饰器监听事件，**防止多个分摊 Buff 互相转发引发无限递归**。

> **关键边界**：无论是 `Nodes.DamageSplit` 还是 `Nodes.DamageSplitToBuffKeySources`，**分摊节点本身全程不扣减原受击者的 `snapshot.modifier.value`**。原受击者实际少吃的伤害（例如按 `1 - 0.5 = 50%` 承伤），由紧随其后的 `Nodes.DamageScale`（配置 `_isOneMinus = true` 读取同一黑板键 `damage_resistance`）独立完成。

---

## 5. 复合能力组、光环与受击触发

### 5.1 多路条件选择能力组（`AbilitySelectableGroup`）

许多干员的普攻或技能会根据阻挡状态、弹药余量、充能标记或范围内是否有敌人在多套动作之间自动切换。这类“多选一动态路由”由 **`AbilitySelectableGroup`**（`L563690`，实现 `IAlwaysTrigger`）及其连发爆发派生类 `BurstAttackGroup`（`L566083`）承担。

每个候选分支封装为一个 `AbilityConfigs` 条目（`_abilityConfigs` 数组），各自绑定独立的子能力 `_ability` 与必填索敌触发器 `_trigger`（`DoSetData` `0xFFF5B0` 无空检查地调用 `_trigger.Reset(owner, _ability)`），从而实现多套攻击逻辑与不同射程的无缝切换：

- **号角（`char_4039_horn`）3 槽位普攻切换**：`[0]` 阻挡近战（`BlockedSelector`，阻挡敌人时最优先）→ `[1]` 远程炮击（扩展攻击范围，未阻挡时远程炮击）→ `[2]` 脚下近战兜底（`0-1` 自身格，远程范围无敌但脚下有未阻挡敌人时回退近战）。
- **重岳 1 技能「冲盈」（`skchr_chyue_1`）**：`[0]` 无充能标记时普通一段击 → `[1]` 持有 `chyue_s_1_enhance_mark` 时自动切为三连击 `MultiMeleeAttack`。
- **莱伊（`char_4117_ray`）猎手装弹与射击**：3 个槽位均配 `HunterBulletTrigger`，依次匹配 `[0]` 常规有弹射击 → `[1]` 装填状态射击 → `[2]` 弹药耗尽时自动切入装填动作 `ReloadAnimatedAbility`。
- **攻疗多职能切换**：**玛露西尔** 1 技能按 `[0]` 有魔力强化攻击 → `[1]` 常规攻击 → `[2]` 治疗兜底排序；**凯尔希·思衡托** 2 技能则按 `[0]` 远程攻敌 → `[1]` 无敌转奶友方切换。

其底层调度、冷却与中断逻辑具有以下精确边界：

1. **顺序轮转与优先级扫描互斥（`_DoCastInternal`，`0x10006F0`）**：
   - 仅当未开启 `_selectAbilitySequentially`（`0x155`）、`_abilityConfigs` 为空或 `m_curAbilityIndex` 越界时，才进入从下标 `0` 开始的优先级扫描：**首个成功施放的子能力胜出**，将 `m_lastAbilityIndex` 与 `m_curAbilityIndex` 均写为命中下标 `i`，随后启动施放态并重置冷却。
   - 当 `_selectAbilitySequentially == true` 且游标 `m_curAbilityIndex` 在有效范围内时，**仅尝试当前槽位 `_abilityConfigs[m_curAbilityIndex]`**：成功则写 `m_lastAbilityIndex = m_curAbilityIndex` 并将游标步进至 `(m_curAbilityIndex + 1) % Length`；**若该槽位施放失败，则直接执行 `ClearFinishCallbackOnce()` 返回 `false`，既不回落至索引 `0` 扫描，也不推进游标**。
2. **游标前移波及的四处方法（实机已证永久死锁）**：
   - 顺序轮转模式在 `_DoCastInternal` 施放成功瞬间即将 `m_curAbilityIndex`（`0x164`）前移至下一槽位，导致以下 **4 个方法**在混用顺序轮转时均读取到下一槽位而非正在施放的 `m_lastAbilityIndex`（`0x168`）：
     - `_OnSubAbilityFinished`（`0x1000B80`）：当 `_finishByCbOnlyFromSubAbility`（`0x161`）为 `true` 时，仅比对 `ability == _abilityConfigs[m_curAbilityIndex].ability`；实机对号角普攻同时开启两项标志后，启动槽位 `[0]` 时 `m_curAbilityIndex` 立即推进为 `1`，`+32f` 后槽位 `[0]` 正常结束的回调因不匹配槽位 `[1]` 被直接丢弃，**父能力陷入永久 `isCasting = true` 死锁**（连续 267 帧无任何后续攻击，直至手动喂入从未施放的槽位 `[1]` 完成回调才立刻解锁；所幸实测现有干员预制体均将两项标志保持为 `false`）；
     - `_SyncCooldownOnCastStartByOption`（`0x1000CD0`，在 `ResetCooldown` 内联执行）：当 `_updateCooldownBySubAbilityCooldownDuringCasting`（`0x141`）为 `true` 时同步下一槽位的冷却；
     - `OnAttackTimeChanged`（`0xFFFBF0`）：在 `_updateCooldownBySubAbilityCooldownDuringCasting && isCasting` 时以 `m_curAbilityIndex` 槽位同步攻速；
     - `CheckAtPreCastPhase`（`0xFFF130`）：当 `_useCurAbCheckAtPreCastPhase`（`0x15F`）为 `true` 时查询 `m_curAbilityIndex` 槽位的前摇状态。
3. **首击切换与无条件全量中断（`_IsFirstAttack` `0x1000AB0` / `OnCastEnd` `0xFFFDA0`）**：
   - 开启 `_firstAttackIfAbilityChanged`（`0x15C`）时，`_IsFirstAttack` 在 `firstAttack || _selectAbilitySequentially || m_lastAbilityIndex != currentIndex` 任一成立时均传递 `firstAttack = true`（如切换近远形态后的首击）。
   - `OnCastEnd`（`0xFFFDA0`）先在 `_clearInternalCooldownWhenFinish`（默认 `true`）开启时清空全部子能力冷却；当 `reason == INTERRUPTED (1)` 时，**不设任何布尔开关门控，无条件遍历全部子能力调用 `InterruptIfNot()`**。

### 5.2 光环体系（`AuraAbility` 与 `GlobalAuraAbility`）

游戏内持续影响范围内或全图单位的效果主要由三类实现 `IAuraAbilityControl` 的光环能力驱动：

| 光环类型（行号） | 目标发现方式与周期 | `TargetValidator` 与核心过滤 | 离开 / 卸载清理与代表变体 |
|---|---|---|---|
| **`AuraAbility`**（`L557975`） | 依赖 `Rigidbody2D` + `Collider2D[]` 的 `OnTriggerEnter2D`（`0xFC5600`）/ `OnTriggerExit2D`（`0xFC5940`）经 `TrigOrQueueFixedEntityEvent` 按优先级 `1000`/`2000` 确定性排队；`DoAttach`（`0xFC4290`）脉冲开关碰撞体，辅以 `TargetEnterExitHandler` 按 `TRIGGER_TICK = 10` 帧清理失效目标 | `DoAttach` 调 `_targetValidator.SetData(owner, bb, ignoreTargetSide: true)`；进出均检同 `mapLayer`；**`_onlyAddBuffOnceForEachTarget`（`0x14E`）直接在 `VerifyTarget`（`0xFC6060`）内以 `m_targetHashSet`（`0x188`）判重并写入**（先于 `DealTargetTouched` `0xFC4140`）；`SelfOption.INCLUDE` 在 `DoAttach` 绕过物理直挂自身 | 出圈按 `_removeBuffWhenTargetLeave`（默认 `true`）剥离，卸载（`DoDetach` `0xFC4910`）按 `_removeBuffWhenAbilityDetached`（默认 `true`）剥离并清空 `m_targetHashSet`。派生含 `AuraAbilityRealCheck`、`FirstEnterAuraAbility`、`RandomAuraAbility`、`AuraWithHostAsSourceAbility` |
| **`CharacterNonPhysicsAuraAbility`**（`L558443`） | 不依赖物理碰撞器，订阅单位出生/退场/重生/攻击范围更新/地图层事件，并按 `TRIGGER_TICK = 30` 帧轮询 | 原生支持 `_useOwnerAttackRange` 直接复用干员攻击范围作为光环作用域 | 规避 Box2D 碰撞箱维护开销，适合随攻击范围动态伸缩的干员光环 |
| **`GlobalAuraAbility`**（`L558991`） | `DoAttach`（`0xFDA770`）全图首扫并订阅出生/重生/集结点切换/切层/显隐事件；**`OnTick`（`0xFDB720`）中 `TRIGGER_TICK = 30` 帧的 `_UpdateTargetMap`（`0xFDD270`）仅在 `BattleController.instance.isOnline` 联机时执行**，单机关卡靠事件驱动或 `_forceTick` 按 `_interval` 驱动 `_UpdateTargets`（`0xFDD620`） | `DoSetData`（`0xFDB1D0`）调 `_targetValidator.SetData(owner, bb, ignoreTargetSide: false)`；`VerityTarget`（`0xFDBB50`）无条件要求同 `mapLayer` 并支持 `_excludeReborningEntity`；`_selfOption` 仅特判 `EXCLUDE` | `_UpdateTargets` 阶段一倒序重检在圈目标并立即剥离失格者 Buff、阶段二全图 `DealTarget` 补录；`_ClearBuffs`（`0xFDBD70`）先快照防重入，支持 `_forceRemoveAllBuffsByKey` 按 `buffKey` 减层及 `_removeBuffIncludeReborning` 覆盖重生单位 |

> `AuraAbility`、`GlobalAuraAbility` 与 `ActiveBuffAbility` 均同时持有被动宿主 Buff `_passiveBuffs`（经 `Ability.m_passiveBuffUids` `0x78` 随挂载/卸载自动增删）与核心光环/主动 Buff `_buffs`（各自独立账本）。

### 5.3 受击触发被动（`TriggerWhenTakenDamageAbility`）

`TriggablePassiveAbility`（`L563443`）为事件触发类被动提供统一的 `_actions` / `_buffs` 执行桥 `OnTrigger()`（`0xFFD360`）。其高频子类 **`TriggerWhenTakenDamageAbility`**（`L563527`）在 `OnAttached`（`0xFFDAE0`）订阅宿主受击事件，回调入口 `_OnTakeDamage(object arg)`（`0xFFDCE0`）执行严格的**双重过滤门控**：

1. 将事件参数拆箱为 `Modifier` 后，校验 **`!mod.isCancelled`**（伤害未被取消或闪避免疫拦截）；
2. 同时校验 **`!mod.ignoreForSp`**（`Modifier` 偏移 `0x38` 必须为 `false`）。

只有两项均满足时才会转调 `OnTrigger()`（实机对雷蛇进行受控注入已证实：`ignoreForSp = false` 时 `SpController.OnTakeDamage` 与 `TriggerWhenTakenDamageAbility._OnTakeDamage` 各提供 `+1 SP` 共 `+2 SP`；`ignoreForSp = true` 时两者均严格返回 `+0 SP`）。这一校验直接与第 4.1 节 `ModifierSplitter.BeforeApply` 衔接：当敌人或干员使用勾选了 `_splitDamage` 的多段拆分攻击命中目标时，第 2 段及后续段因被强制置位 `ignoreForSp = true`，天然会被 `_OnTakeDamage` 过滤，确保单次多段拆分攻击至多只在首段接触（`firstTouch`）时触发一次受击被动。

### 5.4 其余复合能力路由组与限时包装器

除 `AbilitySelectableGroup` 外，引擎另提供 4 类控制流路由组（均直接继承 `AbilityStandard`，覆写 `CastToTarget`/`CastDirectly` 绕过基类 `_DoCast` 协程）与 1 类限时作用域包装器（`ActiveAbilityWrapper`，继承 `EasyToStartAbility` 走基类协程）：

| 能力组 / 包装器（行号） | 调度范式与冷却聚合 | 关键控制流与门控边界 | 收尾清 CD 与中断行为 |
|---|---|---|---|
| **`AbilityParallelGroup`**（`L556213`） | 并发拉起全部 `isReady` 子能力；`Awake`（`0xFB8AE0`）按 `ACTIVE > PASSIVE > NONE` 聚类别，冷却取全部 `ACTIVE` 子能力 **`Max`** | `CastToTarget`（`0xFB8ED0`）/`CastDirectly`（`0xFB8C40`）两遍遍历防竞态；默认 Wait-All，`_finishAllAbilitiesIfOneFinish` 开启后按 `_mainAbility` 切换 Wait-Any 或 Main-Finish | `OnCastEnd`（`0xFB9A00`）无条件清全部子 CD；`INTERRUPTED && _alsoInterruptSubAbilities` 中断全部 |
| **`AbilitySequenceGroup`**（`L556840`） | 0 帧同步顺序串联全部 `ACTIVE` 子能力；冷却默认对 `ACTIVE` 子能力 **`Sum`**（`_useLongestAbilityCooldown` 取 `Max`） | 跳过非 `ACTIVE` 子能力；支持 `_setDataExceptRedundance` 重复引用去重、`TARGET_DEAD` 优先中止与基于宿主 `owner` 的单节点条件自循环 | `OnCastEnd`（`0xFBE100`）无条件清全部子 CD；仅白名单 `_interruptableSubAbilityIndice` 内的当前步响应打断 |
| **`AbilityRandomGroup`**（`L556529`） | 5 级互斥策略单选分支；冷却取 `_abilities[_coolDownAbilityIndex].cooldown` | **无 `isReady` 预过滤，先抽后检、失败直接返回 `false` 不重抽**；`Reset`（`0xFBBBF0`）读黑板 `"random_range_num"` 截断候选池（权重模式除外） | `OnCastEnd`（`0xFBB720`）默认清子 CD 并按 `_alsoInterruptCurrentSubAbility` 中断全部；`InterruptIfNot`（`0xFBB510`）仅覆写最近记录指针 |
| **`AbilityFirstSucceedGroup`**（`L555961`） | 无外部 `TargetTrigger`，顺序试探 `0..N-1` 至首个 `isReady && Cast == true` 短路 | 勾选 `_fixAffectingAbilityParam` 时在 `_OnSubAbilityCasted`（`0xFB80E0`）以 `ResetButKeepProgress` 将组冷却动态对齐命中分支 | `OnCastEnd`（`0xFB7BC0`）默认清全部子 CD，按 `_alsoInterruptCurrentSubAbility` 中断全部 |
| **`ActiveAbilityWrapper`**（`L557385`） | 包装 `Ability[] _wrappedAbilities`，**从不调用子能力 `Cast`**；冷却与持续时长取 `m_lifeTime`（`_isInfinity` 或黑板 `_durationKey`/默认 `"duration"`） | `DoSetData`（`0xFC1F20`）原样透传 `options`（不拼接 `.{i+1}`）；`OnSpellStart`（`0xFC23F0`）批量 `Attach` 并重读 `m_lifeTime`、广播 `ON_SPELL_ON`，后摇等待 `m_lifeTime` | `OnCastEnd`（`0xFC22E0`）与 `StopAffect`（`0xFC25B0`）批量 `Detach` 全部子能力（不操作子 CD）；`_enableUpdateCooldown` 允许 `UpdateCooldown`（`0xFC2760`）热更新 `m_lifeTime` |

> 5 类路由组在 `DoSetData` 向子能力传递 `Ability.Options` 时，均拷贝调用方原始入参并重写 `signalId = "{0}.{i+1}"`，组自身的 `_metadata.blackboardPrefix` 不会向下剥离传导，每个子能力各自独立按自身前缀剥离。

各控制流组件的核心细节如下：

- **`AbilityParallelGroup` 两遍遍历与早停联动**：第一遍遍历累加 `sub.isReady` 数量至 `m_remainingJobCnt` 并快照至 `m_jobCntThisTime`；第二遍逐一派发，失败则 `--m_remainingJobCnt`，只要至少 1 路成功即进入施放态，避免首路同步完成触发提前结束。`_OnSubAbilityFinished`（`0xFB9FA0`）中，未开启 `_finishAllAbilitiesIfOneFinish` 时待 `m_remainingJobCnt <= 0` 触发 `FinishIfNot`；开启后若 `_mainAbility == null || _mainAbility == ability`，对所有仍在施放的同级子能力调用 `DoFinish(reason, resetCd)` 同步收口。`CheckAtPreCastPhase`（`0xFB9170`）在默认模式返回 `m_jobCntThisTime == m_remainingJobCnt`，早停模式在归零后委托 `_mainAbility`。
- **`AbilitySequenceGroup` 0 帧串联与宿主条件自循环**：`CastToTarget`（`0xFBD500`）/`CastDirectly`（`0xFBD320`）通过 `_MoveToNextActiveAbility`（`0xFBEA60`）跳过所有 `PASSIVE` 子能力并缓存目标快照；每步结束在 `_OnSubAbilityFinished`（`0xFBED10`）内 0 帧同步按顺序裁决：① `!_alwaysNext && reason != NORMAL_EXIT` 立即中止；② `_interruptIfTargetDead && !ValidAndAlive(m_cachedTarget)` **独立生效并以 `TARGET_DEAD (3)` 中止**（即使 `_alwaysNext == true`）；③ `_LoopValid`（`0xFBE850`）在 `_enableLoop` 开启时按 `_abilityLoopSettings` 校验 **`entry.validator.Validate(this.owner)`（校验对象为宿主而非目标）**，成立则保持 `m_currentIndex` 原地重放，否则递增游标；④ 推进至下一 `ACTIVE` 子能力（目标失效且开启 `_castToInputPosIfTargetInvalid` 时降级 `CastToInputPosition`，派发失败且开启 `_forceNextIfCastFail` 时递归跳过，否则以 `INTERRUPTED` 中止）。`CheckAtPreCastPhase`（`0xFBD7A0`）仅在第 0 步返回 `true`。
- **`AbilityRandomGroup` 5 级互斥抽取与无预过滤**：`DoSetData`（`0xFBAEC0`）在 `_isConfigurableProb` 开启时从黑板读取 `_probKeyList[i]`（空串回退 `"prob"`）**静态快照**生成 `m_probList`（后续 `UpdateBlackboard` 不会重建权重表）。`_GetAbilityInternal`（`0xFBBEB0`）消费全局确定性随机流 `BattleController.randomImp`，按严格 `if / else if` 互斥优先级路由：**① `_selectMethod == Loop (1)`**（`m_loopIndex` 初值 `0` 且先加 1 后取模，`N > 1` 时首次命中下标 `1`）→ **② `_isConfigurableProb`**（`_SelectAbilityForRandomWithConfigurableProb` `0xFBC3A0`，`UniformWithWeight` 且不受 `m_randomRangeNum` 截断）→ **③ `_selectAllAtLeastOnce`**（`_SelectAllAbilitiesAtLeastOnce` `0xFBC7D0`，无放回抽袋，袋空后全集重填）→ **④ `_diffFromLastOneIfNotFirst`**（`_SelectAbilityDifferentFromLastOne` `0xFBC090`，非首击排除上次命中）→ **⑤ 均匀随机**（`_SelectAbilityForRandom` `0xFBC5B0`，`Range(0, m_randomRangeNum)`）。`CastToTarget`（`0xFBAAA0`）/`CastDirectly`（`0xFBA900`）先抽取唯一子能力再检 `isReady`，未就绪或失败直接返回 `false` 且已消费随机/抽袋/轮询状态。另因 `Loop` 与抽袋模式不写入 `m_lastCastAbilitySinceFirstAttack`，打断全覆盖依赖 `OnCastEnd` 遍历全数组。
- **`AbilityFirstSucceedGroup` 与 `ActiveAbilityWrapper`**：前者在 `CastToTarget`（`0xFB7180`）/`CastDirectly`（`0xFB6FE0`）中仅凭子能力自身 `isReady` 与内部 `TargetSelector` 施放成败逐槽回退，勾选 `_fixAffectingAbilityParam` 时实时对齐命中槽位冷却。后者将一组被动/光环/条件开关等“挂载即生效”的子能力封成限时主动窗口：自身 `Attach` 时子能力保持休眠，进入 `OnSpellStart`（`0xFC23F0`）时批量 `Attach` 并在 `_GetLifeTime`（`0xFC2840`）解析的 `m_lifeTime` 期间维持挂载，结束于 `OnCastEnd`（`0xFC22E0`）或外部 `StopAffect`（`0xFC25B0`）的批量 `Detach`（同家族 `AnimatedAbilityWrapper` `L557519` 继承 `AbstractAnimatedAbility`，改由动画时长驱动挂载窗口）。

---

## 6. 高频基础能力类（攻防、治疗、Buff 与动作宿主）

干员普攻与技能的叶子节点绝大多数直接实例化或派生自两类高频基座：**攻防/治疗/地块投射类（8 类）**与**被动/主动 Buff、攻击附件与动作宿主类（7 类）**。

### 6.1 攻防、治疗与地块投射基类

| 能力类（继承自 / 行号） | 结算入口与黑板键 | 命中率掷骰 / 缓存面板 | 核心机制与关键边界 |
|---|---|---|---|
| **`AbstractBasicAttack`**<br>（`AbstractAnimatedAbility` / `L548185`） | 抽象；`_atkScaleKey`（默认 `"atk_scale"`）、`"ep_damage_ratio"` | **掷骰**（按主 `damageType` 判物/法） / 无缓存开关 | `MergeScale` 叠乘序列化 `_atkScale` 与黑板倍率；`m_damageNode` 仅指向主伤害节点，不覆盖 `extraDamageType` |
| **`MeleeAttack`**<br>（`AbstractBasicAttack` / `L548450`） | `GetEventActions(ON_SPELL_ON)`；新增 `"buff_prob"` | 继承掷骰 / 无 | `"buff_prob"` 按命中目标逐一纯随机掷骰；`_alwaysPutIncludeTargetFirst` 将存活主目标提至 `m_castTargets[0]` |
| **`MultiMeleeAttack`**<br>（`MeleeAttack` / `L548722`） | 同上；新增 `"times"`（总段数 → `times - 1`）、`"hit_interval"` | 继承掷骰 / 无 | `MultiEventListener(19)` 排队多段攻击帧；支持动态刷新 `"times"`（但不重建 `MeleeModifierSplitter`）与中途重选主目标 |
| **`RangedAttack`**<br>（`AbstractBasicAttack` / `L551148`） | `GetProjectileActions(ON_HIT_OBJECT)`；沿用基类键 | 继承掷骰 / `_useCachedAtkOnly` | 5 种 `ProjectileDestinationType`；空目标兜底发射后仍返回 `false`；维护 `m_projectiles` 等待失效与攻速透传 |
| **`MultiRangedAttack`**<br>（`RangedAttack` / `L550563`） | 同上；新增 `"times"`（直写 `_additionalTimes`）、`"hit_interval"` | 继承掷骰 / 继承缓存开关 | 4 级 `GetProjectileKey` 路由；次轮锁首轮坐标齐射或仅锁存活主目标；`_onlyFeedActionsToFirstOne` 限全局首颗弹道 |
| **`Heal`**<br>（`AbstractAnimatedAbility` / `L552383`） | `GetEventActions(ON_SPELL_ON)`；`"heal_scale"`、`"ep_heal_ratio"` | **不掷骰** / 无 | 无序列化默认倍率；`_hasNoActionNode` 同时跳过生命治疗与元素回复；`_applyEPHeal` 开启即建节点（无 `> 0` 门控） |
| **`RangedHeal`**<br>（`Heal` / `L552570`） | `GetProjectileActions(ON_HIT_OBJECT)`；沿用 `Heal` 键 | **不掷骰** / `_useCachedAtkOnly` | 追踪 `target.hitMountPoint` 且不追踪 `m_projectiles`；`_useCachedAtkOnly` 开启时 `NewHealNode` 未写 `m_healNode` 且不覆盖元素回复 |
| **`ProjectileToTileAbility`**<br>（`CastOnTileAbility` / `L554064`） | `GetProjectileActions(ON_HIT_OBJECT)`；`_atkScaleKey`、`"ep_damage_ratio"` | **不掷骰** / `_useCachedAtkOnly` | 直接以 `Tile` 为弹道终点；未覆写 `GeneratePurposeMask` 与 `OnAttackTimeChanged`；支持跨施放弹道顶替/保留与 5 参 `ApplyAtkScale` |

各基类关键管线与边界细节：

1. **`AbstractBasicAttack` 节点装配序与动态改伤边界**：
   - `DoSetData`（`0xF6E390`）以 `BattleUtil.MergeScale` 将 `_atkScale` 与黑板 `_atkScaleKey`（默认 `"atk_scale"`）**叠乘**为基线 `m_atkScale`（`0x230`），用 `"ep_damage_ratio"` 覆盖 `m_epDamageRatio`（`0x238`）。`m_actions` 严格按 **① 可选 `extraDamageType` 伤害节点 + `AlwaysNext` → ② 主 `damageType` 伤害节点 → ③ 可选 `AlwaysNext` + `ApplyElementDamage`（仅 `m_elementDamageType != NONE && m_epDamageRatio > 0`）** 顺序装配。
   - 因 `CreateDamageNode` 每次调用都覆写 `m_damageNode`（`0x200`），最终 **`m_damageNode` 仅指向主伤害节点**；因此运行期的 `ApplyAtkScale`（`0xF6DD10`）、`ReplaceDamageNode`（`0xF6EBE0`）及 `ModifierSplitter` 均只作用于主伤害，不影响 `extraDamageType`。重建节点时 `_deliveryParaWhenReplaceActionNode`（`0x22D`）控制 `ApplyAtkScale` 与 `ApplyElementDamageScale`（`0xF6DE60`）调用 `DeliverPreprocessPara` 保留预处理参数，但 `ReplaceDamageNode` 不检查该开关。
   - `OnCastStart`（`0xF6E900`）仅读取 `get_damageType()`（`DamageType.PHYSICAL` / `MAGICAL`）对应的物理/法术命中率掷纯随机骰写入 `damageMissFlag`（不检查 `extraDamageType`），`OnCastEnd`（`0xF6E880`）无条件复位。
2. **`MeleeAttack` 与 `MultiMeleeAttack`**：
   - `MeleeAttack` 经 `GetEventActions(ON_SPELL_ON)`（`0xF7FAF0`）即时结算；`DoSetData`（`0xF7F9E0`）独有读取 `"buff_prob"`，`CheckActiveBuffs`（`0xF7F7E0`）在 `m_buffProb >= 1.0f` 时跳过 RNG，否则对每个命中目标独立掷纯随机骰（与 `OnCastStart` 整次挥砍一次性掷 `damageMissFlag` 不同）；`UpdateTargets`（`0xF7FC30`）借 `_alwaysPutIncludeTargetFirst` 将存活 `m_inputTarget` 提至队首，补足基类 `_alwaysIncludeTarget` 尾插的顺序差异。
   - `MultiMeleeAttack` 在 `DoSetData`（`0xF83610`）将黑板总段数 `"times"` 折算为 `m_additionalTimes = Max(0, times - 1)` 并读 `"hit_interval"`；`_waitAttackEventForAllAttacks` 在 `OnCastStart`（`0xF838E0`）绑定 `MultiEventListener(Entity.Event.ON_ATTACK_EVENT = 19)`（`OnCastEnd` `0xF83840` 解绑）按队列消费多段动画帧；`CheckAnotherSpell`（`0xF82C60`）支持 `_refreshTimesOnCheckAnotherSpell` 动态刷新段数，并在 `_refreshInputTargetOnCheckSpell` 开启时调用触发器（空则回退 `Unit.attackTrigger`）重选 `m_inputTarget`，无目标即中止剩余连击。注意 `DoAttach`（`0xF83110`）仅首次实例化 `MeleeModifierSplitter`，动态修改 `"times"` 不会重建拆分份数；`DoApplyActionsOnTarget`（`0xF82F90`）传给拆分器的 `firstTouch` 恒为 `spellCnt == 0`；`GetActiveBuffs`（`0xF837A0`）受 `_onlyFeedActiveBuffToFirstOne` / `_onlyFeedActiveBuffToLastOne` 门控。
3. **`RangedAttack` 与 `MultiRangedAttack`**：
   - `RangedAttack` 覆写 `GetEventActions`（`0xF999D0`）为 `null`、在 `GetProjectileActions(ON_HIT_OBJECT)`（`0xF99A40`）移交 `m_actions`，并在 `OnCastOnTarget`（`0xF9A1A0`）显式置空 `buffs`/`attachments` 交由弹道命中施加；`_useCachedAtkOnly` 在 `NewDamageNode`（`0xF99DB0`）构造 `Nodes.ApplyCacheAtkDamageFromProjectile` 锁定发射瞬间面板攻击力。
   - `OnCastOnTarget` 按 5 种 `ProjectileDestinationType` 解析落点：`0 = TARGET`（实时追踪 `target.hitMountPoint`）、`1 = INPUT_POINT`（2D 输入点）、`2 = INPUT_VECTOR3`（发射瞬间 3D 坐标快照）、`3 = TARGET_ROOT_TILE`（目标脚下格中心）、`4 = INPUT_VEC3_WITH_TILE_HEIGHT`（目标 XY 坐标配脚下地块 Z 高度）。无合法目标且 `allowNoTarget == true` 时，`DoCastOnTargets`（`0xF99460`）优先按 `_emitToInputRootTileWhenTargetIsInvalid`（吸附格中心）、次优先按 `_emitToInputPosWhenTargetIsInvalid`（原始 2D 点）兜底发射，但**兜底后仍返回 `false`**，不触发攻击回复技力。在飞弹道登记于 `m_projectiles`（`_CheckProjectileValid` `0xF9AC90` 忽略 `ONLY_GRAPHIC` 皮肤表现弹道），支持等待弹道失效、施放结束清理及 `OnAttackTimeChanged`（`0xF99F40`）攻速广播；`CreateProjectile`（`0xF991B0`）按 `_fireCreateProjectileEvent` 广播 `Entity.Event.ON_CREATE_PROJECTILE (40)`。
   - `MultiRangedAttack` 在 `DoSetData`（`0xF93330`）与 `OnCastStart`（`0xF93AB0`）读 `"times"` 直接覆写 `_additionalTimes`；`GetProjectileKey`（`0xF93750`）按 **4 级优先级**解析弹道键：**末发 `_hookTheLastProjectile` > 分段数组 `_additionalProjectiles[clamp(spellCnt-1)]` > 统一追加 `_additionalProjectile` > 基类 `_projectileKey`**。后续轮次在 `CheckAnotherSpell`（`0xF92710`）二选一分流：`_castToFirstRoundTargetLocationsAtProjectileBirth`（在 `DoCastOnTargets` `0xF92EA0` 绕过基类，对首轮记录的全部目标坐标反复齐射）优先于 `_limitToOneTargetAfterFirstRound`（清空列表仅保留存活 `m_inputTarget`）。`GetProjectileActions`（`0xF93690`）以单布尔 `m_alreadyFeedFirstOne` 实现 `_onlyFeedActionsToFirstOne`，故首轮多目标齐射时仅全局第 1 颗弹道携带动作。另外，按轮次取发射口的 `CreateProjectile`（`0xF92A10`）命中 `_enableMountPointGroup` 时直接返回而不广播事件 `40`，`DoEmitAudioSignalForSpellOn`（`0xF93190`）仅读取 `_addSpellCntToLastSignalId` 而未读取 `_addSpellCntToSignalId`。
4. **`Heal`、`RangedHeal` 与 `ProjectileToTileAbility`**：
   - `Heal` 在 `DoSetData`（`0xF8DDC0`）硬编码读 `"heal_scale"`（缺省 `1.0`）与 `"ep_heal_ratio"`（`_applyEPHeal` 开启时读取，且可按 `_applyHealScaleToEPHealScale` 与治疗倍率叠乘），提供 `ApplyHealScale`（`0xF8DC10`）与 `ApplyElementHealScale`（`0xF8DB50`）。`RangedHeal` 覆写 `GetEventActions`（`0xF9B470`）为 `null`、于 `OnCastOnTarget`（`0xF9B790`）发射追踪 `target.hitMountPoint` 的弹道并在 `GetProjectileActions`（`0xF9B4E0`）结算；其 `NewHealNode`（`0xF9B5B0`）在 `_useCachedAtkOnly == true` 时构造 5 参锁定面板的 `Nodes.ApplyHeal` 后直接返回而**未写入 `this.m_healNode`**（保持 `null`），且未覆写 `NewElementHealNode` 故不锁定元素损伤回复攻击力。
   - `ProjectileToTileAbility` 继承 `CastOnTileAbility` 而非 `AbstractBasicAttack`，因此 `OnCastStart`（`0xFAAD00`）不掷 `damageMissFlag` 命中率骰；`DoSetData`（`0xFAA330`）只要 `_elementDamageType != NONE` 即装配 `ApplyElementDamage`（不校验比率 `> 0`）；`OnCastOnTile`（`0xFAAC20`）→ `CreateProjectileOnTile`（`0xFAA0B0`）以 `Tile` 为终点并登记 `m_projectiles`；独有 5 参 `ApplyAtkScale`（`0xFA9AA0`）通过 `mergeDamgeNodeAtkScale` 支持在节点实时倍率上累乘（不支持 `DeliverPreprocessPara`）；`OnCastStart` 支持 `_finishProjectileWhenCastStart` 顶替上轮在飞弹道与 `_notClearProjectileOnCastStart` 跨施放保留，`OnCastEnd`（`0xFAAA50`）在 `_waitForProjectileInvalid` 开启时无条件中断清空 `m_projectiles`。

### 6.2 被动/主动 Buff、攻击附件与动作节点宿主

| 能力类（继承自 / 行号） | Buff / 动作来源与追踪账本 | 执行触发路径 | 卸载与中止边界 |
|---|---|---|---|
| **`PassiveBuffAbility`**<br>（`AbilityStandard` / `L561192`） | `_buffs`（`0x138`）→ `Ability.m_passiveBuffUids`（`0x78`） | `GetPassiveBuffs`（`0xFF4680`）交基类 `DoAttach` 自动挂载，0 帧前后摇 | 基类 `DoDetach` 自动清空 `m_passiveBuffUids`（受 `_attachPassiveBuffsOnDummy` 控制） |
| **`ActiveBuffAbility`**<br>（`EasyToStartAbility` / `L552025`） | 双通道：`_passiveBuffs`（`0x190`）→ `m_passiveBuffUids`；`_buffs`（`0x178`）→ `m_buffInsts`（`0x1A8`） | `OnSpellStart`（`0xF86E60`）绕过 `ExecuteSpell` 直接给宿主挂 `_buffs` 并补发 `ON_SPELL_ON`；`OnTick`（`0xF86EE0`）支持 `_checkBuffEarlyFinish` 巡检提前清 CD | **未覆写 `DoDetach`**（仅自动清 `_passiveBuffs`）；`_buffs` 仅在 `StopAffect`（`0xF873E0`）调用 `RemoveBuffs(m_buffInsts)` 主动卸载 |
| **`PassiveAttachmentAbility`**<br>（`PassiveBuffAbility` / `L561056`） | `_buffs`（宿主被动）+ `_additiveActiveBuffs`（`0x140`）封装至 `m_attachment`（`0x160`） | `DoAttach`（`0xFF4060`）快照 `_probKey` 并按 `_targetFamilyMask` 注册挂件；宿主施放匹配能力进 `ExecuteSpell` 时命中触发 | `DoDetach`（`0xFF41D0`）注销挂件并移除 `_buffs`，不回溯已施加给目标的附加 Buff |
| **`AnimatedActionToTargetAbility`**<br>（`AbstractAnimatedAbility` / `L547795`） | `_activeBuffs`（`0x1D8`）+ `_actions`（`0x210`），不追踪实例 | `GetEventActions(ON_SPELL_ON)`（`0xF6F690`）返回 `_actions`，经 `DoCastOnTargets` **逐选中目标**执行（0 目标不执行） | 无卸载清理；另提供 `_attackType` 与 `_useDynamicAttackType` 覆写 |
| **`AnimatedActionToOwnerAbility`**<br>（`AbstractAnimatedAbility` / `L547752`） | `_activeBuffs`（`0x1D8`）+ `_actions`（`0x210`），不追踪实例 | `GetEventActions` 返回 `null`；`OnSpellStart`（`0xF6F2C0`）**先调基类 `OnSpellStart`**，再开 `ChangeGuard(source=owner, target=owner)` 对宿主**单次执行 `_actions`**（0 目标亦执行） | 显式覆写 `GeneratePurposeMask`（`0xF6F130`）汇总 `_actions` 的攻疗掩码 |
| **`EmptyAnimatedAbility`**（`L547846`）<br>**`EmptyAbility`**（`L377345`） | 前者继承 `_activeBuffs`；后者无 Buff/动作，0 帧延迟 | `GetEventActions`/`GetProjectileActions` 均返回 `null`，纯事件驱动同节点 `Behaviour` | 前者为带动画/攻速/朝向的 `Behaviour` 宿主；后者为纯 `Behaviour` 容器、别名中继节点及特化能力基座 |

补充关键边界：

- **`ActiveBuffAbility` 时长计算与热更新**：`SetLifeTime`（`0xF87170`）在 `_enableUpdateCooldown`（`0x199`）开启时先读取黑板 `"duration"` 为初值，再遍历 `_buffs` 取最大持续时间（若遇 `INFINITY_TIME` 且 `_ignoreInfiniteBuffCooldown == false` 则直接锁定无限时长）；同时 `_enableUpdateCooldown` 允许 `UpdateCooldown`（`0xF87540`）热更新 `m_lifeTime`。`OnSpellStart` → `DoOnSpellStart`（`0xF868F0`）因绕过 `ExecuteSpell` 而既不走 `TargetSelector` 也不触发 `AbilityAttachment`，但在启动冷却计时器后会手动调用 `OnEvent(ON_SPELL_ON, runAction: false)` 通知同节点 `Behaviour`；`_checkBuffEarlyFinish` 开启后在 `!isCasting && isAffecting` 期间巡检 `m_buffInsts`，所有 Buff 句柄失效即归零冷却结束生效态。
- **`PassiveAttachmentAbility` 概率快照与过滤**：`DoSetData`（`0xFF42B0`）以 `ignoreTargetSide = false` 初始化 `_targetValidator` 并绑定至 `m_attachment`；`DoAttach`（`0xFF4060`）在挂载瞬间从黑板快照读取一次 `_probKey` 写入 `m_attachment.prob`（后续黑板变化不会自动刷新，直至重新挂载），再按 `_targetFamilyMask`（`ATTACK=1 / COMBAT=2 / SKILL=4 / TALENT=8 / GENERAL=16` 位掩码）注册至宿主。
- **两类动作宿主的执行先后**：`AnimatedActionToOwnerAbility.OnSpellStart`（`0xF6F2C0`）先执行 `AbilityStandard.OnSpellStart()`，因此其 `_activeBuffs`、攻击附件以及同节点 `Behaviour` 的 `ON_SPELL_ON` 均**早于**自身 `_actions` 执行，且仅压入 `ability/source/target`（不额外压入 `tile` 或 `mainTarget`）。

---

## 7. 高频逻辑行为组件（`AbilityStandard.Behaviour`）

挂载于同一 `GameObject` 下的 `AbilityStandard.Behaviour` 组件负责承接能力的各类生命周期回调与辅助逻辑（Buff 托管、动作执行、弹药计数、附加能力、倍率注入与动态范围共享）。

### 7.1 底座回调先后序与卸载边界

理解所有 `Behaviour` 组件的交互与残留边界，取决于 `Ability` / `AbilityStandard` 触发虚方法与 `AbilityStandard.Event`（`0=ON_ATTACHED`、`1=ON_DETACHED`、`2=ON_CAST_START`、`3=ON_CAST_END`、`4=ON_SPELL_ON`、`5=ON_SPELL_END`、`6=ON_ATTACK_FINISH`、`7=ON_ATTACK_CHECK_POINT`、`8=ON_OVERLOAD`）的固定顺序：

1. **装配与挂载**：`AbilityStandard.DoSetData` 调 `behaviour.SetData(blackboard)`；`Ability.Attach` → `DoAttach` → `AbilityStandard.OnAttached`（`0x6068F0`）→ `OnEvent(ON_ATTACHED = 0)`。
2. **起手**：`_DoCast` 协程**先**遍历调用 `behaviour.OnCastStart()`，**紧接着**派发 `OnEvent(ON_CAST_START = 2)`（因此组件在 `OnCastStart()` 清零单次标志或重置计数器后，仍可在同次起手的 `ON_CAST_START` 事件中触发）。
3. **正常结束 / 打断**：`AbilityStandard.OnCastEnd`（`0x606FEE`）**先**调用 `behaviour.OnCastFinish(reason)`，随后解绑事件监听并回调 `owner.OnAbilityFinish`，**最后**派发 `OnEvent(ON_CAST_END = 3)`。
4. **显式停技**：`AbilityStandard.StopAffect`（`0x6088A0`）**先**调用 `InterruptIfNot()`（若在施放中则完整走上述 `OnCastEnd`），**再**遍历调用 `behaviour.OnStopAffect()`。
5. **卸载与 `_interruptAbilityOnDetach` 默认 `false`**：`Ability.DoDetach`（`0x60ADF0`）仅当 `owner != null && _interruptAbilityOnDetach (0x48)` 为真时才预先调用 `InterruptIfNot()`，而 `Ability..ctor`（`0x60D2D0`）将 `_interruptAbilityOnDetach` 默认留为 **`false`**。因此不经打断直接 `Detach()` 会**跳过 `OnCastFinish` 与 `ON_CAST_END`**，直接进入 `OnDetached`（`0x607920`）→ `OnEvent(ON_DETACHED = 1)`。

### 7.2 五大 Buff 挂载行为组件对照

| 行为组件（行号） | 托管模型与施加时机 | 主动卸载时机 | 关键边界（打断 / 直接 `Detach` / 重入） |
|---|---|---|---|
| **`BuffToOwner`**<br>（`L571060`） | **非托管**；监听 `_runActionOnEvent`（默认 `ON_SPELL_ON = 4`），受 `_onlyRunOnce`（`OnCastStart` `0x1068A40` 清零）与 `_extraCondition` 门控 | **无**（依赖 Buff 自身时长或宿主退场清容器） | 打断或 `Detach` 后已挂 Buff 保留；`_AddBuffs`（`0x1068D90`）逐条重检 `owner` 存活防前条 `ON_AWAKE` 致死 |
| **`BuffDuringCasting`**<br>（`L570861`） | **托管（`m_buffUid`）**；`OnCastStart`（`0x1067310`）先清旧再挂 | 仅 `OnCastFinish`（`0x10672F0`） | 正常打断可清；但未监听 `ON_DETACHED`，当 `_interruptAbilityOnDetach == false` 且直接 `Detach` 时 Buff 残留于存活宿主 |
| **`BuffDuringCastingFixed`**<br>（`L570894`） | **托管（`m_buffUid`）**；`OnCastStart`（`0x1066EA0`）先清旧再挂 | `OnCastFinish`（`0x1066E20`）**及** `OnEvent(ON_DETACHED = 1)`（`0x1067010`） | 无论打断或直接 `Detach`（切形态/卸载）均无残留；与前者布局完全一致，唯一核心差异即补监听 `ON_DETACHED` |
| **`BuffAfterAffecting`**<br>（`L570815`） | **非托管**；默认模式在 `ON_CAST_START`（`0x1066800`）置标、`OnTick`（`0x1066A10`）轮询到 `!ability.isAffecting` 施加；`_onlyCheckOnStopAffect` 模式仅在 `OnStopAffect`（`0x1066880`）施加 | **无**（技后/生效后一次性施加） | 默认模式打断未卸载时下一帧 `OnTick` 即会触发；`_onlyCheckOnStopAffect` 模式无守卫标志（多次 `StopAffect` 重复施加）且不校验 `owner.alive` |
| **`BuffToOwnerDuringAbility`**<br>（`L571134`） | **托管（`m_buffUid` + `m_buffAdded`）**；`OnEvent`（`0x10683E0`）命中 `_startEvent`（默认 `0`）且 `!m_buffAdded` 时挂入 | 命中 `_endEvent`（默认 `0`）、可选 `_forceFinishBuffOnCastEnd` 命中 `ON_CAST_END (3)`，及**恒监听 `ON_DETACHED (1)`** | 单次 `OnEvent` 按 4 个串行 `if` 块依次求值：若 `_startEvent == _endEvent` 会同事件先挂立卸；未开强清且 `_endEvent != 3` 时打断保留至卸载 |

- `BuffToOwner` 的 `_extraCondition` 在 `OnEvent`（`0x1068AA0`）分两阶段执行（允许 `_extraConditionTiming == _runActionOnEvent`）：`VALID_CAST_TARGETS_LESS_THAN_MAX_TARGET (1)` 在 `SetData`（`0x1068CC0`）读取黑板 `"max_target"` 并在触发时校验存活目标数 `< m_maxTargetNum`；`DISABLE_OVERRIDE_BUFF (2)` 在宿主已持有 `_buffs` 中任一 `buffKey` 时跳过施加。

### 7.3 其余 7 大高频逻辑行为组件

1. **`ActionToOwner`（`L569749`）**：监听 `_runActionOnEvent`（默认 `ON_SPELL_ON = 4`），`OnCastStart`（`0x104BCF0`）清零 `m_run` 实现 `_onlyRunOnce` 门控；`_RunActions`（`0x104BDF0`）开启 `Context.ChangeGuard` 设置 `ability = this.ability`、`source = owner`、`target = owner`，以 `SourceType = 2 (ABILITY)` 执行 `_actions`。
2. **`AbilityEventCounter`（`L571579`，弹匣与计次引擎）**：
   - **容量与持久化**：`SetData`（`0x10647E0`）按 `_useAnotherBBKey` 读黑板 `"trigger_time"` 或 `"another_trigger_time"` 写入 `m_maxCount`/`m_originalMaxCount`，按 `_overrideRecoverCountLimit` 读 `"ammo_recover_limit_count"`，并支持通过 `_persistRemainingCountToSharedBlackboard` 与 `Character.sharedData.blackboard` 跨形态持久化剩余弹药。`maxCount`（`0x10651B0`）硬保底 `>= 1`；`remainingCount`（`0x10655C0`）不做 `0` 下限钳制；`reachEnd`（`0x1065340`）用整数除法 `_expendPerTrigger / maxCount` 参与进度阈值判断。
   - **消耗、省弹与 `ON_AMMO_CONSUME (53)`**：`OnEvent`（`0x10642A0`）在命中 `_countEvent`（默认 `ON_SPELL_ON`）且满足 `!m_triggerOnce || _ignoreTriggerOnce` 时进入 `DealCountEvent`（`0x10638D0`）。当省弹标志 `m_notCountNext` 为真时，实际累加 `m_eventCount` 增量为 `0`，且按 `!m_notEmitSpareEffectNext` 播放省弹特效 `"common_refresh_bullet_01"` 与音频 `("ON_TALENT_TRIGGER", "SPARE_SHOT")`；但紧接着调用 `OnEventCountConsumed(GetConsumedCount())` 时，**无论是否省弹均以 `_expendPerTrigger` 广播全局 `BattleEvent.ON_AMMO_CONSUME (53)`**。
   - **耗尽重置与外部接口**：耗尽置 `m_readyToReset` 存在 3 条路径——`ON_CAST_END`/`ON_DETACHED`（清零 4 枚单次标志，受 `_resetAfterEnd` 与末发强制进 CD `_forceAbilityWaitForPeriodWhenFinalCastEnd` 控制）、`ON_ATTACK_FINISH`（`_resetWhenAttackFinished`，清前 3 标志并保留 `m_ignoreCountEventUntilCastEnd`）与 `OnTick`（`0x10644A0`，`_resetImmediatelyWhenProgressEnd` 立即置标）。另提供 `RecoverEventCount`（`0x1064610`，`m_readyToReset == true` 时拒绝补弹）、`ConsumeEventCount`（`0x1063780`）、`DiscardRemainingCount`（`0x10639B0`）以及均受 `ability.isAffecting` 门控的省弹与手动计次接口。
3. **`ExtraAbilities`（`L574647`）**：`SetData`（`0x1086720`）复制主能力 `Options`（`_useExtraAbilitySignal` 开启时将 `signalId` 重写为 `"{0}.{1}"` 拼子能力名）；`OnEvent`（`0x10865B0`）仅在 `ON_ATTACHED (0)` 批量 `Attach`、在 `ON_DETACHED (1)` 批量 `Detach`。组件不响应 `OnCastStart`/`OnCastFinish`/`OnStopAffect`，主能力仅被打断而未卸载时附属子能力仍自主运行。
4. **三类倍率注入组件（`Update*Scale*`）**：三者均在 `SetData` 缓存黑板倍率、在 `OnCastStart`（及分段事件）写入宿主能力，合并采用 `BattleUtil.MergeScale(a, b) = max(0, a * b)`：

| 倍率组件（行号） | 读取黑板来源与键名 | 生效时机与写入目标 | `_overwrite` 与特殊边界 |
|---|---|---|---|
| **`UpdateAtkScaleFromSourceData`**<br>（`L575761`） | `TALENT`（匹配 `talentKey` 天赋黑板）、`TRAIT`（`Character.traitBlackboard`）、`SPELL_CNT`（本能力黑板）；每条 `AtkScaleConfig` 自定义键名并可配 `ownerValidator` | `OnCastStart`（`0x10A9F30`）应用天赋/特性合倍率并复位 `m_spellCnt = 0`；每次 `OnEvent`（`0x10AA0F0`）按 `m_spellCnt` 叠乘分段倍率并在 `ON_SPELL_ON` 后自增；兼容 `AbstractBasicAttack` 与 `ProjectileToTileAbility` | `false` 与基础 `m_atkScale` 叠乘（不跨施放累乘）；支持 `_createNewNodeEachTime` 克隆新伤害节点避免改写在飞弹道 |
| **`UpdateAtkScaleByTraitData`**<br>（`L575714`） | `Character.traitBlackboard` 固定键 `"atk_scale"`（回退 `_defaultValue`） | `SetData`（`0x10A9DC0`）缓存 → `OnCastStart`（`0x10A9BD0`）仅写入 `AbstractBasicAttack.ApplyAtkScale` | `createNewNode` 固定 `false`，不支持 `ProjectileToTileAbility` |
| **`UpdateHealScaleByTraitData`**<br>（`L575867`） | `Character.traitBlackboard` 双固定键 `"heal_scale"` 与 `"ep_heal_ratio"` | `SetData`（`0x10AB640`）缓存 → `OnCastStart`（`0x10AB430`）三路写入 `Heal`：`ApplyHealScale` / `ApplyElementHealScale` / `ApplyElementHealScaleForElementHealNode`（`0xF8DAA0`） | 前两路遵守 `_overwrite`；第三路（`_usedToEPHeal && _applyEPScaleForEPHealNode`）**忽略 `_overwrite` 且直接对节点当前 `elementHealScale` 累乘** |

5. **`SharedCharacterRangeBehaviour`（`L575504`，补齐第 2.2 节生命周期与物理注入）**：
   - **双绑定时机**：`_bindOnAttach == false` 时在 `SetData`（`0x10A6040`）过滤 `isDummy` 后向 `attackRangeController` 注册监听并调用 `BindOwner`（随宿主退场自动解绑）；`_bindOnAttach == true` 时在 `OnEvent`（`0x10A5E10`）的 `ON_ATTACHED` / `ON_DETACHED` 成对注册与注销（不检查 `isDummy`、不调 `BindOwner`）。
   - **双筛选器与双缓冲碰撞体**：`_validator` 负责在 `OnCharacterAttackRangeUpdate`（`0x10A5CB0`）判定是否触发刷新，汇总范围格点则优先使用 `_containsCharacterValidator`（为空时回落 `_validator`），并叠加 `_includeSelf` / `_onlyIncludeSelf` 约束。`_UpdateRangeData`（`0x10A6920`）重构相对坐标后，`_UpdateRangeCollider`（`0x10A67B0`）经 `RangeExternColliderBatch.Rebuild` 重建外部物理碰撞体、回调 `owner.OnAttackRangeChanged()` 并启动协程在**下一个 `FixedUpdate`** 延迟销毁旧碰撞体，避免同帧物理触发器抖动（卸载时若开启 `_clearCollidersOnDetach` 则立即转入待销毁并同步清除）。

---

## 8. 核心字段偏移与参考源码索引

本节汇总上述通用能力组件的核心字段布局与关键方法索引（所有偏移、行号与 RVA 均对应 PC 国服 `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)）。

### 8.1 核心类字段偏移

| 所属类型（`dump.cs` 行号） | 关键字段与偏移 | 职责说明 |
|---|---|---|
| `Ability`（`L377629`）<br>`ToggleablePassiveBuffAbility`（`L563122`） | `Ability`: `0x48` `_interruptAbilityOnDetach`、`0x49` `_attachPassiveBuffsOnDummy`、`0x78` `m_passiveBuffUids`、`0xB8` `damageMissFlag`<br>`Toggleable*`: `0x138` `_buffs`、`0x140` `_checker`、`0x148` `_unmanagedBuffsWhenToggleOn`、`0x150` `_setToggleFalseOnDetached`、`0x151` `_isInverseToggle`、`0x158` `_buffsWhenToggleOff`、`0x160` `m_toggled`、`0x168` `m_nextActiveTime`、`0x170` `m_toggleOffBuffs` | 能力基类被动 Buff UID 账本与卸载打断默认开关；条件开关三轨 Buff 列表、取反与时间窗字段 |
| `ToggleableOnlyOncePassiveBuffAbility`（`L562980`）<br>`ToggleablePassiveAbilityGroup`（`L563008`）<br>`ToggleablePassiveWrapperAbility`（`L563245`） | `0x178` `m_isTriggered`、`0x179` `m_isTriggerFinished`<br>`0x178` `_abilities`<br>`0x178` `_passiveAbilities` | 单次锁存状态位；一对多同步启停或装卸的子能力数组 |
| `AdvancedCompoundToggleChecker`（`L561727`）<br>`BlockedToggleChecker`（`L561930`） | `0x20` `_isInitToggled`、`0x21–0x29` 行为禁用开关、`0x2C` `_restoreDelay`、`0x30` `_disableDuringReborn`<br>`0x20/0x24` `_blockMinCnt/_blockMaxCnt`、`0x28` `_useBlockAsMin`、`0x30` `_buffsToBlockee`、`0x40` `m_blockeeBuffList`、`0x48` `m_unit` | 复合战斗状态 OR 禁用开关与延迟恢复；阻挡人数区间及双向被阻挡目标 Buff 账本 |
| `AttachListenerToTileAbility`（`L552875`）<br>`Tile`（`L426026`） | `0x258` `_effectSettings`、`0x274` `_duration`、`0x280` `m_listeners`、`0x288` `m_tileCastedStatus`、`0x298` `m_castedTileEffect`、`0x2A0` `m_tileEndEffectKeyWhenClear`、`0x2A8` `m_tileEndAudioSignalWhenClear`、`0x2B0` `m_maxCastedTimes`、`0x2B8` `m_attachDuration`、`0x2C0` `m_tileTimers`、`0x2C8` `m_expiredTilesCache`<br>`Tile`: `0x108` `m_listeners` | 地块监听组件集合、施放叠加计数、共享特效句柄、独立过期定时器与批量清理缓存；地块侧监听器列表 |
| `BuffToOccupiedEnemyTileListener`（`L576331`）<br>`TimedTileLeaseAbility`（`L555137`） | `0x28` `_buffsWhenEnemyEnter`、`0x30` `_buffsWhenEnemyLeave`、`0x39` `_clearBuffWhenTileListenerRemoved`、`0x3A` `_clearEnterBuffWhenEnemyLeave`、`0x48` `m_occupyCnt`<br>`0x300` `m_registry`（`TimedTileLeaseRegistry<Tile>`，`MAX_CAPACITY = 128`） | 多格占格敌人按 UID 计数的防重账本与移除清理策略；定时租约注册表 |
| `BattleAttackRangeController`（`L427031`）<br>`SharedCharacterRangeBehaviour`（`L575504`） | `0x10` `m_attackRangeTiles`、`0x18` `m_originAttackRangeTiles`、`0x20` `m_rangeListeners`、`0x28` `m_rangeListenersWithOwner`<br>`0x20/0x28` `_validator/_containsCharacterValidator`、`0x30` `_targetRange`、`0x38–0x3C` 绑定/清理开关、`0x40` `m_rangeData`、`0x48` `m_tmpTiles`、`0x50` `m_externColliders` | 全图干员当前/原始攻击范围双缓存与监听器列表；共享范围双筛选器、暂存列表与外挂碰撞体双缓冲管理器 |
| `StealAttributeAbility`（`L568614`） | `0x138` `_attributeType`、`0x13C` `_formulaType`、`0x140/0x148/0x150` 黑板键、`0x158` `_finishTargetBuffWhenInvalid`、`0x159` `_finishOwnerBuffWhenTargetInvalid`、`0x15A` `_keepTargetAttributeAtLeastOneAfterSteal`、`0x15B` `_refreshStealValuesBeforeCast`、`0x168/0x16C/0x170` `m_stealOnceValue/m_stealMaxValue/m_stealedTotalValue`、`0x190` `m_stealStatus`、`0x198` `m_stealCacheStatus`、`0x1A0` `m_ownerStealBuff` | 属性乘区、三类行为保护开关、窃取上下限与总量、按目标 UID 索引分账本及宿主聚合 Buff |
| `ModifierSplitter`（`L427988`）<br>`Modifier`（`L427609`） | `0x10` `options`（`splitTimes`）、`0x18` `m_damageNode`、`0x20` `m_cachedSplittedModifiers`；近战 `0x28` `m_sharedSplittedNode`；远程 `0x28` `damageNodeIndex`、`0x30` `m_actions`<br>`Modifier`: `0x38` `ignoreForSp`、`0x3C` `sharedFlagMask`（`SKIP_MODIFIER_EVENT = 7`） | 多段拆分修饰器缓存、近/远程节点复用或临时替换结构；防重复回 SP 标志与防递归事件掩码 |
| `AbilitySelectableGroup`（`L563690`）<br>`AuraAbility`（`L557975`）<br>`GlobalAuraAbility`（`L558991`） | `Selectable`: `0x141` `_updateCooldownBySubAbilityCooldownDuringCasting`、`0x148` `_abilityConfigs`、`0x155` `_selectAbilitySequentially`、`0x15C` `_firstAttackIfAbilityChanged`、`0x15F` `_useCurAbCheckAtPreCastPhase`、`0x161` `_finishByCbOnlyFromSubAbility`、`0x164` `m_curAbilityIndex`、`0x168` `m_lastAbilityIndex`<br>`Aura`: `0x14E` `_onlyAddBuffOnceForEachTarget`、`0x180` `m_targetMap`、`0x188` `m_targetHashSet`<br>`GlobalAura`: `0x168` `_forceTick`、`0x178` `m_targetMap`、`0x180` `m_targetList`、`0x190/0x198` `m_triggerTicker/m_tickTimer` | 多路子能力配置表、轮转游标与关联开关；物理光环单次防重集合与目标表；全图光环双容器与联机/定时轮询器 |
| `AbilityParallelGroup`（`L556213`）<br>`AbilitySequenceGroup`（`L556840`）<br>`AbilityRandomGroup`（`L556529`）<br>`AbilityFirstSucceedGroup`（`L555961`）<br>`ActiveAbilityWrapper`（`L557385`） | `Parallel`: `0x150/0x154` `m_remainingJobCnt/m_jobCntThisTime`、`0x163` `_finishAllAbilitiesIfOneFinish`、`0x168` `_mainAbility`<br>`Sequence`: `0x140` `_alwaysNext`、`0x170` `m_currentIndex`、`0x188` `_interruptableSubAbilityIndice`、`0x193` `_interruptIfTargetDead`、`0x1A0` `_abilityLoopSettings`<br>`Random`: `0x15D` `_isConfigurableProb`、`0x169` `_selectAllAtLeastOnce`、`0x170` `m_lastCastAbilitySinceFirstAttack`、`0x190/0x194` `m_loopIndex/m_randomRangeNum`、`0x1A0` `m_probList`<br>`FirstSucceed`: `0x140` `_fixAffectingAbilityParam`、`0x170` `m_affectingAbilityIndex`<br>`Wrapper`: `0x178` `_wrappedAbilities`、`0x180` `_isInfinity`、`0x194` `_enableUpdateCooldown`、`0x198` `m_lifeTime` | 并行计数与主分支早停；顺序游标、中断白名单与自循环表；随机/抽袋/轮询与权重表；首成功动态冷却对齐；限时包装器挂载数组与持续时间 |
| `AbstractBasicAttack`（`L548185`）<br>`MeleeAttack` / `MultiMeleeAttack`<br>`RangedAttack` / `MultiRangedAttack`<br>`Heal` / `RangedHeal` / `ProjectileToTileAbility` | `AbstractBasicAttack`: `0x200` `m_damageNode`、`0x208` `m_epDamageNode`、`0x22D` `_deliveryParaWhenReplaceActionNode`、`0x230` `m_atkScale`、`0x238` `m_epDamageRatio`<br>`Melee`: `0x258` `_alwaysPutIncludeTargetFirst`、`0x25C` `m_buffProb`；`MultiMelee`: `0x284` `m_additionalTimes`、`0x290` `m_damageSplitter`、`0x298` `m_multiEventListener`<br>`Ranged`: `0x278` `_projectileDestination`、`0x282` `_useCachedAtkOnly`、`0x298` `m_projectiles`；`MultiRanged`: `0x2B0` `_additionalTimes`、`0x2E8` `_onlyFeedActionsToFirstOne`、`0x304` `m_alreadyFeedFirstOne`<br>`Heal`: `0x218/0x220/0x230/0x238` 倍率与治疗节点；`RangedHeal`: `0x248` `_useCachedAtkOnly`；`ProjToTile`: `0x280` `_useCachedAtkOnly`、`0x290` `m_projectiles` | 主伤害/元素节点与基线倍率；近战概率与连击拆分器；远程落点模式、在飞弹道表与多段首弹标志；治疗/地块投射缓存攻击力开关与节点字段 |
| `ActiveBuffAbility`（`L552025`）<br>`PassiveAttachmentAbility`（`L561056`）<br>`AnimatedActionTo*Ability`<br>`AbilityEventCounter`（`L571579`） | `ActiveBuff`: `0x178` `_buffs`、`0x18C` `_checkBuffEarlyFinish`、`0x190` `_passiveBuffs`、`0x199` `_enableUpdateCooldown`、`0x1A0` `m_lifeTime`、`0x1A8` `m_buffInsts`<br>`Attachment`: `0x140` `_additiveActiveBuffs`、`0x148` `_targetFamilyMask`、`0x158` `_probKey`、`0x160` `m_attachment`<br>`AnimatedAction`: `0x1D8` `_activeBuffs`、`0x210` `_actions`<br>`EventCounter`: `0x33` `_ignoreTriggerOnce`、`0x48` `m_eventCount`、`0x4C/0x54` `m_maxCount/m_maxAdditionCount`、`0x58` `m_readyToReset`、`0x59–0x5C` 省弹/单次/忽略标志 | 双通道主动/被动 Buff 与实例账本；家族掩码攻击挂件；动作数组宿主；弹匣已耗量、动态上限修正与省弹标志组 |

### 8.2 参考源码索引

| 所属章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1.1 | `ToggleablePassiveBuffAbility::DoAttach`（`0xFFBB20`）、`DoDetach`（`0xFFBBA0`）、`DoSetData`（`0xFFBC10`）、`OnAttached`（`0xFFBEF0`）、`OnDetached`（`0xFFC0E0`）、`OnTick`（`0xFFC1A0`）、`OnToggleChanged`（`0xFFC260`）、`AddPassiveBuffs`（`0xFFB910`）、`_AddToggleOffBuffs`（`0xFFC320`）、`_SetToggledInternal`（`0xFFC6B0`）<br>`ToggleableOnlyOncePassiveBuffAbility::OnToggleChanged`（`0xFFB3D0`）<br>`ToggleablePassiveBuffAbility.Checker::SetToggledInternal`（`0xFEEAE0`）、`UpdateNextActiveTime`（`0xFEEBD0`）<br>`ToggleablePassiveAbilityGroup::OnToggleChanged`（`0xFFB720`）、`ToggleablePassiveWrapperAbility::OnToggleChanged`（`0xFFCE60`） | 挂载复位与取反前计算时间窗、`AddPassiveBuffs` 直接时间门控、三轨 Buff 账本、单次锁死及一对多派生派发 |
| §1.2–§1.3 | `AdvancedCompoundToggleChecker::OnTick`（`0xFEA720`）<br>`BlockedToggleChecker::_UpdateBlockeeBuffs`（`0xFED800`） | 复合禁用条件 OR 轮询顺序、重生短路与恢复窗口逐帧顺延；干员/敌人双路路由同步 `_buffsToBlockee` |
| §2.1 | `AttachListenerToTileAbility::AttachToTile`（`0xF88600`）、`RemoveTileListener`（`0xF8A410`）、`OnTick`（`0xF89EC0`）、`_HoldCastedEffectOnTile`（`0xF8B5A0`）、`_ClearListeners`（`0xF8B350`）、`_ClearEffects`（`0xF8AF50`）、`RefreshTileStatus`（`0xF8A240`）<br>`BuffToOccupiedEnemyTileListener::_ShiftOccupy`（`0x109A290`）、`_ShiftEnemies`（`0x109A030`）、`_OnLastTileLeft`（`0x1099F20`）<br>`TimedTileLeaseAbility::RefreshLease`（`0xFB3E80`）、`KingdomZoneAbility::_TrimToMaxZoneCount`（`0xFA5540`）、`ConveyorEnemyTileListener::AccumulateConveyorVelocityForEntity`（`0x109A970`）<br>`Tile::AddListener`（`0x915D30`）、`RemoveListener`（`0x91C180`）、`ContainsListener`（`0x9170A0`） | 地块注册去重与次数上限、先 `RemoveTile` 后解绑监听顺序、过期批量回收、多格占格计数 `0↔+` 状态机（`tileRemoved` 屏蔽离格 Buff）及 128 格租约续期 |
| §2.2 | `BattleAttackRangeController::_Init`（`0x949820`）、`_RefreshCharacterRangeTiles`（`0x94A310`）、`_OnCharacterAttackRangeUpdate`（`0x949A40`）、`AddRangeListener`（`0x9491E0`）、`BindOwner`（`0x9492A0`）、`RemoveRangeListener`（`0x949420`）、`_CheckAndUpdateTiles`（`0x949660`）<br>`SharedCharacterRangeBehaviour::_UpdateRangeData`（`0x10A6920`） | 存活干员范围缓存扫描、非短路按位或双刷、去虚化 `switch` 派发至 6 类 `IRangeListener` 及共享攻击范围去重与相对坐标换算 |
| §3 | `StealAttributeAbility::CastToTarget`（`0x10521E0`）、`TriggerByTarget`（`0x1052E00`）、`_VerifyCachedStatus`（`0x1053830`）、`_RefreshOwnerStatus`（`0x1053170`）、`_RefreshStealValuesFromBlackboard`（`0x1053280`）<br>`Nodes.AssignStealAttributeAbilityTotalValueToBB::Execute`（`0x121E160`） | 单目标上限与先卸旧 Buff 后保底 `≥ 1.0` 钳制、防滚雪球比例上限公式、失效目标收回/保留清算及四乘区写入 |
| §4 | `ModifierSplitter::BeforeApply`（`0x9508E0`）、`Reset`（`0x950F00`）<br>`MeleeModifierSplitter::CreateModifierPair`（`0x950690`）<br>`RangedModifierSplitter::CreateModifierPair`（`0x95C5D0`）、`OnBeforeApply`（`0x95C830`）、`OnAfterApply`（`0x95C7D0`）<br>`Modifier::Split`（`0x953D60`）、`LinkProjectile::_InitDamageSplitter`（`0x94FF70`）<br>`Nodes.DamageSplitToBuffKeySources::Execute`（`0x1173D70`）、`Nodes.CheckIfDamageHasSharedFlags::Execute`（`0x12136E0`） | 多段拆分修饰器缓存与后续段强置 `ignoreForSp = true`、近/远程节点构造差异、按标记来源均摊计算与 `SKIP_MODIFIER_EVENT` 防递归转发 |
| §5.1–§5.3 | `AbilitySelectableGroup::DoSetData`（`0xFFF5B0`）、`_DoCastInternal`（`0x10006F0`）、`_OnSubAbilityFinished`（`0x1000B80`）、`_SyncCooldownOnCastStartByOption`（`0x1000CD0`）、`OnAttackTimeChanged`（`0xFFFBF0`）、`CheckAtPreCastPhase`（`0xFFF130`）、`_IsFirstAttack`（`0x1000AB0`）、`OnCastEnd`（`0xFFFDA0`）<br>`AuraAbility::DoAttach`（`0xFC4290`）、`DoDetach`（`0xFC4910`）、`OnTriggerEnter2D`（`0xFC5600`）、`OnTriggerExit2D`（`0xFC5940`）、`VerifyTarget`（`0xFC6060`）、`DealTargetTouched`（`0xFC4140`）、`_DoTargetCheckAndEnter`（`0xFC63A0`）<br>`GlobalAuraAbility::DoSetData`（`0xFDB1D0`）、`DoAttach`（`0xFDA770`）、`OnTick`（`0xFDB720`）、`VerityTarget`（`0xFDBB50`）、`_UpdateTargetMap`（`0xFDD270`）、`_UpdateTargets`（`0xFDD620`）、`_ClearBuffs`（`0xFDBD70`）<br>`TriggablePassiveAbility::OnTrigger`（`0xFFD360`）、`TriggerWhenTakenDamageAbility::OnAttached`（`0xFFDAE0`）、`_OnTakeDamage`（`0xFFDCE0`） | 顺序轮转无回落与 4 处游标前移影响、无条件全量打断；物理光环 `VerifyTarget` 集合判重与 `ignoreTargetSide = true`；全图光环联机 30 帧 vs 单机事件/`_forceTick` 剥离与 `ignoreTargetSide = false`；受击被动双重过滤 |
| §5.4 | `AbilityParallelGroup::Awake`（`0xFB8AE0`）、`CastDirectly`（`0xFB8C40`）、`CastToTarget`（`0xFB8ED0`）、`CheckAtPreCastPhase`（`0xFB9170`）、`OnCastEnd`（`0xFB9A00`）、`_OnSubAbilityFinished`（`0xFB9FA0`）<br>`AbilitySequenceGroup::CastDirectly`（`0xFBD320`）、`CastToTarget`（`0xFBD500`）、`CheckAtPreCastPhase`（`0xFBD7A0`）、`OnCastEnd`（`0xFBE100`）、`_LoopValid`（`0xFBE850`）、`_MoveToNextActiveAbility`（`0xFBEA60`）、`_OnSubAbilityFinished`（`0xFBED10`）<br>`AbilityRandomGroup::CastDirectly`（`0xFBA900`）、`CastToTarget`（`0xFBAAA0`）、`DoSetData`（`0xFBAEC0`）、`InterruptIfNot`（`0xFBB510`）、`OnCastEnd`（`0xFBB720`）、`Reset`（`0xFBBBF0`）、`_GetAbilityInternal`（`0xFBBEB0`）、`_SelectAbilityDifferentFromLastOne`（`0xFBC090`）、`_SelectAbilityForRandomWithConfigurableProb`（`0xFBC3A0`）、`_SelectAbilityForRandom`（`0xFBC5B0`）、`_SelectAllAbilitiesAtLeastOnce`（`0xFBC7D0`）<br>`AbilityFirstSucceedGroup::CastDirectly`（`0xFB6FE0`）、`CastToTarget`（`0xFB7180`）、`OnCastEnd`（`0xFB7BC0`）、`_OnSubAbilityCasted`（`0xFB80E0`）<br>`ActiveAbilityWrapper::DoSetData`（`0xFC1F20`）、`OnCastEnd`（`0xFC22E0`）、`OnSpellStart`（`0xFC23F0`）、`StopAffect`（`0xFC25B0`）、`UpdateCooldown`（`0xFC2760`）、`_GetLifeTime`（`0xFC2840`） | 并行两遍遍历与 Wait-All/Any/Main；序列 0 帧串联、宿主条件自循环与白名单中断；随机 5 级互斥抽取无预过滤与 `"random_range_num"` 截断；首成功短路与动态冷却对齐；限时包装器 `Attach`/`Detach` 窗口 |
| §6.1 | `AbstractBasicAttack::ApplyAtkScale`（`0xF6DD10`）、`ApplyElementDamageScale`（`0xF6DE60`）、`DoSetData`（`0xF6E390`）、`OnCastEnd`（`0xF6E880`）、`OnCastStart`（`0xF6E900`）、`ReplaceDamageNode`（`0xF6EBE0`）<br>`MeleeAttack::CheckActiveBuffs`（`0xF7F7E0`）、`DoSetData`（`0xF7F9E0`）、`GetEventActions`（`0xF7FAF0`）、`UpdateTargets`（`0xF7FC30`）<br>`MultiMeleeAttack::CheckAnotherSpell`（`0xF82C60`）、`DoApplyActionsOnTarget`（`0xF82F90`）、`DoAttach`（`0xF83110`）、`DoSetData`（`0xF83610`）、`GetActiveBuffs`（`0xF837A0`）、`OnCastEnd`（`0xF83840`）、`OnCastStart`（`0xF838E0`）<br>`RangedAttack::CreateProjectile`（`0xF991B0`）、`DoCastOnTargets`（`0xF99460`）、`GetEventActions`（`0xF999D0`）、`GetProjectileActions`（`0xF99A40`）、`NewDamageNode`（`0xF99DB0`）、`OnAttackTimeChanged`（`0xF99F40`）、`OnCastOnTarget`（`0xF9A1A0`）、`_CheckProjectileValid`（`0xF9AC90`）<br>`MultiRangedAttack::CheckAnotherSpell`（`0xF92710`）、`CreateProjectile`（`0xF92A10`）、`DoCastOnTargets`（`0xF92EA0`）、`DoEmitAudioSignalForSpellOn`（`0xF93190`）、`DoSetData`（`0xF93330`）、`GetProjectileActions`（`0xF93690`）、`GetProjectileKey`（`0xF93750`）、`OnCastStart`（`0xF93AB0`）<br>`Heal::ApplyElementHealScale`（`0xF8DB50`）、`ApplyHealScale`（`0xF8DC10`）、`DoSetData`（`0xF8DDC0`）、`RangedHeal::GetEventActions`（`0xF9B470`）、`GetProjectileActions`（`0xF9B4E0`）、`NewHealNode`（`0xF9B5B0`）、`OnCastOnTarget`（`0xF9B790`）<br>`ProjectileToTileAbility::ApplyAtkScale`（`0xFA9AA0`）、`CreateProjectileOnTile`（`0xFAA0B0`）、`DoSetData`（`0xFAA330`）、`OnCastEnd`（`0xFAAA50`）、`OnCastOnTile`（`0xFAAC20`）、`OnCastStart`（`0xFAAD00`） | 8 类攻防/治疗/地块投射基类的节点装配序、命中率掷骰、近战 `"buff_prob"`、多段连击帧同步、远程落点与空目标兜底、4 级弹道键、`RangedHeal` 缓存面板节点边界与地块投射跨施放弹道管理 |
| §6.2 | `PassiveBuffAbility::GetPassiveBuffs`（`0xFF4680`）<br>`ActiveBuffAbility::DoOnSpellStart`（`0xF868F0`）、`OnSpellStart`（`0xF86E60`）、`OnTick`（`0xF86EE0`）、`SetLifeTime`（`0xF87170`）、`StopAffect`（`0xF873E0`）、`UpdateCooldown`（`0xF87540`）<br>`PassiveAttachmentAbility::DoAttach`（`0xFF4060`）、`DoDetach`（`0xFF41D0`）、`DoSetData`（`0xFF42B0`）<br>`AnimatedActionToTargetAbility::GetEventActions`（`0xF6F690`）<br>`AnimatedActionToOwnerAbility::GeneratePurposeMask`（`0xF6F130`）、`OnSpellStart`（`0xF6F2C0`） | 被动/主动双通道 Buff、`ActiveBuffAbility` 绕过 `ExecuteSpell` 与早停巡检、攻击附件挂载期概率快照、逐目标 vs 宿主单次动作宿主分化 |
| §7 | `Ability::DoDetach`（`0x60ADF0`）、`Ability::.ctor`（`0x60D2D0`）、`AbilityStandard::OnAttached`（`0x6068F0`）、`OnCastEnd`（`0x606FEE`）、`OnDetached`（`0x607920`）、`StopAffect`（`0x6088A0`）<br>`BuffToOwner::OnCastStart`（`0x1068A40`）、`OnEvent`（`0x1068AA0`）、`SetData`（`0x1068CC0`）、`_AddBuffs`（`0x1068D90`）<br>`BuffDuringCasting::OnCastFinish`（`0x10672F0`）、`OnCastStart`（`0x1067310`）、`BuffDuringCastingFixed::OnCastFinish`（`0x1066E20`）、`OnCastStart`（`0x1066EA0`）、`OnEvent`（`0x1067010`）<br>`BuffAfterAffecting::OnEvent`（`0x1066800`）、`OnStopAffect`（`0x1066880`）、`OnTick`（`0x1066A10`）、`BuffToOwnerDuringAbility::OnEvent`（`0x10683E0`）<br>`ActionToOwner::OnCastStart`（`0x104BCF0`）、`_RunActions`（`0x104BDF0`）、`ExtraAbilities::OnEvent`（`0x10865B0`）、`SetData`（`0x1086720`）<br>`AbilityEventCounter::ConsumeEventCount`（`0x1063780`）、`DealCountEvent`（`0x10638D0`）、`DiscardRemainingCount`（`0x10639B0`）、`OnEvent`（`0x10642A0`）、`OnTick`（`0x10644A0`）、`RecoverEventCount`（`0x1064610`）、`SetData`（`0x10647E0`）、`get_maxCount`（`0x10651B0`）、`get_reachEnd`（`0x1065340`）、`get_remainingCount`（`0x10655C0`）<br>`UpdateAtkScaleFromSourceData::OnCastStart`（`0x10A9F30`）、`OnEvent`（`0x10AA0F0`）、`UpdateAtkScaleByTraitData::OnCastStart`（`0x10A9BD0`）、`SetData`（`0x10A9DC0`）、`UpdateHealScaleByTraitData::OnCastStart`（`0x10AB430`）、`SetData`（`0x10AB640`）、`Heal::ApplyElementHealScaleForElementHealNode`（`0xF8DAA0`）<br>`SharedCharacterRangeBehaviour::OnCharacterAttackRangeUpdate`（`0x10A5CB0`）、`OnEvent`（`0x10A5E10`）、`SetData`（`0x10A6040`）、`_UpdateRangeCollider`（`0x10A67B0`） | 底座回调先后序与 `_interruptAbilityOnDetach` 默认 `false`、5 大 Buff 行为组件托管与残留边界、宿主动作、弹匣计次与省弹事件、附属能力、3 类倍率注入与共享范围双缓冲碰撞体 |
