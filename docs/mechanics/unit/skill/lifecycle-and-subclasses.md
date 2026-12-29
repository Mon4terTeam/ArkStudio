# 技能生命周期、派生体系与 Behaviour 扩展

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[技能系统总览](./index.md) · [配置、Prefab 装配与黑板注入](./assembly.md) · [技力（SP）与触发准入](./sp-and-trigger.md) · [Ability 执行桥接与敌方技能](./execution-and-enemy.md) · [实体体系与单位状态机](../entity-and-states.md) · [Buff 生命周期与容器机制](../../status/buff-system.md) · [术语表](../../GLOSSARY.md)

我方干员与召唤物的技能运行态由 `BasicSkill`（[dump.cs](../../assets/il2cpp/dump.cs) `L437822`）及其 `27` 个子类共同实现，并与 `Character.States.SkillState` 状态机、`Ability` 执行底座及 `20` 类 `BasicSkill.Behaviour` 扩展组件协同，完成起手分流、吟唱读条、技力扣减、过载/弹药/应变/重部署/Fever 等形态逻辑及中断收尾。

---

## 1. 运行态生命周期与状态机流转

![BasicSkill / CastSkill 运行态生命周期、状态机与打断流转](../../diagrams/unit-skill-lifecycle.svg)

### 1.1 `CastSkill.UseSkill` 触发分流

无论是手操队列进入 `Character.OpTrigSkill`（`0xABFD50`），还是 `CastSkill.OnTick`（`0x9D30A0`）在 `owner.alive && m_data.skillType == AUTO (2) && IsAvailable(0) && canCastCheck` 同时成立时自动发起触发，常规主动/自动技能最终都会进入 `CastSkill.UseSkill`（`0x9D3540`），按 `_switchToState`（`0x128`）走两条路径：

1. **原地直接施放（`_switchToState == false`）**：
   - 校验 `_canCastDuringBorn (0x12B) || !owner.CheckIsBornState()`；若当前处于部署出生状态且未允许出生期施放，则返回 `false`。
   - 校验通过后，不切入 `SkillState`，直接以 `finishCb = null` 调用 `BasicSkill.Cast(null, operationSide)`。
2. **切入技能状态机（`_switchToState == true`）**：
   - **已处于吟唱中（`isInChant == true`）**：再次触发同一入口会按 `isInExtraChant`（`m_chantBehavior != null && m_chantBehavior.isInExtraChant`）执行不同操作——处于额外吟唱（蓄力）阶段时调用 `BasicSkill.DoStartSkill()`（`0x9C72C0`）立即结束吟唱并正式起手；处于主吟唱阶段时调用 `owner.SwitchOutFromSkillState()`（`0xAC2C20`）取消吟唱并退出技能状态。两条分支均返回 `true`。
   - **未处于吟唱中（`!isInChant`）**：将 `operationSide` 写入 `cachedOperationSide`（`0x110`），校验 `!_canSwitchDuringBorn (0x12A) && owner.CheckIsBornState()`（不满足则直接返回 `false`），随后调用 `owner.SwitchToSkillState()`（`0xAC2EE0`）并返回 `true`。

### 1.2 `Character.States.SkillState` 状态机起手

进入 `Character.States.SkillState`（`L458356`）后的流转由 `OnEnter` 与 `_StartSkill` 串联：

- **`SkillState.OnEnter`（`0xAFE040`）**：将 `m_remainingEscapeTime`（`0x18`）重置为 `FP(-1)`。若 `character.hasSkill` 为真，则将 `_DoStartSkill`（`0xAFE540`）封装为委托传给 `BasicSkill.OnBeforeSkillStart`（`0x9C8D90`），由其顺序处理起手动画、特效与前置吟唱后再回调起手；若 `!character.hasSkill` 则直接切回 `IDLE (1)`。
- **`SkillState._StartSkill`（`0xAFE630`）**：
  1. 首先调用 `Character.OnBeforeSkill(character, skill)`（`0xABD980`）；若返回 `false`，直接退出且**不**调用 `OnAfterSkill`。
  2. 通过后读取 `skill.escapeTime` 并构造完成回调 `FinishCallbackDelegate`（`<_StartSkill>b__0`，`0xAFFCD0`），使用进入状态机前缓存的 `cachedOperationSide` 调用 `BasicSkill.Cast(finishCb, side)`。
  3. 若 `BasicSkill.Cast` 返回 `false`，则以 `Ability.FinishReason.INTERRUPTED (1)` 补发 `Character.OnAfterSkill(character, skill, INTERRUPTED)`（`0xABD100`）执行状态清理并返回 `false`。

### 1.3 `BasicSkill.Cast` 与 `DoCast` 扣费差异

- **`BasicSkill.Cast`（`0x9C6DC0`）**：
  1. 先调用 `IsAvailable(operationSide)`（`0x9C7FF0`）；失败时直接返回 `false`，**不**广播 `Behaviour.OnCastFailed()`。
  2. 校验通过后调用虚方法 `DoCast(finishCb, operationSide)`：返回 `true` 时调用 `OnCastSucceed()`（`0x9C95B0`）；返回 `false` 时遍历 `m_behaviours` 依次调用 `Behaviour.OnCastFailed()`（`0x9CFD50`）。
  3. `Cast` 本身不直接扣减 SP，也不直接调用 `OnSkillStart()`（后者通过装配阶段绑定的 `m_ability.onCastStart` 委托由底层 `Ability` 触发）。
- **`CastSkill.DoCast`（`0x9D2210`）**：
  1. 先校验 `owner.alive && spEnough`；失败时调用 `_ClearExplicitInputTargetRequest()` 并返回 `false`。
  2. 消费并清空显式输入目标 `m_explicitInputTarget`（`0x148` / `0x158`）；若 `_useTriggerInManualMode (0x12D)` 为真且 `_trigger != null`，先强制执行 `_trigger.Search(true)`。
  3. 按是否携带显式输入目标分流施放：
     - **常规路径（无显式目标）**：若 `_checkHasTargetBeforeDoCast (0x12C)` 为真且 `_trigger != null && _trigger.target == null` 直接判失败；否则 `_trigger != null && _trigger.target != null` 时调用 `m_ability.CastToTarget(_trigger.target, finishCb, firstAttack: true)`；其余情况在 `_allowNoTarget (0x12E) || _trigger == null || _trigger.target != null` 时调用 `m_ability.CastDirectly(finishCb, firstAttack: true)`。
     - **显式目标路径**：目标有效时调用 `CastToTarget(explicitTarget, finishCb, true)`；若目标在施放前失效，则检查 `m_ability.allowNoTarget` 决定是否转为 `CastDirectly` 或判失败。
  4. **后置扣 SP 与失败音效**：若 `CastToTarget` / `CastDirectly` 返回 `false`，使用 `m_data.skillId` 播放 `"ON_SKILL_FAILED"` 音效并返回 `false`（不扣 SP）；**仅在施放返回 `true` 后**才调用 `BasicSkill.ReduceSp(m_data.spCost)`（`0x9CB600`）。
- **对比 `CastSkillWithCost.DoCast`（`0x9DFF80`）**：在完成 `_useTriggerInManualMode` 搜索与目标存在性检查（无目标且不允许空放时直接返回 `false`）之后，**先调用 `ReduceSp(spCost)` 与 `ReduceCost(m_requiredCost, operationSide)`（`0x9E0540`），再调用 `m_ability.CastToTarget` / `CastDirectly`**。若最后底层 `Ability` 施放返回 `false`，已扣除的 SP 与部署费用不会在该方法内回滚。

### 1.4 `BasicSkill.OnSkillStart` 生效通知

当主能力 `m_ability` 正式启动并回调 `BasicSkill.OnSkillStart`（`0x9CA530`）时，按固定次序执行：

1. 将 `m_waitForSkillEnd`（`0x98`）与 `m_isOverloaded`（`0x9A`）清零；
2. 通知宿主 `owner.OnSkillStart()`（`0xABF660`），并遍历广播 `m_behaviours[i].OnSkillStart()`；
3. 若 `_earlySkillFinishAtAttackFinished`（`0x59`）为真，将 `m_isEarlyFinished`（`0x99`）置 `false`，并向 `owner.eventPool` 注册 `ATTACK_FINISH (20)` 事件监听（`_OnReceiveAttackFinishEvent` `0x9CC450`——以 `m_isEarlyFinished` 防重入，仅提前触发 `owner.OnSkillFinish()` 与 `"ON_SKILL_FINISH"` 音效，不自退订且不提前广播 `Behaviour.OnSkillEnd()`，退订延后至 `OnSkillEnd`）；
4. 若 `!hasSkillBeginAnim`（无独立起手动画），解析 `signalId`（`isPrefabKeyOverridden && !IsNullOrEmpty(prefabKey) ? prefabKey : skillId`）并在 `owner.worldPosition` 播放 `"ON_SKILL_START"` 音频；
5. 调用 `BattleLogger.OnSkillTrig(owner.data)` 记录技能触发统计。

