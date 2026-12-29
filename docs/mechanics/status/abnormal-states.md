# 异常状态与抵抗免疫

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [Buff 生命周期、覆盖仲裁与 ActionNode](./buff-system.md) · [常见 Buff 与内部键名对照表](./buff-keys-reference.md)

战斗中的异常状态系统由单项标志位（`AbnormalFlag`，共 `46` 项）、组合状态（`AbnormalCombo`，共 `4` 项）、免疫与反制计数数组（`AbnormalImmune` / `AbnormalComboImmune` / `AbnormalAnti`）、状态抵抗与逐异常抗性（`ONE_MINUS_STATUS_RESISTANCE` 与 `IAbnormalResistanceModifier`）、`17` 个纯异常类 `IAttributesModifier`，以及依赖上述状态位的专项控制器共同构成。

该系统上游承接[属性系统](../combat/attributes.md)（提供 `Attributes` 容器宿主、`AttributesData` 入场 `12` 项初始免疫元数据、`AttributeType.ONE_MINUS_STATUS_RESISTANCE (26)`、`SLOW_DOWN (36)`、`MASS_LEVEL (23)` 与修饰器注册接口）与[Buff 生命周期、覆盖仲裁与 ActionNode](./buff-system.md)（提供 Buff 容器、`StatusResistable` 判定及动作节点）；下游则直接驱动[伤害、治疗与元素损伤](../combat/damage.md)（无敌、不死、禁疗、元素免疫、技力锁）、[实体、能力与状态机](../unit/entity-and-states.md)与[技能系统](../unit/skill/index.md)（控制态切换、异常自解与打断）、[目标选择与索敌](../targeting/target-selection.md)（隐匿、迷彩、孤立、不可选中等过滤）以及[阻挡、寻路与位移](../map/blocking.md)（不可阻挡、束缚、浮空、缚地、恐惧、诱导与失衡免疫）。

---

## 1. 异常生效判定与压制层级

### 1.1 四通道判定流程

异常状态从 Buff 准入、组合展开、抵抗加速到最终属性查询经历四条并行的拦截与合成通道：

![异常状态准入、抵抗加速与查询全链路](../diagrams/guide-abnormal-lifecycle.svg)

![异常状态引用计数、抵抗缩放与下游状态机架构](../diagrams/core-05-abnormal-engine.svg)

### 1.2 单项标志、组合状态、免疫与反制的区别

查询单项异常标志 `Attributes.GetAbnormalFlag(flag)` 的核心实现如下：

```csharp
bool GetAbnormalFlag(AbnormalFlag flag) {
    int idx = (int)flag;
    // 1. 仅当未被普通免疫压制时，直接标志计数生效
    if (m_abnormalImmuneCounter[idx] <= 0 && m_abnormalFlagsCounter[idx] > 0)
        return true;
    // 2. 无论普通免疫如何，都会回退查询激活中的 AbnormalCombo 展开掩码
    return ((1L << (idx & 0x3F)) & m_abnormalComboMgr.m_abnormalFlagMask) > 0;
}
```

等价真值式为：
$$\text{GetAbnormalFlag}(f) = \big(\text{flagCnt}[f] > 0 \;\land\; \text{immuneCnt}[f] \le 0\big) \;\lor\; \big(f \in \text{ActiveComboFlagMask}\big)$$

- **异常免疫（`AbnormalImmune`）**：在查询期压制直接施加的 `m_abnormalFlagsCounter`，但 Buff 本体仍可能挂载在容器上（除非同时被其他准入条件拦截）；**无法压制由 `AbnormalCombo`（如沉睡、放逐）展开产生的底层 `AbnormalFlag`**。
- **组合状态免疫（`AbnormalComboImmune`）**：通过 `m_abnormalComboImmuneCounter` 拦截 `AbnormalCombo`（沉睡、闭锁、放逐、噩梦），是阻断组合状态及其展开底层标志的唯一免疫途径。
- **假设免疫沙盒查询**：`Attributes.GetAbnormalFlagWithImmune(flag, tempImmuneFlag, tempImmuneCombo)` 会临时将 `tempImmuneFlag` 免疫计数 `+1`、将 `tempImmuneCombo` 压入 `AbnormalComboManager` 查询后再弹出还原，用于判定“假设具备额外免疫时目标是否仍处于该异常”。
- **异常反制（`AbnormalAnti`）**：包含准入拦截与实时驱散两项行为：
  1. **准入拦截（`BuffContainer._CheckThroughBuffAbnormalAnti`）**：遍历新 Buff 的 `abnormalFlags`，只要任一标志满足 `owner.attributes.GetAbnormalAnti(flag) == true`，直接拒绝创建该 Buff；
  2. **实时驱散（`BuffContainer._FilterBuffAbnormalAnti`）**：当新 Buff 携带 `abnormalAntiMask > 0` 进入容器时，立即遍历已有 `m_buffs`，对所有 `CheckAbnormalFlagAnti(antiMask) == true` 的既有 Buff 调用 `MarkFinish(true)` 实时清除。
- **状态免疫（`ANTI_STATUS_RESISTABLE = 30`）**：在 `BuffContainer._CheckThroughBuffStatusResistableAnti` 中，若新 Buff 的 `isStatusResistable == true` 且宿主 `GetAbnormalFlag(30)` 为真，则直接拦截并立即回收该 Buff 返回 `null`。

### 1.3 AbnormalCombo 组合展开表与上位包含规则

`AbnormalComboManager` 在静态构造函数中初始化 `ABNORMAL_COMBO_TO_FLAG_MASK`（静态数据位于 `global-metadata.dat` `0x15AFE00`），将 `4` 项组合状态映射为 64 位 `AbnormalFlag` 展开掩码：

| `AbnormalCombo` | 64 位展开掩码 | 展开出的全部 `AbnormalFlag` 成员 | 实战含义与补充规则 |
|---|---:|---|---|
| `SLEEPING (0)`（沉睡） | `0x80028` | `BLOCK_FREE (3)` \| `INVINCIBLE (5)` \| `STUNNED_NO_AMPLIFY_DAMAGE (19)` | 不可阻挡 + 无敌（可被携带穿睡标记 `256` 的伤害穿透）+ 无法行动 |
| `SHELTERING (1)`（闭锁） | `0x40028` | `BLOCK_FREE (3)` \| `INVINCIBLE (5)` \| `FORCE_DISARMED (18)` | 不可阻挡 + 无敌 + 强制缴械（不受无敌压制） |
| `ISOLATE (2)`（放逐） | `0x80028` | `BLOCK_FREE (3)` \| `INVINCIBLE (5)` \| `STUNNED_NO_AMPLIFY_DAMAGE (19)` | 与沉睡共享同一底层标志展开掩码；另由 `Entity.get_isIsolate` 供索敌与特殊规则查询 |
| `NIGHTMARE (3)`（噩梦） | `0x80000` | **`STUNNED_NO_AMPLIFY_DAMAGE (19)`（仅此 `1` 项）** | **不附带无敌与不可阻挡**，仍可被正常阻挡和攻击直至 `40%` 生命值惊醒；附带 `AbnormalComboImmune.SLEEPING (0)` |

- **上位包含规则（`Attributes.GetAbnormalCombo` vs `GetAbnormalComboStrict`）**：
  - `GetAbnormalComboStrict(combo)` 严格查询 `m_abnormalComboMgr.GetComboFlag(combo)`；
  - `GetAbnormalCombo(combo)` 在 `combo == SLEEPING (0)` 未命中时，**显式回退查询 `GetComboFlag(NIGHTMARE = 3)`**。因此 `NIGHTMARE` 在逻辑上被视为 `SLEEPING` 的上位状态，所有面向“沉睡目标”的通用判定默认命中噩梦目标（除非节点显式勾选 `_strictCombo`）。

---

## 2. 状态抵抗、逐异常抗性与重量减半

### 2.1 可抵抗属性与自动抵抗白名单

`Buff.m_isStatusResistable` 在 `Buff._InitIsStatusResistable` 中按 `BuffData.statusResistable` 枚举确定：

