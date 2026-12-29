# Ability 执行桥接与敌方技能

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[技能系统总览](./index.md) · [配置、Prefab 装配与黑板注入](./assembly.md) · [技力（SP）与触发准入](./sp-and-trigger.md) · [生命周期、27 类派生体系与 20 类 Behaviour](./lifecycle-and-subclasses.md) · [能力组件与条件触发器](../ability-components.md) · [敌人机制](../enemy.md) · [Buff 生命周期与容器机制](../../status/buff-system.md) · [Action.Nodes 动作节点系统](../../status/action-nodes.md) · [弹道组件与选择器体系](../../targeting/projectiles.md) · [术语表](../../GLOSSARY.md)

无论是我方干员/召唤物的 `BasicSkill.m_ability`（`0xC0`），还是敌方单位的 `EnemySkill.ability`（`<ability>k__BackingField`，`0x70`），技能的实际索敌、前后摇协程、事件广播、组合器调度与底层效果派发均统一经由 `Ability` / `AbilityStandard` 体系执行。敌方侧未设立独立 `SkillState`，而是通过轻量化的 `EnemySkill` 挂载于 `Enemy.CombatWrapper`，按优先级桶与受 `slowDown` 缩放的冷却/SP 门槛复用同一套 `Ability` 执行底座。

---

## 1. 架构总览

![AbilityStandard 执行桥接、能力组合器与 EnemySkill 调度对比](../../diagrams/unit-skill-ability-enemy.svg)

---

## 2. `Ability` / `AbilityStandard` 执行主干

### 2.1 装配与黑板隔离

`Ability`（[dump.cs](../../assets/il2cpp/dump.cs) `L377629`）与 `AbilityStandard`（`L378402`）在装配阶段完成唯一标识分配、黑板前缀隔离、信号 ID 拼接与行为组件初始化：

1. **`Ability.SetData`（`0x60C8D0`）**：调用 `BattleController.GenNextUniqueId()` 为实例分配全局唯一 `abilityUniqueId`（`0x80`），将 32 字节值类型 `Ability.Options`（含 `blackboard`、`signalId`、`rangeId`、`rangeRadius`、`familyGroup`）拷贝传入虚方法 `DoSetData(owner, options)`。
2. **`Ability.DoSetData`（`0x60B1B0`）**：
   - 绑定宿主 `m_owner`（`0x50`）；
   - **黑板前缀隔离**：当 `_metadata.blackboardPrefix`（`0x30+0x8`）非空时，调用 `Blackboard.GenerateBlackboardWithPrefix(options.blackboard, prefix)` 生成剥离前缀后的独立 `Blackboard`，写入 `this.blackboard`（`0x88`）并回写至局部 `options.blackboard` 副本；
   - 按 `_overrideSignalId`（`0x40`）格式化拼接最终 `signalId` 并保存整个 `this.options`（`0x98`）；
   - 若 `_selector`（`0x28`）非空，将隔离后的 `this.blackboard` 注入 `_selector.SetData`。
3. **`AbilityStandard.DoSetData`（`0x605850`）**：先调用基类 `Ability.DoSetData`，随后遍历 `m_behaviours`（`0x100`）向每个 `AbilityStandard.Behaviour` 传入隔离后的 `this.blackboard`，最后调用虚方法 `GeneratePurposeMask()` 计算并缓存 `m_purposeMask`（`0x10C`）。

### 2.2 施放入口与选靶时机

标准能力施放入口为 `AbilityStandard.CastToTarget`（`0x6046B0`）与 `AbilityStandard.CastDirectly`（`0x604110`），核心流程如下：

1. **无目标转发与宿主兜底**：
   - 若 `target == null && allowNoTarget == true`，`CastToTarget` 直接转发调用 `CastDirectly(finishCb, firstAttack)` 并返回；
   - 写入 `firstAttack`（`0x134`）；若 `target == null && selectTargetSource == SelectTargetSource.FROM_OWNER (1)`，则以 `m_owner.Lock()` 兜底填充 `target`。
2. **前置校验与输入记录**：校验 `target != null && isReady && _CheckGameObjectActiveBeforeCast()`；通过后先调用 `CleanupForNextCast()` 清理上一轮残余数据，再将 `(target.mapPosition, ObjectPtr.Wrap(target))` 写入 `m_inputTarget`（`0xE0`）。
3. **按 `SelectTargetTiming` 决定选靶时机**（`L378198`）：

