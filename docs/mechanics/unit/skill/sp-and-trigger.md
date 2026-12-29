# 技力（SP）与触发准入

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[技能系统总览](./index.md) · [配置、Prefab 装配与黑板注入](./assembly.md) · [生命周期、27 类派生体系与 20 类 Behaviour](./lifecycle-and-subclasses.md) · [Ability 执行桥接与敌方技能](./execution-and-enemy.md) · [帧循环与帧内执行序](../../engine/frame-loop.md) · [属性系统与面板乘区](../../combat/attributes.md) · [异常状态与抵抗](../../status/abnormal-states.md) · [术语表](../../GLOSSARY.md)

《明日方舟》的我方干员/召唤物与配置了 SP 的敌方单位统一通过 `Entity.SpController` 管理技力（SP）获取、上限钳制与回复进度，通过双拦截开关控制常规回复与外部修改；技能释放则经由玩家操作队列、远程触发或每帧自动轮询进入 `BasicSkill.IsTriggerable` 与 `IsAvailable` 准入总闸，并在特定异常条件下通过 `EnsureSkillOnInAbnormalState` 清除可抵抗异常以解锁下次攻击强化技。

---

## 1. `Entity.SpController` 与技力边界

### 1.1 `SpController` 字段与进度属性

`Torappu.Battle.Entity.SpController`（[dump.cs](../../assets/il2cpp/dump.cs) `L397122`）挂载于 `Entity.m_spController`（`0xF8`），协同宿主字段 `m_sp`（`0x50`，`ObscuredFP`）与 `maxSp`（`0x178`，`int`）运作。其仅包含 **5 个实例字段**：

| 字段偏移 | 类型与字段名 | 职责说明 |
|---:|---|---|
| `0x10` | `SpType m_spType` | 位掩码回复类型（支持单一或复合充能） |
| `0x18` | `Entity m_owner` | 宿主单位引用 |
| `0x20` | `ObscuredInt m_spCost` | 单次施放消耗的 SP 值 |
| `0x38` | `float[] m_increments` | 长度为 4 的各回复类型单次增量数组 |
| `0x40` | `PrecisePeriodicTimer m_spRecoverTimer` | 自然回复用的高精度周期计时器 |

`SpController` 向上层 UI、技能可用性与充能层数提供统一的只读进度属性与重置接口：

- **进度与层数属性**：`isFull`（`0x766C80`，是否达上限）、`progressToFull`（`0x766F50`，至总上限含充能的进度）、`progressToReady`（`0x767270`，至下一次可释放阈值的进度）、`progressToNext`（`0x7670E0`，当前充能层至下一层的进度）、`progressLayer`（`0x766DB0`，当前已充能层数）、`spCost`（`0x7674E0`）与 `spCostZero`（`0x767440`）。
- **配置与重置方法**：`Reset(Entity, SpData)`（`0x7664F0`）、`ResetSpTimer()`（`0x766480`）、`UpdateSpData(SpData, bool onlyUpdateSpCost)`（`0x766680`）与 `MarkInvalid()`（`0x7660B0`）。
- **上限与写入钳制**：`SpData.get_maxSp`（`0x257C2C0`）严格等于 `(int)spCost * (int)maxChargeTime`。所有 SP 写入最终经 `Entity.DoSetSpInternal`（`0x735C00`）钳制于 `[FP(0), FP(owner.maxSp)]` 后写入 `ObscuredFP m_sp`。
- **敌方单位接入**：配置了 `ESpData`（`L177123`）的敌人，在初始化时经 `Enemy._GenerateSpData`（`0xAF2B40`）与 `SpData.CreateFrom`（`0x257BA60`）接入同一套 `Entity.SpController`。

### 1.2 `skill_table.json` 中的 `SpType = 8`（`NEVER_USE`）

对 [skill_table.json](../../assets/client_data/skill_table.json) 全量 **1,919** 个技能（**11,401** 条等级记录）的统计显示，`SpType` 仅出现四种取值：`1`（8,132 条）、`2`（1,216 条）、`4`（212 条）与 `8`（1,841 条）。

