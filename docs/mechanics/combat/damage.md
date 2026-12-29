# 伤害计算与防护管线

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [属性系统与面板四乘区](./attributes.md) · [治疗与生命回复](./heal-and-recovery.md) · [元素损伤与爆发机制](./elemental-damage.md) · [Buff 系统](../status/buff-system.md) · [实体与状态机](../unit/entity-and-states.md)

伤害结算管线负责将攻击方与目标方的面板属性（见 [属性系统与面板四乘区](./attributes.md)）合成为 `Modifier`，并按固定顺序经过命中校验、无敌门控、闪避、增减伤（脆弱/庇护）、固定减免、护盾（`BlockDamage`）、屏障（`m_es`）、锁血/负血量（`minusHp`）与假死判定，最终完成生命值扣减与战斗统计记账。

---

## 1. 端到端伤害结算宏观管线

![伤害、治疗与元素损伤结算总览](../diagrams/core-03-damage-overview.svg)

伤害与数值变更的上下游数据流如下：

- **上游输入**：
  - [属性系统](./attributes.md)提供 `ATK`、`DEF`、`MAGIC_RESISTANCE`、`DEF_PENETRATE`、`DEF_PENETRATE_FIXED`、`MAGIC_RESIST_PENETRATE`、`MAGIC_RESIST_PENETRATE_FIXED`、`EP_DAMAGE_RESISTANCE`、`DAMAGE_HITRATE_PHYSICAL`、`DAMAGE_HITRATE_MAGICAL` 及异常标志（`AbnormalFlag(1/5/7/29)`、`isUndeadable` 等）；
  - `Action.Nodes`、`Ability`、`Projectile`、`Buff` 构建 `BattleFormula.AttackInfo` 与 `Modifier`，通过 `Entity.ApplyModifier` 驱动完整事件链。
- **下游输出**：
  - 变更目标 `Entity` 的 `m_hp`、`m_es`、`m_epArray`、`m_sp`、`minusHp`，回填 `Modifier.realDelta` 与 `extraData`；
  - 触发目标侧、来源侧与全局 `BattleEvent` / `Entity.Event` / `BuffContainer` 回调；
  - 写入 `Torappu.Battle.BattleLogger`（`LogModifier` / `LogEpModifier` / `LogEpBreakModifier`）。

---

## 2. 伤害计算与穿透公式

### 2.1 最终攻击力与计算事件钩子

1. **最终攻击力 `AttackInfo.GetFinalAtk`**：
   ```csharp
   FP add = MathUtil.GT(atkScale, FP.Zero) ? atkAddition : FP.Zero;
   FP finalAtk = TSMath.Max(FP.Zero, atk * atkScale + add);
   ```
   当 `atkScale <= 0` 时，`atkAddition` 会被**直接舍弃（视为 `0`）**，不会单独产生伤害。
2. **伤害计算事件链（`BattleFormula.CalculateDamage`）**：
   - **有源/通用重载（`0x6B9EA0`）**：按入参 `triggerSourceEvent` / `triggerTargetEvent` 依次执行：
     - 若 `triggerSourceEvent && source != null`：`source.OnCalculateDamage(target, ref atkInfo)`；
     - 若 `triggerTargetEvent && target != null`：`target.OnBeingCalculateDamage(ref atkInfo)`；
     - 调用 `CalculateDamageNoEvent(target, source, atkInfo)`；
     - 若 `triggerSourceEvent && source != null`：`source.OnAfterCalculateDamage(target, ref atkInfo)`。
   - **无源 5 参重载（`CalculateDamage(FP atk, Entity target, DamageType damageType, FP atkScale, FP atkAddition)`，`0x6BA0C0`）**：以 `source = null`、`triggerTargetEvent = true`、`triggerSourceEvent = false` 内联进入伤害结算；若 `target != null` 则触发 `target.OnBeingCalculateDamage(ref atkInfo)`，随后调用 `CalculateDamageNoEvent(target, null, atkInfo)`（无来源事件，比例与固定穿透均为 `0`）。
3. **穿透读取（`CalculateDamageNoEvent`）**：
   若 `source != null`，按 `damageType` 调用 `CalculatePenetrateRatio` 与 `CalculatePenetrateFixed` 读取来源实体穿透属性：
   - `DamageType.PHYSICAL (1)`：`defPenetrateRatio`（`DEF_PENETRATE`）、`defPenetrateFixed`（`DEF_PENETRATE_FIXED`）；
   - `DamageType.MAGICAL (2)`：`magicResistPenetrate`（`MAGIC_RESIST_PENETRATE`）、`magicResistPenetrateFixed`（`MAGIC_RESIST_PENETRATE_FIXED`）；
   - 其余类型（含 `PURE` / `HEAL` / `ELEMENT`）：比例穿透与固定穿透均为 `0`。

> **无源 5 参重载边界**：无源 5 参重载 `BattleFormula.CalculateDamage(FP atk, Entity target, DamageType damageType, FP atkScale, FP atkAddition)`（`0x6BA0C0`）的原生 C# 路径在构造 `AttackInfo` 时，向 `atkInfo.atkAddition (+0x20)` 固定写入静态常量 `FP.Zero`（忽略第 5 参数 `atkAddition`）；仅在安装 XLua 热更槽 `__Hotfix1_CalculateDamage` 时才会将全部 5 个参数（含 `atkAddition`）传入热更桩。

### 2.2 四种攻击伤害核心公式与 5% 保底

在 `BattleFormula.CalculateDamageInternal` 中，设 `finalAtk = atkInfo.GetFinalAtk()`，全部运算均在 Q32.32 定点数 `FP` 上完成（`BattleFormula.MIN_ATK_FACTOR = FP(0.05f)`，即 IEEE-754 `0.05000000074505806f`；百分数缩放使用 `* FP(0.01f)`，即 `0.009999999776482582f` 乘法截断，而非 `/ 100`）：