- `StatusResistable.NO (0)`：`false`；
- `StatusResistable.YES (1)`：`true`；
- `StatusResistable.AUTOMATIC (2)`：调用 `_AutoCalcIsStatusResistable`，检查 `buff.abnormalFlagMask` 是否命中静态数组 `ABFLAGS_IS_AUTO_STATUS_RESISTABLE` 中的任一位：
  - **`ABFLAGS_IS_AUTO_STATUS_RESISTABLE`**（`global-metadata.dat` `0x15B0B10`）：**`[STUNNED (0), FROZEN (16), DOZE (43), ATTRACTED (41)]`**。注意：**不含 `COLD (23)`，包含 `ATTRACTED (41)`**。`e2c_cold` 与 `c2e_cold` 之所以受到抵抗，是因为其在 [buff_table.json](../assets/client_data/buff_table.json) 中显式配置了 `StatusResistable = 1 (YES)`，而非走 `AUTOMATIC` 判定。
  - **`ABFLAGS_ABLE_TO_BE_RESISTED`**（`global-metadata.dat` `0x15AFF60`）：**`[STUNNED (0), FROZEN (16), COLD (23), DOZE (43)]`**。

### 2.2 状态抵抗与逐异常抗性的乘算加速公式

- **通用状态抵抗**：以反向倍率存储于 `AttributeType.ONE_MINUS_STATUS_RESISTANCE (26)`（默认值 `1.0`，常见「抵抗」为 `0.5`，合法区间 `[0.001, 1000]`）。
- **逐异常抗性聚合（`Attributes.GetAbnormalResistance` 与 `Buff._GetAbnormalResistanceForThisBuff`）**：
  - 同一 `AbnormalFlag` 上多个 `IAbnormalResistanceModifier`（当前仅 `Buff` 实现）的抗性值**直接相加**（$\sum r_i$）；
  - 若单个 Buff 同时携带多个 `AbnormalFlag`，`_GetAbnormalResistanceForThisBuff` 遍历 `0..45` 全部置位，取宿主各对应异常抗性的**最大值**（$R_{\max}$）。
- **每帧动态缩放公式（`Buff._PreprocessDeltaTime`）**：
  ```csharp
  if (m_isStatusResistable) {
      FP factor = TSMath.Max(FP(0.001f), owner.oneMinusStatusResistance * (FP.One - _GetAbnormalResistanceForThisBuff()));
      if (MathUtil.Equals(factor, FP.Zero)) factor = MathUtil.FP_LARGE_EPS;
      dt = dt / factor;   // 通用抵抗与逐异常抗性乘算；抵抗越高 dt 越大、剩余时间流逝越快
  }
  ```
  等价公式为：
  $$\text{dt}_{\text{eff}} = \frac{\text{dt}}{\max\big(0.001,\; \text{oneMinusStatusResistance} \times (1 - R_{\max})\big)}$$
  通用状态抵抗与逐异常抗性之间为**乘算关系**（下限钳制 `0.001f`），且在战斗中**中途获得或失去抵抗会从当帧起立即改变当前受控 Buff 剩余时间的流逝速度**。

### 2.3 浮空与缚地的重量减半与准入检查

- **重量 `> 3` 入场一次性减半（`Buff._ModifyLifeTimeFinally`）**：
  - 在 `Buff.Reset` 创建瞬间执行：若宿主为 `Enemy`、Buff 携带 `LEVITATE (25)` 或 `GROUND_BOUND (45)` 且 `enemy.massLevel > 3`，直接执行 **`m_lifeTime = m_lifeTime / FP(2)`**；
  - `Consts` 硬编码常量为 `LEVITATE_TIME_REDUCE_MASS_LEVEL = 3`、`LEVITATE_TIME_REDUCE_RATIO = 2`、`GROUND_BOUND_TIME_REDUCE_MASS_LEVEL = 3`、`GROUND_BOUND_TIME_REDUCE_RATIO = 2`。该缩减仅在创建时对总时长作一次除法，与状态抵抗的每帧动态流逝相互独立。
- **浮空与缚地准入条件**：
  - `BuffContainer._CheckThroughLevitateBuffCondition`：`LEVITATE (25)` 仅限地面态或已处于 `isGroundBound` 的 `Enemy`；若目标已处于浮空态，则新 Buff 必须同时携带 `FORCE_LEVITATE (36)` 才放行；
  - `BuffContainer._CheckThroughGroundBoundBuffCondition`：`GROUND_BOUND (45)` 仅限飞行态或已浮空且当前未处于 `isGroundBound` 的 `Enemy`，生效瞬间立即解除阻挡。

### 2.4 时长缩减数值算例

#### 算例 1：通用抵抗与逐异常抗性中途变化

某干员受到基础时长 `6.0s` 的可抵抗晕眩：
1. 前 `1.0s` 无任何抵抗：$\text{dt}_{\text{eff}} = \text{dt}$，消耗 `1.0s`，剩余 `5.0s`。
2. 第 `1.0s` 获得「抵抗」（`oneMinusStatusResistance = 0.5`）与 `20%` 晕眩抗性（$r = 0.2$）：
   - 缩放分母 $= 0.5 \times (1 - 0.2) = 0.4$，时间流速变为 `2.5` 倍；
   - 剩余 `5.0s` 需 `5.0 / 2.5 = 2.0s` 结束，总持续时间为 `1.0 + 2.0 = 3.0s`。

#### 算例 2：重量大于 3 的敌人受浮空与抵抗

某重量 `4` 的敌人受到基础时长 `5.0s` 的可抵抗浮空：
1. 创建瞬间因 `massLevel > 3`，`m_lifeTime` 除以 `2`，总时长缩减为 `2.5s`。
2. 若该敌人同时拥有 `50%` 通用抵抗（`oneMinusStatusResistance = 0.5`），则运行期每帧以 `2` 倍流速消耗，实际持续 `2.5 / 2 = 1.25s`。

#### 算例 3：麻痹在抵抗下的衰减周期

`palsy[stack]` 自身为无限时长（`INFINITY`），检测到宿主拥有抵抗时派生子 Buff `palsy_resistance_timer`（黑板 `palsy_resistance_timer.interval = 10.0`，经前缀剥离传入作为 `interval`），由 `Nodes.UpdatePalsyDecayInterval` 按 $\text{Clamp}(\text{baseInterval} \times \max(\text{minFactor}, \text{oneMinusStatusResistance} \times (1 - \text{GetAbnormalResistance}(\text{PALSY}))), \text{minInterval}, \text{baseInterval})$ 缩放衰减周期。对常规抵抗（`0.5`），衰减周期为 `10.0 * 0.5 = 5.0s` 减少 `1` 层（完整 BSON 模板见[通用战斗 BSON 模板](./buff-keys-reference.md)）。

---

## 3. 状态机抢占、受控自解与累积免疫

### 3.1 干员控制态抢占优先级

`Character.States.BasicState.ShouldSwitchToAbnormalState` 定义干员在多种控制状态共存时的状态机切换优先级：
$$\text{DOZE}\;(13) \;>\; \text{STUN}\;(5) \;>\; \text{FROZEN}\;(9)$$
当高优先级控制状态结束时，若低优先级控制标志仍有效，状态机会直接切换至该低优先级控制态。

### 3.2 异常强启技能与受控自解

- **手动开启**：当干员携带 `SKILL_ACTIVABLE_IN_ABNORMAL (34)` 并触发 `Character.OnSkillStart` 时，自动调用 `BuffContainer.RemoveAllStatusResistableBuffs()` 清除全部可抵抗控制 Buff。
- **自动触发强力击（`Character.EnsureSkillOnInAbnormalState`）**：若干员具备 `SKILL_ACTIVABLE_IN_ABNORMAL (34)`、持有就绪的 `NextAttackOrCombatSkill`、未处于 `FORCE_DISARMED (18)`、身上无不可抵抗控制 Buff（`!ContainsIrresistibleAbnormalFlagsBuff`）且索敌命中有效目标，同样执行 `RemoveAllStatusResistableBuffs()` 解除控制并攻击。

### 3.3 连续受控累积免疫三态机（AbnormalAccumulateImmuneAbility）

部分单位挂载 `AbnormalAccumulateImmuneAbility`，针对白名单或黑名单内的每项 `AbnormalFlag` / `AbnormalCombo` 独立维护三态机（`Idle = 0`、`Accumulating = 1`、`Immune = 2`），并复用 `MoveLikeRespawnSkillHelper.AbnormalFlagModifier` 注入临时 `immuneMask` / `comboImmuneMask`：