虽然位掩码枚举 `Torappu.SpType`（`L1519129`）仅显式声明至 `ALL = 7`（`NONE = 0`、`INCREASE_WITH_TIME = 1`、`INCREASE_WHEN_ATTACK = 2`、`INCREASE_WHEN_TAKEN_DAMAGE = 4`、`ATTACK_OR_DAMAGE = 6`、`ALL = 7`），但紧邻的索引枚举 `Torappu.SpTypeIndex`（`L1519117`）定义了 `NEVER_USE = 3`（`E_NUM = 4`）。因此配置表中的 `SpType = 8` 精确对应 `1 << SpTypeIndex.NEVER_USE`，用于标记不使用 SP 充能系统的技能（典型配置为 `SpCost = 0, Increment = 0, MaxChargeTime = 0`，覆盖所有被动技能及部分无 SP 技能）。

---

## 2. 三类回复路径与复合充能

由于 `SpType` 为 `[Flags]` 位掩码（支持 `ATTACK_OR_DAMAGE = 6`、`ALL = 7` 等复合充能），`SpController` 按对应标志位分别独立响应三类回复路径：

| 回复路径与掩码 | 入口方法（RVA） | 触发条件与精确结算规则 |
|---|---|---|
| **自动回复**<br>`INCREASE_WITH_TIME = 1` | `SpController::OnTick` (`0x766350`)<br>`UpdateSpRecoveryPerSec` (`0x766800`) | 满足 `(m_spType & 1) != 0 && timer.isValid && !owner.spRecoverStopped && !isFull` 时推进 `cnt = m_spRecoverTimer.UpdateMultiple(dt)`，经 `timer.NextMultiple(cnt)` 调用 `_RecoverMp(FP(cnt), force: false)` |
| **攻击回复**<br>`INCREASE_WHEN_ATTACK = 2` | `SpController::OnOutputAttackOrHeal` (`0x766120`)<br>`Entity::OnOutputAttackOrHeal` (`0x73CF00`) | 满足 `(m_spType & 2) != 0` 时，将 `m_increments[1]` 转为 `FP` 后调用 `_RecoverMp(..., force: false)` |
| **受击回复**<br>`INCREASE_WHEN_TAKEN_DAMAGE = 4` | `SpController::OnTakeDamage` (`0x766220`)<br>`Entity::OnTakeDamage` (`0x73DB90`) | 满足 `(m_spType & 4) != 0 && !modifier.isCancelled && !modifier.ignoreForSp (+0x38)` 时，调用 `_RecoverMp(FP(m_increments[2]), force: false)` |

三类回复路径的关键机制细节如下：

1. **自动回复的无漂移计时与 `SP_RECOVER_RATIO` 作用域**：
   - `m_spRecoverTimer` 采用保留负余数的 `PrecisePeriodicTimer`（见 [帧循环与帧内执行序](../../engine/frame-loop.md)），在任意回复倍率下均不产生长期帧漂移误差。
   - 自然回复周期由 `owner.spRecoveryPerSec * owner.spRecoverRatio`（属性槽 `14` 与 `30`，见 [属性系统与面板乘区](../../combat/attributes.md)）动态决定。**`SP_RECOVER_RATIO` 仅作用于自动回复技力，不影响攻击回复与受击回复**。
   - 当技力回复速率动态变化时，`SpController.UpdateSpRecoveryPerSec` 先调用 `UpdateMultiple(0)` 结算并刷出已就绪的整点 SP，再检查 `owner.canRecoverSp`（`spRecoveryPerSec > 0`），通过 `ResetButKeepPastTime(FP(1) / newRate)` 保留已累积进度；若速率归零则调用 `MarkInvalid()` 停用计时器。
2. **多段普攻每轮仅回 1 次攻击回复**：
   - 在一次能力施放中，`Entity.OnOutputAttackOrHeal`（`0x73CF00`，于 `AbilityStandard.ExecuteSpell` 中受 `spellCnt == 0` 保护每轮仅调用 1 次）同时通知 `BuffContainer` 与 `SpController.OnOutputAttackOrHeal`；
   - 而 `Entity.OnOutputAttackOrHealEachSpell`（`0x73CE50`，多段攻击每段打击调用 1 次）仅通知 `BuffContainer`，不调用 `SpController`。因此单轮普攻包含多次打击时，每轮仅触发 1 次攻击回复技力。