| `DamageType` | 精确代码公式 | 5% 保底 | 穿透支持 |
|---|---|---|---|
| `PHYSICAL (1)`（物理伤害） | `effDef = Max(0, target.def - penetrateFixed) * (1 - penetrateRatio)`<br>`dmg = Max(finalAtk * FP(0.05f), finalAtk - effDef)` | **有** | **先固定后比例** |
| `MAGICAL (2)`（法术伤害） | `effMR = Max(0, target.magicResistance - penetrateFixed) * (1 - penetrateRatio)`<br>`dmg = Max(finalAtk * FP(0.05f), (finalAtk * Max(0, 100 - effMR)) * FP(0.01f))` | **有** | **先固定后比例** |
| `PURE (3)`（真实伤害） | `dmg = finalAtk` | **无** | 无 |
| `ELEMENT (5)`（元素/本源伤害） | `effEpDmgRes = Max(0, target.epDamageResistance)`<br>`dmg = Max(finalAtk * FP(0.05f), (finalAtk * Max(0, 100 - effEpDmgRes)) * FP(0.01f))` | **有** | **无穿透** |

- 物理防御与法术抗性均严格遵循 **先扣固定穿透 → `Max(0, ...)` 下限截断 → 再乘 `(1 - 比例穿透)`**；固定穿透无法将有效防御/法抗降为负数，比例穿透作用于固定穿透之后的剩余抗性。
- 治疗类型 `DamageType.HEAL (4)` 在 `CalculateDamageInternal` 中同样直接返回 `finalAtk`，完整治疗结算见 [治疗与生命回复](./heal-and-recovery.md)。
- **辅助伤害节点**：`Nodes.WeakDamage` 比较目标物理/法术预期伤害后将结果类型写入 `context + 208`（`1 = 物理` / `2 = 法术`）；`Nodes.CheckAbilityDamageDeadly` 仅对物理普攻做粗略斩杀估算 `owner.atk * atkScale - target.def >= target.hp`（不计减伤/护盾）。

---

## 3. `Entity.ApplyModifier` 分派、命中率、无敌与生命流失

![Entity.ApplyModifier 完整事件分发与取消门控](../diagrams/core-03-apply-modifier.svg)

### 3.1 常规事件路径 vs 生命流失路径（`128` vs `32768`）

`Entity.ApplyModifier(ref Modifier modifier, bool force)` 在进入实际扣血/回复前，依据 `sharedFlagMask` 分为两条路径：

- **常规路径（未设置 `SKIP_MODIFIER_EVENT = 128`）**：
  依次触发 `_OnBeforeApplyingModifier` → 来源侧 `OnOutputModifier` → 目标侧 `_OnApplyingModifier` → 完成后触发 `OnAppliedModifier`。
- **生命流失路径（设置了 `SKIP_MODIFIER_EVENT = 128`）**：
  跳过常规 `_OnBeforeApplyingModifier` / `OnOutputModifier` / `_OnApplyingModifier` / `OnAppliedModifier` 回调链，改走 `OnApplyingSkippedModifer`；默认**不检查目标无敌状态**。
  只有同时携带 `SKIP_MODIFIER_CONSIDER_UNHURTABLE (32768)` 时，引擎才在 `128` 路径下额外检查 `isDisappeared || IsUnhurtableWithModifier(modifier)`，并在命中无敌时**主动调用 `Modifier.Cancel(NONE)` 取消本次生命流失**。

### 3.2 `_OnApplyingModifier` 与 `OnTakeDamage` 细分时序

在 `_OnApplyingModifier` 派发完 `BuffContainer.OnApplyingModifier`、`Entity.Event(9)` 与 `BattleEvent(13)` 后，按 Modifier 类型分派（`isHeal` 与 `isElementDamage` 分支分别见 [治疗与生命回复](./heal-and-recovery.md) 与 [元素损伤与爆发机制](./elemental-damage.md)）：

当类型为 `isDamage` 时，调用虚方法 `Entity.OnTakeDamage(ref modifier, force)`，严格按以下 7 步执行：

1. **消失短路**：若目标已 `isDisappeared`（`BObject +0x26`），调用 `Modifier.Cancel(NONE)` 并**直接返回**；
2. **无敌门控**：若 `!force` 且 `IsUnhurtableWithModifier(modifier)`，调用 `Modifier.Cancel(UNHURTABLE = 1)`（**不提前 return，仍继续后续回调**）；
3. **命中率校验**：若 `_VerifyAbilityDamageMiss(ref modifier, force)` 返回 `true`，调用 `Modifier.Cancel(HIT_FAILED = 6)`；
4. **受击回 SP**：`m_spController.OnTakeDamage(ref modifier)`；
5. **受击 Buff 节点**：`buffContainer.OnTakeDamage(ref modifier)`（**闪避 `Evade`、脆弱/庇护 `DamageScale`、固定减伤 `DamageFixedValueResistance`、护盾 `BlockDamage` 均在此执行**）；
6. **模式末段钩子**：`gameMode.OnFinalizeEntityDamage(this, ref modifier)`；
7. **实体受击事件**：`Entity.EmitEvent(12, boxed(modifier))`。

### 3.3 命中率 vs 闪避