### 1.5 结束仲裁、前摇退费、打断保护与清理

- **延迟收尾仲裁（`BasicSkill.OnCastFinish` `0x9C94C0`）**：该方法仅依据 `isAffecting` 分流——若 `isAffecting == true`（例如 `Ability` 施放协程结束但 Buff/持续效果仍在生效），仅置 `m_waitForSkillEnd = true` 延迟结束，待后续 `BasicSkill.OnTick`（`0x9CAA30`）检测到 `!isAffecting` 时再补调 `OnSkillEnd()`；若 `isAffecting == false`，则立即调用 `OnSkillEnd()`。
- **前摇目标死亡静默退费（`CastSkill.OnCastFinish` `0x9D2AF0`）**：
  1. 先调用基类 `BasicSkill.OnCastFinish`。
  2. 若 `_recoverSpIfNoTarget (0x140)` 为真、`reason == Ability.FinishReason.TARGET_DEAD (3)` 且 `ability.CheckAtPreCastPhase()` 为真，在 `spCost != 0 && owner != null` 时构造 `Modifier.NewSp(FP(spCost), owner, owner)`，附加 `FORCE_NOT_TO_DISPLAY_SP_FLAG (4)` 并以 `owner.ApplyModifier(ref mod, force: true)` 静默退还全额 `spCost`。
  3. 若 `_resetAbilityCooldownWhenCastEnd (0x141)` 为真，调用 `ability.ResetCooldown(false)` 立即清空主能力冷却。
- **中断处理（`BasicSkill.InterruptIfNot` `0x9C7BC0`）**：清空起手委托 `m_startSkill = null`（`0xE8`），调用 `m_ability.InterruptIfNot()`（`0x60BDA0`）；若 `_stopAffectOnInterrupt (0x5A)` 为真，则追加调用 `m_ability.StopAffect()`（`0x60CAE0` / `0x6088A0`）中止持续生效。（等待起手协程 `m_startSkillCoroutine` 的中止由 `InterruptStartIfNot` `0x9C7D00` 负责。）
- **前摇不可打断保护（`CastSkill.get_stateUninterruptible` `0x9D4890`）**：当且仅当 `_uninterruptibleOnAbilityPredelay (0x129)` 为真且主能力 `m_ability.isPredelay` 为真时返回 `true`（`_extraAbilities` 不参与此判定）。
- **收尾清理（`BasicSkill.OnSkillEnd` `0x9C9FB0`）**：
  1. 重置 `m_waitForSkillEnd = false` 与 `m_isOverloaded = false`；
  2. 当 `owner != null` 时：若 `_earlySkillFinishAtAttackFinished` 为真则移除 `eventPool` 上的 `ATTACK_FINISH (20)` 监听；仅在 `!m_isEarlyFinished` 时调用 `owner.OnSkillFinish()`（`0xABF450`）并播放 `"ON_SKILL_FINISH"` 音频（避免早退技能重复触发结束通知与音效）；
  3. 遍历 `m_beginEffects`（`0xD0`）对有效句柄调用 `Effect.FinishMe(false)` 并清空列表；
  4. 遍历广播 `m_behaviours[i].OnSkillEnd()`。
- **宿主退场分流清理（`BasicSkill.OnOwnerFinish(Entity.FinishReason reason)` `0x9C9C20`）**：
  干员死亡或撤退时，按以下 6 步清理且**不调用 `OnSkillEnd()`**：
  1. 调用虚方法 `InterruptIfNot()`；
  2. 若主能力 `ability.isAttached == true`，调用 `ability.Detach()`（不在此处遍历 `_extraAbilities`）；
  3. 若 `m_waitForSkillEnd == true`，将其清零并在 `owner.worldPosition`（宿主为空时取 `Vector3.zero`）播放 `"ON_SKILL_FINISH"` 音效，**但不调用 `this.OnSkillEnd()`**；
  4. 调用 `registeredAsModifier = false` 注销 `SP_RECOVER_STOPPED` 修饰器；
  5. 遍历调用 `m_behaviours[i].OnOwnerFinish(reason)`；
  6. 将 `m_owner` 置为 `null`。
  因此，技能开启或持续等待结束期间宿主离场/死亡时，**既不会调用 `owner.OnSkillFinish()`（不触发 Buff 事件 `ON_SKILL_FINISH (20)`），也不会清理 `m_beginEffects`，更不会广播 `Behaviour.OnSkillEnd()`**；仅在 `OnSkillEnd` 中实现逻辑的行为组件（如 `BuffAfterSkill` 技后眩晕/回费/形态复位、`ModifySpDataAfterSkillCast` 技后 SP 还原等）在宿主退场时不会触发（除非组件另行重写 `OnOwnerFinish`）。
  - **子类例外（`AttachOrDetachSkill.OnOwnerFinish` `0x9C5100`）**：`AttachOrDetachSkill` 覆写了该方法，当 `isAffecting == true` 时先调用 `this._DetachSkill()`（`0x9C5600`）批量卸载全部 `m_abilities[]` 并执行对应收尾，随后再调用基类 `BasicSkill.OnOwnerFinish(reason)`。

---

## 2. 27 个 `BasicSkill` 子类全量家族梳理

`BasicSkill` 派生体系共包含 **27** 个子类（按功能分为 4 大家族），其中 `[uc]skills` 预制体包共直接挂载了 `24` 个具体子类、累计 `1,575` 个技能组件实例（其余 3 个为抽象基类 `NextAttackOrCombatSkill`、中间基类 `AdvancedToggleSkill` 及未直接挂于当前预制体的 `ContinuousSkill`）。

### 2.1 家族 A：`CastSkill` 主动与周期施放家族（14 类）