1. **累积阶段（`Accumulating`）**：每帧确认该异常仍在生效、未被免疫且来源通过 `_sourceValidators` 校验时累加 `elapsed += dt`。若任一帧该异常不再存在，则**立即将 `elapsed` 归零并退回 `Idle`**（不支持分段累计）。
2. **免疫窗口（`Immune`）**：当连续受控时长 `elapsed >= m_duration` 时，切换至 `Immune` 并设置 `immuneRemaining = m_immuneDuration`，通过 `m_immuneModifier` 向 `Attributes` 注册对应的免疫掩码；若 `_clearMatchingBuffsOnImmune` 为真，同步移除宿主身上对应的异常 Buff，并挂载 `_feedbackBuffs` 与免疫特效。
3. **窗口结束**：`immuneRemaining <= 0` 时清空计时并返回 `Idle`，注销对应免疫掩码。

### 3.4 实体异常聚合判定与特例标志

- **能力与普攻聚合**：
  - `Entity.get_canUseAbility`：`!isStunned && !isFrozen && !isLevitate && !GetAbnormalFlag(PALSYING = 40) && !isDoze`；
  - `Entity.get_canUseAtkOrCbt`：`canUseAbility && !isDisarmed`；
  - **`Entity.get_isDisarmed`**：`FORCE_DISARMED(18) || (DISARMED(11) && !INVINCIBLE(5))`（**`INVINCIBLE` 压制普通缴械但无法压制强制缴械**）。
- **移动、转向、阻挡与伪装聚合**：
  - `Entity.get_canMove`：`!isStunned && !UNMOVABLE(13) && !UNMOVABLE_PRIVATE(22) && !isFrozen && !isLevitate`；同时 `Entity.FaceTo` 在非固定朝向时复用 `canMove`，因此束缚（`13`）与自缚（`22`）同样阻断普通非强制转向（详见[实体体系与单位状态机](../unit/entity-and-states.md)）；
  - `Entity.get_isBlockFree`：`BLOCK_FREE(3) || FEARED(33) || ATTRACTED(41) || m_isBlockFree`（`FEARED_PRIVATE(42)` 不在其中）；
  - `Entity.get_isCamouflage`：`CAMOUFLAGE(17) && !CheckAbnormalImmune(INVISIBLE = 9)`；
  - `Entity.inAbnormalStateButNotDoze`：判定是否处于异常态时单独排除 `DOZE (43)`。
- **Buff 5 项异常暂停恢复**：`Buff._UpdateIsEnabledIfNotFinished` 仅受 `isSilenced`、`isStunned`、`isFrozen`、`isActuallyLevitate`、`isActuallyGroundBound` 驱动；切态时原子增删 `Attributes` 修饰与异常抗性修饰并派发 `ON_BUFF_ENABLE (24)` / `ON_BUFF_DISABLE (25)`。
- **冷门与成对标志**：
  - `OUT_OF_GROUND (28)`：由 `LassoProjectile._ValidForLassoProjectile` 读取（`!GetAbnormalFlag(28)`），用作套索类弹道无效标志，而非“不占据地面地块”；
  - `BUFF_ADD_CAN_BE_CANCELED_IF_DEFENSE (37)` 与 `DEFENSE_BUFF_ADD_IF_CANCELABLE_BUFF (38)`：在 `BuffContainer.NewBuff` 中成对判定——若来源含 `37` 且宿主含 `38`，直接拒绝创建该 Buff；另有 `Nodes.CheckAndBlockBuffByAbnormalFlags` 可按标志位拦截 Buff 施加。

---

## 4. 专项异常控制器与免疫共享广播

### 4.1 寒冷 → 冻结

敌我两侧采用两套独立模板结构（详见[通用战斗 BSON 模板](./buff-keys-reference.md)与[常见 Buff 与内部键名对照表](./buff-keys-reference.md)）：
- **我方对敌**：`c2e_cold`（`disableOverride = true, TriggerCnt = 1`）在命中另一条未触发 `c2e_cold` 时双条同步触发 `ON_BUFF_TRIGGER`，各自派生 `c2e_freeze[holder]` → `c2e_freeze`（`MAGIC_RESISTANCE ADDITION -15`）；
- **敌方对我**：`e2c_cold` 在 `ON_BUFF_START` 检测到既有 `e2c_cold` 或 `e2c_freeze` 时清空全部 `e2c_cold` 并换挂 `e2c_freeze`（无减法抗）。

### 4.2 麻痹（Unit.PalsyController 与 Enemy.States.PalsyState）

- **叠层、限流与阵营切换重算**：`palsy[stack]` 配置 `MaxStackCnt = 3`、`AbnormalFlags = [PALSY(39)]`、`StatusResistable = AUTOMATIC (2)`。`Unit.PalsyController` 可通过 `AddPalsyLimit` 动态将 `currentPalsyMaxStackCnt` 限缩（例如 `battle_misc_table.json` 中的 `palsyLimitedStackCnt = 2`），并在溢出时通过 `TryOverflowPalsy` / `_TryOverflow` 触发溢出回调与 `palsyOverflowEffect` 特效。此外，当单位通过 `Unit.SwitchSide` 切换阵营并完成 `BattleController.UnregisterUnit` → `Entity.SwitchSide` → `BattleController.RegisterUnit` 后，会**立即查询 `buffContainer.TryGetOverrideGroup("palsy[stack]")`，命中时直接调用 `PalsyController._TryOverflow(group, 0)`** 触发麻痹叠层上限检查与溢出结算，无需等待下一次叠层。
- **打断范围、豁免与回调边界**：
  - **家族掩码与豁免（`Enemy.CanDoAbilitySpellOn`）**：敌方麻痹打断前置检查使用位掩码 **`3`（`1 << 0 | 1 << 1`）**，**仅拦截 `Ability.FamilyGroup.ATTACK (0)` 与 `COMBAT (1)` 家族能力**并输出 `Ability.FinishReason.PALSY (4)`；敌方 **`SKILL (2)`、`TALENT (3)`、`GENERAL (4)` 家族能力，以及显式标记 `ignorePalsyInterrupt == true` 的普攻/近战能力均豁免此打断**；
  - **状态切换**：普攻前摇触发时 `Enemy.OnTriggerPalsy` 调用 `DoFinish(PALSY = 4, false)` 切入 `Enemy.States.PalsyState` 并挂载 `0.5s` 的 `palsying`（`PALSYING = 40`）；
  - **不触发 `OnAbilityInterrupted`（`Entity.OnAbilityFinish`）**：`Entity.OnAbilityFinish` 先对全部 5 种 `Ability.FinishReason`（`NORMAL_EXIT(0)`、`INTERRUPTED(1)`、`OWNER_DEAD(2)`、`TARGET_DEAD(3)`、`PALSY(4)`）调用 `buffContainer.OnAbilityFinish(ability)`，随后**严格仅当 `reason == INTERRUPTED (1)` 时**才额外调用 `buffContainer.OnAbilityInterrupted(ability)`。因此麻痹打断传入的 `PALSY (4)` **不会触发 `BuffContainer.OnAbilityInterrupted`**（目标死亡 `3` 或自身死亡 `2` 亦然），依赖 `OnAbilityInterrupted` 监听能力被打断的机制对麻痹打断无响应。
- **抵抗衰减**：黑板 `palsy_resistance_timer.interval = 10.0` 经前缀剥离传入子 Buff `palsy_resistance_timer`，由 `Nodes.UpdatePalsyDecayInterval` 乘以常规抵抗 `0.5` 后将衰减周期缩减为 `5.0s` 每层。

### 4.3 沉睡与噩梦（Nightmare）

`sleep` 施加 `AbnormalCombo.SLEEPING (0)`；`nightmare`（`OverrideType = UNIQUE (2)`）施加 `AbnormalCombo.NIGHTMARE (3)` 与 `AbnormalComboImmune.SLEEPING (0)`：
- 启动时通过 `Nodes.AssignValueToBB` 读取 `nightmare_wake_hp_ratio`（`buff_table.json` 为 `0.4`，模板 `_value = 0.5` 仅作缺省回退），计算惊醒上限 `nightmare_dmg_cap = MAX_HP * 0.4`；
- 受击时常规单位累计 `modifier.value`，`IsPropLikeEnemy`（道具/次数盾敌方）每次受击累加 `+1`；达到上限后调用 `Unit.TriggerNightmareWake` 派发 `ON_NIGHTMARE_WAKE (110)` 并清除沉睡，由 `Unit.ConsumeNightmareWake` 消费唤醒事件。

### 4.4 小睡（Doze）

`doze` / `doze[inf]` 显式配置 `StatusResistable.YES (1)` 与 `AbnormalFlags = [DOZE(43)]`，驱动干员进入 `Character.States.DozeState`（其本身亦实现 `IAttributesModifier`，在状态机激活期间向干员附加 `2088` 掩码），动画参数由 `battle_misc_table.json` 配置 `defaultDozeAnimPlaybackSpeed = 0.65`、`defaultDozeAnim = "Idle"`；特定干员分支策略见 `Act56SideChainMemberPolicy`。