| 维度 | 命中率（`DAMAGE_HITRATE_PHYSICAL (33)` / `MAGICAL (34)`） | 闪避（`Nodes.Evade`） |
|---|---|---|
| 掷骰时机 | 攻击/弹道发射阶段（如 `AbstractBasicAttack.OnCastStart`）掷骰写入 `damageMissFlag` | 受击阶段 `buffContainer.OnTakeDamage`（第 5 步）逐 Buff 独立掷骰 |
| 读取/消费逻辑 | `_VerifyAbilityDamageMiss` 在 `force`、`attackType == BUFF(4)` 或 `source == null` 时返回 `false`；否则优先读当前 `Context` 的 `Projectile.damageMissFlag`，无弹道则读 `Ability.damageMissFlag` | 校验 `!isCancelled && isDamage`、`applyWay` 与 `damageTypeMask` → 读黑板 `"prob"`（默认 `0`）→ 消耗 `BattleController.randomImp` 掷骰，成功触发 `target.OnEvadeDamage` |
| 取消原因与浮字 | `CancelReason.HIT_FAILED (6)`，浮字显示 `MISS` | `CancelReason.MISS (2)`，浮字显示 `MISS` |
| 对受击回技力影响 | 位于 `m_spController.OnTakeDamage` 之前，**阻断**受击回复技力 | 位于 `m_spController.OnTakeDamage` 之后，**不阻断**受击回复技力 |
| 叠加方式 | 属性取攻方单值 `[0, 1]` | 多个闪避 Buff 独立掷骰，呈乘算叠加：$1 - \prod (1 - p_i)$ |

### 3.4 无敌判定与取消忽略掩码

`Entity.IsUnhurtableWithModifier(Modifier modifier)` 的精确判定逻辑如下：

```csharp
bool IsUnhurtableWithModifier(Modifier modifier) {
    // 1. 先查无敌/消失标志：AbnormalFlag(5) 或 isDisappeared (BObject +0x26)
    if (!attributes.GetAbnormalFlag(5) && !this.isDisappeared)
        return false; // 正常可受伤害
    // 2. 若未落位 (!m_isLocated, Entity +0x88) 或已消失，或对 ANY_ATTACK(46) 处于不可选中/免疫
    if (!this.m_isLocated || this.isDisappeared || isTargetFreeWithImmuneFlag(DamageTypeMask.ANY_ATTACK(46), false))
        return true;  // 彻底无敌，无法被沉睡穿透标记绕过
    // 3. 否则（例如仅处于沉睡导致的不可伤状态）：检查 DAMAGE_CAN_HURT_SLEEPING_ENTITY (256)
    return !modifier.CheckSharedFlag(256);
}
```

`Modifier.Cancel(reason)` 与取消忽略掩码规则：
- `Cancel(reason)`：若已 `isCancelled` 返回 `false`；若 `CheckIgnoreCancel(reason)` 为真，**拒绝取消**并返回 `false`；否则置 `deltaType = CANCELLED(0)`、`cancelReason = reason` 并返回 `true`。
- `CheckIgnoreCancel(reason)`：先检查旧版 `_CheckIgnoreMiss(reason)`（仅当 `reason == MISS(2)` 时按 `ignoreMissFlag` 检查 `damageType` 位），再检查 `((1 << reason) & ignoreCancelReasonMask) != 0`。

---

## 4. 防护层结算顺序：增减伤、固定减免、护盾与屏障

当伤害通过命中与无敌门控进入 `buffContainer.OnTakeDamage` 及后续 `Entity.DoApplyModifier` 时，各防护层的结算顺序严格如下（详见 [通用战斗 BSON 模板](../status/buff-keys-reference.md)）：

### 4.1 增减伤乘区：`Nodes.DamageScale`（脆弱 / 庇护）

`Nodes.DamageScale.Execute` 按顺序校验取消状态、`damageMask`、`applyWayFilter`、`customKeys` 后修改 `modifier.value`：
- **减伤 / 庇护模式（`_isOneMinus == true`，默认黑板键 `"damage_resistance"`）**：
  $$\text{value} = \text{value} \times \max\big(0,\ 1 - \text{resistance} \times \text{stackCnt}\big)$$
  （`_isStackable == true` 时取 `validStackCnt` 或 `stackCnt`，否则为 `1`）。
- **增伤 / 脆弱模式（`_isOneMinus == false`，默认黑板键 `"damage_scale"`）**：
  - `_isStackable == false`：$\text{value} = \text{value} \times \text{scale}$；
  - `_isStackable == true`：$\text{value} = \text{value} \times \big(\max(0,\ \text{scale}) \times \text{stackCnt} + 1\big)$。
- **叠加法则**：同一可叠层 Buff 内部按层数**线性加算**；多个不同 Buff 各自挂载的 `DamageScale` 节点按触发先后**直接累乘**于 `modifier.value`。

### 4.2 固定数值减免：`Nodes.DamageFixedValueResistance`

`Nodes.DamageFixedValueResistance.Execute` 校验 `!isCancelled && isDamage` 与伤害类型后，读取黑板 `"damage_resistance"`（默认 `0`，带符号加算，减伤配置负值）：

$$\text{value} = \max(0,\ \text{value} + \text{val})$$

下限直接截断至 **`0`**，**不受 5% 保底限制**。

### 4.3 护盾：`Nodes.BlockDamage`

`Nodes.BlockDamage.Execute` 在 `buffContainer.OnTakeDamage` 中执行：
1. 检查 `!isCancelled && isDamage`、伤害类型/施放方式过滤，并检查 `modifier.CheckIgnoreCancel(_showDamageNumber ? BLOCKED_WITH_DAMAGE_NUMBER(4) : BLOCKED(3))`（若无视格挡则直接跳过，不消耗护盾）。
2. 计算本次可抵挡量 `blockAmt`：
   - 数值护盾（`_useDynamicVar` 读黑板 `"shield"`，或 `_useFixedValue` 读黑板 `"value"`）：`blockAmt = Min(Max(0, modifier.value), available)`，并通过 `_AssignDynamicVar` 扣减剩余盾量；
   - 次数/完全抵挡盾（二者皆为 `false`）：`blockAmt = Max(0, modifier.value)`。