| 类名与基类 | 预制体数 | 关键字段与差异 | 核心运行机制 |
|---|---:|---|---|
| **`CastSkill`**<br>`BasicSkill`（`L439361`） | 919 | `_trigger`、`_switchToState`、`_uninterruptibleOnAbilityPredelay`、`_canSwitchDuringBorn`、`_canCastDuringBorn`、`_allowNoTarget`、`_recoverSpIfNoTarget`、`_resetAbilityCooldownWhenCastEnd` | 常规主动（`MANUAL`）与自动（`AUTO`）技能基类；`UseSkill` 按状态机与吟唱分流，`DoCast` 在施放成功后扣 SP，`OnCastFinish` 处理前摇目标死亡退费与冷却重置。 |
| **`ContinuousSkill`**<br>`CastSkill`（`L440118`） | 0 | `m_spContinuousCostTimer`（`PrecisePeriodicTimer`）、`m_spCostPerSpec`（`DEFAULT_SP_COST_PER_SEC = 1`） | 持续扣费维持型技能：`DoCast`（`0x9E6620`）以 `1 / m_spCostPerSpec` 为周期调用 `Reset(period, waitFirstPeriod: true)` 启动定时器（开技瞬间不扣 SP）；`OnTick`（`0x9E6800`）在 `owner.alive && isAffecting` 下以 `while (isReady)` 循环逐点调用 `ReduceSp(1)` 避免掉帧漏扣，SP 归零后依次执行 `ability.StopAffect()`、`ability.ResetCooldown(false)`，并在 `!recoverSpWhenAffecting` 时调用 `set_registeredAsModifier(isUsedUp)`。 |
| **`AutoCastablePassiveSkill`**<br>`CastSkill`（`L437654`） | 1 | 无新增字段 | 仅在 `m_data.skillType == PASSIVE (0)` 时由 `OnTick`（`0x9C5BC0`）自动轮询；`IsAvailable`（`0x9C5AB0`）绕过基类 `PASSIVE` 短路，校验 `!isUsedUp && ability.isReady && canCastCheck && ownerCanUseSkill`，满足目标条件后以 `owner.playerSide` 调用 `UseSkill`。 |
| **`CastSkillWithCost`**<br>`CastSkill`（`L439701`） | 32 | `m_requiredCost`（`0x160`） | 额外消耗部署费用的主动技：`IsAvailable`（`0x9E0380`）先按 `operationSide` 校验 `BattleController.IsCostEnough` 再调用基类；`DoCast`（`0x9DFF80`）在目标校验通过后先扣 SP 与部署费用再施放能力，失败不回滚。 |
| **`RetriggerableCastSkillWithCost`**<br>`CastSkillWithCost`（`L440902`） | 3 | `_retriggerCostKey`、`_retriggerAbility`、`_maxRetriggerCount`、`_retriggerInterval`、`_allowRetriggerOutsideSkill`、`_canRetriggerInSpecificMode`、`m_retriggerCooldownTimer` | 对应「装备应变」机制；`AssignData`（`0x9EEF10`）从黑板覆写范围、费用、次数上限与冷却并令冷却初始就绪，经 `RetriggerSkill`（`0x9EFCC0`）与 `_DoRetrigger`（`0x9EFF40`）二次扣费施放 `_retriggerAbility`，主技能结束时清零触发次数并强停 `_retriggerAbility`。 |
| **`CastSkillWithLimitTimes`**<br>`CastSkill`（`L439754`） | 36 | `_progressSource`（`AbilityEventCounter`）、`_canDiscardRemainingCount`、`_isOverloadSkill`、`m_discardCnt`、`m_maxDiscardCnt` | 弹药与限次技能核心基类；`OnTick`（`0x9E1210`）监控余量归零并停技，提供 `RecoverEventCount`（`0x9E1410`）补弹、`ConsumeEventCount`（`0x9E0890`）与 `DiscardRemainingCountInternal`（`0x9E0940`）主动丢弃余弹。 |
| **`BurstCastSkill`**<br>`CastSkillWithLimitTimes`（`L439275`） | 3 | `_burstOnOverload`、`_buffWhenDiscardWithBullet`、`m_isDuringBurstAttack`、`m_burstAttackGroup` | 支持过载连发爆发与余弹倾泻；`UseDiscardAbility`（`0x9D0A20`）注册 `OnBeforeBurstAttack` 并切入攻击状态倾泻剩余弹药。 |
| **`WangS3CastSkillWithLimitTimes`**<br>`CastSkillWithLimitTimes`（`L441403`） | 1 | `_ctrlAbility`（`WangVisualStoneCtrlAbility`）、`_buffWhenDiscardWithBullet`、`_bulletDiscardCntKey`、`m_tokenCard`、`m_delayToCheckStopSkill` | 联动棋子视觉控制能力与召唤物卡牌的限次技能，重写 `UseSkill`（`0x9F4300`）、`OnTick`（`0x9F4180`）与 `OnDiscard`（`0x9F3EB0`）处理余弹丢弃附带 Buff 与延迟停技检查。 |
| **`CastSkillWithSuspendable`**<br>`CastSkill`（`L439976`） | 29 | `_isOverloadSkill`、`_checkFinishedBuffWhenStopAffect`、`_suspendableLimitedTimes`、`_buffsWhenDiscard`、`_discardableInDoze`、`_keepSkillStateWhenStunned` | 可手动提前关闭及过载撤回型技能基类；`UseSkill`（`0x9E3C10`）二次触发关闭时先附加 `_buffsWhenDiscard`、中止能力，并按 `_checkFinishedBuffWhenStopAffect` 调用 `ForceRefreshFinishedBuffs`。 |
| **`UlpiaS3CastSkill`**<br>`CastSkillWithSuspendable`（`L441258`） | 2 | `_restoreAbility`、`_isManuallyDiscardable`、`_respawnPlaceTokenBuffKey`、坐标与进度黑板键、`m_respawnSkillProgress`、`m_timer` | 支持位置记录、返回原位重部署（`_RespawnToLocatedPos` `0x9F3530`）及技能进度延续的可关闭技能。 |
| **`CastSkillForTrapGarage`**<br>`CastSkill`（`L439630`） | 1 | `m_inAutoMode`（`0x160`）、`m_requiredCost`（`0x164`） | 装置库联动技能，实现 `IHudPluginSource`，支持手操与自动模式切换（`AutoUseSkill` `0x9D0F80`）并校验费用消耗。 |
| **`CastTokenSkill`**<br>`CastSkill`（`L440047`） | 14 | `_stopSpWhenTokenIsFull`（`0x160`） | 召唤物关联技能；重写 `UpdateSpRecovery`（`0x9E41D0`），在对应召唤物数量达到上限时可暂停 SP 回复。 |
| **`Chen3S2CastSkill`**<br>`CastSkill`（`L440068`） | 1 | `_redeployAbility`（`0x160`）、`_respawnBlackboardKey`（`0x168`） | 移动/再部署联动技能；重写 `OnBorn`（`0x9E4760`）、`get_remainingProgress`（`0x9E4B90`）与 `get_isAffecting`（`0x9E4B10`）承接重部署态技能状态。 |
| **`DemetrS3CastSkill`**<br>`CastSkill`（`L440154`） | 1 | `_restoreAbility`、`_interruptLockKeys`、坐标与进度黑板键、`m_respawnSkillProgress`、`m_timer` | 支持定位重部署（`_RespawnToLocatedPos` `0x9E7CF0`）、重部署态进度接续与特定键打断锁定的专用技能。 |

### 2.2 家族 B：`ToggleSkill` 形态切换家族（4 类）

| 类名与基类 | 预制体数 | 关键字段与差异 | 核心运行机制 |
|---|---:|---|---|
| **`ToggleSkill`**<br>`BasicSkill`（`L441062`） | 5 | `_switchToMode`、`_switchToModeDown`、`_downMode`、`_switchToState`、`_restartFSM`、`_skipAudioWhenToggleInternal`、`_useAbilityHandleToggle`、`m_toggled`、`m_defaultModeIndex` | `UseSkill`（`0x9F2040`）按 `_switchToState` 原地 `Cast` 或进 `SkillState`。`DoCast`（`0x9F1A00`）开/关双分支均先执行 `ReduceSp(spCost)`；若 `!_useAbilityHandleToggle` 则执行 `_DoSwitchMode`（开启时若 `_switchToModeDown && owner.direction == 2 (DOWN)` 用 `_downMode`，否则用 `_switchToMode`，关闭回 `m_defaultModeIndex`，以 `_restartFSM` 参数调用 `Unit.SwitchMode`）；随后 `_SetToggledInternal`（`0x9F21E0`）挂载或卸载主 `Ability`、调 `owner.OnToggleSkillStart()`、**同步回调 `finishCb(ability, NORMAL_EXIT, false)`**、按翻转后状态播 `"ON_SKILL_START"`/`"ON_SKILL_FINISH"` 并写日志。 |
| **`ToggleSkillWithEndAnimation`**<br>`ToggleSkill`（`L441134`） | 4 | `_endAnim`、`_endEffect`、`_playExtraSignalAtSkillBegin`、`_audioValidator`、`_appendModeIndexToBeginAudioSignal`、`m_hasPlayedBeginAnim` | 在切换关闭时支持播放独立的收尾动画与特效，并按当前形态索引扩展起手音频信号。 |
| **`AdvancedToggleSkill`**<br>`ToggleSkillWithEndAnimation`（`L437415`） | 0 | `_useOnSkillFinishSignal`（`0x160`） | 重写 `IsDiscardable`（`0x9C3940`）、`get_canSkipReduceSp`（`0x9C3C60`）、`get_isAffecting`（`0x9C3CC0`）与 `get_remainingProgress`（`0x9C3D20`），支持关闭态跳过 SP 扣减并向 UI 暴露生效状态。 |
| **`NothinAdvancedToggleSkill`**<br>`AdvancedToggleSkill`（`L440699`） | 1 | 无新增字段 | 重写 `get_canCastCheck`（`0x9ED140`），附加特定形态切换准入条件。 |

### 2.3 家族 C：`NextAttackOrCombatSkill` 攻击替换家族（5 类）