### 4.5 恐惧与诱导（FearController 与 AttractController）

- **恐惧（`FEARED = 33` / `FEARED_PRIVATE = 42`）**：`fear` Buff 配置 `StatusResistable.YES (1)`、`AbnormalFlags = [33]`。`Enemy.FearController` 常量 `MAX_FEAR_MOVE_DISTANCE = 5`，维护 `m_fearBuffDict`、`DirectionCursor`（`m_fearCursor`）与 `Route`（`m_fearRoute`）覆盖敌方逃跑寻路目标；
- **诱导（`ATTRACTED = 41`）**：`Enemy.AttractController` 维护 `m_attractBuffDict`、`DirectionCursor`（`m_attractCursor`）与 `Route`（`m_attractRoute`）牵引敌方朝目标地块移动。

### 4.6 缚地（GroundBoundController）与浮空竞争序号锁

- **控制器与高度基准**：`GroundBoundController` 监听 `Attributes` 的 `onAbnormalFlagDirty`（`_OnAbnormalFlagDirty`），在 `GROUND_BOUND (45)` 激活与退出时通过 `_OnEnter` / `_OnExit` 切换 `m_isActive` 状态，并由 `GetBaseHeight` / `GetGroundedHeight` / `GetHeightOffset`（静态常量 `HEIGHT_OFFSET`）处理飞行单位落地的高度基准与地面判定。
- **缚地与浮空 `0 → 1` 上升沿序号锁（`Entity._UpdateAbnormalPresentSeq`）**：当 `GROUND_BOUND (45)` 与 `LEVITATE (25)` 同时存在于同一实体时，裁决依据并非“最后一次施加时间”，而是由 `Entity._OnAbnormalFlagDirty` → `Entity._UpdateAbnormalPresentSeq` 维护的 **`0 → 1` 上升沿单调序号锁**（其余 44 项 `AbnormalFlag` 不参与序号记录）：
  - 实体维护单调自增序号 `m_nextAbnormalPresentSeq (+0x98)` 及两槽序号 `m_groundBoundPresentSeq (+0xA0)`、`m_levitatePresentSeq (+0xA8)`；
  - 当 `GROUND_BOUND (45)` 或 `LEVITATE (25)` 标脏为 `true` 时，**仅当对应槽位序号为 `0` 时**才赋值为 `++m_nextAbnormalPresentSeq`；仅当状态彻底断开为 `false` 时才重置为 `0`；
  - 两者竞争时**更晚从 `0` 激活为 `1`（序号更大）的状态胜出**。因此若旧状态尚未断开归零，期间对其进行叠挂或续期（例如先缚地 `seq = 1` → 再浮空 `seq = 2` → 续挂缚地，或先浮空 `seq = 1` → 再缚地 `seq = 2` → 以 `FORCE_LEVITATE` 续浮空），原槽位序号均保持不变、**无法反压对手**（索敌行动模式比对详见[索敌、可选性与目标选择](../targeting/target-selection.md)）。

### 4.7 异常免疫共享广播（AbnormalImmuneShareManager）

`AbnormalImmuneShareManager` 负责将 Boss 获得的免疫状态实时同步至同场指定杂兵：
1. 通过 `_RegisterBoss` 监听 Boss 的 `ON_BUFF_START` 事件（回调 `m_onBossBuffStart`）；
2. 在 `_OnBossBuffStart` 中依次按 `_flagEntries`（比对 `buff.abnormalFlagMask`）、`_comboEntries`（比对 `buff.abnormalComboMask`）与 `_buffKeyEntries`（比对 `buff.key`）匹配；
3. 命中尚未激活的 `state` 时调用 `_ActivateState`：将 `state` 加入 `m_activatedStates` 并倒序遍历 `m_targets`（同时清理已销毁的弱引用），对每个存活目标敌人调用 `GlobalEnvSystem.OnEnvChanged(enemy, state)` 下发共享免疫环境状态；新出生单位通过 `_OnUnitBorn` 补收已激活的 `m_activatedStates`。

---

## 5. 17 个纯异常 IAttributesModifier 与全量 20 类掩码表

`Attributes.IAttributesModifier` 的 `20` 个直接实现类中，除 `SimpleAttributeModifier`、`Torappu.Battle.Buff` 与 `Deck.Card.DeckBuffWrapper` 同时提供数值修饰与异常掩码外，其余 **`17` 个类** 的 `GetValue` 恒返回 `false`、`get_attributeMask` 恒返回 `0`，仅作为异常/免疫/组合状态掩码提供器注册至 `m_abnormalFlagModifiers` 与 `m_abnormalComboMgr`：

### 5.1 17 个纯异常类精确掩码解码

| 分类 | 类名 | `abnormalFlagMask`（精确解码） | 免疫掩码 | 机制说明 |
|---|---|---|---|---|
| 干员状态机 | `Character.States.DozeState` | `2088` = `BLOCK_FREE(3) \| INVINCIBLE(5) \| DISARMED(11)` | `0` | 小睡状态 |
| 干员状态机 | `Character.States.FreezeState` | `2048` = `DISARMED(11)` | `0` | 干员冻结状态（暂停动画并禁普攻） |
| 干员状态机 | `Character.States.RebornState` | `40` = `BLOCK_FREE(3) \| INVINCIBLE(5)` | `0` | 干员替身假死重生状态 |
| 干员状态机 | `Character.States.DialogState` | `40` = `BLOCK_FREE(3) \| INVINCIBLE(5)` | `0` | 干员剧情对话状态 |
| 敌方状态机 | `Enemy.States.FreezeState` | `2048` = `DISARMED(11)` | `0` | 敌方冻结状态 |
| 敌方状态机 | `Enemy.States.LevitateState` | `2312` = `BLOCK_FREE(3) \| UNBALANCE_IMMUNE(8) \| DISARMED(11)` | `0` | 浮空状态（免疫推拉失衡并禁止普攻） |
| 敌方状态机 | `Enemy.States.UnbalanceState` | `8` = `BLOCK_FREE(3)` | `0` | 推拉失衡状态 |
| 敌方状态机 | `Enemy.States.DisappearState` | `296` = `BLOCK_FREE(3) \| INVINCIBLE(5) \| UNBALANCE_IMMUNE(8)` | `0` | 离场消失状态 |
| 敌方状态机 | `Enemy.States.BlinkState` | `296` = `BLOCK_FREE(3) \| INVINCIBLE(5) \| UNBALANCE_IMMUNE(8)` | `0` | 闪现位移状态 |
| 敌方状态机 | `Enemy.States.RebornState` | `296` = `BLOCK_FREE(3) \| INVINCIBLE(5) \| UNBALANCE_IMMUNE(8)` | `0` | 敌方多阶段重生状态 |
| 敌方状态机 | `Enemy.States.DialogState` | `40` = `BLOCK_FREE(3) \| INVINCIBLE(5)` | `0` | 敌方剧情对话状态 |
| 技能与控制器 | `Torappu.Battle.BasicSkill` | `_allowSpRecoveryWhenAffecting ? 0 : 2`（`SP_RECOVER_STOPPED(1)`） | `0` | 技能持续期间锁定技力自然回复 |
| 技能与控制器 | `Torappu.Battle.EnemySkill` | `2`（`SP_RECOVER_STOPPED(1)`） | `_immuneStunWhenAffecting ? 1 : 0`（`STUNNED(0)`） | 敌方技能释放期间锁技力并按配置免疫晕眩 |
| 技能与控制器 | `Entity.EPController` | `0x200000`（`1 << 21`，`ELEMENT_FREE_ALL(21)`） | `0` | 元素爆发冷却期间免疫一切元素损伤 |
| 技能与控制器 | `Torappu.Battle.FeverBehaviour` | `0x1000000`（`SKILL_NOT_ACTIVATABLE(24)`） | `0` | Fever 期间禁止手动触发技能 |
| 技能与控制器 | `Skills.SandboxV3RecipeHolder` | `2`（`SP_RECOVER_STOPPED(1)`） | `0` | 生息演算配方生效/锁定期间禁用技力回复 |
| 通用封装 | `MoveLikeRespawnSkillHelper.AbnormalFlagModifier` | 读取字段 `mask (+0x10)` | 字段 `immuneMask (+0x18)` / `comboImmuneMask (+0x20)` | 供移动部署与 `AbnormalAccumulateImmuneAbility` 复用 |