3. 累加 `modifier.extraData += blockAmt`，计算剩余伤害 `rem = modifier.value - blockAmt`：
   - 若 `rem <= 0`：调用 `modifier.Cancel(BLOCKED / BLOCKED_WITH_DAMAGE_NUMBER)`，成功取消时触发 `target.OnBlockDamage(ref modifier)`、播放格挡特效/音效，并将 `modifier.value = 0`；
   - 若 `rem > 0`（破盾溢出）：**不取消 Modifier**，仅写回 `modifier.value = rem`，溢出伤害继续流向后续护盾、`m_es` 屏障与 `m_hp`。

`BlockDamage`（位于 `OnTakeDamage` 内的 `BuffContainer`）始终**早于** `m_es` 屏障（位于 `DoApplyModifier`）结算。

### 4.4 `Entity.DoApplyModifier` 三分支与屏障 `m_es`

`Entity.DoApplyModifier(ref Modifier modifier, bool force)` 按 `TargetType` 执行最终数值写入：

- **`TargetType.HP (0)`**：
  1. 记录初始 `oldHp = hp`、`oldEs = es`，取 `delta = modifier.finalDelta`（伤害为负，治疗为正）。
  2. **治疗转屏障**：若 `delta >= 0` 且含 `HEAL_CAN_GENERAL_SHIELD_FLAG (1024)`，当 `hp + delta > maxHp` 时，`es = es + (hp + delta - maxHp)`（由 `set_es` 内部按 `Character.get_maxEs = maxHp * Max(m_maxEsRatio, FP.Min)` 钳制上限，`m_maxEsRatio` 由 `Nodes.SetCharacterMaxEs` 设置）。
  3. **屏障吸收伤害**：若 `delta < 0` 且 `es > 0`，令 `remaining = Min(0, es + delta)`，`es = es + delta`（`SetEsInternal` 钳制下限 `0` 并触发 `OnEsOverZero`），后续 HP 扣减仅使用 `remaining`。
  4. **单次锁血与 HP 写入**：若含 `DAMAGE_IS_UNDEADABLE_THIS_TIME (8)`，写 `hp = Max(1, hp + remaining)`；否则写 `hp = hp + remaining`（均经 `set_hp` → `SetHpInternal`）。
  5. **回填实际变化量**：`modifier.realDelta = (newHp - oldHp) + (newEs - oldEs)`。
- **`TargetType.SP (1)`**：
  - 非 `force` 时，若含 `AbnormalFlag(29)` 则直接返回 `false`（禁止一切 SP 变化）；若含 `AbnormalFlag(1)` 则仅拦截 `finalDelta >= 0`（禁止回 SP，但仍允许扣 SP）。回填 `realDelta = newSp - oldSp`。
- **`TargetType.EP (5)`**：
  - 若目标 `isEPFreeAll` 为真直接返回 `false`；`deltaType == ADD (1)` 时对 5 种元素逐一调用 `_DoApplyEPModifierInternal`，否则仅对 `modifier.elementType (1..5)` 调用（详见 [元素损伤与爆发机制](./elemental-damage.md)）。

> [!NOTE]
> 部分特殊机制/模式存在 `DoApplyModifier` 或 `OnFinalizeEntityDamage` 覆写：例如 `PropLikeEnemy.DoApplyModifier` 实现次数盾/道具类敌人“每次受击固定扣 1 血”（开启类型过滤时真伤 `PURE = 3` 仍可穿透，其余不匹配类型直接返回 `false`）；常规主线/肉鸽走 `DefaultGameMode`，而 `Act7FunGameMode`、`ArkDexGameMode`、`AutoChessGameMode` 可自定义 `OnEntityApplyModifier` / `OnFinalizeEntityDamage`。

---

## 5. 锁血、负血量 `minusHp` 与假死死亡

### 5.1 `Entity.SetHpInternal` 两种模式与直接写血（`SetHpDirectly`）

`SetHpInternal(FP targetHp, bool force, bool noSource, bool skipReborn)` 维护常规模式与负血量欠债模式：

1. **常规模式（`maxMinusHp == 0`）**：
   - 当 `targetHp <= 0` 且存在 `buffContainer`：构造 `Modifier.NewTrySetHpZero(targetHp - m_hp, ...)`，触发 `buffContainer.OnBeforeTrySetHpZero(ref mod, out postObj)`；若被 Buff 取消（如锁血/免死触发），将最小下限 `minHp` 抬升至 `1` 并按取消回调更新 `targetHp`；
   - 若 `!force && isUndeadable`：`minHp = 1`；
   - `m_hp = Clamp(targetHp, minHp, maxHp)`；若 `hpRatio == 1` 触发 `OnOwnerHpFull`；
   - 若 `m_hp <= 0`：置 `m_hp = 0` 并调用虚方法 `OnHpZero(noSource, skipReborn)`；
   - 若实体仍未终结且 `postObj != null`：触发 `buffContainer.OnPostTrySetHpZero(postObj)`。
2. **负血量欠债模式（`maxMinusHp > 0`）**：
   - 当 `targetHp <= 0`：若 `m_hp > 1`，溢出伤害 `mod.value - m_hp` 记入 `minusHp`；若 `m_hp <= 1`，伤害继续累加至 `minusHp += mod.value`。仅当 `minusHp >= maxMinusHp` 时才触发 `OnBeforeTrySetHpZero`。
   - 当收到治疗（`targetHp > m_hp`）：治疗量先偿还 `minusHp`（`minusHp = Max(0, minusHp - heal)`），剩余部分才回复 `m_hp`（见 [治疗与生命回复](./heal-and-recovery.md)）。
   - 若 `!force && isUndeadable`：`minusHp` 上限钳制为 `maxMinusHp - 1`；否则钳制为 `maxMinusHp`。
   - 正常阶段 `m_hp` 保底钳制在 `>= 1`，直到 `minusHp >= maxMinusHp` 时强制 `m_hp = 0` 并调用 `OnHpZero`。