3. **受击回复在伤害管线中的排位**：
   - 在 `Entity.OnTakeDamage`（`0x73DB90`）中，`SpController.OnTakeDamage` 排在 `IsUnhurtableWithModifier`（无敌，`Cancel(1)`）和 `_VerifyAbilityDamageMiss`（命中率未命中，`Cancel(6)`）**之后**，但排在 `BuffContainer.OnTakeDamage`（护盾、屏障、减伤与 Buff 闪避节点）**之前**。
   - 因此，被无敌或命中率未命中取消的伤害、以及携带 `modifier.ignoreForSp` 标记的伤害不会触发受击回复；常规护盾/屏障吸收伤害或减伤至 `0` 点不阻断受击回复。

---

## 3. 双拦截开关与技力消耗

技力的增减由两套独立的异常状态拦截开关控制，分别约束「常规充能回复」与「任意 SP 写入/扣减」：

- **`spRecoverStopped`（常规回复拦截）**：`Entity.get_spRecoverStopped`（`0x74BEA0`）读取 `AbnormalFlag.SP_RECOVER_STOPPED (1)`。`SpController._RecoverMp(FP value, bool force)`（`0x766AB0`）在 `force == false && owner.spRecoverStopped == true` 时直接早退，阻断自动、攻击与受击三类常规回复。对于 `_allowSpRecoveryWhenAffecting == false` 的技能，其自身修饰器 `get_abnormalFlagMask` 固定提供 `SP_RECOVER_STOPPED (1)`，由以下两处共同驱动注册与锁定：
  - **`BasicSkill.UpdateSpRecovery()`（`0x9CC040`）**：仅当 **`!_allowSpRecoveryWhenAffecting && !isUsedUp`** 同时成立时，才同步更新 `registeredAsModifier = isAffecting`。一旦限次技能（`_maxTriggerTime > 0`）触发次数耗尽（`isUsedUp == true`），`UpdateSpRecovery` 直接早退跳过，末次技能结束时不会将 `registeredAsModifier` 复位为 `false`。
  - **`BasicSkill.OnBorn()`（`0x9C9150`）**：单位部署出生时，若 `isUsedUp == true`（如开启全图限次 `_limitGlobalTriggerTime` 耗尽后再部署），落地瞬间立即置 `registeredAsModifier = true`；随后对 `_extraAbilities` 中所有非空附加能力**无条件调用 `Attach(owner)`**（并非延迟至开技时挂载），并转发 `m_behaviours[i].OnBorn()`。
  - 因此，配置了 `_allowSpRecoveryWhenAffecting == false` 的限次技能一旦用尽，`SP_RECOVER_STOPPED (1)` 会被**永久锁定**，常规 SP 回复在剩余在场与再部署期间彻底锁死，而非仅在技能生效期间阻断。
- **`spModifyStopped`（修改写入拦截）**：`Entity.get_spModifyStopped`（`0x74BC60`）读取 `AbnormalFlag.SP_MODIFY_STOPPED (29)`，在 `Entity.SetSpInternal(FP value, bool force)`（`0x741600`）中拦截所有 `force == false` 的外部/Buff 技力增减请求。
- **技力消耗（`BasicSkill.ReduceSp`，`0x9CB600`）**：除非满足 `spCost == 0 || canCastWithNoSp || freeSp`，否则构造 `Modifier.NewSp(FP(-spCost), owner, owner)` 并通过 `owner.ApplyModifier(ref mod, force: false)` 扣除技力。由于扣费以 `force: false` 走 `ApplyModifier` 管线，其本身同样受 `AbnormalFlag.SP_MODIFY_STOPPED (29)` 拦截检查（常规单次基础扣费增量常量为 `Defaults.UNIT_SP_REDUCE_DELTA = 1`）。

---

## 4. 触发输入链：手操队列、远程与自动触发

### 4.1 手动触发与重触发完整调用链