| `SelectTargetTiming` 枚举值 | 数值 | 选靶时机与行为差异 |
|---|---:|---|
| `AT_BEGINING` | `0` | 在 `CastToTarget` 启动瞬间立即调用 `UpdateTargets(updateInputPos: false)`；选靶失败则中止施放并返回 `false`。 |
| `BEFORE_SPELL_START` | `1` | `CastToTarget` 跳过立即选靶，延后至 `_DoCast` 协程中每次 Spell 触发前重新选靶。 |
| `RESELECT_IF_TARGET_DEAD` | `2` | 在 `CastToTarget` 启动瞬间立即调用 `UpdateTargets(false)`（失败则中止）；若前摇期间目标死亡，协程阶段按策略重新选靶。 |
| `BEFORE_FIRST_SPELL_START` | `3` | `CastToTarget` 跳过立即选靶，延后至 `_DoCast` 协程首次 Spell 触发前执行选靶。 |

4. **起手重置冷却与启动协程**：依次调用 `RegisterFinishCallbackOnce(finishCb)`、**`m_cooldownTimer.Reset(waitFirstPeriod: true)`**（起手瞬间即开始读 CD）、`StartCastingInternal()`，并经 `BattleController.StartBattleCoroutine(this, _DoCast())` 启动执行协程。

### 2.3 协程执行、多目标结算与事件广播

`_DoCast`（`0x609790`）协程串联前摇、各段 Spell 触发（`OnSpellStart` `0x608160` → `ExecuteSpell` `0x605C40`）与后摇，其中 `ExecuteSpell` 与 `OnEvent` 构成能力效果派发的核心：

- **`AbilityStandard.ExecuteSpell`（`0x605C40`）**：
  1. 将 `this` 压入 `context.abilityStack`、将 `owner` 压入 `context.entityStack`，收集 `GetActiveBuffs()` 与 `owner.GetAbilityAttachments(options.familyGroup)`；
  2. 获取 `Event.ON_SPELL_ON (4)` 对应的 `ActionNode[]`，调用 **`OnEvent(Event.ON_SPELL_ON, runAction: false)`**——仅向 `m_behaviours` 广播事件，将 `ActionNode[]` 留给下游 `DoCastOnTargets` 针对每个命中目标分别执行；
  3. 将 `m_inputTarget.Value` 压入目标上下文栈后回调 `owner.OnAbilitySpellOn(this)` 并弹栈；当 `!onlyTrigAudioSignalForFirstSpell || spellCnt == 0` 时发射 SpellOn 音频；
  4. 调用 `DoCastOnTargets(actions, activeBuffs, attachments)`（`0x604F10`）对全部目标依次执行 `ActionNode` 与 Buff 附着；
  5. **攻击/治疗回调分流**：若 `m_isDmgOrHealAbility (0x108) && (hasTarget || allowNoTarget)`，**仅在 `spellCnt == 0` 时调用 `OnOutputAttackOrHeal()`**（确保多段攻击每轮只触发 1 次攻击回复 SP），而 `owner.OnOutputAttackOrHealEachSpell(this)` **每跳均触发**；
  6. 若 `hasTarget == false` 则调用 `DoOnHasNoTarget` 兜底，最后恢复上下文堆栈。
- **`AbilityStandard.OnEvent`（`0x607AB0`）**：
  - 当 `runAction == true` 时，通过 `Context.BeginChangeGard` 设置 `ability` 与 `source`，对 `GetEventActions(ev)` 拍摄 256 字节上下文快照后执行 `ActionUtil.RunActions(actions, SourceType = 2, this.blackboard, ref snapshot)`，并在 `finally` 中释放 `ChangeGuard`；
  - 无论 `runAction` 为 `true` 或 `false`，随后均遍历 `m_behaviours` 依次调用 `behaviour.OnEvent(ev)`（即 `ActionNode` 始终先于 `Behaviour.OnEvent` 执行）。
  - 全部 9 类标准事件（`AbilityStandard.Event`，`L378170`）：`ON_ATTACHED (0)`、`ON_DETACHED (1)`、`ON_CAST_START (2)`、`ON_CAST_END (3)`、`ON_SPELL_ON (4)`、`ON_SPELL_END (5)`、`ON_ATTACK_FINISH (6)`、`ON_ATTACK_CHECK_POINT (7)`、`ON_OVERLOAD (8)`。

### 2.4 中止与收尾冷却规则

- **`AbilityStandard.StopAffect`（`0x6088A0`）**：先调用基类 `Ability.StopAffect()`（`0x60CAE0`，内部转调 `InterruptIfNot()` `0x60BDA0` 触发 `FinishIfNot(INTERRUPTED, false)` 与 `OnCastEnd`），随后遍历 `m_behaviours` 依次回调 `behaviour.OnStopAffect()`。
- **`Ability.DoFinish`（`0x60B070`）与 `Ability.FinishIfNot`（`0x60B580`）**：`DoFinish` 无条件转发至 `FinishIfNot(reason, resetCd)`。若 `m_isCasting == false` 直接返回 `false`；否则暂存单次回调 `m_onCastedOnce`，依次执行 `CleanupForNextCast()` 与 `OnCastEnd(reason)`（`0x606C30`）。随后的冷却裁决规则为：
  - `resetCd == true`：调用 `m_cooldownTimer.Reset(waitFirstPeriod: true)` 重新计算完整冷却；
  - **`resetCd == false && reason == Ability.FinishReason.TARGET_DEAD (3) && !CheckAtPreCastPhase()`**：调用 `m_cooldownTimer.Reset(waitFirstPeriod: false)` **免除冷却等待**，使抬手阶段目标死亡不吞掉后续攻击或技能节拍；
  - 最后依次触发 `onCastFinish` 与 `m_onCastedOnce` 委托。