3. **直接写血通道（`Entity.SetHpDirectly` / `SetHpInternalDirectly`）**：
   - 仅校验 `this.alive`（非存活态直接返回 `false`），按 `minHp = FP(isUndeadable ? 1 : 0)` 将目标值 `Clamp(value, minHp, maxHp)` 直接写入 `m_hp`（结果 `<= 0` 时写 `0`），**全程不走 `SetHpInternal` 且不提供 `force` 参数**：
     - **绕过 `minusHp` 负血量系统**：既不扣减也不偿还 `minusHp`，直接覆写 `m_hp`；
     - **绕过免死与满血钩子**：不触发 `OnBeforeTrySetHpZero`、`OnPostTrySetHpZero` 与 `OnOwnerHpFull`；
     - **写 `0` 不触发死亡/假死**：当 `!isUndeadable` 且传入 `<= 0` 时，`m_hp` 被置为 `0` 但**不调用 `OnHpZero` / `FinishMe`**；
     - **无条件受 `isUndeadable`（`AbnormalFlag 6`）下限 `1` 约束**：无法通过 `force` 穿透不死标志（多用于联机/模式级外部同步血量时借助不死标志防止单端误置零）。

### 5.2 `Unit.OnHpZero` 假死与重生分流

```csharp
if (skipReborn || !this.CheckReborn(out Unit.RebornData rebornData))
    Entity.OnHpZero(noSource, skipReborn); // 真正死亡退场
else
    this.OnReborn(rebornData);             // 上游虚入口：干员(替身)/敌人(多阶段)调用 DoFakeDeath 并切入 RebornState
```

关于替身与多阶段状态机切换细节，详见 [实体与状态机](../unit/entity-and-states.md)。

---

## 6. 暴击红字、受击闪红与战斗统计口径

### 6.1 红字暴击条件与 `originValue` 建构

- **红字暴击条件（`Modifier.get_isCritical`）**：精确判定为 **`modifier.value >= modifier.originValue * FP(1.5f)`**（常量字面量为 `1.5f`）。
- **`originValue` 五条建构路径**：
  - **有源常规伤害（`BattleUtil.CalculateDamageBySource`）**：以实际伤害作为 `value`，以 `source = null, atkScale = 1, canBeModified = false` 计算的理论伤害作为 `originValue`；
  - **弹道缓存攻击力伤害（`CalculateCachedAtkDamageFromProjectile`）**：以缓存的 `AttackInfo.atk` 作为 `originValue`；
  - **指定攻击力有源伤害（`BattleUtil.CalculateDamageByAtkWithSourceOnCalDmg`，`0xB6D370`）**：以指定 `atk` 构造 `AttackInfo` 并绑定 `source`，同时开启目标与来源计算事件（`triggerTargetEvent = true, triggerSourceEvent = true`），随后经 7 参 `Modifier.NewDamageModifierAfterCalculate(..., originAtk: atkInfo.GetFinalAtk())` 构造，使 `originValue = value`（不另算理论基准伤害）；
  - **指定攻击力有源免来源计算事件伤害（`BattleUtil.CalculateDamageByAtkWithSourceNoOnCalDmg`，`0xB6D140`）**：以指定 `atk` 构造 `AttackInfo` 并绑定 `source`，保留来源穿透读取与目标受击计算事件（`triggerTargetEvent = true`），关闭来源计算事件（`triggerSourceEvent = false`，不触发 `source.OnCalculateDamage` / `OnAfterCalculateDamage`），随后同样经 7 参 `Modifier.NewDamageModifierAfterCalculate(..., originAtk: atkInfo.GetFinalAtk())` 构造，使 `originValue = value`；
  - **无源伤害（`CalculateDamageByAtkNoSource`）**：`originValue = value`（常规不会触发红字）。
- **浮字门控（`UIUnitHUD._ShowDamageText` / `UIController.ShowModifierText`）**：
  - 伤害仅在 `isCritical || SharedFlag(11 /* FORCE_TO_DISPLAY_CRITICAL_NUMBER */)` 时弹出数字，且携带 `SharedFlag(13 /* INSTANT_KILL_LIKE_DAMAGE */)` 时强制屏蔽红字；
  - `CancelReason = 2 / 6` 显示 `MISS`，`CancelReason = 3` 显示 `BLOCK`，`CancelReason = 4` 显示蓝字屏障吸收量 `RoundToInt(Abs(m_es))`。
- **受击闪红（`SpineAnimator._CheckShowDamageFlash`）**：仅当 `gameMode` 允许且 `source != null && source != target` 时触发受击闪红（自伤与无源伤害不闪红）。

### 6.2 战斗统计双轨记账（`BattleLogger.LogModifier`）

- 仅统计未被取消的 `TargetType.HP (0)` Modifier（**被 `BlockDamage` 完全取消的伤害不记账**）；
- **单干员高级统计（`CharAdvancedStats` 单次最大/最小/累计伤害及按 `DamageType` 分类统计）**：取 `modifier.finalDelta`（**含溢出过量伤害**）；
- **全局我方总治疗 / 总承伤统计（`BattleStats +184 / +188`）**：取 `modifier.realDelta`（**扣除溢出后的实际 HP+ES 净变化量**）。

---

## 7. 数值算例

### 算例 1：穿透顺序、5% 保底与多层防护级联