| 类名与基类 | 预制体数 | 关键字段与差异 | 核心运行机制 |
|---|---:|---|---|
| **`NextAttackOrCombatSkill`**<br>`BasicSkill`（`L440613`，抽象） | 0 | `_trigger`（`0x120`） | 定义 `CheckIfToModify` / `ApplyModification` / `CancelAfterAttack` 抽象协议与 `OnBeforeAttack`（`0x9ECB00`）/`OnAfterAttack`（`0x9EC960`）/`OnTick`（`0x9ECCA0`）流程，也是 `Character.EnsureSkillOnInAbnormalState` 异常自解机制唯一作用的技能基类。 |
| **`NextAtkAdditionSkill`**<br>`NextAttackOrCombatSkill`（`L440589`） | 2 | 无新增字段 | 强力击叠加变体，在宿主下一次普攻黑板或动作上附加增益，不替换原普攻 `Ability` 对象。 |
| **`ReplacementSkill`**<br>`NextAttackOrCombatSkill`（`L440760`） | 69 | `_cancelIfSearchTargetFailed`、`_recoverSpIfTargetDead`、`_rangeToShow`、`m_isPreRegistered` | 实现 `Character.IReplacement`，拦截宿主下一次普攻或阻挡攻击并替换为技能主能力；`OnBeforeAttack`（`0x9EE190`）在 `ReduceSp` 失败时触发失败钩子并调用 `_CancelPreRegistration`（`0x9EEA70`）取消预注册；支持目标死亡退还 SP（`_RecoverSp` `0x9EEB60`）。 |
| **`ReplacementSkillFixed`**<br>`ReplacementSkill`（`L440871`） | 66 | `_allowReplacementOnTick`（`0x140`） | 重写 `CanPreRegisterReplacementOnTick`（`0x9ED490`）与 `get_replacementOnTickMode`（`0x9ED7F0`），细化帧步进期间预注册替换攻击的时机控制。 |
| **`ReplacementSkillAsAttack`**<br>`ReplacementSkillFixed`（`L377454`） | 1 | 无新增字段 | 重写 `get_familyGroup`（`0x617690`），将替换技能的家族归类调整为攻击族以参与对应攻击联动判定。 |

### 2.4 家族 D：被动、出场与附着家族（4 类）

| 类名与基类 | 预制体数 | 关键字段与差异 | 核心运行机制 |
|---|---:|---|---|
| **`PassiveSkill`**<br>`BasicSkill`（`L440721`） | 170 | `_attachInDummy`（`0x120`） | 对应 `SkillType.PASSIVE (0)`，`UseSkill`（`0x9ED3B0`）恒无效；`PassiveSkill..ctor`（`0x9ED420`）默认将 `_attachInDummy` 初始化为 `true`（`[uc]skills` 资产中 `152 / 183` 为 `true`），`OnInit`（`0x9ED280`）在 `!ability.isAttached` 且满足 `_attachInDummy \|\| !isDummy` 时直接调用 `ability.Attach(owner)`，默认在预览 Dummy 实体上挂载，仅显式置 `false` 的被动技能在预览态跳过。 |
| **`AppearSkill`**<br>`BasicSkill`（`L437469`） | 163 | `_overrideStartEffect`、`_switchToState`、`_castOnLocate`、`_overrideAudioSignalId`、`m_available`（`0x12B`） | 部署落地或定位完成触发；`DoCast`（`0x9C3DE0`）跳过 SP 扣减与目标触发器，直接调用 `ability.CastDirectly(finishCb, true)`，仅在成功返回 `true` 时将一次性锁 `m_available` 置为 `false`。 |
| **`MultiAppearSkill`**<br>`AppearSkill`（`L440547`） | 9 | `m_pendingToCast`（`0x130`） | 扩展 `SetPendingToCast`（`0x9EC0B0`）与 `OnTick`（`0x9EBEC0`），允许同一单位按状态标记多次触发出场类能力。 |
| **`AttachOrDetachSkill`**<br>`BasicSkill`（`L437548`） | 42 | `_switchToState`、`_isInfinity`、`m_abilities`（`Ability[]`）、`m_duration`、`m_remainingTime` | 批量挂载型持续技能：`UseSkill`（`0x9C5550`）在 `_switchToState == false` 时直接 `BasicSkill.Cast`，为 `true` 时仅调用 `owner.SwitchToSkillState()` 并返回 `true`（**不写 `cachedOperationSide`、不校验出生态、不处理吟唱二次点击**）；`DoCast`（`0x9C4910`）先调用 `ReduceSp(spCost)`，再遍历 `m_abilities` 逐一 `Attach(owner)`，持续时长在 `_isInfinity == true` 时取 `Consts.INFINITY_TIME`，否则读取黑板 `"duration"`，调用 `OnSkillStart()` 后**同步回调 `finishCb(ability, NORMAL_EXIT, false)`**；到期由 `OnTick`（`0x9C51B0`）经 `_DetachSkill`（`0x9C5600`）批量卸载，宿主退场时 `OnOwnerFinish`（`0x9C5100`）在 `isAffecting == true` 下亦先调 `_DetachSkill()` 再调基类。 |

---

## 3. 20 个 `BasicSkill.Behaviour` 扩展组件体系

### 3.1 基类回调与触发阶段

`BasicSkill.Behaviour`（`L437680`）仅声明唯一实例字段 `<skill>`（`0x18`）与辅助方法 `DoCastSkill`（`0x9CF9D0`）。预制体序列化数据不显式保存 Behaviour 引用数组，运行时由 `BasicSkill` 在同 `GameObject` 上通过 `GetComponents` 收集入 `m_behaviours`（`0xD8`），并在技能各阶段按序转发全部 **14 个生命周期虚回调**（Slot 4–17）：

| 触发阶段 | 虚回调与 Slot（`2.8.01` RVA） | 调用时机与职责 |
|---|---|---|
| **装配与初始化** | `Init(BasicSkill)` Slot 4（`0x9CFB50`）<br>`AssignData(Blackboard)` Slot 5（`0x9CF8F0`）<br>`PostprocessData(talentMap)` Slot 8（`0x9CFFF0`）<br>`OnInit()` Slot 11（`0x9CFE10`） | 绑定所属 `BasicSkill`、读取技能黑板参数、利用天赋表后处理（如加载技能子天赋）以及随 `BasicSkill.OnInit` 重置运行状态。 |
| **Dummy 预处理** | `DealAttachInDummy(Deck, Deck.Card)` Slot 14（`0x9CF950`） | 在卡组预处理 `Deck.Card.Init` → `BasicSkill.DealDummySkillBehaviours`（`0x9C71C0`）期间执行卡牌级预附着逻辑。 |
| **入场与起手** | `OnBorn()` Slot 13（`0x9CFCF0`）<br>`OnBeforePlayBeginAnim()` Slot 16（`0x9CFC90`）<br>`OnCastSucceed()` Slot 6（`0x9CFDB0`）<br>`OnCastFailed()` Slot 7（`0x9CFD50`） | 宿主出生、播放起手动画前动态替换动画名，以及 `BasicSkill.Cast` 中 `DoCast` 成功或失败后的结果回调。 |
| **生效与帧步进** | `OnSkillStart()` Slot 9（`0x9CFF30`）<br>`OnTick(FP)` Slot 15（`0x9CFF90`）<br>`OnSkillEnd()` Slot 10（`0x9CFED0`） | 技能正式生效、每帧逻辑推进（吟唱计时、就绪特效/Buff、Fever 监测、进度锁定），以及技能结束或中断清理。 |
| **攻击与退场** | `OnAfterAttack(Ability, bool, FinishReason)` Slot 17（`0x9CFC00`）<br>`OnOwnerFinish(Entity.FinishReason)` Slot 12（`0x9CFE70`） | 宿主攻击/阻挡攻击结束后联动回调，以及宿主死亡或撤退时的资源与 Buff 清理。 |

### 3.2 全部 20 个 `BasicSkill.Behaviour` 子类清单

