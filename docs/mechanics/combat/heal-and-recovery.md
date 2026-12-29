# 治疗与生命回复

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [属性系统与面板四乘区](./attributes.md) · [伤害计算与防护管线](./damage.md) · [Buff 系统](../status/buff-system.md) · [帧循环](../engine/frame-loop.md)

《明日方舟》战斗内生命值恢复存在两条互相独立的底层通道：**常规治疗（`DamageType.HEAL` → `Entity.ApplyModifier`）** 与 **生命回复/缓回（`HP_RECOVERY_PER_SEC` / `HP_RECOVERY_PER_SEC_BY_MAX_HP_RATIO` → `Entity._UpdateHpRecovery`）**。二者在禁疗门控、事件钩子、过量转屏障及统计口径上存在本质差异。

---

## 1. 常规治疗通道（`DamageType.HEAL`）

### 1.1 基础治疗量计算：`BattleFormula.CalculateHeal`

常规主动/被动治疗在创建 `Modifier` 前通过 `BattleFormula.CalculateHeal` 计算初始治疗量：

```csharp
AttackInfo info = new AttackInfo(source.atk, DamageType.HEAL, healScale, FP.Zero);
return BattleFormula.CalculateDamageNoEvent(target, null, info); // 最终直接返回 Max(0, source.atk * healScale)
```

- **计算前事件边界**：`CalculateHeal` 构造 `DamageType.HEAL (4)` 后直接调用 `CalculateDamageNoEvent(target, null, info)`，**不触发** `OnCalculateDamage` 与 `OnBeingCalculateDamage`（以及防御/法抗/穿透/5% 保底等扣减逻辑）。
- **治疗加成与受疗提升时点**：所有治疗量增减（如治疗加成、受疗提升、治疗数值修改）均发生在后续 `Entity.ApplyModifier` 的事件钩子阶段（修改 `modifier.value`）。

### 1.2 `ApplyModifier` 治疗事件链与禁疗门控

治疗 `Modifier`（`targetType = TargetType.HP (0)`、`deltaType = DeltaType.ADD (1)`、`damageType = DamageType.HEAL (4)`）进入 `Entity.ApplyModifier` 后按以下时序流转（除非携带 `SKIP_MODIFIER_EVENT = 128`）：

1. **应用前与输出钩子**：
   - 目标侧执行 `_OnBeforeApplyingModifier(ref modifier)`；
   - 来源侧执行 `OnOutputModifier(ref modifier)`（来源端治疗增益 Buff 可在此阶段放大 `modifier.value`）。
2. **`_OnApplyingModifier` 通用派发**：
   - 依次派发 `BuffContainer.OnApplyingModifier`、`Entity.Event(9)` 与全局 `BattleEvent(13)`。
3. **`Entity.OnTakeHeal` 门控与事件**：
   - **禁疗判定**：若 `!force` 且目标包含 `AbnormalFlag(7)`（`HEAL_FREE`，禁疗标志），调用 `Modifier.Cancel(ref modifier, CancelReason.NONE = 0)` 取消本次治疗（`deltaType` 置为 `CANCELLED(0)`）。由于取消原因为 `NONE (0)`，除 `force == true` 可穿透禁疗外，携带 `ignoreCancelReasonMask` 第 `0` 位的 `Modifier` 亦可绕过禁疗取消；
   - **取消后不早退**：禁疗取消后**不会提前返回**，依然继续装箱并派发 `Entity.Event.ON_TAKE_HEAL (13)`（各受疗提升/受疗响应 Buff 在此监听并修正或响应治疗；若监听节点未主动校验 `!modifier.isCancelled`，在禁疗状态下仍会响应被取消的 `Modifier`）。