设敌方单位 `DEF = 600`、`MAGIC_RESISTANCE = 80`、`hp = 1500`，持有 1 个数值护盾 `shield = 400`、屏障 `m_es = 300`，且身上挂载庇护 `-20%`（`DamageScale`）与物理固定减免 `-100`（`DamageFixedValueResistance`）。

1. **物理攻击**：攻方 `finalAtk = 1200`，拥有 `DEF_PENETRATE_FIXED = 200` 与 `DEF_PENETRATE = 0.5`：
   - 有效防御：`effDef = Max(0, 600 - 200) * (1 - 0.5) = 400 * 0.5 = 200`（先扣固定后算比例）；
   - 基础物伤：`Max(1200 * 0.05, 1200 - 200) = Max(60, 1000) = 1000`；
   - 庇护减伤：`1000 * (1 - 0.20) = 800`；
   - 固定减免：`Max(0, 800 - 100) = 700`；
   - 护盾抵挡：消耗 `shield = 400`，`extraData = 400`，剩余伤害 `rem = 700 - 400 = 300`（破盾溢出，不取消 Modifier）；
   - 屏障吸收：`es + delta = 300 + (-300) = 0`，`m_es` 耗尽归 `0`，`remaining = 0`；
   - 最终扣血 `0`，`realDelta = (1500 - 1500) + (0 - 300) = -300`（计入 `BattleStats`），`finalDelta = -300`（护盾抵挡的 400 不在 `finalDelta` 内）。
2. **低攻法术攻击（5% 保底触发）**：若攻方以 `finalAtk = 100` 无穿透攻击 `MAGIC_RESISTANCE = 100` 目标：
   - 理论法伤 `(100 * Max(0, 100 - 100)) * 0.01 = 0`，但受 `MIN_ATK_FACTOR = 0.05` 保护，基础法伤为 `100 * 0.05 = 5`；
   - 若目标带有 `-10` 的 `DamageFixedValueResistance`，最终在 `OnTakeDamage` 中被压低为 `Max(0, 5 - 10) = 0`（固定减免不受 5% 保底限制）。

### 算例 2：负血量 `minusHp` 欠血与 `isUndeadable`

设某替身机制单位 `maxHp = 1000`、`m_hp = 400`、`maxMinusHp = 1000`、`minusHp = 0`：
1. 受到 `650` 点有效伤害：`targetHp = 400 - 650 = -250 <= 0`。因 `m_hp > 1`，溢出部分 `650 - 400 = 250` 记入 `minusHp = 250`，`m_hp` 钳制维持为 **`1`**（不死亡）；
2. 再受 `800` 点有效伤害：`m_hp <= 1`，伤害直接累加至 `minusHp = 250 + 800 = 1050`：
   - 若目标未开启 `isUndeadable`：`minusHp >= maxMinusHp (1000)`，钳制至 `1000`，强制 `m_hp = 0` 并触发 `OnHpZero`；
   - 若目标处于 `isUndeadable`：`minusHp` 上限钳制为 `maxMinusHp - 1 = 999`，`m_hp` 保持 `1` 存活。

### 算例 3：暴击红字判定

设攻方基础攻击力 `1000`，以 `atkScale = 1.4` 攻击 `DEF = 200` 目标（无穿透），目标承受脆弱 `+30%`（`DamageScale`）：
- `originValue`（`BattleUtil.CalculateDamageBySource` 以 `atkScale = 1, canBeModified = false` 计算）：`1000 - 200 = 800`；
- 实际伤害基础值：`1000 * 1.4 - 200 = 1200`，经脆弱放大后 `value = 1200 * 1.3 = 1560`；
- 判定暴击：`1560 >= 800 * 1.5 (= 1200)` 为真，`get_isCritical` 返回 `true`，跳出红字伤害 `1560`。

---

## 8. 枚举、字段偏移与标志位附录

### 8.1 伤害与 `Modifier` 枚举