| 子类与基类 | 预制体数 | 关键字段 | 核心机制与关键 RVA |
|---|---:|---|---|
| **`Skills.BuffDuringSkill`**<br>`BasicSkill.Behaviour`（`L513967`） | 66 | `_buffs`（`0x20`）、`m_buffUid`（`0x28`） | `OnSkillStart`（`0xD8AE40`）先调用 `_ClearBuffs()` 清理残留 UID 防止重入泄漏，再经 `Entity.AddBuffsToIdList` 挂载技能期 Buff；`OnSkillEnd`（`0xD8ADD0`）统一移除。 |
| **`Skills.BuffAfterSkill`**<br>`BasicSkill.Behaviour`（`L513930`） | 57 | `_buffs`（`0x20`）、`m_waitForSkillEnd`（`0x28`） | `OnSkillStart`（`0xD8AB70`）仅置 `m_waitForSkillEnd = true` 守卫而不加 Buff；`OnSkillEnd`（`0xD8A9B0`）凭该标志施加技后 Buff（如技后眩晕、回费或模式复位），防止未启动技能被结束回调时误发。 |
| **`Skills.BuffWhenSkillReady`**<br>`BasicSkill.Behaviour`（`L514008`） | 1 | `_buffs`、`_clearBuffGivenLastTime`、`m_cachedSkillStack`、`m_buffUid` | 在 `OnTick`（`0xD8B300`）中监测技能就绪充能层数变化，按需为宿主挂入就绪 Buff 并清理前一次残留。 |
| **`Skills.CardBuffWithSkill`**<br>`BasicSkill.Behaviour`（`L514052`） | 1 | `_cardBuffKey`、`_lifeType`、`_dontOccupyDeployCnt`、`_additionBuildableType`、`_additionalBuildableMask` | 20 类中唯一重写 `DealAttachInDummy`（`0xD8B880`）的子类；构造含不占部署位与额外可部署地形的 `MiscSettingModifier`，填入长度为 3 的修饰器数组索引 `[2]`，经 `deck.managedCardBuffController.RegisterCardBuff` 挂至卡牌本身。 |
| **`Skills.ChantBeforeSkill`**<br>`BasicSkill.Behaviour`（`L514277`） | 4 | `_animation`、`_suspendableWhenMainChant`、`_suspendableWhenExtraChant`、`_buffsWhenStartChant`/`MainChantEnd`/`ExtraChantEnd`、`m_durationTimer`、`m_extraDurationTimer` | 挂载至 `BasicSkill.m_chantBehavior`（`0xE0`）；`StartChant`（`0xD8CA40`）停止常规攻击并驱动主/额外两段读条与阶段 Buff，打断时由 `InterruptChantIfNot`（`0xD8C540`）中止。 |
| **`Skills.ChantWithProjectileBeforeSkill`**<br>`ChantBeforeSkill`（`L514555`） | 1 | `_projectileKey`、`_mountPointType`、`_tileSelector`、`_finishWhenProjectileInvalid`、`_afterEndAnim`、`m_projectile` | 在吟唱读条期间发射并追踪关联投射物，支持投射物失效时提前结束吟唱与收尾动画联动（`StartChant` `0xD8ED10`）。 |
| **`Skills.SkillSubTalents`**<br>`BasicSkill.Behaviour`（`L515351`） | 11 | `m_talents`（`ConstrainedTalent[]`，`0x20`） | 挂载于技能预制体；在技能数据后处理阶段经 `PostprocessData`（`0xDB2F50`）读取并绑定子天赋数据，`OnSkillStart`（`0xDB2EE0`）激活技能期附带子天赋，`OnSkillEnd`（`0xDB2D50`）统一停用。 |
| **`FeverBehaviour`**<br>`BasicSkill.Behaviour`（`L438652`） | 0 | `_feverKey`、`_leaveFeverWhenSkillEnd`、`_skipSkillStateTickJoinFever`、`m_feverManager`、`m_isSelfInFever` | 兼实现 `IAttributesModifier`；负责与 `FeverSystemManager` 同步加入/退出狂热态，并在 Fever 期间经 `get_abnormalFlagMask`（`0x9D63E0`）注入 `AbnormalFlag.SKILL_NOT_ACTIVATABLE (24)`（`0x1000000`）禁止手动重触发。 |
| **`FeverCommonBehaviour`**<br>`FeverBehaviour`（`L438825`） | 11 | `_buffs`、`_buffAfterFever`、`_updateAbilityCooldown`、`_tryJoinFeverOnSkillStart`、`_continusCastWhenInFever`、`m_spBeforeFever` | 通用 Fever 行为实现，管理狂热期间与狂热结束后的 Buff 切换、进退 Fever 前后的 SP 保存及狂热期持续施放（`OnAfterJoinFever` `0x9D6AA0`、`OnAfterLeaveFever` `0x9D6F20`）。 |
| **`Skills.ModifySpDataAfterSkillCast`**<br>`BasicSkill.Behaviour`（`L514707`） | 3 | `_spCost`、`_modifySpType`、`_spType`、`_resetWhenSkillEnd`、`m_originSpCost`、`m_spCost` | 在 `OnCastSucceed`（`0xD90540`）后动态覆写技能 SP 消耗或回复类型，并可在 `OnSkillEnd`（`0xD90660`）按 `_resetWhenSkillEnd` 还原原始配置。 |
| **`Skills.SpScaleAfterSkillCast`**<br>`BasicSkill.Behaviour`（`L515401`） | 0 | `_spScale`（`0x20`）、`m_spScaleCnt`（`0x24`） | 每次 `OnCastSucceed`（`0xDB3760`）递增 `m_spScaleCnt` 并按 `_spScale` 缩放后续技能 SP 消耗。 |
| **`SkillDataProvider`**<br>`BasicSkill.Behaviour`（`L439111`） | 0 | 无新增字段 | 技能运行数据覆写提供者基类，暴露 `hookProgress`（`0x9DAE90`）、`remainingProgress`（`0x9DAF50`）、`isAffecting`（`0x9DAEF0`）与 `GetDefaultModeIndex`（`0x9DAD80`）虚接口。 |
| **`SkillProgressHooker`**<br>`SkillDataProvider`（`L439144`） | 1 | `_restoreSkillBuff`、`_endSkillBuff`、`_skillProgressBBKey`、`_skillDurationBBKey`、`_respawnBBKey`、`m_timerSkillProgress` | 接管技能生效进度显示与跨重部署进度继承，提供 `LockSkillProgress`（`0x9DB090`）与 `RestoreSkillProgress`（`0x9DB890`）。 |
| **`Skills.MoveLikeRespawnByProjectileBehaviour`**<br>`SkillDataProvider`（`L514768`） | 1 | `_projectileKey`、`_tileSelectorAbilityName`、`_placeholderTokenKey`、`_restoreAbility`、`_overrideModeIndex`、`m_helper` | 经投射物与 `MoveLikeRespawnSkillHelper` 驱动移动重部署，重写 `OnBorn`（`0xD90EF0`）、`OnTick`（`0xD91330`）与 `GetDefaultModeIndex`（`0xD90C80`）接续技能态。 |
| **`Skills.ReadySkillEffect`**<br>`BasicSkill.Behaviour`（`L515043`） | 11 | `_effects`（`0x20`）、`_stopBeforeCast`（`0x28`）、`m_effects`、`m_effectsCreated` | 在技能就绪期间播放提示特效（`OnTick` `0xD94FC0`），施放或退场时清理。 |
| **`Skills.TrapEddSkillReadyEffect`**<br>`ReadySkillEffect`（`L515434`） | 1 | `startMountPoint`（`0x40`, `Entity.MountPointType`） | 重写 `OnTick`（`0xDB3AD0`），将就绪特效绑定到指定挂点。 |
| **`Skills.ChangeSkillBeginAnim`**<br>`BasicSkill.Behaviour`（`L514105`） | 0 | `_animInfos`（`AnimInfo[]`） | 重写 `OnBeforePlayBeginAnim`（`0xD8BCE0`），按条件动态替换技能起手动画。 |
| **`Skills.SandboxV3RecipeHolder`**<br>`BasicSkill.Behaviour`（`L515139`） | 22 | `_disableSpRecoverWhenRecipeInvalid`、`_recipeType`、`m_recipe`、`m_validRecipes`、`m_processEnabled` | 生息演算配方技能持有器，兼 `IAttributesModifier`；支持 `SwitchRecipe`（`0xD96300`）切换配方，配方无效时可阻断 SP 回复。 |
| **`Kalts2StatesRecorder`**<br>`BasicSkill.Behaviour`（`L438947`） | 1 | `_cardBuffKeyList`、`_deckEffectBuffKey`、`_affectedCardCntKey`、`m_affectedCardUid_1/2` | 在 `OnInit`（`0x9D8940`）与 `OnOwnerFinish`（`0x9D8BC0`）周期内维护受影响卡牌 UID，并经 `RecordCardInfoToSharedBlackboard`（`0x9D8DD0`）写回共享黑板。 |
| **`OxiFireRainSlotBehaviour`**<br>`BasicSkill.Behaviour`（`L439054`） | 1 | `m_manager`（`0x20`）、`m_registration`（`0x28`） | 在 `OnSkillStart`（`0x9D9D50`）向专属槽位管理器注册，于 `OnCastFailed` / `OnSkillEnd` / `OnOwnerFinish` 释放槽位句柄。 |