玩家点击技能按钮（含装备应变重触发按钮）后，操作不会立即修改战斗实体状态，而是统一压入帧同步操作队列 `PlayerOperationQueue`（`PlayerOperationType.SKILL = 2`），在逻辑帧排空阶段经模式 Hook 与 `Character.OpTrigSkill` 分流执行：

```text
UICharacterMenuPanel.OnSkillButtonClicked (0x1332970)
  / OnSkillRetriggerButtonClicked (0x1332C00, extraInfo = "skill_retrigger")
 └─ BattleController.PlayerOp_TrigSkill (0x664E80)
     └─ PlayerOperationQueue.AppendTrigSkill (0x6D2910)
         └─ PlayerOperationQueue.Drain (0x6D2C00)
             └─ PlayerOperationQueue._DoExecuteOperation (0x6D2E70)
                 └─ switch (entry.opType == SKILL [2]) → Lock entry.target
                     └─ GameMode.HookPlayerOp_TrigSkill (0xCE6EF0)
                         └─ BattleController._OpTrigSkillInternal (0x6734B0 / 0x673640)
                             └─ Character.OpTrigSkill(side, extraInfo) (0xABFD50)
                                 ├─ extraInfo == "skill_retrigger"
                                 │    └─ IsOpRetriggerable(side) → RetriggerSkill(side) [Slot 55]
                                 └─ 其他
                                      └─ IsOpTriggerable(side)   → UseSkill(side)       [Slot 54]
                                 └─ 任一成功 → BattleLogger.LogManualSkill(data, gridPosition, hidden, extraInfo)
```

关键节点规则：
- **`PlayerOperationQueue._DoExecuteOperation`（`0x6D2E70`）**：按 `entry.opType` 分发 `SPAWN (0)`、`WITHDRAW (1)`、`SKILL (2)`；当 `opType == SKILL (2)` 时，对 `ObjectPtr<Character> entry.target` 调用 `Lock()`（若目标已回收则传入 `null`），并透传 `entry.side` 与 `entry.extraInfo` 至 `_OpTrigSkillInternal`。
- **`Character.OpTrigSkill`（`0xABFD50`）**：先校验 `this.hasSkill`；随后严格依据 `string.Equals(extraInfo, "skill_retrigger")`（对应常量 `Consts.CHARACTER_SKILL_RETRIGGER_KEY`）分流至重触发分支或常规触发分支。只要 `RetriggerSkill` 或 `UseSkill` 返回 `true`，即调用 `BattleController.instance.logger.LogManualSkill` 记录手操日志。

### 4.2 远程触发与自动触发入口

除手动队列外，技能还可通过远程调用与每帧 Tick 轮询触发：

| 入口方法（RVA） | 适用技能与触发机制 |
|---|---|
| **`Character::RemoteTrigSkill`**<br>`0xAC1220` | 外部脚本或特定机制触发技能的远程入口（对应 `SkillTriggerReason.Remote = 1`） |
| **`Character::TriggerAutoSkill`**<br>`0xAC2FE0` | 校验 `hasSkill && skill.IsAutoSkillTriggerable(this.playerSide)` 后，调用 `skill.UseSkill(this.playerSide)`（传入宿主自身 `BObject+0x20` 的 `playerSide`，而非固定 `0`） |
| **`CastSkill::OnTick`**<br>`0x9D30A0` | 先调用 `BasicSkill.OnTick(deltaTime)`；当 `owner.alive && data.skillType == AUTO (2) && IsAvailable(0) && canCastCheck` 同时成立时，调用 `UseSkill(owner.playerSide)` |
| **`AutoCastablePassiveSkill::OnTick`**<br>`0x9C5BC0` | 先调用 `CastSkill.OnTick(deltaTime)`；当 `owner.alive && data.skillType == PASSIVE (0) && IsAvailable(0)` 且（`_trigger == null || _trigger.Search(false)`）成立时，调用 `UseSkill(owner.playerSide)` |
| **`NextAttackOrCombatSkill::OnTick`**<br>`0x9ECCA0`（`CanAutoCastOnTick` `0x9EC6C0`） | 驱动下次普攻/阻挡攻击强化及替换类技能的自动轮询与预注册 |

