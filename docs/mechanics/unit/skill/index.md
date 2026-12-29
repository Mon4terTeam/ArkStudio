# 技能系统总览

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[实体体系与单位状态机](../entity-and-states.md) · [攻击节拍、攻速取整与 Spine 同步](../attack-rhythm.md) · [Buff 生命周期与容器机制](../../status/buff-system.md) · [Action.Nodes 动作节点系统](../../status/action-nodes.md) · [弹道组件与选择器体系](../../targeting/projectiles.md) · [术语表](../../GLOSSARY.md)

《明日方舟》的技能系统由**配置与预制体装配**、**技力（SP）与触发准入**、**运行态状态机与 Behaviour 扩展**以及**`AbilityStandard` 底层执行桥接**四层串联而成。我方干员与召唤物采用 `BasicSkill` 体系（1 基类 + 27 子类 + 20 类 `BasicSkill.Behaviour`），敌方单位采用挂载于 `Enemy.CombatWrapper` 下的轻量 `EnemySkill` 体系（1 基类 + 1 可变冷却子类 + 2 类 `EnemySkill.Behaviour`），两者共享同一套 `Entity.SpController` 技力控制器与 `AbilityStandard` 能力执行底座，并在底层统一经由 `buff_template_holder` BSON 动作节点图、弹道与属性修饰器落地生效。

![技能系统从配置装配到运行生效的端到端管线](../../diagrams/unit-skill-pipeline.svg)

---

## 1. 专题目录与职责划分

| 专题文档 | 覆盖范围 |
|---|---|
| [配置、Prefab 装配与黑板注入](./assembly.md) | `character_table` / `skill_table` 配置结构、战前 18 类 Skill Rune 与 `Deck` Dummy 覆写、`Character` 实例化与黑板合并顺序、`[uc]skills` 预制体真实组件树，以及 `BasicTalent` / `SkillSubTalents` / `UniEquipUtil` 模组挂载。 |
| [技力（SP）与触发准入](./sp-and-trigger.md) | `Entity.SpController` 自然/攻击/受击/复合回复与双拦截开关、`SpType = 8`、`PlayerOperationQueue` 手操队列与自动触发链路、`IsTriggerable` / `IsAvailable` 准入总闸与 `EnsureSkillOnInAbnormalState` 异常自解条件。 |
| [生命周期、27 类派生体系与 20 类 Behaviour](./lifecycle-and-subclasses.md) | `UseSkill` 分流、`SkillState` 与 `ChantBeforeSkill` 吟唱、扣 SP 与前摇静默退费、打断保护与 `OnCastFinish` 延迟收尾、全部 27 个 `BasicSkill` 子类与 20 个 `BasicSkill.Behaviour`、充能/蓄力/过载/弹药/应变/移动重部署/Fever 专项规则。 |
| [Ability 执行桥接与敌方技能](./execution-and-enemy.md) | `AbilityStandard` 施放主干与事件广播、6 类能力组合器与 106 类 `AbilityStandard.Behaviour`、`BuffData.templateKey` 到 BSON 动作节点图的桥接，以及 `EnemySkill` 与 `Enemy.CombatWrapper` 优先级冷却调度体系。 |
| [技能分析示例](./cases.md) | 15 个覆盖不同子类、Behaviour、能力组合器与 BSON 动作节点模式的干员技能，从配置表、预制体组件树到运行生效的完整结构分析。 |

---

## 2. 三大子体系分工

| 体系 | 核心基类与体量 | 职责边界 |
|---|---|---|
| **我方技能**<br>`BasicSkill` | 1 基类 + 27 子类 + 20 类 `BasicSkill.Behaviour`（[dump.cs](../../assets/il2cpp/dump.cs) `L437822`） | 挂载于 `Character.m_skill (0x3E8)`；承接手操/自动/普攻替换/部署/附着触发，驱动 `Character.States.SkillState`、`UnitMode` 切换、SP 扣减、过载与弹药计次及中断收尾。 |
| **能力执行底座**<br>`Ability` / `AbilityStandard` | 176 个 `Ability` 子类 + 106 个 `AbilityStandard.Behaviour`（`L377629` / `L378402`） | 作为 `BasicSkill.m_ability (0xC0)` 与 `EnemySkill.m_mainAbility (0x58)` 的实际执行体；负责选靶时机、协程前后摇、`AbilityStandard.Event` 广播、组合器路由以及向 `BuffContainer` / `Action.Nodes` / `Projectile` 派发效果。 |
| **敌方技能**<br>`EnemySkill` | 1 基类 + 1 子类 + 2 类 `EnemySkill.Behaviour`（`L396793`） | 挂载于 `Enemy.m_allSkills (0x490)` 与降序优先级表 `Enemy.m_skills (0x528)`；无独立 `SkillState`，直接由 `Enemy.CombatWrapper._PickAbility` 按 `priority` 与受 `slowDown` 缩放的冷却/SP 门槛挑出并交由 `CombatState` 施放。 |

