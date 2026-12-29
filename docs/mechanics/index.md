# 明日方舟wiki

<p class="wiki-meta-note">数据基线：国服 Client 2.8.01 / Hotupdate 26-12-04（Data 80.2.0）</p>

本 wiki 基于客户端代码与原生配置表整理《明日方舟》核心战斗机制。顶部搜索框（`Ctrl` / `⌘` + `K`）支持按中文词条、Buff 键名、属性槽与 C# 符号全文检索。

- [明日方舟核心机制速览（For Agent）](./FOR_AGENT.md)：用平直自然语言概括玩家默认内化的全部核心玩法前提与隐藏规则，适合 AI Agent 或未玩过本作的读者快速了解基础规则。
- [全量 ID 与名称速查表](./ID_LOOKUP.md)：干员、召唤物与装置、敌人、技能、天赋、模组与全局 Buff 的双向 `ID ↔ 名称` 实时检索页（支持多关键词与一键复制）。
- [全量 Action.Nodes 节点速查表](./status/action-nodes-catalog.md)：收录全部 1,626 个具体 `Action.Nodes` 节点，提供中文摘要、序列化字段、`buff_template_data` 引用与 `Execute` 偏移定位。
- [能力组件与环境管理器速查表](./LONGTAIL_CATALOG.md)：收录全部 295 个具体 `Torappu.Battle.Abilities` 能力组件与 80 个 `GlobalEnvSystem.EnvManager` 环境管理器，支持多关键词与关卡代号检索。
- [核心战斗系统架构](./ARCHITECTURE.md)：战斗各子系统的职责边界、依赖关系与跨模块协作路径。
- [术语表](./GLOSSARY.md)：核心战斗概念、客户端标识符、常用属性槽位、元素损伤参数、官方 `ba.*` 词条与引擎缩写对照。
- [常见 Buff 键名与通用 BSON 模板](./status/buff-keys-reference.md)：`buff_table.json` 全量 115 条全局 Buff、名称差异与常见 BSON 模板链路。

## 知识域导航

### 引擎基础

- [帧循环与单帧执行顺序](./engine/frame-loop.md)：30 Hz 逻辑帧推进顺序、对象排序与同帧生灭、计时器、`FixedEventHandler` 确定性事件队列与输入队列。
- [定点数与随机数](./engine/fixed-point-and-rng.md)：Q32.32 定点数 `FP`、银行家舍入、容差比较、双 RNG 流与 PRD 伪随机。
- [2D 动态碰撞树（TPhysic2D）](./engine/tphysic2d.md)：移植自 Box2D 的纯 C# 双动态 AABB 树、`float`/`Vector2` 胖盒双层滞回与 AVL 旋转平衡，服务于阻挡宽相查询、敌军分离力与对立索敌，并厘清与 Unity `Physics2D` 的分工。
- [战斗加载与战前装配](./engine/battle-loading.md)：编队转换与 `uniqueId` 位掩码、`BattleLoader` 11 态预载与 `ResourceCollector`、主控启动时序与 14 项局内单例容器。
- [全局事件总线与全局黑板](./engine/event-bus-and-blackboard.md)：`EventPool` / `BattleEventCenter` 双池分发、全量 65 项 `BattleEvent` 编目与 7 频道 `BattleGlobalBlackboard`。
- [本地反作弊与战斗快照](./engine/anticheat-and-snapshots.md)：`ClientAntiCheatChecker` 本地抽检、六类混淆快照、结算加密验签、本地配置表防篡改验签与特殊模式校验。

### 数值与结算

- [属性系统与面板四乘区](./combat/attributes.md)：38 项属性槽、四乘区公式、鼓舞与虚弱、攻速/移速换算与属性修饰器。
- [伤害计算与防护管线](./combat/damage.md)：物理/法术/真实/元素伤害公式、先固定后比例穿透、5% 保底、命中/闪避、脆弱/庇护、护盾/固定减免/屏障与生命流失。
- [治疗与生命回复](./combat/heal-and-recovery.md)：常规治疗事件链、禁疗与过量转屏障，以及绕过治疗通道的生命回复（缓回）。
- [元素损伤与爆发机制](./combat/elemental-damage.md)：元素损伤倒计数、损伤抵抗与元素抗性、损伤屏障、五大元素敌我爆发参数与冷却恢复。

### 单位与行动