---

## 5. 准入总闸与异常态自解

### 5.1 `BasicSkill.IsTriggerable` 双门逻辑与 `IsOpTriggerable` 阵营旁路

`BasicSkill.IsTriggerable(PlayerSide operationSide, SkillTriggerReason triggerReason)`（`0x9C87F0`）是判断技能当前能否响应手动或远程触发请求的总闸，采用两道准入门加触发原因终检的结构：

1. **第一道门（常规手动开启）**：若 `this.IsAvailable(operationSide)` 为 `true` **且** `this.m_data.skillType == SkillType.MANUAL (1)`，跳过第二道门，直接进入第 3 步终检。
2. **第二道门（关闭或吟唱中止回退）**：当 `IsAvailable(operationSide) == false` **或** `m_data.skillType != MANUAL (1)`（含 `AUTO` 与 `PASSIVE`）时，必须满足 `this.IsDiscardable() || this.chantSuspendable` 为 `true` 方可继续，否则直接返回 `false`。该分支使处于持续态/弹药态的可关闭技能（`IsDiscardable`）以及处于可中止/可提前释放吟唱期的技能（`chantSuspendable`）能够再次接收点击请求。
3. **触发原因终检**：调用并返回虚方法 `this.CanTriggerWithReason(triggerReason)`（`0x9C6D50`，Slot 25；`CastSkill` 重写于 `0x9D20E0`）。

经 `Character.OpTrigSkill` 进入的手动开启与装备应变重触发，在底层 `IsTriggerable` / `IsRetriggerAvailable` 之外还叠加了面向本方单位的可点击闸门，但**当 `owner.isMine == false` 时会直接旁路整套可点击校验**：

| 入口与闸门（RVA） | `owner.isMine == true`（本方单位） | `owner.isMine == false`（非本方单位） | 吟唱状态阻断 |
|---|---|---|---|
| `IsClickable` (`0x9C8120`)<br>`IsOpTriggerable` (`0x9C84A0`) | 调用 `IsClickable`：要求 `IsTriggerable(side, Manual) && !isRemoteControlled && owner.isMine && (!isInChant \|\| chantSuspendable) && gameMode.IsSkillClickable()` | **旁路 `IsClickable`**，直接返回 `IsTriggerable(side, Manual)`，跳过远程控制、吟唱阻断与模式可点闸门 | 本方单位处于不可中止吟唱（`isInChant && !chantSuspendable`）时拦截 |
| `IsRetriggerClickable` (`0x9C8610`)<br>`IsOpRetriggerable` (`0x9C8270`) | 与 `IsRetriggerClickable` 等价：要求 `IsRetriggerAvailable(side) && !isRemoteControlled && owner.isMine && gameMode.IsSkillClickable()` | **旁路 `IsRetriggerClickable`**，直接返回 `IsRetriggerAvailable(side)`，跳过远程控制与模式可点闸门 | **不检查 `isInChant` / `chantSuspendable`**，吟唱期不阻断重触发 |

### 5.2 `BasicSkill.IsAvailable` 4 步短路校验与异常掩码

基类 `BasicSkill.IsAvailable(PlayerSide operationSide)`（`0x9C7FF0`，Slot 19）按顺序执行 4 步短路校验，任一失败立即返回 `false`：

1. **技能类型门控**：`m_data.skillType != SkillType.PASSIVE (0)`（被动技能直接短路返回 `false`，后续三步均不求值）；
2. **技力门槛**：`this.spEnough`（Slot 39；`CastSkill` 重写于 `0x9D47A0`）；
3. **宿主可用性**：`this.ownerCanUseSkill`（`0x9CDFE0`），内部统一封装最大触发次数 `m_triggerCnt` 上限检查、沉默状态（结合 `_canSilenced`）、异常状态（`ownerNotInAbnormalState` `0x9CE280` 与 `ownerCanUseInAbnormalState` `0x9CDEF0`）以及技能激活禁令（`ownerSkillActivatable` `0x9CE2F0`）；
4. **自定义校验器**：若 `_availableValidator`（`0x88`）非空，返回 `_availableValidator.Validate(m_owner)`，否则返回 `true`。