4. **最终写入阶段：`Entity.DoApplyModifier`（`TargetType.HP` 分支）**：
   - 仅当 `modifier` 未被取消时继续执行，记录初始 `oldHp = hp`、`oldEs = es`，取 `delta = modifier.finalDelta`（`delta >= 0`）；
   - **过量治疗转屏障 `m_es`**：若携带 `SharedFlag 10`（`HEAL_CAN_GENERAL_SHIELD_FLAG = 1024`），当 `hp + delta > maxHp` 时，将溢出量写入屏障：`es = es + (hp + delta - maxHp)`（通过 `SetEsInternal` 钳制至 `[0, maxEs]`，其中 `Character.get_maxEs = maxHp * Max(m_maxEsRatio, FP.Min)`，由 `Nodes.SetCharacterMaxEs` 设定）；
   - **生命值写入（含先偿还负血量 `minusHp`）**：调用 `set_hp(hp + delta)` → `SetHpInternal`（详见 §1.3）；
   - **实际变化量回填**：`modifier.realDelta = (newHp - oldHp) + (newEs - oldEs)`。
5. **完成回调与日志记账**：
   - 触发目标侧 `OnAppliedModifier` 与来源侧 `OnAfterOutputHeal`；
   - `BattleLogger.LogModifier` 统计未被取消的 `TargetType.HP` 治疗：单干员高级统计 `CharAdvancedStats` 取 `modifier.finalDelta`（含溢出过量部分），全局总治疗 `BattleStats +184 / +188` 取 `modifier.realDelta`（扣除溢出的实际 HP + ES 净增量）；
   - 暴击判定 `Modifier.get_isCritical` 同样遵循 `modifier.value >= modifier.originValue * FP(1.5f)`。

### 1.3 治疗偿还负血量 `minusHp`（`Entity.SetHpInternal`）

当目标处于常规模式（`maxMinusHp == 0`）时，治疗直接令 `m_hp = Clamp(targetHp, minHp, maxHp)`，若 `hpRatio == 1` 触发 `OnOwnerHpFull`。

当目标处于**负血量欠债模式（`maxMinusHp > 0`）**且收到治疗（`targetHp > m_hp`）时，`Entity.SetHpInternal` 强制按以下顺序结算：

1. 治疗量**优先偿还 `minusHp`**：
   $$\text{minusHp}_{\text{new}} = \max(0,\ \text{minusHp} - \text{heal})$$
2. 仅当 `minusHp` 偿还至 `0` 后，剩余治疗量才用于回复 `m_hp`。

---

## 2. 生命回复通道（缓回）

战斗内的持续生命回复（通常称为“缓回”）不由 `ApplyModifier` 驱动，而是由实体的两个属性槽与周期计时器共同控制：

- **`AttributeType.HP_RECOVERY_PER_SEC (13)`**：对应 `AttributesData.hpRecoveryPerSec`，`[Meta(13, 0)]`，默认范围 `[0, +∞)`（每秒固定生命回复）。
- **`AttributeType.HP_RECOVERY_PER_SEC_BY_MAX_HP_RATIO (19)`**：对应 `AttributesData.hpRecoveryPerSecByMaxHpRatio`，`[Meta(19, 0, 1)]`，默认范围 `[0, 1]`（按最大生命值比例每秒回血）。

### 2.1 `Entity._UpdateHpRecovery` 执行机制

每个逻辑帧由 `Entity` 驱动 `_UpdateHpRecovery(FP deltaTime)`（计时器机制详见 [帧循环](../engine/frame-loop.md)）：

1. 合并每秒总回复速率：
   $$\text{rate} = \text{HP\_RECOVERY\_PER\_SEC} + \text{maxHp} \times \text{HP\_RECOVERY\_PER\_SEC\_BY\_MAX\_HP\_RATIO}$$
2. 以 $\text{period} = 1 / \text{rate}$ 驱动 `PeriodicTimer`（`m_hpRecoveryTimer`）。当 `MAX_HP (0)` 等属性变更触发 `Entity.OnAttributeDirty` 时，同步刷新 `_UpdateHpRecovery(0)` 与 `m_hpRecoveryTimer`。
3. 每次计时器到期时，**直接调用 `set_hp(hp + 1)`**（每次固定 `+1` 点生命值）。

### 2.2 绕过 `ApplyModifier` 带来的边界行为

由于 `_UpdateHpRecovery` 直接调用 `set_hp(hp + 1)` 而不构造 `Modifier`，缓回通道具备以下独立特征：