---

## 4. 技能形态机制汇总

### 4.1 充能与蓄力（`Charge` / `ba.charged`）

- **充能（`MaxChargeTime > 1`）**：数据层 `SpData.get_maxSp`（`0x257C2C0`）严格等于 `(int)spCost * (int)maxChargeTime`（典型样本如 `skchr_pinecn_1` `SpCost = 9, MaxChargeTime = 3`，`skchr_akkord_1` `SpCost = 8, MaxChargeTime = 2`）。常规充能技能开启时，`BasicSkill.ReduceSp` 仅扣除 1 层 `spCost` 并保留剩余已充技力。
- **蓄力（`ba.charged`）**：技力达到 1 倍上限时即可开启，但可继续回复至上限的 2 倍进入蓄力状态；蓄力满时开启技能会触发额外效果，并在开启时消耗全部已充技力。

### 4.2 过载（`Overload` / `ba.overdrive`）

- **底层命名与常量**：技能过载在客户端代码中统一命名为 **`Overload`**，阈值常量为 `Consts.OVERLOAD_RATIO = 0.5`。
- **过半触发**：`BasicSkill.OverloadIfNecessary`（`0x9CABC0`）检测 `remainingOverloadProgress > FP(0) && isOverloadSkill == true && !m_isOverloaded (0x9A)`；满足时将 `m_isOverloaded` 置 `true` 并调用 `m_ability.OnOverload()`（`0x6080B0`），向主能力及全部行为组件广播 `AbilityStandard.Event.ON_OVERLOAD (8)`。
- **强制推进至过载阈值（`BasicSkill.TryForceToOverloadProgress` `0x9CBCD0`）**：外部机制强制令技能进入过载进度时，须顺序通过 6 重门控：
  1. 基础状态：`isOverloadSkill && ability != null && isAffecting && !m_isOverloaded`，任一失败返回 `false`；
  2. 阈值有效：`overloadRatio > FP(0)`（`<= 0` 返回 `false`）；
  3. 进度钩子阻断：若存在 `SkillProgressHooker` 且其 `hookProgress == true`，返回 `false`；
  4. SP 进度显示阻断：若序列化字段 `_showSpRatioAsProgress`（`0x21`）为 `true`，返回 `false`；
  5. 已有进度短接：若当前 `remainingProgress <= overloadRatio`，不改写冷却直接返回 `true`；
  6. 冷却推进：调用 `ability.TrySetCooldownRemainingProgress(overloadRatio)` 并返回其结果。
  该方法成功改写冷却进度后**不会同步调用 `OverloadIfNecessary()` / `OnOverload()`**，实际置位 `m_isOverloaded` 并广播 `AbilityStandard.Event.ON_OVERLOAD (8)` 延后至随后的 `BasicSkill.OnTick` 轮询触发。
- **主动关闭与过载撤回**：`CastSkillWithSuspendable.UseSkill`（`0x9E3C10`）在二次触发关闭技能时，先附加 `_buffsWhenDiscard` 对应 Buff、停止技能能力，并按 `_checkFinishedBuffWhenStopAffect` 标志调用 `ForceRefreshFinishedBuffs`（典型样本如 `skchr_horn_3`，携带 `horn_s_3[overload_start].*` 黑板组）。

### 4.3 弹药、倾泻与补弹（`Ammo` / `ba.addbullet`）

- **配置与计次**：配置层满足 `SkillData.durationType == SkillDurationType.AMMO (1)`（`Duration = 0.0` 或 `-1.0`，弹药数存于黑板 `attack@trigger_time` 或 `skill_max_trigger_time`，如 `skchr_wisdel_3` 的 `attack@trigger_time = 6.0`）。运行时由 `CastSkillWithLimitTimes` 绑定 `AbilityEventCounter` 计次：
  - `AbilityEventCounter.DealCountEvent`（`0x10638D0`）累加已消耗次数并同步共享黑板（不做 `0` 下限截断）；
  - `CastSkillWithLimitTimes.OnTick`（`0x9E1210`）检测到剩余比例归零后执行 `ResetCount` 并结束技能能力。
- **计数器来源与多形态聚合（`_FetchCounterSource` `0x9E1AD0` / `_FetchExtraCounter` `0x9E1D80`）**：当 `m_progressSource == null` 时执行懒初始化——先设为序列化字段 `_progressSource`；若 `_fetchFromMainAttack == true` 且宿主处于弹药形态（`owner.currentModeIndex` 匹配 `_modeIndex` 或 `_extraModeIndex`），按 `_fromMainRawAttack` 选择从 `owner.rawAttackWithoutReplacement`（绕过普攻替换）或 `owner.attack`（含替换能力）中提取子组件 `AbilityEventCounter` 写入 `m_progressSource`。若同时开启 `_useExtraModeProgress`，再调用 `_FetchExtraCounter` 遍历 `_extraModeIndex` 与 `_modeIndex` 中全部非当前形态索引，经 `owner.GetSpecialModeAttack(modeIdx)` 收集副计数器存入 `m_extraProgressSources` 以聚合计算多形态弹药进度。
- **动态弹匣上限修正（`_UpdateMaxAdditionCount` `0x9E26D0` / `SetMaxAdditionCount` `0x9E1620` / `SetMaxAdditionCountPercent` `0x9E14D0`）**：外部 Buff 分别以 `buff.instanceUid` 为键写入定值表 `m_eventCounterMaxCountModifier` 与比例表 `m_eventCounterMaxCountPerCentModifier`。汇总写入主计数器时执行 `MathUtil.RoundToInt(FP(originalMaxCount * Σpercent)) + Σflat`（百分比与定值各自加算，百分比仅乘基础上限 `originalMaxCount` 后四舍五入），且**仅作用于主计数器 `m_progressSource`，不更新 `m_extraProgressSources` 副计数器**；两个写入接口均受 `!isAffecting` 门控，仅在技能未生效期间即时刷新（生效期间的修改不会即时改变当前弹匣上限）。
- **主动丢弃与倾泻（`IsDiscardable` `0x9E0F40`）**：允许手动提前关闭/丢弃余弹须同时满足 4 项条件——`_canDiscardRemainingCount == true`、`isAffecting == true`、`m_progressSource != null` 以及 **`ownerNotInAbnormalState == true`**（任何异常态均阻断手动弃弹，不接受 `_canUseInAbnormalState` 豁免）。通过后调用 `CastSkillWithLimitTimes.DiscardRemainingCountInternal`（`0x9E0940`）丢弃余弹并立即进入冷却；`BurstCastSkill.UseDiscardAbility`（`0x9D0A20`）则注册 `OnBeforeBurstAttack` 回调并调用 `SwitchToAttackState` 倾泻全部剩余弹药。
- **补弹（`ba.addbullet`）**：通过 `CastSkillWithLimitTimes.RecoverEventCount`（`0x9E1410`）为其他干员的弹药类技能补充弹药；单次弹药类技能持续时间内，最多被补充不超过该次技能装弹上限的弹药量。

### 4.4 吟唱（`ChantBeforeSkill` / `ba.chant`）

`ChantBeforeSkill`（`L514277`）作为 `BasicSkill.Behaviour` 挂载于 `BasicSkill.m_chantBehavior`（`0xE0`）：

- 开启前调用 `StartChant`（`0xD8CA40`）停止单位常规攻击并进入读条等待，由 `m_durationTimer` 与 `m_extraDurationTimer` 分别驱动主吟唱与额外吟唱两段计时；完成后触发正式起手。
- 读条各阶段支持挂载独立 Buff 与特效（`_buffsWhenStartChant` / `_buffsWhenMainChantEnd` / `_buffsWhenExtraChantEnd`）。
- 吟唱期受到硬控或外部打断时调用 `InterruptChantIfNot`（`0xD8C540`）中止读条；玩家在吟唱期再次点击技能时，由 `CastSkill.UseSkill` 根据 `isInExtraChant` 决定提前确认施放（`DoStartSkill()`）还是取消吟唱（`SwitchOutFromSkillState()`）。

### 4.5 装备应变（`RetriggerableCastSkillWithCost` / `ba.alter`）

`RetriggerableCastSkillWithCost`（`L440902`，对应 `ba.alter`）支持选中在场干员后在满足条件时再次耗费激活额外效果：