此外，`BasicSkill.CanCastCheckBeforeStart`（`0x9C6CF0`，`CastSkill` 重写于 `0x9D1FC0`）用于在起手前进行二次放行检查；各核心子类在 `IsAvailable` 与显式目标自动触发入口上扩展了额外的准入校验：

- **`CastSkill.IsAvailable`（`0x9D2930`）与 `_IsTokenValid`（`0x9D3990`）**：按严格短路顺序执行 4 层校验——① `!this.isUsedUp`；② `this.ability.isReady`（挂载态、非施放态、冷却就绪与对象激活）；③ 基类 `BasicSkill.IsAvailable(operationSide)`；④ 若 `_onlyAvailableWhenTokenValid (+0x142) == true` 则调用 `_IsTokenValid()`，借用临时列表执行 `owner.FetchTokenOrHost(maxCnt: 128, list, includeDead: false)` 并要求 `list.Count > 0`，否则直接返回 `true`。
- **`CastSkill.UseAutoSkillToTarget`（`0x9D3300`）**：带显式输入目标的自动技能施放入口。依次校验 `BasicSkill.IsAvailableForAutoTrigger(operationSide)`（即 `IsAvailable(operationSide) && m_data.skillType == AUTO (2)`）、重入锁 `!m_hasExplicitInputTargetRequest (+0x158)`，以及空目标门控（当 `inputTarget == null` 时要求 `ability != null && ability.allowNoTarget`）；全部通过后写入 `m_explicitInputTarget (+0x148)` 并置位重入锁，再调用 `UseSkill(operationSide)`——若 `UseSkill` 返回 `false`，立即调用 `_ClearExplicitInputTargetRequest()` 回滚目标与重入锁。
- **`CastSkillWithCost.IsAvailable`（`0x9E0380`）**：先按 `operationSide` 校验 `BattleController.IsCostEnough(m_requiredCost, operationSide)`，费用不足时直接短路，不再求值基类。
- **`AttachOrDetachSkill.IsAvailable`（`0x9C4C60`）**：在调用 `BasicSkill.IsAvailable(operationSide)` 前前置 `!this.isUsedUp && !this.ability.isAttached` 两重校验，因此批量挂载生效期间（以及 `_isInfinity == true` 永续挂载开启后）均无法再次触发。

`Torappu.AbnormalFlag`（`L1518851`）中与技力及技能准入直接相关的枚举位汇总如下：

| 枚举名 | 数值 | 对应 `Entity` 属性（RVA） | 技能 / SP 语义 |
|---|---:|---|---|
| `STUNNED` | `0` | `get_isStunned` (`0x74A1F0`) | 晕眩异常，常规情况下阻断技能开启 |
| `SP_RECOVER_STOPPED` | `1` | `get_spRecoverStopped` (`0x74BEA0`) | 阻止自然、攻击与受击常规 SP 回复 |
| `SILENCED` | `12` | `get_isSilenced` (`0x749F00`) | 沉默状态（受 `BasicSkill._canSilenced` / `EnemySkill._ignoreSilence` 控制） |
| `FROZEN` | `16` | — | 冻结硬控 |
| `FORCE_DISARMED` | `18` | `GetAbnormalFlag(18)` | 强制缴械，不可被 `EnsureSkillOnInAbnormalState` 绕过 |
| `SKILL_NOT_ACTIVATABLE` | `24` | `get_isSkillActivatable` (`0x74A040`) | 禁止激活技能（如 Fever 期间由 `FeverBehaviour` 注入） |
| `LEVITATE` | `25` | — | 浮空硬控 |
| `SP_MODIFY_STOPPED` | `29` | `get_spModifyStopped` (`0x74BC60`) | 阻止 `force == false` 的外部 SP 改写及 `BasicSkill.ReduceSp` 扣费 |
| `SKILL_ACTIVABLE_IN_ABNORMAL` | `34` | `get_isSkillActivatableInAbnormal` (`0x749FA0`) | 允许在异常态中激活技能并参与异常态自解判定 |
| `PALSY` | `39` | `get_isPalsy` (`0x749CB0`) | 麻痹状态 |
| `DOZE` | `43` | `get_inAbnormalStateButNotDoze` (`0x7487C0`) | 沉睡/昏睡状态 |