---

## 3. 能力组合器与 `AbilityStandard.Behaviour` 体系

### 3.1 6 类能力组合器（Group Abilities）

| 组合器类（行号） | 关键字段 | 调度与收尾机制 |
|---|---|---|
| **`AbilityChargeableGroup`**<br>`AbilityStandard`（`L555546`） | `_maxChargeTimes`、`_abilities`、`m_chargeTimes`（`0x14C`）、`m_activatedAbility`、`m_activatedAbilityReactor` | `CastToTarget`（`0xF9F580`）先调用基类 `AbilityStandard.CastToTarget`，再按具体类型/接口分派将累计层数 `m_chargeTimes` 同步给 `m_activatedAbilityReactor`（`ChargeRangedAttack` 专调、嵌套 `AbilityChargeableGroup` 钳制写入或 `IChargeableAbility.SetChargeTimes`），随后**直接透传外部 `finishCb`** 施放 `m_activatedAbility`；递归收尾由 `FinishAbility`（`0xF9FBE0`）完成。 |
| **`AbilityExChargeGroup`**<br>`AbilityStandard`（`L555786`） | `_abilities`（`ExChargeRangedAttack[]`）、`m_chargeTimes`（`0x140`）、`m_exChargeTimes`（`0x144`） | 同时维护常规充能与超额充能两套计数，通过 `SyncChargeTimes`（`0xFB6CF0`）与 `GetTotalChargeTimes`（`0xFB6B70`）向子能力同步双层充能状态。 |
| **`AbilityParallelGroup`**<br>`AbilityStandard`（`L556213`） | `_abilities`、`m_remainingJobCnt`（`0x150`）、`m_jobCntThisTime`、`_finishAllAbilitiesIfOneFinish`（`0x163`）、`_mainAbility` | `CastDirectly`（`0xFB8C40`）采用**两遍遍历防止同步完成竞态**：第一遍统计全部 `subAbility.isReady` 计入 `m_remainingJobCnt`；第二遍逐一施放，失败则递减 `m_remainingJobCnt`；至少一个成功即进入 `StartCastingInternal()` 与 `ResetCooldown(true)`。`_OnSubAbilityFinished`（`0xFB9FA0`）在 `_finishAllAbilitiesIfOneFinish` 且匹配 `_mainAbility`（或为空）时强制结束其余仍在 `isCasting` 的子能力，待 `m_remainingJobCnt <= 0` 时调用组自身 `FinishIfNot`。 |
| **`AbilityFirstSucceedGroup`**<br>`AbilityStandard`（`L555961`） | `_abilities`、`_fixAffectingAbilityParam`、`m_cooldown`、`m_affectingAbilityIndex` | `CastDirectly`（`0xFB6FE0`）按索引顺序遍历就绪子能力，**首个返回 `true` 立即短路**：经 `_OnSubAbilityCasted`（`0xFB80E0`）以 `ResetButKeepProgress(sub.cooldown)` 将组冷却周期对齐至命中子能力的冷却，再执行 `StartCastingInternal()` 与 `ResetCooldown(true)`；该子能力完成时于 `_OnSubAbilityFinished`（`0xFB81C0`）直接结束整个组。 |
| **`AbilityRandomGroup`**<br>`AbilityStandard`（`L556529`） | `_abilities`、`_selectMethod`、`_isConfigurableProb`、`_probKeyList`、`_diffFromLastOneIfNotFirst`、`_selectAllAtLeastOnce`、`m_remainingAbilities` | 支持均匀随机（`0xFBC5B0`）、黑板权重随机（`0xFBC3A0`）、相邻不重复（`0xFBC090`）及全集保底至少一次（`0xFBC7D0`）四类挑选策略。 |
| **`AbilitySequenceGroup`**<br>`AbilityStandard`（`L556840`） | `_abilities`、`_alwaysNext`、`_forceNextIfCastFail`、`m_currentIndex`（`0x170`）、`_enableLoop` | 按 `m_currentIndex` 顺序轮转施放子能力，支持失败强行推进与末尾循环。 |

### 3.2 106 类 `AbilityStandard.Behaviour` 分类与核心组件