### 5.2 全量 20 个 IAttributesModifier 五项掩码 RVA 全表

| # | 类全名 | `dump.cs` 行号 | `get_abnormalFlagMask` | `get_abnormalImmuneMask` | `get_abnormalAntiMask` | `get_abnormalComboMask` | `get_abnormalComboImmuneMask` | 分类备注 |
|---:|---|---:|---|---|---|---|---|---|
| 1 | `SimpleAttributeModifier` | [L385403](../assets/il2cpp/dump.cs#L385403) | `0x5307E0` | `0x5307D0` | `0x693A20` | `0x685F20` | `0x693A30` | 数值+异常 |
| 2 | `Torappu.Battle.Buff` | [L390793](../assets/il2cpp/dump.cs#L390793) | `0x6CF720` | `0x6CF7A0` | `0x6CF5A0` | `0x6CF6A0` | `0x6CF620` | 数值+异常+抗性 |
| 3 | `Deck.Card.DeckBuffWrapper` | [L393641](../assets/il2cpp/dump.cs#L393641) | `0x71D3D0` | `0x71D430` | `0x71D2B0` | `0x71D370` | `0x71D310` | 数值+异常 |
| 4 | `Torappu.Battle.EnemySkill` | [L396793](../assets/il2cpp/dump.cs#L396793) | `0x7314D0` | `0x731580` | `0x7313B0` | `0x731470` | `0x731410` | 纯异常 |
| 5 | `Entity.EPController` | [L397222](../assets/il2cpp/dump.cs#L397222) | `0x75E0D0` | `0x75E150` | `0x75DFB0` | `0x75E070` | `0x75E010` | 纯异常 |
| 6 | `Torappu.Battle.BasicSkill` | [L437822](../assets/il2cpp/dump.cs#L437822) | `0x9CC920` | `0x9CC9D0` | `0x9CC800` | `0x9CC8C0` | `0x9CC860` | 纯异常 |
| 7 | `Torappu.Battle.FeverBehaviour` | [L438652](../assets/il2cpp/dump.cs#L438652) | `0x9D63E0` | `0x9D6440` | `0x9D62C0` | `0x9D6380` | `0x9D6320` | 纯异常 |
| 8 | `MoveLikeRespawnSkillHelper.AbnormalFlagModifier` | [L440293](../assets/il2cpp/dump.cs#L440293) | `0x52E660` | `0x523C50` | `0x6B69E0` | `0x6B69E0` | `0x523C40` | 纯异常 |
| 9 | `Character.States.DozeState` | [L458433](../assets/il2cpp/dump.cs#L458433) | `0xAE33D0` | `0xAE3430` | `0xAE32B0` | `0xAE3370` | `0xAE3310` | 纯异常 |
| 10 | `Character.States.FreezeState` | [L458498](../assets/il2cpp/dump.cs#L458498) | `0xAFC7D0` | `0xAFC830` | `0xAFC6B0` | `0xAFC770` | `0xAFC710` | 纯异常 |
| 11 | `Character.States.RebornState` | [L458584](../assets/il2cpp/dump.cs#L458584) | `0xAFDF20` | `0xAFDF80` | `0xAFDE00` | `0xAFDEC0` | `0xAFDE60` | 纯异常 |
| 12 | `Character.States.DialogState` | [L458664](../assets/il2cpp/dump.cs#L458664) | `0xAE2A60` | `0xAE2AC0` | `0xAE2940` | `0xAE2A00` | `0xAE29A0` | 纯异常 |
| 13 | `Enemy.States.FreezeState` | [L460858](../assets/il2cpp/dump.cs#L460858) | `0xB0FF70` | `0xB0FFD0` | `0xB0FE50` | `0xB0FF10` | `0xB0FEB0` | 纯异常 |
| 14 | `Enemy.States.LevitateState` | [L460923](../assets/il2cpp/dump.cs#L460923) | `0xB11CE0` | `0xB11D50` | `0xB11B90` | `0xB11C70` | `0xB11C00` | 纯异常 |
| 15 | `Enemy.States.UnbalanceState` | [L461000](../assets/il2cpp/dump.cs#L461000) | `0xB1A6E0` | `0xB1A740` | `0xB1A5C0` | `0xB1A680` | `0xB1A620` | 纯异常 |
| 16 | `Enemy.States.DisappearState` | [L461285](../assets/il2cpp/dump.cs#L461285) | `0xB086A0` | `0xB08700` | `0xB08580` | `0xB08640` | `0xB085E0` | 纯异常 |
| 17 | `Enemy.States.BlinkState` | [L461402](../assets/il2cpp/dump.cs#L461402) | `0xB02CA0` | `0xB02D00` | `0xB02B80` | `0xB02C40` | `0xB02BE0` | 纯异常 |
| 18 | `Enemy.States.RebornState` | [L461470](../assets/il2cpp/dump.cs#L461470) | `0xB15760` | `0xB157C0` | `0xB15640` | `0xB15700` | `0xB156A0` | 纯异常 |
| 19 | `Enemy.States.DialogState` | [L461562](../assets/il2cpp/dump.cs#L461562) | `0xB075F0` | `0xB07650` | `0xB074D0` | `0xB07590` | `0xB07530` | 纯异常 |
| 20 | `Skills.SandboxV3RecipeHolder` | [L515139](../assets/il2cpp/dump.cs#L515139) | `0xD96FD0` | `0xD97030` | `0xD96EB0` | `0xD96F70` | `0xD96F10` | 纯异常 |

---

## 6. 底层枚举、字段偏移与配置常量

### 6.1 Torappu.AbnormalFlag 完整 46 项枚举表

位置：[dump.cs L1518851-L1518902](../assets/il2cpp/dump.cs#L1518851-L1518902)（`TypeDefIndex: 39316`，底层类型 `int`，共 **`46` 项** `0..45`，`E_NUM = 46`）：

| 数值 | 枚举成员名 | 中文名称 | 用途 / 关联属性与接口 |
|---:|---|---|---|
| `0` | `STUNNED` | 晕眩 | `Entity.isStunned`；`AttributesData.stunImmune` `[AbnormalImmuneMeta(0)]`；`ba.stun` |
| `1` | `SP_RECOVER_STOPPED` | 阻回 | `Entity.spRecoverStopped`；拦截非强制正值 SP 回复（见[伤害、治疗与元素损伤](../combat/damage.md)） |
| `2` | `TARGET_FREE` | 不可选中 | `Entity.isTargetFree`；全阵营不可作为攻击/技能目标 |
| `3` | `BLOCK_FREE` | 不可阻挡 | `Entity.isBlockFree` |
| `4` | `HIDDEN` | 隐藏 | `Entity.isHidden` / `isHiddenToAlly` |
| `5` | `INVINCIBLE` | 无敌 | `Entity.isInvincible`；取消常规及含 `32768` 的生命流失（见[伤害、治疗与元素损伤](../combat/damage.md)） |
| `6` | `UNDEADABLE` | 不死 | `Entity.isUndeadable`；锁定最小 HP 不低于 `1` |
| `7` | `HEAL_FREE` | 禁疗 | `Entity.isHealFree`；取消非强制治疗 |
| `8` | `UNBALANCE_IMMUNE` | 失衡免疫 | `Entity.isUnbalanceImmune`（推拉免疫） |
| `9` | `INVISIBLE` | 隐匿 | 不阻挡时不成为敌方攻击目标（`ba.invisible`） |
| `10` | `UNUSED_PLACEHOLDER_1` | — | 未使用占位符 1 |
| `11` | `DISARMED` | 缴械 | `Entity.isDisarmed`（禁止普通攻击） |
| `12` | `SILENCED` | 沉默 | `Entity.isSilenced`；`AttributesData.silenceImmune` `[AbnormalImmuneMeta(12)]` |
| `13` | `UNMOVABLE` | 束缚 | `Entity.isUnmovable`；无法移动（`ba.root`） |
| `14` | `UNUSED_PLACEHOLDER_2` | — | 未使用占位符 2 |
| `15` | `ALLY_TARGET_FREE` | 孤立 | `Entity.isAllyTargetFree`（不受友方目标选取） |
| `16` | `FROZEN` | 冻结 | `Entity.isFrozen`；`AttributesData.frozenImmune` `[AbnormalImmuneMeta(16)]`；`ba.frozen` |
| `17` | `CAMOUFLAGE` | 迷彩 | `Entity.isCamouflage`（`ba.camou`） |
| `18` | `FORCE_DISARMED` | 强制缴械 | `autochess_enemy_preview_buff` 等使用 |
| `19` | `STUNNED_NO_AMPLIFY_DAMAGE` | 无法行动 | 类晕眩但无额外放大语义 |
| `20` | `DISABLE_COMBAT` | 禁用近战 | 禁用近战阻挡攻击 |
| `21` | `ELEMENT_FREE_ALL` | 元素免疫 | `Entity.isEPFreeAll`；免疫元素损伤 |
| `22` | `UNMOVABLE_PRIVATE` | 自缚 | 内部自锁不可移动 |
| `23` | `COLD` | 寒冷 | `Entity.isCold`；`ba.cold`；2 层转冻结 |
| `24` | `SKILL_NOT_ACTIVATABLE` | 静默 | 禁止开启主动技能 |
| `25` | `LEVITATE` | 浮空 | `Entity.isLevitate` / `isActuallyLevitate`；`AttributesData.levitateImmune` `[AbnormalImmuneMeta(25)]`；`ba.levitate` |
| `26` | `DURANCE` | 禁锢 | 禁锢状态标志 |
| `27` | `NOT_WITHDRAWABLE` | 无法撤退 | 禁止主动撤退 |
| `28` | `OUT_OF_GROUND` | 离场 | 套索弹道判定无效标志（`LassoProjectile._ValidForLassoProjectile`） |
| `29` | `SP_MODIFY_STOPPED` | 技力封闭 | `Entity.spModifyStopped`；拦截一切非强制 SP 增减 |
| `30` | `ANTI_STATUS_RESISTABLE` | 状态免疫 | `status_resistable_anti` Buff 唯一使用的标志位 |
| `31` | `DISARMED_COMBAT` | 战栗 | `AttributesData.disarmedCombatImmune` `[AbnormalImmuneMeta(31)]`；`ba.tremble` |
| `32` | `TOWER_TARGET_FREE` | 塔不可选中 | 装置/召唤塔等不可选中 |
| `33` | `FEARED` | 恐惧 | `Entity.isFeared`；`AttributesData.fearedImmune` `[AbnormalImmuneMeta(33)]`；`ba.fear` |
| `34` | `SKILL_ACTIVABLE_IN_ABNORMAL` | 技能强启 | `Entity.isSkillActivatableInAbnormal`（异常状态下仍可开技能） |
| `35` | `MOTION_TARGET_FREE` | 地面规避 | `Entity.isMotionTargetFree` |
| `36` | `FORCE_LEVITATE` | 浮空强化 | 强力浮空标志（允许对已浮空目标再次施加浮空） |
| `37` | `BUFF_ADD_CAN_BE_CANCELED_IF_DEFENSE` | Buff可抵挡 | Buff 施加时的可抵挡标记 |
| `38` | `DEFENSE_BUFF_ADD_IF_CANCELABLE_BUFF` | Buff抵挡 | 抵挡可抵挡 Buff 施加的防御标记 |
| `39` | `PALSY` | 麻痹 | `Entity.isPalsy`；`AttributesData.palsyImmune` `[AbnormalImmuneMeta(39)]`；`ba.palsy` |
| `40` | `PALSYING` | 麻痹震颤 | `Entity.isPalsying`；麻痹触发打断攻击瞬间状态（`palsying` Buff `0.5s`） |
| `41` | `ATTRACTED` | 诱导 | `Entity.isAttracted`；`AttributesData.attractImmune` `[AbnormalImmuneMeta(41)]`；`ba.attract` |
| `42` | `FEARED_PRIVATE` | 自惧 | 私有恐惧标记 |
| `43` | `DOZE` | 小睡 | `Entity.isDoze`；`Character.States.DozeState` |
| `44` | `TELEPORTED` | 被传送 | `AttributesData.teleportImmune` `[AbnormalImmuneMeta(44)]` |
| `45` | `GROUND_BOUND` | 缚地 | `Entity.isGroundBound` / `isActuallyGroundBound`；`AttributesData.groundBoundImmune` `[AbnormalImmuneMeta(45)]`；`ba.groundbind` |
| `46` | `E_NUM` | — | 哨兵枚举总数 |

### 6.2 Torappu.AbnormalCombo 与 BuffData.StatusResistable 枚举

1. **`Torappu.AbnormalCombo`**（[dump.cs L1518905-L1518914](../assets/il2cpp/dump.cs#L1518905-L1518914)，`TypeDefIndex: 39317`，底层类型 `int`）：

| 数值 | 枚举成员名 | 中文名称 | 关联属性与实现 |
|---:|---|---|---|
| `0` | `SLEEPING` | 沉睡 | `Entity.isSleeping`；`AttributesData.sleepImmune` `[AbnormalComboImmuneMeta(0)]`；`sleep` Buff；`ba.sleep` |
| `1` | `SHELTERING` | 闭锁 | 组合展开为 `BLOCK_FREE(3) \| INVINCIBLE(5) \| FORCE_DISARMED(18)` |
| `2` | `ISOLATE` | 放逐 | `Entity.isIsolate`；`AttributesData.isolateImmune` `[AbnormalComboImmuneMeta(2)]` |
| `3` | `NIGHTMARE` | 噩梦 | `nightmare` Buff；`ba.nightmare`；附带 `AbnormalComboImmune.SLEEPING(0)` |
| `4` | `E_NUM` | — | 哨兵枚举总数 |

2. **`BuffData.StatusResistable`**（[dump.cs L167593-L167600](../assets/il2cpp/dump.cs#L167593-L167600)，`TypeDefIndex: 4227`，底层类型 `byte`）：
   - `NO = 0`（不可状态抵抗）
   - `YES = 1`（可状态抵抗）
   - `AUTOMATIC = 2`（自动根据 Buff 所含 `AbnormalFlag` 是否命中 `ABFLAGS_IS_AUTO_STATUS_RESISTABLE` 判定）

### 6.3 核心数据结构字段偏移

1. **`Attributes.AbnormalComboManager`**（[dump.cs L385212-L385220](../assets/il2cpp/dump.cs#L385212-L385220)）：
   - 静态 `0x0`：`long[] ABNORMAL_COMBO_TO_FLAG_MASK`
   - `0x10`：`short[] m_abnormalComboCounter`
   - `0x18`：`short[] m_abnormalComboImmuneCounter`
   - `0x20`：`long m_abnormalComboMask`
   - `0x28`：`long m_abnormalFlagMask`
2. **`Torappu.Battle.Attributes` 异常与抗性段**（完整布局见[属性系统](../combat/attributes.md)）：
   - `0x10` `m_abnormalFlagModifiers`、`0x20` `m_abnormalFlagsCounter`、`0x28` `m_abnormalImmuneCounter`、`0x30` `m_abnormalAntiCounter`、`0x38` `m_abnormalResistanceModifiers`、`0x40` `m_abnormalResistanceCache`、`0x48` `m_abnormalResistanceDirtyMask`、`0x50` `m_abnormalComboMgr`、`0x88` `onAbnormalFlagDirty`、`0x90` `onAbnormalComboDirty`。
3. **`Torappu.Battle.Buff` 异常与抗性段**（[dump.cs L390797-L390862](../assets/il2cpp/dump.cs#L390797-L390862)）：
   - 静态 `0x8`：`AbnormalFlag[] ABFLAGS_IS_AUTO_STATUS_RESISTABLE`
   - 静态 `0x10`：`AbnormalFlag[] ABFLAGS_ABLE_TO_BE_RESISTED`
   - `0x68`：`FP[] m_abnormalResistance`
   - `0x70`：`long m_abnormalResistanceMask`
   - `0x1F5`：`bool m_isStatusResistable`
   - `0x228`~`0x248`：`abnormalFlagMask`、`abnormalImmuneMask`、`abnormalAntiMask`、`abnormalComboMask`、`abnormalComboImmuneMask`
4. **`Torappu.AttributesData` 抗性与初始免疫字段**（[dump.cs L167157-L167205](../assets/il2cpp/dump.cs#L167157-L167205)）：
   - `0x268`：`ObscuredFloat oneMinusStatusResistance` `[Meta(26, 0.001, 1000)]`
   - `0x324`~`0x32F`：`12` 项初始免疫布尔字段（`stunImmune`、`silenceImmune`、`sleepImmune`、`frozenImmune`、`levitateImmune`、`disarmedCombatImmune`、`fearedImmune`、`palsyImmune`、`attractImmune`、`teleportImmune`、`groundBoundImmune`、`isolateImmune`，分别标注对应 `[AbnormalImmuneMeta(id)]` / `[AbnormalComboImmuneMeta(id)]`）。
5. **`Torappu.Battle.AbnormalImmuneShareManager`**（[dump.cs L405693-L405711](../assets/il2cpp/dump.cs#L405693-L405711)）：
   - `0x30` `List<FlagImmuneEntry> _flagEntries`、`0x38` `List<ComboImmuneEntry> _comboEntries`、`0x40` `List<BuffKeyImmuneEntry> _buffKeyEntries`、`0x48` `List<string> _targetEnemyIds`、`0x50` `string _registerBossEventName`、`0x58` `HashSet<string> m_targetIdSet`、`0x60` `HashSet<string> m_activatedStates`、`0x68` `List<ObjectPtr<Enemy>> m_targets`、`0x70` `HashSet<uint> m_registeredUids`、`0x78` `ObjectPtr<Entity> m_boss`、`0x88` `EventPool.EventCallbackDelegate m_onBossBuffStart`。
6. **专项控制器布局**：
   - `Unit.PalsyController`（[dump.cs L467220](../assets/il2cpp/dump.cs#L467220)）：`0x10 m_owner`、`0x18 m_maxStackCntHolder`、`0x20 m_limitedPalsyStackCnt`、`0x24 m_defaultPalsyStackCnt`。
   - `Enemy.FearController`（[dump.cs L461847](../assets/il2cpp/dump.cs#L461847)）：常量 `MAX_FEAR_MOVE_DISTANCE = 5`；`0x10 m_owner`、`0x18 m_fearBuffDict`、`0x20 m_fearCursor`、`0x28 m_fearRoute`。
   - `Enemy.AttractController`（[dump.cs L461900](../assets/il2cpp/dump.cs#L461900)）：`0x10 m_owner`、`0x18 m_attractBuffDict`、`0x20 m_attractCursor`、`0x28 m_attractRoute`。
   - `GroundBoundController`（[dump.cs L464894](../assets/il2cpp/dump.cs#L464894)）：静态 `0x0 float HEIGHT_OFFSET`；`0x10 m_owner`、`0x18 m_isActive`、`0x19 m_subscribed`。

### 6.4 客户端静态常量与配置样本

1. **`Torappu.SharedConsts` 与 `Torappu.Battle.Consts`**（[dump.cs L1519448-L1519478](../assets/il2cpp/dump.cs#L1519448-L1519478)、[L376704-L376707](../assets/il2cpp/dump.cs#L376704-L376707)）：
   - `ABNORMAL_FLAGS_NUM = 46`、`ABNORMAL_COMBO_NUM = 4`
   - `MIN_ONE_MINUS_STATUS_RESISTANCE = 0.001`、`MAX_ONE_MINUS_STATUS_RESISTANCE = 1000`
   - `PALSY_BUFF_KEY = "palsy[stack]"`
   - `LEVITATE_TIME_REDUCE_MASS_LEVEL = 3`、`LEVITATE_TIME_REDUCE_RATIO = 2`
   - `GROUND_BOUND_TIME_REDUCE_MASS_LEVEL = 3`、`GROUND_BOUND_TIME_REDUCE_RATIO = 2`
2. **[battle_misc_table.json](../assets/client_data/battle_misc_table.json#L10243-L10247)** `miscConfig`：
   - `"palsyLimitedStackCnt": 2`
   - `"palsyOverflowEffect": "common_061_palsy_overflow_numb_01"`
   - `"defaultDozeAnimPlaybackSpeed": 0.65`
   - `"defaultDozeAnim": "Idle"`
3. **[buff_table.json](../assets/client_data/buff_table.json)** 核心异常与抵抗 Buff 样本：
   - `status_resistance[inf]` / `[limit]`：`AttributeType = 26`，`FormulaItem = 3 (FINAL_SCALER)`，`OverrideKey = "status_resistance[bonus]"`
   - `status_resistance_reduction[inf]` / `[limit]`：`AttributeType = 26`，`FormulaItem = 3 (FINAL_SCALER)`，`OverrideKey = "status_resistance[reduction]"`
   - `stun`（`flags=[0]`，`sr=2`）、`silence`（`flags=[12]`，`sr=2`）、`palsy[stack]`（`flags=[39]`，`sr=2`，`maxStackCnt=3`，`bb={"palsy_resistance_timer.interval": 10.0}`）、`palsying`（`flags=[40]`，`bb={"duration": 0.5}`）、`nightmare`（`combos=[3]`，`cimm=[0]`，`ot=2`，`bb={"duration": 6.0, "nightmare_wake_hp_ratio": 0.4}`）、`sleep`（`combos=[0]`，`sr=2`）、`doze` / `doze[inf]`（`flags=[43]`，`sr=1`）、`fear`（`flags=[33]`，`sr=1`）、`e2c_cold` / `c2e_cold`（`flags=[23]`，`sr=1`）、`c2e_freeze[double_cold]`（`flags=[16]`，`sr=1`）、`c2e_freeze`（`AttributeType=3, Value=-15.0`）、`resistable_abnormal_flag_anti`（`anti=[0, 23, 16]`）、`status_resistable_anti`（`flags=[30]`）。
4. **[gamedata_const.json](../assets/client_data/gamedata_const.json#L2212-L2547)** `TermDescriptionDict` 异常词条摘录：
   - `ba.buffres`（抵抗）：「晕眩、寒冷、冻结、恐惧、诱导等异常状态的持续时间减半；麻痹等状态每5秒流失1层（同名效果不叠加）」；
   - 其余词条键涵盖 `ba.stun`、`ba.cold`、`ba.frozen`、`ba.sleep`、`ba.levitate`、`ba.tremble`、`ba.fear`、`ba.palsy`、`ba.attract`、`ba.groundbind`、`ba.nightmare`、`ba.root`、`ba.invisible`、`ba.camou`。

---

## 7. 参考源码索引

索引基线为 Client `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)（`L385212`–`L385400`、`L390074`–`L391931`、`L405737`–`L467268` 等；第 5 节已完整列出 `20` 个 `IAttributesModifier` 的 `100` 个掩码获取方法 RVA）。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1 | `Attributes.AbnormalComboManager::.cctor` (`0x67F270`)<br>`Attributes.AbnormalComboManager::Reset` (`0x67F0A0`)<br>`Attributes.AbnormalComboManager::PushMask` (`0x67EF40`)<br>`Attributes.AbnormalComboManager::PopMask` (`0x67EDE0`)<br>`Attributes.AbnormalComboManager::GetAbnormalFlag` (`0x67ECF0`)<br>`Attributes.AbnormalComboManager::GetAbnormalFlagWithImmuneComboFlag` (`0x67EBE0`)<br>`Attributes.AbnormalComboManager::GetComboFlag` (`0x67ED50`)<br>`Attributes.AbnormalComboManager::CheckAbnormalComboImmune` (`0x67EB70`)<br>`Attributes.AbnormalComboManager::_UpdateAbnormalCombo` (`0x67F1D0`)<br>`Attributes.AbnormalComboManager::_GenerateAbnormalFlagMaskFromComboMask` (`0x67F110`) | 组合异常状态位掩码展开表、临时组合免疫压栈/弹出查询与引用计数维护 |
| §1 | `Torappu.Battle.Attributes::GetAbnormalFlag` (`0x6836D0`)<br>`Torappu.Battle.Attributes::GetAbnormalImmune` (`0x6837C0`)<br>`Torappu.Battle.Attributes::GetAbnormalCombo` (`0x683210`)<br>`Torappu.Battle.Attributes::GetAbnormalComboStrict` (`0x6831F0`)<br>`Torappu.Battle.Attributes::GetAbnormalAnti` (`0x683180`)<br>`Torappu.Battle.Attributes::GetAbnormalFlagWithImmune` (`0x6834B0`)<br>`Torappu.Battle.Attributes::GetAbnormalFlagWithImmuneFlag` (`0x683440`)<br>`Torappu.Battle.Attributes::GetAbnormalFlagWithImmuneCombo` (`0x683280`)<br>`Torappu.Battle.Attributes::CheckAbnormalImmune` (`0x682D30`)<br>`Torappu.Battle.Attributes::CheckAbnormalComboImmune` (`0x682CC0`)<br>`Torappu.Battle.Attributes::_MarkAbnormalFlagDirty` (`0x6859B0`)<br>`Torappu.Battle.Attributes::_MarkAbnormalComboDirty` (`0x685980`)<br>`Torappu.Battle.Attributes::_CalculateAbnormalDirtyByModifier` (`0x6850D0`) | 免疫与组合展开优先级查询、`SLEEPING` 回退 `NIGHTMARE`、沙盒免疫查询与脏标记 |
| §1 | `Buff.BuffContainer::_CheckThroughBuffAbnormalAnti` (`0x6F1A50`)<br>`Buff.BuffContainer::_CheckThroughBuffStatusResistableAnti` (`0x6F1C30`)<br>`Buff.BuffContainer::_FilterBuffAbnormalAnti` (`0x6F26D0`)<br>`Torappu.Battle.Buff::CheckAbnormalFlagAnti` (`0x6C0180`)<br>`Torappu.Battle.Buff::_CalcAbnormalMask` (`0x6CA9A0`)<br>`Torappu.Battle.Buff::_CalcAbnormalCombo` (`0x6CA780`)<br>`Entity::get_isIsolate` (`0x749810`) | 异常反制准入拦截/实时驱散、`ANTI_STATUS_RESISTABLE` 拦截与放逐状态查询 |
| §2 | `Torappu.Battle.Attributes::AddAbnormalResistanceModifier` (`0x682880`)<br>`Torappu.Battle.Attributes::RemoveAbnormalResistanceModifier` (`0x684660`)<br>`Torappu.Battle.Attributes::MarkAbnormalResistanceDirty` (`0x683ED0`)<br>`Torappu.Battle.Attributes::GetAbnormalResistance` (`0x683830`)<br>`Torappu.Battle.Buff::.cctor` (`0x6CF0F0`)<br>`Torappu.Battle.Buff::_InitIsStatusResistable` (`0x6CC0B0`)<br>`Torappu.Battle.Buff::_AutoCalcIsStatusResistable` (`0x6CA5E0`)<br>`Torappu.Battle.Buff::get_isStatusResistable` (`0x6D0000`)<br>`Torappu.Battle.Buff::get_abnormalResistanceMask` (`0x6CF820`)<br>`Torappu.Battle.Buff::GetAbnormalResistance` (`0x6C13C0`)<br>`Torappu.Battle.Buff::TryUpdateAbnormalResistance` (`0x6C9790`)<br>`Torappu.Battle.Buff::_GetAbnormalResistanceForThisBuff` (`0x6CBA70`)<br>`Torappu.Battle.Buff::_PreprocessDeltaTime` (`0x6CD970`)<br>`Torappu.Battle.Buff::_ModifyLifeTimeFinally` (`0x6CD650`) | 自动抵抗 4 项白名单、逐异常抗性求和/取最大值、每帧乘算加速与重量 `> 3` 时长减半 |
| §2 | `Buff.BuffContainer::_CheckThroughLevitateBuffCondition` (`0x6F1E80`)<br>`Buff.BuffContainer::_CheckThroughGroundBoundBuffCondition` (`0x6F1CF0`)<br>`Nodes.UpdateAbnormalResistanceModifier::Execute` (`0x1104A90`)<br>`Nodes.UpdatePalsyDecayInterval::Execute` (`0x1268BE0`) | 浮空/缚地准入前置条件检查、动态更新抗性修饰与麻痹衰减周期缩放 |
| §3 | `Character.States.BasicState::ShouldSwitchToAbnormalState` (`0xADFC30`)<br>`Character::EnsureSkillOnInAbnormalState` (`0xAB9A40`)<br>`Character::OnSkillStart` (`0xABF660`)<br>`Buff.BuffContainer::RemoveAllStatusResistableBuffs` (`0x6ED650`)<br>`Buff.BuffContainer::RemoveAllBuffsWithCertainAbnormalFlag` (`0x6ED3B0`)<br>`Buff.BuffContainer::RemoveAllBuffsWithCertainAbnormalCombo` (`0x6ED120`)<br>`Buff.BuffContainer::ContainsStatusResistableBuff` (`0x6D8130`)<br>`Buff.BuffContainer::ContainsResistableAbnormalFlagsBuff` (`0x6D7EA0`)<br>`Buff.BuffContainer::ContainsIrresistibleAbnormalFlagsBuff` (`0x6D7C00`) | `DOZE(13) > STUN(5) > FROZEN(9)` 抢占、异常强启自解与按标志/可抵抗性检索移除 |
| §3 | `AbnormalAccumulateImmuneAbility::OnTick` (`0x1002020`)<br>`AbnormalAccumulateImmuneAbility::_TickState` (`0x1006830`)<br>`AbnormalAccumulateImmuneAbility::_StartImmuneWindow` (`0x1006270`)<br>`AbnormalAccumulateImmuneAbility::_StopImmuneWindow` (`0x1006760`)<br>`AbnormalAccumulateImmuneAbility::_RefreshImmuneModifier` (`0x1005290`) | 连续受控超时累积免疫三态机（`Idle → Accumulating → Immune`） |
| §3 | `Entity::get_canUseAbility` (`0x745F20`)<br>`Entity::get_canUseAtkOrCbt` (`0x746060`)<br>`Entity::get_isDisarmed` (`0x749050`)<br>`Entity::get_canMove` (`0x745B30`)<br>`Entity::get_isBlockFree` (`0x748D80`)<br>`Entity::get_isCamouflage` (`0x748E70`)<br>`Entity::get_inAbnormalStateButNotDoze` (`0x7487C0`)<br>`Torappu.Battle.Buff::_UpdateIsEnabledIfNotFinished` (`0x6CEC30`)<br>`LassoProjectile::_ValidForLassoProjectile` (`0x94F040`)<br>`Nodes.CheckAndBlockBuffByAbnormalFlags::Execute` (`0x1156010`) | 实体异常聚合真值表、5 项异常暂停 Buff、`OUT_OF_GROUND(28)` 语义与标志拦截 |
| §4 | `Unit.PalsyController::AddPalsyLimit` (`0xB3B860`)<br>`Unit.PalsyController::OnPalsyStackAdd` (`0xB3BA60`)<br>`Unit.PalsyController::TryOverflowPalsy` (`0xB3BE30`)<br>`Unit.PalsyController::_TryOverflow` (`0xB3BF30`)<br>`Unit.PalsyController::_UpdateMaxStackCntChanges` (`0xB3C0D0`)<br>`Unit::SwitchSide` (`0xB49A90`)<br>`Entity::SwitchSide` (`0x741C50`)<br>`Enemy::CanDoAbilitySpellOn` (`0xAE5330`)<br>`Entity::OnAbilityFinish` (`0x739C00`)<br>`Enemy::OnTriggerPalsy` (`0xAECD20`)<br>`Enemy.States.PalsyState::OnEnter` (`0xB12B60`)<br>`Unit::TriggerNightmareWake` (`0xB49E20`)<br>`Unit::ConsumeNightmareWake` (`0xB42000`)<br>`Nodes.AssignValueToBB::Execute` (`0x10E9360`) | 麻痹上限限流/溢出、阵营转换立即触发 `_TryOverflow`、掩码 `3`（`ATTACK`/`COMBAT`）与 `ignorePalsyInterrupt` 豁免、`PALSY(4)` 不触发 `OnAbilityInterrupted`、切震颤态与噩梦惊醒 |
| §4 | `Enemy.FearController::UpdateFearCursor` (`0xB0C030`)<br>`Enemy.AttractController::UpdateAttractCursor` (`0xB01A90`)<br>`Entity::_OnAbnormalFlagDirty` (`0x743630`)<br>`Entity::_UpdateAbnormalPresentSeq` (`0x744160`)<br>`GroundBoundController::GetBaseHeight` (`0xB23ED0`)<br>`GroundBoundController::GetGroundedHeight` (`0xB23F70`)<br>`GroundBoundController::_OnAbnormalFlagDirty` (`0xB24790`)<br>`GroundBoundController::_OnEnter` (`0xB24B10`)<br>`GroundBoundController::_OnExit` (`0xB24C60`)<br>`AbnormalImmuneShareManager::_RegisterBoss` (`0x79AE60`)<br>`AbnormalImmuneShareManager::_OnBossBuffStart` (`0x79A7F0`)<br>`AbnormalImmuneShareManager::_ActivateState` (`0x79A5D0`)<br>`AbnormalImmuneShareManager::_OnUnitBorn` (`0x79AB30`) | 恐惧/诱导寻路游标、缚地与浮空 `0 → 1` 上升沿序号锁、缚地控制器落地高度与 Boss—杂兵异常免疫共享广播 |