### 5.3 `Character.EnsureSkillOnInAbnormalState` 异常态自解

`Character.EnsureSkillOnInAbnormalState()`（`0xAB9A40`）处理持有 `SKILL_ACTIVABLE_IN_ABNORMAL (34)` 的干员在异常状态中释放技能的解锁机制。该函数**仅对 `NextAttackOrCombatSkill`（强力击与下次攻击替换类技能）生效**，且不直接原地触发技能，而是通过清除干员身上的可抵抗异常 Buff 来恢复行动能力。触发需同时满足以下全部条件：

1. `this.hasSkill` 为 `true`，且 `this.isSkillActivatableInAbnormal`（`AbnormalFlag.SKILL_ACTIVABLE_IN_ABNORMAL = 34`）为 `true`；
2. `this.skill` 为 `NextAttackOrCombatSkill` 实例，且 `skill.IsAvailable(PlayerSide.DEFAULT /*0*/)` 返回 `true`；
3. 未持有 `AbnormalFlag.FORCE_DISARMED (18)`（强制缴械不可绕过）；
4. 普攻与阻挡近战冷却均已就绪：若 `hasAttack` 则 `attack.isReady == true`，若 `hasCombat` 则 `combat.isReady == true`；
5. 不存在不可抵抗的异常 Buff（`!this.ContainsIrresistibleAbnormalFlagsBuff()`）；
6. **目标存在性成立**：
   - 若 `skill.trigger != null`：`skill.trigger.Search(false)` 返回 `true`；
   - 若 `skill.trigger == null`：`this.attackTrigger != null && this.attackTrigger.Search(false)` 返回 `true`，或 `this.hasCombat && this._FetchCombatTarget() != null`。

上述条件全部满足时，立即调用 `Entity.RemoveAllStatusResistableBuffs(this)` 清除宿主全部可抵抗异常 Buff，解除控制以进入后续攻击与技能替换流程（异常抵抗体系详见 [异常状态与抵抗](../../status/abnormal-states.md)）。

---

## 6. 参考源码索引