- **无视禁疗**：完全绕过 `Entity.OnTakeHeal` 的 `AbnormalFlag(7)`（`HEAL_FREE`）检查，**不受禁疗影响**；
- **不触发治疗事件与加成**：不触发 `OnOutputModifier`、`OnApplyingModifier`、`Entity.Event(13)`、`OnAppliedModifier` 及 `OnAfterOutputHeal`，不受治疗加成/受疗提升类 Buff 影响；
- **不转屏障与不记统计**：不携带 `HEAL_CAN_GENERAL_SHIELD_FLAG (1024)`，满血时无法转化为 `m_es` 屏障；也不经过 `BattleLogger.LogModifier`，不计入治疗统计与暴击浮字；
- **仍需偿还 `minusHp`**：因为 `set_hp(hp + 1)` 最终仍进入 `Entity.SetHpInternal`，在 `maxMinusHp > 0` 的负血量欠债模式下，缓回的每 `1` 点生命回复同样会优先抵扣 `minusHp`。

---

## 3. 双通道对比与数值算例

### 3.1 常规治疗 vs 生命回复（缓回）对比

| 维度 | 常规治疗（`DamageType.HEAL`） | 生命回复 / 缓回（`_UpdateHpRecovery`） |
|---|---|---|
| **数值来源** | `CalculateHeal`（`source.atk * healScale`）或动作节点直接构造 `Modifier` | `HP_RECOVERY_PER_SEC (13)` + `maxHp * HP_RECOVERY_PER_SEC_BY_MAX_HP_RATIO (19)` |
| **执行入口** | `Entity.ApplyModifier` → `DoApplyModifier` → `SetHpInternal` | `Entity._UpdateHpRecovery` → `set_hp(hp + 1)` → `SetHpInternal` |
| **禁疗（`AbnormalFlag(7)`）** | 生效（`!force` 时调用 `Modifier.Cancel(NONE)`） | **免疫**（完全绕过 `ApplyModifier`） |
| **治疗/受疗事件钩子** | 触发 `OnOutputModifier` / `OnApplyingModifier` / `Entity.Event(13)` / `OnAfterOutputHeal` | **不触发** |
| **过量治疗转屏障 `m_es`** | 携带 `HEAL_CAN_GENERAL_SHIELD_FLAG (1024)` 时溢出量转入 `m_es` | **不转屏障** |
| **偿还负血量 `minusHp`** | 先偿还 `minusHp`，归零后再回复 `m_hp` | 先偿还 `minusHp`，归零后再回复 `m_hp`（均走 `SetHpInternal`） |
| **战斗日志与暴击浮字** | 计入 `BattleLogger.LogModifier`；满足 `>= 1.5x originValue` 判为暴击 | 不计入 `BattleLogger.LogModifier`；不跳治疗浮字 |

### 3.2 算例 1：常规治疗过量转屏障、禁疗与 `minusHp` 偿还

设某干员 `maxHp = 2000`、`maxEsRatio = 0.5`（即 `maxEs = 1000`），当前 `m_hp = 1700`、`m_es = 100`，医疗干员向其施加基础治疗量 `800` 的治疗（`finalDelta = +800`）：

1. **常规状态 + 携带 `HEAL_CAN_GENERAL_SHIELD_FLAG (1024)`**：
   - `hp + delta = 1700 + 800 = 2500 > 2000`；
   - `m_hp` 回复至上限 `2000`（`+300`），溢出量 `2500 - 2000 = 500` 转入 `m_es`，`m_es = Min(1000, 100 + 500) = 600`（`+500`）；
   - `realDelta = (2000 - 1700) + (600 - 100) = 800`（若 `m_es` 原为 `800`，则 `m_es` 被钳制至 `1000`，`realDelta = 300 + 200 = 500`，而 `CharAdvancedStats` 仍按 `finalDelta = 800` 记账）。
2. **目标处于禁疗（`AbnormalFlag(7)`）且 `force = false`**：
   - 在 `OnTakeHeal` 中被 `Modifier.Cancel(NONE)` 取消，`m_hp` 与 `m_es` 均无变化。