`AbilityStandard.Behaviour`（`L378219`）提供 `Init`、`SetData`、`OnCastStart`、`OnAttackTimeChanged`、`OnCastFinish`、`OnEvent`、`OnCastOnTarget`、`OnStopAffect`、`OnTick`、`UpdatePlaybackSpeed`、`PreloadSpecialAudioSignals` 11 个虚拟回调。全库共 **106** 个子类，按功能分为 6 大类：

| 功能分类 | 子类数 | 代表组件与职责 |
|---|---:|---|
| **特效发射与表现** | 23 | `UberEffectEmitter`（预制体中出现 558 次）、`MultiHitUberEffectEmitter`、`ChannelingEffectEmitter`、`RangeEffectEmitter`、`PauseEffectDuringCasting`、`ScreenEffectEmitter` 等，按事件点发射或暂停特效。 |
| **Buff 挂载与生命周期同步** | 12 | `BuffToOwner`（168 次）、`BuffDuringCastingFixed`（61 次）、`BuffAfterAffecting`（47 次）、`BuffToOwnerDuringAbility`、`BuffToCastTargets`、`ExtraPassiveBuff`、`SameTargetStackBuffAttachment` 等。 |
| **弹道发射与光环交互** | 11 | `SimpleProjectileEmitter`、`InputTargetProjectileEmitter`、`PolygonProjectileToTile`，以及 `ProjectileAuraBehaviour` 系列 6 类弹道光环交互组件。 |
| **ActionNode、动画与音频** | 11 | `ActionToOwner`（48 次）、`ExtraActions`、`CastFinishReasonActionBehaviour`；`ThreePartChannelingAnimation`（113 次）、`ThreePartOneshotAnimation`、`AnimationEmitBehaviour` 等 6 类动画组件与 2 类音频组件。 |
| **范围、黑板倍率与计数器** | 19 | `SharedCharacterRangeBehaviour`、`SharedBlackboardGridRangeBehaviour`；`DefaultBlackboardBehaviour`、`SetAttributeAsDynamicVar`、`SetAtkScaleAsHostBasedFixed`、`UpdateAtkScale*`；以及 **`AbilityEventCounter`**、`BuffTriggerEventCounter`、`MultiChargeAbilityEventCounter`、`DiscardRemainingCount` 4 类计数器。 |
| **触发链路、Lua 桩与特化** | 30 | `AbilityBehaviourEventLink`、`SelfAbilityTrigger`、`ExtraAbilities`、**`LuaAbilityBehaviourStub`**，以及干员/活动/竞速机制专用行为组件。 |

重点核心组件运行细节：

- **`AbilityEventCounter.OnEvent`（`0x10642A0`）**：`CastSkillWithLimitTimes` 弹药/限次机制的底层计数来源。
  1. 任意事件到达时，先由 `m_notCountNext (0x59)`、`m_triggerOnce (0x5B)` 与 `m_ignoreCountEventUntilCastEnd (0x5C)` 计算 `notCount`，通知虚方法 `OnCountEvent(ev, m_eventCount, notCount)`；
  2. 当 `!ignoreUntilEnd && ev == _countEvent` 且 `(!m_triggerOnce || ignoreTriggerOnce)` 时，调用 `DealCountEvent`（`0x10638D0`）：置 `m_triggerOnce = true`（默认单次施放至多扣 1 次，避免多段命中重复扣弹）、发射省弹特效、将已消耗计数 `m_eventCount += GetExpendCount()` 并同步持久化黑板；
  3. 收到 `ON_CAST_END (3)` 或 `ON_DETACHED (1)` 时，一次性清零 `m_notCountNext`、`m_notEmitSpareEffectNext`、`m_triggerOnce`、`m_ignoreCountEventUntilCastEnd` 4 个单次门控标志；若 `_resetAfterEnd && reachEnd` 成立，置 `m_readyToReset = true`，且当 `_forceAbilityWaitForPeriodWhenFinalCastEnd (0x3C)` 为真时强行调用 `ability.ResetCooldown(true)` 保证末发结束后完整进入冷却；
  4. 当 `_resetWhenAttackFinished (0x32)` 为真且收到 `ON_ATTACK_FINISH (6)` 时，仅清零前 3 个门控标志（**保留 `m_ignoreCountEventUntilCastEnd`**），并在 `reachEnd` 成立时置 `m_readyToReset = true`。
- **`BuffToOwner`（`L571060`）与 `ActionToOwner`（`L569749`）**：在 `OnCastStart` 或指定 `AbilityStandard.Event` 时直接向宿主施加 `_buffs`（如回费模板 `charge_cost`）或执行宿主侧 `ActionNode` 序列。
- **`SimpleProjectileEmitter`（`L576077`）**：在指定能力事件点按黑板参数发射弹道实体，接入 [弹道组件与选择器体系](../../targeting/projectiles.md)。
- **`LuaAbilityBehaviourStub`（`L574741`）**：将 `OnCastStart`（`0x1087DF0`）、`OnEvent`（`0x1087F40`）、`OnCastFinish`（`0x1087B40`）与 `OnStopAffect`（`0x10880E0`）桥接至脚本侧扩展逻辑。