- **`DamageType`**（[L376852](../assets/il2cpp/dump.cs#L376852)）：`NONE = 0`、`PHYSICAL = 1`、`MAGICAL = 2`、`PURE = 3`、`HEAL = 4`、`ELEMENT = 5`、`E_NUM = 6`。
- **`DamageTypeMask`**（[L376866](../assets/il2cpp/dump.cs#L376866)）：`1 << DamageType`，其中 `PHYSICAL = 2`、`MAGICAL = 4`、`PURE = 8`、`HEAL = 16`、`ELEMENT = 32`、`ANY_ATTACK_EXCEPT_ELEMENT = 14`、`ANY_ATTACK = 46`。
- **`Modifier.TargetType`**（[L427562](../assets/il2cpp/dump.cs#L427562)）：`HP = 0`、`SP = 1`、`COST = 2`、`CHARCTER_LIMIT = 3`、`LIFE_POINT = 4`、`EP = 5`、`MAX_COST = 6`、`MIN_COST = 7`、`TRY_SET_HP_ZERO = 8`。
- **`Modifier.DeltaType`**（[L427540](../assets/il2cpp/dump.cs#L427540)）：`CANCELLED = 0`、`ADD = 1`、`MINUS = 2`。
- **`Modifier.SourceAttackType`**（[L427550](../assets/il2cpp/dump.cs#L427550)）：`NONE = 0`、`NORMAL = 1`、`SPLASH = 2`、`BUFF = 4`、`ADDITION = 8`。
- **`Modifier.CancelReason`**（[L427578](../assets/il2cpp/dump.cs#L427578)）与 **`CancelReasonMask`**（[L427594](../assets/il2cpp/dump.cs#L427594)，`1 << CancelReason`）：
  `NONE = 0`、`UNHURTABLE = 1 (mask 2)`、`MISS = 2 (mask 4)`、`BLOCKED = 3 (mask 8)`、`BLOCKED_WITH_DAMAGE_NUMBER = 4 (mask 16)`、`INTERRUPT = 5 (mask 32)`、`HIT_FAILED = 6 (mask 64)`、`MINUS_HEALTH = 7 (mask 128)`。

### 8.2 `BattleFormula.AttackInfo` 与 `Modifier` 字段偏移

- **`BattleFormula.AttackInfo`**（[L388947](../assets/il2cpp/dump.cs#L388947)，`TypeDefIndex: 10263`）：
  `0x00`: `DamageType damageType`；`0x08`: `FP originAtk`；`0x10`: `FP atk`；`0x18`: `FP atkScale`；`0x20`: `FP atkAddition`。
- **`Torappu.Battle.Modifier`** 核心字段偏移：
  `0x00`: `m_source`；`0x10`: `m_target`；`0x30`: `m_value`；`0x3C`: `sharedFlagMask`；`0x40`: `ignoreMissFlag`；`0x44`: `ignoreCancelReasonMask`；`0x48`: `realDelta`；`0x50`: `extraData`（护盾吸收累计值）；`0x60`: `targetType`；`0x64`: `deltaType`；`0x68`: `damageType`；`0x6C`: `applyWay`；`0x70`: `cancelReason`；`0x74`: `attackType`；`0x78`: `elementType`；`0x80`: `originAtk`；`0x88`: `originValue`。

### 8.3 `Modifier.sharedFlagMask` 核心标志位

| 位序号 | 常量名 | 掩码值 | 实际行为 |
|---:|---|---:|---|
| `3` | `DAMAGE_IS_UNDEADABLE_THIS_TIME` | `8` | `DoApplyModifier`（`HP` 分支）中将目标 HP 钳制为 `Max(1, hp + remaining)` |
| `7` | `SKIP_MODIFIER_EVENT` | `128` | 生命流失路径：跳过常规 `_OnBeforeApplyingModifier` / `OnOutputModifier` / `_OnApplyingModifier` / `OnAppliedModifier`，改走 `OnApplyingSkippedModifer` |
| `8` | `DAMAGE_CAN_HURT_SLEEPING_ENTITY` | `256` | 在 `IsUnhurtableWithModifier` 中，若目标仅因沉睡等非 `isTargetFreeWithImmuneFlag(46)` 原因处于不可伤状态，持此标记可穿透 |
| `10` | `HEAL_CAN_GENERAL_SHIELD_FLAG` | `1024` | `DoApplyModifier`（`HP` 分支，`finalDelta >= 0`）：若 `hp + finalDelta > maxHp`，溢出量加至屏障 `m_es` |
| `11` | `FORCE_TO_DISPLAY_CRITICAL_NUMBER` | `2048` | 强制显示伤害红字（未达 `1.5x` 暴击阈值时仍弹窗） |
| `13` | `INSTANT_KILL_LIKE_DAMAGE` | `8192` | 类斩杀伤害：强制屏蔽红字浮字显示 |
| `15` | `SKIP_MODIFIER_CONSIDER_UNHURTABLE` | `32768` | **仅在 `SKIP_MODIFIER_EVENT (128)` 路径下生效**：若目标 `isDisappeared` 或 `IsUnhurtableWithModifier` 为真，**主动取消**该 Modifier |

`BattleFormula.CalculateDamageInternal`、`Entity.ApplyModifier`、`DoApplyModifier`、`OnTakeDamage` 等核心方法入口均保留 `XLua.DelegateBridge` 热更新委托槽，运行时可受热更新脚本动态覆写。

---

## 9. 参考源码索引

索引基线为 Client `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（2.8.01 RVA） | 机制要点 |
|---|---|---|
| §2.1 | `BattleFormula.AttackInfo::GetFinalAtk` (`0x6B5BB0`)<br>`BattleFormula::.cctor` (`0x6BB340`)<br>`BattleFormula::CalculateDamage` (`0x6B9EA0`)<br>`BattleFormula::CalculateDamage` (`0x6BA0C0`)<br>`BattleFormula::CalculateDamageNoEvent` (`0x6B9B30`)<br>`BattleFormula::CalculatePenetrateRatio` (`0x6BAC60`)<br>`BattleFormula::CalculatePenetrateFixed` (`0x6BAB40`) | `atkScale <= 0` 时舍弃 `atkAddition`<br>初始化 `MIN_ATK_FACTOR = FP(0.05f)` 等静态常量<br>触发来源/目标 `OnCalculateDamage` 事件并计算伤害<br>无源 5 参重载（`triggerTargetEvent = true, triggerSourceEvent = false`；原生路径硬编码 `atkAddition = FP.Zero` 静默丢弃第 5 参数）<br>无事件直接计算并读取来源穿透属性<br>按 `DamageType` 读取比例穿透<br>按 `DamageType` 读取固定穿透 |
| §2.2 | `BattleFormula::CalculateDamageInternal` (`0x6B9680`)<br>`Nodes.WeakDamage::Execute` (`0x117E480`)<br>`Nodes.CheckAbilityDamageDeadly::Execute` (`0x116FB30`) | 物/法/真/元/治疗核心公式、先固定后比例穿透与 5% 保底<br>比较物法伤害写入 `context + 208`（`1=物 / 2=法`）<br>物理普攻粗略斩杀估算 `owner.atk * atkScale - target.def >= target.hp` |
| §3.1 | `Entity::ApplyModifier` (`0x733590`)<br>`Entity::_OnBeforeApplyingModifier` (`0x743DB0`)<br>`Entity::OnOutputModifier` (`0x73CFC0`)<br>`Entity::OnApplyingSkippedModifer` (`0x73A710`)<br>`Entity::OnAppliedModifier` (`0x73A120`) | 常规事件分派与 `SKIP_MODIFIER_EVENT (128)` / `32768` 生命流失路径<br>应用前钩子<br>来源端输出修饰钩子<br>`128` 跳过常规事件后的替代钩子<br>应用完成后回调 |
| §3.2 | `Entity::_OnApplyingModifier` (`0x7437F0`)<br>`Entity::OnTakeDamage` (`0x73DB90`) | 派发 `BuffContainer` / `Entity.Event(9)` / `BattleEvent(13)` 并按类型分派<br>消失、无敌、命中率、回 SP、Buff 节点、`gameMode`、受击事件 7 步时序 |
| §3.3 | `Entity::_VerifyAbilityDamageMiss` (`0x744800`)<br>`Nodes.Evade::Execute` (`0x11122B0`)<br>`Nodes.EvadeByRemainingRatio::Execute` (`0x11126A0`)<br>`Nodes.Evade::_VerifyModifier` (`0x1111C50`) | 读取 `Projectile` / `Ability.damageMissFlag` 判定 `HIT_FAILED (6)`<br>读取 `"prob"` 独立掷骰取消 `MISS (2)` 并触发 `OnEvadeDamage`<br>按剩余比例闪避变体<br>闪避修饰条件校验 |
| §3.4 | `Entity::IsUnhurtableWithModifier` (`0x7398B0`)<br>`Modifier::Cancel` (`0x951610`)<br>`Modifier::CheckIgnoreCancel` (`0x951900`)<br>`Modifier::_CheckIgnoreMiss` (`0x953F80`) | 无敌/消失/不可选中/沉睡穿透 `256` 判定<br>设置 `CANCELLED(0)` 与 `cancelReason`<br>检查 `ignoreCancelReasonMask` 与旧版忽略闪避标志<br>校验 `ignoreMissFlag` |
| §4.1 | `Nodes.DamageScale::Execute` (`0x11735C0`) | 脆弱/庇护增减伤（同 Buff 线性叠加、不同 Buff 累乘） |
| §4.2 | `Nodes.DamageFixedValueResistance::Execute` (`0x1172430`) | 固定值减伤 `Max(0, value + val)`（可降至 0） |
| §4.3 | `Nodes.BlockDamage::Execute` (`0x116DBA0`) | 数值/次数护盾抵挡、`extraData` 累计与破盾溢出 |
| §4.4 | `Entity::DoApplyModifier` (`0x7353D0`)<br>`Entity::SetEsInternal` (`0x740620`)<br>`Character::get_maxEs` (`0xACC610`)<br>`Nodes.SetCharacterMaxEs::Execute` (`0x11657E0`)<br>`PropLikeEnemy::DoApplyModifier` (`0xB29570`) | `HP`（含转屏障/屏障吸收/单次锁血 8）、`SP`（`AbnormalFlag 29/1`）、`EP` 三分支写入<br>钳制 `m_es` 至 `[0, maxEs]` 并触发 `OnEsOverZero`<br>计算屏障上限 `maxHp * Max(m_maxEsRatio, FP.Min)`<br>设置 `m_maxEsRatio`<br>次数盾/道具类敌人固定扣 1 血特殊结算 |
| §5.1 | `Entity::SetHpInternal` (`0x740C40`)<br>`Entity::SetHpDirectly` (`0x740860`)<br>`Entity::SetHpInternalDirectly` (`0x740A80`) | 常规 `TrySetHpZero` / `isUndeadable` 与 `minusHp` 欠血模式结算<br>直接写血入口（仅校验 `alive`）<br>绕过 `minusHp`、免死钩子与 `OnHpZero`，但无条件受 `isUndeadable`（下限 `1`）约束 |
| §5.2 | `Unit::OnHpZero` (`0xB45EB0`)<br>`Unit::OnReborn` (`0xB464F0`) | 校验 `skipReborn` 与 `CheckReborn` 分流真死与 `OnReborn`<br>假死重生上游入口（基类同步执行 `DoFakeDeath → DoReborn → CreateEffects`） |
| §6.1 | `Modifier::get_isCritical` (`0x954F80`)<br>`BattleUtil::CalculateDamageBySource` (`0xB6D5A0`)<br>`BattleUtil::CalculateCachedAtkDamageFromProjectile` (`0xB6CC70`)<br>`BattleUtil::CalculateDamageByAtkWithSourceOnCalDmg` (`0xB6D370`)<br>`BattleUtil::CalculateDamageByAtkWithSourceNoOnCalDmg` (`0xB6D140`)<br>`BattleUtil::CalculateDamageByAtkNoSource` (`0xB6CF30`)<br>`UIUnitHUD::_ShowDamageText` (`0x13B77C0`)<br>`UIController::ShowModifierText` (`0x137EFF0`)<br>`SpineAnimator::_CheckShowDamageFlash` (`0x648FE0`) | 判定 `value >= originValue * 1.5f`<br>有源常规伤害构建 `originValue`<br>弹道缓存伤害构建 `originValue`<br>指定 `atk` + 绑定 `source`，开启目标与来源计算事件并走 7 参 `NewDamageModifierAfterCalculate`（`originValue = value`）<br>指定 `atk` + 绑定 `source`，关闭来源计算事件但保留来源穿透与目标计算事件并走 7 参构造（`originValue = value`）<br>无源伤害构建 `originValue = value`<br>暴击红字、`11`/`13` 标志与 `MISS`/`BLOCK`/蓝字门控<br>修饰器浮字分发<br>仅非自伤有源受击触发闪红 |
| §6.2 | `BattleLogger::LogModifier` (`0x751AA0`) | 仅记未取消 `HP` Modifier：`CharAdvancedStats` 取 `finalDelta`，`BattleStats` 取 `realDelta` |