- [实体体系与单位状态机](./unit/entity-and-states.md)：`BObject` 至 `Character / Enemy / Token / Trap` 继承体系、单位状态流转、形态切换与假死重生。
- [敌人机制](./unit/enemy.md)：普通/精英/领袖（Boss）三级分类与引擎规则边界、多阶段假死重生与血量阈值切形态、巨型领袖与大血条机关代理、高度层浮空、特化敌人派生及代表性领袖拆解。
- [召唤物、装置与友方机制](./unit/token-and-trap.md)：干员召唤物（宿主联动、受疗分类、叠放合体与流形）、地图装置与站桩 NPC（路障地块改写、主动技、阵营夺取与多格复合），以及乌萨斯平民、斗士塔露拉、矿工游击队等走 `Enemy` 底座的可行动友方/中立单位机制。
- [天赋体系与模组装配](./unit/talents-and-equips.md)：54 类 `BasicTalent` 派生体系、Root/Mode 与 `UnitDataFlowConfig` 装配、重生假死与双层沉默、纯随机攻击替换、以及 `UniEquip` 模组融合/预制体注入与独立最终加法白值层。
- [能力组件与条件触发器](./unit/ability-components.md)：`ToggleablePassiveBuffAbility` 与 30 类条件 `Checker`、地块附着监听与动态范围监听、`StealAttributeAbility` 属性窃取、`ModifierSplitter` 多段拆分与受击分摊、以及 `AbilitySelectableGroup` 多路能力选择。
- [攻击节拍、攻速取整与 Spine 同步](./unit/attack-rhythm.md)：攻速公式、冷却主导（`k + 1`）与动画接力双轨周期、Spine 逻辑帧推进、打断与冷却重置。
- [技能系统总览](./unit/skill/index.md)：从配置与预制体装配到运行生效的端到端管线（细分专题：[配置、Prefab 装配与黑板注入](./unit/skill/assembly.md) · [技力（SP）与触发准入](./unit/skill/sp-and-trigger.md) · [生命周期、27 类派生体系与 20 类 Behaviour](./unit/skill/lifecycle-and-subclasses.md) · [Ability 执行桥接与敌方技能](./unit/skill/execution-and-enemy.md) · [技能分析示例](./unit/skill/cases.md)）。

### Buff 与状态

- [Buff 生命周期、覆盖仲裁与 ActionNode](./status/buff-system.md)：Buff 生命周期、5 种覆盖仲裁、事件总线、三层黑板、属性快照、`ActionNode` 执行模型与 `TNodeAction` 双源加载展平。
- [高频 Action.Nodes 动作节点词典](./status/action-nodes.md)：`buff_template_data` 全量 45,052 节点实例频次统计、12 种目标解析与 37 个核心逻辑节点精确执行分支。
- [异常状态与抵抗免疫](./status/abnormal-states.md)：46 项单项异常与 4 项组合状态、免疫与反制、状态抵抗与逐异常抗性、状态机抢占及累积免疫。
- [常见 Buff 键名与通用 BSON 模板](./status/buff-keys-reference.md)：`buff_table.json` 全量 115 条全局 Buff、名称差异、寒冷/冻结、噩梦/麻痹、五大元素爆发（敌我 10 套）及常见状态 BSON 模板链路。

### 索敌与弹道

- [索敌、可选性与目标选择](./targeting/target-selection.md)：隐匿/迷彩与反隐、不可选中过滤、默认索敌与嘲讽排序、`FilterUtil` 83 种过滤排序、104 类选择器与 43 类校验器。
- [攻击范围与盲区视野](./targeting/range-and-vision.md)：网格范围旋转、盲区视野 3 射线遮挡、巨型单位多占格判定与 25 类 `Range` 子类目录。
- [弹道系统](./targeting/projectiles.md)：弹道生命周期、攻击力缓存、124 类弹道行为组件（弹射/链式/轨迹/多段变轨/连线/拦截）与光环拦截。

### 地图、阻挡与位移

- [地图地块、SPFA 寻路与多层地图](./map/map-and-pathfinding.md)：地块掩码、SPFA 流场寻路、防穿角、避障分离力、传送带、大地图与多层地图隔离。
- [阻挡机制与重平衡](./map/blocking.md)：阻挡半径、阻挡优先级、多阻挡偏移分配与脱离阻挡。
- [推拉位移、失衡物理与落穴](./map/shift-physics.md)：重量与推拉力度公式、Physics2D 失衡物理、高台碰撞、落穴与传送免疫。