### 3.3 技能与底层效果系统的桥接

`[uc]skills` 预制体共包含 `2,267` 个 `AbilityStandard` 实例（`58` 类，高频如 `ActiveBuffAbility` 793、`PassiveBuffAbility` 191、`MeleeAttack` 142、`EmptyAnimatedAbility` 124、`RangedAttack` 123、`AuraAbility` 83、`GlobalAuraAbility` 83）与 `2,751` 个 `BuffData` 结构体。技能效果从 `Ability` 落到底层战斗管线遵循统一路径：

1. **`BuffData.templateKey` 全量指向 `buff_template_holder`**：全部 `2,749` 条非空 `templateKey`（`1,110` 个唯一键）中，**`0 / 1,110` 来自 `buff_table.json`，`1,110 / 1,110`（`100%`）均指向 `buff_template_holder` BSON 模板库**（共 `9,325` 条模板），每个模板通过 `eventToActions` 序列化挂载 [Action.Nodes 动作节点系统](../../status/action-nodes.md) 执行图。
2. **高频动作模板驱动形态与机制**：例如 `empty`（692 次，纯属性/异常修饰载体）、`switch_mode_restart_fsm`（307 次，向局部黑板传入 `mode = 2.0 / 3.0` 驱动 `UnitMode` 切换并重启状态机）、`switch_mode`（133 次）、`suicide`（31 次）、`charge_cost`（29 次）、`periodic_cost`（25 次）、`instant_kill`（24 次）。
3. **黑板参数向 Buff 与弹道透传**：`BuffData` 通过内联局部黑板（734 条）、`stripBlackboardParamsWithBuffKey = 1`（117 条，按 `buffKey` 剥离 `skill_id[tag].param` 前缀写入局部黑板）以及属性修饰器 `loadFromBlackboard = 1` 读取 `skill_table.json` 黑板键，分别汇入 [Buff 生命周期与容器机制](../../status/buff-system.md)、属性修饰管线与弹道伤害结算链。

---

## 4. 敌方技能体系（`EnemySkill`）

### 4.1 `enemy_database.json` 配置结构与规模

对 [enemy_database.json](../../assets/client_data/enemy_database.json) 全量 `2,254` 个敌人 ID（`2,522` 条等级条目）的统计如下：

- **配置非空 `Skills`**：**`882`** 个敌人 ID（`931` 条等级条目，共 **`1,833`** 条 `ESkillData`），结构字段（`L177105`）为 `prefabKey (0x10)`、`priority (0x18)`、`cooldown (0x1C)`（其中 `== 0` 占 `727` 条）、`initCooldown (0x20)`（其中 `> 0` 占 `920` 条）、`spCost (0x24)`（其中 `> 0` 占 `250` 条）与可选 `blackboard (0x28)`（`1,520` 条非空）。
- **配置非空 `SpData`**：**`316`** 个敌人 ID（`318` 条 `ESpData`），结构字段（`L177123`）为 `spType (0x10)`（`2` 占 `172` 条、`1` 占 `142` 条、`0` 与 `4` 各 `2` 条）、`maxSp (0x14)`、`initSp (0x18)`、`increment (0x1C)`。
- **两者皆配**：**`255`** 个敌人 ID 同时配置了 `Skills` 与 `SpData`（如 `enemy_10023_vtsnky` 配置 `{SpType: 2, MaxSp: 3, InitSp: 0, Increment: 1.0}` 并在 `Skills` 中设置 `SpCost: 3`）。

### 4.2 实例化、排序与 SP 接入

- **预设匹配与降序排序（`Enemy._AssignSkill` `0xAF17D0`）**：
  1. 将关卡传入的 `ESkillData` 列表按 `prefabKey.ToLower()` 写入字典（同名配置后者覆盖），并清空运行时技能表 `m_skills`（`0x528`）；
  2. 遍历预先挂载于敌人预制体上的全量组件数组 `m_allSkills`（`0x490`），以 `skillKey.ToLower()` 做大小写不敏感匹配：未匹配者调用 `set_isEnabled(false)` 静默关闭，匹配者调用 `AssignData(eSkillData, this)`（`0x72EA80`）注入参数并加入 `m_skills`；
  3. 使用确定性排序 `LegacySortUtil.LegacySort`（比较器 `0xB170E0`：`rhs.priority.CompareTo(lhs.priority)`）将 `m_skills` 按 **`priority` 降序**排列（数值越大越靠前，同优先级保持原顺序）。