3. **目标处于负血量欠债状态（`maxMinusHp = 1000`、`m_hp = 1`、`minusHp = 500`）**：
   - 收到 `800` 点治疗（无禁疗）：`SetHpInternal` 先从 `800` 中扣除 `500` 将 `minusHp` 清零（`500 - 800 → 0`），剩余 `300` 回复生命值，`m_hp = 1 + 300 = 301`。

### 3.3 算例 2：生命回复（缓回）周期与禁疗免疫

设某重装干员 `maxHp = 2500`，拥有 `HP_RECOVERY_PER_SEC = 20` 与 `HP_RECOVERY_PER_SEC_BY_MAX_HP_RATIO = 0.02`（即每秒回复最大生命的 $2\%$），此时同时被施加禁疗（`AbnormalFlag(7)`）：

1. 每秒总回复速率为 $20 + 2500 \times 0.02 = 70\text{ HP/s}$；
2. `_UpdateHpRecovery` 计时器周期为 $1 / 70 \approx 0.01429\text{ s}$，每到 1 个周期调用一次 `set_hp(hp + 1)`；
3. 由于缓回不经过 `ApplyModifier`，禁疗状态不会拦截该恢复，干员每秒仍稳定恢复 `70` 点生命值；若此时处于满血状态，额外的 `+1` 被 `Clamp` 截断，不会转化为屏障 `m_es`。

---

## 4. 参考源码索引

索引基线为 Client `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（2.8.01 RVA） | 机制要点 |
|---|---|---|
| §1.1 | `BattleFormula::CalculateHeal` (`0x6BA700`)<br>`BattleFormula::CalculateDamageNoEvent` (`0x6B9B30`) | 构造 `DamageType.HEAL` 并调无事件计算，返回 `Max(0, atk * healScale)`<br>直接透传 `finalAtk`，不触发攻防计算事件 |
| §1.2 | `Entity::ApplyModifier` (`0x733590`)<br>`Entity::_OnBeforeApplyingModifier` (`0x743DB0`)<br>`Entity::OnOutputModifier` (`0x73CFC0`)<br>`Entity::_OnApplyingModifier` (`0x7437F0`)<br>`Entity::OnTakeHeal` (`0x73E150`)<br>`Entity::DoApplyModifier` (`0x7353D0`)<br>`Entity::OnAppliedModifier` (`0x73A120`)<br>`Entity::OnAfterOutputHeal` (`0x73A070`) | 治疗 `Modifier` 完整分派入口<br>目标应用前钩子<br>来源端治疗修饰输出钩子<br>通用应用派发并按类型路由至 `OnTakeHeal`<br>检 `AbnormalFlag(7)` 禁疗取消（`CancelReason.NONE`）后**不早退**，仍派发 `ON_TAKE_HEAL(13)`<br>`HP` 分支：处理 `HEAL_CAN_GENERAL_SHIELD_FLAG (1024)` 转屏障与回填 `realDelta`<br>目标应用完成钩子<br>来源端治疗输出后钩子 |
| §1.2 | `Entity::SetEsInternal` (`0x740620`)<br>`Character::get_maxEs` (`0xACC610`)<br>`Nodes.SetCharacterMaxEs::Execute` (`0x11657E0`)<br>`BattleLogger::LogModifier` (`0x751AA0`)<br>`Modifier::get_isCritical` (`0x954F80`) | 钳制屏障 `m_es` 至 `[0, maxEs]`<br>计算屏障上限 `maxHp * Max(m_maxEsRatio, FP.Min)`<br>设置实体 `m_maxEsRatio`<br>`CharAdvancedStats` 取 `finalDelta`，全局总治疗取 `realDelta`<br>判定 `value >= originValue * 1.5f` |
| §1.3 | `Entity::SetHpInternal` (`0x740C40`) | 生命值写入、`OnOwnerHpFull` 与 `minusHp > 0` 时治疗优先偿还负血量 |
| §2.1 | `Entity::_UpdateHpRecovery` (`0x7445D0`)<br>`Entity::OnAttributeDirty` (`0x73A980`) | 按 `1 / (HP_RECOVERY_PER_SEC + maxHp * ratio)` 周期直接 `set_hp(hp + 1)`<br>`MAX_HP` 变更时刷新 `_UpdateHpRecovery(0)` 与 `m_hpRecoveryTimer` |
