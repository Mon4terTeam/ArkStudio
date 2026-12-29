# 核心战斗系统架构

<p class="wiki-meta-note">基线：Client 2.8.01 / Hotupdate 26-12-04（Data 80.2.0） · 代码索引来源：dump.cs</p>

本文说明《明日方舟》核心战斗引擎（`Torappu` / `Torappu.Battle*`）的整体架构划分，明确 **7 大知识域** 的职责边界、跨系统依赖关系及核心 C# 类入口。

---

## 1. 系统架构总览

![核心战斗系统架构（7 大知识域依赖关系）](./diagrams/architecture-overview.svg)

### 跨模块协作示例：一次攻击的完整结算流程

![一次攻击从起手到结算的端到端核心管线](./diagrams/battle-attack-end2end.svg)

---

## 2. 七大核心知识域

### 引擎基础（`engine/`）

- **词条入口**：[帧循环与单帧执行顺序](engine/frame-loop.md) · [定点数与随机数](engine/fixed-point-and-rng.md) · [2D 动态碰撞树（TPhysic2D）](engine/tphysic2d.md) · [战斗加载与战前装配](engine/battle-loading.md) · [全局事件总线与全局黑板](engine/event-bus-and-blackboard.md) · [本地反作弊与战斗快照](engine/anticheat-and-snapshots.md)
- **核心职责**：30 Hz 逻辑帧推进顺序、`BattleController` 主控状态机、对象注册与按 `instanceUid` 升序遍历、Q32.32 定点数 `FP` 运算与银行家舍入、确定性/非确定性双 RNG 流（`s_randomImp` / `s_randomTrivial`）、PRD 伪随机及延迟回收容器。
- **核心类索引**：
  - `Torappu.Battle.BattleController`（`dump.cs:L386836`，407 methods）及 `BattleController.State`（`L386389`）
  - `Torappu.Battle.ObjectManager`（`L428271`：`OnFixedUpdate 0x95B5B0`、`OnLateFixedUpdate 0x95B7E0`）
  - `Torappu.Battle.BObject`（`L389536`）
  - `Torappu.FP`（`L1526054`）、`Torappu.TSMath`（`L1526319`）、`Torappu.MathUtil`（`L1525562`）
  - `Torappu.Battle.BattleRandomFactory`（`L427314`）、`Torappu.Battle.BattleRandomWrapper`（`L427326`）

### 数值与结算（`combat/`）

- **词条入口**：[属性系统与面板四乘区](combat/attributes.md) · [伤害计算与防护管线](combat/damage.md) · [治疗与生命回复](combat/heal-and-recovery.md) · [元素损伤与爆发机制](combat/elemental-damage.md)
- **核心职责**：38 个 `AttributeType` 槽位语义与战前白值装配、四乘区公式 `(((raw + Dp) * Max(0, Dt)) + Fp) * Ft` 与 `ProcessFinalScaler`、物理/法术/真实/元素伤害与穿透保底、`Modifier` 事件链与护盾/屏障/生命流失/锁血/负血量结算、治疗与生命回复双通道、五大元素损伤倒计数与爆发周期。
- **核心类索引**：
  - `Torappu.Battle.Attributes`（`L385257`：`_CalculateAttributeValue 0x685310`、`AddModifier 0x682A00`）、`Torappu.AttributeType`（`L1518804`）、`Torappu.AttributesCalculator`
  - `Torappu.Battle.BattleFormula`（`L388971`：`CalculateDamage 0x6B9EA0`、`CalculateDamageInternal 0x6B9680`、`CalculateElementDamage 0x6BA5F0`、`CalculateHeal 0x6BA700`）
  - `Torappu.Battle.Modifier`（`L427608`）、`Torappu.Battle.DamageType`（`L376851`）、`Torappu.Battle.ElementType`（`L376882`）
  - `Torappu.Battle.Entity`（`ApplyModifier 0x733590`、`DoApplyModifier 0x7353D0`、`OnTakeDamage 0x766220`）与 `Entity.EPController`