- **敌方 SP 接入（`Enemy._GenerateSpData` `0xAF2B40`）**：将 `ESpData` 经 `SpData.CreateFrom`（`0x257BA60`）转换为统一 `SpData` 接入 `Entity.SpController`，与我方共享自然/攻击/受击回复及 `SP_RECOVER_STOPPED` / `SP_MODIFY_STOPPED` 拦截规则。

### 4.3 冷却推进与可变 CD 序列

- **冷却推进与 `slowDown` 缩放（`EnemySkill.Tick` `0x730800` / `EnemySkill.OnTick` `0x730520`）**：若 `ability.isCasting == true` 则直接返回（施放期间冻结冷却计时）；否则以 **`deltaTime * owner.slowDown`** 步进 `PeriodicTimer m_cooldownTimer`（`0x48`），即敌方技能冷却直接受宿主的时间缩放（停顿/加速等）调制。
- **唯一子类可变冷却（`EnemySkillWithCooldownVariable` `L397090`）**：
  - 持有 `List<float> m_cooldownSequenceList`（`0x90`）与步进游标 `int m_currentIndex`（`0x98`）。
  - 与基类 `EnemySkill.ResetSkillCooldownIfNeeded`（`0x72E600`，仅在首次释放 `m_triggerCnt == 0` 后由 `initCooldown` 切至 `data.cooldown`）不同，子类重写 `ResetSkillCooldownIfNeeded`（`0x72E480`）在每次施放成功时无条件步进：当 `m_currentIndex < m_cooldownSequenceList.Count` 时取 `m_cooldownSequenceList[m_currentIndex++]`；**序列耗尽后不循环回绕，而是永久回退使用 `data.cooldown`（`0x1C`）**，并以 `waitFirstPeriod: true` 重置 `m_cooldownTimer`。

### 4.4 优先级挑选、可用性校验与施放

1. **优先级桶抽取（`Enemy.CombatWrapper._PickAbility` `0xB053C0`）**：
   - 清空静态复用列表 `Enemy.s_sharedList`，顺序遍历已按 `priority` 降序排列的 `m_skills`；
   - 仅筛选满足 `CheckFamilyMask(Ability.FamilyGroup.COMBAT /*1*/)` 且 `CheckTrigger(allowNoTrigger: true, forceRefresh: false)`（内部级联 `CheckAvailable`）的技能；
   - 一旦收集到首个可用技能，后续遇到任何更低 `priority` 时立即 `break` 早停剪枝；
   - 若最高优先级桶内存在至少 1 个候选技能，则通过 `BattleController.randomImp.Uniform<EnemySkill>(s_sharedList)` **等概率随机抽取 1 个**；若无可用技能，则在 `enemy.combatable == true` 时回落返回 `mainCombat`。
2. **能力底座绑定与可用性校验（`EnemySkill.Awake` `0x72F2E0` / `EnemySkill.CheckAvailable` `0x72F970`）**：敌方技能自身的执行底座为 `EnemySkill.ability`（`<ability>k__BackingField`，`0x70`），在 `EnemySkill.Awake`（`0x72F2E0`）中调用 `GetComponent<Ability>()` 绑定，同时收集同节点上的 `EnemySkill.Behaviour[]` 至 `m_behaviours`（`0x68`）并逐一执行 `Init(this)`。`CheckAvailable` 依次检查 `isEnabled`、`m_cooldownTimer` 就绪、`ability.isAvailable`、触发次数 `< maxTriggerCnt`、未受沉默/眩晕阻断（除非显式配置 `_ignoreSilence (0x38)` 或对应免疫）、未持有 `AbnormalFlag.SKILL_NOT_ACTIVATABLE (24)` 以及 `owner.sp >= m_spCost`。
3. **统一施放与主普攻冷却联动**：
   - **`Enemy.CombatWrapper._DoCast`（`0xB04F20`）**：先向目标 `ability.onCastFinish` 挂载 `CombatWrapper._OnCastFinish`（`0xB05240`）并调用 `enemy.OnBeforeAttack(ability, isCombat: true)`。若 `skill != null` 则调用 `EnemySkill.CastToTarget`，若返回 `false` 则清空 `onCastFinish` 直接返回 `false`（**不自动降级为普通攻击**）。施放成功后记录 `m_lastAbility` / `m_lastSkill`；若实际施放的能力非 `mainCombat` 且 `mainCombat != null`，则**同步调用 `mainCombat.ResetCooldown(waitFirstPeriod: true)`**（结束后 `_OnCastFinish` 再调 `mainCombat.UpdateCooldownWhenFinish`）。
   - **`EnemySkill.CastToTarget`（`0x72F510`）**：暂存完成回调 `m_finishCb` 与宿主传入的主普攻/近战 `Ability` 至 `m_mainAbility`（`0x58`，施放前为 `null`，仅用于 `_OnCastFinish` 可选重置宿主主攻击冷却，非技能自身执行底座），检查 `ability.gameObject.activeInHierarchy`；当 `m_spCost > 0` 时**先以 `ApplyModifier(Modifier.NewSp(-m_spCost), false)` 扣除 SP**，随后调用 `ability.CastToTarget(target, _OnCastFinish, firstAttack)`（若能力施放失败不会退还已扣 SP）。成功后推进 `m_cooldownTimer.Next()`、调用 `ResetSkillCooldownIfNeeded()`、递增 `++m_triggerCnt` 并经 `OnCastSucceed`（`0x7304C0`）执行 `set_registeredAsModifier(true)` 将自身注册为宿主属性修饰器：除按 `_immuneStunWhenAffecting` 经 `get_abnormalImmuneMask`（`0x731580`）注入眩晕免疫外，`EnemySkill.get_abnormalFlagMask`（`0x7314D0`）还会**默认注入 `AbnormalFlag.SP_RECOVER_STOPPED (1)`（掩码 `2`）**，在敌方技能施放期间暂停宿主 SP 回复；能力结束进入 `_OnCastFinish`（`0x730DE0`）时注销修饰器，按配置通过 `m_mainAbility` 重置宿主主攻击冷却，并调用 `m_cooldownTimer.Reset(true)` 重新开始完整冷却计时。