- **参数装配与黑板覆写（`AssignData` `0x9EEF10`）**：先默认继承主能力 `ability.options.rangeId` / `rangeRadius`，并初始化 `m_maxTriggerCnt = _maxRetriggerCount`、`m_retiggerCooldown = FP(_retriggerInterval)`、`m_retriggerCost = 0`。当 `blackboard != null` 时，依次读取 `"extra_range_id"`、`"extra_range_radius"`、`_retriggerCostKey`（默认 `"retrigger_cost"`，结果经 `MathUtil.Max(..., 0)` 非负钳制）、`"max_retrigger_cnt"` 与 `"retrigger_interval"` 覆写对应运行态字段；随后装配 `_retriggerAbility` 并调用 `m_retriggerCooldownTimer.Reset(m_retiggerCooldown, waitFirstPeriod: false)`，使重触发冷却初始即处于就绪态，无需等待首轮冷却。
- **可暴露重触发判定（`isRetriggerable` `0x9F0A50`）**：若 `_allowRetriggerOutsideSkill (+0x182) == true` 则恒返回 `true`（允许在主技能未生效时旁路触发）；否则返回 `this.isAffecting`（仅限主技能生效期间）。
- **主施放联动（`DoCast` `0x9EF3F0`）**：先调用 `CastSkillWithCost.DoCast`；当主施放返回 `true` 且 `m_needCastRetrigger (+0x1B0) == true` 时，清零 `m_needCastRetrigger` 并同步调用 `_DoRetrigger(operationSide)`（主施放返回 `false` 时不清空该挂起标志）。
- **手动重触发流程**：点击重触发按钮经 `extraInfo = "skill_retrigger"`（`Consts.CHARACTER_SKILL_RETRIGGER_KEY`）进入 `RetriggerSkill`（`0x9EFCC0`）→ `_DoRetrigger`（`0x9EFF40`）：
  1. 校验 `IsRetriggerAvailable`（`0x9EF4B0`，检查部署费用、重触发冷却 `m_retriggerCooldownTimer` 与模式限制 `_canRetriggerInSpecificMode`）；
  2. 调用 `ReduceCost`（`0x9EFBB0`）扣除重触发费用 `m_retriggerCost`；
  3. 递增已触发次数 `m_triggeredCnt`（上限为运行态字段 `m_maxTriggerCnt`），未达上限时重置重触发冷却计时器；
  4. 施放 `_retriggerAbility` 并回调 `Character.OnSkillRetriggered`（`0xABF540`）。
- **主技能结束重置（`OnSkillEnd` `0x9EFA20`）**：调用 `BasicSkill.OnSkillEnd()` 后，依次将 `m_triggeredCnt` 归零（重触发次数上限按单次开技计）、调用 `m_retriggerCooldownTimer.MarkInvalid()` 停用冷却计时器，并无条件调用 `_retriggerAbility.StopAffect()` 强制中止重触发能力的持续效果。

### 4.6 强力击、绑定、持续攻击、移动重部署、魔力与 Fever

**强力击与普攻替换（`ReplacementSkill`，`L440760`）**：实现 `Character.IReplacement` 钩住宿主下一次普攻或阻挡近战，核心运行链路由六项方法协同控制：

- **挂接与冷却同步（`ApplyModification` `0x9ED8B0`）**：优先以 `owner.attack`（若 `owner.hasAttack`）作为冷却基准 `refAbility`，否则取 `owner.combat`（若 `owner.hasCombat`）；执行 `owner.RegisterReplacement(this)` 后，若 `refAbility != null` 则调用 `this.ability.UpdateCooldownToMatch(refAbility, resetPeriodToMatch: true)` 同步普攻/近战的冷却周期与当前进度，否则调用 `this.ability.ResetCooldown(waitFirstPeriod: false)` 立即就绪。
- **三态自动调度与预注册（`CanAutoCastOnTick` `0x9EDAB0` / `OnAutoCastTriggeredOnTick` `0x9EE050`）**：依据 `ReplacementOnTickMode` 分流——`CAST (0)` 回落基类 `NextAttackOrCombatSkill.CanAutoCastOnTick()`；`DISABLED (1)` 直接返回 `false`；`PRE_REGISTER (2)` 在已预注册（`m_isPreRegistered == true`）时检查 `owner.CheckIsCurrentReplacement(this)`（仍为当前替换则返回 `false` 防重复注册，否则自动自愈清零 `m_isPreRegistered`），随后校验 `IsAvailable` 与 `CanPreRegisterReplacementOnTick()`。在 `PRE_REGISTER (2)` 下，`OnAutoCastTriggeredOnTick` 跳过 `Cast`/`DoCast` 且**不立即扣 SP**，直接调用 `ApplyModification()` 挂接替换并写回 `m_isPreRegistered`，将实际扣 SP 延后至出手阶段的 `OnBeforeAttack`（`0x9EE190`，扣 SP 失败时触发失败钩子并调用 `_CancelPreRegistration` `0x9EEA70` 解除预注册）。
- **索敌钩子（`TryHookSearchTarget` `0x9EE870`）**：基类 `_trigger == null` 时返回 `false` 交由常规普攻触发器索敌；`_trigger != null` 时，`_cancelIfSearchTargetFailed == false` 调用 `_trigger.Search(force: false)`，而 `_cancelIfSearchTargetFailed == true` 调用 `_trigger.Search(force: true)`，且未找到目标时立即调用 `owner.UnregisterReplacement(this)` 并清零 `m_isPreRegistered`。
- **攻击后撤销与冷却清空（`CancelAfterAttack` `0x9EDD30`）**：仅当 `atkOrCbt == this.ability` 时调用 `owner.UnregisterReplacement(this)` 并返回 `true`；但无论是否匹配，末尾均无条件调用 `this.ability.ResetCooldown(waitFirstPeriod: false)` 清空技能自身冷却，使节拍完全由下一次 `ApplyModification` 同步决定。
- **前摇失靶退费 4 重门控（`OnCastFinish` `0x9EE3A0`）**：调用 `BasicSkill.OnCastFinish` 后，须依次满足 `_recoverSpIfTargetDead == true`（构造默认 `true`）、`reason == Ability.FinishReason.TARGET_DEAD (3)`、`ability.CheckAtPreCastPhase() == true`，以及内联退费校验 `spCost != 0 && owner != null && owner.CheckIsCurrentReplacement(this)`（若替换已被顶替或取消则不退还），全部通过后以 `Modifier.NewSp` 附加静默标志 `4` + `force: true` 全额退还 SP。

其余高频技能形态与词条汇总如下：

| 机制与词条 | 底层类与关键方法 | 核心规则 |
|---|---|---|
| **绑定**<br>`ba.binding` | 技能绑定宿主校验 | 绑定对象不在场时技能强制结束，清空全部技力且无法回复技力。 |
| **持续攻击**<br>`ba.permanentatk` | 攻击状态无目标持续施法 | 无论攻击范围内是否存在有效目标，均持续发起攻击。 |
| **移动重部署**<br>`ba.addash` | `MoveLikeRespawnSkillHelper`（`L440394`）<br>`SyncRespawnedHp`（`0x9E9C00`） | 干员不退场，保留当前血量比例（`originHPRatio`）在目标格位重新部署；支持保留原格位（`_KeepCurrentBuildTileReserved`）、持久化剩余弹药与技能进度，并由内部 `AbnormalFlagModifier` 注入临时异常状态与免疫掩码。 |
| **魔力**<br>`ba.magicpoint` | 独立特殊技力资源 | 独立于常规 `SpController` 的特殊技力资源，整场战斗持续继承。 |
| **Fever**<br>`ba.fever` | `FeverBehaviour`（`L438652`）<br>`get_abnormalFlagMask`（`0x9D63E0`） | 依据 `FeverGameData`（`FeverNeed = 450.0`、`FeverDuration = 20.0`），累计至 `450` 点并由任一对应成员手动开技后，在场所有对应成员在 `20` 秒内持续释放当前技能；`FeverBehaviour` 在期间注入 `AbnormalFlag.SKILL_NOT_ACTIVATABLE (24)`（掩码 `0x1000000`）禁止手动重触发。 |

---

## 5. 参考源码索引