所有类定义、行号与 RVA 均源自 [dump.cs](../../assets/il2cpp/dump.cs)（`2.8.01`）。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1 | `SpData::get_maxSp` (`0x257C2C0`)<br>`SpData::CreateFrom` (`0x257BA60`)<br>`Enemy::_GenerateSpData` (`0xAF2B40`)<br>`Entity::DoSetSpInternal` (`0x735C00`) | `spCost * maxChargeTime` 上限、敌方 `ESpData` 接入与 `[0, maxSp]` 钳制写入 |
| §1 | `Entity.SpController::get_isFull` (`0x766C80`)<br>`Entity.SpController::get_progressToFull` (`0x766F50`)<br>`Entity.SpController::get_progressToReady` (`0x767270`)<br>`Entity.SpController::get_progressToNext` (`0x7670E0`)<br>`Entity.SpController::get_progressLayer` (`0x766DB0`)<br>`Entity.SpController::Reset` (`0x7664F0`)<br>`Entity.SpController::UpdateSpData` (`0x766680`) | `SpController` 进度计算属性与运行时 SP 配置更新/重置 |
| §2 | `Entity.SpController::OnTick` (`0x766350`)<br>`Entity.SpController::OnOutputAttackOrHeal` (`0x766120`)<br>`Entity.SpController::OnTakeDamage` (`0x766220`)<br>`Entity.SpController::_RecoverMp` (`0x766AB0`)<br>`Entity.SpController::UpdateSpRecoveryPerSec` (`0x766800`) | 自动/攻击/受击三类回复路径、`ResetButKeepPastTime` 动态变速与 `spRecoverStopped` 早退 |
| §2 | `Entity::OnOutputAttackOrHeal` (`0x73CF00`)<br>`Entity::OnOutputAttackOrHealEachSpell` (`0x73CE50`)<br>`Entity::OnTakeDamage` (`0x73DB90`) | 多段普攻每轮仅回 1 次攻回 SP；受击回 SP 位于无敌/未命中后、护盾节点前 |
| §3 | `Entity::get_spRecoverStopped` (`0x74BEA0`)<br>`Entity::get_spModifyStopped` (`0x74BC60`)<br>`Entity::SetSpInternal` (`0x741600`)<br>`BasicSkill::ReduceSp` (`0x9CB600`)<br>`BasicSkill::OnBorn` (`0x9C9150`)<br>`BasicSkill::UpdateSpRecovery` (`0x9CC040`) | 双 SP 拦截开关、`Modifier.NewSp` 扣费路径、限次用尽永久锁死 `SP_RECOVER_STOPPED` 与 `OnBorn` 无条件挂载 `_extraAbilities` |
| §4 | `UICharacterMenuPanel::OnSkillButtonClicked` (`0x1332970`)<br>`UICharacterMenuPanel::OnSkillRetriggerButtonClicked` (`0x1332C00`)<br>`BattleController::PlayerOp_TrigSkill` (`0x664E80`)<br>`PlayerOperationQueue::AppendTrigSkill` (`0x6D2910`)<br>`PlayerOperationQueue::Drain` (`0x6D2C00`)<br>`PlayerOperationQueue::_DoExecuteOperation` (`0x6D2E70`) | UI 点击与重触发经 `PlayerOperationQueue`（`SKILL = 2`）入队与排空分发 |
| §4 | `DefaultGameMode::HookPlayerOp_TrigSkill` (`0xCE6EF0`)<br>`BattleController::_OpTrigSkillInternal` (`0x6734B0`, `0x673640`)<br>`Character::OpTrigSkill` (`0xABFD50`)<br>`Character::RemoteTrigSkill` (`0xAC1220`)<br>`Character::TriggerAutoSkill` (`0xAC2FE0`) | 手操按 `"skill_retrigger"` 分流并记录日志，以及远程与自动触发入口 |
| §4 | `CastSkill::OnTick` (`0x9D30A0`)<br>`AutoCastablePassiveSkill::OnTick` (`0x9C5BC0`)<br>`NextAttackOrCombatSkill::OnTick` (`0x9ECCA0`)<br>`NextAttackOrCombatSkill::CanAutoCastOnTick` (`0x9EC6C0`) | `AUTO`、`PASSIVE` 及下次攻击强化技的每帧自动触发轮询 |
| §5 | `BasicSkill::IsTriggerable` (`0x9C87F0`)<br>`BasicSkill::IsOpTriggerable` (`0x9C84A0`)<br>`BasicSkill::IsClickable` (`0x9C8120`)<br>`BasicSkill::IsOpRetriggerable` (`0x9C8270`)<br>`BasicSkill::IsRetriggerClickable` (`0x9C8610`)<br>`BasicSkill::IsAvailable` (`0x9C7FF0`)<br>`BasicSkill::CanTriggerWithReason` (`0x9C6D50`)<br>`BasicSkill::CanCastCheckBeforeStart` (`0x9C6CF0`)<br>`BasicSkill::get_ownerCanUseSkill` (`0x9CDFE0`)<br>`CastSkill::IsAvailable` (`0x9D2930`)<br>`CastSkill::_IsTokenValid` (`0x9D3990`)<br>`CastSkill::UseAutoSkillToTarget` (`0x9D3300`)<br>`CastSkillWithCost::IsAvailable` (`0x9E0380`)<br>`AttachOrDetachSkill::IsAvailable` (`0x9C4C60`) | 双门触发准入、可点击闸门与 `owner.isMine` 阵营旁路、基类 4 步短路校验、`CastSkill` 召唤物存活校验与显式目标重入锁回滚、费用前置短路及 `AttachOrDetachSkill` 挂载态拦截 |
| §5 | `Character::EnsureSkillOnInAbnormalState` (`0xAB9A40`) | `NextAttackOrCombatSkill` 满足全部前置与索敌后调用 `RemoveAllStatusResistableBuffs` 解除可抵抗异常 |