4. **`EnemySkill.Behaviour` 仅有的 2 个子类**（基类 `L396722`，7 个虚回调）：
   - `ReadyEnemySkillEffect`（`L396637`）：敌方技能就绪期间播放 `_effect` 特效，支持 `_stopBeforeCast`；
   - `RecoverSpForEnemySkill`（`L396697`）：在 `OnCastFinish`（`0x74D710`）中按 `_recoverSpIfNoTarget` 调用 `_RecoverSp`（`0x74D9C0`）退还敌方 SP。

### 4.5 我方 `BasicSkill` 与敌方 `EnemySkill` 架构对比

| 对比维度 | 我方 `BasicSkill` 体系 | 敌方 `EnemySkill` 体系 |
|---|---|---|
| **类族与体量** | 1 基类 + 27 子类 + 20 类 `BasicSkill.Behaviour` | 1 基类 + 1 可变 CD 子类 + 2 类 `EnemySkill.Behaviour` |
| **装配与启停** | 由 `BattleFactory` 按 `SkillData.prefabKey` 动态实例化并叠加 `Rune` / `UnitDataFlowConfig` | 预设在敌人预制体 `m_allSkills` 中，按 `ESkillData.prefabKey.ToLower()` 匹配启用或 `isEnabled = false` 静默禁用 |
| **触发与状态机** | 耦合手操队列、自动轮询、普攻替换钩子与独立 `Character.States.SkillState`（含起手动画与两段吟唱） | 无独立 `SkillState`；由 `Enemy.CombatWrapper._PickAbility` 按 `priority` 降序早停 + 最高桶随机挑选并借用 `CombatState` 施放 |
| **冷却与 SP 推进** | 统一走 `SpController`（自然回复以原始 `deltaTime` 驱动 `PrecisePeriodicTimer`，受 `SP_RECOVER_RATIO` 缩放） | 冷却与 SP 双轨：冷却由 `PeriodicTimer` 驱动，施放期冻结且步长乘以 `owner.slowDown`；配置 `ESpData` 时接入统一 `SpController` |
| **扣 SP 与失败回退** | `CastSkill.DoCast` 在施放成功后扣 SP，前摇目标死亡可按 `_recoverSpIfNoTarget` 静默退还（`CastSkillWithCost` 先扣不回滚） | `EnemySkill.CastToTarget` 先扣 SP 再施放，失败不回滚也不降级为普攻；退还依赖 `RecoverSpForEnemySkill` |

---

## 5. 参考源码索引