所有类定义、行号与 RVA 均源自 [dump.cs](../../assets/il2cpp/dump.cs)（`2.8.01`）。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1 | `CastSkill::UseSkill` (`0x9D3540`)<br>`CastSkill::OnTick` (`0x9D30A0`)<br>`Character::SwitchToSkillState` (`0xAC2EE0`)<br>`Character::SwitchOutFromSkillState` (`0xAC2C20`) | `_switchToState` 原地/状态机分流、Born 期限制、吟唱二次点击确认/取消与自动技 Tick 驱动 |
| §1 | `Character.States.SkillState::OnEnter` (`0xAFE040`)<br>`Character.States.SkillState::_StartSkill` (`0xAFE630`)<br>`Character.States.SkillState::_DoStartSkill` (`0xAFE540`)<br>`Character::OnBeforeSkill` (`0xABD980`)<br>`Character::OnAfterSkill` (`0xABD100`) | 进入技能状态调度起手/吟唱、`OnBeforeSkill` 校验与 `Cast` 失败补发 `INTERRUPTED` 清理 |
| §1 | `BasicSkill::IsAvailable` (`0x9C7FF0`)<br>`BasicSkill::Cast` (`0x9C6DC0`)<br>`BasicSkill::ReduceSp` (`0x9CB600`)<br>`CastSkill::DoCast` (`0x9D2210`)<br>`CastSkillWithCost::DoCast` (`0x9DFF80`) | 可用性校验、失败广播差异、`CastSkill` 施放后扣 SP 与 `CastSkillWithCost` 先扣 SP/Cost 不回滚对比 |
| §1 | `BasicSkill::OnSkillStart` (`0x9CA530`)<br>`BasicSkill::_OnReceiveAttackFinishEvent` (`0x9CC450`)<br>`BasicSkill::OnCastFinish` (`0x9C94C0`)<br>`CastSkill::OnCastFinish` (`0x9D2AF0`)<br>`BasicSkill::OnSkillEnd` (`0x9C9FB0`)<br>`BasicSkill::OnOwnerFinish` (`0x9C9C20`)<br>`BasicSkill::InterruptIfNot` (`0x9C7BC0`)<br>`CastSkill::get_stateUninterruptible` (`0x9D4890`) | `ATTACK_FINISH` 早退监听、`isAffecting` 延迟收尾、前摇目标死亡静默退费、打断保护、起手特效清理与宿主退场跳过 `OnSkillEnd` |
| §2 | `ContinuousSkill::DoCast` (`0x9E6620`)<br>`ContinuousSkill::OnTick` (`0x9E6800`)<br>`AutoCastablePassiveSkill::IsAvailable` (`0x9C5AB0`)<br>`AutoCastablePassiveSkill::OnTick` (`0x9C5BC0`)<br>`CastSkillWithCost::IsAvailable` (`0x9E0380`) | 周期扣 SP（`waitFirstPeriod=true` + `while(isReady)` 防掉帧）、SP 归零 `StopAffect`+`ResetCooldown(false)`、伪被动自动轮询与费用前置检查 |
| §2 | `ToggleSkill::UseSkill` (`0x9F2040`)<br>`ToggleSkill::DoCast` (`0x9F1A00`)<br>`ToggleSkill::_DoSwitchMode` (`0x9F20F0`)<br>`ToggleSkill::_SetToggledInternal` (`0x9F21E0`)<br>`AdvancedToggleSkill::get_canSkipReduceSp` (`0x9C3C60`) | 形态切换开/关扣 SP、朝下 `_downMode` 与 `_restartFSM`、`Attach/Detach` 与同步回调 `finishCb` |
| §2 | `PassiveSkill::.ctor` (`0x9ED420`)<br>`PassiveSkill::OnInit` (`0x9ED280`)<br>`PassiveSkill::UseSkill` (`0x9ED3B0`)<br>`AppearSkill::DoCast` (`0x9C3DE0`)<br>`MultiAppearSkill::OnTick` (`0x9EBEC0`)<br>`AttachOrDetachSkill::UseSkill` (`0x9C5550`)<br>`AttachOrDetachSkill::DoCast` (`0x9C4910`)<br>`AttachOrDetachSkill::OnOwnerFinish` (`0x9C5100`)<br>`AttachOrDetachSkill::_DetachSkill` (`0x9C5600`) | 被动默认在预览 Dummy 挂载（构造置 `_attachInDummy = true`，仅显式置 `false` 跳过）、出场不扣 SP 一次性锁、`AttachOrDetachSkill` 状态切换特例、批量 `Attach` 同步完成与到期/退场卸载 |
| §3 | `BasicSkill::DealDummySkillBehaviours` (`0x9C71C0`)<br>`CardBuffWithSkill::DealAttachInDummy` (`0xD8B880`)<br>`BuffDuringSkill::OnSkillStart` (`0xD8AE40`)<br>`BuffAfterSkill::OnSkillStart` (`0xD8AB70`)<br>`SkillSubTalents::PostprocessData` (`0xDB2F50`)<br>`SkillSubTalents::OnSkillStart` (`0xDB2EE0`)<br>`SkillSubTalents::OnSkillEnd` (`0xDB2D50`) | 卡牌 Buff 槽 `[2]` 注册、技能期 Buff 先清后加防重入、技后 Buff 守卫标志与技能期子天赋后处理及动态启停 |
| §4 | `SpData::get_maxSp` (`0x257C2C0`)<br>`BasicSkill::OverloadIfNecessary` (`0x9CABC0`)<br>`BasicSkill::TryForceToOverloadProgress` (`0x9CBCD0`)<br>`CastSkillWithSuspendable::UseSkill` (`0x9E3C10`)<br>`RetriggerableCastSkillWithCost::AssignData` (`0x9EEF10`)<br>`RetriggerableCastSkillWithCost::DoCast` (`0x9EF3F0`)<br>`RetriggerableCastSkillWithCost::OnSkillEnd` (`0x9EFA20`)<br>`RetriggerableCastSkillWithCost::isRetriggerable` (`0x9F0A50`)<br>`RetriggerableCastSkillWithCost::_DoRetrigger` (`0x9EFF40`) | 充能上限计算、过载触发（`OVERLOAD_RATIO = 0.5`）、强制推进过载 6 重门控、主动关闭/过载撤回与装备应变黑板覆写/联动重触发/停效清理及主技能外重触发旁路 |
| §4 | `AbilityEventCounter::DealCountEvent` (`0x10638D0`)<br>`CastSkillWithLimitTimes::OnTick` (`0x9E1210`)<br>`CastSkillWithLimitTimes::_FetchCounterSource` (`0x9E1AD0`)<br>`CastSkillWithLimitTimes::_FetchExtraCounter` (`0x9E1D80`)<br>`CastSkillWithLimitTimes::_UpdateMaxAdditionCount` (`0x9E26D0`)<br>`CastSkillWithLimitTimes::SetMaxAdditionCount` (`0x9E1620`)<br>`CastSkillWithLimitTimes::SetMaxAdditionCountPercent` (`0x9E14D0`)<br>`CastSkillWithLimitTimes::IsDiscardable` (`0x9E0F40`)<br>`CastSkillWithLimitTimes::DiscardRemainingCountInternal` (`0x9E0940`)<br>`CastSkillWithLimitTimes::RecoverEventCount` (`0x9E1410`)<br>`BurstCastSkill::UseDiscardAbility` (`0x9D0A20`) | 弹药计次与多形态副计数器聚合、动态弹匣上限四舍五入修正（仅 `!isAffecting` 即时生效且仅写主计数器）、异常态禁弃弹、补弹接口与爆发倾泻余弹 |
| §4 | `ChantBeforeSkill::StartChant` (`0xD8CA40`)<br>`ChantBeforeSkill::InterruptChantIfNot` (`0xD8C540`)<br>`ReplacementSkill::ApplyModification` (`0x9ED8B0`)<br>`ReplacementSkill::CanAutoCastOnTick` (`0x9EDAB0`)<br>`ReplacementSkill::OnAutoCastTriggeredOnTick` (`0x9EE050`)<br>`ReplacementSkill::OnBeforeAttack` (`0x9EE190`)<br>`ReplacementSkill::TryHookSearchTarget` (`0x9EE870`)<br>`ReplacementSkill::CancelAfterAttack` (`0x9EDD30`)<br>`ReplacementSkill::OnCastFinish` (`0x9EE3A0`)<br>`MoveLikeRespawnSkillHelper::SyncRespawnedHp` (`0x9E9C00`)<br>`FeverBehaviour::get_abnormalFlagMask` (`0x9D63E0`) | 两段吟唱与打断、强力击冷却同步/三态预注册延后扣 SP/索敌失败即注销/攻击后清冷却/失靶 4 重门控退费、移动重部署血量继承与 Fever 禁技掩码（`0x1000000`） |