---

## 3. 原生配置表全量统计与常量

### 3.1 `skill_table.json` 分布（`1,919` 技能 / `11,401` 等级条目）

以下统计来自 [skill_table.json](../../assets/client_data/skill_table.json) 全量扫描（`Hidden` 全部为 `false`）：

| 维度与取值 | 等级条目数（n=11,401） | 技能数（按 Lv1, n=1,919） | 语义说明 |
|---|---:|---:|---|
| **`SkillType = 1`**<br>`MANUAL` | 6,984（61.26%） | 764（39.81%） | 手动开启技能 |
| **`SkillType = 2`**<br>`AUTO` | 2,895（25.39%） | 516（26.89%） | 满足条件时自动触发 |
| **`SkillType = 0`**<br>`PASSIVE` | 1,522（13.35%） | 639（33.30%） | 常驻被动或部署触发（含大量单级 `sktok_*`） |
| **`SpType = 1`**<br>`INCREASE_WITH_TIME` | 8,132（71.33%） | 1,060（55.24%） | 自动随时间回复 |
| **`SpType = 8`**<br>`1 << NEVER_USE` | 1,841（16.15%） | 702（36.58%） | 不使用 SP 充能系统（`SpCost = 0`） |
| **`SpType = 2`**<br>`INCREASE_WHEN_ATTACK` | 1,216（10.67%） | 122（6.36%） | 攻击回复 |
| **`SpType = 4`**<br>`INCREASE_WHEN_TAKEN_DAMAGE` | 212（1.86%） | 35（1.82%） | 受击回复 |
| **`DurationType = 0 / 1`**<br>`NONE` / `AMMO` | 11,020 / 381 | 1,880 / 39 | 常规计时或瞬发永续 / 弹药限次计数 |
| **`Duration > 0 / == 0 / -1.0`**<br>持续时长区间 | 5,817 / 2,608 / 2,976 | 649 / 686 / 584 | 有限秒数 / 瞬发单次 / 无固定计时上限（全表负值均为 `-1.0`） |

- **充能上限**：`MaxChargeTime > 1` 共 **105** 个技能（`690` 条等级，含 `2/3/4/5` 层充能；其中 `63` 个技能随等级递增充能层数）。典型样本如 `skchr_pinecn_1`（`SkillType=1, SpType=1, SpCost=9, MaxChargeTime=3`）与 `skchr_akkord_1`（`SkillType=2, SpType=1, SpCost=8, MaxChargeTime=2`）。
- **技能范围覆写**：`RangeId != null` 共 **450** 个技能（`2,913` 条等级，覆盖 `52` 种 `RangeId`，高频为 `x-4`、`x-1`、`x-2`、`x-5`）。
- **典型形态样本**：弹药技 `skchr_wisdel_3`（`SkillType=1, DurationType=1, Duration=-1.0, SpCost=50, InitSp=40, attack@trigger_time=6.0`）；过载技 `skchr_horn_3`（`SkillType=1, Duration=24.0, SpCost=35, InitSp=25`，携带 `horn_s_3[overload_start].*` 黑板组）。
- **干员与敌方基线**：[character_table.json](../../assets/client_data/character_table.json) 共 `1,443` 条角色/召唤物记录（`1,262` 个拥有 `Skills` 列表，累计 `2,134` 个技能槽），基础面板默认 `AttackSpeed = 100.0`、`SpRecoveryPerSec = 1.0`、`BaseAttackTime` 按职业分支设定（如 `0.85` / `1.0` / `1.2` / `1.3` / `2.1`）；[enemy_database.json](../../assets/client_data/enemy_database.json) 共 `2,254` 个敌人 ID，其中 `882` 个配置了 `Skills`（`1,833` 条）、`316` 个配置了 `SpData`（如 `enemy_10023_vtsnky` 定义 `{SpType:2, MaxSp:3, InitSp:0, Increment:1.0}` 与 `SpCost:3`）。

### 3.2 核心常量

- **`Torappu.Battle.Consts` / `Defaults`**：`OVERLOAD_RATIO = 0.5`、`CHARACTER_SKILL_RETRIGGER_KEY = "skill_retrigger"`、`UNIT_SP_REDUCE_DELTA = 1`、`DEFAULT_SP_COST_PER_SEC = 1`；
- **`FeverGameData`**：`FeverNeed = 450.0`、`FeverDuration = 20.0`。