- **客户端数据**：[gamedata_const.json](assets/client_data/gamedata_const.json)、[ep_breakbuff_table](assets/client_anon/ep_breakbuff_table1cdc7b)。

### 单位与行动（`unit/`）

- **词条入口**：[实体体系与单位状态机](unit/entity-and-states.md) · [敌人机制](unit/enemy.md) · [召唤物、装置与友方机制](unit/token-and-trap.md) · [天赋体系与模组装配](unit/talents-and-equips.md) · [能力组件与条件触发器](unit/ability-components.md) · [攻击节拍、攻速取整与 Spine 同步](unit/attack-rhythm.md) · [技能系统总览](unit/skill/index.md)（[装配与黑板](unit/skill/assembly.md) · [SP 与触发](unit/skill/sp-and-trigger.md) · [生命周期与子类](unit/skill/lifecycle-and-subclasses.md) · [Ability 桥接与敌方技能](unit/skill/execution-and-enemy.md) · [技能分析示例](unit/skill/cases.md)）
- **核心职责**：`BObject → Entity → Unit → Character/Enemy` 及 `Token/Trap` 继承体系、单位状态机与假死重生、`UnitMode` 形态切换、54 类 `BasicTalent` 天赋体系与 `UniEquip` 模组装配、`Ability` 攻速公式与 30 FPS 帧取整/动画接力、Spine 逻辑帧推进与打断重置、`BasicSkill` / `EnemySkill` / `SpController` 与各类技能形态。
- **核心类索引**：
  - `Torappu.Battle.Entity`（`L397667`）、`Torappu.Battle.Unit`（`L467330`）、`Torappu.Battle.Character`（`L458774`）、`Torappu.Battle.Enemy`（`L462096`）、`Torappu.Battle.Token`（`L466501`）、`Torappu.Battle.Trap`（`L466904`）
  - `Torappu.Battle.BasicTalent`（54 子类）、`Torappu.Battle.UnitDataFlowConfig`、`Torappu.Battle.UniEquipUtil`
  - `Torappu.Battle.Ability`（`L377628`）、`Torappu.Battle.AbilityStandard`（`L378401`）、`SpineAnimator` / `SpineAnimatorBatchUpdater`
  - `Torappu.Battle.BasicSkill`（`L437820`）、`Torappu.Battle.EnemySkill`（`L396791`）、`Torappu.SpData`（`L193595`）

### Buff 与状态（`status/`）

- **词条入口**：[Buff 生命周期与 ActionNode](status/buff-system.md) · [高频 Action.Nodes 动作节点](status/action-nodes.md) · [全量 Action.Nodes 节点速查表](status/action-nodes-catalog.md) · [异常状态与抵抗免疫](status/abnormal-states.md) · [常见 Buff 键名与通用 BSON 模板](status/buff-keys-reference.md)
- **核心职责**：`BuffContainer` 双缓冲容器与生命周期、5 种 `OverrideType` 覆盖仲裁、`EventPool` 事件总线、三层黑板与属性快照、`ActionNode`（1,709 个节点类）与 `buff_template_data`（9,325 份 BSON 模板）、46 项 `AbnormalFlag` 与 4 项 `AbnormalCombo` 引用计数、状态抵抗与逐异常抗性、免疫/反制、状态机抢占及累积免疫。
- **核心类索引**：
  - `Torappu.Battle.Buff`（`L390792`：`OnTick 0x6C75A0`）、`Torappu.Battle.Buff.BuffContainer`（`L389827`）、`Torappu.Battle.BuffDB`（`L472827`）
  - `Torappu.Blackboard`（`L167351`）、`Torappu.EventPool<TEnum>`（`L1528252`）、`Torappu.Battle.Action.ActionNode`（`L577010`）、`Torappu.Battle.Action.Nodes`（`L632955`）
  - `Torappu.AbnormalFlag`（`L1518850`）、`Torappu.AbnormalCombo`（`L1518904`）、`Torappu.Battle.AbnormalImmuneShareManager`（`L405692`）

### 索敌与弹道（`targeting/`）