### 局内调度与玩法系统

- [费用、待部署区与再部署](./stage/cost-and-deck.md)：自然回费、负费用下限、手牌双容器（`DeckBuff` / 三趟 `CardBuff`）、`m_hiddenBy` 显隐栈、`DeckRawCostOverrideManager` 原始费用覆写、`COMBO_DRAW`、部署透传与典型敌我手牌交互示例。
- [波次调度、敌人组与胜负](./stage/waves-and-enemies.md)：刷怪波次与检查点、随机敌人组与 `PackKey`、隐藏组仲裁与权重占位、分支波次与目标生命胜负判定。
- [代理指挥与操作录制](./stage/auto-replay.md)：开局随机种子注入、手操录制、`BattleLogger.Journal`、代理回放对齐与失步自愈。
- [关卡脚本、战中演出与剧情控制](./stage/level-script-and-opera.md)：`LevelScript` 节点图脚本引擎、`Opera` 战中清场/改图/运镜演出、`Dialog`/`Timeline` 对话锁费与教学指令拦截器。
- [全局 Buff、环境系统与符文](./stage/global-buff-and-runes.md)：战前符文预处理、跨再部署全局 Buff、通用环境触发/地块标记底座（`PeriodicTriggerManager` / `TileMarkManager` 等）与免疫共享。

### 特殊模式

- [特殊玩法模式覆写](./modes/README.md)：常驻特殊玩法模式总索引（含规划中的生息演算 V3、保全派驻）。
- [集成战略（肉鸽）战前管线](./stage/roguelike-pipeline.md)：`unKeepBuff` 外围映射与 59 个肉鸽处理器叠加规则。
- [卫戍协议（自走棋模式）](./modes/autochess.md)：客户端仿真与服务端权威边界、三子场景、自动部署与 15 类自动施法、符文/盟约叠层、战中换人、Boss 协同锁步与超时制裁。

### 特殊机制

- [特殊机制专题](./special/README.md)：按主题集群分类的特殊机制索引与候选方向。
- [视野与迷雾](./special/vision-and-fog.md)：生息演算视野迷雾与残余视野（`ViewRangeFogManager`）、主线 12 章《惊霆无声》视野与鉴定（`Mainline12SightManager`）。
- [黑夜](./special/night-map.md)：《长夜临光》黑夜照明地块掩码、干员视野扩展与城市霓虹（`NightMapController`）。
- [月光](./special/moonlight.md)：《无忧梦呓》双月月光旋转照射、隐匿解除与月影之茧/干员遮光截断（`Act45SideManager`）。
- [高危污染](./special/high-risk-pollution.md)：主线 16 章《反常光谱》严重污染设施、高危污染隐匿与禁部署、矿工游击队临时清除（`Mainline16Manager`）。
- [病害与田地](./special/polluted-area.md)：《怀黍离》田地病害值缓存与释放、水域连通域、阻流阀隔断与泵站净水/传染（`PollutedAreaManager`）。
- [溟痕](./special/creep-tile.md)：溟痕地块蔓延传播、敌我交互与清除判定（`CreepTile`）。
- [沙尘暴](./special/sandstorm.md)：《源石尘行动》与生息演算沙尘暴风向、土石结构掩体投影与侵蚀（`StormManager`）。
- [雷暴与落雷](./special/thunderstorm.md)：雷暴落雷周期预警、三大落雷规则与两趟引雷重定位（`LightningManager`）。
- [重整束流](./special/reformed-flux.md)：《尘影余音》重整束流传导、干员朝向折射、回音壁反射与防成环路由（`MagicCircuitController`）。
- [Fever 机制](./special/fever-system.md)：Ave Mujica 联动全局 Fever 能量累积、爆发倒计时与非爆发期零衰减（`FeverSystemManager`）。
- [Spine 动画逻辑与 .skel 关键帧同步](./special/spine-animation-and-skel.md)：Spine 3.8 `.skel` 二进制结构与 `useLazyLoad` 懒解码、30Hz 批处理并行姿态/网格分离、`EventTimeline` 左开右闭区间与 `float32` 漂移边界、`BakeMuzzleController` 皮肤防漂移及真实 `.skel` 实测样本。