---

## 4. 核心枚举与关键结构偏移速查

### 4.1 核心枚举

| 枚举名（[dump.cs](../../assets/il2cpp/dump.cs)） | 枚举成员与数值 |
|---|---|
| **`Torappu.SpTypeIndex`**<br>`L1519117` | `INCREASE_WITH_TIME = 0`, `INCREASE_WHEN_ATTACK = 1`, `INCREASE_WHEN_TAKEN_DAMAGE = 2`, `NEVER_USE = 3`, `E_NUM = 4` |
| **`Torappu.SpType`**<br>`L1519129`（位掩码） | `NONE = 0`, `INCREASE_WITH_TIME = 1`, `INCREASE_WHEN_ATTACK = 2`, `INCREASE_WHEN_TAKEN_DAMAGE = 4`, `ATTACK_OR_DAMAGE = 6`, `ALL = 7`；配置表被动无 SP 对应 `1 << 3 = 8` |
| **`Torappu.SkillType`**<br>`L1519165` | `PASSIVE = 0`, `MANUAL = 1`, `AUTO = 2` |
| **`Torappu.SkillDurationType`**<br>`L1519175` | `NONE = 0`, `AMMO = 1` |
| **`Torappu.Battle.SkillTriggerReason`**<br>`L377140` | `ManualOrReplay = 0`, `Remote = 1` |
| **`Ability.FinishReason`**<br>`L377617` | `NORMAL_EXIT = 0`, `INTERRUPTED = 1`, `OWNER_DEAD = 2`, `TARGET_DEAD = 3`, `PALSY = 4` |
| **`AbilityStandard.Event`**<br>`L378170` | `ON_ATTACHED = 0`, `ON_DETACHED = 1`, `ON_CAST_START = 2`, `ON_CAST_END = 3`, `ON_SPELL_ON = 4`, `ON_SPELL_END = 5`, `ON_ATTACK_FINISH = 6`, `ON_ATTACK_CHECK_POINT = 7`, `ON_OVERLOAD = 8` |
| **`Torappu.AbnormalFlag`**（技能相关）<br>`L1518851` | `STUNNED = 0`, `SP_RECOVER_STOPPED = 1`, `SILENCED = 12`, `FROZEN = 16`, `FORCE_DISARMED = 18`, `SKILL_NOT_ACTIVATABLE = 24`, `LEVITATE = 25`, `SP_MODIFY_STOPPED = 29`, `SKILL_ACTIVABLE_IN_ABNORMAL = 34`, `PALSY = 39`, `DOZE = 43` |

### 4.2 关键数据结构字段偏移

| 类名（[dump.cs](../../assets/il2cpp/dump.cs)） | 关键字段与偏移 |
|---|---|
| **`Torappu.SpData`**<br>`L193595` | `0x10 spType`、`0x18 levelUpCost`、`0x20 maxChargeTime (ObscuredInt)`、`0x34 spCost (ObscuredInt)`、`0x48 initSp (ObscuredInt)`、`0x5C increment (ObscuredFloat)`、`0x78 m_incrementsForAllSpTypes (float[])` |
| **`Torappu.SkillData`**<br>`L193669` | `0x10 name`、`0x18 skillId`、`0x20 rangeId`、`0x30 level`、`0x40 skillType`、`0x44 durationType`、`0x48 spData`、`0x50 prefabKey`、`0x58 duration`、`0x60 blackboard`、`0x68 isPrefabKeyOverridden` |
| **`Entity.SpController`**<br>`L397122` | `0x10 m_spType`、`0x18 m_owner`、`0x20 m_spCost (ObscuredInt)`、`0x38 m_increments (float[])`、`0x40 m_spRecoverTimer (PrecisePeriodicTimer)` |
| **`Torappu.Battle.BasicSkill`**<br>`L437822` | `0x90 m_triggerCnt`、`0x98 m_waitForSkillEnd`、`0x99 m_isEarlyFinished`、`0x9A m_isOverloaded`、`0xA8 m_owner`、`0xB0 m_data`、`0xB8 m_attackBlackboard`、`0xC0 m_ability`、`0xD8 m_behaviours`、`0xE0 m_chantBehavior`、`0x118 blackboard` |
| **`Torappu.Battle.EnemySkill`**<br>`L396793` | `0x18 _familyMask`、`0x20 _trigger`、`0x3C m_spCost`、`0x40 m_triggerCnt`、`0x48 m_cooldownTimer (PeriodicTimer)`、`0x58 m_mainAbility`、`0x68 m_behaviours`、`0x80 data`、`0x88 owner` |