- **词条入口**：[索敌、可选性与目标选择](targeting/target-selection.md) · [攻击范围与盲区视野](targeting/range-and-vision.md) · [弹道系统](targeting/projectiles.md)
- **核心职责**：可选性判定（隐匿/迷彩/反隐、不可选中、沉睡/无敌、空地掩码）、默认索敌排序与仇恨规则（阻挡、嘲讽等级 `tauntLevel`、剩余路径距离、部署顺序）、高阶选择器与 Tie-Breaker、网格范围旋转与盲区视野、`Projectile` 运动追踪、攻击力缓存与光环拦截。
- **核心类索引**：
  - `Torappu.Battle.TargetSelector`（`L453104`：`ValidateTarget 0xA98C90`）、`Torappu.Battle.AdvancedSelector`（`L447299`）
  - `Torappu.Battle.TargetOptions`（`L452970`）、`Torappu.Battle.Range`（`L447101`）
  - `Torappu.Battle.Projectile`（`L430003`）及 `Torappu.Battle.Projectiles.*`（124 types）

### 地图、阻挡与位移（`map/`）

- **词条入口**：[地图地块、SPFA 寻路与移动](map/map-and-pathfinding.md) · [阻挡机制与重平衡](map/blocking.md) · [推拉位移、失衡物理与落穴](map/shift-physics.md)
- **核心职责**：`Map` / `Tile` 网格坐标系与通行/部署掩码、`SPFA` 多源流场寻路与 Bresenham 视线防穿角、`MoveController` 移动力/避障分离力/传送带、阻挡半径与 `BlockManager` / `BlockBalancer` 分配重平衡、重量与推拉力度转换、`UnbalanceState` 失衡物理、高台碰撞、落穴与传送免疫。
- **核心类索引**：
  - `Torappu.Battle.Map`（`L421967`）、`Torappu.Battle.Tile`（`L425976`）、`Torappu.Battle.SPFA`（`L423946`：`_RaycastBresenhamLine 0x9144E0`）
  - `Torappu.Battle.MoveController`（`L428138`）、`Torappu.Battle.BlockManager`（`L465104`）、`Torappu.Battle.BlockBalancer`（`L471715`）
  - `Torappu.Battle.BattleFormula`（`CalculatePushForce 0x6BB0B0`、`CalculatePullForce 0x6BAD80`）、`Torappu.Battle.IPhysicObject`

### 局内调度与玩法系统（`stage/`）

- **词条入口**：[费用、待部署区与再部署](stage/cost-and-deck.md) · [波次调度、敌人组与胜负](stage/waves-and-enemies.md) · [代理指挥与操作录制](stage/auto-replay.md) · [关卡脚本、战中演出与剧情控制](stage/level-script-and-opera.md) · [全局 Buff、环境系统与符文](stage/global-buff-and-runes.md) · [集成战略（肉鸽）战前管线](stage/roguelike-pipeline.md) · [特殊机制专题](special/README.md)
- **核心职责**：`Deck` / `Deck.Card` 手牌排序、双容器（`DeckBuff` / 三趟 `CardBuff`）、原始费用覆写、`COMBO_DRAW`、部署透传与再部署费用/冷却/返费、`BattleCostManager` 自然回费与负费用下限、`Scheduler` 波次/检查点/隐藏组调度、目标生命与胜负判定、`ReplayController` 代理回放与失步自愈、`RuneManager`（91 个内置符文类）、`GlobalBuff`、`GlobalEnvSystem` 及 `RoguelikeBattleManager`（59 个肉鸽外围处理器）。
- **核心类索引**：
  - `Torappu.Battle.Deck`（`L395449`）、`Torappu.Battle.BattleCostManager`（`L388806`）、`Torappu.Battle.Scheduler`（`L435773`）
  - `Torappu.Battle.BattleController.ReplayController`（`L386424`）、`Torappu.Battle.BattleLogger`（`L401097`）
  - `Torappu.Battle.GlobalBuff`（`L403039`）、`Torappu.Battle.GlobalEnvSystem`（`L405391`）、`Torappu.Battle.Runes.RuneManager`（`L515845`）、`Torappu.Battle.Roguelike.RoguelikeBattleManager`（`L518498`）