所有类定义、行号与 RVA 均源自 [dump.cs](../../assets/il2cpp/dump.cs)（`2.8.01`）。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §2 | `Ability::SetData` (`0x60C8D0`)<br>`Ability::DoSetData` (`0x60B1B0`)<br>`AbilityStandard::DoSetData` (`0x605850`) | 分配 `abilityUniqueId`、按 `blackboardPrefix` 剥离独立黑板、信号 ID 拼接与 `m_behaviours`/`m_purposeMask` 初始化 |
| §2 | `AbilityStandard::CastToTarget` (`0x6046B0`)<br>`AbilityStandard::CastDirectly` (`0x604110`)<br>`AbilityStandard::_DoCast` (`0x609790`) | 无目标转发 `CastDirectly`、`FROM_OWNER` 兜底、4 类 `SelectTargetTiming` 分流与起手重置冷却 |
| §2 | `AbilityStandard::ExecuteSpell` (`0x605C40`)<br>`AbilityStandard::DoCastOnTargets` (`0x604F10`)<br>`AbilityStandard::OnEvent` (`0x607AB0`) | `ON_SPELL_ON`（`runAction=false`）将 `ActionNode` 交由逐目标执行、`spellCnt == 0` 攻回隔离与 `ActionNode` 先于 `Behaviour` 执行 |
| §2 | `Ability::StopAffect` (`0x60CAE0`)<br>`AbilityStandard::StopAffect` (`0x6088A0`)<br>`Ability::InterruptIfNot` (`0x60BDA0`)<br>`Ability::DoFinish` (`0x60B070`)<br>`Ability::FinishIfNot` (`0x60B580`) | `StopAffect` 先 `InterruptIfNot` 后广播 `OnStopAffect`；`TARGET_DEAD` 且未过前摇阶段以 `Reset(false)` 免除冷却 |
| §3 | `AbilityChargeableGroup::CastToTarget` (`0xF9F580`)<br>`AbilityChargeableGroup::FinishAbility` (`0xF9FBE0`)<br>`AbilityExChargeGroup::SyncChargeTimes` (`0xFB6CF0`)<br>`AbilityParallelGroup::CastDirectly` (`0xFB8C40`)<br>`AbilityParallelGroup::_OnSubAbilityFinished` (`0xFB9FA0`) | 蓄力组层数注入与透传 `finishCb`、超额充能同步、并行组两遍遍历防竞态与 `_finishAllAbilitiesIfOneFinish` |
| §3 | `AbilityFirstSucceedGroup::CastDirectly` (`0xFB6FE0`)<br>`AbilityFirstSucceedGroup::_OnSubAbilityCasted` (`0xFB80E0`)<br>`AbilityFirstSucceedGroup::_OnSubAbilityFinished` (`0xFB81C0`)<br>`AbilityRandomGroup::_SelectAbilityForRandom` (`0xFBC5B0`)<br>`AbilitySequenceGroup::CastDirectly` (`0xFBD320`) | 首个成功短路与组冷却对齐、多策略随机组与顺序轮转组调度 |
| §3 | `AbilityEventCounter::OnEvent` (`0x10642A0`)<br>`AbilityEventCounter::DealCountEvent` (`0x10638D0`)<br>`BuffToOwner::OnEvent` (`0x1068AA0`)<br>`ActionToOwner::OnEvent` (`0x104BD50`)<br>`SimpleProjectileEmitter::OnEvent` (`0x10A71A0`)<br>`LuaAbilityBehaviourStub::OnEvent` (`0x1087F40`) | 弹药单次门控标记与清标规则、`ON_CAST_END` 末发强置冷却，以及 Buff/Action/弹道/Lua 行为桥接 |
| §4 | `Enemy::_AssignSkill` (`0xAF17D0`)<br>`Enemy::_GenerateSpData` (`0xAF2B40`)<br>`SpData::CreateFrom` (`0x257BA60`)<br>`EnemySkill::AssignData` (`0x72EA80`) | 敌方技能大小写不敏感匹配启停、`priority` 降序稳定排序与 `ESpData` 接入统一 `SpController` |
| §4 | `EnemySkill::Tick` (`0x730800`)<br>`EnemySkill::OnTick` (`0x730520`)<br>`EnemySkill::ResetSkillCooldownIfNeeded` (`0x72E600`)<br>`EnemySkillWithCooldownVariable::ResetSkillCooldownIfNeeded` (`0x72E480`) | 施放期冻结冷却、`dt * owner.slowDown` 缩放与可变冷却序列单次耗尽回退 `data.cooldown` |
| §4 | `Enemy.CombatWrapper::_PickAbility` (`0xB053C0`)<br>`Enemy.CombatWrapper::_DoCast` (`0xB04F20`)<br>`Enemy.CombatWrapper::_OnCastFinish` (`0xB05240`)<br>`EnemySkill::Awake` (`0x72F2E0`)<br>`EnemySkill::CheckAvailable` (`0x72F970`)<br>`EnemySkill::CastToTarget` (`0x72F510`)<br>`EnemySkill::OnCastSucceed` (`0x7304C0`)<br>`EnemySkill::get_abnormalFlagMask` (`0x7314D0`)<br>`EnemySkill::get_abnormalImmuneMask` (`0x731580`)<br>`EnemySkill::_OnCastFinish` (`0x730DE0`)<br>`RecoverSpForEnemySkill::OnCastFinish` (`0x74D710`) | 降序早停与最高优先级桶随机抽选、`Awake` 绑定 `ability (0x70)` 与 `m_behaviours (0x68)`、沉默/SP 校验、先扣 SP 不降级普攻、施放期默认注入 `SP_RECOVER_STOPPED` 暂停回复、缓存 `m_mainAbility (0x58)` 联动重置主攻击冷却与敌方 SP 退还 |
